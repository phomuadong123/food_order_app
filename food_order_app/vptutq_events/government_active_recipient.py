"""Current ordinary event recipient proof; never changes native authority/flags.
Distinct from legacy daily OA recipient or owner-only private reservation.
"""
from datetime import datetime,timedelta
from hashlib import sha256
from . import follower_membership as member,follower_sync as sync,oa_identity,government_reply_contract as g
from . import government_active_event_policy as policy
from food_order_app import secure_oa
def resolve(fr,settings,profile,now):
    if not profile or not getattr(profile,"name",None)or not isinstance(getattr(profile,"zalo_id",None),str)or g.uid(profile.zalo_id)!=profile.zalo_id:return None
    if not policy.policy(fr,settings)or not secure_oa.matches(fr,settings):return None
    scope=member.account_scope()
    if not scope or scope!=oa_identity.follower_scope(settings):return None
    # Current exact newest positive, not legacy flag alone; source-native
    # shape covers Linked/Historical/preserved Pending verified event guest.
    rows=fr.db.sql(f"""SELECT o.name AS observation,o.observation_key,o.oa_uid,o.app_uid,p.name AS proof_name,p.proof_key,
       p.checked_at,p.sync_run,p.membership_state,r.status,r.`trigger` AS `trigger`,r.business_actor,r.desk_actor,r.started_at,r.finished_at,r.request_count
       FROM `tabZalo User Map` u JOIN `tabVPTUTQ OA Follower` o ON BINARY o.app_uid=BINARY u.zalo_id
       JOIN `tabVPTUTQ OA Membership Proof` p ON BINARY p.observation=BINARY o.name
       JOIN `tabVPTUTQ OA Sync Run` r ON BINARY r.name=BINARY p.sync_run
       WHERE BINARY u.name=BINARY %s AND BINARY u.zalo_id=BINARY %s AND BINARY o.account_scope=BINARY %s AND {member.shape("u","o")}
       AND BINARY p.name=BINARY (SELECT pl.name FROM `tabVPTUTQ OA Membership Proof` pl WHERE BINARY pl.observation=BINARY o.name ORDER BY pl.checked_at DESC,pl.name DESC LIMIT 1)
       AND BINARY p.account_scope=BINARY o.account_scope AND BINARY p.oa_uid=BINARY o.oa_uid AND BINARY p.app_uid=BINARY o.app_uid
       AND BINARY p.membership_state=BINARY 'Following' AND p.checked_at BETWEEN %s AND %s AND BINARY r.status=BINARY 'Completed'
       LIMIT 2 FOR UPDATE""",(profile.name,profile.zalo_id,scope,now-member.FRESHNESS,now),as_dict=True)
    if len(rows)!=1:return None
    x=rows[0]
    if (x.app_uid!=profile.zalo_id or not isinstance(x.oa_uid,str)or g.uid(x.oa_uid)!=x.oa_uid
        or x.observation_key!=member.digest(["oa-follower",scope,x.oa_uid])
        or x.proof_key!=member.digest(["oa-membership-proof-v1",scope,x.sync_run,x.observation,x.oa_uid,x.app_uid])
        or type(x.request_count)is not int or x.request_count<1 or not x.started_at<=x.checked_at<=x.finished_at<=now):return None
    if x.trigger=="Owner verification":
        a=fr.db.sql("""SELECT owner_map,observation,sync_run,membership_proof,account_scope,recipient_hash,provider_observed_at,proof_expires_at
          FROM `tabVPTUTQ OA Owner Attestation` WHERE BINARY membership_proof=BINARY %s LIMIT 2 FOR UPDATE""",(x.proof_name,),as_dict=True)
        if len(a)!=1 or x.business_actor!=profile.name or x.desk_actor:return None
        z=a[0]
        if (z.owner_map,z.observation,z.sync_run,z.membership_proof,z.account_scope,z.recipient_hash,z.provider_observed_at)!=(profile.name,x.observation,x.sync_run,x.proof_name,scope,g.digest(x.oa_uid),x.checked_at)or not x.checked_at<=now<z.proof_expires_at<=x.checked_at+member.FRESHNESS:return None
    elif not sync._run_authorized(x):return None
    conflicts=fr.db.sql("""SELECT name FROM `tabVPTUTQ OA Membership Proof`
      WHERE BINARY observation=BINARY %s AND checked_at=%s AND BINARY name<>BINARY %s
      AND (BINARY COALESCE(membership_state,'')<>BINARY 'Following' OR NOT(BINARY account_scope<=>BINARY %s)
      OR NOT(BINARY oa_uid<=>BINARY %s) OR NOT(BINARY app_uid<=>BINARY %s)) LIMIT 1 FOR UPDATE""",(x.observation,x.checked_at,x.proof_name,scope,x.oa_uid,x.app_uid))
    if conflicts or not member.follows(profile):return None
    return x.oa_uid

