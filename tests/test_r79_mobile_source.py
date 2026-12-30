"""Narrow R79 source tests; no network/native site."""
import pathlib,runpy,sys,unittest
from unittest.mock import patch
from types import SimpleNamespace
from html.parser import HTMLParser
from jinja2 import Environment
APP=pathlib.Path(__file__).resolve().parents[1]/"food_order_app"
HEADER=APP/"templates/includes/vptutq_header.html"
HIGH="/files/vptutq-logo-tuyen-quang-824c934b-447.png"
OLD="/files/vptutq-logo-tuyen-quang-0e65e796-52.png"
def brand(conf):
    with patch.dict(sys.modules,{"frappe":SimpleNamespace(conf=conf)}):
        return runpy.run_path(str(APP/"branding.py"))["vptutq_brand"]()
class Tree(HTMLParser):
    def __init__(self,s):
        super().__init__();self.stack=[];self.nodes=[];self.feed(s)
    def handle_starttag(self,tag,attrs):
        a=dict(attrs);self.nodes.append((tag,a,[x for x in self.stack]))
        if tag not in ("img","input","link","meta","br"):self.stack.append((tag,a))
    def handle_endtag(self,tag):
        if self.stack and self.stack[-1][0]==tag:self.stack.pop()
def render(**kwargs):
    return Environment(autoescape=True).from_string(HEADER.read_text(encoding="utf8")).render(
      brand=brand({"vptutq_brand_logo":OLD,"vptutq_brand_header_logo":HIGH}),person="Synthetic QA",
      show_conference_person=True,**kwargs)
class Tests(unittest.TestCase):
    def test_exact_header_logo_only_and_fallback(self):
        for cfg,want in (({},OLD),({"vptutq_brand_header_logo":"https://foreign.invalid/x"},OLD),({"vptutq_brand_header_logo":HIGH},HIGH)):
            v=brand({"vptutq_brand_logo":OLD,**cfg});self.assertEqual(v["logo"],OLD);self.assertEqual(v["header_logo"],want)
        t=Tree(render());img=[a for tag,a,p in t.nodes if tag=="img"];self.assertEqual(img[0]["src"],HIGH)
        self.assertFalse(any(tag=="form" for tag,a,p in t.nodes))
    def test_profile_and_logout_same_native_dropdown(self):
        t=Tree(render(profile_available=True,profile_role_label="Quản trị",profile_dashboard_csrf="dashboard",profile_frappe_csrf="native"))
        panel=lambda parents:any(a.get("class")=="vpt-account-panel" for tag,a in parents)
        forms=[a for tag,a,p in t.nodes if tag=="form" and panel(p)]
        self.assertEqual(len(forms),1)
        self.assertEqual(forms[0]["method"],"post");self.assertEqual(forms[0]["action"],"/api/method/food_order_app.dashboard.logout")
        self.assertEqual({a["name"]:a["value"] for tag,a,p in t.nodes if tag=="input" and panel(p)},{"csrf_token":"native","dashboard_csrf":"dashboard"})
        self.assertTrue(any(tag=="a" and a.get("href")=="/thong-tin-ca-nhan" and panel(p) for tag,a,p in t.nodes))
        self.assertEqual(sum(tag=="form" for tag,a,p in t.nodes),1)
    def test_home_without_profile_still_dropdown_only_logout(self):
        t=Tree(render(dashboard=SimpleNamespace(authenticated=True,role="Guest QA",dashboard_csrf="dash",csrf_token="native")))
        form=[(a,p) for tag,a,p in t.nodes if tag=="form"];self.assertEqual(len(form),1)
        self.assertTrue(any(a.get("class")=="vpt-account-panel" for tag,a in form[0][1]))
        self.assertFalse(any(tag=="a" and a.get("href")=="/thong-tin-ca-nhan" for tag,a,p in t.nodes))
    def test_modal_source_no_business_mutation_or_duplicate(self):
        c=(APP/"public/js/conference.js").read_text(encoding="utf8")
        self.assertIn("if (submit) form.append(errorMessage",c);self.assertIn("heading.focus({preventScroll:true})",c)
        self.assertIn('class:"vpt-dialog-choice"',c);self.assertIn("target.focus({preventScroll:true})",c); self.assertIn("if(target?.isConnected && !target.disabled)",c); self.assertIn("modalButton(",c)
        e=(APP/"public/js/vptutq_events_base.js").read_text(encoding="utf8")
        self.assertIn("onlyClose?null:footer",e);self.assertIn("titleNode.focus({preventScroll:true})",e)
        self.assertIn("if(dialogBusy)return",e);self.assertIn("modalDirty&&modalDirty()",e)
    def test_white_on_red_wcag_aa(self):
        def l(h):
            v=[int(h[i:i+2],16)/255 for i in (0,2,4)]
            z=[x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4 for x in v];return sum(x*y for x,y in zip(z,(.2126,.7152,.0722)))
        self.assertGreater((l("ffffff")+.05)/(l("c90013")+.05),4.5)
        css=(APP/"public/css/vptutq_theme.css").read_text(encoding="utf8")
        self.assertIn("color:#fff;background:var(--vpt-brand-red)",css);self.assertIn("grid-template-columns:minmax(0,1fr)",css)
if __name__=="__main__":unittest.main()
