# 公开体能榜单来源

当前 [公开成绩快照](../data/performance_leaderboards.json) 收录 54 个分榜、276 条成绩，其中力量举占 48 个分榜。榜首数值用于查看对应项目的公开高水平成绩。每个分榜有单独的项目、测试口径、分组、参考日期和来源链接。计时按秒保存并取较小值，负重按公斤保存并取较大值。比赛样本仅代表所列项目与分组，个人能力评价使用个人测量与同条件变化。

| 来源 | 分榜 | 取值方法 |
| --- | --- | --- |
| [国际力量举联合会男子成绩](https://goodlift.info/onecompetition.php?cid=1046&lid=0) · [女子成绩](https://goodlift.info/onecompetition.php?cid=1045&lid=0) | 2025 开姆尼茨世界经典力量举锦标赛，男子公开组与女子公开组各八个体重级别，各分深蹲、卧推和硬拉 | 取官方最终表中有有效总成绩的选手，按单项名次选取每组前五及其最高有效试举。新增分榜在第五名同重时一同收录，比重相同的来源顺序沿用官方单项名次。参考日期为锦标赛结束日 2025 年 6 月 15 日。 |
| [世界田联男子一千米](https://worldathletics.org/records/all-time-toplists/middlelong/1000-metres/outdoor/men/senior) · [世界田联女子一千米](https://worldathletics.org/records/all-time-toplists/middlelong/1000-metres/outdoor/women/senior) | 男、女成年组室外赛道一千米，各按运动员历史最好成绩 | 取前五名电子计时结果，保留原始百分秒精度，手工计时分列在来源页。参考日期为收录日 2026 年 12 月 9 日。世界田联于 2026 年 9 月确认男子榜首成绩。 [纪录公告](https://worldathletics.org/news/press-releases/ratified-world-records-kiplimo-tharp-wanyonyi) |
| [概念二划船机男子](https://log.concept2.com/rankings/2026/rower/1000?gender=M) · [概念二划船机女子](https://log.concept2.com/rankings/2026/rower/1000?gender=F) · [概念二滑雪机男子](https://log.concept2.com/rankings/2026/skierg/1000?gender=M) · [概念二滑雪机女子](https://log.concept2.com/rankings/2026/skierg/1000?gender=F) | 2026 赛季固定式划船机与滑雪机一千米，男、女成年非适应性组 | 收录设备核验或比赛成绩，取同人最佳。固定式划船成绩沿用原榜机器类型 `R`，筛去滑轨和动态机型。参考日期是赛季结束日 2026 年 4 月 30 日。 [概念二计分说明](https://log.concept2.com/rankings/) · [赛季及核验说明](https://log.concept2.com/help) |

力量举男子体重级别为 59、66、74、83、93、105、120 公斤级和超过 120 公斤组。女子为 47、52、57、63、69、76、84 公斤级和超过 84 公斤组。数据用 `division` 记录分组，`weightClassKg` 记录级别边界，`weightClassOpen` 标明是否为超过该边界的无上限组。普通级别包含本级上限，无上限组只接受超过阈值的体重。以比赛称重及参赛组别为准。 [国际力量举联合会技术规则](https://www.powerlifting.sport/rules/codes/info/technical-rules)

混合体能赛的中途分段受前序运动量和组别负重影响。单项比赛或设备测试的成绩须按自己的口径读取。安德玛东京版的公开页面提供动作规则和计分表，尚缺可据以排列个人前五名的公开实测资料。其余项目在获得同口径实测数据后可补入分榜。 [混合体能赛单人规则](https://maintain.hyrox.com/rulebooks/HYROX_RulebookSingles_EN.pdf) · [安德玛东京体测成绩规则](https://combine.underarmour.co.jp/score)

后续接入线上用户时，使用分榜对应的协议和分组确认同条件成绩，例如力量举的级别和有效试举判定、器械测试的机型、距离和核验方式。有公示授权、可核对来源的成绩才纳入相应榜单。账号标识与回执用来去重并支持撤回和校正，用户可用显示名参榜。公开赛事成绩与用户上传记录各自保留来源，以便后续验证和维护。
