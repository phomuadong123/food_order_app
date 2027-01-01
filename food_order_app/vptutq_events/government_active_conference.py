"""Standalone native conference active meal2 per selected actual meal child.
Existing authorized conference queue, no new HTTP/provider route or fake event.
"""
import json
from contextvars import ContextVar
from datetime import datetime
import frappe
from frappe.utils import get_datetime,now_datetime
from food_order_app import secure_oa
from food_order_app.conference import api,access,notifications as notify
from . import api as a,domain as d,government_reply_contract as g,government_bindings as b,production_oa as prod
from . import government_active_event_policy as policy,government_active_recipient as recipients,government_active_event_wire as wire
from . import owner_pilot_active_contract as contract
CLAIM_ACTION="OA ghi nhận lượt gửi"
RESULT_ACTION="OA ghi nhận kết quả gửi"
ACCEPTED="OA đã tiếp nhận"
_AUDIT_CAP=ContextVar("vptutq_private_standalone_active_audit",default=None)
AUDIT_ACTIONS=(CLAIM_ACTION,RESULT_ACTION)
def need(v,k):
    if not v:raise g.Hold(k)
def consume_audit_insert(doc):
    cap=_AUDIT_CAP.get()
    if cap is None or cap["used"] or getattr(frappe.local,"request",None)is not None or not policy.owns(frappe,cap["lock"]):return False
    try:
        details=json.loads(doc.details)
        if type(details)is not dict:return False
        details.pop("_actor_name_source",None)  # only native api._event derived witness
        if (doc.conference,doc.invitation,doc.recipient_zalo_user,doc.action)!=(cap["conference"],cap["invitation"],cap["recipient"],cap["action"]) or details!=cap["details"]:return False
        _AUDIT_CAP.set(dict(cap,used=True));return True
    except (TypeError,ValueError,AttributeError):return False
def _append_audit(conf,action,details,invite,user):
    lock=policy.account_lock(details.get("account_key"))
    need(action in AUDIT_ACTIONS and _AUDIT_CAP.get()is None and getattr(frappe.local,"request",None)is None and policy.owns(frappe,lock),"active_conference_private_audit")
    if action==CLAIM_ACTION:
        settings=prod.approved_settings();need(settings and settings.transport==policy.MODE and prod.account_key(settings)==details["account_key"],"active_conference_claim_policy")
    else:
        claim=frappe.db.get_value(api.EVENT,details.get("claim_log"),("action","conference","invitation","recipient_zalo_user","details"),as_dict=True,for_update=True)
        prior=json.loads(claim.details)if claim else {}
        need(claim and claim.action==CLAIM_ACTION and (claim.conference,claim.invitation,claim.recipient_zalo_user)==(conf.name,invite,user)
             and all(prior.get(k)==details.get(k)for k in ("notice_event","child","account_key")),"active_conference_result_original_claim")
    cap={"conference":conf.name,"invitation":invite,"recipient":user,"action":action,"details":details,"used":False,"lock":lock}
    token=_AUDIT_CAP.set(cap)
    try:
        doc=api._event(conf,action,details,invite,recipient_zalo_user=user)
        need(_AUDIT_CAP.get()["used"],"active_conference_immutable_audit_insert")
        return doc
    finally:_AUDIT_CAP.reset(token)

