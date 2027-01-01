"""Private exact owner pilot dispatch source only. Signer absent by default.
Never calls broad scheduler/reconcile or another recipient. No public API.
Native synthetic acceptance and separate deployment/approval required.
"""
import hashlib,json,secrets
from . import owner_pilot_native_entry as entry,owner_pilot_reservation as policy,owner_pilot_reservation_native as reserve
from . import owner_pilot_route as route,owner_pilot_authority as authority
from . import owner_pilot_scheduler_public_permit as permit
from . import government_worker as worker,government_reply_contract as g,production_oa as prod,event_notifications as n
DOC='VPTUTQ OA Owner Pilot'
class Hold(RuntimeError):pass
def need(ok,k):
 if not ok:raise Hold(k)
def _pin(fr,key):
 return fr.db.get_value(DOC,{'pilot_key':key},('name','state','pilot_key','plan_sha','actor_zalo','reservation_manifest','reservation_signature','reservation_digest','reserved_until','valid_until','primary_manifest','primary_signature','primary_digest','claim_hash','dispatch_receipt_sha','reservation_verifier_pub','reservation_verifier_digest','primary_verifier_pub','primary_verifier_digest'),as_dict=True,for_update=True)
def _primary_matches(r,m,signature,now,*,atomic_envelope=None):
 if atomic_envelope is None:valid=policy.valid_reservation(r,now)
 else:
  from . import owner_pilot_atomic_workflow as atomic
  valid=atomic.projection_valid(r,now)
 if not valid or not entry.verify_signature(m,signature,entry.SIGNER_PUBLIC_KEY_HEX,now):return False
 try:
  return (all(m[k]==r[k] and type(m[k])is type(r[k]) for k in policy.OWNER) and now<entry._time(m['valid_until'])<=policy.clock(r['valid_until'])
          and all(m[tag][k]==r[tag][k] for tag in ('event','meal') for k in policy.SHARED) and m['event']['incoming_hash']!=m['meal']['incoming_hash'])
 except (ValueError,TypeError,KeyError,AttributeError):return False
def _claim_dispatch(fr,m,signature,now,*,atomic_qualification=None,atomic_qualification_signature=None):
 # Unlocked hint only. Lock owner+two exact objects/notices before the durable
 # pilot record, like reservation and native response. No provider at this stage.
 hint=fr.db.get_value(DOC,{'pilot_key':m.get('pilot_key')},('name','state','reservation_manifest','reservation_signature'),as_dict=True)
 need(hint and hint.state=='Reserved','exact_unconsumed_reservation')
 decoded=reserve.decode_reservation(hint.reservation_manifest,hint.reservation_signature,now)
 need(decoded is not None,'exact_versioned_reservation')
 r,e=decoded
 need(_primary_matches(r,m,signature,now,atomic_envelope=e),'exact_signed_primary_reservation')
 if e is not None:
  from . import owner_pilot_atomic_workflow as atomic
  need(fr.db.sql('SELECT IS_USED_LOCK(%s)=CONNECTION_ID()',('vptutq-owner-pilot:'+r['account_key'][:40],))==((1,),),'exact_atomic_dispatch_account_lock')
  need(atomic.qualified_receipt_valid(atomic_qualification,atomic_qualification_signature,r,e,m,now),'exact_atomic_qualified_contexts_signature')
 else:need(atomic_qualification is None and atomic_qualification_signature is None,'v1_no_atomic_qualification')
 refs=reserve.preflight_locked(fr,r,hint.reservation_signature,'Reserved',now,atomic_envelope=e)
 need(refs==tuple(tuple(r[tag]['notice_ref']) for tag in ('event','meal')),'exact_two_native_reserved_notices_current')
 gate=reserve._gate(fr,r,hint.reservation_signature,'Reserved',now,atomic_envelope=e);need(gate is not None,'exact_current_owner_scope')
 settings,_,_=gate;p=_pin(fr,m['pilot_key'])
 need(p and p.name==hint.name and p.state=='Reserved' and p.plan_sha==m['plan_sha'] and p.actor_zalo==m['owner_name'] and p.reservation_manifest==hint.reservation_manifest and p.reservation_signature==hint.reservation_signature and p.reservation_digest==reserve.reservation_digest(r,e) and p.reserved_until==policy.clock(r['valid_until']) and all(p[k]==v for k,v in reserve.reservation_verifier_fields(r,p.reservation_signature,now,e).items()) and not any(p[k] for k in ('primary_manifest','primary_signature','primary_digest','primary_verifier_pub','primary_verifier_digest','claim_hash','dispatch_receipt_sha')),'exact_current_reservation_CAS')
 claim=secrets.token_hex(32)
 verifier=permit.primary_fields_from_verified_signer(m,signature,now,entry)
 fr.db.set_value(DOC,p.name,{**verifier,'state':'Dispatching','primary_manifest':entry.can(m).decode('utf8'),'primary_signature':signature,'primary_digest':entry.dig(m),'valid_until':entry._time(m['valid_until']),'claim_hash':claim,'claimed_on':now},update_modified=True)
 fr.db.commit()
 current=_pin(fr,m['pilot_key']);need(current and current.state=='Dispatching' and current.claim_hash==claim and current.primary_digest==entry.dig(m) and all(current[k]==v for k,v in verifier.items()),'durable_dispatch_claim_readback')
 fr.db.rollback()
 grant=route.PendingRouteGrant(m['pilot_key'],m['owner_name'],m['app_uid_hash'],m['oa_uid_hash'],m['account_scope'],m['observation'],m['proof_key'],m['proof_digest'],entry._time(m['valid_until']),m['plan_sha'],claim,'Dispatching',m['account_key'],m['oa_account_hash'],m['membership_provenance_sha'],m['legacy_follower_flag'])
 return r,settings,grant
