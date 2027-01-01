/* SPDX-License-Identifier: AGPL-3.0-only
   © 2026 Vahini Technologies. Contact: info@vahinitech.com.
   Distributed under GNU AGPL v3.0 only. Third-party notices: /THIRD-PARTY-NOTICES.md · SBOM: /sbom.spdx.json */
/* =========================================================================
   Pihu shows the buttons that matter (owner, 2026-10-25). On a first visit
   to the check page Pihu flies to five stops in turn: "I am", the photo
   button, "Print or cursive" (the letter style, English pages only), "Try a
   sample" and "Analyse". After the first report, two more:
   Print and the other view's link. At each stop the rest of the page dims
   and a short note says what the button does, with Next and Skip. Once per
   browser for each set; "Show me around" brings it back. Escape, Skip, a
   chosen photo or a new screen ends it, and so does a visitor who moves
   on: a click somewhere else on the page, or the lit button scrolled off
   the screen. With motion turned off Pihu appears beside each button
   without flying. It waits for the cookie card and never interrupts a
   visitor who is already busy.

   On the report it never takes the page away from the visitor. On a phone
   Print sits under the report, about five screens down; the tour used to
   scroll there 1.2 seconds after the report appeared and then stayed open
   for good, which also held back "How was the report?" (vahini-web#472).
   Now it waits until the visitor has scrolled to Print themselves.

   Pihu is the drawings library's original bird, from the host's map: the
   cut layers (window.VAHINI_GUIDE_ART: body, wingBack, wingFront) so the
   wings beat from the shoulders, else the whole bird
   (window.VAHINI_REPORT_ART.tip). Only motion is added. Same-site paths
   only, as for the report's pictures. Nothing is sent.
   ========================================================================= */
