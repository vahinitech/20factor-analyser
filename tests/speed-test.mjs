/* SPDX-License-Identifier: AGPL-3.0-only
   (c) 2026 Vahini Technologies. */
// The simple start and the one-minute test (owner, 2027-01-01,
// vahini-web#620 and #621). The real check page, its server stubbed:
// - it opens on two buttons and nothing else to choose; "More options" shows
//   every option, and so does a link that names one or a photo that arrives
//   with nothing chosen;
// - Write neater and Write faster send the same request for the same photo,
//   and nothing of the test is sent or kept in the browser;
// - the minute is a minute by the clock, then the photo is asked for;
// - the count can be corrected and the words left follow it; a page that
//   does not follow the paragraph asks the student to count;
// - the result says what the free report's skills say and no more, and goes
//   on to the same report;
// - "Who is checking?" is still asked before the check, and the terms line
//   stays; no screen is wider than a phone.
// SHOT=<dir> also writes the screens.
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { chromium } from 'playwright';
import { useDesign } from './design-route.mjs';

const PORT = 4243, URL = `http://127.0.0.1:${PORT}/frontend/analyser.html`;
const SHOT = process.env.SHOT;
const version = readdirSync('backend/catalogs').find((f) => f.endsWith('.json')).replace(/\.json$/, '');
const catalog = readFileSync(`backend/catalogs/${version}.json`);
const COPIED = 'Every morning Ravi walks to school with his sister. They pass a small shop,';
const report = (text) => ({ schema_version: '2.1', format: 'compact', catalog_version: version, ok: true, access: { tier: 'free' }, text, language: { version: 1, checked: true, reason: null, rows: { read: 3, checked: 3, not_read: 0, over_cap: 0, unclear: 0 }, spelling: [], grammar: [] },
  summary: { score: 70 }, factors: [[1, 8], [5, 7.5], [7, 5], [8, 9], [18, 7]].map(([n, s]) => ({ n, s, st: 'e' })) });
