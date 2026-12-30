"""Render the *actual* dashboard template with synthetic backend models.

No Frappe/DB/OAuth/provider, no real network or customer data. Every browser
request stays within a loopback-only mock HTTP server with locally rendered
HTML/static assets; POST and 303 targets are independent synthetic responses,
not a backend/auth test. Requests outside the server are blocked.
Run explicitly with a local Chromium + Jinja2/Playwright.
"""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from jinja2 import ChoiceLoader, DictLoader, Environment, FileSystemLoader, select_autoescape
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1] / "food_order_app"
ORIGIN = ""
ACTIVE_FIXTURE = None
HOME = "/trang-chu"
ENTER = "/api/method/food_order_app.dashboard.enter"
LOGOUT = "/api/method/food_order_app.dashboard.logout"
START = "/api/method/food_order_app.dashboard.start_dashboard"
BRAND = {
    "unit": "Văn phòng Tỉnh uỷ tỉnh Tuyên Quang", "logo": "", "title": "Hệ thống quản lý hội nghị",
    "copyright_lines": ("Bản quyền thuộc Văn phòng Tỉnh uỷ tỉnh Tuyên Quang", "Cung cấp bởi VNPT Tuyên Quang"),
}
BASE_TEMPLATE = """<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{ title }}</title></head><body>{% block navbar %}{% endblock %}
{% block content %}{% endblock %}{% block footer %}{% endblock %}</body></html>"""
MODELS = {
    "User": (dict(can_daily=True, can_payment=True), {"conference"}),
    "Kitchen": (dict(can_daily=True, can_payment=True, can_manage=True, can_stats=True),
                {"manage", "service", "conference"}),
    "Admin": (dict(can_daily=True, can_payment=True, can_manage=True, can_stats=True, can_office=True),
              {"manage", "create", "service", "agency", "conference"}),
    "OA": ({}, {"conference"}),
}
ROLE = {"User": "Người dùng", "Kitchen": "Quản trị bếp", "Admin": "Quản trị", "OA": "Đại biểu"}
TARGETS = {
    "daily": "/vote?session=fixture-session",
    "statistics": "/lunch_extension_statistics?session=fixture-session",
    "payment": "/payment",
    "conference": "/xac-nhan-com-hoi-nghi?conference=fixture-invite",
    "manage": "/com-hoi-nghi",
    "create": "/com-hoi-nghi?view=create",
    "service": "/com-hoi-nghi?view=service",
    "daily_reports": "/com-hoi-nghi?view=daily",
    "agency": "/com-hoi-nghi?view=agency",
}
ASSETS = {
    "/assets/food_order_app/css/conference.css": ROOT / "public/css/conference.css",
    "/assets/food_order_app/css/vptutq_theme.css": ROOT / "public/css/vptutq_theme.css",
    "/assets/food_order_app/css/vptutq_home.css": ROOT / "public/css/vptutq_home.css",
    "/assets/food_order_app/js/vptutq_home.js": ROOT / "public/js/vptutq_home.js",
    "/assets/food_order_app/js/vptutq_timeline.js": ROOT / "public/js/vptutq_timeline.js",
}
SEC_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def model(role, *, invited=True, session=True, finance=True, extension=True):
    flags = MODELS[role][0] if role in MODELS else {}
    result = dict(authenticated=role in MODELS, login_available=True, person="Nguyễn Minh An",
                  role=ROLE.get(role, ""), notice="", can_daily=False,
                  can_payment=False, can_stats=False, can_manage=False, can_office=False,
                  session=None, invites=[], finance_available=finance,
                  csrf_token="synthetic-framework-csrf", dashboard_csrf="synthetic-dashboard-csrf")
    result.update(flags)
    if result["can_daily"] and session:
        result["session"] = dict(name="fixture-session", title="Bữa trưa hôm nay", date_label="24/12/2026", status="Đang mở")
    if invited and result["authenticated"]:
        result["invites"] = [dict(name="fixture-invite", title="Hội nghị triển khai nhiệm vụ",
                                  status="Đang lấy ý kiến", deadline_label="10:00 ngày 25/12/2026")]
    result.update(can_invites=result["authenticated"],invite_search="",invite_pager={"page":1,"page_size":20,"total_records":len(result["invites"]),"total_pages":1})
    if not extension:
        result["can_stats"] = False
    return result


