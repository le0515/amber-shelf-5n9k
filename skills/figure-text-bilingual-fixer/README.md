# Figure Text & Bilingual Fixer (`figure-text-bilingual-fixer` v4.1.1)

面向 **G04 科研绘图·文字修正与中英双语排版** 的轻量三脚本引擎（`label_fix_guard.py` + `typeset.py` + `core_guardrails.py`），以 **平台生图/图像编辑模型 + 确定性提示词/修复编译 + 差异热图与 3× 放大逐标签裁切核验 + 零漂移羽化回贴** 为主路径，以确定性 Pillow 精排为纯色单点次选。

## 核心能力
- **`init` 盘点与 0–1000 归一化网格**：探查 `resources.yaml`、中英/符号字体、`font_rules.json`、`terms.json`/`terms.csv` 与 `output_contract`，输出带醒目“仅供读坐标、严禁传入生图模型”标语的 0–1000 网格图 `grid_overlay.png`。
- **`prompt` 确定性提示词编译器（`--mode edit` / `--mode repair` / `--subset`）**：自动生成锁画布、锁语言、0–1000 坐标锚定、难字/科学符号单点强调与原子科学单元禁断行提示词；>8 标签自动提示分批；`--mode repair` 自动锁死已通过标签并仅定向修复失败项。
- **`inspect` 与 `composite`（`guard-composite`）**：输出 `diff_heatmap.png`、`diff_metrics.json`（`outside_changed_pixels`/`pct`/`luma_corr`/`mae`/`ssim`）、3× 放大 `audit_sheet.png` 及逐条 `crops/<id>_compare.png`；`composite` 数学保证 `outside_changed_pixels == 0`。
- **洁净交付（`build`）**：非阻断收敛，自动清理 `/app/output/` 中的临时草稿与错误语言副本，交付精确 `output_image_name`、`label_verification.json`、`label_verification.md`、`labels_check.json`、`verify_labels_fix.py` 与 `result.json`。

## 离线复核
```bash
python3 -B -m unittest discover -s tests -v
python3 -B benchmarks/run_ablation.py
```

## 4.1.1

分批改字时只处理选中的标签。区分中英双语行序和换行，修复时保留尚未编辑的标签。
