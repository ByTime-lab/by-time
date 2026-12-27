# 技术结构

Python 标准库进程提供静态页面和同源接口，SQLite 保存用户记录。浏览器端使用原生脚本及矢量图标，不加载外部运行依赖。服务器只监听本机回环地址。

服务临时目录位于项目 `.cache/tmp`。打包饮食时，小压缩包先建在内存，超过 4 MiB 使用 `.cache/archive` 中的临时文件，传输结束后关闭并清理。页面、模型资源和应用数据使用 `Cache-Control: no-store`。Windows 专用窗口使用同一项目下的 `.cache/browser-profile`、`.cache/browser-disk` 和 `.cache/browser-tmp`。

Windows 桌面入口使用 pywebview 和 WebView2，通过独立的本机回环端口打开同一套页面和接口。窗口退出时关闭它启动的服务。程序资源与可写数据路径独立，源码版默认读取项目里的 SQLite，WebView2 配置、服务临时文件和导出缓存均可放在 D 盘。目录包使用 PyInstaller，包含页面、食物和动作资料及姿态识别资源。

| 模块 | 职责 |
| --- | --- |
| `server.py`、`backend/store.py` | 接口、档案隔离、业务校验及数据库写入 |
| `backend/daily_tasks.py`、`frontend/daily-tasks.js` | 用本机时间、日程偏好及实际记录生成有顺序的日程和当前任务。用户手动选择的任务留在当前页面 |
| `backend/training_text.py`、`backend/workout_import.py`、`frontend/training-import.js` | 在本机解析文字与目标区间，按动作核对阶段和实做数值，确认后整批保存 |
| `backend/exercise_catalog.py` | 按档案读取与登记自建动作，同名校验和训练写入共用一个事务 |
| `backend/workout_sets.py`、`frontend/focus.js` | 逐组完成与撤销、单组差异拆分和替换待练组，前端管理休息计时与未提交输入 |
| `backend/local_agenda.py`、`backend/schedule.py`、`backend/calendar_file.py` | 读取本机日程、解析单次事件、计算冲突和复核改期 |
| `backend/device_data.py`、`frontend/local-agenda.js` | 归一化每日健康文件、检查冲突与来源、呈现已保存的个人趋势 |
| `backend/reminders.py`、`desktop_reminders.py` | 依据本机时间和任务状态生成提醒。网页与桌面托盘共享事务和去重记录 |
| `backend/formulas.py`、`coach.py` | 餐食解析与营养计算、训练统计和本地规则反馈 |
| `backend/planning.py`、`journal.py` | 目标草案、有效期历史、按日完整性和复盘比较 |
| `backend/workout_summary.py`、`reports.py`、`frontend/share-card.js` | 复盘和分享按动作归并相同剂量的组次。卡片按勾选字段单独读取汇总，预览和保存共用本机画布。个人文本导出走独立的日记报告 |
| `backend/muscle_atlas.py`、`body_heatmap.py` | 动作分工、解剖分区与合并肌群的去重、加权组、近七天负担和强度记录覆盖 |
| `frontend/muscle-drawing.js`、`body-heatmap.js` | 正背面表层及深层图、局部放大、选肌肉查动作和训练日历联动 |
| `backend/modelservice.py` | 模型服务配置、当前账户保护的密钥、经确认的模型调用 |
| `backend/training_planner.py`、`backend/training_plan_model.py` | 分类目标、分化配置、本地推荐、模型摘要及结果校验 |
| `backend/foodvision.py`、`frontend/squat.js` | 饮食照片识别草稿、本机深蹲识别与视频结果复核 |
| `frontend/`、`data/` | 页面与交互、运动及食物目录 |
| `tests/`、`scripts/` | 临时数据库接口回归、浏览器检查及 Windows 启动入口 |

## 接口分工

`?mode=demo|personal` 决定数据所属档案。档案中的 `viewMode` 决定记录或目标视图。改变视图不复制记录，不会切换数据所有者。

