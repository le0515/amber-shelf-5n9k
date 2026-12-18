# 科研数据清洗与质控领域规范（Domain Rules v4.1.1）

## 1. 五态缺失与真值 0 严格分离（零静默填补）

| 原始状态 | 典型示例 | 清洗后数值格 | 伴生 `*_status` 列 | 允许填补均值/0？ |
|---|---|---|---|---|
| 真值零（`true_zero`） | `0`, `0.0`, `0.00` | `0`（仿射温标按公式换算） | 留空 | 保留真实数值 |
| 空白缺失（`blank_missing`） | `""`, 纯空格 | 留空 `""` | `missing_entry` | **严禁** |
| 无效哨兵码（`invalid_sentinel`） | `-999`, `-999.00`, `NA`, `null`, `缺失` | 留空 `""` | `invalid_sentinel` | **严禁** |
| 未检出（`not_detected`） | `ND`, `N.D.`, `not detected`, `未检出` | 留空 `""` | `not_detected` | **严禁** |
| 低于检出限/定量限（`below_LOD`） | `<LOD`, `<LOQ`, `BDL`, `BLQ`, `<0.05`, `低于检出限` | 留空 `""` | `below_LOD` | **严禁** |

## 2. 编码、科学计数法与独立 `unit_column` 精确 SI 换算

- **字节与文本修复**：自动识别并修复 UTF-8/UTF-16 BOM、GB18030/CP1252、CRLF、零宽字符（`U+200B`/`U+FEFF`）、全角数字/标点与典型乱码（`Âµ`→`µ`、`â€“`→`-`），所有输出统一为 UTF-8 LF 无 BOM，`/input/` 绝对只读。
- **大小写敏感 SI 十进制换算**：严格区分 `mW` 与 `MW`、`m` 与 `M`；支持行内单位后缀与独立 `unit_column` 换算、无冲突 `unit_aliases` 以及仿射换算 `{"factor": 1, "offset": 273.15}`；全程使用 `Decimal` 避免浮点漂移，换算后自动同步单位列（除非设置 `preserve_raw_unit_column: true`）。行内单位与单位列不一致时保留原值并标 `UNIT_CONFLICT`。
- **排版科学计数法与单位幂次保护**：仅将显式 `尾数 × 10上标`（如 `1.20×10⁻³ mW`、`1.2x10^-3 mW`）解析为十进制数值，保持 `m²`、`cm⁻²`、`s⁻¹` 等单位幂次完整不变；不完整表达式（如 `10⁻²`、`3×10⁻`、`1×10⁻³ ± 4`）原样保留。

## 3. 前导零主键、日期保真与质控异常处置

- **主键与前导零**：编号/批次列设 `role: "identifier_or_text"`（或纳入 `primary_key_columns`）即可原样保留 `000`/`001`/`007`；去重支持 `most_complete` / `first` / `last`，不完整复合主键自动保留不误并，严格保证 `rows_raw - dedup_removed == rows_cleaned`。
- **日期标准化**：`role: "date"` 列将无歧义日期（`2025/3/5`、`15/03/2025`、`2025年3月5日`、`12 Mar 2025`）规范为 `YYYY-MM-DD`；月日歧义斜杠日期（如 `03/04/2025`）保留原值并标 `AMBIGUOUS_DATE`。
- **越界打标与软告警分离**：超出 `[physical_min, physical_max]` 仅写入 `*_qc_flag` 与 `cleaning-audit-log.csv` 并保留原值；歧义日期、未映射单位保留、越界打标与措辞提醒均属软复核告警，记录在 `warnings[]` 且不将完整有效交付误降级为 `partial`。
