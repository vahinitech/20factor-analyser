/* SPDX-License-Identifier: AGPL-3.0-only
   (c) 2026 Vahini Technologies. */
// The real analyser page with its recognition server stubbed:
// - a photo over 10 MB, as newer phones save them, is accepted and sent as a
//   JPEG of at most 2600 px, under the server's 5 MiB (vahini-web#520);
// - a visitor who leaves before a result is counted once, by how far they
//   got, in one of three fixed words and nothing else (vahini-web#521);
// - nothing is sent for the sample page, a cleared photo or a finished check.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { chromium } from 'playwright';

const PORT = 4190, SMALL = 'frontend/assets/samples/handwriting-sample.jpg';
const server = spawn('./node_modules/.bin/http-server', ['.', '-p', String(PORT), '-c-1', '--silent']);
let browser;
try {
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/`)).ok) break; } catch {} await new Promise((r) => setTimeout(r, 100)); }
  browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  let answer = 'hang', sent = null;
  await page.route('**/health', (r) => r.fulfill({ json: { ok: true } }));
  await page.route('**/api/v2/me', (r) => r.fulfill({ json: { access: { tier: 'free' } } }));
  await page.route('**/api/v2/reports?**', (r) => {
    sent = r.request().postDataBuffer();
    if (answer === 'hang') return undefined;
    return r.fulfill({ status: 429, json: { detail: { error_code: 'daily_limit', limit: 3 } } });
  });
  const open = async () => {
    await page.goto(`http://127.0.0.1:${PORT}/frontend/analyser.html?options=all`, { waitUntil: 'networkidle' });
    await page.evaluate(() => { window.outcomes = []; window.VahiniInsights = { check: (...args) => window.outcomes.push(args) }; });
  };
  const shown = () => page.waitForFunction(() => getComputedStyle(document.querySelector('#dz-preview')).display === 'block', null, { timeout: 60000 });
  const pick = async (file = SMALL) => { await page.setInputFiles('#file-input', file); await shown(); };
  const press = () => page.click('#go-process');
  const who = () => page.check('input[name="check-who"][value="parent"]');
  // pagehide twice: a page that is restored and closed again counts once.
  const leave = () => page.evaluate(() => { for (let i = 0; i < 2; i++) window.dispatchEvent(new Event('pagehide')); return window.outcomes; });

  await open();
  assert.deepEqual(await leave(), [], 'leaving without a photo says nothing');
  await pick();
  assert.deepEqual(await leave(), [['left_picked']], 'picked, Analyse never pressed');

  await open(); await pick(); await press();
  assert.deepEqual(await leave(), [['left_pressed']], 'pressed Analyse with "Who is checking?" still open');

  await open(); await pick(); await who(); await press();
  await page.waitForSelector('#ls-ocr.active');
  assert.deepEqual(await leave(), [['left_waiting']], 'left while the page was being read');

  await open(); await pick(); await page.click('#dz-clear');
  assert.deepEqual(await leave(), [], 'a cleared photo is not a visitor who left');

  await open(); await page.click('#try-sample'); await shown(); await press();
  assert.deepEqual(await leave(), [], 'the sample page is never counted');

  answer = 'daily';
  await open(); await pick(); await who(); await press();
  await page.waitForSelector('#screen-process .reject-card');
  assert.deepEqual(await leave(), [['daily_limit']], 'a check that ended is not also counted as left');

  // A 48-megapixel JPEG with camera-like grain, over 10 MB.
  await open();
  const size = await page.evaluate(async () => {
    const c = document.createElement('canvas'); c.width = 6000; c.height = 8000;
    const g = c.getContext('2d'); g.fillStyle = '#eee'; g.fillRect(0, 0, 6000, 8000);
    const tile = document.createElement('canvas'); tile.width = tile.height = 512;
    const t = tile.getContext('2d'), d = t.createImageData(512, 512);
    for (let i = 0; i < d.data.length; i += 4) { d.data[i] = d.data[i + 1] = d.data[i + 2] = 205 + Math.random() * 45; d.data[i + 3] = 255; }
    t.putImageData(d, 0, 0); g.fillStyle = g.createPattern(tile, 'repeat'); g.fillRect(0, 0, 6000, 8000);
    const blob = await new Promise((ok) => c.toBlob(ok, 'image/jpeg', 0.95));
    const dt = new DataTransfer(); dt.items.add(new File([blob], 'IMG_1.jpg', { type: 'image/jpeg' }));
    const input = document.querySelector('#file-input'); input.files = dt.files; input.dispatchEvent(new Event('change', { bubbles: true }));
    return blob.size;
  });
  assert.ok(size > 10 * 1024 * 1024 && size < 40 * 1024 * 1024, `the test photo is over the old limit: ${size}`);
  await shown();
  assert.ok(await page.locator('#dz-notice').isHidden(), 'a large photo is not refused');
  sent = null; await who(); await press();
  await page.waitForSelector('#screen-process .reject-card', { timeout: 60000 });
  const at = sent.indexOf(Buffer.from([0xff, 0xd8, 0xff]));
  assert.ok(at > 0, 'what is sent is a JPEG');
  assert.ok(sent.length < 5 * 1024 * 1024, `what is sent stays under the server's 5 MiB: ${sent.length}`);
  const jpeg = sent.subarray(at).toString('base64');
  const dims = await page.evaluate(async (b64) => { const b = await createImageBitmap(new Blob([Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))], { type: 'image/jpeg' })); return [b.width, b.height]; }, jpeg);
  assert.deepEqual(dims, [1950, 2600], 'at most 2600 px on its long side');
  console.log(`large-photo-and-leaving: a ${(size / 1048576).toFixed(1)} MB photo is sent as ${(sent.length / 1048576).toFixed(1)} MB; leaving early is counted once, by step, and never for the sample`);
} finally {
  if (browser) await browser.close();
  server.kill();
}
