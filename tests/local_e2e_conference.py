"""Smoke test for the isolated VPTUTQ demo at localhost:8085."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from io import BytesIO
from json import dumps
from os import getenv
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

from openpyxl import Workbook, load_workbook
from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:8085"
PREFIX = "/api/method/food_order_app.conference."
QA_USERS = {"admin": "vanphong", "guest": "daibieu", "kitchen": "bep", "uninvited": "datcom3"}


def demo_password():
    configured = getenv("VPTUTQ_DEMO_PASSWORD")
    if configured:
        return configured
    env_file = Path(__file__).parents[1] / "deploy" / "vptutq" / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            name, separator, value = line.partition("=")
            if separator and name.strip() == "VPTUTQ_DEMO_PASSWORD":
                return value.strip().strip("\"'")
    return ""


def entry(page, identity, view="vote"):
    login = page.context.request.post(BASE + "/api/method/login", form={
        "usr": QA_USERS[identity] + "@vptutq.example",
        "pwd": demo_password(),
    })
    assert login.ok, f"QA login failed for {identity}"
    page.goto(f"{BASE}{PREFIX}demo.open_conference?identity={identity}&page={view}")


def call(context, method, args=None, *, post=False, status=200, namespace="api", csrf=True):
    url = BASE + PREFIX + namespace + "." + method
    if post:
        cookies = {cookie["name"]: cookie["value"] for cookie in context.cookies()}
        headers = {"X-Frappe-CSRF-Token": context.pages[0].locator("meta[name=vpt-csrf]").get_attribute("content")}
        if csrf:
            headers["X-Lunch-Vote-CSRF"] = cookies["lunch_vote_csrf"]
        response = context.request.post(url, data=args, headers=headers)
    else:
        response = context.request.get(url, params=args)
    assert response.status == status, (method, response.status, response.text()[:500])
    return response


def import_invites(page, conference, identifiers, expected_status):
    book = Workbook()
    book.active.append(["Danh sách mời"])
    book.active.append(["Zalo User ID"])
    for identifier in identifiers:
        book.active.append([identifier])
    output = BytesIO()
    book.save(output)
    book.close()
    csrf = {cookie["name"]: cookie["value"] for cookie in page.context.cookies()}
    response = page.context.request.post(BASE + PREFIX + "spreadsheets.import_xlsx", multipart={
        "kind": "invite", "conference": conference,
        "file": {"name": "khach-moi.xlsx", "mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                 "buffer": output.getvalue()},
    }, headers={"X-Frappe-CSRF-Token": page.locator("meta[name=vpt-csrf]").get_attribute("content"),
                "X-Lunch-Vote-CSRF": csrf["lunch_vote_csrf"]})
    assert response.status == expected_status, (response.status, response.text()[:200])
    return response.json()


def concurrent_mutations(commands):
    requests = []
    for page, method, args in commands:
        cookies = {cookie["name"]: cookie["value"] for cookie in page.context.cookies()}
        requests.append(Request(BASE + PREFIX + "api." + method, data=urlencode({
            name: dumps(value) if isinstance(value, list) else value for name, value in args.items()
        }).encode(), headers={
            "Cookie": "; ".join(f"{name}={value}" for name, value in cookies.items()),
            "X-Frappe-CSRF-Token": page.locator("meta[name=vpt-csrf]").get_attribute("content"),
            "X-Lunch-Vote-CSRF": cookies["lunch_vote_csrf"],
        }))

    def send(request):
        from json import load
        try:
            with urlopen(request, timeout=20) as response:
                return response.status, load(response).get("message")
        except HTTPError as error:
            return error.code, None

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(send, requests))


def run(browser):
    with browser.new_context() as anonymous:
        assert anonymous.request.get(BASE + PREFIX + "demo.open_conference?identity=admin").status in (401, 403)
    admin = browser.new_context()
    guest = browser.new_context(viewport={"width": 390, "height": 844})
    kitchen = browser.new_context()
    outsider = browser.new_context()
    admin_page = admin.new_page()
    guest_page = guest.new_page()
    kitchen_page = kitchen.new_page()
    errors = []
    for page in (admin_page, guest_page, kitchen_page):
        page.on("pageerror", lambda error: errors.append(str(error)))

    entry(admin_page, "admin", "create")
    form = admin_page.locator("dialog")
    expect(form.get_by_role("heading", name="Tạo phiên đăng ký")).to_be_visible()
    now = datetime.now(timezone(timedelta(hours=7))).replace(tzinfo=None)
    later = now + timedelta(days=2)
    code = "SMOKE-ZALO-" + uuid4().hex[:8]
    title = "Kiểm tra Vote hội nghị " + code
    for field, value in {
        "conference_name": title, "venue": "Hội trường thử",
        "starts_on": later, "ends_on": later + timedelta(hours=2),
        "registration_starts_on": now - timedelta(hours=1), "deadline": now + timedelta(hours=12),
    }.items():
        form.locator(f"[name={field}]").first.fill(
            value.isoformat(timespec="minutes") if isinstance(value, datetime) else value
        )
    form.locator("[name=organizer]").select_option(index=1)
    form.get_by_text("Thông tin bổ sung", exact=True).click()
    form.locator("[name=notes]").fill("vptutq-conference-e2e")
    for index, period in enumerate(("Trưa", "Tối")):
        if index:
            form.get_by_role("button", name="Thêm bữa").click()
        meal = form.locator("[data-meal]").nth(index)
        meal.locator("[name=meal_date]").fill(later.date().isoformat())
        meal.locator("[name=meal_period]").select_option(period)
        meal.locator("[name=venue]").fill("Nhà ăn thử")

    form.get_by_text("Chọn khách mời", exact=True).click()
    search = form.get_by_role("textbox", name="Tìm khách")
    search.fill("Đại biểu Văn phòng")
    form.get_by_role("button", name="Chọn tất cả kết quả").click()
    search.fill("Nguyễn Thanh Phương")
    form.get_by_role("checkbox", name="Nguyễn Thanh Phương", exact=False).check()
    form.get_by_role("checkbox", name="Xem người đã chọn").check()
    expect(form.get_by_text("Đã chọn 2 người")).to_be_visible()
    form.get_by_role("button", name="Lưu bản nháp").click()
    expect(admin_page.get_by_role("heading", name=title)).to_be_visible()
    name = parse_qs(urlsplit(admin_page.url).query)["conference"][0]
    detail = call(admin, "detail", {"name": name}).json()["message"]
    assert len(detail["invites"]) == 2 and len(detail["meals"]) == 2
    invitee = next(row["zalo_user"] for row in detail["invites"] if row["guest_name"] == "Đại biểu Văn phòng")
    assert call(admin, "add_guests", {"conference": name, "guests": [invitee, invitee]}, post=True).json()["message"] == 0
    import_invites(admin_page, name, ["demo-verified-KM05", "unknown-qa-guest"], 417)
    import_invites(admin_page, name, ["demo-verified-KM05", "demo-verified-KM05"], 417)
    assert len(call(admin, "detail", {"name": name}).json()["message"]["invites"]) == 2
    assert import_invites(admin_page, name, ["demo-verified-KM05"], 200)["message"] == 1
    imported = call(admin, "detail", {"name": name}).json()["message"]["invites"]
    added = next(row for row in imported if row["name"] not in {old["name"] for old in detail["invites"]})
    assert added["delivery"] == "Chưa gửi"
    call(admin, "remove_guest", {"conference": name, "invitation": added["name"]}, post=True)
    admin_page.get_by_role("button", name="Mở đăng ký").click()
    expect(admin_page.locator("#vpt-status")).to_have_text("Đã cập nhật trạng thái hội nghị.")
    admin_page.get_by_text("Gửi thông báo", exact=True).click()
    admin_page.get_by_role("button", name="Gửi thông báo đăng ký").click()
    form.get_by_role("button", name="Xác nhận gửi").click()
    expect(admin_page.locator("#vpt-status")).to_contain_text("Đã ghi nhận yêu cầu · 2")
    detail = call(admin, "detail", {"name": name}).json()["message"]
    deliveries = [event["details"] for event in detail["events"] if event["details"].get("transport") == "mock"]
    assert len(deliveries) == 2 and all(set(item) == {"transport", "recipient", "kind"} for item in deliveries)
    duplicate = call(admin, "send", {"conference": name, "mode": "all"}, post=True).json()["message"]
    assert sum(duplicate.values()) == 0
    admin_page.get_by_text("Gửi thông báo", exact=True).click()
    admin_page.get_by_role("button", name="Gửi đường dẫn theo dõi").click()
    form.get_by_role("button", name="Xác nhận gửi").click()
    expect(admin_page.locator("#vpt-status")).to_contain_text("Đã ghi nhận yêu cầu")

    entry(guest_page, "guest")
    guest_page.goto(admin_page.url)
    expect(guest_page.get_by_role("heading", name=title)).to_be_visible()
    expect(guest_page.get_by_role("heading", name="Quản lý đăng ký")).to_have_count(0)
    guest_page.get_by_role("checkbox", name="Bữa trưa", exact=False).check()
    guest_page.get_by_role("button", name="Lưu đăng ký").click()
    expect(guest_page.locator("#vpt-status")).to_have_text("Đã lưu đăng ký.")
    guest_page.reload()
    expect(guest_page.get_by_role("checkbox", name="Bữa trưa", exact=False)).to_be_checked()
    first, second = [row["name"] for row in detail["meals"]]
    initial = call(guest, "vote", {"conference": name}).json()["message"]
    assert initial["answers"] == {first: "yes"}
    expect(guest_page.get_by_text("Chưa phản hồi:", exact=False)).to_be_visible()
    revised = {"conference": name, "selected_meals": [second]}
    assert call(guest, "respond", revised, post=True).json()["message"] is True
    after_edit = call(guest, "vote", {"conference": name}).json()["message"]
    assert after_edit["answers"] == {second: "yes"}
    assert after_edit["history"][0]["before"] == {first: "yes"}
    assert after_edit["history"][0]["after"] == {second: "yes"}
    assert call(guest, "respond", revised, post=True).json()["message"] is False
    assert len(call(guest, "vote", {"conference": name}).json()["message"]["history"]) == 2
    assert call(guest, "respond", {"conference": name, "selected_meals": [first]}, post=True).json()["message"] is True
    args = {"conference": name, "answers": {second: "no"}}
    call(guest, "respond", args, post=True, status=403, csrf=False)
    assert call(guest, "respond", args, post=True).json()["message"] is True
    assert call(guest, "respond", args, post=True).json()["message"] is False
    own = call(guest, "vote", {"conference": name})
    assert own.headers.get("cache-control") == "no-store"
    assert own.json()["message"]["answers"] == {first: "yes", second: "no"}
    assert len(own.json()["message"]["history"]) == 4
    assert "invites" not in own.json()["message"]
    call(guest, "detail", {"name": name}, status=403)
    assert guest_page.evaluate("document.documentElement.scrollWidth === innerWidth")

    entry(kitchen_page, "kitchen")
    kitchen_page.goto(admin_page.url)
    expect(kitchen_page.get_by_role("heading", name="Quản lý đăng ký")).to_be_visible()
    expect(kitchen_page.get_by_role("button", name="Chốt danh sách")).to_have_count(0)
    expect(kitchen_page.get_by_role("button", name="Lưu đăng ký")).to_have_count(0)
    call(kitchen, "transition", {"conference": name, "action": "close"}, post=True, status=403)
    call(kitchen, "respond", args, post=True, status=403)
    entry(outsider.new_page(), "uninvited")
    call(outsider, "vote", {"conference": name}, status=403)

    full = {"conference": name, "selected_meals": [first, second]}
    second_guest = browser.new_page()
    entry(second_guest, "guest")
    second_guest.goto(guest_page.url)
    assert sorted(concurrent_mutations([(page, "respond", full) for page in (guest_page, second_guest)])) == [
        (200, False), (200, True)
    ]
    second_guest.context.close()
    assert call(guest, "respond", full, post=True).json()["message"] is False
    call(guest, "respond", {"conference": name, "selected_meals": []}, post=True, status=417)
    call(guest, "respond", {"conference": name, "selected_meals": [], "decline": True}, post=True)
    assert call(guest, "vote", {"conference": name}).json()["message"]["answers"] == {first: "no", second: "no"}
    call(guest, "respond", {"conference": name, "selected_meals": [first]}, post=True)
    after_decline = call(guest, "vote", {"conference": name}).json()["message"]
    assert after_decline["answers"] == {first: "yes"}
    assert any(event["after"] == {first: "no", second: "no"} for event in after_decline["history"])
    call(admin, "transition", {"conference": name, "action": "close"}, post=True, status=417)
    admin_page.get_by_role("button", name="Chốt danh sách").click()
    admin_page.get_by_role("button", name="Xác nhận chốt").click()
    expect(admin_page.locator("#vpt-status")).to_have_text("Đã cập nhật trạng thái hội nghị.")
    guest_page.reload()
    expect(guest_page.get_by_role("button", name="Lưu đăng ký")).to_have_count(0)
    call(guest, "respond", args, post=True, status=417)
    service = call(kitchen, "service_plan", {"conference": name}).json()["message"]
    assert {row["name"]: row["quantity"] for row in service if row["conference"] == name} == {first: 1, second: 0}
    call(kitchen, "update_service", {"conference": name, "meal": first, "status": "Đang chuẩn bị"}, post=True)
    workbook = call(kitchen, "export_xlsx", {"kind": "conference", "conference": name}, namespace="spreadsheets")
    with BytesIO(workbook.body()) as data:
        book = load_workbook(data)
        assert "Chưa phản hồi" in book.sheetnames
        assert [row[4] for row in book["Số suất từng bữa"].iter_rows(min_row=3, values_only=True)] == [1, 0]
        book.close()
    filters = {"conference": name, "breakdown": 1}
    daily = call(kitchen, "daily_totals", filters).json()["message"]
    assert sum(row["total"] for row in daily) == 1
    workbook = call(kitchen, "export_xlsx", {"kind": "daily", "filters": dumps(filters)},
                    namespace="spreadsheets")
    book = load_workbook(BytesIO(workbook.body()))
    assert list(book["Danh sách"].values)[-1][-1] == 1
    book.close()
    draft = dict(conference_name="Kiểm tra thời hạn " + code, organizer=detail["organizer"],
                 notes="vptutq-conference-e2e", venue="Hội trường", starts_on=later.isoformat(),
                 ends_on=later.isoformat(), deadline=(now + timedelta(minutes=15)).isoformat(),
                 meals=[dict(meal_date=later.date().isoformat(), meal_period="Trưa", venue="Nhà ăn")],
                 zalo_users=[invitee])
    cancelled = call(admin, "save_conference", {"values": draft}, post=True).json()["message"]
    call(admin, "transition", {"conference": cancelled, "action": "open"}, post=True)
    call(admin, "transition", {"conference": cancelled, "action": "cancel", "note": "Thay đổi lịch"}, post=True)
    cancelled_meal = call(admin, "detail", {"name": cancelled}).json()["message"]["meals"][0]["name"]
    call(guest, "respond", {"conference": cancelled, "selected_meals": [cancelled_meal]}, post=True, status=417)
    assert not call(kitchen, "service_plan", {"conference": cancelled, "forecast": 1}).json()["message"]
    racing = call(admin, "save_conference", {"values": draft}, post=True).json()["message"]
    call(admin, "transition", {"conference": racing, "action": "open"}, post=True)
    racing_meal = call(admin, "detail", {"name": racing}).json()["message"]["meals"][0]["name"]
    response, close = concurrent_mutations([
        (guest_page, "respond", {"conference": racing, "selected_meals": [racing_meal]}),
        (admin_page, "transition", {"conference": racing, "action": "close", "accept_pending": "true"}),
    ])
    assert close[0] == 200 and response[0] in (200, 417), (response, close)
    snapshot = call(admin, "detail", {"name": racing}).json()["message"]["closure"]
    assert snapshot["summary"]["meals"][0]["quantity"] == int(response[0] == 200), (
        response, close, snapshot["summary"]["meals"]
    )
    expired = call(guest, "vote", {"conference": "70f4itlacm"}).json()["message"]
    assert not expired["editable"]
    call(guest, "respond", {"conference": expired["name"], "selected_meals": [expired["meals"][0]["name"]]},
         post=True, status=417)
    assert not errors, errors
    print(f"PASS {code}: browser roles, simulated delivery, response history, close, kitchen totals and Excel")


def screenshots(browser):
    folder = Path(getenv("VPTUTQ_SCREENSHOTS", "artifacts/vptutq-qa"))
    folder.mkdir(parents=True, exist_ok=True)
    admin = browser.new_page(viewport={"width": 1440, "height": 900})
    entry(admin, "admin", "conferences")
    records = call(admin.context, "conferences").json()["message"]
    urls = {row["conference_code"]: BASE + row["vote_url"] for row in records}
    assert all("SMOKE" not in row["conference_code"] for row in records)

    def shot(page, filename):
        page.screenshot(path=str(folder / (filename + ".png")), full_page=True)

    expect(admin.get_by_role("heading", name="Quản lý cơm hội nghị")).to_be_visible()
    shot(admin, "01-quan-ly")
    admin.get_by_role("button", name="Tạo phiên đăng ký").click()
    expect(admin.get_by_role("dialog")).to_be_visible()
    shot(admin, "02-tao-phien")
    admin.get_by_role("button", name="Đóng hộp thoại").click()
    admin.goto(urls["TN02"])
    admin.get_by_role("button", name="Quản lý hội nghị").click()
    expect(admin.get_by_role("heading", name="Quản lý đăng ký")).to_be_visible()
    shot(admin, "03-quan-tri")
    admin.get_by_text("Quản lý khách mời", exact=True).click()
    admin.get_by_role("button", name="Thêm khách mời").click()
    expect(admin.get_by_role("dialog")).to_be_visible()
    shot(admin, "04-chon-khach")
    admin.get_by_role("button", name="Đóng hộp thoại").click()

    guest = browser.new_page(viewport={"width": 1440, "height": 900})
    entry(guest, "guest")
    guest.goto(urls["TN02"])
    expect(guest.get_by_role("heading", name="Kết quả đăng ký")).to_be_visible()
    shot(guest, "05-dang-ky-desktop")
    guest.get_by_role("button", name="Lịch sử đăng ký").click()
    expect(guest.get_by_role("dialog")).to_be_visible()
    shot(guest, "06-lich-su-ca-nhan")
    guest.get_by_role("button", name="Đóng hộp thoại").click()
    guest.goto(urls["TN01"])
    expect(guest.get_by_text("Chưa phản hồi", exact=True)).to_be_visible()
    guest.goto(urls["TN03"])
    expect(guest.get_by_text("Đã xác nhận không tham gia", exact=True)).to_be_visible()
    guest.goto(urls["TN02"])
    expect(guest.get_by_role("heading", name="Chọn bữa ăn")).to_be_visible()
    for width in (320, 360, 375, 390, 414, 430, 768, 1024, 1280, 1366, 1440, 1920):
        for page in (guest, admin):
            page.set_viewport_size({"width": width, "height": 860})
            assert page.evaluate("""() => {
                const root = document.documentElement;
                const footer = document.querySelector('.vpt-footer').getBoundingClientRect();
                const main = document.querySelector('.vpt-main').getBoundingClientRect();
                return root.scrollWidth === innerWidth && footer.top >= main.bottom - 1
                    && footer.bottom >= innerHeight - 1;
            }"""), (width, page.url)
        if width == 390:
            shot(guest, "07-dang-ky-mobile")
    print("PASS 12 viewports for the personal and management conference pages")

    kitchen = browser.new_page(viewport={"width": 1440, "height": 900})
    entry(kitchen, "kitchen", "service")
    expect(kitchen.get_by_role("heading", name="Tổng hợp phục vụ")).to_be_visible()
    expect(kitchen.get_by_role("table")).to_be_visible()
    shot(kitchen, "08-tong-hop-phuc-vu")
    kitchen.locator("[name=conference]").select_option(next(row["name"] for row in records if row["conference_code"] == "TN04"))
    kitchen.locator("[name=start]").fill("")
    kitchen.get_by_role("button", name="Áp dụng").click()
    kitchen.get_by_role("button", name="Cập nhật").first.click()
    expect(kitchen.get_by_role("dialog")).to_contain_text("Hội nghị tổng kết công tác phục vụ")
    shot(kitchen, "09-cap-nhat-phuc-vu")
    kitchen.goto(urls["TN04"])
    kitchen.get_by_role("button", name="Theo dõi hội nghị").click()
    expect(kitchen.get_by_role("heading", name="Quản lý đăng ký")).to_be_visible()
    expect(kitchen.get_by_role("button", name="Chốt danh sách")).to_have_count(0)
    shot(kitchen, "10-quan-tri-bep")
    kitchen.goto(BASE + "/com-hoi-nghi?view=daily")
    expect(kitchen.get_by_role("heading", name="Báo cáo, thống kê")).to_be_visible()
    expect(kitchen.get_by_text("Tổng cộng", exact=True)).to_be_visible()
    shot(kitchen, "11-bao-cao")
    print("PASS 11 screenshots and the five acceptance sessions")


def cleanup(browser):
    context = browser.new_context()
    page = context.new_page()
    try:
        entry(page, "admin", "conferences")
        cookies = {cookie["name"]: cookie["value"] for cookie in context.cookies(BASE)}
        response = context.request.post(BASE + PREFIX + "demo.cleanup_e2e", headers={
            "X-Frappe-CSRF-Token": page.locator("meta[name=vpt-csrf]").get_attribute("content"),
            "X-Lunch-Vote-CSRF": cookies["lunch_vote_csrf"],
        })
        assert response.status == 200, response.text()
    finally:
        context.close()


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=getenv("VPTUTQ_BROWSER"))
        try:
            run(browser)
            screenshots(browser)
        finally:
            try:
                cleanup(browser)
            finally:
                browser.close()
