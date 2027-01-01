import secrets
import re
from datetime import datetime, timedelta
from hashlib import sha256

import frappe
from frappe.utils import get_datetime, now_datetime

from food_order_app import qa_origin
from food_order_app.conference import access
from food_order_app.lunch_extensions.notifications import active_manager_recipients
from food_order_app.payment import direct_message_payload

MOCKED = "Đã gửi giả lập"
UNLINKED = "Chưa liên kết"
FAILED = "Gửi giả lập thất bại"


def require_mock():
    from food_order_app.conference.demo import conference_demo_request

    if not (conference_demo_request() or frappe.flags.vptutq_presentation):
        frappe.throw("Gửi Zalo hội nghị hiện chỉ có ở chế độ giả lập localhost.", frappe.PermissionError)


QUEUED = "Chờ gửi Zalo"
SENDING = "Đang gửi Zalo"
DELIVERED = "Đã gửi Zalo"
DELIVERY_FAILED = "Chưa xác nhận gửi Zalo"
ACTIVE_ACCEPTED = "OA đã tiếp nhận"


def transport_mode():
    from food_order_app.conference.demo import conference_demo_request, demo_site
    from food_order_app.release_policy import production_origin

    if conference_demo_request() or (demo_site() and getattr(frappe.flags, "vptutq_presentation", None)):
        return "mock"
    if frappe.conf.get("vptutq_conference_notification_transport")=="zalo-v2-government-active-events":
        from food_order_app.vptutq_events.government_active_event_policy import web_conference_enabled,MODE
        return MODE if web_conference_enabled(frappe)else None
    if frappe.conf.get("vptutq_conference_notification_transport")=="zalo-v2-government-reply":
        from food_order_app import secure_oa
        conf=frappe.conf
        if (conf.get("vptutq_event_notice_transport")=="zalo-v2-government-reply"
                and conf.get("vptutq_event_notice_provider_approved") is True
                and conf.get("vptutq_government_reply_approved") is True
                and conf.get("vptutq_government_reply_exclusive") is True
                and type(conf.get("vptutq_government_oa_type")) is int and conf["vptutq_government_oa_type"]==4
                and conf.get("vptutq_government_button_mode") in ("oa.query.show","oa.query.hide")
                and secure_oa.required(conf) and production_origin()):
            raw=conf.get("vptutq_government_reply_from")
            try:
                cutover=datetime.strptime(raw,"%Y-%m-%d %H:%M:%S")
                if cutover.strftime("%Y-%m-%d %H:%M:%S")==raw and now_datetime()>=cutover:
                    return "zalo-v2-government-reply"
            except (TypeError,ValueError):pass
        return None
    if (frappe.conf.get("vptutq_conference_notification_transport") == "zalo"
            and production_origin()):
        return "zalo"


def require_transport():
    mode = transport_mode()
    if not mode:
        frappe.throw("Chưa bật chức năng gửi thông báo hội nghị.", frappe.PermissionError)
    return mode


def already_dispatched(status):
    return status in (MOCKED, QUEUED, SENDING, DELIVERED, DELIVERY_FAILED, ACTIVE_ACCEPTED)


def delivery_counts():
    return dict.fromkeys((MOCKED, UNLINKED, FAILED, QUEUED, SENDING, DELIVERED, DELIVERY_FAILED, ACTIVE_ACCEPTED), 0)


def delivery_label(status):
    return {MOCKED: "Đã ghi nhận yêu cầu", FAILED: "Chưa xử lý được"}.get(status, status)


