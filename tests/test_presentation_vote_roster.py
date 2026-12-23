"""Regression coverage for the synthetic QA roster and its real Vote entry."""
import ast
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1] / "food_order_app"


def roster_function(frappe):
    source = ast.parse((ROOT / "api.py").read_text(encoding="utf-8"))
    node = next(item for item in source.body if getattr(item, "name", "") == "get_session_votes")
    node.decorator_list = []
    context = dict(frappe=frappe, strict_web_enabled=lambda: False,
                   datetime=datetime, timedelta=timedelta, getdate=lambda value: value)
    exec(compile(ast.Module([node], []), "api.py", "exec"), context)
    return context["get_session_votes"]


class PresentationRosterTests(unittest.TestCase):
    def lookup(self, role):
        db = Mock()
        db.sql.return_value = [{"voter_name": "Người đăng ký"}]
        frappe = SimpleNamespace(flags=SimpleNamespace(vptutq_presentation=True), db=db,
                                 get_doc=lambda *args: SimpleNamespace(date=date(2026, 12, 23)))
        actor = SimpleNamespace(roles=role, name="actor")
        caller = Mock(return_value=actor)
        registry = {"grants": {
            "same": {"scope": "daily", "session": "lunch", "user": "other"},
            "other-meal": {"scope": "daily", "session": "dinner", "user": "unrelated"},
            "other-scope": {"scope": "conference", "session": "lunch", "user": "delegate"},
        }}
        modules = {"food_order_app.demo_access": SimpleNamespace(get_registry=lambda: registry),
                   "food_order_app.demo_vote": SimpleNamespace(_identity=caller),
                   "food_order_app.lunch_extensions.permissions": SimpleNamespace(MANAGER_ROLES={"Admin", "Quản trị bếp"})}
        with patch.dict(sys.modules, modules):
            result = roster_function(frappe)("lunch")
        caller.assert_called_once_with("lunch")
        self.assertTrue(result["success"])
        query, args = db.sql.call_args.args
        return query, args

    def test_user_reads_only_own_rows(self):
        query, args = self.lookup("User")
        self.assertIn("lo.zalo_user = %s", query)
        self.assertEqual(args[-3:], ("lunch", "actor", "actor"))

    def test_manager_reads_only_granted_daily_participants_in_same_session(self):
        for role in ("Admin", "Quản trị bếp"):
            with self.subTest(role=role):
                query, args = self.lookup(role)
                self.assertIn("lo.zalo_user IN %s", query)
                self.assertEqual(args[-1], ("actor", "other"))

    def test_grant_entry_uses_existing_read_route(self):
        template = (ROOT / "www/vote.html").read_text(encoding="utf-8")
        self.assertIn('method === "get_session_votes" ? "/api/method/food_order_app.api.get_session_votes"', template)
        self.assertIn('scopedVoteCall("get_session_votes", { session })', template)
