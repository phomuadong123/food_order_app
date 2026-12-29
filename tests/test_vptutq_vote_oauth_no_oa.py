"""Fixed direct Social App OAuth callback. No OA database or network is needed."""
import sys
import json
from pathlib import Path
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
from urllib.parse import urlencode

from test_vptutq_release import functions

ORIGIN = "https://vptutq.example.org"
ID = "synthetic-profile"
SESSION = "synthetic-session"
PREFIX = "lunch-vote."
CONFERENCE = "/xac-nhan-com-hoi-nghi?conference=synthetic-conference"


class VoteOAuthWithoutOA(unittest.TestCase):
    def setUp(self):
        self.db = NS(sql=Mock(), exists=Mock(side_effect=lambda dt, value: "map" if dt == "Zalo User Map" else value == SESSION),
                     commit=Mock())
        self.frappe = NS(generate_hash=lambda **kw: "trace", log_error=Mock(), get_traceback=lambda: "static trace",
                         get_doc=Mock(), db=self.db)
        self.auth = NS(OAUTH_STATE_PREFIX=PREFIX, consume_vote_oauth=Mock(return_value=SESSION),
                       establish_from_legacy_callback=Mock())
        self.access = NS(profile=Mock(return_value="eligible"), eligible=Mock(return_value=True), redirect=lambda s:s)
        # Exact canonical target/object decision is owned by access.can_open_target;
        # mock its positive/negative decision here, and assert the callback delegates.
        self.access.can_open_target=Mock(side_effect=lambda user,path:user=="eligible" and path==CONFERENCE)
        self.dashboard = NS(callback=Mock(return_value="dashboard"))
        self.modules = {"food_order_app.lunch_extensions.vote_auth":self.auth,
                        "food_order_app.conference.access":self.access,
                        "food_order_app.conference.demo":NS(demo_site=lambda:False),
                        "food_order_app.dashboard_auth":self.dashboard}
        import food_order_app.conference as conference
        c = patch.object(conference, "access", self.access, create=True)
        c.start(); self.addCleanup(c.stop)
        self.strict = True
        self.token = NS(status_code=200,json=Mock(return_value={"access_token":"synthetic-token"}))
        self.profile = NS(status_code=200,json=Mock(return_value={"id":ID,"name":"Synthetic","error":0}),raise_for_status=Mock())
        self.requests = NS(post=Mock(return_value=self.token),get=Mock(return_value=self.profile))
        self.callback = functions("api.py", {"zalo_callback"}, {
            "frappe":self.frappe, "requests":self.requests, "strict_web_enabled":lambda:self.strict,
            "production_origin":lambda:ORIGIN, "ZALO_APP_ID":"synthetic-app", "ZALO_SECRET":"synthetic-secret",
            "random":NS(shuffle=lambda _:None), "now":lambda:"2026-12-28 12:00:00"})["zalo_callback"]
    def call(self, state=PREFIX+"bound"):
        with patch.dict(sys.modules,self.modules):
            return self.callback("synthetic-code",state)

    def test_clean_site_optional_proxy_and_config_are_not_read(self):
        for rows in ([],[{"proxy_url":None}],[{"proxy_url":""}],[{"proxy_url":"https://proxy.example.org"}],
                     [{"proxy_url":"http://hostile.example.org,https://another.example.org"}]):
            with self.subTest(config_count=len(rows), null=bool(rows and rows[0]["proxy_url"] is None)):
                self.db.sql.return_value=rows
                self.assertEqual(self.call(),"/vote?"+urlencode({"session":SESSION,"zalo_id":ID}))
        self.db.sql.assert_not_called()
        self.assertEqual(self.auth.consume_vote_oauth.call_count,5)
        self.auth.establish_from_legacy_callback.assert_called_with(SESSION,"map",verified_external_id=ID)
        self.assertEqual(self.requests.post.call_args.args,("https://oauth.zaloapp.com/v4/access_token",))
        self.assertEqual(self.requests.get.call_args.args,("https://graph.zalo.me/v2.0/me",))
        for wire in (self.requests.post,self.requests.get):
            self.assertFalse(wire.call_args.kwargs["allow_redirects"])
            self.assertNotIn("proxies",wire.call_args.kwargs)
        self.frappe.get_doc.assert_not_called();self.db.commit.assert_not_called()

    def test_redirect_responses_have_no_authentication_even_with_valid_body(self):
        for code in (301,302,303,307,308):
            with self.subTest(code=code):
                self.token.status_code=code
                self.assertEqual(self.call(),{"error":"token_failed"})
                self.requests.get.assert_not_called();self.token.json.assert_not_called()
                self.token.status_code=200;self.profile.status_code=code
                self.assertEqual(self.call(),{"error":"profile_api_failed"})
                self.profile.json.assert_not_called()
                self.requests.get.reset_mock();self.token.json.reset_mock()
        self.auth.establish_from_legacy_callback.assert_not_called()
        self.frappe.get_doc.assert_not_called();self.db.commit.assert_not_called()

    def test_existing_payment_and_conference_verified_profiles(self):
        self.auth.consume_vote_oauth.return_value="payment_request"
        self.assertEqual(self.call(),"/payment")
        self.auth.establish_from_legacy_callback.assert_called_with(None,"map",payment=True,verified_external_id=ID)
        self.auth.consume_vote_oauth.return_value="conference:"+CONFERENCE
        self.assertEqual(self.call(PREFIX+"conference:bound"),CONFERENCE)
        self.access.can_open_target.assert_called_once_with("eligible",CONFERENCE)
        self.auth.establish_from_legacy_callback.assert_called_with(None,"map",conference=True,verified_external_id=ID)
        self.db.sql.assert_not_called()
        self.frappe.get_doc.assert_not_called()

    def test_unmapped_conference_profile_denied_no_automatic_activation(self):
        self.auth.consume_vote_oauth.return_value="conference:"+CONFERENCE
        self.db.exists.return_value=None
        self.access.profile.return_value=None
        self.access.eligible.return_value=False
        self.assertEqual(self.call(PREFIX+"conference:bound"),{"error":"conference_identity_unavailable"})
        self.access.can_open_target.assert_called_once_with(None,CONFERENCE)
        self.auth.establish_from_legacy_callback.assert_not_called()
        self.frappe.get_doc.assert_not_called();self.db.commit.assert_not_called()

    def test_verified_profile_with_denied_conference_target_never_issues_session(self):
        self.auth.consume_vote_oauth.return_value="conference:/xac-nhan-com-hoi-nghi?conference=foreign"
        self.assertEqual(self.call(PREFIX+"conference:bound"),{"error":"conference_identity_unavailable"})
        self.access.can_open_target.assert_called_once_with("eligible","/xac-nhan-com-hoi-nghi?conference=foreign")
        self.auth.establish_from_legacy_callback.assert_not_called()
        self.frappe.get_doc.assert_not_called();self.db.commit.assert_not_called()

    def test_unknown_daily_and_payment_profile_stays_native_inactive_under_select_defaults(self):
        # Frappe 15 Document.insert calls _set_defaults() before validate.
        # With no explicit Select default, create_new chooses FIRST option.
        # Use the real current DocType and authority classifier to guard that
        # exact path; a missing roles field therefore must not pass this test.
        root=Path(__file__).resolve().parents[1]/"food_order_app"
        metadata=json.loads((root/"food_order_app/doctype/zalo_user_map/zalo_user_map.json").read_text(encoding="utf-8"))
        fields={field.get("fieldname"):field for field in metadata["fields"]}
        authority=functions("food_order_app/doctype/zalo_user_map/zalo_user_map.py", {"_authority"}, {})["_authority"]
        for state,payment in ((SESSION,False),("payment_request",True)):
            with self.subTest(payment=payment):
                self.auth.consume_vote_oauth.return_value=state
                self.db.exists.side_effect=lambda dt, value: None if dt=="Zalo User Map" else value==SESSION
                self.frappe.get_doc.reset_mock()
                user=NS(name="new-map",insert=Mock())
                wallet=NS(insert=Mock())
                def create(values):
                    if values["doctype"]=="Lunch Wallet":
                        return wallet
                    effective=dict(values)
                    for key in ("roles","is_active","oa_follower"):
                        field=fields[key]
                        default=field.get("default")
                        if default is None and field["fieldtype"]=="Select":
                            default=field["options"].split("\n",1)[0]
                        if effective.get(key) is None and default is not None:
                            effective[key]=default
                    def native_insert(**kw):
                        # Native ZaloUserMap.validate refuses any protected
                        # authority on first creation by the guest callback.
                        if authority(effective)!=("User",False,False):
                            raise PermissionError("Guest cannot set protected role")
                    user.insert.side_effect=native_insert
                    return user
                self.frappe.get_doc.side_effect=create
                target="/payment" if payment else "/vote?"+urlencode({"session":SESSION,"zalo_id":ID})
                self.assertEqual(self.call(),target)
                profile=self.frappe.get_doc.call_args_list[0].args[0]
                self.assertEqual((profile["doctype"],profile["zalo_id"],profile["roles"],profile["is_active"],profile["oa_follower"]),
                                 ("Zalo User Map", ID, "User", 0, 0))
                self.assertEqual(self.frappe.get_doc.call_args_list[1].args[0]["balance"],0)
                user.insert.assert_called_once_with(ignore_permissions=True)
                wallet.insert.assert_called_once_with(ignore_permissions=True)
                if payment:
                    self.auth.establish_from_legacy_callback.assert_called_with(None,"new-map",payment=True,verified_external_id=ID)
                else:
                    self.auth.establish_from_legacy_callback.assert_called_with(SESSION,"new-map",verified_external_id=ID)

    def test_invalid_state_or_disabled_mode_stops_before_oauth_and_dashboard_dispatch_unchanged(self):
        self.assertEqual(self.call("invalid"),{"error":"invalid_vote_state"})
        self.auth.consume_vote_oauth.return_value=None
        self.assertEqual(self.call(),{"error":"invalid_vote_state"})
        self.strict=False
        self.assertEqual(self.call(),{"error":"vote_oauth_unavailable"})
        self.assertEqual(self.call("lunch-dashboard.bound"),"dashboard")
        self.dashboard.callback.assert_called_once_with("synthetic-code","lunch-dashboard.bound")
        self.requests.post.assert_not_called();self.requests.get.assert_not_called()
        self.db.sql.assert_not_called()
