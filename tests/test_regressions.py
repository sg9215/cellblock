"""Regression tests: adversarial shapes, malformed-but-safe inputs, and
false-positive controls. Each test pins behavior discovered or decided
during adversarial review."""

import json
import os
import unittest

import util  # noqa: F401  (sys.path bootstrap)
import cellblock as cb
from util import MiniXlsx, run_cli, tmp_file


def clean_rows():
    return [{"r": "A1", "t": "inlineStr", "is": "Header"},
            {"r": "B2", "f": "1+2", "v": "3"}]


def audit_json(path):
    code, out, err = run_cli("audit", path, "--json", path + ".json")
    with open(path + ".json", encoding="utf-8") as fh:
        return code, json.load(fh)


class Regressions(unittest.TestCase):

    def test_lowercase_ref_accepted(self):
        wb = MiniXlsx()
        wb.sheet("Sales", [{"r": "a1", "v": "2"}])
        path = wb.write(tmp_file())
        code, report = audit_json(path)
        self.assertNotIn("CB-006",
                         [f["code"] for f in report["findings"]])

    def test_boolean_cell_no_text_no_crash(self):
        wb = MiniXlsx()
        wb.sheet("Sales", [{"r": "A1", "t": "b", "v": "1"}])
        path = wb.write(tmp_file())
        code, report = audit_json(path)
        self.assertEqual(code, 0)

    def test_cell_without_r_no_crash(self):
        wb = MiniXlsx()
        wb.sheet("Sales", [{"v": "1"}])
        path = wb.write(tmp_file())
        code, report = audit_json(path)
        self.assertIn(code, (0, 1))   # tolerated, never a crash

    def test_non_digit_sst_index_no_crash(self):
        wb = MiniXlsx()
        wb.sst = ["x"]
        wb.sheet("Sales", [{"r": "A1", "t": "s", "v": "abc"}])
        path = wb.write(tmp_file())
        code, report = audit_json(path)
        self.assertEqual(code, 0)

    def test_style_index_out_of_range_no_crash(self):
        wb = MiniXlsx()
        wb.sst = ["x"]
        wb.fonts = ["FF000000"]
        wb.fills = [("solid", "FFFFFFFF")]
        wb.xfs = [(0, 0)]
        wb.sheet("Sales", [{"r": "A1", "t": "s", "v": "0", "s": "99"}])
        path = wb.write(tmp_file())
        code, report = audit_json(path)
        self.assertNotIn("CB-014",
                         [f["code"] for f in report["findings"]])

    def test_no_styles_part_no_crash(self):
        wb = MiniXlsx()
        wb.sheet("Sales", clean_rows())
        wb.skip_parts = {"xl/styles.xml"} if "xl/styles.xml" in wb.parts() \
            else set()
        path = wb.write(tmp_file())
        code, report = audit_json(path)
        self.assertIn(code, (0, 1))

    def test_empty_formula_skipped(self):
        wb = MiniXlsx()
        wb.sheet("Sales", [{"r": "A1", "f": "", "v": ""}])
        path = wb.write(tmp_file())
        code, report = audit_json(path)
        self.assertEqual(code, 0)

    def test_formula_with_leading_equals_tolerated(self):
        wb = MiniXlsx()
        wb.sheet("Sales", [{"r": "A1", "f": "=SUM(A1:A1)", "v": "3"}])
        path = wb.write(tmp_file())
        code, report = audit_json(path)
        self.assertEqual(code, 0)

    def test_plain_number_text_not_spawn(self):
        wb = MiniXlsx()
        wb.sheet("Sales", [{"r": "A1", "t": "inlineStr", "is": "42"}])
        path = wb.write(tmp_file())
        code, report = audit_json(path)
        self.assertEqual(code, 0)

    def test_unicode_text_is_data(self):
        wb = MiniXlsx()
        wb.sst = ["定期报告 2026 ✓"]
        wb.sheet("Sales", [{"r": "A1", "t": "s", "v": "0"}])
        path = wb.write(tmp_file())
        code, out, err = run_cli("audit", path, "--md", path + ".md")
        self.assertEqual(code, 0)

    def test_visible_sheet_named_like_hidden(self):
        wb = MiniXlsx()
        wb.sheet("Payout", clean_rows())
        path = wb.write(tmp_file())
        code, report = audit_json(path)
        self.assertNotIn("CB-013",
                         [f["code"] for f in report["findings"]])

    def test_mask_text_control_and_format_chars(self):
        self.assertEqual(cb.mask_text("a\u0000b"), "a\\u0000b")
        self.assertEqual(cb.mask_text("x\u202e"), "x\\u202e")
        self.assertEqual(cb.mask_text(None), "")

    def test_masked_digest_is_stable(self):
        a = cb.mask_text("token=TESTTESTa1B2c3D4e5F6g7H8")
        b = cb.mask_text("token=TESTTESTa1B2c3D4e5F6g7H8")
        self.assertEqual(a, b)
        self.assertNotIn("a1B2c3D4", a)

    def test_column_index_bounds(self):
        self.assertEqual(cb.column_index("A"), 1)
        self.assertEqual(cb.column_index("a"), 1)
        self.assertEqual(cb.column_index("XFD"), 16384)
        with self.assertRaises(ValueError):
            cb.column_index("1A")

    def test_trailing_newline_in_json_report(self):
        wb = MiniXlsx()
        wb.sst = ["Header"]
        wb.sheet("Sales", clean_rows())
        path = wb.write(tmp_file())
        run_cli("audit", path, "--json", path + ".json")
        with open(path + ".json", "rb") as fh:
            body = fh.read()
        self.assertTrue(body.endswith(b"\n"))

    def test_refused_reason_is_served_not_swallowed(self):
        wb = MiniXlsx()
        wb.sheet("Wall", [{"r": f"A{i + 1}"} for i in range(2_000_001)])
        path = wb.write(tmp_file())
        code, out, err = run_cli("audit", path)
        self.assertEqual(code, 2)
        self.assertIn("REFUSED", out)


