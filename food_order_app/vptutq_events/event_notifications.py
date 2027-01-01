"""Private durable notice worker.

A Phase 2 site does not obtain or enable a real OA transport automatically.
The adapter and lateness policy require independent integration approval.
"""
import json
from datetime import datetime, timedelta
from urllib.parse import urlencode,urlsplit
from hashlib import sha256

import frappe
from food_order_app import person_names
from frappe.utils import get_datetime, now_datetime

from food_order_app.conference import access
from food_order_app.conference import api as native
from food_order_app.release_policy import production_origin

from . import api as a
from . import domain as d
from . import notice_audit as audit
from . import event_service as events
from . import oa_identity
from .notice_engine import Claim,Plan,Step,run_due
from .oa_contract import ACK,REJECTED,UNCERTAIN,Outcome,confirm_message,command_text
from food_order_app import secure_oa

MEAL_NOTICE="VPTUTQ Meal Notice"
TABLES=(a.NOTICE,MEAL_NOTICE)
FIELDS=("name","state","due_on","recipient_zalo","notice_key","delivery_progress",
        "attempt_count","failure_code","retry_requested_on","evaluated_on","verification_state",
        "verification_attempt_count","verification_next_on","attempted_on","accepted_on","verified_on")


class Hold(ValueError):
    """Only safe reason categories may be persisted."""


def _hold(code):
    raise Hold(code)


def _require(condition,code):
    if not condition:
        _hold(code)


def _recipient(profile,pilot=None):
    if pilot is None:uid=oa_identity.recipient(profile,require_account=True)
    else:
        from .owner_pilot_authority import PilotAuthority
        uid=pilot.resolve_native_recipient(profile) if type(pilot) is PilotAuthority else None
    _require(uid,"recipient_unavailable")
    return uid


def _file(event):
    _require(event.invitation_file and event.attachment_digest,"invitation_file_required")
    file=frappe.get_doc("File",event.invitation_file,for_update=True)
    _require(file.is_private and file.attached_to_doctype==a.EVENT and file.attached_to_name==event.name,
             "invitation_file_unavailable")
    body=d.exact_attachment_bytes(file.get_content(),file.get("file_size"),event.attachment_digest)
    _require(body is not None,"invitation_file_unavailable")
    return file.file_name,body


def _event_steps(row,now,event):
    """One canonical content builder for intended audit and actual send."""
    end=get_datetime(event.ends_on)
    if row.kind=="Creator":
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
        return (Step("creator_recap",{"text":text}),),None
    summary=(f"{event.title}\nĐơn vị: {event.organizer}\nBắt đầu: {event.starts_on}\nKết thúc: {event.ends_on}\n"
             f"Địa điểm: {event.venue or ''}\n{event.summary or ''}\n{event.preparation or ''}\n{event.contact or ''}")
    can_respond=d.can_respond(events._deadline(event),end,now)
    if row.purpose=="Invitation":
        return (Step("summary",{"text":summary}),Step("invitation_file",file_digest=event.attachment_digest or ""),
                Step("confirmation",_invitation_confirmation(row,event))),d.effective_cutoff(events._deadline(event),end)
    if row.purpose=="Reminder":
        message={"text":"Nhắc lịch sự kiện\n"+summary}
        if can_respond:
            confirmation=_confirmation(event.event_code)
            message["text"]+="\n"+confirmation["text"]
            if "attachment" in confirmation:message["attachment"]=confirmation["attachment"]
        return (Step("reminder",message),),d.effective_cutoff(events._deadline(event),end) if can_respond else end
    _require(row.purpose=="Status" and row.milestone in ("start","end"),"invalid_milestone")
    text=("Sự kiện bắt đầu\n" if row.milestone=="start" else "Sự kiện kết thúc · Xin cảm ơn\n")+summary
    return (Step("event_status",{"text":text}),),None


def _confirmation(code):
    # Current documented OA CS supports text, not the old button payload.
    # Keep exact verifiable response grammar; no paid/undocumented template.
    if secure_oa.required(getattr(frappe,"conf",{})):return {"text":command_text(code).replace("N\u1ebfu n\u00fat kh\u00f4ng hi\u1ec3n th\u1ecb, tr\u1ea3 l\u1eddi ", "Tr\u1ea3 l\u1eddi ")}
    return confirm_message(code)


