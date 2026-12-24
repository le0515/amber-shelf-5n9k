#!/usr/bin/env python3
"""CLI driver for slide-template-adapter (v10.0.0).

3-step closed loop:
  inspect - Read-only inventory of target template.pptx, source deck, and output_contract.
  adapt   - Migrate source deck into target template with byte-locked masters/layouts/themes,
            WCAG contrast adaptation, native table/chart/picture/notes fidelity, and zero autofit.
  verify  - Verify template_integrity, content_preservation, chart_xlsx_sync, visual PDF QA,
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

import adapt_qa as aqa
import template_migrate as tm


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
    pptx_name = next((f for f in req if f.lower().endswith(".pptx")), "adapted.pptx")
    return {
        "raw": oc,
        "required_files": req,
        "strict_allowed": strict_allowed,
        "output_pptx_name": pptx_name,
        "case_id": case_doc.get("case_id", ""),
    }


def _detect_template_and_source(input_dir: Path, tpl_arg: str | None = None, src_arg: str | None = None) -> tuple[Path, Path | None]:
    if tpl_arg:
        tpl = Path(tpl_arg) if Path(tpl_arg).is_absolute() else (input_dir / tpl_arg)
    else:
        pptxs = sorted(p for p in input_dir.rglob("*.pptx") if p.is_file())
        tpl = next((p for p in pptxs if "template" in p.name.lower() or "master" in p.name.lower() or "target" in p.name.lower()), None)
        if tpl is None and len(pptxs) >= 1:
            tpl = pptxs[-1]
    if tpl is None or not tpl.exists():
        raise FileNotFoundError(f"Template .pptx not found under {input_dir}")

    if src_arg:
        src = Path(src_arg) if Path(src_arg).is_absolute() else (input_dir / src_arg)
    else:
        pptxs = [p for p in sorted(input_dir.rglob("*.pptx")) if p.is_file() and p.resolve() != tpl.resolve()]
        src = pptxs[0] if pptxs else None
    return tpl, src


def cmd_inspect(args: argparse.Namespace) -> int:
    inp = Path(args.input).resolve()
    case_doc = _load_case(Path(args.case) if args.case else (inp / "case.json"))
    policy = _contract_policy(case_doc)
    tpl, src = _detect_template_and_source(inp, args.template, args.source)
    info = tm.inspect_template_and_source(tpl, src)
    inv = {
        "case_id": policy["case_id"],
        "output_contract": policy["raw"],
        "output_pptx_name": policy["output_pptx_name"],
        "strict_allowed_files": sorted(policy["strict_allowed"]) if policy["strict_allowed"] is not None else None,
        **info,
    }
    if args.out:
        _write_json(Path(args.out), inv)
    print(json.dumps(inv, ensure_ascii=False, indent=2))
    return 0


def cmd_adapt(args: argparse.Namespace) -> int:
    inp = Path(args.input).resolve()
    work = Path(args.work).resolve()
    out = Path(args.out).resolve()
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)

    case_doc = _load_case(Path(args.case) if args.case else (inp / "case.json"))
    policy = _contract_policy(case_doc)
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8-sig")) if (args.plan and Path(args.plan).exists()) else {}
    tpl, src = _detect_template_and_source(inp, args.template or plan.get("template_rel"), args.source or plan.get("starting_deck_rel"))
    if src is None or not src.exists():
        raise FileNotFoundError(f"Source starting .pptx not found under {inp}")

    out_name = plan.get("output_pptx_name") or policy["output_pptx_name"]
    out_pptx = out / out_name
    meta = tm.migrate_deck(tpl, src, out_pptx, plan=plan)

    versions_dir = (out / "versions") if policy["strict_allowed"] is None else (work / "versions")
    versions_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, versions_dir / "v0_source.pptx")
    shutil.copyfile(out_pptx, versions_dir / "v1_adapted.pptx")

    aux_dir = out if policy["strict_allowed"] is None else (work / "audit_artifacts")
    aux_dir.mkdir(parents=True, exist_ok=True)
    (aux_dir / "reproduce.sh").write_text(
        "#!/usr/bin/env bash\nset -euo pipefail\n"
        f"python3 -B /skills/weekly-skill/scripts/adapt_cli.py adapt --input /input --case /input/case.json --out /app/output --work /app/work\n",
        encoding="utf-8",
        newline="\n",
    )
    _write_json(work / "adapt_meta.json", {"template": str(tpl), "source": str(src), "output_pptx": str(out_pptx), **meta})
    print(json.dumps({"status": "ok", "output_pptx": out_name, **meta}, ensure_ascii=False))
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    inp = Path(args.input).resolve()
    work = Path(args.work).resolve()
    out = Path(args.out).resolve()
    case_doc = _load_case(Path(args.case) if args.case else (inp / "case.json"))
    policy = _contract_policy(case_doc)

    meta_path = work / "adapt_meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8-sig")) if meta_path.exists() else {}
    tpl = Path(args.template) if args.template else Path(meta["template"])
    src = Path(args.source) if args.source else Path(meta["source"])
    out_pptx = Path(args.adapted) if args.adapted else Path(meta.get("output_pptx") or (out / policy["output_pptx_name"]))

    ti = aqa.verify_template_integrity(tpl, out_pptx)
    cp = aqa.verify_content_preservation(src, out_pptx)
    pdf_name = next((f for f in policy["required_files"] if f.lower().endswith(".pdf")), None)
    pdf_target = (out / pdf_name) if pdf_name else ((out / (out_pptx.stem + ".pdf")) if policy["strict_allowed"] is None else None)
    vr = aqa.render_pdf_qa(out_pptx, pdf_out=pdf_target)

    checks = {"template_integrity": ti, "content_preservation": cp, "visual_render": vr}
    aux_dir = out if policy["strict_allowed"] is None else (work / "audit_artifacts")
    aux_dir.mkdir(parents=True, exist_ok=True)
    _write_json(aux_dir / "template_integrity.json", ti)
    _write_json(aux_dir / "adaptation_audit.json", checks)

    req_check = {rf: bool((out / rf).is_file() and (out / rf).stat().st_size > 0) for rf in policy["required_files"]}
    all_present = all(req_check.values()) if req_check else out_pptx.is_file()
    qa_passed = bool(ti["passed"] and cp["passed"] and vr.get("passed", True))

    if policy["strict_allowed"] is None or "result.json" in policy["strict_allowed"]:
        result_obj = {
            "case_id": policy["case_id"],
            "status": "completed" if (all_present and qa_passed) else "partial",
            "sources": [
                {"file": tpl.name, "sha256": tm.sha256_bytes(tpl.read_bytes())},
                {"file": src.name, "sha256": tm.sha256_bytes(src.read_bytes())},
            ],
            "artifacts": {
                "required_check": req_check,
                "all_present": all_present,
                "files": sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file() and p.name != "result.json"),
            },
            "qa_checks": {k: bool(v.get("passed", True)) for k, v in checks.items()},
            "uncertainty": [
                "LibreOffice PDF rendering runs when soffice is available and degrades non-blockingly otherwise."
            ],
            "change_record": {
                "slides_migrated": meta.get("slides_migrated"),
                "ghost_placeholders_removed": meta.get("ghost_placeholders_removed"),
                "autofit_removed": meta.get("autofit_removed"),
            },
        }
        _write_json(out / "result.json", result_obj)

    print(json.dumps({"passed": all_present and qa_passed, "all_present": all_present, "qa_passed": qa_passed, "checks": checks}, ensure_ascii=False, indent=2))
    return 0 if (all_present and qa_passed) else 1


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Native academic PPTX template migration & format adapter CLI.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("inspect", help="Read-only inspection of target template, source deck, and output_contract.")
    p1.add_argument("--input", required=True)
    p1.add_argument("--case")
    p1.add_argument("--template")
    p1.add_argument("--source")
    p1.add_argument("--out")
    p1.set_defaults(func=cmd_inspect)

    p2 = sub.add_parser("adapt", help="Migrate source deck into target template cleanly.")
    p2.add_argument("--input", required=True)
    p2.add_argument("--case")
    p2.add_argument("--template")
    p2.add_argument("--source")
    p2.add_argument("--plan")
    p2.add_argument("--out", required=True)
    p2.add_argument("--work", required=True)
    p2.set_defaults(func=cmd_adapt)

    p3 = sub.add_parser("verify", help="Verify template byte-identity, content preservation, chart sync, render QA & contract.")
    p3.add_argument("--input", required=True)
    p3.add_argument("--case")
    p3.add_argument("--template")
    p3.add_argument("--source")
    p3.add_argument("--adapted")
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