class FalsePositiveControls(unittest.TestCase):
    """A real budget spreadsheet shape must audit CLEAN."""

    def test_realistic_clean_book(self):
        wb = MiniXlsx()
        wb.sst = ["Region", "Q1 revenue", "Q2 revenue", "Total",
                  "EMEA", "APAC", "AMER",
                  "Grand total"]
        rows = [
            {"r": "A1", "t": "s", "v": "0"},
            {"r": "B1", "t": "s", "v": "1"},
            {"r": "C1", "t": "s", "v": "2"},
            {"r": "D1", "t": "s", "v": "3"},
            {"r": "A2", "t": "s", "v": "4"},
            {"r": "B2", "v": "1250.5"},
            {"r": "C2", "v": "980.25"},
            {"r": "D2", "f": "SUM(B2:C2)", "v": "2230.75"},
            {"r": "A3", "t": "s", "v": "5"},
            {"r": "B3", "v": "300"},
            {"r": "C3", "v": "410"},
            {"r": "D3", "f": "SUM(B3:C3)", "v": "710"},
            {"r": "A4", "t": "s", "v": "6"},
            {"r": "B4", "v": "590"},
            {"r": "C4", "v": "610"},
            {"r": "D4", "f": "SUM(B4:C4)", "v": "1200"},
            {"r": "D5", "f": "SUM(D2:D4)", "v": "4140.75"},
            {"r": "A6", "t": "s", "v": "7"},
            {"r": "D6", "f": "SUM(D2:D5)*1.0", "v": "4140.75"},
        ]
        wb.sheet("Revenue", rows)
        wb.sheet("Assumptions",
                 [{"r": "A1", "t": "inlineStr", "is": "FX rate"},
                  {"r": "B1", "v": "1.08"}])
        path = wb.write(tmp_file())
        code, report = audit_json(path)
        self.assertEqual(code, 0)
        self.assertEqual(report["verdict"], "CLEAN")
        self.assertEqual(report["stats"]["formulas"], 5)


if __name__ == "__main__":
    unittest.main()
