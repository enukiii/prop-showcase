const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '..', 'static', 'listing-manager-preview.js'), 'utf8');
const start = source.indexOf('    async function prepareImage(file) {');
const end = source.indexOf('    async function saveListing()', start);
assert.ok(start !== -1 && end !== -1, 'Image preparation function must exist');

function prepareWith({imageLoads, width = 100, height = 100, bitmap} = {}) {
    const message = {textContent: ''};
    const revoked = [];
    class TestImage {
        constructor() { this.width = width; this.height = height; }
        set src(value) { queueMicrotask(() => imageLoads ? this.onload() : this.onerror()); }
    }
    const context = {
        createImageBitmap: bitmap || (async () => { throw new Error('decode failed'); }),
        Image: TestImage,
        URL: {createObjectURL: () => 'blob:test', revokeObjectURL: value => revoked.push(value)},
        console: {warn() {}},
        $: () => message,
        document: {createElement: () => ({
            getContext: () => ({fillRect() {}, drawImage() {}}),
            toBlob: callback => callback(new Blob(['resized'], {type: 'image/jpeg'})),
        })},
        File,
    };
    const prepare = vm.runInNewContext(`(${source.slice(start, end).trim()})`, context);
    return {prepare, message, revoked};
}

test('uses the browser image decoder if bitmap decoding fails', async () => {
    const {prepare, revoked} = prepareWith({imageLoads: true});
    const file = new File(['image'], 'home.png', {type: 'image/png'});
    assert.equal(await prepare(file), file);
    assert.deepEqual(revoked, ['blob:test']);
});

test('resizes a large image decoded by the fallback', async () => {
    const {prepare} = prepareWith({imageLoads: true, width: 4800, height: 3600});
    const file = new File(['x'.repeat(100)], 'home.png', {type: 'image/png'});
    const result = await prepare(file);
    assert.equal(result.name, 'home.jpg');
    assert.equal(result.type, 'image/jpeg');
    assert.ok(result.size < file.size);
});

test('uploads a supported original if both browser decoders fail', async () => {
    const {prepare, message, revoked} = prepareWith({imageLoads: false});
    const file = new File(['image'], 'home.jpg', {type: 'image/jpeg'});
    assert.equal(await prepare(file), file);
    assert.match(message.textContent, /uploading the original/);
    assert.deepEqual(revoked, ['blob:test']);
});

test('reports the filename for unsupported or oversized undecodable images', async () => {
    const {prepare} = prepareWith({imageLoads: false});
    const unsupported = new File(['image'], 'home.heic', {type: 'image/heic'});
    const oversized = new File([new Uint8Array(10 * 1024 * 1024 + 1)], 'large.jpg', {type: 'image/jpeg'});
    await assert.rejects(prepare(unsupported), /home\.heic/);
    await assert.rejects(prepare(oversized), /large\.jpg/);
});
