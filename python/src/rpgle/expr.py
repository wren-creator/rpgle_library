"""
expr.py
─────────────────────────────────────────────────────────────────
A small recursive-descent evaluator for the RPG IV extended-factor-2
expressions this interpreter supports: EVAL right-hand sides and
IF/DOW/WHEN boolean conditions.

Grammar (case-insensitive keywords):
  expr       := or_expr
  or_expr    := and_expr (OR and_expr)*
  and_expr   := not_expr (AND not_expr)*
  not_expr   := NOT not_expr | compare
  compare    := additive ((= | <> | <= | >= | < | >) additive)?
  additive   := term ((+ | -) term)*
  term       := unary ((* | /) unary)*
  unary      := '-' unary | primary
  primary    := NUMBER | STRING | '*ON' | '*OFF'
              | '*IN' DIGIT DIGIT | '*INLR'
              | '%' NAME '(' expr (':' expr)* ')'
              | '%EOF' | '%FOUND' | '%EQUAL' ('(' FILENAME ')')?
              | NAME | '(' expr ')'

Values are plain Python float/str/bool -- Python is dynamically typed
like the original JS, so (unlike the Go port) no tagged Value union is
needed to hold "a number, a string, or a bool" in one variable. The
as_bool/as_float/as_string coercion helpers below exist for the same
reason the Go port added them despite Go not strictly needing a helper
either: real RPG arithmetic/comparison operators only ever see the
"right" operand kind in the shipped content, so these are a best-effort
coercion path for anything else, not a documented feature -- matching
the Go port's behavior exactly rather than JS's looser automatic
+/- coercion, since docs/PUBLISHING.md requires ports to agree on
behavior and Go's stricter, explicit coercion is the spec of record for
non-JS ports.

Truncation-on-assignment (the classic RPG idiom used for modulo, since
RPG has no %REM until well past V4R3) is applied by the caller
(interpreter.py's _assign), not here -- this module only evaluates the
right-hand side to a value.
"""

from __future__ import annotations

import math
import re
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP, getcontext, localcontext
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .errors import RpgleError

# Packed/zoned/bindec fields (and any numeric field without an explicit
# int/uns/float type) are held as Decimal, not float, so RPG's exact
# fixed-point decimal math never passes through a binary float -- that's
# what silently lost a cent on ordinary assignments like `p = 19.99` to a
# packed(9:2) field (19.99 * 100 in float64 is 1998.9999999999998, so a
# plain trunc-and-divide chopped it to 19.98). (Reported by John Hirst.)
#
# 34 significant digits is IEEE 754 decimal128's precision: generous for
# ordinary money math, but not so wide that a non-terminating division
# with no destination field (%CHAR(1/3), say, with no packed variable in
# sight) prints an absurd wall of digits. %DEC's up-to-63-decimal-position
# promise needs more than that in the rare case it's asked for; see
# _bif_dec, which opens its own wider context just for that.
getcontext().prec = 34

_IN_NUM_RE = re.compile(r"^\*IN(\d\d|O[A-GV])$")  # *IN03, and the overflow indicators *INOA-*INOG, *INOV


def _kind(v: Any) -> str:
    if isinstance(v, bool):
        return "B"
    if isinstance(v, (int, float, Decimal)):
        return "N"
    if isinstance(v, str):
        return "S"
    raise RpgleError(f"Unsupported RPG expression value: {v!r}")


def as_bool(v: Any) -> bool:
    """Mirrors JS's Boolean(x) coercion used throughout the source
    interpreter (Boolean(0)/Boolean('') are false, everything else true).
    """
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float, Decimal)):
        return v != 0
    if isinstance(v, str):
        return v != ""
    return False


# What a number looks like as text: ASCII digits, an optional sign, an optional
# decimal point and exponent. Python's float() also takes "1_000", Arabic-Indic
# digits, "inf" and "nan"; none of those are numbers a person types into an RPG
# field, and the JS and Go ports reject them, so this is deliberately stricter.
_NUMBER_TEXT = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$", re.ASCII)


def as_float(v: Any) -> float:
    """Coerces a value to a number for arithmetic. Text that isn't a number is NaN."""
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float, Decimal)):
        return float(v)
    if isinstance(v, str):
        t = v.strip()
        return float(t) if _NUMBER_TEXT.match(t) else math.nan
    return 0.0


