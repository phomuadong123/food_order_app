"""Private native pre-dispatch reservation source ONLY, no provider access.
Not deployed. Signed owner-projection, exact row locks and scope read only.
Creation/CAS/scheduler hooks remain held pending separate native acceptance.
"""
from datetime import datetime
from contextvars import ContextVar
from hashlib import sha256
import json
from . import owner_pilot_reservation as policy
from . import owner_pilot_scheduler_public_permit as permit
DOC='VPTUTQ OA Owner Pilot'
_NEW_CAP=ContextVar('vptutq_owner_pilot_private_reservation_insert',default=None)
_SCHEDULER_CAP=ContextVar('vptutq_owner_pilot_read_only_scheduler_permit',default=None)
class Hold(RuntimeError):pass
def need(v,k):
 if not v:raise Hold(k)
def private(fr):
 return getattr(fr.local,'request',None) is None and getattr(fr.session,'user',None)=='Administrator' and not getattr(fr.flags,'in_test',False) and fr.conf.get('vptutq_event_notice_provider_approved')is False and fr.conf.get('vptutq_event_notice_transport')=='disabled' and fr.conf.get('vptutq_conference_notification_transport')=='disabled' and fr.conf.get('vptutq_payment_notification_transport')=='disabled'
def verify_private_reservation_grant(fr,grant,reservation,now):
 if policy.SIGNER_PUBLIC_KEY_HEX is None or not private(fr) or type(reservation)is not tuple or len(reservation)!=2:return False
 r,sig=reservation
 if not policy.verify_signature(r,sig,policy.SIGNER_PUBLIC_KEY_HEX,now):return False
 try:
  from .owner_pilot_native_entry import grant_projection
  expected={k:r[k] for k in ('pilot_key','owner_name','app_uid_hash','oa_uid_hash','account_scope','account_key','oa_account_hash','membership_provenance_sha','legacy_follower_flag','observation','proof_key','proof_digest','valid_until')}
  return grant.phase in ('Reserved','Prepared') and grant.claim_hash is None and grant.plan_sha==r['plan_sha'] and grant_projection(grant)==expected
 except (TypeError,KeyError,AttributeError,ValueError):return False
def verify_scheduler_reservation_grant(fr,grant,reservation,now):
 from . import owner_pilot_native_entry as entry
 cap=_SCHEDULER_CAP.get()
 if cap is None or not private(fr) or policy.SIGNER_PUBLIC_KEY_HEX is not None or entry.SIGNER_PUBLIC_KEY_HEX is not None or cap['now']!=now or type(reservation)is not tuple or len(reservation)!=2:return False
 r,sig=reservation
 if r!=cap['candidate']['manifest'] or sig!=cap['candidate']['reservation_signature']:return False
 try:
  expected={k:r[k] for k in ('pilot_key','owner_name','app_uid_hash','oa_uid_hash','account_scope','account_key','oa_account_hash','membership_provenance_sha','legacy_follower_flag','observation','proof_key','proof_digest','valid_until')}
  return grant.phase in ('Reserved','Prepared') and grant.claim_hash is None and grant.plan_sha==r['plan_sha'] and entry.grant_projection(grant)==expected
 except (TypeError,KeyError,AttributeError,ValueError):return False

def decode_reservation(value,signature,now):
 # V1 is unchanged: its native gate still verifies the original signature.
 # V2 can never be stripped to V1; return actual signed envelope separately.
 try:
  raw=json.loads(value)
  if type(raw)is not dict:return None
  from . import owner_pilot_atomic_contract as a
  if raw.get('schema')==a.ENVELOPE_SCHEMA:
   from . import owner_pilot_atomic_workflow as w
   return w.decode(value,signature,now)
  return raw,None
 except (TypeError,ValueError,AttributeError):return None

def reservation_digest(r,atomic_envelope=None):
 if atomic_envelope is None:return policy.dig(r)
 from . import owner_pilot_atomic_contract as a
 return a.digest(atomic_envelope)

