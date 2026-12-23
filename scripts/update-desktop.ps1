[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string] $SourceRef,
    [string] $PreviousLegacyCommit,
    [string] $PreviousLegacyRef = 'refs/heads/main',
    [switch] $InstallDependencies
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$cache = Join-Path $root '.cache'
$releaseRoot = Join-Path $cache 'desktop-release'
$installed = Join-Path $releaseRoot 'ByTime'
$stages = Join-Path $cache 'desktop-build/stages'
Get-Command git, node -CommandType Application | Out-Null

function Assert-PlainPath([string] $Path) {
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.FullName -ne [IO.Path]::GetFullPath($Path) -or
        ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "路径必须是工作区中的普通文件或目录。$Path"
    }
    return $item
}

function Get-PlainFiles([string] $Directory, [switch] $CheckPersonalData) {
    $pending = [Collections.Generic.Stack[string]]::new()
    $pending.Push((Assert-PlainPath $Directory).FullName)
    while ($pending.Count -gt 0) {
        foreach ($entry in Get-ChildItem -LiteralPath $pending.Pop() -Force) {
            if ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "发现链接，保留原目录。$($entry.FullName)"
            }
            if ($CheckPersonalData -and
                ($entry.Name -match '\.(db|sqlite|sqlite3)(-(wal|shm|journal))?$' -or
                 $entry.Name -in @('database', 'storage', 'photos', 'media', 'exports', 'desktop-webview', 'diary-webview'))) {
                throw "发现可能的个人数据，保留原目录。$($entry.FullName)"
            }
            if ($entry.PSIsContainer) {
                $pending.Push($entry.FullName)
            } else {
                $entry
            }
        }
    }
}

function Get-PackageFiles([string] $Package) {
    $packageInfo = Assert-PlainPath $Package
    $entries = @(Get-ChildItem -LiteralPath $packageInfo.FullName -Force)
    if (@($entries | Where-Object Name -notin @('ByTime.exe', '_internal', 'version.json')).Count -gt 0 -or
        !(Test-Path -LiteralPath (Join-Path $Package 'ByTime.exe') -PathType Leaf) -or
        !(Test-Path -LiteralPath (Join-Path $Package '_internal') -PathType Container)) {
        throw "目录中包含非预期内容，保留原目录。$Package"
    }
    Get-PlainFiles $Package -CheckPersonalData | Where-Object FullName -ne (Join-Path $Package 'version.json')
}

function Assert-RemoteCommit([string] $Commit, [string] $Reference) {
    if ($Commit -cnotmatch '^[0-9a-f]{40}$' -or $Reference -cnotmatch '^refs/(heads|tags)/.+$') {
        throw '请填写完整提交编号和远端分支或标签引用。'
    }
    & git -C $root check-ref-format $Reference
    if ($LASTEXITCODE -ne 0) { throw "Git 引用无效。$Reference" }
    & git -C $root fetch --quiet --no-tags origin $Reference
    if ($LASTEXITCODE -ne 0) { throw "无法核对远端版本，保留旧桌面包。$Reference" }
    $tip = & git -C $root rev-parse --verify 'FETCH_HEAD^{commit}'
    if ($LASTEXITCODE -ne 0) { throw "远端引用没有可用的提交。$Reference" }
    & git -C $root merge-base --is-ancestor $Commit $tip
    if ($LASTEXITCODE -ne 0) { throw "远端引用无法追溯到提交 $Commit，保留旧桌面包。" }
}

function Get-CleanCommit {
    $commit = & git -C $root rev-parse HEAD
    if ($LASTEXITCODE -ne 0) { throw '无法确定本地提交。' }
    & git -C $root diff --quiet HEAD --
    if ($LASTEXITCODE -ne 0) { throw '请先提交已更改的源码，再更新桌面版。' }
    $extra = @(& git -C $root ls-files --others -- frontend data)
    if ($LASTEXITCODE -ne 0 -or $extra.Count -gt 0) {
        throw '前端或资料目录中有未提交的文件，打包前请先核对。'
    }
    return $commit
}

