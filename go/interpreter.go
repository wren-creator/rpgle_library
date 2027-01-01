package rpgle

import (
	"errors"
	"fmt"
	"math"
	"math/big"
	"regexp"
	"sort"
	"strings"
)

// interpreter.go
// ─────────────────────────────────────────────────────────────────
// Runs a parsed RPGLE program (see rpgle.go) against its WORKSTN
// display file (see dds.go). Real RPG's EXFMT ("write a format, then
// read it") maps onto Run()/Runner.Next(): the program runs in its
// own goroutine and blocks on a channel send at EXFMT, resuming once
// the caller calls Next() with the operator's response. This mirrors
// the JS port's generator .next()/.next(resume) contract as closely
// as a language without generators can -- see docs/LANGUAGE.md's
// "EXFMT Yield/Resume Contract" section.
//
// Supported opcode subset (see docs/LANGUAGE.md for the full RPGLE
// subset this library implements, and what's explicitly out of
// scope): EVAL, IF/ELSE/ENDIF, DOW/ENDDO, LEAVE, SELECT/WHEN/OTHER/
// ENDSL, EXSR/BEGSR/ENDSR, EXFMT, DIV/MVR, ADD/SUB/MULT, Z-ADD,
// MOVE/MOVEL, SETON/SETOF, DSPLY, RETURN.

// Var is one program variable's current type/length/value.
type Var struct {
	Type   byte // 'A' (alpha) or 'N' (numeric)
	Length int
	Dec    int
	Value  Value
}

// BuildVars builds the program's variable table: every named DDS
// field across every record format of the externally-described
// WORKSTN file becomes a program variable (first definition in source
// order wins on a name collision), plus D-spec standalone fields
// (definition type 'S' only).
func BuildVars(prog *Program, dds *DDS) map[string]*Var {
	return BuildVarsWith(prog, dds, nil)
}

// BuildVarsWith is BuildVars for a program with DISK files: after the display
// fields, every field of each DISK file's record format becomes a variable too
// (pfs is keyed by upper-case file name).
func BuildVarsWith(prog *Program, dds *DDS, pfs map[string]*PhysicalFile) map[string]*Var {
	vars := map[string]*Var{}

	for _, fmtName := range dds.FormatOrder {
		format := dds.Formats[fmtName]
		for _, f := range format.Fields {
			if f.Kind != "field" {
				continue
			}
			key := strings.ToLower(f.Name)
			if _, exists := vars[key]; exists {
				continue
			}
			if f.DType == "A" {
				vars[key] = &Var{Type: 'A', Length: f.Length, Dec: 0, Value: StringValue(strings.Repeat(" ", f.Length))}
			} else {
				dec := 0
				if f.Dec != nil {
					dec = *f.Dec
				}
				vars[key] = &Var{Type: 'N', Length: f.Length, Dec: dec, Value: DecValue(decZero(dec))}
			}
		}
	}

	for _, fs := range prog.Files {
		pf := pfs[strings.ToUpper(fs.Name)]
		if pf == nil || !strings.EqualFold(fs.Device, "DISK") {
			continue
		}
		for _, f := range pf.Fields {
			key := strings.ToLower(f.Name)
			if _, exists := vars[key]; exists {
				continue
			}
			if f.DType == "A" {
				vars[key] = &Var{Type: 'A', Length: f.Length, Value: StringValue(strings.Repeat(" ", f.Length))}
			} else {
				vars[key] = &Var{Type: 'N', Length: f.Length, Dec: f.Dec, Value: DecValue(decZero(f.Dec))}
			}
		}
	}

	for _, d := range prog.DSpecs {
		if d.DefType != "S" {
			continue
		}
		key := strings.ToLower(d.Name)
		if d.Dec == nil {
			init := ""
			if d.Init != nil {
				init = strings.Trim(*d.Init, "'")
			}
			vars[key] = &Var{Type: 'A', Length: d.Length, Dec: 0, Value: StringValue(padEndTrunc(init, d.Length))}
		} else {
			// Exact decimal, even for an INZ literal: 19.99 keeps every
			// digit instead of picking up binary-float noise (see
			// decimal.go).
			val := decZero(*d.Dec)
			if d.Init != nil {
				if parsed, err := DecFromText(*d.Init); err == nil {
					val = parsed
				}
			}
			vars[key] = &Var{Type: 'N', Length: d.Length, Dec: *d.Dec, Value: DecValue(val.Quantize(*d.Dec, "down"))}
		}
	}

	return vars
}

