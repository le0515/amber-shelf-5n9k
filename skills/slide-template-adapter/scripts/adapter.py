"""Native template migration. Account for each source slide, shape, and speaker note."""

import sys

sys.dont_write_bytecode = True
from copy import deepcopy
import hashlib, io, re
from evidence import source
import native_deck as nd

REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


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
    indices = []
    for j, s in enumerate(spec["slides"], 1):
        s.setdefault("slide_number", j)
        k = s.get("source_slide", j)
        if type(k) != int or not 1 <= k <= n:
            raise ValueError(f"p{j}: bad source_slide {k}")
        if spec.get("placement") == "uniform":
            # Speaker notes must come from the source page, never a summary in the plan.
            s.pop("speaker_notes",None)
            requested=(spec.get("layout_map") or {}).get(str(j))
            if requested is not None:
                s.setdefault("layout_index",requested)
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
        if "title" in s and s["title"] != actual:
            raise ValueError("A migrated title must match the original")
        s.update(source_slide=k, title=actual)
        s.setdefault("narrative_role", "migration")
        indices.append(k)
    if sorted(indices) != list(range(1, n + 1)):
        raise ValueError("Map each input slide exactly once")
    if not spec.get("slide_count_target") or auto_migrated:
        spec["slide_count_target"] = n


def mapped_rel(src, dest, rid):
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


def rebind(element, old, new):
    memo = {}
    for node in element.iter():
        for attr, val in list(node.attrib.items()):
            if attr.startswith(REL):
                if val not in memo:
                    memo[val] = mapped_rel(old.part, new.part, val)
                node.set(attr, memo[val])


def transfer_text(old, new, source_shape, target):
    # Keep levels, math runs, links, emphasis and superscripts. Inherit destination fonts.
    copy = deepcopy(source_shape.text_frame._txBody)
    rebind(copy, old, new)
    for node in copy.xpath(".//a:rPr|.//a:defRPr|.//a:endParaRPr"):
        for el in list(node):
            if el.tag.split("}")[-1] in ("latin", "ea", "cs", "solidFill", "gradFill"):
                node.remove(el)
        if target.is_placeholder:
            if source_shape.is_placeholder or role(target) in (1, 3):
                node.attrib.pop("sz", None)
            elif node.get("sz") and not 1500 <= int(node.get("sz")) <= 2800:
                node.attrib.pop("sz", None)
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
    if target.is_placeholder and role(target) in (2, 4, 7):
        target.text_frame.word_wrap = True
        if not source_shape.is_placeholder and len(source_shape.text) < 120:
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
        for p in target.text_frame.paragraphs:
            if not p.font.size:
                p.font.size = Pt(16)


def signature(sh):
    data = nd.describe(sh)
    out = {k: data[k] for k in ("text", "cells", "image_sha256", "crop", "chart") if k in data}
    if sh.has_table:
        out["merges"] = [
            (r, c, cell.span_height, cell.span_width)
            for r, row in enumerate(sh.table.rows)
            for c, cell in enumerate(row.cells)
            if cell.is_merge_origin
        ]
    if sh.has_text_frame:
        out["links"] = [
            node.get(REL + "id") for node in sh._element.xpath(".//a:hlinkClick") if node.get(REL + "id")
        ]
        out["links"] = [sh.part.rels[r].target_ref for r in out["links"]]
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
        out["children"] = [signature(c) for c in sh.shapes]
    return out


def cloned_shape(old, new, sh, area):
    xml = deepcopy(sh._element)
    rebind(xml, old, new)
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
    if nd.is_picture(sh) or sh.shape_type == 6 or (not sh.has_chart and not sh.has_table):
        if not sh.width or not sh.height:
            raise ValueError("Use a group for zero-width or zero-height geometry")
        scale = min(w / sh.width, h / sh.height)
        a, b = round(sh.width * scale), round(sh.height * scale)
        x, y, w, h = x + (w - a) // 2, y + (h - b) // 2, a, b
    if sh.has_table:
        # Fit the grid in its column without inflating short tables to full slide height.
        natural = max(sh.height, round(len(sh.table.rows) * 0.4 * 914400))
        y += max(0, h - natural) // 2
        h = min(h, natural)
        for cells, attr, extent in [(obj.table.rows, "height", h), (obj.table.columns, "width", w)]:
            sizes = [getattr(c, attr) for c in cells]
            pos = 0
            for i, cell in enumerate(cells):
                end = round(sum(sizes[: i + 1]) * extent / sum(sizes))
                setattr(cell, attr, end - pos)
                pos = end
    obj.left, obj.top, obj.width, obj.height = x, y, w, h
    return obj


