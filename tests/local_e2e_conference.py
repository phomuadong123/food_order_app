"""Smoke test for the isolated VPTUTQ demo at localhost:8085."""

from datetime import datetime, timedelta, timezone
from io import BytesIO
from os import getenv
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from openpyxl import load_workbook
from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:8085"
PREFIX = "/api/method/food_order_app.conference."


def entry(page, identity, view="vote"):
    page.goto(f"{BASE}{PREFIX}demo.open_conference?identity={identity}&page={view}")


def call(context, method, args=None, *, post=False, status=200, namespace="api", csrf=True):
    url = BASE + PREFIX + namespace + "." + method
    if post:
        cookies = {cookie["name"]: cookie["value"] for cookie in context.cookies()}
        headers = {"X-Lunch-Vote-CSRF": cookies["lunch_vote_csrf"]} if csrf else {}
        response = context.request.post(url, data=args, headers=headers)
    else:
        response = context.request.get(url, params=args)
    assert response.status == status, (method, response.status, response.text()[:500])
    return response


def run(browser):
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
    expect(form.get_by_role("heading", name="Tạo phiên Vote hội nghị")).to_be_visible()
    now = datetime.now(timezone(timedelta(hours=7))).replace(tzinfo=None)
    later = now + timedelta(days=2)
    code = "SMOKE-ZALO-" + uuid4().hex[:8]
    title = "Kiểm tra Vote hội nghị " + code
    for field, value in {
        "conference_code": code, "conference_name": title, "venue": "Hội trường thử",
        "starts_on": later, "ends_on": later + timedelta(hours=2),
        "registration_starts_on": now - timedelta(hours=1), "deadline": now + timedelta(hours=12),
    }.items():
        form.locator(f"[name={field}]").first.fill(
            value.isoformat(timespec="minutes") if isinstance(value, datetime) else value
        )
    form.locator("[name=organizer]").select_option(index=1)
    for index, period in enumerate(("Trưa", "Tối")):
        if index:
            form.get_by_role("button", name="Thêm bữa").click()
        meal = form.locator("[data-meal]").nth(index)
        meal.locator("[name=meal_date]").fill(later.date().isoformat())
        meal.locator("[name=meal_period]").select_option(period)
        meal.locator("[name=venue]").fill("Nhà ăn thử")

    search = form.get_by_role("textbox", name="Tìm khách")
    search.fill("Khách mời Demo 01")
    form.get_by_role("button", name="Chọn tất cả kết quả").click()
    search.fill("Khách mời Demo 04")
    form.get_by_role("checkbox", name="Khách mời Demo 04", exact=False).check()
    form.get_by_role("checkbox", name="Xem người đã chọn").check()
    expect(form.get_by_text("Đã chọn 2 người")).to_be_visible()
    form.get_by_role("button", name="Lưu bản nháp").click()
    expect(admin_page.get_by_role("heading", name=title)).to_be_visible()
    name = parse_qs(urlsplit(admin_page.url).query)["conference"][0]
    detail = call(admin, "detail", {"name": name}).json()["message"]
    assert len(detail["invites"]) == 2 and len(detail["meals"]) == 2
    invitee = detail["invites"][0]["zalo_user"]
    assert call(admin, "add_guests", {"conference": name, "guests": [invitee, invitee]}, post=True).json()["message"] == 0
    admin_page.get_by_role("button", name="Mở đăng ký").click()
    admin_page.get_by_role("button", name="Gửi tất cả").click()
    expect(admin_page.locator("#vpt-status")).to_contain_text("Đã gửi giả lập 2")
    detail = call(admin, "detail", {"name": name}).json()["message"]
    deliveries = [event["details"] for event in detail["events"] if event["details"].get("transport") == "mock"]
    assert len(deliveries) == 2 and len({delivery["link"] for delivery in deliveries}) == 2
    message = next(delivery for delivery in deliveries if delivery["zalo_id"] == "demo-verified-KM01")
    assert message["payload"]["recipient"]["user_id"] == message["zalo_id"]
    assert message["link"] in message["payload"]["message"]["text"]
    admin_page.get_by_role("button", name="Gửi link theo dõi cho quản trị và bếp").click()
    expect(admin_page.locator("#vpt-status")).to_contain_text("Đã gửi giả lập")
    detail = call(admin, "detail", {"name": name}).json()["message"]
    tracking = next(event["details"]["link"] for event in detail["events"]
                    if event["details"].get("zalo_id") == "vptutq-demo-bep")

    guest_page.goto(message["link"])
    expect(guest_page.get_by_role("heading", name=title)).to_be_visible()
    expect(guest_page.get_by_role("heading", name="Quản lý đăng ký")).to_have_count(0)
    guest_page.get_by_role("radio", name="Có tham gia cơm hội nghị", exact=True).first.check()
    guest_page.get_by_role("button", name="Lưu xác nhận").click()
    expect(guest_page.locator("#vpt-status")).to_have_text("Đã lưu xác nhận của bạn.")
    first, second = [row["name"] for row in detail["meals"]]
    args = {"conference": name, "answers": {second: "no"}}
    call(guest, "respond", args, post=True, status=403, csrf=False)
    call(guest, "respond", args, post=True)
    own = call(guest, "vote", {"conference": name})
    assert own.headers.get("cache-control") == "no-store"
    assert own.json()["message"]["answers"] == {first: "yes", second: "no"}
    assert "invites" not in own.json()["message"]
    call(guest, "detail", {"name": name}, status=403)
    assert guest_page.evaluate("document.documentElement.scrollWidth === innerWidth")

    kitchen_page.goto(tracking)
    expect(kitchen_page.get_by_role("heading", name="Quản lý đăng ký")).to_be_visible()
    expect(kitchen_page.get_by_role("button", name="Chốt danh sách")).to_have_count(0)
    expect(kitchen_page.get_by_role("button", name="Lưu xác nhận")).to_have_count(0)
    call(kitchen, "transition", {"conference": name, "action": "close"}, post=True, status=403)
    call(kitchen, "respond", args, post=True, status=403)
    entry(outsider.new_page(), "uninvited")
    call(outsider, "vote", {"conference": name}, status=403)

    admin_page.get_by_role("button", name="Chốt danh sách").click()
    admin_page.get_by_role("button", name="Xác nhận chốt").click()
    expect(admin_page.locator("#vpt-status")).to_have_text("Đã cập nhật trạng thái hội nghị.")
    guest_page.reload()
    expect(guest_page.get_by_role("button", name="Lưu xác nhận")).to_be_disabled()
    response = guest.request.post(BASE + PREFIX + "api.respond", data=args, headers={
        "X-Lunch-Vote-CSRF": next(cookie["value"] for cookie in guest.cookies() if cookie["name"] == "lunch_vote_csrf")
    })
    assert response.status == 417, response.status
    service = call(kitchen, "service_plan").json()["message"]
    assert {row["name"]: row["quantity"] for row in service if row["conference"] == name} == {first: 1, second: 0}
    call(kitchen, "update_service", {"conference": name, "meal": first, "status": "Đang chuẩn bị"}, post=True)
    workbook = call(kitchen, "export_xlsx", {"kind": "conference", "conference": name}, namespace="spreadsheets")
    with BytesIO(workbook.body()) as data:
        book = load_workbook(data)
        assert "Chưa phản hồi" in book.sheetnames
        book.close()
    assert not errors, errors
    print(f"PASS {code}: browser roles, recipient links, per-meal response, close, kitchen totals and Excel")


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=getenv("VPTUTQ_BROWSER"))
        try:
            run(browser)
        finally:
            browser.close()
