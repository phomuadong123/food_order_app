"""Database regression tests for the six lunch undo workflows."""

from unittest.mock import patch
from uuid import uuid4

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_to_date, now_datetime

from food_order_app.lunch_extensions import requests, undo
from food_order_app.lunch_extensions.vote_auth import VotePrincipal, _new_vote_session


def make_fixture(balance=0):
    marker = uuid4().hex
    maps = {}
    for role in ("User", "Quản trị bếp", "Admin"):
        maps[role] = frappe.get_doc({
            "doctype": "Zalo User Map", "zalo_id": uuid4().hex, "full_name": f"{role} {marker[:6]}",
            "roles": role, "is_active": 1,
        }).insert(ignore_permissions=True).name
    for user in maps.values():
        frappe.get_doc({"doctype": "Lunch Wallet", "zalo_user": user, "balance": balance}).insert(ignore_permissions=True)
    menu = frappe.get_doc({
        "doctype": "Lunch Menu Item", "item_name": marker, "price": 100, "active": 1,
    }).insert(ignore_permissions=True).name
    instant = now_datetime()
    meal = frappe.get_doc({
        "doctype": "Lunch Session", "session_name": marker, "date": instant.date(),
        "start_date": add_to_date(instant, hours=-2), "end_date": add_to_date(instant, minutes=-10),
        "status": "Closed", "menu_items": [{"menu_item": menu}],
    }).insert(ignore_permissions=True).name
    return frappe._dict(maps=maps, meal=meal, menu=menu)


