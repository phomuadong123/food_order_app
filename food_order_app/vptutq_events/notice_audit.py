"""Append-only immutable safe intent/evaluation/attempt/verification records."""
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
import json

import frappe

from . import domain as d
from food_order_app.pagination import page_window

LOG="VPTUTQ Notice Log"
PHASES=("Evaluation","Claim","Result","Verification")
VERIFICATION=("Not evaluated","Not attempted","Unconfigured","Failed confirmed","Unknown",
              "OA accepted unverified","Verified success","Legacy unverified")
CONTEXT_FIELDS=("event","event_meal","notice_type","notice_id","notice_key","recipient_zalo",
                "recipient_name","recipient_uid","due_on","source_revision","account_key")


def site_time(epoch_ms):
    """Convert a genuine provider/request occurrence to site-local storage."""
    if type(epoch_ms) is not int or not 1_000_000_000_000<=epoch_ms<=9_999_999_999_999:
        return None
    from frappe.utils import get_system_timezone
    try:
        value=datetime(1970,1,1,tzinfo=timezone.utc)+timedelta(milliseconds=epoch_ms)
        return value.astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None)
    except (ValueError,OverflowError,KeyError):
        return None


def _digest(snapshot):
    return d.digest(snapshot) if snapshot is not None else None


def append(context,*,phase,attempt_no,observed_on,outcome,step=None,reason=None,content=None,
           content_sha=None,verification_round=0,provider_message_id=None,provider_message_time=None,
           verification_basis=None,attempted_on=None,upload_attempted_on=None,accepted_on=None,verified_on=None):
    """Insert under caller's notice lock and commit only with its state change."""
    if phase not in PHASES or type(attempt_no) is not int or attempt_no<0:
        raise ValueError("invalid notice log phase")
    actual_sha=_digest(content)
    if content is not None and content_sha not in (None,actual_sha):
        raise ValueError("intent digest mismatch")
    actual_sha=actual_sha or content_sha
    # Identity is stable under duplicate processing, separate for future
    # explicit source revision/schedule and deliberate attempt.
    log_key=d.digest(["notice-log-v1",context["notice_type"],context["notice_key"],str(context["due_on"]),
                      int(context["source_revision"] or 0),phase,attempt_no,step or "",verification_round,
                      outcome,reason or "",actual_sha or "",context.get("account_key") or ""])
    prior=frappe.db.get_value(LOG,{"log_key":log_key},("name","content_sha256","recipient_zalo","phase"),
                                  as_dict=True,for_update=True)
    if prior:
        if ((prior.content_sha256 or None)!=actual_sha or prior.recipient_zalo!=context["recipient_zalo"] or prior.phase!=phase):
            raise ValueError("notice log context mismatch")
        return prior.name
    values={key:context.get(key) for key in CONTEXT_FIELDS}
    values.update(doctype=LOG,log_key=log_key,phase=phase,attempt_no=attempt_no,observed_on=observed_on,
                  outcome=outcome,step=step,reason_code=reason,verification_round=verification_round,
                  intent_snapshot=d.canonical(content) if content is not None else None,content_sha256=actual_sha,
                  provider_message_id=provider_message_id,provider_message_time=str(provider_message_time) if provider_message_time is not None else None,
                  verification_basis=verification_basis,attempted_on=attempted_on,upload_attempted_on=upload_attempted_on,
                  accepted_on=accepted_on,verified_on=verified_on)
    return frappe.get_doc(values).insert(ignore_permissions=True).name


def evaluation_context(evaluation_log):
    row=frappe.db.get_value(LOG,evaluation_log,CONTEXT_FIELDS+("phase","intent_snapshot","content_sha256"),as_dict=True)
    if not row or row.phase!="Evaluation" or not row.intent_snapshot:
        raise ValueError("missing notice evaluation audit")
    content=json.loads(row.intent_snapshot)
    if d.digest(content)!=row.content_sha256 or not isinstance(content,dict):
        raise ValueError("notice evaluation intent mismatch")
    return {key:row.get(key) for key in CONTEXT_FIELDS},content


