"""Proposed opt-in scoped Pending address resolver. No scheduler, sends or writes.
Not wired into current product. Explicit pilot grant must first be durably
validated by the private native pilot entry (not a web parameter).
"""
from dataclasses import dataclass
from datetime import datetime,timedelta
from hashlib import sha256
import json,re
HEX=re.compile(r'[0-9a-f]{64}\Z',re.ASCII)
UID=re.compile(r'[1-9][0-9]{0,18}\Z',re.ASCII)
# Only a separately reviewed private host may bind the exact independently
# verified owner proof certificate in process memory. Never a web/config flag.
EXISTING_OWNER_PROOF_PROVENANCE=None
def _sha(s):return sha256(s.encode('utf-8')).hexdigest()
def _digest(v):return _sha(json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':')))
def _uid(v):return isinstance(v,str) and UID.fullmatch(v) is not None and int(v)<=9223372036854775807
def _hex(v):return isinstance(v,str) and HEX.fullmatch(v) is not None
@dataclass(frozen=True)
class PendingRouteGrant:
    pilot_key:str
    owner_name:str
    app_uid_hash:str
    oa_uid_hash:str
    account_scope:str
    observation:str
    proof_key:str
    proof_digest:str
    valid_until:datetime
    plan_sha:str|None=None
    claim_hash:str|None=None
    phase:str|None=None
    account_key:str|None=None
    oa_account_hash:str|None=None
    membership_provenance_sha:str|None=None
    legacy_follower_flag:int|None=None

def proof_digest(proof):
    return _digest(['owner-pilot-proof-v1',proof['name'],proof['observation'],proof['sync_run'],proof['proof_key'],proof['account_scope'],proof['oa_uid'],proof['app_uid'],proof['membership_state'],str(proof['checked_at'])])
def evaluate(grant,profile,observation,proof,run,now,*,scope,collision,native_membership_positive,attestation=None):
    """Pure fail-closed projection; DB adapter obtains exact current native rows."""
    if not isinstance(grant,PendingRouteGrant) or not isinstance(now,datetime) or now.tzinfo is not None or not isinstance(grant.valid_until,datetime) or grant.valid_until.tzinfo is not None or not now<grant.valid_until or grant.valid_until>now+timedelta(hours=2):return None
    if not all(_hex(v) for v in (grant.pilot_key,grant.app_uid_hash,grant.oa_uid_hash,grant.account_scope,grant.proof_key,grant.proof_digest)) or scope!=grant.account_scope or collision is not False:return None
    try:
        app=profile['zalo_id'];oa=observation['oa_uid'];name=profile['name']
        flag=profile['oa_follower']
        if not (_uid(app) and _uid(oa) and name==grant.owner_name and type(flag) is type(grant.legacy_follower_flag) is int and flag in (0,1) and flag==grant.legacy_follower_flag and native_membership_positive is True and _hex(grant.membership_provenance_sha) and _sha(app)==grant.app_uid_hash and _sha(oa)==grant.oa_uid_hash):return None
        if not (observation['name']==grant.observation and observation['account_scope']==scope and observation['app_uid']==app and observation['state']=='Pending' and observation['hold_reason']=='existing_identity_preserved' and not observation['linked_map'] and observation['observation_key']==_digest(['oa-follower',scope,oa])):return None
        if not isinstance(proof['checked_at'],datetime) or proof['checked_at'].tzinfo is not None or not now-timedelta(hours=48)<=proof['checked_at']<=now:return None
        if not (proof['observation']==observation['name'] and proof['account_scope']==scope and proof['oa_uid']==oa and proof['app_uid']==app and proof['membership_state']=='Following' and proof['proof_key']==grant.proof_key==_digest(['oa-membership-proof-v1',scope,proof['sync_run'],observation['name'],oa,app]) and proof_digest(proof)==grant.proof_digest):return None
        if not (run['name']==proof['sync_run'] and run['status']=='Completed' and isinstance(run['started_at'],datetime) and isinstance(run['finished_at'],datetime) and type(run['request_count']) is int and run['request_count']>0):return None
        # Targeted attested append run begins after the authentic provider
        # observation. Never fake run.started_at or extend proof freshness.
        if run.get('trigger')=='Owner verification':
            if profile['roles']!='Admin' or type(profile['is_active'])is not int or profile['is_active']!=1 or flag!=0:return None
            if run['request_count']!=3 or not proof['checked_at']<=run['started_at']<=run['finished_at']<=now or type(attestation)is not dict:return None
            if not (attestation['attestation_sha']==grant.membership_provenance_sha=='481182f30d4eaa175462eecbaf3cd40678309c42ef1011daba9b3f80038957a8' and attestation['official_certificate_sha']=='509b91085913ffa06b4f530bd8310980ea9b68c1b800cfc4d593b3e81a83bd8e' and attestation['owner_map']==name and attestation['observation']==observation['name'] and attestation['sync_run']==run['name'] and attestation['membership_proof']==proof['name'] and attestation['account_scope']==scope and attestation['recipient_hash']==grant.oa_uid_hash and attestation['provider_observed_at']==proof['checked_at'] and attestation['proof_expires_at']==proof['checked_at']+timedelta(hours=48) and now<attestation['proof_expires_at'] and grant.valid_until<=attestation['proof_expires_at'] and all(_hex(attestation[k]) for k in ('grant_sha','wire_ledger_sha','result_sha'))):return None
        elif not run['started_at']<=proof['checked_at']<=run['finished_at']<=now:return None
        return oa
    except (KeyError,TypeError,ValueError,AttributeError):return None

