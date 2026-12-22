# 步时的 ChatGPT 餐食工具

这里提供插件和其他客户端可共同使用的价格换算、餐食更新函数和五个 MCP 工具的输入约定。没有站点地址、用户档案、登录凭据或托管服务。代码不会在桌面端启动网络服务，也不会自动同步本机数据库。

## 称重自选

`bytime_estimate_canteen` 只计算份量和营养。单价由用户提供，每份菜的金额扣除固定费用和另付主食。比如每 100 克 2.50 元，一份菜 6.25 元，加半碗另付的米饭。调用参数如下。

```json
{
  "slot": "午餐",
  "pricing": {"yuanPerUnit": 2.5, "unitGrams": 100, "riceGramsPerBowl": 160},
  "dishes": [{"yuan": 6.25, "parts": [{"name":"豆腐","percent":60},{"name":"青菜","percent":40}]}],
  "riceBowls": 0.5,
  "source": "估算"
}
```

菜重约 250 克，按比例分成 150 克豆腐和 100 克青菜。另计 80 克熟米饭。分配余数时保持各食材合计与原菜重一致。单一食材可省略占比，混合菜每项填写重量百分比，油和调味料计入分母。比例不确定时省略该菜的 `parts`，整餐只返回重量。单价不能确定菜的配方和油量。

经用户明确授权，宿主可把报价保存在 `bytime_set_targets` 的 `targets.canteen` 中。值为 `null` 时取消默认单价。本次显式输入优先，临时换价不会覆盖偏好。食材的名称、做法和编号由宿主连接的步时资料库核对。含糊名称不计算整餐营养。

## 更新已有餐食

在用户要求修改时，宿主先调用 `bytime_history` 读取一天的详情，再把同一天的版本和餐食编号传给 `bytime_update_meals`。示例数据如下。

```json
{
  "date": "2025-02-03",
  "version": 2,
  "updates": [
    {"id":"sample-a","meal":{"slot":"早餐","nutrients":{"kcal":360,"protein":17,"carbs":46,"fat":12},"source":"估算"}},
    {"id":"sample-b","meal":{"slot":"午餐","items":[{"name":"豆腐","grams":150},{"name":"青菜","grams":100},{"name":"米饭","grams":80}],"source":"估算"}}
  ]
}
```

- 可以将估算工具返回的 `draft` 用作完整的 `meal`。食材清单与手填营养值二选一。用户口述的蛋白质估值如已包含在菜品中，仅作对照。
- 用原编号匹配，同餐别可有多条记录。未传描述或时间时沿用已有值。不要根据餐别或数组位置猜测编号。
- `reviseMeals` 创建新列表，校验失败时输入列表不变。宿主负责身份隔离、按日期和版本校验以及一次提交，重试沿用同一请求。修改后默认恢复为未确认，只有用户确认全天饮食已记完才能设置 `mealsComplete`。
- `tools.json` 为输入与权限声明。调用这些函数时，接入方需要先按声明校验输入，提供食材库、记录标准化函数和存储。仓库中的测试使用虚构样例。

## 本地验证

在仓库根目录用 Node.js 24 执行以下命令，无需安装第三方依赖。

```sh
node --experimental-strip-types --test integrations/chatgpt/meals.test.mjs
```

## 饮食计划和营养明细

`bytime_nutrition` 按日期返回餐食、逐项营养、三大营养素供能比、膳食纤维、目标差额及 14 项维生素和矿物质。提供 `mealId` 只展开一餐，全天目标和差额仍按整日计算。微量营养素有匹配数和总项数，数据不全时只列已知贡献。只有整餐估值的历史记录保留总量，不能据此倒推食材。

`bytime_estimate_meal` 支持按整锅食材、出锅总重 `cookedGrams` 和实际食用克数 `portionGrams` 分摊一餐，先按份额换算再汇总。

`bytime_diet_plan` 按选中日期的营养目标和已吃份量生成下一餐。支持均衡中式、地中海、得舒、植物性筛选，以及按食材、忌口、过敏原、备餐时间、厨具和每百克价格筛选。以下试排仅演示接口。

```json
{
  "date": "2025-02-03",
  "targets": {"kcal": 2100, "protein": 120, "carbs": 260, "fat": 70},
  "slot": "午餐",
  "kitchen": {"pantry": ["番茄"], "maxMinutes": 45, "equipment": ["stove"]},
  "diet": "balanced",
  "details": true
}
```

- `alternatives` 按桌面版规则给出最多五道候选菜。每道菜是一个选项。换菜时用 `exclude` 排除已看过的菜品编号。预算筛选时未知价格另列，未自动加入预算内计划。过敏原仅按已知配方匹配，交叉接触仍需核对。
- `plans` 是插件扩展的分餐草案。跳过已吃和已排的餐次，扣除待办餐后，按早餐、午餐、晚餐 25、40、35 的相对权重分配余量。未分配部分单列，搭配结果可能无法填满所有目标。这个比例只用于生成可修改的草案。
- 只有用户采纳时，才将所选 `plans[].task` 连同原日期、版本传给 `bytime_schedule`。确认吃过时，才把用餐计划 `taskId` 和实际餐食 `meals` 传给 `bytime_log_day`。两者使用同一账号、同一天的日记。
- `tools.json` 导出五项餐食工具约定。读写宿主和账号隔离逻辑在独立服务中维护。以下代码仅读取公开配方，无需连接个人档案。

在仓库根目录使用 Python 3 和 Node.js 24 可运行以下命令。

```sh
node --experimental-strip-types --test integrations/chatgpt/meals.test.mjs integrations/chatgpt/diet.test.mjs
python integrations/chatgpt/export_diet.py --catalog
```

导出的 JSON 包含 `recipes` 和 `synonyms`。先用 `matching(recipes, preferences, synonyms)` 构建候选集，再调用 `rankMeals(pool, targets, remaining, slot, budget)` 计算单菜份量和顺序，或调用 `makeMenu(pool, targets, remaining, slots, budget)` 试排多餐。金额单位为元，份量单位为克。