def as_decimal(v: Any) -> Decimal:
    """Coerces a value to an exact Decimal, the way a packed/zoned field
    holds it: a float goes through repr() first, which is the shortest
    decimal text that round-trips to that exact float -- i.e. the digits
    someone actually typed (`as_decimal(19.99)` is `Decimal('19.99')`, not
    a binary-float smear like 19.990000000000002). Unparseable text comes
    back as Decimal('NaN'), mirroring as_float's math.nan for the same case.
    """
    if isinstance(v, Decimal):
        return v
    if isinstance(v, bool):
        return Decimal(1 if v else 0)
    if isinstance(v, int):
        return Decimal(v)
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v):
            return Decimal("NaN")
        return Decimal(repr(v))
    if isinstance(v, str):
        t = v.strip()
        return Decimal(t) if _NUMBER_TEXT.match(t) else Decimal("NaN")
    return Decimal(0)


def _format_number_for_string(n: Any) -> str:
    if isinstance(n, Decimal):
        if n.is_nan() or n.is_infinite():
            raise RpgleError("That value is not a number, so it can't be turned into text")
        return format(n, "f")  # keeps the exact decimal positions a packed/zoned field carries
    if math.isnan(n) or math.isinf(n):
        raise RpgleError("That value is not a number, so it can't be turned into text")
    if n == math.trunc(n):
        return str(int(n))  # whole numbers: every digit, exactly
    text = repr(n)  # the shortest digits that round-trip...
    if "e" in text or "E" in text:
        text = format(Decimal(text), "f")  # ...but never in exponent form (1.5e-07 is 0.00000015)
    return text


def as_string(v: Any) -> str:
    """Mirrors JS's String(x) coercion, used by %TRIM/%LEN/%SUBST."""
    if isinstance(v, str):
        return v
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float, Decimal)):
        return _format_number_for_string(v)
    return ""


def _values_equal(a: Any, b: Any) -> bool:
    if _kind(a) != _kind(b):
        return False
    if isinstance(a, str):
        return a.rstrip() == b.rstrip()  # RPG compares character data as if blank-padded
    return a == b


def _value_less(a: Any, b: Any) -> bool:
    if isinstance(a, str) and isinstance(b, str):
        return a.rstrip() < b.rstrip()
    if (isinstance(a, Decimal) or isinstance(b, Decimal)) and not isinstance(a, str) and not isinstance(b, str):
        return a < b  # exact: Decimal compares correctly against int/float/bool without rounding either side
    return as_float(a) < as_float(b)


@dataclass
class Var:
    """One program variable's current type/length/value.

    Defined here (rather than interpreter.py) since expr.py's Context
    needs it and interpreter.py already imports from expr.py -- keeping
    it here avoids a circular import.
    """

    type: str  # 'A' (alpha) or 'N' (numeric)
    length: int
    dec: int
    value: Any
    # "ind" for a free-form indicator variable: stored as the character
    # '1' or '0' (which is what RPG does), but read and assigned as a boolean.
    kind: str = ""


@dataclass
class ArrayVar:
    """An array. Each element is its own variable, so elements keep
    their own length and decimals. For an array of data structures
    each element is instead a dict of subfield name (lower-case) to Var.
    """

    elems: list[Any]

    def at(self, index: Any, name: str) -> Any:
        i = int(as_float(index))
        if not 1 <= i <= len(self.elems):
            raise RpgleError(f"{name}({i}) is out of range: the array has {len(self.elems)} element(s), numbered from 1")
        return self.elems[i - 1]


@dataclass
class Context:
    """The variable/indicator state an expression is evaluated against."""

    vars: dict[str, Var] = field(default_factory=dict)
    indicators: dict[str, bool] = field(default_factory=dict)
    # Answers %EOF/%FOUND/%EQUAL: (kind, file name or None for "the
    # last file used") -> bool. None when the program has no DISK files.
    file_status: Optional[Callable[[str, Optional[str]], bool]] = None
    # User procedures. has_proc(name) says whether name is one; call_proc
    # runs it from inside an expression with [(value, Var or None), ...]
    # arguments (the Var is there when the argument was a bare variable,
    # which is what a by-reference parameter needs).
    has_proc: Optional[Callable[[str], bool]] = None
    call_proc: Optional[Callable[[str, list], Any]] = None


