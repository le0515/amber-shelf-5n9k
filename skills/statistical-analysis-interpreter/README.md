# 科研统计分析与结果解读

版本 4.1.1 · MIT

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

## v4.1.0 升级亮点

- 将观察性数据因果措辞/来源措辞正则检查转为非阻断 `warnings[]` 与 `uncertainty[]`（不再作为致命 `errors` 导致整次交付失败）。
- 将次要分析不可估计项留存至 `warnings[]` 与 `unavailable_analyses`，仅在零可用分析、缺失必交件或显式 `compare_snapshot` 失配等硬问题时降级为 `partial`。
- 新增 `file_map` 与 `contract_fields`/`result_extra` 支持，并在 `SKILL.md` 中内嵌前提检验决策树与最小工作规格。

## 4.1.1

配对 t 检验增加双侧 Wilcoxon 敏感性结果，单独报告零差值。主检验与多重校正口径保持一致。
