import secrets
from datetime import timedelta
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


def transport_mode():
    from food_order_app.conference.demo import conference_demo_request, demo_site
    from food_order_app.release_policy import production_origin

    if conference_demo_request() or (demo_site() and getattr(frappe.flags, "vptutq_presentation", None)):
        return "mock"
    if (frappe.conf.get("vptutq_conference_notification_transport") == "zalo"
            and production_origin()):
        return "zalo"


def require_transport():
    mode = transport_mode()
    if not mode:
        frappe.throw("Chưa bật chức năng gửi thông báo hội nghị.", frappe.PermissionError)
    return mode


def already_dispatched(status):
    return status in (MOCKED, QUEUED, SENDING, DELIVERED, DELIVERY_FAILED)


def delivery_counts():
    return dict.fromkeys((MOCKED, UNLINKED, FAILED, QUEUED, SENDING, DELIVERED, DELIVERY_FAILED), 0)


def delivery_label(status):
    return {MOCKED: "Đã ghi nhận yêu cầu", FAILED: "Chưa xử lý được"}.get(status, status)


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

    if transport_mode() != "zalo":
        return {"delivered": False}
    row = frappe.db.get_value(api.EVENT, event,
                              ("name", "conference", "invitation", "recipient_zalo_user", "action", "details"),
                              as_dict=True, for_update=True)
    if not row or row.action != QUEUED:
        return {"delivered": False}
    data = frappe.parse_json(row.details) or {}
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
        _delivery_status(api, row, DELIVERY_FAILED)
        return {"delivered": False}

    _delivery_status(api, row, SENDING)
    # Commit the claim before external I/O: a duplicate background job cannot resend.
    frappe.db.commit()
    try:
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
