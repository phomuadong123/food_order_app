"""Exact source-only compatibility assertions with synthetic native context.
No actual DB, OA, OAuth, HTTP listener, provider, browser or credentials.
"""
import hashlib,hmac,json,sys
from datetime import datetime,timedelta
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock,patch
from urllib.parse import parse_qs,urlencode,urlsplit

from test_vptutq_release import ClaimFields,functions

ORIGIN="https://vptutq.example.test"
NOW=datetime(2026,12,27,10)
ID="synthetic-verified-id"
SESSION="MEAL-SESSION"
URL="/api/method/food_order_app.api.payment_from_vote"
CSRF="c"*43
DASH="d"*43
class Redirect(Exception):pass
def deny(message="denied",error=PermissionError):raise error(message)
def sha(s):return hashlib.sha256(s.encode()).hexdigest()

class VerifiedCompatibility(TestCase):
    def setUp(self):
        self.req=NS(method="GET",scheme="https",args=ClaimFields(),form=ClaimFields(),is_json=False,headers={})
        self.person=NS(name="map",zalo_id=ID,is_active=1,roles="User")
        self.row=NS(provider="Zalo OAuth callback",status="Authenticated",zalo_user="map",lunch_session=SESSION,
                    vote_expires_at=NOW+timedelta(minutes=40),is_active=1,csrf_hash=sha(CSRF))
        self.payer=NS(**{**vars(self.row),"provider":"Zalo payment OAuth callback","lunch_session":None})
        self.f=NS(local=NS(request=self.req),flags=NS(),PermissionError=PermissionError,Redirect=Redirect,throw=deny,
                  db=NS(exists=lambda dt,s:s==SESSION))
        self.native=NS(is_vote_oauth_origin=lambda origin:origin==ORIGIN,
                       _current_session_row=Mock(side_effect=lambda payment=False:self.payer if payment else self.row),
                       require_vote_csrf=Mock(side_effect=lambda payment=False,**kw:self.payer if payment else self.row))
        self.web=functions("verified_web.py",{"require_profile","derive_id","_explicit_id_claim","site_page","_redirect","_deny"},
             {"frappe":self.f,"json":json,"parse_qs":parse_qs,"urlsplit":urlsplit,"urlencode":urlencode,
              "strict_web_enabled":lambda:True,"production_origin":lambda:ORIGIN,"now_datetime":lambda:NOW,
              "DAILY_PROVIDER":"Zalo OAuth callback","PAYMENT_PROVIDER":"Zalo payment OAuth callback",
              "access":NS(no_store=lambda:None,profile=lambda owner,**kw:self.person if owner=="map" else None),
              "vote_auth":self.native})
    def test_matching_id_optional_and_never_raw_authority(self):
        self.req.args=ClaimFields({"zalo_id":ID})
        self.assertEqual(self.web["derive_id"]("daily",SESSION,ID),ID)
        self.req.args=ClaimFields()
        self.assertEqual(self.web["derive_id"]("daily",SESSION),ID)
        self.req.args=ClaimFields({"zalo_id":"other"})
        with self.assertRaises(PermissionError):self.web["derive_id"]("daily",SESSION,"other")
        self.req.args=ClaimFields({"zalo_id":ID})
        self.native._current_session_row.side_effect=None;self.native._current_session_row.return_value=None
        with self.assertRaises(PermissionError):self.web["derive_id"]("daily",SESSION,ID)
    def test_duplicate_cross_transport_json_and_native_post(self):
        self.req.method="POST";self.req.headers={"Sec-Fetch-Site":"same-origin"}
        self.req.form=ClaimFields({"zalo_id":ID})
        self.assertEqual(self.web["derive_id"]("payment",supplied=ID,mutation=True),ID)
        self.native.require_vote_csrf.assert_called_with(payment=True,return_row=True)
        self.req.args=ClaimFields({"zalo_id":ID})
        with self.assertRaises(PermissionError):self.web["derive_id"]("payment",supplied=ID,mutation=True)
        self.req.args=ClaimFields();self.req.form=ClaimFields([("zalo_id",ID),("zalo_id",ID)])
        with self.assertRaises(PermissionError):self.web["derive_id"]("payment",supplied=ID,mutation=True)
        self.req.form=ClaimFields();self.req.is_json=True
        raw=json.dumps({"zalo_id":ID}).encode()
        self.req.content_length=len(raw);self.req.get_data=lambda **kw:raw
        self.assertEqual(self.web["derive_id"]("payment",supplied=ID,mutation=True),ID)
        raw=b'{"zalo_id":"other","zalo_id":"synthetic-verified-id"}'
        self.req.content_length=len(raw)
        with self.assertRaises(PermissionError):self.web["derive_id"]("payment",supplied=ID,mutation=True)
    def redirect(self,scope,path,session=None):
        with self.assertRaises(Redirect):self.web["site_page"](scope,path,session)
        return self.f.flags.redirect_location
    def test_canonical_urls_actual_verified_id_and_no_foreign_hint(self):
        self.req.args=ClaimFields({"session":SESSION})
        expected="/vote?"+urlencode({"session":SESSION,"zalo_id":ID})
        self.assertEqual(self.redirect("daily","/vote",SESSION),expected)
        self.req.args=ClaimFields({"session":SESSION,"zalo_id":ID})
        self.assertTrue(self.web["site_page"]("daily","/vote",SESSION))
        self.assertTrue(self.web["site_page"]("daily","/lunch_extension_statistics",SESSION))
        self.req.args=ClaimFields({"zalo_id":"foreign","session":SESSION})
        with self.assertRaises(PermissionError):self.web["site_page"]("daily","/vote",SESSION)
        self.req.args=ClaimFields([("session",SESSION),("zalo_id",ID),("zalo_id",ID)])
        with self.assertRaises(PermissionError):self.web["site_page"]("daily","/vote",SESSION)
        self.req.args=ClaimFields()
        self.assertEqual(self.redirect("payment","/payment"),"/payment?"+urlencode({"zalo_id":ID}))
        self.req.args=ClaimFields({"zalo_id":ID})
        self.assertTrue(self.web["site_page"]("payment","/payment"))
        self.native._current_session_row.side_effect=None;self.native._current_session_row.return_value=None
        self.assertEqual(self.redirect("payment","/payment"),"/api/method/food_order_app.api.payment_request")
        self.req.args=ClaimFields({"session":SESSION,"zalo_id":"foreign"})
        self.assertEqual(self.redirect("daily","/vote",SESSION),"/api/method/food_order_app.api.start_vote?session="+SESSION)
    def test_native_form_csrf_same_value_and_expiry(self):
        self.req.method="POST";self.req.headers={"Sec-Fetch-Site":"same-origin"}
        p,row=self.web["require_profile"]("daily",SESSION,methods=("POST",),form_csrf=CSRF,return_row=True)
        self.assertIs(p,self.person);self.assertIs(row,self.row)
        self.native.require_vote_csrf.assert_called_once_with(payment=False,return_row=True,form_value=CSRF)
        native=functions("lunch_extensions/vote_auth.py",{"require_vote_csrf"},
          {"frappe":self.f,"hmac":hmac,"now_datetime":lambda:NOW,"CSRF_COOKIE":"csrf","_digest":sha,
           "_current_session_row":lambda **kw:self.row,"_request_cookie":lambda key:CSRF})["require_vote_csrf"]
        self.assertIs(native(form_value=CSRF,return_row=True),self.row)
        with self.assertRaises(PermissionError):native(form_value="foreign")
        self.req.headers["X-Lunch-Vote-CSRF"]="wrong"
        with self.assertRaises(PermissionError):native(form_value=CSRF)
        self.req.headers={};self.row.vote_expires_at=NOW
        with self.assertRaises(PermissionError):native(form_value=CSRF)

