import sys
import tempfile
import unittest
from pathlib import Path

from pptx import Presentation
from pptx.util import Inches

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import adapt_qa as aqa
import template_migrate as tm


class TestTemplateByteLock(unittest.TestCase):
    def test_template_masters_layouts_themes_byte_identical(self):
        with tempfile.TemporaryDirectory() as td:
            tpl = Path(td) / "tpl.pptx"
            src = Path(td) / "src.pptx"
            out = Path(td) / "out.pptx"
            t = Presentation()
            t.slide_width, t.slide_height = Inches(10.0), Inches(7.5)
            # Add a sample slide inside template to confirm it gets cleared cleanly
            sl = t.slides.add_slide(t.slide_layouts[0])
            sl.shapes.title.text = "Template Dummy Slide"
            t.save(str(tpl))

            s = Presentation()
            s.slide_width, s.slide_height = Inches(13.333), Inches(7.5)
            s1 = s.slides.add_slide(s.slide_layouts[0])
            s1.shapes.title.text = "Real Slide 1"
            s2 = s.slides.add_slide(s.slide_layouts[5])
            s2.shapes.title.text = "Real Slide 2"
            s.save(str(src))

            tm.migrate_deck(tpl, src, out)
            ti = aqa.verify_template_integrity(tpl, out)
            self.assertTrue(ti["template_parts_byte_identical"], ti)
            self.assertTrue(ti["autofit_free"], ti)
            self.assertEqual(ti["empty_placeholders"], 0, ti)
            self.assertTrue(ti["all_slides_have_layout_rel"], ti)
            self.assertEqual(len(Presentation(str(out)).slides), 2)


if __name__ == "__main__":
    unittest.main()