@dataclass
class _Token:
    type: str  # "number" | "string" | "indicator_or_const" | "func" | "name" | "logic" | "op"
    value: Any


def _tokenize(src: str) -> list[_Token]:
    tokens: list[_Token] = []
    i = 0
    n = len(src)
    while i < n:
        c = src[i]
        if c.isspace():
            i += 1
            continue
        if c == "." and tokens and tokens[-1].type == "op" and tokens[-1].value == ")" and src[i + 1 : i + 2].isalpha():
            j = i + 1
            while j < n and (src[j].isalnum() or src[j] == "_"):
                j += 1
            tokens.append(_Token("member", src[i + 1 : j]))  # items(i).qty
            i = j
            continue
        if c == "'":
            j = i + 1
            s = []
            while j < n and src[j] != "'":
                s.append(src[j])
                j += 1
            tokens.append(_Token("string", "".join(s)))
            i = j + 1
            continue
        if c.isdigit():
            j = i
            s = []
            while j < n and (src[j].isdigit() or src[j] == "."):
                s.append(src[j])
                j += 1
            # Decimal straight from the source digits, not float: a literal
            # like 0.29 needs to be exact from the start, not just at the
            # point it's finally stored, or `0.29 * 100` (no variable
            # involved at all, so there's nothing for _store to recover
            # exactness from) stays truncated to 28.99.
            tokens.append(_Token("number", Decimal("".join(s))))
            i = j
            continue
        if c == "*" and i + 1 < n and src[i + 1].isalpha():
            j = i + 1
            s = ["*"]
            while j < n and src[j].isalnum():
                s.append(src[j])
                j += 1
            tokens.append(_Token("indicator_or_const", "".join(s).upper()))
            i = j
            continue
        if c == "%":
            j = i + 1
            s = ["%"]
            while j < n and src[j].isalnum():
                s.append(src[j])
                j += 1
            tokens.append(_Token("func", "".join(s).upper()))
            i = j
            continue
        if c.isalpha() or c == "_":
            j = i
            s = []
            while j < n and (src[j].isalnum() or src[j] == "_" or (src[j] == "." and src[j + 1 : j + 2].isalpha())):
                s.append(src[j])  # a dot inside a name is qualification: cust.name
                j += 1
            name = "".join(s)
            upper = name.upper()
            if upper in ("AND", "OR", "NOT"):
                tokens.append(_Token("logic", upper))
            else:
                tokens.append(_Token("name", name))
            i = j
            continue
        if c == "<" and src[i + 1 : i + 2] == ">":
            tokens.append(_Token("op", "<>"))
            i += 2
            continue
        if c == "<" and src[i + 1 : i + 2] == "=":
            tokens.append(_Token("op", "<="))
            i += 2
            continue
        if c == ">" and src[i + 1 : i + 2] == "=":
            tokens.append(_Token("op", ">="))
            i += 2
            continue
        if c in "=<>+-*/():":
            tokens.append(_Token("op", c))
            i += 1
            continue
        raise RpgleError(f"Unexpected character in RPG expression: {c!r} in {src!r}")
    return tokens


# ── built-in functions ───────────────────────────────────────────
# Each takes (name, args, first_var) where first_var is the Var if the
# first argument was a bare variable name (else None).


def _arity(name: str, args: list, lo: int, hi: Optional[int] = None) -> None:
    hi = lo if hi is None else hi
    if not lo <= len(args) <= hi:
        want = str(lo) if lo == hi else f"{lo} to {hi}"
        raise RpgleError(f"{name} takes {want} argument(s), got {len(args)}")


def _num(name: str, v: Any) -> Any:
    """A number for a BIF argument. A Decimal passes through exactly; text
    is parsed to an exact Decimal too (that's the whole point of %DEC on
    character data), not routed through a binary float first."""
    if isinstance(v, Decimal):
        return v
    if isinstance(v, str):
        d = as_decimal(v)
        if d.is_nan():
            raise RpgleError(f"{name}: {v!r} is not a number")
        return d
    return as_float(v)


def _whole(name: str, v: Any) -> int:
    """A position, length or count: must be a number; any fraction is dropped.
    (int(nan) is a raw ValueError, and int(inf) an OverflowError.)"""
    n = as_float(v)
    if math.isnan(n) or math.isinf(n):
        raise RpgleError(f"{name}: {v!r} is not a whole number")
    return int(n)


