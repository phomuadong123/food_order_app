"""Private production-only binding of the documented VPTUTQ Zalo OA contract.

The inherited Zalo Config is deliberately not selected by LIMIT 1 in legacy
mode. Guarded VPTUTQ uses only the encrypted account scope with its dedicated
CONNECT proxy, fixed documented CS/upload/conversation routes, and separate
single-use token lifecycle. No arbitrary URL, redirect, environment proxy,
test provider call, or raw response/error logging is performed.
"""
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import ipaddress
import json as jsonlib
import os
import re
import time
from pathlib import PurePosixPath
from urllib.parse import urlsplit

import frappe
import requests

from food_order_app.release_policy import production_origin
from food_order_app import secure_oa
from .oa_contract import InjectedOA, MESSAGE_URL, UPLOAD_URL, WireResult
from . import domain as d

CONVERSATION_URL = "https://openapi.zalo.me/v2.0/oa/conversation"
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
    oa_id: str
    transport: str = "zalo-v2"
    government_button_mode: str|None = None
    government_cutover: datetime|None = None


def account_key(settings):
    # Stable across access-token rotation, distinct for every approved OA.
    return d.digest(["vptutq-oa-account-v1",settings.site,settings.config_name,settings.app_id,settings.oa_id])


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


def _numeric_uid(value):
    if type(value) is int:
        value=str(value)
    if not isinstance(value,str) or not re.fullmatch(r"[1-9][0-9]{0,18}",value,re.ASCII):
        return None
    return value if int(value)<=9223372036854775807 else None


