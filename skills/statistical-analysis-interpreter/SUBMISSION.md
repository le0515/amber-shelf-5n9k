# 科研统计分析与结果解读（v5.0.0）

## 好任务

把工单写成可回答的统计问题，明确观测单位、主要结局、对照方向、研究设计和可解释范围，并把每个判断连回分析编号、原始数据分母和工单的 `output_contract`。

## 好作品

基于 CSV/TSV/JSON 与只读 SQLite 自动完成 Shapiro-Wilk 正态性、Levene 方差齐性及 Breusch-Pagan 异方差诊断，提供免疫 $10^{11}$–$4\times 10^{15}$ 大常数平移的共享 Decimal 枢轴统计引擎，双轨报告参数与非参数检验、2×2 Newcombe-Wilson 风险差 95% CI、配对符号检验非平局分母 `n_nonzero` Clopper-Pearson Beta 95% CI、效应量（Hedges' $g$/Cohen's $d$/rank-biserial $r$/Cramér's $V$/$R^2$）与 95% 置信区间、Holm-Bonferroni 与 Benjamini-Hochberg 多重比较校正，以及 IQR 与 $n\le 200$ 逐单元/整对留一敏感性审计。

- 对照 `sample-accounting.csv` 核对源行数、剔除行、缺失字段与独立分析单元。
- 阅读 `statistical-report.md`、`statistical-results.csv` 与 `statistical-assumptions-and-sensitivity.csv`，核实效应量、区间与原始/校正 $p$ 值。
- 支持 `file_map` 与 `contract_fields` 无缝满足自定义交付契约，并通过 `verify_delivery.py --with-domain` 与 `reproduce_stats.py` 独立复核。

## 好效果

叙述性因果/来源措辞提醒与局部次要分析缺口进入 `warnings[]` 与 `uncertainty[]`，不误判主分析成功的交付为 `partial`；显式声明 `compare_snapshot` 失配、缺失必交件或零有效分析时则如实标记 `partial`。

[合成示例](examples/minimal-demo/README.md)可在本地复现完整的初始化、分析、诊断出图与独立验收闭环。

## 边界与验收

副本初筛按列名对齐并保留前导零与重复次数；声明 `compare_snapshot` 时逐行核对数值与频次；`verify_delivery.py --with-domain` 同步校验输入不可变性、产出哈希与统计结果自洽性。
