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
        self.assertIn("COALESCE( NULLIF(processor_zalo.full_name, ''), NULLIF(processor_zalo.real_name, ''), CASE WHEN request.processed_by != 'Guest' THEN NULLIF(processor.full_name, '') END ) AS processor_name",normalized)
        self.assertEqual(args,("synthetic-request",))

    def test_approved_and_rejected_message_uses_only_server_display_name_and_omits_absent_name(self):
        context = SimpleNamespace(name="synthetic-request", session="synthetic-meal", requester_real_name="QA A",
            requester_name="QA", meal_date="2026-04-07", request_type="Supplement", status="Approved", quantity=2,
            requested_at="T1", processed_at="T2", processor_name="Nguyễn Kiểm Thử", rejection_reason="Hết món")
        render = functions("lunch_extensions/notifications.py", {"_message_payload", "_request_label"}, {
            "_request_context": Mock(return_value=context), "_display_meal_date": lambda _: "07/04/2026",
            "_vote_url": lambda _: "[liên kết giả lập]", "format_datetime": lambda value, _: value,
        })["_message_payload"]
        for status in ("Approved", "Rejected"):
            context.status = status
            context.processor_name = "Nguyễn Kiểm Thử"
            message = render(event=f"lunch_adjustment_{status.lower()}", request=context.name,
                             payload={"processor_name":"client-claim"})
            self.assertIn("Người xử lý: Nguyễn Kiểm Thử",message["message"])
            self.assertNotIn("client-claim",message["message"])
            self.assertEqual(message["processor_name"],context.processor_name)
            self.assertNotIn("synthetic-request", message["message"])
            context.processor_name = None
            hidden = render(event=f"lunch_adjustment_{status.lower()}", request=context.name,payload={})
            self.assertNotIn("Người xử lý:",hidden["message"])
