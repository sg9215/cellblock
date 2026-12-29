"""Engine-level tests: container budgets (fail-closed refusals), XML
guards, and structural refusals."""

import json
import unittest
import zipfile
from unittest import mock

import util  # noqa: F401  (sys.path bootstrap)
import cellblock as cb
from util import MiniXlsx, run_cli, tmp_file


def audit_json(path):
    code, out, err = run_cli("audit", path, "--json", path + ".json")
    with open(path + ".json", encoding="utf-8") as fh:
        return code, json.load(fh)


def clean_rows():
    return [{"r": "A1", "t": "inlineStr", "is": "Header"},
            {"r": "B2", "f": "1+2", "v": "3"}]


class Budgets(unittest.TestCase):

    def _zip_with_entry(self, data):
        path = tmp_file()
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("pad.bin", data)
        return path

    def test_ratio_bomb_refused(self):
        path = self._zip_with_entry(b"\x00" * 3_000_000)
        code, report = audit_json(path)
        self.assertEqual(code, 2)
        self.assertTrue(report["refused"])
        self.assertIn("ratio", report["refusal_reason"])

    def test_zipfile_claim_budgets_unit(self):
        audit = cb.Audit("fake.xlsx")
        infos = [
            mock.Mock(filename=f"p{i}.xml", file_size=100,
                      compress_size=100)
            for i in range(5000)
        ]
        zf = mock.Mock(infolist=lambda: infos)
        with self.assertRaises(cb.Refused):
            audit._check_zip_budget(zf)
        self.assertIn("entries", audit.refused)

    def test_part_size_budget_unit(self):
        audit = cb.Audit("fake.xlsx")
        infos = [mock.Mock(filename="huge.xml",
                           file_size=300_000_000, compress_size=1_000_000)]
        zf = mock.Mock(infolist=lambda: infos)
        with self.assertRaises(cb.Refused):
            audit._check_zip_budget(zf)
        self.assertIn("uncompressed", audit.refused)

    def test_total_budget_unit(self):
        audit = cb.Audit("fake.xlsx")
        infos = [mock.Mock(filename=f"p{i}.xml", file_size=100_000_000,
                           compress_size=50_000_000) for i in range(4)]
        zf = mock.Mock(infolist=lambda: infos)
        with self.assertRaises(cb.Refused):
            audit._check_zip_budget(zf)
        self.assertIn("uncompressed", audit.refused)

    def test_cell_budget_refused(self):
        wb = MiniXlsx()
        rows = [{"r": f"A{i + 1}"} for i in range(2_000_001)]
        wb.sheet("Wall", rows)
        path = wb.write(tmp_file())
        code, report = audit_json(path)
        self.assertEqual(code, 2)
        self.assertIn("cell budget", report["refusal_reason"])


class XmlGuard(unittest.TestCase):

    def test_dtd_in_workbook_is_a_hostile_finding(self):
        wb = MiniXlsx()
        wb.sheet("Sales", clean_rows())
        wb.skip_parts = {"xl/workbook.xml"}
        dtd = (b'<?xml version="1.0"?><!DOCTYPE wb [<!ENTITY x "y">]>'
               b'<wb/>')
        wb.extra_entries = [("xl/workbook.xml", dtd)]
        path = wb.write(tmp_file())
        code, report = audit_json(path)
        self.assertEqual(code, 1)
        self.assertIn("CB-002",
                      [f["code"] for f in report["findings"]])

    def test_dtd_in_sheet_is_fail_closed_per_sheet(self):
        wb = MiniXlsx()
        wb.sheet("Sales", clean_rows())
        wb.skip_parts = {"xl/worksheets/sheet1.xml"}
        dtd = (b'<?xml version="1.0"?><!DOCTYPE s [<!ENTITY x "y">]>'
               b'<s/>')
        wb.extra_entries = [("xl/worksheets/sheet1.xml", dtd)]
        path = wb.write(tmp_file())
        code, report = audit_json(path)
        self.assertEqual(code, 1)
        self.assertIn("CB-002",
                      [f["code"] for f in report["findings"]])

    def test_garbage_workbook_xml_refused(self):
        wb = MiniXlsx()
        wb.sheet("Sales", clean_rows())
        wb.skip_parts = {"xl/workbook.xml"}
        wb.extra_entries = [("xl/workbook.xml", b"not xml at all")]
        path = wb.write(tmp_file())
        code, report = audit_json(path)
        self.assertEqual(code, 2)
        self.assertTrue(report["refused"])

    def test_no_sheets_declared_refused(self):
        wb = MiniXlsx()
        path = wb.write(tmp_file())
        code, report = audit_json(path)
        self.assertEqual(code, 2)
        self.assertIn("no sheets", report["refusal_reason"])

    def test_empty_zip_refused(self):
        path = tmp_file()
        with zipfile.ZipFile(path, "w"):
            pass
        code, report = audit_json(path)
        self.assertEqual(code, 2)


class Structure(unittest.TestCase):

    def test_deterministic_reports(self):
        wb = MiniXlsx()
        wb.sst = ["=cmd", "ok"]
        wb.sheet("Sales", [{"r": "A1", "t": "s", "v": "0"},
                           {"r": "B2", "f": "cmd|' /C calc'!A0"}])
        path = wb.write(tmp_file())
        run_cli("audit", path, "--json", path + ".a.json",
                "--md", path + ".a.md")
        run_cli("audit", path, "--json", path + ".b.json",
                "--md", path + ".b.md")
        with open(path + ".a.json", "rb") as fh:
            a = fh.read()
        with open(path + ".b.json", "rb") as fh:
            b = fh.read()
        with open(path + ".a.md", "rb") as fh:
            ma = fh.read()
        with open(path + ".b.md", "rb") as fh:
            mb = fh.read()
        self.assertEqual(a, b)
        self.assertEqual(ma, mb)

    def test_stats_populated(self):
        wb = MiniXlsx()
        wb.sst = ["Header"]
        wb.sheet("Sales", clean_rows())
        wb.sheet("Payout", [{"r": "A1", "v": "1"}], hidden=True)
        path = wb.write(tmp_file())
        code, report = audit_json(path)
        s = report["stats"]
        self.assertEqual(s["sheets"], 2)
        self.assertEqual(s["visible_sheets"], 1)
        self.assertEqual(s["hidden_sheets"], 1)
        self.assertEqual(s["cells_scanned"], 3)
        self.assertEqual(s["formulas"], 1)
        self.assertEqual(s["shared_strings"], 1)

    def test_excel_pipe_shape_evidence_cited(self):
        wb = MiniXlsx()
        wb.sheet("Sales", [{"r": "A1",
                             "f": "MSEXCEL|'c:\\evil.exe'!A1"}])
        path = wb.write(tmp_file())
        code, report = audit_json(path)
        f = [f for f in report["findings"] if f["code"] == "CB-008"][0]
        self.assertIn("MSEXCEL", f["evidence"])


if __name__ == "__main__":
    unittest.main()
