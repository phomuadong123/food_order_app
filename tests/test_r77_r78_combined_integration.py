"""Combined R77 OA + R78 catalogue contracts; synthetic source functions, no native/provider."""
import ast, json, unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as S
from food_order_app import person_names
from food_order_app.vptutq_events import domain as paging_rules
from test_r78_organization_catalog import load_catalog

ROOT=Path(__file__).resolve().parents[1]/"food_order_app"
NOW=datetime(2026,12,30,10)
class Row(dict):
    __getattr__=dict.__getitem__
    def save(self,**kw):
        if kw!={"ignore_permissions":True}:raise AssertionError("unexpected doc write mode")

def load(names,**scope):
    p=ROOT/"conference/api.py";tree=ast.parse(p.read_text(encoding="utf8"))
    nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in names]
    assert {n.name for n in nodes}==set(names)
    for n in nodes:n.decorator_list=[]
    scope.update(json=json,person_names=person_names,paging_rules=paging_rules)
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(p),"exec"),scope);return scope

def check(ok,*args):
    if not ok:raise PermissionError("synthetic guard denied")
def data(v,default):return json.loads(v) if isinstance(v,str) else v if v is not None else default

class Combined(unittest.TestCase):
    def test_native_oa_response_keeps_catalogue_snapshot_and_compact_totals(self):
        actor=S(name="Map-A");conf=S(name="conference-a",meals=[S(name="meal-a"),S(name="meal-b")],deadline=NOW+timedelta(minutes=10))
        invite=Row(name="inv-a",zalo_user="Map-A",guest_name="Frozen real name",guest_name_source="real",position="Title",agency_name="Agency A",unit_name="Unit A",department_name="Dept A",agency_ref="agency-a",unit_ref="unit-a",department_ref="dept-a",job_title_ref="title-a",answers=json.dumps({"meal-b":"no"}),responded_on=NOW-timedelta(minutes=1),delivery="Chưa gửi")
        frozen={k:invite[k] for k in ("guest_name","guest_name_source","position","agency_name","unit_name","department_name","agency_ref","unit_ref","department_ref","job_title_ref","zalo_user","name")}
        audit=[];meals=[{"name":"meal-a"},{"name":"meal-b"}];frappe=S(local=S(request=None),as_json=json.dumps,db=S(sql=lambda *args,**kw:[invite]))
        ns=load({"_save_answers","_summary","response_group","_compact_roster","_public_event"},frappe=frappe,_check=check,_require=check,_data=data,_event=lambda *args,**kw:audit.append((args,kw)),_state=lambda c:"OPEN",OPEN="OPEN",_meals=lambda c:meals,access=S(name_of=lambda r:"OA actor"),get_datetime=lambda v:v,now_datetime=lambda:NOW,
                _actor_info=lambda actor,source:{"actor_name":"OA actor","actor_name_source":"real"},notifications=S(already_dispatched=lambda s:False))
        witness={"actor":actor,"child":"meal-a","occurred":NOW-timedelta(seconds=20),"fetched":NOW-timedelta(seconds=10),"receipt":"private-native-receipt"}
        self.assertTrue(ns["_save_answers"](conf,invite,{"meal-a":"yes"},"Zalo OA",oa_witness=witness))
        self.assertEqual({k:invite[k] for k in frozen},frozen)
        self.assertEqual(json.loads(invite.answers),{"meal-a":"yes","meal-b":"no"})
        self.assertEqual(audit[0][0][2]["oa_receipt_ref"],"private-native-receipt")
        projected=ns["_public_event"](Row(actor="native",action="Ghi nhận phản hồi",creation=NOW,details=dict(audit[0][0][2]),invitation=invite.name))
        self.assertNotIn("oa_receipt_ref",projected["details"]);self.assertNotIn("private-native-receipt",json.dumps(projected,default=str))
        catalogue=load_catalog().public_bits(invite,native=True)
        self.assertEqual(catalogue["catalog"],dict(agency_id="agency-a",unit_id="unit-a",department_id="dept-a",position_id="title-a"))
        compact=ns["_compact_roster"](conf,True,meals)
        self.assertEqual(compact["summary"],ns["_summary"](meals,[{"answers":json.loads(invite.answers)}]))
        self.assertEqual(compact["summary"]["totals"]["invited"],1);self.assertEqual([x["quantity"] for x in compact["summary"]["meals"]],[1,0]);self.assertEqual(compact["invited_user_ids"],["Map-A"])
        kitchen=ns["_compact_roster"](conf,False,meals);self.assertNotIn("invited_user_ids",kitchen);self.assertEqual(kitchen["summary"],compact["summary"])
        before=dict(invite);frappe.local.request=S()
        with self.assertRaises(PermissionError):ns["_save_answers"](conf,invite,{"meal-a":"no"},"Zalo OA",oa_witness=witness)
        self.assertEqual(dict(invite),before);self.assertEqual(len(audit),1)

    def test_combined_exact_asset_order_and_no_remote_surface(self):
        shell=(ROOT/"templates/includes/vptutq_events_shell.html").read_text(encoding="utf8")
        order=["vptutq_timeline.js?v=1","vptutq_ui.js?v=2","vptutq_org_selector.js?v=1","vptutq_events_base.js?v=8","vptutq_events_notice_history.js?v=5","vptutq_events_meals.js?v=7","vptutq_events_admin.js?v=8","vptutq_events_reports.js?v=5"]
        positions=[shell.index(x) for x in order];self.assertEqual(positions,sorted(positions))
        for name in ("com-hoi-nghi.html","xac-nhan-com-hoi-nghi.html"):
            html=(ROOT/"www"/name).read_text(encoding="utf8");self.assertLess(html.index("vptutq_org_selector.js?v=1"),html.index("conference.js?v=17"));self.assertNotIn("conference.js?v=13",html);self.assertNotIn("conference.js?v=14",html)
        gateway=(ROOT/"public_gateway.py").read_text(encoding="utf8")
        self.assertNotIn("VPTUTQ_REMOTE_MANAGEMENT",gateway)
        self.assertIn("food_order_app.organization_catalog.preview_import",gateway)
        self.assertIn("food_order_app.organization_catalog.apply_import",gateway)
        source=(ROOT/"public/js/conference.js").read_text(encoding="utf8")
        self.assertIn("zalo-v2-government-reply",source);self.assertIn("compact:1",source)

if __name__=="__main__":unittest.main()