def step_snapshot(snapshot,step):
    rows=[item for item in snapshot.get("steps",[]) if item.get("name")==step]
    if len(rows)!=1:
        raise ValueError("missing immutable notice step")
    return {"steps":rows,"source":snapshot.get("source")}


def public_row(row):
    # Provider UID and raw token/response never enter website API. Stable map
    # identity is already within an authorized row scope, not a raw OA ID.
    content=json.loads(row.intent_snapshot) if row.intent_snapshot else None
    if isinstance(content,dict):
        # The exact immutable internal file reference is not an additional
        # browser-accessible capability. Publish only attachment metadata.
        for step in content.get("steps",[]):
            if isinstance(step,dict) and isinstance(step.get("file"),dict):
                step["file"].pop("file_id",None)
            if isinstance(step,dict) and isinstance(step.get("message"),dict):
                message=step["message"]
                attach=message.get("attachment")
                payload=attach.get("payload") if isinstance(attach,dict) else None
                buttons=payload.get("buttons") if isinstance(payload,dict) else None
                if isinstance(buttons,list) and any(isinstance(b,dict) and isinstance(b.get("payload"),dict) for b in buttons):
                    # Gov private binding hashes (and malformed nested payloads)
                    # never leave the native audit. Preserve only known labels.
                    from .government_reply_contract import CHOICES
                    payload["buttons"]=[{"type":"gov.native.action","title":b["title"]} for b in buttons
                        if isinstance(b,dict) and b.get("type") in ("oa.query.show","oa.query.hide")
                        and b.get("title") in CHOICES.values()]
    occurred=None
    if row.provider_message_time and str(row.provider_message_time).isascii() and str(row.provider_message_time).isdigit():
        occurred=site_time(int(row.provider_message_time))
    return {"id":row.name,"phase":row.phase,"step":row.step or "", "attempt_no":int(row.attempt_no or 0),
            "verification_round":int(row.verification_round or 0),"recipient_name":row.recipient_name or "",
            "recipient_map_id":row.recipient_zalo,"notice_id":row.notice_id,"notice_type":row.notice_type,
            "due_on":str(row.due_on),"observed_on":str(row.observed_on),"outcome":row.outcome,
            "reason_code":row.reason_code or "","content":content,"content_sha256":row.content_sha256 or "",
            "provider_reference_recorded":bool(row.provider_message_id),"verification_basis":row.verification_basis or "",
            "provider_occurred_on":str(occurred or ""),
            "attempted_on":str(row.attempted_on or ""),"upload_attempted_on":str(row.upload_attempted_on or ""),
            "accepted_on":str(row.accepted_on or ""),"verified_on":str(row.verified_on or "")}


PUBLIC_FIELDS=("name","phase","step","attempt_no","verification_round","recipient_name","recipient_zalo","notice_id",
    "notice_type","due_on","observed_on","outcome","reason_code","intent_snapshot","content_sha256","provider_message_id",
    "verification_basis","provider_message_time","attempted_on","upload_attempted_on","accepted_on","verified_on")

NOTICE_STATES=("Planned","Needs review","Sending","Sent","Failed","Cancelled","Not sent","Pending verification")
VERIFICATION_SQL="""CASE WHEN n.state='Sent' AND COALESCE(n.verification_state,'')<>'Verified success'
    THEN 'Legacy unverified'
    WHEN n.state='Failed' AND n.failure_code='provider_rejected'
         AND COALESCE(NULLIF(n.verification_state,''),'Not evaluated')='Not evaluated'
    THEN 'Failed confirmed' ELSE COALESCE(NULLIF(n.verification_state,''),'Not evaluated') END"""
DATE_BASES={"planned":"n.due_on","evaluated":"n.evaluated_on","attempted":"n.attempted_on","accepted":"n.accepted_on","verified":"n.verified_on"}
STEPS=("summary","invitation_file","confirmation","reminder","event_status","creator_recap","meal_reminder")


