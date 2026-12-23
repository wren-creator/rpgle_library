import unittest

from rpgle import IndicatorCond, parse_dds

from _cols import dspf_line
from _fixtures import read_adventure_dds


class TestParseDds(unittest.TestCase):
    def test_finds_all_record_formats(self):
        dds = parse_dds(read_adventure_dds())

        self.assertEqual(sorted(dds.formats.keys()), ["COMBAT", "ENDGAME", "MAIN"])
        self.assertEqual(dds.formats["MAIN"].keys["F3"], "03")
        self.assertEqual(dds.formats["COMBAT"].keys["F3"], "03")

        main_field_names = [f.name for f in dds.formats["MAIN"].fields if f.kind == "field"]
        self.assertEqual(main_field_names, ["LOCTXT", "PLRHP", "MSGTXT", "CMD"])

        cmd_field = next(f for f in dds.formats["MAIN"].fields if f.kind == "field" and f.name == "CMD")
        self.assertEqual(cmd_field.usage, "B")

        msg_field = next(f for f in dds.formats["MAIN"].fields if f.kind == "field" and f.name == "MSGTXT")
        self.assertEqual(msg_field.indicators, [IndicatorCond(not_=False, num="90")])


class TestParseSubfileAndWindowKeywords(unittest.TestCase):
    def _dds(self):
        return parse_dds(
            "\n".join(
                [
                    dspf_line(kind="R", name="SFLREC", keywords="SFL"),
                    dspf_line(name="NAME", length=10, dtype="A", usage="O", row=1, col=3),
                    dspf_line(name="RRN", length=4, dtype="S", dec=0, usage="O", row=1, col=20, keywords="SFLRCDNBR"),
                    dspf_line(kind="R", name="SFLCTL", keywords="SFLCTL(SFLREC) CF03(03)"),
                    dspf_line(keywords="SFLSIZ(0010)"),
                    dspf_line(keywords="SFLPAG(0003)"),
                    dspf_line(ind="41", keywords="SFLDSP"),
                    dspf_line(ind="N42", keywords="SFLCLR"),
                    dspf_line(kind="R", name="POPUP", keywords="WINDOW(5 10 3 20)"),
                ]
            )
            + "\n"
        )

    def test_sfl_marks_the_detail_format(self):
        dds = self._dds()
        self.assertTrue(dds.formats["SFLREC"].is_sfl)
        self.assertFalse(dds.formats["SFLCTL"].is_sfl)

    def test_sflctl_names_its_detail_format_and_keeps_its_own_cf_key(self):
        fmt = parse_dds("\n".join([
            dspf_line(kind="R", name="SFLREC", keywords="SFL"),
            dspf_line(kind="R", name="SFLCTL", keywords="SFLCTL(SFLREC) CF03(03)"),
        ]) + "\n").formats["SFLCTL"]
        self.assertEqual(fmt.sflctl_of, "SFLREC")
        self.assertEqual(fmt.keys["F3"], "03")

    def test_sflsiz_and_sflpag_are_numbers(self):
        dds = self._dds()
        self.assertEqual(dds.formats["SFLCTL"].sflsiz, 10)
        self.assertEqual(dds.formats["SFLCTL"].sflpag, 3)

    def test_a_keyword_absent_entirely_defaults_to_always_on(self):
        # Silverlake's own simplification, documented in DDS_REFERENCE.md:
        # SFLDSPCTL was never written on this SFLCTL format at all.
        self.assertEqual(self._dds().formats["SFLCTL"].sfldspctl, [])

    def test_a_conditioned_keyword_carries_its_indicator(self):
        dds = self._dds()
        self.assertEqual(dds.formats["SFLCTL"].sfldsp, [IndicatorCond(not_=False, num="41")])
        self.assertEqual(dds.formats["SFLCTL"].sflclr, [IndicatorCond(not_=True, num="42")])

    def test_sflrcdnbr_marks_the_rrn_field(self):
        dds = self._dds()
        rrn = next(f for f in dds.formats["SFLREC"].fields if f.name == "RRN")
        self.assertTrue(rrn.sflrcdnbr)
        name = next(f for f in dds.formats["SFLREC"].fields if f.name == "NAME")
        self.assertFalse(name.sflrcdnbr)

    def test_window_keyword_is_parsed_from_the_record_line(self):
        dds = self._dds()
        window = dds.formats["POPUP"].window
        self.assertEqual((window.row, window.col, window.rows, window.cols), (5, 10, 3, 20))

    def test_a_plain_format_has_no_subfile_or_window_properties(self):
        fmt = parse_dds(read_adventure_dds()).formats["MAIN"]
        self.assertFalse(fmt.is_sfl)
        self.assertEqual(fmt.sflctl_of, "")
        self.assertIsNone(fmt.window)


if __name__ == "__main__":
    unittest.main()
