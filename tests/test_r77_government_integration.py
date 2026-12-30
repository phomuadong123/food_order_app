"""R77 source integration: actual production routines, injected native/provider fakes only."""
import ast
import json
import pathlib
import unittest
from datetime import datetime,timedelta
from types import SimpleNamespace as S
from hashlib import sha256
from food_order_app.vptutq_events import government_reply_contract as g

ROOT=pathlib.Path(__file__).resolve().parents[1]/"food_order_app"
NOW=datetime(2026,12,30,8)
MS=1798592400000
class Row(dict):
    __getattr__=dict.__getitem__

def load(file,names,namespace):
    tree=ast.parse((ROOT/file).read_text(encoding="utf8"))
    wanted=set(names)
    nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in wanted]
    assert {n.name for n in nodes}==wanted
    ns={"__name__":"r77_test","__package__":"food_order_app.vptutq_events","json":json,"datetime":datetime,**namespace}
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(file),"exec"),ns)
    return ns

class Integration(unittest.TestCase):
    def test_event_button_projection_removes_private_hashes(self):
        tokens={choice:"#VPT1."+n*32 for choice,n in zip(g.EVENT_CHOICES,"abc")}
        message=g.redacted_message("Formal invitation",{k:g.action_hash(v) for k,v in tokens.items()},mode="oa.query.hide",kind="event")
        snapshot={"steps":[{"name":"confirmation","message":message},{"name":"invitation_file","file":{"file_id":"private-file","name":"synthetic.pdf"}}]}
        row=Row(name="audit",phase="Evaluation",step="",attempt_no=1,verification_round=0,recipient_name="Synthetic",recipient_zalo="Map-A",notice_id="Notice-A",notice_type="Event",due_on=NOW,observed_on=NOW,outcome="Ready",reason_code="",content_sha256="x",provider_message_id="private-provider",verification_basis="",provider_message_time="",attempted_on=None,upload_attempted_on=None,accepted_on=None,verified_on=None,intent_snapshot=json.dumps(snapshot))
        public=load("vptutq_events/notice_audit.py",["public_row"],{"site_time":lambda n:NOW})["public_row"](row)
        buttons=public["content"]["steps"][0]["message"]["attachment"]["payload"]["buttons"]
        self.assertEqual(buttons,[{"type":"gov.native.action","title":g.CHOICES[c]} for c in g.EVENT_CHOICES])
        dumped=json.dumps(public); self.assertNotIn("binding_hash",dumped); self.assertNotIn("private-file",dumped); self.assertNotIn("private-provider",dumped)
        self.assertIn("binding_hash",row.intent_snapshot)

    def test_verified_action_requires_exact_actor_account_and_activated_binding(self):
        data={"account_key":"a"*64,"oa_id":"11","expected_actor":"A","expected_uid":"22","time":MS}
        actor=Row(name="A")
        good=Row(actor_zalo="A",account_key="a"*64,recipient_hash=g.digest("22"),activated_on=NOW,provider_message_hash="b"*64,sent_epoch_ms=str(MS-1),scope_kind="Meal")
        state={"row":good}; calls=[]; settings=S(transport=g.MODE,oa_id="11")
        ns=load("vptutq_events/government_actions.py",["apply_verified_action"],{"g":g,
             "b":S(private_worker=lambda:None,lookup_action=lambda p:state["row"]),"prod":S(approved_settings=lambda:settings,account_key=lambda s:"a"*64),
             "access":S(profile=lambda *a,**kw:actor,eligible=lambda p:True),"_meal":lambda *a:calls.append("meal") or "ok", "_event":lambda *a:calls.append("event") or "ok"})
        f=ns["apply_verified_action"]
        for changed,why in (({"actor_zalo":"Other"},"gov_action_not_authorized"),({"recipient_hash":g.digest("23")},"gov_action_not_authorized"),({"account_key":"c"*64},"gov_action_not_authorized"),({"activated_on":None},"gov_action_not_activated"),({"sent_epoch_ms":str(MS+1)},"gov_action_not_activated")):
            state["row"]=Row(good|changed); self.assertEqual(f(data,actor,{},lambda reason,*args:reason,{}),why)
        self.assertFalse(calls)
        state["row"]=good; self.assertEqual(f(data,actor,{},lambda reason,*args:reason,{}),"ok"); self.assertEqual(calls,["meal"])
        bad=dict(data,oa_id="12"); self.assertEqual(f(bad,actor,{},lambda reason,*args:reason,{}),"gov_transport_unapproved")

    def test_meal_exact_child_cutoff_and_no_manager_override(self):
        actor=Row(name="Map-A"); child=Row(name="child1"); conf=Row(name="conf",meals=[child,Row(name="child2")],deadline=NOW+timedelta(minutes=5),registration_starts_on=NOW-timedelta(minutes=5))
        invite=Row(name="invit",zalo_user="Map-A",guest_name="Synthetic",answers={"child2":"no"}); binding=Row(name="binding",choice="DONGY",conference="conf",conference_invitation="invit",conference_meal="child1",event=None,notice_key="notice")
        data={"account_key":"a"*64,"expected_uid":"22","time":1,"observed_epoch_ms":2,"requested_epoch_ms":3,"ambiguous_time":False}
        state={"latest":None,"clock":NOW,"occurred":NOW-timedelta(seconds=10),"scope":True}; changes=[]; receipts=[]
        native=S(_conference=lambda *a:conf,_invitation=lambda *a:invite,_state=lambda *a:"OPEN",OPEN="OPEN",_data=lambda a,b:a,
                 _save_answers=lambda *a,**kw:changes.append((a,kw)))
        ns=load("vptutq_events/government_actions.py",["_meal"],{"native":native,"g":g,"a":S(EVENT_MEAL="event meal",insert=lambda _,v:receipts.append(v) or S(name="receipt")),
           "b":S(meal_scope=lambda **kw:({},NOW-timedelta(minutes=3)),_same_scope=lambda *a:state["scope"]),"d":S(canonical=lambda x:x),
           "inbound":S(epoch_local=lambda x:state["occurred"] if x==1 else NOW-timedelta(seconds=2) if x==2 else NOW-timedelta(seconds=3),TIMED_RECEIPT="receipt"),
           "frappe":S(db=S(get_value=lambda *a,**kw:None)),"get_datetime":lambda x:x,"now_datetime":lambda:state["clock"],"_meal_last":lambda *a:state["latest"]})
        f=ns["_meal"]; hold=lambda reason,*a:reason
        self.assertEqual(f(data,actor,{"receipt_key":"digest"},hold,{},Row(binding|{"conference_meal":"missing"})),"gov_recipient_scope")
        state["scope"]=False; self.assertEqual(f(data,actor,{"receipt_key":"digest"},hold,{},binding),"gov_binding_changed")
        state["scope"]=True; state["latest"]=NOW-timedelta(seconds=5)
        self.assertEqual(f(data,actor,{"receipt_key":"digest"},hold,{},binding),"out_of_order")
        state["latest"]=None; state["clock"]=conf.deadline
        self.assertEqual(f(data,actor,{"receipt_key":"digest"},hold,{},binding),"evaluated_after_cutoff")
        self.assertFalse(changes); self.assertFalse(receipts)
        state["clock"]=NOW
        answer=f(data,actor,{"receipt_key":"digest"},hold,{},binding)
        self.assertEqual(answer["status"],"recorded"); self.assertEqual(len(changes),1)
        args,kwargs=changes[0]; self.assertEqual(args[2],{"child1":"yes"}); self.assertEqual(args[3],"Zalo OA"); self.assertEqual(kwargs["oa_witness"]["actor"],actor); self.assertEqual(kwargs["oa_witness"]["child"],"child1")
        self.assertEqual(receipts[0]["after_response"],{"child1":"yes"})

    def test_standalone_history_private_projection_never_confirms_partial(self):
        # The prior package imports native Frappe. Extract actual public
        # projection with only a deterministic mocked timestamp conversion.
        import sys,types,re
        audit_name="food_order_app.vptutq_events.notice_audit"; old=sys.modules.get(audit_name)
        stub=types.ModuleType(audit_name); stub.site_time=lambda value: NOW+timedelta(seconds=(value-MS)/1000) if type(value) is int else None
        sys.modules[audit_name]=stub
        try:
            ns=load("conference/notifications.py",["public_delivery_details"],{"re":re,"QUEUED":"Queued","SENDING":"Sending","UNLINKED":"Unlinked","DELIVERED":"Delivered","DELIVERY_FAILED":"Failed","_notice_text":lambda s,*args:s or ""})
            data={"transport":g.MODE,"recipient":"Synthetic","message":"Conference meal confirmation","delivery":{"state":"verified","verified":True,"attempted":True,"attempted_epoch_ms":MS,"provider_message_time":MS+1000},
            "gov_steps":[{"child":"raw-child-id","meal_date":"2026-12-30","period":"Lunch","venue":"Hall","state":"verified","attempted_ms":MS,"provider_message_time":MS+1000,"provider_message_id":"raw-provider-id","action_hashes":"raw-hashes"},{"child":"other","meal_date":"2026-12-30","period":"Dinner","state":"uncertain"}]}
            public=ns["public_delivery_details"](data,"Delivered"); n=public["notification"]
            self.assertFalse(n["verified"]); self.assertIsNone(n["provider_on"]); self.assertEqual(len(n["meals"]),2)
            self.assertTrue(n["meals"][0]["verified"]); self.assertFalse(n["meals"][1]["verified"])
            dump=json.dumps(public); self.assertNotIn("raw-child-id",dump); self.assertNotIn("raw-provider-id",dump); self.assertNotIn("raw-hashes",dump)
        finally:
            if old is None:sys.modules.pop(audit_name,None)
            else:sys.modules[audit_name]=old

    def test_event_scope_normalized_duplicate_requests_hold(self):
        profile=S(name="Map-A"); event=S(name="Event-A",title="Conference  A"); rows=[S(name="Event-A",title="Conference  A")]
        ns=load("vptutq_events/government_bindings.py",["unique_event_request"],{"g":g,"frappe":S(db=S(sql=lambda *a,**kw:rows))})
        f=ns["unique_event_request"]; f(profile,event,NOW)
        rows.append(S(name="Event-B",title="conference a"))
        with self.assertRaisesRegex(g.Hold,"gov_request_ambiguous"):f(profile,event,NOW)
        rows[:]=[S(name="another",title="other")]*201
        with self.assertRaisesRegex(g.Hold,"gov_request_ambiguous"):f(profile,event,NOW)

    def test_durable_file_first_and_unknown_or_partial_no_confirmation(self):
        # Actual orchestration, fixed synthetic provider adapter and store.
        steps=[S(name="invitation_file",file_digest=sha256(b"%PDF-1.4").hexdigest()),S(name="confirmation",file_digest=None,message={"text":"confirm"})]
        plan=S(steps=steps,send_before=NOW+timedelta(minutes=5),recipient="22",file=("x.pdf",b"%PDF-1.4"))
        context=S(); settings=S(max_lateness_seconds=60,government_button_mode="oa.query.hide",oa_id="11")
        for scenario in ("success","file_held","file_unknown","file_unverified","claimed_file_unverified"):
            calls=[]; result={"file":scenario}; prior=("invitation_file",) if scenario=="claimed_file_unverified" else ()
            claim=S(plan=plan,acknowledged=prior)
            class Store:
                def __init__(self,s):self.context=context;self.wait=None;self.recovery=False
                def prepare(self,ref):calls.append("prepare")
                def begin(self,*a,**kw):return claim
                def claim_step(self,c,s,n):calls.append("claim:"+s);return True
                def _get(self,ref):return {}
                def _progress(self,row):return {"receipts":{"invitation_file":{"message_id":"previous","verified":False}} if prior else {}}
                def current(self,*a):return True
                def held(self,*a):calls.append("held")
                def resolve(self,*a):return "private"
                def stop_after_file(self,*a):calls.append("stop")
                def finish_outcome(self,c,step,outcome,n):calls.append("durable:"+step+":"+outcome.state);return True
            class Http:
                def __init__(self,*a):pass
                def __call__(self,*a):return {"error":0,"data":{"oa_id":"11","oa_type":4}},MS
                def approved(self):return True
            class Adapter:
                def __init__(self,*a):pass
                def send_file(self,*a,**kw):
                    calls.append("send:file"); s=result["file"]
                    return g.Result("held","gov_quota_insufficient") if s=="file_held" else g.Result("uncertain","gov_response_unknown") if s=="file_unknown" else g.Result("acknowledged","gov_provider_ack","file-1","22",MS)
                def send(self,*a,**kw):calls.append("send:confirmation");return g.Result("acknowledged","gov_provider_ack","confirm-1","22",MS)
            # Use the real ACK/account proof object and result types but no
            # network. Only injected adapter and materialisation are mocked.
            gov=S(**vars(g)); gov.ReplyTransport=Adapter; gov.materialize_message=lambda *a,**kw:{"text":"confirm"}
            ns=load("vptutq_events/government_worker.py",["_run_one"],{"GovStore":Store,"FixedGovHttp":Http,"g":gov,"now_datetime":lambda:NOW,"now_ms":lambda:MS,"sha256":sha256,
                  "frappe":S(db=S(rollback=lambda:None)),"ACK":"ack","REJECTED":"reject","UNCERTAIN":"unknown","Outcome":lambda state,*a:S(state=state),
                  "_verify_file":lambda *a:calls.append("verify:file") or scenario!="file_unverified"})
            got=ns["_run_one"](settings,None,"synthetic-token",("notice",1))
            if scenario=="success":
                self.assertEqual(got,"pending_verification"); self.assertEqual(calls,["prepare","claim:invitation_file","send:file","durable:invitation_file:ack","verify:file","claim:confirmation","send:confirmation","durable:confirmation:ack"])
            else:
                self.assertNotIn("send:confirmation",calls)
                if scenario=="claimed_file_unverified":self.assertNotIn("send:file",calls)

if __name__=="__main__":unittest.main()
