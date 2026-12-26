"""Offline QA origin policy contracts, no Frappe process, network or credentials."""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest

from food_order_app import qa_origin as q

ROOT = Path(__file__).resolve().parents[1]


class OriginContracts(unittest.TestCase):
    def conf(self, value="http://127.0.0.1:18188", **overrides):
        return dict({"vptutq_demo": True, "vptutq_qa_site": "vptutq-qa.localhost",
                     "vptutq_qa_origin": value, "host_name": value}, **overrides)

    def origin(self, value="http://127.0.0.1:18188", **overrides):
        return q.configured("vptutq-qa.localhost", self.conf(value, **overrides))

    def test_explicit_site_and_origin(self):
        self.assertIsNone(q.configured("vptutq.localhost", {}))
        self.assertIsNone(q.configured("other.localhost", self.conf()))
        self.assertIsNone(q.configured("vptutq-qa.localhost", self.conf(vptutq_qa_site="elsewhere")))
        self.assertIsNone(q.configured("vptutq-qa.localhost", self.conf(vptutq_demo="true")))
        self.assertIsNone(self.origin(host_name="http://localhost:18189"))
        self.assertTrue(self.origin().loopback)
        self.assertIsNone(q.configured("vptutq.localhost", self.conf()))

    def test_explicit_site_binding_cannot_fall_back_to_legacy(self):
        legacy = "vptutq.localhost"
        original = self.conf()
        del original["vptutq_qa_site"]
        self.assertTrue(q.configured(legacy, original))
        self.assertIsNone(q.configured("vptutq-qa.localhost", original))
        self.assertTrue(q.configured(legacy, self.conf(vptutq_qa_site=legacy)))
        for binding in ("vptutq-qa.localhost", "vptutq-qa-local.localhost", "elsewhere", None, ""):
            with self.subTest(binding=binding):
                self.assertIsNone(q.configured(legacy, self.conf(vptutq_qa_site=binding)))
        self.assertIsNone(q.configured("unrelated.localhost", self.conf(vptutq_qa_site="unrelated.localhost")))

    def test_no_unapproved_or_shared_origins(self):
        for raw in (None, "", "http://localhost", "http://localhost:8085", "http://localhost:70000",
                    "https://other.example", "http://qa.example:18188", "http://localhost:10",
                    "http://localhost:18188/a", "http://localhost:18188?a=b",
                    "http://localhost:18188#tag", "http://fred@localhost:18188",
                    " http://localhost:18188", "http://localhost:18188\n", "https://127.0.0.2",
                    "https://show-0000000000000000.uat.example"):
            with self.subTest(raw=raw):
                self.assertIsNone(self.origin(raw))

    def test_slot_requires_matching_scheme_host_port(self):
        slot = "1" * 16
        origin = self.origin()
        host = "show-" + slot + ".localhost:18188"
        self.assertEqual(origin.slot_origin(slot), "http://" + host)
        self.assertEqual(q.match_slot(origin, SimpleNamespace(scheme="http",host=host))[1], slot)
        for h, s in ((host, "https"), (host.replace(":18188", ":8085"), "http"),
                     (host.replace("localhost", "other.example"), "http"), ("localhost:18188", "http")):
            self.assertIsNone(q.match_slot(origin, SimpleNamespace(host=h, scheme=s)))
        self.assertTrue(q.reserved(host))
        self.assertIsNone(q.match_slot(None, SimpleNamespace(host=host, scheme="http")))
        for invalid in ("", "1" * 17, "site.localhost", None):
            with self.assertRaises(ValueError):
                origin.slot_origin(invalid)

    def test_https_requires_extra_opt_in_and_dedicated_site(self):
        base = "https://uat.example.test"
        self.assertIsNone(self.origin(base, vptutq_qa_https_enabled="true"))
        approved = self.origin(base, vptutq_qa_https_enabled=True)
        self.assertEqual(approved.scheme, "https")
        self.assertFalse(approved.loopback)
        self.assertIsNone(q.configured("production.example.test", self.conf(base, vptutq_qa_https_enabled=True)))
        request = SimpleNamespace(host="show-" + "2"*16 + ".uat.example.test", scheme="https")
        self.assertIsNotNone(q.match_slot(approved, request))
        self.assertFalse(q.local_mock_request(approved, SimpleNamespace(host=approved.host, scheme="https")))

    def test_legacy_handlers_require_exact_loopback(self):
        origin = self.origin()
        self.assertTrue(q.local_mock_request(origin, SimpleNamespace(host=origin.authority, scheme="http")))
        for request in (None, SimpleNamespace(host="localhost:8085", scheme="http"),
                        SimpleNamespace(host="other.example:18188", scheme="http"),
                        SimpleNamespace(host=origin.authority, scheme="https")):
            self.assertFalse(q.local_mock_request(origin, request))

    def test_mismatched_slot_denied_before_application_fallthrough(self):
        source=(ROOT/"food_order_app/demo_access.py").read_text()
        tree=ast.parse(source)
        handler=next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name=="check_request")
        def deny(): raise PermissionError("Denied")
        env={"match_host":lambda:None, "_deny":deny, "qa_origin":q,
             "frappe":SimpleNamespace(local=SimpleNamespace(request=SimpleNamespace(host="show-"+ "3"*16+".localhost:8085")))}
        exec(compile(ast.Module([handler], []), "<handler>", "exec"),env)
        with self.assertRaises(PermissionError): env["check_request"]()
        env["frappe"].local.request.host="ordinary.example"
        self.assertIsNone(env["check_request"]())

    def test_disabled_before_preparing_any_fixture(self):
        source=(ROOT/"food_order_app/demo_access.py").read_text()
        tree=ast.parse(source)
        issuer=next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name=="issue")
        def deny(): raise PermissionError("Denied")
        env={"enabled":lambda:False,"_deny":deny}
        exec(compile(ast.Module([issuer], []), "<issuer>", "exec"),env)
        with self.assertRaises(PermissionError): env["issue"]()
