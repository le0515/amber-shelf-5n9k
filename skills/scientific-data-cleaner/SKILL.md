---
name: scientific-data-cleaner
description: >-
  Deterministic scientific table cleaning & cell-level QC engine (CSV/TSV).
  Repairs encoding/BOM/full-width/scientific-notation faults, separates true zero
  from missing/sentinel/ND/<LOD without silent imputation, normalizes SI units &
  ISO dates, reconciles primary-key duplicates with row lineage, and enforces
  output_contract delivery verification.
license: MIT
metadata:
  version: "4.0.0"
  compatibility: "Python 3.9+ standard library"
---

# 科研数据清洗与单元格级质控引擎（v4.0）

先读工单、数据字典和质控说明，界定数据来自**论文汇总转录表**还是**独立实验原始记录**。所有清洗规则声明式驱动，保证每一行、每一个异常单元格均可溯源至原值、规则编号与保留/去重去向，绝不静默插补。

## 一、标准 3 步闭环（`init` → 填写规格 → `build` → `verify`）

保持 `/input` 与程序目录只读，独立设置工作目录与输出目录（默认预算 64 req / 900s）：

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
INPUT="${INPUT:-/input}"
CASE="${CASE:-$INPUT/case.json}"
WORK="${WORK:-/app/work}"
OUT="${OUT:-/app/output}"
ENGINE="$SKILL_DIR/scripts/clean_engine.py"
SPEC="$WORK/clean-spec.json"

# 1) 只读画像、编码/缺失码/单位/重复键体检，并写入早期 partial 检查点
python3 -B "$ENGINE" init --case "$CASE" --input "$INPUT" --work "$WORK" --output "$OUT"
cp "$WORK/clean-spec.starter.json" "$SPEC"
```

阅读 `$CASE`（核对 `case_id`、`output_contract.required_files`、`required_fields` 与允许 `status` 枚举）、`$WORK/profile-summary.md`、`$WORK/corpus-digest.md` 及 `$WORK/material-index.json`，确认每张表的相对路径、原始行数、编码异常（UTF-8 BOM / UTF-16 / 零宽字符 / `Â` 乱码）及不可读文件。

## 二、编写最小可执行规格（`$SPEC`）

基于 `$WORK/clean-spec.starter.json` 精修规则，可直接参考以下最小字段骨架（切勿猜字段名）：

```json
{
  "case_id": "<exact case_id from case.json>",
  "status": "answered",
  "scope_boundary": "Published table transcription QC only; no silent imputation or population inference.",
  "executive_summary": "Concise reconciliation summary of raw->cleaned rows and flagged faults.",
  "table_rules": [
    {
      "table_rel": "raw_table.csv",
      "output_name": "raw_table_cleaned.csv",
      "normalize_encoding_and_text": true,
      "column_rename_map": {},
      "primary_key_columns": ["sample_id"],
      "dedup_policy": {"enabled": true, "normalize_key": false, "keep": "most_complete", "rule_id": "D1", "rationale": "Exact/dictionary-backed PK dedup"},
      "column_rules": [
        {"column": "sample_id", "role": "identifier_or_text", "missing_strategy": "tag_only_no_imputation", "rule_id": "ID1", "rationale": "Preserve leading zeros"},
        {"column": "conc", "role": "numeric_metric", "preserve_true_zero": true, "unit_column": "unit", "target_unit": "mg/L", "unit_conversions": {"mg/L": 1.0, "ug/L": 0.001, "µg/L": 0.001}, "unit_aliases": {"ug/l": "ug/L"}, "sentinel_values": ["-999", "NA"], "physical_min": 0.0, "physical_max": 1000.0, "outlier_action": "flag_only", "rule_id": "C1", "rationale": "Unify unit & flag bounds"}
      ]
    }
  ],
  "exceptions": [],
  "uncertainties": ["List preserved ambiguities, out-of-bounds flags, or unreadable files."],
  "contract_fields": {},
  "file_map": {}
}
```

### 核心数据清洗铁律
1. **五态严格分离（零静默插补）**：实测零（`0`/`0.0`）保留为真实数值；空白记 `missing_entry`；字典确认无效码记 `invalid_sentinel`；未检出（`ND`/`N.D.`）记 `not_detected`；低于检出限/定量限（`<LOD`/`BDL`/`BQL`）记 `below_LOD`；越界值保留原值并打 `OUT_OF_BOUNDS` 标记。
2. **十进制单位换算与 SI 大小写守卫**：`mW` 与 `MW` 严格区分大小写；支持仿射换算 `{"factor": 1, "offset": 273.15}` 与排版科学计数法（如 `1.20×10⁻³ mW`），保留 `m²` 等单位幂次；行内单位与单位列冲突标 `UNIT_CONFLICT` 并保留原值待核。
3. **主键、前导零与日期保真**：编号/批次列设 `identifier_or_text` 保留前导零（`000` ≠ `0`）；仅在确认组合键唯一性后启用 `dedup_policy.enabled`，明确 `keep`（`first`/`last`/`most_complete`）则逐列记录被舍弃值至 `cleaning-audit-log.csv` 与 `record-map.csv`；无歧义日期转 ISO，月日歧义保留原文并标 `AMBIGUOUS_DATE`。
4. **不可读文件诚实隔离**：损坏/二进制文件记录在 `exceptions[]`（`source_rel` + 原因），不编造数据。详尽参数与边界案例见 [references/domain-rules.md](references/domain-rules.md) 与 [assets/clean-spec-template.json](assets/clean-spec-template.json)。

## 三、构建交付与独立终验（`build` + `verify`）

```bash
# 2) 执行声明式清洗、行/单元格对账、生成质量报告与复现脚本
python3 -B "$ENGINE" build --case "$CASE" --input "$INPUT" --work "$WORK" --output "$OUT" \
  --spec "$SPEC" --index "$WORK/material-index.json"

# 3) 独立核验输入不可变性、产出清单与交付哈希
python3 -B "$OUT/verify_delivery.py" --input-dir "$INPUT" --report "$WORK/delivery-review.json"
```

## 四、`output_contract` 合规与交付清点

- **精确契约映射**：`result.json` 自动锁定 `$CASE` 的 `case_id` 并映射 `status` 枚举；若工单要求自定义顶层键（`required_fields`），在 `contract_fields`（或 `result_extra`）中填入非空真实值；若要求特定输出文件名（`required_files`），单表自动镜像 `cleaned_table.csv` 与 `cleaning-audit-log.json`，其余自定义文件名通过 `file_map`（如 `{"clean.csv": "cleaned/raw_table_cleaned.csv"}`）精确落盘，确保无未替换的早期检查点与占位符。
- **软告警与硬失败分离**：保留的歧义单元格（`AMBIGUOUS_DATE`/`UNIT_CONFLICT`/`retained_conflict`）和叙述性措辞提醒记入 `warnings[]` 与 `data-quality-report.md`，不误将完整有效交付降级为 `partial`；仅当存在未处理表、缺失必交文件、行对账失败或契约不合法等硬错误时才标记 `partial`。
- **交付前抽检**：核对 `validation.json`（`passed=true`）、`result.json`（`status` 为完成态）、`record-map.csv`（`rows_raw - dedup_removed == rows_cleaned`）、`cleaned/` 与 `data-quality-report.md`；需要完全独立重算复核时可运行 `reproduce_clean.py`。
