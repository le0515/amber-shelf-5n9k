#!/usr/bin/env python3
"""v5.0.0 upgrade tests for research-data-visualizer:
1. Measured title/subtitle/legend/tick glyph-extent layout & post-render zero-clipping ink/collision audit.
2. Explicit SD / SE / Student-t CI95 error bars across bar_with_error, point_summary, and line with
   graceful n=1 and zero-dispersion safety + exact error_bar_ledger export.
3. Multi-variable correlation matrix pairwise valid-n ledger distinguishing insufficient_n (n<3)
   from constant_variable (r=null).
4. Full init -> build -> verify -> plot_repro E2E compliance.
"""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import csv
import json
import math
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
ENGINE = SCRIPTS / "viz_engine.py"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import viz_engine as ve


class TestVizV5Upgrades(unittest.TestCase):
    def test_measured_layout_long_title_subtitle_legend_zero_clipping_audit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = pathlib.Path(td)
            # Heuristic fallback helper check (without renderer)
            w_px, h_px, method = ve._measure_text_px("Long Analytical Title 测试标题", 11.0, dpi=300.0, bold=True)
            self.assertGreater(w_px, 0)
            self.assertGreater(h_px, 0)
            self.assertIn(method, ("pillow_font", "heuristic_estimate"))

            rows = []
            groups = [
                "Ultra-High-Concentration Catalytic Preconditioning Regime Alpha-01",
                "Intermediate-Concentration Thermal Stabilization Regime Beta-02",
                "Low-Concentration Ambient Control Reference Group Gamma-03",
                "Baseline Untreated Verification Calibration Standard Delta-04",
            ]
            for gi, g in enumerate(groups):
                for xi in range(1, 6):
                    rows.append({
                        "dose": xi * 10.0,
                        "signal": 5.0 + gi * 3.5 + xi * 1.4 + (xi % 2) * 0.3,
                        "treatment": g,
                    })
            res = ve._render_chart(
                {
                    "chart_id": "fig_layout",
                    "basename": "layout_long_labels",
                    "chart_type": "scatter",
                    "x_col": "dose",
                    "y_col": "signal",
                    "group_col": "treatment",
                    "show_trendline": True,
                    "title": (
                        "Comprehensive Multi-Regime Catalytic Response Across Extended Dose Escalation "
                        "Protocols with Automated Glyph-Extent Wrapping and Zero-Clipping Verification"
                    ),
                    "subtitle": "Sub-cohort measurements plotted with Okabe-Ito colorblind-safe palette and OLS 95pct CI bands",
                    "x_label": "Normalized Catalyst Dosing Concentration Across Experimental Runs (mg/L)",
                    "y_label": "Steady-State Electrochemical Sensor Response Amplitude (mV)",
                },
                rows,
                out,
            )
            self.assertTrue(res["exported"], res)
            la = res.get("layout_audit") or {}
            self.assertTrue(la.get("passed"), la)
            self.assertEqual(la.get("off_canvas_ink_pixels"), 0, la)
            self.assertEqual(la.get("border_ink_pixels"), 0, la)
            self.assertEqual(la.get("label_collisions"), 0, la)
            self.assertTrue(la.get("svg_valid"), la)
            self.assertGreaterEqual(la.get("title_lines", 0), 2, la)
            self.assertTrue(la.get("has_subtitle"), la)
            self.assertTrue(la.get("legend_wrapped"), la)
            if la.get("pil_border_audited"):
                self.assertGreater(la.get("min_margin_px", 0), 0, la)

    def test_error_bars_sd_se_tci95_singleton_and_zero_dispersion_across_chart_types(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = pathlib.Path(td)
            rows = [
                # Normal group (n=4): mean=20, sd=sqrt(10/3)=1.825741858
                {"grp": "Normal", "x": 1, "val": 18.0},
                {"grp": "Normal", "x": 1, "val": 19.0},
                {"grp": "Normal", "x": 1, "val": 21.0},
                {"grp": "Normal", "x": 1, "val": 22.0},
                # Singleton group (n=1): must NOT crash and must draw NO fake error bar
                {"grp": "Singleton", "x": 1, "val": 14.5},
                # Zero-dispersion group (n=3 identical): SD=0, zero-length, no NaN
                {"grp": "ZeroDisp", "x": 1, "val": 9.0},
                {"grp": "ZeroDisp", "x": 1, "val": 9.0},
                {"grp": "ZeroDisp", "x": 1, "val": 9.0},
            ]
            # Test sd, se, ci95 (via error_bar alias too) on bar_with_error and point_summary
            for ctype in ("bar_with_error", "point_summary"):
                for mode in ("sd", "se", "ci95"):
                    res = ve._render_chart(
                        {
                            "chart_id": f"{ctype}_{mode}",
                            "basename": f"{ctype}_{mode}",
                            "chart_type": ctype,
                            "x_col": "grp",
                            "y_col": "val",
                            "error_bar": mode,
                            "group_order": ["Normal", "Singleton", "ZeroDisp"],
                            "title": f"{ctype} ({mode})",
                            "x_label": "Group",
                            "y_label": "Value",
                        },
                        rows,
                        out,
                    )
                    self.assertTrue(res["exported"], (ctype, mode, res))
                    ledger = {item["group"]: item for item in res.get("error_bar_ledger", [])}
                    self.assertEqual(set(ledger), {"Normal", "Singleton", "ZeroDisp"})

                    # Check Normal exact endpoints
                    norm = ledger["Normal"]
                    sd_exp = math.sqrt(10.0 / 3.0)
                    se_exp = sd_exp / 2.0
                    delta_exp = sd_exp if mode == "sd" else (se_exp if mode == "se" else ve._t_crit_95(3) * se_exp)
                    self.assertAlmostEqual(norm["mean"], 20.0, places=7)
                    self.assertAlmostEqual(norm["err_low"], 20.0 - delta_exp, places=6)
                    self.assertAlmostEqual(norm["err_high"], 20.0 + delta_exp, places=6)
                    self.assertEqual(norm["n"], 4)
                    self.assertEqual(norm["error_mode"], mode)
                    self.assertEqual(norm["state"], "drawn")
                    self.assertTrue(norm["note"])

                    # Check Singleton safety
                    sing = ledger["Singleton"]
                    self.assertEqual(sing["n"], 1)
                    self.assertAlmostEqual(sing["mean"], 14.5, places=7)
                    self.assertIsNone(sing["err_low"])
                    self.assertIsNone(sing["err_high"])
                    self.assertEqual(sing["state"], "one_observation")
                    self.assertIn("n=1", sing["note"])

                    # Check Zero-dispersion safety
                    zd = ledger["ZeroDisp"]
                    self.assertEqual(zd["n"], 3)
                    self.assertAlmostEqual(zd["mean"], 9.0, places=7)
                    self.assertAlmostEqual(zd["err_low"], 9.0, places=7)
                    self.assertAlmostEqual(zd["err_high"], 9.0, places=7)
                    self.assertEqual(zd["state"], "zero_dispersion")
                    self.assertIn("zero_dispersion", zd["note"])

                    la = res.get("layout_audit") or {}
                    self.assertTrue(la.get("passed"), (ctype, mode, la))

            # Line plot with mixed replicates (n=3 normal, n=1 singleton, n=3 zero-dispersion)
            line_rows = [
                {"t": 0, "grp": "ArmA", "y": 10.0},
                {"t": 0, "grp": "ArmA", "y": 12.0},
                {"t": 0, "grp": "ArmA", "y": 14.0},
                {"t": 1, "grp": "ArmA", "y": 15.0},  # n=1 singleton
                {"t": 2, "grp": "ArmA", "y": 20.0},
                {"t": 2, "grp": "ArmA", "y": 20.0},
                {"t": 2, "grp": "ArmA", "y": 20.0},  # zero dispersion
            ]
            r_line = ve._render_chart(
                {
                    "chart_id": "line_eb",
                    "basename": "line_mixed_eb",
                    "chart_type": "line",
                    "x_col": "t",
                    "y_col": "y",
                    "group_col": "grp",
                    "replicates": "mean",
                    "error_bar": "ci95",
                    "title": "Line Plot with Mixed Replicates",
                    "x_label": "Time",
                    "y_label": "Response",
                },
                line_rows,
                out,
            )
            self.assertTrue(r_line["exported"], r_line)
            l_by_x = {item["x"]: item for item in r_line["error_bar_ledger"]}
            self.assertEqual(l_by_x[0.0]["state"], "drawn")
            self.assertEqual(l_by_x[1.0]["state"], "one_observation")
            self.assertIsNone(l_by_x[1.0]["err_low"])
            self.assertEqual(l_by_x[2.0]["state"], "zero_dispersion")
            self.assertAlmostEqual(l_by_x[2.0]["err_low"], 20.0, places=7)
            self.assertAlmostEqual(l_by_x[2.0]["err_high"], 20.0, places=7)

    def test_correlation_matrix_pairwise_n_ledger_insufficient_n_vs_constant_variable(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = pathlib.Path(td)
            rows = [
                {"a": 1.0, "b": 2.1, "sparse": 10.0, "const": 7.0},
                {"a": 2.0, "b": 3.9, "sparse": 20.0, "const": 7.0},
                {"a": 3.0, "b": 6.2, "sparse": "", "const": 7.0},
                {"a": 4.0, "b": 7.8, "sparse": "", "const": 7.0},
                {"a": 5.0, "b": 10.1, "sparse": "", "const": 7.0},
                {"a": 6.0, "b": 12.2, "sparse": "", "const": 7.0},
            ]
            res = ve._render_chart(
                {
                    "chart_id": "hm_v5",
                    "basename": "corr_ledger",
                    "chart_type": "heatmap_corr",
                    "columns": ["a", "b", "sparse", "const"],
                    "title": "Correlation Matrix with Missing and Constant Variables",
                    "x_label": "Variables",
                    "y_label": "Variables",
                },
                rows,
                out,
            )
            self.assertTrue(res["exported"], res)
            ledger = res.get("pairwise_n_ledger") or {}
            self.assertEqual(ledger.get("total_rows"), 6)
            self.assertEqual(ledger.get("constant_columns"), ["const"])
            self.assertEqual(ledger.get("column_valid_n"), {"a": 6, "b": 6, "sparse": 2, "const": 6})

            pairs = {(p["var1"], p["var2"]): p for p in ledger.get("pairs", [])}
            # Valid pair
            ab = pairs[("a", "b")]
            self.assertEqual(ab["reason"], "ok")
            self.assertEqual(ab["pair_n"], 6)
            self.assertGreater(ab["r"], 0.99)
            # Insufficient n (n=2 < 3)
            as_p = pairs[("a", "sparse")]
            self.assertEqual(as_p["reason"], "insufficient_n")
            self.assertEqual(as_p["pair_n"], 2)
            self.assertIsNone(as_p["r"])
            # Constant variable (n=6 >= 3, but zero variance in const)
            ac_p = pairs[("a", "const")]
            self.assertEqual(ac_p["reason"], "constant_variable")
            self.assertEqual(ac_p["pair_n"], 6)
            self.assertIsNone(ac_p["r"])
            self.assertEqual(ac_p["constant_columns"], ["const"])
            # Sparse + const: n=2 < 3 -> insufficient_n takes precedence over variance
            sc_p = pairs[("sparse", "const")]
            self.assertEqual(sc_p["reason"], "insufficient_n")
            self.assertEqual(sc_p["pair_n"], 2)
            self.assertIsNone(sc_p["r"])

            svg_txt = (out / "corr_ledger.svg").read_text(encoding="utf-8")
            self.assertIn("NA(n&lt;3)", svg_txt)
            self.assertIn("const", svg_txt)
            self.assertIn("n=2", svg_txt)
            self.assertIn("n=6", svg_txt)
            self.assertTrue((res.get("layout_audit") or {}).get("passed"))

    def test_e2e_v5_init_build_verify_repro(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            (inp / "case.json").write_text(
                json.dumps({
                    "case_id": "V5-E2E-VIZ",
                    "output_contract": {
                        "status": "answered|partial|input_error",
                        "required_files": ["result.json", "figure-captions.md", "figure_data_summary.csv", "validation.json"],
                        "required_fields": ["case_id", "status", "figures", "layout_audit"],
                    },
                }),
                encoding="utf-8",
            )
            (inp / "study.csv").write_text(
                "grp,a,b,sparse,const\n"
                "TreatA,1.0,2.2,5.0,42\n"
                "TreatA,2.0,4.1,6.0,42\n"
                "TreatA,3.0,6.3,,42\n"
                "SingletonB,4.0,8.1,,42\n"
                "ZeroC,5.0,5.0,,42\n"
                "ZeroC,5.0,5.0,,42\n"
                "ZeroC,5.0,5.0,,42\n",
                encoding="utf-8",
            )

            r1 = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True,
            )
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            self.assertLessEqual(len(r1.stdout.splitlines()), 40)

            spec = {
                "case_id": "V5-E2E-VIZ",
                "status": "answered",
                "cleaning_rules": [{"rule_id": "CL1", "target": "study.csv", "action": "retain_all_7_rows"}],
                "charts": [
                    {
                        "chart_id": "f1",
                        "basename": "f1_point_ci95",
                        "chart_type": "point_summary",
                        "source_rel": "study.csv",
                        "x_col": "grp",
                        "y_col": "b",
                        "reported_n": 7,
                        "error_bar": "ci95",
                        "truncated_baseline": False,
                        "colorblind_safe_palette": True,
                        "title": "Point Summary of Response Across Normal, Singleton, and Zero-Dispersion Arms",
                        "subtitle": "Student-t 95pct CI with explicit n=1 and SD=0 ledger audit",
                        "x_label": "Experimental Arm",
                        "y_label": "Response (mV)",
                        "figure_caption": "Point summary across three experimental arms (n=7).",
                    },
                    {
                        "chart_id": "f2",
                        "basename": "f2_corr_matrix",
                        "chart_type": "heatmap_corr",
                        "source_rel": "study.csv",
                        "columns": ["a", "b", "sparse", "const"],
                        "reported_n": 7,
                        "error_bar_definition": "none",
                        "truncated_baseline": False,
                        "colorblind_safe_palette": True,
                        "title": "Pairwise Correlation Matrix with Pairwise-n Ledger",
                        "x_label": "Metric",
                        "y_label": "Metric",
                        "figure_caption": "Correlation matrix distinguishing insufficient_n from constant_variable (n=7).",
                    },
                ],
            }
            sp = work / "viz-spec.json"
            sp.write_text(json.dumps(spec, indent=2), encoding="utf-8")
            r2 = subprocess.run(
                [
                    sys.executable, "-B", str(ENGINE), "build",
                    "--spec", str(sp), "--case", str(inp / "case.json"),
                    "--input", str(inp), "--index", str(work / "material-index.json"),
                    "--work", str(work), "--output", str(out), "--strict",
                ],
                capture_output=True, text=True,
            )
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            self.assertLessEqual(len(r2.stdout.splitlines()), 40)

            val = json.loads((out / "validation.json").read_text(encoding="utf-8"))
            self.assertIs(val["passed"], True)
            self.assertTrue(val["layout_audit"]["all_passed"])
            self.assertEqual(val["layout_audit"]["total_off_canvas_ink_pixels"], 0)
            self.assertEqual(val["layout_audit"]["total_label_collisions"], 0)

            with (out / "figure_data_summary.csv").open("r", encoding="utf-8", newline="") as fh:
                fd_rows = list(csv.DictReader(fh))
            eb_rows = [json.loads(r["summary_json"]) for r in fd_rows if r["detail_kind"] == "error_bar"]
            hm_rows = [json.loads(r["summary_json"]) for r in fd_rows if r["detail_kind"] == "heatmap_corr_pair"]
            la_rows = [json.loads(r["summary_json"]) for r in fd_rows if r["detail_kind"] == "layout_audit"]
            self.assertEqual(len(eb_rows), 3)
            self.assertEqual(len(hm_rows), 6)
            self.assertEqual(len(la_rows), 2)
            self.assertTrue(any(r["reason"] == "insufficient_n" for r in hm_rows))
            self.assertTrue(any(r["reason"] == "constant_variable" for r in hm_rows))

            caps = (out / "figure-captions.md").read_text(encoding="utf-8")
            self.assertIn("n=1", caps)
            self.assertIn("zero dispersion", caps)
            self.assertIn("insufficient_n", caps)
            self.assertIn("constant_variable", caps)

            r_ver = subprocess.run(
                [sys.executable, "-B", str(out / "verify_data_viz.py"), "--output-dir", str(out), "--input-dir", str(inp)],
                capture_output=True, text=True,
            )
            self.assertEqual(r_ver.returncode, 0, r_ver.stdout + r_ver.stderr)

            r_rep = subprocess.run(
                [sys.executable, "-B", str(out / "plot_repro.py"), str(inp), str(out / "repro_check")],
                capture_output=True, text=True,
            )
            self.assertEqual(r_rep.returncode, 0, r_rep.stdout + r_rep.stderr)


if __name__ == "__main__":
    unittest.main()
