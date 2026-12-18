---
name: paper-to-slides-architect
description: Non-blocking evidence-grounded academic slide deck engine from research papers (PDF/MD/DOCX/CSV) with compound-unit quantity auditing, executive KPI strips, 2-column layouts, signed-bar-safe native CSV charts with workbook/XML parity, normalized tables, bounded PDF crops, structured speaker notes, PyMuPDF PDF geometry & bar-orientation audit, safe fixfit, and verified PPTX/PDF/contact-sheet delivery.
license: MIT
metadata:
  version: "5.0.0"
  compatibility: "Python 3.9+ with python-pptx, Pillow (optional PyMuPDF / LibreOffice)"
---

# 论文转学术 PPT 引擎（Paper-to-Slides Architect v5.0）

> 预算护栏：**64 请求 / 900 秒 / 16,384 tokens**。两命令闭环：**全量盘点 (`init`) → 循证编排 (`deck-spec.json`) → 非阻断构建与视觉核对 (`build`)**；完整 JSON 样例见 [assets/deck-spec-template.json](./assets/deck-spec-template.json)，字段字典见 [references/domain-rules.md](./references/domain-rules.md)。

## 核心规范
1. **单页一主张 + 高信噪比排版**：每页 1 句可核查的 Action Title、正文建议 `<= 6` 条要点（`<= 140` 英文词 / `<= 280` 汉字），善用顶部 `kpi_cards` 摘要条与 `"关键词: 结论"` 自动加粗引导词，严禁把论文段落粘成文字墙。
2. **复合单位与逐字证据溯源**：每页附 `source_anchors[]`（指向真实物理页/节/行逐字原文）；完整保留带空格、换行、比较符、正负号与指数的复合单位（`mA cm⁻²`、`mg L⁻¹`、`1.5 × 10⁻³ mol L⁻¹`、`<0.50 mg/L`、`-10.50 mV`）与置信区间（`95% CI [lo, hi]`），防分子截断与指数误读，严禁捏造数据或占位图。
3. **精准控时、非复读讲稿与诚实边界**：3 分钟以上按 `usable_seconds = duration * 60 - 60` 分配每页 `seconds`；讲稿重口头衔接、读图指引与方法局限（避免照念要点），并记录 `omitted_items` 与 `>= 2` 条审稿向 `backup_qa`（混杂因素 + 外推边界）。
4. **母版隔离与非阻断落盘**：逐页异常相互隔离绝不清空母版；复合单位审计、CI/讲稿一致性、PDF 几何与负值柱向提示均写入 `warnings[]` 自纠，绝不将可打开成稿降级为 `partial`。

## 第 1 步：盘点论文、数据表、原图与模板（`init`）

```bash
S=/skills/weekly-skill/scripts/ppt_engine.py
python3 -B "$S" init --case /input/case.json --input /input --work /app/work --output /app/output
cp /app/work/deck-spec.starter.json /app/work/deck-spec.json
```

仅首次复制草稿（勿覆盖已有修订）。阅读 `/app/work/corpus-digest.md`、`/app/work/pptx-inventory.json`（含 `pdf_figure_candidates`）与 `case.json` 的 `output_contract`（明确听众、时长、目标页数、模板路径及要求输出文件名）。

## 第 2 步：编排 `deck-spec.json`
- **叙事骨架**：标题与核心结论 → 研究痛点与科学缺口 → 实验方法 → 核心定量证据 → 消融/机理洞察 → 局限边界与展望；提供母版时设 `mode: "from_template"` 与 `template_rel`，保留 `layout_index` 与母版色板。
- **视觉组件与媒体四选一（每页至多一种媒体）**：
  - 顶部 `kpi_cards`（最多 4 张定量卡）+ 灵活双栏 `media_side: "left" | "right"`，自动避让页眉与页底来源脚注；
  - `chart`：绑定 CSV/TSV 生成原生可编辑柱/条/折线图与内嵌 `.xlsx`（自动写 `<c:invertIfNegative val="0"/>` 与 `<c:crosses val="autoZero"/>`，确保负值柱条朝负向正确渲染并核验 `<c:numCache>` 一致性，易串数处加 `chart.evidence`）；
  - `table`：`{"headers":[...],"rows":[...]}` 或 `{"source_rel":"...csv"}`，比例归一化列宽与主题色斑马纹；
  - `image_rel` / `pdf_crop`：绑定真实 `/input/` 论文原图或 PDF 精确裁片（等比锁死不拉伸）；或纯逻辑页（要点 + `kpi_cards`）。
- **讲稿与问答**：`speaker_notes` 支持字符串或 `{"transition","emphasis","backup"}`；同步填 `omitted_items`、`backup_qa` 与 `contract_fields`。

## 第 3 步：非阻断构建、安全 `fixfit` 与视觉验收（`build`）

```bash
python3 -B "$S" build --spec /app/work/deck-spec.json --index /app/work/material-index.json   --case /input/case.json --input /input --work /app/work --output /app/output
python3 -B /app/output/verify_pptx_deck.py /app/output /input
```

- **非阻断落盘 + 显式自纠闭环**：默认模式（不加 `--strict`）下始终产出 `.pptx`、真 PDF、逐页 PNG、`deck_contact_sheet.png`、`evidence-map.md/.csv`、`claim-source-map.json`（含 `quantity_audit`）、`page-audit.json`（含 `pdf_geometry_summary` 与 `bar_orientation_audit`）、`speaker-notes.md` 与 `result.json`（退出码 `0`）；若有缺图、页数偏差、未锚定数值或溢出，标准输出打印 `BUILD NEEDS_FIX` 与逐条 `[FIX]`。
- **标题/页脚零误伤 `fixfit`**：若 PyMuPDF 检出正文真实出界，自动最多 2 轮温和微调正文（严禁触碰 `idx == 0` 标题、页脚/页码占位符与母版继承字号，正文保底 `>= 13 pt`）。
- 逐条处理 `BUILD NEEDS_FIX` 并打开 `/app/output/deck_contact_sheet.png` 通览版面与数字，修订 `deck-spec.json` 重跑至 `BUILD PASS`（最多 2 轮），最后确认 `verify_pptx_deck.py` 通过（最小环境可加 `--no-preview`）。
