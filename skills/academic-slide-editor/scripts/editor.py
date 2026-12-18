"""Local changes on a fixed input deck. Lookup, mutation and readback are separate."""

import sys

sys.dont_write_bytecode = True
import hashlib, io, re
import native_deck as nd
from evidence import source, format_speaker_notes


def seed(spec, decks, order):
    files = [d["source_rel"] for d in decks]
    name = order.get("starting_deck_rel") or spec.get("starting_deck_rel")
    if not name:
        choices = [f for f in files if re.search("original|source|draft|初稿|原稿|旧稿|待改", f, re.I)]
        if len(choices) == 1:
            name = choices[0]
    if (
        not name
        and len(files) == 1
        and order.get("mode") != "from_template"
        and not re.search("template|模板|母版", files[0], re.I)
    ):
        name = files[0]
    if name and order.get("mode") != "from_template":
        n = next((d["slide_count"] for d in decks if d["source_rel"] == name), None)
        spec.update(
            mode="edit_existing",
            starting_deck_rel=name,
            template_rel="",
            slide_count_target=order.get("slide_count_target", n),
            slides=[],
        )


def prepare(spec, root):
    if spec.get("mode") != "edit_existing":
        if spec.get("starting_deck_rel"):
            raise ValueError("Select edit_existing for a starting deck")
        return
    try:
        from pptx import Presentation
    except ImportError as exc:
        raise RuntimeError(
            "Install python-pptx and Pillow for native presentation files. Missing module: "
            + str(exc.name)
        ) from exc
    deck = Presentation(str(source(root, spec["starting_deck_rel"])))
    seen = set()
    n = len(deck.slides)
    for item in spec["slides"]:
        k = item.get("slide_number")
        if type(k) != int or k in seen or k < 1:
            raise ValueError(f"Invalid or repeated slide_number {k}")
        seen.add(k)
        if item.get("action") == "append":
            n += 1
            if k != n:
                raise ValueError(f"Append explicitly at page {n}")
            if item.get("patches"):
                raise ValueError("Cannot patch a new page")
            continue
        if k > len(deck.slides):
            raise ValueError(f"p{k}: outside original deck. To append use action=append")
        if item.get("action", "edit") != "edit":
            raise ValueError(f"p{k}: unsupported action")
        if not str(item.get("edit_reason", "")).strip():
            item["edit_reason"] = "Targeted academic slide revision"
        if item.get("keep_notes") and item.get("speaker_notes"):
            raise ValueError(f"p{k}: specify either keep_notes or speaker_notes")
        if any(item.get(key) for key in ("table", "transfer", "pdf_crop")):
            raise ValueError(f"p{k}: use patches for existing objects")
        item.setdefault("narrative_role", "localized_revision")
        if not item.get("speaker_notes"):
            item["keep_notes"] = True
        if item.get("image_rel"):
            item.setdefault("patches", []).append(
                {
                    "operation": "replace_image",
                    "shape_id": item.pop("image_shape_id", None),
                    "image_rel": item.pop("image_rel"),
                }
            )
        for task in item.get("patches", []):
            if "cell" in task:
                task.setdefault("operation", "replace_cell")
            if type(task.get("shape_id")) != int:
                raise ValueError(f"p{k}: give an integer shape_id")
            op_name = task.get("operation", "replace_text")
            if op_name in ("replace_text", "replace_cell", "replace_paragraphs"):
                if not isinstance(task.get("new"), str):
                    raise ValueError(f"p{k}: new must be text")
            elif op_name in ("update_chart_point", "edit_chart_point"):
                if not task.get("series") or not task.get("category") or "new" not in task:
                    raise ValueError(f"p{k}: update_chart_point requires series, category, and new value")
            elif op_name in ("nudge_chart_label", "reposition_label"):
                if not task.get("series") or not task.get("category"):
                    raise ValueError(f"p{k}: nudge_chart_label requires series and category")
            elif op_name != "replace_image":
                raise ValueError(f"p{k}: unknown operation {op_name}")
    if not spec.get("slide_count_target"):
        spec["slide_count_target"] = n
    elif spec["slide_count_target"] != n:
        raise ValueError(f"Final slide count must be {n}")


