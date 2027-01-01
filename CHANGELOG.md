# Changelog

Versions follow [`docs/PUBLISHING.md`](./docs/PUBLISHING.md). Everything below is in the **Python port** unless it says otherwise; the JS and Go ports are unchanged since 1.0.0 (their parity work is listed under "Coming to the JS and Go ports" in the README). See "Status by language" and "Port parity" in the [README](./README.md).

## Unreleased (all three ports)

### Added

- Five classic fixed-form opcodes, in all three ports: `ADD`/`SUB`/`MULT` (`result = factor1 +/-/* factor2`, or, with factor1 left blank, `result = result +/-/* factor2` — the classic accumulate idiom), `Z-ADD` (`result = factor2`, no factor1), `SETON`/`SETOF` (turns on or off up to three indicators named in the resulting-indicator columns, or `*INLR` via the literal `LR` in any of them), and `DSPLY` (shows factor 2 as a program message and, if the result column named a field, waits for a reply — its own yield/resume contract, a smaller cousin of `EXFMT`'s, documented in `docs/LANGUAGE.md`). The first four reuse the same factor1/factor2/result parsing `DIV`/`MVR` already had, and the same type-aware truncate-on-assign logic (exact decimal for packed/zoned, binary float for int/uns/float) every other assignment already used, so packed/zoned fields keep their precision through them the same way the fix below made them keep it through `EVAL`. Requested by a user testing their own RPG programs against this library and the real PUB400 IBM i system side by side.
- `MOVE`/`MOVEL`, in all three ports: classic fixed-column digit/character shifting, not an assignment with conversion. Factor 2 overwrites as many of the result's positions as it has — left-adjusted for `MOVEL`, right-adjusted for `MOVE` — leaving any positions it doesn't reach at their prior content; neither opcode blank- or zero-fills, a numeric result's sign only changes when the move replaces every one of its digit positions, and a numeric move shifts digit positions while ignoring the decimal point entirely (`MOVEL 67` into a 7,2 field holding `123.45` gives `67123.45`, not `67.45`). Verified against a real PUB400.com IBM i (V7R5M0, `CRTBNDRPG`) rather than assumed from documentation: a DISK-file RPG program with pre-filled character and packed fields ran each case, wrote the record, and `DSPPFM` read the result back. See "MOVE/MOVEL" in `docs/LANGUAGE.md`.

A patch-level bug fix in each port: no new API, same behavior everywhere, exact decimal instead of binary-float noise.

### Fixed

- Packed/zoned decimal values no longer lose cents to binary-float noise: `p = 0.29; p = p * 100` gave `28.00` instead of `29.00`, `p = 19.99; p = p * 100 / 100` gave `19.98` instead of `19.99`, and `p = 100 - 1176.34` gave `-1076.33` instead of `-1076.34`, because every numeric value went through a native binary float on the way to being stored. The Python port now does packed/zoned/bindec math with `decimal.Decimal`; JS and Go, which have no such built-in type and stay dependency-free by policy (see `docs/PUBLISHING.md`), each got a small exact-decimal type of their own instead, `src/decimal.js` on native `BigInt` and `go/decimal.go` on `math/big.Int`, with every numeric variable in JS and Go routed through it uniformly, since neither port's D-spec parsing distinguishes packed/zoned/binary/float the way Python's does. `%CHAR` of a packed zero also now reads `.00`, not `0.00` (and `-0.01` reads `-.01`), matching how IBM i actually shows it. `tools/parity/check.py` covers the fix with new cases; all three ports agree. Thanks to John Hirst for pointing this out.

## Unreleased (Python)

A minor release (1.2.0) once published: new DDS keyword support and a new opcode (subfiles and windows, below) are a minor bump under `docs/PUBLISHING.md`'s policy, not a patch.

### Added

- Subfiles (`SFL`/`SFLCTL`) and windows (`WINDOW`), for list-style screens and overlaid popups — built for Silverlake's own simulator-feature roadmap, same as the `run_program` options above were built for its lesson engine. `dds.py` parses `SFL` (marks a record format as a subfile's one-record detail layout), `SFLCTL(name)` (marks another format as that subfile's control record, naming the detail one, alongside any `CFnn`/`CAnn` it has), the record-level keyword lines that follow a format's own `R` line with no name or position (`SFLSIZ`, `SFLPAG`, `SFLDSP`, `SFLDSPCTL`, `SFLCLR`, `SFLEND`, each optionally indicator-conditioned the same as a field), the field-level `SFLRCDNBR` keyword, and `WINDOW(row col rows cols)`. A new `subfile.py` (`Subfile`) holds one subfile's own record buffer by relative record number (RRN), never reused, with no `DELETE`, the same as a real one. `WRITE` to the control format clears it (if `SFLCLR`'s condition is on); `WRITE` to the detail format appends a record and reflects its new RRN into any `SFLRCDNBR` field; `CHAIN rrn` reads one by RRN; `UPDATE` rewrites whichever one `CHAIN` or `READC` last positioned on; the new opcode `READC` reads the next record the operator's own typing changed since the last `EXFMT` (oldest RRN first), `%EOF` once there are none left. `EXFMT` on the control format yields every loaded record in `ScreenData.subfile`, not just one page — a host paginates against `SFLPAG` locally, the same way a real 5250 scrolls what it already has without asking the program for more mid-scroll (dynamic/expandable subfiles are explicitly out of scope). `Resume.subfile_rows` is how a host reports what the operator typed, by RRN; the runtime does its own comparison against what it's holding and updates the buffer immediately either way, same as a real subfile's own buffer being updated by the display before `READC` ever runs. A `WINDOW` format's fields come back already shifted from their DDS-relative position to an absolute screen one (`ScreenData.window` carries the rectangle); drawing the border is a host concern, same as every other piece of 5250 presentation here. Simplification, not real IBM i behavior, documented in `DDS_REFERENCE.md`: `SFLDSP`/`SFLDSPCTL`/`SFLCLR`/`SFLEND` default to always-on when the keyword is simply absent, rather than always-off. JS and Go parity is not started; see "Coming to the JS and Go ports" in the README.
- Two options on `run_program` for a host that runs other people's programs. `max_steps` caps how many instructions run between screens (the count restarts at each `EXFMT` and is shared with every program called), so a runaway `DOW` raises `RpgleError` instead of hanging the host. `system_programs` is a dict of upper-case program name to a hook that receives the argument values, so a host can answer `CALL 'QCMDEXC'` itself instead of looking for source. A host that keeps programs somewhere other than folders can subclass `ProgramLoader` and override `name_for(target)`, which turns a CALL's target into the key `load` is given (and that recursion is checked against), so it can resolve `LIB/NAME` against a library list. Both are off by default, and the `rpgle` command line does not use them. Built for Silverlake, an IBM i security range that embeds this runtime. `ProgramLoader.active` is the live list of programs running (outermost first) once a run has started, so a hook or loader can tell who is on the stack when it is asked something. `Database(authorize=...)` lets a host refuse a DISK file operation: the hook is called with the file name and `open:I`, `open:U`, `open:O` or `open:C` (the F-spec usage) when a program opens it, then `read`, `add`, `update` or `delete` before each operation, and refuses by raising `RpgleError`. `Database.load_rows` and `dump_rows` put records into a file and read them back without going through a program, for a host that keeps the data itself.
- Logical files (`lf.py`, `parse_lf`, `find_pfile`): a DDS-described, re-keyed view over one physical file, built from its `PFILE` keyword and its own `K` lines. `Database.open_logical(lf, pf)` opens the physical file's own table but indexes and reads it in the logical file's key order, under the logical file's own name for `authorize` and error messages; two handles (one through each name) keep independent positions over the same records, same as a real system's two file pointers. `FileRuntime` opens a DISK F-spec through `open_logical` automatically when the `pfs` dict hands it a `LogicalFile` instead of a `PhysicalFile` (the base physical file must be in the same dict, under its own name). `EXTNAME`/`LIKEREC` on a data structure resolve against a logical file the same way, since its `.fields` are the physical file's fields, in the physical file's own order. Not supported: choosing or renaming individual fields — a logical file DDS with a field line raises rather than silently doing the wrong thing.
- Select/omit and join logical files, the two things the previous release's logical files left out. An `S` or `O` DDS line (`COMP`, `RANGE` or `VALUES`) adds a filtering condition that `Database.open_logical` now ANDs into every read, so a select/omit logical file reads a strict subset of its physical file's own records, through independent positions, same as a real one. `find_pfiles` (plural; `find_pfile` still answers for the single-file case) and `parse_lf`'s new `secondaries` parameter resolve a join logical file's `JFILE` keyword, with each secondary's own `J`/`JFLD` lines giving its join condition against the primary (star topology, inner join only — no `JDUPSEQ`, no left join, no secondary joined to another secondary). `Database.open_join(lf, pfs)` builds it as a SQLite view across every physical file involved and hands back a read-only `FileHandle` (`write`/`update`/`delete` raise, same as a real join logical file); `FileRuntime` opens one automatically the same way it does a plain logical file. `LogicalFile.fields` is now every field of every file a logical file is built over combined, in file order, so `EXTNAME`/`LIKEREC` see a join's full combined layout for free.
- USROPN: an F-spec keyword (fixed and free form) that leaves a DISK file declared but unopened until the program itself runs `OPEN` (new statement, file name only; `CLOSE` to match). `FileRuntime` defers `Database.open_file`/`open_logical` for a USROPN file until then, through a new `open_hook` callback threaded through `run_program` -> `_Calls` -> `FileRuntime`, so a host, not this library, decides what re-resolving the file at that moment means (an override made after the program started, say). Any other file opcode against a file still unopened raises "File X is not open."
- `PrintFile.page_length` (`prtf.py`): an optional per-file page length a host sets directly after `parse_prtf()` returns (no DDS keyword for it). `Spool.open()` uses it in place of the `Spool`'s own `page_length` for just that file, clamping its `overflow_line` down to fit if the override made the page shorter. Built for a host that lets something like `CHGPRTF`'s `PAGESIZE` change one printer file's page length without touching every other file the job opens.
- Record level locking: `Database(lock=..., unlock=...)` and `FileHandle.mode` give a host the other half of `authorize`'s job. A file opened `U` or `C` locks the record a `CHAIN`, `READ`, `READE`, `READP` or `READPE` lands on (by the physical file's own name and rrn, so two handles open on one table, direct or through a logical file, contend for the same lock) by asking `lock(name, rrn)`, which returns whether it was granted; a refusal raises `RpgleError`. The lock lets go on `UPDATE`, `DELETE`, the next positioned read (which first releases whatever this handle held), or a host calling the new `FileHandle.release()` (for when a job or a `USROPN` file's `CLOSE` ends it). `I`-mode opens never ask. Whether two different callers actually contend is entirely the host's `lock`/`unlock` implementation; this library only tracks what one handle currently holds.

### Fixed

- A key or record value for a `DISK` file follows the same rule as typing into a number field. Text that isn't a number (`'abc'`) used to escape as a raw `ValueError` instead of a clean error, and a blank number key crashed the same way; a blank now reads as zero. A number used as a character key reads the way RPG shows it, so `CHAIN 20` finds the key `20`, not `20.0`.

## 1.1.0 (JS and Go), 2026-10-11

Behavior fixes, brought over from the Python port so all three agree, and then `DISK` files. Together that is new API with nothing broken, so this is a minor release for both. Each is covered by tests that mirror the Python ones, and `tools/parity/check.py` (new, and run in CI) checks the three ports against the same 119 cases.

### Fixed

- Character values compare as if blank-padded: `name = 'BOB'` is now true for a 20-character field holding `BOB`. Before, JS and Go compared exactly.
- `+` joins two texts. Text mixed with a number, `-` on text, and negating text are errors. Before, JS gave `"a1"` or `NaN` and Go gave `NaN` for every one of them, so Go could not join text at all.
- A number with decimals is shown with its decimal point (`0000048.75`) instead of being rounded to a whole number (`0000049`), so what is on screen survives being typed back in.
- `EXFMT` finds its record format ignoring case, and reports the DDS's own spelling.
- A `DIM` keyword, an O-spec, and a non-numeric length or decimals column are errors naming the field. They were silently skipped, so a program could run and quietly do the wrong thing. (A text literal that merely mentions `DIM(` is not an array.)
- Letters typed into a number field are an error naming the field. JS showed `00NaN` and Go quietly turned `abc`, and even `12x`, into 0. A blank number field reads as zero. Only plain numbers are numbers: `1_000`, `0x10`, `inf` and `1,5` are not.
- Dividing by zero, in an expression or with `DIV`, is an error instead of Infinity.
- Text is counted in characters. Go's `%LEN` and `%SUBST` counted bytes (`%LEN('café')` was 5, and `%SUBST` could split a character), and JS counted UTF-16 units (an emoji was 2). Go's `%SUBST` with one argument indexed past its slice and would have panicked, and JS's `%SUBST` mishandled a start before the first character.
- Only plain numbers are numbers in arithmetic and ordering as well: JS read `'0x10' * 1` as 16, and Go read `'1_000' * 1` as 1000.
- Numbers become text as every digit when whole and the shortest round-trip digits otherwise, never in exponent form, in all three ports. Go printed whole numbers past 9.2e18 incorrectly (it went through a 64-bit integer).
- A stray `ELSE`, `ENDIF`, `ENDDO`, `LEAVE`, `WHEN`, `OTHER` or `ENDSL` is a clean error (it crashed JS with a `TypeError`), and a `DOW`, `IF` or `SELECT` left open is a compile error naming it (both ports compiled it and crashed later).
- JS no longer crashes when resumed with nothing (`gen.next()`).
- Conditioning indicators (columns 9 to 11) are honored. Both ports read them and then ignored them, so `C   71   EVAL ...` ran whether or not indicator 71 was on. One on a block-structure op (`IF`, `DOW`, `SELECT`, ...) is an error, since skipping it would break the jumps, and one that isn't `nn`, `Nnn` or `LR` is an error too.
- A file name that isn't an object name (`../x`, `a/b`) is an error, as in the Python port, so a file name can never be a path.

### Added

- **`DISK` files on SQLite**, with the Python port's keyed-access model and its tests: `CHAIN`, `SETLL`, `SETGT`, `READ`, `READE`, `READP`, `READPE`, `WRITE`, `UPDATE`, `DELETE`, `KLIST`/`KFLD`, `%EOF`, `%FOUND` and `%EQUAL`, with resulting indicators in columns 71 to 76. Physical-file DDS is parsed by `parsePf` (JS) and `ParsePF` (Go), and every F-spec is now collected (`files`/`Files`; `file` is still the first `WORKSTN` one). SQLite stays out of the core: JS loads `better-sqlite3` (an optional peer dependency, Node 20 or newer) the first time a `Database` is created, and Go keeps `modernc.org/sqlite` v1.34.5, pure Go, in the separate `sqlitedb` package. New entry points: `runProgram(rpg, dds, { db, pfs })` (JS), `RunWith(prog, dds, RunOptions{DB, PFs})` and `BuildVarsWith` (Go). Examples: `examples/customer-inquiry.js` and `go/examples/customer-inquiry`. 98 parity cases run whole programs against seeded tables and compare every table afterward.
- **The built-in functions.** JS and Go had three (`%TRIM`, `%LEN`, `%SUBST`); they now have all twenty core functions the Python port has: `%TRIML`, `%TRIMR`, `%UPPER`, `%LOWER`, `%SCAN`, `%REPLACE`, `%CHAR`, `%DEC`, `%DECH`, `%INT`, `%INTH`, `%ABS`, `%SQRT`, `%REM`, `%DIV`, `%MIN`, `%MAX`. Also the `NOT` operator and the `*BLANKS` and `*ZEROS` constants. Go's are in the new `bifs.go`. `tools/parity/check.py` runs about 160 cases of them through all three ports, and mutation testing confirms it catches a break in any one function in any one port.
- `numericFields` (JS) / `NumericFields` (Go) on the screen data: the input fields that hold numbers, so a front end can refuse letters as they are typed.

## 1.1.0 (Python port only), 2026-10-10

The JS and Go ports stay at 1.0.0. **Requires Python 3.12 or newer; tested on 3.12, 3.13 and 3.14** (CI runs all three).

The Python port grew from a screen-and-calculation interpreter into a runtime that runs real RPG programs with files, reports and calls between programs, with no IBM i. It was built in milestones; the roadmap in the README tracks them.

### Added

**A command line, `rpgle`** (milestone 1)
- `rpgle run prog.rpgle` draws each `EXFMT` screen as a 24x80 grid, takes typed input and function keys, and works over SSH, in pipes and in CI. Ctrl-C exits quietly with code 130.
- `rpgle load file.pf data.csv --db shop.db` fills a DISK file from a CSV.
- Flags: `--dspf`, `--db`, `--pf-dir`, `-I` (include and program folders), `-D` (define a name), `--spool-dir`, `--page-length`, `--overflow-line`.

**DISK files on SQLite** (milestone 2)
- `CHAIN`, `SETLL`, `SETGT`, `READ`, `READE`, `READP`, `READPE`, `WRITE`, `UPDATE`, `DELETE`, `KLIST`/`KFLD`, `%EOF`, `%FOUND`, `%EQUAL`, with resulting indicators in columns 71-76.
- Physical-file DDS (`.pf`): record format, fields, `K` keys, `UNIQUE`. Partial keys, arrival-sequence files, `*LOVAL`/`*HIVAL`.
- A file's position is stored as a key, not a database cursor, so deleting or updating inside a read loop is safe.
- Conditioning indicators in columns 9-11 (`C  71`, `C N71`), which were parsed before but ignored.

**Free-form RPG** (milestone 3)
- `**FREE` source: `dcl-s`, `dcl-c`, `dcl-f`, `dcl-ds`, `dcl-proc`/`dcl-pi`/`dcl-pr`, `if`/`elseif`, `dow`, `dou`, `for`, `select`, `iter`, `leave`, `+=`, `NOT`, `ind`, `varchar`.
- Procedures: by-reference, `const` and `value` parameters, `options(*nopass)`, return values, recursion, `callp` and calls inside expressions; fresh locals per call.
- Data structures: `qualified`, `likerec`, `likeds`, `extname`; reading a record into one (`chain key file ds`); `clear`.
- Built-in functions: `%CHAR`, `%DEC`/`%DECH`, `%INT`/`%INTH`, `%ABS`, `%SQRT`, `%REM`, `%DIV`, `%MIN`/`%MAX`, `%SCAN`, `%REPLACE`, `%UPPER`/`%LOWER`, `%TRIML`/`%TRIMR`, `%ELEM`, `%LOOKUP`.
- Arrays: `dim(n)` on `dcl-s` and `dcl-ds`, `sorta`, whole-array assignment, array parameters.

**Includes, calls and printing** (milestone 4)
- `/COPY` and `/INCLUDE` with `/DEFINE`, `/UNDEFINE`, `/IF [NOT] DEFINED`, `/ELSEIF`, `/ELSE`, `/ENDIF`, `/EOF`; errors name the copybook and its line; includes can't leave the program's folder or an `-I` folder.
- Calls between programs, found by name in the caller's folder then `-I` folders: free-form `dcl-pr ... extpgm` and the program's own `dcl-pi`, and fixed-form `CALL`/`PARM`/`PLIST`/`*ENTRY`. A program that ends with `*INLR` off stays active and keeps its state; a program can't call itself.
- Printer files: `.prtf` DDS, `WRITE` of a record format, page layout (`SKIPB`, `SKIPA`, `SPACEB`, `SPACEA`, absolute/relative/same-line positions), overflow (`OFLIND`, `*INOA`-`*INOG`, `*INOV`), `PAGNBR`, edit codes `1 2 3 4 A B C D J K L M Z`, text spool output.

**Examples:** `custinq` (fixed and free-form), `custinq-copy`, `custinq-call` with `custlookup`, `custreport` with `custrpt.prtf`, and a `qrpglesrc/` copybook.

### Changed (behavior corrections, Python only)

These are fixes. JS and Go still have the old behavior (see "Port parity" in the README).

- Character comparison ignores trailing blanks, as RPG does: `name = 'BOB'` is now true for a 20-character field holding `BOB`.
- `+` joins two texts; text mixed with a number, or `-` on text, is an error that says to use `%CHAR` or `%DEC`, instead of producing `NaN`.
- A numeric field with decimals is shown with its decimal point (`0000048.75`), not rounded to a whole number.
- `EXFMT` format names, file names and variable names are case-insensitive.
- A fixed-form `DIM` keyword and any O-spec are now errors. They were silently ignored, so a program could run and quietly print nothing.
- Built-in functions now reject a position, length or count that is not a number (it was a raw `ValueError`), limit `%DEC`'s decimals to 0 to 63, and print numbers in plain decimal, never exponent form.
- Numeric text is strict: only an optional sign, ASCII digits, an optional decimal point and an optional exponent are numbers. Python's own `float()` also accepts `1_000` and Arabic-Indic digits, which JS and Go reject, so Python was tightened to match.
- `requires-python` is now `>=3.12` (it said `>=3.9`, which was never tested). Nothing in the code needs anything newer than 3.9, so older versions may well work, but they are unsupported until someone runs the suite on them.
- `parse_rpgle()` takes `path`, `include_dirs` and `defines`; `run_program()` takes `db`, `pfs`, `loader` and `spool`; `build_vars()` takes `pfs` and `prtfs`. All are optional, so existing callers are unaffected.

### Fixed

Found by reviewing the new code before release, and by feeding the parsers and interpreter more than two million malformed inputs. A small, deterministic version of that fuzzing now runs in the test suite (`tests/test_fuzz.py`).

- **Path traversal through file names.** A `dcl-f ../outside/leak printer;` (or the fixed-form equivalent) read a `.prtf`, `.pf` or `.dspf` file from outside the program's folder. File names must now be IBM i object names (letters, digits, `_ $ # @`), checked where they enter the parser and again where they become a path. Includes and program calls were already restricted; they now have tests for symlinks, absolute paths and `..`.
- **Typing letters into a number field crashed the program** with a Python traceback. The interpreter now says `'abc' is not a number, so it can't be put in the numeric field custno`; a blank numeric field reads as zero; and the `rpgle` command refuses letters in a numeric field as you type and asks again. `ScreenData` gained an optional `numeric_fields` for front ends that want to do the same.
- Division by zero (`1 / 0`, fixed-form `DIV`) is an error, not a `ZeroDivisionError`.
- A `DOW`, `DOU`, `FOR`, `IF` or `SELECT` with no matching end is an error at compile time, not a crash on a missing jump address.
- Malformed numbers in a fixed-form D-spec, display DDS, physical DDS or printer DDS length, decimals, line or position column are errors naming the field, not a raw `ValueError`. So are an empty `dcl-f`, negating text (`-'a'`), a control character in a `/COPY` name, and a name too long for the filesystem (which raised `OSError` on Python 3.13 but not 3.14, so it was caught only by running the fuzz test on the version CI uses).

### Not supported (each is an error, not a silent skip)

O-specs and program-described files; `extproc` and service programs; `MONITOR`, `%ERROR` and the `(E)` extender; date, time and pointer types; arrays inside data structures; `DESCEND` keys and joined logical files; overprinting and `DATE`/`TIME` print fields; `/IF` conditions other than `DEFINED`. The full list is in [`docs/LANGUAGE.md`](./docs/LANGUAGE.md) under "What's Explicitly Out of Scope".

### Documentation

New or rewritten: the free-form, data structure, procedure, array, `/COPY`, program-call, printer-file and DISK-file sections of `docs/LANGUAGE.md`; physical-file and printer-file DDS in `docs/DDS_REFERENCE.md`; a dozen new glossary terms; the Python API reference and module map; the README's "What you can run today", "Status by language" and "Port parity".

## 1.0.0

The original release: a zero-dependency RPG IV and DDS parser and interpreter for JS, Go and Python, with fixed-form parsing, `EXFMT` as a generator (or goroutine, in Go), the core opcodes, and display-file DDS.
