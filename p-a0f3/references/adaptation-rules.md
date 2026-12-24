# Template Migration Rules & Adaptation Schema

## 1. Non-Negotiable Template Invariants
- All target `slideMasters/*.xml`, `slideLayouts/*.xml`, `theme/*.xml`, and `.rels` remain byte-identical to `template.pptx`.
- Every slide links to a real target `slideLayout` relationship (`all_slides_have_layout_rel == true`).
- Zero unused empty ghost placeholders (`empty_placeholders == 0`) and zero `<a:normAutofit>`/`<a:spAutoFit>`.

## 2. Geometry & Visual Guardrails
- Safe bands: default `margin_x_ratio = 0.03`, `margin_top_ratio = 0.04`, `margin_bottom_ratio = 0.06`.
- Pictures always scale uniformly (`min(sx, sy)`) to guarantee zero aspect-ratio distortion.
- WCAG contrast threshold: `< 3.0` automatically adjusts text color to dark `#182430` (light theme) or `#F4F7FA` (dark theme).
- Floor font sizes: title `>= 16 pt`, body `>= 11 pt`, table header `>= 9.5 pt`, table cell `>= 9.0 pt`.
