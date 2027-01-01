/* SPDX-License-Identifier: AGPL-3.0-only
   (c) 2026 Vahini Technologies. */
// Pihu's guide on the check page (owner, 2026-10-25), on the real page:
// - a first visit opens it by itself: "I am", the photo button (Take a
//   photo on a phone, Choose a photo on a computer), "Try a sample",
//   "Analyse", each lit with the note beside it, Next and then Done;
// - after the cookie card is answered, never on top of it, and never
//   after the visitor has clicked or typed;
// - once per browser: Done, Skip, Escape or a chosen photo ends it for good,
//   and "Show me around" brings it back;
// - not on a visit sent to the letter styles (#letter-style), which keeps
//   the styles on screen; that visit does not count as seen;
// - Pihu is the host's cut layers when the host maps them, the whole bird
//   otherwise; the wings beat only while flying, and with motion off Pihu
//   appears beside each button without flying;
// - a visitor who moves on ends it: a click somewhere else on the page, or
//   the lit button scrolled off the screen (not a click on the note or on
//   the lit button itself);
// - on the first report it shows Print and the other view without taking
//   the page away: where Print is under the report (a phone) it waits until
//   the visitor has scrolled there (vahini-web#472);
// - nothing is sent.
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { chromium } from 'playwright';
import { useDesign } from './design-route.mjs';

