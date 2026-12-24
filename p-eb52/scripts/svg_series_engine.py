#!/usr/bin/env python3
"""Lossless SVG series style unifier, nested-transform collision solver, and programmatic geometry auditor (v10.0.0)."""
from __future__ import annotations

import hashlib
import math
import re
import sys
from pathlib import Path
from typing import Any

from lxml import etree

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import svg_color_style as scs

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
NSMAP = {None: SVG_NS, "xlink": XLINK_NS}
SCI_TOKEN_RE = re.compile(r"(?:[A-Za-z]\s*=\s*-?\d+(?:\.\d+)?|-?\d+(?:\.\d+)?\s*(?:mL|uL|µL|L|mg|ug|µg|kg|g|mM|uM|µM|nM|M|mW|uW|W|°C|K|%|min|h|s|nm|µm|mm|cm))")


def _local(el: etree._Element) -> str:
    return etree.QName(el).localname if isinstance(el.tag, str) else ""


def _parse_style_attr(raw: str | None) -> dict[str, str]:
    out: dict[str, str] = {}
    if not raw:
        return out
    for item in raw.split(";"):
        if ":" in item:
            k, v = item.split(":", 1)
            k, v = k.strip().lower(), v.strip()
            if k:
                out[k] = v
    return out


def _serialize_style(d: dict[str, str]) -> str:
    return "; ".join(f"{k}: {v}" for k, v in d.items() if v)


def _get_prop(el: etree._Element, key: str) -> str | None:
    st = _parse_style_attr(el.get("style"))
    if key in st:
        return st[key]
    return el.get(key)


def _set_prop(el: etree._Element, key: str, val: str) -> None:
    st = _parse_style_attr(el.get("style"))
    if key in st:
        st[key] = val
        el.set("style", _serialize_style(st))
    else:
        el.set(key, val)


def _parse_num(raw: str | None, default: float = 0.0) -> float:
    if raw is None:
        return default
    m = re.match(r"^\s*(-?\d+(?:\.\d+)?)", str(raw))
    return float(m.group(1)) if m else default


def _parse_transform_translate(raw: str | None) -> tuple[float, float]:
    """Accumulate translation offset from translate(...) and matrix(a,b,c,d,e,f)."""
    if not raw:
        return 0.0, 0.0
    tx = ty = 0.0
    for m in re.finditer(r"translate\(\s*([^)]+)\)", raw):
        nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", m.group(1))]
        if len(nums) >= 1:
            tx += nums[0]
        if len(nums) >= 2:
            ty += nums[1]
    for m in re.finditer(r"matrix\(\s*([^)]+)\)", raw):
        nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", m.group(1))]
        if len(nums) == 6:
            tx += nums[4]
            ty += nums[5]
    return tx, ty


def _inline_css_style_blocks(root: etree._Element) -> int:
    """Inline simple tag / #id / .class CSS rules from <style> blocks and remove <style> elements."""
    removed = 0
    rules: list[tuple[str, dict[str, str]]] = []
    for st_el in list(root.findall(f".//{{{SVG_NS}}}style")):
        css = st_el.text or ""
        css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
        for m in re.finditer(r"([^{]+)\{([^}]*)\}", css):
            sels = [s.strip() for s in m.group(1).split(",") if s.strip()]
            decls = _parse_style_attr(m.group(2))
            for s in sels:
                rules.append((s, decls))
        parent = st_el.getparent()
        if parent is not None:
            parent.remove(st_el)
            removed += 1
    if not rules:
        return removed
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        loc = _local(el)
        eid = el.get("id") or ""
        classes = set((el.get("class") or "").split())
        for sel, decls in rules:
            matched = (
                sel == loc
                or (sel.startswith("#") and sel[1:] == eid)
                or (sel.startswith(".") and sel[1:] in classes)
                or (f".{loc}" == sel)
            )
            if matched:
                for k, v in decls.items():
                    if _get_prop(el, k) is None:
                        el.set(k, v)
    return removed


