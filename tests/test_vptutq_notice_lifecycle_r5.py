"""Targeted R5 state/log/official retrieval contracts; no real IO."""
import ast
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
import time
import types
import unittest
from unittest import mock
from food_order_app.vptutq_events import domain as d,notice_engine as engine
from food_order_app import secure_oa
from food_order_app.vptutq_events.oa_contract import ACK,REJECTED,UNCERTAIN,Outcome,parse_command,confirm_message,command_text,ContractError

ROOT=Path(__file__).resolve().parents[1]/"food_order_app/vptutq_events"
UID="990000000000000001";OA="990000000000000002";FILE=b"private synthetic file"
ACCOUNT=d.digest(["vptutq-oa-account-v1","synthetic.test","config","app",OA])
NOTICE="VPTUTQ Event Notice";EVENT="VPTUTQ Event";LOG="VPTUTQ Notice Log"
# Load and retain the actual UTC zone before patch.dict(sys.modules):
# the Windows zoneinfo C extension must not be reimported in a temporary module map.
UTC_ZONE=ZoneInfo("UTC")

class Row(dict):
    __getattr__=dict.__getitem__
    __setattr__=dict.__setitem__

def load(name,path,patches):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules,{**patches,name:m}):spec.loader.exec_module(m)
    return m

