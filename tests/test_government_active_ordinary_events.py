"""Pure/source ordinary active event/meal regressions. No native/provider."""
import ast,copy,datetime as dt,json,pathlib,types,unittest,sys
from unittest.mock import Mock,patch
from hashlib import sha256
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from food_order_app.vptutq_events import owner_pilot_atomic_contract as sig,government_reply_contract as g,owner_pilot_active_contract as c
from food_order_app.vptutq_events import domain as d,owner_pilot_reservation as v1
from food_order_app.vptutq_events.notice_engine import Plan,Step
from food_order_app import secure_oa
ROOT=pathlib.Path(__file__).resolve().parents[1]/"food_order_app/vptutq_events"
NOW=dt.datetime(2027,1,1,8,10,30)
H=lambda x:sha256(x.encode()).hexdigest()
class Row(dict):
 __getattr__=dict.__getitem__
class Hold(ValueError):pass
def source(file,names,ctx):
 tree=ast.parse((ROOT/file).read_bytes())
 nodes=[x for x in tree.body if isinstance(x,(ast.FunctionDef,ast.ClassDef))and x.name in names]
 exec(compile(ast.Module(body=nodes,type_ignores=[]),str(ROOT/file),"exec"),ctx);return ctx
def need(v,k):
 if not v:raise Hold(k)
