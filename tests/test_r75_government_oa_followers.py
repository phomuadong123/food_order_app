"""Government OA V2 source-only follower contract; no real Frappe, API or provider.
Use explicit synthetic fixture coordinates and the actual product Provider.
"""
import json
import re
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import test_vptutq_oa_followers as inherited

UID="900000000000000011"
APP="900000000000000012"
ABSENT="900000000000000013"
ROW=inherited.Row


class Response:
    status_code=200;headers={}
    def __init__(self,data,error=0):self.payload={"error":error,"data":data}
    def __enter__(self):return self
    def __exit__(self,*args):pass


class GovernmentFollowers(unittest.TestCase):
    def setUp(self):
        f=inherited.Followers("test_official_list_details_and_independent_gate")
        try:f.setUp()
        except Exception:f.doCleanups();raise
        self.addCleanup(f.doCleanups);self.f=f.f;self.p=f.provider;self.s=f.sync
        # Use the real numeric normalizer, not a permissive test approximation.
        self.p._numeric_uid=inherited.source_fn("vptutq_events/production_oa.py","_numeric_uid",{"re":re})
        self.v3=f.settings
        self.gov=self.p.Settings(self.v3.site,self.v3.origin,self.v3.config,self.v3.app_id,self.v3.oa_id,self.p.GOV_TRANSPORT)
        self.account={"oaid":self.gov.oa_id,"is_verified":True,"oa_type":4}
    def configured(self):
        self.f.conf.update(vptutq_oa_follower_sync_approved=True,vptutq_oa_follower_sync_transport=self.p.GOV_TRANSPORT,
            vptutq_oa_follower_sync_site=self.gov.site,vptutq_oa_follower_sync_origin=self.gov.origin,
            vptutq_oa_follower_sync_zalo_config=self.gov.config,vptutq_oa_follower_sync_app_id=self.gov.app_id,
            vptutq_oa_follower_sync_oa_id=self.gov.oa_id,vptutq_oa_follower_sync_oa_type=4,vptutq_oa_secure_enabled=True)
    def wire(self,settings=None):
        settings=settings or self.gov;http=Mock()
        def secure_configure(f,session,settings):session.trust_env=False;session.proxies={"https":"http://synthetic.invalid:443"};return True
        for cm in (patch.object(self.p.requests,"Session",return_value=http),patch.object(self.p.secure_oa,"configure_session",side_effect=secure_configure),
                   patch.object(self.p,"_token",return_value="synthetic-private"),patch.object(self.p.time,"sleep",lambda _:None)):
            cm.start();self.addCleanup(cm.stop)
        provider=self.p.Provider(settings);self.addCleanup(provider.close)
        return provider,http
    def test_config_explicit_type4_secure_exact_scope_no_automatic_fallback(self):
        p=self.p;self.assertIsNone(p.approved_settings());self.configured()
        with patch.dict(p.os.environ,ZALO_APP_ID=self.gov.app_id),patch.object(p.secure_oa,"matches",return_value=True) as matches:
            self.assertEqual(p.approved_settings(),self.gov);self.assertEqual(self.gov.scope,self.v3.scope)
            matches.assert_called_with(self.f,self.gov)
            for key,bad in (("vptutq_oa_follower_sync_oa_type","4"),("vptutq_oa_follower_sync_oa_type",True),
                ("vptutq_oa_follower_sync_oa_type",4.0),("vptutq_oa_follower_sync_oa_type",2),
                ("vptutq_oa_secure_enabled",False),("vptutq_oa_follower_sync_transport","automatic"),
                ("vptutq_oa_follower_sync_approved",False),("vptutq_oa_follower_sync_site","foreign.example.com")):
                old=self.f.conf[key];self.f.conf[key]=bad
                self.assertIsNone(p.approved_settings());self.f.conf[key]=old
            matches.return_value=False;self.assertIsNone(p.approved_settings())
        with patch.dict(p.os.environ,ZALO_APP_ID=ABSENT),patch.object(p.secure_oa,"matches",return_value=True):
            self.assertIsNone(p.approved_settings())
        # No extra type field needed for existing V3; mode is never guessed.
        self.f.conf.update(vptutq_oa_follower_sync_transport="zalo-v3",vptutq_oa_secure_enabled=False)
        with patch.dict(p.os.environ,ZALO_APP_ID=self.gov.app_id):self.assertEqual(p.approved_settings(),self.v3)
    def test_gov_token_never_plaintext_even_if_config_changes(self):
        self.configured()
        with patch.object(self.p,"approved_settings",return_value=self.gov),patch.object(self.p.secure_oa,"access_token",return_value="synthetic") as secure:
            self.assertEqual(self.p._token(self.gov),"synthetic");secure.assert_called_once_with(self.f,self.gov)
            self.f.db.get_value.assert_not_called();self.f.db.rollback.assert_called_once_with()
            self.f.conf["vptutq_oa_secure_enabled"]=False
            with self.assertRaisesRegex(self.p.Hold,"provider_configuration_unavailable"):self.p._token(self.gov)
            self.f.db.get_value.assert_not_called()
    def test_list_exact_official_shapes_and_numeric_long_normalization(self):
        p=self.p;self.assertEqual(p.parse_government_list({"total":2,"followers":[{"user_id":int(UID)},{"user_id":ABSENT}]},0),([UID,ABSENT],2))
        self.assertEqual(p.parse_government_list({"total":0,"followers":[]},0),([],0))
        for bad in (True,False,float(UID),0,-1,9223372036854775808,"0","01"," 123","1.0","1e6",None):
            with self.subTest(bad=type(bad).__name__),self.assertRaises(p.Hold):p.parse_government_list({"total":1,"followers":[{"user_id":bad}]},0)
        for data,offset in (({"total":True,"followers":[]},0),({"total":2,"users":[]},0),({"total":1,"followers":[UID]},0),
            ({"total":1,"followers":[{"user_id":UID}]},1),({"total":2,"followers":[{"user_id":UID},{"user_id":int(UID)}]},0),
            ({"total":51,"followers":[{"user_id":str(100+i)} for i in range(51)]},0)):
            with self.assertRaises(p.Hold):p.parse_government_list(data,offset)
    def test_profile_exact_uid_optional_app_only_and_never_private_extras(self):
        p=self.p
        self.assertEqual(p.parse_government_detail({"user_id":int(UID),"user_id_by_app":int(APP),"display_name":"Khách mời",
            "avatar":"private","shared_info":{"phone":"private"}},UID),{"oa_uid":UID,"app_uid":APP,"display_name":"Khách mời"})
        self.assertIsNone(p.parse_government_detail({"user_id":UID},UID)["app_uid"])
        self.assertIsNone(p.parse_government_detail({"user_id":UID,"user_id_by_app":None},UID)["app_uid"])
        for bad in (True,float(APP),"0001",0,9223372036854775808):
            with self.assertRaises(p.Hold):p.parse_government_detail({"user_id":UID,"user_id_by_app":bad},UID)
        with self.assertRaises(p.Hold):p.parse_government_detail({"user_id":ABSENT,"user_id_by_app":APP},UID)
        self.assertNotEqual(p.parse_government_detail({"user_id":UID,"display_name":UID},UID)["display_name"],UID)
    def test_type4_account_and_positive_current_list_are_mandatory_before_read(self):
        p=self.p;provider,http=self.wire()
        with self.assertRaisesRegex(p.Hold,"provider_account_mismatch"):provider.page(0)
        http.get.assert_not_called()
        for data in ({"oaid":ABSENT,"is_verified":True,"oa_type":4},dict(self.account,oa_type=2),
                     dict(self.account,oa_type="4"),dict(self.account,oa_type=True),dict(self.account,is_verified=False)):
            http.get.return_value=Response(data)
            with self.assertRaisesRegex(p.Hold,"provider_account_mismatch"):provider.verify_account()
            before=http.get.call_count
            with self.assertRaises(p.Hold):provider.page(0)
            self.assertEqual(http.get.call_count,before)
        http.get.return_value=Response(self.account);provider.verify_account()
        before=http.get.call_count
        with self.assertRaisesRegex(p.Hold,"unstable_listing"):provider.membership(UID)
        with self.assertRaises(p.Hold):provider.detail(UID)
        self.assertEqual(http.get.call_count,before)
        http.get.return_value=Response({"total":1,"followers":[{"user_id":int(UID)}]})
        self.assertEqual(provider.page(0),([UID],1));self.assertEqual(provider.positive_uids(),(UID,))
        self.assertEqual(http.get.call_args.args[0],p.GOV_LIST_URL)
        self.assertEqual(json.loads(http.get.call_args.kwargs["params"]["data"]),{"offset":0,"count":50})
        before=http.get.call_count;self.assertIsNone(provider.membership(ABSENT));self.assertEqual(http.get.call_count,before)
        http.get.return_value=Response({"user_id":int(UID),"user_id_by_app":int(APP),"display_name":"Khách"})
        self.assertEqual(provider.membership(UID),{"oa_uid":UID,"app_uid":APP,"is_follower":True})
        self.assertEqual(http.get.call_args.args[0],p.GOV_DETAIL_URL)
        self.assertEqual(json.loads(http.get.call_args.kwargs["params"]["data"]),{"user_id":UID})
        for call in http.get.call_args_list:
            self.assertIn(call.args[0],(p.ACCOUNT_URL,p.GOV_LIST_URL,p.GOV_DETAIL_URL))
            self.assertTrue(call.kwargs["verify"]);self.assertFalse(call.kwargs["allow_redirects"])
        provider.close();self.assertFalse(provider._government_verified);self.assertFalse(provider._government_listed)
    def test_no_v3_fallback_on_rejected_or_quota_and_existing_caps(self):
        p=self.p;provider,http=self.wire();http.get.return_value=Response(self.account);provider.verify_account()
        before=http.get.call_count
        with self.assertRaisesRegex(p.Hold,"provider_endpoint_invalid"):provider._get(p.LIST_URL)
        self.assertEqual(http.get.call_count,before)
        http.get.return_value=Response({},error=-235)
        with self.assertRaisesRegex(p.Hold,"provider_rejected"):provider.page(0)
        self.assertEqual(http.get.call_count,before+1)
        self.assertEqual(http.get.call_args.args[0],p.GOV_LIST_URL)
        http.get.return_value=Response(self.account);provider.verify_account()
        provider.calls=p.MAX_REQUESTS;current=http.get.call_count
        with self.assertRaisesRegex(p.Hold,"scan_budget"):provider.page(0)
        self.assertEqual(http.get.call_count,current)
    def test_provider_itself_never_reuses_partial_or_duplicate_list(self):
        p=self.p;provider,http=self.wire();http.get.return_value=Response(self.account);provider.verify_account()
        ids=[str(1000+k) for k in range(50)]
        http.get.return_value=Response({"total":51,"followers":[{"user_id":int(uid)} for uid in ids]})
        self.assertEqual(provider.page(0),(ids,51));before=http.get.call_count
        for call in (lambda:provider.detail(ids[0]),lambda:provider.membership(ids[0]),provider.positive_uids):
            with self.assertRaisesRegex(p.Hold,"unstable_listing"):call()
        self.assertEqual(http.get.call_count,before)
        http.get.return_value=Response({"total":51,"followers":[{"user_id":ids[0]}]})
        with self.assertRaisesRegex(p.Hold,"unstable_listing"):provider.page(50)
        before=http.get.call_count
        with self.assertRaises(p.Hold):provider.detail(ids[0])
        with self.assertRaises(p.Hold):provider.positive_uids()
        self.assertEqual(http.get.call_count,before)
    def test_complete_stable_list_validated_before_any_profile_or_append(self):
        p=self.p;s=self.s;ids=[str(1000+k) for k in range(50)];provider=Mock(settings=self.gov,calls=3)
        for pages in (((ids,51),([ids[0]],51)),((ids,51),(["9999"],52)),((ids[:49],51),),((ids,p.LIMIT+1),)):
            provider.reset_mock();provider.page.side_effect=pages;counts={k:0 for k in s.COUNT_KEYS}
            with patch.object(s,"_owns"),patch.object(s,"_already_seen",return_value=False),patch.object(s,"_append") as add,patch.object(s,"_set_status"):
                with self.assertRaises(p.Hold):s._scan(provider,self.gov.scope,"lock","run",counts)
                provider.detail.assert_not_called();add.assert_not_called()
        provider.reset_mock();provider.page.side_effect=[([UID,ABSENT],2)];provider.detail.side_effect=lambda uid:{"oa_uid":uid,"app_uid":APP if uid==UID else None,"display_name":"Synthetic"}
        counts={k:0 for k in s.COUNT_KEYS}
        with patch.object(s,"_owns"),patch.object(s,"_already_seen",return_value=False),patch.object(s,"_append",side_effect=["Linked","Pending"]) as add,patch.object(s,"_set_status"):
            s._scan(provider,self.gov.scope,"lock","run",counts)
            self.assertEqual([x.args[0] for x in provider.detail.call_args_list],[UID,ABSENT]);self.assertEqual([x.args[1]["oa_uid"] for x in add.call_args_list],[UID,ABSENT])
            self.assertEqual((counts["seen_count"],counts["added_count"],counts["pending_count"]),(2,1,1))
    def test_government_recheck_only_filtered_positive_and_no_false_negative_write(self):
        s=self.s;provider=Mock(settings=self.gov,calls=249);provider.positive_uids.return_value=(UID,)
        observation=ROW(oa_uid=UID,app_uid=APP);provider.membership.return_value={"oa_uid":UID,"app_uid":None,"is_follower":True}
        m=Mock();m.secure.return_value=True;m.account_scope.return_value=self.gov.scope;m.candidates.return_value=[observation];m.append_proof.return_value=True
        with patch.object(s,"membership",m),patch.object(s,"_owns"),patch.object(s,"_set_status"):
            s._recheck_membership(provider,self.gov.scope,"lock","run",{})
            m.candidates.assert_called_once_with(self.gov.scope,2,positive_uids=(UID,))
            provider.membership.assert_called_once_with(UID)
            m.append_proof.assert_called_once_with(self.gov.scope,"run",observation,{"oa_uid":UID,"app_uid":None,"is_follower":True})
            provider.reset_mock();m.reset_mock();m.candidates.return_value=[];provider.positive_uids.return_value=()
            s._recheck_membership(provider,self.gov.scope,"lock","run",{})
            provider.membership.assert_not_called();m.append_proof.assert_not_called()

if __name__=="__main__":unittest.main()
