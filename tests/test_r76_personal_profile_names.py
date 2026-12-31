"""Focused R76 profile/privacy/name contracts with actual source functions.

Native Frappe/MariaDB end-to-end and real browser are separate acceptance gates.
"""
import ast
from datetime import date, datetime
import json
from pathlib import Path
import re
import types
import unicodedata
import unittest

from food_order_app import person_names as names
from test_r78_organization_catalog import load_catalog

ROOT=Path(__file__).resolve().parents[1]


class Denied(Exception):
    pass


class Row(dict):
    __getattr__=dict.get


class Request:
    def __init__(self,method,path,form=None,args=None,headers=None):
        self.method=method;self.path=path;self.args=args or {};self.headers=headers or {}
        self.mimetype="application/x-www-form-urlencoded";self.content_length=300
        self.form=types.SimpleNamespace(to_dict=lambda **kw:form or {})


class DB:
    def __init__(self):
        self.data={
          "Zalo User Map":{"a":Row(name="a",real_name="",full_name="Nickname A",official_name="Cũ",department="Phòng A",roles="User",is_active=0,oa_follower=0,zalo_id="synthetic-account-a"),
                           "b":Row(name="b",real_name="Người B",full_name="Nickname B",official_name="",department="",roles="Admin",is_active=1,oa_follower=1,zalo_id="synthetic-account-b")},
          "VPTUTQ Guest Profile":{},
          "VPTUTQ Personal Profile":{}}
        self.writes=[]
    def get_value(self,table,key,fields,as_dict=False,for_update=False):
        if isinstance(key,dict):
            row=next((row for row in self.data[table].values() if all(row.get(k)==v for k,v in key.items())),None)
        else:row=self.data[table].get(key)
        if not row:return None
        return Row({k:row.get(k) for k in fields})
    def set_value(self,table,key,values):
        self.writes.append((table,key,dict(values)))
        self.data[table][key].update(values)
    def insert(self,entry):
        table=entry["doctype"];key=entry["zalo_user"]+"-sidecar"
        row=Row(name=key,**{k:v for k,v in entry.items() if k!="doctype"})
        self.data[table][key]=row;self.writes.append((table,key,dict(row)))
        return row


def load_service(db,principal):
    audit=[];ctx=types.SimpleNamespace(request=None)
    def fail(*args):raise Denied()
    auth=types.SimpleNamespace(_deny=fail,current=lambda:principal,csrf_value=lambda p,r:"csrf" if p else None,
          require_post=lambda token:principal if principal is not None and token=="csrf" else fail())
    frappe=types.SimpleNamespace(db=db,local=ctx,flags=types.SimpleNamespace(),throw=fail,
        get_doc=lambda entry:types.SimpleNamespace(insert=lambda **kwargs:db.insert(entry)),
        sessions=types.SimpleNamespace(get_csrf_token=lambda:"frappe-csrf"))
    def parse(value):
        def pairs(items):
            out={}
            for k,v in items:
                if k in out:fail()
                out[k]=v
            return out
        return json.loads(value,object_pairs_hook=pairs)
    access=types.SimpleNamespace(no_store=lambda:None,role=lambda u:"",mark_native_handoff_document=lambda:True)
    q={"frappe":frappe,"auth":auth,"person_names":names,"access":access,"org":load_catalog(frappe,access,auth),"event_api":types.SimpleNamespace(parse_object=parse),
       "write_audit":lambda **kw:audit.append(kw),"date":date,"now_datetime":lambda:datetime(2026,12,29,12),
       "re":re,"unicodedata":unicodedata,"production_origin":lambda:"https://example.test"}
    tree=ast.parse((ROOT/"food_order_app/personal_profile.py").read_text(encoding="utf8"))
    tree.body=[n for n in tree.body if isinstance(n,(ast.Assign,ast.FunctionDef))]
    exec(compile(tree,"personal_profile.py","exec"),q)
    return q,ctx,audit


