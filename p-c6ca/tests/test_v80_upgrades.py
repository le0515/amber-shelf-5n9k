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


def _png_bytes(color=(30, 80, 140), size=(320, 200)) -> bytes:
    try:
        from PIL import Image
    except ImportError as exc:
        raise unittest.SkipTest(f"Pillow unavailable: {exc}")

    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


class TestAcademicSlideEditorV80(unittest.TestCase):
    def test_delete_reorder_untouched_xml_and_version_chain(self):
        try:
            from pptx import Presentation
        except ImportError as exc:
            self.skipTest(f"python-pptx unavailable: {exc}")

        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            work.mkdir()
            out.mkdir()

            prs = Presentation()
            s1 = prs.slides.add_slide(prs.slide_layouts[1])
            s1.shapes.title.text = "Executive Summary"
            body1 = s1.placeholders[1]
            body1.text = "Baseline efficiency is 81.4% under standard load."

            s2 = prs.slides.add_slide(prs.slide_layouts[1])
            s2.shapes.title.text = "Obsolete Draft Page"
            s2.placeholders[1].text = "Deprecated preliminary notes."

            s3 = prs.slides.add_slide(prs.slide_layouts[1])
            s3.shapes.title.text = "Untouched Methods"
            s3.placeholders[1].text = "Fixed experimental setup at 298.15 K."

            prs.save(str(inp / "starting.pptx"))
            (inp / "source.md").write_text(
                "Updated efficiency is 88.9% under standard load. Fixed temperature 298.15 K. Appendix latency 14.2 ms.\n",
                encoding="utf-8",
            )
            (inp / "case.json").write_text(json.dumps({"case_id": "V80_DEL_REORDER"}), encoding="utf-8")
            (inp / "task.md").write_text("Deliver /app/output/presentation.pptx", encoding="utf-8")

            engine = SCRIPTS / "ppt_engine.py"
            r_init = subprocess.run(
                [
                    sys.executable, "-B", str(engine), "init",
                    "--case", str(inp / "case.json"), "--input", str(inp),
                    "--work", str(work), "--output", str(out),
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r_init.returncode, 0, r_init.stdout + r_init.stderr)

            # Edit slide 1, delete slide 2, keep slide 3 untouched, append slide 4, reorder [2, 1, 3]
            # Surviving pre-reorder sequence: [orig1, orig3, appended4] -> after [2, 1, 3]: [orig3, orig1, appended4]
            spec = {
                "case_id": "V80_DEL_REORDER",
                "mode": "edit_existing",
                "starting_deck_rel": "starting.pptx",
                "slide_count_target": 3,
                "slide_order": [2, 1, 3],
                "slides": [
                    {
                        "slide_number": 1,
                        "edit_reason": "Update efficiency to 88.9%",
                        "patches": [{"shape_id": body1.shape_id, "old": "81.4%", "new": "88.9%"}],
                        "source_anchors": [{"source_rel": "source.md", "locator": "L1", "quote": "Updated efficiency is 88.9%"}],
                    },
                    {
                        "slide_number": 2,
                        "action": "delete",
                        "edit_reason": "Remove obsolete draft slide",
                    },
                    {
                        "slide_number": 4,
                        "action": "append",
                        "layout_index": 1,
                        "narrative_role": "appendix",
                        "title": "Latency Appendix",
                        "bullets": ["Measured inference latency is 14.2 ms."],
                        "speaker_notes": "Close with latency benchmarks from the updated run.",
                        "source_anchors": [{"source_rel": "source.md", "locator": "L1", "quote": "Appendix latency 14.2 ms."}],
                    },
                ],
            }
            (work / "deck-spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

            r_build1 = subprocess.run(
                [
                    sys.executable, "-B", str(engine), "build",
                    "--spec", str(work / "deck-spec.json"), "--index", str(work / "material-index.json"),
                    "--case", str(inp / "case.json"), "--input", str(inp),
                    "--work", str(work), "--output", str(out), "--no-preview",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r_build1.returncode, 0, r_build1.stdout + r_build1.stderr)

            reopened = Presentation(str(out / "presentation.pptx"))
            self.assertEqual(len(reopened.slides), 3)
            self.assertEqual(reopened.slides[0].shapes.title.text, "Untouched Methods")
            self.assertEqual(reopened.slides[1].shapes.title.text, "Executive Summary")
            self.assertEqual(reopened.slides[2].shapes.title.text, "Latency Appendix")

            audit = json.loads((out / "page-audit.json").read_text(encoding="utf-8"))
            self.assertTrue(audit["pages"][0].get("untouched_xml"), audit["pages"][0])
            ledger = json.loads((out / "slide-diff-ledger.json").read_text(encoding="utf-8"))
            self.assertTrue(all(d.get("reopened_verified") is True for d in ledger if d["action"] != "added_slide"), ledger)

            # Verify v8 artifacts: versions/, change_log.md, reproduce.sh, content_map.json, template_integrity.json
            self.assertTrue((out / "versions" / "v0_start.pptx").is_file())
            self.assertTrue((out / "versions" / "v1.pptx").is_file())
            self.assertTrue((out / "change_log.md").is_file())
            self.assertTrue((out / "reproduce.sh").is_file())
            cmap = json.loads((out / "content_map.json").read_text(encoding="utf-8"))
            self.assertEqual(cmap["unsupported_by_slide"], [], cmap)
            self.assertGreaterEqual(cmap["grounding_ratio"], 0.99)
            integ = json.loads((out / "template_integrity.json").read_text(encoding="utf-8"))
            self.assertTrue(integ["all_slides_have_layout_rel"])
            self.assertTrue(integ["template_parts_byte_identical"])

            # Verify standalone verifier passes even after v8 post-build files
            r_ver = subprocess.run(
                [sys.executable, "-B", str(out / "verify_pptx_deck.py"), str(out), str(inp)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r_ver.returncode, 0, r_ver.stdout + r_ver.stderr)
            self.assertIn("VERIFY PASS", r_ver.stdout)

            # Rebuild once more -> version chain increments to v2.pptx
            r_build2 = subprocess.run(
                [
                    sys.executable, "-B", str(engine), "build",
                    "--spec", str(work / "deck-spec.json"), "--index", str(work / "material-index.json"),
                    "--case", str(inp / "case.json"), "--input", str(inp),
                    "--work", str(work), "--output", str(out), "--no-preview",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r_build2.returncode, 0, r_build2.stdout + r_build2.stderr)
            self.assertTrue((out / "versions" / "v2.pptx").is_file())
            clog = (out / "change_log.md").read_text(encoding="utf-8")
            self.assertIn("## v1", clog)
            self.assertIn("## v2", clog)

    def test_auto_crop_pdf_figure_id_and_unsupported_number_detection(self):
        try:
            from pptx import Presentation
        except ImportError as exc:
            self.skipTest(f"python-pptx unavailable: {exc}")
        from ooxml_core import try_import_pymupdf

        fitz = try_import_pymupdf()
        if fitz is None:
            self.skipTest("PyMuPDF unavailable")

        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            work.mkdir()
            out.mkdir()

            # Create a real paper PDF with embedded image + caption
            doc = fitz.open()
            pg = doc.new_page(width=595, height=842)
            pg.insert_image(fitz.Rect(72, 90, 480, 340), stream=_png_bytes((20, 110, 170), (408, 250)))
            pg.insert_text((72, 365), "Fig. 1: Catalytic conversion reaches 94.6% at 320 K.", fontsize=11)
            pg.insert_text((72, 410), "Reaction selectivity stayed at 91.8% across 500 cycles.", fontsize=11)
            doc.save(str(inp / "paper.pdf"))
            doc.close()

            tmpl = Presentation()
            tmpl.save(str(inp / "template.pptx"))
            (inp / "case.json").write_text(json.dumps({"case_id": "V80_FIG_PROV"}), encoding="utf-8")

            engine = SCRIPTS / "ppt_engine.py"
            r_init = subprocess.run(
                [
                    sys.executable, "-B", str(engine), "init",
                    "--case", str(inp / "case.json"), "--input", str(inp),
                    "--work", str(work), "--output", str(out),
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r_init.returncode, 0, r_init.stdout + r_init.stderr)
            m_idx = json.loads((work / "material-index.json").read_text(encoding="utf-8"))
            self.assertGreaterEqual(m_idx.get("auto_figures_count", 0), 1, m_idx)
            fid = m_idx["auto_figures"][0]["figure_id"]
            self.assertTrue((work / "auto_figures" / f"{fid}.png").is_file())

            spec = {
                "case_id": "V80_FIG_PROV",
                "mode": "from_template",
                "template_rel": "template.pptx",
                "audience": "Catalysis reviewers",
                "time_budget_minutes": 4,
                "slide_count_target": 2,
                "slides": [
                    {
                        "slide_number": 1,
                        "layout_index": 0,
                        "narrative_role": "title",
                        "title": "High-Selectivity Catalysis Study",
                        "bullets": ["BUCT Catalysis Lab"],
                        "seconds": 60,
                        "speaker_notes": "Introduce the catalytic conversion problem and main takeaway.",
                        "source_anchors": [{"source_rel": "paper.pdf", "locator": "p1", "quote": "Catalytic conversion reaches 94.6%"}],
                    },
                    {
                        "slide_number": 2,
                        "layout_index": 1,
                        "narrative_role": "results",
                        "title": "Conversion Performance",
                        "bullets": ["Measured conversion 94.6% at 320 K.", "Hypothetical unbacked target 77.7%."],
                        "figure_id": fid,
                        "seconds": 120,
                        "speaker_notes": "Walk through Figure 1 showing selectivity 91.8% across cycles.",
                        "source_anchors": [{"source_rel": "paper.pdf", "locator": "p1", "quote": "selectivity stayed at 91.8%"}],
                    },
                ],
            }
            (work / "deck-spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

            r_build = subprocess.run(
                [
                    sys.executable, "-B", str(engine), "build",
                    "--spec", str(work / "deck-spec.json"), "--index", str(work / "material-index.json"),
                    "--case", str(inp / "case.json"), "--input", str(inp),
                    "--work", str(work), "--output", str(out), "--no-preview",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r_build.returncode, 0, r_build.stdout + r_build.stderr)

            # Picture resolved from figure_id was embedded without AR distortion & zero autofit
            reopened = Presentation(str(out / "presentation.pptx"))
            pics = [sh for sh in reopened.slides[1].shapes if sh.shape_type == 13]
            self.assertGreaterEqual(len(pics), 1)
            integ = json.loads((out / "template_integrity.json").read_text(encoding="utf-8"))
            self.assertTrue(integ["autofit_free"], integ)
            self.assertEqual(integ["picture_aspect_ratio_issues"], [], integ)
            self.assertTrue(integ["template_parts_byte_identical"], integ)

            # Numeric provenance detects 94.6 & 91.8 as grounded and 77.7 as unsupported
            cmap = json.loads((out / "content_map.json").read_text(encoding="utf-8"))
            s2_entry = cmap["slides"][1]
            self.assertIn("94.6", s2_entry["grounded_numbers"])
            self.assertIn("77.7", s2_entry["unsupported_numbers"])


if __name__ == "__main__":
    unittest.main()
