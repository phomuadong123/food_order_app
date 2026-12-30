import ast, json, unittest, types
from pathlib import Path
from unittest.mock import patch,Mock
from test_r78_organization_catalog import load_catalog,Row,Denied
from food_order_app.vptutq_events import domain as paging_rules
ROOT=Path(__file__).resolve().parents[1]/"food_order_app"

def test_functions(*names,**scope):
    p=ROOT/"conference"/"api.py"; tree=ast.parse(p.read_text(encoding="utf8"));tree.body=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in names]
    for n in tree.body:n.decorator_list=[]
    scope.update(json=json,paging_rules=paging_rules)
    exec(compile(tree,str(p),"exec"),scope);return scope

def check(flag,msg):
    if not flag:raise Denied(msg)

class Compact(unittest.TestCase):
    def test_streaming_compact_equivalent_and_role_scope(self):
        records=[Row(name=f"row{i:04}",zalo_user=f"map{i}",answers={"meal":"yes"} if i%2 else {},delivery="Chưa gửi" if i%3 else "Sent") for i in range(501)]
        def sql(query,args,as_dict):
            self.assertIn("LIMIT 250",query);self.assertEqual(args[0],"conf");return [r for r in records if r.name>args[1]][:250]
        api=test_functions("_summary","response_group","_compact_roster",frappe=types.SimpleNamespace(db=types.SimpleNamespace(sql=sql)),notifications=types.SimpleNamespace(already_dispatched=lambda v:v=="Sent"),_data=lambda a,b:a,_check=check)
        meals=[{"name":"meal"}];expected=api["_summary"](meals,records)
        office=api["_compact_roster"](types.SimpleNamespace(name="conf"),True,meals)
        self.assertEqual(office["summary"],expected);self.assertEqual(office["invited_user_ids"],[r.zalo_user for r in records]);self.assertEqual(office["send_counts"],{"new":334,"all":334})
        kitchen=api["_compact_roster"](types.SimpleNamespace(name="conf"),False,meals)
        self.assertEqual(kitchen,{"roster_compact":True,"summary":expected})

    def test_selection_over_25_and_exact_hydration_contract(self):
        org=load_catalog(); org.filters=lambda *args:args; org.filtered=lambda f:any(f[:4]) or f[4]!="all";org.append_filters=lambda *args,**kwargs:("",())
        records=[Row(name=f"Map{i:02}",organization="Agency") for i in range(43)]
        def sql(query,args,as_dict):
            if "BINARY u.name IN" in query:return [r for r in records if r.name in args]
            return records
        access=types.SimpleNamespace(no_store=lambda:None,check_management=Mock())
        events=types.SimpleNamespace(checked=lambda f,*args:f(*args),_DIRECTORY_JOIN="",_DIRECTORY_FILTER="1=1",_directory_columns=lambda f:"u.name",_public_person=lambda row:dict(row))
        membership=types.SimpleNamespace(predicate=lambda:("1=1",()))
        demo=types.SimpleNamespace(demo_site=lambda:False,PRESENTATION_NAMES={},PRESENTATION_GUESTS=[])
        from food_order_app import vptutq_events
        with patch.object(vptutq_events,"api",events,create=True),patch.object(vptutq_events,"follower_membership",membership,create=True),patch.dict("sys.modules",{"food_order_app.conference.demo":demo}):
            api=test_functions("zalo_users",frappe=types.SimpleNamespace(flags=types.SimpleNamespace(vptutq_presentation=False),db=types.SimpleNamespace(sql=sql)),access=access,org=org,_check=check)
            f=api["zalo_users"];all_ids=f(page=1,select_all=1)["ids"];self.assertEqual(len(all_ids),43)
            chosen=list(reversed(all_ids[25:]))+["map01","Unknown"];res=f(selected_ids=json.dumps(chosen))
            self.assertEqual([row["name"] for row in res["items"]],chosen[:-2]);self.assertEqual(res["unavailable_ids"],chosen[-2:]);self.assertNotIn("phone",res["items"][0])
            for kwargs in (dict(selected_ids='["a","a"]'),dict(selected_ids=json.dumps([str(i) for i in range(101)])),dict(selected_ids='["Map01"]',search="new"),dict(selected_ids='["Map01"]',agency_id="A"),dict(selected_ids='["Map01"]',select_all=1)):
                with self.assertRaises(Denied):f(**kwargs)
            access.check_management.side_effect=Denied
            with self.assertRaises(Denied):f(selected_ids='["Map01"]')

if __name__=="__main__":unittest.main()
