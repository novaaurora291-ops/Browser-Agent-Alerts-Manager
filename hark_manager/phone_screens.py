"""Phone Link Screens + Control (v1.0.32-phone): the PC's monitors on the phone, and the phone's taps / keys / scrolls on
the PC. Pure parts are unit tested on their own (tests/test_phone_screens.py):

  monitors        every monitor in PHYSICAL pixels (mss: per-monitor DPI aware), named "Screen 1 (Landscape)" /
                  "Screen 2 (Portrait)" in Windows' order (the primary first)
  map_point       a tap at (nx, ny) in 0..1 of the picture -> the real pixel on that monitor (or window client rect)
  abs_input       that pixel -> SendInput's 0..65535 virtual-desktop coordinates (DPI independent)
  FrameDiff       change detection on a 64x36 grey thumbnail: only changed pictures are sent (data saver)
  DataMeter       bytes sent to phones this session / this month, kept in a small JSON file
  ScreenGrabber   mss picture of one monitor, scaled to the asked width (PIL image / JPEG)
  Input           SendInput click / scroll / unicode typing / named keys (only reached after the PIN login)

Nothing here moves work between Hark accounts: the phone controls this PC like a remote desktop, for its own user."""
import io
import json
import os
import threading
import time

QUALITY = {"low": (45, 720), "medium": (62, 1080), "high": (78, 1600)}   # (JPEG quality, max picture width)
FPS_CHOICES = (1, 2, 5, 10, 15)
KEEPALIVE_S = 2.0          # an unchanged screen still sends one picture this often (WebRTC decoder / "still alive")
DIFF_SIZE = (64, 36)
DIFF_THRESH = 6            # grey levels (0..255) a thumbnail pixel must move to count as a change
MAX_TEXT = 2000
KEYS = {                   # phone key name -> (virtual key, needs extended flag)
    "enter": (0x0D, False), "backspace": (0x08, False), "tab": (0x09, False), "esc": (0x1B, False),
    "space": (0x20, False), "delete": (0x2E, True), "home": (0x24, True), "end": (0x23, True),
    "pageup": (0x21, True), "pagedown": (0x22, True), "left": (0x25, True), "up": (0x26, True),
    "right": (0x27, True), "down": (0x28, True), "f5": (0x74, False),
}
COMBOS = {"ctrl+a": (0x11, 0x41), "ctrl+c": (0x11, 0x43), "ctrl+v": (0x11, 0x56), "ctrl+x": (0x11, 0x58),
          "ctrl+z": (0x11, 0x5A), "ctrl+l": (0x11, 0x4C), "ctrl+t": (0x11, 0x54), "ctrl+w": (0x11, 0x57),
          "alt+left": (0x12, 0x25), "alt+tab": (0x12, 0x09)}
ACTIONS = ("click", "dblclick", "rclick", "scroll", "type", "key", "move")


# ---------------- monitors / coordinates (pure) ----------------
def name_monitors(raw):
    """raw: mss-style list of {left, top, width, height[, is_primary]} (without the 'all monitors' entry 0).
    -> [{id 1.., x, y, w, h, orient, name, primary}] with the primary first, then left-to-right, top-to-bottom."""
    mons = [dict(m) for m in raw if m.get("width", 0) > 0 and m.get("height", 0) > 0]
    mons.sort(key=lambda m: (0 if m.get("is_primary") else 1, m["left"], m["top"]))
    out = []
    for i, m in enumerate(mons, 1):
        orient = "Portrait" if m["height"] > m["width"] else "Landscape"
        out.append({"id": i, "x": int(m["left"]), "y": int(m["top"]), "w": int(m["width"]), "h": int(m["height"]),
                    "orient": orient, "name": f"Screen {i}", "label": f"Screen {i} ({orient})",
                    "primary": bool(m.get("is_primary")) or (i == 1 and not any(x.get("is_primary") for x in mons))})
    return out


def virtual_rect(mons):
    """(left, top, width, height) of the whole virtual desktop around the monitors."""
    if not mons:
        return 0, 0, 1, 1
    l = min(m["x"] for m in mons)
    t = min(m["y"] for m in mons)
    r = max(m["x"] + m["w"] for m in mons)
    b = max(m["y"] + m["h"] for m in mons)
    return l, t, r - l, b - t


def _clamp01(v):
    v = float(v)
    if v != v:                      # NaN
        raise ValueError("NaN")
    return 0.0 if v < 0 else 1.0 if v > 1 else v


