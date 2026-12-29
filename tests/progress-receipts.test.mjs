/* SPDX-License-Identifier: AGPL-3.0-only */
// The saved checks in the browser (frontend/src/report/progress.js) and the
// receipts of stored reports (backend/server/report_store.py): a check keeps only a
// well-formed receipt, "forget" deletes the stored reports it names, a new
// check renews the earlier ones, and a progress file is read field by field.
import vm from 'node:vm';
import assert from 'node:assert/strict';
import { runSource } from './run-source.mjs';

// Values made inside the page's own context have its prototypes: compare
// plain copies.
const plain = v => JSON.parse(JSON.stringify(v));
const eq = (a, b) => assert.deepEqual(plain(a), plain(b));

const ID = 'a'.repeat(32);
const TOKEN = 'b'.repeat(43);

function page(){
  const items = new Map();
  const calls = [];
  const context = {
    URL, JSON, Date, Number, Object, Array, Set, Math, String,
    location: { href: 'https://vahinitech.com/analyser/analyser.html' },
    localStorage: {
      getItem: k => (items.has(k) ? items.get(k) : null),
      setItem: (k, v) => { items.set(k, String(v)); },
    },
    fetch: (url, opts) => { calls.push({ url: String(url), opts }); return Promise.resolve({ ok: true }); },
    VahiniI18n: { language: () => 'en', translator: () => key => key },
  };
  context.window = context;
  vm.createContext(context);
  runSource('frontend/src/report/progress.js', context);
  return { P: context.VahiniProgress, calls, items };
}

const results = [{ n: 1, score: 7.2 }, { n: 5, score: 6.1 }, { n: 8, unmeasured: true, score: 0 }];
const sections = [{ id: 'structure', avg100: 70 }, { id: 'other', avg100: 10 }];

{
  const { P } = page();
  P.receiptFor({ id: ID, token: TOKEN, expires: '2027-10-21', name: 'Vahini' });
  const entry = P.entryFrom('Vahini', 68, sections, results, { exercises: { 4: ['strokes.ovals'] } });
  eq(entry.receipt, { id: ID, token: TOKEN, expires: '2027-10-21' });
  eq(entry.factors, [{ n: 1, score: 7.2 }, { n: 5, score: 6.1 }]);
  eq(entry.sections, [{ id: 'structure', avg100: 70 }]);
  assert.ok(P.save(entry));
  assert.equal(P.last('VAHINI').receipt.id, ID);
  // The receipt belongs to one check only.
  assert.equal(P.entryFrom('Vahini', 70, [], results).receipt, undefined);
  console.log('PASS a check keeps its receipt, and only that check');
}

{
  const { P } = page();
  for (const bad of [{ id: 'x', token: TOKEN }, { id: ID, token: 'short' }, null, 'receipt']) {
    P.receiptFor(bad);
    assert.equal(P.entryFrom('Bheema', 50, [], results).receipt, undefined);
  }
  const base = { name: 'Bheema', date: '2026-10-21', overall: 50, factors: [{ n: 1, score: 5 }] };
  assert.equal(P.clean({ ...base, receipt: { id: ID, token: 'nope' } }), null);
  assert.equal(P.clean({ ...base, factors: [{ n: 1, score: 5 }, { n: 1, score: 6 }] }), null);
  assert.equal(P.clean({ ...base, sections: [{ id: 'structure', avg100: 150 }] }), null);
  assert.equal(P.clean({ ...base, practice: { exercises: { 4: ['Not An Id'] } } }), null);
  assert.equal(P.clean({ ...base, date: 'yesterday' }), null);
  eq(P.clean({ ...base, extra: 'dropped' }), base);
  console.log('PASS a malformed receipt or entry is refused, unknown fields dropped');
}

{
  const { P, calls } = page();
  P.save(P.clean({ name: 'Pihu', date: '2026-09-01', overall: 60, factors: [{ n: 1, score: 6 }], receipt: { id: ID, token: TOKEN } }));
  P.save(P.clean({ name: 'Tara', date: '2026-09-02', overall: 61, factors: [{ n: 1, score: 6 }] }));
  P.renew('https://stage.vahinitech.com/report-python');
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, 'https://stage.vahinitech.com/api/v2/reports/renew');
  eq(JSON.parse(calls[0].opts.body), { receipts: [{ id: ID, token: TOKEN }] });
  assert.ok(P.forget('pihu'));
  assert.equal(calls.length, 2);
  assert.equal(calls[1].url, `https://stage.vahinitech.com/api/v2/reports/${ID}`);
  assert.equal(calls[1].opts.method, 'DELETE');
  assert.equal(calls[1].opts.headers['X-Report-Token'], TOKEN);
  assert.equal(P.forName('Pihu').length, 0);
  assert.equal(P.forName('Tara').length, 1);
  console.log('PASS a new check renews stored reports; forget deletes them on the same host');
}

{
  const { P } = page();
  P.save(P.clean({ name: 'Chinnu', date: '2026-09-01', overall: 55, factors: [{ n: 5, score: 5.5 }], receipt: { id: ID, token: TOKEN } }));
  const file = JSON.stringify(P.exportFile('Chinnu'));
  const { P: other } = page();
  const checks = other.readFile(file);
  assert.equal(checks[0].receipt.id, ID);
  assert.equal(other.merge(checks), 1);
  assert.equal(other.merge(checks), 0);
  assert.throws(() => other.readFile('not json'), /pp\.file\.not/);
  assert.throws(() => other.readFile(JSON.stringify({ format: 'vahini-progress', version: 1, checks: [{}] })), /pp\.file\.unreadable/);
  const cmp = other.compare({ factors: [{ n: 5, score: 6 }] }, checks[0]);
  assert.equal(cmp[0].kind, 'up');
  console.log('PASS a progress file carries receipts and merges without repeats');
}

