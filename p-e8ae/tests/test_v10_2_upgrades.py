#!/usr/bin/env python3
"""v10.2.0 regression tests for academic-slide-editor (best9 v4.1.3 base):
- Strict allowed_files dual-mode routing + open-contract full delivery parity
- Missing notesSlide safe creation
- Multi-bar chart update via revision.json with zero false-positive workbook warnings
"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import unittest

try:
    from pptx import Presentation  # type: ignore
    from pptx.chart.data import CategoryChartData  # type: ignore
    from pptx.enum.chart import XL_CHART_TYPE  # type: ignore
    from pptx.util import Inches  # type: ignore
except ImportError:
    Presentation = None
    CategoryChartData = None
    XL_CHART_TYPE = None
    Inches = None

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import ppt_engine as pe


class TestV102SlideEditor(unittest.TestCase):
    def test_strict_allowed_files_and_missing_notes_slide(self) -> None:
        if Presentation is None:
            self.skipTest("python-pptx not installed")
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, wk, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            prs = Presentation()
            sl = prs.slides.add_slide(prs.slide_layouts[1])
            sl.shapes.title.text = "Initial Title"
            sl.placeholders[1].text = "Baseline recovery 91.2%."
            sl2 = prs.slides.add_slide(prs.slide_layouts[1])
            sl2.shapes.title.text = "Untouched Page"
            sl2.placeholders[1].text = "Fixed control 50.0%."
            prs.save(str(inp / "starting.pptx"))

            case = {
                "case_id": "Q09_STRICT",
                "output_contract": {
                    "required_files": ["presentation.pptx"],
                    "allowed_files": ["presentation.pptx"],
                },
            }
            (inp / "case.json").write_text(json.dumps(case), encoding="utf-8")
            self.assertEqual(pe.main(["init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(wk), "--output", str(out)]), 0)
            spec = {
                "case_id": "Q09_STRICT",
                "mode": "edit_existing",
                "starting_deck_rel": "starting.pptx",
                "output_pptx_name": "presentation.pptx",
                "slide_count_target": 2,
                "slides": [
                    {
                        "slide_number": 1,
                        "edit_reason": "Update recovery and add notes where none existed",
                        "patches": [{"shape_id": sl.placeholders[1].shape_id, "old": "91.2%", "new": "93.6%"}],
                        "speaker_notes": "Added speaker note cleanly.",
                    }
                ],
            }
            (wk / "deck-spec.json").write_text(json.dumps(spec), encoding="utf-8")
            rc = pe.main([
                "build", "--spec", str(wk / "deck-spec.json"), "--index", str(wk / "material-index.json"),
                "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(wk), "--output", str(out), "--no-preview",
            ])
            self.assertEqual(rc, 0)
            out_files = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
            self.assertEqual(out_files, ["presentation.pptx"])
            self.assertEqual(pe.main(["verify", "--output", str(out), "--work", str(wk), "--input", str(inp)]), 0)
            reop = Presentation(str(out / "presentation.pptx"))
            self.assertIn("93.6%", reop.slides[0].placeholders[1].text)
            self.assertEqual(reop.slides[0].notes_slide.notes_text_frame.text, "Added speaker note cleanly.")
            self.assertIn("50.0%", reop.slides[1].placeholders[1].text)
            self.assertTrue((wk / "audit_artifacts" / "starting_deck_backup.pptx").is_file())

    def test_multi_bar_chart_revision_zero_warnings(self) -> None:
        if Presentation is None or CategoryChartData is None:
            self.skipTest("python-pptx not installed")
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, wk, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            prs = Presentation()
            sl = prs.slides.add_slide(prs.slide_layouts[6])
            tb = sl.shapes.add_textbox(Inches(0.5), Inches(0.5), Inches(8.0), Inches(0.8))
            tb.text = "Control 37 mg and treated 47 mg."
            cd = CategoryChartData()
            cd.categories = ["Control", "Treated"]
            cd.add_series("Mass (mg)", (37, 47))
            sl.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1.0), Inches(1.8), Inches(6.0), Inches(4.0), cd)
            prs.save(str(inp / "source.pptx"))
            (inp / "revision.json").write_text(json.dumps({
                "page": 1,
                "before": {"body": "Control 37 mg and treated 47 mg.", "chart": [37, 47]},
                "changes": {"body": "Control 34 mg and treated 49 mg.", "chart": [34, 49], "note": "Updated both bars."},
            }, indent=2), encoding="utf-8")
            (inp / "case.json").write_text(json.dumps({
                "case_id": "Q09_CHART2",
                "output_contract": {"required_files": ["presentation.pptx"], "allowed_files": ["presentation.pptx", "result.json"]},
            }), encoding="utf-8")
            rc = pe.main(["build", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(wk), "--output", str(out)])
            self.assertEqual(rc, 0)
            rj = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(rj["compliance_checks"]["warnings"], [])


if __name__ == "__main__":
    unittest.main()
