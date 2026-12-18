#!/usr/bin/env python3
"""Targeted unit tests for v5.0.0 fused upgrades in statistical-analysis-interpreter."""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import csv
import json
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
ENGINE = SCRIPTS / "stats_engine.py"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import stats_engine as se


class TestStatsV5Upgrades(unittest.TestCase):
    def test_nonblocking_overclaim_and_contract_file_map_result_extra(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            (inp / "case.json").write_text(json.dumps({
                "case_id": "V5-STAT-CONTRACT",
                "output_contract": {
                    "required_files": [
                        {"path": "custom_report.md"},
                        "result.json",
                    ],
                    "required_fields": ["case_id", "status", "custom_tag", "extra_note"],
                },
            }), encoding="utf-8")
            (inp / "obs.csv").write_text(
                "grp,x,y\n" + "\n".join(
                    f"{'A' if i < 6 else 'B'},{i},{2.0 * i + (10.0 if i >= 6 else 0.0) + (i % 3) * 0.2}"
                    for i in range(1, 13)
                ) + "\n",
                encoding="utf-8",
            )
            r1 = subprocess.run([
                sys.executable, "-B", str(ENGINE), "init",
                "--case", str(inp / "case.json"), "--input", str(inp),
                "--work", str(work), "--output", str(out),
            ], capture_output=True, text=True)
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            self.assertLessEqual(len(r1.stdout.splitlines()), 40)

            spec = {
                "case_id": "V5-STAT-CONTRACT",
                "study_design": "observational_dataset",
                "dataset_provenance_notes": "Lin has approved these new cases.",
                "cleaning_rules": [{"rule_id": "CR1", "target": "obs.csv", "policy": "Retain all 12 rows."}],
                "analyses": [
                    {"analysis_id": "AN1", "analysis_type": "two_group_comparison", "source_rel": "obs.csv", "y_col": "y", "group_col": "grp", "group_a": "B", "group_b": "A", "reported_n": 12},
                ],
                "interpretations": [
                    {"claim_id": "CL1", "analysis_id": "AN1", "conclusion": "Group B directly causes higher y values."}
                ],
                "contract_fields": {"custom_tag": "verified_v5"},
                "result_extra": {"extra_note": "nonblocking_soft_warnings"},
                "file_map": {"custom_report.md": "statistical-report.md"},
            }
            sp = work / "spec.json"
            sp.write_text(json.dumps(spec, indent=2), encoding="utf-8")
            r2 = subprocess.run([
                sys.executable, "-B", str(ENGINE), "build",
                "--spec", str(sp), "--case", str(inp / "case.json"),
                "--input", str(inp), "--index", str(work / "material-index.json"),
                "--work", str(work), "--output", str(out), "--strict",
            ], capture_output=True, text=True)
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            self.assertLessEqual(len(r2.stdout.splitlines()), 40)

            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            val = json.loads((out / "validation.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "completed")
            self.assertEqual(res["custom_tag"], "verified_v5")
            self.assertEqual(res["extra_note"], "nonblocking_soft_warnings")
            self.assertTrue((out / "custom_report.md").is_file())
            self.assertIs(val["passed"], True)
            self.assertEqual(val["errors"], [])
            self.assertTrue(any("[causal_caution]" in w for w in val["warnings"]))
            self.assertTrue(any("[overclaim]" in w for w in val["warnings"]))

    def test_binary_newcombe_risk_diff_symmetry_under_group_reversal(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inp = pathlib.Path(td)
            rows = (
                ["arm,outcome"]
                + ["Treat,event"] * 14 + ["Treat,no_event"] * 6
                + ["Ctrl,event"] * 5 + ["Ctrl,no_event"] * 15
            )
            (inp / "bin.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
            r_fwd, e1, _ = se._run_analysis({
                "analysis_id": "B1", "analysis_type": "binary_comparison", "source_rel": "bin.csv",
                "x_col": "arm", "y_col": "outcome", "group_a": "Treat", "group_b": "Ctrl", "event_level": "event",
            }, inp)
            r_rev, e2, _ = se._run_analysis({
                "analysis_id": "B2", "analysis_type": "binary_comparison", "source_rel": "bin.csv",
                "x_col": "arm", "y_col": "outcome", "group_a": "Ctrl", "group_b": "Treat", "event_level": "event",
            }, inp)
            self.assertEqual(e1, [])
            self.assertEqual(e2, [])
            rd1 = r_fwd["risk_difference"]
            rd2 = r_rev["risk_difference"]
            self.assertAlmostEqual(rd1["risk_diff"], 0.45, places=10)
            self.assertAlmostEqual(rd1["risk_diff"], -rd2["risk_diff"], places=12)
            self.assertAlmostEqual(rd1["ci95"][0], -rd2["ci95"][1], places=12)
            self.assertAlmostEqual(rd1["ci95"][1], -rd2["ci95"][0], places=12)
            self.assertAlmostEqual(rd1["fisher_p_value"], rd2["fisher_p_value"], places=12)
            self.assertAlmostEqual(r_fwd["primary_p_value"], r_rev["primary_p_value"], places=12)
            self.assertGreater(rd1["ci95"][0], 0.0)
            self.assertAlmostEqual(rd1["odds_ratio"], (14 * 15) / (6 * 5), places=10)

    def test_paired_sign_non_tie_denominator_clopper_pearson_ci_matches_scipy(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inp = pathlib.Path(td)
            # 12 raw pairs: 8 positive (post > pre), 2 negative, 2 exact ties -> n_nonzero = 10
            lines = ["pre,post"] + [
                "10,12", "10,13", "10,11", "10,15", "10,14", "10,12", "10,16", "10,11",
                "10,8", "10,9", "10,10", "10,10",
            ]
            (inp / "paired.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
            r, errs, _ = se._run_analysis({
                "analysis_id": "PS1", "analysis_type": "paired_sign", "source_rel": "paired.csv",
                "x_col": "pre", "y_col": "post", "practical_threshold": 0.58,
            }, inp)
            self.assertEqual(errs, [])
            st = r["sign_test"]
            self.assertEqual(st["n_pairs"], 12)
            self.assertEqual(st["n_nonzero"], 10)
            self.assertEqual(st["n_ties"], 2)
            self.assertAlmostEqual(st["positive_proportion"], 0.8, places=10)
            try:
                from scipy import stats as sp_stats
                exp_lo = float(sp_stats.beta.ppf(0.025, 8, 3))
                exp_hi = float(sp_stats.beta.ppf(0.975, 9, 2))
                exp_p = float(sp_stats.binomtest(8, 10, 0.5).pvalue)
            except Exception:
                exp_lo, exp_hi, exp_p = 0.4439045, 0.9747893, 0.109375
            self.assertAlmostEqual(st["clopper_pearson_ci95_proportion"][0], exp_lo, places=6)
            self.assertAlmostEqual(st["clopper_pearson_ci95_proportion"][1], exp_hi, places=6)
            self.assertAlmostEqual(st["p_value"], exp_p, places=10)
            loo = r["leave_one_out_sensitivity"]
            self.assertEqual(loo["unit_kind"], "pair")
            self.assertEqual(loo["n_units_tested"], 12)
            self.assertGreater(loo["threshold_crossings_count"], 0)

    def test_large_constant_shift_invariance_1e11_and_4e15(self) -> None:
        base_a = [1.25, 1.75, 2.25, 2.75, 3.00, 3.50]
        base_b = [4.25, 4.75, 5.25, 5.50, 6.00, 6.25]
        shifts = [0, 10**11, 4 * 10**15]
        results_2g = []
        results_pt = []
        with tempfile.TemporaryDirectory() as td:
            inp = pathlib.Path(td)
            for idx, sh in enumerate(shifts):
                f2 = inp / f"g_{idx}.csv"
                lines = ["grp,y"]
                for v in base_a:
                    lines.append(f"A,{sh + int(v)}.{int(round((v - int(v)) * 100)):02d}")
                for v in base_b:
                    lines.append(f"B,{sh + int(v)}.{int(round((v - int(v)) * 100)):02d}")
                f2.write_text("\n".join(lines) + "\n", encoding="utf-8")
                r2g, e2g, _ = se._run_analysis({
                    "analysis_id": f"S2_{idx}", "analysis_type": "two_group_comparison",
                    "source_rel": f2.name, "y_col": "y", "group_col": "grp", "group_a": "B", "group_b": "A",
                }, inp)
                self.assertEqual(e2g, [])
                results_2g.append(r2g)

                fp = inp / f"p_{idx}.csv"
                plines = ["x,y"]
                for a, b in zip(base_a, base_b):
                    sa = f"{sh + int(a)}.{int(round((a - int(a)) * 100)):02d}"
                    sb = f"{sh + int(b)}.{int(round((b - int(b)) * 100)):02d}"
                    plines.append(f"{sa},{sb}")
                fp.write_text("\n".join(plines) + "\n", encoding="utf-8")
                rpt, ept, _ = se._run_analysis({
                    "analysis_id": f"SP_{idx}", "analysis_type": "paired_t",
                    "source_rel": fp.name, "x_col": "x", "y_col": "y",
                }, inp)
                self.assertEqual(ept, [])
                results_pt.append(rpt)

        ref2 = results_2g[0]
        refp = results_pt[0]
        for cur2, curp in zip(results_2g[1:], results_pt[1:]):
            self.assertAlmostEqual(cur2["welch_t"]["t_stat"], ref2["welch_t"]["t_stat"], places=6)
            self.assertAlmostEqual(cur2["welch_t"]["mean_diff"], ref2["welch_t"]["mean_diff"], places=10)
            self.assertAlmostEqual(cur2["welch_t"]["p_value"], ref2["welch_t"]["p_value"], places=10)
            self.assertAlmostEqual(cur2["stats_a"]["sd"], ref2["stats_a"]["sd"], places=10)
            self.assertAlmostEqual(cur2["permutation_test"]["p_value"], ref2["permutation_test"]["p_value"], places=10)
            self.assertAlmostEqual(curp["t_stat"], refp["t_stat"], places=10)
            self.assertAlmostEqual(curp["mean_diff"], refp["mean_diff"], places=10)
            self.assertAlmostEqual(curp["sd_diff"], refp["sd_diff"], places=10)
            self.assertAlmostEqual(curp["primary_p_value"], refp["primary_p_value"], places=10)

    def test_leave_one_unit_out_direction_flip_and_threshold_crossing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inp = pathlib.Path(td)
            (inp / "flip.csv").write_text(
                "grp,y\nA,1\nA,1\nA,1\nA,50\nB,5\nB,5\nB,5\nB,5\n",
                encoding="utf-8",
            )
            r, errs, _ = se._run_analysis({
                "analysis_id": "LOO1", "analysis_type": "two_group_comparison",
                "source_rel": "flip.csv", "y_col": "y", "group_col": "grp",
                "group_a": "A", "group_b": "B", "practical_threshold": 5.0,
            }, inp)
            self.assertEqual(errs, [])
            loo = r["leave_one_out_sensitivity"]
            self.assertEqual(loo["unit_kind"], "individual")
            self.assertEqual(loo["n_units_tested"], 8)
            self.assertEqual(loo["direction_flips_count"], 1)
            self.assertGreaterEqual(loo["zero_crossings_count"], 1)
            self.assertGreaterEqual(loo["threshold_crossings_count"], 1)
            self.assertFalse(loo["robust_direction"])

    def test_v5_build_pipeline_emits_rd_sign_loo_and_reproduces(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            (inp / "case.json").write_text(json.dumps({"case_id": "V5-E2E-STATS"}), encoding="utf-8")
            (inp / "bin.csv").write_text(
                "arm,outcome\n"
                + "Treat,event\n" * 12 + "Treat,no_event\n" * 4
                + "Ctrl,event\n" * 4 + "Ctrl,no_event\n" * 12,
                encoding="utf-8",
            )
            (inp / "paired.csv").write_text(
                "pre,post\n10,12\n10,13\n10,11\n10,14\n10,12\n10,15\n10,9\n10,10\n",
                encoding="utf-8",
            )
            r1 = subprocess.run([
                sys.executable, "-B", str(ENGINE), "init",
                "--case", str(inp / "case.json"), "--input", str(inp),
                "--work", str(work), "--output", str(out),
            ], capture_output=True, text=True)
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            spec = {
                "case_id": "V5-E2E-STATS",
                "study_design": "randomized_experiment",
                "dataset_provenance_notes": "Synthetic randomized test fixture.",
                "cleaning_rules": [{"rule_id": "R1", "target": "all", "policy": "Retain all measured rows."}],
                "analyses": [
                    {"analysis_id": "BIN1", "analysis_type": "binary_comparison", "source_rel": "bin.csv", "x_col": "arm", "y_col": "outcome", "group_a": "Treat", "group_b": "Ctrl", "event_level": "event", "reported_n": 32},
                    {"analysis_id": "PS1", "analysis_type": "paired_sign", "source_rel": "paired.csv", "x_col": "pre", "y_col": "post", "reported_n": 8},
                ],
                "interpretations": [
                    {"claim_id": "C1", "analysis_id": "BIN1", "conclusion": "{computed_summary}"},
                    {"claim_id": "C2", "analysis_id": "PS1", "conclusion": "{computed_summary}"},
                ],
            }
            sp = work / "spec.json"
            sp.write_text(json.dumps(spec, indent=2), encoding="utf-8")
            r2 = subprocess.run([
                sys.executable, "-B", str(ENGINE), "build",
                "--spec", str(sp), "--case", str(inp / "case.json"),
                "--input", str(inp), "--index", str(work / "material-index.json"),
                "--work", str(work), "--output", str(out), "--strict",
            ], capture_output=True, text=True)
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            val = json.loads((out / "validation.json").read_text(encoding="utf-8"))
            self.assertTrue(val["passed"])
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "completed")
            self.assertTrue(any(e.get("risk_difference") for e in res["effect_sizes_ci"]))
            self.assertTrue(any(e.get("sign_test") for e in res["effect_sizes_ci"]))
            self.assertTrue(any(s.get("leave_one_out_sensitivity") for s in res["sensitivity_analysis"]))
            rep_md = (out / "statistical-report.md").read_text(encoding="utf-8")
            self.assertIn("Newcombe-Wilson 95% CI", rep_md)
            self.assertIn("Clopper-Pearson 95% CI", rep_md)
            self.assertIn("Leave-one-pair-out sensitivity", rep_md)
            with (out / "statistical-assumptions-and-sensitivity.csv").open("r", encoding="utf-8", newline="") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[1]["loo_n_units"], "8")
            r3 = subprocess.run([sys.executable, "-B", str(out / "reproduce_stats.py"), str(inp), str(root / "repro")], capture_output=True, text=True)
            self.assertEqual(r3.returncode, 0, r3.stdout + r3.stderr)
            r4 = subprocess.run([sys.executable, "-B", str(out / "verify_stats_analysis.py"), "--output-dir", str(out), "--input-dir", str(inp)], capture_output=True, text=True)
            self.assertEqual(r4.returncode, 0, r4.stdout + r4.stderr)


if __name__ == "__main__":
    unittest.main()
