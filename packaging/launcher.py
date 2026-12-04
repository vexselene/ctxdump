"""Entry point of the Windows app (what PyInstaller freezes into ctxdump.exe)."""
from __future__ import annotations

import os
import sys
import traceback

from ctxdump.cli import main


def _title() -> None:
    try:
        import ctypes

        ctypes.windll.kernel32.SetConsoleTitleW("ctxdump")
    except Exception:  # noqa: BLE001 - cosmetic only
        pass


def run() -> int:
    argv = sys.argv[1:]
    if not argv:                                              # double-clicked
        argv = ["--gui"]
    elif len(argv) == 1 and os.path.isdir(argv[0]):           # a folder dropped onto the exe
        argv = ["--gui", argv[0]]
    gui = "--gui" in argv
    if gui:
        _title()
    try:
        code = main(argv)
    except KeyboardInterrupt:
        return 0
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        code = 1
    if code != 0 and gui and sys.stdin is not None and sys.stdin.isatty():
        input("\nctxdump could not start. Press Enter to close this window...")
    return code


if __name__ == "__main__":
    raise SystemExit(run())