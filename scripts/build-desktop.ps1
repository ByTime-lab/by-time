[CmdletBinding()]
param(
    [switch] $InstallDependencies,
    [switch] $StageOnly,
    [switch] $TrainingChatPreview
)

$ErrorActionPreference = 'Stop'
if ($TrainingChatPreview -and !$StageOnly) {
    throw '训练对话测试包只能在独立暂存目录构建。请同时使用 -StageOnly。'
}
$root = Split-Path -Parent $PSScriptRoot
$cacheRoot = Join-Path $root '.cache'
$buildRoot = Join-Path $cacheRoot 'desktop-build'
$releaseRoot = Join-Path $cacheRoot 'desktop-release'
$installed = Join-Path $releaseRoot 'ByTime'
$stages = Join-Path $buildRoot 'stages'
$stage = Join-Path $stages ([Guid]::NewGuid().ToString('N'))
$dist = Join-Path $stage 'dist'
$release = Join-Path $dist 'ByTime'
$temporary = Join-Path $stage 'tmp'

foreach ($path in @($cacheRoot, $buildRoot, $releaseRoot, $stages, $stage, $dist, $temporary)) {
    $directory = New-Item -ItemType Directory -Path $path -Force
    if ($directory.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "构建目录不能是链接或挂载点。$path"
    }
}
if (Test-Path -LiteralPath $installed) {
    $existingRelease = Get-Item -LiteralPath $installed -Force
    if ($existingRelease.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "打包目录不能是链接或挂载点。$installed"
    }
}

$python = Get-Command python -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
$prefix = @()
if (-not $python) {
    $python = Get-Command py -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $python) { throw '需要安装 Python 3 并将其添加到 PATH。' }
    $prefix = @('-3')
}

