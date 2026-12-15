/* Smoke-test the embedded aggregates and controls without a browser dependency. */
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const html = fs.readFileSync(process.argv[2] || path.join(__dirname, 'index.html'), 'utf8');
const scripts = [...html.matchAll(/<script(?: [^>]*)?>([\s\S]*?)<\/script>/g)];
assert.equal(scripts.length, 2);
const data = JSON.parse(scripts[0][1]);
assert.equal(data.snapshots.length, 12);
assert.equal(data.source.events, 1595923);
for (const row of data.snapshots) {
  assert.equal(row.created, row.unlogged + row.evidence + row.reversal + row.delete_mark);
  assert.equal(row.unlogged, Object.values(row.age).reduce((a, b) => a + b, 0));
}
assert.ok(!/user_\d+|vendorID_|companyID_/.test(html));

class Node {
  constructor() { this.children = []; this.events = {}; this.style = {}; this.textContent = ''; }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  addEventListener(ev, handler) { this.events[ev] = handler; }
  setAttribute() {}
}
const ids = Object.fromEntries([...html.matchAll(/ id="([^"]+)"/g)].map(([,id])=>[id,new Node()]));
ids.report.textContent = scripts[0][1];
ids.threshold.value = '60';
let replaced;
vm.runInNewContext(scripts[1][1], {
  document: { getElementById: k => ids[k], createElement: () => new Node() },
  location: { search: '?asof=2018-01-31', href: 'https://example.invalid/?asof=2018-01-31' },
  URL, URLSearchParams, Intl, history: { replaceState: (a, b, u) => { replaced = u.href; } }
});
assert.equal(ids.interactive.hidden, false);
assert.equal(ids.cutoff.value, '2018-01-31');
assert.equal(ids.created.textContent, new Intl.NumberFormat('en').format(data.snapshots[0].created));
ids.cutoff.value = '2018-12-31';
ids.cutoff.events.change();
assert.equal(replaced, 'https://example.invalid/?asof=2018-12-31');
assert.equal(ids.attention.textContent, '2,512');
ids.threshold.value = '90';
ids.threshold.events.change();
assert.equal(ids.attention.textContent, '1,930');
assert.equal(ids.states.children.length, 4);
assert.equal(ids.ages.children.length, 4);
console.log('Backlog dashboard data reconciliation and browser-script handlers passed.');
