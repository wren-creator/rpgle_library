# DDS Reference (Display Files)

`src/dds.js` / `go/dds.go` / `python/src/rpgle/dds.py` parse DDS source for **WORKSTN display files** (physical files have their own parser, see "Physical Files (DISK)" below), the subset needed to describe a screen made of record formats, constant text, and named input/output fields. This document covers exactly what's parsed, and is explicit about what isn't.

## Column Layout

DDS is fixed-column source, same punch-card-derived layout as RPG's own specs. Every line the parser looks at is checked against these column ranges:

| Columns | Meaning |
|---|---|
| 6 | Form type — must be `A` or the line is skipped |
| 7 | Comment marker — `*` means the rest of the line is a comment, skipped |
| 7–16 | Indicator conditioning — one `N?nn` pair (see below) |
| 17 | `R` starts a new record format; blank means this line is a field or constant inside the current format |
| 19–28 | Name — record format name, field name, or blank (blank + a quoted literal later on the line means a constant) |
| 30–34 | Length |
| 35 | Data type |
| 36–37 | Decimal positions |
| 38 | Usage: `O` (output), `I` (input), `B` (both) |
| 39–41 | Line — screen row, 1-based in the source, converted to 0-based internally |
| 42–44 | Position — screen column, 1-based in the source, converted to 0-based internally |
| 45–80 | Keywords, or the quoted literal for a constant line |

## Record Format Lines

A line with `R` in column 17 starts a new record format. Everything from that line's keyword area (columns 45+) is scanned for `CFnn`/`CAnn` keywords (see below); every subsequent field/constant line belongs to this format until the next `R` line.

## Field Lines

Two kinds of lines can follow a record format:

- **Named fields** — column 19–28 has a name. Parsed into `{ kind: 'field', name, row, col, length, dtype, dec, usage, indicators }`. `dtype` defaults to `'N'` if a decimal count is present, `'A'` otherwise. `dec` is deliberately `null` (not `0`) when the decimal-positions column is blank — a blank means "character field," a real `0` means "numeric with zero decimals," and the interpreter needs to tell those two apart.
- **Constant/literal lines** — column 19–28 is blank, and the keyword area holds a quoted string. Parsed into `{ kind: 'const', row, col, text, indicators }`.

## Indicator Conditioning

Columns 7–16 can hold one `N?nn` conditioning pair: an optional `N` (negate) followed by a two-digit indicator number. A field or constant line with `90` in that range is shown only when indicator 90 is on; with `N90`, only when it's off.

```
     A 90         MSGTXT        40A  O  7  3
```

**Only one indicator per line is supported.** Real DDS allows OR'd conditions (multiple indicator groups on one line) and AND'd conditions continued across multiple lines — see "Not Supported" below.

## Keywords

### Supported: `CFnn` / `CAnn`

Record-level command-key mapping. `CF03(03)` means "when function key 3 is pressed while this format is on the screen, turn on response indicator 03." The parser stores this as `format.keys.F3 = '03'`; the interpreter uses it to map an incoming AID key to the indicator the RPG program tests.

### Supported (Python port only so far): Subfiles (`SFL`/`SFLCTL`) and Windows (`WINDOW`)

