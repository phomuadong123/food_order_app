"""Targeted R5 private OA retrieval/response fixtures; no provider or database."""
import importlib.util
from datetime import datetime,timedelta
from pathlib import Path
import sys
import types
import unittest
from unittest import mock
from collections import Counter

from food_order_app.vptutq_events import domain as d
from food_order_app.vptutq_events import oa_contract as contract
import food_order_app.vptutq_events as package

ROOT=Path(__file__).resolve().parents[1]/"food_order_app/vptutq_events"
CODE="SK-0123456789ABCDEF"
ACCOUNT="a"*64
UID="123456789012345678"
OA="987654321098765432"
NOW=datetime(2027,1,2,10)

class Row(dict):
    __getattr__=dict.get
    __setattr__=dict.__setitem__


def load_sources():
    """Only source-under-test imports; all framework/DB/provider replaced."""
    f=types.ModuleType("frappe");f.db=mock.Mock();f.conf={};f.whitelist=lambda **kw:lambda fn:fn
    f.get_doc=mock.Mock()
    utils=types.ModuleType("frappe.utils");utils.get_datetime=lambda x: x if isinstance(x,datetime) else datetime.fromisoformat(x)
    utils.now_datetime=lambda:NOW
    api=types.ModuleType("food_order_app.vptutq_events.api");api.EVENT="VPTUTQ Event";api.GUEST="VPTUTQ Event Guest"
    api.insert=mock.Mock();api.fail=lambda msg: (_ for _ in ()).throw(ValueError(msg));api.checked=lambda fn,*args,**kw:fn(*args,**kw)
    api.page_result=lambda rows,page,size:{"items":rows[:size],"page":page,"page_size":size,"has_next":len(rows)>size}
    ev=types.ModuleType("food_order_app.vptutq_events.event_service");ev._event=mock.Mock()
    ev._invite=mock.Mock();ev._audit=mock.Mock();ev._deadline=lambda row: row.response_deadline
    ident=types.ModuleType("food_order_app.vptutq_events.identity");ident.read_user=mock.Mock()
    modules={"frappe":f,"frappe.utils":utils,api.__name__:api,ev.__name__:ev,ident.__name__:ident}
    def load(name):
        spec=importlib.util.spec_from_file_location("food_order_app.vptutq_events."+name,ROOT/(name+".py"))
        module=importlib.util.module_from_spec(spec)
        with mock.patch.dict(sys.modules,modules|{spec.name:module}):
            with mock.patch.object(package,"api",api,create=True),mock.patch.object(package,"event_service",ev,create=True),mock.patch.object(package,"identity",ident,create=True):
                spec.loader.exec_module(module)
        return module
    oa_identity=load("oa_identity");modules[oa_identity.__name__]=oa_identity
    with mock.patch.object(package,"oa_identity",oa_identity,create=True):
        inbound=load("inbound")
        modules[inbound.__name__]=inbound
        with mock.patch.object(package,"inbound",inbound,create=True):
            poll=load("inbound_polling")
    return inbound,poll,f,api,ev,ident


