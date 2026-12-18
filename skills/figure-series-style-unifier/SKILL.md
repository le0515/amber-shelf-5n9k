---
name: figure-series-style-unifier
description: Unify scientific figure series with shared reusable SVG/raster assets, locked palette/typography/strokes/corner-radii, and canonical terminology (G01). Lightweight 2-script engine covering Path A deterministic SVG restyling (CSS <style> strip/inline, same-dir disambiguation, in-place SVG/raster asset replacement preserving z-order, transforms & #id/url(#...) integrity, <symbol>/<use> + label_ancestor + required_counts), Path B editable SVG composition, and Path C missing-figure prompt/backfill with pre-write SVG/PNG validation, advisory outside_changed_pixels invariance, inherit-config, and swatch contact-sheet audit.
license: MIT
metadata:
  version: "5.0.0"
  compatibility: "Python 3.9+ with Pillow (optional cairosvg / pymupdf / rsvg-convert)"
---

# 科研绘图｜G01 系列图素材复用与风格统一（v5.0）

> 预算：**64 请求 / 900 秒 / 16,384 tokens**。轻量双脚本（`series_style_engine.py` + `core_guardrails.py`）三步闭环：**盘点锁规 (`init`/`inherit-config`) → 三路径统一与增补 (`Path A/B/C`) → 量化复核与交付 (`build`+`verify`)**；规则与生图模板见 [references/domain-rules.md](references/domain-rules.md)。

## 4 条硬红线
1. **科学内容零篡改**：完整保留对象数量、阶段顺序、布局朝向、箭头方向/虚实、数值、单位大小写（`mW`≠`MW`、`mg`≠`Mg`）、比较符与上下标，绝不臆造内容。
2. **素材与样式真复用**：同一对象跨图复用给定素材（`<symbol>`/`<use>` 或原地嵌入光栅）与锁定规则（`style_tokens` + `color_remapping` + `term_replacements` + `assets_map`），禁止粗绘替代。
3. **零旧样式残留与写前校验**：剥离内联旧 `<style>`（含 `:root`/`var()`/`rgba()`/`hsl()`/命名色）；写盘前先校验 SVG XML/ID 引用完整与 PNG 头+`PIL.Image.verify()`+重开加载，坏输入绝不覆盖有效目标。
4. **契约对齐与如实交付**：扁平/嵌套路径与 `result.json` 顶层字段严格对齐 `/input/case.json` 的 `output_contract`；不虚报生图调用，无阻断性哈希门禁。

## 第 1 步：盘点素材与锁定配置（`init` / `inherit-config`）

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 -B "$SKILL_DIR/scripts/series_style_engine.py" init \
  --case /input/case.json --input /input --work /app/work --output /app/output
cp /app/work/series-spec.starter.json /app/work/series-spec.json
```

仅首次复制 starter（后续直接编辑 `/app/work/series-spec.json`，勿覆盖）。阅读 `/app/work/corpus-digest.md`（汇集 `resources.yaml`、同目录系列图/素材区分、`style.json`、`assets_map.json`、`terms.csv`、`off_palette` 与 `missing_required_figures`）。增量新增/替换若已有 `style_config.json` 与 `asset_mapping.json`，先不可变继承：

```bash
python3 -B "$SKILL_DIR/scripts/series_style_engine.py" inherit-config \
  --style /input/style_config.json --mapping /input/asset_mapping.json \
  --out-style /app/work/style_config.json --out-mapping /app/work/asset_mapping.json \
  --spec /app/work/series-spec.json
```

## 第 2 步：选路径写入 `/app/work/series-spec.json`

### Path A — 现有 SVG 原地统一（默认主路径）
- 填写 `target_svgs`（排除素材 SVG）、`style_tokens`（锁定 `font_family`/`palette`/`stroke_width`/`corner_radius`/`background`）、`color_remapping`、`term_replacements`（幂等）与 `protected_by_file`。
- **原地替换与层序保护**：`auto_bind_assets: true` 自动按 `id`/`class`/`data-object`/`stage_to_asset` 及组内 `<text>` 回退（`label_ancestor`）注入 `<symbol>`+`<use>` 并核验 `required_counts`。显式槽位用 `asset_bindings` / `replace_asset`（支持 SVG 与 PNG/JPG），**严格在父 `<g>` 原索引位插入**，保留宿主 `transform`/`clip-path`/`opacity`/`mask`、原有 `<text>` 及无碰撞 `#id`/`url(#...)` 引用。

### Path B — 锁定配置编排新 SVG（`compose_figures`）
可由给定素材与节点关系表达的新图，填 `compose_figures`（支持 `row`/`column`/`grid`、`count`、`edges`）：

```json
{"compose_figures": [{"id": "series_c", "title": "Integrated assay",
  "layout": {"type": "row", "canvas": [1100, 640], "connect_sequence": true, "margin": 80, "gap": 90},
  "objects": [{"id": "sample_tube", "asset": "sample_tube", "label": "Sample Tube"},
              {"id": "incubator", "asset": "incubator", "label": "Incubator"}],
  "output_svg": "figures/series_c.svg", "output_png": "figures/series_c.png"}]}
```

### Path C — 缺失图生图与位图回填（`external_figures` + 不变性审计）
当输入为位图或 `missing_required_figures` 需生图模型绘制时：
1. 先跑一次 `build` 生成 `/app/work/image_model_requests.json`（含锁定色板 hex、字体、素材与 `--ref` 提示词）。
2. 按 `resources.yaml` 调生图模型（同传锚点图+素材图），写入 `/app/work/generated/`，再在 `external_figures` 登记回填（优先 `generated_svg`，位图填 `generated_image`，免哈希）：

```json
{"external_figures": [{"id": "series_c", "generated_svg": "/app/work/generated/series_c.svg"}]}
```

- 位图可在 `raster_checks` 或 `external_figures` 声明 `boxes`/`protected_boxes` 与 `source_image`：自动报告 `outside_changed_pixels`（写入 `consistency_audit.raster_pixel_invariance`，仅提示告警，不降级 `completed`）。

## 第 3 步：构建交付与联图终检（`build` + `verify`）

```bash
python3 -B "$SKILL_DIR/scripts/series_style_engine.py" build \
  --spec /app/work/series-spec.json --case /input/case.json \
  --input /input --work /app/work --output /app/output
python3 -B /app/output/verify_series_style.py /app/output
```

打开 `/app/work/series_contact_sheet.png`（顶部色卡条 + 全系列缩略图）目视终检：
- [ ] **契约产物齐全**：系列图（SVG+PNG）、`style_config.json`、`asset_mapping.json`、`series-style-guide.md`、`panel-audit.csv`、`label-changes.csv` 与 `result.json` 完整对齐契约路径。
- [ ] **样式/素材零漂移**：`consistency_audit` 确认 `uniform_font_family == true`、`remaining_style_blocks == []`、`off_palette_colors_by_panel == {}`、`remaining_source_terms == {}`、`asset_count_audit.passed == true`（位图核验 `raster_pixel_invariance`）。
- [ ] **科学保真无损**：对象数、阶段顺序、箭头方向与数值单位 100% 保留；单图偏差仅定点返修后重跑至 `BUILD PASS`，回复简明汇总改动、配置与路径。
