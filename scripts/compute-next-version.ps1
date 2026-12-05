param(
    [ValidateSet("patch", "minor", "major")]
    [string]$BumpType = "patch",
    [ValidateSet("release", "dev")]
    [string]$Channel = "release",
    [string]$ExplicitVersion = "",
    [switch]$Apply,
    [switch]$DryRun,
    [string]$NotesOutPath = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $RepoRoot

$FrontendPkgPath = Join-Path $RepoRoot "frontend\package.json"
$FrontendLockPath = Join-Path $RepoRoot "frontend\package-lock.json"
$RootPkgPath = Join-Path $RepoRoot "package.json"
$BackendConfigPath = Join-Path $RepoRoot "backend\app\core\config.py"

$FrontendPkg = Get-Content -Raw -Encoding UTF8 $FrontendPkgPath | ConvertFrom-Json
$BaseVersion = [string]$FrontendPkg.version
if ($BaseVersion -notmatch '^(\d+)\.(\d+)\.(\d+)(?:-dev\.(\d+))?$') {
    throw "Phien ban goc trong frontend/package.json khong hop le: $BaseVersion"
}

$Major = [int]$Matches[1]
$Minor = [int]$Matches[2]
$BasePatch = [int]$Matches[3]

# Resolve explicit version (parameter or pushed git tag vX.Y.Z / vX.Y.Z-dev.N)
$ResolvedExplicit = ""
if ($ExplicitVersion -and $ExplicitVersion.Trim()) {
    $ResolvedExplicit = $ExplicitVersion.Trim().TrimStart("v", "V")
} elseif ($env:GITHUB_REF_TYPE -eq "tag" -and $env:GITHUB_REF_NAME -match '^v(\d+\.\d+\.\d+(?:-dev\.\d+)?)$') {
    $ResolvedExplicit = $Matches[1]
}

if ($ResolvedExplicit) {
    if ($ResolvedExplicit -notmatch '^(\d+)\.(\d+)\.(\d+)(?:-dev\.(\d+))?$') {
        throw "Phien ban chi dinh khong hop le (phai co dang X.Y.Z hoac X.Y.Z-dev.N): $ResolvedExplicit"
    }
    $NextVersion = $ResolvedExplicit
    $NextTag = "v$NextVersion"
    if ($NextVersion -match '-dev\.') {
        $Channel = "dev"
    }
} else {
    $NextVersion = ""
    $NextTag = ""
}

# Scan all existing semver tags (stable vX.Y.Z and dev vX.Y.Z-dev.N)
$AllTags = @(& git tag -l "v*" 2>$null)
$LastStableTag = ""
$MaxMajor = $Major
$MaxMinor = $Minor
$MaxPatch = $BasePatch

$StableTags = @()
$DevTags = @()
foreach ($t in $AllTags) {
    $trimmed = "$t".Trim()
    if ($NextTag -and $trimmed -eq $NextTag) {
        continue
    }
    if ($trimmed -match '^v(\d+)\.(\d+)\.(\d+)$') {
        $StableTags += [PSCustomObject]@{
            Tag = $trimmed
            Major = [int]$Matches[1]
            Minor = [int]$Matches[2]
            Patch = [int]$Matches[3]
        }
    } elseif ($trimmed -match '^v(\d+)\.(\d+)\.(\d+)-dev\.(\d+)$') {
        $DevTags += [PSCustomObject]@{
            Tag = $trimmed
            Major = [int]$Matches[1]
            Minor = [int]$Matches[2]
            Patch = [int]$Matches[3]
            Dev = [int]$Matches[4]
        }
    }
}

if ($StableTags.Count -gt 0) {
    $LatestStable = $StableTags | Sort-Object Major, Minor, Patch -Descending | Select-Object -First 1
    $LastStableTag = $LatestStable.Tag
    if (
        ($LatestStable.Major -gt $Major) -or
        ($LatestStable.Major -eq $Major -and $LatestStable.Minor -gt $Minor) -or
        ($LatestStable.Major -eq $Major -and $LatestStable.Minor -eq $Minor -and $LatestStable.Patch -ge $BasePatch)
    ) {
        $MaxMajor = $LatestStable.Major
        $MaxMinor = $LatestStable.Minor
        $MaxPatch = $LatestStable.Patch
    }
}

if (-not $NextVersion) {
    if ($BumpType -eq "major") {
        $TargetMajor = $MaxMajor + 1
        $TargetMinor = 0
        $TargetPatch = 0
    } elseif ($BumpType -eq "minor") {
        $TargetMajor = $MaxMajor
        $TargetMinor = $MaxMinor + 1
        $TargetPatch = 0
    } else {
        $TargetMajor = $MaxMajor
        $TargetMinor = $MaxMinor
        $TargetPatch = $MaxPatch + 1
    }

    if ($Channel -eq "dev") {
        $MatchingDevs = @($DevTags | Where-Object {
            $_.Major -eq $TargetMajor -and $_.Minor -eq $TargetMinor -and $_.Patch -eq $TargetPatch
        })
        $MaxDevNum = 0
        if ($MatchingDevs.Count -gt 0) {
            $MaxDevNum = ($MatchingDevs | Sort-Object Dev -Descending | Select-Object -First 1).Dev
        }
        $NextDevNum = $MaxDevNum + 1
        $NextVersion = "$TargetMajor.$TargetMinor.$TargetPatch-dev.$NextDevNum"
    } else {
        $NextVersion = "$TargetMajor.$TargetMinor.$TargetPatch"
    }
    $NextTag = "v$NextVersion"
}

$LastTag = $LastStableTag
if ($Channel -eq "dev") {
    $SortedDevs = @($DevTags | Sort-Object Major, Minor, Patch, Dev -Descending)
    if ($SortedDevs.Count -gt 0) {
        $LatestDev = $SortedDevs[0]
        if (
            -not $StableTags.Count -or
            ($LatestDev.Major -gt $MaxMajor) -or
            ($LatestDev.Major -eq $MaxMajor -and $LatestDev.Minor -gt $MaxMinor) -or
            ($LatestDev.Major -eq $MaxMajor -and $LatestDev.Minor -eq $MaxMinor -and $LatestDev.Patch -gt $MaxPatch)
        ) {
            $LastTag = $LatestDev.Tag
        }
    }
}

# Build release notes from commits since last relevant tag
if ($LastTag) {
    $CommitLines = @(& git log "$LastTag..HEAD" --pretty=format:"- %s (%h)" --no-merges 2>$null)
} else {
    $CommitLines = @(& git log -n 15 --pretty=format:"- %s (%h)" --no-merges 2>$null)
}
if (-not $CommitLines -or $CommitLines.Count -eq 0) {
    $CommitLines = @("- Cap nhat bao tri va cai thien hieu nang.")
}

$HeadingTitle = if ($Channel -eq "dev") { "## AutoReel Studio Dev $NextTag" } else { "## AutoReel Studio $NextTag" }
$ReleaseNotes = @(
    $HeadingTitle
    ""
    "### Thay doi trong phien ban nay"
) + $CommitLines

$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)

