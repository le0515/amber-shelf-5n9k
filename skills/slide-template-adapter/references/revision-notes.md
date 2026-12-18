# 模板适配引擎演进记录（v4.1.0）

## 4.1.0
- 彻底消除因软性提示（如缺 `narrative_role`/讲稿、PDF 文本回读提示、弱锚点、缺本地预览）触发的状态降级（`partial` / 冗余待复核前缀）与页面暂缓；健康迁移与新建统一交付 `result.json["status"] == "completed"`。
- 优化 `slides: []` 零配置整册自动迁移：自动同步 `slide_count_target` 为源稿页数，零误报页数冲突。
- 强化模式 B（论文/数据套模板新建）：同步接入窄画布越界收进与上下沿横幅避让，同时保护模板原生页脚与页码。
- 新增 PyMuPDF 渲染后 PDF 几何审计（逐行文本重叠、文本-前景图碰撞、页边界裁切与拥挤度），同步写入 `page-audit.json` 与 `template-adaptation-audit.json`；支持 Windows/Linux 自动定位 LibreOffice 与 `output_contract` / `task.md` 文件名自动对齐。

## 3.3.x 基线能力（完整保留）
- 模板页幅变更越界占位符局部成组收进（`fit_inherited_slots`）、上/下沿宽幅固定文字横幅自动留白（`_text_bands`）、`from_template` 与 `adapt_existing` 双布局策略、原生图表内嵌工作簿/合并表/图片裁切/组合图形/超链接/讲稿保真及 PDF 文本回读局部 `refit`。