// instr is one compiled, jump-resolved instruction. Fields are
// deliberately overloaded per-opcode (mirroring the JS port's loosely
// typed instruction objects) rather than split into a separate struct
// per opcode -- there are few enough opcodes that a flat struct reads
// more directly against the JS source it's ported from.
type instr struct {
	Op          string
	Expr        string // EVAL/IF/DOW/WHEN expression source
	FalseTarget int    // IF/DOW/WHEN false-branch target; -1 if unset
	Target      int    // JMP/LEAVE/ENDDO jump target; -1 if unset
	SubTarget   string // EXSR: subroutine name to call
	Format      string // EXFMT: record format name
	Factor1     string // DIV: factor1
	Factor2     string // DIV: factor2
	Result      string // DIV/MVR: result field name, KFLD: key field name

	// Conditioning indicator (columns 9-11): the op runs only when the
	// indicator is in the state the line asks for. Nil means always.
	Cond *indCond
	// Resulting indicators (columns 71-76) of the file opcodes.
	IndHi, IndLo, IndEq string
}

type indCond struct {
	negated bool
	num     string
}

// noCondOps expand into jumps, so skipping one on a condition would
// desynchronize the jump targets. Real RPG allows conditioning these; here
// it's rejected loudly rather than run wrong.
var noCondOps = map[string]bool{
	"IF": true, "ELSE": true, "ENDIF": true, "DOW": true, "ENDDO": true, "SELECT": true,
	"WHEN": true, "OTHER": true, "ENDSL": true, "BEGSR": true, "ENDSR": true, "KLIST": true, "KFLD": true,
}

var condRe = regexp.MustCompile(`(?i)^(N?)(\d\d|LR)$`)

// parseCond reads columns 9-11: an indicator that must be on, or N and one
// that must be off.
func parseCond(raw string) (*indCond, error) {
	if raw == "" {
		return nil, nil
	}
	m := condRe.FindStringSubmatch(raw)
	if m == nil {
		return nil, fmt.Errorf("unsupported conditioning indicator: '%s'", raw)
	}
	return &indCond{negated: m[1] != "", num: strings.ToUpper(m[2])}, nil
}

// Compiled is a jump-resolved instruction array plus subroutine entry points.
type Compiled struct {
	Instrs      []instr
	Subroutines map[string]int
	Klists      map[string][]string // KLIST name -> its KFLD field names
}

