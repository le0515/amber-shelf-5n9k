# 科研绘图｜G01｜系列图的素材与风格统一 — 参赛 Skill 说明（v10.1.0）

## 一、好任务（解决什么真实问题）

- **适用场景与典型输入**：面向多面板科研流程/机制系列图的风格与素材统一（SVG 系列面板 `series_a/b/c.svg`、`style.json`、共享矢量素材与 `assets_map.json`、跨图术语表 `terms.csv`），支持存量系列改色/统一排版/绑素材、按锁定配置增量新增系列图及跨图术语规范化。
- **期望产出**：画法/配色/字体/线宽/圆角高度统一的可编辑 SVG 及 PNG 预览图、真正可复用的 `style_config.json`（含实际生效的 `color_remapping` 与分角色色板）与 `asset_mapping.json`（含解析后的 `asset_bindings` 与数量核验）、`series-style-guide.md` 与严格符合 `output_contract` 的 `result.json`。
- **能力边界**：以矢量 SVG 确定性重构为主通道，缺失契约图可经 `image_model_requests.json` 协同外部生图模型回填；纯文本容器下不虚报“目视查看 PNG”，全部质量判断均基于确定性 XML/几何与像素一致性审计。

---

## 二、好作品（方案架构与核心升级）

在精瘦的 2 脚本（`series_style_engine.py` + `core_guardrails.py`）架构下实现五大核心工程保障：
1. **供给 `<symbol>` 素材保真与零重叠绑定**：`<symbol overflow="visible">` 保护素材原有多色层次、描边与小圆角不被全局改色压扁；自动内联 `<image href="*.svg"/>`，绑定 `<g>` 时保留外层卡片边框与嵌套标签组，并将 `<use>` 图标框自动裁剪在底部 `<text>` 之上，同时运行端到端 `raw_svg -> out_svg` 零丢字守卫。
2. **分角色色板锁定（零颜色坍塌）**：将色板按 `background`、`text_ink`、`connector_ink`（同步 `<marker>` 箭头）、`card_surface` 与 `chromatic_pool` 严格隔离，扩展 148 个 W3C CSS 命名色，采用红均值感知色距映射，彻底消除浅色卡片变白、文字染蓝、箭头与箭身异色及 `fill == stroke` 隐形描边。
3. **无冲突 `terms.csv` 术语与单位规范化**：兼容标准/倒序表头、`terms.json` 与 `;`/`|` 多别名；单遍规范词保护替换避免 `PBS -> PBS buffer` 二次叠词，且 `panel_check` 放行经 `terms.csv` 显式授权的单位规范化（如 `10 ml -> 10 mL`、`37 C -> 37 °C`）。
4. **确定性几何与渲染审计替代假视觉**：内置 `programmatic_svg_visual_audit` 确定性检测 `fill==stroke`、文字越界 `viewBox`、图标与标签纵向重叠及跨图字体/线宽/画幅一致性；`corpus-digest.md` 无损透传槽位、字号、线宽、圆角、色板与完整 `task.md`。
5. **真可复用配置与契约全兼容**：自动落盘实际生效的 `color_remapping` 与 `asset_bindings`，支持平铺/嵌套/目录路径与无 `value` 路径契约及 `inherit-config` 增量继承。

---

## 三、好效果（本地验证证据）

> **客观验证边界声明**：以下结果均来自本地自动化单元/集成测试夹具实测，非线上隐藏测试集分数。

- **单元测试与回归（`tests/test_*.py`）**：覆盖全量既有回归测试及 `test_v75_upgrades.py` / `test_v10_1_upgrades.py`（验证 `<symbol>` 原色/小圆角保护、148 CSS 命名色与精确乘法 alpha 合成、分角色色板零坍塌与 `<marker>` 同步、`<image href="*.svg"/>` 自动内联、端到端防丢字、`terms.csv` 前缀安全单遍替换零假阳性（如 `Feed -> Feed solution`）、嵌套 `<g transform>` 碰撞审计、严格 `allowed_files` 双模路由与 `design.json` 自动加载），全部通过。
- **已知局限**：若运行容器既未安装 `rsvg-convert`/`resvg` 也未安装 `cairosvg`/`pymupdf`，PNG 预览步骤将降级告警但仍完整交付可编辑 SVG 与全部配置文件。
