"""Offline regressions for private daily roster reads; no real DB or network."""
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS
import sys
import unittest
from unittest.mock import Mock, patch

from food_order_app import qa_origin
from test_public_vote_boundaries import function

ROOT = Path(__file__).resolve().parents[1] / "food_order_app"


class PresentationRosterTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 24)
        self.request = NS(method="GET", scheme="https", host="stage.example.test")
        self.profile = NS(name="actor", roles="User", is_active=1, zalo_id="verified-fixture")
        self.row = NS(name="auth", zalo_user="actor", lunch_session="lunch", status="Authenticated",
                      provider="Zalo OAuth callback", vote_expires_at=self.now + timedelta(hours=1), is_active=1)
        self.principal = NS(vote_session="auth", zalo_user="actor", lunch_session="lunch")
        self.origin = "https://stage.example.test"
        self.strict = True
        self.frappe = NS(local=NS(site="stage.example.test", request=self.request),
                         flags=NS(vptutq_presentation=None), form_dict={}, conf={},
                         session=NS(user="Guest"), db=Mock(),
                         get_doc=Mock(return_value=NS(date=date(2026, 12, 23))),
                         PermissionError=PermissionError, throw=self.deny, clear_messages=Mock())
        self.frappe.db.sql.return_value = [{"voter_name": "Người đăng ký"}]
        self.no_store = Mock()
        self.access = NS(no_store=self.no_store, profile=Mock(return_value=self.profile),
                         role=lambda user: user.roles if user and user.is_active else "",
                         eligible=lambda user: bool(user and user.zalo_id and user.is_active))
        self.auth = NS(is_vote_oauth_origin=lambda origin: bool(origin and self.request.host == origin.split("//")[1]),
                       _current_session_row=Mock(side_effect=lambda **_: self.row),
                       get_current_vote_principal=Mock(side_effect=self.current_principal))
        self.identity = Mock(side_effect=self.slot_identity)
        self.session_allowed = Mock(side_effect=lambda row: row.provider == "VPTUTQ presentation:aaaaaaaaaaaaaaaa"
                                    and self.frappe.flags.vptutq_presentation.get("user") == row.zalo_user
                                    and self.frappe.flags.vptutq_presentation.get("session") == row.lunch_session)
        self.registry = {"grants": {
            "same": {"scope": "daily", "session": "lunch", "user": "other"},
            "other-meal": {"scope": "daily", "session": "dinner", "user": "unrelated"},
            "other-scope": {"scope": "conference", "session": "lunch", "user": "delegate"},
            "expired-qa": {"scope": "daily", "session": "lunch", "user": "expired", "qa_only": True,
                           "qa_until": str(self.now - timedelta(seconds=1))},
        }}
        context = {"frappe": self.frappe, "access": self.access, "vote_auth": self.auth,
                   "now_datetime": lambda: self.now, "production_origin": lambda: self.origin,
                   "qa_origin": qa_origin, "_deny": lambda: self.deny("Denied", PermissionError),
                   "DAILY_PROVIDER": "Zalo OAuth callback", "PAYMENT_PROVIDER": "Zalo payment OAuth callback"}
        verified = NS(require_profile=function("verified_web.py", "require_profile", context.copy()),
                      _qa_request_kind=function("verified_web.py", "_qa_request_kind", context.copy()),
                      _deny=context["_deny"])
        modules = {"food_order_app.conference": NS(access=self.access),
                   "food_order_app.conference.access": self.access,
                   "food_order_app.verified_web": verified,
                   "food_order_app.demo_access": NS(get_registry=lambda: self.registry, session_allowed=self.session_allowed),
                   "food_order_app.demo_vote": NS(_identity=self.identity),
                   "food_order_app.lunch_extensions": NS(vote_auth=self.auth),
                   "food_order_app.lunch_extensions.vote_auth": self.auth,
                   "food_order_app.lunch_extensions.permissions": NS(MANAGER_ROLES={"Admin", "Quản trị bếp"}),
                   "food_order_app.conference.demo": NS(OFFICE_USER="office@example.test", KITCHEN_USER="bep@example.test",
                                                        DAILY_USERS=["fixture1@example.test", "fixture2@example.test"])}
        self.mods = patch.dict(sys.modules, modules)
        self.mods.start(); self.addCleanup(self.mods.stop)
        self.roster = function("api.py", "get_session_votes", {
            "frappe": self.frappe, "strict_web_enabled": lambda: self.strict, "datetime": datetime,
            "timedelta": timedelta, "getdate": lambda value: value,
            "now_datetime": lambda: self.now, "get_datetime": lambda value: datetime.fromisoformat(value),
            "logger": Mock(), "traceback": Mock(),
        })

    @staticmethod
    def deny(message, error=PermissionError):
        raise error(message)

    def current_principal(self, **_):
        if (not self.row or self.row.status != "Authenticated" or self.row.vote_expires_at <= self.now
                or not self.row.is_active):
            raise PermissionError("Denied")
        return self.principal

    def slot_identity(self, session):
        principal = self.current_principal()
        if principal.lunch_session != session or self.frappe.flags.vptutq_presentation["session"] != session:
            raise PermissionError("Denied")
        return self.profile

    def configure_qa(self, *, slot=True):
        self.strict = False
        self.request.scheme = "http"
        self.request.host = "show-aaaaaaaaaaaaaaaa.localhost:18188" if slot else "localhost:18188"
        self.frappe.local.site = "vptutq-qa.localhost"
        self.frappe.conf.update(vptutq_qa_site=self.frappe.local.site, vptutq_demo=True,
                               host_name="http://localhost:18188", vptutq_qa_origin="http://localhost:18188")
        if slot:
            self.frappe.flags.vptutq_presentation = {"scope": "daily", "session": "lunch", "user": "actor"}
            self.row.provider = "VPTUTQ presentation:aaaaaaaaaaaaaaaa"
        else:
            self.frappe.session.user = "fixture1@example.test"
            self.row.provider = "Local daily demo"

    def deny_without_roster_query(self, session="lunch"):
        with self.assertRaises(PermissionError): self.roster(session)
        self.no_store.assert_called()
        self.frappe.get_doc.assert_not_called()
        self.frappe.db.sql.assert_not_called()

    def query(self, session="lunch"):
        self.assertTrue(self.roster(session)["success"])
        self.no_store.assert_called()
        return self.frappe.db.sql.call_args.args

    def test_unconfigured_or_broad_demo_flags_never_authorize_guest_roster(self):
        self.strict = False
        self.frappe.session.user = "Administrator"  # Frappe account alone is not a Vote identity.
        self.deny_without_roster_query()
        self.frappe.flags.vptutq_presentation = {"scope": "daily", "session": "lunch", "user": "actor"}
        self.deny_without_roster_query()
        self.auth._current_session_row.assert_not_called()
        self.identity.assert_not_called()

    def test_strict_wrong_origin_missing_config_wrong_method_wrong_session_expired(self):
        for failure in ("mixed-config", "wrong-origin", "insecure-http", "post", "no-cookie", "wrong-session", "expired", "wrong-provider", "inactive"):
            with self.subTest(failure=failure):
                self.setUp()
                if failure == "mixed-config": self.origin = None
                elif failure == "wrong-origin": self.request.host = "other.example.test"
                elif failure == "insecure-http": self.request.scheme = "http"
                elif failure == "post": self.request.method = "POST"
                elif failure == "no-cookie": self.row = None
                elif failure == "wrong-session": self.row.lunch_session = "different"
                elif failure == "expired": self.row.vote_expires_at = self.now
                elif failure == "wrong-provider": self.row.provider = "Local daily demo"
                elif failure == "inactive": self.row.is_active = 0
                self.deny_without_roster_query()
                if failure in ("mixed-config", "wrong-origin", "insecure-http", "post"):
                    self.auth._current_session_row.assert_not_called()

    def test_user_and_desk_role_read_only_their_verified_rows(self):
        for role in ("User", "System Manager", "Lunch Management"):
            with self.subTest(role=role):
                self.profile.roles = role
                query, args = self.query()
                self.assertIn("lo.zalo_user = %s", query)
                self.assertEqual(args[-3:], ("lunch", "actor", "actor"))

    def test_production_managers_read_only_bound_session(self):
        for role in ("Admin", "Quản trị bếp"):
            with self.subTest(role=role):
                self.profile.roles = role
                query, args = self.query()
                self.assertIn("WHERE lo.session = %s", query)
                self.assertEqual(args[-3:], ("lunch", None, None))

    def test_slot_user_and_manager_are_session_and_roster_bound(self):
        self.configure_qa()
        query, args = self.query()
        self.assertEqual(args[-3:], ("lunch", "actor", "actor"))
        self.profile.roles = "Admin"
        query, args = self.query()
        self.assertIn("lo.zalo_user IN %s", query)
        self.assertEqual(args[-1], ("actor", "other"))

    def test_slot_wrong_host_forged_provider_expired_wrong_session_no_grant(self):
        for failure in ("host", "provider", "expired", "session", "no-grant"):
            with self.subTest(failure=failure):
                self.setUp(); self.configure_qa()
                if failure == "host": self.request.host = "unrelated.example.test"
                elif failure == "provider": self.row.provider = "Zalo OAuth callback"
                elif failure == "expired": self.row.vote_expires_at = self.now
                elif failure == "session": self.principal.lunch_session = "other"
                elif failure == "no-grant": self.frappe.flags.vptutq_presentation = None
                self.deny_without_roster_query()

    def test_local_cookie_user_and_manager_bounded_to_synthetic_accounts(self):
        self.configure_qa(slot=False)
        query, args = self.query()
        self.assertEqual(args[-3:], ("lunch", "actor", "actor"))
        self.profile.roles = "Admin"
        query, args = self.query()
        self.assertIn("zum.zalo_id IN %s", query)
        self.assertEqual(set(args[-1]), {"vptutq-demo-office", "vptutq-demo-bep", "vptutq-demo-fixture1", "vptutq-demo-fixture2"})

    def test_local_cookie_is_required_and_must_match_session(self):
        for failure in ("no-cookie", "wrong-provider", "wrong-session", "expired"):
            with self.subTest(failure=failure):
                self.setUp(); self.configure_qa(slot=False)
                if failure == "no-cookie": self.row = None
                elif failure == "wrong-provider": self.row.provider = "Zalo OAuth callback"
                elif failure == "wrong-session": self.principal.lunch_session = "different"
                elif failure == "expired": self.row.vote_expires_at = self.now
                self.deny_without_roster_query()

    def test_malformed_session_and_caller_supplied_identity_fail_before_auth(self):
        for session in (None, "", ["lunch"]): self.deny_without_roster_query(session)
        self.frappe.form_dict["zalo_id"] = "spoofed"
        self.deny_without_roster_query()
        self.auth._current_session_row.assert_not_called()

    def test_grant_entry_uses_existing_read_route(self):
        template = (ROOT / "www/vote.html").read_text(encoding="utf-8")
        self.assertIn('method === "get_session_votes" ? "/api/method/food_order_app.api.get_session_votes"', template)
        self.assertIn('scopedVoteCall("get_session_votes", { session })', template)
