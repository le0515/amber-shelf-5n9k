# Reviewer Guide — `figure-series-style-unifier` (v5.0.0)

## 快速核查路径
1. **入口与规则**：阅读 [SKILL.md](SKILL.md) 与 [references/domain-rules.md](references/domain-rules.md)，核对三路径闭环（Path A 矢量统一与原地素材替换 / Path B 锁定配置新图编排 / Path C 缺失图生图请求与无摩擦回填）及增量 `inherit-config`。
2. **核心实现**：仅 2 个 Python 脚本 — [scripts/series_style_engine.py](scripts/series_style_engine.py) 与 [scripts/core_guardrails.py](scripts/core_guardrails.py)（零冗余模块、纯标准库 + 可选 Pillow/PyMuPDF/CairoSVG）。
3. **v5.0.0 融合要点**：
   - 原地 SVG/光栅素材替换（`bind` / `replace_asset` / `auto_bind_assets`）保留父 `<g>` 精确子索引 z-order、宿主 `transform`/`clip-path`/`opacity`/`mask` 及无碰撞 `#id`/`url(#...)` 引用；
   - 写前 PNG/SVG 完好性校验（`validate_raster_integrity` + `validate_svg_integrity` + 原子替换）防止损坏输入覆盖有效目标；
   - 位图 `boxes` / `protected_boxes` 未改动区像素不变性审计（`outside_changed_pixels` 记入 `consistency_audit.raster_pixel_invariance`，非阻断）。
4. **离线验证**：
   ```bash
   python3 -B -m unittest discover -s tests -v
   python3 -B benchmarks/run_ablation.py
   ```
5. **交付物结构**：支持扁平或嵌套 `output_contract` 路径，输出统一成图（SVG + PNG）、`style_config.json` / `unified-style-config.json`、`asset_mapping.json` / `assets-mapping.json`、`series-style-guide.md`、`panel-audit.csv`、`label-changes.csv`、`series_contact_sheet.png`（含色卡条）、`verify_series_style.py` 与 `result.json`。
