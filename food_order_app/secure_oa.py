"""Private, opt-in credential lifecycle for the VPTUTQ OA (not Social OAuth).

No whitelisted method, secret in config, legacy fallback, raw provider response
or retry of a possibly consumed refresh token. Private installation and the
single native worker are the only writers. Native Password values live in
Frappe's __Auth, not the ordinary document columns.
"""
from dataclasses import dataclass
from datetime import timedelta
import ipaddress
import json
import os
import re
from urllib.parse import urlsplit
from uuid import uuid4

DOCTYPE = "VPTUTQ OA Credential"
ACCOUNT_URL = "https://openapi.zalo.me/v2.0/oa/getoa"
REFRESH_URL = "https://oauth.zaloapp.com/v4/oa/access_token"
CS_URL = "https://openapi.zalo.me/v3.0/oa/message/cs"
ACCESS_SECONDS = 25 * 3600
REFRESH_DAYS = 89  # conservative bound below three calendar months
REFRESH_LEAD = timedelta(hours=1)
SECRETS = ("oa_access_token", "oa_refresh_token", "oa_app_secret")
META = ("name", "credential_key", "site_name", "origin", "app_id", "oa_id", "state",
        "generation", "access_expires_at", "refresh_expires_at", "account_verified_at",
        "claim_id", "claimed_at", "last_result", "last_rotation_at")
TEST_FLAGS = ("vptutq_demo", "vptutq_disposable_test_scope", "vptutq_qa_site",
              "vptutq_production_staging", "vptutq_local_acceptance_enabled")
TEST_ENV = ("VPTUTQ_COMBINED_TEST_SCOPE", "VPTUTQ_LOCAL_CONFERENCE_DEMO",
            "VPTUTQ_PRESENTATION", "VPTUTQ_TEST_SCOPE", "VPTUTQ_QA_SCOPE")


@dataclass(frozen=True)
class Scope:
    name: str
    site: str
    origin: str
    app_id: str
    oa_id: str
    proxy: str


def required(conf):
    # A malformed non-false guard also must not select legacy credentials.
    return any(conf.get(key) is not None and conf.get(key) is not False
               for key in ("vptutq_public_service_guard", "vptutq_oa_secure_enabled"))


def _uid(v):
    return v if isinstance(v, str) and re.fullmatch(r"[1-9][0-9]{0,18}", v, re.ASCII) and int(v) <= 9223372036854775807 else None


def _secret(v):
    return isinstance(v, str) and 0 < len(v) <= 8192 and v.isascii() and all(33 <= ord(c) <= 126 for c in v)


def _proxy(v):
    if not isinstance(v, str):
        return None
    try:
        p = urlsplit(v)
        ip = ipaddress.IPv4Address(p.hostname)
        if (p.scheme != "http" or p.port != 3128 or p.username is not None or p.password is not None
                or p.path or p.query or p.fragment or v != f"http://{ip}:3128"
                or not any(ip in ipaddress.IPv4Network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))):
            return None
        return v
    except (ValueError, TypeError):
        return None


def scope(f):
    c = f.conf
    if (not required(c) or c.get("vptutq_oa_secure_enabled") is not True
            or getattr(f.flags, "in_test", False) or getattr(f.local, "request", None) is not None
            or any(c.get(k) for k in TEST_FLAGS)
            or any(os.environ.get(k, "") not in ("", "0") for k in TEST_ENV)):
        return None
    from food_order_app.release_policy import production_origin
    origin = production_origin()
    site = str(getattr(f.local, "site", "") or "")
    name = c.get("vptutq_oa_credential_name")
    app = _uid(c.get("vptutq_oa_app_id"))
    oa = _uid(c.get("vptutq_oa_id"))
    proxy = _proxy(c.get("vptutq_oa_connect_proxy"))
    if not isinstance(origin, str):return None
    try:
        h = urlsplit(origin).hostname
    except (ValueError, TypeError):
        return None
    if (not h or origin != "https://" + h or site != h
            or not re.fullmatch(r"[a-z0-9.-]{1,253}", h, re.ASCII) or "." not in h
            or h.endswith((".localhost", ".local", ".test", ".example", ".invalid", ".internal"))):
        return None
    try:
        ipaddress.ip_address(h)
        return None
    except ValueError:
        pass
    if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name, re.ASCII)
            or c.get("vptutq_oa_site") != site or c.get("vptutq_oa_origin") != origin
            or not app or app != _uid(os.environ.get("ZALO_APP_ID")) or not oa or not proxy):
        return None
    return Scope(name, site, origin, app, oa, proxy)


