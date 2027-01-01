'use strict';

// MOVE/MOVEL: classic fixed-column digit/character shifting. Verified
// against a real PUB400.com IBM i (V7R5M0, CRTBNDRPG) rather than assumed
// from memory -- a 15-line RPG program with CR1/CR2 (10A, pre-filled
// 'XXXXXXXXXX') and NR1-NR4 (5P0/7P2, pre-filled 99999/123.45) ran MOVEL
// 'AB' CR1, MOVE 'AB' CR2, MOVEL 12 NR1, MOVE 12 NR2, MOVEL -12 NR3,
// MOVEL 67 NR4, then a DISK write; DSPPFM on the resulting record read
// back CR1=ABXXXXXXXX, CR2=XXXXXXXXAB, and (via %CHAR() of each numeric
// field) NR1=12999, NR2=99912, NR3=12999 (no minus sign), NR4=67123.45.
// Each confirms one of: MOVEL is left-adjusted, MOVE is right-adjusted,
// neither blank/zero-fills the positions factor 2 doesn't reach, a
// partial-width move doesn't touch the result's sign, and a numeric
// move shifts digit positions while ignoring the decimal point entirely.

const test = require('node:test');
const assert = require('node:assert/strict');

const { parseDds } = require('../src/dds');
const { parseRpgle } = require('../src/rpgle');
const { runProgram } = require('../src/interpreter');
const { cspec, dspec } = require('./cols');

// Runs lines and returns the closing DSPLY's displayed message -- %CHAR()'s
// view of the field, so a numeric result reads back with no padding.
function dsplyOf(...lines) {
  const gen = runProgram(parseRpgle(lines.join('\n') + '\n'), parseDds(''));
  return gen.next().value.message;
}

test('MOVEL is left-adjusted and does not blank-fill', () => {
  const msg = dsplyOf(
    dspec('CR1', 10, null, "'XXXXXXXXXX'"),
    cspec('MOVEL', { factor2: "'AB'", result: 'CR1' }),
    cspec('DSPLY', { factor2: 'cr1' }),
  );
  assert.equal(msg, 'ABXXXXXXXX');
});

test('MOVE is right-adjusted and does not blank-fill', () => {
  const msg = dsplyOf(
    dspec('CR2', 10, null, "'XXXXXXXXXX'"),
    cspec('MOVE', { factor2: "'AB'", result: 'CR2' }),
    cspec('DSPLY', { factor2: 'cr2' }),
  );
  assert.equal(msg, 'XXXXXXXXAB');
});

test('MOVEL with a longer factor 2 truncates its right end', () => {
  const msg = dsplyOf(
    dspec('DST', 5, null, "'.....'"),
    cspec('MOVEL', { factor2: "'ABCDEFGH'", result: 'DST' }),
    cspec('DSPLY', { factor2: 'dst' }),
  );
  assert.equal(msg, 'ABCDE');
});

test('MOVE with a longer factor 2 truncates its left end', () => {
  const msg = dsplyOf(
    dspec('DST', 5, null, "'.....'"),
    cspec('MOVE', { factor2: "'ABCDEFGH'", result: 'DST' }),
    cspec('DSPLY', { factor2: 'dst' }),
  );
  assert.equal(msg, 'DEFGH');
});

test('MOVEL from a character field', () => {
  const msg = dsplyOf(
    dspec('SRC', 2, null, "'AB'"),
    dspec('CR1', 10, null, "'XXXXXXXXXX'"),
    cspec('MOVEL', { factor2: 'src', result: 'CR1' }),
    cspec('DSPLY', { factor2: 'cr1' }),
  );
  assert.equal(msg, 'ABXXXXXXXX');
});

test('MOVEL does not zero-fill the untouched digits', () => {
  const msg = dsplyOf(
    dspec('NR1', 5, 0, '99999'),
    cspec('MOVEL', { factor2: '12', result: 'NR1' }),
    cspec('DSPLY', { factor2: 'nr1' }),
  );
  assert.equal(msg, '12999');
});

test('MOVE does not zero-fill the untouched digits', () => {
  const msg = dsplyOf(
    dspec('NR2', 5, 0, '99999'),
    cspec('MOVE', { factor2: '12', result: 'NR2' }),
    cspec('DSPLY', { factor2: 'nr2' }),
  );
  assert.equal(msg, '99912');
});

test("a partial move does not change the result's sign", () => {
  const msg = dsplyOf(
    dspec('NR3', 5, 0, '99999'),
    cspec('MOVEL', { factor2: '-12', result: 'NR3' }),
    cspec('DSPLY', { factor2: 'nr3' }),
  );
  assert.equal(msg, '12999'); // positive: the sign of -12 never reached the result
});

test("a full-width move does take factor 2's sign", () => {
  const msg = dsplyOf(
    dspec('NR3', 3, 0, '999'),
    cspec('MOVEL', { factor2: '-123', result: 'NR3' }),
    cspec('DSPLY', { factor2: 'nr3' }),
  );
  assert.equal(msg, '-123');
});

test('MOVEL ignores the decimal point entirely', () => {
  const msg = dsplyOf(
    dspec('NR4', 7, 2, '123.45'),
    cspec('MOVEL', { factor2: '67', result: 'NR4' }),
    cspec('DSPLY', { factor2: 'nr4' }),
  );
  assert.equal(msg, '67123.45');
});

test('MOVEL from a numeric field of different decimals', () => {
  // src's own 5-digit string ("00012") overwrites NR4's leftmost 5 of 7
  // digit positions, leaving its trailing two ("45") alone:
  // "00012" + "45" = "0001245", which at 2 decimals is 12.45.
  const msg = dsplyOf(
    dspec('SRC', 5, 0, '12'),
    dspec('NR4', 7, 2, '123.45'),
    cspec('MOVEL', { factor2: 'src', result: 'NR4' }),
    cspec('DSPLY', { factor2: 'nr4' }),
  );
  assert.equal(msg, '12.45');
});
