#!/usr/bin/env python3
"""Targeted v5.0.0 tests for academic-slide-editor:
1. Category chart point-edit hardening (bar, column, horizontal bar, line):
   - unambiguous series/category lookup & duplicate-category rejection
   - dual sync of chart XML <c:numCache> AND embedded .xlsx cell preserving number formats
   - ONLY target chart part and its embedded workbook part change across untouched PPTX ZIP parts
   - non-blocking advisory warning when updated value exceeds fixed manual axis min/max
2. Optional opt-in single-label collision nudge helper (nudge_chart_label):
   - targeted OOXML <c:dLbl><c:layout><c:manualLayout> + <c:dLblPos> on single point
   - embedded workbook SHA-256 and untouched slides remain 100% unchanged
3. Non-blocking before/after rendered PDF pixel-diff check (audit_render_pixel_diff):
   - untouched slide 0-pixel verification
   - occluded invisible replace_image detection (0 visible pixels changed inside target bbox)
   - never flips status to partial
"""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import contextlib
import hashlib
import io
import json
import pathlib
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

SKILL_DIR = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL_DIR / "scripts"))

import native_deck as nd
import ppt_engine as engine

try:
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.dml.color import RGBColor
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Inches, Pt
    from PIL import Image
except ImportError as exc:
    raise RuntimeError("Install python-pptx and Pillow to run v5 editor tests.") from exc


