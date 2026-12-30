"""R74 integration routing and verified outbox behavior. No network/native."""
from datetime import datetime
import ast
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace as NS
import sys
import types
import unittest
from unittest.mock import Mock, patch

from food_order_app import secure_oa
from food_order_app.vptutq_events.oa_contract import ACK,Outcome
import test_vptutq_events_production_oa as old
import test_vptutq_oa_followers as followers

ROOT=Path(__file__).resolve().parents[1]
UID="990000000000000001"


class SecureProvider(unittest.TestCase):
    def setUp(self):
        self.h=old.ProductionOATests()
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.h.approve()
        self.h.conf["vptutq_public_service_guard"]=True
        self.p=self.h.module
        pp=patch.object(secure_oa,"matches",return_value=True);pp.start();self.addCleanup(pp.stop)
        pp=patch.object(secure_oa,"access_token",return_value="synthetic-token");pp.start();self.addCleanup(pp.stop)
        pp=patch.object(secure_oa,"configure_session",return_value=True);pp.start();self.addCleanup(pp.stop)

    def test_secure_production_never_reads_legacy_and_cs_exact(self):
        settings=self.p.approved_settings()
        self.assertIsNotNone(settings)
        self.assertEqual(self.p._token(settings),"synthetic-token")
        self.h.fake.db.get_value.assert_not_called()
        self.h.session.responses=[old.Reply({"error":0,"data":{"user_id":UID,"message_id":"m1"}})]
        wire=self.p._FixedHttp(self.h.session,settings)
        result=wire("POST",self.p.MESSAGE_URL,headers={"access_token":"synthetic-token"},timeout=15,
                    json={"recipient":{"user_id":UID},"message":{"text":"synthetic"}})
        self.assertEqual(result.payload["error"],0)
        self.assertEqual(self.h.session.calls[0][0],secure_oa.CS_URL)
        self.assertTrue(self.h.session.calls[0][1]["verify"])
        self.assertFalse(self.h.session.calls[0][1]["allow_redirects"])
        self.h.session.responses=[old.Reply({"error":0,"data":{"token":"fake-file-token"}})]
        wire("POST",self.p.UPLOAD_URL,headers={"access_token":"synthetic-token"},timeout=15,
             files={"file":("invitation.pdf",b"fake pdf")})
        self.assertEqual(self.h.session.calls[1][0],self.p.UPLOAD_URL)
        self.h.session.responses=[old.Reply({"error":0,"data":{"user_id":UID,"message_id":"m2"}})]
        wire("POST",self.p.MESSAGE_URL,headers={"access_token":"synthetic-token"},timeout=15,
             json={"recipient":{"user_id":UID},"message":{"attachment":{"type":"file","payload":{"token":"fake-file-token"}}}})
        self.assertEqual(self.h.session.calls[2][0],secure_oa.CS_URL)
        for m in ({"text":"x","attachment":{"type":"template"}},{"attachment":{"type":"file","payload":{"token":"x","url":"x"}}}):
            self.assertIsNone(wire("POST",self.p.MESSAGE_URL,headers={"access_token":"synthetic-token"},timeout=15,
                 json={"recipient":{"user_id":UID},"message":m}).payload)
        self.assertEqual(len(self.h.session.calls),3)
    def test_no_secret_or_proxy_bypass(self):
        s=self.p.approved_settings()
        with patch.object(secure_oa,"access_token",return_value=None):self.assertIsNone(self.p._token(s))
        self.h.fake.db.get_value.assert_not_called()
        with patch.object(secure_oa,"matches",return_value=False):
            self.assertIsNone(self.p.approved_settings())
            self.assertIsNone(self.p._token(s))
        self.h.fake.db.get_value.assert_not_called()
        self.h.request_module.Session.assert_not_called()


