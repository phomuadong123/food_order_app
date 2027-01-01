"""Pure versioned atomic workflow tests; no provider or DB beyond fake rows."""
import ast,copy,datetime as dt,json,pathlib,secrets,types,unittest,sys
from contextvars import ContextVar
from food_order_app import vptutq_events as package
from food_order_app.vptutq_events import government_reply_contract as g
from unittest.mock import Mock,patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from food_order_app.vptutq_events import owner_pilot_atomic_contract as c,owner_pilot_atomic_workflow as w
from food_order_app.vptutq_events import owner_pilot_reservation as v1,owner_pilot_reservation_native as reserve,owner_pilot_native_entry as entry,owner_pilot_scheduler_public_permit as permit,owner_pilot_route as route,owner_pilot_atomic_native as native
import test_owner_pilot_atomic_contract as fixtures
ROOT=pathlib.Path(__file__).resolve().parents[1]
NOW=dt.datetime(2027,1,1,8,10,30)
def M(s):return "2027-01-01T"+s+".000000"
def S(s):return "2027-01-01T"+s
def pub(k):return k.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw).hex()
def key(n):return Ed25519PrivateKey.from_private_bytes(bytes([n])*32)
class Row(dict):
 __getattr__=dict.__getitem__
def fn_source(file,names,ctx):
    path=ROOT/"food_order_app/vptutq_events"/file
    tree=ast.parse(path.read_bytes())
    nodes=[x for x in tree.body if isinstance(x,ast.FunctionDef)and x.name in names]
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(path),"exec"),ctx);return ctx
class Workflow(unittest.TestCase):
 def setUp(self):
  f=fixtures.AtomicContract();f.setUp();self.f=f;self.r=f.r
  self.e=c.envelope(f.i,f.s,f.w,f.r,f.post.sign(c.canonical(f.r)).hex())
  self.read=key(31);self.receipt=key(41);self.primary_key=key(51)
  self.host=fixtures.H("qualification-host")
  for mod,k,v in ((c,"INTENT_SIGNER_PUBLIC_KEY_HEX",f.p1),(c,"POST_CREATE_SIGNER_PUBLIC_KEY_HEX",f.p2),(c,"HOST_CONTRACT_SHA",fixtures.H("host")),
   (w,"QUALIFY_HOST_CONTRACT_SHA",self.host),(w,"QUALIFY_READ_SIGNER_PUBLIC_KEY_HEX",pub(self.read)),(w,"QUALIFY_RECEIPT_SIGNER_PUBLIC_KEY_HEX",pub(self.receipt)),
   (entry,"SIGNER_PUBLIC_KEY_HEX",pub(self.primary_key))):
   q=patch.object(mod,k,v);q.start();self.addCleanup(q.stop)
  H=fixtures.H;r=self.r
  self.grant={"schema":w.READ_SCHEMA,"pilot_key":r["pilot_key"],"plan_sha":r["plan_sha"],"reservation_digest":c.digest(self.e),
     "account_key":r["account_key"],"owner_name_hash":H(r["owner_name"]),"recipient_hash":r["oa_uid_hash"],"proof_digest":r["proof_digest"],
     "event_ref":r["event"]["notice_ref"],"meal_ref":r["meal"]["notice_ref"],"read_until":S("08:25:00"),"host_contract_sha":self.host,"approval_ref_sha":H("approved-read"),"read_nonce":H("nonce")}
  self.gs=self.read.sign(c.canonical(self.grant)).hex()
  self.contexts={}
  for tag in ("event","meal"):
   z=r[tag];self.contexts[tag]={"account_key":r["account_key"],"owner_name_hash":H(r["owner_name"]),"recipient_hash":r["oa_uid_hash"],
     "purpose_key":z["purpose_key"],"incoming_hash":H("incoming-"+tag),"request_text_sha":z["request_text_sha"],
     "provider_occurred":M("08:00:05"if tag=="event"else"08:10:05"),"provider_observed":M("08:10:20")}
  self.q=w.qualified_projection(self.grant,r,self.e,self.contexts,NOW,wire_ledger_sha=H("ledger"),wire_reads=2);self.qs=self.receipt.sign(c.canonical(self.q)).hex()
  self.primary={k:r[k]for k in entry.MANIFEST_KEYS-{"schema","event","meal","valid_until","approval_ref_sha"}}
  self.primary.update(schema="vptutq-owner-oa-pilot-dispatch-v1",valid_until=S("08:20:00"),approval_ref_sha=c.digest(self.q))
  for tag in ("event","meal"):
   self.primary[tag]={k:r[tag][k]for k in entry.CHILD_KEYS-{"incoming_hash"}};self.primary[tag]["incoming_hash"]=self.contexts[tag]["incoming_hash"]
  self.ps=self.primary_key.sign(entry.can(self.primary)).hex()
 def test_version_decode_and_signed_qualification_read(self):
  self.assertEqual(reserve.decode_reservation(c.canonical(self.e).decode(),self.e["post_signature"],NOW),(self.r,self.e))
  self.assertTrue(w.read_grant_valid(self.grant,self.gs,self.r,self.e,NOW))
  self.assertTrue(w.qualified_receipt_valid(self.q,self.qs,self.r,self.e,self.primary,NOW))
  self.assertFalse(v1.valid_reservation(self.r,NOW))
 def test_read_grant_foreign_owner_proof_ref_time_or_unsigned(self):
  for k,x in (("recipient_hash","0"*64),("proof_digest","0"*64),("event_ref",["VPTUTQ Event Notice","foreign"]),("read_until",S("08:40:00")),("host_contract_sha","0"*64)):
   m=self.grant|{k:x};self.assertFalse(w.read_grant_valid(m,self.read.sign(c.canonical(m)).hex(),self.r,self.e,NOW))
  self.assertFalse(w.read_grant_valid(self.grant,"0"*128,self.r,self.e,NOW))
 def test_qualification_real_context_floor_due_and_activation(self):
  # Creation due is before native activation; a reply after due but before
  # actual invitation activation must not qualify.
  for tag,stamp in (("event","2027-01-01T08:00:00.150000"),("meal",M("08:09:59"))):
   contexts=copy.deepcopy(self.contexts);contexts[tag]["provider_occurred"]=stamp
   self.assertFalse(w.contexts_match(self.r,self.primary,contexts,NOW))
  self.assertTrue(w.contexts_match(self.r,self.primary,self.contexts,NOW))
 def test_signed_qualified_receipt_exact_primary_approval_and_context(self):
  m=copy.deepcopy(self.primary);m["approval_ref_sha"]="0"*64
  self.assertFalse(w.qualified_receipt_valid(self.q,self.qs,self.r,self.e,m,NOW))
  q=copy.deepcopy(self.q);q["contexts"]["event"]["incoming_hash"]="1"*64
  self.assertFalse(w.qualified_receipt_valid(q,self.receipt.sign(c.canonical(q)).hex(),self.r,self.e,self.primary,NOW))
  self.assertFalse(w.qualified_receipt_valid(self.q,"0"*128,self.r,self.e,self.primary,NOW))
 def test_atomic_row_digest_signature_and_stored_verifiers(self):
  v=native._reservation_values(self.e,self.r);row=Row(v)
  self.assertTrue(w.record_matches(row,self.r,self.e,NOW))
  for key in ("reservation_digest","reservation_verifier_pub","reservation_verifier_digest","actor_zalo"):
   self.assertFalse(w.record_matches(Row(v|{key:"foreign"}),self.r,self.e,NOW))
 def test_v2_duplicate_incoming_context_denied(self):
  ctx=copy.deepcopy(self.contexts);m=copy.deepcopy(self.primary);ctx["meal"]["incoming_hash"]=ctx["event"]["incoming_hash"];m["meal"]["incoming_hash"]=ctx["event"]["incoming_hash"]
  self.assertFalse(w.contexts_match(self.r,m,ctx,NOW))
 def test_distinct_qualification_keys(self):
  with patch.object(w,"QUALIFY_RECEIPT_SIGNER_PUBLIC_KEY_HEX",w.QUALIFY_READ_SIGNER_PUBLIC_KEY_HEX):
   self.assertFalse(w.qualifies_ready())
 def dispatch_ctx(self):
  vals=native._reservation_values(self.e,self.r)
  row=Row(name="pilot",**vals,primary_manifest=None,primary_signature=None,primary_digest=None,primary_verifier_pub=None,primary_verifier_digest=None,claim_hash=None,dispatch_receipt_sha=None)
  hint=Row(name="pilot",state="Reserved",reservation_manifest=row.reservation_manifest,reservation_signature=row.reservation_signature)
  def put(table,name,values,**kw):row.update(values)
  fr=types.SimpleNamespace(db=types.SimpleNamespace(get_value=Mock(return_value=hint),set_value=Mock(side_effect=put),commit=Mock(),rollback=Mock(),sql=Mock(return_value=((1,),))))
  def need(v,k):
   if not v:raise RuntimeError(k)
  fake_res=types.SimpleNamespace(decode_reservation=reserve.decode_reservation,reservation_digest=reserve.reservation_digest,reservation_verifier_fields=reserve.reservation_verifier_fields,
      preflight_locked=Mock(return_value=tuple(tuple(self.r[tag]["notice_ref"])for tag in ("event","meal"))),_gate=Mock(return_value=("settings",None,None)))
  ctx={"__package__":"food_order_app.vptutq_events","entry":entry,"policy":v1,"reserve":fake_res,"permit":permit,"route":route,"need":need,"DOC":native.DOC,"json":json,
      "secrets":types.SimpleNamespace(token_hex=lambda n:"c"*64),"_pin":lambda *a:row}
  fn_source("owner_pilot_dispatch.py",{"_primary_matches","_claim_dispatch"},ctx)
  return fr,row,fake_res,ctx
 def test_actual_claim_dispatch_v2_requires_qualified_signature_before_native_claim(self):
  fr,row,res,ctx=self.dispatch_ctx()
  with self.assertRaises(RuntimeError):ctx["_claim_dispatch"](fr,self.primary,self.ps,NOW)
  fr.db.set_value.assert_not_called();fr.db.commit.assert_not_called();res.preflight_locked.assert_not_called()
 def test_atomic_claim_lost_lock_never_commits(self):
  fr,row,res,ctx=self.dispatch_ctx();fr.db.sql.return_value=((0,),)
  with self.assertRaises(RuntimeError):ctx["_claim_dispatch"](fr,self.primary,self.ps,NOW,atomic_qualification=self.q,atomic_qualification_signature=self.qs)
  fr.db.set_value.assert_not_called();fr.db.commit.assert_not_called()
 def test_actual_claim_dispatch_v2_exact_q_and_native_claim(self):
  fr,row,res,ctx=self.dispatch_ctx()
  r,settings,grant=ctx["_claim_dispatch"](fr,self.primary,self.ps,NOW,atomic_qualification=self.q,atomic_qualification_signature=self.qs)
  self.assertEqual(r,self.r);self.assertEqual(settings,"settings");self.assertEqual(grant.phase,"Dispatching")
  fr.db.commit.assert_called_once();self.assertEqual(row.state,"Dispatching");self.assertEqual(row.primary_digest,entry.dig(self.primary))
 def test_actual_claim_receive_v2_exact_signed_primary_and_receive(self):
  vals=native._reservation_values(self.e,self.r)
  row=Row(name="pilot",**vals,primary_manifest=entry.can(self.primary).decode(),primary_signature=self.ps,primary_digest=entry.dig(self.primary),
   claim_hash="c"*64,dispatch_receipt_sha="d"*64,receive_manifest=None,receive_signature=None,receive_digest=None,receive_until=None,receive_receipt_sha=None)
  row["state"]="Awaiting response";row["valid_until"]=entry._time(self.primary["valid_until"])
  q={"schema":"vptutq-owner-oa-pilot-receive-v1","pilot_key":self.r["pilot_key"],"plan_sha":self.r["plan_sha"],"dispatch_receipt_sha":"d"*64,
    "binding_hashes":sorted(fixtures.H(str(n))for n in range(5)),"receive_until":S("08:19:00"),"approval_ref_sha":fixtures.H("receive-approval")}
  sig=self.primary_key.sign(entry.can(q)).hex()
  def need(v,k):
   if not v:raise RuntimeError(k)
  def put(table,name,values,**kw):row.update(values)
  fr=types.SimpleNamespace(db=types.SimpleNamespace(get_value=Mock(return_value=row),set_value=Mock(side_effect=put),commit=Mock(),rollback=Mock(),sql=Mock(return_value=((1,),))))
  rr=types.SimpleNamespace(decode_reservation=reserve.decode_reservation,reservation_digest=reserve.reservation_digest,_gate=Mock(return_value=("settings",None,None)))
  ctx={"__package__":"food_order_app.vptutq_events","entry":entry,"policy":v1,"reserve":rr,"route":route,"need":need,"DOC":native.DOC,
    "json":json,"secrets":types.SimpleNamespace(token_hex=lambda n:"e"*64),"_pin":lambda *a:row}
  fn_source("owner_pilot_receive.py",{"_claim_receive"},ctx)
  m,settings,grant=ctx["_claim_receive"](fr,q,sig,NOW)
  self.assertEqual(m,self.primary);self.assertEqual(settings,"settings");self.assertEqual(grant.phase,"Receiving")
  fr.db.commit.assert_called_once();self.assertEqual(row.state,"Receiving")
 def test_actual_private_qualify_two_native_contexts_and_safe_ledger(self):
  # Actual entry plus actual context selector; only normalized provider GET
  # pages are synthetic. Never any provider socket, reservation write or send.
  tz=dt.timezone(dt.timedelta(hours=7))
  utc=lambda v:int(v.replace(tzinfo=tz).timestamp()*1000)
  site=lambda ms:dt.datetime.fromtimestamp(ms/1000,tz).replace(tzinfo=None)
  uid="990000000000000001";oa="990000000000000002";cfg=types.SimpleNamespace(oa_id=oa)
  rows=[]
  for tag in ("event","meal"):
   z=self.contexts[tag];title=self.f.b["metadata"]["title"]if tag=="event"else self.f.b["meals"][0]["title"]
   row={"src":1,"from_id":uid,"to_id":oa,"type":"text","message":g.request_texts(title,meal=tag=="meal")[0],
        "message_id":"synthetic-incoming-"+tag,"time":utc(c.exact_time(z["provider_occurred"],micros=True))}
   rows.append((row,row["time"],utc(c.exact_time(z["provider_observed"],micros=True))))
  # Exact safe page evidence hash; mock fetch called twice, no network.
  page={"state":"ok","items":[],"requested_epoch_ms":utc(NOW)-1000,"observed_epoch_ms":utc(NOW)}
  prod=types.SimpleNamespace(conversation_page=Mock(return_value=page))
  def collect(fetch,a,b,floor):
   fetch(0,10);fetch(0,10);return rows
  class Auth:
   def __init__(s,*a,**kw):pass
   def _locked(s,fr,now):return self.r,uid
   def settings_current(s,sx):return True
   def read_allowed(s,*args):return True
  hint=Row(state="Reserved",reservation_manifest=c.canonical(self.e).decode(),reservation_signature=self.e["post_signature"])
  fr=types.ModuleType("frappe");fr.db=types.SimpleNamespace(get_value=Mock(return_value=hint),sql=Mock(return_value=((1,),)),rollback=Mock())
  utils=types.ModuleType("frappe.utils");utils.now_datetime=lambda:NOW
  notice=types.SimpleNamespace(site_time=site)
  worker=types.SimpleNamespace(now_ms=lambda:utc(NOW),_utc_ms=utc)
  rr=types.SimpleNamespace(private=lambda f:True,decode_reservation=reserve.decode_reservation,_gate=lambda *a,**k:(cfg,None,uid))
  def need(v,k):
   if not v:raise RuntimeError(k)
  ctx={"__package__":"food_order_app.vptutq_events","policy":v1,"reserve":rr,"g":g,"prod":prod,"DOC":native.DOC,"need":need,
       "sha256":__import__("hashlib").sha256,"ReservationReadAuthority":Auth,"collect_owner_pages":collect,"_QUAL_CAP":ContextVar("synthetic",default=None),"_QUAL_USED":set()}
  fn_source("owner_pilot_qualify.py",{"_select_actual","qualify_atomic_private"},ctx)
  with patch.dict(sys.modules,{"frappe":fr,"frappe.utils":utils}),patch.object(package,"government_worker",worker,create=True),patch.object(package,"notice_audit",notice,create=True):
   # relative import from .notice_audit import site_time requires module key.
   with patch.dict(sys.modules,{"food_order_app.vptutq_events.notice_audit":notice,"food_order_app.vptutq_events.government_worker":worker}):
    receipt=ctx["qualify_atomic_private"](self.grant,self.gs)
  self.assertEqual(receipt["status"],"ATOMIC_OWNER_BOTH_EXACT_REQUESTS_QUALIFIED_NO_SEND")
  self.assertEqual(prod.conversation_page.call_count,2);self.assertEqual(receipt["qualified_projection"]["wire_reads"],2)
  self.assertEqual(receipt["qualified_projection"]["wire_ledger_sha"],c.digest(receipt["safe_read_ledger"]))
  self.assertTrue(receipt["no_send"]);self.assertNotIn(uid.encode(),c.canonical(receipt));self.assertNotIn(b"synthetic-incoming",c.canonical(receipt))
 def test_source_native_entry_points_and_absolute_IPC(self):
  for file,markers in (("owner_pilot_qualify.py",("def qualify_atomic_private","atomic.read_grant_valid","prod.conversation_page","_select_actual")),
        ("owner_pilot_dispatch.py",("qualified_receipt_valid","atomic_qualification","worker._run_one")),
        ("owner_pilot_receive.py",("atomic_envelope=e","pilot.receive_binding_roster","inbound._accept_timed")),
        ("owner_pilot_authority.py",("atomic.gate","atomic.record_matches","entry.verify_receive_binding_roster"))):
   src=(ROOT/"food_order_app/vptutq_events"/file).read_text(encoding="utf8")
   for x in markers:self.assertIn(x,src)
  clock=Mock(side_effect=[0.0,0.5,4.0]);sock=types.SimpleNamespace(settimeout=Mock(),recv=Mock(return_value=b"x"))
  with patch.object(native.time,"monotonic",clock):
   with self.assertRaises(native.Hold):native._recv_exact(sock,3,3.0)
if __name__=="__main__":unittest.main()

