"""Private signed one-owner primary dispatch/receive authority.
Source-only. No provider methods or whitelisted functions. Default signer
absent, and authority never authorizes the ordinary scheduler.
"""
from hashlib import sha256
import json
from . import owner_pilot_native_entry as entry,owner_pilot_reservation as reserve_policy
from . import owner_pilot_reservation_native as reserve_native
from . import owner_pilot_route as route,government_reply_contract as g
DOC='VPTUTQ OA Owner Pilot'
class PilotAuthority:
 def __init__(self,grant,settings,ref):
  self.grant=grant;self.settings=settings;self.ref=ref;self._store=None;self._claim=None;self._context=None
 def _locked(self,fr,now):
  # Current private record and recipient only, no stale caller profile.
  from . import production_oa as prod
  from food_order_app import secure_oa
  from food_order_app.conference import access
  if entry.SIGNER_PUBLIC_KEY_HEX is None or not entry._private(fr) or not isinstance(self.grant,route.PendingRouteGrant) or self.grant.phase not in ('Dispatching','Receiving') or self.settings.transport!=g.MODE or self.settings.government_button_mode!='oa.query.show' or self.settings.max_lateness_seconds!=300 or not secure_oa.matches(fr,self.settings) or prod.account_key(self.settings)!=self.grant.account_key:return None
  # Common owner-first lock order. Atomic V2 uses its separate durable
  # two-signature envelope and current owner proof, never the V1 route grant.
  from . import owner_pilot_atomic_workflow as atomic
  envelope=None
  if atomic.atomic_ready():
   hint=fr.db.get_value(DOC,{'pilot_key':self.grant.pilot_key},('reservation_manifest','reservation_signature'),as_dict=True)
   if not hint:return None
   decoded=reserve_native.decode_reservation(hint.reservation_manifest,hint.reservation_signature,now)
   if not decoded:return None
   r0,envelope=decoded
  if envelope is not None:
   if fr.db.sql('SELECT IS_USED_LOCK(%s)=CONNECTION_ID()',('vptutq-owner-pilot:'+r0['account_key'][:40],))!=((1,),):return None
   current=atomic.gate(fr,r0,envelope,'Prepared',now)
   if current is None:return None
   cfg,profile,recipient=current
   if cfg!=self.settings or profile.name!=self.grant.owner_name or not entry.verify_native_route_grant(fr,self.grant):return None
  else:
   profile=access.profile(self.grant.owner_name,lock=True)
   if not profile:return None
   recipient=route.recipient(fr,self.settings,profile,self.grant,now)
  if not recipient or sha256(recipient.encode()).hexdigest()!=self.grant.oa_uid_hash:return None
  p=fr.db.get_value(DOC,{'pilot_key':self.grant.pilot_key},('state','pilot_key','plan_sha','actor_zalo','claim_hash','primary_manifest','primary_signature','primary_digest','reservation_manifest','reservation_signature','reservation_digest','reservation_verifier_pub','reservation_verifier_digest','reserved_until','valid_until','dispatch_receipt_sha'),as_dict=True,for_update=True)
  if not p or p.state!=self.grant.phase or p.claim_hash!=self.grant.claim_hash:return None
  try:
   if envelope is not None:
    decoded=reserve_native.decode_reservation(p.reservation_manifest,p.reservation_signature,now)
    if not decoded or decoded[1]!=envelope or decoded[0]!=r0 or not atomic.record_matches(p,r0,envelope,now):return None
    r=r0
   else:
    r=json.loads(p.reservation_manifest)
    if p.reservation_digest!=reserve_policy.dig(r) or not reserve_policy.verify_signature(r,p.reservation_signature,reserve_policy.SIGNER_PUBLIC_KEY_HEX,now):return None
   primary=json.loads(p.primary_manifest)
   if self.settings.government_cutover!=reserve_policy.clock(r['reserved_at']) or p.reserved_until!=reserve_policy.clock(r['valid_until']):return None
   if p.primary_digest!=entry.dig(primary) or not entry.verify_signature(primary,p.primary_signature,entry.SIGNER_PUBLIC_KEY_HEX,now) or any(primary[k]!=r[k] for k in reserve_policy.OWNER) or entry._time(primary['valid_until'])!=p.valid_until or not now<p.valid_until<=p.reserved_until:return None
   for tag in ('event','meal'):
    if any(primary[tag][k]!=r[tag][k] for k in reserve_policy.SHARED):return None
   if self.grant.phase=='Dispatching' and not reserve_native._dispatch_claim_valid(p,r,now):return None
   if self.grant.phase=='Receiving':
    # EVERY scoped GET/token gate invokes _locked. Revalidate the separate
    # current signed receive grant, shorter expiry, exact five native rows
    # and claim under lock, not only the earlier primary or dispatch receipt.
    if not p.dispatch_receipt_sha or entry.verify_receive_binding_roster(fr,self.grant) is None:return None
   chosen=[tag for tag in ('event','meal') if tuple(primary[tag]['notice_ref'])==self.ref]
   if self.grant.phase=='Dispatching' and len(chosen)!=1:return None
   if self.grant.phase=='Receiving' and self.ref is not None:return None
   return primary,r,profile,recipient,chosen[0] if chosen else None
  except (ValueError,TypeError,KeyError,AttributeError):return None
 def resolve_native_recipient(self,profile):
  # Called only under real native notice/profile transaction. No rollback.
  import frappe as fr
  from frappe.utils import now_datetime
  row=self._locked(fr,now_datetime())
  return row[3] if row and profile and profile.name==row[2].name and profile.zalo_id==row[2].zalo_id else None
 def owns_dispatch_ref(self,ref,now):
  import frappe as fr
  return self.grant.phase=='Dispatching' and ref==self.ref and self._locked(fr,now) is not None
 def settings_current(self,settings):
  # Provider pre-read boundary: release all native row locks before wire I/O.
  import frappe as fr
  from frappe.utils import now_datetime
  if settings!=self.settings:return False
  try:return self._locked(fr,now_datetime()) is not None
  finally:fr.db.rollback()
 def read_allowed(self,settings,recipient,offset,count):
  if settings!=self.settings or type(offset)is not int or offset not in ((0,5,10,15,20) if self.grant.phase=='Receiving' else (0,10,20)) or type(count)is not int or count!=10 or not isinstance(recipient,str) or sha256(recipient.encode()).hexdigest()!=self.grant.oa_uid_hash:return False
  return self.settings_current(settings)
 def linked_meal_caption(self,ref,now):
  # Presentation only, no send grant. Require the exact other selected
  # native linked child under the existing signed reservation/primary and
  # owner scope. Preflight locks owner/objects/notices before pilot row.
  # A missing/expired/unselected meal never produces a combined assertion.
  import frappe as fr
  if self.grant.phase!='Dispatching' or ref!=self.ref or type(ref)is not tuple or len(ref)!=2 or ref[0]!='VPTUTQ Event Notice':return False
  hint=fr.db.get_value(DOC,{'pilot_key':self.grant.pilot_key},('primary_manifest','claim_hash','state'),as_dict=True)
  if not hint or hint.state!='Dispatching' or hint.claim_hash!=self.grant.claim_hash:return False
  try:
   primary=json.loads(hint.primary_manifest)
   if tuple(primary['event']['notice_ref'])!=ref:return False
   meal_ref=tuple(primary['meal']['notice_ref'])
   if len(meal_ref)!=2 or meal_ref[0]!='VPTUTQ Meal Notice':return False
   refs=reserve_native.active_reserved_refs(fr,now,only_ref=meal_ref)
   if meal_ref not in refs:return False
   row=self._locked(fr,now)
   return bool(row and row[4]=='event' and row[0]==primary and tuple(row[1]['meal']['notice_ref'])==meal_ref)
  except (TypeError,ValueError,KeyError,AttributeError):return False
 def verify_desc(self,ref,desc,native_row,now):
  import frappe as fr
  if self.grant.phase!='Dispatching' or ref!=self.ref or type(desc)is not dict:return False
  row=self._locked(fr,now)
  if not row:return False
  primary,r,profile,recipient,tag=row;c=primary[tag];s=desc.get('scope') or {}
  try:
   actual={'notice_key':s['notice_key'],'object_id':s['event'] if tag=='event' else s['conference'],'invitation_id':s['event_invitation'] if tag=='event' else s['conference_invitation'],'response_epoch':s['response_epoch'],'purpose_key':self._purpose(s,desc['purpose']),'child_id':s['conference_meal'],'cutoff':s['cutoff'].isoformat(timespec='seconds')}
   if any(actual[k]!=c[k] for k in actual) or s['actor_zalo']!=profile.name or s['account_key']!=self.grant.account_key or s['recipient_hash']!=self.grant.oa_uid_hash or desc['recipient']!=recipient or native_row.name!=ref[1] or native_row.recipient_zalo!=profile.name or native_row.notice_key!=c['notice_key'] or desc['before']!=s['cutoff'] or not now<desc['before']:return False
   if desc['activation'].isoformat(timespec='microseconds')!=r[tag]['activation'] or native_row.due_on.isoformat(timespec='microseconds')!=r[tag]['due'] or sha256(g.request_texts(desc['title'],meal=tag=='meal')[0].encode()).hexdigest()!=r[tag]['request_text_sha']:return False
   if tag=='event':
    f=desc['file'];return bool(f and g.valid_file(*f) and sha256(f[1]).hexdigest()==primary['file_sha'])
   return desc['file'] is None
  except (KeyError,TypeError,AttributeError,ValueError,g.Hold):return False
 @staticmethod
 def _purpose(scope,purpose):
  from . import government_bindings as b
  return b.purpose_key(scope,purpose)
 def verify_context(self,ctx,now_ms):
  import frappe as fr
  from frappe.utils import now_datetime
  row=self._locked(fr,now_datetime())
  if not row or not isinstance(ctx,g.ReplyContext):return False
  primary,r,_,recipient,tag=row
  if tag is None or ctx.account!=self.grant.account_key or ctx.oa!=self.settings.oa_id or ctx.recipient!=recipient or ctx.purpose_key!=primary[tag]['purpose_key'] or ctx.incoming_hash!=primary[tag]['incoming_hash'] or not ctx.valid(now_ms):return False
  from .notice_audit import site_time
  occurred=site_time(ctx.occurred_ms);observed=site_time(ctx.observed_ms)
  return bool(occurred and observed and max(reserve_policy.native_clock(r[tag]['activation']),reserve_policy.native_clock(r[tag]['due']))<=occurred<=observed<reserve_policy.clock(r[tag]['cutoff']))
 def bind_claim(self,store,claim,ctx):
  # Exact real GovStore owned by this authority; no arbitrary callback or
  # caller Boolean. Claim is committed by native store before any reply.
  from .government_worker import GovStore,now_ms
  from .notice_engine import Claim
  import frappe as fr
  if type(store)is not GovStore or getattr(store,'pilot',None)is not self or type(claim)is not Claim or claim.ref!=self.ref or self._claim is not None:return False
  try:
   if not self.verify_context(ctx,now_ms()) or claim.attempt!=1:return False
   self._store=store;self._claim=claim;self._context=ctx;return True
  finally:fr.db.rollback()
 def wire_allowed(self,settings,context,*,account_only=False):
  # No reply until exact durable active step. One GET account check may occur
  # after begin claim but before first step; native current-begin check is
  # supplied by the exact scoped GovStore, not a public boolean.
  if self.grant.phase!='Dispatching' or settings!=self.settings or self._store is None or self._claim is None or context!=self._context:return False
  if account_only:return self._store.current_begin(self._claim)
  return self._store.current(self._claim)
 def receive_binding_roster(self):
  # Real native locked five-row roster; caller must verify complete owner
  # conversation page and record exact native receipt+response transaction.
  import frappe as fr
  from frappe.utils import now_datetime
  if self.grant.phase!='Receiving' or not self._locked(fr,now_datetime()):return None
  return entry.verify_receive_binding_roster(fr,self.grant)

 def receive_action(self,data,parsed):
  # Exact native roster/callback, no receipt mutation or provider access.
  import frappe as fr
  from frappe.utils import now_datetime
  from . import government_bindings as b
  if self.grant.phase!='Receiving' or type(data)is not dict or type(parsed)is not dict:return None
  row=self._locked(fr,now_datetime())
  if not row:return None
  _,_,profile,recipient,_=row
  if data.get('account_key')!=self.grant.account_key or data.get('oa_id')!=self.settings.oa_id or data.get('expected_actor')!=profile.name or data.get('expected_uid')!=recipient or type(data.get('src'))is not int or data['src']!=1 or data.get('from_id')!=recipient or data.get('to_id')!=self.settings.oa_id or data.get('type')!='text':return None
  roster=entry.verify_receive_binding_roster(fr,self.grant)
  if roster is None:return None
  binding=b.lookup_action(parsed)
  if not binding:return None
  exact=[x for x in roster if x['token_hash']==binding.token_hash]
  if len(exact)!=1 or any((binding.get(k) or None)!=(v or None) for k,v in exact[0].items()):return None
  # Native callback later records exact held timing if after/ambiguous;
  # this boundary only accepts the signed exact five binding identities.
  return profile,binding
 def receive_recipient(self):
  import frappe as fr
  from frappe.utils import now_datetime
  try:
   row=self._locked(fr,now_datetime())
   return row[3] if row and self.grant.phase=='Receiving' else None
  finally:fr.db.rollback()
