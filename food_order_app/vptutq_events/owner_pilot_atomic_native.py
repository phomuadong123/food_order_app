"""Actual private atomic owner pilot create+reserve entry.

Only the existing authenticated event POST can enter. No generic whitelist,
no provider, no role/session/flag mutation, no internal commit. Both production
signers and host binding default None until independently provisioned.
"""
import base64
from contextvars import ContextVar
from datetime import datetime,timedelta
from hashlib import sha256
import json
import os
import re
import socket
import stat
import struct
import time

from . import owner_pilot_atomic_contract as policy
from . import owner_pilot_reservation as v1
DOC="VPTUTQ OA Owner Pilot"
HEADER="X-VPTUTQ-Owner-Atomic-Intent"
PATH="/api/method/food_order_app.vptutq_events.api.create_event"
SIGNER_SOCKET_PATH="/run/vptutq-owner-atomic-signer/intent.sock"
SIGNER_PEER_UID=None  # separate independently reviewed signer process, not web worker
SIGNER_PEER_GID=None
_CAP=ContextVar("vptutq_private_atomic_reservation_insert",default=None)
MAX_HEADER=16384
MAX_IPC=65536

class Hold(RuntimeError):pass
def need(v,k):
    if not v:raise Hold(k)
def sha(b):return sha256(b).hexdigest()
def strict_json(raw):
    def pairs(rows):
        out={}
        for k,v in rows:
            if k in out:raise ValueError("duplicate_key")
            out[k]=v
        return out
    def constant(_):raise ValueError("nonfinite")
    return json.loads(raw.decode("utf8"),object_pairs_hook=pairs,parse_constant=constant)
def _now():
    from frappe.utils import now_datetime
    return now_datetime()
def _dt(value):
    from frappe.utils import get_datetime
    return get_datetime(value)
def _owns(fr,lock):
    return fr.db.sql("SELECT IS_USED_LOCK(%s)=CONNECTION_ID()",(lock,))==((1,),)
def _request(fr):
    r=getattr(fr.local,"request",None)
    return r if r is not None and r.method=="POST" and r.path==PATH and not r.args and r.mimetype=="multipart/form-data" else None
def _transport_off(fr):
    c=fr.conf
    return (c.get("vptutq_event_notice_provider_approved") is False and c.get("vptutq_event_notice_transport")=="disabled"
        and c.get("vptutq_conference_notification_transport")=="disabled" and c.get("vptutq_payment_notification_transport")=="disabled"
        and str(c.get("lunch_extensions_notification_transport")or"mock").strip().lower()!="zalo"
        and c.get("vptutq_secure_text_transport")in(None,"disabled"))
def present(request):
    return request is not None and request.headers.get(HEADER) is not None
def _decode_intent(request):
    x=request.headers.get(HEADER)
    need(type(x)is str and 0<len(x)<=MAX_HEADER and re.fullmatch("[A-Za-z0-9_-]+",x,re.ASCII),"atomic_intent_header")
    try:
        raw=base64.b64decode(x+"="*((-len(x))%4),altchars=b"-_",validate=True)
        obj=strict_json(raw)
        need(type(obj)is dict and set(obj)=={"intent","signature"} and policy.canonical(obj)==raw
             and base64.urlsafe_b64encode(raw).decode().rstrip("=")==x,"atomic_intent_shape")
        return obj["intent"],obj["signature"]
    except (ValueError,TypeError,UnicodeError):
        raise Hold("atomic_intent_header")from None

