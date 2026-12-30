const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const vm = require("node:vm");

const script = readFileSync(join(__dirname, "../food_order_app/public/js/conference.js"), "utf8");
function mount(service = false) {
    const form = new EventTarget();
    const fields = [new EventTarget(), new EventTarget(), new EventTarget()];
    const kind = new EventTarget();
    form.elements = { conference: fields[0], period: fields[1], venue: fields[2] };
    if (!service) form.elements.kind = kind;
    const queue = [];
    const readings = [];
    const context = { window: {}, document: { querySelector: () => null }, setTimeout: cb => queue.push(cb) };
    // Access the private controller only inside this isolated test VM.
    const end = script.lastIndexOf("})();");
    assert.ok(end > 0);
    vm.runInNewContext(script.slice(0, end) + "globalThis.bindFilters = wireReportFilters; " + script.slice(end), context);
    const disabled = () => fields.map(input => Boolean(input.disabled));
    context.bindFilters(form, () => readings.push(disabled()));
    return { form, kind, disabled, readings, queue };
}

test("daily report: reset re-enables conference fields before calculating the report", () => {
    const { form, kind, disabled, readings, queue } = mount();
    kind.value = "daily";
    kind.dispatchEvent(new Event("change"));
    assert.deepEqual(disabled(), [true, true, true]);
    form.dispatchEvent(new Event("reset"));
    assert.equal(readings.length, 0);
    kind.value = ""; // Browser now restores the default option (all meal types).
    queue.shift()();
    assert.deepEqual(readings, [[false, false, false]]);
    kind.value = "conference";
    kind.dispatchEvent(new Event("change"));
    assert.deepEqual(disabled(), [false, false, false]);
});

test("service report: reset and submit work without a meal-type selector", () => {
    const { form, readings, queue } = mount(true);
    form.dispatchEvent(new Event("reset"));
    queue.shift()();
    const submit = new Event("submit", { cancelable: true });
    form.dispatchEvent(submit);
    assert.equal(submit.defaultPrevented, true);
    assert.deepEqual(readings, [[false, false, false], [false, false, false]]);
});

test("conference detail omits absent role-only nodes but preserves meaningful empty values and counts", () => {
    const context = { window: {}, document: { querySelector: () => null } };
    const end = script.lastIndexOf("})();");
    vm.runInNewContext(script.slice(0, end) + "globalThis.renderSections = replaceConferenceSections;" + script.slice(end), context);
    const received = [];
    const root = { replaceChildren: (...children) => received.push(...children) };
    const title = {};
    context.renderSections(root, title, null, 0, undefined, "Chờ phục vụ");
    assert.deepEqual(received, [title, 0, "Chờ phục vụ"]);
});
