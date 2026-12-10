#!/usr/bin/env bash
# Called by build_linux.sh: adds install.sh to the app folder and builds a .deb.
#   bash packaging/linux/make_installers.sh VERSION ARCH
set -euo pipefail
VERSION=$1
ARCH=$2

# .deb (system-wide). Skipped on distros without dpkg-deb.
if command -v dpkg-deb >/dev/null 2>&1; then
  case "$ARCH" in
    x86_64) DEB_ARCH=amd64 ;;
    aarch64) DEB_ARCH=arm64 ;;
    *) DEB_ARCH=$ARCH ;;
  esac
  ROOT=build/deb
  rm -rf "$ROOT"
  mkdir -p "$ROOT/DEBIAN" "$ROOT/opt" "$ROOT/usr/bin" "$ROOT/usr/share/applications" \
           "$ROOT/usr/share/icons/hicolor/256x256/apps"
  cp -r dist/ctxdump "$ROOT/opt/ctxdump"
  rm -f "$ROOT/opt/ctxdump/install.sh" "$ROOT/opt/ctxdump/ctxdump.desktop" "$ROOT/opt/ctxdump/ctxdump.png"
  ln -s /opt/ctxdump/ctxdump "$ROOT/usr/bin/ctxdump"
  cp packaging/linux/ctxdump.desktop "$ROOT/usr/share/applications/"
  cp packaging/icons/ctxdump.png "$ROOT/usr/share/icons/hicolor/256x256/apps/"
  cat > "$ROOT/DEBIAN/control" <<CONTROL
Package: ctxdump
Version: $VERSION
Architecture: $DEB_ARCH
Maintainer: ctxdump <noreply@github.com>
Section: devel
Priority: optional
Depends: libc6
Recommends: zenity
Description: Bundle a project for an LLM
CONTROL
  chmod -R u+rwX,go+rX,go-w "$ROOT"
  dpkg-deb --root-owner-group --build "$ROOT" "dist/ctxdump_${VERSION}_${DEB_ARCH}.deb"
else
  echo "dpkg-deb not found; skipping the .deb."
fi

# Files for the per-user installer, shipped inside the .tar.gz.
cp packaging/linux/install.sh packaging/linux/ctxdump.desktop packaging/icons/ctxdump.png dist/ctxdump/
chmod +x dist/ctxdump/install.sh
