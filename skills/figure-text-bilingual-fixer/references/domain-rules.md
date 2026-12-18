# G04 科研图文字修正与中英双语排版 — 领域规则、字段字典与提示词模板（v5.0）

## 1. 核验与排版核心规则

1. **词表方向与覆盖**：
   - `terms.json`（或回退 `terms.csv`）含显式 `source/target`（或 `original/replacement`、`before/after`）时严格按给定方向；
   - 仅含 `en/zh` 双列时，目标语言为 `en` 按 `zh → en` 核验，为 `zh` 按 `en → zh` 核验；
   - 原图中确实不存在的词表条目须登记在 `not_in_figure_terms` 中说明原因，不得静默忽略或虚构修改。
2. **双语与删除特例**：
   - `requested_language_mode == "bilingual"` 时，每条普通译文须设置两行 `display_text`（例如 `"特征提取\nFeature Extraction"`）；
   - 双语同时纠错（如 `Guage` 改为中文 `雨量计` 且英文修正为 `Gauge`）时，保留 `original_text: "Guage"`，设 `approved_secondary: "Gauge"` 与 `display_text: "雨量计\nGauge"`；
   - 中英共用科学符号/缩写（如 `MMPs`、`pH`、`DNA`）写明 `shared_label_reason` 即可单行保留；
   - 删除标签设 `action: "delete"`、`expected_text: ""`、`display_text: ""`。
3. **字体、科学折行与底色采样**：
   - `init` 自动发现容器已安装 CJK/Latin 字体并填入 `labels-spec.starter.json`（支持 `"AUTO"` / `"AUTO_CJK"` / `"AUTO_LATIN"`）；保持单字体优先精排（绝不跨字体混排基线）：仅当选定单字体 cmap 实证缺失 `−`（U+2212）或 `µ`/`μ` 时在同字体内安全回退为 `-` 或互换微符号，若缺失其他字形则自动切换至单个完整覆盖字体；
   - `layout()` 原子保护科学计数法与复合单位（`1.20×10⁻³ mW`、`5.0 × 10⁻³ mol L⁻¹`、`18.3 ± 0.5 mW`）、统计阈值（`p < 0.001`、`P ≤ 0.05`）与置信区间/样本量（`95% CI`、`n = 6`）不在中间拆行；
   - 轨道 B 纯色底图可设 `"background": "auto"`（或直接省略 `--clean` 与 `background`），自动采样框边 2px 中位底色；纹理底图配合 `--clean`、`erase_box` 与 `dark_ink_threshold` 局部净字并对齐周边纸面色温；竖排轴标签可设 `rotate_degrees`（`90`/`-90`/`270`）。
4. **零漂移回贴与 3× 放大目检**：
   - `composite` / `guard-composite` 对模型编辑图自动做尺寸配准与框内羽化回贴，数学保证框外像素与原图 100% 一致，并在 `/app/work/composite_report.json` 与 `/app/work/composite-report.json` 同步记录 `per_box_metrics`、`outside_changed_pixels`、`mae`、`ssim` 与 `protected_drift`；
   - `audit_sheet.png` 自动输出 `Original | Final | Amplified Diff(x6)` 总览及每条标签的 **3× 放大前后对比条**。

## 2. 生图/编辑模型精确提示词模板（轨道 A）

```text
Edit ONLY the specified text labels in this scientific figure. Keep ALL non-target graphics,
curves, data points, icons, arrows, borders, layout, aspect ratio, colors, and unlisted text
100% identical to the original image.

Target language mode: <zh | en | bilingual>
Typography constraints: <font_family / size / clean anti-aliased rendering / no overlap>

Exact label changes (follow spelling, case, units, subscripts/superscripts verbatim):
1. [Region / Position]: "<original_text>" -> "<exact target text or 2-line bilingual text>"
2. [Region / Position]: "<original_text>" -> REMOVE cleanly and restore local background

Hard rules:
- Do NOT abbreviate, paraphrase, or drop qualifiers/units (preserve mW vs MW, minus sign, Greek letters, p-values, 95% CI).
- Do NOT translate terms not listed above or alter arrows/legends/axis ticks.
- Output at the exact same aspect ratio and crisp high resolution as the input.
```

## 3. `labels-spec.json` 核心字段速查

| 字段 | 适用模式 | 说明 |
|---|---|---|
| `edit_mode` | 通用 | `model_composite`（轨道 A 零漂移回贴）/ `model_full_canvas` / `typeset`（轨道 B 精排）/ `external` |
| `requested_language_mode` | 通用 | `zh` / `en` / `bilingual` |
| `output_image` | 通用 | 可选目标图片相对路径（若 `output_contract` 已指定则自动对齐） |
| `composite_report` | `model_composite` | `/app/work` 下回贴报告名（默认自动探测 `composite_report.json` / `composite-report.json`） |
| `typeset_report` | `typeset` | `/app/work` 下排版报告名（默认 `layout.json`） |
| `protected_boxes` | 通用 | 禁改邻近图形像素框列表 `[[x1,y1,x2,y2], ...]` |
| `not_in_figure_terms` | 通用 | `terms.json` 中确认未出现在原图的词条排除清单 |
| `labels[].box` | 局部改图 | 目标修改像素框 `[左, 上, 右, 下]`（右下不含） |
| `labels[].rotate_degrees` | `typeset` | 可选轴标签旋转角度（`90` / `-90` / `270`） |
| `labels[].verified_in_figure` | 通用 | 须对照 3× 放大对比条确认逐字无误后设为 `true` |
| `contract_fields` / `result_overrides` | 通用 | 注入或覆写 `output_contract` 自定义顶层字段（保持 `case_id` 锁定） |
