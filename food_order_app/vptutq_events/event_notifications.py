"""Private durable notice worker.

A Phase 2 site does not obtain or enable a real OA transport automatically.
The adapter and lateness policy require independent integration approval.
"""
import json

import frappe
from frappe.utils import get_datetime, now_datetime

from food_order_app.conference import access
from food_order_app.conference import api as native
from food_order_app.release_policy import production_origin

from . import api as a
from . import domain as d
from . import event_service as events
from .notice_engine import Claim,Plan,Step,run_due
from .oa_contract import ACK,REJECTED,UNCERTAIN,confirm_message

MEAL_NOTICE="VPTUTQ Meal Notice"
TABLES=(a.NOTICE,MEAL_NOTICE)
FIELDS=("name","state","due_on","recipient_zalo","notice_key","delivery_progress",
        "attempt_count","failure_code","retry_requested_on")


class Hold(ValueError):
    """Only safe reason categories may be persisted."""


def _hold(code):
    raise Hold(code)


def _require(condition,code):
    if not condition:
        _hold(code)


def _recipient(profile):
    _require(profile and profile.zalo_id and profile.oa_follower,"recipient_unavailable")
    return profile.zalo_id


def _file(event):
    _require(event.invitation_file and event.attachment_digest,"invitation_file_required")
    file=frappe.get_doc("File",event.invitation_file,for_update=True)
    _require(file.is_private and file.attached_to_doctype==a.EVENT and file.attached_to_name==event.name,
             "invitation_file_unavailable")
    body=d.exact_attachment_bytes(file.get_content(),file.get("file_size"),event.attachment_digest)
    _require(body is not None,"invitation_file_unavailable")
    return file.file_name,body


def _event_plan(row,now,profile,event):
    recipient=_recipient(profile)
    end=get_datetime(event.ends_on)
    if row.kind=="Creator":
        _require(row.recipient_zalo==event.creator_zalo and not row.invitation and row.purpose=="Recap","recipient_scope")
        counts={key:0 for key in d.RESPONSE_STATES}
        for value in frappe.db.sql("""
            SELECT response_state,COUNT(*) AS quantity FROM `tabVPTUTQ Event Guest`
            WHERE event=%s AND is_current=1 GROUP BY response_state
        """,(event.name,),as_dict=True):
            _require(value.response_state in counts,"response_state_invalid")
            counts[value.response_state]=int(value.quantity)
        text=(f"Tổng hợp sự kiện {event.title}\nThời điểm: {row.due_on}\n"
              f"Khách mời: {sum(counts.values())}\nTham dự: {counts['Attend']} · Không tham dự: {counts['Absent']} · "
              f"Dự thay: {counts['Substitute']} · Chưa phản hồi: {counts['Pending']}")
        return Plan(row.notice_key,recipient,(Step("creator_recap",{"text":text}),))
    _require(row.kind=="Guest","recipient_scope")
    invitation=frappe.db.get_value(a.GUEST,{"name":row.invitation,"event":event.name,
        "zalo_user":row.recipient_zalo,"notify_selected":1,"is_current":1},"name",for_update=True)
    _require(invitation,"recipient_scope")
    summary=(f"{event.title}\nĐơn vị: {event.organizer}\nBắt đầu: {event.starts_on}\nKết thúc: {event.ends_on}\n"
             f"Địa điểm: {event.venue or ''}\n{event.summary or ''}\n{event.preparation or ''}\n{event.contact or ''}")
    can_respond=d.can_respond(events._deadline(event),end,now)
    if row.purpose=="Invitation":
        _require(row.milestone in ("creation","before_24h","before_1h") and can_respond,"response_window_closed")
        contents=_file(event)  # Validate before sending even the summary.
        return Plan(row.notice_key,recipient,(Step("summary",{"text":summary}),
            Step("invitation_file",file_digest=event.attachment_digest),
            Step("confirmation",confirm_message(event.event_code))),file=contents,
            send_before=d.effective_cutoff(events._deadline(event),end))
    if row.purpose=="Reminder":
        _require(row.milestone in ("creation","before_24h","before_1h") and now<end,"event_ended")
        message={"text":"Nhắc lịch sự kiện\n"+summary}
        if can_respond:
            first=frappe.db.get_value(a.NOTICE,{"event":event.name,"invitation":row.invitation,
                    "kind":"Guest","purpose":"Invitation"},"state")
            _require(first=="Sent","invitation_not_delivered")
            confirmation=confirm_message(event.event_code)
            message["text"]+="\n"+confirmation["text"]
            message["attachment"]=confirmation["attachment"]
        return Plan(row.notice_key,recipient,(Step("reminder",message),),
            send_before=d.effective_cutoff(events._deadline(event),end) if can_respond else end)
    _require(row.purpose=="Status" and row.milestone in ("start","end"),"invalid_milestone")
    text=("Sự kiện bắt đầu\n" if row.milestone=="start" else "Sự kiện kết thúc · Xin cảm ơn\n")+summary
    return Plan(row.notice_key,recipient,(Step("event_status",{"text":text}),))


