"""PRIVATE source-only targeted owner membership append proposal.
No provider, no legacy map/follower flag/role mutation; hard held until signer,
native schema/migration and isolated acceptance. Not a whitelisted route.
"""
import base64,datetime,hashlib,json,re
from contextvars import ContextVar
PUBLIC_KEY_B64=None
_CAP=ContextVar("vptutq_private_attested_membership_append",default=None)
TARGET_TRIGGER='Owner verification'
TARGET_REASON='owner_attested_membership'
RECORD='VPTUTQ OA Owner Attestation'
RUN='VPTUTQ OA Sync Run';PROOF='VPTUTQ OA Membership Proof';OBS='VPTUTQ OA Follower';MAP='Zalo User Map'
ATTEST_SHA='481182f30d4eaa175462eecbaf3cd40678309c42ef1011daba9b3f80038957a8'
CERT_SHA='509b91085913ffa06b4f530bd8310980ea9b68c1b800cfc4d593b3e81a83bd8e'
DB_SCOPE='f412d9057da42d43b060b85cb71882f08860e66ded94bcd5801b0728c78cffb3'
GATE_SHA='c2916ef67e446d98b82cfef5bf2b4b351b15f7342514fd39db390eccd0ea5be0';OWNER_SHA='657c14d2ee2bb4e6661d2d4cba84858e4b3a4f876f231f5a8f1bcc74b52c9fdb'
BINDING='b1a7e4f868b1a4d73e05b7e98ed74a0ba58beb4f64b0992ac9bef3445131061f';SCOPE='27702da7ad33f0d67f8b0100c7aec0514972139d0b5dd7747fbd04b158c86110'
class Hold(RuntimeError):pass
def need(v,k):
 if not v:raise Hold(k)
def sha(b):return hashlib.sha256(b).hexdigest()
def can(v):return json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()
def dig(v):return sha(can(v))
def hx(v):return type(v)is str and re.fullmatch('[0-9a-f]{64}',v) is not None
def dt(v):
 need(type(v)is str and re.fullmatch('[0-9T:.-]{26}',v),'time_shape');x=datetime.datetime.fromisoformat(v);need(x.tzinfo is None and x.isoformat(timespec='microseconds')==v,'site_time');return x
def grant_shape(g,a,now):
 fields={'schema','purpose','attestation_sha','official_certificate_sha','owner_app_uid_hash','owner_oa_uid_hash','oa_account_hash','account_key','follower_scope','provider_observed_site_ict','valid_until_site_ict','approval_ref_sha','no_provider_no_send'}
 if type(g)is not dict or set(g)!=fields or g['schema']!='vptutq-owner-proof-append-grant-v1' or g['purpose']!='append-one-owner-membership-proof' or g['no_provider_no_send']is not True:return False
 if any(not hx(g[k]) for k in ('attestation_sha','official_certificate_sha','owner_app_uid_hash','owner_oa_uid_hash','oa_account_hash','account_key','follower_scope','approval_ref_sha')):return False
 if any(g[k]!=a[k] for k in ('attestation_sha','official_certificate_sha','owner_app_uid_hash','owner_oa_uid_hash','oa_account_hash','account_key','follower_scope','provider_observed_site_ict')) or g['attestation_sha']!=ATTEST_SHA or g['official_certificate_sha']!=CERT_SHA:return False
 try:return dt(a['provider_observed_site_ict'])<=now<dt(g['valid_until_site_ict'])<=min(now+datetime.timedelta(minutes=15),dt(a['proof_expiry_site_ict']))
 except (Hold,TypeError,ValueError):return False
def _verify_signature(g,sig,key):
 from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
 try:
  raw=base64.b64decode(key,validate=True);s=base64.b64decode(sig,validate=True)
  need(len(raw)==32 and len(s)==64,'signature_shape');Ed25519PublicKey.from_public_bytes(raw).verify(s,can(g));return True
 except Exception:return False