def reservation_verifier_fields(r,signature,now,atomic_envelope=None):
 if atomic_envelope is None:return permit.reservation_fields_from_verified_signer(r,signature,now,policy)
 from . import owner_pilot_atomic_workflow as w
 return w.verifier_fields(atomic_envelope,r)

def _gate(fr,r,sig,phase,now,*,atomic_envelope=None):
 if atomic_envelope is not None:
  from . import owner_pilot_atomic_workflow as w
  if sig!=atomic_envelope.get('post_signature'):return None
  return w.gate(fr,r,atomic_envelope,phase,now)
 cap=_SCHEDULER_CAP.get()
 if not private(fr) or phase not in ('Reserved','Prepared'):return None
 if cap is None:
  if policy.SIGNER_PUBLIC_KEY_HEX is None or not policy.verify_signature(r,sig,policy.SIGNER_PUBLIC_KEY_HEX,now):return None
 elif cap['now']!=now or r!=cap['candidate']['manifest'] or sig!=cap['candidate']['reservation_signature']:return None
 from . import owner_pilot_route as route,follower_provider as rem,production_oa as prod,government_reply_contract as g
 from food_order_app import secure_oa
 settings=rem.approved_settings()
 if not settings or settings.transport!=rem.GOV_TRANSPORT or settings.scope!=r['account_scope'] or not secure_oa.matches(fr,settings):return None
 cfg=prod.Settings(settings.site,settings.origin,settings.config,settings.app_id,300,settings.oa_id,g.MODE,'oa.query.show',policy.clock(r['reserved_at']))
 if prod.account_key(cfg)!=r['account_key'] or sha256(settings.oa_id.encode()).hexdigest()!=r['oa_account_hash']:return None
 grant=route.PendingRouteGrant(r['pilot_key'],r['owner_name'],r['app_uid_hash'],r['oa_uid_hash'],r['account_scope'],r['observation'],r['proof_key'],r['proof_digest'],policy.clock(r['valid_until']),r['plan_sha'],None,phase,r['account_key'],r['oa_account_hash'],r['membership_provenance_sha'],r['legacy_follower_flag'])
 # Lock exact owner map first; actual pending route rechecks current Admin/1/0,
 # latest native proof, targeted attestation, current account and collisions.
 from food_order_app.conference import access
 profile=access.profile(r['owner_name'],lock=True)
 if not profile:return None
 recipient=(route.reservation_address(fr,cfg,profile,grant,(r,sig),now) if cap is None else route.scheduler_reservation_address(fr,cfg,profile,grant,(r,sig),now))
 if not recipient or sha256(recipient.encode()).hexdigest()!=r['oa_uid_hash']:return None
 return cfg,profile,recipient
