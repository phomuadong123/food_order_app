"""Regression checks for the public-web confirmation and wallet UI contract."""

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1] / "food_order_app"


def source(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


class PublicUiDialogTests(unittest.TestCase):
    def test_daily_cancel_uses_the_vietnamese_public_confirm_dialog(self):
        vote_js = source("www/js/vote.js")
        vote_template = source("www/vote.html")
        confirm = source("public/js/vptutq_confirm.js")
        self.assertIn("window.vptutqConfirm", vote_js)
        self.assertNotIn("frappe.confirm", vote_js)
        self.assertIn("vptutq_confirm.js", vote_template)
        self.assertIn('title = "Xác nhận thao tác"', confirm)
        self.assertIn('cancelLabel = "Quay lại"', confirm)

    def test_demo_wallet_keeps_validation_near_the_field_and_pages_history(self):
        template = source("www/nap-tien-trai-nghiem.html")
        payment = source("public/js/demo_payment.js")
        self.assertIn('id="wallet-amount-error"', template)
        self.assertIn("form.noValidate = true", payment)
        self.assertIn("Nhập số tiền từ 10.000 đến 1.000.000 đồng.", payment)
        self.assertIn("const pageSize = 10;", payment)
        self.assertNotIn("window.confirm", payment)

    def test_scoped_wallet_serves_unchanged_legacy_styles_as_static_assets(self):
        template = source("www/nap-tien-trai-nghiem.html")
        for name in ("vote.css", "payment.css"):
            with self.subTest(name=name):
                self.assertNotIn(f'href="/css/{name}', template)
                self.assertIn(f'href="/assets/food_order_app/css/legacy_wallet/{name}"', template)
                self.assertEqual((ROOT / "public/css/legacy_wallet" / name).read_bytes(),
                                 (ROOT / "www/css" / name).read_bytes())

    def test_wallet_hides_internal_audit_identifiers_from_display(self):
        payment = source("public/js/demo_payment.js")
        self.assertIn("function transactionDescription", payment)
        self.assertIn("Hoàn tác thao tác", payment)
        self.assertIn("Điều chỉnh bổ sung theo yêu cầu đã duyệt.", payment)

    def test_long_cancellation_picker_keeps_validation_at_the_visible_start(self):
        extension = source("public/js/lunch_extensions_vote.js")
        self.assertIn('anchor.matches?.(".lunch-extension-user-orders, .lunch-extension-orders")', extension)
        self.assertIn("anchor.prepend(error)", extension)


if __name__ == "__main__":
    unittest.main()