def replace_image(sl, sh, task, root):
    try:
        from PIL import Image
        from pptx.oxml.ns import qn
    except ImportError as exc:
        raise RuntimeError(
            "Install python-pptx and Pillow for native presentation files. Missing module: "
            + str(exc.name)
        ) from exc
    if not nd.is_picture(sh) or sh.rotation:
        raise ValueError("Select an unrotated picture")
    if sh._element.xpath(".//a:blip/a:extLst") or sh._element.xpath(".//a:blip/@r:link"):
        raise ValueError("Review linked pictures or SVG fallback pairs separately")
    if any(getattr(sh, "crop_" + side) for side in ("left", "right", "top", "bottom")) and not task.get(
        "reset_crop"
    ):
        raise ValueError("Explicit reset_crop required for a cropped picture")
    blob = source(root, task["image_rel"]).read_bytes()
    with Image.open(io.BytesIO(blob)) as im:
        iw, ih = im.size
        im.verify()
    x, y, w, h = nd.bounds(sh)
    scale = min(w / iw, h / ih)
    dw, dh = round(iw * scale), round(ih * scale)
    if min(dw, dh) < 1:
        raise ValueError("Empty picture frame")
    _, rid = sl.part.get_or_add_image_part(io.BytesIO(blob))
    sh._element.xpath(".//a:blip")[0].set(qn("r:embed"), rid)
    sh.crop_left = sh.crop_top = sh.crop_right = sh.crop_bottom = 0
    sh.left, sh.top, sh.width, sh.height = x + (w - dw) // 2, y + (h - dh) // 2, dw, dh
    if hashlib.sha256(sh.image.blob).digest() != hashlib.sha256(blob).digest():
        raise ValueError("Picture replacement failed")


def fingerprint(sh):
    data = nd.describe(sh)
    from xml.etree.ElementTree import canonicalize

    data["xml_sha256"] = hashlib.sha256(canonicalize(sh._element.xml).encode()).hexdigest()
    return data


def frame(sl):
    return {s.shape_id: fingerprint(s) for s in nd.leaves(sl.shapes)}


def get_notes(sl):
    return (
        sl.notes_slide.notes_text_frame.text
        if sl.has_notes_slide and sl.notes_slide.notes_text_frame
        else ""
    )


def _copy_para_style(src_para, dst_para):
    """Clone basic paragraph level and run typography from an existing template paragraph."""
    dst_para.level = src_para.level
    if src_para.alignment is not None:
        dst_para.alignment = src_para.alignment
    src_run = src_para.runs[0] if src_para.runs else None
    dst_run = dst_para.runs[0] if dst_para.runs else dst_para.add_run()
    if src_run is not None:
        if src_run.font.name:
            dst_run.font.name = src_run.font.name
        if src_run.font.size is not None:
            dst_run.font.size = src_run.font.size
        if src_run.font.bold is not None:
            dst_run.font.bold = src_run.font.bold
        if src_run.font.italic is not None:
            dst_run.font.italic = src_run.font.italic
        try:
            if src_run.font.color is not None and src_run.font.color.type is not None and src_run.font.color.rgb is not None:
                dst_run.font.color.rgb = src_run.font.color.rgb
        except Exception:
            pass


def _pick_title_shape(sl):
    if sl.shapes.title is not None:
        return sl.shapes.title
    cands = [s for s in nd.leaves(sl.shapes) if getattr(s, "has_text_frame", False) and not getattr(s, "has_table", False)]
    if not cands:
        return None
    cands.sort(key=lambda s: (int(getattr(s, "top", 0) or 0), -int(getattr(s, "width", 0) or 0)))
    return cands[0]


