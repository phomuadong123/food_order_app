"""One bounded private owner response scan. Source only, no scheduler,
no global cursor, no provider send, token/UID never exposed in receipts.
"""
import json,secrets
from collections import Counter
from . import owner_pilot_native_entry as entry,owner_pilot_reservation as policy,owner_pilot_reservation_native as reserve,owner_pilot_route as route,owner_pilot_authority as authority
from . import government_reply_contract as g,production_oa as prod,inbound,inbound_polling as polling
DOC='VPTUTQ OA Owner Pilot'
class Hold(RuntimeError):pass
def need(ok,k):
 if not ok:raise Hold(k)
def collect_owner_pages(fetch,oa,uid,floor_ms):
 """Pure bounded overlap scan using actual native parser. Every row belongs
 to exact conversation. Stable repeated head and complete floor required.
 No write/cursor/guessed offset. Empty complete view is not response success.
 """
 if not g.uid(oa) or not g.uid(uid) or not g.epoch(floor_ms):raise Hold('exact_receive_scope')
 rows=[];seen=set();prior=None;head=None;complete=False;last_observed=None
 for offset in (0,5,10,15,20):
  page=polling._page(fetch(offset,10))
  need(page is not None,'whole_native_page_verified')
  need(last_observed is None or page['requested']>=last_observed,'ordered_provider_page_retrieval');last_observed=page['observed']
  if head is None:head=page['signature']
  if prior is not None:need(len(page['hashes'])>=5 and page['hashes'][:5]==prior['hashes'][-5:],'stable_native_page_overlap')
  for i,row in enumerate(page['items']):
   need((row['from_id'],row['to_id'])==((uid,oa) if row['src']==1 else (oa,uid)) and row['time']<=page['observed'],'exact_conversation_row_direction_and_time')
   if prior is not None and i<5:continue
   need(row['message_id'] not in seen,'distinct_native_provider_message')
   if rows:need(row['time']<=rows[-1][0]['time'],'ordered_complete_native_window')
   seen.add(row['message_id']);rows.append((row,page['requested'],page['observed']))
  if page['short'] or (page['items'] and page['items'][-1]['time']<floor_ms):complete=True;break
  prior=page
 need(complete,'bounded_native_window_incomplete')
 again=polling._page(fetch(0,10));need(again is not None and again['signature']==head and again['requested']>=last_observed,'stable_complete_native_head')
 return tuple(v for v in rows if v[0]['time']>=floor_ms)
def _pin(fr,key):
 return fr.db.get_value(DOC,{'pilot_key':key},('name','state','pilot_key','plan_sha','actor_zalo','reservation_manifest','reservation_signature','reservation_digest','reservation_verifier_pub','reservation_verifier_digest','reserved_until','valid_until','primary_manifest','primary_signature','primary_digest','claim_hash','dispatch_receipt_sha','receive_manifest','receive_signature','receive_digest','receive_until','receive_receipt_sha'),as_dict=True,for_update=True)
