# 最小工具契约

以下均为虚构示例。编号、版本和日期从实际读取结果取得。返回值只列本步所需字段。工具名表示已授权宿主中同名工具，不能将示例作为新用户的初始数据。

## 按能力选择操作

以下为可选能力。先查当前账号的 `bytime_connect`、可读写范围和实际参数定义。版本号与工具总数只能核对连接。没有相应声明或参数时不要发送新字段。任何写入都要有明确意图，跨日、换账号、权限缩小和原记录变化后须重新核对。

| 操作 | 核对条件 | 缺少能力时 |
| --- | --- | --- |
| 实吃完成原计划 | `bytime_log_day` 的 `taskId`、`occurrence` 与 `bytime_resolve_analysis` 的 `taskId` 分别检查。后者还需 `desktopSync.reviewMealTask=explicit/1` | 走[餐图的唯一写入路径](meal-review.md)。仅餐食关联时，明说分析未关联。无法保留原计划则先不入账 |
| 同一次操作更正两天 | `desktopSync.mealRetarget=atomic/1` 且 `bytime_update_meals` 允许空 `updates` 和完整 `retarget` | 只预览两天。不要先还原第一天。新版桌面成对读取还需两日授权和同步清单 `mealPairs=paired/1` |
| 缩短或改期 | `desktopSync.dayAdjustment=explicit/1` 且 `bytime_next_plan`、`bytime_schedule` 均声明 `adjustDay` | 只给可核对的建议，用户在桌面「今日计划」采用。不会自动写入睡眠或新训练 |
| 只改未做组 | 在上一项基础上还需 `desktopSync.trimRemaining=explicit/1`，试排用 `trimRemaining`，采纳用 `adjustDay` 的 `trim` 分支 | 保留已记组，给出剩余时间与可行组数。不要删除再重建整场训练 |
| 失败、侧别、再次尝试 | 核对 `desktopSync.attemptDetails`、`failedSetRetry` 与当前工具的详细参数 | 不要把未完成计为完成或用零负重代替未知。明确提示在原训练中核对 |
| 找到达标的原组 | `bytime_history` 的 `exercise` 和 `match`。`kind` 可为 `last`、`closest` 或 `complete`，剂量条件需同时给 `kg`、`sets`、`reps` | 只在读回的完整场次中，按日期、变式、侧别和组别核对。在回复中说明查过的范围和是否完整 |

多次操作间的持久依据是日记中的任务、日期、原始记录和执行版本。恢复时重读。草案和旧的用户确认不能跨账户、跨日或跨会话套用。系统受理提醒和设备实际收到提醒要分别证明。

## 一份米饭

用户说“帮我记午餐米饭 160 克”。`bytime_connect({})` 返回 `diaryConnected=true` 和当天日期。`bytime_history({"end":"2025-04-23","days":1,"details":true})` 无同餐，`bytime_estimate_meal` 已核对熟米饭。一次调用 `bytime_log_day`。

```json
{"date":"2025-04-23","meals":[{"slot":"午餐","items":[{"name":"米饭","grams":160}]}]}
```

```json
{"date":"2025-04-23","ids":["sample-meal"],"version":1,"duplicate":false}
```

回读同日历史核对原编号、熟重和 `nutrition.totals`。用户说“午餐米饭改成 125 克”。再次读取同日原记录和版本。按先前返回的 `foodId` 调用 `bytime_update_meals`。

```json
{"date":"2025-04-23","version":1,"updates":[{"id":"sample-meal","meal":{"slot":"午餐","items":[{"foodId":1,"name":"米饭","grams":125}]}}]}
```

```json
{"date":"2025-04-23","ids":["sample-meal"],"version":2,"duplicate":false}
```

再查同日历史与营养。只有原编号仍在、米饭为 125 克、日小计一致才说“午餐米饭已改为 125 克，私有日记已核对。可以说‘撤销这次更正’”。撤销此次改量使用最新匹配版本将原编号改回 160 克。若两份米饭均匹配，问“你要改午餐还是晚餐的米饭？”。

## 睡眠和训练

- 用户说“记一下昨晚十点半到今天早上六点”。按醒来日调用 `bytime_log_day({"date":"2025-04-23","recovery":{"bedtime":"22:30","wakeTime":"06:00"}})`。回查两字段。可说明时间跨度 7 小时 30 分，夜间清醒情况未知。
- 本日已确认训练任务，用户说“记第二组深蹲，35 公斤做了 6 次”。确认任务、第一组和第二组未重复后调用 `bytime_step({"date":"2025-04-23","version":4,"taskId":"sample-lift","movementNumber":1,"setNumber":2,"actual":{"name":"深蹲","sets":1,"kg":35,"reps":6}})`。校验 `workouts`、`tasks` 与 `training`。用户仅说“第四组没做”不补一组。练完再加一组，核对原计划是否仍有余组。
- 用户说“推迟一刻钟再提醒”。若仅有日程修改工具，解释未延后通知，保留训练开始时间。不要用改期模拟提醒延后。

## 照片与视频

用户要保留餐图分析时，先查当天已记餐食和同餐次分析。桌面已同步的餐不要再记。核对食物编号与生熟重后才调用 `bytime_save_analysis`。下例中整餐净重为 300 克，用户另称了 50 克苹果。米饭和鸡蛋的目测比例为二比一，只分剩下的 250 克。

