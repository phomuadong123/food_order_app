"""Offline contracts for REQ38–42. All persistence, identity, clock and outbox are fake.

These tests evaluate actual application functions using the repository's AST
helper. No MariaDB/Frappe server, HTTP, live user, bank, or OA is accessed.
In particular, sequential replay is not evidence of transaction isolation.
"""
import builtins
import json
import re
import unittest
from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

from test_vptutq_release import functions


class ValidationError(Exception):
    pass


class DuplicateError(Exception):
    pass


def throw(message, error=ValidationError):
    raise error(message)


def row(**values):
    return SimpleNamespace(**values)


class ExtensionIdentityContracts(unittest.TestCase):
    def test_roles_follow_current_verified_map_not_desk_session(self):
        actor = row(zalo_user="user-a", vote_session="vote-a")
        mapping = row(name="user-a", roles="Admin", is_active=1)
        signed = Mock(return_value=actor)
        lookup = Mock(return_value=mapping)
        auth = functions("lunch_extensions/permissions.py", {
            "get_current_requester_principal", "get_current_manager_principal",
            "require_lunch_manager", "can_manage_lunch_extensions",
        }, {"get_current_vote_principal": signed, "_current_map": lookup,
            "frappe": row(throw=throw, PermissionError=PermissionError,
                          session=row(user="Synthetic Desk System Manager")),
            "ExtensionPrincipal": row, "MANAGER_ROLES": {"Admin", "Quản trị bếp"}})
        for role, eligible in (("Admin", True), ("Quản trị bếp", True), ("User", False)):
            mapping.roles = role
            self.assertEqual(auth["can_manage_lunch_extensions"](), eligible)
            principal = auth["get_current_requester_principal"](required=True)
            self.assertEqual((principal.zalo_user, principal.vote_session, principal.role), ("user-a", "vote-a", role))
            if eligible:
                self.assertEqual(auth["require_lunch_manager"]().zalo_user, "user-a")
                lookup.assert_called_with("user-a", for_update=True)
            else:
                with self.assertRaises(PermissionError):
                    auth["require_lunch_manager"]()
        mapping.is_active = 0
        self.assertFalse(auth["can_manage_lunch_extensions"]())
        with self.assertRaises(PermissionError):
            auth["get_current_requester_principal"](required=True)
        signed.return_value = None
        lookup.reset_mock()
        self.assertFalse(auth["can_manage_lunch_extensions"]())
        with self.assertRaises(PermissionError):
            auth["require_lunch_manager"]()
        lookup.assert_not_called()

    def test_mutation_requires_post_and_vote_csrf(self):
        request = row(method="GET")
        csrf = Mock()
        auth = functions("lunch_extensions/permissions.py", {
            "require_post_for_mutation", "require_extension_mutation_security",
        }, {"frappe":row(local=row(request=request), throw=throw, PermissionError=PermissionError),
            "require_vote_csrf": csrf})
        with self.assertRaises(PermissionError):
            auth["require_extension_mutation_security"](object())
        csrf.assert_not_called()
        request.method = "POST"
        auth["require_extension_mutation_security"](object())
        csrf.assert_called_once_with()


