"""Source-only deep entry contract; actual native WSGI/provider mock separate."""
import ast
import hashlib
import importlib.util
import sys
from datetime import datetime,timedelta
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock,patch

from food_order_app.vptutq_events import domain
from test_dashboard_auth import MultiDict,load_module,ORIGIN
ROOT=Path(__file__).resolve().parents[1]/"food_order_app"
APP="1234567890123456"


def fn(path,name,ctx):
    t=ast.parse((ROOT/path).read_text(encoding="utf8"))
    n=next(x for x in t.body if isinstance(x,ast.FunctionDef) and x.name==name)
    exec(compile(ast.Module(body=[n],type_ignores=[]),path,"exec"),ctx)
    return ctx[name]


class EntryTests(TestCase):
    def setUp(self):
        self.f=NS(db=NS(sql=Mock(return_value=[])))
        self.access=NS(eligible=lambda u:u.active,role=lambda u:u.role,MANAGER_ROLES={"Admin","Quản trị bếp"})
        self.links=load_module("offline_deeplink","dashboard_deeplink.py",{
            "frappe":self.f,"food_order_app.conference.access":self.access,
            "food_order_app.vptutq_events.domain":domain})
    def req(self,path,args=(),headers=None,method="GET"):
        return NS(path=path,args=MultiDict(args),headers=headers or {},method=method,scheme="https")
    def test_raw_app_hint_not_identity_and_malformed_denied(self):
        x=self.links.parse_request(self.req("/trang-chu",{"zalo_id":APP}),"home")
        raw=self.links.encode(x)
        self.assertNotIn(APP.encode(),raw)
        self.assertEqual(self.links.decode(raw),x)
        u=NS(zalo_id=APP,name="own",role="User",active=False)
        self.assertEqual(self.links.destination(u,x),"/trang-chu") # authenticated but inactive guidance
        u.zalo_id="1234567890123457"
        self.assertIsNone(self.links.destination(u,x))
        for args in ({"zalo_id":"00"},{"zalo_id":"1 "},{"zalo_id":"9223372036854775808"},
                     {"zalo_id":APP,"next":"https://evil"},[("zalo_id",APP),("zalo_id",APP)],{}):
            with self.assertRaises(ValueError):self.links.parse_request(self.req("/trang-chu",args),"home")
        for bad in (b"v1",b'v2:{"page":"home","page":"events"}',b"v2:{}",b"v2:bad"):
            self.assertIsNone(self.links.decode(bad))
    def test_cross_site_top_level_only_and_known_enum(self):
        hdr={"Sec-Fetch-Site":"cross-site","Sec-Fetch-Mode":"navigate","Sec-Fetch-Dest":"document"}
        x=self.links.parse_request(self.req("/su-kien",{"event":"EV-1"},hdr),"events")
        self.assertEqual(x["event"],"EV-1")
        for mode,dest in (("no-cors","image"),("cors","empty"),(None,None)):
            bad={"Sec-Fetch-Site":"cross-site","Sec-Fetch-Mode":mode,"Sec-Fetch-Dest":dest}
            with self.assertRaises(ValueError):self.links.parse_request(self.req("/su-kien",{"event":"EV-1"},bad),"events")
        for args in ({"next":"//evil"},{"view":"edit"},{"view":"http://evil","event":"EV-1"},
                     [("event","A"),("event","B")],{"event":" A "},{"event":"A","zalo_id":APP}):
            with self.assertRaises(ValueError):self.links.parse_request(self.req("/su-kien",args),"events")
        with self.assertRaises(ValueError):self.links.parse_request(self.req("/unknown"),"events")
        self.assertEqual(self.links.parse_request(self.req("/lich-su-ca-nhan"),"history")["page"],"history")
    def test_meal_selection_exact_admin_only_without_event_or_external_next(self):
        import food_order_app.vptutq_events as pkg
        ev=NS(_event=Mock(side_effect=AssertionError("no object lookup for picker")),_scope=Mock(),_edit_allowed=Mock())
        x=self.links.parse_request(self.req("/su-kien",{"view":"meal-select"}),"events")
        self.assertEqual(self.links.decode(self.links.encode(x)),x)
        with patch.object(pkg,"event_service",ev,create=True),patch.dict(sys.modules,{"food_order_app.vptutq_events.event_service":ev}):
            for role in ("User","Quản trị bếp",""):
                self.assertIsNone(self.links.destination(NS(name="own",zalo_id=APP,role=role,active=True),x))
            self.assertEqual(self.links.destination(NS(name="own",zalo_id=APP,role="Admin",active=True),x),"/su-kien?view=meal-select")
            self.assertIsNone(self.links.destination(NS(name="own",zalo_id=APP,role="Admin",active=False),x))
        for args in ({"event":"E","view":"meal-select"},{"view":"meal-select","next":"https://evil"},
                     [("view","meal-select"),("view","create")]):
            with self.assertRaises(ValueError):self.links.parse_request(self.req("/su-kien",args),"events")
        ev._event.assert_not_called()

    def test_catalog_admin_exact_entry(self):
        x=self.links.parse_request(self.req("/danh-muc-dung-chung"),"catalog")
        self.assertEqual(self.links.decode(self.links.encode(x)),x)
        for role in ("User","Quản trị bếp",""):
            self.assertIsNone(self.links.destination(NS(name="own",zalo_id=APP,role=role,active=True),x))
        self.assertEqual(self.links.destination(NS(name="own",zalo_id=APP,role="Admin",active=True),x),"/danh-muc-dung-chung")
        self.assertIsNone(self.links.destination(NS(name="own",zalo_id=APP,role="Admin",active=False),x))
        for args in ({"next":"https://evil"},{"view":"catalog"},{"agency_id":"A"}):
            with self.assertRaises(ValueError):self.links.parse_request(self.req("/danh-muc-dung-chung",args),"catalog")

    def test_event_permission_after_identity_only(self):
        import food_order_app.vptutq_events as pkg
        ev=NS(_event=Mock(return_value=NS(name="EV-1")),_scope=Mock(),_edit_allowed=Mock(return_value=False))
        u=NS(name="own",zalo_id=APP,role="User",active=True)
        x=self.links.parse_request(self.req("/su-kien",{"event":"EV-1"}),"events")
        ev._event.assert_not_called()
        with patch.object(pkg,"event_service",ev,create=True),patch.dict(sys.modules,{"food_order_app.vptutq_events.event_service":ev}):
            self.assertEqual(self.links.destination(u,x),"/su-kien?event=EV-1")
            ev._scope.assert_called_once_with(ev._event.return_value,u)
            ev._scope.side_effect=PermissionError
            with self.assertRaises(PermissionError):self.links.destination(u,x)
            ev._scope.side_effect=None
            edit=self.links.parse_request(self.req("/su-kien",{"event":"EV-1","view":"edit"}),"events")
            self.assertIsNone(self.links.destination(u,edit))
            u.role="Admin";ev._edit_allowed.return_value=True
            self.assertEqual(self.links.destination(u,edit),"/su-kien?view=edit&event=EV-1")
            u.role="Quản trị bếp"
            assigned=self.links.parse_request(self.req("/su-kien",{"event":"EV-1","view":"assigned-meals"}),"events")
            self.assertIsNone(self.links.destination(u,assigned))
            self.f.db.sql.return_value=[(1,)]
            self.assertEqual(self.links.destination(u,assigned),"/su-kien?view=assigned-meals&event=EV-1")
        u.role="User";directory=self.links.parse_request(self.req("/khach-moi"),"directory")
        self.assertIsNone(self.links.destination(u,directory))
        u.role="Admin";self.assertEqual(self.links.destination(u,directory),"/khach-moi")
        u.active=False;self.assertIsNone(self.links.destination(u,directory))


