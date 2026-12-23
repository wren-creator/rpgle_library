"""
dds.py
─────────────────────────────────────────────────────────────────
Minimal DDS parser for WORKSTN display files: record formats,
constants, and named input/output fields, plus record-level
CFnn/CAnn (command key -> response indicator) keywords, field-level
indicator conditioning, subfiles (SFL/SFLCTL) and windows (WINDOW).

Column positions are IBM's documented DDS-for-display-files layout
(verified against the DDS Reference: Display Files manual):
  6      Form type ('A')
  7      Comment marker ('*') -- rest of line is comment text
  7-16   Indicator conditioning (this parser reads one N?nn pair)
  17     'R' starts a record format; blank = field/constant line
  19-28  Name (record format name, field name, or blank = constant
         or a record-level keyword line, see below)
  30-34  Length
  35     Data type
  36-37  Decimal positions
  38     Usage (O=output, I=input, B=both)
  39-41  Line (screen row, 1-based)
  42-44  Position (screen column, 1-based)
  45-80  Keywords, or the quoted literal for a constant

A line with a blank name AND blank line/position is a record-level
keyword line: SFLSIZ, SFLPAG, SFLDSP, SFLDSPCTL, SFLCLR and SFLEND all
appear this way, one keyword (optionally indicator-conditioned) per
line, following the R line of the format they apply to. This is what
tells them apart from a constant line, which is also nameless but
always carries a screen position.

SFL (marking a record format as a subfile's detail line) and
SFLCTL(name) (marking another format as that subfile's control
record, naming the detail format) are instead parsed off the R line's
own keyword area, the same place CFnn/CAnn already is, since they are
properties of the record format itself, not a separate line. WINDOW
is parsed the same way.

Simplification, not real IBM i behavior, documented in
docs/DDS_REFERENCE.md: SFLDSP, SFLDSPCTL, SFLCLR and SFLEND default to
always-on when the keyword is absent entirely, rather than always-off.
A real system requires SFLDSP to ever be specified before anything
shows; Silverlake's teaching programs would otherwise need to flip an
indicator on before every subfile screen for no lesson reason.

Not supported (see docs/DDS_REFERENCE.md for the full list and why):
OR'd/multi-line ANDed indicator conditions, keyword continuation
lines, SFLNXTCHG, multi-line (SFLLIN) subfile records.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from ._helpers import col, digits

_INDICATOR_RE = re.compile(r"(N?)(\d{2})")
_KEYWORD_RE = re.compile(r"([A-Z0-9]+)(\(([^)]*)\))?")
_CF_CA_RE = re.compile(r"^C[AF](\d{2})$")
_QUOTED_RE = re.compile(r"'([^']*)'")


@dataclass(frozen=True)
class IndicatorCond:
    not_: bool
    num: str


def indicators_ok(conds: list[IndicatorCond], is_on) -> bool:
    """True if every conditioning indicator on a field, constant, or
    (for a subfile) record-level keyword line is in the state it asks
    for. is_on(num) -> bool reads one indicator's current state; an
    empty list (no conditioning at all) is always ok, same as a real
    DDS line with nothing in columns 7-16.
    """
    for c in conds:
        if is_on(c.num) == c.not_:
            return False
    return True


@dataclass
class Field:
    """One DDS field or constant line within a record format."""

    kind: str  # "field" | "const"
    row: int
    col: int
    name: str = ""
    length: int = 0
    dtype: str = ""
    # None = character field (blank decimal-positions column);
    # an int = numeric with that many decimals. Must stay None rather
    # than collapse to 0, or a real "0 decimals" numeric field becomes
    # indistinguishable from a character field.
    dec: Optional[int] = None
    usage: str = ""
    text: str = ""  # constant literal text, for kind == "const"
    indicators: list[IndicatorCond] = field(default_factory=list)
    sflrcdnbr: bool = False  # this field carries the subfile relative record number


@dataclass
class WindowSpec:
    """A WINDOW(row col rows cols) keyword: a smaller bordered area
    overlaid on whatever screen was showing, rather than clearing it.
    Every field/constant row and col on a windowed format is relative
    to this window's own top-left corner (1-based), real DDS behavior.
    """

    row: int
    col: int
    rows: int
    cols: int


@dataclass
class Format:
    """One DDS record format."""

    name: str
    fields: list[Field] = field(default_factory=list)
    keys: dict[str, str] = field(default_factory=dict)  # "F3" -> "03"
    is_sfl: bool = False  # this format is a subfile's detail record
    sflctl_of: str = ""  # this format is a SFLCTL; names its SFL detail format
    sflsiz: int = 0
    sflpag: int = 0
    # Each defaults to "always on" (see module docstring); a keyword line with an
    # indicator replaces it with that one-element conditioning list.
    sfldsp: list[IndicatorCond] = field(default_factory=list)
    sfldspctl: list[IndicatorCond] = field(default_factory=list)
    sflclr: list[IndicatorCond] = field(default_factory=list)
    sflend: list[IndicatorCond] = field(default_factory=list)
    window: Optional[WindowSpec] = None


@dataclass
class DDS:
    """The result of parsing a display-file DDS source file."""

    formats: dict[str, Format]
    # format_order preserves source order, since dict iteration in
    # Python 3.7+ already preserves insertion order -- kept as an
    # explicit field anyway so build_vars' "first definition wins" rule
    # reads the same way it does in the Go port, rather than relying on
    # an implementation detail of dict ordering.
    format_order: list[str]


def _parse_indicators(line: str) -> list[IndicatorCond]:
    raw = line[6:16]  # columns 7-16
    m = _INDICATOR_RE.search(raw)
    if not m:
        return []
    return [IndicatorCond(not_=m.group(1) == "N", num=m.group(2))]


def _parse_keywords(text: str) -> list[tuple[str, list[str]]]:
    """Parses "CF03(03) DSPATR(HI)" into [("CF03", ["03"]), ...]."""
    out = []
    for m in _KEYWORD_RE.finditer(text):
        params = m.group(3).split() if m.group(3) else []
        out.append((m.group(1), params))
    return out


def _apply_record_line_keywords(current: Format, name: str, keyword_area: str) -> None:
    """Keywords on a record format's own R line: CFnn/CAnn (already handled by
    the caller before this), SFL, SFLCTL(name) and WINDOW(row col rows cols).
    """
    for kw_name, params in _parse_keywords(keyword_area):
        if kw_name == "SFL":
            current.is_sfl = True
        elif kw_name == "SFLCTL" and params:
            current.sflctl_of = params[0].upper()
        elif kw_name == "WINDOW" and len(params) >= 4:
            current.window = WindowSpec(
                row=digits(params[0], "WINDOW row", name),
                col=digits(params[1], "WINDOW col", name),
                rows=digits(params[2], "WINDOW rows", name),
                cols=digits(params[3], "WINDOW cols", name),
            )


def _apply_record_keyword_line(current: Format, keyword_area: str, indicators: list[IndicatorCond]) -> None:
    """A standalone, nameless, unpositioned keyword line following a format's
    R line: SFLSIZ(nn), SFLPAG(nn), SFLDSP, SFLDSPCTL, SFLCLR, SFLEND.
    """
    for kw_name, params in _parse_keywords(keyword_area):
        if kw_name == "SFLSIZ" and params:
            current.sflsiz = digits(params[0], "SFLSIZ", current.name)
        elif kw_name == "SFLPAG" and params:
            current.sflpag = digits(params[0], "SFLPAG", current.name)
        elif kw_name == "SFLDSP":
            current.sfldsp = indicators
        elif kw_name == "SFLDSPCTL":
            current.sfldspctl = indicators
        elif kw_name == "SFLCLR":
            current.sflclr = indicators
        elif kw_name == "SFLEND":
            current.sflend = indicators


def parse_dds(source: str) -> DDS:
    """Parses DDS display-file source into its record formats."""
    formats: dict[str, Format] = {}
    order: list[str] = []
    current: Optional[Format] = None

    for raw in source.split("\n"):
        line = raw.rstrip()
        if len(line) < 6:
            continue
        if line[5] != "A":  # column 6
            continue
        if len(line) > 6 and line[6] == "*":  # column 7: comment
            continue

        is_record = col(line, 17, 17) == "R"
        name = col(line, 19, 28)
        keyword_area = line[44:] if len(line) >= 45 else ""

        if is_record:
            current = Format(name=name)
            if name not in formats:
                order.append(name)
            formats[name] = current
            for kw_name, params in _parse_keywords(keyword_area):
                m = _CF_CA_RE.match(kw_name)
                if m and params and params[0]:
                    current.keys[f"F{int(m.group(1))}"] = params[0]  # group(1) is two digits by the regex
            _apply_record_line_keywords(current, name, keyword_area)
            continue

        if current is None:
            continue  # stray field line before any R spec

        line_no = col(line, 39, 41)
        pos_no = col(line, 42, 44)

        if not name and not line_no and not pos_no:
            if keyword_area.strip():
                _apply_record_keyword_line(current, keyword_area, _parse_indicators(line))
            continue  # otherwise just a blank spacer line

        if not line_no or not pos_no:
            continue  # not a locatable field/constant line

        row = digits(line_no, "line", name or "a constant") - 1  # convert to 0-indexed, matching screen renderers
        dcol = digits(pos_no, "position", name or "a constant") - 1
        indicators = _parse_indicators(line)

        if not name:
            m = _QUOTED_RE.search(keyword_area)
            current.fields.append(
                Field(kind="const", row=row, col=dcol, text=m.group(1) if m else "", indicators=indicators)
            )
            continue

        length_s = col(line, 30, 34)
        dtype = col(line, 35, 35)
        dec_s = col(line, 36, 37)
        usage = col(line, 38, 38)
        sflrcdnbr = any(kw == "SFLRCDNBR" for kw, _ in _parse_keywords(keyword_area))
        current.fields.append(
            Field(
                kind="field",
                name=name,
                row=row,
                col=dcol,
                length=digits(length_s, "length", name),
                dtype=dtype or ("N" if dec_s else "A"),
                dec=digits(dec_s, "decimal positions", name) if dec_s else None,
                usage=usage or "O",  # O=output, I=input, B=both
                indicators=indicators,
                sflrcdnbr=sflrcdnbr,
            )
        )

    return DDS(formats=formats, format_order=order)
