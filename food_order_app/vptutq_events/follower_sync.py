"""VPTUTQ additive OA follower discovery; never reconcile absence as unfollow.

The public business page can queue one fixed operation, not supply identities,
URLs, credentials or a provider adapter. Existing map/profile rows are immutable
to this operation. Separate discovery records retain unequal/unknown UID pairs
without granting access or guessing a legacy sender recipient.
"""
import hashlib
import json
from datetime import timedelta

import frappe
from frappe.utils import now_datetime, get_system_timezone

from .domain import Invalid, text
from . import follower_provider as remote
from . import follower_membership as membership

OBS="VPTUTQ OA Follower"
RUN="VPTUTQ OA Sync Run"
MAP="Zalo User Map"
STATUSES=("Queued","Running","Completed","Partial","Held","Busy","Failed")
COUNT_KEYS=("seen_count","existing_count","added_count","pending_count","skipped_count","page_count","request_count")
MAX_FOLLOWERS=100000
MAX_PAGES=2000
SAFE_CODES={"configuration_changed","provider_configuration_unavailable","provider_endpoint_invalid","invalid_list_response",
            "invalid_follower_identity","invalid_detail_response","scan_budget","rate_limit","provider_quota","provider_rejected",
            "provider_response_unavailable","invalid_provider_response","provider_account_mismatch","provider_window_cap",
            "unstable_listing","provider_off","timezone_not_vietnam","actor_no_longer_authorized","another_sync_running",
            "scope_lock_lost","local_data_conflict","worker_error","account_scope_changed"}


def collect_snapshot(fetch_page):
    """Retained test/authorized adapter parser; no provider or DB mutation."""
    collected={};seen=set();cursor=None
    for _ in range(MAX_PAGES):
        if cursor in seen:raise Invalid("Trang danh sách OA bị lặp.")
        seen.add(cursor)
        page=fetch_page(cursor)
        if not isinstance(page,dict) or set(page)!={"items","next_cursor"} or not isinstance(page["items"],list):
            raise Invalid("Danh sách OA không đầy đủ.")
        for item in page["items"]:
            if not isinstance(item,dict) or set(item)!={"external_id","display_name"}:
                raise Invalid("Thông tin tài khoản OA không hợp lệ.")
            key=text(item["external_id"],maximum=140,required=True)
            name=text(item["display_name"],maximum=140)
            if key in collected and collected[key]!=name:raise Invalid("Danh sách OA có dữ liệu mâu thuẫn.")
            collected[key]=name
            if len(collected)>MAX_FOLLOWERS:raise Invalid("Danh sách OA vượt giới hạn xử lý.")
        cursor=page["next_cursor"]
        if cursor is None:return collected
        if not isinstance(cursor,str) or not cursor or len(cursor)>512:raise Invalid("Thông tin phân trang OA không hợp lệ.")
    raise Invalid("Chưa nhận đủ danh sách OA.")


def reconciliation(snapshot,existing):
    """Backward-compatible pure shape, but no updates or inferred unfollows."""
    if not isinstance(snapshot,dict) or not isinstance(existing,dict):raise Invalid("Dữ liệu đối soát OA không hợp lệ.")
    return ([(key,snapshot[key]) for key in snapshot if key not in existing],[],[])


def sync_authorized(fetch_page):
    """Legacy injected adapter may not create unauthenticated UID mappings."""
    frappe.throw("Sử dụng chức năng đồng bộ Zalo OA đã được cấu hình và xác minh.",frappe.PermissionError)


def _digest(parts):
    return hashlib.sha256(json.dumps(parts,ensure_ascii=True,separators=(",",":")).encode()).hexdigest()


def _desk_manager(user):
    return bool(user and user!="Guest" and (user=="Administrator" or "System Manager" in frappe.get_roles(user)))


def _business_admin(name):
    from food_order_app.conference import access
    p=access.profile(name) if name else None
    return bool(p and p.name==name and access.role(p)=="Admin")