class LateRequestContracts(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 4, 7, 10)
        self.meal = row(name="meal-a", status="Closed", end_date=self.now + timedelta(hours=1))
        self.principal = row(zalo_user="user-a", vote_session="vote-id-a", role="User")
        self.manager = row(zalo_user="cook-a", vote_session="cook-vote", role="Quản trị bếp")
        self.orders = {"order-a": row(name="order-a", session="meal-a", zalo_user="user-a", is_active=1),
                       "order-b": row(name="order-b", session="meal-a", zalo_user="user-a", is_active=1)}
        self.docs = []
        self.audit = Mock()
        self.pending_notice = Mock()
        self.terminal_notice = Mock()
        self.menu = Mock(return_value=32000)
        self.finance = Mock()
        self.cancel = Mock()
        self.lock = Mock(side_effect=lambda names:[self.orders[n] for n in names if self.orders[n].is_active])
        self.latest = Mock(return_value=None)
        self.db = row(sql=Mock(side_effect=self.query), savepoint=Mock(), rollback=Mock(),
                      get_value=Mock(side_effect=lambda *_a,**_k:self.docs[-1]),
                      set_value=Mock(), commit=Mock())
        self.frappe = row(db=self.db, session=row(user="Guest"), parse_json=json.loads, throw=throw,
                          PermissionError=PermissionError, ValidationError=ValidationError,
                          get_doc=Mock(side_effect=self.document))
        order = functions("lunch_extensions/orders.py", {"require_supplement_quantity",
            "session_allows_user_supplement_request", "session_is_closed_or_expired"},
            {"frappe":self.frappe, "MAX_SUPPLEMENT_QUANTITY":50,
             "get_datetime": lambda v:v, "now_datetime":lambda:self.now})
        context = {"frappe":self.frappe, "json":json, "cint":int,
                   "now":lambda:self.now, "IDEMPOTENCY_PATTERN":re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{15,127}$"),
                   "DUPLICATE_ERRORS":(DuplicateError,), "LIST_PAGE_SIZES":(10,20,50,100,200,500),
                   "format_datetime":lambda dt,_:dt.strftime("%d/%m/%Y %H:%M"),
                   "require_lunch_extensions_enabled":Mock(), "get_current_requester_principal":Mock(return_value=self.principal),
                   "require_extension_mutation_security":Mock(), "get_session_or_throw":Mock(return_value=self.meal),
                   "require_lunch_manager":Mock(return_value=self.manager),
                   "_begin_read_committed_financial_mutation":Mock(), "get_session_menu_price":self.menu,
                   "write_audit":self.audit, "enqueue_kitchen_manager_notification":self.pending_notice,
                   "enqueue_mock_notification":self.terminal_notice,
                   "create_supplement_orders":self.finance, "cancel_orders":self.cancel, "lock_active_orders":self.lock,
                   "latest_undo":self.latest, **order}
        self.api = functions("lunch_extensions/requests.py", {
            "_require_idempotency_key", "_parse_list", "_result_value", "_response", "_new_request",
            "_idempotent_existing", "_assert_same_target_orders", "_save_terminal",
            "_write_completion_evidence", "_run_supplement", "_run_cancellation", "_terminal_request_replay",
            "submit_supplement_request", "submit_cancellation_request", "get_my_session_request_capability",
            "get_my_cancellable_orders", "admin_decide_adjustment_request", "get_my_adjustment_requests",
            "_read_page", "admin_list_pending_adjustment_requests", "_history_financial_summary",
            "_supersede_pending_cancellations", "admin_direct_supplement", "admin_direct_cancel",
        }, context)

    def document(self, *args):
        if len(args)==2:
            self.assertEqual(args[0], "Lunch Adjustment Request")
            return next(d for d in self.docs if d.name==args[1])
        data=dict(args[0])
        doc=row(**data)
        if "operation_result" not in data:
            doc.operation_result=None
        if "name" not in data:
            doc.name=f"request-{len(self.docs)+1}"
        if "selected_orders" in data:
            doc.selected_orders=[row(**r) for r in data["selected_orders"]]
        doc.modified = self.now
        doc.save=Mock()
        doc.insert=Mock(side_effect=lambda **_:self.docs.append(doc))
        return doc

    def query(self, sql, values, **_):
        if "idempotency_key =" in sql:
            return [dict(name=d.name, source=d.source, request_type=d.request_type, status=d.status,
                         target_zalo_user=d.target_zalo_user, operation_result=d.operation_result)
                    for d in self.docs if d.idempotency_key==values[0]]
        if "FROM `tabLunch Order`" in sql:
            return [self.orders[n] for n in values if n in self.orders]
        if "WHERE name = %s" in sql and "Lunch Adjustment Request" in sql:
            return [d for d in self.docs if d.name==values[0]]
        if "FROM `tabLunch Adjustment Request` request" in sql and "request_order.lunch_order IN" in sql:
            return []
        raise AssertionError("Unexpected DB query in isolated workflow")

    def submit(self, quantity=2, menu_item="second", key="test-request-key-001"):
        return self.api["submit_supplement_request"]("meal-a", menu_item, quantity, key)

    def request_cancel(self, names=None, reason="schedule changed", key="test-cancel-key-001"):
        return self.api["submit_cancellation_request"]("meal-a", ["order-b"] if names is None else names, key, reason)

    def decide(self, request, decision, **kwargs):
        return self.api["admin_decide_adjustment_request"](request, decision, **kwargs)

    def assert_no_finance(self):
        self.finance.assert_not_called()
        self.cancel.assert_not_called()
        self.db.set_value.assert_not_called()
        self.db.commit.assert_not_called()

    def test_pending_supplements_accept_1_2_49_50_without_financial_effects(self):
        for qty in (1, 2, "49", "50"):
            with self.subTest(quantity=qty):
                response=self.submit(qty,key=f"test-quantity-key-{qty}")
                doc=self.docs[-1]
                self.assertEqual((response["status"],doc.status,doc.quantity),("Pending","Pending",int(qty)))
                self.assertEqual((doc.target_zalo_user,doc.requested_vote_auth_session,doc.menu_item),("user-a","vote-id-a","second"))
                self.audit.assert_called_with(action="Supplement Requested",outcome="Succeeded",session="meal-a",
                    target_zalo_user="user-a",request=doc.name,idempotency_key=doc.idempotency_key,
                    details={"quantity":int(qty),"menu_item":"second","vote_auth_session":"vote-id-a"},
                    actor=None,actor_zalo_user="user-a")
        self.assertEqual(len(self.docs),4)
        self.assertEqual(self.pending_notice.call_count,4)
        self.assert_no_finance()

    def test_invalid_quantity_or_missing_menu_rejected_before_pending_write(self):
        for value in (0,-1,51,1.5,"1.5",True,False,None,""):
            with self.subTest(value=value), self.assertRaisesRegex(ValidationError,"1 đến 50"):
                self.submit(value)
        self.menu.assert_not_called()
        with self.assertRaisesRegex(ValidationError,"món"):
            self.submit(menu_item="")
        self.assertEqual(self.docs,[])
        self.pending_notice.assert_not_called()
        self.audit.assert_not_called()
        self.assert_no_finance()

    def test_cutoff_and_cancellable_order_availability_are_server_derived(self):
        for status, end, result in (
            ("Draft",self.now-timedelta(seconds=1),False),
            ("Open",self.now+timedelta(seconds=1),False),
            ("Open",self.now,True),
            ("Open",self.now-timedelta(seconds=1),True),
            ("Closed",self.now+timedelta(seconds=1),True),
        ):
            with self.subTest(state=status,end=end):
                self.meal.status,self.meal.end_date=status,end
                cap=self.api["get_my_session_request_capability"]("meal-a")
                self.assertIs(cap["can_request_supplement"],result)
                self.db.sql.reset_mock()
                self.db.sql.return_value=[]
                self.db.sql.side_effect=None
                self.assertEqual(self.api["get_my_cancellable_orders"]("meal-a"),[])
                if result:
                    q,args=self.db.sql.call_args.args
                    self.assertIn("lo.is_active = 1",q)
                    self.assertEqual(args,("meal-a","user-a"))
                    self.db.sql.return_value=[self.orders["order-b"]]
                    self.assertEqual(self.api["get_my_cancellable_orders"]("meal-a"),[self.orders["order-b"]])
                else:
                    self.db.sql.assert_not_called()
                    self.db.sql.side_effect=self.query
                    with self.assertRaises(ValidationError):
                        self.submit(key="test-before-cutoff-01")
                    with self.assertRaises(ValidationError):
                        self.request_cancel()
                self.db.sql.side_effect=self.query
        self.assertFalse(self.docs)
        self.assert_no_finance()

    def test_pending_cancel_names_exact_serving_and_requires_reason(self):
        for reason in ("","  ",None):
            with self.assertRaises(ValidationError):
                self.request_cancel(reason=reason)
        for invalid in ([],["not-existing"],["order-b","order-b"]):
            with self.assertRaises(ValidationError):
                self.request_cancel(names=invalid)
        self.assertFalse(self.docs)
        self.request_cancel(reason=" change ")
        doc=self.docs[0]
        self.assertEqual((doc.quantity,doc.reason,doc.status),(1,"change","Pending"))
        self.assertEqual([r.lunch_order for r in doc.selected_orders],["order-b"])
        self.assertEqual(self.orders["order-a"].is_active,self.orders["order-b"].is_active)
        self.assertEqual(self.audit.call_args.kwargs["details"]["orders"],["order-b"])
        self.assert_no_finance()

    def test_retry_of_same_request_does_not_add_pending_or_audit(self):
        first=self.submit()
        again=self.submit()
        self.assertEqual(first["request"],again["request"])
        self.assertTrue(again["replayed"])
        self.assertEqual(len(self.docs),1)
        self.audit.assert_called_once()
        self.pending_notice.assert_called_once()
        self.assert_no_finance()

    def test_reject_both_request_types_requires_reason_and_never_calls_finance(self):
        for maker in (self.submit,self.request_cancel):
            req=maker()["request"]
            doc=self.docs[-1]
            with self.assertRaisesRegex(ValidationError,"lý do từ chối"):
                self.decide(req,"reject",rejection_reason=" ")
            self.assertEqual(doc.status,"Pending")
            response=self.decide(req,"reject",rejection_reason=" no resources ")
            self.assertEqual((response["status"],doc.rejection_reason,doc.processed_zalo_user),
                             ("Rejected","no resources","cook-a"))
            self.assertEqual(self.audit.call_args.kwargs["details"],{"reason":"no resources"})
            before=self.audit.call_count
            self.assertTrue(self.decide(req,"reject",rejection_reason="repeat")["replayed"])
            self.assertEqual(self.audit.call_count,before)
        self.assert_no_finance()

    def test_approve_supplement_binds_target_menu_quantity_and_completion_audit(self):
        self.finance.return_value={"orders":[row(name="o1"),row(name="o2")],
            "transactions":[row(name="t1"),row(name="t2")],"price":32000,"wallet_balance":26000}
        req=self.submit()["request"]
        self.finance.assert_not_called()
        result=self.decide(req,"approve")
        args=self.finance.call_args.kwargs
        self.assertEqual((args["session"],args["menu_item"],args["zalo_user"],args["quantity"]),
                         ("meal-a","second","user-a",2))
        self.assertEqual(result["status"],"Approved")
        self.assertEqual(result["result"]["quantity"]*result["result"]["amount_per_serving"],64000)
        pairs=[(c.kwargs["lunch_order"],c.kwargs["transaction"]) for c in self.audit.call_args_list
               if c.kwargs["action"]=="Supplement Approved"]
        self.assertEqual(pairs,[("o1","t1"),("o2","t2")])
        self.assertEqual(self.docs[0].processed_zalo_user,"cook-a")
        self.terminal_notice.assert_called_once()
        self.assertTrue(self.decide(req,"approve")["replayed"])
        self.finance.assert_called_once()

    def test_approve_cancellation_uses_only_selected_order_and_original_refund_result(self):
        self.cancel.return_value={"orders":[row(name="order-b")],"refunds":[row(name="refund-b",amount=27000)],
                                  "balances":{"user-a":57000}}
        req=self.request_cancel()["request"]
        self.cancel.assert_not_called()
        result=self.decide(req,"approve")
        c=self.cancel.call_args.kwargs
        self.assertEqual((c["order_names"],c["expected_session"],c["expected_zalo_user"]),
                         (["order-b"],"meal-a","user-a"))
        self.assertEqual(result["result"]["refund_amounts"],[27000])
        self.assertEqual(result["result"]["orders"],["order-b"])
        self.assertEqual(self.audit.call_args.kwargs["transaction"],"refund-b")
        self.assertTrue(self.decide(req,"approve")["replayed"])
        self.cancel.assert_called_once()

    def test_manager_direct_supplement_allows_empty_note_binds_quantity_target(self):
        self.finance.return_value={"orders":[row(name="o1"),row(name="o2")],
            "transactions":[row(name="t1"),row(name="t2")],"price":32000,"wallet_balance":26000}
        result=self.api["admin_direct_supplement"]("meal-a","second","user-a",2,"manager-direct-key-001","")
        self.assertEqual((result["status"],self.docs[0].source,self.docs[0].reason),
                         ("Approved","Admin Direct",""))
        self.assertEqual(self.finance.call_args.kwargs["quantity"],2)
        self.assertEqual(self.docs[0].processed_zalo_user,"cook-a")


    def test_manager_direct_cancellation_only_processes_selected_order(self):
        self.cancel.return_value={"orders":[row(name="order-b")],"refunds":[row(name="refund-b",amount=27000)],
                                  "balances":{"user-a":57000}}
        result=self.api["admin_direct_cancel"]("meal-a","user-a",["order-b"],"manager-direct-cancel-001","")
        self.assertEqual((result["status"],self.docs[0].source),("Approved","Admin Direct"))
        self.assertEqual((self.cancel.call_args.kwargs["order_names"],self.docs[0].processed_zalo_user),
                         (["order-b"],"cook-a"))
        self.assertEqual(self.audit.call_args.kwargs["lunch_order"],"order-b")
        self.assertEqual(result["result"]["refund_amounts"],[27000])
        with self.assertRaises(ValidationError):
            self.api["admin_direct_cancel"]("meal-a","user-a",[], "manager-direct-empty-001","")
        self.cancel.assert_called_once()

    def test_manager_retry_requires_current_decision_version_after_reopening(self):
        req=self.submit()["request"]
        self.latest.return_value="undo-1"
        with self.assertRaisesRegex(ValidationError,"đã được mở lại"):
            self.decide(req,"approve")
        self.assertEqual(self.docs[0].status,"Pending")
        self.assert_no_finance()
        self.assertEqual(self.decide(req,"reject",rejection_reason="later",decision_version="undo-1")["status"],"Rejected")

    def test_user_read_timeline_filters_session_owner_and_omits_raw_ledger_result(self):
        sample=row(session="meal-a",request_type="Cancellation",status="Rejected",quantity=1,
                   operation_result=json.dumps({"orders":["internal-order"],"wallet_balance":80000}),
                   meal_date=self.now.date(),session_name="Trưa",menu_item_name="Món 2",
                   requested_at=self.now,processed_at=self.now,reason="change",
                   processor_name="Bếp QA",rejection_reason="no resources",has_undo=False)
        self.db.sql.side_effect=None
        self.db.sql.side_effect=[[(1,)], [sample], [row(request_type="Cancellation",status="Rejected",count=1)]]
        result=self.api["get_my_adjustment_requests"](session="meal-a",page=1,page_size=20)
        for c in self.db.sql.call_args_list:
            q,args=c.args
            self.assertIn("request.target_zalo_user = %s",q)
            self.assertIn("request.session = %s",q)
            self.assertEqual(args[:2],("user-a","meal-a"))
        data=result["data"][0]
        self.assertEqual((data["status_label"],data["rejection_reason"]),("Đã từ chối","no resources"))
        self.assertNotIn("operation_result",data)
        self.assertNotIn("internal-order",json.dumps(data))
        self.assertEqual(result["summary"]["Cancellation"],{"total":1,"statuses":{"Rejected":1}})

    def test_pending_manager_listing_distinguishes_request_count_from_serving_count(self):
        self.db.sql.side_effect=[[(2,)], [{"name":"r1","full_name":"Nick A","real_name":"Họ tên A"},{"name":"r2","full_name":"Nick B","real_name":""}],
                                 [row(request_type="Supplement",request_count=2,serving_count=9)]]
        result=self.api["admin_list_pending_adjustment_requests"]("meal-a",page=1,page_size=20)
        self.assertEqual(result["pagination"]["total_records"],2)
        self.assertEqual(result["summary"]["Supplement"],{"request_count":2,"serving_count":9})
        self.assertEqual([x["display_name"] for x in result["data"]],["Họ tên A","Tên Zalo: Nick B"])
        for c in self.db.sql.call_args_list:
            q,args=c.args
            self.assertIn("request.status = 'Pending'",q)
            self.assertIn("request.session = %s",q)
            self.assertEqual(args[0],"meal-a")