def preflight_locked(fr,r,sig,phase,now,*,dispatch_record=None,atomic_envelope=None):
 """No commit or rollback; caller controls one exact native transaction.
 All two child refs current/zero-attempt, no provider, no grant to send.
 """
 if atomic_envelope is not None:
  from . import owner_pilot_atomic_workflow as w
  if sig!=atomic_envelope.get('post_signature'):return ()
  return w.preflight(fr,r,atomic_envelope,phase,now,dispatch_record=dispatch_record)
 if phase=='Dispatching':
  cap=_SCHEDULER_CAP.get()
  if dispatch_record is None:return None
  if cap is None and not _dispatch_claim_valid(dispatch_record,r,now):return None
  if cap is not None and (cap['candidate']['state']!='Dispatching' or cap['row']!=dict(dispatch_record)):return None
 gate=_gate(fr,r,sig,'Prepared' if phase=='Dispatching' else phase,now)
 if gate is None:return None
 cfg,profile,recipient=gate
 from frappe.utils import get_datetime
 from . import api as a,event_service as events,event_notifications as n,government_worker as worker,government_bindings as b,government_reply_contract as g,domain as domain
 from food_order_app.conference import api as native
 try:
  evr,mr=r['event'],r['meal'];ev=events._event(evr['object_id'],lock=True)
  if not ev or ev.name!=evr['object_id'] or not domain.can_respond(events._deadline(ev),get_datetime(ev.ends_on),now):return None
  # Read native event notice routing id, then lock exact linked parent/conf;
  # no broad list or arbitrary notice scan. Owner lock already held.
  meal_hint=fr.db.get_value(n.MEAL_NOTICE,mr['notice_ref'][1],('event_meal','recipient_zalo'),as_dict=True)
  if not meal_hint or meal_hint.recipient_zalo!=profile.name:return None
  link=fr.get_doc(a.EVENT_MEAL,meal_hint.event_meal,for_update=True);conf=native._conference(link.conference,True)
  if link.event!=ev.name or conf.name!=mr['object_id'] or link.ended_on or not now<get_datetime(link.meal_ends_on) or get_datetime(conf.deadline)>get_datetime(link.meal_ends_on) or native._state(conf,now) not in (native.OPEN,native.SCHEDULED):return None
  en=fr.get_doc(a.NOTICE,evr['notice_ref'][1],for_update=True);mn=fr.get_doc(n.MEAL_NOTICE,mr['notice_ref'][1],for_update=True)
  if en.event!=ev.name or en.recipient_zalo!=profile.name or en.kind!='Guest' or en.purpose!='Invitation' or en.milestone!='creation' or mn.event_meal!=link.name or mn.recipient_zalo!=profile.name:return None
  if any(not x.creation or get_datetime(x.creation)<policy.clock(r['reserved_at']) for x in (en,mn)):return None
  def zero(x):
   return worker._zero_attempt(x) and not x.evaluated_on and not x.completed_on and json.loads(x.delivery_progress or '{}')=={} and x.state=='Planned' and type(x.attempt_count)is int and x.attempt_count==0
  def consumed(x):
   # Only while a separately verified signed Dispatching claim is current.
   # This immutable child is not selected again, and cannot authorize send.
   progress=json.loads(x.delivery_progress or '{}')
   return phase=='Dispatching' and x.state in ('Sending','Sent','Needs review','Failed') and type(x.attempt_count)is int and x.attempt_count==1 and not x.retry_requested_on and type(progress)is dict and progress.get('account_key')==r['account_key'] and policy.hx(progress.get('fingerprint'))
  if any(not (zero(x) or consumed(x)) for x in (en,mn)):return None
  ei=worker._event_invite(en,ev,profile);mi,meal=worker._meal_invite(mn,conf,profile)
  es,ea=b.event_scope(account=r['account_key'],recipient=recipient,profile=profile,notice_key=en.notice_key,event=ev,invite=ei)
  ms,ma=b.meal_scope(account=r['account_key'],recipient=recipient,profile=profile,notice_key=mn.notice_key,conf=conf,invite=mi,meal=meal,event=ev.name)
  b.unique_event_request(profile,ev,now);b.unique_meal_request(profile,conf,meal,conf.conference_name,now)
  file=n._file(ev)
  if not g.valid_file(*file) or sha256(file[1]).hexdigest()!=r['file_sha']:return None
  out=[]
  for tag,doc,scope,activation,purpose,obj,invite,child,title in (('event',en,es,ea,en.purpose,ev.name,ei.name,None,ev.title),('meal',mn,ms,ma,'Meal reminder',conf.name,mi.name,meal.name,conf.conference_name)):
   c=r[tag];texts=g.request_texts(title,meal=tag=='meal')
   if len(texts)!=1 or sha256(texts[0].encode()).hexdigest()!=c['request_text_sha'] or activation.isoformat(timespec='microseconds')!=c['activation'] or get_datetime(doc.due_on).isoformat(timespec='microseconds')!=c['due'] or get_datetime(scope['cutoff']).isoformat(timespec='seconds')!=c['cutoff'] or get_datetime(scope['cutoff']).microsecond!=0:return None
   current={'notice_key':scope['notice_key'],'object_id':obj,'invitation_id':invite,'response_epoch':scope['response_epoch'],'purpose_key':b.purpose_key(scope,purpose),'child_id':child,'recipient_hash':scope['recipient_hash'],'owner_name':profile.name,'account_key':scope['account_key'],'state':doc.state,'attempt_count':doc.attempt_count,'attempted_on':doc.attempted_on,'accepted_on':doc.accepted_on,'verified_on':doc.verified_on,'retry_requested_on':doc.retry_requested_on,'delivery_progress_empty':True}
   ref=tuple(c['notice_ref'])
   immutable=('notice_key','object_id','invitation_id','response_epoch','purpose_key','child_id')
   if any(current[k]!=c[k] for k in immutable) or current['recipient_hash']!=r['oa_uid_hash'] or current['owner_name']!=r['owner_name'] or current['account_key']!=r['account_key']:return None
   if zero(doc):
    if not policy.reserved_ref(r,ref,current,now):return None
    out.append(ref)
   elif not consumed(doc):return None
  return tuple(out)
 except (ValueError,TypeError,KeyError,AttributeError,g.Hold,n.Hold):return None