def renderer():
    # Only the external Frappe web-template shell is stubbed. Actual product
    # page, included institutional header, CSS and JS are used without edits.
    env = Environment(loader=ChoiceLoader([
        DictLoader({"templates/web.html": BASE_TEMPLATE}), FileSystemLoader(str(ROOT)),
    ]), autoescape=select_autoescape(("html", "xml")))
    template = env.get_template("www/trang-chu.html")
    return lambda item: template.render(
        brand=BRAND, dashboard=item, title="Trang chủ",
        native_handoff_document=bool(item["authenticated"] and ((item.get("dashboard_csrf") and item.get("csrf_token")) or item.get("can_manage") or (item.get("can_invites") and item.get("invites")))),
        show_conference_person=item["authenticated"] and (not item["notice"] or any(item.get(k) for k in ("can_daily", "can_payment", "can_manage", "can_stats", "invites"))),
        person=item["person"] if item["authenticated"] and (not item["notice"] or any(item.get(k) for k in ("can_daily", "can_payment", "can_manage", "can_stats", "invites"))) else None,
    )


class FixtureHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def _send(self, status=200, body="", content_type="text/html; charset=utf-8", location=None, referrer=None):
        payload = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        for key, value in SEC_HEADERS.items():
            self.send_header(key, referrer if key=="Referrer-Policy" and referrer else value)
        if location:
            self.send_header("Location", location)
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        state, render, posted, unexpected = ACTIVE_FIXTURE
        url = urlsplit(self.path)
        if url.path in ASSETS:
            path = ASSETS[url.path]
            return self._send(body=path.read_text(encoding="utf-8"),
                              content_type="text/css" if path.suffix == ".css" else "application/javascript")
        if url.path == HOME:
            item=state["model"]
            forms=bool(item["authenticated"] and ((item.get("dashboard_csrf") and item.get("csrf_token")) or item.get("can_manage") or (item.get("can_invites") and item.get("invites"))))
            return self._send(body=render(item),referrer="same-origin" if forms else "no-referrer")
        if self.path in TARGETS.values():
            return self._send(body="<main id='mock-target'>Synthetic browser destination</main>")
        if url.path == START:
            return self._send(body="Synthetic login destination")
        if url.path == "/favicon.ico":
            return self._send(status=204)
        unexpected.append((self.command, url.path))
        self._send(status=404)

    def do_POST(self):
        state, _, posted, unexpected = ACTIVE_FIXTURE
        if self.path not in (ENTER,LOGOUT):
            unexpected.append((self.command, self.path))
            return self._send(status=404)
        data = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode("utf-8"), keep_blank_values=True)
        if self.path==LOGOUT:
            assert self.headers.get("Origin")==ORIGIN
            assert data=={"csrf_token":["synthetic-framework-csrf"],"dashboard_csrf":["synthetic-dashboard-csrf"]}
            assert state["model"]["authenticated"]
            state["model"]=model("Guest");posted.append("logout")
            return self._send(status=303, location=HOME)
        target = data.get("target", [""])[0]
        required = {"target", "csrf_token", "dashboard_csrf"}
        if target in {"daily", "statistics"}:
            required.add("session_id")
        if target == "conference":
            required.add("conference_id")
        assert set(data) == required, data
        assert data["csrf_token"] == ["synthetic-framework-csrf"]
        assert data["dashboard_csrf"] == ["synthetic-dashboard-csrf"]
        if "session_id" in required:
            assert data["session_id"] == ["fixture-session"]
        if "conference_id" in required:
            assert data["conference_id"] == ["fixture-invite"]
        assert target in TARGETS
        posted.append(target)
        self._send(status=303, location=TARGETS[target])


def bindings(context, state, render):
    global ACTIVE_FIXTURE
    posted, unexpected = [], []
    ACTIVE_FIXTURE = state, render, posted, unexpected

    # Browser may contact only this synthetic loopback server, never a site.
    def intercept(route):
        if route.request.url.startswith(ORIGIN + "/"):
            return route.continue_()
        unexpected.append((route.request.method, urlsplit(route.request.url).path))
        route.abort()

    context.route("**/*", intercept)
    return posted, unexpected


def actual_targets(page):
    return set(page.locator('form button[name="target"]').evaluate_all("(xs) => xs.map(x => x.value)"))


