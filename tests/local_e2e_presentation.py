"""Verify the private link bundle against local QA without printing its tokens."""

import json
import os
import re
from secrets import token_hex
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def run(browser, links):
    context = browser.new_context()
    pages = {}
    for item in links:
        page = context.new_page()
        page.goto(item["url"], wait_until="domcontentloaded")
        footer = page.locator(".vpt-footer, .vnpt-footer-wrapper").last
        expect(footer).to_contain_text("© Bản quyền thuộc Văn phòng Tỉnh uỷ tỉnh Tuyên Quang")
        expect(footer).to_contain_text("Cung cấp bởi VNPT Tuyên Quang")
        if item["group"]:
            page.wait_for_url(lambda url: "/trai-nghiem" not in url)
            route = urlsplit(page.url).path
            expected = {"vote": "#order-status", "nap-tien-trai-nghiem": "#wallet-balance",
                        "lunch_extension_statistics": "[data-testid='monthly-statistics-page']",
                        "com-hoi-nghi": "#vpt-content h1", "xac-nhan-com-hoi-nghi": "#vpt-guest h1"}
            expect(page.locator(expected[route[1:]])).to_be_visible()
            pages[item["title"], item["account"]] = page
        else:
            expect(page.locator("#presentation-links a").first).to_be_visible()
        print(f"PASS mở liên kết · {item['title']}")

    daily = next(page for (title, _), page in pages.items() if "Chưa đăng ký" in title)
    second = next(page for (title, _), page in pages.items() if "Đã đăng ký" in title)
    expect(daily.locator("#order-status")).to_contain_text("Nguyễn Thu Nhung")
    expect(second.locator("#order-status")).to_contain_text("Trần Hoàng Lâm")
    page_query = parse_qs(urlsplit(daily.url).query)
    origin = f"{urlsplit(daily.url).scheme}://{urlsplit(daily.url).netloc}"
    vote_api = origin + "/api/method/food_order_app.api.get_order_status"
    response = daily.request.get(vote_api, params={"session": page_query["session"][0], "zalo_id": "other-account"})
    assert response.status == 403
    assert daily.request.get(origin + "/app", max_redirects=0).status == 403
    assert daily.request.get(origin + "/api/resource/User").status == 403
    expect(daily.locator("#menu .vote-order").first).to_be_visible()
    with daily.expect_response(lambda response: response.request.method == "POST" and
                               "food_order_app.demo_vote.register" in response.url) as orders:
        with daily.expect_navigation(wait_until="domcontentloaded"):
            daily.locator("#menu .vote-order").first.click()
    assert orders.value.status == 200
    expect(daily.locator("#order-status")).to_contain_text("Bạn đã đăng ký")
    expect(second.locator("#order-status")).to_contain_text("Trần Hoàng Lâm")
    with daily.expect_response(lambda response: response.request.method == "POST" and
                               "food_order_app.demo_vote.cancel" in response.url) as cancelled:
        daily.evaluate("window.cancelOrder()")
    assert cancelled.value.json()["message"]["success"]
    expect(daily.locator("#order-status")).to_contain_text("Bạn chưa đăng ký")

    customer = next(page for (title, account), page in pages.items()
                    if "Số dư" in title and account == "Nguyễn Thu Nhung")
    office = next(page for (title, _), page in pages.items() if title == "Duyệt yêu cầu nạp tiền")
    def wallet_amount():
        """Parse the signed VND value rendered by the real wallet page."""

        rendered = customer.locator("#wallet-balance").inner_text()
        match = re.search(r"-?\d[\d.\s]*", rendered)
        if not match:
            raise AssertionError(f"Cannot parse wallet balance: {rendered!r}")
        return int(re.sub(r"[^\d-]", "", match.group(0)))

    baseline = wallet_amount()
    test_run = token_hex(16)
    try:
        for amount, label, state in ((16000, "Duyệt", "Đã duyệt"), (17000, "Từ chối", "Đã từ chối")):
            customer.evaluate("run => { window.__VPTUTQ_E2E_RUN__ = run; }", test_run)
            customer.locator("[name=amount]").fill(str(amount))
            customer.get_by_role("button", name="Tạo mã QR").click()
            expect(customer.locator("#wallet-preview")).to_be_visible()
            customer.get_by_role("button", name="Đã thanh toán").click()
            expect(customer.locator("#wallet-status")).to_have_text("Đã gửi yêu cầu nạp tiền.")
            office.reload()
            pending = office.locator("#wallet-requests tr").filter(has_text=f"{amount // 1000}.000").filter(has_text="Chờ duyệt")
            pending.first.get_by_role("button", name=label, exact=True).click()
            confirmation = office.locator(".vpt-confirm-dialog[open]")
            confirmation.wait_for(state="visible", timeout=15_000)
            confirmation.get_by_role("button", name=label, exact=True).click()
            expect(office.locator("#wallet-status")).to_have_text("Đã cập nhật yêu cầu.")
            customer.reload()
            expect(customer.locator("#wallet-requests tr").filter(has_text=f"{amount // 1000}.000").first).to_contain_text(state)
        assert wallet_amount() == baseline + 16000
        assert customer.locator("#qr-code").count() == 0
    finally:
        cleanup = office.evaluate("""async run => {
            const csrf = document.cookie.split('; ').find(value => value.startsWith('lunch_vote_csrf='))?.split('=')[1];
            const response = await fetch('/api/method/food_order_app.demo_payment.cleanup_test_run', {
                method: 'POST', headers: { 'X-Lunch-Vote-CSRF': csrf }, body: new URLSearchParams({ test_run: run }),
            });
            return { status: response.status, body: await response.json() };
        }""", test_run)
        assert cleanup["status"] == 200, cleanup
        assert cleanup["body"]["message"]["removed"] <= 2

    bad = context.new_page()
    original = links[0]["url"]
    bad.goto(original[:-1] + ("0" if original[-1] != "0" else "1"))
    expect(bad.locator("#presentation-status")).to_have_attribute("data-error", "1")
    assert bad.request.post("http://localhost:8085/api/method/food_order_app.demo_access.redeem",
                            form={"token": original.rsplit("#", 1)[1]}).status == 403
    print("PASS đồng thời nhiều vai trò, từ chối sai hồ sơ, token sai, chặn Desk, đặt/hủy cơm, duyệt và từ chối nạp tiền")
    context.close()


if __name__ == "__main__":
    bundle = Path(os.environ["TEMP"]) / "vptutq-demo-handoff.json"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.getenv("VPTUTQ_BROWSER"))
        try:
            run(browser, json.loads(bundle.read_text(encoding="utf-8-sig"))["links"])
        finally:
            browser.close()
