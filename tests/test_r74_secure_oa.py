"""R74 credential/transport checks: mocked Frappe, no live network or secrets."""
import ast
import copy
from datetime import datetime,timedelta
from pathlib import Path
from types import SimpleNamespace as NS
import json
import os
import sys
import types
import unittest
from unittest.mock import Mock,patch
from food_order_app import secure_oa as oa

ROOT=Path(__file__).resolve().parents[1]
NOW=datetime(2026,12,28,10)
ORIGIN="https://food.example.org"
APP="990000000000000001"
OA="990000000000000002"
NAME="VPTUTQ-OA"
PROXY="http://192.168.123.6:3128"
OLD_A,OLD_R,SECRET="fake-access-old","fake-refresh-old","fake-app-secret"
NEW_A,NEW_R="fake-access-new","fake-refresh-new"


class DB:
    def __init__(self,row):
        self.row=copy.deepcopy(row)
        self.saved=copy.deepcopy(row)
        self.calls=[]
        self.commits=0
    def get_value(self,doctype,name,fields,as_dict=False,for_update=False):
        self.calls.append((doctype,name,for_update))
        if doctype!=oa.DOCTYPE:raise AssertionError("plaintext or unexpected table")
        return copy.deepcopy(self.row)
    def set_value(self,doctype,name,values,update_modified=True):
        if doctype!=oa.DOCTYPE or self.row is None:raise AssertionError("unexpected write")
        self.row.update(values)
    def commit(self):
        self.saved=copy.deepcopy(self.row);self.commits+=1
    def rollback(self,*args,**kw):
        self.row=copy.deepcopy(self.saved)
    def exists(self,doctype,name):return bool(self.row)


def row():
    return dict(name=NAME,credential_key=NAME,site_name="food.example.org",origin=ORIGIN,
                app_id=APP,oa_id=OA,generation=1,state="Ready",account_verified_at=NOW-timedelta(hours=24),
                access_expires_at=NOW+timedelta(minutes=30),refresh_expires_at=NOW+timedelta(days=60),
                claim_id=None,last_result="account_verified")


