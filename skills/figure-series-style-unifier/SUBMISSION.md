# 科研绘图·系列图的素材与风格统一（v5.0.0）

## 好任务

论文与汇报中的系列插图常出现同类对象画法不统一、旧 CSS 样式泄漏杂色、术语不规范，以及新增/替换单图时难以沿用既有风格与素材的问题。本 Skill 保持轻量双脚本架构，覆盖“现有 SVG 系列统一与原地素材替换（Path A）”、“基于锁定配置编排新图（Path B）”与“缺失必选图生图请求与无摩擦回填（Path C）”三大场景，并支持 `inherit-config` 增量复用，在完整保留科学内容、对象数量、布局朝向、箭头方向与数值单位的前提下交付统一图稿与可复用配置。

## 好作品

以 [SKILL.md](SKILL.md) 为入口、双脚本引擎 `scripts/series_style_engine.py` + `scripts/core_guardrails.py` 驱动：
1. **零样式泄漏与写前完好保护**：解析并内联全部 `<style>`（支持作用域选择器、`:root` 变量、`var()`、`rgba()`/`hsl()` 与命名色）后剥离旧 `<style>` 块，统一锁定调色板、字体、线宽与圆角；所有 SVG 与 PNG 在写入/替换目标前均先经 XML/ID 完好性或 PNG 头+`PIL.Image.verify()`+重开加载校验并原子落盘，防止损坏输入覆盖有效目标。
2. **原地层序/变换保真素材替换与 `<symbol>`/`<use>` 复用**：自动区分同目录 `series_*.svg` 与素材 SVG，兼容多形态 `assets_map.json`（含 `required_counts` 与 `stage_to_asset`）；`asset_bindings` / `replace_asset` / `auto_bind_assets` 同时支持 SVG 与光栅素材原地替换，精确保持父 `<g>` 子元素 z-order、宿主 `transform`/`clip-path`/`opacity`/`mask`、原有 `<text>` 标签及无碰撞 `#id`/`url(#...)` 引用。
3. **三路径与位图未改动区不变性审计**：内置 `compose_figures` 新图编排、缺失契约图自动生成 `/app/work/image_model_requests.json` 与无校验摩擦回填、`inherit-config` 不可变继承、位图 `boxes`/`protected_boxes` 的 `outside_changed_pixels` 提示性不变性核验（绝不误伤 `completed` 交付）、扁平/嵌套路径自动路由、色卡联审图 `series_contact_sheet.png` 及完整可复用配置与 `result.json`。

## 好效果

全部验证基于本地合成 SVG 与合成位图离线完成（0 失败、0 跳过）：
- 覆盖 CSS `<style>` 剥离与零杂色泄漏、同目录素材与系列区分、原地 SVG/光栅素材替换（精确子索引 z-order、`transform`/`clip-path`/`opacity` 保留、无 ID 碰撞与 `url(#...)` 引用完整）、写前损坏 PNG/SVG 拦截保护、位图 `outside_changed_pixels` 非阻断不变性审计、Path B `compose_figures`、Path C 无门禁回填、`inherit-config` 增量复用、扁平/嵌套契约路径路由及 6 项反作弊消融探针。
- 限制说明：复杂滤镜或外部生图位图仍需结合 `/app/work/series_contact_sheet.png` 做人工目视复核。
