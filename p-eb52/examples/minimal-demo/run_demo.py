#!/usr/bin/env python3
"""Minimal self-contained demo for figure-series-style-unifier v10.0.0."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

SAMPLE_SVG = """<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="720" height="215" viewBox="0 0 720 215">
<defs>
  <symbol id="marker" viewBox="0 0 20 20"><path d="M2 2 H18 V18 H2 Z" fill="#355d76"/></symbol>
  <marker id="arrowHead" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0 0 L10 5 L0 10 Z" fill="gray"/></marker>
</defs>
<g transform="translate(12 8)"><g transform="translate(4 0)">
  <rect id="outline" x="8" y="5" width="660" height="175" fill="none" stroke="dimgray"/>
  <rect id="primary" x="40" y="32" width="92" height="40" fill="steelblue"/>
  <rect id="secondary" x="300" y="32" width="92" height="40" fill="coral"/>
  <path id="accent" d="M150 50 L265 50" stroke="slategray" fill="none" marker-end="url(#arrowHead)"/>
  <use id="icon" xlink:href="#marker" x="512" y="38" width="25" height="25"/>
  <text id="tag1" x="40" y="109" fill="#333" font-size="14">Feed</text>
  <text id="tag2" x="115" y="109" fill="#444" font-size="14">Waste</text>
  <text id="tag3" x="505" y="109" fill="#333" font-size="14">Probe</text>
  <text id="amount" x="40" y="157" fill="#333" font-size="14">n=24 | 2.5 mL</text>
</g></g></svg>
"""


def main() -> int:
    cli = ROOT / "scripts" / "svg_series_cli.py"
    with tempfile.TemporaryDirectory(prefix="svg-demo-") as td:
        inp = Path(td) / "input"
        work = Path(td) / "work"
        out = Path(td) / "output"
        inp.mkdir()
        (inp / "plate-a.svg").write_text(SAMPLE_SVG, encoding="utf-8")
        (inp / "plate-b.svg").write_text(SAMPLE_SVG.replace("n=24", "n=25"), encoding="utf-8")
        (inp / "design.json").write_text(json.dumps({
            "palette": {"outline": "#254455", "primary": "#006d72", "secondary": "#ca5b2c", "accent": "#b88024", "text": "#153a46"},
            "terms": {"Feed": "Input stream", "Waste": "Filtered fraction", "Probe": "Detector"},
            "font_size": 14,
            "figures": ["plate-a.svg", "plate-b.svg"],
        }, indent=2), encoding="utf-8")
        (inp / "case.json").write_text(json.dumps({
            "case_id": "DEMO-SVG-01",
            "output_contract": {"required_files": ["plate-a.svg", "plate-b.svg"]},
        }), encoding="utf-8")
        subprocess.run([sys.executable, "-B", str(cli), "inspect", "--input", str(inp), "--case", str(inp / "case.json"), "--out", str(work / "inv.json")], check=True)
        subprocess.run([sys.executable, "-B", str(cli), "unify", "--input", str(inp), "--case", str(inp / "case.json"), "--out", str(out), "--work", str(work)], check=True)
        subprocess.run([sys.executable, "-B", str(cli), "verify", "--input", str(inp), "--case", str(inp / "case.json"), "--out", str(out), "--work", str(work)], check=True)
        print("Q05 DEMO PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
