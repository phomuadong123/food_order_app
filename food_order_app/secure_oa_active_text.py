"""Private Gov OA V2 proactive direct text for durably claimed existing outboxes.

Separate from V3 consultation, daily group messaging and signed reactive pilot.
No whitelisted route, fallback, retries, credential read outside secure scope, or
activation by event/reply configuration. A quota count is not itself a payment
guarantee: explicit current exact free-policy and exclusive-writer authority is
required before the provider can be called. Production is OFF absent approval.
"""
from dataclasses import dataclass
import ast
import inspect
import textwrap
from urllib.parse import urlsplit, parse_qs
from hashlib import sha256
import json
import re
import time

import frappe
import requests

from food_order_app import secure_oa
from food_order_app.vptutq_events import oa_identity, production_oa as remote
from food_order_app.vptutq_events import government_active_contract as contract

_POLICY = "vptutq_government_active_text_policy"
_MODE = "vptutq_secure_text_transport"
_HEX = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
# A fresh observed quota must precede the sole mutating call.
MAX_QUOTA_AGE_MS = 5000


@dataclass(frozen=True)
class ActiveSettings:
    scope: secure_oa.Scope
    provider: remote.Settings
    evidence_sha256: str
    policy_signature: str
    expires_epoch_ms: int
    owner_map: str | None
    owner_oa_uid: str | None


def now_ms():
    return time.time_ns() // 1_000_000


def approved_settings():
    c = frappe.conf
    if c.get(_MODE) != contract.MODE:
        return None
    s = secure_oa.scope(frappe)
    if not s:
        return None
    # This is a private deployment-policy gate. No automatic generation, and
    # no field present in an end-user request. Actual source for the proof:
    # independently reviewed current account active entitlement/exclusivity.
    envelope = c.get(_POLICY)
    if not isinstance(envelope, dict) or set(envelope) != {"manifest", "signature"}:
        return None
    p, signature = envelope["manifest"], envelope["signature"]
    keys = {"schema", "site", "origin", "app_id", "oa_id", "credential_name",
            "approved", "exclusive_active_writer", "fee_policy", "proof_sha256",
            "billing_evidence_sha256", "writer_evidence_sha256", "issued_epoch_ms",
            "expires_epoch_ms", "recipient_scope", "owner_map", "owner_oa_uid"}
    if not isinstance(p, dict) or set(p) != keys or not contract.policy_signature_valid(
            p, signature, contract.FEE_POLICY_SIGNER_PUBLIC_KEY_HEX):
        return None
    if (p["schema"] != contract.POLICY_SCHEMA or p["approved"] is not True
            or p["exclusive_active_writer"] is not True
            or p["fee_policy"] != "official-active-free-no-paid-path-exclusive"
            or (p["site"], p["origin"], p["app_id"], p["oa_id"], p["credential_name"])
               != (s.site, s.origin, s.app_id, s.oa_id, s.name)
            or not all(isinstance(p[key], str) and _HEX.fullmatch(p[key]) for key in
                       ("proof_sha256", "billing_evidence_sha256", "writer_evidence_sha256"))
            or type(p["issued_epoch_ms"]) is not int or type(p["expires_epoch_ms"]) is not int
            or not p["issued_epoch_ms"] <= now_ms() < p["expires_epoch_ms"]):
        return None
    if p["recipient_scope"] == "owner":
        if (not remote._safe_string(p["owner_map"]) or not isinstance(p["owner_oa_uid"], str)
                or contract.uid(p["owner_oa_uid"]) != p["owner_oa_uid"]):
            return None
    elif p["recipient_scope"] == "eligible-native":
        if p["owner_map"] is not None or p["owner_oa_uid"] is not None:
            return None
    else:
        return None
    provider = remote.Settings(s.site, s.origin, s.name, s.app_id, 1, s.oa_id, contract.MODE)
    if not secure_oa.matches(frappe, provider):
        return None
    return ActiveSettings(s, provider, p["proof_sha256"], signature, p["expires_epoch_ms"], p["owner_map"], p["owner_oa_uid"])


def _token(settings):
    try:
        if approved_settings() != settings:
            return None
        token = secure_oa.access_token(frappe, settings.provider)
        return token if secure_oa._secret(token) else None
    finally:
        frappe.db.rollback()


