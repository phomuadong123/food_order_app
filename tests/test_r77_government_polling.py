"""Exact historical collision and truthful Gov wire-attempt diagnostics."""
import ast,re,time,sys,types,unittest
from collections import Counter
from unittest.mock import patch
from test_r77_government_integration import ROOT,load,S,Row,NOW,MS,sha256,g
from food_order_app.vptutq_events import domain as d

class Polling(unittest.TestCase):
    def test_legacy_collision_before_action_for_both_opaque_tokens(self):
        calls=[]; holds=[]; actor=Row(name="Map-A")
        def lookup(dt,filters,*args,**kwargs):
            calls.append((dt,filters,kwargs))
            return "legacy" if dt=="legacy" else None
        base=dict(schema="v1",account_key="a"*64,expected_actor="Map-A",expected_uid="22",oa_id="11",message_id="old-provider-id",src=1,from_id="22",to_id="11",time=MS,type="text",message="",requested_epoch_ms=MS,observed_epoch_ms=MS,ambiguous_time=False)
        n=load("vptutq_events/inbound.py",["_accept_timed","_receipt_key"],dict(TIMED_KEYS=set(base),HEX64=re.compile("[0-9a-f]{64}"),_message_id=lambda x:bool(x),canonical_uid=lambda x:bool(x),d=d,sha256=sha256,epoch_local=lambda x:NOW,now_datetime=lambda:NOW,oa_identity=S(inbound_actor=lambda *a,**k:actor),frappe=S(db=S(get_value=lookup)),TIMED_RECEIPT="timed",RECEIPT="legacy",a=S(insert=lambda dt,v:holds.append(v) or S(name="held"))))
        stub=types.ModuleType("food_order_app.vptutq_events.government_actions")
        stub.apply_verified_action=lambda *args:self.fail("action must not execute")
        with patch.dict(sys.modules,{stub.__name__:stub}):
            for token in ("#VPT1."+"a"*32,"#VPT1."+"b"*32):
                self.assertEqual(n["_accept_timed"](base|{"message":token})["reason"],"legacy_duplicate")
        self.assertEqual(len(holds),2)
        self.assertTrue(all(x["status"]=="Held" and "event" not in x for x in holds))
        self.assertEqual([x[1]["receipt_key"] for x in calls if x[0]=="legacy"],[d.digest(["oa-event-response-v1","old-provider-id"])]*2)
        self.assertTrue(all(x[2]["for_update"] for x in calls))

    def test_account_attempt_failure_reports_exact_count(self):
        settings=S(transport=g.MODE,oa_id="11"); state={"token":"fake","mode":"deny"}
        prod=types.ModuleType("food_order_app.vptutq_events.production_oa")
        prod.approved_settings=lambda:settings;prod.conversation_page=lambda *a:self.fail("conversation must not execute");prod._token=lambda s:state["token"]
        work=types.ModuleType("food_order_app.vptutq_events.government_worker");work.g=g
        class HTTP:
            def __init__(self,*a):self.calls=0
            def __call__(self,*a):
                if state["mode"]=="deny":raise ValueError()
                self.calls+=1
                if state["mode"]=="unknown":raise ValueError()
                return ({"error":0,"data":{"oa_id":"12","oa_type":4}},MS)
        work.FixedGovHttp=HTTP
        n=load("vptutq_events/inbound_polling.py",["scheduled_inbound"],dict(frappe=S(db=S(rollback=lambda:None,get_single_value=lambda *a:"Asia/Ho_Chi_Minh")),_tail_hours=lambda:48,time=time,POLL_BUDGET_SECONDS=10,Counter=Counter,_account=lambda s:"account"))
        with patch.dict(sys.modules,{prod.__name__:prod,work.__name__:work}):
            for mode,token,expected in (("deny",None,0),("deny","fake",0),("unknown","fake",1),("mismatch","fake",1)):
                state.update(mode=mode,token=token)
                self.assertEqual(n["scheduled_inbound"](),{"inbound_enabled":False,"reason":"poll_scope_unavailable","provider_calls":expected})

    def test_actual_wire_counter_preflight_and_unknown(self):
        f=ROOT/"vptutq_events/government_worker.py"
        node=next(n for n in ast.parse(f.read_text(encoding="utf8")).body if isinstance(n,ast.ClassDef) and n.name=="FixedGovHttp")
        state={"approved":False}; settings=S(transport=g.MODE)
        def wire(*a,**kw):raise IOError("synthetic unknown")
        n=dict(g=g,prod=S(approved_settings=lambda:settings if state["approved"] else None,_token=lambda s:"fake"),secure_oa=S(configure_session=lambda *a:True),frappe=S(),now_ms=lambda:MS)
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(f),"exec"),n)
        http=n["FixedGovHttp"](S(request=wire),settings,"fake")
        with self.assertRaises(g.Hold):http("GET",g.ACCOUNT_URL)
        self.assertEqual(http.calls,0); state["approved"]=True
        with self.assertRaises(IOError):http("GET",g.ACCOUNT_URL)
        self.assertEqual(http.calls,1)
