"""Offline synthetic contract tests; no network/credentials."""
import unittest

from food_order_app.vptutq_events import government_active_contract as g


class ActiveContract(unittest.TestCase):
    def test_actual_account_quotas_not_fixed_eight_or_per_recipient(self):
        for total, remain in [(1000, 450), (200000, 200000), (11, 1), (8, 2), (0, 0), (77, 0)]:
            q, reason = g.read_active_quota({"error": 0, "data": {"type": "active", "remain": remain, "total": total}})
            self.assertEqual(q, g.ActiveQuota(remain, total))
            self.assertEqual(reason, "active_quota_verified" if remain else "active_quota_insufficient")

    def test_reject_wrong_or_malformed_quota(self):
        for bad in [None, {"error": -235}, {"error": "0"}, {"error": True}, {"error": 0},
                    {"error": 0, "data": {"type": "reply", "total": 8, "remain": 7}},
                    {"error": 0, "data": {"type": "active", "message_id": "incoming", "total": 8, "remain": 7}},
                    {"error": 0, "data": {"type": "active", "total": "1000", "remain": 7}},
                    {"error": 0, "data": {"type": "active", "total": 5, "remain": True}},
                    {"error": 0, "data": {"type": "active", "total": 5, "remain": -1}},
                    {"error": 0, "data": {"type": "active", "total": 5, "remain": 6}}]:
            self.assertIsNone(g.read_active_quota(bad)[0], bad)

    def test_verified_current_type_four_only(self):
        b = {"error": 0, "data": {"oa_id": "123", "oa_type": 4, "is_verified": True}}
        self.assertTrue(g.same_verified_government_account(b, "123"))
        self.assertTrue(g.same_verified_government_account({"error": 0, "data": {"oaid": 123, "oa_type": 4, "is_verified": True}}, "123"))
        self.assertFalse(g.same_verified_government_account(b, "999"))
        for patch in ({"oa_type": 2}, {"oa_type": "4"}, {"is_verified": 1}, {"oaid": "999"}):
            self.assertFalse(g.same_verified_government_account({"error": 0, "data": b["data"] | patch}, "123"))

    def test_direct_text_exactly_user_id(self):
        self.assertEqual(g.text_message("123", "Thông báo\nMời xem."),
                         {"recipient": {"user_id": "123"}, "message": {"text": "Thông báo\nMời xem."}})
        for bad in (None, True, 123, "0", "group", "-1", "9223372036854775808"):
            self.assertIsNone(g.text_message(bad, "message"))
        self.assertIsNone(g.text_message("123", ""))
        self.assertIsNone(g.text_message("123", "x"*2001))

    def test_provider_ack_not_delivery(self):
        body = {"error": 0, "data": {"user_id": "123", "message_id": "synthetic-id"}}
        self.assertEqual(g.parse_message_ack(body, "123"), ("acknowledged", "provider_ack_not_verified", "synthetic-id"))
        self.assertEqual(g.parse_message_ack(body, "999")[0], "unknown")
        self.assertEqual(g.parse_message_ack({"error": -235}, "123")[0], "rejected")
        self.assertEqual(g.parse_message_ack({"error": False}, "123")[0], "unknown")
        self.assertEqual(g.parse_message_ack({"error": 0, "data": {"user_id": "123"}}, "123"), ("acknowledged","provider_ack_missing_documented_id",None))
        self.assertEqual(g.parse_message_ack({"error":0,"data":{"opaque":"actual-unknown-shape"}},"123")[0],"acknowledged")
        self.assertEqual(g.parse_message_ack({"error":0,"data":{"charged":1}},"123")[1],"provider_ack_explicit_fee_marker")
        self.assertIsNone(g.parse_message_ack({"error":0,"data":{"message_id":"unscoped"}},"123")[2])
        self.assertIsNone(g.parse_message_ack({"error":0,"data":{"message_id":"id","user_id":"123","other":True}},"123")[2])
        self.assertEqual(g.read_active_quota({"error":0,"data":{"type":"active","remain":1000,"total":1000,"fee":0}})[1],"active_quota_explicit_fee_marker")


if __name__ == "__main__":
    unittest.main()
