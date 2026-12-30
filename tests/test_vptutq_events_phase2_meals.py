"""Targeted linked/unlinked native boundary tests; no real Frappe/MariaDB."""
import ast
from pathlib import Path
import sys
import types
import unittest
from unittest import mock
from datetime import datetime

from food_order_app.vptutq_events import domain as d
from test_r78_organization_catalog import load_catalog

ROOT=Path(__file__).parents[1]/"food_order_app"


class Row(dict):
    __getattr__=dict.__getitem__


class Denied(Exception):
    pass


def function_source(file,names,globals):
    tree=ast.parse((ROOT/file).read_text())
    nodes=[node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name in names]
    for node in nodes:
        node.decorator_list=[]
    module=ast.Module(body=nodes,type_ignores=[])
    from food_order_app import person_names
    globals.setdefault("person_names",person_names)
    exec(compile(module,str(file),"exec"),globals)
    return globals


class LinkedScopeTests(unittest.TestCase):
    def setUp(self):
        self.db=mock.Mock()
        self.frappe=types.SimpleNamespace(db=self.db,PermissionError=Denied,
            throw=lambda msg,error=ValueError: self._throw(msg,error))
        self.admin=Row(name="O1",roles="Admin",is_active=1)
        self.other=Row(name="O2",roles="Admin",is_active=1)
        self.kitchen=Row(name="K",roles="Quản trị bếp",is_active=1)
        self.guest=Row(name="U",roles="User",is_active=1)
        self.access=types.SimpleNamespace(role=lambda u:u.roles if u and u.is_active else "",
            capabilities=lambda u:dict(office=bool(u and u.roles=="Admin" and u.is_active),
                kitchen=bool(u and u.roles in ("Admin","Quản trị bếp") and u.is_active)),
            no_store=mock.Mock())
        self.link=Row(name="M",event="E",venue_category="Kitchen")
        self.linked=False
        self.creator="O1"
        self.delegated=set()
        self.assigned=set()
        def get_value(doctype,filters,fields,**kwargs):
            if doctype=="VPTUTQ Event Meal":
                return self.link if self.linked else None
            if doctype=="VPTUTQ Event":
                return self.creator
            if doctype=="VPTUTQ Event Delegate":
                return "DG" if filters["zalo_user"] in self.delegated else None
            if doctype=="VPTUTQ Meal Assignment":
                return "AS" if filters["zalo_user"] in self.assigned else None
            raise AssertionError(doctype)
        self.db.get_value.side_effect=get_value
        self.scope=types.SimpleNamespace(**function_source(Path("vptutq_events/linked_scope.py"),
            {"link","permissions","require","visible_conferences"},{"frappe":self.frappe,"access":self.access,
             "LINK":"VPTUTQ Event Meal","EVENT":"VPTUTQ Event","DELEGATE":"VPTUTQ Event Delegate","ASSIGNMENT":"VPTUTQ Meal Assignment"}))
        self.selected=self.admin
        self.access.check_management=mock.Mock(side_effect=lambda role,**kw:self.selected)
        self.native=function_source(Path("conference/api.py"),{"save_conference","add_guests","record_response","transition",
            "update_service","send","send_tracking","detail"},
            {"frappe":self.frappe,"access":self.access,"linked_scope":self.scope,
             "_save_conference":mock.Mock(return_value="N"),"_add_guests":mock.Mock(),"_conference":mock.Mock(),
             "_record_response":mock.Mock(return_value=True),"_transition":mock.Mock(return_value="Closed"),
             "_update_service":mock.Mock(return_value="Updated"),"_detail":mock.Mock(return_value={"can_adjust_closed":True}),
             "_check":lambda ok,msg: None if ok else self._throw(msg,ValueError),
             "notifications":types.SimpleNamespace(require_transport=mock.Mock(side_effect=AssertionError("No transport")))})

    @staticmethod
    def _throw(msg,error):raise error(msg)

    def test_unlinked_legacy_roles_and_wrapper_commands_unchanged(self):
        self.assertEqual(self.scope.permissions(self.admin,"OLD"),
            dict(linked=False,read=True,edit=True,service=True,structural=True))
        self.assertEqual(self.scope.permissions(self.kitchen,"OLD"),
            dict(linked=False,read=True,edit=False,service=True,structural=False))
        self.assertEqual(self.native["save_conference"]({"x":1},"OLD"),"N")
        self.native["_save_conference"].assert_called_once_with({"x":1},"OLD")
        self.assertEqual(self.native["transition"]("OLD","reopen"),"Closed")
        self.native["_transition"].assert_called_once_with("OLD","reopen","",False,None,zalo_user=self.admin)
        self.selected=self.kitchen
        self.assertEqual(self.native["update_service"]("OLD","A","Đã phục vụ"),"Updated")
        self.native["_update_service"].assert_called_once_with("OLD","A","Đã phục vụ","")

    def test_linked_owner_delegate_and_other_read_only(self):
        self.linked=True
        self.assertTrue(self.scope.permissions(self.admin,"N")["edit"])
        self.assertTrue(self.scope.permissions(self.other,"N")["read"])
        self.assertFalse(self.scope.permissions(self.other,"N")["edit"])
        self.selected=self.other
        with self.assertRaises(Denied):
            self.native["record_response"]("N","I",{"a":"yes"},"Trực tiếp","x")
        detail=self.native["detail"]("N")
        self.assertFalse(detail["can_manage"])
        self.assertFalse(detail["can_adjust_closed"])
        self.assertFalse(detail["can_notify"])
        self.delegated.add(self.other.name)
        self.assertTrue(self.native["record_response"]("N","I",{"a":"yes"},"Trực tiếp","x"))
        self.assertTrue(any(c.kwargs.get("for_update") is True for c in self.db.get_value.call_args_list
                            if c.args[0]=="VPTUTQ Event Delegate"))

    def test_linked_owner_no_legacy_structural_or_send_bypass(self):
        self.linked=True
        for name,args in (("save_conference",({},"N")),("add_guests",("N",["U"])),
                          ("send",("N",)),("send_tracking",("N",))):
            with self.subTest(name=name),self.assertRaises(Denied):
                self.native[name](*args)
        self.native["_save_conference"].assert_not_called()
        self.native["_add_guests"].assert_not_called()
        self.native["notifications"].require_transport.assert_not_called()
        with self.assertRaises(ValueError):
            self.native["transition"]("N","reopen")
        self.native["_transition"].assert_not_called()
        self.assertEqual(self.native["transition"]("N","close"),"Closed")

    def test_kitchen_assigned_only_linked_service(self):
        self.linked=True
        self.selected=self.kitchen
        with self.assertRaises(Denied):
            self.native["detail"]("N")
        with self.assertRaises(Denied):
            self.native["update_service"]("N","A","Đã phục vụ")
        self.native["_update_service"].assert_not_called()
        self.assigned.add("K")
        self.assertEqual(self.native["update_service"]("N","A","Đã phục vụ"),"Updated")
        with self.assertRaises(Denied):
            self.scope.require(self.kitchen,"N","edit",mutation=True)
        self.assertFalse(self.scope.permissions(self.guest,"N")["read"])

    def test_kitchen_visibility_keeps_legacy_and_assigned_only(self):
        self.db.sql.return_value=[Row(conference="N1",assigned=1),Row(conference="N2",assigned=0)]
        self.assertEqual(self.scope.visible_conferences(self.kitchen,["N1","N2","OLD"]),{"N1","OLD"})
        sql,args=self.db.sql.call_args.args
        self.assertIn("a.zalo_user=%s",sql)
        self.assertEqual(args,("K","N1","N2","OLD"))

    def test_meal_specs_independent_snapshot_and_deadline(self):
        base={"title":"Bữa ăn","organizer_agency":"AG","meal_period":"Trưa","venue":"Bếp",
            "venue_category":"Kitchen","meal_starts_on":"2027-01-02T12:00","meal_ends_on":"2027-01-02T13:00",
            "registration_starts_on":"2027-01-01T08:00","deadline":"2027-01-02T11:00","guest_ids":None,
            "notify_ids":["U2"],"notify_times":["2027-01-02T10:00","2027-01-02T10:00"],"open_registration":True}
        first=d.meal_metadata({**base,"guest_ids":["U1","U2","U2"]},["U1","U2","U3"])
        second=d.meal_metadata({**base,"guest_ids":["U2","U3"],"deadline":"2027-01-02T11:30","venue_category":"External"},["U1","U2","U3"])
        self.assertEqual(first["guest_ids"],("U1","U2"))
        self.assertEqual(second["guest_ids"],("U2","U3"))
        self.assertNotEqual(first["deadline"],second["deadline"])
        self.assertEqual(first["notify_times"],("2027-01-02 10:00:00",))
        self.assertEqual(d.meal_metadata(base,["U1","U2","U3"])["guest_ids"],("U1","U2","U3"))
        for bad in ({"guest_ids":["OUT"]},{"notify_ids":["OUT"]},{"meal_ends_on":"2027-01-02T11:00"},
                    {"deadline":"2027-01-02T14:00"},{"notify_times":["2027-01-02T14:00"]}):
            with self.subTest(bad=bad),self.assertRaises(d.Invalid):
                d.meal_metadata({**base,**bad},["U1","U2","U3"])


