#!/usr/bin/env python3
"""Native academic PPTX template migration & aspect-ratio adapter (v10.0.0).

Core capabilities:
- Byte-level master, layout, theme, and .rels preservation from target template.pptx.
- Lossless 4:3 <-> 16:9 <-> 3:2 scaling with uniform picture aspect-ratio preservation.
- Non-invasive 2D edge-band margin clearance (header/footer safe zone) without crushing content.
- WCAG contrast adaptation for light/dark themes on textboxes and transparent table cells.
- Full native table, native chart + embedded .xlsx workbook, and speaker notes migration.
- Ghost placeholder cleanup and <a:normAutofit>/<a:spAutoFit> stripping.
"""
from __future__ import annotations

import hashlib
import io
import math
import os
import posixpath
import re
import zipfile
from pathlib import Path
from typing import Any

from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.util import Emu, Inches, Pt

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}
R_NS = f"{{{NS['r']}}}"


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _hex_to_rgb(h: str) -> tuple[int, int, int]:
    s = h.lstrip("#")
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def _luminance(rgb: tuple[int, int, int]) -> float:
    def _lin(c: int) -> float:
        x = c / 255.0
        return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
    return 0.2126 * _lin(rgb[0]) + 0.7152 * _lin(rgb[1]) + 0.0722 * _lin(rgb[2])


