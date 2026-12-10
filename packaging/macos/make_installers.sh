#!/usr/bin/env bash
# Called by build_macos.sh: builds the .dmg (with an Applications shortcut) and a .pkg installer.
#   bash packaging/macos/make_installers.sh VERSION ARCH
set -euo pipefail
VERSION=$1
ARCH=$2
APP=dist/ctxdump.app

# .dmg: drag ctxdump onto Applications.
DMG=build/dmg
rm -rf "$DMG"
mkdir -p "$DMG"
ditto "$APP" "$DMG/ctxdump.app"
ln -s /Applications "$DMG/Applications"
hdiutil create -volname "ctxdump $VERSION" -srcfolder "$DMG" -ov -format UDZO "dist/ctxdump-$VERSION-macos-$ARCH.dmg"

# .pkg: a click-through installer into /Applications.
ROOT=build/pkgroot
PLIST=build/components.plist
rm -rf "$ROOT"
mkdir -p "$ROOT"
ditto "$APP" "$ROOT/ctxdump.app"
pkgbuild --analyze --root "$ROOT" "$PLIST"
# Otherwise macOS may "upgrade" another copy of the app it finds, instead of the one in /Applications.
/usr/libexec/PlistBuddy -c "Set :0:BundleIsRelocatable false" "$PLIST"
pkgbuild --root "$ROOT" --component-plist "$PLIST" --install-location /Applications \
  --identifier io.github.ctxdump --version "$VERSION" "dist/ctxdump-$VERSION-macos-$ARCH.pkg"
