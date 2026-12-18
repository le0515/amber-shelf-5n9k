#!/usr/bin/env python3
"""v3.0 tests for statistical-analysis-interpreter: CSV-vs-SQLite source parity,
automatic IQR outlier sensitivity audit, deterministic bootstrap CIs, and assumptions-sensitivity CSV."""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest

SKILL_DIR = Path(__file__).resolve().parent.parent
ENGINE = SKILL_DIR / "scripts" / "stats_engine.py"


class TestStatsV3(unittest.TestCase):
    def test_v3_parity_sensitivity_and_bootstrap_ci(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            rows = [
                ("A", 1.0, 10.1), ("A", 2.0, 11.0), ("A", 3.0, 12.1), ("A", 4.0, 11.5), ("A", 5.0, 10.8), ("A", 6.0, 50.0),
                ("B", 1.0, 20.1), ("B", 2.0, 21.0), ("B", 3.0, 22.1), ("B", 4.0, 21.5), ("B", 5.0, 20.8), ("B", 6.0, 21.2),
            ]
            csv_lines = ["grp,x,y"] + [f"{g},{x},{y}" for g, x, y in rows]
            (inp / "data.csv").write_text("\n".join(csv_lines) + "\n", encoding="utf-8")
            con = sqlite3.connect(str(inp / "data.sqlite"))
            con.execute("CREATE TABLE obs (grp TEXT, x REAL, y REAL)")
            con.executemany("INSERT INTO obs VALUES (?, ?, ?)", rows)
            con.commit()
            con.close()
            (inp / "case.json").write_text(json.dumps({"case_id": "STAT_V3"}), encoding="utf-8")

            r1 = subprocess.run([sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)], capture_output=True, text=True)
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            prof = json.loads((work / "data-profile.json").read_text(encoding="utf-8"))
            self.assertTrue(prof["source_parity"] and prof["source_parity"][0]["row_multiset_match"])

            spec = {
                "case_id": "STAT_V3",
                "study_design": "observational_dataset",
                "cleaning_rules": [{"rule_id": "CR1", "target": "all", "policy": "Retain full data and run IQR sensitivity audit.", "rationale": "Transparency."}],
                "analyses": [
                    {"analysis_id": "A1", "analysis_type": "two_group_comparison", "source_rel": "data.csv", "y_col": "y", "group_col": "grp", "group_a": "A", "group_b": "B", "reported_n": 12},
                    {"analysis_id": "A2", "analysis_type": "correlation", "source_rel": "data.csv", "x_col": "x", "y_col": "y", "reported_n": 12},
                ],
                "interpretations": [
                    {"claim_id": "C1", "analysis_id": "A1", "conclusion": "Group B is higher than A with robust sensitivity after excluding the single outlier.", "assumptions_and_limits": "Observational data; no causal claim."}
                ],
            }
            sp = work / "spec.json"
            sp.write_text(json.dumps(spec, indent=2), encoding="utf-8")
            r2 = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--index", str(work / "material-index.json"), "--work", str(work), "--output", str(out), "--strict"],
                capture_output=True, text=True,
            )
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            snap = json.loads((out / "statistics.snapshot.json").read_text(encoding="utf-8"))
            a1 = next(x for x in snap if x["analysis_id"] == "A1")
            a2 = next(x for x in snap if x["analysis_id"] == "A2")
            self.assertIsNotNone(a1["mann_whitney_u"]["bootstrap_ci95_median_diff"])
            self.assertEqual(a1["sensitivity_without_iqr_outliers"]["outliers_excluded"], 1)
            self.assertIsNotNone(a2["spearman"]["bootstrap_ci95"])
            self.assertTrue((out / "statistical-assumptions-and-sensitivity.csv").is_file())
            rep = subprocess.run([sys.executable, "-B", str(out / "reproduce_stats.py"), str(inp), str(out / "repro")], capture_output=True, text=True)
            self.assertEqual(rep.returncode, 0, rep.stdout + rep.stderr)


if __name__ == "__main__":
    unittest.main()
