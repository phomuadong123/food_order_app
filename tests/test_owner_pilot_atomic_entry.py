"""Entry-point transaction fixtures: actual atomic coordinator/capability.
Frappe, signer, objects and file persistence are synthetic here; native
isolated WSGI/File/DB/scheduler acceptance is a separate mandatory gate.
"""
import ast,base64,copy,datetime as dt,pathlib,sys,types,unittest
from unittest.mock import Mock,patch
from food_order_app import vptutq_events as pkg
from food_order_app.vptutq_events import owner_pilot_atomic_contract as policy,owner_pilot_atomic_native as native
import test_owner_pilot_atomic_contract as fixtures
NOW=fixtures.NOW;H=fixtures.H
ROOT=pathlib.Path(__file__).resolve().parents[1]
class Row(dict):
 __getattr__=dict.__getitem__
class Hooks:
 def __init__(self):self.callbacks=[]
 def add(self,f):self.callbacks.append(f)
 def run(self):
  callbacks,self.callbacks=self.callbacks,[]
  for f in callbacks:f()
class FakeDB:
 def __init__(self):
  self.after_commit=Hooks();self.after_rollback=Hooks();self.lock=False;self.commit_calls=0;self.rollback_calls=0
  self.pending=[];self.durable=["old-business"];self.pilot=None;self.replay=False;self.events=[]
 def sql(self,q,p):
  if "GET_LOCK" in q:self.lock=True;self.events.append("lock");return ((1,),)
  if "IS_USED_LOCK" in q:return ((int(self.lock),),)
  if "RELEASE_LOCK" in q:self.lock=False;self.events.append("release");return ((1,),)
  if "VPTUTQ OA Owner Pilot" in q:
   return [self.pilot]if self.pilot is not None and "SELECT name FROM"not in q else []
  raise AssertionError(q)
 def get_value(self,table,filters,fields,**kw):
  if table=="VPTUTQ Event":return "prior-event"if self.replay else None
  if table==native.DOC and self.pilot:
   return Row({k:self.pilot.get(k)for k in fields})
  return None
 def exists(self,table,filters):return False
 def rollback(self):
  self.rollback_calls+=1;self.events.append("rollback_file_cleanup");self.pending=[];self.pilot=None;self.after_commit.callbacks=[];self.after_rollback.run()
 def commit(self):
  self.commit_calls+=1;self.events.append("framework_commit");self.durable+=self.pending;self.pending=[];self.after_rollback.callbacks=[];self.after_commit.run()
class FakeDoc:
 def __init__(self,fr,data):self.fr=fr;self.data=data;self.name="atomic-pilot"
 def get(self,k):return self.data.get(k)
 def insert(self,ignore_permissions=False):
  if not native.consume_atomic_reservation(self.fr,self,NOW):raise native.Hold("fixture_controller_denied")
  # The capability cannot be consumed again.
  if native.consume_atomic_reservation(self.fr,self,NOW):raise AssertionError("duplicate cap")
  self.fr.db.pilot=Row(name=self.name,**{k:v for k,v in self.data.items()if k!="doctype"})
  self.fr.db.pending.append("reservation");return self
