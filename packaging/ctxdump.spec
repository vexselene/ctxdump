# PyInstaller recipe for the Windows app. Build with packaging/build_windows.ps1.
import os

from PyInstaller.utils.hooks import collect_all, collect_data_files

from ctxdump.languages import LANGS

datas, binaries, hiddenimports = [], [], []

# Grammars are imported by name at run time, which PyInstaller cannot see, so collect them explicitly.
# The list comes from the language table, so a new language is picked up automatically.
for module in ["tree_sitter", *sorted({lang.module for lang in LANGS})]:
    d, b, h = collect_all(module)
    datas += d
    binaries += b
    hiddenimports += h

datas += collect_data_files("ctxdump")          # the web interface (ctxdump/web/*)
hiddenimports += ["ctxdump.server", "ctxdump.picker"]   # imported lazily by the command line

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
    console=True,       # a visible window: closing it stops ctxdump
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="ctxdump")