class SecureFollower(unittest.TestCase):
    def setUp(self):
        self.h=followers.Followers()
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.h.f.conf["vptutq_public_service_guard"]=True
    def test_follower_accessor_no_plaintext(self):
        h=self.h
        with patch.object(h.provider,"approved_settings",return_value=h.settings),patch.object(secure_oa,"access_token",return_value="synthetic-secure") as get:
            self.assertEqual(h.provider._token(h.settings),"synthetic-secure")
            get.assert_called_once_with(h.f,h.settings)
            h.f.db.get_value.assert_not_called()
        with patch.object(h.provider,"approved_settings",return_value=h.settings),patch.object(secure_oa,"access_token",return_value=None):
            with self.assertRaises(h.provider.Hold):h.provider._token(h.settings)
        h.f.db.get_value.assert_not_called()
    def test_raw_unbound_recipient_held_and_historical_exact_only(self):
        h=self.h;profile=followers.Row(name="map",zalo_id=UID,oa_follower=1)
        with patch.object(secure_oa,"matches",return_value=True),patch.object(h.identity,"_binding",return_value=[]),patch.object(h.identity,"legacy_allowed",return_value=True):
            h.f.db.sql.return_value=[]
            self.assertIsNone(h.identity.recipient(profile,require_account=True,settings=h.settings))
            h.f.db.sql.side_effect=[[("historical",)],[],[]]
            self.assertEqual(h.identity.recipient(profile,require_account=True,settings=h.settings),UID)
            h.f.db.sql.side_effect=[[("historical",)],[("collision",)],[]]
            self.assertIsNone(h.identity.recipient(profile,require_account=True,settings=h.settings))
    def test_secure_linked_pending_collision_held_legacy_unchanged(self):
        h=self.h;profile=followers.Row(name="map",zalo_id=UID,oa_follower=1)
        other_uid="990000000000000003"
        binding=followers.Row(name="linked",linked_map="map",account_scope=h.identity.follower_scope(h.settings),oa_uid=other_uid,app_uid=UID)
        with patch.object(secure_oa,"matches",return_value=True),patch.object(h.identity,"_binding",return_value=[binding]):
            h.f.db.sql.side_effect=[[],[]]
            self.assertEqual(h.identity.recipient(profile,require_account=True,settings=h.settings),other_uid)
            h.f.db.sql.reset_mock();h.f.db.sql.side_effect=[[],[("pending-collision",)]]
            self.assertIsNone(h.identity.recipient(profile,require_account=True,settings=h.settings))
            sql=h.f.db.sql.call_args.args[0]
            self.assertNotIn("state='Linked'",sql)
            self.assertIn("oa_uid IN %s OR app_uid IN %s",sql)
            h.f.conf.clear();h.f.db.sql.reset_mock();h.f.db.sql.side_effect=[[],[]]
            self.assertEqual(h.identity.recipient(profile,require_account=True,settings=h.settings),other_uid)
            self.assertIn("state='Linked'",h.f.db.sql.call_args.args[0])


def source_fn(path,name,ctx):
    tree=ast.parse((ROOT/path).read_text(encoding="utf-8"))
    fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==name)
    fn.decorator_list=[]
    from food_order_app import person_names
    ctx.setdefault("person_names",person_names)
    exec(compile(ast.Module(body=[fn],type_ignores=[]),str(path),"exec"),ctx)
    return ctx[name]


