#!/usr/bin/env python3
"""Scientific Figure Text Correction & Bilingual Label Audit Engine (v5.0.0) for G04.

Clean 3-step championship workflow anchored on the proven v2.0.0 / v4.0.0 core:
  - Step 1 (`init`): inspect inputs, discover container fonts, render coordinate grid + optional OCR.
  - Step 2 (Dual-Track Edit):
      Track A (`composite` / `guard-composite`): auto-register image-model edit + zero-drift interior
        feather back-composite -> guaranteed outside_changed_pixels == 0, per-box change metrics,
        protected_boxes drift check in composite_report.json / composite-report.json + 3x audit_sheet.png.
      Track B (`typeset.py`): single-font surgical Pillow typesetting with atomic scientific-unit
        wrapping, single-font cmap-proven U+2212/micro fallback, border-ring median auto-bg, contrast_p10.
  - Step 3 (`build`): audit glossary/language lock/non-target fidelity, clean stray /app/output files,
      deliver exact output_contract image, labels_check.json, label_verification.json/.md, validation.json, result.json.
"""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse
import contextlib
import csv
import importlib.util
import json
import pathlib
import re
import shutil
from typing import Any

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from core_guardrails import (
    adapt_result_to_contract,
    clear_checkpoint_marker,
    extract_contract_schema,
    read_json_strict,
    sha256_file,
    validate_harness_contract,
    write_early_checkpoint,
    write_json_lf,
    write_text_lf,
)

