#!/usr/bin/env python3
"""Academic Presentation Generation, Template Adaptation & Local Editing Engine (v1.0.0).

Zero-dependency Python 3.9+ stdlib core (native PPTX/DOCX/PDF/MD/CSV inventory + valid OpenXML
`.pptx` fallback) with automatic `python-pptx` master/layout-preserving deck building & localized
editing plus optional headless LibreOffice PDF + per-slide PNG visual-inspection rendering:
  1. `init`: Profiles 100pct of `/input/` sources (research papers PDF/MD/TXT/TeX/DOCX/JSON,
     data tables CSV/TSV, image figures PNG/JPG/SVG, and template/starting `.pptx` master layouts,
     placeholders, slide dimensions, and existing slide text/notes); emits 32 KB `corpus-digest.md`,
     `pptx-inventory.json`, `inputs-inventory.csv`, prefilled `deck-spec.starter.json`, and an honest
     `partial` checkpoint.
  2. `build`: Builds or locally edits an openable `.pptx` deck (`from_template` or `edit_existing`)
     while enforcing 10 deterministic academic-presentation guardrails:
     (1) Fixed audience, time budget, and exact `slide_count_target` compliance,
     (2) Anti-wall-of-text readability check (`<= 6` bullets and `<= 140` words / `<= 280` CJK chars per slide),
     (3) Verbatim source-anchor quote grounding (`snap_quote_5level`) & numeric-token preservation on slides,
     (4) Mandatory `narrative_role`, `speaker_notes`, and `source_anchors[]` for every slide,
     (5) Real `/input/` image asset binding (blocks placeholder-image strings and missing files),
     (6) Master/layout preservation when opening `/input/` template or starting `.pptx` (`python-pptx`)
         plus slide-level before/after diff ledger (`slide-diff-ledger.json`),
     (7) Openable `.pptx` ZIP/XML structural verification (`ppt/presentation.xml` + all `slide*.xml`),
     (8) Optional headless LibreOffice PDF + per-slide PNG rendering for visual overflow/clipping QA,
     (9) Clause-level honesty guard (blocks claiming technical file checks certify scientific quality
         or fabricating unseen experimental data),
     (10) Standalone `verify_pptx_deck.py`, `slide-plan-table.csv`, `speaker-notes.md`,
          `slide-diff-ledger.json`, `input-provenance-audit.json`, `operations-log.json`,
          `result.json`, and `validation.json`.
"""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse
import contextlib
import csv
import datetime
import io
import json
import pathlib
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from typing import Any
from xml.sax.saxutils import escape as xml_escape

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from core_guardrails import (
    adapt_result_to_contract,
    clear_checkpoint_marker,
    extract_contract_schema,
    extract_numeric_tokens,
    map_status_to_enum,
    parse_status_enum,
    read_json_strict,
    sha256_file,
    snap_quote_5level,
    try_import_optional,
    validate_harness_contract,
    write_early_checkpoint,
    write_json_lf,
    write_text_lf,
)

ENGINE_VERSION = "1.0.0"

SKIP_META = {"case.json", "sample-case.json", "task.md", "readme.md"}
TEXT_EXTS = {".md", ".txt", ".tex", ".json", ".yaml", ".yml", ".csv", ".tsv", ".bib"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".svg"}
PPTX_EXTS = {".pptx"}
DOCX_EXTS = {".docx"}

A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

PLACEHOLDER_IMG_RE = re.compile(r"(?:placeholder|dummy|tbd_fig|fake_chart|todo_image)", re.I)
CERTIFY_OVERCLAIM_RE = re.compile(
    r"(?:"
    r"\btechnical\s+file\s+checks?\s+(?:certif(?:y|ies)|prove[sd]?|guarantee[sd]?)\s+(?:presentation\s+)?(?:science|quality)\b"
    r"|\bcertified\s+scientifically\s+valid\s+by\s+file\s+check\b"
    r"|技术文件检查已证明科学质量"
    r")",
    re.I,
)
NEGATION_RE = re.compile(
    r"\b(?:neither|nor|not|no|never|without|cannot|can't|do\s+not|does\s+not|did\s+not|avoid|refuse)\b|不证明|不能证明|不代表|并未|没有|严禁",
    re.I,
)


def _has_unnegated_claim(text: str) -> list[str]:
    hits: list[str] = []
    for m in CERTIFY_OVERCLAIM_RE.finditer(text or ""):
        ctx = text[max(0, m.start() - 90): m.start()]
        clause = re.split(r"[.!?\n。！？;；]", ctx)[-1]
        if NEGATION_RE.search(clause):
            continue
        hits.append(m.group(0))
    return hits


