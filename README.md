# Bohrium Research Skills

九个可独立使用的科研工具，版本 v4.1.1。每个目录包含使用说明、源码、示例、测试及许可。

| 编号 | 使用说明 | 本次改动 |
| --- | --- | --- |
| 01 | [科研数据清洗与处理](skills/scientific-data-cleaner/SKILL.md) | 预解析各列哨兵码，保留含区间或 ± 的数值和原单位。缺失或含哨兵码的主键不参与合并。 |
| 02 | [统计分析与结果解读](skills/statistical-analysis-interpreter/SKILL.md) | 配对 t 检验增加双侧 Wilcoxon 敏感性结果，单独报告零差值。主检验与多重校正口径保持一致。 |
| 03 | [科研数据可视化](skills/research-data-visualizer/SKILL.md) | 各图型统一按列处理缺失码并保留零值类别。热图复用已解析数据，散点图注分组列出样本量和拟合结果。 |
| 04 | [科研多步骤数据分析](skills/multistep-scientific-data-analysis/SKILL.md) | 复用列统计生成方案，排除唯一编号和单样本分组。宽表预选 16 列时保留目标列，区分真实零值与极小概率。 |
| 05 | [科研绘图·系列图素材与风格统一](skills/figure-series-style-unifier/SKILL.md) | 继承嵌套素材和阶段映射。按完整相对路径区分同名素材，缺图时核查要求的素材数量。 |
| 06 | [科研绘图·文字修正与中英双语排版](skills/figure-text-bilingual-fixer/SKILL.md) | 分批改字时只处理选中的标签。区分中英双语行序和换行，修复时保留尚未编辑的标签。 |
| 08 | [论文转学术 PPT](skills/paper-to-slides-architect/SKILL.md) | 按 PDF 显示方向定位旋转页原图。每页一次读取图片信息，避免重复扫描。 |
| 09 | [学术 PPT 生成与编辑](skills/academic-slide-editor/SKILL.md) | 依次应用同一文本框或单元格的多次修改，回读时核对最终值，保留操作记录。 |
| 10 | [学术 PPT 模板与格式适配](skills/slide-template-adapter/SKILL.md) | 在空白版式自动布局时给模板横幅预留空间，手工指定的坐标保持不变。 |

## 本地验证

进入对应目录，按 SKILL.md 准备依赖。以下命令分别运行单元测试和合成数据检查。

```bash
python -B -m unittest discover -s tests -v
python -B benchmarks/run_ablation.py
```

测试数据和合成案例仅用于回归验证。每个工具的授权条款见对应的 LICENSE.txt。
