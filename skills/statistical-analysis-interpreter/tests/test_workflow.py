#!/usr/bin/env python3
"""End-to-end tests for statistical-analysis-interpreter (CSV + dynamic SQLite + all 7 executors)."""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import json
import pathlib
import sqlite3
import subprocess
import tempfile
import unittest

SKILL_DIR = pathlib.Path(__file__).resolve().parent.parent
ENGINE = SKILL_DIR / "scripts" / "stats_engine.py"
DEMO_DIR = SKILL_DIR / "examples" / "minimal-demo"


class TestStatisticalAnalysisInterpreter(unittest.TestCase):
    def test_full_csv_and_sqlite_pipeline(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp = root / "input"
            work = root / "work"
            out = root / "output"
            inp.mkdir()
            for f in DEMO_DIR.iterdir():
                if f.is_file():
                    (inp / f.name).write_bytes(f.read_bytes())

            # Dynamically build a realistic SQLite table (Iris-like 3-group structure, 30 rows)
            con = sqlite3.connect(inp / "measurements.sqlite")
            con.execute("CREATE TABLE iris_sample (species TEXT, petal_len REAL, sepal_len REAL, size_bin TEXT)")
            rows = []
            for i in range(10):
                rows.append(("setosa", 1.4 + i * 0.03, 5.0 + i * 0.04, "small"))
                rows.append(("versicolor", 4.2 + i * 0.05, 5.9 + i * 0.04, "medium"))
                rows.append(("virginica", 5.6 + i * 0.06, 6.6 + i * 0.05, "large"))
            con.executemany("INSERT INTO iris_sample VALUES (?, ?, ?, ?)", rows)
            con.commit()
            con.close()

            r_init = subprocess.run(
                [sys.executable, str(ENGINE), "init", "--case", str(inp / "sample-case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True,
            )
            self.assertEqual(r_init.returncode, 0, r_init.stdout + r_init.stderr)
            profile = json.loads((work / "data-profile.json").read_text(encoding="utf-8"))
            self.assertEqual(len(profile["profiles"]), 2)

            spec = {
                "case_id": "DEMO_STATS_01",
                "study_design": "observational_dataset",
                "dataset_provenance_notes": "Computed directly from concrete_demo.csv (N=12) and measurements.sqlite (N=30); no relabeling of legacy baselines and no claim that Lin approved these cases.",
                "cleaning_rules": [
                    {"rule_id": "CR01", "target": "concrete_demo.csv", "policy": "No missing or duplicate rows detected; retain all 12 rows.", "rationale": "Exact snapshot."}
                ],
                "analyses": [
                    {"analysis_id": "AN01", "analysis_type": "descriptive", "source_rel": "concrete_demo.csv", "y_col": "strength_mpa", "group_col": "mix_group", "reported_n": 12},
                    {"analysis_id": "AN02", "analysis_type": "correlation", "source_rel": "concrete_demo.csv", "x_col": "cement_kg_m3", "y_col": "strength_mpa", "reported_n": 12},
                    {"analysis_id": "AN03", "analysis_type": "ols_regression", "source_rel": "concrete_demo.csv", "y_col": "strength_mpa", "x_cols": ["cement_kg_m3", "water_kg_m3"], "reported_n": 12},
                    {"analysis_id": "AN04", "analysis_type": "two_group_comparison", "source_rel": "measurements.sqlite", "table_name": "iris_sample", "y_col": "petal_len", "group_col": "species", "group_a": "setosa", "group_b": "virginica", "reported_n": 30},
                    {"analysis_id": "AN05", "analysis_type": "multi_group_comparison", "source_rel": "measurements.sqlite", "table_name": "iris_sample", "y_col": "petal_len", "group_col": "species", "reported_n": 30},
                    {"analysis_id": "AN06", "analysis_type": "categorical_chi2", "source_rel": "measurements.sqlite", "table_name": "iris_sample", "x_col": "species", "y_col": "size_bin", "reported_n": 30},
                    {"analysis_id": "AN07", "analysis_type": "sql_query", "source_rel": "measurements.sqlite", "sql": "SELECT species, COUNT(*) AS n, AVG(petal_len) AS avg_pl FROM iris_sample GROUP BY species ORDER BY species"},
                ],
                "interpretations": [
                    {
                        "claim_id": "CL01",
                        "analysis_id": "AN02",
                        "conclusion": "Cement content exhibits a strong positive linear and monotonic association with compressive strength.",
                        "practical_significance_note": "Pearson r > 0.99 with tight 95pct CI.",
                        "assumptions_and_limits": "Illustrative observational data; association does not prove causality.",
                    },
                    {
                        "claim_id": "CL02",
                        "analysis_id": "AN05",
                        "conclusion": "Petal length differs substantially across the three iris species under both ANOVA and Kruskal-Wallis.",
                        "practical_significance_note": "Large eta^2 effect size with Holm-adjusted p < 0.001.",
                        "assumptions_and_limits": "Synthetic SQLite test fixture.",
                    },
                ],
                "exceptions": [],
                "contract_fields": {},
            }
            spec_p = work / "stats-spec.json"
            spec_p.write_text(json.dumps(spec, indent=2), encoding="utf-8")

            r_build = subprocess.run(
                [
                    sys.executable, str(ENGINE), "build",
                    "--spec", str(spec_p),
                    "--case", str(inp / "sample-case.json"),
                    "--input", str(inp),
                    "--index", str(work / "material-index.json"),
                    "--work", str(work),
                    "--output", str(out),
                    "--strict",
                ],
                capture_output=True, text=True,
            )
            self.assertEqual(r_build.returncode, 0, r_build.stdout + r_build.stderr)
            recheck=subprocess.run([sys.executable,"-B",str(out/"reproduce_stats.py"),str(inp),str(out/"new")],capture_output=True,text=True)
            self.assertEqual(recheck.returncode,0,recheck.stdout+recheck.stderr)
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "completed")
            by_id = {x["analysis_id"]: x for x in res["statistical_results"]}
            # Check real computed values
            self.assertGreater(by_id["AN02"]["pearson"]["r"], 0.99)
            self.assertGreater(by_id["AN03"]["r_squared"], 0.99)
            self.assertLess(by_id["AN04"]["welch_t"]["p_value"], 1e-6)
            self.assertGreater(by_id["AN05"]["one_way_anova"]["eta_squared"], 0.95)
            self.assertEqual(by_id["AN07"]["returned_rows"], 3)
            # Holm-Bonferroni applied to all 5 inferential tests
            self.assertEqual(by_id["AN02"]["multiple_testing_m"], 5)
            self.assertIn("p_value_holm", by_id["AN05"])

            # Verify standalone verifier passes
            r_ver = subprocess.run([sys.executable, str(out / "verify_stats_analysis.py"), str(out), str(inp)], capture_output=True, text=True)
            self.assertEqual(r_ver.returncode, 0, r_ver.stdout + r_ver.stderr)


if __name__ == "__main__":
    unittest.main()
