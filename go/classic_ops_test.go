package rpgle_test

// The classic fixed-form ops a PUB400-testing user asked for: SETON/SETOF,
// Z-ADD, ADD/SUB/MULT. (DIV/MVR were already covered elsewhere in this
// package.) Each program ends with EXFMT against an all-output record
// format so the result can be read back as rendered screen text.

import (
	"strings"
	"testing"

	rpgle "github.com/wren-creator/rpgle_library/go"
)

var classicOpsDDS = ddsText(
	dspfLine("R", "REC", "", "", "", "", "", ""),
	dspfLine("", "A", "7", "", "2", "", "3", "2"),
	dspfLine("", "B", "7", "", "2", "", "3", "15"),
	dspfLine("", "RESULT", "9", "", "2", "", "3", "28"),
)

const classicOpsFSpec = "     FREC       CF   E             WORKSTN"

func runClassicOps(t *testing.T, lines ...string) []string {
	t.Helper()
	src := strings.Join(append([]string{classicOpsFSpec}, append(lines, cspec("EXFMT", cspecOpts{factor2: "REC"}))...), "\n") + "\n"
	dds, err := rpgle.ParseDDS(classicOpsDDS)
	if err != nil {
		t.Fatal(err)
	}
	prog, err := rpgle.ParseRPGLE(src)
	if err != nil {
		t.Fatal(err)
	}
	screen, _, err := rpgle.Run(prog, dds).Next(nil)
	if err != nil {
		t.Fatal(err)
	}
	texts := make([]string, len(screen.Fields))
	for i, f := range screen.Fields {
		texts[i] = f.Text
	}
	return texts
}

func TestAdd(t *testing.T) {
	fields := runClassicOps(t,
		cspec("EVAL", cspecOpts{factor2: "a = 1.5"}),
		cspec("EVAL", cspecOpts{factor2: "b = 2.75"}),
		cspec("ADD", cspecOpts{factor1: "a", factor2: "b", result: "result"}),
	)
	if fields[2] != "0000004.25" {
		t.Errorf("result = %q, want 0000004.25", fields[2])
	}
}

func TestAddWithBlankFactor1Accumulates(t *testing.T) {
	fields := runClassicOps(t,
		cspec("EVAL", cspecOpts{factor2: "result = 5"}),
		cspec("EVAL", cspecOpts{factor2: "b = 3"}),
		cspec("ADD", cspecOpts{factor2: "b", result: "result"}),
	)
	if fields[2] != "0000008.00" {
		t.Errorf("result = %q, want 0000008.00", fields[2])
	}
}

func TestSub(t *testing.T) {
	fields := runClassicOps(t,
		cspec("EVAL", cspecOpts{factor2: "a = 5"}),
		cspec("EVAL", cspecOpts{factor2: "b = 1.5"}),
		cspec("SUB", cspecOpts{factor1: "a", factor2: "b", result: "result"}),
	)
	if fields[2] != "0000003.50" {
		t.Errorf("result = %q, want 0000003.50", fields[2])
	}
}

func TestSubWithBlankFactor1(t *testing.T) {
	fields := runClassicOps(t,
		cspec("EVAL", cspecOpts{factor2: "result = 10"}),
		cspec("EVAL", cspecOpts{factor2: "b = 4"}),
		cspec("SUB", cspecOpts{factor2: "b", result: "result"}),
	)
	if fields[2] != "0000006.00" {
		t.Errorf("result = %q, want 0000006.00", fields[2])
	}
}

func TestMult(t *testing.T) {
	fields := runClassicOps(t,
		cspec("EVAL", cspecOpts{factor2: "a = 2.5"}),
		cspec("EVAL", cspecOpts{factor2: "b = 4"}),
		cspec("MULT", cspecOpts{factor1: "a", factor2: "b", result: "result"}),
	)
	if fields[2] != "0000010.00" {
		t.Errorf("result = %q, want 0000010.00", fields[2])
	}
}

func TestMultWithBlankFactor1(t *testing.T) {
	fields := runClassicOps(t,
		cspec("EVAL", cspecOpts{factor2: "result = 3"}),
		cspec("EVAL", cspecOpts{factor2: "b = 3"}),
		cspec("MULT", cspecOpts{factor2: "b", result: "result"}),
	)
	if fields[2] != "0000009.00" {
		t.Errorf("result = %q, want 0000009.00", fields[2])
	}
}

func TestALiteralFactorWorksToo(t *testing.T) {
	fields := runClassicOps(t,
		cspec("EVAL", cspecOpts{factor2: "a = 1"}),
		cspec("ADD", cspecOpts{factor1: "a", factor2: "41.5", result: "result"}),
	)
	if fields[2] != "0000042.50" {
		t.Errorf("result = %q, want 0000042.50", fields[2])
	}
}

