"""Synthetic unit coverage for QA/production trust separation. No requests or sockets."""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch
from food_order_app import qa_origin
from test_public_vote_boundaries import function


class QABindingTests(unittest.TestCase):
    def setUp(self):
        self.site = "vptutq-qa.localhost"
        self.origin = "http://localhost:18188"
        self.slot = "show-"+"a"*16+".localhost:18188"
        self.request = NS(host="localhost:18188", scheme="http",method="GET",headers={},args={})
        self.f = NS(local=NS(site=self.site,request=self.request),flags=NS(vptutq_presentation=None),
                    session=NS(user="Guest"), conf={"vptutq_demo":True,"vptutq_qa_site":self.site,
                    "host_name":self.origin,"vptutq_qa_origin":self.origin})
        self.row = NS(provider="Local daily demo", name="vote01")
        self.principal = NS(vote_session="vote01",lunch_session="meal",zalo_user="mapped")
        self.csrf = []
        g={"frappe":self.f, "qa_origin":qa_origin,
           "vote_auth":NS(_current_session_row=lambda:self.row,
                          get_current_vote_principal=lambda **_:self.principal,
                          require_vote_csrf=lambda:self.csrf.append(True)),
           "access":NS(profile=lambda _:NS(zalo_id="server-fixture"),eligible=lambda _:True), "_deny":lambda:(_ for _ in ()).throw(PermissionError())}
        self.kind = function("verified_web.py","_qa_request_kind",g)
        self.identity = function("verified_web.py","_qa_daily_id",g)
        self.page = function("verified_web.py","site_page",{**g,"strict_web_enabled":lambda:False})
        self.verified = []
        def signed(session, *, mutation):
            self.verified.append((session,mutation))
            if session!="meal":raise PermissionError()
            return NS(zalo_id="slot-user")
        self.mods = patch.dict("sys.modules",{
            "food_order_app.demo_fixtures":NS(synthetic_daily_participant_ids=lambda:("synthetic",)),
            "food_order_app.demo_vote":NS(_identity=signed),"food_order_app.demo_access":NS(enabled=lambda:True)})
        self.mods.start();self.addCleanup(self.mods.stop)
    def test_missing_binding_unspecified_origin_wrong_site_host_and_demo_flags_deny(self):
        for k in ("vptutq_qa_origin","host_name","vptutq_qa_site","vptutq_demo"):
            v=self.f.conf.pop(k)
            self.assertIsNone(self.kind())
            self.f.conf[k]=v
        for site in ("vptutq.localhost","localhost","other.localhost","live.example.invalid"):
            self.f.local.site=site;self.assertIsNone(self.kind())
        self.f.local.site=self.site
        for host in ("localhost:8085","other.localhost:18188","external.example.invalid",self.slot):
            self.request.host=host;self.assertIsNone(self.kind())
    def test_loopback_identity_comes_only_from_bound_cookie(self):
        for scope,person in (("payment",None),("daily","synthetic"),("daily","server-fixture")):
            with self.assertRaises(PermissionError):self.identity(scope,"meal",person,False)
        self.assertEqual(self.identity("daily","meal",None,False),"server-fixture")
        self.row.provider="Zalo OAuth callback"
        with self.assertRaises(PermissionError):self.identity("daily","meal",None,False)
        self.row.provider="Local daily demo"
        for session in ("unbound",None):
            with self.assertRaises(PermissionError):self.identity("daily",session,None,False)
        with self.assertRaises(PermissionError):self.identity("daily","meal",None,True)
        self.request.method="POST"
        with self.assertRaises(PermissionError):self.identity("daily","meal",None,True)
        self.request.headers["Sec-Fetch-Site"]="same-origin"
        self.assertEqual(self.identity("daily","meal",None,True),"server-fixture")
        self.assertEqual(self.csrf,[True])
    def test_presentation_principal_and_session_remain_server_bound(self):
        self.request.host = self.slot
        with self.assertRaises(PermissionError):self.identity("daily","meal","slot-user",False)
        self.f.flags.vptutq_presentation={"scope":"daily"}
        self.assertEqual(self.identity("daily","meal",None,False),"slot-user")
        self.assertEqual(self.identity("daily","meal","slot-user",True),"slot-user")
        with self.assertRaises(PermissionError):self.identity("daily","meal","synthetic",False)
        with self.assertRaises(PermissionError):self.identity("daily","other",None,False)
        self.assertIn(("meal",True), self.verified)
    def test_cli_bootstrap_never_a_web_bypass(self):
        self.f.local.request=None
        with self.assertRaises(PermissionError):self.identity("daily","meal","synthetic",True)
        self.f.session.user="Administrator"
        self.assertEqual(self.identity("daily","meal","synthetic",True),"synthetic")
        with self.assertRaises(PermissionError):self.identity("daily","meal","unrelated",True)
        self.f.local.request=NS(host="unrelated.example.invalid",scheme="https",method="POST",headers={})
        with self.assertRaises(PermissionError):self.identity("daily","meal","synthetic",True)
    def test_site_pages_not_open_on_broad_demo_flag_or_legacy_payment(self):
        self.assertIs(self.page("daily","/vote","meal"),False)
        self.f.session.user="signed-in"
        self.assertIs(self.page("daily","/vote","meal"),True)
        self.request.args["zalo_id"]="not-used"
        with self.assertRaises(PermissionError):self.page("daily","/vote","meal")
        self.request.args.clear()
        with self.assertRaises(PermissionError):self.page("payment","/payment")
        self.request.host="other.localhost:18188"
        with self.assertRaises(PermissionError):self.page("daily","/vote","meal")
        self.request.host=self.slot;self.f.flags.vptutq_presentation={"scope":"daily"}
        self.assertIs(self.page("daily","/vote","meal"),False)
        with self.assertRaises(PermissionError):self.page("daily","/vote","other")
