# Builds the Windows app, runs a smoke test on it, and builds the installer if Inno Setup is available.
#   powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed (exit code $LASTEXITCODE)" } }

# A clean environment, so nothing from your development setup ends up in the app.
if (Test-Path .build-venv) { Remove-Item .build-venv -Recurse -Force }
python -m venv .build-venv; Check "creating the build environment"
$py = Join-Path $root ".build-venv\Scripts\python.exe"
& $py -m pip install --upgrade pip; Check "upgrading pip"
& $py -m pip install . pyinstaller; Check "installing ctxdump and PyInstaller"
& $py packaging\make_icon.py; Check "making the icons"

$version = (& $py -c "import ctxdump; print(ctxdump.__version__)").Trim()
& $py -m PyInstaller packaging\ctxdump.spec --noconfirm --clean --distpath dist --workpath build\pyinstaller
Check "PyInstaller"

# Ship the license texts with the app.
Copy-Item LICENSE, THIRD_PARTY_NOTICES.md dist\ctxdump\
& $py -m pip install pip-licenses; Check "installing pip-licenses"
$deps = (& $py -c "import re; from importlib.metadata import requires; print(' '.join(re.split(r'[<>=!~; ]', r)[0] for r in requires('ctxdump') if 'extra' not in r))").Trim().Split(' ')
& $py -m piplicenses --from=mixed --with-license-file --no-license-path --format=plain-vertical --packages @deps --output-file dist\ctxdump\THIRD_PARTY_LICENSES.txt
Check "collecting dependency licenses"

# Smoke test: one file per supported language. A grammar missing from the package would be reported.
$smoke = Join-Path $env:TEMP "ctxdump-smoke"
if (Test-Path $smoke) { Remove-Item $smoke -Recurse -Force }
New-Item -ItemType Directory $smoke | Out-Null
$samples = @{
    "a.py"  = "def f(x):`n    return x`n"
    "a.go"  = "package p`nfunc F() int { return 1 }`n"
    "A.java" = "class A { int f() { return 1; } }`n"
    "a.rs"  = "fn f() -> i32 { 1 }`n"
    "a.js"  = "function f() { return 1; }`n"
    "a.ts"  = "function f(): number { return 1; }`n"
    "a.tsx" = "const A = () => <div/>;`n"
    "a.kt"  = "fun f(): Int { return 1 }`n"
    "a.c"   = "int f(void) { return 1; }`n"
    "a.cpp" = "int f() { return 1; }`n"
}
foreach ($name in $samples.Keys) { Set-Content -Path (Join-Path $smoke $name) -Value $samples[$name] -NoNewline }
$out = (& dist\ctxdump\ctxdump.exe $smoke --level 2 -o - 2>&1 | Out-String)
if ($LASTEXITCODE -ne 0) { throw "the packaged app failed to run:`n$out" }
if ($out -match "grammar missing") { throw "a language grammar is missing from the package:`n$out" }
Write-Host "Smoke test passed."

$zip = "dist\ctxdump-$version-windows.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path dist\ctxdump\* -DestinationPath $zip
Write-Host "Built $zip"

$iscc = $null
if ($env:ISCC_PATH -and (Test-Path $env:ISCC_PATH)) {
    $iscc = $env:ISCC_PATH
}
if (-not $iscc) {
    $cmd = Get-Command iscc -ErrorAction SilentlyContinue
    if ($cmd) { $iscc = $cmd.Source }
}
if (-not $iscc) {
    $searchRoots = @($env:ProgramFiles, ${env:ProgramFiles(x86)}, "$env:LOCALAPPDATA\Programs", "C:\ProgramData\chocolatey\bin") | Where-Object { $_ -and (Test-Path $_) }
    foreach ($rootDir in $searchRoots) {
        $found = Get-ChildItem -Path $rootDir -Filter "ISCC.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($found) {
            $iscc = $found.FullName
            break
        }
    }
}

if ($iscc) {
    Write-Host "Using Inno Setup compiler: $iscc"
    & $iscc "/DAppVersion=$version" packaging\installer.iss; Check "Inno Setup"
    Write-Host "Built dist\ctxdump-setup-$version.exe"
} else {
    Write-Host "Inno Setup not found; skipping the installer (https://jrsoftware.org/isinfo.php)."
}