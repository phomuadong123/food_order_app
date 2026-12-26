"""Offline tests of ordinary daily Vote and Cancel business bounds."""
import builtins
import sqlite3
import unittest
from collections import defaultdict
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

from test_vptutq_release import functions


class DailyVoteBoundsTests(unittest.TestCase):
    def setUp(self):
        day = datetime(2026, 12, 21)
        self.session = SimpleNamespace(status="Open", start_date=day.replace(hour=7), end_date=day.replace(hour=10))
        self.clock = day.replace(hour=8)
        self.price = 30000
        self.reversals = []
        self.orders = []
        self.transactions = []
        self.commits = 0
        self.write_times = []
        self.locks_and_writes = []
        self.wallets = [SimpleNamespace(name="wallet", zalo_user="mock-user", balance=90000)]
        self.logger = Mock()
        self.messages = []
        self.db = SimpleNamespace(get_value=Mock(side_effect=self.get_value), sql=Mock(side_effect=self.sql),
                                  set_value=self.set_value, commit=self.commit, rollback=Mock())
        self.frappe = SimpleNamespace(
            db=self.db, get_doc=self.get_doc, get_all=Mock(side_effect=self.active_orders),
            log_error=Mock(), get_traceback=lambda: "PRIVATE SQL PAYLOAD",
            throw=self.throw, clear_messages=Mock(side_effect=self.messages.clear), utils=SimpleNamespace(
                now=lambda: self.clock, format_datetime=lambda dt, _: self.get_datetime(dt).strftime("%H:%M %d/%m/%Y")))
        self.identity = Mock(return_value="mock-zalo")
        wallet_helpers = functions("lunch_extensions/orders.py", {"_lock_wallets"}, {
            "frappe": self.frappe, "defaultdict": defaultdict,
        })
        native_import = builtins.__import__

        def isolated_import(name, *args, **kwargs):
            if name == "food_order_app.verified_web":
                return SimpleNamespace(derive_id=self.identity)
            if name == "food_order_app.lunch_extensions.orders":
                return SimpleNamespace(_lock_wallets=wallet_helpers["_lock_wallets"])
            return native_import(name, *args, **kwargs)

        self.api = functions("api.py", {"_daily_vote_quantity", "_daily_vote_window", "vote", "cancel_vote"}, {
            "frappe": self.frappe, "logger": self.logger, "traceback": Mock(), "MAX_DAILY_VOTE_QUANTITY": 10,
            "now": lambda: self.clock, "now_datetime": lambda: self.clock, "get_datetime": self.get_datetime,
            "__builtins__": {**vars(builtins), "__import__": isolated_import},
        })

    def throw(self, message):
        self.messages.append(message)
        raise RuntimeError(message)

    @staticmethod
    def get_datetime(value):
        return datetime.fromisoformat(value) if isinstance(value, str) else value

    def get_value(self, doctype, filters, field, **kwargs):
        if doctype == "Zalo User Map":
            return {"name": "mock-user", "is_active": 1}[field]
        if doctype == "Lunch Wallet":
            return {"name": "wallet", "balance": 90000}[field]
        if doctype == "Lunch Menu Item":
            return self.price
        raise AssertionError((doctype, field))

    def sql(self, query, *_args, **_kwargs):
        if "Lunch Session Menu" in query:
            return [SimpleNamespace(price=self.price)]
        if "FROM `tabLunch Wallet`" in query:
            self.assertIn("FOR UPDATE", query)
            self.assertEqual(_args[0], ("mock-user",))
            self.locks_and_writes.append("wallet-lock")
            return self.wallets
        if "FROM `tabTransaction`" in query:
            self.assertIn("FOR UPDATE", query)
            self.locks_and_writes.append("ledger-lock")
            # Exercise the real filtering/join SQL. SQLite is an in-memory
            # fixture only; the InnoDB locking clause is checked, not emulated.
            conn = sqlite3.connect(":memory:")
            try:
                conn.row_factory = sqlite3.Row
                conn.execute("CREATE TABLE tabTransaction (name, reference, type, amount, zalo_user, session)")
                conn.execute("CREATE TABLE [tabLunch Undo Transaction] (name, original_transaction, compensating_transaction)")
                conn.executemany("INSERT INTO tabTransaction VALUES (?, ?, ?, ?, ?, ?)", [
                    (t.name, getattr(t, "reference", None), t.type, t.amount, t.zalo_user, t.session)
                    for t in self.transactions])
                conn.executemany("INSERT INTO [tabLunch Undo Transaction] VALUES (?, ?, ?)", self.reversals)
                return [SimpleNamespace(**dict(row)) for row in conn.execute(
                    query.replace("FOR UPDATE", "").replace("%s", "?"), _args[0])]
            finally:
                conn.close()
        if "FOR UPDATE" in query:
            self.locks_and_writes.append("order-lock")
            self.assertIn("session = %s", query)
            self.assertIn("zalo_user = %s", query)
            *names, session, user = _args[0]
            return [order for order in self.active_orders() if order.name in names
                    and order.session == session and order.zalo_user == user]
        raise AssertionError(query)

    def active_orders(self, *_args, **_kwargs):
        return [order for order in self.orders if order.is_active]

    def get_doc(self, *args):
        if args == ("Lunch Session", "session"):
            return self.session
        values = args[0]
        if isinstance(values, dict):
            entry = SimpleNamespace(**values, name=f"record-{len(self.orders) + len(self.transactions)}")

            def insert(**_):
                self.locks_and_writes.append("order-insert" if entry.doctype == "Lunch Order" else "ledger-insert")
                (self.orders if entry.doctype == "Lunch Order" else self.transactions).append(entry)

            entry.insert = insert
            return entry
        raise AssertionError(args)

    def set_value(self, doctype, name, field, value):
        self.assertEqual((doctype, field), ("Lunch Order", "is_active"))
        setattr(next(order for order in self.orders if order.name == name), field, value)
        self.write_times.append(self.clock)
        self.locks_and_writes.append("order-update")

    def commit(self):
        self.commits += 1

    def vote(self, **kwargs):
        return self.api["vote"]("session", "lunch", **kwargs)

    def cancel(self):
        return self.api["cancel_vote"]("session")

    def assert_no_change(self):
        self.assertEqual((self.orders, self.transactions, self.commits, self.write_times), ([], [], 0, []))

    def test_validates_quantities_before_wallet_and_order(self):
        for number in (0, "0", 11, "11", 2.5, "2.5", True, False, None, "", "text", -1, "١", "9" * 1000):
            with self.subTest(number=str(number)[:18]):
                failed = self.vote(quantity=number)
                self.assertFalse(failed["success"])
                self.assertIn("số lượng từ 1 đến 10", failed["message"])
                self.assert_no_change()
        self.db.get_value.assert_not_called()
        self.identity.assert_called_with("daily", "session", None, mutation=True)

    def test_normal_request_and_cancel_preserve_exact_financial_effects(self):
        self.assertTrue(self.vote()["success"])
        self.assertEqual([transaction.amount for transaction in self.transactions], [-30000])
        self.assertTrue(self.vote(quantity="2")["success"])
        self.assertEqual(len(self.active_orders()), 3)
        self.assertEqual([transaction.amount for transaction in self.transactions], [-30000, -30000, -30000])
        self.assertTrue(self.cancel()["success"])
        self.assertEqual([transaction.amount for transaction in self.transactions], [-30000, -30000, -30000, 30000, 30000, 30000])
        self.assertFalse(self.cancel()["success"])
        self.assertFalse(self.active_orders())
        self.assertEqual(self.commits, 3)
        self.assertEqual(len(self.transactions), 6)

    def test_cancel_uses_each_original_debit_not_mutable_catalog_price(self):
        self.assertTrue(self.vote()["success"])
        self.price = 22000
        self.assertTrue(self.vote()["success"])
        self.price = 50000
        self.assertTrue(self.cancel()["success"])
        self.assertEqual([t.amount for t in self.transactions], [-30000, -22000, 30000, 22000])
        self.assertEqual([(t.reference, t.amount) for t in self.transactions if t.type == "Refund"],
                         [(self.orders[0].name, 30000), (self.orders[1].name, 22000)])
        self.assertFalse(self.cancel()["success"])
        self.assertEqual(len(self.transactions), 4)

    def test_cancel_rejects_inconsistent_ledger_without_partial_mutations(self):
        for problem in ("missing", "duplicate", "positive", "wrong_user", "wrong_session", "refunded", "reversed"):
            with self.subTest(problem=problem):
                self.setUp()
                self.assertTrue(self.vote(quantity=2)["success"])
                pay = self.transactions[-1]
                if problem == "missing":
                    self.transactions.pop()
                elif problem == "duplicate":
                    self.transactions.append(SimpleNamespace(**{**vars(pay), "name": "duplicate"}))
                elif problem == "positive":
                    pay.amount = 1
                elif problem == "wrong_user":
                    pay.zalo_user = "another-user"
                elif problem == "wrong_session":
                    pay.session = "another-session"
                elif problem == "refunded":
                    self.transactions.append(SimpleNamespace(**{**vars(pay), "name": "refund", "type": "Refund", "amount": 30000}))
                else:
                    self.reversals.append(("undo", pay.name, "compensation"))
                count = len(self.transactions)
                self.assertFalse(self.cancel()["success"])
                self.assertEqual(len(self.transactions), count)
                self.assertEqual(len(self.active_orders()), 2)
                self.assertEqual(self.commits, 1)

    def test_stale_candidate_read_does_not_refund_a_deactivated_order_again(self):
        self.assertTrue(self.vote()["success"])
        self.assertTrue(self.cancel()["success"])
        self.frappe.get_all.side_effect = None
        self.frappe.get_all.return_value = list(self.orders)  # stale pre-lock snapshot
        self.assertFalse(self.cancel()["success"])
        self.assertEqual([t.type for t in self.transactions], ["Pay", "Refund"])
        self.assertIn("FOR UPDATE", self.db.sql.call_args.args[0])

    def test_daily_cancel_locks_existing_orders_then_wallet_then_ledger_before_writing(self):
        self.assertTrue(self.vote(quantity=2)["success"])
        self.locks_and_writes.clear()
        self.assertTrue(self.cancel()["success"])
        self.assertEqual(self.locks_and_writes, ["order-lock", "wallet-lock", "ledger-lock",
                                                "order-update", "ledger-insert", "order-update", "ledger-insert"])

    def test_missing_or_duplicate_wallet_aborts_cancel_before_ledger_or_writes(self):
        for count in (0, 2):
            with self.subTest(wallet_count=count):
                self.setUp()
                self.assertTrue(self.vote()["success"])
                self.locks_and_writes.clear()
                self.wallets = self.wallets * count
                self.assertFalse(self.cancel()["success"])
                self.assertEqual(self.locks_and_writes, ["order-lock", "wallet-lock"])
                self.assertEqual(self.commits, 1)
                self.assertEqual(len(self.active_orders()), 1)
                self.assertEqual(len(self.transactions), 1)
                self.db.rollback.assert_called_once_with()
                self.frappe.clear_messages.assert_called_once_with()
                self.assertEqual(self.messages, [])

    def test_cancel_unexpected_error_rolls_back_without_leaking_payload(self):
        self.assertTrue(self.vote()["success"])
        def db_error(query, *args, **kwargs):
            if "FROM `tabTransaction`" in query:
                self.messages.append("PRIVATE SQL PAYLOAD")
                raise RuntimeError("PRIVATE SQL PAYLOAD")
            return self.sql(query, *args, **kwargs)
        self.db.sql.side_effect = db_error
        self.assertEqual(self.cancel(), {"success": False,
                                         "message": "Không thể hủy đăng ký. Vui lòng thử lại hoặc liên hệ quản trị bếp."})
        self.assertEqual(self.commits, 1)
        self.assertEqual(len(self.active_orders()), 1)
        self.assertEqual(len(self.transactions), 1)
        self.db.rollback.assert_called_once_with()
        self.frappe.clear_messages.assert_called_once_with()
        self.assertEqual(self.messages, [])
        self.frappe.log_error.assert_not_called()
        self.assertIn("RuntimeError", repr(self.logger.error.call_args))
        self.assertNotIn("PRIVATE SQL PAYLOAD", repr(self.logger.mock_calls))

    def test_zero_debit_cancels_free_order_without_new_money(self):
        self.price = 0
        self.assertTrue(self.vote()["success"])
        self.price = 30000
        self.assertTrue(self.cancel()["success"])
        self.assertEqual([(t.type, t.amount) for t in self.transactions], [("Pay", 0)])
        self.assertEqual(len(self.active_orders()), 0)

    def test_prior_undone_refund_is_not_a_second_original_debit(self):
        self.assertTrue(self.vote()["success"])
        pay = self.transactions[-1]
        for name, kind, amount in (("refund", "Refund", 30000), ("compensation", "Pay", -30000)):
            self.transactions.append(SimpleNamespace(**{**vars(pay), "name": name, "type": kind, "amount": amount}))
        self.reversals.append(("undo", "refund", "compensation"))
        self.price = 90000
        self.assertTrue(self.cancel()["success"])
        self.assertEqual(self.transactions[-1].amount, 30000)

    def test_upper_quantity_bound_is_inclusive(self):
        self.assertTrue(self.vote(quantity="10")["success"])
        self.assertEqual(len(self.active_orders()), 10)
        self.assertEqual(sum(transaction.amount for transaction in self.transactions), -300000)

    def test_before_start_and_after_end_leave_data_untouched(self):
        for when, reason in ((self.session.start_date - timedelta(seconds=1), "chưa mở"),
                             (self.session.end_date + timedelta(seconds=1), "quá hạn")):
            with self.subTest(when=when):
                self.clock = when
                self.assertIn(reason, self.vote()["message"])
                self.assertFalse(self.cancel()["success"])
                self.assert_no_change()
        self.db.get_value.assert_not_called()

    def test_start_and_end_inclusive_with_document_strings(self):
        start, end = self.session.start_date, self.session.end_date
        self.session.start_date, self.session.end_date = start.isoformat(sep=" "), end.isoformat(sep=" ")
        self.clock = start
        self.assertTrue(self.vote()["success"])
        self.clock = end
        self.assertTrue(self.vote()["success"])
        self.assertTrue(self.cancel()["success"])
        self.assertEqual([transaction.amount for transaction in self.transactions], [-30000, -30000, 30000, 30000])

    def test_optional_bounds_and_closed_session(self):
        for start, end in ((None, self.session.end_date), (self.session.start_date, None), (None, None)):
            self.session.start_date, self.session.end_date = start, end
            self.assertTrue(self.vote(quantity=1)["success"])
        self.session.status = "Closed"
        self.assertFalse(self.vote()["success"])
        self.assertFalse(self.cancel()["success"])
        self.assertEqual(len(self.active_orders()), 3)
        self.assertEqual(len(self.transactions), 3)


if __name__ == "__main__":
    unittest.main()
