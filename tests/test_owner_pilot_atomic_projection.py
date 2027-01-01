"""Actual native projection helper tested against synthetic native-shaped rows.
No Frappe, provider, filesystem mutation, or credential.
"""
import copy,datetime as dt,types,unittest
from unittest.mock import Mock,patch
from food_order_app import vptutq_events as pkg
from food_order_app.vptutq_events import owner_pilot_atomic_native as native,owner_pilot_atomic_contract as c,domain as d
import test_owner_pilot_atomic_contract as fixtures
E=fixtures.NOW
class Row(dict):
 def __getattr__(self,k):return self[k]
def time(v):return v if isinstance(v,dt.datetime)else dt.datetime.fromisoformat(v)
class Project(unittest.TestCase):
 def setUp(self):
  f=fixtures.AtomicContract();f.setUp();self.f=f;self.i=f.i;self.w=f.w;self.owner=Row(name=f.i["owner_name"],zalo_id="synthetic")
  self.uid="990000000000000001"
  # Test fixture signed owner hash must equal projected recipient.
  self.i=copy.deepcopy(f.i);self.i["oa_uid_hash"]=native.sha(self.uid.encode())
  self.ev=Row(name=self.w["event"]["object_id"],creator_zalo=self.owner.name,creation_key=d.digest(["event-create-v1",self.owner.name,self.i["request_id"]]),
    ends_on=time(f.b["metadata"]["ends_on"]),creation=time(self.w["event_creation"]),title=f.b["metadata"]["title"],invitation_file="private-file")
  self.link=Row(name="linked-meal",event=self.ev.name,conference=self.w["meal"]["object_id"],ended_on=None,meal_ends_on=time(f.b["meals"][0]["meal_ends_on"]))
  self.conf=Row(name=self.link.conference,deadline=time(self.w["meal"]["cutoff"]),conference_name=f.b["meals"][0]["title"])
  self.guest=Row(name=self.w["event"]["invitation_id"],zalo_user=self.owner.name,is_current=1)
  self.mi=Row(name=self.w["meal"]["invitation_id"]);self.meal=Row(name=self.w["meal"]["child_id"])
  zero=dict(attempt_count=0,evaluated_on=None,completed_on=None,delivery_progress="{}",state="Planned")
  self.en=Row(name=self.w["event"]["notice_ref"][1],invitation=self.guest.name,notice_key=self.w["event"]["notice_key"],kind="Guest",purpose="Invitation",milestone="creation",recipient_zalo=self.owner.name,
    creation=time(self.w["event_notice_creation"]),due_on=time(self.w["event"]["due"]),**zero)
  self.mn=Row(name=self.w["meal"]["notice_ref"][1],invitation=self.mi.name,notice_key=self.w["meal"]["notice_key"],event_meal=self.link.name,recipient_zalo=self.owner.name,
    creation=time(self.w["meal_notice_creation"]),due_on=time(self.w["meal"]["due"]),**zero)
  self.recap=Row(name="creator-recap",kind="Creator",purpose="Recap",milestone="creation",recipient_zalo=self.owner.name,invitation=None,**zero)
  self.file=Row(name=self.ev.invitation_file,attached_to_doctype="VPTUTQ Event",attached_to_name=self.ev.name,is_private=1,file_name=f.file[0],file_size=len(f.file[1]),get_content=lambda:f.file[1])
  self.extra=[]
  self.fr=types.SimpleNamespace(db=types.SimpleNamespace(sql=Mock(side_effect=self.sql)),get_doc=Mock(side_effect=self.doc))
  self.a=types.SimpleNamespace(EVENT="VPTUTQ Event",GUEST="VPTUTQ Event Guest",NOTICE="VPTUTQ Event Notice",EVENT_MEAL="VPTUTQ Event Meal")
  evmod=types.SimpleNamespace(_event=Mock(return_value=self.ev),_deadline=Mock(return_value=time(self.w["event"]["cutoff"])))
  notmod=types.SimpleNamespace(MEAL_NOTICE="VPTUTQ Meal Notice",_file=Mock(return_value=f.file))
  self.notmod=notmod
  work=types.SimpleNamespace(_zero_attempt=Mock(return_value=True),_event_invite=Mock(return_value=self.guest),_meal_invite=Mock(return_value=(self.mi,self.meal)))
  def scope(tag):
   z=self.w[tag];return {"notice_key":z["notice_key"],"response_epoch":z["response_epoch"],"recipient_hash":self.i["oa_uid_hash"],"actor_zalo":self.owner.name,
    "account_key":self.i["account_key"],"cutoff":time(z["cutoff"])},time(z["activation"])
  bind=types.SimpleNamespace(event_scope=Mock(return_value=scope("event")),meal_scope=Mock(return_value=scope("meal")),
    unique_event_request=Mock(),unique_meal_request=Mock(),purpose_key=Mock(side_effect=lambda sc,p:self.w["event"]["purpose_key"]if sc["notice_key"]==self.en.notice_key else self.w["meal"]["purpose_key"]))
  conference_api=types.SimpleNamespace(_conference=Mock(return_value=self.conf),_state=Mock(return_value="Open"),OPEN="Open",SCHEDULED="Scheduled")
  conference=types.ModuleType("food_order_app.conference");conference.api=conference_api
  for k,v in (("api",self.a),("event_service",evmod),("event_notifications",notmod),("government_worker",work),("government_bindings",bind)):
   p=patch.object(pkg,k,v,create=True);p.start();self.addCleanup(p.stop)
  p=patch.dict(__import__("sys").modules,{"food_order_app.conference":conference});p.start();self.addCleanup(p.stop)
  p=patch.object(native,"_dt",side_effect=time);p.start();self.addCleanup(p.stop)
 def sql(self,q,args,**kw):
  if "VPTUTQ Event Guest" in q:return [self.guest]
  if "VPTUTQ Event Notice" in q:return [self.en,self.recap]+self.extra
  if "VPTUTQ Event Meal" in q:return [Row(name=self.link.name)]
  if "VPTUTQ Meal Notice" in q:return [self.mn]
  raise AssertionError(q)
 def doc(self,t,name,**kw):
  return {self.en.name:self.en,self.recap.name:self.recap,self.link.name:self.link,self.mn.name:self.mn,self.file.name:self.file}[name]
 def run_project(self,creation=True):
  return native._project_objects(self.fr,self.ev.name,self.owner,self.uid,object(),self.i,time(self.w["reserved_at"]),E,creation=creation)
 def test_exact_native_actual_object_projection(self):
  out=self.run_project()
  self.assertEqual(out,{k:self.w[k]for k in ("event","meal","event_creation","event_notice_creation","meal_notice_creation","actual_notice_counts")})
  self.assertNotIn(self.recap.name, str(out["event"]["notice_ref"])+str(out["meal"]["notice_ref"]))
 def test_actual_creation_due_exact_not_just_earlier_than_activation(self):
  self.en.due_on=time(self.w["event"]["due"])-dt.timedelta(microseconds=1)
  with self.assertRaises(native.Hold):self.run_project()
 def test_actual_extra_notice_denied(self):
  self.extra=[Row(name="foreign",kind="Guest",purpose="Invitation",milestone="creation",recipient_zalo="foreign")]
  with self.assertRaises(native.Hold):self.run_project()
 def test_actual_native_file_tamper_denied(self):
  self.file.get_content=lambda:b"%PDF-corrupted"
  # Row stores attribute via mapping for native get_content.
  self.file["get_content"]=self.file.get_content
  with self.assertRaises(native.Hold):self.run_project()
 def test_private_utf8_str_file_native_exact_normalization(self):
  # A valid minimal synthetic PDF byte signature + UTF8 text; Frappe may
  # return the exact bytes as a decoded string.
  raw="%PDF-1.4\nThử nghiệm tổng hợp\n".encode("utf8")
  self.i["file_sha"]=native.sha(raw);self.i["file_bytes"]=len(raw)
  self.notmod._file.return_value=(self.f.file[0],raw)
  self.file["file_size"]=len(raw);self.file["get_content"]=lambda:raw.decode("utf8")
  self.assertEqual(self.run_project()["actual_notice_counts"]["event_guest_reserved"],1)
 def test_private_utf8_str_invalid_encoding_size_or_digest_refused(self):
  raw="%PDF-1.4\nThử nghiệm tổng hợp\n".encode("utf8")
  self.i["file_sha"]=native.sha(raw);self.i["file_bytes"]=len(raw);self.notmod._file.return_value=(self.f.file[0],raw)
  for size,content in ((len(raw)+1,raw.decode("utf8")),(str(len(raw)),raw.decode("utf8")),(len(raw),"\ud800"),(len(raw),raw.decode("utf8")+"x")):
   self.file["file_size"]=size;self.file["get_content"]=lambda value=content:value
   with self.assertRaises(native.Hold):self.run_project()
 def test_dispatching_only_unconsumed_child_is_reserved(self):
  self.en["state"]="Sent";self.en["attempt_count"]=1;self.en["retry_requested_on"]=None
  self.en["delivery_progress"]=__import__("json").dumps({"account_key":self.i["account_key"],"fingerprint":"a"*64})
  zero=[]
  out=native._project_objects(self.fr,self.ev.name,self.owner,self.uid,object(),self.i,time(self.w["reserved_at"]),E,phase="Dispatching",zero_refs=zero)
  self.assertEqual(zero,[tuple(self.w["meal"]["notice_ref"])])
  self.assertEqual(out["event"],self.w["event"])
  with self.assertRaises(native.Hold):self.run_project(creation=True)
  self.en["retry_requested_on"]=E
  with self.assertRaises(native.Hold):native._project_objects(self.fr,self.ev.name,self.owner,self.uid,object(),self.i,time(self.w["reserved_at"]),E,phase="Dispatching",zero_refs=[])
 def test_ordinary_recap_evaluation_not_suppressed_or_invalidates_later(self):
  self.recap["state"]="Needs review";self.recap["evaluated_on"]=E
  self.assertEqual(self.run_project(creation=False)["actual_notice_counts"]["event_creator_ordinary"],1)
  with self.assertRaises(native.Hold):self.run_project(creation=True)
if __name__=="__main__":unittest.main()

