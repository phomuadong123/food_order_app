"""Read-only OA follower provider. Fixed official URLs; no credential export.
Business V3 remains the default explicit transport. Government V2 is separate,
secure-account/type-verified, opt-in only; it is never an error fallback.
Official docs: docs.zaloplatforms.com/docs/OA/v2/lay-danh-sach-khach-hang-quan-tam-oa
and lay-thong-tin-khach-hang-quan-tam-oa (Government OA compatibility).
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
GOV_LIST_URL = "https://openapi.zalo.me/v2.0/oa/getfollowers"
GOV_DETAIL_URL = "https://openapi.zalo.me/v2.0/oa/getprofile"
GOV_TRANSPORT = "zalo-v2-government"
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
    transport: str = "zalo-v3"

    @property
    def scope(self):
        return d.digest(["vptutq-oa-followers-v1", self.site, self.app_id, self.oa_id])


def approved_settings():
    c=frappe.conf
    transport=c.get("vptutq_oa_follower_sync_transport")
    if (c.get("vptutq_oa_follower_sync_approved") is not True
            or transport not in ("zalo-v3",GOV_TRANSPORT)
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
    if transport==GOV_TRANSPORT:
        kind=c.get("vptutq_oa_follower_sync_oa_type")
        if c.get("vptutq_oa_secure_enabled") is not True or type(kind) is not int or kind!=4:return None
    result=Settings(site,origin,cfg,app,oa,transport)
    if secure_oa.required(c) and not secure_oa.matches(frappe,result):return None
    return result


def _token(settings):
    try:
        if approved_settings()!=settings:raise Hold("configuration_changed")
        if settings.transport==GOV_TRANSPORT and frappe.conf.get("vptutq_oa_secure_enabled") is not True:
            raise Hold("provider_configuration_unavailable")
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


def parse_government_list(data,offset):
    # V2 documents total/followers, without offset/count response echoes.
    if (type(offset) is not int or not 0<=offset<=MAX_OFFSET or not isinstance(data,dict)
            or type(data.get("total")) is not int or data["total"]<0
            or not isinstance(data.get("followers"),list)):
        raise Hold("invalid_list_response")
    rows=data["followers"]
    if len(rows)>COUNT or offset+len(rows)>data["total"]:
        raise Hold("invalid_list_response")
    ids=[]
    for row in rows:
        uid=_numeric_uid(row.get("user_id")) if isinstance(row,dict) else None
        if not uid:raise Hold("invalid_follower_identity")
        ids.append(uid)
    if len(ids)!=len(set(ids)):raise Hold("unstable_listing")
    return ids,data["total"]


def parse_government_detail(data,uid):
    # Both identifiers are documented long integers (or quoted decimals).
    # A profile is ALSO available for OA/App administrators: this parser
    # does not claim following. The caller must prove current list inclusion.
    if (not _uid(uid) or not isinstance(data,dict) or _numeric_uid(data.get("user_id"))!=uid):
        raise Hold("invalid_detail_response")
    app=data.get("user_id_by_app")
    normalized=_numeric_uid(app)
    if app is not None and not normalized:raise Hold("invalid_detail_response")
    name=data.get("display_name")
    if not isinstance(name,str):name=""
    try:name=d.text(name,maximum=140)
    except d.Invalid:name=""
    if name in (uid,normalized):name=""
    return {"oa_uid":uid,"app_uid":normalized,"display_name":name or "Người quan tâm OA"}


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
        self._government_verified=False
        self._government_listed=set()
        self._government_total=None
        self._government_next_offset=0
        self._government_complete=False
    def close(self):
        self.session.close()
        self.token=None
        if self.settings.transport==GOV_TRANSPORT:
            self._government_verified=False
            self._government_listed.clear()
            self._government_complete=False

    def _get(self,url,params=None):
        transport=self.settings.transport
        if transport==GOV_TRANSPORT:endpoints=(GOV_LIST_URL,GOV_DETAIL_URL,ACCOUNT_URL)
        elif transport=="zalo-v3":endpoints=(LIST_URL,DETAIL_URL,ACCOUNT_URL)
        else:raise Hold("provider_endpoint_invalid")
        if url not in endpoints:raise Hold("provider_endpoint_invalid")
        if self.settings.transport==GOV_TRANSPORT and url!=ACCOUNT_URL and not self._government_verified:
            raise Hold("provider_account_mismatch")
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
        if self.settings.transport==GOV_TRANSPORT:
            self._government_verified=False
            self._government_listed.clear()
            self._government_total=None
            self._government_next_offset=0
            self._government_complete=False
        data=self._get(ACCOUNT_URL)
        # Current official docs list oa_id, while example spells it oaid.
        candidates=[_numeric_uid(data[k]) for k in ("oa_id","oaid") if k in data]
        if not candidates or any(v!=self.settings.oa_id for v in candidates) or data.get("is_verified") is not True:
            raise Hold("provider_account_mismatch")
        if self.settings.transport==GOV_TRANSPORT:
            if type(data.get("oa_type")) is not int or data["oa_type"]!=4:
                raise Hold("provider_account_mismatch")
            self._government_verified=True

    def _require_government_list(self):
        if not self._government_verified:raise Hold("provider_account_mismatch")
        if not self._government_complete:raise Hold("unstable_listing")

    def positive_uids(self):
        if self.settings.transport!=GOV_TRANSPORT:return None
        self._require_government_list()
        return tuple(sorted(self._government_listed))

    def page(self,offset):
        if type(offset) is not int or not 0<=offset<=MAX_OFFSET:
            raise Hold("provider_window_cap")
        if self.settings.transport==GOV_TRANSPORT:
            if not self._government_verified:raise Hold("provider_account_mismatch")
            if self._government_complete or offset!=self._government_next_offset:raise Hold("unstable_listing")
            try:
                ids,total=parse_government_list(self._get(GOV_LIST_URL,{"offset":offset,"count":COUNT}),offset)
                end=offset+len(ids)
                if total>LIMIT:raise Hold("provider_window_cap")
                if ((self._government_total is not None and total!=self._government_total)
                        or self._government_listed.intersection(ids)
                        or (end<total and len(ids)!=COUNT)
                        or (end>=total and len(self._government_listed)+len(ids)!=total)):
                    raise Hold("unstable_listing")
            except Hold:
                # Do not reuse a partial list after an invalid/failed page.
                self._government_verified=False
                self._government_listed.clear()
                self._government_complete=False
                raise
            self._government_listed.update(ids)
            self._government_total=total
            self._government_next_offset=end
            self._government_complete=end==total
            return ids,total
        return parse_list(self._get(LIST_URL,{"offset":offset,"count":COUNT,"is_follower":True}),offset)

    def detail(self,uid):
        if not _uid(uid):raise Hold("invalid_follower_identity")
        if self.settings.transport==GOV_TRANSPORT:
            self._require_government_list()
            if uid not in self._government_listed:raise Hold("invalid_follower_identity")
            return parse_government_detail(self._get(GOV_DETAIL_URL,{"user_id":uid}),uid)
        return parse_detail(self._get(DETAIL_URL,{"user_id":uid}),uid)

    def membership(self,uid):
        if not _uid(uid):raise Hold("invalid_follower_identity")
        if self.settings.transport==GOV_TRANSPORT:
            # Missing from the current positive list has no meaning about
            # unfollow. No detail call and no replacement proof for absence.
            self._require_government_list()
            if uid not in self._government_listed:return None
            detail=self.detail(uid)
            return {"oa_uid":uid,"app_uid":detail["app_uid"],"is_follower":True}
        data=self._get(DETAIL_URL,{"user_id":uid})
        if not isinstance(data,dict) or _uid(data.get("user_id"))!=uid or type(data.get("user_is_follower")) is not bool:
            raise Hold("invalid_detail_response")
        return {"oa_uid":uid,"app_uid":_uid(data.get("user_id_by_app")),"is_follower":data["user_is_follower"]}