class MealCreationTests(unittest.TestCase):
    def setUp(self):
        self.owner=Row(name="O",roles="Admin",is_active=1)
        self.event=Row(name="E",creator_zalo="O",ends_on="2027-01-02 18:00:00",summary="Nội dung",contact="Đầu mối")
        self.snapshot={f"U{n:02d}":Row(zalo_user=f"U{n:02d}",guest_name=f"Khách {n}",position="",organization="Đơn vị",department="")
            for n in range(1,21)}
        base={"title":"Bữa một","organizer_agency":"AG","meal_period":"Trưa","venue":"Bếp",
            "venue_category":"Kitchen","meal_starts_on":"2027-01-02T12:00","meal_ends_on":"2027-01-02T13:00",
            "registration_starts_on":"2027-01-01T08:00","deadline":"2027-01-02T11:00",
            "guest_ids":list(self.snapshot)[:18],"notify_ids":["U01"],"notify_times":["2027-01-02T10:00"],
            "open_registration":True}
        second={**base,"title":"Bữa hai","meal_period":"Tối","venue":"Nhà hàng","venue_category":"External",
                "meal_starts_on":"2027-01-02T18:30","meal_ends_on":"2027-01-02T19:30",
                "deadline":"2027-01-02T18:00","guest_ids":list(self.snapshot)[:19],
                "notify_ids":["U19"],"notify_times":["2027-01-02T17:00"]}
        self.body={"event_id":"E","request_id":"8221f857-f9a7-4a28-9dc8-20517969f497","meals":[base,second]}
        self.db=mock.Mock(get_value=mock.Mock(return_value=Row(name="AG",agency_name="Agency",agency_code="AG",active=1,catalog_kind="Agency",parent_agency=None)))
        self.native=types.SimpleNamespace(AGENCY="Conference Agency",
            _save_conference=mock.Mock(side_effect=["C1","C2"]),_transition=mock.Mock())
        self.events=types.SimpleNamespace(_event=mock.Mock(return_value=self.event),
            _edit_allowed=mock.Mock(return_value=True),canonical_request_id=lambda value:value,_audit=mock.Mock())
        self.inserted=[]
        def insert(doctype,values):
            self.inserted.append((doctype,values))
            return Row(name="M"+str(len([r for r in self.inserted if r[0]=="VPTUTQ Event Meal"])),**values)
        def fail(message):raise ValueError(message)
        self.a=types.SimpleNamespace(post_payload=lambda:(self.owner,self.body),checked_keys=lambda b,k:None,
            checked=lambda f,*args,**kw:f(*args,**kw),fail=fail,insert=insert,EVENT_MEAL="VPTUTQ Event Meal")
        self.read_guests=mock.Mock(return_value=self.snapshot)
        self.read_prior=mock.Mock(return_value=[])
        self.scope=function_source(Path("vptutq_events/meal_service.py"),{"create_meals","_created_rows","request_specs","prepare_specs","_create_meals_for_event"},
            {"frappe":types.SimpleNamespace(db=self.db),"org":load_catalog(types.SimpleNamespace(db=self.db)),"native":self.native,"events":self.events,
             "a":self.a,"d":d,"identity":types.SimpleNamespace(name_of=lambda u:"Quản trị",deny=lambda:fail("denied")),
             "get_datetime":lambda s:datetime.fromisoformat(s),"now_datetime":lambda:datetime(2027,1,1,8),
             "_guests":self.read_guests,"_batch_rows":self.read_prior,"MEAL_NOTICE":"VPTUTQ Meal Notice",
             "follower_membership":types.SimpleNamespace(predicate=lambda: ("u.oa_follower=1 AND COALESCE(u.zalo_id,'')<>''",()))})

    def test_create_two_meals_20_to_18_and_19_without_event_change(self):
        self.db.sql.side_effect=[
            [Row(name=n) for n in list(self.snapshot)[:19]],
            [Row(name="I1"+n,zalo_user=n) for n in list(self.snapshot)[:18]],
            [Row(name="I2"+n,zalo_user=n) for n in list(self.snapshot)[:19]],
        ]
        result=self.scope["create_meals"]()
        self.assertFalse(result["repeated"])
        self.assertEqual([item["conference_id"] for item in result["items"]],["C1","C2"])
        sql,selected=self.db.sql.call_args_list[0].args
        self.assertIn("u.is_active=1 OR (u.oa_follower=1 AND COALESCE(u.zalo_id,'')<>'')",sql)
        self.assertEqual(selected,tuple(sorted(self.snapshot)[:19]))
        calls=self.native._save_conference.call_args_list
        self.assertEqual([len(c.args[0]["zalo_users"]) for c in calls],[18,19])
        self.assertEqual([c.args[0]["deadline"] for c in calls],["2027-01-02 11:00:00","2027-01-02 18:00:00"])
        self.assertEqual([c.args[0]["meals"][0]["meal_date"] for c in calls],["2027-01-02","2027-01-02"])
        self.assertTrue(all(c.kwargs["guest_snapshots"] is self.snapshot for c in calls))
        self.assertEqual([c.args[1] for c in self.db.get_value.call_args_list],["AG","AG"])
        self.assertTrue(all(c.kwargs["for_update"] for c in self.db.get_value.call_args_list))
        self.assertEqual(len(self.snapshot),20)
        self.assertEqual([c.args[1] for c in self.native._transition.call_args_list],["open","open"])
        notices=[row for kind,row in self.inserted if kind=="VPTUTQ Meal Notice"]
        self.assertEqual([row["recipient_zalo"] for row in notices],["U01","U19"])
        self.assertEqual({row["state"] for row in notices},{"Planned"})
        self.assertEqual(self.events._audit.call_count,2)

    def test_inherit_only_exact_event_fields_and_active_agency(self):
        self.event.update(title="Tên sự kiện",venue="Hội trường",organizer="Đơn vị thật")
        raw={**self.body["meals"][0],"title":"","venue":"","organizer_agency":""}
        self.db.sql.return_value=[Row(name="A-EXACT")]
        cooked=self.scope["prepare_specs"]([raw],self.event,list(self.snapshot))[0]
        self.assertEqual((cooked["title"],cooked["venue"],cooked["organizer_agency"]),("Tên sự kiện","Hội trường","A-EXACT"))
        query,params=self.db.sql.call_args.args
        self.assertIn("active=1",query)
        self.assertIn("BINARY agency_name=BINARY %s",query)
        self.assertEqual(params,("Đơn vị thật",))
        self.assertEqual(raw["title"],"")
        for matches in ([],[Row(name="A"),Row(name="B")]):
            self.db.sql.return_value=matches
            with self.assertRaises(ValueError):self.scope["prepare_specs"]([raw],self.event,list(self.snapshot))
        self.db.sql.reset_mock()
        explicit=self.scope["prepare_specs"]([self.body["meals"][0]],self.event,list(self.snapshot))[0]
        self.assertEqual(explicit["organizer_agency"],"AG")
        self.db.sql.assert_not_called()
        self.native._save_conference.assert_not_called()

    def test_compound_replay_missing_batch_and_prepared_roster_mismatch_fail_closed(self):
        with self.assertRaises(ValueError):
            self.scope["_create_meals_for_event"](self.owner,self.event,self.body["request_id"],self.body["meals"],replay_only=True)
        self.read_guests.assert_not_called()
        prepared=self.scope["prepare_specs"](self.body["meals"],self.event,list(self.snapshot))
        with self.assertRaises(ValueError):
            self.scope["_create_meals_for_event"](self.owner,self.event,self.body["request_id"],self.body["meals"],prepared=prepared,expected_guests=["U01"])
        self.native._save_conference.assert_not_called()
        self.assertEqual(self.inserted,[])
        invalid={**self.body["meals"][1],"guest_ids":["OUTSIDE"]}
        with self.assertRaises(d.Invalid):
            self.scope["prepare_specs"]([self.body["meals"][0],invalid],self.event,list(self.snapshot))
        self.native._save_conference.assert_not_called()

    def test_same_batch_replay_does_not_resolve_current_event_roster(self):
        dig=d.digest(self.body["meals"])
        self.read_prior.return_value=[Row(name="M1",conference="C1",event="E",payload_digest=dig,batch_position=1,
            venue_category="Kitchen",meal_starts_on="2027-01-02 12:00:00",meal_ends_on="2027-01-02 13:00:00"),
            Row(name="M2",conference="C2",event="E",payload_digest=dig,batch_position=2,
            venue_category="External",meal_starts_on="2027-01-02 18:30:00",meal_ends_on="2027-01-02 19:30:00")]
        result=self.scope["create_meals"]()
        self.assertTrue(result["repeated"])
        self.read_guests.assert_not_called()
        self.native._save_conference.assert_not_called()
        self.assertEqual(self.inserted,[])
        self.body["meals"]=[self.body["meals"][0]]
        with self.assertRaises(ValueError):
            self.scope["create_meals"]()
        self.native._save_conference.assert_not_called()


