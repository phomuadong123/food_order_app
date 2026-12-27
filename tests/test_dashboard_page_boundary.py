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
            "food_order_app.lunch_extensions.feature_flags.disable_vote_page_cache",
            "food_order_app.dashboard_web.disable_dashboard_page_cache",
            "food_order_app.demo_access.check_request",
        ])

    def test_context_no_cache_delegates_authority_and_formats_business_dates(self):
        no_store = Mock()
        mark = Mock(return_value=True)
        backend = Mock(return_value={"authenticated": True, "person": "Nguyễn An", "role": "Người dùng",
                                     "session": {"name": "id", "date": date(2026, 12, 24)},
                                     "invites": [{"name": "invite", "deadline": datetime(2026, 12, 25, 10)}]})
        funcs = functions("www/trang_chu.py", {"get_context", "_date_label"},
                          {"access": NS(no_store=no_store, mark_native_handoff_document=mark), "brand": lambda: {"title": "Bếp ăn"},
                           "page_context": backend, "getdate": lambda value: value,
                           "get_datetime": lambda value: value})
        context = NS()
        funcs["get_context"](context)
        no_store.assert_called_once_with()
        backend.assert_called_once_with()
        self.assertEqual(context.no_cache, 1)
        self.assertEqual(context.person, "Nguyễn An")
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

    def test_new_daily_and_payment_native_forms_mark_exact_authenticated_home_only(self):
        mark=Mock(return_value=True)
        backend=Mock()
        funcs=functions("www/trang_chu.py",{"get_context","_date_label"},
              {"access":NS(no_store=Mock(),mark_native_handoff_document=mark),"brand":lambda:{"title":"Bếp ăn"},
               "page_context":backend,"getdate":lambda value:value,"get_datetime":lambda value:value})
        for authenticated,can_daily,session,can_payment,expected in (
                (True,True,{"name":"S","date":date(2026,12,27)},False,True),
                (True,False,None,True,True),(True,True,None,False,False),
                (True,False,None,False,False),(False,True,{"name":"S"},True,False)):
            with self.subTest(authenticated=authenticated,daily=can_daily,session=bool(session),payment=can_payment):
                mark.reset_mock()
                backend.return_value={"authenticated":authenticated,"can_daily":can_daily,"can_payment":can_payment,
                    "session":session,"person":"Người dùng","invites":[],"can_manage":False}
                context=NS()
                funcs["get_context"](context)
                self.assertIs(context.native_handoff_document,expected)
                self.assertEqual(mark.call_count,int(expected))
