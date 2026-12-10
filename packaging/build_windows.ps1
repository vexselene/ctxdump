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
    "a.py"   = "def f(x):`n    return x`n"
    "a.go"   = "package p`nfunc F() int { return 1 }`n"
    "A.java" = "class A { int f() { return 1; } }`n"
    "a.rs"   = "fn f() -> i32 { 1 }`n"
    "a.js"   = "function f() { return 1; }`n"
    "a.ts"   = "function f(): number { return 1; }`n"
    "a.tsx"  = "const A = () => <div/>;`n"
    "a.kt"   = "fun f(): Int { return 1 }`n"
    "a.c"    = "int f(void) { return 1; }`n"
    "a.cpp"  = "int f() { return 1; }`n"
}
foreach ($name in $samples.Keys) { Set-Content -Path (Join-Path $smoke $name) -Value $samples[$name] -NoNewline }

# Run it through Start-Process, writing to files: the app is a windowed program, and PowerShell turns
# anything a native command prints to stderr into an error, which hides the real message.
$outFile = Join-Path $env:TEMP "ctxdump-smoke-out.txt"
$errFile = Join-Path $env:TEMP "ctxdump-smoke-err.txt"
$exe = (Resolve-Path "dist\ctxdump\ctxdump.exe").Path
$proc = Start-Process -FilePath $exe -ArgumentList @("`"$smoke`"", "--level", "2", "-o", "-") `
    -RedirectStandardOutput $outFile -RedirectStandardError $errFile -Wait -PassThru -NoNewWindow
$out = "$(Get-Content $outFile -Raw -Encoding UTF8)$(Get-Content $errFile -Raw -Encoding UTF8)"
if ($proc.ExitCode -ne 0) { throw "the packaged app failed to run (exit code $($proc.ExitCode)):`n$out" }
if ($out -match "grammar missing") { throw "a language grammar is missing from the package:`n$out" }
Write-Host "Smoke test passed."

$zip = "dist\ctxdump-$version-windows.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path dist\ctxdump\* -DestinationPath $zip
Write-Host "Built $zip"

$iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source
if (-not $iscc) {
    foreach ($dir in @($env:ProgramFiles, ${env:ProgramFiles(x86)}, "$env:LOCALAPPDATA\Programs")) {
        $candidate = Join-Path $dir "Inno Setup 6\ISCC.exe"
        if (Test-Path $candidate) { $iscc = $candidate; break }
    }
}
if ($iscc) {
    & $iscc "/DAppVersion=$version" packaging\installer.iss; Check "Inno Setup"
    Write-Host "Built dist\ctxdump-setup-$version.exe"
} else {
    Write-Host "Inno Setup not found; skipping the installer (https://jrsoftware.org/isinfo.php)."
}