def _dispatch_claim_valid(p,r,now):
 # Only exact durable primary dispatch signature can retain the untouched
 # other child during Dispatching. Reservation signature alone is insufficient.
 from . import owner_pilot_native_entry as entry
 if p.state!='Dispatching' or entry.SIGNER_PUBLIC_KEY_HEX is None or not policy.hx(p.claim_hash) or p.dispatch_receipt_sha:return False
 try:
  primary=json.loads(p.primary_manifest)
  if p.primary_digest!=entry.dig(primary) or not entry.verify_signature(primary,p.primary_signature,entry.SIGNER_PUBLIC_KEY_HEX,now) or entry._time(primary['valid_until'])!=p.valid_until or not now<p.valid_until<=policy.clock(r['valid_until']):return False
  if any(primary[k]!=r[k] or type(primary[k])is not type(r[k]) for k in policy.OWNER):return False
  for tag in ('event','meal'):
   if any(primary[tag][k]!=r[tag][k] for k in policy.SHARED):return False
  return primary['event']['incoming_hash']!=primary['meal']['incoming_hash']
 except (TypeError,ValueError,KeyError,AttributeError):return False
def active_reserved_refs(fr,now,*,only_ref=None):
 """Read-only scheduler boundary; returns only exact refs, no raw recipient.
 No lock survives caller's rollback. Dispatching requires separately signed
 primary claim; only the untouched exact child remains reserved.
 """
 if not private(fr):return ()
 # Atomic V2 is a separate native scheduler capability; no effect on V1
 # when its independent source host binding has not been provisioned.
 from . import owner_pilot_atomic_contract as atomic_contract
 if atomic_contract.HOST_CONTRACT_SHA is not None:
  from . import owner_pilot_atomic_native as atomic
  atomic_refs=atomic.active_reserved_refs(fr,now,only_ref=only_ref)
  if atomic_refs is not None:return atomic_refs
 if policy.SIGNER_PUBLIC_KEY_HEX is None:return _scheduler_durable_refs(fr,now,only_ref=only_ref)
 rows=fr.db.sql("SELECT name,state,reservation_manifest,reservation_signature,reservation_digest,reserved_until,pilot_key,plan_sha,actor_zalo,primary_manifest,primary_signature,primary_digest,claim_hash,valid_until,dispatch_receipt_sha FROM `tabVPTUTQ OA Owner Pilot` WHERE state IN ('Reserved','Prepared','Dispatching') AND reserved_until>%s ORDER BY name LIMIT 2",(now,),as_dict=True)
 if len(rows)!=1:return ()
 p=rows[0]
 try:r=json.loads(p.reservation_manifest)
 except (TypeError,ValueError):return ()
 try:
  if type(r)is not dict or p.reservation_digest!=policy.dig(r) or p.pilot_key!=r.get('pilot_key') or p.plan_sha!=r.get('plan_sha') or p.actor_zalo!=r.get('owner_name') or p.reserved_until!=policy.clock(r.get('valid_until')):return ()
 except (TypeError,ValueError,KeyError,AttributeError):return ()
 # An unrelated normally locked owner/notice must never acquire pilot
 # owner/object locks. Filter exact reference before native preflight.
 if only_ref is not None:
  try:
   if type(only_ref)is not tuple or only_ref not in tuple(tuple(r[x]['notice_ref']) for x in ('event','meal')):return ()
  except (TypeError,KeyError,AttributeError):return ()
 if p.state=='Dispatching' and not _dispatch_claim_valid(p,r,now):return ()
 refs=preflight_locked(fr,r,p.reservation_signature,p.state,now,dispatch_record=p if p.state=='Dispatching' else None)
 if not refs:return ()
 # Same owner/object/notice first, then exact pilot row lock and immutable
 # reservation readback to avoid lock inversion with native private worker.
 current=fr.db.get_value(DOC,p.name,('name','state','reservation_manifest','reservation_signature','reservation_digest','reserved_until','pilot_key','plan_sha','actor_zalo','primary_manifest','primary_signature','primary_digest','claim_hash','valid_until','dispatch_receipt_sha'),as_dict=True,for_update=True)
 return refs if current and dict(current)==dict(p) else ()

