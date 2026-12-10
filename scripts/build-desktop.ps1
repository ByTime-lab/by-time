[CmdletBinding()]
param([switch] $InstallDependencies)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$cacheRoot = Join-Path $root '.cache'
$buildRoot = Join-Path $cacheRoot 'desktop-build'
$releaseRoot = Join-Path $cacheRoot 'desktop-release'
$release = Join-Path $releaseRoot 'ByTime'
$temporary = Join-Path $buildRoot 'tmp'

foreach ($path in @($cacheRoot, $buildRoot, $releaseRoot, $temporary)) {
    $directory = New-Item -ItemType Directory -Path $path -Force
    if ($directory.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "构建目录不能是链接或挂载点。$path"
    }
}
if (Test-Path -LiteralPath $release) {
    $existingRelease = Get-Item -LiteralPath $release -Force
    if ($existingRelease.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "打包目录不能是链接或挂载点。$release"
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
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    $options = @(
        '--noconfirm', '--onedir', '--windowed', '--name', 'ByTime',
        '--distpath', $releaseRoot, '--workpath', (Join-Path $buildRoot 'work'),
        '--specpath', $buildRoot,
        '--icon', (Join-Path $root 'frontend/brand.ico'),
        '--add-data', ((Join-Path $root 'frontend') + ':frontend'),
        '--add-data', ((Join-Path $root 'data') + ':data'),
        '--exclude-module', 'cefpython3', '--exclude-module', 'PyQt5',
        '--exclude-module', 'PyQt6', '--exclude-module', 'PySide6',
        (Join-Path $root 'desktop.py')
    )
    & $python.Source @prefix -m PyInstaller @options
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Output (Join-Path $release 'ByTime.exe')
} finally {
    foreach ($key in $buildEnv.Keys) {
        [Environment]::SetEnvironmentVariable($key, $previous[$key], 'Process')
    }
    Pop-Location
}
