"""Daily adjustment notices: recorded business facts and real sender at a fake HTTP boundary."""
import importlib.util
import json
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import ModuleType, SimpleNamespace as Row
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import requests

BASE = Path(__file__).resolve().parents[1] / "food_order_app" / "lunch_extensions"


def mod(name, **attrs):
    result = ModuleType(name)
    result.__dict__.update(attrs)
    return result


def load(name):
    spec = importlib.util.spec_from_file_location("daily_" + name, BASE / (name + ".py"))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


class Notices(unittest.TestCase):
    def setUp(self):
        import sys
        self.sent = Mock()
        self.cfg = {"lunch_extensions_notification_transport": "zalo"}
        self.fp = mod("frappe", db=Mock(), conf=self.cfg, get_all=Mock(return_value=[{"access_token":"synthetic"}]),
                      get_doc=Mock(), enqueue=Mock(), log_error=Mock(), throw=Mock(side_effect=ValueError))
        self.utils = mod("frappe.utils", get_datetime=lambda x:x, getdate=lambda x:x,
                         get_system_timezone=lambda:"UTC", now=lambda:"2026-12-27 12:34:56")
        self.policy = mod("release_policy", production_origin=Mock(return_value="https://meals.gxl-unit.com"),
                          isolated_demo=Mock(return_value=False))
        self.raw_guard=mod("food_order_app.vptutq_events.oa_identity",legacy_allowed=Mock(return_value=True))
        pm = patch.dict(sys.modules, {"frappe":self.fp, "frappe.utils":self.utils,
            "food_order_app.vptutq_events.oa_identity":self.raw_guard,
            "food_order_app.release_policy":self.policy, "food_order_app.lunch_extensions.feature_flags":
            mod("flags", require_lunch_extensions_enabled=Mock())})
        pm.start(); self.addCleanup(pm.stop)
        self.builder = load("message_builder")
        self.sender = load("zalo_sender")
        mapper = patch.dict(sys.modules, {"food_order_app.lunch_extensions.message_builder":self.builder,
                         "food_order_app.lunch_extensions.zalo_sender":self.sender})
        mapper.start(); self.addCleanup(mapper.stop)
        self.notify = load("notifications")
        self.row = Row(name="internal-REQ", session="Bữa /?&", source="User Request", target_zalo_user="target",
             requester_real_name="Lê An", requester_name="An", processor_name="Trần Tú", request_type="Supplement",
             meal_date=date(2027,1,1), session_name="Bữa trưa", status="Pending", quantity=3, requested_at=None,
             processed_at=datetime(2026,12,31,18,45), reason="", rejection_reason="Đã chốt")
        self.notify._request_context = Mock(return_value=self.row)
        self.oa = patch.object(self.sender.requests,"post",self.sent); self.oa.start(); self.addCleanup(self.oa.stop)

    def render(self, event, who="target", **details):
        return self.notify._message_payload(event=event,request=self.row.name,recipient_zalo_user=who,payload=details)

    def test_submit_both_to_managers_and_link_even_when_closed(self):
        for kind,component in (("Supplement","bổ sung suất ăn mới"),("Cancellation","hủy suất ăn sau hạn")):
            with self.subTest(kind=kind):
                self.row.request_type=kind
                value=self.render("lunch_adjustment_pending_"+kind.lower(), "manager")
                self.assertEqual(value["message"],f"Có yêu cầu {component} của Lê An cho bữa ăn trưa ngày 01/01/2027.\n\nChi tiết và duyệt yêu cầu tại:\n"+value["vote_url"])
                self.assertEqual(urlsplit(value["vote_url"]).hostname,"meals.gxl-unit.com")
                self.assertEqual(parse_qs(urlsplit(value["vote_url"]).query),{"session":[self.row.session]})
                self.assertNotIn("target",value["message"])

    def test_nonstandard_meal_names_and_unusable_recorded_dates(self):
        self.row.status = "Approved"
        for name, expected in (("Ca đêm", "Ca đêm"), ("Ca 2", "Ca 2"), ("", "buổi ăn")):
            with self.subTest(name=name):
                self.row.session_name = name; self.row.meal_date = "not a date"; self.row.processed_at = "invalid"
                msg = self.render("lunch_adjustment_approved")
                self.assertIn("cho " + expected, msg["message"])
                self.assertNotIn("trưa", msg["message"]); self.assertNotIn("vào lúc", msg["message"])
                self.assertEqual(msg["meal_date"], "")
        self.row.processed_at = datetime(2027, 1, 1)
        self.utils.get_system_timezone = lambda: "unknown"
        with patch.object(self.builder, "get_system_timezone", return_value="not/a/known/timezone"):
            self.assertNotIn("vào lúc", self.render("lunch_adjustment_approved")["message"])

    def test_decision_roles_and_reason(self):
        for kind in ("Supplement","Cancellation"):
            for state,action in (("Approved","duyệt"),("Rejected","từ chối")):
                self.row.request_type=kind; self.row.status=state
                for who,subject in (("target","của bạn"),("manager","của Lê An")):
                    with self.subTest(kind=kind,state=state,who=who):
                        msg=self.render("lunch_adjustment_"+state.lower(),who,processor_name="client",result={"wallet_balance":99123000})
                        self.assertIn(subject,msg["message"]); self.assertIn("Trần Tú "+action+" vào lúc 01:45 ngày 01/01/2027",msg["message"])
                        self.assertEqual("Lý do: Đã chốt." in msg["message"], state=="Rejected")
                        self.assertEqual(msg["processor_name"],"Trần Tú")
                        self.assertNotIn("client",msg["message"]); self.assertNotIn("99123000",msg["message"])
                        self.assertEqual(msg["result"],{"wallet_balance":99123000})

    def test_direct_both(self):
        self.row.source="Admin Direct"; self.row.status="Approved"; self.row.session_name="Ăn tối"
        self.row.processed_at=datetime(2027,1,1,12,4,tzinfo=timezone(timedelta(hours=7)))
        for kind,action in (("Supplement","bổ sung"),("Cancellation","hủy")):
            self.row.request_type=kind
            self.assertIn(f"Trần Tú đã {action} suất ăn trực tiếp của bạn cho bữa ăn tối ngày 01/01/2027 vào lúc 12:04 ngày 01/01/2027.",self.render("lunch_adjustment_approved")["message"])

    def test_six_distinct_undo_actions_reopened_and_recipient_voice(self):
        phrases=set()
        for kind in ("Supplement","Cancellation"):
            for source,status in (("Admin Direct","Approved"),("User Request","Approved"),("User Request","Rejected")):
                with self.subTest(kind=kind,source=source,status=status):
                    self.row.source=source; self.row.request_type=kind
                    self.row.status="Pending" if source=="User Request" else "Approved"
                    self.notify._undo_context=Mock(return_value=Row(actor_name="Thủy",created_at=self.row.processed_at,
                                                               reason="Nhập nhầm",original_status=status))
                    p=self.render("lunch_adjustment_undone",undo="ref",reason="impostor",wallet_delta=-528200)
                    self.notify._undo_context.assert_called_once_with("ref",self.row.name)
                    msg=p["message"];phrases.add(msg.split(" của bạn")[0])
                    for val in ("Đã hoàn tác","Thủy","Nhập nhầm","01:45 ngày 01/01/2027"): self.assertIn(val,msg)
                    for val in ("528200","impostor","internal-REQ"): self.assertNotIn(val,msg)
                    if source=="User Request":
                        m=self.render("lunch_adjustment_pending_reopened","mgr",undo="ref")["message"]
                        self.assertIn("đã được mở lại, chờ xử lý",m)
                        self.assertIn("của Lê An",m); self.assertIn("Chi tiết và duyệt yêu cầu tại:",m)
        self.assertEqual(len(phrases),6)

    def test_known_vs_ambiguous_and_no_redirect(self):
        http=lambda code,result: Row(status_code=code,json=lambda:result)
        cases=[([requests.ConnectTimeout()]*3,self.sender.DeliveryRejected,3),
               ([requests.ReadTimeout()],self.sender.DeliveryUnknown,1),
               ([requests.ConnectionError()],self.sender.DeliveryUnknown,1),
               ([http(503,{})],self.sender.DeliveryUnknown,1),
               ([http(302,{})],self.sender.DeliveryUnknown,1),
               ([http(403,{})],self.sender.DeliveryRejected,1),
               ([http(200,{"error":-1})],self.sender.DeliveryRejected,1),
               ([http(200,{"error":False})],self.sender.DeliveryUnknown,1),
               ([http(200,{"success":True})],self.sender.DeliveryUnknown,1)]
        for effects,error,count in cases:
            with self.subTest(error=error.__name__,count=count):
                self.sent.reset_mock();self.sent.side_effect=effects
                with self.assertRaises(error): self.sender.send_zalo_message("synthetic","text")
                self.assertEqual(self.sent.call_count,count)
                self.assertFalse(self.sent.call_args.kwargs["allow_redirects"])
        self.sent.reset_mock();self.sent.side_effect=[requests.ConnectTimeout(),http(200,{"error":0})]
        self.assertEqual(self.sender.send_zalo_message("synthetic","text")["error"],0)
        self.assertEqual(self.sent.call_count,2)
        self.assertEqual(self.sent.call_args.kwargs["json"],{"recipient":{"user_id":"synthetic"},"message":{"text":"text"}})
        for config in ([{"need_relogin":1,"access_token":"synthetic"}], [{"access_token":"one"},{"access_token":"two"}]):
            self.fp.get_all.return_value=config
            with self.assertRaises(self.sender.DeliveryRejected): self.sender.send_zalo_message("synthetic","text")
        self.fp.get_all.return_value=[]
        with self.assertRaises(self.sender.DeliveryRejected): self.sender.send_zalo_message("synthetic","text")
        self.assertEqual(self.sent.call_count,2)

    def test_new_dual_identity_blocks_raw_daily_sender(self):
        self.raw_guard.legacy_allowed.return_value=False
        with self.assertRaises(self.sender.DeliveryRejected):
            self.sender.send_zalo_message("dual-new","test")
        self.sent.assert_not_called()

    def test_modes_fail_closed(self):
        self.assertEqual(self.notify._transport_mode(),"zalo")
        for marker in ("vptutq_local_acceptance_enabled", "vptutq_production_staging", "vptutq_disposable_test_scope", "vptutq_qa_site"):
            self.cfg[marker]=1; self.assertEqual(self.notify._transport_mode(),"mock"); self.cfg.pop(marker)
        self.fp.flags=Row(in_test=True); self.assertEqual(self.notify._transport_mode(),"mock"); self.fp.flags.in_test=False
        for key in ("VPTUTQ_COMBINED_TEST_SCOPE", "VPTUTQ_TEST_SCOPE", "VPTUTQ_QA_SCOPE"):
            with patch.dict("os.environ", {key:"1"}): self.assertEqual(self.notify._transport_mode(),"mock")
        self.policy.isolated_demo.return_value=True
        self.assertEqual(self.notify._transport_mode(),"mock")
        self.policy.isolated_demo.return_value=False
        for suffix in ("test","local","invalid","example","internal","localhost"):
            self.policy.production_origin.return_value="https://meals."+suffix
            self.assertEqual(self.notify._transport_mode(),"mock")
        self.policy.production_origin.return_value=None
        self.assertEqual(self.notify._transport_mode(),"mock")
        self.policy.production_origin.return_value="https://meals.gxl-unit.com"; self.cfg.clear()
        self.assertEqual(self.notify._transport_mode(),"mock")

    def test_claim_then_http_actual_helper_ack_not_verified_no_replay(self):
        payload=self.render("lunch_adjustment_approved")
        rec=Row(status="Queued",payload=json.dumps(payload),recipient_zalo_user="target",event="lunch_adjustment_approved")
        self.fp.db.sql.side_effect=lambda query,*a,**k: ([Row(zalo_id="synthetic",roles="User")] if "zalo_id" in query else [Row(status=rec.status)])
        self.fp.get_doc.return_value=rec
        self.fp.db.get_value.return_value=None  # historical map has no Linked follower observation
        def set_value(_dt,_name,fields,**kwargs):
            for k,v in fields.items(): setattr(rec,k,v)
        self.fp.db.set_value.side_effect=set_value
        def ack(*args,**kwargs):
            self.assertEqual(rec.status,"Failed");self.assertEqual(json.loads(rec.payload)["delivery"]["outcome"],"unknown")
            self.fp.db.commit.assert_called()
            return Row(status_code=200,json=lambda:{"error":0,"data":{"message_id":"synthetic-message"}})
        self.sent.side_effect=ack
        out=self.notify.deliver_outbox_notification("fake");self.assertEqual(out["outcome"],"oa_accepted");self.assertFalse(out["delivered"])
        self.assertIs(json.loads(rec.payload)["delivery"]["verified_delivery"],False)
        self.assertEqual(json.loads(rec.payload)["delivery"]["provider_message_id"],"synthetic-message")
        self.notify.deliver_outbox_notification("fake");self.sent.assert_called_once()

    def test_historical_and_changed_origin_not_sent(self):
        old=self.render("lunch_adjustment_approved");old.pop("daily_notice_version")
        rec=Row(status="Queued",payload=json.dumps(old),recipient_zalo_user="target",event="lunch_adjustment_approved")
        self.fp.get_doc.return_value=rec;self.fp.db.sql.side_effect=lambda q,*a,**k: ([Row(zalo_id="ok",roles="User")] if "zalo_id" in q else [Row(status="Queued")])
        self.assertIn("historical",self.notify.deliver_outbox_notification("fake")["reason"])
        self.sent.assert_not_called()
        old["daily_notice_version"]=1;rec.payload=json.dumps(old);self.policy.production_origin.return_value="https://changed.example.invalid"
        self.notify.deliver_outbox_notification("fake"); self.sent.assert_not_called()

    def test_scope_checked_again_at_worker(self):
        rec=Row(event="lunch_adjustment_manager_rejected",recipient_zalo_user="manager")
        for rows in ([],[Row(zalo_id="  ",roles="Admin")],[Row(zalo_id="u",roles="User")]):
            self.fp.db.sql.return_value=rows;self.assertIsNone(self.notify._recipient_is_deliverable(rec))
        for role in ("Admin","Quản trị bếp"):
            self.fp.db.sql.return_value=[Row(zalo_id="  ok  ",roles=role)]
            self.assertEqual(self.notify._recipient_is_deliverable(rec),"ok")
        self.assertIn("is_active = 1",self.fp.db.sql.call_args.args[0])
