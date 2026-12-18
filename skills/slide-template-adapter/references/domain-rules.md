# 学术演示稿模板适配操作细节（v4.1.1）

## 1. 模式 A：已有源稿迁入目标模板（`starting_deck_rel` + `template_rel`）

- **零配置自动迁移 (`slides: []`)**：指定 `mode: "from_template"`、`starting_deck_rel` 与 `template_rel` 且 `slides` 留空时，引擎自动按原顺序映射源稿全部页面、自动对齐 `slide_count_target`、择优匹配目标版式并分配对象与讲稿。
- **显式版式与槽位映射**：按成稿顺序列出每个 `source_slide` 一次，可用 `master_index`、`layout_index`、`layout_name` 选版式，用 `slots: [{"shape_id": ..., "idx": ... | "box": [l, t, w, h]}]` 精细摆放，自由文本标题可用 `title_shape_id` 标明。
- **整页等比迁移 (`adapt_existing`)**：需要保留源页整体相对坐标、组合图与裁切位置时使用 `mode: "adapt_existing"`，可配 `layout_map`（页码字符串映射目标版式索引）。
- **窄画布越界收进与横幅避让**：目标模板尺寸变更导致继承占位符出界，或母版/版式上沿/下沿存在跨度 `>= 70%` 宽度且高度 `<= 20%` 的固定文字横幅时，引擎仅在新建页局部修正占位框，目标母版、版式与主题 XML 保持 100% 原样。
- **原生对象保真**：保留原生图表及内嵌 Excel 工作簿、合并单元格表格、图片裁切、组合图形、超链接与原稿演讲者备注；外链媒体或跨独立对象连接线需先在源稿嵌入或编组。

## 2. 模式 B：基于论文与数据套模板新建（仅 `template_rel`）

省略 `starting_deck_rel`，指定 `mode: "from_template"` 与 `template_rel`，逐页提供 `slide_number`、`narrative_role`、`title`、`bullets`、`speaker_notes`、`source_anchors` 及可选媒体（`image_rel`、`table`、`chart`、`pdf_crop` 四选一）。目标模板原生页脚与页码完整保留，且自动启用窄画布收进与横幅避让。

## 3. 依据锚定与非阻断交付策略

- `source_anchors` 支持 Markdown 章节标题、纯文本 `L3-L5`、PDF `Page 4` + `page: 4`、PPTX `Slide 2` + `slide: 2`。
- **默认模式（非 `--strict`）**：健康成稿（PPTX 可打开、回读通过、满足 `output_contract`）统一输出 `result.json["status"] == "completed"`；软性审阅提示（弱锚点、PDF 文本回读差异、缺本地预览等）透明记入 `validation.json["warnings"]` 与 `template-adaptation-audit.json`，绝不丢弃页面或将成稿误标 `partial`。
- **严格模式（`--strict`）**：用于自动化测试与对抗消融，将软性审阅告警升级为阻断错误。

## 4. 复查与 PyMuPDF PDF 几何审计

1. 自动识别 `output_contract` / `task.md` 指定的 `.pptx`/`.pdf` 命名与必需字段；自定义字段写入 `contract_fields`。
2. 输出 `template-adaptation-audit.json`、`slide-diff-ledger.json`、`page-audit.json`、`speaker-notes.md` 与 `verify_pptx_deck.py`。
3. 具备 LibreOffice 与 PyMuPDF 时，自动输出 `/app/work/before_after_diff.png`、`/app/output/deck_contact_sheet.png` 以及逐页 `pdf_geometry` 与 `pdf_geometry_summary`（检测渲染 PDF 文本-文本重叠、文本-图像重叠、页边界裁切与拥挤度），并在模式 A 检出文本裁切时执行局部 `refit`（仅在改善时采用）。
