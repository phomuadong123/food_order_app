"""R81 shared masters, strict pure boundary tests; native DB/browser remains separate."""
import ast
from io import BytesIO
import json
import re
from pathlib import Path
import types
import unittest
from unittest import mock
from openpyxl import Workbook,load_workbook
from food_order_app import person_names
from food_order_app.vptutq_events import domain
from food_order_app.pagination import query_page
from test_r78_organization_catalog import load_catalog,Denied,Row

ROOT=Path(__file__).resolve().parents[1]/"food_order_app"

def load_master(org):
    tree=ast.parse((ROOT/"organization_master.py").read_text(encoding="utf8"))
    tree.body=[n for n in tree.body if not isinstance(n,(ast.Import,ast.ImportFrom))]
    ctx=dict(globals(),org=org,frappe=org.frappe,dashboard_auth=org.dashboard_auth,access=org.access,events=types.SimpleNamespace(post_payload=mock.Mock()))
    exec(compile(tree,"organization_master.py","exec"),ctx)
    return ctx

def row(kind="Agency",id="A",code="A",parent="",parent_kind="",grand_id="",active=1):
    return dict(id=id,code=code,label="Tên",abbreviation="",notes="",active=active,native_kind=kind,parent_id=parent,parent_label="Cha" if parent else "",grand_label="Ông" if grand_id else "",parent_kind=parent_kind,grand_id=grand_id)