def _read_json(p: pathlib.Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def _zip_hashes(pptx_path: pathlib.Path) -> dict[str, str]:
    with zipfile.ZipFile(pptx_path, "r") as zf:
        return {n: hashlib.sha256(zf.read(n)).hexdigest() for n in zf.namelist()}


class TestV5AcademicSlideEditor(unittest.TestCase):
    def _make_multichart_deck(self, path: pathlib.Path) -> dict:
        prs = Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)

        # Slide 1: horizontal bar chart with fixed manual max=100 and custom number format 0.0
        s1 = prs.slides.add_slide(prs.slide_layouts[1])
        s1.shapes.title.text = "Horizontal Bar Benchmark"
        cd1 = CategoryChartData()
        cd1.categories = ["Ctrl", "Cu-Ag", "Cu-Au"]
        cd1.add_series("Yield", (45.5, 82.0, 64.5), number_format="0.0")
        ch1 = s1.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, Inches(1.0), Inches(1.8), Inches(8.0), Inches(4.5), cd1)
        ch1.chart.value_axis.minimum_scale = 0.0
        ch1.chart.value_axis.maximum_scale = 100.0
        ch1.chart.plots[0].has_data_labels = True

        # Slide 2: line chart with two close series for label collision nudge
        s2 = prs.slides.add_slide(prs.slide_layouts[1])
        s2.shapes.title.text = "Time-Course Line Chart"
        cd2 = CategoryChartData()
        cd2.categories = ["T1", "T2", "T3"]
        cd2.add_series("Model A", (10.5, 25.4, 41.2), number_format="0.0")
        cd2.add_series("Model B", (10.3, 25.1, 40.9), number_format="0.0")
        ch2 = s2.shapes.add_chart(XL_CHART_TYPE.LINE_MARKERS, Inches(1.0), Inches(1.8), Inches(8.0), Inches(4.5), cd2)
        ch2.chart.plots[0].has_data_labels = True
        ch2.chart.plots[0].data_labels.show_value = True

        # Slide 3: completely untouched slide
        s3 = prs.slides.add_slide(prs.slide_layouts[1])
        s3.shapes.title.text = "Untouched Reference Slide"
        s3.placeholders[1].text = "Keep every pixel and XML byte unchanged."

        prs.save(str(path))
        return {"bar_id": ch1.shape_id, "line_id": ch2.shape_id}

    def test_chart_point_edit_sync_format_axis_warning_and_duplicate_rejection(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            ids = self._make_multichart_deck(inp / "starting.pptx")
            (inp / "case.json").write_text(json.dumps({"case_id": "V5_09_CHART"}), encoding="utf-8")
            args = [
                "--case", str(inp / "case.json"),
                "--input", str(inp),
                "--work", str(work),
                "--output", str(out),
            ]
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(engine.main(["init", *args]), 0)

            # Update bar chart point to 112.5 (> fixed axis max 100.0 -> advisory warning, non-blocking!)
            spec = {
                "case_id": "V5_09_CHART",
                "mode": "edit_existing",
                "starting_deck_rel": "starting.pptx",
                "output_pptx_name": "revised.pptx",
                "slides": [
                    {
                        "slide_number": 1,
                        "edit_reason": "Update Cu-Ag yield point",
                        "patches": [
                            {
                                "shape_id": ids["bar_id"],
                                "operation": "update_chart_point",
                                "series": "Yield",
                                "category": "Cu-Ag",
                                "old": 82.0,
                                "new": 112.5,
                            }
                        ],
                    }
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
            ledger = _read_json(out / "slide-diff-ledger.json")
            self.assertEqual(res["status"], "completed")
            self.assertTrue(val["passed"])
            # Advisory warning for exceeding fixed axis max=100.0
            self.assertTrue(any("exceeds fixed axis max" in w for w in val["warnings"]), val["warnings"])
            self.assertTrue(ledger[0]["reopened_verified"])
            op0 = ledger[0]["operations"][0]
            self.assertTrue(op0["workbook_verified"])
            self.assertEqual(op0["format_code"], "0.0")

            # Verify ONLY target chart XML and its embedded .xlsx changed among all PPTX parts (excluding core props/repack)
            before_h = _zip_hashes(inp / "starting.pptx")
            after_h = _zip_hashes(out / "revised.pptx")
            changed_content_parts = [
                k for k in before_h
                if k in after_h and before_h[k] != after_h[k]
                and k.startswith(("ppt/slides/", "ppt/charts/", "ppt/embeddings/", "ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/"))
            ]
            self.assertEqual(
                sorted(changed_content_parts),
                ["ppt/charts/chart1.xml", "ppt/embeddings/Microsoft_Excel_Sheet1.xlsx"],
                changed_content_parts,
            )

            # Verify reopened values in BOTH chart cache and embedded workbook
            reopened = Presentation(str(out / "revised.pptx"))
            bar_sh = nd.shape_by_id(reopened.slides[0], ids["bar_id"])
            self.assertEqual(list(bar_sh.chart.series[0].values), [45.5, 112.5, 64.5])
            self.assertTrue(nd.verify_chart_point_readback(bar_sh, op0))

            # Duplicate categories MUST be rejected safely
            dup_prs = Presentation()
            dsl = dup_prs.slides.add_slide(dup_prs.slide_layouts[6])
            dcd = CategoryChartData()
            dcd.categories = ["A", "A", "B"]
            dcd.add_series("S1", (1.0, 2.0, 3.0))
            dsh = dsl.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(1), Inches(5), Inches(3), dcd)
            with self.assertRaisesRegex(ValueError, "duplicate"):
                nd.patch_chart_point(dsh, {"series": "S1", "category": "A", "new": 9.0})

    def test_opt_in_nudge_chart_label_keeps_workbook_unchanged(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            ids = self._make_multichart_deck(inp / "starting.pptx")
            (inp / "case.json").write_text(json.dumps({"case_id": "V5_09_NUDGE"}), encoding="utf-8")
            args = [
                "--case", str(inp / "case.json"),
                "--input", str(inp),
                "--work", str(work),
                "--output", str(out),
            ]
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(engine.main(["init", *args]), 0)

            spec = {
                "case_id": "V5_09_NUDGE",
                "mode": "edit_existing",
                "starting_deck_rel": "starting.pptx",
                "output_pptx_name": "nudged.pptx",
                "slides": [
                    {
                        "slide_number": 2,
                        "edit_reason": "Separate colliding line chart data label at T2",
                        "patches": [
                            {
                                "shape_id": ids["line_id"],
                                "operation": "nudge_chart_label",
                                "series": "Model B",
                                "category": "T2",
                                "position": "below",
                                "dx": 0.03,
                                "dy": 0.05,
                            }
                        ],
                    }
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
            ledger = _read_json(out / "slide-diff-ledger.json")
            self.assertEqual(res["status"], "completed")
            self.assertTrue(ledger[0]["reopened_verified"])
            self.assertTrue(ledger[0]["operations"][0]["workbook_unchanged"])

            # Confirm ONLY ppt/charts/chart2.xml changed; ALL embeddings and slides untouched!
            before_h = _zip_hashes(inp / "starting.pptx")
            after_h = _zip_hashes(out / "nudged.pptx")
            changed = [
                k for k in before_h
                if k in after_h and before_h[k] != after_h[k]
                and k.startswith(("ppt/slides/", "ppt/charts/", "ppt/embeddings/", "ppt/slideMasters/", "ppt/slideLayouts/"))
            ]
            self.assertEqual(changed, ["ppt/charts/chart2.xml"], changed)

            reopened = Presentation(str(out / "nudged.pptx"))
            lsh = nd.shape_by_id(reopened.slides[1], ids["line_id"])
            c_ns = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
            croot = ET.fromstring(lsh.chart.part.blob)
            dlbl = croot.find(f".//{c_ns}dLbl")
            self.assertIsNotNone(dlbl)
            self.assertEqual(dlbl.find(f"{c_ns}idx").get("val"), "1")
            self.assertEqual(dlbl.find(f"{c_ns}dLblPos").get("val"), "b")
            self.assertIsNotNone(dlbl.find(f"{c_ns}layout/{c_ns}manualLayout"))

    def test_render_pixel_diff_detects_occluded_image_and_untouched_zero_pixels(self):
        pm = nd._load_pymupdf()
        self.assertIsNotNone(pm)
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            img1 = io.BytesIO()
            Image.new("RGB", (200, 120), (20, 80, 160)).save(img1, format="PNG")
            img2 = io.BytesIO()
            Image.new("RGB", (200, 120), (200, 50, 40)).save(img2, format="PNG")

            # Build original and revised PPTX where slide 1 image is occluded by an opaque box, slide 2 untouched
            prs_a = Presentation()
            prs_a.slide_width, prs_a.slide_height = Inches(10), Inches(5.625)
            s1 = prs_a.slides.add_slide(prs_a.slide_layouts[6])
            pic = s1.shapes.add_picture(io.BytesIO(img1.getvalue()), Inches(1), Inches(1), Inches(3), Inches(2))
            cover = s1.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.8), Inches(0.8), Inches(3.4), Inches(2.4))
            cover.fill.solid()
            cover.fill.fore_color.rgb = RGBColor(0xEE, 0xEE, 0xEE)
            s2 = prs_a.slides.add_slide(prs_a.slide_layouts[6])
            s2.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1)).text = "Untouched"
            p_orig = root / "orig.pptx"
            p_rev = root / "rev.pptx"
            prs_a.save(str(p_orig))
            prs_a.save(str(p_rev))

            # Build matching PDFs: slide 1 looks identical (occluded!), slide 2 identical (untouched 0 px!)
            pdf_a = root / "orig.pdf"
            pdf_b = root / "rev.pdf"
            for out_pdf in (pdf_a, pdf_b):
                doc = pm.open()
                pg1 = doc.new_page(width=720, height=405)
                pg1.draw_rect(pm.Rect(58, 58, 302, 230), fill=(0.93, 0.93, 0.93), color=None)
                pg2 = doc.new_page(width=720, height=405)
                pg2.insert_text((72, 90), "Untouched", fontsize=18)
                doc.save(str(out_pdf))
                doc.close()

            diffs = [
                {
                    "slide_number": 1,
                    "action": "localized_update",
                    "operations": [{"shape_id": pic.shape_id, "operation": "replace_image"}],
                }
            ]
            rdiff = nd.audit_render_pixel_diff(p_orig, p_rev, pdf_a, pdf_b, diffs, pm)
            self.assertTrue(rdiff["available"])
            self.assertEqual(rdiff["untouched_zero_pixel_slides"], [2])
            self.assertEqual(rdiff["untouched_changed_slides"], [])
            self.assertEqual(len(rdiff["occluded_edits"]), 1)
            self.assertEqual(rdiff["occluded_edits"][0]["shape_id"], pic.shape_id)
            self.assertTrue(any("occluded or invisible" in a for a in rdiff["advisories"]), rdiff["advisories"])

    def test_flexible_bullets_and_freetext_title(self):
        import editor as ed_mod

        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            prs = Presentation()
            sl = prs.slides.add_slide(prs.slide_layouts[6])  # blank layout: no native title/body placeholders
            tb_title = sl.shapes.add_textbox(Inches(0.6), Inches(0.4), Inches(8.5), Inches(0.7))
            tb_title.text_frame.paragraphs[0].text = "Initial Title"
            tb_body = sl.shapes.add_textbox(Inches(0.6), Inches(1.4), Inches(8.5), Inches(3.5))
            p0 = tb_body.text_frame.paragraphs[0]
            r0 = p0.add_run()
            r0.text = "First point"
            r0.font.size = Pt(16)
            p1 = tb_body.text_frame.add_paragraph()
            p1.text = "Second point"
            # Expand bullets (2 -> 3) AND update free-text title without body_idx
            rec = ed_mod.update(
                sl,
                {
                    "slide_number": 1,
                    "edit_reason": "Update title and add third takeaway",
                    "title": "Revised Free-Text Title",
                    "bullets": ["First point updated", "Second point kept", "Third point added"],
                },
                root,
            )
            self.assertEqual(tb_title.text, "Revised Free-Text Title")
            self.assertEqual([p.text for p in tb_body.text_frame.paragraphs], ["First point updated", "Second point kept", "Third point added"])
            self.assertEqual(rec["after_title"], "Revised Free-Text Title")
            # Now trim bullets (3 -> 2) without body_idx
            ed_mod.update(
                sl,
                {
                    "slide_number": 1,
                    "edit_reason": "Trim to two concise bullets",
                    "bullets": ["Concise takeaway 1", "Concise takeaway 2"],
                },
                root,
            )
            self.assertEqual([p.text for p in tb_body.text_frame.paragraphs], ["Concise takeaway 1", "Concise takeaway 2"])


if __name__ == "__main__":
    unittest.main()
