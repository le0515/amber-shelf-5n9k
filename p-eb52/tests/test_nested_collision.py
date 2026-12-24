import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import svg_series_engine as sse


class TestNestedCollision(unittest.TestCase):
    def test_nested_translate_long_label_collision_resolved(self):
        svg = """<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="720" height="215" viewBox="0 0 720 215">
<defs><symbol id="marker" viewBox="0 0 20 20"><path d="M2 2 H18 V18 H2 Z" fill="#355d76"/></symbol></defs>
<g transform="translate(12 8)"><g transform="translate(4 0)">
<rect id="outline" x="8" y="5" width="660" height="175" fill="none" stroke="#777"/>
<rect id="primary" x="40" y="32" width="92" height="40" fill="#333"/>
<rect id="secondary" x="300" y="32" width="92" height="40" fill="#666"/>
<use id="icon" xlink:href="#marker" x="512" y="38" width="25" height="25"/>
<text id="tag1" x="40" y="109" fill="#333" font-size="14">Feed</text>
<text id="tag2" x="115" y="109" fill="#444" font-size="14">Waste</text>
<text id="tag3" x="505" y="109" fill="#333" font-size="14">Probe</text>
<text id="amount" x="40" y="157" fill="#333" font-size="14">n=31 | 2.5 mL</text>
</g></g></svg>"""
        pal = {"outline": "#254455", "primary": "#006d72", "secondary": "#ca5b2c", "accent": "#b88024", "text": "#153a46"}
        terms = {"Feed": "Input stream", "Waste": "Filtered fraction", "Probe": "Detector"}
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "plate.svg"
            dst = Path(td) / "out.svg"
            src.write_text(svg, encoding="utf-8")
            res = sse.unify_svg_file(src, dst, palette=pal, term_map=terms, font_size=14)
            self.assertEqual(res["terms_replaced"], 3)
            self.assertTrue(len(res["moved_labels"]) >= 1)
            aud = sse.audit_svg_file(dst, palette=pal, term_map=terms, expected_font_size=14)
            self.assertTrue(aud["passed"], aud)


if __name__ == "__main__":
    unittest.main()
