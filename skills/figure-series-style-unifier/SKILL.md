---
name: figure-series-style-unifier
description: Unify scientific figure series with reusable SVG assets, consistent styles and terminology. Restyle panels, compose editable figures or integrate generated artwork. Audit asset counts, scientific labels and output paths.
license: MIT
metadata:
  version: "4.1.1"
  compatibility: "Python 3.9+ with Pillow (optional cairosvg / pymupdf / rsvg-convert)"
---

# 科研绘图｜G01 系列图素材复用与风格统一

预算为 64 次请求、900 秒，单次上限 16,384 tokens。详见[字段与提示词模板](references/domain-rules.md)。

保留对象数量、阶段顺序、布局、箭头起点和方向、虚实线、数值、比较符、上下标及限定语。区分 `mW` 与 `MW`、`mg` 与 `Mg`。
同一对象跨图复用指定素材。按 `/input/case.json` 的 `output_contract` 确定路径和 `result.json` 顶层字段。

## 1. 盘点输入与配置

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 -B "$SKILL_DIR/scripts/series_style_engine.py" init \
  --case /input/case.json --input /input --work /app/work --output /app/output
test -f /app/work/series-spec.json || cp /app/work/series-spec.starter.json /app/work/series-spec.json
```

读 `/app/work/corpus-digest.md`，对照 `style.json`、`assets_map.json`、`terms.csv` 核实主图、素材、色板偏差及 `missing_required_figures`。

素材表支持字典、列表和嵌套结构。同名 SVG 写明相对素材表的路径，再核对生成规格中相对输入根目录的路径。

增补或替换旧系列时，若已有配置，先执行 `inherit-config` 继承样式、素材及阶段映射。

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 -B "$SKILL_DIR/scripts/series_style_engine.py" inherit-config \
  --style /input/style_config.json --mapping /input/asset_mapping.json \
  --out-style /app/work/style_config.json --out-mapping /app/work/asset_mapping.json \
  --spec /app/work/series-spec.json
```

## 2. 按图选择处理方式，编辑 `/app/work/series-spec.json`

### A. 统一现有 SVG
- `target_svgs` 仅列主图。用 `style_tokens` 指定 `font_family`、`palette`、`stroke_width`、`corner_radius`、`background`，填写 `color_remapping`、`term_replacements` 和 `protected_by_file`。内联并移除旧 `<style>`，复查 CSS 变量、透明色和字体。
- 开启 `auto_bind_assets` 后，按 `data-object`、`id`、`class`、`stage_to_asset` 或组内文字匹配素材，以 `<symbol>` 和 `<use>` 复用。可用 `use_assets` 限定素材列表，歧义处用 `asset_bindings` 指定槽位。核查嵌套标签、变换与带箭头连线。
- 对照 `required_counts` 核对数量。缺图按零次计，须检查路径和必交图清单。

### B. 编排新 SVG
素材和节点关系明确时，向规格合并 `compose_figures`。布局可选 `row`、`column` 或 `grid`，用 `count` 表示实例数，分支流程按原始关系填写 `edges`。

```json
{
  "compose_figures": [
    {
      "id": "series_c",
      "title": "Lab workflow: integrated assay",
      "caption": "Series C — composed from locked assets",
      "layout": {"type": "row", "canvas": [1100, 640], "connect_sequence": true, "margin": 80, "gap": 90},
      "objects": [
        {"id": "sample_tube", "asset": "sample_tube", "label": "Sample Tube", "count": 1},
        {"id": "incubator", "asset": "incubator", "label": "Incubator"},
        {"id": "plate_reader", "asset": "plate_reader", "label": "Microplate reader"}
      ],
      "output_svg": "figures/series_c.svg",
      "output_png": "figures/series_c.png"
    }
  ]
}
```

### C. 生图与回填
位图或无法用现有素材编排的必选图，先运行下方 `build`。
查看 `/app/work/image_model_requests.json` 中的色板、字体、素材和 `--ref` 参考图。按 `environment/resources.yaml` 实际调用平台模型，传入已统一的参考图与指定素材。
成图存入 `/app/work/generated/`，登记 `generated_svg` 或位图 `generated_image` 后重新构建。只记录真实调用。

```json
{
  "external_figures": [
    {"id": "series_c", "generated_svg": "/app/work/generated/series_c.svg"}
  ]
}
```

## 3. 构建与验收

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 -B "$SKILL_DIR/scripts/series_style_engine.py" build \
  --spec /app/work/series-spec.json --case /input/case.json \
  --input /input --work /app/work --output /app/output
python3 -B /app/output/verify_series_style.py /app/output
```

打开 `/app/work/series_contact_sheet.png` 对照色卡检查各图，放大核对标签、单位、箭头与素材数量。

- 按契约检查扁平或嵌套图稿路径、`style_config.json` / `unified-style-config.json`、`asset_mapping.json` / `assets-mapping.json`、`series-style-guide.md`、`panel-audit.csv`、`label-changes.csv` 与 `result.json`。
- 核对 `consistency_audit` 的 `uniform_font_family` 为真，`remaining_style_blocks`、`off_palette_colors_by_panel`、`remaining_source_terms` 为空，且 `asset_count_audit.passed` 为真。
- 只修正有问题的图并复跑。核对 `BUILD PASS` 和警告，说明改动、复用配置、交付路径及未解决的缺项。