const server = spawn('./node_modules/.bin/http-server', ['.', '-p', '4231', '-c-1', '--silent']);
const URL = 'http://127.0.0.1:4231/frontend/analyser.html?options=all'; // every option in sight ("More options")
const ART = { body: '/frontend/assets/samples/handwriting-sample.jpg', wingBack: '/frontend/assets/samples/handwriting-sample.jpg', wingFront: '/frontend/assets/samples/handwriting-sample.jpg' };
let browser;
try {
  for (let i = 0; i < 60; i++) { try { if ((await fetch('http://127.0.0.1:4231/')).ok) break; } catch {} await new Promise((r) => setTimeout(r, 100)); }
  browser = await chromium.launch();
  const open = async (viewport, { motion = 'no-preference', art = ART, hash = '' } = {}) => {
    const ctx = await browser.newContext({ viewport, reducedMotion: motion });
    await ctx.addInitScript((art) => { if (art) window.VAHINI_GUIDE_ART = art; window.VAHINI_REPORT_ART = { tip: '/frontend/assets/samples/handwriting-sample.jpg' }; }, art);
    const page = await ctx.newPage();
    const sent = [];
    page.on('request', (r) => { if (r.method() !== 'GET') sent.push(r.url()); });
    await page.route('**/health', (r) => r.fulfill({ json: { ok: true } }));
    await page.route('**/api/v2/me', (r) => r.fulfill({ json: { access: { tier: 'free' } } }));
    await page.goto(URL + hash, { waitUntil: 'networkidle' });
    return { page, sent, ctx };
  };
  const guide = (page) => page.locator('#pihu-guide.on .pg-say');
  const lit = async (page, sel) => {
    await page.waitForTimeout(500);
    const [ring, el] = [await page.locator('.pg-ring').boundingBox(), await page.locator(sel).boundingBox()];
    return ring.x <= el.x && ring.y <= el.y && ring.x + ring.width >= el.x + el.width && ring.y + ring.height >= el.y + el.height;
  };

  for (const viewport of [{ width: 390, height: 844 }, { width: 1440, height: 900 }]) {
    const { page, sent, ctx } = await open(viewport);
    await guide(page).waitFor({ timeout: 3000 });
    const photo = viewport.width < 500 ? '#take-photo' : '#choose-photo';
    const stops = [['#who-bar', 'Hello! I am Pihu.'], [photo, 'Add one page'], ['#page-opts > summary', 'Print or cursive?'], ['#try-sample', 'No page handy?'], ['#go-process', 'Then press here']];
    for (let i = 0; i < stops.length; i++) {
      const [sel, title] = stops[i];
      assert.equal(await page.locator('.pg-n').innerText(), `${i + 1} of 5`);
      assert.equal(await page.locator('#pg-title').innerText(), title);
      assert.ok(await lit(page, sel), `${viewport.width}px: ${sel} is lit`);
      const say = await page.locator('.pg-say').boundingBox();
      assert.ok(say.x >= 0 && say.x + say.width <= viewport.width, `${viewport.width}px: the note fits the screen`);
      assert.equal(await page.evaluate(() => document.activeElement.className), 'pg-next', 'the keyboard is on Next');
      assert.equal(await page.locator('.pg-next').innerText(), i === stops.length - 1 ? 'Done' : 'Next');
      await page.click('.pg-next');
    }
    assert.equal(await page.locator('#pihu-guide').count(), 0, 'Done closes it');
    await page.reload({ waitUntil: 'networkidle' });
    await page.waitForTimeout(1500);
    assert.equal(await page.locator('#pihu-guide').count(), 0, 'once per browser');
    await page.click('#guide-again');
    await guide(page).waitFor();
    assert.equal(await page.locator('.pg-n').innerText(), '1 of 5', '"Show me around" brings it back');
    await page.keyboard.press('Escape');
    assert.equal(await page.locator('#pihu-guide').count(), 0, 'Escape closes it');
    assert.deepEqual(sent, [], 'nothing is sent');
    await ctx.close();
  }

  // It never interrupts: a click before it would start keeps it away.
  {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    const page = await ctx.newPage();
    await page.route('**/health', (r) => r.fulfill({ json: { ok: true } }));
    await page.route('**/api/v2/me', (r) => r.fulfill({ json: { access: { tier: 'free' } } }));
    await page.goto(URL, { waitUntil: 'domcontentloaded' });
    await page.mouse.click(5, 5);
    await page.waitForTimeout(2000);
    assert.equal(await page.locator('#pihu-guide').count(), 0, 'not after a click');
    assert.equal(await page.evaluate(() => localStorage.getItem('vahini_guide_check')), null, 'and it waits for another visit');
    await ctx.close();
  }

  // The cookie card comes first: the guide waits until it is answered, and
  // answering it does not count as being busy.
  {
    const ctx = await browser.newContext({ viewport: { width: 390, height: 844 } });
    await ctx.addInitScript(() => {
      document.addEventListener('DOMContentLoaded', () => {
        const card = document.createElement('div'); card.id = 'vt-cc'; card.className = 'cc';
        card.innerHTML = '<button id="cc-accept">OK</button>';
        card.style.cssText = 'position:fixed;left:12px;bottom:12px;z-index:9999;background:#fff;padding:20px';
        document.body.appendChild(card); document.body.classList.add('cc-open');
        card.querySelector('button').addEventListener('click', () => { document.body.classList.remove('cc-open'); card.remove(); });
      });
    });
    const page = await ctx.newPage();
    await page.route('**/health', (r) => r.fulfill({ json: { ok: true } }));
    await page.route('**/api/v2/me', (r) => r.fulfill({ json: { access: { tier: 'free' } } }));
    await page.goto(URL, { waitUntil: 'networkidle' });
    await page.waitForTimeout(3000);
    assert.equal(await page.locator('#pihu-guide').count(), 0, 'not while the cookie card shows');
    await page.click('#cc-accept');
    await guide(page).waitFor({ timeout: 3000 });
    assert.equal(await page.locator('.pg-n').innerText(), '1 of 5', 'then the guide starts');
    await ctx.close();
  }

  // The letter style is an English-page choice: with Telugu picked the
  // styles are hidden, and Pihu skips that stop.
  {
    const { page, ctx } = await open({ width: 1280, height: 900 });
    await guide(page).waitFor({ timeout: 3000 });
    await page.click('.pg-skip');
    await page.check('input[name="write-lang"][value="te"]');
    await page.click('#guide-again');
    await guide(page).waitFor();
    assert.equal(await page.locator('.pg-n').innerText(), '1 of 4', 'four stops on a Telugu page');
    const titles = [];
    for (let i = 0; i < 4; i++) { titles.push(await page.locator('#pg-title').innerText()); await page.click('.pg-next'); }
    assert.ok(!titles.includes('Print or cursive?'), 'no letter-style stop for Telugu');
    await ctx.close();
  }

  // Skip, and a chosen photo, end it for good.
  {
    const { page, ctx } = await open({ width: 1280, height: 900 });
    await guide(page).waitFor({ timeout: 3000 });
    await page.click('.pg-skip');
    assert.equal(await page.locator('#pihu-guide').count(), 0);
    assert.equal(await page.evaluate(() => localStorage.getItem('vahini_guide_check')), '1', 'Skip is remembered');
    await page.click('#guide-again');
    await guide(page).waitFor();
    await page.setInputFiles('#file-input', 'frontend/assets/samples/handwriting-sample.jpg');
    await page.waitForTimeout(300);
    assert.equal(await page.locator('#pihu-guide').count(), 0, 'a chosen photo ends it');
    await ctx.close();
  }

  // Pihu: the cut layers, beating only in flight; the whole bird without them.
  {
    const { page, ctx } = await open({ width: 1280, height: 900 });
    await guide(page).waitFor({ timeout: 3000 });
    assert.equal(await page.locator('.pg-bird--layers img').count(), 3, 'the three layers');
    await page.waitForTimeout(1500);
    assert.equal(await page.locator('.pg-bird.is-flying').count(), 0, 'perched: no beating');
    await page.click('.pg-next');
    await page.waitForSelector('.pg-bird.is-flying', { timeout: 1500 });
    await page.waitForSelector('.pg-bird:not(.is-flying)', { timeout: 3000 });
    const [bird, ring] = [await page.locator('.pg-bird').boundingBox(), await page.locator('.pg-ring').boundingBox()];
    assert.ok(Math.abs(bird.y + bird.height * 0.8 - (ring.y + 8)) < 6 && bird.x > ring.x, 'Pihu perches on the lit button');
    await ctx.close();
  }
  {
    const { page, ctx } = await open({ width: 1280, height: 900 }, { art: null });
    await guide(page).waitFor({ timeout: 3000 });
    assert.equal(await page.locator('.pg-bird img').count(), 1, 'the whole bird without the layers');
    await ctx.close();
  }
  {
    const { page, ctx } = await open({ width: 1280, height: 900 }, { motion: 'reduce' });
    await guide(page).waitFor({ timeout: 3000 });
    await page.click('.pg-next');
    await page.waitForTimeout(100);
    assert.equal(await page.locator('.pg-bird.is-flying').count(), 0, 'no flying with motion off');
    assert.ok(await lit(page, '#choose-photo'), 'the next button is lit at once');
    await ctx.close();
  }
  {
    const { page, ctx } = await open({ width: 390, height: 844 }, { hash: '#letter-style' });
    await page.waitForTimeout(2500);
    assert.equal(await guide(page).count(), 0, 'no tour on a visit sent to the letter styles');
    const box = await page.locator('.ls-opt', { has: page.locator('input[value="looped"]') }).boundingBox();
    assert.ok(box.y >= 0 && box.y + box.height <= 844, 'the styles stay on screen');
    assert.equal(await page.evaluate(() => localStorage.getItem('vahini_guide_check')), null, 'and the tour waits for the next visit');
    await ctx.close();
  }
  // A visitor who moves on ends it. A click on the note or the lit button
  // does not; a click anywhere else does, and it counts as seen.
  {
    const { page, ctx } = await open({ width: 1280, height: 900 });
    await guide(page).waitFor({ timeout: 3000 });
    await page.click('#pg-title');
    await page.check('input[name="check-who"][value="teacher"]');
    assert.equal(await guide(page).count(), 1, 'a click on the note or the lit button keeps it');
    await page.click('h1');
    assert.equal(await page.locator('#pihu-guide').count(), 0, 'a click somewhere else ends it');
    assert.equal(await page.evaluate(() => localStorage.getItem('vahini_guide_check')), '1', 'and it is remembered');
    await page.click('#guide-again');
    await guide(page).waitFor();
    assert.equal(await page.locator('.pg-n').innerText(), '1 of 5', '"Show me around" is not taken for a click somewhere else');
    await ctx.close();
  }

  // The first report, with the check stubbed. Print and the other view,
  // without taking the page away from the report.
  const version = readdirSync('backend/catalogs').find((f) => f.endsWith('.json')).replace(/\.json$/, '');
  const catalog = readFileSync(`backend/catalogs/${version}.json`);
  const REPORT = { schema_version: '2.1', format: 'compact', catalog_version: version, ok: true, access: { tier: 'free' },
    summary: { score: 60 }, factors: [1, 5, 7, 8, 18].map((n) => ({ n, s: 6, st: 'e' })) };
  const firstReport = async (viewport) => {
    const ctx = await browser.newContext({ viewport, hasTouch: viewport.width < 500 });
    await ctx.addInitScript(() => { try { localStorage.setItem('vahini_guide_check', '1'); } catch {} window.print = () => {}; });
    const page = await ctx.newPage();
    await useDesign(page);
    await page.route('**/health', (r) => r.fulfill({ json: { ok: true } }));
    await page.route('**/api/v2/me', (r) => r.fulfill({ json: { access: { tier: 'free' } } }));
    await page.route('**/api/v2/catalog/**', (r) => r.fulfill({ contentType: 'application/json', body: catalog }));
    await page.route('**/api/v2/reports?**', (r) => r.fulfill({ json: REPORT }));
    await page.route('**/persist/**', (r) => r.fulfill({ json: { ok: true } }));
    await page.goto(URL, { waitUntil: 'load' });
    await page.setInputFiles('#file-input', 'tests/fixtures/handwriting-sample.jpg');
    await page.locator('#go-process:enabled').waitFor({ timeout: 10000 });
    await page.check('input[name="check-who"][value="parent"]'); await page.click('#go-process');
    await page.locator('#screen-report.on').waitFor({ timeout: 30000 });
    return { page, ctx };
  };
  const onScreen = (page, sel, h) => page.locator(sel).boundingBox().then((b) => !!b && b.y >= 0 && b.y + b.height <= h);
  {
    // A computer: Print is beside the report, so the guide starts there.
    const { page, ctx } = await firstReport({ width: 1280, height: 900 });
    await guide(page).waitFor({ timeout: 4000 });
    assert.equal(await page.locator('#pg-title').innerText(), 'Your report is ready');
    assert.ok(await lit(page, '#print-report'), 'Print is lit');
    await ctx.close();
  }
  {
    // A phone: Print is under the report. The page stays at the top.
    const { page, ctx } = await firstReport({ width: 390, height: 844 });
    await page.waitForTimeout(3000);
    assert.equal(await page.locator('#pihu-guide').count(), 0, 'no guide while Print is off the screen');
    assert.ok(await page.evaluate(() => scrollY) < 50, 'and the page has not been scrolled away from the report');
    assert.equal(await page.evaluate(() => localStorage.getItem('vahini_guide_report')), null, 'it is still to come');
    // The visitor reads down to Print: now Pihu shows it.
    await page.evaluate(() => document.getElementById('print-report').scrollIntoView({ block: 'center' }));
    await guide(page).waitFor({ timeout: 3000 });
    assert.equal(await page.locator('#pg-title').innerText(), 'Your report is ready');
    assert.ok(await lit(page, '#print-report'), 'Print is lit');
    assert.ok(await onScreen(page, '.pg-say', 844), 'with the note on the screen');
    // They scroll back up the report: the guide does not stay open behind them.
    await page.evaluate(() => scrollTo(0, 0));
    await page.locator('#pihu-guide').waitFor({ state: 'detached', timeout: 3000 });
    assert.equal(await page.evaluate(() => localStorage.getItem('vahini_guide_report')), '1', 'scrolled away from: seen');
    await page.evaluate(() => document.getElementById('print-report').scrollIntoView({ block: 'center' }));
    await page.waitForTimeout(1200);
    assert.equal(await page.locator('#pihu-guide').count(), 0, 'once per browser');
    await page.click('#guide-again-report');
    await guide(page).waitFor();
    assert.equal(await page.locator('.pg-n').innerText(), '1 of 2', '"Show me around" brings it back');
    await ctx.close();
  }
  console.log('pihu-guide: five stops at 390 and 1440 px (four for Telugu), once per browser, Show me around, Skip, Escape, a click elsewhere or the button scrolled away; the report tour waits at Print on a phone; layers, no flight with motion off; none on a #letter-style visit');
} finally {
  if (browser) await browser.close();
  server.kill();
}
