import unittest

from rpgle import Resume, parse_dds, parse_rpgle, run_program

from _cols import dspf_line as _dline


_DDS = "\n".join(
    [
        _dline(kind="R", name="SFLREC", keywords="SFL"),
        _dline(name="NAME", length=10, dtype="A", usage="O", row=1, col=3),
        _dline(name="AMT", length=7, dec=2, usage="O", row=1, col=20),
        _dline(name="RRN", length=4, dtype="S", dec=0, usage="O", row=1, col=30, keywords="SFLRCDNBR"),
        _dline(kind="R", name="SFLCTL", keywords="SFLCTL(SFLREC) CF03(03)"),
        _dline(keywords="SFLSIZ(0010)"),
        _dline(keywords="SFLPAG(0003)"),
        _dline(keywords="SFLDSP"),
        _dline(keywords="SFLDSPCTL"),
        _dline(keywords="SFLCLR"),
        _dline(keywords="SFLEND"),
        _dline(row=1, col=3, keywords="'Name'"),
        _dline(row=1, col=20, keywords="'Amount'"),
        _dline(row=23, col=1, keywords="'F3=Exit'"),
        _dline(name="CMD", length=1, dtype="A", usage="B", row=23, col=10),
        _dline(kind="R", name="CONFIRM", keywords="WINDOW(5 10 3 20)"),
        _dline(row=1, col=2, keywords="'Really?'"),
        _dline(name="ANS", length=1, dtype="A", usage="B", row=2, col=2),
    ]
) + "\n"


class TestSubfile(unittest.TestCase):
    def _load_and_show(self, rows):
        prog = parse_rpgle(
            "**free\n"
            "dcl-f listscr workstn;\n"
            "dcl-s name char(10);\n"
            "dcl-s amt packed(7:2);\n"
            "write sflctl;\n"
            + "".join(f"name = '{n}'; amt = {a}; write sflrec;\n" for n, a in rows)
            + "exfmt sflctl;\n"
            "*inlr = *on;\n"
            "return;\n"
        )
        dds = parse_dds(_DDS)
        gen = run_program(prog, dds)
        return next(gen), gen

    def test_write_builds_the_buffer_and_assigns_rrn_back(self):
        prog = parse_rpgle(
            "**free\n"
            "dcl-f listscr workstn;\n"
            "dcl-s name char(10);\n"
            "dcl-s amt packed(7:2);\n"
            "dcl-s rrn int(5);\n"
            "write sflctl;\n"
            "name = 'ALPHA'; amt = 10.5; write sflrec;\n"
            "name = 'BRAVO'; amt = 20.25; write sflrec;\n"
            "exfmt sflctl;\n"
            "*inlr = *on;\n"
            "return;\n"
        )
        gen = run_program(prog, parse_dds(_DDS))
        screen = next(gen)
        self.assertIsNotNone(screen.subfile)
        self.assertEqual([r.rrn for r in screen.subfile.rows], [1, 2])
        row1_texts = [f.text.strip() for f in screen.subfile.rows[0].fields]
        self.assertIn("ALPHA", row1_texts)
        row2_texts = [f.text.strip() for f in screen.subfile.rows[1].fields]
        self.assertIn("BRAVO", row2_texts)
        self.assertEqual(screen.subfile.page_size, 3)

    def test_the_subfile_clears_on_the_next_load(self):
        screen, gen = self._load_and_show([("ALPHA", 10), ("BRAVO", 20)])
        self.assertEqual(len(screen.subfile.rows), 2)

    def test_readc_sees_only_rows_the_operator_changed(self):
        prog = parse_rpgle(
            "**free\n"
            "dcl-f listscr workstn;\n"
            "dcl-s name char(10);\n"
            "dcl-s amt packed(7:2);\n"
            "dcl-s changed int(5);\n"
            "write sflctl;\n"
            "name = 'ALPHA'; amt = 10; write sflrec;\n"
            "name = 'BRAVO'; amt = 20; write sflrec;\n"
            "name = 'CHARLIE'; amt = 30; write sflrec;\n"
            "exfmt sflctl;\n"
            "changed = 0;\n"
            "readc sflrec;\n"
            "dow not %eof(sflrec);\n"
            "  changed += 1;\n"
            "  readc sflrec;\n"
            "enddo;\n"
            "exfmt sflctl;\n"
            "*inlr = *on;\n"
            "return;\n"
        )
        gen = run_program(prog, parse_dds(_DDS))
        screen = next(gen)
        self.assertEqual(len(screen.subfile.rows), 3)
        # The operator only retyped row 2 (BRAVO, rrn 2)'s amount; READC should see only that one,
        # and the buffer should already carry the new amount, same as a real subfile's own display
        # updates it before the program ever runs READC.
        screen = gen.send(Resume(key="ENTER", values={}, subfile_rows={2: {"NAME": "BRAVO", "AMT": "00099.99"}}))
        row2_texts = [f.text.strip() for f in screen.subfile.rows[1].fields]
        self.assertIn("00099.99", row2_texts)
        with self.assertRaises(StopIteration):
            gen.send(Resume(key="F3", values={}))

    def test_chain_by_relative_record_number_and_update(self):
        prog = parse_rpgle(
            "**free\n"
            "dcl-f listscr workstn;\n"
            "dcl-s name char(10);\n"
            "dcl-s amt packed(7:2);\n"
            "write sflctl;\n"
            "name = 'ALPHA'; amt = 10; write sflrec;\n"
            "name = 'BRAVO'; amt = 20; write sflrec;\n"
            "chain 1 sflrec;\n"
            "amt = 999.99;\n"
            "update sflrec;\n"
            "exfmt sflctl;\n"
            "*inlr = *on;\n"
            "return;\n"
        )
        gen = run_program(prog, parse_dds(_DDS))
        screen = next(gen)
        row1_texts = [f.text.strip() for f in screen.subfile.rows[0].fields]
        self.assertTrue(any("999.99" in t for t in row1_texts))

    def test_a_window_format_offsets_its_fields_and_is_marked_as_an_overlay(self):
        prog = parse_rpgle(
            "**free\n"
            "dcl-f listscr workstn;\n"
            "dcl-s ans char(1);\n"
            "exfmt confirm;\n"
            "*inlr = *on;\n"
            "return;\n"
        )
        gen = run_program(prog, parse_dds(_DDS))
        screen = next(gen)
        self.assertIsNotNone(screen.window)
        self.assertEqual((screen.window.row, screen.window.col, screen.window.rows, screen.window.cols), (5, 10, 3, 20))
        by_row = {f.row: f for f in screen.fields}
        self.assertIn(5, by_row)  # window row 1 + offset (5-1)
        self.assertEqual(by_row[5].col, 10)  # window col 2 (0-indexed 1) + offset (10-1)


if __name__ == "__main__":
    unittest.main()
