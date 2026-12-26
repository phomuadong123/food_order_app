"""Private production-only binding of the documented VPTUTQ Zalo OA contract.

The inherited Zalo Config is deliberately not selected by LIMIT 1. Only the
explicitly approved site, origin, configuration record and application may
enable a fixed direct OA transport. No refresh, arbitrary URL, proxy, redirect,
real provider call from a test, or raw response/error logging is performed.
"""
from dataclasses import dataclass
import ipaddress
import json as jsonlib
import os
from pathlib import PurePosixPath
from urllib.parse import urlsplit

import frappe
import requests

from food_order_app.release_policy import production_origin
from .oa_contract import InjectedOA, MESSAGE_URL, UPLOAD_URL

MAX_RESPONSE_BYTES = 64 * 1024
MAX_OA_FILE_BYTES = 5_000_000
MAX_OA_TEXT = 2000
MAX_ACTION_PAYLOAD_BYTES = 512
OA_FILE_TYPES = {".pdf", ".doc", ".docx", ".csv"}
PRIVATE_SUFFIXES = (".localhost", ".local", ".test", ".example", ".invalid", ".internal")
TEST_ENV = ("VPTUTQ_COMBINED_TEST_SCOPE", "VPTUTQ_LOCAL_CONFERENCE_DEMO",
            "VPTUTQ_PRESENTATION", "VPTUTQ_TEST_SCOPE", "VPTUTQ_QA_SCOPE")


@dataclass(frozen=True)
class Settings:
    site: str
    origin: str
    config_name: str
    app_id: str
    max_lateness_seconds: int


def _safe_string(value, maximum=140):
    return (isinstance(value, str) and 0 < len(value) <= maximum
            and value == value.strip() and all(ord(char) >= 32 and ord(char) != 127 for char in value))


def _public_name(value):
    if not _safe_string(value, 253):
        return False
    value = value.lower().rstrip(".")
    try:
        ipaddress.ip_address(value.strip("[]"))
    except ValueError:
        return value != "localhost" and not value.endswith(PRIVATE_SUFFIXES)
    return False


def approved_settings():
    """A separate explicit owner-approved setting, not inherited send enable."""
    conf = frappe.conf
    if (conf.get("vptutq_event_notice_provider_approved") is not True
            or conf.get("vptutq_event_notice_transport") != "zalo-v2"
            or getattr(frappe.flags, "in_test", False)
            or getattr(frappe.local, "request", None) is not None
            or conf.get("vptutq_disposable_test_scope") or conf.get("vptutq_demo")
            or any(os.environ.get(key, "") not in ("", "0") for key in TEST_ENV)):
        return None
    origin = production_origin()
    site = str(getattr(frappe.local, "site", "") or "")
    if not origin or not _public_name(site) or not _public_name(urlsplit(origin).hostname):
        return None
    if conf.get("vptutq_event_notice_site") != site or conf.get("vptutq_event_notice_origin") != origin:
        return None
    name = conf.get("vptutq_event_notice_zalo_config")
    app_id = conf.get("vptutq_event_notice_zalo_app_id")
    lateness = conf.get("vptutq_event_notice_max_lateness_seconds")
    if (not _safe_string(name) or not _safe_string(app_id)
            or type(lateness) is not int or not 1 <= lateness <= 300):
        return None
    return Settings(site, origin, name, app_id, lateness)


def _token(settings):
    # Recheck current explicit gate and exact selected row for every network
    # step; this also observes inherited externally refreshed access tokens.
    # There is no implicit account fallback or token refresh.
    if approved_settings() != settings:
        return None
    try:
        row = frappe.db.get_value("Zalo Config", settings.config_name,
                                  ("name", "app_id", "access_token", "need_relogin"), as_dict=True)
        if not row or row.get("name") != settings.config_name or row.get("app_id") != settings.app_id or row.get("need_relogin"):
            return None
        token = row.get("access_token")
        if (not _safe_string(token, 8192) or not token.isascii()
                or any(char.isspace() for char in token)):
            return None
        return token
    finally:
        # This credential read occurs only at scheduler preflight or after a
        # durable step claim committed. Never retain a stale transaction over
        # provider I/O. No token is included in a durable result.
        frappe.db.rollback()


def _file_ok(filename, body):
    return (_safe_string(filename)
            and "/" not in filename and "\\" not in filename
            and PurePosixPath(filename).suffix.lower() in OA_FILE_TYPES
            and isinstance(body, bytes) and 0 < len(body) <= MAX_OA_FILE_BYTES)