def _current_nonsecret_scope(fr,intent,reserved_at):
    # Request-safe native business membership scope, not a credential/send gate.
    # secure_oa.scope() intentionally remains unavailable in an HTTP request.
    from food_order_app import secure_oa
    from food_order_app.release_policy import production_origin
    from . import follower_membership as member,oa_identity,production_oa as prod,government_reply_contract as g
    c=fr.conf;site=str(getattr(fr.local,"site","")or"");origin=production_origin()
    app=c.get("vptutq_oa_app_id");oa=c.get("vptutq_oa_id");name=c.get("vptutq_oa_credential_name")
    scope=member.account_scope()
    need(_transport_off(fr)and secure_oa.required(c)and c.get("vptutq_oa_secure_enabled")is True
        and c.get("vptutq_oa_follower_sync_approved")is True and c.get("vptutq_oa_follower_sync_transport")=="zalo-v2-government"
        and type(c.get("vptutq_oa_follower_sync_oa_type"))is int and c["vptutq_oa_follower_sync_oa_type"]==4
        and isinstance(app,str)and g.uid(app)==app and isinstance(oa,str)and g.uid(oa)==oa
        and isinstance(name,str)and re.fullmatch("[A-Za-z0-9_-]{1,64}",name,re.ASCII)
        and c.get("vptutq_oa_follower_sync_zalo_config")==name
        and origin=="https://"+site and scope==intent["account_scope"],"atomic_current_scope")
    cfg=prod.Settings(site,origin,name,app,300,oa,g.MODE,"oa.query.show",reserved_at)
    need(oa_identity.follower_scope(cfg)==scope and prod.account_key(cfg)==intent["account_key"]
         and sha(oa.encode())==intent["oa_account_hash"],"atomic_account_binding")
    return cfg

def _locked_owner(fr,intent,now,cfg):
    """Native current exact owner proof, no ordinary route/flag/role change."""
    from food_order_app.conference import access
    from . import follower_membership as member,follower_sync as sync,government_reply_contract as g,owner_pilot_route as route
    profile=access.profile(intent["owner_name"],lock=True)
    need(profile and profile.name==intent["owner_name"],"atomic_owner_map")
    p=fr.db.get_value("Zalo User Map",profile.name,("name","zalo_id","roles","is_active","oa_follower"),as_dict=True,for_update=True)
    need(p and p.name==profile.name and p.zalo_id==profile.zalo_id and p.roles=="Admin"
         and type(p.is_active)is int and p.is_active==1 and type(p.oa_follower)is int and p.oa_follower==0
         and isinstance(p.zalo_id,str)and g.uid(p.zalo_id)==p.zalo_id and sha(p.zalo_id.encode())==intent["app_uid_hash"],"atomic_owner_authority")
    scope=intent["account_scope"]
    rows=fr.db.sql("""SELECT name,observation_key,account_scope,oa_uid,app_uid,state,hold_reason,linked_map
        FROM `tabVPTUTQ OA Follower` WHERE BINARY account_scope=BINARY %s AND BINARY app_uid=BINARY %s LIMIT 2 FOR UPDATE""",
        (scope,p.zalo_id),as_dict=True)
    need(len(rows)==1,"atomic_owner_observation")
    o=rows[0];recipient=o.oa_uid
    need(o.name==intent["observation"]and o.account_scope==scope and o.app_uid==p.zalo_id
         and isinstance(recipient,str)and g.uid(recipient)==recipient and sha(recipient.encode())==intent["oa_uid_hash"]
         and o.state=="Pending"and o.hold_reason=="existing_identity_preserved"and not o.linked_map
         and o.observation_key==member.digest(["oa-follower",scope,recipient]),"atomic_owner_binding")
    ids=tuple(sorted({p.zalo_id,recipient}))
    maps=fr.db.sql("SELECT name,zalo_id FROM `tabZalo User Map` WHERE BINARY zalo_id IN %s FOR UPDATE",(ids,))
    obs=fr.db.sql("SELECT name FROM `tabVPTUTQ OA Follower` WHERE BINARY oa_uid IN %s OR BINARY app_uid IN %s OR BINARY linked_map=BINARY %s FOR UPDATE",(ids,ids,profile.name))
    need(maps==((profile.name,p.zalo_id),)and obs==((o.name,),),"atomic_owner_collision")
    values=fr.db.sql("""SELECT name,observation,sync_run,proof_key,account_scope,oa_uid,app_uid,membership_state,checked_at
        FROM `tabVPTUTQ OA Membership Proof` WHERE BINARY observation=BINARY %s ORDER BY checked_at DESC,name DESC LIMIT 1 FOR UPDATE""",
        (o.name,),as_dict=True)
    need(len(values)==1,"atomic_native_proof")
    z=values[0];expiry=z.checked_at+timedelta(hours=48)if isinstance(z.checked_at,datetime)else None
    need(expiry and z.checked_at<=now<expiry==policy.exact_time(intent["proof_expires"],micros=True)
         and z.membership_state=="Following"and z.observation==o.name and z.account_scope==scope and z.oa_uid==recipient and z.app_uid==p.zalo_id
         and z.proof_key==intent["proof_key"]==member.digest(["oa-membership-proof-v1",scope,z.sync_run,o.name,recipient,p.zalo_id])
         and route.proof_digest(dict(z))==intent["proof_digest"],"atomic_current_native_proof")
    conflicts=fr.db.sql("""SELECT name FROM `tabVPTUTQ OA Membership Proof` WHERE BINARY observation=BINARY %s AND checked_at=%s AND BINARY name<>BINARY %s
        AND (BINARY COALESCE(membership_state,'')<>BINARY 'Following' OR NOT(BINARY account_scope<=>BINARY %s) OR NOT(BINARY oa_uid<=>BINARY %s)
        OR NOT(BINARY app_uid<=>BINARY %s)) LIMIT 1 FOR UPDATE""",(o.name,z.checked_at,z.name,scope,recipient,p.zalo_id))
    need(not conflicts,"atomic_proof_conflict")
    run=fr.db.get_value("VPTUTQ OA Sync Run",z.sync_run,("name","status","trigger","started_at","finished_at","request_count","business_actor","desk_actor"),as_dict=True,for_update=True)
    need(run and run.name==z.sync_run and run.status=="Completed"and run.trigger=="Nightly"
         and not run.business_actor and not run.desk_actor and type(run.request_count)is int and run.request_count>0
         and run.started_at<=z.checked_at<=run.finished_at<=now and sync._run_authorized(run)is True and member.follows(p)is True,
         "atomic_owner_native_following")
    return profile,recipient

