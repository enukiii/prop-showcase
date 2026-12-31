const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const template = fs.readFileSync(path.join(__dirname, '..', '_templates', 'property_detail.html'), 'utf8');
const start = template.indexOf("(() => {\n    const gallery = document.querySelector('[data-gallery]');");
const end = template.indexOf('\n})();', start);
assert.ok(start >= 0 && end > start);
const source = template.slice(start, end + '\n})();'.length);

function galleryWithSlides(count, width) {
    const listeners = {};
    const control = () => ({
        style: {setProperty(name, value) { this[name] = value; }},
        addEventListener(name, callback) { this[name] = callback; },
    });
    const slides = Array.from({length: count}, (_, index) => ({
        active: index === 0,
        classList: {toggle(name, active) { slides[index].active = active; }},
    }));
    const prev = control();
    const next = control();
    const countElement = control();
    const current = {textContent: '01'};
    const gallery = {
        querySelectorAll: () => slides,
        querySelector: selector => ({
            '.gallery-current': current, '.gallery-prev': prev,
            '.gallery-next': next, '.gallery-count': countElement,
        })[selector],
        addEventListener(name, callback) { listeners[name] = callback; },
    };
    vm.runInNewContext(source, {
        document: {querySelector: () => gallery},
        window: {innerWidth: width},
    });
    return {slides, prev, next, countElement, current};
}

for (const width of [375, 1200]) {
    test(`gallery navigation works at viewport width ${width}`, () => {
        const gallery = galleryWithSlides(3, width);
        assert.equal(gallery.next.style.display, 'flex');
        assert.equal(gallery.countElement.style.display, 'block');
        gallery.next.click();
        assert.deepEqual(gallery.slides.map(slide => slide.active), [false, true, false]);
        assert.equal(gallery.current.textContent, '02');
        gallery.prev.click();
        assert.deepEqual(gallery.slides.map(slide => slide.active), [true, false, false]);
    });
}

test('single-photo gallery does not show navigation', () => {
    const gallery = galleryWithSlides(1, 1200);
    assert.equal(gallery.prev.style.display, 'none');
    assert.equal(gallery.next.style.display, 'none');
    assert.equal(gallery.countElement.style.display, 'none');
});
