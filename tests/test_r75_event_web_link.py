"""Synthetic confirmation payload and retry fingerprint contract; no provider."""
import ast
from datetime import datetime,timedelta
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch
import sys
from urllib.parse import urlencode,urlsplit
from food_order_app.vptutq_events import domain as d
from food_order_app.vptutq_events.notice_engine import Plan,Step
from food_order_app.vptutq_events.oa_contract import command_text

ROOT=Path(__file__).resolve().parents[1]/"food_order_app"
CUT=datetime(2026,12,29,12)
ORIGIN="https://meals.vptutq.example.com"


class EventLink(TestCase):
    def setUp(self):
        self.conf={"vptutq_oa_secure_enabled":True,"vptutq_event_web_link_from":"2026-12-29 12:00:00",
          "vptutq_oa_site":"meals.vptutq.example.com","vptutq_oa_origin":ORIGIN}
        self.f=NS(conf=self.conf,local=NS(site="meals.vptutq.example.com"))
        self.row=NS(kind="Guest",purpose="Invitation",invitation="I1",event="E1",creation=CUT,attempt_count=0)
        self.event=NS(name="E1",event_code="SK-0123456789ABCDEF")
        self.old={"text":command_text(self.event.event_code)}
        self.origin=ORIGIN
        def require(ok,code):
            if not ok:raise ValueError(code)
        ctx={"frappe":self.f,"d":d,"datetime":datetime,"urlencode":urlencode,"urlsplit":urlsplit,
          "get_datetime":lambda x:datetime.fromisoformat(x) if isinstance(x,str) else x,
          "production_origin":lambda:self.origin,"_confirmation":lambda code:dict(self.old),"_require":require,
          "__name__":"food_order_app.vptutq_events.event_link_test","__package__":"food_order_app.vptutq_events"}
        tree=ast.parse((ROOT/"vptutq_events/event_notifications.py").read_text(encoding="utf8"))
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="_invitation_confirmation")
        exec(compile(ast.Module(body=[node],type_ignores=[]),"event_link","exec"),ctx)
        self.build=ctx["_invitation_confirmation"]
        self.provider=patch.dict(sys.modules,{"food_order_app.vptutq_events.production_oa":NS(MAX_OA_TEXT=2000)})
        self.provider.start();self.addCleanup(self.provider.stop)
    def plan(self):
        message=self.build(self.row,self.event)
        return Plan("not-key","synthetic-recipient",(Step("confirmation",message),),send_before=CUT+timedelta(hours=1))
    def test_new_invitation_preserves_exact_grammar_and_canonical_url(self):
        msg=self.build(self.row,self.event)
        self.assertEqual(msg,{"text":self.old["text"]+"\nXem và phản hồi sự kiện: "+ORIGIN+"/su-kien?event=E1"})
        self.assertNotIn("zalo_id",msg["text"]);self.assertNotIn("I1",msg["text"])
        self.assertLessEqual(len(msg["text"]),2000)
    def test_old_rows_and_retries_bit_identical(self):
        self.row.creation=CUT-timedelta(microseconds=1)
        old=self.plan()
        self.assertEqual(old.steps[0].message,self.old)
        self.row.attempt_count=5
        self.row.delivery_progress={"fingerprint":old.fingerprint}
        self.assertEqual(self.plan().fingerprint,old.fingerprint)
    def test_new_retry_stable_immutable_creation(self):
        first=self.plan()
        self.row.attempt_count=5
        self.row.delivery_progress={"fingerprint":first.fingerprint}
        self.assertEqual(self.plan().fingerprint,first.fingerprint)
        self.assertNotEqual(first.steps[0].message,self.old)
    def test_default_off_or_invalid_cutover_preserves_old(self):
        for raw in (None,"","2026-12-29","2026-12-29 12:0:00","2026-02-30 12:00:00","2026-12-29T12:00:00+07:00",42):
            self.conf["vptutq_event_web_link_from"]=raw
            self.assertEqual(self.build(self.row,self.event),self.old)
        self.conf["vptutq_event_web_link_from"]="2026-12-29 12:00:00"
        self.conf["vptutq_oa_secure_enabled"]=False
        self.assertEqual(self.build(self.row,self.event),self.old)
    def test_invalid_origin_or_mismatch_never_appends(self):
        for origin in (None,"http://meals.vptutq.example.com",ORIGIN+"/evil","https://outside.example"):
            self.origin=origin;self.assertEqual(self.build(self.row,self.event),self.old)
        self.origin=ORIGIN;self.conf["vptutq_oa_origin"]="https://other.example"
        self.assertEqual(self.build(self.row,self.event),self.old)
    def test_other_notice_and_unbound_event_unchanged(self):
        for kind,purpose in (("Creator","Recap"),("Guest","Status"),("Guest","Reminder")):
            self.row.kind=kind;self.row.purpose=purpose
            self.assertEqual(self.build(self.row,self.event),self.old)
        self.row.kind="Guest";self.row.purpose="Invitation";self.row.event="other"
        self.assertEqual(self.build(self.row,self.event),self.old)
    def test_encoded_event_and_bound(self):
        self.row.event=self.event.name="E 1&name"
        text=self.build(self.row,self.event)["text"]
        self.assertTrue(text.endswith("/su-kien?event=E+1%26name"))
        self.old={"text":"x"*1990}
        with self.assertRaisesRegex(ValueError,"provider_text_limit"):self.build(self.row,self.event)