class OrdinaryActive(unittest.TestCase):
 def setUp(self):
  self.settings=types.SimpleNamespace(site="qa.example.org",origin="https://qa.example.org",app_id="9900000001",oa_id="9900000002",config_name="synthetic",government_cutover=dt.datetime(2027,1,1,8),government_button_mode="oa.query.show",transport="zalo-v2-government-active-events")
  self.key=Ed25519PrivateKey.from_private_bytes(bytes([83])*32)
  self.pub=self.key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw).hex()
  from food_order_app.vptutq_events import government_active_event_policy as policy
  self.policy=policy
  self.man={"schema":policy.SCHEMA,"site":self.settings.site,"origin":self.settings.origin,"app_id":self.settings.app_id,"oa_id":self.settings.oa_id,
   "credential_name":self.settings.config_name,"issued_on":"2027-01-01T08:00:00","valid_until":"2027-01-01T08:30:00","cutover":"2027-01-01T08:00:00",
   "official_free_policy_sha":H("official"),"exclusive_writer_evidence_sha":H("writer"),"approval_sha":H("approval"),"file_sequence":"verified_file_first","no_paid_fallback":True,"no_retry":True}
 def test_distinct_signed_active_policy_source_off(self):
  self.assertIsNone(self.policy.SIGNER_PUBLIC_KEY_HEX)
  self.assertFalse(self.policy.validate(self.man,self.key.sign(sig.canonical(self.man)).hex(),self.settings,NOW))
  with patch.object(self.policy,"SIGNER_PUBLIC_KEY_HEX",self.pub):
   self.assertTrue(self.policy.validate(self.man,self.key.sign(sig.canonical(self.man)).hex(),self.settings,NOW))
   for k,v in (("oa_id","9900000099"),("credential_name","foreign"),("file_sequence","silent"),("valid_until","2027-01-01T08:05:00"),("no_paid_fallback",False),("no_retry",False)):
    m=dict(self.man,**{k:v});self.assertFalse(self.policy.validate(m,self.key.sign(sig.canonical(m)).hex(),self.settings,NOW))
   m=dict(self.man,file_sequence="provider_accepted_ordered_after_owner_proof")
   self.assertTrue(self.policy.validate(m,self.key.sign(sig.canonical(m)).hex(),self.settings,NOW))
 def test_shared_account_writer_key_and_no_static_ordinary_quota(self):
  self.assertEqual(self.policy.account_lock(H("account")),"vptutq-gov-active:"+H("account")[:40])
  self.assertEqual(c.quota({"error":0,"data":{"type":"active","remain":1,"total":1}}),(1,1))
  src=(ROOT/"government_active_event_wire.py").read_text(encoding="utf8");self.assertNotIn("MIN_FREE_REMAIN",src)
  self.assertIn('q[0]<1',src)
  self.assertIn('time.monotonic_ns()-mono',src)
 def test_native_current_recipient_pending_without_daily_flag_and_collision(self):
  uid="9900000012";app="9900000011";scope=H("account scope");profile=Row(name="synthetic-pending",zalo_id=app,oa_follower=0)
  row=Row(observation="obs",observation_key=d.digest(["oa-follower",scope,uid]),oa_uid=uid,app_uid=app,proof_name="proof",
   proof_key=d.digest(["oa-membership-proof-v1",scope,"run","obs",uid,app]),checked_at=NOW-dt.timedelta(minutes=1),sync_run="run",
   membership_state="Following",status="Completed",trigger="Nightly",business_actor=None,desk_actor=None,started_at=NOW-dt.timedelta(minutes=2),finished_at=NOW,request_count=1)
  fr=types.SimpleNamespace(db=types.SimpleNamespace(sql=Mock(side_effect=[[row],[]])))
  member=types.SimpleNamespace(account_scope=lambda:scope,shape=lambda *x:"1=1",FRESHNESS=dt.timedelta(hours=48),digest=d.digest,follows=lambda x:True)
  ctx=source("government_active_recipient.py",{"resolve"},{"g":g,"policy":types.SimpleNamespace(policy=lambda *x:True),"secure_oa":types.SimpleNamespace(matches=lambda *x:True),
     "member":member,"oa_identity":types.SimpleNamespace(follower_scope=lambda x:scope),"sync":types.SimpleNamespace(_run_authorized=lambda r:True)})
  self.assertEqual(ctx["resolve"](fr,self.settings,profile,NOW),uid)
  self.assertEqual(profile.oa_follower,0)
  for rows in ([],[dict(row)],[row,row]):
   fr.db.sql.side_effect=[rows]
   try:result=ctx["resolve"](fr,self.settings,profile,NOW)
   except AttributeError:result=None
   self.assertIsNone(result)
  fr.db.sql.side_effect=[[row],[("conflict",)]]
  self.assertIsNone(ctx["resolve"](fr,self.settings,profile,NOW))
 def _desc_context(self):
  cutoff=NOW+dt.timedelta(hours=1);profile=Row(name="selected-A",zalo_id="9900000011",real_name="Synthetic A")
  event=Row(name="event1",title="Synthetic event",starts_on=NOW+dt.timedelta(hours=2),ends_on=NOW+dt.timedelta(hours=3),venue="Synthetic room",summary="",organizer="Synthetic office",creator_zalo=profile.name)
  invite=Row(name="invite1",event=event.name,zalo_user=profile.name,is_current=1,guest_visible=1,notify_selected=1)
  scopefields=("account_key","actor_zalo","recipient_hash","notice_key","scope_kind","event","event_invitation","conference","conference_invitation","conference_meal","response_epoch","cutoff")
  def es(**kw):
   return {"account_key":kw["account"],"actor_zalo":kw["profile"].name,"recipient_hash":g.digest(kw["recipient"]),"notice_key":kw["notice_key"],"scope_kind":"Event","event":kw["event"].name,"event_invitation":kw["invite"].name,
    "conference":None,"conference_invitation":None,"conference_meal":None,"response_epoch":H("event epoch"),"cutoff":cutoff},NOW-dt.timedelta(minutes=5)
  def ms(**kw):
   return {"account_key":kw["account"],"actor_zalo":kw["profile"].name,"recipient_hash":g.digest(kw["recipient"]),"notice_key":kw["notice_key"],"scope_kind":"Meal","event":kw["event"],"event_invitation":None,
     "conference":kw["conf"].name,"conference_invitation":kw["invite"].name,"conference_meal":kw["meal"].name,"response_epoch":H("meal epoch"),"cutoff":cutoff},NOW-dt.timedelta(minutes=5)
  def binds(scope,t):
   choices=g.EVENT_CHOICES if scope["scope_kind"]=="Event"else g.MEAL_CHOICES
   return "ABCDEFGHIJKLMNOP",{k:H(scope["actor_zalo"]+k)for k in choices}
  b=types.SimpleNamespace(event_scope=es,meal_scope=ms,ensure_bindings=binds,SCOPE_FIELDS=scopefields)
  fr=types.SimpleNamespace(db=types.SimpleNamespace(get_value=lambda *x,**k:NOW-dt.timedelta(minutes=1)))
  n=types.SimpleNamespace(MEAL_NOTICE="VPTUTQ Meal Notice",_file=lambda p:("exact.pdf",b"%PDF-synthetic"),_intent=lambda *x:({"recipient_zalo":x[2].name},{}) )
  ctx=source("government_active_worker.py",{"_desc","_snapshot","scope_digest"},
   {"need":need,"frappe":fr,"prod":types.SimpleNamespace(account_key=lambda s:H("account")),"recipient":types.SimpleNamespace(resolve=lambda f,s,p,t:p.zalo_id),
    "a":types.SimpleNamespace(NOTICE="VPTUTQ Event Notice"),"n":n,"old":types.SimpleNamespace(_event_invite=lambda *x:invite,_meal_invite=lambda *x:(self.meal_invite,self.meal_child)),
    "events":types.SimpleNamespace(_deadline=lambda e:cutoff),"d":d,"g":g,"b":b,"policy":self.policy,"Plan":Plan,"Step":Step,"get_datetime":lambda x:x,
    "hashlib":__import__("hashlib"),"urlencode":__import__("urllib.parse",fromlist=["urlencode"]).urlencode,"native":types.SimpleNamespace(_state=lambda *x:"Open",OPEN="Open",SCHEDULED="Scheduled"),
    "access":types.SimpleNamespace(auth_path=lambda name:"/api/method/food_order_app.api.start_conference_vote?conference="+name)})
  return ctx,profile,event,invite
 def test_real_desc_event_file_first_and_distinct_exact_guest(self):
  ctx,profile,event,invite=self._desc_context()
  row=Row(name="notice1",state="Planned",recipient_zalo=profile.name,kind="Guest",purpose="Invitation",notice_key=H("event notice"),milestone="creation")
  r=ctx["_desc"]( ("VPTUTQ Event Notice","notice1"),row,profile,event,None,self.settings,NOW)
  self.assertEqual([x.name for x in r["plan"].steps],["invitation_file","confirmation"])
  self.assertEqual(r["plan"].recipient,profile.zalo_id);self.assertEqual(r["plan"].file[0],"exact.pdf")
  buttons=r["plan"].steps[1].message["attachment"]["payload"]["buttons"]
  self.assertEqual([x["title"]for x in buttons],[g.CHOICES[x]for x in g.EVENT_CHOICES])
  self.assertEqual(r["scope"]["event_invitation"],invite.name)
  other=Row(name="selected-B",zalo_id="9900000012",real_name="Synthetic B");invite.name="invite2";invite.zalo_user=other.name
  row2=Row(row|{"name":"notice2","recipient_zalo":other.name,"notice_key":H("event notice B")})
  b=ctx["_desc"](("VPTUTQ Event Notice","notice2"),row2,other,event,None,self.settings,NOW)
  self.assertEqual(b["plan"].recipient,other.zalo_id);self.assertNotEqual(b["scope"]["event_invitation"],r["scope"]["event_invitation"])
  self.assertNotEqual(b["plan"].fingerprint,r["plan"].fingerprint);self.assertNotEqual(b["mapping"],r["mapping"])
  invite.name="invite1";invite.zalo_user=profile.name;invite.notify_selected=0
  with self.assertRaises(Hold):ctx["_desc"](("VPTUTQ Event Notice","notice1"),row,profile,event,None,self.settings,NOW)
 def test_real_desc_native_meal_child_only_two(self):
  ctx,profile,event,invite=self._desc_context()
  self.meal_child=Row(name="meal-child",meal_period="Lunch",meal_date=NOW,venue="Kitchen")
  self.meal_invite=Row(name="meal-invite",zalo_user=profile.name,conference="conf")
  link=Row(name="event-meal",event=event.name,meal_starts_on=NOW+dt.timedelta(hours=2),meal_ends_on=NOW+dt.timedelta(hours=3))
  conf=Row(name="conf",conference_name="Synthetic meal",venue="Kitchen",deadline=NOW+dt.timedelta(hours=1))
  row=Row(name="meal-notice",state="Planned",recipient_zalo=profile.name,notice_key=H("meal notice"))
  r=ctx["_desc"](("VPTUTQ Meal Notice","meal-notice"),row,profile,link,conf,self.settings,NOW)
  self.assertEqual([x.name for x in r["plan"].steps],["meal_reminder"]);self.assertIsNone(r["plan"].file)
  self.assertEqual(r["scope"]["conference_meal"],self.meal_child.name)
  self.assertEqual([x["title"]for x in r["plan"].steps[0].message["attachment"]["payload"]["buttons"]],[g.CHOICES[k]for k in g.MEAL_CHOICES])
 def test_binding_active_fields_additive_and_unknown_id_no_fabrication(self):
  root=ROOT.parent
  doc=json.loads(next(root.rglob("vptutq_oa_action_binding.json")).read_bytes())
  fields={x["fieldname"]:x for x in doc["fields"]}
  for key in ("active_acceptance_ref","active_receipt_sha","active_attempted_epoch_ms","active_accepted_on"):
   self.assertEqual(fields[key]["read_only"],1)
  src=(ROOT/"government_bindings.py").read_text(encoding="utf8")
  x=src[src.index("def activate_active"):src.index("def retire_expired")]
  self.assertIn('"active_receipt_sha":digest',x);self.assertNotIn('"provider_message_hash":',x)
 def test_explicit_product_route_standalone_and_native_callback(self):
  src=(ROOT/"production_oa.py").read_text(encoding="utf8");self.assertIn('zalo-v2-government-active-events',src)
  src=(ROOT/"inbound.py").read_text(encoding="utf8");self.assertIn('type(ordinary_active)is not GeneralActiveReceiveAuthority',src)
  src=(ROOT/"government_actions.py").read_text(encoding="utf8");self.assertIn('ordinary_active.receive_action',src)
  src=(ROOT/"inbound_polling.py").read_text(encoding="utf8");self.assertIn('oa-active-event-checkpoint-v1',src);self.assertIn('ordinary_active=authority',src)
  src=(ROOT/"government_active_conference.py").read_text(encoding="utf8");self.assertIn('active-conference-child-v1',src);self.assertIn('_append_audit(conf,RESULT_ACTION',src);self.assertIn('not frappe.db.exists(a.EVENT_MEAL',src)

 def test_fixed_ordinary_direct_payload_preparation_no_network(self):
  import requests
  from urllib.parse import urlsplit,parse_qs
  from food_order_app.vptutq_events import government_active_contract as textcontract
  texttree=ast.parse((ROOT.parent/"secure_oa_active_text.py").read_bytes())
  textctx={"secure_oa":secure_oa,"contract":textcontract,"remote":types.SimpleNamespace(CONVERSATION_URL=c.CONVERSATION_URL),
    "requests":requests,"json":json,"urlsplit":urlsplit,"parse_qs":parse_qs}
  exec(compile(ast.Module(body=[x for x in texttree.body if isinstance(x,ast.FunctionDef)and x.name=="_prepared"],type_ignores=[]),"<textwire>","exec"),textctx)
  pilot=source("owner_pilot_active_transport.py",{"prepared","_message_exact"},{"requests":requests,"secure_oa":secure_oa,"g":g,"c":c,"json":json,"urlsplit":urlsplit,"parse_qs":parse_qs})
  ctx=source("government_active_event_wire.py",{"prepare"},{"requests":requests,"secure_oa":secure_oa,"g":g,"c":c,"json":json,
       "fixed":types.SimpleNamespace(prepared=pilot["prepared"]),"textwire":types.SimpleNamespace(_prepared=textctx["_prepared"]),"TEXT_STEPS":("creator_recap","event_status","reminder_text","summary")})
  prepare=ctx["prepare"];uid="9900000011";token="synthetic-token"
  quota=prepare(token,uid,"invitation_file","POST",c.QUOTA_URL);self.assertEqual(quota.body,None);self.assertEqual(quota.headers["Content-Length"],"0")
  pdf=("test.pdf",b"%PDF-synthetic");docx=("test.docx",b"PK\x03\x04synthetic")
  for file in (pdf,docx):self.assertIsNotNone(prepare(token,uid,"invitation_file","POST",c.UPLOAD_URL,files={"file":file}))
  self.assertIsNone(prepare(token,uid,"invitation_file","POST",c.UPLOAD_URL,files={"file":("wrong.pdf",b"not-pdf")}))
  body=c.file_message(uid,"synthetic-upload")
  self.assertEqual(json.loads(prepare(token,uid,"invitation_file","POST",c.MESSAGE_URL,payload=body).body),body)
  self.assertIsNone(prepare(token,uid,"invitation_file","POST",c.MESSAGE_URL,payload=dict(body,recipient={"message_id":"reactive"})))
  for phase,choices in c.CHOICES.items():
   tokens={k:"#VPT1."+chr(65+i)*40 for i,k in enumerate(choices)}
   red=g.redacted_message("Synthetic",dict((k,g.action_hash(tokens[k]))for k in choices),mode="oa.query.show",kind="event"if phase=="confirmation"else "meal")
   payload=c.button_message(uid,red,lambda h,k:tokens[k],phase)
   self.assertEqual(json.loads(prepare(token,uid,phase,"POST",c.MESSAGE_URL,payload=payload).body),payload)
 def test_actual_ordinary_receipt_result_digest_claim_and_tamper(self):
  scope={"account_key":H("acct"),"recipient_hash":H("uid"),"actor_zalo":"synthetic-A"}
  ref=("VPTUTQ Event Notice","notice1");row=Row(notice_key=H("notice"))
  epoch=1800000000000;observed=NOW+dt.timedelta(seconds=2);at=NOW+dt.timedelta(seconds=1)
  log_sha=H("immutable step");r={"mode":self.policy.MODE,"notice_ref":list(ref),"notice_key":row.notice_key,"scope_digest":H("scope"),"account_key":scope["account_key"],
    "actor_zalo":scope["actor_zalo"],"recipient_hash":scope["recipient_hash"],"phase":"confirmation","state":"accepted","reason":"active_provider_accepted_unverified","fee_alert":False,
    "attempted_epoch_ms":epoch,"observed_epoch_ms":epoch+1000,"observed_on":observed.isoformat(timespec="microseconds"),"upload_epoch_ms":None,
    "provider_message_hash":None,"quota_before":[1,1000],"quota_after":[1,1000],"fee_accounting_verified":False,"file_verified":False,"binding_hashes":[H("one")],
    "claim_log":"claim","result_log":"result"}
  common=Row(notice_id=ref[1],notice_key=row.notice_key,recipient_zalo=scope["actor_zalo"],account_key=scope["account_key"],step="confirmation",attempt_no=1,content_sha256=log_sha)
  logs={"claim":Row(common|{"phase":"Claim","outcome":"Claimed","observed_on":NOW}),
   "result":Row(common|{"phase":"Result","outcome":"OA accepted unverified","observed_on":observed,"attempted_on":at,"accepted_on":observed,"provider_message_id":None,
      "verification_basis":"active_event_receipt_sha256:"+d.digest({k:v for k,v in r.items()if k!="result_log"})})}
  fr=types.SimpleNamespace(db=types.SimpleNamespace(get_value=lambda t,k,*a,**kw:logs.get(k)))
  ctx=source("government_active_worker.py",{"verify_receipt"},{"policy":self.policy,"g":g,"d":d,"scope_digest":lambda x:H("scope"),
    "audit":types.SimpleNamespace(LOG="Log",site_time=lambda val:at),"get_datetime":lambda s:dt.datetime.fromisoformat(s),"RECEIPT_FIELDS":set(r)})
  verify=ctx["verify_receipt"];self.assertTrue(verify(fr,r,ref,row,scope,for_callback=True))
  for key,val in (("quota_before",[2,1000]),("observed_epoch_ms",epoch+1001),("binding_hashes",[H("foreign")]),("fee_alert",True),("recipient_hash",H("wrong")),("provider_message_hash",H("fake"))):
   self.assertFalse(verify(fr,dict(r,**{key:val}),ref,row,scope,for_callback=True),key)
  logs["claim"]["recipient_zalo"]="foreign";self.assertFalse(verify(fr,r,ref,row,scope))
 def test_actual_standalone_native_queue_exact_children_no_linked_duplicate(self):
  conf=Row(name="conf1",meals=[Row(name="meal1",meal_date="2027-01-01",meal_period="Lunch",venue="A"),Row(name="meal2",meal_date="2027-01-02",meal_period="Dinner",venue="B")])
  profile=Row(name="synthetic-A");invite=Row(name="invite",zalo_user=profile.name)
  fr=types.SimpleNamespace(db=types.SimpleNamespace(exists=Mock(return_value=False)),get_all=Mock(return_value=[]),enqueue=Mock())
  api=types.SimpleNamespace(_invitation=lambda *a:invite,EVENT="Conference Event",_event=Mock(return_value=Row(name="queue")))
  notify=types.SimpleNamespace(UNLINKED="unlinked",DELIVERY_FAILED="held",QUEUED="queued",transport_mode=lambda:self.policy.MODE,delivery_counts=lambda:{"queued":0,"held":0,"accepted":0})
  ctx=source("government_active_conference.py",{"queue"},{"need":need,"notify":notify,"policy":self.policy,"api":api,"frappe":fr,"g":g,"a":types.SimpleNamespace(EVENT_MEAL="link"),"access":types.SimpleNamespace(eligible=lambda u:True),"json":json})
  self.assertEqual(ctx["queue"](conf,profile,"Name",invite.name,"selected"),"queued")
  payload=api._event.call_args.args[2];self.assertEqual([x["child"]for x in payload["active_steps"]],["meal1","meal2"])
  fr.enqueue.assert_called_once();self.assertTrue(fr.enqueue.call_args.kwargs["enqueue_after_commit"])
  fr.db.exists.return_value=True
  self.assertEqual(ctx["queue"](conf,profile,"Name",invite.name,"selected"),"held");fr.enqueue.assert_called_once()


 def test_actual_general_callback_no_provider_id_current_exact_guest_and_meal(self):
  account=H("account");uid="9900000011";profile=Row(name="selected-current",zalo_id="9900000009",oa_follower=0);stamp=1800000000000
  data={"account_key":account,"oa_id":self.settings.oa_id,"expected_actor":profile.name,"expected_uid":uid,"src":1,"from_id":uid,"to_id":self.settings.oa_id,"type":"text","time":stamp+1000}
  binding=Row(scope_kind="Event",actor_zalo=profile.name,recipient_hash=g.digest(uid),account_key=account,active_acceptance_ref="immutable-result",
     active_accepted_on=NOW,active_attempted_epoch_ms=str(stamp),activated_on=None,provider_message_hash=None,sent_epoch_ms=None,
     secret_retired=0,event="event",event_invitation="invite",notice_key=H("event notice"),token_hash=H("event action"))
  rec={"result_log":"immutable-result","attempted_epoch_ms":stamp,"binding_hashes":[binding.token_hash],"state":"accepted","fee_alert":False};binding["active_receipt_sha"]=d.digest(rec)
  native_row=Row(attempt_count=1,retry_requested_on=None,delivery_progress=json.dumps({"receipts":{"confirmation":rec}}))
  fr=types.SimpleNamespace(db=types.SimpleNamespace(sql=Mock(return_value=[("event-notice",)]),get_value=Mock(return_value="event")),
     get_doc=Mock(return_value=native_row))
  ev=Row(name="event");invite=Row(name="invite",zalo_user=profile.name)
  scope={"account_key":account,"recipient_hash":g.digest(uid),"actor_zalo":profile.name}
  b=types.SimpleNamespace(lookup_action=lambda p:binding,event_scope=lambda **kw:(scope,NOW),meal_scope=lambda **kw:(scope,NOW),_same_scope=lambda x,y:True)
  prod=types.SimpleNamespace(approved_settings=lambda:self.settings,account_key=lambda x:account)
  native=types.SimpleNamespace(_conference=lambda *a:Row(name="conf",meals=[Row(name="meal1")]),_invitation=lambda *a:Row(name="mi",zalo_user=profile.name))
  ctx=source("government_active_receive.py",{"GeneralActiveReceiveAuthority"},{"frappe":fr,"b":b,"g":g,"d":d,"n":types.SimpleNamespace(MEAL_NOTICE="Meal Notice",Hold=Hold),
     "a":types.SimpleNamespace(NOTICE="Event Notice",EVENT_MEAL="Event Meal"),"prod":prod,"policy":self.policy,"recipients":types.SimpleNamespace(resolve=lambda *a:uid),
     "access":types.SimpleNamespace(profile=lambda *a,**k:profile),"now_datetime":lambda:NOW,"json":json,"events":types.SimpleNamespace(_event=lambda *a,**k:ev,_invite=lambda *a,**k:invite),
     "worker":types.SimpleNamespace(verify_receipt=lambda *a,**k:True),"native":native})
  auth=ctx["GeneralActiveReceiveAuthority"](self.settings)
  self.assertEqual(auth.receive_action(data,{"token_hash":binding.token_hash})[1].token_hash,binding.token_hash)
  self.assertIsNone(auth.receive_action(dict(data,from_id="foreign"),{}))
  self.assertIsNone(auth.receive_action(dict(data,time=stamp-1),{}))
  binding["provider_message_hash"]=H("fake")
  self.assertIsNone(auth.receive_action(data,{}));binding["provider_message_hash"]=None
  # Separate exact meal child; other child must not route to this binding.
  binding.update(scope_kind="Meal",conference="conf",conference_invitation="mi",conference_meal="meal1")
  self.assertIsNotNone(auth.receive_action(data,{}));binding["conference_meal"]="foreign-child";self.assertIsNone(auth.receive_action(data,{}))


 def test_pair_quota_and_read_fee_marker_continuation(self):
  src=(ROOT/"government_active_worker.py").read_text(encoding="utf8")
  self.assertIn('required=2 if step.file_digest else 1',src)
  self.assertIn('before=obj.quota_read(required)',src)
  self.assertIn('continue_ok=bool(seq and after is not None and not obj.fee_marker',src)
  self.assertLess(src.index('proof=prod.match_conversation_records'),src.index('if obj.fee_marker:outcome=contract.Ack',src.index('proof=prod.match_conversation_records')))
  ctx=source("government_active_event_wire.py",{"Wire"},{"c":c,"prod":types.SimpleNamespace(_conversation_rows=Mock()),"json":json,"g":g})
  obj=ctx["Wire"](None,None,"synthetic","9900000011","receive",lambda t:True);obj.fee_marker=True
  obj.call=lambda *a,**k:({"error":0,"data":[{"fee":0}]},1,2,3)
  self.assertEqual(obj.page(0,10)["state"],"active_fee_marker")
  ctx["prod"]._conversation_rows.assert_not_called()
 def test_standalone_audit_controller_denies_new_without_cap_existing_save_delete(self):
  from pathlib import Path
  root=ROOT.parent
  f=next(root.rglob("conference_event.py"));tree=ast.parse(f.read_bytes())
  class PermissionDenied(Exception):pass
  class Base:
   def __init__(self,action,new=False):self.action=action;self.name="audit";self.new=new
   def is_new(self):return self.new
  fw=types.SimpleNamespace(db=types.SimpleNamespace(get_value=lambda *a,**k:"OA ghi nhận kết quả gửi"),
    throw=lambda *a:(_ for _ in ()).throw(PermissionDenied()),PermissionError=PermissionDenied)
  nodes=[x for x in tree.body if isinstance(x,(ast.Assign,ast.FunctionDef,ast.ClassDef))]
  ctx={"frappe":fw,"Document":Base}
  exec(compile(ast.Module(body=nodes,type_ignores=[]),"<native-controller>","exec"),ctx);C=ctx["ConferenceEvent"]
  for method in ("validate","on_trash","before_rename"):
   with self.assertRaises(PermissionDenied):getattr(C("OA ghi nhận lượt gửi"),method)()
  # Renaming/changing an existing protected audit to a legacy action also denied.
  with self.assertRaises(PermissionDenied):C("legacy action").validate()
  fw.db.get_value=lambda *a,**k:"legacy action";C("legacy action").validate()
 def test_recognized_own_invalid_binding_only_safe_held_route(self):
  uid="9900000011";profile=Row(name="own");account=H("account")
  data={"account_key":account,"oa_id":self.settings.oa_id,"expected_actor":profile.name,"expected_uid":uid,"src":1,"from_id":uid,"to_id":self.settings.oa_id,"type":"text","time":1800000000000}
  binding=Row(actor_zalo=profile.name,recipient_hash=g.digest(uid),account_key=account,active_acceptance_ref="log",active_accepted_on=NOW,
    active_receipt_sha=H("receipt"),activated_on=None,provider_message_hash=None,sent_epoch_ms=None,scope_kind="Event",notice_key=H("notice"),
    secret_retired=1,active_attempted_epoch_ms="1800000000000",name="binding",choice="THAMDU")
  log=Row(phase="Result",recipient_zalo=profile.name,account_key=account,notice_key=binding.notice_key,outcome="OA accepted unverified",verification_basis="active_event_receipt_sha256:"+H("receipt"))
  fr=types.SimpleNamespace(db=types.SimpleNamespace(get_value=lambda *a,**k:log))
  ctx=source("government_active_receive.py",{"GeneralActiveReceiveAuthority"},{"frappe":fr,"b":types.SimpleNamespace(lookup_action=lambda p:binding),"g":g,
    "prod":types.SimpleNamespace(account_key=lambda s:account),"n":types.SimpleNamespace(Hold=Hold),"d":d,"json":json})
  auth=ctx["GeneralActiveReceiveAuthority"](self.settings);auth.actor=lambda *a:profile
  self.assertEqual(auth.recognized(data,{"token_hash":"known"})[2],"gov_action_not_activated")
  binding["actor_zalo"]="foreign";self.assertIsNone(auth.recognized(data,{}))


 def test_standalone_immutable_claim_and_result_receipt_tamper(self):
  scope={"conference":"conf","conference_invitation":"invite","conference_meal":"meal","actor_zalo":"synthetic","account_key":H("account"),"recipient_hash":H("uid"),"notice_key":H("notice")}
  b=types.SimpleNamespace(SCOPE_FIELDS=tuple(scope));sd=d.digest([str(scope[k]or "")for k in b.SCOPE_FIELDS]);epoch=1800000000000
  r={"mode":self.policy.MODE,"notice_event":"outbox","child":"meal","phase":"meal_reminder","state":"accepted","reason":"active_provider_accepted_unverified","fee_alert":False,
    "account_key":scope["account_key"],"recipient_hash":scope["recipient_hash"],"actor_zalo":"synthetic","notice_key":scope["notice_key"],"scope_digest":sd,
    "attempted_epoch_ms":epoch,"observed_epoch_ms":epoch+1000,"observed_on":NOW.isoformat(timespec="microseconds"),"provider_message_hash":None,
    "quota_before":[1,1000],"quota_after":None,"fee_accounting_verified":False,"binding_hashes":[H("a"),H("b")],"claim_log":"claim","result_log":"result"}
  claim_action="OA ghi nhận lượt gửi";result_action="OA ghi nhận kết quả gửi"
  cd={k:r[k]for k in ("notice_event","child","scope_digest","account_key","recipient_hash","actor_zalo","notice_key","binding_hashes")}
  cd["claim_basis"]=d.digest(cd);rd={"notice_event":r["notice_event"],"child":r["child"],"state":r["state"],"reason":r["reason"],"claim_log":r["claim_log"],"receipt_basis":d.digest({k:v for k,v in r.items()if k!="result_log"})}
  logs={"claim":Row(conference="conf",invitation="invite",recipient_zalo_user="synthetic",action=claim_action,details=json.dumps(cd)),
        "result":Row(conference="conf",invitation="invite",recipient_zalo_user="synthetic",action=result_action,details=json.dumps(rd))}
  ctx=source("government_active_conference.py",{"_verify_receipt"},{"RECEIPT_FIELDS":set(r),"policy":self.policy,"b":b,"g":g,"d":d,"frappe":types.SimpleNamespace(db=types.SimpleNamespace(get_value=lambda t,k,*a,**kw:logs.get(k))),
      "api":types.SimpleNamespace(EVENT="Conference Event"),"CLAIM_ACTION":claim_action,"RESULT_ACTION":result_action,"json":json,"datetime":dt.datetime})
  verify=ctx["_verify_receipt"];self.assertTrue(verify(None,scope,r))
  for key,val in (("child","foreign"),("quota_before",[2,1000]),("quota_after",[1,1000]),("observed_epoch_ms",epoch+1001),("fee_alert",True),("binding_hashes",[H("x"),H("y")])):
   self.assertFalse(verify(None,scope,dict(r,**{key:val})),key)
  logs["claim"]["conference"]="foreign";self.assertFalse(verify(None,scope,r))


 def test_standalone_original_claim_fallback_native_lock_order(self):
  steps=[];scope={"conference":"conf","conference_invitation":"invite","actor_zalo":"own"};fp=H("plan")
  row=Row(name="outbox",conference="conf",invitation="invite",recipient_zalo_user="own",action="sending",details=json.dumps({"transport":self.policy.MODE,"active_steps":[{"child":"child","state":"claimed","fingerprint":fp}]}))
  def get_value(*a,**kw):
   steps.append("row_lock"if kw.get("for_update")else "hint");return row
  fr=types.SimpleNamespace(db=types.SimpleNamespace(get_value=get_value,rollback=lambda:steps.append("rollback")))
  access=types.SimpleNamespace(profile=lambda *a,**k:steps.append("actor_lock"))
  api=types.SimpleNamespace(EVENT="Conference Event",_conference=lambda *a:steps.append("parent_lock")or Row(name="conf"),
    _invitation=lambda *a:steps.append("invitation")or Row(name="invite",zalo_user="own"))
  ctx=source("government_active_conference.py",{"_original_claim"},{"frappe":fr,"access":access,"api":api,"notify":types.SimpleNamespace(SENDING="sending"),"need":need,"policy":self.policy,"json":json})
  self.assertEqual(ctx["_original_claim"]("outbox","child",scope,fp)[4]["state"],"claimed")
  self.assertEqual(steps,["hint","rollback","actor_lock","parent_lock","invitation","row_lock"])

if __name__=="__main__":unittest.main(verbosity=2)

