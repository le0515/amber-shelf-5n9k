# 论文转学术 PPT 引擎（`paper-to-slides-architect` v5.0.0）

将科研论文（PDF/Markdown/DOCX）、定量数据表（CSV/TSV）与实验原图转化为面向指定听众、时长和母版约束的可编辑学术 PPT。

## 核心能力（v5.0.0）
- **完整复合单位数量解析与非阻断审计**：完整识别带空格、换行、比较符、正负号与指数的科学复合单位（如 `mA cm⁻²`、`mg L⁻¹`、`1.20e-3 V`、`1.5 × 10⁻³ mol L⁻¹`、`<0.50 mg/L`、`-10.50 mV`），防范分子截断与指数误读；所有软审计结果写入 `warnings[]` 与 `claim-source-map.json["quantity_audit"]`，绝不阻断交付或降级为 `partial`。
- **原生柱/条形图负值朝向修复与工作簿/XML 一致性校验**：显式写入 `invert_if_negative = False`（`<c:invertIfNegative val="0"/>`）与值轴 `<c:crosses val="autoZero"/>`，防止 LibreOffice 将负值柱误画到正侧；构建后双向核验内嵌 `.xlsx` 与图表 XML `<c:numCache>` 数值一致，并在 PyMuPDF 矢量审计中实测正负柱朝向。
- **高信噪比学术视觉组件与母版隔离**：顶部 `kpi_cards` 指标条、左右双栏切换（`media_side`）、比例归一化原生表格、自动发现 PDF 裁片（`pdf_crop`）、结构化 `speaker_notes` 与非阻断 CI/讲稿一致性审计。
- **PyMuPDF 渲染后 PDF 几何审计与安全 `fixfit`**：配合 LibreOffice 与 PyMuPDF 实测渲染 PDF 的文本重叠、图文碰撞、边缘裁切与拥挤度（输出至 `page-audit.json`），并对正文出界执行标题/页脚零误伤 2 轮微调（`>= 13 pt`）。

## 依赖与本地验证
需要 Python 3.9+、`python-pptx`、`Pillow`（可选 LibreOffice 与 PyMuPDF 用于真 PDF 渲染、联图和几何审计）。详见 [SKILL.md](SKILL.md) 与 [references/domain-rules.md](references/domain-rules.md)。

```bash
python3 -B -m unittest discover -s tests -v
python3 -B benchmarks/run_ablation.py
```

`assets/deck-spec-template.json` 为合成接口样例，真实任务请由 `init` 盘点生成草稿后再填充。数字与几何核对覆盖可解析数值、复合单位、置信区间及渲染外框，复杂公式、OCR 与科学结论强度仍须研究者复核。