def authorize(blobs,g,sig,attestation,now):
 need(PUBLIC_KEY_B64 is not None,'pending_independent_native_acceptance_and_signer')
 # verify_official is hash-pinned internal source, not user-supplied truth.
 a=attestation.verify_official(blobs,now);need(a['attestation_sha']==ATTEST_SHA and a['raw_response_retained']is False and a['trusted_native_digest_attestation']is True and a['native_write_approved']is False and a['pilot_send_approved']is False,'exact_actual_attestation')
 need(grant_shape(g,a,now) and _verify_signature(g,sig,PUBLIC_KEY_B64),'exact_signed_owner_append_grant')
 return a
def uid(v):
 need(type(v) is str and re.fullmatch('[1-9][0-9]{0,18}',v,re.ASCII) and int(v)<=9223372036854775807,'exact_native_uid');return v
def _read_current_owner_locked(f,settings,owner):
 n=owner['native'];nonce=n['identity_nonce'];identity=n['identity_digest'];finger=n['map_fingerprint'];need(owner['status']=='R72_OWNER_ADMIN_DASHBOARD_RO_VERIFIED' and n['same_bound_owner_admin'] is True and n['genuine_dashboard_callback_evidence'] is True and n['system_manager_granted'] is False and n['db_scope_sha256']==DB_SCOPE,'exact_historical_owner_chain')
 rows=f.db.sql("SELECT name,zalo_id,roles,is_active,created_at,oa_follower FROM `tabZalo User Map` WHERE zalo_id REGEXP '^[0-9]{1,40}$' AND SHA2(CONCAT('vptutq-owner-bind-v1|',%s,'|',zalo_id),256)=%s FOR UPDATE",(nonce,identity));need(len(rows)==1,'exact_current_owner_map');name,app,role,active,created,flag=rows[0];app=uid(app)
 need(role=='Admin' and type(active) is int and active==1 and type(flag) is int and flag==0 and isinstance(created,datetime.datetime) and sha(('vptutq-owner-bind-v1|'+nonce+'|'+app).encode())==identity and sha(json.dumps(['vptutq-owner-map-v1',nonce,name,app,created.isoformat()],sort_keys=True,separators=(',',':'),ensure_ascii=False,default=str).encode('utf8'))==finger,'exact_same_owner_no_flag_flip')
 scope=settings.scope;need(scope==SCOPE,'exact_owner_account_scope');rows=f.db.sql('SELECT name,observation_key,oa_uid,app_uid,state,hold_reason,linked_map,observed_at FROM `tabVPTUTQ OA Follower` WHERE BINARY account_scope=BINARY %s AND BINARY app_uid=BINARY %s FOR UPDATE',(scope,app));need(len(rows)==1,'exact_owner_observation');on,key,oa,app_uid,state,reason,linked,observed=rows[0];oa=uid(oa)
 need(uid(app_uid)==app and key==dig(['oa-follower',scope,oa]) and state=='Pending' and reason=='existing_identity_preserved' and not linked and isinstance(observed,datetime.datetime),'exact_current_pending_owner')
 ids=tuple(set((oa,app)));need(f.db.sql('SELECT name FROM `tabVPTUTQ OA Follower` WHERE oa_uid IN %s OR app_uid IN %s OR linked_map=%s FOR UPDATE',(ids,ids,name))==((on,),) and f.db.sql('SELECT name,zalo_id FROM `tabZalo User Map` WHERE zalo_id IN %s FOR UPDATE',(ids,))==((name,app),),'exact_current_owner_collision_absent')
 binding=dig(['owner-current-recipient-v1',nonce,identity,finger,scope,key,sha(str(on).encode()),app,oa,state,reason,observed.isoformat()]);need(binding==BINDING,'exact_gate_a_owner_binding_digest');return name,on,app,oa

def _exact_historical_owner(blobs):
 gate=blobs['gate'];raw=blobs['owner']
 need(type(gate)is bytes and sha(gate)==GATE_SHA and type(raw)is bytes and sha(raw)==OWNER_SHA,'exact_gate_a_and_prior_owner_certificates')
 g=json.loads(gate);n=g['native']
 need(g['status']=='PILOT_GATE_A_CURRENT_RO_R4_INDEPENDENT_ACTUAL_DIAGNOSTIC_CERTIFICATE' and g['owner_native_eligible']is False and n['owner_follower_flag']is False and n['current_owner_binding_digest']==BINDING and n['scope_digest']==SCOPE and n['owner_binding_matches_prior']is True and n['collision_absent']is True,'exact_gate_a_binding')
 return json.loads(raw)