class TimedInboundTests(unittest.TestCase):
    def setUp(self):
        self.i,self.poll,self.f,self.a,self.ev,self.ident=load_sources()
        self.receipts={}
        self.actor=Row(name="guest-map",zalo_id=UID,oa_follower=1)
        self.f.db.sql.return_value=[]
        self.event=Row(name="event-A",event_code=CODE,response_deadline=NOW+timedelta(hours=1),ends_on=NOW+timedelta(hours=2))
        self.inv=Row(name="invite-A",event="event-A",zalo_user="guest-map",guest_visible=1,is_current=1,
            creation=NOW-timedelta(days=1),current_invitation_since=NOW-timedelta(days=1),withdrawn_snapshot=None,
            response_state="Pending",substitute_name="",substitute_organization="",responded_on=None,guest_name="Người nhận",
            save=mock.Mock())
        self.ev._event.return_value=self.event;self.f.get_doc.return_value=self.inv
        self.legacy=None;self.invited=True
        def read(doctype,filters,fields,**kw):
            if doctype=="Zalo User Map":
                return self.actor if filters==self.actor.name or isinstance(filters,dict) and filters.get("name")==self.actor.name and filters.get("zalo_id")==UID else None
            if doctype==self.i.TIMED_RECEIPT:
                if "receipt_key" not in filters:
                    row=next((r for r in self.receipts.values() if all(r.get(k)==v for k,v in filters.items())),None)
                    return row.name if row else None
                row=self.receipts.get(filters["receipt_key"])
                return row.name if row and fields=="name" else row
            if doctype==self.i.RECEIPT:return self.legacy
            if doctype==self.a.EVENT:return self.event.name if filters["event_code"]==CODE else None
            if doctype==self.a.GUEST:return self.inv.name if self.invited else None
            raise AssertionError(doctype)
        self.f.db.get_value.side_effect=read
        def insert(doctype,values):
            self.assertEqual(doctype,self.i.TIMED_RECEIPT)
            row=Row(values,name="receipt-"+str(len(self.receipts)))
            self.assertNotIn(row.receipt_key,self.receipts);self.receipts[row.receipt_key]=row;return row
        self.a.insert.side_effect=insert

    def ms(self,dt):
        delta=dt.replace(tzinfo=self.i.ZONE)-self.i.EPOCH
        return delta.days*86400000+delta.seconds*1000+delta.microseconds//1000
    def data(self,**kw):
        return {"schema":"vptutq-oa-conversation-reply-v1","account_key":ACCOUNT,"expected_actor":"guest-map",
            "expected_uid":UID,"oa_id":OA,"message_id":"message-1","src":1,"from_id":UID,"to_id":OA,
            "time":self.ms(NOW-timedelta(minutes=2)),"type":"text","message":CODE+" THAMDU",
            "requested_epoch_ms":self.ms(NOW-timedelta(minutes=1,seconds=10)),
            "observed_epoch_ms":self.ms(NOW-timedelta(minutes=1)),"ambiguous_time":False}|kw
    def call(self,**kw):
        return self.i.accept_verified(self.data(**kw),lambda obj:obj)
    def latest(self):
        return list(self.receipts.values())[-1]

    def test_new_dual_oa_uid_records_to_exact_app_map_and_raw_app_id_is_held(self):
        app_uid="223456789012345678"
        self.actor.zalo_id=app_uid
        settings=types.SimpleNamespace(site="meals.example.com",app_id="111111111",oa_id=OA)
        provider=types.ModuleType("food_order_app.vptutq_events.production_oa")
        provider.approved_settings=lambda:settings
        provider.account_key=lambda _:ACCOUNT
        binding=Row(name="oa-new",linked_map=self.actor.name,account_scope=d.digest(["vptutq-oa-followers-v1",settings.site,settings.app_id,settings.oa_id]),
                    oa_uid=UID,app_uid=app_uid)
        with mock.patch.object(self.i.oa_identity,"_binding",return_value=[binding]),mock.patch.dict(sys.modules,{provider.__name__:provider}),mock.patch.object(package,"production_oa",provider,create=True):
            result=self.call()
            self.assertEqual(result["status"],"recorded")
            self.assertEqual(self.inv.response_state,"Attend")
            self.assertEqual(self.latest().actor_zalo,self.actor.name)
            denied=self.call(message_id="other",expected_uid=app_uid,from_id=app_uid,message=CODE+" VANG")
            self.assertEqual(denied["status"],"held")
            self.assertEqual(self.inv.response_state,"Attend")

    def test_exact_record_duplicate_conflict_no_raw_ids_and_before_after(self):
        self.assertEqual(self.call()["status"],"recorded")
        row=self.latest();self.assertEqual(row.event,"event-A");self.assertEqual(row.invitation,"invite-A")
        self.assertEqual(row.provider_occurred_on,NOW-timedelta(minutes=2));self.assertEqual(row.fetched_on,NOW-timedelta(minutes=1))
        self.assertEqual(row.evaluated_on,row.processed_on,NOW);self.assertEqual(row.provider_epoch_ms,str(self.ms(row.provider_occurred_on)))
        self.assertEqual(self.inv.responded_on,row.provider_occurred_on);self.assertEqual(self.inv.response_state,"Attend")
        self.assertIn("Pending",row.before_response);self.assertIn("Attend",row.after_response)
        self.assertNotIn(UID,str(row));self.assertNotIn(OA,str(row));self.assertNotIn("message-1",str(row))
        self.assertEqual(self.call()["status"],"duplicate");self.assertEqual(len(self.receipts),1)
        self.assertEqual(self.call(message=CODE+" VANG")["status"],"conflict")
        self.assertEqual(self.latest().reason,"conflicting_message");self.assertFalse(self.latest().event);self.assertEqual(len(self.receipts),2)
        self.assertEqual(self.call(message=CODE+" VANG")["status"],"conflict");self.assertEqual(len(self.receipts),2)
        self.inv.save.assert_called_once();self.ev._audit.assert_called_once();self.f.db.commit.assert_not_called()

    def test_cutoff_older_and_equal_time_no_response_mutation(self):
        self.event.response_deadline=NOW-timedelta(minutes=1,seconds=30)
        self.assertEqual(self.call()["reason"],"received_after_cutoff")
        self.assertEqual(self.latest().provider_occurred_on,NOW-timedelta(minutes=2))
        self.assertFalse(self.latest().processed_on)
        self.assertEqual(self.call(message_id="late",time=self.ms(NOW-timedelta(minutes=1,seconds=20)))["reason"],"sent_after_cutoff")
        self.event.response_deadline=NOW-timedelta(seconds=30)
        self.assertEqual(self.call(message_id="eval")["reason"],"evaluated_after_cutoff")
        self.event.response_deadline=NOW+timedelta(minutes=1)
        self.inv.responded_on=NOW-timedelta(minutes=1,seconds=30);self.inv.response_state="Absent"
        self.assertEqual(self.call(message_id="old")["reason"],"out_of_order")
        self.assertEqual(self.call(message_id="tie",time=self.ms(self.inv.responded_on))["reason"],"ambiguous_same_time")
        self.assertEqual(self.call(message_id="ambiguous",time=self.ms(NOW-timedelta(seconds=65)),ambiguous_time=True)["reason"],"ambiguous_same_time")
        self.assertEqual(self.inv.response_state,"Absent");self.inv.save.assert_not_called();self.ev._audit.assert_not_called()

    def test_verified_duthay_full_bare_missing_or_wrong_scope(self):
        self.assertEqual(self.call(message=CODE+" DUTHAY")["reason"],"substitute_details_required")
        self.assertEqual(self.latest().response_state,"Substitute");self.inv.save.assert_not_called()
        self.assertEqual(self.call(message_id="bad",message=CODE+" DUTHAY A | B | C")["reason"],"invalid_command")
        self.assertEqual(self.call(message_id="unicode-control",message=CODE+" DUTHAY A\u0085B | C")["reason"],"invalid_command")
        self.assertEqual(self.call(message_id="full",message=CODE+" DUTHAY Nguyễn Văn A | Đơn vị B")["status"],"recorded")
        self.assertEqual(self.inv.response_state,"Substitute");self.assertEqual(self.inv.substitute_name,"Nguyễn Văn A")
        self.assertEqual(self.inv.substitute_organization,"Đơn vị B")
        self.assertEqual(self.call(message_id="foreign",from_id="123")["reason"],"invalid_direction")
        self.assertEqual(self.call(message_id="unknown",message="SK-1111111111111111 THAMDU")["reason"],"unknown_event")
        self.assertFalse(self.latest().event);self.assertFalse(self.latest().command_text)
        self.invited=False
        self.assertEqual(self.call(message_id="notinvited")["reason"],"not_invited");self.assertFalse(self.latest().event)
        self.inv.save.assert_called_once()

    def test_cross_stride_equal_time_both_held_then_duplicate_no_response(self):
        settings=types.SimpleNamespace(oa_id=OA)
        claim={"name":"cursor","recipient_zalo":"guest-map","uid":UID,"account_key":ACCOUNT,"floor":NOW-timedelta(days=1)}
        base_ms=self.ms(NOW-timedelta(minutes=2));same=base_ms-4000
        items=[]
        for j in range(15):
            t=base_ms-j*1000
            if j in (4,5):
                items.append({"message_id":"tie-"+str(j),"src":1,"from_id":UID,"to_id":OA,"time":same,
                    "type":"text","message":CODE+(" THAMDU" if j==4 else " VANG")})
            else:
                items.append({"message_id":"other-"+str(j),"src":0,"from_id":OA,"to_id":UID,"time":t,
                    "type":"text","message":"outbound, never an RSVP"})
        def page(offset):
            return self.poll._page({"state":"ok","items":items[offset:offset+10],"short":False,
                "requested_epoch_ms":self.ms(NOW-timedelta(seconds=70)),
                "observed_epoch_ms":self.ms(NOW-timedelta(seconds=60))})
        self.poll._locked=mock.Mock(return_value=True)
        p0=page(0);p1=page(5)
        out0=self.poll._process_rows(claim,settings,p0,"next",None,lambda:settings)
        self.assertEqual(out0,Counter(held=2));self.assertEqual(len(self.receipts),2)
        self.assertEqual(self.f.db.commit.call_count,2)
        self.assertTrue(all(r.reason=="ambiguous_same_time" for r in self.receipts.values()))
        out1=self.poll._process_rows(claim,settings,p1,"complete","previous_anchor_and_overlap",lambda:settings)
        self.assertEqual(out1,Counter(duplicate=1));self.assertEqual(len(self.receipts),2)
        # Even if a distinct same-time peer is discovered on another later
        # page without either original row, the durable ambiguity guard holds.
        self.assertEqual(self.call(message_id="third-tie",time=same,message=CODE+" THAMDU")["reason"],"ambiguous_same_time")
        self.assertEqual(self.inv.response_state,"Pending")
        self.inv.save.assert_not_called();self.ev._audit.assert_not_called()

    def test_reactivated_unknown_before_activation_and_exact_epoch(self):
        self.inv.current_invitation_since=None;self.inv.withdrawn_snapshot="{}"
        self.assertEqual(self.call()["reason"],"invitation_time_unknown")
        self.inv.current_invitation_since=NOW-timedelta(minutes=1)
        self.assertEqual(self.call(message_id="before")["reason"],"before_invitation")
        self.inv.current_invitation_since=NOW-timedelta(hours=1)
        for name,stamp in (("seconds",1760000000),("float",self.ms(NOW)-1.0),("bool",True)):
            self.assertEqual(self.call(message_id=name,time=stamp)["reason"],"invalid_timestamp")
            self.assertFalse(self.latest().processed_on)
        self.assertEqual(self.call(message_id="future",time=self.ms(NOW))["reason"],"invalid_timestamp")
        self.inv.is_current=0;self.assertEqual(self.call(message_id="withdrawn")["reason"],"withdrawn_invitation")
        self.inv.save.assert_not_called()

    def test_legacy_receipt_never_reapplied_and_same_value_newer_chronology(self):
        self.legacy=d.digest(["guest-map",CODE,{"response_state":"Attend","substitute_name":"","substitute_organization":""}])
        self.assertEqual(self.call()["reason"],"legacy_duplicate")
        self.legacy=None;self.inv.response_state="Attend";self.inv.responded_on=NOW-timedelta(minutes=3)
        self.assertEqual(self.call(message_id="new-copy")["status"],"recorded")
        self.assertEqual(self.inv.responded_on,NOW-timedelta(minutes=2));self.inv.save.assert_called_once()


class PollCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.i,self.p,self.f,self.a,self.ev,self.ident=load_sources()
        self.now=NOW;self.floor=NOW-timedelta(hours=2)
        self.claim={"name":"cursor","recipient_zalo":"guest-map","uid":UID,"account_key":ACCOUNT,"floor":self.floor,
                    "committed_head":"","last_full_on":None}
    def page(self,start=0,length=10,alter=False):
        base=1800000000000
        rows=[{"message_id":str(n),"src":1,"from_id":UID,"to_id":OA,"time":base-1000*n,
               "type":"text","message":CODE+" THAMDU"} for n in range(start,start+length)]
        if alter:rows[0]["message"]="wrong overlap"
        return {"state":"ok","items":rows,"short":length<10,"requested_epoch_ms":base+2000,"observed_epoch_ms":base+3000}
    def test_exact_overlap_missing_anchor_and_window_exhausted(self):
        p0=self.p._page(self.page());self.assertIsNotNone(p0)
        floor=self.i.epoch_local(p0["items"][-1]["time"])-timedelta(days=1)
        self.claim["floor"]=floor
        self.claim["committed_head"]=self.p._hash("6");self.claim["last_full_on"]=NOW;self.claim["committed_floor"]=floor
        scan=self.p._new_scan(self.claim,p0,NOW)
        self.assertEqual(scan["mode"],"incremental")
        action,_,n=self.p._transition(scan,p0,0,floor);self.assertEqual(action,"next");self.assertTrue(n["anchor_seen"])
        p1=self.p._page(self.page(5))
        self.assertEqual(self.p._transition(n,p1,5,floor)[:2],("complete","previous_anchor_and_overlap"))
        self.assertEqual(self.p._transition(n,self.p._page(self.page(5,alter=True)),5,floor)[:2],("hold","page_overlap_changed"))
        scan=dict(scan,boundary=self.p._hash("not-found"),anchor_seen=False)
        self.assertEqual(self.p._transition(scan,self.p._page(self.page(0,3)),0,floor)[:2],("hold","previous_anchor_missing"))
        last=self.p._page(self.page(90));scan.update(offset=90,overlap=last["hashes"][:5],mode="full")
        action,reason,hold=self.p._transition(scan,last,90,floor)
        self.assertEqual((action,reason,hold["offset"]),("hold","provider_window_exhausted",95))
        self.assertEqual(self.p._pending(d.canonical(hold)),hold)

    def test_malformed_page_and_disabled_gate_no_provider_or_db(self):
        for how in ("duplicate","float","order","short","shape"):
            raw=self.page()
            if how=="duplicate":raw["items"][-1]["message_id"]=raw["items"][0]["message_id"]
            elif how=="float":raw["items"][0]["time"]=1.0
            elif how=="order":raw["items"][9]["time"]=raw["items"][0]["time"]+1
            elif how=="short":raw["short"]=True
            elif how=="shape":raw["items"][0]["surprise"]="data"
            self.assertIsNone(self.p._page(raw))
        provider=types.ModuleType("food_order_app.vptutq_events.production_oa")
        provider.approved_settings=mock.Mock(return_value=None);provider.conversation_page=mock.Mock()
        with mock.patch.dict(sys.modules,{provider.__name__:provider}),mock.patch.object(package,"production_oa",provider,create=True):
            self.assertEqual(self.p.scheduled_inbound(),{"inbound_enabled":False,"provider_calls":0})
        provider.conversation_page.assert_not_called();self.f.db.get_value.assert_not_called();self.f.db.get_single_value.assert_not_called()

    def test_scoped_page_receipts_before_checkpoint_and_continuation(self):
        settings=types.SimpleNamespace(oa_id=OA)
        p0=self.p._page(self.page());self.claim["floor"]=self.i.epoch_local(p0["items"][-1]["time"])-timedelta(days=1)
        p1=self.p._page(self.page(5));self.claim["committed_head"]=self.p._hash("6");self.claim["last_full_on"]=NOW;self.claim["committed_floor"]=self.claim["floor"]
        scan=self.p._new_scan(self.claim,p0,NOW)
        self.assertEqual(self.p._transition(scan,p0,0,self.claim["floor"])[0],"next")
        self.p._locked=mock.Mock(return_value=True)
        calls=[]
        self.i.accept_verified=mock.Mock(side_effect=lambda envelope,verifier:(calls.append(("receipt",envelope["message_id"])),{"status":"recorded"})[1])
        self.f.db.commit.side_effect=lambda:calls.append(("commit",None))
        self.p._save=mock.Mock(side_effect=lambda claim,values,**kw:(calls.append(("checkpoint",values)),True)[1])
        self.p._finish=mock.Mock(return_value=True)
        fetch=mock.Mock(side_effect=lambda settings,uid,offset,count:self.page(offset))
        result=self.p._poll(self.claim,settings,fetch,10**12,lambda:settings)
        self.assertEqual([x.args[2] for x in fetch.call_args_list],[0,5])
        self.assertEqual(result["poll_complete"],1);self.p._finish.assert_called_once()
        # First page defers its exact overlap. Every message was committed
        # before durable checkpoint progression, and no duplicate page rows.
        receipt_ids=[x[1] for x in calls if x[0]=="receipt"]
        self.assertEqual(len(receipt_ids),len(set(receipt_ids)));self.assertEqual(set(receipt_ids),set(str(n) for n in range(15)))
        first_progress=next(i for i,x in enumerate(calls) if x[0]=="checkpoint" and "pending_state" in x[1])
        self.assertEqual(sum(x[0]=="receipt" for x in calls[:first_progress]),5)
        self.assertEqual(sum(x[0]=="commit" for x in calls[:first_progress]),5)

    def test_claim_rechecks_current_scope_and_future_poll_under_actor_lock(self):
        candidate=Row(name="guest-map",zalo_id=UID,floor=self.floor)
        self.p._actor=mock.Mock(return_value=Row(name="guest-map",zalo_id=UID,oa_follower=1))
        self.f.db.sql.return_value=((None,),)
        self.assertIsNone(self.p._claim(ACCOUNT,candidate,24))
        self.f.db.get_value.assert_not_called()
        self.f.db.sql.return_value=((self.floor,),)
        self.f.db.get_value.return_value=Row(name="cursor",cursor_key="key",account_key=ACCOUNT,
            recipient_zalo="guest-map",recipient_uid_hash=self.p._hash(UID),lease_until=None,
            next_poll_on=NOW+timedelta(minutes=1))
        self.assertIsNone(self.p._claim(ACCOUNT,candidate,24))
        self.f.db.set_value.assert_not_called();self.f.db.commit.assert_not_called()

    def test_admin_query_uses_actual_evaluation_date_and_event_join(self):
        self.ev._event.return_value=Row(name="event-A")
        self.f.db.sql.return_value=[]
        answer=self.p.event_inbound_logs("event-A",page=1,page_size=25,search="Name",status="Held",start="2026-12-01",end="2026-12-26")
        self.ident.read_user.assert_called_once_with(admin_only=True)
        self.assertEqual(answer["items"],[])
        sql,args=self.f.db.sql.call_args.args
        self.assertIn("i.event=r.event AND i.zalo_user=r.actor_zalo",sql)
        self.assertIn("r.evaluated_on<%s",sql);self.assertIn("event-A",args);self.assertIn("2026-12-27",args)
        self.assertNotIn("message_id_hash",sql);self.assertNotIn("zalo_id",sql)

if __name__=="__main__":
    unittest.main()
