const fs = require('fs'), vm = require('vm'), assert = require('assert');
const elements = new Map(), handlers = {}, timers = new Map(), calls = [];
let nextTimer = 0, captureReply;
function element() {
    return {children: [], hidden: false, open: false, textContent: '', innerHTML: '<svg></svg> Foto aufnehmen',
        append(...nodes) { this.children.push(...nodes); },
        appendChild(node) { this.children.push(node); },
        replaceChildren() { this.children = []; },
        removeAttribute(name) { delete this[name]; },
        addEventListener(name, callback) { (this.events ||= {})[name] = callback; },
        showModal() { this.open = true; }, close() { this.open = false; }, scrollIntoView() {}};
}
const $ = id => { if (!elements.has(id)) elements.set(id, element()); return elements.get(id); };
const photo = {filename: 'plant-20261202-120000.jpg', captured_at: '2026-12-02T12:00:00',
    url: '/api/camera/photos/plant-20261202-120000.jpg', thumbnail_url: '/thumb/new'};
const ok = data => ({ok: true, json: async () => data});
const context = vm.createContext({console: {error() {}},
    document: {getElementById: $, createElement: element, addEventListener() {}},
    window: {addEventListener(name, callback) { handlers[name] = callback; }},
    fetch: async (url, options) => {
        calls.push({url, options});
        if (url === '/api/camera/capture') return captureReply();
        if (url === '/api/camera/status') return ok({available: true, cameras: [{Model: 'imx219'}]});
        if (url.startsWith('/api/camera/photos?')) return ok({count: 1, photos: [photo]});
        if (url === '/api/camera/timelapse') return ok({enabled: false, interval_minutes: 720, photo_count: 1});
        throw Error('Unexpected request: ' + url);
    },
    setTimeout(callback, delay) { timers.set(++nextTimer, {callback, delay}); return nextTimer; },
    clearTimeout(id) { timers.delete(id); }
});
vm.runInContext(fs.readFileSync(__dirname + '/../static/app.js', 'utf8'), context);
(async () => {
    const markup = $('captureButton').innerHTML;
    $('photoHistoryPanel').hidden = false;
    captureReply = () => ok(photo);
    await context.capturePhoto();
    assert.equal($('photoViewer').open, true);
    assert.equal($('photoViewerImage').src, photo.url);
    assert.equal($('photoGrid').children[0].children[0].src, '/thumb/new');
    assert.match($('cameraImage').src, /^\/api\/camera\/stream\?t=/);
    assert.equal($('cameraImage').hidden, false);
    assert.equal($('captureButton').disabled, false);
    assert.equal($('captureButton').innerHTML, markup);

    captureReply = () => ({ok: false, status: 503});
    await context.capturePhoto();
    assert.equal($('cameraMeta').textContent, 'Aufnahme fehlgeschlagen');
    assert.match($('cameraImage').src, /^\/api\/camera\/stream\?t=/);
    assert.equal($('captureButton').disabled, false);
    assert.equal($('captureButton').innerHTML, markup);

    context.setupCamera();
    await context.loadCameraStatus();
    $('cameraImage').events.error();
    $('cameraImage').events.error();
    assert.equal(timers.size, 1);
    assert.equal([...timers.values()][0].delay, 3000);
    const start = calls.filter(c => c.url === '/api/camera/capture').length;
    let resolve;
    captureReply = () => new Promise(r => { resolve = r; });
    const pending = context.capturePhoto();
    assert.equal(timers.size, 0);
    assert.equal($('cameraImage').src, undefined);
    $('cameraImage').events.error();
    assert.equal(timers.size, 0);
    await context.capturePhoto();
    assert.equal(calls.filter(c => c.url === '/api/camera/capture').length, start + 1);
    resolve(ok(photo));
    await pending;
    assert.match($('cameraImage').src, /^\/api\/camera\/stream\?t=/);
    assert.equal($('captureButton').disabled, false);
    console.log('Camera UI: immediate photo, gallery refresh, stream recovery, retry and duplicate capture passed');
})().catch(error => { console.error(error); process.exitCode = 1; });