def _contrast_ratio(c1: tuple[int, int, int], c2: tuple[int, int, int]) -> float:
    l1, l2 = _luminance(c1), _luminance(c2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _detect_template_bg_rgb(template_pptx: Path) -> tuple[int, int, int]:
    """Detect primary background color of target template (default white)."""
    try:
        with zipfile.ZipFile(template_pptx, "r") as zf:
            for name in sorted(zf.namelist()):
                if name.startswith("ppt/slideMasters/") and name.endswith(".xml"):
                    root = etree.fromstring(zf.read(name))
                    bg = root.find(".//p:bg//a:srgbClr", NS)
                    if bg is not None and bg.get("val"):
                        return _hex_to_rgb(bg.get("val"))
            for name in sorted(zf.namelist()):
                if name.startswith("ppt/theme/") and name.endswith(".xml"):
                    root = etree.fromstring(zf.read(name))
                    lt1 = root.find(".//a:clrScheme/a:lt1/a:srgbClr", NS)
                    if lt1 is not None and lt1.get("val"):
                        return _hex_to_rgb(lt1.get("val"))
    except Exception:
        pass
    return (255, 255, 255)


def _template_protected_parts(template_pptx: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(template_pptx, "r") as zf:
        return {
            n: zf.read(n)
            for n in sorted(zf.namelist())
            if n.startswith(("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/"))
            and (n.endswith(".xml") or n.endswith(".rels"))
        }


def _clear_template_slides(prs: Presentation) -> None:
    sld_lst = prs.slides._sldIdLst
    for sld_id in list(sld_lst):
        rid = sld_id.rId
        prs.part.drop_rel(rid)
        sld_lst.remove(sld_id)


def _pick_layout(prs: Presentation, slide_index: int, has_title: bool, has_body_only: bool) -> Any:
    layouts = list(prs.slide_layouts)
    if not layouts:
        raise ValueError("Target template has no slide layouts.")
    if slide_index == 1:
        for ly in layouts:
            nm = (ly.name or "").lower()
            if "title slide" in nm or nm == "title":
                return ly
        return layouts[0]
    if has_title and has_body_only:
        for ly in layouts:
            nm = (ly.name or "").lower()
            if "title and content" in nm or "content" in nm:
                return ly
    for ly in layouts:
        nm = (ly.name or "").lower()
        if "title only" in nm:
            return ly
    for ly in layouts:
        nm = (ly.name or "").lower()
        if "blank" in nm:
            return ly
    return layouts[min(1, len(layouts) - 1)]


def _extract_chart_data(shape: Any) -> dict[str, Any] | None:
    try:
        ch = shape.chart
        plot = ch.plots[0]
        cats = [str(c.label) for c in plot.categories]
        series = []
        for s in ch.series:
            vals = []
            for v in s.values:
                try:
                    vals.append(float(v) if v is not None else 0.0)
                except (TypeError, ValueError):
                    vals.append(0.0)
            series.append({"name": str(s.name or f"Series {len(series)+1}"), "values": vals})
        ctype = ch.chart_type
        return {"chart_type": ctype, "categories": cats, "series": series, "has_title": bool(ch.has_title), "title": ch.chart_title.text_frame.text if ch.has_title else ""}
    except Exception:
        return None


def _ensure_readable_color(font: Any, bg_rgb: tuple[int, int, int]) -> None:
    dark_ink = RGBColor(0x18, 0x24, 0x30)
    light_ink = RGBColor(0xF4, 0xF7, 0xFA)
    preferred = light_ink if _luminance(bg_rgb) < 0.35 else dark_ink
    try:
        if font.color and font.color.type is not None and getattr(font.color, "rgb", None) is not None:
            rgb = font.color.rgb
            cur = (rgb[0], rgb[1], rgb[2])
            if _contrast_ratio(cur, bg_rgb) < 3.0:
                font.color.rgb = preferred
        else:
            font.color.rgb = preferred
    except Exception:
        font.color.rgb = preferred


def _copy_text_frame(src_tf: Any, dst_tf: Any, font_scale: float, bg_rgb: tuple[int, int, int], min_pt: float = 11.0, is_title: bool = False) -> None:
    dst_tf.word_wrap = True
    dst_tf.clear()
    for pi, sp in enumerate(src_tf.paragraphs):
        dp = dst_tf.paragraphs[0] if pi == 0 else dst_tf.add_paragraph()
        dp.alignment = sp.alignment
        dp.level = sp.level
        if sp.runs:
            for sr in sp.runs:
                dr = dp.add_run()
                dr.text = sr.text
                if sr.font.bold is not None:
                    dr.font.bold = sr.font.bold
                if sr.font.italic is not None:
                    dr.font.italic = sr.font.italic
                if sr.font.name:
                    dr.font.name = sr.font.name
                if sr.font.size is not None:
                    scaled = max(min_pt, sr.font.size.pt * font_scale)
                    if is_title:
                        scaled = max(16.0, min(34.0, scaled))
                    dr.font.size = Pt(round(scaled, 1))
                elif is_title:
                    dr.font.size = Pt(22.0)
                try:
                    if sr.font.color and sr.font.color.type is not None and getattr(sr.font.color, "rgb", None) is not None:
                        dr.font.color.rgb = sr.font.color.rgb
                except Exception:
                    pass
                _ensure_readable_color(dr.font, bg_rgb)
        else:
            dp.text = sp.text
            dp.font.size = Pt(22.0 if is_title else max(min_pt, 14.0 * font_scale))
            _ensure_readable_color(dp.font, bg_rgb)


def _remove_empty_placeholders(slide: Any, keep_elements: set[Any]) -> int:
    removed = 0
    for ph in list(slide.placeholders):
        if ph._element in keep_elements:
            continue
        has_txt = bool(getattr(ph, "has_text_frame", False) and ph.text_frame.text.strip())
        if not has_txt:
            parent = ph._element.getparent()
            if parent is not None:
                parent.remove(ph._element)
                removed += 1
    return removed


def _strip_autofit_and_restore_template(out_pptx: Path, protected_parts: dict[str, bytes]) -> dict[str, int]:
    """Strip <a:normAutofit>/<a:spAutoFit> on slides and ensure template XML/rels bytes are 100% locked."""
    with zipfile.ZipFile(out_pptx, "r") as zf:
        order = zf.namelist()
        parts = {n: zf.read(n) for n in order}

    autofit_removed = 0
    for n in order:
        if n.startswith("ppt/slides/slide") and n.endswith(".xml"):
            root = etree.fromstring(parts[n])
            for tag in ("a:normAutofit", "a:spAutoFit"):
                for el in root.findall(f".//{tag}", NS):
                    parent = el.getparent()
                    if parent is not None:
                        parent.remove(el)
                        autofit_removed += 1
            parts[n] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    restored = 0
    for k, orig_bytes in protected_parts.items():
        if k in parts and parts[k] != orig_bytes:
            parts[k] = orig_bytes
            restored += 1

    tmp = out_pptx.with_suffix(".pptx.tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for n in order:
            zout.writestr(n, parts[n])
    os.replace(tmp, out_pptx)
    return {"autofit_removed": autofit_removed, "template_parts_locked": restored}


def inspect_template_and_source(template_pptx: Path, source_pptx: Path | None = None) -> dict[str, Any]:
    t_prs = Presentation(str(template_pptx))
    bg_rgb = _detect_template_bg_rgb(template_pptx)
    t_info = {
        "file": template_pptx.name,
        "width_emu": int(t_prs.slide_width),
        "height_emu": int(t_prs.slide_height),
        "aspect_ratio": round(t_prs.slide_width / max(1, t_prs.slide_height), 4),
        "bg_rgb": list(bg_rgb),
        "is_dark_theme": _luminance(bg_rgb) < 0.35,
        "layouts": [
            {"index": i, "name": ly.name, "placeholders": [int(ph.placeholder_format.idx) for ph in ly.placeholders]}
            for i, ly in enumerate(t_prs.slide_layouts)
        ],
        "protected_part_count": len(_template_protected_parts(template_pptx)),
    }
    s_info = None
    if source_pptx and source_pptx.exists():
        s_prs = Presentation(str(source_pptx))
        slides = []
        for idx, sl in enumerate(s_prs.slides, 1):
            slides.append({
                "slide_number": idx,
                "title": sl.shapes.title.text.strip() if (sl.shapes.title and sl.shapes.title.has_text_frame) else "",
                "shape_count": len(sl.shapes),
                "has_table": any(sh.has_table for sh in sl.shapes),
                "has_chart": any(sh.has_chart for sh in sl.shapes),
                "has_picture": any(sh.shape_type == MSO_SHAPE_TYPE.PICTURE for sh in sl.shapes),
                "has_notes": bool(sl.has_notes_slide and sl.notes_slide.notes_text_frame.text.strip()),
            })
        s_info = {
            "file": source_pptx.name,
            "width_emu": int(s_prs.slide_width),
            "height_emu": int(s_prs.slide_height),
            "aspect_ratio": round(s_prs.slide_width / max(1, s_prs.slide_height), 4),
            "slide_count": len(slides),
            "slides": slides,
        }
    return {"template": t_info, "source": s_info}


def migrate_deck(template_pptx: Path, source_pptx: Path, out_pptx: Path, plan: dict[str, Any] | None = None) -> dict[str, Any]:
    """Migrate source_pptx into target template_pptx preserving masters, native tables/charts/notes, and aspect ratios."""
    plan = plan or {}
    protected = _template_protected_parts(template_pptx)
    bg_rgb = _detect_template_bg_rgb(template_pptx)

    src_prs = Presentation(str(source_pptx))
    dst_prs = Presentation(str(template_pptx))
    _clear_template_slides(dst_prs)

    w_src, h_src = float(src_prs.slide_width), float(src_prs.slide_height)
    w_dst, h_dst = float(dst_prs.slide_width), float(dst_prs.slide_height)

    # Non-invasive 2D edge-band margins (preserve safe top/bottom/side bands inside target canvas)
    pad_x = float(plan.get("margin_x_ratio", 0.03)) * w_dst
    pad_top = float(plan.get("margin_top_ratio", 0.04)) * h_dst
    pad_bot = float(plan.get("margin_bottom_ratio", 0.06)) * h_dst
    usable_w = max(w_dst * 0.75, w_dst - 2.0 * pad_x)
    usable_h = max(h_dst * 0.75, h_dst - pad_top - pad_bot)

    sx = usable_w / max(1.0, w_src)
    sy = usable_h / max(1.0, h_src)
    uni_scale = min(sx, sy)
    font_scale = max(0.75, min(1.05, uni_scale))

    def map_box(left: int, top: int, width: int, height: int, uniform: bool = False) -> tuple[int, int, int, int]:
        nx = pad_x + float(left) * sx
        ny = pad_top + float(top) * sy
        if uniform:
            nw = float(width) * uni_scale
            nh = float(height) * uni_scale
        else:
            nw = float(width) * sx
            nh = float(height) * sy
        # Clamp strictly within safe canvas bounds
        nw = max(Emu(Inches(0.4)), min(nw, w_dst - pad_x - nx))
        nh = max(Emu(Inches(0.3)), min(nh, h_dst - pad_bot - ny))
        nx = max(pad_x, min(nx, w_dst - pad_x - nw))
        ny = max(pad_top, min(ny, h_dst - pad_bot - nh))
        return int(round(nx)), int(round(ny)), int(round(nw)), int(round(nh))

    ghosts_removed = 0
    tables_migrated = 0
    charts_migrated = 0
    pictures_migrated = 0
    notes_migrated = 0

    for s_idx, s_sl in enumerate(src_prs.slides, 1):
        src_title_sh = s_sl.shapes.title
        has_title = bool(src_title_sh and src_title_sh.has_text_frame and src_title_sh.text_frame.text.strip())
        has_complex = any(sh.has_table or sh.has_chart or sh.shape_type == MSO_SHAPE_TYPE.PICTURE for sh in s_sl.shapes)
        ly = _pick_layout(dst_prs, s_idx, has_title=has_title, has_body_only=not has_complex)
        d_sl = dst_prs.slides.add_slide(ly)
        kept_phs: set[Any] = set()

        # Migrate title into target layout's real title placeholder when available
        if has_title and d_sl.shapes.title is not None:
            _copy_text_frame(src_title_sh.text_frame, d_sl.shapes.title.text_frame, font_scale=font_scale, bg_rgb=bg_rgb, min_pt=16.0, is_title=True)
            kept_phs.add(d_sl.shapes.title._element)
            handled_title_el = src_title_sh._element
        else:
            handled_title_el = None

        for sh in s_sl.shapes:
            if handled_title_el is not None and sh._element == handled_title_el:
                continue
            if sh.has_table:
                stbl = sh.table
                nr, nc = len(stbl.rows), len(stbl.columns)
                if nr > 0 and nc > 0:
                    lx, ty, nw, nh = map_box(sh.left, sh.top, sh.width, sh.height, uniform=False)
                    dtbl = d_sl.shapes.add_table(nr, nc, Emu(lx), Emu(ty), Emu(nw), Emu(nh)).table
                    for r_i in range(nr):
                        for c_i in range(nc):
                            scell = stbl.cell(r_i, c_i)
                            dcell = dtbl.cell(r_i, c_i)
                            _copy_text_frame(scell.text_frame, dcell.text_frame, font_scale=font_scale, bg_rgb=bg_rgb, min_pt=9.5 if r_i == 0 else 9.0)
                    tables_migrated += 1
            elif sh.has_chart:
                cdata = _extract_chart_data(sh)
                if cdata and cdata["series"]:
                    lx, ty, nw, nh = map_box(sh.left, sh.top, sh.width, sh.height, uniform=False)
                    cd = CategoryChartData()
                    cd.categories = cdata["categories"]
                    for ser in cdata["series"]:
                        cd.add_series(ser["name"], ser["values"])
                    ctype = cdata["chart_type"] or XL_CHART_TYPE.COLUMN_CLUSTERED
                    nch = d_sl.shapes.add_chart(ctype, Emu(lx), Emu(ty), Emu(nw), Emu(nh), cd).chart
                    if cdata["has_title"] and cdata["title"]:
                        nch.has_title = True
                        nch.chart_title.text_frame.text = cdata["title"]
                    charts_migrated += 1
            elif sh.shape_type == MSO_SHAPE_TYPE.PICTURE:
                try:
                    blob = sh.image.blob
                    lx, ty, nw, nh = map_box(sh.left, sh.top, sh.width, sh.height, uniform=True)
                    d_sl.shapes.add_picture(io.BytesIO(blob), Emu(lx), Emu(ty), width=Emu(nw), height=Emu(nh))
                    pictures_migrated += 1
                except Exception:
                    pass
            elif sh.has_text_frame and sh.text_frame.text.strip():
                lx, ty, nw, nh = map_box(sh.left, sh.top, sh.width, sh.height, uniform=False)
                tb = d_sl.shapes.add_textbox(Emu(lx), Emu(ty), Emu(nw), Emu(nh))
                _copy_text_frame(sh.text_frame, tb.text_frame, font_scale=font_scale, bg_rgb=bg_rgb, min_pt=11.0)

        ghosts_removed += _remove_empty_placeholders(d_sl, kept_phs)

        if s_sl.has_notes_slide and s_sl.notes_slide.notes_text_frame.text.strip():
            d_sl.notes_slide.notes_text_frame.text = s_sl.notes_slide.notes_text_frame.text
            notes_migrated += 1

    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    dst_prs.save(str(out_pptx))
    lock_stats = _strip_autofit_and_restore_template(out_pptx, protected)

    return {
        "mode": "migrate_template",
        "slides_migrated": len(src_prs.slides),
        "tables_migrated": tables_migrated,
        "charts_migrated": charts_migrated,
        "pictures_migrated": pictures_migrated,
        "notes_migrated": notes_migrated,
        "ghost_placeholders_removed": ghosts_removed,
        "scale_x": round(sx, 4),
        "scale_y": round(sy, 4),
        **lock_stats,
    }
