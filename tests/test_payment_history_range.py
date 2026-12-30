"""Offline exact source contract for Payment transaction history interval.
No actual Frappe database, credentials, providers or network.
"""
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
import sys
from test_vptutq_release import functions, ClaimFields

class PaymentHistoryRangeTests(TestCase):
    def setUp(self):
        self.low=datetime(2026,12,24,10,15,0,100001)
        self.high=datetime(2026,12,24,17,30,0,600001)
        self.rows=[
            ("outside-before","self",self.low-timedelta(microseconds=1),"Deposit"),
            ("lower-edge","self",self.low,"Pay"),
            ("inside","self",self.low+timedelta(hours=2),"Deposit"),
            ("upper-edge","self",self.high,"Refund"),
            ("outside-after","self",self.high+timedelta(microseconds=1),"Deposit"),
            ("different-owner","other",self.low+timedelta(hours=2),"Deposit"),
        ]
        self.frappe=SimpleNamespace(
            get_all=Mock(side_effect=self.query),
            db=SimpleNamespace(get_value=Mock(return_value=123456)),
            utils=SimpleNamespace(format_datetime=lambda dt,_:dt.isoformat()),
            log_error=Mock())
        self.profile=Mock(return_value=SimpleNamespace(zalo_id="signed-self"))
        self.lookup=Mock(return_value=SimpleNamespace(name="self",full_name="Synthetic User"))
        self.strict=Mock(return_value=True)
        def denied():raise PermissionError("verified session")
        self.request=SimpleNamespace(args=ClaimFields(),form=ClaimFields(),is_json=False)
        self.derive=functions("verified_web.py",{"derive_id","_explicit_id_claim"},{
            "frappe":SimpleNamespace(local=SimpleNamespace(request=self.request)),
            "strict_web_enabled":self.strict,"require_profile":self.profile,"_deny":denied,
            "_qa_daily_id":Mock(side_effect=AssertionError("production only"))})["derive_id"]
        self.funcs=functions("payment.py",{"get_user_transactions","_verified_payment_id"},{
            "frappe":self.frappe,"get_zalo_user_data":self.lookup})
        self.history=self.funcs["get_user_transactions"]
    def query(self,doctype,*,filters,fields,order_by,limit,start):
        # Mimic Frappe dict/list filters as an AND intersection; capture exact
        # query shape independently through Mock; no app or SQL mutation.
        self.assertEqual(doctype,"Transaction")
        self.assertEqual(order_by,"date desc, creation desc, name desc")
        self.assertEqual(fields,["name","type","amount","description","date","creation","reference","session"])
        if isinstance(filters,dict):
            terms=[(k,v[0],v[1]) if isinstance(v,list) else (k,"=",v) for k,v in filters.items()]
        else:
            self.assertIsInstance(filters,list)
            terms=filters
        def applies(row):
            rec={"zalo_user":row[1],"date":row[2]}
            for key,op,arg in terms:
                self.assertIn(key,("zalo_user","date"))
                self.assertIn(op,("=","<=",">="))
                if key=="date" and isinstance(arg,str):arg=datetime.fromisoformat(arg)
                actual=rec[key]
                if not ((op=="=" and actual==arg) or (op==">=" and actual>=arg) or (op=="<=" and actual<=arg)):return False
            return True
        selected=sorted((r for r in self.rows if applies(r)),key=lambda r:(r[2],r[0]),reverse=True)
        return [SimpleNamespace(name=n,type=kind,description="synthetic",date=stamp,creation=stamp,
                                amount=-30000 if kind=="Pay" else 30000,reference=None,session=None)
                for n,owner,stamp,kind in selected[start:start+limit]]
    def call(self,*args,**kwargs):
        # Compile/execute the actual unchanged auth adapter and exact derive_id
        # source with only the session/profile lookup as a fake dependency.
        with patch.dict(sys.modules,{"food_order_app.verified_web":SimpleNamespace(derive_id=self.derive)}):
            return self.history(*args,**kwargs)
    def assert_result(self,result,names):
        self.assertTrue(result["success"])
        self.assertEqual([r.name for r in result["data"]],names)
        self.assertEqual(result["wallet_balance"],123456.0)
        self.assertEqual(result["user_info"],{"full_name":"Synthetic User","real_name":"","zalo_name":"Synthetic User","display_name":"Tên Zalo: Synthetic User","name_source":"zalo"})
        self.frappe.db.get_value.assert_called_with("Lunch Wallet",{"zalo_user":"self"},"balance")
        self.lookup.assert_called_with("signed-self")
        self.profile.assert_called_with("payment",None,methods=("GET",),allow_inactive=False)
        self.frappe.log_error.assert_not_called()
    def test_two_sided_query_and_exact_inclusive_boundaries(self):
        result=self.call(from_date=self.low,to_date=self.high)
        self.assert_result(result,["upper-edge","inside","lower-edge"])
        self.assertEqual(self.frappe.get_all.call_args.kwargs["filters"],[
            ["zalo_user","=","self"],["date",">=",self.low],["date","<=",self.high]])
        self.assertEqual([r.transaction_type_vn for r in result["data"]],["Hoàn tiền","Nạp tiền","Trả tiền"])
    def test_reverse_interval_empty_without_changing_semantics(self):
        self.assert_result(self.call(from_date=self.high,to_date=self.low),[])
    def test_exact_equal_bounds_one(self):
        self.assert_result(self.call(from_date=self.low,to_date=self.low),["lower-edge"])
    def test_lower_only_legacy_shape(self):
        self.assert_result(self.call(from_date=self.low),["outside-after","upper-edge","inside","lower-edge"])
        self.assertEqual(self.frappe.get_all.call_args.kwargs["filters"],{"zalo_user":"self","date":[">=",self.low]})
    def test_upper_only_legacy_shape(self):
        self.assert_result(self.call(to_date=self.high),["upper-edge","inside","lower-edge","outside-before"])
        self.assertEqual(self.frappe.get_all.call_args.kwargs["filters"],{"zalo_user":"self","date":["<=",self.high]})
    def test_default_self_only_no_date(self):
        self.assert_result(self.call(),["outside-after","upper-edge","inside","lower-edge","outside-before"])
        self.assertEqual(self.frappe.get_all.call_args.kwargs["filters"],{"zalo_user":"self"})
    def test_date_strings_and_pagination_not_reinterpreted(self):
        low=self.low.isoformat(" ");high=self.high.isoformat(" ")
        self.assert_result(self.call(from_date=low,to_date=high,limit=1,offset=1),["inside"])
        kw=self.frappe.get_all.call_args.kwargs
        self.assertEqual(kw["filters"],[["zalo_user","=","self"],["date",">=",low],["date","<=",high]])
        self.assertEqual((kw["limit"],kw["start"]),(1,1))
    def test_forged_supplied_id_cannot_reach_database(self):
        self.request.args=ClaimFields({"zalo_id":"other"})
        with self.assertRaises(PermissionError):self.call(zalo_id="other",from_date=self.low,to_date=self.high)
        self.profile.assert_called_once_with("payment",None,methods=("GET",),allow_inactive=False)
        self.lookup.assert_not_called()
        self.frappe.get_all.assert_not_called()
        self.frappe.db.get_value.assert_not_called()
    def test_unauthenticated_or_expired_payment_session_cannot_read(self):
        self.profile.side_effect=PermissionError("expired")
        with self.assertRaises(PermissionError):self.call(from_date=self.low,to_date=self.high)
        self.lookup.assert_not_called()
        self.frappe.get_all.assert_not_called()
        self.frappe.db.get_value.assert_not_called()
