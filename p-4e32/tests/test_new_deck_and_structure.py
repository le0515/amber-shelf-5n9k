import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import deck_qa as dqa
import ooxml_surgical as osurg


class TestNewDeckAndStructure(unittest.TestCase):
    def test_create_new_deck_autofit_free_and_chart_synced(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "new.pptx"
            plan = {
                "mode": "create_new",
                "slides": [
                    {"layout_index": 0, "title": "Photocatalytic CO2 Reduction", "bullets": ["Clean summary"], "speaker_notes": "Opening."},
                    {
                        "layout_index": 1,
                        "title": "Quantitative Conversion Results",
                        "bullets": ["Catalyst B improves yield by 35%"],
                        "table": {"headers": ["Catalyst", "Yield", "Selectivity", "Cycles"], "rows": [["A", "40%", "81%", "5"], ["B", "54%", "92%", "10"]]},
                        "chart": {"type": "bar", "categories": ["A", "B"], "series": [{"name": "Yield", "values": [40, 54]}]},
                        "speaker_notes": "Discuss yield and selectivity.",
                    },
                ],
            }
            meta = osurg.build_new_deck(plan, out)
            self.assertEqual(meta["slide_count"], 2)
            self.assertTrue(dqa.verify_autofit_and_cover(out, case_id="INTERNAL_CASE_99")["passed"])
            self.assertTrue(dqa.verify_chart_xlsx_sync(out)["passed"])

            # Test slide reorder
            reord = Path(td) / "reord.pptx"
            osurg.apply_revision_plan(out, {"patches": [], "reorder_slides": [2, 1]}, reord)
            inv = osurg.inspect_deck(reord)
            self.assertIn("Quantitative", inv["slides"][0]["shapes"][0]["text"])


if __name__ == "__main__":
    unittest.main()
