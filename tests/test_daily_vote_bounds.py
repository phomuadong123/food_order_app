"""Offline tests of ordinary daily Vote and Cancel business bounds."""
import builtins
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

from test_vptutq_release import functions


class DailyVoteBoundsTests(unittest.TestCase):
    def setUp(self):
        day = datetime(2026, 12, 21)
        self.session = SimpleNamespace(status="Open", start_date=day.replace(hour=7), end_date=day.replace(hour=10))
        self.clock = day.replace(hour=8)
        self.orders = []
        self.transactions = []
        self.commits = 0
        self.write_times = []
        self.db = SimpleNamespace(get_value=Mock(side_effect=self.get_value), sql=Mock(side_effect=self.sql),
                                  set_value=self.set_value, commit=self.commit, rollback=Mock())
        self.frappe = SimpleNamespace(
            db=self.db, get_doc=self.get_doc, get_all=Mock(side_effect=self.active_orders),
            log_error=Mock(), get_traceback=lambda: "", utils=SimpleNamespace(
                now=lambda: self.clock, format_datetime=lambda dt, _: self.get_datetime(dt).strftime("%H:%M %d/%m/%Y")))
        self.identity = Mock(return_value="mock-zalo")
        native_import = builtins.__import__

        def isolated_import(name, *args, **kwargs):
            if name == "food_order_app.verified_web":
                return SimpleNamespace(derive_id=self.identity)
            return native_import(name, *args, **kwargs)

        self.api = functions("api.py", {"_daily_vote_quantity", "_daily_vote_window", "vote", "cancel_vote"}, {
            "frappe": self.frappe, "logger": Mock(), "traceback": Mock(), "MAX_DAILY_VOTE_QUANTITY": 10,
            "now": lambda: self.clock, "now_datetime": lambda: self.clock, "get_datetime": self.get_datetime,
            "__builtins__": {**vars(builtins), "__import__": isolated_import},
        })

    @staticmethod
    def get_datetime(value):
        return datetime.fromisoformat(value) if isinstance(value, str) else value

    def get_value(self, doctype, filters, field, **kwargs):
        if doctype == "Zalo User Map":
            return {"name": "mock-user", "is_active": 1}[field]
        if doctype == "Lunch Wallet":
            return {"name": "wallet", "balance": 90000}[field]
        if doctype == "Lunch Menu Item":
            return 30000
        raise AssertionError((doctype, field))

    def sql(self, query, *_args, **_kwargs):
        if "Lunch Session Menu" in query:
            return [SimpleNamespace(price=30000)]
        if "FOR UPDATE" in query:
            return self.active_orders()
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
                (self.orders if entry.doctype == "Lunch Order" else self.transactions).append(entry)

            entry.insert = insert
            return entry
        raise AssertionError(args)

    def set_value(self, doctype, name, field, value):
        self.assertEqual((doctype, field), ("Lunch Order", "is_active"))
        setattr(next(order for order in self.orders if order.name == name), field, value)
        self.write_times.append(self.clock)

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
        self.assertEqual([transaction.amount for transaction in self.transactions], [-30000, -30000, -30000, 90000])
        self.assertFalse(self.cancel()["success"])
        self.assertFalse(self.active_orders())
        self.assertEqual(self.commits, 3)
        self.assertEqual(len(self.transactions), 4)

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
        self.assertEqual([transaction.amount for transaction in self.transactions], [-30000, -30000, 60000])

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