def _pick_body_shape(sl, title_shape):
    title_id = title_shape.shape_id if title_shape is not None else None
    ph_cands = []
    tb_cands = []
    for s in nd.leaves(sl.shapes):
        if s.shape_id == title_id or not getattr(s, "has_text_frame", False) or getattr(s, "has_table", False):
            continue
        area = int(getattr(s, "width", 0) or 0) * int(getattr(s, "height", 0) or 0)
        if getattr(s, "is_placeholder", False):
            try:
                pidx = s.placeholder_format.idx
            except Exception:
                pidx = 99
            if pidx not in (10, 11, 12):  # exclude date/footer/slide-num placeholders
                ph_cands.append((pidx, -area, s))
        else:
            tb_cands.append((-area, int(getattr(s, "top", 0) or 0), s))
    if ph_cands:
        ph_cands.sort(key=lambda x: (x[0], x[1]))
        return ph_cands[0][2]
    if tb_cands:
        tb_cands.sort(key=lambda x: (x[0], x[1]))
        return tb_cands[0][2]
    return None


def rewrite_paragraphs(obj, old, content, allow_expand=False):
    """Rewrite a paragraph list in place (trimming or optionally expanding while preserving style)."""
    if not obj.has_text_frame or obj.text != old:
        raise ValueError("Provide the complete current text for this shape")
    chunks = content.split("\n")
    paras = list(obj.text_frame.paragraphs)
    if (not allow_expand and len(chunks) > len(paras)) or any(not c.strip() for c in chunks):
        raise ValueError("Use one non-empty line per retained paragraph")
    for p, line in zip(paras, chunks):
        if p.text == line:
            continue
        if not p.text:
            p.text = line
        else:
            nd.edit_paragraph(p, p.text, line)
    if len(chunks) > len(paras):
        tmpl = paras[-1] if paras else obj.text_frame.paragraphs[0]
        for line in chunks[len(paras):]:
            np = obj.text_frame.add_paragraph()
            np.text = line
            _copy_para_style(tmpl, np)
    for para in paras[len(chunks) :]:
        para._p.getparent().remove(para._p)
    if obj.text != content:
        raise ValueError("Review the target paragraph breaks")


