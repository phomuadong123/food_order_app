import copy,datetime as dt,base64,unittest
from hashlib import sha256
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from food_order_app.vptutq_events import owner_pilot_atomic_contract as c
from food_order_app.vptutq_events import domain as d,government_reply_contract as g,owner_pilot_reservation as old
NOW=dt.datetime(2027,1,1,8,0,2)
H=lambda x:sha256(x.encode()).hexdigest()
D=lambda s:'2027-01-01T'+s
M=lambda s:'2027-01-01T'+s+'.000000'
OWNER='SYNTH-ATOMIC-SELF'
class AtomicContract(unittest.TestCase):
 def setUp(self):
  self.pre=Ed25519PrivateKey.from_private_bytes(bytes([19])*32);self.post=Ed25519PrivateKey.from_private_bytes(bytes([29])*32)
  self.p1=self.pre.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw).hex()
  self.p2=self.post.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw).hex()
  self.file=('synthetic-atomic.pdf',base64.b64decode('JVBERi0xLjQKMSAwIG9iago8PCAvVHlwZSAvQ2F0YWxvZyAvUGFnZXMgMiAwIFIgPj4KZW5kb2JqCjIgMCBvYmoKPDwgL1R5cGUgL1BhZ2VzIC9Db3VudCAxIC9LaWRzIFszIDAgUl0gPj4KZW5kb2JqCjMgMCBvYmoKPDwgL1R5cGUgL1BhZ2UgL1BhcmVudCAyIDAgUiAvTWVkaWFCb3ggWzAgMCAzMDAgMjAwXSAvUmVzb3VyY2VzIDw8IC9Gb250IDw8IC9GMSA1IDAgUiA+PiA+PiAvQ29udGVudHMgNCAwIFIgPj4KZW5kb2JqCjQgMCBvYmoKPDwgL0xlbmd0aCA2MSA+PgpzdHJlYW0KQlQgL0YxIDEyIFRmIDIwIDEwMCBUZCAoU3ludGhldGljIFI3NyBhdHRhY2htZW50IG9ubHkpIFRqIEVUCmVuZHN0cmVhbQplbmRvYmoKNSAwIG9iago8PCAvVHlwZSAvRm9udCAvU3VidHlwZSAvVHlwZTEgL0Jhc2VGb250IC9IZWx2ZXRpY2EgPj4KZW5kb2JqCnhyZWYKMCA2CjAwMDAwMDAwMDAgNjU1MzUgZiAKMDAwMDAwMDAwOSAwMDAwMCBuIAowMDAwMDAwMDU4IDAwMDAwIG4gCjAwMDAwMDAxMTUgMDAwMDAgbiAKMDAwMDAwMDI0MSAwMDAwMCBuIAowMDAwMDAwMzUxIDAwMDAwIG4gCnRyYWlsZXIKPDwgL1NpemUgNiAvUm9vdCAxIDAgUiA+PgpzdGFydHhyZWYKNDIxCiUlRU9GCg=='));self.assertEqual(c.byte_sha(self.file[1]),'e74115965be20ec44ab32a4fe7e902474bf3ca64666e2847b44b2f4d9ad6eac5')
  self.b={'metadata':dict(title='Synthetic one meeting',event_type=d.EVENT_TYPES[0],organizer='Synthetic agency',summary='Synthetic',venue='Synthetic room',preparation='',contact='',starts_on=D('10:00:00'),ends_on=D('12:00:00')),'response_deadline':D('09:30:00'),'guest_ids':[OWNER],'notify_ids':[OWNER],'milestones':{k:k=='creation'for k in d.MILESTONES},'request_id':'00000000-0000-4000-8000-000000000001','meals':[dict(title='Synthetic one meal',organizer_agency='SYNTH-ORG',meal_period=d.MEAL_PERIODS[0],venue='Synthetic cafeteria',venue_category=d.VENUE_CATEGORIES[0],meal_starts_on=D('12:30:00'),meal_ends_on=D('13:30:00'),registration_starts_on=None,deadline=D('10:00:00'),guest_ids=[OWNER],notify_ids=[OWNER],notify_times=[D('08:10:00')],open_registration=True)]}
  cm={k:H(k)for k in c.COMMON};cm.update(owner_name=OWNER,observation='SYNTH-OBS',legacy_follower_flag=0)
  self.i=dict(schema=c.INTENT_SCHEMA,**cm,request_id=self.b['request_id'],body_sha=c.digest(self.b),file_sha=c.byte_sha(self.file[1]),file_name_sha=c.byte_sha(self.file[0].encode()),file_bytes=len(self.file[1]),issued_at=D('08:00:00'),intent_until=D('09:20:00'),proof_expires=D('09:45:00')+'.123456',official_expires=D('09:20:00')+'.567890',approval_expires=M('09:55:00'),host_contract_sha=H('host'))
  self.s=self.pre.sign(c.canonical(self.i)).hex()
  def child(kind):
   e=kind=='event';return {'notice_ref':['VPTUTQ Event Notice'if e else'VPTUTQ Meal Notice','SYNTH-N-'+kind],'notice_key':H(kind+'notice'),'object_id':'SYNTH-O-'+kind,'invitation_id':'SYNTH-I-'+kind,'response_epoch':H(kind+'epoch'),'purpose_key':H(kind+'purpose'),'cutoff':D('09:30:00'if e else'10:00:00'),'child_id':None if e else'SYNTH-MEAL-CHILD','activation':D('08:00:00')+('.200000'if e else'.500000'),'due':D('08:00:00')+'.100000'if e else M('08:10:00'),'request_text_sha':H(g.request_texts(self.b['metadata']['title']if e else self.b['meals'][0]['title'],meal=not e)[0])}
  self.w=dict(schema='vptutq-owner-atomic-locked-native-witness-v1',common=cm,request_id=self.i['request_id'],body_sha=self.i['body_sha'],file_sha=self.i['file_sha'],file_name_sha=self.i['file_name_sha'],file_bytes=self.i['file_bytes'],auth_session_sha=H('session'),auth_session_expires=D('09:10:01')+'.120000',host_contract_sha=H('host'),event=child('event'),meal=child('meal'),reserved_at=D('08:00:00'),event_creation=D('08:00:00')+'.100000',event_notice_creation=D('08:00:00')+'.300000',meal_notice_creation=D('08:00:00')+'.600000',actual_notice_counts={'event_guest_reserved':1,'event_creator_ordinary':1,'meal_reserved':1},proof_expires=self.i['proof_expires'],official_expires=self.i['official_expires'],approval_expires=self.i['approval_expires'])
  self.r=c.build_post(self.i,self.s,self.w)
 def ok(self,*,i=None,b=None,file=None,r=None,w=None,s=None,now=NOW,pre_pub=None,post_pub=None):
  i=self.i if i is None else i;b=self.b if b is None else b;file=self.file if file is None else file;r=self.r if r is None else r;w=self.w if w is None else w;s=self.s if s is None else s
  return c.verify_pair(i,b,file,s,pre_pub or self.p1,r,w,self.post.sign(c.canonical(r)).hex(),post_pub or self.p2,now)
 def test_exact_two_signatures_native_chronology(self):self.assertTrue(self.ok())
 def test_v1_unchanged_and_atomic_due_exception_scoped(self):
  p={k:self.r[k]for k in old.ROOT};p['schema']='vptutq-owner-oa-pilot-reservation-v1';self.assertFalse(old.valid_reservation(p,NOW));p['event']=dict(p['event'],due=p['event']['activation']);self.assertTrue(old.valid_reservation(p,NOW))
 def test_no_signer_same_key_no_public_entry(self):
  self.assertFalse(self.ok(post_pub=self.p1));self.assertIsNone(c.INTENT_SIGNER_PUBLIC_KEY_HEX);self.assertIsNone(c.POST_CREATE_SIGNER_PUBLIC_KEY_HEX)
  self.assertFalse(c.signed_intent_preflight(self.i,self.s,NOW))
 def test_wrong_signature(self):self.assertFalse(self.ok(s='0'*128))
 def test_payload_tamper(self):
  b=copy.deepcopy(self.b);b['metadata']['summary']='Changed';self.assertFalse(self.ok(b=b))
 def test_pdf_bytes_and_name_bound(self):
  self.assertFalse(self.ok(file=(self.file[0],self.file[1]+b'X')));self.assertFalse(self.ok(file=('foreign.pdf',self.file[1])))
 def test_self_only_roster(self):
  for k in ('guest_ids','notify_ids'):
   b=copy.deepcopy(self.b);b[k]=[OWNER,'SYNTH-OTHER'];i=dict(self.i,body_sha=c.digest(b));self.assertFalse(c.validate_intent(i,b,self.file,NOW))
   b=copy.deepcopy(self.b);b['meals'][0][k]=[OWNER,'SYNTH-OTHER'];i=dict(self.i,body_sha=c.digest(b));self.assertFalse(c.validate_intent(i,b,self.file,NOW))
 def test_no_extra_milestone_meal_notice_or_meal(self):
  for edit in ['milestone','meal','notify']:
   b=copy.deepcopy(self.b)
   if edit=='milestone':b['milestones']['before_1h']=True
   elif edit=='meal':b['meals'].append(copy.deepcopy(b['meals'][0]))
   else:b['meals'][0]['notify_times'].append(D('08:11:00'))
   i=dict(self.i,body_sha=c.digest(b));self.assertFalse(c.validate_intent(i,b,self.file,NOW))
 def test_min_deadline_proof_official_intent(self):
  for k,v in [('intent_until',D('09:20:01')),('proof_expires',M('08:00:00')),('approval_expires',M('08:00:00')),('official_expires',M('08:00:00'))]:
   self.assertFalse(c.validate_intent(dict(self.i,**{k:v}),self.b,self.file,NOW))
 def test_session_expiry_exact_min_floor(self):
  self.assertFalse(self.ok(r=dict(self.r,valid_until=D('09:10:02'))));self.assertFalse(self.ok(r=dict(self.r,valid_until=D('09:10:00'))))
  self.assertFalse(self.ok(w=dict(self.w,auth_session_expires=M('08:00:01'))))
 def test_expired_now_denied(self):self.assertFalse(self.ok(now=dt.datetime(2027,1,1,9,10,1)))
 def test_all_generated_native_child_fields_tamper_even_resigned(self):
  for tag in ('event','meal'):
   for k,v in self.r[tag].items():
    with self.subTest(tag=tag,key=k):
     p=copy.deepcopy(self.r)
     p[tag][k]=(v+['FOREIGN'])if type(v)is list else ('SYNTH-FORGED'if v is None else str(v)+'x')
     self.assertFalse(self.ok(r=p))
 def test_native_child_witness_mismatch(self):
  w=copy.deepcopy(self.w);w['event']['notice_ref'][1]='SYNTH-FOREIGN';self.assertFalse(self.ok(w=w))
 def test_exact_event_native_creation_due(self):
  self.assertFalse(self.ok(w=dict(self.w,event_creation=M('08:00:00'))));self.assertFalse(self.ok(w=dict(self.w,event_notice_creation=D('08:00:00')+'.150000')))
 def test_creator_recap_ordinary_and_two_children(self):
  for v in [{'event_guest_reserved':1,'event_creator_ordinary':0,'meal_reserved':1},{'event_guest_reserved':1,'event_creator_ordinary':1,'meal_reserved':2},{'event_guest_reserved':True,'event_creator_ordinary':1,'meal_reserved':1}]:self.assertFalse(self.ok(w=dict(self.w,actual_notice_counts=v)))
 def test_backdated_reservation_denied(self):self.assertFalse(self.ok(w=dict(self.w,reserved_at=D('07:59:59'))))
 def test_plan_approval_session_and_host_binding(self):
  for k in ('plan_sha','approval_ref_sha','auth_session_sha','host_contract_sha','intent_signature_sha','oa_uid_hash','body_sha'):
   self.assertFalse(self.ok(r=dict(self.r,**{k:H('foreign-'+k)})))
 def test_role_flag_type_denied(self):
  self.assertFalse(self.ok(i=dict(self.i,legacy_follower_flag=False)))
  w=copy.deepcopy(self.w);w['common']['legacy_follower_flag']=False;self.assertFalse(self.ok(w=w))
 def test_durable_two_signatures_envelope_and_witness(self):
  e=c.envelope(self.i,self.s,self.w,self.r,self.post.sign(c.canonical(self.r)).hex())
  self.assertEqual(c.validate_durable(e,NOW,pre_key=self.p1,post_key=self.p2,host_sha=H("host")),self.r)
  self.assertIsNone(c.validate_durable(e,NOW))
  foreign=copy.deepcopy(e);foreign["witness"]["event_creation"]=M("08:00:00")
  self.assertIsNone(c.validate_durable(foreign,NOW,pre_key=self.p1,post_key=self.p2,host_sha=H("host")))
 def test_durable_host_or_signature_or_expiry_denied(self):
  e=c.envelope(self.i,self.s,self.w,self.r,self.post.sign(c.canonical(self.r)).hex())
  for p1,p2,host,now in ((self.p1,self.p1,H("host"),NOW),(self.p1,self.p2,H("foreign"),NOW),(self.p1,self.p2,H("host"),dt.datetime(2027,1,1,9,10,1))):
   self.assertIsNone(c.validate_durable(e,now,pre_key=p1,post_key=p2,host_sha=host))
if __name__=='__main__':unittest.main(verbosity=2)
