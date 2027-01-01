"""Private signed reservation owner-context READ ONLY.
No dispatch authority, no provider send, no native mutation. Requires separate
root GO and independently reviewed host evidence before actual provider read.
"""
import json
from contextvars import ContextVar
from hashlib import sha256
from . import owner_pilot_reservation as policy,owner_pilot_reservation_native as reserve
from . import government_reply_contract as g,production_oa as prod
from .owner_pilot_receive import collect_owner_pages
DOC='VPTUTQ OA Owner Pilot'
READ_HOST_CONTRACT_SHA=None  # V1 historical gate unchanged
_QUAL_CAP=ContextVar('vptutq_atomic_qualification_read',default=None)
_QUAL_USED=set()
def _trusted_read_host():
 # Independent durable per-wire intent/ACK/receipt bridge not yet supplied.
 return False
class Hold(RuntimeError):pass
def need(ok,k):
 if not ok:raise Hold(k)
class ReservationReadAuthority:
 def __init__(self,pilot_key,settings,recipient_hash,*,atomic_grant=None,atomic_signature=None):
  self.pilot_key=pilot_key;self.settings=settings;self.recipient_hash=recipient_hash
  self.atomic_grant=atomic_grant;self.atomic_signature=atomic_signature
 def _locked_atomic(self,fr,now):
  from . import owner_pilot_atomic_workflow as atomic,owner_pilot_atomic_contract as ac
  cap=_QUAL_CAP.get()
  if cap is None or cap['grant']!=self.atomic_grant or cap['signature']!=self.atomic_signature or not reserve.private(fr):return None
  if fr.db.sql('SELECT IS_USED_LOCK(%s)=CONNECTION_ID()',(cap['lock'],))!=((1,),):return None
  hint=fr.db.get_value(DOC,{'pilot_key':self.pilot_key},('name','state','reservation_manifest','reservation_signature'),as_dict=True)
  if not hint or hint.state!='Reserved':return None
  decoded=reserve.decode_reservation(hint.reservation_manifest,hint.reservation_signature,now)
  if not decoded:return None
  r,e=decoded
  if e is None or not atomic.read_grant_valid(self.atomic_grant,self.atomic_signature,r,e,now):return None
  refs=reserve.preflight_locked(fr,r,hint.reservation_signature,'Reserved',now,atomic_envelope=e)
  if refs!=tuple(tuple(r[x]['notice_ref'])for x in ('event','meal')):return None
  gate=reserve._gate(fr,r,hint.reservation_signature,'Reserved',now,atomic_envelope=e)
  if gate is None:return None
  settings,_,uid=gate
  row=fr.db.get_value(DOC,hint.name,('state','pilot_key','plan_sha','actor_zalo','reservation_manifest','reservation_signature','reservation_digest','reserved_until',
      'reservation_verifier_pub','reservation_verifier_digest','claim_hash','primary_manifest'),as_dict=True,for_update=True)
  if not row or row.state!='Reserved' or not atomic.record_matches(row,r,e,now)or row.claim_hash or row.primary_manifest or settings!=self.settings or sha256(uid.encode()).hexdigest()!=self.recipient_hash:return None
  return r,uid
 def _locked(self,fr,now):
  if self.atomic_grant is not None:return self._locked_atomic(fr,now)
  if READ_HOST_CONTRACT_SHA is None or not _trusted_read_host() or policy.SIGNER_PUBLIC_KEY_HEX is None or not reserve.private(fr) or not policy.hx(self.pilot_key):return None
  hint=fr.db.get_value(DOC,{'pilot_key':self.pilot_key},('name','state','reservation_manifest','reservation_signature'),as_dict=True)
  if not hint or hint.state!='Reserved':return None
  try:r=json.loads(hint.reservation_manifest)
  except (TypeError,ValueError):return None
  refs=reserve.preflight_locked(fr,r,hint.reservation_signature,'Reserved',now)
  if not refs or refs!=tuple(tuple(r[x]['notice_ref']) for x in ('event','meal')):return None
  gate=reserve._gate(fr,r,hint.reservation_signature,'Reserved',now)
  if gate is None:return None
  settings,_,uid=gate
  p=fr.db.get_value(DOC,hint.name,('state','pilot_key','plan_sha','actor_zalo','reservation_manifest','reservation_signature','reservation_digest','reserved_until','claim_hash','primary_manifest'),as_dict=True,for_update=True)
  if not p or p.state!='Reserved' or p.pilot_key!=r['pilot_key'] or p.plan_sha!=r['plan_sha'] or p.actor_zalo!=r['owner_name'] or p.reservation_manifest!=hint.reservation_manifest or p.reservation_signature!=hint.reservation_signature or p.reservation_digest!=policy.dig(r) or p.reserved_until!=policy.clock(r['valid_until']) or p.claim_hash or p.primary_manifest or settings!=self.settings or sha256(uid.encode()).hexdigest()!=self.recipient_hash:return None
  return r,uid
 def settings_current(self,settings):
  import frappe as fr
  from frappe.utils import now_datetime
  if settings!=self.settings:return False
  try:return self._locked(fr,now_datetime()) is not None
  finally:fr.db.rollback()
 def read_allowed(self,settings,uid,offset,count):
  return settings==self.settings and type(uid)is str and sha256(uid.encode()).hexdigest()==self.recipient_hash and type(offset)is int and offset in (0,5,10,15,20) and type(count)is int and count==10 and self.settings_current(settings)
