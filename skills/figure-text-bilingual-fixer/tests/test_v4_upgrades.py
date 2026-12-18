#!/usr/bin/env python3
"""v4.0.0 upgrade tests for figure-text-bilingual-fixer:
- Track A guard-composite zero-drift + composite_report.json (outside_changed_pixels, mae, ssim)
- 3x zoomed before/after comparison strips in audit_sheet.png
- Advisory-only outside-drift warning (NEVER false hard-error rejection)
- Track B Pillow typesetting with median-tone auto background, scientific units/exponents, rotation
- Strict output_contract custom output_image_name, label_verification.json/.md, and /app/output hygiene.
"""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import contextlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

SKILL_DIR = Path(__file__).resolve().parent.parent
ENGINE = SKILL_DIR / "scripts" / "label_fix_guard.py"
TYPESET = SKILL_DIR / "scripts" / "typeset.py"
sys.path.insert(0, str(SKILL_DIR / "scripts"))
import typeset as ts


def _make_fig(path: Path):
    try:
        with contextlib.redirect_stdout(sys.stderr):
            from PIL import Image, ImageDraw
    except ImportError as exc:
        raise RuntimeError(f"Missing rendering dependency: {exc.name}") from exc
    im = Image.new("RGB", (560, 240), (242, 245, 248))
    d = ImageDraw.Draw(im)
    # Protected curve & arrow
    d.line((260, 120, 340, 120), fill=(15, 95, 145), width=4)
    d.polygon([(336, 112), (354, 120), (336, 128)], fill=(15, 95, 145))
    d.rectangle([20, 40, 230, 120], outline=(80, 95, 110), width=1)
    d.text((40, 70), "Old Power", fill=(20, 30, 45))
    d.rectangle([380, 40, 540, 180], outline=(80, 95, 110), width=1)
    d.text((410, 100), "Old Axis", fill=(20, 30, 45))
    im.save(path, dpi=(150, 150))


