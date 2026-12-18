---
name: scientific-data-cleaner
description: >-
  Deterministic scientific table cleaning & cell-level QC engine (CSV/TSV, Python 3.9+ stdlib).
  Profiles and repairs UTF-8/UTF-16 BOM, zero-width, full-width, and mojibake faults; enforces
  order-independent duplicate-key resolution (authority/consistent_superset/hold/most_complete)
  with per-field diffs and conflict ledgers; protects unit-bearing zeros from sentinel false
  positives; parses reversible printed scientific notation & censored bounds with exact Decimal/
  Fraction round-trip audit; preserves long >=16-digit IDs, leading/trailing zeros, and ambiguous
  dates; and delivers reconciled cleaned CSVs, audit logs, reproduce_clean.py, verify_delivery.py,
  and contract-compliant result.json.
license: MIT
metadata:
  version: "5.0.0"
  compatibility: "Python 3.9+ stdlib only (zero external runtime dependencies)"
---

# 科研数据清洗与零漂移质控引擎（Scientific Data Cleaner v5.0.0）

> **预算与节奏**：单案例遵循 **轻量闭环（`init` → 精修规格 → `build` → `verify`）**，保持 `/input` 只读，stdout 每条命令 ≤ 40 行。完整规范见 [references/domain-rules.md](./references/domain-rules.md)。

## 一、只读字节体检与初始化（`init`）
先并行读取 `/input/task.md` 与 `/input/case.json`（核对 `case_id`、`output_contract.required_files`、`required_fields` 与允许 `status` 枚举），再运行：
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
INPUT="${INPUT:-/input}"
CASE="${CASE:-$INPUT/case.json}"
WORK="${WORK:-/app/work}"
OUT="${OUT:-/app/output}"

python3 -B "$SKILL_DIR/scripts/clean_engine.py" init \
  --case "$CASE" --input "$INPUT" --work "$WORK" --output "$OUT"
cp "$WORK/clean-spec.starter.json" "$WORK/clean-spec.json"
```
`init` 登记全部 `/input/` 文件 SHA-256，体检 UTF-8/UTF-16 BOM、零宽/全角/乱码、五态缺失、长数字 ID（≥16 位）与重复主键，输出 `$WORK/corpus-digest.md`、`$WORK/profile-summary.md`、`$WORK/clean-spec.starter.json` 及非覆盖 `partial` 检查点 `$OUT/result.json`。

## 二、编写声明式清洗规格（`$WORK/clean-spec.json`）
精读 `$WORK/corpus-digest.md`、数据字典、单位/质控规则与工单，修改 `$WORK/clean-spec.json`（完整模板见 [assets/clean-spec-template.json](./assets/clean-spec-template.json)）：
```json
{
  "case_id": "<exact case_id from case.json>",
  "status": "answered",
  "scope_boundary": "Published aggregate table transcriptions only; no silent imputation or population inference.",
  "executive_summary": "Reconciled raw->cleaned rows, SI units, 5-state missing tags, duplicate resolution, and QC flags.",
  "table_rules": [{
    "table_rel": "raw_table.csv",
    "output_name": "raw_table_cleaned.csv",
    "normalize_encoding_and_text": true,
    "primary_key_columns": ["sample_id"],
    "dedup_policy": {"enabled": true, "mode": "consistent_superset", "normalize_key": true, "key_aliases": {}, "authority_column": "", "authority_order": [], "rule_id": "DEDUP-01"},
    "column_rules": [
      {"column": "sample_id", "role": "identifier_or_text", "missing_strategy": "tag_only_no_imputation", "rule_id": "ID-01"},
      {"column": "obs_date", "role": "date", "rule_id": "DATE-01"},
      {"column": "power_w", "role": "numeric_metric", "preserve_true_zero": true, "unit_column": "unit", "target_unit": "W", "unit_conversions": {"W": 1, "mW": "0.001", "MW": 1000000}, "sentinel_values": ["-999", "NA"], "physical_min": 0.0, "outlier_action": "flag_only", "rule_id": "MET-01"}
    ]
  }],
  "exceptions": [],
  "uncertainties": ["Preserved QC flags, ambiguous dates, unresolved conflict groups, or quarantined unreadable files."],
  "contract_fields": {},
  "file_map": {}
}
```

### 七条清洗保真红线
1. **顺序无关确定性去重与冲突台账**：支持 `authority`（`authority_column` + `authority_order`）、`consistent_superset`、`hold`、`most_complete` 与字典 `key_aliases`/`key_rules`；行序反转仍选出同一规范代表记录，记录逐字段 diff；未解冲突组保留原行并标 `UNRESOLVED_DUPLICATE_CONFLICT`，严禁静默拼接杂交行。
2. **带单位零值哨兵守卫**：`0 mW`、`0.00 mg/L`、`0.0`、`-0.0` 绝不被误判为缺失/哨兵码，除非该精确表示获显式 `documented_zero_code: true` 声明；裸 `0` 未经确认写入 `sentinel_values`/`missing_codes` 时输出非阻断告警并保留真值零。
3. **可逆科学计数法、长 ID 与尾零保真**：全程 `Decimal` + `Fraction` 精确逆算验证 `1.25 × 10⁻³`、`3.4e-4`、`< 0.50 mg/L`，保护 `m²`/`cm⁻²` 单位幂次；≥16 位长数字 ID（如 `10000000000000001` vs `10000000000000002`）与前导/尾随零原样保真不经浮点截断。
4. **独立 `unit_column` 大小写敏感 SI 换算**：严格区分 `mW`≠`MW`、`m`≠`M`，支持仿射温标并同步更新单位列；行内与单位列冲突标 `UNIT_CONFLICT`。
5. **五态严格分离、零静默填补**：真值 `0` 留数，空白/`invalid_sentinel`/`not_detected`/`below_LOD` 置空数值格 + `*_status` 列（支持 `preserve_censored_bound` 记录换算上下界）。
6. **日期与物理越界仅打标不删行**：无歧义日期转 `YYYY-MM-DD`，歧义斜杠日期标 `AMBIGUOUS_DATE`；越界仅写 `*_qc_flag`。
7. **表文零漂移反算**：统计 100% 重读落盘清洗 CSV 反算，绝不修改 `/input/`。

## 三、构建、反算与独立终验（`build` + `verify`）
```bash
python3 -B "$SKILL_DIR/scripts/clean_engine.py" build \
  --spec "$WORK/clean-spec.json" --case "$CASE" --input "$INPUT" \
  --index "$WORK/material-index.json" --work "$WORK" --output "$OUT"

python3 -B "$OUT/verify_delivery.py" --input-dir "$INPUT" --report "$WORK/delivery-review.json"
```

## 四、`output_contract` 合规清单
- **精确 `case_id` 与字段映射**：`result.json` 自动锁定 `$CASE` 的 `case_id` 与允许 `status` 枚举；额外 `required_fields` 写入 `contract_fields`（或 `result_extra`）；自定义路径别名写入 `file_map`。
- **软告警不降级**：歧义日期、未映射单位、零值守卫提醒、未解冲突保留及措辞提醒仅记入 `warnings[]`，绝不将有效交付降级为 `partial`，确保 `validation.json` 中 `passed=true`。
