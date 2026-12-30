"""Offline source contract for production Dashboard: fake cache, provider and DB only."""
import ast
import pytz
import hashlib
import hmac
import importlib.util
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch
from test_vptutq_release import functions

ROOT = Path(__file__).resolve().parents[1] / "food_order_app"
NOW = datetime(2026, 12, 24, 14)
ORIGIN = "https://vptutq.example.test"
STATE = "lunch-dashboard." + "A" * 43
NONCE = "N" * 43
TOKEN = "T" * 43
CSRF = "C" * 43
CODE = "synthetic-code"

def sha(s):return hashlib.sha256(s.encode()).hexdigest()
def deny(message, cls):raise cls(message)
class MultiDict:
    """Independent duplicate-preserving boundary fake; actual Werkzeug test follows live QA."""
    def __init__(self,data=()):
        self.pairs=list(data.items()) if isinstance(data,dict) else list(data)
    def __iter__(self):return iter(dict(self.pairs))
    def __bool__(self):return bool(self.pairs)
    def getlist(self,name):return [v for k,v in self.pairs if k==name]
    def get(self,name,default=None):return next((v for k,v in self.pairs if k==name),default)
    def add(self,key,value):self.pairs.append((key,value))
    def to_dict(self,flat=True):
        return {k:self.get(k) if flat else self.getlist(k) for k in self}

def redirect_stub(path,code=302):return NS(location=path,status_code=code)

def load_module(name, file, modules):
    spec = importlib.util.spec_from_file_location(name, ROOT / file)
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {**modules, name:mod}):
        spec.loader.exec_module(mod)
    return mod

class Cache:
    """Independent, lock-protected fake Redis. Never connects externally."""
    def __init__(self):
        self.data={};self.counts={};self.lock=threading.Lock();self.ticks=0;self.calls=[]
    def make_key(self, k):return ("dbqa|" + k).encode()
    def eval(self, script, keys, key, ttl):
        self.calls.append(("eval",key,ttl))
        with self.lock:
            n=self.counts.get(key,0)+1;self.counts[key]=n;return n
    def set(self,key,val,*,nx,ex):
        self.calls.append(("set",key,val,nx,ex))
        with self.lock:
            if key in self.data:return None
            self.data[key]=(val,self.ticks+ex);return True
    def execute_command(self,cmd,key):
        self.calls.append((cmd,key))
        assert cmd=="GETDEL"
        with self.lock:
            data=self.data.pop(key,None)
            return data[0] if data and self.ticks < data[1] else None

