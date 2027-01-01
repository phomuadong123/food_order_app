"""Government OA standalone conference child notices on existing native queue.

No new scheduler, no web provider invocation. One durable native Conference
Event per selected invite; every child receives its own scoped 2-button plan.
"""
from datetime import datetime,timedelta
import json
import frappe
import requests
from frappe.utils import get_datetime,now_datetime
from food_order_app.conference import api,access,notifications as notification
from . import api as event_api,domain as d,government_reply_contract as g,government_bindings as b,production_oa as prod,oa_identity
from .government_worker import FixedGovHttp,now_ms,_utc_ms

def queue(conf,user,recipient,invitation,kind):
    if notification.transport_mode()!=g.MODE:raise frappe.PermissionError
    safe={"recipient":recipient,"kind":kind,"transport":g.MODE}
    if not access.eligible(user) or not user.oa_follower or not invitation:
        api._event(conf,notification.UNLINKED,safe,invitation)
        return notification.UNLINKED
    # Linked sessions have their existing VPTUTQ Meal Notice rows; never
    # create a second independent sender for that same linked child here.
    if frappe.db.exists(event_api.EVENT_MEAL,{"conference":conf.name}):
        api._event(conf,notification.DELIVERY_FAILED,safe|{"delivery":{"state":"held","reason":"gov_use_linked_meal_notice","attempted":False}},invitation)
        return notification.DELIVERY_FAILED
    if not 1<=len(conf.meals)<=20:
        api._event(conf,notification.DELIVERY_FAILED,safe|{"delivery":{"state":"held","reason":"gov_meal_limit","attempted":False}},invitation)
        return notification.DELIVERY_FAILED
    prior=frappe.get_all(api.EVENT,filters={"conference":conf.name,"invitation":invitation,"recipient_zalo_user":user.name},
                        fields=["action","details"],order_by="creation desc",limit_page_length=101)
    if len(prior)>100:return notification.DELIVERY_FAILED
    for row in prior:
        try:old=json.loads(row.details or "{}")
        except (TypeError,ValueError):return notification.DELIVERY_FAILED
        if old.get("transport")==g.MODE:
            # No requeue of a previously claimed/unknown/partial Gov send.
            return row.action if row.action in notification.delivery_counts() else notification.DELIVERY_FAILED
    children=[{"child":meal.name,"meal_date":str(meal.meal_date),"period":meal.meal_period,"venue":meal.venue,
               "state":"planned"} for meal in conf.meals]
    info=safe|{"gov_steps":children,"message":"Thông báo đăng ký từng bữa ăn hội nghị","delivery":{"state":"held","reason":"gov_pending","attempted":False}}
    event=api._event(conf,notification.QUEUED,info,invitation,recipient_zalo_user=user.name)
    frappe.enqueue("food_order_app.conference.notifications.deliver_queued_notification",
        queue="short",enqueue_after_commit=True,event=event.name)
    return notification.QUEUED

def _locked(event,settings,expected_action):
    hint=frappe.db.get_value(api.EVENT,event,("conference","invitation","recipient_zalo_user"),as_dict=True)
    frappe.db.rollback()
    if not hint or not hint.invitation:raise g.Hold("gov_recipient_scope")
    profile=access.profile(hint.recipient_zalo_user,lock=True)
    if not profile or not access.eligible(profile):raise g.Hold("gov_recipient_scope")
    recipient=oa_identity.recipient(profile,require_account=True,settings=settings)
    if not recipient:raise g.Hold("gov_recipient_scope")
    conf=api._conference(hint.conference,True)
    invite=api._invitation(conf,hint.invitation)
    row=frappe.db.get_value(api.EVENT,event,("name","conference","invitation","recipient_zalo_user","action","details"),as_dict=True,for_update=True)
    if (not row or row.action!=expected_action or row.conference!=conf.name or row.invitation!=invite.name
            or row.recipient_zalo_user!=profile.name or invite.zalo_user!=profile.name
            or api._state(conf) not in (api.OPEN,api.SCHEDULED)
            or frappe.db.exists(event_api.EVENT_MEAL,{"conference":conf.name})):
        raise g.Hold("gov_scope_changed")
    info=json.loads(row.details)
    if info.get("transport")!=g.MODE or not isinstance(info.get("gov_steps"),list):
        raise g.Hold("gov_legacy_notice")
    roster=[meal.name for meal in conf.meals]
    if len(roster)!=len(set(roster)) or set(roster)!={item["child"] for item in info["gov_steps"]} or len(roster)!=len(info["gov_steps"]):
        raise g.Hold("gov_scope_changed")
    stored={s["child"]:s for s in info["gov_steps"]}
    for meal in conf.meals:
        hint=stored[meal.name]
        if (hint.get("meal_date")!=str(meal.meal_date) or hint.get("period")!=meal.meal_period
                or (hint.get("venue") or "")!=(meal.venue or "")):
            raise g.Hold("gov_scope_changed")
    return row,info,conf,invite,profile,recipient

