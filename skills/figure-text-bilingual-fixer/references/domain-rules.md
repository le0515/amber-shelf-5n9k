# G04 科研图文字修正与中英双语排版 — 领域规则、字段字典与提示词协议（v4.1）

## 1. 核验与排版核心规则
1. **词表方向与覆盖**：
   - `terms.json` / `terms.csv` 含显式 `source/target`（或 `original/replacement`、`before/after`）时严格按给定方向；
   - 仅含 `en/zh` 双列时，目标语言为 `en` 按 `zh → en` 核验，为 `zh` 按 `en → zh` 核验；
   - 原图中确实不存在的词条必须在 `not_in_figure_terms` 中逐项登记并说明原因，严禁静默忽略或臆造修改。
2. **双语、共用缩写与删除特例**：
   - `requested_language_mode == "bilingual"`（亦接受 `zh-en` / `en-zh` 别名）时，普通译文需给出两行 `display_text`（如 `"特征提取\nFeature Extraction"`）；
   - 双语同时纠错（如 `Guage` 改为中文 `雨量计` 且英文修正为 `Gauge`）时，保持 `original_text: "Guage"`，设 `approved_secondary: "Gauge"` 与 `display_text: "雨量计\nGauge"`；
   - 中英共用科学符号/缩写（如 `MMPs`、`pH`、`DNA`）写明 `shared_label_reason` 保持单行即可；
   - 删除标签或多余阈值设 `action: "delete"`、`expected_text: ""`、`display_text: ""`。
3. **不可拆分科学单元与符号保护**：
   - 无论 Track A 提示词编译还是 Track B `typeset.py` 排版，均保护数字+单位、科学计数法、复合单位、统计标注不断行：`10 μm`、`25 °C`、`1.20×10⁻³ mW`、`5.0 × 10⁻³ mol L⁻¹`、`10 mA cm⁻²`、`p < 0.001`、`95% CI`、`n = 6`、`18.3 ± 0.5 mW`。
   - 保留大小写（`mW`≠`MW`、`mg`≠`Mg`）、希腊字母、正负号、上下标与括号限定语。
4. **0–1000 归一化坐标与网格纪律**：
   - `init` 生成的 `/app/work/grid_overlay.png` 含 0–1000 归一化网格与像素参考刻度；**仅供 Agent 读取坐标，绝不可作为底图传入生图/图像编辑模型**。
   - `labels[].bbox_1000`（`[x1, y1, x2, y2]`，0–1000 空间）与 `labels[].box`（像素空间）在 `prompt`、`inspect`、`composite`、`build` 中自动双向兼容。

## 2. Track A 确定性提示词编译与有界修复协议
1. **初轮编译**：`label_fix_guard.py prompt --spec /app/work/labels-spec.json --mode edit --source /input/original.png --out /app/work/edit_prompt_r1.txt` 自动输出锁画布、锁语言、0–1000 坐标锚定、难字/符号单点强调与原子单元保护提示词；标签数 > 8 时自动提示 `multi_pass_recommended: true`，可加 `--subset LBL01,LBL02,...` 分批编辑。
2. **差异热图与 3× 裁切核验**：每轮生图写入独立目录 `rev1/`、`rev2/` 后立即运行 `label_fix_guard.py inspect`，核对 `diff_heatmap.png`、`diff_metrics.json`（推荐 `outside_changed_pct <= 3.5`、`outside_luma_corr >= 0.96`、`outside_mae <= 6.0`）、`audit_sheet.png` 与逐条 3× 放大 `crops/<id>_compare.png`，真实读出 `observed_text` 写入 `observations.json`。
3. **定向修复**：`label_fix_guard.py prompt --mode repair --observations /app/work/rev1/observations.json` 自动锁定全部已通过标签，仅对未通过标签生成带具体视觉缺陷说明的定向修复提示词。
4. **零漂移回贴**：若文字全部通过但 `diff_metrics.json` 显示非目标区存在轻微全局色偏或缩放漂移，运行 `composite` / `guard-composite` 将目标框内羽化回贴到原图，数学保证 `outside_changed_pixels == 0`。

## 3. `labels-spec.json` 核心字段速查
| 字段 | 适用模式 | 说明 |
|---|---|---|
| `edit_mode` | 通用 | `model_composite`（Track A 零漂移回贴）/ `model_full_canvas`（整图重排）/ `typeset`（Track B 次选）/ `external` |
| `requested_language_mode` | 通用 | `zh` / `en` / `bilingual`（兼容 `zh-en` / `en-zh`） |
| `output_image` | 通用 | 契约要求的目标图片名（默认 `figure.png`） |
| `labels[].bbox_1000` / `box` | 通用 | 0–1000 归一化框或像素框 `[x1, y1, x2, y2]`，支持双向自动换算 |
| `labels[].safe_expansion_direction` | Track A | 文本扩展安全空白方向（`up`/`down`/`left`/`right`/`auto_whitespace`） |
| `labels[].observed_text` | 通用 | 3× 放大裁切图实读文本（亦可由 `--observations` 文件注入） |
| `labels[].verified_in_figure` | 通用 | 必须在实际 3× 放大目检无误后才可设为 `true` |
| `not_in_figure_terms` | 通用 | `terms.json` 中确认未出现在原图的排除清单 |
| `protected_boxes` | 通用 | 禁止改动的邻近曲线/箭头像素框列表 |
| `contract_fields` / `result_overrides` | 通用 | 案例 `output_contract` 附加字段与覆盖项 |
