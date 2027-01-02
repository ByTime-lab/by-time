# 本机姿态模型和运行库

- 运行库为 Google MediaPipe Tasks Vision 0.10.21，取自 [版本包](https://registry.npmjs.org/@mediapipe/tasks-vision/-/tasks-vision-0.10.21.tgz)。这里保留未修改的 `vision_bundle.mjs` 以及 WebAssembly 文件。版本包 SHA-512 为 `4ee84a1fe72b79dab8ccb92c19b62b9ef27568b21631ce6bd141f0cf1cea978047102270200a0147ad59aeac06396e99992048cd4d6de15b4a8fc85bc4568a78`。许可见同目录的 `LICENSE`。
- 模型为 [Google MediaPipe Pose Landmarker Lite，float16 第 1 版](https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task)。SHA-256 为 `59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a`。SDK 与模型配置见 [Pose Landmarker 官方文档](https://developers.google.com/edge/mediapipe/solutions/vision/pose_landmarker?tab=Web)。
- 运行时从应用自己的地址读取模型和运行库。待分析视频由浏览器经文件对象访问。
- 动作报告在抽取的关键帧上用 [Google MediaPipe Pose Landmarker Full，float16 第 1 版](https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task) 交叉核对不同裁切下的关节位置。原文件保留不变，SHA-256 为 `5134a3aad27a58b93da0088d431f366da362b44e3ccfbe3462b3827a839011b1`。模型和运行库均在本机执行。
