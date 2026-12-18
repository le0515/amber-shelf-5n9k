#!/usr/bin/env python3
"""v3.1 tests for statistical-analysis-interpreter: OLS Breusch-Pagan heteroscedasticity + Shapiro/JB residual normality,
statistical vs practical significance contrast, lightweight SVG diagnostic charts, shared-col CSV-vs-SQLite parity,
and verify_stats_analysis.py --output-dir/--input-dir CLI compatibility."""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import json
import math
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest

SKILL_DIR = Path(__file__).resolve().parent.parent
ENGINE = SKILL_DIR / "scripts" / "stats_engine.py"


class TestStatsV31Diagnostics(unittest.TestCase):
    def test_v31_breusch_pagan_residual_normality_practical_sig_and_svg_diag(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            # Build clearly heteroscedastic dataset: residual amplitude scales linearly with x
            rows = []
            for i in range(1, 61):
                x = float(i)
                grp = "Low" if i <= 30 else "High"
                noise = (0.35 * x) * (1.0 if i % 2 == 0 else -1.0) + (0.12 * x) * ((i % 3) - 1)
                y = 5.0 + 1.8 * x + noise
                rows.append((grp, x, round(y, 6)))
            (inp / "het.csv").write_text("grp,x,y\n" + "\n".join(f"{g},{x},{y}" for g, x, y in rows) + "\n", encoding="utf-8")
            con = sqlite3.connect(str(inp / "het.sqlite"))
            try:
                con.execute("CREATE TABLE het (id INTEGER PRIMARY KEY AUTOINCREMENT, grp TEXT, x REAL, y REAL)")
                con.executemany("INSERT INTO het (grp, x, y) VALUES (?, ?, ?)", rows)
                con.commit()
            finally:
                con.close()
            (inp / "case.json").write_text(
                json.dumps({
                    "case_id": "STAT_V31",
                    "output_contract": {
                        "required_files": ["statistical-report.md", "assumptions-and-sensitivity.csv", "result.json"],
                        "required_fields": ["case_id", "status", "csv_sqlite_parity", "inferential_tests", "effect_sizes_ci", "sensitivity_analysis", "uncertainty"],
                    },
                }),
                encoding="utf-8",
            )

            r1 = subprocess.run([sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)], capture_output=True, text=True)
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            prof = json.loads((work / "data-profile.json").read_text(encoding="utf-8"))
            self.assertTrue(prof["source_parity"])
            self.assertTrue(prof["source_parity"][0]["shared_columns_multiset_match"])
            self.assertEqual(prof["source_parity"][0]["extra_sqlite_columns"], ["id"])

            spec = {
                "case_id": "STAT_V31",
                "study_design": "observational_dataset",
                "cleaning_rules": [{"rule_id": "CR1", "target": "het.csv", "policy": "Retain all 60 observations; diagnose heteroscedasticity and residual normality.", "rationale": "Full transparency."}],
                "analyses": [
                    {"analysis_id": "AN01", "analysis_type": "ols_regression", "source_rel": "het.csv", "y_col": "y", "x_cols": ["x"], "reported_n": 60},
                    {"analysis_id": "AN02", "analysis_type": "two_group_comparison", "source_rel": "het.csv", "y_col": "y", "group_col": "grp", "group_a": "High", "group_b": "Low", "reported_n": 60},
                ],
                "interpretations": [
                    {"claim_id": "CL01", "analysis_id": "AN01", "conclusion": "y increases strongly with x in this observational sample, but Breusch-Pagan detects heteroscedasticity.", "assumptions_and_limits": "Non-constant residual variance; no causal claim."}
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
            an1 = next(x for x in snap if x["analysis_id"] == "AN01")
            bp = an1["breusch_pagan"]
            self.assertIsNotNone(bp)
            self.assertTrue(bp["heteroscedastic_alpha05"])
            self.assertLess(bp["p_value"], 0.01)
            self.assertIn("significance_vs_practical", an1)
            self.assertEqual(an1["significance_vs_practical"]["effect_magnitude"], "large")

            # Verify diagnostic SVGs, contract files, contract fields, and --output-dir CLI
            self.assertTrue((out / "diag_AN01_residuals.svg").is_file())
            self.assertTrue((out / "diag_AN02_groups.svg").is_file())
            self.assertTrue((out / "assumptions-and-sensitivity.csv").is_file())
            rep_md = (out / "statistical-report.md").read_text(encoding="utf-8")
            self.assertIn("Breusch-Pagan", rep_md)
            self.assertIn("Statistical Significance vs. Practical/Scientific Significance", rep_md)

            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            for rk in ("case_id", "status", "csv_sqlite_parity", "inferential_tests", "effect_sizes_ci", "sensitivity_analysis", "uncertainty"):
                self.assertIn(rk, res)

            rv = subprocess.run(
                [sys.executable, "-B", str(out / "verify_stats_analysis.py"), "--output-dir", str(out), "--input-dir", str(inp)],
                capture_output=True, text=True,
            )
            self.assertEqual(rv.returncode, 0, rv.stdout + rv.stderr)

            rr = subprocess.run([sys.executable, "-B", str(out / "reproduce_stats.py"), str(inp), str(out / "repro")], capture_output=True, text=True)
            self.assertEqual(rr.returncode, 0, rr.stdout + rr.stderr)

    def test_v31_homoscedastic_ols_passes_breusch_pagan(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp = root / "in"
            inp.mkdir()
            # Constant-variance alternating residuals -> Breusch-Pagan should NOT reject homoscedasticity
            rows = ["x,y"] + [f"{i},{2.0 + 3.0 * i + (1.0 if i % 2 == 0 else -1.0)}" for i in range(1, 51)]
            (inp / "hom.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
            sys.path.insert(0, str(SKILL_DIR / "scripts"))
            import stats_engine as se
            r, errs, _ = se._run_analysis({"analysis_id": "H1", "analysis_type": "ols_regression", "source_rel": "hom.csv", "y_col": "y", "x_cols": ["x"]}, inp)
            self.assertEqual(errs, [])
            # Perfectly constant squared residuals -> sst_e2 == 0 or non-significant BP
            self.assertTrue(r["breusch_pagan"] is None or not r["breusch_pagan"]["heteroscedastic_alpha05"])

    def test_v31_sqlite_skips_id_pk_xml_escaped_svg_chi2_alias_and_no_scipy(self) -> None:
        import xml.etree.ElementTree as ET
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            con = sqlite3.connect(str(inp / "only.db"))
            try:
                con.execute('CREATE TABLE exp (id INTEGER PRIMARY KEY, "组<A&B>" TEXT, "剂量_mg" REAL, "温度_C" REAL, "活性>0" REAL, "标签" TEXT)')
                for i in range(1, 49):
                    g = "A<1>" if i <= 24 else "B&2"
                    d = float((i % 12) + 1)
                    t = float(((i * 5) % 9) + 15)
                    y = 3.0 * d + 0.8 * t + (25.0 if i > 24 else 0.0) + (i % 4) * 0.3
                    tag = "High" if (i > 24 or i % 3 == 0) else "Low"
                    con.execute("INSERT INTO exp VALUES (?,?,?,?,?,?)", (i, g, d, t, y, tag))
                con.commit()
            finally:
                con.close()
            (inp / "case.json").write_text(json.dumps({"case_id": "SQLITE_ZH_02"}), encoding="utf-8")
            r1 = subprocess.run([sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)], capture_output=True, text=True)
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            sp = json.loads((work / "stats-spec.starter.json").read_text(encoding="utf-8"))
            # Verify PK `id` was excluded from starter correlation & OLS
            for a in sp["analyses"]:
                self.assertNotEqual(a.get("x_col"), "id")
                self.assertNotIn("id", a.get("x_cols") or [])
            # Verify categorical_chi2 accepts row_col/col_col alias
            sp["analyses"].append({"analysis_id": "AN_CHI", "analysis_type": "categorical_chi2", "source_rel": "only.db", "table_name": "exp", "row_col": "组<A&B>", "col_col": "标签"})
            (work / "sp.json").write_text(json.dumps(sp, ensure_ascii=False), encoding="utf-8")
            r2 = subprocess.run([sys.executable, "-B", str(ENGINE), "build", "--spec", str(work / "sp.json"), "--case", str(inp / "case.json"), "--input", str(inp), "--index", str(work / "material-index.json"), "--work", str(work), "--output", str(out), "--strict"], capture_output=True, text=True)
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            svgs = list(out.glob("diag_*.svg"))
            self.assertGreaterEqual(len(svgs), 3)
            for svg in svgs:
                ET.fromstring(svg.read_text(encoding="utf-8"))
            rep = (out / "statistical-report.md").read_text(encoding="utf-8")
            self.assertNotIn("primary p=`0.0`", rep)
            rv = subprocess.run([sys.executable, "-B", str(out / "verify_stats_analysis.py"), "--output-dir", str(out), "--input-dir", str(inp)], capture_output=True, text=True)
            self.assertEqual(rv.returncode, 0, rv.stdout + rv.stderr)

        # Verify pure stdlib no-SciPy offline execution
        code = (
            "import sys, tempfile, pathlib, json\n"
            "sys.modules['scipy'] = None; sys.modules['scipy.stats'] = None\n"
            f"sys.path.insert(0, {str(SKILL_DIR / 'scripts')!r})\n"
            "import stats_engine as se\n"
            "with tempfile.TemporaryDirectory() as td:\n"
            "    td = pathlib.Path(td); inp, wrk, out = td/'in', td/'w', td/'o'; inp.mkdir()\n"
            "    rows = ['grp,x1,x2,y'] + [f\"{'G1' if i<20 else 'G2'},{(i%10)+1},{((i*3)%7)+1},{3.0*((i%10)+1)-1.2*(((i*3)%7)+1)+(18 if i>=20 else 0)+(i%3)*0.4:.3f}\" for i in range(40)]\n"
            "    (inp/'d.csv').write_text('\\n'.join(rows)+'\\n', encoding='utf-8')\n"
            "    (inp/'case.json').write_text(json.dumps({'case_id':'NO_SCIPY_02'}), encoding='utf-8')\n"
            "    assert se.cmd_init(type('A',(),{'case':str(inp/'case.json'),'input':str(inp),'work':str(wrk),'output':str(out)})()) == 0\n"
            "    assert se.cmd_build(type('A',(),{'spec':str(wrk/'stats-spec.starter.json'),'case':str(inp/'case.json'),'input':str(inp),'index':str(wrk/'material-index.json'),'work':str(wrk),'output':str(out),'strict':True,'answer_file':None})()) == 0\n"
        )
        r_ns = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True)
        self.assertEqual(r_ns.returncode, 0, r_ns.stdout + r_ns.stderr)

    def test_v31_missing_required_file_even_with_stale_copy(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            out.mkdir()
            (inp / "d.csv").write_text("x,y\n1,2\n2,4\n3,5\n4,8\n", encoding="utf-8")
            # Pre-seed stale engine-owned diag SVG (not produced) + valid custom agent file
            (out / "diag_FAKE_scatter.svg").write_bytes(b"stale")
            (out / "agent_brief.md").write_text("Agent note\n", encoding="utf-8")
            case = {"case_id": "REQ02", "output_contract": {"required_files": ["diag_FAKE_scatter.svg", "agent_brief.md"]}}
            (inp / "case.json").write_text(json.dumps(case), encoding="utf-8")
            r1 = subprocess.run([sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)], capture_output=True, text=True)
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            r2 = subprocess.run([sys.executable, "-B", str(ENGINE), "build", "--spec", str(work / "stats-spec.starter.json"), "--case", str(inp / "case.json"), "--input", str(inp), "--index", str(work / "material-index.json"), "--work", str(work), "--output", str(out)], capture_output=True, text=True)
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            val = json.loads((out / "validation.json").read_text(encoding="utf-8"))
            self.assertTrue(any("Missing required output: diag_FAKE_scatter.svg" in w for w in val["warnings"]))
            self.assertFalse(any("agent_brief.md" in w for w in val["warnings"]))

    def test_v31_charts_match_filtered_rows_and_rank_test_uses_rank_effect_size(self) -> None:
        import xml.etree.ElementTree as ET
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Case A: deduplicate_exact + missing_tokens_by_column must filter scatter AND OLS residual SVGs
            inp_c, wk_c, out_c = root / "in_c", root / "wk_c", root / "out_c"
            inp_c.mkdir()
            (inp_c / "case.json").write_text(json.dumps({"case_id": "CHART_SYNC"}), encoding="utf-8")
            (inp_c / "data.csv").write_text("x,y\n1,2\n2,4\n3,7\n4,9\n5,10\n6,-999\n5,10\n", encoding="utf-8")
            subprocess.run([sys.executable, "-B", str(ENGINE), "init", "--case", str(inp_c / "case.json"), "--input", str(inp_c), "--work", str(wk_c), "--output", str(out_c)], check=True, capture_output=True)
            spec_c = {
                "case_id": "CHART_SYNC",
                "study_design": "observational_dataset",
                "dataset_provenance_notes": "Synthetic measurements.",
                "cleaning_rules": [{"rule_id": "C1", "policy": "Deduplicate and exclude -999."}],
                "analyses": [
                    {"analysis_id": "R", "analysis_type": "correlation", "source_rel": "data.csv", "x_col": "x", "y_col": "y", "primary_test": "pearson", "deduplicate_exact": True, "missing_tokens_by_column": {"y": ["-999"]}},
                    {"analysis_id": "M", "analysis_type": "ols_regression", "source_rel": "data.csv", "x_cols": ["x"], "y_col": "y", "deduplicate_exact": True, "missing_tokens_by_column": {"y": ["-999"]}},
                ],
                "interpretations": [
                    {"claim_id": "CL1", "analysis_id": "R", "conclusion": "Positive linear association in deduplicated paired observations."},
                    {"claim_id": "CL2", "analysis_id": "M", "conclusion": "Linear regression summarizes association on deduplicated non-missing rows."},
                ],
                "exceptions": [],
                "contract_fields": {},
            }
            (wk_c / "spec.json").write_text(json.dumps(spec_c), encoding="utf-8")
            rc = subprocess.run([sys.executable, "-B", str(ENGINE), "build", "--spec", str(wk_c / "spec.json"), "--case", str(inp_c / "case.json"), "--input", str(inp_c), "--index", str(wk_c / "material-index.json"), "--work", str(wk_c), "--output", str(out_c), "--strict"], capture_output=True, text=True)
            self.assertEqual(rc.returncode, 0, rc.stdout + rc.stderr)
            svg_r = (out_c / "diag_R_scatter.svg").read_text(encoding="utf-8")
            svg_m = (out_c / "diag_M_residuals.svg").read_text(encoding="utf-8")
            self.assertIn("n=5, Pearson r=0.988", svg_r)
            self.assertNotIn("-999", svg_r)
            self.assertIn("n=5,", svg_m)
            self.assertNotIn("-999", svg_m)
            ns = {"svg": "http://www.w3.org/2000/svg"}
            self.assertEqual(len(ET.fromstring(svg_r).findall(".//svg:circle", ns)), 5)
            self.assertEqual(len(ET.fromstring(svg_m).findall(".//svg:circle", ns)), 5)
            # Reproduce script must still pass identically!
            rr = subprocess.run([sys.executable, "-B", str(out_c / "reproduce_stats.py"), str(inp_c), str(out_c / "repro")], capture_output=True, text=True)
            self.assertEqual(rr.returncode, 0, rr.stdout + rr.stderr)

            # Case B: Mann-Whitney U with identical group means (10 vs 10) but strong rank shift (rb=-0.8)
            inp_u, wk_u, out_u = root / "in_u", root / "wk_u", root / "out_u"
            inp_u.mkdir()
            (inp_u / "case.json").write_text(json.dumps({"case_id": "RANK_EFF"}), encoding="utf-8")
            (inp_u / "scores.csv").write_text("group,score\n" + "A,0\n" * 9 + "A,100\n" + "B,10\n" * 10, encoding="utf-8")
            subprocess.run([sys.executable, "-B", str(ENGINE), "init", "--case", str(inp_u / "case.json"), "--input", str(inp_u), "--work", str(wk_u), "--output", str(out_u)], check=True, capture_output=True)
            spec_u = {
                "case_id": "RANK_EFF",
                "study_design": "observational_dataset",
                "dataset_provenance_notes": "Synthetic observations.",
                "cleaning_rules": [{"rule_id": "C1", "policy": "Retain tied observations."}],
                "analyses": [{"analysis_id": "U", "analysis_type": "two_group_comparison", "source_rel": "scores.csv", "group_col": "group", "y_col": "score", "primary_test": "mann_whitney_u"}],
                "interpretations": [{"claim_id": "CL1", "analysis_id": "U", "conclusion": "Compare the two groups using ranks."}],
                "exceptions": [],
                "contract_fields": {},
            }
            (wk_u / "spec.json").write_text(json.dumps(spec_u), encoding="utf-8")
            ru = subprocess.run([sys.executable, "-B", str(ENGINE), "build", "--spec", str(wk_u / "spec.json"), "--case", str(inp_u / "case.json"), "--input", str(inp_u), "--index", str(wk_u / "material-index.json"), "--work", str(wk_u), "--output", str(out_u), "--strict"], capture_output=True, text=True)
            self.assertEqual(ru.returncode, 0, ru.stdout + ru.stderr)
            snap_u = json.loads((out_u / "statistics.snapshot.json").read_text(encoding="utf-8"))[0]
            sv = snap_u["significance_vs_practical"]
            self.assertEqual(sv["effect_metric"], "rank_biserial_r")
            self.assertAlmostEqual(sv["effect_value"], 0.8, places=6)
            self.assertEqual(sv["effect_magnitude"], "large")
            self.assertEqual(sv["alignment"], "statistically_and_practically_meaningful")
            self.assertIn("Hedges_g", sv["guidance"])


if __name__ == "__main__":
    unittest.main()