def layout_checks(browser, render, screenshots):
    checks = 0
    for role, (_, targets) in MODELS.items():
        for width, height in ((1469, 900), (1024, 768), (768, 900), (390, 844), (320, 480)):
            context = browser.new_context(viewport={"width": width, "height": height})
            item = model(role)
            state = {"model": item}
            posted, unexpected = bindings(context, state, render)
            page = context.new_page()
            page.goto(ORIGIN + HOME)
            assert actual_targets(page) == targets, (role, width, actual_targets(page))
            assert page.locator('form button[name="target"]').count() == len(targets)
            visible_text = page.locator("body").inner_text().lower()
            assert not any(marker in visible_text for marker in ("demo", "qa-only", "fixture-session", "synthetic-dashboard-csrf"))
            assert page.locator(".vpt-brand .vpt-account-role").inner_text() == ROLE[role]
            assert page.locator(".vpt-brand-person").inner_text() == "Xin chào, Nguyễn Minh An"
            assert page.locator("[target='_blank']").count() == 0
            metrics = page.evaluate("""() => ({
                sw:document.documentElement.scrollWidth,w:innerWidth,
                padding:parseFloat(getComputedStyle(document.querySelector('#vpt-home-search')).paddingLeft),
                controls:[...document.querySelectorAll('button:not([disabled]),input:not([type="hidden"]),a[href]')].map(e=>{const r=e.getBoundingClientRect();return [r.width,r.height]})
            })""")
            assert metrics["sw"] <= metrics["w"], (role, width, metrics)
            assert metrics["padding"] >= 40
            assert all(w >= 44 and h >= 40 for w, h in metrics["controls"]), metrics
            field = page.get_by_label("Tìm chức năng")
            field.fill("khong co ket qua")
            assert page.get_by_text("Không tìm thấy chức năng phù hợp.").is_visible()
            assert page.locator(".vpt-home-card:visible").count() == 0
            field.fill("com hoi nghi")
            assert page.locator("#vpt-home-own-link").is_visible()
            assert page.locator("#vpt-home-invitations").is_visible()
            field.fill("")
            assert not page.locator("#vpt-home-no-result").is_visible()
            field.evaluate("e => e.blur()")
            if role == "Admin" and width in (390, 1469) and screenshots:
                page.screenshot(path=str(screenshots / f"dashboard-admin-{width}.png"), full_page=True)
            assert not posted and not unexpected
            checks += 1
            context.close()
    return checks


def navigation_checks(browser, render):
    checks = 0
    for role, (_, targets) in MODELS.items():
        for target in sorted(targets):
            # Native forms and Back must work even with JavaScript disabled.
            context = browser.new_context(java_script_enabled=False, viewport={"width": 390, "height": 844})
            state = {"model": model(role)}
            posted, unexpected = bindings(context, state, render)
            page = context.new_page()
            page.goto(ORIGIN + HOME)
            assert page.locator("#vpt-home-search-box").is_hidden()
            button = page.locator(f'button[name="target"][value="{target}"]')
            if target == "daily":
                button.focus()
                page.keyboard.press("Enter")
            else:
                button.click()
            page.wait_for_url(ORIGIN + TARGETS[target])
            assert len(context.pages) == 1
            assert page.locator("#mock-target").is_visible()
            page.go_back(wait_until="domcontentloaded")
            assert page.url == ORIGIN + HOME, (role, target, page.url)
            assert page.locator(".vpt-brand .vpt-account-role").inner_text() == ROLE[role]
            assert actual_targets(page) == targets
            assert posted == [target] and not unexpected
            checks += 1
            context.close()
    return checks


def logout_checks(browser,render):
    checks=0
    for enabled in (False,True):
        for role in ("Admin","OA"):
            context=browser.new_context(java_script_enabled=enabled,viewport={"width":320,"height":640})
            item=model(role,invited=False)
            if role=="OA":item.update(can_invites=False,notice="Chưa được cấp quyền",role="Chưa được cấp quyền")
            state={"model":item};posted,unexpected=bindings(context,state,render)
            page=context.new_page();page.goto(ORIGIN+HOME)
            button=page.get_by_role("button",name="Đăng xuất");assert button.is_visible()
            button.focus();page.keyboard.press("Enter")
            page.get_by_role("link",name="Đăng nhập bằng Zalo").wait_for()
            assert page.url==ORIGIN+HOME and len(context.pages)==1 and posted==["logout"] and not unexpected
            assert not page.locator("#vpt-home-private").count() and not page.locator('input[name="dashboard_csrf"]').count()
            if enabled:
                page.go_back(wait_until="domcontentloaded");page.get_by_role("link",name="Đăng nhập bằng Zalo").wait_for()
                assert not page.locator("#vpt-home-private").count() and posted==["logout"]
            checks+=1;context.close()
    return checks