class BusinessIntegration(unittest.TestCase):
    def test_legacy_refresh_group_payment_denied_before_plaintext(self):
        f=NS(conf={"vptutq_public_service_guard":True},db=Mock(),log_error=Mock())
        for path,name,args,expected in [
            ("food_order_app/api.py","refresh_zalo_tokens",(),None),
            ("food_order_app/api.py","call_zalo_api",("ignored",),{"error":-1,"message":"Legacy OA transport unavailable"}),
            ("food_order_app/api.py","_get_works_zalo_config",(),None),
            ("food_order_app/refresh_token.py","daily_refresh_zalo_token",(),None),
            ("food_order_app/payment.py","send_zalo_message",(UID,"ignored"),None),
        ]:
            fn=source_fn(path,name,{"frappe":f})
            self.assertEqual(fn(*args),expected)
        self.assertFalse(f.db.mock_calls);f.log_error.assert_not_called()
    def test_secure_event_confirmation_text_actual_grammar_no_template(self):
        from food_order_app.vptutq_events.oa_contract import command_text,confirm_message,parse_command
        f=NS(conf={"vptutq_public_service_guard":True})
        fn=source_fn("food_order_app/vptutq_events/event_notifications.py","_confirmation",{
            "frappe":f,"secure_oa":secure_oa,"command_text":command_text,"confirm_message":confirm_message})
        code="SK-AAAAAAAAAAAAAAAA"
        result=fn(code)
        self.assertEqual(set(result),{"text"});self.assertNotIn("Nếu nút",result["text"])
        for action in ("THAMDU","VANG","DUTHAY"):self.assertIn(code+" "+action,result["text"])
        self.assertEqual(parse_command(code+" DUTHAY Name | Org",expected_code=code)["state"],"Substitute")
        f.conf.clear();self.assertEqual(fn(code),confirm_message(code))
    def test_verified_text_ack_never_success(self):
        f=NS(conf={"vptutq_public_service_guard":True},db=Mock())
        f.db.get_value.return_value=NS(name="map",zalo_id=UID,is_active=1,oa_follower=1)
        setting=NS();scope=NS()
        remote=NS(approved_settings=Mock(return_value=setting),_numeric_uid=lambda x:x,_token=Mock(return_value="synthetic"),
                  _FixedHttp=Mock(),MAX_OA_TEXT=2000,account_key=lambda s:"a"*64,verify_messages=Mock())
        identity=NS(recipient=Mock(return_value=UID))
        adapter=Mock();adapter.send.return_value=Outcome(ACK,"fake-mid",UID,1000000000000)
        session=Mock();session.__enter__=Mock(return_value=session);session.__exit__=Mock(return_value=False)
        fn=source_fn("food_order_app/secure_oa_text.py","deliver",{
            "frappe":f,"remote":remote,"oa_identity":identity,"secure_oa":secure_oa,"requests":NS(Session=Mock(return_value=session)),
            "InjectedOA":Mock(return_value=adapter),"ACK":ACK,"REJECTED":"rejected","sha256":__import__("hashlib").sha256})
        with patch.object(secure_oa,"scope",return_value=scope),patch.object(secure_oa,"verify_account",return_value=True),patch.object(secure_oa,"configure_session",return_value=True):
            remote.verify_messages.return_value={"notice":{"verified":False}}
            r=fn("map",UID,"synthetic text",lambda:UID)
            self.assertEqual(r["state"],"acknowledged");self.assertFalse(r["verified"])
            remote.verify_messages.return_value={"notice":{"verified":True,"basis":"record_and_text","message_time":1000000000100}}
            r=fn("map",UID,"synthetic text",lambda:UID)
            self.assertEqual(r["state"],"verified");self.assertTrue(r["verified"])
            adapter.send.reset_mock()
            self.assertEqual(fn("map",UID,"synthetic text",lambda:"foreign")["state"],"held")
            adapter.send.assert_not_called()
            # After send is armed, cleanup failure cannot imply no send.
            session.__exit__.side_effect=RuntimeError("synthetic cleanup failure")
            r=fn("map",UID,"synthetic text",lambda:UID)
            self.assertEqual(r["state"],"unknown");self.assertFalse(r["verified"])
            self.assertTrue(r["attempted"]);self.assertEqual(r["attempted_epoch_ms"],1000000000000)
            session.__exit__.side_effect=None
            adapter.send.side_effect=RuntimeError("synthetic uncertain transport")
            r=fn("map",UID,"synthetic text",lambda:UID)
            self.assertEqual(r["state"],"unknown");self.assertFalse(r["verified"])
            self.assertFalse(r["attempted"]);self.assertNotIn("attempted_epoch_ms",r)
    def test_poll_candidate_guard_preserves_order_and_filters_unverified(self):
        f=NS(conf={"vptutq_public_service_guard":True},db=Mock())
        fn=source_fn("food_order_app/vptutq_events/inbound_polling.py","_candidates",
                     {"frappe":f,"timedelta":__import__("datetime").timedelta,"MAX_RECIPIENTS":10})
        t=datetime(2026,12,28)
        fn("a"*64,t,24,"b"*64)
        query,params=f.db.sql.call_args.args
        self.assertIn("h.state='Historical'",query)
        self.assertEqual(params.count("b"*64),2)
        self.assertIn("ORDER BY c.last_polled_on ASC,u.name ASC",query)
        f.conf.clear()
        fn("a"*64,t,24,"b"*64)
        query,params=f.db.sql.call_args.args
        self.assertNotIn("h.state='Historical'",query)
        self.assertEqual(params.count("b"*64),1)
    def test_standalone_real_notice_projection_redacts_private_values(self):
        import re
        from datetime import datetime,timezone
        ctx={"re":re,"QUEUED":"queued","SENDING":"sending","UNLINKED":"unlinked","DELIVERED":"legacy-sent",
             "DELIVERY_FAILED":"failed","datetime":datetime}
        source_fn("food_order_app/conference/notifications.py","_notice_text",ctx)
        fn=source_fn("food_order_app/conference/notifications.py","public_delivery_details",ctx)
        audit=types.ModuleType("food_order_app.vptutq_events.notice_audit")
        audit.site_time=lambda v:datetime.fromtimestamp(v/1000,timezone.utc).replace(tzinfo=None) if type(v) is int else None
        raw_id="990000000000000001";raw_token="a"*43;url="https://food.example.org/vote?zalo_id="+raw_id+"&ticket="+raw_token
        original={"recipient":"Guest "+raw_id,"message":"Invitation content\n"+url+"\naccess_token: "+raw_token,
                  "transport":"zalo","delivery":{"state":"verified","verified":True,"attempted":True,
                    "attempted_epoch_ms":1780000000000,"provider_message_time":1780000000100,
                    "provider_message_id":"raw-provider-message","reason":"conversation_record_verified",
                    "checked_on":"2026-12-28 10:00:00"}}
        with patch.dict(sys.modules,{audit.__name__:audit}):
            out=fn(original,"legacy-sent")
            self.assertTrue(out["notification"]["verified"])
            encoded=json.dumps(out,ensure_ascii=True)
            for secret in (raw_id,raw_token,url,"raw-provider-message","access_token","ticket","provider_message_id"):
                self.assertNotIn(secret,encoded)
            self.assertIn("Invitation content",out["notification"]["content"])
            self.assertIn(url,original["message"])  # audit input not mutated
            self.assertIsNotNone(out["notification"]["attempted_on"])
            self.assertIsNotNone(out["notification"]["provider_on"])
            self.assertIsNotNone(out["notification"]["checked_on"])
    def test_standalone_notice_ack_held_and_legacy_never_verified(self):
        import re
        from datetime import datetime,timezone
        ctx={"re":re,"QUEUED":"queued","SENDING":"sending","UNLINKED":"unlinked","DELIVERED":"legacy-sent",
             "DELIVERY_FAILED":"failed","datetime":datetime}
        source_fn("food_order_app/conference/notifications.py","_notice_text",ctx)
        fn=source_fn("food_order_app/conference/notifications.py","public_delivery_details",ctx)
        audit=types.ModuleType("food_order_app.vptutq_events.notice_audit")
        audit.site_time=lambda v:datetime.fromtimestamp(v/1000,timezone.utc).replace(tzinfo=None) if type(v) is int else None
        cases=[
            ("queued",{}, "queued"),
            ("sending",{},"sending"),
            ("legacy-sent",{},"\u004c\u1ecbch s\u1eed ch\u01b0a \u0111\u1ed1i so\u00e1t"),
            ("failed",{"state":"held","reason":"provider_unconfigured","attempted":False},"Ch\u01b0a g\u1eedi"),
            ("failed",{"state":"acknowledged","attempted":True,"attempted_epoch_ms":1780000000000},"OA ti\u1ebfp nh\u1eadn, ch\u01b0a \u0111\u1ed1i so\u00e1t"),
            ("failed",{"state":"verified","verified":True,"attempted":True,"attempted_epoch_ms":1780000000100,"provider_message_time":1780000000000},"Ch\u01b0a x\u00e1c nh\u1eadn k\u1ebft qu\u1ea3"),
        ]
        with patch.dict(sys.modules,{audit.__name__:audit}):
            for action,delivery,status in cases:
                info=fn({"message":"ordinary","recipient":"Guest","delivery":delivery},action)["notification"]
                self.assertEqual(info["status"],status);self.assertFalse(info["verified"]);self.assertIsNone(info["provider_on"])
            for stamp in (None,""," ","2026-02-30 10:00:00","2026-12-28","now","2026-12-28 10:00:00+00:00"):
                info=fn({"delivery":{"state":"rejected","attempted":False,"checked_on":stamp,"reason":"provider_rejected"}},"failed")["notification"]
                self.assertEqual(info["status"],"Ch\u01b0a x\u00e1c nh\u1eadn k\u1ebft qu\u1ea3")
                self.assertEqual(info["reason"],info["status"]);self.assertIsNone(info["checked_on"])
            info=fn({"delivery":{"state":"rejected","attempted":True,"attempted_epoch_ms":1780000000000,
                                  "checked_on":"2026-12-28 10:00:00.123456","reason":"provider_rejected"}},"failed")["notification"]
            self.assertEqual(info["status"],"B\u1ecb t\u1eeb ch\u1ed1i");self.assertEqual(info["checked_on"],"2026-12-28 10:00:00.123456")
    def test_conference_public_projection_real_only_existing_office_scope(self):
        f=NS(conf={"vptutq_public_service_guard":True})
        proj=Mock(return_value={"recipient":"safe","notification":{"status":"safe"}})
        fn=source_fn("food_order_app/conference/api.py","_public_event",{
            "frappe":f,"_data":lambda d,default:dict(d),
             "_actor_info":lambda a,w:{"actor_name":"Synthetic real actor","actor_name_source":"real"},
             "notifications":NS(public_delivery_details=proj)})
        event=followers.Row(action="sent",actor="Admin",details={"transport":"zalo","recipient":"old","kind":"tracking","message":"private"})
        self.assertEqual(fn(event)["details"],{"recipient":"safe","recipient_display_name":"Tên ghi nhận trước đây: safe","recipient_name_source":"historical","transport":"zalo","kind":"tracking","notification":{"status":"safe"}})
        for known in ("all","selected","pending","new","tracking"):
            event.details["kind"]=known
            self.assertEqual(fn(event)["details"]["kind"],known)
        event.details["kind"]="opaque-private-value"
        self.assertIsNone(fn(event)["details"]["kind"])
        event.details["kind"]="tracking"
        f.conf.clear()
        self.assertEqual(fn(event)["details"],{"recipient":"old","transport":"zalo","kind":"tracking","recipient_display_name":"Tên ghi nhận trước đây: old","recipient_name_source":"historical"})
        f.conf["vptutq_public_service_guard"]=True
        event.details["transport"]="mock"
        self.assertEqual(fn(event)["details"],{"recipient":"old","transport":"mock","kind":"tracking","recipient_display_name":"Tên ghi nhận trước đây: old","recipient_name_source":"historical"})
        self.assertEqual(proj.call_count,7)
        src=(ROOT/"food_order_app/conference/api.py").read_text(encoding="utf-8")
        self.assertIn('linked_scope.require(user, name, "read")',src)
        self.assertIn('if office else []',src)
    def test_payment_outbox_is_only_notification_not_finance(self):
        src=(ROOT/"food_order_app/secure_oa_payment.py").read_text(encoding="utf-8")
        self.assertNotIn("Lunch Wallet",src);self.assertNotIn("Transaction",src)
        self.assertIn('row.state != "Queued"',src)
        self.assertIn('"state":"Sending"',src)
        self.assertIn('enqueue_after_commit=True',src)
        d=json.loads((ROOT/"food_order_app/food_order_app/doctype/vptutq_oa_payment_notice/vptutq_oa_payment_notice.json").read_text(encoding="utf-8"))
        self.assertEqual(d["permissions"],[{"role":"System Manager","read":1}])
        self.assertEqual(next(f for f in d["fields"] if f["fieldname"]=="dedupe_key")["unique"],1)


if __name__=="__main__":
    unittest.main()