def _credential_locked(f,oa,settings,now):
 # Exact same row lock used by secure_oa native rotation; never access token.
 credential=f.db.get_value('VPTUTQ OA Credential',settings.config,oa.META,as_dict=True,for_update=True)
 canonical=lambda v:hashlib.sha256(json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=True,default=str).encode()).hexdigest()
 need(credential and credential.generation==4 and credential.state=='Ready' and credential.last_result=='account_verified' and credential.account_verified_at and isinstance(credential.access_expires_at,datetime.datetime) and credential.access_expires_at>now+datetime.timedelta(minutes=90) and canonical(dict(credential))=='020382467943a10c2e8343b24ab97a4f0bf05c33c22c6fecc6fa47044969e507','exact_current_gen4_metadata_margin')
 cipher=f.db.sql("SELECT fieldname,encrypted,SHA2(password,256) FROM `__Auth` WHERE doctype=%s AND name=%s ORDER BY fieldname FOR UPDATE",('VPTUTQ OA Credential',settings.config))
 need(len(cipher)==3 and {(x[0],x[1]) for x in cipher}=={('oa_access_token',1),('oa_refresh_token',1),('oa_app_secret',1)} and canonical([list(x) for x in cipher])=='616646980060b7b14960fe9ecb260a39cd32ca67b5740037f5de0f9af848e24c','exact_current_cipher_hash_no_decrypt')
 return True
def _cap_live(f,c,now,stage):
 return (PUBLIC_KEY_B64 is not None and c is not None and c['stage']==stage
         and getattr(f.local,'request',None) is None and f.session.user=='Administrator'
         and c['attestation_sha']==ATTEST_SHA and c['official_certificate_sha']==CERT_SHA
         and c['observed']<=now<min(c['observed']+datetime.timedelta(hours=48),c['grant_until']))
def consume_targeted_proof(f,doc,checked,now):
 # Called only by real native proof controller. A target run never accepts
 # normal proof timestamps in lieu of this signed, locked one-use capability.
 c=_CAP.get()
 if not _cap_live(f,c,now,'proof'):return False
 actual=(doc.get('sync_run'),doc.get('observation'),doc.get('account_scope'),doc.get('proof_key'),doc.get('oa_uid'),doc.get('app_uid'),doc.get('membership_state'),checked)
 if actual!=c['proof_fields']:return False
 run=f.db.get_value(RUN,c['proof_fields'][0],('trigger','status','business_actor'),as_dict=True)
 if not run or (run.trigger,run.status,run.business_actor)!=(TARGET_TRIGGER,'Running',c['owner_map']):return False
 _CAP.set({**c,'stage':'proof_consumed'});return True
def consume_targeted_sidecar(f,doc,now):
 c=_CAP.get()
 if not _cap_live(f,c,now,'sidecar'):return False
 from frappe.utils import get_datetime
 fields=dict(c['sidecar_fields'])
 actual={k:doc.get(k) for k in fields}
 for k in ('provider_observed_at','proof_expires_at'):
  actual[k]=get_datetime(actual[k]) if actual[k] else None
 if actual!=fields:return False
 _CAP.set({**c,'stage':'sidecar_consumed'});return True
