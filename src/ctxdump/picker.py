from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import time
from typing import Callable

TITLE = "Choose a project folder"


class PickerError(Exception):
    """The folder dialog could not be shown."""


def _has_display() -> bool:
    if sys.platform in ("win32", "darwin"):
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _tk_available() -> bool:
    return importlib.util.find_spec("tkinter") is not None


def available() -> bool:
    """Whether a native folder dialog can be shown on this machine."""
    if not _has_display():
        return False
    if sys.platform == "darwin" and shutil.which("osascript"):
        return True
    if sys.platform.startswith("linux") and (shutil.which("zenity") or shutil.which("kdialog")):
        return True
    return _tk_available()


def _command(initial: str | None) -> list[str] | None:
    """The best dialog for this OS. Arguments are passed as a list, never through a shell."""
    if sys.platform == "darwin" and shutil.which("osascript"):
        return ["osascript", "-e", f'POSIX path of (choose folder with prompt "{TITLE}")']
    if sys.platform.startswith("linux"):
        if shutil.which("zenity"):
            cmd = ["zenity", "--file-selection", "--directory", f"--title={TITLE}"]
            if initial:
                cmd.append(f"--filename={initial.rstrip('/')}/")
            return cmd
        if shutil.which("kdialog"):
            return ["kdialog", "--getexistingdirectory", initial or os.path.expanduser("~"), "--title", TITLE]
    if _tk_available():
        # A separate process: Tk is not thread-safe, and crashes off the main thread on macOS.
        base = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-m", "ctxdump"]
        return base + [f"--pick-folder={initial or ''}"]
    return None


def pick_folder(
    initial: str | None = None,
    should_stop: Callable[[], bool] = lambda: False,
    timeout: float = 300.0,
) -> str | None:
    """Show a native folder dialog. Returns the chosen path, or None if cancelled."""
    cmd = _command(initial)
    if cmd is None:
        raise PickerError("no folder dialog is available on this system")
    kwargs = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
    try:
        proc = subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs
        )
    except OSError as exc:
        raise PickerError(f"could not start the folder dialog: {exc}") from None
    deadline = time.monotonic() + timeout
    while True:
        try:
            out, err = proc.communicate(timeout=0.2)
            break
        except subprocess.TimeoutExpired:
            if should_stop() or time.monotonic() > deadline:
                proc.kill()
                proc.communicate()
                return None
    path = out.decode("utf-8", "replace").strip()
    if proc.returncode == 0 and path:
        return path
    if proc.returncode in (0, 1):
        return None  # cancelled
    detail = err.decode("utf-8", "replace").strip().splitlines()
    raise PickerError(detail[0] if detail else "the folder dialog failed")


def run_dialog(initial: str = "") -> int:
    """Entry point of the dialog subprocess (ctxdump --pick-folder). Prints the chosen path."""
    try:
        import tkinter
        from tkinter import filedialog
    except ImportError:
        print("tkinter is not available", file=sys.stderr)
        return 2
    try:
        root = tkinter.Tk()
    except tkinter.TclError as exc:
        print(f"no display: {exc}", file=sys.stderr)
        return 2
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except tkinter.TclError:
        pass
    root.update()
    start = initial if initial and os.path.isdir(initial) else os.path.expanduser("~")
    path = filedialog.askdirectory(parent=root, initialdir=start, title=TITLE, mustexist=True)
    root.destroy()
    if path:
        data = path.encode("utf-8")
        try:
            os.write(1, data)
        except OSError:
            buffer = getattr(sys.stdout, "buffer", None)
            if buffer is not None:
                buffer.write(data)
                buffer.flush()
    return 0