class Harness:
    def __init__(self):
        self.now=datetime.now(timezone.utc).replace(tzinfo=None);self.epoch=time.time_ns()//1_000_000
        self.logs=[];self.commits=0
        self.profile=Row(name="G1",zalo_id=UID,oa_follower=1,real_name="Đại biểu Một",full_name="Đại biểu Một")
        self.parent=Row(name="E1",creator_zalo="O1",revision=1,title="Hội nghị",organizer="Văn phòng",
             starts_on=self.now+timedelta(hours=1),ends_on=self.now+timedelta(hours=2),response_deadline=self.now+timedelta(minutes=50),
             venue="Hội trường",summary="Nội dung gốc",preparation="Mang tài liệu",contact="Văn phòng",
             event_code="SK-AAAAAAAAAAAAAAAA",invitation_file="F1",attachment_digest=sha256(FILE).hexdigest())
        self.row=Row(name="N1",state="Planned",due_on=self.now,recipient_zalo="G1",notice_key="notice-key",
             event="E1",invitation="I1",kind="Guest",purpose="Invitation",milestone="creation",delivery_progress=None,
             attempt_count=0,failure_code=None,retry_requested_on=None,evaluated_on=None,verification_state=None,
             verification_attempt_count=0,verification_next_on=None,attempted_on=None,accepted_on=None,verified_on=None,completed_on=None)
        self.file=Row(name="F1",file_name="giay-moi.pdf",file_size=len(FILE),is_private=1,attached_to_doctype=EVENT,
             attached_to_name="E1",get_content=lambda:FILE)
        self.frappe=types.SimpleNamespace(db=types.SimpleNamespace(get_value=self.get_value,sql=mock.Mock(),
            set_value=self.set_value,commit=self.commit,rollback=lambda:None),get_doc=self.get_doc,conf={})
        utils=types.ModuleType("frappe.utils");utils.get_system_timezone=lambda:"UTC"
        self.audit=load("food_order_app.vptutq_events.notice_audit",ROOT/"notice_audit.py",{"frappe":self.frappe})
        site_time=self.audit.site_time
        def mock_site_time(epoch):
            with mock.patch.dict(sys.modules,{"frappe":self.frappe,"frappe.utils":utils}):return site_time(epoch)
        self.audit.site_time=mock_site_time
        tree=ast.parse((ROOT/"event_notifications.py").read_text())
        names={"Hold","_hold","_require","_recipient","_file","_event_steps","_event_plan","_meal_steps","_meal_plan","_confirmation","_invitation_confirmation",
               "_intent","_eligible_due","FrappeNoticeStore"}
        nodes=[x for x in tree.body if isinstance(x,(ast.ClassDef,ast.FunctionDef)) and x.name in names]
        identity_ast=ast.parse((ROOT/"oa_identity.py").read_text(encoding="utf8"))
        identity_node=next(x for x in identity_ast.body if isinstance(x,ast.FunctionDef) and x.name=="recipient")
        scope={"frappe":self.frappe,"secure_oa":secure_oa,"_binding":lambda name:[],"legacy_allowed":lambda raw:raw==UID}
        exec(compile(ast.Module(body=[identity_node],type_ignores=[]),str(ROOT/"oa_identity.py"),"exec"),scope)
        self.resolve_recipient=mock.Mock(wraps=scope["recipient"])
        ns={"frappe":self.frappe,"secure_oa":secure_oa,"oa_identity":types.SimpleNamespace(recipient=self.resolve_recipient),"get_datetime":lambda v:v if isinstance(v,datetime) else datetime.fromisoformat(v),
            "now_datetime":lambda:self.now,"a":types.SimpleNamespace(EVENT=EVENT,GUEST="VPTUTQ Event Guest",NOTICE=NOTICE),
            "events":types.SimpleNamespace(_deadline=lambda e:e.response_deadline),"d":d,"audit":self.audit,
            "MEAL_NOTICE":"VPTUTQ Meal Notice","TABLES":(NOTICE,"VPTUTQ Meal Notice"),"FIELDS":(),"production_origin":lambda:"https://vptutq.test",
            "access":types.SimpleNamespace(auth_path=lambda c:"/auth?conference="+c),"native":types.SimpleNamespace(),
            "Step":engine.Step,"Plan":engine.Plan,"Claim":engine.Claim,"Outcome":Outcome,"ACK":ACK,"REJECTED":REJECTED,
            "UNCERTAIN":UNCERTAIN,"confirm_message":confirm_message,"command_text":command_text,"sha256":sha256,"json":json,"timedelta":timedelta}
        from food_order_app import person_names
        ns["person_names"]=person_names
        exec(compile(ast.Module(body=nodes,type_ignores=[]),str(ROOT/"event_notifications.py"),"exec"),ns)
        self.store=ns["FrappeNoticeStore"](account_key=ACCOUNT)
        self.store._lock_context=lambda ref:(self.row,self.profile,self.parent,None)
        self.store._get=lambda ref:self.row
        self.ref=(NOTICE,"N1")
    def get_value(self,tab,filters,fields,**kwargs):
        if tab==LOG:
            found=[r for r in self.logs if (r.name==filters if isinstance(filters,str) else all(r.get(k)==v for k,v in filters.items()))]
            if not found:return None
            return found[0].get(fields) if isinstance(fields,str) else Row({k:found[0].get(k) for k in fields})
        if tab=="VPTUTQ Event Guest":
            if fields==("guest_name","guest_name_source"):return Row(guest_name="Đại biểu Một",guest_name_source=None)
            if fields=="name":return "I1"
        if tab=="File":return Row({k:self.file.get(k) for k in fields})
        raise AssertionError("unexpected fake read")
    def get_doc(self,doctype,name=None,**kwargs):
        if doctype=="File":return self.file
        if isinstance(doctype,dict) and doctype["doctype"]==LOG:
            row=Row(doctype);row.name=f"L{len(self.logs)+1}"
            def insert(**kw):
                assert not any(x.log_key==row.log_key for x in self.logs)
                self.logs.append(row);return row
            row.insert=insert;return row
        raise AssertionError("unexpected fake doc")
    def set_value(self,tab,name,values):assert tab==NOTICE and name=="N1";self.row.update(values)
    def commit(self):self.commits+=1
    def adapter(self,states=None):
        calls=[];states=list(states or [ACK,ACK,ACK]);epoch=self.epoch
        class Adapter:
            def _out(self,step,uid,file=False):
                calls.append(step);state=states.pop(0)
                return Outcome(state,"msg-"+step if state==ACK else None,uid if state==ACK else None,
                     epoch+len(calls) if not(file and state==REJECTED) else None,epoch+len(calls) if file else None)
            def send(self,uid,message):return self._out("confirmation" if message.get("attachment") else "summary",uid)
            def send_file(self,uid,name,body):
                assert name=="giay-moi.pdf" and body==FILE
                return self._out("invitation_file",uid,True)
        return Adapter(),calls
    def run(self,a):return engine.dispatch(self.store,self.ref,a,self.now,max_lateness_seconds=120,clock=lambda:self.now)
    def rows(self,claim):
        evaluation=json.loads(self.logs[0].intent_snapshot)
        steps={s["name"]:s for s in evaluation["steps"]}
        return [{"message_id":item["message_id"],"src":0,"from_id":OA,"to_id":UID,
                 "time":self.epoch+100,"type":"link" if step=="invitation_file" else "text",
                 "message":steps[step].get("message",{}).get("text")} for step,item in claim["steps"].items()]

