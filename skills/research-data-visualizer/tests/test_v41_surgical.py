#!/usr/bin/env python3
"""Targeted unit tests covering all 4 surgical v4.1.0 upgrades for research-data-visualizer."""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import csv
import json
import pathlib
import sqlite3
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
ENGINE = SCRIPTS / "viz_engine.py"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import viz_engine as ve


class TestVizV41Surgical(unittest.TestCase):
    def test_nonbar_sentinels_zero_categories_and_group_specific_captions(self):
        rows = [dict(x=i, y=y, g=0) for i, y in enumerate([0, 2, 4, -999.0])]
        rows += [dict(x=i, y=3-i, g=1) for i in range(3)]
        rows.append(dict(x=4, y=40, g=-9))
        opts = dict(x_col="x", y_col="y", group_col="g", missing_tokens_by_column={"y": ["-999"], "g": [-9]})
        with tempfile.TemporaryDirectory() as td:
            res = ve._render_chart(dict(opts, chart_type="scatter", show_trendline=True), rows, pathlib.Path(td))
            self.assertEqual(res["plotted_points"], 6, res.get("error"))
            self.assertEqual([t["pearson_r"] for t in res["trendlines"]], [1.0, -1.0])
            cap = ve._trend_caption(res["trendlines"])
            self.assertIn("0 (n=3)", cap)
            self.assertIn("1 (n=3)", cap)
            self.assertIn("r=-1.0", cap)
            res = ve._render_chart(dict(opts, chart_type="bar_with_error"), rows, pathlib.Path(td))
            self.assertEqual(res["plotted_points"], 6, res.get("error"))
            self.assertEqual(rows[3]["y"], -999.0)
            self.assertEqual(rows[-1]["g"], -9)

    def test_dense_gt36_combos_empty_cells_and_real_zero_preservation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            # 11 sites x 4 groups = 44 combinations (> 36 threshold), with genuine 0s and missing gaps
            rows = ["site,series,signal"]
            expected_empty = 0
            expected_zero = 0
            expected_valid = 0
            for i in range(1, 12):
                for g in ("W", "X", "Y", "Z"):
                    if (i + ord(g)) % 3 == 0:
                        rows.append(f"S{i:02d},{g},")
                        expected_empty += 1
                    else:
                        val = 0 if (i % 3 == 1) else (i % 3) * 2
                        if val == 0:
                            expected_zero += 1
                        expected_valid += 1
                        rows.append(f"S{i:02d},{g},{val}")
            (inp / "sites.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
            (inp / "case.json").write_text(json.dumps({"case_id": "V41-DENSE-GAPS"}), encoding="utf-8")

            r1 = subprocess.run([
                sys.executable, "-B", str(ENGINE), "init",
                "--case", str(inp / "case.json"), "--input", str(inp),
                "--work", str(work), "--output", str(out),
            ], capture_output=True, text=True)
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            self.assertLessEqual(len(r1.stdout.splitlines()), 40)

            spec = {
                "case_id": "V41-DENSE-GAPS",
                "cleaning_rules": [{"rule_id": "CL1", "target": "sites.csv", "action": "preserve_true_zero_and_track_empty_cells"}],
                "charts": [{
                    "chart_id": "fig_dense",
                    "basename": "sites_44",
                    "chart_type": "bar_with_error",
                    "source_rel": "sites.csv",
                    "x_col": "site",
                    "group_col": "series",
                    "y_col": "signal",
                    "reported_n": 44,
                    "error_bar_definition": "none",
                    "truncated_baseline": False,
                    "colorblind_safe_palette": True,
                    "title": "Dense 11x4 Site Signal Grid with Genuine Zeros and Empty Combinations",
                    "x_label": "Monitoring Site",
                    "y_label": "Signal (V)",
                    "units_note": "V",
                    "figure_caption": "Grouped bar chart across 11 sites and 4 series (44 combos).",
                }],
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

            # Verify empty_cell rows in figure_data_summary.csv and real zeros retained in plot_data
            with (out / "figure_data_summary.csv").open("r", encoding="utf-8", newline="") as fh:
                fd = list(csv.DictReader(fh))
            empty_rows = [json.loads(r["summary_json"]) for r in fd if r["detail_kind"] == "empty_cell"]
            plot_rows = [json.loads(r["summary_json"]) for r in fd if r["detail_kind"] == "plot_data"]
            self.assertEqual(len(empty_rows), expected_empty)
            self.assertTrue(all(er["n"] == 0 and er["reason"] == "no_valid_value" for er in empty_rows))
            self.assertEqual(sum(pr["n"] for pr in plot_rows), expected_valid)
            self.assertEqual(sum(1 for pr in plot_rows if pr["estimate"] == 0), expected_zero)

            # > 36 combos must omit cluttered per-bar NA labels and guide caption to figure_data_summary.csv
            aud = json.loads((out / "data-provenance-audit.json").read_text(encoding="utf-8"))
            er0 = aud["chart_audits"][0]["export_result"]
            self.assertTrue(er0.get("gap_labels_omitted"))
            caps = (out / "figure-captions.md").read_text(encoding="utf-8")
            self.assertIn("figure_data_summary.csv", caps)
            self.assertIn("detail_kind=empty_cell", caps)
            self.assertIn(f"Effective plotted n*: {expected_valid}", caps)

    def test_le36_combos_distinguish_real_zero_unobserved_and_sentinel(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = pathlib.Path(td)
            chart = {
                "chart_id": "g1",
                "basename": "small_grid",
                "chart_type": "bar_with_error",
                "x_col": "Site",
                "group_col": "Shift",
                "y_col": "Signal",
                "x_label": "Site",
                "y_label": "Signal (V)",
                "title": "Small Grid Readings",
                "error_bar_definition": "none",
                "missing_tokens_by_column": {"Signal": [-9]},
            }
            rows = [
                {"Site": "A", "Shift": "am", "Signal": 0},
                {"Site": "B", "Shift": "am", "Signal": 4},
                {"Site": "A", "Shift": "pm", "Signal": 2},
                {"Site": "B", "Shift": "pm", "Signal": "-9"},
                {"Site": "C", "Shift": "pm", "Signal": 6},
            ]
            res = ve._render_chart(chart, rows, out)
            self.assertTrue(res["exported"], res)
            self.assertEqual(res["plotted_points"], 4)
            self.assertFalse(res.get("gap_labels_omitted", False))
            self.assertEqual(
                [(d["x"], d["group"], d["reason"]) for d in res["empty_cells"]],
                [("C", "am", "unobserved"), ("B", "pm", "no_valid_value")],
            )
            self.assertEqual([d["x"] for d in res["plot_data"] if d["estimate"] == 0], ["A"])
            gap_note = ve._format_gap_caption(res)
            self.assertIn("NA denotes 2", gap_note)
            self.assertNotIn("figure_data_summary.csv", gap_note)

    def test_sqlite_numeric_group_order_equivalence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            db_p = root / "study.sqlite"
            con = sqlite3.connect(db_p)
            con.execute("CREATE TABLE trials (cls REAL, val REAL)")
            con.executemany(
                "INSERT INTO trials VALUES (?, ?)",
                [(1.0, 10.0), (1.0, 12.0), (1.0, 11.0), (2.0, 20.0), (2.0, 22.0), (2.0, 21.0)],
            )
            con.commit()
            con.close()
            _, rows, err = ve._load_table_rows(root, "study.sqlite", "trials")
            self.assertEqual(err, "")
            res = ve._render_chart({
                "chart_id": "sq1",
                "basename": "sql_order",
                "chart_type": "bar_with_error",
                "x_col": "cls",
                "y_col": "val",
                "group_order": ["2", "1"],
                "error_bar_definition": "sd",
                "title": "SQLite Numeric Group Order",
                "x_label": "Class",
                "y_label": "Value",
            }, rows, root)
            self.assertTrue(res["exported"], res)
            self.assertEqual([d["group"] for d in res["plot_data"]], ["2.0", "1.0"])

    def test_contract_resilience_validation_passed_soft_warn_and_file_map(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            (inp / "case.json").write_text(json.dumps({
                "case_id": "V41-VIZ-CONTRACT",
                "output_contract": {
                    "status": "answered|partial|input_error",
                    "required_files": [
                        "fig_main.png",
                        "figures/",
                        "accessibility_audit.json",
                        "figure-captions.md",
                        "result.json",
                    ],
                    "required_fields": [
                        "case_id",
                        "status",
                        "design_notes",
                        "extra_meta",
                        "figures",
                    ],
                },
            }), encoding="utf-8")
            (inp / "measurements.csv").write_text(
                "grp,x,y\n"
                "A,1,2.1\nA,2,3.9\nA,3,6.2\nA,4,7.8\n"
                "B,1,4.0\nB,2,6.5\nB,3,9.1\nB,4,11.4\n",
                encoding="utf-8",
            )
            r1 = subprocess.run([
                sys.executable, "-B", str(ENGINE), "init",
                "--case", str(inp / "case.json"), "--input", str(inp),
                "--work", str(work), "--output", str(out),
            ], capture_output=True, text=True)
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)

            spec = {
                "case_id": "V41-VIZ-CONTRACT",
                "status": "answered",
                # Deliberately trigger soft overclaim WARN and omit reported_n -> must stay answered & passed=True
                "executive_summary": "Approved by Lin for visual review.",
                "charts": [{
                    "chart_id": "Fig1",
                    "basename": "chart_main",
                    "chart_type": "scatter",
                    "source_rel": "measurements.csv",
                    "title": "Measured Signal Across Dose",
                    "x_col": "x",
                    "y_col": "y",
                    "group_col": "grp",
                    "x_label": "Dose (mg)",
                    "y_label": "Signal (V)",
                    "show_trendline": True,
                    "figure_caption": "Scatter plot across two groups (n=8).",
                }],
                "contract_fields": {"design_notes": "Okabe-Ito palette with distinct markers and OLS."},
                "result_extra": {"extra_meta": "v4.1 lightweight core"},
                "file_map": {"fig_main.png": "chart_main.png"},
            }
            sp = work / "viz-spec.json"
            sp.write_text(json.dumps(spec, indent=2), encoding="utf-8")

            r2 = subprocess.run([
                sys.executable, "-B", str(ENGINE), "build",
                "--spec", str(sp), "--case", str(inp / "case.json"),
                "--input", str(inp), "--index", str(work / "material-index.json"),
                "--work", str(work), "--output", str(out),
            ], capture_output=True, text=True)
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            self.assertLessEqual(len(r2.stdout.splitlines()), 40)

            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            val = json.loads((out / "validation.json").read_text(encoding="utf-8"))
            self.assertEqual(res["case_id"], "V41-VIZ-CONTRACT")
            self.assertEqual(res["status"], "answered")
            self.assertEqual(res["design_notes"], "Okabe-Ito palette with distinct markers and OLS.")
            self.assertEqual(res["extra_meta"], "v4.1 lightweight core")
            self.assertTrue((out / "fig_main.png").is_file())
            self.assertTrue((out / "figures" / "chart_main.png").is_file())
            self.assertTrue((out / "accessibility_audit.json").is_file())
            self.assertIs(val["passed"], True)
            self.assertEqual(val["status"], "WARN")
            self.assertTrue(len(val["warnings"]) >= 1)

            r3 = subprocess.run([
                sys.executable, "-B", str(out / "verify_data_viz.py"),
                "--output-dir", str(out), "--input-dir", str(inp),
                "--report", str(work / "viz-verify.json"),
            ], capture_output=True, text=True)
            self.assertEqual(r3.returncode, 0, r3.stdout + r3.stderr)
            self.assertLessEqual(len(r3.stdout.splitlines()), 40)
            vrep = json.loads((work / "viz-verify.json").read_text(encoding="utf-8"))
            self.assertTrue(vrep["passed"])


if __name__ == "__main__":
    unittest.main()