def _step(info,child):
    found=[s for s in info["gov_steps"] if s.get("child")==child]
    if len(found)!=1:raise g.Hold("gov_scope_changed")
    return found[0]

def _write(row,info):
    frappe.db.set_value(api.EVENT,row.name,"details",frappe.as_json(info))
    frappe.db.commit()

def _child_scope(conf,invite,profile,recipient,event,child,settings):
    meals=[m for m in conf.meals if m.name==child]
    if len(meals)!=1:raise g.Hold("gov_scope_changed")
    meal=meals[0]
    key=d.digest(["gov-conference-child-v1",event,child])
    scope,activation=b.meal_scope(account=prod.account_key(settings),recipient=recipient,profile=profile,
                       notice_key=key,conf=conf,invite=invite,meal=meal)
    label=f"{meal.meal_period} ngày {get_datetime(meal.meal_date):%d/%m/%Y}"
    title=conf.conference_name+" – "+label
    b.unique_meal_request(profile,conf,meal,title,now_datetime())
    return scope,activation,title,label,meal

def _wait_child(step):
    if step.get("state")!="waiting_request" or step.get("reason")!="gov_no_relevant_reply":return None
    if any(step.get(k) is not None for k in ("claimed_on","attempted_ms","provider_message_id","accepted_on","action_hashes","fingerprint","content","quota_before","quota_after")):return None
    try:
        scope_hash=step["wait_scope"]; first=datetime.fromisoformat(step["wait_first_on"]); checked=datetime.fromisoformat(step["checked_on"])
        if not g.HEX.fullmatch(scope_hash) or first.tzinfo or checked.tzinfo or checked<first:return None
        return scope_hash,first,checked
    except (ValueError,TypeError,KeyError,AttributeError):return None


def _wait_digest(scope,title):
    return d.digest(["gov-standalone-wait-v1",[str(scope.get(k) or "") for k in b.SCOPE_FIELDS],title])


def _prepare(event,child,settings,*,recovery=False):
    expected=notification.DELIVERY_FAILED if recovery else notification.SENDING
    try:
        row,info,conf,invite,profile,recipient=_locked(event,settings,expected)
        step=_step(info,child); waiting=_wait_child(step) if recovery else None
        if recovery and not waiting or not recovery and step["state"]!="planned":raise g.Hold("gov_step_claimed")
        scope,activation,title,label,meal=_child_scope(conf,invite,profile,recipient,event,child,settings)
        hint={"scope":scope,"activation":activation,"title":title,"recipient":recipient,"wait":waiting}
        if waiting and (waiting[0]!=_wait_digest(scope,title) or now_datetime()>=get_datetime(scope["cutoff"])):raise g.Hold("gov_scope_changed")
    finally:frappe.db.rollback()
    pages=[]
    for offset in (0,10,20):
        page=prod.conversation_page(settings,recipient,offset,10);pages.append(page)
        if page.get("state")!="ok" or page.get("short"):break
    try:
        context=g.select_reply(pages,account=prod.account_key(settings),oa=settings.oa_id,recipient=recipient,
            purpose_key=b.purpose_key(scope,"Standalone meal"),allowed_texts=g.request_texts(title,meal=True),
            after_ms=max(_utc_ms(activation),_utc_ms(waiting[1]) if waiting else 0),now_ms=now_ms())
    except g.Hold as exc:
        if str(exc)!="gov_no_relevant_reply":raise
        context=None
    return hint,context

