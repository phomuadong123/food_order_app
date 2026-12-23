"""Exercise real popup interactions at the accepted local QA viewports."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

from playwright.sync_api import Page, expect, sync_playwright


VIEWPORTS = [
    (320, 480), (360, 640), (375, 667), (390, 700), (414, 736), (430, 740),
    (768, 900), (1024, 768), (1280, 900), (1366, 900), (1440, 900), (1920, 1080),
]


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def link(links: list[dict], text: str) -> dict:
    return next(item for item in links if text in item.get("title", ""))


def open_signed(context, item: dict) -> Page:
    page = context.new_page()
    page.goto(item["url"], wait_until="domcontentloaded")
    page.wait_for_url(lambda url: "/trai-nghiem" not in url, timeout=15_000)
    assert urlsplit(page.url).path == "/vote" or page.locator(".vpt-main").count()
    return page


def assert_inside_viewport(page: Page, selector: str, width: int, height: int) -> None:
    bounds = page.locator(selector).evaluate("""element => {
        const rect = element.getBoundingClientRect();
        return { left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom };
    }""")
    assert bounds["left"] >= -1 and bounds["top"] >= -1, bounds
    assert bounds["right"] <= width + 1 and bounds["bottom"] <= height + 1, bounds


def verify_daily_confirm(browser, item: dict, width: int, height: int) -> None:
    context = browser.new_context(viewport={"width": width, "height": height})
    try:
        page = open_signed(context, item)
        page.locator("#cancel-btn").click()
        dialog = page.locator(".vpt-confirm-dialog[open]")
        dialog.wait_for(state="visible", timeout=15_000)
        assert_inside_viewport(page, ".vpt-confirm-dialog[open]", width, height)
        expect(dialog.locator(".vpt-confirm-cancel")).to_be_visible()
        expect(dialog.locator(".vpt-confirm-approve")).to_be_visible()
        page.keyboard.press("Escape")
        dialog.wait_for(state="detached", timeout=10_000)
    finally:
        context.close()


def verify_extension_dialog(browser, item: dict, width: int, height: int) -> None:
    context = browser.new_context(viewport={"width": width, "height": height})
    try:
        page = open_signed(context, item)
        page.get_by_test_id("open-supplement-request").click()
        dialog = page.locator(".lunch-extension-modal:visible").last
        dialog.wait_for(state="visible", timeout=15_000)
        assert_inside_viewport(page, ".lunch-extension-dialog", width, height)
        body = dialog.locator(".lunch-extension-dialog-body")
        body.hover()
        page.mouse.wheel(0, 900)
        expect(dialog.locator(".lunch-extension-dialog-actions button")).to_be_visible()
        dialog.locator(".lunch-extension-dialog-close").click()
        dialog.wait_for(state="hidden", timeout=10_000)
    finally:
        context.close()


def verify_conference_dialog(browser, item: dict, width: int, height: int) -> None:
    context = browser.new_context(viewport={"width": width, "height": height})
    try:
        page = open_signed(context, item)
        dialog = page.locator("dialog[open]")
        dialog.wait_for(state="visible", timeout=15_000)
        assert_inside_viewport(page, "dialog[open]", width, height)
        body = dialog.locator(".vpt-dialog-body")
        body.hover()
        page.mouse.wheel(0, 1200)
        expect(dialog.locator(".vpt-actions button.vpt-primary")).to_be_visible()
        dialog.locator(".vpt-dismiss").click()
        dialog.wait_for(state="hidden", timeout=10_000)
    finally:
        context.close()


def main() -> int:
    bundle = Path(os.environ["TEMP"]) / "vptutq-demo-handoff.json"
    links = json.loads(bundle.read_text(encoding="utf-8-sig"))["links"]
    registered = link(links, "Bữa trưa đang mở · Đã đăng ký")
    supplement = link(links, "Phiên đã đóng · Yêu cầu bổ sung")
    conference = link(links, "Tạo phiên đăng ký")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.getenv("VPTUTQ_BROWSER"))
        try:
            for width, height in VIEWPORTS:
                verify_daily_confirm(browser, registered, width, height)
                verify_extension_dialog(browser, supplement, width, height)
                verify_conference_dialog(browser, conference, width, height)
                print(f"PASS responsive popup {width}x{height}")
        finally:
            browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
