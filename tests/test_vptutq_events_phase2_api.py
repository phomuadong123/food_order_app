"""Run real Phase 2 RPC functions against a synthetic Frappe boundary.

These tests verify authorization, argument validation, SQL binding and service
calls. They do not claim MariaDB/Frappe migration or browser acceptance.
"""
import importlib
import json
import sys
import types
import unittest
from datetime import datetime,timedelta
from unittest import mock


class Row(dict):
    __getattr__ = dict.__getitem__
    __setattr__ = dict.__setitem__


class Validation(Exception):
    pass


class Permission(Exception):
    pass


class Phase2ApiTests(unittest.TestCase):
    def setUp(self):
        self.frappe = types.ModuleType("frappe")
        self.frappe.flags = Row(disable_traceback=False)
        self.frappe.local = Row()
        self.frappe.PermissionError = Permission
        self.frappe.whitelist = lambda **options: lambda fn: fn

        def throw(message, error=Validation):
            raise error(message)

        self.frappe.throw = throw
        self.frappe.db = mock.Mock()
        self.frappe.get_doc = mock.Mock()
        self.frappe.delete_doc = mock.Mock()
        self.frappe.get_all = mock.Mock()
        self.frappe.conf = {}
        self.utils = types.ModuleType("frappe.utils")
        self.utils.get_datetime = lambda value: value if isinstance(value,datetime) else datetime.fromisoformat(value)
        self.utils.now_datetime = lambda: datetime(2027,1,1,8)
        self.utils.add_to_date = lambda value, **kwargs: value + timedelta(**kwargs)
        self.dashboard = types.ModuleType("food_order_app.dashboard_auth")
        self.dashboard.current = mock.Mock()
        self.dashboard.require_post = mock.Mock()
        self.access = types.ModuleType("food_order_app.conference.access")
        self.access.no_store = mock.Mock()
        self.access.eligible = lambda user: bool(user and user.zalo_id and (user.is_active or user.oa_follower))
        self.access.role = lambda user: (user.roles or "") if user and user.is_active else ""
        self.parent = importlib.import_module("food_order_app")
        self.conference = importlib.import_module("food_order_app.conference")
        self.pkg = importlib.import_module("food_order_app.vptutq_events")
        self.patch = mock.patch.dict(sys.modules, {"frappe": self.frappe, "frappe.utils":self.utils,
             "food_order_app.dashboard_auth": self.dashboard, "food_order_app.conference.access": self.access})
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.addCleanup(self._clear)
        with mock.patch.object(self.parent, "dashboard_auth", self.dashboard, create=True), \
             mock.patch.object(self.conference, "access", self.access, create=True):
            for suffix in ("event_service", "api", "identity","notice_audit"):
                sys.modules.pop("food_order_app.vptutq_events." + suffix, None)
                if hasattr(self.pkg, suffix):
                    delattr(self.pkg, suffix)
            self.api = importlib.import_module("food_order_app.vptutq_events.api")
            self.event = importlib.import_module("food_order_app.vptutq_events.event_service")
        self.admin = Row(name="O1", roles="Admin", is_active=1, oa_follower=1, zalo_id="synthetic-owner")
        self.dashboard.current.return_value = Row(user=self.admin)
        self.dashboard.require_post.return_value = Row(user=self.admin)

    def _clear(self):
        for suffix in ("event_service", "api", "identity","notice_audit"):
            sys.modules.pop("food_order_app.vptutq_events." + suffix, None)
            if hasattr(self.pkg, suffix):
                delattr(self.pkg, suffix)

    def person(self, name="U1", available=1):
        return Row(name=name, full_name="Khách", mapped_real_name="Khách",mapped_zalo_name="Nickname",position="Chức vụ", organization="Đơn vị",
                   department="Phòng", available=available, metadata_id="M", pending_link=0, zalo_id="PRIVATE-TEST-ONLY")

    def request(self, data, csrf="test-value", fields=None, **changes):
        form = fields if fields is not None else {"payload": [json.dumps(data)], "dashboard_csrf": [csrf]}
        request = Row(method="POST", args={}, mimetype="application/x-www-form-urlencoded",
                      content_length=500, form=mock.Mock(to_dict=mock.Mock(return_value=form)))
        request.update(changes)
        self.frappe.local.request = request

    def test_directory_auth_no_raw_id_and_page(self):
        self.frappe.db.sql.side_effect = [[(3,)],[self.person("A")]]
        result = self.api.directory(search="_%", page=2, page_size=1)
        self.assertEqual(result["items"], [{"id":"A","full_name":"Khách","position":"Chức vụ",
                                           "organization":"Đơn vị","department":"Phòng","unit":"","available":True,
                                            "catalog":{"agency_id":"","unit_id":"","department_id":"","position_id":""},
                                            "catalog_state":{"agency_id":"legacy","unit_id":"missing","department_id":"legacy","position_id":"legacy"},
                                            "real_name":"Khách","zalo_name":"Nickname","display_name":"Khách","name_source":"real"}])
        self.assertTrue(result["has_next"])
        query, params = self.frappe.db.sql.call_args.args
        self.assertIn("u.oa_follower=1", query)
        self.assertIn("LIMIT %s OFFSET %s", query)
        self.assertEqual(params, (*(["%!_!%%"]*7),1,1))
        self.assertEqual((result["total_records"],result["total_pages"]),(3,3))
        self.access.no_store.assert_called()

    def test_roles_no_desk_or_inactive_admin_upgrade(self):
        for role, active in (("User",1), ("Quản trị bếp",1), ("Admin",0)):
            self.dashboard.current.return_value = Row(user=Row(name="X",roles=role,is_active=active,
                oa_follower=1,zalo_id="z"))
            with self.subTest(role=role,active=active), self.assertRaises(Permission):
                self.api.directory()
        self.dashboard.current.return_value = None
        with self.assertRaises(Permission):
            self.api.directory()
        self.frappe.db.sql.assert_not_called()

    def test_form_reject_duplicate_extra_and_origin_session(self):
        for fields in ({"payload":["{}","{}"],"dashboard_csrf":["x"]},
                       {"payload":["{}"],"dashboard_csrf":["x"],"role":["Admin"]}):
            self.request({}, fields=fields)
            with self.assertRaises(Permission):
                self.api.post_payload()
        self.request({}, args={"payload":"{}"})
        with self.assertRaises(Permission):
            self.api.post_payload()
        self.request({}, fields={"payload":['{"members":[],"members":[]}'], "dashboard_csrf":["x"]})
        with self.assertRaises(Validation):
            self.api.post_payload()
        self.request({"group_id":None})
        self.dashboard.require_post.side_effect = Permission("bad origin")
        with self.assertRaises(Permission):
            self.api.post_payload()

    def test_group_private_shared_role_boundary(self):
        self.frappe.db.get_value.return_value = Row(name="G",group_title="Nhóm", creator_zalo="O2",
                                                  visibility="Private", archived=0, revision=1)
        with self.assertRaises(Permission):
            self.api.group_selection("G")
        self.frappe.db.sql.assert_not_called()
        self.frappe.db.get_value.return_value.visibility = "Shared"
        self.frappe.db.sql.return_value = [Row(id="U1",available=1),Row(id="U2",available=0)]
        self.assertEqual(self.api.group_selection("G"),
                         {"id":"G","revision":1,"members":["U1","U2"],"available_members":["U1"]})
        with self.assertRaises(Permission):
            self.api._group_row("G",self.admin,edit=True)
        self.frappe.db.get_value.return_value.archived = 1
        with self.assertRaises(Permission):
            self.api.group_selection("G")

    def test_groups_list_tab_sql_excludes_private_of_other(self):
        self.frappe.db.sql.side_effect = [[(0,)]]
        result=self.api.groups(tab="shared",page="2",page_size="20")
        self.assertEqual((result["page"],result["total_records"]),(1,0))
        query,args = self.frappe.db.sql.call_args.args
        self.assertIn("g.creator_zalo<>%s AND g.visibility='Shared'", query)
        self.assertIn("COALESCE(g.archived,0)=0", query)
        self.assertEqual(args, ("O1","%%"))
        with self.assertRaises(Validation):
            self.api.groups(tab="all")

    def test_group_create_dedup_server_owner_and_unique_key(self):
        data={"group_id":None,"revision":None,"title":"Nhóm mới","visibility":"Private",
              "members":["U1","U2","U1"]}
        self.request(data)
        self.frappe.db.sql.return_value = [self.person("U1"),self.person("U2")]
        with mock.patch.object(self.api,"insert",side_effect=[Row(name="G",revision=1),None,None]) as insert:
            result = self.api.save_group()
        self.assertEqual(result,{"id":"G","revision":1,"member_count":2})
        self.assertEqual(insert.call_args_list[0].args,("VPTUTQ Guest Group",
            {"group_title":"Nhóm mới","visibility":"Private","creator_zalo":"O1","revision":1}))
        members = [call.args[1] for call in insert.call_args_list[1:]]
        self.assertEqual([m["zalo_user"] for m in members],["U1","U2"])
        self.assertNotEqual(members[0]["membership_key"],members[1]["membership_key"])

    def test_group_create_stale_follower_refused_before_insert(self):
        self.request({"group_id":None,"revision":None,"title":"Nhóm","visibility":"Shared","members":["U1","U2"]})
        self.frappe.db.sql.return_value = [self.person("U1")]
        with mock.patch.object(self.api,"insert") as insert, self.assertRaises(Validation):
            self.api.save_group()
        insert.assert_not_called()

    def test_revision_conflict_and_nonowner_update_refused(self):
        self.request({"group_id":"G","revision":1,"title":"Nhóm sửa","visibility":"Shared","members":["U1"]})
        self.frappe.db.get_value.return_value = Row(name="G",group_title="Before",creator_zalo="O1",
                                                  visibility="Shared",archived=0,revision=2)
        with self.assertRaises(Validation):
            self.api.save_group()
        self.frappe.get_doc.assert_not_called()
        self.frappe.db.get_value.return_value.creator_zalo="O2"
        with self.assertRaises(Permission):
            self.api.save_group()
        self.frappe.get_doc.assert_not_called()

    def test_profile_updates_only_overlay(self):
        self.request({"guest_id":"U1","position":"Trưởng phòng","organization":"Cơ quan","department":"Phòng A"})
        self.frappe.db.sql.return_value = [self.person("U1")]
        self.frappe.db.get_value.return_value = None
        with mock.patch.object(self.api,"insert") as insert:
            self.api.save_guest_profile()
        insert.assert_called_once_with("VPTUTQ Guest Profile", {"zalo_user":"U1",
            "position":"Trưởng phòng","organization":"Cơ quan","department":"Phòng A","updated_by_zalo":"O1"})

    def test_mutation_authority_from_current_identity_not_client(self):
        self.request({"group_id":None,"revision":None,"title":"Nhóm","visibility":"Shared","members":["U1"]})
        self.dashboard.require_post.return_value = Row(user=Row(name="F",roles="User",is_active=1,
                                                              oa_follower=1,zalo_id="guest"))
        with self.assertRaises(Permission):
            self.api.save_group()
        self.frappe.db.sql.assert_not_called()


    def test_current_group_revision_and_member_lock(self):
        # The *returned fields* must be the current locking read.
        self.frappe.db.get_value.return_value=Row(name="G",group_title="New",creator_zalo="O1",
            visibility="Shared",archived=0,revision=5)
        row=self.api._group_row("G",self.admin,edit=True,lock=True)
        self.assertEqual(row.revision,5)
        self.assertTrue(self.frappe.db.get_value.call_args.kwargs["for_update"])
        self.frappe.db.sql.return_value=[Row(name="M2",zalo_user="U2")]
        self.assertEqual(self.api._member_rows("G"),{"U2":"M2"})
        sql,params=self.frappe.db.sql.call_args.args
        self.assertIn("FOR UPDATE",sql)
        self.assertEqual(params[0],"G")

    def test_directory_search_matches_overlay_not_hidden_legacy(self):
        for field,legacy,catalogue in (("position","official_name","j.position_name"),("department","department","od.agency_name")):
            expression=f"CASE WHEN p.name IS NOT NULL THEN COALESCE({catalogue},p.{field},'') ELSE COALESCE(u.{legacy},'') END"
            self.assertIn(expression,self.api._DIRECTORY_COLUMNS)
            self.assertIn(expression,self.api._DIRECTORY_FILTER)

    def test_selection_people_only_explicit_current_ids(self):
        self.request({"guest_ids":["A","A","B"]})
        self.frappe.db.sql.return_value=[self.person("A")]
        result=self.api.selection_people()
        self.assertEqual([x["id"] for x in result["items"]],["A"])
        self.assertEqual(result["unavailable_ids"],["B"])
        sql,params=self.frappe.db.sql.call_args.args
        self.assertEqual(params,("A","B"))
        self.assertIn("u.oa_follower=1",sql)
    def event_payload(self):
        return {"metadata":{"title":"Hội nghị","event_type":"Hội nghị","organizer":"Đơn vị",
              "starts_on":"2027-01-02T08:30","ends_on":"2027-01-02T11:00","summary":"Nội dung",
              "venue":"","preparation":"","contact":""}, "response_deadline":"2027-01-02T10:00",
              "guest_ids":["U1","U2","U1"],"notify_ids":["U2","U2"],"milestones":{"creation":True,
              "before_24h":False,"before_1h":True,"start":False,"end":False},
              "request_id":"8221f857-f9a7-4a28-9dc8-20517969f497"}

    def doc(self, **values):
        defaults = dict(name="E",creator_zalo="O1",revision=1,event_code="SK-ONE",starts_on="2027-01-02 08:30:00",
                        ends_on="2027-01-02 11:00:00",response_deadline="2027-01-02 10:00:00",
                        creation="2027-01-01 08:00:00",title="Hội nghị",milestones="{}",
                        invitation_file=None,attachment_digest=None,summary="",preparation="",contact="",
                        event_type="Hội nghị",organizer="Đơn vị",venue="")
        defaults.update(values)
        row=Row(defaults)
        row.save=mock.Mock()
        return row

    def invite_doc(self):
        row=Row(name="I",event="E",zalo_user="U1",guest_name="Khách 1",position="",organization="Đơn vị",department="",
                response_state="Pending",substitute_name="",substitute_organization="",responded_on=None,response_source="")
        row.save=mock.Mock()
        return row

    def test_event_create_selected_snapshots_and_plans_only(self):
        body=self.event_payload()
        self.request(body)
        self.frappe.db.get_value.return_value=None
        self.frappe.db.sql.return_value=[self.person("U1"),self.person("U2")]
        calls=[]
        def insert(doctype,values):
            calls.append((doctype,values))
            if doctype==self.api.EVENT:
                return self.doc(**values)
            return Row(name="I"+str(len(calls)))
        with mock.patch.object(self.api,"insert",side_effect=insert), mock.patch.object(self.event,"_created",return_value={"id":"E"}) as result, \
             mock.patch.object(self.event,"create_form",return_value=(self.admin,body,("invite.pdf",b"synthetic"))), \
             mock.patch.object(self.event,"_attach"):
            self.assertEqual(self.api.create_event(),{"id":"E"})
        result.assert_called_once_with("E",repeated=False)
        self.assertEqual(calls[0][1]["creator_zalo"],"O1")
        self.assertEqual(calls[0][1]["response_deadline"],"2027-01-02 10:00:00")
        guests=[r for name,r in calls if name==self.api.GUEST]
        self.assertEqual([r["zalo_user"] for r in guests],["U1","U2"])
        self.assertEqual([r["notify_selected"] for r in guests],[0,1])
        self.assertEqual({r["response_state"] for r in guests},{"Pending"})
        notices=[r for name,r in calls if name==self.api.NOTICE]
        self.assertEqual(len(notices),4)
        self.assertEqual({r["recipient_zalo"] for r in notices},{"U2","O1"})
        self.assertEqual({r["state"] for r in notices},{"Planned"})
        self.assertEqual({r["milestone"] for r in notices},{"creation","before_1h"})
        self.assertEqual(calls[-1][0],self.api.AUDIT)

    def test_compound_event_meal_preflight_digest_order_and_exact_replay(self):
        from food_order_app.vptutq_events import domain as d
        body=self.event_payload()
        first={"title":"Bữa một","organizer_agency":"AG","meal_period":"Trưa","venue":"Bếp","venue_category":"Kitchen",
            "meal_starts_on":"2027-01-02T12:00","meal_ends_on":"2027-01-02T13:00","registration_starts_on":None,
            "deadline":"2027-01-02T11:00","guest_ids":None,"notify_ids":[],"notify_times":[],"open_registration":False}
        body["meals"]=[first,{**first,"title":"Bữa hai","guest_ids":["U2"]}]
        file=("invite.pdf",b"synthetic")
        # Compile the exact production preparation entry points, not a
        # permissive stub. Native Frappe persistence is still synthetic.
        import ast
        from pathlib import Path
        source=Path(__file__).resolve().parents[1]/"food_order_app"/"vptutq_events"/"meal_service.py"
        nodes=[n for n in ast.parse(source.read_text(encoding="utf8")).body
               if isinstance(n,ast.FunctionDef) and n.name in ("request_specs","prepare_specs")]
        self.assertEqual({n.name for n in nodes},{"request_specs","prepare_specs"})
        namespace={"a":self.api,"d":d,"frappe":self.frappe}
        exec(compile(ast.Module(body=nodes,type_ignores=[]),str(source),"exec"),namespace)
        real_preparer=namespace["prepare_specs"]
        calls=[]
        def prepare(*args):
            calls.append("prepare")
            return real_preparer(*args)
        meal=types.SimpleNamespace(
            request_specs=mock.Mock(side_effect=namespace["request_specs"]),
            prepare_specs=mock.Mock(side_effect=prepare),
            _create_meals_for_event=mock.Mock(side_effect=lambda *args,**kw:calls.append("meals") or {"items":[{"conference_id":"C1"},{"conference_id":"C2"}]}))
        self.frappe.db.get_value.return_value=None
        self.frappe.db.sql.return_value=[self.person("U1"),self.person("U2")]
        inserts=[]
        def insert(kind,values):
            calls.append(kind);inserts.append((kind,values))
            return self.doc(**values) if kind==self.api.EVENT else Row(name="I"+str(len(inserts)))
        with mock.patch.object(self.pkg,"meal_service",meal,create=True), mock.patch.dict(sys.modules,{"food_order_app.vptutq_events.meal_service":meal}), \
             mock.patch.object(self.event,"create_form",return_value=(self.admin,body,file)), \
             mock.patch.object(self.api,"insert",side_effect=insert) as save, \
             mock.patch.object(self.event,"_created",side_effect=lambda *a,**kw:calls.append("readback") or {"id":"E","repeated":kw["repeated"]}), \
             mock.patch.object(self.event,"_event",return_value=self.doc()), \
             mock.patch.object(self.event,"_attach",side_effect=lambda *a:calls.append("attach")) as attach:
            result=self.api.create_event()
            self.assertEqual(result["meal_count"],2)
            self.assertEqual(result["meals"],[{"conference_id":"C1"},{"conference_id":"C2"}])
            self.assertEqual(calls[0],"prepare")
            self.assertEqual(calls[-3:],["meals","readback","attach"])
            digest=d.digest([d.event_metadata(body["metadata"]),d.optional_deadline(body["response_deadline"]),
                ["U1","U2"],["U2"],body["milestones"],self.event._file_digest(file),["linked-event-meals-v1",body["meals"]]])
            self.assertEqual(inserts[0][1]["payload_digest"],digest)
            kw=meal._create_meals_for_event.call_args.kwargs
            self.assertEqual([item["guest_ids"] for item in kw["prepared"]],[("U1","U2"),("U2",)])
            self.assertEqual([item["deadline"] for item in kw["prepared"]],["2027-01-02 11:00:00"]*2)
            self.assertIsInstance(meal.prepare_specs.call_args.args[2],list)
            self.assertEqual(set(kw["expected_guests"]),{"U1","U2"})
            self.frappe.db.get_value.return_value=Row(name="E",creator_zalo="O1",payload_digest=digest)
            calls.clear();save.reset_mock();attach.reset_mock();meal.prepare_specs.reset_mock()
            replay=self.api.create_event()
            self.assertTrue(replay["repeated"])
            self.assertEqual(replay["meals"],result["meals"])
            self.assertEqual(meal._create_meals_for_event.call_args.kwargs,{"replay_only":True})
            self.assertEqual(calls,["readback","meals"])
            save.assert_not_called();attach.assert_not_called();meal.prepare_specs.assert_not_called()
            body["meals"]=[{**first,"title":"Khác"}]
            with self.assertRaises(Validation):self.api.create_event()
            save.assert_not_called();attach.assert_not_called()

    def test_compound_invalid_prepared_specs_refuses_before_event_insert(self):
        body=self.event_payload();body["meals"]=[{"synthetic":"invalid"}]
        meal=types.SimpleNamespace(request_specs=mock.Mock(),prepare_specs=mock.Mock(side_effect=Validation("invalid meal")),_create_meals_for_event=mock.Mock())
        self.frappe.db.get_value.return_value=None
        self.frappe.db.sql.return_value=[self.person("U1"),self.person("U2")]
        with mock.patch.object(self.pkg,"meal_service",meal,create=True),mock.patch.dict(sys.modules,{"food_order_app.vptutq_events.meal_service":meal}), \
             mock.patch.object(self.event,"create_form",return_value=(self.admin,body,("invite.pdf",b"synthetic"))), \
             mock.patch.object(self.api,"insert") as insert,mock.patch.object(self.event,"_attach") as attach:
            with self.assertRaises(Validation):self.api.create_event()
            insert.assert_not_called();attach.assert_not_called();meal._create_meals_for_event.assert_not_called()

    def test_attachment_uses_native_private_file_controller_and_stored_bytes(self):
        doc=self.doc()
        attached=Row(name="FILE",attached_to_doctype=self.api.EVENT,attached_to_name="E",is_private=1)
        candidate=types.SimpleNamespace(insert=mock.Mock(return_value=attached))
        stored=Row(file_size=9,get_content=mock.Mock(return_value=b"synthetic"))
        self.frappe.get_doc.side_effect=[candidate,stored]
        self.event._attach(doc,("invite.pdf",b"synthetic"))
        args=self.frappe.get_doc.call_args_list[0].args[0]
        self.assertEqual(args,dict(doctype="File",file_name="invite.pdf",content=b"synthetic",
                                  attached_to_doctype=self.api.EVENT,attached_to_name="E",is_private=1))
        candidate.insert.assert_called_once_with(ignore_permissions=True)
        self.assertEqual(doc.invitation_file,"FILE")
        self.assertEqual(doc.attachment_digest,self.event.sha256(b"synthetic").hexdigest())
        doc.save.assert_called_once_with(ignore_permissions=True)
        doc.save.reset_mock();self.frappe.get_doc.side_effect=[candidate,Row(file_size=9,get_content=lambda:b"different")]
        with self.assertRaises(Validation):self.event._attach(doc,("invite.pdf",b"synthetic"))
        doc.save.assert_not_called()

    def test_event_idempotent_same_payload_and_conflicting_replay(self):
        body=self.event_payload()
        self.request(body)
        from food_order_app.vptutq_events import domain as d
        values=d.event_metadata(body["metadata"])
        payload_digest=d.digest([values,d.optional_deadline(body["response_deadline"]),["U1","U2"],["U2"],body["milestones"],None])
        self.frappe.db.get_value.return_value=Row(name="E",creator_zalo="O1",payload_digest=payload_digest)
        with mock.patch.object(self.event,"_created",return_value={"id":"E","repeated":True}) as result, mock.patch.object(self.api,"insert") as insert:
            self.assertTrue(self.api.create_event()["repeated"])
            result.assert_called_once_with("E",repeated=True)
            insert.assert_not_called()
            body["meals"]=[]
            self.request(body)
            self.assertTrue(self.api.create_event()["repeated"])
            insert.assert_not_called()
            self.frappe.db.get_value.return_value.payload_digest="different"
            with self.assertRaises(Validation):
                self.api.create_event()
            insert.assert_not_called()

    def test_replay_readback_current_event_and_child_rows(self):
        self.frappe.db.get_value.return_value=Row(name="E",event_code="SK-ONE",revision=2)
        self.frappe.db.sql.side_effect=[[Row(name="I1"),Row(name="I2")],
                                       [Row(name="N1",state="Planned",verification_state="Not evaluated"),Row(name="N2",state="Sent",verification_state="Verified success"),Row(name="N3",state="Sent",verification_state="Legacy unverified")]]
        result=self.event._created("E",repeated=True)
        self.assertEqual(result,{"id":"E","event_code":"SK-ONE","revision":2,"repeated":True,
                                 "guest_count":2,"notice_count":3,"sent_count":1})
        self.assertTrue(self.frappe.db.get_value.call_args.kwargs["for_update"])
        self.assertEqual(len(self.frappe.db.sql.call_args_list),2)
        self.assertTrue(all("FOR UPDATE" in call.args[0] for call in self.frappe.db.sql.call_args_list))
        self.frappe.get_doc.assert_not_called()
        self.frappe.db.count.assert_not_called()

    def test_missing_explicit_cutoff_refuses_before_any_event_write(self):
        body=self.event_payload()
        body["response_deadline"]=None
        self.request(body)
        with mock.patch.object(self.api,"insert") as insert,self.assertRaises(Validation):
            self.api.create_event()
        insert.assert_not_called()
        self.frappe.db.sql.assert_not_called()

    def test_prestart_event_edit_withdrawal_retains_history_and_no_resend(self):
        body=self.event_payload()
        edit={key:value for key,value in body.items() if key!="request_id"}
        edit.update(event_id="E",revision=1,attachment_action="keep",guest_ids=["U1","U3"],notify_ids=["U1","U3"])
        doc=self.doc(invitation_file="F",attachment_digest="digest")
        rows={}
        for name in ("U1","U2"):
            rows[name]=Row(name="I"+name,zalo_user=name,guest_name=name,position="",organization="",department="",
                response_state="Attend" if name=="U2" else "Pending",substitute_name="",substitute_organization="",
                responded_on="2027-01-01 07:00:00" if name=="U2" else None,notify_selected=1,is_current=1,guest_visible=1)
        from food_order_app.vptutq_events import domain as d
        sent=Row(name="Nold",notice_key=d.digest(["event-notice-v1","E","Guest","U1","creation"]),
            recipient_zalo="U1",milestone="creation",kind="Guest",purpose="Invitation",state="Sent",attempt_count=1,invitation="IU1")
        self.frappe.db.sql.side_effect=[[],[sent]]
        inserts=[]
        def insert(doctype,values):
            inserts.append((doctype,values))
            return Row(name="I3")
        with mock.patch.object(self.event,"create_form",return_value=(self.admin,edit,None)), \
             mock.patch.object(self.event,"_event",return_value=doc),mock.patch.object(self.event,"_all_invites",return_value=rows), \
             mock.patch.object(self.api,"_people",return_value={"U3":{"full_name":"Khách 3","position":"","organization":"","department":""}}), \
             mock.patch.object(self.api,"insert",side_effect=insert):
            self.assertEqual(self.api.update_event(),{"id":"E","revision":2,"guest_count":2})
        withdrawal=[c.args[2] for c in self.frappe.db.set_value.call_args_list if len(c.args)>2 and c.args[:2]==(self.api.GUEST,"IU2")][0]
        self.assertEqual(withdrawal["is_current"],0)
        snapshot=json.loads(withdrawal["withdrawn_snapshot"])
        self.assertEqual(snapshot["response_state"],"Attend")
        self.assertEqual(snapshot["metadata"]["title"],"Hội nghị")
        self.assertFalse(any(c.args[1]=="Nold" for c in self.frappe.db.set_value.call_args_list))
        notices=[v for table,v in inserts if table==self.api.NOTICE and v["kind"]=="Guest" and v["recipient_zalo"]=="U1"]
        self.assertFalse(any(row["purpose"]=="Invitation" for row in notices))
        self.assertEqual(doc.revision,2)

    def test_prestart_edit_linked_guest_conflict_no_mutation(self):
        body=self.event_payload()
        edit={k:v for k,v in body.items() if k!="request_id"}
        edit.update(event_id="E",revision=1,attachment_action="keep",guest_ids=["U1"],notify_ids=[])
        rows={"U2":Row(name="I2",is_current=1,guest_name="U2")}
        self.frappe.db.sql.return_value=[(1,)]
        with mock.patch.object(self.event,"create_form",return_value=(self.admin,edit,None)), \
             mock.patch.object(self.event,"_event",return_value=self.doc()),mock.patch.object(self.event,"_all_invites",return_value=rows), \
             mock.patch.object(self.api,"insert") as insert,self.assertRaises(Validation):
            self.api.update_event()
        self.frappe.db.set_value.assert_not_called()
        insert.assert_not_called()

    def test_event_reply_substitution_own_cutoff_and_no_double_audit(self):
        user=Row(name="U1",roles="User",is_active=1,oa_follower=1,zalo_id="z")
        self.dashboard.require_post.return_value=Row(user=user)
        self.request({"event_id":"E","state":"Substitute","substitute_name":"Người B","substitute_organization":"Đơn vị B"})
        doc=self.doc()
        invite=self.invite_doc()
        with mock.patch.object(self.event,"_event",return_value=doc), mock.patch.object(self.event,"_invite",return_value=invite) as own, mock.patch.object(self.event,"_audit") as audit:
            response=self.api.respond()
            self.assertEqual(response["response_state"],"Substitute")
            self.assertEqual(response["substitute_name"],"Người B")
            own.assert_called_with("E","U1",lock=True)
            audit.assert_called_once()
            invite.save.assert_called_once()
            self.api.respond()
            audit.assert_called_once()
            invite.save.assert_called_once()
            doc.response_deadline="2027-01-01 08:00:00"
            with self.assertRaises(Validation):
                self.api.respond()
            doc.response_deadline=None
            with self.assertRaises(Validation):
                self.api.respond()
        with mock.patch.object(self.event,"_event",return_value=doc),mock.patch.object(self.event,"_invite",return_value=None):
            with self.assertRaises(Permission):
                self.api.respond()

    def test_event_basic_only_owner_or_explicit_delegate(self):
        self.request({"event_id":"E","revision":1,"changes":{"title":"Tên mới"}})
        doc=self.doc(creator_zalo="O2",ends_on="2026-12-31 11:00:00",starts_on="2026-12-31 08:00:00")
        with mock.patch.object(self.event,"_event",return_value=doc),mock.patch.object(self.event,"_audit") as audit:
            self.frappe.db.get_value.return_value=None
            with self.assertRaises(Permission):
                self.api.update_basic()
            self.frappe.db.get_value.return_value="GRANT"
            self.frappe.db.sql.return_value=[]
            self.assertEqual(self.api.update_basic(),{"id":"E","revision":2,"changed":True})
            self.frappe.db.get_value.assert_called_with("VPTUTQ Event Delegate",{"event":"E","zalo_user":"O1","enabled":1},"name",for_update=True)
            audit.assert_called_once()
            self.assertEqual(audit.call_args.args[3]["state"],"Ended")
            self.assertEqual(doc.title,"Tên mới")
            self.request({"event_id":"E","revision":2,"changes":{"starts_on":"2027-01-10T08:00"}})
            with self.assertRaises(Validation):
                self.api.update_basic()

    def test_nonowner_guest_only_own_event_and_private_download(self):
        user=Row(name="U1",roles="User",is_active=1,oa_follower=1,zalo_id="z")
        self.dashboard.current.return_value=Row(user=user)
        import hashlib
        content=b"%PDF example synthetic"
        doc=self.doc(invitation_file="F",attachment_digest=hashlib.sha256(content).hexdigest())
        file=Row(is_private=1,attached_to_doctype=self.api.EVENT,attached_to_name="E",file_name="invitation.pdf",
                 file_size=len(content),get_content=mock.Mock(return_value=content))
        self.frappe.get_doc.return_value=file
        self.frappe.local.response={}
        with mock.patch.object(self.event,"_event",return_value=doc),mock.patch.object(self.event,"_invite",return_value=None):
            with self.assertRaises(Permission):
                self.api.download_invitation("E")
            self.frappe.get_doc.assert_not_called()
        with mock.patch.object(self.event,"_event",return_value=doc),mock.patch.object(self.event,"_invite",return_value=self.invite_doc()):
            self.api.download_invitation("E")
            self.assertEqual(self.frappe.local.response,{"type":"download","filename":"invitation.pdf",
                             "filecontent":content,"display_content_as":"attachment"})
            # Native File.get_content may return UTF-8 text for a byte-exact
            # valid PDF. Keep the original download bytes, never a text file.
            file.get_content.return_value=content.decode("utf-8")
            self.api.download_invitation("E")
            self.assertEqual(self.frappe.local.response["filecontent"],content)
            for value,size in ((b"x"*len(content),len(content)),(content,len(content)+1),
                               (None,len(content)),("\ud800",len(content)),(content,True)):
                file.get_content.return_value=value
                file.file_size=size
                with self.assertRaises(Validation):
                    self.api.download_invitation("E")
            file.file_size=len(content)
            file.get_content.return_value=content
            self.frappe.conf["max_file_size"]=len(content)-1
            with self.assertRaises(Validation):
                self.api.download_invitation("E")
            self.frappe.conf.pop("max_file_size")
            file.attached_to_name="E2"
            with self.assertRaises(Permission):
                self.api.download_invitation("E")

    def test_meal_event_filter_uses_same_scoped_count_and_requires_admin(self):
        self.frappe.db.sql.side_effect=[[(0,)]]
        result=self.api.list_events(meal_eligible="1")
        self.assertEqual(result["total_records"],0)
        query,params=self.frappe.db.sql.call_args.args
        self.assertIn("e.ends_on>%s",query)
        self.assertIn("e.creator_zalo=%s OR EXISTS",query)
        self.assertIn("g.zalo_user=%s AND g.enabled=1",query)
        self.assertEqual(params[-2:],("O1","O1"))
        self.frappe.db.sql.reset_mock()
        for invalid in ("2",True,"yes",[],None):
            with self.assertRaises(Validation):self.api.list_events(meal_eligible=invalid)
        self.dashboard.current.return_value=Row(user=Row(name="U1",roles="User",is_active=1,oa_follower=1,zalo_id="z"))
        with self.assertRaises(Permission):self.api.list_events(meal_eligible=1)
        self.frappe.db.sql.assert_not_called()

    def test_guest_event_listing_forces_own_invites(self):
        self.dashboard.current.return_value=Row(user=Row(name="U1",roles="User",is_active=1,oa_follower=1,zalo_id="z"))
        self.frappe.db.sql.side_effect=[[(0,)]]
        result=self.api.list_events()
        sql,args=self.frappe.db.sql.call_args.args
        self.assertIn("i.zalo_user=%s",sql)
        self.assertEqual(args[-1],"U1");self.assertEqual(result["total_records"],0)
        with self.assertRaises(Permission):
            self.api.list_events(owner="others")


if __name__ == "__main__":
    unittest.main()