def _plan_fingerprint(scope,context,msg):
    # Native scope cutoff is a naive server datetime. Canonicalize this one
    # field for JSON hashing, without changing the live scope or authority.
    # The same server datetime text and native datetime must bind identically.
    cutoff=str(b._time(scope["cutoff"]))
    return d.digest(["gov-conference-plan-v1",dict(scope,cutoff=cutoff),context.incoming_hash,msg])


def _claim_child(event,child,settings,hint,context,*,recovery=False):
    row,info,conf,invite,profile,recipient=_locked(event,settings,notification.DELIVERY_FAILED if recovery else notification.SENDING)
    step=_step(info,child); waiting=_wait_child(step) if recovery else None
    if recovery and (not waiting or waiting!=hint.get("wait")) or not recovery and step["state"]!="planned":raise g.Hold("gov_step_claimed")
    scope,activation,title,label,meal=_child_scope(conf,invite,profile,recipient,event,child,settings)
    if not b._same_scope(scope,hint["scope"]) or recipient!=context.recipient:
        raise g.Hold("gov_scope_changed")
    if waiting and (waiting[0]!=_wait_digest(scope,title) or context.occurred_ms<_utc_ms(waiting[1])):
        raise g.Hold("gov_scope_changed")
    now=now_datetime()
    b.reserve_context(scope,context,now)
    ref,hashes=b.ensure_bindings(scope,now)
    text=g.render_text(title=title,start=None,end=None,cutoff=get_datetime(conf.deadline),
        real_name=profile.get("real_name") or "",venue=meal.venue or conf.venue,link=settings.origin+access.auth_path(conf.name),
        reference=ref,mode="meal",meal_label=label,display_title=conf.conference_name)
    msg=g.redacted_message(text,hashes,mode=settings.government_button_mode,kind="meal")
    step.update(state="claimed",content=text,action_hashes=hashes,claimed_on=str(now),
                fingerprint=_plan_fingerprint(scope,context,msg))
    if recovery:
        # The original queue audit remains. Only this previously zero-claim
        # child becomes SENDING in the same transaction as its first claim.
        notification._delivery_status(api,row,notification.SENDING)
    _write(row,info)
    return scope,msg,hashes

def _current(event,child,settings,scope):
    try:
        if prod.approved_settings()!=settings or notification.transport_mode()!=g.MODE:return False
        row,info,conf,invite,profile,recipient=_locked(event,settings,notification.SENDING)
        current,_,_,_,_=_child_scope(conf,invite,profile,recipient,event,child,settings)
        return _step(info,child)["state"]=="claimed" and b._same_scope(scope,current) and now_datetime()<get_datetime(conf.deadline)
    except Exception:return False
    finally:frappe.db.rollback()

def _resolve(event,child,settings,scope,token_hash,choice):
    if not _current(event,child,settings,scope):raise g.Hold("gov_scope_changed")
    try:return b.resolve_token(scope,token_hash,choice)
    finally:frappe.db.rollback()

def _result(event,child,settings,scope,hashes,result):
    row,info,conf,invite,profile,recipient=_locked(event,settings,notification.SENDING)
    step=_step(info,child)
    if step["state"]!="claimed":raise g.Hold("gov_step_claimed")
    now=now_datetime()
    step.update(state=result.state,reason=result.reason,attempted_ms=result.attempted_ms,checked_on=str(now),
        quota_before=result.quota_before,quota_after=result.quota_after)
    if result.state=="acknowledged":
        current,_,_,_,_=_child_scope(conf,invite,profile,recipient,event,child,settings)
        if not b._same_scope(scope,current) or result.recipient!=recipient:
            # Accepted but changed native context: no callback activation.
            step.update(state="uncertain",reason="gov_scope_changed")
        else:
            b.activate(scope,hashes,result.message_id,result.attempted_ms,now)
            # Protected native exact ID for verification, never web projection.
            step.update(provider_message_id=result.message_id,accepted_on=str(now),recipient_hash=g.digest(recipient))
    _write(row,info)

def _held(event,child,settings,reason):
    try:
        row,info,_,_,_,_=_locked(event,settings,notification.SENDING)
        step=_step(info,child)
        if step["state"]=="planned":
            step.update(state="held",reason=reason,checked_on=str(now_datetime()))
            _write(row,info)
        else:frappe.db.rollback()
    except Exception:frappe.db.rollback()

