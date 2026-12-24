# 学术演示稿模板适配引擎（`slide-template-adapter` v10.1.0）

## 好任务
研究者需要将已有演示稿批量迁入会议或机构指定模板（4:3 ↔ 16:9 画布比例变化、深浅主题切换、固定页眉/页脚横幅、文字越框、静默 autofit 缩字与图片畸变），或直接基于论文 PDF、数据表与实验图套用目标模板新建整册演示稿。

## 好作品
本 Skill 采用 `init → deck-spec.json → build + verify` 确定性闭环（入口 [SKILL.md](SKILL.md)，完整规则与字段见 [references/domain-rules.md](references/domain-rules.md)），高内聚为 3 个核心模块：`scripts/ooxml_core.py`、`scripts/adapter_ops.py` 与 `scripts/ppt_engine.py`：
1. **字节级母版锁定 + 严格遵守 `output_contract["layouts"]` + 空页脚留空保护**：封面/图文智能选版与混合占位符继承清幽灵框；当 `case.json["output_contract"]["layouts"]` 或 `spec["layouts"]` 指定 0-based 版式索引时精确绑定；默认保留合法空页脚占位符不被误填充；自动剥离 `<a:normAutofit>`/`<a:spAutoFit>`，核验 `template_xml_changed == []`。
2. **2D 页眉避让、WCAG 对比度自适应与单次防回退微调**：覆盖文本框、卡片/组合、背景图 `blipFill`、母版 `txStyles` 与透明表单元格（仅 WCAG `< 3.0` 翻色）；保留原生图表与 `.xlsx`（负值柱安全）、合并表、裁切图、`.svg`、旋转 PDF 裁图、内部超链接与讲稿。
3. **双模式全覆盖 + 严格 `allowed_files` 双模路由**：完整保留 Mode A（有原稿迁移）与 Mode B（无原稿套模板新建），配备自动论文切图（`figure_id`）、`content_map.json`、`template_integrity.json` 与版本链；严格白名单模式下仅向输出目录写入白名单文件。

## 好效果
- **离线单元与回归验证**：在本目录执行 `python -B -m unittest discover -s tests -v`（覆盖封面选版、3 对象入 2 占位符零幽灵框、严格 `output_contract["layouts"]` 绑定、空页脚留空保护、深色模板透明表翻色、高页眉避让、autofit 剥离、严格 `allowed_files` 路由、双模式新建与原生图表工作簿同步）。
- **适用边界**：需要标准可打开的 `.pptx` 模板；缺少 LibreOffice/PyMuPDF 时渲染预览、自动 PDF 切图与 PDF 几何审计自动平滑降级为 XML 探测并如实告警。
