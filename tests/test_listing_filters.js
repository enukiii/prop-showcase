const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '..', 'static', 'listing-filters.js'), 'utf8');

function card(name, sold = false) {
    return {
        dataset: {},
        querySelector(selector) {
            if (selector === 'h3') return {textContent: name};
            if (selector === '.sold-stamp') return sold ? {} : null;
            throw new Error(`Unexpected selector: ${selector}`);
        },
        name,
    };
}

test('sorts initial and newly refreshed listings by name, keeping sold last', () => {
    const empty = {};
    let cards = [card('Zebra'), card('amber', true), card('alpha'), card('Zulu', true)];
    const grid = {
        querySelectorAll: () => cards,
        querySelector: () => empty,
        insertBefore(item, before) {
            assert.equal(before, empty);
            cards = cards.filter(current => current !== item);
            cards.push(item);
        },
    };
    const form = {querySelectorAll: () => []};
    const count = {};
    const listeners = {};
    const document = {
        querySelector(selector) {
            return {
                '.listing-page-grid': grid,
                '.listing-filters': form,
                '[data-listing-count]': count,
            }[selector] || null;
        },
        addEventListener(name, callback) { listeners[name] = callback; },
    };

    vm.runInNewContext(source, {document, window: {location: {search: ''}}, URLSearchParams});
    assert.deepEqual(cards.map(item => item.name), ['alpha', 'Zebra', 'amber', 'Zulu']);

    cards = [card('New Road'), card('Aardvark Road'), card('Aardvark Sold', true)];
    listeners['live-listings-updated']();
    assert.deepEqual(cards.map(item => item.name), ['Aardvark Road', 'New Road', 'Aardvark Sold']);
    assert.equal(count.textContent, '3 properties found');
});
