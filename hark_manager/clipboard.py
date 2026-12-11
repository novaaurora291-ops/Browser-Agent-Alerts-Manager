"""Windows clipboard text, byte-exact (v1.0.18, Low Usage Alert > Copy Prompt).

set_text() puts the string on the clipboard as CF_UNICODETEXT exactly as given (LF stays LF, no CRLF conversion, no
trailing newline added); get_text() reads CF_UNICODETEXT back. Qt's QClipboard is the fallback off Windows (or when
the Win32 clipboard stays locked by another program)."""
import ctypes
import sys
import time

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

if sys.platform == "win32":
    from ctypes import wintypes
    _u32 = ctypes.WinDLL("user32", use_last_error=True)
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _u32.OpenClipboard.argtypes = [wintypes.HWND]
    _u32.OpenClipboard.restype = wintypes.BOOL
    _u32.CloseClipboard.argtypes = []
    _u32.CloseClipboard.restype = wintypes.BOOL
    _u32.EmptyClipboard.argtypes = []
    _u32.EmptyClipboard.restype = wintypes.BOOL
    _u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    _u32.SetClipboardData.restype = wintypes.HANDLE
    _u32.GetClipboardData.argtypes = [wintypes.UINT]
    _u32.GetClipboardData.restype = wintypes.HANDLE
    _k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    _k32.GlobalAlloc.restype = wintypes.HGLOBAL
    _k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    _k32.GlobalLock.restype = wintypes.LPVOID
    _k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    _k32.GlobalUnlock.restype = wintypes.BOOL
    _k32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    _k32.GlobalFree.restype = wintypes.HGLOBAL
    _k32.GlobalSize.argtypes = [wintypes.HGLOBAL]
    _k32.GlobalSize.restype = ctypes.c_size_t


def _open(tries=20):
    for _ in range(tries):
        if _u32.OpenClipboard(None):
            return True
        time.sleep(0.05)            # another program has it open for a moment
    return False


def _win_set(text):
    data = text.encode("utf-16-le") + b"\x00\x00"
    if not _open():
        return False
    try:
        _u32.EmptyClipboard()
        h = _k32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not h:
            return False
        p = _k32.GlobalLock(h)
        if not p:
            _k32.GlobalFree(h)
            return False
        ctypes.memmove(p, data, len(data))
        _k32.GlobalUnlock(h)
        if not _u32.SetClipboardData(CF_UNICODETEXT, h):
            _k32.GlobalFree(h)
            return False
        return True                 # the clipboard owns h now
    finally:
        _u32.CloseClipboard()


def _win_get():
    if not _open():
        return None
    try:
        h = _u32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return None
        p = _k32.GlobalLock(h)
        if not p:
            return None
        try:
            n = _k32.GlobalSize(h)
            raw = ctypes.string_at(p, n)
        finally:
            _k32.GlobalUnlock(h)
        s = raw.decode("utf-16-le", errors="replace")
        i = s.find("\x00")
        return s if i < 0 else s[:i]
    finally:
        _u32.CloseClipboard()


def set_text(text):
    """Put `text` on the clipboard exactly. Returns True on success."""
    if sys.platform == "win32":
        try:
            if _win_set(text):
                return True
        except Exception:
            pass
    try:
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setText(text)
        return True
    except Exception:
        return False


def get_text():
    """The clipboard's text exactly as stored (None when there is none)."""
    if sys.platform == "win32":
        try:
            return _win_get()
        except Exception:
            return None
    try:
        from PySide6.QtGui import QGuiApplication
        return QGuiApplication.clipboard().text()
    except Exception:
        return None
