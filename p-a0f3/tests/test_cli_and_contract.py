import json
import sys
import tempfile
import unittest
from pathlib import Path

from pptx import Presentation
from pptx.util import Inches

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import adapt_cli


class TestCliAndContract(unittest.TestCase):
    def test_strict_allowed_files_zero_hygiene(self):
        with tempfile.TemporaryDirectory() as td:
            inp = Path(td) / "input"
            work = Path(td) / "work"
            out = Path(td) / "output"
            inp.mkdir()
            t = Presentation(); t.slide_width, t.slide_height = Inches(10.0), Inches(7.5); t.save(str(inp / "template.pptx"))
            s = Presentation(); s.slide_width, s.slide_height = Inches(13.333), Inches(7.5)
            sl = s.slides.add_slide(s.slide_layouts[0]); sl.shapes.title.text = "Migrated Cover 42"
            s.save(str(inp / "source.pptx"))
            (inp / "case.json").write_text(json.dumps({
                "case_id": "ADAPT-STRICT-1",
                "output_contract": {"required_files": ["adapted.pptx"], "allowed_files": ["adapted.pptx"]},
            }), encoding="utf-8")
            self.assertEqual(adapt_cli.main(["adapt", "--input", str(inp), "--case", str(inp / "case.json"), "--out", str(out), "--work", str(work)]), 0)
            self.assertEqual(adapt_cli.main(["verify", "--input", str(inp), "--case", str(inp / "case.json"), "--out", str(out), "--work", str(work)]), 0)
            self.assertEqual(sorted(p.name for p in out.iterdir()), ["adapted.pptx"])


if __name__ == "__main__":
    unittest.main()
