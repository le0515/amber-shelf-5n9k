# 科研统计分析与结果解读

版本 5.0.0 · MIT

对 CSV、TSV、JSON 和 SQLite 进行描述统计、组间或配对比较、相关、列联分析与回归。按独立样本核对分母，执行 Shapiro-Wilk/Levene 前提诊断，双轨报告参数/非参数结果、效应量、95% 区间、Holm/BH 多重比较校正与 IQR 敏感性结果。

## 本地试用

在技能根目录运行。末项填写一个新的或空的外部目录。Windows 可将 `python3` 换成 `python`。

```bash
python3 -B examples/run_demo.py ../demo-02
```

合成混凝土试件表有 12 行，含 28 天抗压强度、水泥用量与水胶比分组。脚本完成相关性与三组方差分析，并执行多重比较校正与异常值敏感性复算。

运行环境为 Python 3.9+ standard library with sqlite3（可选 NumPy 与 SciPy）。

## 使用自己的材料

按照 [SKILL.md](SKILL.md) 初始化并编辑本次规格。可对照[规格示例](assets/stats-spec-template.json)和[字段说明](references/domain-rules.md)填写。

- [复核指南](REVIEWER_GUIDE.md)介绍从哪一份结果开始看。
- [测试说明](benchmarks/BENCHMARK.md)列出回归与专项检查命令。
- [任务与交付](SUBMISSION.md)说明适用范围与使用价值。

## v5.0.0 升级亮点

- **2×2 Newcombe-Wilson 风险差 95% CI**：在 `categorical_chi2` / `binary_comparison` / `proportion_test` 上自动计算 Newcombe-Wilson 风险差 95% CI、OR 与双侧 Fisher 精确检验，满足组别反转反对称性（CI 精确反号、双侧 $p$ 不变）。
- **配对符号检验非平局分母与 Clopper-Pearson 95% CI**：在 `paired_sign` 及 `paired_t` 伴生块中同步报告原始配对数 $N$、非平局分母 `n_nonzero`、平局数及精确 Clopper-Pearson Beta 95% CI。
- **大常数平移不变性（$10^{11}$–$4\times 10^{15}$）**：在 Welch $t$、配对 $t$、方差、矩统计、Mann-Whitney $U$ 与置换检验前自动执行共享精确 Decimal 枢轴中心化，彻底消除灾难性相消。
- **非阻断逐单元/整对留一敏感性审计**：对 $n \le 200$ 自动评估方向反转、过零及可选 `practical_threshold` 跨越，完整导出至 `result.json`、`statistical-assumptions-and-sensitivity.csv` 与 `statistical-report.md`，严格非阻断。
- 完整保留 v4.1.1 非阻断软告警、`file_map`、`contract_fields`/`result_extra` 与 SQLite 逐行对账能力。