class DashboardTests(TestCase):
    def setUp(self):
        self.cache=Cache()
        self.cookies=Mock()
        self.request=NS(method="GET",scheme="https",host="vptutq.example.test",remote_addr="192.0.2.1",
                        args=MultiDict(),form=MultiDict(),cookies=MultiDict(),headers={},
                        path="/api/method/food_order_app.dashboard.start_dashboard",
                        mimetype="application/x-www-form-urlencoded",content_length=150)
        self.frappe=NS(local=NS(request=self.request,cookie_manager=self.cookies),flags=NS(),
                       PermissionError=PermissionError,throw=deny,db=Mock(),cache=lambda:self.cache,
                       conf={"vptutq_payments_enabled":True,"vptutq_bank_name":"Synthetic",
                             "vptutq_bank_account":"synthetic","vptutq_bank_holder":"synthetic"},
                       sessions=NS(get_csrf_token=lambda:"framework-csrf"),whitelist=lambda **k:lambda f:f)
        self.user=NS(name="map-a",zalo_id="synthetic-a",real_name="Người kiểm thử",full_name="Synthetic",
                     roles="User",is_active=1,oa_follower=0)
        self.profile=Mock(return_value=self.user)
        target=functions("conference/access.py",{"target"},{
            "urlencode":__import__("urllib.parse",fromlist=["urlencode"]).urlencode,
            "MANAGEMENT_VIEWS":("create","service","agency","daily"),
            "VOTE_PATH":"/xac-nhan-com-hoi-nghi","MANAGE_PATH":"/com-hoi-nghi"})["target"]
        # Execute actual role semantics against the synthetic legacy native
        # follower eligibility; secure OA proof SQL is tested separately.
        role=functions("conference/access.py",{"role"},{"MANAGER_ROLES":{"Admin","Quản trị bếp"},
            "eligible":lambda u:bool(u and u.zalo_id and (u.is_active or u.oa_follower))})["role"]
        self.access=NS(MAP="Zalo User Map",profile=self.profile,name_of=lambda u:u.real_name,greeting_name_of=lambda u:u.real_name,no_store=Mock(),target=target,role=role)
        self.vote=NS(TOKEN_COOKIE="lunch_vote_auth",CSRF_COOKIE="lunch_vote_csrf",
                     is_vote_oauth_origin=lambda origin: self.request.host=="vptutq.example.test",
                     _current_session_row=Mock(return_value=None),_new_vote_session=Mock())
        self.strict=Mock(return_value=True);self.origin=Mock(return_value=ORIGIN)
        self.requests=NS(post=Mock(),get=Mock())
        base_mod={
            "requests":self.requests,"werkzeug.utils":NS(redirect=redirect_stub),
            "frappe":self.frappe,"frappe.utils":NS(now_datetime=lambda:NOW,get_datetime=lambda x:x,get_system_timezone=lambda:"Asia/Ho_Chi_Minh"),
            "food_order_app.conference.access":self.access,"food_order_app.lunch_extensions.vote_auth":self.vote,
            "food_order_app.release_policy":NS(production_origin=self.origin,strict_web_enabled=self.strict),
        }
        self.auth=load_module("offline_dashboard_auth","dashboard_auth.py",base_mod)
        self.auth._config=Mock(return_value=("synthetic-app","synthetic-secret","/api/method/food_order_app.api.zalo_callback"))
        self.api=NS(_daily_vote_window=functions("api.py",{"_daily_vote_window"},{"get_datetime":lambda x:x})["_daily_vote_window"])
        conf=functions("conference/api.py",{"_state"},{"now_datetime":lambda:NOW,"get_datetime":lambda x:x,
             "OPEN":"Đang lấy ý kiến","EXPIRED":"Hết hạn lấy ý kiến","SCHEDULED":"Chưa đến giờ đăng ký"})
        self.conf=NS(DRAFT="Bản nháp",_state=conf["_state"])
        self.ext=Mock(return_value=True)
        self.dashboard=load_module("offline_dashboard","dashboard.py",{
            **base_mod,"food_order_app.api":self.api,"food_order_app.dashboard_auth":self.auth,
            "food_order_app.conference.api":self.conf,
            "food_order_app.lunch_extensions.feature_flags":NS(lunch_extensions_enabled=self.ext)})
        self.row=NS(name="dashboard",provider=self.auth.PROVIDER,lunch_session=None,zalo_user="map-a",
                    status="Authenticated",csrf_hash=sha(CSRF),vote_expires_at=NOW+timedelta(hours=1))
        self.principal=self.auth.DashboardPrincipal(self.row,self.user)
    def stored(self,nonce=NONCE):
        key=self.auth._state_key(self.cache,ORIGIN,STATE,nonce)
        self.cache.set(key,b"v1",nx=True,ex=600)
        self.request.cookies=MultiDict({self.auth.OAUTH_COOKIE:nonce})
        self.request.args=MultiDict({"state":STATE,"code":CODE})
        self.request.path="/api/method/food_order_app.api.zalo_callback"
        return key
    def signed(self):
        self.request.cookies=MultiDict({self.auth.TOKEN_COOKIE:TOKEN,self.auth.CSRF_COOKIE:CSRF})
        self.frappe.db.sql.side_effect=lambda q,args,**kw: [("map-a",)] if "SELECT zalo_user" in q else [self.row]
    def form(self,target,**extra):
        self.request.method="POST";self.request.args=MultiDict()
        self.request.path="/api/method/food_order_app.dashboard.enter"
        self.request.headers={"Origin":ORIGIN,"Sec-Fetch-Site":"same-origin"}
        self.request.form=MultiDict(dict(target=target,csrf_token="framework-csrf",dashboard_csrf=CSRF,**extra))
    def test_start_sets_site_rate_and_opaque_cookie_state_only(self):
        response=self.auth.start()
        self.assertEqual(response.status_code,302)
        self.assertTrue(response.location.startswith("https://oauth.zaloapp.com/v4/permission?"))
        self.assertEqual(len(self.cache.data),1)
        key,val=next(iter(self.cache.data.items()))
        self.assertTrue(key.startswith(b"dbqa|vptutq:dashboard:oauth:v1:"))
        self.assertEqual(val,(b"v1",600))
        call=self.cookies.set_cookie.call_args
        self.assertEqual(call.args[0],self.auth.OAUTH_COOKIE)
        self.assertEqual(call.kwargs,dict(secure=True,httponly=True,samesite="Lax",max_age=600))
        self.assertNotIn(call.args[1],response.location)
        self.assertNotIn(call.args[1].encode(),key)
        self.assertFalse(self.vote._new_vote_session.called)
    def test_valid_dashboard_start_idempotent_no_reauth_or_extension(self):
        self.signed()
        expiry=self.row.vote_expires_at
        self.auth._config.reset_mock()
        for _ in range(2):
            response=self.auth.start()
            self.assertEqual((response.status_code,response.location),(303,"/trang-chu"))
        self.assertEqual(self.row.vote_expires_at,expiry)
        self.auth._config.assert_not_called()
        self.cookies.set_cookie.assert_not_called()
        self.cookies.delete_cookie.assert_not_called()
        self.vote._new_vote_session.assert_not_called()
        self.assertFalse(self.cache.data)
    def test_expired_or_revoked_dashboard_start_new_oauth_only(self):
        for field,bad in (("vote_expires_at",NOW),("status","Revoked")):
            self.signed()
            with patch.object(self.row,field,bad):
                self.assertEqual(self.auth.start().status_code,302)
        self.assertEqual(len(self.cache.data),2)
    def test_dashboard_browser_fixed_window_current_identity(self):
        self.signed();self.row.vote_expires_at=NOW+timedelta(days=7)
        for time in (NOW,NOW+timedelta(days=1),NOW+timedelta(days=6,hours=23)):
            with patch.object(self.auth,"now_datetime",return_value=time):
                self.assertEqual(self.auth.current().user.name,"map-a")
                self.assertEqual(self.auth.start().location,"/trang-chu")
        self.assertEqual(self.row.vote_expires_at,NOW+timedelta(days=7))
        self.cookies.set_cookie.assert_not_called()
        with patch.object(self.auth,"now_datetime",return_value=NOW+timedelta(days=7)):
            self.assertIsNone(self.auth.current())
    def test_auto_home_hint_requires_actual_verified_identity_and_consumes_state(self):
        from food_order_app import vptutq_events
        from food_order_app.vptutq_events import domain
        from urllib.parse import urlsplit,parse_qs
        app="1234567890123456"
        self.user.zalo_id=app
        links=load_module("food_order_app.dashboard_deeplink","dashboard_deeplink.py",{
            "frappe":self.frappe,"food_order_app.conference.access":self.access,
            "food_order_app.vptutq_events.domain":domain})
        self.request.path="/trang-chu";self.request.args=MultiDict({"zalo_id":app})
        self.request.headers={"Sec-Fetch-Site":"cross-site","Sec-Fetch-Mode":"navigate","Sec-Fetch-Dest":"document"}
        import food_order_app
        with patch.dict(sys.modules,{"food_order_app.dashboard_deeplink":links}),patch.object(food_order_app,"dashboard_deeplink",links,create=True):
            self.signed()
            r=self.auth.deep_entry("home")
            self.assertEqual((r.status_code,r.location),(303,"/trang-chu"))
            self.assertFalse(self.cache.data);self.cookies.delete_cookie.assert_not_called()
            self.request.args=MultiDict({"zalo_id":"1234567890123457"})
            with self.assertRaises(PermissionError):self.auth.deep_entry("home")
            self.cookies.delete_cookie.assert_not_called()
            self.request.cookies=MultiDict();self.request.args=MultiDict({"zalo_id":app})
            r=self.auth.deep_entry("home")
            self.assertEqual(r.status_code,302)
            self.assertNotIn(app,r.location)
            state=parse_qs(urlsplit(r.location).query)["state"][0]
            nonce=self.cookies.set_cookie.call_args.args[1]
            entry=next(iter(self.cache.data.values()))[0]
            self.assertTrue(entry.startswith(b"v2:"));self.assertNotIn(app.encode(),entry)
            self.request.path="/api/method/food_order_app.api.zalo_callback"
            self.request.args=MultiDict({"state":state,"code":CODE});self.request.cookies=MultiDict({self.auth.OAUTH_COOKIE:nonce})
            self.frappe.db.get_value.return_value="map-a"
            self.vote._new_vote_session.return_value=(self.row,TOKEN,CSRF)
            with patch.object(self.auth,"_verified_zalo_profile",return_value=app) as exchange:
                r=self.auth.callback(CODE,state)
                self.assertEqual((r.status_code,r.location),(303,"/trang-chu"))
                replay=self.auth.callback(CODE,state)
                self.assertEqual(replay.location,"/trang-chu?access=retry")
                exchange.assert_called_once()
            self.vote._new_vote_session.assert_called_once()
    def test_auto_hint_mismatch_after_oauth_cannot_create_session(self):
        from food_order_app.vptutq_events import domain
        from urllib.parse import urlsplit,parse_qs
        import food_order_app
        links=load_module("food_order_app.dashboard_deeplink","dashboard_deeplink.py",{
            "frappe":self.frappe,"food_order_app.conference.access":self.access,
            "food_order_app.vptutq_events.domain":domain})
        app="1234567890123456";other="1234567890123457"
        self.user.zalo_id=other
        self.request.path="/trang-chu";self.request.args=MultiDict({"zalo_id":app})
        with patch.dict(sys.modules,{"food_order_app.dashboard_deeplink":links}),patch.object(food_order_app,"dashboard_deeplink",links,create=True):
            r=self.auth.deep_entry("home")
            state=parse_qs(urlsplit(r.location).query)["state"][0]
            nonce=self.cookies.set_cookie.call_args.args[1]
            self.request.path="/api/method/food_order_app.api.zalo_callback"
            self.request.args=MultiDict({"state":state,"code":CODE});self.request.cookies=MultiDict({self.auth.OAUTH_COOKIE:nonce})
            self.frappe.db.get_value.return_value="map-a"
            with patch.object(self.auth,"_verified_zalo_profile",return_value=other):
                r=self.auth.callback(CODE,state)
            self.assertEqual(r.location,"/trang-chu?access=retry")
            self.vote._new_vote_session.assert_not_called()
    def test_start_no_unknown_query_noncanonical_nonhttps_or_no_provider(self):
        for bad in (MultiDict({"session":"bad"}),MultiDict({"next":"//external.example"})):
            self.request.args=bad
            with self.assertRaises(PermissionError):self.auth.start()
        self.request.args=MultiDict()
        for bad in ("http",None):
            self.request.scheme=bad
            with self.assertRaises(PermissionError):self.auth.start()
        self.request.scheme="https"
        self.request.path="/api/v1/method/food_order_app.dashboard.start_dashboard"
        with self.assertRaises(PermissionError):self.auth.start()
        self.request.path="/api/method/food_order_app.dashboard.start_dashboard"
        for bad_headers in ({"Sec-Fetch-Site":"cross-site"},{"Origin":"https://foreign.example"}):
            self.request.headers=bad_headers
            with self.assertRaises(PermissionError):self.auth.start()
        self.request.headers={};self.request.host="external.example"
        with self.assertRaises(PermissionError):self.auth.start()
        self.request.host="vptutq.example.test";self.auth._config.return_value=None
        with self.assertRaises(PermissionError):self.auth.start()
        self.assertFalse(self.cache.data)
    def test_rate_repeated_login_bounded_and_cache_errors_fail_closed(self):
        with patch.object(self.auth,"RATE_PER_SITE",2):
            self.assertEqual(self.auth.start().status_code,302)
            self.assertEqual(self.auth.start().status_code,302)
            denied=self.auth.start()
            self.assertEqual(denied.status_code,303)
            self.assertEqual(denied.location,"/trang-chu?access=retry")
            self.assertEqual(len(self.cache.data),2)
        with patch.object(self.cache,"eval",side_effect=RuntimeError("secret")):
            self.assertEqual(self.auth.start().location,"/trang-chu?access=retry")
        self.assertEqual(len(self.cache.data),2)
    def test_key_binds_origin_nonce_and_purpose(self):
        one=self.auth._state_key(self.cache,ORIGIN,STATE,NONCE)
        for origin,state,nonce in (("https://foreign.example",STATE,NONCE),(ORIGIN,STATE+"a",NONCE),(ORIGIN,STATE,"B"*43)):
            self.assertNotEqual(one,self.auth._state_key(self.cache,origin,state,nonce))
    def test_wrong_nonce_does_not_burn_correct_state(self):
        key=self.stored();self.request.cookies=MultiDict({self.auth.OAUTH_COOKIE:"B"*43})
        self.assertFalse(self.auth._consume_state(self.request,ORIGIN,STATE,CODE))
        self.assertIn(key,self.cache.data)
        self.cookies.delete_cookie.assert_not_called()
        self.request.cookies=MultiDict({self.auth.OAUTH_COOKIE:NONCE})
        self.assertTrue(self.auth._consume_state(self.request,ORIGIN,STATE,CODE))
        self.assertNotIn(key,self.cache.data)
    def test_one_use_concurrent_consume_and_replay(self):
        self.stored()
        with ThreadPoolExecutor(max_workers=8) as pool:
            results=list(pool.map(lambda _:self.auth._consume_state(self.request,ORIGIN,STATE,CODE),range(8)))
        self.assertEqual(results.count(True),1)
        self.cookies.delete_cookie.assert_called_once_with(self.auth.OAUTH_COOKIE)
        self.assertFalse(self.auth._consume_state(self.request,ORIGIN,STATE,CODE))
    def test_expired_malformed_duplicates_unsupported_and_replay(self):
        key=self.stored()
        for state,code in ((STATE+"A",CODE),("lunch-vote."+STATE,CODE),(STATE," ")):
            self.assertFalse(self.auth._consume_state(self.request,ORIGIN,state,code))
        self.request.args=MultiDict([("state",STATE),("state",STATE),("code",CODE)])
        self.assertFalse(self.auth._consume_state(self.request,ORIGIN,STATE,CODE))
        self.request.args=MultiDict({"state":STATE,"code":CODE})
        with patch.object(self.cache,"execute_command",side_effect=RuntimeError("unsupported")):
            self.assertFalse(self.auth._consume_state(self.request,ORIGIN,STATE,CODE))
        self.assertIn(key,self.cache.data)
        self.cache.ticks=600
        self.assertFalse(self.auth._consume_state(self.request,ORIGIN,STATE,CODE))
        self.cookies.delete_cookie.assert_not_called()
    def test_callback_rejects_origin_method_and_failed_exchange_consumes(self):
        self.stored()
        with patch.object(self.auth,"_verified_zalo_profile",side_effect=RuntimeError("provider-secret")) as exchange,patch.object(self.auth,"_issue_dashboard") as issue:
            self.request.method="POST"
            self.assertEqual(self.auth.callback(CODE,STATE).location,"/trang-chu?access=retry")
            self.request.method="GET";self.request.host="other.example"
            self.assertEqual(self.auth.callback(CODE,STATE).location,"/trang-chu?access=retry")
            exchange.assert_not_called()
            self.request.host="vptutq.example.test"
            self.request.path="/api/v1/method/food_order_app.api.zalo_callback"
            self.assertEqual(self.auth.callback(CODE,STATE).location,"/trang-chu?access=retry")
            exchange.assert_not_called()
            self.request.path="/api/method/food_order_app.api.zalo_callback"
            self.assertEqual(self.auth.callback(CODE,STATE).location,"/trang-chu?access=retry")
            self.assertEqual(self.auth.callback(CODE,STATE).location,"/trang-chu?access=retry")
            exchange.assert_called_once();issue.assert_not_called()
    def test_provider_http_redirect_never_followed_or_used(self):
        response=NS(status_code=302,raise_for_status=lambda:None,json=Mock(return_value={"access_token":"fake"}))
        with patch.object(self.auth.requests,"post",return_value=response) as post,patch.object(self.auth.requests,"get") as get:
            self.assertIsNone(self.auth._verified_zalo_profile(self.auth._config(),CODE))
            self.assertFalse(post.call_args.kwargs["allow_redirects"])
            get.assert_not_called();response.json.assert_not_called()
    def test_issued_dashboard_same_locked_map_and_no_provisioning(self):
        self.frappe.db.get_value.return_value="map-a"
        self.vote._new_vote_session.return_value=(self.row,TOKEN,CSRF)
        self.assertTrue(self.auth._issue_dashboard(self.request,self.user.zalo_id))
        self.profile.assert_called_with("map-a",lock=True)
        self.vote._new_vote_session.assert_called_once_with(None,"map-a",provider=self.auth.PROVIDER,
            conference=True,verified_external_id="synthetic-a")
        self.frappe.db.commit.assert_called_once()
        self.assertEqual([c.args[0] for c in self.cookies.set_cookie.call_args_list],
                         [self.auth.TOKEN_COOKIE,self.auth.CSRF_COOKIE])
        expected_utc=(self.row.vote_expires_at-timedelta(hours=7)).replace(tzinfo=timezone.utc)
        for i,c in enumerate(self.cookies.set_cookie.call_args_list):
            self.assertEqual(c.kwargs["expires"],expected_utc)
            self.assertEqual(c.kwargs["max_age"],3600)
            self.assertTrue(c.kwargs["secure"])
            self.assertEqual(c.kwargs["samesite"],"Lax")
            self.assertEqual(c.kwargs["httponly"],i==0)
            self.assertNotIn("domain",c.kwargs)
        self.assertFalse(self.auth._issue_dashboard(self.request,"different-user"))
        self.assertEqual(self.vote._new_vote_session.call_count,1)
    def test_logout_exact_current_browser_grants_only_and_switch_reauth(self):
        self.signed()
        self.request.method="POST"
        self.request.path="/api/method/food_order_app.dashboard.logout"
        self.request.headers={"Origin":ORIGIN,"Sec-Fetch-Site":"same-origin"}
        self.request.form=MultiDict({"dashboard_csrf":CSRF,"csrf_token":"framework-csrf"})
        own_token="V"*43;foreign_token="P"*43
        self.request.cookies.add(self.vote.TOKEN_COOKIE,own_token)
        self.request.cookies.add("lunch_payment_token",foreign_token)
        own=NS(name="own-leaf",zalo_user="map-a",provider="Zalo OAuth callback",vote_expires_at=NOW+timedelta(hours=1))
        foreign=NS(name="foreign-leaf",zalo_user="map-b",provider="Zalo payment OAuth callback",vote_expires_at=NOW+timedelta(hours=1))
        self.vote._current_session_row.side_effect=lambda payment=False,**kw:foreign if payment else own
        response=self.dashboard.logout()
        self.assertEqual((response.status_code,response.location),(303,"/trang-chu"))
        updates=[c.args for c in self.frappe.db.sql.call_args_list if "UPDATE" in c.args[0] and "SET status='Revoked'" in c.args[0]]
        self.assertEqual([a[1] for a in updates],[
            ("dashboard","map-a",sha(TOKEN),self.auth.PROVIDER),
            ("own-leaf","map-a",sha(own_token),"Zalo OAuth callback")])
        self.frappe.db.commit.assert_called_once()
        self.assertIn("lunch_payment_token",self.cookies.delete_cookie.call_args.args[0])
        self.assertIn(self.auth.OAUTH_COOKIE,self.cookies.delete_cookie.call_args.args[0])
        # Browser deletion then explicit login can choose another Zalo account.
        self.request.cookies=MultiDict();self.request.method="GET";self.request.form=MultiDict()
        self.request.path="/api/method/food_order_app.dashboard.start_dashboard";self.request.headers={}
        self.assertEqual(self.auth.start().status_code,302)
    def test_logout_rejects_forged_origin_csrf_args_duplicate_and_raw_identity(self):
        self.signed();self.request.method="POST";self.request.path="/api/method/food_order_app.dashboard.logout"
        self.request.headers={"Origin":ORIGIN,"Sec-Fetch-Site":"same-origin"}
        base={"dashboard_csrf":CSRF,"csrf_token":"framework-csrf"}
        for form in ({"dashboard_csrf":"X"*43,"csrf_token":"framework-csrf"},
                     {**base,"zalo_id":"foreign"},{**base,"next":"//evil.example"},{"dashboard_csrf":CSRF}):
            self.request.form=MultiDict(form)
            with self.assertRaises(PermissionError):self.dashboard.logout()
        self.request.form=MultiDict(base);self.request.form.add("dashboard_csrf",CSRF)
        with self.assertRaises(PermissionError):self.dashboard.logout()
        self.request.form=MultiDict(base);self.request.args=MultiDict({"owner":"foreign"})
        with self.assertRaises(PermissionError):self.dashboard.logout()
        self.request.args=MultiDict();self.request.headers={"Origin":"https://evil.example"}
        with self.assertRaises(PermissionError):self.dashboard.logout()
        self.frappe.db.commit.assert_not_called()
        self.assertFalse(any("SET status='Revoked'" in c.args[0] for c in self.frappe.db.sql.call_args_list))
    def test_current_provider_expiry_and_status_and_missing_map(self):
        self.signed()
        self.assertEqual(self.auth.current().user.name,"map-a")
        for field,value in (("provider","Zalo OAuth callback"),("provider","Zalo payment OAuth callback"),
                            ("provider","VPTUTQ presentation:aaaaaaaaaaaaaaaa"),("provider",None),
                            ("lunch_session","s1"),("status","Revoked"),("vote_expires_at",NOW)):
            with patch.object(self.row,field,value):self.assertIsNone(self.auth.current())
        self.profile.return_value=None
        self.assertIsNone(self.auth.current())
    def test_fresh_map_lock_and_stale_identity_deny(self):
        self.signed();self.form("payment")
        p=self.auth.require_post(CSRF)
        self.assertEqual(p.user.name,"map-a")
        self.profile.assert_called_with("map-a",lock=True)
        queries=self.frappe.db.sql.call_args_list
        self.assertIn("provider=%s",queries[0].args[0]);self.assertIn("FOR UPDATE",queries[1].args[0])
        self.assertEqual(queries[1].args[1],(sha(TOKEN),self.auth.PROVIDER,"map-a"))
        self.row.zalo_user="map-b"
        with self.assertRaises(PermissionError):self.auth.require_post(CSRF)
    def test_csrf_origin_cookie_expiry_and_missing_noncanonical(self):
        self.signed();self.form("payment")
        for headers in ({"Origin":"https://sibling.example","Sec-Fetch-Site":"same-site"},{},
                        {"Origin":ORIGIN,"Sec-Fetch-Site":"cross-site"}):
            self.request.headers=headers
            with self.assertRaises(PermissionError):self.auth.require_post(CSRF)
        self.request.headers={"Origin":ORIGIN,"Sec-Fetch-Site":"same-origin"}
        for csrf in ("", "X"*43,None):
            with self.assertRaises(PermissionError):self.auth.require_post(csrf)
        self.request.cookies=MultiDict([(self.auth.TOKEN_COOKIE,TOKEN),(self.auth.CSRF_COOKIE,CSRF),(self.auth.CSRF_COOKIE,CSRF)])
        with self.assertRaises(PermissionError):self.auth.require_post(CSRF)
    def test_foreign_direct_leaf_cookie_cannot_keep_old_dashboard_owner(self):
        self.signed();self.request.cookies.add(self.vote.TOKEN_COOKIE,"different")
        self.vote._current_session_row.return_value=NS(zalo_user="map-b",vote_expires_at=NOW+timedelta(hours=1))
        self.assertIsNone(self.auth.current())
        self.cookies.delete_cookie.assert_called_with([self.auth.TOKEN_COOKIE,self.auth.CSRF_COOKIE])
    def test_duplicate_legacy_cookies_deny_current_and_cleared_at_fresh_login(self):
        for name in (self.vote.TOKEN_COOKIE,self.vote.CSRF_COOKIE,"lunch_payment_token","lunch_payment_csrf"):
            self.signed()
            self.request.cookies.add(name,"first");self.request.cookies.add(name,"second")
            self.assertIsNone(self.auth.current())
            self.vote._current_session_row.assert_not_called()
            self.cookies.reset_mock()
            self.auth._clear_foreign_leaf(self.request,self.user)
            pair=([self.vote.TOKEN_COOKIE,self.vote.CSRF_COOKIE] if name.startswith("lunch_vote_")
                  else ["lunch_payment_token","lunch_payment_csrf"])
            self.cookies.delete_cookie.assert_called_with(pair)
    def test_child_provider_and_session_and_parent_expiry(self):
        self.vote._new_vote_session.return_value=(self.row,TOKEN,CSRF)
        for scope,session,provider,cookie in (("daily","S1","Zalo OAuth callback",self.vote.TOKEN_COOKIE),
              ("payment",None,"Zalo payment OAuth callback","lunch_payment_token"),
              ("conference",None,"Zalo OAuth callback",self.vote.TOKEN_COOKIE)):
            self.auth.issue_child(self.principal,scope,session)
            self.vote._new_vote_session.assert_called_with(session,"map-a",provider=provider,conference=scope!="daily",
                verified_external_id=self.user.zalo_id,expires_at=self.row.vote_expires_at)
            self.assertEqual(self.cookies.set_cookie.call_args_list[-2].args[0],cookie)
            self.assertEqual(self.cookies.set_cookie.call_args_list[-2].kwargs["max_age"],3600)
        for scope,s in (("dashboard",None),("daily",None),("payment","arbitrary")):
            with self.assertRaises(PermissionError):self.auth.issue_child(self.principal,scope,s)
        self.assertEqual(self.vote._new_vote_session.call_count,3)
    def test_capability_matrix_and_payment_availability(self):
        for role,active,oa,expected in (("User",1,0,(True,True,False,False,False,True)),
              ("Quản trị bếp",1,0,(True,True,True,False,True,True)),
              ("Admin",1,0,(True,True,True,True,True,True)),
              ("Admin",0,1,(False,False,True,True,False,True)),
              ("Quản trị bếp",0,1,(False,False,True,False,False,True)),
              ("Admin",0,0,(False,False,False,False,False,False)),
              ("User",0,0,(False,False,False,False,False,False)),
              (None,1,0,(True,True,False,False,False,True)),
              ("",1,0,(True,True,False,False,False,True)),
              ("  ",1,0,(True,True,False,False,False,True)),
              ("System Manager",1,0,(False,False,False,False,False,False)),
              ("Unknown",1,1,(False,False,False,False,False,False))):
            self.user.roles=role;self.user.is_active=active;self.user.oa_follower=oa
            actual=self.dashboard._capabilities(self.user)
            self.assertEqual(tuple(actual[k] for k in ("can_daily","can_payment","can_manage","can_office","can_stats","can_invites")),expected)
        self.assertTrue(self.dashboard._finance_available())
        self.frappe.conf["vptutq_payments_enabled"]=False
        self.assertFalse(self.dashboard._finance_available())
    def test_selected_session_uses_actual_legacy_latest_and_status(self):
        self.frappe.db.get_value.return_value=NS(name="S-actual",session_name="Cơm trưa",date=NOW.date(),
                  start_date=NOW-timedelta(hours=1),end_date=NOW-timedelta(minutes=1),status="Open")
        self.assertEqual(self.dashboard._session(),dict(name="S-actual",title="Cơm trưa",date=str(NOW.date()),status="Đã hết hạn"))
        self.assertEqual(self.frappe.db.get_value.call_args.kwargs["order_by"],"creation desc")
    def test_latest_draft_not_public_and_direct_forged_target_denied(self):
        self.frappe.db.get_value.return_value=NS(name="DRAFT-private",session_name="private draft",status="Draft")
        self.user.roles="Admin"
        self.assertIsNone(self.dashboard._session())
        self.frappe.db.get_value.assert_called_once()
        for target in ("daily","statistics"):
            with self.assertRaises(PermissionError):
                self.dashboard._destination(self.principal,{"target":target,"session_id":"DRAFT-private"})
    def test_invites_query_own_only_not_draft_and_actual_effective_status(self):
        self.frappe.db.sql.side_effect=[[(1,)],[NS(name="C1",conference_name="Họp",status="Đang lấy ý kiến",
                                           registration_starts_on=NOW-timedelta(hours=1),deadline=NOW-timedelta(seconds=1),
                                           starts_on=NOW+timedelta(hours=1),ends_on=NOW+timedelta(hours=2))]]
        result=self.dashboard._invites(self.user,search="_%");item=result["items"][0]
        self.assertEqual((result["total_records"],result["total_pages"]),(1,1))
        self.assertEqual(item["status"],"Hết hạn lấy ý kiến")
        self.assertEqual(item["starts_on"],str(NOW+timedelta(hours=1)))
        self.assertEqual(item["ends_on"],str(NOW+timedelta(hours=2)))
        q,args=self.frappe.db.sql.call_args.args
        self.assertIn("i.zalo_user=%s",q);self.assertIn("c.status<>%s",q)
        self.assertEqual(args,("Bản nháp","map-a","%!_!%%",20,0))
        count_sql,count_args=self.frappe.db.sql.call_args_list[0].args
        self.assertIn(q.removesuffix(" LIMIT %s OFFSET %s"),count_sql);self.assertEqual(count_args,args[:-2])
    def test_menu_guest_no_queries_and_signed_inactive_no_business(self):
        self.assertFalse(self.dashboard.page_context()["authenticated"])
        self.frappe.db.sql.assert_not_called();self.frappe.db.get_value.assert_not_called()
        self.signed();self.user.is_active=0;self.user.oa_follower=0
        ctx=self.dashboard.page_context()
        self.assertTrue(ctx["authenticated"])
        self.assertFalse(any(ctx[k] for k in ("can_daily","can_payment","can_manage","can_office","can_stats")))
        self.assertEqual(ctx["invites"],[])
        self.assertIsNone(ctx["session"])
        self.assertEqual(ctx["person"],"Người kiểm thử")
    def test_home_restores_daily_wallet_only_for_eligible_active_business_roles(self):
        self.signed()
        actual_session={"name":"S-current","title":"Cơm trưa","date":str(NOW.date()),"status":"Đang mở"}
        for role,active,oa,manager in (("User",1,1,False),("Admin",1,1,True),
                ("Quản trị bếp",1,1,True),("User",0,1,False),("User",0,0,False),
                ("Admin",0,1,True),("Quản trị bếp",0,1,True),("Unknown",1,1,False)):
            with self.subTest(role=role,active=active,oa=oa):
                self.user.roles=role;self.user.is_active=active;self.user.oa_follower=oa
                eligible=bool(active and role in ("User","Admin","Quản trị bếp"))
                with patch.object(self.dashboard,"_invites",return_value={"items":[],"page":1,"page_size":20,"total_records":0,"total_pages":1,"has_next":False}), \
                     patch.object(self.dashboard,"_session",return_value=actual_session) as session, \
                     patch.object(self.dashboard,"_finance_available",return_value=True) as finance:
                    model=self.dashboard.page_context()
                    self.assertEqual(model["session"],actual_session if eligible else None)
                    self.assertIs(model["finance_available"],eligible)
                    self.assertIs(model["can_daily"],eligible)
                    self.assertIs(model["can_payment"],eligible)
                    self.assertIs(model["can_manage"],manager)
                    self.assertEqual(session.call_count,int(eligible))
                    self.assertEqual(finance.call_count,int(eligible))

    def test_home_payment_history_entry_preserves_disabled_finance_status(self):
        self.signed();self.user.roles="User";self.user.is_active=1
        with patch.object(self.dashboard,"_invites",return_value={"items":[],"page":1,"page_size":20,"total_records":0,"total_pages":1,"has_next":False}), \
             patch.object(self.dashboard,"_session",return_value=None), \
             patch.object(self.dashboard,"_finance_available",return_value=False):
            model=self.dashboard.page_context()
            self.assertIsNone(model["session"])
            self.assertTrue(model["can_payment"])
            self.assertFalse(model["finance_available"])
            self.assertEqual(self.dashboard._destination(self.principal,{"target":"payment"}),("payment",None,"/payment"))
            with self.assertRaises(PermissionError):
                self.dashboard._destination(self.principal,{"target":"daily","session_id":"invented"})

    def test_blank_legacy_role_own_invites_over_100_and_no_foreign_draft_access(self):
        rows=[NS(name=f"C{i}",conference_name="Họp",status="Đã chốt",deadline=NOW) for i in range(131)]
        def sql(query,args,**kw):
            if query.startswith("SELECT COUNT(*)"):
                self.assertIn("i.zalo_user=%s",query);return [(131,)]
            limit,offset=args[-2:];return rows[offset:offset+limit]
        self.frappe.db.sql.side_effect=sql
        result=self.dashboard._invites(self.user,999,20)
        self.assertEqual((result["page"],result["total_pages"],result["total_records"]),(7,7,131))
        self.assertEqual([x["name"] for x in result["items"]],[f"C{i}" for i in range(120,131)])
        self.frappe.db.exists.side_effect=lambda doctype,filters: filters["zalo_user"]=="map-a" and filters["conference"] in {"C130","draft"}
        self.frappe.db.get_value.side_effect=lambda doctype,key,field: "Bản nháp" if key=="draft" else "Đã chốt"
        for role in (None,"","   "):
            self.user.roles=role
            with patch.object(self.dashboard,"_session",return_value={"name":"S1"}):
                self.assertEqual(self.dashboard._destination(self.principal,{"target":"daily","session_id":"S1"})[0],"daily")
                self.assertEqual(self.dashboard._destination(self.principal,{"target":"payment"})[0],"payment")
                self.assertEqual(self.dashboard._destination(self.principal,{"target":"conference","conference_id":"C130"})[0],"conference")
                self.assertEqual(self.dashboard._business_role(self.user),"User")
                for body in ({"target":"statistics","session_id":"S1"},{"target":"manage"},{"target":"conference","conference_id":"foreign"},{"target":"conference","conference_id":"draft"}):
                    with self.assertRaises(PermissionError):self.dashboard._destination(self.principal,body)
        self.request.args=MultiDict({"invite_page":"99999999999","invite_page_size":"10000","invite_search":"  Hội nghị  "})
        self.assertEqual(self.dashboard._invite_options(self.request),(1,20,"Hội nghị"))
    def test_target_matrix_own_invite_session_and_manager_scope(self):
        with patch.object(self.dashboard,"_session",return_value={"name":"S1"}),patch.object(self.dashboard,"_own_conference",side_effect=lambda person,conference:conference=="C1"):
            self.assertEqual(self.dashboard._destination(self.principal,{"target":"daily","session_id":"S1"}),("daily","S1","/vote?session=S1"))
            self.assertEqual(self.dashboard._destination(self.principal,{"target":"payment"}),("payment",None,"/payment"))
            self.assertEqual(self.dashboard._destination(self.principal,{"target":"conference","conference_id":"C1"}),("conference",None,"/xac-nhan-com-hoi-nghi?conference=C1"))
            for body in ({"target":"conference","conference_id":"C2"},{"target":"daily","session_id":"S2"},{"target":"statistics","session_id":"S1"},{"target":"manage"},{"target":"create"},{"target":"agency"},{"target":"service"},{"target":"daily_reports"},{"target":"https://outside.example"}):
                with self.assertRaises(PermissionError):self.dashboard._destination(self.principal,body)
            self.user.roles="Quản trị bếp"
            self.assertEqual(self.dashboard._destination(self.principal,{"target":"statistics","session_id":"S1"}),("daily","S1","/lunch_extension_statistics?session=S1"))
            for target,expected in (("manage","/com-hoi-nghi"),("service","/com-hoi-nghi?view=service"),("daily_reports","/com-hoi-nghi?view=daily")):
                self.assertEqual(self.dashboard._destination(self.principal,{"target":target})[2],expected)
            for target in ("create","agency"):
                with self.assertRaises(PermissionError):self.dashboard._destination(self.principal,{"target":target})
            self.user.roles="Admin"
            self.assertEqual(self.dashboard._destination(self.principal,{"target":"create"})[2],"/com-hoi-nghi?view=create")
            self.assertEqual(self.dashboard._destination(self.principal,{"target":"agency"})[2],"/com-hoi-nghi?view=agency")
            self.user.is_active=0;self.user.oa_follower=1
            self.assertEqual(self.dashboard._destination(self.principal,{"target":"conference","conference_id":"C1"})[2],"/xac-nhan-com-hoi-nghi?conference=C1")
            self.assertEqual(self.dashboard._destination(self.principal,{"target":"manage"})[2],"/com-hoi-nghi")
            self.assertEqual(self.dashboard._destination(self.principal,{"target":"create"})[2],"/com-hoi-nghi?view=create")
            for body in ({"target":"daily","session_id":"S1"},{"target":"payment"},{"target":"statistics","session_id":"S1"}):
                with self.assertRaises(PermissionError):self.dashboard._destination(self.principal,body)
    def test_actual_form_rejects_duplicate_or_extra_or_wrong_method_route(self):
        self.form("daily",session_id="S1")
        self.assertEqual(self.dashboard._form()["session_id"],"S1")
        for key,value in (("target","payment"),("role","Admin"),("zalo_id","other"),("next","//evil.example"),("isAdmin","1"),("cmd","x")):
            self.form("daily",session_id="S1");self.request.form.add(key,value)
            with self.assertRaises(PermissionError):self.dashboard._form()
        self.form("payment");self.request.args=MultiDict({"next":"/evil"})
        with self.assertRaises(PermissionError):self.dashboard._form()
        self.request.args=MultiDict();self.request.method="GET"
        with self.assertRaises(PermissionError):self.dashboard._form()
    def test_same_tab_303_only_after_csrf_and_scoped_child(self):
        self.form("daily",session_id="S1")
        with patch.object(self.dashboard,"_session",return_value={"name":"S1"}),patch.object(self.auth,"require_post",return_value=self.principal) as gate,patch.object(self.auth,"issue_child") as issue:
            response=self.dashboard.enter()
            self.assertEqual((response.status_code,response.location),(303,"/vote?session=S1"))
            gate.assert_called_once_with(CSRF);issue.assert_called_once_with(self.principal,"daily","S1")
            self.form("daily",session_id="S2")
            with self.assertRaises(PermissionError):self.dashboard.enter()
            self.assertEqual(issue.call_count,1)

