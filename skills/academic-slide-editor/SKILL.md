---
name: academic-slide-editor
description: Targeted in-place academic PPTX editor with rich-text run & dynamic-field preservation, paragraph condensation, native table-cell & embedded chart-workbook synchronization, aspect-fit image replacement, untouched-slide XML hash guard, backup preservation, before/after visual diff & PyMuPDF post-render PDF geometry audit, plus clean from_template slide creation/appending.
license: MIT
metadata:
  version: "4.1.1"
  compatibility: "Python 3.9+ with python-pptx, Pillow (optional PyMuPDF / LibreOffice)"
---

# 学术 PPT 编辑

预算为 64 次请求、900 秒，每次最多 16,384 tokens。字段详见 [领域规则](./references/domain-rules.md)。

## 1. 定位要改的页和对象

```bash
S=/skills/weekly-skill/scripts/ppt_engine.py
python3 -B "$S" init --case /input/case.json --input /input --work /app/work --output /app/output
test -f /app/work/deck-spec.json || cp /app/work/deck-spec.starter.json /app/work/deck-spec.json
```

阅读 `/app/work/corpus-digest.md` 中的工单及 `pptx-inventory.json`。记录 `objects[].id` 对应的整数 `shape_id`、表格 `cells` 和图表 `labels`、`series`。同一数值可能出现在标题、正文、表格、图表和讲稿中，逐处比对修订要求。

## 2. 编写 `deck-spec.json`

### 修改原稿或末尾补页

`mode` 设为 `edit_existing`。`starting_deck_rel` 相对 `/input/`，`slides` 只列改动页，页码从 1 起。`slide_count_target` 是成稿总页数。见[完整模板](./assets/deck-spec-template.json)。

```json
{
  "case_id": "EDIT_01",
  "mode": "edit_existing",
  "starting_deck_rel": "starting.pptx",
  "output_pptx_name": "revised_deck.pptx",
  "slide_count_target": 3,
  "slides": [
    {
      "slide_number": 1,
      "edit_reason": "同步复核后的基线回收率并替换高清原图",
      "patches": [
        {"shape_id": 3, "old": "91.2%", "new": "93.6%"},
        {"shape_id": 5, "operation": "replace_image", "image_rel": "revision.png"}
      ],
      "source_anchors": [
        {"source_rel": "source.md", "locator": "Update", "quote": "Recovery 93.6% at baseline."}
      ]
    },
    {
      "slide_number": 2,
      "edit_reason": "同步更新第 2 页表格与柱状图产率数据",
      "patches": [
        {"shape_id": 4, "operation": "replace_cell", "cell": [2, 1], "old": "83%", "new": "85%"}
      ],
      "chart": {
        "shape_id": 6,
        "expected_labels": ["A", "B"],
        "source_rel": "chart.csv",
        "category": "Method",
        "series": ["Rate"]
      }
    }
  ],
  "contract_fields": {}
}
```

优先在原对象上改动，保留字体、粗体、上下标、超链接、动态域和手动换行。同一文本框或单元格支持多条补丁，按数组顺序执行，每条 `old` 按前次修改后的内容填写。为修订提供 `source_anchors`。无法逐字验证时，保留合法修订并检查 `warnings` 与 `claim-source-map.json` 的 `unverified_warning`。

| 操作 | 字段和限制 |
|---|---|
| `replace_text` | `patches` 默认操作。用能唯一定位的完整短语或数值作 `old`，`new` 不跨段落、动态域或手动换行。 |
| `replace_paragraphs` | `old` 为整框原文，`new` 用 `段1\n段2` 表示保留的段落。按原层级缩减，不能增加段数。 |
| `replace_cell` | `cell` 为从 0 开始的行列号，合并格选左上角。 |
| `replace_image` | `image_rel` 指向新图，在原框内等比居中。原图有裁剪时先确认需要重置，再加 `"reset_crop": true`。 |
| 页级 `chart` | 按示例填写对象、原分类和数据列，同步图表缓存及内嵌工作簿。要求变更轴或分类时使用 `allow_axis_change` 或 `allow_category_change`。 |
| `action` 设为 `append` | 从原稿页数加 1 连续编号，填 `layout_index`、`title`、`bullets`、`speaker_notes`。原稿页省略 `speaker_notes` 则保留讲稿。 |

### 用材料和模板新建

设 `"mode": "from_template"` 和 `template_rel`，省略 `starting_deck_rel`。逐页填写 `slide_number`、`layout_index`、`narrative_role`、`title`、`bullets`、`speaker_notes`、`source_anchors`，按需选用 `table`、`chart`、`image_rel` 或 `pdf_crop`。

## 3. 构建并回读

```bash
S=/skills/weekly-skill/scripts/ppt_engine.py
python3 -B "$S" build --spec /app/work/deck-spec.json --index /app/work/material-index.json \
  --case /input/case.json --input /input --work /app/work --output /app/output
python3 -B /app/output/verify_pptx_deck.py /app/output /input
```

1. 修订原稿时检查 `starting_deck_backup.pptx`、`slide-diff-report.md` 和 `slide-diff-ledger.json`。确认未改页 XML、图片、图表哈希及讲稿未变。已改对象应有 `reopened_match: true`，图表还需 `workbook_verified: true`。连续修改时逐步核对中间值，末次结果以重开文件为准。
2. 若有 LibreOffice 与 PyMuPDF，查看 `/app/work/before_after_diff.png`、`/app/output/deck_contact_sheet.png` 和 `page-audit.json` 的 `pdf_geometry`、`pdf_geometry_summary`。核对字体、图例、裁切、重叠和未改页偏移。几何告警供复查。
3. 按 `task.md` 与 `output_contract` 核对 PPTX 和要求的 PDF 名称、`result.json` 必需字段、修订摘要及 `contract_fields`。检查 `validation.json` 和 `VERIFY PASS`，确认有效成稿的 `status` 为 `completed`。