function Get-RelativeName([string] $Base, [string] $File) {
    $prefix = $Base + [IO.Path]::DirectorySeparatorChar
    if (!$File.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw "文件路径超出打包目录。$File"
    }
    return $File.Substring($prefix.Length).Replace('\', '/')
}

function Assert-LegacyAssets([string] $Package, $Files, [string] $Commit) {
    $expected = @(& git -C $root -c core.quotepath=false ls-tree -r --name-only $Commit -- frontend data)
    if ($LASTEXITCODE -ne 0 -or $expected.Count -eq 0) { throw '找不到旧版打包所用的资源。' }
    $assets = Join-Path $Package '_internal'
    $actual = @{}
    foreach ($file in $Files) {
        if (!$file.FullName.StartsWith($assets + '\', [StringComparison]::OrdinalIgnoreCase)) { continue }
        $relative = Get-RelativeName $assets $file.FullName
        if ($relative -cmatch '^(frontend|data)/') { $actual[$relative] = $file.FullName }
    }
    if ($actual.Count -ne $expected.Count) { throw '旧版资源数量与 Git 记录不同，保留旧桌面包。' }
    foreach ($relative in $expected) {
        if (!$actual.ContainsKey($relative)) { throw "旧版资源无法匹配。$relative" }
        $gitBlob = & git -C $root rev-parse "$($Commit):$relative"
        if ($LASTEXITCODE -ne 0) { throw "找不到旧版资源。$relative" }
        $localBlob = & git -C $root hash-object "--path=$relative" -- $actual[$relative]
        if ($LASTEXITCODE -ne 0 -or $localBlob -ne $gitBlob) { throw "旧版资源与 Git 记录不同。$relative" }
    }
}

function Assert-InstalledPackage {
    if (!(Test-Path -LiteralPath $installed)) { return }
    $files = @(Get-PackageFiles $installed)
    $manifestPath = Join-Path $installed 'version.json'
    if (!(Test-Path -LiteralPath $manifestPath)) {
        if (!$PreviousLegacyCommit) { throw '旧桌面包缺少版本记录。请先核对 Git 中的旧版提交。' }
        Assert-RemoteCommit $PreviousLegacyCommit $PreviousLegacyRef
        Assert-LegacyAssets $installed $files $PreviousLegacyCommit
        return
    }
    if ($PreviousLegacyCommit) { throw '已有版本清单，通常更新无需提供旧版提交。' }
    $manifest = Get-Content -LiteralPath $manifestPath -Raw -Encoding utf8 | ConvertFrom-Json
    if ($manifest.schemaVersion -ne 1 -or !$manifest.commit -or !$manifest.sourceRef) {
        throw '旧版版本清单无效，保留原目录。'
    }
    Assert-RemoteCommit $manifest.commit $manifest.sourceRef
    $inventory = @{}
    foreach ($entry in $manifest.files) {
        if (!$entry.path -or $inventory.ContainsKey($entry.path) -or $entry.sha256 -cnotmatch '^[0-9A-F]{64}$') {
            throw '旧版文件清单无效，保留原目录。'
        }
        $inventory[$entry.path] = $entry.sha256
    }
    if ($files.Count -ne $inventory.Count) { throw '旧桌面目录有增删过的文件，保留原目录。' }
    foreach ($file in $files) {
        $relative = Get-RelativeName $installed $file.FullName
        if (!$inventory.ContainsKey($relative) -or $inventory[$relative] -ne (Get-FileHash -LiteralPath $file.FullName).Hash) {
            throw "旧桌面目录中文件有改动，保留原目录。$relative"
        }
    }
}

function Assert-DesktopClosed {
    $exe = Join-Path $installed 'ByTime.exe'
    $running = Get-Process -Name ByTime -ErrorAction SilentlyContinue | Where-Object Path -eq $exe
    if ($running) { throw '步时仍在运行。请从系统托盘退出，然后重新运行更新命令。' }
}

foreach ($path in @($root, $cache, $releaseRoot)) {
    if ($path -ne $root) { New-Item -ItemType Directory -Path $path -Force | Out-Null }
    Assert-PlainPath $path | Out-Null
}
$lockPath = Join-Path $cache 'desktop-update.lock'
if (Test-Path -LiteralPath $lockPath) { Assert-PlainPath $lockPath | Out-Null }
$lock = [IO.File]::Open($lockPath, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
try {
    Assert-DesktopClosed
    $commit = Get-CleanCommit
    Assert-RemoteCommit $commit $SourceRef
    Assert-InstalledPackage

    $build = Join-Path $PSScriptRoot 'build-desktop.ps1'
    $candidateExe = & $build -StageOnly -InstallDependencies:$InstallDependencies | Select-Object -Last 1
    $candidate = Split-Path -Parent (Assert-PlainPath $candidateExe).FullName
    $stage = Split-Path -Parent (Split-Path -Parent $candidate)
    if ($candidate -ne (Join-Path $stage 'dist/ByTime') -or
        (Split-Path -Parent $stage) -ne $stages -or (Split-Path -Leaf $stage) -cnotmatch '^[0-9a-f]{32}$') {
        throw '打包结果超出独立暂存目录，保留旧桌面包。'
    }
    $files = @(Get-PackageFiles $candidate | Sort-Object FullName)
    & node (Join-Path $root 'tests/desktop_webview.mjs') $candidateExe
    if ($LASTEXITCODE -ne 0) { throw '新版桌面验证失败，保留旧桌面包。' }
    if ((Get-CleanCommit) -ne $commit) { throw '源码在打包期间发生变化，保留旧桌面包。' }

    $manifest = [ordered]@{
        schemaVersion = 1
        commit = $commit
        sourceRef = $SourceRef
        files = @(
            foreach ($entry in $files) {
                @{path = (Get-RelativeName $candidate $entry.FullName); sha256 = (Get-FileHash -LiteralPath $entry.FullName).Hash}
            }
        )
    }
    $manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $candidate 'version.json') -Encoding utf8

    Assert-PlainPath $releaseRoot | Out-Null
    Assert-PlainPath $stage | Out-Null
    Assert-RemoteCommit $commit $SourceRef
    Assert-InstalledPackage
    Assert-DesktopClosed
    $backup = Join-Path $stage 'previous-ByTime'
    $hasPrevious = Test-Path -LiteralPath $installed
    if ($hasPrevious) { [IO.Directory]::Move($installed, $backup) }
    try {
        [IO.Directory]::Move($candidate, $installed)
    } catch {
        if ($hasPrevious -and !(Test-Path -LiteralPath $installed)) { [IO.Directory]::Move($backup, $installed) }
        throw
    }
    try {
        $null = @(Get-PlainFiles $stage)
        Remove-Item -LiteralPath $stage -Recurse -Force
    } catch {
        Write-Warning "新版已安装，但旧包或构建临时文件尚未清理。$stage"
    }
    Write-Output (Join-Path $installed 'ByTime.exe')
} finally {
    $lock.Dispose()
}