def _safe_rel(path: pathlib.Path, root: pathlib.Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except Exception:
        return path.name


def _extract_pdf_text(path: pathlib.Path) -> tuple[str, str]:
    try:
        with contextlib.redirect_stdout(sys.stderr):
            try:
                import pymupdf as _pdf_mod  # type: ignore
            except ImportError:
                import fitz as _pdf_mod  # type: ignore
        try:
            _pdf_mod.TOOLS.mupdf_display_errors(False)
        except Exception:
            pass
        doc = _pdf_mod.open(str(path))
        pages = []
        for idx, page in enumerate(doc, 1):
            t = (page.get_text("text") or "").strip()
            if t:
                pages.append(f"[Page {idx}]\n{t}")
        doc.close()
        if pages:
            return "\n\n".join(pages), ""
    except Exception:
        pass
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        try:
            p = subprocess.run([pdftotext, "-layout", str(path), "-"], capture_output=True, text=True, timeout=30)
            if p.returncode == 0 and p.stdout.strip():
                return p.stdout, ""
        except Exception:
            pass
    return "", "pdf_extraction_unavailable_or_empty"


def _extract_docx_text(path: pathlib.Path) -> tuple[str, str]:
    try:
        with zipfile.ZipFile(path, "r") as zf:
            if "word/document.xml" not in zf.namelist():
                return "", "docx_missing_document_xml"
            root = ET.fromstring(zf.read("word/document.xml"))
            paras = []
            for pel in root.iter(f"{{{W_NS}}}p"):
                line = "".join(t.text or "" for t in pel.iter(f"{{{W_NS}}}t")).strip()
                if line:
                    paras.append(line)
            return "\n\n".join(paras), ""
    except Exception as exc:
        return "", f"docx_error:{type(exc).__name__}"


def _inspect_pptx(path: pathlib.Path) -> tuple[dict[str, Any], str]:
    """Inspect .pptx master layouts, slide dimensions, and existing slides (python-pptx or stdlib XML)."""
    pptx_mod = try_import_optional("pptx")
    if pptx_mod is not None:
        try:
            prs = pptx_mod.Presentation(str(path))
            layouts = []
            for idx, lay in enumerate(prs.slide_layouts):
                phs = [{"idx": ph.placeholder_format.idx, "name": ph.name} for ph in lay.placeholders]
                layouts.append({"index": idx, "name": lay.name, "placeholders": phs})
            slides = []
            for sidx, sl in enumerate(prs.slides, 1):
                texts = []
                title_txt = ""
                if sl.shapes.title and sl.shapes.title.has_text_frame:
                    title_txt = sl.shapes.title.text_frame.text.strip()
                for sh in sl.shapes:
                    if sh.has_text_frame:
                        t = sh.text_frame.text.strip()
                        if t:
                            texts.append(t)
                notes_txt = ""
                if sl.has_notes_slide and sl.notes_slide.notes_text_frame:
                    notes_txt = sl.notes_slide.notes_text_frame.text.strip()
                slides.append({
                    "slide_number": sidx,
                    "layout_name": sl.slide_layout.name if sl.slide_layout else "",
                    "title": title_txt,
                    "text_preview": " | ".join(texts)[:500],
                    "notes_preview": notes_txt[:300],
                    "shape_count": len(sl.shapes),
                })
            return {
                "slide_count": len(slides),
                "width_in": round(prs.slide_width / 914400.0, 2),
                "height_in": round(prs.slide_height / 914400.0, 2),
                "layouts": layouts,
                "slides": slides,
            }, ""
        except Exception:
            pass

    # Pure-stdlib XML fallback
    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = zf.namelist()
            slide_files = sorted(
                [n for n in names if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
                key=lambda s: int(re.findall(r"\d+", s)[-1]),
            )
            layout_files = sorted([n for n in names if re.match(r"^ppt/slideLayouts/slideLayout\d+\.xml$", n)])
            layouts = []
            for idx, lf in enumerate(layout_files):
                lroot = ET.fromstring(zf.read(lf))
                cSld = lroot.find(f"{{{P_NS}}}cSld")
                lname = cSld.attrib.get("name", f"Layout_{idx}") if cSld is not None else f"Layout_{idx}"
                layouts.append({"index": idx, "name": lname, "placeholders": []})
            slides = []
            for sidx, sf in enumerate(slide_files, 1):
                sroot = ET.fromstring(zf.read(sf))
                txts = [t.text.strip() for t in sroot.iter(f"{{{A_NS}}}t") if t.text and t.text.strip()]
                slides.append({
                    "slide_number": sidx,
                    "layout_name": "",
                    "title": txts[0] if txts else "",
                    "text_preview": " | ".join(txts)[:500],
                    "notes_preview": "",
                    "shape_count": sum(1 for _ in sroot.iter(f"{{{P_NS}}}sp")),
                })
            return {
                "slide_count": len(slides),
                "width_in": 13.33,
                "height_in": 7.5,
                "layouts": layouts,
                "slides": slides,
            }, ""
    except Exception as exc:
        return {}, f"pptx_parse_error:{type(exc).__name__}"


# ---------- Pure-stdlib OpenXML PPTX Writer (Fallback when python-pptx unavailable) ----------

def _write_stdlib_pptx(pptx_path: pathlib.Path, deck_title: str, slides_spec: list[dict[str, Any]]) -> None:
    """Emit a standards-compliant 16:9 widescreen OpenXML `.pptx` with notes in pure stdlib."""
    n = len(slides_spec)
    ct_overrides = [
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>',
        '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>',
        '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>',
    ]
    pres_rels = [
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>'
    ]
    sld_id_lst = []
    for i in range(1, n + 1):
        ct_overrides.append(f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>')
        ct_overrides.append(f'<Override PartName="/ppt/notesSlides/notesSlide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>')
        rid = f"rId{i + 1}"
        pres_rels.append(f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{i}.xml"/>')
        sld_id_lst.append(f'<p:sldId id="{255 + i}" r:id="{rid}"/>')

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        '<Default Extension="xml" ContentType="application/xml"/>\n'
        + "\n".join(ct_overrides) + "\n</Types>\n"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>\n'
        '</Relationships>\n'
    )
    pres_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<p:presentation xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}">\n'
        '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>\n'
        '<p:sldIdLst>\n' + "\n".join(sld_id_lst) + '\n</p:sldIdLst>\n'
        '<p:sldSz cx="12192000" cy="6858000" type="screen16x9"/>\n'
        '<p:notesSz cx="6858000" cy="9144000"/>\n'
        '</p:presentation>\n'
    )
    pres_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        + "\n".join(pres_rels) + "\n</Relationships>\n"
    )
    master_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<p:sldMaster xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}">'
        '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld>'
        '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
        '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>'
        '</p:sldMaster>\n'
    )
    master_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>\n'
        '</Relationships>\n'
    )
    layout_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<p:sldLayout xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}" type="obj" preserve="1">'
        '<p:cSld name="Title and Content"><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld>'
        '</p:sldLayout>\n'
    )
    layout_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/>\n'
        '</Relationships>\n'
    )

    pptx_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(pptx_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types.encode("utf-8"))
        zf.writestr("_rels/.rels", root_rels.encode("utf-8"))
        zf.writestr("ppt/presentation.xml", pres_xml.encode("utf-8"))
        zf.writestr("ppt/_rels/presentation.xml.rels", pres_rels_xml.encode("utf-8"))
        zf.writestr("ppt/slideMasters/slideMaster1.xml", master_xml.encode("utf-8"))
        zf.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", master_rels.encode("utf-8"))
        zf.writestr("ppt/slideLayouts/slideLayout1.xml", layout_xml.encode("utf-8"))
        zf.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", layout_rels.encode("utf-8"))

        for idx, sl in enumerate(slides_spec, 1):
            stitle = str(sl.get("title", "")).strip() or f"Slide {idx}"
            bullets = [str(b).strip() for b in sl.get("bullets", []) if str(b).strip()]
            footer = str(sl.get("source_footer", "")).strip() or f"{deck_title} | Slide {idx}/{n}"
            notes = str(sl.get("speaker_notes", "")).strip()
            bullet_paras = "".join(
                f'<a:p><a:r><a:rPr lang="en-US" sz="1800"/><a:t>• {xml_escape(b)}</a:t></a:r></a:p>'
                for b in bullets
            ) or '<a:p><a:r><a:rPr lang="en-US" sz="1800"/><a:t> </a:t></a:r></a:p>'

            slide_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                f'<p:sld xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}"><p:cSld><p:spTree>'
                '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
                '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Title 1"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
                '<p:spPr><a:xfrm><a:off x="609600" y="381000"/><a:ext cx="10972800" cy="914400"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
                f'<p:txBody><a:bodyPr wrap="square"/><a:lstStyle/><a:p><a:r><a:rPr lang="en-US" sz="2800" b="1"/><a:t>{xml_escape(stitle)}</a:t></a:r></a:p></p:txBody></p:sp>'
                '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Content 2"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
                '<p:spPr><a:xfrm><a:off x="609600" y="1463040"/><a:ext cx="10972800" cy="4572000"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
                f'<p:txBody><a:bodyPr wrap="square"/><a:lstStyle/>{bullet_paras}</p:txBody></p:sp>'
                '<p:sp><p:nvSpPr><p:cNvPr id="4" name="Footer 3"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
                '<p:spPr><a:xfrm><a:off x="609600" y="6248400"/><a:ext cx="10972800" cy="381000"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
                f'<p:txBody><a:bodyPr wrap="square"/><a:lstStyle/><a:p><a:r><a:rPr lang="en-US" sz="1100"/><a:t>{xml_escape(footer)}</a:t></a:r></a:p></p:txBody></p:sp>'
                '</p:spTree></p:cSld></p:sld>\n'
            )
            slide_rels = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>\n'
                f'<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide" Target="../notesSlides/notesSlide{idx}.xml"/>\n'
                '</Relationships>\n'
            )
            notes_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                f'<p:notes xmlns:a="{A_NS}" xmlns:r="{R_NS}" xmlns:p="{P_NS}"><p:cSld><p:spTree>'
                '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
                '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Notes Placeholder"/><p:cNvSpPr/><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr>'
                f'<p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang="en-US" sz="1200"/><a:t>{xml_escape(notes)}</a:t></a:r></a:p></p:txBody></p:sp>'
                '</p:spTree></p:cSld></p:notes>\n'
            )
            notes_rels = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
                f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="../slides/slide{idx}.xml"/>\n'
                '</Relationships>\n'
            )
            zf.writestr(f"ppt/slides/slide{idx}.xml", slide_xml.encode("utf-8"))
            zf.writestr(f"ppt/slides/_rels/slide{idx}.xml.rels", slide_rels.encode("utf-8"))
            zf.writestr(f"ppt/notesSlides/notesSlide{idx}.xml", notes_xml.encode("utf-8"))
            zf.writestr(f"ppt/notesSlides/_rels/notesSlide{idx}.xml.rels", notes_rels.encode("utf-8"))