if ($NotesOutPath) {
    $NotesDir = Split-Path -Parent $NotesOutPath
    if ($NotesDir -and -not (Test-Path $NotesDir)) {
        New-Item -ItemType Directory -Path $NotesDir -Force | Out-Null
    }
    [System.IO.File]::WriteAllText($NotesOutPath, ($ReleaseNotes -join "`n"), $Utf8NoBom)
}

if ($Apply -and -not $DryRun) {
    # Update frontend/package.json (UTF-8 without BOM so Vite/PostCSS JSON.parse succeeds)
    $feRaw = ([System.IO.File]::ReadAllText($FrontendPkgPath, $Utf8NoBom)).TrimStart([char]0xFEFF)
    $feUpdated = [regex]::Replace($feRaw, '("version"\s*:\s*")([^"]+)(")', "`${1}$NextVersion`${3}", 1)
    [System.IO.File]::WriteAllText($FrontendPkgPath, $feUpdated, $Utf8NoBom)

    # Update frontend/package-lock.json root & packages[""] versions
    if (Test-Path $FrontendLockPath) {
        $lockRaw = ([System.IO.File]::ReadAllText($FrontendLockPath, $Utf8NoBom)).TrimStart([char]0xFEFF)
        $lockUpdated = [regex]::Replace($lockRaw, '(?s)^(\{\s*"name"\s*:\s*"anhtonton-frontend",\s*"version"\s*:\s*")([^"]+)(")', "`${1}$NextVersion`${3}", 1)
        $lockUpdated = [regex]::Replace($lockUpdated, '""\s*:\s*\{\s*"name"\s*:\s*"anhtonton-frontend",\s*"version"\s*:\s*"([^"]+)"', { param($m) $m.Value.Substring(0, $m.Value.LastIndexOf($m.Groups[1].Value)) + $NextVersion + '"' }, 1)
        [System.IO.File]::WriteAllText($FrontendLockPath, $lockUpdated, $Utf8NoBom)
    }

    # Update root package.json
    $rootRaw = ([System.IO.File]::ReadAllText($RootPkgPath, $Utf8NoBom)).TrimStart([char]0xFEFF)
    $rootUpdated = [regex]::Replace($rootRaw, '("version"\s*:\s*")([^"]+)(")', "`${1}$NextVersion`${3}", 1)
    [System.IO.File]::WriteAllText($RootPkgPath, $rootUpdated, $Utf8NoBom)

    # Update backend/app/core/config.py app_version
    $cfgRaw = ([System.IO.File]::ReadAllText($BackendConfigPath, $Utf8NoBom)).TrimStart([char]0xFEFF)
    $cfgUpdated = [regex]::Replace($cfgRaw, '(app_version:\s*str\s*=\s*")([^"]+)(")', "`${1}$NextVersion`${3}", 1)
    [System.IO.File]::WriteAllText($BackendConfigPath, $cfgUpdated, $Utf8NoBom)
}

if ($env:GITHUB_OUTPUT) {
    Add-Content -Path $env:GITHUB_OUTPUT -Value "next_version=$NextVersion"
    Add-Content -Path $env:GITHUB_OUTPUT -Value "next_tag=$NextTag"
    Add-Content -Path $env:GITHUB_OUTPUT -Value "last_tag=$LastTag"
    Add-Content -Path $env:GITHUB_OUTPUT -Value "channel=$Channel"
}

Write-Host "Computed $Channel version: $NextVersion (tag: $NextTag, previous tag: $(if ($LastTag) { $LastTag } else { 'none' }))"