def _select_actual(rows,r,uid,oa,now_ms):
 from .notice_audit import site_time
 contexts={}
 # Each group is genuine normalized data with original observation time;
 # overlap already verified/deduplicated. No raw provider content is retained
 # after selecting exact message hashes; no synthetic or generic title fallback.
 for tag in ('event','meal'):
  c=r[tag];matches=[]
  for row,requested,observed in rows:
   if row['src']!=1 or row['from_id']!=uid or row['to_id']!=oa or row['type']!='text':continue
   text=g.normalized_request(row['message'])
   if not text or sha256(text.encode()).hexdigest()!=c['request_text_sha']:continue
   occurred_local=site_time(row['time']);observed_local=site_time(observed)
   if not occurred_local or not observed_local or not max(policy.native_clock(c['activation']),policy.native_clock(c['due']))<=occurred_local<=observed_local<policy.clock(c['cutoff']):continue
   ctx=g.ReplyContext(r['account_key'],oa,uid,row['message_id'],row['time'],observed,c['purpose_key'])
   if ctx.valid(now_ms):matches.append(ctx)
  need(bool(matches),'exact_qualifying_owner_request_missing')
  matches.sort(key=lambda x:x.occurred_ms,reverse=True)
  need(len(matches)==1 or matches[0].occurred_ms!=matches[1].occurred_ms,'exact_qualifying_owner_request_ambiguous')
  cxt=matches[0];contexts[tag]={'account_key':r['account_key'],'owner_name_hash':sha256(r['owner_name'].encode()).hexdigest(),'recipient_hash':r['oa_uid_hash'],'purpose_key':c['purpose_key'],'incoming_hash':cxt.incoming_hash,'request_text_sha':c['request_text_sha'],'provider_occurred':site_time(cxt.occurred_ms).isoformat(timespec='microseconds'),'provider_observed':site_time(cxt.observed_ms).isoformat(timespec='microseconds')}
 need(contexts['event']['incoming_hash']!=contexts['meal']['incoming_hash'],'distinct_qualifying_incoming_ids')
 return contexts
def qualify_private(pilot_key):
 need(READ_HOST_CONTRACT_SHA is not None and _trusted_read_host() and policy.SIGNER_PUBLIC_KEY_HEX is not None,'SOURCE_ONLY_HARD_HOLD_DURABLE_HOST')
 import frappe as fr
 from frappe.utils import now_datetime
 from .government_worker import now_ms,_utc_ms
 need(reserve.private(fr) and policy.hx(pilot_key),'exact_private_read_only_reservation')
 hint=fr.db.get_value(DOC,{'pilot_key':pilot_key},('state','reservation_manifest','reservation_signature'),as_dict=True)
 need(hint and hint.state=='Reserved','exact_pre_dispatch_reservation')
 r=json.loads(hint.reservation_manifest);now=now_datetime()
 need(policy.verify_signature(r,hint.reservation_signature,policy.SIGNER_PUBLIC_KEY_HEX,now),'exact_signed_reservation_read')
 gate=reserve._gate(fr,r,hint.reservation_signature,'Reserved',now);need(gate is not None,'exact_current_qualified_owner')
 settings,_,uid=gate;fr.db.rollback()
 auth=ReservationReadAuthority(pilot_key,settings,r['oa_uid_hash'])
 try:
  locked=auth._locked(fr,now_datetime());need(locked and locked[0]==r and locked[1]==uid,'exact_current_reserved_scope')
 finally:fr.db.rollback()
 floor=min(_utc_ms(max(policy.native_clock(r[tag]['activation']),policy.native_clock(r[tag]['due']))) for tag in ('event','meal'))
 rows=collect_owner_pages(lambda offset,count:prod.conversation_page(settings,uid,offset,count,reservation_read=auth),settings.oa_id,uid,floor)
 contexts=_select_actual(rows,r,uid,settings.oa_id,now_ms())
 need(auth.settings_current(settings),'exact_scope_after_conversation_read')
 return {'status':'OWNER_PILOT_BOTH_EXACT_REQUESTS_QUALIFIED_NO_SEND','pilot_key':pilot_key,'reservation_digest':policy.dig(r),'safe_contexts':contexts,'no_native_write':True,'no_send':True,'no_dispatch_approval':True}