def update(sl, item, root):
    before = frame(sl)
    prior = get_notes(sl)
    original_hash = nd.snapshot(sl)
    title = _pick_title_shape(sl)
    old_title = title.text if title is not None else ""
    targets = set()
    changes = []

    def record(sh, op, old, new):
        if old == new:
            raise ValueError("No effective change in " + op)
        targets.add(sh.shape_id)
        changes.append(
            dict(shape_id=sh.shape_id, shape_name=sh.name, operation=op, before=old, after=new)
        )

    if item.get("title"):
        if title is None:
            raise ValueError("No title text shape found on slide. Use shape_id in patches")
        if item["title"] != old_title:
            if not old_title:
                title.text = item["title"]
            else:
                nd.edit_runs(title, old_title, item["title"])
            record(title, "title", old_title, title.text)
    if item.get("bullets"):
        if "body_shape_id" in item:
            obj = nd.shape_by_id(sl, item["body_shape_id"])
        elif "body_idx" in item:
            obj = nd.slot(sl, item["body_idx"])
        else:
            obj = _pick_body_shape(sl, title)
            if obj is None:
                raise ValueError("No body text shape found on slide. Specify body_idx or patches")
        if not obj.has_text_frame:
            raise ValueError("Body is not text")
        clean_bullets = [str(b).strip() for b in item["bullets"] if str(b).strip()]
        if not clean_bullets:
            raise ValueError("bullets[] must contain at least one non-empty line")
        old = obj.text
        new_joined = "\n".join(clean_bullets)
        if old != new_joined:
            paras = list(obj.text_frame.paragraphs)
            if len(paras) == len(clean_bullets):
                for para, new in zip(paras, clean_bullets):
                    if para.text != new:
                        if not para.text:
                            para.text = new
                        else:
                            nd.edit_paragraph(para, para.text, new)
            else:
                rewrite_paragraphs(obj, old, new_joined, allow_expand=True)
            record(obj, "body", old, obj.text)
    for task in item.get("patches", []):
        sh = nd.shape_by_id(sl, task["shape_id"])
        op = task.get("operation", "replace_text")
        if item.get("title") and title is not None and sh.shape_id == title.shape_id:
            raise ValueError("Choose one way to revise the title")
        if task.get("expected_name") and sh.name != task["expected_name"]:
            raise ValueError("shape_id/name mismatch")
        if op == "replace_image":
            old = fingerprint(sh)
            replace_image(sl, sh, task, root)
            record(sh, op, old, fingerprint(sh))
            changes[-1]["image_rel"] = task["image_rel"]
        elif op == "replace_paragraphs":
            rewrite_paragraphs(sh, task["old"], task["new"])
            record(sh, op, task["old"], sh.text)
        elif op in ("update_chart_point", "edit_chart_point"):
            res = nd.patch_chart_point(sh, task)
            record(sh, "update_chart_point", res["before_value"], res["after_value"])
            changes[-1].update(
                series=res["series"],
                category=res["category"],
                point_index=res["point_index"],
                sheet=res["sheet"],
                cell=res["cell"],
                before_value=res["before_value"],
                after_value=res["after_value"],
                before_chart=res["before_chart"],
                after_chart=res["after_chart"],
                format_code=res["format_code"],
                workbook_style=res["workbook_style"],
                workbook_sha256=res["workbook_sha256"],
                axis_warnings=res["axis_warnings"],
            )
        elif op in ("nudge_chart_label", "reposition_label"):
            before_xml = fingerprint(sh).get("chart_xml", "")
            res = nd.nudge_chart_label(sh, task)
            after_xml = fingerprint(sh).get("chart_xml", "")
            record(sh, "nudge_chart_label", before_xml, after_xml)
            changes[-1].update(
                series=res["series"],
                category=res["category"],
                point_index=res["point_index"],
                position=res["position"],
                dx=res["dx"],
                dy=res["dy"],
                workbook_sha256=res["workbook_sha256"],
                workbook_unchanged=res["workbook_unchanged"],
            )
        else:
            obj = sh
            if op == "replace_cell":
                r, c = task["cell"]
                if not sh.has_table or any(type(v) != int or v < 0 for v in (r, c)):
                    raise ValueError("Expected a table and zero-based [row,column]")
                obj = sh.table.cell(r, c)
                if obj.is_spanned:
                    raise ValueError("Select merge origin")
            elif not sh.has_text_frame:
                raise ValueError("Select a text shape")
            old = obj.text
            nd.edit_runs(obj, task["old"], task["new"])
            record(sh, op, old, obj.text)
            if op == "replace_cell":
                changes[-1]["cell"] = task["cell"]
            if task.get("source"):
                changes[-1]["record_source"] = task["source"]
    if item.get("chart"):
        ch_cfg = item["chart"]
        sh = nd.shape_by_id(sl, ch_cfg["shape_id"])
        if not sh.has_chart or len(sh.chart.plots) != 1:
            raise ValueError("Select one simple category chart")
        if not ch_cfg.get("source_rel") and isinstance(ch_cfg.get("series"), str) and "new" in ch_cfg:
            res = nd.patch_chart_point(sh, ch_cfg)
            record(sh, "update_chart_point", res["before_value"], res["after_value"])
            changes[-1].update(
                series=res["series"],
                category=res["category"],
                point_index=res["point_index"],
                sheet=res["sheet"],
                cell=res["cell"],
                before_value=res["before_value"],
                after_value=res["after_value"],
                before_chart=res["before_chart"],
                after_chart=res["after_chart"],
                format_code=res["format_code"],
                workbook_style=res["workbook_style"],
                workbook_sha256=res["workbook_sha256"],
                axis_warnings=res["axis_warnings"],
            )
        else:
            patch = nd.patch(sl, {"chart": ch_cfg}, root)[0]
            record(sh, "replace_chart_data", patch["before_chart"], patch["after_chart"])
            changes[-1]["source"] = patch["source"]
            if patch.get("axis_warnings"):
                changes[-1]["axis_warnings"] = patch["axis_warnings"]
    if item.get("speaker_notes"):
        new = format_speaker_notes(item["speaker_notes"])
        if prior != new:
            sl.notes_slide.notes_text_frame.text = new
            changes.append(dict(operation="notes", before=prior, after=new))
    if not changes:
        raise ValueError("No edit applied. Remove unchanged slides from slides[]")
    after = frame(sl)
    if set(before) != set(after) or any(before[i] != after[i] for i in before.keys() - targets):
        raise ValueError("Collateral object change")
    axis_warns = [w for c in changes for w in (c.get("axis_warnings") or [])]
    return dict(
        slide_number=item["slide_number"],
        action="localized_update",
        reason=item["edit_reason"],
        before_title=old_title,
        after_title=title.text if title is not None else "",
        before_sha256=original_hash,
        after_sha256=nd.snapshot(sl),
        operations=changes,
        untouched_shape_ids=sorted(before.keys() - targets),
        notes_preserved=get_notes(sl) == prior,
        **({"axis_warnings": axis_warns} if axis_warns else {}),
    )


