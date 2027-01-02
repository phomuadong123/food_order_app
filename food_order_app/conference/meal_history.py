"""Display-only projections for existing authorized conference details.
No send, queue, provider, mutation, receipt claim or permission override.
"""
import json
import re
from datetime import datetime
from food_order_app.vptutq_events import domain as d

ACTIVE="zalo-v2-government-active-events"
CLAIM="OA ghi nhận lượt gửi"
RESULT="OA ghi nhận kết quả gửi"
INTERNAL=(CLAIM,RESULT)
UNKNOWN="Chưa xác nhận kết quả"
ACCEPTED="OA tiếp nhận, chưa đối soát"
HELD="Chưa thực hiện gửi"
REASONS={
 "active_conference_pending":"Đang chờ xử lý",
 "active_conference_scope":"Thông tin bữa cơm hoặc người nhận không còn phù hợp",
 "active_conference_prewire":"Chưa đủ điều kiện gửi",
 "active_conference_provider_accepted":"OA đã tiếp nhận yêu cầu, chưa đối soát",
 "active_conference_partial":"Một phần yêu cầu chưa có kết quả hoặc chưa thực hiện",
 "active_conference_unknown":"Chưa xác nhận kết quả từ OA",
 "active_conference_postquota_unavailable":"Chưa xác nhận được điều kiện sau khi gửi",
 "active_conference_explicit_fee_marker":"Cần đối soát điều kiện gửi",
 "active_conference_scope_changed_after_wire":"Thông tin thay đổi sau lượt gửi; cần đối soát",
 "active_conference_interrupted_no_replay":"Xử lý bị gián đoạn; không tự gửi lại",
 "active_conference_current_scope_unavailable":"Người nhận hoặc bữa cơm không còn đủ điều kiện",
 "provider_rejected":"OA từ chối yêu cầu",
}
LINKED_REASON={"active_event_file_invalid":"Tệp đính kèm không hợp lệ", "provider_rejected":"OA từ chối yêu cầu", "provider_unconfigured":"Dịch vụ gửi chưa bật", "recipient_unavailable":"Người nhận chưa đủ điều kiện", "active_event_prewire":"Chưa đủ điều kiện gửi", "active_event_postquota_unavailable":"Chưa xác nhận được điều kiện sau khi gửi", "active_event_provider_accepted":"OA tiếp nhận, chưa đối soát"}

def object_json(v):
    try:
        obj=json.loads(v) if isinstance(v,str) else v
        return obj if isinstance(obj,dict) else {}
    except (TypeError,ValueError):return {}

def local_time(value):
    if not isinstance(value,(str,datetime)):return None
    if isinstance(value,str) and not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?",value):return None
    try:
        dt=datetime.fromisoformat(str(value))
        return str(dt) if dt.tzinfo is None and 2000<=dt.year<=2100 else None
    except (TypeError,ValueError,OverflowError):return None

def _digest(value):
    try:return d.digest(value)
    except (TypeError,ValueError,OverflowError):return None

def _reason(value,default=""):
    return REASONS.get(value,default) if isinstance(value,str) else default

def _matches(parent,row,action,child):
    if not row or row.get("action")!=action:return None
    fields=("conference","invitation","recipient_zalo_user")
    if not all(parent.get(k) and parent.get(k)==row.get(k) for k in fields):return None
    info=object_json(row.get("details"))
    if (info.get("transport"),info.get("notice_event"),info.get("child"))!=(ACTIVE,parent.get("name"),child):return None
    return info