// Compile compiles a flat C-spec statement list into a jump-resolved
// instruction array (classic backpatch compilation: IF/DOW/SELECT
// frames on a stack, each closing keyword patches the jump targets it
// owns). See docs/LANGUAGE.md's "Compile Phases" section for a worked
// example.
func Compile(statements []Statement) (*Compiled, error) {
	var instrs []instr
	subroutines := map[string]int{}
	klists := map[string][]string{}
	currentKlist := ""
	inKlist := false

	type ifFrame struct {
		ifIndex      int
		elseJmpIndex int
	}
	type dowFrame struct {
		dowIndex int
		leaves   []int
	}
	type armInfo struct {
		index   int
		isOther bool
	}
	type selFrame struct {
		arms         []armInfo
		pendingJumps []int
	}

	var ifStack []*ifFrame
	var dowStack []*dowFrame
	var selStack []*selFrame

	for _, stmt := range statements {
		start := len(instrs)
		cond, err := parseCond(stmt.Indic)
		if err != nil {
			return nil, err
		}
		if cond != nil && noCondOps[stmt.Op] {
			return nil, fmt.Errorf("conditioning indicators on %s are not supported", stmt.Op)
		}
		switch stmt.Op {
		case "EVAL":
			instrs = append(instrs, instr{Op: "EVAL", Expr: stmt.Expr})

		case "IF":
			idx := len(instrs)
			instrs = append(instrs, instr{Op: "IF", Expr: stmt.Expr, FalseTarget: -1})
			ifStack = append(ifStack, &ifFrame{ifIndex: idx, elseJmpIndex: -1})

		case "ELSE":
			if len(ifStack) == 0 {
				return nil, errors.New("ELSE with no open IF")
			}
			frame := ifStack[len(ifStack)-1]
			jmpIdx := len(instrs)
			instrs = append(instrs, instr{Op: "JMP", Target: -1})
			frame.elseJmpIndex = jmpIdx
			instrs[frame.ifIndex].FalseTarget = jmpIdx + 1

		case "ENDIF":
			if len(ifStack) == 0 {
				return nil, errors.New("ENDIF with no open IF")
			}
			frame := ifStack[len(ifStack)-1]
			ifStack = ifStack[:len(ifStack)-1]
			idx := len(instrs)
			if frame.elseJmpIndex == -1 {
				instrs[frame.ifIndex].FalseTarget = idx
			} else {
				instrs[frame.elseJmpIndex].Target = idx
			}
			instrs = append(instrs, instr{Op: "NOP"})

		case "DOW":
			idx := len(instrs)
			instrs = append(instrs, instr{Op: "DOW", Expr: stmt.Expr, FalseTarget: -1})
			dowStack = append(dowStack, &dowFrame{dowIndex: idx})

		case "LEAVE":
			if len(dowStack) == 0 {
				return nil, errors.New("LEAVE with no open DOW")
			}
			frame := dowStack[len(dowStack)-1]
			frame.leaves = append(frame.leaves, len(instrs))
			instrs = append(instrs, instr{Op: "LEAVE", Target: -1})

		case "ENDDO":
			if len(dowStack) == 0 {
				return nil, errors.New("ENDDO with no open DOW")
			}
			frame := dowStack[len(dowStack)-1]
			dowStack = dowStack[:len(dowStack)-1]
			idx := len(instrs)
			instrs[frame.dowIndex].FalseTarget = idx + 1
			for _, li := range frame.leaves {
				instrs[li].Target = idx + 1
			}
			instrs = append(instrs, instr{Op: "ENDDO", Target: frame.dowIndex})

		case "SELECT":
			selStack = append(selStack, &selFrame{})
			instrs = append(instrs, instr{Op: "NOP"})

		case "WHEN", "OTHER":
			if len(selStack) == 0 {
				return nil, fmt.Errorf("%s with no open SELECT", stmt.Op)
			}
			sframe := selStack[len(selStack)-1]
			if len(sframe.arms) > 0 {
				sframe.pendingJumps = append(sframe.pendingJumps, len(instrs))
				instrs = append(instrs, instr{Op: "JMP", Target: -1})
			}
			idx := len(instrs)
			if stmt.Op == "WHEN" {
				instrs = append(instrs, instr{Op: "WHEN", Expr: stmt.Expr, FalseTarget: -1})
			} else {
				instrs = append(instrs, instr{Op: "OTHER"})
			}
			sframe.arms = append(sframe.arms, armInfo{index: idx, isOther: stmt.Op == "OTHER"})

		case "ENDSL":
			if len(selStack) == 0 {
				return nil, errors.New("ENDSL with no open SELECT")
			}
			sframe := selStack[len(selStack)-1]
			selStack = selStack[:len(selStack)-1]
			sframe.pendingJumps = append(sframe.pendingJumps, len(instrs))
			instrs = append(instrs, instr{Op: "JMP", Target: -1})
			endslIdx := len(instrs)
			instrs = append(instrs, instr{Op: "NOP"})
			for i, arm := range sframe.arms {
				if arm.isOther {
					continue
				}
				nextIdx := endslIdx
				if i+1 < len(sframe.arms) {
					nextIdx = sframe.arms[i+1].index
				}
				instrs[arm.index].FalseTarget = nextIdx
			}
			for _, j := range sframe.pendingJumps {
				instrs[j].Target = endslIdx
			}

		case "BEGSR":
			subroutines[stmt.Factor1] = len(instrs)

		case "ENDSR":
			instrs = append(instrs, instr{Op: "ENDSR"})

		case "EXSR":
			instrs = append(instrs, instr{Op: "EXSR", SubTarget: stmt.Expr})

		case "EXFMT":
			instrs = append(instrs, instr{Op: "EXFMT", Format: stmt.Expr})

		case "DIV":
			instrs = append(instrs, instr{Op: "DIV", Factor1: stmt.Factor1, Factor2: stmt.Factor2, Result: stmt.Result})

		case "MVR":
			instrs = append(instrs, instr{Op: "MVR", Result: stmt.Result})

		case "ADD", "SUB", "MULT":
			instrs = append(instrs, instr{Op: stmt.Op, Factor1: stmt.Factor1, Factor2: stmt.Factor2, Result: stmt.Result})

		case "Z-ADD":
			instrs = append(instrs, instr{Op: "Z-ADD", Factor2: stmt.Factor2, Result: stmt.Result})

		case "MOVE", "MOVEL":
			instrs = append(instrs, instr{Op: stmt.Op, Factor2: stmt.Factor2, Result: stmt.Result})

		case "SETON", "SETOF":
			instrs = append(instrs, instr{Op: stmt.Op, IndHi: stmt.IndHi, IndLo: stmt.IndLo, IndEq: stmt.IndEq})

		case "DSPLY":
			instrs = append(instrs, instr{Op: "DSPLY", Factor2: stmt.Factor2, Result: stmt.Result})

		case "RETURN":
			instrs = append(instrs, instr{Op: "RETURN"})

		case "KLIST":
			currentKlist, inKlist = strings.ToUpper(stmt.Factor1), true
			klists[currentKlist] = nil

		case "KFLD":
			if !inKlist {
				return nil, errors.New("KFLD with no KLIST before it")
			}
			klists[currentKlist] = append(klists[currentKlist], stmt.Result)

		case "CHAIN", "SETLL", "SETGT", "READ", "READE", "READP", "READPE", "WRITE", "UPDATE", "DELETE":
			instrs = append(instrs, instr{
				Op: stmt.Op, Factor1: stmt.Factor1, Factor2: stmt.Factor2,
				IndHi: stmt.IndHi, IndLo: stmt.IndLo, IndEq: stmt.IndEq,
			})

		default:
			return nil, fmt.Errorf("unsupported RPG opcode: %s", stmt.Op)
		}
		for i := start; i < len(instrs); i++ {
			instrs[i].Cond = cond
		}
	}

	// A block left open has jump targets that were never filled in; running it
	// would crash on a missing address, so say so now.
	if len(ifStack) > 0 {
		return nil, errors.New("IF with no ENDIF")
	}
	if len(dowStack) > 0 {
		return nil, errors.New("DOW loop with no ENDDO")
	}
	if len(selStack) > 0 {
		return nil, errors.New("SELECT with no ENDSL")
	}
	return &Compiled{Instrs: instrs, Subroutines: subroutines, Klists: klists}, nil
}

