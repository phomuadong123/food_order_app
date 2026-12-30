"""Phase2 report contracts: in-memory synthetic rows, not MariaDB/site/UAT.

P2-TC-076--088: exact scope/filter/grain, no implied attendance/served count,
personal history and literal Excel cells. Use actual SQL shape over SQLite,
never a provider, local user records or DB writes in application functions.
"""
import importlib.util
from io import BytesIO
from calendar import monthrange
import json
import re
from pathlib import Path
import sqlite3
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch
from datetime import datetime

from food_order_app import vptutq_events
import food_order_app as package
from test_r78_organization_catalog import load_catalog
from food_order_app.vptutq_events import domain, report_access as rules

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 27, 8)


class Denied(Exception):
    pass


class Database:
    def __init__(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        # SQLite JSON_EXTRACT is already unquoted for scalar strings; these
        # small compatibility functions exercise the same MariaDB expression
        # shape on synthetic data only, not a MariaDB runtime claim.
        self.connection.create_function("JSON_UNQUOTE",1,lambda v:v)
        self.connection.create_function("JSON_LENGTH",1,lambda v:len(json.loads(v)))
        self.connection.create_function("REGEXP",2,lambda pattern,value:bool(value is not None and re.search(pattern,str(value))))
        def datetime6(value):
            if value is None:return None
            try:return datetime.fromisoformat(str(value)).isoformat(sep=" ",timespec="microseconds")
            except (ValueError,TypeError):return None
        self.connection.create_function("NATIVE_DATETIME6",1,datetime6)
        self.connection.create_function("CONCAT",-1,lambda *values:"".join(map(str,values)) if all(v is not None for v in values) else None)
        def last_day(value):
            try:
                day=datetime.fromisoformat(str(value));return day.replace(day=monthrange(day.year,day.month)[1]).date().isoformat()
            except (TypeError,ValueError):return None
        self.connection.create_function("LAST_DAY",1,last_day)
        self.connection.create_function("DAY",1,lambda v:int(v[-2:]) if v is not None else None)
        self.calls = []
        self.connection.executescript("""
        CREATE TABLE `tabZalo User Map` (name TEXT, real_name TEXT, full_name TEXT, oa_follower INT, zalo_id TEXT);
        CREATE TABLE `tabVPTUTQ Event` (name TEXT,event_code TEXT,title TEXT,event_type TEXT,
            organizer TEXT,starts_on TEXT,ends_on TEXT,creator_zalo TEXT,response_deadline TEXT);
        CREATE TABLE `tabVPTUTQ Event Guest` (name TEXT,event TEXT,zalo_user TEXT,guest_name TEXT,
            position TEXT,organization TEXT,department TEXT,response_state TEXT,substitute_name TEXT,
            substitute_organization TEXT,responded_on TEXT,is_current INT,guest_visible INT,withdrawn_on TEXT,withdrawn_snapshot TEXT,guest_name_source TEXT,unit TEXT,agency_ref TEXT,unit_ref TEXT,department_ref TEXT,job_title_ref TEXT);
        CREATE TABLE `tabMeal Conference` (name TEXT,conference_code TEXT,conference_name TEXT,status TEXT,deadline TEXT,
            registration_starts_on TEXT,closure TEXT,service TEXT);
        CREATE TABLE `tabConference Meal` (name TEXT,parent TEXT,parenttype TEXT,parentfield TEXT,
            meal_date TEXT,meal_period TEXT,venue TEXT);
        CREATE TABLE `tabVPTUTQ Event Meal` (name TEXT,event TEXT,conference TEXT,venue_category TEXT,
            meal_starts_on TEXT,meal_ends_on TEXT);
        CREATE TABLE `tabConference Invitation` (name TEXT,conference TEXT,zalo_user TEXT,answers TEXT,
            guest_name TEXT,position TEXT,agency_name TEXT,responded_on TEXT,guest_name_source TEXT,unit_name TEXT,department_name TEXT,agency_ref TEXT,unit_ref TEXT,department_ref TEXT,job_title_ref TEXT);
        CREATE TABLE `tabVPTUTQ Meal Assignment` (event_meal TEXT,zalo_user TEXT,enabled INT);
        CREATE TABLE `tabVPTUTQ Event Notice` (event TEXT,invitation TEXT,recipient_zalo TEXT,kind TEXT,
            state TEXT,completed_on TEXT);
        CREATE TABLE `tabVPTUTQ Guest Group` (name TEXT,creator_zalo TEXT,visibility TEXT,archived INT);
        CREATE TABLE `tabVPTUTQ Group Member` (guest_group TEXT,zalo_user TEXT);
        """)

    def insert(self, table, values):
        if table in ("VPTUTQ Event Guest","Conference Invitation"):
            given=values[3 if table=="VPTUTQ Event Guest" else 4]
            values=(*values,"real" if isinstance(given,str) and given and given[0] in "=+-@" else None, *((None,)*(5 if table=="VPTUTQ Event Guest" else 6)))
        self.connection.execute(f"INSERT INTO `tab{table}` VALUES ({','.join('?' for _ in values)})", values)

    def sql(self, statement, params=(), as_dict=False):
        assert statement.strip().upper().startswith("SELECT"), statement
        self.calls.append((statement, params))
        # SQLite cannot CAST AS DATETIME(6) (coerces to numeric instead of
        # MariaDB temporal type). Emulate exactly the two casts for the
        # in-memory contract; actual MariaDB regression is separate.
        statement=statement.replace("CAST(e.starts_on AS DATETIME(6))","NATIVE_DATETIME6(e.starts_on)")
        snap="REPLACE(JSON_UNQUOTE(JSON_EXTRACT(eg.withdrawn_snapshot,'$.metadata.starts_on')),'T',' ')"
        statement=statement.replace("CAST("+snap+" AS DATETIME(6))","NATIVE_DATETIME6("+snap+")")
        rows = self.connection.execute(re.sub(r"\bBINARY\s+","",statement).replace("%s", "?"), tuple(params)).fetchall()
        return [dict(row) if as_dict else tuple(row) for row in rows]

    def get_value(self, doctype, name, columns, as_dict=False):
        assert doctype == "VPTUTQ Guest Group" and as_dict
        result = self.connection.execute(
            f"SELECT {','.join(columns)} FROM `tab{doctype}` WHERE name=?", (name,)).fetchone()
        return SimpleNamespace(**dict(result)) if result else None

    def fixtures(self):
        for owner in ("O1", "O2"):
            self.insert("Zalo User Map", (owner, "Quản trị " + owner, "", int(owner=="O1"), "RAW-OA-"+owner))
        for eid, title, starts, ends, owner in (
            ("E1", "Hội nghị 20 khách", "2026-12-26 00:00:00", "2026-12-27 18:00:00", "O1"),
            ("E2", "Họp %_ khác", "2026-12-27 23:59:59.999999", "2026-12-28 18:00:00", "O2"),
            ("E3", "Không có bữa", "2026-12-28 12:00:00", "2026-12-28 18:00:00", "O1"),
        ):
            self.insert("VPTUTQ Event", (eid, "SK-"+eid, title, "Hội nghị", "Văn phòng", starts, ends, owner,starts))
        states = ["Attend"] * 8 + ["Absent"] * 3 + ["Substitute"] * 2 + ["Pending"] * 7
        guests = ["=Tên", "+Tên", "-Tên", "@Tên"] + ["Khách "+str(i) for i in range(5, 21)]
        for i, (state, name) in enumerate(zip(states, guests), 1):
            self.insert("VPTUTQ Event Guest", (f"E1I{i:02}", "E1", f"G{i:02}", name, "Chuyên viên",
                "Đơn vị", "Phòng", state, "Người dự thay" if state == "Substitute" else "",
                "Đơn vị thay" if state == "Substitute" else "", None if state == "Pending" else "2026-12-26 07:00",1,1,None,None))
        for eid,state,gid in (("E2", "Absent","G01"), ("E3", "Pending","G20")):
            self.insert("VPTUTQ Event Guest", (eid+"I1", eid, gid, "Khách", "", "", "", state, "", "", None,1,1,None,None))
        for conf, child, event, category, day, first, last, qty, state in (
            ("C1","M1","E1","Kitchen","2026-12-27",1,18,10,"Đã chốt"),
            ("C2","M2","E1","External","2026-12-28",2,20,5,"Đang lấy ý kiến"),
            ("C3","M3",None,None,"2026-12-25",1,1,1,"Đã chốt"),
        ):
            snapshot = []
            for index, i in enumerate(range(first,last+1)):
                answers = {child:"yes" if index < qty else "no"}
                inv = f"{conf}I{i:02}"
                self.insert("Conference Invitation", (inv,conf,f"G{i:02}",json.dumps(answers),
                    "=Khách" if i==1 else f"Khách {i:02}", "Chuyên viên","Cơ quan","2026-12-26 08:00"))
                snapshot.append({"name":inv,"answers":answers})
            closure = json.dumps({"summary":{"meals":[{"name":child,"quantity":qty}]},"invites":snapshot})
            service = json.dumps({child:{"status":"Đã phục vụ","note":"not actual headcount"}}) if conf=="C1" else None
            self.insert("Meal Conference",(conf,"HN-"+conf,"Bữa "+conf,state,"2026-12-28 11:00:00",None,
                        closure if state=="Đã chốt" else None,service))
            self.insert("Conference Meal",(child,conf,"Meal Conference","meals",day,"Trưa","Nhà ăn"))
            if event:
                self.insert("VPTUTQ Event Meal",("L"+conf,event,conf,category,day+" 12:00:00",day+" 13:00:00"))
        self.insert("VPTUTQ Meal Assignment", ("LC1","K1",1))
        self.insert("VPTUTQ Meal Assignment", ("LC2","K1",0))
        self.insert("VPTUTQ Meal Assignment", ("LC2","K2",1))
        self.insert("VPTUTQ Guest Group", ("SH","O1","Shared",0))
        self.insert("VPTUTQ Guest Group", ("PRIVATE","O2","Private",0))
        for g in ("G01","G02","G20"):
            self.insert("VPTUTQ Group Member",("SH",g))
        self.insert("VPTUTQ Group Member",("PRIVATE","G03"))
        self.connection.execute("UPDATE `tabVPTUTQ Event Guest` SET agency_ref='A',unit_ref='U',department_ref='D',job_title_ref='P',unit='Unit' WHERE zalo_user='G01'")
        self.connection.execute("UPDATE `tabConference Invitation` SET agency_ref='A',unit_ref='U',department_ref='D',job_title_ref='P',unit_name='Unit',department_name='Dept' WHERE zalo_user='G01'")


def api_module(db, actor):
    fake_frappe = ModuleType("frappe")
    fake_frappe.db = db
    fake_frappe.response = {}
    fake_frappe.whitelist = lambda **options: lambda fun: fun
    utils = ModuleType("frappe.utils")
    utils.now_datetime = lambda: NOW
    fake_a = ModuleType("food_order_app.vptutq_events.api")
    fake_a.GROUP = "VPTUTQ Guest Group"
    fake_a.checked = lambda f,*args,**kwargs: f(*args,**kwargs)
    def fail(message):
        raise domain.Invalid(message)
    fake_a.fail = fail
    fake_a.page_result = lambda rows,page,size: {
        "items":rows[:size], "page":page, "page_size":size, "has_next":len(rows)>size}
    from food_order_app.pagination import query_page
    fake_a.sql_page=lambda query,params,page,size:query_page(db,query,params,page,size)
    fake_a.post_payload = lambda **kwargs: (actor[0],actor[1])
    fake_i = ModuleType("food_order_app.vptutq_events.identity")
    fake_i.role = lambda user: user.role
    def deny():
        raise Denied()
    def read_user(*, admin_only=False):
        if admin_only and actor[0].role != "Admin":
            deny()
        return actor[0]
    fake_i.read_user = read_user
    fake_i.deny = deny
    spec = importlib.util.spec_from_file_location("food_order_app.vptutq_events._reporting_test_isolated",
              ROOT / "food_order_app/vptutq_events/reporting.py")
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"frappe":fake_frappe,"frappe.utils":utils,
          fake_a.__name__:fake_a,fake_i.__name__:fake_i}), patch.object(vptutq_events,"api",fake_a,create=True), \
          patch.object(vptutq_events,"identity",fake_i,create=True), patch.object(package,"organization_catalog",load_catalog(fake_frappe),create=True):
        spec.loader.exec_module(module)
    return module


