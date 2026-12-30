"""Regression: actual standalone native claim scope contains datetime cutoff.
No provider, no native database, and no changes to the shared canonical codec.
"""
import unittest
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace as S
from food_order_app.vptutq_events import domain as d,government_reply_contract as g
from test_r77_government_integration import load
NOW=datetime(2026,12,30,9)
FIELDS=("account_key","actor_zalo","recipient_hash","notice_key","scope_kind","event","event_invitation","conference","conference_invitation","conference_meal","response_epoch","cutoff")

def server_datetime(v):
    if isinstance(v,datetime):return v
    return datetime.fromisoformat(v)

class StandalonePlanFingerprint(unittest.TestCase):
    def setUp(self):
        # Actual product scope and cutoff normalization, native datetime values.
        bs=load("vptutq_events/government_bindings.py",["_time","_digest","_same_scope","meal_scope"],
                {"g":g,"d":d,"get_datetime":server_datetime,"SCOPE_FIELDS":FIELDS})
        self.b=S(**{k:bs[k] for k in ("_time","_same_scope","meal_scope")})
        self.conf=S(name="Synthetic-C",conference_name="Synthetic conference",deadline=NOW+timedelta(hours=2),starts_on=NOW+timedelta(hours=1),ends_on=NOW+timedelta(hours=3),registration_starts_on=NOW-timedelta(minutes=10),venue="Synthetic venue")
        self.meal=S(name="Synthetic-Child",meal_date=NOW.date(),meal_period="Synthetic period",venue="Synthetic venue")
        self.conf.meals=[self.meal]
        self.invite=S(name="Synthetic-Invite",conference=self.conf.name,zalo_user="Synthetic-Actor",creation=NOW-timedelta(minutes=5))
        self.profile=S(name="Synthetic-Actor")
        self.recipient="990000077100000011"
        self.scope,self.activation=self.b.meal_scope(account="a"*64,recipient=self.recipient,profile=self.profile,notice_key="b"*64,conf=self.conf,invite=self.invite,meal=self.meal)
        self.context=S(recipient=self.recipient,incoming_hash="c"*64,occurred_ms=1735549300000)
        self.msg={"text":"Synthetic text","attachment":{"type":"template","payload":{"buttons":[]}}}
        self.fn=load("vptutq_events/government_conference.py",["_plan_fingerprint"],{"b":self.b,"d":d})["_plan_fingerprint"]
    def test_native_datetime_and_canonical_text_same_exact_digest(self):
        self.assertIsInstance(self.scope["cutoff"],datetime)
        with self.assertRaises(TypeError):d.digest(["gov-conference-plan-v1",self.scope,self.context.incoming_hash,self.msg])
        original=dict(self.scope)
        normalized=dict(self.scope,cutoff=str(self.scope["cutoff"]))
        expected=d.digest(["gov-conference-plan-v1",normalized,self.context.incoming_hash,self.msg])
        self.assertEqual(self.fn(self.scope,self.context,self.msg),expected)
        self.assertEqual(self.fn(normalized,self.context,self.msg),expected)
        self.assertEqual(self.fn(self.scope,self.context,self.msg),expected)
        self.assertEqual(self.scope,original)
        self.assertIsInstance(self.scope["cutoff"],datetime)
    def test_invalid_and_changed_scope_fail_or_bind_differently(self):
        for cutoff in (None,NOW.replace(tzinfo=timezone.utc),""):
            with self.assertRaises(g.Hold):self.fn(dict(self.scope,cutoff=cutoff),self.context,self.msg)
        with self.assertRaises(ValueError):self.fn(dict(self.scope,cutoff="not-a-datetime"),self.context,self.msg)
        start=self.fn(self.scope,self.context,self.msg)
        self.assertNotEqual(start,self.fn(dict(self.scope,cutoff=self.scope["cutoff"]+timedelta(seconds=1)),self.context,self.msg))
        self.assertNotEqual(start,self.fn(dict(self.scope,conference_meal="Other-child"),self.context,self.msg))
        self.assertNotEqual(start,self.fn(self.scope,S(incoming_hash="d"*64),self.msg))
        self.assertNotEqual(start,self.fn(self.scope,self.context,{"text":"Other"}))
    def test_actual_claim_uses_native_scope_and_rejects_replay_or_mismatch(self):
        step={"state":"planned"};calls=[];scope=self.scope;profile={"real_name":"Synthetic"}
        self.b.reserve_context=lambda *a:calls.append("reserve")
        self.b.ensure_bindings=lambda *a:("SYNTHETICREF23",{"DONGY":"e"*64,"KHONGDONGY":"f"*64})
        n=S(DELIVERY_FAILED="failed",SENDING="sending",_delivery_status=lambda *a:calls.append("sending"))
        ns=load("vptutq_events/government_conference.py",["_plan_fingerprint","_claim_child"],
            {"notification":n,"b":self.b,"d":d,"g":g,"api":S(),"get_datetime":server_datetime,"now_datetime":lambda:NOW,
             "_locked":lambda *a:(S(name="Synthetic-row"),{},self.conf,self.invite,profile,self.recipient),
             "_step":lambda *a:step,"_wait_child":lambda *a:None,
             "_child_scope":lambda *a:(scope,self.activation,"Synthetic conference","Synthetic period",self.meal),
             "access":S(auth_path=lambda x:"/xac-nhan-com-hoi-nghi?conference=Synthetic-C"),"_write":lambda *a:calls.append("write")})
        settings=S(origin="https://synthetic.example.org",government_button_mode="oa.query.hide")
        ctx=self.context
        with self.assertRaises(g.Hold):ns["_claim_child"]("row","child",settings,{"scope":dict(scope,cutoff=scope["cutoff"]+timedelta(seconds=1))},ctx)
        self.assertEqual(calls,[])
        result=ns["_claim_child"]("row","child",settings,{"scope":scope},ctx)
        self.assertIs(result[0],scope)
        self.assertIsInstance(scope["cutoff"],datetime)
        self.assertEqual(calls,["reserve","write"])
        self.assertEqual(step["state"],"claimed")
        self.assertEqual(step["fingerprint"],self.fn(scope,ctx,result[1]))
        with self.assertRaises(g.Hold):ns["_claim_child"]("row","child",settings,{"scope":scope},ctx)
        self.assertEqual(calls,["reserve","write"])
if __name__=="__main__":unittest.main()
