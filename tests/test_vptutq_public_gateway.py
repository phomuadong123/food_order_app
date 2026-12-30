"""Focused R6.4 public-boundary source tests; no actual provider or runtime."""
import ast
import importlib.util
import json
import os
import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

APP = Path(__file__).resolve().parents[1] / "food_order_app"
PUBLIC = "https://food.vptutq.example"
PRIVATE = "https://private-vptutq.test:18453"
CALLBACK = "food_order_app.api.zalo_callback"
MENU = "food_order_app.api.get_menu"
SUPPORT = "food_order_app.api.get_support_group_info"
SCHEDULER = "svc-scheduler@vptutq.example"
WORKS = "svc-works@vptutq.example"


class Denied(Exception):
    pass


class Multi:
    def __init__(self, pairs=()):
        self.pairs = list(pairs)

    def getlist(self, key):
        return [v for k, v in self.pairs if k == key]


def fail(message, error):
    raise error(message)


class BoundaryTests(unittest.TestCase):
    def setUp(self):
        self.f = ModuleType("frappe")
        self.f.conf = {"vptutq_public_service_guard": True, "vptutq_private_management_origin": PRIVATE}
        self.f.flags = SimpleNamespace()
        self.f.local = SimpleNamespace(request=None, login_manager=SimpleNamespace(user="Guest"))
        self.f.session = SimpleNamespace(user="Guest")
        self.f.form_dict = {}
        self.f.PermissionError = Denied
        self.f.throw = fail
        self.f.db = SimpleNamespace(get_value=Mock(return_value=1))
        self.f.get_all = Mock()
        self.release = ModuleType("food_order_app.release_policy")
        self.release.production_origin = Mock(return_value=PUBLIC)
        self.pkg = ModuleType("food_order_app")
        self.pkg.__path__ = [str(APP)]
        self.mods = patch.dict(sys.modules, {"frappe": self.f, "food_order_app": self.pkg,
                                             "food_order_app.release_policy": self.release})
        self.mods.start()
        self.environment = patch.dict(os.environ, {"ZALO_REDIRECT_URI": "/api/method/" + CALLBACK}, clear=True)
        self.environment.start()
        spec = importlib.util.spec_from_file_location("vptutq_public_gateway_under_test", APP / "public_gateway.py")
        self.g = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.g)

    def tearDown(self):
        self.environment.stop()
        self.mods.stop()

    def request(self, path="/trang-chu", method="GET", *, host="food.vptutq.example", scheme="https",
                query=(), form=(), raw=None, merged=None, cookies=(), headers=None, remote="127.0.0.1",
                original=None, mimetype=None, length=None):
        # Only model known actual Frappe parsed/raw request interfaces.
        query, form = Multi(query), Multi(form)
        raw_json = raw is not None
        if raw_json and isinstance(raw, str):
            raw = raw.encode()
        mime = mimetype or ("application/json" if raw_json else "application/x-www-form-urlencoded" if method == "POST" else "")
        env = {"REMOTE_ADDR": remote}
        if original is not None:
            env["werkzeug.proxy_fix.orig"] = {"REMOTE_ADDR": original}
        self.f.local.request = SimpleNamespace(
            path=path, method=method, host=host, scheme=scheme, args=query, form=form,
            is_json=raw_json, content_length=len(raw) if raw_json and length is None else length,
            get_data=lambda **_: raw, mimetype=mime, environ=env, headers=headers or {}, cookies=Multi(cookies))
        if merged is not None:
            self.f.form_dict = merged
        elif raw_json:
            try:
                self.f.form_dict = json.loads(raw)
            except (TypeError, ValueError):
                self.f.form_dict = {}
        else:
            self.f.form_dict = dict(query.pairs + form.pairs)
        return self.f.local.request

    def allow(self, *args, **kwargs):
        self.request(*args, **kwargs)
        self.g.guard_request()

    def refuse(self, *args, **kwargs):
        self.request(*args, **kwargs)
        with self.assertRaises(Denied) as exc:
            self.g.guard_request()
        self.assertEqual(str(exc.exception), "Không có quyền truy cập chức năng này.")

    def test_private_mode_preserves_existing_behavior_and_invalid_config_fails_closed(self):
        for value in (None, False):
            self.f.conf[self.g.FLAG] = value
            self.allow("/works", "POST", form=[("cmd", "food_order_app.api.send_zalo_group_message_works")])
            self.g.require_private_service("works")
        self.f.db.get_value.assert_not_called()
        for value in ("true", "false", 1, []):
            self.f.conf[self.g.FLAG] = value
            self.refuse("/trang-chu")
        self.f.conf[self.g.FLAG] = True
        self.release.production_origin.return_value = None
        self.refuse("/trang-chu")

    def test_exact_customer_106_method_pairs_and_document_asset_paths(self):
        self.assertEqual(len(self.g.GET_METHODS), 49)
        self.assertEqual(len(self.g.POST_METHODS), 57)
        for name in ("food_order_app.conference.api.invited_people","food_order_app.organization_catalog.options","food_order_app.organization_catalog.template"):
            self.assertIn(name,self.g.GET_METHODS);self.refuse("/api/method/"+name,"POST")
        for name in ("food_order_app.organization_catalog.preview_import","food_order_app.organization_catalog.apply_import"):
            self.assertIn(name,self.g.POST_METHODS);self.refuse("/api/method/"+name,"GET")
        # R66 added exactly one follower history GET and manual sync POST.
        self.assertIn("food_order_app.vptutq_events.api.follower_sync_history", self.g.GET_METHODS)
        self.assertIn("food_order_app.vptutq_events.api.sync_followers", self.g.POST_METHODS)
        logout="food_order_app.dashboard.logout"
        self.assertIn(logout,self.g.POST_METHODS)
        self.assertNotIn(logout,self.g.GET_METHODS)
        self.refuse("/api/method/"+logout,"GET")
        self.refuse("/api/v1/method/"+logout,"POST")
        self.allow("/api/method/"+logout,"POST",form=[("dashboard_csrf","synthetic"),("csrf_token","synthetic")])
        self.assertFalse(self.g.GET_METHODS & self.g.POST_METHODS)
        profile="food_order_app.dashboard.profile";save_profile="food_order_app.dashboard.save_profile"
        self.assertIn(profile,self.g.GET_METHODS);self.assertIn(save_profile,self.g.POST_METHODS)
        self.refuse("/api/method/"+profile,"POST");self.refuse("/api/method/"+save_profile,"GET")
        self.assertIn("/thong-tin-ca-nhan",self.g.DOCUMENT_PATHS)
        for static in ("/assets/food_order_app/js/vptutq_account.js","/assets/food_order_app/js/vptutq_profile.js","/assets/food_order_app/css/vptutq_profile.css","/assets/food_order_app/js/vptutq_org_selector.js","/assets/food_order_app/css/vptutq_org_selector.css"):
            self.assertIn(static,self.g.APP_STATIC);self.refuse(static,"POST")
        for method, names in (("GET", self.g.GET_METHODS), ("POST", self.g.POST_METHODS)):
            for name in names:
                with self.subTest(name=name, method=method):
                    self.allow("/api/method/" + name, method)
        for path in self.g.DOCUMENT_PATHS | self.g.APP_STATIC:
            for method in ("GET", "HEAD"):
                with self.subTest(path=path, method=method):
                    self.allow(path, method)
        timeline="/assets/food_order_app/js/vptutq_timeline.js"
        self.assertIn(timeline,self.g.APP_STATIC)
        self.refuse(timeline,"POST")
        self.refuse(timeline,"GET",query=[("cmd",MENU)])
        self.f.conf[self.g.STATIC_PATHS_KEY] = [
            "/assets/frappe/dist/js/synthetic-framework-bundle.js", "/website_script.js", "/favicon.ico",
            "/files/approved-logo.svg"]
        self.f.conf["vptutq_brand_logo"] = "/files/approved-logo.svg"
        for path in self.f.conf[self.g.STATIC_PATHS_KEY]:
            self.allow(path)
        self.refuse("/assets/frappe/dist/js/unknown.js")
        self.refuse("/files/other-logo.svg")
        self.f.conf[self.g.STATIC_PATHS_KEY] += ["/assets/frappe/../../private/files/secret.svg", "/files/arbitrary.html"]
        self.refuse("/assets/frappe/../../private/files/secret.svg")
        self.refuse("/files/arbitrary.html")

    def test_exact_optional_header_high_resolution_alias_requires_both_config_gates(self):
        alias="/files/vptutq-logo-tuyen-quang-824c934b-447.png"
        old="/files/vptutq-logo-tuyen-quang-0e65e796-52.png"
        unknown="/files/another-header.png"
        self.f.conf["vptutq_brand_logo"]=old
        self.f.conf[self.g.STATIC_PATHS_KEY]=[old,alias,unknown]
        self.allow(old,"GET");self.allow(old,"HEAD")
        self.refuse(alias,"GET")
        self.f.conf["vptutq_brand_header_logo"]=alias
        self.allow(alias,"GET");self.allow(alias,"HEAD")
        self.refuse(alias,"POST");self.refuse(alias,"PUT")
        self.refuse(alias,"GET",query=[("cmd",MENU)])
        self.refuse(alias,"GET",host="foreign.example")
        self.refuse(alias,"GET",scheme="http")
        self.refuse("/files/other.png","GET")
        self.f.conf[self.g.STATIC_PATHS_KEY]=[old,unknown]
        self.refuse(alias,"GET")
        self.f.conf[self.g.STATIC_PATHS_KEY]=[old,alias,unknown]
        self.f.conf["vptutq_brand_header_logo"]=unknown
        self.refuse(alias,"GET");self.refuse(unknown,"GET")
        self.f.conf["vptutq_brand_header_logo"]=alias
        self.refuse("/api/resource/User");self.refuse("/app");self.refuse("/login")
        self.allow("/api/method/food_order_app.organization_catalog.options","GET")
        self.refuse("/api/method/food_order_app.organization_catalog.options","POST")
        self.allow(old,"GET")

    def test_generic_rpc_demo_desk_and_service_routes_denied_publicly(self):
        six = (
            "check_and_renew_sessions", "remind_vote_today", "remind_close_session",
            "get_zalo_groups", "get_zalo_group_messages", "send_zalo_group_message_works")
        for name in six:
            rpc = "food_order_app.api." + name
            for prefix in ("/api/method/", "/api/v1/method/", "/api/v2/method/"):
                for verb in ("GET", "POST"):
                    self.refuse(prefix + rpc, verb)
            self.refuse("/", "POST", form=[("cmd", rpc)])
            self.refuse("/trang-chu", "GET", query=[("cmd", rpc)])
        for path in (
            "/api/resource/User", "/api/v1/resource/User", "/api/v2/document/User",
            "/api/v2/doctype/User/meta", "/api/v2/method/User/anything",
            "/api/method/frappe.client.get_list", "/api/method/food_order_app.api.update_wallet_on_transaction",
            "/api/method/food_order_app.excel.import.import_yearly_report",
            "/api/method/food_order_app.excel.export.export_monthly_report", "/app", "/login", "/works",
            "/trai-nghiem", "/nap-tien-trai-nghiem", "/dat-com-demo", "/vao-he-thong", "/bo-duong-dan",
            "/api/method/food_order_app.demo_access.redeem", "/backups/anything", "/private/files/anything",
            "/files/unapproved", "/socket.io"):
            self.refuse(path)
            self.refuse(path, "POST", form=[("cmd", MENU)])
        self.refuse("/api/method/" + SUPPORT, "POST")
        self.refuse("/", "POST", form=[("cmd", SUPPORT)])
        self.refuse("/api/method/food_order_app.api.vote", "GET")
        self.refuse("/api/method/food_order_app.api.get_order_status", "POST")

    def test_callback_exact_registered_path_only(self):
        a = "/api/method/" + CALLBACK
        b = "/api/v1/method/" + CALLBACK
        self.allow(a, query=[("code", "synthetic-code"), ("state", "synthetic-state")])
        self.refuse(b)
        os.environ["ZALO_REDIRECT_URI"] = b
        self.allow(b)
        self.refuse(a)
        self.refuse("/api/v1/method/" + MENU, "POST")
        self.refuse("/api/v2/method/" + CALLBACK)
        os.environ.pop("ZALO_REDIRECT_URI")
        self.refuse(a)
        self.refuse(b)

    def test_legacy_root_menu_single_form_cmd_only_and_effective_alias_equality(self):
        self.allow("/", "POST", form=[("cmd", MENU), ("session", "SYNTHETIC")])
        self.allow("/index.html", "POST", form=[("cmd", MENU), ("session", "SYNTHETIC")])
        self.refuse("/", "POST", query=[("cmd", MENU)], form=[("session", "SYNTHETIC")])
        self.refuse("/", "POST", form=[("cmd", MENU)], mimetype="multipart/form-data")
        self.refuse("/", "POST", raw=json.dumps({"cmd": MENU, "session": "SYNTHETIC"}))
        self.refuse("/", "POST")
        self.refuse("/trang-chu", "POST", form=[("cmd", MENU)])
        self.refuse("/", "GET", query=[("cmd", MENU)])
        canonical = "/api/method/" + MENU
        self.allow(canonical, "POST", form=[("cmd", MENU), ("session", "SYNTHETIC")])
        self.allow(canonical, "POST", raw=json.dumps({"session": "SYNTHETIC"}))
        self.refuse(canonical, "POST", form=[("cmd", "food_order_app.api.vote")])
        self.refuse(canonical, "POST", form=[("cmd", "food_order_app.api.get_zalo_groups")])
        self.refuse(canonical, "POST", form=[("cmd", MENU)], merged={"cmd": "food_order_app.api.vote"})
        self.refuse(canonical, "POST", merged={"cmd": MENU})
        self.refuse("/assets/food_order_app/js/conference.js", "GET", query=[("cmd", MENU)])

    def test_ambiguous_query_form_json_and_malformed_commands_fail_closed(self):
        path = "/api/method/" + MENU
        self.refuse(path, "POST", query=[("cmd", MENU)], form=[("cmd", MENU)])
        self.refuse(path, "POST", form=[("cmd", MENU), ("cmd", MENU)])
        self.refuse(path, "POST", query=[("cmd", MENU), ("cmd", MENU)])
        self.refuse(path, "POST", form=[("cmd", "")])
        self.refuse(path, "POST", form=[("cmd", None)])
        self.refuse(path, "POST", form=[("cmd", MENU)], merged={"cmd": [MENU]})
        self.refuse(path, "POST", raw=json.dumps({"cmd": MENU}), query=[("cmd", MENU)])
        self.refuse(path, "POST", raw='{"cmd":"'+MENU+'","cmd":"'+MENU+'"}')
        self.refuse(path, "POST", raw='{"cmd":null}')
        self.refuse(path, "POST", raw='{"cmd":false}')
        self.refuse(path, "POST", raw='[')
        self.refuse(path, "POST", raw='[]')
        self.refuse(path, "POST", raw='{"session":"S"}', length=65537)
        self.refuse(path, "POST", raw='{"cmd":"'+MENU+'","session":"A","session":"B"}')
        self.refuse(path, "POST", raw='{"cmd":"'+MENU+'"}', merged={"cmd": "food_order_app.api.vote"})

    def test_public_host_env_and_forwarded_header_cannot_enter_private_process(self):
        self.refuse("/trang-chu", host="private-vptutq.test:18453",
                    headers={"X-Forwarded-Host": "food.vptutq.example", "X-Forwarded-For": "127.0.0.1"})
        self.refuse("/trang-chu", scheme="http")
        os.environ[self.g.PRIVATE_ENV] = "on"
        self.allow("/app", host="private-vptutq.test:18453", remote="127.0.0.1", original="127.0.0.1")
        self.refuse("/app", host="food.vptutq.example")
        self.refuse("/app", host="private-vptutq.test:18453", remote="127.0.0.1", original="198.51.100.5",
                    headers={"X-Forwarded-For": "127.0.0.1"})
        self.refuse("/app", host="private-vptutq.test:18453", scheme="http")
        self.f.conf[self.g.PRIVATE_ORIGIN_KEY] = PUBLIC
        self.refuse("/app")
        self.f.conf[self.g.PRIVATE_ORIGIN_KEY] = "https://private-vptutq.test:18453/path"
        self.refuse("/app", host="private-vptutq.test:18453")
        self.f.conf[self.g.PRIVATE_ORIGIN_KEY] = PRIVATE
        os.environ[self.g.PRIVATE_ENV] = "spoof"
        self.refuse("/trang-chu")

    def _configure_service(self, family="scheduler", user=SCHEDULER):
        self.f.conf[self.g.SERVICE_USERS_KEY] = {"scheduler": [SCHEDULER], "works": [WORKS]}
        self.f.session.user = user
        self.f.local.login_manager.user = "Guest"
        os.environ[self.g.PRIVATE_ENV] = "on"
        self.request("/api/method/food_order_app.api.check_and_renew_sessions", "GET",
            host="private-vptutq.test:18453", headers={"Authorization": "token synthetic-key:synthetic-secret"})
        return family

    def test_native_job_and_dedicated_authenticated_service_principals(self):
        self.f.local.request = None
        self.f.session.user = "Administrator"
        self.g.require_private_service("scheduler")
        self.g.require_private_service("works")
        self.f.db.get_value.assert_not_called()
        self.f.session.user = "Guest"
        with self.assertRaises(Denied):
            self.g.require_private_service("scheduler")
        self._configure_service()
        self.g.require_private_service("scheduler")
        self.f.db.get_value.assert_called_once_with("User", SCHEDULER, "enabled")
        self._configure_service("works", WORKS)
        self.g.require_private_service("works")

    def test_unauthenticated_wrong_service_cookie_header_disabled_and_cross_family_denied(self):
        self._configure_service()
        with self.assertRaises(Denied):
            self.g.require_private_service("works")
        for user in ("Guest", "Administrator", "ordinary@vptutq.example"):
            self._configure_service(user=user)
            with self.assertRaises(Denied):
                self.g.require_private_service("scheduler")
        for headers, cookies, login in (
            ({}, [], "Guest"),
            ({"X-Frappe-User": SCHEDULER}, [], "Guest"),
            ({"Authorization": "token invalid"}, [], "Guest"),
            ({"Authorization": "token synthetic-key:synthetic-secret", "Frappe-Authorization-Source": "Other"}, [], "Guest"),
            ({"Authorization": "token synthetic-key:synthetic-secret"}, [("sid", "existing-browser-session")], "Guest"),
            ({"Authorization": "token synthetic-key:synthetic-secret"}, [], SCHEDULER),
            ({"Authorization": "token synthetic-key:synthetic-secret token other"}, [], "Guest")):
            self._configure_service()
            self.f.local.request.headers = headers
            self.f.local.request.cookies = Multi(cookies)
            self.f.local.login_manager.user = login
            with self.assertRaises(Denied) as exc:
                self.g.require_private_service("scheduler")
            self.assertNotIn("synthetic-secret", str(exc.exception))
        self._configure_service()
        self.f.db.get_value.return_value = 0
        with self.assertRaises(Denied):
            self.g.require_private_service("scheduler")
        self.f.db.get_value.return_value = 1
        self._configure_service()
        self.f.conf[self.g.SERVICE_USERS_KEY] = {"scheduler": ["Administrator"]}
        with self.assertRaises(Denied):
            self.g.require_private_service("scheduler")
        self._configure_service()
        os.environ.pop(self.g.PRIVATE_ENV)
        with self.assertRaises(Denied):
            self.g.require_private_service("scheduler")
        self._configure_service()
        self.f.local.request.host = "food.vptutq.example"
        with self.assertRaises(Denied):
            self.g.require_private_service("scheduler")

    def _api_function(self, name, globals_):
        tree = ast.parse((APP / "api.py").read_text())
        fn = next(x for x in tree.body if isinstance(x, ast.FunctionDef) and x.name == name)
        fn.decorator_list = []
        namespace = {"frappe": self.f, **globals_}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), str(APP / "api.py"), "exec"), namespace)
        return fn, namespace[name]

    def test_six_service_guards_first_before_any_inherited_body(self):
        families = {
            "check_and_renew_sessions": "scheduler", "remind_vote_today": "scheduler",
            "remind_close_session": "scheduler", "get_zalo_groups": "works",
            "get_zalo_group_messages": "works", "send_zalo_group_message_works": "works"}
        for name, family in families.items():
            called = Mock(side_effect=Denied("refused"))
            fn, call = self._api_function(name, {"require_private_service": called})
            first = fn.body[1] if ast.get_docstring(fn) else fn.body[0]
            self.assertIsInstance(first, ast.Expr)
            self.assertEqual(ast.unparse(first), f"require_private_service('{family}')")
            args = ("synthetic", "message") if name == "send_zalo_group_message_works" else (("synthetic",) if name == "get_zalo_group_messages" else ())
            with self.assertRaises(Denied):
                call(*args)
            called.assert_called_once_with(family)
        hooks = ast.parse((APP / "hooks.py").read_text())
        hook = next(x.value for x in hooks.body if isinstance(x, ast.Assign) and
                    any(isinstance(t, ast.Name) and t.id == "before_request" for t in x.targets))
        self.assertEqual(ast.literal_eval(hook)[0], "food_order_app.public_gateway.guard_request")

    def test_support_verified_inactive_scope_link_only_and_private_legacy_unchanged(self):
        web = ModuleType("food_order_app.verified_web")
        web.derive_id = Mock(return_value="verified-synthetic-id")
        with patch.dict(sys.modules, {"food_order_app.verified_web": web}):
            _, call = self._api_function("get_support_group_info", {"public_guard_enabled": self.g.enabled})
            row = {"group_id": "synthetic-internal-id", "group_link": "https://zalo.me/g/Synthetic_123-abc", "modified": "synthetic"}
            self.f.get_all.return_value = [row]
            result = call("current-session", "verified-synthetic-id")
            web.derive_id.assert_called_once_with("daily", "current-session", "verified-synthetic-id", allow_inactive=True)
            self.assertEqual(result, {"success": True, "data": {"group_link": row["group_link"]}})
            self.assertEqual(self.f.get_all.call_args.kwargs["fields"], ["group_link"])
            for invalid in ("javascript:alert(1)", "http://zalo.me/g/x", "https://zalo.me.evil/g/x",
                            "https://zalo.me/g/x?token=x", "https://zalo.me/g/x#y", "https://zalo.me:443/g/x"):
                self.f.get_all.return_value = [{**row, "group_link": invalid}]
                self.assertEqual(call("current-session", "verified-synthetic-id"), {"success": True, "data": None})
            self.f.get_all.reset_mock()
            web.derive_id.side_effect = Denied("refused")
            with self.assertRaises(Denied):
                call("foreign-session", "foreign-id")
            self.f.get_all.assert_not_called()
            self.f.conf[self.g.FLAG] = False
            self.f.get_all.return_value = [row]
            self.assertEqual(call(), {"success": True, "data": row})
            self.assertEqual(self.f.get_all.call_args.kwargs["fields"], ["group_id", "group_link", "modified"])


if __name__ == "__main__":
    unittest.main()
