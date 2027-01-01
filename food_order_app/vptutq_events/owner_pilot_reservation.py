"""Source-only one-owner pre-dispatch reservation. No transport and no
scheduler integration yet. Signer deliberately absent. Separate from R82.
"""
from datetime import datetime,timedelta
from hashlib import sha256
import json,re
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
SIGNER_PUBLIC_KEY_HEX=None
HEX=re.compile(r'[a-f0-9]{64}\Z',re.ASCII)
SIGNATURE=re.compile(r'[a-f0-9]{128}\Z',re.ASCII)
ROOT={'schema','pilot_key','plan_sha','owner_name','app_uid_hash','oa_uid_hash','account_scope','account_key','oa_account_hash','membership_provenance_sha','legacy_follower_flag','observation','proof_key','proof_digest','event','meal','file_sha','reserved_at','valid_until','approval_ref_sha'}
CHILD={'notice_ref','notice_key','object_id','invitation_id','response_epoch','purpose_key','cutoff','child_id','activation','due','request_text_sha'}
SHARED=('notice_ref','notice_key','object_id','invitation_id','response_epoch','purpose_key','cutoff','child_id')
OWNER=('pilot_key','plan_sha','owner_name','app_uid_hash','oa_uid_hash','account_scope','account_key','oa_account_hash','membership_provenance_sha','legacy_follower_flag','observation','proof_key','proof_digest','file_sha')
def can(v):return json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
def dig(v):return sha256(can(v)).hexdigest()
def hx(v):return type(v)is str and bool(HEX.fullmatch(v))
def name(v):return type(v)is str and 0<len(v)<=140 and v==v.strip() and all(ord(x)>=32 and ord(x)!=127 for x in v)
def clock(v):
 if type(v)is not str:raise ValueError('time_shape')
 t=datetime.fromisoformat(v)
 if t.tzinfo is not None or t.isoformat(timespec='seconds')!=v:raise ValueError('time_shape')
 return t
def native_clock(v):
 if type(v)is not str:raise ValueError('native_time_shape')
 t=datetime.fromisoformat(v)
 if t.tzinfo is not None or t.isoformat(timespec='microseconds')!=v:raise ValueError('native_time_shape')
 return t
def valid_reservation(r,now):
 try:
  if type(r)is not dict or set(r)!=ROOT or r['schema']!='vptutq-owner-oa-pilot-reservation-v1' or not isinstance(now,datetime) or now.tzinfo is not None:return False
  if not all(hx(r[k]) for k in ('pilot_key','plan_sha','app_uid_hash','oa_uid_hash','account_scope','account_key','oa_account_hash','membership_provenance_sha','proof_key','proof_digest','file_sha','approval_ref_sha')) or not all(name(r[k]) for k in ('owner_name','observation')) or type(r['legacy_follower_flag'])is not int or r['legacy_follower_flag']!=0:return False
  reserved=clock(r['reserved_at']);until=clock(r['valid_until'])
  if not reserved<=now<until<=reserved+timedelta(hours=2):return False
  for tag,table in (('event','VPTUTQ Event Notice'),('meal','VPTUTQ Meal Notice')):
   c=r[tag]
   if type(c)is not dict or set(c)!=CHILD or type(c['notice_ref'])is not list or len(c['notice_ref'])!=2 or c['notice_ref'][0]!=table or not name(c['notice_ref'][1]) or not all(name(c[k]) for k in ('object_id','invitation_id')) or not all(hx(c[k]) for k in ('notice_key','response_epoch','purpose_key','request_text_sha')):return False
   if (tag=='event' and c['child_id'] is not None) or (tag=='meal' and not name(c['child_id'])):return False
   activation=native_clock(c['activation']);due=native_clock(c['due']);cutoff=clock(c['cutoff'])
   if not reserved<=activation<=due<cutoff or not until<=cutoff or not now<cutoff:return False
  return all(r['event'][k]!=r['meal'][k] for k in ('notice_ref','notice_key','purpose_key','request_text_sha','invitation_id'))
 except (ValueError,TypeError,KeyError,OverflowError):return False
def verify_signature(r,sig,key,now):
 if not hx(key) or type(sig)is not str or not SIGNATURE.fullmatch(sig) or not valid_reservation(r,now):return False
 try:Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(bytes.fromhex(sig),can(r));return True
 except Exception:return False
def reserved_ref(r,ref,row,now):
 """Pure projection of locked exact native notice, not an authority itself."""
 if not valid_reservation(r,now) or type(ref)is not tuple or len(ref)!=2 or type(row)is not dict:return False
 chosen=[r[x] for x in ('event','meal') if tuple(r[x]['notice_ref'])==ref]
 if len(chosen)!=1:return False
 c=chosen[0]
 expected={'notice_key':c['notice_key'],'object_id':c['object_id'],'invitation_id':c['invitation_id'],'response_epoch':c['response_epoch'],'purpose_key':c['purpose_key'],'child_id':c['child_id'],'recipient_hash':r['oa_uid_hash'],'owner_name':r['owner_name'],'account_key':r['account_key'],'state':'Planned','attempt_count':0,'attempted_on':None,'accepted_on':None,'verified_on':None,'retry_requested_on':None,'delivery_progress_empty':True}
 return set(row)==set(expected) and all(type(row[k])is type(v) and row[k]==v for k,v in expected.items())
def dispatch_matches(r,primary,contexts,now):
 """Exact bridge from signed reservation to separately signed dispatch.
 Contexts originate from native verified complete conversation pages, not
 a public boolean. Actual native adapter must attest these before signing.
 """
 try:
  if not valid_reservation(r,now) or type(primary)is not dict or type(contexts)is not dict or set(contexts)!={'event','meal'}:return False
  if any(primary[k]!=r[k] or type(primary[k])is not type(r[k]) for k in OWNER) or not now<clock(primary['valid_until'])<=clock(r['valid_until']):return False
  chosen=[]
  for tag in ('event','meal'):
   c=r[tag];p=primary[tag];ctx=contexts[tag]
   if any(p[k]!=c[k] for k in SHARED) or not hx(p['incoming_hash']):return False
   required={'account_key','owner_name_hash','recipient_hash','purpose_key','incoming_hash','request_text_sha','provider_occurred','provider_observed'}
   if type(ctx)is not dict or set(ctx)!=required or any(ctx[k]!=v for k,v in {'account_key':r['account_key'],'owner_name_hash':sha256(r['owner_name'].encode()).hexdigest(),'recipient_hash':r['oa_uid_hash'],'purpose_key':c['purpose_key'],'incoming_hash':p['incoming_hash'],'request_text_sha':c['request_text_sha']}.items()):return False
   occurred=native_clock(ctx['provider_occurred']);observed=native_clock(ctx['provider_observed'])
   if not max(native_clock(c['activation']),native_clock(c['due']))<=occurred<=observed<=now or now-occurred>timedelta(hours=48) or not occurred<clock(c['cutoff']):return False
   chosen.append(p['incoming_hash'])
  return len(set(chosen))==2
 except (ValueError,TypeError,KeyError,OverflowError):return False
def native_reservation_authority(fr,ref):
 """Hard-held, no scheduler mutation, no public API; never infer authorization
 from a caller boolean/record existence. Future exact native signed record,
 owner/latest proof, role, phase, row locks and expiry required."""
 if SIGNER_PUBLIC_KEY_HEX is None:return False
 return False
