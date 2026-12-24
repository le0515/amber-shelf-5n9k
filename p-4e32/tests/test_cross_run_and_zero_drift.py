import sys
import tempfile
import unittest
from pathlib import Path

from pptx import Presentation
from pptx.util import Inches, Pt

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import deck_qa as dqa
import ooxml_surgical as osurg


class TestCrossRunAndZeroDrift(unittest.TestCase):
    def test_cross_run_replacement_preserves_formatting_and_untouched_sha(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "orig.pptx"
            dst = Path(td) / "edit.pptx"
            prs = Presentation()
            s1 = prs.slides.add_slide(prs.slide_layouts[5])
            s1.shapes.title.text = "Untouched Cover 88.0%"
            s2 = prs.slides.add_slide(prs.slide_layouts[5])
            tb = s2.shapes.add_textbox(Inches(1), Inches(1), Inches(6), Inches(1.5))
            p = tb.text_frame.paragraphs[0]
            r1 = p.add_run(); r1.text = "Accuracy = 8"; r1.font.bold = True; r1.font.size = Pt(18)
            r2 = p.add_run(); r2.text = "8.0%"; r2.font.italic = True; r2.font.size = Pt(18)
            s3 = prs.slides.add_slide(prs.slide_layouts[5])
            s3.shapes.title.text = "Archived Slide 88.0%"
            prs.save(str(src))

            meta = osurg.apply_revision_plan(src, {
                "patches": [{"op": "replace_text", "slide": 2, "old": "88.0%", "new": "91.5%"}]
            }, dst)
            self.assertEqual(meta["touched_slides"], [2])
            self.assertEqual(meta["untouched_slides"], [1, 3])
            zd = dqa.verify_untouched_zero_drift(src, dst, meta["touched_slides"])
            self.assertTrue(zd["passed"], zd)

            inv = osurg.inspect_deck(dst)
            self.assertIn("88.0%", inv["slides"][0]["shapes"][0]["text"])
            self.assertIn("91.5%", inv["slides"][1]["shapes"][1]["text"])
            self.assertIn("88.0%", inv["slides"][2]["shapes"][0]["text"])


if __name__ == "__main__":
    unittest.main()
