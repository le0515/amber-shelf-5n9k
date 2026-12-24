#!/usr/bin/env python3
"""CLI driver for academic-slide-editor (v10.0.0).

3-command closed loop:
  inspect - Read-only inventory of starting PPTX, templates, source files, and output_contract.
  apply   - Execute surgical in-place revision (mode=edit_existing) or clean deck creation (mode=create_new).
  verify  - Verify untouched-slide SHA-256 zero-drift, chart-xlsx dual-sync, autofit-free, visual QA,
            and contract-aware result.json finalization.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import deck_qa as dqa
import ooxml_surgical as osurg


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
    pptx_name = next((f for f in req if f.lower().endswith(".pptx")), "presentation.pptx")
    return {
        "raw": oc,
        "required_files": req,
        "strict_allowed": strict_allowed,
        "output_pptx_name": pptx_name,
        "case_id": case_doc.get("case_id", ""),
    }


def _find_pptx_inputs(input_dir: Path) -> list[Path]:
    return sorted(p for p in input_dir.rglob("*.pptx") if p.is_file())


def cmd_inspect(args: argparse.Namespace) -> int:
    inp = Path(args.input).resolve()
    case_path = Path(args.case) if args.case else (inp / "case.json")
    case_doc = _load_case(case_path)
    policy = _contract_policy(case_doc)
    decks = [osurg.inspect_deck(p) for p in _find_pptx_inputs(inp)]
    other_files = sorted(
        p.relative_to(inp).as_posix()
        for p in inp.rglob("*")
        if p.is_file() and p.suffix.lower() != ".pptx"
    )
    inv = {
        "case_id": policy["case_id"],
        "output_contract": policy["raw"],
        "output_pptx_name": policy["output_pptx_name"],
        "strict_allowed_files": sorted(policy["strict_allowed"]) if policy["strict_allowed"] is not None else None,
        "pptx_files": decks,
        "other_files": other_files,
    }
    if args.out:
        _write_json(Path(args.out), inv)
    print(json.dumps(inv, ensure_ascii=False, indent=2))
    return 0


def cmd_apply(args: argparse.Namespace) -> int:
    inp = Path(args.input).resolve()
    work = Path(args.work).resolve()
    out = Path(args.out).resolve()
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)

    case_path = Path(args.case) if args.case else (inp / "case.json")
    case_doc = _load_case(case_path)
    policy = _contract_policy(case_doc)
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8-sig"))

    out_name = plan.get("output_pptx_name") or policy["output_pptx_name"]
    out_pptx = out / out_name
    mode = plan.get("mode") or ("edit_existing" if plan.get("patches") else "create_new")

    versions_dir = (out / "versions") if policy["strict_allowed"] is None else (work / "versions")
    versions_dir.mkdir(parents=True, exist_ok=True)

    orig_pptx = None
    if mode == "edit_existing":
        rel = plan.get("starting_deck_rel")
        if rel:
            orig_pptx = inp / rel
        else:
            cands = _find_pptx_inputs(inp)
            if not cands:
                raise FileNotFoundError(f"No starting .pptx found under {inp}")
            orig_pptx = cands[0]
        shutil.copyfile(orig_pptx, versions_dir / "v0_original.pptx")
        run_meta = osurg.apply_revision_plan(orig_pptx, plan, out_pptx)
        shutil.copyfile(out_pptx, versions_dir / "v1_edited.pptx")
    else:
        tpl_rel = plan.get("template_rel")
        tpl_pptx = (inp / tpl_rel) if tpl_rel else None
        run_meta = osurg.build_new_deck(plan, out_pptx, template_pptx=tpl_pptx)
        shutil.copyfile(out_pptx, versions_dir / "v1_created.pptx")

    # Write change_log.md and reproduce.sh into output (open Harbor) or work (strict allowed_files)
    aux_dir = out if policy["strict_allowed"] is None else (work / "audit_artifacts")
    aux_dir.mkdir(parents=True, exist_ok=True)
    cl_lines = [f"# Change Log ({policy['case_id'] or out_name})", "", f"- Mode: `{mode}`", f"- Output: `{out_name}`"]
    if mode == "edit_existing":
        cl_lines.append(f"- Touched slides: {run_meta['touched_slides']}")
        cl_lines.append(f"- Untouched slides (XML SHA-256 preserved): {run_meta['untouched_slides']}")
        for item in run_meta.get("patch_log", []):
            cl_lines.append(f"- Patch #{item['patch_index']} ({item['op']}, slide {item['slide']}): {json.dumps(item, ensure_ascii=False)}")
    (aux_dir / "change_log.md").write_text("\n".join(cl_lines) + "\n", encoding="utf-8", newline="\n")
    (aux_dir / "reproduce.sh").write_text(
        "#!/usr/bin/env bash\nset -euo pipefail\n"
        f"python3 -B /skills/weekly-skill/scripts/deck_cli.py apply --input /input --case /input/case.json --plan /app/work/{Path(args.plan).name} --out /app/output --work /app/work\n",
        encoding="utf-8",
        newline="\n",
    )

    _write_json(work / "apply_meta.json", {"original_pptx": str(orig_pptx) if orig_pptx else None, "output_pptx": str(out_pptx), **run_meta})
    print(json.dumps({"status": "ok", "output_pptx": out_name, **run_meta}, ensure_ascii=False))
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    inp = Path(args.input).resolve()
    out = Path(args.out).resolve()
    work = Path(args.work).resolve()
    case_path = Path(args.case) if args.case else (inp / "case.json")
    case_doc = _load_case(case_path)
    policy = _contract_policy(case_doc)

    meta_path = work / "apply_meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8-sig")) if meta_path.exists() else {}
    out_pptx = Path(args.edited) if args.edited else Path(meta.get("output_pptx") or (out / policy["output_pptx_name"]))
    orig_pptx = Path(args.original) if args.original else (Path(meta["original_pptx"]) if meta.get("original_pptx") else None)

    checks: dict[str, Any] = {}
    if orig_pptx and orig_pptx.exists():
        checks["zero_drift"] = dqa.verify_untouched_zero_drift(orig_pptx, out_pptx, meta.get("touched_slides", []))
    checks["chart_xlsx_sync"] = dqa.verify_chart_xlsx_sync(out_pptx)
    checks["autofit_and_cover"] = dqa.verify_autofit_and_cover(out_pptx, case_id=policy["case_id"])

    pdf_name = next((f for f in policy["required_files"] if f.lower().endswith(".pdf")), None)
    pdf_target = (out / pdf_name) if pdf_name else ((out / (out_pptx.stem + ".pdf")) if policy["strict_allowed"] is None else None)
    checks["visual_render"] = dqa.render_pdf_qa(out_pptx, pdf_out=pdf_target)

    content_map = dqa.build_numeric_provenance(out_pptx, inp)
    aux_dir = out if policy["strict_allowed"] is None else (work / "audit_artifacts")
    aux_dir.mkdir(parents=True, exist_ok=True)
    _write_json(aux_dir / "content_map.json", content_map)
    _write_json(aux_dir / "qa_summary.json", checks)

    req_check = {rf: bool((out / rf).is_file() and (out / rf).stat().st_size > 0) for rf in policy["required_files"]}
    all_present = all(req_check.values()) if req_check else out_pptx.is_file()
    qa_passed = all(bool(v.get("passed", True)) for v in checks.values())

    if policy["strict_allowed"] is None or "result.json" in policy["strict_allowed"]:
        result_obj = {
            "case_id": policy["case_id"],
            "status": "completed" if (all_present and qa_passed) else "partial",
            "mode": meta.get("mode", "edit_existing"),
            "sources": [{"file": orig_pptx.name, "sha256": osurg.sha256_bytes(orig_pptx.read_bytes())}] if (orig_pptx and orig_pptx.exists()) else [],
            "artifacts": {
                "required_check": req_check,
                "all_present": all_present,
                "files": sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file() and p.name != "result.json"),
            },
            "qa_checks": {k: bool(v.get("passed", True)) for k, v in checks.items()},
            "uncertainty": [
                "Visual render check runs via LibreOffice+PyMuPDF when installed and degrades non-blockingly in minimal runtimes."
            ],
            "change_record": {
                "touched_slides": meta.get("touched_slides", []),
                "untouched_slides": meta.get("untouched_slides", []),
                "patches_applied": len(meta.get("patch_log", [])),
            },
        }
        _write_json(out / "result.json", result_obj)

    summary = {"passed": all_present and qa_passed, "all_present": all_present, "qa_passed": qa_passed, "checks": checks}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if (all_present and qa_passed) else 1


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Surgical academic PPTX editor and generator CLI.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("inspect", help="Read-only PPTX & input inventory.")
    p1.add_argument("--input", required=True)
    p1.add_argument("--case")
    p1.add_argument("--out")
    p1.set_defaults(func=cmd_inspect)

    p2 = sub.add_parser("apply", help="Apply surgical revision plan or create academic deck.")
    p2.add_argument("--input", required=True)
    p2.add_argument("--case")
    p2.add_argument("--plan", required=True)
    p2.add_argument("--out", required=True)
    p2.add_argument("--work", required=True)
    p2.set_defaults(func=cmd_apply)

    p3 = sub.add_parser("verify", help="Verify zero-drift, chart-xlsx sync, autofit, render QA, and contract.")
    p3.add_argument("--input", required=True)
    p3.add_argument("--case")
    p3.add_argument("--original")
    p3.add_argument("--edited")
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
