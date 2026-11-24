from __future__ import annotations

import os
import shutil
import subprocess
import sys


def _copy_windows(text: str) -> bool:
    import ctypes
    from ctypes import wintypes

    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE

    data = (text + "\0").encode("utf-16-le")
    handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not handle:
        return False
    ptr = kernel32.GlobalLock(handle)
    if not ptr:
        kernel32.GlobalFree(handle)
        return False
    ctypes.memmove(ptr, data, len(data))
    kernel32.GlobalUnlock(handle)
    if not user32.OpenClipboard(None):
        kernel32.GlobalFree(handle)
        return False
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            kernel32.GlobalFree(handle)
            return False
        return True  # the system owns the memory now
    finally:
        user32.CloseClipboard()


def copy_text(text: str) -> str | None:
    """Copy text to the system clipboard. Returns the method used, or None if nothing worked."""
    if sys.platform == "win32":
        try:
            return "windows clipboard" if _copy_windows(text) else None
        except (OSError, AttributeError):
            return None

    if sys.platform == "darwin":
        candidates = [["pbcopy"]]
        env = {**os.environ, "LC_CTYPE": "UTF-8"}
    else:
        candidates = [
            ["wl-copy"],
            ["xclip", "-selection", "clipboard"],
            ["xsel", "--clipboard", "--input"],
            ["termux-clipboard-set"],
        ]
        env = None
    data = text.encode("utf-8")
    for cmd in candidates:
        if shutil.which(cmd[0]) is None:
            continue
        try:
            # DEVNULL matters: xclip and wl-copy stay alive in the background,
            # and would block us if they inherited a pipe.
            subprocess.run(
                cmd, input=data, check=True, timeout=10, env=env,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            return cmd[0]
        except (OSError, subprocess.SubprocessError):
            continue
    return None