"""Synthetic outbound contract, no live provider or real notice state."""
import importlib.util
import sys
import types
import unittest
from datetime import datetime
from unittest import mock

from food_order_app.vptutq_events import domain as d
from food_order_app.vptutq_events import notice_engine as n
from food_order_app.vptutq_events.oa_contract import ACK,REJECTED,UNCERTAIN,Outcome,InjectedOA,parse_command,confirm_message,ContractError


class Store:
    def __init__(self,plan):
        self.plan=plan
        self.state="Planned"
        self.acks=[]
        self.step=None
        self.attempt=0
        self.events=[]
    def due(self,now,limit):return [("event","N")] if self.state=="Planned" else []
    def begin(self,ref,now,**kwargs):
        if self.state!="Planned":return None
        self.attempt+=1;self.state="Sending";self.events.append("begin")
        return n.Claim(ref,self.attempt,self.plan,tuple(self.acks))
    def claim_step(self,claim,step,now):
        assert self.state=="Sending" and self.step is None and claim.attempt==self.attempt
        self.step=step;self.events.append("claim:"+step);return True
    def finish_step(self,claim,step,outcome,now):
        assert self.step==step
        self.events.append("finish:"+outcome)
        if outcome==ACK:
            self.acks.append(step);self.step=None
            if len(self.acks)==len(self.plan.steps): self.state="Sent"
        elif outcome==REJECTED:self.state="Failed";self.step=None
        else:self.state="Needs review"
        return True
    def needs_review(self,claim,reason):self.state="Needs review"


