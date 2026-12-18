# 科研统计分析与结果解读复核指南（v5.0.0）

在技能根目录执行下列命令。它会新建示例目录、生成交付物并运行校验。

```bash
python3 -B examples/run_demo.py ../review-02
```

## 从成品回到输入

12 条合成配方数据都在第 28 天测量。示例计算强度描述统计、水泥用量与强度的 Pearson 相关，以及三组的 Welch 方差分析。两项主检验共用一个假设族。

检查 `output/sample-accounting.csv` 每项的 12 条有效记录，再读 `output/statistical-report.md` 中的效应和区间。用水量也随配方变化，单独的水泥用量效应无法从这组比较识别。

- 对照 `sample-accounting.csv` 逐项核对源行数、剔除行、缺失字段、无效数字和独立分析单元。配对结果还要核对完整配对数与差值方向。
- 阅读 `statistical-report.md` 和 `statistical-results.csv`。先看效应及区间，再看原始与校正后概率。用 `statistical-assumptions-and-sensitivity.csv` 复核去除异常值前后方法、样本量和方向。
- 从 `data-provenance-audit.json` 找到来源。独立脚本检查交付文件，重算脚本按保存的计划重新计算各项分析。

## 换一组条件再检查

打乱长表前后测顺序，核对组内匹配和未配对数。把某个对象的后测复制一行，查看配对歧义记录。对比敏感性分析使用的主方法是否与原计划相同。

在工作副本中改动输入后重新初始化。改动规格后重新构建。最后检查 `validation.json` 与 `run-manifest.json`，再用 [SKILL.md](SKILL.md) 的独立命令复核。

文件校验能确认本次记录的输入和产物是否变化。研究设计、来源选择及结论范围还需结合原文和任务判断。

## 边界复核

打乱记录后比较分组区间。把第二份数据的一个读数改动 0.25，检查 `validation.json` 中的 `unconfirmed_snapshots`，再核对左右各一条差异。对 2×2 二分类表交换 `group_a`/`group_b`，核对 Newcombe-Wilson 风险差与 95% CI 精确反号而双侧 Fisher $p$ 不变；对配对数据加入平局检查 `n_nonzero` 与 Clopper-Pearson CI；对数值加上 $10^{11}$–$4\times 10^{15}$ 常数偏移核对 Welch $t$/配对 $t$/置换检验不变性及留一敏感性报告。
