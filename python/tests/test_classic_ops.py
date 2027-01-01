"""The classic fixed-form ops a PUB400-testing user asked for: SETON/SETOF,
Z-ADD, ADD/SUB/MULT. (DIV/MVR were already covered, see test_robustness.py's
ArithmeticTest.) Each program ends with EXFMT against an all-output record
format so the result can be read back as rendered screen text, the same
trick test_robustness.py's NumericInputTest uses.
"""

import unittest

from _cols import cspec, dds, dspf_line
from rpgle import parse_dds, parse_rpgle, run_program

DDS = dds(
    dspf_line(kind="R", name="REC"),
    dspf_line(name="A", length=7, dec=2, row=3, col=2),
    dspf_line(name="B", length=7, dec=2, row=3, col=15),
    dspf_line(name="RESULT", length=9, dec=2, row=3, col=28),
)

FSPEC = "     FREC       CF   E             WORKSTN"


def fields(*cspecs) -> list[str]:
    """Runs *cspecs against the DDS above, then returns the rendered
    A/B/RESULT field text, in that order."""
    src = "\n".join([FSPEC, *cspecs, cspec("EXFMT", factor2="REC")])
    gen = run_program(parse_rpgle(src), parse_dds(DDS))
    screen = next(gen)
    return [f.text for f in screen.fields]


class AddSubMultTest(unittest.TestCase):
    def test_add(self):
        a, b, result = fields(
            cspec("EVAL", factor2="a = 1.5"),
            cspec("EVAL", factor2="b = 2.75"),
            cspec("ADD", "a", "b", "result"),
        )
        self.assertEqual(result, "0000004.25")

    def test_add_with_blank_factor1_accumulates_into_the_result_field(self):
        _, _, result = fields(
            cspec("EVAL", factor2="result = 5"),
            cspec("EVAL", factor2="b = 3"),
            cspec("ADD", "", "b", "result"),
        )
        self.assertEqual(result, "0000008.00")

    def test_sub(self):
        _, _, result = fields(
            cspec("EVAL", factor2="a = 5"),
            cspec("EVAL", factor2="b = 1.5"),
            cspec("SUB", "a", "b", "result"),
        )
        self.assertEqual(result, "0000003.50")

    def test_sub_with_blank_factor1(self):
        _, _, result = fields(
            cspec("EVAL", factor2="result = 10"),
            cspec("EVAL", factor2="b = 4"),
            cspec("SUB", "", "b", "result"),
        )
        self.assertEqual(result, "0000006.00")

    def test_mult(self):
        _, _, result = fields(
            cspec("EVAL", factor2="a = 2.5"),
            cspec("EVAL", factor2="b = 4"),
            cspec("MULT", "a", "b", "result"),
        )
        self.assertEqual(result, "0000010.00")

    def test_mult_with_blank_factor1(self):
        _, _, result = fields(
            cspec("EVAL", factor2="result = 3"),
            cspec("EVAL", factor2="b = 3"),
            cspec("MULT", "", "b", "result"),
        )
        self.assertEqual(result, "0000009.00")

    def test_a_literal_factor_works_too(self):
        _, _, result = fields(cspec("EVAL", factor2="a = 1"), cspec("ADD", "a", "41.5", "result"))
        self.assertEqual(result, "0000042.50")


class ZAddTest(unittest.TestCase):
    def test_z_add_a_literal(self):
        _, _, result = fields(cspec("Z-ADD", factor2="123.45", result="result"))
        self.assertEqual(result, "0000123.45")

    def test_z_add_overwrites_whatever_was_there_before(self):
        _, _, result = fields(
            cspec("EVAL", factor2="result = 999"),
            cspec("Z-ADD", factor2="1", result="result"),
        )
        self.assertEqual(result, "0000001.00")

    def test_z_add_a_field(self):
        _, _, result = fields(cspec("EVAL", factor2="a = 7.1"), cspec("Z-ADD", factor2="a", result="result"))
        self.assertEqual(result, "0000007.10")


class SetonSetofTest(unittest.TestCase):
    def test_seton_turns_on_the_named_indicator(self):
        _, _, result = fields(
            cspec("SETON", hi="55"),
            cspec("IF", factor2="*in55 = *on"),
            cspec("EVAL", factor2="result = 1"),
            cspec("ELSE"),
            cspec("EVAL", factor2="result = 2"),
            cspec("ENDIF"),
        )
        self.assertEqual(result, "0000001.00")

    def test_setof_turns_it_back_off(self):
        _, _, result = fields(
            cspec("EVAL", factor2="*in55 = *on"),
            cspec("SETOF", hi="55"),
            cspec("IF", factor2="*in55 = *on"),
            cspec("EVAL", factor2="result = 1"),
            cspec("ELSE"),
            cspec("EVAL", factor2="result = 2"),
            cspec("ENDIF"),
        )
        self.assertEqual(result, "0000002.00")

    def test_seton_can_set_all_three_indicator_slots_at_once(self):
        _, _, result = fields(
            cspec("SETON", hi="10", lo="20", eq="30"),
            cspec("IF", factor2="*in10 = *on and *in20 = *on and *in30 = *on"),
            cspec("EVAL", factor2="result = 1"),
            cspec("ELSE"),
            cspec("EVAL", factor2="result = 2"),
            cspec("ENDIF"),
        )
        self.assertEqual(result, "0000001.00")

    def test_seton_lr_turns_on_inlr(self):
        _, _, result = fields(
            cspec("SETON", eq="LR"),
            cspec("IF", factor2="*inlr = *on"),
            cspec("EVAL", factor2="result = 1"),
            cspec("ELSE"),
            cspec("EVAL", factor2="result = 2"),
            cspec("ENDIF"),
        )
        self.assertEqual(result, "0000001.00")

    def test_setof_lr_turns_it_back_off(self):
        _, _, result = fields(
            cspec("EVAL", factor2="*inlr = *on"),
            cspec("SETOF", eq="LR"),
            cspec("IF", factor2="*inlr = *on"),
            cspec("EVAL", factor2="result = 1"),
            cspec("ELSE"),
            cspec("EVAL", factor2="result = 2"),
            cspec("ENDIF"),
        )
        self.assertEqual(result, "0000002.00")


if __name__ == "__main__":
    unittest.main()
