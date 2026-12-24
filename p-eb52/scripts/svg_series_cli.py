#!/usr/bin/env python3
"""CLI driver for figure-series-style-unifier (v10.0.0).

3-step closed loop:
  inspect - Read-only inventory of SVG panels, design.json, terms.csv, assets, and output_contract.
  unify   - Apply lossless role-separated SVG styling, single-pass term normalization, and
            nested-transform collision-safe label nudging across all series figures.
  verify  - Run programmatic SVG geometry/color/term consistency audit and contract-aware result.json finalization.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import svg_color_style as scs
import svg_series_engine as sse


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def _load_case(path: Path | None) -> dict[str, Any]:
    if not path or not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _contract_policy(case_doc: dict[str, Any]) -> dict[str, Any]:
    oc = case_doc.get("output_contract") if isinstance(case_doc.get("output_contract"), dict) else {}
    req = list(oc.get("required_files") or [])
    allowed_raw = oc.get("allowed_files")
    strict_allowed = set(allowed_raw) if isinstance(allowed_raw, list) and len(allowed_raw) > 0 else None
    return {
        "raw": oc,
        "required_files": req,
        "strict_allowed": strict_allowed,
        "case_id": case_doc.get("case_id", ""),
    }


def _load_design_and_terms(input_dir: Path, spec_path: Path | None = None) -> tuple[dict[str, Any], dict[str, str]]:
    design: dict[str, Any] = {}
    for cand in [spec_path, input_dir / "design.json", input_dir / "style_config.json", input_dir / "style.json"]:
        if cand and cand.exists():
            design = json.loads(cand.read_text(encoding="utf-8-sig"))
            break
    terms_csv = next((p for p in [input_dir / "terms.csv", input_dir / "terminology.csv"] if p.exists()), None)
    term_map = scs.load_terms_map(terms_csv, design.get("terms") if isinstance(design.get("terms"), dict) else None)
    return design, term_map


def _select_target_svgs(input_dir: Path, design: dict[str, Any], policy: dict[str, Any]) -> list[Path]:
    explicit = design.get("figures") or [f for f in policy["required_files"] if f.lower().endswith(".svg")]
    if explicit:
        found = []
        for name in explicit:
            p = input_dir / name
            if p.exists():
                found.append(p)
        if found:
            return found
    return sorted(p for p in input_dir.glob("*.svg") if p.is_file())


def cmd_inspect(args: argparse.Namespace) -> int:
    inp = Path(args.input).resolve()
    case_doc = _load_case(Path(args.case) if args.case else (inp / "case.json"))
    policy = _contract_policy(case_doc)
    design, term_map = _load_design_and_terms(inp)
    svgs = _select_target_svgs(inp, design, policy)
    inv = {
        "case_id": policy["case_id"],
        "output_contract": policy["raw"],
        "strict_allowed_files": sorted(policy["strict_allowed"]) if policy["strict_allowed"] is not None else None,
        "design": design,
        "term_map": term_map,
        "target_svgs": [p.name for p in svgs],
        "all_files": sorted(p.relative_to(inp).as_posix() for p in inp.rglob("*") if p.is_file()),
    }
    if args.out:
        _write_json(Path(args.out), inv)
    print(json.dumps(inv, ensure_ascii=False, indent=2))
    return 0


def cmd_unify(args: argparse.Namespace) -> int:
    inp = Path(args.input).resolve()
    work = Path(args.work).resolve()
    out = Path(args.out).resolve()
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)

    case_doc = _load_case(Path(args.case) if args.case else (inp / "case.json"))
    policy = _contract_policy(case_doc)
    design, term_map = _load_design_and_terms(inp, Path(args.spec) if args.spec else None)
    svgs = _select_target_svgs(inp, design, policy)
    if not svgs:
        raise FileNotFoundError(f"No target SVG files found under {inp}")

    palette = design.get("palette") if isinstance(design.get("palette"), dict) else {}
    font_size = float(design["font_size"]) if design.get("font_size") is not None else None
    font_family = design.get("font_family")
    stroke_width = float(design["stroke_width"]) if design.get("stroke_width") is not None else None
    corner_radius = float(design["corner_radius"]) if design.get("corner_radius") is not None else None

    results = []
    merged_remap: dict[str, str] = {}
    for src in svgs:
        dst = out / src.name
        r = sse.unify_svg_file(
            src, dst,
            palette=palette,
            term_map=term_map,
            font_family=font_family,
            font_size=font_size,
            stroke_width=stroke_width,
            corner_radius=corner_radius,
            protect_symbols=True,
        )
        results.append(r)
        merged_remap.update(r["color_remapping"])

    style_cfg = {
        "case_id": policy["case_id"],
        "role_palette": palette,
        "font_family": font_family,
        "font_size": font_size,
        "color_remapping": merged_remap,
        "terms_applied": term_map,
    }
    asset_map = {
        "figures": [r["output"] for r in results],
        "symbol_fidelity_protected": True,
        "moved_labels_by_figure": {r["output"]: r["moved_labels"] for r in results},
    }

    strict = policy["strict_allowed"]
    aux_dir = out if strict is None else (work / "audit_artifacts")
    aux_dir.mkdir(parents=True, exist_ok=True)
    _write_json(aux_dir / "style_config.json", style_cfg)
    _write_json(aux_dir / "asset_mapping.json", asset_map)
    _write_json(work / "unify_summary.json", {"results": results, "style_config": style_cfg, "asset_mapping": asset_map})
    print(json.dumps({"status": "ok", "figures_unified": len(results), "results": results}, ensure_ascii=False))
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    inp = Path(args.input).resolve()
    work = Path(args.work).resolve()
    out = Path(args.out).resolve()
    case_doc = _load_case(Path(args.case) if args.case else (inp / "case.json"))
    policy = _contract_policy(case_doc)
    design, term_map = _load_design_and_terms(inp, Path(args.spec) if args.spec else None)
    palette = design.get("palette") if isinstance(design.get("palette"), dict) else {}
    font_size = float(design["font_size"]) if design.get("font_size") is not None else None

    target_names = [f for f in policy["required_files"] if f.lower().endswith(".svg")]
    if not target_names:
        target_names = sorted(p.name for p in out.glob("*.svg"))

    audits = []
    for name in target_names:
        p = out / name
        if p.exists():
            audits.append(sse.audit_svg_file(p, palette=palette, term_map=term_map, expected_font_size=font_size))
        else:
            audits.append({"file": name, "passed": False, "error": "missing_output_svg"})

    req_check = {rf: bool((out / rf).is_file() and (out / rf).stat().st_size > 0) for rf in policy["required_files"]}
    all_present = all(req_check.values()) if req_check else bool(audits)
    all_passed = all_present and all(a["passed"] for a in audits)

    aux_dir = out if policy["strict_allowed"] is None else (work / "audit_artifacts")
    aux_dir.mkdir(parents=True, exist_ok=True)
    _write_json(aux_dir / "consistency_audit.json", {"passed": all_passed, "audits": audits})

    if policy["strict_allowed"] is None or "result.json" in policy["strict_allowed"]:
        src_hashes = [
            {"file": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
            for p in sorted(inp.glob("*.svg"))
        ]
        result_obj = {
            "case_id": policy["case_id"],
            "status": "completed" if all_passed else "partial",
            "sources": src_hashes,
            "artifacts": {
                "required_check": req_check,
                "all_present": all_present,
                "files": sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file() and p.name != "result.json"),
            },
            "consistency_audit": {"passed": all_passed, "figures_checked": len(audits)},
            "uncertainty": [
                "Bounding-box collision audit uses deterministic font-metric estimates in pure SVG without external browser rendering."
            ],
        }
        _write_json(out / "result.json", result_obj)

    print(json.dumps({"passed": all_passed, "all_present": all_present, "audits": audits}, ensure_ascii=False, indent=2))
    return 0 if all_passed else 1


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Lossless SVG figure series style unifier CLI.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("inspect", help="Read-only discovery of SVG series, design.json, terms.csv, and contract.")
    p1.add_argument("--input", required=True)
    p1.add_argument("--case")
    p1.add_argument("--out")
    p1.set_defaults(func=cmd_inspect)

    p2 = sub.add_parser("unify", help="Unify SVG series styles, terms, and nested-transform label collision safety.")
    p2.add_argument("--input", required=True)
    p2.add_argument("--case")
    p2.add_argument("--spec")
    p2.add_argument("--out", required=True)
    p2.add_argument("--work", required=True)
    p2.set_defaults(func=cmd_unify)

    p3 = sub.add_parser("verify", help="Run programmatic SVG consistency & collision audit and contract finalization.")
    p3.add_argument("--input", required=True)
    p3.add_argument("--case")
    p3.add_argument("--spec")
    p3.add_argument("--out", required=True)
    p3.add_argument("--work", required=True)
    p3.set_defaults(func=cmd_verify)
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
