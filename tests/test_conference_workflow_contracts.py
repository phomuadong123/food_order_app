"""Application rule contracts, exercised in memory, not HTTP/browser/Frappe DB UAT."""
import ast
import json
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

from test_vptutq_release import ROOT, functions


class Row(dict):
    __getattr__ = dict.__getitem__


def throw(message, error=ValueError):
    raise error(message)


class ConferenceWorkflowContracts(unittest.TestCase):
    def setUp(self):
        self.when = datetime(2026, 4, 7, 8)
        self.start = self.when - timedelta(hours=1)
        self.end = self.when + timedelta(hours=1)
        self.user = SimpleNamespace(name="delegate-a", roles="User", is_active=1, zalo_id="synthetic-user", oa_follower=0)
        self.office = SimpleNamespace(name="office-qa", roles="Admin", is_active=1, zalo_id="synthetic-admin", oa_follower=0)
        self.kitchen = SimpleNamespace(name="kitchen-qa", roles="Quản trị bếp", is_active=1, zalo_id="synthetic-kitchen", oa_follower=0)
        self.access = SimpleNamespace(principal=Mock(return_value=self.user), no_store=Mock(),
                                      actor=Mock(return_value="Synthetic QA actor"))
        self.frappe = SimpleNamespace(throw=throw, PermissionError=PermissionError, parse_json=lambda x: x,
                                     as_json=lambda x: json.dumps(x, default=str), session=SimpleNamespace(user="Guest"))
        self.csrf = Mock()
        self.events = []
        self.auth = functions("conference/access.py", {"eligible", "capabilities", "role", "check_management"}, {
            "frappe": self.frappe, "MANAGER_ROLES": {"Admin","Quản trị bếp"},
            "principal":self.access.principal, "require_vote_csrf":self.csrf})
        self.access.check_management = self.auth["check_management"]
        self.access.role = self.auth["role"]
        self.access.capabilities = self.auth["capabilities"]

        # The inherited conference in this fixture is not linked to a Phase 2
        # event. Execute the real new scope helper against that exact fake
        # absence; do not bypass role checks or fake an allowed capability.
        def no_link(doctype, filters, fields, *, as_dict, for_update):
            self.assertEqual(doctype, "VPTUTQ Event Meal")
            self.assertEqual(filters, {"conference": "conf-a"})
            self.assertEqual(fields, ("name", "event", "venue_category"))
            self.assertTrue(as_dict and for_update)
            return None
        self.frappe.db = SimpleNamespace(get_value=Mock(side_effect=no_link))
        scope = functions("vptutq_events/linked_scope.py", {"link", "permissions", "require"}, {
            "frappe": self.frappe, "access": self.access, "LINK": "VPTUTQ Event Meal",
            "EVENT": "VPTUTQ Event", "DELEGATE": "VPTUTQ Event Delegate",
            "ASSIGNMENT": "VPTUTQ Meal Assignment"})
        self.linked_scope = SimpleNamespace(require=scope["require"])
        p = ROOT / "conference/api.py"
        tree = ast.parse(p.read_text(encoding="utf-8-sig"))
        constants = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                try:
                    constants[node.targets[0].id] = ast.literal_eval(node.value)
                except (ValueError,TypeError):
                    pass
        self.conf = SimpleNamespace(name="conf-a", status=constants["OPEN"], registration_starts_on=self.start,
                                    deadline=self.end, meals=[SimpleNamespace(name=n, meal_date="2026-04-07",
                                    meal_period=p, venue="QA") for n,p in (("a","Trưa"),("b","Tối"))],
                                    service=None, save=Mock())
        self.conf.db_set = Mock(side_effect=lambda field,value:setattr(self.conf,field,value))
        self.conf.get = lambda field,default=None:getattr(self.conf,field,default)
        self.invite = Row(name="invite-a",guest_name="Delegate A",answers=None)
        self.invite["save"]=Mock()
        self.own = Mock(return_value=self.invite.name)
        self.read_inv = Mock(return_value=self.invite)
        self.read_conf = Mock(return_value=self.conf)
        self.list_inv = Mock(side_effect=lambda *_args,**_kw:[Row(answers=self.invite.answers,name=self.invite.name)])
        self.api = functions("conference/api.py", {"_state","_require","_check","_data","_meal","_meals","_summary",
                             "response_group","respond","record_response","transition","update_service","_save_answers",
                             "_record_response","_transition","_update_service","_can_adjust_closed",
                             "_is_due","_snapshot","_finalize_locked","_close_if_due_locked","_actor_witness"},
                             {**constants,"access":self.access,"frappe":self.frappe,"_conference":self.read_conf,
                              "linked_scope":self.linked_scope,
                              "INVITABLE":tuple(constants[k] for k in ("DRAFT","SCHEDULED","OPEN")),
                              "get_datetime":lambda x:datetime.fromisoformat(x) if isinstance(x,str) else x,
                              "now_datetime":lambda:self.when,"require_vote_csrf":self.csrf,
                              "_own_invite":self.own,"_invitation":self.read_inv,"_invites":self.list_inv,
                              "_event":lambda *args,**kwargs:self.events.append(args[1:]),"json":json})

    def respond(self, selected, decline=False):
        return self.api["respond"]("conf-a",selected_meals=selected,decline=decline)

    def change(self,action,**args):
        self.access.principal.return_value=self.office
        return self.api["transition"]("conf-a",action,**args)

    def service(self, meal, state, note=""):
        self.access.principal.return_value=self.kitchen
        return self.api["update_service"]("conf-a",meal,state,note)

    def test_selected_meals_withdrawal_decline_and_idempotent_replay(self):
        self.assertTrue(self.respond(["a","b"]))
        self.assertEqual(json.loads(self.invite.answers),{"a":"yes","b":"yes"})
        self.assertTrue(self.respond(["b"]))
        self.assertEqual(json.loads(self.invite.answers),{"b":"yes"})
        self.assertEqual(self.events[-1][1]["before"],{"a":"yes","b":"yes"})
        self.assertFalse(self.respond(["b"]))
        self.assertEqual(len(self.events),2)
        with self.assertRaises(ValueError):
            self.respond([])
        self.assertEqual(len(self.events),2)
        self.assertTrue(self.respond([],decline=True))
        self.assertEqual(json.loads(self.invite.answers),{"a":"no","b":"no"})
        self.assertTrue(self.respond(["a"]))
        self.assertEqual(json.loads(self.invite.answers),{"a":"yes"})
        self.assertEqual(len(self.events),4)
        self.assertEqual(self.invite.save.call_count,4)

    def test_invitation_is_required_for_personal_response_including_kitchen(self):
        self.own.return_value=None
        for person in (self.user,self.kitchen):
            self.access.principal.return_value=person
            with self.assertRaises(PermissionError):
                self.respond(["a"])
            self.own.assert_called_with(self.conf,person)
        self.read_inv.assert_not_called()
        self.assertEqual(self.events,[])

    def test_conference_response_window_inclusive_start_exclusive_end(self):
        for offset,allowed in ((self.start-timedelta(seconds=1),False),(self.start,True),
                               (self.end-timedelta(seconds=1),True),(self.end,False)):
            self.when=offset
            with self.subTest(clock=offset):
                if allowed:
                    self.respond(["a"])
                else:
                    before=len(self.events)
                    with self.assertRaisesRegex(ValueError,"không nhận đăng ký"):
                        self.respond(["a"])
                    self.assertEqual(len(self.events),before)
        for state in ("CLOSED","CANCELLED"):
            self.conf.status=self.api[state]
            with self.subTest(state=state), self.assertRaises(ValueError):
                self.respond(["b"])
        self.assertEqual(json.loads(self.invite.answers),{"a":"yes"})

    def test_roles_checked_before_management_state_is_read_or_written(self):
        for person in (None,self.user,self.kitchen):
            self.access.principal.return_value=person
            with self.subTest(person=person), self.assertRaises(PermissionError):
                self.api["transition"]("conf-a","close")
        for person in (None,self.user,SimpleNamespace(roles="Admin",is_active=0,zalo_id=None,oa_follower=0)):
            self.access.principal.return_value=person
            with self.subTest(person=person), self.assertRaises(PermissionError):
                self.api["update_service"]("conf-a","a",self.api["SERVICE_STATES"][1])
        self.read_conf.assert_not_called()
        self.csrf.assert_not_called()
        self.assertFalse(self.events)

    def test_close_with_incomplete_answers_requires_confirmation_and_per_meal_snapshot(self):
        self.respond(["a"])
        with self.assertRaisesRegex(ValueError,"chưa phản hồi đủ"):
            self.change("close")
        self.conf.save.assert_not_called()
        self.assertFalse(hasattr(self.conf,"closure"))
        self.assertEqual(self.conf.status,self.api["OPEN"])
        self.assertEqual(self.change("close",accept_pending=True),self.api["CLOSED"])
        self.read_conf.assert_called_with("conf-a",True)
        self.list_inv.assert_called_with(self.conf,lock=True)
        snapshot=json.loads(self.conf.closure)
        self.assertEqual([(r["name"],r["quantity"]) for r in snapshot["summary"]["meals"]],[("a",1),("b",0)])
        self.assertEqual(snapshot["summary"]["totals"],dict(invited=1,yes=1,no=0,pending=0,partial=0,incomplete=1))
        self.assertEqual(self.conf.closed_by_zalo,self.office.name)
        self.access.principal.return_value=self.user
        with self.assertRaises(ValueError):
            self.respond(["b"])
        self.assertEqual(json.loads(self.conf.closure),snapshot)
        self.assertEqual(json.loads(self.invite.answers),{"a":"yes"})

    def test_service_progress_is_meal_local_and_only_while_closed(self):
        _,prepare,served=self.api["SERVICE_STATES"]
        with self.assertRaises(ValueError):
            self.service("a",prepare)
        self.change("close",accept_pending=True)
        snapshot=self.conf.closure
        self.service("a",prepare,"note A")
        self.service("a",prepare,"note A")
        self.conf.db_set.assert_called_once()
        self.assertEqual(json.loads(self.conf.service),{"a":{"note":"note A","status":prepare}})
        self.service("b",served)
        with self.assertRaisesRegex(ValueError,"chuyển tiến"):
            self.service("b",prepare)
        with self.assertRaises(ValueError):
            self.change("complete")
        self.assertEqual(json.loads(self.conf.service)["a"],{"status":prepare,"note":"note A"})
        self.service("a",served)
        self.assertEqual(self.change("complete"),self.api["DONE"])
        self.assertEqual(self.conf.closure,snapshot)

    def test_reopen_requires_reason_future_deadline_and_not_serving(self):
        self.change("close",accept_pending=True)
        old=self.conf.closure
        with self.assertRaisesRegex(ValueError,"lý do"):
            self.change("reopen",note="   ")
        self.when=self.end
        with self.assertRaises(ValueError):
            self.change("reopen",note="extend",deadline=self.when)
        self.assertEqual(self.conf.status,self.api["CLOSED"])
        self.assertEqual(self.change("reopen",note="extend",deadline=self.when+timedelta(hours=1)),self.api["OPEN"])
        self.assertEqual(self.conf.closure,old)
        self.assertIn("Lưu danh sách chốt",[x[0] for x in self.events])
        self.change("close",accept_pending=True)
        self.service("a",self.api["SERVICE_STATES"][1])
        with self.assertRaisesRegex(ValueError,"đã bắt đầu phục vụ"):
            self.change("reopen",note="extend")

    def test_override_requires_source_note_and_preserves_audit(self):
        self.access.principal.return_value=self.office
        for source,note in (("Điện thoại"," "),("unknown","note")):
            with self.assertRaises(ValueError):
                self.api["record_response"]("conf-a","invite-a",{"a":"yes"},source,note)
        self.assertFalse(self.events)
        self.api["record_response"]("conf-a","invite-a",{"a":"yes"},"Điện thoại"," follow up ")
        self.assertEqual(self.invite.response_source,"Điện thoại")
        self.assertEqual(self.invite.response_note,"follow up")
        details=self.events[-1][1]
        self.assertEqual((details["source"],details["note"],details["after"]),("Điện thoại","follow up",{"a":"yes"}))
