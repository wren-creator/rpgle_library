"""MOVE/MOVEL: classic fixed-column digit/character shifting. Verified
against a real PUB400.com IBM i (V7R5M0, CRTBNDRPG) rather than assumed
from memory -- a 15-line RPG program with CR1/CR2 (10A, pre-filled
'XXXXXXXXXX') and NR1-NR4 (5P0/7P2, pre-filled 99999/123.45) ran MOVEL
'AB' CR1, MOVE 'AB' CR2, MOVEL 12 NR1, MOVE 12 NR2, MOVEL -12 NR3,
MOVEL 67 NR4, then a DISK write; DSPPFM on the resulting record read
back CR1=ABXXXXXXXX, CR2=XXXXXXXXAB, and (via %CHAR() of each numeric
field) NR1=12999, NR2=99912, NR3=12999 (no minus sign), NR4=67123.45.
Each confirms one of: MOVEL is left-adjusted, MOVE is right-adjusted,
neither blank/zero-fills the positions factor 2 doesn't reach, a
partial-width move doesn't touch the result's sign, and a numeric
move shifts digit positions while ignoring the decimal point entirely.
"""

import unittest

from _cols import cspec, dspec
from rpgle import parse_dds, parse_rpgle, run_program


def dsply_of(*lines: str) -> str:
    """Runs lines (plus a closing DSPLY of the field named by the last
    line's result) and returns the displayed message -- %CHAR()'s view
    of the field, so a numeric result reads back with no padding."""
    gen = run_program(parse_rpgle("\n".join(lines) + "\n"), parse_dds(""))
    return next(gen).message


class CharacterMoveTest(unittest.TestCase):
    def test_movel_is_left_adjusted_and_does_not_blank_fill(self):
        msg = dsply_of(
            dspec("CR1", 10, init="'XXXXXXXXXX'"),
            cspec("MOVEL", factor2="'AB'", result="CR1"),
            cspec("DSPLY", factor2="cr1"),
        )
        self.assertEqual(msg, "ABXXXXXXXX")

    def test_move_is_right_adjusted_and_does_not_blank_fill(self):
        msg = dsply_of(
            dspec("CR2", 10, init="'XXXXXXXXXX'"),
            cspec("MOVE", factor2="'AB'", result="CR2"),
            cspec("DSPLY", factor2="cr2"),
        )
        self.assertEqual(msg, "XXXXXXXXAB")

    def test_movel_with_a_longer_factor_2_truncates_its_right_end(self):
        msg = dsply_of(
            dspec("DST", 5, init="'.....'"),
            cspec("MOVEL", factor2="'ABCDEFGH'", result="DST"),
            cspec("DSPLY", factor2="dst"),
        )
        self.assertEqual(msg, "ABCDE")

    def test_move_with_a_longer_factor_2_truncates_its_left_end(self):
        msg = dsply_of(
            dspec("DST", 5, init="'.....'"),
            cspec("MOVE", factor2="'ABCDEFGH'", result="DST"),
            cspec("DSPLY", factor2="dst"),
        )
        self.assertEqual(msg, "DEFGH")

    def test_movel_from_a_character_field(self):
        msg = dsply_of(
            dspec("SRC", 2, init="'AB'"),
            dspec("CR1", 10, init="'XXXXXXXXXX'"),
            cspec("MOVEL", factor2="src", result="CR1"),
            cspec("DSPLY", factor2="cr1"),
        )
        self.assertEqual(msg, "ABXXXXXXXX")


class NumericMoveTest(unittest.TestCase):
    def test_movel_does_not_zero_fill_the_untouched_digits(self):
        msg = dsply_of(
            dspec("NR1", 5, 0, init="99999"),
            cspec("MOVEL", factor2="12", result="NR1"),
            cspec("DSPLY", factor2="nr1"),
        )
        self.assertEqual(msg, "12999")

    def test_move_does_not_zero_fill_the_untouched_digits(self):
        msg = dsply_of(
            dspec("NR2", 5, 0, init="99999"),
            cspec("MOVE", factor2="12", result="NR2"),
            cspec("DSPLY", factor2="nr2"),
        )
        self.assertEqual(msg, "99912")

    def test_a_partial_move_does_not_change_the_result_s_sign(self):
        msg = dsply_of(
            dspec("NR3", 5, 0, init="99999"),
            cspec("MOVEL", factor2="-12", result="NR3"),
            cspec("DSPLY", factor2="nr3"),
        )
        self.assertEqual(msg, "12999")  # positive: the sign of -12 never reached the result

    def test_a_full_width_move_does_take_factor_2_s_sign(self):
        msg = dsply_of(
            dspec("NR3", 3, 0, init="999"),
            cspec("MOVEL", factor2="-123", result="NR3"),
            cspec("DSPLY", factor2="nr3"),
        )
        self.assertEqual(msg, "-123")

    def test_movel_ignores_the_decimal_point_entirely(self):
        msg = dsply_of(
            dspec("NR4", 7, 2, init="123.45"),
            cspec("MOVEL", factor2="67", result="NR4"),
            cspec("DSPLY", factor2="nr4"),
        )
        self.assertEqual(msg, "67123.45")

    def test_movel_from_a_numeric_field_of_different_decimals(self):
        # src's own 5-digit string ("00012") overwrites NR4's leftmost 5
        # of 7 digit positions, leaving its trailing two ("45") alone:
        # "00012" + "45" = "0001245", which at 2 decimals is 12.45.
        msg = dsply_of(
            dspec("SRC", 5, 0, init="12"),
            dspec("NR4", 7, 2, init="123.45"),
            cspec("MOVEL", factor2="src", result="NR4"),
            cspec("DSPLY", factor2="nr4"),
        )
        self.assertEqual(msg, "12.45")


if __name__ == "__main__":
    unittest.main()