class HandoffAndEndTests(unittest.TestCase):
    def test_old_personal_history_no_first100_cap_and_linked_scope(self):
        import importlib
        pkg=importlib.import_module("food_order_app.vptutq_events")
        actor=Row(name="U",roles="User")
        principal=Row(user=actor)
        db=mock.Mock(exists=mock.Mock(return_value=True),get_value=mock.Mock(return_value="Đã chốt"))
        auth=types.SimpleNamespace(_deny=lambda: (_ for _ in ()).throw(Denied()))
        linked=types.SimpleNamespace(link=mock.Mock(return_value=None),
             permissions=mock.Mock(return_value={"read":False}))
        globals={"frappe":types.SimpleNamespace(db=db),"auth":auth,
             "_capabilities":lambda user:{"can_invites":True,"can_daily":True,"can_stats":False,"can_manage":False,"can_office":False},
             "_invites":mock.Mock(side_effect=AssertionError("do not query capped dashboard list")),
             "conference_api":types.SimpleNamespace(DRAFT="Bản nháp"),
             "access":types.SimpleNamespace(target=lambda conference:"/xac-nhan-com-hoi-nghi?conference="+conference)}
        f=function_source(Path("dashboard.py"),{"_destination"},globals)["_destination"]
        with mock.patch.object(pkg,"linked_scope",linked,create=True):
            self.assertEqual(f(principal,{"target":"history_conference","conference_id":"OLD"}),
                ("conference",None,"/xac-nhan-com-hoi-nghi?conference=OLD"))
            db.exists.assert_called_with("Conference Invitation",{"conference":"OLD","zalo_user":"U"})
            db.exists.return_value=False
            with self.assertRaises(Denied):f(principal,{"target":"history_conference","conference_id":"FOREIGN"})
            db.exists.return_value=True
            db.get_value.return_value="Bản nháp"
            with self.assertRaises(Denied):f(principal,{"target":"history_conference","conference_id":"DRAFT"})
            linked.link.return_value=Row(name="M")
            with self.assertRaises(Denied):f(principal,{"target":"history_conference","conference_id":"NEW"})
            db.get_value.return_value="Đã chốt"
            self.assertEqual(f(principal,{"target":"event_meal","conference_id":"NEW"})[2],
                             "/xac-nhan-com-hoi-nghi?conference=NEW")
        globals["_invites"].assert_not_called()

    def test_home_role_aware_inherited_and_phase2_menu(self):
        markup=(ROOT/"www/trang-chu.html").read_text()
        for kind in ("daily","payment","statistics"):
            self.assertNotIn("nav_card('"+kind+"',",markup)
        # Preserve phase2's scoped reports route, not the old conference-only report card.
        self.assertNotIn("nav_card('daily_reports',",markup)
        for path in ("/su-kien","/khach-moi","/nhom-khach-moi","/lich-su-ca-nhan","/bao-cao-su-kien"):
            self.assertIn('href="'+path+'"',markup)
        self.assertIn("{% if dashboard.can_office %}",markup)
        # Existing direct legacy targets remain in source.
        server=(ROOT/"dashboard.py").read_text()
        self.assertIn('return "payment", None, "/payment"',server)
        self.assertIn('path = "/vote" if target == "daily"',server)

    def test_linked_basic_edit_audit_k_notes_only(self):
        user=Row(name="K",roles="Quản trị bếp")
        body={"event_meal_id":"M","revision":1,"changes":{"notes":"Ghi nhận phục vụ"}}
        row=Row(name="M",event="E",conference="C",revision=1)
        conf=Row(notes="",save=mock.Mock())
        db=mock.Mock(sql=mock.Mock(return_value=[]))
        native=types.SimpleNamespace(_conference=mock.Mock(return_value=conf),_event=mock.Mock())
        events=types.SimpleNamespace(_audit=mock.Mock())
        a=types.SimpleNamespace(post_payload=lambda **kwargs:(user,body),checked_keys=lambda *args:None,
            checked=lambda f,*args,**kw:f(*args,**kw),EVENT_MEAL="VPTUTQ Event Meal")
        ident=types.SimpleNamespace(name_of=lambda user:"Bếp",deny=lambda:(_ for _ in ()).throw(Denied()))
        f=function_source(Path("vptutq_events/meal_service.py"),{"update_meal_basic"},{"a":a,"d":d,
             "_link_row":lambda *args,**kw:row,"linked_scope":types.SimpleNamespace(permissions=lambda *args,**kw:{"edit":False,"service":True}),
             "native":native,"events":events,"identity":ident,"frappe":types.SimpleNamespace(db=db)})["update_meal_basic"]
        self.assertEqual(f(),{"id":"M","revision":2,"changed":True})
        self.assertEqual(conf["notes"],"Ghi nhận phục vụ")
        events._audit.assert_called_once()
        native._event.assert_called_once()
        self.assertEqual(db.set_value.call_args.args,("VPTUTQ Event Meal","M","revision",2))
        body["changes"]={"venue":"Ngoài bếp"}
        with self.assertRaises(Denied):f()
        events._audit.assert_called_once()

    def test_terminal_end_audit_once_no_fake_served(self):
        now=datetime(2027,1,2,14)
        row=Row(name="M",event="E",conference="C",ended_on=None,meal_ends_on=datetime(2027,1,2,13))
        conf=types.SimpleNamespace(status="Đã chốt")
        db=mock.Mock(sql=mock.Mock(side_effect=[[row],[]]))
        native=types.SimpleNamespace(_conference=mock.Mock(return_value=conf),_close_if_due_locked=mock.Mock(return_value=False))
        audit=mock.Mock()
        f=function_source(Path("vptutq_events/meal_service.py"),{"finalize_due_meals"},{
            "frappe":types.SimpleNamespace(db=db,logger=lambda _:mock.Mock()),"now_datetime":lambda:now,"get_datetime":lambda x:x,
            "_link_row":lambda *args,**kw:row,"native":native,"a":types.SimpleNamespace(EVENT_MEAL="VPTUTQ Event Meal",AUDIT="VPTUTQ Event Audit",insert=audit),
            "d":d})["finalize_due_meals"]
        f();f()
        self.assertEqual(db.set_value.call_args.args,("VPTUTQ Event Meal","M",{"ended_on":now,"ended_native_state":"Đã chốt"}))
        db.set_value.assert_called_once();audit.assert_called_once();db.commit.assert_called_once()
        self.assertEqual(conf.status,"Đã chốt")


if __name__=="__main__":
    unittest.main()
