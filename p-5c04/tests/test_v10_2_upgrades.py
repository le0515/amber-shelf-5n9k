#!/usr/bin/env python3
"""v10.2.0 regression tests for slide-template-adapter (best9 v7.1.0 base):
- Strict output_contract["layouts"] binding in Mode A1 auto-migration
- Strict allowed_files dual-mode routing
- Empty template footer placeholder preserved empty unless explicitly requested
- Promoted Title 1 explicit <a:xfrm> geometry and long-title overflow fitting
"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import unittest

try:
    from pptx import Presentation  # type: ignore
    from pptx.util import Inches  # type: ignore
except ImportError:
    Presentation = None
    Inches = None

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import native_deck as nd
import ppt_engine as pe


class TestV102TemplateAdapter(unittest.TestCase):
    def test_contract_layouts_and_strict_allowed_files(self) -> None:
        if Presentation is None:
            self.skipTest("python-pptx not installed")
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, wk, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            tpl = Presentation()
            tpl.slide_width = Inches(13.333)
            tpl.slide_height = Inches(7.5)
            tpl.save(str(inp / "target_template.pptx"))
            blank_name = tpl.slide_layouts[6].name
            toc_name = tpl.slide_layouts[5].name

            src = Presentation()
            src.slide_width = Inches(10.0)
            src.slide_height = Inches(7.5)
            s1 = src.slides.add_slide(src.slide_layouts[0])
            s1.shapes.title.text = "Slide One"
            s2 = src.slides.add_slide(src.slide_layouts[1])
            s2.shapes.title.text = "Slide Two"
            s2.placeholders[1].text = "Key measurement 42.5 mg/L."
            src.save(str(inp / "starting.pptx"))

            case = {
                "case_id": "Q10_STRICT",
                "output_contract": {
                    "required_files": ["presentation.pptx"],
                    "allowed_files": ["presentation.pptx"],
                    "layouts": [5, 6],
                },
            }
            (inp / "case.json").write_text(json.dumps(case), encoding="utf-8")
            self.assertEqual(pe.main(["init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(wk), "--output", str(out)]), 0)
            spec = {
                "case_id": "Q10_STRICT",
                "mode": "from_template",
                "template_rel": "target_template.pptx",
                "starting_deck_rel": "starting.pptx",
                "output_pptx_name": "presentation.pptx",
                "slides": [],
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
            self.assertEqual(len(reop.slides), 2)
            self.assertEqual(reop.slides[0].slide_layout.name, toc_name)
            self.assertEqual(reop.slides[1].slide_layout.name, blank_name)
            self.assertTrue((wk / "audit_artifacts" / "template-adaptation-audit.json").is_file())

    def test_empty_footer_placeholder_not_auto_filled(self) -> None:
        if Presentation is None:
            self.skipTest("python-pptx not installed")
        prs = Presentation()
        sl = prs.slides.add_slide(prs.slide_layouts[1])
        footer_ph = next((p for p in sl.placeholders if int(p.placeholder_format.type) == 15), None)
        if footer_ph is not None:
            nd.add_source_footer(prs, sl, {"source_anchors": [{"source_rel": "paper.md", "locator": "p1"}]}, 2, 3)
            self.assertEqual(footer_ph.text_frame.text.strip(), "")

    def test_promoted_title_explicit_xfrm_and_long_title_fit(self) -> None:
        if Presentation is None:
            self.skipTest("python-pptx not installed")
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, wk, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            tpl = Presentation()
            tpl.slide_width = Inches(11.25)
            tpl.slide_height = Inches(7.5)
            tpl.save(str(inp / "template.pptx"))

            src = Presentation()
            src.slide_width = Inches(10.0)
            src.slide_height = Inches(7.5)
            s1 = src.slides.add_slide(src.slide_layouts[6])
            tb_h = s1.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(8.8), Inches(1.0))
            tb_h.name = "Heading"
            tb_h.text = "Recovery after filtration in a sealed vessel under controlled laboratory conditions"
            tb_b = s1.shapes.add_textbox(Inches(0.5), Inches(1.6), Inches(8.8), Inches(1.0))
            tb_b.name = "Finding"
            tb_b.text = "Recovery 71.25% in a sealed vessel."
            src.save(str(inp / "source.pptx"))

            case = {
                "case_id": "Q10_XFRM",
                "output_contract": {
                    "required_files": ["presentation.pptx"],
                    "allowed_files": ["presentation.pptx"],
                    "template": "template.pptx",
                    "layouts": [5],
                },
            }
            (inp / "case.json").write_text(json.dumps(case), encoding="utf-8")
            rc = pe.main(["build", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(wk), "--output", str(out)])
            self.assertEqual(rc, 0)
            reop = Presentation(str(out / "presentation.pptx"))
            title_sh = next(sh for sh in reop.slides[0].shapes if sh.is_placeholder and "Title" in sh.name)
            self.assertIsNotNone(title_sh._element.find(".//{http://schemas.openxmlformats.org/drawingml/2006/main}xfrm"))
            self.assertTrue(title_sh.text_frame.word_wrap)
            rprs = title_sh._element.xpath(".//a:rPr[@sz]")
            self.assertTrue(rprs and int(rprs[0].get("sz")) <= 2800)


if __name__ == "__main__":
    unittest.main()