$buildEnv = @{
    TMP = $temporary
    TEMP = $temporary
    TMPDIR = $temporary
    PIP_CACHE_DIR = (Join-Path $buildRoot 'pip-cache')
    PYINSTALLER_CONFIG_DIR = (Join-Path $buildRoot 'configuration')
}
$previous = @{}
Push-Location -LiteralPath $root
try {
    foreach ($key in $buildEnv.Keys) {
        $previous[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
        [Environment]::SetEnvironmentVariable($key, $buildEnv[$key], 'Process')
    }
    $motionAssets = Join-Path $buildRoot 'media'
    $poseModel = Join-Path $motionAssets 'pose_landmarker_full.task'
    $poseHash = '5134a3aad27a58b93da0088d431f366da362b44e3ccfbe3462b3827a839011b1'
    $x64 = [Runtime.InteropServices.RuntimeInformation]::OSArchitecture -eq 'X64'
    $ffmpegLicense = Join-Path $motionAssets 'COPYING-FFMPEG.txt'
    $licenseHash = '3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986'
    if (([IO.Directory]::CreateDirectory($motionAssets)).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw '姿态模型目录必须为普通目录。'
    }
    if ($InstallDependencies) {
        & $python.Source @prefix -m pip install -r requirements-desktop.txt
        if ($LASTEXITCODE -ne 0) { throw '桌面依赖安装失败。' }
        if (!(Test-Path -LiteralPath $poseModel)) {
            $download = Join-Path $temporary 'pose_landmarker_full.task'
            Invoke-WebRequest -UseBasicParsing -Uri 'https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task' -OutFile $download
            if ((Get-FileHash -LiteralPath $download -Algorithm SHA256).Hash -ne $poseHash) {
                throw '下载的姿态模型未通过完整性检查。'
            }
            Move-Item -LiteralPath $download -Destination $poseModel
        }
        if ($x64 -and !(Test-Path -LiteralPath $ffmpegLicense)) {
            $download = Join-Path $temporary 'COPYING-FFMPEG.txt'
            Invoke-WebRequest -UseBasicParsing -Uri 'https://www.gnu.org/licenses/gpl-3.0.txt' -OutFile $download
            if ((Get-FileHash -LiteralPath $download -Algorithm SHA256).Hash -ne $licenseHash) {
                throw '下载的解码器许可未通过完整性检查。'
            }
            Move-Item -LiteralPath $download -Destination $ffmpegLicense
        }
    }
    $options = @(
        '--onedir', '--windowed', '--name', 'ByTime',
        '--distpath', $dist, '--workpath', (Join-Path $stage 'work'),
        '--specpath', $stage,
        '--icon', (Join-Path $root 'frontend/brand.ico'),
        '--add-data', ((Join-Path $root 'frontend') + ':frontend'),
        '--add-data', ((Join-Path $root 'data') + ':data'),
        '--add-data', ((Join-Path $root 'docs/VIDEO_RUNTIME.md') + ':docs'),
        '--add-data', ((Join-Path $root 'docs/LIFT_REPORT.md') + ':docs'),
        '--add-data', ((Join-Path $root 'docs/licenses/imageio-ffmpeg.txt') + ':docs/licenses'),
        '--exclude-module', 'cefpython3', '--exclude-module', 'PyQt5',
        '--exclude-module', 'PyQt6', '--exclude-module', 'PySide6'
    )
    if (Test-Path -LiteralPath $poseModel -PathType Leaf) {
        if (((Get-Item -LiteralPath $poseModel).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            (Get-FileHash -LiteralPath $poseModel -Algorithm SHA256).Hash -ne $poseHash) {
            throw '姿态模型应为校验通过的原文件。'
        }
        $options += @('--add-data', ($poseModel + ':pose-data'))
    } else {
        Write-Warning '未安装增强姿态模型，将使用随程序提供的轻量模型复核关键帧。'
    }
    # Windows x64 uses a pinned, separate executable. Do not pick an arbitrary
    # application on PATH or include a whole site-packages directory.
    if ($x64) {
        if (!(Test-Path -LiteralPath $ffmpegLicense -PathType Leaf) -or
            ((Get-Item -LiteralPath $ffmpegLicense).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            (Get-FileHash -LiteralPath $ffmpegLicense -Algorithm SHA256).Hash -ne $licenseHash) {
            throw '缺少完整的解码器许可。请使用 -InstallDependencies 安装桌面依赖。'
        }
        $options += @('--add-data', ($ffmpegLicense + ':docs/licenses'))
        $decoder = & $python.Source @prefix -B -c 'from backend.lift_decode import executable; print(executable())'
        if ($LASTEXITCODE -ne 0 -or !$decoder) { throw '缺少本机视频解码器。请按 requirements-desktop.txt 安装对应依赖。' }
        # Preserve the executable's upstream bytes, including on UPX-enabled hosts.
        $options += @('--add-data', ($decoder + ':transcoder'))
    }
    if ($TrainingChatPreview) {
        $options += @('--add-data', ((Join-Path $root 'tests/training_chat_sample.json') + ':tests'),
                      (Join-Path $root 'desktop_training_preview.py'))
    } else {
        $options += (Join-Path $root 'desktop.py')
    }
    & $python.Source @prefix -m PyInstaller @options
    if ($LASTEXITCODE -ne 0) { throw 'Windows 桌面打包失败。' }
    if (!(Test-Path -LiteralPath (Join-Path $release 'ByTime.exe') -PathType Leaf)) {
        throw '打包完成后未找到步时程序。'
    }
    if (!$StageOnly -and !(Test-Path -LiteralPath $installed)) {
        Move-Item -LiteralPath $release -Destination $installed
        $release = $installed
    } elseif (!$StageOnly) {
        Write-Warning '已有桌面包。新版已在临时目录生成，可用 update-desktop.ps1 完成验证和替换。'
    }
    Write-Output (Join-Path $release 'ByTime.exe')
} finally {
    foreach ($key in $buildEnv.Keys) {
        [Environment]::SetEnvironmentVariable($key, $previous[$key], 'Process')
    }
    Pop-Location
}
