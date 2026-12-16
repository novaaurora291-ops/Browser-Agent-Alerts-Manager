"""Installs the bridge extension into a browser profile through its own chrome://extensions page
(Developer mode -> Load unpacked -> folder), driven only by UI Automation patterns and window messages:
no real mouse cursor, no keystrokes to whatever window is in front."""
import os
import time

from . import chrome
from .config import log


def _hosted_windows(p):
    """This profile's Cent windows docked inside the Manager (Profiles park / Multi-View panes). They are child
    windows of the Manager after SetParent, so EnumWindows (managed_windows) never lists them."""
    import win32gui
    import win32process
    me, out = os.getpid(), []

    def child(h, _):
        try:
            if win32gui.GetClassName(h) == "Chrome_WidgetWin_1" and win32gui.GetWindowText(h) \
                    and chrome.window_profile_ok(h, p.data_dir):
                out.append((h, win32gui.GetWindowText(h)))
        except Exception:
            pass
        return True

    def top(h, _):
        try:
            if win32process.GetWindowThreadProcessId(h)[1] == me:
                win32gui.EnumChildWindows(h, child, None)
        except Exception:
            pass
        return True
    try:
        win32gui.EnumWindows(top, None)
    except Exception:
        pass
    return out


def _windows(p):
    """Every window of the configured Cent exe running this profile's own --user-data-dir: on the desktop AND
    docked inside the Manager (a docked window was invisible here before, so Refresh recovery timed out with
    'Extensions page nahi khula' although the page was open)."""
    wins = [(h, t) for h, t, *_ in chrome.managed_windows([p.data_dir]).get(chrome.norm_dir(p.data_dir), [])]
    seen = {h for h, _t in wins}
    return wins + [(h, t) for h, t in _hosted_windows(p) if h not in seen]


def _find_ext_tab(p):
    """An Extensions tab already open in one of this profile's windows: (window, tab) or (None, None)."""
    from pywinauto import Desktop
    for h, _t in _windows(p):
        try:
            w = Desktop(backend="uia").window(handle=h)
            for t in w.descendants(control_type="TabItem"):
                if (t.element_info.name or "").lower().startswith("extensions"):
                    return w, t
        except Exception as e:
            log(f"dev mode: find tab {e}")
    return None, None


HOLD = 1.5        # v1.0.38 visible (the user's Refresh click): each action stays on screen at least this long


def _open_extensions_page(p, exe, visible=False):
    import subprocess
    if not exe or not chrome.is_cent_exe(exe) or (chrome.CENT_EXE and chrome.norm_path(exe) != chrome.CENT_EXE):
        raise RuntimeError("Sirf configured Cent Browser mein bridge install hota hai")
    if not p.data_dir or not p.managed:
        raise RuntimeError("Sirf managed Cent profile")
    # --new-window: an open profile is usually docked inside the Manager (a child window that takes no keyboard
    # input), so the temporary page gets its own desktop window (no_dock keeps it there) and is closed afterwards.
    args = [exe, f"--user-data-dir={p.data_dir}", "--no-first-run", "--new-window", "about:blank"]
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 1 if visible else 4   # visible Refresh: SW_SHOWNORMAL in front; else SW_SHOWNOACTIVATE
    subprocess.Popen(args, creationflags=0x00000008 | 0x00000200, close_fds=True, startupinfo=si)


def _go_extensions(h, url="chrome://extensions/"):
    """Type the direct chrome://extensions/ URL into window h's address bar (its active tab) and press Enter, posted
    to that window only. True once the window shows the Extensions page."""
    import win32gui
    import win32con
    from pywinauto import Desktop
    w = Desktop(backend="uia").window(handle=h)
    eds = w.descendants(control_type="Edit")
    ed = [e for e in eds if "address" in (e.element_info.name or "").lower()]
    log(f"dev mode: go_extensions hwnd={h} visible={win32gui.IsWindowVisible(h)} edits={[(e.element_info.name or '')[:30] for e in eds][:4]}")
    if not ed:
        return False
    def _done(n=8):
        for _ in range(n):
            time.sleep(0.5)
            if win32gui.GetWindowText(h).lower().startswith("extensions"):
                return True
        return False
    ed[0].iface_value.SetValue(url)
    time.sleep(0.3)
    win32gui.PostMessage(h, win32con.WM_KEYDOWN, win32con.VK_RETURN, 0x001C0001)
    win32gui.PostMessage(h, win32con.WM_CHAR, 13, 0x001C0001)
    win32gui.PostMessage(h, win32con.WM_KEYUP, win32con.VK_RETURN, 0xC01C0001)
    if _done():
        return True
    log(f"dev mode: go_extensions hwnd={h} title after enter={win32gui.GetWindowText(h)[:40]!r}")
    return False