def _upgrade(a: Any, b: Any) -> Optional[tuple]:
    """If either operand is an exact Decimal, coerces both to Decimal so
    the arithmetic never passes through a binary float -- that's what lost
    a cent on cases like 0.29 * 100 (0.29 as float64 is already a hair
    under exact 0.29, so the multiply legitimately rounds to
    28.999999999999996; no amount of rounding *after* the fact recovers
    it). Returns None when neither operand is Decimal, so plain float
    arithmetic proceeds exactly as before for int/uns/float-typed values.
    """
    if isinstance(a, Decimal) or isinstance(b, Decimal):
        return as_decimal(a), as_decimal(b)
    return None


def _trunc(n: Any, dec: int) -> Any:
    if isinstance(n, Decimal):
        return n.quantize(Decimal(1).scaleb(-dec), rounding=ROUND_DOWN)
    f = 10**dec
    return math.trunc(n * f) / f


def _half_adjust(n: Any, dec: int) -> Any:
    if isinstance(n, Decimal):
        return n.quantize(Decimal(1).scaleb(-dec), rounding=ROUND_HALF_UP)
    f = 10**dec
    return math.copysign(math.floor(abs(n) * f + 0.5), n) / f


def _strip_leading_zero(text: str) -> str:
    """RPG's %CHAR drops the leading zero before the decimal point when the
    whole part is zero: "0.00" -> ".00", "-0.01" -> "-.01"."""
    if text.startswith("0."):
        return text[1:]
    if text.startswith("-0."):
        return "-" + text[2:]
    return text


def _bif_char(name, args, var):
    """The leading-zero drop ("0.00" -> ".00") is a field's %CHAR
    convention, not a property of Decimal values in general -- a literal
    like 0.0000001 is exact Decimal now too (so arithmetic on it never
    loses a digit), but %CHAR(0.0000001) must still read "0.0000001", not
    ".0000001". So the drop only fires when there's an actual field
    (var.dec) behind the value, same as the decimal-places formatting
    itself.
    """
    _arity(name, args, 1)
    v = args[0]
    if isinstance(v, str):
        return v
    if isinstance(v, bool):
        return "1" if v else "0"
    if var is not None and var.type == "N" and var.dec:
        text = format(v, "f") if isinstance(v, Decimal) else f"{float(v):.{var.dec}f}"
        return _strip_leading_zero(text)
    return _format_number_for_string(v)


def _bif_dec(name, args, var, half=False):
    _arity(name, args, 3)
    # %DEC's whole job is "give me an exact decimal value" -- so its first
    # argument always goes through as_decimal, even a plain float/int
    # literal, instead of _num's narrower Decimal-or-string-only upgrade.
    n, dec = as_decimal(args[0]), _whole(name, args[2])
    if n.is_nan() or n.is_infinite():
        raise RpgleError(f"{name}: {args[0]!r} is not a number")
    if not 0 <= dec <= 63:
        raise RpgleError(f"{name}: decimal positions must be 0 to 63, got {dec}")
    with localcontext() as ctx:
        # The shared context (34 digits) is sized for ordinary arithmetic;
        # %DEC's own contract can ask for up to 63 decimal positions, wider
        # than that, so it gets its own headroom just for this quantize.
        ctx.prec = max(ctx.prec, dec + 40)
        return _half_adjust(n, dec) if half else _trunc(n, dec)


def _bif_int(name, args, var, half=False):
    _arity(name, args, 1)
    n = _num(name, args[0])
    return float(_half_adjust(n, 0) if half else math.trunc(n))


def _bif_rem(name, args, var):
    _arity(name, args, 2)
    a, b = _num(name, args[0]), _num(name, args[1])
    up = _upgrade(a, b)
    if up:
        a, b = up
    if b == 0:
        raise RpgleError(f"{name}: division by zero")
    return a - math.trunc(a / b) * b


def _bif_div(name, args, var):
    _arity(name, args, 2)
    a, b = _num(name, args[0]), _num(name, args[1])
    up = _upgrade(a, b)
    if up:
        a, b = up
    if b == 0:
        raise RpgleError(f"{name}: division by zero")
    return float(math.trunc(a / b))


def _bif_sqrt(name, args, var):
    _arity(name, args, 1)
    n = _num(name, args[0])
    if n < 0:
        raise RpgleError("%SQRT of a negative number")
    return math.sqrt(n)