def _element_bbox(el: etree._Element, tx: float, ty: float, default_font_size: float = 14.0) -> tuple[float, float, float, float] | None:
    loc = _local(el)
    if loc == "rect":
        x, y = _parse_num(el.get("x")) + tx, _parse_num(el.get("y")) + ty
        w, h = _parse_num(el.get("width")), _parse_num(el.get("height"))
        return (x, y, x + w, y + h)
    if loc == "use":
        x, y = _parse_num(el.get("x")) + tx, _parse_num(el.get("y")) + ty
        w, h = _parse_num(el.get("width"), 24.0), _parse_num(el.get("height"), 24.0)
        return (x, y, x + w, y + h)
    if loc == "circle":
        cx, cy, r = _parse_num(el.get("cx")) + tx, _parse_num(el.get("cy")) + ty, _parse_num(el.get("r"))
        return (cx - r, cy - r, cx + r, cy + r)
    if loc == "ellipse":
        cx, cy = _parse_num(el.get("cx")) + tx, _parse_num(el.get("cy")) + ty
        rx, ry = _parse_num(el.get("rx")), _parse_num(el.get("ry"))
        return (cx - rx, cy - ry, cx + rx, cy + ry)
    if loc == "path":
        d = el.get("d") or ""
        nums = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", d)]
        if len(nums) >= 4:
            xs = [nums[i] + tx for i in range(0, len(nums) - 1, 2)]
            ys = [nums[i + 1] + ty for i in range(0, len(nums) - 1, 2)]
            return (min(xs), min(ys), max(xs), max(ys))
    if loc == "line":
        x1, y1 = _parse_num(el.get("x1")) + tx, _parse_num(el.get("y1")) + ty
        x2, y2 = _parse_num(el.get("x2")) + tx, _parse_num(el.get("y2")) + ty
        return (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
    if loc == "text":
        x, y = _parse_num(el.get("x")) + tx, _parse_num(el.get("y")) + ty
        fs = _parse_num(_get_prop(el, "font-size"), default_font_size)
        txt = "".join(el.itertext()).strip()
        w = sum(fs * (0.98 if ord(ch) > 127 else 0.58) for ch in txt)
        h = fs * 1.15
        anchor = (_get_prop(el, "text-anchor") or "start").lower()
        if anchor == "middle":
            x0, x1 = x - w / 2.0, x + w / 2.0
        elif anchor == "end":
            x0, x1 = x - w, x
        else:
            x0, x1 = x, x + w
        return (x0, y - fs * 0.88, x1, y + fs * 0.27)
    return None


def _boxes_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float], pad: float = 2.0) -> bool:
    return not (a[2] + pad <= b[0] or b[2] + pad <= a[0] or a[3] + pad <= b[1] or b[3] + pad <= a[1])


def _extract_sci_tokens(root: etree._Element) -> list[str]:
    tokens = []
    for el in root.iter():
        if _local(el) == "text":
            txt = "".join(el.itertext()).strip()
            tokens.extend(SCI_TOKEN_RE.findall(txt))
    return sorted(tokens)


def _iter_visible_with_transform(
    el: etree._Element,
    tx: float = 0.0,
    ty: float = 0.0,
    opacity: float = 1.0,
    in_defs: bool = False,
):
    loc = _local(el)
    if loc in ("defs", "symbol", "marker", "clipPath", "mask", "metadata", "title", "desc"):
        in_defs = True
    dtx, dty = _parse_transform_translate(el.get("transform"))
    op = opacity * _parse_num(_get_prop(el, "opacity"), 1.0)
    ntx, nty = tx + dtx, ty + dty
    yield el, ntx, nty, op, in_defs
    for ch in el:
        if isinstance(ch.tag, str):
            yield from _iter_visible_with_transform(ch, ntx, nty, op, in_defs)


