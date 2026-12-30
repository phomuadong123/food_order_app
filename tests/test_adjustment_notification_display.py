"""Offline regressions for Vietnamese validation and actor display.

Notification rendering and SQL statement shape only; never enqueue/deliver OA.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from test_vptutq_release import functions


class AdjustmentPresentationContracts(unittest.TestCase):
    def test_blank_cancel_reason_is_vietnamese_before_any_request_creation(self):
        def deny(message):
            raise ValueError(message)
        save = Mock()
        audit = Mock()
        api = functions("lunch_extensions/requests.py", {"submit_cancellation_request"}, {
            "frappe": SimpleNamespace(throw=deny),
            "require_lunch_extensions_enabled": Mock(),
            "get_current_requester_principal": Mock(return_value=SimpleNamespace(zalo_user="synthetic-user")),
            "require_extension_mutation_security": Mock(), "_require_idempotency_key": lambda key: key,
            "_idempotent_existing": lambda *a: None, "_new_request": save, "write_audit": audit,
        })
        for reason in (None, "", "   "):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, "Bắt buộc nhập lý do yêu cầu hủy"):
                api["submit_cancellation_request"]("test-meal", ["test-order"], "synthetic-key", reason)
        save.assert_not_called()
        audit.assert_not_called()

    def test_processor_query_prefers_zalo_business_names_without_raw_identifier_fallback(self):
        record = SimpleNamespace(processor_name="Nguyễn Kiểm Thử")
        sql = Mock(return_value=[record])
        read = functions("lunch_extensions/notifications.py", {"_request_context"},
                         {"frappe": SimpleNamespace(db=SimpleNamespace(sql=sql))})["_request_context"]
        self.assertIs(read("synthetic-request"), record)
        query, args = sql.call_args.args
        normalized = " ".join(query.split())
        self.assertIn("LEFT JOIN `tabZalo User Map` processor_zalo ON processor_zalo.name = request.processed_zalo_user", normalized)
        self.assertIn("COALESCE(NULLIF(TRIM(processor_zalo.real_name),''),CONCAT('Tên Zalo: ',NULLIF(TRIM(processor_zalo.full_name),''))",normalized)
        self.assertIn("Không ghi nhận người thực hiện",normalized)
        self.assertNotIn("ELSE processor.name",normalized)
        self.assertEqual(args,("synthetic-request",))

    def test_approved_and_rejected_message_uses_only_server_display_name_and_omits_absent_name(self):
        row = SimpleNamespace(target_zalo_user="test", requester_real_name="Ngọc An", requester_name="An",
            source="User Request", request_type="Supplement", session_name="Bữa trưa", meal_date="2026-04-07",
            status="Approved", processed_at=None, processor_name="Nguyễn Kiểm Thử", reason="", rejection_reason="Hết món")
        render = functions("lunch_extensions/message_builder.py", {"render_message"}, {
            "_meal_label": lambda *args: "bữa ăn trưa ngày 07/04/2026", "_when": lambda value: "",
        })["render_message"]
        for status, action in (("Approved", "duyệt"), ("Rejected", "từ chối")):
            row.status = status
            row.processor_name = "Nguyễn Kiểm Thử"
            message = render(row, event=f"lunch_adjustment_{status.lower()}", recipient="test", vote_url="/vote")
            self.assertIn("đã được Nguyễn Kiểm Thử " + action, message)
            row.processor_name = None
            hidden = render(row, event=f"lunch_adjustment_{status.lower()}", recipient="test", vote_url="/vote")
            self.assertNotIn("Nguyễn Kiểm Thử", hidden)
            self.assertIn("Không ghi nhận người thực hiện", hidden)
            self.assertIn(action,hidden)