def _claim_receive(fr,q,sig,now):
 hint=fr.db.get_value(DOC,{'pilot_key':q['pilot_key']},('name','state','primary_manifest','primary_signature','reservation_manifest','reservation_signature'),as_dict=True)
 need(hint and hint.state=='Awaiting response','exact_unconsumed_receive_state')
 m=json.loads(hint.primary_manifest);decoded=reserve.decode_reservation(hint.reservation_manifest,hint.reservation_signature,now)
 need(decoded is not None,'exact_versioned_receive_reservation');r,e=decoded
 if e is not None:need(fr.db.sql('SELECT IS_USED_LOCK(%s)=CONNECTION_ID()',('vptutq-owner-pilot:'+r['account_key'][:40],))==((1,),),'exact_atomic_receive_account_lock')
 need(entry.verify_signature(m,hint.primary_signature,entry.SIGNER_PUBLIC_KEY_HEX,now) and entry.verify_signature(q,sig,entry.SIGNER_PUBLIC_KEY_HEX,now,receive=True) and q['pilot_key']==m['pilot_key'] and q['plan_sha']==m['plan_sha'] and entry._time(q['receive_until'])<=entry._time(m['valid_until']) and all(m[k]==r[k] for k in policy.OWNER) and all(m[tag][k]==r[tag][k] for tag in ('event','meal') for k in policy.SHARED),'exact_signed_receive_primary_reservation')
 gate=reserve._gate(fr,r,hint.reservation_signature,'Prepared',now,atomic_envelope=e);need(gate is not None,'current_verified_owner_before_receive')
 settings,_,_=gate;p=_pin(fr,q['pilot_key'])
 need(p and p.name==hint.name and p.state=='Awaiting response' and p.plan_sha==q['plan_sha'] and p.dispatch_receipt_sha==q['dispatch_receipt_sha'] and p.primary_manifest==hint.primary_manifest and p.primary_signature==hint.primary_signature and p.primary_digest==entry.dig(m) and p.reservation_manifest==hint.reservation_manifest and p.reservation_signature==hint.reservation_signature and p.reservation_digest==reserve.reservation_digest(r,e) and policy.hx(p.claim_hash) and not any(p[k] for k in ('receive_manifest','receive_signature','receive_digest','receive_until','receive_receipt_sha')),'exact_native_receive_CAS')
 if e is not None:
  from . import owner_pilot_atomic_workflow as atomic
  need(atomic.record_matches(p,r,e,now),'exact_atomic_receive_reservation_row')
 new=secrets.token_hex(32);need(new!=p.claim_hash,'new_independent_receive_claim')
 fr.db.set_value(DOC,p.name,{'state':'Receiving','claim_hash':new,'claimed_on':now,'receive_manifest':entry.can(q).decode('utf8'),'receive_signature':sig,'receive_digest':entry.dig(q),'receive_until':entry._time(q['receive_until'])},update_modified=True);fr.db.commit()
 current=_pin(fr,q['pilot_key']);need(current and current.state=='Receiving' and current.claim_hash==new and current.receive_digest==entry.dig(q),'durable_receive_claim_readback');fr.db.rollback()
 grant=route.PendingRouteGrant(m['pilot_key'],m['owner_name'],m['app_uid_hash'],m['oa_uid_hash'],m['account_scope'],m['observation'],m['proof_key'],m['proof_digest'],entry._time(m['valid_until']),m['plan_sha'],new,'Receiving',m['account_key'],m['oa_account_hash'],m['membership_provenance_sha'],m['legacy_follower_flag'])
 return m,settings,grant
def _finish(fr,q,grant,result,success):
 p=_pin(fr,q['pilot_key']);need(p and p.state=='Receiving' and p.claim_hash==grant.claim_hash and p.receive_digest==entry.dig(q) and not p.receive_receipt_sha,'exact_native_receive_terminal_CAS')
 digest=policy.dig(result);fr.db.set_value(DOC,p.name,{'state':'Closed' if success else 'Receive held','receive_receipt_sha':digest},update_modified=True);fr.db.commit()
 p=_pin(fr,q['pilot_key']);need(p and p.state==('Closed' if success else 'Receive held') and p.receive_receipt_sha==digest,'exact_native_receive_terminal_readback');fr.db.rollback()
 return {'status':'OWNER_PILOT_RECEIVE_BOTH_RECORDED' if success else 'OWNER_PILOT_RECEIVE_HELD_NO_REPLAY','receive_receipt_sha':digest,**result}