class NotificationTests(unittest.TestCase):
    def test_private_attachment_exact_bytes_from_framework_text_or_binary(self):
        # The actual notice _file and authorized download use the same pure
        # digest+File-size gate. Execute the exact notice function in memory.
        from hashlib import sha256
        from test_vptutq_release import functions

        content="Giấy mời hội nghị".encode("utf-8")
        event=types.SimpleNamespace(name="E",invitation_file="F",attachment_digest=sha256(content).hexdigest())
        class File(dict):
            __getattr__=dict.__getitem__
            __setattr__=dict.__setitem__
        file=File(is_private=1,attached_to_doctype="VPTUTQ Event",attached_to_name="E",
                  file_name="giay-moi.txt",file_size=len(content),get_content=mock.Mock(return_value=content))
        class Hold(ValueError):
            pass
        context=functions("vptutq_events/event_notifications.py",{"_file","_hold","_require"},{
            "frappe":types.SimpleNamespace(get_doc=mock.Mock(return_value=file)),
            "a":types.SimpleNamespace(EVENT="VPTUTQ Event"),"d":d,"Hold":Hold})
        read=context["_file"]
        self.assertEqual(read(event),("giay-moi.txt",content))
        file.get_content.return_value=content.decode("utf-8")
        self.assertEqual(read(event),("giay-moi.txt",content))
        for value,size in ((content,len(content)+1),(b"x"*len(content),len(content)),
                           (None,len(content)),(bytearray(content),len(content)),
                           ("\ud800",len(content)),(content,True)):
            file.get_content.return_value=value
            file.file_size=size
            with self.assertRaisesRegex(Hold,"invitation_file_unavailable"):
                read(event)
        file.get_content.reset_mock()
        file.attached_to_name="OTHER"
        with self.assertRaisesRegex(Hold,"invitation_file_unavailable"):
            read(event)
        file.get_content.assert_not_called()
        # Binary that cannot decode as UTF-8 remains untouched and valid only
        # with the exact original size and hash.
        binary=b"\xff\x00\x80"
        self.assertEqual(d.exact_attachment_bytes(binary,len(binary),sha256(binary).hexdigest()),binary)
        self.assertIsNone(d.exact_attachment_bytes(binary,len(binary),"0"*64))

    def test_disabled_no_reads_or_sends(self):
        store=mock.Mock()
        self.assertEqual(n.run_due(store,None,datetime(2027,1,1),max_lateness_seconds=60),{"disabled":True,"attempted":0})
        self.assertEqual(store.mock_calls,[])

    def test_order_durable_claim_then_oa_summary_file_confirmation(self):
        from hashlib import sha256
        file=b"synthetic document"
        code="SK-AAAAAAAAAAAAAAAA"
        plan=n.Plan("notice-key","synthetic-recipient",(
            n.Step("summary",{"text":"Tóm tắt"}),n.Step("file",file_digest=sha256(file).hexdigest()),
            n.Step("confirm",confirm_message(code))),("invitation.pdf",file))
        store=Store(plan)
        calls=[]
        def request(method,url,**kw):
            self.assertIsNotNone(store.step)
            self.assertEqual(store.events[-1],"claim:"+store.step)
            calls.append((method,url,kw))
            return {"error":0,"data":{"token":"synthetic-file-token"}} if "upload" in url else {
                "error":0,"data":{"user_id":"synthetic-recipient","message_id":"synthetic-ack"}}
        adapter=InjectedOA(request,lambda:"synthetic-access")
        result=n.run_due(store,adapter,datetime(2027,1,1),max_lateness_seconds=60)
        self.assertEqual(result["outcomes"],{"sent":1})
        self.assertEqual(store.state,"Sent")
        self.assertEqual([c[1].split("/")[-1] for c in calls],["message","file","message","message"])
        self.assertEqual(calls[2][2]["json"]["message"]["attachment"]["type"],"file")
        self.assertEqual(calls[3][2]["json"]["message"]["attachment"]["type"],"template")
        self.assertNotIn("synthetic-access",plan.fingerprint)
        self.assertEqual(n.run_due(store,adapter,datetime(2027,1,1),max_lateness_seconds=60)["attempted"],0)
        self.assertEqual(len(calls),4)

    def test_explicit_rejected_retry_skips_acknowledged_step_and_uncertain_never_replays(self):
        store=Store(n.Plan("key","synthetic",(n.Step("one",{"text":"first"}),n.Step("two",{"text":"second"}))))
        adapter=mock.Mock()
        adapter.send.side_effect=[Outcome(ACK),Outcome(REJECTED),Outcome(ACK)]
        when=datetime(2027,1,1)
        self.assertEqual(n.run_due(store,adapter,when,max_lateness_seconds=60)["outcomes"],{"failed":1})
        self.assertEqual(store.acks,["one"])
        self.assertEqual(n.run_due(store,adapter,when,max_lateness_seconds=60)["attempted"],0)
        store.state="Planned" # Explicit operator-authorized failed-only retry in fixture.
        self.assertEqual(n.run_due(store,adapter,when,max_lateness_seconds=60)["outcomes"],{"sent":1})
        self.assertEqual([c.args[1]["text"] for c in adapter.send.call_args_list],["first","second","second"])
        uncertain=Store(n.Plan("key2","synthetic",(n.Step("only",{"text":"one"}),)))
        adapter2=mock.Mock(send=mock.Mock(side_effect=TimeoutError()))
        self.assertEqual(n.run_due(uncertain,adapter2,when,max_lateness_seconds=60)["outcomes"],{"needs_review":1})
        self.assertEqual(n.run_due(uncertain,adapter2,when,max_lateness_seconds=60)["attempted"],0)
        adapter2.send.assert_called_once()

    def test_fresh_step_and_ack_clock_holds_confirmation_past_cutoff(self):
        from datetime import timedelta
        now=datetime(2027,1,1,8)
        cutoff=now+timedelta(seconds=2)
        actual=[now]
        ack_times=[]
        class TimedStore(Store):
            def claim_step(self,claim,step,current):
                if current>=cutoff:
                    self.state="Needs review"
                    return "held"
                return super().claim_step(claim,step,current)
            def finish_step(self,claim,step,outcome,current):
                ack_times.append(current)
                return super().finish_step(claim,step,outcome,current)
        store=TimedStore(n.Plan("N","synthetic",(n.Step("summary",{"text":"S"}),n.Step("confirmation",{"text":"C"}))))
        def send(*args):
            actual[0]=now+timedelta(seconds=3)
            return Outcome(ACK)
        adapter=mock.Mock(send=mock.Mock(side_effect=send))
        outcome=n.run_due(store,adapter,now,max_lateness_seconds=60,clock=lambda:actual[0])
        self.assertEqual(outcome["outcomes"],{"needs_review":1})
        self.assertEqual(ack_times,[now+timedelta(seconds=3)])
        self.assertEqual(store.acks,["summary"])
        adapter.send.assert_called_once_with("synthetic",{"text":"S"})

    def test_cutoff_crossed_by_claim_commit_no_provider_and_current_context_source(self):
        from datetime import timedelta
        from pathlib import Path
        import ast
        now=datetime(2027,1,1,8); cutoff=now+timedelta(seconds=1); actual=[now]
        class SlowClaim(Store):
            def claim_step(self,claim,step,current):
                result=super().claim_step(claim,step,current)
                actual[0]=cutoff
                return result
        store=SlowClaim(n.Plan("N","synthetic",(n.Step("confirmation",{"text":"C"}),),send_before=cutoff))
        adapter=mock.Mock()
        result=n.run_due(store,adapter,now,max_lateness_seconds=60,clock=lambda:actual[0])
        self.assertEqual(result["outcomes"],{"needs_review":1})
        adapter.send.assert_not_called()
        self.assertEqual(store.acks,[])
        # Source-specific current read order: hint, discard snapshot, actual map
        # lock, actual parent lock, then current notice lock.
        path=Path(__file__).parents[1]/"food_order_app/vptutq_events/event_notifications.py"
        tree=ast.parse(path.read_text())
        cls=next(c for c in tree.body if isinstance(c,ast.ClassDef) and c.name=="FrappeNoticeStore")
        fn=next(f for f in cls.body if isinstance(f,ast.FunctionDef) and f.name=="_lock_context")
        source=ast.get_source_segment(path.read_text(),fn)
        self.assertLess(source.index("hint=frappe.db.get_value"),source.index("frappe.db.rollback()"))
        self.assertLess(source.index("frappe.db.rollback()"),source.index("access.profile(hint.recipient_zalo,lock=True)"))
        self.assertLess(source.index("access.profile(hint.recipient_zalo,lock=True)"),source.index("events._event(parent_id,lock=True)"))
        self.assertLess(source.index("events._event(parent_id,lock=True)"),source.index("row=self._get(ref)"))

    def test_first_valid_selected_milestone_only_invitation(self):
        flags=dict.fromkeys(d.MILESTONES,False)|{"before_24h":True,"before_1h":True,"start":True}
        now=datetime(2027,1,2,7)
        result=d.notice_plan("E","O",["U"],["U"],flags,"2027-01-02 09:00","2027-01-02 10:00",
                             created_on=now,response_deadline="2027-01-02 09:30")
        guest=[r for r in result if r["kind"]=="Guest"]
        self.assertEqual([r["purpose"] for r in guest],["Reminder","Invitation","Status"])
        self.assertEqual(guest[0]["state"],"Needs review")

    def test_exact_pc_code_parser_no_incomplete_substitute_response(self):
        code="SK-AAAAAAAAAAAAAAAA"
        self.assertEqual(parse_command(code+" THAMDU",expected_code=code),{"state":"Attend","needs_substitute_details":False})
        self.assertTrue(parse_command(code+" DUTHAY",expected_code=code)["needs_substitute_details"])
        for invalid in ("SK-BBBBBBBBBBBBBBBB THAMDU",code+" ADMIN",code+" THAMDU extra"):
            with self.assertRaises(ContractError):parse_command(invalid,expected_code=code)


