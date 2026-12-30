"""Focused additive OA follower/source contracts. No Frappe server or network."""
import ast
from datetime import datetime
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch

from food_order_app.vptutq_events import domain as d, oa_contract
import food_order_app.vptutq_events as pkg

ROOT=Path(__file__).resolve().parents[1]/"food_order_app"
OA="4572947693969771653"
APP="4604138790644222978"
OTHER="8969911359184683656"
ACCOUNT="4462152339089565647"
APP_CONFIG="1234567890123456"

class Row(dict):
    __getattr__=dict.get
    __setattr__=dict.__setitem__


def module(name,**attrs):
    m=types.ModuleType(name);m.__dict__.update(attrs);return m


def load(path,name):
    s=importlib.util.spec_from_file_location(name,ROOT/path)
    m=importlib.util.module_from_spec(s)
    sys.modules[name]=m
    s.loader.exec_module(m)
    return m


def numeric(v):
    if type(v) is int:v=str(v)
    return v if isinstance(v,str) and v.isascii() and v.isdecimal() and 0<int(v)<=9223372036854775807 and str(int(v))==v else None


def source_fn(path,name,ctx):
    tree=ast.parse((ROOT/path).read_text(encoding="utf-8"))
    fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==name)
    fn.decorator_list=[]
    exec(compile(ast.Module(body=[fn],type_ignores=[]),path,"exec"),ctx)
    return ctx[name]


