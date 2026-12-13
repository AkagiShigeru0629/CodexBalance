param(
    [string]$ShortcutPath = "",
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$TargetExe = Join-Path $ProjectRoot "dist\CodexBalanceRuntime\CodexBalanceOverlay.exe"
$WorkingDirectory = Split-Path -Parent $TargetExe
if ([string]::IsNullOrWhiteSpace($ShortcutPath)) {
    $Desktop = [Environment]::GetFolderPath("Desktop")
    $ShortcutPath = Join-Path $Desktop "Codex Balance.lnk"
}

if ($DryRun) {
    Write-Output "SHORTCUT_NAME=Codex Balance.lnk"
    Write-Output "SHORTCUT_PATH=$ShortcutPath"
    Write-Output "TARGET=$TargetExe"
    Write-Output "WORKING_DIRECTORY=$WorkingDirectory"
    exit 0
}

if (-not (Test-Path -LiteralPath $TargetExe -PathType Leaf)) {
    throw "CodexBalanceOverlay.exe was not found. Run scripts\build.ps1 first."
}

$Shell = New-Object -ComObject WScript.Shell
$Shortcut = $Shell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $TargetExe
$Shortcut.WorkingDirectory = $WorkingDirectory
$Shortcut.IconLocation = "$TargetExe,0"
$Shortcut.Description = "Codex Balance"
$Shortcut.Save()
Write-Output "Shortcut created: $ShortcutPath"
