"""Read-only OA v3 follower provider. Fixed official URLs; no credential export.
Docs: docs.zaloplatforms.com/docs/OA/quan-ly/quan-ly-thong-tin-nguoi-dung/
truy-xuat-danh-sach-nguoi-dung and truy-xuat-chi-tiet-nguoi-dung.
"""
from dataclasses import dataclass
import json
import os
import time
from urllib.parse import urlsplit

import frappe
import requests

from food_order_app.release_policy import production_origin, isolated_demo
from food_order_app import secure_oa
from . import domain as d
from .production_oa import _public_name, _numeric_uid, _safe_string, _read_json, TEST_ENV

LIST_URL = "https://openapi.zalo.me/v3.0/oa/user/getlist"
DETAIL_URL = "https://openapi.zalo.me/v3.0/oa/user/detail"
ACCOUNT_URL = "https://openapi.zalo.me/v2.0/oa/getoa"
COUNT = 50
LIMIT = 10000
MAX_OFFSET = 9951
MAX_REQUESTS = 250
MAX_SECONDS = 540
INTERVAL = 2.0


class Hold(ValueError):
    """Safe fixed reason code; never includes provider body/credential/UID."""


@dataclass(frozen=True)
class Settings:
    site: str
    origin: str
    config: str
    app_id: str
    oa_id: str

    @property
    def scope(self):
        return d.digest(["vptutq-oa-followers-v1", self.site, self.app_id, self.oa_id])


def approved_settings():
    c=frappe.conf
    if (c.get("vptutq_oa_follower_sync_approved") is not True
            or c.get("vptutq_oa_follower_sync_transport")!="zalo-v3"
            or isolated_demo() or getattr(frappe.flags,"in_test",False)
            or getattr(frappe.local,"request",None) is not None
            or any(c.get(key) for key in ("vptutq_disposable_test_scope","vptutq_qa_site","vptutq_production_staging","vptutq_local_acceptance_enabled"))
            or any(os.environ.get(key,"") not in ("","0") for key in TEST_ENV)):
        return None
    origin=production_origin()
    site=str(getattr(frappe.local,"site","") or "")
    if not origin or not _public_name(site) or not _public_name(urlsplit(origin).hostname):
        return None
    if c.get("vptutq_oa_follower_sync_site")!=site or c.get("vptutq_oa_follower_sync_origin")!=origin:
        return None
    cfg=c.get("vptutq_oa_follower_sync_zalo_config")
    app=_numeric_uid(c.get("vptutq_oa_follower_sync_app_id"))
    oa=_numeric_uid(c.get("vptutq_oa_follower_sync_oa_id"))
    # OA detail.user_id_by_app belongs to the same App namespace used by
    # the inherited dashboard/Vote OAuth login, not any other App on this OA.
    if not _safe_string(cfg) or not app or not oa or _numeric_uid(os.getenv("ZALO_APP_ID"))!=app:return None
    result=Settings(site,origin,cfg,app,oa)
    if secure_oa.required(c) and not secure_oa.matches(frappe,result):return None
    return result


def _token(settings):
    try:
        if approved_settings()!=settings:raise Hold("configuration_changed")
        if secure_oa.required(frappe.conf):
            token=secure_oa.access_token(frappe,settings)
            if token is None:raise Hold("provider_configuration_unavailable")
            return token
        r=frappe.db.get_value("Zalo Config",settings.config,("name","app_id","access_token","need_relogin"),as_dict=True)
        token=r.get("access_token") if r else None
        if (not r or r.name!=settings.config or r.app_id!=settings.app_id or r.need_relogin
                or not _safe_string(token,8192) or not token.isascii() or any(ch.isspace() for ch in token)):
            raise Hold("provider_configuration_unavailable")
        return token
    finally:
        # Worker calls only between committed additive records, never in a
        # mutation transaction. Do not hold a DB read snapshot during HTTP.
        frappe.db.rollback()


def _uid(value):
    # Provider contract uses quoted decimal identifiers, not floats/bools.
    return _numeric_uid(value) if isinstance(value,str) else None


