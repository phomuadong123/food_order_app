"""Exercise both extension request transports against the local Frappe QA site.

The test uses an already-issued, account-bound demo link.  It only reads the
extension capability endpoint, records no credential values, and switches off
jQuery after the initial render to make the next polling cycle use ``fetch``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


BASE_URL = "http://localhost:8085"


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def is_real_frappe_token(page) -> bool:
    return page.evaluate("""() => {
        const token = window.frappe?.csrf_token;
        return typeof token === "string" && Boolean(token.trim()) && token.trim() !== "None";
    }""")


def open_vote(context, item):
    page = context.new_page()
    responses = []

    def record(response):
        if (
            response.request.method == "POST"
            and "get_extension_capability" in response.url
        ):
            responses.append(response)

    page.on("response", record)
    page.goto(item["url"], wait_until="domcontentloaded")
    page.wait_for_url(lambda url: "/trai-nghiem" not in url, timeout=15_000)
    assert urlsplit(page.url).path == "/vote", page.url
    expect(page.locator("#order-status")).to_be_visible(timeout=15_000)
    page.locator("#lunch-extension-root").wait_for(state="attached", timeout=15_000)
    wait_for_capability(page, responses)
    return page, responses


def wait_for_capability(page, responses):
    deadline = time.monotonic() + 15
    while not responses and time.monotonic() < deadline:
        page.wait_for_timeout(250)
    assert responses, "Extension capability call was not observed"


def assert_csrf_headers(page, response, *, frappe_token_expected):
    headers = response.request.all_headers()
    assert response.status == 200, response.status
    assert "x-lunch-vote-csrf" in headers
    assert ("x-frappe-csrf-token" in headers) is frappe_token_expected


def desk_csrf_token(context):
    page = context.new_page()
    page.goto(f"{BASE_URL}/app", wait_until="domcontentloaded")
    page.wait_for_function("""() => {
        const token = window.frappe?.csrf_token;
        return typeof token === "string" && Boolean(token.trim()) && token.trim() !== "None";
    }""", timeout=15_000)
    token = page.evaluate("window.frappe.csrf_token")
    page.close()
    return token


def forward_desk_token_to_vote(context, token):
    """Model the authenticated web-page branch without exposing the token."""

    script = """(() => {
        const token = __TOKEN__;
        let frappeValue;
        Object.defineProperty(window, "frappe", {
            configurable: true,
            get: () => frappeValue,
            set: (value) => {
                frappeValue = value;
                Object.defineProperty(value, "csrf_token", {
                    configurable: true,
                    get: () => token,
                    set: () => {},
                });
            },
        });
    })()""".replace("__TOKEN__", json.dumps(token))
    context.add_init_script(script)


def main() -> int:
    bundle = Path(os.environ["TEMP"]) / "vptutq-demo-handoff.json"
    links = json.loads(bundle.read_text(encoding="utf-8-sig"))["links"]
    item = next(link for link in links if str(link.get("group", "")).startswith("A."))
    password = os.environ["VPTUTQ_DEMO_PASSWORD"]

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.getenv("VPTUTQ_BROWSER"))
        try:
            context = browser.new_context(viewport={"width": 1366, "height": 900})
            page, responses = open_vote(context, item)
            assert not is_real_frappe_token(page)
            assert_csrf_headers(page, responses[-1], frappe_token_expected=False)

            # A live page normally uses jQuery.  The thirty-second wait is the
            # application's own 30-second poll, now deliberately routed through
            # native fetch without changing any business data.
            initial_count = len(responses)
            page.evaluate("window.$ = null; window.jQuery = null;")
            deadline = time.monotonic() + 40
            while len(responses) == initial_count and time.monotonic() < deadline:
                page.wait_for_timeout(250)
            assert len(responses) > initial_count, "Native fetch polling call was not observed"
            assert_csrf_headers(page, responses[-1], frappe_token_expected=False)

            # The isolated public Vote template deliberately receives no Frappe
            # token, even when the browser also has a Desk session.  Obtain a
            # genuine token from Desk and make it the dynamic value available to
            # the next public page.  The 200 response proves Frappe accepted that
            # real token before the application endpoint ran.
            authenticated = browser.new_context(viewport={"width": 1366, "height": 900})
            login = authenticated.request.post(
                f"{BASE_URL}/api/method/login",
                form={"usr": "vanphong@vptutq.example", "pwd": password},
            )
            assert login.ok, "QA Frappe login failed"
            forward_desk_token_to_vote(authenticated, desk_csrf_token(authenticated))
            authenticated_page, authenticated_responses = open_vote(authenticated, item)
            assert is_real_frappe_token(authenticated_page)
            assert_csrf_headers(
                authenticated_page, authenticated_responses[-1], frappe_token_expected=True,
            )

            print("PASS extension transport: Guest and Frappe-session CSRF; jQuery and native fetch")
            context.close()
            authenticated.close()
        finally:
            browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