class PaymentHandoff(TestCase):
    def setUp(self):
        self.body={"session":SESSION,"zalo_id":ID,"vote_csrf":CSRF,"csrf_token":"framework","dashboard_csrf":DASH}
        self.req=NS(method="POST",scheme="https",path=URL,args=ClaimFields(),form=ClaimFields(self.body),
                    mimetype="application/x-www-form-urlencoded",content_length=200,is_json=False,
                    headers={"Origin":ORIGIN,"Sec-Fetch-Site":"same-origin"})
        self.person=NS(name="map",zalo_id=ID,is_active=1,roles="User")
        self.daily=NS(provider="Zalo OAuth callback",vote_expires_at=NOW+timedelta(minutes=20))
        self.f=NS(local=NS(request=self.req),db=NS(commit=Mock()))
        self.profile=Mock(return_value=(self.person,self.daily))
        self.verified=NS(require_profile=self.profile,_explicit_id_claim=lambda req,x:x,
                         DAILY_PROVIDER="Zalo OAuth callback",PAYMENT_PROVIDER="Zalo payment OAuth callback")
        self.native=NS(is_vote_oauth_origin=lambda origin:origin==ORIGIN,
                       _new_vote_session=Mock(return_value=(NS(), "token","csrf")))
        self.auth=NS(_deny=deny,_current_row=Mock(return_value=None),require_post=Mock(),
            issue_child=Mock(),_remaining=lambda row:1200,_set_cookie=Mock(),_redirect=lambda path:NS(status_code=303,location=path))
        self.caps=Mock(return_value={"can_payment":True})
        self.modules={"food_order_app.dashboard":NS(_capabilities=self.caps),"food_order_app.dashboard_auth":self.auth,
            "food_order_app.verified_web":self.verified,"food_order_app.conference.access":NS(no_store=Mock()),
            "food_order_app.lunch_extensions.vote_auth":self.native}
        self.handler=functions("api.py",{"payment_from_vote"},{"frappe":self.f,"strict_web_enabled":lambda:True,
               "production_origin":lambda:ORIGIN,"get_datetime":lambda value:value})["payment_from_vote"]
    def call(self):
        with patch.dict(sys.modules,self.modules):return self.handler()
    def test_direct_verified_daily_no_extra_oauth_and_back_cookie_preserved(self):
        response=self.call()
        self.assertEqual((response.status_code,response.location),(303,"/payment?"+urlencode({"zalo_id":ID})))
        self.profile.assert_called_once_with("daily",SESSION,methods=("POST",),form_csrf=CSRF,return_row=True)
        self.native._new_vote_session.assert_called_once_with(None,"map",provider="Zalo payment OAuth callback",conference=True,
                  verified_external_id=ID,expires_at=self.daily.vote_expires_at)
        self.f.db.commit.assert_called_once()
        self.assertEqual([c.args[0] for c in self.auth._set_cookie.call_args_list],["lunch_payment_token","lunch_payment_csrf"])
        self.auth.issue_child.assert_not_called()
    def test_matching_dashboard_parent_preferred_and_capped(self):
        parent=NS(user=self.person,row=NS(vote_expires_at=NOW+timedelta(hours=2)))
        self.auth._current_row.return_value=parent;self.auth.require_post.return_value=parent
        self.assertEqual(self.call().status_code,303)
        self.auth.require_post.assert_called_once_with(DASH)
        self.auth.issue_child.assert_called_once_with(parent,"payment",expires_at=self.daily.vote_expires_at)
        self.native._new_vote_session.assert_not_called();self.f.db.commit.assert_not_called()
    def test_bad_origin_http_mismatch_expired_or_nonbusiness_role_refused(self):
        for failure in ("http","origin","duplicate","foreign-id","expired","role","foreign-provider"):
            with self.subTest(failure=failure):
                self.setUp()
                if failure=="http":self.req.scheme="http"
                elif failure=="origin":self.req.headers["Origin"]="null"
                elif failure=="duplicate":self.req.form=ClaimFields(list(self.body.items())+[("zalo_id",ID)])
                elif failure=="foreign-id":self.req.form=ClaimFields({**self.body,"zalo_id":"foreign"})
                elif failure=="expired":self.profile.side_effect=PermissionError()
                elif failure=="role":self.caps.return_value={"can_payment":False}
                elif failure=="foreign-provider":self.daily.provider="unverified"
                with self.assertRaises(PermissionError):self.call()
                self.native._new_vote_session.assert_not_called();self.auth.issue_child.assert_not_called();self.f.db.commit.assert_not_called()
    def test_foreign_dashboard_cannot_become_payment_owner(self):
        self.auth._current_row.return_value=NS(user=NS(name="foreign"))
        self.assertEqual(self.call().location,"/payment?"+urlencode({"zalo_id":ID}))
        self.auth.require_post.assert_not_called();self.auth.issue_child.assert_not_called()
        self.assertEqual(self.native._new_vote_session.call_args.args,(None,"map"))