func TestZAddALiteral(t *testing.T) {
	fields := runClassicOps(t, cspec("Z-ADD", cspecOpts{factor2: "123.45", result: "result"}))
	if fields[2] != "0000123.45" {
		t.Errorf("result = %q, want 0000123.45", fields[2])
	}
}

func TestZAddOverwritesWhateverWasThereBefore(t *testing.T) {
	fields := runClassicOps(t,
		cspec("EVAL", cspecOpts{factor2: "result = 999"}),
		cspec("Z-ADD", cspecOpts{factor2: "1", result: "result"}),
	)
	if fields[2] != "0000001.00" {
		t.Errorf("result = %q, want 0000001.00", fields[2])
	}
}

func TestZAddAField(t *testing.T) {
	fields := runClassicOps(t,
		cspec("EVAL", cspecOpts{factor2: "a = 7.1"}),
		cspec("Z-ADD", cspecOpts{factor2: "a", result: "result"}),
	)
	if fields[2] != "0000007.10" {
		t.Errorf("result = %q, want 0000007.10", fields[2])
	}
}

func TestSetonTurnsOnTheNamedIndicator(t *testing.T) {
	fields := runClassicOps(t,
		cspec("SETON", cspecOpts{hi: "55"}),
		cspec("IF", cspecOpts{factor2: "*in55 = *on"}),
		cspec("EVAL", cspecOpts{factor2: "result = 1"}),
		cspec("ELSE", cspecOpts{}),
		cspec("EVAL", cspecOpts{factor2: "result = 2"}),
		cspec("ENDIF", cspecOpts{}),
	)
	if fields[2] != "0000001.00" {
		t.Errorf("result = %q, want 0000001.00", fields[2])
	}
}

func TestSetofTurnsItBackOff(t *testing.T) {
	fields := runClassicOps(t,
		cspec("EVAL", cspecOpts{factor2: "*in55 = *on"}),
		cspec("SETOF", cspecOpts{hi: "55"}),
		cspec("IF", cspecOpts{factor2: "*in55 = *on"}),
		cspec("EVAL", cspecOpts{factor2: "result = 1"}),
		cspec("ELSE", cspecOpts{}),
		cspec("EVAL", cspecOpts{factor2: "result = 2"}),
		cspec("ENDIF", cspecOpts{}),
	)
	if fields[2] != "0000002.00" {
		t.Errorf("result = %q, want 0000002.00", fields[2])
	}
}

func TestSetonCanSetAllThreeIndicatorSlotsAtOnce(t *testing.T) {
	fields := runClassicOps(t,
		cspec("SETON", cspecOpts{hi: "10", lo: "20", eq: "30"}),
		cspec("IF", cspecOpts{factor2: "*in10 = *on and *in20 = *on and *in30 = *on"}),
		cspec("EVAL", cspecOpts{factor2: "result = 1"}),
		cspec("ELSE", cspecOpts{}),
		cspec("EVAL", cspecOpts{factor2: "result = 2"}),
		cspec("ENDIF", cspecOpts{}),
	)
	if fields[2] != "0000001.00" {
		t.Errorf("result = %q, want 0000001.00", fields[2])
	}
}

func TestSetonLRTurnsOnINLR(t *testing.T) {
	fields := runClassicOps(t,
		cspec("SETON", cspecOpts{eq: "LR"}),
		cspec("IF", cspecOpts{factor2: "*inlr = *on"}),
		cspec("EVAL", cspecOpts{factor2: "result = 1"}),
		cspec("ELSE", cspecOpts{}),
		cspec("EVAL", cspecOpts{factor2: "result = 2"}),
		cspec("ENDIF", cspecOpts{}),
	)
	if fields[2] != "0000001.00" {
		t.Errorf("result = %q, want 0000001.00", fields[2])
	}
}

func TestSetofLRTurnsItBackOff(t *testing.T) {
	fields := runClassicOps(t,
		cspec("EVAL", cspecOpts{factor2: "*inlr = *on"}),
		cspec("SETOF", cspecOpts{eq: "LR"}),
		cspec("IF", cspecOpts{factor2: "*inlr = *on"}),
		cspec("EVAL", cspecOpts{factor2: "result = 1"}),
		cspec("ELSE", cspecOpts{}),
		cspec("EVAL", cspecOpts{factor2: "result = 2"}),
		cspec("ENDIF", cspecOpts{}),
	)
	if fields[2] != "0000002.00" {
		t.Errorf("result = %q, want 0000002.00", fields[2])
	}
}