class LegacyScopeTests(TestCase):
    def setUp(self):
        self.db=Mock();self.request=NS(cookies=MultiDict({"vote":"opaque","csrf":"csrf","lunch_payment_token":"opaque","lunch_payment_csrf":"csrf"}),
                                      headers={"X-Lunch-Vote-CSRF":"csrf"})
        self.frappe=NS(db=self.db,local=NS(request=self.request,cookie_manager=Mock()),PermissionError=PermissionError,throw=deny)
        self.ctx=functions("lunch_extensions/vote_auth.py",{"_legacy_provider_name_allowed","_legacy_provider_allowed","_current_session_row","_request_cookie","_digest","require_vote_csrf","get_current_vote_principal","_clear_cookies"},{
            "re":re,"hashlib":hashlib,"hmac":hmac,"frappe":self.frappe,"DOCTYPE":"Vote Auth Session","TOKEN_COOKIE":"vote","CSRF_COOKIE":"csrf",
            "now_datetime":lambda:NOW,"VotePrincipal":lambda *x:x})
    def row(self,provider,session=None):
        return NS(name="scope",provider=provider,lunch_session=session,zalo_user="self",status="Authenticated",
                  is_active=1,oa_follower=1,vote_expires_at=NOW+timedelta(hours=1),csrf_hash=sha("csrf"))
    def test_copied_dashboard_payment_and_unknown_vote_scope_refused(self):
        for provider in ("Zalo Dashboard OAuth callback","Zalo payment OAuth callback",None,"unknown"):
            row=self.row(provider)
            self.db.sql.side_effect=lambda query,*args,**kw:[row] if kw.get("as_dict") else [("self",provider)]
            self.assertIsNone(self.ctx["_current_session_row"]())
            self.assertIsNone(self.ctx["get_current_vote_principal"](conference=True))
            with self.assertRaises(PermissionError):self.ctx["require_vote_csrf"]()
    def test_copied_daily_dashboard_and_unknown_payment_scope_refused(self):
        for provider in ("Zalo OAuth callback","Zalo Dashboard OAuth callback","Local conference demo",None):
            row=self.row(provider)
            self.db.sql.side_effect=lambda query,*args,**kw:[row] if kw.get("as_dict") else [("self",provider)]
            self.assertIsNone(self.ctx["_current_session_row"](payment=True))
            with self.assertRaises(PermissionError):self.ctx["require_vote_csrf"](payment=True)
    def test_duplicate_legacy_token_or_csrf_deny_before_database(self):
        for name,payment in (("vote",False),("csrf",False),("lunch_payment_token",True),("lunch_payment_csrf",True)):
            self.request.cookies=MultiDict({"vote":"opaque","csrf":"csrf","lunch_payment_token":"opaque","lunch_payment_csrf":"csrf"})
            self.request.cookies.add(name,"duplicate")
            self.assertIsNone(self.ctx["_current_session_row"](payment=payment))
            with self.assertRaises(PermissionError):self.ctx["require_vote_csrf"](payment=payment)
            self.db.sql.assert_not_called()
    def test_existing_direct_daily_and_conference_and_payment_providers(self):
        for provider,session,paid,conference in (("Zalo OAuth callback","S1",False,False),
                                                    ("Zalo OAuth callback",None,False,True),
                                                    ("Zalo payment OAuth callback",None,True,False)):
            row=self.row(provider,session)
            self.db.sql.side_effect=lambda query,*args,**kw:[row] if kw.get("as_dict") else [("self",provider)]
            self.assertIs(self.ctx["_current_session_row"](payment=paid),row)
            self.assertTrue(self.ctx["require_vote_csrf"](payment=paid))
            if not paid:self.assertTrue(self.ctx["get_current_vote_principal"](conference=conference))
    def test_existing_local_and_presentation_only_when_actual_guard(self):
        daily=Mock(return_value=True);conf=Mock(return_value=True);presentation=Mock(return_value=True)
        with patch.dict(sys.modules,{"food_order_app.conference.demo":NS(daily_demo_session_allowed=daily,conference_demo_request=conf),
                                  "food_order_app.demo_access":NS(session_allowed=presentation)}):
            for provider,guard in (("Local daily demo",daily),("Local conference demo",conf),
                                   ("VPTUTQ presentation:0123456789abcdef",presentation)):
                row=self.row(provider)
                guard.return_value=True
                self.assertTrue(self.ctx["_legacy_provider_allowed"](row))
                guard.return_value=False
                self.assertFalse(self.ctx["_legacy_provider_allowed"](row))
        self.assertFalse(self.ctx["_legacy_provider_name_allowed"]("VPTUTQ presentation:unknown"))
    def test_new_child_expiry_capped_and_external_identity_required(self):
        doc=NS(insert=lambda **kwargs:None)
        frappe=NS(db=NS(exists=lambda *args:True),get_doc=Mock(return_value=doc),throw=deny,PermissionError=PermissionError)
        lock=Mock()
        ctx=functions("lunch_extensions/vote_auth.py",{"_new_vote_session"}, {
            "frappe":frappe,"_lock_session_owner":lock,"_random_value":lambda:"a"*43,"_digest":sha,
            "now_datetime":lambda:NOW,"add_to_date":lambda now,seconds:now+timedelta(seconds=seconds),
            "DOCTYPE":"Vote Auth Session","VOTE_TTL_SECONDS":28800,"DASHBOARD_TTL_SECONDS":604800})
        ctx["_new_vote_session"]("S1","self",provider="Zalo OAuth callback",verified_external_id="v",expires_at=NOW+timedelta(minutes=6))
        self.assertEqual(frappe.get_doc.call_args.args[0]["vote_expires_at"],NOW+timedelta(minutes=6))
        with self.assertRaises(PermissionError):ctx["_new_vote_session"]("S1","self",provider="Zalo OAuth callback",verified_external_id="v",expires_at=NOW)
        self.assertEqual(frappe.get_doc.call_count,1)
        for provider,conference,session,hours in (
                ("Zalo Dashboard OAuth callback",True,None,168),
                ("Zalo OAuth callback",True,None,8),
                ("Zalo OAuth callback",False,"S1",8),
                ("Zalo payment OAuth callback",True,None,8)):
            ctx["_new_vote_session"](session,"self",provider=provider,conference=conference,verified_external_id="v")
            self.assertEqual(frappe.get_doc.call_args.args[0]["vote_expires_at"],NOW+timedelta(hours=hours))
        # A private acceptance grant/caller's explicit cap never extends.
        cap=NOW+timedelta(hours=5)
        ctx["_new_vote_session"](None,"self",provider="Zalo Dashboard OAuth callback",conference=True,
                                 verified_external_id="v",expires_at=cap)
        self.assertEqual(frappe.get_doc.call_args.args[0]["vote_expires_at"],cap)
        with self.assertRaises(PermissionError):
            ctx["_new_vote_session"]("S1","self",provider="Zalo Dashboard OAuth callback",verified_external_id="v")
        lockctx=functions("lunch_extensions/vote_auth.py",{"_lock_session_owner"},{"frappe":NS(db=NS(sql=lambda *x:[("actor",)]),throw=deny,PermissionError=PermissionError)})
        for ext in (None,"wrong"):
            with self.assertRaises(PermissionError):lockctx["_lock_session_owner"]("map","Zalo Dashboard OAuth callback",ext)
        lockctx["_lock_session_owner"]("map","Zalo Dashboard OAuth callback","actor")
    def test_callback_exact_new_prefix_not_legacy_state_containing_dashboard(self):
        callback=Mock(return_value="dashboard-redirect")
        legacy=NS(OAUTH_STATE_PREFIX="lunch-vote.",consume_vote_oauth=Mock(return_value=None),establish_from_legacy_callback=Mock())
        frappe=NS(generate_hash=lambda **k:"trace",log_error=Mock())
        ctx=functions("api.py",{"zalo_callback"},{"frappe":frappe,"strict_web_enabled":lambda:True,"production_origin":lambda:ORIGIN})
        with patch.dict(sys.modules,{"food_order_app.dashboard_auth":NS(callback=callback),"food_order_app.lunch_extensions.vote_auth":legacy}):
            self.assertEqual(ctx["zalo_callback"](CODE,STATE),"dashboard-redirect")
            self.assertEqual(ctx["zalo_callback"](CODE,"lunch-vote."+STATE+".signed"),{"error":"invalid_vote_state"})
        callback.assert_called_once_with(CODE,STATE);legacy.consume_vote_oauth.assert_called_once()
