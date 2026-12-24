#!/usr/bin/env python3
"""Merged geometry, template adaptation & OOXML QA/versioning module for slide-template-adapter (v10.1.0)."""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

"""Layout scaling, real PDF template edge-band probing, whole-line header/footer checks, and single-pass safe micro-refit."""


import collections
import contextlib
import hashlib
import math
import pathlib
import re
import secrets
import shutil
import sys
import tempfile
import unicodedata
from copy import deepcopy
from typing import Any

sys.dont_write_bytecode = True

try:
    from pptx import Presentation
    from pptx.util import Pt
    HAS_PPTX = True
except ImportError:
    Presentation = None  # type: ignore
    Pt = None  # type: ignore
    HAS_PPTX = False


DEFAULT_FONT_FLOORS_PT = {
    "title": 16.0,
    "body": 11.0,
    "table_header": 9.5,
}
OVERFLOW_TOLERANCE_PT = 3.5
PAGE_OVERFLOW_TOLERANCE_PT = 1.5
FLOOR_TOLERANCE_PT = 0.15
EMU_PER_PT = 12700.0
RESERVED_PLACEHOLDER_TYPES = (13, 14, 15, 16)


def _load_pymupdf():
    """Import pymupdf/fitz silently without writing banners to stdout."""
    with contextlib.redirect_stdout(sys.stderr):
        try:
            import pymupdf as _pm  # type: ignore

            return _pm
        except ImportError:
            try:
                import fitz as _pm  # type: ignore

                return _pm
            except ImportError:
                return None


def _sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _norm_line_text(text: str) -> str:
    cleaned = unicodedata.normalize("NFKC", str(text or "")).replace("\u200b", "").replace("\u00ad", "")
    return " ".join(cleaned.split())


def _compact_glyph_key(text: str) -> str:
    cleaned = unicodedata.normalize("NFKC", str(text or ""))
    return "".join(ch for ch in cleaned if not ch.isspace() and ch not in ("\u00ad", "\u200b"))


def fit_dense(shape, force=False):
    if not shape.has_text_frame or not shape.text.strip():
        return
    f = shape.text_frame
    if len(shape.text) < 240 and not force:
        return
    w = max(1, (shape.width - f.margin_left - f.margin_right) / 12700 - 20)
    h = max(1, (shape.height - f.margin_top - f.margin_bottom) / 12700)
    pt = 10
    for pt in range(20 if not force else 13, 9, -1):
        lines = sum(
            max(1, math.ceil(sum(1 if ord(ch) > 255 else 0.54 for ch in p.text) * pt / w))
            for p in f.paragraphs
        )
        if lines * pt * 1.26 + 2 * len(f.paragraphs) < h:
            break
    f.word_wrap = True
    for para in f.paragraphs:
        para.space_before = Pt(0)
        para.space_after = Pt(2)
        para.line_spacing = 1.0
        if para.font.size is None or para.font.size > Pt(pt):
            para.font.size = Pt(pt)
        for run in para.runs:
            if run.font.size is not None and run.font.size > Pt(pt):
                run.font.size = Pt(pt)
    return pt


def clone(old, sl, sh, bounds, rebind):
    xml = deepcopy(sh._element)
    rebind(xml, old, sl)
    permitted = {ph.placeholder_format.idx for ph in sl.slide_layout.placeholders}
    if sh.is_placeholder and sh.placeholder_format.idx not in permitted:
        for node in xml.xpath(".//p:ph"):
            node.getparent().remove(node)
    sl.shapes._spTree.insert_element_before(xml, "p:extLst")
    result = sl.shapes[-1]
    if result.has_table:
        for cells, attr, extent in [
            (result.table.rows, "height", bounds[3]),
            (result.table.columns, "width", bounds[2]),
        ]:
            sizes = [max(1, int(getattr(cell, attr) or 0)) for cell in cells]
            tot = sum(sizes) or 1
            pos = 0
            for i, cell in enumerate(cells):
                end = round(sum(sizes[: i + 1]) * extent / tot)
                setattr(cell, attr, max(1, end - pos))
                pos = end
    result.left, result.top, result.width, result.height = bounds
    fit_dense(result)
    return result


def positions(prs, original, slide, items, band=None):
    avail_w = int(prs.slide_width)
    band_top, band_bot = band if band else (0, int(prs.slide_height))
    avail_h = max(1, int(band_bot) - int(band_top))
    scale = min(avail_w / max(1, int(original.slide_width)), avail_h / max(1, int(original.slide_height)))
    x = (avail_w - original.slide_width * scale) / 2
    y = band_top + (avail_h - original.slide_height * scale) / 2
    for obj in list(slide.shapes):
        if obj.is_placeholder:
            slide.shapes._spTree.remove(obj._element)
    return {
        s.shape_id: (
            None,
            [
                round(x + scale * s.left),
                round(y + scale * s.top),
                round(scale * s.width),
                round(scale * s.height),
            ],
        )
        for s in items
    }


def text_proof(path, preview):
    """Compare native paragraphs and table cells with extracted physical PDF pages."""
    state = dict(checked=False, checked_paragraphs=0, missing=[], scope="native text frames and table cells")
    if not preview.get("pdf_file"):
        return state
    try:
        pdf = _load_pymupdf()
        if pdf is None:
            state["issue"] = "ImportError"
            return state
        norm = lambda s: re.sub(r"[\s\u00ad\u200b]+", "", unicodedata.normalize("NFKC", s))
        deck = Presentation(str(path))
        with pdf.open(path.parent / preview["pdf_file"]) as doc:
            if len(doc) != len(deck.slides):
                state["issue"] = "page count mismatch"
                return state
            for i, slide in enumerate(deck.slides, 1):
                visible = norm(doc[i - 1].get_text())
                seen = collections.Counter()
                for s in slide.shapes:
                    frames = (
                        [s.text_frame]
                        if s.has_text_frame
                        else [
                            c.text_frame
                            for row in s.table.rows
                            for c in row.cells
                            if not c.is_spanned
                        ]
                        if s.has_table
                        else []
                    )
                    for frame in frames:
                        for para in frame.paragraphs:
                            literal = norm(para.text)
                            if not literal:
                                continue
                            state["checked_paragraphs"] += 1
                            seen[literal] += 1
                            if visible.count(literal) < seen[literal]:
                                state["missing"].append(
                                    dict(
                                        page=i,
                                        shape_id=s.shape_id,
                                        table=s.has_table,
                                        text_start=para.text[:60],
                                        characters=len(literal),
                                    )
                                )
        state["checked"] = True
    except Exception as exc:
        state["issue"] = type(exc).__name__
    return state


def refit(path, gaps):
    deck = Presentation(str(path))
    wanted = {(it["page"], it["shape_id"]) for it in gaps if not it["table"]}
    edited = []
    for i, page in enumerate(deck.slides, 1):
        for shape in page.shapes:
            if (i, shape.shape_id) not in wanted or not shape.has_text_frame:
                continue
            if shape == page.shapes.title or len(shape.text.strip()) < 55:
                continue
            pt = fit_dense(shape, force=True)
            if pt:
                edited.append(dict(page=i, shape_id=shape.shape_id, cap_pt=pt))
    if edited:
        deck.save(str(path))
    return edited


# ---------- v5.0.0: Real PDF Template Header/Footer Edge-Band Probe & Whole-Line Verification ----------


def xml_fallback_edge_probe(template_path: pathlib.Path | None = None, reason: str = "") -> dict[str, Any]:
    """Return a clean XML-fallback probe payload when LibreOffice/PyMuPDF rendering is unavailable."""
    info: dict[str, Any] = {
        "available": False,
        "state": "xml_fallback",
        "method": "xml_geometry",
        "reason": reason or "renderer_or_pymupdf_unavailable",
        "layouts": {},
    }
    if template_path is not None and template_path.is_file():
        info["template_sha256"] = _sha256(template_path)
    return info


def extract_edge_lines_from_words(
    words: list[tuple[Any, ...]],
    page_w_pt: float,
    page_h_pt: float,
    slide_w_emu: int,
    slide_h_emu: int,
    pad_pt: float = 4.0,
    probe_page: int = 1,
) -> dict[str, Any]:
    """Group PyMuPDF word tuples into whole physical lines and measure top/bottom template edge bands."""
    if min(page_w_pt, page_h_pt, slide_w_emu, slide_h_emu) <= 0:
        return {"top_emu": 0, "bottom_emu": int(slide_h_emu), "edge_lines": []}
    pad_pt = max(0.0, min(20.0, float(pad_pt)))
    grouped: dict[tuple[int, int], list[tuple[float, float, float, float, str, int]]] = collections.defaultdict(list)
    for w in words or []:
        if len(w) < 8:
            continue
        x0, y0, x1, y1, token, blk, line, widx = (
            float(w[0]),
            float(w[1]),
            float(w[2]),
            float(w[3]),
            str(w[4]),
            int(w[5]),
            int(w[6]),
            int(w[7]),
        )
        if x1 <= x0 or y1 <= y0 or not _norm_line_text(token):
            continue
        grouped[(blk, line)].append((x0, y0, x1, y1, token, widx))

    sx = slide_w_emu / float(page_w_pt)
    sy = slide_h_emu / float(page_h_pt)
    top_emu = 0
    bottom_emu = int(slide_h_emu)
    edge_lines: list[dict[str, Any]] = []

    for line_words in grouped.values():
        line_words.sort(key=lambda item: item[5])
        x0 = min(item[0] for item in line_words)
        y0 = min(item[1] for item in line_words)
        x1 = max(item[2] for item in line_words)
        y1 = max(item[3] for item in line_words)
        # Skip full-page centered watermarks spanning across the middle canvas.
        if y0 < 0.24 * page_h_pt and y1 <= 0.40 * page_h_pt:
            edge = "top"
        elif y1 > 0.76 * page_h_pt and y0 >= 0.60 * page_h_pt:
            edge = "bottom"
        elif x0 < 0.10 * page_w_pt and x1 <= 0.28 * page_w_pt:
            edge = "left"
        elif x1 > 0.90 * page_w_pt and x0 >= 0.72 * page_w_pt:
            edge = "right"
        else:
            continue

        px0 = max(0.0, x0 - pad_pt)
        py0 = max(0.0, y0 - pad_pt)
        px1 = min(float(page_w_pt), x1 + pad_pt)
        py1 = min(float(page_h_pt), y1 + pad_pt)
        if px1 <= px0 or py1 <= py0:
            continue

        left_e = max(0, math.floor(px0 * sx))
        top_e = max(0, math.floor(py0 * sy))
        right_e = min(int(slide_w_emu), math.ceil(px1 * sx))
        bot_e = min(int(slide_h_emu), math.ceil(py1 * sy))
        if right_e <= left_e or bot_e <= top_e:
            continue

        text = _norm_line_text(" ".join(item[4] for item in line_words))
        if not text:
            continue
        is_page_num = bool(text in (str(probe_page), "<#>", "#"))
        entry = {
            "text": text,
            "edge": edge,
            "box_pt": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
            "padded_box_pt": [round(px0, 2), round(py0, 2), round(px1, 2), round(py1, 2)],
            "box_emu": [left_e, top_e, right_e - left_e, bot_e - top_e],
            "is_dynamic_page_num": is_page_num,
        }
        edge_lines.append(entry)
        if edge == "top":
            top_emu = max(top_emu, min(round(slide_h_emu * 0.40), bot_e))
        elif edge == "bottom":
            bottom_emu = min(bottom_emu, max(round(slide_h_emu * 0.60), top_e))

    edge_lines.sort(key=lambda e: (e["edge"], e["box_pt"][1], e["box_pt"][0]))
    return {"top_emu": top_emu, "bottom_emu": bottom_emu, "edge_lines": edge_lines}


def probe_template_edge_bands(
    template_path: pathlib.Path,
    layout_pairs: list[tuple[int, int]],
    renderer,
    work_dir: pathlib.Path | None = None,
    pad_pt: float = 4.0,
) -> dict[str, Any]:
    """Render blank layout instances via LibreOffice + PyMuPDF to measure true header/footer word bounds."""
    if not HAS_PPTX or Presentation is None:
        return xml_fallback_edge_probe(template_path, reason="python_pptx_unavailable")
    if not template_path.is_file():
        return xml_fallback_edge_probe(reason="template_missing")
    pm = _load_pymupdf()
    if pm is None:
        return xml_fallback_edge_probe(template_path, reason="pymupdf_unavailable")
    if renderer is None:
        return xml_fallback_edge_probe(template_path, reason="renderer_unavailable")

    before_sha = _sha256(template_path)
    try:
        tpl_prs = Presentation(str(template_path))
        if not tpl_prs.slide_masters or not tpl_prs.slide_width or not tpl_prs.slide_height:
            return xml_fallback_edge_probe(template_path, reason="minimal_template_no_masters_or_size")
        chosen: list[tuple[int, int, str, str, Any]] = []
        seen_parts: set[str] = set()
        for mi, li in layout_pairs:
            if not (0 <= mi < len(tpl_prs.slide_masters)):
                continue
            layouts = tpl_prs.slide_masters[mi].slide_layouts
            if not (0 <= li < len(layouts)):
                continue
            lay = layouts[li]
            partname = str(lay.part.partname)
            if partname in seen_parts:
                continue
            seen_parts.add(partname)
            chosen.append((mi, li, partname, lay.name, lay))
            if len(chosen) >= 50:
                break
        if not chosen:
            return xml_fallback_edge_probe(template_path, reason="no_layouts_selected")

        # Drop all example slides and emit exactly one empty slide per selected layout.
        sld_lst = tpl_prs.slides._sldIdLst
        for ref in list(sld_lst):
            rid = ref.rId
            sld_lst.remove(ref)
            tpl_prs.part.drop_rel(rid)
        for _, _, _, _, lay in chosen:
            sl = tpl_prs.slides.add_slide(lay)
            for sh in list(sl.shapes):
                el = sh._element
                el.getparent().remove(el)

        temp_parent = str(work_dir) if (work_dir is not None and work_dir.is_dir()) else None
        @contextlib.contextmanager
        def _safe_td_probe(parent, prefix):
            base = pathlib.Path(parent) if parent else pathlib.Path(tempfile.gettempdir())
            d = base / f"{prefix}{secrets.token_hex(6)}"
            d.mkdir(parents=True, exist_ok=True)
            try:
                yield str(d)
            finally:
                shutil.rmtree(d, ignore_errors=True)

        with _safe_td_probe(temp_parent, "tpl_probe_") as td:
            td_path = pathlib.Path(td)
            blank_pptx = td_path / "blank_layouts_probe.pptx"
            tpl_prs.save(str(blank_pptx))
            verify_blank = Presentation(str(blank_pptx))
            if len(verify_blank.slides) != len(chosen) or any(len(s.shapes) for s in verify_blank.slides):
                return xml_fallback_edge_probe(template_path, reason="blank_probe_unexpected_shapes")

            render_info = renderer(blank_pptx, td_path, pdf_only=True)
            if not render_info.get("pdf_rendered") or not render_info.get("pdf_file"):
                return xml_fallback_edge_probe(
                    template_path, reason=f"render_unavailable:{render_info.get('status', 'unknown')}"
                )
            pdf_path = td_path / render_info["pdf_file"]
            slide_w, slide_h = verify_blank.slide_width, verify_blank.slide_height
            layouts_out: dict[str, Any] = {}
            with pm.open(str(pdf_path)) as doc:
                if len(doc) != len(chosen):
                    return xml_fallback_edge_probe(template_path, reason="probe_pdf_page_count_mismatch")
                for idx, (mi, li, partname, lname, _) in enumerate(chosen):
                    pg = doc[idx]
                    pw, ph = float(pg.rect.width), float(pg.rect.height)
                    if (
                        abs(pw - slide_w / EMU_PER_PT) > 1.2
                        or abs(ph - slide_h / EMU_PER_PT) > 1.2
                    ):
                        return xml_fallback_edge_probe(template_path, reason="probe_pdf_dimension_mismatch")
                    measured = extract_edge_lines_from_words(
                        pg.get_text("words"),
                        pw,
                        ph,
                        slide_w,
                        slide_h,
                        pad_pt=pad_pt,
                        probe_page=idx + 1,
                    )
                    layouts_out[partname] = {
                        "master_index": mi,
                        "layout_index": li,
                        "layout_name": lname,
                        "probe_page": idx + 1,
                        "top_emu": measured["top_emu"],
                        "bottom_emu": measured["bottom_emu"],
                        "edge_lines": measured["edge_lines"],
                    }

        if _sha256(template_path) != before_sha:
            raise RuntimeError("Target template file modified unexpectedly during probe")
        return {
            "available": True,
            "state": "measured",
            "method": "pdf_word_bbox",
            "template_sha256": before_sha,
            "layouts_probed": len(layouts_out),
            "layouts": layouts_out,
        }
    except Exception as exc:
        return xml_fallback_edge_probe(template_path, reason=f"probe_error:{type(exc).__name__}:{str(exc)[:120]}")


