#!/usr/bin/env python3
"""v10.1.0 regression tests for statistical-analysis-interpreter:
- Strict allowed_files dual-mode routing (zero extra files in --out)
- stats.json + zero-stray-number report.md key = value provenance
- Zero-variance honest JSON null handling
- Custom sentinels, eligibility_column, and B-A contrast sign parity
- Independent verify_recompute.py across 2-group, 3+-group, OLS, derive, sentinels, and stats.json
- Concrete-like no-group-column auto_exploratory (OLS + correlations rendered in report.md)
"""
from __future__ import annotations

import csv
import json
import pathlib
import re
import sys
import tempfile
import unittest

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import stat_runner as sr
import verify_recompute as vr


class TestStatV101(unittest.TestCase):
    def _write_csv(self, path: pathlib.Path, cols: list[str], rows: list[list[object]]) -> None:
        with path.open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(cols)
            w.writerows(rows)

    def test_strict_allowed_files_and_contrast_and_sentinels(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            self._write_csv(
                inp / "trial.csv",
                ["sid", "arm", "eligible", "yield"],
                [
                    [1, "A", 1, 10.0], [2, "A", 1, 11.0], [3, "A", 1, 12.0], [4, "A", 1, 13.0],
                    [5, "B", 1, 15.0], [6, "B", 1, 17.0], [7, "B", 1, 16.0], [8, "B", 1, 18.0],
                    [9, "B", 1, -999], [10, "A", 0, 99.0], [11, "B", 1, "<LOD"],
                ],
            )
            case = {
                "case_id": "STRICT_2026",
                "analysis_plan": {
                    "sentinels": ["-999"],
                    "eligibility_column": "eligible",
                    "contrast": "B-A",
                    "analyses": [
                        {"id": "G1", "type": "group_comparison", "outcome": "yield", "group": "arm", "method": "welch_t", "group_order": ["A", "B"]},
                    ],
                },
                "output_contract": {
                    "required_files": ["stats.json", "report.md"],
                    "allowed_files": ["stats.json", "report.md"],
                    "fields": {"stats.json": ["n_A", "n_B", "mean_A", "mean_B", "difference", "t", "df", "p", "cohen_d", "ci_low", "ci_high"]},
                    "report": "key = value",
                },
            }
            (inp / "case.json").write_text(json.dumps(case), encoding="utf-8")
            rc = sr.main(["analyze", "--input", str(inp), "--case", str(inp / "case.json"), "--out", str(out), "--work", str(work)])
            self.assertEqual(rc, 0)
            out_files = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
            self.assertEqual(out_files, ["report.md", "stats.json"])
            stats = json.loads((out / "stats.json").read_text(encoding="utf-8"))
            self.assertEqual(stats["n_A"], 4)
            self.assertEqual(stats["n_B"], 4)
            self.assertAlmostEqual(stats["mean_A"], 11.5, places=6)
            self.assertAlmostEqual(stats["mean_B"], 16.5, places=6)
            self.assertAlmostEqual(stats["difference"], 5.0, places=6)
            self.assertGreater(stats["t"], 0)
            self.assertGreater(stats["cohen_d"], 0)
            rep = (out / "report.md").read_text(encoding="utf-8")
            self.assertIn("difference = 5", rep)
            # Zero stray uncomputed numbers (like 95%, 0.05, 2026, section numbers)
            for bad in ("95%", "0.05", "STRICT_2026", "## 1."):
                self.assertNotIn(bad, rep)
            # Independent verifier passes via --work-dir audit_artifacts
            ok, errs, checks = vr.verify_output_dir(out, work_dir=work)
            self.assertTrue(ok, f"verify failed: {errs}")
            self.assertTrue(checks["stats_checked"])
            self.assertEqual(checks["results_recomputed"], 1)
            # validate-output passes without creating result.json
            rc_val = sr.main(["validate-output", "--case", str(inp / "case.json"), "--result", str(out / "result.json")])
            self.assertEqual(rc_val, 0)
            self.assertFalse((out / "result.json").exists())

    def test_zero_variance_honest_nulls(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            self._write_csv(
                inp / "zv.csv",
                ["arm", "y"],
                [["A", 5.0], ["A", 5.0], ["A", 5.0], ["B", 7.0], ["B", 7.0], ["B", 7.0]],
            )
            case = {
                "case_id": "ZV_CASE",
                "analysis_plan": {"contrast": "B-A", "analyses": [{"id": "Z1", "type": "group_comparison", "outcome": "y", "group": "arm", "method": "welch_t", "group_order": ["A", "B"]}]},
                "output_contract": {"required_files": ["stats.json", "report.md"], "allowed_files": ["stats.json", "report.md"], "fields": {"stats.json": ["n_A", "n_B", "difference", "t", "df", "p", "cohen_d", "ci_low", "ci_high"]}},
            }
            (inp / "case.json").write_text(json.dumps(case), encoding="utf-8")
            self.assertEqual(sr.main(["analyze", "--input", str(inp), "--case", str(inp / "case.json"), "--out", str(out), "--work", str(work)]), 0)
            stats = json.loads((out / "stats.json").read_text(encoding="utf-8"))
            self.assertAlmostEqual(stats["difference"], 2.0, places=6)
            for k in ("t", "df", "p", "cohen_d", "ci_low", "ci_high"):
                self.assertIsNone(stats[k], f"expected null for {k}")
            ok, errs, _ = vr.verify_output_dir(out, work_dir=work)
            self.assertTrue(ok, f"verify failed on zero-var: {errs}")

    def test_three_group_coded_wine_and_ols_exploratory(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            # 1) Wine-like coded integer group 1/2/3
            inp1, w1, o1 = root / "in1", root / "w1", root / "o1"
            inp1.mkdir()
            rows = [[1, 13.0 + 0.1 * i, 1.5 + 0.05 * i] for i in range(6)] + [[2, 12.0 + 0.1 * i, 2.2 + 0.04 * i] for i in range(6)] + [[3, 14.2 + 0.1 * i, 3.0 + 0.06 * i] for i in range(6)]
            self._write_csv(inp1 / "wine.csv", ["class", "alcohol", "malic"], rows)
            case1 = {"case_id": "WINE_TEST", "output_contract": {"required_files": ["result.json", "report.md"]}}
            (inp1 / "case.json").write_text(json.dumps(case1), encoding="utf-8")
            self.assertEqual(sr.main(["analyze", "--input", str(inp1), "--case", str(inp1 / "case.json"), "--out", str(o1), "--work", str(w1)]), 0)
            ev1 = json.loads((o1 / "analysis_evidence.json").read_text(encoding="utf-8"))
            self.assertEqual(ev1["datasets"][0]["column_profiles"]["class"]["role"], "categorical_coded")
            self.assertTrue(any(r["type"] == "group_comparison" and len(r["levels"]) == 3 for r in ev1["results"]))
            ok1, e1, c1 = vr.verify_output_dir(o1, work_dir=w1)
            self.assertTrue(ok1, f"wine verify failed: {e1}")
            self.assertGreaterEqual(c1["results_recomputed"], 2)

            # 2) Concrete-like pure numeric auto_exploratory (OLS + corr rendered in report.md)
            inp2, w2, o2 = root / "in2", root / "w2", root / "o2"
            inp2.mkdir()
            rows2 = [[100 + 20 * i, 150 + 5 * (i % 4), 10 + 0.3 * i + 0.08 * (i % 4)] for i in range(20)]
            self._write_csv(inp2 / "concrete.csv", ["cement", "water", "strength"], rows2)
            case2 = {"case_id": "CONC_TEST", "output_contract": {"required_files": ["result.json", "report.md"]}}
            (inp2 / "case.json").write_text(json.dumps(case2), encoding="utf-8")
            self.assertEqual(sr.main(["analyze", "--input", str(inp2), "--case", str(inp2 / "case.json"), "--out", str(o2), "--work", str(w2)]), 0)
            rep2 = (o2 / "report.md").read_text(encoding="utf-8")
            self.assertIn("OLS", rep2)
            ok2, e2, _ = vr.verify_output_dir(o2, work_dir=w2)
            self.assertTrue(ok2, f"concrete verify failed: {e2}")

    def test_open_contract_parity_with_v8_fields_required(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, w, o = root / "in", root / "w", root / "o"
            inp.mkdir()
            rows = [[(i % 3) + 1, 12.0 + 0.5 * (i % 3) + 0.1 * (i % 5)] for i in range(30)]
            self._write_csv(inp / "wine.csv", ["cultivar", "alcohol"], rows)
            case = {
                "case_id": "WINE_OPEN_PARITY",
                "output_contract": {
                    "required_files": ["result.json", "report.md"],
                    "fields": {"summary": "string"},
                },
            }
            (inp / "case.json").write_text(json.dumps(case), encoding="utf-8")
            self.assertEqual(sr.main(["analyze", "--input", str(inp), "--case", str(inp / "case.json"), "--out", str(o), "--work", str(w)]), 0)
            rj = json.loads((o / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(rj["output_contract"]["needs_agent_mapping"], ["fields"])
            self.assertFalse(rj["contract_validation"]["valid"])
            self.assertTrue((o / "cleaned.csv").is_file() and (o / "descriptives.csv").is_file())


if __name__ == "__main__":
    unittest.main()
