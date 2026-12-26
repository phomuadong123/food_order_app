"""Authenticated encrypted owner-bound quote; no database or provider access."""
import base64
import hashlib
import hmac
import json
import re
import secrets
from datetime import datetime, timedelta, timezone

from cryptography.fernet import Fernet, InvalidToken

TTL_SECONDS = 24 * 60 * 60
MAX_TOKEN_LENGTH = 8192
REFERENCE = re.compile(r"VP-[0-9A-F]{24}\Z")
KEY = re.compile(r"[0-9a-fA-F]{64}\Z")
ENCODED = re.compile(r"[A-Za-z0-9_-]+={0,2}\Z")
OWNER_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
BANK_FIELDS = {"bank", "account_number", "account_name", "content"}


class InvalidPreview(ValueError):
    """Never include the token, owner or payment details in exception text."""


def _keys(secret):
    if not isinstance(secret, str) or not KEY.fullmatch(secret):
        raise InvalidPreview()
    raw = bytes.fromhex(secret)
    # Do not accept empty/repeated-byte placeholder secrets.
    if len(set(raw)) < 8:
        raise InvalidPreview()
    # Domain-separated keys from the dedicated deployment secret. Fernet
    # supplies standard authenticated encryption, not a custom cipher.
    encryption = hmac.new(raw, b"vptutq-payment-preview-encryption-v2", hashlib.sha256).digest()
    owner = hmac.new(raw, b"vptutq-payment-preview-owner-v2", hashlib.sha256).digest()
    return Fernet(base64.urlsafe_b64encode(encryption)), owner


def _owner(key, site, owner):
    packed = json.dumps(["vptutq-payment-owner-v2", site, owner], separators=(",", ":"))
    return hmac.new(key, packed.encode(), hashlib.sha256).hexdigest()


def _expiry_display(epoch):
    try:
        return datetime.fromtimestamp(epoch, timezone(timedelta(hours=7))).strftime("%Y-%m-%d %H:%M:%S")
    except (OverflowError, OSError, ValueError):
        raise InvalidPreview() from None


def issue(secret, *, site, owner, amount, bank_fields, issued_at):
    """Return an opaque immutable quote, independent of later form edits."""
    encryption, owner_key = _keys(secret)
    if not isinstance(site, str) or not site or not isinstance(owner, str) or not owner:
        raise InvalidPreview()
    if type(amount) is not int or not 10000 <= amount <= 100000000:
        raise InvalidPreview()
    if type(issued_at) is not int or issued_at <= 0:
        raise InvalidPreview()
    if set(bank_fields) != BANK_FIELDS - {"content"} or any(
            not isinstance(value, str) or not value.strip() for value in bank_fields.values()):
        raise InvalidPreview()
    reference = "VP-" + secrets.token_hex(12).upper()
    bank = dict(bank_fields, content="NAP TIEN VPTUTQ " + reference)
    expiry = issued_at + TTL_SECONDS
    quote = dict(v=2, site=site, owner=_owner(owner_key, site, owner), reference=reference, amount=amount,
                 bank=bank, iat=issued_at, exp=expiry, expires_at=_expiry_display(expiry))
    payload = json.dumps(quote, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    token = "v2." + encryption.encrypt_at_time(payload, issued_at).decode("ascii")
    if len(token) > MAX_TOKEN_LENGTH:
        raise InvalidPreview()
    return token, quote


def verify(secret, token, *, site, owner):
    """Verify authenticity/ownership; caller checks expiry after durable readback."""
    encryption, owner_key = _keys(secret)
    if (not isinstance(token, str) or len(token) > MAX_TOKEN_LENGTH or
            not isinstance(site, str) or not site or not isinstance(owner, str) or not owner):
        raise InvalidPreview()
    parts = token.split(".")
    if (len(parts) != 2 or parts[0] != "v2" or not ENCODED.fullmatch(parts[1])):
        raise InvalidPreview()
    try:
        encrypted = parts[1].encode("ascii")
        # Do not set Fernet TTL here: a *committed* request remains replayable
        # after expiry for the same current owner. The authenticated exp inside
        # the quote is enforced for any new Pending write.
        quote = json.loads(encryption.decrypt(encrypted))
        authenticated_issued_at = encryption.extract_timestamp(encrypted)
    except (InvalidToken, ValueError, TypeError):
        raise InvalidPreview() from None
    if (not isinstance(quote, dict) or set(quote) != {
            "v", "site", "owner", "reference", "amount", "bank", "iat", "exp", "expires_at"}
            or quote["v"] != 2 or quote["site"] != site or not isinstance(quote["owner"], str)
            or not OWNER_DIGEST.fullmatch(quote["owner"]) or not hmac.compare_digest(quote["owner"], _owner(owner_key, site, owner))
            or not isinstance(quote["reference"], str) or not REFERENCE.fullmatch(quote["reference"])
            or type(quote["amount"]) is not int or not 10000 <= quote["amount"] <= 100000000
            or type(quote["iat"]) is not int or type(quote["exp"]) is not int
            or quote["iat"] != authenticated_issued_at or quote["exp"] != quote["iat"] + TTL_SECONDS
            or quote["expires_at"] != _expiry_display(quote["exp"])
            or not isinstance(quote["bank"], dict) or set(quote["bank"]) != BANK_FIELDS
            or any(not isinstance(value, str) or not value.strip() for value in quote["bank"].values())
            or quote["bank"]["content"] != "NAP TIEN VPTUTQ " + quote["reference"]):
        raise InvalidPreview()
    return quote
