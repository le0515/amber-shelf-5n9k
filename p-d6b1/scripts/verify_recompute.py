#!/usr/bin/env python3
"""Independent source-to-output recomputation verifier for statistical-analysis-interpreter (v10.0.0).

Re-reads original read-only inputs, checks source SHA-256 unchanged, independently recomputes
primary group statistics and p-values, checks report.md key=value trace lines for zero drift,
and validates SVG data_hash integrity.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import stat_core as sc


def _close(a: Any, b: Any, atol: float = 1e-4, rtol: float = 1e-5) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    try:
        fa, fb = float(a), float(b)
    except (TypeError, ValueError):
        return str(a) == str(b)
    if not (math.isfinite(fa) and math.isfinite(fb)):
        return False
    return abs(fa - fb) <= max(atol, rtol * max(abs(fa), abs(fb)))


def verify_run(input_dir: Path, out_dir: Path, work_dir: Path | None = None) -> dict[str, Any]:
    ev_candidates = [out_dir / "analysis_evidence.json"]
    if work_dir:
        ev_candidates.append(work_dir / "analysis_evidence.json")
        ev_candidates.append(work_dir / "audit_artifacts" / "analysis_evidence.json")
    ev_path = next((p for p in ev_candidates if p.exists()), None)
    if ev_path is None:
        raise FileNotFoundError("analysis_evidence.json not found in output or work directory.")
    ev = json.loads(ev_path.read_text(encoding="utf-8-sig"))

    src_name = ev["source"]["file"]
    src_path = next((p for p in input_dir.rglob(src_name) if p.is_file()), None)
    if src_path is None:
        raise FileNotFoundError(f"Original source file missing: {src_name}")

    actual_sha = sc.sha256_file(src_path)
    sha_ok = actual_sha == ev["source"]["sha256"]

    # Independently reload raw data & recompute primary inference
    cols, raw_rows, _ = sc.load_tabular(src_path, sql=ev["source"].get("sql"))
    sel = ev["selected"]
    elig_col = sel.get("eligibility_column")
    group_col = sel.get("group_column")
    target_col = sel.get("target_column")
    dup_policy = ev["filtering"].get("duplicate_policy", "retain")

    kept = []
    for r in raw_rows:
        if elig_col is not None and str(r.get(elig_col, "")).strip().lower() not in ("1", "1.0", "true", "yes"):
            continue
        kept.append(r)
    if dup_policy == "drop_exact":
        seen = set()
        ded = []
        for r in kept:
            sig = tuple("" if r.get(c) is None else str(r.get(c)).strip() for c in cols)
            if sig not in seen:
                seen.add(sig)
                ded.append(r)
        kept = ded

    recomp_ok = True
    mismatches: list[str] = []
    prim = ev.get("primary_inference", {})
    if group_col and target_col and len(ev.get("descriptives", {})) == 2:
        groups: dict[str, list[float]] = defaultdict(list)
        for r in kept:
            gv = str(r.get(group_col, "")).strip()
            fv, st = sc.safe_float(r.get(target_col))
            if gv and st == "ok" and fv is not None:
                groups[gv].append(fv)
        ga, gb = prim.get("group_a"), prim.get("group_b")
        recomp = sc.two_group_test(
            groups.get(ga, []), groups.get(gb, []),
            label_a=ga, label_b=gb,
            method=prim.get("method", "welch_t"),
            contrast=prim.get("contrast", "B-A"),
        )
        for k in ("n_A", "n_B", "mean_A", "mean_B", "difference", "t", "df", "p", "cohen_d", "ci_low", "ci_high"):
            if not _close(prim.get(k), recomp.get(k)):
                recomp_ok = False
                mismatches.append(f"recompute mismatch {k}: reported={prim.get(k)} vs recomputed={recomp.get(k)}")

    # Check stats.json vs report.md key = value lines if both present
    report_ok = True
    stats_path = out_dir / "stats.json"
    rep_path = out_dir / "report.md"
    if stats_path.exists() and rep_path.exists():
        st_obj = json.loads(stats_path.read_text(encoding="utf-8-sig"))
        rep_txt = rep_path.read_text(encoding="utf-8-sig")
        kv_found = {}
        for ln in rep_txt.splitlines():
            m = re.match(r"^\s*([A-Za-z0-9_]+)\s*=\s*(\S+)\s*$", ln)
            if m:
                kv_found[m.group(1)] = None if m.group(2) == "null" else m.group(2)
        for k, v in kv_found.items():
            if k in st_obj and not _close(v, st_obj[k]):
                report_ok = False
                mismatches.append(f"report drift {k}: report={v} vs stats.json={st_obj[k]}")

    # Check SVG embedded data_hash
    svg_ok = True
    svg_candidates = [out_dir / "figures/group_comparison.svg"]
    if work_dir:
        svg_candidates.append(work_dir / "audit_artifacts/figures/group_comparison.svg")
    svg_path = next((p for p in svg_candidates if p.exists()), None)
    if svg_path and ev.get("svg_data_hash"):
        if ev["svg_data_hash"] not in svg_path.read_text(encoding="utf-8", errors="ignore"):
            svg_ok = False
            mismatches.append("SVG data_hash mismatch")

    passed = sha_ok and recomp_ok and report_ok and svg_ok
    return {
        "passed": passed,
        "source_sha256_ok": sha_ok,
        "recompute_ok": recomp_ok,
        "report_trace_ok": report_ok,
        "svg_hash_ok": svg_ok,
        "mismatches": mismatches,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Independent recomputation verifier for Q02 outputs.")
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--work")
    args = ap.parse_args(argv)
    res = verify_run(Path(args.input), Path(args.out), Path(args.work) if args.work else None)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