def _summary(row):
    ans={"status":row.status,"trigger":row.trigger,"requested_at":str(row.requested_at or ""),"finished_at":str(row.finished_at or ""),
         "reason":row.reason if row.reason in SAFE_CODES else ""}
    if row.trigger=="Owner verification":
        from food_order_app import person_names
        source=frappe.db.get_value("Zalo User Map",row.get("business_actor"),("real_name","full_name"),as_dict=True) if row.get("business_actor") else None
        ans.update(person_names.actor(source))
        # Explicit targeted label; never describe one owner proof as whole OA scan.
        if row.reason=="owner_attested_membership":ans["reason"]="owner_attested_membership"
    ans.update({key:int(row.get(key) or 0) for key in COUNT_KEYS})
    return ans


def history():
    rows=frappe.get_all(RUN,fields=("status","trigger","requested_at","finished_at","reason","business_actor",*COUNT_KEYS),
                        order_by="creation desc,name desc",limit_page_length=12)
    return [_summary(r) for r in rows]


def _queue(trigger,business=None,desk=None):
    now=now_datetime()
    # All manual actions share a server-side one-minute slot. Nightly once/day.
    bucket=now.strftime("%Y-%m-%d") if trigger=="Nightly" else now.strftime("%Y-%m-%d %H:%M")
    slot=_digest(["nightly" if trigger=="Nightly" else "manual",bucket])
    already=frappe.db.get_value(RUN,{"dedupe_slot":slot},"name")
    if already:return _summary(frappe.get_doc(RUN,already))
    values={"doctype":RUN,"status":"Queued","trigger":trigger,"business_actor":business,"desk_actor":desk,
            "dedupe_slot":slot,"requested_at":now}
    point="vptutq_oa_sync_queue"
    frappe.db.savepoint(point)
    try:
        row=frappe.get_doc(values).insert(ignore_permissions=True)
    except (frappe.DuplicateEntryError,frappe.UniqueValidationError):
        frappe.db.rollback(save_point=point)
        already=frappe.db.get_value(RUN,{"dedupe_slot":slot},"name",for_update=True)
        if not already:raise
        return _summary(frappe.get_doc(RUN,already))
    frappe.enqueue("food_order_app.vptutq_events.follower_sync.run_sync",queue="long",
                   timeout=900,enqueue_after_commit=True,run=row.name)
    return _summary(row)


def queue_business(user):
    if not _business_admin(user.name):frappe.throw("Bạn không có quyền thực hiện thao tác này.",frappe.PermissionError)
    return _queue("Business",business=user.name)


@frappe.whitelist(methods=["POST"])
def desk_sync():
    request=getattr(frappe.local,"request",None)
    user=frappe.session.user
    if not request or request.method!="POST" or request.args or not _desk_manager(user):
        frappe.throw("Bạn không có quyền thực hiện thao tác này.",frappe.PermissionError)
    return _queue("System Manager",desk=user)


@frappe.whitelist(methods=["GET"])
def desk_history():
    if not _desk_manager(frappe.session.user):
        frappe.throw("Bạn không có quyền thực hiện thao tác này.",frappe.PermissionError)
    return history()


def nightly_sync():
    if getattr(frappe.local,"request",None) is not None or frappe.session.user!="Administrator":
        return
    _queue("Nightly")


def _run_authorized(row):
    if row.trigger=="Business":
        return bool(not row.desk_actor and _business_admin(row.business_actor))
    if row.trigger=="System Manager":
        return bool(not row.business_actor and _desk_manager(row.desk_actor))
    return row.trigger=="Nightly" and not row.business_actor and not row.desk_actor


def _lock_key():
    # MariaDB advisory locks survive a transaction commit, but not a lost
    # connection. The lock belongs to this exact site's DB session.
    db=frappe.db.sql("SELECT DATABASE()")[0][0]
    return "vptutq-follow:"+_digest([str(db)])[:46]