def active_projection(data,action,parent,index,notice_text,site_time):
    """Project only genuine parent rows and exact immutable child witnesses."""
    detail=object_json(data.get("delivery")); raw=data.get("active_steps")
    rows=[]; states=[]; attempts=[]; observed=[]
    valid=isinstance(raw,list) and 1<=len(raw)<=20 and all(isinstance(s,dict) and isinstance(s.get("child"),str) and s["child"] for s in raw)
    valid=valid and len({s["child"] for s in raw})==len(raw)
    if valid:
        for step in raw:
            child=step["child"];state=step.get("state");rec=object_json(step.get("receipt"));
            status=UNKNOWN; reason=""; content=""; attempted=None; result_on=None; buttons=[]
            claim=index.get(step.get("claim_log")) if isinstance(step.get("claim_log"),str) else None
            ci=_matches(parent,claim,CLAIM,child)
            claim_ok=bool(ci and isinstance(ci.get("claim_basis"),str) and ci["claim_basis"]==_digest({k:v for k,v in ci.items() if k not in ("claim_basis","_actor_name_source")}))
            if claim_ok:
                message=object_json(ci.get("message"));content=notice_text(message.get("text"))
                payload=object_json(object_json(message.get("attachment")).get("payload"))
                candidates=payload.get("buttons")
                if isinstance(candidates,list) and len(candidates)==2 and all(isinstance(x,dict) for x in candidates):
                    titles=[x.get("title") for x in candidates]
                    if titles in (["Đăng ký cơm","Không đăng ký"],["Đồng ý","Không đồng ý"]):buttons=titles
            if state=="planned" and not rec and not claim:
                status="Chờ gửi"; states.append("planned")
            else:
                result=index.get(rec.get("result_log")) if isinstance(rec.get("result_log"),str) else None
                ri=_matches(parent,result,RESULT,child)
                good=bool(claim_ok and ri and rec.get("mode")==ACTIVE and rec.get("notice_event")==parent.get("name")
                    and rec.get("child")==child and rec.get("phase")=="meal_reminder" and rec.get("state")==state
                    and state in ("accepted","rejected","held","unknown") and type(rec.get("fee_alert")) is bool
                    and rec.get("claim_log")==step.get("claim_log")==ri.get("claim_log")
                    and ri.get("state")==state and ri.get("reason")==rec.get("reason")
                    and isinstance(ri.get("receipt_basis"),str) and ri["receipt_basis"]==_digest({k:v for k,v in rec.items() if k!="result_log"})
                    and rec.get("actor_zalo")==parent.get("recipient_zalo_user")
                    and all(ci.get(k)==rec.get(k) for k in ("account_key","recipient_hash","notice_key","scope_digest","actor_zalo","binding_hashes")))
                if good:
                    stamp=site_time(rec.get("attempted_epoch_ms")); actual=local_time(stamp)
                    if state=="held" and rec.get("attempted_epoch_ms") is None:status=HELD; states.append("held")
                    elif state in ("accepted","rejected","unknown") and actual:
                        attempted=actual;attempts.append(actual);states.append(state)
                        status=ACCEPTED if state=="accepted" else "OA từ chối yêu cầu" if state=="rejected" else UNKNOWN
                        if rec.get("fee_alert"):status="Cần đối soát điều kiện gửi";states[-1]="unknown"
                    else:states.append("unknown")
                    result_on=local_time(result.get("creation"))
                    if result_on:observed.append(result_on)
                    reason=_reason(rec.get("reason"),"Cần đối soát kết quả" if state!="accepted" else "")
                else:
                    states.append("unknown")
                    if state=="claimed":reason="Đã nhận xử lý, chưa có kết quả xác nhận"
                    else:reason="Chưa có hồ sơ kết quả khớp"
            rows.append(dict(meal_date=notice_text(step.get("date"),20),period=notice_text(step.get("period"),60),
                venue=notice_text(step.get("venue"),140),status=status,reason=reason,content=content,buttons=buttons,
                attempted_on=attempted,result_on=result_on,provider_on=None,verified=False))
    if valid and all(x=="accepted" for x in states):label=ACCEPTED
    elif valid and any(x=="accepted" for x in states):label="OA tiếp nhận một phần, chưa đối soát"
    elif valid and all(x=="held" for x in states):label=HELD
    elif valid and all(x=="rejected" for x in states):label="OA từ chối yêu cầu"
    elif valid and all(x=="planned" for x in states) and action=="Chờ gửi Zalo":label="Chờ gửi"
    elif action=="Chưa liên kết" and not raw:label="Người nhận chưa liên kết"
    elif detail.get("state")=="held" and detail.get("attempted") is False and not raw:label=HELD
    else:label=UNKNOWN
    return {"recipient":notice_text(data.get("recipient"),140),"notification":{"status":label,
        "reason":_reason(detail.get("reason")),"content":"", "attempted_on":min(attempts) if attempts else None,
        "provider_on":None,"checked_on":None,"result_on":max(observed) if observed else None,
        "verified":False,"meals":rows}}

