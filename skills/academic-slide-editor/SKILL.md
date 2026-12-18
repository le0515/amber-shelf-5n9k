---
name: academic-slide-editor
description: Targeted in-place academic PPTX editor with rich-text run & dynamic-field preservation, flexible title/bullet/paragraph updates, table-cell & surgical category chart point/workbook sync, opt-in single-label collision nudge, aspect-fit image replacement, untouched-slide XML guard, non-blocking before/after PDF pixel-diff & occluded-edit detection, PyMuPDF PDF geometry audit, plus clean from_template creation.
license: MIT
metadata:
  version: "5.0.0"
  compatibility: "Python 3.9+ with python-pptx, Pillow (optional PyMuPDF / LibreOffice)"
---

# 学术演示稿精准修订引擎（Academic Slide Editor v5.0）

> 预算护栏：**64 请求 / 900 秒 / 16,384 tokens**。两命令闭环：**原稿盘点 (`init`) → 编写局部修订规格 (`deck-spec.json`) → 原位构建、像素差分与几何验收 (`build`)**；完整 JSON 样例见 [assets/deck-spec-template.json](./assets/deck-spec-template.json)，字段字典见 [references/domain-rules.md](./references/domain-rules.md)。

## 核心原则
1. **原位精准修订 + 未改页零漂移**：定点更新原对象（保留字体、加粗、上下标、超链接、动态页码域与手动换行）；未列入 `slides[]` 的页面保持 XML/图片/图表 SHA-256 与讲稿 100% 不变，并自动保存 `starting_deck_backup.pptx`。
2. **绝不因软告警丢弃修订**：有效修订忠实落盘，弱锚点、超轴限值与像素/遮挡提示仅记入 `warnings[]`（`anchor_status: "unverified_warning"`），绝不将有效成稿降级为 `partial`。
3. **保存后二次回读验真**：重新打开成稿校验未改页 XML 哈希、已改对象（`reopened_match`）、图表 `<c:numCache>` 与内嵌 `.xlsx` 双向一致（`workbook_verified`）及未改部件零漂移。
4. **双模式与弹性修订**：支持修订/追加已有稿（`mode: "edit_existing"` + `action: "append"`）及套模板新建（`mode: "from_template"`）；既支持页级 `title` / `bullets[]`（自动定位正文框并支持增删条数保留原样式），也支持按整数 `shape_id` 的外科级 `patches[]`。

## 第 1 步：盘点原稿与对象编号（`init`）

```bash
S=/skills/weekly-skill/scripts/ppt_engine.py
python3 -B "$S" init --case /input/case.json --input /input --work /app/work --output /app/output
cp /app/work/deck-spec.starter.json /app/work/deck-spec.json
```

仅首次复制草稿。阅读 `/app/work/corpus-digest.md` 与 `/app/work/pptx-inventory.json`，核对整数 `shape_id`、表格 0 起算 `cells` 坐标与原生图表 `labels`/`series`，交叉检查同一数值是否在标题、表格、图表与讲稿中同步联动。

## 第 2 步：编写 `deck-spec.json`
- **模式 A（`mode: "edit_existing"`，`starting_deck_rel` 填原稿）**：`slides[]` 仅列待修改或追加页（页码从 1 起），每页写 `slide_number`、`edit_reason`、`source_anchors[]` 及下列任一修订方式：
  - **高阶页级修订**：直接写 `title`（自动适配原生标题或顶层自由标题框）、`bullets[]`（自动定位主正文框，支持等长/精简/增补条数并保留字号与样式）、`speaker_notes`（省略则默认保留原讲稿）；
  - **外科级 `patches[]`（按 `shape_id` 定点改）**：
    - `replace_text`（默认）：跨 run 替换 `old -> new`，保留局部粗体/超链接/动态域；
    - `replace_paragraphs`：传完整 `old` 与 `\n` 分行 `new` 原位精简多段；
    - `replace_cell`：按 0 起算 `cell: [r, c]` 修改表格单元格；
    - `replace_image`：原框等比居中换图（裁切图显式加 `"reset_crop": true`）；
    - `update_chart_point`：柱/条/折线图单点更新（`series`, `category`, `old`, `new`），拦截重复分类并同步 `<c:numCache>` 与内嵌 `.xlsx`（整表重刷仍可用页级 `chart` + `source_rel`）；
    - `nudge_chart_label`（可选 opt-in）：仅对单点写 `<c:dLbl>` 位移（`position`/`dx`/`dy`），不动工作簿与其余页。
  - **末尾补页**：设 `"action": "append"` 并连续编号；**无原稿新建**：设 `mode: "from_template"` + `template_rel`。

## 第 3 步：构建、像素差分与几何验收（`build`）

```bash
python3 -B "$S" build --spec /app/work/deck-spec.json --index /app/work/material-index.json   --case /input/case.json --input /input --work /app/work --output /app/output
python3 -B /app/output/verify_pptx_deck.py /app/output /input
```

1. **修订台账**：核查 `slide-diff-report.md`、`slide-diff-ledger.json`（全部 `reopened_match: true`、`workbook_verified: true`）与 `starting_deck_backup.pptx`。
2. **非阻断前后像素差分与 PDF 几何审计**：具备 LibreOffice 与 PyMuPDF 时输出 `/app/work/before_after_diff.png`、`/app/output/deck_contact_sheet.png`、`page-audit.json["render_diff_audit"]`（核验未改页 0 像素变化并检测被遮挡隐形替换）与 `pdf_geometry_summary`（仅写 `warnings[]`，绝不阻断交付）。
3. 核对 `output_contract` 命名、`result.json["status"] == "completed"` 与 `verify_pptx_deck.py` 返回 `VERIFY PASS`（最小环境可加 `--no-preview`）。
