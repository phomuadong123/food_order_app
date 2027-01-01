"""Synthetic wire/claim source fixtures; requests and Frappe replaced before import."""
import importlib.util
from datetime import datetime, timedelta
import json
import requests as real_requests
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from food_order_app import secure_oa
from food_order_app import vptutq_events as events
from food_order_app.vptutq_events import government_active_contract as contract, domain
import test_vptutq_events_production_oa as parent

ROOT = Path(__file__).resolve().parents[1]
UID = "990000000000000001"
OA = "990000000000000002"
APP = "990000000000000003"
NOW = 1_800_000_000_000


class ActiveSource(unittest.TestCase):
    def setUp(self):
        h = self.h = parent.ProductionOATests()
        h.setUp()
        self.addCleanup(h.doCleanups)
        h.fake.db.sql = Mock(return_value=((1,),))
        class SyntheticAdapter:
            def __init__(self,max_retries):
                self.max_retries=types.SimpleNamespace(total=max_retries)
                h.fake.adapter=self
            def send(self,prepared,**kwargs):
                body = json.loads(prepared.body) if prepared.body else None
                detail = dict(kwargs,headers=dict(prepared.headers),method=prepared.method)
                if body is not None:detail["json"]=body
                h.session.calls.append((prepared.url,detail))
                response=h.session.responses.pop(0)
                if isinstance(response,Exception):raise response
                return response
        h.request_module.Request=real_requests.Request
        h.request_module.adapters = types.SimpleNamespace(HTTPAdapter=SyntheticAdapter)
        h.session.mount = Mock()
        h.session.get_adapter = Mock(side_effect=lambda url:h.fake.adapter)
        h.session.post = Mock(side_effect=AssertionError("Session.post not permitted"))
        h.session.get = Mock(side_effect=AssertionError("Session.get not permitted"))
        h.fake.db.get_value.return_value = types.SimpleNamespace(name="owner-map", zalo_id=UID,
                                                                is_active=1, oa_follower=1)
        self.scope = secure_oa.Scope("credential", "vptutq.example.org", "https://vptutq.example.org",
                                    APP, OA, "http://10.0.0.1:3128")
        fake_identity = types.SimpleNamespace(recipient=Mock(return_value=UID), follower_scope=Mock(return_value="f"*64))
        name = "_synthetic_gov_active_text"
        spec = importlib.util.spec_from_file_location(name, ROOT/"food_order_app/secure_oa_active_text.py")
        self.mod = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"frappe": h.fake, "requests": h.request_module, name: self.mod}), \
             patch.object(events, "production_oa", h.module, create=True), \
             patch.object(events, "oa_identity", fake_identity, create=True):
            spec.loader.exec_module(self.mod)
        self.fake_identity = fake_identity
        self.original_adapter_contract=self.mod._adapter_native_contract
        self.signer = Ed25519PrivateKey.from_private_bytes(b"\x19"*32)  # deterministic SYNTHETIC test key only
        pub = self.signer.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
        p = patch.object(contract, "FEE_POLICY_SIGNER_PUBLIC_KEY_HEX", pub)
        p.start(); self.addCleanup(p.stop)
        self.policy = {"schema": contract.POLICY_SCHEMA, "site": self.scope.site, "origin": self.scope.origin,
                       "app_id": APP, "oa_id": OA, "credential_name": self.scope.name,
                       "approved": True, "exclusive_active_writer": True,
                       "fee_policy": "official-active-free-no-paid-path-exclusive", "proof_sha256": "a"*64,
                       "billing_evidence_sha256": "b"*64, "writer_evidence_sha256": "c"*64,
                       "issued_epoch_ms": NOW-5000, "expires_epoch_ms": NOW+10000, "recipient_scope": "owner",
                       "owner_map": "owner-map", "owner_oa_uid": UID}
        self.h.conf.update(vptutq_secure_text_transport=contract.MODE)
        self.sign_policy()
        self.account = {"error": 0, "data": {"oa_id": OA, "oa_type": 4, "is_verified": True}}
        for object_, attr, value in ((secure_oa, "scope", self.scope), (secure_oa, "matches", True),
                                      (self.mod,"_adapter_native_contract",True),
                                      (secure_oa, "access_token", "synthetic-token"),
                                      (secure_oa, "configure_session", True), (secure_oa, "_wire", self.account),
                                      (self.mod, "_current_membership_uid", UID),
                                      (self.mod, "_verify_conversation", {"verified": True, "basis": "record_and_text", "message_time": NOW}),
                                      (self.mod, "now_ms", NOW)):
            p = patch.object(object_, attr, return_value=value)
            p.start()
            self.addCleanup(p.stop)
        secure_oa.configure_session.side_effect=lambda f,s,settings:(setattr(s,"trust_env",False),setattr(s,"proxies",{"https":self.scope.proxy}),True)[2]
        self.recipient = Mock(return_value=UID)

    def sign_policy(self):
        raw = json.dumps(self.policy,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode("utf-8")
        self.h.conf["vptutq_government_active_text_policy"] = {"manifest": self.policy,
                            "signature": self.signer.sign(raw).hex()}

    def account_response(self):
        return parent.Reply(self.account)

    def q(self, remain, total=1000):
        return parent.Reply({"error": 0, "data": {"type": "active", "remain": remain, "total": total}})

    def ack(self, uid=UID):
        return parent.Reply({"error": 0, "data": {"user_id": uid, "message_id": "synthetic-message"}})

    def run_delivery(self):
        return self.mod.deliver("owner-map", UID, "Thông báo", self.recipient)

    def test_one_direct_text_with_dynamic_quota_and_verified_readback(self):
        self.h.session.responses = [self.account_response(), self.q(450), self.ack(), self.q(449)]
        outcome = self.run_delivery()
        self.assertEqual(outcome["state"], "verified")
        self.assertTrue(outcome["verified"])
        calls = self.h.session.calls
        self.assertEqual([v[0] for v in calls], [secure_oa.ACCOUNT_URL, contract.QUOTA_URL, contract.MESSAGE_URL, contract.QUOTA_URL])
        for i in (1, 3):
            self.assertNotIn("json", calls[i][1])
            self.assertNotIn("data", calls[i][1])
            self.assertEqual(calls[i][1]["headers"], {"access_token": "synthetic-token", "Content-Type": "application/json", "Content-Length":"0"})
        self.assertEqual(calls[2][1]["json"], {"recipient": {"user_id": UID}, "message": {"text": "Thông báo"}})
        self.assertTrue(all(item[1]["verify"] and item[1]["stream"] and item[1]["proxies"]=={"https":self.scope.proxy} for item in calls))
        self.assertEqual(self.h.fake.adapter.max_retries.total,0)
        self.h.session.mount.assert_called_once()
        self.h.session.post.assert_not_called();self.h.session.get.assert_not_called()
        self.h.fake.db.sql.assert_any_call("SELECT GET_LOCK(%s,0)", (self.h.fake.db.sql.call_args_list[0].args[1][0],))
        self.assertIn("RELEASE_LOCK", self.h.fake.db.sql.call_args.args[0])

    def test_zero_unknown_and_reactive_quota_never_send(self):
        for response, reason in [(self.q(0), "active_quota_insufficient"),
                                 (parent.Reply({"error": -235}), "active_quota_unavailable"),
                                 (parent.Reply({"error": 0, "data": {"type": "reply", "remain": 7, "total": 8}}), "active_quota_invalid")]:
            self.h.session.calls.clear()
            self.h.session.responses = [self.account_response(), response]
            result = self.run_delivery()
            self.assertEqual((result["state"], result["reason"], result["attempted"]), ("held", reason, False))
            self.assertEqual([v[0] for v in self.h.session.calls], [secure_oa.ACCOUNT_URL, contract.QUOTA_URL])

    def test_policy_disabled_expired_wrong_scope_no_provider(self):
        for key, bad in [("approved", False), ("exclusive_active_writer", False), ("expires_epoch_ms", NOW),
                         ("proof_sha256", "bad"), ("app_id", OA), ("owner_oa_uid", None)]:
            old = self.policy[key]
            self.policy[key] = bad
            self.sign_policy()
            self.assertEqual(self.run_delivery()["state"], "held")
            self.policy[key] = old
            self.sign_policy()
        self.h.request_module.Session.assert_not_called()
        secure_oa._wire.assert_not_called()

    def test_tamper_or_unpinned_key_or_missing_membership_no_provider(self):
        self.policy["proof_sha256"] = "d"*64  # signature now stale
        self.assertEqual(self.run_delivery()["state"], "held")
        self.sign_policy()
        with patch.object(contract, "FEE_POLICY_SIGNER_PUBLIC_KEY_HEX", None):
            self.assertEqual(self.run_delivery()["state"], "held")
        self.mod._current_membership_uid.return_value = None
        self.assertEqual(self.run_delivery()["reason"], "active_recipient_or_content_unavailable")
        self.h.fake.db.get_value.return_value.oa_follower = 0
        self.mod._current_membership_uid.return_value = UID
        self.assertEqual(self.run_delivery()["reason"], "active_recipient_or_content_unavailable")
        self.h.request_module.Session.assert_not_called()
        secure_oa._wire.assert_not_called()

    def test_read_only_owner_current_membership_resolver_without_legacy_flag_rewrite(self):
        # Exercise actual source resolver (not its usual isolated transport mock).
        import ast
        path = ROOT/"food_order_app/secure_oa_active_text.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        fn = next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name == "_current_membership_uid")
        scope = "f"*64; now = datetime(2027,1,1,8,0)
        member = types.SimpleNamespace(account_scope=Mock(return_value=scope), follows=Mock(return_value=True),
            now_datetime=lambda:now, FRESHNESS=timedelta(hours=48), shape=Mock(return_value="1=1"), digest=domain.digest)
        sync = types.SimpleNamespace(_run_authorized=Mock(return_value=True))
        profile = types.SimpleNamespace(name="owner-map",zalo_id=UID,is_active=1,oa_follower=0)
        proof = types.SimpleNamespace(app_uid=UID,oa_uid=UID,observation="obs",sync_run="nightly",
            proof_name="proof",checked_at=now-timedelta(hours=1),proof_key=domain.digest(["oa-membership-proof-v1",scope,"nightly","obs",UID,UID]),
            trigger="Nightly",status="Completed",business_actor=None,desk_actor=None)
        ctx = dict(frappe=self.h.fake,oa_identity=self.fake_identity,contract=contract,sha256=__import__("hashlib").sha256)
        exec(compile(ast.Module(body=[fn],type_ignores=[]),str(path),"exec"),ctx)
        self.h.fake.db.sql.return_value = [proof]
        with patch.object(events,"follower_membership",member,create=True), patch.object(events,"follower_sync",sync,create=True):
            self.assertEqual(ctx["_current_membership_uid"](self.mod.approved_settings(),profile),UID)
            query,params = self.h.fake.db.sql.call_args.args
            self.assertIn("ORDER BY pl.checked_at DESC",query)
            self.assertIn("p.membership_state=BINARY 'Following'",query)
            self.assertEqual(params[-2:],(now-member.FRESHNESS,now))
            self.assertEqual(profile.oa_follower,0)
            proof.proof_key="x"*64
            self.assertIsNone(ctx["_current_membership_uid"](self.mod.approved_settings(),profile))
            proof.proof_key=domain.digest(["oa-membership-proof-v1",scope,"nightly","obs",UID,UID]); member.follows.return_value=False
            self.assertIsNone(ctx["_current_membership_uid"](self.mod.approved_settings(),profile))
            member.follows.return_value=True
            proof.trigger="Owner verification"; proof.business_actor=profile.name
            att=types.SimpleNamespace(owner_map=profile.name,observation=proof.observation,sync_run=proof.sync_run,
                    membership_proof=proof.proof_name,account_scope=scope,recipient_hash=__import__("hashlib").sha256(UID.encode()).hexdigest(),
                    provider_observed_at=proof.checked_at,proof_expires_at=proof.checked_at+member.FRESHNESS)
            self.h.fake.db.sql.side_effect=[[proof],[att]]
            self.assertEqual(ctx["_current_membership_uid"](self.mod.approved_settings(),profile),UID)
            att.owner_map="foreign";self.h.fake.db.sql.side_effect=[[proof],[att]]
            self.assertIsNone(ctx["_current_membership_uid"](self.mod.approved_settings(),profile))
        self.h.request_module.Session.assert_not_called()
        secure_oa._wire.assert_not_called()

    def test_type_four_verified_same_account_and_current_owner_required(self):
        self.h.session.responses=[parent.Reply({"error":0,"data":{"oa_id":OA,"oa_type":2,"is_verified":True}})]
        self.assertEqual(self.run_delivery()["reason"], "active_account_unverified")
        self.assertEqual([v[0] for v in self.h.session.calls],[secure_oa.ACCOUNT_URL])
        self.h.session.calls.clear()
        self.recipient.return_value = OA
        self.assertEqual(self.run_delivery()["reason"], "active_recipient_or_content_unavailable")
        self.assertEqual(self.h.session.calls,[])

    def test_known_rejection_or_ambiguous_send_no_replay(self):
        for response, state in [(parent.Reply({"error": -235}), "rejected"),
                                (OSError("synthetic timeout"), "unknown"), (self.ack(OA), "unknown")]:
            self.h.session.calls.clear()
            self.h.session.responses = [self.account_response(), self.q(5), response]
            result = self.run_delivery()
            self.assertEqual(result["state"], state)
            self.assertTrue(result["attempted"])
            self.assertEqual([v[0] for v in self.h.session.calls], [secure_oa.ACCOUNT_URL, contract.QUOTA_URL, contract.MESSAGE_URL])
        self.mod._verify_conversation.assert_not_called()

    def test_ack_without_quota_decrement_is_not_fee_accounting_or_replay(self):
        self.mod._verify_conversation.return_value={"verified":False}
        for second in (self.q(450), self.q(1, total=5), parent.Reply({"error": -235})):
            self.h.session.calls.clear()
            self.h.session.responses = [self.account_response(), self.q(450), self.ack(), second]
            answer = self.run_delivery()
            self.assertEqual(answer["state"], "acknowledged")
            self.assertFalse(answer["verified"]);self.assertFalse(answer["fee_accounting_verified"])
            self.assertEqual(sum(v[0] == contract.MESSAGE_URL for v in self.h.session.calls), 1)
        self.assertEqual(self.mod._verify_conversation.call_count,3)

    def test_actual_unknown_shape_error0_accepted_once_and_no_fabricated_id(self):
        self.h.session.responses=[self.account_response(),self.q(1000),parent.Reply({"error":0,"data":{"opaque":"unknown"}}),self.q(1000)]
        answer=self.run_delivery()
        self.assertEqual(answer["state"],"acknowledged");self.assertFalse(answer["verified"])
        self.assertFalse(answer["fee_accounting_verified"]);self.assertNotIn("provider_message_id",answer)
        self.assertEqual(answer["quota_before"],answer["quota_after"])
        self.assertEqual(sum(v[0]==contract.MESSAGE_URL for v in self.h.session.calls),1)
        self.mod._verify_conversation.assert_not_called()

    def test_known_exact_history_without_decrement_verifies_receipt_not_fee(self):
        self.h.session.responses=[self.account_response(),self.q(1000),self.ack(),self.q(1000)]
        answer=self.run_delivery()
        self.assertTrue(answer["verified"]);self.assertFalse(answer["fee_accounting_verified"])
        self.assertEqual(answer["state"],"verified")

    def test_explicit_fee_marker_holds_accepted_no_other_call(self):
        self.h.session.responses=[self.account_response(),self.q(1000),parent.Reply({"error":0,"data":{"charged":1}})]
        answer=self.run_delivery()
        self.assertEqual(answer["state"],"acknowledged");self.assertFalse(answer["verified"])
        self.assertEqual(answer["reason"],"provider_ack_explicit_fee_marker")
        self.mod._verify_conversation.assert_not_called()
        self.assertEqual(sum(v[0]==contract.MESSAGE_URL for v in self.h.session.calls),1)

    def test_postquota_explicit_fee_marker_retains_accepted_no_history(self):
        self.h.session.responses=[self.account_response(),self.q(1000),self.ack(),parent.Reply({"error":0,"data":{"type":"active","remain":1000,"total":1000,"fee":0}})]
        answer=self.run_delivery()
        self.assertEqual(answer["state"],"acknowledged");self.assertEqual(answer["reason"],"provider_ack_explicit_fee_marker")
        self.assertFalse(answer["verified"]);self.mod._verify_conversation.assert_not_called()
    def test_prequota_fee_marker_never_sends(self):
        self.h.session.responses=[self.account_response(),parent.Reply({"error":0,"data":{"type":"active","remain":1000,"total":1000,"paid":False}})]
        answer=self.run_delivery()
        self.assertEqual(answer["reason"],"active_quota_explicit_fee_marker");self.assertFalse(answer["attempted"])
        self.assertEqual([x[0]for x in self.h.session.calls],[secure_oa.ACCOUNT_URL,contract.QUOTA_URL])
    def test_ack_without_conversation_record_not_delivered(self):
        self.mod._verify_conversation.return_value = {"verified": False}
        self.h.session.responses = [self.account_response(), self.q(15000, 20000), self.ack(), self.q(14999, 20000)]
        result = self.run_delivery()
        self.assertEqual((result["state"], result["verified"]), ("acknowledged", False))
        self.assertEqual(sum(v[0] == contract.MESSAGE_URL for v in self.h.session.calls), 1)

    def test_lock_lost_before_wire_no_send(self):
        original = self.h.fake.db.sql
        calls = []
        def lost(query, params):
            calls.append(query)
            if query.startswith("SELECT IS_USED_LOCK") and len([q for q in calls if q.startswith("SELECT IS_USED_LOCK")]) >= 3:
                return ((0,),)
            return ((1,),)
        self.h.fake.db.sql = Mock(side_effect=lost)
        self.h.session.responses = [self.account_response(), self.q(5)]
        self.assertEqual(self.run_delivery()["state"], "held")
        self.assertNotIn(contract.MESSAGE_URL, [v[0] for v in self.h.session.calls])
        self.h.fake.db.sql = original

    def test_prepared_exact_empty_body_and_live_installed_adapter_contract(self):
        with patch.object(self.mod,"requests",real_requests):
            self.assertTrue(self.original_adapter_contract())
            p=self.mod._prepared("POST",contract.QUOTA_URL,"synthetic-token")
            self.assertEqual(p.method,"POST");self.assertEqual(p.url,contract.QUOTA_URL)
            self.assertEqual(p.headers["Content-Length"],"0");self.assertIsNone(p.body)
            self.assertIsNone(self.mod._prepared("POST",contract.QUOTA_URL,"synthetic-token",payload={}))
            self.assertIsNone(self.mod._prepared("GET",contract.QUOTA_URL,"synthetic-token"))
            self.assertIsNone(self.mod._prepared("POST","https://other.example.com/oa/message","synthetic-token"))

    def test_redirect_never_reads_location_cookies_or_response_body(self):
        class Trap:
            status_code=302
            headers={"Location":"https://unapproved.example.com","Set-Cookie":"trap=1","Content-Type":"text/html"}
            iter_content=Mock(side_effect=AssertionError("redirect body must never be read"))
            close=Mock()
        a=Trap();self.h.session.responses=[self.account_response(),a]
        outcome=self.run_delivery()
        self.assertEqual(outcome["reason"],"active_quota_unavailable")
        a.iter_content.assert_not_called();a.close.assert_called_once()
        self.assertEqual([v[0] for v in self.h.session.calls],[secure_oa.ACCOUNT_URL,contract.QUOTA_URL])
        self.h.session.calls.clear();b=Trap();b.close=Mock();b.iter_content=Mock(side_effect=AssertionError("no eager read"))
        self.h.session.responses=[self.account_response(),self.q(1),b]
        outcome=self.run_delivery()
        self.assertTrue(outcome["attempted"]);self.assertEqual(outcome["state"],"unknown")
        b.iter_content.assert_not_called();b.close.assert_called_once()
        self.assertEqual([v[0] for v in self.h.session.calls],[secure_oa.ACCOUNT_URL,contract.QUOTA_URL,contract.MESSAGE_URL])
        self.h.session.post.assert_not_called();self.h.session.get.assert_not_called()

    def test_stale_quota_and_changed_recipient_no_send(self):
        # Simulate changing clock from inside response parsing deterministically.
        self.mod.now_ms.return_value = NOW
        orig = self.h.module._read_json
        def slow(response):
            result=orig(response)
            if isinstance(result.get("data"),dict) and result["data"].get("type")=="active":self.mod.now_ms.return_value=NOW+6000
            return result
        self.h.session.responses = [self.account_response(), self.q(4)]
        with patch.object(self.h.module, "_read_json", side_effect=slow):
            self.assertEqual(self.run_delivery()["reason"], "active_quota_stale")
        self.assertEqual([v[0] for v in self.h.session.calls], [secure_oa.ACCOUNT_URL, contract.QUOTA_URL])
        self.mod.now_ms.return_value = NOW
        self.h.session.calls.clear()
        self.h.session.responses = [self.account_response(), self.q(5)]
        def change(response):
            result=orig(response)
            if isinstance(result.get("data"),dict) and result["data"].get("type")=="active":self.recipient.return_value=OA
            return result
        with patch.object(self.h.module, "_read_json", side_effect=change):
            self.assertEqual(self.run_delivery()["reason"], "active_recipient_or_credential_changed")
        self.assertEqual([v[0] for v in self.h.session.calls], [secure_oa.ACCOUNT_URL, contract.QUOTA_URL])


if __name__ == "__main__":
    unittest.main()

