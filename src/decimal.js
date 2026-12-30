/**
 * src/decimal.js
 * ─────────────────────────────────────────────────────────────────
 * An exact fixed-point decimal, backed by BigInt (native, no dependency,
 * arbitrary precision). Packed/zoned/bindec fields need this because real
 * RPG fixed-point math never passes through a binary float: `19.99 * 100`
 * is legitimately `1998.9999999999998` in float64, so assigning that to a
 * packed(9:2) field truncates to 19.98, a cent short. +, -, and * here are
 * always exact (BigInt has no precision ceiling); only / can produce a
 * non-terminating decimal, so it picks a generous but bounded number of
 * extra digits (DIV_EXTRA_SCALE) and trims trailing zeros afterward, the
 * way a terminating division like 1/4 naturally lands on "0.25" instead of
 * "0.2500000...0".
 *
 * Sign is tracked separately from the magnitude, not folded into a signed
 * BigInt: BigInt has no negative zero (-0n === 0n), but packed decimal's
 * sign nibble is independent of its magnitude, so -0.001 truncated to 2
 * decimal places is -0.00, not 0.00 (same as Python's decimal.Decimal; see
 * expr.py's as_decimal) -- and %CHAR's leading-zero drop then shows that
 * as "-.00", distinct from ".00".
 *
 * Mirrors the Python port's use of decimal.Decimal; tools/parity checks
 * the two agree.
 */

'use strict';

const DIV_EXTRA_SCALE = 34; // generous for ordinary money math; see src/expr.js's own note on %CHAR(1/3)

// What a number looks like as plain decimal text: an optional sign, digits
// and an optional exponent, no scientific notation. String(1e21) is
// "1e+21"; this turns that into "1000000000000000000000".
function toPlainText(text) {
  const m = /^([+-]?)(\d*)\.?(\d*)e([+-]?\d+)$/i.exec(text);
  if (!m) return text;
  const [, sign, intPart, fracPart, expStr] = m;
  const exp = parseInt(expStr, 10);
  const digits = intPart + fracPart;
  const point = intPart.length + exp;
  let plain;
  if (point <= 0) plain = '0.' + '0'.repeat(-point) + digits;
  else if (point >= digits.length) plain = digits + '0'.repeat(point - digits.length);
  else plain = digits.slice(0, point) + '.' + digits.slice(point);
  return sign + plain;
}

class Dec {
  // value = (negative ? -1 : 1) * magnitude / 10^scale.
  // magnitude is a non-negative BigInt; scale is a non-negative integer.
  constructor(negative, magnitude, scale) {
    this.negative = negative;
    this.magnitude = magnitude;
    this.scale = scale;
  }

  static zero(scale = 0) { return new Dec(false, 0n, scale); }

  // A whole-number Dec from a BigInt -- DIV's quotient, exact however
  // large, not a float64 approximation of it.
  static fromBigInt(n) {
    return new Dec(n < 0n, n < 0n ? -n : n, 0);
  }

  // Parses exact decimal text straight from source digits -- no float
  // detour, so a literal like 0.29 is exact from the moment it's read.
  static fromText(text) {
    const t = toPlainText(text.trim());
    const m = /^([+-]?)(\d*)\.?(\d*)$/.exec(t);
    if (!m || (!m[2] && !m[3])) throw new Error(`${JSON.stringify(text)} is not a number`);
    const [, sign, intPart, fracPart] = m;
    const magnitude = BigInt((intPart || '0') + fracPart);
    return new Dec(sign === '-' && magnitude !== 0n, magnitude, fracPart.length);
  }

  // A float, converted through its own shortest round-trip text (what
  // someone actually typed, or what the last float64 operation actually
  // produced) -- not re-derived digit by digit from the binary value.
  static fromNumber(n) {
    if (!Number.isFinite(n)) throw new Error('not a finite number');
    return Dec.fromText(String(n));
  }

  isZero() { return this.magnitude === 0n; }
  isNegative() { return this.negative; }
  neg() { return this.isZero() ? this : new Dec(!this.negative, this.magnitude, this.scale); }
  abs() { return new Dec(false, this.magnitude, this.scale); }

  // Same value, scale widened to at least `scale` (padding with zero
  // digits -- always exact, never loses anything).
  widenTo(scale) {
    if (scale <= this.scale) return this;
    return new Dec(this.negative, this.magnitude * 10n ** BigInt(scale - this.scale), scale);
  }

