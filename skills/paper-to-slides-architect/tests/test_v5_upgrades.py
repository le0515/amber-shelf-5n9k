#!/usr/bin/env python3
"""Targeted v5.0.0 tests for paper-to-slides-architect:
1. Compound / spaced / multiline / exponent / comparator unit quantity parsing without numerator
   truncation or exponent leakage, plus non-blocking advisory quantity_audit (status stays completed).
2. Native bar/column chart negative-value orientation fix (<c:invertIfNegative val="0"/> +
   <c:crosses val="autoZero"/>), embedded XLSX vs chart XML <c:numCache> parity verification,
   and PyMuPDF vector bar orientation audit.
"""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import contextlib
import io
import json
import pathlib
import tempfile
import unittest
import xml.etree.ElementTree as ET

SKILL_DIR = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL_DIR / "scripts"))

import evidence
import native_deck as nd
import ppt_engine as engine


def _read_json(p: pathlib.Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


class TestV5PaperToSlidesUpgrades(unittest.TestCase):
    def test_compound_spaced_multiline_exponent_unit_parsing(self):
        sample = (
            "Current density reached 350 mA cm⁻² (or 350 mA\ncm⁻²) with 4.5 mg L⁻¹, "
            "potential 1.20e-3 V, conc 1.5 × 10⁻³ mol L⁻¹, LOD <0.50 mg/L, and shift -10.50 mV."
        )
        parsed = evidence.parse_quantities(sample)
        triples = [(p["comparator"], p["number"], p["unit"]) for p in parsed]

        self.assertIn(("", "350", "mA cm⁻²"), triples)
        self.assertIn(("", "4.5", "mg L⁻¹"), triples)
        self.assertIn(("", "1.20e-3", "V"), triples)
        self.assertIn(("", "1.5e-3", "mol L⁻¹"), triples)
        self.assertIn(("<", "0.50", "mg/L"), triples)
        self.assertIn(("", "-10.50", "mV"), triples)
        # Never misread exponents (-2, -1, -3) as standalone metrics!
        nums = [p["number"] for p in parsed]
        self.assertNotIn("-2", nums)
        self.assertNotIn("-1", nums)
        self.assertNotIn("-3", nums)

        # Ascii caret/hyphen forms normalize cleanly to the same canonical compound unit
        ascii_parsed = evidence.quantities("350 mA cm-2 and 1.5 x 10^-3 mol L^-1")
        self.assertEqual(ascii_parsed, [("350", "mA cm⁻²"), ("1.5e-3", "mol L⁻¹")])

        # Non-blocking advisory audit catches numerator truncation, sign flip, and comparator drop
        spans = [
            {
                "context": "Catalyst hits 350 mA cm⁻², shift -10.50 mV, LOD <0.50 mg/L.",
                "quote": "Catalyst hits 350 mA cm⁻², shift -10.50 mV, LOD <0.50 mg/L.",
            }
        ]
        bad_slide = {
            "slide_number": 2,
            "title": "Catalyst hits 350 mA with shift 10.50 mV",
            "bullets": ["Detection limit 0.50 mg/L confirmed."],
        }
        audit = evidence.audit_slide_quantities(bad_slide, spans)
        adv_joined = " | ".join(audit["advisories"])
        self.assertIn("truncated", adv_joined)
        self.assertIn("sign mismatch", adv_joined)
        self.assertIn("comparator mismatch", adv_joined)

    def test_compound_unit_truncation_is_non_blocking_in_default_build(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            (inp / "paper.md").write_text(
                "# Study\n\n## Results\n"
                "Tandem catalyst delivered 350 mA cm⁻² at -10.50 mV with LOD <0.50 mg/L and 1.5 × 10⁻³ mol L⁻¹.\n",
                encoding="utf-8",
            )
            (inp / "case.json").write_text(
                json.dumps({"case_id": "V5_08_UNIT"}), encoding="utf-8"
            )
            args = [
                "--case", str(inp / "case.json"),
                "--input", str(inp),
                "--work", str(work),
                "--output", str(out),
            ]
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(engine.main(["init", *args]), 0)

            spec = {
                "case_id": "V5_08_UNIT",
                "mode": "from_template",
                "deck_title": "Compound Unit Audit",
                "slide_count_target": 2,
                "slides": [
                    {
                        "slide_number": 1,
                        "layout_index": 1,
                        "narrative_role": "exact_compound",
                        "title": "Exact 350 mA cm⁻² at -10.50 mV",
                        "bullets": ["Concentration 1.5 × 10⁻³ mol L⁻¹ and LOD <0.50 mg/L."],
                        "speaker_notes": "All compound units match verbatim.",
                        "source_anchors": [
                            {
                                "source_rel": "paper.md",
                                "locator": "Results",
                                "quote": "Tandem catalyst delivered 350 mA cm⁻² at -10.50 mV with LOD <0.50 mg/L and 1.5 × 10⁻³ mol L⁻¹.",
                            }
                        ],
                    },
                    {
                        "slide_number": 2,
                        "layout_index": 1,
                        "narrative_role": "truncated_unit_advisory",
                        "title": "Truncated 350 mA triggers advisory only",
                        "bullets": ["Delivered 350 mA in test run."],
                        "speaker_notes": "Advisory warning should not block deck completion.",
                        "source_anchors": [
                            {
                                "source_rel": "paper.md",
                                "locator": "Results",
                                "quote": "Tandem catalyst delivered 350 mA cm⁻² at -10.50 mV with LOD <0.50 mg/L and 1.5 × 10⁻³ mol L⁻¹.",
                            }
                        ],
                    },
                ],
            }
            sp = work / "spec.json"
            sp.write_text(json.dumps(spec), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                rc = engine.main([
                    "build", *args, "--spec", str(sp),
                    "--index", str(work / "material-index.json"), "--no-preview",
                ])
            self.assertEqual(rc, 0)
            res = _read_json(out / "result.json")
            val = _read_json(out / "validation.json")
            csm = _read_json(out / "claim-source-map.json")
            self.assertEqual(res["status"], "completed")
            self.assertTrue(val["passed"])
            # Slide 1 exact match has zero quantity advisories
            self.assertEqual(csm[0].get("quantity_audit", {}).get("advisories"), [])
            # Slide 2 numerator truncation surfaced cleanly as advisory warning
            self.assertTrue(any("truncated" in w for w in val["warnings"]), val["warnings"])
            self.assertTrue(csm[1].get("quantity_audit", {}).get("advisories"))

    def test_negative_bar_chart_xml_parity_and_pdf_orientation_audit(self):
        try:
            from pptx import Presentation
        except ImportError as exc:
            raise RuntimeError("python-pptx required for chart tests") from exc

        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            (inp / "shifts.csv").write_text(
                "Catalyst,Delta_mV\nBare_Cu,-10.5\nCu_Ag,4.2\nCu_Au,-3.8\n",
                encoding="utf-8",
            )
            (inp / "paper.md").write_text(
                "# Shifts\n\n## Results\n"
                "Bare_Cu shifted -10.5 mV, Cu_Ag +4.2 mV, Cu_Au -3.8 mV.\n",
                encoding="utf-8",
            )
            (inp / "case.json").write_text(json.dumps({"case_id": "V5_08_NEG"}), encoding="utf-8")
            args = [
                "--case", str(inp / "case.json"),
                "--input", str(inp),
                "--work", str(work),
                "--output", str(out),
            ]
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(engine.main(["init", *args]), 0)

            spec = {
                "case_id": "V5_08_NEG",
                "mode": "from_template",
                "deck_title": "Signed Bar Orientation Test",
                "slide_count_target": 2,
                "slides": [
                    {
                        "slide_number": 1,
                        "layout_index": 1,
                        "narrative_role": "column_signed",
                        "title": "Column chart preserves negative shift -10.5 mV",
                        "bullets": ["Bare_Cu reaches -10.5 mV vs Cu_Ag 4.2 mV."],
                        "chart": {
                            "source_rel": "shifts.csv",
                            "category": "Catalyst",
                            "series": ["Delta_mV"],
                            "kind": "column",
                            "axis_title": "Shift (mV)",
                        },
                        "speaker_notes": "Verify negative column bars below zero.",
                        "source_anchors": [
                            {"source_rel": "paper.md", "locator": "Results", "quote": "Bare_Cu shifted -10.5 mV, Cu_Ag +4.2 mV, Cu_Au -3.8 mV."}
                        ],
                    },
                    {
                        "slide_number": 2,
                        "layout_index": 1,
                        "narrative_role": "bar_signed",
                        "title": "Horizontal bar chart preserves -3.8 mV",
                        "bullets": ["Cu_Au shows -3.8 mV shift."],
                        "chart": {
                            "source_rel": "shifts.csv",
                            "category": "Catalyst",
                            "series": ["Delta_mV"],
                            "kind": "bar",
                            "axis_title": "Shift (mV)",
                        },
                        "speaker_notes": "Verify horizontal negative bars extend left of zero.",
                        "source_anchors": [
                            {"source_rel": "paper.md", "locator": "Results", "quote": "Bare_Cu shifted -10.5 mV, Cu_Ag +4.2 mV, Cu_Au -3.8 mV."}
                        ],
                    },
                ],
            }
            sp = work / "spec.json"
            sp.write_text(json.dumps(spec), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                rc = engine.main([
                    "build", *args, "--spec", str(sp),
                    "--index", str(work / "material-index.json"), "--no-preview",
                ])
            self.assertEqual(rc, 0)
            res = _read_json(out / "result.json")
            pa = _read_json(out / "page-audit.json")
            self.assertEqual(res["status"], "completed")

            prs = Presentation(str(out / res["primary_pptx"]))
            c_ns = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
            for idx, sl in enumerate(prs.slides):
                ch_sh = next(sh for sh in sl.shapes if sh.has_chart)
                croot = ET.fromstring(ch_sh.chart.part.blob)
                inv = croot.find(f".//{c_ns}ser/{c_ns}invertIfNegative")
                self.assertIsNotNone(inv)
                self.assertIn(inv.get("val"), ("0", "false"))
                crosses = croot.find(f".//{c_ns}valAx/{c_ns}crosses")
                self.assertIsNotNone(crosses)
                self.assertEqual(crosses.get("val"), "autoZero")
                parity = nd.verify_chart_workbook_and_xml_parity(ch_sh)
                self.assertTrue(parity["workbook_xml_parity"], parity)
                self.assertTrue(parity["invert_if_negative_zero"], parity)
                self.assertTrue(parity["val_axis_auto_zero"], parity)
                self.assertEqual(parity["points_checked"], 3)
                self.assertTrue(pa["pages"][idx]["chart_parity"][0]["workbook_xml_parity"])

            # Synthetic PDF vector test of audit_pdf_chart_bar_orientation (positive vs negative side)
            pm = nd._load_pymupdf()
            self.assertIsNotNone(pm)
            sl0 = prs.slides[0]
            ch0 = next(sh for sh in sl0.shapes if sh.has_chart)
            cx0, cy0 = ch0.left / 12700.0, ch0.top / 12700.0
            doc_ok = pm.open()
            pg_ok = doc_ok.new_page(width=960, height=540)
            # Extract series RGB hex
            a_ns = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
            hx = ET.fromstring(ch0.chart.part.blob).find(f".//{a_ns}solidFill/{a_ns}srgbClr").get("val")
            rgb = (int(hx[0:2], 16) / 255.0, int(hx[2:4], 16) / 255.0, int(hx[4:6], 16) / 255.0)
            base_y = cy0 + 120.0
            scale = 5.0
            # Values: -10.5 (below base_y), +4.2 (above base_y), -3.8 (below base_y)
            pg_ok.draw_rect(pm.Rect(cx0 + 40, base_y, cx0 + 70, base_y + 10.5 * scale), fill=rgb, color=None)
            pg_ok.draw_rect(pm.Rect(cx0 + 100, base_y - 4.2 * scale, cx0 + 130, base_y), fill=rgb, color=None)
            pg_ok.draw_rect(pm.Rect(cx0 + 160, base_y, cx0 + 190, base_y + 3.8 * scale), fill=rgb, color=None)
            pdict_ok = {"page": 1, "pdf_geometry": {"available": True}}
            w_ok = nd.audit_pdf_chart_bar_orientation(pg_ok, sl0, pdict_ok, 1)
            self.assertEqual(w_ok, [])
            self.assertEqual(pdict_ok["pdf_geometry"]["chart_orientation"][0]["state"], "matched")
            self.assertEqual(pdict_ok["pdf_geometry"]["chart_orientation"][0]["negative_values"], 2)
            doc_ok.close()

            # Flipped negative bar (drawn ABOVE baseline like buggy LibreOffice) MUST trigger needs_review!
            doc_bad = pm.open()
            pg_bad = doc_bad.new_page(width=960, height=540)
            pg_bad.draw_rect(pm.Rect(cx0 + 40, base_y - 10.5 * scale, cx0 + 70, base_y), fill=rgb, color=None)
            pg_bad.draw_rect(pm.Rect(cx0 + 100, base_y - 4.2 * scale, cx0 + 130, base_y), fill=rgb, color=None)
            pg_bad.draw_rect(pm.Rect(cx0 + 160, base_y - 3.8 * scale, cx0 + 190, base_y), fill=rgb, color=None)
            pdict_bad = {"page": 1, "pdf_geometry": {"available": True}}
            w_bad = nd.audit_pdf_chart_bar_orientation(pg_bad, sl0, pdict_bad, 1)
            self.assertTrue(w_bad)
            self.assertEqual(pdict_bad["pdf_geometry"]["chart_orientation"][0]["state"], "needs_review")
            doc_bad.close()


if __name__ == "__main__":
    unittest.main()