class LeafResume(TestCase):
    def test_exact_scope_and_csrf_no_issuance(self):
        import hmac
        import food_order_app
        digest=lambda v:hashlib.sha256(v.encode()).hexdigest()
        token="C"*43
        req=NS(path="/api/method/food_order_app.api.start_vote",method="GET",scheme="https",
               args=MultiDict({"session":"S1"}),headers={},cookies=MultiDict({"lunch_vote_csrf":token}))
        row=NS(csrf_hash=digest(token))
        require=Mock(return_value=(NS(),row))
        vote=NS(CSRF_COOKIE="lunch_vote_csrf",_digest=digest)
        auth=NS(_cookie=lambda request,name:request.cookies.getlist(name)[0] if len(request.cookies.getlist(name))==1 else None)
        ctx={"frappe":NS(local=NS(request=req),PermissionError=PermissionError),
            "require_profile":require,"production_origin":lambda:ORIGIN,"vote_auth":vote,"hmac":hmac}
        run=fn("verified_web.py","resume_entry",ctx)
        with patch.object(food_order_app,"dashboard_auth",auth,create=True),patch.dict(sys.modules,{"food_order_app.dashboard_auth":auth}):
            self.assertTrue(run("daily","S1"));require.assert_called_with("daily","S1",allow_inactive=False,return_row=True)
            require.reset_mock()
            req.headers={"Sec-Fetch-Site":"cross-site","Sec-Fetch-Mode":"no-cors","Sec-Fetch-Dest":"image"}
            self.assertFalse(run("daily","S1"));require.assert_not_called()
            req.headers={"Sec-Fetch-Site":"cross-site","Sec-Fetch-Mode":"navigate","Sec-Fetch-Dest":"document"}
            self.assertTrue(run("daily","S1"))
            req.headers={}
            self.assertFalse(run("daily","S2"))
            req.args=MultiDict({"session":"S1","zalo_id":APP});self.assertFalse(run("daily","S1"))
            req.args=MultiDict({"session":"S1"});row.csrf_hash="bad";self.assertFalse(run("daily","S1"))
            req.path="/api/method/food_order_app.api.payment_request";req.args=MultiDict()
            req.cookies=MultiDict({"lunch_payment_csrf":token});row.csrf_hash=digest(token)
            self.assertTrue(run("payment"));require.assert_called_with("payment",None,allow_inactive=True,return_row=True)
            require.side_effect=PermissionError;self.assertFalse(run("payment"))

