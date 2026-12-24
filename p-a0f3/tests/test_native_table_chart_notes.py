import sys
import tempfile
import unittest
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import adapt_qa as aqa
import template_migrate as tm


class TestNativeTableChartNotes(unittest.TestCase):
    def test_native_table_chart_and_notes_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            tpl = Path(td) / "tpl.pptx"
            src = Path(td) / "src.pptx"
            out = Path(td) / "out.pptx"
            t = Presentation(); t.slide_width, t.slide_height = Inches(10.0), Inches(7.5); t.save(str(tpl))

            s = Presentation(); s.slide_width, s.slide_height = Inches(13.333), Inches(7.5)
            sl = s.slides.add_slide(s.slide_layouts[5])
            sl.shapes.title.text = "Experimental Yield 84.5%"
            tbl = sl.shapes.add_table(2, 2, Inches(0.5), Inches(1.4), Inches(4.8), Inches(1.6)).table
            tbl.cell(0, 0).text = "Cat"; tbl.cell(0, 1).text = "Yield"
            tbl.cell(1, 0).text = "Co3O4"; tbl.cell(1, 1).text = "84.5%"
            cd = CategoryChartData(); cd.categories = ["A", "B"]; cd.add_series("Yield", [60.0, 84.5])
            sl.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(6.0), Inches(1.4), Inches(6.0), Inches(4.4), cd)
            sl.notes_slide.notes_text_frame.text = "Notes preserved verbatim 84.5%."
            s.save(str(src))

            meta = tm.migrate_deck(tpl, src, out)
            self.assertEqual(meta["tables_migrated"], 1)
            self.assertEqual(meta["charts_migrated"], 1)
            self.assertEqual(meta["notes_migrated"], 1)
            cp = aqa.verify_content_preservation(src, out)
            self.assertTrue(cp["passed"], cp)
            self.assertEqual(cp["charts_checked"], 1)


if __name__ == "__main__":
    unittest.main()
