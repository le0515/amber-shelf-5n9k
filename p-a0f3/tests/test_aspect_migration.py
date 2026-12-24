import sys
import tempfile
import unittest
from pathlib import Path

from pptx import Presentation
from pptx.util import Inches

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import adapt_qa as aqa
import template_migrate as tm


class TestAspectMigration(unittest.TestCase):
    def test_widescreen_to_standard_and_3x2(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "wide.pptx"
            tpl43 = Path(td) / "tpl43.pptx"
            tpl32 = Path(td) / "tpl32.pptx"
            out43 = Path(td) / "out43.pptx"
            out32 = Path(td) / "out32.pptx"

            p = Presentation()
            p.slide_width, p.slide_height = Inches(13.333), Inches(7.5)
            s = p.slides.add_slide(p.slide_layouts[0])
            s.shapes.title.text = "Long Academic Study Title Measuring 125.4 mW Stability"
            p.save(str(src))

            for w, h, tp, op in [(10.0, 7.5, tpl43, out43), (11.25, 7.5, tpl32, out32)]:
                t = Presentation()
                t.slide_width, t.slide_height = Inches(w), Inches(h)
                t.save(str(tp))
                meta = tm.migrate_deck(tp, src, op)
                self.assertEqual(meta["slides_migrated"], 1)
                self.assertTrue(aqa.verify_template_integrity(tp, op)["passed"])
                self.assertTrue(aqa.verify_content_preservation(src, op)["passed"])
                res_p = Presentation(str(op))
                self.assertEqual(res_p.slide_width, Inches(w))
                self.assertEqual(res_p.slide_height, Inches(h))


if __name__ == "__main__":
    unittest.main()
