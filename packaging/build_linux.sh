#!/usr/bin/env bash
# Builds the Linux app: a folder, a .tar.gz and an AppImage.   bash packaging/build_linux.sh
set -euo pipefail
cd "$(dirname "$0")/.."

rm -rf .build-venv
python3 -m venv .build-venv
PY=.build-venv/bin/python
"$PY" -m pip install --upgrade pip
"$PY" -m pip install . pyinstaller pip-licenses
"$PY" packaging/make_icon.py

VERSION=$("$PY" -c "import ctxdump; print(ctxdump.__version__)")
ARCH=$(uname -m)
"$PY" -m PyInstaller packaging/ctxdump.spec --noconfirm --clean --distpath dist --workpath build/pyinstaller

# Smoke test: one file per supported language. A grammar missing from the package would be reported.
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
OUT=$(dist/ctxdump/ctxdump "$SMOKE" --level 2 -o - 2>&1) || { echo "the packaged app failed to run:"; echo "$OUT"; exit 1; }
if grep -q "grammar missing" <<<"$OUT"; then echo "a language grammar is missing from the package:"; echo "$OUT"; exit 1; fi
echo "Smoke test passed."

# Licenses
cp LICENSE THIRD_PARTY_NOTICES.md dist/ctxdump/
DEPS=$("$PY" -c "import re; from importlib.metadata import requires; print(' '.join(re.split(r'[<>=!~; ]', r)[0] for r in requires('ctxdump') if 'extra' not in r))")
"$PY" -m piplicenses --from=mixed --with-license-file --no-license-path --format=plain-vertical \
    --packages $DEPS --output-file dist/ctxdump/THIRD_PARTY_LICENSES.txt

# AppImage
APPDIR=build/ctxdump.AppDir
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr"
cp -r dist/ctxdump "$APPDIR/usr/ctxdump"
cp packaging/linux/ctxdump.desktop "$APPDIR/ctxdump.desktop"
cp packaging/icons/ctxdump.png "$APPDIR/ctxdump.png"
cp packaging/icons/ctxdump.png "$APPDIR/.DirIcon"
cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/ctxdump/ctxdump" "$@"
EOF
chmod +x "$APPDIR/AppRun"

TOOL="build/appimagetool-$ARCH.AppImage"
if [ ! -x "$TOOL" ]; then
  curl -L --fail -o "$TOOL" "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-$ARCH.AppImage"
  chmod +x "$TOOL"
fi
ARCH="$ARCH" "$TOOL" --appimage-extract-and-run "$APPDIR" "dist/ctxdump-$VERSION-linux-$ARCH.AppImage"
bash packaging/linux/make_installers.sh "$VERSION" "$ARCH"
tar -czf "dist/ctxdump-$VERSION-linux-$ARCH.tar.gz" -C dist ctxdump
echo "Built dist/ctxdump-$VERSION-linux-$ARCH.AppImage and .tar.gz"