#!/usr/bin/env python3
"""Minimal self-contained demo for academic-slide-editor v10.0.0."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches

ROOT = Path(__file__).resolve().parents[2]


def _make_sample_deck(path: Path) -> None:
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    # Slide 1 (untouched cover)
    s1 = prs.slides.add_slide(prs.slide_layouts[0])
    s1.shapes.title.text = "Catalytic Stability Study"
    # Slide 2 (target slide with text + table + chart + notes)
    s2 = prs.slides.add_slide(prs.slide_layouts[5])
    s2.shapes.title.text = "Yield reached 42.0% under standard test"
    tbl = s2.shapes.add_table(2, 2, Inches(0.6), Inches(1.5), Inches(5.0), Inches(1.5)).table
    tbl.cell(0, 0).text = "Condition"
    tbl.cell(0, 1).text = "Yield"
    tbl.cell(1, 0).text = "Catalyst A"
    tbl.cell(1, 1).text = "42.0%"
    cd = CategoryChartData()
    cd.categories = ["CatA", "CatB"]
    cd.add_series("Yield", [42.0, 58.0])
    s2.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(6.2), Inches(1.5), Inches(6.0), Inches(4.2), cd)
    s2.notes_slide.notes_text_frame.text = "Speaker note: Catalyst A reached 42.0%."
    # Slide 3 (archived untouched slide with identical number 42.0%)
    s3 = prs.slides.add_slide(prs.slide_layouts[5])
    s3.shapes.title.text = "Archived 2024 Cohort: 42.0%"
    prs.save(str(path))


def main() -> int:
    cli = ROOT / "scripts" / "deck_cli.py"
    with tempfile.TemporaryDirectory(prefix="slide-demo-") as td:
        inp = Path(td) / "input"
        work = Path(td) / "work"
        out = Path(td) / "output"
        inp.mkdir()
        _make_sample_deck(inp / "starting.pptx")
        (inp / "case.json").write_text(json.dumps({
            "case_id": "DEMO-SLIDE-01",
            "output_contract": {"required_files": ["revised.pptx"]},
        }), encoding="utf-8")
        subprocess.run([sys.executable, "-B", str(cli), "inspect", "--input", str(inp), "--case", str(inp / "case.json"), "--out", str(work / "inv.json")], check=True)
        plan = {
            "mode": "edit_existing",
            "starting_deck_rel": "starting.pptx",
            "output_pptx_name": "revised.pptx",
            "patches": [
                {"op": "replace_text", "slide": 2, "old": "42.0%", "new": "46.5%"},
                {"op": "set_table_cell", "slide": 2, "table_index": 0, "row": 1, "col": 1, "text": "46.5%"},
                {"op": "update_chart", "slide": 2, "chart_index": 0, "series": [{"series_index": 0, "values": [46.5, 58.0]}]},
                {"op": "replace_notes", "slide": 2, "old": "42.0%", "new": "46.5%"},
            ],
        }
        (work / "plan.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")
        subprocess.run([sys.executable, "-B", str(cli), "apply", "--input", str(inp), "--case", str(inp / "case.json"), "--plan", str(work / "plan.json"), "--out", str(out), "--work", str(work)], check=True)
        subprocess.run([sys.executable, "-B", str(cli), "verify", "--input", str(inp), "--case", str(inp / "case.json"), "--out", str(out), "--work", str(work)], check=True)
        print("Q09 DEMO PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