def _invitation_confirmation(row,event):
    """One existing secure invite text step; never alter old retry fingerprints.

    Deployment pins a site-local cutover once, before new notices are created.
    No link for legacy/mock, invalid config, or older immutable notice rows.
    """
    message=_confirmation(event.event_code)
    c=frappe.conf
    if (c.get("vptutq_oa_secure_enabled") is not True or row.kind!="Guest"
            or row.purpose!="Invitation" or not row.invitation or row.event!=event.name):
        return message
    raw=c.get("vptutq_event_web_link_from")
    try:
        if not isinstance(raw,str):return message
        cutover=datetime.strptime(raw,"%Y-%m-%d %H:%M:%S")
        if cutover.strftime("%Y-%m-%d %H:%M:%S")!=raw:return message
        created=get_datetime(row.creation) if row.creation else None
        if not created or created.tzinfo is not None or created<cutover:return message
        event_id=d.identifier(event.name)
        origin=production_origin()
        site=str(getattr(frappe.local,"site","") or "")
        p=urlsplit(origin or "")
        host=p.hostname
        if (not host or origin!="https://"+host or site!=host or "." not in host
                or host.endswith((".localhost",".local",".test",".example",".invalid",".internal"))
                or c.get("vptutq_oa_site")!=site or c.get("vptutq_oa_origin")!=origin):
            return message
    except (ValueError,TypeError,AttributeError,d.Invalid):
        return message
    # Keep exact response grammar and one existing text step. A new URL has
    # no UID/capability; the web entry independently verifies the actual actor.
    from .production_oa import MAX_OA_TEXT
    text=message["text"]+"\nXem và phản hồi sự kiện: "+origin+"/su-kien?"+urlencode({"event":event_id})
    _require(len(text)<=MAX_OA_TEXT,"provider_text_limit")
    return {"text":text}


def _event_plan(row,now,profile,event,*,pilot=None):
    recipient=_recipient(profile) if pilot is None else _recipient(profile,pilot)
    end=get_datetime(event.ends_on)
    if row.kind=="Creator":
        _require(row.recipient_zalo==event.creator_zalo and not row.invitation and row.purpose=="Recap","recipient_scope")
        steps,cutoff=_event_steps(row,now,event)
        return Plan(row.notice_key,recipient,steps,send_before=cutoff)
    _require(row.kind=="Guest","recipient_scope")
    invitation=frappe.db.get_value(a.GUEST,{"name":row.invitation,"event":event.name,
        "zalo_user":row.recipient_zalo,"notify_selected":1,"is_current":1},"name",for_update=True)
    _require(invitation,"recipient_scope")
    can_respond=d.can_respond(events._deadline(event),end,now)
    contents=None
    if row.purpose=="Invitation":
        _require(row.milestone in ("creation","before_24h","before_1h") and can_respond,"response_window_closed")
        contents=_file(event)
    elif row.purpose=="Reminder":
        _require(row.milestone in ("creation","before_24h","before_1h") and now<end,"event_ended")
        if can_respond:
            first=frappe.db.get_value(a.NOTICE,{"event":event.name,"invitation":row.invitation,
                "kind":"Guest","purpose":"Invitation"},("state","verification_state"),as_dict=True)
            _require(first and first.state=="Sent" and first.verification_state=="Verified success","invitation_not_verified")
    else:
        _require(row.purpose=="Status" and row.milestone in ("start","end"),"invalid_milestone")
    steps,cutoff=_event_steps(row,now,event)
    return Plan(row.notice_key,recipient,steps,file=contents,send_before=cutoff)


def _meal_steps(link,conf,origin):
    text=(f"{conf.conference_name}\nBữa ăn: {link.meal_starts_on}\nĐịa điểm: {conf.venue}\n"
          f"Hạn đăng ký: {conf.deadline}\nĐăng ký: "+(origin+access.auth_path(conf.name) if origin else ""))
    return (Step("meal_reminder",{"text":text}),),min(get_datetime(conf.deadline),get_datetime(link.meal_ends_on))


def _meal_plan(row,now,profile,link,conf,*,pilot=None):
    _require(native._state(conf,now) in (native.OPEN,native.SCHEDULED) and now<get_datetime(link.meal_ends_on),
             "registration_window_closed")
    invitation=frappe.db.get_value(native.INVITE,{"name":row.invitation,"conference":conf.name,
        "zalo_user":row.recipient_zalo},"name",for_update=True)
    _require(invitation,"recipient_scope")
    origin=production_origin()
    _require(origin,"origin_unavailable")
    steps,cutoff=_meal_steps(link,conf,origin)
    return Plan(row.notice_key,_recipient(profile) if pilot is None else _recipient(profile,pilot),steps,send_before=cutoff)