class LifecycleTests(unittest.TestCase):
    def verifier(self):
        fake=types.SimpleNamespace();requests=types.ModuleType("requests");requests.Session=mock.Mock(side_effect=AssertionError("no network"))
        release=types.ModuleType("food_order_app.release_policy");release.production_origin=lambda:None
        return load("food_order_app.vptutq_events.production_oa",ROOT/"production_oa.py",
                {"frappe":fake,"requests":requests,"food_order_app.release_policy":release})
    def test_offline_evaluation_exact_immutable_and_next_tick(self):
        h=Harness();self.assertTrue(h.store.evaluate_offline(h.ref,h.now,"provider_unconfigured"))
        self.assertEqual((h.row.state,h.row.verification_state,h.row.attempt_count),("Not sent","Unconfigured",0))
        self.assertEqual(h.row.evaluated_on,h.now);self.assertIsNone(h.row.attempted_on);self.assertIsNone(h.row.verified_on)
        self.assertEqual(len(h.logs),4);log=h.logs[0];content=json.loads(log.intent_snapshot)
        self.assertEqual([x.step for x in h.logs[1:]],["summary","invitation_file","confirmation"])
        self.assertTrue(all(x.outcome=="Unconfigured" and x.attempted_on is None for x in h.logs))
        self.assertEqual((log.recipient_uid,log.recipient_name,log.due_on,log.observed_on),(UID,"Đại biểu Một",h.now,h.now))
        self.assertEqual([x["name"] for x in content["steps"]],["summary","invitation_file","confirmation"])
        self.assertIn("Nội dung gốc",content["steps"][0]["message"]["text"])
        self.assertEqual(content["steps"][1]["file"]["sha256"],sha256(FILE).hexdigest())
        h.parent.summary="Changed";self.assertFalse(h.store.evaluate_offline(h.ref,h.now,"provider_unconfigured"))
        self.assertEqual(len(h.logs),4);self.assertNotIn("Changed",h.logs[0].intent_snapshot)
    def test_ack_only_pending_then_exact_all_verified(self):
        h=Harness();a,calls=h.adapter();self.assertEqual(h.run(a),"pending_verification")
        self.assertEqual(calls,["summary","invitation_file","confirmation"])
        h.resolve_recipient.assert_any_call(h.profile,require_account=True)
        self.assertEqual(h.row.state,"Pending verification");self.assertIsNone(h.row.completed_on)
        self.assertEqual([r.phase for r in h.logs],["Evaluation"]*4+["Claim","Result"]*3)
        claim=h.store.claim_verification(h.ref,h.now);self.assertIsNone(h.row.verification_next_on);self.assertIsNone(h.store.claim_verification(h.ref,h.now))
        v=self.verifier();rows=h.rows(claim)
        result=v.match_conversation_records(OA,UID,claim["steps"],lambda o,c:{"state":"ok","items":rows,"short":True,"observed_epoch_ms":h.epoch+1000})
        self.assertTrue(all(x["verified"] for x in result.values()))
        self.assertEqual(result["invitation_file"]["basis"],"record_only_attachment")
        self.assertEqual(result["confirmation"]["basis"],"record_and_text_template_not_exposed")
        self.assertTrue(h.store.finish_verification(h.ref,claim,result,h.now))
        self.assertEqual((h.row.state,h.row.verification_state,h.row.completed_on),("Sent","Verified success",h.now))
        self.assertIsNone(h.store.claim_verification(h.ref,h.now+timedelta(minutes=1)))
        self.assertEqual(h.run(a),"not_claimed");self.assertEqual(len(calls),3)
    def test_mismatch_bounded_three_checks_and_no_repeat_send(self):
        h=Harness();a,calls=h.adapter();h.run(a);v=self.verifier()
        example=h.store._progress(h.row)["receipts"];rows=h.rows({"steps":example})
        summary=next(x for x in rows if x["message_id"]=="msg-summary");summary["time"]=h.epoch
        file=next(x for x in rows if x["message_id"]=="msg-invitation_file");file["type"]="file"
        result=v.match_conversation_records(OA,UID,example,lambda o,c:{"state":"ok","items":rows,"short":True,"observed_epoch_ms":h.epoch+1000})
        self.assertEqual(result["summary"]["reason"],"verification_time_mismatch")
        self.assertEqual(result["invitation_file"]["reason"],"verification_type_mismatch")
        for field,value,reason in (("to_id","990000000000000099","verification_recipient_mismatch"),
            ("message","wrong","verification_content_mismatch"),("time",h.epoch+1001,"verification_time_mismatch")):
            claim=h.store.claim_verification(h.ref,h.now);rows=h.rows(claim)
            summary=next(x for x in rows if x["message_id"]=="msg-summary");summary[field]=value
            result=v.match_conversation_records(OA,UID,claim["steps"],lambda o,c:{"state":"ok","items":rows,"short":True,"observed_epoch_ms":h.epoch+1000})
            self.assertEqual(result["summary"]["reason"],reason);h.store.finish_verification(h.ref,claim,result,h.now)
            self.assertEqual(h.row.state,"Pending verification");self.assertIsNone(h.store.claim_verification(h.ref,h.now))
            h.now+=timedelta(seconds=60)
        self.assertIsNone(h.row.verification_next_on);self.assertEqual(len(calls),3)
    def test_failed_only_retry_and_file_upload_not_message_send(self):
        h=Harness();a,calls=h.adapter([ACK,REJECTED]);self.assertEqual(h.run(a),"failed")
        failed=next(r for r in h.logs if r.phase=="Result" and r.outcome=="Failed confirmed")
        blocked=next(r for r in h.logs if r.phase=="Result" and r.step=="confirmation")
        self.assertEqual((blocked.outcome,blocked.reason_code,blocked.attempted_on,blocked.accepted_on),("Not attempted","prior_step_blocked",None,None))
        self.assertIsNotNone(failed.upload_attempted_on);self.assertIsNone(failed.attempted_on);self.assertEqual(h.run(a),"not_claimed")
        h.row.update(state="Planned",retry_requested_on=h.now)
        b,retry=h.adapter([ACK,ACK]);self.assertEqual(h.run(b),"pending_verification")
        self.assertEqual(calls,["summary","invitation_file"]);self.assertEqual(retry,["invitation_file","confirmation"])
        h2=Harness();u,uc=h2.adapter([UNCERTAIN]);self.assertEqual(h2.run(u),"needs_review")
        self.assertEqual(h2.run(u),"not_claimed");self.assertEqual(uc,["summary"]);self.assertIsNone(h2.row.completed_on)
    def test_bound_account_change_and_legacy_partial_hold(self):
        for unbound in (False,True):
            h=Harness();a,calls=h.adapter([ACK,REJECTED]);self.assertEqual(h.run(a),"failed")
            progress=json.loads(h.row.delivery_progress)
            self.assertEqual(progress["account_key"],ACCOUNT)
            self.assertEqual(progress["receipts"]["summary"]["account_key"],ACCOUNT)
            self.assertTrue(all(r.account_key==ACCOUNT for r in h.logs))
            if unbound:
                progress.pop("account_key");progress["receipts"]["summary"].pop("account_key")
                h.row.delivery_progress=d.canonical(progress)
            else:h.store._account_key="b"*64
            self.assertIsNone(h.store.claim_verification(h.ref,h.now))
            self.assertIsNone(h.row.verification_next_on)
            expected="provider_account_unbound" if unbound else "provider_account_changed"
            self.assertTrue(any(r.phase=="Verification" and r.reason_code==expected and r.verified_on is None for r in h.logs))
            h.row.update(state="Planned",retry_requested_on=h.now)
            b,retry=h.adapter([ACK,ACK]);self.assertEqual(h.run(b),"not_claimed")
            self.assertEqual((calls,retry),(["summary","invitation_file"],[]))
            self.assertTrue(any(r.phase=="Evaluation" and r.reason_code==expected for r in h.logs))
    def test_per_notice_worker_exception_isolated_without_replay(self):
        h=Harness()
        h.store.due=lambda now,limit:[("VPTUTQ Event Notice","broken"),h.ref]
        begin=h.store.begin
        def selective(ref,*args,**kwargs):
            if ref[1]=="broken":raise RuntimeError("private error detail")
            return begin(ref,*args,**kwargs)
        h.store.begin=selective
        isolated=[]
        # Use actual class-defined isolation path selector; mocked row store
        # distinguishes malformed notice from the healthy next ref.
        h.store.isolate_exception=lambda ref:isolated.append(ref)
        a,calls=h.adapter()
        result=engine.run_due(h.store,a,h.now,max_lateness_seconds=120,clock=lambda:h.now)
        self.assertEqual(isolated,[("VPTUTQ Event Notice","broken")])
        self.assertEqual(result["outcomes"],{"notice_worker_interrupted":1,"pending_verification":1})
        self.assertEqual(calls,["summary","invitation_file","confirmation"])
    def test_scoped_filter_enums_actual_columns_and_legacy_failure(self):
        h=Harness()
        for basis,column in (("planned","due_on"),("evaluated","evaluated_on"),("attempted","attempted_on"),
                             ("accepted","accepted_on"),("verified","verified_on")):
            sql,params=h.audit.list_filters("all","all","Khách","2027-01-01","2027-01-02","creation",
                recipient_sql="i.guest_name",date_basis=basis,kind="Guest",purpose="Invitation")
            self.assertIn("n."+column+" >= %s",sql);self.assertIn("n."+column+" < %s",sql)
            self.assertIn("n.kind=%s",sql);self.assertIn("n.purpose=%s",sql)
            self.assertEqual(params,("%Khách%","2027-01-01 00:00:00","2027-01-03 00:00:00","Guest","Invitation","creation"))
        sql,params=h.audit.list_filters("all","all","","","",None,recipient_sql="i.guest_name",
            date_basis="verified",kind="Guest",purpose="Meal reminder",meal=True)
        self.assertNotIn("n.kind",sql);self.assertNotIn("n.purpose",sql)
        for args in ({"date_basis":"n.raw"},{"kind":"other"},{"purpose":"other"},{"kind":"Creator","meal":True}):
            with self.assertRaises(d.Invalid):h.audit.list_filters("all","all","","","",None,recipient_sql="i.guest_name",**args)
        h.row.update(state="Failed",verification_state=None,failure_code="provider_rejected",recipient_name="Đại biểu",
            verification_checked_on=None)
        projected=h.audit.list_row(h.row,can_retry=True)
        self.assertEqual(projected["verification_state"],"Failed confirmed");self.assertTrue(projected["can_retry"])
        h.row.update(state="Sent",verification_state=None)
        self.assertEqual(h.audit.list_row(h.row,can_retry=True)["verification_state"],"Legacy unverified")

    def test_past_cancelled_log_and_full_substitute(self):
        for state in ("Needs review","Cancelled"):
            h=Harness();h.row.state=state;h.row.due_on=h.now-timedelta(hours=1)
            self.assertTrue(h.store.evaluate_offline(h.ref,h.now,"provider_unconfigured"))
            self.assertEqual((h.row.state,h.row.verification_state,h.row.attempt_count),(state,"Not attempted",0))
            if state=="Cancelled":
                self.assertEqual(h.logs[0].reason_code,"cancelled_source_unavailable")
                self.assertEqual(json.loads(h.logs[0].intent_snapshot),{"source":"source_unavailable","steps":[
                    {"name":"summary"},{"name":"invitation_file"},{"name":"confirmation"}]})
                self.assertTrue(all("Nội dung gốc" not in (r.intent_snapshot or "") for r in h.logs))
        code="SK-AAAAAAAAAAAAAAAA"
        self.assertTrue(parse_command(code+" DUTHAY",expected_code=code)["needs_substitute_details"])
        self.assertEqual(parse_command(code+" DUTHAY Nguyễn Ánh | Văn phòng",expected_code=code)["substitute_organization"],"Văn phòng")
        for text in (code+" DUTHAY a | b | c",code+" DUTHAY a | ",code+" THAMDU extra",code+" DUTHAY a\u0085 | b"):
            with self.assertRaises(ContractError):parse_command(text,expected_code=code)
        self.assertIn(code+" DUTHAY <Họ tên> | <Đơn vị>",confirm_message(code)["text"])
if __name__=="__main__":unittest.main()
