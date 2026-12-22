"""Regression checks for the VPTUTQ extension request transport."""

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "food_order_app" / "public" / "js" / "lunch_extensions_vote.js").read_text(encoding="utf-8")


class ExtensionCsrfTransportTests(unittest.TestCase):
    def test_frappe_token_is_added_only_when_real(self):
        self.assertIn('const token = window.frappe?.csrf_token;', SOURCE)
        self.assertIn('return value && value !== "None" ? value : null;', SOURCE)
        self.assertIn('"X-Frappe-CSRF-Token": csrf', SOURCE)

    def test_vote_csrf_is_preserved_and_native_fallback_keeps_headers(self):
        self.assertIn('"X-Lunch-Vote-CSRF": decodeURIComponent(csrf)', SOURCE)
        self.assertIn('credentials: "same-origin"', SOURCE)
        self.assertIn('headers: { ...headers, "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8" }', SOURCE)
        self.assertNotIn('return frappe.call(method, args, undefined, headers)', SOURCE)


if __name__ == "__main__":
    unittest.main()