def _verify(event,child,settings,scope,result,text):
    receipt={"message_id":result.message_id,"recipient":result.recipient,
             "account_key":prod.account_key(settings),"attempted_epoch_ms":result.attempted_ms,
             "expected_kind":"template","text_sha256":g.digest(text)}
    proof=prod.verify_messages(settings,result.recipient,{"child":receipt}).get("child",{})
    row,info,_,_,_,_=_locked(event,settings,notification.SENDING)
    step=_step(info,child)
    if step["state"]!="acknowledged" or step.get("provider_message_id")!=result.message_id:
        frappe.db.rollback();return
    if proof.get("verified") is True:
        step.update(state="verified",reason="conversation_record_verified",provider_message_time=proof.get("message_time"),
                    verification_basis=proof.get("basis"),verified_on=str(now_datetime()))
    else:step.update(reason=proof.get("reason") or "provider_ack_not_verified")
    _write(row,info)

def _defer_child(event,child,settings,hint,*,recovery=False):
    try:
        row,info,conf,invite,profile,recipient=_locked(event,settings,notification.DELIVERY_FAILED if recovery else notification.SENDING)
        step=_step(info,child); wait=_wait_child(step) if recovery else None
        if recovery and (not wait or wait!=hint.get("wait")) or not recovery and step["state"]!="planned":return False
        scope,_,title,_,_=_child_scope(conf,invite,profile,recipient,event,child,settings)
        now=now_datetime();fingerprint=_wait_digest(scope,title)
        if not b._same_scope(scope,hint["scope"]) or now>=get_datetime(scope["cutoff"]) or wait and wait[0]!=fingerprint:return False
        step.update(state="waiting_request",reason="gov_no_relevant_reply",wait_scope=fingerprint,
                    wait_first_on=str(wait[1]) if wait else str(now),checked_on=str(now))
        _write(row,info);return True
    except Exception:return False
    finally:frappe.db.rollback()


def _stop_recovery(event,child,settings,reason):
    try:
        row,info,_,_,_,_=_locked(event,settings,notification.DELIVERY_FAILED)
        step=_step(info,child)
        if not _wait_child(step):return False
        if reason in ("gov_scope_changed","gov_recipient_scope","gov_request_ambiguous","gov_response_closed"):
            step.update(state="held",reason=reason,checked_on=str(now_datetime()))
        else:step["checked_on"]=str(now_datetime())
        _write(row,info);return True
    except Exception:return False
    finally:frappe.db.rollback()


def _process_child(event,child,settings,session,token,account_ok,*,recovery=False):
    if not account_ok:
        if recovery:_stop_recovery(event,child,settings,"gov_account_unverified")
        else:_held(event,child,settings,"gov_account_unverified")
        return
    try:
        hint,context=_prepare(event,child,settings,recovery=recovery)
        if context is None:
            _defer_child(event,child,settings,hint,recovery=recovery);return
        scope,msg,hashes=_claim_child(event,child,settings,hint,context,recovery=recovery)
    except g.Hold as exc:
        frappe.db.rollback()
        if recovery:_stop_recovery(event,child,settings,str(exc))
        else:_held(event,child,settings,str(exc))
        return
    except Exception:
        frappe.db.rollback()
        if recovery:_stop_recovery(event,child,settings,"gov_context_unavailable")
        else:_held(event,child,settings,"gov_context_unavailable")
        return
    http=FixedGovHttp(session,settings,token,context)
    try:
        actual=g.materialize_message(msg,lambda h,c:_resolve(event,child,settings,scope,h,c),mode=settings.government_button_mode)
        transport=g.ReplyTransport(http,now_ms,context,lambda:_current(event,child,settings,scope) and http.approved())
        result=transport.send(actual,remaining=1)
    except g.Hold as exc:result=g.Result("held",str(exc))
    except Exception:result=g.Result("uncertain","gov_response_unknown")
    try:
        _result(event,child,settings,scope,hashes,result)
        if result.state=="acknowledged":_verify(event,child,settings,scope,result,msg["text"])
    except Exception:frappe.db.rollback()  # Claimed step cannot be replayed.

