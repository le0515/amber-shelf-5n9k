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


def _png_bytes(color=(35, 95, 160), size=(360, 220)) -> bytes:
    try:
        from PIL import Image
    except ImportError as exc:
        raise unittest.SkipTest(f"Pillow unavailable: {exc}")
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


class TestSlideTemplateAdapterV80(unittest.TestCase):
    def test_autofit_stripped_ooxml_integrity_and_version_chain_on_migration(self):
        try:
            from pptx import Presentation
            from pptx.oxml.xmlchemy import OxmlElement
            from pptx.util import Inches
        except ImportError as exc:
            self.skipTest(f"python-pptx unavailable: {exc}")

        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            work.mkdir()
            out.mkdir()

            tmpl = Presentation()
            tmpl.slide_width = Inches(13.333)
            tmpl.slide_height = Inches(7.5)
            tmpl.save(str(inp / "target_template.pptx"))

            # Source deck explicitly embeds <a:normAutofit> to test zero-autofit stripping
            src = Presentation()
            src.slide_width = Inches(10.0)
            src.slide_height = Inches(7.5)
            s1 = src.slides.add_slide(src.slide_layouts[0])
            s1.shapes.title.text = "Membrane Separation Study"
            s1.placeholders[1].text = "BUCT Membrane Lab"
            s2 = src.slides.add_slide(src.slide_layouts[1])
            s2.shapes.title.text = "Permeance Metrics"
            b2 = s2.placeholders[1]
            b2.text = "Water permeance reached 48.5 LMH/bar with 99.2% salt rejection."
            body_pr = b2.text_frame._txBody.find("{http://schemas.openxmlformats.org/drawingml/2006/main}bodyPr")
            if body_pr is not None:
                body_pr.append(OxmlElement("a:normAutofit"))
            src.save(str(inp / "starting.pptx"))

            (inp / "case.json").write_text(json.dumps({"case_id": "V80_ADAPT_AF"}), encoding="utf-8")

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

            spec = {
                "case_id": "V80_ADAPT_AF",
                "mode": "from_template",
                "template_rel": "target_template.pptx",
                "starting_deck_rel": "starting.pptx",
                "slides": [],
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

            integ = json.loads((out / "template_integrity.json").read_text(encoding="utf-8"))
            self.assertTrue(integ["autofit_free"], integ)
            self.assertEqual(integ["autofit_hits"], [])
            self.assertTrue(integ["all_slides_have_layout_rel"])
            self.assertTrue(integ["template_parts_byte_identical"])
            self.assertEqual(integ["picture_aspect_ratio_issues"], [])

            ind = json.loads((out / "independent_audit.json").read_text(encoding="utf-8"))
            self.assertEqual(ind["status"], "PASS", ind)

            cmap = json.loads((out / "content_map.json").read_text(encoding="utf-8"))
            self.assertEqual(cmap["unsupported_by_slide"], [], cmap)
            self.assertIn("48.5", cmap["slides"][1]["grounded_numbers"])
            self.assertIn("99.2", cmap["slides"][1]["grounded_numbers"])

            self.assertTrue((out / "versions" / "v0_start.pptx").is_file())
            self.assertTrue((out / "versions" / "v1.pptx").is_file())
            self.assertTrue((out / "change_log.md").is_file())
            self.assertTrue((out / "reproduce.sh").is_file())

            r_ver = subprocess.run(
                [sys.executable, "-B", str(out / "verify_pptx_deck.py"), str(out), str(inp)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r_ver.returncode, 0, r_ver.stdout + r_ver.stderr)
            self.assertIn("VERIFY PASS", r_ver.stdout)

    def test_auto_crop_pdf_figure_id_and_numeric_provenance_from_paper(self):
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

            doc = fitz.open()
            pg = doc.new_page(width=595, height=842)
            pg.insert_image(fitz.Rect(72, 100, 490, 350), stream=_png_bytes((40, 120, 80), (418, 250)))
            pg.insert_text((72, 375), "Fig. 1: Electrolysis Faradaic efficiency reaches 96.4% at 150 mA.", fontsize=11)
            doc.save(str(inp / "paper.pdf"))
            doc.close()

            tmpl = Presentation()
            tmpl.save(str(inp / "target_template.pptx"))
            (inp / "case.json").write_text(json.dumps({"case_id": "V80_PAPER_FIG"}), encoding="utf-8")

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
                "case_id": "V80_PAPER_FIG",
                "mode": "from_template",
                "template_rel": "target_template.pptx",
                "audience": "Electrochemistry reviewers",
                "time_budget_minutes": 4,
                "slide_count_target": 2,
                "slides": [
                    {
                        "slide_number": 1,
                        "layout_index": 0,
                        "narrative_role": "title",
                        "title": "High-Efficiency Electrolysis Catalysis",
                        "bullets": ["BUCT Electrochemistry Lab"],
                        "seconds": 60,
                        "speaker_notes": "Frame the electrocatalysis motivation and primary benchmark.",
                        "source_anchors": [{"source_rel": "paper.pdf", "locator": "p1", "quote": "Faradaic efficiency reaches 96.4%"}],
                    },
                    {
                        "slide_number": 2,
                        "layout_index": 1,
                        "narrative_role": "results",
                        "title": "Faradaic Efficiency vs Current",
                        "bullets": ["Achieved 96.4% efficiency at 150 mA.", "Unverified stretch target 55.5%."],
                        "figure_id": fid,
                        "seconds": 120,
                        "speaker_notes": "Discuss Figure 1 stability across operating current density.",
                        "source_anchors": [{"source_rel": "paper.pdf", "locator": "p1", "quote": "150 mA"}],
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

            reopened = Presentation(str(out / "presentation.pptx"))
            pics = [sh for sh in reopened.slides[1].shapes if sh.shape_type == 13]
            self.assertGreaterEqual(len(pics), 1)
            integ = json.loads((out / "template_integrity.json").read_text(encoding="utf-8"))
            self.assertTrue(integ["autofit_free"], integ)
            self.assertEqual(integ["picture_aspect_ratio_issues"], [], integ)
            self.assertTrue(integ["template_parts_byte_identical"], integ)

            cmap = json.loads((out / "content_map.json").read_text(encoding="utf-8"))
            self.assertIn("96.4", cmap["slides"][1]["grounded_numbers"])
            self.assertIn("55.5", cmap["slides"][1]["unsupported_numbers"])


if __name__ == "__main__":
    unittest.main()
