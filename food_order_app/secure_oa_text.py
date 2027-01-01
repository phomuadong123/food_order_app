"""Private verified one-to-one OA text delivery for existing business outboxes."""
from hashlib import sha256

import frappe
import requests

from food_order_app import secure_oa
from food_order_app.vptutq_events import production_oa as remote, oa_identity
from food_order_app.vptutq_events.oa_contract import ACK, REJECTED, InjectedOA


def deliver(profile_name, raw_uid, text, current_recipient):
    """Caller must have durably claimed the native notice and committed.

    No sidecar/login identity is created, role changed, or ledger touched.
    Returns safe status only. Provider ACK != conversation verification.
    """
    result = {"state": "held", "reason": "provider_configuration_unavailable",
              "attempted": False, "verified": False}
    if (not secure_oa.required(frappe.conf) or not callable(current_recipient)
            or not isinstance(text, str) or not 1 <= len(text) <= remote.MAX_OA_TEXT
            or not profile_name or not raw_uid):
        return result
    # Gov direct active quota is distinct from event/reply and V3. A
    # Government or explicit malformed transport never falls back to V3.
    conf = frappe.conf
    if ("vptutq_secure_text_transport" in conf or conf.get("vptutq_government_oa_type") == 4
            or conf.get("vptutq_oa_follower_sync_oa_type") == 4
            or conf.get("vptutq_oa_follower_sync_transport") == "zalo-v2-government"):
        from food_order_app import secure_oa_active_text
        return secure_oa_active_text.deliver(profile_name, raw_uid, text, current_recipient)
    settings = remote.approved_settings()
    if not settings:
        return result

    def snapshot():
        try:
            if remote.approved_settings() != settings or current_recipient() != raw_uid:
                return None
            p = frappe.db.get_value("Zalo User Map", profile_name,
                                    ("name", "zalo_id", "is_active", "oa_follower"), as_dict=True)
            if not p or p.name != profile_name or p.zalo_id != raw_uid or not p.oa_follower:
                return None
            uid = oa_identity.recipient(p, require_account=True, settings=settings)
            return uid if remote._numeric_uid(uid) else None
        finally:
            frappe.db.rollback()

    send_armed = False
    try:
        uid = snapshot()
        if not uid:
            return result | {"reason": "recipient_unavailable"}
        token = remote._token(settings)
        s = secure_oa.scope(frappe)
        if not token or not s or not secure_oa.verify_account(frappe, s, token):
            return result | {"reason": "account_unverified"}
        if snapshot() != uid or remote._token(settings) != token:
            return result | {"reason": "recipient_or_credential_changed"}
        with requests.Session() as session:
            if not secure_oa.configure_session(frappe, session, settings):
                return result
            wire = InjectedOA(remote._FixedHttp(session, settings), lambda: token)
            # Once armed, even a transport/cleanup exception can be
            # ambiguous. Do not claim no send or invent an attempt time.
            send_armed = True
            outcome = wire.send(uid, {"text": text})
            result = {"state": "unknown", "reason": "provider_outcome_unconfirmed",
                      "attempted": outcome.message_attempted_epoch_ms is not None, "verified": False,
                      "attempted_epoch_ms": outcome.message_attempted_epoch_ms}
        if outcome.state == REJECTED:
            return result | {"state": "rejected", "reason": "provider_rejected"}
        if outcome.state != ACK or not outcome.message_id or outcome.message_attempted_epoch_ms is None:
            return result
        result["provider_message_id"] = outcome.message_id
        expected = {"notice": {"message_id": outcome.message_id, "recipient": uid,
                    "attempted_epoch_ms": outcome.message_attempted_epoch_ms, "expected_kind": "text",
                    "text_sha256": sha256(text.encode("utf-8")).hexdigest(),
                    "account_key": remote.account_key(settings)}}
        check = remote.verify_messages(settings, uid, expected).get("notice", {})
        if check.get("verified") is True and check.get("basis") == "record_and_text":
            return result | {"state": "verified", "reason": "conversation_record_verified",
                             "verified": True, "provider_message_time": check.get("message_time")}
        return result | {"state": "acknowledged", "reason": "provider_ack_not_verified"}
    except Exception:
        # No tracebacks, token, recipient UID, or provider response in logs/output.
        frappe.db.rollback()
        return result | {"state": "unknown" if send_armed else "held", "reason": "transport_interrupted"}

