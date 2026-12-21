"""Offline matrix checks for the optional lunch-extension boundary."""

import ast
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1] / "food_order_app"


def function(relative, name, context):
    tree = ast.parse((ROOT / relative).read_text(encoding="utf-8-sig"))
    node = next(item for item in tree.body if isinstance(item, ast.FunctionDef) and item.name == name)
    node.decorator_list = []
    exec(compile(ast.Module(body=[node], type_ignores=[]), relative, "exec"), context)
    return context[name]


class LunchExtensionFeatureMatrixTests(unittest.TestCase):
    def test_flag_is_explicit_and_fail_closed(self):
        enabled = function(
            "lunch_extensions/feature_flags.py", "lunch_extensions_enabled",
            {"os": os, "ENVIRONMENT_VARIABLE": "LUNCH_EXTENSIONS_ENABLED"},
        )
        for value in (None, "", "off", "ONN", "1", "true"):
            with self.subTest(value=value):
                environment = {} if value is None else {"LUNCH_EXTENSIONS_ENABLED": value}
                with patch.dict(os.environ, environment, clear=True):
                    self.assertFalse(enabled())
        for value in ("on", "ON", " On "):
            with self.subTest(value=value), patch.dict(os.environ, {"LUNCH_EXTENSIONS_ENABLED": value}, clear=True):
                self.assertTrue(enabled())

    def test_disabled_capability_does_not_evaluate_a_role_or_identity(self):
        capability = function(
            "lunch_extensions/requests.py", "get_extension_capability",
            {
                "lunch_extensions_enabled": lambda: False,
                "get_current_requester_principal": lambda **_: self.fail("identity must not be evaluated while off"),
                "can_manage_lunch_extensions": lambda: self.fail("role must not be evaluated while off"),
                "frappe": SimpleNamespace(),
            },
        )
        self.assertEqual(capability(), {
            "enabled": False, "authenticated": False, "can_request": False, "can_manage": False,
        })

    def test_enabled_vote_business_roles_have_only_the_expected_manager_access(self):
        tree = ast.parse((ROOT / "lunch_extensions/permissions.py").read_text(encoding="utf-8-sig"))
        manager_roles_call = next(
            node.value for node in tree.body
            if isinstance(node, ast.Assign) and any(getattr(target, "id", None) == "MANAGER_ROLES" for target in node.targets)
        )
        manager_roles = ast.literal_eval(manager_roles_call.args[0])
        expected = {
            "User": False,
            "Quản trị bếp": True,
            "Admin": True,
            # Desk roles retain Zalo User Map maintenance but do not become a
            # Vote manager until their current map role is Admin/Kitchen.
            "Lunch Management": False,
            "System Manager": False,
        }
        for role, can_manage in expected.items():
            with self.subTest(role=role):
                self.assertEqual(role in manager_roles, can_manage)

    def test_vote_template_keeps_legacy_markup_and_gates_extension_assets(self):
        template = (ROOT / "www/vote.html").read_text(encoding="utf-8-sig")
        self.assertIn('{% if lunch_extensions_enabled %}\n<link rel="stylesheet" href="/assets/food_order_app/css/lunch_extensions_vote.css', template)
        self.assertIn('{% if lunch_extensions_enabled %}\n<aside id="lunch-extension-root"', template)
        self.assertIn('{% if lunch_extensions_enabled %}\n<script src="/assets/food_order_app/js/lunch_extensions_vote.js', template)
        self.assertIn('<script src="/js/vote.js"', template)


if __name__ == "__main__":
    unittest.main()
