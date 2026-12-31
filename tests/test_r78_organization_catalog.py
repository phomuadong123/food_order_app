"""R78 catalogue business contracts; native migration and browser separate."""
import ast
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import types
import unicodedata
import unittest
from unittest import mock
from zipfile import ZipFile,BadZipFile
from xml.etree.ElementTree import ParseError
from openpyxl import Workbook,load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from food_order_app import person_names
from food_order_app.pagination import query_page
from food_order_app.vptutq_events import domain as d

ROOT=Path(__file__).resolve().parents[1]/"food_order_app"
class Denied(Exception):pass
class Row(dict):
    __getattr__=dict.get
    __setattr__=dict.__setitem__

def load_catalog(frappe=None,access=None,auth=None):
    def deny(*args):raise Denied()
    frappe=frappe or types.SimpleNamespace(db=mock.Mock(),local=types.SimpleNamespace(request=None),flags=types.SimpleNamespace(),throw=deny)
    access=access or types.SimpleNamespace(no_store=lambda:None,role=lambda u:u.roles)
    auth=auth or types.SimpleNamespace(_deny=deny,current=mock.Mock(),csrf_value=mock.Mock(return_value="csrf"),require_post=mock.Mock())
    src=ROOT/"organization_catalog.py"
    tree=ast.parse(src.read_text(encoding="utf8"));tree.body=[n for n in tree.body if not isinstance(n,(ast.Import,ast.ImportFrom))]
    for n in tree.body:
        if isinstance(n,ast.FunctionDef):n.decorator_list=[]
    ctx=dict(globals(),frappe=frappe,access=access,dashboard_auth=auth,production_origin=lambda:"https://example.test")
    exec(compile(tree,str(src),"exec"),ctx)
    return types.SimpleNamespace(**{k:v for k,v in ctx.items() if not k.startswith("__")})

