[CmdletBinding()]
param(
    [ValidateRange(1, 65535)]
    [int] $Port = 8767,
    [string] $DataDirectory,
    [string] $Database,
    [string] $CacheDirectory
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$arguments = @((Join-Path $root 'desktop.py'), '--port', $Port.ToString())
if ($DataDirectory) { $arguments += @('--data-dir', $DataDirectory) }
if ($Database) { $arguments += @('--db', $Database) }
if ($CacheDirectory) { $arguments += @('--cache-dir', $CacheDirectory) }

if (Get-Command python -CommandType Application -ErrorAction SilentlyContinue) {
    & python @arguments
} elseif (Get-Command py -CommandType Application -ErrorAction SilentlyContinue) {
    & py -3 @arguments
} else {
    throw '需要安装 Python 3，或直接使用已打包的 ByTime.exe。'
}
exit $LASTEXITCODE