def _current_membership_uid(settings, profile):
    """Current exact native Following proof, independent of legacy daily flag.

    A Pending owner may be proven Following for event use without becoming
    eligible for inherited daily/payment flows. This read-only resolver makes
    no authority/eligibility write and is not itself a send grant.
    """
    from food_order_app.vptutq_events import follower_membership as membership, follower_sync
    scope = oa_identity.follower_scope(settings.provider)
    if not scope or membership.account_scope() != scope or not membership.follows(profile):
        return None
    now = membership.now_datetime()
    rows = frappe.db.sql(f"""SELECT o.name AS observation,o.oa_uid,o.app_uid,
      p.proof_key,p.checked_at,p.name AS proof_name,p.sync_run,
      r.status,r.`trigger` AS `trigger`,r.business_actor,r.desk_actor
      FROM `tabZalo User Map` u
      JOIN `tabVPTUTQ OA Follower` o ON BINARY o.app_uid=BINARY u.zalo_id
      JOIN `tabVPTUTQ OA Membership Proof` p ON BINARY p.observation=BINARY o.name
      JOIN `tabVPTUTQ OA Sync Run` r ON BINARY r.name=BINARY p.sync_run
      WHERE BINARY u.name=BINARY %s AND BINARY u.zalo_id=BINARY %s
        AND BINARY o.account_scope=BINARY %s AND {membership.shape("u", "o")}
        AND BINARY p.name=BINARY (SELECT pl.name FROM `tabVPTUTQ OA Membership Proof` pl
           WHERE BINARY pl.observation=BINARY o.name ORDER BY pl.checked_at DESC,pl.name DESC LIMIT 1)
        AND BINARY p.account_scope=BINARY o.account_scope AND BINARY p.oa_uid=BINARY o.oa_uid
        AND BINARY p.app_uid=BINARY o.app_uid AND BINARY p.membership_state=BINARY 'Following'
        AND p.checked_at BETWEEN %s AND %s AND BINARY r.status=BINARY 'Completed'
        LIMIT 2""", (profile.name, profile.zalo_id, scope, now-membership.FRESHNESS, now), as_dict=True)
    if len(rows) != 1:
        return None
    row = rows[0]
    if (row.app_uid != profile.zalo_id or not isinstance(row.oa_uid, str) or contract.uid(row.oa_uid) != row.oa_uid
            or row.proof_key != membership.digest(["oa-membership-proof-v1", scope, row.sync_run,
                                                   row.observation, row.oa_uid, row.app_uid])):
        return None
    if row.trigger == "Owner verification":
        # The separately authenticated owner attestation must match exact
        # current native proof; ordinary send still requires native eligibility.
        a = frappe.db.sql("""SELECT owner_map, observation, sync_run, membership_proof,
            account_scope, recipient_hash, provider_observed_at, proof_expires_at
            FROM `tabVPTUTQ OA Owner Attestation`
            WHERE BINARY membership_proof=BINARY %s LIMIT 2""", (row.proof_name,), as_dict=True)
        if len(a) != 1 or row.business_actor != profile.name or row.desk_actor:
            return None
        a = a[0]
        if ((a.owner_map,a.observation,a.sync_run,a.membership_proof,a.account_scope,a.recipient_hash,a.provider_observed_at)
                != (profile.name,row.observation,row.sync_run,row.proof_name,scope,
                    sha256(row.oa_uid.encode()).hexdigest(),row.checked_at)
                or not row.checked_at <= now < a.proof_expires_at <= row.checked_at+membership.FRESHNESS):
            return None
    elif not follower_sync._run_authorized(row):
        return None
    return row.oa_uid


def _snapshot(settings, profile_name, raw_uid, current_recipient):
    try:
        if approved_settings() != settings or current_recipient() != raw_uid:
            return None
        if settings.owner_map is not None and settings.owner_map != profile_name:
            return None
        profile = frappe.db.get_value("Zalo User Map", profile_name,
                    ("name", "zalo_id", "is_active", "oa_follower"), as_dict=True)
        if (not profile or profile.name != profile_name or profile.zalo_id != raw_uid
                or not profile.is_active or not profile.oa_follower):
            return None
        uid = oa_identity.recipient(profile, require_account=True, settings=settings.provider)
        if (not isinstance(uid, str) or contract.uid(uid) != uid or settings.owner_oa_uid not in (None, uid)
                or _current_membership_uid(settings, profile) != uid):
            return None
        return uid
    finally:
        frappe.db.rollback()


