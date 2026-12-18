#!/usr/bin/env python3
"""Targeted unit tests for v5.0.0 fused upgrades in scientific-data-cleaner."""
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


class TestCleanerV5Upgrades(unittest.TestCase):
    def test_order_independent_authority_and_alias_dedup_with_diffs(self) -> None:
        rows_fwd = [
            "id,revision,conc,note",
            "OLD-1,initial,10.0,first submission",
            "S-001,errata,12.5,corrected value",
            "S-002,initial,5.0,alpha",
            "S-002,initial,6.0,beta_conflict",
        ]
        rows_rev = [rows_fwd[0]] + list(reversed(rows_fwd[1:]))

        def _run_one(lines: list[str]) -> tuple[list[dict[str, str]], dict]:
            with tempfile.TemporaryDirectory() as td:
                root = pathlib.Path(td)
                out = root / "clean"
                out.mkdir()
                (root / "dup.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
                audit: list[dict] = []
                rep = ce._execute_table_cleaning(root, out, {
                    "table_rel": "dup.csv",
                    "output_name": "dup_cleaned.csv",
                    "primary_key_columns": ["id"],
                    "dedup_policy": {
                        "enabled": True,
                        "mode": "authority",
                        "authority_column": "revision",
                        "authority_order": ["errata", "initial"],
                        "key_aliases": {"OLD-1": "S-001"},
                        "rule_id": "DEDUP-AUTH",
                    },
                    "column_rules": [
                        {"column": "id", "role": "identifier_or_text"},
                        {"column": "revision", "role": "identifier_or_text"},
                        {"column": "conc", "role": "numeric_metric"},
                        {"column": "note", "role": "identifier_or_text"},
                    ],
                }, audit)
                with (out / "dup_cleaned.csv").open("r", encoding="utf-8", newline="") as fh:
                    cleaned = list(csv.DictReader(fh))
                return cleaned, rep

        c_fwd, r_fwd = _run_one(rows_fwd)
        c_rev, r_rev = _run_one(rows_rev)

        # Row-order reversal selects the EXACT same canonical representative key & values for S-001
        s1_fwd = [r for r in c_fwd if r["id"] == "S-001"]
        s1_rev = [r for r in c_rev if r["id"] == "S-001"]
        self.assertEqual(len(s1_fwd), 1)
        self.assertEqual(s1_fwd[0], s1_rev[0])
        self.assertEqual(s1_fwd[0]["conc"], "12.5")
        self.assertEqual(s1_fwd[0]["revision"], "errata")

        # Per-field diffs preserved for superseded row
        diffs = r_fwd["duplicate_resolution"]["field_diffs"]
        self.assertTrue(any(d["column"] == "conc" and d["raw_source"] == "10.0" and d["raw_representative"] == "12.5" for d in diffs))

        # Unresolved tied-authority conflict on S-002 retained cleanly without fabricating hybrid row
        self.assertEqual(r_fwd["duplicate_resolution"]["unresolved_conflict_count"], 1)
        self.assertEqual(r_rev["duplicate_resolution"]["unresolved_conflict_count"], 1)
        s2_fwd = sorted(r["conc"] for r in c_fwd if r["id"] == "S-002")
        s2_rev = sorted(r["conc"] for r in c_rev if r["id"] == "S-002")
        self.assertEqual(s2_fwd, ["5.0", "6.0"])
        self.assertEqual(s2_rev, ["5.0", "6.0"])
        self.assertTrue(all("UNRESOLVED_DUPLICATE_CONFLICT" in r["dedup_qc_flag"] for r in c_fwd if r["id"] == "S-002"))
        self.assertTrue(r_fwd["row_accounting_exact"])
        self.assertTrue(r_rev["row_accounting_exact"])

    def test_consistent_superset_forbids_hybrid_merge_and_is_order_independent(self) -> None:
        # Compatible fuller record wins regardless of order; split fragments stay unresolved!
        fwd = [
            "id,a,b",
            "K1,10,",
            "K1,10,20",
            "K2,1,",
            "K2,,2",
        ]
        rev = [fwd[0]] + list(reversed(fwd[1:]))

        def _run_cs(lines: list[str]) -> tuple[list[dict[str, str]], dict]:
            with tempfile.TemporaryDirectory() as td:
                root = pathlib.Path(td)
                out = root / "clean"
                out.mkdir()
                (root / "cs.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
                audit: list[dict] = []
                rep = ce._execute_table_cleaning(root, out, {
                    "table_rel": "cs.csv",
                    "output_name": "cs_cleaned.csv",
                    "primary_key_columns": ["id"],
                    "dedup_policy": {"enabled": True, "mode": "consistent_superset"},
                    "column_rules": [
                        {"column": "id", "role": "identifier_or_text"},
                        {"column": "a", "role": "numeric_metric"},
                        {"column": "b", "role": "numeric_metric"},
                    ],
                }, audit)
                with (out / "cs_cleaned.csv").open("r", encoding="utf-8", newline="") as fh:
                    return list(csv.DictReader(fh)), rep

        cf, rf = _run_cs(fwd)
        cr, rr = _run_cs(rev)
        k1_f = [r for r in cf if r["id"] == "K1"]
        k1_r = [r for r in cr if r["id"] == "K1"]
        self.assertEqual(len(k1_f), 1)
        self.assertEqual(k1_f[0], k1_r[0])
        self.assertEqual((k1_f[0]["a"], k1_f[0]["b"]), ("10", "20"))
        # K2 split fragments MUST NOT be silently merged into hybrid (1, 2)
        k2_f = [r for r in cf if r["id"] == "K2"]
        self.assertEqual(len(k2_f), 2)
        self.assertFalse(any(r["a"] == "1" and r["b"] == "2" for r in k2_f))
        self.assertEqual(rf["duplicate_resolution"]["unresolved_conflict_count"], 1)
        self.assertEqual(rr["duplicate_resolution"]["unresolved_conflict_count"], 1)

    def test_zero_with_unit_sentinel_guard_and_advisory_warning(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            (inp / "case.json").write_text(json.dumps({"case_id": "V5-ZERO-01"}), encoding="utf-8")
            (inp / "zeros.csv").write_text(
                "id,power,conc\n"
                "01,0 mW,0.00 mg/L\n"
                "02,0.0,-0.0\n"
                "03,0,0\n"
                "04,5 mW,10 mg/L\n",
                encoding="utf-8",
            )
            r1 = subprocess.run([
                sys.executable, "-B", str(ENGINE), "init",
                "--case", str(inp / "case.json"), "--input", str(inp),
                "--work", str(work), "--output", str(out),
            ], capture_output=True, text=True)
            self.assertEqual(r1.returncode, 0, r1.stderr)

            spec = {
                "case_id": "V5-ZERO-01",
                "status": "answered",
                "scope_boundary": "Zero sentinel guard test.",
                "table_rules": [{
                    "table_rel": "zeros.csv",
                    "output_name": "zeros_cleaned.csv",
                    "primary_key_columns": ["id"],
                    "column_rules": [
                        {"column": "id", "role": "identifier_or_text"},
                        {
                            "column": "power",
                            "role": "numeric_metric",
                            "missing_codes": ["0", "NA"],  # bare 0 WITHOUT documented_zero_code -> advisory warning, zero kept!
                            "target_unit": "W",
                            "unit_conversions": {"W": 1, "mW": "0.001"},
                        },
                        {
                            "column": "conc",
                            "role": "numeric_metric",
                            "sentinel_values": ["0"],  # documented_zero_code=True -> bare "0" matches ONLY bare "0", NOT "0.00 mg/L"!
                            "documented_zero_code": True,
                            "target_unit": "mg/L",
                            "unit_conversions": {"mg/L": 1},
                        },
                    ],
                }],
            }
            sp = work / "clean-spec.json"
            sp.write_text(json.dumps(spec, indent=2), encoding="utf-8")
            r2 = subprocess.run([
                sys.executable, "-B", str(ENGINE), "build",
                "--spec", str(sp), "--case", str(inp / "case.json"),
                "--input", str(inp), "--index", str(work / "material-index.json"),
                "--work", str(work), "--output", str(out),
            ], capture_output=True, text=True)
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)

            val = json.loads((out / "validation.json").read_text(encoding="utf-8"))
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertTrue(val["passed"])
            self.assertEqual(res["status"], "answered")
            self.assertTrue(any("[zero_sentinel_guard]" in w for w in val["warnings"]))

            with (out / "cleaned" / "zeros_cleaned.csv").open("r", encoding="utf-8", newline="") as fh:
                rows = list(csv.DictReader(fh))
            # power: unconfirmed bare "0" must NOT wipe 0 mW, 0.0, or 0
            self.assertEqual([r["power"] for r in rows], ["0", "0", "0", "0.005"])
            # conc: confirmed bare "0" tags ONLY exact "0" (row 03), never "0.00 mg/L" (row 01) or "-0.0" (row 02)!
            self.assertEqual(rows[0]["conc"], "0")
            self.assertEqual(rows[1]["conc"], "0")
            self.assertEqual((rows[2]["conc"], rows[2]["conc_status"]), ("", "invalid_sentinel"))

    def test_reversible_sci_notation_bounds_and_long_id_trailing_zero_preservation(self) -> None:
        rt1 = ce.roundtrip_convert_measurement("1.25 × 10⁻³ mW", target_unit="W", unit_conversions={"mW": "0.001", "W": 1})
        self.assertTrue(rt1["ok"] and rt1["inverse_roundtrip_exact"])
        self.assertEqual(rt1["notation"], "superscript")
        self.assertEqual(rt1["converted_decimal"], Decimal("0.00000125"))
        self.assertEqual(rt1["fixed_render"], "0.00000125")

        rt2 = ce.roundtrip_convert_measurement("3.4e-4", target_unit="")
        self.assertTrue(rt2["ok"] and rt2["inverse_roundtrip_exact"])
        self.assertEqual(rt2["converted_decimal"], Decimal("0.00034"))

        rt3 = ce.roundtrip_convert_measurement("< 0.50 mg/L", target_unit="mg/L", unit_conversions={"mg/L": 1})
        self.assertTrue(rt3["ok"] and rt3["inverse_roundtrip_exact"])
        self.assertEqual(rt3["comparator"], "<")
        self.assertEqual(rt3["rendered_with_unit"], "< 0.50 mg/L")

        # Long >=16-digit adjacent IDs & trailing zeros preserved without float truncation
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            out = root / "clean"
            out.mkdir()
            (root / "ids.csv").write_text(
                "long_id,code_str,val\n"
                "10000000000000001,00120,1.25 × 10⁻³ mW\n"
                "10000000000000002,12.50,< 0.50 mW\n",
                encoding="utf-8",
            )
            audit: list[dict] = []
            rep = ce._execute_table_cleaning(root, out, {
                "table_rel": "ids.csv",
                "output_name": "ids_cleaned.csv",
                "primary_key_columns": ["long_id"],
                "dedup_policy": {"enabled": True, "normalize_key": True, "mode": "most_complete"},
                "column_rules": [
                    {"column": "long_id", "role": "identifier_or_text"},
                    {"column": "code_str", "role": "identifier_or_text"},
                    {
                        "column": "val",
                        "role": "numeric_metric",
                        "target_unit": "W",
                        "unit_conversions": {"mW": "0.001", "W": 1},
                        "preserve_trailing_zeros": True,
                        "preserve_censored_bound": True,
                    },
                ],
            }, audit)
            self.assertEqual(rep["dedup_removed"], 0)
            self.assertTrue(rep["conversion_audit"]["all_inverse_exact"])
            self.assertEqual(rep["conversion_audit"]["total_verified"], 2)
            with (out / "ids_cleaned.csv").open("r", encoding="utf-8", newline="") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual([r["long_id"] for r in rows], ["10000000000000001", "10000000000000002"])
            self.assertEqual([r["code_str"] for r in rows], ["00120", "12.50"])
            self.assertEqual(rows[0]["val"], "0.00000125")
            self.assertEqual((rows[1]["val"], rows[1]["val_status"], rows[1]["val_bound"]), ("", "below_LOD", "< 0.00050 W"))


if __name__ == "__main__":
    unittest.main()