def role(ph):
    return int(ph.placeholder_format.type)


def select(doc, item, nbody):
    mi = item.get("master_index", 0)
    if type(mi) != int or not 0 <= mi < len(doc.slide_masters):
        raise ValueError("Unknown master")
    if "layout_index" not in item:
        ranked = []
        for j, layout in enumerate(doc.slide_masters[mi].slide_layouts):
            if item.get("layout_name") and layout.name != item["layout_name"]:
                continue
            count = sum(role(p) in (2, 4, 7, 18) for p in layout.placeholders)
            has_title = any(role(p) in (1, 3) for p in layout.placeholders)
            subtitle = any(role(p) == 4 for p in layout.placeholders)
            ranked.append((not has_title, abs(nbody - count), bool(nbody and subtitle), j))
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
                select(doc, item, len(body))
                li = int(item["layout_index"])
            else:
                _, li = nd.select_layout(doc, item, idx)
        except Exception:
            continue
        if (mi, li) not in seen:
            seen.add((mi, li))
            pairs.append((mi, li))
    return pairs


def _text_bands(doc, slide, edge_probe=None):
    """Reserve visible edge bands combining XML banner bounds and real PDF-probed header/footer word bounds."""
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
    if isinstance(edge_probe, dict) and edge_probe.get("available"):
        partname = str(layout.part.partname)
        probed = (edge_probe.get("layouts") or {}).get(partname)
        if isinstance(probed, dict):
            pdf_top = int(probed.get("top_emu") or 0)
            pdf_bottom = int(probed.get("bottom_emu") or height)
            cand_top = max(top, pdf_top)
            cand_bottom = min(bottom, pdf_bottom)
            if cand_bottom - cand_top >= round(height * 0.25):
                top, bottom = cand_top, cand_bottom
    return top, bottom


def fit_inherited_slots(doc, targets, band=None):
    # A template can retain its old master coordinates after its page size changes.
    # Apply one affine map per overflowing axis to slide-local content slots only.
    rects = {i: nd.bounds(p) for i, p in targets.items() if role(p) in (1, 2, 3, 4, 7, 18)}
    rects = {i: rect for i, rect in rects.items() if min(rect[2:]) > 0}
    if not rects:
        return {}
    original = {i: list(rect) for i, rect in rects.items()}
    for axis, limit in enumerate((doc.slide_width, doc.slide_height)):
        low = min(rect[axis] for rect in rects.values())
        high = max(rect[axis] + rect[axis + 2] for rect in rects.values())
        start_ok, end_ok = band if axis == 1 and band else (0, limit)
        if low >= start_ok and high <= end_ok:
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
    band = _text_bands(doc, sl, edge_probe=edge_probe)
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
    if len(free) >= len(todo):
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
        preserve = spec.get("placement") == "uniform"
        if preserve and not any(k in item for k in ("layout_index","layout_name")):
            layouts = prs.slide_masters[item.get("master_index",0)].slide_layouts
            matched = [j for j,layout in enumerate(layouts) if layout.name==old.slide_layout.name]
            if len(matched)==1:
                item["layout_index"]=matched[0]
        sl = prs.slides.add_slide(select(prs, item, len(body)))
        if preserve:
            import geometry
            plan = geometry.positions(prs,orig,sl,content)
        else:
            plan, targets, previous = arrange(prs, sl, body, title, item, edge_probe=edge_probe)
        ledger = []
        for obj in content:
            idx, area = plan[obj.shape_id]
            try:
                if preserve:
                    dest = geometry.clone(old,sl,obj,area,rebind)
                elif is_text(obj):
                    dest = targets[idx] if idx is not None else sl.shapes.add_textbox(*area)
                    transfer_text(old, sl, obj, dest)
                else:
                    dest = cloned_shape(old, sl, obj, area)
                if signature(obj) != signature(dest):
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
                        content=signature(obj),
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
                clone = deepcopy(p)
                rebind(clone, old.notes_slide, sl.notes_slide)
                dest_notes.append(clone)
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