def _blank_tabs(p):
    """[(hwnd, tab)] of this profile's about:blank / New Tab tabs (desktop and docked windows)."""
    from pywinauto import Desktop
    out = []
    for h, _t in _windows(p):
        try:
            for t in Desktop(backend="uia").window(handle=h).descendants(control_type="TabItem"):
                n = (t.element_info.name or "").lower()
                if n.startswith("about:blank") or n.startswith("new tab"):
                    out.append((h, t))
        except Exception as e:
            log(f"dev mode: blank tabs {e}")
    return out


def _find_ext_window(p, timeout=20):
    """Browsers refuse chrome:// URLs from the command line, so the new blank tab is sent there through its
    own address bar (UIA value + Enter posted to that window only). Fallback (also for a blank tab that is not in
    front, e.g. inside a docked window): select this profile's blank tab and go to chrome://extensions/ directly."""
    end = time.time() + timeout
    t0 = time.time()
    _find_ext_window._logged = False
    while time.time() < end:
        for h, title in _windows(p):
            t = title.lower()
            if t.startswith("extensions"):
                return h
            if t.startswith("about:blank") or t.startswith("new tab"):
                try:
                    if _go_extensions(h):
                        return h
                except Exception as e:
                    log(f"bridge install: address bar {e}")
        if time.time() - t0 > 4:
            bl = _blank_tabs(p)
            if not getattr(_find_ext_window, "_logged", False):
                _find_ext_window._logged = True
                log(f"dev mode: fallback windows={[(h, t[:30]) for h, t in _windows(p)]} blank_tabs={len(bl)}")
            for h, tab in bl:
                try:
                    tab.select()
                    time.sleep(0.6)
                    if _go_extensions(h):
                        log("dev mode: blank tab selected, direct chrome://extensions/ opened")
                        return h
                except Exception as e:
                    log(f"dev mode: direct url {e}")
        time.sleep(0.5)
    return None


def _close_tabs(w, prefix, keep=0):
    """Close this window's tabs whose name starts with prefix, leaving the first `keep` of them."""
    n = 0
    try:
        for t in w.descendants(control_type="TabItem"):
            if (t.element_info.name or "").lower().startswith(prefix):
                n += 1
                if n <= keep:
                    continue
                for b in t.descendants(control_type="Button"):
                    if "close" in (b.element_info.name or "").lower():
                        b.invoke()
                        time.sleep(0.4)
                        break
    except Exception as e:
        log(f"dev mode: close tabs {e}")


def _close_ext_tab(w):
    """Close the Extensions tab we opened (its tab's own close button, via UIA invoke)."""
    try:
        for t in w.descendants(control_type="TabItem"):
            if (t.element_info.name or "").lower().startswith("extensions"):
                for b in t.descendants(control_type="Button"):
                    if "close" in (b.element_info.name or "").lower():
                        b.invoke()
                        return True
    except Exception as e:
        log(f"bridge install: close tab {e}")
    return False