class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.org=load_catalog();self.rows={
          "A":Row(name="A",agency_code="A",agency_name="Agency A",catalog_kind=None,parent_agency=None,active=1),
          "B":Row(name="B",agency_code="B",agency_name="Agency B",catalog_kind="Agency",parent_agency=None,active=1),
          "U":Row(name="U",agency_code="U",agency_name="Unit A",catalog_kind="Unit",parent_agency="A",active=1),
          "D":Row(name="D",agency_code="D",agency_name="Dept A",catalog_kind="Department",parent_agency="U",active=1),
          "DA":Row(name="DA",agency_code="DA",agency_name="Direct dept",catalog_kind="Department",parent_agency="A",active=1),
          "X":Row(name="X",agency_code="X",agency_name="Invalid dept",catalog_kind="Department",parent_agency="D",active=1),
          "OFF":Row(name="OFF",agency_code="OFF",agency_name="Inactive",catalog_kind="Agency",parent_agency=None,active=0)}
        self.titles={"P":Row(name="P",position_code="P",position_name="Role title",active=1)}
        self.org.frappe.db.get_value.side_effect=lambda table,name,*args,**kw:(self.titles if table==self.org.TITLE else self.rows).get(name)
        self.org.frappe.db.sql.return_value=list(self.rows.values())
    def path(self,agency="A",unit="U",department="D",position="P"):
        return dict(agency_id=agency,unit_id=unit,department_id=department,position_id=position)
    def test_exact_hierarchy_and_title_no_authority(self):
        current=self.org.assignment(self.path(),lock=True)
        self.assertEqual(current,{"agency_ref":"A","unit_ref":"U","department_ref":"D","job_title_ref":"P","organization":"Agency A","unit":"Unit A","department":"Dept A","position":"Role title"})
        self.assertEqual(self.org.assignment(self.path(unit="",department="DA"))["department_ref"],"DA")
        self.assertEqual(self.org.assignment(self.path(agency="",unit="U"))["agency_ref"],"A")
        self.assertEqual(self.org.assignment(self.path(agency="",unit="",department=""))["position"],"Role title")
        self.assertTrue(all(c.kwargs["for_update"] for c in self.org.frappe.db.get_value.call_args_list[:7]))
        for bad in (self.path(agency="B"),self.path(unit="",department="D"),self.path(department="X"),self.path(agency="OFF",unit="",department=""),self.path(position="unknown"),dict(self.path(),role="Admin")):
            with self.subTest(bad=bad),self.assertRaises(self.org.Invalid):self.org.assignment(bad)
    def test_case_insensitive_database_lookup_cannot_accept_noncanonical_ids(self):
        self.org.frappe.db.get_value.side_effect=lambda table,name,*args,**kw:(self.titles if table==self.org.TITLE else self.rows).get(name.upper())
        for wrong in (self.path("a"),self.path(unit="u"),self.path(department="d"),self.path(position="p")):
            with self.assertRaises(self.org.Invalid):self.org.assignment(wrong)
        self.assertEqual(self.org.assignment(self.path())["agency_ref"],"A")
        self.assertEqual(self.org.organization_provenance({"agency_name":"Phòng cũ"},native=True),"Chưa phân loại (nhãn cũ)")
        self.assertEqual(self.org.organization_provenance({"agency_name":"Cơ quan mới","agency_ref":"A"},native=True),"Theo danh mục")
        self.assertEqual(self.org.organization_provenance({}),"")
    def test_legacy_preserved_and_explicit_clear(self):
        before={"catalog":self.path("","","",""),"organization":"Old org","unit":"Old unit","department":"Old dept","position":"Old title"}
        unchanged=self.org.assignment(self.path("","","",""),previous=before)
        self.assertEqual([unchanged[x] for x in ("organization","unit","department","position")],["Old org","Old unit","Old dept","Old title"])
        with self.assertRaises(self.org.Invalid):self.org.assignment(self.path("A","","",""),previous=before)
        selected=self.org.assignment(self.path("A","","",""),previous=before,clears=["unit_id","department_id"])
        self.assertEqual((selected["organization"],selected["unit"],selected["department"],selected["position"]),("Agency A","","","Old title"))
        for clears in (["agency_id"],["position_id","position_id"],["is_active"]):
            with self.assertRaises(self.org.Invalid):self.org.assignment(self.path("A","","",""),previous=before,clears=clears)
    def test_snapshot_flags_labels_and_bound_filters(self):
        current=self.org.current_profile_bits(Row(official_name="stale",department="stale"),self.org.assignment(self.path()))
        self.assertEqual(set(current["catalog_state"].values()),{"catalog"})
        self.assertEqual(self.org.public_bits({"position":"previous"})["catalog_state"],dict(agency_id="missing",unit_id="missing",department_id="missing",position_id="legacy"))
        frozen=self.org.snapshot_values(current)
        self.assertEqual(frozen,{"agency_ref":"A","unit_ref":"U","department_ref":"D","job_title_ref":"P","unit":"Unit A"})
        native=self.org.snapshot_values({**frozen,"agency_name":"Fixed","unit_name":"Old U","department_name":"Old D"},native=True)
        self.assertEqual((native["unit_name"],native["department_name"]),("Old U","Old D"))
        f=self.org.filters("A","U","D","P","missing")
        sql,params=self.org.append_filters(f,alias="p",current=True)
        self.assertEqual(params,("A","U","D","P"));self.assertIn("COALESCE(j.position_name,p.position",sql)
        self.assertIn("BINARY p.agency_ref=BINARY %s",sql)
        self.assertNotIn(" OR BINARY",sql)
        for alias in ("u","p; DELETE"):
            with self.assertRaises(ValueError):self.org.conditions(f,alias=alias)
        with self.assertRaises(Denied):self.org.filters(metadata_status="anything")
    def book(self,rows):
        book=Workbook();book.remove(book.active)
        for tab,kind,headers in self.org.SHEETS:
            ws=book.create_sheet(tab);ws.append(headers[:1]+headers[2:] if kind=="Unit" else headers)
            for row in rows.get(kind,[]):ws.append(row)
        out=BytesIO();book.save(out);return out.getvalue()
    def test_excel_template_and_non_destructive_plan(self):
        tpl=load_workbook(BytesIO(self.org._xlsx_bytes()));self.assertEqual(tpl.sheetnames,[s[0] for s in self.org.SHEETS]);self.assertTrue(all(sheet.max_row==1 and sheet.cell(1,1).comment for sheet in tpl));tpl.close()
        raw=self.book({"Agency":[["A","Agency A","",""],["A","Agency A","",""]],"Unit":[["A","U","Unit A","",""]],"Department":[["A","U","D","Dept A","",""],["A","","DA","Direct","",""]],"Position":[["P","Role title",""]]})
        rows=self.org.parse_workbook(raw);plan=self.org.plan(rows,[])
        self.assertTrue(plan["valid"]);self.assertEqual(plan["counts"],dict(New=5,Unchanged=0,Duplicate=1,Conflict=0,Invalid=0))
        existing=[dict(x,active=True,native_id=x["code"],parent_native_id="") for x in plan["new"]]
        self.assertEqual(self.org.plan(rows,existing)["counts"]["Unchanged"],5)
        changed=self.org.parse_workbook(self.book({"Agency":[["A","Renamed","",""]]}))
        self.assertFalse(self.org.plan(changed,existing)["valid"])
        existing[0]["active"]=False;self.assertFalse(self.org.plan(rows,existing)["valid"])
        self.assertFalse(self.org.plan(self.org.parse_workbook(self.book({"Unit":[["missing","U","Unit","",""]]})),[])["valid"])
    def test_excel_formula_bad_hierarchy_duplicate_and_bad_zip(self):
        raw=self.book({"Agency":[["A","=1+1","",""],["bad code","Name","",""],["B","Name","",""]],"Unit":[["B","U","Unit","",""]],"Department":[["B","missing","D","Dept","",""]]})
        plan=self.org.plan(self.org.parse_workbook(raw),[])
        self.assertEqual(plan["counts"]["Invalid"],3);self.assertFalse(plan["valid"])
        for bad in (b"not zip",b"",b"x"*(self.org.MAX_FILE+1)):
            with self.assertRaises(self.org.Invalid):self.org.parse_workbook(bad)
        dup=self.book({"Agency":[["A","Name","",""],["a","Other","",""]]})
        self.assertEqual(self.org.plan(self.org.parse_workbook(dup),[])["counts"]["Conflict"],1)
    def test_preview_digest_binds_actor_bytes_and_snapshot(self):
        raw=self.book({"Agency":[["A","Name","",""]]});rows=self.org.parse_workbook(raw)
        a=self.org._preview(Row(name="A"),raw,rows,[]);b=self.org._preview(Row(name="B"),raw,rows,[])
        c=self.org._preview(Row(name="A"),raw+b"x",rows,[])
        existing=[dict(a["new"][0],native_id="existing",active=True,parent_native_id="")]
        z=self.org._preview(Row(name="A"),raw,rows,existing)
        self.assertEqual(len({a["preview_digest"],b["preview_digest"],c["preview_digest"],z["preview_digest"]}),4)
    def test_import_role_origin_and_csrf(self):
        o=self.org
        auth=o.dashboard_auth
        request=types.SimpleNamespace(method="GET",headers={})
        o.frappe.local.request=request
        auth.current.return_value=Row(user=Row(roles="User"));self.assertEqual(o._actor().roles,"User")
        with self.assertRaises(Denied):o._actor(admin=True)
        request.headers={"Origin":"https://evil.test"}
        with self.assertRaises(Denied):o._actor()
        request.headers={};auth.csrf_value.return_value=None
        with self.assertRaises(Denied):o._actor()
        auth.csrf_value.return_value="csrf";auth.current.return_value=Row(user=Row(roles="Admin"));self.assertEqual(o._actor(admin=True).roles,"Admin")
        # Exact multipart fields, size, prior CSRF and business Admin guard.
        raw=self.book({"Agency":[["A","Name","",""]]})
        form={"dashboard_csrf":["csrf"],"csrf_token":["frappe"]}
        o.frappe.local.request=types.SimpleNamespace(method="POST",path="/api/method/food_order_app.organization_catalog.preview_import",args={},mimetype="multipart/form-data",content_length=len(raw)+500,form=types.SimpleNamespace(to_dict=lambda **k:form),files=types.SimpleNamespace(to_dict=lambda **k:{"file":[types.SimpleNamespace(filename="synthetic.xlsx",stream=BytesIO(raw))]}))
        auth.require_post.return_value=Row(user=Row(name="A",roles="User"))
        with self.assertRaises(Denied):o._import_request()
        auth.require_post.return_value=Row(user=Row(name="A",roles="Admin"))
        self.assertEqual(o._import_request()[1],raw)
        del form["csrf_token"]  # Dashboard CSRF remains mandatory even for Frappe Guest.
        self.assertEqual(o._import_request()[1],raw)
        del form["dashboard_csrf"]
        with self.assertRaises(Denied):o._import_request()
        form["dashboard_csrf"]=["csrf"]
        form["role"]=["Admin"]
        with self.assertRaises(Denied):o._import_request()

    def test_apply_rechecks_preview_and_only_inserts_exact_new_nodes(self):
        import sys
        o=self.org;ns=o.apply_import.__globals__
        raw=self.book({"Agency":[["A","Agency","",""]],"Unit":[["A","U","Unit","",""]],"Department":[["A","U","D","Department","",""]],"Position":[["P","Position",""]]})
        rows=o.parse_workbook(raw);actor=Row(name="ADM",roles="Admin")
        digest=o._preview(actor,raw,rows,[])["preview_digest"]
        current=[];inserted=[];audit=[];locks=[]
        def get_doc(values):
            def insert(**kwargs):
                self.assertEqual(kwargs,{"ignore_permissions":True});inserted.append(dict(values));return Row(name="id-"+(values.get("agency_code") or values["position_code"]))
            return types.SimpleNamespace(insert=insert)
        o.frappe.get_doc=get_doc
        ns["_import_request"]=lambda **kw:(actor,raw,rows,digest)
        ns["_catalog_snapshot"]=lambda **kw:list(current)
        ns["lock_catalog"]=lambda:locks.append(True)
        fake=types.ModuleType("food_order_app.lunch_extensions.audit");fake.write_audit=lambda **kw:audit.append(kw)
        with mock.patch.dict(sys.modules,{fake.__name__:fake}):
            # Concurrent changed catalogue: preview is stale, no insertion.
            current.append(dict(kind="Agency",code="X",label="Existing",agency_code="",unit_code="",abbreviation="",notes="",active=True,native_id="id-X",parent_native_id=""))
            with self.assertRaises(Denied):o.apply_import()
            self.assertEqual(inserted,[])
            current.clear();result=o.apply_import()
            self.assertEqual(result["created"],4);self.assertEqual(len(locks),2)
            self.assertEqual([x.get("parent_agency") for x in inserted[:3]],[None,"id-A","id-U"])
            self.assertEqual([x["doctype"] for x in inserted],[o.AGENCY,o.AGENCY,o.AGENCY,o.TITLE]);self.assertEqual(len(audit),1)
            self.assertNotIn("id-",json.dumps(result));self.assertNotIn("raw",json.dumps(audit))
            for x in o._preview(actor,raw,rows,[])["new"]:current.append(dict(x,active=True,native_id="id-"+x["code"],parent_native_id=""))
            with self.assertRaises(Denied):o.apply_import() # exact old digest cannot be reused
            self.assertEqual(len(inserted),4)
            new_digest=o._preview(actor,raw,rows,current)["preview_digest"]
            ns["_import_request"]=lambda **kw:(actor,raw,rows,new_digest)
            self.assertEqual(o.apply_import()["created"],0)
            self.assertEqual(len(inserted),4)
    def test_excel_limits_macro_external_and_archive(self):
        raw=self.book({"Agency":[["A","Name","",""]]})
        for extra,payload in (("xl/vbaProject.bin",b"not executable"),("xl/externalLinks/externalLink1.xml",b"<x/>"),("huge.bin",b"X"*(self.org.MAX_UNZIP+1))):
            output=BytesIO(raw)
            from zipfile import ZIP_DEFLATED
            with ZipFile(output,"a",compression=ZIP_DEFLATED) as z:z.writestr(extra,payload)
            with self.assertRaises(self.org.Invalid):self.org.parse_workbook(output.getvalue())
        too_many=self.book({"Agency":[["A"+str(i),"Name"+str(i),"",""] for i in range(self.org.MAX_ROWS+1)]})
        with self.assertRaises(self.org.Invalid):self.org.parse_workbook(too_many)
    def test_read_auth_anon_and_unrelated_role_and_no_private_projection(self):
        o=self.org;o.frappe.local.request=types.SimpleNamespace(method="GET",headers={},path="/api/method/food_order_app.organization_catalog.options",args=types.SimpleNamespace(to_dict=lambda **kw:{}))
        o.dashboard_auth.current.return_value=None
        with self.assertRaises(Denied):o.options()
        o.frappe.local.request.path="/api/method/food_order_app.organization_catalog.template"
        with self.assertRaises(Denied):o.template()
        o.dashboard_auth.current.return_value=Row(user=Row(roles="Kitchen"))
        with self.assertRaises(Denied):o.template()
        o.dashboard_auth.current.return_value=Row(user=Row(roles="Admin"))
        o.frappe.local.request.path="/api/method/food_order_app.organization_catalog.options"
        o.frappe.local.request.args=types.SimpleNamespace(to_dict=lambda **kw:{"kind":["agency","position"]})
        with self.assertRaises(Denied):o.options()
        o.frappe.local.request.args=types.SimpleNamespace(to_dict=lambda **kw:{"actor":["foreign"]})
        with self.assertRaises(Denied):o.options()
        # Metadata projection is a fixed allowlist no matter what raw object has.
        row={"organization":"Agency","unit":"Unit","position":"Title","department":"Dept","phone":"secret-phone","email":"secret-mail","ethnicity":"secret-ethnic","gender":"secret-gender","date_of_birth":"secret-dob","zalo_id":"private-zalo"}
        result=o.public_bits(row);self.assertFalse(any(k in result for k in ("phone","email","ethnicity","gender","date_of_birth","zalo_id")))
        self.assertNotIn("secret",json.dumps(result));self.assertNotIn("private-zalo",json.dumps(result))
        # Directory's actual prior admin gate must remain, not generic profile access.
        api=(ROOT/"vptutq_events/api.py").read_text(encoding="utf8")
        source=ast.parse(api)
        directory=next(n for n in source.body if isinstance(n,ast.FunctionDef) and n.name=="directory")
        self.assertEqual(ast.unparse(directory.body[0]),"identity.read_user(admin_only=True)")
        report=(ROOT/"vptutq_events/reporting.py").read_text(encoding="utf8")
        for key in ("email","ethnicity","date_of_birth","gender"):
            self.assertNotIn('("'+key+'",',report)

if __name__=="__main__":unittest.main()