def _session_locked(fr,principal,owner,now):
    from food_order_app import dashboard_auth as da
    row=principal.row
    need(principal.user.name==owner and row.zalo_user==owner and row.provider==da.PROVIDER and row.status=="Authenticated"
         and not row.lunch_session and row.vote_expires_at and now<_dt(row.vote_expires_at),"atomic_current_dashboard_session")
    cur=fr.db.get_value("Vote Auth Session",row.name,("name","zalo_user","lunch_session","provider","status","csrf_hash","vote_expires_at"),as_dict=True,for_update=True)
    need(cur and dict(cur)=={k:row.get(k)for k in ("name","zalo_user","lunch_session","provider","status","csrf_hash","vote_expires_at")},"atomic_native_session_changed")
    # No bearer or CSRF value leaves native memory; only projection hash.
    expiry=_dt(cur.vote_expires_at)
    return policy.digest(["owner-atomic-dashboard-session-v1",cur.name,cur.zalo_user,cur.provider,cur.csrf_hash,expiry.isoformat(timespec="microseconds")]),expiry

def _zero(doc):
    from . import government_worker as worker
    return (worker._zero_attempt(doc)and not doc.evaluated_on and not doc.completed_on
         and json.loads(doc.delivery_progress or "{}")=={}and doc.state=="Planned"and type(doc.attempt_count)is int and doc.attempt_count==0)

