---
name: academic-slide-editor
description: Targeted in-place academic PPTX editor with rich-text run & dynamic-field preservation, paragraph condensation/expansion, native table-cell & embedded chart-workbook sync, aspect-fit image/SVG replacement, slide delete & reorder, untouched-slide XML hash guard, safe missing notesSlide handling, automatic PDF figure cropping (figure_id), numeric provenance map (content_map.json), versioned rollback chain, strict allowed_files / open output_contract routing, and from_template deck building.
license: MIT
metadata:
  version: "10.1.1"
  compatibility: "Python 3.9+ with python-pptx, Pillow (optional PyMuPDF / LibreOffice)"
---

# 学术演示稿精准修订引擎（Academic Slide Editor v10.1.1）

> **首要动作**：始终直接调用挂载脚本 `scripts/ppt_engine.py`（通过 `weekly_cli` 或 `python3 -B`），**不要手写 `python-pptx` 脚本改写整册**。引擎已高内聚为 3 模块（`ooxml_core.py`/`deck_ops.py`/`ppt_engine.py`），自动编译 `/input/revision.json`、强制未改页 XML SHA-256 零漂移、同步更新图表与内嵌 `.xlsx`、自动跳过非 PDF 严格白名单场景的慢速渲染，并隔离审计产物。

## 两步极速闭环（立即执行）

```bash
# 第 1 步：自动盘点并应用修订（若输入含 revision.json 可直接省略 --spec/--index 一步成稿）
python3 -B /skills/weekly-skill/scripts/ppt_engine.py build \
  --case /input/case.json --input /input --work /app/work --output /app/output

# 第 2 步：独立核验（自动联查 /app/output 与 /app/work/audit_artifacts）
python3 -B /skills/weekly-skill/scripts/ppt_engine.py verify --output /app/output --work /app/work --input /input
```

- 当第 1 步输出 `BUILD PASS` 且第 2 步输出 `VERIFY PASS` 时**立即结束并简短回复**，无需手工重写或重复检查 PPTX。
- 若需精细多页补丁、换图、删页、重排或 `from_template` 新建整册，先跑 `init` 审读 `/app/work/corpus-digest.md`，编写 `/app/work/deck-spec.json` 后加 `--spec /app/work/deck-spec.json` 跑 `build`：
  ```bash
  python3 -B /skills/weekly-skill/scripts/ppt_engine.py init --case /input/case.json --input /input --work /app/work --output /app/output
  ```

## 核心原则与 `deck-spec.json` 速查
1. **原位精准修订 + 未改页零漂移**：优先在原对象用 `patches[]` 修改（跨 run 保字体/粗体/上下标/超链接/动态域）；未改页强制校验 XML SHA-256 不变；缺失 `notesSlide` 安全新建，`update_chart_point` / `chart` 递归兼容 `<p:grpSp>` 分组内图表。
2. **版本链 + 数值溯源**：自动产出 `starting_deck_backup.pptx`、`versions/v0..vK.pptx`、`change_log.md`、`reproduce.sh`、`content_map.json`、`template_integrity.json`；**封面禁印 `case_id` 或 `/input/` 路径**。
3. **严格 `allowed_files` 双模路由**：白名单非空时 `/app/output` 仅留允许文件，审计/版本链自动归档至 `/app/work/audit_artifacts/`；开放契约完整落盘并渲染 PDF/PNG 预览。

| 模式 / 操作 | 关键字段（详表见 [references/domain-rules.md](./references/domain-rules.md)） |
|---|---|
| **精准改字 (`replace_text`)** | `{"shape_id": 3, "old": "唯一完整短语", "new": "新值"}` |
| **段落扩缩 (`replace_paragraphs`)** | `{"shape_id": 3, "operation": "replace_paragraphs", "new": "段1\n段2"}` |
| **表格改格 (`replace_cell`)** | `{"shape_id": 4, "operation": "replace_cell", "cell": [2, 1], "old": "83%", "new": "85%"}` |
| **原位换图 (`replace_image`)** | `{"shape_id": 5, "operation": "replace_image", "image_rel": "fig2.png"}`（等比居中，支持 `.svg`） |
| **图表同步 (`chart` / `update_chart_point`)** | 页级 `chart`（CSV）或 `{"shape_id": 6, "operation": "update_chart_point", "category": "B", "series": "Rate", "old": "83%", "new": "85%"}` |
| **删页/补页/重排/讲稿** | `"action": "delete"` / `"append"`；顶层 `"slide_order": [1, 3, 2]`；省略 `speaker_notes` 默认保留原讲稿 |
| **模板新建 (`from_template`)** | `"template_rel"`, `"slides": [{"slide_number": 1, "title": "...", "bullets": [...], "figure_id": "fig_01", "source_anchors": [...]}]` |

*(核对 `slide-diff-ledger.json` 全部 `reopened_match: true`、`workbook_verified: true`，无 `<a:normAutofit>` 残留。)*

## 开放契约交付与边界说明
- **开放 `/app/output/` 产物**：`presentation.pptx`（匹配契约文件名）、`starting_deck_backup.pptx`、`versions/v0_start.pptx..vK.pptx`、`change_log.md`、`reproduce.sh`、`slide-diff-ledger.json`、`slide-diff-report.md`、`content_map.json`、`template_integrity.json`、`evidence-map.md/.csv`、`page-audit.json` 与 `result.json`。
- **严格 `allowed_files` 产物**：`/app/output/` 仅保留白名单文件，其余备份/版本链/审计文件隔离于 `/app/work/audit_artifacts/`，且无 PDF 需求时自动跳过慢速渲染。
- **图表与图片边界**：支持简单单绘图区分类图表与 `.xlsx` 双同步、原位等比居中换图（含 `.svg` 与旧裁切重置）；组合图/3D 特效图需人工复核并记入 `uncertainty`。
- **缺省依赖降级**：缺少 LibreOffice/PyMuPDF 时 PDF 预览、自动切图与几何审计自动降级并告警，不阻断原生 PPTX 修订。
- **核验即收口**：`build` 返回 `BUILD PASS` 且 `verify` 返回 `VERIFY PASS` 后直接简短汇报，禁止无故重跑或手工覆盖成稿。
- **只读输入边界**：严禁修改 `/input/` 下任何原稿、表格、图片或 `revision.json`，所有中间产物仅放 `/app/work/`。
- **反重复与一致性**：标题、要点与演讲备注避免三处原句照抄，保持数字、单位与结论跨页一致。
- **参考规范**：完整参数、补丁格式与样例见 [references/domain-rules.md](./references/domain-rules.md) 与 [assets/deck-spec-template.json](./assets/deck-spec-template.json)。
