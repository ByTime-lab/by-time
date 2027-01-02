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
    if ($InstallDependencies) {
        & $python.Source @prefix -m pip install -r requirements-desktop.txt
        if ($LASTEXITCODE -ne 0) { throw '桌面依赖安装失败。' }
    }
    $options = @(
        '--onedir', '--windowed', '--name', 'ByTime',
        '--distpath', $dist, '--workpath', (Join-Path $stage 'work'),
        '--specpath', $stage,
        '--icon', (Join-Path $root 'frontend/brand.ico'),
        '--add-data', ((Join-Path $root 'frontend') + ':frontend'),
        '--add-data', ((Join-Path $root 'data') + ':data'),
        '--exclude-module', 'cefpython3', '--exclude-module', 'PyQt5',
        '--exclude-module', 'PyQt6', '--exclude-module', 'PySide6'
    )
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
