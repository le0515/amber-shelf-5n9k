# 科研绘图文字修正与中英双语排版 · v5.0.0

技能名称：`figure-text-bilingual-fixer`（科研绘图 G04）

## 核心定位

回归并夯实实测最高分（v2.0.0 / v4.0.0）的极简 3 步双轨架构（`init` → 轨道 A `composite` / 轨道 B `typeset.py` → `build` + `verify`），严格摒弃多阶段 `prompt`/`observations` 冗余命令与跨字体基线混排，面向科研图稿文字纠错、科学单位排版与中文/英文/双语交付提供零漂移质量护栏。

## v5.0.0 精准打磨

1. **单字体科学记号与符号回退安全**：保留原子不可拆分科学记号折行（`10 mA cm⁻²`、`5.0 × 10⁻³ mol L⁻¹`、`18.3 ± 0.5 mW`、`p < 0.001`、`95% CI`、`n = 12`）、框边中位底色自动采样与 `rotate_degrees`；新增单字体 cmap 实证的 `−`（U+2212 → `-`）与 `µ`/`μ` 同字体安全回退，彻底避免豆腐块且严禁跨字体混排。
2. **零漂移羽化回贴与逐框/保护区实测指标**：`composite` / `guard-composite` 同步写出 `composite_report.json` 与 `composite-report.json`（构建阶段双向兼容），实测报告 `per_box_metrics`、`outside_changed_pixels == 0`、`mae`、`ssim` 与 `protected_drift`（`zero_drift`），并生成含 **3× 放大前后对比条** 的 `audit_sheet.png`。
3. **契约对齐、可选字段韧性与 `/app/output` 语言锁洁净**：`build` 恒稳输出含布尔 `passed` 的 `validation.json` 且不因可选字段缺失崩溃；自动对齐 `output_contract` 图片名、生成 `labels_check.json`、`label_verification.json/.md` 与 `result.json`，自动清理草稿与错语副本。

## 离线验证

- 单元测试：`python3 -B -m unittest discover -s tests -v`
- 对抗消融：`python3 -B benchmarks/run_ablation.py`

详见 [SKILL.md](SKILL.md)、[README.md](README.md) 与 [REVIEWER_GUIDE.md](REVIEWER_GUIDE.md)。
