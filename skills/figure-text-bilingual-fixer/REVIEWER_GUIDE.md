# Reviewer Guide — `figure-text-bilingual-fixer` (v4.1.1)

## 快速核查路径
1. **入口与规则**：阅读 [SKILL.md](SKILL.md) 与 [references/domain-rules.md](references/domain-rules.md)，核对 Track A 主路径五阶段闭环（`init` → 0–1000 网格定位 → `prompt --mode edit` 生图 → `inspect` 热图/3×裁切 + `prompt --mode repair` + `composite` 零漂移回贴 → `build` + `verify`）及 Track B 次选精排。
2. **核心脚本**：仅 3 个精简脚本 — [scripts/label_fix_guard.py](scripts/label_fix_guard.py)、[scripts/typeset.py](scripts/typeset.py) 与 [scripts/core_guardrails.py](scripts/core_guardrails.py)（零外部闭源依赖）。
3. **离线验证**：
   ```bash
   python3 -B -m unittest discover -s tests -v
   python3 -B benchmarks/run_ablation.py
   ```
4. **交付物结构**：精确契约目标图片（单语言锁 + 自动清理杂图）、`label_verification.json`、`label_verification.md`、`labels_check.json`、`verify_labels_fix.py`、`validation.json` 与 `result.json`。
