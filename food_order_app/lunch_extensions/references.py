"""Short-lived opaque references for extension UI selections.

The extension must never expose DocType names or Zalo-map identifiers merely
to let a browser select a row.  These references are encrypted, expire quickly
and are bound to the currently authenticated Vote session; every mutation
still validates the resolved record and the actor server-side.
"""

import hmac
import json

import frappe
from frappe.utils import add_to_date, get_datetime, now_datetime
from frappe.utils.password import decrypt, encrypt

from food_order_app.lunch_extensions.vote_auth import get_current_vote_principal


REFERENCE_TTL_SECONDS = 900


def _reject_reference():
    frappe.throw("Tham chiếu thao tác không hợp lệ hoặc đã hết hạn.", frappe.PermissionError)


def issue_reference(kind, name, principal, *, session=None):
    """Create an opaque browser reference for one verified Vote principal."""

    if not kind or not name or not principal or not principal.vote_session:
        _reject_reference()
    payload = {
        "v": 1,
        "kind": str(kind),
        "name": str(name),
        "vote_session": str(principal.vote_session),
        "session": str(session or ""),
        "expires_at": str(add_to_date(now_datetime(), seconds=REFERENCE_TTL_SECONDS)),
    }
    return encrypt(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))


def resolve_reference(value, kind, principal, *, session=None):
    """Resolve only a valid, bound and unexpired opaque reference."""

    if not isinstance(value, str) or len(value) > 2048 or not principal or not principal.vote_session:
        _reject_reference()
    try:
        payload = json.loads(decrypt(value))
        expires_at = get_datetime(payload.get("expires_at"))
    except Exception:
        _reject_reference()
    if not isinstance(payload, dict) or expires_at <= now_datetime():
        _reject_reference()
    if (
        payload.get("v") != 1
        or payload.get("kind") != kind
        or not isinstance(payload.get("name"), str)
        or not payload["name"]
        or not hmac.compare_digest(str(payload.get("vote_session") or ""), str(principal.vote_session))
        or not hmac.compare_digest(str(payload.get("session") or ""), str(session or ""))
    ):
        _reject_reference()
    return payload["name"]


def resolve_session_reference(value, principal):
    """Accept a manager picker reference or its own legacy Vote session only.

    Vote's existing URL still supplies ``session`` to the isolated extension.
    That input remains compatible solely when it equals the active server-side
    Vote session; it is never accepted as a general browser-selected ID.
    """

    try:
        return resolve_reference(value, "session", principal)
    except frappe.PermissionError:
        frappe.clear_last_message()
    vote = get_current_vote_principal(required=False)
    if vote and isinstance(value, str) and hmac.compare_digest(value, vote.lunch_session):
        return value
    _reject_reference()
