#!/usr/bin/env bash
# Builds the macOS app (.app, .dmg and .zip) for the chip type of the machine it runs on.
#   bash packaging/build_macos.sh
set -euo pipefail
cd "$(dirname "$0")/.."

rm -rf .build-venv
python3 -m venv .build-venv
PY=.build-venv/bin/python
"$PY" -m pip install --upgrade pip
"$PY" -m pip install . pyinstaller pip-licenses
"$PY" packaging/make_icon.py

VERSION=$("$PY" -c "import ctxdump; print(ctxdump.__version__)")
ARCH=$(uname -m)                       # arm64 (Apple Silicon) or x86_64 (Intel)
"$PY" -m PyInstaller packaging/ctxdump.spec --noconfirm --clean --distpath dist --workpath build/pyinstaller

APP=dist/ctxdump.app
SMOKE=$(mktemp -d)
printf 'def f(x):\n    return x\n'                 > "$SMOKE/a.py"
printf 'package p\nfunc F() int { return 1 }\n'    > "$SMOKE/a.go"
printf 'class A { int f() { return 1; } }\n'       > "$SMOKE/A.java"
printf 'fn f() -> i32 { 1 }\n'                     > "$SMOKE/a.rs"
printf 'function f() { return 1; }\n'              > "$SMOKE/a.js"
printf 'function f(): number { return 1; }\n'      > "$SMOKE/a.ts"
printf 'const A = () => <div/>;\n'                 > "$SMOKE/a.tsx"
printf 'fun f(): Int { return 1 }\n'               > "$SMOKE/a.kt"
printf 'int f(void) { return 1; }\n'               > "$SMOKE/a.c"
printf 'int f() { return 1; }\n'                   > "$SMOKE/a.cpp"
OUT=$("$APP/Contents/MacOS/ctxdump" "$SMOKE" --level 2 -o - 2>&1) || { echo "the packaged app failed to run:"; echo "$OUT"; exit 1; }
if grep -q "grammar missing" <<<"$OUT"; then echo "a language grammar is missing from the package:"; echo "$OUT"; exit 1; fi
echo "Smoke test passed."

# Licenses go inside the app, so sign it again afterwards (an ad-hoc signature, no Apple account needed).
cp LICENSE THIRD_PARTY_NOTICES.md "$APP/Contents/Resources/"
DEPS=$("$PY" -c "import re; from importlib.metadata import requires; print(' '.join(re.split(r'[<>=!~; ]', r)[0] for r in requires('ctxdump') if 'extra' not in r))")
"$PY" -m piplicenses --from=mixed --with-license-file --no-license-path --format=plain-vertical \
    --packages $DEPS --output-file "$APP/Contents/Resources/THIRD_PARTY_LICENSES.txt"
codesign --force --deep --sign - "$APP"

ditto -c -k --keepParent "$APP" "dist/ctxdump-$VERSION-macos-$ARCH.zip"
hdiutil create -volname "ctxdump $VERSION" -srcfolder "$APP" -ov -format UDZO "dist/ctxdump-$VERSION-macos-$ARCH.dmg"
echo "Built dist/ctxdump-$VERSION-macos-$ARCH.dmg and .zip"