class UndoContracts(unittest.TestCase):
    def setUp(self):
        self.actor = row(zalo_user="cook-a")
        self.source = row(session="meal-a",actor_zalo_user="cook-a")
        self.request = row(name="request-a",status="Approved",request_type="Cancellation",
                           target_zalo_user="user-a",processed_zalo_user="cook-a",processed_by="Guest",
                           processed_at="2026-04-07 10:00:00",rejection_reason="",source="User Request",quantity=1,
                           session="meal-a",operation_result='{"orders":["order-a"],"transactions":["original"],"wallet_balance":90000}',
                           flags=row(),save=Mock())
        self.request.set=lambda field,value:setattr(self.request,field,value)
        self.original= row(name="original",reference="order-a",amount=Decimal("27000"))
        self.plan=row(request=self.request,meal=row(date="2026-04-07"),ledger=[self.original],orders=[row(name="order-a")],
                      reopen=True,cancellation=True,servings_delta=1,wallet_delta=Decimal("-27000"),
                      after_cutoff=True,version="fixture-version")
        self.undo_docs=[]
        self.financial_docs=[]
        self.audit=Mock()
        self.notifications=Mock()
        self.pending=Mock()
        self.db=row(get_value=Mock(return_value=self.source),set_value=Mock(),savepoint=Mock(),rollback=Mock(),commit=Mock())
        self.frappe=row(db=self.db,get_doc=self.document,throw=throw,PermissionError=PermissionError,
                        ValidationError=ValidationError,DoesNotExistError=LookupError,clear_last_message=Mock())
        self.load_plan=Mock(return_value=self.plan)
        fake_imports={"food_order_app.lunch_extensions.requests":row(_begin_read_committed_financial_mutation=Mock(),
                                                                   _require_idempotency_key=lambda key:key)}
        native_import=builtins.__import__

        def isolated_import(name,*a,**k):
            if name in fake_imports:
                return fake_imports[name]
            return native_import(name,*a,**k)
        self.undo=functions("lunch_extensions/undo.py",{
            "_require","_original_result","_confirm_owner","_apply_undo","describe_history_action","undo_adjustment",
        }, {"frappe":self.frappe,"UNDO":"Lunch Adjustment Undo","AUDIT":"Lunch Adjustment Audit Log",
            "json":json,"cint":int,"now":lambda:"2026-04-07 10:30:00","_load_plan":self.load_plan,
            "require_lunch_extensions_enabled":Mock(),"require_lunch_manager":Mock(return_value=self.actor),
            "require_extension_mutation_security":Mock(),"decision_anchor":Mock(return_value="audit-a"),
            "write_audit":self.audit,"enqueue_mock_notification":self.notifications,"enqueue_kitchen_manager_notification":self.pending,
            "__builtins__":{**vars(builtins),"__import__":isolated_import}})

    def document(self,values):
        doc=row(**values,flags=row())
        if doc.doctype=="Lunch Adjustment Undo":
            doc.name="undo-a"
            doc.transactions=[]
            doc.append=lambda field,val:getattr(doc,field).append(row(**val))
            def insert(**_):
                self.undo_docs.append(doc)
                return doc
        elif doc.doctype=="Transaction":
            doc.name=f"compensation-{len(self.financial_docs)+1}"
            def insert(**_):
                self.financial_docs.append(doc)
                return doc
        else:
            raise AssertionError("Unexpected document in undo mock")
        doc.insert=insert
        return doc

    def execute(self,version="fixture-version",reason="business correction"):
        self.db.get_value.side_effect=[self.source,None]
        return self.undo["undo_adjustment"]("meal-a","audit-a",version,reason,"undo-test-key-001")

    def assert_nothing_changed(self):
        self.assertEqual(self.undo_docs,[])
        self.assertEqual(self.financial_docs,[])
        self.assertEqual(self.request.status,"Approved")
        self.db.set_value.assert_not_called()
        self.audit.assert_not_called()

    def test_only_original_decision_owner_sees_undo_and_owner_gate_precedes_load(self):
        good=row(undo_name=None,status="Approved",processed_zalo_user="cook-a",session="meal-a")
        bad=row(undo_name=None,status="Approved",processed_zalo_user="cook-b",session="meal-a")
        self.assertIsNone(self.undo["describe_history_action"](self.actor,bad))
        self.load_plan.assert_not_called()
        self.assertEqual(self.undo["describe_history_action"](self.actor,good)["state"],"available")
        self.load_plan.reset_mock()
        wrong_audit=row(session="meal-a",actor_zalo_user="cook-b")
        with self.assertRaises(PermissionError):
            self.undo["_confirm_owner"](self.actor,wrong_audit,"meal-a")
        self.load_plan.assert_not_called()
        self.assert_nothing_changed()

    def test_undo_rejects_blank_reason_or_stale_version_before_writes(self):
        for args in ({"reason":"  "},{"reason":"x"*1001},{"version":"stale"}):
            with self.subTest(args=list(args)), self.assertRaises(ValidationError):
                self.execute(**args)
            self.assert_nothing_changed()

    def test_approved_user_cancellation_undo_restores_order_and_compensates_exact_refund(self):
        result=self.execute()
        self.assertEqual((result["success"],result["replayed"]),(True,False))
        self.db.set_value.assert_called_once_with("Lunch Order","order-a","is_active",1)
        comp=self.financial_docs[0]
        self.assertEqual((comp.type,comp.amount,comp.reference,comp.zalo_user),
                         ("Pay",Decimal("-27000"),"order-a","user-a"))
        doc=self.undo_docs[0]
        self.assertEqual(doc.original_status,"Approved")
        self.assertNotIn("wallet_balance",json.loads(doc.original_result))
        self.assertEqual(doc.transactions[0].original_transaction,"original")
        self.assertEqual(self.request.status,"Pending")
        self.assertIsNone(self.request.processed_zalo_user)
        self.assertEqual(self.audit.call_args.kwargs["details"]["original_status"],"Approved")
        self.assertEqual(self.audit.call_args.kwargs["details"]["wallet_delta"],"-27000")
        self.pending.assert_called_once()
        self.db.commit.assert_not_called()

    def test_direct_supplement_undo_refunds_original_pay_without_reopening_request(self):
        self.plan.reopen=False
        self.plan.cancellation=False
        self.plan.servings_delta=-1
        self.plan.wallet_delta=Decimal("27000")
        self.original.amount=Decimal("-27000")
        self.request.source="Admin Direct"
        self.request.request_type="Supplement"
        self.execute()
        self.db.set_value.assert_called_once_with("Lunch Order","order-a","is_active",0)
        comp=self.financial_docs[0]
        self.assertEqual((comp.type,comp.amount),("Refund",Decimal("27000")))
        self.request.save.assert_not_called()
        self.assertEqual(self.audit.call_args.kwargs["details"]["status_after"],"Undone")
        self.pending.assert_not_called()


    def test_approved_user_supplement_undo_refunds_original_pay_and_reopens(self):
        self.plan.cancellation=False
        self.plan.servings_delta=-1
        self.plan.wallet_delta=Decimal("27000")
        self.original.amount=Decimal("-27000")
        self.request.request_type="Supplement"
        self.execute()
        self.db.set_value.assert_called_once_with("Lunch Order","order-a","is_active",0)
        comp=self.financial_docs[0]
        self.assertEqual((comp.type,comp.amount),("Refund",Decimal("27000")))
        self.assertEqual(self.request.status,"Pending")
        self.pending.assert_called_once()

    def test_direct_cancellation_undo_restores_order_and_debits_without_reopen(self):
        self.plan.reopen=False
        self.request.source="Admin Direct"
        self.execute()
        self.db.set_value.assert_called_once_with("Lunch Order","order-a","is_active",1)
        comp=self.financial_docs[0]
        self.assertEqual((comp.type,comp.amount),("Pay",Decimal("-27000")))
        self.request.save.assert_not_called()
        self.assertEqual(self.audit.call_args.kwargs["details"]["status_after"],"Undone")

    def test_rejected_user_decisions_reopen_without_ledger_changes(self):
        for request_type in ("Supplement","Cancellation"):
            with self.subTest(request_type=request_type):
                self.request.status="Rejected"
                self.request.rejection_reason="old reason"
                self.request.request_type=request_type
                self.plan.ledger=[]
                self.plan.wallet_delta=Decimal(0)
                self.plan.servings_delta=0
                self.execute()
                self.assertEqual(self.request.status,"Pending")
                self.assertIsNone(self.request.rejection_reason)
                self.assertEqual(self.undo_docs[-1].original_rejection_reason,"old reason")
                self.assertEqual(self.undo_docs[-1].transactions,[])
        self.assertFalse(self.financial_docs)
        self.db.set_value.assert_not_called()

    def test_matching_replay_and_already_undone_do_not_compensate_again(self):
        self.db.get_value.side_effect=[self.source,row(name="undo-prev",original_audit="audit-a",actor_zalo_user="cook-a")]
        reply=self.undo["undo_adjustment"]("meal-a","audit-a","fixture-version","valid reason","undo-test-key-001")
        self.assertTrue(reply["replayed"])
        self.assertEqual(reply["undo"],"undo-prev")
        self.load_plan.assert_not_called()
        old=row(undo_name="undo-prev",status="Approved",processed_zalo_user="cook-a")
        self.assertEqual(self.undo["describe_history_action"](self.actor,old),{"state":"undone"})
        self.assert_nothing_changed()