class Credential(unittest.TestCase):
    def setUp(self):
        self.conf={"vptutq_public_service_guard":True,"vptutq_oa_secure_enabled":True,
          "vptutq_oa_credential_name":NAME,"vptutq_oa_site":"food.example.org","vptutq_oa_origin":ORIGIN,
          "vptutq_oa_app_id":APP,"vptutq_oa_id":OA,"vptutq_oa_connect_proxy":PROXY,
          "vptutq_oa_refresh_approved":True,"encryption_key":"synthetic-key"}
        self.db=DB(row())
        self.f=NS(conf=self.conf,flags=NS(in_test=False),local=NS(site="food.example.org",request=None),
                  db=self.db,session=NS(user="Administrator"),get_roles=Mock(return_value=["System Manager"]))
        self.release=types.ModuleType("food_order_app.release_policy")
        self.release.production_origin=lambda:ORIGIN
        self.secrets=dict(zip(oa.SECRETS,(OLD_A,OLD_R,SECRET)))
        self.patches=[patch.dict(sys.modules,{"frappe":self.f,"food_order_app.release_policy":self.release}),
                      patch.dict(os.environ,{"ZALO_APP_ID":APP},clear=True),
                      patch.object(oa,"_now",return_value=NOW),patch.object(oa,"_dt",side_effect=lambda v:v),
                      patch.object(oa,"_password",side_effect=lambda n,k:self.secrets.get(k)),
                      patch.object(oa,"_store_pair",side_effect=self.store)]
        for p in self.patches:p.start();self.addCleanup(p.stop)
    def store(self,n,a,r,s=None):
        self.assertEqual(n,NAME)
        self.secrets.update(oa_access_token=a,oa_refresh_token=r)
        if s is not None:self.secrets["oa_app_secret"]=s
    def settings(self):
        return NS(config_name=NAME,site="food.example.org",origin=ORIGIN,app_id=APP,oa_id=OA)
    def test_required_and_fail_closed(self):
        self.assertFalse(oa.required({}))
        self.assertTrue(oa.required({"vptutq_public_service_guard":True}))
        self.assertTrue(oa.required({"vptutq_public_service_guard":"false"}))
        self.assertEqual(oa.scope(self.f).name,NAME)
        for key,value in [("vptutq_oa_secure_enabled",False),("vptutq_oa_site","other"),
                          ("vptutq_oa_origin","https://other.example.org"),("vptutq_oa_app_id","42"),
                          ("vptutq_oa_id","wrong"),("vptutq_oa_connect_proxy","http://evil.org:3128"),
                          ("vptutq_demo",1)]:
            old=self.conf.get(key);self.conf[key]=value
            self.assertIsNone(oa.scope(self.f));self.assertIsNone(oa.access_token(self.f,self.settings()))
            if old is None:self.conf.pop(key)
            else:self.conf[key]=old
        self.f.local.request=object()
        self.assertIsNone(oa.scope(self.f));self.assertIsNone(oa.access_token(self.f,self.settings()))
        self.assertFalse(self.db.calls)
    def test_private_proxy_exact(self):
        self.assertEqual(oa._proxy(PROXY),PROXY)
        for value in ("http://localhost:3128","http://127.0.0.1:3128","http://8.8.8.8:3128",
            PROXY+"/",PROXY+"?a=1",PROXY+"#x","http://user:p@192.168.123.6:3128",
            "http://192.168.123.6:8080","https://192.168.123.6:3128","http://[::1]:3128"):
            self.assertIsNone(oa._proxy(value),value)
        s=NS(trust_env=True)
        self.assertTrue(oa.configure_session(self.f,s,self.settings()))
        self.assertFalse(s.trust_env);self.assertEqual(s.proxies,{"https":PROXY})
        self.assertFalse(oa.configure_session(self.f,s,NS(**{**vars(self.settings()),"oa_id":"3"})))
    def test_only_exact_encrypted_ready_generation(self):
        self.assertEqual(oa.access_token(self.f,self.settings()),OLD_A)
        for mutate in ({"state":"Refreshing"},{"state":"Held"},{"state":"Verifying"},{"oa_id":"3"},
                       {"account_verified_at":None},{"access_expires_at":NOW+timedelta(seconds=30)}):
            self.db.row=row()|mutate
            self.assertIsNone(oa.access_token(self.f,self.settings()))
        self.assertTrue(all(c[0]==oa.DOCTYPE for c in self.db.calls))
    def test_refresh_claim_committed_before_single_post_and_pair_before_get(self):
        calls=[]
        def wire(f,s,method,url,**kw):
            calls.append((method,url))
            self.assertEqual((method,url),("POST",oa.REFRESH_URL))
            self.assertEqual(self.db.saved["state"],"Refreshing")
            self.assertEqual(self.db.saved["generation"],1)
            self.assertEqual(oa.scheduled_refresh()["state"],"held")  # second concurrent job cannot POST
            return dict(access_token=NEW_A,refresh_token=NEW_R,expires_in="90000")
        def verify(*args):
            self.assertEqual(self.db.saved["generation"],2)
            self.assertEqual(self.db.saved["state"],"Verifying")
            self.assertEqual(self.secrets["oa_refresh_token"],NEW_R)
            return True
        with patch.object(oa,"_wire",side_effect=wire),patch.object(oa,"verify_account",side_effect=verify):
            self.assertEqual(oa.scheduled_refresh()["state"],"ready")
            self.assertEqual(oa.scheduled_refresh()["state"],"not_due")
        self.assertEqual(len(calls),1);self.assertEqual(self.db.saved["generation"],2)
        self.assertEqual(oa.access_token(self.f,self.settings()),NEW_A)
    def test_manual_rotation_private_exact_generation_no_fake_expiry(self):
        self.db.row=self.db.saved=row()|{"access_expires_at":NOW+timedelta(hours=24)}
        with patch.object(oa,"_wire",return_value=dict(access_token=NEW_A,refresh_token=NEW_R,expires_in=90000)) as wire,patch.object(oa,"verify_account",return_value=True):
            self.assertEqual(oa.scheduled_refresh()["state"],"not_due")
            self.assertEqual(oa.rotate_now(1)["reason"],"manual_rotation_not_approved")
            self.conf["vptutq_oa_manual_refresh_approved"]=True
            self.conf["vptutq_oa_manual_refresh_generation"]=1
            self.f.get_roles.return_value=["Lunch Management"]
            self.assertEqual(oa.rotate_now(1)["reason"],"manual_rotation_not_approved")
            self.f.get_roles.return_value=["System Manager"]
            self.assertEqual(oa.rotate_now(2)["reason"],"manual_rotation_not_approved")
            wire.assert_not_called()
            self.assertEqual(oa.rotate_now(1)["state"],"ready")
            self.assertEqual(self.db.saved["generation"],2)
            self.assertEqual(oa.rotate_now(1)["reason"],"manual_generation_changed")
            self.assertEqual(wire.call_count,1)
    def test_unknown_single_use_never_retried(self):
        with patch.object(oa,"_wire",return_value=None) as wire:
            self.assertEqual(oa.scheduled_refresh()["reason"],"refresh_outcome_unknown")
            self.assertEqual(oa.scheduled_refresh()["state"],"held")
            self.assertEqual(wire.call_count,1)
        self.assertIsNone(oa.access_token(self.f,self.settings()))
        self.assertEqual(self.db.saved["state"],"Held")
        self.assertEqual(self.secrets["oa_refresh_token"],OLD_R)
    def test_new_pair_persisted_even_if_oa_check_or_expiry_unknown(self):
        with patch.object(oa,"_wire",return_value=dict(access_token=NEW_A,refresh_token=NEW_R,expires_in=90000)),patch.object(oa,"verify_account",return_value=False):
            self.assertEqual(oa.scheduled_refresh()["reason"],"account_unverified")
        self.assertEqual(self.secrets["oa_refresh_token"],NEW_R)
        self.assertEqual(self.db.saved["generation"],2)
        self.assertIsNone(oa.access_token(self.f,self.settings()))
        self.db.row=self.db.saved=row();self.secrets.update(oa_access_token=OLD_A,oa_refresh_token=OLD_R)
        with patch.object(oa,"_wire",return_value=dict(access_token=NEW_A,refresh_token=NEW_R)),patch.object(oa,"verify_account") as verify:
            self.assertEqual(oa.scheduled_refresh()["reason"],"rotation_expiry_unknown")
            verify.assert_not_called()
        self.assertEqual(self.secrets["oa_refresh_token"],NEW_R)
        self.assertEqual(self.db.saved["state"],"Held")
    def test_storage_interrupted_durable_claim_no_retry(self):
        with patch.object(oa,"_wire",return_value=dict(access_token=NEW_A,refresh_token=NEW_R,expires_in=90000)) as wire,patch.object(oa,"_store_pair",side_effect=RuntimeError("synthetic")):
            self.assertEqual(oa.scheduled_refresh()["reason"],"refresh_interrupted")
            self.assertEqual(self.db.saved["state"],"Refreshing")
            self.assertEqual(oa.scheduled_refresh()["state"],"held")
            self.assertEqual(wire.call_count,1)
    def test_off_not_due_expired_no_provider(self):
        with patch.object(oa,"_wire") as wire:
            self.conf["vptutq_oa_refresh_approved"]=False
            self.assertEqual(oa.scheduled_refresh()["state"],"off")
            self.conf["vptutq_oa_refresh_approved"]=True
            self.db.row["access_expires_at"]=NOW+timedelta(hours=2)
            self.assertEqual(oa.scheduled_refresh()["state"],"not_due")
            self.db.row["refresh_expires_at"]=NOW
            self.assertEqual(oa.scheduled_refresh()["reason"],"refresh_expired_or_unverified")
            wire.assert_not_called()
    def test_manager_and_install_reauth(self):
        self.conf["vptutq_oa_refresh_approved"]=False
        self.db.row=self.db.saved=row()|{"state":"Held"}
        self.f.get_roles.return_value=["Lunch Management"]
        with patch.object(oa,"verify_account") as v:
            self.assertEqual(oa.install_credentials(self.f,access=NEW_A,refresh=NEW_R,secret=SECRET,issued_at=NOW,expected_generation=1)["state"],"held")
            v.assert_not_called()
        self.f.get_roles.return_value=["System Manager"]
        with patch.object(oa,"verify_account",return_value=True):
            self.assertEqual(oa.install_credentials(self.f,access=NEW_A,refresh=NEW_R,secret=SECRET,issued_at=NOW-timedelta(hours=1),expected_generation=1)["state"],"ready")
        self.assertEqual(self.db.saved["generation"],2)
        self.assertEqual(self.secrets["oa_refresh_token"],NEW_R)
    def test_account_get_exact(self):
        scope=oa.scope(self.f)
        for body,expected in [
            ({"error":0,"data":{"oaid":OA,"is_verified":True}},True),
            ({"error":0,"data":{"oaid":OA,"oa_id":"9","is_verified":True}},False),
            ({"error":0,"data":{"oaid":OA,"is_verified":False}},False),
            ({"error":True,"data":{"oaid":OA,"is_verified":True}},False),
            ({"error":0,"data":{"oaid":9,"is_verified":True}},False),
        ]:
            with patch.object(oa,"_wire",return_value=body) as wire:
                self.assertIs(oa.verify_account(self.f,scope,OLD_A),expected)
                self.assertEqual(wire.call_args.args[2:4],("GET",oa.ACCOUNT_URL))
    def test_private_wire_fixed_urls_and_no_redirect(self):
        session=Mock()
        session.__enter__=Mock(return_value=session);session.__exit__=Mock(return_value=False)
        reply=Mock()
        reply.__enter__=Mock(return_value=reply);reply.__exit__=Mock(return_value=False)
        reply.status_code=200;reply.headers={"Content-Type":"application/json"}
        reply.iter_content.return_value=[b'{"error":0}']
        session.get.return_value=reply
        requests=NS(Session=Mock(return_value=session))
        with patch.dict(sys.modules,{"requests":requests}):
            self.assertIsNone(oa._wire(self.f,oa.scope(self.f),"GET","https://evil.org/x",headers={"access_token":OLD_A}))
            requests.Session.assert_not_called()
            self.assertEqual(oa._wire(self.f,oa.scope(self.f),"GET",oa.ACCOUNT_URL,headers={"access_token":OLD_A}),{"error":0})
            self.assertEqual(session.proxies,{"https":PROXY})
            self.assertEqual(session.get.call_args.kwargs["allow_redirects"],False)
            self.assertEqual(session.get.call_args.kwargs["verify"],True)
    def test_schema_hidden_password_and_no_export_share(self):
        folder=ROOT/"food_order_app/food_order_app/doctype/vptutq_oa_credential"
        d=json.loads((folder/"vptutq_oa_credential.json").read_text(encoding="utf-8"))
        self.assertEqual(d["permissions"],[{"role":"System Manager","read":1}])
        self.assertNotEqual(d.get("track_changes"),1)
        for field in oa.SECRETS:
            meta=next(x for x in d["fields"] if x["fieldname"]==field)
            self.assertEqual(meta["fieldtype"],"Password");self.assertEqual(meta["hidden"],1)
            self.assertEqual(meta["permlevel"],1);self.assertNotEqual(meta.get("in_list_view"),1)
        tree=ast.parse((ROOT/"food_order_app/secure_oa.py").read_text(encoding="utf-8"))
        self.assertFalse(any(isinstance(x,ast.FunctionDef) and x.decorator_list for x in tree.body))
        self.assertNotIn("Zalo Config",(ROOT/"food_order_app/secure_oa.py").read_text(encoding="utf-8"))


if __name__=="__main__":
    unittest.main()