var numLitRe = regexp.MustCompile(`^-?\d+(\.\d+)?$`)

func readValue(vars map[string]*Var, name string) (Value, error) {
	key := strings.ToLower(strings.TrimSpace(name))
	v, ok := vars[key]
	if !ok {
		return Value{}, fmt.Errorf("unknown RPG variable: %s", name)
	}
	return v.Value, nil
}

// dsplyText reads DSPLY's factor2: a quoted literal, a bare numeric
// literal, or a field (character or numeric) to show. A field is
// rendered the way %CHAR would show it (no leading zero before the
// decimal point, no zero/blank padding to the field's declared width)
// rather than the way a DDS screen field is, since a program message is
// free text on a line, not a fixed-width screen position.
func dsplyText(vars map[string]*Var, operand string, ctx *Context) (string, error) {
	if operand == "" {
		return "", nil
	}
	op := strings.TrimSpace(operand)
	if strings.HasPrefix(op, "'") && strings.HasSuffix(op, "'") && len(op) >= 2 {
		return op[1 : len(op)-1], nil
	}
	if numLitRe.MatchString(op) {
		return op, nil
	}
	key := strings.ToLower(op)
	v, ok := vars[key]
	if !ok {
		return "", fmt.Errorf("unknown RPG variable: %s", operand)
	}
	if v.Type == 'A' {
		return v.Value.text()
	}
	result, err := EvalExpr(fmt.Sprintf("%%CHAR(%s)", op), ctx)
	if err != nil {
		return "", err
	}
	return result.text()
}

// numericOperand reads a DIV/MVR factor as an exact Dec -- every numeric
// var is one (see BuildVarsWith), so DIV's quotient and MVR's remainder
// stay exact too, not a float64 approximation of them.
func numericOperand(vars map[string]*Var, operand string) (Dec, error) {
	if numLitRe.MatchString(operand) {
		return DecFromText(operand)
	}
	v, err := readValue(vars, operand)
	if err != nil {
		return Dec{}, err
	}
	return DecFrom(v)
}

var (
	assignIndRe  = regexp.MustCompile(`(?i)^\*IN(\d\d)$`)
	assignInlrRe = regexp.MustCompile(`(?i)^\*INLR$`)
)

// decDigitString is d's unsigned digit string at decimals decimal places,
// zero-padded (or, if somehow longer, trimmed from the left) to exactly
// length digits -- the decimal point isn't part of it, since MOVE/MOVEL
// shifts digit positions, not decimal-aligned magnitudes.
func decDigitString(d Dec, length, decimals int) string {
	s := d.Abs().Quantize(decimals, "down").Magnitude.String()
	if len(s) < length {
		s = strings.Repeat("0", length-len(s)) + s
	}
	if len(s) > length {
		s = s[len(s)-length:]
	}
	return s
}

// moveTextOperand reads factor 2 of a MOVE/MOVEL targeting a character
// result, as the raw characters that move: a quoted literal's contents, a
// character variable's current (already fixed-width) value, or -- for a
// numeric literal or variable -- its digit string, sign and decimal point
// dropped the same way a numeric result's factor 2 is read.
func moveTextOperand(vars map[string]*Var, operand string) (string, error) {
	op := strings.TrimSpace(operand)
	if strings.HasPrefix(op, "'") && strings.HasSuffix(op, "'") && len(op) >= 2 {
		return op[1 : len(op)-1], nil
	}
	key := strings.ToLower(op)
	if v, ok := vars[key]; ok {
		if v.Type == 'A' {
			return v.Value.AsString(), nil
		}
		digits, _, err := moveNumericOperand(vars, operand)
		return digits, err
	}
	if numLitRe.MatchString(op) {
		return strings.ReplaceAll(strings.ReplaceAll(op, "-", ""), ".", ""), nil
	}
	return "", fmt.Errorf("unknown RPG variable: %s", operand)
}

// moveNumericOperand reads factor 2 of a MOVE/MOVEL targeting a numeric
// result: its unsigned digit string and whether it's negative. A quoted
// literal or character variable supplies its characters directly, digit
// or not.
func moveNumericOperand(vars map[string]*Var, operand string) (string, bool, error) {
	op := strings.TrimSpace(operand)
	if strings.HasPrefix(op, "'") && strings.HasSuffix(op, "'") && len(op) >= 2 {
		return op[1 : len(op)-1], false, nil
	}
	if numLitRe.MatchString(op) {
		digits := strings.ReplaceAll(strings.ReplaceAll(op, "-", ""), ".", "")
		return digits, strings.HasPrefix(op, "-"), nil
	}
	key := strings.ToLower(op)
	v, ok := vars[key]
	if !ok {
		return "", false, fmt.Errorf("unknown RPG variable: %s", operand)
	}
	if v.Type == 'A' {
		return v.Value.AsString(), false, nil
	}
	d, err := DecFrom(v.Value)
	if err != nil {
		return "", false, err
	}
	return decDigitString(d, v.Length, v.Dec), d.IsNegative(), nil
}

