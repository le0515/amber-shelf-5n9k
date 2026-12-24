# Figure Series Style Unifier (`figure-series-style-unifier` v10.0.0)

## 好任务
多张关联科研插图常常存在配色角色混乱、CSS 颜色名与半透明属性解析不一致、`<style>` 块残留、`<marker>` 箭头未同步改色、`<defs><symbol>` 复用图标被粗暴压成单色、长术语替换后在嵌套平移坐标系下与图标/边框重叠，以及 `terms.csv` 链式替换串改等问题。本 Skill 提供无损纯 SVG 系列图统一与确定性几何碰撞校验闭环。

## 好作品
- **三脚本高内聚结构**：
  - `scripts/svg_color_style.py`：完整 W3C 148 CSS 命名色与 `#hex`/`rgb`/`rgba`/`hsl` 解析、精确乘法透明度合成、`terms.csv`（含倒序表头与 `;`/`|` 多别名）与 JSON 术语表单遍最长优先防串改替换。
  - `scripts/svg_series_engine.py`：`<style>` 内联清理、`<marker>` 箭头同步配色、`<defs><symbol>` 图标内部细节保护、五角色锁色防 `fill==stroke` 坍塌、嵌套 `<g transform>` 坐标累积与边界/图标/标签碰撞自动避让、科学数值与单位 100% 保留校验及程序化一致性审计。
  - `scripts/svg_series_cli.py`：`inspect` / `unify` / `verify` 三步闭环，输出可复用 `style_config.json` 与 `asset_mapping.json`，按 `case.json["output_contract"]` 洁净交付并实算 `all_present`。
- **适用边界**：纯矢量引擎（仅依赖 Python + `lxml`），不依赖外网或重量级浏览器渲染；不凭空创造缺失科学数据。

## 好效果
- 已在多组合成系列图样例（含嵌套 `translate` 长标签碰撞、148 CSS 色名与半透明合成、`<defs><symbol>` 多色图标保护、`<marker>` 箭头联动、`terms.csv` 链式别名替换及严格/开放双契约）上通过全部 5 组单元测试与 `examples/minimal-demo/run_demo.py` 端到端闭环验证，碰撞、越界、残留术语与科学数值丢失全部为 0。
- 限制说明：标签宽度采用确定性字形估算，极特殊自定义字体可通过 `--spec` 微调字号或角色色板。