def existing_native_proof_allows(grant,profile,observation,proof,run,now,provenance,*,current_authorized):
    """Private exact pre-existing Nightly proof alternative; no write or send."""
    fields={'schema','certificate_sha','official_attestation_sha','official_expires_site_ict','scope_digest','owner_pair_digest','proof_key','proof_digest','proof_name_sha','run_name_sha','run_trigger','provider_observed_site_ict','proof_expiry_site_ict'}
    if not isinstance(grant,PendingRouteGrant) or type(provenance)is not dict or set(provenance)!=fields or provenance['schema']!='vptutq-owner-existing-nightly-proof-v1' or current_authorized is not True:return False
    try:
        if not all(_hex(provenance[k]) for k in ('certificate_sha','scope_digest','owner_pair_digest','proof_key','proof_digest','proof_name_sha','run_name_sha')) or provenance['official_attestation_sha']!='481182f30d4eaa175462eecbaf3cd40678309c42ef1011daba9b3f80038957a8' or provenance['official_expires_site_ict']!='2027-01-02T11:27:52.703794':return False
        if not all(isinstance(t,datetime) and t.tzinfo is None for t in (now,grant.valid_until,proof['checked_at'],run['started_at'],run['finished_at'])):return False
        checked=proof['checked_at'];expiry=checked+timedelta(hours=48);official=datetime.fromisoformat(provenance['official_expires_site_ict'])
        if checked.isoformat(timespec='microseconds')!=provenance['provider_observed_site_ict'] or expiry.isoformat(timespec='microseconds')!=provenance['proof_expiry_site_ict'] or not checked<=now<grant.valid_until<=min(expiry,official):return False
        if grant.membership_provenance_sha!=provenance['certificate_sha'] or grant.account_scope!=provenance['scope_digest'] or _digest([grant.app_uid_hash,grant.oa_uid_hash,grant.account_scope])!=provenance['owner_pair_digest'] or grant.proof_key!=provenance['proof_key'] or grant.proof_digest!=provenance['proof_digest']:return False
        if not (profile['name']==grant.owner_name and profile['roles']=='Admin' and type(profile['is_active'])is int and profile['is_active']==1 and type(profile['oa_follower'])is type(grant.legacy_follower_flag)is int and profile['oa_follower']==grant.legacy_follower_flag==0 and _uid(profile['zalo_id']) and _uid(observation['oa_uid']) and _sha(profile['zalo_id'])==grant.app_uid_hash and _sha(observation['oa_uid'])==grant.oa_uid_hash):return False
        if not (observation['name']==grant.observation and observation['account_scope']==grant.account_scope and observation['app_uid']==profile['zalo_id'] and observation['state']=='Pending' and observation['hold_reason']=='existing_identity_preserved' and not observation['linked_map'] and observation['observation_key']==_digest(['oa-follower',grant.account_scope,observation['oa_uid']])):return False
        if not (proof['observation']==observation['name'] and proof['account_scope']==grant.account_scope and proof['oa_uid']==observation['oa_uid'] and proof['app_uid']==profile['zalo_id'] and proof['membership_state']=='Following' and proof['proof_key']==grant.proof_key==_digest(['oa-membership-proof-v1',grant.account_scope,proof['sync_run'],observation['name'],observation['oa_uid'],profile['zalo_id']]) and proof_digest(proof)==grant.proof_digest and _sha(proof['name'])==provenance['proof_name_sha'] and _sha(proof['sync_run'])==provenance['run_name_sha']):return False
        return run['name']==proof['sync_run'] and run['status']=='Completed' and run['trigger']==provenance['run_trigger']=='Nightly' and not run['business_actor'] and not run['desk_actor'] and type(run['request_count'])is int and run['request_count']>0 and run['started_at']<=checked<=run['finished_at']<=now
    except (KeyError,TypeError,ValueError,AttributeError):return False


