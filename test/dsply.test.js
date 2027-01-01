'use strict';

// DSPLY: the opcode a PUB400-testing user asked for, since it's how they see
// results on a real IBM i screen. Not a DDS record format, so it yields a
// plain { message, responseField, length } object, not a screen.

const test = require('node:test');
const assert = require('node:assert/strict');

const { parseDds } = require('../src/dds');
const { parseRpgle } = require('../src/rpgle');
const { runProgram } = require('../src/interpreter');
const { cspec, dspec } = require('./cols');

function run(...lines) {
  const gen = runProgram(parseRpgle(lines.join('\n') + '\n'), parseDds(''));
  return { gen, screen: gen.next().value };
}

test('a quoted literal', () => {
  const { screen } = run(cspec('DSPLY', { factor2: "'HELLO'" }));
  assert.equal(screen.message, 'HELLO');
  assert.equal(screen.responseField, null);
});

test('a bare numeric literal', () => {
  const { screen } = run(cspec('DSPLY', { factor2: '42' }));
  assert.equal(screen.message, '42');
});

test('a character field', () => {
  const { screen } = run(dspec('MSG', 5, null, "'HI'"), cspec('DSPLY', { factor2: 'msg' }));
  assert.equal(screen.message, 'HI   ');
});

test('a numeric field shows no leading zero and no padding', () => {
  const { screen } = run(
    dspec('AMT', 9, 2),
    cspec('EVAL', { factor2: 'amt = 4.5' }),
    cspec('DSPLY', { factor2: 'amt' }),
  );
  assert.equal(screen.message, '4.50');
});

test('a negative numeric field drops the leading zero too', () => {
  const { screen } = run(
    dspec('AMT', 9, 2),
    cspec('EVAL', { factor2: 'amt = -0.01' }),
    cspec('DSPLY', { factor2: 'amt' }),
  );
  assert.equal(screen.message, '-.01');
});

test('an unknown field is an error not a crash', () => {
  assert.throws(() => run(cspec('DSPLY', { factor2: 'nope' })), /Unknown RPG variable/);
});

test('with a response field the program waits then resumes with it', () => {
  const { gen, screen } = run(
    dspec('RESP', 10),
    cspec('DSPLY', { factor2: "'Your name?'", result: 'RESP' }),
    cspec('DSPLY', { factor2: 'resp' }),
  );
  assert.equal(screen.message, 'Your name?');
  assert.equal(screen.responseField, 'RESP');
  assert.equal(screen.length, 10);
  const screen2 = gen.next({ values: { RESP: 'Bob' } }).value;
  assert.equal(screen2.message, 'Bob       ');
});

test('a blank numeric response reads as zero', () => {
  const { gen } = run(
    dspec('RESP', 5, 0),
    cspec('DSPLY', { factor2: "'?'", result: 'RESP' }),
    cspec('DSPLY', { factor2: 'resp' }),
  );
  const screen2 = gen.next({ values: { RESP: '   ' } }).value;
  assert.equal(screen2.message, '0');
});

test('leaving the response out of resume leaves the field unchanged', () => {
  const { gen } = run(
    dspec('RESP', 5, 0, '9'),
    cspec('DSPLY', { factor2: "'?'", result: 'RESP' }),
    cspec('DSPLY', { factor2: 'resp' }),
  );
  const screen2 = gen.next({ values: {} }).value;
  assert.equal(screen2.message, '9');
});

test('the program still ends normally after a DSPLY', () => {
  const { gen } = run(cspec('DSPLY', { factor2: "'bye'" }), cspec('EVAL', { factor2: '*inlr = *on' }));
  assert.equal(gen.next({ values: {} }).done, true);
});