def _adapter_native_contract():
    """Prove installed Requests sends without redirect/eager decode or retries."""
    try:
        tree = ast.parse(textwrap.dedent(inspect.getsource(requests.adapters.HTTPAdapter.send)))
        calls = [x for x in ast.walk(tree) if isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute)
                 and x.func.attr == "urlopen"]
        if len(calls) != 1:
            return False
        kw = {x.arg:x.value for x in calls[0].keywords}
        retry = kw.get("retries")
        return (all(isinstance(kw.get(k), ast.Constant) and kw[k].value is False
                    for k in ("redirect","preload_content","decode_content"))
                and isinstance(retry, ast.Attribute) and retry.attr == "max_retries"
                and isinstance(retry.value, ast.Name) and retry.value.id == "self")
    except (OSError, TypeError, SyntaxError, AttributeError, ValueError):
        return False


def _configure_active_session(session, settings):
    # Fresh exact adapter, no Session.send()/redirect resolution/cookie handling.
    if not _adapter_native_contract():
        return None
    adapter = requests.adapters.HTTPAdapter(max_retries=0)
    session.mount("https://", adapter)
    if (type(adapter) is not requests.adapters.HTTPAdapter or adapter.max_retries.total != 0
            or not secure_oa.configure_session(frappe, session, settings.provider)
            or session.trust_env is not False or session.proxies != {"https":settings.scope.proxy}
            or session.get_adapter(contract.MESSAGE_URL) is not adapter):
        return None
    return adapter


def _owns(lock):
    found = frappe.db.sql("SELECT IS_USED_LOCK(%s)=CONNECTION_ID()", (lock,))
    return bool(found and type(found[0][0]) is int and found[0][0] == 1)


def _prepared(method, url, token, *, payload=None, params=None):
    # Prepare a *bare* Requests object; no Session headers, cookies, hooks,
    # auth, params, environment proxy/netrc or next request can be merged.
    if not secure_oa._secret(token):
        return None
    headers = {"access_token":token}
    if (method,url) == ("POST",contract.QUOTA_URL):
        if payload is not None or params is not None:
            return None
        headers["Content-Type"]="application/json"
    elif (method,url) == ("POST",contract.MESSAGE_URL):
        if (not isinstance(payload,dict) or set(payload)!={"recipient","message"}
                or not isinstance(payload["recipient"],dict) or set(payload["recipient"])!={"user_id"}
                or not isinstance(payload["message"],dict) or set(payload["message"])!={"text"}
                or contract.text_message(payload["recipient"]["user_id"],payload["message"]["text"])!=payload
                or params is not None):
            return None
        headers["Content-Type"]="application/json"
    elif (method,url) == ("GET",secure_oa.ACCOUNT_URL):
        if payload is not None or params is not None:
            return None
    elif (method,url) == ("GET",remote.CONVERSATION_URL):
        if payload is not None or not isinstance(params,dict) or set(params)!={"data"}:
            return None
        try:
            data=json.loads(params["data"])
        except (ValueError,TypeError):
            return None
        if (not isinstance(data,dict) or set(data)!={"user_id","offset","count"}
                or type(data["user_id"]) is not int or not contract.uid(data["user_id"])
                or type(data["offset"]) is not int or not 0<=data["offset"]<=90
                or type(data["count"]) is not int or not 1<=data["count"]<=10
                or params["data"]!=json.dumps(data,separators=(",",":"))):
            return None
    else:
        return None
    item = requests.Request(method,url,headers=headers,json=payload,params=params).prepare()
    u=urlsplit(item.url)
    expected=urlsplit(url)
    if (item.method!=method or (u.scheme,u.netloc,u.path,u.fragment)!=(expected.scheme,expected.netloc,expected.path,"")
            or (parse_qs(u.query,keep_blank_values=True,strict_parsing=True) if u.query else {})
               != ({k:[v] for k,v in params.items()} if params else {})
            or item.headers.get("access_token")!=token
            or set(k.lower() for k in item.headers)-{"access_token","content-type","content-length"}):
        return None
    if payload is None:
        if item.body not in (None,b"","") or item.headers.get("Content-Length") not in (None,"0"):
            return None
        if method=="POST" and (item.headers.get("Content-Length")!="0" or item.headers.get("Content-Type")!="application/json"):
            return None
    else:
        if (not isinstance(item.body,bytes) or item.headers.get("Content-Type")!="application/json"
                or item.headers.get("Content-Length")!=str(len(item.body)) or json.loads(item.body)!=payload):
            return None
    return item


