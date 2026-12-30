"""Offline regressions for public Vote authorization boundaries."""

import ast
import unittest
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace
from test_vptutq_release import functions, ClaimFields


ROOT = Path(__file__).resolve().parents[1] / "food_order_app"


def function(relative, name, context):
    tree = ast.parse((ROOT / relative).read_text(encoding="utf-8-sig"))
    node = next(item for item in tree.body if isinstance(item, ast.FunctionDef) and item.name == name)
    node.decorator_list = []
    from food_order_app import person_names
    context.setdefault("person_names",person_names)
    exec(compile(ast.Module(body=[node], type_ignores=[]), relative, "exec"), context)
    return context[name]


class PublicVoteBoundaryTests(unittest.TestCase):
    def test_only_zalo_map_business_roles_unlock_conference_management(self):
        capabilities = function(
            "conference/access.py", "capabilities",
            {"role": lambda user: getattr(user, "roles", "") if user else "",
             "MANAGER_ROLES": frozenset({"Admin", "Quản trị bếp"})},
        )

        self.assertEqual(capabilities(None), {"office": False, "kitchen": False})
        self.assertEqual(capabilities(SimpleNamespace(roles="System Manager")),
                         {"office": False, "kitchen": False})
        self.assertEqual(capabilities(SimpleNamespace(roles="Lunch Management")),
                         {"office": False, "kitchen": False})
        self.assertEqual(capabilities(SimpleNamespace(roles="Admin")),
                         {"office": True, "kitchen": True})
        self.assertEqual(capabilities(SimpleNamespace(roles="Quản trị bếp")),
                         {"office": False, "kitchen": True})

    def test_office_catalog_tools_follow_signed_scope_not_hostname(self):
        demo_modules = {
            "food_order_app.demo_access": SimpleNamespace(canonicalize_page=lambda: None),
            "food_order_app.conference.demo": SimpleNamespace(DEMO_ACCOUNTS={}, conference_demo_request=lambda: False),
        }
        for office, presentation, expected in [
            (True, None, True), (True, {"scope": "conference"}, False), (False, None, False),
            (False, {"scope": "conference"}, False),
        ]:
            with self.subTest(office=office, presentation=bool(presentation)), patch.dict("sys.modules", demo_modules):
                ctx = SimpleNamespace()
                frappe = SimpleNamespace(flags=SimpleNamespace(vptutq_presentation=presentation),
                                         form_dict={}, sessions=SimpleNamespace(get_csrf_token=lambda: None))
                access = SimpleNamespace(principal=lambda: object(), capabilities=lambda _: {"office": office, "kitchen": True},
                                         name_of=lambda _: "Test", greeting_name_of=lambda _: "Test", no_store=lambda: None, auth_path=lambda **_: None)
                get_context = function("www/com_hoi_nghi.py", "get_context",
                                       {"frappe": frappe, "brand": lambda: {}, "access": access})
                get_context(ctx)
                self.assertIs(ctx.full_agency_tools, expected)

    def test_nonproduction_mode_delegates_to_strict_qa_identity_check(self):
        calls = []
        def require_qa(*args):
            calls.append(args)
            raise PermissionError("denied")
        derive_id = function("verified_web.py", "derive_id",
                             {"strict_web_enabled": lambda: False, "_qa_daily_id": require_qa})
        with self.assertRaises(PermissionError):
            derive_id("daily", "session", supplied="unknown", mutation=True)
        self.assertEqual(calls, [("daily", "session", "unknown", True)])

    def test_configured_site_only_accepts_identity_matching_current_native_scope(self):
        request = SimpleNamespace(args=ClaimFields({"zalo_id": "forged-zalo-id"}), form=ClaimFields(), is_json=False)
        derive_id = functions(
            "verified_web.py", {"derive_id", "_explicit_id_claim"},
            {"strict_web_enabled": lambda: True, "frappe": SimpleNamespace(local=SimpleNamespace(request=request)),
             "_deny": lambda: (_ for _ in ()).throw(PermissionError("denied")),
             "require_profile": lambda *_args, **_kwargs: SimpleNamespace(zalo_id="server-issued")},
        )["derive_id"]
        with self.assertRaises(PermissionError):
            derive_id("daily", "session", supplied="forged-zalo-id")
        request.args = ClaimFields({"zalo_id": "server-issued"})
        self.assertEqual(derive_id("daily", "session", supplied="server-issued"), "server-issued")
        request.args = ClaimFields()
        self.assertEqual(derive_id("daily", "session"), "server-issued")


if __name__ == "__main__":
    unittest.main()
