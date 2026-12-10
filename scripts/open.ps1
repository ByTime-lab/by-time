[CmdletBinding()]
param(
    [ValidateRange(1, 65535)]
    [int] $Port = 8765,
    [switch] $ServerOnly
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$cache = Join-Path $root '.cache'
$url = 'http://127.0.0.1:{0}/' -f $Port

function Test-ByTime {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Method Head -Uri $url -TimeoutSec 1
        return ($response.StatusCode -eq 200 -and ($response.Headers['Server'] -join '') -match '^ByTime/')
    } catch {
        return $false
    }
}

if (-not (Test-ByTime)) {
    $python = Get-Command python -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    $arguments = '"{0}" --port {1}' -f (Join-Path $root 'server.py'), $Port
    if (-not $python) {
        $python = Get-Command py -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $python) { throw '需要安装 Python 3 并将其添加到 PATH。' }
        $arguments = "-3 $arguments"
    }
    $null = New-Item -Path $cache -ItemType Directory -Force
    $serverLog = Join-Path $cache "server-$Port.stderr.log"
    $process = Start-Process -FilePath $python.Source -ArgumentList $arguments -WorkingDirectory $root `
        -WindowStyle Hidden -RedirectStandardOutput (Join-Path $cache "server-$Port.stdout.log") `
        -RedirectStandardError $serverLog -PassThru
    $ready = $false
    for ($attempt = 0; $attempt -lt 10; $attempt++) {
        if (Test-ByTime) { $ready = $true; break }
        if ($process.HasExited) { break }
        Start-Sleep -Milliseconds 250
    }
    if (-not $ready) { throw "步时未能启动。请查看 $serverLog" }
}

Write-Output $url
if ($ServerOnly) { return }

$browser = @(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe"
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe"
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
) | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
if (-not $browser) { throw "需要安装 Chrome 或 Edge 才能打开步时专用窗口。也可以手动打开 $url" }

$profilePath = Join-Path $cache 'browser-profile'
$diskCache = Join-Path $cache 'browser-disk'
$browserTemp = Join-Path $cache 'browser-tmp'
$null = New-Item -Path $profilePath, $diskCache, $browserTemp -ItemType Directory -Force
$previousTemp = $env:TEMP
$previousTmp = $env:TMP
try {
    $env:TEMP = $browserTemp
    $env:TMP = $browserTemp
    $browserArguments = '--user-data-dir="{0}" --disk-cache-dir="{1}" --app="{2}" --no-first-run' -f $profilePath, $diskCache, $url
    Start-Process -FilePath $browser -ArgumentList $browserArguments -WorkingDirectory $root
} finally {
    $env:TEMP = $previousTemp
    $env:TMP = $previousTmp
}