class Followers(unittest.TestCase):
    def setUp(self):
        self.f=module("frappe",db=Mock(),conf={},local=Row(site="meals.example.com",request=None),flags=Row(in_test=False),
                      session=Row(user="Administrator"),whitelist=lambda **kw:lambda fn:fn,
                      get_roles=Mock(return_value=[]),get_doc=Mock(),set_user=Mock(),enqueue=Mock(),throw=Mock(side_effect=PermissionError),
                      log_error=Mock(),get_all=Mock(return_value=[]),PermissionError=PermissionError,
                      DuplicateEntryError=type("DuplicateEntryError",(Exception,),{}),UniqueValidationError=type("UniqueValidationError",(Exception,),{}))
        now=datetime(2026,12,27,2)
        self.utils=module("frappe.utils",now_datetime=lambda:now,get_system_timezone=lambda:"Asia/Ho_Chi_Minh")
        self.release=module("food_order_app.release_policy",production_origin=lambda:"https://meals.example.com",isolated_demo=lambda:False)
        self.production=module("food_order_app.vptutq_events.production_oa",_public_name=lambda v:isinstance(v,str) and v.endswith(".com"),
                               _numeric_uid=numeric,_safe_string=lambda s,maximum=140:isinstance(s,str) and 0<len(s)<=maximum and s.strip()==s,
                               _read_json=lambda r:r.payload if r.status_code==200 else None,TEST_ENV=("TEST_SCOPE",),
                               approved_settings=Mock(),account_key=lambda s:"a"*64)
        mods=patch.dict(sys.modules,{"frappe":self.f,"frappe.utils":self.utils,self.release.__name__:self.release,self.production.__name__:self.production})
        mods.start();self.addCleanup(mods.stop)
        p=patch.object(pkg,"production_oa",self.production,create=True);p.start();self.addCleanup(p.stop)
        self.provider=load("vptutq_events/follower_provider.py","food_order_app.vptutq_events.follower_provider")
        p=patch.object(pkg,"follower_provider",self.provider,create=True);p.start();self.addCleanup(p.stop)
        self.sync=load("vptutq_events/follower_sync.py","food_order_app.vptutq_events._r66_follower_test_sync")
        self.identity=load("vptutq_events/oa_identity.py","food_order_app.vptutq_events.oa_identity")
        p=patch.object(pkg,"oa_identity",self.identity,create=True);p.start();self.addCleanup(p.stop)
        self.settings=self.provider.Settings("meals.example.com","https://meals.example.com","cfg",APP_CONFIG,ACCOUNT)
        self.production.approved_settings.return_value=self.settings

    def test_official_list_details_and_independent_gate(self):
        p=self.provider
        self.assertEqual(p.parse_list({"total":2,"count":50,"offset":0,"users":[{"user_id":OA},{"user_id":OTHER}]},0),([OA,OTHER],2))
        for bad in ({"total":2,"count":2,"offset":0,"users":[]},{"total":2,"count":50,"offset":1,"users":[]},
                    {"total":1,"count":50,"offset":0,"users":[{"user_id":float(OA)}]}):
            with self.assertRaises(p.Hold):p.parse_list(bad,0)
        result=p.parse_detail({"user_id":OA,"user_id_by_app":APP,"user_is_follower":True,
                               "display_name":"Nguyễn An","shared_info":{"phone":"private"}},OA)
        self.assertEqual(result,{"oa_uid":OA,"app_uid":APP,"display_name":"Nguyễn An"})
        self.assertIsNone(p.parse_detail({"user_id":OA,"user_is_follower":False},OA))
        with self.assertRaises(p.Hold):p.parse_detail({"user_id":OTHER,"user_is_follower":True},OA)
        self.assertIsNone(p.approved_settings())
        self.f.conf.update(vptutq_oa_follower_sync_approved=True,vptutq_oa_follower_sync_transport="zalo-v3",
            vptutq_oa_follower_sync_site=self.settings.site,vptutq_oa_follower_sync_origin=self.settings.origin,
            vptutq_oa_follower_sync_zalo_config="cfg",vptutq_oa_follower_sync_app_id=APP_CONFIG,vptutq_oa_follower_sync_oa_id=ACCOUNT)
        with patch.dict(p.os.environ,{"ZALO_APP_ID":""}):
            self.assertIsNone(p.approved_settings())
        with patch.dict(p.os.environ,{"ZALO_APP_ID":OTHER}):
            self.assertIsNone(p.approved_settings())
        with patch.dict(p.os.environ,{"ZALO_APP_ID":APP_CONFIG}):
            self.assertEqual(p.approved_settings(),self.settings)
            for marker in ("vptutq_qa_site","vptutq_local_acceptance_enabled","vptutq_disposable_test_scope","vptutq_production_staging"):
                self.f.conf[marker]=1;self.assertIsNone(p.approved_settings());self.f.conf.pop(marker)

    def test_fixed_http_rate_error_and_account_binding(self):
        p=self.provider
        class Response:
            status_code=200;headers={}
            def __init__(self,data):self.payload=data
            def __enter__(self):return self
            def __exit__(self,*args):pass
        http=Mock()
        with patch.object(p.requests,"Session",return_value=http),patch.object(p,"_token",return_value="synthetic"),patch.object(p.time,"sleep",lambda _:None):
            provider=p.Provider(self.settings)
            self.assertIs(http.trust_env,False)
            http.get.return_value=Response({"error":0,"data":{"oaid":ACCOUNT,"is_verified":True}})
            provider.verify_account()
            self.assertEqual(http.get.call_args.args[0],p.ACCOUNT_URL);self.assertFalse(http.get.call_args.kwargs["allow_redirects"])
            http.get.return_value=Response({"error":0,"data":{"offset":0,"count":50,"total":1,"users":[{"user_id":OA}]}})
            self.assertEqual(provider.page(0),([OA],1))
            self.assertEqual(http.get.call_args.args[0],p.LIST_URL)
            import json
            self.assertEqual(json.loads(http.get.call_args.kwargs["params"]["data"]),{"offset":0,"count":50,"is_follower":True})
            http.get.return_value=Response({"error":-32})
            before=http.get.call_count
            with self.assertRaisesRegex(p.Hold,"rate_limit"):provider.detail(OA)
            self.assertEqual(http.get.call_count,before+1)
            http.get.return_value=Response({"error":0,"data":{"oa_id":OTHER,"is_verified":True}})
            with self.assertRaisesRegex(p.Hold,"provider_account_mismatch"):provider.verify_account()
            provider.close()

    def test_no_existing_mutation_same_dual_unknown_conflict(self):
        s=self.sync
        self.assertEqual(s.reconciliation({"a":"A","b":"B"},{"a":False,"c":True}),([("b","B")],[],[]))
        for app,matches,want in ((OA,[],"Linked"),(APP,[],"Linked"),(None,[],"Pending"),(APP,[Row(zalo_id=APP)],"Pending")):
            with self.subTest(app=app,matches=matches):
                self.f.get_doc.reset_mock();self.f.db.reset_mock()
                self.f.db.get_value.return_value=None
                self.f.db.sql.side_effect=[matches,[],[(14,)]]
                docs=[]
                def document(values):
                    row=Row(values,name="map-new" if values["doctype"]==s.MAP else "observation-new")
                    row.insert=lambda **kwargs:(docs.append(dict(values)),row)[1]
                    return row
                self.f.get_doc.side_effect=document
                with patch.object(s,"_owns",Mock()):
                    self.assertEqual(s._append(self.settings.scope,{"oa_uid":OA,"app_uid":app,"display_name":"Nguyễn An"},"lock"),want)
                obs=docs[-1];self.assertEqual(obs["sequence"],15);self.assertEqual(obs["oa_uid"],OA);self.assertEqual(obs["app_uid"],app)
                if want=="Linked":
                    self.assertEqual(len(docs),2);native=docs[0]
                    self.assertEqual((native["zalo_id"],native["roles"],native["is_active"],native["oa_follower"]),(app,"User",0,1))
                    self.assertEqual(obs["linked_map"],"map-new");self.assertNotIn("wallet",native)
                else:
                    self.assertEqual(len(docs),1);self.assertIsNone(obs["linked_map"])
                self.f.db.set_value.assert_not_called()
                self.f.db.delete.assert_not_called()

    def test_scan_dedup_partial_no_destructive_sweep(self):
        p=Mock();p.calls=0
        ids=[str(i+1000) for i in range(50)]
        p.page.side_effect=[(ids,51),([ids[0]],51)]
        p.detail.side_effect=lambda uid:{"oa_uid":uid,"app_uid":uid,"display_name":"Người"}
        s=self.sync;counts={k:0 for k in s.COUNT_KEYS}
        with patch.object(s,"_owns",Mock()),patch.object(s,"_already_seen",side_effect=lambda scope,uid:uid!=ids[-1]),patch.object(s,"_append",return_value="Linked") as add,patch.object(s,"_set_status",Mock()):
            with self.assertRaisesRegex(self.provider.Hold,"unstable_listing"):
                s._scan(p,self.settings.scope,"lock","run",counts)
            self.assertEqual(counts["seen_count"],50);self.assertEqual(counts["added_count"],1)
            add.assert_called_once();p.detail.assert_called_once()
        p.page.side_effect=[(ids,100),(ids,100)]
        with patch.object(s,"_owns",Mock()),patch.object(s,"_already_seen",return_value=True),patch.object(s,"_set_status",Mock()):
            with self.assertRaisesRegex(self.provider.Hold,"unstable_listing"):s._scan(p,self.settings.scope,"lock","run",{k:0 for k in s.COUNT_KEYS})

    def test_dual_send_and_inbound_same_actor_legacy_held(self):
        i=self.identity;actor=Row(name="map-new",zalo_id=APP,oa_follower=1)
        binding=Row(name="obs",linked_map=actor.name,app_uid=APP,oa_uid=OA,account_scope=self.settings.scope)
        self.f.db.sql.return_value=[]
        self.f.db.get_value.return_value=actor
        with patch.object(i,"_binding",return_value=[binding]):
            self.assertEqual(i.recipient(actor,require_account=True,settings=self.settings),OA)
            self.assertEqual(i.inbound_actor(actor.name,OA,account="a"*64,oa_id=ACCOUNT),actor)
            self.assertIsNone(i.inbound_actor(actor.name,APP,account="a"*64,oa_id=ACCOUNT))
            self.assertIsNone(i.inbound_actor(actor.name,OA,account="b"*64,oa_id=ACCOUNT))
            require=lambda ok,code:None if ok else (_ for _ in ()).throw(ValueError(code))
            actual=source_fn("vptutq_events/event_notifications.py","_recipient",{"oa_identity":i,"_require":require})
            target=actual(actor)
            wire=Mock(return_value={"error":0,"data":{"user_id":OA,"message_id":"synthetic"}})
            result=oa_contract.InjectedOA(wire,lambda:"synthetic").send(target,{"text":"Nội dung"})
            self.assertEqual(result.state,oa_contract.ACK)
            self.assertEqual(wire.call_args.kwargs["json"]["recipient"],{"user_id":OA})
            self.f.db.sql.return_value=[("conflicting-map",)]
            self.assertIsNone(i.recipient(actor,require_account=True,settings=self.settings))
        self.f.db.sql.return_value=[("linked-dual",)]
        self.assertFalse(i.legacy_allowed(APP));self.assertFalse(i.legacy_allowed(OA))
        http=Mock()
        legacy=source_fn("payment.py","send_zalo_message",{"frappe":self.f,"requests":http})
        self.assertIsNone(legacy(APP,"test"));http.post.assert_not_called()
        self.f.log_error.assert_called_once()
        self.f.db.sql.return_value=[]
        with patch.object(i,"_binding",return_value=[]):
            self.assertEqual(i.recipient(Row(name="old",zalo_id=OTHER,oa_follower=1)),OTHER)

    def test_same_id_binding_requires_exact_oa_account_even_in_legacy(self):
        i=self.identity;actor=Row(name="map-same",zalo_id=OA,oa_follower=1)
        binding=Row(name="obs",linked_map=actor.name,app_uid=OA,oa_uid=OA,account_scope=self.settings.scope)
        self.f.db.get_value.return_value=actor
        self.f.db.sql.return_value=[]
        switched=self.provider.Settings(self.settings.site,self.settings.origin,"cfg2",APP_CONFIG,OTHER)
        with patch.object(i,"_binding",return_value=[binding]):
            self.assertEqual(i.recipient(actor,require_account=True,settings=self.settings),OA)
            self.assertIsNone(i.recipient(actor,require_account=True,settings=switched))
            self.production.approved_settings.return_value=switched
            self.assertIsNone(i.inbound_actor(actor.name,OA,account="a"*64,oa_id=OTHER))
        def lookup(sql,args):
            self.assertNotIn("oa_uid<>app_uid",sql)
            self.assertEqual(args,(OA,OA))
            return [("linked-same",)]
        self.f.db.sql.side_effect=lookup
        self.assertFalse(i.legacy_allowed(OA))
        http=Mock()
        legacy=source_fn("payment.py","send_zalo_message",{"frappe":self.f,"requests":http})
        self.assertIsNone(legacy(OA,"test"));http.post.assert_not_called()
        self.f.db.sql.side_effect=None
        self.f.db.sql.return_value=[]
        self.assertTrue(i.legacy_allowed(OTHER))

    def test_existing_nonfollowers_pending_preserves_active_and_inactive_maps(self):
        s=self.sync
        for old_active in (0,1):
            with self.subTest(old_active=old_active):
                self.f.db.reset_mock();self.f.get_doc.reset_mock()
                old=Row(name="legacy",zalo_id=APP,oa_follower=0,is_active=old_active,roles="Admin",real_name="Original")
                before=dict(old);new=[]
                self.f.db.get_value.return_value=None
                self.f.db.sql.side_effect=[[old],[],[(14,)]]
                self.f.get_doc.side_effect=lambda values:Row(values,name="new-observation",insert=lambda **kw:new.append(dict(values)))
                with patch.object(s,"_owns"):
                    self.assertEqual(s._append(self.settings.scope,{"oa_uid":OA,"app_uid":APP,"display_name":"New display"},"lock"),"Pending")
                self.assertEqual(dict(old),before)
                self.assertEqual(len(new),1)
                self.assertEqual(new[0]["doctype"],s.OBS)
                self.assertEqual(new[0]["hold_reason"],"existing_identity_preserved")
                self.assertIsNone(new[0]["linked_map"])
                self.f.db.set_value.assert_not_called()
                self.f.db.delete.assert_not_called()
                self.f.db.sql.side_effect=None;self.f.db.sql.return_value=[]
                self.assertTrue(self.identity.legacy_allowed(APP))

    def test_legacy_numeric_equality_verified_once_no_old_changes(self):
        s=self.sync
        old=Row(name="legacy",zalo_id=OA,oa_follower=1,is_active=1,roles="Admin",real_name="Original")
        before=dict(old);observations={}
        def sql(statement,args=None,**kw):
            if "FROM `tabZalo User Map`" in statement:return [old]
            if "MAX(`sequence`)" in statement:return [(14+len(observations),)]
            return []
        self.f.db.sql.side_effect=sql
        self.f.db.exists.side_effect=lambda dt,filters:filters["observation_key"] in observations
        self.f.db.get_value.side_effect=lambda dt,filters,*a,**kw: "observation-old" if filters["observation_key"] in observations else None
        def document(values):
            self.assertEqual(values["doctype"],s.OBS)
            row=Row(values,name="observation-old")
            row.insert=lambda **kw:observations.setdefault(values["observation_key"],dict(values))
            return row
        self.f.get_doc.side_effect=document
        provider=Mock();provider.calls=3
        provider.page.return_value=([OA],1)
        provider.detail.return_value={"oa_uid":OA,"app_uid":OA,"display_name":"Provider display"}
        with patch.object(s,"_owns"),patch.object(s,"_set_status"):
            for run in ("first","repeat"):
                counts={k:0 for k in s.COUNT_KEYS}
                s._scan(provider,self.settings.scope,"lock",run,counts)
                self.assertEqual(counts["existing_count"],1)
                self.assertEqual(counts["added_count"],0)
                self.assertEqual(counts["pending_count"],0)
            provider.detail.assert_called_once_with(OA)
        obs=next(iter(observations.values()))
        self.assertEqual(obs["state"],"Historical")
        self.assertEqual(obs["hold_reason"],"legacy_identity_confirmed")
        self.assertIsNone(obs["linked_map"])
        self.assertEqual(dict(old),before)
        self.assertTrue(self.identity.legacy_allowed(OA))
        self.f.db.set_value.assert_not_called();self.f.db.delete.assert_not_called()

    def test_legacy_numeric_collision_distinct_missing_and_unproved(self):
        s=self.sync
        old=Row(name="legacy",zalo_id=OA,oa_follower=1,is_active=1,roles="Admin")
        other=Row(name="second",zalo_id=APP,oa_follower=1,is_active=0,roles="User")
        before=(dict(old),dict(other))
        for app in (APP,None):
            with self.subTest(app=app):
                new=[]
                self.f.db.get_value.return_value=None
                self.f.db.sql.side_effect=[[old,other] if app else [old],[],[(14,)]]
                self.f.get_doc.side_effect=lambda values:Row(values,name="new-observation",insert=lambda **kw:new.append(dict(values)))
                with patch.object(s,"_owns"):
                    result=s._append(self.settings.scope,{"oa_uid":OA,"app_uid":app,"display_name":"New display"},"lock")
                self.assertEqual(result,"Pending")
                self.assertEqual(len(new),1)
                self.assertEqual(new[0]["doctype"],s.OBS)
                self.assertEqual(new[0]["hold_reason"],"legacy_identity_conflict")
                self.assertIsNone(new[0]["linked_map"])
                self.assertEqual((dict(old),dict(other)),before)
        self.f.db.set_value.assert_not_called();self.f.db.delete.assert_not_called()
        provider=Mock();provider.calls=2;provider.page.return_value=([OA],1)
        provider.detail.side_effect=self.provider.Hold("rate_limit")
        self.f.db.exists.return_value=False
        counts={k:0 for k in s.COUNT_KEYS}
        with patch.object(s,"_owns"),patch.object(s,"_append") as append,patch.object(s,"_set_status"):
            with self.assertRaisesRegex(self.provider.Hold,"rate_limit"):
                s._scan(provider,self.settings.scope,"lock","run",counts)
            append.assert_not_called()
        self.assertEqual(counts["page_count"],1);self.assertEqual(counts["existing_count"],0)

    def test_business_desk_and_nightly_separate_and_audit(self):
        s=self.sync
        with patch.object(s,"_queue",return_value={"status":"Queued"}) as q:
            with patch.object(s,"_business_admin",return_value=False):
                with self.assertRaises(PermissionError):s.queue_business(Row(name="ordinary"))
            with patch.object(s,"_business_admin",return_value=True):
                s.queue_business(Row(name="office"))
                q.assert_called_with("Business",business="office")
            self.f.local.request=Row(method="POST",args={});self.f.session.user="Desk-user"
            self.f.get_roles.return_value=["Lunch Management"]
            with self.assertRaises(PermissionError):s.desk_sync()
            self.f.get_roles.return_value=["System Manager"]
            s.desk_sync();q.assert_called_with("System Manager",desk="Desk-user")
            self.f.local.request=None;self.f.session.user="Administrator";s.nightly_sync();q.assert_called_with("Nightly")
        safe=s._summary(Row(status="Held",trigger="Nightly",reason="provider_off",requested_at="2026-12-27"))
        self.assertEqual(safe["reason"],"provider_off");self.assertNotIn("oa_uid",safe)

    def test_provider_off_worker_logs_only_no_provider_or_native_map(self):
        s=self.sync
        row=Row(name="run",status="Queued",trigger="Nightly")
        self.f.get_doc.return_value=row
        self.f.db.sql.side_effect=[[],[(1,)],[]]
        with patch.object(s,"_run_authorized",return_value=True),patch.object(s,"_lock_key",return_value="own-lock"),patch.object(s,"_owns"),patch.object(s,"_set_status") as logs,patch.object(self.provider,"approved_settings",return_value=None),patch.object(self.provider,"Provider") as create:
            s.run_sync("run")
        self.assertEqual([x.args[2] for x in logs.call_args_list],["Running","Held"])
        self.assertEqual(logs.call_args.args[3],"provider_off")
        create.assert_not_called();self.f.db.delete.assert_not_called()
        self.f.get_doc.assert_called_once()

    def test_manual_slot_deduplicates_without_creating_job_or_provider(self):
        s=self.sync
        self.f.db.get_value.return_value="previous-run"
        self.f.get_doc.return_value=Row(name="previous-run",status="Running",trigger="Business",requested_at="2026-12-27")
        self.assertEqual(s._queue("System Manager",desk="Administrator")["status"],"Running")
        self.f.enqueue.assert_not_called()
        self.assertEqual(self.f.get_doc.call_args.args,(s.RUN,"previous-run"))

    def test_schema_ui_scheduler_and_public_boundary(self):
        import json
        obs=json.loads((ROOT/"food_order_app/doctype/vptutq_oa_follower/vptutq_oa_follower.json").read_text(encoding="utf-8"))
        fields={f["fieldname"]:f for f in obs["fields"]}
        self.assertEqual(fields["observation_key"]["unique"],1);self.assertEqual(fields["sequence"]["unique"],1)
        self.assertEqual(fields["oa_uid"]["hidden"],1)
        self.assertIn("Historical",fields["state"]["options"].splitlines())
        self.assertIn("legacy_identity_conflict",fields["hold_reason"]["options"].splitlines())
        text=(ROOT/"vptutq_events/api.py").read_text(encoding="utf-8")
        self.assertIn("ORDER BY append_block,CASE WHEN append_block=0 THEN full_name ELSE '' END",text)
        self.assertIn("o.linked_map=u.name AND o.state='Linked'",text)
        self.assertIn("s.state='Pending'",text)
        self.assertIn("s.hold_reason='legacy_identity_conflict' OR NOT EXISTS",text)
        self.assertIn("identity.read_user(admin_only=True)",text)
        self.assertIn("checked_keys(body,set())",text)
        hook=(ROOT/"hooks.py").read_text(encoding="utf-8")
        self.assertIn('"0 2 * * *": ["food_order_app.vptutq_events.follower_sync.nightly_sync"]',hook)
        public=(ROOT/"public_gateway.py").read_text(encoding="utf-8")
        self.assertIn("'food_order_app.vptutq_events.api.sync_followers'",public)
        self.assertNotIn("'food_order_app.vptutq_events.follower_sync.desk_sync'",public)
        self.assertNotIn("'food_order_app.vptutq_events.follower_sync.run_sync'",public)
        shell=(ROOT/"templates/includes/vptutq_events_shell.html").read_text(encoding="utf-8")
        for asset,version in (("vptutq_events_base.js",8),("vptutq_events_meals.js",7),("vptutq_events_admin.js",8)):
            self.assertIn(asset+"?v="+str(version),shell)
            for earlier in range(2,version):
                self.assertNotIn(asset+"?v="+str(earlier),shell)