def queue(conf,user,display,invitation,kind):
    # Existing conference dispatch already checked actual manager/selection.
    need(notify.transport_mode()==policy.MODE,"active_conference_not_approved")
    safe={"recipient":display,"kind":kind,"transport":policy.MODE}
    if not invitation or not access.eligible(user):
        api._event(conf,notify.UNLINKED,safe,invitation);return notify.UNLINKED
    invite=api._invitation(conf,invitation)
    if invite.zalo_user!=user.name or frappe.db.exists(a.EVENT_MEAL,{"conference":conf.name})or not 1<=len(conf.meals)<=20:
        api._event(conf,notify.DELIVERY_FAILED,safe|{"delivery":{"state":"held","reason":"active_conference_scope","attempted":False}},invitation)
        return notify.DELIVERY_FAILED
    prior=frappe.get_all(api.EVENT,filters={"conference":conf.name,"invitation":invitation,"recipient_zalo_user":user.name},
        fields=["action","details"],order_by="creation desc",limit_page_length=101)
    if len(prior)>100:return notify.DELIVERY_FAILED
    for row in prior:
        try:previous=json.loads(row.details or "{}")
        except ValueError:return notify.DELIVERY_FAILED
        if previous.get("transport")==policy.MODE and row.action in notify.delivery_counts():return row.action
    steps=[{"child":m.name,"date":str(m.meal_date),"period":m.meal_period,"venue":m.venue or "","state":"planned"}for m in conf.meals]
    info=safe|{"active_steps":steps,"message":"Thông báo đăng ký từng bữa ăn hội nghị","delivery":{"state":"held","reason":"active_conference_pending","attempted":False}}
    row=api._event(conf,notify.QUEUED,info,invitation,recipient_zalo_user=user.name)
    frappe.enqueue("food_order_app.conference.notifications.deliver_queued_notification",queue="short",enqueue_after_commit=True,event=row.name)
    return notify.QUEUED
def _locked(event,settings,state):
    hint=frappe.db.get_value(api.EVENT,event,("conference","invitation","recipient_zalo_user"),as_dict=True)
    frappe.db.rollback()
    need(hint and hint.invitation and prod.approved_settings()==settings,"active_conference_hint")
    user=access.profile(hint.recipient_zalo_user,lock=True);uid=recipients.resolve(frappe,settings,user,now_datetime())
    need(uid,"active_conference_current_following")
    conf=api._conference(hint.conference,True);invite=api._invitation(conf,hint.invitation)
    row=frappe.db.get_value(api.EVENT,event,("name","conference","invitation","recipient_zalo_user","action","details","creation"),as_dict=True,for_update=True)
    need(row and row.action==state and row.conference==conf.name and row.invitation==invite.name and row.recipient_zalo_user==user.name
         and invite.zalo_user==user.name and row.creation>=settings.government_cutover and api._state(conf)in(api.OPEN,api.SCHEDULED)
         and now_datetime()<get_datetime(conf.deadline)and not frappe.db.exists(a.EVENT_MEAL,{"conference":conf.name}),"active_conference_native_scope")
    info=json.loads(row.details or "{}");steps=info.get("active_steps")
    need(info.get("transport")==policy.MODE and type(steps)is list and len(steps)==len(conf.meals)and len({x["child"]for x in steps})==len(steps),"active_conference_exact_roster")
    for m in conf.meals:
        item=next((x for x in steps if x["child"]==m.name),None)
        need(item and item["date"]==str(m.meal_date)and item["period"]==m.meal_period and item["venue"]==(m.venue or ""),"active_conference_child_changed")
    return row,info,conf,invite,user,uid
def _scope(event,child,ctx,settings):
    row,info,conf,invite,user,uid=ctx
    matches=[m for m in conf.meals if m.name==child];need(len(matches)==1,"active_conference_child")
    meal=matches[0];key=d.digest(["active-conference-child-v1",event,child])
    scope,_=b.meal_scope(account=prod.account_key(settings),recipient=uid,profile=user,notice_key=key,conf=conf,invite=invite,meal=meal)
    reference,hashes=b.ensure_bindings(scope,now_datetime())
    msg=g.redacted_message(g.render_text(title=conf.conference_name,start=None,end=None,cutoff=get_datetime(conf.deadline),
        real_name=user.get("real_name")or "",venue=meal.venue or conf.venue,link=settings.origin+access.auth_path(conf.name),
        reference=reference,mode="meal",meal_label=f"{meal.meal_period} {get_datetime(meal.meal_date):%d/%m/%Y}",pilot_test=False),hashes,mode="oa.query.show",kind="meal")
    fingerprint=d.digest(["active-conference-v1",event,child,[str(scope.get(k)or "")for k in b.SCOPE_FIELDS],msg])
    return scope,hashes,msg,fingerprint
