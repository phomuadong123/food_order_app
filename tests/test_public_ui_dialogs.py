"""Regression checks for the public-web confirmation and wallet UI contract."""

from importlib import util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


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

    def test_wallet_returns_only_to_the_server_selected_daily_session(self):
        from urllib.parse import parse_qs, urlsplit

        service = SimpleNamespace(flags=SimpleNamespace(), form_dict={"session": "not-the-granted-session"})
        dependencies = {
            "frappe": service,
            "food_order_app.branding": SimpleNamespace(brand=lambda: {}),
            "food_order_app.demo_access": SimpleNamespace(canonicalize_page=lambda: None),
        }
        with patch.dict(sys.modules, dependencies):
            spec = util.spec_from_file_location("scoped_qa_wallet", ROOT / "www/nap_tien_trai_nghiem.py")
            wallet = util.module_from_spec(spec)
            spec.loader.exec_module(wallet)
            for scope, session in (("daily", "Meal A&1"), ("daily", None), ("payment", "unused")):
                with self.subTest(scope=scope, session=session):
                    service.flags.vptutq_presentation = {"scope": scope, "session": session}
                    context = SimpleNamespace()
                    wallet.get_context(context)
                    if scope == "daily" and session:
                        target = urlsplit(context.back_vote_url)
                        self.assertEqual((target.scheme, target.netloc, target.path), ("", "", "/vote"))
                        self.assertEqual(parse_qs(target.query), {"session": [session]})
                    else:
                        self.assertIsNone(context.back_vote_url)

    def test_vote_status_is_visible_without_third_party_scripts(self):
        template = source("www/vote.html")
        css = source("public/css/vptutq_theme.css")
        self.assertNotIn("cdn.tailwindcss.com", template)
        for state in ("open", "closed", "upcoming", "unavailable"):
            self.assertIn(f'class="vpt-session-badge is-{state}', template)
        self.assertIn("is-soon",template)
        self.assertIn("(prefers-reduced-motion: no-preference)", css)
        self.assertIn("animation: vpt-vote-ping 1s", css)

    def test_wallet_hides_internal_audit_identifiers_from_display(self):
        payment = source("public/js/demo_payment.js")
        self.assertIn("function transactionDescription", payment)
        self.assertIn("Hoàn tác thao tác", payment)
        self.assertIn("Điều chỉnh bổ sung theo yêu cầu đã duyệt.", payment)

    def test_manager_history_scrolls_without_squeezing_the_decision_columns(self):
        css = source("public/css/lunch_extensions_vote.css")
        extension = source("public/js/lunch_extensions_vote.js")
        self.assertIn(".lunch-extension-history-decisions .lunch-extension-detail-table { min-width:", css)
        self.assertIn(".lunch-extension-history-section .lunch-extension-detail-table :is(th, td) { overflow-wrap: normal; word-break: normal;", css)
        self.assertIn('wrap.setAttribute("aria-label", heading.textContent)', extension)
        self.assertIn("wrap.tabIndex = 0;", extension)

    def test_cancellation_pickers_render_only_business_dish_names_in_mixed_selections(self):
        extension = source("public/js/lunch_extensions_vote.js")
        self.assertIn("const showDish = hasDistinctDishNames(rows);", extension)
        self.assertIn("const showDish = hasDistinctDishNames(currentRows);", extension)
        self.assertEqual(extension.count('if (showDish && row.item_name) details.appendChild(textNode("span", row.item_name));'), 2)

    def test_long_cancellation_picker_keeps_validation_at_the_visible_start(self):
        extension = source("public/js/lunch_extensions_vote.js")
        self.assertIn('anchor.matches?.(".lunch-extension-user-orders, .lunch-extension-orders")', extension)
        self.assertIn("anchor.prepend(error)", extension)


if __name__ == "__main__":
    unittest.main()
