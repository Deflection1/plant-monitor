const fs = require('fs'), vm = require('vm'), assert = require('assert');
const window = {};
vm.runInNewContext(fs.readFileSync(__dirname + '/../static/history-chart.js', 'utf8'), {window});
const history = window.plantHistory;
const points = [
    {humidity: 60, humidity_min: 50, humidity_max: 70},
    {humidity: null, humidity_min: null, humidity_max: null},
    {humidity: 0, humidity_min: 0, humidity_max: 0}
];
const config = {points, key: 'humidity', series: 'humidityChart', color: '#7bd4f5', label: 'Feuchte'};
const trend = history.datasets({...config, trend: true});
assert.equal(trend.length, 3);
assert.deepEqual(Array.from(trend[0].data), [60, null, 0]);
assert.deepEqual(Array.from(trend[1].data), [50, null, 0]);
assert.deepEqual(Array.from(trend[2].data), [70, null, 0]);
assert.equal(trend[2].fill.target, 1);
assert.equal(trend[0].spanGaps, false);
assert.equal(trend[2].spanGaps, false);
assert(trend[2].order > trend[0].order);
assert.equal(trend[2].borderWidth, 0);
assert.equal(trend[2].backgroundColor, '#7bd4f518');
assert.deepEqual(Array.from(history.tooltip({dataset: trend[0], dataIndex: 0, parsed: {y: 60}}, '%')),
    ['Mittel: 60 %', 'Min: 50 · Max: 70 %']);
assert.deepEqual(Array.from(history.tooltip({dataset: trend[0], dataIndex: 2, parsed: {y: 0}}, '%')),
    ['Mittel: 0 %', 'Min: 0 · Max: 0 %']);
const detail = history.datasets(config);
assert.equal(detail.length, 1);
assert.equal(detail[0].historyAggregate, false);
assert.equal(history.datasets({...config, points: [{humidity: 60}], trend: true}).length, 1);
assert.equal(history.description('trend', 600), '10-Minuten-Mittel · Band: Minimum–Maximum');
console.log('PASS: trend means, extrema, transparent bands, missing values, zero and detail view');
