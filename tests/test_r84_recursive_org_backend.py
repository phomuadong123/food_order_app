"""Recursive catalogue invariants, source-only pure fake native boundary tests."""
from io import BytesIO
import unittest
from unittest import mock
from openpyxl import Workbook
from test_r78_organization_catalog import load_catalog, Denied, Row
from test_r81_shared_master import load_master, row

def node(name,kind,parent=None,active=1):
    return Row(name=name,agency_code=name,agency_name=name,catalog_kind=kind,parent_agency=parent,active=active)

def imported(kind,code,agency="",unit="",label=None):
    return dict(kind=kind,code=code,label=label or code,agency_code=agency,unit_code=unit,abbreviation="",notes="")

class RecursiveTests(unittest.TestCase):
    def setUp(self):
        self.o=load_catalog();self.m=load_master(self.o)
        self.nodes={r.name:r for r in (node("A","Agency"),node("B","Agency"),node("U","Unit","A"),node("V","Unit","U"),node("W","Unit","V"),node("D","Department","W"),node("DB","Department","B"),node("BAD","Unit","D"),node("C1","Unit","C2"),node("C2","Unit","C1"),node("OFF","Unit","A",0),node("HIDDEN","Unit","OFF"))}
        self.o.frappe.db.get_value.side_effect=lambda table,name,*a,**k:self.nodes.get(name)
        self.o.frappe.db.sql.return_value=list(self.nodes.values())
        self.actor=Row(name="admin",roles="Admin")
    def test_path_recursion_exact_and_leaf_cycle(self):
        self.assertEqual([x["name"] for x in self.o.valid_path("D")],["A","U","V","W","D"])
        self.assertEqual(self.o.node_label("D"),"A / U / V / W / D")
        for invalid in ("BAD","C1","C2","HIDDEN","unknown","u"):
            with self.subTest(invalid=invalid),self.assertRaises(self.o.Invalid):self.o.valid_path(invalid)
        for i in range(1,18):self.nodes["N"+str(i)]=node("N"+str(i),"Unit","A" if i==1 else "N"+str(i-1))
        self.assertEqual(len(self.o.valid_path("N16")),17)
        with self.assertRaises(self.o.Invalid):self.o.valid_path("N17")
        with self.assertRaises(Denied):self.m["_parent"]("unit",parent_id="N16")
    def test_single_parent_and_cross_root(self):
        for kind in ("unit","department"):
            self.assertEqual(self.m["_parent"](kind,parent_id="V"),"V")
            self.assertEqual(self.m["_parent"](kind,parent_id="A"),"A")
            for n in ("D","C1","HIDDEN","unknown"):
                with self.assertRaises(Denied):self.m["_parent"](kind,parent_id=n)
            with self.assertRaises(Denied):self.m["_parent"](kind,"B","V")
            with self.assertRaises(Denied):self.m["_parent"](kind,"A","",parent_id="V")
        self.assertEqual(self.m["_parent"]("unit","A",""),"A")
        self.assertEqual(self.m["_parent"]("department","A","W"),"W")
        with self.assertRaises(Denied):self.m["_parent"]("agency",parent_id="A")
    def test_profile_deepest_unit_and_frozen_ancestry(self):
        p={"agency_id":"A","unit_id":"W","department_id":"D","position_id":""}
        r=self.o.assignment(p,lock=True)
        self.assertEqual(self.o.assignment(p|{"agency_id":""})["agency_ref"],"A")
        with self.assertRaises(self.o.Invalid):self.o.assignment(p|{"agency_id":""},clears=["agency_id"])
        self.assertEqual((r["agency_ref"],r["unit_ref"],r["department_ref"]),("A","W","D"))
        self.assertEqual(self.o.public_bits(r)["catalog_unit_ancestors"],["U","V","W"])
        for change in ({"agency_id":"B"},{"unit_id":"V"},{"department_id":"DB"}):
            with self.assertRaises(self.o.Invalid):self.o.assignment(p|change)
        self.nodes["V"]["active"]=0
        with self.assertRaises(self.o.Invalid):self.o.assignment(p)
        old={"catalog":p,"organization":"A frozen","unit":"W frozen","department":"D frozen","position":""}
        self.assertEqual(self.o.assignment(p,previous=old)["unit"],"W frozen")
        self.assertEqual(self.o.public_bits(r)["catalog_unit_ancestors"],["U","V","W"])
    def test_subtree_filter_not_unrelated_and_descendant_deactivate(self):
        self.assertEqual(self.o.descendant_ids(self.nodes,"U",include_self=True,kinds=("Unit",)),["U","V","W"])
        sql,args=self.o.conditions(self.o.filters(unit_id="U"),alias="p")
        self.assertEqual(args,("U","V","W"));self.assertIn("BINARY p.unit_ref IN",sql[0])
        q,args=self.m["_query"]("department","A","U","all","",parent_id="W")
        self.assertIn("BINARY n.parent_agency=BINARY %s",q)
        self.assertEqual(args[-2:],("W","D"))
        q,args=self.m["_query"]("unit","A","U","all","")
        self.assertEqual(args[-3:],("U","V","W"))
        self.assertTrue(self.m["_descendants"]("A"))
        self.assertTrue(self.m["_descendants"]("OFF")) # active legacy child blocks disable
        self.assertTrue(self.m["_descendants"]("B"))
    def test_topological_import_derive_root_and_legacy_compatible(self):
        records=[imported("Department","D",unit="V"),imported("Unit","V",unit="U"),imported("Unit","U","A"),imported("Agency","A")]
        p=self.o.plan(records,[]);self.assertTrue(p["valid"])
        self.assertEqual([x["code"] for x in p["new"]],["A","U","V","D"])
        self.assertEqual(p["rows"][0]["agency_code"],"A");self.assertEqual(p["rows"][0]["parent_code"],"V")
        self.assertEqual(p["rows"][0]["parent_path"],"A / U / V")
        self.assertFalse(self.o.plan(records+[imported("Agency","B"),imported("Unit","X","B","V")],[])["valid"])
        self.assertFalse(self.o.plan([imported("Unit","U",unit="V"),imported("Unit","V",unit="U")],[])["valid"])
        self.assertFalse(self.o.plan(records+[imported("Unit","X",unit="D")],[])["valid"])
        conflict=[dict(imported("Agency","A"),active=True),dict(imported("Agency","a"),active=True)]
        self.assertFalse(self.o.plan([imported("Unit","U","A")],conflict)["valid"])
    def test_actual_workbook_new_and_legacy_exact_headers(self):
        for legacy in (False,True):
            w=Workbook();w.remove(w.active)
            for tab,kind,h in self.o.SHEETS:
                sh=w.create_sheet(tab);sh.append(h[:1]+h[2:] if legacy and kind=="Unit" else h)
                if kind=="Agency":sh.append(["A","Agency","",""])
                if kind=="Unit":
                    if legacy:sh.append(["A","U","Unit","",""])
                    else:sh.append(["","U","V","Subunit","",""]);sh.append(["A","","U","Unit","",""])
                if kind=="Department":sh.append(["A" if legacy else "", "U" if legacy else "V", "D","Dept","",""])
            f=BytesIO();w.save(f)
            p=self.o.plan(self.o.parse_workbook(f.getvalue()),[])
            self.assertTrue(p["valid"]);self.assertEqual(len(p["new"]),3 if legacy else 4)
        # No raw formula rows or multiple parent selection bypass.
        self.assertFalse(self.o.plan([imported("Agency","A"), imported("Unit","U","A"),imported("Unit","V","missing","U")],[])["valid"])
    def test_parent_picker_path_and_role_unchanged(self):
        g=self.o._options.__globals__
        def query(db,q,args,page,size):
            self.assertIn("BINARY n.name IN",q)
            return [dict(id="V",code="V",label="V",parent_id="U",kind="Unit")],dict(page=page,page_size=size,total=1,total_pages=1)
        g["query_page"]=query
        data=self.o._options("parent","","","",1,25)
        self.assertEqual(data["items"][0],dict(id="V",code="V",label="V",parent_id="U",kind="unit",path_label="A / U / V",agency_id="A"))
    def test_no_schema_migration_privacy_or_authority(self):
        self.assertEqual(self.o.REFS,{"agency_id":"agency_ref","unit_id":"unit_ref","department_id":"department_ref","position_id":"job_title_ref"})
        bits=self.o.public_bits({"unit_ref":"V","ethnicity":"private","phone":"private","zalo_id":"private"})
        self.assertEqual(bits["catalog_unit_ancestors"],["U","V"])
        self.assertFalse(set(bits)&{"ethnicity","phone","zalo_id","roles"})
