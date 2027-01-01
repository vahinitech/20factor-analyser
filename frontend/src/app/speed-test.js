/* SPDX-License-Identifier: AGPL-3.0-only
   © 2026 Vahini Technologies. Contact: info@vahinitech.com.
   Distributed under GNU AGPL v3.0 only. Third-party notices: /THIRD-PARTY-NOTICES.md · SBOM: /sbom.spdx.json */
/* =========================================================================
   The simple start and the one-minute writing test (owner, 2027-01-01,
   approved on pictures; vahinitech/vahini-web#620 and #621).

   The check page opens on two buttons, "Write faster" and "Write neater".
   #screen-upload[data-check] says what shows:
     choose  the two buttons
     neat    add a photo, with every option at its usual setting
     fast    copy a paragraph for one minute, then add the photo
     all     the page with every option ("More options")
   A photo that arrives with nothing chosen, and a link to an option, open
   "all". The choice never changes a score.

   The test: the visitor starts the minute, so the speed is theirs and not
   something the photo shows. After the check, the words read from the page
   are lined up with the paragraph here in the browser; the student can
   correct the count, and the report shows the confirmed number. The
   paragraph, the choice, the count and the two answers are never sent, saved or logged, and
   the request is the same as for any photo.
   ========================================================================= */
(function (global) {
'use strict';
const doc = global.document;
const PASSAGE = 'Every morning Ravi walks to school with his sister. They pass a small shop, a big tree and the old post office. On the way they talk about the games they will play. When the bell rings, they run to class, open their books and begin the first lesson of the day.';
const WORDS = PASSAGE.split(' ');
const SECONDS = 60, READY = 3;

/* ---- counting: the words read, lined up with the paragraph ------------ */
const norm = (w) => String(w).toLowerCase().replace(/[^a-z]/g, '');
function distance(a, b){
  let row = Array.from({ length: b.length + 1 }, (_, j) => j);
  for (let i = 1; i <= a.length; i++){
    const next = [i];
    for (let j = 1; j <= b.length; j++) next[j] = Math.min(row[j] + 1, next[j - 1] + 1, row[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    row = next;
  }
  return row[b.length];
}
/* 1 for the same word, less for a near one, 0 for another word. Short
   words have to be the same: "the" and "they" are both in the paragraph. */
function likeness(a, b){
  if (a === b) return 1;
  const n = Math.max(a.length, b.length);
  if (n < 4) return 0;
  const s = 1 - distance(a, b) / n;
  return s >= 0.6 ? s : 0;
}
/* How many of the paragraph's words are on the page, or null when the words
   read do not follow it well enough to say. Words the reader could not
   follow between two it could still count as written; three or more missing
   in a row (a skipped line) do not. */
function countWords(text){
  const read = String(text || '').split(/\s+/).map(norm).filter(Boolean);
  const want = WORDS.map(norm), R = read.length, N = want.length;
  if (!R) return null;
  const best = Array.from({ length: R + 1 }, () => new Float64Array(N + 1));
  const like = read.map((r) => want.map((w) => likeness(r, w)));
  for (let i = R - 1; i >= 0; i--) for (let j = N - 1; j >= 0; j--){
    best[i][j] = Math.max(best[i + 1][j], best[i][j + 1], like[i][j] ? like[i][j] + best[i + 1][j + 1] : 0);
  }
  const pairs = [];
  for (let i = 0, j = 0; i < R && j < N;){
    // The earliest place wins a tie, so a repeated word ("they") stays near.
    if (like[i][j] && Math.abs(best[i][j] - like[i][j] - best[i + 1][j + 1]) < 1e-9){ pairs.push([i, j]); i++; j++; }
    else if (best[i + 1][j] >= best[i][j + 1]) i++;
    else j++;
  }
  if (pairs.length < 3 || pairs.length <= R * 0.5) return null;
  let count = 0, at = -1;
  pairs.forEach(([, j]) => { const gap = j - at - 1; count += 1 + (gap < 3 ? gap : 0); at = j; });
  // Words read after the last match: the end of the page, read less surely.
  const tail = R - 1 - pairs[pairs.length - 1][0];
  return Math.min(N, count + Math.min(tail, 2, N - 1 - at));
}

/* ---- the page ---------------------------------------------------------- */
const $ = (id) => doc.getElementById(id);
const screen = () => $('screen-upload');
const mode = () => (screen() && screen().dataset.check) || 'all';
function show(next, phase){
  const s = screen(); if (!s) return;
  stopTimer();
  s.dataset.check = next;
  s.dataset.phase = phase || '';
  const cap = $('intake-title'), sub = $('intake-sub');
  if (cap) cap.textContent = next === 'fast' ? 'Now add a photo of your page' : 'Add your handwriting';
  if (sub) sub.textContent = next === 'fast' ? 'Pencil down. Take a clear photo from straight above. We count your words from it.' : 'Four to six lines in English, on ordinary paper. A clear photo helps us measure it.';
  if (next === 'fast' && !phase) readyTimer();
}
function toTop(id){
  const el = $(id); if (!el) return;
  el.scrollIntoView({ block: 'start' });
  const h = el.querySelector('h2'); if (h) h.focus({ preventScroll: true });
}
function choose(next){
  if (!['fast', 'neat', 'all', 'choose'].includes(next)) return;
  show(next);
  toTop(next === 'fast' ? 'speed-write' : next === 'choose' ? 'check-choose' : 'start-check');
}

/* ---- one minute -------------------------------------------------------- */
let tick = 0, sound = null;
function stopTimer(){ global.clearInterval(tick); tick = 0; }
function clock(text){ const c = $('speed-clock'); if (c) c.textContent = text; }
const mmss = (s) => Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
/* A short beep when the minute is up: the student is looking at the paper.
   Made here, no file. */
function beep(){
  try{
    if (!sound) return;
    const o = sound.createOscillator(), g = sound.createGain();
    o.frequency.value = 660; g.gain.value = 0.15;
    o.connect(g); g.connect(sound.destination); o.start(); o.stop(sound.currentTime + 0.5);
  }catch(_e){ /* the screen says it too */ }
  if (global.navigator.vibrate) global.navigator.vibrate(250);
}
function readyTimer(){
  stopTimer();
  clock(mmss(SECONDS));
  $('speed-say').textContent = 'Get your paper and pencil. Then press Start.';
  $('speed-start').textContent = 'Start one minute';
  $('speed-start').className = 'btn btn-primary speed-go';
}
function startTimer(){
  stopTimer();
  try{ const A = global.AudioContext || global.webkitAudioContext; if (A && !sound) sound = new A(); if (sound && sound.resume) sound.resume(); }catch(_e){ sound = null; }
  const say = $('speed-say'), btn = $('speed-start');
  btn.textContent = 'Start again';
  btn.className = 'btn btn-ghost speed-go';
  say.textContent = 'Get ready.';
  // From the clock, not by counting ticks: a phone slows a page's timers.
  const begins = Date.now() + READY * 1000;
  let writing = false;
  const step = () => {
    const now = Date.now();
    if (now < begins){ clock(String(Math.ceil((begins - now) / 1000))); return; }
    if (!writing){ writing = true; say.textContent = 'Write. Stop if your hand hurts.'; }
    const left = Math.max(0, Math.ceil((begins + SECONDS * 1000 - now) / 1000));
    clock(mmss(left));
    if (left) return;
    stopTimer(); beep();
    show('fast', 'photo');
    toTop('start-check');
  };
  step();
  tick = global.setInterval(step, 200);
}

/* ---- the count and the result ------------------------------------------ */
let last = null;      // { count, analysis, language, done }
function paint(){
  const n = last.count, box = $('speed-passage');
  $('speed-count').textContent = String(n);
  $('speed-less').disabled = n <= 0;
  $('speed-more').disabled = n >= WORDS.length;
  $('speed-yes').disabled = n <= 0;
  box.textContent = '';
  const mark = doc.createElement('mark');
  mark.textContent = WORDS.slice(0, n).join(' ');
  if (n) box.append(mark, ' ');
  box.append(WORDS.slice(n).join(' '));
}
/* After a check in "Write faster": ask about the count, then the result.
   done() goes on to the full report. False when this was not a speed test. */
function afterCheck(text, analysis, language, go, done){
  if (mode() !== 'fast' || global.VAHINI_SAMPLE_RUN) return false;
  const found = countWords(text);
  last = { count: found || 0, analysis, language, done, answers: {} };
  doc.querySelectorAll('#speed-ask [data-ask]').forEach((b) => b.setAttribute('aria-pressed', 'false'));
  $('speed-found').textContent = found ? 'We found ' + found + (found === 1 ? ' word' : ' words') + '. Is that right?' : 'How many words did you write?';
  $('speed-found-sub').textContent = found ? 'Count on your paper and change it if you need to.' : 'We could not count them from this photo. Count on your paper and set the number.';
  $('speed-ask').hidden = false; $('speed-result').hidden = true;
  paint();
  go('speed');
  return true;
}
const skill = (n) => {
  const t = global.VahiniI18n && global.VahiniI18n.translator('en');
  const id = 'name.' + n;
  return t && t.has(id) ? t(id) : '';
};
/* What the page shows, from the same five skills as the free report.
   Skills that were not measured are left out, and so is spelling unless
   the check found a word: an empty list is not "no mistakes". */
function pageSkills(analysis, language){
  const band = global.VahiniPracticeSelect.bandOf;
  const live = ((analysis && analysis.results) || []).filter((f) => [1, 5, 7, 8].includes(f.n) && !f.unmeasured && Number.isFinite(f.score));
  const well = live.filter((f) => ['strong', 'good'].includes(band(f.score))).map((f) => f.n);
  const work = live.filter((f) => !well.includes(f.n)).sort((a, b) => a.score - b.score).map((f) => f.n);
  const spelling = !!(language && language.checked && (language.spelling || []).length);
  return { well, work, spelling };
}
const DRILL = {
  1: ['Make your letters clear.', 'One slow row a day.'],
  5: ['Keep letters one size.', 'One slow row a day.'],
  7: ['Sit letters on the line.', 'One slow row a day.'],
  8: ['Leave a finger space.', 'One slow sentence a day.'],
};
const FASTER = ['One sentence, three times.', 'Each time a little quicker, if it stays clear.'];
const SLOWER = ['Slow down a little.', 'Write one sentence so that every word is easy to read.'];
const LONGER = ['Write a longer piece.', 'Four or five sentences at this pace. Then rest your hand.'];
const AHEAD = ['Look less, write more.', 'Read a few words, look away, then write them.'];
const HOLD = ['Hold the pencil gently.', 'Rest often. Stop if it hurts.'];
const LIGHT = ['Press a little lighter.', 'Turn the page over again: can you feel it less? Stop if it hurts.'];
/* The study's average for its oldest class with a number here (class 9).
   Above it, a longer piece or a slower one helps more than hurrying. It is
   never shown as a mark, and nobody is told that they are slow. */
const MANY = 24;
/* What to practise, from the count, how clear the page is, and the two
   answers (vahini-web#622, #616). Clear first, then faster. */
function drills(count, work, answers){
  const many = count >= MANY, clear = !work.length, a = answers || {};
  const list = clear ? [many ? LONGER : FASTER] : [DRILL[work[0]], many ? SLOWER : FASTER];
  if (a.time === 'yes') list.push(AHEAD);
  list.push(a.press === 'yes' ? LIGHT : HOLD);
  return list;
}
function result(){
  const n = last.count, left = WORDS.length - n;
  // The confirmed count, for step 3 of the report's ease box. It stays in the open page.
  if (global.VahiniReport && global.VahiniReport.setSpeedTest) global.VahiniReport.setSpeedTest({ written: n, left });
  $('speed-written').textContent = String(n);
  $('speed-written-label').textContent = n === 1 ? 'word written' : 'words written';
  $('speed-left').textContent = String(left);
  $('speed-left-label').textContent = left === 1 ? 'word left' : 'words left';
  $('speed-fill').style.width = (100 * n / WORDS.length) + '%';
  const s = pageSkills(last.analysis, last.language);
  const line = (id, names) => { $(id).hidden = !names.length; $(id).querySelector('span').textContent = names.join(', '); };
  line('speed-well', s.well.map(skill).filter(Boolean));
  line('speed-work', s.work.map(skill).concat(s.spelling ? ['Spelling'] : []).filter(Boolean));
  $('speed-page').hidden = $('speed-well').hidden && $('speed-work').hidden;
  const list = $('speed-drills'); list.textContent = '';
  drills(n, s.work, last.answers).forEach(([lead, rest]) => {
    const li = doc.createElement('li'), b = doc.createElement('b');
    b.textContent = lead; li.append(b, ' ' + rest); list.appendChild(li);
  });
  $('speed-ask').hidden = true; $('speed-result').hidden = false;
  global.scrollTo(0, 0);
  $('speed-result').querySelector('h2').focus({ preventScroll: true });
}

/* A new check starts at the two buttons again, unless the visitor opened
   every option: their settings stay in sight. */
function reset(){ last = null; if (mode() !== 'all') show('choose'); }
/* A photo with nothing chosen yet (dropped on the page, or a host's own
   button): show everything, as before the two buttons. */
function photoIn(){
  if (mode() === 'choose') show('all');
  else if (mode() === 'fast') show('fast', 'photo');
}
/* The hand drawing comes from the host page, as the report's pictures do;
   without it the plain pencil stays. */
function hostArt(){
  const url = (global.VAHINI_REPORT_ART || {}).holdRight, box = $('choose-fast-art');
  if (!box || typeof url !== 'string' || !/^\/(?!\/)[\w\-./%]+$/.test(url)) return;
  const img = doc.createElement('img'); img.src = url; img.alt = ''; img.decoding = 'async';
  img.addEventListener('load', () => { box.querySelector('.cc-pencil').replaceWith(img); });
}
/* The page opens on every option for a link that names one, and when the
   browser brought back an option chosen earlier that would now be hidden. */
function startsOpen(){
  const q = new URLSearchParams(global.location.search);
  if (['style', 'check', 'demo'].some((k) => q.has(k)) || q.get('options') === 'all' || global.location.hash === '#letter-style') return true;
  const on = (sel) => doc.querySelector(sel);
  return !!(on('input[name="write-lang"][value="te"]:checked') || on('input[name="letter-style"]:checked:not([value="unsure"])')
    || (on('#keep-pages') || {}).checked || ((on('#cs-text') || {}).value || '').trim());
}
function init(){
  if (!screen() || !$('check-choose')) return;
  $('speed-text').textContent = PASSAGE;
  show(startsOpen() ? 'all' : 'choose');
  hostArt();
  doc.addEventListener('click', (e) => {
    const b = e.target.closest && e.target.closest('[data-choose]');
    if (b){ e.preventDefault(); choose(b.dataset.choose); return; }
    // "Add your page" points at the upload, which the two buttons stand in for.
    const a = e.target.closest && e.target.closest('a[href="#start-check"]');
    if (a && mode() === 'choose'){ e.preventDefault(); toTop('check-choose'); }
  });
  $('speed-start').addEventListener('click', startTimer);
  $('speed-skip').addEventListener('click', () => { show('fast', 'photo'); toTop('start-check'); });
  $('speed-less').addEventListener('click', () => { last.count--; paint(); });
  $('speed-more').addEventListener('click', () => { last.count++; paint(); });
  // Two questions nobody has to answer; a second tap takes the answer back.
  // They stay in this open page and choose practice lines, nothing else.
  doc.querySelectorAll('#speed-ask [data-ask]').forEach((b) => b.addEventListener('click', () => {
    const on = b.getAttribute('aria-pressed') !== 'true';
    doc.querySelectorAll(`#speed-ask [data-ask="${b.dataset.ask}"]`).forEach((x) => x.setAttribute('aria-pressed', String(on && x === b)));
    last.answers[b.dataset.ask] = on ? b.dataset.say : '';
  }));
  $('speed-yes').addEventListener('click', result);
  $('speed-full').addEventListener('click', () => { if (last) last.done(); });
}
/* On DOMContentLoaded, before app.js reads the page's options. */
if (doc && doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', init);
else if (doc) init();

global.VahiniStart = { choose, mode, reset, photoIn, afterCheck, countWords, pageSkills, drills, stop: stopTimer, PASSAGE };
})(window);
