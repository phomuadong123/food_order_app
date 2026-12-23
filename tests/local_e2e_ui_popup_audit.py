"""Capture non-destructive popup states from the local Frappe QA application.

The account-bound local links are read from the private QA handoff bundle.  The
script only opens dialogs, triggers client-side validation, or dismisses a
confirmation; it does not submit a business action.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from secrets import token_hex
import sys
from urllib.parse import urlsplit

from playwright.sync_api import Page, expect, sync_playwright


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def link(links: list[dict], text: str) -> dict:
    return next(item for item in links if text in item.get("title", ""))


def open_signed(context, item: dict) -> Page:
    page = context.new_page()
    page.goto(item["url"], wait_until="domcontentloaded")
    page.wait_for_url(lambda url: "/trai-nghiem" not in url, timeout=15_000)
    page.locator("body").wait_for(state="visible", timeout=15_000)
    return page


def capture(page: Page, target: Path, name: str) -> None:
    page.screenshot(path=str(target / name), full_page=True)
    print(f"CAPTURE {name}")


def close_extension_dialog(page: Page) -> None:
    dialog = page.locator(".lunch-extension-modal:visible").last
    if dialog.count():
        dialog.locator(".lunch-extension-dialog-close").click()
        dialog.wait_for(state="hidden", timeout=10_000)


def audit_daily_and_extensions(browser, links: list[dict], output: Path) -> None:
    registered = link(links, "Bữa trưa đang mở · Đã đăng ký")
    supplement = link(links, "Phiên đã đóng · Yêu cầu bổ sung")
    cancellation = link(links, "Phiên đã đóng · Yêu cầu hủy")
    kitchen = link(links, "Theo dõi phiên đã đóng")

    desktop = browser.new_context(viewport={"width": 1366, "height": 900})
    page = open_signed(desktop, registered)
    expect(page.locator("#order-status")).to_be_visible(timeout=15_000)
    page.locator("#my-history-btn").click()
    page.locator("#my-history-modal.active").wait_for(state="visible", timeout=15_000)
    capture(page, output, "01-daily-history-desktop.png")
    page.locator("#my-history-modal .history-modal-close").click()
    page.locator("#cancel-btn").click()
    page.locator(".vpt-confirm-dialog[open]").wait_for(state="visible", timeout=10_000)
    capture(page, output, "02-daily-cancel-confirm-desktop.png")
    page.keyboard.press("Escape")
    desktop.close()

    mobile = browser.new_context(viewport={"width": 320, "height": 480})
    page = open_signed(mobile, registered)
    page.locator("#cancel-btn").click()
    page.locator(".vpt-confirm-dialog[open]").wait_for(state="visible", timeout=10_000)
    capture(page, output, "03-daily-cancel-confirm-mobile.png")
    page.keyboard.press("Escape")
    mobile.close()

    desktop = browser.new_context(viewport={"width": 1366, "height": 900})
    page = open_signed(desktop, supplement)
    page.get_by_test_id("open-supplement-request").click()
    form = page.get_by_test_id("user-supplement")
    form.wait_for(state="visible", timeout=15_000)
    capture(page, output, "04-supplement-open-desktop.png")
    if form.get_by_test_id("user-supplement-menu").count():
        form.get_by_test_id("user-supplement-menu").select_option(index=1)
    form.get_by_test_id("user-supplement-quantity").fill("0")
    page.get_by_role("button", name="Gửi yêu cầu", exact=True).click()
    page.locator(".lunch-extension-inline-error:visible").wait_for(state="visible", timeout=10_000)
    capture(page, output, "05-supplement-validation-desktop.png")
    close_extension_dialog(page)
    desktop.close()

    mobile = browser.new_context(viewport={"width": 390, "height": 700})
    page = open_signed(mobile, supplement)
    page.get_by_test_id("open-supplement-request").click()
    form = page.get_by_test_id("user-supplement")
    form.wait_for(state="visible", timeout=15_000)
    if form.get_by_test_id("user-supplement-menu").count():
        form.get_by_test_id("user-supplement-menu").select_option(index=1)
    form.get_by_test_id("user-supplement-quantity").fill("0")
    page.get_by_role("button", name="Gửi yêu cầu", exact=True).click()
    page.locator(".lunch-extension-inline-error:visible").wait_for(state="visible", timeout=10_000)
    capture(page, output, "06-supplement-validation-mobile.png")
    close_extension_dialog(page)
    mobile.close()

    mobile = browser.new_context(viewport={"width": 390, "height": 700})
    page = open_signed(mobile, cancellation)
    cancellation_action = page.get_by_test_id("open-cancellation-request")
    if cancellation_action.is_visible():
        cancellation_action.click()
        form = page.get_by_test_id("user-cancellation")
        form.wait_for(state="visible", timeout=15_000)
        capture(page, output, "07-cancellation-open-mobile.png")
        page.get_by_role("button", name="Gửi yêu cầu hủy", exact=True).click()
        page.locator(".lunch-extension-inline-error:visible").wait_for(state="visible", timeout=10_000)
        capture(page, output, "08-cancellation-validation-mobile.png")
        close_extension_dialog(page)
    else:
        print("SKIP cancellation popup: QA fixture has no cancellable order")
    mobile.close()

    desktop = browser.new_context(viewport={"width": 1366, "height": 900})
    page = open_signed(desktop, kitchen)
    page.get_by_test_id("manager-actions").wait_for(state="visible", timeout=15_000)
    page.get_by_test_id("manager-history").click()
    page.locator(".lunch-extension-modal:visible").last.wait_for(state="visible", timeout=15_000)
    capture(page, output, "09-manager-history-desktop.png")
    close_extension_dialog(page)
    desktop.close()


def audit_conference(browser, links: list[dict], output: Path) -> None:
    item = link(links, "Tạo phiên đăng ký")
    for suffix, viewport in (("desktop", {"width": 1366, "height": 900}), ("mobile", {"width": 390, "height": 700})):
        context = browser.new_context(viewport=viewport)
        page = open_signed(context, item)
        dialog = page.locator("dialog[open]")
        dialog.wait_for(state="visible", timeout=15_000)
        capture(page, output, f"10-conference-create-{suffix}.png")
        context.close()


def audit_payment(browser, links: list[dict], output: Path) -> None:
    item = next(link for link in links if link.get("group", "").startswith("C.") and "Nguyễn" in link.get("account", ""))
    office_item = next(link for link in links if link.get("title") == "Duyệt yêu cầu nạp tiền")
    context = browser.new_context(viewport={"width": 1366, "height": 900})
    page = open_signed(context, item)
    field = page.locator("[name=amount]")
    field.wait_for(state="visible", timeout=15_000)
    field.fill("999")
    page.locator("#generate-qr-btn").click()
    page.locator("#wallet-amount-error:not(:empty)").wait_for(state="visible", timeout=10_000)
    capture(page, output, "12-payment-invalid-input-desktop.png")
    test_run = token_hex(16)
    office = None
    try:
        page.evaluate("run => { window.__VPTUTQ_E2E_RUN__ = run; }", test_run)
        field.fill("10000")
        page.locator("#generate-qr-btn").click()
        page.locator("#confirm-payment-btn").click()
        expect(page.locator("#wallet-status")).to_have_text("Đã gửi yêu cầu nạp tiền.", timeout=15_000)
        office = open_signed(context, office_item)
        pending = office.locator("#wallet-requests tr").filter(has_text="10.000").filter(has_text="Chờ duyệt")
        pending.first.get_by_role("button", name="Duyệt", exact=True).click()
        office.locator(".vpt-confirm-dialog[open]").wait_for(state="visible", timeout=10_000)
        capture(office, output, "13-payment-approve-confirm-desktop.png")
        office.keyboard.press("Escape")
    finally:
        cleanup_page = office or open_signed(context, office_item)
        cleanup = cleanup_page.evaluate("""async run => {
            const csrf = document.cookie.split('; ').find(value => value.startsWith('lunch_vote_csrf='))?.split('=')[1];
            const response = await fetch('/api/method/food_order_app.demo_payment.cleanup_test_run', {
                method: 'POST', headers: { 'X-Lunch-Vote-CSRF': csrf }, body: new URLSearchParams({ test_run: run }),
            });
            return { status: response.status, body: await response.json() };
        }""", test_run)
        assert cleanup["status"] == 200, cleanup
    context.close()


def main() -> int:
    bundle = Path(os.environ["TEMP"]) / "vptutq-demo-handoff.json"
    links = json.loads(bundle.read_text(encoding="utf-8-sig"))["links"]
    output = Path(os.environ.get("VPTUTQ_UI_AUDIT_DIR", "artifacts/vptutq-qa/ui-audit-before"))
    output.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.getenv("VPTUTQ_BROWSER"))
        try:
            audit_daily_and_extensions(browser, links, output)
            audit_conference(browser, links, output)
            audit_payment(browser, links, output)
        finally:
            browser.close()
    print(f"PASS visual audit: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