def _project_objects(fr,event_id,owner,recipient,cfg,intent,reserved,now,*,creation=False,phase="Reserved",zero_refs=None):
    """Actual locked native event+meal+file+two notices; no business mutation."""
    from . import api as a,event_service as events,event_notifications as n,government_worker as worker,government_bindings as b,government_reply_contract as g,domain as d
    from food_order_app.conference import api as native
    ev=events._event(event_id,lock=True)
    need(ev and ev.name==event_id and ev.creator_zalo==owner.name
         and ev.creation_key==d.digest(["event-create-v1",owner.name,intent["request_id"]])
         and d.can_respond(events._deadline(ev),_dt(ev.ends_on),now),"atomic_event_projection")
    guest=fr.db.sql("SELECT name,zalo_user,is_current FROM `tabVPTUTQ Event Guest` WHERE BINARY event=BINARY %s ORDER BY name LIMIT 2 FOR UPDATE",(ev.name,),as_dict=True)
    need(len(guest)==1 and guest[0].zalo_user==owner.name and int(guest[0].is_current)==1,"atomic_one_event_guest")
    notices=fr.db.sql("SELECT name,kind,purpose,milestone,recipient_zalo FROM `tabVPTUTQ Event Notice` WHERE BINARY event=BINARY %s ORDER BY name LIMIT 3 FOR UPDATE",(ev.name,),as_dict=True)
    guests=[x for x in notices if x.kind=="Guest"and x.purpose=="Invitation"and x.milestone=="creation"and x.recipient_zalo==owner.name]
    recaps=[x for x in notices if x.kind=="Creator"and x.purpose=="Recap"and x.recipient_zalo==owner.name]
    need(len(notices)==2 and len(guests)==len(recaps)==1,"atomic_exact_event_notice_roster")
    en=fr.get_doc(a.NOTICE,guests[0].name,for_update=True)
    recap=fr.get_doc(a.NOTICE,recaps[0].name,for_update=True)
    def allowed(doc):
        if _zero(doc):return True
        # Only a separately verified current signed primary may preflight an
        # already consumed child. This predicate authorizes no retry.
        progress=json.loads(doc.delivery_progress or "{}")
        return (phase=="Dispatching" and not creation and doc.state in ("Sending","Sent","Needs review","Failed")
            and type(doc.attempt_count)is int and doc.attempt_count==1 and not doc.retry_requested_on
            and type(progress)is dict and progress.get("account_key")==intent["account_key"]and v1.hx(progress.get("fingerprint")))
    need(en.invitation==guest[0].name and not recap.invitation and allowed(en)and worker._zero_attempt(recap)
         and (not creation or _zero(recap)),"atomic_event_notice_unattempted")
    links=fr.db.sql("SELECT name FROM `tabVPTUTQ Event Meal` WHERE BINARY event=BINARY %s ORDER BY name LIMIT 2 FOR UPDATE",(ev.name,),as_dict=True)
    need(len(links)==1,"atomic_one_linked_meal")
    link=fr.get_doc(a.EVENT_MEAL,links[0].name,for_update=True);conf=native._conference(link.conference,True)
    need(link.event==ev.name and conf.name==link.conference and not link.ended_on and now<_dt(link.meal_ends_on)
         and _dt(conf.deadline)<=_dt(link.meal_ends_on)and native._state(conf,now)in(native.OPEN,native.SCHEDULED),"atomic_native_meal_scope")
    mns=fr.db.sql("SELECT name,recipient_zalo FROM `tabVPTUTQ Meal Notice` WHERE BINARY event_meal=BINARY %s ORDER BY name LIMIT 2 FOR UPDATE",(link.name,),as_dict=True)
    need(len(mns)==1 and mns[0].recipient_zalo==owner.name,"atomic_one_meal_notice")
    mn=fr.get_doc(n.MEAL_NOTICE,mns[0].name,for_update=True)
    need(mn.event_meal==link.name and mn.recipient_zalo==owner.name and allowed(mn),"atomic_meal_notice_unattempted")
    ei=worker._event_invite(en,ev,owner);mi,meal=worker._meal_invite(mn,conf,owner)
    need(ei.name==guest[0].name and mi.name==mn.invitation,"atomic_invitation_binding")
    es,ea=b.event_scope(account=intent["account_key"],recipient=recipient,profile=owner,notice_key=en.notice_key,event=ev,invite=ei)
    ms,ma=b.meal_scope(account=intent["account_key"],recipient=recipient,profile=owner,notice_key=mn.notice_key,conf=conf,invite=mi,meal=meal,event=ev.name)
    b.unique_event_request(owner,ev,now);b.unique_meal_request(owner,conf,meal,conf.conference_name,now)
    stored=n._file(ev)
    need(stored and g.valid_file(*stored)and len(stored[1])==intent["file_bytes"]and sha(stored[1])==intent["file_sha"]
         and sha(stored[0].encode("utf8"))==intent["file_name_sha"],"atomic_private_file_content")
    f=fr.get_doc("File",ev.invitation_file,for_update=True)
    need(f.name==ev.invitation_file and f.attached_to_doctype==a.EVENT and f.attached_to_name==ev.name and f.is_private
         and f.file_name==stored[0],"atomic_private_file_binding")
    actual=d.exact_attachment_bytes(f.get_content(),f.get("file_size"),intent["file_sha"])
    need(actual is not None and actual==stored[1] and len(actual)==intent["file_bytes"],"atomic_private_file_exact_bytes")
    children={}
    for tag,doc,scope,activation,purpose,obj,inv,child,title,table in (
        ("event",en,es,ea,en.purpose,ev.name,ei.name,None,ev.title,a.NOTICE),
        ("meal",mn,ms,ma,"Meal reminder",conf.name,mi.name,meal.name,conf.conference_name,n.MEAL_NOTICE)):
        texts=g.request_texts(title,meal=tag=="meal")
        cutoff=_dt(scope["cutoff"])
        need(len(texts)==1 and cutoff.microsecond==0 and scope["recipient_hash"]==intent["oa_uid_hash"]
             and scope["actor_zalo"]==owner.name and scope["account_key"]==intent["account_key"],"atomic_native_child_scope")
        children[tag]={"notice_ref":[table,doc.name],"notice_key":scope["notice_key"],"object_id":obj,"invitation_id":inv,
          "response_epoch":scope["response_epoch"],"purpose_key":b.purpose_key(scope,purpose),"cutoff":cutoff.isoformat(timespec="seconds"),
          "child_id":child,"activation":activation.isoformat(timespec="microseconds"),"due":_dt(doc.due_on).isoformat(timespec="microseconds"),
          "request_text_sha":sha(texts[0].encode("utf8"))}
    if zero_refs is not None:
        for table,doc in ((a.NOTICE,en),(n.MEAL_NOTICE,mn)):
            if _zero(doc):zero_refs.append((table,doc.name))
    ec=_dt(ev.creation);en_creation=_dt(en.creation);mn_creation=_dt(mn.creation)
    need(reserved<=ec==_dt(en.due_on)<=ea<=en_creation<=now and reserved<=ma<=mn_creation<=now,"atomic_creation_due_provenance")
    return {**children,"event_creation":ec.isoformat(timespec="microseconds"),"event_notice_creation":en_creation.isoformat(timespec="microseconds"),
       "meal_notice_creation":mn_creation.isoformat(timespec="microseconds"),
       "actual_notice_counts":{"event_guest_reserved":1,"event_creator_ordinary":1,"meal_reserved":1}}

