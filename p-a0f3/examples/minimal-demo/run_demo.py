#!/usr/bin/env python3
"""Minimal self-contained demo for slide-template-adapter v10.0.0."""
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


def _make_demo_files(inp: Path) -> None:
    # Target 4:3 template
    tpl = Presentation()
    tpl.slide_width = Inches(10.0)
    tpl.slide_height = Inches(7.5)
    tpl.save(str(inp / "target_template.pptx"))

    # Source 16:9 deck with title, table, native chart, and notes
    src = Presentation()
    src.slide_width = Inches(13.333)
    src.slide_height = Inches(7.5)
    s1 = src.slides.add_slide(src.slide_layouts[0])
    s1.shapes.title.text = "Electrocatalyst Durability Overview"
    s1.notes_slide.notes_text_frame.text = "Opening note."
    s2 = src.slides.add_slide(src.slide_layouts[5])
    s2.shapes.title.text = "Performance Across 3 Cycles"
    tbl = s2.shapes.add_table(2, 2, Inches(0.6), Inches(1.4), Inches(5.0), Inches(1.5)).table
    tbl.cell(0, 0).text = "Sample"; tbl.cell(0, 1).text = "Efficiency"
    tbl.cell(1, 0).text = "NiFe"; tbl.cell(1, 1).text = "94.2%"
    cd = CategoryChartData()
    cd.categories = ["C1", "C2", "C3"]
    cd.add_series("Retention", [98.0, 96.5, 94.2])
    s2.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(6.2), Inches(1.4), Inches(6.2), Inches(4.5), cd)
    s2.notes_slide.notes_text_frame.text = "NiFe retained 94.2%."
    src.save(str(inp / "source_deck.pptx"))


def main() -> int:
    cli = ROOT / "scripts" / "adapt_cli.py"
    with tempfile.TemporaryDirectory(prefix="adapt-demo-") as td:
        inp = Path(td) / "input"
        work = Path(td) / "work"
        out = Path(td) / "output"
        inp.mkdir()
        _make_demo_files(inp)
        (inp / "case.json").write_text(json.dumps({
            "case_id": "DEMO-ADAPT-01",
            "output_contract": {"required_files": ["adapted.pptx"]},
        }), encoding="utf-8")
        subprocess.run([sys.executable, "-B", str(cli), "inspect", "--input", str(inp), "--case", str(inp / "case.json"), "--out", str(work / "inv.json")], check=True)
        subprocess.run([sys.executable, "-B", str(cli), "adapt", "--input", str(inp), "--case", str(inp / "case.json"), "--out", str(out), "--work", str(work)], check=True)
        subprocess.run([sys.executable, "-B", str(cli), "verify", "--input", str(inp), "--case", str(inp / "case.json"), "--out", str(out), "--work", str(work)], check=True)
        print("Q10 DEMO PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
