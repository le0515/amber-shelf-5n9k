---
name: scientific-data-cleaner
description: >-
  Clean scientific CSV/TSV tables with auditable unit conversion, missing-value classification,
  identifier and date preservation, cell-level quality flags and reproducible row counts.
license: MIT
metadata:
  version: "4.1.1"
  compatibility: "Python 3.9+ stdlib only (zero external runtime dependencies)"
---

# 科研数据清洗与质控

只读 `/input/`，每条命令的摘要限 40 行。字段说明见[清洗规则](./references/domain-rules.md)。

## 一、核对输入

读 `/input/task.md` 和 `case.json`，确认 `case_id`、必交文件、字段和状态枚举。

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
INPUT="${INPUT:-/input}"
CASE="${CASE:-$INPUT/case.json}"
WORK="${WORK:-/app/work}"
OUT="${OUT:-/app/output}"

python3 -B "$SKILL_DIR/scripts/clean_engine.py" init \
  --case "$CASE" --input "$INPUT" --work "$WORK" --output "$OUT"
[ -e "$WORK/clean-spec.json" ] || cp "$WORK/clean-spec.starter.json" "$WORK/clean-spec.json"
```

查 `$WORK/corpus-digest.md` 和 `profile-summary.md`，核对编码、零宽字符、乱码、单位、缺失码和重复键。`init` 记录源文件哈希并写入早期检查点。

## 二、编写声明式清洗规格（`$WORK/clean-spec.json`）

按工单和数据字典改写预填规格，参见[完整模板](./assets/clean-spec-template.json)。示例里的字段和阈值须换成实测定义。

```json
{
  "case_id": "<exact case_id from case.json>",
  "status": "answered",
  "scope_boundary": "Published aggregate table transcriptions only; no silent imputation or population inference.",
  "executive_summary": "Reconciled raw->cleaned rows, SI units, 5-state missing tags, and QC flags.",
  "table_rules": [
    {
      "table_rel": "raw_table.csv",
      "output_name": "raw_table_cleaned.csv",
      "normalize_encoding_and_text": true,
      "column_rename_map": {},
      "primary_key_columns": ["sample_id"],
      "dedup_policy": {"enabled": true, "normalize_key": true, "keep": "most_complete", "rule_id": "DEDUP-01", "rationale": "Consolidate dictionary-backed PK duplicates"},
      "column_rules": [
        {"column": "sample_id", "role": "identifier_or_text", "missing_strategy": "tag_only_no_imputation", "rule_id": "ID-01", "rationale": "Preserve leading zeros verbatim"},
        {"column": "obs_date", "role": "date", "rule_id": "DATE-01", "rationale": "Normalize unambiguous dates to ISO; flag ambiguous slash dates"},
        {"column": "power_w", "role": "numeric_metric", "preserve_true_zero": true, "unit_column": "unit", "target_unit": "W", "unit_conversions": {"W": 1, "mW": "0.001", "MW": 1000000}, "unit_aliases": {"watt": "W"}, "sentinel_values": ["-999", "NA"], "physical_min": 0.0, "physical_max": 10000000, "outlier_action": "flag_only", "rule_id": "MET-01", "rationale": "Exact Decimal SI conversion & sync unit_column"}
      ]
    }
  ],
  "exceptions": [],
  "uncertainties": ["Preserved QC flags, ambiguous dates, or quarantined unreadable files."],
  "contract_fields": {},
  "file_map": {}
}
```

### 清洗时逐项核对
1. 按大小写区分 `mW` 和 `MW`，用 `Decimal` 换算并同步 `unit_column`。仿射换算可填 `{"factor":1,"offset":273.15}`。两处单位冲突时保留原值并标 `UNIT_CONFLICT`。
2. 区分 `1.20×10⁻³ mW` 和单位幂 `cm⁻²`。区间、± 不确定度和残缺表达式保留整式与原单位。
3. 实测 0 保留。空白、哨兵码、ND、低于检出限分别记 `missing_entry`、`invalid_sentinel`、`not_detected`、`below_LOD`。写 `*_status`，数值留空，不做插补。
4. 编号设 `identifier_or_text`，保留前导零。缺失或含哨兵码的主键不合并。明确日期转 ISO，歧义日期原样标 `AMBIGUOUS_DATE`。
5. 越界值保留并写 `*_qc_flag` 和 `cleaning-audit-log.csv`。损坏文件记入 `exceptions[]`。
6. 重读清洗 CSV，核对报告与 `quality-summary.json`。

## 三、构建、反算与独立终验（`build` + `verify`）

```bash
python3 -B "$SKILL_DIR/scripts/clean_engine.py" build \
  --spec "$WORK/clean-spec.json" --case "$CASE" --input "$INPUT" \
  --index "$WORK/material-index.json" --work "$WORK" --output "$OUT"

python3 -B "$OUT/verify_delivery.py" --input-dir "$INPUT" --report "$WORK/delivery-review.json"
```

## 四、交付检查
- 核对 `result.json` 的编号和状态。新增顶层字段用 `contract_fields` 或 `result_extra`。
- 单表可用 `cleaned_table.csv` 或 `cleaned.csv`。自定义路径用 `file_map`，例如 `{"clean.csv":"cleaned/raw_table_cleaned.csv"}`。
- 查 `validation.json` 的 `passed` 和所有必交文件。日期歧义、单位未映射、越界等警告逐项说明，勿删原值。
