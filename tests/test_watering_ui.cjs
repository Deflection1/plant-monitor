const fs = require("fs"), vm = require("vm"), assert = require("assert");
const elements = new Map(), requests = [], events = {}, timers = [];
function element() {
    return {dataset: {}, disabled: false, hidden: false, textContent: "", handlers: {}, children: [],
        addEventListener(event, fn) { this.handlers[event] = fn; },
        replaceChildren() { this.children = []; },
        appendChild(child) { this.children.push(child); },
        scrollIntoView() { this.scrolled = true; }};
}
function get(id) {
    if (!elements.has(id)) elements.set(id, element());
    return elements.get(id);
}
const window = {addEventListener(name, fn) { events[name] = fn; }};
const config = {pumps: [1, 2].map(id => ({id, name: "Topf " + id, enabled: true,
    threshold_percent: 35, dose_ml: 50, pause_minutes: 30, daily_limit_ml: 200}))};
let history = {today_ml: [50, 100], last: null, days: [{date: "2026-12-01", ml: [50, 100]}]};
let reply = {
    output_available: true, pumps: [{id: 1, state: "idle"}, {id: 2, state: "idle"}],
    automation: {
        paused: true, error: null, message: "Automatik pausiert",
        pots: [{id: 1, reason: "Test", used_today_ml: 50, moisture_percent: 42, fault: null},
               {id: 2, reason: "Fehler", used_today_ml: 100, moisture_percent: 25, fault: "Fehler"}]
    }
};
let failure = null;
vm.runInNewContext(fs.readFileSync(__dirname + "/../static/irrigation-automation.js", "utf8"), {
    document: {hidden: false, getElementById: get, createElement: element},
    window, AbortController, setTimeout(fn, ms) { if (ms === 15000) timers.push(fn); return 1; },
    clearTimeout() {},
    fetch: async (path, options) => {
        requests.push({path, options});
        return {ok: !failure, json: async () => failure ? {detail: failure} :
            path.endsWith("/history") ? history : path.endsWith("/config") ? config : reply};
    }
});
(async () => {
    await new Promise(setImmediate);
    assert.equal(get("wateringToday1").textContent, "50");
    assert.equal(get("wateringDays").children.length, 1);
    assert.equal(get("wateringDays").children[0].children.length, 3);
    window.renderWateringAutomation(reply);
    assert.equal(get("automationResume").disabled, false);
    assert.equal(get("automationPause").hidden, true);
    assert.equal(get("automationReset1").hidden, true);
    assert.equal(get("automationReset2").hidden, false);
    assert.equal(get("automationBudget1").textContent, "50 / 200 ml");
    assert.equal(get("automationMoisture1").textContent, "42");
    await get("automationResume").handlers.click();
    assert.equal(JSON.parse(requests.at(-1).options.body).action, "resume");
    await get("automationReset2").handlers.click();
    assert.equal(JSON.parse(requests.at(-1).options.body).pot_id, 2);
    reply.automation.paused = false;
    reply.pumps[0] = {id: 1, state: "running", remaining_seconds: 21};
    window.renderWateringAutomation(reply);
    assert.equal(get("automationResume").hidden, true);
    assert.equal(get("automationPause").hidden, false);
    assert.equal(get("automationReset2").disabled, true);
    assert.equal(get("automationCard1").dataset.state, "running");
    assert(get("automationPot1").textContent.includes("21"));
    get("automationSetupButton").handlers.click();
    assert.equal(get("irrigationSetup").open, true);
    assert.equal(get("irrigationSetup").scrolled, true);
    config.pumps[0].name = "Mein Topf";
    events["plant:irrigation-config"]({detail: config});
    assert.equal(get("automationName1").textContent, "Mein Topf");
    history = {today_ml: [0, 0], last: null, days: [{date: "2026-12-01", ml: [0, 0]}]};
    await timers.at(-1)();
    assert.equal(get("wateringHistoryEmpty").hidden, false);
    assert.equal(get("wateringHistoryDetails").hidden, true);
    assert.equal(get("wateringDays").children.length, 0);
    failure = "Zuerst einrichten";
    await get("automationResume").handlers.click();
    assert.equal(get("automationMessage").textContent, failure);
    window.renderWateringAutomation(null);
    assert.equal(get("automationResume").disabled, true);
    assert(get("automationState").textContent.includes("nicht erreichbar"));
    console.log("Watering UI: cards, budgets, contextual actions, setup link, errors and empty/history states passed");
})().catch(error => { console.error(error); process.exitCode = 1; });
