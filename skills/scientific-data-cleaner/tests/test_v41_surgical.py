#!/usr/bin/env python3
"""Targeted unit tests covering all 4 surgical v4.1.0 upgrades for scientific-data-cleaner."""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import csv
from decimal import Decimal
import json
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
ENGINE = SCRIPTS / "clean_engine.py"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import clean_engine as ce


class TestCleanerV41Surgical(unittest.TestCase):
    def test_incomplete_keys_and_non_scalar_measurements(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            (root / "data.csv").write_text(
                "batch,id,v,u\nA,NA,1.2-1.4,mW\nA,NA,-2 ± 0.1,mW\nA,001,1e-3,mW\n"
                "A,001,7,mW\nA,002,-9.99e2,mW\nA,003,-4.0–-2.5 mW,mW\n", encoding="utf8")
            audit = []
            stats = ce._execute_table_cleaning(root, root, {
                "table_rel": "data.csv", "output_name": "out.csv",
                "primary_key_columns": ["batch", "id"], "column_rename_map": {"id": "sample"},
                "dedup_policy": {"enabled": True, "keep": "first"},
                "column_rules": [{"column": "id", "sentinel_values": ["NA"]},
                    {"column": "v", "unit_column": "u", "target_unit": "W",
                     "unit_conversions": {"mW": "0.001"}, "sentinel_values": ["-999"]}]
            }, audit)
            with (root / "out.csv").open(encoding="utf8", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual((stats["dedup_removed"], len(rows)), (1, 5))
            self.assertEqual([r["v"] for r in rows], ["1.2-1.4", "-2 ± 0.1", "0.000001", "", "-4.0–-2.5 mW"])
            self.assertEqual([r["u"] for r in rows], ["mW", "mW", "W", "mW", "mW"])
            self.assertEqual([rows[i]["v_qc_flag"] for i in (0, 1, 4)],
                             ["INTERVAL_PRESERVED", "UNCERTAINTY_PRESERVED", "INTERVAL_PRESERVED"])
            self.assertEqual(rows[3]["v_status"], "invalid_sentinel")
            self.assertEqual(sum(a["fault_type"] == "incomplete_primary_key" for a in audit), 2)

    def test_separate_unit_column_case_sensitive_si_decimal_and_sync(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            out = root / "cleaned"
            out.mkdir()
            (root / "power.csv").write_text(
                "id,power,unit\n"
                "001,12.5,mW\n"
                "002,2,MW\n"
                "003,0,mW\n"
                "004,3 W,watt\n"
                "005,ND,watt\n"
                "006,<LOD,mW\n"
                "007,5 mW,MW\n",
                encoding="utf-8",
            )
            audit: list[dict] = []
            trule = {
                "table_rel": "power.csv",
                "output_name": "power_cleaned.csv",
                "primary_key_columns": ["id"],
                "column_rules": [
                    {"column": "id", "role": "identifier_or_text"},
                    {
                        "column": "power",
                        "role": "numeric_metric",
                        "unit_column": "unit",
                        "target_unit": "W",
                        "unit_aliases": {"watt": "W", "mW": "MW"},
                        "unit_conversions": {"W": 1, "mW": "0.001", "MW": 1000000},
                    },
                ],
            }
            ce._execute_table_cleaning(root, out, trule, audit)
            with (out / "power_cleaned.csv").open("r", encoding="utf-8", newline="") as fh:
                rows = list(csv.DictReader(fh))
            # Leading zeros preserved, exact Decimal SI conversion mW != MW, unit synced
            self.assertEqual([r["id"] for r in rows], ["001", "002", "003", "004", "005", "006", "007"])
            self.assertEqual(Decimal(rows[0]["power"]), Decimal("0.0125"))
            self.assertEqual(rows[0]["unit"], "W")
            self.assertEqual(Decimal(rows[1]["power"]), Decimal("2000000"))
            self.assertEqual(rows[1]["unit"], "W")
            self.assertEqual(rows[2]["power"], "0")
            self.assertEqual(rows[2]["unit"], "W")
            self.assertEqual((rows[3]["power"], rows[3]["unit"]), ("3", "W"))
            # Censored rows: same-scale alias normalizes (watt -> W), non-identity scale stays (mW)
            self.assertEqual((rows[4]["power"], rows[4]["power_status"], rows[4]["unit"]), ("", "not_detected", "W"))
            self.assertEqual((rows[5]["power"], rows[5]["power_status"], rows[5]["unit"]), ("", "below_LOD", "mW"))
            # Conflicting inline vs paired unit flagged & preserved
            self.assertIn("UNIT_CONFLICT", rows[6]["power_qc_flag"])
            self.assertEqual(rows[6]["power"], "5 mW")

    def test_affine_temperature_and_m_vs_M_case_sensitivity(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            out = root / "cleaned"
            out.mkdir()
            (root / "chem.csv").write_text(
                "id,temp,t_unit,conc,c_unit\n"
                "01,0,°C,5,m\n"
                "02,ND,°C,2,M\n"
                "03,-999.00,°C,0.1,M\n",
                encoding="utf-8",
            )
            audit: list[dict] = []
            trule = {
                "table_rel": "chem.csv",
                "output_name": "chem_cleaned.csv",
                "primary_key_columns": ["id"],
                "column_rules": [
                    {
                        "column": "temp",
                        "role": "numeric_metric",
                        "unit_column": "t_unit",
                        "target_unit": "K",
                        "unit_conversions": {"°C": {"factor": 1, "offset": "273.15"}},
                        "sentinel_values": ["-999"],
                    },
                    {
                        "column": "conc",
                        "role": "numeric_metric",
                        "unit_column": "c_unit",
                        "target_unit": "M",
                        "unit_conversions": {"m": "0.001", "M": 1},
                    },
                ],
            }
            ce._execute_table_cleaning(root, out, trule, audit)
            with (out / "chem_cleaned.csv").open("r", encoding="utf-8", newline="") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual((rows[0]["temp"], rows[0]["t_unit"]), ("273.15", "K"))
            self.assertEqual((rows[1]["temp"], rows[1]["temp_status"], rows[1]["t_unit"]), ("", "not_detected", "°C"))
            self.assertEqual((rows[2]["temp"], rows[2]["temp_status"]), ("", "invalid_sentinel"))
            self.assertEqual((rows[0]["conc"], rows[0]["c_unit"]), ("0.005", "M"))
            self.assertEqual((rows[1]["conc"], rows[1]["c_unit"]), ("2", "M"))

    def test_superscript_sci_notation_unit_power_safety_and_5state(self) -> None:
        for token, expected in [("−1.200 × 10⁻³", "-0.0012"), ("5×10⁰", "5"), ("2.4×10⁺²", "240"), ("1.2x10^-3", "0.0012")]:
            info = ce._classify_cell(token)
            self.assertEqual(info["decimal"], Decimal(expected), token)
            self.assertIn("sci_notation_x10_normalized", info["faults"])

        area = ce._classify_cell("4.10 × 10⁻² m²")
        self.assertEqual((area["decimal"], area["unit"]), (Decimal("0.041"), "m²"))
        flux = ce._classify_cell("4 cm⁻²")
        self.assertEqual((flux["decimal"], flux["unit"]), (Decimal("4"), "cm⁻²"))

        # Incomplete/malformed expressions must not be guessed
        for bad in ("3×10⁻", "10⁻²", "1×10⁺⁻²", "1×10²3", "1×10⁻³ ± 4", "1×10⁹⁹⁹⁹⁹", "1×10−2"):
            self.assertIsNone(ce._classify_cell(bad)["decimal"], bad)

        # Sentinel precedence over sci notation
        self.assertEqual(ce._classify_cell("2×10⁻³", sentinels={"2×10⁻³"})["kind"], "invalid_sentinel")

        # 5-state separation + extreme small decimal not collapsed to true_zero
        self.assertEqual(ce._classify_cell("0")["kind"], "true_zero")
        self.assertEqual(ce._classify_cell("")["kind"], "blank_missing")
        self.assertEqual(ce._classify_cell("ND")["kind"], "not_detected")
        self.assertEqual(ce._classify_cell("<LOD")["kind"], "below_LOD")
        self.assertEqual(ce._classify_cell("BDL")["kind"], "below_LOD")
        self.assertEqual(ce._classify_cell("-999")["kind"], "invalid_sentinel")
        tiny = ce._classify_cell("1e-400")
        self.assertEqual(tiny["kind"], "numeric")
        self.assertEqual(tiny["decimal"], Decimal("1e-400"))

        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            out = root / "clean"
            out.mkdir()
            (root / "sci.csv").write_text("id,val\n001,1.20×10⁻³ mW\n002,0×10⁻² W\n003,ND\n", encoding="utf-8")
            audit: list[dict] = []
            ce._execute_table_cleaning(root, out, {
                "table_rel": "sci.csv",
                "output_name": "sci_cleaned.csv",
                "primary_key_columns": ["id"],
                "column_rules": [{"column": "val", "role": "numeric_metric", "target_unit": "W", "unit_conversions": {"mW": "0.001", "W": 1}}],
            }, audit)
            with (out / "sci_cleaned.csv").open("r", encoding="utf-8", newline="") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(Decimal(rows[0]["val"]), Decimal("0.0000012"))
            self.assertEqual(rows[1]["val"], "0")
            self.assertEqual((rows[2]["val"], rows[2]["val_status"]), ("", "not_detected"))

    def test_utf16_zero_width_leading_zeros_and_slash_dates(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            out = root / "clean"
            out.mkdir()
            csv_txt = (
                "batch,id,obs_date,val\r\n"
                "B1,000,2025/3/5,10\r\n"
                "B1,007,15/03/2025,2\u200b0\r\n"
                "B1,008,03/04/2025,0\r\n"
                "B1,,2025-03-06,5\r\n"
                "B1,,2025-03-07,6\r\n"
            )
            (root / "u16.csv").write_bytes(csv_txt.encode("utf-16"))
            audit: list[dict] = []
            rep = ce._execute_table_cleaning(root, out, {
                "table_rel": "u16.csv",
                "output_name": "u16_cleaned.csv",
                "primary_key_columns": ["batch", "id"],
                "dedup_policy": {"enabled": True, "normalize_key": False, "keep": "first"},
                "column_rules": [
                    {"column": "id", "role": "identifier_or_text"},
                    {"column": "obs_date", "role": "date"},
                    {"column": "val", "role": "numeric_metric"},
                ],
            }, audit)
            self.assertIn("utf16_bom_present", rep["file_faults_repaired"])
            self.assertEqual(rep["dedup_removed"], 0)
            with (out / "u16_cleaned.csv").open("r", encoding="utf-8", newline="") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual([r["id"] for r in rows], ["000", "007", "008", "", ""])
            self.assertEqual(rows[0]["obs_date"], "2025-03-05")
            self.assertEqual(rows[1]["obs_date"], "2025-03-15")
            self.assertEqual(rows[1]["val"], "20")
            self.assertEqual(rows[2]["obs_date"], "03/04/2025")
            self.assertIn("AMBIGUOUS_DATE", rows[2]["obs_date_qc_flag"])

    def test_contract_resilience_file_map_aliases_and_non_fatal_soft_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            (inp / "case.json").write_text(json.dumps({
                "case_id": "V41-CONTRACT-01",
                "output_contract": {
                    "status": "answered|partial|input_error",
                    "required_files": [
                        "cleaned_table.csv",
                        "cleaned.csv",
                        "custom_clean.csv",
                        "cleaning-audit-log.json",
                        "result.json",
                    ],
                    "required_fields": [
                        "case_id",
                        "status",
                        "custom_summary",
                        "extra_note",
                        "faults_detected",
                    ],
                },
            }), encoding="utf-8")
            (inp / "samples.csv").write_text(
                "sample_id,obs_date,conc,unit\n"
                "001,2025-03-10,500,ug/L\n"
                "002,03/04/2025,0.0,furlong\n"
                "003,2025-03-12,ND,mg/L\n",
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
                "case_id": "V41-CONTRACT-01",
                "status": "answered",
                "scope_boundary": "Published transcription QC.",
                # Trigger soft overclaim warning intentionally; must NOT demote status or fail verify_delivery.py
                "executive_summary": "These raw experimental data were cleaned and audited.",
                "table_rules": [{
                    "table_rel": "samples.csv",
                    "output_name": "samples_cleaned.csv",
                    "primary_key_columns": ["sample_id"],
                    "column_rules": [
                        {"column": "sample_id", "role": "identifier_or_text"},
                        {"column": "obs_date", "role": "date"},
                        {
                            "column": "conc",
                            "role": "numeric_metric",
                            "unit_column": "unit",
                            "target_unit": "mg/L",
                            "unit_conversions": {"mg/L": 1.0, "ug/L": 0.001},
                        },
                        {"column": "unit", "role": "identifier_or_text"},
                    ],
                }],
                "contract_fields": {"custom_summary": "All 3 rows reconciled cleanly."},
                "result_extra": {"extra_note": "Zero silent imputations performed."},
                "file_map": {"custom_clean.csv": "cleaned/samples_cleaned.csv"},
            }
            spec_p = work / "clean-spec.json"
            spec_p.write_text(json.dumps(spec, indent=2), encoding="utf-8")

            r2 = subprocess.run([
                sys.executable, "-B", str(ENGINE), "build",
                "--spec", str(spec_p), "--case", str(inp / "case.json"),
                "--input", str(inp), "--index", str(work / "material-index.json"),
                "--work", str(work), "--output", str(out),
            ], capture_output=True, text=True)
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            self.assertLessEqual(len(r2.stdout.splitlines()), 40)

            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            val = json.loads((out / "validation.json").read_text(encoding="utf-8"))
            self.assertEqual(res["case_id"], "V41-CONTRACT-01")
            self.assertEqual(res["status"], "answered")
            self.assertEqual(res["custom_summary"], "All 3 rows reconciled cleanly.")
            self.assertEqual(res["extra_note"], "Zero silent imputations performed.")
            self.assertTrue((out / "cleaned_table.csv").is_file())
            self.assertTrue((out / "cleaned.csv").is_file())
            self.assertTrue((out / "custom_clean.csv").is_file())
            self.assertTrue((out / "cleaning-audit-log.json").is_file())
            self.assertTrue(val["passed"])
            self.assertEqual(val["status"], "WARN")
            self.assertTrue(any("[overclaim]" in w for w in val["warnings"]))

            r3 = subprocess.run([
                sys.executable, "-B", str(out / "verify_delivery.py"),
                "--input-dir", str(inp), "--report", str(work / "delivery-review.json"),
            ], capture_output=True, text=True)
            self.assertEqual(r3.returncode, 0, r3.stdout + r3.stderr)
            self.assertLessEqual(len(r3.stdout.splitlines()), 40)
            rep = json.loads((work / "delivery-review.json").read_text(encoding="utf-8"))
            self.assertTrue(rep["passed"])


if __name__ == "__main__":
    unittest.main()
