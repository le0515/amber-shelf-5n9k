#!/usr/bin/env python3
"""v5.0.0 upgrade tests for multistep-scientific-data-analysis:
1. Non-blocking warning discipline + contract wins (contract success enum,
   validation.json['passed']=True & ['valid']=True, required_fields/required_files/file_map/contract_fields/result_extra).
2. Order-independent full (group, metric) report binding + per-field true denominator provenance
   (source_table, filter_stage, exact n, eligible_rows, missing_in_field, unit).
3. Non-zero rounding guard (small non-zero values never printed as 0.00 in reports or charts)
   + duplicate/colliding group label disambiguation across tables and charts.
4. Step-level exclusion ledger (first_exclusion_step vs all_triggered_exclusion_steps overlapping causes,
   stage counts raw_n -> stage_k -> included_n, and deterministic replay check).
"""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import csv
import json
import pathlib
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
ENGINE = SCRIPTS / "pipeline_engine.py"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import pipeline_engine as pe


class TestPipelineV5Upgrades(unittest.TestCase):
    def test_v5_nonblocking_status_contract_file_map_and_result_extra(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            (inp / "case.json").write_text(
                json.dumps({
                    "case_id": "V5-PIPE-CONTRACT",
                    "output_contract": {
                        "status": "answered|partial|input_error",
                        "required_files": [
                            "report.md",
                            "cleaned_table.csv",
                            "custom_stats.csv",
                            "result.json",
                        ],
                        "required_fields": [
                            "case_id",
                            "status",
                            "executive_brief",
                            "pipeline_steps",
                            "metrics_reconciled",
                            "extra_tag",
                        ],
                    },
                }),
                encoding="utf-8",
            )
            (inp / "main.csv").write_text(
                "id,group,dose,response,flat_col\n"
                "1,A,1,10.2,7\n2,A,2,11.8,7\n3,A,3,13.5,7\n4,A,4,15.1,7\n5,A,5,16.9,7\n"
                "6,B,1,20.4,7\n7,B,2,23.1,7\n8,B,3,26.0,7\n9,B,4,28.8,7\n10,B,5,31.2,7\n",
                encoding="utf-8",
            )
            r1 = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True,
            )
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            self.assertLessEqual(len(r1.stdout.splitlines()), 40)

            spec = {
                "case_id": "V5-PIPE-CONTRACT",
                "primary_source": {"type": "file", "file": "main.csv"},
                "units": {"response": "mg/L"},
                "cleaning_steps": [{"op": "flag_outliers_iqr", "columns": ["response"], "k": 1.5}],
                "analyses": [
                    {"id": "D", "type": "describe", "columns": ["dose", "response"]},
                    {"id": "G", "type": "group_compare", "group_col": "group", "value_col": "response"},
                    {"id": "C_FLAT", "type": "correlation", "x_col": "flat_col", "y_col": "response"},
                    {"id": "OPT_MISS", "type": "group_compare", "group_col": "group", "value_col": "optional_missing"},
                ],
                "contract_fields": {"executive_brief": "Completed 5-stage analysis cleanly."},
                "result_extra": {"extra_tag": "v5.0.0-core"},
                "file_map": {"custom_stats.csv": "stats-summary.csv"},
            }
            sp = work / "pipeline-spec.json"
            sp.write_text(json.dumps(spec, indent=2), encoding="utf-8")

            r2 = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "run", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True,
            )
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            self.assertLessEqual(len(r2.stdout.splitlines()), 40)

            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            val = json.loads((out / "validation.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "answered")
            self.assertEqual(res["executive_brief"], "Completed 5-stage analysis cleanly.")
            self.assertEqual(res["extra_tag"], "v5.0.0-core")
            self.assertEqual(len(res["pipeline_steps"]), 5)
            self.assertTrue(res["metrics_reconciled"])
            self.assertTrue((out / "report.md").is_file())
            self.assertTrue((out / "cleaned_table.csv").is_file())
            self.assertTrue((out / "custom_stats.csv").is_file())
            self.assertIs(val["passed"], True)
            self.assertIs(val["valid"], True)
            self.assertGreaterEqual(len(val["warnings"]), 2)

            # Standalone verify_delivery.py must pass
            r_ver = subprocess.run(
                [sys.executable, "-B", str(out / "verify_delivery.py"), "--output-dir", str(out), "--input-dir", str(inp), "--report", str(work / "ver.json")],
                capture_output=True, text=True,
            )
            self.assertEqual(r_ver.returncode, 0, r_ver.stdout + r_ver.stderr)
            self.assertEqual(json.loads((work / "ver.json").read_text(encoding="utf-8"))["status"], "PASS")

            # Contract with completed|partial|input_error enum maps cleanly to "completed"
            work2, out2 = root / "work2", root / "out2"
            work2.mkdir()
            case2 = root / "case_completed.json"
            case2.write_text(
                json.dumps({
                    "case_id": "V5-COMPLETED-ENUM",
                    "output_contract": {"status": "completed|partial|input_error"},
                }),
                encoding="utf-8",
            )
            spec2 = dict(spec, case_id="V5-COMPLETED-ENUM")
            sp2 = work2 / "spec2.json"
            sp2.write_text(json.dumps(spec2, indent=2), encoding="utf-8")
            r3 = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "run", "--spec", str(sp2), "--case", str(case2), "--input", str(inp), "--work", str(work2), "--output", str(out2)],
                capture_output=True, text=True,
            )
            self.assertEqual(r3.returncode, 0, r3.stdout + r3.stderr)
            res2 = json.loads((out2 / "result.json").read_text(encoding="utf-8"))
            val2 = json.loads((out2 / "validation.json").read_text(encoding="utf-8"))
            self.assertEqual(res2["status"], "completed")
            self.assertIs(val2["passed"], True)

    def test_v5_full_group_metric_binding_and_per_field_denominator_provenance(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            (inp / "case.json").write_text(json.dumps({"case_id": "V5-PROV-BIND"}), encoding="utf-8")
            (inp / "cohort.csv").write_text(
                "id,site,arm,response,biomarker\n"
                "1,North,Ctrl,10.0,100.0\n"
                "2,North,Ctrl,12.0,110.0\n"
                "3,North,Ctrl,14.0,\n"
                "4,North,Ctrl,,130.0\n"
                "5,North,Ctrl,500.0,120.0\n"
                "6,South,Treat,20.0,200.0\n"
                "7,South,Treat,22.0,210.0\n"
                "8,South,Treat,24.0,220.0\n"
                "9,South,Treat,26.0,230.0\n"
                "10,South,Treat,28.0,240.0\n",
                encoding="utf-8",
            )
            work.mkdir(parents=True, exist_ok=True)
            tpl = work / "tpl.md"
            tpl.write_text(
                "Inline A={{D_ALL[site=North,arm=Ctrl].response.mean:.2f}} ({{D_ALL[arm=Ctrl,site=North].response.unit}}, n={{D_ALL[arm=Ctrl,site=North].response.n}}/{{D_ALL[site=North,arm=Ctrl].response.eligible_rows}}).\n"
                "Inline B={{D_ALL[arm=Ctrl,site=North].biomarker.mean:.2f}} ({{D_ALL[site=North,arm=Ctrl].biomarker.unit}}, n={{D_ALL[site=North,arm=Ctrl].biomarker.n}}).\n"
                "Declarative no-outlier={{ctrl_no_out_mean}} {{ctrl_no_out_unit}} (n={{ctrl_no_out_n}}, stage={{ctrl_no_out_stage}}).\n",
                encoding="utf-8",
            )
            spec = {
                "case_id": "V5-PROV-BIND",
                "primary_source": {"type": "file", "file": "cohort.csv"},
                "units": {"response": "mg/L", "biomarker": "ng/mL"},
                "cleaning_steps": [{"op": "flag_outliers_iqr", "columns": ["response"], "k": 1.5, "flag_col": "_is_outlier"}],
                "analyses": [
                    {"id": "D_ALL", "type": "describe", "columns": ["response", "biomarker"], "group_by": ["site", "arm"]},
                    {"id": "D_CLEAN", "type": "describe", "columns": ["response", "biomarker"], "group_by": ["site", "arm"], "exclude_flagged_outliers": True},
                ],
                "report_bindings": {
                    "ctrl_no_out_mean": {"analysis_id": "D_CLEAN", "group": {"arm": "Ctrl", "site": "North"}, "field": "response", "metric": "mean", "part": "value", "places": 2},
                    "ctrl_no_out_n": {"analysis_id": "D_CLEAN", "group": {"site": "North", "arm": "Ctrl"}, "field": "response", "metric": "mean", "part": "n"},
                    "ctrl_no_out_unit": {"analysis_id": "D_CLEAN", "group": {"arm": "Ctrl", "site": "North"}, "field": "response", "metric": "mean", "part": "unit"},
                    "ctrl_no_out_stage": {"analysis_id": "D_CLEAN", "group": {"site": "North", "arm": "Ctrl"}, "field": "response", "metric": "mean", "part": "filter_stage"},
                },
            }
            sp = work / "spec.json"
            sp.write_text(json.dumps(spec, indent=2), encoding="utf-8")
            r = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "run", "--spec", str(sp), "--report-template", str(tpl), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True,
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

            report_txt = (out / "analysis-report.md").read_text(encoding="utf-8")
            self.assertNotIn("{{", report_txt)
            self.assertIn("Inline A=134.00 (mg/L, n=4/5).", report_txt)
            self.assertIn("Inline B=115.00 (ng/mL, n=4).", report_txt)
            self.assertIn("Declarative no-outlier=12.00 mg/L (n=3, stage=post_cleaning_exclude_outliers(_is_outlier)).", report_txt)

            with (out / "claim-provenance.csv").open("r", encoding="utf-8", newline="") as fh:
                claims = list(csv.DictReader(fh))
            self.assertEqual(len(claims), 11)
            for c in claims:
                self.assertEqual(c["status"], "bound")
                self.assertEqual(c["source_table"], "cohort.csv")
                s_i, e_i = int(c["start_char"]), int(c["end_char"])
                self.assertEqual(report_txt[s_i:e_i], c["rendered_value"], c)
            by_ph = {c["placeholder"]: c for c in claims}
            self.assertEqual(by_ph["ctrl_no_out_mean"]["filter_stage"], "post_cleaning_exclude_outliers(_is_outlier)")
            self.assertEqual(by_ph["ctrl_no_out_mean"]["n"], "3")
            self.assertEqual(by_ph["ctrl_no_out_mean"]["unit"], "mg/L")
            self.assertEqual(by_ph["D_ALL[site=North,arm=Ctrl].response.mean:.2f"]["n"], "4")
            self.assertEqual(by_ph["D_ALL[site=North,arm=Ctrl].response.mean:.2f"]["eligible_rows"], "5")
            self.assertEqual(by_ph["D_ALL[arm=Ctrl,site=North].biomarker.mean:.2f"]["unit"], "ng/mL")

    def test_v5_nonzero_rounding_guard_and_duplicate_group_disambiguation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            (inp / "case.json").write_text(json.dumps({"case_id": "V5-ROUND-DISAMBIG"}), encoding="utf-8")
            (inp / "micro.csv").write_text(
                "grp,tiny,x,y\n"
                "A-1,0.00038,1,2.0001\n"
                "A-1,0.00040,2,2.0002\n"
                "A-1,0.00042,3,2.0000\n"
                "A 1,0.00004,4,2.0001\n"
                "A 1,0.00005,5,2.0003\n"
                "A 1,0.00006,6,2.0002\n"
                "Catalyst_Treatment_Alpha_1,0.00020,7,2.0004\n"
                "Catalyst_Treatment_Alpha_1,0.00022,8,2.0005\n"
                "Catalyst_Treatment_Alpha_1,0.00024,9,2.0006\n"
                "Catalyst_Treatment_Alpha_2,0.00080,10,2.0007\n"
                "Catalyst_Treatment_Alpha_2,0.00082,11,2.0008\n"
                "Catalyst_Treatment_Alpha_2,0.00084,12,2.0009\n",
                encoding="utf-8",
            )
            work.mkdir(parents=True, exist_ok=True)
            tpl = work / "tpl.md"
            tpl.write_text(
                "A-1 mean={{G1[A-1].mean:.2f}}; A 1 mean={{G1[A 1].mean:.2f}}; overall={{D1.tiny.mean:.2f}}.\n",
                encoding="utf-8",
            )
            spec = {
                "case_id": "V5-ROUND-DISAMBIG",
                "primary_source": {"type": "file", "file": "micro.csv"},
                "units": {"tiny": "mM"},
                "analyses": [
                    {"id": "D1", "type": "describe", "columns": ["tiny"]},
                    {"id": "G1", "type": "group_compare", "group_col": "grp", "value_col": "tiny"},
                ],
            }
            sp = work / "spec.json"
            sp.write_text(json.dumps(spec, indent=2), encoding="utf-8")
            r = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "run", "--spec", str(sp), "--report-template", str(tpl), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True,
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

            self.assertEqual(pe._format_num_safe(0.0004, ".2f"), "0.0004")
            self.assertEqual(pe._format_num_safe(4e-5, ".2f"), "4e-05")
            self.assertEqual(pe._format_num_safe(0.0, ".2f"), "0.00")

            rep = (out / "analysis-report.md").read_text(encoding="utf-8")
            self.assertIn("A-1 mean=0.0004", rep)
            self.assertIn("A 1 mean=5e-05", rep)
            self.assertNotIn("A-1 mean=0.00;", rep)
            self.assertNotIn("A 1 mean=0.00;", rep)

            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            g1 = [a for a in res["result"]["analyses"] if a["id"] == "G1"][0]
            glm = g1["group_label_map"]
            self.assertEqual(len({v["metric_slug"] for v in glm.values()}), 4)
            self.assertEqual(len({v["display_label"] for v in glm.values()}), 4)
            self.assertTrue(glm["A-1"]["slug_disambiguated"])
            self.assertTrue(glm["A 1"]["slug_disambiguated"])
            self.assertTrue(glm["Catalyst_Treatment_Alpha_1"]["display_disambiguated"])
            self.assertTrue(glm["Catalyst_Treatment_Alpha_2"]["display_disambiguated"])

            svg_root = ET.fromstring((out / "chart_G1.svg").read_text(encoding="utf-8"))
            rects = [el for el in svg_root.iter() if el.tag.endswith("rect") and el.get("data-group")]
            self.assertEqual(len(rects), 4)
            self.assertEqual(len({el.get("data-display-label") for el in rects}), 4)
            for el in rects:
                self.assertNotEqual(el.get("data-mean-display"), "0.00")

    def test_v5_step_level_exclusion_ledger_overlapping_causes_and_replay(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            (inp / "case.json").write_text(json.dumps({"case_id": "V5-EXCLUSION-LEDGER"}), encoding="utf-8")
            (inp / "lookup.csv").write_text(
                "id,region\n"
                "1,East\n2,East\n3,East\n4,West\n5,West\n6,West\n7,West\n8,East\n",
                encoding="utf-8",
            )
            (inp / "raw.csv").write_text(
                "id,arm,val\n"
                "1,A,25\n"
                "2,A,\n"
                "3,BAD,5\n"
                "4,BAD,40\n"
                "5,A,55\n"
                "6,B,60\n"
                "7,B,70\n"
                "8,B,80\n"
                "9,A,\n"
                "10,BAD,200\n",
                encoding="utf-8",
            )
            spec = {
                "case_id": "V5-EXCLUSION-LEDGER",
                "primary_source": {"type": "file", "file": "raw.csv"},
                "cleaning_steps": [
                    {"op": "left_join", "file": "lookup.csv", "on": ["id"], "columns": ["region"], "drop_unmatched": True},
                    {"op": "drop_missing", "columns": ["val"]},
                    {"op": "filter_range", "column": "val", "min": 10, "max": 100},
                    {"op": "filter_category", "column": "arm", "exclude": ["BAD"]},
                ],
                "analyses": [
                    {"id": "G1", "type": "group_compare", "group_col": "arm", "value_col": "val"},
                ],
            }
            work.mkdir(parents=True, exist_ok=True)
            sp = work / "spec.json"
            sp.write_text(json.dumps(spec, indent=2), encoding="utf-8")
            r = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "run", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True,
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            val = json.loads((out / "validation.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "answered")
            self.assertIs(val["passed"], True)
            self.assertIs(val["valid"], True)

            ex_sum = res["result"]["exclusion_summary"]
            self.assertEqual(ex_sum["raw_n"], 10)
            self.assertEqual(ex_sum["included_n"], 5)
            self.assertEqual(ex_sum["excluded_n"], 5)
            self.assertEqual(ex_sum["stage_trajectory"], "10 -> 8 -> 7 -> 6 -> 5")
            self.assertTrue(ex_sum["replay_check"]["deterministic_replay_match"])
            self.assertGreaterEqual(ex_sum["multi_cause_excluded_rows"], 3)
            self.assertGreaterEqual(ex_sum["overlapping_trigger_count"], 4)

            with (out / "exclusion-ledger.csv").open("r", encoding="utf-8", newline="") as fh:
                ex_rows = {int(row["source_row"]): row for row in csv.DictReader(fh)}
            self.assertEqual(len(ex_rows), 10)
            self.assertEqual(ex_rows[9]["outcome"], "excluded")
            self.assertEqual(ex_rows[9]["first_exclusion_step"], "1")
            self.assertEqual(ex_rows[9]["all_triggered_exclusion_steps"], "1|2|3")
            self.assertEqual(ex_rows[9]["overlap_count"], "2")
            self.assertEqual(ex_rows[10]["first_exclusion_step"], "1")
            self.assertEqual(ex_rows[10]["all_triggered_exclusion_steps"], "1|3|4")
            self.assertEqual(ex_rows[3]["first_exclusion_step"], "3")
            self.assertEqual(ex_rows[3]["all_triggered_exclusion_steps"], "3|4")
            self.assertEqual(ex_rows[4]["first_exclusion_step"], "4")
            self.assertEqual(ex_rows[4]["all_triggered_exclusion_steps"], "4")
            self.assertEqual(ex_rows[4]["overlap_count"], "0")
            for rid in (1, 5, 6, 7, 8):
                self.assertEqual(ex_rows[rid]["outcome"], "included")
                self.assertEqual(ex_rows[rid]["first_exclusion_step"], "")
                self.assertEqual(ex_rows[rid]["all_triggered_exclusion_steps"], "")

            with (out / "stage-attrition.csv").open("r", encoding="utf-8", newline="") as fh:
                st_rows = {int(row["stage"]): row for row in csv.DictReader(fh)}
            self.assertEqual(st_rows[1]["newly_excluded"], "2")
            self.assertEqual(st_rows[2]["fail_any"], "2")
            self.assertEqual(st_rows[2]["newly_excluded"], "1")
            self.assertEqual(st_rows[2]["also_failed_earlier"], "1")
            self.assertEqual(st_rows[4]["fail_any"], "3")
            self.assertEqual(st_rows[4]["newly_excluded"], "1")
            self.assertEqual(st_rows[4]["also_failed_earlier"], "2")

            # Deterministic replay via reproduce_pipeline.py AND verify_delivery.py
            r_rep = subprocess.run(
                [
                    sys.executable, "-B", str(out / "reproduce_pipeline.py"),
                    "--engine", str(ENGINE), "--input", str(inp), "--case", str(inp / "case.json"),
                    "--work", str(root / "repro_wk"), "--output", str(root / "repro_out"),
                ],
                capture_output=True, text=True,
            )
            self.assertEqual(r_rep.returncode, 0, r_rep.stdout + r_rep.stderr)
            r_ver = subprocess.run(
                [sys.executable, "-B", str(out / "verify_delivery.py"), "--output-dir", str(out), "--input-dir", str(inp)],
                capture_output=True, text=True,
            )
            self.assertEqual(r_ver.returncode, 0, r_ver.stdout + r_ver.stderr)


if __name__ == "__main__":
    unittest.main()
