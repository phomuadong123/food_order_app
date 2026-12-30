"""Synthetic SQL/authorization tests. SQLite adapts binary/null-safe syntax;
native MariaDB precision and Frappe auth/migration require separate QA."""
import ast
from datetime import datetime,timedelta
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import types
import unittest
from unittest.mock import Mock,patch
from test_r78_organization_catalog import load_catalog

ROOT=Path(__file__).resolve().parents[1]/"food_order_app"
NOW=datetime(2026,12,29,10)
APP="1001"
OA="2001"
SCOPE="scope"
class Row(dict):
    __getattr__=dict.get
    __setattr__=dict.__setitem__


def mod(name,**attrs):
    m=types.ModuleType(name);m.__dict__.update(attrs);return m


def fn(path,name,ctx):
    t=ast.parse((ROOT/path).read_text(encoding="utf8"))
    node=next(n for n in t.body if isinstance(n,ast.FunctionDef) and n.name==name)
    node.decorator_list=[]
    from food_order_app import person_names
    ctx.setdefault("person_names",person_names)
    exec(compile(ast.Module(body=[node],type_ignores=[]),path,"exec"),ctx)
    return ctx[name]


class SQL:
    def __init__(self):
        self.conn=sqlite3.connect(":memory:")
        self.conn.row_factory=sqlite3.Row
        self.conn.create_function("REGEXP",2,lambda pattern,value:bool(value and re.search(pattern,value)))
        self.conn.create_function("CHAR_LENGTH",1,lambda value:len(value or ""))
        self.conn.create_function("CONCAT",2,lambda a,b:str(a)+str(b))
        self.conn.executescript("""
            CREATE TABLE `tabZalo User Map`(name TEXT,zalo_id TEXT,oa_follower INT,is_active INT,roles TEXT,
              real_name TEXT,full_name TEXT,official_name TEXT,department TEXT);
            CREATE TABLE `tabVPTUTQ OA Follower`(name TEXT,account_scope TEXT,oa_uid TEXT,app_uid TEXT,state TEXT,
              hold_reason TEXT,linked_map TEXT,observed_at TEXT,sequence INT,display_name TEXT);
            CREATE TABLE `tabVPTUTQ OA Membership Proof`(name TEXT,observation TEXT,account_scope TEXT,
              oa_uid TEXT,app_uid TEXT,membership_state TEXT,checked_at TEXT);
            CREATE TABLE `tabVPTUTQ Guest Profile`(name TEXT,zalo_user TEXT,position TEXT,organization TEXT,department TEXT,unit TEXT,agency_ref TEXT,unit_ref TEXT,department_ref TEXT,job_title_ref TEXT);
            CREATE TABLE `tabConference Agency`(name TEXT,agency_name TEXT);
            CREATE TABLE `tabVPTUTQ Job Title`(name TEXT,position_name TEXT);
            CREATE TABLE `tabVPTUTQ Group Member`(zalo_user TEXT,guest_group TEXT);
            CREATE TABLE `tabVPTUTQ Guest Group`(name TEXT,archived INT,creator_zalo TEXT,visibility TEXT);
        """)
    def sql(self,query,params=(),as_dict=False,**kw):
        # Only this isolated test uses SQLite adaptation. It never claims
        # native SQL mode parity or MariaDB execution.
        query=re.sub(r"\bBINARY\s+","",query)
        query=query.replace("<=>"," IS ")
        # Native MariaDB binds a tuple for IN %s; isolated SQLite needs
        # explicit placeholders while retaining all parameter values.
        flat=[]
        for value in params:
            if isinstance(value,tuple):
                assert value;query=query.replace("%s","("+",".join("?" for _ in value)+")",1);flat.extend(value)
            else:query=query.replace("%s","?",1);flat.append(value)
        cur=self.conn.execute(query,tuple(flat))
        return [Row(dict(r)) if as_dict else tuple(r) for r in cur.fetchall()]


