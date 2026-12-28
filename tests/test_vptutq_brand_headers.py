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
TITLE = "HỆ THỐNG QUẢN LÝ BẾP ĂN"
COPYRIGHT = "Bản quyền thuộc Văn phòng Tỉnh uỷ tỉnh Tuyên Quang"
PROVIDER = "Cung cấp bởi VNPT Tuyên Quang"
BRAND_HEADER = "templates/includes/vptutq_header.html"
LEGACY_HEADERS = ("www/vote.html", "www/payment.html", "www/lunch_extension_statistics.html", "www/nap-tien-trai-nghiem.html")
SHARED_PAGES = ("www/trang-chu.html", "www/com-hoi-nghi.html", "www/xac-nhan-com-hoi-nghi.html", "www/trai-nghiem.html", "templates/includes/vptutq_events_shell.html")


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

    def test_business_brand_constants_unchanged_and_no_header_css_cache_split(self):
        values=brand()
        self.assertEqual(values["unit"],"Văn phòng Tỉnh uỷ tỉnh Tuyên Quang")
        self.assertEqual(values["title"],"Hệ thống quản lý Bếp ăn")
        for path in (BRAND_HEADER,*LEGACY_HEADERS):
            self.assertIn("/assets/food_order_app/css/vptutq_theme.css?v=11",read(path))
