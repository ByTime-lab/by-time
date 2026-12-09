# 技术结构

Python 标准库进程提供静态页面和同源接口，SQLite 保存用户记录。浏览器端使用原生脚本及矢量图标，不加载外部运行依赖。服务器只监听本机回环地址。

| 模块 | 职责 |
| --- | --- |
| `server.py`、`backend/store.py` | 接口、档案隔离、业务校验及数据库写入 |
| `backend/formulas.py`、`coach.py` | 餐食解析与营养计算、训练统计和本地规则反馈 |
| `backend/planning.py`、`journal.py` | 目标草案、有效期历史、按日完整性和复盘比较 |
| `backend/modelservice.py` | 文字服务配置、当前账户保护的密钥、确认后的连接测试与复盘调用 |
| `frontend/`、`data/` | 页面与交互、运动及食物目录 |
| `tests/`、`scripts/` | 临时数据库接口回归、浏览器检查及 Windows 启动入口 |

## 接口分工

`?mode=demo|personal` 决定数据所属档案。档案中的 `viewMode` 决定记录或目标视图。改变视图不复制记录，不会切换数据所有者。

| 路径 | 用途 |
| --- | --- |
| `/api/state`、`/api/profile` | 读取档案、当日状态及目录，更新基础设置、模式和已排序的目标 |
| `/api/energy`、`/api/nutrition-day` | 按日期读取生效目标、差额所需数值及状态，保存或撤销当日记完确认 |
| `/api/plan`、`/api/plan/apply` | 生成草案，确认后采纳所选能量或动作 |
| `/api/review`、`/api/review/generate` | 读取本地复盘与待发送摘要，确认后向配置的文字模型发送 |
| `/api/model`、`/api/model/test` | 管理当前档案的文字服务配置，按次授权测试 |
| `/api/export` | 导出当前档案的结构化记录，不导出密钥 |

照片和视频只在选择文件的浏览器中预览。服务不会把它们附加到文字复盘请求。
