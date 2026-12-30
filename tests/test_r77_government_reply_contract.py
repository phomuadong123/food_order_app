import unittest
from datetime import datetime
from food_order_app.vptutq_events import government_reply_contract as g

NOW=1798550000000
CTX=g.ReplyContext("a"*64,"11","22","incoming-exact",NOW-1000,NOW,"b"*64)

class Fake:
    def __init__(self,remain=4,send=None,upload=None):
        self.remain=remain;self.calls=[]
        self.send=send;self.upload=upload
    def __call__(self,method,url,**kwargs):
        self.calls.append((method,url,kwargs))
        if url==g.QUOTA_URL:
            return {"error":0,"data":{"message_id":"incoming-exact","type":"reply","total":8,"remain":self.remain}},NOW
        if url==g.UPLOAD_URL:
            return self.upload if self.upload is not None else {"error":0,"data":{"token":"private-upload"}},NOW
        if url==g.REPLY_URL:
            self.remain-=1
            return self.send if self.send is not None else {"error":0,"data":{"user_id":"22","message_id":"sent-1","quota":{"type":"reply","total":8,"remain":self.remain}}},NOW
        raise AssertionError(url)

class GovernmentContract(unittest.TestCase):
    def test_exact_account_and_reply_context(self):
        self.assertTrue(g.same_account({"error":0,"data":{"oa_id":11,"oa_type":4}},"11"))
        for bad in (2,True,"4"):
            self.assertFalse(g.same_account({"error":0,"data":{"oa_id":11,"oa_type":bad}},"11"))
        p={"state":"ok","observed_epoch_ms":NOW,"items":[
            {"message_id":"hello","src":1,"from_id":"22","to_id":"11","type":"text","time":NOW-10,"message":"hello"},
            {"message_id":"request","src":1,"from_id":"22","to_id":"11","type":"text","time":NOW-20,"message":"Xem giấy mời Hội nghị A"}]}
        x=g.select_reply([p],account="a"*64,oa="11",recipient="22",purpose_key="b"*64,
                         allowed_texts=g.request_texts("Hội nghị A"),after_ms=NOW-1000,now_ms=NOW)
        self.assertEqual(x.incoming_id,"request")
        for change in ({"from_id":"23"},{"to_id":"12"},{"src":0},{"time":NOW-2000},{"message":"Xem giấy mời Hội nghị B"}):
            altered={**p,"items":[p["items"][0],p["items"][1]|change]}
            with self.assertRaises(g.Hold):g.select_reply([altered],account="a"*64,oa="11",recipient="22",purpose_key="b"*64,
                         allowed_texts=g.request_texts("Hội nghị A"),after_ms=NOW-1000,now_ms=NOW)
    def test_quota_strict_reserve(self):
        data={"message_id":"incoming-exact","type":"reply","total":8,"remain":3}
        self.assertEqual(g.read_quota({"error":0,"data":data},"incoming-exact",2),3)
        for change in ({"remain":2},{"remain":"8"},{"remain":True},{"total":7},{"type":"active"},{"message_id":"other"}):
            with self.assertRaises(g.Hold):g.read_quota({"error":0,"data":data|change},"incoming-exact",2)
    def test_file_then_confirmation_exact_and_no_cost_fallback(self):
        fake=Fake()
        adapter=g.ReplyTransport(fake,lambda:NOW,CTX,lambda:True)
        result=adapter.send_file("giay-moi.pdf",b"%PDF-1.4\nsynthetic",remaining=2)
        self.assertEqual(result.state,"acknowledged")
        self.assertEqual([x[1] for x in fake.calls],[g.QUOTA_URL,g.UPLOAD_URL,g.QUOTA_URL,g.REPLY_URL])
        self.assertEqual(fake.calls[-1][2]["json"],{"recipient":{"message_id":"incoming-exact"},"message":{"attachment":{"type":"file","payload":{"token":"private-upload"}}}})
        fake.send={"error":0,"data":{"user_id":"22","message_id":"sent-2","quota":{"type":"reply","total":8,"remain":2}}}
        result=adapter.send({"text":"Xác nhận"},remaining=1,previous_ids=("sent-1",))
        self.assertEqual(result.state,"acknowledged")
        self.assertEqual(fake.calls[-1][2]["json"]["recipient"],{"message_id":"incoming-exact"})
    def test_upload_refusal_reserve_and_unknown(self):
        for fake,data in ((Fake(remain=2),b"%PDF-1.4"),(Fake(),b"invalid")):
            out=g.ReplyTransport(fake,lambda:NOW,CTX,lambda:True).send_file("x.pdf",data,remaining=2)
            self.assertEqual(out.state,"held");self.assertNotIn(g.UPLOAD_URL,[x[1] for x in fake.calls])
        fake=Fake(upload={"error":-235})
        out=g.ReplyTransport(fake,lambda:NOW,CTX,lambda:True).send_file("x.pdf",b"%PDF-1.4",remaining=2)
        self.assertEqual(out.state,"rejected");self.assertNotIn(g.REPLY_URL,[x[1] for x in fake.calls])
        fake=Fake(upload={"error":0,"data":{}})
        out=g.ReplyTransport(fake,lambda:NOW,CTX,lambda:True).send_file("x.pdf",b"%PDF-1.4",remaining=2)
        self.assertEqual(out.state,"uncertain");self.assertNotIn(g.REPLY_URL,[x[1] for x in fake.calls])
    def test_ack_strict(self):
        for data in ({"user_id":"23","message_id":"sent","quota":{"type":"reply","total":8,"remain":3}},
                     {"user_id":"22","message_id":"incoming-exact","quota":{"type":"reply","total":8,"remain":3}},
                     {"user_id":"22","message_id":"out","quota":{"type":"active","total":8,"remain":3}},
                     {"user_id":"22","message_id":"out","quota":{"type":"reply","total":8,"remain":4}},
                     {"user_id":"22","message_id":"out","quota":{"type":"reply","total":8,"remain":2}}):
            self.assertEqual(g.ack({"error":0,"data":data},CTX,4,NOW).state,"uncertain")
        self.assertEqual(g.ack({"error":-235},CTX,4,NOW).state,"rejected")
    def test_buttons_and_desktop_scope(self):
        tokens={c:"#VPT1."+n*32 for c,n in zip(g.EVENT_CHOICES,"abc")}
        hashes={k:g.action_hash(v) for k,v in tokens.items()}
        message=g.redacted_message("Xác nhận",hashes,mode="oa.query.hide",kind="event")
        self.assertNotIn(tokens["DUTHAY"],str(message))
        live=g.materialize_message(message,lambda h,c:tokens[c],mode="oa.query.hide")
        self.assertEqual([x["title"] for x in live["attachment"]["payload"]["buttons"]],["Tham dự","Không tham dự","Dự thay"])
        self.assertEqual(g.parse_action(tokens["THAMDU"])["token_hash"],hashes["THAMDU"])
        self.assertIsNone(g.parse_action("Đồng ý"))
        ref="ABCDEFGHIJKL"
        self.assertEqual(g.parse_action("COM "+ref+" DONGY")["desktop_hash"],g.desktop_hash(ref,"DONGY"))
        self.assertEqual(g.parse_action("DUTHAY "+ref+" Nguyễn Văn A | Cơ quan")["details"],("Nguyễn Văn A","Cơ quan"))
        self.assertIsNone(g.parse_action("DUTHAY "+ref+" Nguyễn Văn A"))
        with self.assertRaises(g.Hold):g.materialize_message(message,lambda h,c:tokens["THAMDU"],mode="oa.query.hide")
    def test_template_real_name_cutoff_and_file_truth(self):
        kwargs=dict(title="Hội nghị A",start=datetime(2026,12,30,8),end=datetime(2026,12,30,10),cutoff=datetime(2026,12,29,16),
                    link="https://example.org/su-kien?event=example",reference="ABCDEFGHIJKL")
        text=g.render_text(**kwargs,real_name="Nguyễn Văn A",has_file=True)
        self.assertIn("Kính gửi đồng chí Nguyễn Văn A,",text);self.assertIn("giấy mời đã gửi",text)
        self.assertIn("08:00 – 10:00 ngày 30/12/2026",text)
        text=g.render_text(**kwargs,real_name="Fake<id>",summary="URL https://host",has_file=False)
        self.assertIn("Kính gửi đồng chí,",text);self.assertNotIn("giấy mời đã gửi",text);self.assertNotIn("https://host",text)
        self.assertEqual(text.count("https://"),1)
    def test_expired_before_network(self):
        fake=Fake()
        out=g.ReplyTransport(fake,lambda:NOW+g.MAX_AGE_MS+10_000,CTX,lambda:True).send({"text":"x"},remaining=1)
        self.assertEqual(out.state,"held");self.assertEqual(fake.calls,[])

if __name__=="__main__":unittest.main()