def _step(ctx,child):return next(x for x in ctx[1]["active_steps"]if x["child"]==child)
def _claim(event,child,settings):
    ctx=_locked(event,settings,notify.SENDING);row,info,conf,invite,user,uid=ctx;step=_step(ctx,child)
    need(step["state"]=="planned","active_conference_no_replay")
    scope,hashes,msg,fp=_scope(event,child,ctx,settings)
    details={"transport":policy.MODE,"notice_event":event,"child":child,"scope_sha":fp,"scope_digest":d.digest([str(scope.get(k)or "")for k in b.SCOPE_FIELDS]),
        "account_key":scope["account_key"],"recipient_hash":scope["recipient_hash"],"notice_key":scope["notice_key"],"actor_zalo":user.name,
        "message":msg,"binding_hashes":list(hashes.values())}
    details["claim_basis"]=d.digest(details)
    log=_append_audit(conf,CLAIM_ACTION,details,invite.name,user.name)
    step.update(state="claimed",claim_log=log.name,fingerprint=fp)
    frappe.db.set_value(api.EVENT,event,"details",d.canonical(info));frappe.db.commit()
    return scope,hashes,msg,fp,uid
def _current(event,child,settings,fp,secret):
    try:
        ctx=_locked(event,settings,notify.SENDING);step=_step(ctx,child);scope,hashes,msg,current=_scope(event,child,ctx,settings)
        claim=frappe.db.get_value(api.EVENT,step.get("claim_log"),("action","conference","invitation","recipient_zalo_user","details"),as_dict=True)
        det=json.loads(claim.details)if claim else {}
        return bool(step["state"]=="claimed"and step["fingerprint"]==fp==current and claim and claim.action==CLAIM_ACTION and claim.conference==ctx[2].name
            and claim.invitation==ctx[3].name and claim.recipient_zalo_user==ctx[4].name and det.get("scope_sha")==fp and det.get("notice_event")==event and det.get("child")==child
            and det.get("claim_basis")==d.digest({k:v for k,v in det.items()if k not in ("claim_basis","_actor_name_source")})
            and det.get("scope_digest")==d.digest([str(scope.get(k)or "")for k in b.SCOPE_FIELDS])and det.get("binding_hashes")==list(hashes.values())
            and det.get("account_key")==scope["account_key"]and det.get("recipient_hash")==scope["recipient_hash"]and det.get("notice_key")==scope["notice_key"]
            and policy.owns(frappe,policy.account_lock(prod.account_key(settings)))and secure_oa.access_token(frappe,settings)==secret)
    except Exception:return False
    finally:frappe.db.rollback()
RECEIPT_FIELDS={"mode","notice_event","child","phase","state","reason","fee_alert","account_key","recipient_hash","actor_zalo","notice_key","scope_digest",
    "attempted_epoch_ms","observed_epoch_ms","observed_on","provider_message_hash","quota_before","quota_after","fee_accounting_verified","binding_hashes","claim_log","result_log"}
