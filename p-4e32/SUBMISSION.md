# Academic Slide Editor (`academic-slide-editor` v10.0.0)

## 好任务
科研汇报多轮修订中，最常见的故障不是“改不进去”，而是改一页时顺手破坏母版和未改页 XML、跨 Run 替换丢失粗体/颜色/动态页码、改了正文却漏改表格/讲稿、改了图表显示缓存却忘了同步内嵌 Excel 工作簿导致右键“编辑数据”露出旧数字，以及残留 `<a:normAutofit>` 引起静默缩字。本 Skill 通过 OOXML 级外科微创编辑与独立验真闭环，确保改目标页精准同步、未改页字节级零漂移。

## 好作品
- **三脚本高内聚结构**：
  - `scripts/ooxml_surgical.py`：深度盘点每页原始 XML SHA-256、形状/表格/图表缓存+内嵌 `.xlsx` 与讲稿；支持跨 Run 富文本原位替换、表格原样式改格、图表 XML+内嵌 `.xlsx` 双同步、讲稿同步更新、删页/重排，以及基于母版的新建演示稿与空占位符/autofit 清理。
  - `scripts/deck_qa.py`：独立核验未改页与母版/版式/主题 XML SHA-256 零漂移、图表 XML 与 `.xlsx` 数值一致、无 autofit 与封面防泄露、科学数值溯源 `content_map.json` 及非阻断 LibreOffice+PyMuPDF 渲染自检。
  - `scripts/deck_cli.py`：`inspect` / `apply` / `verify` 三步闭环，自动落盘 `versions/` 回退链、`change_log.md`、`reproduce.sh`，按 `case.json["output_contract"]` 洁净交付并实算 `all_present`。
- **适用边界**：依赖 `lxml`、`openpyxl`、`python-pptx`；LibreOffice/PyMuPDF 缺失时优雅降级不阻断成稿。

## 好效果
- 已在合成多页含跨 Run 富文本、原生表格、原生图表+内嵌 `.xlsx` 工作簿与演讲备注的测试演示稿上，通过全部 5 组单元测试与 `examples/minimal-demo/run_demo.py` 端到端闭环验证：未改页 XML SHA-256 100% 零漂移、图表 XML 与内嵌工作簿数值 100% 双同步、表格与讲稿联动准确、严守严格与开放两种输出契约。
- 限制说明：不对位图中的曲线凭空取数；无 LibreOffice 的极简容器下仅执行 OOXML 结构与数值核验。
