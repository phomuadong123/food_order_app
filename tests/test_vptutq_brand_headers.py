"""Offline render checks for the two exact VPTUTQ header families (no site/DB/provider)."""
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import re
import runpy
import sys
import unittest

try:
    from jinja2 import Environment
except ImportError:
    Environment = None

APP = Path(__file__).resolve().parents[1] / "food_order_app"
UNIT = "VĂN PHÒNG TỈNH UỶ TỈNH TUYÊN QUANG"
TITLE = "HỆ THỐNG QUẢN LÝ HỘI NGHỊ"
COPYRIGHT = "Bản quyền thuộc Văn phòng Tỉnh uỷ tỉnh Tuyên Quang"
PROVIDER = "Cung cấp bởi VNPT Tuyên Quang"
BRAND_HEADER = "templates/includes/vptutq_header.html"
LEGACY_HEADERS = ("www/vote.html", "www/payment.html", "www/lunch_extension_statistics.html", "www/nap-tien-trai-nghiem.html")
SHARED_PAGES = ("www/trang-chu.html", "www/com-hoi-nghi.html", "www/xac-nhan-com-hoi-nghi.html", "www/trai-nghiem.html", "www/thong-tin-ca-nhan.html", "templates/includes/vptutq_events_shell.html")


def read(path):
    return (APP / path).read_text(encoding="utf-8")


def brand(logo=""):
    with patch.dict(sys.modules, {"frappe": SimpleNamespace(conf={"vptutq_brand_logo": logo})}):
        ns = runpy.run_path(str(APP / "branding.py"))
        return ns["vptutq_brand"]()


def fragment(path, tag, classes):
    regex = r'<'+tag+r' class="(?:'+classes+r')(?: [^"]*)?">.*?</'+tag+r'>'
    return re.search(regex,read(path),re.S).group()


def render_header(path, *, logo="", person="Nguyễn Văn An", presentation=False):
    source = fragment(path,"header","vpt-brand|vnpt-header-main")
    return Environment(autoescape=True).from_string(source).render(
        brand=brand(logo), person=person, show_conference_person=True, presentation=presentation)


class Text(HTMLParser):
    def __init__(self,html):
        super().__init__(convert_charrefs=True)
        self.words=[]
        self.feed(html)
    def handle_data(self,d):
        if d.strip(): self.words.append(d.strip())


@unittest.skipIf(Environment is None,"Jinja2 required")
class BrandHeaders(unittest.TestCase):
    def test_all_customer_and_existing_qa_headers_use_canonical_uppercase(self):
        for path in (BRAND_HEADER,*LEGACY_HEADERS):
            for presentation in (False,True):
                with self.subTest(path=path,presentation=presentation):
                    words=Text(render_header(path,presentation=presentation)).words
                    self.assertEqual(words[:2],[UNIT,TITLE])
                    if path==BRAND_HEADER:
                        self.assertIn("Xin chào, Nguyễn Văn An",words)
        for path in SHARED_PAGES:
            self.assertIn(BRAND_HEADER,read(path))

    def test_exact_copyright_and_retained_provider_for_every_footer(self):
        for path in (*LEGACY_HEADERS,*SHARED_PAGES):
            with self.subTest(path=path):
                source=fragment(path,"footer","vpt-footer|vnpt-footer-wrapper")
                words=Text(Environment(autoescape=True).from_string(source).render(brand=brand())).words
                self.assertEqual(words,[COPYRIGHT,PROVIDER])

    def test_login_and_experience_h1_inherit_canonical_title(self):
        for path in ("www/trang-chu.html","www/trai-nghiem.html"):
            source=read(path)
            heading=re.search(r"<h1(?: [^>]*)?>.*?</h1>",source,re.S).group()
            words=Text(Environment(autoescape=True).from_string(heading).render(brand=brand())).words
            self.assertEqual(words,["Hệ thống quản lý hội nghị"])
        self.assertIn("brand.title ~ ' | ' ~ brand.unit",read("www/trai-nghiem.html"))
        import ast
        for path,label in (("www/trai_nghiem.py",""),("www/thong_tin_ca_nhan.py","Thông tin cá nhân | ")):
            node=next(n for n in ast.parse(read(path)).body if isinstance(n,ast.FunctionDef) and n.name=="get_context")
            ns={"frappe":SimpleNamespace(local=SimpleNamespace(request=SimpleNamespace(args={}))),
                "brand":brand,"grant":lambda:True,
                "access":SimpleNamespace(no_store=lambda:None),
                "personal_profile":SimpleNamespace(header_context=lambda context:True)}
            exec(compile(ast.Module(body=[node],type_ignores=[]),path,"exec"),ns)
            context=SimpleNamespace();ns["get_context"](context)
            self.assertEqual(context.title,label+"Hệ thống quản lý hội nghị")
        old_name="hệ thống quản lý "+"bếp ăn"
        for p in APP.rglob("*"):
            if p.is_file() and p.suffix in (".py",".html",".js",".json",".css"):
                self.assertNotIn(old_name,p.read_text(encoding="utf-8",errors="replace").casefold(),str(p))

    def test_native_document_title_inheritance_does_not_override_controller(self):
        # Frappe v15 base.html renders this title block. Render the full actual
        # child templates through a minimal parent using the same block, so
        # top-level Jinja assignments can override the controller as in WSGI.
        from jinja2 import DictLoader
        canonical = "Hệ thống quản lý hội nghị"
        native_parent = "<title>{% block title %}{{ title | striptags }}{% endblock %}</title>"
        for path, label in (("www/trang-chu.html", "Trang chủ"),
                            ("www/thong-tin-ca-nhan.html", "Thông tin cá nhân")):
            with self.subTest(path=path):
                expected = label + " | " + canonical
                loader = DictLoader({"templates/web.html": native_parent, path: read(path)})
                html = Environment(loader=loader, autoescape=True).get_template(path).render(
                    title=expected, brand=brand())
                self.assertEqual(Text(html).words, [expected])

    def test_business_brand_constants_and_no_header_css_cache_split(self):
        values=brand()
        self.assertEqual(values["unit"],"Văn phòng Tỉnh uỷ tỉnh Tuyên Quang")
        self.assertEqual(values["title"],"Hệ thống quản lý hội nghị")
        self.assertEqual(values["short"],"Đặt cơm hằng ngày")
        for path in (BRAND_HEADER,*LEGACY_HEADERS):
            self.assertIn("/assets/food_order_app/css/vptutq_theme.css?v=15",read(path))
