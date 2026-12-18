# 学术演示稿模板适配引擎（`slide-template-adapter` v4.1.1）

## 好任务
研究者需要将已有组会稿迁入新的会议或机构模板（常伴随 4:3 ↔ 16:9 或窄画布尺寸变化与固定页眉/页脚横幅），或直接依据论文、数据表和实验原图套用目标模板新建演示稿。核心挑战在于既要严格继承目标母版与主题 XML、确保图文零出界零横幅遮挡，又要 100% 保留原生图表（含内嵌工作簿）、合并单元格表格、图片裁切、组合图形、超链接与原有讲稿。

## 好作品
本 Skill 采用 `init → build + verify` 闭环（入口 [SKILL.md](SKILL.md)，操作细节见 [references/domain-rules.md](references/domain-rules.md)），v4.1.0 在高精度模板迁移引擎基础上完成四项关键升级：
1. **双模式全场景覆盖**：
   - **模式 A（源稿迁入模板）**：支持 `slides: []` 零配置全册自动迁移（自动对齐 `slide_count_target` 与目标版式）、显式 `slots`（`idx` 或归一化 `box`）精细重排，以及 `adapt_existing` 整页等比缩放；
   - **模式 B（论文/数据套模板新建）**：省略 `starting_deck_rel` 直接基于论文、CSV 图表/表格和实验原图套用 `template_rel` 新建，保留模板原生页脚与页码，并同步享有窄画布收进与横幅避让保护。
2. **窄画布越界收进与横幅避让**：完整保留经实测验证的 `fit_inherited_slots` 与 `_text_bands` 几何引擎，不修改目标母版/版式/主题 XML，将越界占位框仅在新建页局部收进画布并为上/下沿宽幅文字横幅留出实测安全带，实现图片 0 英寸出界与 0 横幅遮挡。
3. **彻底消除误阻断与状态误降级**：清晰隔离真实结构性错误（缺源文件/模板、非法源页码、模板 XML 篡改、PPTX 损坏、契约必需文件缺失）与软性审阅提示（弱锚点、PDF 文本回读提示、缺本地预览等），健康成稿统一输出 `result.json["status"] == "completed"` 与清晰客观的适配摘要。
4. **PyMuPDF 渲染后 PDF 几何审计与视觉对比**：接入 LibreOffice + PyMuPDF 实测每页渲染文本块与前景图碰撞及页边界裁切，将 `pdf_geometry` 与 `pdf_geometry_summary` 同步写入 `page-audit.json` 与 `template-adaptation-audit.json`，并输出 `before_after_diff.png` 与 `deck_contact_sheet.png`。

## 好效果
- **全量回归与对抗消融**：离线单元测试覆盖 4:3 ↔ 16:9、窄画布/竖版越界收进、上下沿横幅避让、`slides: []` 零配置迁移、原生图表工作簿/合并表/图片裁切/组合图形/超链接/讲稿回读、模式 B 论文套模板新建、PyMuPDF 真实 PDF 几何审计及严格模式消融探针，100% 通过。
- **真实渲染端到端实测**：在临时靶场完成真实 LibreOffice 导出 PDF + PyMuPDF 几何审计 + 前后对照图/联图生成，`result.json["status"] == "completed"` 且 `preflight_skill.py` 零错误零警告通过。
