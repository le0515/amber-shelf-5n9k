# Academic Slide Template Adapter (`slide-template-adapter` v10.0.0)

## 好任务
将既有学术汇报迁移到新会议或院校模板时，常见失效包括：未真正继承目标模板母版/版式/主题导致 `.rels` 或母版 XML 被篡改、宽屏 `16:9` 与 `4:3`/`3:2` 跨画幅迁移后图片拉伸畸变或内容压进页眉页脚、空占位符（幽灵框）与 `<a:normAutofit>` 残留、深浅主题文字对比度崩坏，以及图表退化为静态图片或丢失内嵌 Excel 数据。本 Skill 提供原生字节锁模板继承与端到端独立审计闭环。

## 好作品
- **三脚本高内聚结构**：
  - `scripts/template_migrate.py`：盘点目标模板画幅/深浅背景/版式与源稿对象；基于目标模板真继承成稿，自动清零模板样例页并保留 100% 母版/版式/主题字节一致；执行 `4:3↔16:9↔3:2` 非侵入式 2D 安全边距映射与图片等比防畸变缩放；按目标背景亮度自动修复 WCAG < 3.0 对比度；原生迁移可编辑表格、原生图表+同步 `.xlsx` 工作簿与讲稿；清理全部空幽灵占位符并剥离 `<a:normAutofit>`/`<a:spAutoFit>`。
  - `scripts/adapt_qa.py`：独立核验母版/版式/主题/`.rels` 字节一致、零 autofit、零空占位符、页数与科学数值 100% 保留、图表 XML 与内嵌工作簿双一致，以及非阻断 LibreOffice+PyMuPDF 渲染 PDF 检查。
  - `scripts/adapt_cli.py`：`inspect` / `adapt` / `verify` 三步闭环，落盘 `versions/` 回退链与 `reproduce.sh`，按 `case.json["output_contract"]` 洁净输出并实算 `all_present`。
- **适用边界**：依赖 `python-pptx`、`lxml`、`openpyxl`；无 LibreOffice/PyMuPDF 时优雅降级不阻断成稿。

## 好效果
- 已在多组跨画幅（`16:9 → 4:3`、`16:9 → 3:2`）、深浅主题、含原生表格/原生图表+工作簿/图片/讲稿与空页脚占位符的合成测试样例上，通过全部 5 组单元测试与 `examples/minimal-demo/run_demo.py` 端到端闭环验证：母版/版式/主题字节 100% 无改、零空占位符、零 autofit、图表工作簿双一致、数值 100% 保留。
- 限制说明：不对源稿缺失的数据或页面进行臆造；无 LibreOffice 的极简环境跳过渲染预览并如实记录。