def map_point(nx, ny, rect):
    """A tap at (nx, ny) in 0..1 of a picture of rect=(x, y, w, h) (a monitor, or a window's client area on screen,
    in physical pixels) -> the pixel (px, py) it shows. The picture is the whole rect scaled, so the mapping is
    linear; the phone's zoom / pan is already undone by the phone (it sends picture coordinates)."""
    x, y, w, h = rect
    nx, ny = _clamp01(nx), _clamp01(ny)
    px = x + min(w - 1, int(nx * w))
    py = y + min(h - 1, int(ny * h))
    return px, py


def abs_input(px, py, vrect):
    """Pixel (px, py) on the virtual desktop -> SendInput MOUSEEVENTF_ABSOLUTE | VIRTUALDESK coordinates (0..65535,
    the pixel's centre). Normalised coordinates span the whole virtual desktop whatever the DPI awareness, so the
    pointer lands on the same physical pixel on 100 %, 125 % or 150 % scaled monitors."""
    l, t, w, h = vrect
    ax = int((px - l + 0.5) * 65536 / w)
    ay = int((py - t + 0.5) * 65536 / h)
    return max(0, min(65535, ax)), max(0, min(65535, ay))


def from_abs(ax, ay, vrect):
    """The pixel Windows puts the pointer on for absolute (ax, ay) (its own rounding: floor(a * w / 65536))."""
    l, t, w, h = vrect
    return l + (ax * w) // 65536, t + (ay * h) // 65536


def validate_input(body):
    """The phone's /api/input body -> a clean dict, or raises ValueError with a short reason."""
    if not isinstance(body, dict):
        raise ValueError("bad body")
    a = str(body.get("action") or "")
    if a not in ACTIONS:
        raise ValueError("unknown action")
    tgt = body.get("target") or {}
    kind = str(tgt.get("kind") or "")
    if kind not in ("monitor", "tile"):
        raise ValueError("unknown target")
    out = {"action": a, "kind": kind}
    if kind == "monitor":
        try:
            out["id"] = int(tgt.get("id"))
        except (TypeError, ValueError):
            raise ValueError("bad monitor")
    else:
        import re
        t = str(tgt.get("id") or "")
        if not re.match(r"^[A-Za-z0-9_-]{1,80}$", t):
            raise ValueError("bad tile")
        out["id"] = t
    if a in ("click", "dblclick", "rclick", "scroll", "move"):
        try:
            out["x"], out["y"] = _clamp01(body.get("x")), _clamp01(body.get("y"))
        except (TypeError, ValueError):
            raise ValueError("bad point")
    if a == "scroll":
        try:
            dy = int(body.get("dy") or 0)
        except (TypeError, ValueError):
            raise ValueError("bad scroll")
        out["dy"] = max(-15, min(15, dy))
    if a == "type":
        t = body.get("text")
        if not isinstance(t, str) or not t or len(t) > MAX_TEXT:
            raise ValueError("bad text")
        out["text"] = t
    if a == "key":
        k = str(body.get("key") or "").lower()
        if k not in KEYS and k not in COMBOS:
            raise ValueError("unknown key")
        out["key"] = k
    return out


# ---------------- change detection (pure, PIL) ----------------
class FrameDiff:
    """Changed-frames-only: a picture counts as new when its 64x36 grey thumbnail differs from the last SENT one by
    more than DIFF_THRESH grey levels anywhere (a blinking caret or a ticking clock is a change; JPEG noise is not),
    or when KEEPALIVE_S passed since the last sent one."""

    def __init__(self, thresh=DIFF_THRESH, keepalive=KEEPALIVE_S, clock=time.time):
        self.thresh, self.keepalive, self.clock = thresh, keepalive, clock
        self.last = None
        self.last_t = 0.0
        self.sent = self.skipped = 0

    @staticmethod
    def thumb(img):
        from PIL import Image
        return img.convert("L").resize(DIFF_SIZE, Image.BILINEAR)

    def changed(self, img, force=False):
        from PIL import ImageChops
        th = self.thumb(img)
        now = self.clock()
        new = force or self.last is None or th.size != self.last.size
        if not new:
            lo, hi = ImageChops.difference(th, self.last).getextrema()
            new = hi > self.thresh
        if new or now - self.last_t >= self.keepalive:
            self.last, self.last_t = th, now
            self.sent += 1
            return True
        self.skipped += 1
        return False