def _date_filter(value):
    from datetime import date
    if value in ("",None):return None
    try:
        value_date=date.fromisoformat(value)
        d.require(value_date.isoformat()==value and value_date.year<9999,"Ngày lọc không hợp lệ.")
        return value_date
    except (TypeError,ValueError):
        raise d.Invalid("Ngày lọc không hợp lệ.") from None


def list_filters(state,verification_state,search,start,end,milestone=None,*,recipient_sql,date_basis="planned",
                 kind="all",purpose="all",meal=False):
    from datetime import timedelta
    d.require(state in ("all",*NOTICE_STATES),"Trạng thái thông báo không hợp lệ.")
    d.require(verification_state in ("all",*VERIFICATION),"Kết quả đối soát không hợp lệ.")
    d.require(isinstance(date_basis,str) and date_basis in DATE_BASES,"Mốc thời gian lọc không hợp lệ.")
    date_column=DATE_BASES[date_basis]
    d.require(kind in (("all","Guest") if meal else ("all","Guest","Creator")),"Loại người nhận không hợp lệ.")
    d.require(purpose in (("all","Meal reminder") if meal else ("all","Invitation","Reminder","Status","Recap")),
              "Mục đích thông báo không hợp lệ.")
    needle=d.like_term(search)
    first,last=_date_filter(start),_date_filter(end)
    d.require(first is None or last is None or first<=last,"Khoảng ngày lọc không hợp lệ.")
    clauses=[f"{recipient_sql} LIKE %s ESCAPE '!'"];params=[needle]
    if state!="all":clauses.append("n.state=%s");params.append(state)
    if verification_state!="all":clauses.append("("+VERIFICATION_SQL+")=%s");params.append(verification_state)
    if first:clauses.append(date_column+" >= %s");params.append(first.isoformat()+" 00:00:00")
    if last:clauses.append(date_column+" < %s");params.append((last+timedelta(days=1)).isoformat()+" 00:00:00")
    if not meal and kind!="all":clauses.append("n.kind=%s");params.append(kind)
    if not meal and purpose!="all":clauses.append("n.purpose=%s");params.append(purpose)
    if milestone is not None:
        d.require(milestone in ("all",*d.MILESTONES),"Mốc gửi không hợp lệ.")
        if milestone!="all":clauses.append("n.milestone=%s");params.append(milestone)
    return " AND "+" AND ".join(clauses),tuple(params)


def list_row(row,*,can_retry):
    verification=row.verification_state
    if row.state=="Sent" and verification!="Verified success":verification="Legacy unverified"
    elif row.state=="Failed" and row.failure_code=="provider_rejected" and verification in (None,"","Not evaluated"):
        verification="Failed confirmed"
    return {"id":row.name,"due_on":str(row.due_on),"state":row.state,"recipient_name":row.recipient_name or "",
        "recipient_map_id":row.recipient_zalo,"attempt_count":int(row.attempt_count or 0),
        "completed_on":str(row.completed_on or ""),"evaluated_on":str(row.evaluated_on or ""),
        "attempted_on":str(row.attempted_on or ""),"accepted_on":str(row.accepted_on or ""),
        "verified_on":str(row.verified_on or ""),"verification_state":verification or "Not evaluated",
        "verification_checked_on":str(row.verification_checked_on or ""),
        "failure_code":row.failure_code or "","verification_attempt_count":int(row.verification_attempt_count or 0),
        "can_retry":bool(can_retry and row.state=="Failed" and row.failure_code=="provider_rejected")}


def list_logs(filters,page,size,offset,step="all"):
    # Caller must independently scope exact event/meal AND notice ID first.
    d.require(step in ("all",*STEPS),"Bước thông báo không hợp lệ.")
    filters=dict(filters)
    if step!="all":filters["step"]=step
    pager=page_window(frappe.db.count(LOG,filters=filters),page,size)
    rows=frappe.get_all(LOG,filters=filters,fields=list(PUBLIC_FIELDS),order_by="observed_on asc,creation asc,name asc",
                        limit_start=(pager["page"]-1)*size,limit_page_length=size) if pager["total_records"] else []
    return dict(pager,items=[public_row(row) for row in rows])
