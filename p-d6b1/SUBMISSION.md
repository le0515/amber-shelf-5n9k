# Statistical Analysis & Scientific Interpretation (`statistical-analysis-interpreter` v10.0.0)

## 好任务
科研人员拿到实验记录、临床随访表或只读 SQLite 导出数据时，真正的痛点不只是“算一个 p 值”，而是：缺失哨兵（`-999`/`NA`）容易被当成真零 `0`、整数编码分组列（如 UCI Wine `class=1/2/3`）容易被误当连续数值、组内零方差会触发除零崩溃、多组比较常漏掉 Holm 多重校正、以及报告正文与 JSON/表格之间容易出现手抄数字漂移。本 Skill 将原始四账本审计、假设自适应推断、效应量/置信区间、纯标准库 SVG 证据图与独立源码复算固化为确定性闭环。

## 好作品
- **三脚本高内聚结构**：
  - `scripts/stat_core.py`：多编码 CSV/TSV/JSON 与严格只读 SQLite（`mode=ro&immutable=1` + `PRAGMA query_only=ON` + authorizer）加载；派生前四账本审计（缺失、非法数值串、精确重复、Tukey/Modified-Z 异常值）；整数编码分组保护；12 种统计方法（Welch/Student t、Mann-Whitney、ANOVA/Welch ANOVA/Kruskal + Holm 事后检验、配对 t/Wilcoxon、Pearson/Spearman + Fisher-z CI、卡方/精确 2x2 Fisher、OLS + HC3 稳健标准误/Cook's D/RESET-2）及纯 SVG 证据图。
  - `scripts/stat_cli.py`：提供 `inspect`、`analyze`、`finalize` 三步闭环，动态读取 `case.json["output_contract"]`，实算 `all_present`，按契约洁净路由输出文件。
  - `scripts/verify_recompute.py`：独立重读原始只读输入、核对 SHA-256、重算核心统计量并校验报告与 SVG `data_hash` 零漂移。
- **适用边界**：标准 Python 3.9+ 即开即用（安装 `scipy` 时自动加速，缺失时无缝回退至高精度标准库实现）；不替代混合效应纵向模型、生存分析或多重插补。

## 好效果
- 已在合成多变体样例（含标准 CSV、零方差常数组、只读 SQLite 双表内连接、UCI Wine 风格整数编码 3 组、含缺失/重复/异常值脏表与 OLS 异方差数据）上通过全部 6 组单元测试与 `examples/minimal-demo/run_demo.py` 端到端闭环验证，`verify_recompute.py` 零漂移通过。
- 限制说明：行独立性与实验设计合理性需结合原始研究方案人工确认；统计显著性不等于实际科学意义，无显著差异不代表两组等价。