def deliver(event):
    b.private_worker()
    settings=prod.approved_settings()
    if not settings or settings.transport!=g.MODE:return {"delivered":False,"reason":"gov_transport_unapproved"}
    try:
        row,info,conf,invite,profile,recipient=_locked(event,settings,notification.QUEUED)
        created=frappe.db.get_value(api.EVENT,row.name,"creation")
        if not created or get_datetime(created)<settings.government_cutover:
            raise g.Hold("gov_legacy_notice")
        children=[s["child"] for s in info["gov_steps"]]
        notification._delivery_status(api,row,notification.SENDING);frappe.db.commit()
    except Exception:
        frappe.db.rollback();return {"delivered":False,"reason":"gov_scope_changed"}
    token=prod._token(settings)
    with requests.Session() as session:
        try:account_result,_=FixedGovHttp(session,settings,token)("GET",g.ACCOUNT_URL) if token else (None,None)
        except Exception:account_result=None
        account_ok=bool(token and g.same_account(account_result,settings.oa_id))
        for child in children:_process_child(event,child,settings,session,token,account_ok)
    return _aggregate(event,settings)


def _aggregate(event,settings):
    try:
        row,info,_,_,_,_=_locked(event,settings,notification.SENDING)
        states=[s["state"] for s in info["gov_steps"]]
        success=bool(states and all(state=="verified" for state in states))
        # No aggregate success if a single actual child was not verified.
        info["delivery"]={"state":"verified" if success else "unknown" if any(x in ("claimed","uncertain","acknowledged","verified") for x in states) else "held",
            "reason":"conversation_record_verified" if success else "gov_partial_or_held",
            "attempted":any(bool(s.get("attempted_ms")) for s in info["gov_steps"]),
            "attempted_epoch_ms":min((s["attempted_ms"] for s in info["gov_steps"] if s.get("attempted_ms")),default=None),
            "provider_message_time":min((s["provider_message_time"] for s in info["gov_steps"] if s.get("provider_message_time")),default=None) if success else None,
            "verified":success,"checked_on":str(now_datetime())}
        frappe.db.set_value(api.EVENT,row.name,"details",frappe.as_json(info))
        notification._delivery_status(api,row,notification.DELIVERED if success else notification.DELIVERY_FAILED)
        frappe.db.commit()
        return {"delivered":success}
    except Exception:
        frappe.db.rollback();return {"delivered":False,"reason":"gov_outcome_unconfirmed"}


def recover_waiting(settings,session,token,limit=5):
    b.private_worker()
    if not (type(limit) is int and 1<=limit<=5 and prod.approved_settings()==settings and settings.transport==g.MODE
            and notification.transport_mode()==g.MODE):return 0
    now=now_datetime()
    candidates=frappe.db.sql("""SELECT e.name FROM `tabConference Event` e
        JOIN `tabMeal Conference` c ON c.name=e.conference
        WHERE e.action=%s AND e.details LIKE %s AND e.details LIKE %s AND c.deadline>%s AND e.creation>=%s
        ORDER BY e.modified,e.name LIMIT %s""",(notification.DELIVERY_FAILED,'%"waiting_request"%','%"zalo-v2-government-reply"%',now,settings.government_cutover,limit),as_dict=True)
    frappe.db.rollback(); count=0
    if not candidates:return count
    try:account_result,_=FixedGovHttp(session,settings,token)("GET",g.ACCOUNT_URL) if token else (None,None)
    except Exception:account_result=None
    account_ok=bool(token and g.same_account(account_result,settings.oa_id))
    for item in candidates:
        if count>=limit:break
        try:
            row,info,_,_,_,_=_locked(item.name,settings,notification.DELIVERY_FAILED)
            waiting=[(w[2],s["child"]) for s in info["gov_steps"] if (w:=_wait_child(s)) and w[2]<=now-timedelta(minutes=2)]
            frappe.db.rollback()
            for _,child in sorted(waiting):
                if count>=limit:break
                count+=1;_process_child(item.name,child,settings,session,token,account_ok,recovery=True)
                action=frappe.db.get_value(api.EVENT,item.name,"action");frappe.db.rollback()
                if action==notification.SENDING:_aggregate(item.name,settings)
                elif action!=notification.DELIVERY_FAILED:break
        except Exception:frappe.db.rollback()
    return count
