"""Run isolated local browser E2E checks for lunch-order extensions.

This file contains no fixture creator, credentials, endpoint bypass, or runtime
configuration. The caller supplies ephemeral QA fixture IDs and credentials.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from urllib.parse import urlencode

from playwright.sync_api import BrowserContext, Page, expect, sync_playwright


def vote_url(base_url: str, session: str, zalo_id: str) -> str:
    return f"{base_url.rstrip('/')}/vote?{urlencode({'session': session, 'zalo_id': zalo_id})}"


def login(context: BrowserContext, base_url: str, email: str, password: str) -> Page:
    page = context.new_page()
    page.goto(f"{base_url.rstrip('/')}/login", wait_until="domcontentloaded")
    email_input = page.locator("#login_email")
    if not email_input.count():
        email_input = page.locator("input[name='usr'], input[type='email']").first
    password_input = page.locator("#login_password")
    if not password_input.count():
        password_input = page.locator("input[name='pwd'], input[type='password']").first
    email_input.fill(email)
    password_input.fill(password)
    submit = page.locator("button[type='submit']").first
    submit.click()
    page.wait_for_timeout(1200)
    if "/login" in page.url:
        raise AssertionError(f"Frappe login failed for QA user: {email}")
    return page


def wait_widget(page: Page) -> None:
    page.locator("#lunch-extension-root").wait_for(state="visible", timeout=15000)


def approve_dialog(page: Page, prompt_text: str | None = None) -> None:
    page.once("dialog", lambda dialog: dialog.accept(prompt_text) if prompt_text is not None else dialog.accept())


def close_transient_modal(page: Page) -> str | None:
    """Close only a rendered Frappe modal after the tested action has settled."""

    modal = page.locator(".modal:visible").last
    if modal.count():
        text = modal.inner_text()
        page.keyboard.press("Escape")
        try:
            modal.wait_for(state="hidden", timeout=5000)
        except Exception:
            close = modal.locator("button.close, button[data-dismiss='modal']").first
            if close.count():
                close.click()
                modal.wait_for(state="hidden", timeout=5000)
        return text
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--open-session", required=True)
    parser.add_argument("--closed-session", required=True)
    parser.add_argument("--stats-session", required=True)
    parser.add_argument("--user-email", required=True)
    parser.add_argument("--user-password", required=True)
    parser.add_argument("--manager-email", required=True)
    parser.add_argument("--manager-password", required=True)
    parser.add_argument("--user-zalo-id", required=True)
    parser.add_argument("--manager-zalo-id", required=True)
    parser.add_argument("--user-zalo-docname", required=True)
    parser.add_argument("--manager-target-zalo-docname", required=True)
    parser.add_argument("--screenshots", required=True)
    args = parser.parse_args()

    screenshots = Path(args.screenshots)
    screenshots.mkdir(parents=True, exist_ok=True)
    results: dict[str, object] = {}

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            guest = browser.new_context()
            guest_page = guest.new_page()
            guest_page.goto(vote_url(args.base_url, args.stats_session, args.user_zalo_id), wait_until="domcontentloaded")
            wait_widget(guest_page)
            summary = guest_page.locator("[data-testid='session-summary']")
            summary.wait_for(state="visible", timeout=15000)
            summary_text = summary.inner_text()
            assert "6" in summary_text, summary_text
            guest_page.screenshot(path=str(screenshots / "01-guest-statistics.png"), full_page=True)
            results["guest_statistics"] = summary_text
            assert not guest_page.locator("[data-testid='user-supplement']").count()
            guest.close()

            mobile = browser.new_context(viewport={"width": 390, "height": 844})
            mobile_page = mobile.new_page()
            mobile_page.goto(vote_url(args.base_url, args.stats_session, args.user_zalo_id), wait_until="domcontentloaded")
            wait_widget(mobile_page)
            mobile_page.locator("[data-testid='session-summary']").wait_for(state="visible", timeout=15000)
            mobile_page.screenshot(path=str(screenshots / "02-mobile-statistics.png"), full_page=True)
            results["mobile_statistics"] = "rendered"
            mobile.close()

            user_context = browser.new_context()
            user_page = login(user_context, args.base_url, args.user_email, args.user_password)
            user_page.goto(vote_url(args.base_url, args.open_session, args.user_zalo_id), wait_until="domcontentloaded")
            wait_widget(user_page)
            user_supplement = user_page.locator("[data-testid='user-supplement']")
            user_supplement.wait_for(state="visible", timeout=15000)
            assert not user_page.locator("[data-testid='manager-actions']").count()
            user_supplement.locator("[data-testid='user-supplement-menu']").select_option(index=0)
            user_supplement.locator("[data-testid='user-supplement-quantity']").fill("2")
            user_page.wait_for_timeout(1500)
            modal_text = close_transient_modal(user_page)
            if modal_text:
                results.setdefault("transient_modals", []).append(modal_text)
                print(json.dumps({"transient_modal": modal_text}, ensure_ascii=False), flush=True)
            user_supplement.locator("button").click()
            # The page can already contain an earlier terminal request.  Wait
            # for the freshly submitted Pending state rather than merely for
            # the pre-existing list element to be visible.
            expect(user_page.locator(".lunch-extension-status-list")).to_contain_text("Pending", timeout=15000)
            user_page.screenshot(path=str(screenshots / "03-user-pending-supplement.png"), full_page=True)
            results["user_supplement_pending"] = "rendered"

            manager_context = browser.new_context()
            manager_page = login(manager_context, args.base_url, args.manager_email, args.manager_password)
            manager_page.goto(f"{args.base_url.rstrip('/')}/app/lunch-statistics", wait_until="domcontentloaded")
            desk_statistics = manager_page.locator(".lunch-statistics")
            desk_statistics.wait_for(state="visible", timeout=20000)
            desk_statistics.locator(".js-summary").wait_for(state="visible", timeout=20000)
            manager_page.screenshot(path=str(screenshots / "07-desk-statistics.png"), full_page=True)
            results["desk_statistics"] = "rendered"

            manager_page.goto(f"{args.base_url.rstrip('/')}/app/lunch-adjustments", wait_until="domcontentloaded")
            desk_adjustments = manager_page.locator(".lunch-adjustments")
            desk_adjustments.wait_for(state="visible", timeout=20000)
            desk_adjustments.locator(".js-pending").wait_for(state="visible", timeout=20000)
            manager_page.screenshot(path=str(screenshots / "08-desk-adjustments.png"), full_page=True)
            results["desk_adjustments"] = "rendered"

            manager_page.goto(vote_url(args.base_url, args.open_session, args.manager_zalo_id), wait_until="domcontentloaded")
            wait_widget(manager_page)
            manager = manager_page.locator("[data-testid='manager-actions']")
            manager.wait_for(state="visible", timeout=15000)
            pending = manager.locator("[data-testid='manager-pending-item']").first
            pending.wait_for(state="visible", timeout=15000)
            pending.locator("[data-testid='manager-approve']").click()
            manager.locator("[data-testid='manager-pending-item']").wait_for(state="detached", timeout=15000)
            manager_page.wait_for_timeout(1200)
            modal_text = close_transient_modal(manager_page)
            if modal_text:
                results.setdefault("transient_modals", []).append(modal_text)
            manager.wait_for(state="visible", timeout=15000)
            manager_page.screenshot(path=str(screenshots / "04-manager-approved-supplement.png"), full_page=True)
            results["manager_approval"] = "rendered"

            manager.locator(".lunch-extension-manager-toolbar button").first.click()
            manager_supplement = manager.locator("[data-testid='manager-supplement']")
            manager_supplement.wait_for(state="visible", timeout=15000)
            manager_supplement.locator("[data-testid='manager-user']").select_option(args.user_zalo_docname)
            manager_supplement.locator("[data-testid='manager-menu']").select_option(index=0)
            manager_supplement.locator("input[type='number']").fill("1")
            approve_dialog(manager_page)
            manager_supplement.locator("button").click()
            manager_supplement.wait_for(state="hidden", timeout=15000)
            manager_page.wait_for_timeout(1200)
            modal_text = close_transient_modal(manager_page)
            if modal_text:
                results.setdefault("transient_modals", []).append(modal_text)
            manager.wait_for(state="visible", timeout=15000)
            results["manager_direct_supplement"] = "rendered"

            user_page.goto(vote_url(args.base_url, args.closed_session, args.user_zalo_id), wait_until="domcontentloaded")
            wait_widget(user_page)
            user_cancel = user_page.locator("[data-testid='user-cancellation']")
            user_cancel.wait_for(state="visible", timeout=15000)
            user_cancel.locator("input[type='checkbox']").first.check()
            user_cancel.locator("[data-testid='user-cancellation-reason']").fill("QA rejection path")
            user_cancel.locator("button").click()
            user_page.locator(".lunch-extension-status-list").wait_for(state="visible", timeout=15000)

            manager_page.goto(vote_url(args.base_url, args.closed_session, args.manager_zalo_id), wait_until="domcontentloaded")
            wait_widget(manager_page)
            manager = manager_page.locator("[data-testid='manager-actions']")
            pending = manager.locator("[data-testid='manager-pending-item']").first
            pending.wait_for(state="visible", timeout=15000)
            approve_dialog(manager_page, "QA rejection reason")
            pending.locator("[data-testid='manager-reject']").click()
            manager.locator("[data-testid='manager-pending-item']").wait_for(state="detached", timeout=15000)
            manager_page.wait_for_timeout(1200)
            modal_text = close_transient_modal(manager_page)
            if modal_text:
                results.setdefault("transient_modals", []).append(modal_text)
            user_page.goto(vote_url(args.base_url, args.closed_session, args.user_zalo_id), wait_until="domcontentloaded")
            wait_widget(user_page)
            status_text = user_page.locator(".lunch-extension-status-list").inner_text()
            assert "Rejected" in status_text and "QA rejection reason" in status_text, status_text
            results["rejection_reason_visible"] = status_text

            user_cancel = user_page.locator("[data-testid='user-cancellation']")
            user_cancel.locator("input[type='checkbox']").nth(1).check()
            user_cancel.locator("[data-testid='user-cancellation-reason']").fill("QA approval path")
            user_cancel.locator("button").click()
            user_page.locator(".lunch-extension-status-list").wait_for(state="visible", timeout=15000)

            manager_page.goto(vote_url(args.base_url, args.closed_session, args.manager_zalo_id), wait_until="domcontentloaded")
            wait_widget(manager_page)
            manager = manager_page.locator("[data-testid='manager-actions']")
            pending = manager.locator("[data-testid='manager-pending-item']").first
            pending.wait_for(state="visible", timeout=15000)
            pending.locator("[data-testid='manager-approve']").click()
            manager.locator("[data-testid='manager-pending-item']").wait_for(state="detached", timeout=15000)
            manager_page.wait_for_timeout(1200)
            modal_text = close_transient_modal(manager_page)
            if modal_text:
                results.setdefault("transient_modals", []).append(modal_text)
            manager.wait_for(state="visible", timeout=15000)
            manager_page.screenshot(path=str(screenshots / "05-manager-approved-cancellation.png"), full_page=True)
            results["user_cancellation_approval"] = "rendered"

            manager.locator(".lunch-extension-manager-toolbar button").nth(1).click()
            manager_cancel = manager.locator("[data-testid='manager-cancellation']")
            manager_cancel.wait_for(state="visible", timeout=15000)
            manager_cancel.locator("[data-testid='manager-cancel-user']").select_option(args.manager_target_zalo_docname)
            manager_cancel.locator("[data-testid='manager-order']").first.wait_for(state="visible", timeout=15000)
            manager_cancel.locator("[data-testid='manager-order']").first.check()
            approve_dialog(manager_page)
            manager_cancel.locator("button").click()
            manager_cancel.wait_for(state="hidden", timeout=15000)
            manager_page.wait_for_timeout(1200)
            modal_text = close_transient_modal(manager_page)
            if modal_text:
                results.setdefault("transient_modals", []).append(modal_text)
            manager.wait_for(state="visible", timeout=15000)
            manager_page.screenshot(path=str(screenshots / "06-manager-direct-cancellation.png"), full_page=True)
            results["manager_direct_cancellation"] = "rendered"

            user_context.close()
            manager_context.close()
        finally:
            browser.close()

    print(json.dumps({"status": "PASS", "results": results}, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