class NameTests(unittest.TestCase):
    def test_real_zalo_and_unknown_are_distinct(self):
        self.assertEqual(names.fields({"real_name":"  Họ Tên ","full_name":"Nick"})["display_name"],"Họ Tên")
        self.assertEqual(names.fields({"real_name":" ","full_name":"Nick"})["display_name"],"Tên Zalo: Nick")
        self.assertEqual(names.fields({})["name_source"],"unknown")
        self.assertEqual(names.actor({})["actor_name"],"Không ghi nhận người thực hiện")

    def test_frozen_source_not_guessed_from_current_or_text(self):
        legacy=Row(guest_name="Tên Zalo: X")
        self.assertEqual(names.snapshot(legacy)["name_source"],"historical")
        current={"real_name":"Người sửa tên","full_name":"Nick"}
        self.assertEqual(names.snapshot(legacy,current)["display_name"],"Người sửa tên")
        self.assertEqual(names.snapshot(legacy,current)["recorded_name"],"Tên ghi nhận trước đây: Tên Zalo: X")
        self.assertEqual(dict(legacy),{"guest_name":"Tên Zalo: X"})
        source=names.snapshot_values(names.fields({"real_name":"","full_name":"Nick"}))
        self.assertEqual(source,{"guest_name":"Nick","guest_name_source":"zalo"})
        self.assertEqual(names.snapshot(source)["display_name"],"Tên Zalo: Nick")

    def test_actor_snapshot_survives_name_change_and_legacy_is_explicit(self):
        frozen=json.dumps({"actor_name":"Tên cũ","actor_name_source":"real"})
        result=names.audit_name(frozen,linked=True,current_name="Tên mới",current_source="real")
        self.assertEqual(result,{"actor_name":"Tên cũ","actor_name_source":"real","actor_name_as_of":"recorded"})
        current=names.audit_name(None,linked=True,current_name="Tên mới",current_source="real")
        self.assertEqual(current["actor_name"],"Tên mới (tên hiện tại)")
        unknown=names.audit_name("{",linked=True,current_name=None,current_source="unknown")
        self.assertEqual(unknown["actor_name"],names.UNKNOWN_ACTOR)
        self.assertEqual(names.audit_name(frozen,linked=False,current_name="Tên Desk",current_source="native")["actor_name_as_of"],"current")
        self.assertEqual(names.transaction_description("Nạp tiền được duyệt bởi Tên A - Payment Request: PRIVATE-ID"),"Nạp tiền được duyệt bởi Tên A")

    def test_literal_excel_even_older_unsafe_names(self):
        from openpyxl import Workbook
        tree=ast.parse((ROOT/"food_order_app/vptutq_events/reporting.py").read_text(encoding="utf8"))
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="_append")
        namespace={};exec(compile(ast.Module(body=[node],type_ignores=[]),"reporting.py","exec"),namespace)
        ws=Workbook().active
        namespace["_append"](ws,["=Tên","+Tên","-Tên","@Tên"])
        self.assertEqual([c.value for c in ws[1]],["=Tên","+Tên","-Tên","@Tên"])
        self.assertTrue(all(c.data_type=="s" for c in ws[1]))
        daily=(ROOT/"food_order_app/excel/export.py").read_text(encoding="utf8")
        self.assertIn('ws.cell(row=ws.max_row,column=2).data_type="s"',daily)

    def test_native_automatic_and_legacy_are_distinct(self):
        self.assertEqual(names.recorded_actor(names.LEGACY_AUTOMATIC)["actor_name"],"Tự động")
        self.assertEqual(names.native_actor("Guest","Guest")["actor_name_source"],"unknown")
        self.assertEqual(names.native_actor("Administrator","Administrator")["actor_name_source"],"unknown")
        self.assertEqual(names.native_actor("account@example.invalid","Người thật")["actor_name_source"],"native")
        self.assertEqual(names.recorded_actor("Zalo: Nick (synthetic-map)")["actor_name_source"],"historical")
        self.assertNotIn("synthetic-map",names.recorded_actor("Zalo: Nick (synthetic-map)")["actor_name"])


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.db=DB();self.principal=types.SimpleNamespace(user=self.db.data["Zalo User Map"]["a"])
        self.q,self.ctx,self.audit=load_service(self.db,self.principal)
    def validate(self,val):return self.q["validate"](val,date(2026,12,29))

    def test_format_and_clear(self):
        v=self.validate({"real_name":"  Nguye\u0302̃n  A ","phone":"(+84) 912-345-678","email":"office@EXAMPLE.invalid",
              "gender":"Không muốn cung cấp","ethnicity":"Kinh","date_of_birth":"2000-02-29","organization":""})
        self.assertEqual(v["phone"],"+84912345678")
        self.assertEqual(v["email"],"office@example.invalid")
        self.assertEqual(v["real_name"],unicodedata.normalize("NFC","Nguye\u0302̃n A"))
        self.assertEqual(v["organization"],"")

    def test_reject_invalid_and_extra(self):
        for bad in ({"role":"Admin"},{"zalo_id":"b"},{"phone":"000000000"},{"email":"x@y"},{"email":"x..y@example.invalid"},
                    {"date_of_birth":"2026-02-30"},{"date_of_birth":"2026-12-30"},{"date_of_birth":"1899-12-31"},
                    {"gender":"invented"},{"real_name":"A\x00B"},{"real_name":"A\nB"},{"real_name":"12345"},{"real_name":"<b>Người A</b>"},{"phone":"+0000001"},{"phone":12345678},{},[]):
            with self.subTest(bad=bad),self.assertRaises(Denied):self.validate(bad)
        self.assertEqual(self.db.writes,[])

    def test_email_native_length_bound_and_unicode_names(self):
        valid="a"*64+"@"+"b"*63+"."+"c"*63+"."+"d"*61
        self.assertEqual(len(valid),254)
        self.assertEqual(self.validate({"email":valid})["email"],valid)
        with self.assertRaises(Denied):
            self.validate({"email":valid+"d"})
        p=ROOT/"food_order_app/food_order_app/doctype/vptutq_personal_profile/vptutq_personal_profile.json"
        fields=json.loads(p.read_bytes())["fields"]
        self.assertEqual(next(f for f in fields if f["fieldname"]=="email")["length"],254)
        self.assertEqual(self.validate({"real_name":"Nguyễn Thị O’Connor-Lê"})["real_name"],"Nguyễn Thị O’Connor-Lê")
        for bad in ("=Tên", "123", "<Người A>"):
            with self.assertRaises(Denied):self.validate({"real_name":bad})

    def test_r81_ethnicity_selection_clear_no_raw_or_inactive(self):
        self.q["org"].lock_catalog=lambda:None
        self.q["org"].ethnicity_record=lambda ref,**kw:{"name":ref,"ethnicity_name":"Kinh","active":int(ref=="eth-01")} if ref in ("eth-01","eth-off") else {}
        with self.assertRaises(Denied):self.q["save"](self.principal,{"ethnicity":"Tự nhập"})
        with self.assertRaises(Denied):self.q["save"](self.principal,{"ethnicity_ref":"eth-off"})
        result=self.q["save"](self.principal,{"ethnicity_ref":"eth-01"})
        self.assertEqual((result["ethnicity"],result["ethnicity_ref"],result["ethnicity_state"]),("Kinh","eth-01","catalog"))
        with self.assertRaises(Denied):self.q["save"](self.principal,{"ethnicity_ref":""})
        result=self.q["save"](self.principal,{"ethnicity_ref":"","ethnicity_clear":True})
        self.assertEqual((result["ethnicity"],result["ethnicity_ref"],result["ethnicity_state"]),("","","missing"))

    def test_own_write_no_privilege_no_private_log(self):
        other=dict(self.db.data["Zalo User Map"]["b"])
        authority={k:self.principal.user[k] for k in ("roles","is_active","oa_follower","zalo_id")}
        values={"real_name":"Họ và tên A","position":"Chức vụ","department":"Đơn vị A","organization":"Cơ quan A",
                "phone":"0912345678","email":"private@example.invalid","ethnicity":"Kinh","gender":"Nam","date_of_birth":"2001-01-01"}
        self.q["org"].lock_catalog=lambda:None
        self.q["org"].ethnicity_record=lambda ref,**kw:{"name":ref,"ethnicity_name":"Kinh","active":1} if ref=="eth-01" else {}
        selected={k:v for k,v in values.items() if k!="ethnicity"}|{"ethnicity_ref":"eth-01"}
        result=self.q["save"](self.principal,selected)
        for k,v in values.items():self.assertEqual(result[k],v)
        self.assertEqual((result["ethnicity_ref"],result["ethnicity_state"]),("eth-01","catalog"))
        self.assertEqual(result["name_source"],"real")
        self.assertEqual(other,self.db.data["Zalo User Map"]["b"])
        self.assertEqual(authority,{k:self.principal.user[k] for k in authority})
        self.assertEqual(self.principal.user.full_name,"Nickname A")
        self.assertEqual(self.audit[0]["actor_zalo_user"],"a")
        self.assertEqual(set(self.audit[0]["details"]["changed_fields"]),set(values))
        logged=json.dumps(self.audit,ensure_ascii=False)
        for key in ("phone","email","ethnicity","gender","date_of_birth"):
            self.assertNotIn(values[key],logged)
        public=self.db.data["VPTUTQ Guest Profile"]["a-sidecar"]
        self.assertFalse(set(public)&set(self.q["PRIVATE_FIELDS"]))
        self.assertEqual(self.q["save"](self.principal,{"real_name":""})["display_name"],"Tên Zalo: Nickname A")
        self.assertEqual(self.q["save"](self.principal,{"date_of_birth":""})["date_of_birth"],"")

    def test_get_post_route_csrf_and_foreign_payload(self):
        self.ctx.request=Request("GET","/api/method/food_order_app.dashboard.profile")
        data=self.q["get"]();self.assertNotIn("name",data);self.assertNotIn("zalo_id",data)
        self.ctx.request=Request("GET","/api/method/food_order_app.dashboard.profile",args={"actor":"b"})
        with self.assertRaises(Denied):self.q["get"]()
        for headers in ({"Origin":"https://foreign.example.invalid"},{"Sec-Fetch-Site":"cross-site"}):
            self.ctx.request=Request("GET","/api/method/food_order_app.dashboard.profile",headers=headers)
            with self.assertRaises(Denied):self.q["get"]()
        for form in (
          {"payload":['{"real_name":"x"}'],"dashboard_csrf":["wrong"],"csrf_token":["frappe-csrf"]},
          {"payload":['{"real_name":"x","zalo_user":"b"}'],"dashboard_csrf":["csrf"],"csrf_token":["frappe-csrf"]},
          {"payload":['{"real_name":"x","real_name":"y"}'],"dashboard_csrf":["csrf"],"csrf_token":["frappe-csrf"]},
          {"payload":['{"real_name":"x"}'],"dashboard_csrf":["csrf","other"],"csrf_token":["frappe-csrf"]}):
            self.ctx.request=Request("POST","/api/method/food_order_app.dashboard.save_profile",form)
            with self.assertRaises(Denied):self.q["post"]()
        self.assertEqual(self.db.writes,[])
        self.ctx.request=Request("POST","/api/method/food_order_app.dashboard.save_profile",
           {"payload":['{"real_name":"Tên mới"}'],"dashboard_csrf":["csrf"],"csrf_token":["frappe-csrf"]})
        self.assertEqual(self.q["post"]()["display_name"],"Tên mới")
        noauth,ctx,_=load_service(self.db,None)
        ctx.request=Request("GET","/api/method/food_order_app.dashboard.profile")
        with self.assertRaises(Denied):noauth["get"]()


