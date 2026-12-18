# 科研统计分析与结果解读合成示例

12 条合成配方数据都在第 28 天测量。示例计算强度描述统计、水泥用量与强度的 Pearson 相关，以及三组的 Welch 方差分析。两项主检验共用一个假设族。

从技能根目录运行 `python3 -B examples/run_demo.py ../demo-02`。示例使用[这份规格](../../assets/stats-spec-template.json)。

检查 `output/sample-accounting.csv` 每项的 12 条有效记录，再读 `output/statistical-report.md` 中的效应和区间。用水量也随配方变化，单独的水泥用量效应无法从这组比较识别。

换用实际数据时，根据工单重新核对字段、数值和交付文件。详见[使用说明](../../SKILL.md)。