class ExistingOAuthReturn(TestCase):
    def test_existing_callback_verified_identity_in_both_old_targets(self):
        # In-process provider fixtures only. The exact existing callback still
        # consumes native state before deriving the profile and its local map.
        fake_provider=NS(post=Mock(return_value=NS(status_code=200,json=lambda:{"access_token":"synthetic"})),
                         get=Mock(return_value=NS(status_code=200,raise_for_status=lambda:None,
                             json=lambda:{"id":ID,"name":"Synthetic","error":0})))
        db=NS(sql=Mock(),
              exists=lambda dt,value:"map" if dt=="Zalo User Map" else value==SESSION)
        f=NS(generate_hash=lambda **kw:"trace",log_error=Mock(),db=db)
        auth=NS(OAUTH_STATE_PREFIX="lunch-vote.",consume_vote_oauth=Mock(),establish_from_legacy_callback=Mock())
        callback=functions("api.py",{"zalo_callback"},{"frappe":f,"strict_web_enabled":lambda:True,
            "production_origin":lambda:ORIGIN,"requests":fake_provider,
            "ZALO_APP_ID":"synthetic-app","ZALO_SECRET":"synthetic-secret","random":NS(shuffle=lambda _:None)})["zalo_callback"]
        with patch.dict(sys.modules,{"food_order_app.lunch_extensions.vote_auth":auth,
                 "food_order_app.conference.access":NS(redirect=lambda s:s)}):
            auth.consume_vote_oauth.return_value=SESSION
            self.assertEqual(callback("synthetic-code","lunch-vote.bound"),"/vote?"+urlencode({"session":SESSION,"zalo_id":ID}))
            auth.establish_from_legacy_callback.assert_called_with(SESSION,"map",verified_external_id=ID)
            auth.consume_vote_oauth.return_value="payment_request"
            self.assertEqual(callback("synthetic-code","lunch-vote.bound"),"/payment?"+urlencode({"zalo_id":ID}))
            auth.establish_from_legacy_callback.assert_called_with(None,"map",payment=True,verified_external_id=ID)
        self.assertEqual(auth.consume_vote_oauth.call_count,2)
        db.sql.assert_not_called()

