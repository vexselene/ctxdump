#!/bin/sh
# Installs ctxdump for the current user (no sudo) and adds it to the applications menu.
#   ./install.sh               install or upgrade
#   ./install.sh --uninstall   remove
set -eu

SRC=$(cd "$(dirname "$0")" && pwd -P)
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
DEST="$HOME/.local/opt/ctxdump"
LINK="$HOME/.local/bin/ctxdump"
DESKTOP="$DATA/applications/ctxdump.desktop"
ICON="$DATA/icons/hicolor/256x256/apps/ctxdump.png"

refresh() {
  if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$DATA/applications" >/dev/null 2>&1 || true
  fi
}

if [ "${1:-}" = "--uninstall" ]; then
  rm -rf "$DEST"
  rm -f "$LINK" "$DESKTOP" "$ICON"
  refresh
  echo "ctxdump removed."
  exit 0
fi

[ -x "$SRC/ctxdump" ] || { echo "Run this from the extracted ctxdump folder." >&2; exit 1; }
[ "$SRC" != "$DEST" ] || { echo "ctxdump is already installed here."; exit 0; }

rm -rf "$DEST"
mkdir -p "$DEST" "$(dirname "$LINK")" "$(dirname "$DESKTOP")" "$(dirname "$ICON")"
cp -R "$SRC/." "$DEST/"
ln -sf "$DEST/ctxdump" "$LINK"
cp "$SRC/ctxdump.png" "$ICON"
# The menu may not have ~/.local/bin on its PATH, so point at the full path.
sed "s|^Exec=ctxdump|Exec=\"$DEST/ctxdump\"|" "$SRC/ctxdump.desktop" > "$DESKTOP"
refresh
echo "Installed. Find ctxdump in your applications menu."
echo "Uninstall with: $DEST/install.sh --uninstall"
