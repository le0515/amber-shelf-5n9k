#!/usr/bin/env python3
"""v2.1 tests for statistical-analysis-interpreter: automatic Holm pairwise post-hoc on multi_group_comparison,
OLS standardized beta + VIF + Durbin-Watson diagnostics, and full report rendering."""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path
import subprocess
import tempfile
import unittest

SKILL_DIR = Path(__file__).resolve().parent.parent
ENGINE = SKILL_DIR / "scripts" / "stats_engine.py"


class TestStatsV21(unittest.TestCase):
    def test_v21_multigroup_posthoc_and_ols_vif_stdbeta_dw(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            rows = ["grp,x1,x2,y"]
            for i in range(1, 11):
                rows.append(f"G1,{i},{2.0*i + 0.05*(i%3)},{10.0 + 1.2*i + (i%2)*0.3}")
                rows.append(f"G2,{i},{2.0*i + 0.04*(i%4)},{25.0 + 1.2*i + (i%3)*0.2}")
                rows.append(f"G3,{i},{2.0*i + 0.03*(i%5)},{45.0 + 1.2*i + (i%2)*0.4}")
            (inp / "data.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
            (inp / "case.json").write_text(json.dumps({"case_id": "STATS_V21"}), encoding="utf-8")
            r1 = subprocess.run([sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)], capture_output=True, text=True)
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            spec = {
                "case_id": "STATS_V21",
                "study_design": "observational_dataset",
                "cleaning_rules": [{"rule_id": "CR1", "target": "data.csv", "policy": "Retain all 30 complete rows", "rationale": "No missingness"}],
                "analyses": [
                    {"analysis_id": "A1", "analysis_type": "multi_group_comparison", "source_rel": "data.csv", "reported_n": 30, "y_col": "y", "group_col": "grp"},
                    {"analysis_id": "A2", "analysis_type": "ols_regression", "source_rel": "data.csv", "reported_n": 30, "y_col": "y", "x_cols": ["x1", "x2"]},
                ],
                "interpretations": [
                    {"claim_id": "CL1", "analysis_id": "A1", "conclusion": "All three groups differ strongly in y with Holm-adjusted pairwise post-hoc confirmation."},
                    {"claim_id": "CL2", "analysis_id": "A2", "conclusion": "x1 and x2 exhibit severe multicollinearity (VIF >= 10), warranting caution in individual slope interpretation."},
                ],
            }
            sp = work / "spec.json"
            sp.write_text(json.dumps(spec, indent=2), encoding="utf-8")
            r2 = subprocess.run([sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--index", str(work / "material-index.json"), "--work", str(work), "--output", str(out)], capture_output=True, text=True)
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            snap = json.loads((out / "statistics.snapshot.json").read_text(encoding="utf-8"))
            a1, a2 = snap[0], snap[1]
            self.assertEqual(len(a1["pairwise_posthoc"]), 3)
            self.assertIn("p_welch_holm", a1["pairwise_posthoc"][0])
            self.assertIn("p_mwu_holm", a1["pairwise_posthoc"][0])
            self.assertTrue(a2["high_vif_features"])
            self.assertGreater(a2["vif"]["x1"], 10.0)
            self.assertIsNotNone(a2["durbin_watson"])
            self.assertIsNotNone(a2["coefficients"][1]["std_beta"])
            rep = (out / "statistical-report.md").read_text(encoding="utf-8")
            self.assertIn("Pairwise post-hoc", rep)
            self.assertIn("Durbin-Watson=", rep)


if __name__ == "__main__":
    unittest.main()