def match_whole_edge_line(
    expected_item: dict[str, Any],
    words: list[tuple[Any, ...]],
    page_num: int | None = None,
    tol_pt: float = 0.6,
) -> tuple[tuple[int, int] | None, str, str]:
    """Verify an inherited header/footer line as a whole physical line anchored in its measured region.

    Rejects substring matches (e.g., matching 'Session 2' inside 'Session 2026' or a collided title line)
    and rejects lines located elsewhere on the page.
    """
    expected_norm = _norm_line_text(expected_item.get("text", ""))
    if not expected_norm:
        return None, "empty_expected", ""
    pbox = expected_item.get("padded_box_pt")
    if not pbox or len(pbox) != 4:
        raw_box = expected_item.get("box_pt") or [0, 0, 0, 0]
        pbox = [raw_box[0] - 4.0, raw_box[1] - 4.0, raw_box[2] + 4.0, raw_box[3] + 4.0]
    a, b, c, d = [float(v) for v in pbox]

    lines: dict[tuple[int, int], list[tuple[float, float, float, float, str, int]]] = collections.defaultdict(list)
    for w in words or []:
        if len(w) < 8:
            continue
        x0, y0, x1, y1, tok, blk, ln, wi = (
            float(w[0]),
            float(w[1]),
            float(w[2]),
            float(w[3]),
            str(w[4]),
            int(w[5]),
            int(w[6]),
            int(w[7]),
        )
        if x1 <= x0 or y1 <= y0 or not _norm_line_text(tok):
            continue
        lines[(blk, ln)].append((x0, y0, x1, y1, tok, wi))

    nearby: list[tuple[tuple[int, int], list[tuple[float, float, float, float, str, int]]]] = []
    for line_id, lwords in lines.items():
        if any(a <= (w[0] + w[2]) * 0.5 <= c and b <= (w[1] + w[3]) * 0.5 <= d for w in lwords):
            nearby.append((line_id, lwords))

    if not nearby:
        return None, "missing", ""
    if len(nearby) > 1:
        snippets = [
            _norm_line_text(" ".join(w[4] for w in sorted(lw, key=lambda r: r[5])))
            for _, lw in nearby
        ]
        return None, "region_collision", " | ".join(snippets)[:140]

    line_id, lwords = nearby[0]
    lwords_sorted = sorted(lwords, key=lambda r: r[5])
    actual = _norm_line_text(" ".join(w[4] for w in lwords_sorted))
    all_inside = all(
        a - tol_pt <= w[0] and b - tol_pt <= w[1] and w[2] <= c + tol_pt and w[3] <= d + tol_pt
        for w in lwords_sorted
    )
    if not all_inside:
        return None, "extends_beyond_region", actual

    is_dyn = bool(expected_item.get("is_dynamic_page_num"))
    acceptable = {expected_norm}
    if is_dyn and page_num is not None:
        acceptable.add(str(page_num))
    if actual not in acceptable:
        return None, "text_mismatch", actual
    return line_id, "matched", actual


def verify_edge_lines_in_pdf(
    pptx_path: pathlib.Path,
    pdf_path: pathlib.Path,
    edge_probe: dict[str, Any] | None,
) -> dict[str, Any]:
    """Verify whole-line preservation of probed template header/footer text across every adapted PDF page."""
    empty_res: dict[str, Any] = {
        "available": False,
        "state": "skipped",
        "total_expected": 0,
        "preserved_count": 0,
        "missing_count": 0,
        "all_preserved": True,
        "items": [],
        "advisories": [],
    }
    if not edge_probe or not edge_probe.get("available"):
        return empty_res
    pm = _load_pymupdf()
    if pm is None or not pdf_path.is_file():
        return empty_res

    layouts_map = edge_probe.get("layouts") or {}
    try:
        prs = Presentation(str(pptx_path))
        items: list[dict[str, Any]] = []
        advisories: list[str] = []
        with pm.open(str(pdf_path)) as doc:
            if len(doc) != len(prs.slides):
                return {**empty_res, "state": "page_count_mismatch"}
            for page_idx, (slide, pg) in enumerate(zip(prs.slides, doc), 1):
                partname = str(slide.slide_layout.part.partname)
                lay_info = layouts_map.get(partname) or {}
                expected_lines = [
                    e for e in lay_info.get("edge_lines", []) if e.get("edge") in ("top", "bottom")
                ]
                if not expected_lines:
                    continue
                words = pg.get_text("words")
                raw_matches = [match_whole_edge_line(entry, words, page_num=page_idx) for entry in expected_lines]
                counts = collections.Counter(m[0] for m in raw_matches if m[0] is not None)
                for entry, (line_id, reason, actual) in zip(expected_lines, raw_matches):
                    if line_id is not None and counts[line_id] > 1:
                        preserved = False
                        final_reason = "duplicate_line_match"
                    else:
                        preserved = line_id is not None and reason == "matched"
                        final_reason = reason
                    items.append(
                        {
                            "page": page_idx,
                            "edge": entry["edge"],
                            "expected_text": entry["text"],
                            "actual_line_text": actual,
                            "box_pt": entry["box_pt"],
                            "preserved": preserved,
                            "reason": final_reason,
                        }
                    )
                    if not preserved:
                        advisories.append(
                            f"p{page_idx}: inherited {entry['edge']} text '{entry['text'][:40]}' "
                            f"not intact ({final_reason})"
                        )

        preserved_cnt = sum(1 for it in items if it["preserved"])
        missing_cnt = len(items) - preserved_cnt
        return {
            "available": True,
            "state": "verified",
            "total_expected": len(items),
            "preserved_count": preserved_cnt,
            "missing_count": missing_cnt,
            "all_preserved": missing_cnt == 0,
            "items": items,
            "advisories": advisories,
        }
    except Exception as exc:
        return {**empty_res, "state": f"error:{type(exc).__name__}"}


# ---------- v5.0.0: Single-Pass Post-Render Safe Text-Bounds Font Micro-Refit ----------


def _resolve_floors(spec: dict[str, Any] | None = None, slide_spec: dict[str, Any] | None = None) -> dict[str, float]:
    floors = dict(DEFAULT_FONT_FLOORS_PT)
    for src in (spec or {}, slide_spec or {}):
        if not isinstance(src, dict):
            continue
        for role_name, key in (
            ("title", "title_min_pt"),
            ("body", "body_min_pt"),
            ("table_header", "table_header_min_pt"),
        ):
            val = src.get(key)
            if type(val) in (int, float) and math.isfinite(val):
                floors[role_name] = max(DEFAULT_FONT_FLOORS_PT[role_name], min(72.0, float(val)))
    return floors


def _resolve_locked_ids(spec: dict[str, Any] | None, diffs: list[dict[str, Any]] | None) -> dict[int, set[int]]:
    """Map slide_number -> set of locked target shape_ids (translating Mode A source_id -> target_id)."""
    locked_by_page: dict[int, set[int]] = collections.defaultdict(set)
    global_locks = set(
        x for x in ((spec or {}).get("lock_size_ids") or []) if type(x) is int
    )
    diff_by_page = {
        int(d["slide_number"]): d for d in (diffs or []) if isinstance(d, dict) and d.get("slide_number")
    }
    slides_spec = (spec or {}).get("slides") or []
    for idx, sl in enumerate(slides_spec, 1):
        if not isinstance(sl, dict):
            continue
        page_no = int(sl.get("slide_number", idx))
        raw_locks = set(global_locks) | {x for x in (sl.get("lock_size_ids") or []) if type(x) is int}
        if not raw_locks:
            continue
        d = diff_by_page.get(page_no) or {}
        src_to_dst = {
            int(m["source_id"]): int(m["target_id"])
            for m in d.get("mappings", [])
            if isinstance(m, dict) and "source_id" in m and "target_id" in m
        }
        for lid in raw_locks:
            locked_by_page[page_no].add(lid)
            if lid in src_to_dst:
                locked_by_page[page_no].add(src_to_dst[lid])
    return locked_by_page


def _has_unsupported_text_body(tx_body) -> list[str]:
    reasons: list[str] = []
    if tx_body is None:
        return ["missing_txBody"]
    if tx_body.xpath(".//a:fld"):
        reasons.append("dynamic_field")
    body_pr = tx_body.xpath("./a:bodyPr")
    if body_pr:
        pr = body_pr[0]
        if pr.get("vert", "horz") != "horz":
            reasons.append("vertical_text")
        rot = pr.get("rot", "0")
        try:
            if int(rot) != 0:
                reasons.append("rotated_text_body")
        except ValueError:
            reasons.append("rotated_text_body")
    return reasons


def _extract_page_glyphs(pg, pm_mod) -> tuple[str, list[tuple[float, float, float, float, float]]]:
    clip_kw = (
        {"clip": pm_mod.INFINITE_RECT()}
        if (pm_mod is not None and hasattr(pm_mod, "INFINITE_RECT"))
        else {}
    )
    try:
        raw = pg.get_text("rawdict", flags=0, **clip_kw)
    except TypeError:
        raw = pg.get_text("rawdict", flags=0)
    chars: list[str] = []
    glyphs: list[tuple[float, float, float, float, float]] = []
    for blk in (raw.get("blocks", []) if isinstance(raw, dict) else []):
        for ln in blk.get("lines", []):
            for span in ln.get("spans", []):
                size = float(span.get("size", 0.0))
                for ch in span.get("chars", []):
                    bb = ch.get("bbox")
                    if not bb or len(bb) != 4:
                        continue
                    normed = _compact_glyph_key(ch.get("c", ""))
                    for c in normed:
                        chars.append(c)
                        glyphs.append((float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3]), size))
    return "".join(chars), glyphs


def _near_glyph(glyphs, idx_a: int, idx_b: int) -> bool:
    if not (0 <= idx_a < len(glyphs) and 0 <= idx_b < len(glyphs)):
        return False
    ra, rb = glyphs[idx_a], glyphs[idx_b]
    return abs(rb[0] - ra[2]) < max(1.0, 0.14 * ra[4]) and abs(rb[1] - ra[1]) < max(2.0, 0.25 * ra[4])


def _find_glyph_matches(
    chars_str: str,
    glyphs: list[tuple[float, float, float, float, float]],
    wanted: str,
    x_lo: float,
    y_lo: float,
    x_hi: float,
    y_hi: float,
    min_pos: int = 0,
) -> list[tuple[int, int, list[tuple[float, float, float, float, float]]]]:
    hits = []
    if not wanted or min_pos >= len(chars_str):
        return hits
    for m in re.finditer("(?=" + re.escape(wanted) + ")", chars_str[min_pos:]):
        start = min_pos + m.start()
        end = start + len(wanted)
        seq = glyphs[start:end]
        gx0, gy0, gx1, gy1, _ = seq[0]
        cx, cy = (gx0 + gx1) * 0.5, (gy0 + gy1) * 0.5
        if not (x_lo <= cx <= x_hi and y_lo <= cy <= y_hi):
            continue
        if wanted[0].isdigit() and _near_glyph(glyphs, start - 1, start) and chars_str[start - 1] in "0123456789.-+−≤≥<>":
            continue
        if wanted[-1].isdigit() and _near_glyph(glyphs, end - 1, end) and (
            chars_str[end].isdigit() or chars_str[end] in ".%"
        ):
            continue
        hits.append((start, end, seq))
        if len(hits) > 3:
            break
    return hits


def _measure_frame_glyphs(
    chars_str: str,
    glyphs: list[tuple[float, float, float, float, float]],
    para_texts: list[str],
    full_text: str,
    box_pt: list[float],
    floor_pt: float,
    page_w_pt: float,
    page_h_pt: float,
) -> dict[str, Any]:
    a, b, c, d = box_pt
    wanted_full = _compact_glyph_key(full_text)
    if not wanted_full or min(c - a, d - b) <= 0:
        return {"state": "unresolved", "spill_pt": 0.0, "min_pdf_pt": 0.0, "max_pdf_pt": 0.0}

    matched_seq: list[tuple[float, float, float, float, float]] | None = None
    missing_paras = 0

    # 1. Exact contiguous full-text match inside strict box, then slightly widened vertical window.
    hits = _find_glyph_matches(chars_str, glyphs, wanted_full, a - 4.0, b - 4.0, c + 4.0, d + 4.0)
    if not hits:
        v_pad = max(24.0, 0.5 * (d - b))
        hits = _find_glyph_matches(chars_str, glyphs, wanted_full, a - 8.0, b - v_pad, c + 8.0, d + 18.0)
    if len(hits) == 1:
        matched_seq = hits[0][2]
    elif len(hits) > 1:
        return {"state": "ambiguous", "spill_pt": 0.0, "min_pdf_pt": 0.0, "max_pdf_pt": 0.0}
    else:
        # 2. Paragraph-by-paragraph match (handles auto-bullets inserted between paragraphs & clipped trailing lines).
        para_keys = [_compact_glyph_key(t) for t in para_texts if _compact_glyph_key(t)]
        if len(para_keys) >= 1:
            collected: list[tuple[float, float, float, float, float]] = []
            cursor = 0
            last_y = b - max(24.0, 0.5 * (d - b))
            for pk in para_keys:
                phits = _find_glyph_matches(
                    chars_str,
                    glyphs,
                    pk,
                    a - 10.0,
                    last_y,
                    c + 12.0,
                    max(d + 240.0, page_h_pt + 80.0),
                    min_pos=cursor,
                )
                if not phits and cursor > 0:
                    phits = _find_glyph_matches(
                        chars_str,
                        glyphs,
                        pk,
                        a - 10.0,
                        last_y,
                        c + 12.0,
                        max(d + 240.0, page_h_pt + 80.0),
                        min_pos=0,
                    )
                if phits:
                    # Pick earliest vertically anchored match inside this column.
                    best = min(phits, key=lambda h: (abs(h[2][0][1] - max(b, last_y)), h[0]))
                    collected.extend(best[2])
                    cursor = best[1]
                    last_y = min(z[1] for z in best[2]) - 2.0
                else:
                    missing_paras += 1
            if collected:
                matched_seq = collected

    if not matched_seq:
        return {
            "state": "unresolved",
            "spill_pt": 0.0,
            "page_spill_pt": 0.0,
            "min_pdf_pt": 0.0,
            "max_pdf_pt": 0.0,
            "missing_paragraphs": max(1, missing_paras),
        }

    gx0 = min(z[0] for z in matched_seq)
    gy0 = min(z[1] for z in matched_seq)
    gx1 = max(z[2] for z in matched_seq)
    gy1 = max(z[3] for z in matched_seq)
    min_pt = min(z[4] for z in matched_seq)
    max_pt = max(z[4] for z in matched_seq)
    spill_l = max(0.0, a - gx0)
    spill_t = max(0.0, b - gy0)
    spill_r = max(0.0, gx1 - c)
    spill_b = max(0.0, gy1 - d)
    spill_pt = max(spill_l, spill_t, spill_r, spill_b)
    page_spill_pt = max(0.0, -gx0, -gy0, gx1 - page_w_pt, gy1 - page_h_pt)

    if min_pt > 0 and min_pt + FLOOR_TOLERANCE_PT < floor_pt:
        state = "below_floor"
    elif spill_pt > OVERFLOW_TOLERANCE_PT or page_spill_pt > PAGE_OVERFLOW_TOLERANCE_PT:
        state = "overflow"
    elif missing_paras > 0:
        state = "clipped_missing"
    else:
        state = "within"

    return {
        "state": state,
        "bounds_pt": [round(gx0, 2), round(gy0, 2), round(gx1, 2), round(gy1, 2)],
        "spill_pt": round(spill_pt, 2),
        "spill_axes_pt": {
            "left": round(spill_l, 2),
            "top": round(spill_t, 2),
            "right": round(spill_r, 2),
            "bottom": round(spill_b, 2),
        },
        "page_spill_pt": round(page_spill_pt, 2),
        "min_pdf_pt": round(min_pt, 2),
        "max_pdf_pt": round(max_pt, 2),
        "missing_paragraphs": missing_paras,
    }