def _build_pptx_deck(
    pptx_path: pathlib.Path,
    spec: dict[str, Any],
    input_dir: pathlib.Path,
) -> tuple[str, list[dict[str, Any]], list[str]]:
    """Build or locally edit a real `.pptx` using python-pptx (preserving masters/layouts) or stdlib fallback."""
    mode = str(spec.get("mode", "from_template")).strip().lower()
    template_rel = str(spec.get("template_rel", "")).strip()
    starting_rel = str(spec.get("starting_deck_rel", "")).strip()
    deck_title = str(spec.get("deck_title", "Academic Presentation")).strip()
    slides_spec = spec.get("slides", [])
    diffs: list[dict[str, Any]] = []
    notes: list[str] = []

    pptx_mod = try_import_optional("pptx")
    pptx_util = try_import_optional("pptx.util")
    if pptx_mod is None or pptx_util is None:
        _write_stdlib_pptx(pptx_path, deck_title, slides_spec)
        notes.append("python-pptx not installed locally; emitted standards-compliant OpenXML PPTX via pure-stdlib writer.")
        return "stdlib_ooxml", diffs, notes

    Presentation = pptx_mod.Presentation
    Inches = pptx_util.Inches
    Pt = pptx_util.Pt

    src_pptx: pathlib.Path | None = None
    if mode == "edit_existing" and starting_rel and (input_dir / starting_rel).is_file():
        src_pptx = input_dir / starting_rel
    elif template_rel and (input_dir / template_rel).is_file():
        src_pptx = input_dir / template_rel

    if src_pptx is not None:
        prs = Presentation(str(src_pptx))
    else:
        prs = Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)

    if mode == "edit_existing" and src_pptx is not None:
        # Preserve untouched slides byte-for-byte in structure; update targeted slides by slide_number
        for sl_spec in slides_spec:
            snum = int(sl_spec.get("slide_number", 0))
            if 1 <= snum <= len(prs.slides):
                sl = prs.slides[snum - 1]
                before_title = sl.shapes.title.text_frame.text.strip() if (sl.shapes.title and sl.shapes.title.has_text_frame) else ""
                if sl_spec.get("title") and sl.shapes.title and sl.shapes.title.has_text_frame:
                    sl.shapes.title.text_frame.text = str(sl_spec["title"]).strip()
                bullets = [str(b).strip() for b in sl_spec.get("bullets", []) if str(b).strip()]
                if bullets:
                    body_ph = None
                    for ph in sl.placeholders:
                        if ph.placeholder_format.idx != 0 and ph.has_text_frame:
                            body_ph = ph
                            break
                    if body_ph is not None:
                        tf = body_ph.text_frame
                        tf.clear()
                        for bi, btxt in enumerate(bullets):
                            p = tf.paragraphs[0] if bi == 0 else tf.add_paragraph()
                            p.text = btxt
                if sl_spec.get("speaker_notes"):
                    ns = sl.notes_slide
                    ns.notes_text_frame.text = str(sl_spec["speaker_notes"]).strip()
                diffs.append({
                    "slide_number": snum,
                    "action": "localized_update",
                    "before_title": before_title,
                    "after_title": str(sl_spec.get("title", before_title)),
                    "reason": str(sl_spec.get("edit_reason", "Targeted academic update")),
                })
            else:
                lay_idx = min(int(sl_spec.get("layout_index", 1)), max(0, len(prs.slide_layouts) - 1))
                sl = prs.slides.add_slide(prs.slide_layouts[lay_idx])
                if sl.shapes.title and sl.shapes.title.has_text_frame:
                    sl.shapes.title.text_frame.text = str(sl_spec.get("title", "")).strip()
                bullets = [str(b).strip() for b in sl_spec.get("bullets", []) if str(b).strip()]
                for ph in sl.placeholders:
                    if ph.placeholder_format.idx != 0 and ph.has_text_frame and bullets:
                        tf = ph.text_frame
                        tf.clear()
                        for bi, btxt in enumerate(bullets):
                            p = tf.paragraphs[0] if bi == 0 else tf.add_paragraph()
                            p.text = btxt
                        break
                if sl_spec.get("speaker_notes"):
                    sl.notes_slide.notes_text_frame.text = str(sl_spec["speaker_notes"]).strip()
                diffs.append({"slide_number": len(prs.slides), "action": "added_slide", "after_title": str(sl_spec.get("title", "")), "reason": str(sl_spec.get("edit_reason", "Added required slide"))})
    else:
        # Remove template sample slides if starting from a template with placeholder slides, preserving masters & layouts
        while len(prs.slides) > 0:
            rId = prs.slides._sldIdLst[0].rId
            prs.part.drop_rel(rId)
            del prs.slides._sldIdLst[0]

        for idx, sl_spec in enumerate(slides_spec, 1):
            default_lay = 0 if idx == 1 else (1 if len(prs.slide_layouts) > 1 else 0)
            lay_idx = min(int(sl_spec.get("layout_index", default_lay)), max(0, len(prs.slide_layouts) - 1))
            sl = prs.slides.add_slide(prs.slide_layouts[lay_idx])
            if sl.shapes.title and sl.shapes.title.has_text_frame:
                sl.shapes.title.text_frame.text = str(sl_spec.get("title", "")).strip()

            bullets = [str(b).strip() for b in sl_spec.get("bullets", []) if str(b).strip()]
            placed_body = False
            for ph in sl.placeholders:
                if ph.placeholder_format.idx != 0 and ph.has_text_frame:
                    tf = ph.text_frame
                    tf.clear()
                    for bi, btxt in enumerate(bullets):
                        p = tf.paragraphs[0] if bi == 0 else tf.add_paragraph()
                        p.text = btxt
                    placed_body = True
                    break
            if not placed_body and bullets:
                tb = sl.shapes.add_textbox(Inches(0.7), Inches(1.6), Inches(11.8), Inches(4.8))
                tf = tb.text_frame
                tf.word_wrap = True
                for bi, btxt in enumerate(bullets):
                    p = tf.paragraphs[0] if bi == 0 else tf.add_paragraph()
                    p.text = f"• {btxt}"
                    p.font.size = Pt(18)

            # Insert real figure image (aspect-ratio-locked by passing width only!)
            img_rel = str(sl_spec.get("image_rel", "")).strip()
            if img_rel:
                img_p = input_dir / img_rel
                if img_p.is_file() and img_p.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif"}:
                    sl.shapes.add_picture(str(img_p), Inches(7.2), Inches(1.7), width=Inches(5.4))

            if sl_spec.get("speaker_notes"):
                sl.notes_slide.notes_text_frame.text = str(sl_spec["speaker_notes"]).strip()

            diffs.append({
                "slide_number": idx,
                "action": "created_from_layout",
                "layout_index": lay_idx,
                "after_title": str(sl_spec.get("title", "")),
                "reason": str(sl_spec.get("narrative_role", "slide")),
            })

    pptx_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(pptx_path))
    return "python_pptx", diffs, notes