def _owns(lock):
    found=frappe.db.sql("SELECT IS_USED_LOCK(%s)=CONNECTION_ID()", (lock,))
    if not found or found[0][0]!=1:raise remote.Hold("scope_lock_lost")


def _set_status(run,counts,status,reason="",finish=False):
    values=dict(counts,status=status,reason=reason if reason in SAFE_CODES else "")
    if status=="Running" and not frappe.db.get_value(RUN,run,"started_at"):
        values["started_at"]=now_datetime()
    if finish:values["finished_at"]=now_datetime()
    frappe.db.set_value(RUN,run,values,update_modified=True)
    frappe.db.commit()


def _observation_key(scope,uid):
    return _digest(["oa-follower",scope,uid])


def _already_seen(scope,uid):
    # Only an authoritative, scoped provider observation proves an OA identity
    # has been seen. Numeric equality to an inherited raw App UID is not proof.
    return bool(frappe.db.exists(OBS,{"observation_key":_observation_key(scope,uid)}))


def _new_kind(detail,matches):
    """Both positively verified IDs can be linked ONLY to an entirely new map.
    Native authentication remains App-scoped; event transport resolves OA UID
    from the immutable sidecar. All new linked records require scoped OA transport."""
    if detail["app_uid"] is None:return "Pending","app_identity_missing"
    if matches:return "Pending","existing_identity_preserved"
    return "Linked",""


def _append(scope,detail,lock):
    _owns(lock)
    uid=detail["oa_uid"];app=detail["app_uid"]
    key=_observation_key(scope,uid)
    if frappe.db.get_value(OBS,{"observation_key":key},"name",for_update=True):
        return "Existing"
    # Read both distinct namespaces; never pick a legacy row by display name.
    ids=tuple(dict.fromkeys(v for v in (uid,app) if v))
    rows=frappe.db.sql("""SELECT name,zalo_id,oa_follower FROM `tabZalo User Map`
                         WHERE zalo_id IN %s ORDER BY zalo_id,name FOR UPDATE""",(ids,),as_dict=True)
    if len(rows)!=len({r.zalo_id for r in rows}):raise remote.Hold("local_data_conflict")
    aliases=frappe.db.sql("""SELECT name FROM `tabVPTUTQ OA Follower`
        WHERE state='Linked' AND (oa_uid IN %s OR app_uid IN %s) LIMIT 1""",(ids,ids))
    # A legacy eligible map contains a raw App ID. Only official detail can
    # confirm that the same numeric OA ID belongs to that same App identity.
    # Record a historical observation without a Link dependency or authority;
    # existing directory ordering, roles, profile and raw legacy send remain.
    raw_legacy=next((row for row in rows if row.zalo_id==uid and row.oa_follower),None)
    if raw_legacy and app==uid and not aliases:
        state,reason="Historical","legacy_identity_confirmed"
    elif raw_legacy:
        # The raw historic identifier and the verified OA identity may be
        # different people. Hold a visible observation; never create/rebind
        # either native identity from this ambiguous case.
        state,reason="Pending","legacy_identity_conflict"
    else:
        state,reason=_new_kind(detail,rows or aliases)
    new_map=None
    if state=="Linked":
        # Never save/modify an existing map. New verified follower is an
        # ordinary inactive profile only; no wallet, admin role, or daily grant.
        point="vptutq_oa_new_map"
        frappe.db.savepoint(point)
        try:
            new_map=frappe.get_doc({"doctype":MAP,"zalo_id":app,"full_name":detail["display_name"],
                "roles":"User","is_active":0,"oa_follower":1,"created_at":now_datetime()}).insert(ignore_permissions=True)
        except (frappe.DuplicateEntryError,frappe.UniqueValidationError):
            frappe.db.rollback(save_point=point)
            # Concurrent native OAuth may have created this ID. Never update it.
            state,reason="Pending","existing_identity_preserved"
    seq=int(frappe.db.sql("SELECT COALESCE(MAX(`sequence`),0) FROM `tabVPTUTQ OA Follower`")[0][0])+1
    frappe.get_doc({"doctype":OBS,"observation_key":key,"account_scope":scope,
        "oa_uid":uid,"app_uid":app,"display_name":detail["display_name"],"state":state,"hold_reason":reason,
        "sequence":seq,"linked_map":new_map.name if new_map else None,"observed_at":now_datetime()}).insert(ignore_permissions=True)
    return state


