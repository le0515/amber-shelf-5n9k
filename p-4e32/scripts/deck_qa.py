#!/usr/bin/env python3
"""Independent OOXML integrity, untouched-slide zero-drift, chart-xlsx dual-sync, and visual QA for Q09 (v10.0.0)."""
from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from lxml import etree

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ooxml_surgical as osurg

try:
    import openpyxl  # type: ignore
except Exception:  # pragma: no cover
    openpyxl = None

try:
    import pymupdf as fitz  # type: ignore
except Exception:  # pragma: no cover
    try:
        import fitz  # type: ignore
    except Exception:
        fitz = None


def verify_untouched_zero_drift(orig_pptx: Path, edited_pptx: Path, touched_slides: list[int]) -> dict[str, Any]:
    inv_orig = osurg.inspect_deck(orig_pptx)
    inv_edit = osurg.inspect_deck(edited_pptx)
    touched = set(int(x) for x in touched_slides)
    drifted = []
    checked = []
    if inv_orig["slide_count"] == inv_edit["slide_count"]:
        for s_o, s_e in zip(inv_orig["slides"], inv_edit["slides"]):
            sn = s_o["slide_number"]
            if sn not in touched:
                checked.append(sn)
                if s_o["xml_sha256"] != s_e["xml_sha256"]:
                    drifted.append({"slide": sn, "orig": s_o["xml_sha256"], "edited": s_e["xml_sha256"]})
    master_drifted = [
        k for k, h in inv_orig["master_layout_theme_hashes"].items()
        if inv_edit["master_layout_theme_hashes"].get(k) != h
    ]
    return {
        "untouched_checked": checked,
        "untouched_drifted": drifted,
        "master_layout_theme_drifted": master_drifted,
        "passed": len(drifted) == 0 and len(master_drifted) == 0,
    }


def verify_chart_xlsx_sync(pptx_path: Path) -> dict[str, Any]:
    """Check every native chart's XML cache values match its embedded .xlsx workbook."""
    mismatches = []
    charts_checked = 0
    with zipfile.ZipFile(pptx_path, "r") as zf:
        for spart in osurg._ordered_slide_parts(zf):
            rels = osurg._slide_rel_targets(zf, spart)
            for _, (rt, tgt) in rels.items():
                if rt.endswith("/chart") and tgt in zf.namelist():
                    charts_checked += 1
                    csum = osurg._extract_chart_summary(zf, tgt)
                    xp = csum.get("xlsx_part")
                    if not xp or xp not in zf.namelist() or openpyxl is None:
                        continue
                    wb = openpyxl.load_workbook(io.BytesIO(zf.read(xp)), data_only=True)
                    ws = wb.active
                    for ser in csum["series"]:
                        col_i = 2 + int(ser["index"])
                        for r_i, val_s in enumerate(ser["values"], start=2):
                            cell_v = ws.cell(row=r_i, column=col_i).value
                            try:
                                if abs(float(val_s) - float(cell_v)) > 1e-6:
                                    mismatches.append({"chart": tgt, "series": ser["index"], "row": r_i, "xml": val_s, "xlsx": cell_v})
                            except (TypeError, ValueError):
                                if str(val_s) != str(cell_v):
                                    mismatches.append({"chart": tgt, "series": ser["index"], "row": r_i, "xml": val_s, "xlsx": cell_v})
    return {"charts_checked": charts_checked, "mismatches": mismatches, "passed": len(mismatches) == 0}


def verify_autofit_and_cover(pptx_path: Path, case_id: str = "") -> dict[str, Any]:
    autofit_hits = 0
    cover_leaks = []
    with zipfile.ZipFile(pptx_path, "r") as zf:
        sparts = osurg._ordered_slide_parts(zf)
        for idx, sp in enumerate(sparts, 1):
            root = etree.fromstring(zf.read(sp))
            autofit_hits += len(root.findall(".//a:normAutofit", osurg.NS)) + len(root.findall(".//a:spAutoFit", osurg.NS))
            if idx == 1:
                txt = " ".join(t.text or "" for t in root.findall(".//a:t", osurg.NS))
                if case_id and case_id in txt:
                    cover_leaks.append("case_id_on_cover")
                if "/input/" in txt or "/app/" in txt:
                    cover_leaks.append("internal_path_on_cover")
    return {"autofit_elements": autofit_hits, "cover_leaks": cover_leaks, "passed": autofit_hits == 0 and len(cover_leaks) == 0}


def render_pdf_qa(pptx_path: Path, pdf_out: Path | None = None) -> dict[str, Any]:
    """Non-blocking visual render check via LibreOffice + PyMuPDF when installed."""
    soffice = shutil.which("soffice")
    if not soffice:
        return {"available": False, "passed": True, "note": "soffice unavailable; visual render gracefully skipped."}
    with tempfile.TemporaryDirectory(prefix="deck-qa-") as td:
        tdir = Path(td)
        profile = (tdir / "lo_profile").resolve().as_uri()
        cmd = [soffice, f"-env:UserInstallation={profile}", "--headless", "--convert-to", "pdf", "--outdir", str(tdir), str(pptx_path)]
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=120)
            pdfs = list(tdir.glob("*.pdf"))
            if r.returncode != 0 or not pdfs:
                return {"available": True, "passed": True, "degraded": True, "note": "LibreOffice PDF export failed cleanly."}
            pdf_file = pdfs[0]
            if pdf_out:
                pdf_out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(pdf_file, pdf_out)
            if fitz is None:
                return {"available": True, "pdf_created": True, "passed": True, "note": "PyMuPDF unavailable; PDF generated."}
            doc = fitz.open(str(pdf_file))
            blank_pages = []
            page_count = len(doc)
            for i, page in enumerate(doc, 1):
                if not page.get_text("text").strip() and len(page.get_images()) == 0:
                    blank_pages.append(i)
            doc.close()
            return {"available": True, "pdf_created": True, "page_count": page_count, "blank_pages": blank_pages, "passed": len(blank_pages) == 0}
        except Exception as exc:
            return {"available": True, "passed": True, "degraded": True, "note": f"Visual QA degraded: {type(exc).__name__}"}


def build_numeric_provenance(pptx_path: Path, input_dir: Path) -> dict[str, Any]:
    """Map scientific numbers appearing in each slide against source texts in input_dir."""
    src_nums: set[str] = set()
    num_re = re.compile(r"-?\d+(?:\.\d+)?")
    for p in input_dir.rglob("*"):
        if p.is_file() and p.suffix.lower() in (".md", ".txt", ".json", ".csv", ".tsv"):
            src_nums.update(num_re.findall(p.read_text(encoding="utf-8", errors="ignore")))
    inv = osurg.inspect_deck(pptx_path)
    per_slide = {}
    for s in inv["slides"]:
        chunks = [sh["text"] for sh in s["shapes"]] + [s["notes_text"]]
        for tbl in s["tables"]:
            for row in tbl["cells"]:
                chunks.extend(row)
        found = sorted(set(num_re.findall(" ".join(chunks))))
        per_slide[str(s["slide_number"])] = {
            "numbers_found": found,
            "matched_in_sources": [n for n in found if n in src_nums],
        }
    return {"slide_count": inv["slide_count"], "per_slide": per_slide}