def _exact_verify(fr,pilot,ref,now):
 # One exact native verification claim; never call reconcile_pending (scan).
 need(pilot.ref==ref and pilot.owns_dispatch_ref(ref,now),'exact_private_verification_scope')
 store=n.FrappeNoticeStore(account_key=pilot.grant.account_key,pilot=pilot)
 claim=store.claim_verification(ref,now)
 if not claim:return None
 steps=claim['steps'];names=('invitation_file','confirmation') if ref[0]==n.a.NOTICE else ('meal_reminder',)
 if set(steps)!=set(names) or sha256_text(claim['recipient'])!=pilot.grant.oa_uid_hash or any(x.get('account_key')!=pilot.grant.account_key or x.get('recipient')!=claim['recipient'] for x in steps.values()):return None
 proof=prod.verify_messages(pilot.settings,claim['recipient'],steps,pilot=pilot)
 if set(proof)!=set(steps) or any(x.get('verified') is not True for x in proof.values()):
  from frappe.utils import now_datetime
  store.finish_verification(ref,claim,proof,now_datetime());return None
 from frappe.utils import now_datetime
 if not store.finish_verification(ref,claim,proof,now_datetime()):return None
 row=store._get(ref)
 progress=store._progress(row) if row else {}
 receipts=progress.get('receipts',{})
 need(row and row.state=='Sent' and row.verification_state=='Verified success' and set(receipts)==set(names) and all(x.get('verified')is True for x in receipts.values()),'exact_native_verified_sent')
 safe={k:sha256_text(receipts[k]['message_id']) for k in names}
 fr.db.rollback();return safe
def sha256_text(v):return hashlib.sha256(v.encode()).hexdigest()
def _bindings(fr,m,receipt_hashes):
 # Read exact five activated native token hashes, never decrypt/print token.
 keys=(m['event']['notice_key'],m['meal']['notice_key'])
 rows=fr.db.sql("SELECT token_hash,choice,scope_kind,account_key,actor_zalo,recipient_hash,notice_key,event,event_invitation,conference,conference_invitation,conference_meal,response_epoch,cutoff,activated_on,provider_message_hash,secret_retired FROM `tabVPTUTQ OA Action Binding` WHERE BINARY notice_key IN %s FOR UPDATE",(keys,),as_dict=True)
 if len(rows)!=5:return None
 choices={'Event':set(),'Meal':set()};hashes=[]
 for x in rows:
  if x.scope_kind not in choices:return None
  tag=x.scope_kind.lower();c=m[tag]
  expected_obj=x.event if tag=='event' else x.conference;expected_inv=x.event_invitation if tag=='event' else x.conference_invitation
  if x.notice_key!=c['notice_key'] or x.account_key!=m['account_key'] or x.actor_zalo!=m['owner_name'] or x.recipient_hash!=m['oa_uid_hash'] or expected_obj!=c['object_id'] or expected_inv!=c['invitation_id'] or (x.conference_meal or None)!=c['child_id'] or x.response_epoch!=c['response_epoch'] or x.cutoff!=entry._time(c['cutoff']) or not x.activated_on or x.secret_retired or x.provider_message_hash!=receipt_hashes[tag]['confirmation' if tag=='event' else 'meal_reminder'] or not policy.hx(x.token_hash):return None
  choices[x.scope_kind].add(x.choice);hashes.append(x.token_hash)
 if choices!={'Event':set(g.EVENT_CHOICES),'Meal':set(g.MEAL_CHOICES)} or len(set(hashes))!=5:return None
 return sorted(hashes)
