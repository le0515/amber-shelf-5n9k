#!/usr/bin/env python3
"""Surgical OOXML PPTX inspector, in-place editor, and academic deck builder (v10.0.0).

Design goals:
- Untouched slides, masters, layouts, themes, and media keep 100% byte-identical XML SHA-256.
- Cross-run rich-text replacement preserves <a:rPr>, hyperlinks, dynamic fields (<a:fld>), and linebreaks.
- Table cell edits preserve cell styling.
- Chart edits dual-sync BOTH chart XML caches (<c:numCache>/<c:strCache>) AND embedded .xlsx workbooks.
- Speaker notes edits stay strictly scoped to target slides.
- Supports clean from-scratch / template academic deck creation with native tables/charts,
  ghost-placeholder cleanup, and <a:normAutofit> stripping.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import posixpath
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from lxml import etree

try:
    import openpyxl  # type: ignore
except Exception:  # pragma: no cover
    openpyxl = None

try:
    from pptx import Presentation  # type: ignore
    from pptx.chart.data import CategoryChartData  # type: ignore
    from pptx.dml.color import RGBColor  # type: ignore
    from pptx.enum.chart import XL_CHART_TYPE  # type: ignore
    from pptx.util import Inches, Pt  # type: ignore
except Exception:  # pragma: no cover
    Presentation = None

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}
A_NS = f"{{{NS['a']}}}"
P_NS = f"{{{NS['p']}}}"
R_NS = f"{{{NS['r']}}}"
C_NS = f"{{{NS['c']}}}"


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _resolve_rel(source_part: str, target: str) -> str:
    base = posixpath.dirname(source_part)
    return posixpath.normpath(posixpath.join(base, target))


def _rels_path(part: str) -> str:
    d, name = posixpath.split(part)
    return f"{d}/_rels/{name}.rels" if d else f"_rels/{name}.rels"


def _ordered_slide_parts(zf: zipfile.ZipFile) -> list[str]:
    pres = etree.fromstring(zf.read("ppt/presentation.xml"))
    rels_root = etree.fromstring(zf.read("ppt/_rels/presentation.xml.rels"))
    rid_to_target = {
        el.get("Id"): _resolve_rel("ppt/presentation.xml", el.get("Target", ""))
        for el in rels_root.findall("rel:Relationship", NS)
    }
    slides = []
    for sld in pres.findall(".//p:sldIdLst/p:sldId", NS):
        rid = sld.get(f"{R_NS}id")
        if rid in rid_to_target:
            slides.append(rid_to_target[rid])
    return slides


def _slide_rel_targets(zf: zipfile.ZipFile, slide_part: str) -> dict[str, tuple[str, str]]:
    rp = _rels_path(slide_part)
    if rp not in zf.namelist():
        return {}
    root = etree.fromstring(zf.read(rp))
    out: dict[str, tuple[str, str]] = {}
    for el in root.findall("rel:Relationship", NS):
        rid = el.get("Id", "")
        rtype = el.get("Type", "")
        tgt = el.get("Target", "")
        mode = el.get("TargetMode", "")
        if mode == "External":
            out[rid] = (rtype, tgt)
        else:
            out[rid] = (rtype, _resolve_rel(slide_part, tgt))
    return out


def _extract_paragraph_text(p_el: etree._Element) -> str:
    chunks = []
    for ch in p_el:
        tag = etree.QName(ch).localname
        if tag == "r":
            t = ch.find("a:t", NS)
            if t is not None and t.text:
                chunks.append(t.text)
        elif tag == "fld":
            t = ch.find("a:t", NS)
            if t is not None and t.text:
                chunks.append(t.text)
        elif tag == "br":
            chunks.append("\n")
    return "".join(chunks)


def _extract_txbody_text(tx: etree._Element) -> str:
    return "\n".join(_extract_paragraph_text(p) for p in tx.findall("a:p", NS))


def _extract_chart_summary(zf: zipfile.ZipFile, chart_part: str) -> dict[str, Any]:
    root = etree.fromstring(zf.read(chart_part))
    rels = _slide_rel_targets(zf, chart_part)
    xlsx_part = next((tgt for _, (rt, tgt) in rels.items() if "package" in rt or tgt.endswith(".xlsx")), None)
    series_list = []
    for ser in root.findall(".//c:ser", NS):
        idx_el = ser.find("c:idx", NS)
        tx_v = ser.find(".//c:tx//c:v", NS)
        cats = [
            pt.findtext("c:v", default="", namespaces=NS)
            for pt in sorted(ser.findall(".//c:cat//c:pt", NS), key=lambda e: int(e.get("idx", "0")))
        ]
        vals = [
            pt.findtext("c:v", default="", namespaces=NS)
            for pt in sorted(ser.findall(".//c:val//c:pt", NS), key=lambda e: int(e.get("idx", "0")))
        ]
        series_list.append({
            "index": int(idx_el.get("val", "0")) if idx_el is not None else len(series_list),
            "name": tx_v.text if tx_v is not None else "",
            "categories": cats,
            "values": vals,
        })
    title_t = "".join(t.text or "" for t in root.findall(".//c:title//a:t", NS))
    return {"part": chart_part, "xlsx_part": xlsx_part, "title": title_t, "series": series_list}


def inspect_deck(pptx_path: Path) -> dict[str, Any]:
    """Deep read-only inventory of slides, XML hashes, shapes, tables, charts, and speaker notes."""
    with zipfile.ZipFile(pptx_path, "r") as zf:
        slide_parts = _ordered_slide_parts(zf)
        pres = etree.fromstring(zf.read("ppt/presentation.xml"))
        sz = pres.find("p:sldSz", NS)
        slide_w = int(sz.get("cx", "0")) if sz is not None else 0
        slide_h = int(sz.get("cy", "0")) if sz is not None else 0
        slides_info = []
        for s_idx, spart in enumerate(slide_parts, 1):
            raw_xml = zf.read(spart)
            sroot = etree.fromstring(raw_xml)
            rels = _slide_rel_targets(zf, spart)
            shapes = []
            for sp in sroot.findall(".//p:sp", NS):
                cnv = sp.find(".//p:cNvPr", NS)
                sid = int(cnv.get("id", "0")) if cnv is not None else 0
                sname = cnv.get("name", "") if cnv is not None else ""
                tx = sp.find("p:txBody", NS)
                text = _extract_txbody_text(tx) if tx is not None else ""
                shapes.append({"shape_id": sid, "name": sname, "kind": "text", "text": text})
            tables = []
            charts = []
            for gf in sroot.findall(".//p:graphicFrame", NS):
                cnv = gf.find(".//p:cNvPr", NS)
                sid = int(cnv.get("id", "0")) if cnv is not None else 0
                sname = cnv.get("name", "") if cnv is not None else ""
                tbl = gf.find(".//a:tbl", NS)
                if tbl is not None:
                    grid = []
                    for tr in tbl.findall("a:tr", NS):
                        grid.append([
                            _extract_txbody_text(tc.find("a:txBody", NS)) if tc.find("a:txBody", NS) is not None else ""
                            for tc in tr.findall("a:tc", NS)
                        ])
                    tables.append({"shape_id": sid, "name": sname, "rows": len(grid), "cols": len(grid[0]) if grid else 0, "cells": grid})
                ch_ref = gf.find(".//c:chart", NS)
                if ch_ref is not None:
                    rid = ch_ref.get(f"{R_NS}id", "")
                    if rid in rels:
                        csum = _extract_chart_summary(zf, rels[rid][1])
                        csum["shape_id"] = sid
                        csum["name"] = sname
                        charts.append(csum)
            notes_part = next((tgt for _, (rt, tgt) in rels.items() if rt.endswith("/notesSlide") and tgt in zf.namelist()), None)
            notes_text = ""
            if notes_part:
                nroot = etree.fromstring(zf.read(notes_part))
                notes_text = "\n".join(
                    _extract_txbody_text(sp.find("p:txBody", NS))
                    for sp in nroot.findall(".//p:spTree/p:sp", NS)
                    if sp.find("p:txBody", NS) is not None and (sp.find(".//p:ph[@type='body']", NS) is not None or not sp.findall(".//p:ph", NS))
                ).strip()
            slides_info.append({
                "slide_number": s_idx,
                "part": spart,
                "xml_sha256": sha256_bytes(raw_xml),
                "notes_part": notes_part,
                "notes_text": notes_text,
                "shapes": shapes,
                "tables": tables,
                "charts": charts,
            })
        master_hashes = {
            n: sha256_bytes(zf.read(n))
            for n in sorted(zf.namelist())
            if n.startswith(("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/")) and n.endswith(".xml")
        }
        return {
            "file": pptx_path.name,
            "sha256": sha256_bytes(pptx_path.read_bytes()),
            "slide_count": len(slides_info),
            "slide_width_emu": slide_w,
            "slide_height_emu": slide_h,
            "master_layout_theme_hashes": master_hashes,
            "slides": slides_info,
        }


# ---------------------------------------------------------------------------
# Cross-run rich-text surgical replacement
# ---------------------------------------------------------------------------

def _replace_in_paragraph(p_el: etree._Element, old: str, new: str, max_count: int = 0) -> int:
    """Replace `old` -> `new` across adjacent <a:r> runs while preserving first-matched <a:rPr> and <a:fld>/<a:br>."""
    if not old:
        return 0
    # Build segments: each segment is (kind, element, text)
    replaced = 0
    while True:
        if max_count and replaced >= max_count:
            break
        segs = []
        full_parts = []
        for ch in p_el:
            tag = etree.QName(ch).localname
            if tag == "r":
                t_el = ch.find("a:t", NS)
                txt = (t_el.text or "") if t_el is not None else ""
                segs.append(("r", ch, t_el, txt))
                full_parts.append(txt)
            elif tag == "fld":
                t_el = ch.find("a:t", NS)
                txt = (t_el.text or "") if t_el is not None else ""
                segs.append(("fld", ch, t_el, txt))
                full_parts.append(txt)
            elif tag == "br":
                segs.append(("br", ch, None, "\n"))
                full_parts.append("\n")
        full = "".join(full_parts)
        pos = full.find(old)
        if pos < 0:
            break
        end_pos = pos + len(old)
        # Map character span [pos, end_pos) across segments
        cur = 0
        spans = []
        for idx, (kind, el, t_el, txt) in enumerate(segs):
            nxt = cur + len(txt)
            if nxt > pos and cur < end_pos:
                spans.append((idx, kind, el, t_el, txt, max(0, pos - cur), min(len(txt), end_pos - cur)))
            cur = nxt
        if not spans or any(sp[1] != "r" for sp in spans):
            # Do not corrupt dynamic <a:fld> or manual <a:br>
            break
        first_idx, _, _, first_t, first_txt, s_lo, s_hi = spans[0]
        if len(spans) == 1:
            if first_t is not None:
                first_t.text = first_txt[:s_lo] + new + first_txt[s_hi:]
        else:
            last_idx, _, _, last_t, last_txt, _, l_hi = spans[-1]
            if first_t is not None:
                first_t.text = first_txt[:s_lo] + new
            for mid in spans[1:-1]:
                if mid[3] is not None:
                    mid[3].text = ""
            if last_t is not None:
                last_t.text = last_txt[l_hi:]
        replaced += 1
        if old in new:
            break
    return replaced


def _strip_autofit_in_xml(root: etree._Element) -> int:
    removed = 0
    for tag in ("a:normAutofit", "a:spAutoFit"):
        for el in root.findall(f".//{tag}", NS):
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)
                removed += 1
    return removed


def _update_xlsx_bytes(xlsx_bytes: bytes, categories: list[str] | None, series_updates: list[dict[str, Any]]) -> bytes:
    """Update embedded chart Excel workbook values cleanly using openpyxl."""
    if openpyxl is None:
        return xlsx_bytes
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    ws = wb.active
    if categories is not None:
        for r_i, cat in enumerate(categories, start=2):
            ws.cell(row=r_i, column=1, value=cat)
    for su in series_updates:
        s_idx = int(su.get("series_index", 0))
        col_i = 2 + s_idx
        if "name" in su and su["name"] is not None:
            ws.cell(row=1, column=col_i, value=su["name"])
        if "values" in su and su["values"] is not None:
            for r_i, val in enumerate(su["values"], start=2):
                try:
                    num = float(val)
                    ws.cell(row=r_i, column=col_i, value=int(num) if num.is_integer() and not isinstance(val, float) else num)
                except (TypeError, ValueError):
                    ws.cell(row=r_i, column=col_i, value=val)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _update_chart_xml_and_xlsx(
    parts: dict[str, bytes],
    chart_part: str,
    patch: dict[str, Any],
) -> dict[str, Any]:
    root = etree.fromstring(parts[chart_part])
    categories = patch.get("categories")
    series_updates = patch.get("series", [])
    if "series_index" in patch and not series_updates:
        series_updates = [patch]

    if "title" in patch and patch["title"] is not None:
        t_els = root.findall(".//c:title//a:t", NS)
        if t_els:
            t_els[0].text = str(patch["title"])
            for extra_t in t_els[1:]:
                extra_t.text = ""

    ser_nodes = root.findall(".//c:ser", NS)
    for su in series_updates:
        s_idx = int(su.get("series_index", 0))
        if not (0 <= s_idx < len(ser_nodes)):
            continue
        ser = ser_nodes[s_idx]
        if "name" in su and su["name"] is not None:
            tx_v = ser.find(".//c:tx//c:v", NS)
            if tx_v is not None:
                tx_v.text = str(su["name"])
        if categories is not None:
            str_cache = ser.find(".//c:cat/c:strRef/c:strCache", NS)
            if str_cache is not None:
                pt_cnt = str_cache.find("c:ptCount", NS)
                if pt_cnt is not None:
                    pt_cnt.set("val", str(len(categories)))
                for old_pt in list(str_cache.findall("c:pt", NS)):
                    str_cache.remove(old_pt)
                for idx, cat in enumerate(categories):
                    pt = etree.SubElement(str_cache, f"{C_NS}pt", idx=str(idx))
                    v = etree.SubElement(pt, f"{C_NS}v")
                    v.text = str(cat)
        if "values" in su and su["values"] is not None:
            vals = su["values"]
            num_cache = ser.find(".//c:val/c:numRef/c:numCache", NS)
            if num_cache is None:
                num_cache = ser.find(".//c:val/c:numLit", NS)
            if num_cache is not None:
                pt_cnt = num_cache.find("c:ptCount", NS)
                if pt_cnt is not None:
                    pt_cnt.set("val", str(len(vals)))
                for old_pt in list(num_cache.findall("c:pt", NS)):
                    num_cache.remove(old_pt)
                for idx, val in enumerate(vals):
                    pt = etree.SubElement(num_cache, f"{C_NS}pt", idx=str(idx))
                    v = etree.SubElement(pt, f"{C_NS}v")
                    v.text = str(val)

    parts[chart_part] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    # Dual-sync linked embedded xlsx workbook
    rp = _rels_path(chart_part)
    xlsx_synced = None
    if rp in parts:
        rroot = etree.fromstring(parts[rp])
        for rel in rroot.findall("rel:Relationship", NS):
            tgt = rel.get("Target", "")
            if tgt.endswith(".xlsx") or "package" in rel.get("Type", ""):
                xp = _resolve_rel(chart_part, tgt)
                if xp in parts:
                    parts[xp] = _update_xlsx_bytes(parts[xp], categories, series_updates)
                    xlsx_synced = xp
                    break
    return {"chart_part": chart_part, "xlsx_synced": xlsx_synced, "series_updated": len(series_updates)}


def apply_revision_plan(original_pptx: Path, plan: dict[str, Any], out_pptx: Path) -> dict[str, Any]:
    """Surgically patch target slides in-place while preserving untouched slides byte-for-byte."""
    with zipfile.ZipFile(original_pptx, "r") as zf:
        part_order = zf.namelist()
        parts = {n: zf.read(n) for n in part_order}
        slide_parts = _ordered_slide_parts(zf)
        rels_by_slide = {sp: _slide_rel_targets(zf, sp) for sp in slide_parts}

    touched_slides: set[int] = set()
    parsed_slides: dict[int, etree._Element] = {}
    parsed_notes: dict[int, tuple[str, etree._Element]] = {}
    log_entries: list[dict[str, Any]] = []

    def get_slide_root(snum: int) -> etree._Element:
        if not (1 <= snum <= len(slide_parts)):
            raise IndexError(f"Slide {snum} out of range (1..{len(slide_parts)})")
        if snum not in parsed_slides:
            parsed_slides[snum] = etree.fromstring(parts[slide_parts[snum - 1]])
        touched_slides.add(snum)
        return parsed_slides[snum]

    def get_notes_root(snum: int) -> tuple[str, etree._Element]:
        if snum in parsed_notes:
            return parsed_notes[snum]
        sp = slide_parts[snum - 1]
        rels = rels_by_slide[sp]
        np = next((tgt for _, (rt, tgt) in rels.items() if rt.endswith("/notesSlide") and tgt in parts), None)
        if not np:
            raise KeyError(f"Slide {snum} has no existing notesSlide XML part.")
        nroot = etree.fromstring(parts[np])
        parsed_notes[snum] = (np, nroot)
        touched_slides.add(snum)
        return np, nroot

    for idx, op in enumerate(plan.get("patches", [])):
        kind = op.get("op", "replace_text")
        snum = int(op["slide"])
        if kind == "replace_text":
            sroot = get_slide_root(snum)
            sid_filter = op.get("shape_id")
            sname_filter = op.get("shape_name")
            old = str(op["old"])
            new = str(op["new"])
            max_cnt = int(op.get("max_count", 0))
            hits = 0
            for sp in sroot.findall(".//p:sp", NS):
                cnv = sp.find(".//p:cNvPr", NS)
                sid = int(cnv.get("id", "0")) if cnv is not None else 0
                sname = cnv.get("name", "") if cnv is not None else ""
                if sid_filter is not None and sid != int(sid_filter):
                    continue
                if sname_filter is not None and sname != str(sname_filter):
                    continue
                tx = sp.find("p:txBody", NS)
                if tx is None:
                    continue
                for p_el in tx.findall("a:p", NS):
                    hits += _replace_in_paragraph(p_el, old, new, max_count=max_cnt)
                    if max_cnt and hits >= max_cnt:
                        break
            if op.get("include_tables"):
                for tc in sroot.findall(".//a:tbl//a:tc", NS):
                    tx = tc.find("a:txBody", NS)
                    if tx is not None:
                        for p_el in tx.findall("a:p", NS):
                            hits += _replace_in_paragraph(p_el, old, new, max_count=max_cnt)
            log_entries.append({"patch_index": idx, "op": kind, "slide": snum, "old": old, "new": new, "replacements": hits})

        elif kind == "set_table_cell":
            sroot = get_slide_root(snum)
            row_i, col_i = int(op["row"]), int(op["col"])
            tbl_idx = int(op.get("table_index", 0))
            sid_filter = op.get("shape_id")
            tables = []
            for gf in sroot.findall(".//p:graphicFrame", NS):
                cnv = gf.find(".//p:cNvPr", NS)
                sid = int(cnv.get("id", "0")) if cnv is not None else 0
                if sid_filter is not None and sid != int(sid_filter):
                    continue
                tbl = gf.find(".//a:tbl", NS)
                if tbl is not None:
                    tables.append(tbl)
            tbl = tables[tbl_idx]
            tc = tbl.findall("a:tr", NS)[row_i].findall("a:tc", NS)[col_i]
            tx = tc.find("a:txBody", NS)
            if "old" in op and op["old"] is not None:
                hits = sum(_replace_in_paragraph(p_el, str(op["old"]), str(op["new"])) for p_el in tx.findall("a:p", NS))
            else:
                p_els = tx.findall("a:p", NS)
                if p_els:
                    r_els = p_els[0].findall("a:r", NS)
                    if r_els:
                        t_el = r_els[0].find("a:t", NS)
                        if t_el is None:
                            t_el = etree.SubElement(r_els[0], f"{A_NS}t")
                        t_el.text = str(op["text"])
                        for er in r_els[1:]:
                            et = er.find("a:t", NS)
                            if et is not None:
                                et.text = ""
                    else:
                        r_new = etree.SubElement(p_els[0], f"{A_NS}r")
                        t_new = etree.SubElement(r_new, f"{A_NS}t")
                        t_new.text = str(op["text"])
                    for ep in p_els[1:]:
                        tx.remove(ep)
                hits = 1
            log_entries.append({"patch_index": idx, "op": kind, "slide": snum, "row": row_i, "col": col_i, "updated": hits})

        elif kind == "update_chart":
            sroot = get_slide_root(snum)
            rels = rels_by_slide[slide_parts[snum - 1]]
            c_idx = int(op.get("chart_index", 0))
            chart_parts = []
            for gf in sroot.findall(".//p:spTree/p:graphicFrame", NS):
                ch_ref = gf.find(".//c:chart", NS)
                if ch_ref is not None:
                    rid = ch_ref.get(f"{R_NS}id", "")
                    if rid in rels:
                        chart_parts.append(rels[rid][1])
            cp = chart_parts[c_idx]
            res = _update_chart_xml_and_xlsx(parts, cp, op)
            log_entries.append({"patch_index": idx, "op": kind, "slide": snum, **res})

        elif kind in ("replace_notes", "set_notes"):
            np, nroot = get_notes_root(snum)
            body_sps = [
                sp for sp in nroot.findall(".//p:spTree/p:sp", NS)
                if sp.find("p:txBody", NS) is not None and sp.find(".//p:ph[@type='body']", NS) is not None
            ]
            if not body_sps:
                body_sps = [sp for sp in nroot.findall(".//p:spTree/p:sp", NS) if sp.find("p:txBody", NS) is not None]
            hits = 0
            for sp in body_sps:
                tx = sp.find("p:txBody", NS)
                if kind == "replace_notes":
                    for p_el in tx.findall("a:p", NS):
                        hits += _replace_in_paragraph(p_el, str(op["old"]), str(op["new"]))
                else:
                    p_els = tx.findall("a:p", NS)
                    if p_els:
                        r_els = p_els[0].findall("a:r", NS)
                        if r_els and r_els[0].find("a:t", NS) is not None:
                            r_els[0].find("a:t", NS).text = str(op["text"])
                            for er in r_els[1:]:
                                if er.find("a:t", NS) is not None:
                                    er.find("a:t", NS).text = ""
                        else:
                            r_el = etree.SubElement(p_els[0], f"{A_NS}r")
                            t_el = etree.SubElement(r_el, f"{A_NS}t")
                            t_el.text = str(op["text"])
                        for ep in p_els[1:]:
                            tx.remove(ep)
                        hits = 1
                    break
            log_entries.append({"patch_index": idx, "op": kind, "slide": snum, "notes_part": np, "updated": hits})

    # Serialize ONLY touched slide/notes XML parts (untouched parts remain 100% byte-identical)
    autofit_stripped = 0
    for snum, sroot in parsed_slides.items():
        if plan.get("strip_autofit", True):
            autofit_stripped += _strip_autofit_in_xml(sroot)
        parts[slide_parts[snum - 1]] = etree.tostring(sroot, xml_declaration=True, encoding="UTF-8", standalone=True)
    for _, (np, nroot) in parsed_notes.items():
        parts[np] = etree.tostring(nroot, xml_declaration=True, encoding="UTF-8", standalone=True)

    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_pptx.with_suffix(".pptx.tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name in part_order:
            zout.writestr(name, parts[name])
    os.replace(tmp, out_pptx)

    # Optional structural slide ops (delete / reorder) applied via clean presentation.xml surgical update
    if plan.get("delete_slides") or plan.get("reorder_slides"):
        _apply_slide_structure_ops(out_pptx, plan.get("delete_slides"), plan.get("reorder_slides"))

    return {
        "mode": "edit_existing",
        "touched_slides": sorted(touched_slides),
        "untouched_slides": sorted(set(range(1, len(slide_parts) + 1)) - touched_slides),
        "autofit_stripped": autofit_stripped,
        "patch_log": log_entries,
    }


def _apply_slide_structure_ops(pptx_path: Path, delete_slides: list[int] | None, reorder: list[int] | None) -> None:
    with zipfile.ZipFile(pptx_path, "r") as zf:
        order = zf.namelist()
        parts = {n: zf.read(n) for n in order}
    pres = etree.fromstring(parts["ppt/presentation.xml"])
    sld_lst = pres.find("p:sldIdLst", NS)
    if sld_lst is None:
        return
    nodes = list(sld_lst.findall("p:sldId", NS))
    if delete_slides:
        del_set = set(int(x) for x in delete_slides)
        nodes = [n for i, n in enumerate(nodes, 1) if i not in del_set]
    if reorder:
        nodes = [nodes[int(i) - 1] for i in reorder if 1 <= int(i) <= len(nodes)]
    for ch in list(sld_lst):
        sld_lst.remove(ch)
    for n in nodes:
        sld_lst.append(n)
    parts["ppt/presentation.xml"] = etree.tostring(pres, xml_declaration=True, encoding="UTF-8", standalone=True)
    tmp = pptx_path.with_suffix(".pptx.tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name in order:
            zout.writestr(name, parts[name])
    os.replace(tmp, pptx_path)


# ---------------------------------------------------------------------------
# Clean Academic Deck Builder (mode: "create_new" or template-based)
# ---------------------------------------------------------------------------

def build_new_deck(plan: dict[str, Any], out_pptx: Path, template_pptx: Path | None = None) -> dict[str, Any]:
    if Presentation is None:
        raise RuntimeError("python-pptx is required to build new presentations.")
    prs = Presentation(str(template_pptx)) if (template_pptx and template_pptx.exists()) else Presentation()
    if not template_pptx:
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)

    for s_idx, spec in enumerate(plan.get("slides", []), 1):
        layout_idx = int(spec.get("layout_index", 0 if s_idx == 1 else min(1, len(prs.slide_layouts) - 1)))
        layout = prs.slide_layouts[min(layout_idx, len(prs.slide_layouts) - 1)]
        slide = prs.slides.add_slide(layout)

        # Populate title
        title_text = str(spec.get("title", ""))
        if slide.shapes.title is not None:
            slide.shapes.title.text = title_text
        elif title_text:
            tb = slide.shapes.add_textbox(Inches(0.6), Inches(0.35), prs.slide_width - Inches(1.2), Inches(0.8))
            p = tb.text_frame.paragraphs[0]
            p.text = title_text
            p.font.size = Pt(24)
            p.font.bold = True

        # Clean unused ghost placeholders (except title and primary body if bullets exist)
        bullets = spec.get("bullets") or []
        body_ph = None
        for ph in list(slide.placeholders):
            if ph == slide.shapes.title:
                continue
            if bullets and body_ph is None and ph.placeholder_format.idx in (1, 2):
                body_ph = ph
            else:
                el = ph._element
                if el.getparent() is not None:
                    el.getparent().remove(el)

        if bullets:
            tf = body_ph.text_frame if body_ph is not None else slide.shapes.add_textbox(Inches(0.65), Inches(1.3), Inches(5.8), Inches(4.8)).text_frame
            tf.clear()
            for bi, item in enumerate(bullets[:6]):
                p = tf.paragraphs[0] if bi == 0 else tf.add_paragraph()
                p.text = str(item)
                p.font.size = Pt(16)

        if spec.get("table"):
            t_spec = spec["table"]
            headers = t_spec.get("headers", [])
            rows_data = t_spec.get("rows", [])
            n_rows = len(rows_data) + (1 if headers else 0)
            n_cols = len(headers) if headers else (len(rows_data[0]) if rows_data else 0)
            if n_rows > 0 and n_cols > 0:
                top_in = 3.6 if n_cols >= 4 else 1.4
                left_in = 0.6 if n_cols >= 4 else 6.6
                width_in = (prs.slide_width / 914400.0) - 1.2 if n_cols >= 4 else 6.0
                shape = slide.shapes.add_table(n_rows, n_cols, Inches(left_in), Inches(top_in), Inches(width_in), Inches(min(3.3, 0.48 * n_rows)))
                tbl = shape.table
                r_off = 0
                if headers:
                    for ci, h in enumerate(headers):
                        cell = tbl.cell(0, ci)
                        cell.text = str(h)
                        for p in cell.text_frame.paragraphs:
                            p.font.bold = True
                            p.font.size = Pt(11)
                    r_off = 1
                for ri, rvals in enumerate(rows_data):
                    for ci, val in enumerate(rvals[:n_cols]):
                        cell = tbl.cell(ri + r_off, ci)
                        cell.text = str(val)
                        for p in cell.text_frame.paragraphs:
                            p.font.size = Pt(10.5)

        if spec.get("chart"):
            c_spec = spec["chart"]
            cd = CategoryChartData()
            cd.categories = list(c_spec.get("categories", []))
            for s in c_spec.get("series", []):
                cd.add_series(str(s["name"]), [float(v) for v in s["values"]])
            ctype = XL_CHART_TYPE.LINE if c_spec.get("type") == "line" else XL_CHART_TYPE.COLUMN_CLUSTERED
            slide.shapes.add_chart(ctype, Inches(6.5), Inches(1.4), Inches(6.1), Inches(4.5), cd)

        if spec.get("speaker_notes"):
            slide.notes_slide.notes_text_frame.text = str(spec["speaker_notes"])

    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_pptx.with_suffix(".pptx.tmp")
    prs.save(str(tmp))
    # Strip autofit across all slides cleanly
    with zipfile.ZipFile(tmp, "r") as zf:
        order = zf.namelist()
        parts = {n: zf.read(n) for n in order}
    for n in order:
        if n.startswith("ppt/slides/slide") and n.endswith(".xml"):
            r = etree.fromstring(parts[n])
            _strip_autofit_in_xml(r)
            parts[n] = etree.tostring(r, xml_declaration=True, encoding="UTF-8", standalone=True)
    with zipfile.ZipFile(out_pptx, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for n in order:
            zout.writestr(n, parts[n])
    tmp.unlink(missing_ok=True)
    return {"mode": "create_new", "slide_count": len(plan.get("slides", []))}