def _remaining(sock,deadline):
    left=deadline-time.monotonic()
    need(left>0,"atomic_signer_absolute_deadline")
    sock.settimeout(left)
def _recv_exact(sock,n,deadline):
    out=bytearray()
    while len(out)<n:
        _remaining(sock,deadline)
        part=sock.recv(n-len(out))
        if not part:raise Hold("atomic_signer_short_response")
        out.extend(part)
    return bytes(out)
def _signer_ready():
    # No socket connection pre-create. Check custody and private socket path
    # before any native business mutation; the actual peer is checked again
    # immediately before requesting the one post-create signature.
    try:
        if (type(SIGNER_PEER_UID)is not int or type(SIGNER_PEER_GID)is not int
                or SIGNER_PEER_UID==os.getuid() or not os.path.isabs(SIGNER_SOCKET_PATH)):return False
        parent=os.path.dirname(SIGNER_SOCKET_PATH);ps=os.lstat(parent);st=os.lstat(SIGNER_SOCKET_PATH)
        return (stat.S_ISDIR(ps.st_mode)and not stat.S_ISLNK(ps.st_mode)and stat.S_ISSOCK(st.st_mode)
                and not (ps.st_mode&0o002) and not (st.st_mode&0o002))
    except (OSError,AttributeError):return False

