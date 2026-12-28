"""Only the after-commit daily worker may address an activated, account-bound OA follower."""
import unittest
from types import SimpleNamespace as Row
from unittest.mock import Mock, patch

import requests
import test_daily_adjustment_oa as daily


class BoundDaily(unittest.TestCase):
    def setUp(self):
        # Reuse synthetic Frappe + HTTP boundary without duplicating the daily suite.
        self.fixture = daily.Notices("test_new_dual_identity_blocks_raw_daily_sender")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        f = self.fixture
        self.profile = Row(name="bound-map", zalo_id="101", is_active=1, oa_follower=1)
        self.side = Row(name="bound", oa_uid="202")
        self.settings = Row(config="cfg", app_id="303", oa_id="404", scope="exact-scope")
        self.cfg = {"name":"cfg", "app_id":"303", "access_token":"synthetic", "need_relogin":0}
        f.fp.get_all.return_value=[self.cfg]
        f.fp.db.get_value.side_effect=self._read
        self.current=Mock(return_value="101")
        self.fixture.raw_guard.legacy_allowed.return_value=False
        self.fixture.raw_guard.recipient=Mock(side_effect=self._resolve)
        self.account=Mock(token="synthetic")
        self.settings_fn=Mock(return_value=self.settings)
        self.account_cls=Mock(return_value=self.account)
        import sys
        fakeprovider=daily.mod("food_order_app.vptutq_events.follower_provider", approved_settings=self.settings_fn,
                          Provider=self.account_cls, Hold=ValueError)
        cm=patch.dict(sys.modules,{"food_order_app.vptutq_events.follower_provider":fakeprovider})
        cm.start(); self.addCleanup(cm.stop)
        self.http=Mock()
        self.http.post.return_value=Mock(status_code=200,json=lambda:{"error":0,"data":{"message_id":"ack"}})
        self.client=patch.object(requests,"Session")
        self.factory=self.client.start()
        self.addCleanup(self.client.stop)
        self.factory.return_value.__enter__.return_value=self.http

    def _read(self,doctype,key,fields,**kwargs):
        if doctype=="VPTUTQ OA Follower" and key=={"state":"Linked","linked_map":"bound-map"}:
            return self.side.name if self.side else None
        if doctype=="Zalo User Map" and key=="bound-map":
            return self.profile
        if (doctype=="VPTUTQ OA Follower" and key=={"state":"Linked","linked_map":"bound-map",
                "app_uid":"101","account_scope":"exact-scope"}):
            return self.side
        return None

    def _resolve(self,profile,*,require_account,settings):
        return self.side.oa_uid if require_account and settings is self.settings and self.side else None

    def send(self):
        return self.fixture.sender.send_zalo_message("101","nội dung",profile_name="bound-map",
                                                    current_recipient=self.current)

    def test_bound_distinct_and_same_verified_address_only(self):
        for oa in ("202","101"):
            with self.subTest(oa=oa):
                self.side.oa_uid=oa
                self.assertEqual(self.send()["error"],0)
                call=self.http.post.call_args
                self.assertEqual(call.args,("https://openapi.zalo.me/v2.0/oa/message",))
                self.assertEqual(call.kwargs["json"]["recipient"],{"user_id":oa})
                self.assertEqual(call.kwargs["headers"]["access_token"],self.account.token)
                self.assertFalse(call.kwargs["allow_redirects"]); self.assertFalse(self.http.trust_env)
        self.assertEqual(self.account.verify_account.call_count,2)
        self.fixture.sent.assert_not_called()

    def test_preflight_off_inactive_wrong_config_collision_has_no_get_or_post(self):
        for case in ("off","inactive","wrong_config","collision","missing_scope","ambiguous_config","no_token","revoked","not_follower"):
            with self.subTest(case=case):
                self.settings_fn.return_value=None if case=="off" else self.settings
                self.profile.is_active=int(case!="inactive");self.profile.oa_follower=int(case!="not_follower")
                self.cfg.update(name="other" if case=="wrong_config" else "cfg",access_token="" if case=="no_token" else "synthetic")
                self.fixture.fp.get_all.return_value=[self.cfg]* (2 if case=="ambiguous_config" else 1)
                self.fixture.raw_guard.recipient.side_effect=(lambda *a,**k:None) if case=="collision" else self._resolve
                self.current.return_value=None if case=="revoked" else "101"
                self.side=None if case=="missing_scope" else Row(name="bound",oa_uid="202")
                with self.assertRaises(self.fixture.sender.DeliveryRejected):self.send()
        self.account.verify_account.assert_not_called(); self.http.post.assert_not_called(); self.fixture.sent.assert_not_called()

    def test_provider_failure_has_no_post(self):
        self.account.verify_account.side_effect=ValueError("unverified-token-details")
        with self.assertRaises(self.fixture.sender.DeliveryRejected) as result:self.send()
        self.assertNotIn("unverified-token",str(result.exception)); self.http.post.assert_not_called()

    def test_binding_rotation_revocation_and_token_change_during_get_hold(self):
        for case in ("rebind","revocation","token","slot","oa_addr","off","account_proof_token"):
            with self.subTest(case=case):
                self.side=Row(name="bound",oa_uid="202");self.current.return_value="101"
                self.cfg["access_token"]="synthetic";self.account.token="synthetic";self.settings_fn.return_value=self.settings
                def change():
                    if case=="rebind":self.side=None
                    if case=="revocation":self.current.return_value=None
                    if case=="token":self.cfg["access_token"]="other-token"
                    if case=="slot":self.side.name="new-observation"
                    if case=="oa_addr":self.side.oa_uid="203"
                    if case=="off":self.settings_fn.return_value=None
                    if case=="account_proof_token":self.account.token="other-proof"
                self.account.verify_account.side_effect=change
                with self.assertRaises(self.fixture.sender.DeliveryRejected):self.send()
        self.http.post.assert_not_called(); self.fixture.sent.assert_not_called()

    def test_connect_timeout_rechecks_authority_unknown_never_retries(self):
        def lost_authority(*a,**k):
            self.current.return_value=None
            raise requests.ConnectTimeout()
        self.http.post.side_effect=lost_authority
        with self.assertRaises(self.fixture.sender.DeliveryRejected):self.send()
        self.assertEqual(self.http.post.call_count,1)
        self.current.return_value="101";self.http.post.reset_mock();self.http.post.side_effect=requests.ReadTimeout()
        with self.assertRaises(self.fixture.sender.DeliveryUnknown):self.send()
        self.assertEqual(self.http.post.call_count,1)

    def test_native_rebind_does_not_fall_back_to_unbound_raw(self):
        # Native System Manager changed this map's login UID after linking;
        # the immutable observation still belongs to old app_uid=101.
        self.profile.zalo_id="102"; self.current.return_value="102"
        self.fixture.sent.return_value=Mock(status_code=200,json=lambda:{"error":0})
        self.fixture.raw_guard.legacy_allowed.return_value=True
        with self.assertRaises(self.fixture.sender.DeliveryRejected):
            self.fixture.sender.send_zalo_message("102","m",profile_name="bound-map",current_recipient=self.current)
        self.account.verify_account.assert_not_called()
        self.http.post.assert_not_called(); self.fixture.sent.assert_not_called()

    def test_historical_map_no_binding_keeps_existing_sender_no_get(self):
        self.side=None;self.fixture.raw_guard.legacy_allowed.return_value=True
        self.fixture.sent.return_value=Mock(status_code=200,json=lambda:{"error":0})
        self.assertEqual(self.send(),{"error":0})
        self.assertEqual(self.fixture.sent.call_args.kwargs["json"]["recipient"],{"user_id":"101"})
        self.account.verify_account.assert_not_called(); self.http.post.assert_not_called()