# ---------------- data meter ----------------
class DataMeter:
    """Bytes sent to phones (pictures, video, thumbnails): this session (since Phone Link started) and per calendar
    month, kept in path (JSON, saved at most every save_every s and on flush())."""

    def __init__(self, path, clock=time.time, save_every=5.0):
        self.path, self.clock, self.save_every = path, clock, save_every
        self.lock = threading.Lock()
        self.session = 0
        self.by_kind = {}
        self.months = {}
        self._saved = 0.0
        self._dirty = False
        self.load()

    def month(self):
        return time.strftime("%Y-%m", time.localtime(self.clock()))

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            self.months = {str(k): int(v) for k, v in (d.get("months") or {}).items()}
        except (OSError, ValueError, TypeError, AttributeError):
            self.months = {}

    def add(self, n, kind="jpeg"):
        n = int(n or 0)
        if n <= 0:
            return
        with self.lock:
            self.session += n
            self.by_kind[kind] = self.by_kind.get(kind, 0) + n
            m = self.month()
            self.months[m] = self.months.get(m, 0) + n
            self._dirty = True
            due = self.clock() - self._saved >= self.save_every
        if due:
            self.flush()

    def flush(self):
        with self.lock:
            if not self._dirty:
                return
            keep = dict(sorted(self.months.items())[-24:])      # two years is plenty
            self.months = keep
            data = {"v": 1, "months": keep}
            self._dirty = False
            self._saved = self.clock()
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(tmp, self.path)
        except OSError:
            self._dirty = True

    def reset_session(self):
        with self.lock:
            self.session = 0
            self.by_kind = {}

    def info(self):
        with self.lock:
            m = self.months.get(self.month(), 0)
            return {"session": self.session, "month": m, "session_mb": round(self.session / 1048576, 2),
                    "month_mb": round(m / 1048576, 2), "by_kind": dict(self.by_kind)}


# ---------------- capture ----------------
def _mss():
    import mss
    return mss.MSS() if hasattr(mss, "MSS") else mss.mss()


def list_monitors():
    """The PC's monitors (physical pixels), named for the phone."""
    with _mss() as s:
        return name_monitors(s.monitors[1:])


class ScreenGrabber:
    """One monitor's picture, scaled down to max_w. One mss handle per thread (mss handles are per thread)."""

    def __init__(self):
        self.tls = threading.local()

    def _s(self):
        s = getattr(self.tls, "s", None)
        if s is None:
            s = self.tls.s = _mss()
        return s

    def grab(self, mon, max_w=1080):
        from PIL import Image
        shot = self._s().grab({"left": mon["x"], "top": mon["y"], "width": mon["w"], "height": mon["h"]})
        im = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        if im.width > max_w:
            im = im.resize((max_w, max(2, round(im.height * max_w / im.width))), Image.BILINEAR)
        return im


def to_jpeg(im, q):
    out = io.BytesIO()
    im.save(out, "JPEG", quality=int(q), optimize=False)
    return out.getvalue()


def quality(name):
    return QUALITY.get(str(name or "").lower(), QUALITY["medium"])


def fps_of(v, default=5.0):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    return max(0.5, min(15.0, f))


def screen_stream(grabber, mon, fps, qname, alive, clock=time.time, sleep=time.sleep, diff=None):
    """JPEG fallback stream of one monitor: yields ('jpeg', bytes) for changed pictures and ('state', dict) as a
    keep-alive about every 2.5 s, at most fps pictures / s, while alive() is true."""
    q, w = quality(qname)
    diff = diff or FrameDiff()
    period = 1.0 / fps
    last_state = 0.0
    n = 0
    while alive():
        t0 = clock()
        try:
            im = grabber.grab(mon, w)
            if diff.changed(im):
                n += 1
                yield "jpeg", to_jpeg(im, q)
        except Exception as e:
            yield "state", {"why": f"Screen capture failed: {e!r}"[:160], "n": n}
            sleep(1.0)
        if clock() - last_state > 2.5:
            last_state = clock()
            yield "state", {"why": "", "src": "screen", "n": n, "fps": fps, "skipped": diff.skipped}
        dt = clock() - t0
        if dt < period:
            sleep(period - dt)