def build(prs, spec, root, add_page):
    records = []
    for item in spec["slides"]:
        n = item["slide_number"]
        try:
            if item.get("action") == "append":
                rec = add_page(prs, item, n, spec, root)
                rec["action"] = "added_slide"
            else:
                rec = update(prs.slides[n - 1], item, root)
            records.append(rec)
        except Exception as e:
            raise ValueError(f"p{n}: {e}") from e
    return records


def review(doc, spec, root, records):
    if spec["mode"] != "edit_existing":
        return
    try:
        from pptx import Presentation
    except ImportError as exc:
        raise RuntimeError(
            "Install python-pptx and Pillow for native presentation files. Missing module: "
            + str(exc.name)
        ) from exc
    old = Presentation(str(source(root, spec["starting_deck_rel"])))
    for rec in records:
        if rec["action"] != "localized_update":
            continue
        n = rec["slide_number"]
        sl = doc.slides[n - 1]
        if nd.snapshot(sl) != rec["after_sha256"]:
            raise ValueError(f"p{n}: changed after save")
        before, after = frame(old.slides[n - 1]), frame(sl)
        if any(before[k] != after[k] for k in rec["untouched_shape_ids"]):
            raise ValueError(f"p{n}: unrequested change on reload")
        for change in rec["operations"]:
            if change["operation"] == "replace_chart_data":
                sh = nd.shape_by_id(sl, change["shape_id"])
                nd.verify_workbook(sh, change["source"])
                change["workbook_verified"] = True
                change["reopened_match"] = nd.read_chart(sh) == change["after"]
            elif change["operation"] == "update_chart_point":
                sh = nd.shape_by_id(sl, change["shape_id"])
                ok = nd.verify_chart_point_readback(sh, change)
                change["workbook_verified"] = ok
                change["reopened_match"] = ok and (nd.read_chart(sh) == change["after_chart"])
            elif change["operation"] == "nudge_chart_label":
                sh = nd.shape_by_id(sl, change["shape_id"])
                ok = nd.verify_label_nudge_readback(sh, change)
                change["workbook_unchanged"] = ok
                change["reopened_match"] = ok
            elif change["operation"] == "replace_image":
                sh = nd.shape_by_id(sl, change["shape_id"])
                image_record = fingerprint(sh)
                change["reopened_match"] = all(
                    image_record.get(k) == change["after"].get(k)
                    for k in ("image_sha256","crop","emu")
                ) and image_record.get("image_sha256") == hashlib.sha256(source(root,change["image_rel"]).read_bytes()).hexdigest()
            elif change["operation"] == "notes":
                change["reopened_match"] = get_notes(sl) == change["after"]
            elif change["operation"] in ("title","body"):
                change["reopened_match"] = nd.shape_by_id(sl,change["shape_id"]).text == change["after"]
        rec["patches"] = []
        for op in rec["operations"]:
            if op["operation"] not in ("replace_cell","replace_text","replace_paragraphs"):
                if op["operation"] in ("replace_chart_data","replace_image","update_chart_point","nudge_chart_label"):
                    rec["patches"].append(dict(op))
                continue
            shape = nd.shape_by_id(sl, op["shape_id"])
            obj = shape.table.cell(*op["cell"]) if "cell" in op else shape
            op["reopened_match"] = obj.text == op["after"]
            rec["patches"].append(dict(op))
        rec["reopened_verified"] = all(a.get("reopened_match") is True for a in rec["operations"])
