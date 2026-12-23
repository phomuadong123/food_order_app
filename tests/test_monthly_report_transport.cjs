// Offline contract test: load the same asset the monthly report serves.
// Mock only the document fields and transport; no site, cookie or account is used.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../food_order_app/public/js/lunch_extension_statistics.js"), "utf8");

function mount(transport, token, haveFrappe = true, queueReady = false) {
    const field = () => ({
        value: "", appendChild() {}, addEventListener() {},
        closest: () => ({ parentElement: { prepend() {} } }),
    });
    let request;
    let count = 0, queued;
    const capture = options => { request = options; count++; };
    const document = {
        readyState: "complete", cookie: "lunch_vote_csrf=vote%20proof",
        createElement: field, getElementById: field,
    };
    const env = { document, URLSearchParams };
    env.window = env;
    if (haveFrappe) env.frappe = { csrf_token: token, ready: callback => { if (queueReady) queued = callback; else callback(); } };
    if (transport === "jquery") {
        env.$ = { ajax(options) {
            capture({ url: options.url, ...options });
            return { done(callback) { callback({message: {success: false}}); return this; }, fail() {} };
        } };
    } else {
        env.fetch = async (url, options) => {
            capture({ url, ...options });
            return { ok: true, json: async () => ({message: {success: false}}) };
        };
    }
    vm.runInNewContext(source, env);
    assert.ok(request, "the monthly report must send its initial POST");
    if (queued) queued();
    assert.equal(count, 1, "report must not issue two initial POSTs");
    return request;
}

for (const transport of ["jquery", "fetch"]) {
    for (const [label, input, hasNative] of [
        ["signed-in", "  native-proof  ", true],
        ["guest sentinel", "None", false], ["no token", undefined, false],
    ]) {
        test(`${transport} / ${label}`, async () => {
            const request = await mount(transport, input);
            assert.equal(request.type || request.method, "POST");
            assert.equal(request.url, "/api/method/food_order_app.lunch_extensions.statistics.admin_get_monthly_statistics");
            assert.equal(request.headers["X-Lunch-Vote-CSRF"], "vote proof");
            assert.equal(request.headers["X-Frappe-CSRF-Token"], hasNative ? "native-proof" : undefined);
            if (transport === "fetch") {
                assert.equal(request.credentials, "same-origin");
                assert.equal(request.body.get("adjustment_page_size"), "20");
            }
        });
    }
}
test("late asset load without framework ready callback still requests the report", async () => {
    const request = await mount("fetch", undefined, false);
    assert.equal(request.method, "POST");
    assert.equal(request.headers["X-Frappe-CSRF-Token"], undefined);
});

test("already-drained Frappe queue and subsequent callback start the report exactly once", async () => {
    await mount("fetch", "native-proof", true, true);
});