// runMove is the classic fixed-column MOVE (left=false) / MOVEL (left=true):
// factor 2's characters, or for a numeric result its unsigned digit string,
// overwrite as many of the result field's positions as factor 2 has --
// left-adjusted for MOVEL, right-adjusted for MOVE. Positions factor 2
// doesn't reach keep the result's own prior content: neither opcode
// blank- or zero-fills. A numeric result's sign changes only when the move
// replaces every one of its digit positions (factor 2 has at least as many
// digits as the result); otherwise the result keeps whatever sign it
// already had.
func runMove(vars map[string]*Var, factor2, result string, left bool) error {
	key := strings.ToLower(strings.TrimSpace(result))
	v, ok := vars[key]
	if !ok {
		return fmt.Errorf("unknown RPG variable on assignment: %s", result)
	}

	if v.Type == 'A' {
		width := v.Length
		old := padEndTrunc(v.Value.AsString(), width)
		src, err := moveTextOperand(vars, factor2)
		if err != nil {
			return err
		}
		n := min(len(src), width)
		var newVal string
		if left {
			newVal = src[:n] + old[n:width]
		} else {
			newVal = old[:width-n] + src[len(src)-n:]
		}
		v.Value = StringValue(newVal)
		return nil
	}

	oldDec, err := DecFrom(v.Value)
	if err != nil {
		return err
	}
	oldDigits := decDigitString(oldDec, v.Length, v.Dec)
	srcDigits, srcNegative, err := moveNumericOperand(vars, factor2)
	if err != nil {
		return err
	}

	n := min(len(srcDigits), v.Length)
	wholeField := len(srcDigits) >= v.Length
	var newDigits string
	if left {
		newDigits = srcDigits[:n] + oldDigits[n:v.Length]
	} else {
		newDigits = oldDigits[:v.Length-n] + srcDigits[len(srcDigits)-n:]
	}

	magnitude := new(big.Int)
	if _, ok := magnitude.SetString(newDigits, 10); !ok {
		return fmt.Errorf("%q is not a number", newDigits)
	}
	negative := oldDec.IsNegative()
	if wholeField {
		negative = srcNegative
	}
	v.Value = DecValue(Dec{Negative: negative && magnitude.Sign() != 0, Magnitude: magnitude, Scale: v.Dec})
	return nil
}

// toNumber reads a value as a number, reporting whether it was one.
func toNumber(v Value) (float64, bool) {
	switch v.Kind {
	case 'N':
		return v.Num, !math.IsNaN(v.Num) && !math.IsInf(v.Num, 0)
	case 'D':
		return v.Dec.Float64(), true
	case 'B':
		if v.Bool {
			return 1, true
		}
		return 0, true
	case 'S':
		return parseNumberText(v.Str)
	}
	return 0, false
}

func assign(vars map[string]*Var, indicators map[string]bool, lvalue string, rvalue Value) error {
	if m := assignIndRe.FindStringSubmatch(lvalue); m != nil {
		indicators[m[1]] = rvalue.AsBool()
		return nil
	}
	if assignInlrRe.MatchString(lvalue) {
		indicators["LR"] = rvalue.AsBool()
		return nil
	}
	key := strings.ToLower(strings.TrimSpace(lvalue))
	v, ok := vars[key]
	if !ok {
		return fmt.Errorf("unknown RPG variable on assignment: %s", lvalue)
	}
	if v.Type == 'A' {
		text, err := rvalue.text()
		if err != nil {
			return fmt.Errorf("%w (assigning to %s)", err, strings.TrimSpace(lvalue))
		}
		v.Value = StringValue(padEndTrunc(text, v.Length))
	} else {
		// Truncate-on-assign (no rounding) -- the real RPG default, and
		// what DIV/MVR-based modulo relies on for boundedness. Exact
		// decimal, never through a binary float -- see decimal.go for why.
		d, err := DecFrom(rvalue)
		if err != nil {
			what := "that value"
			if rvalue.Kind == 'S' {
				what = "'" + rvalue.Str + "'"
			}
			return fmt.Errorf("%s is not a number, so it can't be put in the numeric field %s", what, strings.TrimSpace(lvalue))
		}
		v.Value = DecValue(d.Quantize(v.Dec, "down"))
	}
	return nil
}

// findFormat looks a record format up by name, ignoring case.
func findFormat(dds *DDS, name string) (*Format, bool) {
	if f, ok := dds.Formats[name]; ok {
		return f, true
	}
	for key, f := range dds.Formats {
		if strings.EqualFold(key, name) {
			return f, true
		}
	}
	return nil, false
}