class Membership(unittest.TestCase):
    def setUp(self):
        self.db=SQL()
        self.f=mod("frappe",db=self.db,conf={},local=Row(site="meals.example.com",request=None),
                   flags=Row(),session=Row(user="Administrator"),get_doc=Mock())
        self.conf=self.f.conf
        self.conf.update(vptutq_oa_secure_enabled=True,vptutq_oa_site="meals.example.com",
                         vptutq_oa_origin="https://meals.example.com",vptutq_oa_app_id=APP,vptutq_oa_id=OA,
                         vptutq_oa_follower_sync_site="meals.example.com",vptutq_oa_follower_sync_origin="https://meals.example.com",
                         vptutq_oa_follower_sync_app_id=APP,vptutq_oa_follower_sync_oa_id=OA)
        domain=mod("food_order_app.vptutq_events.domain",digest=lambda value:hashlib.sha256(json.dumps(value).encode()).hexdigest())
        self.mods={
            "frappe":self.f,
            "frappe.utils":mod("frappe.utils",now_datetime=lambda:NOW),
            "food_order_app":mod("food_order_app"),
            "food_order_app.release_policy":mod("food_order_app.release_policy",production_origin=lambda:"https://meals.example.com"),
            "food_order_app.vptutq_events":mod("food_order_app.vptutq_events"),
            domain.__name__:domain,
        }
        self.p=patch.dict(sys.modules,self.mods);self.p.start();self.addCleanup(self.p.stop)
        env=patch.dict(os.environ,ZALO_APP_ID=APP);env.start();self.addCleanup(env.stop)
        nm="food_order_app.vptutq_events.follower_membership"
        sp=importlib.util.spec_from_file_location(nm,ROOT/"vptutq_events/follower_membership.py")
        self.m=importlib.util.module_from_spec(sp);sys.modules[nm]=self.m;sp.loader.exec_module(self.m)
        sys.modules["food_order_app.vptutq_events"].follower_membership=self.m
        self.scope=self.m.account_scope()
        self.assertIsNotNone(self.scope)
        self.addCleanup(self.db.conn.close)
    def user(self,name="map1",app="123",flag=0,active=0,role="User"):
        self.db.conn.execute("INSERT INTO `tabZalo User Map` VALUES(?,?,?,?,?,?,?,?,?)",
                             (name,app,flag,active,role,name,name,"",""))
        return Row(name=name,zalo_id=app,oa_follower=flag,is_active=active,roles=role)
    def observation(self,name="obs1",app="123",oa="456",state="Pending",reason="existing_identity_preserved",
                    linked="",time=NOW,scope=None,seq=1):
        self.db.conn.execute("INSERT INTO `tabVPTUTQ OA Follower` VALUES(?,?,?,?,?,?,?,?,?,?)",
                            (name,scope or self.scope,oa,app,state,reason,linked,time,seq,name))
    def proof(self,name="proof1",obs="obs1",app="123",oa="456",state="Following",time=NOW,scope=None):
        self.db.conn.execute("INSERT INTO `tabVPTUTQ OA Membership Proof` VALUES(?,?,?,?,?,?,?)",
                            (name,obs,scope or self.scope,oa,app,state,time))
    def test_current_unique_pending_native_flag0(self):
        user=self.user();self.observation()
        self.assertTrue(self.m.follows(user))
        self.assertEqual(user.oa_follower,0)
        self.assertFalse(self.m.follows(Row(name="wrong",zalo_id="123",oa_follower=1)))
    def test_legacy_native_and_nonfollower(self):
        self.assertTrue(self.m.follows(self.user("legacy","111",flag=1)))
        self.assertFalse(self.m.follows(self.user("other","222")))
        self.conf["vptutq_oa_secure_enabled"]=False
        self.assertTrue(self.m.follows(Row(name="legacy",zalo_id="111",oa_follower=1)))
    def test_stale_future_invalid_scope(self):
        a=self.user();self.observation(time=NOW-timedelta(hours=48,seconds=1))
        self.assertFalse(self.m.follows(a))
        self.proof(time=NOW+timedelta(seconds=1));self.assertFalse(self.m.follows(a))
        self.db.conn.execute("DELETE FROM `tabVPTUTQ OA Membership Proof`")
        self.proof();self.assertTrue(self.m.follows(a))
        self.conf["vptutq_oa_follower_sync_oa_id"]="999"
        self.assertIsNone(self.m.account_scope());self.assertFalse(self.m.follows(a))
    def test_explicit_negative_unverified_latest_positive(self):
        a=self.user(flag=1);self.observation(state="Linked",reason="",linked=a.name,time=NOW-timedelta(days=3))
        self.proof("first",time=NOW-timedelta(hours=2));self.assertTrue(self.m.follows(a))
        self.proof("neg",state="Not following",time=NOW-timedelta(hours=1));self.assertFalse(self.m.follows(a))
        self.proof("unknown",state="Unverified",time=NOW-timedelta(minutes=15));self.assertFalse(self.m.follows(a))
        self.proof("restored");self.assertTrue(self.m.follows(a))
    def test_same_time_conflicting_proof_holds(self):
        a=self.user();self.observation()
        self.proof("a",state="Not following")
        self.proof("z",state="Following")
        self.assertFalse(self.m.follows(a))
    def test_latest_mismatch_no_fallback(self):
        a=self.user();self.observation()
        self.proof("one",time=NOW-timedelta(minutes=3))
        self.proof("two",app="999")
        self.assertFalse(self.m.follows(a))
    def test_all_state_alias_collision_holds(self):
        a=self.user();self.observation()
        self.observation("obs2",app="789",oa="456",state="Pending",reason="app_identity_missing",seq=2)
        self.assertFalse(self.m.follows(a))
    def test_native_map_collision_holds(self):
        a=self.user();self.user("other","456");self.observation()
        self.assertFalse(self.m.follows(a))
    def test_historical_and_untrusted_pending(self):
        a=self.user(flag=1);self.observation(app="123",oa="123",state="Historical",reason="legacy_identity_confirmed")
        self.assertTrue(self.m.follows(a))
        b=self.user("map2","124");self.observation("obs2","124","457",state="Pending",reason="legacy_identity_conflict",seq=2)
        self.assertFalse(self.m.follows(b))
    def test_roles_daily_separation(self):
        access=mod("food_order_app.conference.access");ctx={"MANAGER_ROLES":{"Admin","Quản trị bếp"}}
        fn("conference/access.py","eligible",ctx);fn("conference/access.py","role",ctx)
        access.eligible=ctx["eligible"];access.role=ctx["role"]
        conference=mod("food_order_app.conference",access=access);sys.modules[conference.__name__]=conference
        a=self.user(role="Admin");self.observation()
        dctx={"access":access,"ROLES":{"User":"Người dùng","Admin":"Quản trị","Quản trị bếp":"Quản trị bếp"},
              "MANAGERS":{"Admin","Quản trị bếp"},"lunch_extensions_enabled":lambda:True}
        fn("dashboard.py","_business_role",dctx);caps=fn("dashboard.py","_capabilities",dctx)
        self.assertEqual(caps(a),dict(can_daily=False,can_payment=False,can_manage=True,can_office=True,can_stats=False,can_invites=True))
        a.roles="Quản trị bếp";self.assertTrue(caps(a)["can_manage"]);self.assertFalse(caps(a)["can_office"])
        a.roles="User";self.assertFalse(caps(a)["can_manage"]);self.assertTrue(caps(a)["can_invites"])
        a.roles="Admin";a.is_active=1;self.assertTrue(caps(a)["can_stats"]);self.assertTrue(caps(a)["can_payment"])
        no=self.user("map2","789",role="Admin");self.assertFalse(caps(no)["can_invites"])
    def test_directory_count_pages_exact_pending_and_group(self):
        self.user("legacy","101",flag=1)
        self.user("mapped","123");self.observation()
        self.user("stale","124");self.observation("old","124","457",time=NOW-timedelta(days=3),seq=2)
        self.user("foreign","125");self.observation("wrong","125","458",scope="other",seq=3)
        self.user("nonfollow","126")
        source=ast.parse((ROOT/"vptutq_events/api.py").read_text(encoding="utf8"))
        ctx={"membership":self.m,"frappe":self.f,"org":load_catalog(self.f),"identity":Row(read_user=lambda **kw:Row(name="admin")),
            "d":Row(pagination=lambda page,size:(page,size,0),like_term=lambda x:"%"+x+"%",MAX_SELECTION=100),
            "checked":lambda f,*args:f(*args),"fail":lambda x:(_ for _ in ()).throw(ValueError(x))}
        for n in source.body:
            if isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name) and n.targets[0].id in (
              "_DIRECTORY_COLUMNS","_DIRECTORY_JOIN","_DIRECTORY_FILTER","_FOLLOWER"):
                exec(compile(ast.Module(body=[n],type_ignores=[]),"api-constant","exec"),ctx)
        def page(sql,params,page,size):
            total=self.db.sql("SELECT COUNT(*) FROM ("+sql+") t",params)[0][0]
            rows=self.db.sql(sql+" LIMIT %s OFFSET %s",(*params,size,(page-1)*size),as_dict=True)
            return rows,{"total":total,"page":page,"page_size":size}
        ctx["sql_page"]=page
        for name in ("_directory_columns","_directory_observation_join","_public_person","_people","directory","group_selection"):
            fn("vptutq_events/api.py",name,ctx)
        # Exact current mapped row replaces its Pending placeholder; no
        # duplicate user or technical provider UID in the output.
        p1=ctx["directory"]("",1,2);p2=ctx["directory"]("",2,2)
        self.assertEqual(p1["total"],4);self.assertEqual(p2["total"],4)
        self.assertEqual([x["id"] for x in p1["items"]],["legacy","mapped"])
        self.assertEqual([x["available"] for x in p1["items"]],[True,True])
        self.assertTrue(all(not x["available"] for x in p2["items"]))
        self.assertEqual(set(ctx["_people"](("mapped","stale","foreign","nonfollow"),require_all=False)),{"mapped"})
        self.db.conn.execute("INSERT INTO `tabVPTUTQ Guest Group` VALUES('grp',0,'admin','Private')")
        for name in ("mapped","stale","foreign","legacy"):
            self.db.conn.execute("INSERT INTO `tabVPTUTQ Group Member` VALUES(?,?)",(name,"grp"))
        ctx["_group_row"]=lambda *args:Row(name="grp",revision=1)
        self.assertEqual(ctx["group_selection"]("grp")["available_members"],["legacy","mapped"])
    def test_conference_principal_does_not_enable_daily(self):
        a=self.user();self.observation()
        access=mod("food_order_app.conference.access",profile=lambda name:a if name==a.name else None)
        ctx={"MANAGER_ROLES":{"Admin","Quản trị bếp"}}
        access.eligible=fn("conference/access.py","eligible",ctx)
        conf=mod("food_order_app.conference",access=access);sys.modules[conf.__name__]=conf
        row=Row(name="auth",zalo_user=a.name,status="Authenticated",vote_expires_at=NOW+timedelta(hours=1),
                lunch_session="lunch",provider="Zalo OAuth callback",is_active=0,oa_follower=0)
        vctx={"_current_session_row":lambda:row,"now_datetime":lambda:NOW,
              "VotePrincipal":lambda *args:args,"_clear_cookies":lambda:None,"frappe":self.f}
        principal=fn("lunch_extensions/vote_auth.py","get_current_vote_principal",vctx)
        self.assertIsNone(principal());self.assertIsNotNone(principal(conference=True))
        row.status="Revoked";self.assertIsNone(principal(conference=True))
        row.status="Authenticated";row.vote_expires_at=NOW;self.assertIsNone(principal(conference=True))
        row.vote_expires_at=NOW+timedelta(hours=1);row.zalo_user="other";self.assertIsNone(principal(conference=True))
    def test_malformed_case_and_trailing_space_membership_hold(self):
        variants=(
            ("pending","existing_identity_preserved",""),
            ("Pending ","existing_identity_preserved",""),
            ("Pending","existing_identity_preserved ",""),
            ("Pending","Existing_identity_preserved",""),
            ("Pending","existing_identity_preserved"," "),
            ("Linked"," ","map5"))
        for i,(state,reason,linked) in enumerate(variants):
            name="map"+str(i);app=str(800+i);oa=str(900+i)
            u=self.user(name,app,flag=1)
            self.observation("bad"+str(i),app,oa,state,reason,linked,seq=i+1)
            self.assertFalse(self.m.follows(u),(state,reason,linked))
        u=self.user("good","999");self.observation("good-obs","999","1000",seq=10)
        self.assertTrue(self.m.follows(u))
        self.proof("incorrect-state",obs="good-obs",app="999",oa="1000",state="Following ")
        self.assertFalse(self.m.follows(u))
        self.db.conn.execute("DELETE FROM `tabVPTUTQ OA Membership Proof`")
        self.proof("incorrect-case",obs="good-obs",app="999",oa="1000",state="following")
        self.assertFalse(self.m.follows(u))
    def test_candidate_age_and_bound(self):
        self.user();self.observation(time=NOW-timedelta(hours=2))
        self.assertEqual([r.name for r in self.m.candidates(self.scope,1)],["obs1"])
        self.proof(time=NOW-timedelta(minutes=5))
        self.assertEqual(self.m.candidates(self.scope,1),[])
        self.assertEqual(self.m.candidates("foreign",1),[])
        self.assertEqual(self.m.candidates(self.scope,252),[])
    def test_government_candidates_positive_set_filters_before_limit(self):
        self.user();self.observation(time=NOW-timedelta(hours=3))
        self.user("map2","789");self.observation("obs2",app="789",oa="987",seq=2,time=NOW-timedelta(hours=2))
        self.assertEqual([r.name for r in self.m.candidates(self.scope,1)],["obs1"])
        self.assertEqual([r.name for r in self.m.candidates(self.scope,1,positive_uids=("987",))],["obs2"])
        self.assertEqual(self.m.candidates(self.scope,1,positive_uids=()),[])
        self.assertEqual(self.m.candidates(self.scope,1,positive_uids=("456","456")),[])
        self.assertEqual(self.m.candidates(self.scope,1,positive_uids=("invalid",)),[])
        self.assertEqual(self.m.candidates(self.scope,1,positive_uids=tuple(str(x+10000) for x in range(10001))),[])
    def test_proof_append_never_foreign_uid_or_false_unfollow(self):
        self.user();self.observation()
        self.db.exists=Mock(return_value=False)
        insert=Mock()
        self.f.get_doc.side_effect=lambda values:Row(insert=insert,values=values)
        o=Row(name="obs1",oa_uid="456",app_uid="123")
        for app,is_follower,state in (("123",False,"Not following"),("999",False,"Unverified"),(None,False,"Unverified"),
            ("123",True,"Following"),("999",True,"Unverified"),(None,True,"Unverified")):
            self.assertTrue(self.m.append_proof(self.scope,"run",o,dict(oa_uid="456",app_uid=app,is_follower=is_follower)))
            values=self.f.get_doc.call_args.args[0]
            self.assertEqual(values["membership_state"],state);self.assertEqual(values["app_uid"],"123")
            self.assertNotIn("999",values.values())
        self.f.local.request=object()
        self.assertFalse(self.m.append_proof(self.scope,"run",o,dict(oa_uid="456",app_uid="123",is_follower=True)))
    def test_recheck_shared_budget(self):
        remote=Row(MAX_REQUESTS=250,Hold=ValueError)
        m=Mock();m.secure.return_value=True;m.account_scope.return_value=self.scope
        m.candidates.return_value=[Row(oa_uid="456"),Row(oa_uid="457")]
        m.append_proof.return_value=True
        provider=Mock(calls=249);provider.membership.return_value={"oa_uid":"456","app_uid":"123","is_follower":True}
        ctx={"remote":remote,"membership":m,"_owns":Mock(),"_set_status":Mock()}
        run=fn("vptutq_events/follower_sync.py","_recheck_membership",ctx)
        with self.assertRaisesRegex(ValueError,"scan_budget"):
            run(provider,self.scope,"lock","run",{})
        provider.membership.assert_called_once_with("456")
        m.candidates.assert_called_once_with(self.scope,2)

if __name__=="__main__":
    unittest.main()