def _intent(ref,row,profile,parent,conf,now):
    """Safe current intended content, not an inferred send or historical body."""
    is_event=ref[0]==a.NOTICE
    # Human-readable evaluation witness only; never change _event_plan /
    # _meal_plan steps, provider target, retry fingerprint or old log rows.
    person_name=person_names.value(profile) if profile else None
    if row.invitation:
        snapshot=frappe.db.get_value(a.GUEST if is_event else native.INVITE,row.invitation,
                                     ("guest_name","guest_name_source"),as_dict=True)
        person_name=person_names.snapshot(snapshot,profile)["display_name"]
    context={"event":parent.name if is_event else parent.event,"event_meal":None if is_event else parent.name,
        "notice_type":"Event" if is_event else "Meal","notice_id":row.name,"notice_key":row.notice_key,
        "recipient_zalo":row.recipient_zalo,"recipient_name":person_name or "Người nhận",
        "recipient_uid":oa_identity.recipient(profile),"due_on":row.due_on,"source_revision":int(parent.get("revision") or 0)}
    # Cancelled historic rows without a prior frozen body cannot be reconstructed.
    names=(("creator_recap",) if row.kind=="Creator" else
           ("summary","invitation_file","confirmation") if row.purpose=="Invitation" else
           ("reminder",) if row.purpose=="Reminder" else ("event_status",)) if is_event else ("meal_reminder",)
    unavailable={"steps":[{"name":name} for name in names],"source":"source_unavailable"}
    if row.state=="Cancelled":return context,unavailable
    try:
        steps,_=_event_steps(row,now,parent) if is_event else _meal_steps(parent,conf,production_origin())
        output=[]
        for step in steps:
            if step.name=="invitation_file":
                record=frappe.db.get_value("File",{"name":parent.invitation_file,"is_private":1,
                    "attached_to_doctype":a.EVENT,"attached_to_name":parent.name},("name","file_name","file_size"),as_dict=True) if parent.invitation_file else None
                output.append({"name":step.name,"file":{"name":record.file_name if record else "",
                    "size":int(record.file_size or 0) if record else None,"sha256":parent.attachment_digest or "",
                    "file_id":record.name if record else None,"present":bool(record)}})
            else:
                output.append({"name":step.name,"message":step.message})
        return context,{"steps":output,"source":"current_intent"}
    except Exception:
        return context,unavailable


def _eligible_due(row,now):
    return bool(row and get_datetime(row.due_on)<=now and (row.state=="Planned" or
        (row.state in ("Needs review","Cancelled") and not row.evaluated_on and not int(row.attempt_count or 0))))


def _latest_verification_state(row):
    value=row.get("verification_state")
    if row.state=="Sent" and value!="Verified success":
        return "Legacy unverified"
    return value or "Not evaluated"