def _finish(fr,m,grant,result,success):
 p=_pin(fr,m['pilot_key']);need(p and p.state=='Dispatching' and p.claim_hash==grant.claim_hash and p.primary_digest==entry.dig(m) and not p.dispatch_receipt_sha,'exact_native_dispatch_terminal_CAS')
 digest=policy.dig(result)
 fr.db.set_value(DOC,p.name,{'state':'Awaiting response' if success else 'Dispatch held','dispatch_receipt_sha':digest},update_modified=True);fr.db.commit()
 p=_pin(fr,m['pilot_key']);need(p and p.state==('Awaiting response' if success else 'Dispatch held') and p.dispatch_receipt_sha==digest,'exact_native_dispatch_terminal_readback')
 fr.db.rollback();return {'status':'OWNER_PILOT_DISPATCH_VERIFIED' if success else 'OWNER_PILOT_DISPATCH_HELD_NO_REPLAY','dispatch_receipt_sha':digest,**result}
def dispatch_private(manifest,signature,*,atomic_qualification=None,atomic_qualification_signature=None):
 # Real provider disabled until independent native acceptance and explicit
 # one-owner signer provisioning. No fallback to global approval.
 from . import owner_pilot_atomic_workflow as atomic
 need(entry.SIGNER_PUBLIC_KEY_HEX is not None and (policy.SIGNER_PUBLIC_KEY_HEX is not None or atomic.qualifies_ready()),'SOURCE_ONLY_HARD_HOLD')
 import frappe as fr
 import requests
 from frappe.utils import now_datetime
 now=now_datetime();need(entry._private(fr) and entry.verify_signature(manifest,signature,entry.SIGNER_PUBLIC_KEY_HEX,now),'exact_private_signed_primary')
 lock='vptutq-owner-pilot:'+manifest['account_key'][:40];need(fr.db.sql('SELECT GET_LOCK(%s,0)',(lock,))==((1,),),'exact_private_pilot_advisory_lock')
 grant=None;receipts={};stage='claim'
 try:
  _,settings,grant=_claim_dispatch(fr,manifest,signature,now,atomic_qualification=atomic_qualification,atomic_qualification_signature=atomic_qualification_signature)
  for tag in ('event','meal'):
   stage=tag;ref=tuple(manifest[tag]['notice_ref']);pilot=authority.PilotAuthority(grant,settings,ref)
   token=prod._token(settings,pilot=pilot);need(token is not None,'exact_scoped_credential')
   with requests.Session() as session:
    result=worker._run_one(settings,session,token,ref,pilot=pilot)
   del token
   if result!='pending_verification':return _finish(fr,manifest,grant,{'safe_reason':'native_step_not_complete','completed':sorted(receipts)},False)
   proof=_exact_verify(fr,pilot,ref,now_datetime())
   if not proof:return _finish(fr,manifest,grant,{'safe_reason':'native_verification_unknown','completed':sorted(receipts)},False)
   receipts[tag]=proof
   # Native actual file and confirmation must be verified before meal starts.
   need(fr.db.sql('SELECT IS_USED_LOCK(%s)=CONNECTION_ID()',(lock,))==((1,),),'owner_pilot_lock_preserved')
  need(pilot.settings_current(settings),'current_owner_after_native_verification')
  hashes=_bindings(fr,manifest,receipts);need(hashes is not None,'exact_activated_five_bindings')
  return _finish(fr,manifest,grant,{'verified_message_hashes':receipts,'binding_hashes':hashes,'no_paid_fallback':True},True)
 except BaseException:
  fr.db.rollback()
  if grant is not None:
   try:return _finish(fr,manifest,grant,{'safe_reason':'dispatch_unknown_no_retry','stage':stage,'completed':sorted(receipts)},False)
   except BaseException:fr.db.rollback()
  raise
 finally:fr.db.sql('SELECT RELEASE_LOCK(%s)',(lock,))
