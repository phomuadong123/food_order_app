import secrets
from datetime import timedelta
from hashlib import sha256

import frappe
from frappe.utils import get_datetime, now_datetime

from food_order_app.conference import access
from food_order_app.lunch_extensions.notifications import active_manager_recipients
from food_order_app.payment import direct_message_payload

MOCKED = "Đã gửi giả lập"
UNLINKED = "Chưa liên kết"
FAILED = "Gửi giả lập thất bại"
MOCK_ORIGIN = "http://localhost:8085"


def require_mock():
    from food_order_app.conference.demo import conference_demo_request

    if not conference_demo_request():
        frappe.throw("Gửi Zalo hội nghị hiện chỉ có ở chế độ giả lập localhost.", frappe.PermissionError)


def delivery_counts():
    return dict.fromkeys((MOCKED, UNLINKED, FAILED), 0)


def digest(ticket):
    return sha256(ticket.encode()).hexdigest()


def manager_recipients():
    return active_manager_recipients()


def deliver_mock(conf, user, recipient, message, invitation=None):
    from food_order_app.conference.api import _event

    link = ticket_hash = None
    status = UNLINKED
    zalo_id = user.zalo_id if access.eligible(user) else None
    if zalo_id:
        status = FAILED if zalo_id.startswith("demo-fail-") else MOCKED
        if status == MOCKED:
            ticket = secrets.token_urlsafe(32)
            ticket_hash = digest(ticket)
            link = f"{MOCK_ORIGIN}{access.VOTE_PATH}#{ticket}"
    text = message(link or "")
    details = dict(recipient=recipient, zalo_id=zalo_id, message=text, link=link, transport="mock")
    if zalo_id:
        details["payload"] = direct_message_payload(zalo_id, text)
    _event(conf, status, details, invitation, recipient_zalo_user=user.name if zalo_id else None,
           access_digest=ticket_hash)
    return status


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
