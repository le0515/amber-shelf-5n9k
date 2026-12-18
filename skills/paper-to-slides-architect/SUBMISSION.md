# 论文转学术 PPT 引擎（`paper-to-slides-architect` v5.0.0）

## 好任务
将长篇学术论文（PDF/Markdown/DOCX）、定量数据表（CSV/TSV）与实验原图转化为面向指定听众、页数和汇报时长的可编辑学术 PPT，是科研组会、学术会议与答辩中的高频刚需。通用 Agent 常出现文字墙堆砌、复合单位截断（将 `mA cm⁻²` 截为 `mA` 或把指数误读为独立数值）、负值柱状图在 LibreOffice 方向错乱、破坏母版样式以及因软告警阻断交付等问题。本 Skill 提供「全量盘点 → 循证编排 → 非阻断渲染与几何审计 → 独立验真」的端到端确定性流水线。

## 好作品
本 Skill 采用 `init → build + verify` 闭环（入口 [SKILL.md](SKILL.md)，完整字段与规则见 [references/domain-rules.md](references/domain-rules.md)），v5.0.0 在非阻断循证与 PyMuPDF 几何审计架构上完成关键升级：
1. **完整复合单位数量解析与非阻断审计**：升级 `evidence.py` 将带空格、换行、比较符、符号与指数的复合单位（`mA cm⁻²`、`mg L⁻¹`、`1.20e-3 V`、`1.5 × 10⁻³ mol L⁻¹`、`<0.50 mg/L`、`-10.50 mV`）整体解析为 `(comparator, number, full_unit)`，防止分子截断与指数误判；结果以非阻断 `quantity_audit` 与 `warnings[]` 输出，默认模式绝不降级 `status`。
2. **原生柱/条形图负值朝向修复与工作簿/XML 双向验真**：在 `native_deck.py` 显式设置 `invert_if_negative = False`（`<c:invertIfNegative val="0"/>`）与值轴 `<c:crosses val="autoZero"/>`，构建后核验内嵌 `.xlsx` 与图表 `<c:numCache>` 数值一致，并在 PyMuPDF PDF 矢量审计中自动验证正负柱相对于零基线的朝向与比例。
3. **母版隔离与高信噪比视觉组件**：逐页隔离 KPI 卡片、媒体、页脚与讲稿异常；支持顶部 `kpi_cards`、左右双栏 `media_side`、比例归一化原生表格、自动发现 `pdf_crop`、结构化讲稿、`usable_seconds` 控时及非阻断 CI/讲稿一致性审计。
4. **PyMuPDF 渲染后 PDF 几何审计 + 安全 `fixfit`**：实测渲染 PDF 每页的真实文本块与前景图边界，检出重叠、裁切与拥挤溢出（写入 `page-audit.json`），并对正文出界执行标题/页脚零误伤 2 轮微调；无 LibreOffice/PyMuPDF 时优雅降级。

## 好效果
- **全离线回归与消融**：所有单元测试（覆盖复合单位解析与防截断、负值柱状图 `invertIfNegative=0`/`autoZero` 与工作簿/XML 一致性、逐页隔离、非阻断 CI/讲稿审计、PyMuPDF PDF 几何与柱向审计、安全 `fixfit` 与端到端契约对齐）与 8 项消融探针 100% 通过。
- **真实 LibreOffice + PyMuPDF 端到端实测**：在临时靶场完成含正负值原生柱状图与复合单位的真实 `init → build → verify` 全流程，验证真 PDF 正负柱零基线朝向正确、`status == "completed"` 且 `preflight_skill.py` 零错误零警告通过。
- **适用边界**：技术检查仅核验文件可打开性、几何边界与来源溯源，不替代同行评审对科学有效性的判断。