def _scan_government(provider,scope,lock,run,counts):
    # V2 getprofile can also describe OA/App admins. Complete and validate
    # the bounded current follower list before calling *any* profile or
    # committing an observation; no partial list may bootstrap membership.
    provider.verify_account()
    offset=0;collected=[];seen=set();expected_total=None
    while True:
        _owns(lock)
        uids,total=provider.page(offset)
        counts["page_count"]+=1
        counts["request_count"]=provider.calls
        if (expected_total is not None and total!=expected_total
                or len(uids)!=len(set(uids)) or seen.intersection(uids)):
            raise remote.Hold("unstable_listing")
        expected_total=total
        if total>remote.LIMIT:raise remote.Hold("provider_window_cap")
        collected.extend(uids);seen.update(uids)
        counts["seen_count"]=len(seen)
        end=offset+len(uids)
        _set_status(run,counts,"Running")
        if end>=total:
            if len(seen)!=total:raise remote.Hold("unstable_listing")
            break
        if not uids or len(uids)!=remote.COUNT:raise remote.Hold("unstable_listing")
        if end>=remote.LIMIT or end>remote.MAX_OFFSET:raise remote.Hold("provider_window_cap")
        offset=end
    # List order is preserved. The native append path and committed per-row
    # progress are the same as V3; no map is edited, revoked or deleted.
    for uid in collected:
        _owns(lock)
        if _already_seen(scope,uid):
            counts["existing_count"]+=1
            continue
        detail=provider.detail(uid)
        if detail is None:
            counts["skipped_count"]+=1
            continue
        kind=_append(scope,detail,lock)
        counts[{"Existing":"existing_count","Historical":"existing_count","Linked":"added_count","Pending":"pending_count"}[kind]]+=1
        counts["request_count"]=provider.calls
        _set_status(run,counts,"Running")
    counts["request_count"]=provider.calls
    _set_status(run,counts,"Running")


def _scan(provider,scope,lock,run,counts):
    if getattr(getattr(provider,"settings",None),"transport",None)==remote.GOV_TRANSPORT:
        return _scan_government(provider,scope,lock,run,counts)
    provider.verify_account()
    offset=0;seen=set();page_signatures=set();expected_total=None
    while True:
        _owns(lock)
        uids,total=provider.page(offset)
        counts["page_count"]+=1
        signature=tuple(uids)
        if signature and signature in page_signatures:raise remote.Hold("unstable_listing")
        page_signatures.add(signature)
        if expected_total is not None and total!=expected_total:raise remote.Hold("unstable_listing")
        expected_total=total
        for uid in uids:
            if uid in seen:continue
            seen.add(uid);counts["seen_count"]+=1
            if _already_seen(scope,uid):
                counts["existing_count"]+=1
                continue
            detail=provider.detail(uid)
            if detail is None:
                counts["skipped_count"]+=1
                continue
            kind=_append(scope,detail,lock)
            counts[{"Existing":"existing_count","Historical":"existing_count","Linked":"added_count","Pending":"pending_count"}[kind]]+=1
            counts["request_count"]=provider.calls
            # Commit only one positively verified additive record and its
            # progress together; partial scan is never a deletion/reconciliation.
            _set_status(run,counts,"Running")
        counts["request_count"]=provider.calls
        _set_status(run,counts,"Running")
        end=offset+len(uids)
        if end>=total:
            if len(seen)!=total:raise remote.Hold("unstable_listing")
            return
        if not uids or len(uids)!=remote.COUNT:raise remote.Hold("unstable_listing")
        if end>=remote.LIMIT or end>remote.MAX_OFFSET:raise remote.Hold("provider_window_cap")
        offset=end