def validate_plan(plan):
    """Return only a safe hold reason before a first/next provider step."""
    if plan.file is not None:
        if not isinstance(plan.file, tuple) or len(plan.file) != 2 or not _file_ok(*plan.file):
            return "provider_file_limit"
    for step in plan.steps:
        if step.file_digest:
            if plan.file is None:
                return "provider_file_limit"
            continue
        message = step.message
        if not isinstance(message, dict):
            return "provider_message_invalid"
        content = message.get("text")
        if not isinstance(content, str) or not content or len(content) > MAX_OA_TEXT:
            return "provider_text_limit"
        if set(message) == {"text"}:
            continue
        attachment = message.get("attachment")
        if set(message) != {"text", "attachment"} or not isinstance(attachment, dict) or set(attachment) != {"type", "payload"}:
            return "provider_message_invalid"
        payload = attachment["payload"]
        buttons = payload.get("buttons") if isinstance(payload, dict) and set(payload) == {"buttons"} else None
        if attachment["type"] != "template" or not isinstance(buttons, list) or len(buttons) != 3:
            return "provider_message_invalid"
        for button in buttons:
            if (not isinstance(button, dict) or set(button) != {"title", "type", "payload"}
                    or button["type"] != "oa.query.show" or not _safe_string(button["title"], 100)
                    or not _safe_string(button["payload"], 1000)):
                return "provider_message_invalid"
            try:
                if len(button["payload"].encode("utf-8")) > MAX_ACTION_PAYLOAD_BYTES:
                    return "provider_action_payload_limit"
            except UnicodeEncodeError:
                return "provider_message_invalid"
    return None


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


class _FixedHttp:
    """Never follows a redirect or uses environment proxies/netrc."""
    def __init__(self, session, settings):
        self.session = session
        self.settings = settings

    def __call__(self, method, url, *, headers, timeout, json=None, files=None):
        # InjectedOA is the sole caller; independently refuse a different
        # operation/target/header form. Only the two documented POST endpoints.
        if (approved_settings() != self.settings or method != "POST"
                or url not in (MESSAGE_URL, UPLOAD_URL) or timeout != 15
                or not isinstance(headers, dict) or set(headers) != {"access_token"}
                or not _safe_string(headers["access_token"], 8192)):
            return None
        if url == UPLOAD_URL:
            if json is not None or not isinstance(files, dict) or set(files) != {"file"}:
                return None
            part = files["file"]
            if not isinstance(part, tuple) or len(part) != 2 or not _file_ok(*part):
                return None
            payload = {"files": files}
        else:
            if files is not None or not isinstance(json, dict) or set(json) != {"recipient", "message"}:
                return None
            recipient = json["recipient"]
            if (not isinstance(recipient, dict) or set(recipient) != {"user_id"}
                    or not _safe_string(recipient["user_id"], 128) or not isinstance(json["message"], dict)):
                return None
            payload = {"json": json}
        try:
            with self.session.post(url, headers=headers, timeout=(5, 15), verify=True,
                    allow_redirects=False, stream=True, **payload) as response:
                # Only an actual explicit OA JSON error on the documented
                # successful HTTP envelope is known rejected. Transport
                # errors, 3xx/4xx/5xx, other bodies, truncation -> uncertain.
                mime = (response.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
                if response.status_code != 200 or mime not in ("application/json", "text/json"):
                    return None
                body = bytearray()
                for chunk in response.iter_content(chunk_size=4096):
                    if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                        return None
                    body.extend(chunk)
                result = jsonlib.loads(body.decode("utf-8"), object_pairs_hook=_unique_object)
                return result if isinstance(result, dict) else None
        except Exception:
            # Do not stringify provider errors/response/request details.
            return None


def dispatch_configured(run):
    """Run private scheduled delivery only after exact local owner approval.

    No network client is created on a disabled/test site or absent/invalid
    configuration. Return safe counts only; run is the existing durable
    notice worker, never a website method or caller-supplied recipient list.
    """
    try:
        settings = approved_settings()
        if settings is None or _token(settings) is None:
            return {"delivery_enabled": False}
    except Exception:
        frappe.db.rollback()
        return {"delivery_enabled": False, "reason": "provider_configuration_unavailable"}
    try:
        with requests.Session() as session:
            session.trust_env = False
            adapter = InjectedOA(_FixedHttp(session, settings), lambda: _token(settings))
            result = run(adapter, max_lateness_seconds=settings.max_lateness_seconds,
                         limit=100, plan_validator=validate_plan)
            return {"delivery_enabled": True, **result}
    except Exception:
        # A durable active claim/ACK may already exist; never reset or replay
        # it. Only a safe failed-worker indicator, not raw provider data.
        frappe.db.rollback()
        return {"delivery_enabled": True, "worker_completed": False, "reason": "notice_worker_interrupted"}
