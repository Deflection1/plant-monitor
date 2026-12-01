const fs = require("fs"), vm = require("vm"), assert = require("assert");
const events = {}, elements = new Map();
for (const id of ["wateringHistoryChart", "wateringHistoryChartNote"]) elements.set(id, {id, textContent: ""});
let chart;
class Chart {
    constructor(canvas, config) {
        Object.assign(this, config);
        this.updates = 0;
        chart = this;
    }
    update() { this.updates++; }
}
vm.runInNewContext(fs.readFileSync(__dirname + "/../static/watering-chart.js", "utf8"), {
    document: {getElementById: id => elements.get(id)},
    window: {addEventListener: (name, fn) => events[name] = fn,
        plantTheme: {palette: () => ({tick: "#aaa", water: ["#123", "#456"], barRadius: 3})}},
    Chart, chartOptions: () => ({plugins: {legend: {}, tooltip: {callbacks: {}}}, scales: {x: {ticks: {}}, y: {}}}),
    formatTime: t => String(t)
});
const detail = {points: [{timestamp: 100}, {timestamp: 900}],
    watering: {start: 0, end: 1000, bucket_seconds: 60, total_ml: [75, 50],
        points: [{timestamp: 300, ml_1: 75, ml_2: 0}, {timestamp: 600, ml_1: 0, ml_2: 50}]}};
events["plant:history"]({detail});
assert.equal(chart.type, "bar");
assert.equal(chart.data.datasets.length, 2);
assert.deepEqual(JSON.parse(JSON.stringify(chart.data.datasets[0].data)), [{x: 300000, y: 75}, {x: 600000, y: 0}]);
assert.equal(chart.options.scales.x.min, 100000);
assert.equal(chart.options.scales.x.max, 900000);
assert.equal(chart.options.scales.y.beginAtZero, true);
assert(elements.get("wateringHistoryChartNote").textContent.includes("75 ml"));
assert.equal(chart.options.plugins.tooltip.callbacks.label({dataset: {label: "Topf 2"}, parsed: {y: 50}}), "Topf 2: 50 ml");
events["plant:history-loading"]();
assert.equal(chart.data.datasets[0].data.length, 0);
events["plant:history"]({detail: {points: [], watering: {start: 0, end: 1000,
    bucket_seconds: 60, total_ml: [0, 0], points: []}}});
assert(elements.get("wateringHistoryChartNote").textContent.includes("Keine protokollierten"));
assert.equal(chart.options.scales.x.max, 1000000);
events["plant:history"]({detail: {points: []}});
assert(elements.get("wateringHistoryChartNote").textContent.includes("nicht verfügbar"));
events["plant:history-error"]();
assert(elements.get("wateringHistoryChartNote").textContent.includes("nicht aktualisiert"));
console.log("Watering chart: separate amounts, shared time bounds, units, loading and empty/error states passed");