ENGINE_VERSION = "5.0.0"
VALID_LANG_MODES = {"zh", "en", "bilingual"}
VALID_EDIT_MODES = {"typeset", "model_composite", "model_full_canvas", "external"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def _safe_rel_output(output_dir: pathlib.Path, raw: Any) -> str | None:
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
        return None
    key = pathlib.PurePosixPath(raw.replace("\\", "/"))
    if not key.parts or key.anchor or ".." in key.parts or ":" in raw:
        return None
    try:
        if (output_dir / key).resolve().is_relative_to(output_dir.resolve()):
            return key.as_posix()
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def _resolve_contract_targets(case_obj: dict[str, Any], output_dir: pathlib.Path) -> dict[str, list[str]]:
    """Extract required output image paths and verification file paths from case.json output_contract."""
    contract = case_obj.get("output_contract", {})
    contract = {**(contract if isinstance(contract, dict) else {}), **extract_contract_schema(case_obj)}
    images: list[str] = []
    verif_json: list[str] = []
    verif_md: list[str] = []

    def _classify(raw_path: Any) -> None:
        rel = _safe_rel_output(output_dir, raw_path)
        if not rel or rel.endswith("/"):
            return
        low = pathlib.PurePosixPath(rel).name.lower()
        ext = pathlib.PurePosixPath(rel).suffix.lower()
        if ext in IMAGE_EXTS and low != "audit_sheet.png":
            if rel not in images:
                images.append(rel)
        elif ext == ".json" and low not in {"result.json", "validation.json"}:
            if any(tok in low for tok in ("label", "verif", "check", "audit", "report")):
                if rel not in verif_json:
                    verif_json.append(rel)
        elif ext == ".md":
            if any(tok in low for tok in ("label", "verif", "check", "audit", "report", "summary")):
                if rel not in verif_md:
                    verif_md.append(rel)

    req_files = contract.get("required_files")
    if isinstance(req_files, list):
        for entry in req_files:
            if isinstance(entry, dict) and entry.get("required") is False:
                continue
            _classify(entry.get("path") if isinstance(entry, dict) else entry)
    for k, v in contract.items():
        if isinstance(v, dict) and v.get("type") == "path" and v.get("value"):
            _classify(v.get("value"))
    return {"images": images, "verif_json": verif_json, "verif_md": verif_md}


def _extract_terms(terms_obj: Any) -> list[dict[str, Any]]:
    """Parse flexible terms.json schemas while tracking whether direction was explicitly given."""
    out: list[dict[str, Any]] = []

    def _from_row(it: dict[str, Any]) -> None:
        has_explicit = any(
            it.get(k) is not None
            for k in ("source", "target", "original", "replacement", "translated", "old", "new", "from", "to", "before", "after", "wrong", "correct", "src", "dst")
        )
        src = str(
            it.get("source")
            or it.get("original")
            or it.get("old")
            or it.get("from")
            or it.get("before")
            or it.get("wrong")
            or it.get("src")
            or it.get("en")
            or it.get("english")
            or it.get("en_text")
            or ""
        ).strip()
        tgt = str(
            it.get("target")
            or it.get("replacement")
            or it.get("translated")
            or it.get("new")
            or it.get("to")
            or it.get("after")
            or it.get("correct")
            or it.get("dst")
            or it.get("zh")
            or it.get("chinese")
            or it.get("zh_text")
            or ""
        ).strip()
        if src or tgt:
            rec: dict[str, Any] = {
                "source": src,
                "target": tgt,
                "en": str(it.get("en") or it.get("english") or it.get("en_text") or "").strip(),
                "zh": str(it.get("zh") or it.get("chinese") or it.get("zh_text") or "").strip(),
                "explicit_dir": bool(has_explicit),
            }
            out.append(rec)

    if isinstance(terms_obj, dict):
        items = (
            terms_obj.get("terms")
            or terms_obj.get("mappings")
            or terms_obj.get("glossary")
            or terms_obj.get("items")
            or terms_obj.get("entries")
            or terms_obj.get("pairs")
            or terms_obj.get("labels")
        )
        if isinstance(items, list):
            for it in items:
                if isinstance(it, dict):
                    _from_row(it)
        elif isinstance(items, dict):
            for k, v in items.items():
                out.append({"source": str(k).strip(), "target": str(v).strip(), "en": "", "zh": "", "explicit_dir": True})
        else:
            for k, v in terms_obj.items():
                if isinstance(v, str):
                    out.append({"source": str(k).strip(), "target": v.strip(), "en": "", "zh": "", "explicit_dir": True})
    elif isinstance(terms_obj, list):
        for it in terms_obj:
            if isinstance(it, dict):
                _from_row(it)
    return out


def _find_source_image(input_dir: pathlib.Path, case_obj: dict[str, Any]) -> pathlib.Path | None:
    direct = input_dir / "original.png"
    if direct.is_file():
        return direct
    for item in case_obj.get("input_files", []) if isinstance(case_obj.get("input_files"), list) else []:
        if isinstance(item, dict):
            p = pathlib.Path(str(item.get("path") or ""))
            if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
                cand = input_dir / p.name
                if cand.is_file():
                    return cand
    for ext in ("*.png", "*.jpg", "*.jpeg"):
        hits = sorted(input_dir.glob(ext))
        if hits:
            return hits[0]
    return None


def _probe_environment(input_dir: pathlib.Path) -> dict[str, Any]:
    """Read-only probe of runtime packages and resources.yaml (never emits credentials)."""
    res_yaml_path: str | None = None
    res_yaml_preview = ""
    for cand in (
        input_dir / "environment" / "resources.yaml",
        pathlib.Path("/app/environment/resources.yaml"),
        pathlib.Path("/environment/resources.yaml"),
        pathlib.Path("environment/resources.yaml"),
    ):
        if cand.is_file():
            res_yaml_path = str(cand)
            txt = cand.read_text(encoding="utf-8", errors="replace")
            # Strip any accidental token-looking assignments before digesting
            safe_lines = [
                ln for ln in txt.splitlines()
                if not re.search(r"(?:api[_-]?key|token|secret|password)\s*[:=]\s*\S{8,}", ln, re.I)
            ]
            res_yaml_preview = "\n".join(safe_lines)[:1800]
            break

    pkgs = {}
    for mod in ("PIL", "fontTools", "numpy", "scipy", "matplotlib"):
        pkgs[mod] = importlib.util.find_spec(mod) is not None
    return {
        "resources_yaml_path": res_yaml_path,
        "resources_yaml_preview": res_yaml_preview,
        "packages": pkgs,
    }


def _infer_language_hint(task_md: str, scope_txt: str) -> str:
    combined = (task_md + "\n" + scope_txt).lower()
    if any(k in combined for k in ("中英双语", "双语版本", "双语排版", "bilingual")):
        return "bilingual (hint from task text; verify exact scope)"
    if any(k in combined for k in ("转中文", "转为中文", "中文版本", "输出中文", "chinese only")):
        return "zh (hint from task text; verify exact scope)"
    if any(k in combined for k in ("保持英文", "英文版本", "english only", "仅修正英文")):
        return "en (hint from task text; verify exact scope)"
    return "unspecified (read task.md & capability_scope.json carefully)"


def cmd_init(args: argparse.Namespace) -> int:
    input_dir = pathlib.Path(args.input)
    work_dir = pathlib.Path(args.work)
    output_dir = pathlib.Path(args.output)
    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    case_p = pathlib.Path(args.case)
    case_obj = read_json_strict(case_p) if case_p.is_file() else {}
    cid = str(case_obj.get("case_id", "G04_CASE"))

    font_rules = read_json_strict(input_dir / "font_rules.json") if (input_dir / "font_rules.json").is_file() else {}
    terms_raw = read_json_strict(input_dir / "terms.json") if (input_dir / "terms.json").is_file() else None
    terms_list = _extract_terms(terms_raw) if terms_raw is not None else []
    if not terms_list and (input_dir / "terms.csv").is_file():
        with (input_dir / "terms.csv").open("r", encoding="utf-8-sig", newline="") as fh:
            terms_list = _extract_terms(list(csv.DictReader(fh)))
    task_md = (input_dir / "task.md").read_text(encoding="utf-8", errors="replace") if (input_dir / "task.md").exists() else ""
    scope_txt = (input_dir / "capability_scope.json").read_text(encoding="utf-8", errors="replace") if (input_dir / "capability_scope.json").is_file() else ""
    contract_targets = _resolve_contract_targets(case_obj, output_dir)

    env_info = _probe_environment(input_dir)
    src_img = _find_source_image(input_dir, case_obj)

    import typeset as _ts

    allowed = font_rules.get("font_family") or font_rules.get("allowed_fonts")
    allowed_list = [allowed] if isinstance(allowed, str) else (list(allowed) if isinstance(allowed, list) else None)
    fonts_info = _ts.discover_fonts(allowed_list)

    img_info: dict[str, Any] = {"found": False}
    ocr_info: dict[str, Any] = {"available": False, "boxes": []}
    if src_img and src_img.is_file():
        img_info = {"found": True, "path": str(src_img), "name": src_img.name, "sha256": sha256_file(src_img)}
        try:
            grid_meta = _ts.render_grid_overlay(src_img, work_dir / "grid_overlay.png")
            img_info.update(grid_meta)
        except Exception as exc:
            img_info["grid_error"] = str(exc)
        ocr_info = _ts.extract_ocr_candidates(src_img)
        if ocr_info.get("boxes"):
            write_json_lf(work_dir / "ocr-candidates.json", ocr_info)

    lang_hint = _infer_language_hint(task_md, scope_txt)
    rec_cjk = fonts_info.get("recommended_cjk")
    rec_lat = fonts_info.get("recommended_latin")
    default_font = (rec_cjk or rec_lat or {}).get("path", "AUTO")
    default_font_idx = int((rec_cjk or rec_lat or {}).get("font_index", 0))

    mat_index = {
        "case_id": cid,
        "engine_version": ENGINE_VERSION,
        "source_image": img_info,
        "font_rules": font_rules,
        "discovered_fonts": fonts_info,
        "ocr_summary": {"available": ocr_info.get("available", False), "count": len(ocr_info.get("boxes", []))},
        "environment": env_info,
        "language_hint": lang_hint,
        "contract_targets": contract_targets,
        "terms_count": len(terms_list),
        "terms": terms_list,
    }
    write_json_lf(work_dir / "material-index.json", mat_index)

    digest = [
        f"# G04 图稿文字修正与中英双语排版摘要 — `{cid}`",
        "",
        f"- **语言版本线索**: `{lang_hint}`（务必以 `task.md` 与 `capability_scope.json` 为准）",
        f"- **契约目标产物**: images=`{contract_targets['images'] or ['figure.png']}` | verif_json=`{contract_targets['verif_json'] or ['labels_check.json', 'label_verification.json']}` | verif_md=`{contract_targets['verif_md'] or ['label_verification.md']}`",
        f"- **词表条目数 (`terms.json`)**: `{len(terms_list)}`",
        f"- **原图信息**: `{img_info.get('name', 'missing')}` | 尺寸 `{img_info.get('width', '?')}x{img_info.get('height', '?')}` | DPI `{img_info.get('dpi')}` | 边缘背景 `{img_info.get('border_bg_hex', '?')}`",
        f"- **标尺网格图**: `/app/work/{img_info.get('grid_overlay', 'N/A')}`（步长 `{img_info.get('grid_step_px', '?')} px`，打开即可直读像素框坐标）",
        f"- **OCR 辅助候选框**: `available={ocr_info.get('available', False)}`, `count={len(ocr_info.get('boxes', []))}`（见 `/app/work/ocr-candidates.json`）",
        f"- **容器可用字体**: CJK=`{(rec_cjk or {}).get('family', 'none')}` (`{(rec_cjk or {}).get('path', 'none')}`) | Latin=`{(rec_lat or {}).get('family', 'none')}` (`{(rec_lat or {}).get('path', 'none')}`)",
        f"- **运行环境与生图资源**: `resources.yaml={env_info['resources_yaml_path'] or 'not_found'}` | packages=`{env_info['packages']}`",
        "",
    ]
    if env_info["resources_yaml_preview"]:
        digest += ["## 0. 运行环境资源 (`environment/resources.yaml`)", "```yaml", env_info["resources_yaml_preview"], "```", ""]
    digest += [
        "## 1. 能力范围 (`capability_scope.json`)",
        scope_txt[:1800] if scope_txt else "Read task.md",
        "",
        "## 2. 字体与排版规则 (`font_rules.json`)",
        "```json",
        json.dumps(font_rules, ensure_ascii=False, indent=2)[:2000],
        "```",
        "",
        "## 3. 权威术语对照 (`terms.json`)",
        *[f"- `{t['source']}` => `{t['target']}`" for t in terms_list[:50]],
        "",
    ]
    if ocr_info.get("boxes"):
        digest += [
            "## 4. OCR 检测候选文本框（供定位参考，仍须目视核对原图）",
            *[f"- `{b['box']}` (`conf={b['conf']}`): `{b['text']}`" for b in ocr_info["boxes"][:30]],
            "",
        ]
    digest += ["## 5. `task.md` 指令", task_md[:3500]]
    write_text_lf(work_dir / "corpus-digest.md", "\n".join(digest))

    starter_labels = [
        {
            "label_id": f"LBL{i:02d}",
            "original_text": t["source"],
            "expected_text": t["target"],
            "verified_in_figure": False,
            "status": "pending",
        }
        for i, t in enumerate(terms_list, 1)
    ] or [
        {
            "label_id": "LBL01",
            "original_text": "OldLabel",
            "expected_text": "CorrectedLabel",
            "verified_in_figure": False,
            "status": "pending",
        }
    ]
    starter: dict[str, Any] = {
        "case_id": cid,
        "edit_mode": "model_composite",
        "requested_language_mode": "",
        "font_file": default_font,
        "font_index": default_font_idx,
        "font_rules_followed": False,
        "non_target_graphics_preserved": False,
        "protected_boxes": [],
        "not_in_figure_terms": [],
        "labels": starter_labels,
        "contract_fields": {},
    }
    if font_rules.get("dpi"):
        starter["dpi"] = font_rules["dpi"]
    elif isinstance(img_info.get("dpi"), list) and img_info["dpi"] and img_info["dpi"][0] > 0:
        starter["dpi"] = round(img_info["dpi"][0])

    write_json_lf(work_dir / "labels-spec.starter.json", starter)
    write_early_checkpoint(
        output_dir / "result.json",
        work_dir,
        adapt_result_to_contract({"case_id": cid, "status": "partial"}, case_obj),
    )

    print(f"INIT OK: case_id={cid} terms={len(terms_list)} engine=v{ENGINE_VERSION}")
    if img_info.get("found"):
        print(f"  source_image: {img_info['name']} ({img_info.get('width')}x{img_info.get('height')}, dpi={img_info.get('dpi')}, bg={img_info.get('border_bg_hex')})")
        print(f"  grid_overlay: /app/work/{img_info.get('grid_overlay', 'N/A')} | ocr_boxes={len(ocr_info.get('boxes', []))}")
    print(f"  fonts: cjk={(rec_cjk or {}).get('family', 'none')} | latin={(rec_lat or {}).get('family', 'none')}")
    print(f"  resources.yaml: {env_info['resources_yaml_path'] or 'not_found'} | lang_hint={lang_hint}")
    return 0


def cmd_composite(args: argparse.Namespace) -> int:
    """Auto-register AI model edited image + zero-drift interior feather composite + audit sheet."""
    import typeset as _ts

    src = pathlib.Path(args.source)
    edited = pathlib.Path(args.edited)
    dest = pathlib.Path(args.output)
    work_dir = pathlib.Path(args.work)
    work_dir.mkdir(parents=True, exist_ok=True)
    spec = read_json_strict(pathlib.Path(args.spec)) if args.spec and pathlib.Path(args.spec).is_file() else {}
    labels = spec.get("labels") if isinstance(spec.get("labels"), list) else []
    boxes = spec.get("edit_boxes") or [x["box"] for x in labels if isinstance(x, dict) and x.get("box")]
    protected = spec.get("protected_boxes") if isinstance(spec.get("protected_boxes"), list) else []

    try:
        report = _ts.feather_composite(
            source=src,
            edited=edited,
            dest=dest,
            boxes=boxes,
            protected_boxes=protected,
            feather_px=args.feather,
            tone_match=args.tone_match,
            auto_boxes=args.auto_boxes or (not boxes),
            diff_threshold=args.diff_threshold,
        )
        rep_path = work_dir / (args.report_name or "composite-report.json")
        write_json_lf(rep_path, report)
        # Preserve both composite_report.json and composite-report.json filename tolerance
        for alias_name in ("composite_report.json", "composite-report.json"):
            alias_rep = work_dir / alias_name
            if alias_rep.resolve() != rep_path.resolve():
                write_json_lf(alias_rep, report)
        audit_meta = _ts.render_audit_sheet(src, dest, report["edit_boxes"], work_dir / "audit_sheet.png", labels=labels)
        prot_d = report.get("protected_drift") or {}
        print(
            f"COMPOSITE OK: boxes={len(report['edit_boxes'])} per_box_px={report.get('per_box_changed_pixels', [])} "
            f"registered={report['registered']} auto_boxes={report['auto_detected_boxes']}"
        )
        print(
            f"  drift_eliminated: outside_px {report['raw_outside_changed_pixels']} -> "
            f"{report['after_outside_changed_pixels']} | mae={report['after_outside_mae']} | ssim={report['after_outside_ssim']} "
            f"| protected_mae {report['raw_protected_mae']} -> {prot_d.get('after_mae', report.get('after_protected_mae', 0.0))}"
        )
        print(f"  report={rep_path.name} | audit_sheet={audit_meta['audit_sheet']} ({audit_meta['crops_rendered']} 3x zoomed crops)")
        return 0
    except Exception as exc:
        print(f"COMPOSITE FAIL: {exc}", file=sys.stderr)
        return 1


def _render_verify_script() -> str:
    return f"""#!/usr/bin/env python3
\"\"\"Standalone verifier for figure-text-bilingual-fixer v{ENGINE_VERSION} (G04).\"\"\"
import hashlib, json, pathlib, sys

def main() -> int:
    out = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path(".")
    errs = [f"missing:{{r}}" for r in ("labels_check.json", "result.json") if not (out / r).is_file()]
    fig_rel = "figure.png"
    if (out / "labels_check.json").is_file():
        lc = json.loads((out / "labels_check.json").read_text(encoding="utf-8"))
        fig_rel = str(lc.get("figure_path") or "figure.png")
        fig_path = out / fig_rel
        if not fig_path.is_file():
            errs.append(f"missing:{{fig_rel}}")
        elif hashlib.sha256(fig_path.read_bytes()).hexdigest() != lc.get("figure_sha256"):
            errs.append("figure changed")
        if any(item.get("verified_in_figure") is not True for item in lc.get("labels", [])):
            errs.append("unverified")
        if (out / "validation.json").is_file() and not json.loads((out / "validation.json").read_text(encoding="utf-8")).get("passed"):
            errs.append("build failed")
        if lc.get("errors"):
            errs.extend(lc["errors"])
        if not lc.get("labels"):
            errs.append("empty_labels_check")
    elif not (out / fig_rel).is_file():
        errs.append("missing:figure.png")
    if errs:
        print("VERIFY FAIL:", errs)
        return 1
    print(f"VERIFY PASS: {{fig_rel}}, labels_check.json, label_verification.json, and result.json verified.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
"""


def inspect_png(
    src: pathlib.Path,
    dst: pathlib.Path,
    boxes: list[list[int]],
    allow_resize: bool = False,
    protected_boxes: list[list[int]] | None = None,
) -> dict[str, Any]:
    """Compare output PNG against source PNG; preserves exact R7 signature and semantics by default."""
    try:
        with contextlib.redirect_stdout(sys.stderr):
            from PIL import Image, ImageChops, ImageDraw
    except ImportError as exc:
        raise RuntimeError("Missing rendering dependency: " + str(exc.name)) from exc
    with Image.open(dst) as f:
        ext_low = dst.suffix.lower()
        if ext_low == ".png" and f.format != "PNG":
            raise ValueError("not PNG")
        elif ext_low in {".jpg", ".jpeg"} and f.format != "JPEG":
            raise ValueError("not JPEG")
        elif ext_low == ".webp" and f.format != "WEBP":
            raise ValueError("not WEBP")
        f.load()
        new = f.convert("RGBA")
    report: dict[str, Any] = dict(size=list(new.size), compared=False)
    if all(a == b for a, b in new.getextrema()) or new.getchannel("A").getbbox() is None:
        raise ValueError("blank output")
    if not src.is_file():
        return report
    with Image.open(src) as f:
        old = f.convert("RGBA")
    cmp_new = new
    if old.size != new.size:
        if not allow_resize:
            raise ValueError("geometry changed; compare registered versions separately")
        resamp = getattr(Image, "Resampling", Image).LANCZOS
        cmp_new = new.resize(old.size, resample=resamp)
        report["registered_comparison"] = True
        report["source_size"] = list(old.size)
    diff = ImageChops.difference(old, cmp_new)
    bands = diff.split()
    mask = bands[0]
    for band in bands[1:]:
        mask = ImageChops.lighter(mask, band)

    def _nonzero(im) -> int:
        return sum(im.histogram()[1:])

    report.update(compared=True, changed_pixels=_nonzero(mask), change_bbox=mask.getbbox())
    if not report["changed_pixels"]:
        raise ValueError("no pixel changed")
    outside = mask.copy()
    for b in boxes:
        x, y, r, t = b
        if not (0 <= x < r <= old.width and 0 <= y < t <= old.height):
            raise ValueError("invalid edit box")
        if not mask.crop(b).getbbox():
            raise ValueError("unchanged edit region")
        ImageDraw.Draw(outside).rectangle([x, y, r - 1, t - 1], fill=0)
    report["outside_changed_pixels"] = _nonzero(outside) if boxes else None
    report["per_box_pixels"] = [_nonzero(mask.crop(b)) for b in boxes]
    try:
        import typeset as _ts
        fid = _ts.compute_outside_fidelity(old, cmp_new, boxes)
        report["outside_mae"] = fid["outside_mae"]
        report["outside_ssim"] = fid["outside_ssim"]
        report["outside_luma_corr"] = fid["outside_luma_corr"]
        report["outside_changed_pct"] = fid["outside_changed_pct"]
    except Exception:
        pass
    if protected_boxes:
        prot_roi = Image.new("L", old.size, 0)
        pdraw = ImageDraw.Draw(prot_roi)
        for pb in protected_boxes:
            pdraw.rectangle([pb[0], pb[1], pb[2] - 1, pb[3] - 1], fill=255)
        hist = mask.histogram(prot_roi)
        tot = sum(hist)
        report["protected_mae"] = round((sum(i * c for i, c in enumerate(hist)) / float(tot)) if tot else 0.0, 4)
    report["source_sha256"] = sha256_file(src)
    return report


def _render_label_verification_md(
    cid: str,
    lang: str,
    edit_mode: str,
    fig_rel: str,
    labels: list[dict[str, Any]],
    pixel: dict[str, Any],
    composite_ev: Any,
    warnings: list[str],
    errors: list[str],
) -> str:
    """Render concise human-readable label_verification.md summarizing language lock, edits, and non-target fidelity."""
    out_px = (composite_ev or {}).get("after_outside_changed_pixels")
    if out_px is None:
        out_px = pixel.get("outside_changed_pixels")
    mae = (composite_ev or {}).get("after_outside_mae")
    if mae is None:
        mae = pixel.get("outside_mae")
    ssim = (composite_ev or {}).get("after_outside_ssim")
    if ssim is None:
        ssim = pixel.get("outside_ssim")
    lines = [
        f"# Label Verification Report — `{cid}`",
        "",
        f"- **Delivered Figure**: `{fig_rel}`",
        f"- **Language Lock**: `{lang}` (strict single requested language version)",
        f"- **Edit Mode**: `{edit_mode}`",
        f"- **Status**: `{'PASS' if not errors else 'PARTIAL'}` | Verified Labels: `{sum(1 for l in labels if isinstance(l, dict) and l.get('verified_in_figure') is True)}/{len(labels)}`",
        "",
        "## Non-Target Graphic Fidelity",
        f"- **Outside Changed Pixels**: `{out_px if out_px is not None else 'N/A'}`",
        f"- **Outside MAE**: `{mae if mae is not None else 'N/A'}`",
        f"- **Outside SSIM**: `{ssim if ssim is not None else 'N/A'}`",
        f"- **Protected Region MAE**: `{pixel.get('protected_mae', (composite_ev or {}).get('after_protected_mae', 'N/A'))}`",
        "",
        "## Per-Label Verification Ledger",
        "| Label ID | Original | Target / Display | Action | Verified |",
        "|---|---|---|---|---|",
    ]
    for job in labels:
        if not isinstance(job, dict):
            continue
        lid = str(job.get("label_id") or "")
        orig_t = str(job.get("original_text") or "").replace("|", "\\|").replace("\n", " / ")
        disp_t = str(job.get("display_text", job.get("expected_text", ""))).replace("|", "\\|").replace("\n", " / ")
        act = str(job.get("action") or "replace")
        ver = "YES" if job.get("verified_in_figure") is True else "NO"
        lines.append(f"| `{lid}` | `{orig_t}` | `{disp_t}` | `{act}` | {ver} |")
    if warnings:
        lines += ["", "## Advisory Warnings"] + [f"- {w}" for w in warnings]
    if errors:
        lines += ["", "## Blocking Errors"] + [f"- {e}" for e in errors]
    return "\n".join(lines)


def _clean_and_audit_output_hygiene(
    output_dir: pathlib.Path,
    expected_images: set[str],
    lang: str,
    clean_stray: bool,
    warnings: list[str],
) -> None:
    """Keep /app/output spotless: remove obvious scratch drafts / wrong-language duplicates and warn on extra images."""
    wrong_lang_re = None
    if lang == "en":
        wrong_lang_re = re.compile(r"(?:^|[_\-.])(zh|cn|chs|chinese|bilingual)(?:[_\-.]|$)", re.I)
    elif lang == "zh":
        wrong_lang_re = re.compile(r"(?:^|[_\-.])(en|eng|english|bilingual)(?:[_\-.]|$)", re.I)
    scratch_re = re.compile(r"^(?:model_edited|raw_|draft_|tmp_|grid_overlay|clean\b)", re.I)
    expected_low = {s.casefold() for s in expected_images}
    for p in sorted(output_dir.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in IMAGE_EXTS:
            continue
        rel = p.relative_to(output_dir).as_posix()
        if rel.casefold() in expected_low:
            continue
        stem = p.stem
        if scratch_re.search(stem):
            if clean_stray:
                p.unlink(missing_ok=True)
                warnings.append(f"cleaned_stray_intermediate_image: {rel}")
            else:
                warnings.append(f"stray_intermediate_image_in_output: {rel}")
        elif wrong_lang_re and wrong_lang_re.search(stem):
            if clean_stray:
                p.unlink(missing_ok=True)
                warnings.append(f"cleaned_wrong_language_copy: {rel} (locked to {lang})")
            else:
                warnings.append(f"wrong_language_image_in_output: {rel} (locked to {lang})")
        else:
            warnings.append(f"extra_unrequested_image_in_output: {rel}")


def _glossary_exclusions(spec: dict[str, Any]) -> set[tuple[str, str]]:
    """Build normalized set of terms explicitly documented as absent from the input figure."""
    out: set[tuple[str, str]] = set()
    raw = spec.get("not_in_figure_terms")
    if not isinstance(raw, list):
        return out
    for item in raw:
        if isinstance(item, str) and item.strip():
            out.add((item.strip(), ""))
        elif isinstance(item, dict):
            s = str(item.get("source") or item.get("en") or item.get("original") or "").strip()
            t = str(item.get("target") or item.get("zh") or item.get("translated") or "").strip()
            if s or t:
                out.add((s, t))
                if s:
                    out.add((s, ""))
    return out


def cmd_build(args: argparse.Namespace) -> int:
    spec = read_json_strict(pathlib.Path(args.spec))
    case_p = pathlib.Path(args.case)
    case_obj = read_json_strict(case_p) if case_p.is_file() else {}
    input_dir = pathlib.Path(args.input)
    work_dir = pathlib.Path(args.work)
    output_dir = pathlib.Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)
    cid = str(case_obj.get("case_id", spec.get("case_id", "G04_CASE")))

    m_idx = read_json_strict(work_dir / "material-index.json") if (work_dir / "material-index.json").is_file() else {"terms": []}
    req_terms = list(m_idx.get("terms", []))

    errors: list[str] = []
    warnings: list[str] = []

    edit_mode = str(spec.get("edit_mode") or "").strip().lower()
    if not edit_mode:
        if spec.get("composite_report"):
            edit_mode = "model_composite"
        elif spec.get("typeset_report"):
            edit_mode = "typeset"
        else:
            edit_mode = "external"
    if edit_mode not in VALID_EDIT_MODES:
        errors.append(f"invalid edit_mode `{edit_mode}` (must be one of {sorted(VALID_EDIT_MODES)})")

    contract_targets = _resolve_contract_targets(case_obj, output_dir)
    req_images = list(contract_targets["images"])
    spec_img = _safe_rel_output(output_dir, spec.get("output_image")) if spec.get("output_image") else None
    primary_image = req_images[0] if req_images else (spec_img or "figure.png")
    primary_path = output_dir / primary_image

    # Align figure.png <-> contract-required output_image_name seamlessly
    if not primary_path.is_file():
        fallback_cands = []
        if spec_img and (output_dir / spec_img).is_file():
            fallback_cands.append(output_dir / spec_img)
        if primary_image != "figure.png" and (output_dir / "figure.png").is_file():
            fallback_cands.append(output_dir / "figure.png")
        if fallback_cands:
            src_fig = fallback_cands[0]
            primary_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src_fig, primary_path)
            if (
                src_fig.name == "figure.png"
                and primary_image != "figure.png"
                and "figure.png" not in req_images
                and spec.get("clean_stray_outputs", True)
            ):
                src_fig.unlink(missing_ok=True)
    # If contract requests multiple image aliases (e.g. both corrected_figure.png and figure.png), populate all
    delivered_images = [primary_image]
    if primary_path.is_file():
        for alt_img in req_images[1:]:
            alt_p = output_dir / alt_img
            if not alt_p.is_file():
                alt_p.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(primary_path, alt_p)
            if alt_img not in delivered_images:
                delivered_images.append(alt_img)

    if not primary_path.is_file():
        errors.append(f"{primary_image} missing under /app/output/ (must deliver actual updated image)")
    lang = str(spec.get("requested_language_mode", "")).strip().lower()
    if lang not in VALID_LANG_MODES:
        errors.append(f"invalid requested_language_mode `{lang}` (must be one of {sorted(VALID_LANG_MODES)})")
    if spec.get("non_target_graphics_preserved") is not True:
        errors.append("non_target_graphics_preserved must be true (do not alter non-target graphics/structure)")
    labels = spec.get("labels") if isinstance(spec.get("labels"), list) else []
    if not labels:
        errors.append("labels[] must verify at least one corrected/translated label.")

    # Verify glossary compliance against terms.json (supporting explicit not_in_figure_terms exclusions)
    checked_pairs = {
        (str(l.get("original_text", "")).strip(), str(l.get("expected_text", "")).strip())
        for l in labels
        if isinstance(l, dict)
    }
    excluded = _glossary_exclusions(spec)
    if lang == "en":
        raw = input_dir / "terms.json"
        obj = read_json_strict(raw) if raw.is_file() else {}
        entries = obj.get("terms", obj.get("glossary", obj.get("mappings", []))) if isinstance(obj, dict) else obj
        reversible = {
            (str(r.get("en")), str(r.get("zh")))
            for r in (entries if isinstance(entries, list) else [])
            if isinstance(r, dict) and r.get("en") and r.get("zh") and not r.get("source") and not r.get("target")
        }
        req_terms = [
            {**t, "source": t["target"], "target": t["source"]} if (t.get("source"), t.get("target")) in reversible else t
            for t in req_terms
        ]
    for t in req_terms:
        src_t, tgt_t = str(t.get("source", "")).strip(), str(t.get("target", "")).strip()
        if not (src_t and tgt_t):
            continue
        if (src_t, tgt_t) in excluded or (src_t, "") in excluded:
            continue
        if (src_t, tgt_t) not in checked_pairs:
            # In bilingual mode with non-explicit en/zh rows, also allow reversed orientation if user noted zh->en
            if lang == "bilingual" and not t.get("explicit_dir", True) and (tgt_t, src_t) in checked_pairs:
                continue
            errors.append(f"terms_glossary_mismatch: required mapping `{src_t} => {tgt_t}` missing or altered in labels[]")

    for l in labels:
        if isinstance(l, dict) and not l.get("verified_in_figure", False):
            errors.append(f"unverified_label_in_figure: `{l.get('label_id')}` (`{l.get('expected_text')}`)")

    import typeset as _ts

    ids: set[str] = set()
    for job in labels:
        if not isinstance(job, dict):
            continue
        ident = job.get("label_id")
        if not isinstance(ident, str) or not ident or ident in ids:
            errors.append("missing or duplicate label_id")
            continue
        ids.add(ident)
        try:
            _ts.check_language(job, lang)
        except ValueError as exc:
            errors.append(f"{ident}: {exc}")
        if not str(job.get("expected_text") or "").strip() and job.get("action") != "delete":
            errors.append("empty replacement without delete action")
        if job.get("action") == "delete" and job.get("expected_text") != "":
            errors.append("delete must have empty target")
        if job.get("verified_in_figure") is True:
            job["status"] = "verified"
        elif job.get("status") == "verified":
            job["status"] = "pending"

    pixel: dict[str, Any] = {}
    evidence: Any = None
    composite_ev: Any = None
    audit_meta: Any = None
    src = _find_source_image(input_dir, case_obj) or (input_dir / "original.png")
    protected_boxes = spec.get("protected_boxes") if isinstance(spec.get("protected_boxes"), list) else []

    try:
        explicit = [x["box"] for x in labels if isinstance(x, dict) and x.get("box")]
        boxes = spec.get("edit_boxes") or explicit

        # Load composite report first if Track A (model_composite)
        comp_rep_name = spec.get("composite_report")
        if not comp_rep_name and edit_mode == "model_composite":
            for cand_rep in ("composite_report.json", "composite-report.json"):
                if (work_dir / cand_rep).is_file():
                    comp_rep_name = cand_rep
                    break
        if comp_rep_name:
            cp = (work_dir / comp_rep_name).resolve()
            if not cp.is_relative_to(work_dir.resolve()):
                raise ValueError("composite_report outside work")
            if not cp.is_file() and comp_rep_name in ("composite-report.json", "composite_report.json"):
                twin = "composite_report.json" if comp_rep_name == "composite-report.json" else "composite-report.json"
                twin_p = (work_dir / twin).resolve()
                if twin_p.is_file() and twin_p.is_relative_to(work_dir.resolve()):
                    cp = twin_p
            composite_ev = read_json_strict(cp)
            if primary_path.is_file() and composite_ev.get("output_sha256") and composite_ev.get("output_sha256") != sha256_file(primary_path):
                warnings.append("composite_report_sha_differs_from_delivered_figure")
            if src.is_file() and composite_ev.get("source_sha256") and composite_ev.get("source_sha256") != sha256_file(src):
                warnings.append("composite_report_source_sha_differs")
            out_chg_ev = composite_ev.get("after_outside_changed_pixels", composite_ev.get("outside_changed_pixels", 0))
            if out_chg_ev:
                warnings.append(
                    f"composite_outside_changed_pixels_nonzero: {out_chg_ev} "
                    f"(mae={composite_ev.get('after_outside_mae', composite_ev.get('mae'))}, ssim={composite_ev.get('after_outside_ssim', composite_ev.get('ssim'))})"
                )
            prot_after_mae = composite_ev.get("after_protected_mae")
            if prot_after_mae is not None and float(prot_after_mae) > 0.0:
                warnings.append(f"composite_protected_region_drift: after_protected_mae={prot_after_mae}")
            if not boxes and isinstance(composite_ev.get("edit_boxes"), list):
                boxes = composite_ev["edit_boxes"]

        if edit_mode != "model_full_canvas":
            if explicit and (len(explicit) != len(labels) or (spec.get("edit_boxes") and boxes != explicit)):
                warnings.append("incomplete_or_inconsistent_label_boxes")
            for i, box in enumerate(boxes):
                if any(_ts.overlap(box, v) for v in boxes[:i] + protected_boxes):
                    warnings.append(f"box_overlap_advisory: {box}")
            # Keep 1-to-1 check advisory outside strict typeset mode so multi-label boxes never cause false partial
            if edit_mode == "typeset" and len(boxes) != len(labels):
                errors.append("each label requires its own edit box")
            elif not (composite_ev and composite_ev.get("auto_detected_boxes")) and len(boxes) != len(labels):
                warnings.append(f"box_count_differs_from_label_count: boxes={len(boxes)} labels={len(labels)}")

        if spec.get("typeset_report"):
            rp = (work_dir / spec["typeset_report"]).resolve()
            if not rp.is_relative_to(work_dir.resolve()):
                raise ValueError("typeset_report outside work")
            evidence = read_json_strict(rp)
            ev_regions = evidence.get("regions") if isinstance(evidence.get("regions"), list) else []
            for job, r in zip(labels, ev_regions):
                if not isinstance(job, dict) or not isinstance(r, dict):
                    continue
                if job.get("action") == "delete":
                    continue
                visible = r.get("visible_pixels_by_line", [])
                lines = str(r.get("text", "")).split("\n")
                if not visible or len(visible) != len(lines) or not all(isinstance(c, int) and c > 0 for c in visible):
                    errors.append("missing visible text line")
                actual = str(job.get("display_text", job.get("expected_text", "")))
                cmp_actual = actual
                for fb in (r.get("symbol_fallbacks") or []):
                    if isinstance(fb, dict) and fb.get("from") and fb.get("to"):
                        cmp_actual = cmp_actual.replace(str(fb["from"]), str(fb["to"]))
                if re.sub(r"\s+", "", cmp_actual) != re.sub(r"\s+", "", str(r.get("text", ""))):
                    errors.append("rendered text differs from label")
                if len(lines) < len(actual.split("\n")):
                    errors.append("missing line break")
            if primary_path.is_file() and evidence.get("output_sha256") != sha256_file(primary_path):
                errors.append("stale typeset image")
            if src.is_file() and evidence.get("input_sha256") != sha256_file(src):
                errors.append("stale input")
            if evidence.get("edit_boxes") != boxes:
                errors.append("typeset box mismatch")
            if [(r.get("label_id"), r.get("expected_text")) for r in ev_regions if isinstance(r, dict)] != [
                (r.get("label_id"), r.get("expected_text")) for r in labels if isinstance(r, dict)
            ]:
                errors.append("typeset label mismatch")
            if [(r.get("display_text", r.get("expected_text")), r.get("erase_box")) for r in ev_regions if isinstance(r, dict)] != [
                (r.get("display_text", r.get("expected_text")), r.get("erase_box")) for r in labels if isinstance(r, dict)
            ]:
                errors.append("typeset display or erase region mismatch")
            if any(isinstance(x, dict) and x.get("display_text") and x.get("box") != box for x, box in zip(labels, boxes)):
                errors.append("label box mismatch")

        if primary_path.is_file():
            if edit_mode == "model_full_canvas":
                pixel = inspect_png(src, primary_path, [], allow_resize=True, protected_boxes=protected_boxes)
                max_mae = float(spec.get("max_protected_mae", 12.0))
                if pixel.get("protected_mae") is not None and pixel["protected_mae"] > max_mae:
                    errors.append(f"protected_region_drift_too_high: mae={pixel['protected_mae']} > {max_mae}")
                if pixel.get("registered_comparison"):
                    warnings.append(f"figure size {pixel['size']} differed from source {pixel.get('source_size')}; consider composite registration")
            else:
                pixel = inspect_png(src, primary_path, boxes, allow_resize=False, protected_boxes=protected_boxes)
                if pixel.get("outside_changed_pixels"):
                    warnings.append(
                        f"outside_target_region_changed: {pixel['outside_changed_pixels']} px "
                        f"(mae={pixel.get('outside_mae')}, ssim={pixel.get('outside_ssim')})"
                    )
                if src.is_file() and not boxes:
                    warnings.append("no_edit_boxes_specified_for_outside_drift_check")
            # Emit 3x zoomed visual audit sheet in /app/work whenever original & output exist
            if src.is_file():
                try:
                    audit_meta = _ts.render_audit_sheet(src, primary_path, boxes, work_dir / "audit_sheet.png", labels=labels)
                except Exception:
                    audit_meta = None
        if not src.is_file() and any(
            item.get("path", "").endswith("/original.png")
            for item in (case_obj.get("input_files", []) if isinstance(case_obj.get("input_files"), list) else [])
            if isinstance(item, dict)
        ):
            errors.append("required original.png missing")
    except Exception as exc:
        errors.append("image_check:" + str(exc))

    if spec.get("font_rules_followed") is not True:
        errors.append("check font rules")
    verified = sum(isinstance(x, dict) and x.get("verified_in_figure") is True for x in labels)
    if verified != len(labels):
        errors.append("unverified labels")

    # Enforce /app/output hygiene (clean stray drafts / wrong-language copies, warn on unexpected extra images)
    _clean_and_audit_output_hygiene(
        output_dir,
        set(delivered_images),
        lang,
        bool(spec.get("clean_stray_outputs", True)),
        warnings,
    )

    non_target_fidelity = {
        "outside_changed_pixels": (composite_ev or {}).get("after_outside_changed_pixels", pixel.get("outside_changed_pixels")),
        "outside_mae": (composite_ev or {}).get("after_outside_mae", pixel.get("outside_mae")),
        "outside_ssim": (composite_ev or {}).get("after_outside_ssim", pixel.get("outside_ssim")),
        "outside_luma_corr": (composite_ev or {}).get("after_outside_luma_corr", pixel.get("outside_luma_corr")),
        "protected_mae": pixel.get("protected_mae", (composite_ev or {}).get("after_protected_mae")),
    }

    primary_verif_json = contract_targets["verif_json"][0] if contract_targets["verif_json"] else "labels_check.json"
    primary_verif_md = contract_targets["verif_md"][0] if contract_targets["verif_md"] else "label_verification.md"

    labels_check = {
        "case_id": cid,
        "engine_version": ENGINE_VERSION,
        "edit_mode": edit_mode,
        "requested_language_mode": lang,
        "figure_path": primary_image,
        "font_rules_followed": bool(spec.get("font_rules_followed", False)),
        "non_target_graphics_preserved": bool(spec.get("non_target_graphics_preserved", False)),
        "terms_glossary_count": len(req_terms),
        "not_in_figure_terms_count": len(spec.get("not_in_figure_terms", [])) if isinstance(spec.get("not_in_figure_terms"), list) else 0,
        "labels_verified_count": verified,
        "figure_sha256": sha256_file(primary_path) if primary_path.is_file() else None,
        "non_target_fidelity": non_target_fidelity,
        "pixel_check": pixel,
        "composite": composite_ev,
        "typesetting": evidence,
        "audit_sheet": audit_meta,
        "warnings": warnings,
        "errors": errors,
        "labels": labels,
    }
    verif_md_text = _render_label_verification_md(
        cid, lang, edit_mode, primary_image, labels, pixel, composite_ev, warnings, errors
    )

    # Always write labels_check.json, label_verification.json, label_verification.md + any contract-specified aliases
    written_verif_jsons = {"labels_check.json", "label_verification.json"} | set(contract_targets["verif_json"])
    written_verif_mds = {"label_verification.md"} | set(contract_targets["verif_md"])
    for rel_j in sorted(written_verif_jsons):
        write_json_lf(output_dir / rel_j, labels_check)
    for rel_m in sorted(written_verif_mds):
        write_text_lf(output_dir / rel_m, verif_md_text)
    write_text_lf(output_dir / "verify_labels_fix.py", _render_verify_script())

    base_result: dict[str, Any] = {
        "case_id": cid,
        "status": "completed" if not errors else "partial",
        "figure": primary_image,
        "labels_check": primary_verif_json if primary_verif_json == "labels_check.json" else "labels_check.json",
        "label_verification": "label_verification.json",
        "label_verification_md": primary_verif_md,
        "requested_language_mode": lang,
        "edit_mode": edit_mode,
        "labels_verified_count": verified,
        "uncertainty": errors if errors else warnings,
    }

    contract = case_obj.get("output_contract", {})
    contract_full = {**(contract if isinstance(contract, dict) else {}), **extract_contract_schema(case_obj)}
    props_map = contract_full.get("properties") if isinstance(contract_full.get("properties"), dict) else {}
    req_field_names = set(contract_full.get("required_fields") or []) | set(props_map.keys()) | {
        k for k in contract_full if isinstance(k, str) and k not in ("required_files", "required_fields", "properties", "type", "required", "additionalProperties", "notes", "description", "format", "title")
    }
    summary_str = (
        f"Verified {verified}/{len(labels)} label(s) in {primary_image} (language={lang}, mode={edit_mode}, "
        f"outside_changed_pixels={non_target_fidelity['outside_changed_pixels']}, ssim={non_target_fidelity['outside_ssim']})."
    )
    alias_values: dict[str, Any] = {
        "output_image": primary_image,
        "corrected_figure": primary_image,
        "image": primary_image,
        "output_figure": primary_image,
        "verification_report": primary_verif_md,
        "verification_json": primary_verif_json,
        "target_language": lang,
        "language_mode": lang,
        "non_target_fidelity": non_target_fidelity,
        "summary": summary_str,
        "warnings": warnings,
        "limitations": warnings,
    }
    for fname in req_field_names:
        if fname not in base_result and fname in alias_values:
            base_result[fname] = alias_values[fname]

    for extra_key in ("contract_fields", "result_extra"):
        if isinstance(spec.get(extra_key), dict):
            for k, v in spec[extra_key].items():
                if k not in base_result:
                    base_result[k] = v
    if isinstance(spec.get("result_overrides"), dict):
        for k, v in spec["result_overrides"].items():
            if k != "case_id":
                base_result[k] = v

    if isinstance(contract, dict):
        for k, v in contract.items():
            if isinstance(v, dict) and v.get("type") == "path":
                rel = v.get("value") or base_result.get(k)
                if isinstance(rel, str) and rel and not pathlib.Path(rel).is_absolute() and ".." not in pathlib.Path(rel).parts and (output_dir / rel).is_file():
                    base_result[k] = rel
                elif v.get("required", True):
                    errors.append("missing contract path: " + k)

    if errors:
        base_result["status"] = "partial"
        base_result["uncertainty"] = errors
        labels_check["errors"] = errors
        for rel_j in sorted(written_verif_jsons):
            write_json_lf(output_dir / rel_j, labels_check)

    adapted = adapt_result_to_contract(base_result, case_obj)
    write_json_lf(output_dir / "result.json", adapted)
    clear_checkpoint_marker(work_dir)
    check = validate_harness_contract(output_dir / "result.json", case_p if case_p.is_file() else None, work_dir)
    if check["errors"]:
        errors.extend(check["errors"])
        base_result["status"] = "partial"
        base_result["uncertainty"] = errors
        labels_check["errors"] = errors
        for rel_j in sorted(written_verif_jsons):
            write_json_lf(output_dir / rel_j, labels_check)
        write_json_lf(output_dir / "result.json", adapt_result_to_contract(base_result, case_obj))

    write_json_lf(
        output_dir / "validation.json",
        {
            "case_id": cid,
            "engine_version": ENGINE_VERSION,
            "edit_mode": edit_mode,
            "figure_path": primary_image,
            "passed": bool(len(errors) == 0),
            "status": "PASS" if not errors else "FAIL",
            "warnings": warnings,
            "errors": errors,
        },
    )
    if errors:
        print(f"BUILD FAIL ({len(errors)} issue(s)): {errors}")
        return 1 if args.strict else 0
    print(f"BUILD PASS: case_id={cid} figure={primary_image} mode={edit_mode} lang={lang} labels={len(labels)} warnings={len(warnings)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scientific Figure Text & Bilingual Label Guard v5.0.0 (G04).")
    sub = parser.add_subparsers(dest="command", required=True)

    p_i = sub.add_parser("init", help="Inspect inputs, discover container fonts, render coordinate grid, and write starter spec")
    p_i.add_argument("--case", required=True)
    p_i.add_argument("--input", required=True)
    p_i.add_argument("--work", required=True)
    p_i.add_argument("--output", required=True)

    for cname in ("composite", "guard-composite"):
        p_c = sub.add_parser(cname, help="Auto-register image-model edit and feather-composite authorized boxes with zero drift")
        p_c.add_argument("--source", required=True, help="Original figure path (e.g. /input/original.png)")
        p_c.add_argument("--edited", required=True, help="Raw model-edited image path (e.g. /app/work/model_edited.png)")
        p_c.add_argument("--spec", default="", help="Optional labels-spec.json providing edit_boxes and protected_boxes")
        p_c.add_argument("--output", required=True, help="Output figure path (e.g. /app/output/figure.png)")
        p_c.add_argument("--work", required=True, help="Working directory for composite_report.json and 3x audit_sheet.png")
        p_c.add_argument("--feather", type=int, default=3, help="Interior feather width in pixels (default 3)")
        p_c.add_argument("--tone-match", action="store_true", help="Align local border brightness between model edit and original")
        p_c.add_argument("--auto-boxes", action="store_true", help="Auto-detect changed regions if boxes are omitted in spec")
        p_c.add_argument("--diff-threshold", type=int, default=32, help="RGB diff threshold for auto-box detection (default 32)")
        p_c.add_argument("--report-name", default="composite-report.json", help="Report filename inside --work")

    p_b = sub.add_parser("build", help="Audit figure, glossary, language mode, and write label_verification & result.json")
    p_b.add_argument("--spec", required=True)
    p_b.add_argument("--case", required=True)
    p_b.add_argument("--input", required=True)
    p_b.add_argument("--work", required=True)
    p_b.add_argument("--output", required=True)
    p_b.add_argument("--strict", action="store_true", help="Exit non-zero if any audit error is present")

    args = parser.parse_args(argv)
    if args.command == "init":
        return cmd_init(args)
    if args.command in ("composite", "guard-composite"):
        return cmd_composite(args)
    return cmd_build(args)


if __name__ == "__main__":
    sys.exit(main())