def approved_settings():
    """A separate explicit owner-approved setting, not inherited send enable."""
    conf = frappe.conf
    transport=conf.get("vptutq_event_notice_transport")
    if (conf.get("vptutq_event_notice_provider_approved") is not True
            or transport not in ("zalo-v2","zalo-v2-government-reply","zalo-v2-government-active-events")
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
    oa_id = _numeric_uid(conf.get("vptutq_event_notice_zalo_oa_id"))
    if (not _safe_string(name) or not _safe_string(app_id) or oa_id is None
            or type(lateness) is not int or not 1 <= lateness <= 300):
        return None
    if transport=="zalo-v2-government-active-events":
        from . import government_active_event_policy as active
        raw=conf.get("vptutq_government_active_event_from")
        try:
            cutover=datetime.strptime(raw,"%Y-%m-%d %H:%M:%S")
            if cutover.strftime("%Y-%m-%d %H:%M:%S")!=raw:return None
        except (ValueError,TypeError):return None
        result=Settings(site,origin,name,app_id,lateness,oa_id,active.MODE,"oa.query.show",cutover)
        if active.policy(frappe,result)is None:return None
    elif transport=="zalo-v2-government-reply":
        if (not secure_oa.required(conf) or conf.get("vptutq_government_reply_approved") is not True
                or conf.get("vptutq_government_reply_exclusive") is not True
                or type(conf.get("vptutq_government_oa_type")) is not int or conf.get("vptutq_government_oa_type")!=4
                or conf.get("vptutq_government_button_mode") not in ("oa.query.hide","oa.query.show")):
            return None
        raw=conf.get("vptutq_government_reply_from")
        try:
            cutover=datetime.strptime(raw,"%Y-%m-%d %H:%M:%S")
            if cutover.strftime("%Y-%m-%d %H:%M:%S")!=raw:return None
        except (ValueError,TypeError):return None
        result=Settings(site,origin,name,app_id,lateness,oa_id,transport,conf.get("vptutq_government_button_mode"),cutover)
    else:
        result = Settings(site, origin, name, app_id, lateness, oa_id)
    if secure_oa.required(conf) and not secure_oa.matches(frappe, result):
        return None
    return result


def _pilot_authority(pilot):
    from .owner_pilot_authority import PilotAuthority
    return type(pilot) is PilotAuthority

def _reservation_read_authority(value):
    from .owner_pilot_qualify import ReservationReadAuthority
    return type(value) is ReservationReadAuthority

def _token(settings,*,pilot=None,reservation_read=None):
    # Recheck current explicit gate and exact selected row for every network
    # step; this also observes inherited externally refreshed access tokens.
    # There is no implicit account fallback or token refresh.
    if pilot is not None and reservation_read is not None:return None
    if reservation_read is not None:
        if not _reservation_read_authority(reservation_read) or not reservation_read.settings_current(settings):return None
    elif pilot is None:
        if approved_settings() != settings:return None
    elif not _pilot_authority(pilot) or not pilot.settings_current(settings):
        return None
    try:
        if secure_oa.required(frappe.conf):
            return secure_oa.access_token(frappe, settings)
        if pilot is not None or reservation_read is not None:return None  # never legacy token/fallback for private owner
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
    if _numeric_uid(plan.recipient) is None:
        return "provider_recipient_invalid"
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


def _read_json(response):
    mime=(response.headers.get("Content-Type") or "").split(";",1)[0].strip().lower()
    if response.status_code!=200 or mime not in ("application/json","text/json"):
        return None
    body=bytearray()
    for chunk in response.iter_content(chunk_size=4096):
        if len(body)+len(chunk)>MAX_RESPONSE_BYTES:
            return None
        body.extend(chunk)
    result=jsonlib.loads(body.decode("utf-8"),object_pairs_hook=_unique_object)
    return result if isinstance(result,dict) else None


class _FixedHttp:
    """Never follows a redirect or uses environment proxies/netrc."""
    def __init__(self,session,settings):
        self.session=session;self.settings=settings

    def __call__(self,method,url,*,headers,timeout,json=None,files=None):
        if (getattr(self.settings,"transport","zalo-v2")!="zalo-v2" or approved_settings()!=self.settings or method!="POST" or url not in (MESSAGE_URL,UPLOAD_URL)
                or timeout!=15 or not isinstance(headers,dict) or set(headers)!={"access_token"}
                or not _safe_string(headers["access_token"],8192)):
            return WireResult(None)
        if url==UPLOAD_URL:
            if json is not None or not isinstance(files,dict) or set(files)!={"file"}:
                return WireResult(None)
            part=files["file"]
            if not isinstance(part,tuple) or len(part)!=2 or not _file_ok(*part):
                return WireResult(None)
            payload={"files":files}
        else:
            if files is not None or not isinstance(json,dict) or set(json)!={"recipient","message"}:
                return WireResult(None)
            recipient=json["recipient"]
            if (not isinstance(recipient,dict) or set(recipient)!={"user_id"}
                    or not _numeric_uid(recipient["user_id"]) or not isinstance(json["message"],dict)):
                return WireResult(None)
            payload={"json":json}
        if secure_oa.required(frappe.conf):
            # Current documented 1:1 CS route, not legacy v2 direct/group.
            # Never send an undocumented button template or stale credential.
            if not secure_oa.configure_session(frappe, self.session, self.settings) or _token(self.settings) != headers["access_token"]:
                return WireResult(None)
            if url == MESSAGE_URL:
                m = json["message"]
                if set(m) == {"text"}:
                    if not isinstance(m["text"],str) or not 1<=len(m["text"])<=MAX_OA_TEXT:return WireResult(None)
                elif set(m) == {"attachment"}:
                    at=m["attachment"]
                    if not isinstance(at,dict) or set(at)!={"type","payload"} or at["type"]!="file":return WireResult(None)
                    part=at["payload"]
                    if not isinstance(part,dict) or set(part)!={"token"} or not _safe_string(part["token"],4096):return WireResult(None)
                else:return WireResult(None)
                url = secure_oa.CS_URL
        attempted=time.time_ns()//1_000_000
        try:
            with self.session.post(url,headers=headers,timeout=(5,15),verify=True,
                    allow_redirects=False,stream=True,**payload) as response:
                return WireResult(_read_json(response),attempted)
        except Exception:
            return WireResult(None,attempted)


def conversation_page(settings,recipient_uid,offset,count=10,*,pilot=None,reservation_read=None):
    """Official documented conversation GET only; safe normalized bounded page.

    Current scope and credentials are rechecked before every request. Raw
    provider response/profile/links/tokens are never returned or logged. The
    caller must still prove the exact direction, OA, recipient and message.
    """
    uid=_numeric_uid(recipient_uid)
    refused={"state":"unavailable","items":[],"short":False,"requested_epoch_ms":None,"observed_epoch_ms":None}
    if (uid is None or type(offset) is not int or not 0<=offset<=90
            or type(count) is not int or not 1<=count<=10):
        return refused
    if pilot is not None and reservation_read is not None:return refused
    if reservation_read is not None:
        if not _reservation_read_authority(reservation_read) or not reservation_read.read_allowed(settings,uid,offset,count):return refused
    elif pilot is None:
        if approved_settings()!=settings:return refused
    elif not _pilot_authority(pilot) or not pilot.read_allowed(settings,uid,offset,count):
        return refused
    try:
        if reservation_read is not None:token=_token(settings,reservation_read=reservation_read)
        else:token=_token(settings) if pilot is None else _token(settings,pilot=pilot)
    except Exception:return refused
    if token is None:return refused
    started=None
    try:
        with requests.Session() as session:
            if not secure_oa.configure_session(frappe,session,settings):return refused
            started=time.time_ns()//1_000_000
            params={"data":jsonlib.dumps({"user_id":int(uid),"offset":offset,"count":count},separators=(",",":"))}
            with session.get(CONVERSATION_URL,params=params,headers={"access_token":token},timeout=(5,15),
                    verify=True,allow_redirects=False,stream=True) as response:
                result=_read_json(response)
        observed=time.time_ns()//1_000_000
    except Exception:
        return refused|{"state":"transport_unknown","requested_epoch_ms":started,
                        "observed_epoch_ms":time.time_ns()//1_000_000 if started is not None else None}
    return _conversation_rows(result, count, started, observed)


def _conversation_rows(result, count, started, observed):
    """Normalizes the identical fixed V2 readback for scoped OA text workers."""
    refused={"state":"unavailable","items":[],"short":False,"requested_epoch_ms":None,"observed_epoch_ms":None}
    unknown=refused|{"state":"invalid_response","requested_epoch_ms":started,"observed_epoch_ms":observed}
    if (not isinstance(result,dict) or type(result.get("error")) is not int or result["error"]!=0
            or not isinstance(result.get("data"),list) or len(result["data"])>count):
        return unknown
    rows=[];seen=set()
    for row in result["data"]:
        if not isinstance(row,dict):return unknown
        mid=row.get("message_id");src=row.get("src");t=row.get("time");kind=row.get("type");message=row.get("message")
        from_id=_numeric_uid(row.get("from_id"));to_id=_numeric_uid(row.get("to_id"))
        if (not _safe_string(mid,200) or mid in seen or type(src) is not int or src not in (0,1)
                or from_id is None or to_id is None or type(t) is not int or not 1_000_000_000_000<=t<=observed
                or not _safe_string(kind,40) or (message is not None and (not isinstance(message,str) or len(message)>10000))):
            return unknown
        seen.add(mid)
        rows.append({"message_id":mid,"src":src,"from_id":from_id,"to_id":to_id,"time":t,"type":kind,"message":message})
    return {"state":"ok","items":rows,"short":len(rows)<count,"requested_epoch_ms":started,"observed_epoch_ms":observed}


def match_conversation_records(oa_id,recipient_uid,expected,fetch_page):
    """Pure independent record comparison; injected normalized pages in tests.

    At most three newest-first pages of ten, no unbounded historical search.
    Contents are compared only when documented/exposed; private file bytes
    and the original button template are not returned by this endpoint.
    """
    recipient=_numeric_uid(recipient_uid);oa_id=_numeric_uid(oa_id)
    pending={step:{"verified":False,"reason":"verification_unavailable"} for step in expected}
    if recipient is None or oa_id is None or not callable(fetch_page) or not 1<=len(expected)<=3:
        return pending
    if any(not isinstance(item,dict) or not _safe_string(item.get("message_id"),200)
           or item.get("recipient")!=recipient or type(item.get("attempted_epoch_ms")) is not int
           or item["attempted_epoch_ms"]<1_000_000_000_000 for item in expected.values()):
        return pending
    ids={item["message_id"] for item in expected.values()}
    if len(ids)!=len(expected):return pending
    rows=[];boundary_complete=False
    for offset in (0,10,20):
        try:page=fetch_page(offset,10)
        except Exception:return pending
        if not isinstance(page,dict) or not isinstance(page.get("items"),list) or type(page.get("short")) is not bool or len(page["items"])>10:
            return pending
        if page.get("state")!="ok":
            return {step:{"verified":False,"reason":"verification_"+page["state"]} for step in expected}
        observed=page.get("observed_epoch_ms")
        if type(observed) is not int or not 1_000_000_000_000<=observed<=9_999_999_999_999:
            return pending
        rows.extend((item,observed) for item in page["items"])
        if page["short"] or ids.issubset({item["message_id"] for item,_ in rows}):
            boundary_complete=True;break
    result={}
    for step,item in expected.items():
        matches=[(row,observed) for row,observed in rows if row["message_id"]==item["message_id"]]
        refused={"verified":False,"reason":"verification_message_not_found" if boundary_complete else "verification_window_incomplete"}
        if len(matches)!=1:
            result[step]=refused if not matches else {"verified":False,"reason":"verification_ambiguous"}
            continue
        row,observed=matches[0]
        if row["src"]!=0 or row["from_id"]!=oa_id or row["to_id"]!=recipient:
            result[step]={"verified":False,"reason":"verification_recipient_mismatch"};continue
        if type(row["time"]) is not int or not item["attempted_epoch_ms"]<=row["time"]<=observed:
            result[step]={"verified":False,"reason":"verification_time_mismatch"};continue
        kind=item.get("expected_kind");text=row["message"];actual_type=row["type"];expected_text=item.get("text_sha256")
        if kind=="text":
            if actual_type!="text" or not isinstance(text,str) or sha256(text.encode("utf-8")).hexdigest()!=expected_text:
                result[step]={"verified":False,"reason":"verification_content_mismatch"};continue
            basis="record_and_text"
        elif kind=="template":
            if actual_type not in ("text","links"):
                result[step]={"verified":False,"reason":"verification_type_mismatch"};continue
            if text is not None and text!="":
                if sha256(text.encode("utf-8")).hexdigest()!=expected_text:
                    result[step]={"verified":False,"reason":"verification_content_mismatch"};continue
                basis="record_and_text_template_not_exposed"
            else:basis="record_only_template"
        elif kind=="file":
            if actual_type not in ("link","links"):
                result[step]={"verified":False,"reason":"verification_type_mismatch"};continue
            # The official record identifies this exact message and recipient,
            # but does not document access to the original file bytes/token.
            basis="record_only_attachment"
        else:
            result[step]={"verified":False,"reason":"verification_type_mismatch"};continue
        result[step]={"verified":True,"basis":basis,"message_time":row["time"]}
    return result


def verify_messages(settings,recipient_uid,expected,*,pilot=None):
    """Production-only fixed official conversation verification."""
    if pilot is None:
        allowed=approved_settings()==settings
    else:
        allowed=_pilot_authority(pilot) and pilot.read_allowed(settings,recipient_uid,0,10) and bool(expected) and all(item.get("recipient")==recipient_uid for item in expected.values())
    if not allowed or any(item.get("account_key")!=account_key(settings) for item in expected.values()):
        return {step:{"verified":False,"reason":"provider_account_changed"} for step in expected}
    return match_conversation_records(settings.oa_id,recipient_uid,expected,
        lambda offset,count:conversation_page(settings,recipient_uid,offset,count) if pilot is None else conversation_page(settings,recipient_uid,offset,count,pilot=pilot))


def dispatch_configured(run,*,offline=None,reconcile=None):
    """Always evaluate due lifecycle; live OA is a separate approved transport."""
    def disabled(reason):
        if frappe.conf.get("vptutq_event_notice_transport")=="zalo-v2-government-active-events":
            return {"delivery_enabled":False,"reason":reason,"active_offline_evaluation_deferred":True,"provider_calls":0}
        evaluated=offline(reason) if callable(offline) else {}
        return {"delivery_enabled":False,**evaluated}
    unavailable=None
    try:
        settings=approved_settings()
        if settings is None:unavailable="provider_unconfigured"
        elif _token(settings) is None:unavailable="provider_configuration_unavailable"
    except Exception:
        frappe.db.rollback();unavailable="provider_configuration_unavailable"
    if unavailable:
        # Do not re-invoke an interrupted offline batch in the same tick.
        try:return disabled(unavailable)
        except Exception:
            frappe.db.rollback()
            return {"delivery_enabled":False,"worker_completed":False,"reason":"notice_evaluation_interrupted"}
    if getattr(settings,"transport","zalo-v2")=="zalo-v2-government-active-events":
        from .government_active_worker import run_configured
        return run_configured(settings,offline=offline,reconcile=reconcile)
    if getattr(settings,"transport","zalo-v2")=="zalo-v2-government-reply":
        from .government_worker import run_configured
        return run_configured(settings,offline=offline,reconcile=reconcile)
    try:
        with requests.Session() as session:
            if not secure_oa.configure_session(frappe,session,settings):return disabled("provider_configuration_unavailable")
            adapter=InjectedOA(_FixedHttp(session,settings),lambda:_token(settings))
            adapter.account_key=account_key(settings)
            result=run(adapter,max_lateness_seconds=settings.max_lateness_seconds,limit=100,plan_validator=validate_plan)
        checks=reconcile(lambda recipient,steps:verify_messages(settings,recipient,steps),account_key=account_key(settings)) if callable(reconcile) else {}
        return {"delivery_enabled":True,**result,**checks}
    except Exception:
        frappe.db.rollback()
        return {"delivery_enabled":True,"worker_completed":False,"reason":"notice_worker_interrupted"}
