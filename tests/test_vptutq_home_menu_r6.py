"""Render the exact R6 Home Jinja template; no DB/OAuth/browser/provider.
Actual backend role/referrer/CSRF and browser acceptance are separate.
"""
from html.parser import HTMLParser
from pathlib import Path
import unittest
try:
    from jinja2 import ChoiceLoader,DictLoader,Environment,FileSystemLoader,select_autoescape
except ImportError:
    Environment=None

ROOT=Path(__file__).resolve().parents[1]/"food_order_app"
ENTER="/api/method/food_order_app.dashboard.enter"
START="/api/method/food_order_app.dashboard.start_dashboard"
PRIVATE_ROUTES={"/su-kien","/khach-moi","/nhom-khach-moi","/lich-su-ca-nhan","/bao-cao-su-kien"}
BASE='<!doctype html><html><head><title>{{ title }}</title></head><body>{% block navbar %}{% endblock %}{% block content %}{% endblock %}{% block footer %}{% endblock %}</body></html>'
BRAND={"unit":"Văn phòng Tỉnh ủy Tuyên Quang","logo":"","title":"Hệ thống quản lý Bếp ăn","copyright_lines":("Hệ thống quản lý Bếp ăn",)}
class Page(HTMLParser):
    def __init__(self,markup):
        super().__init__(convert_charrefs=True);self.forms=[];self.get_forms=[];self.current=None;self.links=[];self.text=[];self.meta=[];self.timelines=[];self.clocks=[];self.feed(markup)
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if "data-vpt-timeline-slot" in attrs:self.timelines.append(attrs)
        if "data-vpt-timeline-clock" in attrs:self.clocks.append(attrs["data-vpt-timeline-clock"])
        if tag=="form":
            assert self.current is None;self.current={"attrs":attrs,"inputs":{},"buttons":[]};(self.forms if attrs.get("method")=="post" else self.get_forms).append(self.current)
        elif tag=="input" and self.current is not None:
            name=attrs.get("name");assert name and name not in self.current["inputs"];self.current["inputs"][name]=attrs.get("value")
        elif tag=="button" and self.current is not None:self.current["buttons"].append(attrs)
        elif tag=="a":self.links.append(attrs)
        elif tag=="meta":self.meta.append(attrs)
    def handle_endtag(self,tag):
        if tag=="form":self.current=None
    def handle_data(self,data):self.text.append(data)
    @property
    def words(self):return " ".join(x.strip() for x in self.text if x.strip())

def model(role,*,session=True,finance=True,extension=True,invite=True,login=True):
    active=role in ("U","K","O");manager=role in ("K","O");admin=role=="O";follower=role=="G";auth=role!="ANON"
    caps=dict(can_daily=active,can_payment=active,can_manage=manager,can_stats=manager and extension,can_office=admin,can_invites=active or follower)
    return dict(authenticated=auth,login_available=login,person="Người dùng hợp lệ",role={"U":"Người dùng","K":"Quản trị bếp","O":"Quản trị","G":"Đại biểu","X":"Chưa được cấp quyền","ANON":""}[role],notice="" if active or follower else "Vui lòng xác thực.",
        **caps,session={"name":"session-synthetic-R6","title":"Bữa trưa hằng ngày","date_label":"27/12/2026","status":"Đang mở"} if active and session else None,
        finance_available=bool(active and finance),csrf_token="framework-synthetic-R6",dashboard_csrf="dashboard-synthetic-R6",
        invites=[{"name":"invite-synthetic-R6","title":"Hội nghị của tôi","status":"Đang lấy ý kiến","deadline_label":"11:30 ngày 27/12/2026"}] if caps["can_invites"] and invite else [],invite_search="",invite_pager={"page":1,"page_size":20,"total_records":int(caps["can_invites"] and invite),"total_pages":1})

