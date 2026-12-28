/* SPDX-License-Identifier: AGPL-3.0-only
   (c) 2026 Vahini Technologies. */
// The same photo checked again (#389), on the real check page with its
// recognition server stubbed: a page from 14 December is saved, then one new
// photo is checked as Parent and again as Teacher. Both reports compare with
// 14 December and print the same exercises, and "Your progress" lists the
// photo once. A photo with other scores counts as a new check.
// SHOT=<prefix> also writes pictures of the second report.
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { createServer } from 'node:net';
import { chromium } from 'playwright';
import { useDesign } from './design-route.mjs';

const freePort = () => new Promise((resolve, reject) => {
  const s = createServer(); s.once('error', reject);
  s.listen(0, '127.0.0.1', () => { const { port } = s.address(); s.close(() => resolve(port)); });
});
const PORT = await freePort();
const BASE = `http://127.0.0.1:${PORT}`;
const version = readdirSync('backend/catalogs').find((f) => f.endsWith('.json')).replace(/\.json$/, '');
const catalog = readFileSync(`backend/catalogs/${version}.json`);
const page1 = { lines: 6, words: 40, characters: 180, script: 'latin', languages: ['en'], printed_lines: 0, page: 'handwriting', reading: 'high', passage_aligned: false, ruleset: 'b'.repeat(64) };
const facts = { catalog: version, ruleset: page1.ruleset, script: 'latin', words: 42, page: 'handwriting', source: 'camera' };
const report = (scores, comparability = page1) => ({ schema_version: '2.1', format: 'compact', catalog_version: version, ok: true, access: { tier: 'free' }, comparability,
  summary: { score: 58 }, factors: Object.entries(scores).map(([n, s]) => ({ n: Number(n), s, st: 'e' })) });
const PHOTO = { 1: 6.9, 5: 4.8, 7: 7.4, 8: 5.6, 18: 6.2 };
let answer = report(PHOTO);
const server = spawn('./node_modules/.bin/http-server', ['.', '-p', String(PORT), '-a', '127.0.0.1', '-c-1', '-s']);

let browser;
try {
  for (let i = 0; i < 50; i++) { try { if ((await fetch(BASE + '/frontend/analyser.html', { method: 'HEAD' })).ok) break; } catch {} await new Promise((r) => setTimeout(r, 100)); }
  browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: process.env.SHOT ? 2 : 1 })).newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await useDesign(page);
  await page.route('**/health', (r) => r.fulfill({ json: { ok: true } }));
  await page.route('**/api/v2/me', (r) => r.fulfill({ json: { access: { tier: 'free' } } }));
  await page.route('**/api/v2/catalog/**', (r) => r.fulfill({ contentType: 'application/json', body: catalog }));
  await page.route('**/api/v2/reports?**', (r) => r.fulfill({ json: answer }));
  await page.route('**/persist/**', (r) => r.fulfill({ json: { ok: true } }));
  await page.addInitScript((kept) => {
    localStorage.setItem('vahini_guide_check', '1'); localStorage.setItem('vahini_guide_report', '1');
    if (!localStorage.getItem('vahini_history')) localStorage.setItem('vahini_history', JSON.stringify([{ name: '', date: '2026-12-14', overall: 52,
      factors: [{ n: 1, score: 5.8 }, { n: 5, score: 4.7 }, { n: 7, score: 6.6 }, { n: 8, score: 5.5 }, { n: 18, score: 5.4 }], facts: kept }]));
  }, facts);
  await page.clock.install({ time: new Date('2026-12-26T10:00:00') });
  await page.goto(BASE + '/frontend/analyser.html', { waitUntil: 'load' });

  const check = async (who) => {
    if (await page.locator('#new-report:visible').count()) await page.click('#new-report');
    await page.setInputFiles('#file-input', 'tests/fixtures/handwriting-sample.jpg');
    for (let i = 0; i < 100 && !(await page.locator('#go-process:enabled').count()); i++) await page.clock.runFor(100);
    await page.check(`input[name="check-who"][value="${who}"]`); await page.click('#go-process');
    for (let i = 0; i < 300 && !(await page.locator('#screen-report.on').count()); i++) await page.clock.runFor(100);
    return page.evaluate(() => ({
      since: [...document.querySelectorAll('#report-host .since-last')].map((e) => e.textContent),
      exercises: [...document.querySelectorAll('#report-host [data-exercise]')].map((e) => e.dataset.exercise),
      intro: document.querySelector('#progress-panel p').textContent,
      list: [...document.querySelectorAll('.pp-list li')].map((e) => e.textContent),
      compare: [...document.querySelectorAll('.pp-compare li')].map((e) => e.dataset.kind),
      fair: document.querySelector('.pp-fair')?.dataset.state, why: document.querySelector('.pp-fair')?.textContent,
      arrows: document.querySelectorAll('#report-host .sn-up').length,
    }));
  };
  const parent = await check('parent');
  const teacher = await check('teacher');
  if (process.env.SHOT) {
    await page.locator('#progress-panel').screenshot({ path: `${process.env.SHOT}-panel.png` });
    console.log(JSON.stringify({ parent, teacher }, null, 1));
  }
  assert.equal(parent.since.length, 1, 'the first check says what looks stronger');
  assert.ok(parent.exercises.length > 0, 'and prints exercises');
  assert.match(parent.intro, /This check is saved/);
  assert.deepEqual(teacher.since, parent.since, 'the same photo compares with the same earlier check');
  assert.deepEqual(teacher.exercises, parent.exercises, 'and prints the same exercises');
  assert.deepEqual(teacher.compare, parent.compare, 'the panel compares as before');
  assert.match(teacher.intro, /You checked this photo before, so it does not count as a new check\./);
  assert.equal(teacher.list.length, 2, 'the photo is listed once');
  assert.match(teacher.list[0], /26 December 2026 \(this check\)/);

  answer = report({ ...PHOTO, 5: 5.4 });
  const next = await check('parent');
  assert.equal(next.list.length, 3, 'another page is a new check');
  assert.match(next.intro, /This check is saved/);
  // Two like pages are described, never called progress (#369).
  assert.equal(parent.fair, 'comparable');
  assert.ok(parent.compare.length === 5 && parent.arrows > 0, 'like pages compare skill by skill');
  assert.match(parent.since[0], /look stronger on this page/);
  assert.match(parent.why, /before you call it progress/);
  // A page in another script says why, and names no skill anywhere (#368).
  answer = report({ ...PHOTO, 1: 9 }, { ...page1, script: 'telugu' });
  const other = await check('parent');
  assert.equal(other.fair, 'incompatible');
  assert.match(other.why, /different scripts/);
  assert.deepEqual([other.compare.length, other.since.length, other.arrows], [0, 0, 0], 'pages that do not compare name no stronger skill');
  // So does a check saved before the facts were kept.
  await page.evaluate(() => { const h = JSON.parse(localStorage.getItem('vahini_history')); h.forEach((e) => { delete e.facts; }); localStorage.setItem('vahini_history', JSON.stringify(h)); });
  answer = report({ ...PHOTO, 1: 9.5 });
  const old = await check('parent');
  assert.equal(old.fair, 'unknown');
  assert.match(old.why, /saved before we kept the details/);
  assert.deepEqual([old.compare.length, old.since.length, old.arrows], [0, 0, 0]);
  assert.deepEqual(errors, [], 'no page errors');
  console.log('same-photo: a photo checked again compares with the same earlier check, prints the same exercises and is listed once');
} finally {
  if (browser) await browser.close();
  server.kill();
}
