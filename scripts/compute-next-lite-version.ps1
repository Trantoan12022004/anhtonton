param(
    [ValidateSet("patch", "minor", "major")]
    [string]$BumpType = "patch",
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
if ($BaseVersion -notmatch '^(\d+)\.(\d+)\.(\d+)(?:-lite)?$') {
    throw "Phien ban goc trong frontend/package.json khong hop le: $BaseVersion"
}

$Major = [int]$Matches[1]
$Minor = [int]$Matches[2]
$BasePatch = [int]$Matches[3]

# Scan all existing Lite semver tags vMAJOR.MINOR.PATCH-lite
$AllTags = @(& git tag -l "v*.*.*-lite" 2>$null)
$LiteTags = @()
foreach ($t in $AllTags) {
    $trimmed = "$t".Trim()
    if ($trimmed -match '^v(\d+)\.(\d+)\.(\d+)-lite$') {
        $LiteTags += [PSCustomObject]@{
            Tag = $trimmed
            Major = [int]$Matches[1]
            Minor = [int]$Matches[2]
            Patch = [int]$Matches[3]
        }
    }
}

$NextVersion = ""
$NextTag = ""

# 1. Explicit version parameter (-ExplicitVersion X.Y.Z or X.Y.Z-lite)
if ($ExplicitVersion -and $ExplicitVersion.Trim()) {
    $ResolvedExplicit = $ExplicitVersion.Trim().TrimStart("v", "V")
    if ($ResolvedExplicit.EndsWith("-lite")) {
        $ResolvedExplicit = $ResolvedExplicit.Substring(0, $ResolvedExplicit.Length - 5)
    }
    if ($ResolvedExplicit -notmatch '^(\d+)\.(\d+)\.(\d+)$') {
        throw "Phien ban chi dinh khong hop le (phai co dang X.Y.Z hoac X.Y.Z-lite): $ExplicitVersion"
    }
    $NextVersion = "$ResolvedExplicit-lite"
    $NextTag = "v$NextVersion"
}

# 2. Branch name release/lite-vX, release/lite-vX.Y, or release/lite-vX.Y.Z
if (-not $NextVersion -and $env:GITHUB_REF_NAME -match '^release/lite-v(\d+)(?:\.(\d+))?(?:\.(\d+))?$') {
    $BMaj = [int]$Matches[1]
    $BMin = if ($Matches[2]) { [int]$Matches[2] } else { 0 }
    $BPat = if ($Matches[3]) { [int]$Matches[3] } else { 0 }

    $BranchTag = "v$BMaj.$BMin.$BPat-lite"
    $BranchTagExists = @($LiteTags | Where-Object { $_.Tag -eq $BranchTag }).Count -gt 0
    if (-not $BranchTagExists) {
        $NextVersion = "$BMaj.$BMin.$BPat-lite"
    } else {
        # Hotfix push to an already-released release/lite-vX.Y branch -> bump patch for same Major.Minor
        $SameLineTags = @($LiteTags | Where-Object { $_.Major -eq $BMaj -and $_.Minor -eq $BMin })
        $MaxSamePatch = $BPat
        if ($SameLineTags.Count -gt 0) {
            $MaxSamePatch = ($SameLineTags | Sort-Object Patch -Descending | Select-Object -First 1).Patch
        }
        $NextVersion = "$BMaj.$BMin.$($MaxSamePatch + 1)-lite"
    }
    $NextTag = "v$NextVersion"
}

# 3. Fallback: increment max existing Lite tag / package.json version by BumpType
$MaxMajor = $Major
$MaxMinor = $Minor
$MaxPatch = $BasePatch

if ($LiteTags.Count -gt 0) {
    $Latest = $LiteTags | Sort-Object Major, Minor, Patch -Descending | Select-Object -First 1
    if (
        ($Latest.Major -gt $Major) -or
        ($Latest.Major -eq $Major -and $Latest.Minor -gt $Minor) -or
        ($Latest.Major -eq $Major -and $Latest.Minor -eq $Minor -and $Latest.Patch -ge $BasePatch)
    ) {
        $MaxMajor = $Latest.Major
        $MaxMinor = $Latest.Minor
        $MaxPatch = $Latest.Patch
    }
}

if (-not $NextVersion) {
    if ($BumpType -eq "major") {
        $NextMajor = $MaxMajor + 1
        $NextMinor = 0
        $NextPatch = 0
    } elseif ($BumpType -eq "minor") {
        $NextMajor = $MaxMajor
        $NextMinor = $MaxMinor + 1
        $NextPatch = 0
    } else {
        $NextMajor = $MaxMajor
        $NextMinor = $MaxMinor
        $NextPatch = $MaxPatch + 1
    }
    $NextVersion = "$NextMajor.$NextMinor.$NextPatch-lite"
    $NextTag = "v$NextVersion"
}

# Compute previous tag (excluding NextTag itself) for release notes
$PrevTags = @($LiteTags | Where-Object { $_.Tag -ne $NextTag } | Sort-Object Major, Minor, Patch -Descending)
$LastTag = if ($PrevTags.Count -gt 0) { $PrevTags[0].Tag } else { "" }

# Build release notes from commits since last tag
if ($LastTag) {
    $CommitLines = @(& git log "$LastTag..HEAD" --pretty=format:"- %s (%h)" --no-merges 2>$null)
} else {
    $CommitLines = @(& git log -n 15 --pretty=format:"- %s (%h)" --no-merges 2>$null)
}
if (-not $CommitLines -or $CommitLines.Count -eq 0) {
    $CommitLines = @("- Cap nhat ban tinh gon AutoReel Studio Lite.")
}

$ReleaseNotes = @(
    "## AutoReel Studio Lite $NextTag"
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
}

Write-Host "Computed Lite release version: $NextVersion (tag: $NextTag, previous tag: $(if ($LastTag) { $LastTag } else { 'none' }))"
