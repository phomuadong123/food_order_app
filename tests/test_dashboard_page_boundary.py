"""Offline scope tests for website entry/cache and UI-only context."""
import ast
from datetime import datetime, date
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1] / "food_order_app"


def functions(relative, names, namespace):
    source = ast.parse((ROOT / relative).read_text(encoding="utf-8-sig"))
    selected = [node for node in source.body if isinstance(node, ast.FunctionDef) and node.name in names]
    assert len(selected) == len(names)
    exec(compile(ast.Module(body=selected, type_ignores=[]), relative, "exec"), namespace)
    return namespace


class DashboardBoundaryTests(TestCase):
    def setUp(self):
        self.local = NS(request=None, no_cache=False)
        self.frappe = NS(local=self.local, form_dict={})
        self.web = functions("dashboard_web.py", {"guest_dashboard_home", "disable_dashboard_page_cache"},
                             {"frappe": self.frappe})

    def test_guest_website_home_does_not_change_native_desk(self):
        home = self.web["guest_dashboard_home"]
        self.assertEqual(home("Guest"), "trang-chu")
        for user in ("Administrator", "system.manager@example.invalid", "website.user@example.invalid", None):
            with self.subTest(user=user):
                self.assertIsNone(home(user))

    def test_all_home_aliases_bypass_cache_before_context(self):
        for method in ("GET", "HEAD", "POST"):
            for path in ("/", "", "/index", "/index.html", "/index/", "/trang-chu", "/trang-chu.html", "/trang-chu/", " /trang-chu/ "):
                with self.subTest(method=method, path=path):
                    self.local.no_cache = False
                    self.local.request = NS(method=method, path=path)
                    self.frappe.form_dict = {}
                    self.web["disable_dashboard_page_cache"]()
                    self.assertTrue(self.local.no_cache)

    def test_post_alias_without_truthy_command_bypasses_cache(self):
        for form_dict in (None, {}, {"cmd": None}, {"cmd": ""}, {"ignored": "value"}):
            for path in ("/", "/index.html", "/trang-chu/"):
                with self.subTest(form_dict=form_dict, path=path):
                    self.local.no_cache = False
                    self.local.request = NS(method="POST", path=path)
                    self.frappe.form_dict = form_dict
                    self.web["disable_dashboard_page_cache"]()
                    self.assertTrue(self.local.no_cache)

    def test_post_rpc_commands_untouched_even_on_dashboard_alias(self):
        for command in ("get_menu", "food_order_app.api.get_menu", "other.command"):
            for path in ("/", "/index", "/index.html", "/trang-chu", "/trang-chu.html"):
                for prior in (False, True):
                    with self.subTest(command=command, path=path, prior=prior):
                        self.local.no_cache = prior
                        self.local.request = NS(method="POST", path=path)
                        self.frappe.form_dict = {"cmd": command}
                        self.web["disable_dashboard_page_cache"]()
                        self.assertIs(self.local.no_cache, prior)
                        self.assertEqual(self.frappe.form_dict, {"cmd": command})

    def test_legacy_command_and_non_dashboard_routes_not_touched(self):
        for method, path in (("POST", "/vote"), ("POST", "/payment"), ("POST", "/api/method/other.command"),
                             ("POST", "/works"), ("POST", "/trang-chu/other"), ("DELETE", "/trang-chu"),
                             ("GET", "/vote"), ("GET", "/payment"), ("GET", "/com-hoi-nghi"),
                             ("GET", "/xac-nhan-com-hoi-nghi"), ("GET", "/lunch_extension_statistics"),
                             ("GET", "/app"), ("GET", "/works"), ("GET", "/trai-nghiem"),
                             ("GET", "/assets/food_order_app/css/vptutq_home.css"),
                             ("GET", "/api/method/food_order_app.api.start_vote"),
                             ("GET", "/trang_chu"), ("GET", "/trang-chu/other"),
                             ("GET", "/not-index.html"), ("GET", "/trang-chu.html.html")):
            with self.subTest(method=method, path=path):
                self.local.no_cache = False
                self.local.request = NS(method=method, path=path)
                self.frappe.form_dict = {}
                self.web["disable_dashboard_page_cache"]()
                self.assertFalse(self.local.no_cache)
        self.local.request = None
        self.web["disable_dashboard_page_cache"]()
        self.assertFalse(self.local.no_cache)

    def test_hook_only_public_home_and_precise_cache_helper(self):
        source = ast.parse((ROOT / "hooks.py").read_text(encoding="utf-8-sig"))
        values = {target.id: node.value for node in source.body if isinstance(node, ast.Assign)
                  for target in node.targets if isinstance(target, ast.Name)}
        self.assertNotIn("home_page", values)
        self.assertNotIn("role_home_page", values)
        self.assertEqual(ast.literal_eval(values["get_website_user_home_page"]),
                         "food_order_app.dashboard_web.guest_dashboard_home")
        self.assertEqual(ast.literal_eval(values["before_request"]), [
            "food_order_app.public_gateway.guard_request",
            "food_order_app.lunch_extensions.feature_flags.disable_vote_page_cache",
            "food_order_app.dashboard_web.disable_dashboard_page_cache",
            "food_order_app.demo_access.check_request",
        ])

    def test_context_no_cache_delegates_authority_and_formats_business_dates(self):
        no_store = Mock()
        mark = Mock(return_value=True)
        backend = Mock(return_value={"authenticated": True, "person": "Nguyễn An", "role": "Người dùng",
                                     "session": {"name": "id", "date": date(2026, 12, 24)}, "can_invites":True,
                                     "invites": [{"name": "invite", "deadline": datetime(2026, 12, 25, 10)}]})
        funcs = functions("www/trang_chu.py", {"get_context", "_date_label"},
                          {"frappe":NS(local=NS(request=None)),"access": NS(no_store=no_store, mark_native_handoff_document=mark), "brand": lambda: {"title": "Hệ thống quản lý hội nghị"},
                           "page_context": backend, "getdate": lambda value: value,
                           "get_datetime": lambda value: value})
        context = NS()
        funcs["get_context"](context)
        no_store.assert_called_once_with()
        backend.assert_called_once_with()
        self.assertEqual(context.no_cache, 1)
        self.assertEqual(context.person, "Nguyễn An")
        self.assertEqual(context.title,"Trang chủ | Hệ thống quản lý hội nghị")
        self.assertTrue(context.native_handoff_document)
        mark.assert_called_once_with()
        self.assertEqual(context.dashboard["session"]["date_label"], "24/12/2026")
        self.assertEqual(context.dashboard["invites"][0]["deadline_label"], "10:00 ngày 25/12/2026")
        self.assertNotIn("date_label", backend.return_value["session"])
        self.assertNotIn("deadline_label", backend.return_value["invites"][0])
        backend.return_value = {"authenticated": True, "person": "Người không hoạt động",
                                "notice": "Tài khoản chưa được cấp quyền nghiệp vụ."}
        funcs["get_context"](context)
        self.assertIsNone(context.person)
        self.assertFalse(context.show_conference_person)
        backend.return_value = {"authenticated": False, "login_available": True}
        funcs["get_context"](context)
        self.assertIsNone(context.person)
        self.assertFalse(context.show_conference_person)
        self.assertEqual(context.dashboard, backend.return_value)
        self.assertFalse(context.native_handoff_document)
        mark.assert_called_once_with()

    def test_raw_hint_home_only_temporary_auto_entry_no_preauth_render(self):
        class Redirect(Exception):
            pass
        request=NS(args={"zalo_id":"1234567890123456"})
        flags=NS()
        auth=NS(current=Mock(return_value=None),login_available=Mock(return_value=True),
                deep_entry=Mock(return_value=NS(location="https://oauth.zaloapp.com/v4/permission?state=synthetic",status_code=302)),
                PROVIDER="Zalo Dashboard OAuth callback")
        backend=Mock(return_value={"authenticated":False,"login_available":True})
        funcs=functions("www/trang_chu.py",{"get_context","_date_label"},
            {"frappe":NS(local=NS(request=request),flags=flags,Redirect=Redirect),"dashboard_auth":auth,
             "access":NS(no_store=Mock(),mark_native_handoff_document=Mock()),"brand":lambda:{"title":"Hệ thống quản lý hội nghị"},
             "page_context":backend,"getdate":lambda x:x,"get_datetime":lambda x:x})
        with self.assertRaises(Redirect) as raised:funcs["get_context"](NS())
        self.assertEqual(raised.exception.args,(302,))
        self.assertTrue(flags.redirect_location.startswith("https://oauth.zaloapp.com/"))
        auth.deep_entry.assert_called_once_with("home");backend.assert_not_called()
        request.args={}
        funcs["get_context"](NS())
        self.assertEqual(auth.deep_entry.call_count,1);backend.assert_called_once()
    def test_logout_only_form_marks_authenticated_but_menu_ineligible_home(self):
        mark=Mock(return_value=True)
        backend=Mock()
        funcs=functions("www/trang_chu.py",{"get_context","_date_label"},
              {"frappe":NS(local=NS(request=None)),"access":NS(no_store=Mock(),mark_native_handoff_document=mark),"brand":lambda:{"title":"Hệ thống quản lý hội nghị"},
               "page_context":backend,"getdate":lambda value:value,"get_datetime":lambda value:value})
        for authenticated,csrf,framework,expected in ((True,"csrf","framework",True),(True,"","framework",False),
                (True,"csrf","",False),(False,"csrf","framework",False)):
            with self.subTest(authenticated=authenticated,expected=expected):
                mark.reset_mock();backend.return_value={"authenticated":authenticated,"dashboard_csrf":csrf,
                    "csrf_token":framework,"notice":"Chưa được cấp quyền","can_invites":False,"can_manage":False,"invites":[]}
                context=NS();funcs["get_context"](context)
                self.assertIs(context.native_handoff_document,expected)
                self.assertEqual(mark.call_count,int(expected))

    def test_only_rendered_conference_native_forms_mark_authenticated_home(self):
        mark=Mock(return_value=True)
        backend=Mock()
        funcs=functions("www/trang_chu.py",{"get_context","_date_label"},
              {"frappe":NS(local=NS(request=None)),"access":NS(no_store=Mock(),mark_native_handoff_document=mark),"brand":lambda:{"title":"Hệ thống quản lý hội nghị"},
               "page_context":backend,"getdate":lambda value:value,"get_datetime":lambda value:value})
        invitation=[{"name":"C"}]
        for authenticated,can_manage,can_invites,invites,expected in (
                (True,True,True,[],True),(True,False,True,invitation,True),
                (True,False,True,[],False),(True,False,False,invitation,False),
                (False,True,True,invitation,False),(True,False,False,[],False)):
            with self.subTest(authenticated=authenticated,manage=can_manage,invites=can_invites,rows=bool(invites)):
                mark.reset_mock()
                backend.return_value={"authenticated":authenticated,"can_daily":True,"can_payment":True,
                    "session":{"name":"S","date":date(2026,12,27)},"person":"Người dùng","invites":invites,
                    "can_invites":can_invites,"can_manage":can_manage}
                context=NS();funcs["get_context"](context)
                self.assertIs(context.native_handoff_document,expected)
                self.assertEqual(mark.call_count,int(expected))
