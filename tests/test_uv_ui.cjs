const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const path = require('path');
const elements = new Map();
const handlers = {};
const document = {
    getElementById(id) {
        if (!elements.has(id)) elements.set(id, {textContent: '', setAttribute() {}});
        return elements.get(id);
    },
    querySelectorAll() { return []; }
};
const window = {
    addEventListener(name, callback) { handlers[name] = callback; },
    dispatchEvent() {}
};
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../static/overview.js'), 'utf8'), {
    document, window, location: {hash: ''}, requestAnimationFrame: callback => callback(),
    Event: class Event {}, Date
});
const ppfd = () => document.getElementById('ovPpfd').textContent;
handlers['plant:current']({detail: {lux: 0, ppfd_center: 0}});
assert.strictEqual(ppfd(), '0');
assert.strictEqual(document.getElementById('ovLux').textContent, '0');
handlers['plant:current']({detail: {lux: 4073, ppfd_center: 363.14, uv_mw_cm2: 0.325433}});
assert.strictEqual(ppfd(), (363.14).toLocaleString('de-CH', {maximumFractionDigits: 1}));
assert.strictEqual(document.getElementById('ovLux').textContent, (4073).toLocaleString('de-CH', {maximumFractionDigits: 1}));
for (const value of [null, undefined, NaN, Infinity]) {
    handlers['plant:current']({detail: {ppfd_center: value}});
    assert.strictEqual(ppfd(), '—');
}
handlers['plant:current']({detail: {ppfd_center: 250, uv_saturated: true}});
assert.strictEqual(ppfd(), '250');
handlers['plant:offline']();
assert.strictEqual(ppfd(), '—');
assert.strictEqual(document.getElementById('ovLux').textContent, '—');
console.log('Light overview: Lux retained, estimated center PPFD, zero, missing and offline passed');
