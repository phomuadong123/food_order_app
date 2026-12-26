"""Report entrypoint contract on synthetic rows; SQLite is not a load test."""
import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_vptutq_release import functions


class DailyTotalsTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("CREATE TABLE [tabLunch Session] (name, session_name, date)")
        self.conn.execute("CREATE TABLE [tabLunch Order] (session, is_active)")
        self.conn.executemany("INSERT INTO [tabLunch Session] VALUES (?, ?, ?)", [
            ("before", "QA", "2026-12-19"), ("first", "QA", "2026-12-20"),
            ("other", "Other", "2026-12-20"), ("combined", "QA", "2026-12-21"),
            ("after", "QA", "2026-12-22"), ("invalid", "QA", None)])
        self.conn.executemany("INSERT INTO [tabLunch Order] VALUES (?, ?)", [
            ("before", 1), ("first", 1), ("first", 0), ("other", 1),
            ("combined", 1), ("combined", 1), ("after", 1), ("invalid", 1)])
        self.db = SimpleNamespace(sql=Mock(side_effect=self.sql))
        self.flags = SimpleNamespace(vptutq_presentation=None)
        self.access = Mock()
        self.plan = Mock(return_value=[dict(meal_date="2026-12-20", meal_period="Trưa", quantity=3,
                                            conference="conf", conference_name="Hội nghị")])
        self.run_report = functions("conference/api.py", {"daily_totals"}, {
            "access": self.access, "frappe": SimpleNamespace(flags=self.flags, db=self.db),
            "PERIODS": ["Sáng", "Trưa", "Tối"], "service_plan": self.plan})["daily_totals"]
        self.returned = []

    def sql(self, query, params, as_dict):
        self.assertTrue(as_dict)
        self.assertIn("GROUP BY", query)
        rows = [SimpleNamespace(**dict(row)) for row in self.conn.execute(query.replace("%s", "?"), params)]
        self.returned.append(len(rows))
        return rows

    def test_daily_scope_counts_only_active_orders_and_groups_multiple_sessions(self):
        rows = self.run_report("2026-12-20", "2026-12-21", kind="daily")
        self.assertEqual([(r["date"], r["total"]) for r in rows],
                         [("2026-12-20", 2), ("2026-12-21", 2)])
        self.access.check_management.assert_called_once_with("kitchen")
        self.assertEqual(self.returned, [2])
        self.plan.assert_not_called()

    def test_day_filter_merges_with_conference_only_once(self):
        rows = self.run_report("2026-12-20", "2026-12-20")
        self.assertEqual([(r["daily"], r["conference"], r["total"]) for r in rows], [(2, 3, 5)])
        rows = self.run_report("2026-12-20", "2026-12-20", breakdown=True)
        self.assertEqual([(r["period"], r["total"]) for r in rows], [("Cơm hằng ngày", 2), ("Trưa", 3)])

    def test_conference_filter_does_not_include_daily_orders(self):
        self.assertEqual(self.run_report(conference="conf")[0]["daily"], 0)
        self.db.sql.assert_not_called()

    def test_demo_counts_only_whitelisted_qa_sessions(self):
        self.flags.vptutq_presentation = True
        module = SimpleNamespace(SESSION_NAMES={"first": "QA"})
        with patch.dict("sys.modules", {"food_order_app.demo_fixtures": module}):
            self.assertEqual(self.run_report("2026-12-20","2026-12-20",kind="daily")[0]["total"], 1)
            module.SESSION_NAMES = {}
            self.assertEqual(self.run_report(kind="daily"), [])

    def test_working_set_depends_on_days_not_number_of_matching_orders(self):
        self.conn.executemany("INSERT INTO [tabLunch Order] VALUES (?, 1)", [("first",)] * 2000)
        self.assertEqual(self.run_report("2026-12-20", "2026-12-20", kind="daily")[0]["total"], 2002)
        self.assertEqual(self.returned, [1])
