"""Regression for signed personal transaction-history error disclosure (offline)."""
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
import sys

from test_vptutq_release import functions, ClaimFields


class TransactionHistorySecurityTests(unittest.TestCase):
    def setUp(self):
        self.when = datetime(2026, 12, 24, 8)
        self.request = NS(method="GET", headers={}, args=ClaimFields(), form=ClaimFields(), is_json=False)
        self.row = NS(provider="Zalo OAuth callback", status="Authenticated", zalo_user="owner",
                      lunch_session="lunch", vote_expires_at=self.when + timedelta(hours=1), is_active=1)
        self.person = NS(zalo_id="verified-owner", is_active=1, roles="User")
        self.origin_ok = True
        self.messages = []
        self.db = Mock()
        self.db.get_value.side_effect = self.get_value
        self.transactions = [{"transaction_type_vn": "Nạp tiền", "amount": 12000,
                              "user_real_name": "Synthetic owner", "display_description": "Synthetic history"}]
        self.db.sql.side_effect = [[(1,)], self.transactions]
        self.frappe = NS(local=NS(request=self.request), session=NS(user="Guest"),
                         db=self.db, PermissionError=PermissionError,
                         throw=self.deny, clear_messages=Mock(side_effect=self.messages.clear))
        self.logger = Mock()
        self.no_store = Mock()
        self.web = functions("verified_web.py", {"require_profile", "derive_id", "_explicit_id_claim", "_deny"}, {
            "frappe": self.frappe, "DAILY_PROVIDER": "Zalo OAuth callback",
            "PAYMENT_PROVIDER": "Zalo payment OAuth callback", "strict_web_enabled": lambda: True,
            "production_origin": lambda: "https://stage.example.test", "now_datetime": lambda: self.when,
            "access": NS(no_store=self.no_store, profile=lambda owner, **_: self.person if owner == "owner" else None),
            "vote_auth": NS(is_vote_oauth_origin=lambda _: self.origin_ok,
                            _current_session_row=lambda **_: self.row),
        })
        self.history = functions("api.py", {"get_my_session_transactions"}, {
            "frappe": self.frappe, "logger": self.logger, "traceback": __import__("traceback"),
        })["get_my_session_transactions"]

    @staticmethod
    def deny(message, error):
        raise error(message)

    def get_value(self, doctype, filters, field, **kwargs):
        if doctype == "Zalo User Map" and field == "name":
            self.assertEqual(filters, {"zalo_id": "verified-owner"})
            return "owner"
        if doctype == "Zalo User Map":
            self.assertEqual(filters, "owner")
            return {"full_name": "Synthetic owner"}
        if doctype == "Lunch Wallet":
            self.assertEqual(filters, {"zalo_user": "owner"})
            return 132000
        self.fail("Unexpected lookup")

    def call(self, **kwargs):
        with patch.dict(sys.modules, {"food_order_app.verified_web": NS(derive_id=self.web["derive_id"])}):
            return self.history(**{"session": "lunch", **kwargs})

    def assert_safe_failure(self, result, error_type):
        self.assertEqual(result, {"success": False,
                                  "message": "Không tải được lịch sử giao dịch. Vui lòng thử lại."})
        self.frappe.clear_messages.assert_called_once_with()
        self.assertEqual(self.messages, [])
        self.logger.error.assert_called_once_with("[GET_MY_SESSION_TRANSACTIONS] failed; error_type=%s", error_type)
        self.db.commit.assert_not_called()
        self.db.set_value.assert_not_called()

    def test_database_failure_does_not_expose_exception_or_queued_server_message(self):
        sentinel = "PRIVATE_SQL_PATH_TOKEN_AND_PERSON"
        def fault(*args, **kwargs):
            self.messages.append(sentinel)
            raise RuntimeError(sentinel)
        self.db.sql.side_effect = fault
        result = self.call()
        self.assert_safe_failure(result, "RuntimeError")
        self.assertNotIn(sentinel, repr(result) + repr(self.logger.mock_calls))

    def test_invalid_pagination_does_not_expose_internal_trace_or_input(self):
        for field in ("page", "page_size"):
            with self.subTest(field=field):
                self.setUp()
                self.assert_safe_failure(self.call(**{field: "PRIVATE_INVALID_INPUT"}), "ValueError")
                self.db.sql.assert_not_called()

    def test_success_payload_filter_and_pagination_remain_self_scoped_for_every_role(self):
        for role in ("User", "Admin", "Quản trị bếp", "System Manager"):
            with self.subTest(role=role):
                self.setUp()
                self.person.roles = role
                self.frappe.session.user = "Administrator" if role == "System Manager" else "Guest"
                result = self.call(from_date="2026-12-01", to_date="2026-12-24", page=2, page_size=1000)
                self.assertEqual(result, {"success": True, "data": self.transactions,
                                         "voter_name": "Synthetic owner", "wallet_balance": 132000.0,
                                         "real_name":"","zalo_name":"Synthetic owner","display_name":"Tên Zalo: Synthetic owner","name_source":"zalo",
                                         "page": 2, "page_size": 100, "total": 1})
                self.assertEqual(result["data"][0]["display_name"],"Tên Zalo: Synthetic owner")
                self.assertEqual(self.db.sql.call_count, 2)
                count, rows = self.db.sql.call_args_list
                self.assertIn("t.zalo_user = %s", count.args[0])
                self.assertIn("t.zalo_user = %s", rows.args[0])
                self.assertEqual(count.args[1], ("owner", "2026-12-01", "2026-12-24"))
                self.assertEqual(rows.args[1], ("owner", "2026-12-01", "2026-12-24", 100, 100))
                self.logger.error.assert_not_called()
                self.no_store.assert_called_once_with()
                self.db.commit.assert_not_called()

    def test_bad_cookie_role_session_origin_and_caller_identity_denied_before_history_query(self):
        for failure in ("no-cookie", "frappe-admin-alone", "expired", "wrong-session", "spoofed-id",
                        "wrong-provider", "inactive", "post", "wrong-origin"):
            with self.subTest(failure=failure):
                self.setUp()
                kwargs = {}
                if failure in {"no-cookie", "frappe-admin-alone"}:
                    self.row = None
                    if failure == "frappe-admin-alone": self.frappe.session.user = "Administrator"
                elif failure == "expired": self.row.vote_expires_at = self.when
                elif failure == "wrong-session": kwargs["session"] = "other-meal"
                elif failure == "spoofed-id":
                    kwargs["zalo_id"] = "another-person"
                    self.request.args = ClaimFields({"zalo_id": "another-person"})
                elif failure == "wrong-provider": self.row.provider = "Zalo payment OAuth callback"
                elif failure == "inactive": self.person.is_active = 0
                elif failure == "post": self.request.method = "POST"
                elif failure == "wrong-origin": self.origin_ok = False
                with self.assertRaises(PermissionError):
                    self.call(**kwargs)
                self.db.get_value.assert_not_called()
                self.db.sql.assert_not_called()
                self.logger.error.assert_not_called()
                self.frappe.clear_messages.assert_not_called()


if __name__ == "__main__":
    unittest.main()