// formatFieldText is a field's display text. Numeric fields are zero-filled
// to their length. With decimals the decimal point is written out (so the
// field is one column wider than a real 5250 would draw it, which shows bare
// digits with an implied point): bare digits would not survive being typed
// back in, since "000004875" parses as 4875, not 48.75.
func formatFieldText(v *Var) string {
	if v.Type == 'A' {
		return v.Value.Str
	}
	n := v.Value.Dec // an exact Dec -- see decimal.go
	if v.Dec > 0 {
		body := padStartZero(n.Abs().String(), v.Length+1)
		if n.IsNegative() {
			return "-" + body[1:]
		}
		return body
	}
	if n.IsNegative() {
		width := v.Length - 1
		if width < 1 {
			width = 1
		}
		return "-" + padStartZero(n.Abs().String(), width)
	}
	return padStartZero(n.Abs().String(), v.Length)
}

// RenderedField is one field or constant, positioned and formatted,
// ready to display -- protocol-agnostic (no 5250/3270 datastream
// concerns here; that's a presentation-layer concern for the caller).
type RenderedField struct {
	Row, Col int
	Text     string
	Input    bool
	Length   int // only meaningful when Input is true
}

// Cursor is a screen position.
type Cursor struct {
	Row, Col int
}

// RenderResult is a DDS record format rendered against the current
// variable/indicator state.
type RenderResult struct {
	Fields   []RenderedField
	InputMap map[int]string // screen row -> field name
	Cursor   Cursor
}

// RenderFormat renders a DDS record format against the current
// variable/indicator state. InputMap maps each input field's screen
// row to its field name, so the caller can read input back after the
// next AID key using whatever row/field convention its own renderer
// already uses.
func RenderFormat(format *Format, vars map[string]*Var, indicators map[string]bool) RenderResult {
	var fields []RenderedField
	inputMap := map[int]string{}
	var cursor *Cursor

	conditionOk := func(conds []IndicatorCond) bool {
		for _, c := range conds {
			on := indicators[c.Num]
			fail := on
			if !c.Not {
				fail = !on
			}
			if fail {
				return false
			}
		}
		return true
	}

	for _, f := range format.Fields {
		if !conditionOk(f.Indicators) {
			continue
		}
		if f.Kind == "const" {
			fields = append(fields, RenderedField{Row: f.Row, Col: f.Col, Text: f.Text, Input: false})
			continue
		}
		v := vars[strings.ToLower(f.Name)]
		text := formatFieldText(v)
		isInput := f.Usage == "I" || f.Usage == "B"
		rf := RenderedField{Row: f.Row, Col: f.Col, Text: text, Input: isInput}
		if isInput {
			rf.Length = f.Length
		}
		fields = append(fields, rf)
		if isInput {
			name := strings.ToLower(f.Name)
			inputMap[f.Row] = name
			if cursor == nil {
				cursor = &Cursor{Row: f.Row, Col: f.Col}
			}
		}
	}

	c := Cursor{Row: 0, Col: 0}
	if cursor != nil {
		c = *cursor
	}
	return RenderResult{Fields: fields, InputMap: inputMap, Cursor: c}
}

// ScreenData is what the interpreter sends when the program hits
// EXFMT -- equivalent to the JS generator's yielded value.
type ScreenData struct {
	FormatName string
	Fields     []RenderedField
	Cursor     Cursor
	Keys       map[string]string
	InputMap   map[int]string
	// NumericFields names the input fields that hold numbers, so a front end
	// can refuse letters as they are typed, as a real terminal would.
	NumericFields []string
	// Dsply is set instead of the fields above when this "screen" is really
	// a DSPLY program message, not a DDS record format -- FormatName, Fields
	// and the rest stay at their zero value. See DsplyData.
	Dsply *DsplyData
}

// DsplyData is what Dsply, not nil, means on a ScreenData: a program
// message, not a DDS record format, so it carries only the text to show
// and, if the classic result column named one, a field the operator may
// type a reply into. Resume the same way as EXFMT, through Resume.Values
// keyed by ResponseField; leaving that key out of Values leaves the field
// exactly as it was, the same rule EXFMT's own per-field resume loop
// already follows.
type DsplyData struct {
	Message       string
	ResponseField string
	Length        int
}

// Resume is what the caller sends back to unblock the interpreter
// after EXFMT -- equivalent to the argument passed to the JS
// generator's .next(resume).
type Resume struct {
	Key    string
	Values map[string]string
}

// Runner drives one running program. Create with Run(); read the next
// screen (or completion) with Next().
type Runner struct {
	screenCh chan ScreenData
	resumeCh chan Resume
	doneCh   chan error
}

// Run starts the program in its own goroutine and returns a Runner
// for driving it. Equivalent to calling runProgram(rpgAst, ddsFormats)
// in the JS port and manually calling .next()/.next(resume) in a loop.
func Run(prog *Program, dds *DDS) *Runner {
	return RunWith(prog, dds, RunOptions{})
}