class FrappeNoticeStore:
    """Worker-only commits enforce exactly one active attempt per notice."""
    def __init__(self, plan_validator=None,account_key=None,*,pilot=None):
        if pilot is not None:
            from .owner_pilot_authority import PilotAuthority
            _require(type(pilot) is PilotAuthority,"invalid_owner_pilot_authority")
        self.pilot=pilot
        self._plan_validator = plan_validator
        self._account_key=account_key if isinstance(account_key,str) and len(account_key)==64 and all(c in "0123456789abcdef" for c in account_key) else None

    def _pilot_reserved(self,ref,now):
        # Ordinary store always honors only exact private signed reservation.
        # Future scoped pilot subclass requires separate current dispatch grant
        # before bypassing its own reservation; never a public parameter.
        if self.pilot is not None and self.pilot.owns_dispatch_ref(ref,now):return False
        from . import owner_pilot_reservation_native as reserve
        return ref in reserve.active_reserved_refs(frappe,now,only_ref=ref)

    def due(self,now,limit):
        from . import owner_pilot_reservation_native as reserve
        reserved=frozenset(reserve.active_reserved_refs(frappe,now))
        # At most two exact owner notice refs; release native reservation locks
        # before the ordinary read scan. Overfetch backfills reserved rows so
        # unrelated users cannot be starved by holding pilot notices.
        frappe.db.rollback()
        if len(reserved)>2:raise Hold("invalid_owner_pilot_reservation")
        rows=[]
        for doctype in TABLES:
            values=frappe.db.sql(f"""
                SELECT name,due_on FROM `tab{doctype}` WHERE due_on<=%s
                 AND (state='Planned' OR (state IN ('Needs review','Cancelled')
                       AND evaluated_on IS NULL AND COALESCE(attempt_count,0)=0
                       AND COALESCE(failure_code,'')<>'notice_worker_interrupted'))
                ORDER BY due_on,name LIMIT %s
            """,(now,limit+len(reserved)),as_dict=True)
            rows.extend((get_datetime(value.due_on),doctype,value.name) for value in values)
        result=[(doctype,name) for _,doctype,name in sorted(rows) if (doctype,name) not in reserved][:limit]
        # The due scan is only a hint. Never keep that older REPEATABLE READ
        # snapshot across a later atomic claim or metadata edit.
        frappe.db.rollback()
        return result

    def _get(self,ref):
        doctype,name=ref
        if doctype not in TABLES:
            raise ValueError("invalid notice type")
        extra=("event","invitation","kind","purpose","milestone","creation") if doctype==a.NOTICE else ("event_meal","invitation")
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

    @staticmethod
    def _evaluation(context,snapshot,attempt,now,outcome,reason=None,acknowledged=()):
        evaluation=audit.append(context,phase="Evaluation",attempt_no=attempt,observed_on=now,
                                outcome=outcome,reason=reason,content=snapshot)
        for item in snapshot["steps"]:
            if item["name"] in acknowledged:
                step_outcome,step_reason="OA accepted unverified","prior_step_acknowledged"
            else:
                step_outcome,step_reason=outcome,reason
            audit.append(context,phase="Evaluation",attempt_no=attempt,step=item["name"],observed_on=now,
                         outcome=step_outcome,reason=step_reason,content=audit.step_snapshot(snapshot,item["name"]))
        return evaluation

    @staticmethod
    def _blocked(context,snapshot,attempt,now,acknowledged,after_step,reason):
        names=[item["name"] for item in snapshot["steps"]]
        remaining=names[names.index(after_step)+1:] if after_step in names else names
        for name in remaining:
            if name not in acknowledged:
                content=audit.step_snapshot(snapshot,name)
                audit.append(context,phase="Result",attempt_no=attempt,step=name,observed_on=now,
                             outcome="Not attempted",reason=reason,content_sha=d.digest(content))

    def _not_sent(self,ref,row,context,snapshot,now,reason,unconfigured=False):
        # No claim, transport or auto-resend. A prior explicit failed-only
        # retry with partial ACK remains a known failure, not a new send.
        try:previous=self._progress(row)
        except Exception:
            previous={};reason="invalid_notice_context";unconfigured=False
        failed_retry=bool(row.retry_requested_on and previous and int(row.attempt_count or 0)>0)
        state=("Cancelled" if row.state=="Cancelled" else "Failed" if failed_retry else
               "Not sent" if unconfigured and snapshot["source"]=="current_intent" else "Needs review")
        outcome="Unconfigured" if unconfigured else "Not attempted"
        # Bind prior actual account when available; never rebind historical ACK.
        context["account_key"]=previous.get("account_key")
        self._evaluation(context,snapshot,int(row.attempt_count or 0),now,outcome,reason,previous.get("acknowledged",()))
        values={"state":state,"evaluated_on":now,"verification_state":outcome,
                "failure_code":"provider_rejected" if failed_retry else reason,"retry_requested_on":None}
        values.update(self.hold_metadata(row,now,reason,unconfigured))
        self._write(ref,values)
        return None

    def evaluate_offline(self,ref,now,reason):
        row,profile,parent,native_conf=self._lock_context(ref)
        now=now_datetime()
        if self._pilot_reserved(ref,now):
            frappe.db.rollback();return False
        if not _eligible_due(row,now):
            frappe.db.rollback();return False
        context,snapshot=_intent(ref,row,profile,parent,native_conf,now)
        actual_reason=("cancelled_source_unavailable" if row.state=="Cancelled" else "past_milestone" if row.state=="Needs review" else reason)
        self._not_sent(ref,row,context,snapshot,now,actual_reason,unconfigured=actual_reason==reason)
        return True

    def intended(self,ref,row,profile,parent,native_conf,now):
        context,snapshot=_intent(ref,row,profile,parent,native_conf,now)
        if self.pilot is not None:context["recipient_uid"]=self.pilot.resolve_native_recipient(profile)
        return context,snapshot

    def planned(self,ref,row,profile,parent,native_conf,now):
        if self.pilot is None:return _event_plan(row,now,profile,parent) if ref[0]==a.NOTICE else _meal_plan(row,now,profile,parent,native_conf)
        return _event_plan(row,now,profile,parent,pilot=self.pilot) if ref[0]==a.NOTICE else _meal_plan(row,now,profile,parent,native_conf,pilot=self.pilot)

    def check_additional_step(self,claim,row,profile,parent,native_conf,step,now):
        pass

    # Default hooks preserve the legacy worker. Only the separately approved
    # Government transport may recover an exact zero-attempt, verified request.
    def hold_metadata(self,row,now,reason,unconfigured):return {}
    def eligible_begin(self,row,now):return _eligible_due(row,now)
    def allow_begin(self,row):return row.state=="Planned"
    def allow_late(self,row,now):return False
    def begin_progress(self,row):return self._progress(row)

    def begin(self,ref,now,*,max_lateness_seconds):
        row,profile,parent,native_conf=self._lock_context(ref)
        now=now_datetime()
        if self._pilot_reserved(ref,now):
            frappe.db.rollback();return None
        if not self.eligible_begin(row,now):
            frappe.db.rollback();return None
        context,snapshot=self.intended(ref,row,profile,parent,native_conf,now)
        if not self.allow_begin(row):
            return self._not_sent(ref,row,context,snapshot,now,"cancelled_source_unavailable" if row.state=="Cancelled" else "past_milestone")
        try:
            if not row.retry_requested_on and (now-get_datetime(row.due_on)).total_seconds()>max_lateness_seconds and not self.allow_late(row,now):
                _hold("past_milestone")
            plan=self.planned(ref,row,profile,parent,native_conf,now)
            if snapshot["source"]!="current_intent":
                _hold("invalid_notice_context")
            if self._plan_validator:
                hold_reason=self._plan_validator(plan)
                if hold_reason:_hold(hold_reason)
            previous=self.begin_progress(row)
            acknowledged=tuple(previous.get("acknowledged",[]))
            if acknowledged or previous.get("receipts"):
                _require(previous.get("account_key"),"provider_account_unbound")
                _require(previous.get("account_key")==self._account_key and all(
                    item.get("account_key")==self._account_key for item in previous.get("receipts",{}).values()),"provider_account_changed")
            if previous and (previous.get("fingerprint")!=plan.fingerprint or previous.get("active_step")
                or previous.get("verification_active") or len(acknowledged)>=len(plan.steps) or
                tuple(step.name for step in plan.steps)[:len(acknowledged)]!=acknowledged):
                _hold("delivery_context_changed")
            attempt=int(row.attempt_count or 0)+1
            context["account_key"]=self._account_key
            evaluation=self._evaluation(context,snapshot,attempt,now,"Ready",acknowledged=acknowledged)
            progress={"fingerprint":plan.fingerprint,"account_key":self._account_key,"acknowledged":list(acknowledged),"active_step":None,"attempt":attempt,
                      "evaluation_log":evaluation,"receipts":previous.get("receipts",{}),"verification_active":None}
        except Hold as exc:
            return self._not_sent(ref,row,context,snapshot,now,str(exc))
        except Exception:
            return self._not_sent(ref,row,context,snapshot,now,"invalid_notice_context")
        self._write(ref,{"state":"Sending","attempt_count":attempt,"delivery_progress":d.canonical(progress),
                         "evaluated_on":now,"verification_state":"Not attempted",
                         "failure_code":None,"retry_requested_on":None})
        return Claim(ref,attempt,plan,acknowledged)

    def _active(self,claim):
        row=self._get(claim.ref)
        if not row or row.state!="Sending" or int(row.attempt_count or 0)!=claim.attempt:
            frappe.db.rollback()
            return None,None
        progress=self._progress(row)
        if progress.get("attempt")!=claim.attempt or progress.get("fingerprint")!=claim.plan.fingerprint or progress.get("account_key")!=self._account_key:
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
                or progress.get("account_key")!=self._account_key or progress.get("active_step") or list(names[:len(ack)])!=ack
                or len(ack)>=len(names) or names[len(ack)]!=step):
            frappe.db.rollback()
            return False
        try:
            _require((_recipient(profile) if self.pilot is None else _recipient(profile,self.pilot))==claim.plan.recipient,"recipient_changed")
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
            self.check_additional_step(claim,row,profile,parent,native_conf,step,now)
        except Hold as exc:
            self._hold_claim(claim,progress,step,now,str(exc));return "held"
        except Exception:
            self._hold_claim(claim,progress,step,now,"invalid_notice_context");return "held"
        context,snapshot=audit.evaluation_context(progress["evaluation_log"])
        audit.append(context,phase="Claim",attempt_no=claim.attempt,step=step,observed_on=now,
                     outcome="Claimed",content=audit.step_snapshot(snapshot,step))
        progress["active_step"]=step
        self._write(claim.ref,{"delivery_progress":d.canonical(progress)})
        return True

    def _hold_claim(self,claim,progress,step,now,reason):
        context,snapshot=audit.evaluation_context(progress["evaluation_log"])
        content=audit.step_snapshot(snapshot,step)
        audit.append(context,phase="Result",attempt_no=claim.attempt,step=step,observed_on=now,
                     outcome="Not attempted",reason=reason,content_sha=d.digest(content))
        self._blocked(context,snapshot,claim.attempt,now,progress.get("acknowledged",()),step,"prior_step_blocked")
        self._write(claim.ref,{"state":"Needs review","failure_code":reason,"verification_state":"Not attempted"})

    def finish_step(self,claim,step,outcome,now):
        # Compatibility for private callers without a provider receipt; no
        # legacy ACK-only success is possible even through this path.
        return self.finish_outcome(claim,step,Outcome(outcome),now)

    def on_step_ack(self,claim,step,outcome,now):
        pass

    def finish_outcome(self,claim,step,outcome,now):
        row,progress=self._active(claim)
        if not row:return False
        if (progress.get("active_step")!=step or not isinstance(outcome,Outcome)
                or outcome.state not in (ACK,REJECTED,UNCERTAIN)):
            frappe.db.rollback();return False
        context,snapshot=audit.evaluation_context(progress["evaluation_log"])
        step_content=audit.step_snapshot(snapshot,step);body=step_content["steps"][0]
        attempted=audit.site_time(outcome.message_attempted_epoch_ms)
        upload_attempted=audit.site_time(outcome.upload_attempted_epoch_ms)
        values={"failure_code":None}
        if attempted:values["attempted_on"]=attempted
        mid=outcome.message_id if outcome.state==ACK and outcome.recipient==claim.plan.recipient else None
        accepted=now if mid else None
        gov_reason=getattr(outcome,"government_reason",None)
        if (isinstance(gov_reason,str) and gov_reason.startswith("gov_") and len(gov_reason)<=80
                and all(c.isascii() and (c.islower() or c=="_") for c in gov_reason)):
            before,after=getattr(outcome,"quota_before",None),getattr(outcome,"quota_after",None)
            if all(x is None or type(x) is int and 0<=x<=8 for x in (before,after)):
                progress.setdefault("gov_step_evidence",{})[step]={"reason":gov_reason,"quota_before":before,"quota_after":after}
        else:gov_reason=None
        if outcome.state==ACK:
            self.on_step_ack(claim,step,outcome,now)
            progress["acknowledged"].append(step);progress["active_step"]=None
            result="OA accepted unverified"
            values.update(verification_state=result)
            if mid:
                message=body.get("message") or {}
                expected_kind="file" if "file" in body else "template" if message.get("attachment") else "text"
                text=message.get("text")
                progress.setdefault("receipts",{})[step]={"message_id":mid,"recipient":outcome.recipient,
                    "attempt":claim.attempt,"evaluation_log":progress["evaluation_log"],"expected_kind":expected_kind,"account_key":progress.get("account_key"),
                    "text_sha256":sha256(text.encode("utf-8")).hexdigest() if isinstance(text,str) else None,
                    "attempted_epoch_ms":outcome.message_attempted_epoch_ms,"checks":0,"verified":False}
                values["accepted_on"]=now
                if outcome.message_attempted_epoch_ms:values["verification_next_on"]=now
            if len(progress["acknowledged"])==len(claim.plan.steps):
                values.update(state="Pending verification",completed_on=None)
        elif outcome.state==REJECTED:
            progress["active_step"]=None;result="Failed confirmed"
            values.update(state="Failed",failure_code="provider_rejected",verification_state=result)
        else:
            result="Unknown"
            values.update(state="Needs review",failure_code="provider_uncertain",verification_state=result)
        audit.append(context,phase="Result",attempt_no=claim.attempt,step=step,observed_on=now,
                     outcome=result,reason=gov_reason or values["failure_code"],content_sha=d.digest(step_content),
                     provider_message_id=mid,attempted_on=attempted,
                     upload_attempted_on=upload_attempted,accepted_on=accepted)
        if outcome.state!=ACK:
            self._blocked(context,snapshot,claim.attempt,now,progress.get("acknowledged",()),step,"prior_step_blocked")
        values["delivery_progress"]=d.canonical(progress)
        self._write(claim.ref,values);return True

    def needs_review(self,claim,reason):
        row,progress=self._active(claim)
        if row:
            safe_reason=reason if reason in ("invalid_progress","response_window_closed") else "invalid_progress"
            step=progress.get("active_step")
            if step:
                self._hold_claim(claim,progress,step,now_datetime(),safe_reason)
            else:
                context,snapshot=audit.evaluation_context(progress["evaluation_log"])
                self._blocked(context,snapshot,claim.attempt,now_datetime(),progress.get("acknowledged",()),None,safe_reason)
                self._write(claim.ref,{"state":"Needs review","failure_code":safe_reason,"verification_state":"Unknown"})

    def verification_due(self,now,limit):
        values=[]
        for table in TABLES:
            rows=frappe.db.sql(f"""
                SELECT name,verification_next_on FROM `tab{table}`
                 WHERE state IN ('Pending verification','Failed','Needs review')
                 AND verification_next_on IS NOT NULL AND verification_next_on<=%s
                 ORDER BY verification_next_on,name LIMIT %s
            """,(now,limit),as_dict=True)
            values.extend((get_datetime(row.verification_next_on),table,row.name) for row in rows)
        frappe.db.rollback()
        return [(table,name) for _,table,name in sorted(values)[:limit]]

    def claim_verification(self,ref,now):
        row=self._get(ref)
        if (not row or row.state not in ("Pending verification","Failed","Needs review")
                or not row.verification_next_on or get_datetime(row.verification_next_on)>now):
            frappe.db.rollback();return None
        progress=self._progress(row)
        if progress.get("verification_active"):
            frappe.db.rollback();return None
        selected={step:data for step,data in progress.get("receipts",{}).items() if not data.get("verified")
                  and data.get("attempted_epoch_ms") and int(data.get("checks") or 0)<3}
        if not selected:
            self._write(ref,{"verification_next_on":None});return None
        recipients={data["recipient"] for data in selected.values()}
        if len(recipients)!=1:
            self._write(ref,{"verification_next_on":None,"verification_state":"Unknown"});return None
        round_no=int(row.verification_attempt_count or 0)+1
        bound=progress.get("account_key")
        if not bound or bound!=self._account_key or any(item.get("account_key")!=bound for item in selected.values()):
            reason="provider_account_unbound" if not bound else "provider_account_changed"
            for step,item in selected.items():
                context,snapshot=audit.evaluation_context(item["evaluation_log"])
                audit.append(context,phase="Verification",attempt_no=int(item["attempt"]),step=step,observed_on=now,
                    outcome="OA accepted unverified",reason=reason,content_sha=d.digest(audit.step_snapshot(snapshot,step)),
                    verification_round=round_no,provider_message_id=item["message_id"])
            self._write(ref,{"verification_next_on":None,"failure_code":row.failure_code if row.state=="Failed" else reason})
            return None
        for item in selected.values():item["checks"]=int(item.get("checks") or 0)+1
        progress["verification_active"]=round_no
        self._write(ref,{"verification_attempt_count":round_no,"verification_checked_on":now,"verification_next_on":None,
                         "delivery_progress":d.canonical(progress)})
        return {"round":round_no,"recipient":next(iter(recipients)),"steps":selected}

    def finish_verification(self,ref,claim,verified,now):
        row=self._get(ref)
        if not row:
            frappe.db.rollback();return False
        progress=self._progress(row)
        if progress.get("verification_active")!=claim["round"]:
            frappe.db.rollback();return False
        last_reason=None
        for step,old in claim["steps"].items():
            receipt=progress.get("receipts",{}).get(step)
            if (not receipt or receipt.get("message_id")!=old["message_id"]
                    or receipt.get("recipient")!=claim["recipient"] or receipt.get("account_key")!=self._account_key):
                frappe.db.rollback();return False
            result=verified.get(step,{})
            context,snapshot=audit.evaluation_context(receipt["evaluation_log"])
            content=audit.step_snapshot(snapshot,step)
            if result.get("verified") is True:
                receipt.update(verified=True,verification_basis=result["basis"],verified_on=str(now),
                               provider_message_time=result["message_time"])
                outcome="Verified success";reason=None
            else:
                outcome="OA accepted unverified";reason=result.get("reason") or "verification_unavailable"
                last_reason=reason
            audit.append(context,phase="Verification",attempt_no=int(receipt["attempt"]),step=step,observed_on=now,
                outcome=outcome,reason=reason,content_sha=d.digest(content),verification_round=claim["round"],
                provider_message_id=receipt["message_id"],provider_message_time=result.get("message_time"),
                verification_basis=result.get("basis"),verified_on=now if receipt.get("verified") else None)
        progress["verification_active"]=None
        receipts=progress.get("receipts",{})
        all_verified=bool(progress.get("acknowledged")) and all(receipts.get(x,{}).get("verified") for x in progress["acknowledged"])
        pending=any(not item.get("verified") and item.get("attempted_epoch_ms") and int(item.get("checks") or 0)<3 for item in receipts.values())
        values={"delivery_progress":d.canonical(progress),"verification_next_on":now+timedelta(seconds=60) if pending else None,
                "verification_checked_on":now}
        if last_reason and row.state=="Pending verification":values["failure_code"]=last_reason
        if all_verified and row.state=="Pending verification":
            values.update(state="Sent",verification_state="Verified success",verified_on=now,completed_on=now,failure_code=None)
        self._write(ref,values);return True


    def isolate_exception(self,ref):
        # Never replay an active possibly invoked step. Keep malformed work
        # out of the repeated due prefix with a safe operator-visible hold.
        frappe.db.rollback()
        try:
            row=self._get(ref)
            if row and row.state=="Planned":
                self._write(ref,{"state":"Needs review","failure_code":"notice_worker_interrupted","verification_state":"Unknown"})
            elif row and row.state in ("Needs review","Cancelled") and not row.evaluated_on and not int(row.attempt_count or 0):
                self._write(ref,{"failure_code":"notice_worker_interrupted"})
            elif row and row.state in ("Pending verification","Failed","Needs review") and row.verification_next_on:
                self._write(ref,{"verification_next_on":None,"failure_code":row.failure_code if row.state=="Failed" else "notice_worker_interrupted"})
            else:frappe.db.rollback()
        except Exception:
            frappe.db.rollback()