def receive_private(receive_manifest,signature):
 from . import owner_pilot_atomic_workflow as atomic
 need(entry.SIGNER_PUBLIC_KEY_HEX is not None and (policy.SIGNER_PUBLIC_KEY_HEX is not None or atomic.qualifies_ready()),'SOURCE_ONLY_HARD_HOLD')
 import frappe as fr
 from frappe.utils import now_datetime
 q=receive_manifest;now=now_datetime()
 need(entry._private(fr) and entry.verify_signature(q,signature,entry.SIGNER_PUBLIC_KEY_HEX,now,receive=True),'exact_private_signed_receive')
 hint=fr.db.get_value(DOC,{'pilot_key':q['pilot_key']},('primary_manifest','primary_signature'),as_dict=True)
 need(hint is not None,'exact_receive_primary_hint');m=json.loads(hint.primary_manifest)
 need(entry.verify_signature(m,hint.primary_signature,entry.SIGNER_PUBLIC_KEY_HEX,now),'exact_signed_receive_primary_hint')
 lock='vptutq-owner-pilot:'+m['account_key'][:40];need(fr.db.sql('SELECT GET_LOCK(%s,0)',(lock,))==((1,),),'exact_private_pilot_advisory_lock')
 grant=None;counts=Counter();by_child=Counter();candidate_count=0
 try:
  m,settings,grant=_claim_receive(fr,q,signature,now);pilot=authority.PilotAuthority(grant,settings,None)
  roster=pilot.receive_binding_roster();need(roster is not None and len(roster)==5,'exact_five_current_native_bindings')
  floor=min(int(x['sent_epoch_ms']) for x in roster);fr.db.rollback();uid=pilot.receive_recipient();need(uid is not None,'exact_current_receive_recipient')
  # Only owner scoped fixed GET; no outgoing traffic. Native parser+overlap
  # completes relevant time window before ANY receipt or response mutation.
  pages=collect_owner_pages(lambda offset,count:prod.conversation_page(settings,uid,offset,count,pilot=pilot),settings.oa_id,uid,floor)
  candidates=[]
  for row,requested,observed in pages:
   if row['src']!=1 or row['type']!='text':continue
   parsed=g.parse_action(row['message'])
   if parsed is None:continue
   data={'schema':'vptutq-oa-conversation-reply-v1','account_key':grant.account_key,'expected_actor':grant.owner_name,'expected_uid':uid,'oa_id':settings.oa_id,'requested_epoch_ms':requested,'observed_epoch_ms':observed,'ambiguous_time':False,**row}
   try:scope=pilot.receive_action(data,parsed)
   finally:fr.db.rollback()
   if scope is None:continue  # unrelated chat: no receipt, no cursor
   bind=scope[1];key=('Event',bind.event_invitation) if bind.scope_kind=='Event' else ('Meal',bind.conference_invitation,bind.conference_meal)
   candidates.append((data,key))
  candidate_count=len(candidates);times=Counter((data['time'],key) for data,key in candidates)
  for data,key in sorted(candidates,key=lambda x:x[0]['time']):
   data['ambiguous_time']=times[(data['time'],key)]>1
   result=inbound._accept_timed(data,pilot=pilot)
   state=result.get('status');need(state in ('recorded','held','duplicate','conflict'),'exact_scoped_native_receipt_status')
   fr.db.commit()  # existing atomic receipt+response, no checkpoint
   counts[state]+=1
   if state=='recorded':by_child[key[0]]+=1
   need(fr.db.sql('SELECT IS_USED_LOCK(%s)=CONNECTION_ID()',(lock,))==((1,),),'exact_receive_lock_preserved')
  success=by_child['Event']>0 and by_child['Meal']>0
  return _finish(fr,q,grant,{'qualified_candidates':candidate_count,'outcomes':dict(counts),'recorded_event':by_child['Event'],'recorded_meal':by_child['Meal'],'complete_owner_window':True,'no_global_cursor':True,'no_provider_send':True},success)
 except BaseException:
  fr.db.rollback()
  if grant is not None:
   try:return _finish(fr,q,grant,{'safe_reason':'receive_unknown_no_retry','qualified_candidates':candidate_count,'outcomes':dict(counts),'recorded_event':by_child['Event'],'recorded_meal':by_child['Meal'],'no_global_cursor':True,'no_provider_send':True},False)
   except BaseException:fr.db.rollback()
  raise
 finally:fr.db.sql('SELECT RELEASE_LOCK(%s)',(lock,))
