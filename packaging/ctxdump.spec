# PyInstaller recipe for the desktop apps. Built by build_windows.ps1, build_linux.sh and build_macos.sh.
import os
import sys

from PyInstaller.utils.hooks import collect_all, collect_data_files

import ctxdump
from ctxdump.languages import LANGS

datas, binaries, hiddenimports = [], [], []

# Grammars are imported by name at run time, which PyInstaller cannot see, so collect them explicitly.
# The list comes from the language table, so a new language is picked up automatically.
for module in ["tree_sitter", *sorted({lang.module for lang in LANGS})]:
    d, b, h = collect_all(module)
    datas += d
    binaries += b
    hiddenimports += h

datas += collect_data_files("ctxdump")                   # the web interface (ctxdump/web/*)
hiddenimports += ["ctxdump.server", "ctxdump.picker", "ctxdump.logs"]   # imported lazily

icon_file = {"win32": "ctxdump.ico", "darwin": "ctxdump.icns"}.get(sys.platform, "ctxdump.png")
icon = os.path.join(SPECPATH, "icons", icon_file)
if not os.path.exists(icon):
    icon = None

a = Analysis(
    [os.path.join(SPECPATH, "launcher.py")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ctxdump",
    console=False,      # no terminal window; the launcher borrows one when started from a terminal
    icon=icon,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="ctxdump")

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="ctxdump.app",
        icon=icon,
        bundle_identifier="io.github.ctxdump",
        info_plist={
            "CFBundleName": "ctxdump",
            "CFBundleDisplayName": "ctxdump",
            "CFBundleShortVersionString": ctxdump.__version__,
            "CFBundleVersion": ctxdump.__version__,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "11.0",
        },
    )