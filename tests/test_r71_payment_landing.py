"""R71: authenticated-but-inactive Payment is a terminal read-only landing.

Synthetic native session fixtures execute the actual page guard and controller;
Jinja renders the actual product template. No real provider/network.
"""
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock
from urllib.parse import parse_qs, urlencode, urlsplit
import json

from jinja2 import ChoiceLoader, DictLoader, Environment, FileSystemLoader

from test_vptutq_release import ClaimFields, functions

APP = Path(__file__).resolve().parents[1] / "food_order_app"
ORIGIN = "https://payment.example.test"
NOW = datetime(2026, 12, 28, 12)
ID = "synthetic-payment-profile"
PAYMENT = "Zalo payment OAuth callback"
DAILY = "Zalo OAuth callback"
AUTH_BEGIN = "/api/method/food_order_app.api.payment_request"
BASE = """<!doctype html><html><head><title>{{ title }}</title></head><body>{% block navbar %}{% endblock %}{% block page_content %}{% endblock %}{% block footer %}{% endblock %}</body></html>"""


class Redirect(Exception):
    pass


def deny(message, error):
    raise error(message)


class PaymentLanding(TestCase):
    def setUp(self):
        self.req = NS(method="GET", scheme="https", args=ClaimFields(), form=ClaimFields(),
                      headers={}, is_json=False)
        self.person = NS(name="map", zalo_id=ID, is_active=0, roles="User", oa_follower=0)
        self.row = NS(provider=PAYMENT, status="Authenticated", zalo_user="map", lunch_session=None,
                      vote_expires_at=NOW + timedelta(minutes=30), is_active=0)
        self.native = NS(is_vote_oauth_origin=Mock(return_value=True),
                         _current_session_row=Mock(return_value=self.row),
                         require_vote_csrf=Mock(return_value=self.row))
        self.f = NS(local=NS(request=self.req), flags=NS(), PermissionError=PermissionError,
                    Redirect=Redirect, throw=deny, db=NS(exists=lambda dt,s: s == "meal"))
        self.access = NS(no_store=Mock(), profile=Mock(return_value=self.person))
        self.web = functions("verified_web.py", {"require_profile", "site_page", "derive_id",
             "_explicit_id_claim", "_deny", "_redirect"},
             {"frappe": self.f, "json": json, "parse_qs": parse_qs, "urlsplit": urlsplit,
              "urlencode": urlencode, "strict_web_enabled": lambda: True,
              "production_origin": lambda: ORIGIN, "now_datetime": lambda: NOW,
              "DAILY_PROVIDER": DAILY, "PAYMENT_PROVIDER": PAYMENT,
              "access": self.access, "vote_auth": self.native})
        self.controller = functions("www/payment.py", {"get_context"}, self.web)["get_context"]
        self.env = Environment(loader=ChoiceLoader([DictLoader({"templates/web.html": BASE}),
                              FileSystemLoader(str(APP))]), autoescape=True)

    def context(self):
        ctx = NS()
        self.controller(ctx)
        self.assertEqual(ctx.no_cache, 1)
        self.assertTrue(ctx.verified_web)
        return ctx

    def render(self, ctx):
        return self.env.get_template("www/payment.html").render(
            vptutq_brand=lambda: NS(unit="Văn phòng Tỉnh uỷ tỉnh Tuyên Quang",
                title="Hệ thống quản lý hội nghị", logo="", copyright_lines=[]),
            frappe=NS(utils=NS(generate_hash=lambda n: "stub")), **vars(ctx))

    def redirect(self):
        with self.assertRaises(Redirect):
            self.context()
        return self.f.flags.redirect_location

    def test_valid_inactive_auth_does_not_restart_oauth_and_renders_no_finance(self):
        # R70 redirects to payment_request from this valid inactive session:
        # that creates another authenticated row and returns here forever.
        ctx = self.context()
        self.assertTrue(ctx.payment_activation_pending)
        html = self.render(ctx)
        self.assertIn("Tài khoản đang chờ kích hoạt", html)
        self.assertIn('href="/trang-chu"', html)
        for forbidden in ("payment-private-page", "food-order-payment-script", "qr-container",
                          "payment-request-list", "myCustomModal", "generate-qr-btn",
                          "/js/payment.js", "verified_web.js", ID):
            self.assertNotIn(forbidden, html)
        self.access.no_store.assert_called()
        self.native.require_vote_csrf.assert_not_called()
        self.assertFalse(hasattr(self.f.flags, "redirect_location"))
        self.assertEqual((self.person.is_active, self.person.roles, self.person.oa_follower), (0,"User",0))

    def test_mapped_active_profile_renders_existing_finance_and_optional_id_transport(self):
        self.row.is_active = self.person.is_active = 1
        ctx = self.context()
        self.assertFalse(ctx.payment_activation_pending)
        html = self.render(ctx)
        for control in ("payment-private-page", "food-order-payment-script", "qr-container",
                        "payment-request-list", "myCustomModal", "generate-qr-btn"):
            self.assertIn(control, html)
        self.assertNotIn("Tài khoản đang chờ kích hoạt", html)
        self.assertNotIn(ID, html)
        self.assertEqual(self.web["derive_id"]("payment"), ID)
        self.req.method = "POST"
        self.req.headers = {"Sec-Fetch-Site": "same-origin"}
        self.assertEqual(self.web["derive_id"]("payment", mutation=True), ID)
        self.native.require_vote_csrf.assert_called_with(payment=True, return_row=True)

    def test_legacy_matching_id_canonical_scrub_for_active_and_inactive(self):
        for active in (0, 1):
            with self.subTest(active=active):
                self.row.is_active = self.person.is_active = active
                self.req.args = ClaimFields({"zalo_id": ID})
                self.assertEqual(self.redirect(), "/payment")
                self.req.args = ClaimFields()
                self.assertEqual(self.context().payment_activation_pending, not active)

    def test_mismatch_duplicate_or_empty_id_never_confers_authority(self):
        for active in (0, 1):
            with self.subTest(active=active):
                self.row.is_active = self.person.is_active = active
                for claims in ({"zalo_id":"foreign"}, [("zalo_id",ID),("zalo_id",ID)], {"zalo_id":""}):
                    self.req.args = ClaimFields(claims)
                    with self.assertRaises(PermissionError):
                        self.context()

    def test_missing_expired_revoked_wrong_scope_reauth_not_pending(self):
        for failure in ("missing", "expired", "revoked", "daily-provider", "daily-session", "deleted-map"):
            with self.subTest(failure=failure):
                self.setUp()
                if failure == "missing": self.native._current_session_row.return_value = None
                elif failure == "expired": self.row.vote_expires_at = NOW
                elif failure == "revoked": self.row.status = "Revoked"
                elif failure == "daily-provider": self.row.provider = DAILY
                elif failure == "daily-session": self.row.lunch_session = "meal"
                elif failure == "deleted-map": self.access.profile.return_value = None
                self.assertEqual(self.redirect(), AUTH_BEGIN)

    def test_http_wrong_origin_or_post_page_still_denied(self):
        for failure in ("http","host","post"):
            with self.subTest(failure=failure):
                self.setUp()
                if failure == "http": self.req.scheme = "http"
                elif failure == "host": self.native.is_vote_oauth_origin.return_value = False
                else: self.req.method = "POST"
                with self.assertRaises(PermissionError):
                    self.context()

    def test_authenticated_inactive_landing_does_not_enable_any_finance_api(self):
        self.assertTrue(self.context().payment_activation_pending)
        # Payment uses derive_id+default active requirement for every
        # preview/read/create/check/history/approve operation.
        for mutation in (False, True):
            self.req.method = "POST" if mutation else "GET"
            self.req.headers = {"Sec-Fetch-Site":"same-origin"}
            with self.assertRaises(PermissionError):
                self.web["derive_id"]("payment", mutation=mutation)

    def test_inactive_status_conservative_on_row_map_disagreement(self):
        for flags in ((0,1),(1,0)):
            with self.subTest(flags=flags):
                self.row.is_active,self.person.is_active=flags
                self.assertTrue(self.context().payment_activation_pending)