def _verify_receipt(binding,scope,r,*,accepted_only=True):
    try:
        if (type(r)is not dict or set(r)!=RECEIPT_FIELDS or r["mode"]!=policy.MODE or r["child"]!=scope["conference_meal"]or r["phase"]!="meal_reminder"
            or r["account_key"]!=scope["account_key"]or r["recipient_hash"]!=scope["recipient_hash"]or r["actor_zalo"]!=scope["actor_zalo"]or r["notice_key"]!=scope["notice_key"]
            or r["scope_digest"]!=d.digest([str(scope.get(k)or "")for k in b.SCOPE_FIELDS])or r["state"]not in ("accepted","rejected","held","unknown")
            or type(r["fee_alert"])is not bool or r["fee_accounting_verified"]is not False or type(r["binding_hashes"])is not list or len(r["binding_hashes"])!=2
            or len(set(r["binding_hashes"]))!=2 or not all(isinstance(x,str)and g.HEX.fullmatch(x)for x in r["binding_hashes"])
            or not isinstance(r["reason"],str)or not r["reason"].startswith("active_")or r["fee_alert"]!=("fee_marker"in r["reason"])
            or not isinstance(r["observed_on"],str)or datetime.fromisoformat(r["observed_on"]).tzinfo is not None
            or not isinstance(r["claim_log"],str)or not isinstance(r["result_log"],str)or r["claim_log"]==r["result_log"]):return False
        if accepted_only and (r["state"]!="accepted"or r["fee_alert"]is not False):return False
        if r["state"]!="held":
            q=r["quota_before"]
            if not g.epoch(r["attempted_epoch_ms"])or type(q)is not list or len(q)!=2 or any(type(x)is not int for x in q)or not 1<=q[0]<=q[1]:return False
        elif r["attempted_epoch_ms"]is not None:return False
        q=r["quota_after"]
        if q is not None and (type(q)is not list or len(q)!=2 or any(type(x)is not int for x in q)or not 0<=q[0]<=q[1]):return False
        if r["observed_epoch_ms"] is not None and (not g.epoch(r["observed_epoch_ms"])or r["attempted_epoch_ms"]is not None and r["observed_epoch_ms"]<r["attempted_epoch_ms"]):return False
        if r["provider_message_hash"]is not None and not g.HEX.fullmatch(r["provider_message_hash"]):return False
        if binding is not None and (binding.token_hash not in r["binding_hashes"]or d.digest(r)!=binding.active_receipt_sha or str(r["attempted_epoch_ms"])!=binding.active_attempted_epoch_ms):return False
        result=frappe.db.get_value(api.EVENT,r["result_log"],("conference","invitation","recipient_zalo_user","action","details"),as_dict=True,for_update=True)
        claim=frappe.db.get_value(api.EVENT,r["claim_log"],("conference","invitation","recipient_zalo_user","action","details"),as_dict=True,for_update=True)
        if not result or not claim or result.action!=RESULT_ACTION or claim.action!=CLAIM_ACTION:return False
        for obj in (result,claim):
            if (obj.conference,obj.invitation,obj.recipient_zalo_user)!=(scope["conference"],scope["conference_invitation"],scope["actor_zalo"]):return False
        rd=json.loads(result.details);cd=json.loads(claim.details)
        if (rd.get("receipt_basis")!=d.digest({k:v for k,v in r.items()if k!="result_log"})or rd.get("claim_log")!=r["claim_log"]or rd.get("state")!=r["state"]
            or rd.get("reason")!=r["reason"]or cd.get("claim_basis")!=d.digest({k:v for k,v in cd.items()if k not in ("claim_basis","_actor_name_source")})
            or cd.get("binding_hashes")!=r["binding_hashes"]or cd.get("scope_digest")!=r["scope_digest"]):return False
        if any(x.get("notice_event")!=r["notice_event"]or x.get("child")!=r["child"]for x in (rd,cd)):return False
        return all(cd.get(k)==r[k]for k in ("account_key","recipient_hash","notice_key","actor_zalo"))
    except (ValueError,TypeError,KeyError,AttributeError):return False
def _original_claim(event,child,scope,fp):
    # No current delivery grant from this fallback. Only record known result on
    # original exact claimed queue if current scope/eligibility changed.
    hint=frappe.db.get_value(api.EVENT,event,("conference","invitation","recipient_zalo_user"),as_dict=True)
    frappe.db.rollback()
    need(hint and (hint.conference,hint.invitation,hint.recipient_zalo_user)==(scope["conference"],scope["conference_invitation"],scope["actor_zalo"]),"active_conference_original_hint")
    # Same normal native lock order even if membership/response changed:
    # actor map first (read-only, no new eligibility grant), parent/invite,
    # then exact original queue row. Never invert with current edit/callback.
    access.profile(hint.recipient_zalo_user,lock=True)
    conf=api._conference(hint.conference,True);invite=api._invitation(conf,hint.invitation)
    row=frappe.db.get_value(api.EVENT,event,("name","conference","invitation","recipient_zalo_user","action","details"),as_dict=True,for_update=True)
    need(row and row.action==notify.SENDING and (row.conference,row.invitation,row.recipient_zalo_user)==(hint.conference,hint.invitation,hint.recipient_zalo_user)
         and invite.zalo_user==hint.recipient_zalo_user,"active_conference_original_claim")
    info=json.loads(row.details or "{}");items=[x for x in info.get("active_steps",[])if x.get("child")==child]
    need(info.get("transport")==policy.MODE and len(items)==1 and items[0]["state"]=="claimed"and items[0]["fingerprint"]==fp,"active_conference_original_step")
    return row,info,conf,invite,items[0]