def unify_svg_file(
    src_svg: Path,
    dst_svg: Path,
    palette: dict[str, str],
    term_map: dict[str, str],
    font_family: str | None = None,
    font_size: float | None = None,
    stroke_width: float | None = None,
    corner_radius: float | None = None,
    protect_symbols: bool = True,
) -> dict[str, Any]:
    """Unify one SVG figure losslessly while protecting symbols, geometry, scientific values, and collision safety."""
    raw_bytes = src_svg.read_bytes()
    root = etree.fromstring(raw_bytes)
    orig_sci = _extract_sci_tokens(root)
    style_blocks_removed = _inline_css_style_blocks(root)

    # Role colors normalized
    col_outline = scs.normalize_hex(palette.get("outline")) or "#254455"
    col_primary = scs.normalize_hex(palette.get("primary")) or "#006d72"
    col_secondary = scs.normalize_hex(palette.get("secondary")) or "#ca5b2c"
    col_accent = scs.normalize_hex(palette.get("accent")) or "#b88024"
    col_text = scs.normalize_hex(palette.get("text")) or "#153a46"

    # Synchronize <marker> arrowhead colors with accent/connector role
    markers_updated = 0
    for mk in root.findall(f".//{{{SVG_NS}}}marker"):
        for ch in mk.iter():
            if _local(ch) in ("path", "polygon", "polyline", "circle"):
                f_val = _get_prop(ch, "fill")
                s_val = _get_prop(ch, "stroke")
                if f_val and f_val.lower() != "none":
                    _set_prop(ch, "fill", col_accent)
                    markers_updated += 1
                if s_val and s_val.lower() != "none":
                    _set_prop(ch, "stroke", col_accent)
                    markers_updated += 1

    # Walk visible elements (preserving <defs><symbol> internal fidelity when protect_symbols=True)
    terms_replaced = 0
    color_remaps: dict[str, str] = {}
    moved_labels: list[dict[str, Any]] = []

    outline_box: tuple[float, float, float, float] | None = None
    obstacles: list[tuple[str, tuple[float, float, float, float]]] = []
    movable_texts: list[tuple[etree._Element, float, float]] = []
    fixed_texts: list[tuple[str, tuple[float, float, float, float]]] = []

    # ViewBox fallback boundary
    vb_raw = root.get("viewBox")
    if vb_raw:
        vb_nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", vb_raw)]
        canvas_box = (vb_nums[0], vb_nums[1], vb_nums[0] + vb_nums[2], vb_nums[1] + vb_nums[3]) if len(vb_nums) == 4 else (0.0, 0.0, 720.0, 215.0)
    else:
        canvas_box = (0.0, 0.0, _parse_num(root.get("width"), 720.0), _parse_num(root.get("height"), 215.0))

    for el, tx, ty, eff_op, in_defs in _iter_visible_with_transform(root):
        if in_defs and protect_symbols:
            continue
        loc = _local(el)
        eid = (el.get("id") or "").strip()
        eid_low = eid.lower()

        if loc == "text":
            # Single-pass term replacement on text & tspan children
            if el.text:
                new_t, cnt = scs.replace_terms_single_pass(el.text, term_map)
                if cnt:
                    el.text = new_t
                    terms_replaced += cnt
            for ts in el.findall(f".//{{{SVG_NS}}}tspan"):
                if ts.text:
                    new_t, cnt = scs.replace_terms_single_pass(ts.text, term_map)
                    if cnt:
                        ts.text = new_t
                        terms_replaced += cnt
            old_f = _get_prop(el, "fill")
            if old_f:
                nh = scs.normalize_hex(old_f, eff_op)
                if nh:
                    color_remaps[nh] = col_text
            _set_prop(el, "fill", col_text)
            if font_size is not None:
                _set_prop(el, "font-size", str(int(font_size) if float(font_size).is_integer() else font_size))
            if font_family:
                _set_prop(el, "font-family", font_family)
            bb = _element_bbox(el, tx, ty, default_font_size=font_size or 14.0)
            if eid_low.startswith("tag") or eid_low.startswith("label"):
                movable_texts.append((el, tx, ty))
            elif bb is not None:
                fixed_texts.append((eid or "text", bb))
            continue

        if loc in ("rect", "path", "line", "polyline", "polygon", "circle", "ellipse"):
            f_old = _get_prop(el, "fill")
            s_old = _get_prop(el, "stroke")
            if eid_low == "outline" or "frame" in eid_low or "border" in eid_low:
                _set_prop(el, "stroke", col_outline)
                if not f_old or f_old.lower() == "none":
                    _set_prop(el, "fill", "none")
                if stroke_width is not None:
                    _set_prop(el, "stroke-width", str(stroke_width))
                bb = _element_bbox(el, tx, ty)
                if bb is not None:
                    outline_box = bb
            elif eid_low == "primary":
                if f_old:
                    nh = scs.normalize_hex(f_old, eff_op)
                    if nh:
                        color_remaps[nh] = col_primary
                _set_prop(el, "fill", col_primary)
                if corner_radius is not None and loc == "rect":
                    el.set("rx", str(corner_radius))
                bb = _element_bbox(el, tx, ty)
                if bb is not None:
                    obstacles.append((eid, bb))
            elif eid_low == "secondary":
                if f_old:
                    nh = scs.normalize_hex(f_old, eff_op)
                    if nh:
                        color_remaps[nh] = col_secondary
                _set_prop(el, "fill", col_secondary)
                if corner_radius is not None and loc == "rect":
                    el.set("rx", str(corner_radius))
                bb = _element_bbox(el, tx, ty)
                if bb is not None:
                    obstacles.append((eid, bb))
            elif eid_low == "accent" or "arrow" in eid_low or "connector" in eid_low:
                if s_old:
                    nh = scs.normalize_hex(s_old, eff_op)
                    if nh:
                        color_remaps[nh] = col_accent
                _set_prop(el, "stroke", col_accent)
                if stroke_width is not None:
                    _set_prop(el, "stroke-width", str(stroke_width))
                bb = _element_bbox(el, tx, ty)
                if bb is not None:
                    obstacles.append((eid, bb))
            else:
                # General role-separated restyling avoiding fill==stroke collapse
                f_hex = scs.normalize_hex(f_old, eff_op)
                s_hex = scs.normalize_hex(s_old, eff_op)
                if f_hex and f_hex != "#ffffff":
                    target = col_primary if not scs.is_neutral_color(f_hex) else (palette.get("card_surface") or f_hex)
                    _set_prop(el, "fill", target)
                    color_remaps[f_hex] = target
                if s_hex:
                    target_s = col_outline if scs.is_neutral_color(s_hex) else col_accent
                    if _get_prop(el, "fill") == target_s:
                        target_s = col_outline
                    _set_prop(el, "stroke", target_s)
                    color_remaps[s_hex] = target_s
                bb = _element_bbox(el, tx, ty)
                if bb is not None and (bb[2] - bb[0]) < (canvas_box[2] - canvas_box[0]) * 0.8:
                    obstacles.append((eid or loc, bb))
        elif loc == "use":
            bb = _element_bbox(el, tx, ty)
            if bb is not None:
                obstacles.append((eid or "use", bb))

    # Nested-transform collision resolution for movable tag labels (keeping all tags inside outline/canvas)
    bounds = outline_box or canvas_box
    margin = 4.0
    placed_boxes: list[tuple[str, tuple[float, float, float, float]]] = list(obstacles) + list(fixed_texts)

    def _is_clear(box: tuple[float, float, float, float]) -> bool:
        if box[0] < bounds[0] + margin or box[2] > bounds[2] - margin or box[1] < bounds[1] + margin or box[3] > bounds[3] - margin:
            return False
        return not any(_boxes_overlap(box, ob, pad=3.0) for _, ob in placed_boxes)

    fs_eff = font_size or 14.0
    for t_el, tx, ty in movable_texts:
        cur_box = _element_bbox(t_el, tx, ty, default_font_size=fs_eff)
        if cur_box is None:
            continue
        eid = t_el.get("id") or "tag"
        if _is_clear(cur_box):
            placed_boxes.append((eid, cur_box))
            continue
        orig_x = _parse_num(t_el.get("x"))
        orig_y = _parse_num(t_el.get("y"))
        w = cur_box[2] - cur_box[0]
        h = cur_box[3] - cur_box[1]
        best_xy = None
        # Search horizontal shifts first (preserving row alignment), then vertical+horizontal grid
        cand_offsets = []
        for dx in range(0, 320, 8):
            if dx:
                cand_offsets.extend([(dx, 0), (-dx, 0)])
        for dy in (18, -18, 28, -28, 40, -40):
            for dx in range(0, 260, 16):
                cand_offsets.append((dx, dy))
                if dx:
                    cand_offsets.append((-dx, dy))
        for dx, dy in cand_offsets:
            cand_box = (cur_box[0] + dx, cur_box[1] + dy, cur_box[2] + dx, cur_box[3] + dy)
            if _is_clear(cand_box):
                best_xy = (orig_x + dx, orig_y + dy, cand_box)
                break
        if best_xy is not None:
            nx, ny, nbox = best_xy
            t_el.set("x", str(int(round(nx)) if abs(nx - round(nx)) < 1e-6 else round(nx, 2)))
            t_el.set("y", str(int(round(ny)) if abs(ny - round(ny)) < 1e-6 else round(ny, 2)))
            placed_boxes.append((eid, nbox))
            moved_labels.append({"id": eid, "old_x": orig_x, "old_y": orig_y, "new_x": nx, "new_y": ny})
        else:
            # Clamp inside bounds at minimum
            clamped_x = max(bounds[0] + margin - tx, min(bounds[2] - margin - w - tx, orig_x))
            clamped_y = max(bounds[1] + margin + h - ty, min(bounds[3] - margin - ty, orig_y))
            t_el.set("x", str(round(clamped_x, 2)))
            t_el.set("y", str(round(clamped_y, 2)))
            nbox = _element_bbox(t_el, tx, ty, default_font_size=fs_eff) or cur_box
            placed_boxes.append((eid, nbox))
            moved_labels.append({"id": eid, "old_x": orig_x, "old_y": orig_y, "new_x": clamped_x, "new_y": clamped_y, "clamped": True})

    out_sci = _extract_sci_tokens(root)
    dst_svg.parent.mkdir(parents=True, exist_ok=True)
    xml_out = etree.tostring(root, encoding="utf-8", pretty_print=False).decode("utf-8")
    dst_svg.write_text(xml_out + "\n", encoding="utf-8", newline="\n")

    return {
        "source": src_svg.name,
        "output": dst_svg.name,
        "style_blocks_removed": style_blocks_removed,
        "markers_updated": markers_updated,
        "terms_replaced": terms_replaced,
        "moved_labels": moved_labels,
        "color_remapping": color_remaps,
        "scientific_tokens_preserved": orig_sci == out_sci,
        "orig_sci_tokens": orig_sci,
        "out_sci_tokens": out_sci,
    }


