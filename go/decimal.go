package rpgle

import (
	"fmt"
	"math"
	"math/big"
	"regexp"
	"strconv"
	"strings"
)

// decimal.go
// ─────────────────────────────────────────────────────────────────
// An exact fixed-point decimal, backed by math/big.Int (standard
// library, no dependency -- the project's ports stay dependency-free
// on purpose; see docs/PUBLISHING.md). Packed/zoned/bindec fields need
// this because real RPG fixed-point math never passes through a
// binary float: 19.99 * 100 is legitimately 1998.9999999999998 in
// float64, so assigning that to a packed(9:2) field truncates to
// 19.98, a cent short. +, -, and * here are always exact (big.Int has
// no precision ceiling); only / can produce a non-terminating
// decimal, so it computes a bounded number of extra digits and trims
// trailing zeros afterward.
//
// Sign is tracked separately from the magnitude, not folded into a
// signed big.Int: a packed decimal's sign nibble is independent of
// its magnitude, so -0.001 truncated to 2 decimal places is -0.00,
// not 0.00 (same as Python's decimal.Decimal and the JS port's Dec;
// see decFromBigInt and Quantize).
//
// Mirrors the Python port's use of decimal.Decimal and the JS port's
// src/decimal.js; tools/parity checks all three agree.
type Dec struct {
	Negative  bool
	Magnitude *big.Int // always non-negative
	Scale     int      // non-negative; value = (-1)^Negative * Magnitude / 10^Scale
}

const divExtraScale = 34 // generous for ordinary money math; see bifDec's own note on %CHAR(1/3)

var bigTen = big.NewInt(10)

func bigPow10(n int) *big.Int {
	return new(big.Int).Exp(bigTen, big.NewInt(int64(n)), nil)
}

func decZero(scale int) Dec { return Dec{Magnitude: big.NewInt(0), Scale: scale} }

// decFromBigInt makes a whole-number Dec from a big.Int -- DIV's quotient,
// exact however large, not a float64 approximation of it.
func decFromBigInt(n *big.Int) Dec {
	neg := n.Sign() < 0
	mag := new(big.Int).Abs(n)
	return Dec{Negative: neg, Magnitude: mag, Scale: 0}
}

// decimalText is what a number looks like as plain decimal text, after any
// exponent is folded in: an optional sign, digits, and an optional decimal
// point, never scientific notation.
var decimalText = regexp.MustCompile(`^([+-]?)(\d*)\.?(\d*)$`)

// toPlainDecimalText turns exponential text ("1e+21") into plain digits
// ("1000000000000000000000"); anything without an exponent passes through.
func toPlainDecimalText(text string) string {
	m := expText.FindStringSubmatch(text)
	if m == nil {
		return text
	}
	sign, intPart, fracPart, expStr := m[1], m[2], m[3], m[4]
	exp, _ := strconv.Atoi(expStr)
	digits := intPart + fracPart
	point := len(intPart) + exp
	var plain string
	switch {
	case point <= 0:
		plain = "0." + strings.Repeat("0", -point) + digits
	case point >= len(digits):
		plain = digits + strings.Repeat("0", point-len(digits))
	default:
		plain = digits[:point] + "." + digits[point:]
	}
	return sign + plain
}

var expText = regexp.MustCompile(`(?i)^([+-]?)(\d*)\.?(\d*)e([+-]?\d+)$`)

// DecFromText parses exact decimal text straight from source digits -- no
// float detour, so a literal like 0.29 is exact from the moment it's read.
func DecFromText(text string) (Dec, error) {
	t := toPlainDecimalText(strings.TrimSpace(text))
	m := decimalText.FindStringSubmatch(t)
	if m == nil || (m[2] == "" && m[3] == "") {
		return Dec{}, fmt.Errorf("%q is not a number", text)
	}
	sign, intPart, fracPart := m[1], m[2], m[3]
	digits := intPart + fracPart
	if digits == "" {
		digits = "0"
	}
	mag := new(big.Int)
	if _, ok := mag.SetString(digits, 10); !ok {
		return Dec{}, fmt.Errorf("%q is not a number", text)
	}
	return Dec{Negative: sign == "-" && mag.Sign() != 0, Magnitude: mag, Scale: len(fracPart)}, nil
}

// DecFromFloat converts a float64 through its own shortest round-trip text
// (what someone actually typed, or what the last float64 operation actually
// produced) -- not re-derived digit by digit from the binary value.
func DecFromFloat(f float64) (Dec, error) {
	if math.IsNaN(f) || math.IsInf(f, 0) {
		return Dec{}, fmt.Errorf("not a finite number")
	}
	return DecFromText(strconv.FormatFloat(f, 'g', -1, 64))
}

// DecFrom coerces a Value (Dec, bool, number, or numeric-looking text) to an
// exact Dec, the way a packed/zoned field holds it -- the one place a value
// crosses from "whatever the interpreter was holding" into "exact decimal",
// whether that's an assignment or a BIF argument.
func DecFrom(v Value) (Dec, error) {
	switch v.Kind {
	case 'D':
		return *v.Dec, nil
	case 'B':
		if v.Bool {
			return DecFromText("1")
		}
		return DecFromText("0")
	case 'N':
		return DecFromFloat(v.Num)
	case 'S':
		return DecFromText(v.Str)
	}
	return Dec{}, fmt.Errorf("not a number")
}

func (d Dec) IsZero() bool     { return d.Magnitude.Sign() == 0 }
func (d Dec) IsNegative() bool { return d.Negative }

func (d Dec) Neg() Dec {
	if d.IsZero() {
		return d
	}
	return Dec{Negative: !d.Negative, Magnitude: d.Magnitude, Scale: d.Scale}
}

