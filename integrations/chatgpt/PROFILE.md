# 个人信息与计划接口

步时插件 2.4 起支持个人信息页。通过 `bytime_connect` 返回的 `profileUrl` 打开，或者在步时私有日记中点「个人」。Windows 版与插件各自保存档案，本目录不会读取桌面数据库或自动上传数据。

## 读取与预览

- `bytime_profile` 接收可选的 `date`。默认使用北京时间今天。按各项最近一次测量日期显示身高、体重、体脂率和腰围，`weights` 为近 28 天的已知体重。未测值为 `null`。
- `strength` 分列深蹲、卧推、硬拉近 90 天的最佳记录、实测单次和来源。估计值不能当成实际完成成绩。体重倍数的分母为所选日期前最近一次已知体重，包含当天。
- `nutrition` 返回配餐方式、已有固定值、估算值、有效配餐目标及缺项。资料不足时保留未知值。已有固定目标优先，切换自动估算时保留原值。
- `bytime_next_plan` 返回相同的 `profile` 和具体训练、配餐草案。预览不会修改目标、日程或训练记录。配餐和逐餐营养见[饮食接口](README.md)。

## 更新

先读取实际测量日的 `date` 和 `version`，用户明确要求保存后再用 `bytime_update_profile` 传入变化项。只补体重时不重发其他旧测量值。日期或版本冲突时重新读取并核对，禁止静默重试覆盖。

| 分组 | 内容 |
| --- | --- |
| `measurements` | 身高和腰围用厘米，体重用公斤，体脂率用百分数。年龄和性别是可选估算参数 |
| `goals` | 训练目标、目标体重、每周天数、单次分钟数和自动或固定配餐方式 |
| `maxima` | 三项实测单次最大重量，单位为公斤。同日同项会更正，不增加训练量。训练组继续使用 `bytime_log_day` |

[参数声明](profile.json)列出字段、单位范围和读写类型。[客户端](profile.mjs)只调用传入的 MCP 函数。以下示例使用已有登录连接，仅读取和预览。

```js
import {profileClient} from "./profile.mjs"
const diary = profileClient(request => client.callTool(request))
const current = await diary.read()
const draft = await diary.preview(current.date)
```

在用户主动保存的事件中调用 `diary.update(current, changes)`。返回操作结果后重新读取同日信息。同一天未变更的请求可使用原版本重放。服务端按当前登录账号隔离，不接受客户端传入账号字段。

## 本地验证

在仓库根目录使用 Node.js 24 执行 `node --experimental-strip-types --test integrations/chatgpt/*.test.mjs`。测试使用虚构资料和模拟连接，覆盖读写分离、部分更新、版本冲突和异常字段。仅运行本机测试无法验证远端登录和部署状态。
