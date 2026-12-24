---
name: figure-series-style-unifier
description: >-
  Unify multi-figure scientific series (G01) across drawing style, vector asset
  reuse, role-separated 148-CSS-name palette with exact alpha compositing,
  typography, stroke weights, corner radii, and canonical single-pass terminology.
  Supports Path A lossless SVG restyling (<symbol> icon protection and nested-<g>
  overlap solver), Path B vector composition, Path C image-model backfill,
  incremental config inheritance, and strict allowed_files / open output_contract routing.
license: MIT
metadata:
  version: "10.1.1"
  compatibility: "Python 3.9+ stdlib (optional rsvg-convert / resvg / cairosvg / PyMuPDF / Pillow)"
---

# 科研绘图｜G01 系列图素材与风格统一（v10.1.1）

> **首要动作**：始终直接调用挂载脚本 `scripts/series_style_engine.py`（通过 `weekly_cli` 或 `python3 -B`），**不要手写脚本重造 SVG 解析器**。引擎已内置 148 CSS 色、精确乘法 alpha 合成、语义角色色绑定（`outline/accent -> stroke`，`primary/secondary -> fill`，`text -> fill + font-size`）、`<symbol>` 保护、前缀安全单遍术语替换、嵌套 `<g transform>` 标签防重叠避让及严格 `allowed_files` 自动路由。

## 两步极速闭环（立即执行）

```bash
# 第 1 步：自动加载 design.json / style.json / terms.csv 与全部 *.svg 完成统一重构与契约路由
python3 -B /skills/weekly-skill/scripts/series_style_engine.py build \
  --case /input/case.json --input /input --work /app/work --output /app/output --strict

# 第 2 步：独立核验（自动联查 /app/output 与 /app/work/audit_artifacts）
python3 -B /skills/weekly-skill/scripts/series_style_engine.py verify --output /app/output --work /app/work
```

- 当第 1 步输出 `BUILD PASS` 且第 2 步输出 `VERIFY PASS` 时**立即结束并简短回复**，无需手工修改已验证的 SVG。
- 若存在独立多素材绑定、Path B 新建图、Path C 缺失图回填或增量继承需求，可先跑 `init` 或 `inherit-config` 再编辑 `/app/work/series-spec.json` 并加 `--spec /app/work/series-spec.json` 重跑 `build`：
  ```bash
  python3 -B /skills/weekly-skill/scripts/series_style_engine.py init --case /input/case.json --input /input --work /app/work --output /app/output
  python3 -B /skills/weekly-skill/scripts/series_style_engine.py inherit-config --style /input/style_config.json --mapping /input/asset_mapping.json --out-style /app/work/style_config.json --out-mapping /app/work/asset_mapping.json --spec /app/work/series-spec.json
  ```

## 四条硬红线与三路径速查
1. **指定素材保真复用**：供给矢量素材以 `<defs><symbol overflow="visible">` 注入 `<use>`，默认保护 `<symbol>` 内部多色与描边不被全局改色压扁，按 `required_counts` 逐图核对。
2. **分角色色板 + 精确 alpha 合成**：拆分 `background`、`text_ink`、`connector_ink`（同步 `<marker>`）、`card_surface` 与 `chromatic_pool` 五角色；自动匹配 `outline/primary/secondary/accent/text` 语义角色并阻断 `fill == stroke`。
3. **科学内容零破坏 & 前缀安全术语**：不丢数值/单位/拓扑；`terms.csv` 与 `design.json["terms"]` 采用单遍规范词保护替换（`"Feed" -> "Feed solution"` 零假阳性残留），放行授权单位规范化（`10 ml -> 10 mL`、`37 C -> 37 °C`）。
4. **严格 `allowed_files` 双模路由**：白名单非空时仅向 `/app/output` 写入允许文件，其余审计文件自动隔离至 `/app/work/audit_artifacts/`；开放契约完整输出全套配置与 PNG 预览。

| 路径 | 适用场景 | 关键配置字段（详表见 [references/domain-rules.md](references/domain-rules.md)） |
| :--- | :--- | :--- |
| **Path A** | 统一现有 SVG 系列 | `target_svgs`（自动内联 `<style>`/`:root`/`<image href="*.svg">`，绑定 `<symbol>/<use>`） |
| **Path B** | 新建可编辑矢量图 | `compose_figures`（`layout`/`objects`/`arrows` 共享锁定配置与素材） |
| **Path C** | 缺失必选图回填 | 首次 `build` 生成 `/app/work/image_model_requests.json`，回填 `external_figures` 重跑 |

## 开放契约交付与审计核对清单
- **开放 `/app/output/` 产物**：统一可编辑 `*.svg` 及 PNG 预览、`style_config.json`、`asset_mapping.json`、`series-style-guide.md`、`panel-audit.csv`、`label-changes.csv`、`validation.json` 与 `result.json`。
- **严格 `allowed_files` 产物**：`/app/output/` 仅留白名单文件，上述配置文件与审计台账自动落盘至 `/app/work/audit_artifacts/`。
- **确定性审计判据**：`uniform_font_family == true`、`remaining_style_blocks == []`、`off_palette_colors_by_panel == {}`、`remaining_source_terms == {}`、`visual_geometry_audit.passed == true`（零 `fill==stroke`、零图标/标签重叠、零越界）与 `asset_count_audit.passed == true`。
- **缺省依赖优雅降级**：缺少 `rsvg-convert`/`resvg`/`cairosvg`/`pymupdf` 时自动跳过位图预览并如实记录告警，不阻断纯矢量 SVG 交付。
- **严禁伪造视觉复核**：所有一致性结论均来自 `style_config.json["consistency_audit"]` 与 `verify` 命令输出。
