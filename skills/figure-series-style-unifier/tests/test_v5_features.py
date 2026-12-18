#!/usr/bin/env python3
"""Targeted v5.0.0 unit tests for figure-series-style-unifier:
1. In-place SVG & raster asset replacement preserving exact layer z-order, local transforms,
   clip-path/opacity, and collision-free #id / url(#...) reference integrity.
2. Pre-write PNG/SVG integrity validation order (corrupt/truncated inputs never overwrite valid targets).
3. Explicit untouched-region pixel invariance (outside_changed_pixels) for raster figures
   with boxes / protected_boxes (advisory metric, never blocking completed delivery).
"""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

SKILL_DIR = Path(__file__).resolve().parent.parent
ENGINE = SKILL_DIR / "scripts" / "series_style_engine.py"
sys.path.insert(0, str(SKILL_DIR / "scripts"))
import series_style_engine as m


def _make_png(path: Path, size: tuple[int, int] = (120, 80), bg: tuple[int, int, int] = (255, 255, 255), rects: list[tuple[tuple[int, int, int, int], tuple[int, int, int]]] | None = None) -> None:
    try:
        from PIL import Image, ImageDraw
    except ImportError as exc:
        raise RuntimeError("Missing rendering dependency: " + str(exc.name)) from exc
    im = Image.new("RGB", size, bg)
    dr = ImageDraw.Draw(im)
    for box, color in (rects or []):
        dr.rectangle(box, fill=color)
    im.save(path, format="PNG")


