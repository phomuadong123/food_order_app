/* Opt-in component test (jsdom 26). From a test environment with jsdom installed:
 * node --test tests/offline_wallet_history.cjs
 * No site, account, payment service or socket is used. Browser/device QA is separate. */
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { JSDOM } = require("jsdom");
const source = fs.readFileSync(path.join(__dirname, "../food_order_app/public/js/demo_payment.js"), "utf8");
const html = fs.readFileSync(path.join(__dirname, "../food_order_app/www/nap-tien-trai-nghiem.html"), "utf8");
const tick = () => new Promise(resolve => setImmediate(resolve));

async function openScreen(t, count, approve = true) {
    const dom = new JSDOM(html, { url: "https://fixture.invalid", runScripts: "outside-only" });
    t.after(() => dom.window.close());
    const { window } = dom, doc = window.document;
    const requests = Array.from({length: count}, (_, i) => ({
        name: "fixture-" + i, full_name: "Người kiểm thử " + i, amount: 10000 + i,
        status: "Pending", creation: "2026-12-23 12:00:00",
    }));
    const calls = [], buttons = [];
    const create = doc.createElement.bind(doc);
    doc.createElement = (...args) => {
        const el = create(...args);
        if(el.tagName === "BUTTON") buttons.push(el);
        return el;
    };
    window.fetch = async (url, options) => {
        calls.push([url, options.method || "GET"]);
        assert.equal(url, "/api/method/food_order_app.demo_payment.read_wallet");
        assert.equal(options.method || "GET", "GET");
        return { ok: true, json: async () => ({ message: {
            person: "Người thử", approve, balance: 15000, requests, transactions: [],
        } }) };
    };
    window.eval(source);
    await tick();
    assert.equal(calls.length, 1);
    const list = doc.querySelector("#wallet-requests");
    return { window, doc, list, calls, buttons, pagerButtons: () => [...list.querySelectorAll(".vpt-pager button")] };
}

test("queues render actions only for this page, not all records", async t => {
    const { list, buttons } = await openScreen(t, 1000);
    assert.equal(list.querySelectorAll("tbody tr").length, 10);
    assert.equal(buttons.filter(b => b.dataset.decision).length, 20);
});

test("paging retains the focused control and live region; focus switches at last/first boundaries", async t => {
    const { doc, list, pagerButtons, calls } = await openScreen(t, 21);
    const summary = list.querySelector(".vpt-pager [role=status],.vpt-pager [aria-live]");
    const move = (i, page, focused, visibleRows) => {
        const trigger = pagerButtons()[i];
        trigger.focus();
        trigger.click();
        assert.equal(doc.activeElement, pagerButtons()[focused], "expected enabled paging control to retain focus");
        assert.equal(summary.textContent, "Trang " + page + "/3");
        assert.equal(summary.isConnected, true);
        assert.equal(list.querySelectorAll("tbody tr").length, visibleRows);
    };
    move(1, 2, 1, 10);
    move(1, 3, 0, 1);
    move(0, 2, 0, 10);
    move(0, 1, 1, 10);
    assert.equal(calls.length, 1, "page navigation must not contact the server");
});

test("table scroll area is named/focusable; no pager for <=10 records", async t => {
    const { list } = await openScreen(t, 5, false);
    const region = list.querySelector("[role=region][tabindex='0']");
    assert.ok(region);
    assert.equal(region.getAttribute("aria-label"), "Lịch sử yêu cầu nạp tiền");
    assert.equal(region.querySelectorAll("th[scope=col]").length, 5);
    assert.equal(list.querySelector(".vpt-pager"), null);
    assert.equal(list.querySelector("[data-decision]"), null);
});

test("empty date filter clears stale rows and paging, without any write", async t => {
    const { doc, window, list, calls } = await openScreen(t, 21);
    doc.querySelector("#trans-from-date").value = "2026-12-24";
    doc.querySelector("#transaction-filters").dispatchEvent(new window.Event("submit", { cancelable: true }));
    assert.equal(list.textContent, "Chưa có yêu cầu nạp tiền.");
    assert.equal(list.querySelector("table"), null);
    assert.equal(list.querySelector(".vpt-pager"), null);
    assert.equal(calls.length, 1);
});