class FollowerContractTests(unittest.TestCase):
    def load(self):
        from pathlib import Path
        path=Path(__file__).parents[1]/"food_order_app/vptutq_events/follower_sync.py"
        f=types.ModuleType("frappe");f.whitelist=lambda **kw:lambda fn:fn
        utils=types.ModuleType("frappe.utils");utils.now_datetime=lambda:None;utils.get_system_timezone=lambda:"Asia/Ho_Chi_Minh"
        provider=types.ModuleType("food_order_app.vptutq_events.follower_provider")
        membership=types.ModuleType("food_order_app.vptutq_events.follower_membership")
        import food_order_app.vptutq_events as pkg
        with mock.patch.dict(sys.modules,{"frappe":f,"frappe.utils":utils,provider.__name__:provider,membership.__name__:membership}),mock.patch.object(pkg,"follower_provider",provider,create=True),mock.patch.object(pkg,"follower_membership",membership,create=True):
            spec=importlib.util.spec_from_file_location("food_order_app.vptutq_events._test_sync",path)
            module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        return module
    def test_complete_pages_and_metadata_preserving_reconciliation(self):
        m=self.load()
        page={None:{"items":[{"external_id":"SYN-A","display_name":"A"}],"next_cursor":"p2"},
              "p2":{"items":[{"external_id":"SYN-B","display_name":"B"},{"external_id":"SYN-A","display_name":"A"}],"next_cursor":None}}
        snapshot=m.collect_snapshot(page.__getitem__)
        self.assertEqual(snapshot,{"SYN-A":"A","SYN-B":"B"})
        self.assertEqual(m.reconciliation(snapshot,{"SYN-A":False,"SYN-X":True,"SYN-Z":False}),
                         ([("SYN-B","B")],[],[]))
        with self.assertRaises(d.Invalid):
            m.collect_snapshot(lambda cursor:{"items":[],"next_cursor":"repeated"})