def _wire(session, adapter, settings, token, method, url, *, payload=None, params=None,
          lock=None, current_uid=None, quota_start=None):
    """Return (bounded body, actual adapter-entry epoch, prewire hold reason).

    Only the direct message path can mutate. It requires the sole existing
    durable caller claim, account lock, a current recipient and fresh quota;
    unknown/exception at or after adapter entry is never retried.
    """
    attempted=None; prepared=None; response=None
    try:
        if approved_settings()!=settings or _token(settings)!=token:
            return None,None,"active_credential_or_policy_changed"
        prepared=_prepared(method,url,token,payload=payload,params=params)
        if (prepared is None or type(adapter) is not requests.adapters.HTTPAdapter
                or session.get_adapter(prepared.url) is not adapter or adapter.max_retries.total!=0
                or session.trust_env is not False or session.proxies!={"https":settings.scope.proxy}):
            return None,None,"active_wire_guard"
        if url==contract.MESSAGE_URL:
            uid=payload["recipient"]["user_id"]
            if not callable(current_uid) or not lock or current_uid()!=uid or _token(settings)!=token or not _owns(lock):
                return None,None,"active_recipient_or_credential_changed"
            stamp=now_ms()
            if (not isinstance(quota_start,tuple) or len(quota_start)!=2 or type(quota_start[0])is not int or type(quota_start[1])is not int
                    or not 0<=stamp-quota_start[0]<=MAX_QUOTA_AGE_MS or not 0<=time.monotonic_ns()-quota_start[1]<=MAX_QUOTA_AGE_MS*1_000_000):
                return None,None,"active_quota_stale"
            attempted=stamp
        else:
            attempted=now_ms()
        response=adapter.send(prepared,timeout=(5,15),verify=True,stream=True,cert=None,
                              proxies={"https":settings.scope.proxy})
        # No non-200 body consumption, including enormous 3xx or Location.
        if type(response.status_code) is not int or response.status_code!=200:
            return None,attempted,None
        return remote._read_json(response),attempted,None
    except Exception:
        return None,attempted,None if attempted is not None else "active_wire_guard"
    finally:
        if prepared is not None:
            prepared.headers.pop("access_token",None)
        if response is not None:
            # Closing must not turn an attempted send into a no-send result.
            try:response.close()
            except Exception:pass


def _read_quota(session, adapter, settings, token):
    # Official POST empty body; no message_id, recipient or JSON object.
    return _wire(session,adapter,settings,token,"POST",contract.QUOTA_URL)


def _verify_conversation(settings, token, uid, expected, current_uid):
    if approved_settings() != settings or _token(settings) != token or current_uid() != uid:
        return {"verified": False, "reason": "provider_account_changed"}
    def page(offset, count):
        if (approved_settings() != settings or current_uid() != uid or _token(settings) != token
                or type(offset) is not int or not 0 <= offset <= 90
                or type(count) is not int or not 1 <= count <= 10):
            return {"state": "unavailable", "items": [], "short": False}
        started = None
        try:
            with requests.Session() as session:
                adapter = _configure_active_session(session, settings)
                if adapter is None:
                    return {"state": "unavailable", "items": [], "short": False}
                params = {"data": json.dumps({"user_id": int(uid), "offset": offset, "count": count},
                                             separators=(",", ":"))}
                payload,started,_ = _wire(session,adapter,settings,token,"GET",remote.CONVERSATION_URL,params=params)
                if started is None:
                    return {"state":"unavailable","items":[],"short":False}
            return remote._conversation_rows(payload, count, started, now_ms())
        except Exception:
            return {"state": "transport_unknown", "items": [], "short": False,
                    "requested_epoch_ms": started, "observed_epoch_ms": now_ms()}
    return remote.match_conversation_records(settings.scope.oa_id, uid, expected, page).get("notice", {})