```json
{"date":"2025-04-23","summary":"晚餐实吃三百克","limits":"米饭和鸡蛋的比例为目测，用油未知","analysis":{"kind":"餐食照片","basis":["用户称重","熟重","目测","用油未知"],"netGrams":300,"weighedItems":[3],"dish":{"slot":"晚餐","items":[{"foodId":1,"name":"米饭","grams":120},{"foodId":3,"name":"鸡蛋","grams":60},{"foodId":12,"name":"苹果","grams":50}]}}}
```

回查 `bytime_analyses({"end":"2025-04-23","days":1})`，核对编号、当前版本和分量。上述分配应为 166.67、83.33 和 50 克。若固定分量超过净重、所有项目已称但加总不符，先核对差额。整锅食材保留原克数，按出锅重和实吃量分摊一次。不能把估算总重当成用户称重。按实吃份量给出整餐营养时，不再重复附食材。

旧版工具若没有净重字段，勿传未声明参数。先按同样规则把实吃克数分配到各成品，核对总量和营养估算。说明原工具只保留分配后的克数，不能保留固定项设置。需要保留净重时，引导用户在支持的步时版本核对后重算。已有草稿就回查原编号，避免创建第二份。

保存分析后正式摄入保持原样。用户同意“只保存这张分析”时用 `bytime_resolve_analysis({"date":"2025-04-23","id":"sample-dish","version":5,"action":"仅留分析"})`。确认记入前如有改量，先向用户核对修订草稿，现有工具不支持修订时不要确认旧值。视频分析只保存标注，组数依据本人实述和已有实绩。

## 单餐授权契约

以下是能力名称和字段说明。按当前 `bytime_connect` 的 `desktopSync`、宿主工具参数定义及本机实际响应判断支持范围。旧连接可继续用已有功能。任一必要声明缺失时只读核对，不向旧工具补传新版参数。

| 操作 | 所需声明和核对 |
| --- | --- |
| 将分析与已采纳计划一起记入 | `reviewMealTask = explicit/1`，且 `bytime_resolve_analysis` 接受 `taskId`。仅待确认分析可选“确认记入”。同日同餐别有多个待办时先让用户选。旧连接见[餐图流程](meal-review.md) |
| 首次允许电脑接收 | `reviewMealRelease = per-meal-device`，宿主提供 `bytime_resolve_analysis` 的参数定义，含“同步已记餐食”、布尔参数 `syncMeal` 和字符串参数 `recipientVersion` |
| 允许接收更正后的分量 | 还需 `revisedPhotoMeal = reviewed/1` 和支持 `verifiedPortions` 对象的工具定义。仅原餐的食材编号、名称、顺序、餐别、整锅出锅重及已有计划关联不变时可用 |
| 电脑接收更正 | 电脑已授权餐食和分析，同步服务同时支持分析、按设备单餐授权、关联原任务和分量更正。仅在本次下载明确协商并得到 `reviewed/1` 回应后，才处理 `releasedMeals` 中标为 `revision = confirmed` 的那一餐 |

1. 同一账号下读同日 `bytime_analyses` 和 `bytime_history` 完整明细。核对版本相同，照片分析已记入，`recordIds` 只有一个原餐编号，无其他分析引用该餐，同餐别没有第二份实绩。若有 `taskId`，必须对应唯一已完成的原用餐计划。原分析份量与正式日记不同时，按日记实吃调用 `bytime_estimate_meal`，核对能量和三大营养素。
2. `mealRecipients.eligible` 为本次可接收台数，`approved` 为当前已授权台数。只有全部获准且 `released` 和原餐的 `reviewSync` 都为真才可说明已授权。可接收台数为零、仅部分电脑获准或结果矛盾时不签发。电脑替换后旧餐可能仍保留 `reviewSync`。有可接收的电脑且本次获准台数为零时，向用户重新确认。
3. 单独确认后仅调用 `bytime_resolve_analysis` 的“同步已记餐食”。携带原 `date`、分析 `id`、最新日记 `version`、`syncMeal=true` 和当前 `mealRecipients.revision` 对应的 `recipientVersion`。分量已变时另传 `verifiedPortions`，字段仅含原餐 `id`、按原食材顺序排列的完整 `grams` 数组和整锅分餐时的 `portionGrams`。不附原图、备注、登录信息、设备清单或其他字段。
4. 回读当天，核对版本只增一、回执编号是原餐编号、实吃与营养和其余日记保持不变、当前授权台数与本次确认一致且接收人修订值已更新。丢回执不能仅凭台数宣布成功。经用户要求重查时沿用原请求和原接收人修订值，先读取现状。已写入但响应丢失时，须核对同一请求的重复回执。不可用新授权重放旧决定。
5. `authorizedForSync` 表示已核对私有日记的单餐许可。`desktop: 'unverified'` 表示没有电脑落库凭据。切换账号、跨午夜、改期或撤权后，丢弃旧预览并重读需要处理的原日期。内部编号、版本和接收人修订值留在宿主中。

## 只读与失败

“假如我明天加一组会怎样”“原本想练腿”“这个例子帮我看看”均不写入。授权不足、工具缺失或被撤权时停止，告诉用户缺少哪一步。若写入后网络中断，先回查，不能确认时说“写入结果待核对”，不自动换编号重发。
