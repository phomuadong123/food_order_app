"""Regression coverage for the opt-in controlled-HTTP Vote handoff."""

import os
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_to_date, now_datetime

from food_order_app.lunch_extensions import permissions
from food_order_app.lunch_extensions.vote_auth import (
    HTTP_BOOTSTRAP_CSRF_COOKIE,
    HTTP_BROWSER_COOKIE,
    TOKEN_COOKIE,
    begin_http_vote_oauth,
    complete_http_vote_handoff,
    prepare_http_vote_handoff,
)


ORIGIN = "http://http-auth.example.invalid:8095"


class CookieRecorder:
    def __init__(self):
        self.values = {}
        self.deleted = []

    def set_cookie(self, name, value, **kwargs):
        self.values[name] = value

    def delete_cookie(self, names):
        self.deleted.extend(names if isinstance(names, (list, tuple)) else [names])


class TestVoteAuthSession(FrappeTestCase):
    def setUp(self):
        super().setUp()
        marker = uuid4().hex
        self.user = frappe.get_doc(
            {
                "doctype": "Zalo User Map",
                "zalo_id": f"http-auth-{marker}",
                "full_name": f"HTTP Auth {marker[:6]}",
                "roles": "User",
                "is_active": 1,
            }
        ).insert(ignore_permissions=True).name
        instant = now_datetime()
        self.meal = frappe.get_doc(
            {
                "doctype": "Lunch Session",
                "session_name": marker,
                "date": instant.date(),
                "start_date": add_to_date(instant, hours=-1),
                "end_date": add_to_date(instant, hours=1),
                "status": "Open",
            }
        ).insert(ignore_permissions=True).name
        self.environment = patch.dict(
            os.environ,
            {
                "LUNCH_EXTENSIONS_ENABLED": "on",
                "LUNCH_EXTENSIONS_HTTP_AUTH_ENABLED": "on",
                "LUNCH_EXTENSIONS_HTTP_AUTH_ORIGIN": ORIGIN,
            },
            clear=False,
        )
        self.environment.start()
        self.previous_request = getattr(frappe.local, "request", None)
        self.previous_cookie_manager = getattr(frappe.local, "cookie_manager", None)

    def tearDown(self):
        frappe.local.request = self.previous_request
        frappe.local.cookie_manager = self.previous_cookie_manager
        self.environment.stop()
        super().tearDown()

    @staticmethod
    def _request(*, method, cookies=None, headers=None, host="http-auth.example.invalid:8095"):
        return SimpleNamespace(
            method=method,
            scheme="http",
            host=host,
            cookies=cookies or {},
            headers=headers or {},
        )

    def test_http_handoff_is_one_time_and_identity_bound(self):
        bootstrap_manager = CookieRecorder()
        frappe.local.request = self._request(method="GET")
        frappe.local.cookie_manager = bootstrap_manager
        state = begin_http_vote_oauth(self.meal)
        handoff = prepare_http_vote_handoff(state, self.user)
        self.assertTrue(handoff)

        final_manager = CookieRecorder()
        bootstrap = bootstrap_manager.values[HTTP_BOOTSTRAP_CSRF_COOKIE]
        frappe.local.request = self._request(
            method="POST",
            cookies={
                HTTP_BROWSER_COOKIE: bootstrap_manager.values[HTTP_BROWSER_COOKIE],
                HTTP_BOOTSTRAP_CSRF_COOKIE: bootstrap,
            },
            headers={"Origin": ORIGIN, "X-Lunch-Vote-Bootstrap-CSRF": bootstrap},
        )
        frappe.local.cookie_manager = final_manager
        self.assertTrue(complete_http_vote_handoff(handoff["handoff"])["success"])
        self.assertIn(TOKEN_COOKIE, final_manager.values)
        self.assertIn(HTTP_BROWSER_COOKIE, final_manager.deleted)
        self.assertIn(HTTP_BOOTSTRAP_CSRF_COOKIE, final_manager.deleted)

        frappe.local.request = self._request(
            method="POST",
            cookies={
                TOKEN_COOKIE: final_manager.values[TOKEN_COOKIE],
                "lunch_vote_csrf": final_manager.values["lunch_vote_csrf"],
            },
            headers={
                "Origin": ORIGIN,
                "X-Lunch-Vote-CSRF": final_manager.values["lunch_vote_csrf"],
            },
        )
        self.assertEqual(permissions.get_current_requester_principal(required=True).zalo_user, self.user)
        self.assertIsNone(permissions.get_current_manager_principal())
        with self.assertRaises(frappe.PermissionError):
            complete_http_vote_handoff(handoff["handoff"])
