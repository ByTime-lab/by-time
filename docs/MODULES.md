# 模块与接口

| 仓库 | 职责 |
| --- | --- |
| [by-time](https://github.com/ByTime-lab/by-time)（公开） | Windows 桌面端、页面、日记、用户授权、营养计算、训练计划采纳和本机数据。 |
| [nutrition-data](https://github.com/ByTime-lab/nutrition-data)（公开） | 食材每百克参考值、菜品与配比、来源、过敏原和资料展示。 |
| [recognition](https://github.com/ByTime-lab/recognition)（私有） | 饮食照片与训练视频输出契约、合成样例及离线评测。当前应用内的识别接入仍由主仓库交付。 |
| [training-recommender](https://github.com/ByTime-lab/training-recommender)（私有） | 训练计划排序算法、模型实验和评测，通过本机服务向主应用提供候选建议。 |

### 日程与健康数据

主仓库在本机完成每日任务排序、逐组执行、日程解析、冲突改期、提醒和设备文件适配。文件来源与日历原文不进入训练推荐接口。设备汇总不创建实际训练组，原有模型调用仍需单次确认。格式、平台限制与后续接入边界见[本机导入说明](LOCAL_IMPORTS.md)。

### 营养资料

主应用使用 `data/nutrition_reference_source.json` 固定的食材和菜品快照。该文件记录上游提交和各数据文件的校验和。运行时直接读取本地数据。

更新资料时先在营养仓库核对来源和参考值，再用 `python scripts/sync_nutrition_reference.py --commit <完整提交编号>` 更新主仓库。可以用 `python scripts/sync_nutrition_reference.py --verify` 离线校验快照。食材和菜品编号由资料库维护，主应用同时兼容已有本地编号。改动已使用的编号或营养数值时，先处理旧记录和新条目的迁移。

### 饮食照片与训练视频

`POST /api/recipes/parse` 在本机整理文字菜谱。`POST /api/meals/preview` 共用正式记餐的校验与计算，返回食材贡献、已匹配比例、可用的照片区间和整锅分餐比例。两条路径均不保存草稿。正式确认仍通过餐食写入接口。

- **饮食照片**由应用在用户核对接收方并逐次授权后发送给已配置的图像服务。模型输出菜名 `name`、克数估算 `grams`、可选区间 `minGrams`、`maxGrams` 和食材 `ingredients`。应用负责匹配 `foodId`。用户可以编辑分量和食材比例 `ratio`，也可以手动选择未匹配的食材。最终热量和营养素由应用按已确认的分量和参考值计算，再写入当日饮食。
- **深蹲视频**在应用内本机分析，草稿包含识别 `status` 和以秒计的逐次 `reps`。用户可修改次数及下蹲、停顿、起身节奏。`/api/training-video/confirm` 保存已核对的数据以及主应用动作库的 `exerciseId`。健身照片继续通过独立的本机相册管理。

识别仓库在 `contracts/` 中记录 `food-draft-v1.schema.json`、`squat-draft-v1.schema.json` 和 `squat-confirm-v1.schema.json`。使用 `python -m unittest discover -s tests -v` 在该仓库核对合成样例。主应用可独立构建和运行，识别不可用时可手动完成记录。个人图片、视频、识别密钥和私人记录留在各自授予使用范围内，均不进入 Git。

### 个性化训练推荐

「日记对照」走独立的本机第二版接口。访问 `training-planner/model-preview?engine=diary` 只生成数值预览。用户按次同意后，`training-planner/model-generate?engine=diary` 使用对应预览凭据向本机 `POST /v2/recommend` 发送摘要，端口优先使用 `BYTIME_TRAINING_ENGINE_PORT`，否则为 8776。该路径不会改发至用户配置的其他模型。除第一版字段外，按候选动作提供近期可比的 `recentSets`。返回的 `expectedSets` 仅用于显示，采纳时剔除。

有权访问独立训练仓库的开发者可以在该仓库目录运行 `python -B server.py --port 8776`。服务只监听本机，关闭后需要重新启动。应用不会安装、下载或自启动私有服务。主应用的本机分化与方法规则见[训练方法与研究依据](TRAINING_EVIDENCE.md)。

设置 `BYTIME_TRAINING_ENGINE_PORT` 后，主应用经用户确认向该端口的 `127.0.0.1` 发送 `POST /v1/recommend`。第一版摘要包含 `schemaVersion: 1`、`goals`、`candidates` 及 `signals`。其中训练及恢复信号是近期已记录的组数、负重、力量变化、主观感受、睡眠、能量达成率、静息心率和呼吸频率。缺少的信号使用 `null`。候选 `candidate` 是当前请求内的序号，关联主应用的 `exerciseId`。

推荐服务返回 `goalId`、`goalReason` 以及由候选序号、建议组数与理由组成的 `choices`。主应用校验目标和候选归属，验证建议组数，用户确认后再采纳进计划。服务未配置或不可用时可继续使用本地训练草案。训练推荐的公开数据实验、模型权重和算法实现由独立私有仓库维护。

### 桌面训练伙伴

工作台按当前档案的有效记录生成 `companion`。网页与桌面共用前端矢量绘制。桌面通过当前窗口的本机桥接传递一张 5 × 5 的透明动画帧表和系统减少动画开关。Windows 的透明置顶窗口播放待机及互动动作，隐藏后暂停。只有打开桌宠时才定时读取本机 `GET /api/companion`，用于响应其他窗口的记录和日期变化。返回值仅为绘制参数。不请求照片、外部模型或云端服务。

### 本地主项选择依据

- 最大力量目标优先练当次最重要的动作。胸部从水平推选择卧推或同模式变式。背部在器材允许时安排划船和引体向上或下拉。腿部将膝主导深蹲与后链髋铰链配对。具体动作顺序由步时维护，并根据已选专项、器材和分化调整。动作顺序对优先动作的力量进步更有影响，对增肌未见明确的顺序优势。 [ACSM 2026 立场声明](https://pmc.ncbi.nlm.nih.gov/articles/PMC12965823/) · [Nunes 等动作顺序荟萃分析](https://pubmed.ncbi.nlm.nih.gov/32077380/) · [Iversen 等训练时间效率综述](https://pubmed.ncbi.nlm.nih.gov/34125411/)
- 器材不足时从同类动作中选择，例如哑铃地板卧推、标准俯卧撑和高脚杯深蹲。上次的负重只用于同一动作，缺少可用动作时显示对应部位。 [ACSM 2026 立场声明](https://pmc.ncbi.nlm.nih.gov/articles/PMC12965823/)
- 工程实现参考 Android Health Connect 的计划课表与实际记录分层，以及 wger 和 Liftosaur 的结构化训练安排。步时使用当前分化设置生成同一份可预览、可确认的草案，本地排序规则独立维护。 [Android Health Connect](https://developer.android.com/health-and-fitness/health-connect/features/training-plans) · [wger 例程文档](https://wger.readthedocs.io/en/latest/api/routines.html) · [Liftosaur](https://github.com/astashov/liftosaur)

### 合并前验证

发往主仓库 `main` 的拉取请求运行 Windows 核心回归。测试覆盖离线营养快照、临时数据库、饮食照片识别与确认，以及深蹲计次、节奏和记录校验。饮食照片使用本机模拟服务。深蹲算法用合成姿态核对次数和节奏，浏览器用合成画面检查缺少人体时的反馈。运行所需命令与样例都在主仓库。