def _bif_minmax(name, args, var):
    _arity(name, args, 2, 99)
    pick = min if name == "%MIN" else max
    if all(isinstance(a, str) for a in args):
        return pick(args, key=lambda a: a.rstrip())
    return pick(_num(name, a) for a in args)


def _bif_scan(name, args, var):
    _arity(name, args, 2, 3)
    needle, hay = as_string(args[0]), as_string(args[1])
    start = _whole(name, args[2]) if len(args) == 3 else 1
    if needle == "" or start < 1:
        return 0.0
    return float(hay.find(needle, start - 1) + 1)


def _bif_replace(name, args, var):
    _arity(name, args, 2, 4)
    repl, src = as_string(args[0]), as_string(args[1])
    start = _whole(name, args[2]) if len(args) >= 3 else 1
    length = _whole(name, args[3]) if len(args) == 4 else len(repl)
    if start < 1:
        raise RpgleError("%REPLACE: start must be 1 or more")
    return src[: start - 1] + repl + src[start - 1 + length :]


def _bif_subst(name, args, var):
    _arity(name, args, 2, 3)
    s = as_string(args[0])
    start = _whole(name, args[1]) - 1  # RPG %SUBST start is 1-based
    length = len(s) - start if len(args) <= 2 else _whole(name, args[2])
    start = max(0, min(start, len(s)))
    end = max(start, min(start + length, len(s)))
    return s[start:end]


def _bif_len(name, args, var):
    _arity(name, args, 1)
    return float(len(as_string(args[0])))


def _bif_abs(name, args, var):
    _arity(name, args, 1)
    return abs(_num(name, args[0]))


def _str_fn(fn):
    def run(name, args, var):
        _arity(name, args, 1)
        return fn(as_string(args[0]))

    return run


_BIFS = {
    "%TRIM": _str_fn(str.strip),
    "%TRIML": _str_fn(str.lstrip),
    "%TRIMR": _str_fn(str.rstrip),
    "%UPPER": _str_fn(str.upper),
    "%LOWER": _str_fn(str.lower),
    "%LEN": _bif_len,
    "%SUBST": _bif_subst,
    "%CHAR": _bif_char,
    "%DEC": _bif_dec,
    "%DECH": lambda n, a, v: _bif_dec(n, a, v, half=True),
    "%INT": _bif_int,
    "%INTH": lambda n, a, v: _bif_int(n, a, v, half=True),
    "%ABS": _bif_abs,
    "%REM": _bif_rem,
    "%DIV": _bif_div,
    "%SQRT": _bif_sqrt,
    "%MIN": _bif_minmax,
    "%MAX": _bif_minmax,
    "%SCAN": _bif_scan,
    "%REPLACE": _bif_replace,
}