def _result(event,child,settings,scope,hashes,fp,ack,stamp,observed,before,after):
    try:
        ctx=_locked(event,settings,notify.SENDING);row,info,conf,invite,user,uid=ctx;step=_step(ctx,child);actual,mapping,msg,current=_scope(event,child,ctx,settings)
        need(step["state"]=="claimed"and step["fingerprint"]==fp==current and b._same_scope(scope,actual)and mapping==hashes,"active_conference_result_CAS")
        current_ok=True
    except (g.Hold,ValueError,TypeError,KeyError,AttributeError):
        frappe.db.rollback();row,info,conf,invite,step=_original_claim(event,child,scope,fp);current_ok=False
    actor=scope["actor_zalo"]
    receipt={"mode":policy.MODE,"notice_event":event,"child":child,"phase":"meal_reminder","state":ack.state,"reason":ack.reason,"fee_alert":ack.fee_alert,
      "account_key":scope["account_key"],"recipient_hash":scope["recipient_hash"],"actor_zalo":actor,"notice_key":scope["notice_key"],"scope_digest":d.digest([str(scope.get(k)or "")for k in b.SCOPE_FIELDS]),
      "attempted_epoch_ms":stamp,"observed_epoch_ms":observed,"observed_on":now_datetime().isoformat(timespec="microseconds"),"provider_message_hash":g.digest(ack.message_id)if ack.message_id else None,
      "quota_before":list(before)if before else None,"quota_after":list(after)if after else None,"fee_accounting_verified":False,"binding_hashes":list(hashes.values()),"claim_log":step["claim_log"]}
    details={"transport":policy.MODE,"notice_event":event,"child":child,"account_key":scope["account_key"],"receipt_basis":d.digest(receipt),"claim_log":receipt["claim_log"],"state":ack.state,"reason":ack.reason}
    result=_append_audit(conf,RESULT_ACTION,details,invite.name,actor);receipt["result_log"]=result.name
    need(_verify_receipt(None,scope,receipt,accepted_only=False),"active_conference_exact_result_audit")
    if ack.state=="accepted"and not ack.fee_alert and current_ok:b.activate_active(scope,hashes,receipt,result.name,now_datetime())
    step.update(state=ack.state,receipt=receipt)
    if not current_ok:
        info["delivery"]={"state":"partial_accepted_unverified"if ack.state=="accepted"else "unknown","reason":"active_conference_scope_changed_after_wire","attempted":stamp is not None,"verified":False}
        notify._delivery_status(api,row,notify.DELIVERY_FAILED)
    frappe.db.set_value(api.EVENT,event,"details",d.canonical(info));frappe.db.commit()
    return ack.state=="accepted"and not ack.fee_alert and current_ok and after is not None
