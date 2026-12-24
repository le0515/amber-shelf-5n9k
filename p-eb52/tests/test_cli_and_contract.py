import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import svg_series_cli


class TestCliAndContract(unittest.TestCase):
    def test_strict_allowed_files_zero_hygiene(self):
        svg = """<svg xmlns="http://www.w3.org/2000/svg" width="500" height="180" viewBox="0 0 500 180">
<rect id="outline" x="10" y="10" width="480" height="160" fill="none" stroke="#888"/>
<rect id="primary" x="30" y="30" width="80" height="35" fill="#444"/>
<text id="tag1" x="30" y="100" fill="#222" font-size="12">Feed</text>
<text id="amount" x="30" y="140" fill="#222" font-size="12">n=12 | 5 mL</text>
</svg>"""
        with tempfile.TemporaryDirectory() as td:
            inp = Path(td) / "input"
            work = Path(td) / "work"
            out = Path(td) / "output"
            inp.mkdir()
            (inp / "plate-a.svg").write_text(svg, encoding="utf-8")
            (inp / "design.json").write_text(json.dumps({
                "palette": {"outline": "#254455", "primary": "#006d72", "secondary": "#ca5b2c", "accent": "#b88024", "text": "#153a46"},
                "terms": {"Feed": "Input stream"},
                "font_size": 14,
                "figures": ["plate-a.svg"],
            }), encoding="utf-8")
            (inp / "case.json").write_text(json.dumps({
                "case_id": "SVG-STRICT-1",
                "output_contract": {"required_files": ["plate-a.svg"], "allowed_files": ["plate-a.svg"]},
            }), encoding="utf-8")
            self.assertEqual(svg_series_cli.main(["unify", "--input", str(inp), "--case", str(inp / "case.json"), "--out", str(out), "--work", str(work)]), 0)
            self.assertEqual(svg_series_cli.main(["verify", "--input", str(inp), "--case", str(inp / "case.json"), "--out", str(out), "--work", str(work)]), 0)
            self.assertEqual(sorted(p.name for p in out.iterdir()), ["plate-a.svg"])


if __name__ == "__main__":
    unittest.main()