class ReportingTests(unittest.TestCase):
    def setUp(self):
        self.db = Database()
        self.db.fixtures()
        self.actor = [SimpleNamespace(name="O1",role="Admin"),None]
        self.report = api_module(self.db,self.actor)
        self.initial_changes = self.db.connection.total_changes

    def tearDown(self):
        self.assertEqual(self.initial_changes,self.db.connection.total_changes)
        self.db.connection.close()

    def set_actor(self,name,role):
        self.actor[0] = SimpleNamespace(name=name,role=role)

    @staticmethod
    def filters(**updates):
        return dict(kind="event",scope="all",creator_id="",event_id="",guest_id="",group_id="",
                    response="all",start="",end="") | updates

    def test_event_exact_invitation_grain_state_counts_and_pagination(self):
        first = self.report.report(event_id="E1",page_size=7)
        second = self.report.report(event_id="E1",page=2,page_size=7)
        third = self.report.report(event_id="E1",page=3,page_size=7)
        self.assertEqual(first["total_rows"],20)
        self.assertEqual([first["has_next"],second["has_next"],third["has_next"]],[True,True,False])
        rows = first["items"]+second["items"]+third["items"]
        self.assertEqual(len({x["invitation_id"] for x in rows}),20)
        s = first["summary"]
        self.assertEqual([s[k] for k in ("event_count","event_invited_count","event_attend_count",
                                          "event_absent_count","event_substitute_count","event_pending_count")],
                         [1,20,8,3,2,7])
        self.assertTrue(all(x["actual_attendance"] is None for x in rows))
        self.assertEqual(len([x for x in rows if x["substitute_name"]]),2)

    def test_catalogue_exact_filters_and_metrics(self):
        event=self.report.report(event_id="E1",agency_id="A",unit_id="U",department_id="D",position_id="P")
        self.assertEqual(event["total_rows"],1);self.assertEqual(event["items"][0]["unit"],"Unit")
        self.assertEqual(event["summary"]["event_invited_count"],1)
        meal=self.report.report(kind="meal",agency_id="A",department_id="D")
        self.assertEqual({x["meal_id"] for x in meal["items"]},{"M1","M3"})
        self.assertTrue(all(x["invited_count"]==1 for x in meal["items"]))
        self.assertEqual(self.report.report(kind="event",agency_id="not-matching")["total_rows"],0)
        self.set_actor("K","Quản trị bếp")
        with self.assertRaises(Denied):self.report.report(kind="meal",agency_id="A")

    def test_current_group_and_exact_guest_response_filter(self):
        self.set_actor("O2","Admin")
        result = self.report.report(group_id="SH",guest_id="G01",response="Attend")
        self.assertEqual(result["total_rows"],1)
        self.assertEqual(result["items"][0]["event_id"],"E1")
        self.assertEqual(result["group_basis"],"current_membership")
        self.assertEqual(result["count_basis"],"within_filter")
        self.set_actor("O1","Admin")
        with self.assertRaises(Denied):
            self.report.report(group_id="PRIVATE")
        with self.assertRaises(Denied):
            self.report.report(group_id="DOES-NOT-EXIST")

    def test_admin_all_vs_mine_others_and_half_open_event_date(self):
        self.set_actor("O2","Admin")
        self.assertEqual(self.report.report(scope="mine")["total_rows"],1)
        self.assertEqual(self.report.report(scope="others")["total_rows"],21)
        self.assertEqual(self.report.report(start="2026-12-27",end="2026-12-27")["total_rows"],1)
        self.assertEqual(self.report.report(end="2026-12-26")["total_rows"],20)
        with self.assertRaises(domain.Invalid):
            self.report.report(start="2026-02-30")

    def test_literal_keyword_empty_result_and_bound_parameters(self):
        result=self.report.report(search="%_")
        self.assertEqual([x["event_id"] for x in result["items"]],["E2"])
        self.assertEqual(self.report.report(search="foo' OR 1=1 --")["total_rows"],0)
        self.assertTrue(any("foo' OR" in str(params) for _,params in self.db.calls))
        self.assertFalse(any("foo' OR" in sql for sql,_ in self.db.calls))

    def test_meal_exact_native_grain_closure_and_service_not_served_quantity(self):
        data=self.report.report(kind="meal",event_id="E1")
        rows={x["meal_id"]:x for x in data["items"]}
        self.assertEqual(set(rows),{"M1","M2"})
        self.assertEqual((rows["M1"]["invited_count"],rows["M1"]["registered_count"],
                          rows["M1"]["closed_count"],rows["M1"]["venue_category"],
                          rows["M1"]["service_status"],rows["M1"]["served_count"]),
                         (18,10,10,"Kitchen","Đã phục vụ",None))
        self.assertEqual((rows["M2"]["invited_count"],rows["M2"]["registered_count"],
                          rows["M2"]["closed_count"],rows["M2"]["venue_category"]),
                         (19,5,None,"External"))
        self.assertEqual(data["summary"]["meal_invited_count"],37)
        self.assertEqual(data["summary"]["meal_registered_count"],15)
        self.assertIsNone(data["summary"]["meal_closed_count"])
        self.assertIsNone(data["summary"]["served_count"])
        day=self.report.report(kind="meal",start="2026-12-28",end="2026-12-28")
        self.assertEqual([x["meal_id"] for x in day["items"]],["M2"])
        legacy=self.report.report(kind="meal",start="2026-12-25",end="2026-12-25")
        self.assertIsNone(legacy["items"][0]["event_id"])
        self.assertIsNone(legacy["items"][0]["venue_category"])

    def test_combined_event_count_once_and_event_without_meals(self):
        data=self.report.report(kind="combined")
        rows=data["items"]
        self.assertEqual(data["total_rows"],4)
        self.assertEqual({x["event_id"] for x in rows},{"E1","E2","E3"})
        combined=[x for x in rows if x["event_id"]=="E1"]
        self.assertEqual(len(combined),2)
        self.assertTrue(all(x["event_invited_count"]==20 for x in combined))
        self.assertEqual(data["summary"]["event_invited_count"],22)
        self.assertEqual(data["summary"]["event_count"],3)
        no_meal=[x for x in rows if x["event_id"] in ("E2","E3")]
        self.assertTrue(all(x["meal_id"] is None and x["registered_count"] is None for x in no_meal))

    def test_filtered_meal_counts_are_selected_roster_only(self):
        rows={x["meal_id"]:x for x in self.report.report(kind="meal",group_id="SH")["items"]}
        self.assertEqual(set(rows),{"M1","M2"})
        self.assertEqual((rows["M1"]["invited_count"],rows["M1"]["registered_count"],rows["M1"]["closed_count"]),(2,2,2))
        self.assertEqual((rows["M2"]["invited_count"],rows["M2"]["registered_count"]),(2,1))
        self.assertEqual(self.report.report(kind="meal",guest_id="G20")["total_rows"],1)

    def test_kitchen_assigned_only_no_roster_or_other_role_export(self):
        self.set_actor("K1","Quản trị bếp")
        report=self.report.report(kind="meal")
        self.assertEqual([x["meal_id"] for x in report["items"]],["M1"])
        self.assertTrue(all("guest_name" not in x and "answers" not in x for x in report["items"]))
        self.assertEqual(self.report.report(kind="meal",event_id="E2")["total_rows"],0)
        for filters in ({"kind":"event"},{"kind":"combined"},{"kind":"meal","group_id":"SH"},
                        {"kind":"meal","guest_id":"G01"},{"kind":"meal","scope":"mine"}):
            with self.assertRaises(Denied):
                self.report.report(**filters)
        self.set_actor("G01","")
        with self.assertRaises(Denied):
            self.report.report(kind="meal")
        self.actor[1]=self.filters(kind="event")
        with self.assertRaises(Denied):
            self.report.export_report()

    def test_personal_history_exact_current_identity_and_no_bulk_counts(self):
        self.set_actor("G01","")
        event=self.report.personal_history()
        self.assertEqual({x["event_id"] for x in event["items"]},{"E1","E2"})
        rows=self.report.personal_history(kind="meal")["items"]
        self.assertEqual({x["meal_id"] for x in rows},{"M1","M3"})
        self.assertTrue(all(x["registration_state"]=="Registered" and x["actual_served"] is None
                            and "invited_count" not in x for x in rows))
        # The personal read selects no other guests' closure/roster snapshot.
        self.assertFalse("c.closure" in self.db.calls[-1][0])
        self.set_actor("G20","")
        self.assertEqual({x["meal_id"] for x in self.report.personal_history(kind="meal")["items"]},{"M2"})
        with self.assertRaises(Denied):
            self.report.personal_history(kind="combined")

    def test_three_xlsx_exports_full_filtered_and_formula_safe(self):
        from openpyxl import load_workbook
        self.actor[1]=self.filters(event_id="E1")
        self.report.export_report()
        content=self.report.frappe.response
        self.assertEqual(content["filename"],"vptutq-bao-cao-su-kien.xlsx")
        book=load_workbook(BytesIO(content["filecontent"]))
        self.assertEqual(book["Danh sách"].max_row,21)
        rows=list(book["Danh sách"].values)
        recorded_index=rows[0].index("Tên ghi nhận khi mời (nếu khác)")
        formulas={row[recorded_index] for row in rows[1:] if row[recorded_index] and row[recorded_index][0] in "=+-@"}
        formulas|={row[7] for row in rows[1:] if row[7] and row[7][0] in "=+-@"}
        self.assertEqual(formulas,{"=Tên","+Tên","-Tên","@Tên"})
        self.assertTrue(all(row[7] for row in rows[1:]))
        self.assertFalse(any(cell.data_type=="f" for row in book["Danh sách"] for cell in row))
        self.assertEqual(dict(book["Tổng hợp"].values)["Sự kiện: số lời mời"],20)
        for kind,count in (("meal",2),("combined",2)):
            self.actor[1]=self.filters(kind=kind,event_id="E1")
            self.report.export_report()
            book=load_workbook(BytesIO(self.report.frappe.response["filecontent"]))
            self.assertEqual(book["Danh sách"].max_row,count+1)
            totals=dict(book["Tổng hợp"].values)
            self.assertEqual(totals["Số suất phục vụ thực tế"],rules.NO_DATA)
            self.assertEqual(book["Khách mời từng bữa"].max_row,38)
            self.assertEqual(totals["Số dòng khách mời từng bữa"],37)
            self.assertFalse(any(cell.data_type=="f" for row in book["Khách mời từng bữa"] for cell in row))
            if kind=="combined":
                self.assertEqual(totals["Sự kiện: số lời mời"],20)

    def test_current_real_name_preserves_closed_and_withdrawn_witnesses(self):
        db=self.db.connection
        self.db.insert("Zalo User Map",("G01","Người cập nhật tên","Nick hiện tại",1,"RAW-OA-QA-G01"))
        db.execute("UPDATE `tabVPTUTQ Event Guest` SET guest_name=?,guest_name_source=NULL WHERE name='E1I01'",("Nick cũ",))
        db.execute("UPDATE `tabConference Invitation` SET guest_name=?,guest_name_source=NULL WHERE name='C1I01'",("Nick bữa cũ",))
        closure=db.execute("SELECT closure FROM `tabMeal Conference` WHERE name='C1'").fetchone()[0]
        self.initial_changes=db.total_changes
        row=self.report.report(event_id="E1",guest_id="G01")["items"][0]
        self.assertEqual((row["display_name"],row["recorded_name_if_different"]),("Người cập nhật tên","Tên ghi nhận trước đây: Nick cũ"))
        meal=self.report.meal_guests("C1","M1",guest_id="G01")["items"][0]
        self.assertEqual(meal["display_name"],"Người cập nhật tên")
        self.assertEqual(meal["recorded_name_if_different"],"Tên ghi nhận trước đây: Nick bữa cũ")
        self.assertEqual(meal["closed_registration_state"],"Registered")
        self.assertEqual(db.execute("SELECT closure FROM `tabMeal Conference` WHERE name='C1'").fetchone()[0],closure)
        self.assertEqual(db.execute("SELECT guest_name FROM `tabVPTUTQ Event Guest` WHERE name='E1I01'").fetchone()[0],"Nick cũ")
        snapshot=self.withdrawal_snapshot("Hội nghị cũ","2026-12-26 00:00:00","Attend","2026-12-26 07:00:00")
        db.execute("UPDATE `tabVPTUTQ Event Guest` SET is_current=0,withdrawn_on=?,withdrawn_snapshot=? WHERE name='E1I01'",
                   ("2026-12-26 09:00:00",snapshot))
        self.initial_changes=db.total_changes
        self.set_actor("G01","")
        found=[x for x in self.report.personal_history()["items"] if x["event_id"]=="E1"][0]
        self.assertTrue(found["withdrawn"])
        self.assertNotIn("Người cập nhật tên",found["display_name"])

    def test_meal_guests_same_filters_stable_scope_and_sealed_state(self):
        data=self.report.meal_guests("C1","M1",page_size=7)
        self.assertEqual(data["total_rows"],18)
        self.assertTrue(data["has_next"])
        second=self.report.meal_guests("C1","M1",page=2,page_size=7)
        self.assertFalse(set(x["invitation_id"] for x in data["items"]) &
                         set(x["invitation_id"] for x in second["items"]))
        group=self.report.meal_guests("C1","M1",group_id="SH")
        self.assertEqual(group["total_rows"],2)
        self.assertTrue(all(x["registration_state"]=="Registered" and
                            x["closed_registration_state"]=="Registered" and
                            x["service_status"]=="Đã phục vụ" and x["actual_served"] is None for x in group["items"]))
        with self.assertRaises(Denied):
            self.report.meal_guests("C1","M2")
        with self.assertRaises(Denied):
            self.report.meal_guests("C1","M1",guest_id="G20")
        with self.assertRaises(Denied):
            self.report.meal_guests("C1","M1",start="2026-12-28")
        self.set_actor("K1","Quản trị bếp")
        self.assertEqual(self.report.meal_guests("C1","M1")["total_rows"],18)
        with self.assertRaises(Denied):
            self.report.meal_guests("C2","M2")
        with self.assertRaises(Denied):
            self.report.meal_guests("C1","M1",group_id="SH")
        self.set_actor("G01","")
        with self.assertRaises(Denied):
            self.report.meal_guests("C1","M1")

    def test_filtered_roster_excel_exact_and_kitchen_scope(self):
        from openpyxl import load_workbook
        self.actor[1]=self.filters(kind="combined",group_id="SH",event_id="E1")
        self.report.export_report()
        book=load_workbook(BytesIO(self.report.frappe.response["filecontent"]))
        roster=list(book["Khách mời từng bữa"].values)
        self.assertEqual(len(roster),5)  # 2 matching guests in each meal, not all 37.
        self.assertEqual(dict(book["Tổng hợp"].values)["Sự kiện: số lời mời"],3)
        self.set_actor("K1","Quản trị bếp")
        self.actor[1]=self.filters(kind="meal")
        self.report.export_report()
        book=load_workbook(BytesIO(self.report.frappe.response["filecontent"]))
        guests=list(book["Khách mời từng bữa"].values)
        self.assertEqual(len(guests),19)
        self.assertEqual({row[3] for row in guests[1:]},{"HN-C1"})
        self.assertNotIn("G01",str(guests))
        self.assertFalse(any(cell.data_type=="f" for row in book["Khách mời từng bữa"] for cell in row))
        self.assertEqual(dict(book["Tổng hợp"].values)["Số dòng khách mời từng bữa"],18)

    def test_personal_history_hides_only_unpublished_linked_drafts(self):
        # Staged invitations exist on linked drafts but must not appear in a
        # guest's personal history until published. Legacy unlinked history is
        # unchanged, and genuine published/cancelled linked history survives.
        for conf,meal,state,linked in (("C4","M4","Bản nháp",True),
                                        ("C5","M5","Đang lấy ý kiến",True),
                                        ("C6","M6","Bản nháp",False),
                                        ("C7","M7","Đã huỷ",True)):
            self.db.insert("Meal Conference",(conf,"HN-"+conf,conf,state,
                            "2026-12-29 11:00:00",None,None,None))
            self.db.insert("Conference Meal",(meal,conf,"Meal Conference","meals","2026-12-29","Trưa","Nhà ăn"))
            self.db.insert("Conference Invitation",(conf+"I1",conf,"G01",None,"Khách","Chuyên viên","Cơ quan",None))
            if linked:
                self.db.insert("VPTUTQ Event Meal",("L"+conf,"E2",conf,"Kitchen",
                               "2026-12-29 12:00:00","2026-12-29 13:00:00"))
        self.initial_changes=self.db.connection.total_changes
        self.assertEqual({row["meal_id"] for row in self.report.report(kind="meal",event_id="E2")["items"]},
                         {"M4","M5","M7"})
        self.set_actor("G01","")
        personal={row["meal_id"] for row in self.report.personal_history(kind="meal")["items"]}
        self.assertNotIn("M4",personal)
        self.assertTrue({"M5","M6","M7","M1","M3"}.issubset(personal))

    def test_report_options_actual_historical_creators_and_guests_distinct(self):
        # O2 and G01 no longer follow OA, and G20's profile is absent, but their
        # actual event/snapshot history is retained. A current unrelated
        # follower must not appear in report filter choices.
        self.db.insert("Zalo User Map",("G01","Tên hiện tại","Tên Zalo hiện tại",0,"RAW-OA-G01"))
        self.db.insert("Zalo User Map",("OUTSIDE","Không liên quan","",1,"RAW-OA-OUTSIDE"))
        self.initial_changes=self.db.connection.total_changes
        creator1=self.report.filter_options("creator",page_size=1)
        creator2=self.report.filter_options("creator",page=2,page_size=1)
        self.assertTrue(creator1["has_next"])
        self.assertFalse(creator2["has_next"])
        self.assertEqual({x["id"] for x in creator1["items"]+creator2["items"]},{"O1","O2"})
        self.assertEqual(self.report.filter_options("creator",search="Quản trị O2")["items"][0]["id"],"O2")
        guests=self.report.filter_options("guest",page_size=100)["items"]
        self.assertEqual(len(guests),20)
        self.assertEqual({x["id"] for x in guests},{f"G{i:02}" for i in range(1,21)})
        old=self.report.filter_options("guest",search="=Tên")["items"]
        self.assertEqual([(x["id"],x["full_name"]) for x in old],[("G01","=Tên")])
        self.assertEqual(old[0]["display_name"],"Tên hiện tại")
        self.assertEqual(old[0]["recorded_name"],"=Tên")
        for needle in ("Tên hiện tại","Tên Zalo hiện tại"):
            current=self.report.filter_options("guest",search=needle)["items"]
            self.assertEqual([(x["id"],x["display_name"],x["name_source"]) for x in current],[("G01","Tên hiện tại","real")])
        # A withdrawn-only identity remains discoverable by the frozen name
        # but must not read or match the current name.
        self.db.connection.execute("UPDATE `tabVPTUTQ Event Guest` SET is_current=0 WHERE zalo_user='G01'")
        self.initial_changes=self.db.connection.total_changes
        self.assertEqual(self.report.filter_options("guest",search="Tên hiện tại")["items"],[])
        self.assertEqual(self.report.filter_options("guest",search="Tên Zalo hiện tại")["items"],[])
        historical=self.report.filter_options("guest",search="=Tên")["items"]
        self.assertEqual([(x["id"],x["display_name"]) for x in historical],[("G01","=Tên")])
        # Inherited report access treats a legacy NULL flag as current.
        self.db.connection.execute("UPDATE `tabVPTUTQ Event Guest` SET is_current=NULL WHERE name='E2I1'")
        self.initial_changes=self.db.connection.total_changes
        nullable=self.report.filter_options("guest",search="Tên hiện tại")["items"]
        self.assertEqual([(x["id"],x["display_name"]) for x in nullable],[("G01","Tên hiện tại")])
        current=self.report.report(event_id="E2",search="Tên hiện tại")
        self.assertEqual([(x["guest_name"],x["display_name"]) for x in current["items"]],[("Khách","Tên hiện tại")])
        self.db.connection.execute("UPDATE `tabVPTUTQ Event Guest` SET is_current=1 WHERE zalo_user='G01'")
        self.initial_changes=self.db.connection.total_changes
        self.assertNotIn("RAW-OA",str(creator1)+str(creator2)+str(guests))
        self.assertEqual(self.report.report(creator_id="O2")["total_rows"],1)
        self.assertEqual(self.report.report(guest_id=old[0]["id"])["total_rows"],2)

    def test_report_options_denied_other_roles_and_literal_search(self):
        for name,role in (("K1","Quản trị bếp"),("G01","")):
            self.set_actor(name,role)
            for option in ("creator","guest"):
                with self.assertRaises(Denied):
                    self.report.filter_options(option)
        self.set_actor("O1","Admin")
        self.assertEqual(self.report.filter_options("creator",search="%_")["items"][0]["id"],"O2")
        self.assertEqual(self.report.filter_options("guest",search="x' OR 1=1 --")["items"],[])
        with self.assertRaises(domain.Invalid):
            self.report.filter_options("directory")

    def test_guest_filter_options_hierarchy_frozen_snapshot_and_scope(self):
        # Exact existing synthetic G01 refs vs other legacy snapshots.
        q=dict(agency_id="A",unit_id="U",department_id="D",position_id="P")
        chosen=self.report.filter_options("guest",**q,page_size=1)
        self.assertEqual(chosen["total_records"],1)
        self.assertEqual([(x["id"],x["unit"],x["catalog"]) for x in chosen["items"]],[("G01","Unit",q)])
        self.assertEqual(set(chosen["items"][0]["catalog_state"].values()),{"catalog"})
        self.assertEqual(self.report.filter_options("guest",agency_id="not-A")["items"],[])
        self.assertEqual(self.report.filter_options("guest",agency_id="a")["items"],[])
        self.assertEqual(self.report.filter_options("guest",search="Unit")["items"][0]["id"],"G01")
        self.assertNotIn("G01",{x["id"] for x in self.report.filter_options("guest",metadata_status="legacy",page_size=100)["items"]})
        with self.assertRaises(domain.Invalid):self.report.filter_options("creator",agency_id="A")
        for role in ("User","Quản trị bếp"):
            self.set_actor("G01",role)
            with self.assertRaises(Denied):self.report.filter_options("guest",**q)

    @staticmethod
    def withdrawal_snapshot(title,starts_on,state="Pending",responded_on=""):
        return json.dumps({"metadata":{"title":title,"event_type":"Hội nghị","organizer":"Văn phòng",
            "starts_on":starts_on,"ends_on":"2026-12-27 18:00:00","summary":"","venue":"","preparation":"","contact":""},
            "event_code":"SK-HIST","response_deadline":"2026-12-26 12:00:00","guest_name":"Khách cũ",
            "response_state":state,"substitute_name":"","substitute_organization":"","responded_on":responded_on})

    def test_withdrawal_current_report_excludes_and_personal_uses_immutable_snapshot(self):
        # Synthetic owner edit changes title/time after G01's previously visible
        # invitation is withdrawn. Retain the historical snapshot, not the new
        # live metadata, and never silently rewrite independent native meals.
        snapshot=self.withdrawal_snapshot("Hội nghị cũ","2026-12-26 00:00:00","Attend","2026-12-26 07:00:00")
        self.db.connection.execute("UPDATE `tabVPTUTQ Event Guest` SET is_current=0,withdrawn_on=?,withdrawn_snapshot=? WHERE name='E1I01'",
                                   ("2026-12-26 09:00:00",snapshot))
        self.db.connection.execute("UPDATE `tabVPTUTQ Event` SET title='Nội dung mới không lộ',starts_on='2026-12-30 12:00:00' WHERE name='E1'")
        self.initial_changes=self.db.connection.total_changes
        data=self.report.report(event_id="E1")
        self.assertEqual(data["total_rows"],19)
        self.assertEqual(data["summary"]["event_attend_count"],7)
        self.assertEqual(self.report.report(event_id="E1",guest_id="G01")["total_rows"],0)
        combined=self.report.report(kind="combined",event_id="E1")
        self.assertEqual(combined["summary"]["event_invited_count"],19)
        self.assertEqual(combined["summary"]["meal_invited_count"],37)
        self.assertEqual(self.report.report(kind="meal",event_id="E1",guest_id="G01")["total_rows"],0)
        self.assertIn("G01",{x["id"] for x in self.report.filter_options("guest",page_size=100)["items"]})
        self.set_actor("G01","")
        rows=self.report.personal_history(kind="event",start="2026-12-26",end="2026-12-26")["items"]
        self.assertEqual(len(rows),1)
        row=rows[0]
        self.assertEqual((row["title"],row["event_code"],row["starts_on"],row["response_state"]),
                         ("Hội nghị cũ","SK-HIST","2026-12-26 00:00:00","Attend"))
        self.assertTrue(row["withdrawn"])
        self.assertFalse(row["can_open"])
        self.assertEqual(row["history_state"],"Lời mời đã rút")
        self.assertEqual(row["withdrawn_on"],"2026-12-26 09:00:00")
        self.assertIsNone(row["actual_attendance"])
        self.assertNotIn("Nội dung mới",str(row))
        self.assertEqual(self.report.personal_history(start="2026-12-30",end="2026-12-30")["items"],[])

    def test_withdrawn_history_requires_prior_visibility_or_exact_actual_evidence(self):
        # All five are withdrawn before a guest-visible flag; only actual
        # recorded response, matching completed guest send or native registration
        # can retain the old event snapshot. Planned or wrong recipient cannot.
        for i,state,responded in ((2,"Pending",None),(3,"Pending",None),
                                   (4,"Attend","2026-12-26 09:00:00"),(5,"Pending",None),(6,"Pending",None)):
            person=f"G{i:02}"
            self.db.insert("VPTUTQ Event Guest",(f"E2I{i}","E2",person,"Khách","","","",state,"","",responded,
                0,0,"2026-12-26 10:00:00",self.withdrawal_snapshot("Lời mời cũ","2026-12-27 12:00:00",state,responded or "")))
        self.db.insert("VPTUTQ Event Notice",("E2","E2I2","G02","Guest","Planned",None))
        self.db.insert("VPTUTQ Event Notice",("E2","E2I3","G03","Guest","Sent","2026-12-26 08:00:00"))
        self.db.insert("VPTUTQ Event Notice",("E2","E2I6","G01","Guest","Sent","2026-12-26 08:00:00"))
        self.db.insert("Meal Conference",("C8","HN-C8","Bữa C8","Đã chốt","2026-12-27 11:00:00",None,None,None))
        self.db.insert("Conference Meal",("M8","C8","Meal Conference","meals","2026-12-27","Trưa","Nhà ăn"))
        self.db.insert("VPTUTQ Event Meal",("LC8","E2","C8","Kitchen","2026-12-27 12:00:00","2026-12-27 13:00:00"))
        self.db.insert("Conference Invitation",("C8I5","C8","G05",'{"M8":"yes"}',"Khách","","","2026-12-26 09:00:00"))
        self.initial_changes=self.db.connection.total_changes
        self.assertEqual(self.report.report(event_id="E2")["total_rows"],1)
        for person,visible in (("G02",False),("G03",True),("G04",True),("G05",True),("G06",False)):
            self.set_actor(person,"")
            found=[row for row in self.report.personal_history()["items"] if row["event_id"]=="E2"]
            self.assertEqual(bool(found),visible,person)
            if found:
                self.assertTrue(found[0]["withdrawn"] and not found[0]["can_open"])
                self.assertEqual(found[0]["history_state"],"Lời mời đã rút")
                self.assertIsNone(found[0]["actual_attendance"])

    def test_personal_history_datetime6_equal_fractional_ties_and_malformed_snapshot(self):
        # Native MariaDB formats a zero-frac DATETIME(6) with six decimals,
        # whereas the frozen producer str(datetime) omits them. Equal starts
        # must use name DESC. An invalid frozen date never uses the later live
        # date in history filters (or grants live detail access).
        actor="G-HISTORY"
        rows=(
            ("E10",1,"2026-12-26 12:00:00.000000",None),
            ("E11",0,"2027-01-01 12:00:00.000000","2026-12-26 12:00:00"),
            ("E12",0,"2027-01-01 12:00:00.000000","2026-12-26T12:00:00.100001"),
            ("E13",0,"2027-01-01 12:00:00.000000","malformed"),
            ("E14",0,"2027-01-01 12:00:00.000000","2026-02-30 12:00:00"),
            ("E15",0,"2027-01-01 12:00:00.000000","2028-02-29 12:00:00.123456"),
            ("E16",0,"2027-01-01 12:00:00.000000","2026-13-01 12:00:00"),
            ("E17",0,"2027-01-01 12:00:00.000000","0000-02-29 12:00:00"),
        )
        for eid,current,start,snapshot_start in rows:
            self.db.insert("VPTUTQ Event",(eid,"SK-"+eid,"Live "+eid,"Hội nghị","Đơn vị",start,"2027-01-01 13:00:00","O1",start))
            snapshot=None
            if not current:
                frozen=json.loads(self.withdrawal_snapshot("Frozen "+eid,snapshot_start))
                if eid in ("E13","E14","E16","E17"):frozen["metadata"]["ends_on"]=snapshot_start
                snapshot=json.dumps(frozen)
            self.db.insert("VPTUTQ Event Guest",(eid+"-I",eid,actor,"Khách","","","","Pending","","",None,current,1,None,snapshot))
        self.initial_changes=self.db.connection.total_changes
        self.set_actor(actor,"")
        dated=self.report.personal_history(start="2026-12-26",end="2026-12-26",page_size=1)
        self.assertEqual((dated["total_records"],dated["total_pages"]),(3,3))
        ordered=[self.report.personal_history(start="2026-12-26",end="2026-12-26",page_size=1,page=n)["items"][0]["event_id"] for n in (1,2,3)]
        self.assertEqual(ordered,["E12","E11","E10"])
        self.assertEqual(self.report.personal_history(start="2027-01-01",end="2027-01-01")["items"],[])
        invalid_range=self.report.personal_history(start="2026-02-28",end="2026-03-01",page=9999)
        self.assertEqual((invalid_range["page"],invalid_range["total_records"],invalid_range["items"]),(1,0,[]))
        leap=self.report.personal_history(start="2028-02-29",end="2028-02-29")["items"]
        self.assertEqual([x["event_id"] for x in leap],["E15"])
        self.assertEqual(leap[0]["starts_on"],"2028-02-29 12:00:00.123456")
        all_rows=self.report.personal_history()["items"]
        self.assertEqual([row["event_id"] for row in all_rows],["E15","E12","E11","E10","E17","E16","E14","E13"])
        for row in all_rows:
            if row["event_id"] in ("E13","E14","E16","E17"):
                self.assertTrue(row["withdrawn"] and not row["can_open"])
                self.assertIsNone(row["starts_on"])
                self.assertIsNone(row["ends_on"])
        for value in ("not-a-date","2026-02-30 12:00:00","2026-13-01 12:00:00","0000-02-29 12:00:00",None):
            self.assertIsNone(self.report._snapshot_datetime(value))
        self.assertEqual(self.report._snapshot_datetime("2028-02-29T12:00:00.123456"),"2028-02-29T12:00:00.123456")

    def test_unknown_native_metrics_not_exact_zero(self):
        self.assertIsNone(rules.registered_count([{"answers":"malformed"}],"M1"))
        self.assertIsNone(rules.closed_count('{"summary":{"meals":[]}}',"M1",(),subset=False))
        self.assertIsNone(rules.closed_count('{"invites":[]}',"M1",[{"invite_id":"missing"}],subset=True))
        self.assertEqual(rules.registered_count([{"answers":None}],"M1"),0)
        self.assertIsNone(rules.registered_count([{"answers":{"M1":None}}],"M1"))
        self.assertIsNone(rules.service_status('{"M1":{"status":"unknown"}}',"M1"))


if __name__ == "__main__":
    unittest.main()
