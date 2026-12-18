---
name: figure-text-bilingual-fixer
description: Correct scientific labels, numbers, symbols, units, and Chinese/English/bilingual text on raster figures (G04). Clean 3-step championship workflow combining AI image-model editing with zero-drift feathered back-compositing (outside_changed_pixels == 0, per-box metrics, protected_boxes drift, 3x audit_sheet.png) and single-font surgical Pillow typesetting (atomic scientific-unit wrapping, single-font cmap-safe minus/micro fallback, median auto-bg, contrast_p10), plus language-lock /app/output hygiene and contract-safe delivery.
license: MIT
metadata:
  version: "5.0.0"
  compatibility: "Python 3.9+ with Pillow (optional fontTools / tesseract)"
---

# 科研绘图｜G04 文字修正与中英双语排版（v5.0）

> 预算：**64 请求 / 900 秒 / 16,384 tokens**。三步闭环：**盘点定位 (`init`) → 选轨改图与零漂移回贴 (`composite` / `typeset.py`) → 3× 放大目检与交付 (`build` + `verify`)**；详尽字段字典与生图提示词模板见 [references/domain-rules.md](references/domain-rules.md)。

## 硬红线
1. **逐字逐符号零差错**：严格按 `/input/task.md`、`capability_scope.json`、`terms.json` 与 `font_rules.json` 执行；保留大小写（`mW`≠`MW`、`mg`≠`Mg`）、正负号、上下标（`CO₂`、`10⁻³`、`mA cm⁻²`）、希腊字母（`µ`/`μ`）与统计标注（`p < 0.001`、`95% CI`），严禁自译或删减限定语。
2. **语言版本硬锁定与目录洁净**：`requested_language_mode` 仅取 `zh` / `en` / `bilingual`；绝不因中文提问擅改英文图稿，也绝不在 `/app/output/` 残留草稿或错误语言版本副本。
3. **非目标图形零漂移**：授权文字框外曲线、箭头、坐标、图例与配色 100% 保持原样；产物名与顶层字段严格对齐 `/input/case.json` 的 `output_contract`。

## 第 1 步：盘点输入、网格定位与字体发现（`init`）

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 -B "$SKILL_DIR/scripts/label_fix_guard.py" init \
  --case /input/case.json --input /input --work /app/work --output /app/output
cp /app/work/labels-spec.starter.json /app/work/labels-spec.json
```

仅首次复制 starter（后续直接编辑 `/app/work/labels-spec.json`，勿覆盖）。阅读 `/app/work/corpus-digest.md`（汇集 `resources.yaml`、契约目标产物、可用中英字体、`font_rules.json`、`terms.json` 与可选 OCR 框），打开 `/app/work/grid_overlay.png` 直读像素框 `[左, 上, 右, 下]` 并标记 `protected_boxes`（邻近箭头/曲线/图例）。

## 第 2 步：双轨改图与零漂移保护（二选一）

### 轨道 A（优先：复杂科研图、纹理背景、上下标公式、整图流程图翻译）
1. 查 `corpus-digest.md` 中的 `resources.yaml`，将原图传入平台生图/编辑模型，按 `references/domain-rules.md` 模板给出逐条精确替换清单、目标语言与禁改区，保存模型原稿至 `/app/work/model_edited.png`。
2. 执行自动尺寸对齐 + **框内羽化零漂移回贴**（数学保证 `outside_changed_pixels == 0`，在 `composite_report.json` / `composite-report.json` 记录逐框变化量与 `protected_boxes` 漂移，并生成含 **3× 放大前后对比条** 的 `/app/work/audit_sheet.png`）：

```bash
python3 -B "$SKILL_DIR/scripts/label_fix_guard.py" composite \
  --source /input/original.png --edited /app/work/model_edited.png \
  --spec /app/work/labels-spec.json --output /app/output/figure.png \
  --work /app/work --feather 3 --tone-match
```

- 等价别名 `guard-composite`；未手填逐项 `box` 时可加 `--auto-boxes`；规格写 `"edit_mode": "model_composite"` 与 `"composite_report": "composite_report.json"`。整图节点随译文整体伸缩时可设 `"edit_mode": "model_full_canvas"` 并填 `protected_boxes` 核验 MAE。

### 轨道 B（确定性精排：纯色/已去字底图的横排、竖排或双语两行）
纯色底可省略 `--clean` 并设 `"background": "auto"`（框边中位采样）；纹理底将去字层存至 `/app/work/clean.png`（可配 `erase_box` + `dark_ink_threshold`）。规格设 `"edit_mode": "typeset"`、`"typeset_report": "layout.json"`：

```bash
python3 -B "$SKILL_DIR/scripts/typeset.py" \
  /input/original.png /app/work/labels-spec.json /app/output/figure.png /app/work/layout.json \
  --rules /input/font_rules.json --clean /app/work/clean.png
```

单字体优先精排：自动取 `font_rules.json` 最大字号、原子保护科学单位/指数/统计标注不断行（`10 mA cm⁻²`、`5.0 × 10⁻³ mol L⁻¹`、`p < 0.001`、`95% CI`、`n = 12`）、支持 `rotate_degrees`、单字体 cmap 校验（缺 `−`/`µ`/`μ` 时仅同字体安全回退无豆腐块）与每行 `contrast_p10 >= 3.0`。

## 第 3 步：3× 放大目检与洁净交付（`build` + `verify`）

打开 `/app/work/audit_sheet.png`（查看 **3× 放大前后对比条** 与 `Outside Changed / MAE / SSIM`）及 `/app/output/figure.png` 逐字核对拼写、符号、单位、双语两行（共用缩写填 `shared_label_reason`，纠错双语填 `approved_secondary`）、删除项（`action: "delete"`, `expected_text: ""`）及非目标图形零残影（原图未出现词表项填 `not_in_figure_terms`）。确认无误后将 `verified_in_figure`、`font_rules_followed`、`non_target_graphics_preserved` 置为 `true`（缺陷最多定点返修 2 轮）：

```bash
python3 -B "$SKILL_DIR/scripts/label_fix_guard.py" build \
  --spec /app/work/labels-spec.json --case /input/case.json \
  --input /input --work /app/work --output /app/output
python3 -B /app/output/verify_labels_fix.py /app/output
```

默认非阻断收敛（退出码 `0`，`validation.json` 始终输出布尔 `passed`）。确认 `/app/output/` 仅含目标语言成图（自动清理草稿与错语副本）、`labels_check.json`、`label_verification.json/.md` 与 `result.json` 全部 `BUILD PASS` 后，简明汇总修改清单、语言版本与零漂移结果。