def install_bridge(p, ext_dir, exe=None, visible=False):
    """Load the bridge folder into profile p. Returns (ok, message). Caller verifies the bridge reports in."""
    import pythoncom
    import win32gui
    pythoncom.CoInitialize()
    if not os.path.isfile(os.path.join(ext_dir, "manifest.json")):
        return False, "Bridge folder nahi mila"
    exe = exe or chrome.CENT_EXE
    if not exe or not chrome.is_cent_exe(exe):
        return False, "Cent Browser exe set nahi / ghalat (Settings)"
    if os.path.normcase(os.path.abspath(ext_dir)) != os.path.normcase(os.path.abspath(os.path.join(p.data_dir, "_hbm_bridge"))):
        return False, "Bridge sirf is profile ki apni _hbm_bridge copy se install hota hai"
    fg = win32gui.GetForegroundWindow()
    try:
        return _install(p, ext_dir, exe, visible)
    finally:
        try:      # give the user's window back if the browser took the front (not in a visible Refresh: they watch it)
            if not visible and fg and win32gui.GetForegroundWindow() != fg:
                win32gui.SetForegroundWindow(fg)
        except Exception:
            pass


def _install(p, ext_dir, exe, visible=False):
    import win32gui
    from pywinauto import Desktop
    _open_extensions_page(p, exe, visible)
    hwnd = _find_ext_window(p)
    if not hwnd:
        return False, "Extensions page did not open"
    if visible:
        chrome.focus_hwnd(hwnd)
        time.sleep(HOLD)
    w = Desktop(backend="uia").window(handle=hwnd)
    lu = []
    for _ in range(20):
        time.sleep(0.6)
        btns = w.descendants(control_type="Button")
        dm = [b for b in btns if b.element_info.name == "Developer mode"]
        if dm:
            try:
                if dm[0].get_toggle_state() == 0:
                    dm[0].toggle()
                    time.sleep(1.2)
            except Exception as e:
                log(f"bridge install: dev mode {e}")
        lu = [b for b in w.descendants(control_type="Button") if b.element_info.name == "Load unpacked"]
        if lu:
            break
    if not lu:
        return False, "Load unpacked button nahi mila"
    lu[0].invoke()
    dlg = None
    for _ in range(24):
        time.sleep(0.5)
        hs = []
        win32gui.EnumWindows(lambda h, _x: hs.append(h) if win32gui.GetClassName(h) == "#32770" and "extension directory" in win32gui.GetWindowText(h).lower() else None, None)
        if hs:
            dlg = Desktop(backend="uia").window(handle=hs[0])
            break
    if not dlg:
        return False, "Folder dialog nahi khula"
    ed = []
    for _ in range(16):            # v1.0.38: the dialog's controls can appear a moment after its window (seen in the e2e)
        ed = [e for e in dlg.descendants(control_type="Edit") if (e.element_info.name or "").startswith("Folder")]
        if ed:
            break
        time.sleep(0.5)
    if not ed:
        try:
            dlg.close()
        except Exception:
            pass
        return False, "Folder box nahi mila"
    ed[0].iface_value.SetValue(ext_dir)
    time.sleep(0.4)
    sel = [b for b in dlg.descendants(control_type="Button") if (b.element_info.name or "") == "Select Folder"]
    if not sel:
        return False, "Select Folder button nahi mila"
    sel[0].invoke()
    time.sleep(2.5)
    # an error (bad manifest etc.) shows on the page; otherwise the card appears
    err = [t for t in w.descendants(control_type="Text") if "failed to load extension" in (t.element_info.name or "").lower()]
    if err:
        return False, "Extension load fail hua"
    log(f"bridge loaded unpacked into {p.data_dir} from {ext_dir}")
    if visible:
        time.sleep(HOLD)         # the new Hark Bridge card on screen
    _close_ext_tab(w)
    return True, "Load unpacked ho gaya"


# ---------- Refresh recovery: Developer mode ON for an installed bridge ----------
def _selected_tabs(p):
    """(window, selected tab name) of every window of this profile, to return to after the Extensions tab."""
    from pywinauto import Desktop
    out = []
    for h, *_ in _windows(p):
        try:
            w = Desktop(backend="uia").window(handle=h)
            for t in w.descendants(control_type="TabItem"):
                if t.is_selected():
                    out.append((h, t.element_info.name or ""))
                    break
        except Exception as e:
            log(f"dev mode: read tabs {e}")
    return out