def _meal_plan(row,now,profile,link,conf):
    _require(native._state(conf,now) in (native.OPEN,native.SCHEDULED) and now<get_datetime(link.meal_ends_on),
             "registration_window_closed")
    invitation=frappe.db.get_value(native.INVITE,{"name":row.invitation,"conference":conf.name,
        "zalo_user":row.recipient_zalo},"name",for_update=True)
    _require(invitation,"recipient_scope")
    origin=production_origin()
    _require(origin,"origin_unavailable")
    text=(f"{conf.conference_name}\nBữa ăn: {link.meal_starts_on}\nĐịa điểm: {conf.venue}\n"
          f"Hạn đăng ký: {conf.deadline}\nĐăng ký: {origin+access.auth_path(conf.name)}")
    return Plan(row.notice_key,_recipient(profile),(Step("meal_reminder",{"text":text}),),
        send_before=min(get_datetime(conf.deadline),get_datetime(link.meal_ends_on)))


class FrappeNoticeStore:
    """Worker-only commits enforce exactly one active attempt per notice."""
    def __init__(self, plan_validator=None):
        self._plan_validator = plan_validator

    def due(self,now,limit):
        rows=[]
        for doctype in TABLES:
            values=frappe.db.sql(f"""
                SELECT name,due_on FROM `tab{doctype}` WHERE state='Planned' AND due_on<=%s
                ORDER BY due_on,name LIMIT %s
            """,(now,limit),as_dict=True)
            rows.extend((get_datetime(value.due_on),doctype,value.name) for value in values)
        result=[(doctype,name) for _,doctype,name in sorted(rows)[:limit]]
        # The due scan is only a hint. Never keep that older REPEATABLE READ
        # snapshot across a later atomic claim or metadata edit.
        frappe.db.rollback()
        return result

    def _get(self,ref):
        doctype,name=ref
        if doctype not in TABLES:
            raise ValueError("invalid notice type")
        extra=("event","invitation","kind","purpose","milestone") if doctype==a.NOTICE else ("event_meal","invitation")
        return frappe.db.get_value(doctype,name,FIELDS+extra,as_dict=True,for_update=True)

    def _lock_context(self,ref):
        doctype,name=ref
        if doctype not in TABLES:
            raise ValueError("invalid notice type")
        parent_field="event" if doctype==a.NOTICE else "event_meal"
        hint=frappe.db.get_value(doctype,name,(parent_field,"recipient_zalo"),as_dict=True)
        # Unlocked hint contains only immutable routing IDs; discard its
        # snapshot before acquiring current locks. Same user→parent→notice
        # order as the corresponding authorized edit.
        frappe.db.rollback()
        if not hint:
            return None,None,None,None
        profile=access.profile(hint.recipient_zalo,lock=True)
        parent_id=hint.get(parent_field)
        if doctype==a.NOTICE:
            parent=events._event(parent_id,lock=True)
            native_conf=None
        else:
            parent=frappe.get_doc(a.EVENT_MEAL,parent_id,for_update=True)
            native_conf=native._conference(parent.conference,True)
        row=self._get(ref)
        if not row or row.get(parent_field)!=parent_id or row.recipient_zalo!=hint.recipient_zalo:
            frappe.db.rollback()
            return None,None,None,None
        return row,profile,parent,native_conf

    @staticmethod
    def _progress(row):
        data=json.loads(row.delivery_progress or "{}")
        if not isinstance(data,dict):
            raise ValueError("invalid progress")
        return data

    @staticmethod
    def _write(ref,values):
        # Only worker fields on one explicitly selected private notice.
        frappe.db.set_value(ref[0],ref[1],values)
        frappe.db.commit()

    def begin(self,ref,now,*,max_lateness_seconds):
        row,profile,parent,native_conf=self._lock_context(ref)
        now=now_datetime()
        if not row or row.state!="Planned" or get_datetime(row.due_on)>now:
            frappe.db.rollback()
            return None
        try:
            if not row.retry_requested_on and (now-get_datetime(row.due_on)).total_seconds()>max_lateness_seconds:
                _hold("past_milestone")
            plan=_event_plan(row,now,profile,parent) if ref[0]==a.NOTICE else _meal_plan(row,now,profile,parent,native_conf)
            if self._plan_validator:
                hold_reason=self._plan_validator(plan)
                if hold_reason:
                    _hold(hold_reason)
            previous=self._progress(row)
            acknowledged=tuple(previous.get("acknowledged",[]))
            if previous and (previous.get("fingerprint")!=plan.fingerprint or previous.get("active_step") or len(acknowledged)>=len(plan.steps) or
                tuple(step.name for step in plan.steps)[:len(acknowledged)]!=acknowledged):
                _hold("delivery_context_changed")
            attempt=int(row.attempt_count or 0)+1
            progress={"fingerprint":plan.fingerprint,"acknowledged":list(acknowledged),"active_step":None,"attempt":attempt}
        except Hold as exc:
            self._write(ref,{"state":"Needs review","failure_code":str(exc),"retry_requested_on":None})
            return None
        except Exception:
            self._write(ref,{"state":"Needs review","failure_code":"invalid_notice_context","retry_requested_on":None})
            return None
        self._write(ref,{"state":"Sending","attempt_count":attempt,"delivery_progress":d.canonical(progress),
                         "failure_code":None,"retry_requested_on":None})
        return Claim(ref,attempt,plan,acknowledged)

    def _active(self,claim):
        row=self._get(claim.ref)
        if not row or row.state!="Sending" or int(row.attempt_count or 0)!=claim.attempt:
            frappe.db.rollback()
            return None,None
        progress=self._progress(row)
        if progress.get("attempt")!=claim.attempt or progress.get("fingerprint")!=claim.plan.fingerprint:
            frappe.db.rollback()
            return None,None
        return row,progress

    def claim_step(self,claim,step,now):
        row,profile,parent,native_conf=self._lock_context(claim.ref)
        now=now_datetime()
        if not row or row.state!="Sending" or int(row.attempt_count or 0)!=claim.attempt:
            frappe.db.rollback()
            return False
        progress=self._progress(row)
        names=[item.name for item in claim.plan.steps]
        ack=progress.get("acknowledged",[])
        if (progress.get("attempt")!=claim.attempt or progress.get("fingerprint")!=claim.plan.fingerprint
                or progress.get("active_step") or list(names[:len(ack)])!=ack
                or len(ack)>=len(names) or names[len(ack)]!=step):
            frappe.db.rollback()
            return False
        try:
            _require(_recipient(profile)==claim.plan.recipient,"recipient_changed")
            if claim.ref[0]==a.NOTICE and row.kind=="Guest":
                _require(frappe.db.get_value(a.GUEST,{"name":row.invitation,"event":parent.name,
                    "zalo_user":row.recipient_zalo,"notify_selected":1,"is_current":1},"name",for_update=True),"recipient_scope")
                if row.purpose=="Invitation":
                    _require(d.can_respond(events._deadline(parent),get_datetime(parent.ends_on),now),"response_window_closed")
                    if step=="invitation_file":
                        _require(_file(parent)==claim.plan.file,"invitation_file_unavailable")
                elif row.purpose=="Reminder":
                    _require(now<get_datetime(parent.ends_on),"event_ended")
                    if claim.plan.steps[len(ack)].message.get("attachment"):
                        _require(d.can_respond(events._deadline(parent),get_datetime(parent.ends_on),now),"response_window_closed")
            elif claim.ref[0]==MEAL_NOTICE:
                _require(native._state(native_conf,now) in (native.OPEN,native.SCHEDULED)
                         and now<get_datetime(parent.meal_ends_on),"registration_window_closed")
                _require(frappe.db.get_value(native.INVITE,{"name":row.invitation,"conference":native_conf.name,
                    "zalo_user":row.recipient_zalo},"name",for_update=True),"recipient_scope")
        except Hold as exc:
            self._write(claim.ref,{"state":"Needs review","failure_code":str(exc)})
            return "held"
        except Exception:
            self._write(claim.ref,{"state":"Needs review","failure_code":"invalid_notice_context"})
            return "held"
        progress["active_step"]=step
        self._write(claim.ref,{"delivery_progress":d.canonical(progress)})
        return True

    def finish_step(self,claim,step,outcome,now):
        row,progress=self._active(claim)
        if not row:
            return False
        if progress.get("active_step")!=step or outcome not in (ACK,REJECTED,UNCERTAIN):
            frappe.db.rollback()
            return False
        values={"failure_code":None}
        if outcome==ACK:
            progress["acknowledged"].append(step)
            progress["active_step"]=None
            if len(progress["acknowledged"])==len(claim.plan.steps):
                values.update(state="Sent",completed_on=now)
        elif outcome==REJECTED:
            progress["active_step"]=None
            values.update(state="Failed",failure_code="provider_rejected")
        else:
            # Preserve the uncertain active step. Never retry automatically.
            values.update(state="Needs review",failure_code="provider_uncertain")
        values["delivery_progress"]=d.canonical(progress)
        self._write(claim.ref,values)
        return True

    def needs_review(self,claim,reason):
        row,progress=self._active(claim)
        if row:
            safe_reason=reason if reason in ("invalid_progress","response_window_closed") else "invalid_progress"
            self._write(claim.ref,{"state":"Needs review","failure_code":safe_reason})


