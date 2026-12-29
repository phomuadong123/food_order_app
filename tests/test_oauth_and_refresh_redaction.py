"""Offline checks for OAuth error and OA refresh log redaction. No provider calls."""
import json
import sys
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

from test_vptutq_release import functions


class OauthAndRefreshRedactionTests(unittest.TestCase):
    def setUp(self):
        self.frappe = NS(session=NS(user="Guest"), local=NS(response={}), db=Mock(),conf={},
                         clear_messages=Mock(), log_error=Mock())
        self.logger = Mock()
        self.strict = True
        self.origin = "https://stage.example.test"
        self.begin = Mock(return_value="SYNTHETIC_SIGNED_STATE")
        self.origin_ok = True
        self.resume=Mock(return_value=False) # no native browser session in this OAuth entry fixture
        self.requests = NS(post=Mock())
        self.api = functions("api.py", {"start_vote", "payment_request", "refresh_zalo_tokens", "zalo_log"}, {
            "frappe": self.frappe, "logger": self.logger, "json": json,
            "traceback": __import__("traceback"), "requests": self.requests,
            "strict_web_enabled": lambda: self.strict, "production_origin": lambda: self.origin,
            "ZALO_APP_ID": "synthetic-app", "REDIRECT_URI": "/synthetic-callback",
            "BASE_URL": self.origin, "get_url": lambda: self.origin,
        })
        self.config = {"name": "synthetic-config", "app_id": "synthetic-app",
                       "secret_key": "SYNTHETIC_PRIVATE_SECRET", "refresh_token": "SYNTHETIC_PRIVATE_OLD_REFRESH"}
        self.frappe.db.sql.return_value = [self.config]

    def oauth(self, name, **kwargs):
        verified=NS(resume_entry=self.resume)
        modules = {
            "food_order_app.verified_web":verified,
            "food_order_app.conference.demo": NS(demo_site=lambda: False, demo_vote=Mock()),
            "food_order_app.lunch_extensions.vote_auth": NS(begin_vote_oauth=self.begin,
                is_vote_oauth_origin=lambda _origin: self.origin_ok),
        }
        import food_order_app
        with patch.dict(sys.modules, modules),patch.object(food_order_app,"verified_web",verified,create=True):
            return self.api[name](**kwargs)

    def assert_logs_redacted(self):
        rendered = repr(self.frappe.log_error.mock_calls) + repr(self.logger.mock_calls)
        for marker in ("SYNTHETIC_PRIVATE_", "Traceback (most recent call last)"):
            self.assertNotIn(marker, rendered)

    def test_oauth_fault_has_generic_error_shape_and_no_raw_exception_or_queued_messages(self):
        for method, label in (("start_vote", "START_VOTE"), ("payment_request", "PAYMENT_REQUEST")):
            with self.subTest(method=method):
                self.setUp()
                self.begin.side_effect = RuntimeError("SYNTHETIC_PRIVATE_PROVIDER_PATH")
                result = self.oauth(method, session="synthetic-meal")
                self.assertEqual(result, {"error": "start_vote_failed",
                                          "detail": "Không thể mở xác thực Zalo. Vui lòng thử lại."})
                self.frappe.clear_messages.assert_called_once_with()
                self.logger.error.assert_called_once_with("[" + label + "] failed; error_type=%s", "RuntimeError")
                self.assertEqual(self.frappe.local.response, {})
                self.assert_logs_redacted()
                self.requests.post.assert_not_called()

    def test_oauth_initial_guest_redirect_state_and_strict_policy_preserved(self):
        for method, state in (("start_vote", "synthetic-meal"), ("payment_request", "payment_request")):
            with self.subTest(method=method):
                self.setUp()
                self.assertIsNone(self.oauth(method, session="synthetic-meal"))
                self.begin.assert_called_once_with(state)
                self.resume.assert_called_once_with("daily","synthetic-meal") if method=="start_vote" else self.resume.assert_called_once_with("payment")
                self.assertEqual(self.frappe.local.response["type"], "redirect")
                self.assertIn("state=SYNTHETIC_SIGNED_STATE", self.frappe.local.response["location"])
                self.assertIn("oauth.zaloapp.com", self.frappe.local.response["location"])
                self.frappe.local.response.clear()
                self.begin.reset_mock()
                self.origin_ok = False
                self.assertIsNone(self.oauth(method, session="synthetic-meal"))
                self.assertIn(self.origin + "/api/method/food_order_app.api." + method,
                              self.frappe.local.response["location"])
                self.begin.assert_not_called()
                self.strict = False
                self.assertEqual(self.oauth(method, session="synthetic-meal"),
                                 {"error": "vote_oauth_unavailable" if method == "start_vote" else "payment_oauth_unavailable"})
                self.requests.post.assert_not_called()

    def test_refresh_http_request_and_db_update_preserved_without_logging_tokens(self):
        data = {"access_token": "SYNTHETIC_PRIVATE_NEW_ACCESS", "refresh_token": "SYNTHETIC_PRIVATE_NEW_REFRESH"}
        self.requests.post.return_value = NS(status_code=200, text=json.dumps(data), json=lambda: data)
        result = self.api["refresh_zalo_tokens"]()
        self.assertEqual(result, data["access_token"])
        call = self.requests.post.call_args
        self.assertEqual(call.kwargs["headers"]["secret_key"], self.config["secret_key"])
        self.assertEqual(call.kwargs["data"]["refresh_token"], self.config["refresh_token"])
        self.assertEqual(call.kwargs["data"]["grant_type"], "refresh_token")
        self.assertEqual(call.kwargs["timeout"], 30)
        update = self.frappe.db.sql.call_args
        self.assertIn("UPDATE `tabZalo Config`", update.args[0])
        self.assertEqual(update.args[1], (data["access_token"], data["refresh_token"], self.config["name"]))
        self.frappe.db.commit.assert_called_once_with()
        self.assert_logs_redacted()
        self.assertIn("ZALO REFRESH SUCCESS", repr(self.frappe.log_error.mock_calls))
        self.assertIn("200", repr(self.frappe.log_error.mock_calls))

    def test_secure_oa_never_uses_legacy_plaintext_refresh(self):
        self.frappe.conf["vptutq_oa_secure_enabled"]=True
        self.assertIsNone(self.api["refresh_zalo_tokens"]())
        self.frappe.db.sql.assert_not_called();self.frappe.db.commit.assert_not_called();self.requests.post.assert_not_called()
        self.assert_logs_redacted()

    def test_refresh_provider_failure_json_parse_and_transport_fail_never_log_payload_or_write(self):
        for problem in ("provider-error", "bad-json", "transport-error", "no-config"):
            with self.subTest(problem=problem):
                self.setUp()
                sentinel = "SYNTHETIC_PRIVATE_PROVIDER_RESPONSE"
                if problem == "provider-error":
                    self.requests.post.return_value = NS(status_code=400, text=sentinel,
                        json=lambda: {"error": -1, "detail": sentinel})
                elif problem == "bad-json":
                    self.requests.post.return_value = NS(status_code=502, text=sentinel,
                        json=Mock(side_effect=ValueError(sentinel)))
                elif problem == "transport-error":
                    self.requests.post.side_effect = RuntimeError(sentinel)
                else:
                    self.frappe.db.sql.return_value = []
                self.assertIsNone(self.api["refresh_zalo_tokens"]())
                self.frappe.db.commit.assert_not_called()
                self.assertEqual(self.frappe.db.sql.call_count, 1)
                self.assert_logs_redacted()
                if problem == "no-config":
                    self.requests.post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
