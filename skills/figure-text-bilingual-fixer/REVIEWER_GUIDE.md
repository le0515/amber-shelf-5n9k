# 科研绘图文字修正与中英双语排版复核指南（v5.0.0）

先按 [README.md](README.md) 运行离线单元测试与 10 项对抗消融检查。

## 核查要点

1. **极简 3 步命令面**：确认 `label_fix_guard.py` 仅暴露 `init`、`composite` / `guard-composite`、`build` 三步主流程，无冗余状态机或跨字体基线混排逻辑。
2. **文字、数字与科学符号**：打开 `/app/work/audit_sheet.png` 检查 **3× 放大前后对比条**，逐字符核对拼写、汉字、正负号（单字体 cmap 安全回退无豆腐块）、上下标（`CO₂`、`10⁻³`、`mA cm⁻²`）、希腊字母（`µ`/`μ`）与单位大小写（`mW` vs `MW`）。
3. **语言版本锁与目录洁净**：核对 `/app/output/label_verification.md` 与 `/app/output/` 目录列表，确认仅交付案例要求的单一语言版本图片，无未要求的额外语言副本或临时草稿。
4. **非目标图形保真与独立验收**：核对 `/app/work/composite_report.json`（`per_box_metrics`、`outside_changed_pixels == 0`、`protected_drift`）、`/app/output/validation.json`（布尔 `passed`）并运行 `python3 -B /app/output/verify_labels_fix.py /app/output`。