class InboundSourceTests(unittest.TestCase):
    def test_verified_sender_exact_event_and_duplicate_receipt(self):
        import ast
        from pathlib import Path
        from food_order_app.vptutq_events.oa_contract import CODE,parse_command,ContractError
        path=Path(__file__).parents[1]/"food_order_app/vptutq_events/inbound.py"
        tree=ast.parse(path.read_text())
        node=next(item for item in tree.body if isinstance(item,ast.FunctionDef) and item.name=="accept_verified")
        class Row(dict):
            __getattr__=dict.__getitem__
        code="SK-AAAAAAAAAAAAAAAA"
        user=Row(name="U",zalo_id="SYN-U")
        doc=Row(name="E",ends_on=datetime(2027,1,1,12),response_deadline=datetime(2027,1,1,11))
        invite=Row(name="I",response_state="Pending",substitute_name="",substitute_organization="",save=mock.Mock())
        db=mock.Mock()
        prior={}
        data={"message_id":"synthetic-message","zalo_id":"SYN-U","event_code":code,"message":code+" THAMDU",
              "substitute_name":"","substitute_organization":""}
        def read(doctype,filters,fields,**kw):
            if doctype=="Zalo User Map":return user if filters["zalo_id"]==user.zalo_id else None
            if doctype=="VPTUTQ Event Inbound Receipt":return prior.get(filters["receipt_key"])
            if doctype=="VPTUTQ Event":return "E" if filters["event_code"]==code else None
            raise AssertionError(doctype)
        db.get_value.side_effect=read
        def insert(doctype,values):
            self.assertEqual(doctype,"VPTUTQ Event Inbound Receipt")
            prior[values["receipt_key"]]=Row(name="R",payload_digest=values["payload_digest"])
        a=types.SimpleNamespace(EVENT="VPTUTQ Event",insert=mock.Mock(side_effect=insert))
        events=types.SimpleNamespace(_event=mock.Mock(return_value=doc),_invite=mock.Mock(return_value=invite),
            _deadline=lambda doc:doc.response_deadline,_audit=mock.Mock())
        namespace={"frappe":types.SimpleNamespace(db=db),"oa_identity":types.SimpleNamespace(legacy_allowed=lambda _:True),"get_datetime":lambda value:value,
            "now_datetime":lambda:datetime(2027,1,1,8),"a":a,"events":events,"d":d,"CODE":CODE,
            "parse_command":parse_command,"ContractError":ContractError,"RECEIPT":"VPTUTQ Event Inbound Receipt"}
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(path),"exec"),namespace)
        accept=namespace["accept_verified"]
        self.assertEqual(accept(None,None),{"status":"not_verified"})
        self.assertEqual(accept(None,lambda _:data),{"status":"recorded"})
        events._invite.assert_called_with("E","U",lock=True)
        self.assertEqual(invite.response_state,"Attend")
        self.assertEqual(accept(None,lambda _:data),{"status":"duplicate"})
        invite.save.assert_called_once();events._audit.assert_called_once();a.insert.assert_called_once()
        self.assertEqual(accept(None,lambda _:{**data,"zalo_id":"FOREIGN"}),{"status":"not_authorized"})
        self.assertEqual(accept(None,lambda _:{**data,"message":code+" VANG"}),{"status":"not_verified"})
        self.assertEqual(accept(None,lambda _:{**data,"message_id":"other","message":code+" DUTHAY"}),{"status":"substitute_details_required"})
        self.assertEqual(invite.response_state,"Attend")


if __name__=="__main__":
    unittest.main()
