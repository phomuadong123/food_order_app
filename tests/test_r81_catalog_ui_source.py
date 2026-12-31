"""Exact route/navigation and sensitive profile UI source-only regression."""
from pathlib import Path
import unittest
from jinja2 import Environment,FileSystemLoader

APP=Path(__file__).resolve().parents[1]/"food_order_app"
def src(rel):return (APP/rel).read_text(encoding="utf8")

class CatalogueUI(unittest.TestCase):
    def test_navigation_real_shell_and_role_scope(self):
        env=Environment(loader=FileSystemLoader(str(APP)),autoescape=True)
        shell=env.get_template("templates/includes/vptutq_events_shell.html")
        brand=dict(title="QA",unit="QA",copyright_lines=[],logo="",header_logo="")
        for role,kitchen in ((True,False),(False,True),(False,False)):
            html=shell.render(page_key="events",event_admin=role,event_kitchen=kitchen,brand=brand,person="QA")
            self.assertEqual("href=\"/danh-muc-dung-chung\"" in html,role)
            self.assertNotIn("vptutq_catalog_admin.js",html)
        html=shell.render(page_key="catalog",event_admin=True,event_kitchen=False,brand=brand,person="QA")
        self.assertIn('href="/danh-muc-dung-chung" aria-current="page"',html)
        self.assertIn("vptutq_catalog_admin.css?v=1",html)
        self.assertLess(html.index("vptutq_events_base.js?v=9"),html.index("vptutq_catalog_admin.js?v=1"))
        home=src("www/trang-chu.html")
        idx=home.index('href="/danh-muc-dung-chung"')
        self.assertGreater(idx,home.rfind("{% if dashboard.can_office %}",0,idx))
        self.assertIn('get_page_context(context, "catalog")',src("www/danh_muc_dung_chung.py"))
        self.assertIn('request.args.to_dict(flat=False)=={"view":["organization-catalog"]}',src("www/khach_moi.py"))
    def test_sensitive_data_stays_self_only(self):
        profile=src("public/js/vptutq_profile.js")
        self.assertIn('payload.ethnicity_ref=ethnicitySelector.values().ethnicity.id||""',profile)
        self.assertIn('payload.ethnicity_clear=true',profile)
        self.assertNotIn('payload.ethnicity=',profile)
        self.assertNotIn('name="ethnicity"',src("www/thong-tin-ca-nhan.html"))
        self.assertIn('id="vpt-profile-ethnicity"',src("www/thong-tin-ca-nhan.html"))
        admin=src("public/js/vptutq_catalog_admin.js")
        self.assertNotIn("usage_count",admin)
        for key in ("org_manage_list","org_manage_export","org_save_item","org_set_item_state"):
            self.assertIn(key,admin)
        self.assertIn("if(!U.admin||!Org)",admin)
        self.assertIn("file.files?.[0]!==lockedFile",admin)
        self.assertIn("disabled:!r.valid",admin)
        css=src("public/css/vptutq_catalog_admin.css")
        self.assertIn("min-height:44px",css)
        self.assertIn("grid-template-columns:repeat(2,minmax(0,1fr))",css)

if __name__=="__main__":unittest.main()