def _sign_post(intent,pre_sig,witness,manifest):
    """Distinct trusted local peer; product contains no signing private key."""
    need(_signer_ready(),"atomic_post_signer_custody")
    path=SIGNER_SOCKET_PATH
    try:
        msg={"schema":"vptutq-owner-atomic-post-signature-request-v1","intent":intent,"intent_signature":pre_sig,
             "witness":witness,"manifest":manifest,"host_contract_sha":policy.HOST_CONTRACT_SHA}
        raw=policy.canonical(msg);need(len(raw)<=MAX_IPC,"atomic_signer_request_bound")
        deadline=time.monotonic()+3.0
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)as sock:
            _remaining(sock,deadline);sock.connect(path)
            _,uid,gid=struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize("3i")))
            need((uid,gid)==(SIGNER_PEER_UID,SIGNER_PEER_GID),"atomic_signer_peer")
            _remaining(sock,deadline);sock.sendall(struct.pack("!I",len(raw))+raw)
            size=struct.unpack("!I",_recv_exact(sock,4,deadline))[0];need(0<size<=MAX_IPC,"atomic_signer_response_bound")
            reply_raw=_recv_exact(sock,size,deadline);reply=strict_json(reply_raw)
            need(time.monotonic()<=deadline,"atomic_signer_absolute_deadline")
        need(type(reply)is dict and set(reply)=={"schema","request_sha","intent_sha","witness_sha","manifest_sha","signature"}
             and policy.canonical(reply)==reply_raw and reply["schema"]=="vptutq-owner-atomic-post-signature-response-v1"
             and reply["request_sha"]==sha(raw)and reply["intent_sha"]==policy.digest(intent)
             and reply["witness_sha"]==policy.digest(witness)and reply["manifest_sha"]==policy.digest(manifest)
             and policy.signature(reply["signature"]),"atomic_signer_response_exact")
        return reply["signature"]
    except (OSError,ValueError,TypeError,UnicodeError,struct.error):
        raise Hold("atomic_signer_unavailable")from None

def _reservation_values(e,r):
    digest=policy.digest(e);pre=policy.INTENT_SIGNER_PUBLIC_KEY_HEX;post=policy.POST_CREATE_SIGNER_PUBLIC_KEY_HEX
    return {"pilot_key":r["pilot_key"],"plan_sha":r["plan_sha"],"actor_zalo":r["owner_name"],"state":"Reserved",
        "reservation_manifest":policy.canonical(e).decode("utf8"),"reservation_signature":e["post_signature"],"reservation_digest":digest,
        "reservation_verifier_pub":post,"reservation_verifier_digest":policy.digest(["owner-atomic-reservation-verifier-v2",pre,post,digest,e["intent_signature"],e["post_signature"]]),
        "reserved_at":policy.exact_time(r["reserved_at"]),"reserved_until":policy.exact_time(r["valid_until"]),"valid_until":policy.exact_time(r["valid_until"])}
EMPTY_PRIMARY=("primary_manifest","primary_signature","primary_digest","primary_verifier_pub","primary_verifier_digest","claim_hash","claimed_on","dispatch_receipt_sha","receive_manifest","receive_signature","receive_digest","receive_until","receive_receipt_sha")
def consume_atomic_reservation(fr,doc,now):
    """Native controller capability only, one exact insert in current POST tx."""
    cap=_CAP.get()
    if cap is None or cap["used"] or _request(fr)is not cap["request"] or not _transport_off(fr)or not _owns(fr,cap["lock"]):return False
    e=cap["envelope"];r=policy.validate_durable(e,now)
    if r is None:return False
    actual={k:doc.get(k)for k in cap["values"]}
    for k in ("reserved_at","reserved_until","valid_until"):
        if actual[k]is not None:actual[k]=_dt(actual[k])
    if actual!=cap["values"]or actual!=_reservation_values(e,r)or any(doc.get(k)for k in EMPTY_PRIMARY):return False
    _CAP.set({**cap,"used":True});return True