class TestSeriesV5Features(unittest.TestCase):
    def test_inplace_svg_replacement_preserves_zorder_transforms_and_collision_free_refs(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Icon uses internal linearGradient id="grad" & clipPath id="clip" referenced via url(#...)
            (root / "icon_grad.svg").write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40">'
                '<defs>'
                '<linearGradient id="grad"><stop offset="0%" stop-color="#2F5D8A"/><stop offset="100%" stop-color="#3F8F73"/></linearGradient>'
                '<clipPath id="clip"><rect x="2" y="2" width="36" height="36"/></clipPath>'
                '</defs>'
                '<rect x="4" y="4" width="32" height="32" fill="url(#grad)" clip-path="url(\'#clip\')"/>'
                '</svg>',
                encoding="utf-8",
            )
            # Host SVG already defines id="asset1_grad" (forces collision-free prefix!) and sandwiches slot_mid at index 1
            host_svg = (
                '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="200" viewBox="0 0 300 200">'
                '<defs>'
                '<clipPath id="host_clip"><rect x="0" y="0" width="300" height="200"/></clipPath>'
                '<linearGradient id="asset1_grad"><stop offset="0%" stop-color="#cccccc"/></linearGradient>'
                '</defs>'
                '<g id="layer_main">'
                '  <rect id="bg_layer" x="0" y="0" width="300" height="200" fill="url(#asset1_grad)"/>'
                '  <rect id="slot_mid" x="50" y="40" width="60" height="60" fill="#ff0000" '
                '        transform="translate(15,25) scale(1.2)" clip-path="url(#host_clip)" opacity="0.85"/>'
                '  <rect id="fg_overlay" x="150" y="40" width="40" height="40" fill="#2F5D8A"/>'
                '</g>'
                '</svg>'
            )
            out_svg, fact = m.replace_asset(host_svg, "slot_mid", "icon_grad.svg", root)
            self.assertEqual(fact["child_index"], 1)
            self.assertEqual(fact["preserved_attrs"]["transform"], "translate(15,25) scale(1.2)")
            self.assertEqual(fact["preserved_attrs"]["clip-path"], "url(#host_clip)")
            self.assertEqual(fact["preserved_attrs"]["opacity"], "0.85")

            doc = ET.fromstring(out_svg)
            layer = next(el for el in doc.iter() if el.get("id") == "layer_main")
            child_ids = [ch.get("id") for ch in list(layer)]
            # Exact child index preserved: bg_layer (0) -> slot_mid (1) -> fg_overlay (2)
            self.assertEqual(child_ids, ["bg_layer", "slot_mid", "fg_overlay"])
            replaced = list(layer)[1]
            self.assertEqual(replaced.get("transform"), "translate(15,25) scale(1.2)")
            self.assertEqual(replaced.get("clip-path"), "url(#host_clip)")
            self.assertEqual(replaced.get("opacity"), "0.85")
            # Zero duplicate IDs AND zero unresolved internal url(#...) refs
            info = m._verify_svg_id_integrity(doc, check_refs=True)
            self.assertEqual(info["unresolved_refs"], [])
            # Original asset1_grad preserved without collision
            self.assertIn("asset1_grad", {el.get("id") for el in doc.iter() if el.get("id")})

    def test_inplace_group_text_zorder_and_raster_asset_binding(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "tube.svg").write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 40">'
                '<rect x="4" y="4" width="12" height="32" fill="#2F5D8A"/></svg>',
                encoding="utf-8",
            )
            _make_png(root / "badge.png", size=(32, 32), bg=(255, 255, 255), rects=[((4, 4, 27, 27), (47, 93, 138))])
            host_svg = (
                '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="200" viewBox="0 0 300 200">'
                '<g id="grp_tube" transform="translate(10,20)">'
                '  <title>Tube Slot</title>'
                '  <text id="top_lbl" x="20" y="10">Top</text>'
                '  <rect x="10" y="20" width="20" height="40" fill="#aaa"/>'
                '  <text id="bot_lbl" x="20" y="75">Bottom</text>'
                '</g>'
                '<g id="raster_parent">'
                '  <rect id="r_before" x="0" y="0" width="10" height="10" fill="#eee"/>'
                '  <rect id="r_slot" x="120" y="20" width="40" height="40" fill="#ddd" transform="rotate(5)" opacity="0.9"/>'
                '  <rect id="r_after" x="200" y="0" width="10" height="10" fill="#eee"/>'
                '</g>'
                '</svg>'
            )
            out_svg, facts = m.bind(
                host_svg,
                [
                    {"target_id": "grp_tube", "asset": "tube.svg", "allow_group_replace": True},
                    {"target_id": "r_slot", "asset": "badge.png"},
                ],
                root,
            )
            doc = ET.fromstring(out_svg)
            grp = next(el for el in doc.iter() if el.get("id") == "grp_tube")
            tags = [ch.tag.split("}")[-1] for ch in list(grp)]
            # <use> inserted at exact index 2 between top_lbl and bot_lbl!
            self.assertEqual(tags, ["title", "text", "use", "text"])
            self.assertEqual(grp.get("transform"), "translate(10,20)")

            rp = next(el for el in doc.iter() if el.get("id") == "raster_parent")
            self.assertEqual([ch.get("id") for ch in list(rp)], ["r_before", "r_slot", "r_after"])
            r_wrap = list(rp)[1]
            self.assertEqual(r_wrap.get("transform"), "rotate(5)")
            self.assertEqual(r_wrap.get("opacity"), "0.9")
            self.assertTrue(any(ch.tag.split("}")[-1] == "image" and "data:image/png;base64," in (ch.get("href") or "") for ch in r_wrap))
            self.assertEqual(facts[1]["asset_kind"], "raster")
            self.assertEqual(facts[1]["raster_size"], [32, 32])

    def test_prewrite_integrity_blocks_corrupt_png_and_svg_without_overwriting_valid_target(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()

            # Create valid pre-existing target PNG and corrupt candidate PNG
            valid_target = out / "series_c.png"
            _make_png(valid_target, size=(80, 60), bg=(250, 250, 250), rects=[((10, 10, 40, 40), (47, 93, 138))])
            orig_bytes = valid_target.read_bytes()

            corrupt_png = work / "corrupt.png"
            corrupt_png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"truncated-garbage")

            with self.assertRaises(ValueError):
                m.validate_raster_integrity(corrupt_png)

            # Corrupt PNG in SVG raster asset binding rejected before mutation
            host_svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect id="slot" x="0" y="0" width="50" height="50"/></svg>'
            with self.assertRaises(ValueError):
                m.replace_asset(host_svg, "slot", "corrupt.png", work)

            # Corrupt PNG in Path C backfill MUST NOT overwrite existing valid output/series_c.png!
            (inp / "case.json").write_text(json.dumps({"case_id": "G01_PREWRITE"}), encoding="utf-8")
            spec = {
                "case_id": "G01_PREWRITE",
                "style_tokens": {"font_family": "DejaVu Sans"},
                "target_svgs": [],
                "external_figures": [{"id": "series_c", "generated_image": str(corrupt_png)}],
                "delivered_figures": [],
            }
            sp = work / "spec.json"
            sp.write_text(json.dumps(spec), encoding="utf-8")
            r = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"],
                capture_output=True, text=True,
            )
            self.assertNotEqual(r.returncode, 0)
            # Valid target file remained 100% intact!
            self.assertEqual(valid_target.read_bytes(), orig_bytes)

            # Corrupt SVG validation catches broken XML & duplicate IDs
            with self.assertRaises(Exception):
                m.validate_svg_integrity("<svg><unclosed></svg>")
            with self.assertRaises(ValueError):
                m.validate_svg_integrity('<svg xmlns="http://www.w3.org/2000/svg"><rect id="dup"/><rect id="dup"/></svg>')

    def test_raster_untouched_region_pixel_invariance_advisory_not_blocking(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()

            # Source raster: white bg with blue block in [20..60] and green protected block in [70..110]
            src_png = inp / "panel_a.png"
            _make_png(
                src_png, size=(120, 80), bg=(255, 255, 255),
                rects=[((20, 20, 59, 59), (47, 93, 138)), ((70, 20, 109, 59), (63, 143, 115))],
            )

            # Case 1: Clean edit ONLY inside edit box [20, 20, 60, 60]
            clean_png = work / "panel_clean.png"
            _make_png(
                clean_png, size=(120, 80), bg=(255, 255, 255),
                rects=[((20, 20, 59, 59), (217, 130, 43)), ((70, 20, 109, 59), (63, 143, 115))],
            )
            inv_clean = m.check_raster_pixel_invariance(
                src_png, clean_png, edit_boxes=[[20, 20, 60, 60]], protected_boxes=[[70, 20, 110, 60]]
            )
            self.assertEqual(inv_clean["outside_changed_pixels"], 0)
            self.assertEqual(inv_clean["protected_changed_pixels"], 0)
            self.assertTrue(inv_clean["invariant"])

            # Case 2: Drift outside edit box (10px strip at x=0..9, y=0) -> reported in audit, advisory ONLY (status still completed!)
            drift_png = work / "panel_drift.png"
            _make_png(
                drift_png, size=(120, 80), bg=(255, 255, 255),
                rects=[
                    ((20, 20, 59, 59), (217, 130, 43)),
                    ((70, 20, 109, 59), (63, 143, 115)),
                    ((0, 0, 9, 0), (200, 10, 10)),
                ],
            )
            (inp / "case.json").write_text(json.dumps({"case_id": "G01_INVARIANCE"}), encoding="utf-8")
            spec = {
                "case_id": "G01_INVARIANCE",
                "style_tokens": {"font_family": "DejaVu Sans", "palette": {"primary": "#2F5D8A"}},
                "target_svgs": [],
                "external_figures": [
                    {
                        "id": "panel_a",
                        "generated_image": str(drift_png),
                        "source_image": "panel_a.png",
                        "boxes": [[20, 20, 60, 60]],
                        "protected_boxes": [[70, 20, 110, 60]],
                    }
                ],
                "delivered_figures": [],
            }
            sp = work / "spec.json"
            sp.write_text(json.dumps(spec), encoding="utf-8")
            r = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"],
                capture_output=True, text=True,
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            val = json.loads((out / "validation.json").read_text(encoding="utf-8"))
            cfg = json.loads((out / "style_config.json").read_text(encoding="utf-8"))
            # Advisory ONLY: delivery remains completed & passed=True!
            self.assertEqual(res["status"], "completed")
            self.assertTrue(val["passed"])
            inv_audit = cfg["consistency_audit"]["raster_pixel_invariance"]
            self.assertEqual(inv_audit["checked_panels"], 1)
            self.assertEqual(inv_audit["total_outside_changed_pixels"], 10)
            self.assertEqual(inv_audit["panels"]["panel_a.png"]["outside_changed_pixels"], 10)
            self.assertEqual(inv_audit["panels"]["panel_a.png"]["protected_changed_pixels"], 0)
            self.assertFalse(inv_audit["all_invariant"])
            self.assertTrue(any("raster_outside_region_changed" in w for w in val["warnings"]))


if __name__ == "__main__":
    unittest.main()