def commit_private(blobs,g,sig):
 # literal signer hold above even if called; no public caller injection of
 # verifier, database object, recipient, approval, current credential.
 need(PUBLIC_KEY_B64 is not None,'SOURCE_ONLY_HARD_HOLD')
 import frappe as f
 from frappe.utils import now_datetime
 from food_order_app.vptutq_events import follower_membership as m,follower_sync as sync,production_oa as prod,follower_provider as remote
 from food_order_app import secure_oa as oa
 from food_order_app.vptutq_events import owner_official_attestation as attestation
 import types
 now=now_datetime();a=authorize(blobs,g,sig,attestation,now);observed=dt(a['provider_observed_site_ict'])
 need(f.session.user=='Administrator' and getattr(f.local,'request',None) is None and f.local.site=='probably-deploy-stray.ngrok-free.dev' and m.account_scope()==a['follower_scope'] and f.conf.get('vptutq_event_notice_provider_approved')is False and f.conf.get('vptutq_event_notice_transport')=='disabled' and f.conf.get('vptutq_conference_notification_transport')=='disabled','exact_private_native_scope_no_send')
 settings=remote.approved_settings();s=oa.scope(f);need(settings and settings.transport==remote.GOV_TRANSPORT and s and oa.matches(f,settings) and sha(s.oa_id.encode())==a['oa_account_hash'] and prod.account_key(types.SimpleNamespace(site=settings.site,config_name=settings.config,app_id=settings.app_id,oa_id=settings.oa_id))==a['account_key'],'exact_owner_oa_scope')
 need(TARGET_TRIGGER in f.get_meta(RUN).get_field('trigger').options.splitlines() and f.db.exists('DocType',RECORD),'targeted_private_schema_present')
 lock=sync._lock_key();need(f.db.sql('SELECT GET_LOCK(%s,0)',(lock,))==((1,),),'exact_existing_scope_lock')
 committed=False;cap_token=None
 try:
  sync._owns(lock)
  need(_credential_locked(f,oa,settings,now),'locked_current_generation')
  historical=_exact_historical_owner(blobs)
  bound=_read_current_owner_locked(f,settings,historical)
  need(sha(bound[2].encode())==a['owner_app_uid_hash'] and sha(bound[3].encode())==a['owner_oa_uid_hash'],'exact_attested_owner_pair_under_lock')
  rows=f.db.sql("SELECT name,zalo_id,roles,is_active,oa_follower FROM `tabZalo User Map` WHERE SHA2(zalo_id,256)=%s FOR UPDATE",(a['owner_app_uid_hash'],),as_dict=True)
  need(len(rows)==1,'exact_owner_map');u=rows[0];need(u.roles=='Admin' and type(u.is_active)is int and u.is_active==1 and type(u.oa_follower)is int and u.oa_follower==0 and u.name==bound[0] and u.zalo_id==bound[2],'exact_preserved_legacy_owner')
  obs=f.db.sql("SELECT name,oa_uid,app_uid,state,hold_reason,linked_map FROM `tabVPTUTQ OA Follower` WHERE BINARY account_scope=BINARY %s AND BINARY app_uid=BINARY %s FOR UPDATE",(a['follower_scope'],u.zalo_id),as_dict=True)
  need(len(obs)==1,'exact_owner_observation');o=obs[0]
  need(o.name==bound[1] and o.state=='Pending' and o.hold_reason=='existing_identity_preserved' and not o.linked_map and sha(o.oa_uid.encode())==a['owner_oa_uid_hash'] and sha(o.app_uid.encode())==a['owner_app_uid_hash'],'exact_pending_owner_pair')
  exact=f.db.sql("SELECT o.name FROM `tabVPTUTQ OA Follower` o INNER JOIN `tabZalo User Map` u ON BINARY u.zalo_id=BINARY o.app_uid WHERE BINARY o.name=BINARY %s AND BINARY o.account_scope=BINARY %s AND BINARY u.name=BINARY %s AND "+m.shape('u','o')+" LIMIT 1",(o.name,a['follower_scope'],u.name))
  need(exact==((o.name,),),'exact_collision_free_native_shape')
  latest=f.db.sql("SELECT checked_at FROM `tabVPTUTQ OA Membership Proof` WHERE BINARY observation=BINARY %s ORDER BY checked_at DESC,name DESC LIMIT 1 FOR UPDATE",(o.name,))
  need(not latest or latest[0][0]<observed,'newer_or_tied_native_proof_hold')
  slot=dig(['owner-attested-membership-run-v1',a['attestation_sha']])
  need(not f.db.exists(RECORD,{'attestation_sha':a['attestation_sha']}) and not f.db.exists(RUN,{'dedupe_slot':slot}),'one_attestation_no_replay')
  run=f.get_doc({'doctype':RUN,'status':'Running','trigger':TARGET_TRIGGER,'requested_at':now,'started_at':now,'business_actor':u.name,'dedupe_slot':slot,'reason':TARGET_REASON,'seen_count':1,'existing_count':1,'added_count':0,'pending_count':1,'skipped_count':0,'page_count':1,'request_count':3}).insert(ignore_permissions=True)
  # Same existing proof identity convention, but checked_at is actual provider
  # observation, never commit time. Only new proof; do not alter old proofs.
  key=m.digest(['oa-membership-proof-v1',a['follower_scope'],run.name,o.name,o.oa_uid,o.app_uid]);need(not f.db.exists(PROOF,{'proof_key':key}),'fresh_proof_key')
  need(_CAP.get() is None,'no_nested_private_append_capability')
  cap_token=_CAP.set({'stage':'proof','attestation_sha':a['attestation_sha'],'official_certificate_sha':a['official_certificate_sha'],'grant_sha':dig(g),'grant_until':dt(g['valid_until_site_ict']),'observed':observed,'owner_map':u.name,'proof_fields':(run.name,o.name,a['follower_scope'],key,o.oa_uid,o.app_uid,'Following',observed)})
  proof=f.get_doc({'doctype':PROOF,'observation':o.name,'sync_run':run.name,'account_scope':a['follower_scope'],'oa_uid':o.oa_uid,'app_uid':o.app_uid,'membership_state':'Following','checked_at':observed,'proof_key':key}).insert(ignore_permissions=True)
  c=_CAP.get();need(c is not None and c['stage']=='proof_consumed','native_proof_capability_consumed')
  values={'doctype':RECORD,'attestation_sha':a['attestation_sha'],'official_certificate_sha':a['official_certificate_sha'],'wire_ledger_sha':a['wire_ledger_sha'],'result_sha':a['result_sha'],'grant_sha':dig(g),'owner_map':u.name,'observation':o.name,'sync_run':run.name,'membership_proof':proof.name,'provider_observed_at':observed,'proof_expires_at':dt(a['proof_expiry_site_ict']),'account_scope':a['follower_scope'],'recipient_hash':a['owner_oa_uid_hash']}
  _CAP.set({**c,'stage':'sidecar','sidecar_fields':tuple((k,v) for k,v in values.items() if k!='doctype')})
  rec=f.get_doc(values).insert(ignore_permissions=True)
  need(_CAP.get()['stage']=='sidecar_consumed','native_sidecar_capability_consumed')
  # Only newly inserted run transitions. No provider queue, no broad sync.
  f.db.set_value(RUN,run.name,{'status':'Completed','finished_at':now_datetime()},update_modified=True);sync._owns(lock)
  need(m.account_scope()==a['follower_scope'] and oa.matches(f,settings) and f.db.get_value(PROOF,proof.name,'checked_at')==observed and f.db.get_value(PROOF,proof.name,'membership_state')=='Following' and f.db.get_value(RUN,run.name,'status')=='Completed' and f.db.get_value(MAP,u.name,'oa_follower')==0 and f.db.get_value(OBS,o.name,'state')=='Pending','exact_new_proof_and_legacy_preserved')
  final_now=now_datetime()
  need(grant_shape(g,a,final_now) and _credential_locked(f,oa,settings,final_now) and _read_current_owner_locked(f,settings,historical)==bound,'fresh_grant_generation_and_owner_at_commit')
  f.db.commit();committed=True
  # Readback holds on failure; no replay after commit uncertainty.
  need(f.db.get_value(RECORD,rec.name,'attestation_sha')==a['attestation_sha'] and f.db.get_value(PROOF,proof.name,'proof_key')==key and f.db.get_value(RUN,run.name,'status')=='Completed','committed_exact_owner_proof_readback')
  return {'status':'OWNER_ATTESTED_MEMBERSHIP_APPEND_COMMITTED','attestation_sha':a['attestation_sha'],'proof_key':key,'proof_name_sha':sha(proof.name.encode()),'sync_run_sha':sha(run.name.encode()),'record_sha':sha(rec.name.encode()),'provider_observed_site_ict':a['provider_observed_site_ict'],'proof_expiry_site_ict':a['proof_expiry_site_ict'],'legacy_flag_and_map_unchanged':True,'no_provider':True,'no_send':True,'no_pilot_route_approval':True}
 except BaseException:
  if not committed:f.db.rollback()
  raise
 finally:
  if cap_token is not None:_CAP.reset(cap_token)
  f.db.sql('SELECT RELEASE_LOCK(%s)',(lock,))