def _scheduler_durable_refs(fr,now,*,only_ref=None):
 # No public function, no sender or grant. The only output is exact untouched
 # refs from a durable native-inserted reservation; do not change normal jobs.
 from . import owner_pilot_native_entry as entry
 if not private(fr) or entry.SIGNER_PUBLIC_KEY_HEX is not None or policy.SIGNER_PUBLIC_KEY_HEX is not None or _SCHEDULER_CAP.get() is not None:return ()
 fields=tuple(sorted(permit.ROW_FIELDS))
 rows=fr.db.sql("SELECT "+','.join('`'+k+'`' for k in fields)+" FROM `tabVPTUTQ OA Owner Pilot` WHERE state IN ('Reserved','Prepared','Dispatching') AND reserved_until>%s ORDER BY name LIMIT 2",(now,),as_dict=True)
 if len(rows)!=1:return ()
 row=dict(rows[0]);candidate=permit.read_candidate(row,now,policy,entry)
 if candidate is None or (only_ref is not None and (type(only_ref)is not tuple or only_ref not in candidate['refs'])):return ()
 token=_SCHEDULER_CAP.set({'candidate':candidate,'row':row,'now':now})
 try:
  refs=preflight_locked(fr,candidate['manifest'],candidate['reservation_signature'],candidate['state'],now,dispatch_record=rows[0] if candidate['state']=='Dispatching' else None)
  if not refs or not all(x in candidate['refs'] for x in refs):return ()
  current=fr.db.get_value(DOC,row['name'],fields,as_dict=True,for_update=True)
  if not current or dict(current)!=row:return ()
  # Scheduler may take time acquiring locks; check signed expiry again against
  # current server clock before permitting a skip, not an earlier time snapshot.
  from frappe.utils import now_datetime
  if permit.read_candidate(dict(current),now_datetime(),policy,entry) is None:return ()
  return refs
 finally:_SCHEDULER_CAP.reset(token)

def consume_new_reservation(fr,doc,now):
 cap=_NEW_CAP.get()
 if policy.SIGNER_PUBLIC_KEY_HEX is None or not private(fr) or cap is None or cap['used'] is True:return False
 r,sig=cap['manifest'],cap['signature']
 if not policy.verify_signature(r,sig,policy.SIGNER_PUBLIC_KEY_HEX,now):return False
 from frappe.utils import get_datetime
 actual={k:doc.get(k) for k in cap['values']}
 for k in ('valid_until','reserved_at','reserved_until'):
  actual[k]=get_datetime(actual[k]) if actual[k] else None
 if actual!=cap['values'] or any(doc.get(k) for k in ('primary_manifest','primary_signature','primary_digest','primary_verifier_pub','primary_verifier_digest','claim_hash','claimed_on','dispatch_receipt_sha','receive_manifest','receive_signature','receive_digest','receive_until','receive_receipt_sha')):return False
 _NEW_CAP.set({**cap,'used':True});return True
