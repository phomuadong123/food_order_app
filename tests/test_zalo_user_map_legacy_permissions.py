"""Offline regression checks for the retained Zalo User Map Desk authority."""

import ast
import json
import re
import unittest
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1] / "food_order_app"


def load_function(relative, name, context):
    tree = ast.parse((ROOT / relative).read_text(encoding="utf-8-sig"))
    node = next(item for item in tree.body if isinstance(item, ast.FunctionDef) and item.name == name)
    from food_order_app import person_names
    context.setdefault("person_names",person_names)
    exec(compile(ast.Module(body=[node], type_ignores=[]), relative, "exec"), context)
    return context[name]


class ZaloUserMapLegacyPermissionsTests(unittest.TestCase):
    def test_business_role_changes_require_system_manager_not_desk_maintenance(self):
        session = SimpleNamespace(user="desk@example.test")
        for roles, expected in (
            (["System Manager"], True),
            (["Lunch Management"], False),
            (["User"], False),
            (["Quản trị bếp"], False),
            (["Admin"], False),
        ):
            with self.subTest(roles=roles):
                check = load_function(
                    "food_order_app/doctype/zalo_user_map/zalo_user_map.py",
                    "_can_change_map_authority",
                    {"frappe": SimpleNamespace(session=session, get_roles=lambda _user, current=roles: current)},
                )
                self.assertIs(check(), expected)

    def test_guest_cannot_change_map_authority(self):
        check = load_function(
            "food_order_app/doctype/zalo_user_map/zalo_user_map.py",
            "_can_change_map_authority",
            {"frappe": SimpleNamespace(session=SimpleNamespace(user="Guest"), get_roles=lambda _user: ["Lunch Management"])},
        )
        self.assertFalse(check())

    @staticmethod
    def policy(can_change, *, flag=True):
        source = "food_order_app/doctype/zalo_user_map/zalo_user_map.py"
        tree = ast.parse((ROOT / source).read_text(encoding="utf-8-sig"))
        nodes = [n for n in tree.body if isinstance(n, (ast.ClassDef, ast.FunctionDef))
                 and n.name != "_can_change_map_authority"]
        audit = []

        def fail(message, cls):
            raise cls(message)

        class Doc:
            def __init__(self, state, previous):
                self.name = "SYNTHETIC-MAP"
                self.flags = SimpleNamespace()
                self.state = state
                self.previous = previous

            def get(self, key):
                return self.state.get(key)

            def get_doc_before_save(self):
                return self.previous

        ctx = {"Document": Doc, "frappe": SimpleNamespace(throw=fail, PermissionError=PermissionError),
               "_can_change_map_authority": lambda: can_change, "lunch_extensions_enabled": lambda: flag,
               "write_audit": lambda **kwargs: audit.append(kwargs), "revoke_map_sessions": lambda names: None}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), source, "exec"), ctx)
        return ctx["ZaloUserMap"], audit

    def test_normal_fields_do_not_confer_business_authority(self):
        profile = {"roles": "User", "is_active": 0, "oa_follower": 0, "zalo_id": "SYNTHETIC-A"}
        doc, audit = self.policy(False)
        for current, prior in ((profile, None), ({**profile, "full_name": "QA B"}, profile)):
            record = doc(current, prior)
            record.validate()
            record.on_update()
        self.assertEqual(audit, [])

    def test_authority_fields_require_authorized_desk_operator(self):
        profile = {"roles": "User", "is_active": 0, "oa_follower": 0, "zalo_id": "SYNTHETIC-A"}
        for field, value in (("roles","Admin"),("is_active",1),("oa_follower",1),("zalo_id","SYNTHETIC-B")):
            with self.subTest(field=field):
                current = {**profile, field: value}
                doc, audit = self.policy(False)
                with self.assertRaises(PermissionError):
                    doc(current, profile).validate()
                self.assertFalse(audit)
                doc, audit = self.policy(True)
                record = doc(current, profile)
                record.validate()
                record.on_update()
                self.assertEqual(len(audit), 1)
                self.assertNotIn("SYNTHETIC-A", str(audit[0]["details"]))
                self.assertNotIn("SYNTHETIC-B", str(audit[0]["details"]))

    def test_lifecycle_and_sharing_are_scoped_to_record_authority(self):
        for values in ({"roles":"Admin"},{"roles":"Quản trị bếp"},{"is_active":1},{"oa_follower":1}):
            with self.subTest(fields=tuple(values)):
                doc, audit = self.policy(False)
                for action in (lambda r: r.validate(), lambda r: r.on_trash(),
                               lambda r: r.validate_share({"read":1}),lambda r: r.before_rename("A","B")):
                    with self.assertRaises(PermissionError):
                        action(doc(values, None))
                self.assertEqual(audit, [])
                doc, audit = self.policy(True)
                record = doc(values, None)
                record.validate()
                record.on_update()
                record.validate_share({"read":1})
                record.before_rename("A","B")
                record.after_rename("A","B")
                record.on_trash()
                self.assertEqual(len(audit), 4)
                record.before_rename("A","B",merge=True)

        doc, audit = self.policy(False)
        ordinary = doc({"roles":"User","is_active":"0","oa_follower":"0"}, None)
        ordinary.on_trash()
        ordinary.validate_share({"read":1})
        self.assertEqual(audit, [])

    def test_feature_off_keeps_guard_without_extension_table_access(self):
        cls, audit = self.policy(True, flag=False)
        record = cls({"roles":"Admin"}, {"roles":"User"})
        record.validate()
        record.on_update()
        record.validate_share({"read":1})
        self.assertEqual(audit, [])
        cls, _ = self.policy(False, flag=False)
        with self.assertRaises(PermissionError):
            cls({"roles":"Admin"}, {"roles":"User"}).validate()

    def test_system_administrator_is_distinct_from_zalo_business_admin(self):
        session = SimpleNamespace(user="Administrator")
        check = load_function("food_order_app/doctype/zalo_user_map/zalo_user_map.py", "_can_change_map_authority",
                              {"frappe": SimpleNamespace(session=session, get_roles=lambda _user: [])})
        self.assertTrue(check())

    def test_remove_share_only_checks_maps_and_audits_protected_records(self):
        source = "food_order_app/doctype/zalo_user_map/zalo_user_map.py"
        checks, lookups, events = [], [], []
        record = {"roles": "Admin"}
        def lookup(doctype, name):
            lookups.append((doctype, name))
            return record
        ctx = {"frappe": SimpleNamespace(get_doc=lookup), "_protected": lambda r: r["roles"] == "Admin",
               "_require_authority": lambda: checks.append(1), "_audit_map": lambda *args: events.append(args)}
        remove = load_function(source, "guard_removed_share", ctx)
        remove({"share_doctype":"Other"})
        self.assertFalse(lookups)
        remove({"share_doctype":"Zalo User Map", "share_name":"SYNTHETIC-MAP"})
        self.assertEqual((len(checks), len(events)), (1, 1))
        self.assertEqual(events[0][1], "Zalo User Map Sharing Removed")

    def test_reassignment_revokes_all_scopes_even_with_optional_audit_off(self):
        from unittest.mock import Mock
        path = "lunch_extensions/vote_auth.py"
        db = Mock()
        revoke = load_function(path, "revoke_map_sessions", {"frappe": SimpleNamespace(db=db)})
        revoke(["MAP-B", "MAP-A", "MAP-B"])
        sql, args = db.sql.call_args.args
        self.assertEqual(args, ("MAP-A","MAP-B"))
        self.assertIn("SET status = 'Revoked'", sql)
        self.assertIn("'Pending', 'Authenticated'", sql)
        self.assertNotIn("provider", sql)
        db.commit.assert_not_called()
        cls, _ = self.policy(True, flag=False)
        called = Mock()
        cls.on_update.__globals__["revoke_map_sessions"] = called
        doc = cls({"roles":"User","is_active":1,"zalo_id":"SYNTHETIC-B"},
                  {"roles":"User","is_active":1,"zalo_id":"SYNTHETIC-A"})
        doc.validate()
        doc.on_update()
        called.assert_called_once_with(["SYNTHETIC-MAP"])
        doc.after_rename("OLD","NEW",merge=True)
        called.assert_called_with(["OLD","NEW"])

    def test_issuance_rechecks_verified_provider_identity_after_map_lock(self):
        from unittest.mock import Mock
        path = "lunch_extensions/vote_auth.py"
        db = Mock()
        db.sql.return_value = [("SYNTHETIC-B",)]
        def deny(message, cls):
            raise cls(message)
        lock = load_function(path, "_lock_session_owner",
                             {"frappe":SimpleNamespace(db=db,throw=deny,PermissionError=PermissionError)})
        for provider in ("Zalo OAuth callback", "Zalo payment OAuth callback"):
            with self.subTest(provider=provider):
                for stale in (None, "SYNTHETIC-A"):
                    with self.assertRaises(PermissionError):
                        lock("MAP",provider,stale)
                lock("MAP",provider,"SYNTHETIC-B")
                query, params = db.sql.call_args.args
                self.assertIn("FOR UPDATE", query)
                self.assertEqual(params, ("MAP",))
        db.sql.return_value = []
        with self.assertRaises(PermissionError):
            lock("MAP","Zalo OAuth callback","SYNTHETIC-B")

    def test_payment_screen_reads_business_role_from_verified_map_not_desk_role(self):
        source = "payment.py"
        frappe = SimpleNamespace(whitelist=lambda **kwargs: (lambda fn: fn))
        for role, allowed in (("Admin", True), ("Quản trị bếp", False), ("User", False),
                              ("System Manager", False), ("Lunch Management", False)):
            with self.subTest(zalo_map_role=role):
                ctx = {"frappe": frappe, "_verified_payment_id": lambda supplied: "SYNTHETIC-VERIFIED",
                       "get_zalo_user_data":lambda identity: SimpleNamespace(roles=role,full_name="QA")}
                self.assertEqual(load_function(source, "check_zalo_admin", ctx)()["is_admin"], allowed)

    def test_mutation_locks_map_then_rechecks_current_authenticated_owner(self):
        from unittest.mock import Mock
        db = Mock()
        ctx = {"frappe":SimpleNamespace(db=db), "_request_cookie":lambda _: "synthetic-cookie",
               "_digest":lambda _: "synthetic-digest", "DOCTYPE":"Vote Auth Session","TOKEN_COOKIE":"synthetic-token-cookie","CSRF_COOKIE":"synthetic-csrf-cookie"}
        ctx["re"] = re
        for name in ("_legacy_provider_name_allowed", "_legacy_provider_allowed"):
            load_function("lunch_extensions/vote_auth.py", name, ctx)
        current = load_function("lunch_extensions/vote_auth.py", "_current_session_row", ctx)
        # The first (non-authoritative) snapshot had an owner but the current
        # row has already been revoked during reassignment.
        db.sql.side_effect = [[("QA-OLD","Zalo OAuth callback")],[("QA-OLD",)],[]]
        self.assertIsNone(current(for_update=True))
        hint, map_lock, auth_lock = db.sql.call_args_list
        self.assertNotIn("FOR UPDATE", hint.args[0])
        self.assertIn("tabZalo User Map", map_lock.args[0])
        self.assertIn("FOR UPDATE", map_lock.args[0])
        self.assertIn("FOR UPDATE", auth_lock.args[0])
        self.assertIn("auth.status = 'Authenticated'", auth_lock.args[0])
        self.assertIn("auth.zalo_user = %s", auth_lock.args[0])
        self.assertEqual(auth_lock.args[1], ("synthetic-digest", "QA-OLD"))
        db.commit.assert_not_called()

    def test_lunch_management_retains_complete_legacy_doctype_permissions(self):
        payload = json.loads((ROOT / "food_order_app/doctype/zalo_user_map/zalo_user_map.json").read_text(encoding="utf-8-sig"))
        permission = next(item for item in payload["permissions"] if item["role"] == "Lunch Management")
        for action in ("read", "create", "write", "delete", "share"):
            self.assertEqual(permission.get(action), 1, action)


if __name__ == "__main__":
    unittest.main()
