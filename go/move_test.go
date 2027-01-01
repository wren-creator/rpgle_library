package rpgle_test

// MOVE/MOVEL: classic fixed-column digit/character shifting. Verified
// against a real PUB400.com IBM i (V7R5M0, CRTBNDRPG) rather than assumed
// from memory -- a 15-line RPG program with CR1/CR2 (10A, pre-filled
// 'XXXXXXXXXX') and NR1-NR4 (5P0/7P2, pre-filled 99999/123.45) ran MOVEL
// 'AB' CR1, MOVE 'AB' CR2, MOVEL 12 NR1, MOVE 12 NR2, MOVEL -12 NR3,
// MOVEL 67 NR4, then a DISK write; DSPPFM on the resulting record read
// back CR1=ABXXXXXXXX, CR2=XXXXXXXXAB, and (via %CHAR() of each numeric
// field) NR1=12999, NR2=99912, NR3=12999 (no minus sign), NR4=67123.45.
// Each confirms one of: MOVEL is left-adjusted, MOVE is right-adjusted,
// neither blank/zero-fills the positions factor 2 doesn't reach, a
// partial-width move doesn't touch the result's sign, and a numeric
// move shifts digit positions while ignoring the decimal point entirely.

import (
	"strings"
	"testing"

	rpgle "github.com/wren-creator/rpgle_library/go"
)

// dsplyOf runs lines and returns the closing DSPLY's displayed message --
// %CHAR()'s view of the field, so a numeric result reads back with no
// padding.
func dsplyOf(t *testing.T, lines ...string) string {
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
	if done || screen.Dsply == nil {
		t.Fatal("program ended before yielding a DSPLY")
	}
	return screen.Dsply.Message
}

func TestMoveLIsLeftAdjustedAndDoesNotBlankFill(t *testing.T) {
	msg := dsplyOf(t,
		dspec("CR1", 10, "", "'XXXXXXXXXX'"),
		cspec("MOVEL", cspecOpts{factor2: "'AB'", result: "CR1"}),
		cspec("DSPLY", cspecOpts{factor2: "cr1"}),
	)
	if msg != "ABXXXXXXXX" {
		t.Errorf("message = %q, want ABXXXXXXXX", msg)
	}
}

func TestMoveIsRightAdjustedAndDoesNotBlankFill(t *testing.T) {
	msg := dsplyOf(t,
		dspec("CR2", 10, "", "'XXXXXXXXXX'"),
		cspec("MOVE", cspecOpts{factor2: "'AB'", result: "CR2"}),
		cspec("DSPLY", cspecOpts{factor2: "cr2"}),
	)
	if msg != "XXXXXXXXAB" {
		t.Errorf("message = %q, want XXXXXXXXAB", msg)
	}
}

func TestMoveLWithALongerFactor2TruncatesItsRightEnd(t *testing.T) {
	msg := dsplyOf(t,
		dspec("DST", 5, "", "'.....'"),
		cspec("MOVEL", cspecOpts{factor2: "'ABCDEFGH'", result: "DST"}),
		cspec("DSPLY", cspecOpts{factor2: "dst"}),
	)
	if msg != "ABCDE" {
		t.Errorf("message = %q, want ABCDE", msg)
	}
}

func TestMoveWithALongerFactor2TruncatesItsLeftEnd(t *testing.T) {
	msg := dsplyOf(t,
		dspec("DST", 5, "", "'.....'"),
		cspec("MOVE", cspecOpts{factor2: "'ABCDEFGH'", result: "DST"}),
		cspec("DSPLY", cspecOpts{factor2: "dst"}),
	)
	if msg != "DEFGH" {
		t.Errorf("message = %q, want DEFGH", msg)
	}
}

func TestMoveLFromACharacterField(t *testing.T) {
	msg := dsplyOf(t,
		dspec("SRC", 2, "", "'AB'"),
		dspec("CR1", 10, "", "'XXXXXXXXXX'"),
		cspec("MOVEL", cspecOpts{factor2: "src", result: "CR1"}),
		cspec("DSPLY", cspecOpts{factor2: "cr1"}),
	)
	if msg != "ABXXXXXXXX" {
		t.Errorf("message = %q, want ABXXXXXXXX", msg)
	}
}

func TestMoveLDoesNotZeroFillTheUntouchedDigits(t *testing.T) {
	msg := dsplyOf(t,
		dspec("NR1", 5, "0", "99999"),
		cspec("MOVEL", cspecOpts{factor2: "12", result: "NR1"}),
		cspec("DSPLY", cspecOpts{factor2: "nr1"}),
	)
	if msg != "12999" {
		t.Errorf("message = %q, want 12999", msg)
	}
}

func TestMoveDoesNotZeroFillTheUntouchedDigits(t *testing.T) {
	msg := dsplyOf(t,
		dspec("NR2", 5, "0", "99999"),
		cspec("MOVE", cspecOpts{factor2: "12", result: "NR2"}),
		cspec("DSPLY", cspecOpts{factor2: "nr2"}),
	)
	if msg != "99912" {
		t.Errorf("message = %q, want 99912", msg)
	}
}

func TestAPartialMoveDoesNotChangeTheResultsSign(t *testing.T) {
	msg := dsplyOf(t,
		dspec("NR3", 5, "0", "99999"),
		cspec("MOVEL", cspecOpts{factor2: "-12", result: "NR3"}),
		cspec("DSPLY", cspecOpts{factor2: "nr3"}),
	)
	if msg != "12999" { // positive: the sign of -12 never reached the result
		t.Errorf("message = %q, want 12999", msg)
	}
}

func TestAFullWidthMoveDoesTakeFactor2sSign(t *testing.T) {
	msg := dsplyOf(t,
		dspec("NR3", 3, "0", "999"),
		cspec("MOVEL", cspecOpts{factor2: "-123", result: "NR3"}),
		cspec("DSPLY", cspecOpts{factor2: "nr3"}),
	)
	if msg != "-123" {
		t.Errorf("message = %q, want -123", msg)
	}
}

func TestMoveLIgnoresTheDecimalPointEntirely(t *testing.T) {
	msg := dsplyOf(t,
		dspec("NR4", 7, "2", "123.45"),
		cspec("MOVEL", cspecOpts{factor2: "67", result: "NR4"}),
		cspec("DSPLY", cspecOpts{factor2: "nr4"}),
	)
	if msg != "67123.45" {
		t.Errorf("message = %q, want 67123.45", msg)
	}
}

func TestMoveLFromANumericFieldOfDifferentDecimals(t *testing.T) {
	// src's own 5-digit string ("00012") overwrites NR4's leftmost 5 of 7
	// digit positions, leaving its trailing two ("45") alone:
	// "00012" + "45" = "0001245", which at 2 decimals is 12.45.
	msg := dsplyOf(t,
		dspec("SRC", 5, "0", "12"),
		dspec("NR4", 7, "2", "123.45"),
		cspec("MOVEL", cspecOpts{factor2: "src", result: "NR4"}),
		cspec("DSPLY", cspecOpts{factor2: "nr4"}),
	)
	if msg != "12.45" {
		t.Errorf("message = %q, want 12.45", msg)
	}
}