def deliver(event):
    b.private_worker();settings=prod.approved_settings()
    if not settings or settings.transport!=policy.MODE or notify.transport_mode()!=policy.MODE:return {"delivered":False,"reason":"active_conference_not_approved"}
    lock=policy.account_lock(prod.account_key(settings))
    if frappe.db.sql("SELECT GET_LOCK(%s,0)",(lock,))!=((1,),):return {"delivered":False,"reason":"active_conference_account_busy"}
    try:
        ctx=_locked(event,settings,notify.QUEUED);children=[x["child"]for x in ctx[1]["active_steps"]]
        notify._delivery_status(api,ctx[0],notify.SENDING);frappe.db.commit()
        for child in children:
            scope,hashes,msg,fp,uid=_claim(event,child,settings);stamp=observed=before=after=None;ack=contract.Ack("held","active_conference_prewire");obj=None
            try:
                secret=secure_oa.access_token(frappe,settings);frappe.db.rollback();need(secure_oa._secret(secret),"active_conference_credential")
                with wire.Wire(frappe,settings,secret,uid,"meal_reminder",lambda tok:_current(event,child,settings,fp,tok))as obj:
                    need(obj.account(),"active_conference_account")
                    payload=contract.button_message(uid,msg,lambda h,k:b.resolve_token(scope,h,k),"meal_reminder");frappe.db.rollback()
                    before=obj.quota_read();need(before and before[0]>=1,"active_conference_quota")
                    ack,stamp,observed=obj.send(payload);del payload
                    try:after=obj.quota_read()
                    except Exception:after=None
                    if obj.fee_marker:ack=contract.Ack(ack.state,"active_conference_explicit_fee_marker",ack.message_id,True)
                    elif after is None and ack.state=="accepted":ack=contract.Ack("accepted","active_conference_postquota_unavailable",ack.message_id,False)
            except Exception:
                frappe.db.rollback()
                if obj and obj.message_attempt and stamp is None:stamp=obj.message_attempt;ack=contract.Ack("unknown","active_conference_unknown",fee_alert=obj.fee_marker)
                if obj and obj.fee_marker:ack=contract.Ack(ack.state,"active_conference_explicit_fee_marker",ack.message_id,True)
            if not _result(event,child,settings,scope,hashes,fp,ack,stamp,observed,before,after):break
        if frappe.db.get_value(api.EVENT,event,"action")==notify.DELIVERY_FAILED:
            frappe.db.rollback();return {"accepted":False,"delivered":False,"reason":"active_conference_scope_changed_after_wire"}
        ctx=_locked(event,settings,notify.SENDING);states=[x["state"]for x in ctx[1]["active_steps"]]
        accepted=all(x=="accepted" for x in states)and all(not x["receipt"]["fee_alert"]for x in ctx[1]["active_steps"])
        ctx[1]["delivery"]={"state":"accepted_unverified"if accepted else "partial_or_held","reason":"active_conference_provider_accepted"if accepted else "active_conference_partial","verified":False,
              "attempted":any(x.get("receipt",{}).get("attempted_epoch_ms")for x in ctx[1]["active_steps"])}
        frappe.db.set_value(api.EVENT,event,"details",d.canonical(ctx[1]));notify._delivery_status(api,ctx[0],ACCEPTED if accepted else notify.DELIVERY_FAILED);frappe.db.commit()
        return {"accepted":accepted,"delivered":False}
    except Exception:
        frappe.db.rollback()
        # Exact native outbox remains durable, no replay or unrelated change.
        try:
            row=frappe.db.get_value(api.EVENT,event,("name","conference","invitation","recipient_zalo_user","action","details"),as_dict=True,for_update=True)
            if row and row.action in (notify.QUEUED,notify.SENDING):
                info=json.loads(row.details or "{}")
                if info.get("transport")==policy.MODE and type(info.get("active_steps"))is list:
                    attempted=any(x.get("state")!="planned"for x in info["active_steps"])
                    known=any(x.get("receipt",{}).get("state")=="accepted"for x in info["active_steps"])
                    info["delivery"]={"state":"partial_accepted_unverified"if known else "unknown"if attempted else "held","reason":"active_conference_interrupted_no_replay"if attempted else "active_conference_current_scope_unavailable",
                        "attempted":attempted,"verified":False}
                    frappe.db.set_value(api.EVENT,event,"details",d.canonical(info));notify._delivery_status(api,row,notify.DELIVERY_FAILED);frappe.db.commit()
        except Exception:frappe.db.rollback()
        return {"delivered":False,"reason":"active_conference_interrupted_no_replay"}
    finally:frappe.db.sql("SELECT RELEASE_LOCK(%s)",(lock,))
def accepted_receipt(binding,scope):
    """Only immutable standalone result and native child acceptance ledger."""
    try:
        if not b._same_scope(binding,scope):return None
        row=frappe.db.get_value(api.EVENT,binding.active_acceptance_ref,("name","conference","invitation","recipient_zalo_user","action","details"),as_dict=True,for_update=True)
        if not row or row.action!=RESULT_ACTION or row.conference!=binding.conference or row.invitation!=binding.conference_invitation or row.recipient_zalo_user!=binding.actor_zalo:return None
        detail=json.loads(row.details);out=frappe.db.get_value(api.EVENT,detail["notice_event"],("conference","invitation","recipient_zalo_user","details"),as_dict=True,for_update=True)
        if not out or out.conference!=row.conference or out.invitation!=row.invitation or out.recipient_zalo_user!=row.recipient_zalo_user:return None
        hits=[s["receipt"]for s in json.loads(out.details)["active_steps"]if s["child"]==binding.conference_meal and s.get("receipt")]
        if len(hits)!=1:return None
        r=hits[0]
        if r["result_log"]!=row.name or not _verify_receipt(binding,scope,r):return None
        return r
    except (TypeError,KeyError,ValueError,AttributeError):return None

