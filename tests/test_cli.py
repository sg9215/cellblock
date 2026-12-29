"""CLI behavior: exit codes, report writing, argument handling."""

import json
import os
import unittest

import util  # noqa: F401  (sys.path bootstrap)
from util import MiniXlsx, run_cli, tmp_file


def clean_rows():
    return [{"r": "A1", "t": "inlineStr", "is": "Header"},
            {"r": "B2", "f": "1+2", "v": "3"}]


def hostile():
    wb = MiniXlsx()
    wb.sheet("Sales", clean_rows())
    wb.sheet("Payout", [{"r": "A1", "v": "1"}], hidden=True)
    wb.sheet("Cmd", [{"r": "A1", "f": "cmd|' /C calc'!A0"}])
    return wb


class Cli(unittest.TestCase):

    def test_version_selfcheck(self):
        code, out, err = run_cli("--version")
        self.assertEqual(code, 0)
        self.assertIn("cellblock 1.0.0", out)

    def test_no_subcommand_prints_help(self):
        code, out, err = run_cli()
        self.assertEqual(code, 3)

    def test_clean_exit_0(self):
        wb = MiniXlsx()
        wb.sst = ["Header"]
        wb.sheet("Sales", clean_rows())
        path = wb.write(tmp_file())
        code, out, err = run_cli("audit", path)
        self.assertEqual(code, 0)
        self.assertIn("CLEAN", out)

    def test_findings_exit_1(self):
        path = hostile().write(tmp_file())
        code, out, err = run_cli("audit", path)
        self.assertEqual(code, 1)
        self.assertIn("QUARANTINE", out)

    def test_refused_exit_2(self):
        path = tmp_file(content=b"not a zip at all")
        code, out, err = run_cli("audit", path)
        self.assertEqual(code, 2)
        self.assertIn("REFUSED", out)

    def test_missing_file_exit_3(self):
        code, out, err = run_cli("audit", "/nonexistent/wb.xlsx")
        self.assertEqual(code, 3)

    def test_directory_exit_3(self):
        code, out, err = run_cli("audit", "/tmp")
        self.assertEqual(code, 3)

    def test_json_and_md_written(self):
        wb = MiniXlsx()
        wb.sst = ["Header"]
        wb.sheet("Sales", clean_rows())
        path = wb.write(tmp_file())
        jp, mp = path + ".json", path + ".md"
        code, out, err = run_cli("audit", path, "--json", jp, "--md", mp)
        self.assertTrue(os.path.isfile(jp))
        self.assertTrue(os.path.isfile(mp))
        self.assertIn(f"json report: {jp}", out)
        with open(jp, encoding="utf-8") as fh:
            report = json.load(fh)
        self.assertEqual(report["skill"], "cellblock")
        with open(mp, encoding="utf-8") as fh:
            md = fh.read()
        self.assertIn("cellblock report", md)
        self.assertIn("### stats", md)
        self.assertIn("### findings", md)

    def test_multiple_files_each_audited(self):
        a = MiniXlsx()
        a.sst = ["Header"]
        a.sheet("Sales", clean_rows())
        pa = a.write(tmp_file())
        pb = hostile().write(tmp_file())
        code, out, err = run_cli("audit", pa, pb)
        self.assertEqual(code, 1)
        self.assertIn("CLEAN", out)
        self.assertIn("QUARANTINE", out)

    def test_max_findings_flag(self):
        wb = MiniXlsx()
        wb.sst = ["=1", "+2"]
        rows = [{"r": f"A{i + 1}", "t": "s", "v": "0"} for i in range(10)]
        wb.sheet("Wall", rows)
        path = wb.write(tmp_file())
        jp = path + ".json"
        code, out, err = run_cli("audit", path, "--json", jp,
                                 "--max-findings", "5")
        with open(jp, encoding="utf-8") as fh:
            report = json.load(fh)
        self.assertEqual(len(report["findings"]), 5)

    def test_reports_describe_last_file(self):
        pa = MiniXlsx()
        pa.sst = ["Header"]
        pa.sheet("Sales", clean_rows())
        pa = pa.write(tmp_file())
        pb = hostile().write(tmp_file())
        jp = pb + ".json"
        code, out, err = run_cli("audit", pa, pb, "--json", jp)
        with open(jp, encoding="utf-8") as fh:
            report = json.load(fh)
        self.assertEqual(report["file"], pb)


if __name__ == "__main__":
    unittest.main()
