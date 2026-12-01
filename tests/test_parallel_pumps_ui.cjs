const fs = require("fs"), vm = require("vm"), assert = require("assert");
const elements = new Map();
const get = id => {
    if (!elements.has(id)) elements.set(id, {
        dataset: {}, disabled: false, textContent: "", handlers: {},
        addEventListener(event, fn) { this.handlers[event] = fn; }
    });
    return elements.get(id);
};
const buttons = [1, 2].map(id => {
    const button = get("test" + id);
    button.dataset.pumpTest = String(id);
    return button;
});
const status = {
    hardware_connected: true, output_available: true, test_requires_tank: false,
    active_pump: 1, active_pumps: [1],
    pumps: [{id: 1, state: "running", output_available: true},
            {id: 2, state: "idle", output_available: true}]
};
const window = {};
const calls = [];
vm.runInNewContext(fs.readFileSync(__dirname + "/../static/pump-icons.js", "utf8"), {
    window, document: {hidden: false, getElementById: get,
        querySelectorAll: s => s === "[data-pump-test]" ? buttons : []},
    AbortController, setTimeout: () => 1, clearTimeout() {},
    fetch: async (path, options) => {
        calls.push({path, options});
        return {ok: true, json: async () => status};
    }
});
(async () => {
    await new Promise(setImmediate);
    assert.equal(buttons[0].disabled, true);
    assert.equal(buttons[1].disabled, false, "Second pump must remain startable");
    buttons[1].handlers.click();
    await new Promise(setImmediate);
    const request = calls.find(c => c.options?.method === "POST");
    assert.equal(JSON.parse(request.options.body).pump_id, 2);
    status.pumps[1].state = "running";
    status.active_pumps = [1, 2];
    window.renderPumpStatus(status);
    assert(buttons.every(b => b.disabled));
    assert.equal(get("pumpSymbol1").dataset.running, "true");
    assert.equal(get("pumpSymbol2").dataset.running, "true");
    status.pumps[0].state = "idle";
    status.active_pumps = [2];
    window.renderPumpStatus(status);
    assert.equal(buttons[0].disabled, false);
    assert.equal(buttons[1].disabled, true);
    get("pumpStop").handlers.click();
    await new Promise(setImmediate);
    assert(calls.some(c => c.path === "/api/irrigation/stop" && c.options?.method === "POST"));
    console.log("Parallel pump UI: independent test buttons, both symbols and common stop passed");
})().catch(error => { console.error(error); process.exitCode = 1; });