(function (global) {
'use strict';
const doc = global.document;
const KEYS = { check: 'vahini_guide_check', report: 'vahini_guide_report' };
const FLY_MS = 900;
const SAME_SITE = /^\/(?!\/)[\w\-./%]+$/;

const visible = (sel) => { const el = doc.querySelector(sel); return !!(el && el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden'); };
const still = () => !!(global.matchMedia && global.matchMedia('(prefers-reduced-motion: reduce)').matches);

function stops(kind){
  if (kind === 'report'){
    const student = global.VahiniReport && global.VahiniReport.audience && global.VahiniReport.audience() === 'student';
    return [
      { sel: '#print-report', title: 'Your report is ready', text: 'Print it, or share the PDF on WhatsApp.' },
      student
        ? { sel: '#view-switch', title: 'For the grown-ups', text: 'The full report for parents and teachers.' }
        : { sel: '#view-switch', title: 'For the child', text: 'Show them the student view of their own writing.' },
    ].filter((s) => visible(s.sel));
  }
  return [
    { sel: '#who-bar', title: 'Hello! I am Pihu.', text: 'Tell us who is checking. A student gets a report made for them.' },
    { sel: visible('#take-photo') ? '#take-photo' : '#choose-photo', title: 'Add one page', text: 'A photo of four to six lines of writing.' },
    // The letter style taught at school sits in the folded "Optional" row
    // (#359), where few find it (owner, 2026-11-05). English pages only:
    // the styles are hidden for Telugu, and then so is this stop.
    { sel: '#page-opts > summary', title: 'Print or cursive?', text: 'Pick the style your school teaches. Not sure is fine: we find it from the page.', when: () => { const ls = doc.querySelector('#letter-style'); return !!ls && !ls.hidden; } },
    { sel: '#try-sample', title: 'No page handy?', text: 'Try our sample page first.' },
    { sel: '#go-process', title: 'Then press here', text: 'Your report usually comes in 5 to 20 seconds.' },
  ].filter((s) => visible(s.sel) && (!s.when || s.when()));
}

function seen(kind){ try{ return global.localStorage.getItem(KEYS[kind]) === '1'; }catch(_e){ return true; } }
function remember(kind){ try{ global.localStorage.setItem(KEYS[kind], '1'); }catch(_e){ /* this visit only */ } }

function bird(){
  const layers = global.VAHINI_GUIDE_ART || {};
  const whole = (global.VAHINI_REPORT_ART || {}).tip;
  const el = doc.createElement('div'); el.className = 'pg-bird'; el.setAttribute('aria-hidden', 'true');
  const img = (src, cls) => { const i = doc.createElement('img'); i.src = src; i.alt = ''; i.className = cls; i.decoding = 'async'; el.appendChild(i); };
  if ([layers.body, layers.wingBack, layers.wingFront].every((u) => typeof u === 'string' && SAME_SITE.test(u))){
    img(layers.wingBack, 'pg-wb'); img(layers.body, 'pg-body'); img(layers.wingFront, 'pg-wf');
    el.classList.add('pg-bird--layers');
  } else if (typeof whole === 'string' && SAME_SITE.test(whole)){
    img(whole, 'pg-body');
  } else return null;
  return el;
}

let open = null;   // the running guide

function close(done){
  if (!open) return;
  const g = open; open = null;
  global.cancelAnimationFrame(g.frame);
  global.removeEventListener('resize', g.place);
  global.removeEventListener('scroll', g.place, true);
  doc.removeEventListener('keydown', g.key, true);
  doc.removeEventListener('click', g.away, true);
  doc.removeEventListener('change', g.picked, true);
  if (done) remember(g.kind);
  g.root.remove();
}

function start(kind){
  close(false);
  const list = stops(kind);
  if (!list.length) return false;
  const root = doc.createElement('div'); root.id = 'pihu-guide'; root.className = 'pg on';
  const ring = doc.createElement('div'); ring.className = 'pg-ring';
  const say = doc.createElement('div'); say.className = 'pg-say';
  say.setAttribute('role', 'dialog'); say.setAttribute('aria-labelledby', 'pg-title'); say.setAttribute('aria-describedby', 'pg-text');
  say.innerHTML = '<p class="pg-n"></p><h2 id="pg-title"></h2><p id="pg-text"></p>'
    + '<div class="pg-act"><button type="button" class="pg-skip">Skip</button><button type="button" class="pg-next">Next</button></div>';
  const pihu = bird();
  root.append(ring, say);
  if (pihu) root.appendChild(pihu);
  doc.body.appendChild(root);

  const g = { kind, root, frame: 0, at: null, i: -1, shown: false, since: Date.now() };
  open = g;
  const size = () => (global.innerWidth < 560 ? 64 : 84);
  function perch(r){
    const s = size();
    return { x: Math.max(4, Math.min(global.innerWidth - s - 4, r.right - s * 0.55)) + global.scrollX, y: r.top + global.scrollY - s * 0.8 };
  }
  function put(p){ if (pihu){ pihu.style.width = size() + 'px'; pihu.style.transform = `translate(${p.x}px, ${p.y}px)`; } g.at = p; }
  function fly(to){
    if (!pihu) return;
    const from = g.at;
    if (!from || still()){ put(to); return; }
    const top = Math.min(from.y, to.y) - 120;
    const ctl = { x: (from.x + to.x) / 2, y: top };
    const t0 = global.performance.now();
    pihu.classList.add('is-flying');
    global.cancelAnimationFrame(g.frame);
    const step = (now) => {
      if (open !== g) return;
      const t = Math.min(1, (now - t0) / FLY_MS), e = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
      const a = 1 - e;
      put({ x: a * a * from.x + 2 * a * e * ctl.x + e * e * to.x, y: a * a * from.y + 2 * a * e * ctl.y + e * e * to.y });
      if (t < 1) g.frame = global.requestAnimationFrame(step);
      else { pihu.classList.remove('is-flying'); put(to); }
    };
    g.frame = global.requestAnimationFrame(step);
  }
  g.place = function (){
    if (open !== g) return;
    const s = list[g.i], el = doc.querySelector(s.sel);
    if (!el){ close(false); return; }
    const r = el.getBoundingClientRect();
    // Once the lit button has been on screen, a visitor who scrolls it off
    // (or a button that goes away) has moved on: the guide ends, as seen.
    if (r.width > 0 && r.bottom > 0 && r.top < global.innerHeight) g.shown = true;
    else if (g.shown){ close(true); return; }
    Object.assign(ring.style, { left: r.left + global.scrollX - 8 + 'px', top: r.top + global.scrollY - 8 + 'px', width: r.width + 16 + 'px', height: r.height + 16 + 'px' });
    const w = Math.min(300, global.innerWidth - 32), h = say.offsetHeight || 160;
    const below = r.bottom + 18 + h < global.innerHeight || r.top - 18 - h < 0;
    say.style.width = w + 'px';
    say.style.left = Math.max(16, Math.min(global.innerWidth - w - 16, r.left)) + global.scrollX + 'px';
    say.style.top = (below ? r.bottom + 18 : r.top - 18 - h) + global.scrollY + 'px';
    if (pihu && !pihu.classList.contains('is-flying')) put(perch(r));
  };
  function go(i){
    if (i >= list.length){ close(true); return; }
    g.i = i; g.shown = false; g.since = Date.now();
    const s = list[i], el = doc.querySelector(s.sel);
    if (!el){ go(i + 1); return; }
    el.scrollIntoView({ block: 'center', behavior: still() ? 'auto' : 'smooth' });
    say.querySelector('.pg-n').textContent = `${i + 1} of ${list.length}`;
    say.querySelector('#pg-title').textContent = s.title;
    say.querySelector('#pg-text').textContent = s.text;
    say.querySelector('.pg-next').textContent = i === list.length - 1 ? 'Done' : 'Next';
    global.setTimeout(() => {
      if (open !== g || g.i !== i) return;
      g.place();
      fly(perch(el.getBoundingClientRect()));
      say.querySelector('.pg-next').focus({ preventScroll: true });
    }, still() ? 0 : 350);
  }
  g.key = (e) => { if (e.key === 'Escape'){ e.stopPropagation(); close(true); } };
  g.picked = (e) => { if (e.target && /^(file|camera)-input$/.test(e.target.id)) close(true); };
  // A click anywhere but the note, the lit button or the cookie card: the
  // visitor is doing something else. The click itself goes through.
  g.away = (e) => {
    const t = e.target, lit = doc.querySelector(list[g.i].sel);
    if (!t || !t.closest || say.contains(t) || (lit && lit.contains(t)) || t.closest(COOKIE_CARD)) return;
    close(true);
  };
  say.querySelector('.pg-next').addEventListener('click', () => go(g.i + 1));
  say.querySelector('.pg-skip').addEventListener('click', () => close(true));
  global.addEventListener('resize', g.place);
  global.addEventListener('scroll', g.place, true);
  doc.addEventListener('keydown', g.key, true);
  doc.addEventListener('change', g.picked, true);
  // Not the click that opened the guide ("Show me around").
  global.setTimeout(() => { if (open === g) doc.addEventListener('click', g.away, true); }, 0);
  // Pihu flies in from the left edge to the first stop.
  if (pihu) put({ x: global.scrollX - size(), y: global.scrollY + global.innerHeight * 0.25 });
  go(0);
  return true;
}

const onScreen = (id) => { const s = doc.getElementById(id); return !!(s && s.classList.contains('on')); };
/* It never interrupts: a visitor who has already clicked, tapped or typed
   since the page or the report appeared is busy, so the guide waits for
   another visit (or "Show me around"). The site's cookie card comes first
   on a first visit: the guide waits until it is answered (the host keeps
   body.cc-open while it shows), and answering it does not count as busy. */
const COOKIE_CARD = '#vt-cc';
let touchedAt = 0;
['pointerdown', 'keydown'].forEach((t) => doc.addEventListener(t, (e) => {
  if (!(e.target && e.target.closest && e.target.closest(COOKIE_CARD))) touchedAt = Date.now();
}, true));
const idleSince = (t0) => touchedAt < t0;
const cookieCard = () => doc.body.classList.contains('cc-open');
const otherPopup = () => onScreen('vgate') || onScreen('vfb-ov') || (doc.getElementById('report-feedback') && !doc.getElementById('report-feedback').hidden);
/* The first stop is whole on the screen, so the guide can start without
   moving the page more than a nudge. */
function firstStopOnScreen(kind){
  const s = stops(kind)[0], el = s && doc.querySelector(s.sel);
  if (!el) return false;
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.top >= 0 && r.bottom <= global.innerHeight;
}
/* Starts `kind` once the visitor has scrolled to its first stop and
   stopped there. One wait at a time: a new report replaces the last one's. */
const REST_MS = 250;
let waiting = null;
function stopWaiting(){
  if (!waiting) return;
  global.clearTimeout(waiting.timer);
  global.removeEventListener('scroll', waiting.onScroll, true);
  waiting = null;
}
function whenReached(kind, screen){
  stopWaiting();
  const w = { timer: 0 };
  const rest = () => {
    if (waiting !== w) return;
    if (!onScreen(screen) || seen(kind)){ stopWaiting(); return; }
    if (open || otherPopup() || cookieCard() || !firstStopOnScreen(kind)) return;
    stopWaiting();
    start(kind);
  };
  w.onScroll = () => { global.clearTimeout(w.timer); w.timer = global.setTimeout(rest, REST_MS); };
  waiting = w;
  global.addEventListener('scroll', w.onScroll, true);
}
/* Starts `kind` after `ms` on an idle page, once the cookie card is answered.
   With `stay`, only where the visitor already is: a first stop further down
   the page waits until they scroll to it. */
function whenFree(kind, screen, ms, stay){
  const t0 = Date.now();
  const tryStart = () => {
    if (open || !onScreen(screen) || !idleSince(t0) || otherPopup()) return;
    if (cookieCard()){ global.setTimeout(tryStart, 500); return; }
    if (stay && !firstStopOnScreen(kind)){ whenReached(kind, screen); return; }
    start(kind);
  };
  const afterCard = () => (cookieCard() ? global.setTimeout(afterCard, 500) : global.setTimeout(tryStart, ms));
  afterCard();
}

/* After a report is on screen (app.js): the two stops, once per browser,
   without scrolling the visitor away from the report they came for. */
function report(){
  stopWaiting();
  if (seen('report')) return;
  whenFree('report', 'screen-report', 1200, true);
}

function init(){
  const again = doc.getElementById('guide-again');
  if (again) again.addEventListener('click', (e) => { e.preventDefault(); start('check'); });
  const againReport = doc.getElementById('guide-again-report');
  if (againReport) againReport.addEventListener('click', (e) => { e.preventDefault(); start('report'); });
  if (!doc.getElementById('who-bar') || seen('check')) return;
  // A family sent to the letter styles (#letter-style or ?check=cursive, the
  // site's cursive links) came to pick one: the tour would scroll them away. It waits for
  // their next visit, and "Show me around" still starts it.
  if (global.location.hash === '#letter-style' || new URLSearchParams(global.location.search).get('check') === 'cursive') return;
  // The two buttons need no tour; it starts by itself only on the page with
  // every option ("More options").
  if (!visible('#who-bar')) return;
  whenFree('check', 'screen-upload', 900);
}
if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', init);
else init();

/* A new screen ends the guide; the visitor has moved on, so it counts as seen. */
global.VahiniGuide = { start, close: () => close(true), report, isOpen: () => !!open, stops,
  // How long the stop on screen has gone unanswered, in ms (0 with no guide).
  waited: () => (open ? Date.now() - open.since : 0) };
})(window);