@unittest.skipIf(Environment is None,"Jinja2 required; run targeted test using Frappe-compatible Python")
class HomeMenuR6Tests(unittest.TestCase):
    def render(self,d):
        env=Environment(loader=ChoiceLoader([DictLoader({"templates/web.html":BASE}),FileSystemLoader(str(ROOT))]),autoescape=select_autoescape(("html","xml")))
        handoff=bool(d["authenticated"] and (d["can_manage"] or d["invites"] or d["can_payment"] or (d["session"] and (d["can_daily"] or d["can_stats"]))))
        return Page(env.get_template("www/trang-chu.html").render(brand=BRAND,dashboard=d,native_handoff_document=handoff,title="Trang chủ",show_conference_person=d["authenticated"],person=d["person"]))
    def check_forms(self,p,expected):
        targets=[]
        for f in p.get_forms:
            self.assertEqual(f["attrs"].get("method"),"get")
            self.assertEqual(f["attrs"].get("action"),"/trang-chu#vpt-home-invitations")
            self.assertTrue(set(f["inputs"])<={"invite_search","invite_page_size","invite_page"})
        for f in p.forms:
            self.assertEqual(f["attrs"].get("method"),"post");self.assertEqual(f["attrs"].get("action"),ENTER);self.assertIn(f["attrs"].get("target"),(None,"_self"))
            self.assertEqual(len(f["buttons"]),1);button=f["buttons"][0]
            self.assertEqual(button.get("name"),"target");self.assertEqual(button.get("type"),"submit")
            target=button.get("value");targets.append(target)
            fields={"csrf_token":"framework-synthetic-R6","dashboard_csrf":"dashboard-synthetic-R6"}
            if target in ("daily","statistics"):fields["session_id"]="session-synthetic-R6"
            if target=="conference":fields["conference_id"]="invite-synthetic-R6"
            self.assertEqual(f["inputs"],fields)
        self.assertEqual(sorted(targets),sorted(expected))
        self.assertNotIn("framework-synthetic-R6",p.words);self.assertNotIn("dashboard-synthetic-R6",p.words)
        self.assertNotIn("session-synthetic-R6",p.words);self.assertNotIn("invite-synthetic-R6",p.words)
        for a in p.links:
            self.assertIn(a.get("target"),(None,"_self"))
            self.assertNotIn("zalo_id=",a.get("href",""))
        visible_forms=bool(expected)
        self.assertIn({"name":"referrer","content":"same-origin" if visible_forms else "no-referrer"},p.meta)
    def test_active_role_cards_exact_and_phase2_retained(self):
        cases=[
            ("U",{"daily","payment","conference"},{"/su-kien","/lich-su-ca-nhan"}),
            ("K",{"daily","payment","statistics","manage","service","conference"},{"/su-kien","/lich-su-ca-nhan","/bao-cao-su-kien"}),
            ("O",{"daily","payment","statistics","manage","create","agency","service","conference"},PRIVATE_ROUTES),
        ]
        for role,forms,links in cases:
            with self.subTest(role=role):
                p=self.render(model(role));self.check_forms(p,forms)
                self.assertEqual({a.get("href") for a in p.links}&PRIVATE_ROUTES,links)
                self.assertIn("Suất ăn hằng ngày và ví",p.words)
                self.assertIn("Cơm hội nghị của tôi",p.words);self.assertIn("Sự kiện và giấy mời",p.words)
                self.assertIn("Bữa trưa hằng ngày",p.words)
                self.assertEqual("duyệt yêu cầu nạp tiền" in p.words,role=="O")
    def test_missing_session_neutral_and_history_only_payment(self):
        p=self.render(model("U",session=False,finance=False,invite=False));self.check_forms(p,{"payment"})
        self.assertIn("Chưa có lịch đặt cơm.",p.words);self.assertIn("Hiện chức năng nạp tiền đang tạm dừng.",p.words)
        self.assertNotIn("duyệt yêu cầu nạp tiền",p.words)
        p=self.render(model("O",session=False,finance=False,invite=False));self.check_forms(p,{"payment","manage","create","agency","service"})
        self.assertIn("Chưa có phiên ăn để xem thống kê.",p.words);self.assertIn("Hiện chức năng nạp tiền đang tạm dừng.",p.words)
    def test_extension_disabled_no_statistics_form(self):
        p=self.render(model("K",extension=False));self.check_forms(p,{"daily","payment","manage","service","conference"})
        self.assertNotIn("Thống kê suất ăn hằng ngày",p.words)
    def test_follower_unknown_anonymous_have_no_ineligible_function(self):
        p=self.render(model("G"));self.check_forms(p,{"conference"})
        self.assertEqual({a.get("href") for a in p.links}&PRIVATE_ROUTES,{"/su-kien","/lich-su-ca-nhan"})
        self.assertNotIn("Suất ăn hằng ngày và ví",p.words)
        for role in ("X","ANON"):
            with self.subTest(role=role):
                p=self.render(model(role,login=False));self.check_forms(p,set())
                self.assertFalse({a.get("href") for a in p.links}&PRIVATE_ROUTES)
                self.assertNotIn("Suất ăn hằng ngày và ví",p.words)
        p=self.render(model("ANON",login=True));self.check_forms(p,set())
        self.assertIn(START,{a.get("href") for a in p.links})
    def test_home_schedule_is_separate_from_registration_and_only_own_invites(self):
        d=model("G")
        d["timeline_now"]="2026-12-28 07:00:00"
        d["invites"][0].update(starts_on="2026-12-29 07:00:00",ends_on="2026-12-29 08:00:00",status="Đã chốt")
        page=self.render(d);self.check_forms(page,{"conference"})
        self.assertEqual(page.clocks,[d["timeline_now"]])
        self.assertEqual(len(page.timelines),1)
        self.assertEqual(page.timelines[0]["data-start"],d["invites"][0]["starts_on"])
        self.assertEqual(page.timelines[0]["data-end"],d["invites"][0]["ends_on"])
        self.assertEqual(page.timelines[0]["data-registration"],"Đã chốt")
        self.assertIn("Đã chốt",page.words)
        for role in ("ANON","X"):
            self.assertEqual(self.render(model(role)).timelines,[])

    def test_data_is_escaped_not_a_url_or_menu(self):
        d=model("U");d["session"]["title"]='<script>malicious()</script>'
        p=self.render(d);self.check_forms(p,{"daily","payment","conference"})
        # User-provided title is rendered as literal text; no script tag introduced.
        self.assertIn("<script>malicious()</script>",p.words)

if __name__=="__main__":unittest.main()
