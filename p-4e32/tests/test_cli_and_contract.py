import json
import sys
import tempfile
import unittest
from pathlib import Path

from pptx import Presentation

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import deck_cli


class TestCliAndContract(unittest.TestCase):
    def test_strict_allowed_files_and_open_contract(self):
        with tempfile.TemporaryDirectory() as td:
            inp = Path(td) / "input"
            work = Path(td) / "work"
            out = Path(td) / "output"
            inp.mkdir()
            prs = Presentation()
            s1 = prs.slides.add_slide(prs.slide_layouts[5])
            s1.shapes.title.text = "Old Title 10.0"
            s2 = prs.slides.add_slide(prs.slide_layouts[5])
            s2.shapes.title.text = "Protected Slide"
            prs.save(str(inp / "deck.pptx"))

            (inp / "case.json").write_text(json.dumps({
                "case_id": "SLIDE-STRICT-1",
                "output_contract": {"required_files": ["revised.pptx"], "allowed_files": ["revised.pptx"]},
            }), encoding="utf-8")
            work.mkdir()
            (work / "plan.json").write_text(json.dumps({
                "mode": "edit_existing",
                "starting_deck_rel": "deck.pptx",
                "output_pptx_name": "revised.pptx",
                "patches": [{"op": "replace_text", "slide": 1, "old": "10.0", "new": "12.5"}],
            }), encoding="utf-8")
            self.assertEqual(deck_cli.main(["apply", "--input", str(inp), "--case", str(inp / "case.json"), "--plan", str(work / "plan.json"), "--out", str(out), "--work", str(work)]), 0)
            self.assertEqual(deck_cli.main(["verify", "--input", str(inp), "--case", str(inp / "case.json"), "--out", str(out), "--work", str(work)]), 0)
            self.assertEqual(sorted(p.name for p in out.iterdir()), ["revised.pptx"])


if __name__ == "__main__":
    unittest.main()