def linked_status(row):
    v=row.get("verification_state"); state=row.get("state")
    tried=local_time(row.get("attempted_on"));verified=local_time(row.get("verified_on"));accepted=local_time(row.get("accepted_on"))
    if state=="Sent" and v=="Verified success" and tried and verified and verified>=tried:
        return "Đã đối soát gửi"
    if v=="OA accepted unverified" and tried and accepted and accepted>=tried:return ACCEPTED
    if v=="Failed confirmed" and local_time(row.get("attempted_on")):return "OA từ chối yêu cầu"
    if state=="Planned" and not row.get("attempted_on"):return "Chờ đến mốc"
    if v=="Unconfigured":return "Dịch vụ chưa bật"
    if state=="Cancelled":return "Đã hủy thông báo"
    if state=="Not sent" or v=="Not attempted":return HELD
    if v=="Legacy unverified":return "Lịch sử chưa đối soát"
    return UNKNOWN

def linked_read(conference,page,size,notice_id=None):
    """Caller already checked current office + exact linked object read. Recheck
    exact native link and invitation association; only existing Meal logs.
    """
    import frappe
    from food_order_app import person_names
    from food_order_app.vptutq_events import api as a,notice_audit as audit
    rows=frappe.get_all("VPTUTQ Event Meal",filters={"conference":conference},fields=("name","event","conference"),limit_page_length=2)
    if len(rows)!=1 or rows[0].conference!=conference:frappe.throw("Không tìm thấy bữa cơm.",frappe.PermissionError)
    link=rows[0];page,size,offset=a.checked(d.pagination,page,size)
    if notice_id is not None:
        notice_id=a.checked(d.identifier,notice_id)
        matching=frappe.db.sql("""SELECT n.name FROM `tabVPTUTQ Meal Notice` n
            JOIN `tabConference Invitation` i ON i.name=n.invitation AND i.conference=%s
            WHERE n.name=%s AND n.event_meal=%s LIMIT 2""",(conference,notice_id,link.name))
        if len(matching)!=1:frappe.throw("Không tìm thấy thông báo.",frappe.PermissionError)
        result=a.checked(audit.list_logs,{"event":link.event,"event_meal":link.name,"notice_type":"Meal","notice_id":notice_id},page,size,offset,"all")
        from food_order_app.conference.notifications import _notice_text
        for item in result["items"]:
            content=object_json(item.get("content"));steps=content.get("steps")
            texts=[]
            for s in steps if isinstance(steps,list) else ():
                msg=object_json(object_json(s).get("message"));text=_notice_text(msg.get("text"))
                if text:texts.append(text)
            item["content_text"]="\n".join(texts)[:4000]
            item["reason"]=LINKED_REASON.get(item.get("reason_code"),"Cần đối soát" if item.get("reason_code") else "")
            # Verification is displayed only on the genuine verification record.
            tried=local_time(item.get("attempted_on")); verified=local_time(item.get("verified_on")); occurred=local_time(item.get("provider_occurred_on"))
            if not(item.get("phase")=="Verification" and item.get("outcome")=="Verified success" and tried and verified and occurred and verified>=tried and occurred>=tried and item.get("verification_basis")):item["verified_on"]=""
            if not tried:item["accepted_on"]=""
            for k in ("content","content_sha256","recipient_map_id","notice_id","verification_basis","id","reason_code"):item.pop(k,None)
        return result
    items,pager=a.sql_page(f"""SELECT n.name,n.due_on,n.state,n.attempt_count,n.failure_code,n.completed_on,
        {person_names.sql_snapshot('i')} AS recipient_name,n.recipient_zalo,n.evaluated_on,n.attempted_on,
        n.accepted_on,n.verified_on,n.verification_state,n.verification_checked_on,n.verification_attempt_count
        FROM `tabVPTUTQ Meal Notice` n JOIN `tabConference Invitation` i ON i.name=n.invitation AND i.conference=%s
        WHERE n.event_meal=%s ORDER BY n.due_on DESC,n.name DESC""",(conference,link.name),page,size)
    result=[]
    for r in items:
        item=audit.list_row(r,can_retry=False);item["label"]=linked_status(item)
        if item["label"]!="Đã đối soát gửi":item["verified_on"]=""
        if not local_time(item.get("attempted_on")) or not local_time(item.get("accepted_on")) or local_time(item["accepted_on"])<local_time(item["attempted_on"]):item["accepted_on"]=""
        item["reason"]=LINKED_REASON.get(item.pop("failure_code"),"Cần đối soát" if r.failure_code else "")
        item.pop("recipient_map_id",None);item.pop("can_retry",None);result.append(item)
    return dict(pager,items=result)