def deliver(profile_name, raw_uid, text, current_recipient):
    """No business write or commit: the two existing native outboxes own claim/status.

    The advisory lock serializes our account-wide active allowance. An explicitly
    approved exclusive active writer covers other software/OA management writers;
    the process lock alone cannot establish a no-fee contract with Zalo.
    """
    held = {"state": "held", "reason": "active_configuration_unavailable",
            "attempted": False, "verified": False}
    if not callable(current_recipient) or not profile_name or not raw_uid:
        return held
    settings = approved_settings()
    if not settings:
        return held
    # No provider route is selected by a quota failure, even as fallback.
    lock = "vptutq-gov-active:" + remote.account_key(settings.provider)[:40]
    acquired = False
    attempted = None
    result = held
    try:
        acquired = frappe.db.sql("SELECT GET_LOCK(%s,0)", (lock,)) == ((1,),)
        if not acquired or not _owns(lock):
            return held | {"reason": "active_account_busy_or_lock_lost"}
        current_uid = lambda: _snapshot(settings, profile_name, raw_uid, current_recipient)
        uid = current_uid()
        payload = contract.text_message(uid, text)
        if payload is None:
            return held | {"reason": "active_recipient_or_content_unavailable"}
        token = _token(settings)
        if not token:
            return held | {"reason": "active_credential_unavailable"}
        with requests.Session() as session:
            adapter = _configure_active_session(session, settings)
            if adapter is None:
                return held
            # Same fixed exact adapter, credential, verified current OA type4.
            account,_,_ = _wire(session,adapter,settings,token,"GET",secure_oa.ACCOUNT_URL)
            if not contract.same_verified_government_account(account, settings.scope.oa_id):
                return held | {"reason": "active_account_unverified"}
            if current_uid() != uid or _token(settings) != token or not _owns(lock):
                return held | {"reason": "active_recipient_or_credential_changed"}
            quota_mono=time.monotonic_ns()
            quota_body,quota_start,_ = _read_quota(session,adapter,settings,token)
            quota, reason = contract.read_active_quota(quota_body)
            if quota is None or quota.remain < 1:
                return held | {"reason": reason}
            # Exact checked and prepared direct V2 message, one adapter entry,
            # and only then the timestamp is a message attempt.
            body,attempted,prewire = _wire(session,adapter,settings,token,"POST",contract.MESSAGE_URL,
                        payload=payload,lock=lock,current_uid=current_uid,quota_start=(quota_start,quota_mono))
            if attempted is None:
                return held | {"reason": prewire or "active_wire_guard"}
            result = {"state": "unknown", "reason": "provider_outcome_unconfirmed",
                      "attempted": True, "verified": False, "attempted_epoch_ms": attempted, "transport":contract.MODE, "fee_accounting_verified":False}
            state, reason, mid = contract.parse_message_ack(body, uid)
            result |= {"state": state, "reason": reason}
            if state != "acknowledged":
                return result
            if mid:result["provider_message_id"] = mid
            if reason=="provider_ack_explicit_fee_marker":return result
            # Active free quota is an eligibility observation, not an
            # accounting ledger. Actual confirmed owner delivery did not
            # decrement quota and had no history match. Record observation
            # independently; an ACK is never relabelled Failed or replayed.
            after_body=None
            try:
                after_body,_,_ = _read_quota(session,adapter,settings,token)
                after, _ = contract.read_active_quota(after_body)
            except Exception:
                after = None
            result["quota_before"]={"remain":quota.remain,"total":quota.total}
            if contract.fee_marker(after_body):return result | {"reason":"provider_ack_explicit_fee_marker"}
            result["quota_after"]={"remain":after.remain,"total":after.total}if after else None
            if not _owns(lock):return result | {"reason":"provider_ack_scope_lock_lost"}
            if not mid:return result
        expected = {"notice": {"message_id": mid, "recipient": uid, "attempted_epoch_ms": attempted,
                    "expected_kind": "text", "text_sha256": sha256(text.encode("utf-8")).hexdigest(),
                    "account_key": remote.account_key(settings.provider)}}
        check = _verify_conversation(settings, token, uid, expected, current_uid)
        if _owns(lock) and check.get("verified") is True and check.get("basis") == "record_and_text":
            return result | {"state": "verified", "reason": "active_conversation_verified_fee_accounting_unknown",
                             "verified": True, "provider_message_time": check.get("message_time")}
        return result
    except Exception:
        return result | {"state": "unknown" if attempted is not None else "held",
                         "reason": "active_transport_interrupted"}
    finally:
        # A durable caller claim already exists; do not mutate the business row,
        # retry, or retain a read transaction over provider I/O.
        try:
            frappe.db.rollback()
        finally:
            if acquired:
                try:
                    frappe.db.sql("SELECT RELEASE_LOCK(%s)", (lock,))
                except Exception:
                    # No retry; a connection loss also releases its advisory lock.
                    pass