def parse_list(data,offset):
    if (not isinstance(data,dict) or type(data.get("offset")) is not int or data["offset"]!=offset
            or type(data.get("count")) is not int or data["count"]!=COUNT
            or type(data.get("total")) is not int or data["total"]<0 or not isinstance(data.get("users"),list)):
        raise Hold("invalid_list_response")
    users=data["users"]
    if len(users)>COUNT or (users and offset+len(users)>data["total"]):
        raise Hold("invalid_list_response")
    ids=[]
    for row in users:
        uid=_uid(row.get("user_id")) if isinstance(row,dict) else None
        if not uid:raise Hold("invalid_follower_identity")
        ids.append(uid)
    return ids,data["total"]


def parse_detail(data,uid):
    if not isinstance(data,dict) or _uid(data.get("user_id"))!=uid or type(data.get("user_is_follower")) is not bool:
        raise Hold("invalid_detail_response")
    if not data["user_is_follower"]:
        return None
    app=_uid(data.get("user_id_by_app"))
    name=data.get("display_name")
    if not isinstance(name,str):name=""
    try:
        name=d.text(name,maximum=140)
    except d.Invalid:
        name=""
    # Never obtain address/phone/avatar/tags/demographic fields.
    if name in (uid,app):name=""
    return {"oa_uid":uid,"app_uid":app or None,"display_name":name or "Người quan tâm OA"}


class Provider:
    """One scoped read-only scan; no redirects, environment proxies or retry loops."""
    def __init__(self,settings):
        self.settings=settings
        self.session=requests.Session()
        if not secure_oa.configure_session(frappe,self.session,settings):
            self.session.close();raise Hold("provider_configuration_unavailable")
        self.started=time.monotonic()
        self.last=None
        self.calls=0
        self.token=None
        self.quota_exhausted=False
    def close(self):
        self.session.close()
        self.token=None

    def _get(self,url,params=None):
        if url not in (LIST_URL,DETAIL_URL,ACCOUNT_URL):raise Hold("provider_endpoint_invalid")
        if self.quota_exhausted:raise Hold("rate_limit")
        if self.calls>=MAX_REQUESTS or time.monotonic()-self.started>MAX_SECONDS:
            raise Hold("scan_budget")
        if self.last is not None:
            time.sleep(max(0,INTERVAL-(time.monotonic()-self.last)))
        token=_token(self.settings)
        if self.token is not None and self.token!=token:
            raise Hold("configuration_changed")
        self.token=token
        self.last=time.monotonic()
        self.calls+=1
        query={} if params is None else {"data":json.dumps(params,separators=(",",":"))}
        try:
            with self.session.get(url,params=query,headers={"access_token":token},
                                  timeout=(5,10),verify=True,allow_redirects=False,stream=True) as response:
                if response.status_code==429:raise Hold("rate_limit")
                value=_read_json(response)
                if not isinstance(value,dict):raise Hold("provider_response_unavailable")
                if type(value.get("error")) is not int:raise Hold("invalid_provider_response")
                if value["error"]==-32:raise Hold("rate_limit")
                if value["error"]==-211:raise Hold("provider_quota")
                if value["error"]!=0:raise Hold("provider_rejected")
                remain=response.headers.get("X-RateLimit-Remain")
                # A success at the quota boundary is usable; the next call
                # (including detail) must wait for another explicitly invoked run.
                if remain is not None and remain.isdecimal() and int(remain)==0:
                    self.quota_exhausted=True
                if not isinstance(value.get("data"),dict):raise Hold("invalid_provider_response")
                return value["data"]
        except Hold:
            raise
        except (requests.RequestException,ValueError,UnicodeError):
            raise Hold("provider_response_unavailable") from None

    def verify_account(self):
        data=self._get(ACCOUNT_URL)
        # Current official docs list oa_id, while example spells it oaid.
        candidates=[_numeric_uid(data[k]) for k in ("oa_id","oaid") if k in data]
        if not candidates or any(v!=self.settings.oa_id for v in candidates) or data.get("is_verified") is not True:
            raise Hold("provider_account_mismatch")

    def page(self,offset):
        if type(offset) is not int or not 0<=offset<=MAX_OFFSET:
            raise Hold("provider_window_cap")
        return parse_list(self._get(LIST_URL,{"offset":offset,"count":COUNT,"is_follower":True}),offset)

    def detail(self,uid):
        if not _uid(uid):raise Hold("invalid_follower_identity")
        return parse_detail(self._get(DETAIL_URL,{"user_id":uid}),uid)
