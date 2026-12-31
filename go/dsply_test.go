package rpgle_test

// DSPLY: the opcode a PUB400-testing user asked for, since it's how they see
// results on a real IBM i screen. Not a DDS record format, so ScreenData.Dsply
// is set instead of FormatName/Fields.

import (
	"strings"
	"testing"

	rpgle "github.com/wren-creator/rpgle_library/go"
)

func runDsply(t *testing.T, lines ...string) (*rpgle.Runner, *rpgle.ScreenData) {
	t.Helper()
	prog, err := rpgle.ParseRPGLE(strings.Join(lines, "\n") + "\n")
	if err != nil {
		t.Fatal(err)
	}
	dds, err := rpgle.ParseDDS("")
	if err != nil {
		t.Fatal(err)
	}
	r := rpgle.Run(prog, dds)
	screen, done, err := r.Next(nil)
	if err != nil {
		t.Fatal(err)
	}
	if done {
		t.Fatal("program ended before yielding a DSPLY")
	}
	return r, screen
}

func TestDsplyAQuotedLiteral(t *testing.T) {
	_, screen := runDsply(t, cspec("DSPLY", cspecOpts{factor2: "'HELLO'"}))
	if screen.Dsply == nil || screen.Dsply.Message != "HELLO" || screen.Dsply.ResponseField != "" {
		t.Errorf("Dsply = %+v, want message HELLO, no response field", screen.Dsply)
	}
}

func TestDsplyABareNumericLiteral(t *testing.T) {
	_, screen := runDsply(t, cspec("DSPLY", cspecOpts{factor2: "42"}))
	if screen.Dsply.Message != "42" {
		t.Errorf("message = %q, want 42", screen.Dsply.Message)
	}
}

func TestDsplyACharacterField(t *testing.T) {
	_, screen := runDsply(t, dspec("MSG", 5, "", "'HI'"), cspec("DSPLY", cspecOpts{factor2: "msg"}))
	if screen.Dsply.Message != "HI   " {
		t.Errorf("message = %q, want %q", screen.Dsply.Message, "HI   ")
	}
}

func TestDsplyANumericFieldShowsNoLeadingZeroAndNoPadding(t *testing.T) {
	_, screen := runDsply(t,
		dspec("AMT", 9, "2", ""),
		cspec("EVAL", cspecOpts{factor2: "amt = 4.5"}),
		cspec("DSPLY", cspecOpts{factor2: "amt"}),
	)
	if screen.Dsply.Message != "4.50" {
		t.Errorf("message = %q, want 4.50", screen.Dsply.Message)
	}
}

func TestDsplyANegativeNumericFieldDropsTheLeadingZeroToo(t *testing.T) {
	_, screen := runDsply(t,
		dspec("AMT", 9, "2", ""),
		cspec("EVAL", cspecOpts{factor2: "amt = -0.01"}),
		cspec("DSPLY", cspecOpts{factor2: "amt"}),
	)
	if screen.Dsply.Message != "-.01" {
		t.Errorf("message = %q, want -.01", screen.Dsply.Message)
	}
}

func TestDsplyAnUnknownFieldIsAnErrorNotACrash(t *testing.T) {
	prog, err := rpgle.ParseRPGLE(cspec("DSPLY", cspecOpts{factor2: "nope"}) + "\n")
	if err != nil {
		t.Fatal(err)
	}
	dds, _ := rpgle.ParseDDS("")
	_, _, err = rpgle.Run(prog, dds).Next(nil)
	if err == nil {
		t.Fatal("want an error, got none")
	}
}

func TestDsplyWithAResponseFieldWaitsThenResumes(t *testing.T) {
	r, screen := runDsply(t,
		dspec("RESP", 10, "", ""),
		cspec("DSPLY", cspecOpts{factor2: "'Your name?'", result: "RESP"}),
		cspec("DSPLY", cspecOpts{factor2: "resp"}),
	)
	if screen.Dsply.Message != "Your name?" || screen.Dsply.ResponseField != "RESP" || screen.Dsply.Length != 10 {
		t.Errorf("Dsply = %+v, want Your name?/RESP/10", screen.Dsply)
	}
	screen2, _, err := r.Next(&rpgle.Resume{Values: map[string]string{"RESP": "Bob"}})
	if err != nil {
		t.Fatal(err)
	}
	if screen2.Dsply.Message != "Bob       " {
		t.Errorf("message = %q, want %q", screen2.Dsply.Message, "Bob       ")
	}
}

func TestDsplyABlankNumericResponseReadsAsZero(t *testing.T) {
	r, _ := runDsply(t,
		dspec("RESP", 5, "0", ""),
		cspec("DSPLY", cspecOpts{factor2: "'?'", result: "RESP"}),
		cspec("DSPLY", cspecOpts{factor2: "resp"}),
	)
	screen2, _, err := r.Next(&rpgle.Resume{Values: map[string]string{"RESP": "   "}})
	if err != nil {
		t.Fatal(err)
	}
	if screen2.Dsply.Message != "0" {
		t.Errorf("message = %q, want 0", screen2.Dsply.Message)
	}
}

func TestDsplyLeavingTheResponseOutLeavesTheFieldUnchanged(t *testing.T) {
	r, _ := runDsply(t,
		dspec("RESP", 5, "0", "9"),
		cspec("DSPLY", cspecOpts{factor2: "'?'", result: "RESP"}),
		cspec("DSPLY", cspecOpts{factor2: "resp"}),
	)
	screen2, _, err := r.Next(&rpgle.Resume{Values: map[string]string{}})
	if err != nil {
		t.Fatal(err)
	}
	if screen2.Dsply.Message != "9" {
		t.Errorf("message = %q, want 9", screen2.Dsply.Message)
	}
}

func TestDsplyTheProgramStillEndsNormallyAfter(t *testing.T) {
	r, _ := runDsply(t, cspec("DSPLY", cspecOpts{factor2: "'bye'"}), cspec("EVAL", cspecOpts{factor2: "*inlr = *on"}))
	_, done, err := r.Next(&rpgle.Resume{Values: map[string]string{}})
	if err != nil {
		t.Fatal(err)
	}
	if !done {
		t.Error("want the program to have ended")
	}
}
