import sys
import tempfile
import unittest
from pathlib import Path
from lxml import etree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import svg_series_engine as sse


class TestSymbolAndMarker(unittest.TestCase):
    def test_symbol_protected_marker_synced_and_style_inlined(self):
        svg = """<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="400" height="160" viewBox="0 0 400 160">
<style>#primary { fill: coral; }</style>
<defs>
  <symbol id="ico" viewBox="0 0 20 20"><path d="M2 2 H18 V18 H2 Z" fill="#123456"/></symbol>
  <marker id="arr" viewBox="0 0 10 10" refX="5" refY="5"><path d="M0 0 L10 5 L0 10 Z" fill="gray"/></marker>
</defs>
<rect id="outline" x="5" y="5" width="390" height="150" fill="none" stroke="gray"/>
<rect id="primary" x="20" y="20" width="60" height="30"/>
<use id="u1" xlink:href="#ico" x="200" y="20" width="24" height="24"/>
<text id="amount" x="20" y="120" fill="#222" font-size="14">n=18 | 3.5 mL</text>
</svg>"""
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "in.svg"
            dst = Path(td) / "out.svg"
            src.write_text(svg, encoding="utf-8")
            pal = {"outline": "#254455", "primary": "#006d72", "secondary": "#ca5b2c", "accent": "#b88024", "text": "#153a46"}
            res = sse.unify_svg_file(src, dst, palette=pal, term_map={}, font_size=14)
            self.assertEqual(res["style_blocks_removed"], 1)
            self.assertEqual(res["markers_updated"], 1)
            self.assertTrue(res["scientific_tokens_preserved"])
            root = etree.fromstring(dst.read_bytes())
            # Symbol internal fill #123456 untouched
            sym_path = root.find(f".//{{{sse.SVG_NS}}}symbol/{{{sse.SVG_NS}}}path")
            self.assertEqual(sym_path.get("fill"), "#123456")
            # Marker synced to accent
            mk_path = root.find(f".//{{{sse.SVG_NS}}}marker/{{{sse.SVG_NS}}}path")
            self.assertEqual(mk_path.get("fill"), "#b88024")
            # Primary styled
            prim = root.find(f".//{{{sse.SVG_NS}}}rect[@id='primary']")
            self.assertEqual(prim.get("fill"), "#006d72")


if __name__ == "__main__":
    unittest.main()