def matches(f, settings):
    s = scope(f)
    if not s or not settings:
        return False
    name = getattr(settings, "config_name", getattr(settings, "config", None))
    return (name, settings.site, settings.origin, settings.app_id, settings.oa_id) == (s.name, s.site, s.origin, s.app_id, s.oa_id)


def configure_session(f, session, settings=None):
    """Set only the dedicated CONNECT endpoint; no environment proxy fallback."""
    session.trust_env = False
    if not required(f.conf):
        return True
    s = scope(f)
    if not s or settings is not None and not matches(f, settings):
        return False
    session.proxies = {"https": s.proxy}
    return True


def _row(f, s, *, lock=False):
    row = f.db.get_value(DOCTYPE, s.name, META, as_dict=True, for_update=lock)
    if (not row or (row.get("name"), row.get("credential_key"), row.get("site_name"), row.get("origin"),
                    row.get("app_id"), row.get("oa_id")) != (s.name, s.name, s.site, s.origin, s.app_id, s.oa_id)
            or type(row.get("generation")) is not int or row["generation"] < 1):
        return None
    return row


def _now():
    from frappe.utils import now_datetime
    return now_datetime()


def _dt(v):
    from frappe.utils import get_datetime
    return get_datetime(v) if v else None


def _password(name, field):
    from frappe.utils.password import get_decrypted_password
    value = get_decrypted_password(DOCTYPE, name, field, raise_exception=False)
    return value if _secret(value) else None


def _store_pair(name, access, refresh, secret=None):
    from frappe.utils.password import set_encrypted_password
    set_encrypted_password(DOCTYPE, name, access, "oa_access_token")
    set_encrypted_password(DOCTYPE, name, refresh, "oa_refresh_token")
    if secret is not None:
        set_encrypted_password(DOCTYPE, name, secret, "oa_app_secret")


def access_token(f, settings):
    """Private provider read; caller rolls back its own committed read snapshot."""
    if not matches(f, settings):
        return None
    s = scope(f)
    row = _row(f, s)
    if (not row or row.get("state") != "Ready" or not row.get("account_verified_at")
            or not _dt(row.get("access_expires_at")) or _dt(row["access_expires_at"]) <= _now() + timedelta(seconds=60)):
        return None
    return _password(s.name, "oa_access_token")


