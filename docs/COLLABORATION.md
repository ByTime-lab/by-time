# 在 GitHub 协作

## 第一次在 Windows 使用

公开仓库 [ByTime-lab/by-time](https://github.com/ByTime-lab/by-time) 可以直接克隆。维护者可为经常协作的朋友配置 `Write` 权限。其他贡献者可在自己的 GitHub 账号下派生仓库，再向主仓库发起拉取请求。每台电脑安装 Git 和 Python 3，本项目在 Python 3.13 上验证过。

在计划放代码的目录里运行以下命令。希望步时的缓存也在 D 盘时，从 D 盘的目录开始。

```powershell
git clone https://github.com/ByTime-lab/by-time.git
Set-Location .\by-time
python server.py --port 8765
```

在自己的电脑打开[本机步时](http://127.0.0.1:8765/)。也可按项目首页说明使用专用窗口。仓库负责同步源代码，每台电脑的 SQLite、餐食照片和模型配置由该电脑自己保存。

## 开始一次改动

朋友和 Codex 都从 GitHub 上已合并的 `main` 开始。以下命令适用于没有待保留改动的工作区，新任务换用不同的分支名。

```powershell
git status --short --branch
git fetch origin main
git rev-parse --short origin/main
git switch -c fix/nutrition-calendar origin/main
```

Codex 工作分支使用 `codex/` 前缀。已有任务先查看当前分支的提交和差异，再整合远程的新提交。遇到另一项未提交的工作时，可在从最新 `origin/main` 建立的独立工作树中继续。并行预览时可以用 `python server.py --port 8766 --db .cache/dev-test.sqlite3` 启动独立的测试实例。

改完运行 `./scripts/test.ps1`，改动了页面或交互时用 `./scripts/test.ps1 -Browser`。准备发起拉取请求前，再抓取主仓库的 `main`。如果主仓库继续前进，就在任务分支整合新提交并重测。把任务分支推送到有写入权限的仓库，在 GitHub 提交面向步时主仓库 `main` 的拉取请求，附上 Windows 复现步骤和测试结果。直接克隆主仓库时，`origin` 指向主仓库。使用派生仓库时，可以另设 `upstream` 指向主仓库，并在命令中相应替换远程名及分支引用。

## 接收朋友已合并的更新

工作区可以安全切换时，更新本地 `main`。

```powershell
git switch main
git pull --ff-only origin main
```

更新后停止正在运行的本机步时服务，从同一个目录重新启动，再刷新页面。用 `python server.py` 或 `./scripts/start.ps1` 在终端运行时，按 Ctrl+C 停止后即可重新启动。浏览器使用 `127.0.0.1` 上的服务，后台进程仍在运行时，重新打开标签页会继续访问该进程。

用源码桌面入口开发时，在托盘选择「退出步时」，拉取后重新运行 `./scripts/desktop.ps1`。预览包可用 `./scripts/build-desktop.ps1 -StageOnly` 单独打包，脚本会输出新程序的路径。更新正式本机包时，先将源码推到 GitHub，再在 Windows 上运行 `./scripts/update-desktop.ps1 -SourceRef refs/heads/main`。待审核分支和版本标签也可传完整 Git 引用。更新脚本会检查当前提交、用独立临时档案验证新版，并在旧版可追溯时替换 `.cache/desktop-release/ByTime` 下的程序。用户数据和缓存使用原来配置的目录，便携版换目录前可通过 `--data-dir` 继续指定原数据所在的位置。

## 同步与回退

每轮通过测试后，将该轮改动提交并推送到 GitHub 的任务分支，在拉取请求记录测试范围和提交编号。维护者审核后合入主分支。过去的版本可按提交编号查看或重新打包。如需撤销已合并的普通提交，从最新主分支新建任务分支，运行 `git revert <提交编号>`，测试后提交新的拉取请求。Git 历史同步源码，健身照片等个人数据仍由本机保存。

私有训练推荐服务独立发布。公开主仓库只保留固定回环地址的接口适配层。开发自测时，在同一台电脑启动训练服务，再为步时进程配置 `BYTIME_TRAINING_ENGINE_PORT`。两边分别记录提交编号，回退公开客户端时核对它支持的服务接口版本。
