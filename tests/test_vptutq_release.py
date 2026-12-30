"""Offline checks for VPTUTQ release rules and session boundaries."""
import ast
import json
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1] / "food_order_app"


def functions(relative, names, context):
    tree = ast.parse((ROOT / relative).read_text(encoding="utf-8-sig"))
    nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    if len(nodes) != len(names):
        raise AssertionError("Release functions missing")
    for node in nodes:
        node.decorator_list = []
    from food_order_app import person_names
    context.setdefault("person_names",person_names)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), relative, "exec"), context)
    return context


class ClaimFields:
    """Duplicate-preserving synthetic request field container."""
    def __init__(self, pairs=()):
        self.pairs = list(pairs.items()) if isinstance(pairs, dict) else list(pairs)

    def __bool__(self):
        return bool(self.pairs)

    def getlist(self, name):
        return [v for k, v in self.pairs if k == name]

    def to_dict(self, flat=True):
        return {k: self.getlist(k)[0] if flat else self.getlist(k) for k, _ in self.pairs}


class ReleasePolicyTests(unittest.TestCase):
    def setUp(self):
        self.conf = {}
        self.local = SimpleNamespace(site="stage.example.test")
        self.environ = {}
        self.policy = functions(
            "release_policy.py", {"isolated_demo", "strict_web_enabled", "production_origin"},
            {"frappe": SimpleNamespace(conf=self.conf, local=self.local),
             "os": SimpleNamespace(environ=self.environ), "urlsplit": urlsplit,
             "ipaddress": __import__("ipaddress"), "vote_oauth_origin": lambda value: value},
        )

    def test_default_does_not_enable_live_transport(self):
        self.assertFalse(self.policy["strict_web_enabled"]())
        self.assertIsNone(self.policy["production_origin"]())

    def test_explicit_https_settings_match(self):
        self.environ["BASE_URL"] = "https://stage.example.test"
        self.conf.update(host_name=self.environ["BASE_URL"], vptutq_verified_web=True)
        self.assertEqual(self.policy["production_origin"](), self.environ["BASE_URL"])

    def test_demo_keeps_live_transport_off(self):
        self.local.site = "vptutq.localhost"
        self.environ["BASE_URL"] = "https://stage.example.test"
        self.conf.update(host_name=self.environ["BASE_URL"], vptutq_verified_web=True)
        self.assertTrue(self.policy["isolated_demo"]())
        self.assertIsNone(self.policy["production_origin"]())


class WebsiteIdentityTests(unittest.TestCase):
    def setUp(self):
        self.when = datetime(2026, 1, 12, 9)
        self.csrf = []
        self.req = SimpleNamespace(method="GET", headers={}, args=ClaimFields(), form=ClaimFields(), is_json=False)
        self.rows = {
            False: SimpleNamespace(provider="Zalo OAuth callback", status="Authenticated", zalo_user="account",
                                   lunch_session="meal", vote_expires_at=self.when + timedelta(hours=2), is_active=1),
            True: SimpleNamespace(provider="Zalo payment OAuth callback", status="Authenticated", zalo_user="account",
                                  lunch_session=None, vote_expires_at=self.when + timedelta(hours=2), is_active=1),
        }
        self.profile = SimpleNamespace(zalo_id="fake-01", is_active=1)
        self.web = functions(
            "verified_web.py", {"require_profile", "derive_id", "_explicit_id_claim", "_deny"},
            {"frappe": SimpleNamespace(local=SimpleNamespace(request=self.req), PermissionError=PermissionError,
                                       throw=lambda message, error: self.deny(error, message)),
             "DAILY_PROVIDER": "Zalo OAuth callback", "PAYMENT_PROVIDER": "Zalo payment OAuth callback",
             "strict_web_enabled": lambda: True, "production_origin": lambda: "https://stage.example.test",
             "now_datetime": lambda: self.when,
             "access": SimpleNamespace(no_store=lambda: None, profile=lambda _, lock=False: self.profile),
             "vote_auth": SimpleNamespace(is_vote_oauth_origin=bool, _current_session_row=lambda payment=False: self.rows[payment],
                                         require_vote_csrf=lambda payment, return_row=False: self.csrf.append(payment) or self.rows[payment])},
        )

    @staticmethod
    def deny(error, message):
        raise error(message)

    def test_daily_read_uses_verified_session(self):
        self.assertEqual(self.web["derive_id"]("daily", "meal"), "fake-01")
        self.assertEqual(self.csrf, [])

    def test_payment_write_uses_payment_csrf(self):
        self.req.method = "POST"
        self.req.headers["Sec-Fetch-Site"] = "same-origin"
        self.assertEqual(self.web["derive_id"]("payment", mutation=True), "fake-01")
        self.assertEqual(self.csrf, [True])

    def test_expired_session_cannot_read_private_data(self):
        self.rows[False].vote_expires_at = self.when
        with self.assertRaises(PermissionError):
            self.web["derive_id"]("daily", "meal")


class ConferenceResponseTests(unittest.TestCase):
    def test_meal_calendar_date_rejects_impossible_days_not_outside_event_days(self):
        from datetime import date

        def reject(message):
            raise ValueError(message)

        parse = functions("conference/api.py", {"_meal_date"}, {
            "date": date, "frappe": SimpleNamespace(throw=reject),
        })["_meal_date"]
        for value in ("2024-02-29", "2027-01-24"):
            self.assertEqual(parse(value), value)
        for value in ("2027-02-29", "2027-02-30", "", None):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "Ngày bữa ăn không hợp lệ"):
                parse(value)

    def test_replacement_records_withdrawal_without_declining_other_meals(self):
        events = []
        conf = SimpleNamespace(meals=[SimpleNamespace(name=x) for x in ("morning", "noon", "evening")])

        class Invitation(SimpleNamespace):
            def update(self, values):
                self.__dict__.update(values)

            def save(self, **_):
                return None

        def check(ok, text):
            if not ok:
                raise ValueError(text)

        invite = Invitation(name="invite", guest_name="Test", answers='{"morning": "yes"}')
        api = functions(
            "conference/api.py", {"_save_answers"},
            {"_check": check, "_data": lambda text, default: json.loads(text) if text else default,
             "_event": lambda conf, action, details, name: events.append(details),
             "_meals": lambda _: [], "frappe": SimpleNamespace(as_json=json.dumps), "now_datetime": datetime.now},
        )
        self.assertTrue(api["_save_answers"](conf, invite, {"noon": "yes"}, "Test", replace_answers=True))
        self.assertEqual(json.loads(invite.answers), {"noon": "yes"})
        self.assertEqual(events[0]["before"], {"morning": "yes"})
        self.assertFalse(api["_save_answers"](conf, invite, {"noon": "yes"}, "Test", replace_answers=True))
        self.assertEqual(len(events), 1)


if __name__ == "__main__":
    unittest.main()
