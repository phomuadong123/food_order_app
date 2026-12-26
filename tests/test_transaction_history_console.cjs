/* Execute exact Vote functions in a synthetic DOM mock; no live requests. */
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const vm = require("node:vm");
const source = readFileSync(join(__dirname, "../food_order_app/www/vote.html"), "utf8");

function fixture({ presentation = false, fail = false, empty = false } = {}) {
    const start = source.indexOf("        async function refreshWalletBalance()");
    const end = source.indexOf("        function escapeHtml(", start);
    const historyStart = source.indexOf("        async function loadMyTransactionHistoryContent()");
    const historyEnd = source.indexOf("        function renderMyHistoryPagination(", historyStart);
    assert.ok(start >= 0 && end > start && historyStart > end && historyEnd > historyStart);
    const context = {
        isPresentation: presentation, session: "synthetic-meal", hasVoteIdentity: true,
        myHistoryPage: 1, myHistoryPageSize: 10, myHistoryFromDate: "", myHistoryToDate: "",
        scopedVoteCall: async () => {
            if (fail) throw new Error("PRIVATE_SQL_AND_NETWORK_SENTINEL");
            const rows = empty ? [] : [{ user_zalo_name: "Private Zalo name", user_real_name: "Private person",
                transaction_type_vn: "Nạp tiền", registration_time: "24/12/2026",
                menu_item_name: "Private meal", display_description: "Private description", amount: 12000 }];
            return { message: { success: true, data: rows, total: rows.length, page: 1, page_size: 10,
                                wallet_balance: 132000 } };
        },
        document: { getElementById(id) { return elements[id]; } },
        console: { log(...a) { logs.push(a); }, error(...a) { logs.push(a); } },
        renderWalletBalance(value) { balances.push(value); },
        renderMyHistoryPagination(...a) { pagination.push(a); },
        escapeHtml: s => String(s), formatDateTime: s => s, formatCurrency: String,
        // Presentation-only label patch may call this helper; logging test does not change the label.
        formatVoteHistoryDescription: s => s,
    };
    const elements = {
        "my-history-content": { innerHTML: "" }, "my-history-pagination": { innerHTML: "" },
        "my-history-from-date": { value: "" }, "my-history-to-date": { value: "" },
    };
    const logs = [], balances = [], pagination = [];
    vm.runInNewContext(source.slice(start, end) + source.slice(historyStart, historyEnd), context);
    return { context, elements, logs, balances, pagination };
}

for (const presentation of [false, true]) {
    test("transaction history and balance render without console payload, presentation=" + presentation, async () => {
        const f = fixture({ presentation });
        await f.context.refreshWalletBalance();
        await f.context.loadMyTransactionHistoryContent();
        assert.deepEqual(f.logs, []);
        assert.deepEqual(f.balances, [132000, 132000]);
        assert.match(f.elements["my-history-content"].innerHTML, /Private person/);
        assert.match(f.elements["my-history-content"].innerHTML, /12000 VND/);
        assert.deepEqual(f.pagination, [[1, 1, 10]]);
    });
    test("rejected transaction requests never log thrown payload, presentation=" + presentation, async () => {
        const f = fixture({ presentation, fail: true });
        await f.context.refreshWalletBalance();
        await f.context.loadMyTransactionHistoryContent();
        assert.doesNotMatch(JSON.stringify(f.logs), /PRIVATE_SQL_AND_NETWORK_SENTINEL/);
        assert.deepEqual(f.logs, presentation ? [] : [
            ["refreshWalletBalance request failed"], ["loadMyTransactionHistoryContent request failed"]
        ]);
        assert.match(f.elements["my-history-content"].innerHTML, /Không tải được lịch sử giao dịch/);
        assert.deepEqual(f.balances, []);
    });
}
test("empty transaction history remains normal", async () => {
    const f = fixture({ empty: true });
    await f.context.loadMyTransactionHistoryContent();
    assert.match(f.elements["my-history-content"].innerHTML, /Chưa có giao dịch nào/);
    assert.deepEqual(f.balances, [132000]);
    assert.deepEqual(f.pagination, [[0, 1, 10]]);
    assert.deepEqual(f.logs, []);
});