class _Parser:
    def __init__(self, tokens: list[_Token], ctx: Context):
        self.tokens = tokens
        self.pos = 0
        self.ctx = ctx
        self._last_ref: Optional[tuple[int, int, Any]] = None

    def _peek(self) -> Optional[_Token]:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def _next(self) -> Optional[_Token]:
        t = self._peek()
        self.pos += 1
        return t

    def _expect_op(self, v: str) -> None:
        t = self._next()
        if t is None or t.type != "op" or t.value != v:
            raise RpgleError(f"Expected '{v}' in RPG expression")

    def parse_expr(self) -> Any:
        return self._parse_or()

    def _parse_or(self) -> Any:
        v = self._parse_and()
        while (t := self._peek()) and t.type == "logic" and t.value == "OR":
            self._next()
            # Parse (consume tokens for) the right side unconditionally --
            # Python's `or` would short-circuit and skip parsing it,
            # leaving trailing tokens whenever the left side is already
            # true.
            rhs = self._parse_and()
            v = as_bool(v) or as_bool(rhs)
        return v

    def _parse_not(self) -> Any:
        t = self._peek()
        if t and t.type == "logic" and t.value == "NOT":
            self._next()
            return not as_bool(self._parse_not())
        return self._parse_compare()

    def _parse_and(self) -> Any:
        v = self._parse_not()
        while (t := self._peek()) and t.type == "logic" and t.value == "AND":
            self._next()
            # Same reasoning as _parse_or: always parse the right side,
            # even if the left side is already false.
            rhs = self._parse_not()
            v = as_bool(v) and as_bool(rhs)
        return v

    def _parse_compare(self) -> Any:
        left = self._parse_additive()
        t = self._peek()
        if t and t.type == "op" and t.value in ("=", "<>", "<=", ">=", "<", ">"):
            self._next()
            right = self._parse_additive()
            if t.value == "=":
                return _values_equal(left, right)
            if t.value == "<>":
                return not _values_equal(left, right)
            if t.value == "<":
                return _value_less(left, right)
            if t.value == ">":
                return _value_less(right, left)
            if t.value == "<=":
                return not _value_less(right, left)
            if t.value == ">=":
                return not _value_less(left, right)
        return left

    def _parse_additive(self) -> Any:
        v = self._parse_term()
        while (t := self._peek()) and t.type == "op" and t.value in ("+", "-"):
            op = self._next().value
            rhs = self._parse_term()
            if isinstance(v, str) or isinstance(rhs, str):
                if op == "+" and isinstance(v, str) and isinstance(rhs, str):
                    v = v + rhs  # + joins character values, padding and all (use %TRIM)
                else:
                    raise RpgleError(f"Can't use {op} between text and a number, or - between two texts; convert with %CHAR or %DEC")
            else:
                up = _upgrade(v, rhs)
                a, b = up if up else (as_float(v), as_float(rhs))
                v = a + b if op == "+" else a - b
        return v

    def _parse_term(self) -> Any:
        v = self._parse_unary()
        while (t := self._peek()) and t.type == "op" and t.value in ("*", "/"):
            op = self._next().value
            rhs = self._parse_unary()
            up = _upgrade(v, rhs)
            a, b = up if up else (as_float(v), as_float(rhs))
            if op == "/" and b == 0:
                raise RpgleError("Division by zero")
            v = a * b if op == "*" else a / b
        return v

    def _parse_unary(self) -> Any:
        t = self._peek()
        if t and t.type == "op" and t.value == "-":
            self._next()
            operand = self._parse_unary()
            if isinstance(operand, str):
                raise RpgleError("Can't negate text; convert it with %DEC or %INT first")
            return -operand if isinstance(operand, Decimal) else -as_float(operand)
        return self._parse_primary()

    def _parse_primary(self) -> Any:
        t = self._next()
        if t is None:
            raise RpgleError("Unexpected end of RPG expression")
        if t.type == "number":
            return t.value
        if t.type == "string":
            return t.value
        if t.type == "indicator_or_const":
            return self._resolve_indicator_or_const(t.value)
        if t.type == "func":
            return self._parse_func_call(t.value)
        if t.type == "name":
            start = self.pos - 1
            nxt = self._peek()
            is_array = isinstance(self.ctx.vars.get(t.value.lower()), ArrayVar)
            if (
                nxt
                and nxt.type == "op"
                and nxt.value == "("
                and not is_array
                and self.ctx.has_proc
                and self.ctx.has_proc(t.value)
            ):
                return self.ctx.call_proc(t.value, self._parse_call_args())
            ref = self._parse_ref(t.value)
            self._last_ref = (start, self.pos, ref)
            if isinstance(ref, ArrayVar):
                raise RpgleError(f"{t.value} is an array: use {t.value}(index), or %ELEM / %LOOKUP / SORTA")
            return ref.value == "1" if ref.kind == "ind" else ref.value
        if t.type == "op" and t.value == "(":
            v = self.parse_expr()
            self._expect_op(")")
            return v
        raise RpgleError(f"Unexpected token in RPG expression: {t!r}")

    def _resolve_indicator_or_const(self, name: str) -> Any:
        if name == "*ON":
            return True
        if name == "*OFF":
            return False
        if name in ("*INLR", "*INRT"):
            return bool(self.ctx.indicators.get(name[3:], False))
        m = _IN_NUM_RE.match(name)
        if m:
            return bool(self.ctx.indicators.get(m.group(1), False))
        if name in ("*BLANK", "*BLANKS"):
            return ""
        if name in ("*ZERO", "*ZEROS"):
            return 0.0
        raise RpgleError(f"Unsupported RPG figurative constant: {name}")

    def _parse_call_args(self) -> list[tuple[Any, Any]]:
        """( arg : arg ... ) -> [(value, Var or None)]. The Var is set when
        the argument is a single variable name, so a by-reference
        parameter can alias it instead of copying.
        """
        self._expect_op("(")
        args: list[tuple[Any, Any]] = []
        t = self._peek()
        if t and t.type == "op" and t.value == ")":
            self._next()
            return args
        while True:
            first = self._peek()
            second = self.tokens[self.pos + 1] if self.pos + 1 < len(self.tokens) else None
            bare_array = (
                first is not None
                and first.type == "name"
                and isinstance(self.ctx.vars.get(first.value.lower()), ArrayVar)
                and second is not None
                and second.type == "op"
                and second.value in (":", ")")
            )
            if bare_array:  # a whole array passed along: nothing to evaluate
                self._next()
                value, var = None, self.ctx.vars[first.value.lower()]
            else:
                before = self.pos
                value = self.parse_expr()
                var = self._ref_for(before)
            args.append((value, var))
            t = self._next()
            if t is None:
                raise RpgleError("Unclosed ( in procedure call")
            if t.type == "op" and t.value == ")":
                return args
            if not (t.type == "op" and t.value == ":"):
                raise RpgleError(f"Expected : or ) in procedure call, got {t.value!r}")

    def _parse_file_status(self, name: str) -> bool:
        """%EOF, %FOUND, %EQUAL: the argument is a file name, not an
        expression, and may be left off to mean the last file used.
        """
        fname = None
        t = self._peek()
        if t and t.type == "op" and t.value == "(":
            self._next()
            nt = self._next()
            if nt is None or nt.type != "name":
                raise RpgleError(f"{name} takes a file name")
            fname = nt.value
            self._expect_op(")")
        if self.ctx.file_status is None:
            raise RpgleError(f"{name} used but the program has no DISK files")
        return self.ctx.file_status(name[1:].lower(), fname)

    def _parse_func_call(self, name: str) -> Any:
        if name in ("%EOF", "%FOUND", "%EQUAL"):
            return self._parse_file_status(name)
        if name == "%ELEM":
            return self._parse_elem()
        if name == "%LOOKUP":
            return self._parse_lookup()
        fn = _BIFS.get(name)
        if fn is None:
            raise RpgleError(f"Unsupported RPG built-in: {name}")
        self._expect_op("(")
        # Remember if the first argument is a bare variable: %CHAR needs
        # its declared decimals, which the value alone doesn't carry.
        before = self.pos
        args = [self.parse_expr()]
        first_var = self._ref_for(before)
        if not isinstance(first_var, Var):
            first_var = None
        while (t := self._peek()) and t.type == "op" and t.value == ":":
            self._next()
            args.append(self.parse_expr())
        self._expect_op(")")
        return fn(name, args, first_var)

    def _ref_for(self, start: int) -> Any:
        """The variable the tokens from `start` to here were, if they were
        exactly one variable reference (name, or name(i), or name(i).sub),
        else None. %CHAR and by-reference arguments need the variable
        itself, not just its value.
        """
        last = getattr(self, "_last_ref", None)
        if last is not None and last[0] == start and last[1] == self.pos:
            return last[2]
        return None

    def _parse_ref(self, name: str, whole_ds: bool = False) -> Any:
        """A variable reference starting at the name just consumed: the
        Var (or ArrayVar when there's no subscript). Handles name(i) and
        name(i).sub for arrays of data structures.
        """
        v = self.ctx.vars.get(name.lower())
        if v is None:
            raise RpgleError(f"Unknown RPG variable: {name}")
        t = self._peek()
        if not (isinstance(v, ArrayVar) and t and t.type == "op" and t.value == "("):
            return v
        self._next()
        index = self.parse_expr()
        self._expect_op(")")
        elem = v.at(index, name)
        m = self._peek()
        if m is not None and m.type == "member":
            self._next()
            if not isinstance(elem, dict):
                raise RpgleError(f"{name}(i) has no subfields")
            sub = elem.get(m.value.lower())
            if sub is None:
                raise RpgleError(f"{name}(i) has no subfield {m.value}")
            return sub
        if isinstance(elem, dict) and not whole_ds:
            raise RpgleError(f"{name}(i) is a data structure: name a subfield, as in {name}(i).field")
        return elem

    def _parse_array_name(self, bif: str) -> ArrayVar:
        t = self._next()
        arr = self.ctx.vars.get(t.value.lower()) if t is not None and t.type == "name" else None
        if not isinstance(arr, ArrayVar):
            raise RpgleError(f"{bif} needs an array name")
        return arr

    def _parse_elem(self) -> float:
        self._expect_op("(")
        arr = self._parse_array_name("%ELEM")
        self._expect_op(")")
        return float(len(arr.elems))

    def _parse_lookup(self) -> float:
        """%LOOKUP(value : array [: start [: count]]) -> 1-based index of
        the first element equal to value (blank-insensitive), or 0.
        """
        self._expect_op("(")
        needle = self.parse_expr()
        self._expect_op(":")
        arr = self._parse_array_name("%LOOKUP")
        start, count = 1, len(arr.elems)
        t = self._peek()
        if t and t.type == "op" and t.value == ":":
            self._next()
            start = int(as_float(self.parse_expr()))
            t = self._peek()
            if t and t.type == "op" and t.value == ":":
                self._next()
                count = int(as_float(self.parse_expr()))
        self._expect_op(")")
        if arr.elems and isinstance(arr.elems[0], dict):
            raise RpgleError("%LOOKUP of an array of data structures is not supported yet")
        for i in range(max(start, 1), min(start + count, len(arr.elems) + 1)):
            elem = arr.elems[i - 1]
            value = elem.value == "1" if elem.kind == "ind" else elem.value
            if _kind(value) == _kind(needle) and _values_equal(value, needle):
                return float(i)
        return 0.0


