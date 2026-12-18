# 学术演示稿模板适配引擎（`slide-template-adapter` v5.0.0）

## 好任务
研究者需要将已有组会稿迁入新的会议或机构模板（常伴随 4:3 ↔ 16:9 或窄画布尺寸变化、超大固定页眉/页脚横幅与文字越框），或直接依据论文、数据表和实验原图套用目标模板新建演示稿。核心挑战在于既要严格继承目标母版与主题 XML、确保图文零出界零页眉页脚遮挡，又要 100% 保留原生图表（含内嵌工作簿）、合并单元格表格、图片裁切、组合图形、超链接与原有讲稿。

## 好作品
本 Skill 采用 `init → build + verify` 闭环（入口 [SKILL.md](SKILL.md)，操作细节见 [references/domain-rules.md](references/domain-rules.md)），v5.0.0 在高精度双模式模板适配引擎基础上完成四项关键升级：
1. **真 PDF 整行页眉/页脚词框实测与防子串误判验真**：具备 LibreOffice 与 PyMuPDF 时，自动渲染空白目标版式并按词级边界框实测母版/版式固定页眉与页脚的真实渲染高度（精准捕获大字号换行溢出 XML 框的超大页眉），在新建页局部预留实测安全带；成稿后逐页按区域整行验真（严格拒绝正文子串误匹配与跨行碰撞），在 `--no-preview`/`--skip-preview` 或无预览容器下平滑回退至 XML 几何测量。
2. **单次渲染后安全字号微调（带严格回退保护）**：初次构建与 PDF 渲染后，逐框实测标题、正文与表头的 PDF 字形边界框相对容器边界的溢出量；若检出越框且对象未锁定（`lock_size_ids`），执行**至多一次**有界降字号微调（严守 `>= 16pt` 标题 / `>= 11pt` 正文 / `>= 9.5pt` 表头安全下限），重渲染复测仅在溢出严格下降且无新增图文碰撞、无底线突破与页眉页脚零退化时采用，否则干净回退初稿并将建议写入 `warnings[]`。
3. **双模式全场景与零自毁交付**：完整覆盖模式 A（`slides: []` 零配置全册自动迁移、显式 `slots`/`box` 与 `adapt_existing` 等比缩放）与模式 B（论文/CSV/原图套模板新建），严格隔离结构性错误与软告警，零页面暂缓，健康成稿统一输出 `result.json["status"] == "completed"`。
4. **全链路审计与视觉对比**：输出 `before_after_diff.png`、`deck_contact_sheet.png`、`template-adaptation-audit.json` 与 `page-audit.json`（完整记录 `template_xml_changed == []`、`edge_band_probe`、`edge_text_verification`、`micro_refit` 与 `pdf_geometry_summary`）。

## 好效果
- **全量回归与对抗消融**：离线单元测试覆盖 4:3 ↔ 16:9、窄画布/竖版越界收进、真 PDF 超大页眉词框实测与 XML 回退、整行页眉页脚防子串误判验真、单次字号微调接受与严格回退、字体下限与锁定保护、原生图表工作簿/合并表/图片裁切/组合图形/超链接/讲稿回读、模式 B 新建及严格模式消融探针，100% 通过。
- **真实 LibreOffice + PyMuPDF 端到端实测**：在临时靶场完成含超大溢出页眉模板与溢出长标题/正文/表头的真实渲染全流程验证，实测捕获溢出页眉、单次微调消除越框、整行页眉页脚验真通过、`result.json["status"] == "completed"` 且 `preflight_skill.py` 零错误零警告通过。