def _recheck_membership(provider,scope,lock,run,counts):
    # Same account-proven provider, quota/time/rate caps; no extra list scan,
    # retries or inferred unfollows from missing IDs.
    if not membership.secure() or membership.account_scope()!=scope:return
    government=getattr(getattr(provider,"settings",None),"transport",None)==remote.GOV_TRANSPORT
    remaining=max(0,remote.MAX_REQUESTS-provider.calls)
    rows=(membership.candidates(scope,min(remaining+1,251),positive_uids=provider.positive_uids()) if government
          else membership.candidates(scope,min(remaining+1,251)))
    for observation in rows[:remaining]:
        _owns(lock)
        detail=provider.membership(observation.oa_uid)
        if government and detail is None:continue
        # For listed V2 references, existing append_proof records only
        # Following or Unverified when the current App link is missing/moved.
        # It stores the original observation ID, never a mismatched App value.
        if not membership.append_proof(scope,run,observation,detail):raise remote.Hold("local_data_conflict")
        counts["request_count"]=provider.calls
        _set_status(run,counts,"Running")
    if len(rows)>remaining:raise remote.Hold("scan_budget")


def run_sync(run):
    """Queue-only execution; persisted actor checked again before provider access."""
    if getattr(frappe.local,"request",None) is not None:return
    user=frappe.session.user
    lock=None;acquired=False;provider=None
    frappe.db.sql("SELECT name FROM `tabVPTUTQ OA Sync Run` WHERE name=%s FOR UPDATE",(run,))
    row=frappe.get_doc(RUN,run,for_update=True)
    if row.status!="Queued":
        frappe.db.rollback()
        return
    counts={k:0 for k in COUNT_KEYS}
    if not _run_authorized(row):
        _set_status(run,counts,"Held","actor_no_longer_authorized",True)
        return
    try:
        lock=_lock_key()
        got=frappe.db.sql("SELECT GET_LOCK(%s,0)",(lock,))
        acquired=bool(got and got[0][0]==1)
        if not acquired:
            _set_status(run,counts,"Busy","another_sync_running",True)
            return
        _owns(lock)
        # Only this fixed additive, non-web worker may create follower records.
        # Caller is rechecked above; no user-supplied query/function/credentials.
        frappe.set_user("Administrator")
        _set_status(run,counts,"Running")
        if get_system_timezone()!="Asia/Ho_Chi_Minh":
            raise remote.Hold("timezone_not_vietnam")
        settings=remote.approved_settings()
        if not settings:raise remote.Hold("provider_off")
        other=frappe.db.sql("""SELECT name FROM `tabVPTUTQ OA Follower`
                              WHERE account_scope<>%s LIMIT 1""",(settings.scope,))
        if other:raise remote.Hold("account_scope_changed")
        provider=remote.Provider(settings)
        _scan(provider,settings.scope,lock,run,counts)
        _recheck_membership(provider,settings.scope,lock,run,counts)
        _set_status(run,counts,"Completed",finish=True)
    except remote.Hold as exc:
        frappe.db.rollback()
        if provider:counts["request_count"]=provider.calls
        status="Partial" if counts["page_count"] or counts["added_count"] or counts["pending_count"] else "Held"
        if acquired:
            _owns(lock)
        _set_status(run,counts,status,str(exc),True)
    except Exception:
        frappe.db.rollback()
        if provider:counts["request_count"]=provider.calls
        if acquired:_owns(lock)
        _set_status(run,counts,"Failed","worker_error",True)
        frappe.log_error(title="VPTUTQ OA follower sync",message="The additive follower sync stopped. Review its safe run status.")
    finally:
        if provider:provider.close()
        if acquired:
            frappe.db.sql("SELECT RELEASE_LOCK(%s)",(lock,))
        frappe.set_user(user)
