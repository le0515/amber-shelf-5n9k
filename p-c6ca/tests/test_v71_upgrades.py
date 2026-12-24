import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True

SKILL_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = SKILL_ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def _png_bytes(color=(30, 80, 140), size=(240, 160)) -> bytes:
    try:
        from PIL import Image
    except ImportError as exc:
        raise unittest.SkipTest(f"Pillow unavailable: {exc}")
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


class TestAcademicSlideEditorV71(unittest.TestCase):
    def test_edit_existing_cropped_img_para_expand_chart_point_evidence_and_font_audit(self):
        try:
            from pptx import Presentation
            from pptx.chart.data import CategoryChartData
            from pptx.enum.chart import XL_CHART_TYPE
            from pptx.util import Inches, Pt
            from pptx.dml.color import RGBColor
        except ImportError as exc:
            self.skipTest(f"python-pptx unavailable: {exc}")

        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()

            prs = Presentation()
            s1 = prs.slides.add_slide(prs.slide_layouts[1])
            s1.shapes.title.text = "Baseline Findings"
            body = s1.placeholders[1]
            p0 = body.text_frame.paragraphs[0]
            r0 = p0.add_run()
            r0.text = "Line one: 91.2%"
            r0.font.bold = True
            r0.font.color.rgb = RGBColor(0x11, 0x22, 0x33)
            img1 = inp / "orig.png"
            img1.write_bytes(_png_bytes((20, 40, 60)))
            pic = s1.shapes.add_picture(str(img1), Inches(5.0), Inches(2.0), Inches(3.0), Inches(2.0))
            pic.crop_left = 0.15  # cropped picture!

            s2 = prs.slides.add_slide(prs.slide_layouts[1])
            s2.shapes.title.text = "Yield Comparison"
            cd = CategoryChartData()
            cd.categories = ["A", "B"]
            cd.add_series("Rate", (0.72, 0.83))  # decimal-stored percentage!
            ch_shape = s2.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1.0), Inches(2.0), Inches(6.0), Inches(3.5), cd)

            s3 = prs.slides.add_slide(prs.slide_layouts[1])
            s3.shapes.title.text = "Untouched Slide"
            s3.placeholders[1].text = "Keep verbatim."

            start_deck = inp / "starting.pptx"
            prs.save(str(start_deck))
            (inp / "new_fig.png").write_bytes(_png_bytes((180, 60, 40), (320, 180)))
            (inp / "source.md").write_text("Recovery is 93.6% and Method B reached 85%.\n", encoding="utf-8")
            (inp / "case.json").write_text(json.dumps({"case_id": "V71_EDIT"}), encoding="utf-8")
            (inp / "task.md").write_text("Deliver /app/output/presentation.pptx", encoding="utf-8")

            engine = SCRIPTS / "ppt_engine.py"
            r_init = subprocess.run(
                [sys.executable, "-B", str(engine), "init", "--case", str(inp / "case.json"),
                 "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r_init.returncode, 0, r_init.stdout + r_init.stderr)

            spec = {
                "case_id": "V71_EDIT",
                "mode": "edit_existing",
                "starting_deck_rel": "starting.pptx",
                "slide_count_target": 3,
                "slides": [
                    {
                        "slide_number": 1,
                        "edit_reason": "Expand body bullets and swap cropped figure",
                        "patches": [
                            {"shape_id": body.shape_id, "operation": "replace_paragraphs", "new": "Line one: 93.6%\nAdded line two"},
                            {"shape_id": pic.shape_id, "operation": "replace_image", "image_rel": "new_fig.png"},
                        ],
                        "source_anchors": [{"source_rel": "source.md", "locator": "L1", "quote": "Recovery is 93.6%"}],
                    },
                    {
                        "slide_number": 2,
                        "edit_reason": "Update Method B yield point",
                        "patches": [
                            {"shape_id": ch_shape.shape_id, "operation": "update_chart_point", "category": "B", "old": "83%", "new": "85%"},
                        ],
                        "source_anchors": [{"source_rel": "source.md", "locator": "L1", "quote": "Method B reached 85%."}],
                    },
                ],
            }
            (work / "deck-spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
            r_build = subprocess.run(
                [sys.executable, "-B", str(engine), "build", "--spec", str(work / "deck-spec.json"),
                 "--index", str(work / "material-index.json"), "--case", str(inp / "case.json"),
                 "--input", str(inp), "--work", str(work), "--output", str(out), "--no-preview"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r_build.returncode, 0, r_build.stdout + r_build.stderr)
            self.assertTrue((out / "presentation.pptx").is_file())
            self.assertTrue((out / "evidence-map.md").is_file())
            self.assertTrue((out / "evidence-map.csv").is_file())
            diff_md = (out / "slide-diff-report.md").read_text(encoding="utf-8")
            self.assertIn("cp starting_deck_backup.pptx presentation.pptx", diff_md)

            ledger = json.loads((out / "slide-diff-ledger.json").read_text(encoding="utf-8"))
            self.assertTrue(all(d.get("reopened_verified") is True for d in ledger), ledger)
            audit = json.loads((out / "page-audit.json").read_text(encoding="utf-8"))
            self.assertTrue(audit["pages"][2].get("untouched_xml"))
            self.assertIn("font_substitution_audit", audit)

            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "completed")
            self.assertEqual(res["editable_source"], "presentation.pptx")
            self.assertEqual(res["evidence_coverage"]["slides_total"], 3)
            # verify expanded paragraph inherited bold run style
            reopened = Presentation(str(out / "presentation.pptx"))
            re_body = next(s for s in reopened.slides[0].shapes if s.shape_id == body.shape_id)
            self.assertEqual(len(re_body.text_frame.paragraphs), 2)
            self.assertTrue(re_body.text_frame.paragraphs[1].runs[0].font.bold)
            # verify decimal chart point updated cleanly to 0.85
            re_ch = next(s for s in reopened.slides[1].shapes if s.shape_id == ch_shape.shape_id)
            self.assertAlmostEqual(re_ch.chart.series[0].values[1], 0.85, places=6)

    def test_from_template_layout_name_signed_bar_and_workorder_aliases(self):
        try:
            from pptx import Presentation
        except ImportError as exc:
            self.skipTest(f"python-pptx unavailable: {exc}")

        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()

            tmpl = Presentation()
            tmpl.save(str(inp / "conference_master.pptx"))  # 0 slides -> must stay from_template!
            (inp / "workorder.json").write_text(json.dumps({
                "target_slides": 2,
                "duration_min": 5,
                "template": "conference_master.pptx",
            }), encoding="utf-8")
            (inp / "delta.csv").write_text("Group,Delta\nCtrl,-12.5\nTreat,18.0\n", encoding="utf-8")
            (inp / "paper.md").write_text("Ctrl changed by -12.5% and Treat improved by 18.0%.\n", encoding="utf-8")
            (inp / "case.json").write_text(json.dumps({"case_id": "V71_TMPL"}), encoding="utf-8")

            engine = SCRIPTS / "ppt_engine.py"
            r_init = subprocess.run(
                [sys.executable, "-B", str(engine), "init", "--case", str(inp / "case.json"),
                 "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r_init.returncode, 0, r_init.stdout + r_init.stderr)
            starter = json.loads((work / "deck-spec.starter.json").read_text(encoding="utf-8"))
            self.assertEqual(starter["mode"], "from_template")

            layout_names = [l.name for l in Presentation(str(inp / "conference_master.pptx")).slide_layouts]
            spec = {
                "case_id": "V71_TMPL",
                "mode": "from_template",
                "template_rel": "conference_master.pptx",
                "slide_count_target": 2,
                "time_budget_minutes": 5,
                "slides": [
                    {
                        "slide_number": 1,
                        "layout_name": layout_names[0],
                        "narrative_role": "title",
                        "title": "Signed Bar Study",
                        "bullets": ["Overview of Ctrl vs Treat"],
                        "seconds": 60,
                        "speaker_notes": "Introduce signed delta results.",
                        "source_anchors": [{"source_rel": "paper.md", "locator": "L1", "quote": "Ctrl changed by -12.5%"}],
                    },
                    {
                        "slide_number": 2,
                        "layout_name": layout_names[1],
                        "narrative_role": "results",
                        "title": "Signed Delta Chart",
                        "bullets": ["Ctrl -12.5% vs Treat +18.0%"],
                        "seconds": 180,
                        "chart": {"kind": "column", "source_rel": "delta.csv", "category": "Group", "series": ["Delta"]},
                        "speaker_notes": "Walk through signed deltas.",
                        "source_anchors": [{"source_rel": "paper.md", "locator": "L1", "quote": "Ctrl changed by -12.5% and Treat improved by 18.0%."}],
                    },
                ],
            }
            (work / "deck-spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
            r_build = subprocess.run(
                [sys.executable, "-B", str(engine), "build", "--spec", str(work / "deck-spec.json"),
                 "--index", str(work / "material-index.json"), "--case", str(inp / "case.json"),
                 "--input", str(inp), "--work", str(work), "--output", str(out), "--no-preview"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r_build.returncode, 0, r_build.stdout + r_build.stderr)
            reopened = Presentation(str(out / "presentation.pptx"))
            ch = next(s.chart for s in reopened.slides[1].shapes if s.has_chart)
            self.assertFalse(ch.series[0].invert_if_negative)
            self.assertLess(ch.value_axis.minimum_scale, -12.5)


if __name__ == "__main__":
    unittest.main()
