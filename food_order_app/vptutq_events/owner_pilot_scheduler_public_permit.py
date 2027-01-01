"""Scheduler-only candidate permit. No send/grant/write authority.
Native model/controller/adapter and separate-process QA are required. Never
trust caller key or caller truthiness; stored keys must be derived at the
already verified native one-use reservation/primary transition.
"""
from datetime import datetime
import json,re
class Hold(RuntimeError):pass
def need(v,k):
 if not v:raise Hold(k)
def hx(v):return type(v)is str and re.fullmatch('[0-9a-f]{64}',v,re.ASCII)is not None
def _fixed_now(v):return isinstance(v,datetime)and v.tzinfo is None

def reservation_fields_from_verified_signer(manifest,signature,now,policy):
 """Native capability insert only; never accept key parameter from manifest."""
 key=policy.SIGNER_PUBLIC_KEY_HEX
 need(hx(key)and _fixed_now(now)and policy.verify_signature(manifest,signature,key,now),'exact_current_native_reservation_signer')
 return {'reservation_verifier_pub':key,'reservation_verifier_digest':policy.dig(['owner-pilot-scheduler-reservation-verifier-v1',key,policy.dig(manifest),signature])}

def primary_fields_from_verified_signer(manifest,signature,now,entry):
 """Native one-use primary CAS only, distinct public key from reservation."""
 key=entry.SIGNER_PUBLIC_KEY_HEX
 need(hx(key)and _fixed_now(now)and entry.verify_signature(manifest,signature,key,now),'exact_current_native_primary_signer')
 return {'primary_verifier_pub':key,'primary_verifier_digest':entry.dig(['owner-pilot-scheduler-primary-verifier-v1',key,entry.dig(manifest),signature])}

ROW_FIELDS={'name','state','reservation_manifest','reservation_signature','reservation_digest','reserved_until','pilot_key','plan_sha','actor_zalo','primary_manifest','primary_signature','primary_digest','claim_hash','valid_until','dispatch_receipt_sha','reservation_verifier_pub','reservation_verifier_digest','primary_verifier_pub','primary_verifier_digest'}

def read_candidate(row,now,policy,entry):
 """Read only durable immutable row, no global signer needed. This result
 is NOT authorization to exclude a row. Native adapter MUST independently
 perform exact current owner/proof/child/zero-attempt/deadline preflight under
 lock, exact immutable row reread and per-ref compare, otherwise return ().
 """
 try:
  if type(row)is not dict or set(row)!=ROW_FIELDS or not _fixed_now(now) or row['state'] not in ('Reserved','Prepared','Dispatching'):return None
  r=json.loads(row['reservation_manifest']);key=row['reservation_verifier_pub'];sig=row['reservation_signature']
  if type(r)is not dict or not hx(key) or not hx(row['reservation_digest'])or row['reservation_digest']!=policy.dig(r) or row['reservation_verifier_digest']!=policy.dig(['owner-pilot-scheduler-reservation-verifier-v1',key,row['reservation_digest'],sig]) or not policy.verify_signature(r,sig,key,now):return None
  if row['pilot_key']!=r['pilot_key']or row['plan_sha']!=r['plan_sha']or row['actor_zalo']!=r['owner_name']or row['reserved_until']!=policy.clock(r['valid_until']) or not now<row['reserved_until']:return None
  refs=tuple(tuple(r[k]['notice_ref'])for k in ('event','meal'))
  if len(set(refs))!=2 or any(len(x)!=2 for x in refs):return None
  primary=None
  if row['state']=='Dispatching':
   pk=row['primary_verifier_pub'];ps=row['primary_signature'];primary=json.loads(row['primary_manifest'])
   if not hx(pk)or not hx(row['claim_hash'])or row['dispatch_receipt_sha'] or not hx(row['primary_digest']) or row['primary_digest']!=entry.dig(primary) or row['primary_verifier_digest']!=entry.dig(['owner-pilot-scheduler-primary-verifier-v1',pk,row['primary_digest'],ps]) or not entry.verify_signature(primary,ps,pk,now):return None
   if entry._time(primary['valid_until'])!=row['valid_until'] or not now<row['valid_until']<=row['reserved_until'] or any(primary[k]!=r[k] or type(primary[k])is not type(r[k]) for k in policy.OWNER):return None
   if any(primary[tag][k]!=r[tag][k]for tag in ('event','meal')for k in policy.SHARED)or primary['event']['incoming_hash']==primary['meal']['incoming_hash']:return None
  elif any(row[k] for k in ('primary_manifest','primary_signature','primary_digest','claim_hash','dispatch_receipt_sha','primary_verifier_pub','primary_verifier_digest'))or row['valid_until']!=row['reserved_until']:return None
  return {'manifest':r,'reservation_signature':sig,'reservation_verifier_pub':key,'state':row['state'],'primary':primary,'refs':refs,'row_digest':policy.dig([row[k] if not isinstance(row[k],datetime)else row[k].isoformat(timespec='microseconds') for k in sorted(ROW_FIELDS)])}
 except (KeyError,TypeError,ValueError,AttributeError):return None

def scheduler_exclude_native(*a,**k):
 # Deliberate hard-HOLD; no boolean/caller supplied approval seam. The actual
 # native adapter must create one internal read-only capability from row+lock,
 # invoke current exact reservation owner route only, and verify output refs.
 return ()
