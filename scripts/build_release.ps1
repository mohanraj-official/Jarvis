# Builds a JARVIS release (prompt 18 §5):
#   clean -> uv sync --frozen -> full test suite -> icon -> PyInstaller -> smoke test
#   -> Inno Setup installer -> SHA-256 checksums.
# Output: build\release\JARVIS-<version>-setup.exe and SHA256SUMS.txt
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\build_release.ps1 [-SkipTests]
param([switch]$SkipTests)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

function Step($name) { Write-Host "== $name ==" -ForegroundColor Cyan }
function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed (exit $LASTEXITCODE)" } }

$version = (uv run python -c "import jarvis; print(jarvis.__version__)").Trim(); Check "reading the version"
Write-Host "JARVIS $version"

Step "clean"
foreach ($d in "build\dist", "build\work", "build\release") {
    if (Test-Path $d) { Remove-Item -Recurse -Force $d }
}
New-Item -ItemType Directory -Force build\release | Out-Null

Step "dependencies (locked)"
uv sync --frozen; Check "uv sync"

if (-not $SkipTests) {
    Step "tests"
    powershell -ExecutionPolicy Bypass -File scripts\check.ps1; Check "scripts\check.ps1"
}

Step "icon"
uv run python scripts\make_icon.py; Check "make_icon"

Step "PyInstaller"
uv run pyinstaller packaging\jarvis.spec --noconfirm --distpath build\dist --workpath build\work --log-level WARN
Check "PyInstaller"

Step "smoke test (built folder)"
uv run python scripts\smoke_test_build.py build\dist\JARVIS | Tee-Object -FilePath build\release\smoke_test.json
Check "smoke test"

Step "installer"
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 is not installed (winget install --id JRSoftware.InnoSetup -e --scope user)" }
& $iscc /Q "/DAppVersion=$version" "/DSourceDir=$PWD\build\dist\JARVIS" "/DOutputDir=$PWD\build\release" packaging\installer.iss
Check "Inno Setup"

Step "checksums"
$files = Get-ChildItem build\release\*.exe
$lines = $files | ForEach-Object { "{0}  {1}" -f (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower(), $_.Name }
$lines | Set-Content -Encoding ascii build\release\SHA256SUMS.txt
$lines | ForEach-Object { Write-Host $_ }
$files | ForEach-Object { Write-Host ("{0}: {1:N1} MB" -f $_.Name, ($_.Length / 1MB)) }
Write-Host "Release ready in build\release" -ForegroundColor Green
