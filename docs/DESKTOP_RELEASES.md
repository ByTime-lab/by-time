# Windows 本机包源码记录

桌面包位于项目的 `.cache/desktop-release`。本机更新验证通过后清理已核实的旧程序包。下表记录此前使用过的构建源码，仓库中对应的提交可用于重新构建。个人数据库与照片随本机档案保存。

| 旧本机目录 | 可回溯的源码提交 | 版本内容 |
| --- | --- | --- |
| `ByTime` | [`43d9bbd`](https://github.com/ByTime-lab/by-time/commit/43d9bbd2293c846b44ecf21ecf82ab74bfce36ea) | Windows 图标、托盘与目标排序 |
| `ByTime-diet-20261210-115911` | [`6f438e8`](https://github.com/ByTime-lab/by-time/commit/6f438e8a82b7745f5850a4573d7af5bfc4b6d52b) | 饮食模式证据、选菜和过敏原提示 |
| `ByTime-local-photos-20261210-134526` | [`23e5e1a`](https://github.com/ByTime-lab/by-time/commit/23e5e1aca7b4f0353b42fe614d1835711114726b) | 本机相册与私有训练服务适配 |
| `ByTime-workout-sets-20261210-141906` | [`eb588ed`](https://github.com/ByTime-lab/by-time/commit/eb588ed4a27abd450b7a72c51b677f07fc46e022) | 逐组训练、阶段判断和计划预填 |
| `ByTime` | [`657a4f3`](https://github.com/ByTime-lab/by-time/commit/657a4f357773ece4b247776e6b289926a88caeed) | 营养推荐与餐食日历，标签 `desktop-2026.12.10-nutrition-ui` |

新版包内的来源清单记录本次实际使用的提交和远端引用。查看 [Git 标签](https://github.com/ByTime-lab/by-time/tags)可找到保留的桌面构建版本。训练伙伴、训练方法和菜谱分餐版使用 `desktop-2026.12.12-companion`。标签用于复现构建，个人数据库和本机相册不随标签回退。
