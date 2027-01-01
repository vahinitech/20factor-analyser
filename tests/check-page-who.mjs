/* SPDX-License-Identifier: AGPL-3.0-only
   (c) 2026 Vahini Technologies. */
// The check page's "I am" and "Report in" row, and the line-by-line sweep
// while a photo is checked (owner, 2026-10-25). The real analyser page, its
// recognition server stubbed:
// - "Who is checking?" (DPDP Rules, rule 10): nothing chosen on a first
//   visit, and Analyse says so instead of starting; Student shows the
//   adult's tick and needs it; Student picks the student view, the other
//   three the parent report; a grown-up's answer is kept in this browser
//   for the next visit, Student never; ?for=student starts on Student with
//   the tick still to do; the answer goes with the photo as one word
//   (who=parent...), the sample page as who=sample;
// - "Report in" is the report's language, the same choice as "Print in",
//   and is never sent;
// - one row under the heading, inside a phone screen, the upload still on
//   the first screen;
// - after "Analyse", the photo's own lines are swept one at a time, with
//   "Reading line n of N" and one bar a line, going round again until the
//   answer, then as "Going over line n of N again"; the top of the screen
//   says how long it takes, and after 20 seconds that it takes longer; no moving sweep for people who turn off motion; it stops when
//   the screen changes.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import { chromium } from 'playwright';