// RunOptions is what a program with DISK files needs besides its source.
type RunOptions struct {
	// DB opens the program's DISK files (see the sqlitedb package).
	DB Database
	// PFs holds the physical file definitions from ParsePF, keyed by
	// upper-case file name.
	PFs map[string]*PhysicalFile
}

// RunWith is Run for a program with DISK files.
func RunWith(prog *Program, dds *DDS, opts RunOptions) *Runner {
	r := &Runner{
		screenCh: make(chan ScreenData),
		resumeCh: make(chan Resume),
		doneCh:   make(chan error, 1),
	}
	go r.execute(prog, dds, opts)
	return r
}

// Next blocks until the next EXFMT yield, or the program finishes.
// Pass nil for resume on the first call (mirrors gen.next() with no
// argument); pass the operator's response on every call after that
// (mirrors gen.next(resume)).
func (r *Runner) Next(resume *Resume) (*ScreenData, bool, error) {
	if resume != nil {
		r.resumeCh <- *resume
	}
	select {
	case s := <-r.screenCh:
		return &s, false, nil
	case err := <-r.doneCh:
		return nil, true, err
	}
}

func (r *Runner) execute(prog *Program, dds *DDS, opts RunOptions) {
	defer func() {
		if rec := recover(); rec != nil {
			r.doneCh <- fmt.Errorf("rpgle: %v", rec)
		}
	}()

	vars := BuildVarsWith(prog, dds, opts.PFs)
	indicators := map[string]bool{}
	compiled, err := Compile(prog.Statements)
	if err != nil {
		r.doneCh <- err
		return
	}
	instrs := compiled.Instrs
	subroutines := compiled.Subroutines
	files, err := newFileRuntime(prog, opts.DB, opts.PFs, compiled.Klists)
	if err != nil {
		r.doneCh <- err
		return
	}
	ctx := &Context{Vars: vars, Indicators: indicators, FileStatus: files.status}

	var callStack []int
	pc := 0
	var lastDivRemainder Dec

	for pc < len(instrs) {
		in := instrs[pc]

		if in.Cond != nil {
			// Skipped unless the indicator is in the state the line asks for.
			if indicators[in.Cond.num] == in.Cond.negated {
				pc++
				continue
			}
		}

		switch in.Op {
		case "NOP":
			pc++

		case "ENDSR":
			if len(callStack) == 0 {
				r.doneCh <- errors.New("ENDSR with no active EXSR call")
				return
			}
			pc = callStack[len(callStack)-1]
			callStack = callStack[:len(callStack)-1]

		case "EVAL":
			lvalue, rvalueSrc, err := SplitAssignment(in.Expr)
			if err != nil {
				r.doneCh <- err
				return
			}
			rvalue, err := EvalExpr(rvalueSrc, ctx)
			if err != nil {
				r.doneCh <- err
				return
			}
			if err := assign(vars, indicators, lvalue, rvalue); err != nil {
				r.doneCh <- err
				return
			}
			pc++

		case "IF", "WHEN":
			cond, err := EvalExpr(in.Expr, ctx)
			if err != nil {
				r.doneCh <- err
				return
			}
			if cond.AsBool() {
				pc++
			} else {
				pc = in.FalseTarget
			}

		case "OTHER":
			pc++

		case "JMP":
			pc = in.Target

		case "DOW":
			cond, err := EvalExpr(in.Expr, ctx)
			if err != nil {
				r.doneCh <- err
				return
			}
			if cond.AsBool() {
				pc++
			} else {
				pc = in.FalseTarget
			}

		case "ENDDO":
			pc = in.Target

		case "LEAVE":
			pc = in.Target

		case "EXSR":
			target, ok := subroutines[in.SubTarget]
			if !ok {
				r.doneCh <- fmt.Errorf("unknown RPG subroutine: %s", in.SubTarget)
				return
			}
			callStack = append(callStack, pc+1)
			pc = target

		case "DIV":
			// Every numeric var is an exact Dec (see BuildVarsWith), so
			// DIV's quotient and MVR's remainder stay exact too, not a
			// float64 approximation of them.
			f1, err := numericOperand(vars, in.Factor1)
			if err != nil {
				r.doneCh <- err
				return
			}
			f2, err := numericOperand(vars, in.Factor2)
			if err != nil {
				r.doneCh <- err
				return
			}
			quotientInt, err := f1.QuotientTruncated(f2)
			if err != nil {
				r.doneCh <- fmt.Errorf("DIV: division by zero")
				return
			}
			quotient := decFromBigInt(quotientInt)
			lastDivRemainder = f1.Sub(quotient.Mul(f2))
			if err := assign(vars, indicators, in.Result, DecValue(quotient)); err != nil {
				r.doneCh <- err
				return
			}
			pc++

		case "MVR":
			if err := assign(vars, indicators, in.Result, DecValue(lastDivRemainder)); err != nil {
				r.doneCh <- err
				return
			}
			pc++

		case "ADD", "SUB", "MULT":
			// A blank factor1 means "accumulate into the result field"
			// (classic RPG: RESULT = RESULT +/-/* FACTOR2).
			var f1 Dec
			var err error
			if in.Factor1 != "" {
				f1, err = numericOperand(vars, in.Factor1)
			} else {
				var v Value
				if v, err = readValue(vars, in.Result); err == nil {
					f1, err = DecFrom(v)
				}
			}
			if err != nil {
				r.doneCh <- err
				return
			}
			f2, err := numericOperand(vars, in.Factor2)
			if err != nil {
				r.doneCh <- err
				return
			}
			var value Dec
			switch in.Op {
			case "ADD":
				value = f1.Add(f2)
			case "SUB":
				value = f1.Sub(f2)
			default:
				value = f1.Mul(f2)
			}
			if err := assign(vars, indicators, in.Result, DecValue(value)); err != nil {
				r.doneCh <- err
				return
			}
			pc++

		case "Z-ADD":
			f2, err := numericOperand(vars, in.Factor2)
			if err != nil {
				r.doneCh <- err
				return
			}
			if err := assign(vars, indicators, in.Result, DecValue(f2)); err != nil {
				r.doneCh <- err
				return
			}
			pc++

		case "MOVE", "MOVEL":
			if err := runMove(vars, in.Factor2, in.Result, in.Op == "MOVEL"); err != nil {
				r.doneCh <- err
				return
			}
			pc++

		case "SETON", "SETOF":
			on := in.Op == "SETON"
			for _, ind := range []string{in.IndHi, in.IndLo, in.IndEq} {
				if ind == "" {
					continue
				}
				if strings.EqualFold(ind, "LR") {
					indicators["LR"] = on
				} else {
					indicators[ind] = on
				}
			}
			pc++

		case "DSPLY":
			text, err := dsplyText(vars, in.Factor2, ctx)
			if err != nil {
				r.doneCh <- err
				return
			}
			length := 0
			if in.Result != "" {
				length = vars[strings.ToLower(in.Result)].Length
			}
			r.screenCh <- ScreenData{Dsply: &DsplyData{Message: text, ResponseField: in.Result, Length: length}}
			resume := <-r.resumeCh
			if in.Result != "" && resume.Values != nil {
				if v, ok := resume.Values[in.Result]; ok {
					if vars[strings.ToLower(in.Result)].Type == 'N' && strings.TrimSpace(v) == "" {
						v = "0"
					}
					if err := assign(vars, indicators, in.Result, StringValue(v)); err != nil {
						r.doneCh <- err
						return
					}
				}
			}
			pc++

		case "EXFMT":
			// RPG is case-insensitive: EXFMT main finds the format DDS calls MAIN.
			format, ok := findFormat(dds, in.Format)
			if !ok {
				r.doneCh <- fmt.Errorf("unknown DDS record format: %s", in.Format)
				return
			}
			rr := RenderFormat(format, vars, indicators)
			rows := make([]int, 0, len(rr.InputMap))
			for row := range rr.InputMap {
				rows = append(rows, row)
			}
			sort.Ints(rows)
			var numericFields []string
			for _, row := range rows {
				if v, ok := vars[rr.InputMap[row]]; ok && v.Type == 'N' {
					numericFields = append(numericFields, rr.InputMap[row])
				}
			}

			r.screenCh <- ScreenData{
				FormatName: format.Name,
				Fields:     rr.Fields,
				Cursor:     rr.Cursor,
				Keys:       format.Keys,
				InputMap:   rr.InputMap,

				NumericFields: numericFields,
			}
			resume := <-r.resumeCh

			// Response indicators reset before applying this read's key,
			// scoped to only the indicators this format's own CF/CA
			// keywords own (real RPG behavior -- other formats' key
			// indicators are untouched).
			for _, num := range format.Keys {
				indicators[num] = false
			}
			if indForKey, ok := format.Keys[resume.Key]; ok {
				indicators[indForKey] = true
			}

			for _, fieldName := range rr.InputMap {
				if resume.Values != nil {
					if v, ok := resume.Values[fieldName]; ok {
						if vars[fieldName].Type == 'N' && strings.TrimSpace(v) == "" {
							v = "0" // a blank numeric field reads as zero
						}
						if err := assign(vars, indicators, fieldName, StringValue(v)); err != nil {
							r.doneCh <- err
							return
						}
					}
				}
			}
			pc++

		case "RETURN":
			r.doneCh <- nil
			return

		case "CHAIN", "SETLL", "SETGT", "READ", "READE", "READP", "READPE", "WRITE", "UPDATE", "DELETE":
			err := files.exec(&in, vars,
				func(name string, v Value) error { return assign(vars, indicators, name, v) },
				func(num string, on bool) { indicators[num] = on },
				func(src string) (Value, error) { return EvalExpr(src, ctx) },
			)
			if err != nil {
				r.doneCh <- err
				return
			}
			pc++

		default:
			r.doneCh <- fmt.Errorf("unimplemented RPG instruction: %s", in.Op)
			return
		}
	}
	r.doneCh <- nil
}
