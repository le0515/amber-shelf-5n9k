# 统计分析与结果解读（v10.1.0）— 提交说明

## 好任务

科研人员在整理实验测量记录、化工/材料性能数据库、生态观测与临床随访表时，最容易出问题的往往不是“算不出 p 值”，而是数字背后的统计纪律：缺失值与非法字符被当 0 或静默删除、完全重复行与异常值未单独建账、整数编码的类别字段（如品种/分组编号 `1/2/3`）被误作连续变量、三组数据误用两样本 t 检验、未检假设与多重比较校正、只报 p 值不给原单位置信区间与效应量、将相关性夸大为因果性，以及 SQLite 只读查询缺少安全边界与复现溯源。本 Skill 聚焦「描述统计、推断统计、效应量、置信区间与受限科学解读」，面向 CSV/TSV/JSON/只读 SQLite 表格数据，不负责实验前样本量设计、缺失值插补或因果推断。

## 好作品

本 Skill 采用「精简四步闭环 + 零强制第三方依赖（自动利用 NumPy/SciPy 加速）」的证据优先架构（入口 [SKILL.md](SKILL.md)，详尽方法与契约规范见 [references/methods-and-contract.md](references/methods-and-contract.md)）：

1. **只读发现与契约解析（`scripts/stat_runner.py inspect`）**：自动嗅探编码与分隔符，读取 CSV/TSV/JSON/JSONL 及只读 SQLite（`mode=ro` + `PRAGMA query_only=ON` + Authorizer 白名单，拦截写操作/多语句/注释与非白名单 PRAGMA），输出字段角色（自动识别整数编码分类变量）与 `output_contract` 必填清单。
2. **四独立台账审计 + 12 类统计方法引擎（`scripts/stat_runner.py analyze`）**：
   - 将缺失值、非法数值文本、精确重复行（默认 `retain` 并自动附带 `drop_exact` 双敏感性对照）与离群值（Tukey 1.5×IQR + Modified-Z ≥ 3.5，`flag_and_retain`）分别记账，输出 `raw_snapshot.csv`、`cleaned.csv`、`row_quality.csv`、`descriptives.csv`、`assumptions.json`；
   - 支持从 `case.json` 或 `--plan` 读取预声明分析计划与安全 AST 派生列（`bin` / `ratio` / `expr`，禁 `eval()` 与幂运算 DoS），无计划时运行公开声明的 `auto_exploratory` 筛查；
   - 内置 12 类推断方法（`welch_t`、`student_t`、`mann_whitney`、`anova`、`welch_anova`、`kruskal`、`paired_t`、`wilcoxon`、`pearson`、`spearman`、`chi_square`、`fisher`、`ols`），提供原单位估计与 CI、兼容效应量、族内 Holm 多重校正、OLS 的 HC3 稳健标准误 / Cook's D > `4/n` 剔除敏感性 / Ramsey RESET-2 线性诊断，以及带嵌入 `data_hash` 的 `y=0` 锚定纯标准库 SVG 图表与可复跑 `run.json` / `reproduce.py`。
3. **独立从源重算验真（`scripts/verify_recompute.py`）**：直接重读原始数据文件与只读 SQLite，独立核对源文件 SHA-256、样本量、统计量、p 值、Holm 校正与 SVG 内嵌数据哈希，拒绝任何篡改或口径漂移。
4. **原子化契约收口（`finalize` + `validate-output`）**：将所有原始 `output_contract` 顶层字段与真实 `case_id` 无损映射并校验，未解字段诚实保持 `partial`。

## 好效果

全部验证基于离线合成科研数据集与对抗测试夹具完成（未接触隐藏评测素材，不编造线上分数）：

- **离线回归与集成单测（`tests/test_stat_v8.py` + `tests/test_stat_v10_1.py`）**：覆盖 4 独立质量台账、精确重复双敏感性、整数编码类别变量自动识别、12 类统计方法与越权方法拦截（3 组拒用 `welch_t`、3×3 拒用 `fisher`）、安全 AST `derive`、SQLite 只读安全沙箱拦截、OLS HC3 + Cook's D + RESET-2、严格 `allowed_files` 双模路由、`stats.json` + 零杂数字 `report.md` 溯源、零方差诚实 `null`、自定义 `sentinels` + `eligibility_column` + `contrast`、以及 `verify_recompute.py` 全量独立复算与篡改拦截。
- **已知限制**：不内置混合效应/纵向模型、生存分析、等效性检验（TOST）与多重插补；无 `scipy` 时部分精确分布回退至数值近似并记录在 `run.json` 中；表格数值本身无法证明观测独立性，需由研究者结合实验设计复核。