def _verify_pptx_package(pptx_path: pathlib.Path, expected_min_slides: int) -> tuple[bool, int, list[str]]:
    errs: list[str] = []
    if not pptx_path.is_file():
        return False, 0, ["academic-presentation.pptx missing"]
    try:
        with zipfile.ZipFile(pptx_path, "r") as zf:
            names = set(zf.namelist())
            for req in ("[Content_Types].xml", "_rels/.rels", "ppt/presentation.xml"):
                if req not in names:
                    errs.append(f"pptx_missing_part:{req}")
            if "ppt/presentation.xml" in names:
                ET.fromstring(zf.read("ppt/presentation.xml"))
            slide_files = sorted(n for n in names if re.match(r"^ppt/slides/slide\d+\.xml$", n))
            for sf in slide_files:
                ET.fromstring(zf.read(sf))
            if len(slide_files) < expected_min_slides:
                errs.append(f"pptx_slide_count_low: actual={len(slide_files)} < expected={expected_min_slides}")
            return (len(errs) == 0), len(slide_files), errs
    except Exception as exc:
        return False, 0, [f"pptx_corrupt:{type(exc).__name__}"]


def _try_render_previews(pptx_path: pathlib.Path, output_dir: pathlib.Path, skip: bool = False) -> dict[str, Any]:
    if skip:
        return {"pdf_rendered": False, "png_previews": [], "status": "preview_skipped_by_flag"}
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    info: dict[str, Any] = {"pdf_rendered": False, "png_previews": [], "status": "renderer_unavailable_local"}
    if not soffice:
        return info
    try:
        p = subprocess.run(
            [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(output_dir), str(pptx_path)],
            capture_output=True, text=True, timeout=35,
        )
        pdf_path = output_dir / f"{pptx_path.stem}.pdf"
        if p.returncode == 0 and pdf_path.is_file() and pdf_path.stat().st_size > 100:
            info["pdf_rendered"] = True
            info["pdf_file"] = pdf_path.name
            info["status"] = "pdf_rendered"
            pdftoppm = shutil.which("pdftoppm")
            if pdftoppm:
                r2 = subprocess.run(
                    [pdftoppm, "-png", "-r", "150", str(pdf_path), str(output_dir / f"{pptx_path.stem}-slide")],
                    capture_output=True, text=True, timeout=45,
                )
                if r2.returncode == 0:
                    pngs = sorted(x.name for x in output_dir.glob(f"{pptx_path.stem}-slide*.png"))
                    info["png_previews"] = pngs
                    if pngs:
                        info["status"] = "pdf_and_png_rendered"
    except Exception as exc:
        info["status"] = f"render_error:{type(exc).__name__}"
    return info