def audit_svg_file(
    svg_path: Path,
    palette: dict[str, str],
    term_map: dict[str, str],
    expected_font_size: float | None = None,
) -> dict[str, Any]:
    """Programmatic geometry, overlap, color, font, and term-replacement consistency audit."""
    root = etree.fromstring(svg_path.read_bytes())
    style_blocks = len(root.findall(f".//{{{SVG_NS}}}style"))
    fill_eq_stroke = []
    out_of_bounds = []
    remaining_terms = []
    text_boxes: list[tuple[str, tuple[float, float, float, float]]] = []
    obstacle_boxes: list[tuple[str, tuple[float, float, float, float]]] = []
    outline_box = None

    vb_raw = root.get("viewBox")
    if vb_raw:
        vb_nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", vb_raw)]
        canvas_box = (vb_nums[0], vb_nums[1], vb_nums[0] + vb_nums[2], vb_nums[1] + vb_nums[3]) if len(vb_nums) == 4 else (0.0, 0.0, 720.0, 215.0)
    else:
        canvas_box = (0.0, 0.0, _parse_num(root.get("width"), 720.0), _parse_num(root.get("height"), 215.0))

    fs_vals = set()
    for el, tx, ty, eff_op, in_defs in _iter_visible_with_transform(root):
        if in_defs:
            continue
        loc = _local(el)
        eid = el.get("id") or loc
        if loc == "text":
            txt = "".join(el.itertext()).strip()
            for src_term in term_map:
                if re.search(rf"(?<![A-Za-z0-9_]){re.escape(src_term)}(?![A-Za-z0-9_])", txt):
                    remaining_terms.append({"id": eid, "term": src_term, "text": txt})
            fs_v = _parse_num(_get_prop(el, "font-size"), 0.0)
            if fs_v:
                fs_vals.add(fs_v)
            bb = _element_bbox(el, tx, ty, default_font_size=expected_font_size or 14.0)
            if bb is not None:
                text_boxes.append((eid, bb))
        elif loc in ("rect", "path", "circle", "ellipse", "use"):
            f_h = scs.normalize_hex(_get_prop(el, "fill"), eff_op)
            s_h = scs.normalize_hex(_get_prop(el, "stroke"), eff_op)
            if f_h and s_h and f_h == s_h:
                fill_eq_stroke.append(eid)
            bb = _element_bbox(el, tx, ty)
            if bb is not None:
                if eid.lower() == "outline":
                    outline_box = bb
                elif loc == "use" or (bb[2] - bb[0]) < (canvas_box[2] - canvas_box[0]) * 0.8:
                    obstacle_boxes.append((eid, bb))

    bounds = outline_box or canvas_box
    collisions = []
    for i, (tid, tbox) in enumerate(text_boxes):
        if tbox[0] < bounds[0] - 1.0 or tbox[2] > bounds[2] + 1.0 or tbox[1] < bounds[1] - 1.0 or tbox[3] > bounds[3] + 1.0:
            out_of_bounds.append({"id": tid, "box": [round(x, 1) for x in tbox]})
        for oid, obox in obstacle_boxes:
            if _boxes_overlap(tbox, obox, pad=0.5):
                collisions.append({"text": tid, "obstacle": oid})
        for j in range(i + 1, len(text_boxes)):
            tid2, tbox2 = text_boxes[j]
            if _boxes_overlap(tbox, tbox2, pad=0.5):
                collisions.append({"text": tid, "other_text": tid2})

    fs_ok = (expected_font_size is None) or (fs_vals == {float(expected_font_size)})
    passed = (
        style_blocks == 0
        and len(fill_eq_stroke) == 0
        and len(out_of_bounds) == 0
        and len(collisions) == 0
        and len(remaining_terms) == 0
        and fs_ok
    )
    return {
        "file": svg_path.name,
        "passed": passed,
        "remaining_style_blocks": style_blocks,
        "fill_eq_stroke": fill_eq_stroke,
        "out_of_bounds": out_of_bounds,
        "collisions": collisions,
        "remaining_terms": remaining_terms,
        "font_sizes": sorted(fs_vals),
    }