def create_from_request():
    """Actual authenticated native create and reserve, one framework-owned tx."""
    import frappe as fr
    from . import event_service as events,api as a,domain as d,identity
    request=_request(fr)
    acquired=False;token=None;lock=None;released=False
    def release():
        nonlocal released
        if acquired and not released:
            released=True
            try:fr.db.sql("SELECT RELEASE_LOCK(%s)",(lock,))
            except Exception:pass
    try:
        need(request is not None and _transport_off(fr),"atomic_native_request")
        intent,pre_sig=_decode_intent(request)
        now=_now();need(policy.signed_intent_preflight(intent,pre_sig,now),"atomic_signed_intent")
        need(_signer_ready(),"atomic_post_signer_custody")
        need(_CAP.get()is None and callable(getattr(fr.db.after_commit,"add",None))and callable(getattr(fr.db.after_rollback,"add",None)),"atomic_transaction_hooks")
        lock="vptutq-owner-pilot:"+intent["account_key"][:40]
        need(fr.db.sql("SELECT GET_LOCK(%s,0)",(lock,))==((1,),),"atomic_account_lock")
        acquired=True;need(_owns(fr,lock),"atomic_account_lock")
        # Same authenticated native multipart form, origin/CSRF/map+session locks.
        user,body,file,principal=events.create_form(return_principal=True)
        now=_now()
        need(user.name==intent["owner_name"]and policy.verify_intent(intent,body,file,pre_sig,policy.INTENT_SIGNER_PUBLIC_KEY_HEX,now),"atomic_intent_payload")
        reserved=now.replace(microsecond=0)
        cfg=_current_nonsecret_scope(fr,intent,reserved)
        profile,recipient=_locked_owner(fr,intent,now,cfg)
        session_hash,session_expiry=_session_locked(fr,principal,profile.name,now)
        prior=fr.db.get_value(a.EVENT,{"creation_key":d.digest(["event-create-v1",profile.name,intent["request_id"]])},"name",for_update=True)
        need(not prior,"atomic_request_replay")
        active=fr.db.sql("SELECT name FROM `tabVPTUTQ OA Owner Pilot` WHERE state IN ('Dispatching','Receiving') OR (state IN ('Reserved','Prepared','Awaiting response') AND reserved_until>%s) LIMIT 2 FOR UPDATE",(now,))
        need(not active and not fr.db.exists(DOC,{"pilot_key":intent["pilot_key"]})and not fr.db.exists(DOC,{"plan_sha":policy.digest(intent)}),"atomic_one_pilot_no_replay")
        # Exactly once: ordinary event+meal+audit+private File native body.
        result=events._create_event_body(user,body,file)
        need(type(result)is dict and result.get("repeated")is False and result.get("guest_count")==1 and result.get("notice_count")==2
             and result.get("meal_count")==1 and result.get("sent_count")==0,"atomic_native_create_once")
        now=_now()
        projection=_project_objects(fr,result["id"],profile,recipient,cfg,intent,reserved,now,creation=True)
        witness={"schema":"vptutq-owner-atomic-locked-native-witness-v1","common":{k:intent[k]for k in policy.COMMON},
            **{k:intent[k]for k in ("request_id","body_sha","file_sha","file_name_sha","file_bytes","proof_expires","official_expires","approval_expires")},
            "auth_session_sha":session_hash,"auth_session_expires":session_expiry.isoformat(timespec="microseconds"),
            "host_contract_sha":policy.HOST_CONTRACT_SHA,"reserved_at":reserved.isoformat(timespec="seconds"),**projection}
        r=policy.build_post(intent,pre_sig,witness)
        need(policy.validate_bound_manifest(intent,pre_sig,r,witness,body,file,now)and _owns(fr,lock),"atomic_exact_native_witness")
        post_sig=_sign_post(intent,pre_sig,witness,r)
        now=_now()
        need(policy.verify_pair(intent,body,file,pre_sig,policy.INTENT_SIGNER_PUBLIC_KEY_HEX,r,witness,post_sig,policy.POST_CREATE_SIGNER_PUBLIC_KEY_HEX,now),"atomic_two_signatures")
        # Signer round-trip cannot extend the actual native session/proof/owner.
        need(_owns(fr,lock)and _current_nonsecret_scope(fr,intent,reserved)==cfg and _session_locked(fr,principal,profile.name,now)==(session_hash,session_expiry),"atomic_current_auth_and_lock")
        p2,uid2=_locked_owner(fr,intent,now,cfg)
        need(p2.name==profile.name and uid2==recipient and _project_objects(fr,result["id"],p2,recipient,cfg,intent,reserved,now,creation=True)==projection,"atomic_native_projection_changed")
        e=policy.envelope(intent,pre_sig,witness,r,post_sig)
        need(policy.validate_durable(e,now)==r,"atomic_durable_envelope")
        values=_reservation_values(e,r)
        need(not fr.db.exists(DOC,{"reservation_digest":values["reservation_digest"]}),"atomic_duplicate_reservation")
        token=_CAP.set({"used":False,"request":request,"lock":lock,"envelope":e,"values":values})
        doc=fr.get_doc({"doctype":DOC,**values}).insert(ignore_permissions=True)
        need(_CAP.get()["used"]is True and _owns(fr,lock)and policy.validate_durable(e,_now())==r,"atomic_capability_consumed")
        # Same transaction locked readback, not a claim of committed delivery.
        stored=fr.db.get_value(DOC,doc.name,tuple(values),as_dict=True,for_update=True)
        need(stored and dict(stored)==values,"atomic_uncommitted_reservation_readback")
        # Native File callback was registered by original body; add release
        # afterwards so ROLLBACK releases lock only after attachment cleanup.
        fr.db.after_commit.add(release);fr.db.after_rollback.add(release)
        return {**result,"atomic_reservation_prepared":True,"committed_readback_required":True,"reservation_digest":values["reservation_digest"]}
    except BaseException:
        # Native rollback hooks remove newly materialized private File only;
        # no compensating deletes/retries, no internal commit.
        if acquired:
            try:fr.db.rollback()
            finally:release()
        raise
    finally:
        if token is not None:_CAP.reset(token)