  // Drops trailing zero digits, down to floorScale, so a division that
  // happens to terminate (1/4) reads as "0.25", not "0.2500...0".
  trimmed(floorScale = 0) {
    let { magnitude, scale } = this;
    while (scale > floorScale && magnitude % 10n === 0n) {
      magnitude /= 10n;
      scale -= 1;
    }
    return new Dec(this.negative && magnitude !== 0n, magnitude, scale);
  }

  _signedAt(scale) {
    const w = this.widenTo(scale);
    return w.negative ? -w.magnitude : w.magnitude;
  }

  add(other) {
    const scale = Math.max(this.scale, other.scale);
    const sum = this._signedAt(scale) + other._signedAt(scale);
    return new Dec(sum < 0n, sum < 0n ? -sum : sum, scale);
  }

  sub(other) { return this.add(other.neg()); }

  mul(other) {
    return new Dec(this.negative !== other.negative, this.magnitude * other.magnitude, this.scale + other.scale);
  }

  div(other) {
    if (other.isZero()) throw new Error('Division by zero');
    const resultScale = Math.max(this.scale, other.scale) + DIV_EXTRA_SCALE;
    // a/10^as / (b/10^bs) at `resultScale` decimal places:
    // round( a * 10^(bs + resultScale) / (b * 10^as) )
    const num = this.magnitude * 10n ** BigInt(other.scale + resultScale);
    const den = other.magnitude * 10n ** BigInt(this.scale);
    let q = num / den;
    if ((num % den) * 2n >= den) q += 1n; // round half up on the last computed digit
    return new Dec(this.negative !== other.negative, q, resultScale).trimmed();
  }

  // Truncates (mode 'down') or half-adjusts (mode 'half-up', away from
  // zero -- RPG's half-adjust, same as the old float path's
  // copysign(floor(abs(n)*f+0.5), n)) to `dec` decimal places. The sign is
  // kept even if the magnitude truncates to zero (-0.001 at 2dp is -0.00,
  // not 0.00 -- see the module docstring).
  quantize(dec, mode) {
    if (dec >= this.scale) return this.widenTo(dec);
    const divisor = 10n ** BigInt(this.scale - dec);
    let q = this.magnitude / divisor;
    if (mode === 'half-up' && (this.magnitude % divisor) * 2n >= divisor) q += 1n;
    return new Dec(this.negative, q, dec);
  }

  // The exact quotient of this/other, truncated toward zero, as a BigInt
  // -- RPG's DIV opcode and %DIV/%REM need the whole-number quotient
  // exactly, not a rounded approximation of one computed via div().
  quotientTruncated(other) {
    if (other.isZero()) throw new Error('Division by zero');
    const scale = Math.max(this.scale, other.scale);
    return this._signedAt(scale) / other._signedAt(scale); // BigInt / truncates toward zero
  }

  cmp(other) {
    const scale = Math.max(this.scale, other.scale);
    const a = this._signedAt(scale), b = other._signedAt(scale);
    return a < b ? -1 : a > b ? 1 : 0;
  }

  toNumber() { return Number(this.toString()); }

  // Plain decimal text, exactly `scale` digits after the point (never
  // scientific notation) -- a packed(9:2) field showing 29 still reads
  // "29.00", keeping its declared decimal positions.
  toString() {
    let digits = this.magnitude.toString();
    const sign = this.negative ? '-' : '';
    if (this.scale === 0) return sign + digits;
    if (digits.length <= this.scale) digits = '0'.repeat(this.scale - digits.length + 1) + digits;
    const intPart = digits.slice(0, digits.length - this.scale);
    const fracPart = digits.slice(digits.length - this.scale);
    return sign + intPart + '.' + fracPart;
  }
}

// Coerces any value (Dec, boolean, number, or numeric-looking string) to
// an exact Dec, the way a packed/zoned field holds it -- the one place a
// value crosses from "whatever the interpreter was holding" into "exact
// decimal", whether that's an assignment or a BIF argument. Throws for
// anything that isn't a number (NaN, Infinity, non-numeric text); callers
// that need a friendlier message catch and rephrase it.
Dec.from = function from(v) {
  if (v instanceof Dec) return v;
  if (typeof v === 'boolean') return Dec.fromText(v ? '1' : '0');
  if (typeof v === 'number') {
    if (!Number.isFinite(v)) throw new Error('not a number');
    return Dec.fromNumber(v);
  }
  if (typeof v === 'string') return Dec.fromText(v);
  throw new Error('not a number');
};

module.exports = { Dec, toPlainText };