def _restore_tabs(prev):
    import win32gui
    from pywinauto import Desktop
    for h, name in prev:
        try:
            if not win32gui.IsWindow(h):
                continue
            tabs = Desktop(backend="uia").window(handle=h).descendants(control_type="TabItem")
            if any(t.is_selected() and (t.element_info.name or "") == name for t in tabs):
                continue
            for t in tabs:
                if (t.element_info.name or "") == name:
                    t.select()
                    log(f"dev mode: back on tab '{name[:40]}'")
                    break
        except Exception as e:
            log(f"dev mode: restore tab {e}")


def _dev_toggle(w):
    b = [x for x in w.descendants(control_type="Button") if x.element_info.name == "Developer mode"]
    return b[0] if b else None


def set_developer_mode(w, tries=20, pause=0.6):
    """On an open chrome://extensions window w: switch Developer mode ON with its own toggle.
    Returns ("on" | "already" | "blocked" | "fail", message)."""
    for _ in range(tries):
        time.sleep(pause)
        b = _dev_toggle(w)
        if not b:
            continue
        if b.get_toggle_state() == 1:
            return "already", "Developer mode pehle se ON"
        if not b.is_enabled():
            return "blocked", "Developer mode toggle policy se locked hai"
        try:
            b.toggle()
        except Exception as e:
            log(f"dev mode: toggle {e}")
        time.sleep(1.5)
        b = _dev_toggle(w) or b
        if b.get_toggle_state() == 1:
            return "on", "Extensions page par Developer mode ON kiya"
        return "blocked", "Toggle ON nahi hua (policy lock)"
    return "fail", "Developer mode toggle nahi mila"


def enable_developer_mode(p, exe=None, visible=False):
    """Refresh recovery for a profile whose bridge is installed but off because Developer mode is OFF: open a
    temporary Extensions tab in that profile, switch the normal toggle ON, close that tab and go back to the tab
    that was in front before. Returns (result, message) as set_developer_mode."""
    import pythoncom
    import win32gui
    from pywinauto import Desktop
    pythoncom.CoInitialize()
    exe = exe or chrome.CENT_EXE
    if not exe or not chrome.is_cent_exe(exe):
        return "fail", "Cent Browser exe set nahi / ghalat (Settings)"
    fg = win32gui.GetForegroundWindow()
    prev = _selected_tabs(p)
    w, opened, blank0, w_h = None, False, {}, 0
    try:
        w, tab = _find_ext_tab(p)
        if w is not None:             # the user's own Extensions tab: use it, never close it
            log(f"dev mode {p.data_dir}: Extensions tab already open (hwnd {w.handle})")
            try:
                if not tab.is_selected():
                    tab.select()
                    time.sleep(1.0)
            except Exception as e:
                log(f"dev mode: select tab {e}")
        else:
            blank0 = {h: 0 for h, _t in _windows(p)}
            for h, _t in _blank_tabs(p):
                blank0[h] = blank0.get(h, 0) + 1
            _open_extensions_page(p, exe, visible)
            opened = True
            hwnd = _find_ext_window(p)
            if not hwnd:
                ws = _windows(p)
                return "fail", f"Extensions page nahi khula ({len(ws)} window(s) mili, koi Extensions tab nahi)"
            w_h = hwnd
            w = Desktop(backend="uia").window(handle=hwnd)
        if visible:
            try:
                chrome.focus_hwnd(w.handle)
            except Exception:
                pass
            time.sleep(HOLD)
        res = set_developer_mode(w)
        log(f"dev mode {p.data_dir}: {res[0]} ({res[1]})")
        if visible:
            time.sleep(HOLD)     # the switched toggle on screen
        return res
    finally:
        if opened:                    # the temporary window we opened (--new-window) is closed whole
            import win32con
            try:
                new = [h for h, _t in _windows(p) if h not in blank0]
            except Exception as e:
                new = []
                log(f"dev mode: list temp windows {e}")
            for h in new:
                try:
                    win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
                    log(f"dev mode: temporary window {h} closed")
                except Exception as e:
                    log(f"dev mode: close temp window {e}")
            if new:
                time.sleep(1.0)
        if w is not None and opened and w_h and win32gui.IsWindow(w_h):
            try:
                _close_ext_tab(w)
                time.sleep(0.8)
            except Exception as e:
                log(f"dev mode: close ext tab {e}")
        if opened:                    # never leave our about:blank tab behind (also when the page did not open)
            from pywinauto import Desktop
            try:
                left = _windows(p)
            except Exception as e:
                left = []
                log(f"dev mode: blank cleanup list {e}")
            for h, _t in left:
                try:
                    _close_tabs(Desktop(backend="uia").window(handle=h), "about:blank", keep=blank0.get(h, 0))
                except Exception as e:
                    log(f"dev mode: blank cleanup {e}")
        try:
            _restore_tabs(prev)
        except Exception as e:        # a cleanup hiccup must never turn a done toggle into a failure
            log(f"dev mode: restore tabs {e}")
        try:
            if not visible and fg and win32gui.GetForegroundWindow() != fg:
                win32gui.SetForegroundWindow(fg)
        except Exception:
            pass