class TestLunchAdjustmentUndo(FrappeTestCase):
    def setUp(self):
        super().setUp()
        self.fixture = make_fixture()
        self.user = self.fixture.maps["User"]
        self.manager = self.fixture.maps["Quản trị bếp"]
        self.session = self.fixture.meal
        self.menu = self.fixture.menu
        self.sessions = {}
        for user in self.fixture.maps.values():
            row, _, _ = _new_vote_session(self.session, user, provider="Integration test")
            self.sessions[user] = row.name

    def identity(self, user):
        return patch("food_order_app.lunch_extensions.permissions.get_current_vote_principal", return_value=(
            VotePrincipal(self.sessions[user], user, self.session) if user else None
        ))

    def state(self):
        return {
            "wallet": frappe.db.get_value("Lunch Wallet", {"zalo_user": self.user}, "balance"),
            "orders": frappe.get_all("Lunch Order", filters={"session": self.session}, fields=["name", "is_active"], order_by="name"),
            "ledger": frappe.get_all("Transaction", filters={"session": self.session}, fields=["name", "type", "reference", "amount"], order_by="name"),
            "undos": frappe.db.count(undo.UNDO, {"actor_zalo_user": self.manager}),
        }

    def direct_add(self, quantity=1):
        with self.identity(self.manager):
            return requests.admin_direct_supplement(self.session, self.menu, self.user, quantity, uuid4().hex)

    def submit(self, orders=None):
        with self.identity(self.user):
            if orders:
                return requests.submit_cancellation_request(self.session, orders, uuid4().hex, "Xác minh")
            return requests.submit_supplement_request(self.session, self.menu, 1, uuid4().hex)

    def decide(self, request, decision, version=None):
        with self.identity(self.manager):
            return requests.admin_decide_adjustment_request(request, decision, "Xác minh", version)

    def prepare(self, request):
        anchor = undo.decision_anchor(frappe.get_doc(undo.REQUEST, request))
        return {
            "session": self.session, "original_audit": anchor, "idempotency_key": uuid4().hex,
            "reason": "Sửa thao tác nhầm",
            "version": undo.preview_undo(self.session, anchor)["version"],
        }

    def test_supplement_accepts_only_whole_servings_before_business_writes(self):
        from food_order_app.lunch_extensions.orders import require_supplement_quantity

        for value, expected in ((1, 1), (50, 50), (" 02 ", 2), ("50", 50)):
            self.assertEqual(require_supplement_quantity(value), expected)
        baseline = self.state()
        for value in (None, True, False, 0, 51, 1.0, 1.5, "1.5", "1e1", "١", "", "9" * 100):
            with self.subTest(quantity=value):
                with self.identity(self.user), self.assertRaises(frappe.ValidationError):
                    requests.submit_supplement_request(self.session, self.menu, value, uuid4().hex)
                with self.identity(self.manager), self.assertRaises(frappe.ValidationError):
                    requests.admin_direct_supplement(self.session, self.menu, self.user, value, uuid4().hex)
        self.assertEqual(self.state(), baseline)
        self.assertFalse(frappe.db.count(undo.REQUEST, {"session": self.session}))
        with self.identity(self.user):
            pending = requests.submit_supplement_request(self.session, self.menu, "50", uuid4().hex)
        self.assertEqual(frappe.db.get_value(undo.REQUEST, pending["request"], "quantity"), 50)
        self.direct_add("2")
        self.assertEqual(self.state()["wallet"], -200)

    def test_direct_supplement_restores_exact_pay_and_replays(self):
        result = self.direct_add(2)
        original_state = self.state()
        self.assertEqual(original_state["wallet"], -200)
        frappe.get_doc({
            "doctype": "Transaction", "type": "Deposit", "zalo_user": self.user, "amount": 75,
        }).insert(ignore_permissions=True)
        frappe.db.set_value("Lunch Menu Item", self.menu, "price", 999)
        with self.identity(self.manager):
            args = self.prepare(result["request"])
            outcome = undo.undo_adjustment(**args)
            self.assertEqual(undo.undo_adjustment(**args), dict(success=True, undo=outcome["undo"], replayed=True))
            with self.assertRaises(frappe.ValidationError):
                undo.undo_adjustment(**{**args, "idempotency_key": uuid4().hex})
        after = self.state()
        self.assertEqual(after["wallet"], 75)
        self.assertEqual(sorted((row.type, row.amount) for row in after["ledger"]), [
            ("Pay", -100), ("Pay", -100), ("Refund", 100), ("Refund", 100),
        ])
        self.assertTrue(all(not row.is_active for row in after["orders"]))

    def test_direct_cancellation_restores_one_order(self):
        from food_order_app.admin_lunch_order import admin_cancel_lunch_order

        order = self.direct_add()["result"]["orders"][0]
        with self.identity(self.manager):
            result = requests.admin_direct_cancel(
                session=self.session, zalo_user=self.user, lunch_orders=[order],
                reason="Xác minh", idempotency_key=uuid4().hex,
            )
            undo.undo_adjustment(**self.prepare(result["request"]))
        self.assertEqual(self.state()["wallet"], -100)
        self.assertEqual([(row.name, row.is_active) for row in self.state()["orders"]], [(order, 1)])
        self.assertTrue(admin_cancel_lunch_order(order)["success"])
        self.assertEqual(self.state()["wallet"], 0)

    def test_approved_supplement_can_be_reopened_and_decided_again(self):
        request = self.submit()["request"]
        self.decide(request, "approve")
        with self.identity(self.manager):
            result = undo.undo_adjustment(**self.prepare(request))
        self.assertEqual(frappe.db.get_value(undo.REQUEST, request, "status"), "Pending")
        self.assertEqual(self.state()["wallet"], 0)
        with self.assertRaises(frappe.ValidationError):
            self.decide(request, "reject")
        self.decide(request, "reject", result["undo"])
        with self.identity(self.manager):
            second = undo.undo_adjustment(**self.prepare(request))
        self.assertNotEqual(second["undo"], result["undo"])

    def test_approved_cancellation_can_be_approved_again(self):
        order = self.direct_add()["result"]["orders"][0]
        request = self.submit([order])["request"]
        self.decide(request, "approve")
        with self.identity(self.manager):
            result = undo.undo_adjustment(**self.prepare(request))
        self.assertEqual(self.state()["wallet"], -100)
        self.decide(request, "approve", result["undo"])
        self.assertEqual(self.state()["wallet"], 0)
        with self.identity(self.manager):
            undo.undo_adjustment(**self.prepare(request))
        self.assertEqual(self.state()["wallet"], -100)

    def test_rejections_restore_pending_without_wallet_mutation(self):
        order = self.direct_add()["result"]["orders"][0]
        for orders in (None, [order]):
            request = self.submit(orders)["request"]
            self.decide(request, "reject")
            before = self.state()
            with self.identity(self.manager):
                undo.undo_adjustment(**self.prepare(request))
            after = self.state()
            self.assertEqual({**after, "undos": before["undos"]}, before)
            self.assertEqual(frappe.db.get_value(undo.REQUEST, request, "status"), "Pending")

    def test_permission_stale_pending_and_rollback(self):
        request = self.direct_add()["request"]
        with self.identity(self.manager):
            args = self.prepare(request)
        for actor in (None, self.user, self.fixture.maps["Admin"]):
            with self.identity(actor), self.assertRaises(frappe.PermissionError):
                undo.undo_adjustment(**args)
        before = self.state()
        with self.identity(self.manager):
            with self.assertRaises(frappe.ValidationError):
                undo.undo_adjustment(**{**args, "reason": " "})
            with self.assertRaises(frappe.ValidationError):
                undo.undo_adjustment(**{**args, "version": "stale"})
            with patch.object(undo, "write_audit", side_effect=RuntimeError("Required audit unavailable")):
                with self.assertRaises(RuntimeError):
                    undo.undo_adjustment(**args)
        self.assertEqual(self.state(), before)
        self.submit([before["orders"][0].name])
        with self.identity(self.manager), self.assertRaises(frappe.ValidationError):
            undo.undo_adjustment(**args)

    def test_statistics_history_notifications_and_missing_trace(self):
        from food_order_app.lunch_extensions.statistics import admin_get_monthly_statistics, get_session_summary

        request = self.direct_add()["request"]
        with self.identity(self.manager):
            args = self.prepare(request)
            history = requests.admin_get_adjustment_history(self.session, request_page=1, request_page_size=10)
            self.assertEqual(history["requests"][0]["undo_action"]["state"], "available")
            result = undo.undo_adjustment(**args)
            undo.undo_adjustment(**args)
            history = requests.admin_get_adjustment_history(self.session, request_page=1, request_page_size=10)
            self.assertEqual(history["requests"][0]["undo_action"]["state"], "undone")
            current = now_datetime()
            report = admin_get_monthly_statistics(month=current.month, year=current.year)
            self.assertTrue(any(row["adjustment_type"] == "Hoàn tác" for row in report["adjustments"]))
            self.assertEqual(get_session_summary(self.session)["data"]["total_servings"], 0)
        notice = frappe.db.get_value("Lunch Adjustment Notification", {
            "dedupe_key": f"{result['undo']}:undone:{self.user}",
        }, ["status", "payload"], as_dict=True)
        self.assertEqual(notice.status, "Mocked")
        self.assertIn("Đã hoàn tác", notice.payload)

        later = self.direct_add()["request"]
        frappe.db.set_value(undo.REQUEST, later, "operation_result", "{}")
        with self.identity(self.manager):
            history = requests.admin_get_adjustment_history(self.session)
            blocked = next(row for row in history["requests"] if row.name == later)
            self.assertEqual(blocked["undo_action"]["state"], "blocked")

    def test_wallet_and_ledger_errors_are_atomic(self):
        request = self.direct_add()["request"]
        with self.identity(self.manager):
            args = self.prepare(request)
            before = self.state()
            with patch.object(undo, "_lock_wallets", side_effect=RuntimeError("Wallet unavailable")):
                with self.assertRaises(RuntimeError):
                    undo.undo_adjustment(**args)
            self.assertEqual(self.state(), before)
            with patch("food_order_app.api.update_wallet_on_transaction", side_effect=RuntimeError("Ledger hook failed")):
                with self.assertRaises(RuntimeError):
                    undo.undo_adjustment(**args)
            self.assertEqual(self.state(), before)
