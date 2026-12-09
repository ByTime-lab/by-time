[CmdletBinding()]
param(
    [ValidateRange(1, 65535)]
    [int] $Port = 8765,
    [string] $Database
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$server = Join-Path $root 'server.py'
$arguments = @($server, '--port', $Port.ToString())
if ($Database) {
    $arguments += @('--db', $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Database))
}
if (Get-Command python -ErrorAction SilentlyContinue) {
    & python @arguments
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 @arguments
} else {
    throw '需要安装 Python 3 并将其添加到 PATH。'
}
exit $LASTEXITCODE
