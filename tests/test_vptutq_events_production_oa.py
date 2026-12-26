"""Exact production-only OA binding tests. No provider, traffic or credentials."""
import ast
from datetime import datetime, timedelta
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

from food_order_app.vptutq_events import notice_engine as engine
from food_order_app.vptutq_events import domain as d
from food_order_app.vptutq_events.oa_contract import ACK, REJECTED, UNCERTAIN, MESSAGE_URL, UPLOAD_URL, confirm_message

ROOT = Path(__file__).resolve().parents[1]
OA_PATH = ROOT/"food_order_app/vptutq_events/production_oa.py"
STORE_PATH = ROOT/"food_order_app/vptutq_events/event_notifications.py"


class Reply:
    def __init__(self, data=None, *, status=200, mime="application/json", raw=None):
        self.status_code = status
        self.headers = {"Content-Type": mime}
        self.raw = json.dumps(data).encode() if raw is None else raw

    def __enter__(self): return self
    def __exit__(self, *args): return False
    def iter_content(self, chunk_size):
        for i in range(0, len(self.raw), chunk_size):
            yield self.raw[i:i+chunk_size]


class Session:
    def __init__(self):
        self.trust_env = True
        self.calls = []
        self.responses = []

    def __enter__(self): return self
    def __exit__(self, *args): return False

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        value = self.responses.pop(0)
        if isinstance(value, Exception):
            raise value
        return value

    def get(self,url,**kwargs):
        return self.post(url,**kwargs)  # fake object, never actual HTTP


