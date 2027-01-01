/* Dependency-free logic test for the exact embedded HTML filter script.
   Usage: node tests/test_report_ui.cjs demo/review/index.html
   This is a DOM-model unit test, not a rendered-browser screenshot test. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(process.argv[2] || 'demo/review/index.html', 'utf8');
const match = source.match(/<script>([\s\S]*?)<\/script>/);
assert(match, 'report script exists');
function elem({value = '', checked = false, dataset = {}, textContent = '', children = []} = {}) {
    const listeners = {};
    let hidden = false;
    return {
        value, checked, dataset, textContent,
        classList: {toggle(name, on) { assert.equal(name, 'hidden'); hidden = Boolean(on); }},
        querySelectorAll(selector) { assert.equal(selector, '[data-alternate]'); return children; },
        addEventListener(name, fn) { listeners[name] = fn; },
        emit(name = 'input') { listeners[name](); },
        get hidden() { return hidden; }
    };
}
const els = {
    search: elem(), flagged: elem(), selected: elem(), nshown: elem()
};
const a = elem({dataset:{alternate:'0'}}), b = elem({dataset:{alternate:'1'}});
const shots = [
    elem({dataset:{flags:'1'}, textContent:'Shot Red hallway alt take', children:[a,b]}),
    elem({dataset:{flags:'0'}, textContent:'Shot green room no flags', children:[elem({dataset:{alternate:'0'}})]})
];
const doc = {getElementById(id) { return els[id]; }, querySelectorAll(selector) { assert.equal(selector, '.shot'); return shots; }};
vm.runInNewContext(match[1], {document:doc});
assert.equal(els.nshown.textContent, '2 shots shown');
els.flagged.checked = true; els.flagged.emit();
assert.equal(shots[1].hidden, true);
assert.equal(els.nshown.textContent, '1 shots shown');
els.flagged.checked = false; els.flagged.emit();
els.search.value = 'GREEN ROOM'; els.search.emit();
assert.equal(shots[0].hidden, true);
assert.equal(shots[1].hidden, false);
els.search.value = ''; els.search.emit();
els.selected.checked = true; els.selected.emit();
assert.equal(a.hidden, false);
assert.equal(b.hidden, true);
els.selected.checked = false; els.selected.emit();
assert.equal(b.hidden, false);
assert.equal(els.nshown.textContent, '2 shots shown');
console.log('PASS: report search, flagged-shot toggle, selected-take toggle and reset/count (four UI logic scenarios).');