def active_reserved_refs(fr,now,*,only_ref=None):
    """Atomic v2 scheduler-only skip; None means no v2, not a V1 change."""
    from . import owner_pilot_reservation_native as native,government_reply_contract as g,event_notifications as notices
    if not native.private(fr):return None
    fields=tuple(sorted({"name","state","reservation_manifest","reservation_signature","reservation_digest","reserved_until","reserved_at",
        "pilot_key","plan_sha","actor_zalo","valid_until","reservation_verifier_pub","reservation_verifier_digest"}|set(EMPTY_PRIMARY)))
    rows=fr.db.sql("SELECT "+",".join("`"+k+"`"for k in fields)+" FROM `tabVPTUTQ OA Owner Pilot` WHERE state IN ('Reserved','Prepared','Dispatching') AND reserved_until>%s ORDER BY name LIMIT 2",(now,),as_dict=True)
    if not rows:return None
    candidates=[]
    for row in rows:
        try:e=strict_json(row.reservation_manifest.encode("utf8"))
        except (ValueError,TypeError,AttributeError,UnicodeError):continue
        if type(e)is dict and e.get("schema")==policy.ENVELOPE_SCHEMA:candidates.append((row,e))
    if not candidates:return None  # existing V1 unchanged
    if len(rows)!=1 or len(candidates)!=1:return ()
    row,e=candidates[0];r=policy.validate_durable(e,now)
    if r is None or row.state not in ("Reserved","Prepared","Dispatching"):return ()
    refs=tuple(tuple(r[k]["notice_ref"])for k in ("event","meal"))
    if only_ref is not None and (type(only_ref)is not tuple or only_ref not in refs):return ()
    try:
        from . import owner_pilot_atomic_workflow as workflow
        if not workflow.record_matches(row,r,e,now):return ()
        values=_reservation_values(e,r)
        if any(row.get(k)!=v for k,v in values.items()if k not in ("state","valid_until")):return ()
        if row.state in ("Reserved","Prepared"):
            if any(row.get(k)for k in EMPTY_PRIMARY)or row.valid_until!=row.reserved_until:return ()
        else:
            if not native._dispatch_claim_valid(row,r,now):return ()
            from . import owner_pilot_native_entry as entry,owner_pilot_scheduler_public_permit as permit
            primary=strict_json(row.primary_manifest.encode("utf8"))
            verifier=permit.primary_fields_from_verified_signer(primary,row.primary_signature,now,entry)
            if any(row.get(k)!=v for k,v in verifier.items()):return ()
        # Independently verify exact current children. In Dispatching, return
        # only the unconsumed zero-attempt refs; never retry a consumed child.
        pending=workflow.preflight(fr,r,e,row.state,now,dispatch_record=row if row.state=="Dispatching"else None)
        if not pending:return ()
        current=fr.db.get_value(DOC,row.name,fields,as_dict=True,for_update=True)
        if not current or dict(current)!=dict(row)or policy.validate_durable(e,_now())!=r:return ()
        return pending
    except (Hold,ValueError,TypeError,KeyError,AttributeError,g.Hold,notices.Hold,RuntimeError):return ()