class TestBilingualFixerV4Upgrades(unittest.TestCase):
    def test_track_a_guard_composite_custom_contract_and_output_hygiene(self):
        try:
            with contextlib.redirect_stdout(sys.stderr):
                from PIL import Image, ImageDraw
        except ImportError as exc:
            raise RuntimeError(f"Missing rendering dependency: {exc.name}") from exc
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()
            _make_fig(inp / "original.png")

            # Model edited image with global VAE drift (-5 RGB) + valid text replacement
            with Image.open(inp / "original.png") as raw:
                ed = raw.convert("RGB").point(lambda v: max(0, v - 5))
            d = ImageDraw.Draw(ed)
            d.rectangle([25, 45, 225, 115], fill=(237, 240, 243))
            d.text((40, 70), "1.20x10-3 mW (p < 0.001)", fill=(15, 25, 40))
            ed.save(work / "model_edited.png")

            case_obj = {
                "case_id": "G04_V4_TRACK_A",
                "output_contract": {
                    "required_files": [
                        "corrected_figure_en.png",
                        "label_verification.json",
                        "label_verification.md",
                    ],
                    "required_fields": ["output_image", "label_verification", "target_language", "summary"],
                },
            }
            (inp / "case.json").write_text(json.dumps(case_obj), encoding="utf-8")
            (inp / "terms.json").write_text(json.dumps({"terms": [{"source": "Old Power", "target": "1.20×10⁻³ mW"}]}), encoding="utf-8")

            r_init = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_init.returncode, 0, r_init.stdout + r_init.stderr)
            self.assertLessEqual(len(r_init.stdout.splitlines()), 40)

            spec = {
                "case_id": "G04_V4_TRACK_A",
                "edit_mode": "model_composite",
                "requested_language_mode": "en",
                "font_rules_followed": True,
                "non_target_graphics_preserved": True,
                "protected_boxes": [[255, 105, 360, 135]],
                "labels": [
                    {
                        "label_id": "LBL01",
                        "original_text": "Old Power",
                        "expected_text": "1.20×10⁻³ mW",
                        "box": [25, 45, 225, 115],
                        "verified_in_figure": True,
                    }
                ],
                "result_overrides": {"qa_tag": "v4_clean"},
            }
            sp = work / "labels-spec.json"
            sp.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

            # Use guard-composite alias writing to figure.png (build must auto-align to corrected_figure_en.png!)
            r_comp = subprocess.run(
                [
                    sys.executable, "-B", str(ENGINE), "guard-composite",
                    "--source", str(inp / "original.png"),
                    "--edited", str(work / "model_edited.png"),
                    "--spec", str(sp),
                    "--output", str(out / "figure.png"),
                    "--work", str(work),
                    "--feather", "3",
                    "--tone-match",
                ],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_comp.returncode, 0, r_comp.stdout + r_comp.stderr)
            self.assertLessEqual(len(r_comp.stdout.splitlines()), 40)

            # Verify composite_report.json metrics & 3x audit_sheet.png
            crep = json.loads((work / "composite_report.json").read_text(encoding="utf-8"))
            self.assertEqual(crep["outside_changed_pixels"], 0)
            self.assertEqual(crep["mae"], 0.0)
            self.assertEqual(crep["ssim"], 1.0)
            self.assertTrue((work / "audit_sheet.png").is_file())

            # Plant stray draft + wrong-language copy in /app/output to test hygiene cleanup
            (out / "model_edited_draft.png").write_bytes((work / "model_edited.png").read_bytes())
            (out / "figure_zh.png").write_bytes((work / "model_edited.png").read_bytes())

            r_build = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_build.returncode, 0, r_build.stdout + r_build.stderr)
            self.assertLessEqual(len(r_build.stdout.splitlines()), 40)

            # Verify spotless /app/output & exact contract delivery
            self.assertTrue((out / "corrected_figure_en.png").is_file())
            self.assertFalse((out / "figure.png").exists())
            self.assertFalse((out / "model_edited_draft.png").exists())
            self.assertFalse((out / "figure_zh.png").exists())
            self.assertTrue((out / "label_verification.json").is_file())
            self.assertTrue((out / "label_verification.md").is_file())

            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "completed")
            self.assertEqual(res["output_image"], "corrected_figure_en.png")
            self.assertEqual(res["target_language"], "en")
            self.assertEqual(res["qa_tag"], "v4_clean")

            lc = json.loads((out / "label_verification.json").read_text(encoding="utf-8"))
            self.assertEqual(lc["non_target_fidelity"]["outside_changed_pixels"], 0)
            self.assertEqual(lc["non_target_fidelity"]["outside_ssim"], 1.0)
            self.assertEqual(lc["audit_sheet"]["zoom_target"], 3.0)

            rv = subprocess.run([sys.executable, "-B", str(out / "verify_labels_fix.py"), str(out)], capture_output=True, text=True)
            self.assertEqual(rv.returncode, 0, rv.stdout + rv.stderr)

    def test_track_b_auto_bg_median_scientific_units_rotation_and_nonblocking_drift(self):
        try:
            with contextlib.redirect_stdout(sys.stderr):
                from PIL import Image
        except ImportError as exc:
            raise RuntimeError(f"Missing rendering dependency: {exc.name}") from exc
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()
            _make_fig(inp / "original.png")
            (inp / "case.json").write_text(json.dumps({"case_id": "G04_V4_TRACK_B"}), encoding="utf-8")

            # Use AUTO font + median-tone auto background (NO --clean, NO explicit hex background!) + rotated axis label
            spec = {
                "case_id": "G04_V4_TRACK_B",
                "edit_mode": "typeset",
                "typeset_report": "layout.json",
                "requested_language_mode": "bilingual",
                "font_file": "AUTO",
                "min_px": 10,
                "max_px": 22,
                "font_rules_followed": True,
                "non_target_graphics_preserved": True,
                "protected_boxes": [[255, 105, 360, 135]],
                "labels": [
                    {
                        "label_id": "LBL01",
                        "original_text": "1.20 mW (p < 0.001)",
                        "expected_text": "功率 1.20 mW (p < 0.001)",
                        "display_text": "功率 1.20 mW (p < 0.001)\n1.20 mW (p < 0.001)",
                        "box": [25, 45, 225, 115],
                        "background": "auto",
                        "verified_in_figure": True,
                    },
                    {
                        "label_id": "LBL02",
                        "original_text": "Old Axis",
                        "expected_text": "95% CI",
                        "shared_label_reason": "universal statistical notation",
                        "box": [410, 50, 520, 170],
                        "rotate_degrees": 90,
                        "verified_in_figure": True,
                    },
                ],
            }
            sp = work / "labels-spec.json"
            sp.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

            r_ts = subprocess.run(
                [sys.executable, "-B", str(TYPESET), str(inp / "original.png"), str(sp), str(out / "figure.png"), str(work / "layout.json")],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_ts.returncode, 0, r_ts.stdout + r_ts.stderr)
            lay = json.loads((work / "layout.json").read_text(encoding="utf-8"))
            self.assertEqual(lay["regions"][1]["rotate_degrees"], 90)

            r_build = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_build.returncode, 0, r_build.stdout + r_build.stderr)
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "completed")

            # Verify non-zero outside pixel drift in external mode emits ADVISORY WARNING, NEVER hard error!
            with Image.open(out / "figure.png") as im:
                mod = im.convert("RGB")
            mod.putpixel((2, 2), (10, 10, 10))
            mod.save(out / "figure.png")
            spec_ext = dict(spec, edit_mode="external")
            spec_ext.pop("typeset_report", None)
            sp2 = work / "labels-spec-ext.json"
            sp2.write_text(json.dumps(spec_ext, ensure_ascii=False, indent=2), encoding="utf-8")
            r_ext = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp2), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_ext.returncode, 0, r_ext.stdout + r_ext.stderr)
            val = json.loads((out / "validation.json").read_text(encoding="utf-8"))
            self.assertTrue(val["passed"])
            self.assertTrue(any("outside_target_region_changed" in w for w in val["warnings"]))


if __name__ == "__main__":
    unittest.main()
