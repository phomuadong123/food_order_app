"""Header-only names: current raw display and labelled business provenance stay distinct."""
from pathlib import Path
from types import SimpleNamespace
import runpy,unittest
from jinja2 import Environment
APP=Path(__file__).resolve().parents[1]/"food_order_app"
N=runpy.run_path(str(APP/"person_names.py"))
class GreetingOnly(unittest.TestCase):
    def test_current_preferred_name_and_provenance(self):
        for row,wanted in (({"real_name":"  Nguyễn An ","full_name":"Nick"},"Nguyễn An"),
                           ({"real_name":" ","full_name":"  Nick  "},"Nick"),
                           (SimpleNamespace(real_name="",full_name="Tên Zalo: Nick"),"Tên Zalo: Nick"),
                           ({},N["UNKNOWN"]),(None,N["UNKNOWN"])):
            self.assertEqual(N["greeting"](row),wanted)
        row={"real_name":"","full_name":"Nick"}
        self.assertEqual(N["value"](row),"Tên Zalo: Nick")
        self.assertEqual(N["fields"](row)["name_source"],"zalo")
        self.assertEqual(N["actor"](row)["actor_name"],"Tên Zalo: Nick")
        self.assertEqual(N["recorded"]("Nick","zalo")["display_name"],"Tên Zalo: Nick")
        self.assertIn("Tên Zalo: ",N["sql_display"]("u"))
    def test_shared_header_escape_and_role_native_logout(self):
        template=Environment(autoescape=True).from_string((APP/"templates/includes/vptutq_header.html").read_text(encoding="utf-8"))
        row={"real_name":"","full_name":"<b>Nick</b>"}
        html=template.render(brand=dict(unit="QA",title="QA",logo=""),profile_available=True,profile_role_label="QA Role",
            profile_dashboard_csrf="qa-dash",profile_frappe_csrf="qa-native",person=N["greeting"](row))
        self.assertIn("Xin chào, &lt;b&gt;Nick&lt;/b&gt;",html)
        self.assertNotIn("Tên Zalo: ",html);self.assertNotIn("<b>Nick</b>",html)
        self.assertIn("QA Role",html);self.assertIn('method="post" action="/api/method/food_order_app.dashboard.logout"',html)
        self.assertIn('name="csrf_token" value="qa-native"',html);self.assertIn('name="dashboard_csrf" value="qa-dash"',html)
    def test_only_greeting_paths_use_new_helper(self):
        access=(APP/"conference/access.py").read_text(encoding="utf-8")
        self.assertIn("return presentation_name(user) or person_names.value(user)",access)
        self.assertIn("return presentation_name(user) or person_names.greeting(user)",access)
        for path,text in (("dashboard.py","person=access.greeting_name_of(user)"),("vptutq_event_pages.py","context.person = person_names.greeting(user)"),
            ("personal_profile.py","context.person=person_names.greeting(principal.user)"),("conference/api.py","person=access.greeting_name_of(user)"),
            ("www/com_hoi_nghi.py","context.person = access.greeting_name_of(user)"),("www/lunch_extension_statistics.py","context.person = access.greeting_name_of(profile)")):
            self.assertIn(text,(APP/path).read_text(encoding="utf-8"))
        vote=(APP/"www/vote.html").read_text(encoding="utf-8")
        self.assertIn("escapeHtml(accountName)",vote);self.assertIn("cleanGreetingName(statusRes.message.real_name)",vote);self.assertIn("cleanGreetingName(statusRes.message.zalo_name)",vote)
        profile=(APP/"public/js/vptutq_profile.js").read_text(encoding="utf-8")
        self.assertIn('greeting.textContent="Xin chào, "+greetingName',profile)
        self.assertIn("vptutq_profile.js?v=3",(APP/"www/thong-tin-ca-nhan.html").read_text(encoding="utf-8"))
if __name__=="__main__":unittest.main()
