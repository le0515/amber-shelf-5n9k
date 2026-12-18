---
name: figure-text-bilingual-fixer
description: Correct labels, chemical symbols and bilingual text on scientific figures. Use bounded image editing or Pillow typesetting, check each crop and preserve pixels outside authorized boxes.
license: MIT
metadata:
  version: "4.1.1"
  compatibility: "Python 3.9+ with Pillow (optional fontTools / tesseract)"
---

# 科研绘图｜G04 文字修正与中英双语排版

预算为 64 次请求、900 秒，单次上限 16,384 tokens。详见[字段与规则](references/domain-rules.md)。

## 保真要求
1. 按 `/input/task.md`、`capability_scope.json`、`terms.json`、`font_rules.json` 逐字核对。保留大小写（`mW` 与 `MW`）、正负号、上下标（`CO₂`、`Ca²⁺`、`10⁻³`）、希腊字母、统计标注及括号限定语。
2. `requested_language_mode` 取 `zh`、`en` 或 `bilingual`。可用 `target_zh` 和 `target_en` 配合 `zh-en` 或 `en-zh` 指定双语行序，明确给出的 `display_text` 优先。只交付所需语言。
3. 只改目标标签。保留曲线、数据点、误差条、分子结构、流程、颜色、刻度、图例和箭头方向。只报告真实模型调用和目检结果。

## 1. 核对契约与输入
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 -B "$SKILL_DIR/scripts/label_fix_guard.py" init \
  --case /input/case.json --input /input --work /app/work --output /app/output
test -f /app/work/labels-spec.json || cp /app/work/labels-spec.starter.json /app/work/labels-spec.json
```
读 `/app/work/corpus-digest.md`，核对 `environment/resources.yaml` 中可用模型、目标语言和 `output_image_name`。下文示例中的 `original.png`、`figure.png` 及轮次目录按实际路径替换。

## 2. 定位标签
从 `/app/work/grid_overlay.png` 读取 `bbox_1000`（0–1000 范围的 `[x1,y1,x2,y2]`）或填写像素 `box`。在 `labels-spec.json` 写明 `safe_expansion_direction`（`up/down/left/right` 或 `auto_whitespace`），用像素 `protected_boxes` 保护曲线和箭头。

**网格图只供定位，严禁传给编辑模型。**

## 3. 用平台模型编辑复杂图或双语标签
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 -B "$SKILL_DIR/scripts/label_fix_guard.py" prompt \
  --spec /app/work/labels-spec.json --mode edit \
  --source /input/original.png --work /app/work \
  --out /app/work/edit_prompt_r1.txt
```
- 提示词锁定画布、语言及坐标。数值、单位和统计标注保持同一行，如 `1.20×10⁻³ mW`、`p < 0.001` 和 `95% CI`。
- 超过 8 处时可用 `--subset LBL01,LBL02` 分批处理。批外标签保持当前像素不变，后续轮次以已验收的上一轮图为底图。
- 按 `environment/resources.yaml` 调用图像编辑模型，首轮传入未加网格的原图和 `edit_prompt_r1.txt`。保持原尺寸，以无损 PNG 存到 `/app/work/rev1/<output_image_name>`。

## 4. 检查差异、修复和回贴
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 -B "$SKILL_DIR/scripts/label_fix_guard.py" inspect \
  --source /input/original.png --edited /app/work/rev1/figure.png \
  --spec /app/work/labels-spec.json --work /app/work/rev1 --scale 3 --pad 18
```
1. 对照 `diff_heatmap.png` 和 `diff_metrics.json`，核查 `outside_changed_pct <= 3.5`、`outside_luma_corr >= 0.96`、`outside_mae <= 6.0` 及非目标区域漂移。
2. 查看 `audit_sheet.png` 和每张 3× 放大的 `crops/<id>_compare.png`。照 `observations.template.json` 将实读文字、换行和缺陷写入本轮 `observations.json`，严禁以期望值代填 `observed_text`。
3. 有错字、连字、符号退化、双语挤成一行或压线时，只修失败项。将提示词与上一轮无网格图交给模型，保存至 `rev2/` 并复查，最多修复 3 轮。
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 -B "$SKILL_DIR/scripts/label_fix_guard.py" prompt \
  --spec /app/work/labels-spec.json --mode repair \
  --observations /app/work/rev1/observations.json \
  --source /app/work/rev1/figure.png --work /app/work \
  --out /app/work/edit_prompt_r2.txt
```
4. 选用最佳轮次，设 `edit_mode` 为 `model_composite`，羽化回贴后核实 `outside_changed_pixels == 0`。
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 -B "$SKILL_DIR/scripts/label_fix_guard.py" composite \
  --source /input/original.png --edited /app/work/rev2/figure.png \
  --spec /app/work/labels-spec.json --output /app/output/figure.png \
  --work /app/work --feather 3 --tone-match
```
若节点整体伸缩导致无法局部回贴，可交付验收通过的整图，设 `edit_mode` 为 `model_full_canvas`，核对 `protected_boxes`。

### 备选路径：局部排字
纯色底单点改字或无生图模型时，提供像素 `box`，用 `typeset.py` 排字。支持 `background: auto` 取样、科学单元不断行、CJK 字形回退与 `rotate_degrees`。设 `edit_mode` 为 `typeset`，填 `typeset_report`。
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 -B "$SKILL_DIR/scripts/typeset.py" \
  /input/original.png /app/work/labels-spec.json /app/output/figure.png /app/work/layout.json \
  --rules /input/font_rules.json
```

## 5. 交付前复核
对最终成图再执行 `inspect`，指定 `--edited /app/output/figure.png --work /app/work/final`，在该目录记录真实观察。3× 裁切确认无误后，才将逐项 `verified_in_figure` 及全局 `font_rules_followed`、`non_target_graphics_preserved` 置为 `true`。原图未出现的词条列入 `not_in_figure_terms`。
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 -B "$SKILL_DIR/scripts/label_fix_guard.py" build \
  --spec /app/work/labels-spec.json --case /input/case.json \
  --input /input --work /app/work --output /app/output \
  --observations /app/work/final/observations.json
python3 -B /app/output/verify_labels_fix.py /app/output
```
检查 `/app/output/`，保留契约要求的图稿、`label_verification.json`、`label_verification.md`、`labels_check.json`、`result.json` 和验收脚本，排除草稿及多余语言副本。汇报修改项、警告、语言版本与框外像素变化。
