import sys
import tempfile
import unittest
from pathlib import Path

from pptx import Presentation
from pptx.util import Inches

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import deck_qa as dqa
import ooxml_surgical as osurg


class TestTableAndNotesSync(unittest.TestCase):
    def test_table_cell_and_notes_update_only_target_slide(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "orig.pptx"
            dst = Path(td) / "edit.pptx"
            prs = Presentation()
            s1 = prs.slides.add_slide(prs.slide_layouts[5])
            s1.shapes.title.text = "Intro"
            s1.notes_slide.notes_text_frame.text = "Intro notes stay untouched"
            s2 = prs.slides.add_slide(prs.slide_layouts[5])
            tbl = s2.shapes.add_table(2, 2, Inches(1), Inches(1), Inches(5), Inches(1.5)).table
            tbl.cell(0, 0).text = "Metric"; tbl.cell(0, 1).text = "Value"
            tbl.cell(1, 0).text = "RMSE"; tbl.cell(1, 1).text = "3.40"
            s2.notes_slide.notes_text_frame.text = "Preliminary RMSE was 3.40."
            prs.save(str(src))

            meta = osurg.apply_revision_plan(src, {
                "patches": [
                    {"op": "set_table_cell", "slide": 2, "table_index": 0, "row": 1, "col": 1, "text": "2.85"},
                    {"op": "replace_notes", "slide": 2, "old": "3.40", "new": "2.85"},
                ]
            }, dst)
            self.assertTrue(dqa.verify_untouched_zero_drift(src, dst, meta["touched_slides"])["passed"])
            inv = osurg.inspect_deck(dst)
            self.assertEqual(inv["slides"][1]["tables"][0]["cells"][1][1], "2.85")
            self.assertIn("2.85", inv["slides"][1]["notes_text"])
            self.assertIn("untouched", inv["slides"][0]["notes_text"])


if __name__ == "__main__":
    unittest.main()
