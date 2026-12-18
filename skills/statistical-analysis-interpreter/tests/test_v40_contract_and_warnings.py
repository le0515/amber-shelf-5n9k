#!/usr/bin/env python3
"""v4.1.1 regression tests: advisory causal/overclaim wording & secondary unavailable analysis do not force partial; custom output_contract works."""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
ENGINE = ROOT / "scripts" / "stats_engine.py"


class TestStatsV40ContractAndWarnings(unittest.TestCase):
    def test_advisory_causal_warning_and_custom_contract_complete_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            (inp / "case.json").write_text(
                json.dumps(
                    {
                        "case_id": "V40_STATS_CONTRACT",
                        "output_contract": {
                            "status": "answered|partial|input_error",
                            "required_files": [
                                "custom_stats.csv",
                                "custom_report.md",
                                "result.json",
                            ],
                            "required_fields": [
                                "case_id",
                                "status",
                                "key_findings",
                                "statistical_results",
                            ],
                        },
                    }
                ),
                encoding="utf-8",
            )
            (inp / "obs.csv").write_text(
                "grp,x,y,const_col\n"
                "A,1,10,5\nA,2,12,5\nA,3,13,5\nA,4,15,5\nA,5,16,5\nA,6,18,5\n"
                "B,1,22,5\nB,2,25,5\nB,3,27,5\nB,4,29,5\nB,5,31,5\nB,6,34,5\n",
                encoding="utf-8",
            )
            r1 = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(ENGINE),
                    "init",
                    "--case",
                    str(inp / "case.json"),
                    "--input",
                    str(inp),
                    "--work",
                    str(work),
                    "--output",
                    str(out),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            self.assertLessEqual(len(r1.stdout.splitlines()), 40)

            spec = {
                "case_id": "V40_STATS_CONTRACT",
                "study_design": "observational_dataset",
                "dataset_provenance_notes": "Observational lab measurements.",
                "cleaning_rules": [{"rule_id": "R1", "policy": "Keep all measured rows."}],
                "analyses": [
                    {
                        "analysis_id": "G1",
                        "analysis_type": "two_group_comparison",
                        "source_rel": "obs.csv",
                        "group_col": "grp",
                        "group_a": "A",
                        "group_b": "B",
                        "y_col": "y",
                        "primary_test": "welch_t",
                        "family_id": "main",
                        "reported_n": 12,
                    },
                    {
                        "analysis_id": "C_CONST",
                        "analysis_type": "correlation",
                        "source_rel": "obs.csv",
                        "x_col": "const_col",
                        "y_col": "y",
                        "primary_test": "pearson",
                        "reported_n": 12,
                    },
                ],
                "interpretations": [
                    {
                        "claim_id": "CL1",
                        "analysis_id": "G1",
                        # Deliberately include causal wording on observational_dataset to verify warning-only handling
                        "conclusion": "Group B directly causes higher y values than Group A.",
                        "assumptions_and_limits": "Observational sample.",
                    },
                    {
                        "claim_id": "CL2",
                        "analysis_id": "C_CONST",
                        "conclusion": "{computed_summary}",
                        "assumptions_and_limits": "Constant predictor cannot yield correlation.",
                    },
                ],
                "contract_fields": {
                    "key_findings": ["Group B exceeds Group A (Welch t, Holm-adjusted).", "const_col has zero variance."],
                },
                "file_map": {
                    "custom_stats.csv": "statistical-results.csv",
                    "custom_report.md": "statistical-report.md",
                },
            }
            sp = work / "stats-spec.json"
            sp.write_text(json.dumps(spec, indent=2), encoding="utf-8")

            r2 = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(ENGINE),
                    "build",
                    "--spec",
                    str(sp),
                    "--case",
                    str(inp / "case.json"),
                    "--input",
                    str(inp),
                    "--index",
                    str(work / "material-index.json"),
                    "--work",
                    str(work),
                    "--output",
                    str(out),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            self.assertLessEqual(len(r2.stdout.splitlines()), 40)

            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            val = json.loads((out / "validation.json").read_text(encoding="utf-8"))
            man = json.loads((out / "run-manifest.json").read_text(encoding="utf-8"))

            self.assertEqual(res["status"], "answered")
            self.assertEqual(len(res["key_findings"]), 2)
            self.assertTrue((out / "custom_stats.csv").is_file())
            self.assertTrue((out / "custom_report.md").is_file())
            self.assertTrue(val["passed"])
            self.assertEqual(val["errors"], [])
            self.assertTrue(any("[causal_caution]" in w for w in val["warnings"]))
            self.assertEqual(val["unavailable_analyses"], ["C_CONST"])
            self.assertTrue(man["complete"])

            r3 = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(out / "verify_delivery.py"),
                    "--input-dir",
                    str(inp),
                    "--with-domain",
                    "--report",
                    str(work / "delivery-review.json"),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(r3.returncode, 0, r3.stdout + r3.stderr)
            self.assertLessEqual(len(r3.stdout.splitlines()), 40)


if __name__ == "__main__":
    unittest.main()
