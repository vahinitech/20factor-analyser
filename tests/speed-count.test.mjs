// SPDX-License-Identifier: AGPL-3.0-only
// (c) 2026 Vahini Technologies.
// Counting the words of the one-minute test (frontend/src/app/speed-test.js,
// vahini-web#621): the words read from the page, lined up with the paragraph.
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { runSource } from './run-source.mjs';

const context = vm.createContext({ window: { document: null }, URLSearchParams });
runSource(context, 'frontend/src/app/speed-test.js');
const { countWords, pageSkills, PASSAGE } = context.window.VahiniStart;
const words = PASSAGE.split(' ');
const first = (n) => words.slice(0, n).join(' ');

for (const n of [3, 8, 14, 24, 40, words.length]) assert.equal(countWords(first(n)), n, `${n} words copied as they are`);
assert.equal(countWords('Every morning Ravi walks\nto school with his\nsister. They pass a\nsmall shop,'), 14, 'over four rows');
assert.equal(countWords('Evry mornin Ravi walks to scool with his sistr They pas a smal shop'), 14, 'misread or misspelt words still count');
assert.equal(countWords('Every morning Ravi walks school with his sister. They pass small shop,'), 14, 'a word the reader lost between two it read still counts');
assert.equal(countWords('Every morning Ravi walks to school with his sister. On the way they talk about the games'), 18, 'a skipped row is not counted as written');
assert.equal(countWords('Every morning Ravi walks to school with his sisxx'), 9, 'a last word read less surely counts');
assert.equal(countWords(PASSAGE + ' ' + PASSAGE), null, 'the paragraph twice is for the student to count');
assert.equal(countWords('The quick brown fox jumps over the lazy dog'), null, 'another text is not counted');
assert.equal(countWords(''), null);
assert.equal(countWords(null), null);
assert.equal(countWords('Every morning'), null, 'two words are too few to be sure');

// What the result says about the page.
context.window.VahiniPracticeSelect = { bandOf: (s) => (s >= 8.5 ? 'strong' : s >= 7 ? 'good' : s >= 4.5 ? 'dev' : 'focus') };
const plain = (o) => JSON.parse(JSON.stringify(o));
const f = (n, score, unmeasured) => ({ n, score, unmeasured });
assert.deepEqual(plain(pageSkills({ results: [f(1, 9), f(5, 5), f(7, 3), f(8, 2, true), f(18, 1)] }, { checked: true, spelling: [{}] })),
  { well: [1], work: [7, 5], spelling: true }, 'lowest first; not measured and readability left out');
assert.equal(pageSkills({ results: [] }, { checked: true, spelling: [] }).spelling, false, 'nothing found says nothing about spelling');
assert.equal(pageSkills(null, { checked: false, spelling: [{}] }).spelling, false);
console.log('speed count ok');