# ---------- Subcommand: init ----------

def cmd_init(args: argparse.Namespace) -> int:
    case_path = pathlib.Path(args.case)
    input_dir = pathlib.Path(args.input)
    work_dir = pathlib.Path(args.work)
    output_dir = pathlib.Path(args.output)
    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    case_obj = read_json_strict(case_path) if case_path.exists() else {}
    task_md = (input_dir / "task.md").read_text(encoding="utf-8", errors="replace") if (input_dir / "task.md").exists() else ""

    inventory: list[dict[str, Any]] = []
    unreadable: list[dict[str, Any]] = []
    pptx_details: list[dict[str, Any]] = []
    text_blobs: list[tuple[str, str]] = []
    image_rels: list[str] = []

    for p in sorted(input_dir.rglob("*")):
        if not p.is_file() or p.name.lower() in SKIP_META:
            continue
        rel = _safe_rel(p, input_dir)
        sha = sha256_file(p)
        ext = p.suffix.lower()
        size = p.stat().st_size
        if size == 0:
            rec = {"source_rel": rel, "kind": "unreadable_quarantined", "ext": ext, "bytes": 0, "sha256": sha, "readable": False, "issue": "empty_file"}
            inventory.append(rec)
            unreadable.append(rec)
            continue

        if ext in PPTX_EXTS:
            info, err = _inspect_pptx(p)
            if err:
                rec = {"source_rel": rel, "kind": "unreadable_quarantined", "ext": ext, "bytes": size, "sha256": sha, "readable": False, "issue": err}
                inventory.append(rec)
                unreadable.append(rec)
            else:
                pptx_details.append({"source_rel": rel, **info})
                inventory.append({"source_rel": rel, "kind": "pptx_deck_or_template", "ext": ext, "bytes": size, "sha256": sha, "readable": True, "issue": "", "slides": info["slide_count"]})
        elif ext == ".pdf":
            txt, err = _extract_pdf_text(p)
            if err or not txt.strip():
                rec = {"source_rel": rel, "kind": "unreadable_quarantined", "ext": ext, "bytes": size, "sha256": sha, "readable": False, "issue": err or "empty_pdf"}
                inventory.append(rec)
                unreadable.append(rec)
            else:
                inventory.append({"source_rel": rel, "kind": "source_paper_pdf", "ext": ext, "bytes": size, "sha256": sha, "readable": True, "issue": ""})
                text_blobs.append((rel, txt))
        elif ext in DOCX_EXTS:
            txt, err = _extract_docx_text(p)
            if err or not txt.strip():
                rec = {"source_rel": rel, "kind": "unreadable_quarantined", "ext": ext, "bytes": size, "sha256": sha, "readable": False, "issue": err}
                inventory.append(rec)
                unreadable.append(rec)
            else:
                inventory.append({"source_rel": rel, "kind": "source_docx", "ext": ext, "bytes": size, "sha256": sha, "readable": True, "issue": ""})
                text_blobs.append((rel, txt))
        elif ext in IMAGE_EXTS:
            image_rels.append(rel)
            inventory.append({"source_rel": rel, "kind": "figure_image_asset", "ext": ext, "bytes": size, "sha256": sha, "readable": True, "issue": ""})
        elif ext in TEXT_EXTS:
            raw = p.read_bytes()
            if b"\x00" in raw[:4096]:
                rec = {"source_rel": rel, "kind": "unreadable_quarantined", "ext": ext, "bytes": size, "sha256": sha, "readable": False, "issue": "binary_null_bytes"}
                inventory.append(rec)
                unreadable.append(rec)
            else:
                txt = raw.decode("utf-8-sig", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
                inventory.append({"source_rel": rel, "kind": "source_text_or_table", "ext": ext, "bytes": size, "sha256": sha, "readable": True, "issue": ""})
                text_blobs.append((rel, txt))
        else:
            inventory.append({"source_rel": rel, "kind": "companion_asset", "ext": ext, "bytes": size, "sha256": sha, "readable": True, "issue": ""})

    cid = str(case_obj.get("case_id", "UNKNOWN_CASE"))
    m_index = {
        "engine_version": ENGINE_VERSION,
        "case_id": cid,
        "generated_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "python_pptx_available": try_import_optional("pptx") is not None,
        "files_count": len(inventory),
        "pptx_files_count": len(pptx_details),
        "images_count": len(image_rels),
        "inventory": inventory,
        "unreadable_files": unreadable,
    }
    write_json_lf(work_dir / "material-index.json", m_index)
    write_json_lf(work_dir / "pptx-inventory.json", {"case_id": cid, "pptx_files": pptx_details, "image_assets": image_rels})

    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=["source_rel", "kind", "ext", "bytes", "readable", "slides", "issue"])
    w.writeheader()
    for it in inventory:
        w.writerow({k: it.get(k, "") for k in ("source_rel", "kind", "ext", "bytes", "readable", "slides", "issue")})
    write_text_lf(work_dir / "inputs-inventory.csv", buf.getvalue())

    digest = [
        f"# Academic Presentation Source & Template Digest — `{cid}`",
        "",
        f"- **Files**: `{len(inventory)}` | **PPTX Templates/Decks**: `{len(pptx_details)}` | **Figures**: `{len(image_rels)}` | **python-pptx**: `{m_index['python_pptx_available']}`",
        "",
        "## Exact `/input/case.json` Contract",
        "```json",
        json.dumps(case_obj, ensure_ascii=False, indent=2)[:5500],
        "```",
        "",
    ]
    if task_md.strip():
        digest.extend(["## `/input/task.md` Excerpt", task_md.strip()[:1600], ""])

    if pptx_details:
        digest.append("## PPTX Template & Starting-Deck Inventory\n")
        for pd in pptx_details:
            digest.append(f"### `{pd['source_rel']}` ({pd['width_in']}x{pd['height_in']} in, `{pd['slide_count']}` slides, `{len(pd['layouts'])}` layouts)")
            digest.append("- Layouts: " + ", ".join(f"[{l['index']}] {l['name']}" for l in pd["layouts"][:12]))
            for sl in pd["slides"][:15]:
                digest.append(f"  - Slide {sl['slide_number']} ({sl['layout_name']}): **{sl['title']}** — {sl['text_preview'][:180]}")
            digest.append("")

    if image_rels:
        digest.append("## Available Figure Assets Under `/input/`\n" + "\n".join(f"- `{r}`" for r in image_rels) + "\n")

    budget = 32000
    used = sum(len(x) + 1 for x in digest)
    if text_blobs and used < budget:
        digest.append("## Source Paper & Data Excerpts\n")
        per = max(1200, (budget - used - 500) // max(1, len(text_blobs)))
        for rel, txt in text_blobs:
            digest.extend([f"### `{rel}`", txt[:per].rstrip(), ""])
    write_text_lf(work_dir / "corpus-digest.md", "\n".join(digest))

    tpl_guess = pptx_details[0]["source_rel"] if pptx_details else ""
    src_guess = text_blobs[0][0] if text_blobs else ""
    starter = {
        "case_id": cid,
        "mode": "from_template",
        "template_rel": tpl_guess,
        "starting_deck_rel": "",
        "deck_title": "Academic Presentation Title",
        "audience": "Academic peer reviewers and domain researchers",
        "time_budget_minutes": 10,
        "slide_count_target": 6,
        "slides": [
            {
                "slide_number": 1,
                "layout_index": 0,
                "narrative_role": "title_and_core_thesis",
                "title": "Research Title & Core Contribution",
                "bullets": ["Concise key problem and headline result grounded verbatim in source."],
                "image_rel": "",
                "speaker_notes": "Introduce the research motivation, dataset scope, and headline takeaway within 60 seconds.",
                "source_anchors": [
                    {"source_rel": src_guess, "locator": "Abstract", "quote": "Verbatim quote from source paper."}
                ],
                "uncertainty_note": "State scope boundaries honestly.",
            }
        ],
        "exceptions": [],
        "contract_fields": {},
    }
    write_json_lf(work_dir / "deck-spec.starter.json", starter)

    ckpt_payload = adapt_result_to_contract(
        {
            "case_id": cid,
            "status": "partial",
            "summary": f"Inventoried {len(inventory)} input files ({len(pptx_details)} PPTX, {len(image_rels)} figures); awaiting slide deck build.",
            "slides_plan": [],
            "uncertainty": ["Initial presentation inventory checkpoint; editable PPTX not yet generated."],
        },
        case_obj,
    )
    write_early_checkpoint(output_dir / "result.json", work_dir, ckpt_payload)
    print(f"INIT OK: case_id={cid} files={len(inventory)} pptx={len(pptx_details)} imgs={len(image_rels)}")
    return 0


def _render_verify_script(expected_slides: int) -> str:
    return f"""#!/usr/bin/env python3
\"\"\"Standalone academic presentation deck & fidelity verifier (v{ENGINE_VERSION}).\"\"\"
import hashlib, json, pathlib, re, sys, zipfile
import xml.etree.ElementTree as ET

EXPECTED_MIN_SLIDES = {expected_slides}

def sha256_file(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

def main() -> int:
    out = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path(".")
    inp = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else pathlib.Path("/input")
    errs = []
    for req in ("result.json", "academic-presentation.pptx", "slide-plan-table.csv", "speaker-notes.md", "slide-diff-ledger.json"):
        if not (out / req).is_file():
            errs.append(f"missing_deliverable:{{req}}")
    pptx_p = out / "academic-presentation.pptx"
    if pptx_p.is_file():
        try:
            with zipfile.ZipFile(pptx_p, "r") as zf:
                ET.fromstring(zf.read("ppt/presentation.xml"))
                sfiles = [n for n in zf.namelist() if re.match(r"^ppt/slides/slide\\d+\\.xml$", n)]
                for sf in sfiles:
                    ET.fromstring(zf.read(sf))
                if len(sfiles) < EXPECTED_MIN_SLIDES:
                    errs.append(f"slide_count_mismatch:{{len(sfiles)}}<{{EXPECTED_MIN_SLIDES}}")
        except Exception as exc:
            errs.append(f"pptx_corrupt:{{type(exc).__name__}}")
    audit_p = out / "input-provenance-audit.json"
    if audit_p.is_file():
        audit = json.loads(audit_p.read_text(encoding="utf-8"))
        for rec in audit.get("input_files", []):
            fp = inp / rec["source_rel"]
            if fp.is_file() and sha256_file(fp) != rec["sha256"]:
                errs.append(f"input_hash_changed:{{rec['source_rel']}}")
    if errs:
        print("VERIFY FAIL:", errs)
        return 1
    print("VERIFY PASS: openable PPTX, slide XML integrity, speaker notes, diff ledger, and input immutability verified.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
"""


# ---------- Subcommand: build ----------

def cmd_build(args: argparse.Namespace) -> int:
    spec_path = pathlib.Path(args.spec)
    case_path = pathlib.Path(args.case)
    input_dir = pathlib.Path(args.input)
    index_path = pathlib.Path(args.index)
    work_dir = pathlib.Path(args.work)
    output_dir = pathlib.Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    spec = read_json_strict(spec_path)
    case_obj = read_json_strict(case_path) if case_path.exists() else {}
    m_index = read_json_strict(index_path) if index_path.exists() else {"inventory": []}
    cid = str(case_obj.get("case_id", spec.get("case_id", "UNKNOWN_CASE")))

    errors: list[str] = []
    warnings: list[str] = []

    slides_spec = spec.get("slides") if isinstance(spec.get("slides"), list) else []
    if not slides_spec:
        errors.append("slides[] must contain at least one planned slide.")

    target_n = spec.get("slide_count_target")
    if isinstance(target_n, int) and target_n > 0 and spec.get("mode", "from_template") != "edit_existing":
        if len(slides_spec) != target_n:
            errors.append(f"slide_count_mismatch: slides[] has {len(slides_spec)} slides, expected slide_count_target={target_n}")

    # Load readable source texts for verbatim quote & numeric grounding
    source_texts: dict[str, str] = {}
    for it in m_index.get("inventory", []):
        rel = it.get("source_rel", "")
        p = input_dir / rel
        if not it.get("readable") or not p.is_file():
            continue
        ext = p.suffix.lower()
        if ext in TEXT_EXTS:
            source_texts[rel] = p.read_text(encoding="utf-8-sig", errors="replace")
        elif ext == ".pdf":
            t, _ = _extract_pdf_text(p)
            if t:
                source_texts[rel] = t
        elif ext in DOCX_EXTS:
            t, _ = _extract_docx_text(p)
            if t:
                source_texts[rel] = t
    combined_source_nums = set(extract_numeric_tokens("\n".join(source_texts.values())))

    for idx, sl in enumerate(slides_spec, 1):
        if not isinstance(sl, dict):
            errors.append(f"slide[{idx}]: must be a JSON object")
            continue
        snum = sl.get("slide_number", idx)
        title = str(sl.get("title", "")).strip()
        role = str(sl.get("narrative_role", "")).strip()
        notes = str(sl.get("speaker_notes", "")).strip()
        bullets = [str(b).strip() for b in sl.get("bullets", []) if str(b).strip()]
        if not title:
            errors.append(f"Slide {snum}: missing title")
        if not role:
            errors.append(f"Slide {snum}: missing narrative_role")
        if not notes:
            errors.append(f"Slide {snum}: missing speaker_notes")
        if len(bullets) > 6:
            errors.append(f"Slide {snum}: {len(bullets)} bullets exceeds readability cap (<=6) — avoid wall-of-text dumps")
        body_str = " ".join(bullets)
        word_cnt = len(re.findall(r"[A-Za-z0-9]+", body_str))
        cjk_cnt = len(re.findall(r"[\u4e00-\u9fff]", body_str))
        if word_cnt > 140 or cjk_cnt > 280:
            errors.append(f"Slide {snum}: overly dense slide body (words={word_cnt}, cjk={cjk_cnt}); compress to concise talking points")

        # Real asset check
        img_rel = str(sl.get("image_rel", "")).strip()
        if img_rel:
            if PLACEHOLDER_IMG_RE.search(img_rel):
                errors.append(f"Slide {snum}: placeholder image `{img_rel}` forbidden")
            elif not (input_dir / img_rel).is_file():
                errors.append(f"Slide {snum}: image_rel `{img_rel}` not found under /input/")

        # Source anchor quote grounding
        anchors = sl.get("source_anchors") if isinstance(sl.get("source_anchors"), list) else []
        if not anchors:
            errors.append(f"Slide {snum}: missing source_anchors[] binding slide content to /input/")
        for ai, anc in enumerate(anchors, 1):
            if not isinstance(anc, dict):
                continue
            srel = str(anc.get("source_rel", "")).strip()
            q = str(anc.get("quote", "")).strip()
            if srel and srel in source_texts and q:
                snapped = snap_quote_5level(q, source_texts[srel])
                if not snapped["matched"]:
                    errors.append(f"Slide {snum} anchor #{ai}: quote not grounded in `{srel}`")
            elif srel and srel not in source_texts and not (input_dir / srel).is_file():
                errors.append(f"Slide {snum} anchor #{ai}: source_rel `{srel}` not found in /input/")

        # Check explicitly listed metrics against source numeric tokens
        if combined_source_nums:
            for metric in sl.get("verified_metrics", []) or []:
                m_nums = [n for n in extract_numeric_tokens(str(metric)) if not re.match(r"^(?:19|20)\d{2}$", n)]
                missing_m = [n for n in m_nums if n not in combined_source_nums]
                if missing_m:
                    errors.append(f"Slide {snum}: verified_metrics number(s) {missing_m} not found verbatim in /input/ sources")

    answer_text = ""
    if args.answer_file and pathlib.Path(args.answer_file).is_file():
        answer_text = pathlib.Path(args.answer_file).read_text(encoding="utf-8", errors="replace").strip()

    overclaims = _has_unnegated_claim(
        "\n".join([answer_text, *[str(s.get("speaker_notes", "")) + " " + str(s.get("uncertainty_note", "")) for s in slides_spec if isinstance(s, dict)]])
    )
    if overclaims:
        errors.append(f"overclaim_detected: {overclaims}")

    # Build PPTX
    pptx_path = output_dir / "academic-presentation.pptx"
    backend_used, diffs, build_notes = _build_pptx_deck(pptx_path, spec, input_dir)
    warnings.extend(build_notes)

    expected_min = len(slides_spec) if spec.get("mode", "from_template") != "edit_existing" else 1
    pptx_ok, actual_slides, pptx_errs = _verify_pptx_package(pptx_path, expected_min)
    if not pptx_ok:
        errors.extend(pptx_errs)

    preview_info = _try_render_previews(
        pptx_path, output_dir, skip=(bool(errors) or bool(getattr(args, "no_preview", False)))
    )

    # Export slide-plan-table.csv
    cbuf = io.StringIO()
    cw = csv.DictWriter(cbuf, fieldnames=["slide_number", "narrative_role", "title", "bullet_count", "image_rel", "anchors_count", "uncertainty_note"])
    cw.writeheader()
    for idx, sl in enumerate(slides_spec, 1):
        if isinstance(sl, dict):
            cw.writerow({
                "slide_number": sl.get("slide_number", idx),
                "narrative_role": sl.get("narrative_role", ""),
                "title": sl.get("title", ""),
                "bullet_count": len(sl.get("bullets", []) or []),
                "image_rel": sl.get("image_rel", ""),
                "anchors_count": len(sl.get("source_anchors", []) or []),
                "uncertainty_note": sl.get("uncertainty_note", ""),
            })
    write_text_lf(output_dir / "slide-plan-table.csv", cbuf.getvalue())

    # Export speaker-notes.md
    sn_lines = [f"# Speaker Notes & Source Anchors — {spec.get('deck_title', cid)}", ""]
    for idx, sl in enumerate(slides_spec, 1):
        if isinstance(sl, dict):
            sn_lines.append(f"## Slide {sl.get('slide_number', idx)}: {sl.get('title', '')} (`{sl.get('narrative_role', '')}`)")
            sn_lines.append(f"- **Speaker Notes**: {sl.get('speaker_notes', '')}")
            for anc in sl.get("source_anchors", []) or []:
                if isinstance(anc, dict):
                    sn_lines.append(f"- **Source**: `{anc.get('source_rel', '')}` ({anc.get('locator', '')}) — \"{anc.get('quote', '')}\"")
            if sl.get("uncertainty_note"):
                sn_lines.append(f"- **Scope / Uncertainty**: {sl['uncertainty_note']}")
            sn_lines.append("")
    write_text_lf(output_dir / "speaker-notes.md", "\n".join(sn_lines))

    write_json_lf(output_dir / "slide-diff-ledger.json", diffs)
    write_json_lf(output_dir / "deck-spec.snapshot.json", spec)
    write_text_lf(output_dir / "verify_pptx_deck.py", _render_verify_script(expected_min))

    provenance = {
        "case_id": cid,
        "engine_version": ENGINE_VERSION,
        "generated_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "pptx_backend": backend_used,
        "actual_slide_count": actual_slides,
        "preview_rendering": preview_info,
        "input_files": [
            {"source_rel": it["source_rel"], "sha256": it["sha256"], "readable": it.get("readable", True)}
            for it in m_index.get("inventory", [])
        ],
    }
    write_json_lf(output_dir / "input-provenance-audit.json", provenance)

    ops_log = {
        "case_id": cid,
        "engine_version": ENGINE_VERSION,
        "pptx_backend": backend_used,
        "pptx_verified": pptx_ok,
        "actual_slide_count": actual_slides,
        "preview_rendering": preview_info,
        "errors": errors,
        "warnings": warnings,
    }
    write_json_lf(output_dir / "operations-log.json", ops_log)

    contract_schema = extract_contract_schema(case_obj)
    status_enum = parse_status_enum(contract_schema)
    raw_status = "completed" if not errors else "partial"
    final_status = map_status_to_enum(raw_status, status_enum) if status_enum else raw_status

    deliverables = [
        "result.json",
        "academic-presentation.pptx",
        "slide-plan-table.csv",
        "speaker-notes.md",
        "slide-diff-ledger.json",
        "input-provenance-audit.json",
        "operations-log.json",
        "validation.json",
        "verify_pptx_deck.py",
    ]
    if preview_info.get("pdf_rendered") and preview_info.get("pdf_file"):
        deliverables.append(preview_info["pdf_file"])
    deliverables.extend(preview_info.get("png_previews", []))

    base_result: dict[str, Any] = {
        "case_id": cid,
        "status": final_status,
        "mode": spec.get("mode", "from_template"),
        "deck_title": spec.get("deck_title", ""),
        "audience": spec.get("audience", ""),
        "time_budget_minutes": spec.get("time_budget_minutes"),
        "actual_slide_count": actual_slides,
        "pptx_backend": backend_used,
        "preview_rendering": preview_info,
        "slides_plan": slides_spec,
        "change_records": diffs,
        "exceptions": spec.get("exceptions", []),
        "summary": answer_text or f"Generated openable {actual_slides}-slide editable PPTX (`{backend_used}`) with verified verbatim source anchors, speaker notes, and diff ledger.",
        "deliverables": deliverables,
        "sources": [it["source_rel"] for it in m_index.get("inventory", []) if it.get("readable")],
        "uncertainty": [
            *warnings,
            "Technical file and XML integrity checks verify openability and grounding only; they do not certify scientific validity or presentation quality.",
        ],
    }
    extra_cf = spec.get("contract_fields")
    if isinstance(extra_cf, dict):
        base_result.update(extra_cf)

    adapted = adapt_result_to_contract(base_result, case_obj)
    write_json_lf(output_dir / "result.json", adapted)
    clear_checkpoint_marker(work_dir)
    contract_chk = validate_harness_contract(output_dir / "result.json", case_path if case_path.exists() else None, work_dir)
    if not contract_chk.get("valid", True):
        warnings.extend([f"contract:{x}" for x in contract_chk.get("errors", [])])

    validation = {
        "case_id": cid,
        "engine_version": ENGINE_VERSION,
        "passed": len(errors) == 0,
        "status": "PASS" if len(errors) == 0 else "FAIL",
        "errors": errors,
        "warnings": warnings,
        "pptx_verified": pptx_ok,
        "actual_slide_count": actual_slides,
        "preview_status": preview_info["status"],
    }
    write_json_lf(output_dir / "validation.json", validation)

    if errors:
        print(f"BUILD FAIL: {len(errors)} error(s): {errors}")
        return 1 if args.strict else 0
    print(f"BUILD PASS: case_id={cid} slides={actual_slides} backend={backend_used} preview={preview_info['status']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Academic Presentation Generation, Adaptation & Local Editing Engine.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Inventory papers, figures, templates, and starting decks.")
    p_init.add_argument("--case", required=True)
    p_init.add_argument("--input", required=True)
    p_init.add_argument("--work", required=True)
    p_init.add_argument("--output", required=True)

    p_build = sub.add_parser("build", help="Build or edit editable PPTX, verify fidelity, and render previews.")
    p_build.add_argument("--spec", required=True)
    p_build.add_argument("--answer-file", default="")
    p_build.add_argument("--case", required=True)
    p_build.add_argument("--input", required=True)
    p_build.add_argument("--index", required=True)
    p_build.add_argument("--work", required=True)
    p_build.add_argument("--output", required=True)
    p_build.add_argument("--strict", action="store_true")
    p_build.add_argument("--no-preview", action="store_true", help="Skip headless LibreOffice PDF/PNG rendering for fast unit/ablation tests.")

    args = parser.parse_args(argv)
    if args.command == "init":
        return cmd_init(args)
    return cmd_build(args)


if __name__ == "__main__":
    sys.exit(main())