def qualify_atomic_private(grant,signature):
 """Private V2 read only, one separately signed host grant in this process.
 External root-approved host must durably seal its grant/actual read receipts;
 never called from ordinary scheduler or whitelisted API. No provider send.
 """
 import frappe as fr
 from frappe.utils import now_datetime
 from .government_worker import now_ms,_utc_ms
 from . import owner_pilot_atomic_workflow as atomic,owner_pilot_atomic_contract as ac
 need(atomic.qualifies_ready()and reserve.private(fr)and type(grant)is dict,'atomic_qualification_authority')
 now=now_datetime();hint=fr.db.get_value(DOC,{'pilot_key':grant.get('pilot_key')},('state','reservation_manifest','reservation_signature'),as_dict=True)
 need(hint and hint.state=='Reserved','atomic_qualification_reserved')
 decoded=reserve.decode_reservation(hint.reservation_manifest,hint.reservation_signature,now)
 need(decoded is not None,'atomic_qualification_version')
 r,e=decoded
 need(e is not None and atomic.read_grant_valid(grant,signature,r,e,now),'atomic_qualification_signed_read_grant')
 used=ac.digest(grant);need(not _QUAL_USED and _QUAL_CAP.get() is None,'atomic_qualification_one_host_run')
 _QUAL_USED.add(used)
 lock='vptutq-owner-pilot:'+r['account_key'][:40]
 need(fr.db.sql('SELECT GET_LOCK(%s,0)',(lock,))==((1,),),'atomic_qualification_account_lock')
 token=_QUAL_CAP.set({'grant':grant,'signature':signature,'lock':lock})
 try:
  gate=reserve._gate(fr,r,hint.reservation_signature,'Reserved',now,atomic_envelope=e)
  need(gate is not None,'atomic_qualification_current_owner')
  settings,_,uid=gate;fr.db.rollback()
  auth=ReservationReadAuthority(r['pilot_key'],settings,r['oa_uid_hash'],atomic_grant=grant,atomic_signature=signature)
  try:
   locked=auth._locked(fr,now_datetime());need(locked and locked[0]==r and locked[1]==uid,'atomic_qualification_exact_refs')
  finally:fr.db.rollback()
  floor=min(_utc_ms(max(policy.native_clock(r[tag]['activation']),policy.native_clock(r[tag]['due']))) for tag in ('event','meal'))
  # Bounded safe ledger of actual normalized provider pages. Raw text/UID
  # remains process memory; the independent host attests/persists the ledger.
  ledger=[]
  def fetch(offset,count):
   need(len(ledger)<6 and auth.read_allowed(settings,uid,offset,count),'atomic_qualification_exact_wire_scope')
   page=prod.conversation_page(settings,uid,offset,count,reservation_read=auth)
   need(type(page)is dict,'atomic_qualification_page_shape')
   ledger.append({'ordinal':len(ledger)+1,'offset':offset,'count':count,'page_sha':ac.digest(page)})
   return page
  rows=collect_owner_pages(fetch,settings.oa_id,uid,floor)
  contexts=_select_actual(rows,r,uid,settings.oa_id,now_ms())
  need(2<=len(ledger)<=6 and auth.settings_current(settings),'atomic_qualification_after_read')
  q=atomic.qualified_projection(grant,r,e,contexts,now_datetime(),wire_ledger_sha=ac.digest(ledger),wire_reads=len(ledger))
  # Host signer independently reviews the actual bounded read receipts and
  # signs this exact safe result; no primary authorization in this return.
  return {'status':'ATOMIC_OWNER_BOTH_EXACT_REQUESTS_QUALIFIED_NO_SEND','qualified_projection':q,'qualified_projection_sha':ac.digest(q),'safe_read_ledger':ledger,
          'no_native_write':True,'no_send':True,'no_dispatch_approval':True}
 finally:
  _QUAL_CAP.reset(token)
  fr.db.rollback();fr.db.sql('SELECT RELEASE_LOCK(%s)',(lock,))