class MasterTests(unittest.TestCase):
    def setUp(self):
        self.o=load_catalog();self.m=load_master(self.o);self.actor=Row(name="admin",roles="Admin")
        self.m["_audit"]=mock.Mock()
        self.o.lock_catalog=mock.Mock()
        self.m["_descendants"]=mock.Mock(return_value=False)
        self.m["_usage"]=mock.Mock(return_value=4)

    def test_exact_get_admin_and_post_route_role_guards(self):
        call=self.o.frappe.local
        class Args:
            def to_dict(self,**kw):return {}
        path="/api/method/food_order_app.organization_catalog.manage_list"
        call.request=types.SimpleNamespace(method="GET",headers={"Sec-Fetch-Site":"same-origin"},path=path,args=Args())
        self.o.dashboard_auth.current.return_value=types.SimpleNamespace(user=Row(name="U",roles="User"))
        with self.assertRaises(Denied):self.o._actor(admin=True,route="manage_list")
        self.o.dashboard_auth.current.return_value=types.SimpleNamespace(user=self.actor)
        self.assertEqual(self.o._actor(admin=True,route="manage_list"),self.actor)
        self.o.dashboard_auth.csrf_value.return_value=None
        with self.assertRaises(Denied):self.o._actor(admin=True,route="manage_list")
        call.request.path="/api/method/food_order_app.organization_catalog.save_item"
        self.m["events"].post_payload.return_value=(Row(name="U",roles="User"),{})
        with self.assertRaises(Denied):self.m["post_request"]("save_item")
        self.m["events"].post_payload.return_value=(self.actor,{})
        self.assertEqual(self.m["post_request"]("save_item"),(self.actor,{}))
        self.m["events"].post_payload.assert_called_with(admin_only=True)
        with self.assertRaises(Denied):self.m["post_request"]("set_item_state")

    def test_existing_inactive_refs_never_assigned_to_new_person(self):
        rows={"A":Row(name="A",agency_code="A",agency_name="Inactive",active=0,catalog_kind="Agency",parent_agency=None)}
        self.o.frappe.db.get_value.side_effect=lambda table,id,*a,**kw:rows.get(id)
        payload={"agency_id":"A","unit_id":"","department_id":"","position_id":""}
        old={"catalog":payload,"organization":"Inactive recorded","unit":"","department":"","position":""}
        self.assertEqual(self.o.assignment(payload,previous=old)["organization"],"Inactive recorded")
        with self.assertRaises(self.o.Invalid):self.o.assignment(payload)
        bits=self.o.current_profile_bits({},{"agency_ref":"A","organization":"Inactive recorded"})
        self.assertEqual(bits["catalog_state"]["agency_id"],"inactive")

    def test_master_five_schema_and_private_link(self):
        jsonpath=ROOT/"food_order_app"/"doctype"
        new=json.loads((jsonpath/"vptutq_ethnicity"/"vptutq_ethnicity.json").read_bytes())
        self.assertEqual(new["permissions"],[{"role":"System Manager","read":1}])
        self.assertEqual(new["autoname"],"hash")
        self.assertTrue(next(x for x in new["fields"] if x["fieldname"]=="ethnicity_code")["unique"])
        profile=json.loads((jsonpath/"vptutq_personal_profile"/"vptutq_personal_profile.json").read_bytes())
        f=next(x for x in profile["fields"] if x["fieldname"]=="ethnicity_ref")
        self.assertEqual((f["fieldtype"],f["options"],f.get("reqd",0),f.get("default")) ,("Link","VPTUTQ Ethnicity",0,None))
        self.assertEqual(self.m["KINDS"],("agency","unit","department","position","ethnicity"))

    def test_management_list_sql_exact_kind_status_and_parent(self):
        self.o.tree_nodes=lambda: {
            "A":{"name":"A","catalog_kind":"Agency","parent_agency":None},
            "U":{"name":"U","catalog_kind":"Unit","parent_agency":"A"},
            "D":{"name":"D","catalog_kind":"Department","parent_agency":"U"}}
        q,args=self.m["_query"]("department","A","U","inactive","%")
        self.assertIn("BINARY n.name=BINARY %s",q)
        self.assertIn("COALESCE(n.active,0)=%s",q)
        self.assertEqual(args[-2:],("D",0))
        q,args=self.m["_query"]("ethnicity","","","all","Kinh")
        self.assertIn("tabVPTUTQ Ethnicity",q);self.assertNotIn("tabVPTUTQ Personal Profile",q)
        for kind,a,u in [("position","A",""),("ethnicity","","U"),("agency","A","")]:
            with self.assertRaises(Denied):self.m["_query"](kind,a,u,"all","")
        with self.assertRaises(Denied):self.m["_query"]("agency","","","bogus","")

    def test_ethnicity_master_has_no_person_usage(self):
        item=self.m["_present"](row("Ethnicity","E","01"))
        self.assertEqual(item["kind"],"ethnicity")
        self.assertNotIn("usage_count",item)
        self.m["_usage"].assert_not_called()
        self.assertEqual(self.m["_present"](row())["usage_count"],4)

    def test_exact_revision_and_immutable_code_parent(self):
        old=row("Unit","U","U","A","Agency")
        self.m["_row_by_id"]=mock.Mock(return_value=old)
        self.o._node=lambda x:{"name":"A","catalog_kind":"Agency","parent_agency":None,"agency_name":"Agency"} if x=="A" else {}
        rev=self.m["_revision"](old)
        for body in (dict(kind="unit",id="U",revision="bad",code="U",label="Mới",agency_id="A"),dict(kind="unit",id="U",revision=rev,code="NEW",label="Mới",agency_id="A"),dict(kind="unit",id="U",revision=rev,code="U",label="Mới",agency_id="B")):
            with self.assertRaises(Denied):self.m["save"](self.actor,body)
        self.o.frappe.db.set_value.assert_not_called()

    def test_create_each_kind_and_manual_edit_no_authority_fields(self):
        for kind in self.m["KINDS"]:
            with self.subTest(kind=kind):
                base=row(kind.title(),"NEW","CODE")
                self.m["_row_by_id"]=mock.Mock(return_value=base)
                self.m["_parent"]=mock.Mock(return_value="")
                self.m["_uniqueness"]=mock.Mock()
                self.o.frappe.get_doc=mock.Mock(return_value=types.SimpleNamespace(insert=lambda **kw:Row(name="NEW")))
                result=self.m["save"](self.actor,dict(kind=kind,code="CODE",label="Tên"))
                self.assertTrue(result["created"]);self.assertEqual(result["item"]["kind"],kind)
                values=self.o.frappe.get_doc.call_args.args[0]
                self.assertEqual(values["active"],1)
                self.assertFalse(set(values)&{"roles","zalo_user","oa_follower","wallet","is_active"})
        with self.assertRaises(Denied):self.m["save"](self.actor,dict(kind="agency",code="C",label="X",roles="Admin"))

    def test_duplicate_code_across_hierarchy_and_sibling_labels(self):
        self.o.frappe.db.sql.return_value=[dict(name="A",code="CQ01",label="Cơ quan",kind="Agency",parent=""),dict(name="U",code="DV01",label="Đơn vị",kind="Unit",parent="A")]
        for kind,code,label,parent in [("unit","cq01","X","A"),("agency","CQ02","cơ quan",""),("unit","DV02","đơn vị","A")]:
            with self.assertRaises(Denied):self.m["_uniqueness"](kind,"",code,label,parent)
        self.m["_uniqueness"]("unit","","DV02","Đơn vị","B")

    def test_active_descendants_block_deactivate_and_state_no_delete(self):
        r=row();self.m["_row_by_id"]=mock.Mock(return_value=r);self.m["_descendants"].return_value=True
        req={"kind":"agency","id":"A","revision":self.m["_revision"](r),"active":False}
        with self.assertRaises(Denied):self.m["set_state"](self.actor,req)
        self.o.frappe.db.set_value.assert_not_called()
        self.m["_descendants"].return_value=False
        self.m["set_state"](self.actor,req)
        self.o.frappe.db.set_value.assert_called_once_with("Conference Agency","A","active",0)
        self.assertNotIn("delete_doc",(ROOT/"organization_master.py").read_text())

    def test_reactivate_revalidates_duplicate_and_legacy_text(self):
        r=row(active=0);self.m["_row_by_id"]=mock.Mock(return_value=r)
        req={"kind":"agency","id":"A","revision":self.m["_revision"](r),"active":True}
        self.o.frappe.db.sql.return_value=[dict(name="B",code=" a ",label="Khác",kind="Agency",parent="")]
        with self.assertRaises(Denied):self.m["set_state"](self.actor,req)
        self.o.frappe.db.sql.return_value=[dict(name="B",code="B",label="  Tên  ",kind="Agency",parent="")]
        with self.assertRaises(Denied):self.m["set_state"](self.actor,req)
        self.o.frappe.db.set_value.assert_not_called()
        self.o.frappe.db.sql.return_value=[]
        self.m["set_state"](self.actor,req)
        self.o.frappe.db.set_value.assert_called_once_with("Conference Agency","A","active",1)

    def test_import_rejects_ambiguous_normalized_parent_and_unit(self):
        def record(kind,code,label,agency="",unit=""):
            return dict(kind=kind,code=code,label=label,agency_code=agency,unit_code=unit,abbreviation="",notes="")
        def existing(*args):
            r=record(*args);return dict(r,active=True,native_id=r["code"],parent_native_id="")
        # Last duplicate is deliberately exact spelling; a last-wins lookup
        # used to accept the child despite ambiguous normalized parent key.
        parent=existing("Agency","A","Agency")
        child=record("Unit","U","Unit","A")
        for code in ("a"," A "):
            bad=self.o.plan([child],[existing("Agency",code,"Legacy"),parent])
            self.assertFalse(bad["valid"]);self.assertEqual(bad["rows"][0]["reason"],"unknown_or_inactive_agency")
        # NFC composes the historical Kelvin sign into ASCII K; do not
        # resolve the exact-spelled last duplicate as an unambiguous parent.
        kelvin=existing("Agency","K","Legacy Kelvin")
        canonical=existing("Agency","K","Canonical")
        kchild=record("Unit","U","Unit","K")
        self.assertEqual(self.o.key("K"),self.o.key("K"))
        bad=self.o.plan([kchild],[kelvin,canonical])
        self.assertFalse(bad["valid"]);self.assertEqual(bad["rows"][0]["reason"],"unknown_or_inactive_agency")
        valid=self.o.plan([child],[parent]);self.assertTrue(valid["valid"]);self.assertEqual(valid["counts"]["New"],1)
        unit=existing("Unit","U","Unit","A")
        dept=record("Department","D","Dept","A","U")
        bad=self.o.plan([dept],[parent,existing("Unit","u","Old unit","A"),unit])
        self.assertFalse(bad["valid"]);self.assertEqual(bad["rows"][0]["reason"],"invalid_department_parent")
        self.assertTrue(self.o.plan([dept],[parent,unit])["valid"])
        # Native legacy Unicode code is invalid for a new input but must not
        # alias a valid ASCII code; normalized NFC still protects exact
        # historical Unicode names when checking duplicate labels.
        self.assertNotEqual(self.o.key("Ａ"),self.o.key("A"))

    def test_real_excel_5_and_legacy_4_add_only(self):
        book=Workbook();book.remove(book.active)
        for tab,kind,headers in self.o.SHEETS:
            sh=book.create_sheet(tab);sh.append(headers)
            if kind=="Position":sh.append(["01","Chức vụ",""])
            if kind=="Ethnicity":sh.append(["01","Dân tộc",""])
        a=BytesIO();book.save(a)
        p=self.o.plan(self.o.parse_workbook(a.getvalue()),[])
        self.assertTrue(p["valid"]);self.assertEqual(p["counts"]["New"],2)
        self.assertEqual({r["kind"] for r in p["new"]},{"Position","Ethnicity"})
        self.assertEqual([r["code"] for r in p["new"]],["01","01"])
        existing=[dict(x,active=False,native_id=x["code"],parent_native_id="") for x in p["new"]]
        self.assertFalse(self.o.plan(self.o.parse_workbook(a.getvalue()),existing)["valid"])
        book.remove(book["Dân tộc"]);a=BytesIO();book.save(a)
        self.assertEqual(len(self.o.parse_workbook(a.getvalue())),1)

    def test_export_literals_and_no_sensitive_fields(self):
        r=row("Ethnicity","E","01");r["label"]="=unsafe";self.o.frappe.db.sql.return_value=[r]
        data=self.m["export"]("ethnicity","","","all","");book=load_workbook(BytesIO(data))
        sh=book["Dân tộc"];self.assertEqual(sh["A2"].value,"01");self.assertEqual(sh["B2"].value,"=unsafe");self.assertEqual(sh["B2"].data_type,"s")
        self.assertEqual(sh.max_column,6)
        self.m["_usage"].assert_not_called()

    def test_legacy_agency_mutation_disabled_and_exact_gateway(self):
        text=(ROOT/"conference"/"api.py").read_text(encoding="utf8")
        self.assertIn('_check(kind!="agency","Vui lòng cập nhật tại Danh mục dùng chung.")',text)
        gateway=(ROOT/"public_gateway.py").read_text(encoding="utf8")
        for route in ("manage_list","manage_export","save_item","set_item_state"):
            self.assertIn("food_order_app.organization_catalog."+route,gateway)
        self.assertIn('"danh-muc-dung-chung"',gateway)

if __name__=="__main__":unittest.main()
