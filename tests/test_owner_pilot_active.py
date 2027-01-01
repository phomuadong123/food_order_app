"""Isolated pure active owner contract, wire preparation, native claim branches.
No network, real Frappe, site, Docker, provider, production signer or credentials.
"""
import ast,copy,datetime as dt,json,pathlib,sys,types,unittest
from unittest.mock import Mock,patch
from hashlib import sha256
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from food_order_app.vptutq_events import owner_pilot_active_contract as c,government_reply_contract as g,owner_pilot_atomic_contract as p
import test_owner_pilot_atomic_contract as fixture
from food_order_app import secure_oa
NOW=dt.datetime(2027,1,1,8,10,30)
H=fixture.H
def pub(k):return k.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw).hex()
def key(n):return Ed25519PrivateKey.from_private_bytes(bytes([n])*32)
class Active(unittest.TestCase):
 def setUp(self):
  f=fixture.AtomicContract();f.setUp();self.f=f;self.r=f.r;self.e=p.envelope(f.i,f.s,f.w,f.r,f.post.sign(p.canonical(f.r)).hex())
  self.a=key(71);self.b=key(72)
  for mod,k,v in ((p,"INTENT_SIGNER_PUBLIC_KEY_HEX",f.p1),(p,"POST_CREATE_SIGNER_PUBLIC_KEY_HEX",f.p2),(p,"HOST_CONTRACT_SHA",H("host")),
      (c,"PRIMARY_KEY",pub(self.a)),(c,"EVIDENCE_KEY",pub(self.b)),(c,"HOST_SHA",H("active-host"))):
   q=patch.object(mod,k,v);q.start();self.addCleanup(q.stop)
  r=self.r;self.base={"pilot_key":r["pilot_key"],"reservation_digest":p.digest(self.e),"plan_sha":r["plan_sha"],"account_key":r["account_key"],
      "owner_name_hash":H(r["owner_name"]),"recipient_hash":r["oa_uid_hash"],"proof_digest":r["proof_digest"],"host_sha":c.HOST_SHA}
  self.m=dict(self.base,schema=c.PRIMARY_SCHEMA,approval_sha=H("approval"),official_policy_sha=H("policy"),exclusive_writer_sha=H("writer"),
      file_sha=r["file_sha"],event_ref=r["event"]["notice_ref"],meal_ref=r["meal"]["notice_ref"],valid_until="2027-01-01T08:20:00",
      stages=list(c.PHASES),no_paid_fallback=True,no_retry=True)
  self.file={"phase":"invitation_file","state":"accepted","fee_alert":False,"observed_on":"2027-01-01T08:10:10.000000"}
  self.fc=dict(self.base,schema=c.FILE_SCHEMA,file_sha=r["file_sha"],accepted_receipt_sha=p.digest(self.file),evidence_sha=H("owner readback"),
      confirmed_on="2027-01-01T08:10:20.000000",valid_until="2027-01-01T08:20:00",source="owner_opened_exact_file")
 def test_signed_current_primary(self):
  self.assertTrue(c.primary(self.m,self.a.sign(p.canonical(self.m)).hex(),self.r,self.e,NOW))
 def test_signed_foreign_owner_proof_file_deadline_ref_and_stage_denied(self):
  for k,v in (("recipient_hash",H("foreign")),("proof_digest",H("wrong")),("file_sha",H("other")),("event_ref",["foreign","name"]),
      ("valid_until","2027-01-01T10:00:00"),("stages",list(reversed(c.PHASES))),("no_paid_fallback",False),("no_retry",False)):
   m=dict(self.m,**{k:v});self.assertFalse(c.primary(m,self.a.sign(p.canonical(m)).hex(),self.r,self.e,NOW),k)
 def test_no_signer_or_same_key(self):
  for k,v in (("PRIMARY_KEY",None),("EVIDENCE_KEY",c.PRIMARY_KEY)):
   with patch.object(c,k,v):self.assertFalse(c.ready())
 def test_file_confirm_exact_distinct_signature_and_receipt(self):
  self.assertTrue(c.confirm_file(self.fc,self.b.sign(p.canonical(self.fc)).hex(),self.r,self.e,self.file,NOW))
  self.assertFalse(c.confirm_file(self.fc,self.a.sign(p.canonical(self.fc)).hex(),self.r,self.e,self.file,NOW))
  for k,v in (("accepted_receipt_sha",H("wrong")),("file_sha",H("other")),("source","guessed"),("confirmed_on","2027-01-01T08:10:00.000000")):
   f=dict(self.fc,**{k:v});self.assertFalse(c.confirm_file(f,self.b.sign(p.canonical(f)).hex(),self.r,self.e,self.file,NOW))
 def test_file_first_and_no_replay(self):
  self.assertEqual(c.next_phase([],False),"invitation_file")
  self.assertIsNone(c.next_phase([self.file],False))
  self.assertEqual(c.next_phase([self.file],True),"confirmation")
  event={"phase":"confirmation","state":"accepted","fee_alert":False}
  self.assertEqual(c.next_phase([self.file,event],True),"meal_reminder")
  for state in ("unknown","held","rejected"):
   self.assertIsNone(c.next_phase([dict(self.file,state=state)],True))
  self.assertIsNone(c.next_phase([dict(self.file,fee_alert=True)],True))
  self.assertIsNone(c.next_phase([event],True))
 def test_receive_exact_all_three_accepted(self):
  accepted=[self.file,{"phase":"confirmation","state":"accepted","fee_alert":False},{"phase":"meal_reminder","state":"accepted","fee_alert":False}]
  ds=p.digest(accepted);m=dict(self.base,schema=c.RECEIVE_SCHEMA,dispatch_receipt_sha=ds,accepted_receipts_sha=p.digest(accepted),
      receive_until="2027-01-01T08:20:00",approval_sha=H("receive"))
  self.assertTrue(c.receive(m,self.b.sign(p.canonical(m)).hex(),self.r,self.e,ds,accepted,NOW))
  self.assertFalse(c.receive(m,self.a.sign(p.canonical(m)).hex(),self.r,self.e,ds,accepted,NOW))
 def test_actual_error0_without_id_accepted_unverified_not_failed(self):
  for body in ({"error":0},{"error":0,"message":"Success","data":{"other":"shape"}},{"error":0,"data":None}):
   x=c.ack(body,"12345");self.assertEqual(x.state,"accepted");self.assertIsNone(x.message_id)
  self.assertEqual(c.ack({"error":0,"data":{"user_id":"12345","message_id":"xyz"}},"12345").message_id,"xyz")
  self.assertEqual(c.ack({"error":0,"data":{"user_id":"12346"}},"12345").state,"unknown")
  self.assertTrue(c.ack({"error":0,"data":{"charged":1}},"12345").fee_alert)
  self.assertEqual(c.ack({"error":-1},"12345").state,"rejected")
  self.assertEqual(c.ack({"error":True},"12345").state,"unknown")
 def test_explicit_fee_markers_hold_account_quota_upload_and_id_scope(self):
  valid={"error":0,"data":{"oa_id":"12345","is_verified":True,"oa_type":4}}
  self.assertTrue(c.verified_account(valid,"12345"))
  self.assertFalse(c.verified_account({**valid,"billing":{"fee":0}},"12345"))
  q={"error":0,"data":{"remain":1000,"total":1000,"type":"active","fee":0}}
  self.assertIsNone(c.quota(q))
  self.assertIsNone(c.upload_token({"error":0,"data":{"token":"SyntheticToken","paid":False}}))
  self.assertTrue(c.ack({"error":0,"data":{"message_id":"known","fee":0}},"12345").fee_alert)
  self.assertTrue(c.ack({"error":-1,"fee":0},"12345").fee_alert)
  self.assertTrue(c.ack({"fee":0},"12345").fee_alert)
  self.assertIsNone(c.ack({"error":0,"data":{"message_id":"unscoped"}},"12345").message_id)
  self.assertIsNone(c.ack({"error":0,"data":{"message_id":"extra","user_id":"12345","unexpected":True}},"12345").message_id)
  self.assertEqual(c.ack({"error":0,"data":{"message_id":"known","user_id":"12345"}},"12345").message_id,"known")
 def test_quota_account_not_reactive_or_invented(self):
  self.assertEqual(c.quota({"error":0,"data":{"remain":1000,"total":1000,"type":"active"}}),(1000,1000))
  for d in ({"remain":1000,"total":1000,"type":"reply"},{"remain":1001,"total":1000,"type":"active"},{"remain":True,"total":1000,"type":"active"},
    {"remain":1000,"total":1000,"type":"active","message_id":"inbound"}):
   self.assertIsNone(c.quota({"error":0,"data":d}))
 def test_exact_direct_file_and_event_meal_buttons(self):
  uid="12345";f=c.file_message(uid,"synthetic_upload_token")
  self.assertEqual(f,{"recipient":{"user_id":uid},"message":{"attachment":{"type":"file","payload":{"token":"synthetic_upload_token"}}}})
  for phase,choices in c.CHOICES.items():
   tokens={choice:"#VPT1."+(chr(65+i)*40)for i,choice in enumerate(choices)}
   mapping={choice:g.action_hash(tokens[choice])for choice in choices}
   message=g.redacted_message("Synthetic",mapping,mode="oa.query.show",kind="event"if phase=="confirmation"else "meal")
   payload=c.button_message(uid,message,lambda h,k:tokens[k],phase)
   self.assertEqual(payload["recipient"],{"user_id":uid})
   self.assertEqual([x["title"]for x in payload["message"]["attachment"]["payload"]["buttons"]],[g.CHOICES[k]for k in choices])
   self.assertEqual([x["payload"]for x in payload["message"]["attachment"]["payload"]["buttons"]],list(tokens.values()))
 def test_wire_exact_prepared_no_network(self):
  # Import only transport actual functions using isolated fake native prod.
  root=pathlib.Path(__file__).resolve().parents[1]/"food_order_app/vptutq_events"
  tree=ast.parse((root/"owner_pilot_active_transport.py").read_bytes())
  import requests
  from urllib.parse import urlsplit,parse_qs
  ctx={"requests":requests,"secure_oa":secure_oa,"g":g,"c":c,"json":json,"urlsplit":urlsplit,"parse_qs":parse_qs}
  exec(compile(ast.Module(body=[x for x in tree.body if isinstance(x,ast.FunctionDef)and x.name in ("prepared","_message_exact")],type_ignores=[]),"<wire>","exec"),ctx)
  prepare=ctx["prepared"];token="SyntheticToken123456789";uid="12345"
  q=prepare(token,uid,"invitation_file","POST",c.QUOTA_URL)
  self.assertIsNotNone(q);self.assertEqual(q.body,None);self.assertEqual(q.headers["Content-Type"],"application/json")
  payload=c.file_message(uid,"SyntheticUpload123")
  req=prepare(token,uid,"invitation_file","POST",c.MESSAGE_URL,payload=payload);self.assertEqual(json.loads(req.body),payload)
  self.assertIsNone(prepare(token,uid,"invitation_file","POST",c.MESSAGE_URL,payload={**payload,"recipient":{"message_id":"fake"}}))
  self.assertIsNone(prepare(token,uid,"receive","POST",c.MESSAGE_URL,payload=payload))
  self.assertIsNone(prepare(token,uid,"invitation_file","POST",c.QUOTA_URL,payload={}))
  self.assertIsNotNone(prepare(token,uid,"invitation_file","POST",c.UPLOAD_URL,files={"file":self.f.file}))
  self.assertIsNone(prepare(token,uid,"confirmation","POST",c.UPLOAD_URL,files={"file":self.f.file}))
  self.assertIsNone(prepare(token,uid,"invitation_file","POST","https://example.com",payload=payload))
 def test_native_claim_both_and_phase_source_protocol(self):
  root=pathlib.Path(__file__).resolve().parents[1]/"food_order_app/vptutq_events"
  tree=ast.parse((root/"owner_pilot_active_native.py").read_bytes())
  nodes={x.name:x for x in tree.body if isinstance(x,ast.FunctionDef)}
  # Exact source structure: both business notification claims and pilot claim
  # are committed before source-only transport entry, no general scheduling.
  names=[x.func.attr for x in ast.walk(nodes["_claim_both"])if isinstance(x,ast.Call)and isinstance(x.func,ast.Attribute)]
  self.assertIn("commit",names);self.assertIn("_evaluation",names)
  self.assertLess(names.index("commit"),names.index("rollback"))
  body=ast.unparse(nodes["dispatch_phase_private"])
  self.assertLess(body.index("_claim_phase("),body.index("transport.Wire("))
  self.assertLess(body.index("wire.check_quota()"),body.index("wire.send(payload)"))
  self.assertNotIn("reply_context",body)
  self.assertNotIn("production_oa.run",body)

 def _native_funcs(self,names,ctx):
  root=pathlib.Path(__file__).resolve().parents[1]/"food_order_app/vptutq_events"
  tree=ast.parse((root/"owner_pilot_active_native.py").read_bytes())
  exec(compile(ast.Module(body=[x for x in tree.body if isinstance(x,ast.FunctionDef)and x.name in names],type_ignores=[]),"<active-native>","exec"),ctx)
  return ctx
 def test_actual_native_claim_phase_only_exact_next_and_file_evidence(self):
  class Row(dict):__getattr__=dict.__getitem__
  r,e=self.r,self.e
  rows={"event":Row(name="event"),"meal":Row(name="meal")}
  x={"event":{"receipts":[self.file],"phase_claim":None,"file_confirmation":None},"meal":{"receipts":[],"phase_claim":None,"file_confirmation":None}}
  specs={k:{"context":{},"snapshot":{}}for k in rows}
  rec=Row(state="Dispatching")
  fr=types.SimpleNamespace(db=types.SimpleNamespace(set_value=Mock(),commit=Mock()))
  def need(v,k):
   if not v:raise RuntimeError(k)
  ctx=self._native_funcs({"_claim_phase","_tag","_receipts"},{"_load":Mock(return_value=(r,e,None,None,None,rows,rec,None,x,specs)),
      "now":lambda:NOW,"need":need,"c":c,"p":p,"audit":types.SimpleNamespace(append=Mock(return_value="claim-log"),step_snapshot=Mock(return_value={})),
      "d":types.SimpleNamespace(canonical=p.canonical),"secrets":types.SimpleNamespace(token_hex=lambda n:H("phase"))})
  claim=ctx["_claim_phase"]
  with self.assertRaises(RuntimeError):claim(fr,self.m,"sig","confirmation",None,None)
  with self.assertRaises(RuntimeError):claim(fr,self.m,"sig","meal_reminder",None,None)
  fr.db.commit.assert_not_called()
  nonce=claim(fr,self.m,"sig","confirmation",self.fc,self.b.sign(p.canonical(self.fc)).hex())
  self.assertEqual(nonce,H("phase"));fr.db.commit.assert_called_once()
  self.assertEqual(x["event"]["phase_claim"],{"phase":"confirmation","nonce":nonce,"claim_log":"claim-log"})
  with self.assertRaises(RuntimeError):claim(fr,self.m,"sig","confirmation",self.fc,self.b.sign(p.canonical(self.fc)).hex())
  fr.db.commit.assert_called_once()
 def test_actual_native_claim_both_one_commit_before_readback(self):
  class Row(dict):__getattr__=dict.__getitem__
  r,e=self.r,self.e;rows={"event":Row(name="event"),"meal":Row(name="meal")};rec=Row(name="pilot",claim_hash=H("claim"))
  x={k:{"receipts":[]}for k in rows};specs={k:{"fingerprint":H(k),"context":{},"snapshot":{}}for k in rows}
  fr=types.SimpleNamespace(db=types.SimpleNamespace(set_value=Mock(),commit=Mock(),rollback=Mock()))
  order=Mock();order.attach_mock(fr.db.set_value,"write");order.attach_mock(fr.db.commit,"commit");order.attach_mock(fr.db.rollback,"rollback")
  read=Mock(return_value=(r,e,None,None,None,rows,rec,None,x,specs));order.attach_mock(read,"read")
  def need(v,k):
   if not v:raise RuntimeError(k)
  ctx=self._native_funcs({"_claim_both","_receipts"},{"now":lambda:NOW,"_decode":Mock(return_value=(r,e,None,None,None,rows,rec)),
      "_parts":Mock(return_value=(None,specs)),"_load":read,"need":need,"DOC":"Pilot","c":c,"p":p,"d":types.SimpleNamespace(canonical=p.canonical),
      "secrets":types.SimpleNamespace(token_hex=lambda n:H("claim")),"notices":types.SimpleNamespace(FrappeNoticeStore=types.SimpleNamespace(_evaluation=Mock(return_value="log")))})
  ctx["_claim_both"](fr,self.m,"sig")
  self.assertEqual([v[0]for v in order.mock_calls],["write","write","write","commit","read","rollback"])
  for call in fr.db.set_value.call_args_list[:2]:
   self.assertEqual(call.args[2]["state"],"Sending");self.assertEqual(call.args[2]["attempt_count"],1)
 def test_callback_active_branch_exact_not_general_provider_enable(self):
  root=pathlib.Path(__file__).resolve().parents[1]/"food_order_app/vptutq_events"
  for file,func in (("inbound.py","_accept_timed"),("government_actions.py","apply_verified_action")):
   tree=ast.parse((root/file).read_bytes());node=next(x for x in tree.body if isinstance(x,ast.FunctionDef)and x.name==func)
   src=ast.unparse(node);self.assertIn("type(active) is not ActiveReceiveAuthority",src);self.assertIn("active.receive_action",src)
  src=(root/"owner_pilot_active_native.py").read_text(encoding="utf8")
  self.assertIn('elif binding.activated_on or binding.provider_message_hash or binding.sent_epoch_ms:return None',src)
  self.assertIn('inbound._accept_timed(data,active=authority)',src)


 def test_actual_native_receipt_immutable_audit_tamper(self):
  from food_order_app.vptutq_events import domain as domain
  class Row(dict):__getattr__=dict.__getitem__
  context={"notice_type":"Event","notice_key":H("notice"),"due_on":NOW-dt.timedelta(seconds=30),"source_revision":1,
    "recipient_zalo":self.r["owner_name"],"account_key":self.r["account_key"],"recipient_uid":"12345"}
  spec={"context":context,"snapshot":{"steps":[{"name":"invitation_file","file":{"sha256":self.r["file_sha"]}}]},"mapping":{}}
  step={"steps":spec["snapshot"]["steps"]};sha=domain.digest(step);epoch=1800000000000
  site=lambda n:None if n is None else NOW+dt.timedelta(milliseconds=n-epoch)
  z={"phase":"invitation_file","state":"accepted","reason":"active_provider_accepted_unverified","fee_alert":False,
    "attempted_epoch_ms":epoch,"observed_epoch_ms":epoch+1000,"observed_on":site(epoch+1000).isoformat(timespec="microseconds"),
    "upload_epoch_ms":epoch-1000,"provider_message_hash":None,"quota_before":[1000,1000],"quota_after":[1000,1000],
    "fee_accounting_verified":False,"delivery_verified":False,"binding_hashes":[],"claim_log":"claim","result_log":"result"}
  claim=Row(context|{"name":"claim","phase":"Claim","step":"invitation_file","observed_on":site(epoch-2000),"attempt_no":1,"outcome":"Claimed",
    "reason_code":None,"attempted_on":None,"upload_attempted_on":None,"accepted_on":None,"verified_on":None,"provider_message_id":None,"provider_message_time":None,"content_sha256":sha,"verification_basis":None})
  result=Row(claim|{"name":"result","phase":"Result","observed_on":site(epoch+1000),"outcome":"OA accepted unverified",
       "reason_code":z["reason"],"attempted_on":site(epoch),"upload_attempted_on":site(epoch-1000),"accepted_on":site(epoch+1000),
       "verification_basis":"active_receipt_sha256:"+p.digest({k:v for k,v in z.items()if k!="result_log"})})
  for row in (claim,result):
   row["log_key"]=domain.digest(["notice-log-v1",row.notice_type,row.notice_key,str(row.due_on),1,row.phase,1,row.step,0,row.outcome,row.reason_code or "",sha,row.account_key])
  logs={"claim":claim,"result":result}
  fr=types.SimpleNamespace(db=types.SimpleNamespace(get_value=lambda table,name,*a,**k:logs.get(name)))
  def need(v,key):
   if not v:raise RuntimeError(key)
  names={"_receipt_exact","_same_context","_log"}
  ctx=self._native_funcs(names,{"need":need,"audit":types.SimpleNamespace(LOG="Log",CONTEXT_FIELDS=tuple(context),step_snapshot=lambda s,n:step,site_time=site),
    "c":c,"g":g,"p":p,"d":domain,"timedelta":dt.timedelta})
  root=pathlib.Path(__file__).resolve().parents[1]/"food_order_app/vptutq_events";tree=ast.parse((root/"owner_pilot_active_native.py").read_bytes())
  assign=next(x for x in tree.body if isinstance(x,ast.Assign)and any(isinstance(t,ast.Name)and t.id=="RECEIPT_FIELDS"for t in x.targets))
  exec(compile(ast.Module(body=[assign],type_ignores=[]),"<receipt-fields>","exec"),ctx)
  verify=ctx["_receipt_exact"];verify(fr,z,spec,"invitation_file")
  for k,v in (("state","rejected"),("reason","active_other"),("provider_message_hash",H("fake-id")),("attempted_epoch_ms",True),("quota_before",[True,1000]),("quota_before",[999,1000]),("quota_after",[999,1000]),("observed_epoch_ms",epoch+1001),("fee_alert",True),("result_log","foreign"),("delivery_verified",True)):
   with self.assertRaises((RuntimeError,TypeError,ValueError),msg=k):verify(fr,dict(z,**{k:v}),spec,"invitation_file")
  # Fee-marker receipt can never be flipped from true to false even with
  # a still-valid reason and other fields; immutable basis binds full receipt.
  flagged=dict(z,fee_alert=True,reason="active_fee_marker_unexpected")
  result["reason_code"]=flagged["reason"];result["verification_basis"]="active_receipt_sha256:"+p.digest({k:v for k,v in flagged.items()if k!="result_log"})
  result["log_key"]=domain.digest(["notice-log-v1",result.notice_type,result.notice_key,str(result.due_on),1,result.phase,1,result.step,0,result.outcome,result.reason_code,sha,result.account_key])
  verify(fr,flagged,spec,"invitation_file")
  with self.assertRaises(RuntimeError):verify(fr,dict(flagged,fee_alert=False),spec,"invitation_file")
  result["recipient_zalo"]="foreign"
  with self.assertRaises(RuntimeError):verify(fr,flagged,spec,"invitation_file")
 def test_progress_fake_file_digest_not_authority(self):
  class Row(dict):__getattr__=dict.__getitem__
  x={"mode":"government_v2_active","account_key":self.r["account_key"],"fingerprint":H("f"),"attempt":1,
     "claim":H("claim"),"evaluation_log":"evaluation","receipts":[],"phase_claim":None,"file_confirmation":H("fake-digest")}
  rows={"event":Row(delivery_progress=json.dumps(x),attempt_count=1,retry_requested_on=None,state="Sending"),
      "meal":Row(delivery_progress=json.dumps(dict(x,evaluation_log="evaluation-meal",file_confirmation=None)),attempt_count=1,retry_requested_on=None,state="Sending")}
  specs={k:{"fingerprint":H("f"),"snapshot":{},"context":{}}for k in rows}
  def need(v,key):
   if not v:raise RuntimeError(key)
  ctx=self._native_funcs({"_progress","_receipts"},{"json":json,"need":need,"c":c,"p":p,"audit":types.SimpleNamespace(evaluation_context=lambda x:({},{})),
      "_same_context":lambda x,y:True})
  with self.assertRaisesRegex(RuntimeError,"active_durable_signed_file_confirmation"):
   ctx["_progress"](None,rows,specs,self.r,self.e,H("claim"),NOW)

if __name__=="__main__":unittest.main(verbosity=2)

