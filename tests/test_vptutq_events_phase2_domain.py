"""Targeted pure contract tests for Phase 2 additions (no provider/Frappe runtime)."""
import json
from datetime import datetime, timedelta
from pathlib import Path

import unittest

from food_order_app.vptutq_events import domain as d


def meta(**changes):
    result = dict(title="Hội nghị chuyên môn", event_type="Hội nghị", organizer="Đơn vị A",
                  starts_on="2027-01-10T08:30", ends_on="2027-01-10T11:00",
                  summary="Tóm tắt\nNội dung", venue="Phòng họp", preparation="", contact="")
    result.update(changes)
    return result


def flags(**changes):
    value = dict.fromkeys(d.MILESTONES, False)
    value.update(changes)
    return value


class Phase2DomainTests(unittest.TestCase):
    def test_group_selection_dedup_and_scope(self):
        assert d.selected_ids(["A", "B", "A", "C", "B"]) == ("A", "B", "C")
        assert d.group_metadata("  Nhóm ", "Shared", ["A", "A"]) == {
            "group_title": "Nhóm", "visibility": "Shared", "members": ("A",)}
        assert d.can_read_group("A", "A", "Private", False)
        assert not d.can_read_group("B", "A", "Private", False)
        assert d.can_read_group("B", "A", "Shared", False)
        assert not d.can_edit_group("B", "A", False)
        assert not d.can_read_group("A", "A", "Shared", True)
        assert not d.can_edit_group("A", "A", True)


    def test_invalid_selection(self):
        for value in (None, "A", [None], [""], [" A"], ["A\n"], [True], [], ["x"*141]):
            with self.subTest(value=value), self.assertRaises(d.Invalid):
                d.selected_ids(value, minimum=1)


    def test_page_bounds_and_literal_search(self):
        assert d.pagination("2", "25") == (2, 25, 25)
        assert d.like_term("  a_%!  ") == "%a!_!%!!%"
        for page in (0, -1, True, "01", "1.0", "10001", "1e2", " 1"):
            with self.assertRaises(d.Invalid):
                d.pagination(page)
        with self.assertRaises(d.Invalid):
            d.pagination(1, 101)


    def test_event_fields_and_timestamps(self):
        result = d.event_metadata(meta())
        assert result["starts_on"] == "2027-01-10 08:30:00"
        assert result["ends_on"] == "2027-01-10 11:00:00"
        assert d.event_metadata(meta(venue=""))["venue"] == ""
        for bad in (dict(title=""), dict(title="x"*141), dict(creator="A"), dict(event_type="Admin"),
                    dict(starts_on="2027-02-30T08:30"), dict(starts_on="2027-01-10T08:30+07:00"),
                    dict(ends_on="2027-01-10T08:30"), dict(contact="x\x00")):
            with self.assertRaises(d.Invalid):
                d.event_metadata(meta(**bad))


    def test_lifecycle_boundary(self):
        start, end = datetime(2027,1,10,8), datetime(2027,1,10,11)
        assert d.lifecycle(start, end, now=start-timedelta(seconds=1)) == "Upcoming"
        assert d.lifecycle(start, end, now=start) == "Ongoing"
        assert d.lifecycle(start, end, now=end-timedelta(seconds=1)) == "Ongoing"
        assert d.lifecycle(start, end, now=end) == "Ended"


    def test_recipient_subset_and_milestones(self):
        guests, recipients, selected = d.notice_selection(["A","B","A"], ["B","B"], flags(start=True))
        assert guests == ("A","B") and recipients == ("B",)
        assert selected["start"] and not selected["creation"]
        for bad in (["C"], None):
            with self.assertRaises(d.Invalid):
                d.notice_selection(["A","B"], bad, flags())
        with self.assertRaises(d.Invalid):
            d.notice_selection(["A"], ["A"], {"bogus": True})
        with self.assertRaises(d.Invalid):
            d.notice_selection(["A"], ["A"], flags(start="false"))


    def test_notice_plan_creator_and_guest_unique_no_dispatch(self):
        now = datetime(2027,1,9,9)
        rows = d.notice_plan("EVENT1", "A", ["A","B","A"], ["A"], flags(**dict.fromkeys(d.MILESTONES, True)),
                             "2027-01-10 08:30:00", "2027-01-10 11:00:00", created_on=now)
        assert len(rows) == 10
        assert len({row["notice_key"] for row in rows}) == 10
        assert {(row["recipient"], row["kind"]) for row in rows} == {("A","Guest"),("A","Creator")}
        assert all(row["state"] == "Needs review" for row in rows if row["milestone"] == "before_24h")
        assert all(row["state"] == "Planned" for row in rows if row["milestone"] != "before_24h")
        assert all(row["due_on"] == "2027-01-10 07:30:00" for row in rows if row["milestone"] == "before_1h")
        assert not any(row["state"] in {"Sent","Sending"} for row in rows)
        repeated = d.notice_plan("EVENT1", "A", ["A","B"], ["A"], flags(**dict.fromkeys(d.MILESTONES, True)),
                                 "2027-01-10 08:30:00", "2027-01-10 11:00:00", created_on=now)
        assert repeated == rows


    def test_notice_disabled_and_creator_recap_separate(self):
        now = datetime(2027,1,1)
        assert d.notice_plan("E", "O", ["X"], [], flags(), "2027-01-02T08:00", "2027-01-02T09:00", created_on=now) == ()
        result = d.notice_plan("E", "O", ["X"], [], flags(creation=True), "2027-01-02T08:00",
                               "2027-01-02T09:00", created_on=now)
        assert len(result) == 1 and result[0]["kind"] == "Creator" and result[0]["recipient"] == "O"


    def test_per_meal_default_and_subset(self):
        assert d.include_meal_guests(["A","B","C","B"]) == ("A","B","C")
        assert d.include_meal_guests(["A","B","C"], ["B","B"]) == ("B",)
        with self.assertRaises(d.Invalid):
            d.include_meal_guests(["A","B"], ["C"])
        with self.assertRaises(d.Invalid):
            d.include_meal_guests(["A","B"], [])


    def test_explicit_cutoff_and_substitution_policy(self):
        start,end = datetime(2027,1,1,8),datetime(2027,1,1,11)
        assert not d.can_respond(None,end,start)
        assert d.can_respond(end-timedelta(hours=1),end,start)
        assert not d.can_respond(end-timedelta(hours=1),end,end-timedelta(hours=1))
        assert not d.can_respond(end+timedelta(hours=1),end,end)
        assert d.response_value("Substitute","Người B","Đơn vị B") == {
            "response_state":"Substitute","substitute_name":"Người B","substitute_organization":"Đơn vị B"}
        for state,name,org in (("Substitute","","B"),("Substitute","B",""),("Pending","",""),("Attend","B","C")):
            with self.subTest(state=state),self.assertRaises(d.Invalid):
                d.response_value(state,name,org)
        assert d.response_value("Absent")["substitute_name"] == ""

    def test_basic_edit_whitelist(self):
        assert d.basic_changes({"title":"  Tên mới  ","contact":"A"}) == {"title":"Tên mới","contact":"A"}
        for key in ("starts_on","ends_on","response_deadline","guest_ids","milestones","organizer","venue","event_type","invitation_file"):
            with self.subTest(key=key),self.assertRaises(d.Invalid):
                d.basic_changes({key:"not allowed"})

    def test_response_counts_no_substitute_guess(self):
        assert d.response_summary(["Attend", "Absent", "Substitute", "Pending", "Attend"]) == {
            "Pending": 1, "Attend": 2, "Absent": 1, "Substitute": 1}
        with self.assertRaises(d.Invalid):
            d.response_summary(["Sent"])


    def test_additive_doctypes_distinct_unique_keys(self):
        root = Path(__file__).parents[1] / "food_order_app/food_order_app/doctype"
        expected = {"vptutq_guest_profile": "zalo_user", "vptutq_event": "event_code",
                    "vptutq_group_member": "membership_key", "vptutq_event_guest": "invite_key",
                    "vptutq_event_notice": "notice_key", "vptutq_event_meal": "conference",
                    "vptutq_guest_group": None, "vptutq_event_audit": None}
        for name, unique in expected.items():
            data = json.loads((root/name/(name+".json")).read_text())
            fields = {row["fieldname"]: row for row in data["fields"]}
            assert set(data["field_order"]) == set(fields)
            assert data["name"].startswith("VPTUTQ ")
            assert data["permissions"] == [{"role": "System Manager", "read": 1}]
            if unique:
                assert fields[unique]["unique"] == 1 and fields[unique]["read_only"] == 1
        event = json.loads((root/"vptutq_event/vptutq_event.json").read_text())
        assert {x["fieldname"] for x in event["fields"] if x.get("unique")} == {"event_code", "creation_key"}
        meal = json.loads((root/"vptutq_event_meal/vptutq_event_meal.json").read_text())
        assert {row["fieldname"]: row.get("options") for row in meal["fields"]}["conference"] == "Meal Conference"


if __name__ == "__main__":
    unittest.main()