class OriginalPriceContracts(unittest.TestCase):
    def test_cancellation_order_service_uses_original_pay_not_current_menu_price(self):
        order=row(name="original-order",session="meal-a",zalo_user="user-a")
        set_value=Mock()
        writes=[]
        def document(values):
            refund=row(**values,name="refund-a")
            refund.insert=Mock(side_effect=lambda **_:writes.append(refund))
            return refund
        current_menu_price=Mock(return_value=45000)
        pay=Mock(return_value=row(amount=-27000))
        api=functions("lunch_extensions/orders.py",{"_cancel_orders_unlocked"},
            {"frappe":row(throw=throw,get_doc=document,db=row(set_value=set_value,get_value=Mock(return_value=57000))),
             "_lock_selected_orders":Mock(return_value=[order]),"get_session_or_throw":Mock(return_value=row(status="Closed")),
             "session_is_closed_or_expired":lambda _:True,"_lock_wallets":Mock(),"flt":float,
             "get_effective_order_pay":pay,"get_session_menu_price":current_menu_price,
             "now":lambda:"2026-04-07 10:30:00"})
        result=api["_cancel_orders_unlocked"](order_names=["original-order"],expected_session="meal-a",
                       expected_zalo_user="user-a",description_prefix="synthetic cancellation")
        set_value.assert_called_once_with("Lunch Order","original-order","is_active",0)
        pay.assert_called_once_with(order)
        current_menu_price.assert_not_called()
        self.assertEqual([(r.type,r.amount,r.reference,r.zalo_user) for r in writes],
                         [("Refund",27000,"original-order","user-a")])
        self.assertEqual(result["balances"],{"user-a":57000})


    def test_supplement_order_service_creates_distinct_servings_and_debits_exact_selected_price(self):
        docs=[]
        def document(values):
            doc=row(**values,name=f"synthetic-{len(docs)+1}")
            doc.insert=Mock(side_effect=lambda **_:docs.append(doc))
            return doc
        menu=Mock(return_value=32000)
        session=row(name="meal-a",status="Closed",date="2026-04-07")
        db=row(get_value=Mock(return_value=26000),set_value=Mock(),commit=Mock())
        api=functions("lunch_extensions/orders.py",{"_create_supplement_orders_unlocked","require_supplement_quantity",
                     "_require_direct_supplement_session"},
            {"frappe":row(throw=throw,get_doc=document,db=db),"MAX_SUPPLEMENT_QUANTITY":50,
             "get_session_or_throw":Mock(return_value=session),"_require_active_user":Mock(return_value=row(name="user-a")),
             "get_session_menu_price":menu,"_lock_wallets":Mock(),"_meal_datetime":Mock(return_value="2026-04-07 00:00:01"),
             "flt":float})
        result=api["_create_supplement_orders_unlocked"](session="meal-a",menu_item="meal-second",zalo_user="user-a",
                                                          quantity=2,description="synthetic supplement")
        menu.assert_called_once_with("meal-a","meal-second")
        self.assertEqual(len(result["orders"]),2)
        self.assertEqual(len({d.name for d in result["orders"]}),2)
        self.assertEqual([(o.zalo_user,o.menu_item,o.is_active) for o in result["orders"]],
                         [("user-a","meal-second",1),("user-a","meal-second",1)])
        self.assertEqual([(t.reference,t.type,t.amount) for t in result["transactions"]],
                         [(o.name,"Pay",-32000) for o in result["orders"]])
        self.assertEqual(sum(t.amount for t in result["transactions"]),-64000)
        db.set_value.assert_not_called()
        db.commit.assert_not_called()

    def test_effective_pay_requires_one_negative_original_and_no_existing_active_refund(self):
        sql=Mock()
        api=functions("lunch_extensions/orders.py",{"get_effective_order_pay"},
                      {"frappe":row(throw=throw,db=row(sql=sql)),"flt":float})
        order=row(name="order-a",zalo_user="user-a")
        for rows in ([row(name="refund")],[]):
            sql.reset_mock()
            sql.side_effect=[rows] if rows else [[],[]]
            with self.assertRaises(ValidationError):
                api["get_effective_order_pay"](order)
        for invalid in ([row(name="pay1",amount=-32000),row(name="pay2",amount=-32000)], [row(name="pay1",amount=0)]):
            sql.side_effect=[[],invalid]
            with self.assertRaises(ValidationError):
                api["get_effective_order_pay"](order)
        original=row(name="pay0",amount=-27000)
        sql.side_effect=[[],[original]]
        self.assertEqual(api["get_effective_order_pay"](order),original)
        self.assertEqual(sql.call_args.args[1],("order-a","user-a"))