def eval_expr(src: str, ctx: Context) -> Any:
    """Evaluates a full extended-factor-2 expression string (a
    condition, or the right-hand side of an EVAL) against ctx.
    """
    tokens = _tokenize(src)
    parser = _Parser(tokens, ctx)
    v = parser.parse_expr()
    if parser.pos < len(tokens):
        raise RpgleError(f"Trailing tokens in RPG expression: {src!r}")
    return v


def resolve_target(src: str, ctx: Context, whole_ds: bool = False) -> Any:
    """The variable an assignment target names: x, arr(i), items(i).qty.
    Returns a Var, or an ArrayVar for a whole array. With whole_ds, a
    data structure element, items(i), comes back as its {subfield: Var}
    dict (CLEAR uses that).
    """
    tokens = _tokenize(src)
    if not tokens or tokens[0].type != "name":
        raise RpgleError(f"Not something that can be assigned to: {src!r}")
    parser = _Parser(tokens[1:], ctx)
    ref = parser._parse_ref(tokens[0].value, whole_ds)
    if parser.pos < len(parser.tokens):
        raise RpgleError(f"Trailing tokens in assignment target: {src!r}")
    return ref


def eval_call(src: str, ctx: Context) -> tuple[str, list[tuple[Any, Any]]]:
    """Parses a call statement, name(arg : arg), into the procedure name
    and its evaluated arguments, without running anything: the caller
    decides how to run it (CALLP can show screens; an expression can't).
    """
    tokens = _tokenize(src)
    if not tokens or tokens[0].type != "name":
        raise RpgleError(f"Not a procedure call: {src!r}")
    parser = _Parser(tokens[1:], ctx)
    args = parser._parse_call_args()
    if parser.pos < len(parser.tokens):
        raise RpgleError(f"Trailing tokens in procedure call: {src!r}")
    return tokens[0].value, args


def split_top(text: str, sep: str) -> list[str]:
    """Splits text on sep, ignoring any sep inside quotes or
    parentheses. split_top("a : f(b:c) : 'x:y'", ":") is three parts.
    """
    parts, depth, cur, i, n = [], 0, [], 0, len(text)
    while i < n:
        c = text[i]
        if c == "'":
            j = i + 1
            while j < n and text[j] != "'":
                j += 1
            cur.append(text[i : j + 1])
            i = j + 1
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        if c == sep and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(c)
        i += 1
    parts.append("".join(cur).strip())
    return parts


def split_assignment(src: str) -> tuple[str, str]:
    """Splits an EVAL statement's extended-factor-2 text into its
    lvalue name and rvalue expression source, on the first top-level
    '='. RPG EVAL statements never nest a bare assignment inside the
    right-hand side, so the first '=' is always the assignment
    operator.
    """
    eq = src.find("=")
    if eq == -1:
        raise RpgleError(f"EVAL statement missing '=': {src!r}")
    return src[:eq].strip(), src[eq + 1 :].strip()