def evaluate_due_offline(reason):
    store=FrappeNoticeStore()
    evaluated=0
    unresolved=0
    for ref in store.due(now_datetime(),100):
        try:evaluated+=int(store.evaluate_offline(ref,now_datetime(),reason))
        except Exception:
            # Healthy rows still get their own evaluation/log. Corrupt or
            # missing linkage remains unresolved for the next tick; no fake
            # success or underlying personal content is logged here.
            store.isolate_exception(ref);unresolved+=1
    return {"evaluated":evaluated,"evaluation_unresolved":unresolved,"no_provider":True}


def reconcile_pending(verify,*,account_key=None):
    store=FrappeNoticeStore(account_key=account_key);checks=0;unresolved=0
    for ref in store.verification_due(now_datetime(),20):
        try:
            claim=store.claim_verification(ref,now_datetime())
            if not claim:continue
            try:result=verify(claim["recipient"],claim["steps"])
            except Exception:result={}
            if store.finish_verification(ref,claim,result,now_datetime()):checks+=1
        except Exception:
            store.isolate_exception(ref);unresolved+=1
    return {"verification_rounds":checks,"verification_unresolved":unresolved}


def scheduled_notices():
    """Independent VPTUTQ due evaluation runs even without OA credentials."""
    from .production_oa import dispatch_configured
    return dispatch_configured(run_authorized,offline=evaluate_due_offline,reconcile=reconcile_pending)


def run_authorized(adapter,*,max_lateness_seconds,limit=100,plan_validator=None):
    # Private callable, actual outgoing ACK is never final verified success.
    return run_due(FrappeNoticeStore(plan_validator,account_key=getattr(adapter,"account_key",None)),adapter,now_datetime(),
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
    if not progress or progress.get("active_step") or progress.get("verification_active"):
        a.fail("Cần đối soát thông báo chưa rõ kết quả.")
    # Same transaction as audit; no network/worker execution by the page.
    frappe.db.set_value(table,notice_id,{"state":"Planned","retry_requested_on":now_datetime(),"failure_code":None})
    events._audit(event.name,user,"Yêu cầu gửi lại thông báo",{"notice_id":notice_id,"kind":body["notice_type"],
                                                              "reason":reason,"attempt_count":int(row.attempt_count or 0)})
    return {"id":notice_id,"state":"Planned"}


def identity_deny():
    from .identity import deny
    deny()