class Entry(unittest.TestCase):
 def setUp(self):
  fx=fixtures.AtomicContract();fx.setUp();self.fx=fx;self.db=FakeDB()
  self.request=types.SimpleNamespace(method="POST",path=native.PATH,args={},mimetype="multipart/form-data",headers={native.HEADER:self.header(fx.i,fx.s)})
  self.fr=types.ModuleType("frappe");self.fr.local=types.SimpleNamespace(request=self.request)
  self.fr.conf={"vptutq_event_notice_provider_approved":False,"vptutq_event_notice_transport":"disabled","vptutq_conference_notification_transport":"disabled","vptutq_payment_notification_transport":"disabled"}
  self.fr.db=self.db;self.fr.get_doc=lambda values:FakeDoc(self.fr,values)
  self.profile=types.SimpleNamespace(name=fx.i["owner_name"],zalo_id="synthetic");self.principal=object()
  self.session=(fx.w["auth_session_sha"],policy.exact_time(fx.w["auth_session_expires"],micros=True))
  self.cfg=object();self.recipient="990000000000000001"
  self.projection={k:copy.deepcopy(fx.w[k])for k in ("event","meal","event_creation","event_notice_creation","meal_notice_creation","actual_notice_counts")}
  self.body_result={"id":self.projection["event"]["object_id"],"repeated":False,"guest_count":1,"notice_count":2,"sent_count":0,"meal_count":1}
  self.events=types.SimpleNamespace(create_form=Mock(return_value=(self.profile,fx.b,fx.file,self.principal)),_create_event_body=Mock(side_effect=self.body))
  self.api=types.SimpleNamespace(EVENT="VPTUTQ Event")
  self.identity=types.SimpleNamespace()
  utils=types.ModuleType("frappe.utils")
  utils.get_datetime=lambda v:v if isinstance(v,dt.datetime)else dt.datetime.fromisoformat(v)
  p=patch.dict(sys.modules,{"frappe":self.fr,"frappe.utils":utils});p.start();self.addCleanup(p.stop)
  for module,k,v in ((pkg,"event_service",self.events),(pkg,"api",self.api),(pkg,"identity",self.identity),
     (policy,"INTENT_SIGNER_PUBLIC_KEY_HEX",fx.p1),(policy,"POST_CREATE_SIGNER_PUBLIC_KEY_HEX",fx.p2),(policy,"HOST_CONTRACT_SHA",H("host"))):
   p=patch.object(module,k,v,create=True);p.start();self.addCleanup(p.stop)
  start=dt.datetime(2027,1,1,8,0,0,50000)
  for k,v in (("_now",Mock(side_effect=[start,start]+[NOW]*40)),("_current_nonsecret_scope",Mock(return_value=self.cfg)),
      ("_locked_owner",Mock(return_value=(self.profile,self.recipient))),("_session_locked",Mock(return_value=self.session)),
      ("_project_objects",Mock(return_value=self.projection)),("_signer_ready",Mock(return_value=True)),("_sign_post",Mock(side_effect=lambda i,s,w,r:fx.post.sign(policy.canonical(r)).hex()))):
   p=patch.object(native,k,v);p.start();self.addCleanup(p.stop)
 def header(self,i,s):
  return base64.urlsafe_b64encode(policy.canonical({"intent":i,"signature":s})).decode().rstrip("=")
 def body(self,*a):
  self.db.events.append("native_body")
  self.db.pending.extend(["event","event-guest","meal","meal-invite","event-guest-notice","creator-recap","meal-notice","private-file","audit"])
  return dict(self.body_result)
 def test_one_native_auth_body_and_framework_commit_lock_lifetime(self):
  r=native.create_from_request()
  self.events.create_form.assert_called_once_with(return_principal=True)
  self.events._create_event_body.assert_called_once_with(self.profile,self.fx.b,self.fx.file)
  self.assertTrue(r["atomic_reservation_prepared"]);self.assertTrue(r["committed_readback_required"])
  self.assertEqual(self.db.commit_calls,0);self.assertTrue(self.db.lock);self.assertIsNone(native._CAP.get())
  self.assertEqual(self.db.durable,["old-business"]);self.assertEqual(self.db.pending.count("reservation"),1)
  self.assertEqual(self.db.pending.count("creator-recap"),1)
  e=policy.canonical(policy.envelope(self.fx.i,self.fx.s,self.fx.w,self.fx.r,self.fx.post.sign(policy.canonical(self.fx.r)).hex()))
  # Real controller accepted the v2 envelope, not a V1 reservation.
  stored=native.strict_json(self.db.pilot.reservation_manifest.encode())
  self.assertEqual(stored["schema"],policy.ENVELOPE_SCHEMA);self.assertEqual(policy.validate_durable(stored,NOW)["event"]["notice_ref"],self.fx.r["event"]["notice_ref"])
  self.db.commit();self.assertFalse(self.db.lock);self.assertEqual(self.db.commit_calls,1)
  self.assertEqual(self.db.events[-2:],["framework_commit","release"]);self.assertIn("private-file",self.db.durable)
 def test_signer_failure_rolls_all_native_rows_and_file_then_unlock(self):
  native._sign_post.side_effect=native.Hold("synthetic_signer_timeout")
  with self.assertRaises(native.Hold):native.create_from_request()
  self.events._create_event_body.assert_called_once();self.assertEqual(self.db.pending,[]);self.assertIsNone(self.db.pilot)
  self.assertEqual(self.db.durable,["old-business"]);self.assertFalse(self.db.lock);self.assertEqual(self.db.events[-2:],["rollback_file_cleanup","release"])
 def test_bad_post_signature_rolls_all(self):
  native._sign_post.side_effect=None;native._sign_post.return_value="0"*128
  with self.assertRaises(native.Hold):native.create_from_request()
  self.assertEqual(self.db.pending,[]);self.assertEqual(self.db.commit_calls,0);self.assertFalse(self.db.lock)
 def test_session_changed_after_signer_rolls_all(self):
  native._session_locked.side_effect=[self.session,("f"*64,self.session[1])]
  with self.assertRaises(native.Hold):native.create_from_request()
  self.assertEqual(self.db.pending,[]);self.assertEqual(self.db.rollback_calls,1)
 def test_native_projection_tampered_after_signer(self):
  bad=copy.deepcopy(self.projection);bad["event"]["notice_ref"][1]="foreign"
  native._project_objects.side_effect=[self.projection,bad]
  with self.assertRaises(native.Hold):native.create_from_request()
  self.assertEqual(self.db.pending,[]);self.assertFalse(self.db.lock)
 def test_duplicate_creation_id_never_native_body(self):
  self.db.replay=True
  with self.assertRaises(native.Hold):native.create_from_request()
  self.events._create_event_body.assert_not_called();self.assertEqual(self.db.durable,["old-business"]);self.assertFalse(self.db.lock)
 def test_wrong_payload_or_header_no_ordinary_fallback(self):
  bad=copy.deepcopy(self.fx.b);bad["metadata"]["summary"]="foreign"
  self.events.create_form.return_value=(self.profile,bad,self.fx.file,self.principal)
  with self.assertRaises(native.Hold):native.create_from_request()
  self.events._create_event_body.assert_not_called()
 def test_signer_custody_unavailable_no_native_mutation(self):
  native._signer_ready.return_value=False
  with self.assertRaises(native.Hold):native.create_from_request()
  self.events.create_form.assert_not_called();self.events._create_event_body.assert_not_called();self.assertEqual(self.db.events,[])
 def test_default_unpinned_source_fails_before_lock(self):
  with patch.object(policy,"HOST_CONTRACT_SHA",None):
   with self.assertRaises(native.Hold):native.create_from_request()
  self.events.create_form.assert_not_called();self.assertEqual(self.db.events,[])
 def test_controller_no_public_capability(self):
  self.assertFalse(native.consume_atomic_reservation(self.fr,object(),NOW))
 def test_post_return_framework_rollback_cleans_and_then_unlocks(self):
  native.create_from_request();self.assertTrue(self.db.lock)
  self.db.rollback();self.assertEqual(self.db.pending,[]);self.assertEqual(self.db.durable,["old-business"])
  self.assertEqual(self.db.events[-2:],["rollback_file_cleanup","release"]);self.assertEqual(self.db.commit_calls,0)
 def test_scheduler_exact_atomic_refs_only_no_recap(self):
  native.create_from_request();self.db.commit()
  # The native scheduler is a no-request worker; fake exact immutable row,
  # the actual native preflight boundaries are separate tests.
  self.fr.local.request=None
  from food_order_app.vptutq_events import owner_pilot_reservation_native as old
  notice_module=types.SimpleNamespace(Hold=RuntimeError)
  row=self.db.pilot;fields=set(native.EMPTY_PRIMARY)|{"name","state","reservation_manifest","reservation_signature","reservation_digest","reserved_until","reserved_at","pilot_key","plan_sha","actor_zalo","valid_until","reservation_verifier_pub","reservation_verifier_digest"}
  for k in fields:row.setdefault(k,None)
  self.db.sql=lambda q,p,**kw:[row]if "VPTUTQ OA Owner Pilot" in q else ()
  native._now.side_effect=None;native._now.return_value=NOW
  def projected(*args,**kw):
   if kw.get("zero_refs") is not None:
    kw["zero_refs"].extend(tuple(self.fx.r[k]["notice_ref"])for k in ("event","meal"))
   return self.projection
  native._project_objects.side_effect=projected
  from food_order_app import secure_oa
  with patch.object(old,"private",return_value=True),patch.object(pkg,"event_notifications",notice_module,create=True),patch.object(secure_oa,"matches",return_value=True):
   refs=native.active_reserved_refs(self.fr,NOW)
   self.assertEqual(refs,tuple(tuple(self.fx.r[k]["notice_ref"])for k in ("event","meal")))
   self.assertEqual(native.active_reserved_refs(self.fr,NOW,only_ref=("VPTUTQ Event Notice","creator-recap")),())
   row["reservation_digest"]="b"*64
   self.assertEqual(native.active_reserved_refs(self.fr,NOW),())
 def test_native_source_no_commit_or_public_sign_route(self):
  s=(ROOT/"food_order_app/vptutq_events/owner_pilot_atomic_native.py").read_text(encoding="utf8")
  self.assertNotIn("fr.db.commit(",s);self.assertNotIn("@frappe.whitelist",s);self.assertIn("fr.db.after_commit.add(release)",s);self.assertIn("socket.AF_UNIX",s)
  self.assertIn("SIGNER_PEER_UID=None",s)
 def test_actual_event_business_body_preserved_and_atomic_branch(self):
  # Original's body is preserved, including validation/audit/attachment.
  p=ROOT/"food_order_app/vptutq_events/event_service.py";tree=ast.parse(p.read_bytes())
  create=next(n for n in tree.body if isinstance(n,ast.FunctionDef)and n.name=="create_event")
  body=next(n for n in tree.body if isinstance(n,ast.FunctionDef)and n.name=="_create_event_body")
  self.assertIn("atomic.create_from_request",ast.unparse(create));self.assertIn("_create_event_body(user, body, file)",ast.unparse(create))
  self.assertIn("_attach(doc, file)",ast.unparse(body));self.assertIn("meal_service._create_meals_for_event",ast.unparse(body))
if __name__=="__main__":unittest.main()

