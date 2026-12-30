/* Opt-in jsdom component tests, no real requests, users, payment or site.
 * NODE_PATH=<jsdom install> node --test tests/test_public_business_labels.cjs
 */
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { JSDOM } = require("jsdom");
const source = relative => fs.readFileSync(path.join(__dirname, "../food_order_app", relative), "utf8");
const voteTemplate = source("www/vote.html");
// Execute the exact template helper script, which precedes the Jinja-controlled ready callback.
const voteHelpers = voteTemplate.slice(voteTemplate.indexOf("// Keep technical error payloads"),
    voteTemplate.indexOf("    frappe.ready"));
assert.ok(voteHelpers.includes("function formatVoteHistoryDescription"));

test("Vote failure displays only business wording, even for a technical upstream error", t => {
    const dom = new JSDOM("<main><div id='menu'>Loading...</div></main>", { runScripts: "outside-only" });
    t.after(() => dom.window.close());
    let modal;
    dom.window.frappe = { msgprint(value) { modal = value; } };
    dom.window.eval(voteHelpers);
    const technicalError = "Traceback: /private/technical-path SQL identifier 12345";
    // Exercise the production display handler; upstream errors are not accepted as arguments.
    dom.window.showVoteMenuFailure(new Error(technicalError));
    assert.equal(dom.window.document.querySelector("#menu").textContent,
        "Không tải được thực đơn. Vui lòng tải lại trang để thử lại.");
    assert.equal(modal.title, "Không tải được thực đơn");
    assert.equal(modal.message, "Vui lòng tải lại trang để thử lại.");
    assert.equal(modal.indicator, "red");
    assert.ok(!JSON.stringify(modal).includes(technicalError));
    const template = source("www/vote.html");
    assert.match(template, /catch \(error\) \{\s*if \(!isPresentation\) console\.error\("loadMenu request failed"\);\s*showVoteMenuFailure\(\);/);
    assert.ok(!template.includes("Menu Error"));
});

test("Vote history suppresses technical audit/ledger IDs but keeps the payment reference and unrelated descriptions", t => {
    const dom = new JSDOM("", { runScripts: "outside-only" });
    t.after(() => dom.window.close());
    dom.window.eval(voteHelpers);
    const describe = dom.window.formatVoteHistoryDescription;
    assert.equal(describe("Hoàn tác thao tác audit-x · giao dịch gốc tx-y"),
        "Đã hoàn tác một điều chỉnh theo quyết định quản trị.");
    assert.equal(describe("Điều chỉnh bổ sung qua yêu cầu request-x"),
        "Điều chỉnh bổ sung theo yêu cầu đã duyệt.");
    assert.equal(describe("Hoàn tiền điều chỉnh qua yêu cầu request-x order-y"),
        "Hoàn tiền sau khi điều chỉnh yêu cầu.");
    assert.equal(describe("Nạp tiền được duyệt bởi Người xử lý - Payment Request: REQ-123"),
        "Nạp tiền được duyệt bởi Người xử lý - Mã yêu cầu: REQ-123");
    assert.equal(describe("Nội dung giao dịch hợp lệ"), "Nội dung giao dịch hợp lệ");
    assert.equal(describe("Hoàn tác thao tác theo ghi chú nghiệp vụ của nhân viên"),
        "Hoàn tác thao tác theo ghi chú nghiệp vụ của nhân viên");
    assert.equal(describe(""), "-");
    // Presentation only: no replacement of original data in the DB or API. Keep escaping when rendering HTML.
    assert.ok(source("www/vote.html").includes("escapeHtml(formatVoteHistoryDescription(row.display_description))"));
});

for (const verified of [0, 1]) {
    test("Payment legacy=" + (1 - verified) + " table hides internal user ID, preserves exact business decision reference", t => {
        const html = source("www/payment.html");
        const dom = new JSDOM(html, { url: "https://wallet-fixture.invalid/payment", runScripts: "outside-only" });
        t.after(() => dom.window.close());
        const w = dom.window, d = w.document, calls = [], notices = [];
        d.querySelector("#food-order-payment-script").dataset.verified = String(verified);
        w.frappe = {
            ready() {}, utils: { escape_html(s) { const n = d.createElement("div"); n.textContent = String(s); return n.innerHTML; } },
            datetime: { str_to_user() { return "24/12/2026"; } },
            msgprint(s) { notices.push(s); },
        };
        w.foodOrderWebsiteCall = (opts, scope) => calls.push({ opts, scope });
        w.eval(source("www/js/payment.js"));
        const rows = [
            { name: "REQ-001", user: "internal-user-a", full_name: "Nickname A", display_name: "Người A", name_source: "real", amount: 12000, notes: "", status: "Pending" },
            { name: "REQ-002", user: "internal-user-b", full_name: "Nickname B", display_name: "Người B", name_source: "real", amount: 15000, notes: "", status: "Pending" },
        ];
        w.renderTable(rows, { roles: "Admin" });
        const table = d.querySelector("#payment-request-list");
        assert.ok(!table.textContent.includes("ID Người dùng"));
        assert.ok(!table.textContent.includes("internal-user-"));
        assert.equal(table.querySelectorAll("[data-payment-row]").length, 2);
        table.querySelectorAll("[data-payment-row]")[1].click();
        assert.equal(d.querySelector("#m-id").innerText, "REQ-002");
        assert.equal(d.querySelector("#m-user").innerText, "Người B");
        assert.match(d.querySelector("#m-id").parentElement.textContent, /Mã yêu cầu:/);
        assert.match(d.querySelector("#m-user").parentElement.textContent, /Người nạp tiền:/);
        assert.equal(d.querySelector("#pure-price").value, "15000");
        // Do not contact an external endpoint; capture the exact request that would be sent.
        w.submitApproval("Approved", "Lý do tổng hợp");
        assert.equal(calls.length, 1);
        const { opts, scope } = calls[0];
        assert.equal(scope, "payment");
        assert.equal(opts.method, "food_order_app.payment.approve_payment_request");
        assert.equal(opts.args.payment_request_id, "REQ-002");
        assert.equal(opts.args.action, "Approved");
        assert.equal(opts.args.price, "15000");
        assert.equal(opts.args.notes, "Lý do tổng hợp");
        opts.callback({ message: { success: false, message: "Yêu cầu này đã được xử lý." } });
        assert.equal(notices.at(-1), "Yêu cầu này đã được xử lý.");
        opts.callback({ message: { success: false, message: "Traceback: raw SQL failure /path/private" } });
        assert.equal(notices.at(-1), "Không thể xử lý yêu cầu nạp tiền. Vui lòng kiểm tra lại danh sách yêu cầu.");
        opts.error("sensitive transport error");
        assert.equal(notices.at(-1), "Chưa xác nhận được kết quả. Vui lòng kiểm tra lại danh sách yêu cầu trước khi thử lại.");
        w.renderTable(rows, { roles: "User" });
        assert.equal(table.querySelectorAll("[data-payment-row]").length, 0);
        assert.ok(!table.textContent.includes("internal-user-"));
    });
}