class DashboardExpiry(TestCase):
    def test_existing_dashboard_child_caps_to_earlier_verified_daily_expiry(self):
        parent=NS(row=NS(vote_expires_at=NOW+timedelta(hours=2)),user=NS(name="map",zalo_id=ID))
        child=NS(vote_expires_at=NOW+timedelta(minutes=20))
        native=NS(_new_vote_session=Mock(return_value=(child,"token","csrf")),TOKEN_COOKIE="vote",CSRF_COOKIE="csrf")
        f=NS(db=NS(commit=Mock()))
        issue=functions("dashboard_auth.py",{"issue_child"},{"frappe":f,"vote_auth":native,
            "get_datetime":lambda value:value,"_remaining":lambda row:1200,"_set_cookie":Mock(),"_deny":deny})
        issue["issue_child"](parent,"payment",expires_at=child.vote_expires_at)
        native._new_vote_session.assert_called_once_with(None,"map",provider="Zalo payment OAuth callback",conference=True,
            verified_external_id=ID,expires_at=child.vote_expires_at)
        f.db.commit.assert_called_once()

class VoteInactiveContext(TestCase):
    def test_inactive_verified_page_keeps_access_without_payment_form(self):
        ctx=NS()
        req=NS()
        f=NS(form_dict={"session":SESSION},flags=NS(vptutq_presentation=None),local=NS(request=req),
             PermissionError=PermissionError,sessions=NS(get_csrf_token=Mock()))
        person=NS(name="map",zalo_id=ID,is_active=0,roles="User")
        row=NS(csrf_hash=sha(CSRF))
        profile=Mock(return_value=(person,row));site_page=Mock(return_value=True)
        access=NS(mark_native_handoff_document=Mock())
        modules={"food_order_app.verified_web":NS(site_page=site_page,require_profile=profile),
            "food_order_app.lunch_extensions.feature_flags":NS(lunch_extensions_enabled=lambda:False),
            "food_order_app.dashboard":NS(_capabilities=lambda p:{"can_payment":bool(p.is_active)}),
            "food_order_app.dashboard_auth":NS(),"food_order_app.conference.access":access,
            "food_order_app.lunch_extensions.vote_auth":NS(CSRF_COOKIE="vote-csrf",_request_cookie=lambda key:CSRF,_digest=sha)}
        controller=functions("www/vote.py",{"get_context"},{"frappe":f,"hmac":hmac})["get_context"]
        with patch.dict(sys.modules,modules):
            result=controller(ctx)
        self.assertTrue(result["verified_web"])
        site_page.assert_called_once_with("daily","/vote",SESSION,allow_inactive=True)
        profile.assert_called_once_with("daily",SESSION,allow_inactive=True,return_row=True)
        self.assertFalse(ctx.native_payment_handoff)
        access.mark_native_handoff_document.assert_not_called()
        f.sessions.get_csrf_token.assert_not_called()
