"""Entry point of the packaged apps (Windows, macOS and Linux)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import traceback

from ctxdump import logs
from ctxdump.cli import main

HIDDEN_IDLE_MINUTES = "15"   # with no terminal to close, stop soon after the last tab goes away


def _attach_console() -> bool:
    """Windows: a windowed app has no console. When it was started from a terminal, borrow that terminal
    so command-line use still prints. A double-click has no terminal to attach to, so the app stays hidden."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        if not ctypes.windll.kernel32.AttachConsole(-1):          # ATTACH_PARENT_PROCESS
            return False
        if sys.stdout is None:                                     # not redirected to a file or pipe
            sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)
        if sys.stderr is None:
            sys.stderr = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)
        return True
    except Exception:  # noqa: BLE001
        return False


def _show_error(text: str) -> None:
    """A small native error box, for the one case where nothing else could tell the person what happened."""
    try:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, text, "ctxdump", 0x10)   # MB_ICONERROR
        elif sys.platform == "darwin":
            script = f'display alert "ctxdump" message {json.dumps(text, ensure_ascii=False)} as critical'
            subprocess.run(["osascript", "-e", script], check=False, timeout=120)
        else:
            for cmd in (["zenity", "--error", "--title", "ctxdump", "--text", text],
                        ["kdialog", "--error", text, "--title", "ctxdump"]):
                if shutil.which(cmd[0]):
                    subprocess.run(cmd, check=False, timeout=120)
                    return
            from tkinter import Tk, messagebox

            root = Tk()
            root.withdraw()
            messagebox.showerror("ctxdump", text)
    except Exception:  # noqa: BLE001 - nothing more we can do
        pass


def run() -> int:
    attached = _attach_console()
    logs.install()                                      # printing is safe even when there is no console
    interactive = attached or logs.had_terminal()
    argv = sys.argv[1:]
    if not argv:                                        # double-clicked
        argv = ["--gui"]
    elif len(argv) == 1 and os.path.isdir(argv[0]):     # a folder dropped onto the app
        argv = ["--gui", argv[0]]
    gui = "--gui" in argv
    if gui and not interactive and "--idle-timeout" not in argv:
        argv += ["--idle-timeout", HIDDEN_IDLE_MINUTES]
    try:
        code = main(argv)
    except KeyboardInterrupt:
        return 0
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        code = 1
    if code != 0 and gui and not interactive:
        details = "\n".join(logs.recent(6)) or "No details were reported."
        _show_error(
            "ctxdump could not start.\n\n" + details
            + "\n\nTo see more, start ctxdump from a terminal, or turn on \"Write a log file\" in Settings once it runs."
        )
    return code


if __name__ == "__main__":
    raise SystemExit(run())