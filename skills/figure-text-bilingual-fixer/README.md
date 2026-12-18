# 科研绘图文字修正与中英双语排版 (`figure-text-bilingual-fixer`)

版本 5.0.0 · MIT

修正科研图片中的文字拼写、数字、上下标、化学/数学符号与单位错误，并完成中文、英文或中英双语排版，同时保证非目标图形、曲线、箭头与布局结构原样不变。沿用高分验证的 3 步双轨闭环（`init` → `composite` / `typeset.py` → `build` + `verify`），保持零冗余子命令与单字体精排稳定性。

## 核心能力

- **轨道 A（生图模型 + 零漂移羽化回贴）**：`composite` / `guard-composite` 自动完成分辨率配准与框内羽化回贴，数学保证框外像素零改动（`outside_changed_pixels == 0`, `mae == 0.0`, `ssim == 1.0`），在 `composite_report.json` 与 `composite-report.json` 同步输出逐框变化指标与 `protected_boxes` 漂移核验，并生成含 **3× 放大前后对比条** 的 `audit_sheet.png`。
- **轨道 B（单字体确定性 Pillow 精排）**：支持科学计数法、复合负指数单位、统计 p 值、置信区间与样本量不断行保护（如 `10 mA cm⁻²`、`5.0 × 10⁻³ mol L⁻¹`、`p < 0.001`、`95% CI`、`n = 12`），支持 90°/-90°/270° 旋转轴标签、单字体 cmap 校验与同字体安全回退（仅当单字体缺失 U+2212 `−` 或 `µ`/`μ` 时回退，杜绝豆腐块与跨字体基线混排）、框边中位底色自动采样与每行 `contrast_p10 >= 3.0` 校验。
- **契约与 `/app/output` 洁净护栏**：自动对齐 `output_contract` 指定的精确图片名与核验文件名，交付 `labels_check.json`、`label_verification.json`、`label_verification.md`、`validation.json`（恒含布尔 `passed`）与 `result.json`（支持 `contract_fields` / `result_extra` / `result_overrides`），自动清理或告警多余草稿与错误语言副本。

## 快速运行与离线测试

```bash
python3 -B -m unittest discover -s tests -v
python3 -B benchmarks/run_ablation.py
```

执行流程见 [SKILL.md](SKILL.md)，领域规则与提示词模板见 [references/domain-rules.md](references/domain-rules.md)，复核清单见 [REVIEWER_GUIDE.md](REVIEWER_GUIDE.md)。