class ConferenceEntry(TestCase):
    def test_only_canonical_existing_scope_after_identity(self):
        from urllib.parse import urlencode,urlsplit,parse_qs
        import food_order_app.conference as cp
        import food_order_app.vptutq_events as ep
        user=NS(name="own",zalo_id=APP,role="User")
        db=NS(get_value=Mock(return_value="Open"),exists=Mock(return_value=True))
        f=NS(db=db)
        links=NS(permissions=Mock(return_value={"read":False}))
        api=NS(DRAFT="Draft")
        ctx={"frappe":f,"eligible":lambda u:bool(u),"capabilities":lambda u:{"office":u.role=="Admin",
             "kitchen":u.role in ("Admin","Quản trị bếp")},"urlencode":urlencode,"urlsplit":urlsplit,"parse_qs":parse_qs,
             "MANAGE_PATH":"/com-hoi-nghi","VOTE_PATH":"/xac-nhan-com-hoi-nghi","MANAGEMENT_VIEWS":("create","service","agency","daily")}
        fn("conference/access.py","target",ctx)
        can=fn("conference/access.py","can_open_target",ctx)
        with patch.object(cp,"api",api,create=True),patch.object(ep,"linked_scope",links,create=True),patch.dict(sys.modules,{
                "food_order_app.conference.api":api,"food_order_app.vptutq_events.linked_scope":links}):
            self.assertTrue(can(user,"/xac-nhan-com-hoi-nghi?conference=C1"))
            db.exists.return_value=False
            self.assertFalse(can(user,"/xac-nhan-com-hoi-nghi?conference=foreign"))
            db.exists.return_value=True;db.get_value.return_value="Draft"
            self.assertFalse(can(user,"/xac-nhan-com-hoi-nghi?conference=C1"))
            links.permissions.return_value={"read":True}
            self.assertTrue(can(user,"/xac-nhan-com-hoi-nghi?conference=C1"))
            self.assertFalse(can(user,"/com-hoi-nghi?view=create"))
            user.role="Quản trị bếp";self.assertTrue(can(user,"/com-hoi-nghi?view=service"))
            self.assertFalse(can(user,"/com-hoi-nghi?view=create"))
            user.role="Admin";self.assertTrue(can(user,"/com-hoi-nghi?view=create"))
            for bad in ("https://evil.example","//evil.example","/xac-nhan-com-hoi-nghi?conference=A&conference=B",
                        "/xac-nhan-com-hoi-nghi?conference=A&next=https://evil","/com-hoi-nghi?view=other"):
                self.assertFalse(can(user,bad))
    def test_exact_top_level_entry_and_csrf_scope(self):
        import hashlib,hmac
        import food_order_app
        import food_order_app.lunch_extensions as lp
        policy=NS(production_origin=lambda:ORIGIN,strict_web_enabled=lambda:True)
        vote=NS(is_vote_oauth_origin=lambda origin:origin==ORIGIN,CSRF_COOKIE="vote_csrf",
                _digest=lambda v:hashlib.sha256(v.encode()).hexdigest())
        token="A"*43
        row=NS(provider="Zalo OAuth callback",lunch_session=None,zalo_user="own",csrf_hash=vote._digest(token))
        vote._current_session_row=Mock(return_value=row)
        req=NS(path="/api/method/food_order_app.api.start_conference_vote",method="GET",scheme="https",
            args=MultiDict({"conference":"C1"}),headers={},cookies=MultiDict({"vote_csrf":token}))
        auth=NS(_cookie=lambda request,name:token)
        ctx={"frappe":NS(local=NS(request=req)),"MANAGE_PATH":"/com-hoi-nghi","VOTE_PATH":"/xac-nhan-com-hoi-nghi",
             "MANAGEMENT_VIEWS":("create","service","agency","daily")}
        fn("conference/access.py","public_entry_origin",ctx)
        valid=fn("conference/access.py","valid_conference_entry",ctx)
        current=fn("conference/access.py","current_conference_entry",ctx)
        with patch.object(lp,"vote_auth",vote,create=True),patch.object(food_order_app,"dashboard_auth",auth,create=True),patch.dict(sys.modules,{
               "food_order_app.release_policy":policy,"food_order_app.lunch_extensions.vote_auth":vote,"food_order_app.dashboard_auth":auth}):
            self.assertTrue(valid(req,"C1",bootstrap=True))
            req.args=MultiDict({"conference":"C1","zalo_id":APP})
            self.assertFalse(valid(req,"C1",bootstrap=True))
            req.args=MultiDict({"conference":"C1"});req.headers={"Sec-Fetch-Site":"cross-site","Sec-Fetch-Mode":"no-cors","Sec-Fetch-Dest":"image"}
            self.assertFalse(valid(req,"C1",bootstrap=True))
            req.headers={"Sec-Fetch-Site":"cross-site","Sec-Fetch-Mode":"navigate","Sec-Fetch-Dest":"document"}
            self.assertTrue(valid(req,"C1",bootstrap=True))
            self.assertTrue(current(NS(name="own")))
            row.lunch_session="daily";self.assertFalse(current(NS(name="own")))
            row.lunch_session=None;self.assertFalse(current(NS(name="other")))
            row.csrf_hash="bad";self.assertFalse(current(NS(name="own")))
