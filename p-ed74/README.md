# Figure Series Style Unifier (`figure-series-style-unifier` v10.1.0)

面向 **G01 科研绘图·系列图的素材与风格统一** 的双脚本高内聚引擎（`scripts/series_style_engine.py` + `scripts/core_guardrails.py`），统一支持 **Path A 矢量重排**、**Path B 锁定配置新图编排** 与 **Path C 缺失必选图生图请求与回填**，并支持 `inherit-config` 增量复用与严格 `allowed_files` 双模路由。

## 核心能力
- **`init` 智能盘点与区分**：自动区分同目录 `series_*.svg` 与素材 SVG，解析多形态 `assets_map.json`（含 `required_counts` / `stage_to_asset`）、`style.json`/`design.json`、`terms.csv` 与 `resources.yaml`。
- **`build` 三路径统一与严格契约路由**：CSS `<style>` 剥离内联（`:root`/`var()`/`rgba()`/`hsl()`/148 W3C 命名色 + 精确乘法 alpha 合成）、分角色色板锁定、`<symbol>`/`<use>` 复用保真、前缀安全单遍术语替换、嵌套 `<g transform>` 几何重叠审计，以及开放/严格 `allowed_files` 自动路由。

## 离线复核
```bash
python3 -B -m unittest discover -s tests -v
```
