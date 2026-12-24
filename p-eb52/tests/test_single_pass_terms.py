import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import svg_color_style as scs


class TestSinglePassTerms(unittest.TestCase):
    def test_single_pass_prevents_chained_double_replacement(self):
        tmap = {"Feed": "Stream", "Stream": "Output"}
        out, cnt = scs.replace_terms_single_pass("Feed -> Stream", tmap)
        self.assertEqual(out, "Stream -> Output")
        self.assertEqual(cnt, 2)

    def test_terms_csv_reversed_headers_and_multi_aliases(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "terms.csv"
            p.write_text("canonical,aliases\nInput stream,Feed;Inlet|RawFeed\nDetector,Probe\n", encoding="utf-8")
            m = scs.load_terms_map(p)
            self.assertEqual(m["Feed"], "Input stream")
            self.assertEqual(m["Inlet"], "Input stream")
            self.assertEqual(m["RawFeed"], "Input stream")
            self.assertEqual(m["Probe"], "Detector")


if __name__ == "__main__":
    unittest.main()
