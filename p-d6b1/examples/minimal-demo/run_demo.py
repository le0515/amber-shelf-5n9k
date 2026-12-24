#!/usr/bin/env python3
"""Minimal self-contained demo for statistical-analysis-interpreter v10.0.0."""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEMO = Path(__file__).resolve().parent


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="stat-demo-") as td:
        work = Path(td) / "work"
        out = Path(td) / "out"
        cli = ROOT / "scripts" / "stat_cli.py"
        ver = ROOT / "scripts" / "verify_recompute.py"
        subprocess.run([sys.executable, "-B", str(cli), "inspect", "--input", str(DEMO), "--case", str(DEMO / "sample-case.json"), "--out", str(work / "inventory.json")], check=True)
        subprocess.run([sys.executable, "-B", str(cli), "analyze", "--input", str(DEMO), "--case", str(DEMO / "sample-case.json"), "--out", str(out), "--work", str(work)], check=True)
        subprocess.run([sys.executable, "-B", str(ver), "--input", str(DEMO), "--out", str(out), "--work", str(work)], check=True)
        subprocess.run([sys.executable, "-B", str(cli), "finalize", "--case", str(DEMO / "sample-case.json"), "--out", str(out), "--evidence", str(work / "analysis_evidence.json")], check=True)
        print("DEMO PASS:", sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