class ProductionOATests(unittest.TestCase):
    def setUp(self):
        # All dependencies that could perform I/O are replaced BEFORE source
        # import. No actual requests.Session can run in these tests.
        self.conf = {}
        self.fake = types.SimpleNamespace(conf=self.conf, flags=types.SimpleNamespace(in_test=False),
            local=types.SimpleNamespace(site="vptutq.example.org",request=None),
            db=types.SimpleNamespace(get_value=mock.Mock(),rollback=mock.Mock()))
        self.session = Session()
        self.request_module = types.ModuleType("requests")
        self.request_module.Session = mock.Mock(return_value=self.session)
        self.release = types.ModuleType("food_order_app.release_policy")
        self.release.production_origin = mock.Mock(return_value="https://vptutq.example.org")
        module_name = "food_order_app.vptutq_events.production_oa"
        spec = importlib.util.spec_from_file_location(module_name, OA_PATH)
        self.module = importlib.util.module_from_spec(spec)
        with mock.patch.dict(sys.modules, {"frappe": self.fake, "requests": self.request_module,
                "food_order_app.release_policy": self.release, module_name: self.module}):
            spec.loader.exec_module(self.module)
        self.env = mock.patch.dict(os.environ, {}, clear=True); self.env.start()
        self.addCleanup(self.env.stop)

    def approve(self):
        self.conf.update(vptutq_event_notice_provider_approved=True, vptutq_event_notice_transport="zalo-v2",
            vptutq_event_notice_site=self.fake.local.site,
            vptutq_event_notice_origin=self.release.production_origin.return_value,
            vptutq_event_notice_zalo_config="approved-row", vptutq_event_notice_zalo_app_id="approved-app",
            vptutq_event_notice_zalo_oa_id="990000000000000002",
            vptutq_event_notice_max_lateness_seconds=120)
        self.fake.db.get_value.return_value = dict(name="approved-row",app_id="approved-app",
                                                  access_token="synthetic-token",need_relogin=0)

    def test_disabled_default_and_local_never_read_credentials_or_open_client(self):
        run = mock.Mock()
        self.assertEqual(self.module.dispatch_configured(run), {"delivery_enabled": False})
        self.approve()
        for change in ("local", "ip-v4", "ip-v6", "test", "request", "wrong-origin", "bad-lateness", "no-approval", "disposable"):
            self.fake.local.site="vptutq.example.org";self.fake.local.request=None;self.fake.flags.in_test=False
            self.release.production_origin.return_value="https://vptutq.example.org";self.conf.clear();self.approve()
            if change=="local":
                self.fake.local.site="vptutq.test";self.release.production_origin.return_value="https://vptutq.test";self.approve()
            elif change in ("ip-v4","ip-v6"):
                self.fake.local.site="127.0.0.1" if change=="ip-v4" else "[::1]"
                self.approve()  # other approval/origin settings deliberately look production-like
            elif change=="test":self.fake.flags.in_test=True
            elif change=="request":self.fake.local.request=object()
            elif change=="wrong-origin":self.conf["vptutq_event_notice_origin"]="https://other.example.org"
            elif change=="bad-lateness":self.conf["vptutq_event_notice_max_lateness_seconds"]=301
            elif change=="no-approval":self.conf["vptutq_event_notice_provider_approved"]=1
            elif change=="disposable":self.conf["vptutq_disposable_test_scope"]="combined-26dec"
            self.assertEqual(self.module.dispatch_configured(run), {"delivery_enabled": False})
        self.fake.db.get_value.assert_not_called()
        self.request_module.Session.assert_not_called()
        run.assert_not_called()

    def test_only_exact_approved_credential_row_app_and_token(self):
        self.approve();run=mock.Mock()
        for row in (None, {"name":"wrong","app_id":"approved-app","access_token":"synthetic-token"},
                    {"name":"approved-row","app_id":"wrong","access_token":"synthetic-token"},
                    {"name":"approved-row","app_id":"approved-app","access_token":"bad\ntoken"},
                    {"name":"approved-row","app_id":"approved-app","access_token":"synthetic-token","need_relogin":1}):
            self.fake.db.get_value.return_value=row
            self.assertEqual(self.module.dispatch_configured(run),{"delivery_enabled":False})
        self.assertTrue(all(c.args[:2]==("Zalo Config","approved-row") for c in self.fake.db.get_value.call_args_list))
        self.request_module.Session.assert_not_called();run.assert_not_called()

    def test_exact_text_upload_file_mobile_button_contract_and_no_redirect(self):
        self.approve()
        def ack():return Reply({"error":0,"data":{"user_id":"990000000000000001","message_id":"synthetic-message"}})
        self.session.responses=[ack(),Reply({"error":0,"data":{"token":"synthetic-file"}}),ack(),ack()]
        calls=[]
        def worker(adapter,*,max_lateness_seconds,limit,plan_validator):
            self.assertEqual((max_lateness_seconds,limit),(120,100));self.assertIs(plan_validator,self.module.validate_plan)
            calls.extend([adapter.send("990000000000000001",{"text":"Nội dung"}).state,
                          adapter.send_file("990000000000000001","giay-moi.pdf",b"synthetic").state,
                          adapter.send("990000000000000001",confirm_message("SK-AAAAAAAAAAAAAAAA")).state])
            return {"attempted":1,"outcomes":{"sent":1}}
        result=self.module.dispatch_configured(worker)
        self.assertEqual(result,{"delivery_enabled":True,"attempted":1,"outcomes":{"sent":1}})
        self.assertEqual(calls,[ACK,ACK,ACK]);self.assertFalse(self.session.trust_env)
        self.assertEqual([u for u,_ in self.session.calls],[MESSAGE_URL,UPLOAD_URL,MESSAGE_URL,MESSAGE_URL])
        for url,kw in self.session.calls:
            self.assertEqual(kw["headers"],{"access_token":"synthetic-token"})
            self.assertEqual(kw["timeout"],(5,15));self.assertTrue(kw["verify"] and kw["stream"])
            self.assertFalse(kw["allow_redirects"])
            if url==MESSAGE_URL:self.assertEqual(kw["json"]["recipient"],{"user_id":"990000000000000001"})
        self.assertEqual(self.session.calls[1][1]["files"],{"file":("giay-moi.pdf",b"synthetic")})
        self.assertEqual(self.session.calls[2][1]["json"]["message"],{"attachment":{"type":"file","payload":{"token":"synthetic-file"}}})
        self.assertEqual(self.session.calls[3][1]["json"]["message"],confirm_message("SK-AAAAAAAAAAAAAAAA"))
        self.assertNotIn("synthetic-token",json.dumps(result));self.assertNotIn("synthetic-file",json.dumps(result))

    def test_unknown_transport_and_exact_reject_no_implicit_retry(self):
        self.approve()
        self.session.responses=[Reply({"error":9}),Reply({"error":9},status=500),
            Reply(raw=b'{"error":0,"error":9}'), TimeoutError("do not log provider data"),
            Reply({"error":0,"data":{"user_id":"other","message_id":"synthetic-id"}})]
        outcomes=[]
        def worker(adapter,**kwargs):
            for _ in range(5):outcomes.append(adapter.send("990000000000000001",{"text":"Nội dung"}).state)
            return {"attempted":5}
        self.module.dispatch_configured(worker)
        self.assertEqual(outcomes,[REJECTED,UNCERTAIN,UNCERTAIN,UNCERTAIN,UNCERTAIN])
        self.assertEqual(len(self.session.calls),5)

    def test_plan_validation_before_first_send_and_no_silent_truncation(self):
        self.approve()
        file=b"document"
        summary=engine.Step("summary",{"text":"Nội dung"})
        attachment=engine.Step("invitation_file",file_digest=sha256(file).hexdigest())
        confirm=engine.Step("confirmation",confirm_message("SK-AAAAAAAAAAAAAAAA"))
        good=engine.Plan("key","990000000000000001",(summary,attachment,confirm),("giay-moi.pdf",file))
        self.assertIsNone(self.module.validate_plan(good))
        buttons=confirm.message["attachment"]["payload"]["buttons"]
        self.assertEqual([len(row["payload"].encode("utf-8")) for row in buttons],[26,24,26])
        over=confirm_message("SK-AAAAAAAAAAAAAAAA")
        over["attachment"]["payload"]["buttons"][0]["payload"]="é"*257  # 514 UTF-8 bytes
        bad_action=engine.Plan("key","990000000000000001",(summary,attachment,engine.Step("confirmation",over)),("giay-moi.pdf",file))
        self.assertEqual(self.module.validate_plan(bad_action),"provider_action_payload_limit")
        bad=engine.Plan("key","990000000000000001",(summary,attachment,confirm),("giay-moi.txt",file))
        self.assertEqual(self.module.validate_plan(bad),"provider_file_limit")
        oversized=engine.Plan("key","990000000000000001",(summary,attachment,confirm),
            ("giay-moi.docx",b"x"*(self.module.MAX_OA_FILE_BYTES+1)))
        self.assertEqual(self.module.validate_plan(oversized),"provider_file_limit")
        large=engine.Plan("key","990000000000000001",(engine.Step("summary",{"text":"x"*2001}),))
        self.assertEqual(self.module.validate_plan(large),"provider_text_limit")
        # Execute the exact store begin method/class in isolation, with a
        # fake locked current row. Invalid plan must become Needs review
        # BEFORE any Sending claim or provider invocation.
        tree=ast.parse(STORE_PATH.read_text())
        cls=next(x for x in tree.body if isinstance(x,ast.ClassDef) and x.name=="FrappeNoticeStore")
        hold=next(x for x in tree.body if isinstance(x,ast.ClassDef) and x.name=="Hold")
        holdfn=next(x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name=="_hold")
        now=datetime(2027,1,1,8)
        namespace={"frappe":self.fake,"now_datetime":lambda:now,"get_datetime":lambda x:x,
                   "a":types.SimpleNamespace(NOTICE="event"),"_event_plan":lambda *a:bad,
                   "_eligible_due":lambda row,when:True,"_intent":lambda *args:({},{"source":"current_intent","steps":[]}),
                   "audit":mock.Mock(),"d":d,"Claim":engine.Claim,"json":json}
        exec(compile(ast.Module(body=[hold,holdfn,cls],type_ignores=[]),str(STORE_PATH),"exec"),namespace)
        store=namespace["FrappeNoticeStore"](self.module.validate_plan)
        store._lock_context=mock.Mock(return_value=(types.SimpleNamespace(state="Planned",due_on=now,
            retry_requested_on=None,attempt_count=0,delivery_progress=None),None,None,None))
        store._write=mock.Mock()
        self.assertIsNone(store.begin(("event","N"),now,max_lateness_seconds=120))
        store._write.assert_called_once_with(("event","N"),{"state":"Needs review","evaluated_on":now,"verification_state":"Not attempted","failure_code":"provider_file_limit","retry_requested_on":None})
        namespace["_event_plan"]=lambda *args:bad_action
        store._write.reset_mock()
        self.assertIsNone(store.begin(("event","N"),now,max_lateness_seconds=120))
        store._write.assert_called_once_with(("event","N"),{"state":"Needs review","evaluated_on":now,"verification_state":"Not attempted","failure_code":"provider_action_payload_limit","retry_requested_on":None})
        self.request_module.Session.assert_not_called()

    def test_official_bounded_conversation_normalization_no_raw_or_arbitrary_get(self):
        import time
        self.approve();settings=self.module.approved_settings()
        now=time.time_ns()//1_000_000
        raw={"src":0,"time":now,"type":"text","message":"Nội dung","message_id":"exact-message",
             "from_id":990000000000000002,"to_id":"990000000000000001","from_avatar":"private omitted","links":["ignored"]}
        self.session.responses=[Reply({"error":0,"data":[raw]}),Reply({"error":0,"data":[raw,raw]})]
        page=self.module.conversation_page(settings,"990000000000000001",0,10)
        self.assertEqual(page["state"],"ok")
        self.assertEqual(page["items"],[{"src":0,"time":now,"type":"text","message":"Nội dung",
            "message_id":"exact-message","from_id":"990000000000000002","to_id":"990000000000000001"}])
        url,kw=self.session.calls[0]
        self.assertEqual(url,self.module.CONVERSATION_URL)
        self.assertEqual(json.loads(kw["params"]["data"]),{"user_id":990000000000000001,"offset":0,"count":10})
        self.assertFalse(kw["allow_redirects"]);self.assertTrue(kw["verify"]);self.assertFalse(self.session.trust_env)
        self.assertEqual(self.module.conversation_page(settings,"990000000000000001",10,10)["state"],"invalid_response")
        self.assertEqual(self.module.conversation_page(settings,"990000000000000001",91,10)["state"],"unavailable")
        self.assertEqual(self.module.conversation_page(settings,"990000000000000001",0,11)["state"],"unavailable")
        self.assertEqual(self.module.conversation_page(settings,"not-a-long",0,10)["state"],"unavailable")
        self.assertEqual(len(self.session.calls),2)

    def test_revoked_gate_after_first_success_stops_before_second_provider_request(self):
        self.approve()
        self.session.responses=[Reply({"error":0,"data":{"user_id":"990000000000000001","message_id":"synthetic-message"}})]
        outcomes=[]
        def worker(adapter,**kwargs):
            outcomes.append(adapter.send("990000000000000001",{"text":"Nội dung"}).state)
            self.conf["vptutq_event_notice_provider_approved"]=False
            outcomes.append(adapter.send("990000000000000001",{"text":"Lần sau"}).state)
            return {"attempted":2}
        self.module.dispatch_configured(worker)
        self.assertEqual(outcomes,[ACK,UNCERTAIN]);self.assertEqual(len(self.session.calls),1)


if __name__=="__main__":unittest.main()