const server = spawn('./node_modules/.bin/http-server', ['.', '-p', String(PORT), '-a', '127.0.0.1', '-c-1', '-s']);
let browser;
const visible = (page, sel) => page.locator(sel).first().isVisible();
const wide = (page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
async function openPage({ query = '', text = COPIED, viewport = { width: 390, height: 844 }, art } = {}) {
  const context = await browser.newContext({ viewport, deviceScaleFactor: SHOT ? 2 : 1 });
  const page = await context.newPage();
  const errors = [], sent = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await useDesign(page);
  await page.route('**/health', (r) => r.fulfill({ json: { ok: true } }));
  await page.route('**/api/v2/me', (r) => r.fulfill({ json: { access: { tier: 'free' } } }));
  await page.route('**/api/v2/catalog/**', (r) => r.fulfill({ contentType: 'application/json', body: catalog }));
  await page.route('**/hands/**', (r) => r.fulfill({ contentType: 'image/svg+xml', body: art || '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="80"/>' }));
  await page.route('**/api/v2/reports?**', (r) => {
    const q = r.request();
    sent.push({ url: q.url(), body: (q.postDataBuffer() || Buffer.from('')).toString('latin1').replace(/WebKitFormBoundary\w+/g, 'B') });
    r.fulfill({ json: report(text) });
  });
  await page.addInitScript((art) => {
    try { localStorage.setItem('vahini_guide_check', '1'); localStorage.setItem('vahini_guide_report', '1'); } catch {}
    if (art) window.VAHINI_REPORT_ART = { holdRight: '/hands/hold-right.svg' };
  }, !!art);
  await page.clock.install();
  await page.goto(URL + query, { waitUntil: 'load' });
  return { context, page, errors, sent };
}
async function addPhoto(page) {
  await page.setInputFiles('#file-input', 'tests/fixtures/handwriting-sample.jpg');
  for (let i = 0; i < 100 && !(await page.locator('#go-process:enabled').count()); i++) await page.clock.runFor(100);
}
async function analyse(page, screen) {
  await page.click('#go-process');
  assert.equal(await visible(page, '#run-who'), true, '"Who is checking?" is asked at the button');
  assert.equal(await visible(page, '#run-consent'), true, 'the terms line stays');
  await page.click('#run-who [data-who="parent"]');
  for (let i = 0; i < 300 && !(await page.locator(screen + '.on').count()); i++) await page.clock.runFor(100);
  assert.equal(await page.locator(screen + '.on').count(), 1, 'the check reaches ' + screen);
}
const shot = async (page, name) => { if (SHOT) await page.screenshot({ path: `${SHOT}/${name}.png` }); };

try {
  for (let i = 0; i < 50; i++) { try { if ((await fetch(URL, { method: 'HEAD' })).ok) break; } catch {} await new Promise((r) => setTimeout(r, 100)); }
  browser = await chromium.launch();
  const art = process.env.HAND_ART ? readFileSync(process.env.HAND_ART, 'utf8') : undefined;

  // Two buttons, on a computer and on a phone.
  for (const viewport of [{ width: 1280, height: 900 }, { width: 390, height: 844 }, { width: 320, height: 640 }]) {
    const { context, page, errors } = await openPage({ viewport, art });
    assert.deepEqual(await page.locator('.cc-big b').allInnerTexts(), ['Write faster', 'Write neater']);
    assert.equal(await page.locator('h1').innerText().then((t) => t.replace(/\s+/g, ' ')), 'Check your handwriting for free', "the page's own heading stays");
    for (const s of ['#who-bar', '#dropzone', '#write-lang', '#page-opts', '#keep-pages', '#pro-access', '#speed-write']) assert.equal(await visible(page, s), false, s + ' waits');
    assert.ok(await wide(page) <= 0, `${viewport.width}px: no sideways scroll`);
    if (viewport.width === 390) {
      const more = await page.locator('.check-choose .cc-more button').boundingBox();
      assert.ok(more.y + more.height <= viewport.height, 'the whole choice is on the first phone screen');
    }
    await shot(page, 'start-' + viewport.width);
    // The step line under the upload leads back to the two buttons.
    if (await visible(page, '.check-path')) await page.click('.check-path a[href="#start-check"]');
    assert.equal(await visible(page, '#check-choose'), true);
    await page.click('.check-choose .cc-more button');
    for (const s of ['#who-bar', '#dropzone', '#write-lang', '#page-opts', '#keep-pages', '#pro-access', '#more-options', '#go-process', '#try-sample']) assert.equal(await visible(page, s), true, s + ' under More options');
    assert.equal(await visible(page, '.cc-back'), false);
    assert.deepEqual(errors, []);
    await context.close();
  }

  // A link that names an option, and a photo that arrives first.
  for (const query of ['?style=french', '?check=cursive', '#letter-style', '?options=all']) {
    const { context, page } = await openPage({ query });
    assert.equal(await visible(page, '#who-bar'), true, query + ' opens every option');
    await context.close();
  }
  {
    const { context, page } = await openPage();
    await addPhoto(page);
    assert.equal(await visible(page, '#who-bar'), true, 'a photo with nothing chosen shows every option');
    await context.close();
  }

  {
    const { context, page } = await openPage();
    await page.setInputFiles('#file-input', { name: 'page.jpg', mimeType: 'image/jpeg', buffer: Buffer.from('not a photo') });
    await page.locator('#dz-notice:not([hidden])').waitFor({ timeout: 5000 });
    assert.equal(await visible(page, '#dz-notice'), true, 'a file that cannot be opened says so');
    await context.close();
  }

  // Write neater: today's check without the options.
  const neat = await openPage();
  await neat.page.click('[data-choose="neat"]');
  assert.deepEqual([await visible(neat.page, '#dropzone'), await visible(neat.page, '#who-bar'), await visible(neat.page, '#page-opts')], [true, false, false]);
  assert.equal(await neat.page.locator('#photo-note-lead').innerText(), 'Your photo: we check it without saving it.', 'no words about a box that is not there');
  await shot(neat.page, 'neat-390');
  await neat.page.click('.cc-top--photo .cc-back');
  assert.equal(await visible(neat.page, '#check-choose'), true, 'Back returns to the two buttons');
  await neat.page.click('[data-choose="neat"]');
  await addPhoto(neat.page);
  await analyse(neat.page, '#screen-report');
  await neat.page.evaluate(() => document.querySelector('#new-report').click());
  assert.equal(await visible(neat.page, '#check-choose'), true, 'another check starts at the two buttons');
  assert.deepEqual(neat.errors, []);

  // Write faster: a minute by the clock, then the photo.
  const fast = await openPage({ art });
  const { page } = fast;
  const store = () => page.evaluate(() => JSON.stringify(Object.keys(localStorage).sort()) + JSON.stringify(Object.keys(sessionStorage).sort()));
  await page.click('[data-choose="fast"]');
  assert.equal(await page.locator('#speed-text').innerText(), await page.evaluate(() => window.VahiniStart.PASSAGE));
  await shot(page, 'write-390');
  await page.click('#speed-start');
  await page.clock.runFor(3200);
  assert.match(await page.locator('#speed-clock').innerText(), /^(1:00|0:59)$/, 'three seconds to get ready, then the minute');
  await page.clock.runFor(30000);
  assert.match(await page.locator('#speed-clock').innerText(), /^0:(30|29)$/);
  await shot(page, 'writing-390');
  await page.clock.runFor(28000);
  assert.equal(await visible(page, '#dropzone'), false, 'not before the minute is up');
  await page.clock.runFor(3000);
  assert.equal(await visible(page, '#dropzone'), true, 'then the photo');
  assert.equal(await page.locator('#intake-title').innerText(), 'Now add a photo of your page');
  assert.equal(await visible(page, '#try-sample'), false, 'the sample page is not a speed test');
  await shot(page, 'photo-390');
  const before = await store();
  await addPhoto(page);
  await analyse(page, '#screen-speed');
  assert.equal(await page.locator('#speed-found').innerText(), 'We found 14 words. Is that right?');
  assert.equal(await page.locator('#speed-passage mark').innerText(), COPIED);
  await shot(page, 'count-390');
  await page.click('#speed-more'); await page.click('#speed-more'); await page.click('#speed-less');
  assert.equal(await page.locator('#speed-count').innerText(), '15', 'the student can correct it');
  await page.click('#speed-less');
  const everything = () => page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }, location.href, document.cookie]));
  const unanswered = await everything(), requests = [];
  page.on('request', (q) => requests.push(q.url()));
  // Two questions nobody has to answer: nothing chosen first, a second tap takes an answer back.
  const pressed = () => page.locator('#speed-ask [aria-pressed="true"]').count();
  assert.equal(await pressed(), 0, 'no answer is chosen for the student');
  await page.click('[data-ask="time"][data-say="no"]'); await page.click('[data-ask="time"][data-say="no"]');
  assert.equal(await pressed(), 0);
  await page.click('[data-ask="press"][data-say="no"]'); await page.click('[data-ask="press"][data-say="yes"]');
  await page.click('[data-ask="time"][data-say="yes"]');
  assert.equal(await pressed(), 2, 'one answer each');
  assert.ok(await everything() === unanswered && !requests.length, 'an answer is not kept, sent or put in the address');
  await page.evaluate(() => scrollTo(0, 0));
  if (SHOT) await page.screenshot({ path: `${SHOT}/ask-390.png`, fullPage: true });
  await page.click('#speed-yes');
  assert.deepEqual([await page.locator('#speed-written').innerText(), await page.locator('#speed-left').innerText()], ['14', '38'], 'written and left add up to the paragraph');
  assert.equal(await page.locator('#speed-well').innerText(), 'Going well: Letter shapes, Even letter sizes, Spaces between words');
  assert.equal(await page.locator('#speed-work').innerText(), 'Practise: Staying on the line', 'nothing is said about spelling when no word was found');
  assert.deepEqual(await page.locator('#speed-drills b').allInnerTexts(), ['Sit letters on the line.', 'One sentence, three times.', 'Look less, write more.', 'Press a little lighter.']);
  assert.ok(await wide(page) <= 0, 'no sideways scroll');
  await page.evaluate(() => scrollTo(0, 0));
  if (SHOT) await page.screenshot({ path: `${SHOT}/result-390.png`, fullPage: true });
  await page.click('#speed-full');
  assert.equal(await page.locator('#screen-report.on').count(), 1, 'on to the full report');
  assert.match(await page.locator('.p2-proof-time').innerText(), /14 words in your one-minute test/, 'the report shows the confirmed count');

  // The same request for both buttons, and nothing of the test in it or kept.
  assert.equal(fast.sent.length, 1);
  assert.equal(fast.sent[0].url, neat.sent[0].url);
  assert.ok(fast.sent[0].body === neat.sent[0].body, 'the request is the same whichever button was pressed');
  assert.doesNotMatch(fast.sent[0].body, /Every morning|expected_text"\r\n\r\n\S/);
  const added = (await store()).replace(/"vahini_[^"]*"/g, (k) => (before.includes(k) ? '' : k));
  assert.doesNotMatch(added, /speed|minute|words|choose|press|ask/i, 'nothing of the test is kept in the browser');
  // The saved history of neat and fast holds the same things.
  const kept = (p) => p.evaluate(() => JSON.stringify(Object.keys(localStorage).sort()));
  assert.equal(await kept(page), await kept(neat.page));
  assert.deepEqual(fast.errors, []);
  await fast.context.close(); await neat.context.close();

  // A page that does not follow the paragraph: the student counts.
  const other = await openPage({ text: 'The quick brown fox jumps over the lazy dog' });
  await other.page.click('[data-choose="fast"]');
  await other.page.click('#speed-skip');
  await addPhoto(other.page);
  await analyse(other.page, '#screen-speed');
  assert.equal(await other.page.locator('#speed-found').innerText(), 'How many words did you write?');
  assert.equal(await other.page.locator('#speed-yes').isDisabled(), true, 'no number is made up');
  await other.page.click('#speed-more');
  await other.page.click('#speed-yes');
  assert.equal(await other.page.locator('#speed-written-label').innerText(), 'word written');
  assert.deepEqual(other.errors, []);
  await other.context.close();
  console.log('speed test ok');
} finally {
  if (browser) await browser.close();
  server.kill();
}
