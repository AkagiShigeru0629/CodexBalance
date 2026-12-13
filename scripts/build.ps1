param(
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$SpecPath = Join-Path $ProjectRoot "packaging\codex_balance.spec"
$DistDir = Join-Path $ProjectRoot "dist\CodexBalanceRuntime"
$ExePath = Join-Path $DistDir "CodexBalanceOverlay.exe"
$ZipPath = Join-Path $ProjectRoot "dist\CodexBalance-win-x64.zip"
$PyInstallerArguments = @(
    "-m", "PyInstaller",
    "--noconfirm",
    "--clean",
    $SpecPath
)

if ($DryRun) {
    Write-Output "PYTHON=$Python"
    Write-Output ("PYINSTALLER_ARGS=" + ($PyInstallerArguments -join " "))
    Write-Output "WINDOWED=TRUE"
    Write-Output "SPEC=packaging\codex_balance.spec"
    Write-Output "BUILD_RESULT=dist\CodexBalanceRuntime\CodexBalanceOverlay.exe"
    Write-Output "ZIP_RESULT=dist\CodexBalance-win-x64.zip"
    exit 0
}

Set-Location $ProjectRoot
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Project virtual environment is missing. Run: python -m venv .venv"
}
if (-not (Test-Path -LiteralPath $SpecPath -PathType Leaf)) {
    throw "PyInstaller spec is missing: $SpecPath"
}

& $Python -m pytest -q
if ($LASTEXITCODE -ne 0) {
    throw "Automated tests failed. Build stopped."
}

if (Test-Path -LiteralPath $DistDir) {
    Remove-Item -LiteralPath $DistDir -Recurse -Force
}
if (Test-Path -LiteralPath $ZipPath) {
    Remove-Item -LiteralPath $ZipPath -Force
}

& $Python @PyInstallerArguments
if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $ExePath -PathType Leaf)) {
    throw "PyInstaller build failed."
}

$AssetDir = Join-Path $DistDir "overlay-assets"
New-Item -ItemType Directory -Path $AssetDir -Force | Out-Null
Copy-Item -LiteralPath "src\codex_balance\resources\overlay.js" -Destination $AssetDir -Force
Copy-Item -LiteralPath "src\codex_balance\resources\overlay.css" -Destination $AssetDir -Force
Copy-Item -LiteralPath "src\codex_balance\resources\icon.ico" -Destination $AssetDir -Force
Copy-Item -LiteralPath "README.md" -Destination $DistDir -Force
Copy-Item -LiteralPath "LICENSE" -Destination $DistDir -Force

$PreviousPlatform = $env:QT_QPA_PLATFORM
$env:QT_QPA_PLATFORM = "offscreen"
try {
    $Smoke = Start-Process -FilePath $ExePath -ArgumentList "--smoke-test" -PassThru -WindowStyle Hidden
    if (-not $Smoke.WaitForExit(15000)) {
        Stop-Process -Id $Smoke.Id -Force -ErrorAction SilentlyContinue
        throw "Packaged EXE did not finish the offscreen smoke test within 15 seconds."
    }
    if ($Smoke.ExitCode -ne 0) {
        throw "Packaged EXE smoke test returned exit code $($Smoke.ExitCode)."
    }
}
finally {
    $env:QT_QPA_PLATFORM = $PreviousPlatform
}

Compress-Archive -Path (Join-Path $DistDir "*") -DestinationPath $ZipPath -CompressionLevel Optimal
Write-Output "Build complete: $ExePath"
Write-Output "Release archive: $ZipPath"