const server = spawn('./node_modules/.bin/http-server', ['.', '-p', '4219', '-c-1', '--silent']);
const URL = 'http://127.0.0.1:4219/frontend/analyser.html?options=all'; // every option in sight ("More options")
let browser;
try {
  for (let i = 0; i < 60; i++) { try { if ((await fetch('http://127.0.0.1:4219/')).ok) break; } catch {} await new Promise((r) => setTimeout(r, 100)); }
  browser = await chromium.launch();
  const open = async (viewport, { query = '', motion = 'no-preference', context } = {}) => {
    const ctx = context || await browser.newContext({ viewport, reducedMotion: motion });
    const page = await ctx.newPage();
    const sent = [];
    page.on('request', (r) => { if (r.method() !== 'GET') sent.push(`${r.url()} ${r.postData() || ''}`); });
    let answer;
    const held = new Promise((r) => { answer = r; });
    await page.route('**/health', (r) => r.fulfill({ json: { ok: true } }));
    await page.route('**/api/v2/me', (r) => r.fulfill({ json: { access: { tier: 'free' } } }));
    await page.route('**/api/v2/reports?**', async (r) => { await held; r.fulfill({ status: 502, contentType: 'text/html', body: '<h1>502</h1>' }); });
    await page.goto(URL + query, { waitUntil: 'networkidle' });
    return { page, sent, answer, ctx };
  };
  const who = (page) => page.locator('input[name="check-who"]:checked').getAttribute('value');
  const view = (page) => page.evaluate(() => window.VahiniReport.audience());

  for (const viewport of [{ width: 390, height: 844 }, { width: 1440, height: 900 }]) {
    const { page, sent, ctx } = await open(viewport);
    assert.equal(await page.locator('input[name="check-who"]:checked').count(), 0, 'nothing chosen on a first visit');
    assert.equal(await view(page), 'parent');
    assert.equal(await page.locator('#who-adult-row').isVisible(), false, 'no adult tick until Student');
    assert.equal(await page.locator('#check-lang').inputValue(), 'en', 'English by default');
    const bar = await page.locator('#who-bar').boundingBox();
    const heading = await page.locator('.check-heading h1').boundingBox();
    const upload = await page.locator('#start-check').boundingBox();
    assert.ok(bar.y > heading.y && bar.y + bar.height < upload.y, `${viewport.width}px: under the heading, above the upload`);
    assert.ok(bar.x >= 0 && bar.x + bar.width <= viewport.width, `${viewport.width}px: inside the screen`);
    assert.ok(upload.y < viewport.height * 0.6, `${viewport.width}px: the upload still starts on the first screen (${upload.y}px)`);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, 'no sideways scroll');

    await page.check('input[name="check-who"][value="student"]');
    assert.equal(await view(page), 'student', 'Student picks the student view');
    assert.equal(await page.locator('#who-adult-row').isVisible(), true, 'Student shows the adult tick');
    assert.equal(await page.locator('#who-adult').isChecked(), false, 'the tick starts empty');
    assert.equal(await page.evaluate(() => localStorage.getItem('vahini_check_who')), null, 'Student is never kept');
    for (const v of ['teacher', 'self', 'parent']) {
      await page.check(`input[name="check-who"][value="${v}"]`);
      assert.equal(await view(page), 'parent', `${v}: the parent report`);
    }
    await page.check('input[name="check-who"][value="teacher"]');
    await page.selectOption('#check-lang', 'te');
    assert.equal(await page.locator('#report-lang').inputValue(), 'te', '"Report in" sets "Print in"');
    assert.equal(await page.evaluate(() => window.VahiniI18n.language()), 'te');
    // "Print in" is beside the report, on a screen not shown yet.
    await page.evaluate(() => { const s = document.querySelector('#report-lang'); s.value = 'en'; s.dispatchEvent(new Event('change')); });
    assert.equal(await page.locator('#check-lang').inputValue(), 'en', 'and "Print in" sets "Report in"');

    const again = await ctx.newPage();
    await again.route('**/health', (r) => r.fulfill({ json: { ok: true } }));
    await again.route('**/api/v2/me', (r) => r.fulfill({ json: { access: { tier: 'free' } } }));
    await again.goto(URL, { waitUntil: 'networkidle' });
    assert.equal(await who(again), 'teacher', 'a grown-up\'s answer is kept for the next visit');
    assert.deepEqual(sent.filter((s) => /teacher|student|check-who|check_who/.test(s)), [], 'nothing sent before a check');
    await ctx.close();
  }

  {
    const { page, ctx } = await open({ width: 1280, height: 900 }, { query: '&for=student' });
    assert.equal(await who(page), 'student', '?for=student starts on Student');
    assert.equal(await view(page), 'student');
    assert.equal(await page.locator('#who-adult').isChecked(), false, '?for=student: the adult tick still to do');
    await ctx.close();
  }

  // Analyse waits for the answer, and the answer goes with the photo.
  {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    await ctx.addInitScript(() => { try { localStorage.setItem('vahini_guide_check', '1'); } catch {} });
    const page = await ctx.newPage();
    const bodies = [];
    await page.route('**/health', (r) => r.fulfill({ json: { ok: true } }));
    await page.route('**/api/v2/me', (r) => r.fulfill({ json: { access: { tier: 'free' } } }));
    await page.route('**/api/v2/reports?**', (r) => { bodies.push(r.request().postDataBuffer().toString('latin1')); r.fulfill({ status: 502, contentType: 'text/html', body: '<h1>502</h1>' }); });
    await page.goto(URL, { waitUntil: 'networkidle' });
    const whoSent = (body) => (body.match(/name="who"\r\n\r\n([^\r]*)/) || [])[1];
    const restart = async () => { await page.goto(URL, { waitUntil: 'networkidle' }); };
    const photo = async () => {
      await page.setInputFiles('#file-input', 'frontend/assets/samples/handwriting-sample.jpg');
      await page.waitForFunction(() => !document.querySelector('#go-process').disabled);
    };
    await photo();
    await page.click('#go-process');
    // The question comes to the button (owner, 2027-01-01): the page stays
    // where it is and the keyboard is on the first answer.
    const ask = page.locator('#run-who');
    assert.match(await ask.innerText(), /One question first: who is checking\?/, 'no answer: the question is asked where Analyse was');
    assert.equal(await page.locator('#go-process').isVisible(), false, 'in place of Analyse');
    assert.equal(await page.evaluate(() => document.activeElement.dataset.who), 'parent', 'the first answer has the keyboard');
    assert.equal(await page.evaluate(() => [...document.querySelectorAll('#run-who .run-who-opts button')].every((b) => b.offsetHeight >= 44)), true, 'each answer is big enough to tap');
    assert.equal(await page.locator('#screen-upload').evaluate((s) => s.classList.contains('on')), true, 'and stays on the upload');
    assert.equal(bodies.length, 0, 'and sends nothing');

    await page.check('input[name="check-who"][value="student"]');
    assert.match(await ask.innerText(), /do they say yes\?/, 'Student picked at the top: the question by the button asks for the adult too');
    await page.click('[data-who-back]');
    assert.equal(await page.locator('input[name="check-who"]:checked').count(), 0, 'Back: nobody is chosen');
    await page.click('#run-who [data-who="student"]');
    assert.equal(await page.locator('#who-adult').isChecked(), false, 'the yes is not given for them');
    assert.equal(bodies.length, 0, 'Student without the yes: still nothing sent');
    await page.check('#who-adult');
    assert.equal(await ask.isVisible(), false, 'the tick at the top: Analyse comes back');
    await page.uncheck('#who-adult');
    await page.click('#go-process');
    await page.click('#dz-clear');
    assert.equal(await ask.isVisible(), false, 'no photo, no question');
    await photo();
    await page.click('#go-process');
    await page.click('[data-who-yes]');
    for (let i = 0; i < 50 && !bodies.length; i++) await page.waitForTimeout(100);
    assert.equal(whoSent(bodies[0] || ''), 'student', 'Student with the tick: who=student');

    await restart();
    await photo();
    let n = bodies.length;
    await page.click('#go-process');
    await page.click('#run-who [data-who="parent"]');   // one tap starts the check
    for (let i = 0; i < 50 && bodies.length <= n; i++) await page.waitForTimeout(100);
    assert.equal(whoSent(bodies[n] || ''), 'parent', 'Parent: who=parent');
    assert.ok(!/name="(check-who|check_lang|report_lang)"/.test(bodies[n]), 'the report language is not sent');

    // Vahini's own sample page needs no answer.
    await ctx.clearCookies();
    await page.evaluate(() => localStorage.removeItem('vahini_check_who'));
    await restart();
    assert.equal(await page.locator('input[name="check-who"]:checked').count(), 0);
    await page.click('#try-sample');
    await page.waitForFunction(() => !document.querySelector('#go-process').disabled);
    n = bodies.length;
    await page.click('#go-process');
    for (let i = 0; i < 50 && bodies.length <= n; i++) await page.waitForTimeout(100);
    assert.equal(whoSent(bodies[n] || ''), 'sample', 'the sample page: who=sample');
    // The server takes who=sample only for the sample file's own bytes
    // (backend/server/who_checks.py), so the page sends the file unchanged.
    const sampleBytes = fs.readFileSync('frontend/assets/samples/handwriting-sample.jpg').toString('latin1');
    assert.ok((bodies[n] || '').includes(sampleBytes), 'the sample page goes as the file itself');
    await ctx.close();
  }

  // The server's own "say who is checking" (422 who_required) goes back to
  // the "Who is checking?" row, not to "This file could not be opened"; any
  // other 422 is still a file it could not open. The demo helper asks too.
  {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    await ctx.addInitScript(() => { try { localStorage.setItem('vahini_guide_check', '1'); } catch {} });
    const page = await ctx.newPage();
    let reply = 'who';
    const bodies = [];
    await page.route('**/health', (r) => r.fulfill({ json: { ok: true } }));
    await page.route('**/api/v2/me', (r) => r.fulfill({ json: { access: { tier: 'free' } } }));
    await page.route('**/api/v2/reports?**', (r) => {
      bodies.push(r.request().url());
      r.fulfill({ status: 422, json: { detail: reply === 'who' ? { error_code: 'who_required', error: 'Say who is checking this page.', field: 'who' } : 'Unreadable image' } });
    });
    await page.goto(URL, { waitUntil: 'networkidle' });
    assert.equal(await page.evaluate(() => window.runDemo()), 0, 'runDemo with no answer does not run');
    assert.equal(await page.locator('#who-error').isVisible(), true, 'and asks who is checking');
    assert.equal(bodies.length, 0, 'and sends nothing');

    await page.setInputFiles('#file-input', 'frontend/assets/samples/handwriting-sample.jpg');
    await page.waitForFunction(() => !document.querySelector('#go-process').disabled);
    await page.check('input[name="check-who"][value="parent"]');
    assert.equal(await page.locator('#who-error').isVisible(), false);
    await page.click('#go-process');
    await page.waitForSelector('#screen-upload.on #run-who:not([hidden])', { timeout: 20000 });
    assert.match(await page.locator('#run-who').innerText(), /who is checking\?/, 'who_required: it asks again');
    assert.equal(await page.locator('#screen-process .reject-card').count(), 0, 'and no file screen');
    assert.equal(await page.locator('#dz-preview').isVisible(), true, 'the photo is still there');

    reply = 'file';
    await page.click('#run-who [data-who="parent"]');
    await page.waitForSelector('#screen-process .reject-card', { timeout: 20000 });
    assert.match(await page.locator('#screen-process .reject-card').innerText(), /could not be opened/, 'any other 422: the file screen');
    await ctx.close();
  }

  // The sweep, on the sample photo, while the server has not answered.
  {
    const { page, answer, ctx } = await open({ width: 1280, height: 900 });
    await page.setInputFiles('#file-input', 'frontend/assets/samples/handwriting-sample.jpg');
    await page.waitForFunction(() => !document.querySelector('#go-process').disabled);
    await page.check('input[name="check-who"][value="parent"]'); await page.click('#go-process');
    await page.waitForSelector('#proc-stage.is-scanning .scan-cap');
    const n = await page.locator('.scan-bars span').count();
    assert.ok(n >= 3 && n <= 12, `the photo's lines, one bar each (${n})`);
    assert.match(await page.locator('.scan-cap').innerText(), new RegExp(`^Reading line 1 of ${n}$`));
    assert.equal(await page.locator('.scan-line.now').count(), 1, 'one line at a time');
    assert.equal(await page.locator('.scan-beam').count(), 1, 'a moving sweep');
    await page.waitForFunction(() => document.querySelectorAll('.scan-letters').length > 0, null, { timeout: 3000 });
    await page.waitForFunction((n) => /^Reading line 2 of /.test(document.querySelector('.scan-cap').textContent), n, { timeout: 4000 });
    assert.equal(await page.locator('.scan-line.done').count(), 1, 'the first line is done');
    assert.equal(await page.locator('.scan-bars span.done').count(), 1);
    const note = page.locator('#wait-note');
    assert.equal(await note.innerText(), 'Your report usually takes 5 to 20 seconds. Please keep this page open.');
    const at = await note.boundingBox();
    assert.ok(at.y >= 0 && at.y + at.height <= page.viewportSize().height, 'how long it takes is on the first screen');
    // Round again until the answer comes, and it says so.
    await page.waitForFunction((n) => document.querySelector('.scan-cap').textContent === `Going over line 1 of ${n} again`, n, { timeout: 1600 * (n + 1) });
    await page.waitForFunction(() => /^This page is taking a little longer\. /.test(document.querySelector('#wait-note').textContent), null, { timeout: 21000 });
    // The photo stays the size of the frame; the marks stay on it.
    const photo = await page.locator('.scan-sweep img.proc-preview').boundingBox();
    const stage = await page.locator('#proc-stage').boundingBox();
    assert.ok(photo.width <= stage.width && photo.height <= 410, 'the photo fits the frame');
    answer();
    await page.waitForSelector('#screen-process .reject-card', { timeout: 20000 });
    assert.equal(await page.locator('.scan-cap').count(), 0, 'the sweep ends with the screen');
    await ctx.close();
  }

  {
    const { page, ctx } = await open({ width: 1280, height: 900 }, { motion: 'reduce' });
    await page.setInputFiles('#file-input', 'frontend/assets/samples/handwriting-sample.jpg');
    await page.waitForFunction(() => !document.querySelector('#go-process').disabled);
    await page.check('input[name="check-who"][value="parent"]'); await page.click('#go-process');
    await page.waitForSelector('#proc-stage.is-scanning .scan-cap');
    assert.equal(await page.locator('.scan-beam').count(), 0, 'no moving sweep when motion is off');
    assert.equal(await page.locator('.scan-line.now').count(), 1, 'the line being read is still marked');
    await ctx.close();
  }
  // "Does this page copy a sentence?" (owner, 2026-10-25): folded and empty
  // by default; what is typed goes with the photo as expected_text; empty
  // sends nothing to compare; the sample page never takes it.
  {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    await ctx.addInitScript(() => { try { localStorage.setItem('vahini_guide_check', '1'); } catch {} });
    const page = await ctx.newPage();
    const bodies = [];
    await page.route('**/health', (r) => r.fulfill({ json: { ok: true } }));
    await page.route('**/api/v2/me', (r) => r.fulfill({ json: { access: { tier: 'free' } } }));
    await page.route('**/api/v2/reports?**', (r) => { bodies.push(r.request().postDataBuffer().toString('latin1')); r.fulfill({ status: 502, contentType: 'text/html', body: '<h1>502</h1>' }); });
    await page.goto(URL, { waitUntil: 'networkidle' });
    const box = page.locator('#copy-sentence');
    assert.equal(await box.evaluate((d) => d.open), false, 'folded by default');
    assert.match(await box.locator('summary').textContent(), /Does this page copy a sentence\?[\s\S]*Optional/);
    const expected = (body) => (body.match(/name="expected_text"\r\n\r\n([^\r]*)/) || [])[1];
    const send = async () => {
      bodies.length = 0;   // a local page also tries a second address
      await page.setInputFiles('#file-input', 'frontend/assets/samples/handwriting-sample.jpg');
      await page.waitForFunction(() => !document.querySelector('#go-process').disabled);
      await page.check('input[name="check-who"][value="parent"]'); await page.click('#go-process');
      for (let i = 0; i < 100 && !bodies.length; i++) await page.waitForTimeout(100);
      await page.waitForTimeout(500);
      const body = bodies[bodies.length - 1];
      await page.evaluate(() => { const b = [...document.querySelectorAll('#screen-process button, #screen-process a')].find((x) => /another photo/i.test(x.textContent)); if (b) b.click(); else document.querySelector('#new-report')?.click(); });
      await page.waitForSelector('#screen-upload.on', { timeout: 20000 });
      return body;
    };
    assert.equal(expected(await send()) || '', '', 'empty by default: nothing to compare');
    assert.equal(await page.locator('#po-sent').innerText(), 'None', 'the Optional row says None');
    await page.click('#page-opts > summary');
    await page.click('#copy-sentence summary');
    await page.fill('#cs-text', '  Seetha and   Rama practise slowly with care. ');
    assert.equal(await page.locator('#po-sent').innerText(), 'Added', 'and Added once a sentence is typed');
    assert.equal(expected(await send()), 'Seetha and Rama practise slowly with care.', 'the typed sentence goes with the photo, tidied');
    await ctx.close();
  }
  console.log('check-page-who: I am and Report in at 390 and 1440 px, kept and never sent; the sweep reads the photo line by line');
} finally {
  if (browser) await browser.close();
  server.kill();
}