class NativeAuditSourceTests(unittest.TestCase):
    def _function(self,path,name,namespace):
        tree=ast.parse((ROOT/path).read_text(encoding="utf8"))
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==name)
        exec(compile(ast.Module(body=[node],type_ignores=[]),path,"exec"),namespace)
        return namespace[name]

    def test_conference_recipient_invite_and_tracking_actual_function(self):
        calls=[];rows=[]
        def fetch(table,key,fields,**kwargs):
            calls.append((table,key));self.assertEqual((table,key),("Conference Invitation","synthetic-invite"))
            return Row(guest_name="Nick",guest_name_source="zalo")
        frappe=types.SimpleNamespace(db=types.SimpleNamespace(get_value=fetch),as_json=lambda obj:obj)
        access=types.SimpleNamespace(actor=lambda:"Zalo: Họ tên (synthetic-actor)",
                          profile=lambda key:Row(real_name="Họ tên quản trị",full_name="Nick 2") if key else None)
        ns={"frappe":frappe,"person_names":names,"access":access,"INVITE":"Conference Invitation","EVENT":"Conference Event",
            "_actor_witness":lambda actor:"real","_insert":lambda table,**kwargs:rows.append(kwargs) or kwargs}
        event=self._function("food_order_app/conference/api.py","_event",ns)
        row=event(Row(name="C"),"queued",{"recipient":"Tên Zalo: Nick"},"synthetic-invite")
        self.assertEqual(row["details"]["_recipient_name_source"],"zalo")
        row=event(Row(name="C"),"tracking",{"recipient":"Họ tên quản trị"},recipient_zalo_user="synthetic-recipient")
        self.assertEqual(row["details"]["_recipient_name_source"],"real")
        self.assertEqual(calls,[("Conference Invitation","synthetic-invite")])
        self.assertEqual(len(rows),2)

    def test_catalog_exact_link_current_name_and_manual_history(self):
        records=[
            Row(name="manual",full_name="Manual Name",zalo_user=None,zalo_verified=0,zalo_id=None),
            Row(name="linked",full_name="Stored Name",zalo_user="one",zalo_verified=1,zalo_id="synthetic-one"),
            Row(name="bad",full_name="Unmatched Name",zalo_user="two",zalo_verified=1,zalo_id="synthetic-other"),
            Row(name="pending",full_name="Pending Name",zalo_user="two",zalo_verified=0,zalo_id="synthetic-two"),
            Row(name="blank",full_name="Entered Name",zalo_user="three",zalo_verified=1,zalo_id="synthetic-three")]
        original=[dict(r) for r in records];calls=[]
        maps=[Row(name="one",zalo_id="synthetic-one",real_name="Current Name",full_name="Nick"),
              Row(name="two",zalo_id="synthetic-two",real_name="Do Not Reveal",full_name="Foreign Nick"),
              Row(name="three",zalo_id="synthetic-three",real_name="",full_name="Another Nick")]
        def get_all(table,**kwargs):
            if table=="Conference Guest":return records
            self.assertEqual(table,"Zalo User Map");calls.append(kwargs)
            self.assertEqual(kwargs["filters"],{"name":["in",["one","three","two"]]})
            self.assertEqual(kwargs["fields"],("name","zalo_id","real_name","full_name"))
            return maps
        office=[]
        f=types.SimpleNamespace(get_all=get_all,_dict=Row,whitelist=lambda **kw:lambda fn:fn)
        ns={"frappe":f,"access":types.SimpleNamespace(no_store=lambda:None,
            check_management=lambda role:office.append(role),MAP="Zalo User Map"),"person_names":names,
            "_check":lambda ok,msg:self.assertTrue(ok),"CATALOGS":{"guest":("Conference Guest",("guest_code","full_name"))}}
        catalog=self._function("food_order_app/conference/api.py","catalog",ns)
        out={r.name:r for r in catalog("guest")}
        self.assertEqual(office,["office"])
        self.assertEqual(out["linked"].display_name,"Current Name")
        self.assertEqual(out["linked"].full_name,"Stored Name")
        self.assertEqual(out["linked"].recorded_name_if_different,"Stored Name")
        for key,name in (("manual","Manual Name"),("bad","Unmatched Name"),("pending","Pending Name"),("blank","Entered Name")):
            self.assertEqual(out[key].display_name,name);self.assertEqual(out[key].name_source,"real")
        self.assertNotIn("Do Not Reveal",str(out));self.assertEqual(original,[dict(r) for r in records])
        self.assertEqual(len(calls),1)
        source=(ROOT/"food_order_app/conference/spreadsheets.py").read_text(encoding="utf8")
        self.assertIn('("full_name", "Họ và tên")',source)
        self.assertIn('("display_name",label) if field=="full_name"',source)

    def test_catalog_export_uses_preferred_name_literal_and_preserves_import_template(self):
        from io import BytesIO
        from openpyxl import Workbook,load_workbook
        row=Row(name="G",guest_code="G1",full_name="Manual Name",display_name="=Current Name",
            recorded_name_if_different="Manual Name",position="Member",agency="A",phone=None,active=1,notes="")
        original=dict(row)
        f=types.SimpleNamespace(whitelist=lambda **kw:lambda fn:fn,response={})
        def catalog(kind):
            return [row] if kind=="guest" else [Row(name="A",agency_code="A1",agency_name="Agency")]
        ns={"frappe":f,"api":types.SimpleNamespace(catalog=catalog,conferences=None,service_plan=None,daily_totals=None,
              _check=lambda ok,msg:self.assertTrue(ok)),
            "access":types.SimpleNamespace(no_store=lambda:None,check_management=lambda role:self.assertEqual(role,"office")),
            "Workbook":Workbook,"BytesIO":BytesIO,"UNIT":"VPTUTQ"}
        tree=ast.parse((ROOT/"food_order_app/conference/spreadsheets.py").read_text(encoding="utf8"))
        selected=[node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name in
            ("_display","_sheet","export_xlsx") or isinstance(node,ast.Assign)
            and any(isinstance(t,ast.Name) and t.id in ("AGENCY_COLUMNS","GUEST_COLUMNS","COLUMNS") for t in node.targets)]
        exec(compile(ast.Module(body=selected,type_ignores=[]),"spreadsheets.py","exec"),ns)
        ns["export_xlsx"]("guest")
        book=load_workbook(BytesIO(f.response["filecontent"]));ws=book.active
        self.assertEqual(ws["B2"].value,"Họ và tên")
        self.assertEqual((ws["B3"].value,ws["B3"].data_type),("=Current Name","s"))
        self.assertEqual(ws.cell(3,ws.max_column).value,"Manual Name")
        self.assertEqual(dict(row),original)
        ns["export_xlsx"]("guest_template")
        book=load_workbook(BytesIO(f.response["filecontent"]));ws=book.active
        self.assertEqual(ws.max_column,len(ns["GUEST_COLUMNS"]))
        self.assertEqual(ws["B2"].value,"Họ và tên")
        self.assertEqual(ns["GUEST_COLUMNS"][1],("full_name","Họ và tên"))

    def test_event_audit_current_frozen_automatic_and_unknown(self):
        rows=[Row(name="old",action="A",creation="T",details="{}",actor_zalo="a",real_name="New Name",full_name="Nick"),
            Row(name="recorded",action="A",creation="T",details=json.dumps({"_actor":{"actor_name":"Old Name","actor_name_source":"real"}}),actor_zalo="a",real_name="New Name",full_name="Nick"),
            Row(name="auto",action="A",creation="T",details=json.dumps({"_actor":{"actor_name":names.AUTOMATIC,"actor_name_source":"automatic"}}),actor_zalo=None,real_name=None,full_name=None),
            Row(name="unknown",action="A",creation="T",details="{",actor_zalo=None,real_name=None,full_name=None)]
        ns={"identity":types.SimpleNamespace(read_user=lambda **kw:self.assertEqual(kw,{"admin_only":True})),
            "_event":lambda key:Row(name="E"),"a":types.SimpleNamespace(checked=lambda *x:(1,25,0),
                sql_page=lambda *x:(rows,{"page":1})),"d":types.SimpleNamespace(pagination=None),"json":json,"person_names":names}
        audit=self._function("food_order_app/vptutq_events/event_service.py","event_audit",ns)
        items={r["id"]:r for r in audit("E")["items"]}
        self.assertEqual(items["old"]["actor_name"],"New Name (tên hiện tại)")
        self.assertEqual(items["old"]["actor_name_as_of"],"current")
        self.assertEqual(items["recorded"]["actor_name"],"Old Name")
        self.assertEqual(items["recorded"]["actor_name_as_of"],"recorded")
        self.assertEqual(items["auto"]["actor_name"],names.AUTOMATIC)
        self.assertEqual(items["auto"]["actor_name_as_of"],"recorded")
        self.assertEqual(items["unknown"]["actor_name"],names.UNKNOWN_ACTOR)
        self.assertFalse(any("_actor" in r["details"] for r in items.values()))

    def test_payment_processor_uses_current_name_label_not_frozen(self):
        rows=[Row(approved_at="2026-12-29 11:00:00",processor_name="Current",processor_name_source="real"),
              Row(approved_at="2026-12-29 11:00:00",processor_name=names.UNKNOWN_ACTOR,processor_name_source="unknown"),
              Row(approved_at=None,processor_name=None,processor_name_source="unknown")]
        def sql(statement,params,as_dict=False):
            return rows if as_dict else [(len(rows),)]
        f=types.SimpleNamespace(whitelist=lambda **kw:lambda fn:fn,db=types.SimpleNamespace(sql=sql),
            utils=types.SimpleNamespace(cint=int))
        ns={"frappe":f,"person_names":names,"get_zalo_user_data":lambda ident:Row(roles="Admin",name="u",real_name="Admin"),
            "_verified_payment_id":lambda value:value,"strict_web_enabled":lambda:True,"date":date}
        result=self._function("food_order_app/payment.py","get_payment_requests",ns)("synthetic")
        self.assertEqual(result["data"][0]["processor_name"],"Current (tên hiện tại)")
        self.assertEqual(result["data"][0]["processor_name_as_of"],"current")
        self.assertEqual(result["data"][1]["processor_name"],names.UNKNOWN_ACTOR)
        self.assertEqual(result["data"][1]["processor_name_as_of"],"unknown")
        self.assertIsNone(result["data"][2]["processor_name"])
        self.assertNotIn("processor_name_as_of",result["data"][2])

    def test_new_daily_audit_captures_human_witness_without_ids_in_details(self):
        docs=[]
        def lookup(table,name,fields,**kwargs):
            self.assertEqual((table,name),("Zalo User Map","synthetic-actor"))
            return Row(real_name="Tên thật",full_name="Zalo Nick")
        frappe=types.SimpleNamespace(session=types.SimpleNamespace(user="Guest"),
            db=types.SimpleNamespace(get_value=lookup),get_doc=lambda row:types.SimpleNamespace(insert=lambda **kwargs:docs.append(row)))
        ns={"frappe":frappe,"person_names":names,"json":json,"now":lambda:"2026-12-29 12:00:00"}
        write=self._function("food_order_app/lunch_extensions/audit.py","write_audit",ns)
        write(action="Approved",outcome="Succeeded",actor_zalo_user="synthetic-actor",details={"quantity":1})
        detail=json.loads(docs[0]["details"])
        self.assertEqual(detail["_actor"],{"actor_name":"Tên thật","actor_name_source":"real"})
        self.assertEqual(detail["quantity"],1)
        self.assertNotIn("synthetic-actor",docs[0]["details"])
        self.assertEqual(docs[0]["actor_zalo_user"],"synthetic-actor")


if __name__=="__main__":
    unittest.main()
