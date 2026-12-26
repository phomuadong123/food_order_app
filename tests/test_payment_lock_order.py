"""Offline contract tests: local deposit approval and synthetic QA cleanup."""
import unittest
from collections import defaultdict
from types import SimpleNamespace
from unittest.mock import Mock

from test_vptutq_release import functions


class PaymentLockOrderTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.wallet = SimpleNamespace(name="wallet", zalo_user="test-user", balance=90000)
        self.wallet.save = lambda **_: self.events.append("wallet-save")
        self.wallets = [self.wallet]
        self.ledger = SimpleNamespace(name="deposit", type="Deposit", amount=10000, zalo_user="test-user")
        self.payment = SimpleNamespace(name="payment", user="test-user", status="Pending", amount=10000,
                                       bank_info="Giao dịch trải nghiệm | run:0123456789abcdef", transaction_id=None)
        self.payment.save = lambda **_: self.events.append("request-save")
        self.payment.update = lambda values: self.payment.__dict__.update(values)
        self.profile = SimpleNamespace(name="manager", full_name="Test Manager")
        self.db = SimpleNamespace(sql=self.sql, exists=lambda *_: True,
                                  get_value=self.get_value, rollback=Mock())
        self.frappe = SimpleNamespace(db=self.db, get_doc=self.get_doc, delete_doc=self.delete_doc,
                                      throw=self.throw, PermissionError=PermissionError,
                                      log_error=Mock(), get_traceback=lambda: "error")
        self.lock_wallets = functions("lunch_extensions/orders.py", {"_lock_wallets"}, {
            "frappe": self.frappe, "defaultdict": defaultdict,
        })["_lock_wallets"]
        common = {"frappe": self.frappe, "_lock_wallets": self.lock_wallets, "now_datetime": lambda: "now"}
        self.verified_id = Mock(return_value="verified-manager")
        self.verified_available = Mock()
        self.app = functions("payment.py", {"approve_payment_request"}, {
            **common, "strict_web_enabled": lambda: True, "_verified_finance_available": self.verified_available,
            "_verified_payment_id": self.verified_id, "get_zalo_user_data": lambda _: self.profile,
            "_verified_amount": lambda amount: int(amount),
        })
        self.account = {"approve": True, "user": "qa-manager"}
        self.demo = functions("demo_payment.py", {"decide", "_remove_test_requests"}, {
            **common, "_account": lambda: self.account, "require_vote_csrf": Mock(),
            "_wallet_users": lambda _: ["test-user"], "_deny": lambda: self.throw("Denied", PermissionError),
            "MARKER": "Giao dịch trải nghiệm", "RUN_PREFIX": "Giao dịch trải nghiệm | run:",
            "flt": float,
        })
        self.role = "Admin"

    @staticmethod
    def throw(message, error=ValueError):
        raise error(message)

    def sql(self, query, args, **kwargs):
        self.assertIn("FROM `tabLunch Wallet`", query)
        self.assertIn("FOR UPDATE", query)
        self.assertEqual(args, ("test-user",))
        self.events.append("wallet-lock")
        return self.wallets

    def get_value(self, doctype, filters, field, **kwargs):
        if doctype == "Zalo User Map" and field == "roles":
            return self.role
        if doctype == "Lunch Wallet" and field == "name":
            return "wallet"
        raise AssertionError((doctype, field))

    def get_doc(self, *args, **kwargs):
        if args == ("Payment Request", "payment"):
            self.assertTrue(kwargs.get("for_update"))
            self.events.append("request-lock")
            return self.payment
        if args == ("Transaction", "deposit"):
            self.assertTrue(kwargs.get("for_update"))
            self.events.append("ledger-lock")
            return self.ledger
        if args in (("Lunch Wallet", "wallet"), ("Lunch Wallet", {"zalo_user": "test-user"})):
            self.assertTrue(kwargs.get("for_update"))
            self.events.append("wallet-get")
            return self.wallet
        if len(args) == 1 and isinstance(args[0], dict) and args[0]["doctype"] == "Transaction":
            self.assertEqual(args[0]["zalo_user"], "test-user")
            self.assertEqual(args[0]["type"], "Deposit")
            self.assertEqual(args[0]["amount"], 10000)
            return SimpleNamespace(insert=lambda **_: self.insert_ledger())
        raise AssertionError(args)

    def insert_ledger(self):
        self.events.append("ledger-insert")
        return self.ledger

    def delete_doc(self, doctype, name, **kwargs):
        self.events.append((doctype, name, "delete"))

    def approve(self, action="Approved"):
        return self.app["approve_payment_request"]("payment", "ignored", action)

    def test_internal_approval_locks_wallet_before_status_and_ledger(self):
        self.assertTrue(self.approve()["success"])
        self.assertEqual(self.events, ["request-lock", "wallet-lock", "request-save", "ledger-insert"])
        self.assertEqual(self.payment.status, "Approved")
        self.assertFalse(self.approve()["success"])
        self.assertEqual(self.events.count("ledger-insert"), 1)
        self.verified_id.assert_called_with("ignored", mutation=True)
        self.verified_available.assert_called()

    def test_unauthorized_approval_never_locks_or_writes(self):
        self.role = "User"
        self.assertFalse(self.approve()["success"])
        self.assertEqual(self.events, [])

    def test_rejection_needs_no_wallet_and_creates_no_transaction(self):
        self.wallets = []
        self.assertTrue(self.approve("Rejected")["success"])
        self.assertEqual(self.events, ["request-lock", "request-save"])

    def test_approval_fails_before_status_write_when_wallet_ambiguous(self):
        for count in (0, 2):
            with self.subTest(wallet_count=count):
                self.setUp()
                self.wallets = self.wallets * count
                self.assertFalse(self.approve()["success"])
                self.assertEqual(self.events, ["request-lock", "wallet-lock"])
                self.assertEqual(self.payment.status, "Pending")
                self.db.rollback.assert_called_once_with()

    def test_synthetic_approval_locks_wallet_before_ledger(self):
        self.demo["decide"]("payment", "Approved")
        self.assertEqual(self.events, ["request-lock", "wallet-lock", "ledger-insert", "request-save"])
        self.assertEqual(self.payment.transaction_id, "deposit")
        with self.assertRaises(PermissionError):
            self.demo["decide"]("payment", "Approved")
        self.assertEqual(self.events.count("ledger-insert"), 1)
        self.demo["require_vote_csrf"].assert_called()

    def test_cleanup_revalidates_locked_payment_and_serializes_wallet_before_ledger(self):
        candidate = SimpleNamespace(name="payment", user="test-user", bank_info=self.payment.bank_info,
                                    transaction_id=None)  # Pending snapshot before concurrent approval.
        self.payment.status = "Approved"
        self.payment.transaction_id = "deposit"
        result = self.demo["_remove_test_requests"]([candidate])
        self.assertEqual(result, {"removed": 1, "restored_transactions": 1})
        self.assertEqual(self.events, ["request-lock", "wallet-lock", "ledger-lock", "wallet-get", "wallet-save",
                                       ("Transaction", "deposit", "delete"), ("Payment Request", "payment", "delete")])
        self.assertEqual(self.wallet.balance, 80000)

    def test_cleanup_does_not_touch_replaced_request_or_inconsistent_ledger(self):
        for mismatch in ("owner", "marker", "type", "amount"):
            with self.subTest(mismatch=mismatch):
                self.setUp()
                candidate = SimpleNamespace(name="payment", user="test-user", bank_info=self.payment.bank_info,
                                            transaction_id="deposit")
                self.payment.status = "Approved"
                self.payment.transaction_id = "deposit"
                if mismatch == "owner":
                    self.payment.user = "another-user"
                elif mismatch == "marker":
                    self.payment.bank_info += "other"
                elif mismatch == "type":
                    self.ledger.type = "Refund"
                else:
                    self.ledger.amount = 20000
                with self.assertRaises(PermissionError):
                    self.demo["_remove_test_requests"]([candidate])
                self.assertNotIn("wallet-save", self.events)
                self.assertFalse(any(isinstance(event, tuple) for event in self.events))
                self.assertEqual(self.wallet.balance, 90000)


if __name__ == "__main__":
    unittest.main()