// The same photo checked again is not a new check (#389).
{
  const { P, calls, items } = page();
  const pageOf = (...s) => [1, 5, 7, 8, 18].map((n, i) => ({ n, score: s[i] }));
  const check = (overall, results, day, practice, id) => {
    const history = P.previous('Asha', overall, results);
    P.receiptFor({ id: id.repeat(32), token: TOKEN });
    const entry = P.entryFrom('Asha', overall, [], results, practice);
    entry.date = day; P.save(entry);
    return history;
  };
  const first = pageOf(5, 4, 7, 5, 6), second = pageOf(7.2, 4.4, 7.1, 5.6, 6.3);
  const ex = id => ({ exercises: { 5: [id] }, tips: {} });
  assert.equal(check(60, first, '2026-12-14', ex('size.one'), 'a'), null);
  assert.equal(check(66, second, '2026-12-16', ex('size.two'), 'b').date, '2026-12-14');
  // Again as another role, the same day and a day later: the same comparison
  // and the same last exercises as the first time.
  for (const [day, id] of [['2026-12-16', 'c'], ['2026-12-17', 'd']]) {
    const h = check(66, second.slice().reverse(), day, ex('size.two'), id);
    assert.equal(h.date, '2026-12-14');
    eq(h.practice.exercises, { 5: ['size.one'] });
  }
  eq(P.checks('asha').map(e => e.date), ['2026-12-14', '2026-12-16']);
  // An old photo again is not compared with a page written after it.
  assert.equal(P.previous('Asha', 60, first), null);
  // One score a tenth apart is another page, and so is another writer's.
  assert.equal(P.previous('Asha', 66, pageOf(7.2, 4.4, 7.1, 5.6, 6.4)).date, '2026-12-16');
  assert.equal(P.previous('Ravi', 66, second), null);
  // Every check keeps its receipt, so forgetting deletes every stored report.
  assert.equal(JSON.parse(items.get('vahini_history')).length, 4);
  P.forget('Asha');
  assert.equal(calls.filter(c => c.opts.method === 'DELETE').length, 4);
  // Two scores are too few to call a photo the same.
  const { P: Q } = page();
  for (let i = 0; i < 2; i++) Q.save(Q.entryFrom('', null, [], first.slice(0, 2), null));
  assert.equal(Q.checks('').length, 2);
  console.log('PASS the same photo again is not a new check, and is still forgotten');
}

// Two checks compare only when both kept their facts and the facts agree
// (#368); a check from before the facts were kept is unknown, not equal.
{
  const { P } = page();
  const analysis = (over = {}, more = {}) => ({ catalogVersion: 'a'.repeat(20), results: [], ...more,
    comparability: { ruleset: 'b'.repeat(64), script: 'latin', words: 40, page: 'handwriting', lines: 6, ...over } });
  const five = [1, 5, 7].map(n => ({ n, score: 6 }));
  const entry = (a, scores = five) => P.entryFrom('Asha', 60, [], scores, null, a);
  const first = entry(analysis());
  eq(first.facts, { catalog: 'a'.repeat(20), ruleset: 'b'.repeat(64), script: 'latin', words: 40, page: 'handwriting', source: 'camera' });
  eq(P.comparability(entry(analysis({ words: 31 })), first), { state: 'comparable', reasons: [] });
  for (const [reason, a] of [
    ['rules', analysis({}, { catalogVersion: 'c'.repeat(20) })],
    ['rules', analysis({ ruleset: 'd'.repeat(64) })],
    ['script', analysis({ script: 'telugu' })],
    ['print', analysis({ page: 'handwriting_with_print' })],
    ['length', analysis({ words: 29 })],
    ['source', analysis({}, { results: [{ n: 13, imuMeasured: true }] })],
  ]) eq(P.comparability(entry(a), first), { state: 'incompatible', reasons: [reason] });
  // Nothing is guessed: no facts, or any one missing, is unknown.
  for (const a of [undefined, {}, analysis({ words: null }), analysis({ script: null }), analysis({ ruleset: null }), analysis({}, { catalogVersion: undefined })]) {
    const e = entry(a);
    assert.equal(e.facts, undefined);
    eq(P.comparability(e, first), { state: 'unknown', reasons: [] });
    eq(P.comparability(first, e), { state: 'unknown', reasons: [] });
  }
  // The facts survive saving and the progress file; an old file still loads and stays unknown.
  P.save(first);
  const file = P.exportFile('Asha');
  const { P: other } = page();
  eq(other.readFile(JSON.stringify(file))[0].facts, first.facts);
  delete file.checks[0].facts;
  const old = other.readFile(JSON.stringify(file))[0];
  assert.equal(P.comparability(first, old).state, 'unknown');
  assert.equal(P.clean({ ...first, facts: { ...first.facts, script: 'Not a label' } }), null);
  assert.ok(!('note' in P.clean({ ...first, facts: { ...first.facts, note: 'dropped' } }).facts));
  // What the report reads: compare only a fair pair.
  const higher = [1, 5, 7].map(n => ({ n, score: 7 }));
  assert.equal(P.previous('Asha', 70, higher, analysis()).comparable, true);
  assert.equal(P.previous('Asha', 70, higher, analysis({ script: 'telugu' })).comparable, false);
  assert.equal(P.previous('Asha', 70, higher).comparable, false);
  // The same scores under other rules are a new check, not the same photo.
  assert.equal(P.previous('Asha', 60, five, analysis()), null);
  assert.equal(P.previous('Asha', 60, five, analysis({ ruleset: 'd'.repeat(64) })).comparable, false);
  console.log('PASS only checks made the same way, on like pages, are compared');
}
