"""Offline regressions for public Vote authorization boundaries."""

import ast
import unittest
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1] / "food_order_app"


def function(relative, name, context):
    tree = ast.parse((ROOT / relative).read_text(encoding="utf-8-sig"))
    node = next(item for item in tree.body if isinstance(item, ast.FunctionDef) and item.name == name)
    node.decorator_list = []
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

    def test_non_demo_site_never_uses_a_supplied_url_identity(self):
        denied = []

        def deny():
            denied.append(True)
            raise PermissionError("denied")

        derive_id = function(
            "verified_web.py", "derive_id",
            {"strict_web_enabled": lambda: False, "isolated_demo": lambda: False,
             "_deny": deny, "require_profile": lambda **_: self.fail("must not read a profile")},
        )
        with self.assertRaises(PermissionError):
            derive_id("daily", "session", supplied="forged-zalo-id")
        self.assertEqual(denied, [True])

    def test_isolated_qa_keeps_only_the_legacy_compatibility_branch(self):
        derive_id = function(
            "verified_web.py", "derive_id",
            {"strict_web_enabled": lambda: False, "isolated_demo": lambda: True,
             "_deny": lambda: self.fail("isolated QA should retain compatibility"),
             "require_profile": lambda **_: self.fail("strict auth is off")},
        )
        self.assertEqual(derive_id("daily", "session", supplied="qa-zalo-id"), "qa-zalo-id")

    def test_configured_site_rejects_identity_even_when_one_is_supplied(self):
        derive_id = function(
            "verified_web.py", "derive_id",
            {"strict_web_enabled": lambda: True, "isolated_demo": lambda: False,
             "_deny": lambda: (_ for _ in ()).throw(PermissionError("denied")),
             "require_profile": lambda *_args, **_kwargs: SimpleNamespace(zalo_id="server-issued")},
        )
        with self.assertRaises(PermissionError):
            derive_id("daily", "session", supplied="forged-zalo-id")
        self.assertEqual(derive_id("daily", "session"), "server-issued")


if __name__ == "__main__":
    unittest.main()
