"""Exercise REQ38--42 through the real local Frappe UI.

The script deliberately consumes the short-lived, account-bound links generated
by ``food_order_app.demo_access.issue``.  It neither injects a user identity nor
calls the business APIs directly: every mutation starts from the rendered Vote
controls and is persisted by the QA site's MariaDB database.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

from playwright.sync_api import Page, expect, sync_playwright


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def link(links: list[dict], title: str) -> dict:
    return next(item for item in links if item.get("title") == title)


def open_signed_vote(context, item: dict) -> Page:
    """Redeem a QA link in its own browser context without exposing its token."""

    page = context.new_page()
    page.goto(item["url"], wait_until="domcontentloaded")
    page.wait_for_url(lambda url: "/trai-nghiem" not in url, timeout=15_000)
    assert urlsplit(page.url).path == "/vote", page.url
    page.locator("#order-status").wait_for(state="visible", timeout=15_000)
    # ``aside`` has no intrinsic size until an eligible action is appended, so
    # visibility of that wrapper is not a valid user-facing readiness signal.
    # Individual test steps wait for their actual rendered controls instead.
    return page


def wait_manager(page: Page):
    manager = page.get_by_test_id("manager-actions")
    manager.wait_for(state="visible", timeout=15_000)
    return manager


def current_dialog(page: Page):
    dialog = page.locator(".lunch-extension-modal:visible").last
    dialog.wait_for(state="visible", timeout=15_000)
    return dialog


def submit_user_supplement(page: Page) -> None:
    status = page.locator("#lunch-extension-user-request-status")
    if status.count() and "chờ duyệt" in status.inner_text().lower():
        return
    page.get_by_test_id("open-supplement-request").click()
    form = page.get_by_test_id("user-supplement")
    form.wait_for(state="visible", timeout=15_000)
    menu = form.get_by_test_id("user-supplement-menu")
    if menu.count():
        menu.select_option(index=1)
    form.get_by_test_id("user-supplement-quantity").fill("2")
    current_dialog(page).get_by_role("button", name="Gửi yêu cầu", exact=True).click()
    try:
        form.wait_for(state="hidden", timeout=15_000)
    except Exception as error:
        raise AssertionError(f"Supplement request stayed open: {form.inner_text()}") from error
    expect(page.locator("#lunch-extension-user-request-status")).to_contain_text("chờ duyệt", timeout=15_000)


def submit_user_cancellation(page: Page, screenshots: Path | None = None) -> None:
    status = page.locator("#lunch-extension-user-request-status")
    if status.count() and "chờ duyệt" in status.inner_text().lower():
        return
    page.get_by_test_id("open-cancellation-request").click()
    form = page.get_by_test_id("user-cancellation")
    form.wait_for(state="visible", timeout=15_000)
    if screenshots:
        page.screenshot(path=str(screenshots / "03a-user-cancellation-open-mobile.png"), full_page=True)
    current_dialog(page).get_by_role("button", name="Gửi yêu cầu hủy", exact=True).click()
    expect(form.locator(".lunch-extension-inline-error")).to_be_visible(timeout=15_000)
    if screenshots:
        page.screenshot(path=str(screenshots / "03b-user-cancellation-validation-mobile.png"), full_page=True)
    form.locator("input[type='checkbox']").first.check()
    form.get_by_test_id("user-cancellation-reason").fill("QA E2E: từ chối có lý do")
    current_dialog(page).get_by_role("button", name="Gửi yêu cầu hủy", exact=True).click()
    try:
        form.wait_for(state="hidden", timeout=15_000)
    except Exception as error:
        raise AssertionError(f"Cancellation request stayed open: {form.inner_text()}") from error
    expect(page.locator("#lunch-extension-user-request-status")).to_contain_text("chờ duyệt", timeout=15_000)


def decide_pending(page: Page, *, kind: str, decision: str, reason: str | None = None) -> None:
    # The independently authenticated manager explicitly reloads before making
    # a decision, exercising the required server-backed cross-context refresh.
    page.reload(wait_until="domcontentloaded")
    manager = wait_manager(page)
    manager.get_by_test_id(f"manager-pending-{kind}").click()
    dialog = current_dialog(page)
    dialog.get_by_test_id("pending-request-select").first.check()
    if decision == "approve":
        dialog.get_by_test_id("pending-approve").click()
        current_dialog(page).get_by_role("button", name="Duyệt yêu cầu", exact=True).click()
    else:
        dialog.get_by_test_id("pending-reject").click()
        reject = current_dialog(page)
        reject.locator("textarea").fill(reason or "QA E2E: từ chối có lý do")
        reject.get_by_role("button", name="Từ chối", exact=True).click()
    # Successful approval reloads the canonical Vote page; rejection returns to
    # the still-authenticated page.  Both are checked through the rendered UI.
    wait_manager(page)


def direct_supplement_and_undo(page: Page) -> None:
    manager = wait_manager(page)
    manager.get_by_role("button", name="Bổ sung trực tiếp", exact=True).click()
    form = page.get_by_test_id("manager-supplement")
    form.wait_for(state="visible", timeout=15_000)
    search = form.get_by_test_id("manager-user-search")
    search.fill("Nguyễn Thu Nhung")
    form.get_by_test_id("manager-user-result").first.wait_for(state="visible", timeout=15_000)
    form.get_by_test_id("manager-user-result").first.click()
    menu = form.get_by_test_id("manager-menu")
    if menu.is_visible():
        menu.select_option(index=0)
    form.locator("input[type='number']").fill("1")
    current_dialog(page).get_by_role("button", name="Tiếp tục", exact=True).click()
    current_dialog(page).get_by_role("button", name="Xác nhận", exact=True).click()
    # Direct actions navigate back to the canonical Vote URL after the server
    # transaction. Reload first so history/undo is exercised on fresh data.
    page.reload(wait_until="domcontentloaded")
    wait_manager(page)
    undo_latest(page, "QA E2E: hoàn tác bổ sung trực tiếp")


def direct_cancellation_and_undo(page: Page) -> None:
    manager = wait_manager(page)
    manager.get_by_role("button", name="Hủy trực tiếp", exact=True).click()
    form = page.get_by_test_id("manager-cancellation")
    form.wait_for(state="visible", timeout=15_000)
    form.get_by_test_id("manager-order-search").fill("Nguyễn Thu Nhung")
    form.get_by_test_id("manager-order").first.wait_for(state="visible", timeout=15_000)
    form.get_by_test_id("manager-order").first.check()
    form.locator("textarea").fill("QA E2E: hủy trực tiếp")
    current_dialog(page).get_by_role("button", name="Tiếp tục", exact=True).click()
    current_dialog(page).get_by_role("button", name="Xác nhận hủy", exact=True).click()
    page.reload(wait_until="domcontentloaded")
    wait_manager(page)
    undo_latest(page, "QA E2E: hoàn tác hủy trực tiếp")


def undo_latest(page: Page, reason: str) -> None:
    manager = wait_manager(page)
    manager.get_by_test_id("manager-history").click()
    history = current_dialog(page)
    undo = history.locator(".lunch-extension-undo-action").first
    undo.wait_for(state="visible", timeout=15_000)
    undo.click()
    confirmation = current_dialog(page)
    confirmation.locator("textarea").fill(reason)
    confirmation.get_by_role("button", name="Xác nhận hoàn tác", exact=True).click()
    expect(history).to_contain_text("Đã hoàn tác thao tác.", timeout=15_000)
    history.locator("button.lunch-extension-neutral").last.click()


def main() -> int:
    bundle = Path(os.environ["TEMP"]) / "vptutq-demo-handoff.json"
    payload = json.loads(bundle.read_text(encoding="utf-8-sig"))
    links = payload["links"]
    supplement = link(links, "Phiên đã đóng · Yêu cầu bổ sung")
    # Use two independent browser contexts for the same synthetic User.  The
    # cancellation context is reloaded after the approved supplement so the
    # server supplies an active order rather than relying on stale QA history.
    cancellation = supplement
    kitchen = link(links, "Theo dõi phiên đã đóng")
    screenshots = Path("artifacts") / "vptutq-qa" / "extensions"
    screenshots.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.getenv("VPTUTQ_BROWSER"))
        try:
            user_supplement = browser.new_context(viewport={"width": 1366, "height": 900})
            user_cancellation = browser.new_context(viewport={"width": 390, "height": 844})
            kitchen_context = browser.new_context(viewport={"width": 1366, "height": 900})
            supplement_page = open_signed_vote(user_supplement, supplement)
            cancellation_page = open_signed_vote(user_cancellation, cancellation)
            kitchen_page = open_signed_vote(kitchen_context, kitchen)

            submit_user_supplement(supplement_page)
            supplement_page.screenshot(path=str(screenshots / "01-user-supplement-pending.png"), full_page=True)
            decide_pending(kitchen_page, kind="supplement", decision="approve")
            supplement_page.reload(wait_until="domcontentloaded")
            expect(supplement_page.locator("#lunch-extension-user-request-status")).to_contain_text("đã duyệt", timeout=15_000)
            supplement_page.screenshot(path=str(screenshots / "02-user-supplement-approved.png"), full_page=True)

            cancellation_page.reload(wait_until="domcontentloaded")
            submit_user_cancellation(cancellation_page, screenshots)
            cancellation_page.screenshot(path=str(screenshots / "03-user-cancellation-pending-mobile.png"), full_page=True)
            decide_pending(kitchen_page, kind="cancellation", decision="reject")
            cancellation_page.reload(wait_until="domcontentloaded")
            cancellation_page.get_by_test_id("user-cancellation-details").click()
            rejection_details = current_dialog(cancellation_page)
            expect(rejection_details).to_contain_text("QA E2E: từ chối có lý do", timeout=15_000)
            rejection_details.locator("button.lunch-extension-neutral").last.click()

            # The two direct paths exercise Pay/Refund compensation and the
            # rendered undo confirmation against the server's audit history.
            direct_supplement_and_undo(kitchen_page)
            direct_cancellation_and_undo(kitchen_page)
            kitchen_page.screenshot(path=str(screenshots / "04-kitchen-history-and-undo.png"), full_page=True)

            print("PASS REQ38-42 UI: 3 contexts, request/approve/reject/direct/undo")
            user_supplement.close()
            user_cancellation.close()
            kitchen_context.close()
        finally:
            browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
