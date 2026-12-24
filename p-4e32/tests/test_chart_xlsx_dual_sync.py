import sys
import tempfile
import unittest
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import deck_qa as dqa
import ooxml_surgical as osurg


class TestChartXlsxDualSync(unittest.TestCase):
    def test_chart_xml_and_embedded_xlsx_stay_synced(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "orig.pptx"
            dst = Path(td) / "edit.pptx"
            prs = Presentation()
            s1 = prs.slides.add_slide(prs.slide_layouts[5])
            cd = CategoryChartData()
            cd.categories = ["Control", "Treated"]
            cd.add_series("Activity", [10.0, 20.0])
            s1.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(1), Inches(6), Inches(4), cd)
            prs.save(str(src))

            osurg.apply_revision_plan(src, {
                "patches": [{
                    "op": "update_chart",
                    "slide": 1,
                    "chart_index": 0,
                    "categories": ["Control", "Treated"],
                    "series": [{"series_index": 0, "name": "Activity", "values": [12.5, 27.5]}],
                }]
            }, dst)
            sync = dqa.verify_chart_xlsx_sync(dst)
            self.assertEqual(sync["charts_checked"], 1)
            self.assertTrue(sync["passed"], sync)
            inv = osurg.inspect_deck(dst)
            self.assertEqual(inv["slides"][0]["charts"][0]["series"][0]["values"], ["12.5", "27.5"])


if __name__ == "__main__":
    unittest.main()