# ---------- v1.0.38 Refresh recovery: the bridge is installed but switched OFF ----------
def bridge_ext_id(p):
    """The bridge's extension id in this profile (from its Preferences), '' when it has no record."""
    recs = chrome._ext_records(os.path.join(p.data_dir, "Default"))
    off = [r for r in recs if r["state"] != 1]
    return (off or recs)[0]["id"] if recs else ""


def _enable_toggle(w):
    for b in w.descendants(control_type="Button"):
        if (b.element_info.automation_id or "") == "enableToggle":
            return b
    return None


def enable_bridge(p, exe=None, visible=False):
    """Open the bridge's own details page (chrome://extensions/?id=<bridge>) in a window of this profile and switch it
    On with the page's own toggle (UI Automation, no keystrokes to other windows). A switched-off extension stays off
    after a restart, so this is the only fix for it. Returns (ok, message)."""
    import pythoncom
    import win32gui
    import win32con
    from pywinauto import Desktop
    pythoncom.CoInitialize()
    exe = exe or chrome.CENT_EXE
    if not exe or not chrome.is_cent_exe(exe):
        return False, "Cent Browser exe not set / wrong (Settings)"
    bid = bridge_ext_id(p)
    if not bid:
        return False, "no bridge record in this profile"
    before = {h for h, _t in _windows(p)}
    fg = win32gui.GetForegroundWindow()
    hwnd = 0
    try:
        _open_extensions_page(p, exe, visible)
        hwnd = _find_ext_window(p)
        if not hwnd:
            return False, "Extensions page did not open"
        if visible:
            chrome.focus_hwnd(hwnd)
        _go_extensions(hwnd, f"chrome://extensions/?id={bid}")
        w = Desktop(backend="uia").window(handle=hwnd)
        b = None
        for _ in range(20):
            time.sleep(0.6)
            b = _enable_toggle(w)
            if b is not None:
                break
        if b is None:
            return False, "the bridge's On/Off switch was not found"
        if visible:
            time.sleep(HOLD)
        if b.get_toggle_state() == 1:
            return True, "bridge already On"
        if not b.is_enabled():
            return False, "the bridge's switch is locked (policy)"
        b.toggle()
        time.sleep(1.2)
        b = _enable_toggle(w) or b
        ok = b.get_toggle_state() == 1
        log(f"enable bridge {p.data_dir}: {bid} {'ON' if ok else 'still OFF'}")
        if visible:
            time.sleep(HOLD)
        return ok, "bridge switched On" if ok else "the switch did not turn On"
    except Exception as e:
        log(f"enable bridge {p.data_dir}: {e}")
        return False, f"error: {str(e)[:80]}"
    finally:
        try:
            for h, _t in _windows(p):
                if h not in before:
                    win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
        except Exception as e:
            log(f"enable bridge: close temp window {e}")
        try:
            if not visible and fg and win32gui.GetForegroundWindow() != fg:
                win32gui.SetForegroundWindow(fg)
        except Exception:
            pass