func (d Dec) Abs() Dec { return Dec{Magnitude: d.Magnitude, Scale: d.Scale} }

// WidenTo is the same value, scale widened to at least scale (padding with
// zero digits -- always exact, never loses anything).
func (d Dec) WidenTo(scale int) Dec {
	if scale <= d.Scale {
		return d
	}
	mag := new(big.Int).Mul(d.Magnitude, bigPow10(scale-d.Scale))
	return Dec{Negative: d.Negative, Magnitude: mag, Scale: scale}
}

// Trimmed drops trailing zero digits, down to floorScale, so a division that
// happens to terminate (1/4) reads as "0.25", not "0.2500...0".
func (d Dec) Trimmed(floorScale int) Dec {
	mag := new(big.Int).Set(d.Magnitude)
	scale := d.Scale
	rem := new(big.Int)
	for scale > floorScale {
		q := new(big.Int)
		q.QuoRem(mag, bigTen, rem)
		if rem.Sign() != 0 {
			break
		}
		mag = q
		scale--
	}
	return Dec{Negative: d.Negative && mag.Sign() != 0, Magnitude: mag, Scale: scale}
}

// signedAt is the value's signed magnitude once widened to scale -- the
// common ground two Decs need to add, subtract or compare exactly.
func (d Dec) signedAt(scale int) *big.Int {
	w := d.WidenTo(scale)
	if w.Negative {
		return new(big.Int).Neg(w.Magnitude)
	}
	return new(big.Int).Set(w.Magnitude)
}

func (d Dec) Add(other Dec) Dec {
	scale := max(d.Scale, other.Scale)
	sum := new(big.Int).Add(d.signedAt(scale), other.signedAt(scale))
	return Dec{Negative: sum.Sign() < 0, Magnitude: new(big.Int).Abs(sum), Scale: scale}
}

func (d Dec) Sub(other Dec) Dec { return d.Add(other.Neg()) }

func (d Dec) Mul(other Dec) Dec {
	mag := new(big.Int).Mul(d.Magnitude, other.Magnitude)
	return Dec{Negative: d.Negative != other.Negative && mag.Sign() != 0, Magnitude: mag, Scale: d.Scale + other.Scale}
}

// QuotientTruncated is the exact quotient of d/other, truncated toward zero,
// as a big.Int -- RPG's DIV opcode and %DIV/%REM need the whole-number
// quotient exactly, not a rounded approximation of one computed via Div.
func (d Dec) QuotientTruncated(other Dec) (*big.Int, error) {
	if other.IsZero() {
		return nil, fmt.Errorf("division by zero")
	}
	scale := max(d.Scale, other.Scale)
	// big.Int.Quo truncates toward zero, matching RPG's non-rounding default.
	return new(big.Int).Quo(d.signedAt(scale), other.signedAt(scale)), nil
}

// Div computes d/other to divExtraScale decimal places beyond the wider
// operand, rounding half up on the last computed digit, then trims trailing
// zeros so a terminating division (1/4) reads as "0.25".
func (d Dec) Div(other Dec) (Dec, error) {
	if other.IsZero() {
		return Dec{}, fmt.Errorf("division by zero")
	}
	resultScale := max(d.Scale, other.Scale) + divExtraScale
	num := new(big.Int).Mul(d.Magnitude, bigPow10(other.Scale+resultScale))
	den := new(big.Int).Mul(other.Magnitude, bigPow10(d.Scale))
	q, rem := new(big.Int), new(big.Int)
	q.QuoRem(num, den, rem)
	rem.Mul(rem, big.NewInt(2))
	if rem.CmpAbs(den) >= 0 {
		q.Add(q, big.NewInt(1)) // round half up on the last computed digit
	}
	result := Dec{Negative: d.Negative != other.Negative, Magnitude: q, Scale: resultScale}
	return result.Trimmed(0), nil
}

// Quantize truncates (mode "down") or half-adjusts (mode "half-up", away
// from zero -- RPG's half-adjust) to dec decimal places. The sign is kept
// even if the magnitude truncates to zero (-0.001 at 2dp is -0.00, not
// 0.00 -- see the file doc comment).
func (d Dec) Quantize(dec int, mode string) Dec {
	if dec >= d.Scale {
		return d.WidenTo(dec)
	}
	divisor := bigPow10(d.Scale - dec)
	q, rem := new(big.Int), new(big.Int)
	q.QuoRem(d.Magnitude, divisor, rem)
	if mode == "half-up" {
		rem.Mul(rem, big.NewInt(2))
		if rem.CmpAbs(divisor) >= 0 {
			q.Add(q, big.NewInt(1))
		}
	}
	return Dec{Negative: d.Negative, Magnitude: q, Scale: dec}
}

func (d Dec) Cmp(other Dec) int {
	scale := max(d.Scale, other.Scale)
	return d.signedAt(scale).Cmp(other.signedAt(scale))
}

// Float64 converts to the nearest float64, via the exact decimal text (not
// a binary approximation built up digit by digit).
func (d Dec) Float64() float64 {
	f, _ := strconv.ParseFloat(d.String(), 64)
	return f
}

// String is the plain decimal text, exactly Scale digits after the point
// (never scientific notation) -- a packed(9:2) field showing 29 still reads
// "29.00", keeping its declared decimal positions.
func (d Dec) String() string {
	digits := d.Magnitude.String()
	sign := ""
	if d.Negative {
		sign = "-"
	}
	if d.Scale == 0 {
		return sign + digits
	}
	if len(digits) <= d.Scale {
		digits = strings.Repeat("0", d.Scale-len(digits)+1) + digits
	}
	intPart := digits[:len(digits)-d.Scale]
	fracPart := digits[len(digits)-d.Scale:]
	return sign + intPart + "." + fracPart
}
