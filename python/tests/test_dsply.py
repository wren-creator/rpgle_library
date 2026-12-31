"""DSPLY: the opcode a PUB400-testing user asked for, since it's how they see
results on a real IBM i screen. Not a DDS record format, so it gets its own
yielded type (DsplyData), not a ScreenData -- see interpreter.py.
"""

import contextlib
import io
import pathlib
import sys
import tempfile
import unittest

from _cols import cspec, dspec
from rpgle import DsplyData, RpgleError, Resume, parse_dds, parse_rpgle, run_program
from rpgle.cli import main


def run(*lines: str):
    gen = run_program(parse_rpgle("\n".join(lines) + "\n"), parse_dds(""))
    return gen, next(gen)


class DsplyTest(unittest.TestCase):
    def test_a_quoted_literal(self):
        _, screen = run(cspec("DSPLY", factor2="'HELLO'"))
        self.assertIsInstance(screen, DsplyData)
        self.assertEqual(screen.message, "HELLO")
        self.assertIsNone(screen.response_field)

    def test_a_bare_numeric_literal(self):
        _, screen = run(cspec("DSPLY", factor2="42"))
        self.assertEqual(screen.message, "42")

    def test_a_character_field(self):
        _, screen = run(dspec("MSG", 5, init="'HI'"), cspec("DSPLY", factor2="msg"))
        self.assertEqual(screen.message, "HI   ")

    def test_a_numeric_field_shows_no_leading_zero_and_no_padding(self):
        gen, screen = run(
            dspec("AMT", 9, 2),
            cspec("EVAL", factor2="amt = 4.5"),
            cspec("DSPLY", factor2="amt"),
        )
        self.assertEqual(screen.message, "4.50")

    def test_a_negative_numeric_field_drops_the_leading_zero_too(self):
        gen, screen = run(
            dspec("AMT", 9, 2),
            cspec("EVAL", factor2="amt = -0.01"),
            cspec("DSPLY", factor2="amt"),
        )
        self.assertEqual(screen.message, "-.01")

    def test_an_unknown_field_is_an_error_not_a_crash(self):
        with self.assertRaises(RpgleError):
            list(run_program(parse_rpgle(cspec("DSPLY", factor2="nope") + "\n"), parse_dds("")))

    def test_with_a_response_field_the_program_waits_then_resumes_with_it(self):
        gen, screen = run(
            dspec("RESP", 10),
            cspec("DSPLY", factor2="'Your name?'", result="RESP"),
            cspec("DSPLY", factor2="resp"),
        )
        self.assertEqual(screen.message, "Your name?")
        self.assertEqual(screen.response_field, "RESP")
        self.assertEqual(screen.length, 10)
        screen2 = gen.send(Resume(key="ENTER", values={"RESP": "Bob"}))
        self.assertEqual(screen2.message, "Bob       ")

    def test_a_blank_numeric_response_reads_as_zero(self):
        gen, screen = run(
            dspec("RESP", 5, 0),
            cspec("DSPLY", factor2="'?'", result="RESP"),
            cspec("DSPLY", factor2="resp"),
        )
        screen2 = gen.send(Resume(key="ENTER", values={"RESP": "   "}))
        self.assertEqual(screen2.message, "0")

    def test_leaving_the_response_out_of_resume_leaves_the_field_unchanged(self):
        gen, screen = run(
            dspec("RESP", 5, 0, init="9"),
            cspec("DSPLY", factor2="'?'", result="RESP"),
            cspec("DSPLY", factor2="resp"),
        )
        screen2 = gen.send(Resume(key="ENTER", values={}))
        self.assertEqual(screen2.message, "9")

    def test_the_program_still_ends_normally_after_a_dsply(self):
        gen, screen = run(cspec("DSPLY", factor2="'bye'"), cspec("EVAL", factor2="*inlr = *on"))
        with self.assertRaises(StopIteration):
            gen.send(Resume(key="ENTER"))


class DsplyCliTest(unittest.TestCase):
    def test_the_cli_prints_the_message_and_prompts_for_a_response(self):
        src = "\n".join(
            [
                dspec("RESP", 10),
                cspec("DSPLY", factor2="'Your name?'", result="RESP"),
                cspec("DSPLY", factor2="resp"),
                cspec("EVAL", factor2="*inlr = *on"),
            ]
        )
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "t.rpgle"
            path.write_text(src + "\n")
            stdin, out = sys.stdin, io.StringIO()
            sys.stdin = io.StringIO("Bob\n")
            try:
                with contextlib.redirect_stdout(out):
                    code = main(["run", str(path)])
            finally:
                sys.stdin = stdin
        text = out.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("Your name?", text)
        self.assertIn("Bob", text)


if __name__ == "__main__":
    unittest.main()