# ---------------- input (Windows SendInput) ----------------
class Input:
    """SendInput on the interactive desktop. Every call is reached only through an authenticated /api/input."""

    MOVE, LDOWN, LUP, RDOWN, RUP, WHEEL, ABSOLUTE, VIRTUALDESK = 0x1, 0x2, 0x4, 0x8, 0x10, 0x800, 0x8000, 0x4000
    KEYUP, UNICODE, EXTENDED = 0x2, 0x4, 0x1

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.ct = ctypes
        ULONG_PTR = ctypes.c_size_t

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

        class HARDWAREINPUT(ctypes.Structure):
            _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

        class _U(ctypes.Union):
            _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", wintypes.DWORD), ("u", _U)]

        self.INPUT, self.MI, self.KI = INPUT, MOUSEINPUT, KEYBDINPUT
        self.user32 = ctypes.windll.user32
        self.user32.SendInput.argtypes = (wintypes.UINT, ctypes.c_void_p, ctypes.c_int)
        self.lock = threading.Lock()

    def _send(self, items):
        arr = (self.INPUT * len(items))(*items)
        return self.user32.SendInput(len(items), self.ct.byref(arr), self.ct.sizeof(self.INPUT))

    def _mouse(self, flags, ax=0, ay=0, data=0):
        i = self.INPUT(type=0)
        i.u.mi = self.MI(ax, ay, data & 0xFFFFFFFF, flags, 0, 0)
        return i

    def _key(self, vk=0, scan=0, flags=0):
        i = self.INPUT(type=1)
        i.u.ki = self.KI(vk, scan, flags, 0, 0)
        return i

    def move(self, px, py, vrect):
        ax, ay = abs_input(px, py, vrect)
        with self.lock:
            return self._send([self._mouse(self.MOVE | self.ABSOLUTE | self.VIRTUALDESK, ax, ay)])

    def click(self, px, py, vrect, button="left", double=False):
        ax, ay = abs_input(px, py, vrect)
        d, u = (self.RDOWN, self.RUP) if button == "right" else (self.LDOWN, self.LUP)
        base = self.ABSOLUTE | self.VIRTUALDESK
        seq = [self._mouse(self.MOVE | base, ax, ay), self._mouse(d | base, ax, ay), self._mouse(u | base, ax, ay)]
        with self.lock:
            n = self._send(seq)
            if double:
                time.sleep(0.05)
                n += self._send(seq[1:])
        return n

    def scroll(self, px, py, vrect, dy):
        """dy notches: positive scrolls the page down (content moves up), like a finger swipe up."""
        ax, ay = abs_input(px, py, vrect)
        base = self.ABSOLUTE | self.VIRTUALDESK
        with self.lock:
            return self._send([self._mouse(self.MOVE | base, ax, ay), self._mouse(self.WHEEL, 0, 0, -120 * int(dy))])

    def type_text(self, text):
        items = []
        for ch in text:
            if ch == "\n":
                items += [self._key(0x0D), self._key(0x0D, 0, self.KEYUP)]
                continue
            code = ord(ch)
            units = [code] if code < 0x10000 else [0xD800 + ((code - 0x10000) >> 10), 0xDC00 + ((code - 0x10000) & 0x3FF)]
            for u in units:
                items += [self._key(0, u, self.UNICODE), self._key(0, u, self.UNICODE | self.KEYUP)]
        with self.lock:
            return self._send(items) if items else 0

    def key(self, name):
        name = name.lower()
        if name in COMBOS:
            m, k = COMBOS[name]
            seq = [self._key(m), self._key(k), self._key(k, 0, self.KEYUP), self._key(m, 0, self.KEYUP)]
        else:
            vk, ext = KEYS[name]
            f = self.EXTENDED if ext else 0
            seq = [self._key(vk, 0, f), self._key(vk, 0, f | self.KEYUP)]
        with self.lock:
            return self._send(seq)


def window_client_rect(hwnd):
    """A window's client area on screen (x, y, w, h), physical pixels for a per-monitor DPI aware caller."""
    import win32gui
    l, t, r, b = win32gui.GetClientRect(hwnd)
    x, y = win32gui.ClientToScreen(hwnd, (0, 0))
    return x, y, r - l, b - t


def point_on_window(hwnd, px, py):
    """True when the pixel (px, py) on screen shows hwnd (or one of its child windows), i.e. a click there reaches it."""
    import win32gui
    try:
        h = win32gui.WindowFromPoint((px, py))
    except Exception:
        return False
    return bool(h) and (h == hwnd or bool(win32gui.IsChild(hwnd, h)))


def dpi_aware_thread():
    """Physical pixels for this thread's Win32 calls (the Manager's Qt process is per-monitor aware already)."""
    try:
        import ctypes
        ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        pass
