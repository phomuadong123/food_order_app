"""Offline regression checks for the retained Zalo User Map Desk authority."""

import ast
import json
import unittest
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1] / "food_order_app"


def load_function(relative, name, context):
    tree = ast.parse((ROOT / relative).read_text(encoding="utf-8-sig"))
    node = next(item for item in tree.body if isinstance(item, ast.FunctionDef) and item.name == name)
    exec(compile(ast.Module(body=[node], type_ignores=[]), relative, "exec"), context)
    return context[name]


class ZaloUserMapLegacyPermissionsTests(unittest.TestCase):
    def test_only_established_desk_roles_can_manage_the_map(self):
        session = SimpleNamespace(user="desk@example.test")
        for roles, expected in (
            (["System Manager"], True),
            (["Lunch Management"], True),
            (["User"], False),
            (["Quản trị bếp"], False),
            (["Admin"], False),
        ):
            with self.subTest(roles=roles):
                check = load_function(
                    "food_order_app/doctype/zalo_user_map/zalo_user_map.py",
                    "_can_manage_zalo_user_map",
                    {"frappe": SimpleNamespace(session=session, get_roles=lambda _user, current=roles: current)},
                )
                self.assertIs(check(), expected)

    def test_guest_cannot_manage_the_map(self):
        check = load_function(
            "food_order_app/doctype/zalo_user_map/zalo_user_map.py",
            "_can_manage_zalo_user_map",
            {"frappe": SimpleNamespace(session=SimpleNamespace(user="Guest"), get_roles=lambda _user: ["Lunch Management"])},
        )
        self.assertFalse(check())

    def test_lunch_management_retains_complete_legacy_doctype_permissions(self):
        payload = json.loads((ROOT / "food_order_app/doctype/zalo_user_map/zalo_user_map.json").read_text(encoding="utf-8-sig"))
        permission = next(item for item in payload["permissions"] if item["role"] == "Lunch Management")
        for action in ("read", "create", "write", "delete", "share"):
            self.assertEqual(permission.get(action), 1, action)


if __name__ == "__main__":
    unittest.main()
