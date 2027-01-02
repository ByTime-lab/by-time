# 训练视频的本机组件

## 安装与核对

1. 从项目根目录执行 `./scripts/build-desktop.ps1 -StageOnly -InstallDependencies`。只在明确要求安装依赖时下载公开的姿态模型、解码器许可和依赖包。后续本机打包可运行 `./scripts/build-desktop.ps1 -StageOnly`。
2. 运行时不下载模型。Google MediaPipe Pose Landmarker Lite 随源码提供。关键帧复核优先使用官方 Full 模型的固定版本，校验失败或未安装时本机服务只提供随附的 Lite 文件。两个版本的结果可能有差异。来源见[姿态模型说明](../frontend/vendor/pose/SOURCES.md)，安装包中在 `frontend/vendor/pose`。
3. 无需安装系统命令行工具。Windows x64 桌面包单独提供经校验的 FFmpeg 命令行程序，供兼容手机编码使用。缺少它时只尝试系统可直接播放的文件。其他平台可先转为浏览器能解码的格式。
4. 如果需要更新第三方组件，请同时审查来源、版本、许可、哈希以及姿态与编码回归。解码器拒绝其他路径里同名但内容不同的程序。

## 组件来源

- [Google Pose Landmarker Full float16 第 1 版](https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task)，SHA-256 为 `5134a3aad27a58b93da0088d431f366da362b44e3ccfbe3462b3827a839011b1`。构建缓存位于 `.cache/desktop-build/media`，安装包位于 `pose-data`。
- [imageio-ffmpeg 0.8.2](https://pypi.org/project/imageio-ffmpeg/0.8.2/) 的 Windows x64 轮包 SHA-256 为 `c5d528e1daa9c17c71d7a600c31e1a0983ca739a20dd014159b2b7431b0b1ea7`。发行包的项目许可见 [BSD 2-Clause](licenses/imageio-ffmpeg.txt)。步时仅使用其中单独的解码器。
- FFmpeg 9.0.2 Essentials，Copyright (c) 2000-2026 the FFmpeg developers。取自该轮包内未修改的 `ffmpeg-win-x86_64-v9.0.2.exe`，SHA-256 为 `3256173f3f8bffd7df12227c68adf68025edb1832273a9530688a7bb1ed8edec`。通过固定参数的子进程调用，程序位于安装包 `transcoder` 目录。
- 此 FFmpeg 构建按 GNU GPL 第三版或更新版本提供，不附带担保。见[完整许可](https://www.gnu.org/licenses/gpl-3.0.txt)、[构建方说明](https://www.gyan.dev/ffmpeg/builds/)、[FFmpeg 源码](https://ffmpeg.org/download.html)和[许可说明](https://www.ffmpeg.org/legal.html)。构建时核对原文的 SHA-256 `3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986`，随程序原样附在 `docs/licenses/COPYING-FFMPEG.txt`。运行解码器的 `-L` 和 `-buildconf` 可以核对具体许可与构建配置。该包用于本地验证。若对外分发，还需准备与实际二进制一致的对应源码、构建配置及所含库的许可材料。
