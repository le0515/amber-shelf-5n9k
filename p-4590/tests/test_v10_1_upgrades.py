#!/usr/bin/env python3
"""v10.1.0 regression tests for figure-series-style-unifier (G01):
- 148 CSS named colors & exact multiplicative alpha compositing
- Prefix-safe single-pass terms audit ("Feed" -> "Feed solution" zero false positives)
- Nested <g transform> affine propagation in programmatic_svg_visual_audit
- Strict allowed_files dual-mode routing + design.json auto-hydration
"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import unittest

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import core_guardrails as cg
import series_style_engine as sse


class TestV101SeriesUpgrades(unittest.TestCase):
    def test_148_css_colors_and_multiplicative_alpha(self) -> None:
        self.assertEqual(len(sse.CSS_NAMED_COLORS), 148)
        self.assertEqual(sse._norm_color("rebeccapurple"), "#663399")
        # rgba(255, 0, 0, 0.5) over white #ffffff = rgb(255, 128, 128) = #ff8080
        self.assertEqual(sse._norm_color("rgba(255, 0, 0, 0.5)"), "#ff8080")
        # effective_alpha multiplies with intrinsic alpha: 0.5 * 0.5 = 0.25 -> (255, 191, 191) = #ffbfbf
        self.assertEqual(sse._norm_color("rgba(255, 0, 0, 0.5)", effective_alpha=0.5), "#ffbfbf")
        self.assertEqual(sse._norm_color("rgba(10, 20, 30, 0)"), "none")

    def test_prefix_term_no_false_positive(self) -> None:
        tmap = {"Feed": "Feed solution", "PBS": "PBS buffer"}
        out = cg.apply_terms_canonical_safe("Feed entering PBS inlet", tmap)
        self.assertEqual(out, "Feed solution entering PBS buffer inlet")
        self.assertEqual(cg.find_remaining_source_terms(out or "", tmap), [])
        # Unreplaced standalone term IS still caught
        self.assertEqual(cg.find_remaining_source_terms("Feed solution and Feed", tmap), ["Feed"])

    def test_nested_group_transform_overlap_detection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = pathlib.Path(td) / "nested.svg"
            # <use> at (10,10) 40x40 inside translate(100, 50) -> world (110,60)-(150,100)
            # <text> at (120, 80) -> overlaps icon!
            p.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 200">'
                '<g transform="translate(100, 50)"><use href="#ico" x="10" y="10" width="40" height="40"/></g>'
                '<g transform="translate(10, 10)"><text x="110" y="75" font-size="12">Label</text></g>'
                '</svg>',
                encoding="utf-8",
            )
            audit = cg.programmatic_svg_visual_audit([("nested.svg", p)], sse._parse_num, sse._norm_color)
            self.assertFalse(audit["passed"])
            self.assertTrue(any("overlap" in iss for iss in audit["issues"]))

    def test_strict_allowed_files_and_design_auto_hydrate(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, wk, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            (inp / "plate_a.svg").write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180" viewBox="0 0 320 180">'
                '<rect x="10" y="10" width="120" height="60" rx="4" fill="steelblue" stroke="navy" stroke-width="2"/>'
                '<text x="70" y="45" font-family="Arial" font-size="12" fill="black" text-anchor="middle">Feed</text>'
                '</svg>',
                encoding="utf-8",
            )
            (inp / "terms.csv").write_text("source,target\nFeed,Feed solution\n", encoding="utf-8")
            (inp / "design.json").write_text(
                json.dumps({"font_family": "Arial", "palette": {"primary": "#1f77b4", "text_color": "#1f2937", "connector_color": "#4b5563"}}),
                encoding="utf-8",
            )
            case = {
                "case_id": "G01_STRICT",
                "output_contract": {
                    "required_files": ["plate_a.svg"],
                    "allowed_files": ["plate_a.svg"],
                },
            }
            (inp / "case.json").write_text(json.dumps(case), encoding="utf-8")
            rc = sse.main(["build", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(wk), "--output", str(out), "--strict"])
            self.assertEqual(rc, 0)
            out_files = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
            self.assertEqual(out_files, ["plate_a.svg"])
            svg_txt = (out / "plate_a.svg").read_text(encoding="utf-8")
            self.assertIn("Feed solution", svg_txt)
            val = json.loads((wk / "audit_artifacts" / "validation.json").read_text(encoding="utf-8"))
            self.assertTrue(val["passed"])
            sc = json.loads((wk / "audit_artifacts" / "style_config.json").read_text(encoding="utf-8"))
            self.assertEqual(sc["consistency_audit"]["remaining_source_terms"], {})


if __name__ == "__main__":
    unittest.main()
