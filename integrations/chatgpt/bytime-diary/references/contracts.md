# 最小工具契约

以下均为虚构示例。编号、版本和日期从实际读取结果取得。返回值只列本步所需字段。工具名表示已授权宿主中同名工具，不能将示例作为新用户的初始数据。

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

要求保留明确的餐图分析时，先查重复，再调用 `bytime_save_analysis`。例如

```json
{"date":"2025-04-23","summary":"蒸蛋一份","limits":"用油和份量未核对","analysis":{"kind":"餐食照片","basis":["按小碗估计"],"dish":{"slot":"晚餐","description":"蒸蛋一小碗"}}}
```

回查 `bytime_analyses({"end":"2025-04-23","days":1})`，找到分析编号和当前版本，正式摄入保持原样。用户同意“只保存这张分析”时用 `bytime_resolve_analysis({"date":"2025-04-23","id":"sample-dish","version":5,"action":"仅留分析"})`。确认记入前如有改量，先向用户核对修订草稿，现有工具不支持修订时不要确认旧值。视频分析只保存标注，组数依据本人实述和已有实绩。

## 只读与失败

“假如我明天加一组会怎样”“原本想练腿”“这个例子帮我看看”均不写入。授权不足、工具缺失或被撤权时停止，告诉用户缺少哪一步。若写入后网络中断，先回查，不能确认时说“写入结果待核对”，不自动换编号重发。
