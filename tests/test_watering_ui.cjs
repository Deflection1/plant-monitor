const fs = require("fs"), vm = require("vm"), assert = require("assert");
const elements = new Map(), requests = [];
function get(id) {
    if (!elements.has(id)) elements.set(id, {
        disabled: false, textContent: "", handlers: {}, children: [],
        addEventListener(event, fn) { this.handlers[event] = fn; },
        replaceChildren() { this.children = []; },
        appendChild(child) { this.children.push(child); }
    });
    return elements.get(id);
}
const window = {};
let reply = {
    output_available: true, automation: {
        paused: true, error: null, message: "Automatik pausiert",
        pots: [{id: 1, reason: "Test", used_today_ml: 50, fault: null},
               {id: 2, reason: "Fehler", used_today_ml: 100, fault: "Fehler"}]
    }
};
const context = {
    document: {hidden: false, getElementById: get, createElement: () => ({textContent: ""})},
    window, AbortController, setTimeout: () => 1, clearTimeout() {},
    fetch: async (path, options) => {
        requests.push({path, options});
        return {ok: true, json: async () => path.endsWith("/history")
            ? {today_ml: [50, 100], last: null,
               days: [{date: "2026-12-01", ml: [50, 100]}]} : reply};
    }
};
vm.runInNewContext(fs.readFileSync(__dirname + "/../static/irrigation-automation.js", "utf8"), context);
(async () => {
    await new Promise(setImmediate);
    assert(get("wateringToday").textContent.includes("Topf 1 50 ml"));
    assert.equal(get("wateringDays").children.length, 1);
    window.renderWateringAutomation(reply);
    assert.equal(get("automationResume").disabled, false);
    assert.equal(get("automationReset1").disabled, true);
    assert.equal(get("automationReset2").disabled, false);
    await get("automationResume").handlers.click();
    assert.equal(JSON.parse(requests.at(-1).options.body).action, "resume");
    await get("automationReset2").handlers.click();
    assert.equal(JSON.parse(requests.at(-1).options.body).pot_id, 2);
    reply.automation.paused = false;
    window.renderWateringAutomation(reply);
    assert.equal(get("automationResume").disabled, true);
    assert.equal(get("automationReset2").disabled, true);
    window.renderWateringAutomation(null);
    assert.equal(get("automationResume").disabled, true);
    assert(get("automationState").textContent.includes("nicht erreichbar"));
    console.log("Watering UI: start/pause/reset state, command payloads and history passed");
})().catch(error => { console.error(error); process.exitCode = 1; });