def _notice_text(value, maximum=2000):
    """Display-only text; native audit retains exact private message."""
    if not isinstance(value,str):return ""
    # No URL/capability, provider identity, secret-like field or opaque token
    # is rendered in the business history. Ordinary content remains visible.
    value=re.sub(r"(?:https?:)?//[^\s<>\"']+", "[\u0110\u01b0\u1eddng d\u1eabn \u0111\u00e3 \u1ea9n]", value, flags=re.I)
    value=re.sub(r"(?i)\b(?:zalo[_ -]?id|oa[_ -]?id|message[_ -]?id|access[_ -]?token|refresh[_ -]?token|secret[_ -]?key|csrf[_ -]?token|ticket)\s*[:=]\s*[^\s,;]+",
                 "[Th\u00f4ng tin \u0111\u00e3 \u1ea9n]",value)
    value=re.sub(r"(?<![0-9])[0-9]{15,}(?![0-9])","[\u0110\u1ecbnh danh \u0111\u00e3 \u1ea9n]",value)
    value=re.sub(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{32,}(?![A-Za-z0-9_-])","[M\u00e3 \u0111\u00e3 \u1ea9n]",value)
    return value[:maximum]


def public_delivery_details(data, action):
    """Only safe real-OA history fields for the already authorized office view."""
    from food_order_app.vptutq_events.notice_audit import site_time
    delivery=data.get("delivery") if isinstance(data.get("delivery"),dict) else {}
    state=delivery.get("state")
    attempted=site_time(delivery.get("attempted_epoch_ms")) if delivery.get("attempted") is True else None
    provider_time=site_time(delivery.get("provider_message_time"))
    verified=state=="verified" and delivery.get("verified") is True and attempted is not None and provider_time is not None and provider_time>=attempted
    if verified:label="\u0110\u00e3 \u0111\u1ed1i so\u00e1t g\u1eedi"
    elif state=="acknowledged" and attempted is not None:label="OA ti\u1ebfp nh\u1eadn, ch\u01b0a \u0111\u1ed1i so\u00e1t"
    elif state=="held" and delivery.get("attempted") is False:label="Ch\u01b0a g\u1eedi"
    elif state=="rejected" and attempted is not None:label="B\u1ecb t\u1eeb ch\u1ed1i"
    elif state in ("unknown","verified","acknowledged","rejected","held"):label="Ch\u01b0a x\u00e1c nh\u1eadn k\u1ebft qu\u1ea3"
    elif action==QUEUED:label=QUEUED
    elif action==SENDING:label=SENDING
    elif action==UNLINKED:label=UNLINKED
    elif action==DELIVERED:label="L\u1ecbch s\u1eed ch\u01b0a \u0111\u1ed1i so\u00e1t"
    else:label=DELIVERY_FAILED
    reason_key=delivery.get("reason") if isinstance(delivery.get("reason"),str) else ""
    reason={
        "provider_configuration_unavailable":"Ch\u01b0a c\u1ea5u h\u00ecnh d\u1ecbch v\u1ee5",
        "provider_unconfigured":"D\u1ecbch v\u1ee5 ch\u01b0a b\u1eadt",
        "recipient_unavailable":"Ng\u01b0\u1eddi nh\u1eadn ch\u01b0a \u0111\u1ee7 \u0111i\u1ec1u ki\u1ec7n",
        "recipient_or_scope_changed":"Th\u00f4ng tin ho\u1eb7c quy\u1ec1n nh\u1eadn \u0111\u00e3 thay \u0111\u1ed5i",
        "account_unverified":"Ch\u01b0a x\u00e1c minh OA",
        "recipient_or_credential_changed":"C\u1ea5u h\u00ecnh ho\u1eb7c ng\u01b0\u1eddi nh\u1eadn \u0111\u00e3 thay \u0111\u1ed5i",
        "provider_rejected":"OA t\u1eeb ch\u1ed1i y\u00eau c\u1ea7u",
        "provider_ack_not_verified":"Ch\u01b0a \u0111\u1ed1i so\u00e1t \u0111\u01b0\u1ee3c tin nh\u1eafn",
        "provider_outcome_unconfirmed":"Ch\u01b0a x\u00e1c nh\u1eadn k\u1ebft qu\u1ea3",
        "transport_interrupted":"X\u1eed l\u00fd b\u1ecb gi\u00e1n \u0111o\u1ea1n",
        "conversation_record_verified":"\u0110\u00e3 \u0111\u1ed1i so\u00e1t \u0111\u00fang tin nh\u1eafn",
    }.get(reason_key,"")
    # Native writes a nonempty site-local datetime string. Never let a
    # missing/malformed historical witness default to the current time.
    checked=None
    checked_raw=delivery.get("checked_on")
    if isinstance(checked_raw,str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?",checked_raw):
        try:checked=datetime.fromisoformat(checked_raw)
        except ValueError:pass
    # Inconsistent old data must not imply a provider rejection or match.
    if ((reason_key in ("provider_rejected","provider_ack_not_verified") and attempted is None)
            or (reason_key=="conversation_record_verified" and not verified)):
        reason="Ch\u01b0a x\u00e1c nh\u1eadn k\u1ebft qu\u1ea3"
    if data.get("transport")=="zalo-v2-government-active-events":
        children=data.get("active_steps");rows=[]
        labels={"planned":"Chưa gửi","claimed":"Chưa xác nhận kết quả","held":"Chưa gửi","rejected":"OA từ chối","unknown":"Chưa xác nhận kết quả","accepted":"OA đã tiếp nhận, chưa đối soát"}
        if isinstance(children,list)and len(children)<=20:
            for child in children:
                if not isinstance(child,dict):continue
                rec=child.get("receipt")if isinstance(child.get("receipt"),dict)else {}
                stamp=site_time(rec.get("attempted_epoch_ms"))
                rows.append({"meal_date":_notice_text(child.get("date"),20),"period":_notice_text(child.get("period"),60),
                    "venue":_notice_text(child.get("venue"),140),"status":labels.get(child.get("state"),"Chưa xác nhận kết quả"),"attempted_on":str(stamp)if stamp else None,"provider_on":None,"verified":False})
        label="OA đã tiếp nhận, chưa đối soát"if action==ACTIVE_ACCEPTED else "Chưa xác nhận kết quả"if action==DELIVERY_FAILED else action
        return {"recipient":_notice_text(data.get("recipient"),140),"notification":{"status":label,"reason":"","content":_notice_text(data.get("message")),
              "attempted_on":None,"provider_on":None,"checked_on":None,"verified":False,"meals":rows}}
    if data.get("transport")=="zalo-v2-government-reply":
        children=data.get("gov_steps")
        valid=isinstance(children,list) and 1<=len(children)<=20 and all(isinstance(s,dict) for s in children)
        labels={"planned":"Ch\u01b0a g\u1eedi","waiting_request":"Ch\u1edd y\u00eau c\u1ea7u c\u1ee7a ng\u01b0\u1eddi nh\u1eadn","held":"Ch\u01b0a g\u1eedi","claimed":"Ch\u01b0a x\u00e1c nh\u1eadn k\u1ebft qu\u1ea3","rejected":"B\u1ecb t\u1eeb ch\u1ed1i","uncertain":"Ch\u01b0a x\u00e1c nh\u1eadn k\u1ebft qu\u1ea3","acknowledged":"OA ti\u1ebfp nh\u1eadn, ch\u01b0a \u0111\u1ed1i so\u00e1t","verified":"\u0110\u00e3 \u0111\u1ed1i so\u00e1t g\u1eedi"}
        rows=[]
        for child in children if valid else ():
            state=child.get("state")
            at=site_time(child.get("attempted_ms"))
            sent=site_time(child.get("provider_message_time"))
            proven=state=="verified" and at is not None and sent is not None and sent>=at
            if state=="verified" and not proven:state="uncertain"
            rows.append({"meal_date":_notice_text(child.get("meal_date"),20),"period":_notice_text(child.get("period"),60),
                         "venue":_notice_text(child.get("venue"),140),"status":labels.get(state,labels["uncertain"]),
                         "attempted_on":str(at) if at else None,"provider_on":str(sent) if proven else None,"verified":proven})
        verified=bool(verified and rows and all(s["verified"] for s in rows))
        if not verified and delivery.get("verified") is True:
            label=labels["uncertain"];reason=labels["uncertain"];provider_time=None
        return {"recipient":_notice_text(data.get("recipient"),140),"notification":{"status":label,"reason":reason,
                "content":_notice_text(data.get("message")),"attempted_on":str(attempted) if attempted else None,
                "provider_on":str(provider_time) if verified else None,"checked_on":str(checked) if checked else None,
                "verified":verified,"meals":rows}}
    return {"recipient":_notice_text(data.get("recipient"),140) or "Ng\u01b0\u1eddi nh\u1eadn",
            "notification":{"status":label,"reason":reason,"content":_notice_text(data.get("message")),
                "attempted_on":str(attempted) if attempted else None,
                "provider_on":str(provider_time) if verified else None,
                "checked_on":str(checked) if checked else None,"verified":verified}}


def digest(ticket):
    return sha256(ticket.encode()).hexdigest()


def manager_recipients():
    return active_manager_recipients()


def deliver_mock(conf, user, recipient, message, invitation=None, kind=None):
    from food_order_app.conference.api import _event

    link = ticket_hash = None
    status = UNLINKED
    zalo_id = user.zalo_id if access.eligible(user) else None
    if zalo_id:
        status = FAILED if zalo_id.startswith("demo-fail-") else MOCKED
        origin = qa_origin.current()
        if not origin:
            frappe.throw("Chưa cấu hình origin QA riêng.", frappe.PermissionError)
        # Mock ticket redemption is deliberately loopback-only; do not leak an unusable ticket to HTTPS.
        if status == MOCKED and origin.loopback:
            ticket = secrets.token_urlsafe(32)
            ticket_hash = digest(ticket)
            link = f"{origin.scheme}://{origin.authority}{access.VOTE_PATH}#{ticket}"
    text = message(link or "")
    details = dict(recipient=recipient, zalo_id=zalo_id, message=text, link=link, transport="mock", kind=kind)
    if zalo_id:
        details["payload"] = direct_message_payload(zalo_id, text)
    _event(conf, status, details, invitation, recipient_zalo_user=user.name if zalo_id else None,
           access_digest=ticket_hash)
    return status


def dispatch(conf, user, recipient, message, invitation=None, *, kind, transport):
    if transport == "mock":
        return deliver_mock(conf, user, recipient, message, invitation, kind)
    if transport=="zalo-v2-government-active-events":
        from food_order_app.vptutq_events.government_active_conference import queue
        return queue(conf,user,recipient,invitation,kind)
    if transport=="zalo-v2-government-reply":
        from food_order_app.vptutq_events.government_conference import queue
        return queue(conf,user,recipient,invitation,kind)
    from food_order_app.conference import api
    from food_order_app.release_policy import production_origin

    origin = production_origin()
    if transport != "zalo" or not origin or transport_mode() != "zalo":
        frappe.throw("Chưa bật chức năng gửi thông báo hội nghị.", frappe.PermissionError)
    info = dict(recipient=recipient, kind=kind, transport="zalo")
    if not access.eligible(user) or not user.oa_follower:
        api._event(conf, UNLINKED, info, invitation)
        return UNLINKED

    previous = frappe.db.get_value(api.EVENT, {
        "conference": conf.name, "invitation": invitation or "",
        "recipient_zalo_user": user.name, "action": ["in", (QUEUED, SENDING)],
    }, "action") if invitation else frappe.db.get_value(api.EVENT, {
        "conference": conf.name, "recipient_zalo_user": user.name, "invitation": ["is", "not set"],
        "action": ["in", (QUEUED, SENDING)],
    }, "action")
    if previous:
        return previous

    # Public message links enter standard OA OAuth. An event never grants browser identity.
    info["message"] = message(origin + access.auth_path(conf.name))
    event = api._event(conf, QUEUED, info, invitation, recipient_zalo_user=user.name)
    frappe.enqueue("food_order_app.conference.notifications.deliver_queued_notification",
                   queue="short", enqueue_after_commit=True, event=event.name)
    return QUEUED


def _delivery_status(api, row, status):
    frappe.db.set_value(api.EVENT, row.name, "action", status)
    if row.invitation and frappe.db.get_value(api.INVITE, {
        "name": row.invitation, "conference": row.conference, "zalo_user": row.recipient_zalo_user,
        "delivery": ["in", (QUEUED, SENDING)],
    }, "name"):
        frappe.db.set_value(api.INVITE, row.invitation, "delivery", status)


def deliver_queued_notification(event):
    """Claim once, re-check the recipient and deliver via the existing OA sender."""
    from food_order_app.conference import api
    from food_order_app import secure_oa
    secure=secure_oa.required(getattr(frappe,"conf",{}))
    mode=transport_mode()
    if mode=="zalo-v2-government-active-events":
        from food_order_app.vptutq_events.government_active_conference import deliver
        return deliver(event)
    if mode=="zalo-v2-government-reply":
        from food_order_app.vptutq_events.government_conference import deliver
        return deliver(event)
    if mode != "zalo" and not secure:
        return {"delivered": False}
    row = frappe.db.get_value(api.EVENT, event,
                              ("name", "conference", "invitation", "recipient_zalo_user", "action", "details"),
                              as_dict=True, for_update=True)
    if not row or row.action != QUEUED:
        return {"delivered": False}
    data = frappe.parse_json(row.details) or {}
    def record_delivery(result):
        data["delivery"]=dict(result,checked_on=str(now_datetime()))
        frappe.db.set_value(api.EVENT,row.name,"details",frappe.as_json(data))
    if mode!="zalo":
        record_delivery({"state":"held","reason":"provider_unconfigured","attempted":False,"verified":False})
        _delivery_status(api,row,DELIVERY_FAILED)
        return {"delivered":False}
    person = access.profile(row.recipient_zalo_user)
    conf = frappe.db.exists(api.CONFERENCE, row.conference)
    valid = (data.get("transport") == "zalo" and data.get("message") and conf
             and access.eligible(person) and person.oa_follower)
    if valid and row.invitation:
        valid = (frappe.db.get_value(api.INVITE, {"name": row.invitation, "conference": row.conference},
                                     "zalo_user") == person.name
                 and api._state(api._conference(row.conference)) in (api.OPEN, api.SCHEDULED))
    elif valid:
        valid = (data.get("kind") == "tracking" and person.name in manager_recipients()
                 and api._state(api._conference(row.conference)) != api.CANCELLED)
    if not valid:
        if secure:record_delivery({"state":"held","reason":"recipient_or_scope_changed","attempted":False,"verified":False})
        _delivery_status(api, row, DELIVERY_FAILED)
        return {"delivered": False}

    _delivery_status(api, row, SENDING)
    # Commit the claim before external I/O: a duplicate background job cannot resend.
    frappe.db.commit()
    try:
        if secure:
            from food_order_app.secure_oa_text import deliver

            def current_recipient():
                current = access.profile(row.recipient_zalo_user)
                if (transport_mode() != "zalo" or not access.eligible(current) or not current.oa_follower
                        or not frappe.db.exists(api.CONFERENCE,row.conference)):
                    return None
                state = api._state(api._conference(row.conference))
                if row.invitation:
                    if (frappe.db.get_value(api.INVITE, {"name":row.invitation,"conference":row.conference},"zalo_user") != current.name
                            or state not in (api.OPEN,api.SCHEDULED)):return None
                elif data.get("kind") != "tracking" or current.name not in manager_recipients() or state == api.CANCELLED:
                    return None
                return current.zalo_id

            result = deliver(person.name,person.zalo_id,data["message"],current_recipient)
            delivered = result.get("verified") is True and result.get("state") == "verified"
            record_delivery(result)
        else:
            from food_order_app.payment import send_zalo_message
            result = send_zalo_message(person.zalo_id, data["message"], timeout=15)
            delivered = isinstance(result, dict) and (result.get("error") in (0, "0") or result.get("success") is True)
    except Exception:
        delivered = False
    _delivery_status(api, row, DELIVERED if delivered else DELIVERY_FAILED)
    return {"delivered": delivered}


def ticket_recipient(ticket):
    if not isinstance(ticket, str) or len(ticket) != 43 or not ticket.isascii():
        return None, None
    from food_order_app.conference import api

    code = digest(ticket)
    delivery = frappe.db.get_value(
        api.EVENT, {"access_digest": code, "action": MOCKED},
        ("conference", "recipient_zalo_user", "invitation"), as_dict=True,
    )
    if delivery:
        deadline = frappe.db.get_value(api.CONFERENCE, delivery.conference, "deadline")
        if not deadline or get_datetime(deadline) + timedelta(days=30) <= now_datetime():
            return None, None
        user = access.profile(delivery.recipient_zalo_user)
        if not access.eligible(user):
            return None, None
        if delivery.invitation:
            current = frappe.db.get_value(api.INVITE, delivery.invitation, "zalo_user")
            if current != user.name:
                return None, None
        elif access.role(user) not in access.MANAGER_ROLES:
            return None, None
        return user, delivery.conference

    legacy = frappe.db.get_value(api.INVITE, {"token_digest": code},
                                ("conference", "zalo_user", "token_until"), as_dict=True)
    if legacy and legacy.token_until and get_datetime(legacy.token_until) > now_datetime():
        user = access.profile(legacy.zalo_user)
        if access.eligible(user) and access.role(user) not in access.MANAGER_ROLES:
            return user, legacy.conference
    return None, None
