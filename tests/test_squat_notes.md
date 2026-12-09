# 深蹲计次验证

在项目目录运行 `node --test tests/test_squat.mjs` 测试轨迹分段、两次完整动作的节奏、底部停留、遮挡、多人和不完整动作。运行 `node tests/browser_squat.mjs`，Chrome 会生成无人的短片并验证实际浏览器推理拒绝这段视频。

手工真实样片使用 **FitnessScape** 的《Squat - exercise demonstration video》，由 Wikimedia Commons 提供，采用 [知识共享署名 3.0 国际版许可](https://creativecommons.org/licenses/by/3.0/)。样片原文件未修改，浏览器截图含该样片画面。[样片信息与署名](https://commons.wikimedia.org/wiki/File:Squat_-_exercise_demonstration_video.webm) · [原始文件](https://upload.wikimedia.org/wikipedia/commons/5/5c/Squat_-_exercise_demonstration_video.webm)

把样片下载到版本控制之外的 `test-results/squat-cc-by-3.webm`，执行以下命令。使用其他已核对的样片时，可用 `BYTIME_SQUAT_EXPECTED` 设置完整深蹲次数。

```powershell
$env:BYTIME_SQUAT_FIXTURE = 'test-results/squat-cc-by-3.webm'
node tests/browser_squat.mjs
```

此样片手工核对为一次完整下蹲再起身。浏览器输出约 0.6 秒下蹲、0.3 秒底部停留、1.0 秒起身，并可跳转到该次动作。单个样片不足以评估不同机位、遮挡程度和动作幅度下的准确率。