def _unique(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate field")
        out[k] = v
    return out


def _read(response):
    if (response.status_code != 200 or (response.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
            not in ("application/json", "text/json")):
        return None
    data = bytearray()
    for chunk in response.iter_content(chunk_size=4096):
        if len(data) + len(chunk) > 65536:
            return None
        data.extend(chunk)
    result = json.loads(data.decode("utf-8"), object_pairs_hook=_unique)
    return result if isinstance(result, dict) else None


def _wire(f, s, method, url, *, headers, data=None):
    """Only getoa and single-use OA refresh here; no generic URL or retries."""
    if (scope(f) != s or (method, url) not in (("GET", ACCOUNT_URL), ("POST", REFRESH_URL))):
        return None
    import requests
    try:
        with requests.Session() as session:
            if not configure_session(f, session):
                return None
            if method == "GET":
                if set(headers) != {"access_token"} or not _secret(headers["access_token"]) or data is not None:
                    return None
                response = session.get(url, headers=headers, timeout=(5, 15), verify=True,
                                       allow_redirects=False, stream=True)
            else:
                if (f.conf.get("vptutq_oa_refresh_approved") is not True
                        or set(headers) != {"secret_key", "Content-Type"} or not _secret(headers["secret_key"])
                        or headers["Content-Type"] != "application/x-www-form-urlencoded"
                        or not isinstance(data, dict) or set(data) != {"refresh_token", "app_id", "grant_type"}
                        or data["app_id"] != s.app_id or data["grant_type"] != "refresh_token" or not _secret(data["refresh_token"])):
                    return None
                response = session.post(url, headers=headers, data=data, timeout=(5, 20), verify=True,
                                        allow_redirects=False, stream=True)
            with response:
                return _read(response)
    except Exception:
        return None


def verify_account(f, s, token):
    body = _wire(f, s, "GET", ACCOUNT_URL, headers={"access_token": token})
    if not isinstance(body, dict) or type(body.get("error")) is not int or body["error"] != 0:
        return False
    data = body.get("data")
    if not isinstance(data, dict) or data.get("is_verified") is not True:
        return False
    ids = [str(data[k]) for k in ("oa_id", "oaid") if k in data and type(data[k]) in (int, str)]
    return bool(ids) and all(_uid(i) == s.oa_id for i in ids) and all(type(data[k]) in (int, str) for k in ("oa_id", "oaid") if k in data)


def _parse_rotation(body, old_access, old_refresh):
    if not isinstance(body, dict) or ("error" in body and (type(body["error"]) is not int or body["error"] != 0)):
        return None
    a, r, ttl = body.get("access_token"), body.get("refresh_token"), body.get("expires_in")
    if (not _secret(a) or not _secret(r) or a == old_access or r == old_refresh or a == r):
        return None
    if isinstance(ttl, str) and re.fullmatch(r"[1-9][0-9]{0,5}", ttl, re.ASCII):
        ttl = int(ttl)
    # Even if expiry metadata is invalid, preserve a valid rotated pair in
    # Held. Never discard the only new refresh token or reuse the old one.
    if type(ttl) is not int or not 1 <= ttl <= ACCESS_SECONDS:
        ttl = None
    return a, r, ttl


def _write(f, name, values):
    f.db.set_value(DOCTYPE, name, values, update_modified=True)


def _same_claim(row, generation, claim, state):
    return bool(row and row.get("generation") == generation and row.get("claim_id") == claim and row.get("state") == state)


def _finish_verifying(f, s, generation, claim, token):
    # The new pair is already durable; only this GET may be repeated manually.
    valid = verify_account(f, s, token)
    if scope(f) != s:
        valid = False
    row = _row(f, s, lock=True)
    if not _same_claim(row, generation, claim, "Verifying"):
        f.db.rollback()
        return {"state": "held", "reason": "claim_changed"}
    _write(f, s.name, {"state": "Ready" if valid else "Held", "last_result": "account_verified" if valid else "account_unverified",
                       "account_verified_at": _now() if valid else None})
    f.db.commit()
    return {"state": "ready" if valid else "held", "reason": "account_verified" if valid else "account_unverified"}


def _manager(f):
    return (getattr(f.local, "request", None) is None and
            "System Manager" in f.get_roles(f.session.user))


def install_credentials(f, *, access, refresh, secret, issued_at, expected_generation=None):
    """Private SM-only caller supplies verified freshly captured pair, never CLI args.

    Reauthorization is allowed only with refresh disabled and an exact prior
    Held/Refreshing generation after the operator has stopped the old worker.
    No HTTP method exposes this function. No provider call until scope is exact.
    """
    s = scope(f)
    if (not s or not _manager(f) or f.conf.get("vptutq_oa_refresh_approved") is not False
            or not f.conf.get("encryption_key") or not all(_secret(v) for v in (access, refresh, secret)) or len({access, refresh, secret}) != 3):
        return {"state": "held", "reason": "installation_not_approved"}
    try:
        issued = _dt(issued_at)
        now = _now()
        if not issued or issued > now or now - issued > timedelta(hours=24):
            return {"state": "held", "reason": "issuance_not_fresh"}
        # Validate exact OA identity before persisting any new credential.
        if not verify_account(f, s, access) or scope(f) != s:
            return {"state": "held", "reason": "account_unverified"}
        row = _row(f, s, lock=True)
        if row:
            if (type(expected_generation) is not int or row["generation"] != expected_generation
                    or row["state"] not in ("Held", "Refreshing", "Verifying") or refresh == _password(s.name, "oa_refresh_token")):
                f.db.rollback()
                return {"state": "held", "reason": "generation_not_replaceable"}
            gen = expected_generation + 1
        else:
            if expected_generation is not None or f.db.exists(DOCTYPE, s.name):
                f.db.rollback()
                return {"state": "held", "reason": "credential_mismatch"}
            gen = 1
            doc = f.get_doc({"doctype": DOCTYPE, "credential_key": s.name, "site_name": s.site, "origin": s.origin,
                             "app_id": s.app_id, "oa_id": s.oa_id, "state": "Held", "generation": gen})
            doc.flags.vptutq_oa_private_install = True
            doc.insert(ignore_permissions=True)
        _store_pair(s.name, access, refresh, secret)
        if any(_password(s.name, key) != value for key, value in zip(SECRETS, (access, refresh, secret))):
            raise RuntimeError("encrypted_readback_failed")
        _write(f, s.name, {"state": "Ready", "generation": gen, "access_expires_at": issued + timedelta(seconds=ACCESS_SECONDS),
                          "refresh_expires_at": issued + timedelta(days=REFRESH_DAYS), "account_verified_at": now,
                          "last_result": "account_verified", "claim_id": None, "claimed_at": None})
        f.db.commit()
        return {"state": "ready", "reason": "account_verified", "generation": gen}
    except Exception:
        f.db.rollback()
        return {"state": "held", "reason": "installation_failed"}


def verify_saved(f, *, expected_generation):
    """Private SM-only recovery of an already-durable new token pair.
    
    Never revive an unknown single-use refresh outcome or execute a refresh.
    """
    s=scope(f)
    if not s or not _manager(f) or type(expected_generation) is not int:
        return {"state":"held","reason":"verification_not_approved"}
    try:
        row=_row(f,s,lock=True)
        if (not row or row["generation"]!=expected_generation or row["state"] not in ("Held","Verifying")
                or row.get("last_result") not in ("rotation_saved","account_unverified","scope_changed_after_rotation")
                or not _dt(row.get("access_expires_at")) or _dt(row["access_expires_at"])<=_now()):
            f.db.rollback();return {"state":"held","reason":"generation_not_verifiable"}
        a=_password(s.name,"oa_access_token")
        if not a:
            f.db.rollback();return {"state":"held","reason":"credential_missing"}
        claim=uuid4().hex
        _write(f,s.name,{"state":"Verifying","claim_id":claim})
        f.db.commit()
        return _finish_verifying(f,s,expected_generation,claim,a)
    except Exception:
        f.db.rollback();return {"state":"held","reason":"verification_interrupted"}


def scheduled_refresh():
    """Exactly one claim/POST per generation; no stale-claim expiry/retry."""
    import frappe as f
    return _refresh(f)


def rotate_now(expected_generation):
    """Private System Manager-only one-generation early rotation.

    This is not a web API and never changes the recorded expiry to force a
    job. An operator must explicitly approve the exact current generation.
    The same durable claim/atomic pair path is used as the scheduled worker.
    """
    import frappe as f
    try:
        if (type(expected_generation) is not int or expected_generation < 1 or not scope(f) or not _manager(f)
                or f.conf.get("vptutq_oa_manual_refresh_approved") is not True
                or type(f.conf.get("vptutq_oa_manual_refresh_generation")) is not int
                or f.conf.get("vptutq_oa_manual_refresh_generation") != expected_generation):
            return {"state":"held","reason":"manual_rotation_not_approved"}
        return _refresh(f,expected_generation=expected_generation)
    except Exception:
        f.db.rollback()
        return {"state":"held","reason":"manual_rotation_interrupted"}


def _refresh(f, *, expected_generation=None):
    """Shared worker/manual path; durable claim excludes concurrent rotation."""
    s = scope(f)
    if not s or f.conf.get("vptutq_oa_refresh_approved") is not True or not f.conf.get("encryption_key"):
        return {"state": "off"}
    claim = None
    generation = None
    try:
        row = _row(f, s, lock=True)
        now = _now()
        if not row or row["state"] != "Ready":
            f.db.rollback()
            return {"state": "held", "reason": "credential_not_ready"}
        if expected_generation is not None and row["generation"] != expected_generation:
            f.db.rollback()
            return {"state":"held","reason":"manual_generation_changed"}
        expiry, refresh_expiry = _dt(row.get("access_expires_at")), _dt(row.get("refresh_expires_at"))
        if not expiry or not refresh_expiry or not row.get("account_verified_at") or refresh_expiry <= now:
            _write(f, s.name, {"state": "Held", "last_result": "refresh_expired_or_unverified"})
            f.db.commit()
            return {"state": "held", "reason": "refresh_expired_or_unverified"}
        if expected_generation is None and expiry > now + REFRESH_LEAD:
            f.db.rollback()
            return {"state": "not_due"}
        old_access, old_refresh, secret = (_password(s.name, name) for name in SECRETS)
        if not old_access or not old_refresh or not secret:
            _write(f, s.name, {"state": "Held", "last_result": "credential_missing"})
            f.db.commit()
            return {"state": "held", "reason": "credential_missing"}
        generation = row["generation"]
        claim = uuid4().hex
        _write(f, s.name, {"state": "Refreshing", "claim_id": claim, "claimed_at": now, "last_result": "refresh_claimed"})
        f.db.commit()  # no external call before durable claim
        body = _wire(f, s, "POST", REFRESH_URL,
                     headers={"secret_key": secret, "Content-Type": "application/x-www-form-urlencoded"},
                     data={"refresh_token": old_refresh, "app_id": s.app_id, "grant_type": "refresh_token"})
        pair = _parse_rotation(body, old_access, old_refresh)
        row = _row(f, s, lock=True)
        if not _same_claim(row, generation, claim, "Refreshing"):
            f.db.rollback()
            return {"state": "held", "reason": "claim_changed"}
        if not pair:
            _write(f, s.name, {"state": "Held", "last_result": "refresh_outcome_unknown"})
            f.db.commit()  # do not reuse the one-time refresh token even on timeout
            return {"state": "held", "reason": "refresh_outcome_unknown"}
        access, refresh, ttl = pair
        # Persist both new tokens atomically before any further HTTP (getoa).
        # If scope changed while the POST was in-flight, keep pair held on
        # original row; never overwrite another generation/account.
        _store_pair(s.name, access, refresh)
        if _password(s.name, "oa_access_token") != access or _password(s.name, "oa_refresh_token") != refresh:
            raise RuntimeError("encrypted_readback_failed")
        unchanged = scope(f) == s
        verifiable = unchanged and ttl is not None
        reason = "rotation_saved" if verifiable else "rotation_expiry_unknown" if ttl is None else "scope_changed_after_rotation"
        _write(f, s.name, {"generation": generation + 1, "state": "Verifying" if verifiable else "Held",
                          "access_expires_at": now + timedelta(seconds=ttl) if ttl is not None else None,
                          "refresh_expires_at": now + timedelta(days=REFRESH_DAYS),
                          "account_verified_at": None, "last_rotation_at": _now(), "last_result": reason})
        f.db.commit()
        if not verifiable:
            return {"state": "held", "reason": reason}
        return _finish_verifying(f, s, generation + 1, claim, access)
    except Exception:
        # A crash/commit uncertainty leaves the original durable claim or
        # durable rotated pair unavailable. Never retry or log raw exceptions.
        f.db.rollback()
        return {"state": "held", "reason": "refresh_interrupted"}

