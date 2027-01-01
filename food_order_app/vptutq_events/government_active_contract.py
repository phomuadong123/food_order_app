"""Gov OA V2 proactive (active) free-quota contract; pure, no network/credentials."""
from dataclasses import dataclass
import re

MODE = "zalo-v2-government-active-text"
QUOTA_URL = "https://openapi.zalo.me/v2.0/oa/quota/message"
MESSAGE_URL = "https://openapi.zalo.me/v2.0/oa/message"


def uid(value):
    if type(value) is int:
        value = str(value)
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,18}", value, re.ASCII):
        return None
    return value if int(value) <= 9223372036854775807 else None


def mid(value):
    return value if isinstance(value, str) and 1 <= len(value) <= 200 and value.isascii() and all(33 <= ord(c) <= 126 for c in value) else None


def error_code(body):
    return body.get("error") if isinstance(body, dict) and type(body.get("error")) is int else None


def fee_marker(value):
    if isinstance(value,dict):
        return any((isinstance(k,str) and (k.lower() in {"fee","fees","price","cost","charge","charged","paid","is_paid","billing","balance","quota_type"}
               or k.lower().startswith(("billing_","charge_","paid_","fee_")))) or fee_marker(v) for k,v in value.items())
    return isinstance(value,list) and any(fee_marker(v) for v in value)

def same_verified_government_account(body, oa_id):
    if error_code(body) != 0 or fee_marker(body) or not isinstance(body.get("data"), dict):
        return False
    data = body["data"]
    ids = [uid(data[k]) for k in ("oa_id", "oaid") if k in data]
    return bool(ids) and all(v == oa_id for v in ids) and data.get("is_verified") is True and type(data.get("oa_type")) is int and data["oa_type"] == 4


@dataclass(frozen=True)
class ActiveQuota:
    remain: int
    total: int


def read_active_quota(body):
    """Actual account quota only; not the incoming-message reactive quota.

    Strict numeric fields; never invent a cap, default allowance, recipient
    rate, or fee determination from a missing/malformed/provider-error body.
    """
    if fee_marker(body):return None,"active_quota_explicit_fee_marker"
    if error_code(body) != 0:
        return None, "active_quota_unavailable"
    data = body.get("data")
    if not isinstance(data, dict) or data.get("type") != "active" or "message_id" in data:
        return None, "active_quota_invalid"
    remain, total = data.get("remain"), data.get("total")
    if type(remain) is not int or type(total) is not int or not 0 <= remain <= total:
        return None, "active_quota_invalid"
    return ActiveQuota(remain, total), "active_quota_verified" if remain else "active_quota_insufficient"


def text_message(recipient, text):
    if not isinstance(recipient, str) or uid(recipient) != recipient or not isinstance(text, str) or not 1 <= len(text) <= 2000:
        return None
    try:
        text.encode("utf-8")
    except UnicodeError:
        return None
    if not text.strip() or any(ord(c) == 0 for c in text):
        return None
    return {"recipient": {"user_id": recipient}, "message": {"text": text}}


def parse_message_ack(body, recipient):
    """An ACK is not proof of delivery nor of zero charge."""
    if not isinstance(recipient, str) or uid(recipient) != recipient:
        return "unknown", "provider_outcome_unconfirmed", None
    code = error_code(body)
    if code is None:
        return "unknown", "provider_outcome_unconfirmed", None
    if code != 0:
        return "rejected", "provider_rejected", None
    result = body.get("data")
    # Exact authorized direct request + error0 = provider accepted, including
    # the actual owner receipt whose undocumented ACK contained no usable ID.
    # A conflicting explicit recipient remains unknown. Do not invent an ID,
    # delivery or billing proof, and never retry due to missing message ID.
    if isinstance(result, dict) and "user_id" in result and uid(result["user_id"]) != recipient:
        return "unknown", "provider_recipient_conflict", None
    if "user_id" in body and uid(body["user_id"]) != recipient:
        return "unknown", "provider_recipient_conflict", None
    message_id = mid(result["message_id"]) if isinstance(result,dict) and set(result)=={"user_id","message_id"} and uid(result["user_id"])==recipient else None
    if fee_marker(body):return "acknowledged", "provider_ack_explicit_fee_marker", message_id
    return "acknowledged", "provider_ack_not_verified" if message_id else "provider_ack_missing_documented_id", message_id

# Independent private activation signer; never a runtime credential or arbitrary
# public signing endpoint. Default unavailable until separately reviewed.
FEE_POLICY_SIGNER_PUBLIC_KEY_HEX = None
POLICY_SCHEMA = "vptutq-government-active-free-text-policy-v1"
_HEX = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_SIG = re.compile(r"[0-9a-f]{128}\Z", re.ASCII)


def policy_signature_valid(policy, sig_hex, pub_hex):
    """Pure signature verification. Native uses pinned source key only."""
    import json
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    if (not isinstance(policy, dict) or policy.get("schema") != POLICY_SCHEMA
            or not isinstance(sig_hex, str) or not _SIG.fullmatch(sig_hex)
            or not isinstance(pub_hex, str) or not _HEX.fullmatch(pub_hex)):
        return False
    try:
        body = json.dumps(policy, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex)).verify(bytes.fromhex(sig_hex), body)
        return True
    except (InvalidSignature, UnicodeError, ValueError, TypeError):
        return False
