"""Execute the actual response policy against synthetic HTTP response objects.
No actual browser, sessions, server, live provider, or UAT claim.
"""
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from test_vptutq_release import functions

ROOT = Path(__file__).resolve().parents[1] / "food_order_app"


class HandoffDocumentPolicy(TestCase):
    def setUp(self):
        self.frappe = NS(flags=NS(conference_no_store=False), local=NS())
        self.api = functions("conference/access.py",{
            "no_store","_native_handoff_request","mark_native_handoff_document","protect_response"},
            {"frappe":self.frappe})

    def response(self,path,*,method="GET",status=200,mimetype="text/html",mark=True,stale=False,no_store=True):
        request=NS(path=path,method=method)
        self.frappe.local.request=request
        self.frappe.flags=NS(conference_no_store=False)
        if no_store:
            self.api["no_store"]()
        marked=self.api["mark_native_handoff_document"]() if mark else False
        if stale:
            self.frappe.flags.conference_native_handoff_document=True
        response=NS(status_code=status,mimetype=mimetype,headers={})
        self.api["protect_response"](request,response)
        return marked,response.headers

    def test_only_marked_successful_native_form_documents_same_origin(self):
        for path in ("/","/index","/index.html","/trang-chu","/trang-chu.html",
                     "/su-kien","/su-kien.html","/lich-su-ca-nhan","/lich-su-ca-nhan.html","/vote","/vote.html"):
            for method in ("GET","HEAD"):
                with self.subTest(path=path,method=method):
                    marked,headers=self.response(path,method=method)
                    self.assertTrue(marked)
                    self.assertEqual(headers,{"Cache-Control":"no-store","Referrer-Policy":"same-origin"})

    def test_other_pages_redirects_api_leaf_and_unmarked_remain_no_referrer(self):
        for path in ("/khach-moi","/nhom-khach-moi","/bao-cao-su-kien","/payment",
                     "/com-hoi-nghi","/xac-nhan-com-hoi-nghi","/api/method/food_order_app.dashboard.enter",
                     "/api/method/food_order_app.api.payment_from_vote",
                     "/assets/food_order_app/js/vptutq_events_base.js"):
            with self.subTest(path=path):
                # Even a stale internal flag cannot broaden the document path.
                marked,headers=self.response(path,stale=True)
                self.assertFalse(marked)
                self.assertEqual(headers,{"Cache-Control":"no-store","Referrer-Policy":"no-referrer"})
        for options in ({"mark":False},{"status":303},{"status":403},{"mimetype":"application/json"},{"method":"POST"}):
            with self.subTest(options=options):
                _,headers=self.response("/su-kien",**options)
                self.assertEqual(headers,{"Cache-Control":"no-store","Referrer-Policy":"no-referrer"})
        self.assertEqual(self.response("/vote",mark=False)[1],{"Cache-Control":"no-store","Referrer-Policy":"no-referrer"})
        marked,headers=self.response("/trang-chu",no_store=False)
        self.assertFalse(marked)
        self.assertEqual(headers,{})

    def test_meta_matches_controller_policy_and_api_form_guard_unchanged(self):
        for path in ("www/trang-chu.html","templates/includes/vptutq_events_shell.html"):
            source=(ROOT/path).read_text()
            self.assertIn("""<meta name="referrer" content="{{ 'same-origin' if native_handoff_document else 'no-referrer' }}">""",source)
        leaf=(ROOT/"www/xac-nhan-com-hoi-nghi.html").read_text()
        self.assertIn('<meta name="referrer" content="no-referrer">',leaf)
        base=(ROOT/"public/js/vptutq_events_base.js").read_text()
        self.assertIn('referrerPolicy:"no-referrer"',base)
        self.assertIn('action:"/api/method/food_order_app.dashboard.enter"',base)
        self.assertIn('dashboard_csrf:dashboardCSRF,csrf_token:frappeCSRF',base)
        auth=(ROOT/"dashboard_auth.py").read_text()
        self.assertIn('request.headers.get("Origin") != origin',auth)
        self.assertIn('not hmac.compare_digest(cookie, csrf)',auth)
