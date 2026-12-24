# Reviewer Guide — `figure-series-style-unifier` (v10.1.0)

1. **入口与规则**：阅读 [SKILL.md](SKILL.md) 与 [references/domain-rules.md](references/domain-rules.md)。
2. **核心实现**：2 个高内聚 Python 脚本 — [scripts/series_style_engine.py](scripts/series_style_engine.py) 与 [scripts/core_guardrails.py](scripts/core_guardrails.py)（纯标准库 + 可选 Pillow/PyMuPDF/CairoSVG）。
3. **离线验证**：
   ```bash
   python3 -B -m unittest discover -s tests -v
   ```
4. **交付物结构**：支持平铺/嵌套及严格 `allowed_files` 双模契约路由，输出统一成图（SVG + PNG），并在开放契约（或 `/app/work/audit_artifacts/`）落盘 `style_config.json`、`asset_mapping.json`、`series-style-guide.md`、`panel-audit.csv`、`label-changes.csv`、`verify_series_style.py` 与 `result.json`。
