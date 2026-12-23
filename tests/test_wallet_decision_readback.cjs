const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const vm = require("node:vm");

const script = readFileSync(join(__dirname, "../food_order_app/public/js/demo_payment.js"), "utf8");
const scope = {};
const start = script.indexOf("    function knownDecision(");
const end = script.indexOf("    function renderWallet(", start);
assert.ok(start > 0 && end > start);
vm.runInNewContext(script.slice(start, end), scope);
test("decision readback only reports a terminal state on exactly the same authorized request", () => {
    for (const state of ["Approved", "Rejected"]) {
        const data = { approve: true, requests: [{ name: "row-a", status: state }] };
        assert.equal(scope.knownDecision(data, "row-a"), state);
        assert.equal(scope.knownDecision(data, "row-b"), null);
        assert.equal(scope.knownDecision({ ...data, approve: false }, "row-a"), null);
    }
    assert.equal(scope.knownDecision({ approve: true, requests: [{ name: "row-a", status: "Pending" }] }, "row-a"), null);
    assert.equal(scope.knownDecision(null, "row-a"), null);
});