| 路径 | 用途 |
| --- | --- |
| `/api/state`、`/api/profile` | 读取档案、当日状态及目录，更新基础设置、模式和已排序的目标 |
| `POST /api/workout-import/preview`、`POST /api/workout-import/apply` | 用当前档案的动作库预览，确认后写入已选组次。自建动作需另行明确选择，重试同一请求不会重复建档 |
| `PUT /api/daily-task` | 只调整指定日期的任务时间或清单状态 |
| `POST /api/workout-step` | 用 `requestId`、内容签名、全档案训练版本和立即写事务限制单次操作。完成或撤销一组，或只替换尚未完成的组 |
| `/api/schedule` | 读取日程、忙闲、设备摘要与提醒，或更新档案级设置。`busy` 与 `remove` 维护时段，`choose` 重新检查候选时段及计划后保存 |
| `POST /api/schedule/preview`、`POST /api/devices/preview` | 本机文件解析与去重，无写入。对应 `import` 端点要求预览摘要与明确确认，写事务内重新核对 |
| `POST /api/reminders/claim`、`POST /api/reminders/change` | 按档案、日期和任务领取一条提醒，或延后、取消、恢复。桌面后台在同一数据库执行相同的领取逻辑 |
| `/api/energy`、`/api/nutrition-day` | 按日期读取生效目标、差额所需数值及状态，保存或撤销当日记完确认 |
| `/api/next-meal`、`/api/next-meal/preferences` | 按当日目标、已记录摄入及饮食偏好生成本机餐食候选，提交时才保存偏好 |
| `/api/plan`、`/api/plan/apply` | 生成草案，确认后采纳所选能量或动作 |
| `/api/review`、`/api/review/generate` | 读取本地复盘与待发送摘要，确认后向配置的文字模型发送 |
| `GET /api/body-heatmap?days=7&date=年-月-日&exercise=动作编号` | 时段可选 7 或 28 天，日期与动作可省略。按当前档案验证动作，返回训练分区、整体肌群、细分区域、动作角色与未归类组数 |
| `GET /api/report` | 按日期范围返回每日明细、汇总、已完成动作、趋势、体重和负重变化。预览不写入数据 |
| `/api/model`、`/api/model/test` | 管理当前档案的文字服务配置，按次授权测试 |
| `/api/training-planner` | 读取训练分化、目标目录和草案，保存当前档案的分化与目标 |
| `POST /api/training-planner/preview` | 校验未保存的设置并生成临时本机草案，无需发起外部模型请求 |
| `/api/training-planner/model-preview`、`/api/training-planner/model-generate` | 预览接收方及发送摘要，经逐次确认后生成建议草案 |
| `/api/next-training`、`/api/next-training/parse`、`/api/next-training/preview`、`/api/next-training/apply` | 按档案目标、实际训练、恢复和单次条件生成草案。文字在本机提取为可编辑的结构化条件。只有确认后的动作才写入计划 |
| `/api/food-vision` | 逐次确认后调用已配置的饮食照片识别服务，返回待核对的菜品和分量 |
| `/api/training-video/confirm` | 复核深蹲数据后，将这一组与逐次节奏写入实际训练 |
| `/api/export` | 导出当前档案的结构化记录，不导出密钥 |

健身照片仅在本机保存、播放及导出。深蹲视频在浏览器内分析，保存实际训练时只提交确认后的次数和节奏。饮食照片仅在用户核对接收方并逐次授权后发送到已配置的图像服务。文字复盘使用独立确认的文本摘要。

## 跨仓库协作

公开主仓库维护应用、持久化和本地回退。营养资料通过固定提交的离线快照更新，识别项目独立维护输出契约和离线评测，私有训练推荐服务通过本机回环接口提供候选建议。仓库职责、字段及版本更新方式见[模块与接口](MODULES.md)。