`SFL` (no parameter, on a record format's own R line) marks that format as a subfile's one-record-wide detail layout. `SFLCTL(name)` (on another format's own R line, alongside `CFnn`/`CAnn` if it has any) marks that format as the first one's control record, naming it. A standalone line after a format's `R` line — blank name, blank line/position columns, which is what tells it apart from a constant line — carries one more subfile keyword, optionally indicator-conditioned the same way a field line is:

```
     A          R SFLREC                    SFL
     A            NAME          10A  O  1  3
     A            AMT            7  2O  1 20
     A            RRN            4S 0O  1 30
     A                                       SFLRCDNBR
     A          R SFLCTL                     SFLCTL(SFLREC) CF03(03)
     A                                       SFLSIZ(0010)
     A                                       SFLPAG(0005)
     A  41                                   SFLDSP
     A  42                                   SFLDSPCTL
     A  N42                                  SFLCLR
     A                                       SFLEND
```

`SFLSIZ(nn)`/`SFLPAG(nn)` are plain numbers. A field carrying `SFLRCDNBR` (any type; conventionally hidden, though this parser doesn't yet track `H` usage specially) is where a written record's relative record number lands back. See [`LANGUAGE.md`](./LANGUAGE.md)'s "Subfiles" section for the runtime side (`WRITE`/`CHAIN`/`UPDATE`/`READC`, paging, `%EOF`/`%FOUND`).

**Simplification, not real IBM i behavior:** `SFLDSP`, `SFLDSPCTL`, `SFLCLR` and `SFLEND` default to always-on when the keyword is absent from the format entirely, rather than always-off the way a real system requires. Teaching content that doesn't need to gate one of these can just leave it off the DDS, rather than flipping an indicator on before every screen for no lesson reason.

`WINDOW(row col rows cols)` (on a format's own R line) marks it as an overlay: `row`/`col` are the window's own top-left corner, `rows`/`cols` its size, and every field/constant on that format is DDS-positioned relative to the window's own top-left (1-based), not the screen's. The interpreter resolves that to absolute screen positions before handing anything to a caller; drawing the border itself is a host concern, out of scope here the same as any other 5250 presentation detail.

Not supported: dynamic/expandable subfiles (this library always loads every record up front; a host paginates what's already loaded rather than the program being asked for more mid-scroll), multi-line (`SFLLIN`) subfile records, `SFLNXTCHG`, `SFLROLVAL`, folding (`SFLFOLD`), a subfile sized by a variable rather than a literal `SFLSIZ`/`SFLPAG`, and (same as everywhere else in this file) OR'd or multi-line indicator conditions on a subfile keyword line.

### Explicitly NOT Supported

| Feature | Why not (yet) |
|---|---|
| OR'd indicator conditions (multiple groups on one line) | Not needed by the example content; the single-`N?nn`-per-line parser is simpler and covers everything shipped so far. |
| Multi-line ANDed indicator conditions | Same reasoning — no shipped content needs it. |
| Keyword continuation lines (`+`/`-` continuation) | Out of scope — all shipped keyword areas fit on one line. |
| Other display keywords (`DSPATR`, `EDTCDE`, `COLOR`, etc.) | Not parsed at all currently — a field's presentation attributes beyond position/length/type aren't tracked. |

## Field Usage Codes

- `O` — output only (the program writes it, the operator can't type into it)
- `I` — input only
- `B` — both (the operator can type into it; the program can also set an initial value)

Only `I`/`B` fields end up in a rendered screen's `inputMap` — see `renderFormat()` in `src/interpreter.js`.

## Worked Example

`programs/adventure.dspf`'s `MAIN` format:

```
     A          R MAIN                      CF03(03)
     A                                  1 30'ADVENTURE'
     A                                  3  3'Location:'
     A            LOCTXT        30A  O  3 13
     A                                  5  3'HP:'
     A            PLRHP          3  0O  5 13
     A 90         MSGTXT        40A  O  7  3
     A                                 22  3'Command (M=Move, F3=Exit):'
     A            CMD            1A  B 22 31
```

- `R MAIN ... CF03(03)`: starts format `MAIN`; pressing F3 sets indicator 03.
- `1 30'ADVENTURE'`: a constant, row 0 / col 29 (0-based), always shown.
- `LOCTXT 30A O 3 13`: a 30-character alpha output field at row 2 / col 12.
- `PLRHP 3 0O 5 13`: a 3-digit, 0-decimal numeric output field.
- `90 MSGTXT 40A O 7 3`: only shown when indicator 90 is on — this is how the game conditionally shows a status message.
- `CMD 1A B 22 31`: a 1-character input/output field — the player's typed command.

## Physical Files (DISK)

A DISK file's DDS describes one record format, its fields, and its key. The RPG program declares only the file name (F-spec column 22 = `E`), and every field below becomes a program variable, the same way a display file's fields do. Parsed by `parsePf()` in `src/pf.js`, `ParsePF()` in `go/pf.go` and `parse_pf()` in `python/src/rpgle/pf.py`.

```
     A                                      UNIQUE
     A          R CUSTREC
     A            CUSTNO         5S 0
     A            NAME          20A
     A            BAL            9P 2
     A          K CUSTNO
```

- `UNIQUE` (before the `R` line): no two records may share a key. Without it, duplicate keys are allowed, like the real thing.
- `R CUSTREC`: the record format. One format per file.
- Numeric types `P`, `S`, `B`, `F`, or any field with decimal positions, are numeric. Blank type with no decimals is character.
- `K CUSTNO`: key field, in order. No `K` lines means arrival sequence, and `CHAIN` takes a relative record number.

Not supported: `DESCEND` keys (rejected with an error), `REF`/`REFFLD`, `ALIAS`, more than one record format per file.

## Logical Files (LF)

Python only. A logical file's DDS is read by `parse_lf()` in `python/src/rpgle/lf.py`, over one or more already-parsed physical files.

```
     A                                      PFILE(CUSTMAST)
     A          R CUSTREC
     A          K ZIP
     A          S ZIP                        COMP(EQ '90210')
```

- `PFILE(name)` (before the `R` line): the one physical file a plain logical file re-keys. Every field of that file shows, in its own order; choosing or renaming individual fields is not supported.
- `S`/`O` (select/omit) lines: `S` requires a match, `O` excludes one, each giving one `COMP(op value)`, `RANGE(lo hi)` or `VALUES(v1 v2 ...)` condition (`op` one of `EQ`, `NE`, `GT`, `LT`, `GE`, `LE`). Every `S` and every `O` line is ANDed together.
- `JFILE(primary secondary...)` in place of `PFILE`: a join logical file, primary first. Each secondary gets a `J` line (`JOIN(1)`, joining straight to the primary — a secondary joined to another secondary is not supported) followed by one or more `JFLD(primary-field secondary-field)` lines. Built as an inner join; `JDUPSEQ` (more than one matching row per secondary) is rejected. A join logical file is read-only.

Not supported: `DESCEND` keys, choosing or renaming individual fields.

## Printer Files (PRTF)

*Python port only so far.* A printer file's DDS describes the record formats a program can `WRITE`. The column layout is the same as a display file's (see above); what differs is the line column and the keywords. Parsed by `parse_prtf()` in `python/src/rpgle/prtf.py`, and the layout rules are in [`LANGUAGE.md`](./LANGUAGE.md) under "Printer Files".

```
     A          R HEADING                   SKIPB(1) SPACEA(2)
     A                                  1  2'CUSTOMER BALANCES'
     A            PAGE           3S 0O  1 45PAGNBR EDTCDE(Z)
     A          R DETAIL
     A            CUSTNO         5S 0O     2EDTCDE(Z)
     A            NAME          20A  O     8
     A            BAL            9S 2O    28EDTCDE(J)
```

- **Line (columns 39-41):** blank means the same line as the previous field in the record; `5` means page line 5; `+1` means one line below the previous field.
- **Position (columns 42-44):** the column the field starts in, counting from 1. Required.
- **Record keywords:** `SKIPB(n)` and `SKIPA(n)` go to line n before or after the record; `SPACEB(n)` and `SPACEA(n)` move n lines (n of 1 is the next line, 2 leaves a blank line). Using a skip with a space keyword of the same side is an error, and `SPACEA(0)` (overprint) is not supported.
- **Field keywords:** `EDTCDE(c)` formats a number (codes `1 2 3 4 A B C D J K L M Z`); `PAGNBR` makes a numeric field the page number.
- **Constants** are quoted text with no field name, as in display files. A field can be conditioned on an indicator in columns 7-16 (`N90`), as in display files.
- **Ignored** because they don't change what is printed: `TEXT`, `COLHDG`, `ALIAS`, `REF`, `REFFLD`, `INDARA`, `DSPATR`, `COLOR`, `FONT`, `CHRSIZ`, `CPI`, `LPI`, `HIGHLIGHT`, `UNDERLINE`, `FORMLEN`, `FORMTYPE`, `DRAWER`, `PRTQLTY`, `DUPLEX`, `PAGRTT`, `FNTCHRSET`. Any other keyword is an error.

## See Also

- [`LANGUAGE.md`](./LANGUAGE.md) — how the RPGLE side of a program reads and writes these fields
- [`GLOSSARY.md`](./GLOSSARY.md) — DDS/RPG terminology