def measure_text_box_bounds(
    pptx_path: pathlib.Path,
    pdf_path: pathlib.Path,
    spec: dict[str, Any] | None = None,
    diffs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Measure rendered PDF glyph bounding boxes against PPTX container bounds for title, body, and table headers."""
    pm = _load_pymupdf()
    if not HAS_PPTX or Presentation is None or pm is None or not pdf_path.is_file() or not pptx_path.is_file():
        return {"available": False, "entries": {}, "summary": {}}

    try:
        deck = Presentation(str(pptx_path))
    except Exception as exc:
        return {"available": False, "reason": f"pptx_open_error:{type(exc).__name__}", "entries": {}, "summary": {}}
    locked_by_page = _resolve_locked_ids(spec, diffs)
    slides_spec_map = {
        int(sl.get("slide_number", i)): sl
        for i, sl in enumerate(((spec or {}).get("slides") or []), 1)
        if isinstance(sl, dict)
    }
    entries: dict[str, dict[str, Any]] = {}

    with pm.open(str(pdf_path)) as doc:
        if len(doc) != len(deck.slides):
            return {"available": False, "reason": "page_count_mismatch", "entries": {}, "summary": {}}
        slide_w_pt = deck.slide_width / EMU_PER_PT
        slide_h_pt = deck.slide_height / EMU_PER_PT
        for page_no, (slide, pg) in enumerate(zip(deck.slides, doc), 1):
            pw, ph = float(pg.rect.width), float(pg.rect.height)
            if pg.rotation != 0 or abs(pw - slide_w_pt) > 1.2 or abs(ph - slide_h_pt) > 1.2:
                return {"available": False, "reason": "pdf_dimension_mismatch", "entries": {}, "summary": {}}
            chars_str, glyphs = _extract_page_glyphs(pg, pm)
            floors = _resolve_floors(spec, slides_spec_map.get(page_no))
            locked_ids = locked_by_page.get(page_no, set())
            title_shape = slide.shapes.title

            for sh in slide.shapes:
                sid = int(sh.shape_id)
                if sh.is_placeholder and int(sh.placeholder_format.type) in RESERVED_PLACEHOLDER_TYPES:
                    continue
                if any(v is None for v in (sh.left, sh.top, sh.width, sh.height)):
                    continue
                x, y, w, h = int(sh.left), int(sh.top), int(sh.width), int(sh.height)
                if w <= 0 or h <= 0:
                    continue

                if sh.has_text_frame and _compact_glyph_key(sh.text):
                    is_title = bool(
                        (title_shape is not None and sid == title_shape.shape_id)
                        or (sh.is_placeholder and int(sh.placeholder_format.type) in (1, 3))
                    )
                    role = "title" if is_title else "body"
                    excluded = _has_unsupported_text_body(sh.text_frame._txBody)
                    if sid in locked_ids:
                        excluded.append("locked_size")
                    if getattr(sh, "rotation", 0):
                        excluded.append("rotated_shape")
                    box_pt = [
                        round(x / EMU_PER_PT, 2),
                        round(y / EMU_PER_PT, 2),
                        round((x + w) / EMU_PER_PT, 2),
                        round((y + h) / EMU_PER_PT, 2),
                    ]
                    margins_pt = [
                        round((sh.text_frame.margin_left or 0) / EMU_PER_PT, 2),
                        round((sh.text_frame.margin_top or 0) / EMU_PER_PT, 2),
                        round((sh.text_frame.margin_right or 0) / EMU_PER_PT, 2),
                        round((sh.text_frame.margin_bottom or 0) / EMU_PER_PT, 2),
                    ]
                    key = f"p{page_no}/s{sid}"
                    measured = _measure_frame_glyphs(
                        chars_str,
                        glyphs,
                        [p.text for p in sh.text_frame.paragraphs],
                        sh.text,
                        box_pt,
                        floors[role],
                        pw,
                        ph,
                    )
                    entries[key] = {
                        "key": key,
                        "page": page_no,
                        "shape_id": sid,
                        "cell": None,
                        "role": role,
                        "floor_pt": floors[role],
                        "box_pt": box_pt,
                        "margins_pt": margins_pt,
                        "excluded": excluded,
                        "locked": sid in locked_ids,
                        "text_preview": sh.text.strip()[:60],
                        **measured,
                    }

                if sh.has_table and len(sh.table.rows) > 0:
                    tbl = sh.table
                    col_x = [x]
                    for col in tbl.columns:
                        col_x.append(col_x[-1] + int(col.width))
                    row_y = [y]
                    for tr in tbl.rows:
                        row_y.append(row_y[-1] + int(tr.height))
                    # Measure table header row (row 0) and body rows (up to 20 non-spanned body cells/table).
                    body_inspected = 0
                    for ri, tbl_row in enumerate(tbl.rows):
                        cell_role = "table_header" if ri == 0 else "table_body"
                        cell_floor = floors.get(cell_role, 9.0 if ri > 0 else 9.5)
                        for ci, cell in enumerate(tbl_row.cells):
                            if ri > 0 and body_inspected >= 20:
                                break
                            if cell.is_spanned or not _compact_glyph_key(cell.text):
                                continue
                            span_w = max(1, int(getattr(cell, "span_width", 1)))
                            span_h = max(1, int(getattr(cell, "span_height", 1)))
                            if ci + span_w >= len(col_x) or ri + span_h >= len(row_y):
                                continue
                            cx0, cy0 = col_x[ci], row_y[ri]
                            cx1, cy1 = col_x[ci + span_w], row_y[ri + span_h]
                            if cx1 <= cx0 or cy1 <= cy0:
                                continue
                            excluded = _has_unsupported_text_body(cell.text_frame._txBody)
                            if sid in locked_ids:
                                excluded.append("locked_size")
                            if getattr(sh, "rotation", 0):
                                excluded.append("rotated_shape")
                            box_pt = [
                                round(cx0 / EMU_PER_PT, 2),
                                round(cy0 / EMU_PER_PT, 2),
                                round(cx1 / EMU_PER_PT, 2),
                                round(cy1 / EMU_PER_PT, 2),
                            ]
                            margins_pt = [
                                round((cell.margin_left or 0) / EMU_PER_PT, 2),
                                round((cell.margin_top or 0) / EMU_PER_PT, 2),
                                round((cell.margin_right or 0) / EMU_PER_PT, 2),
                                round((cell.margin_bottom or 0) / EMU_PER_PT, 2),
                            ]
                            key = f"p{page_no}/s{sid}/r{ri}c{ci}"
                            measured = _measure_frame_glyphs(
                                chars_str,
                                glyphs,
                                [p.text for p in cell.text_frame.paragraphs],
                                cell.text,
                                box_pt,
                                cell_floor,
                                pw,
                                ph,
                            )
                            entries[key] = {
                                "key": key,
                                "page": page_no,
                                "shape_id": sid,
                                "cell": [ri, ci],
                                "role": cell_role,
                                "floor_pt": cell_floor,
                                "box_pt": box_pt,
                                "margins_pt": margins_pt,
                                "excluded": excluded,
                                "locked": sid in locked_ids,
                                "text_preview": cell.text.strip()[:60],
                                **measured,
                            }
                            if ri > 0:
                                body_inspected += 1

    summary = {
        "inspected": len(entries),
        "overflow_count": sum(1 for e in entries.values() if e.get("state") == "overflow"),
        "clipped_count": sum(1 for e in entries.values() if e.get("state") == "clipped_missing"),
        "below_floor_count": sum(1 for e in entries.values() if e.get("state") == "below_floor"),
        "total_spill_pt": round(sum(float(e.get("spill_pt", 0.0)) for e in entries.values()), 2),
    }
    return {"available": True, "entries": entries, "summary": summary}


def _compute_refit_scale(item: dict[str, Any]) -> float | None:
    if item.get("excluded") or item.get("locked"):
        return None
    st = item.get("state")
    if st not in ("overflow", "clipped_missing"):
        return None
    if st == "clipped_missing" or not item.get("bounds_pt"):
        return 0.85
    a, b, c, d = item["box_pt"]
    gx0, gy0, gx1, gy1 = item["bounds_pt"]
    ml, mt, mr, mb = item.get("margins_pt") or [4.0, 2.0, 4.0, 2.0]
    cw = max(12.0, (c - a) - (ml + mr) * 0.6)
    ch = max(10.0, (d - b) - (mt + mb) * 0.6)
    gw = max(1.0, gx1 - gx0)
    gh = max(1.0, gy1 - gy0)
    axes = item.get("spill_axes_pt") or {}
    rx = min(1.0, cw / gw) if max(axes.get("left", 0.0), axes.get("right", 0.0)) > OVERFLOW_TOLERANCE_PT else 1.0
    ry = min(1.0, ch / gh) if max(axes.get("top", 0.0), axes.get("bottom", 0.0)) > OVERFLOW_TOLERANCE_PT else 1.0
    if rx >= 0.999 and ry >= 0.999:
        # Overflow came from offset/page-edge spill; apply a gentle uniform shrink.
        return 0.88
    # Because wrapped text shrinks slightly super-linearly with font scale, use a smooth bounded exponent.
    ratio = min(rx, ry)
    scaled = (ratio ** 0.72) * 0.96
    return max(0.65, min(0.94, scaled))


def _locate_text_frame(slide, shape_id: int, cell: list[int] | None):
    target = next((sh for sh in slide.shapes if int(sh.shape_id) == int(shape_id)), None)
    if target is None:
        return None
    if cell is not None:
        if not target.has_table:
            return None
        r, c = int(cell[0]), int(cell[1])
        if not (0 <= r < len(target.table.rows) and 0 <= c < len(target.table.columns)):
            return None
        return target.table.cell(r, c).text_frame
    return target.text_frame if target.has_text_frame else None


def _apply_refit_to_pptx(pptx_path: pathlib.Path, offenders: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Apply ONE bounded font-size downscale pass to offending unlocked frames while respecting font floors."""
    deck = Presentation(str(pptx_path))
    edits: list[dict[str, Any]] = []
    for item in offenders:
        factor = _compute_refit_scale(item)
        if factor is None:
            continue
        page_idx = int(item["page"]) - 1
        if not (0 <= page_idx < len(deck.slides)):
            continue
        tf = _locate_text_frame(deck.slides[page_idx], item["shape_id"], item.get("cell"))
        if tf is None or _has_unsupported_text_body(tf._txBody):
            continue
        floor_pt = float(item["floor_pt"])
        fallback_pt = float(item.get("max_pdf_pt") or item.get("min_pdf_pt") or 0.0)

        run_para_map = []
        for pidx, para in enumerate(tf.paragraphs):
            p_pt = float(para.font.size.pt) if para.font.size is not None else fallback_pt
            for run in para.runs:
                if not _compact_glyph_key(run.text):
                    continue
                r_pt = float(run.font.size.pt) if run.font.size is not None else p_pt
                if r_pt > 0:
                    run_para_map.append((pidx, para, run, r_pt))
        if not run_para_map:
            continue

        from_sizes = [round(sz, 2) for _, _, _, sz in run_para_map]
        if max(from_sizes) <= floor_pt + 0.05:
            continue

        to_sizes: list[float] = []
        changed = False
        para_max_new: dict[int, float] = {}
        for pidx, para, run, old_pt in run_para_map:
            if old_pt <= floor_pt + 0.05:
                new_pt = old_pt
            else:
                # Round down to clean 0.5pt increments while strictly honoring floor_pt.
                raw_new = math.floor((old_pt * factor) * 2.0) / 2.0
                if raw_new >= old_pt:
                    raw_new = old_pt - 0.5
                new_pt = max(floor_pt, raw_new)
            to_sizes.append(round(new_pt, 2))
            para_max_new[pidx] = max(para_max_new.get(pidx, 0.0), new_pt)
            if new_pt < old_pt - 0.01:
                run.font.size = Pt(new_pt)
                changed = True
            elif run.font.size is None:
                run.font.size = Pt(new_pt)

        if changed:
            for pidx, para in enumerate(tf.paragraphs):
                cap_pt = para_max_new.get(pidx)
                if cap_pt is None:
                    continue
                if para.font.size is not None and para.font.size.pt > cap_pt + 0.01:
                    para.font.size = Pt(cap_pt)
                cap_centipt = int(round(cap_pt * 100))
                for end_pr in para._p.xpath("./a:endParaRPr"):
                    raw_sz = end_pr.get("sz")
                    if raw_sz and raw_sz.isdigit() and int(raw_sz) > cap_centipt:
                        end_pr.set("sz", str(cap_centipt))
            tf.word_wrap = True
            edits.append(
                {
                    "key": item["key"],
                    "page": item["page"],
                    "shape_id": item["shape_id"],
                    "cell": item.get("cell"),
                    "role": item["role"],
                    "floor_pt": floor_pt,
                    "factor": round(factor, 3),
                    "from_pt": from_sizes,
                    "to_pt": to_sizes,
                    "before_spill_pt": item.get("spill_pt", 0.0),
                }
            )
    if edits:
        deck.save(str(pptx_path))
    return edits


def _collect_pdf_geo_totals(pdf_path: pathlib.Path) -> dict[str, int]:
    """Run native_deck.audit_pdf_page_geometry across all pages and aggregate collision counts."""
    import ooxml_core as nd

    pm = _load_pymupdf()
    totals = {"text_overlaps": 0, "text_image_overlaps": 0, "clipped_body_text": 0}
    if pm is None or not pdf_path.is_file():
        return totals
    with pm.open(str(pdf_path)) as doc:
        for idx, pg in enumerate(doc, 1):
            rec: dict[str, Any] = {"page": idx}
            nd.audit_pdf_page_geometry(pg, rec, idx)
            g = rec.get("pdf_geometry") or {}
            totals["text_overlaps"] += len(g.get("text_overlaps") or [])
            totals["text_image_overlaps"] += len(g.get("text_image_overlaps") or [])
            totals["clipped_body_text"] += int(g.get("clipped_body_text_count", 0))
    return totals


def evaluate_micro_refit(
    before_meas: dict[str, Any],
    after_meas: dict[str, Any],
    before_geo: dict[str, int],
    after_geo: dict[str, int],
    proposed_edits: list[dict[str, Any]],
    edge_before: dict[str, Any] | None = None,
    edge_after: dict[str, Any] | None = None,
) -> tuple[bool, str]:
    """Decide strictly whether the single-pass micro-refit candidate should be kept or reverted."""
    if not proposed_edits:
        return False, "no_edits_applied"
    if not before_meas.get("available") or not after_meas.get("available"):
        return False, "measurement_unavailable"

    b_ent = before_meas.get("entries") or {}
    a_ent = after_meas.get("entries") or {}
    if set(b_ent.keys()) != set(a_ent.keys()):
        return False, "measured_entry_keys_changed"

    edited_keys = {e["key"] for e in proposed_edits}

    # 1. Font floor check on every edited item (both written size and rendered PDF glyph size).
    for edit in proposed_edits:
        floor_pt = float(edit["floor_pt"])
        if min(edit["to_pt"]) < floor_pt - 1e-6:
            return False, f"font_floor_violated_written:{edit['key']}"
        after_item = a_ent[edit["key"]]
        if after_item.get("state") == "below_floor":
            return False, f"font_floor_violated_pdf:{edit['key']}"
        min_pdf = float(after_item.get("min_pdf_pt", 0.0))
        if min_pdf > 0 and min_pdf + FLOOR_TOLERANCE_PT < floor_pt:
            return False, f"font_floor_violated_pdf:{edit['key']} ({min_pdf}<{floor_pt})"

    # 2. Collision check: zero newly introduced text-text, text-image, or body clipping collisions.
    if after_geo.get("text_overlaps", 0) > before_geo.get("text_overlaps", 0):
        return False, "new_text_overlap_introduced"
    if after_geo.get("text_image_overlaps", 0) > before_geo.get("text_image_overlaps", 0):
        return False, "new_text_image_overlap_introduced"
    if after_geo.get("clipped_body_text", 0) > before_geo.get("clipped_body_text", 0):
        return False, "new_clipped_body_text_introduced"

    # 3. Header/footer whole-line preservation must not regress.
    if (
        edge_before
        and edge_after
        and edge_before.get("available")
        and edge_after.get("available")
        and edge_after.get("preserved_count", 0) < edge_before.get("preserved_count", 0)
    ):
        return False, "inherited_edge_text_regression"

    # 4. Untouched text boxes must not regress into overflow.
    for key, old_it in b_ent.items():
        if key in edited_keys:
            continue
        new_it = a_ent[key]
        if old_it.get("state") == "within" and new_it.get("state") in ("overflow", "clipped_missing"):
            if float(new_it.get("spill_pt", 0.0)) > float(old_it.get("spill_pt", 0.0)) + 0.5:
                return False, f"untouched_frame_regressed:{key}"

    # 5. Measured overflow MUST strictly decrease across edited frames and overall deck!
    before_edit_spill = sum(float(b_ent[k].get("spill_pt", 0.0)) for k in edited_keys)
    after_edit_spill = sum(float(a_ent[k].get("spill_pt", 0.0)) for k in edited_keys)
    before_bad = sum(1 for k in edited_keys if b_ent[k].get("state") in ("overflow", "clipped_missing"))
    after_bad = sum(1 for k in edited_keys if a_ent[k].get("state") in ("overflow", "clipped_missing"))
    before_total_spill = float(before_meas["summary"].get("total_spill_pt", 0.0))
    after_total_spill = float(after_meas["summary"].get("total_spill_pt", 0.0))

    strict_spill_drop = (after_edit_spill < before_edit_spill - 0.5) and (
        after_total_spill <= before_total_spill - 0.25
    )
    strict_count_drop = (after_bad < before_bad) and (after_edit_spill <= before_edit_spill + 0.1) and (
        after_total_spill <= before_total_spill + 0.25
    )
    if not (strict_spill_drop or strict_count_drop):
        return (
            False,
            f"overflow_did_not_strictly_decrease (before_spill={before_edit_spill:.2f}pt, after_spill={after_edit_spill:.2f}pt)",
        )
    return True, "strict_overflow_reduction_verified"


def single_pass_micro_refit(
    pptx_path: pathlib.Path,
    output_dir: pathlib.Path,
    preview_info: dict[str, Any],
    spec: dict[str, Any],
    diffs: list[dict[str, Any]],
    work_dir: pathlib.Path,
    renderer,
    edge_probe: dict[str, Any] | None = None,
    text_readback_gaps: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run at most ONE post-render safe text-bounds micro-refit pass; revert cleanly unless strictly improved."""
    base_report: dict[str, Any] = {
        "available": False,
        "state": "skipped_no_pdf",
        "passes_attempted": 0,
        "floors_pt": _resolve_floors(spec),
        "proposed_edits": [],
        "accepted_edits": [],
        "reverted": False,
        "reason": "",
        "advisories": [],
    }
    if not HAS_PPTX or Presentation is None or not preview_info.get("pdf_file") or _load_pymupdf() is None:
        return base_report, preview_info
    if spec.get("disable_micro_refit"):
        base_report["state"] = "disabled_by_spec"
        return base_report, preview_info

    pdf_path = output_dir / preview_info["pdf_file"]
    if not pdf_path.is_file():
        return base_report, preview_info

    try:
        before_meas = measure_text_box_bounds(pptx_path, pdf_path, spec=spec, diffs=diffs)
        if not before_meas.get("available"):
            base_report["state"] = "measurement_unavailable"
            base_report["reason"] = str(before_meas.get("reason", "unavailable"))
            return base_report, preview_info

        # Fold any non-table clipped paragraphs reported by text_proof into measurement state.
        gap_keys = {f"p{g['page']}/s{g['shape_id']}" for g in (text_readback_gaps or []) if not g.get("table")}
        for gk in gap_keys:
            if gk in before_meas["entries"] and before_meas["entries"][gk].get("state") == "within":
                before_meas["entries"][gk]["state"] = "clipped_missing"
                before_meas["summary"]["clipped_count"] += 1

        before_geo = _collect_pdf_geo_totals(pdf_path)
        edge_before = (
            verify_edge_lines_in_pdf(pptx_path, pdf_path, edge_probe)
            if (edge_probe and edge_probe.get("available"))
            else None
        )

        offenders = [
            item
            for item in before_meas["entries"].values()
            if item.get("state") in ("overflow", "clipped_missing")
        ]
        eligible = [it for it in offenders if _compute_refit_scale(it) is not None]

        report: dict[str, Any] = {
            "available": True,
            "state": "no_overflow_detected",
            "passes_attempted": 0,
            "floors_pt": _resolve_floors(spec),
            "before_summary": before_meas["summary"],
            "before_collisions": before_geo,
            "after_summary": before_meas["summary"],
            "proposed_edits": [],
            "accepted_edits": [],
            "reverted": False,
            "reason": "",
            "advisories": [],
        }

        if not offenders:
            return report, preview_info

        if not eligible:
            locked_or_excl = [f"{it['key']}({','.join(it.get('excluded') or ['locked'])})" for it in offenders[:4]]
            report["state"] = "skipped_locked_or_excluded"
            report["reason"] = "offending_frames_locked_or_excluded"
            report["advisories"].append(
                f"micro_refit skipped ({len(offenders)} overflowing frame(s) locked/excluded): {', '.join(locked_or_excl)}"
            )
            return report, preview_info

        # Perform AT MOST ONE bounded micro-refit pass in an isolated scratch directory.
        temp_parent = str(work_dir) if work_dir.is_dir() else None
        @contextlib.contextmanager
        def _safe_td_refit(parent, prefix):
            base = pathlib.Path(parent) if parent else pathlib.Path(tempfile.gettempdir())
            d = base / f"{prefix}{secrets.token_hex(6)}"
            d.mkdir(parents=True, exist_ok=True)
            try:
                yield str(d)
            finally:
                shutil.rmtree(d, ignore_errors=True)

        with _safe_td_refit(temp_parent, "micro_refit_") as td:
            trial_dir = pathlib.Path(td)
            trial_pptx = trial_dir / pptx_path.name
            shutil.copyfile(pptx_path, trial_pptx)
            proposed = _apply_refit_to_pptx(trial_pptx, eligible)
            report["proposed_edits"] = proposed
            if not proposed:
                report["state"] = "skipped_at_font_floor"
                report["reason"] = "all_offending_frames_at_font_floor"
                report["advisories"].append(
                    "micro_refit skipped: offending text frame(s) already at safe minimum font floor; kept initial draft"
                )
                return report, preview_info

            report["passes_attempted"] = 1
            trial_preview = renderer(trial_pptx, trial_dir)
            if not trial_preview.get("pdf_rendered") or not trial_preview.get("pdf_file"):
                report["state"] = "reverted"
                report["reverted"] = True
                report["reason"] = "trial_render_failed"
                report["advisories"].append("micro_refit reverted to initial draft: trial PDF render unavailable")
                return report, preview_info

            trial_pdf = trial_dir / trial_preview["pdf_file"]
            after_meas = measure_text_box_bounds(trial_pptx, trial_pdf, spec=spec, diffs=diffs)
            after_geo = _collect_pdf_geo_totals(trial_pdf)
            edge_after = (
                verify_edge_lines_in_pdf(trial_pptx, trial_pdf, edge_probe)
                if (edge_probe and edge_probe.get("available"))
                else None
            )

            accepted, reason = evaluate_micro_refit(
                before_meas,
                after_meas,
                before_geo,
                after_geo,
                proposed,
                edge_before=edge_before,
                edge_after=edge_after,
            )
            report["trial_summary"] = after_meas.get("summary", {})
            report["trial_collisions"] = after_geo
            report["reason"] = reason

            # Also verify trial PPTX reopens cleanly with unchanged slide count.
            if accepted:
                try:
                    if len(Presentation(str(trial_pptx)).slides) != len(Presentation(str(pptx_path)).slides):
                        accepted = False
                        reason = "trial_slide_count_changed"
                        report["reason"] = reason
                except Exception as exc:
                    accepted = False
                    reason = f"trial_reopen_failed:{type(exc).__name__}"
                    report["reason"] = reason

            if accepted:
                shutil.copyfile(trial_pptx, pptx_path)
                shutil.copyfile(trial_pdf, output_dir / trial_preview["pdf_file"])
                # Replace stale slide PNG previews cleanly.
                for old_png in preview_info.get("png_previews", []):
                    (output_dir / old_png).unlink(missing_ok=True)
                for png_name in trial_preview.get("png_previews", []):
                    shutil.copyfile(trial_dir / png_name, output_dir / png_name)
                report["state"] = "accepted"
                report["accepted_edits"] = proposed
                report["after_summary"] = after_meas.get("summary", {})
                if after_meas.get("summary", {}).get("overflow_count", 0) > 0:
                    report["advisories"].append(
                        f"micro_refit accepted ({len(proposed)} frame(s) reduced overflow), "
                        f"with {after_meas['summary']['overflow_count']} frame(s) still tight"
                    )
                return report, trial_preview

            # Strict revert: initial draft in output_dir was never overwritten!
            report["state"] = "reverted"
            report["reverted"] = True
            report["advisories"].append(f"micro_refit reverted to initial draft: {reason}")
            return report, preview_info
    except Exception as exc:
        base_report["available"] = True
        base_report["state"] = "reverted"
        base_report["reverted"] = True
        base_report["reason"] = f"error:{type(exc).__name__}"
        base_report["advisories"].append(
            f"micro_refit reverted to initial draft after unexpected error: {type(exc).__name__}"
        )
        return base_report, preview_info


# === Merged Section: Template Adapter ===

"""Native template migration. Account for each source slide, shape, and speaker note."""

import sys

sys.dont_write_bytecode = True
from copy import deepcopy
from functools import partial
import hashlib, io, re
from ooxml_core import source
import ooxml_core as nd

REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_P_NS = "{http://schemas.openxmlformats.org/presentationml/2006/main}"


def _theme_color_map(slide):
    """Extract master theme <a:clrScheme> RGB map and <p:clrMap> aliases without external deps."""
    colors = {
        "dk1": (0, 0, 0),
        "lt1": (255, 255, 255),
        "dk2": (31, 73, 125),
        "lt2": (238, 236, 225),
    }
    try:
        master = slide.slide_layout.slide_master
        for rel in master.part.rels.values():
            if not rel.is_external and rel.reltype.endswith("/theme"):
                from xml.etree import ElementTree as ET
                theme_root = ET.fromstring(rel.target_part.blob)
                scheme = theme_root.find(f".//{_A_NS}clrScheme")
                if scheme is not None:
                    for child in scheme:
                        key = child.tag.split("}")[-1]
                        srgb = child.find(f"{_A_NS}srgbClr")
                        sys_c = child.find(f"{_A_NS}sysClr")
                        hx = None
                        if srgb is not None and srgb.get("val"):
                            hx = srgb.get("val")
                        elif sys_c is not None and sys_c.get("lastClr"):
                            hx = sys_c.get("lastClr")
                        if hx and len(hx) == 6:
                            colors[key] = (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))
                break
        cmap = master._element.find(f"{_P_NS}clrMap")
        if cmap is not None:
            for alias, target in cmap.attrib.items():
                if target in colors:
                    colors[alias] = colors[target]
        layout_ov = slide.slide_layout._element.find(f".//{_P_NS}clrMapOvr/{_A_NS}overrideClrMapping")
        if layout_ov is not None:
            for alias, target in layout_ov.attrib.items():
                if target in colors:
                    colors[alias] = colors[target]
    except Exception:
        pass
    colors.setdefault("bg1", colors["lt1"])
    colors.setdefault("tx1", colors["dk1"])
    colors.setdefault("bg2", colors["lt2"])
    colors.setdefault("tx2", colors["dk2"])
    return colors


def _apply_color_mods(rgb, el):
    r, g, b = rgb
    for child in el:
        tag = child.tag.split("}")[-1]
        val_s = child.get("val")
        if not val_s:
            continue
        try:
            f = int(val_s) / 100000.0
        except ValueError:
            continue
        if tag == "lumMod":
            r, g, b = r * f, g * f, b * f
        elif tag == "lumOff":
            r, g, b = r + 255.0 * f, g + 255.0 * f, b + 255.0 * f
        elif tag == "tint":
            r, g, b = r * f + 255.0 * (1.0 - f), g * f + 255.0 * (1.0 - f), b * f + 255.0 * (1.0 - f)
        elif tag == "shade":
            r, g, b = r * f, g * f, b * f
    return (max(0, min(255, round(r))), max(0, min(255, round(g))), max(0, min(255, round(b))))


def _extract_fill_rgb(container_el, theme_map):
    if container_el is None:
        return None
    if container_el.find(f"{_A_NS}noFill") is not None:
        return None
    sf = container_el.find(f"{_A_NS}solidFill")
    if sf is not None:
        srgb = sf.find(f"{_A_NS}srgbClr")
        if srgb is not None and srgb.get("val") and len(srgb.get("val")) == 6:
            hx = srgb.get("val")
            return _apply_color_mods((int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)), srgb)
        sc = sf.find(f"{_A_NS}schemeClr")
        if sc is not None and sc.get("val") in theme_map:
            return _apply_color_mods(theme_map[sc.get("val")], sc)
    gf = container_el.find(f"{_A_NS}gradFill")
    if gf is not None:
        stops = []
        for gs in gf.findall(f".//{_A_NS}gs"):
            srgb = gs.find(f"{_A_NS}srgbClr")
            sc = gs.find(f"{_A_NS}schemeClr")
            if srgb is not None and srgb.get("val") and len(srgb.get("val")) == 6:
                hx = srgb.get("val")
                stops.append(_apply_color_mods((int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)), srgb))
            elif sc is not None and sc.get("val") in theme_map:
                stops.append(_apply_color_mods(theme_map[sc.get("val")], sc))
        if stops:
            return tuple(round(sum(c[i] for c in stops) / len(stops)) for i in range(3))
    return None


def _resolve_slide_bg_rgb(slide, theme_map):
    """Resolve explicit slide/layout/master solid or gradient background RGB.
    Returns None when an opaque picture/pattern background (<a:blipFill>/<a:pattFill>) is active
    so contrast adaptation never blindly flips text over an unknown photographic backdrop."""
    for layer in (slide, slide.slide_layout, slide.slide_layout.slide_master):
        cSld = layer._element.find(f"{_P_NS}cSld")
        if cSld is None:
            continue
        bg = cSld.find(f"{_P_NS}bg")
        if bg is None:
            continue
        bgPr = bg.find(f"{_P_NS}bgPr")
        if bgPr is not None:
            if bgPr.find(f"{_A_NS}blipFill") is not None or bgPr.find(f"{_A_NS}pattFill") is not None:
                return None
            rgb = _extract_fill_rgb(bgPr, theme_map)
            if rgb is not None:
                return rgb
        bgRef = bg.find(f"{_P_NS}bgRef")
        if bgRef is not None:
            srgb = bgRef.find(f"{_A_NS}srgbClr")
            if srgb is not None and srgb.get("val") and len(srgb.get("val")) == 6:
                hx = srgb.get("val")
                return _apply_color_mods((int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)), srgb)
            sc = bgRef.find(f"{_A_NS}schemeClr")
            if sc is not None and sc.get("val") in theme_map:
                return _apply_color_mods(theme_map[sc.get("val")], sc)
    return theme_map.get("bg1", (255, 255, 255))


def _extract_shape_own_bg(slide, shape, theme_map):
    """Extract a shape's own effective background fill (spPr -> p:style/fillRef -> layout placeholder spPr).
    Returns ('image', None) if the shape carries its own picture/pattern fill, else (source, rgb_or_None)."""
    spPr = shape._element.find(f"{_P_NS}spPr")
    if spPr is not None:
        if spPr.find(f"{_A_NS}noFill") is not None:
            return None, None
        if spPr.find(f"{_A_NS}blipFill") is not None or spPr.find(f"{_A_NS}pattFill") is not None:
            return "image_fill", None
        own_rgb = _extract_fill_rgb(spPr, theme_map)
        if own_rgb is not None:
            return "shape_fill", own_rgb
    style_el = shape._element.find(f"{_P_NS}style")
    if style_el is not None:
        fill_ref = style_el.find(f"{_A_NS}fillRef")
        if fill_ref is not None and str(fill_ref.get("idx", "0")) not in ("0", ""):
            srgb = fill_ref.find(f"{_A_NS}srgbClr")
            if srgb is not None and srgb.get("val") and len(srgb.get("val")) == 6:
                hx = srgb.get("val")
                return "style_fill", _apply_color_mods((int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)), srgb)
            sc = fill_ref.find(f"{_A_NS}schemeClr")
            if sc is not None and sc.get("val") in theme_map:
                return "style_fill", _apply_color_mods(theme_map[sc.get("val")], sc)
    if getattr(shape, "is_placeholder", False):
        try:
            pidx = shape.placeholder_format.idx
            for ph in slide.slide_layout.placeholders:
                if ph.placeholder_format.idx == pidx:
                    ph_sp = ph._element.find(f"{_P_NS}spPr")
                    if ph_sp is not None:
                        if ph_sp.find(f"{_A_NS}blipFill") is not None:
                            return "image_fill", None
                        ph_rgb = _extract_fill_rgb(ph_sp, theme_map)
                        if ph_rgb is not None:
                            return "layout_placeholder_fill", ph_rgb
                    break
        except Exception:
            pass
    return None, None


def _find_enclosing_card_bg(slide, container_shapes, target_shape, theme_map):
    """If a transparent textbox sits on top of an earlier filled card/rectangle (in the same slide or group),
    return that card's fill RGB so dark text on a white card over a dark master is never inverted."""
    try:
        tx, ty, tw, th = nd.bounds(target_shape)
    except Exception:
        return None, None
    if tw <= 0 or th <= 0:
        return None, None
    t_area = float(tw * th)
    found_src, found_rgb = None, None
    for cand in container_shapes:
        if cand is target_shape or getattr(cand, "shape_id", None) == getattr(target_shape, "shape_id", None):
            break
        if getattr(cand, "shape_type", None) == 6:
            continue
        try:
            cx, cy, cw, ch = nd.bounds(cand)
        except Exception:
            continue
        if cw <= 0 or ch <= 0:
            continue
        ox = max(0, min(tx + tw, cx + cw) - max(tx, cx))
        oy = max(0, min(ty + th, cy + ch) - max(ty, cy))
        if (ox * oy) / t_area < 0.70:
            continue
        src, rgb = _extract_shape_own_bg(slide, cand, theme_map)
        if src == "image_fill":
            found_src, found_rgb = "enclosing_image_fill", None
        elif rgb is not None:
            found_src, found_rgb = "enclosing_card_fill", rgb
    return found_src, found_rgb


def _rel_luminance(rgb):
    def _lin(c):
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4
    return 0.2126 * _lin(rgb[0]) + 0.7152 * _lin(rgb[1]) + 0.0722 * _lin(rgb[2])


def _contrast_ratio(rgb1, rgb2):
    l1, l2 = _rel_luminance(rgb1), _rel_luminance(rgb2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _rgb_hex(rgb):
    return f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"


def _resolve_inherited_text_rgb(slide, shape, para, theme_map):
    """Resolve inherited text color from layout placeholder lstStyle, master txStyles, or shape fontRef."""
    lvl = max(1, min(9, int(getattr(para, "level", 0) or 0) + 1))
    lvl_tag = f"{_A_NS}lvl{lvl}pPr"
    if getattr(shape, "is_placeholder", False):
        try:
            pidx = shape.placeholder_format.idx
            ptype = int(shape.placeholder_format.type)
            for ph in slide.slide_layout.placeholders:
                if ph.placeholder_format.idx == pidx:
                    lst = ph._element.find(f".//{_A_NS}lstStyle")
                    if lst is not None:
                        lp = lst.find(lvl_tag)
                        if lp is None:
                            lp = lst.find(f"{_A_NS}defPPr")
                        if lp is not None:
                            rgb = _extract_fill_rgb(lp.find(f"{_A_NS}defRPr"), theme_map)
                            if rgb is not None:
                                return rgb
                    break
            tx_styles = slide.slide_layout.slide_master._element.find(f"{_P_NS}txStyles")
            if tx_styles is not None:
                style_name = "titleStyle" if ptype in (1, 3) else "bodyStyle"
                st_el = tx_styles.find(f"{_P_NS}{style_name}")
                if st_el is not None:
                    lp = st_el.find(lvl_tag)
                    if lp is None:
                        lp = st_el.find(f"{_A_NS}defPPr")
                    if lp is not None:
                        rgb = _extract_fill_rgb(lp.find(f"{_A_NS}defRPr"), theme_map)
                        if rgb is not None:
                            return rgb
        except Exception:
            pass
    style_el = shape._element.find(f"{_P_NS}style")
    if style_el is not None:
        font_ref = style_el.find(f"{_A_NS}fontRef")
        if font_ref is not None:
            srgb = font_ref.find(f"{_A_NS}srgbClr")
            if srgb is not None and srgb.get("val") and len(srgb.get("val")) == 6:
                hx = srgb.get("val")
                return _apply_color_mods((int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)), srgb)
            sc = font_ref.find(f"{_A_NS}schemeClr")
            if sc is not None and sc.get("val") in theme_map:
                return _apply_color_mods(theme_map[sc.get("val")], sc)
    return None


def _layout_placeholder_has_explicit_fill(slide, shape):
    if not getattr(shape, "is_placeholder", False):
        return False
    try:
        pidx = shape.placeholder_format.idx
        for ph in slide.slide_layout.placeholders:
            if ph.placeholder_format.idx == pidx:
                if ph._element.xpath(".//a:lstStyle//a:solidFill|.//a:defRPr/a:solidFill"):
                    return True
    except Exception:
        pass
    return False


def adapt_text_contrast(
    slide,
    shape,
    slide_bg_rgb,
    theme_map,
    slide_number=None,
    min_ratio=3.0,
    sibling_shapes=None,
):
    """Ensure migrated text retains readable WCAG contrast (>=3.0) against its effective backdrop.

    Respects:
      1) shape's own solid/gradient/style/placeholder fill,
      2) enclosing filled card shapes behind a transparent textbox (on the slide or inside a group),
      3) master txStyles & layout placeholder inherited text colors,
      4) opaque picture backgrounds (<a:blipFill>, skipping blind flipping when backdrop is unknown).
    Non-blocking; returns audit records.
    """
    try:
        from pptx.dml.color import RGBColor
    except ImportError:
        return []
    records = []
    if getattr(shape, "shape_type", None) == 6:
        group_children = list(shape.shapes)
        for child in group_children:
            records.extend(
                adapt_text_contrast(
                    slide,
                    child,
                    slide_bg_rgb,
                    theme_map,
                    slide_number=slide_number,
                    min_ratio=min_ratio,
                    sibling_shapes=group_children,
                )
            )
        return records
    if getattr(shape, "has_table", False):
        if slide_bg_rgb is None:
            return records
        bg_lum = _rel_luminance(slide_bg_rgb)
        is_dark_bg = bg_lum < 0.25
        target_rgb = (255, 255, 255) if is_dark_bg else (30, 41, 59)
        if _contrast_ratio(target_rgb, slide_bg_rgb) < min_ratio:
            target_rgb = (
                (255, 255, 255)
                if _contrast_ratio((255, 255, 255), slide_bg_rgb) >= _contrast_ratio((0, 0, 0), slide_bg_rgb)
                else (0, 0, 0)
            )
        default_tx = theme_map.get("tx1", (0, 0, 0))
        adapted_cells = 0
        for row in shape.table.rows:
            for cell in row.cells:
                if cell.is_spanned or not cell.text.strip():
                    continue
                tcPr = cell._tc.find(f"{_A_NS}tcPr")
                if tcPr is not None and (
                    tcPr.find(f"{_A_NS}solidFill") is not None
                    or tcPr.find(f"{_A_NS}gradFill") is not None
                    or tcPr.find(f"{_A_NS}blipFill") is not None
                ):
                    continue
                for para in cell.text_frame.paragraphs:
                    for run in para.runs:
                        if not run.text.strip():
                            continue
                        rPr = run._r.find(f"{_A_NS}rPr")
                        fg = _extract_fill_rgb(rPr, theme_map) or default_tx
                        if _contrast_ratio(fg, slide_bg_rgb) < min_ratio:
                            run.font.color.rgb = RGBColor(*target_rgb)
                            adapted_cells += 1
        if adapted_cells:
            records.append(
                {
                    "slide_number": slide_number,
                    "shape_id": shape.shape_id,
                    "shape_name": shape.name,
                    "backdrop_source": "slide_background_transparent_table",
                    "backdrop_hex": _rgb_hex(slide_bg_rgb),
                    "target_fg_hex": _rgb_hex(target_rgb),
                    "adapted_runs": adapted_cells,
                }
            )
        return records
    if not getattr(shape, "has_text_frame", False) or not shape.text.strip():
        return records

    own_src, own_bg = _extract_shape_own_bg(slide, shape, theme_map)
    if own_src == "image_fill":
        return records
    card_src, card_bg = (None, None)
    if own_bg is None:
        search_pool = sibling_shapes if sibling_shapes is not None else list(slide.shapes)
        card_src, card_bg = _find_enclosing_card_bg(slide, search_pool, shape, theme_map)
        if card_src == "enclosing_image_fill":
            return records
    if own_bg is not None:
        backdrop, backdrop_source = own_bg, own_src or "shape_fill"
    elif card_bg is not None:
        backdrop, backdrop_source = card_bg, card_src or "enclosing_card_fill"
    elif slide_bg_rgb is not None:
        backdrop, backdrop_source = slide_bg_rgb, "slide_background"
    else:
        # Photographic/unknown slide backdrop without local card fill: never blindly invert text.
        return records

    bg_lum = _rel_luminance(backdrop)
    is_dark_bg = bg_lum < 0.25
    target_rgb = (255, 255, 255) if is_dark_bg else (30, 41, 59)
    if _contrast_ratio(target_rgb, backdrop) < min_ratio:
        target_rgb = (
            (255, 255, 255)
            if _contrast_ratio((255, 255, 255), backdrop) >= _contrast_ratio((0, 0, 0), backdrop)
            else (0, 0, 0)
        )
    default_tx = theme_map.get("tx1", (0, 0, 0))
    inherits_styled_ph = _layout_placeholder_has_explicit_fill(slide, shape)
    adapted_runs = 0
    first_before = None
    first_cr_before = None
    for para in shape.text_frame.paragraphs:
        pPr = para._p.find(f"{_A_NS}pPr")
        para_rgb = _extract_fill_rgb(pPr.find(f"{_A_NS}defRPr") if pPr is not None else None, theme_map)
        inherited_rgb = _resolve_inherited_text_rgb(slide, shape, para, theme_map)
        for run in para.runs:
            if not (run.text or "").strip():
                continue
            rPr = run._r.find(f"{_A_NS}rPr")
            run_rgb = _extract_fill_rgb(rPr, theme_map)
            eff_rgb = run_rgb or para_rgb
            if eff_rgb is None:
                if inherits_styled_ph and own_bg is None and card_bg is None:
                    continue
                if inherited_rgb is not None:
                    if _contrast_ratio(inherited_rgb, backdrop) >= min_ratio:
                        continue
                    eff_rgb = inherited_rgb
                else:
                    eff_rgb = default_tx
            cr = _contrast_ratio(eff_rgb, backdrop)
            if cr < min_ratio:
                run.font.color.rgb = RGBColor(*target_rgb)
                if first_before is None:
                    first_before = eff_rgb
                    first_cr_before = cr
                adapted_runs += 1
    if adapted_runs:
        records.append(
            {
                "slide": slide_number,
                "shape_id": shape.shape_id,
                "shape_name": shape.name,
                "backdrop_source": backdrop_source,
                "backdrop_rgb": _rgb_hex(backdrop),
                "before_rgb": _rgb_hex(first_before),
                "after_rgb": _rgb_hex(target_rgb),
                "contrast_before": round(first_cr_before, 2),
                "contrast_after": round(_contrast_ratio(target_rgb, backdrop), 2),
                "runs_adapted": adapted_runs,
            }
        )
    return records


def seed(spec, decks, order):
    files = [d["source_rel"] for d in decks]
    template = order.get("template_rel") or next(
        (f for f in files if re.search("template|模板|母版", f, re.I)), ""
    )
    if not template and len(files) == 2:
        starters = [
            f for f in files if re.search("starting|draft|source|original|原稿|初稿|旧稿", f, re.I)
        ]
        if len(starters) == 1:
            template = next(f for f in files if f != starters[0])
    if len(files) == 1 and not template:
        template = files[0]
    candidates = [f for f in files if f != template]
    original = order.get("starting_deck_rel") or (
        candidates[0] if len(candidates) == 1 and template else ""
    )
    spec.update(mode="from_template", template_rel=template, starting_deck_rel=original)
    if original:
        count = next((d["slide_count"] for d in decks if d["source_rel"] == original), 0)
        spec.update(
            slides=[{"slide_number": n, "source_slide": n} for n in range(1, count + 1)],
            slide_count_target=order.get("slide_count_target", count),
        )


def prepare(spec, root):
    if spec["mode"] == "adapt_existing":
        spec["placement"] = "uniform"
        spec["mode"] = "migrate_from_starting"
    if spec["mode"] == "migrate_from_starting":
        if not spec.get("starting_deck_rel"):
            raise ValueError("Give starting_deck_rel")
        spec["mode"] = "from_template"
    if spec["mode"] != "from_template":
        raise ValueError("Use from_template for this adapter")
    src = spec.get("starting_deck_rel")
    if not src:
        if any("source_slide" in s for s in spec["slides"]):
            raise ValueError("Give starting_deck_rel")
        contract_layouts = spec.get("contract_layouts") or spec.get("layouts")
        if isinstance(contract_layouts, list):
            for j, s in enumerate(spec.get("slides") or [], 1):
                if (
                    isinstance(s, dict)
                    and "layout_index" not in s
                    and "layout_name" not in s
                    and j - 1 < len(contract_layouts)
                    and isinstance(contract_layouts[j - 1], int)
                ):
                    s["layout_index"] = int(contract_layouts[j - 1])
        return
    try:
        from pptx import Presentation
    except ImportError as exc:
        raise RuntimeError(
            "Install python-pptx and Pillow for native presentation files. Missing module: "
            + str(exc.name)
        ) from exc
    if not spec.get("template_rel") or source(root, src) == source(root, spec["template_rel"]):
        raise ValueError("Supply a separate target template")
    orig = Presentation(str(source(root, src)))
    n = len(orig.slides)
    auto_migrated = not spec["slides"]
    if auto_migrated:
        spec["slides"] = [{"source_slide": i + 1} for i in range(n)]
    contract_layouts = spec.get("contract_layouts") or spec.get("layouts")
    tpl_layouts_len = 0
    try:
        tpl_doc_chk = Presentation(str(source(root, spec["template_rel"])))
        tpl_layouts_len = len(tpl_doc_chk.slide_masters[0].slide_layouts) if tpl_doc_chk.slide_masters else 0
    except Exception:
        tpl_layouts_len = 0
    indices = []
    for j, s in enumerate(spec["slides"], 1):
        s.setdefault("slide_number", j)
        if (
            "layout_index" not in s
            and "layout_name" not in s
            and isinstance(contract_layouts, list)
            and j - 1 < len(contract_layouts)
            and isinstance(contract_layouts[j - 1], int)
            and (tpl_layouts_len == 0 or 0 <= contract_layouts[j - 1] < tpl_layouts_len)
        ):
            s["layout_index"] = int(contract_layouts[j - 1])
        k = s.get("source_slide", j)
        if type(k) != int or not 1 <= k <= n:
            raise ValueError(f"p{j}: bad source_slide {k}")
        if spec.get("placement") == "uniform":
            # Speaker notes must come from the source page, never a summary in the plan.
            s.pop("speaker_notes",None)
            requested=(spec.get("layout_map") or {}).get(str(j))
            if requested is not None:
                s.setdefault("layout_index",requested)
        for harmless_key in ("edit_reason", "verified_metrics", "action", "notes", "keep_notes", "caption"):
            s.pop(harmless_key, None)
        unexpected = set(s) - {
            "slide_number",
            "source_slide",
            "slots",
            "master_index",
            "layout_index",
            "layout_name",
            "narrative_role",
            "seconds",
            "source_anchors",
            "uncertainty_note",
            "title",
            "title_shape_id",
            "lock_size_ids",
            "title_min_pt",
            "body_min_pt",
            "table_header_min_pt",
        }
        if unexpected:
            raise ValueError(
                f"p{j}: migration reads source content directly. Remove {sorted(unexpected)}"
            )
        old = orig.slides[k - 1]
        title = old.shapes.title
        if "title_shape_id" in s:
            title = nd.shape_by_id(old, s["title_shape_id"])
            if not title.has_text_frame:
                raise ValueError("title_shape_id must refer to text")
        actual = title.text if title is not None else ""
        if "title" in s and " ".join(str(s["title"]).split()) != " ".join(actual.split()):
            raise ValueError("A migrated title must match the original")
        s.update(source_slide=k, title=actual)
        s.setdefault("narrative_role", "migration")
        indices.append(k)
    if sorted(indices) != list(range(1, n + 1)):
        raise ValueError("Map each input slide exactly once")
    if not spec.get("slide_count_target") or auto_migrated:
        spec["slide_count_target"] = n


def mapped_rel(src, dest, rid, slide_map=None):
    try:
        from pptx.opc.constants import RELATIONSHIP_TYPE as RT
        from pptx.parts.chart import ChartPart
        from pptx.opc.package import Part
    except ImportError as exc:
        raise RuntimeError(
            "Install python-pptx and Pillow for native presentation files. Missing module: "
            + str(exc.name)
        ) from exc
    rel = src.rels[rid]
    if rel.is_external:
        if rel.reltype != RT.HYPERLINK:
            raise ValueError("Linked media needs an embedded copy")
        return dest.relate_to(rel.target_ref, rel.reltype, True)
    part = rel.target_part
    if rel.reltype == RT.SLIDE:
        if not slide_map or part not in slide_map:
            raise ValueError("Internal link points outside the mapped slide set")
        return dest.relate_to(slide_map[part], RT.SLIDE)
    if rel.reltype == RT.IMAGE:
        return dest.get_or_add_image_part(io.BytesIO(part.blob))[1]
    if rel.reltype != RT.CHART:
        raise ValueError("Review relationship " + rel.reltype.rsplit("/", 1)[-1])
    pkg = dest.package
    clone = ChartPart.load(
        pkg.next_partname(ChartPart.partname_template), part.content_type, pkg, part.blob
    )
    new_id = dest.relate_to(clone, rel.reltype)
    ids = {}
    for sub in part.rels.values():
        if sub.is_external or len(sub.target_part.rels):
            raise ValueError("Review external or nested chart dependencies")
        child = sub.target_part
        stem, extension = str(child.partname).rsplit(".", 1)
        template = stem.rstrip("0123456789") + "%d." + extension
        copy = Part.load(pkg.next_partname(template), child.content_type, pkg, child.blob)
        ids[sub.rId] = clone.relate_to(copy, sub.reltype)
    for el in clone._element.iter():
        for a, v in list(el.attrib.items()):
            if a.startswith(REL):
                el.set(a, ids[v])
    return new_id


def rebind(element, old, new, slide_map=None):
    memo = {}
    for node in element.iter():
        for attr, val in list(node.attrib.items()):
            if attr.startswith(REL) and val:
                if val not in memo:
                    memo[val] = mapped_rel(old.part, new.part, val, slide_map)
                node.set(attr, memo[val])


def transfer_text(old, new, source_shape, target, bind=rebind):
    # Keep levels, math runs, links, emphasis and superscripts. Inherit destination fonts.
    copy = deepcopy(source_shape.text_frame._txBody)
    bind(copy, old, new)
    target_props = target._element.xpath("./p:nvSpPr/p:cNvPr")
    if target_props:
        for action in source_shape._element.xpath("./p:nvSpPr/p:cNvPr/a:hlinkClick|./p:nvSpPr/p:cNvPr/a:hlinkHover"):
            link = deepcopy(action)
            bind(link, old, new)
            target_props[0].insert_element_before(link, "a:extLst")
    title_fit_sz = None
    if target.is_placeholder and role(target) in (1, 3):
        title_pt = 44.0
        try:
            m_el = new.slide_layout.slide_master._element
            t_nodes = m_el.xpath(".//p:txStyles/p:titleStyle/a:lvl1pPr/a:defRPr/@sz")
            if t_nodes:
                title_pt = max(18.0, int(t_nodes[0]) / 100.0)
        except Exception:
            pass
        w_pt = max(72.0, (int(getattr(target, "width", 0) or 0) / 12700.0) - 14.4)
        h_pt = max(24.0, (int(getattr(target, "height", 0) or 0) / 12700.0) - 7.2)
        raw_lines = source_shape.text.splitlines() or [source_shape.text]

        def _title_need_h(pt: float) -> float:
            cpl = max(1, int(w_pt / (pt * 0.56)))
            n_ln = sum(max(1, (len(ln.strip()) + cpl - 1) // cpl) for ln in raw_lines)
            return n_ln * pt * 1.28

        if _title_need_h(title_pt) > h_pt * 0.88:
            src_szs = [int(n.get("sz")) / 100.0 for n in copy.xpath(".//a:rPr[@sz]") if n.get("sz", "").isdigit()]
            cands = [28.0, 24.0, 22.0, 20.0, 18.0, 16.0, 14.0]
            if src_szs and min(src_szs) <= 28.0:
                cands = [p for p in cands if p <= min(src_szs) + 0.5] or [14.0]
            chosen_pt = next((p for p in cands if _title_need_h(p) <= h_pt * 0.85), 14.0)
            title_fit_sz = str(int(round(chosen_pt * 100)))

    for node in copy.xpath(".//a:rPr|.//a:defRPr|.//a:endParaRPr"):
        for el in list(node):
            if el.tag.split("}")[-1] in ("latin", "ea", "cs", "solidFill", "gradFill"):
                node.remove(el)
        if target.is_placeholder:
            if source_shape.is_placeholder or role(target) in (1, 3):
                if title_fit_sz is not None:
                    node.set("sz", title_fit_sz)
                else:
                    node.attrib.pop("sz", None)
            elif node.get("sz") and not 1500 <= int(node.get("sz")) <= 2800:
                node.attrib.pop("sz", None)
    if title_fit_sz is not None:
        try:
            from pptx.oxml.xmlchemy import OxmlElement as _OxmlEl
        except ImportError as exc:
            raise RuntimeError(
                "Install python-pptx and Pillow for native presentation files. Missing module: "
                + str(exc.name)
            ) from exc
        for r_el in copy.xpath(".//a:r"):
            rpr = r_el.find("{http://schemas.openxmlformats.org/drawingml/2006/main}rPr")
            if rpr is None:
                rpr = _OxmlEl("a:rPr")
                r_el.insert(0, rpr)
            rpr.set("sz", title_fit_sz)
    try:
        from pptx.oxml.xmlchemy import OxmlElement
    except ImportError as exc:
        raise RuntimeError(
            "Install python-pptx and Pillow for native presentation files. Missing module: "
            + str(exc.name)
        ) from exc
    for para in copy.xpath("./a:p"):
        props = para.get_or_add_pPr()
        props.set("latinLnBrk", "0")
        # A free text box has no implicit list style. Keep that distinction in a content placeholder.
        if not source_shape.is_placeholder and not any(
            props.xpath("./a:buAutoNum|./a:buChar|./a:buBlip|./a:buNone")
        ):
            props.set("marL", "0")
            props.set("indent", "0")
            props.insert_element_before(OxmlElement("a:buNone"), "a:tabLst", "a:defRPr", "a:extLst")
    body = target.text_frame._txBody
    for p in body.xpath("./a:p"):
        body.remove(p)
    for p in copy.xpath("./a:p"):
        body.append(p)
    if target.is_placeholder and role(target) in (1, 2, 3, 4, 7):
        target.text_frame.word_wrap = True
        if (role(target) in (1, 3) and title_fit_sz is not None) or (
            role(target) in (2, 4, 7) and not source_shape.is_placeholder and len(source_shape.text) < 120
        ):
            try:
                from pptx.enum.text import MSO_ANCHOR
            except ImportError as exc:
                raise RuntimeError(
                    "Install python-pptx and Pillow for native presentation files. Missing module: "
                    + str(exc.name)
                ) from exc
            target.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    if not target.is_placeholder:
        try:
            from pptx.util import Pt
        except ImportError as exc:
            raise RuntimeError(
                "Install python-pptx and Pillow for native presentation files. Missing module: "
                + str(exc.name)
            ) from exc
        target.text_frame.word_wrap = True
        inferred_pt = 16.0
        try:
            master_el = new.slide_layout.slide_master._element
            b_nodes = master_el.xpath(".//p:txStyles/p:bodyStyle/a:lvl1pPr/a:defRPr/@sz")
            if b_nodes:
                cand_pt = int(b_nodes[0]) / 100.0
                if 13.0 <= cand_pt <= 20.0:
                    inferred_pt = cand_pt
        except Exception:
            pass
        for p in target.text_frame.paragraphs:
            if not p.font.size:
                p.font.size = Pt(inferred_pt)


def signature(sh, slide_map=None):
    data = nd.describe(sh)
    out = {k: data[k] for k in ("text", "cells", "image_sha256", "crop", "chart") if k in data}
    if sh.has_table:
        out["merges"] = [
            (r, c, cell.span_height, cell.span_width)
            for r, row in enumerate(sh.table.rows)
            for c, cell in enumerate(row.cells)
            if cell.is_merge_origin
        ]
    links = []
    for node in sh._element.xpath(".//a:hlinkClick|.//a:hlinkHover|.//a:hlinkMouseOver"):
        rid = node.get(REL + "id")
        target = ""
        if rid and rid in sh.part.rels:
            rel = sh.part.rels[rid]
            if rel.is_external:
                target = rel.target_ref
            else:
                part = rel.target_part
                target = str((slide_map or {}).get(part, part).partname)
        links.append(dict(kind=node.tag.split("}")[-1], action=node.get("action", ""), target=target))
    if links:
        out["link_actions"] = links
    if sh.has_text_frame:
        out["links"] = [link["target"] for link in links if link["kind"] == "hlinkClick" and link["target"]]
    if sh.has_chart:
        from xml.etree.ElementTree import canonicalize

        node = deepcopy(sh.chart.part._element)
        for el in node.iter():
            for a, rid in list(el.attrib.items()):
                if a.startswith(REL):
                    rel = sh.chart.part.rels[rid]
                    token = (
                        rel.target_ref
                        if rel.is_external
                        else hashlib.sha256(rel.target_part.blob).hexdigest()
                    )
                    el.set(a, token)
        out["chart_hash"] = hashlib.sha256(canonicalize(node.xml).encode()).hexdigest()
        out["workbooks"] = sorted(
            hashlib.sha256(r.target_part.blob).hexdigest()
            for r in sh.chart.part.rels.values()
            if not r.is_external and r.reltype.endswith("/package")
        )
        out["chart_text"] = list(sh.chart.part._element.xpath(".//a:t/text()"))
    if sh.shape_type == 6:
        out["children"] = [signature(c, slide_map) for c in sh.shapes]
    return out


def cloned_shape(old, new, sh, area, bind=rebind):
    xml = deepcopy(sh._element)
    bind(xml, old, new)
    for ph in xml.xpath(".//p:ph"):
        ph.getparent().remove(ph)
    start = new.shapes._next_shape_id
    ids = {}
    for i, node in enumerate(xml.xpath(".//p:cNvPr")):
        ids[node.get("id")] = str(start + i)
        node.set("id", str(start + i))
    for node in xml.xpath(".//a:stCxn|.//a:endCxn"):
        if node.get("id") not in ids:
            raise ValueError("A connector spans separate objects. Group the diagram before transfer")
        node.set("id", ids[node.get("id")])
    new.shapes._spTree.insert_element_before(xml, "p:extLst")
    obj = new.shapes[-1]
    x, y, w, h = area
    scale_factor = 1.0
    if nd.is_picture(sh) or sh.shape_type == 6 or (not sh.has_chart and not sh.has_table):
        if not sh.width or not sh.height:
            raise ValueError("Use a group for zero-width or zero-height geometry")
        scale = min(w / sh.width, h / sh.height)
        scale_factor = scale
        a, b = round(sh.width * scale), round(sh.height * scale)
        x, y, w, h = x + (w - a) // 2, y + (h - b) // 2, a, b
    if sh.has_table:
        if sh.width:
            scale_factor = min(1.0, w / sh.width)
        # Fit the grid in its column without inflating short tables to full slide height.
        natural = max(sh.height, round(len(sh.table.rows) * 0.4 * 914400))
        y += max(0, h - natural) // 2
        h = min(h, natural)
        for cells, attr, extent in [(obj.table.rows, "height", h), (obj.table.columns, "width", w)]:
            sizes = [max(1, int(getattr(c, attr) or 0)) for c in cells]
            tot = sum(sizes) or 1
            pos = 0
            for i, cell in enumerate(cells):
                end = round(sum(sizes[: i + 1]) * extent / tot)
                setattr(cell, attr, max(1, end - pos))
                pos = end
    if scale_factor < 0.92 and (sh.has_table or (sh.shape_type == 1 and sh.has_text_frame)):
        try:
            from pptx.util import Pt
            mult = max(0.75, scale_factor ** 0.6)
            frames = (
                [c.text_frame for r in obj.table.rows for c in r.cells if not c.is_spanned]
                if sh.has_table
                else [obj.text_frame]
            )
            for tf in frames:
                for p in tf.paragraphs:
                    for r in p.runs:
                        if r.font.size is not None and r.font.size.pt > 10.5:
                            r.font.size = Pt(max(10.0, round(r.font.size.pt * mult, 1)))
        except Exception:
            pass
    obj.left, obj.top, obj.width, obj.height = x, y, w, h
    return obj


def role(ph):
    return int(ph.placeholder_format.type)


def select(doc, item, body_or_nbody):
    mi = item.get("master_index", 0)
    if type(mi) != int or not 0 <= mi < len(doc.slide_masters):
        raise ValueError("Unknown master")
    if isinstance(body_or_nbody, int):
        nbody = body_or_nbody
        has_media = False
        has_pic = False
    else:
        body_list = list(body_or_nbody or [])
        nbody = len(body_list)
        has_pic = any(nd.is_picture(s) for s in body_list)
        has_media = has_pic or any(getattr(s, "has_chart", False) or getattr(s, "has_table", False) for s in body_list)
    is_cover = (item.get("slide_number") == 1 and nbody <= 1 and not has_media)
    if "layout_index" not in item:
        ranked = []
        for j, layout in enumerate(doc.slide_masters[mi].slide_layouts):
            if item.get("layout_name") and layout.name != item["layout_name"]:
                continue
            count = sum(role(p) in (2, 4, 7, 18) for p in layout.placeholders)
            has_title = any(role(p) in (1, 3) for p in layout.placeholders)
            subtitle = any(role(p) == 4 for p in layout.placeholders)
            pic_slots = sum(role(p) == 18 for p in layout.placeholders)
            if is_cover:
                sub_pen = not subtitle
            else:
                sub_pen = bool(nbody and subtitle)
            pic_pen = (pic_slots == 0) if (has_pic and nbody >= 1) else (pic_slots > 0 and pic_slots == count)
            ranked.append((not has_title, abs(nbody - count), sub_pen, pic_pen, j))
        if not ranked:
            raise ValueError("No matching layout")
        item["layout_index"] = min(ranked)[-1]
    return nd.select_layout(doc, item, item["slide_number"])[0]


def target_layout_pairs(template_path, spec, root):
    """Determine distinct (master_index, layout_index) pairs used by spec without mutating spec."""
    try:
        from pptx import Presentation
    except ImportError:
        return []
    doc = Presentation(str(template_path))
    pairs = []
    seen = set()
    migrating = bool(spec.get("starting_deck_rel"))
    orig = Presentation(str(source(root, spec["starting_deck_rel"]))) if migrating else None
    for idx, raw_item in enumerate(spec.get("slides") or [], 1):
        if not isinstance(raw_item, dict):
            continue
        item = dict(raw_item)
        item.setdefault("slide_number", idx)
        mi = item.get("master_index", 0)
        if type(mi) != int or not 0 <= mi < len(doc.slide_masters):
            continue
        try:
            if migrating and orig is not None:
                k = item.get("source_slide", idx)
                if not (type(k) == int and 1 <= k <= len(orig.slides)):
                    continue
                old = orig.slides[k - 1]
                content = [
                    s
                    for s in old.shapes
                    if not (
                        s.is_placeholder and s.has_text_frame and not s.text.strip() and not nd.is_picture(s)
                    )
                ]
                title = old.shapes.title
                if "title_shape_id" in item:
                    title = nd.shape_by_id(old, item["title_shape_id"])
                title = next((s for s in content if title is not None and s.shape_id == title.shape_id), None)
                body = [s for s in content if s is not title]
                if spec.get("placement") == "uniform" and not any(k2 in item for k2 in ("layout_index", "layout_name")):
                    layouts = doc.slide_masters[mi].slide_layouts
                    matched = [j for j, layout in enumerate(layouts) if layout.name == old.slide_layout.name]
                    if len(matched) == 1:
                        item["layout_index"] = matched[0]
                select(doc, item, body)
                li = int(item["layout_index"])
            else:
                _, li = nd.select_layout(doc, item, idx)
        except Exception:
            continue
        if (mi, li) not in seen:
            seen.add((mi, li))
            pairs.append((mi, li))
    return pairs


def _xml_text_bands(doc, slide):
    """Pure XML full-width header/footer banner bounds."""
    height, width = doc.slide_height, doc.slide_width
    layout = slide.slide_layout
    top, bottom = 0, height
    layers = [layout]
    if all(s._element.get("showMasterSp", "1") not in ("0", "false") for s in (slide, layout)):
        layers.append(layout.slide_master)
    for layer in layers:
        for s in layer.shapes:
            if s.is_placeholder or not s.has_text_frame or not s.text.strip() or s.rotation:
                continue
            if s._element.xpath(".//p:cNvPr[@hidden='1' or @hidden='true']"):
                continue
            x, y, w, h = nd.bounds(s)
            if min(x + w, width) - max(0, x) < width * 0.70 or h <= 0 or h > height * 0.20:
                continue
            if y <= height * 0.02 and y + h > 0:
                top = max(top, y + h + round(height * 0.01))
            if y + h >= height * 0.98 and y < height:
                bottom = min(bottom, y - round(height * 0.01))
    return top, bottom


def _text_bands(doc, slide, edge_probe=None):
    """Reserve visible edge bands combining XML banner bounds and real PDF-probed header/footer word bounds."""
    height = doc.slide_height
    top, bottom = _xml_text_bands(doc, slide)
    if isinstance(edge_probe, dict) and edge_probe.get("available"):
        partname = str(slide.slide_layout.part.partname)
        probed = (edge_probe.get("layouts") or {}).get(partname)
        if isinstance(probed, dict):
            pdf_top = int(probed.get("top_emu") or 0)
            pdf_bottom = int(probed.get("bottom_emu") or height)
            cand_top = max(top, pdf_top)
            cand_bottom = min(bottom, pdf_bottom)
            if cand_bottom - cand_top >= round(height * 0.25):
                top, bottom = cand_top, cand_bottom
    return top, bottom


def _effective_band_for_slots(doc, slide, targets, edge_probe=None):
    """Compute a non-invasive vertical band for target placeholders:
    - Always honors full-width XML banners.
    - For PDF-probed edge lines, ONLY reserves top/bottom lines that actually horizontally overlap
      at least one content/title placeholder (or span >= 55% of slide width), so non-overlapping
      corner logos/badges never perturb placeholders that already fit cleanly!"""
    width, height = doc.slide_width, doc.slide_height
    top, bottom = _xml_text_bands(doc, slide)
    if not (isinstance(edge_probe, dict) and edge_probe.get("available")):
        return top, bottom
    partname = str(slide.slide_layout.part.partname)
    probed = (edge_probe.get("layouts") or {}).get(partname)
    if not isinstance(probed, dict):
        return top, bottom
    edge_lines = probed.get("edge_lines")
    if not edge_lines:
        return _text_bands(doc, slide, edge_probe=edge_probe)
    slot_rects = [nd.bounds(p) for p in targets.values() if role(p) in (1, 2, 3, 4, 7, 18)]
    slot_rects = [r for r in slot_rects if min(r[2:]) > 0]
    cand_top, cand_bottom = top, bottom
    for el in edge_lines:
        edge = el.get("edge")
        b = el.get("box_emu")
        if edge not in ("top", "bottom") or not b or len(b) != 4:
            continue
        ex, ey, ew, eh = [int(v) for v in b]
        if ew <= 0 or eh <= 0:
            continue
        wide = ew >= round(width * 0.55)
        if edge == "top":
            # A narrow top corner badge only collides if a slot horizontally overlaps it AND intrudes above ey+eh.
            overlaps = (not slot_rects) or any(
                min(ex + ew, sx + sw) - max(ex, sx) > 0 and sy < ey + eh
                for sx, sy, sw, _ in slot_rects
            )
        else:
            # A bottom footer reserves space beneath any horizontally overlapping slot (guarding against top pushdown).
            overlaps = (not slot_rects) or any(
                min(ex + ew, sx + sw) - max(ex, sx) > 0 for sx, _, sw, _ in slot_rects
            )
        if not (wide or overlaps):
            continue
        if edge == "top":
            cand_top = max(cand_top, min(round(height * 0.40), ey + eh))
        elif edge == "bottom":
            cand_bottom = min(cand_bottom, max(round(height * 0.60), ey))
    if cand_bottom - cand_top >= round(height * 0.25):
        return cand_top, cand_bottom
    return top, bottom


def fit_inherited_slots(doc, targets, band=None):
    # A template can retain its old master coordinates after its page size changes.
    # Never perturb placeholders that already fit cleanly inside bounds & reserved band.
    rects = {i: nd.bounds(p) for i, p in targets.items() if role(p) in (1, 2, 3, 4, 7, 18)}
    rects = {i: rect for i, rect in rects.items() if min(rect[2:]) > 0}
    if not rects:
        return {}
    original = {i: list(rect) for i, rect in rects.items()}
    for axis, limit in enumerate((doc.slide_width, doc.slide_height)):
        low = min(rect[axis] for rect in rects.values())
        high = max(rect[axis] + rect[axis + 2] for rect in rects.values())
        start_ok, end_ok = band if axis == 1 and band else (0, limit)
        # Never perturb clean placeholders already inside page bounds over <= 3pt edge-band padding jitter.
        tol = 38100 if (axis == 1 and band and low >= 0 and high <= limit) else 0
        if low >= start_ok - tol and high <= end_ok + tol:
            continue
        pad = min(max(0, low), round(limit * 0.05))
        if (start_ok, end_ok) != (0, limit):
            span = min(high - low, end_ok - start_ok)
            pad = max(start_ok, min(low, end_ok - span))
            end_ok = pad + span
        else:
            end_ok -= pad
        factor = (end_ok - pad) / (high - low)
        for rect in rects.values():
            start, size = rect[axis], rect[axis + 2]
            left = pad + round((start - low) * factor)
            right = pad + round((start + size - low) * factor)
            rect[axis], rect[axis + 2] = left, right - left
    changed = {}
    for idx, rect in rects.items():
        if rect != original[idx] and min(rect[2:]) > 0:
            slot = targets[idx]
            slot.left, slot.top, slot.width, slot.height = rect
            changed[idx] = original[idx]
    return changed


def arrange(doc, sl, body, title, item, edge_probe=None):
    targets = {p.placeholder_format.idx: p for p in sl.placeholders if role(p) not in (13, 15, 16)}
    band = _effective_band_for_slots(doc, sl, targets, edge_probe=edge_probe)
    previous = fit_inherited_slots(doc, targets, band)
    choices = item.get("slots", [])
    plan = {c["shape_id"]: c for c in choices}
    available = {s.shape_id for s in body + ([title] if title is not None else [])}
    if len(plan) != len(choices) or set(plan) - available:
        raise ValueError("Unknown or repeated source shape")
    used = set()
    result = {}

    def assign(obj, cfg):
        if ("idx" in cfg) == ("box" in cfg):
            raise ValueError("Use exactly one idx or normalized box")
        idx = cfg.get("idx")
        if idx is not None:
            if type(idx) != int or idx not in targets or idx in used:
                raise ValueError(f"Unavailable or repeated slot {idx}")
            p = targets[idx]
            if role(p) in (5, 13, 14, 15, 16):
                raise ValueError("Reserved placeholder")
            if (role(p) in (1, 3)) != (obj is title):
                raise ValueError("Title slot conflict")
            if is_text(obj) and role(p) not in (1, 2, 3, 4, 7):
                raise ValueError("Incompatible text slot")
            used.add(idx)
            area = nd.bounds(p)
        else:
            area = nd.box(doc, cfg["box"])
        if min(area[2:]) <= 0:
            raise ValueError("Empty destination area")
        result[obj.shape_id] = (idx, area)

    for obj in body + ([title] if title is not None else []):
        if obj.shape_id in plan:
            assign(obj, plan[obj.shape_id])
    if title is not None and title.shape_id not in result:
        slot = next((i for i, p in targets.items() if role(p) in (1, 3)), None)
        if slot is not None:
            assign(title, dict(idx=slot))
        else:
            band_top, band_bottom = band
            title_top = max(0.035, band_top / doc.slide_height)
            title_h = min(0.15, max(0.08, (band_bottom / doc.slide_height) - title_top - 0.02))
            assign(title, dict(box=[0.05, title_top, 0.9, title_h]))
    todo = [s for s in body if s.shape_id not in result]
    free = [i for i, p in targets.items() if role(p) in (2, 4, 7, 18) and i not in used]
    text_free = sum(role(targets[i]) != 18 for i in free)
    text_todo = sum(is_text(s) for s in todo)
    if len(free) >= len(todo) and text_free >= text_todo:
        for obj in sorted(todo, key=lambda s: not is_text(s)):
            valid = [i for i in free if role(targets[i]) != 18 or not is_text(obj)]
            if not valid:
                raise ValueError("No available text placeholder. Specify slots")
            idx = min(
                valid,
                key=lambda i: (
                    role(targets[i]) != 18 if nd.is_picture(obj) else role(targets[i]) == 18,
                    i,
                ),
            )
            assign(obj, dict(idx=idx))
            free.remove(idx)
    elif todo:
        if any(c["shape_id"] in {v.shape_id for v in body} for c in choices):
            raise ValueError("Insufficient free placeholders. Map remaining objects with box")
        # Hybrid inheritance: when >=2 free placeholders exist, bind primary text object(s) to
        # native placeholders (preserving master styling) and subdivide the remaining placeholder
        # bounding box for overflow shapes so no ghost empty placeholders remain!
        non_pic_free = [i for i in free if role(targets[i]) != 18]
        text_objs = [s for s in todo if is_text(s)]
        if len(free) >= 2 and non_pic_free and text_objs:
            bind_budget = min(len(non_pic_free), len(free) - 1, len(text_objs))
            for obj in text_objs[:bind_budget]:
                idx = non_pic_free.pop(0)
                assign(obj, dict(idx=idx))
                free.remove(idx)
            rem_todo = [s for s in todo if s.shape_id not in result]
            if free:
                boxes_rem = [nd.bounds(targets[i]) for i in free]
                x = min(b[0] for b in boxes_rem)
                y = min(b[1] for b in boxes_rem)
                r_edge = max(b[0] + b[2] for b in boxes_rem)
                b_edge = max(b[1] + b[3] for b in boxes_rem)
                w, h = r_edge - x, b_edge - y
            else:
                x, y, w, h = nd.box(doc, [0.05, 0.23, 0.90, 0.66])
            cols = 1 if (w <= h * 1.15) else 2
            rows = (len(rem_todo) + cols - 1) // cols
            gap = round(doc.slide_height * 0.018)
            for j, obj in enumerate(rem_todo):
                cw = (w - gap * (cols - 1)) // cols
                ch = (h - gap * (rows - 1)) // rows
                result[obj.shape_id] = (
                    None,
                    (x + (j % cols) * (cw + gap), y + (j // cols) * (ch + gap), cw, ch),
                )
        else:
            if len(free) == 1 and role(targets[free[0]]) != 4:
                x, y, w, h = nd.bounds(targets[free[0]])
            else:
                x, y, w, h = nd.box(doc, [0.05, 0.23, 0.90, 0.66])
                band_top, band_bottom = band
                title_end = 0
                if title is not None and title.shape_id in result:
                    t_area = result[title.shape_id][1]
                    title_end = t_area[1] + t_area[3] + round(doc.slide_height * 0.02)
                safe_top = max(y, band_top, title_end)
                safe_bottom = min(y + h, band_bottom)
                if safe_bottom - safe_top >= round(doc.slide_height * 0.20):
                    y, h = safe_top, safe_bottom - safe_top
            cols = 2 if len(todo) > 1 else 1
            rows = (len(todo) + cols - 1) // cols
            gap = round(doc.slide_width * 0.018)
            for j, obj in enumerate(todo):
                cw, ch = (w - gap * (cols - 1)) // cols, (h - gap * (rows - 1)) // rows
                result[obj.shape_id] = (
                    None,
                    (x + (j % cols) * (cw + gap), y + (j // cols) * (ch + gap), cw, ch),
                )
    for j, (id1, (_, area)) in enumerate(result.items()):
        x, y, w, h = area
        for id2, (_, other) in list(result.items())[:j]:
            a, b, c, d = other
            cross = max(0, min(x + w, a + c) - max(x, a)) * max(0, min(y + h, b + d) - max(y, b))
            if area == other or (cross > 0.75 * min(w * h, c * d) and id1 in plan and id2 in plan):
                raise ValueError(f"Overlapping destinations for shapes {id1} and {id2}")
    return result, targets, previous


def is_text(sh):
    return sh.has_text_frame and (sh.shape_type == 17 or sh.is_placeholder) and bool(sh.text.strip())


def build(prs, spec, root, add_page, edge_probe=None):
    if not spec.get("starting_deck_rel"):
        return [add_page(prs, s, n, spec, root, edge_probe=edge_probe) for n, s in enumerate(spec["slides"], 1)]
    try:
        from pptx import Presentation
    except ImportError as exc:
        raise RuntimeError(
            "Install python-pptx and Pillow for native presentation files. Missing module: "
            + str(exc.name)
        ) from exc
    orig = Presentation(str(source(root, spec["starting_deck_rel"])))
    records = []
    # Allocate every destination slide first so forward/backward internal slide links resolve cleanly.
    jobs, slide_map = [], {}
    preserve = spec.get("placement") == "uniform"
    for item in spec["slides"]:
        k = item["source_slide"]
        old = orig.slides[k - 1]
        content = [
            s
            for s in old.shapes
            if not (
                s.is_placeholder and s.has_text_frame and not s.text.strip() and not nd.is_picture(s)
            )
        ]
        title = old.shapes.title
        if "title_shape_id" in item:
            title = nd.shape_by_id(old, item["title_shape_id"])
        title = next((s for s in content if title is not None and s.shape_id == title.shape_id), None)
        body = [s for s in content if s is not title]
        if preserve and not any(k2 in item for k2 in ("layout_index", "layout_name")):
            layouts = prs.slide_masters[item.get("master_index", 0)].slide_layouts
            matched = [j for j, layout in enumerate(layouts) if layout.name == old.slide_layout.name]
            if len(matched) == 1:
                item["layout_index"] = matched[0]
        sl = prs.slides.add_slide(select(prs, item, body))
        # When source slide used a plain textbox heading (old.shapes.title is None) and the target
        # layout provides a native title placeholder, promote the top-most heading so Title 1 is
        # properly inherited instead of left as an empty ghost placeholder.
        if (
            not preserve
            and title is None
            and "title_shape_id" not in item
            and not item.get("slots")
            and any(role(p) in (1, 3) for p in sl.placeholders)
        ):
            top_cands = [
                s for s in body
                if is_text(s)
                and "footer" not in (s.name or "").lower()
                and int(getattr(s, "top", 0) or 0) <= int(orig.slide_height * 0.25)
            ]
            if top_cands:
                title = min(top_cands, key=lambda s: (int(getattr(s, "top", 0) or 0), int(getattr(s, "left", 0) or 0)))
                body = [s for s in content if s is not title]
        slide_map[old.part] = sl.part
        jobs.append((item, old, sl, content, body, title))
    bind = partial(rebind, slide_map=slide_map)
    for item, old, sl, content, body, title in jobs:
        k = item["source_slide"]
        theme_map = _theme_color_map(sl)
        slide_bg_rgb = _resolve_slide_bg_rgb(sl, theme_map)
        contrast_edits = []
        if preserve:
            pass
            uniform_band = _text_bands(prs, sl, edge_probe=edge_probe)
            plan = positions(
                prs,
                orig,
                sl,
                content,
                band=uniform_band if uniform_band != (0, prs.slide_height) else None,
            )
        else:
            plan, targets, previous = arrange(prs, sl, body, title, item, edge_probe=edge_probe)
        ledger = []
        dest_shapes = []
        for obj in content:
            idx, area = plan[obj.shape_id]
            try:
                if preserve:
                    dest = clone(old, sl, obj, area, bind)
                elif is_text(obj):
                    dest = targets[idx] if idx is not None else sl.shapes.add_textbox(*area)
                    if idx is not None:
                        dest.left, dest.top, dest.width, dest.height = area
                    transfer_text(old, sl, obj, dest, bind)
                else:
                    dest = cloned_shape(old, sl, obj, area, bind)
                dest_shapes.append((obj, dest, idx, area))
            except Exception as e:
                raise ValueError(f"source page {k}, shape {obj.shape_id}: {e}") from e
        # Remove truly unused empty placeholders (incl. empty title slots) so no ghost boxes survive.
        if not preserve:
            used_ph_ids = {dest.shape_id for _, dest, idx, _ in dest_shapes if idx is not None}
            for ph_idx, ph_sh in list(targets.items()):
                if role(ph_sh) in (1, 2, 3, 4, 7, 18) and ph_sh.shape_id not in used_ph_ids:
                    if not nd.is_picture(ph_sh) and (not ph_sh.has_text_frame or not ph_sh.text.strip()):
                        parent_el = ph_sh._element.getparent()
                        if parent_el is not None:
                            parent_el.remove(ph_sh._element)
        # Run contrast adaptation after all slide shapes are placed so enclosing card rects behind
        # transparent textboxes are accurately detected in true slide z-order.
        all_slide_shapes = list(sl.shapes)
        for obj, dest, idx, area in dest_shapes:
            try:
                contrast_edits.extend(
                    adapt_text_contrast(
                        sl,
                        dest,
                        slide_bg_rgb,
                        theme_map,
                        slide_number=item["slide_number"],
                        sibling_shapes=all_slide_shapes,
                    )
                )
                expected_sig = signature(obj, slide_map)
                if expected_sig != signature(dest):
                    raise ValueError("content mismatch")
                ledger.append(
                    dict(
                        source_id=obj.shape_id,
                        source_name=obj.name,
                        target_id=dest.shape_id,
                        target_idx=idx,
                        source_emu=nd.bounds(obj),
                        slot_emu=list(area),
                        **({"inherited_slot_emu": previous[idx]} if not preserve and idx in previous else {}),
                        actual_emu=nd.bounds(dest),
                        kind=str(obj.shape_type),
                        content=expected_sig,
                    )
                )
            except Exception as e:
                raise ValueError(f"source page {k}, shape {obj.shape_id}: {e}") from e
        notes = old.notes_slide.notes_text_frame if old.has_notes_slide else None
        if notes and notes.text:
            dest_notes = sl.notes_slide.notes_text_frame._txBody
            for p in dest_notes.xpath("./a:p"):
                dest_notes.remove(p)
            for p in notes._txBody.xpath("./a:p"):
                note_clone = deepcopy(p)
                bind(note_clone, old.notes_slide, sl.notes_slide)
                dest_notes.append(note_clone)
        item["speaker_notes"] = notes.text if notes else ""
        records.append(
            dict(
                slide_number=item["slide_number"],
                source_slide=k,
                action="mapped_from_source",
                master_index=item.get("master_index", 0),
                layout_index=item["layout_index"],
                layout=sl.slide_layout.name,
                source_objects=len(content),
                placement="uniform" if preserve else "slots",
                mappings=ledger,
                notes=item["speaker_notes"],
                after_title=item["title"],
                **({"contrast_adaptations": contrast_edits} if contrast_edits else {}),
            )
        )
    return records


class GeometryReview(ValueError):
    """A native object requires a different placement."""


def review(doc, spec, root, records):
    for rec in records:
        if rec["action"] != "mapped_from_source":
            continue
        sl = doc.slides[rec["slide_number"] - 1]
        dest = {s.shape_id: s for s in sl.shapes}
        ids = {m["target_id"] for m in rec["mappings"]}
        if len(ids) != rec["source_objects"]:
            raise ValueError("Object coverage mismatch")
        for m in rec["mappings"]:
            obj = dest[m["target_id"]]
            if signature(obj) != m["content"]:
                raise ValueError(f"Saved content mismatch for {m['source_name']}")
            x, y, w, h = nd.bounds(obj)
            if nd.is_picture(obj) and abs(w * m["source_emu"][3] - h * m["source_emu"][2]) > sum(
                m["source_emu"][2:]
            ):
                raise ValueError(f"p{rec['slide_number']}: picture aspect changed")
            a, b, c, d = m["slot_emu"]
            if rec.get("placement") == "uniform":
                m["verified_bounds"] = all(abs(v-u)<=2 for v,u in zip((x,y,w,h),(a,b,c,d)))
                m["in_bounds"] = min(x,y)>=-2 and x+w<=doc.slide_width+2 and y+h<=doc.slide_height+2
                if not (m["verified_bounds"] and m["in_bounds"]):
                    raise GeometryReview(f"p{rec['slide_number']}: inspect retained native bounds")
            if min(x - a, y - b, a + c - x - w, b + d - y - h) < -2:
                raise ValueError("Mapped object exceeds slot")
        if (sl.notes_slide.notes_text_frame.text if sl.has_notes_slide else "") != rec["notes"]:
            raise ValueError("Notes mismatch")
        rec["reopened_verified"] = True


# === Merged Section: v8/v10.1 Enhancements ===

#!/usr/bin/env python3
"""v8.0.0 shared surgical enhancements for Academic Slide Editor (09) & Slide Template Adapter (10).

Capabilities (zero mandatory external deps; optional PyMuPDF/PIL/python-pptx guarded):
  1. auto_crop_pdf_figures: automatic 220-DPI caption-trimmed paper figure extraction at `init`
  2. audit_numeric_provenance: slide-by-slide scientific number grounding -> content_map.json
  3. audit_independent_integrity: OOXML autofit / layout-rel / slidenum / picture-AR / theme hash ->
     template_integrity.json & independent_audit.json
  4. record_version_and_reproduce: versions/v0_start.pptx..vK.pptx + change_log.md + reproduce.sh
  5. strip_autofit_on_prs: remove <a:normAutofit>/<a:spAutoFit> before save (no silent shrinking)
  6. delete_and_reorder_slides: clean OOXML slide deletion & arbitrary slide_order reordering
"""

import sys
sys.dont_write_bytecode = True

import contextlib
from datetime import datetime, timezone
import hashlib
import io
import json
import pathlib
import re
import secrets
import shutil
import xml.etree.ElementTree as ET
import zipfile
from typing import Any

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from ooxml_core import sha256_file, try_import_pymupdf, write_json_lf, write_text_lf

CAPTION_RE = re.compile(r"^\s*(?:Fig(?:ure|\.)?\s*\d+[A-Za-z]?|图\s*\d+[A-Za-z]?|Scheme\s*\d+|Chart\s*\d+)\s*[:.：—\- ]", re.I)
NUM_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])([+-]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][+-]?\d+)?)(?:\s*(%|°C|K|nm|μm|um|mm|cm|mL|mg|kg|mol|mM|μM|eV|kJ|MPa|GPa|ms|Hz|kHz|MHz|min|h|s|px|dpi|pt))?")
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def auto_crop_pdf_figures(input_dir: pathlib.Path, work_dir: pathlib.Path, max_figs: int = 12, dpi: int = 220) -> list[dict[str, Any]]:
    """Auto-detect and crop paper figures from input PDFs into work_dir/auto_figures/fig_XX.png."""
    fitz = try_import_pymupdf()
    if fitz is None:
        return []
    out_dir = work_dir / "auto_figures"
    results: list[dict[str, Any]] = []
    fig_idx = 0

    for pdf_p in sorted(input_dir.rglob("*.pdf")):
        if not pdf_p.is_file():
            continue
        rel_pdf = pdf_p.relative_to(input_dir).as_posix()
        try:
            with contextlib.redirect_stdout(sys.stderr):
                doc = fitz.open(str(pdf_p))
        except Exception:
            continue
        try:
            for pno in range(len(doc)):
                if fig_idx >= max_figs:
                    break
                page = doc[pno]
                pr = page.rect
                if pr.width <= 10 or pr.height <= 10:
                    continue

                # Gather text blocks & image bboxes
                try:
                    blocks = page.get_text("blocks") or []
                except Exception:
                    blocks = []
                captions = []
                for b in blocks:
                    if len(b) >= 5 and isinstance(b[4], str):
                        txt = " ".join(b[4].split())
                        if CAPTION_RE.match(txt) and len(txt) >= 10:
                            captions.append((fitz.Rect(b[0], b[1], b[2], b[3]), txt))

                # Collect embedded image rects on this page
                img_rects = []
                try:
                    for info in page.get_image_info(xrefs=True) or []:
                        bb = info.get("bbox")
                        if bb and len(bb) == 4:
                            rc = fitz.Rect(bb)
                            if rc.width >= pr.width * 0.14 and rc.height >= pr.height * 0.08:
                                img_rects.append(rc)
                except Exception:
                    pass

                # Merge overlapping/nearby image rects into candidate figure boxes
                merged: list[Any] = []
                for rc in sorted(img_rects, key=lambda r: (r.y0, r.x0)):
                    placed = False
                    for i, cur in enumerate(merged):
                        expanded = fitz.Rect(cur.x0 - 16, cur.y0 - 16, cur.x1 + 16, cur.y1 + 16)
                        if expanded.intersects(rc):
                            merged[i] = cur | rc
                            placed = True
                            break
                    if not placed:
                        merged.append(rc)

                # If no embedded raster image but a Figure caption exists (pure vector figure), infer region above caption
                candidates: list[tuple[Any, str]] = []
                used_caps: set[int] = set()
                for rc in merged:
                    best_cap = ""
                    best_ci = -1
                    best_dist = 9999.0
                    for ci, (cr, ctxt) in enumerate(captions):
                        # Caption usually just below or just above figure
                        d_below = cr.y0 - rc.y1
                        d_above = rc.y0 - cr.y1
                        if -12 <= d_below <= 90 and abs(d_below) < best_dist:
                            best_dist = abs(d_below); best_cap = ctxt; best_ci = ci
                        elif -12 <= d_above <= 70 and abs(d_above) < best_dist:
                            best_dist = abs(d_above); best_cap = ctxt; best_ci = ci
                    if best_ci >= 0:
                        used_caps.add(best_ci)
                    candidates.append((rc, best_cap))

                # Fallback for vector-only figures with unmatched captions
                for ci, (cr, ctxt) in enumerate(captions):
                    if ci in used_caps or len(candidates) >= 3:
                        continue
                    top_y = max(pr.y0 + 24, cr.y0 - pr.height * 0.36)
                    if cr.y0 - top_y >= pr.height * 0.12:
                        vec_rc = fitz.Rect(max(pr.x0 + 18, cr.x0 - 10), top_y, min(pr.x1 - 18, max(cr.x1 + 10, pr.x0 + pr.width * 0.85)), max(top_y + 20, cr.y0 - 4))
                        candidates.append((vec_rc, ctxt))

                for rc, cap in candidates:
                    if fig_idx >= max_figs:
                        break
                    clip = fitz.Rect(
                        max(pr.x0 + 0.5, rc.x0 - 4),
                        max(pr.y0 + 0.5, rc.y0 - 4),
                        min(pr.x1 - 0.5, rc.x1 + 4),
                        min(pr.y1 - 0.5, rc.y1 + 4),
                    )
                    if clip.width < 40 or clip.height < 30:
                        continue
                    fig_idx += 1
                    fid = f"fig_{fig_idx:02d}"
                    out_dir.mkdir(parents=True, exist_ok=True)
                    out_png = out_dir / f"{fid}.png"
                    try:
                        with contextlib.redirect_stdout(sys.stderr):
                            pix = page.get_pixmap(clip=clip, dpi=dpi, alpha=False)
                            pix.save(str(out_png))
                        w, h = int(pix.width), int(pix.height)
                        results.append({
                            "figure_id": fid,
                            "source_pdf": rel_pdf,
                            "page": pno + 1,
                            "bbox_pt": [round(clip.x0, 1), round(clip.y0, 1), round(clip.x1, 1), round(clip.y1, 1)],
                            "box_norm": [
                                round(clip.x0 / pr.width, 4),
                                round(clip.y0 / pr.height, 4),
                                round(clip.x1 / pr.width, 4),
                                round(clip.y1 / pr.height, 4),
                            ],
                            "width_px": w,
                            "height_px": h,
                            "aspect_ratio": round(w / float(max(1, h)), 2),
                            "caption": cap[:220],
                            "work_rel": f"auto_figures/{fid}.png",
                            "sha256": sha256_file(out_png),
                        })
                    except Exception:
                        fig_idx -= 1
        finally:
            doc.close()
    return results


def _norm_num_token(raw: str) -> str:
    s = raw.replace(",", "").strip()
    if s.startswith("+"):
        s = s[1:]
    try:
        v = float(s)
        if abs(v - round(v)) < 1e-9 and "e" not in s.lower():
            return str(int(round(v)))
        return f"{v:.6g}"
    except ValueError:
        return s


def _extract_meaningful_numbers(text: str) -> list[str]:
    out: list[str] = []
    for m in NUM_TOKEN_RE.finditer(text or ""):
        raw = m.group(1)
        unit = m.group(2) or ""
        clean = raw.replace(",", "")
        # Skip trivial small plain integers (0..15) without decimal/percent/unit (e.g. slide numbers, step counts)
        if not unit and "." not in clean and "e" not in clean.lower():
            try:
                iv = abs(int(clean))
                if iv <= 15 or (1950 <= iv <= 2035):
                    continue
            except ValueError:
                pass
        tok = _norm_num_token(clean)
        if tok not in out:
            out.append(tok)
    return out


def audit_numeric_provenance(pptx_path: pathlib.Path, input_dir: pathlib.Path, work_dir: pathlib.Path, output_dir: pathlib.Path) -> dict[str, Any]:
    """Extract scientific numbers on each slide & notes and verify presence in source corpus -> content_map.json."""
    try:
        from pptx import Presentation
    except ImportError:
        return {"available": False}

    # Build corpus number bank from corpus-digest.md + all text/csv/json/md/pdf/pptx inputs
    corpus_chunks: list[str] = []
    digest_p = work_dir / "corpus-digest.md"
    if digest_p.is_file():
        corpus_chunks.append(digest_p.read_text(encoding="utf-8", errors="replace"))
    for p in sorted(input_dir.rglob("*")):
        if not p.is_file():
            continue
        ext = p.suffix.lower()
        if ext in (".md", ".txt", ".csv", ".tsv", ".json", ".tex", ".xml"):
            try:
                corpus_chunks.append(p.read_text(encoding="utf-8", errors="replace")[:300000])
            except Exception:
                pass
        elif ext == ".pptx":
            try:
                d0 = Presentation(str(p))
                for sl in d0.slides:
                    for sh in sl.shapes:
                        if sh.has_text_frame:
                            corpus_chunks.append(sh.text)
                        if sh.has_table:
                            for r in sh.table.rows:
                                corpus_chunks.extend(c.text for c in r.cells)
            except Exception:
                pass
        elif ext == ".pdf":
            fitz = try_import_pymupdf()
            if fitz is not None:
                try:
                    with contextlib.redirect_stdout(sys.stderr):
                        doc = fitz.open(str(p))
                        for pg in doc:
                            corpus_chunks.append(pg.get_text("text"))
                        doc.close()
                except Exception:
                    pass

    corpus_text = "\n".join(corpus_chunks)
    corpus_nums = set(_extract_meaningful_numbers(corpus_text))
    # Also allow raw digits match with 1-decimal rounding tolerance
    corpus_floats: list[float] = []
    for tok in corpus_nums:
        try:
            corpus_floats.append(float(tok))
        except ValueError:
            pass

    def _is_grounded(tok: str) -> bool:
        if tok in corpus_nums:
            return True
        if tok in corpus_text:
            return True
        try:
            v = float(tok)
            return any(abs(v - cf) <= max(1e-4, 0.005 * abs(cf)) for cf in corpus_floats)
        except ValueError:
            return False

    prs = Presentation(str(pptx_path))
    slides_map: list[dict[str, Any]] = []
    tot_n = 0
    grounded_n = 0
    all_unsupported: list[dict[str, Any]] = []

    for idx, sl in enumerate(prs.slides, 1):
        texts = []
        for sh in sl.shapes:
            if sh.has_text_frame:
                texts.append(sh.text)
            if sh.has_table:
                for row in sh.table.rows:
                    texts.extend(cell.text for cell in row.cells)
        notes = ""
        try:
            if sl.has_notes_slide and sl.notes_slide.notes_text_frame:
                notes = sl.notes_slide.notes_text_frame.text or ""
        except Exception:
            pass
        nums = _extract_meaningful_numbers("\n".join(texts + [notes]))
        gr = [n for n in nums if _is_grounded(n)]
        un = [n for n in nums if n not in gr]
        tot_n += len(nums)
        grounded_n += len(gr)
        if un:
            all_unsupported.append({"slide": idx, "unsupported_numbers": un})
        slides_map.append({
            "slide_number": idx,
            "numbers_checked": len(nums),
            "grounded_numbers": gr,
            "unsupported_numbers": un,
        })

    ratio = round(grounded_n / float(tot_n), 4) if tot_n > 0 else 1.0
    report = {
        "pptx_name": pptx_path.name,
        "total_scientific_numbers": tot_n,
        "grounded_numbers_count": grounded_n,
        "grounding_ratio": ratio,
        "unsupported_by_slide": all_unsupported,
        "slides": slides_map,
    }
    write_json_lf(output_dir / "content_map.json", report)
    return report


def strip_autofit_on_prs(prs) -> int:
    """Remove <a:normAutofit> and <a:spAutoFit> from slide text frames to prevent silent font shrinkage."""
    stripped = 0
    try:
        from lxml import etree  # type: ignore
    except Exception:
        return 0
    tag_norm = f"{{{A_NS}}}normAutofit"
    tag_sp = f"{{{A_NS}}}spAutoFit"
    tag_no = f"{{{A_NS}}}noAutofit"
    for sl in prs.slides:
        for body_pr in sl._element.findall(f".//{{{A_NS}}}bodyPr"):
            removed = False
            for child in list(body_pr):
                if child.tag in (tag_norm, tag_sp):
                    body_pr.remove(child)
                    removed = True
                    stripped += 1
            if removed and body_pr.find(tag_no) is None:
                etree.SubElement(body_pr, tag_no)
    return stripped


def audit_independent_integrity(pptx_path: pathlib.Path, output_dir: pathlib.Path, template_path: pathlib.Path | None = None) -> dict[str, Any]:
    """Independent OOXML & image aspect-ratio integrity audit -> template_integrity.json & independent_audit.json."""
    autofit_hits: list[dict[str, Any]] = []
    missing_layout_rels: list[int] = []
    slidenum_pages: list[int] = []
    pic_ar_issues: list[dict[str, Any]] = []
    template_changed_parts: list[str] = []

    with zipfile.ZipFile(pptx_path, "r") as zf:
        slide_names = sorted(
            [n for n in zf.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)],
            key=lambda s: int(re.search(r"(\d+)", s).group(1)),
        )
        for sidx, sname in enumerate(slide_names, 1):
            xml_bytes = zf.read(sname)
            root = ET.fromstring(xml_bytes)
            # Check autofit tags
            af_cnt = len(root.findall(f".//{{{A_NS}}}normAutofit")) + len(root.findall(f".//{{{A_NS}}}spAutoFit"))
            if af_cnt:
                autofit_hits.append({"slide": sidx, "autofit_nodes": af_cnt})
            # Check slidenum field
            for fld in root.findall(f".//{{{A_NS}}}fld"):
                if fld.attrib.get("type") == "slidenum":
                    slidenum_pages.append(sidx)
                    break
            # Check real slideLayout relationship
            rels_name = f"ppt/slides/_rels/{pathlib.PurePosixPath(sname).name}.rels"
            has_layout = False
            rel_map: dict[str, str] = {}
            if rels_name in zf.namelist():
                r_root = ET.fromstring(zf.read(rels_name))
                for rel in r_root:
                    rid = rel.attrib.get("Id", "")
                    tgt = rel.attrib.get("Target", "")
                    rtyp = rel.attrib.get("Type", "")
                    rel_map[rid] = tgt
                    if rtyp.endswith("/slideLayout"):
                        has_layout = True
            if not has_layout:
                missing_layout_rels.append(sidx)

            # Check embedded picture aspect ratio distortion (>8% flagged)
            try:
                with contextlib.redirect_stdout(sys.stderr):
                    from PIL import Image
                for pic in root.findall(f".//{{{P_NS}}}pic"):
                    blip = pic.find(f".//{{{A_NS}}}blip")
                    ext = pic.find(f".//{{{P_NS}}}spPr/{{{A_NS}}}xfrm/{{{A_NS}}}ext")
                    if blip is None or ext is None:
                        continue
                    rid = blip.attrib.get(f"{{{R_NS}}}embed", "")
                    cx, cy = int(ext.attrib.get("cx", "0")), int(ext.attrib.get("cy", "0"))
                    if not rid or cx <= 0 or cy <= 0 or rid not in rel_map:
                        continue
                    target_rel = rel_map[rid]
                    # Resolve relative to ppt/slides/
                    media_part = str(pathlib.PurePosixPath("ppt/slides").joinpath(target_rel)).replace("ppt/slides/../", "ppt/")
                    if media_part.startswith("../"):
                        media_part = "ppt/" + media_part.lstrip("../")
                    if media_part not in zf.namelist():
                        continue
                    # Account for srcRect crop if present
                    crop = pic.find(f".//{{{P_NS}}}blipFill/{{{A_NS}}}srcRect")
                    l_c = int(crop.attrib.get("l", "0")) / 100000.0 if crop is not None else 0.0
                    r_c = int(crop.attrib.get("r", "0")) / 100000.0 if crop is not None else 0.0
                    t_c = int(crop.attrib.get("t", "0")) / 100000.0 if crop is not None else 0.0
                    b_c = int(crop.attrib.get("b", "0")) / 100000.0 if crop is not None else 0.0
                    with Image.open(io.BytesIO(zf.read(media_part))) as im:
                        iw = im.width * max(0.05, 1.0 - l_c - r_c)
                        ih = im.height * max(0.05, 1.0 - t_c - b_c)
                    nat_ar = iw / float(max(1.0, ih))
                    placed_ar = cx / float(cy)
                    rel_err = abs(placed_ar - nat_ar) / max(0.01, nat_ar)
                    if rel_err > 0.08:
                        pic_ar_issues.append({"slide": sidx, "media": media_part, "natural_ar": round(nat_ar, 3), "placed_ar": round(placed_ar, 3), "distortion_pct": round(rel_err * 100.0, 1)})
            except Exception:
                pass

        # Byte-identical master/layout/theme check against template_path if supplied
        if template_path and template_path.is_file():
            with zipfile.ZipFile(template_path, "r") as tzf:
                for part in tzf.namelist():
                    if part.startswith(("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/")) and part.endswith(".xml"):
                        if part not in zf.namelist():
                            template_changed_parts.append(f"missing:{part}")
                        elif hashlib.sha256(tzf.read(part)).hexdigest() != hashlib.sha256(zf.read(part)).hexdigest():
                            template_changed_parts.append(part)

    integrity = {
        "pptx_name": pptx_path.name,
        "pptx_sha256": sha256_file(pptx_path),
        "slide_count": len(slide_names),
        "autofit_free": len(autofit_hits) == 0,
        "autofit_hits": autofit_hits,
        "all_slides_have_layout_rel": len(missing_layout_rels) == 0,
        "missing_layout_rels": missing_layout_rels,
        "slidenum_field_slides": slidenum_pages,
        "picture_aspect_ratio_issues": pic_ar_issues,
        "template_parts_byte_identical": len(template_changed_parts) == 0,
        "template_changed_parts": template_changed_parts,
    }
    write_json_lf(output_dir / "template_integrity.json", integrity)
    write_json_lf(output_dir / "independent_audit.json", {
        "status": "PASS" if (integrity["all_slides_have_layout_rel"] and integrity["template_parts_byte_identical"] and not pic_ar_issues) else "WARN",
        "integrity": integrity,
    })
    return integrity


def record_version_and_reproduce(
    output_dir: pathlib.Path,
    spec_path: pathlib.Path,
    case_path: pathlib.Path,
    input_dir: pathlib.Path,
    index_path: pathlib.Path,
    work_dir: pathlib.Path,
    pptx_path: pathlib.Path,
    starting_pptx_path: pathlib.Path | None,
    engine_script: pathlib.Path,
    slide_count: int,
    warnings: list[str],
) -> dict[str, Any]:
    """Maintain output_dir/versions/v0_start.pptx..vK.pptx, change_log.md, and reproduce.sh."""
    ver_dir = output_dir / "versions"
    ver_dir.mkdir(parents=True, exist_ok=True)
    if starting_pptx_path and starting_pptx_path.is_file():
        v0 = ver_dir / "v0_start.pptx"
        if not v0.exists():
            shutil.copyfile(starting_pptx_path, v0)

    existing = sorted(
        [int(m.group(1)) for p in ver_dir.glob("v*.pptx") if (m := re.fullmatch(r"v(\d+)\.pptx", p.name))],
    )
    next_k = (existing[-1] + 1) if existing else 1
    vk_path = ver_dir / f"v{next_k}.pptx"
    shutil.copyfile(pptx_path, vk_path)
    sha = sha256_file(pptx_path)

    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    log_p = output_dir / "change_log.md"
    header = "# Deck Version & Rollback Log\n\n" if not log_p.is_file() else log_p.read_text(encoding="utf-8")
    entry = (
        f"## v{next_k} ({ts})\n"
        f"- **Artifact**: `{pptx_path.name}` (archived at `versions/v{next_k}.pptx`, SHA-256 `{sha[:16]}`)\n"
        f"- **Slides**: `{slide_count}` | **Warnings**: `{len(warnings)}`\n"
        f"- **Rollback**: `cp versions/v{max(0, next_k - 1)}{'_start' if next_k == 1 and starting_pptx_path else ''}.pptx {pptx_path.name}`\n\n"
    )
    write_text_lf(log_p, header + entry)

    repro_sh = (
        "#!/usr/bin/env sh\n"
        "set -eu\n"
        f"python3 -B \"{engine_script}\" build "
        f"--spec \"{spec_path}\" --index \"{index_path}\" --case \"{case_path}\" "
        f"--input \"{input_dir}\" --work \"{work_dir}\" --output \"{output_dir}\"\n"
        f"python3 -B \"{output_dir / 'verify_pptx_deck.py'}\" \"{output_dir}\" \"{input_dir}\"\n"
    )
    write_text_lf(output_dir / "reproduce.sh", repro_sh)
    return {"version": f"v{next_k}", "version_file": f"versions/v{next_k}.pptx", "change_log": "change_log.md", "reproduce_sh": "reproduce.sh"}


def delete_slides_by_numbers(prs, delete_nums_1based: list[int]) -> list[int]:
    """Cleanly delete slides by 1-based index (descending order) via OOXML sldIdLst + relationship drop."""
    deleted: list[int] = []
    sld_id_lst = prs.slides._sldIdLst
    for n in sorted(set(delete_nums_1based), reverse=True):
        if 1 <= n <= len(sld_id_lst):
            sld_id = sld_id_lst[n - 1]
            rid = sld_id.rId
            prs.part.drop_rel(rid)
            sld_id_lst.remove(sld_id)
            deleted.append(n)
    return sorted(deleted)


def reorder_slides(prs, new_order_1based: list[int]) -> list[int]:
    """Reorder slides via OOXML sldIdLst given a permutation of 1..N."""
    sld_id_lst = prs.slides._sldIdLst
    n = len(sld_id_lst)
    if sorted(new_order_1based) != list(range(1, n + 1)):
        raise ValueError(f"slide_order must be a permutation of 1..{n}, got {new_order_1based}")
    elems = [sld_id_lst[i] for i in range(n)]
    for e in elems:
        sld_id_lst.remove(e)
    for pos in new_order_1based:
        sld_id_lst.append(elems[pos - 1])
    return list(new_order_1based)


def resolve_figure_ids_in_spec(spec: dict[str, Any], index_obj: dict[str, Any]) -> int:
    """Resolve slide-level `figure_id` (e.g. 'fig_01') into exact `pdf_crop` using init's auto_figures."""
    figs = index_obj.get("auto_figures") if isinstance(index_obj, dict) else None
    if not isinstance(figs, list) or not figs:
        return 0
    by_id = {f["figure_id"]: f for f in figs if isinstance(f, dict) and f.get("figure_id")}
    resolved = 0
    for sl in spec.get("slides", []) if isinstance(spec.get("slides"), list) else []:
        if not isinstance(sl, dict):
            continue
        fid = sl.pop("figure_id", None)
        if fid and fid in by_id and not sl.get("pdf_crop") and not sl.get("image_rel"):
            f = by_id[fid]
            sl["pdf_crop"] = {
                "source_rel": f["source_pdf"],
                "page": f["page"],
                "rect_pt": f["bbox_pt"],
            }
            resolved += 1
    return resolved


def post_build_v8_enrich(
    output_dir: pathlib.Path,
    work_dir: pathlib.Path,
    input_dir: pathlib.Path,
    spec_path: pathlib.Path,
    case_path: pathlib.Path,
    index_path: pathlib.Path,
    engine_script: pathlib.Path,
    spec: dict[str, Any],
    template_path: pathlib.Path | None = None,
    starting_path: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Run non-destructive post-build v8 audits (numeric provenance, OOXML integrity, versions & reproduce.sh)."""
    val_p = output_dir / "validation.json"
    if not val_p.is_file():
        return {}
    val = json.loads(val_p.read_text(encoding="utf-8"))
    if not val.get("passed"):
        return {}
    pptx_candidates = [p for p in sorted(output_dir.glob("*.pptx")) if "backup" not in p.name.lower()]
    if not pptx_candidates:
        return {}
    pptx_path = pptx_candidates[0]
    warnings = list(val.get("warnings") or [])

    cmap = audit_numeric_provenance(pptx_path, input_dir, work_dir, output_dir)
    integ = audit_independent_integrity(pptx_path, output_dir, template_path=template_path)
    ver = record_version_and_reproduce(
        output_dir=output_dir,
        spec_path=spec_path,
        case_path=case_path,
        input_dir=input_dir,
        index_path=index_path,
        work_dir=work_dir,
        pptx_path=pptx_path,
        starting_pptx_path=starting_path,
        engine_script=engine_script,
        slide_count=int(integ.get("slide_count", 0)),
        warnings=warnings,
    )
    return {"content_map": cmap, "integrity": integ, "version": ver}

