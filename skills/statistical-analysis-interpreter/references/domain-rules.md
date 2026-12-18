# 研究设计、检验与判读

## 建立分析单元

`reported_n` 按源表计数，`n_included` 按分析单元计数。检查 `sample-accounting.csv` 中的 `included_source_rows`、`excluded_rows`、`dedup_removed` 和字段级缺失。若多列同时缺失，字段缺失数相加会重复计数。有效配对的源行数与配对数也不同。

同一个体或同一批次的技术重复需要考虑依赖结构。独立分析可以用 `unit_id` 检查标识重复、缺失。仅在确定是重复导入时用 `deduplicate_exact`。`missing_tokens_by_column` 可让某列采用自己的缺失码，空列表适合保护类别名 NA。`units` 记录实际量纲，换算应先完成。

## 选择主方法

| `analysis_type` | 关键字段与口径 |
|---|---|
| `descriptive` | `y_col`，可按 `group_col` 看分布，同时看均值、标准差、中位数和有效数 |
| `two_group_comparison` | `group_col`、`group_a`、`group_b`、`y_col`，差值方向为 A 减 B，选 `welch_t` 或 `mann_whitney_u` |
| `paired_t` / `paired_sign` | 宽表后测 `y_col` 减前测 `x_col`，长表按对象匹配；采用精确 Decimal 差分防相消，同步报告配对 $t$ 区间与配对符号检验（原始 $N$、非平局分母 `n_nonzero` 及精确 Clopper-Pearson Beta 95% CI） |
| `multi_group_comparison` | `group_col`、`y_col`，可选 `welch_anova`、`one_way_anova` 或 `kruskal_wallis`。先看总体，再看校正后的两两比较 |
| `correlation` | `x_col`、`y_col`，线性关系用 `pearson`，单调关系用 `spearman` |
| `categorical_chi2` / `binary_comparison` / `proportion_test` | `row_col`/`col_col` 或 `x_col`/`y_col`，可选 `group_a`/`group_b`/`event_level`。2×2 表自动报告 Newcombe-Wilson 风险差 95% CI、OR 与双侧 Fisher 精确检验 |
| `ols_regression` | `x_cols`、`y_col`，解释原单位系数、区间、HC3 标准误、共线性与残差诊断 |
| `sql_query` | 明确 `source_rel` 与只读 `sql`。结果行数与原始数据量分开解释 |

SQLite 读表需指定 `table_name`。核对同名来源的共享字段、实际行数及重复值出现次数，明确不同副本的差异。

## 长表前后测

```json
{
  "analysis_id": "P",
  "analysis_type": "paired_t",
  "source_rel": "observations.csv",
  "pair_id": "specimen",
  "condition_col": "stage",
  "before_level": "pre",
  "after_level": "post",
  "y_col": "mass",
  "units": {"mass": "mg"},
  "missing_tokens_by_column": {"mass": ["NA", "-999"]},
  "family_id": "mass_change",
  "practical_threshold": 0.5
}
```

先核对每个对象在目标阶段各有一条记录。缺少阶段、同阶段重复、计量单位不一致时，回到原表处理。示例阈值 0.5 mg 只用来说明配置方法，实际任务按预先给定的研究依据填写。

## 解读效应与不确定性

1. 给出分析单位、方向、效应估计与相应区间。Welch 的区间针对均值差，秩检验反映排序，配套的中位数差区间要注明估计对象。Fisher 变换的相关区间对应 Pearson 系数。
2. 在同一个 `family_id` 内使用 Holm 校正控制家族错误率。`p_value_bh` 单列供探索筛选。若只有一个主要假设，写清界定的依据。不要按结果拆分假设族。
3. `practical_threshold` 适用于有明确单位的均差或相关门槛。实际意义同时看点估计和未校正的 95% 区间。区间跨过门槛时报告仍存在的不确定性。
4. 查看 IQR 敏感性分析是否保留同一主检验、方向和合理样本量。对小样本 Spearman 和合并样本不超过 64 的 Mann–Whitney 检查精确计算分支。回归中的 HC3 可反映异方差影响，重复观测的依赖关系仍需另行考虑。
5. `interpretations` 每条都绑定分析。使用 `{computed_summary}` 时补上适用人群、混杂因素和可推广范围。估计缺失、设计奇异或完全拟合时明确说明哪些推断无法给出。

[完整命令](../SKILL.md) · [独立数值对照](../benchmarks/BENCHMARK.md)

## 分析样本与副本核对


每项可指定 compare_snapshot（source_rel、table_name、ignore_columns、numeric_columns）逐行核对第二份存储，保留重复次数。先查 explicit_snapshot_checks，再结合原始报告判断是否可合并。sensitivity_iqr 为 true 时列出按组保留数。两独立组报告分组重采样的 Hedges g 区间，任一组不足 5 例则说明原因。逐对 Welch 区间未校正，多重性调整仅用于相应 p 值。

声明 `compare_snapshot` 时，记录数相同仍须逐值、逐重复次数核对。若状态不是 `match`，保留报告并标记 `partial`。严格构建和独立验收都要求先消除差异。

## 按需独立复现

工单明确要求复跑、关键结果有疑点或发布前做独立复核时，沿用主流程变量，在空目录执行下列命令。完整重算耗时较长，日常验收使用主流程第三条命令。

```bash
python3 -B "$OUT/reproduce_stats.py" "$INPUT" "$WORK/recheck"
```

## 文件与领域验收

主流程先检查当前清单、必交件和输入输出摘要，再用 `--with-domain` 调用当前构建生成的领域脚本。验收明细保存在工作目录的 `delivery-review.json`。文件缺失或摘要变化时，检查失败并跳过领域脚本。