def _one(rows):return dict(rows[0]) if isinstance(rows,(list,tuple)) and len(rows)==1 else None

def _resolve(fr,settings,profile,grant,now,*,reservation=None,scheduler=False):
    """Private explicit new pilot route only. No ordinary `recipient` callers change.
    `durable_grant_verified` must be the native callable verifying exact pilot
    grant/owner/object/expiry under lock, not a boolean or caller-supplied claim.
    This adapter remains unavailable until dedicated private entry exists.
    """
    from food_order_app import secure_oa
    from . import oa_identity,government_reply_contract as g,owner_pilot_native_entry as policy,production_oa as prod,follower_membership as member
    if (getattr(fr.local,'request',None) is not None or getattr(fr.session,'user',None)!='Administrator' or getattr(fr.flags,'in_test',False) or not settings or settings.transport!=g.MODE or not secure_oa.required(fr.conf) or not secure_oa.matches(fr,settings) or not isinstance(grant,PendingRouteGrant) ):
        return None
    if scheduler is True:
        from . import owner_pilot_reservation_native as reserve
        if not reserve.verify_scheduler_reservation_grant(fr,grant,reservation,now):return None
    elif reservation is None:
        if not policy.verify_native_route_grant(fr,grant):return None
    else:
        # Separate signed pre-dispatch reservation. Never grants sending:
        # dispatcher still uses ordinary recipient() with its distinct grant.
        from . import owner_pilot_reservation_native as reserve
        if not reserve.verify_private_reservation_grant(fr,grant,reservation,now):return None
    scope=oa_identity.follower_scope(settings)
    if scope!=grant.account_scope or grant.account_key!=prod.account_key(settings) or not _uid(settings.oa_id) or grant.oa_account_hash!=_sha(settings.oa_id) or not _hex(grant.membership_provenance_sha):return None
    if fr.conf.get('vptutq_oa_follower_sync_transport')!='zalo-v2-government' or fr.conf.get('vptutq_oa_follower_sync_oa_type')!=4:return None
    # Exact current native row; don't accept stale caller profile as authority.
    name=getattr(profile,'name',None)
    if name!=grant.owner_name:return None
    p=_one(fr.db.sql('SELECT name,zalo_id,roles,is_active,oa_follower FROM `tabZalo User Map` WHERE BINARY name=BINARY %s FOR UPDATE',(name,),as_dict=True))
    if not p or p['roles']!='Admin' or type(p['is_active'])is not int or p['is_active']!=1 or type(p['oa_follower'])is not int or p['oa_follower']!=0 or not _uid(p['zalo_id']) or p['zalo_id']!=getattr(profile,'zalo_id',None):return None
    o=_one(fr.db.sql("""SELECT name,observation_key,account_scope,oa_uid,app_uid,state,hold_reason,linked_map FROM `tabVPTUTQ OA Follower` WHERE BINARY account_scope=BINARY %s AND BINARY app_uid=BINARY %s FOR UPDATE""",(scope,p['zalo_id']),as_dict=True))
    if not o or not _uid(o['oa_uid']):return None
    ids=tuple(set((p['zalo_id'],o['oa_uid'])))
    maps=fr.db.sql('SELECT name FROM `tabZalo User Map` WHERE BINARY name<>BINARY %s AND (BINARY zalo_id IN %s) LIMIT 1 FOR UPDATE',(name,ids))
    other=fr.db.sql('SELECT name FROM `tabVPTUTQ OA Follower` WHERE BINARY name<>BINARY %s AND (BINARY linked_map=BINARY %s OR BINARY oa_uid IN %s OR BINARY app_uid IN %s) LIMIT 1 FOR UPDATE',(o['name'],name,ids,ids))
    proof=_one(fr.db.sql('SELECT name,observation,sync_run,proof_key,account_scope,oa_uid,app_uid,membership_state,checked_at FROM `tabVPTUTQ OA Membership Proof` WHERE BINARY observation=BINARY %s ORDER BY checked_at DESC,name DESC LIMIT 1 FOR UPDATE',(o['name'],),as_dict=True))
    if not proof:return None
    conflict=fr.db.sql("""SELECT name FROM `tabVPTUTQ OA Membership Proof` WHERE BINARY observation=BINARY %s AND checked_at=%s AND BINARY name<>BINARY %s AND (BINARY COALESCE(membership_state,'')<>BINARY 'Following' OR NOT(BINARY account_scope<=>BINARY %s) OR NOT(BINARY oa_uid<=>BINARY %s) OR NOT(BINARY app_uid<=>BINARY %s)) LIMIT 1 FOR UPDATE""",(o['name'],proof['checked_at'],proof['name'],scope,o['oa_uid'],p['zalo_id']))
    run=_one(fr.db.sql('SELECT name,status,`trigger`,started_at,finished_at,request_count,business_actor,desk_actor FROM `tabVPTUTQ OA Sync Run` WHERE BINARY name=BINARY %s FOR UPDATE',(proof['sync_run'],),as_dict=True))
    if member.account_scope()!=scope or not run or grant.legacy_follower_flag!=0:return None
    if run.get('trigger')=='Owner verification':
        if grant.membership_provenance_sha!='481182f30d4eaa175462eecbaf3cd40678309c42ef1011daba9b3f80038957a8':return None
    else:
        from . import follower_sync as sync
        if scheduler is True:
            # The signed reservation was admitted only by the normal proven
            # route. Recheck its exact current native Nightly digest/identity
            # without reconstructing external proof or authorizing any send.
            if run['trigger']!='Nightly' or not sync._run_authorized(fr._dict(run)) or run['business_actor'] or run['desk_actor'] or proof['proof_key']!=grant.proof_key or proof_digest(proof)!=grant.proof_digest or not proof['checked_at']<=now<grant.valid_until<=proof['checked_at']+timedelta(hours=48):return None
        elif EXISTING_OWNER_PROOF_PROVENANCE is None or not existing_native_proof_allows(grant,p,o,proof,run,now,EXISTING_OWNER_PROOF_PROVENANCE,current_authorized=sync._run_authorized(fr._dict(run))):return None
    # Current tracked membership is separate from legacy native follower flag.
    # Use actual fixed native positive proof predicate, not caller truthiness.
    # No map/sidecar/flag update, no daily/role grant or ordinary route change.
    native_positive=member.follows(fr._dict(p))
    attestation=None
    if run and run.get('trigger')=='Owner verification':
        attestation=_one(fr.db.sql('SELECT attestation_sha,official_certificate_sha,owner_map,observation,sync_run,membership_proof,account_scope,recipient_hash,provider_observed_at,proof_expires_at,grant_sha,wire_ledger_sha,result_sha FROM `tabVPTUTQ OA Owner Attestation` WHERE BINARY membership_proof=BINARY %s FOR UPDATE',(proof['name'],),as_dict=True))
    return evaluate(grant,p,o,proof,run or {},now,scope=scope,collision=bool(maps or other or conflict),native_membership_positive=native_positive,attestation=attestation)
def recipient(fr,settings,profile,grant,now):
    return _resolve(fr,settings,profile,grant,now)
def reservation_address(fr,settings,profile,grant,reservation,now):
    # Private native preflight only; raw OA UID remains internal process RAM.
    return _resolve(fr,settings,profile,grant,now,reservation=reservation)


def scheduler_reservation_address(fr,settings,profile,grant,reservation,now):
    # Internal read-only exact preflight capability, never ordinary recipient.
    return _resolve(fr,settings,profile,grant,now,reservation=reservation,scheduler=True)