def scheduled_notices():
    """Private scheduler hook; production OA remains explicitly disabled by default."""
    from .production_oa import dispatch_configured

    return dispatch_configured(run_authorized)


def run_authorized(adapter,*,max_lateness_seconds,limit=100,plan_validator=None):
    # Private callable only, no browser argument can select an adapter.
    return run_due(FrappeNoticeStore(plan_validator),adapter,now_datetime(),
                   max_lateness_seconds=max_lateness_seconds,limit=limit,clock=now_datetime)


def retry_notice():
    user,body=a.post_payload()
    a.checked_keys(body,{"notice_type","notice_id","reason"})
    table={"event":a.NOTICE,"meal":MEAL_NOTICE}.get(body["notice_type"]) if isinstance(body["notice_type"],str) else None
    if not table:
        a.fail("Loại thông báo không hợp lệ.")
    notice_id=a.checked(d.identifier,body["notice_id"])
    reason=a.checked(d.text,body["reason"],maximum=500,required=True,multiline=True)
    parent=frappe.db.get_value(table,notice_id,"event" if table==a.NOTICE else "event_meal")
    if not parent:
        identity_deny()
    event_id=parent if table==a.NOTICE else frappe.db.get_value(a.EVENT_MEAL,parent,"event")
    event=events._event(event_id,lock=True)
    if not events._edit_allowed(event,user,lock=True):
        identity_deny()
    row=FrappeNoticeStore()._get((table,notice_id))
    if not row or row.state!="Failed" or row.failure_code!="provider_rejected":
        a.fail("Chỉ gửi lại có chủ đích thông báo đã bị từ chối gửi.")
    progress=FrappeNoticeStore._progress(row)
    if not progress or progress.get("active_step"):
        a.fail("Cần đối soát thông báo chưa rõ kết quả.")
    # Same transaction as audit; no network/worker execution by the page.
    frappe.db.set_value(table,notice_id,{"state":"Planned","retry_requested_on":now_datetime(),"failure_code":None})
    events._audit(event.name,user,"Yêu cầu gửi lại thông báo",{"notice_id":notice_id,"kind":body["notice_type"],
                                                              "reason":reason,"attempt_count":int(row.attempt_count or 0)})
    return {"id":notice_id,"state":"Planned"}


def identity_deny():
    from .identity import deny
    deny()