def empty_and_security_display_checks(browser, render):
    checks = 0
    variants = [
        (model("Guest"), set(), True, False),
        ({**model("Guest"), "login_available": False}, set(), False, False),
        ({**model("Guest"), "notice": "Không thể đăng nhập. Vui lòng thử lại."}, set(), True, False),
        (model("OA", invited=False), set(), False, True),
        ({**model("OA", invited=False), "role": "Chưa được cấp quyền",
          "notice": "Tài khoản chưa được cấp quyền nghiệp vụ. Vui lòng liên hệ bộ phận phụ trách.","can_invites":False},
         set(), False, True),
        (model("User", invited=False, session=False, finance=False), set(), False, True),
        # Backend intentionally returns no published session for latest Draft:
        # preserve other capabilities, never offer daily/statistics navigation.
        (model("Admin", session=False), {"manage", "create", "service", "agency", "conference"}, False, True),
        (model("Admin", extension=False), {"manage", "create", "service", "agency", "conference"}, False, True),
    ]
    for item, targets, login, authenticated in variants:
        context = browser.new_context(viewport={"width": 320, "height": 480})
        state = {"model": item}
        posted, unexpected = bindings(context, state, render)
        page = context.new_page()
        page.goto(ORIGIN + HOME)
        assert actual_targets(page) == targets, (targets, actual_targets(page))
        assert bool(page.locator(f'a[href="{START}"]').count()) == login
        assert bool(page.locator("#vpt-home-private").count()) == authenticated
        if not authenticated:
            text = page.locator("body").inner_text()
            assert "Nguyễn Minh An" not in text and "Lời mời gần đây" not in text
            assert not page.locator('input[name="dashboard_csrf"]').count()
        if authenticated and not item["invites"]:
            if item["notice"]:
                assert page.get_by_text(item["notice"], exact=True).is_visible()
                assert not page.locator("#vpt-home-invitations").count()
                assert not page.locator(".vpt-brand-person").count()
                assert not page.locator("#vpt-home-search").count()
            else:
                assert page.get_by_text("Bạn chưa có lời mời hội nghị.").is_visible()
            assert bool(page.locator("#vpt-home-own-link").count())==bool(item.get("can_invites"))
        assert not page.locator('button[name="target"][value="daily"],button[name="target"][value="payment"],button[name="target"][value="statistics"]').count()
        assert not posted and not unexpected
        checks += 1
        context.close()

    context = browser.new_context()
    item = model("OA")
    item["invites"] = [dict(item["invites"][0], name=f"fixture-invite-{index}") for index in range(20)]
    item["invite_pager"] = dict(page=6,page_size=20,total_records=131,total_pages=7)
    posted, unexpected = bindings(context, {"model": item}, render)
    page = context.new_page()
    page.goto(ORIGIN + HOME)
    assert page.get_by_text("101–120 / 131 bản ghi", exact=True).is_visible()
    assert page.locator('button[name="target"][value="conference"]').count() == 20
    assert not page.get_by_text("Tối đa 100 lời mời gần đây", exact=True).count()
    assert page.locator(".vpt-home-pager").get_by_role("link",name="Cuối").count()==1
    assert not posted and not unexpected
    checks += 1
    context.close()

    item = model("User")
    payload = '<img src=x onerror=alert(1)> & "quoted"'
    item["person"] = payload
    item["session"]["title"] = payload
    item["invites"][0]["title"] = payload
    item["invites"][0]["name"] = '"><script>window.injected=1</script>'
    html = render(item)
    assert payload not in html and "&lt;img" in html and "&lt;script&gt;" in html
    checks += 1

    # Trigger persisted page lifecycle explicitly to prove the handler hides
    # old private markup and reloads; real BFCache eligibility is browser/runtime-specific.
    context = browser.new_context()
    state = {"model": model("Admin")}
    _, unexpected = bindings(context, state, render)
    page = context.new_page()
    page.goto(ORIGIN + HOME)
    assert page.get_by_text("Tạo phiên đăng ký cơm", exact=True).is_visible()
    state["model"] = model("User")
    page.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide', {persisted:true}))")
    assert page.locator("#vpt-home-private").is_hidden()
    page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted:true}))")
    page.wait_for_selector("#vpt-home-private:not([hidden])")
    assert page.locator(".vpt-brand .vpt-account-role").inner_text() == "Người dùng"
    assert not page.get_by_text("Tạo phiên đăng ký cơm", exact=True).count()
    assert not unexpected
    checks += 1
    context.close()
    return checks


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", required=True, type=Path)
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    render = renderer()
    global ORIGIN
    with ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler) as server:
        ORIGIN = f"http://127.0.0.1:{server.server_port}"
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=str(args.browser.resolve()), chromium_sandbox=True, args=["--disable-background-networking"])
                layout = layout_checks(browser, render, args.screenshots)
                navigation = navigation_checks(browser, render)
                security = empty_and_security_display_checks(browser, render)
                logout = logout_checks(browser, render)
                browser.close()
        finally:
            server.shutdown()
            thread.join()
    print(f"Dashboard actual-template mocked backend: {layout} role/viewport + {navigation} native POST/303/Back + {security} empty/escape/restore + {logout} logout POST/303/Back checks PASS.")
    print("No actual Frappe routing, auth, OAuth, database or business verdict; mocked transport only.")


if __name__ == "__main__":
    main()