def create_private(manifest,signature):
 # Distinct separately signed exact reserve; no whitelisted function, no
 # provider/decryption, no ordinary queue/scheduler change in this function.
 need(policy.SIGNER_PUBLIC_KEY_HEX is not None,'SOURCE_ONLY_HARD_HOLD')
 import frappe as fr
 from frappe.utils import now_datetime
 now=now_datetime()
 need(private(fr) and policy.verify_signature(manifest,signature,policy.SIGNER_PUBLIC_KEY_HEX,now),'exact_private_reservation_signature')
 lock='vptutq-owner-pilot:'+manifest['account_key'][:40]
 need(fr.db.sql('SELECT GET_LOCK(%s,0)',(lock,))==((1,),),'exact_private_pilot_advisory_lock')
 committed=False;token=None
 try:
  refs=preflight_locked(fr,manifest,signature,'Reserved',now)
  need(refs==tuple(tuple(manifest[x]['notice_ref']) for x in ('event','meal')),'exact_native_two_notice_preflight')
  # Owner and objects already locked. Only one current private pilot;
  # uncertain active phases block future reservation rather than replay.
  rows=fr.db.sql("SELECT name FROM `tabVPTUTQ OA Owner Pilot` WHERE state IN ('Dispatching','Receiving') OR (state IN ('Reserved','Prepared','Awaiting response') AND reserved_until>%s) LIMIT 2 FOR UPDATE",(now,))
  need(not rows and not fr.db.exists(DOC,{'pilot_key':manifest['pilot_key']}) and not fr.db.exists(DOC,{'plan_sha':manifest['plan_sha']}) and not fr.db.exists(DOC,{'reservation_digest':policy.dig(manifest)}),'one_exact_pilot_no_replay')
  values={**permit.reservation_fields_from_verified_signer(manifest,signature,now,policy),'pilot_key':manifest['pilot_key'],'plan_sha':manifest['plan_sha'],'actor_zalo':manifest['owner_name'],'state':'Reserved','reservation_manifest':policy.can(manifest).decode('utf8'),'reservation_signature':signature,'reservation_digest':policy.dig(manifest),'reserved_at':policy.clock(manifest['reserved_at']),'reserved_until':policy.clock(manifest['valid_until']),'valid_until':policy.clock(manifest['valid_until'])}
  need(_NEW_CAP.get() is None,'no_nested_reservation_capability')
  token=_NEW_CAP.set({'manifest':manifest,'signature':signature,'values':values,'used':False})
  doc=fr.get_doc({'doctype':DOC,**values}).insert(ignore_permissions=True)
  need(_NEW_CAP.get()['used'] is True and fr.db.sql('SELECT IS_USED_LOCK(%s)=CONNECTION_ID()',(lock,))==((1,),) and policy.verify_signature(manifest,signature,policy.SIGNER_PUBLIC_KEY_HEX,now_datetime()),'exact_reservation_capability_consumed_and_fresh')
  fr.db.commit();committed=True
  row=fr.db.get_value(DOC,doc.name,('state','reservation_digest','reservation_verifier_pub','reservation_verifier_digest'),as_dict=True)
  need(row and row.state=='Reserved' and row.reservation_digest==values['reservation_digest'] and all(row[k]==values[k] for k in ('reservation_verifier_pub','reservation_verifier_digest')),'durable_reserved_readback')
  return {'status':'OWNER_PILOT_RESERVED_NO_SEND_APPROVAL','pilot_key':manifest['pilot_key'],'reservation_digest':values['reservation_digest'],'reserved_until':manifest['valid_until'],'no_provider':True,'no_send':True}
 except BaseException:
  if not committed:fr.db.rollback()
  raise
 finally:
  if token is not None:_NEW_CAP.reset(token)
  fr.db.sql('SELECT RELEASE_LOCK(%s)',(lock,))
