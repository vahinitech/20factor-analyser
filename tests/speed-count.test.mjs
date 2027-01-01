// SPDX-License-Identifier: AGPL-3.0-only
// (c) 2026 Vahini Technologies.
// Counting the words of the one-minute test (frontend/src/app/speed-test.js,
// vahini-web#621): the words read from the page, lined up with the paragraph.
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { runSource } from './run-source.mjs';

const context = vm.createContext({ window: { document: null }, URLSearchParams });
runSource('frontend/src/app/speed-test.js', context);
const { countWords, pageSkills, drills, PASSAGE } = context.window.VahiniStart;
const words = PASSAGE.split(' ');
const first = (n) => words.slice(0, n).join(' ');

for (const n of [3, 8, 14, 24, 40, words.length]) assert.equal(countWords(first(n)), n, `${n} words copied as they are`);
assert.equal(countWords('Every morning Ravi walks\nto school with his\nsister. They pass a\nsmall shop,'), 14, 'over four rows');
assert.equal(countWords('Evry mornin Ravi walks to scool with his sistr They pas a smal shop'), 14, 'misread or misspelt words still count');
assert.equal(countWords('Every morning Ravi walks school with his sister. They pass small shop,'), 14, 'a word the reader lost between two it read still counts');
assert.equal(countWords('Every morning Ravi walks to school with his sister. On the way they talk about the games'), 17, 'a skipped row is not counted as written');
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

// What to practise, from the count, the page and the two answers.
const lead = (...a) => plain(drills(...a)).map((d) => d[0]);
assert.deepEqual(lead(14, []), ['One sentence, three times.', 'Hold the pencil gently.'], 'clear, fewer words');
assert.deepEqual(lead(14, [7]), ['Sit letters on the line.', 'One sentence, three times.', 'Hold the pencil gently.'], 'a skill to practise, fewer words');
assert.deepEqual(lead(30, [1, 7]), ['Make your letters clear.', 'Slow down a little.', 'Hold the pencil gently.'], 'a skill to practise, many words');
assert.deepEqual(lead(24, []), ['Write a longer piece.', 'Hold the pencil gently.'], 'clear, many words');
assert.deepEqual(lead(14, [], { press: 'yes', time: 'yes' }), ['One sentence, three times.', 'Look less, write more.', 'Press a little lighter.'], 'the answers choose lines');
assert.deepEqual(lead(14, [], { press: 'no', time: 'no' }), lead(14, []), 'no is the same as skipping');
for (const n of [5, 24, 52]) for (const w of [[], [1], [5], [7], [8]]) for (const a of [{}, { press: 'yes', time: 'yes' }]) {
  const text = plain(drills(n, w, a)).flat().join(' ');
  assert.doesNotMatch(text, /as fast as|you are slow|pain will|faster than/i);
  assert.match(text, /Stop if it hurts\.$/, 'always ends with when to stop');
}
console.log('speed count ok');
