"""Focused website page context tests with synthetic modules only."""
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from food_order_app import person_names


class Redirect(Exception):
    pass


class DoesNotExist(Exception):
    pass


class PageContextTest(unittest.TestCase):
    def setUp(self):
        self.frappe = ModuleType("frappe")
        self.frappe.Redirect = Redirect
        self.frappe.DoesNotExistError = DoesNotExist
        self.frappe.flags = SimpleNamespace()
        self.frappe.local = SimpleNamespace(request=object())
        self.frappe.sessions = SimpleNamespace(get_csrf_token=lambda: "frappe-csrf")
        self.auth = ModuleType("food_order_app.dashboard_auth")
        self.auth.current = lambda: self.principal
        self.auth.csrf_value = lambda principal, request: self.csrf
        self.auth.login_available=Mock(return_value=False)
        self.auth.deep_entry=Mock(return_value=SimpleNamespace(location="/synthetic-oauth-entry",status_code=302))
        self.branding = ModuleType("food_order_app.branding")
        self.branding.brand = lambda: {"unit": "Văn phòng Tỉnh ủy", "title": "Hệ thống quản lý hội nghị"}
        self.access = ModuleType("food_order_app.conference.access")
        self.access.eligible = lambda user: user["eligible"]
        self.access.role = lambda user: user["role"]
        self.no_store = 0

        def no_store():
            self.no_store += 1

        self.access.no_store = no_store
        self.handoff_mark_count = 0

        def mark_native_handoff_document():
            self.handoff_mark_count += 1
            return True

        self.access.mark_native_handoff_document = mark_native_handoff_document
        package = ModuleType("food_order_app")
        package.dashboard_auth = self.auth
        package.person_names=person_names
        conference = ModuleType("food_order_app.conference")
        conference.access = self.access
        self.modules = patch.dict(sys.modules, {
            "frappe": self.frappe, "food_order_app": package,
            "food_order_app.dashboard_auth": self.auth, "food_order_app.branding": self.branding,
            "food_order_app.conference": conference, "food_order_app.conference.access": self.access,
        })
        self.modules.start()
        self.addCleanup(self.modules.stop)
        path = Path(__file__).resolve().parents[1] / "food_order_app" / "vptutq_event_pages.py"
        spec = importlib.util.spec_from_file_location("vptutq_event_pages_checked", path)
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)
        self.csrf = "dashboard-csrf"
        self.set_role("Admin")

    def set_role(self, role, eligible=True):
        self.principal = SimpleNamespace(user={"real_name":"Tên nghiệp vụ", "role":role, "eligible":eligible})

    def test_admin_actual_context_and_private_cache(self):
        for page in ("events", "directory", "groups", "history", "reports", "catalog"):
            context = SimpleNamespace()
            self.mod.get_page_context(context, page)
            self.assertTrue(context.no_cache)
            self.assertTrue(context.event_admin)
            self.assertFalse(context.event_kitchen)
            self.assertEqual(context.event_dashboard_csrf, "dashboard-csrf")
            self.assertEqual(context.person, "Tên nghiệp vụ")
            self.assertEqual(context.title,self.mod.PAGE_TITLES[page]+" | Hệ thống quản lý hội nghị")
            self.assertTrue(context.native_handoff_document)
            self.assertTrue(context.profile_available)
            self.assertEqual(context.profile_dashboard_csrf,"dashboard-csrf")
        self.assertEqual(self.no_store, 6)
        self.assertEqual(self.handoff_mark_count, 6)

    def test_nonadmin_forbidden_directory_and_groups(self):
        for role in ("User", "Quản trị bếp", ""):
            self.set_role(role)
            for page in ("directory", "groups", "catalog"):
                with self.assertRaises(Redirect):
                    self.mod.get_page_context(SimpleNamespace(), page)
                self.assertEqual(self.frappe.flags.redirect_location, "/trang-chu")
        self.assertEqual(self.handoff_mark_count, 0)

    def test_kitchen_report_and_guest_personal_only(self):
        self.set_role("Quản trị bếp")
        c=SimpleNamespace()
        self.mod.get_page_context(c,"reports")
        self.assertTrue(c.event_kitchen)
        self.assertFalse(c.event_admin)
        self.assertTrue(c.native_handoff_document)
        self.set_role("")
        c=SimpleNamespace()
        self.mod.get_page_context(c,"events")
        self.assertEqual(c.title,"Giấy mời của tôi | Hệ thống quản lý hội nghị")
        self.assertTrue(c.native_handoff_document)
        with self.assertRaises(Redirect):
            self.mod.get_page_context(SimpleNamespace(),"reports")

    def test_no_principal_or_csrf_or_ineligible_fails_closed(self):
        self.principal=None
        with self.assertRaises(Redirect):
            self.mod.get_page_context(SimpleNamespace(),"events")
        self.set_role("Admin",False)
        with self.assertRaises(Redirect):
            self.mod.get_page_context(SimpleNamespace(),"events")
        self.set_role("Admin")
        self.csrf=""
        with self.assertRaises(Redirect):
            self.mod.get_page_context(SimpleNamespace(),"events")
        self.assertEqual(self.handoff_mark_count, 0)
        self.auth.deep_entry.assert_not_called()

    def test_direct_page_without_current_csrf_starts_exact_verified_entry_once(self):
        self.auth.login_available.return_value=True
        self.principal=None
        with self.assertRaises(Redirect) as failure:
            self.mod.get_page_context(SimpleNamespace(),"events")
        self.assertEqual(failure.exception.args,(302,))
        self.assertEqual(self.frappe.flags.redirect_location,"/synthetic-oauth-entry")
        self.auth.deep_entry.assert_called_once_with("events")
        self.auth.deep_entry.reset_mock()
        self.set_role("User")
        with self.assertRaises(Redirect):self.mod.get_page_context(SimpleNamespace(),"directory")
        self.assertEqual(self.frappe.flags.redirect_location,"/trang-chu")
        self.auth.deep_entry.assert_not_called()
        self.assertEqual(self.handoff_mark_count,0)

    def test_no_arbitrary_website_page(self):
        with self.assertRaises(DoesNotExist):
            self.mod.get_page_context(SimpleNamespace(),"bad-path")


if __name__ == "__main__":
    unittest.main()
