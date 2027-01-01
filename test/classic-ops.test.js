'use strict';

// The classic fixed-form ops a PUB400-testing user asked for: SETON/SETOF,
// Z-ADD, ADD/SUB/MULT. (DIV/MVR were already covered in interpreter.test.js.)
// Each program ends with EXFMT against an all-output record format so the
// result can be read back as rendered screen text.

const test = require('node:test');
const assert = require('node:assert/strict');

const { parseDds } = require('../src/dds');
const { parseRpgle } = require('../src/rpgle');
const { runProgram } = require('../src/interpreter');
const { cspec, dspfLine, dds } = require('./cols');

const DDS = dds(
  dspfLine('R', 'REC'),
  dspfLine('', 'A', 7, '', 2, '', 3, 2),
  dspfLine('', 'B', 7, '', 2, '', 3, 15),
  dspfLine('', 'RESULT', 9, '', 2, '', 3, 28),
);

const FSPEC = '     FREC       CF   E             WORKSTN';

function fields(...cspecs) {
  const src = [FSPEC, ...cspecs, cspec('EXFMT', { factor2: 'REC' })].join('\n') + '\n';
  const gen = runProgram(parseRpgle(src), parseDds(DDS));
  const screen = gen.next().value;
  return screen.fields.map((f) => f.text);
}

test('ADD', () => {
  const [, , result] = fields(
    cspec('EVAL', { factor2: 'a = 1.5' }),
    cspec('EVAL', { factor2: 'b = 2.75' }),
    cspec('ADD', { factor1: 'a', factor2: 'b', result: 'result' }),
  );
  assert.equal(result, '0000004.25');
});

test('ADD with a blank factor1 accumulates into the result field', () => {
  const [, , result] = fields(
    cspec('EVAL', { factor2: 'result = 5' }),
    cspec('EVAL', { factor2: 'b = 3' }),
    cspec('ADD', { factor2: 'b', result: 'result' }),
  );
  assert.equal(result, '0000008.00');
});

test('SUB', () => {
  const [, , result] = fields(
    cspec('EVAL', { factor2: 'a = 5' }),
    cspec('EVAL', { factor2: 'b = 1.5' }),
    cspec('SUB', { factor1: 'a', factor2: 'b', result: 'result' }),
  );
  assert.equal(result, '0000003.50');
});

test('SUB with a blank factor1', () => {
  const [, , result] = fields(
    cspec('EVAL', { factor2: 'result = 10' }),
    cspec('EVAL', { factor2: 'b = 4' }),
    cspec('SUB', { factor2: 'b', result: 'result' }),
  );
  assert.equal(result, '0000006.00');
});

test('MULT', () => {
  const [, , result] = fields(
    cspec('EVAL', { factor2: 'a = 2.5' }),
    cspec('EVAL', { factor2: 'b = 4' }),
    cspec('MULT', { factor1: 'a', factor2: 'b', result: 'result' }),
  );
  assert.equal(result, '0000010.00');
});

test('MULT with a blank factor1', () => {
  const [, , result] = fields(
    cspec('EVAL', { factor2: 'result = 3' }),
    cspec('EVAL', { factor2: 'b = 3' }),
    cspec('MULT', { factor2: 'b', result: 'result' }),
  );
  assert.equal(result, '0000009.00');
});

test('a literal factor works too', () => {
  const [, , result] = fields(
    cspec('EVAL', { factor2: 'a = 1' }),
    cspec('ADD', { factor1: 'a', factor2: '41.5', result: 'result' }),
  );
  assert.equal(result, '0000042.50');
});

test('Z-ADD a literal', () => {
  const [, , result] = fields(cspec('Z-ADD', { factor2: '123.45', result: 'result' }));
  assert.equal(result, '0000123.45');
});

test('Z-ADD overwrites whatever was there before', () => {
  const [, , result] = fields(
    cspec('EVAL', { factor2: 'result = 999' }),
    cspec('Z-ADD', { factor2: '1', result: 'result' }),
  );
  assert.equal(result, '0000001.00');
});

test('Z-ADD a field', () => {
  const [, , result] = fields(
    cspec('EVAL', { factor2: 'a = 7.1' }),
    cspec('Z-ADD', { factor2: 'a', result: 'result' }),
  );
  assert.equal(result, '0000007.10');
});

test('SETON turns on the named indicator', () => {
  const [, , result] = fields(
    cspec('SETON', { hi: '55' }),
    cspec('IF', { factor2: '*in55 = *on' }),
    cspec('EVAL', { factor2: 'result = 1' }),
    cspec('ELSE'),
    cspec('EVAL', { factor2: 'result = 2' }),
    cspec('ENDIF'),
  );
  assert.equal(result, '0000001.00');
});

test('SETOF turns it back off', () => {
  const [, , result] = fields(
    cspec('EVAL', { factor2: '*in55 = *on' }),
    cspec('SETOF', { hi: '55' }),
    cspec('IF', { factor2: '*in55 = *on' }),
    cspec('EVAL', { factor2: 'result = 1' }),
    cspec('ELSE'),
    cspec('EVAL', { factor2: 'result = 2' }),
    cspec('ENDIF'),
  );
  assert.equal(result, '0000002.00');
});

test('SETON can set all three indicator slots at once', () => {
  const [, , result] = fields(
    cspec('SETON', { hi: '10', lo: '20', eq: '30' }),
    cspec('IF', { factor2: '*in10 = *on and *in20 = *on and *in30 = *on' }),
    cspec('EVAL', { factor2: 'result = 1' }),
    cspec('ELSE'),
    cspec('EVAL', { factor2: 'result = 2' }),
    cspec('ENDIF'),
  );
  assert.equal(result, '0000001.00');
});

test('SETON LR turns on *INLR', () => {
  const [, , result] = fields(
    cspec('SETON', { eq: 'LR' }),
    cspec('IF', { factor2: '*inlr = *on' }),
    cspec('EVAL', { factor2: 'result = 1' }),
    cspec('ELSE'),
    cspec('EVAL', { factor2: 'result = 2' }),
    cspec('ENDIF'),
  );
  assert.equal(result, '0000001.00');
});

test('SETOF LR turns it back off', () => {
  const [, , result] = fields(
    cspec('EVAL', { factor2: '*inlr = *on' }),
    cspec('SETOF', { eq: 'LR' }),
    cspec('IF', { factor2: '*inlr = *on' }),
    cspec('EVAL', { factor2: 'result = 1' }),
    cspec('ELSE'),
    cspec('EVAL', { factor2: 'result = 2' }),
    cspec('ENDIF'),
  );
  assert.equal(result, '0000002.00');
});
