"""Phone Link (v1.0.26), the Qt side: runs the phone server + cloudflared tunnel while Settings > Phone Link is ON and
answers the phone from the Manager's own Live Multi-View.

  tiles      the open Multi-View tiles (profile name + usage-left pill, Closed tab colour rule), read on the UI thread
             every 0.7 s into a snapshot the HTTP threads read
  frame      v1.0.28: every running profile (Multi-View tiles first), live: its window by PrintWindow
             (PW_RENDERFULLCONTENT, works when covered / behind other windows), or when the window gives no picture
             (minimized, hidden, behind an expanded tile) its bridge's DevTools screencast of the active tab; streamed to
             the phone (/api/stream, ~5 fps for the profile being watched, size / quality adapted to the phone's
             connection), one picture per request as the fallback. "Tile hidden" only when neither can work, with why
  focus      the Multi-View's existing Focus (MultiView.focus_tile) for that tile
  usage      the existing usage check (Controller.usage_check) for that tile's profile
  voice      begin (the tile's profile + its active Hark chat are fixed when recording starts) -> upload -> handed to
             that profile's own bridge (command phone_voice): the bridge's page turns it into an Opus .ogg (the v1.0.24
             encoder) and delivers it with the existing Multi-View voice-note send (auto-send into an empty box,
             attach-only next to the user's own text / attachment, never twice, confirmed by the posted message)

Everything stays inside this Manager and its own tiles: nothing switches or hands work to another Hark account."""
import base64
import os
import secrets
import threading
import time

from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtWidgets import QApplication

from . import frame_guard
from . import config, ngrok_link, phone_link, phone_rtc, phone_screens
from .config import log

FRAME_EVERY = 1.0       # s between two captures of one tile (polling fallback)
FPS_POLL = 1.0          # pictures / s for the polling fallback
LEVELS = [(72, 960), (62, 820), (52, 700), (42, 560), (34, 440)]   # (JPEG quality, max width): the stream adapts per phone
WANT_FOR = 5.0          # s a frame request keeps a tile's capture running
START_FOR = 60.0        # s an Agents > Offline "Open" shows Starting… (v1.0.42) until the profile shows up as running
PICK_WAIT = 60.0        # s for the profile's bridge to take the voice note
DELIVER_WAIT = 420.0    # s for the bridge's page to confirm the send (long upload + Hark's 90 s confirm)
URL_WAIT = 45.0         # s for cloudflared to name the trycloudflare URL
NGROK_WAIT = float(os.environ.get("HBM_NGROK_URL_WAIT") or 45)   # s for ngrok to report the fixed link (env: tests)
IN_USE_RETRIES = 3      # ERR_NGROK_334 right after a restart: the old agent's endpoint may still be closing
MAX_W, JPEG_Q = 900, 70


def grab_hwnd(hwnd, max_w=MAX_W, q=JPEG_Q):
    """JPEG bytes of a window's client area via PrintWindow(PW_CLIENTONLY | PW_RENDERFULLCONTENT) (works for a docked,
    covered Cent window; nothing is focused or moved). None when the window gives no picture (minimized / not painted)."""
    import ctypes
    import io
    import win32gui
    import win32ui
    from PIL import Image
    l, t, r, b = win32gui.GetClientRect(hwnd)
    w, h = r - l, b - t
    if w < 16 or h < 16:
        return None
    hdc = win32gui.GetDC(hwnd)
    mdc = sdc = bmp = None
    try:
        mdc = win32ui.CreateDCFromHandle(hdc)
        sdc = mdc.CreateCompatibleDC()
        bmp = win32ui.CreateBitmap()
        bmp.CreateCompatibleBitmap(mdc, w, h)
        sdc.SelectObject(bmp)
        ok = ctypes.windll.user32.PrintWindow(hwnd, sdc.GetSafeHdc(), 3)
        info = bmp.GetInfo()
        bits = bmp.GetBitmapBits(True)
    finally:
        try:
            if bmp:
                win32gui.DeleteObject(bmp.GetHandle())
            if sdc:
                sdc.DeleteDC()
            if mdc:
                mdc.DeleteDC()
        except Exception:
            pass
        win32gui.ReleaseDC(hwnd, hdc)
    if not ok:
        return None
    im = Image.frombuffer("RGB", (info["bmWidth"], info["bmHeight"]), bits, "raw", "BGRX", 0, 1)
    sm = im.resize((32, 24))
    lo, hi = sm.convert("L").getextrema()
    if hi < 8:                                  # all black: the window did not paint (minimized / occluded GPU surface)
        return None
    if im.width > max_w:
        im = im.resize((max_w, max(1, round(im.height * max_w / im.width))), Image.BILINEAR)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=q, optimize=False)
    return out.getvalue()


class PhoneLink(QObject):
    changed = Signal()                 # state / url / error (Settings section, QR dialog)
    progress = Signal(int, int)        # cloudflared download: done, total bytes
    _ui = Signal(object)               # (fn, box, event): run fn on the UI thread for an HTTP thread
    _url = Signal(object, str)         # tunnel, url
    _exit = Signal(object, int, object)  # tunnel, exit code, last lines
    _dl_done = Signal(str, str)        # exe path, error
    _ngerr = Signal(object, str, str, str)   # ngrok tunnel, kind, message, ERR_NGROK code
    _verified = Signal(object, bool, str)    # ngrok tunnel, the fixed link reaches this server, detail

    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.mv_getter = lambda: None
        self.store = phone_link.PhoneStore(os.path.join(config.APPDATA, "phone_link.json"))
        self.server = None
        self.tunnel = None
        self.state = "off"             # off | downloading | starting | connecting | verifying | live | error
        self.url = ""
        self.error = ""
        self.error_kind = ""           # v1.0.29 fixed link: token | domain_in_use | domain_not_yours | sessions | network | setup | …
        self.warn = ""                 # live, with a note (the fixed link could not be opened from this PC)
        self.dl_tool = "cloudflared"   # what "downloading" downloads
        self.link = "quick"            # the link type the running tunnel was started with
        self._in_use = 0               # ERR_NGROK_334 retries of this start
        self.dl = (0, 0)
        self.restarts = []             # times of automatic tunnel restarts (at most 3 in 10 minutes)
        self.lock = threading.Lock()
        self.snap = {"tiles": [], "mv_open": False, "t": 0}
        self.wanted = {}               # tile -> last time a phone asked for its frame
        self.frames = {}               # tile -> {"t", "jpeg", "why"}
        self.frame_ev = threading.Event()
        self._silent = {}              # data dir -> (checked at, browser has --silent-debugger-extension-api)
        self._cast_cmd = {}            # tag -> time a screencast command was queued for its bridge
        self.cap_run = False
        self.jobs = {}                 # vid -> voice note job
        # v1.0.32 Screens + Control
        self.meter = phone_screens.DataMeter(os.path.join(config.APPDATA, "phone_data.json"))
        self.grabber = phone_screens.ScreenGrabber()
        self.rtc = phone_rtc.RtcHub(self._make_grab, self.meter, log)
        self._mons = (0.0, [])
        self._inp = None
        self.texts = {}                # did -> tile composer send (phone text)
        self._ui.connect(self._on_ui, Qt.QueuedConnection)
        self._url.connect(self._on_url, Qt.QueuedConnection)
        self._exit.connect(self._on_exit, Qt.QueuedConnection)
        self._dl_done.connect(self._on_dl, Qt.QueuedConnection)
        self._ngerr.connect(self._on_ngerr, Qt.QueuedConnection)
        self._verified.connect(self._on_verified, Qt.QueuedConnection)
        self.t_snap = QTimer(self, interval=700, timeout=frame_guard.later(self._snapshot, "phone_snapshot"))
        self.t_voice = QTimer(self, interval=1000, timeout=self._voice_tick)
        self.t_url = QTimer(self, singleShot=True, timeout=self._url_timeout)
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.stop)

    # ---------- settings ----------
    def enabled(self):
        return bool(self.ctl.settings["phone_link"])

    def set_enabled(self, on):
        on = bool(on)
        if bool(self.ctl.settings["phone_link"]) != on:
            self.ctl.settings["phone_link"] = on
            self.ctl.settings.save()
        log(f"phone link {'ON' if on else 'OFF'}")
        if on:
            self.start()
        else:
            self.stop()

    # ---------- Allow phone control (v1.0.32-phone) ----------
    def control_allowed(self):
        """Settings > Phone Link > Allow phone control (default ON). Read live by the server on every request."""
        return bool(self.ctl.settings.get("phone_control", True))

    def set_control_allowed(self, on):
        on = bool(on)
        if self.control_allowed() != on:
            self.ctl.settings["phone_control"] = on
            self.ctl.settings.save()
        log(f"phone link: Allow phone control {'ON' if on else 'OFF (view only)'}")
        self.changed.emit()

    def _control_off(self):
        # second line of defence: the server already refuses these routes while control is OFF
        return None if self.control_allowed() else {"ok": False, "error": "control_off", "err": phone_link.CONTROL_OFF_MSG}

    # ---------- link type (v1.0.29) ----------
    def link_type(self):
        t = self.ctl.settings.get("phone_link_type", ngrok_link.LINK_QUICK)
        return t if t in (ngrok_link.LINK_QUICK, ngrok_link.LINK_NGROK) else ngrok_link.LINK_QUICK

    def ngrok_domain(self):
        return ngrok_link.normalize_domain(self.ctl.settings.get("ngrok_domain", ""))

    def token_mask(self):
        return ngrok_link.mask_authtoken(ngrok_link.get_token())

    def fixed_ready(self):
        return bool(self.ngrok_domain()) and bool(ngrok_link.get_token())

    def apply_link(self, link_type, domain=None, token=None):
        """Settings > Phone Link > Save: link type, domain (normalized), a NEW token (None / '' keeps the saved one).
        -> (ok, message). A running Phone Link restarts on the new link."""
        if link_type not in (ngrok_link.LINK_QUICK, ngrok_link.LINK_NGROK):
            return False, "Unknown link type"
        if token:
            token = str(token).strip()
            if not ngrok_link.valid_authtoken(token):
                return False, "That doesn't look like an ngrok authtoken (copy it from dashboard.ngrok.com › Your Authtoken)"
            ngrok_link.set_token(token, log)
        if domain is not None:
            d = ngrok_link.normalize_domain(domain)
            if str(domain).strip() and not d:
                return False, "The domain should look like xyz.ngrok-free.app (dashboard.ngrok.com › Domains)"
            self.ctl.settings["ngrok_domain"] = d
        if link_type == ngrok_link.LINK_NGROK and not self.fixed_ready():
            self.ctl.settings.save()
            return False, "The fixed link needs both the ngrok authtoken and your static domain"
        self.ctl.settings["phone_link_type"] = link_type
        self.ctl.settings.save()
        log(f"phone link: link type {link_type}" + (f", domain {self.ngrok_domain()}" if link_type == ngrok_link.LINK_NGROK else ""))
        if self.enabled():
            self.stop()
            self.start()
        self.changed.emit()
        return True, "Saved"

    def use_quick(self):
        """'Use Quick link instead' after a fixed-link error."""
        return self.apply_link(ngrok_link.LINK_QUICK)

    @property
    def pin(self):
        return self.store.pin

    def set_pin(self, pin):
        """A new PIN (6 digits): phones signed in with the old one have to enter the new one."""
        if pin == self.store.pin:
            return False
        self.store.set_pin(pin)
        self.logout_all(quiet=True)
        if self.server:
            self.server.guard.reset()
        log("phone link: PIN changed, phones logged out")
        self.changed.emit()
        return True

    def new_pin(self):
        p = phone_link.new_pin()
        while p == self.store.pin:
            p = phone_link.new_pin()
        self.set_pin(p)
        return p

    def logout_all(self, quiet=False):
        if self.server:
            self.server.logout_all()
        else:
            self.store.rotate_secret()
            if not quiet:
                log("phone link: all phones logged out (new session secret)")
        self.changed.emit()

    # ---------- lifecycle ----------
    def running(self):
        return self.state not in ("off", "error") or self.server is not None

    def _set(self, state, error="", kind=""):
        self.state, self.error = state, error
        self.error_kind = kind if state == "error" else ""
        if state != "live":
            self.warn = ""
        self.changed.emit()

    def start(self):
        if self.server is not None:
            return
        self.url = ""
        self.restarts = []
        web = config.resource_path("hark_manager", "phone_web")
        try:
            self.server = phone_link.PhoneServer(self, self.store, web, log=log)
            self.server.start(0)
        except Exception as e:
            self.server = None
            log(f"phone link: server failed: {e!r}")
            return self._set("error", f"Phone server didn't start: {e}")
        self.t_snap.start()
        self.t_voice.start()
        self.meter.reset_session()
        self._snapshot()
        self.cap_run = True
        threading.Thread(target=self._cap_loop, daemon=True, name="phone-link-capture").start()
        self.link = self.link_type()
        self._in_use = 0
        if self.link == ngrok_link.LINK_NGROK:
            return self._start_fixed()
        exe = phone_link.find_cloudflared(config.TOOL_DIR, config.LOCALDATA)
        if exe:
            self._start_tunnel(exe)
        else:
            self._download()

    def _download(self, tool="cloudflared"):
        self.dl = (0, 0)
        self.dl_tool = tool
        self._set("downloading")
        log(f"phone link: {tool}.exe not found, downloading the official release")

        def prog(done, total):
            self.dl = (done, total)
            self.progress.emit(int(done), int(total))

        def run():
            try:
                fn = ngrok_link.download_ngrok if tool == "ngrok" else phone_link.download_cloudflared
                exe = fn(config.TOOL_DIR, config.LOCALDATA, prog, log, cancelled=lambda: self.server is None)
                self._dl_done.emit(exe, "")
            except Exception as e:
                log(f"phone link: {tool} download failed: {e!r}")
                self._dl_done.emit("", str(e))
        threading.Thread(target=run, daemon=True, name="phone-link-download").start()

    def _on_dl(self, exe, err):
        if self.server is None:
            return
        if exe:
            return self._start_ngrok(exe) if self.dl_tool == "ngrok" else self._start_tunnel(exe)
        self._set("error", f"{self.dl_tool} download failed: {err[:160]}. Check the internet, then turn Phone Link OFF and ON.",
                  "download" if self.dl_tool == "ngrok" else "")

    # ---------- fixed link: ngrok (v1.0.29) ----------
    def _start_fixed(self):
        if not self.ngrok_domain() or not ngrok_link.get_token():
            return self._set("error", "The fixed link needs your ngrok authtoken and static domain: paste them below "
                                      "(or use the Quick link).", "setup")
        exe = ngrok_link.find_ngrok(config.TOOL_DIR, config.LOCALDATA)
        if exe:
            self._start_ngrok(exe)
        else:
            self._download("ngrok")

    def _start_ngrok(self, exe):
        if self.tunnel:
            self.tunnel.stop()
        self.url = ""
        cfg = os.path.join(config.LOCALDATA, "ngrok", "hbm-ngrok.yml")
        t = ngrok_link.NgrokTunnel(exe, self.server.port, self.ngrok_domain(), ngrok_link.get_token(), cfg, log=log)
        self.tunnel = t
        t.on_url = lambda u: self._url.emit(t, u)
        t.on_error = lambda kind, msg, code: self._ngerr.emit(t, kind, msg, code)
        t.on_exit = lambda code, lines: self._exit.emit(t, code, lines)
        try:
            t.start()
        except Exception as e:
            self.tunnel = None
            log(f"phone link: ngrok start failed: {e!r}")
            return self._set("error", f"ngrok didn't start: {e}", "other")
        self.t_url.start(int(NGROK_WAIT * 1000))
        self._set("connecting")

    def _on_ngerr(self, tunnel, kind, msg, code):
        if tunnel is not self.tunnel or self.server is None or self.url:
            return
        if kind == "domain_in_use" and self._in_use < IN_USE_RETRIES:
            self._in_use += 1
            log(f"phone link: {code or 'domain in use'}: the domain is still online (an old agent closing?), "
                f"retry {self._in_use}/{IN_USE_RETRIES} in 6 s")
            tunnel.stop()
            self.t_url.stop()
            exe = tunnel.exe
            QTimer.singleShot(6000, lambda: self._retry_ngrok(tunnel, exe))
            return
        self.t_url.stop()
        tunnel.stop()
        self.tunnel = None
        self._set("error", msg, kind)

    def _retry_ngrok(self, old, exe):
        if self.tunnel is old and self.server is not None and not self.url:
            self._start_ngrok(exe)

    def _on_verified(self, tunnel, ok, detail):
        if tunnel is not self.tunnel or self.server is None:
            return
        if ok:
            log(f"phone link: fixed link checked from this PC: {self.url}/healthz answers this Manager")
            self.warn = ""
        else:
            log(f"phone link: fixed link check from this PC failed: {detail}")
            self.warn = (f"The link is up, but this PC couldn't open it ({detail[:90]}). Try it on the phone.")
        self._set("live")

    def _verify(self, tunnel, url):
        sid = self.server.sid if self.server else ""

        def run():
            ok, detail = False, ""
            for i in range(4):
                ok, detail = ngrok_link.verify_url(url, sid)
                if ok or tunnel is not self.tunnel:
                    break
                time.sleep(2.5)
            self._verified.emit(tunnel, ok, detail)
        threading.Thread(target=run, daemon=True, name="phone-link-verify").start()

    def _start_tunnel(self, exe, protocol=""):
        if self.tunnel:
            self.tunnel.stop()
        self.url = ""
        self.tunnel = phone_link.Tunnel(exe, self.server.port, log=log, protocol=protocol)
        t = self.tunnel
        t.on_url = lambda u: self._url.emit(t, u)
        t.on_exit = lambda code, lines: self._exit.emit(t, code, lines)
        try:
            t.start()
        except Exception as e:
            self.tunnel = None
            log(f"phone link: cloudflared start failed: {e!r}")
            return self._set("error", f"cloudflared didn't start: {e}")
        self.t_url.start(int(URL_WAIT * 1000))
        self._set("connecting")

    def _on_url(self, tunnel, url):
        if tunnel is not self.tunnel:
            return
        self.t_url.stop()
        self.url = url
        log(f"phone link: live at {url}")
        try:
            n = len(phone_link.qr_matrix(url))
            log(f"phone link: QR code ready ({n}x{n} modules)")
        except Exception as e:                  # the dialog then shows the link as text only
            log(f"phone link: QR code library missing / failed: {e!r}")
        if isinstance(tunnel, ngrok_link.NgrokTunnel):
            self._set("verifying")
            return self._verify(tunnel, url)
        self._set("live")

    def _url_timeout(self):
        t = self.tunnel
        if t is None or self.url:
            return
        if isinstance(t, ngrok_link.NgrokTunnel):
            t.stop()
            self.tunnel = None
            if t.net_seen:
                kind, msg = ngrok_link.classify_error("", "no internet")
            else:
                last = " | ".join(x for x in t.lines[-2:])[:160]
                kind, msg = "other", f"ngrok didn't report the fixed link in {int(NGROK_WAIT)} s. {last}".strip()
            return self._set("error", msg, kind)
        if not t.protocol:
            log("phone link: no tunnel URL in time, retrying with protocol http2")
            return self._start_tunnel(t.exe, "http2")
        t.stop()
        self.tunnel = None
        self._set("error", "No Cloudflare tunnel link (internet / firewall?). Turn Phone Link OFF and ON.")

    def _on_exit(self, tunnel, code, lines):
        if tunnel is not self.tunnel or self.server is None:
            return
        if isinstance(tunnel, ngrok_link.NgrokTunnel) and tunnel.err:
            return                              # its error was already shown (_on_ngerr)
        now = time.time()
        self.restarts = [x for x in self.restarts if now - x < 600] + [now]
        if len(self.restarts) > 3:
            self.tunnel = None
            self.url = ""
            last = " | ".join(str(x) for x in (lines or [])[-2:])[:200]
            return self._set("error", f"cloudflared keeps stopping (code {code}). {last}")
        if isinstance(tunnel, ngrok_link.NgrokTunnel):
            log(f"phone link: ngrok ended (code {code}); restarting it (same fixed link)")
            return self._start_ngrok(tunnel.exe)
        log(f"phone link: cloudflared ended (code {code}); restarting it (the link changes, scan the new QR)")
        self._start_tunnel(tunnel.exe, tunnel.protocol)

    def stop(self):
        """OFF / Manager closing: tunnel and server stop, no cloudflared is left running."""
        self.t_url.stop()
        self.t_snap.stop()
        self.t_voice.stop()
        self.cap_run = False
        self.frame_ev.set()
        t, self.tunnel = self.tunnel, None
        if t:
            t.stop()
        s, self.server = self.server, None
        if s:
            s.stop()
        try:
            self.rtc.stop()
        except Exception as e:
            log(f"phone link: webrtc stop failed: {e!r}")
        self.meter.flush()
        self.url = ""
        with self.lock:
            self.frames.clear()
            self.wanted.clear()
        br = getattr(self.ctl, "bridge", None)
        if br is not None and hasattr(br, "cast_want"):
            with br.lock:
                br.cast_want.clear()           # every bridge screencast stops at its next frame / keep-alive
        for j in self.jobs.values():
            if j["state"] in ("recording", "queued", "delivering"):
                j.update(state="error", msg="Phone Link turned off")
        if self.state != "off":
            self._set("off")

    # ---------- UI thread bridge for the HTTP threads ----------
    def _on_ui(self, item):
        fn, box, ev = item
        try:
            box["r"] = fn()
        except Exception as e:
            box["e"] = e
        ev.set()

    def ui(self, fn, timeout=8.0):
        if threading.current_thread() is threading.main_thread():
            return fn()
        box, ev = {}, threading.Event()
        self._ui.emit((fn, box, ev))
        if not ev.wait(timeout):
            raise TimeoutError("Manager is busy, try again")
        if "e" in box:
            raise box["e"]
        return box["r"]

    # ---------- tiles snapshot (UI thread) ----------
    def _mv(self):
        try:
            return self.mv_getter()
        except Exception:
            return None

    def _snapshot(self):
        """Every open Multi-View tile, then (v1.0.28) every other running profile of this Manager: each one gets a
        live picture on the phone, from its window (PrintWindow) or, when the window gives none (minimized, hidden),
        from its bridge's screencast.
        v1.0.42: 'running' = its browser is really open (a Multi-View pane, a window / docked window of it, or one of its
        own Cent processes shows a window). A bridge that checked in a moment ago or Cent left running in the background
        with no window is NOT running any more: those profiles, and every closed one, go to the Agents tab's Offline
        list (with an Open button) and never to the Live grid."""
        mv = self._mv()
        tiles = []
        mv_open = bool(mv is not None and mv.isVisible())
        seen = set()
        if mv_open:
            for pane in list(mv.panes):
                p = self.ctl.profile(pane.dir)
                if p is None or p.directory in seen:
                    continue
                seen.add(p.directory)
                tiles.append(self._tile_rec(p, int(pane.hwnd or 0), True))
        offline = []
        for p in list(self.ctl.profiles):
            if p.directory in seen:
                continue
            hw = int(self.ctl.embedded.get(p.directory) or 0)
            wins = self.ctl.windows.get(p.directory) or []
            if not hw and wins:
                vis = [w for w in wins if not w[3]]
                hw = int((vis or wins)[0][0])
            st = self._proc_state(p)
            if hw or wins or st == "open":
                tiles.append(self._tile_rec(p, hw, False))
            else:
                offline.append(self._off_rec(p, st))
        starting = self.__dict__.setdefault("starting", {})
        for t in tiles:
            starting.pop(t["id"], None)          # it came up: no longer "Starting…"
        with self.lock:
            self.snap = {"tiles": tiles, "offline": offline, "mv_open": mv_open, "t": time.time()}

    def _proc_state(self, p):
        """v1.0.42: the profile's process state from the last background read: 'open' (a process of its own
        --user-data-dir shows a window), 'background' (Cent still runs, no window) or '' (closed / not read yet)."""
        self._proc_running(p)
        return str((getattr(self, "_procs", None) or {}).get(p.directory) or "")

    def _proc_running(self, p):
        """v1.0.34: the profile's Cent runs (a process with its --user-data-dir). The process list is read off the UI
        thread, at most every 5 s; until the first read finishes the answer is False (the window checks still apply).
        v1.0.42: only 'open' counts (a window of it is up); 'background' (no window) is offline on the phone."""
        now = time.time()
        if now - getattr(self, "_procs_t", 0) > 5.0 and not getattr(self, "_procs_busy", False):
            self._procs_busy, self._procs_t = True, now
            profs = list(self.ctl.profiles)

            def run():
                try:
                    from . import multiselect
                    snap = multiselect.snapshot()
                    st = {}
                    for q in profs:
                        try:
                            st[q.directory] = str(self.ctl.profile_state(q, snap) or "")
                        except Exception:
                            st[q.directory] = ""
                    self._procs = st
                except Exception as e:
                    log(f"phone link: process check failed: {e!r}")
                finally:
                    self._procs_busy = False
            threading.Thread(target=run, daemon=True, name="phone-link-procs").start()
        return (getattr(self, "_procs", None) or {}).get(p.directory) == "open"

    def _off_rec(self, p, st=""):
        """v1.0.42: one closed profile for the Agents tab's Offline list."""
        d, m = self.ctl.usage.left(p.tag)
        t0 = (self.__dict__.get("starting") or {}).get(p.tag, 0)
        return {"id": p.tag, "dir": p.directory, "name": p.name, "usage": phone_link.usage_pill(d, m),
                "state": "background" if st == "background" else "closed",
                "starting": bool(t0 and time.time() - t0 < START_FOR)}

    def _tile_rec(self, p, hw, in_mv):
        d, m = self.ctl.usage.left(p.tag)
        rec = self.ctl.usage.get(p.tag)
        return {"id": p.tag, "dir": p.directory, "data_dir": p.data_dir, "name": p.name, "hwnd": hw, "mv": in_mv,
                "usage": phone_link.usage_pill(d, m), "checked": rec.get("checked") or 0,
                "bridge": bool(self.ctl.bridge_seen(p, 75))}

    def _tile(self, tile):
        with self.lock:
            return next((dict(t) for t in self.snap["tiles"] if t["id"] == tile), None)

    # ---------- capture thread ----------
    def _silent_debugger(self, data_dir):
        """The profile's browser runs with --silent-debugger-extension-api (Manager launches since v1.0.28): its
        bridge may screencast without Chrome's 'started debugging this browser' bar. Cached 15 s."""
        now = time.time()
        c = self._silent.get(data_dir)
        if c and now - c[0] < 15:
            return c[1]
        ok = False
        try:
            import psutil
            want = os.path.normcase(os.path.abspath(data_dir)).rstrip("\\/")
            for x in psutil.process_iter(["name", "cmdline"]):
                if (x.info["name"] or "").lower() != "chrome.exe":
                    continue
                cl = x.info["cmdline"] or []
                udd = next((a.split("=", 1)[1].strip('"') for a in cl if a.startswith("--user-data-dir=")), "")
                if udd and os.path.normcase(os.path.abspath(udd)).rstrip("\\/") == want and not any(a.startswith("--type=") for a in cl):
                    ok = "--silent-debugger-extension-api" in cl
                    break
        except Exception as e:
            log(f"phone link: browser flags check failed: {e!r}")
        self._silent[data_dir] = (now, ok)
        return ok

    def _capture(self, info, fps, lvl):
        """(jpeg or None, source, reason[, screencast frame no]). Window picture first (PrintWindow, works covered /
        behind other windows); else the bridge's screencast (minimized / hidden window); else why not."""
        q, w = LEVELS[lvl]
        hw = info["hwnd"]
        if hw:
            try:
                import win32gui
                if not win32gui.IsWindow(hw):
                    win_why = "Window closed"
                elif win32gui.IsIconic(hw):
                    win_why = "Window minimized"
                else:
                    jpg = grab_hwnd(hw, w, q)
                    if jpg is not None:
                        return jpg, "window", ""
                    win_why = "Window hidden"
            except Exception as e:
                win_why = f"Window capture failed: {e!r}"[:120]
        else:
            win_why = "No window"
        tag = info["id"]
        br = getattr(self.ctl, "bridge", None)
        if br is None or not hasattr(br, "cast_request"):
            return None, "", win_why
        if not info["bridge"]:
            return None, "", f"{win_why}, and this profile's bridge isn't connected"
        if not self._silent_debugger(info["data_dir"]):
            return None, "", (f"{win_why}. To see it live while hidden, Stop and Play this profile once "
                              "from the Manager (v1.0.28+ starts it ready for live view)")
        now = time.time()
        br.cast_request(tag, fps, q, w)
        f = br.cast_frame(tag)
        if not f or now - br.cast_alive(tag) > 3.0:
            if now - self._cast_cmd.get(tag, 0) > 5.0:
                self._cast_cmd[tag] = now
                br.queue_command(tag, {"type": "screencast", "on": True, "fps": fps, "q": q, "w": w})
        if f and now - max(f["t"], br.cast_alive(tag)) < 4.0:
            return f["jpeg"], "bridge", "", f["n"]
        return None, "starting", "Starting live view…"

    def _cap_loop(self):
        while self.cap_run:
            now = time.time()
            with self.lock:
                want = {t: dict(v) for t, v in self.wanted.items() if now - v["t"] < WANT_FOR}
                tiles = {t["id"]: t for t in self.snap["tiles"]}
            nxt = 0.15
            for tid, wv in want.items():
                info = tiles.get(tid)
                if not info:
                    continue
                last = self.frames.get(tid) or {}
                # the bridge sends its own pictures at the asked rate: look for a new one often (cheap), so none waits
                every = 0.05 if last.get("src") in ("bridge", "starting") else 1.0 / max(0.5, wv["fps"])
                due = last.get("tc", 0) + every
                if now < due:
                    nxt = min(nxt, due - now)
                    continue
                try:
                    r = self._capture(info, wv["fps"], wv["lvl"])
                except Exception as e:
                    log(f"phone link: capture {tid} failed: {e!r}")
                    r = (None, "", f"Capture failed: {e!r}"[:120])
                jpg, src, why = r[0], r[1], r[2]
                cn = r[3] if len(r) > 3 else None
                with self.lock:
                    f = dict(self.frames.get(tid) or {"n": 0, "jpeg": None, "t": 0})
                    f["tc"] = time.time()
                    if jpg is not None and (cn is None or cn != f.get("cn")):
                        f.update(jpeg=jpg, t=time.time(), n=f["n"] + 1, src=src, why="", cn=cn, lvl=wv["lvl"])
                    elif jpg is not None:
                        f.update(why="", src=src)           # same screencast frame (still page): kept, not resent
                    else:
                        f.update(why=why, src=src)          # the last picture is kept; the reason is added
                    self.frames[tid] = f
                self.frame_ev.set()
                nxt = min(nxt, every)
            self.frame_ev.clear()
            self.frame_ev.wait(max(0.02, nxt))

    def _want(self, tile, fps, lvl):
        with self.lock:
            self.wanted[tile] = {"t": time.time(), "fps": float(fps), "lvl": int(lvl)}
        self.frame_ev.set()

    # ---------- backend for PhoneServer (HTTP threads) ----------
    def tiles(self):
        with self.lock:
            s = self.snap
            out = []
            now = time.time()
            for t in s["tiles"]:
                f = self.frames.get(t["id"]) or {}
                # 'hidden' only when no picture can be made (not while a live view is starting)
                hidden = f.get("why", "") if (f.get("why") and f.get("src") != "starting"
                                              and (not f.get("jpeg") or now - f.get("t", 0) > 8)) else ""
                out.append({"id": t["id"], "name": t["name"], "usage": t["usage"], "hidden": hidden, "online": True,
                            "checked": t["checked"], "bridge": t["bridge"], "mv": t["mv"]})
            off = [{"id": o["id"], "name": o["name"], "usage": o["usage"], "state": o["state"], "starting": o["starting"]}
                   for o in s.get("offline", [])]
            r = {"ok": True, "mv_open": s["mv_open"], "version": _version(), "tiles": out, "offline": off,
                 "counts": {"running": len(out), "offline": len(off)}}
        u = self._update_brief()
        if u:
            r["update"] = u
        return r

    # ---------- v1.0.32 Screens + Control ----------
    def count(self, n, kind="jpeg"):
        self.meter.add(n, kind)

    def rtc_on(self):
        """WebRTC video is used unless aiortc is missing, the env HBM_PHONE_NO_RTC=1 (tests) or Settings say no."""
        if os.environ.get("HBM_PHONE_NO_RTC") == "1":
            return False
        if not self.ctl.settings.get("phone_rtc", True):
            return False
        return phone_rtc.available()

    def monitors(self, fresh=False):
        t, mons = self._mons
        if fresh or not mons or time.time() - t > 5:
            mons = phone_screens.list_monitors()
            self._mons = (time.time(), mons)
        return mons

    def _monitor(self, mid):
        m = next((x for x in self.monitors() if x["id"] == mid), None)
        if m is None:
            m = next((x for x in self.monitors(True) if x["id"] == mid), None)
        if m is None:
            raise ValueError("That screen is not connected")
        return m

    def screens(self):
        try:
            mons = self.monitors(True)
            err = ""
        except Exception as e:
            mons, err = [], f"Screen list failed: {e!r}"[:160]
        return {"ok": not err, "err": err, "screens": [{k: m[k] for k in ("id", "name", "label", "orient", "w", "h", "primary")}
                                                       for m in mons],
                "rtc": self.rtc_on(), "stun": phone_rtc.STUN, "data": self.meter.info()}

    def data_info(self):
        return {"ok": True, "data": self.meter.info(), "rtc": self.rtc.info()}

    def screen_stream(self, mid, fps, qname, alive):
        mon = self._monitor(int(mid))
        return phone_screens.screen_stream(self.grabber, mon, phone_screens.fps_of(fps), qname or "medium", alive)

    TILE_LVL = {"high": 0, "medium": 1, "low": 3}

    def _make_grab(self, src, qname, fps):
        """The picture source of one WebRTC video: a monitor (mss) or a tile (its live picture, window or bridge)."""
        kind = str((src or {}).get("kind") or "")
        if kind == "monitor":
            mon = self._monitor(int(src.get("id") or 0))
            w = phone_screens.quality(qname)[1]
            return lambda: self.grabber.grab(mon, w)
        if kind == "tile":
            tid = str(src.get("id") or "")
            if not phone_link.TILE_RE.match(tid) or self._tile(tid) is None:
                raise ValueError("This profile is no longer running")
            lvl = self.TILE_LVL.get(qname, 1)
            st = {"n": None, "im": None}

            def grab():
                import io
                from PIL import Image
                self._want(tid, fps, lvl)
                with self.lock:
                    f = dict(self.frames.get(tid) or {})
                if f.get("jpeg") and f.get("n") != st["n"]:
                    st["n"], st["im"] = f["n"], Image.open(io.BytesIO(f["jpeg"])).convert("RGB")
                return st["im"]
            return grab
        raise ValueError("unknown video source")

    def rtc_offer(self, body):
        if not self.rtc_on():
            return {"ok": False, "fallback": True, "err": "WebRTC is off on the PC: pictures come over the link"}
        src = body.get("src") or {}
        fps = phone_screens.fps_of(body.get("fps"))
        q = str(body.get("q") or "medium").lower()
        r = self.rtc.offer(str(body.get("sdp") or ""), str(body.get("type") or ""), src, fps, q)
        return r

    def rtc_close(self, pid):
        return self.rtc.close(pid)

    def _input(self):
        if self._inp is None:
            self._inp = phone_screens.Input()
        return self._inp

    def input(self, cmd):
        """A tap / scroll / key / text from the phone (validated, PIN session checked by the server)."""
        off = self._control_off()
        if off:
            return off
        phone_screens.dpi_aware_thread()
        inp = self._input()
        mons = self.monitors()
        vrect = phone_screens.virtual_rect(mons)
        a = cmd["action"]
        if cmd["kind"] == "monitor":
            rect = (lambda m: (m["x"], m["y"], m["w"], m["h"]))(self._monitor(cmd["id"]))
            hw = 0
        else:
            info = self._tile(cmd["id"])
            if info is None:
                return {"ok": False, "err": "This profile is no longer running"}
            hw = int(info.get("hwnd") or 0)
            import win32gui
            if not hw or not win32gui.IsWindow(hw) or win32gui.IsIconic(hw):
                return {"ok": False, "err": "This tile has no window on the PC right now. Tap Focus on PC first."}
            rect = phone_screens.window_client_rect(hw)
        if a in ("type", "key"):
            if hw:
                import win32gui
                root = win32gui.GetAncestor(hw, 2)
                if win32gui.GetAncestor(win32gui.GetForegroundWindow(), 2) != root:
                    return {"ok": False, "err": "Tap inside the tile first (or Focus on PC), then type"}
            n = inp.type_text(cmd["text"]) if a == "type" else inp.key(cmd["key"])
            return {"ok": bool(n), "err": "" if n else "Windows refused the keys (a protected window is in front?)"}
        px, py = phone_screens.map_point(cmd["x"], cmd["y"], rect)
        if hw and not phone_screens.point_on_window(hw, px, py):
            return {"ok": False, "err": "Something covers this tile on the PC. Tap Focus on PC, then tap again."}
        if a == "scroll":
            n = inp.scroll(px, py, vrect, cmd["dy"])
        elif a == "move":
            n = inp.move(px, py, vrect)
        else:
            n = inp.click(px, py, vrect, "right" if a == "rclick" else "left", a == "dblclick")
        return {"ok": bool(n), "x": px, "y": py, "err": "" if n else "Windows refused the click (a protected window is in front?)"}

    def tile_send(self, tile, text):
        """The tile's composer from the phone: the text goes to that profile's active Hark chat once (its own
        dispatch ID, the existing send path of Get Note), confirmed by the posted message."""
        off = self._control_off()
        if off:
            return off
        def run():
            info = self._tile(tile)
            p = self.ctl.profile(info["dir"]) if info else None
            if p is None:
                return {"ok": False, "err": "This profile is no longer running"}
            url, title, send_url = self.ctl.getnote.active_chat(p)
            if not send_url:
                why = "This profile's bridge isn't connected" if not self.ctl.bridge_seen(p, 75) else "No Hark chat open in this tile"
                return {"ok": False, "err": why}
            st = self.ctl.state.get(p.directory) or {}
            tab = next((t for t in st.get("tabs") or [] if t.get("active") and (t.get("url") or "").split("#")[0] == send_url), None)
            if tab is None:
                return {"ok": False, "err": "No Hark chat open in this tile"}
            rec = self.ctl.send_prompt(p.tag, tab.get("id"), send_url, text, alias=f"phone {p.name}",
                                       key_extra=secrets.token_hex(6), allow_chat=True)
            if not rec:
                return {"ok": False, "err": "This chat can't take a message from the phone"}
            self.texts[rec["id"]] = {"tile": tile, "t": time.time()}
            log(f"phone link: text for {p.tag} queued ({len(text)} chars, dispatch {rec['id'][:8]})")
            return {"ok": True, "did": rec["id"], "msg": "Sending to " + p.name + (f" · {title}" if title else "") + "…"}
        return self.ui(run)

    def tile_send_status(self, did):
        rec = (getattr(self.ctl, "dispatches", None) or {}).get(did)
        if rec is None or did not in self.texts:
            return {"ok": False, "state": "error", "err": "Message not found"}
        st = rec.get("status") or "queued"
        msgs = {"queued": "Sending…", "picked": "Sending…", "sent": "Sent ✓", "unconfirmed": "Sent, but Hark didn't confirm yet",
                "blocked": "Not sent: " + (rec.get("reason") or "the chat changed"), "expired": "Not sent: the profile didn't answer",
                "duplicate": "Already sent"}
        return {"ok": st not in ("blocked", "expired"), "state": st, "msg": msgs.get(st, st)}

    # ---------- Update from GitHub (v1.0.29) ----------
    def _upd(self):
        return getattr(self.ctl, "updates", None)

    def _update_brief(self):
        u = self._upd()
        if u is None:
            return None
        try:
            i = u.info()
        except Exception:
            return None
        return {k: i.get(k) for k in ("current", "latest", "available", "state", "step", "step_text", "msg", "to", "link_type",
                                      "mode", "mode_text", "steps")}

    def update_info(self):
        u = self._upd()
        if u is None:
            return {"state": "idle", "available": False, "current": _version()}
        return u.info()

    def update_check(self):
        u = self._upd()
        if u is None:
            return {"ok": False, "err": "Updates are not available"}
        started = self.ui(u.check_now)
        return {"ok": True, "msg": "Checking GitHub…" if started else "Already checking", "checking": True}

    def update_start(self, version=""):
        u = self._upd()
        if u is None:
            return {"ok": False, "err": "Updates are not available"}
        ok, msg = self.ui(lambda: u.start_update(version))
        return {"ok": ok, "msg": msg if ok else "", "err": "" if ok else msg}

    def frame(self, tile):
        """One picture (the phone page's polling fallback)."""
        if self._tile(tile) is None:
            return {"why": "This profile is no longer running"}
        self._want(tile, FPS_POLL, 1)
        t_end = time.time() + 3.0
        while time.time() < t_end:
            with self.lock:
                f = dict(self.frames.get(tile) or {})
            if f.get("jpeg") and time.time() - f["t"] < 6.0:
                return {"jpeg": f["jpeg"], "at": f["t"], "why": ""}
            if f.get("why") and f.get("src") != "starting" and time.time() - f.get("tc", 0) < 2.0:
                # v1.0.34: no new picture can be made right now: the last one (if any) beats an empty view
                return {"jpeg": f["jpeg"], "at": f["t"], "why": ""} if f.get("jpeg") else {"why": f["why"]}
            if f.get("jpeg") and time.time() > t_end - 2.0:
                return {"jpeg": f["jpeg"], "at": f["t"], "why": ""}      # 1 s with nothing newer: the last picture
            time.sleep(0.05)
        return {"why": "No picture of this profile yet"}

    def thumbs(self, wait=1.5):
        """v1.0.34 grid: the latest picture of EVERY listed tile in one go (the phone asks once per refresh instead of
        once per tile). Waits up to `wait` s only for tiles that have no picture yet."""
        with self.lock:
            ids = [t["id"] for t in self.snap["tiles"]]
        for t in ids:
            self._want(t, FPS_POLL, 3)
        t_end = time.time() + wait
        while True:
            with self.lock:
                fr = {t: (self.frames.get(t) or {}) for t in ids}
                out = [{"id": t, "jpeg": f["jpeg"], "at": f.get("t", 0)} for t, f in fr.items() if f.get("jpeg")]
            if len(out) == len(ids) or time.time() >= t_end:
                return out
            time.sleep(0.05)

    def stream_next(self, tile, after_n, fps, lvl, timeout=2.5):
        """Live stream (phone_link /api/stream): the next new picture after frame number after_n, or the current
        state when none came within timeout: {"jpeg"?, "n", "why", "src", "at"}; None when the tile is gone."""
        if self._tile(tile) is None:
            return None
        self._want(tile, fps, lvl)
        t_end = time.time() + timeout
        while True:
            with self.lock:
                f = dict(self.frames.get(tile) or {"n": 0})
            if f.get("jpeg") and f["n"] != after_n:
                return {"jpeg": f["jpeg"], "n": f["n"], "why": "", "src": f.get("src", ""), "at": f["t"]}
            if time.time() >= t_end:
                return {"n": f.get("n", 0), "why": f.get("why", ""), "src": f.get("src", ""), "at": f.get("t", 0)}
            self._want(tile, fps, lvl)
            time.sleep(0.03)

    def focus(self, tile):
        off = self._control_off()
        if off:
            return off
        def run():
            mv, info = self._mv(), self._tile(tile)
            if info is None:
                return {"ok": False, "err": "This profile is no longer running"}
            if info.get("mv") and mv is not None:
                ok = mv.focus_tile(info["dir"])
            else:
                p = self.ctl.profile(info["dir"])
                ok = bool(p and self.ctl.focus_profile(p))
            log(f"phone link: Focus {tile} -> {ok}")
            return {"ok": bool(ok), "msg": "Tile focused on PC" if ok else "", "err": "" if ok else "Not found on the PC"}
        return self.ui(run)

    def start_profile(self, tile):
        """v1.0.42 Agents > Offline > Open: start a closed profile on the PC through the same path as the Manager's own
        Play button (Controller.launch). Refused while Allow phone control is OFF (the server already answers 403)."""
        off = self._control_off()
        if off:
            return off

        def run():
            p = next((q for q in list(self.ctl.profiles) if q.tag == tile), None)
            if p is None:
                return {"ok": False, "err": "Profile not found on the PC"}
            if self._tile(tile) is not None:
                return {"ok": True, "running": True, "msg": f"{p.name} is already running"}
            starting = self.__dict__.setdefault("starting", {})
            if time.time() - starting.get(tile, 0) < 20:
                return {"ok": True, "starting": True, "msg": f"Starting {p.name}\u2026"}
            exe = self.ctl.cent_exe() if hasattr(self.ctl, "cent_exe") else "x"
            if not exe:
                return {"ok": False, "err": "Cent Browser path is not set on the PC"}
            self.ctl.launch(p)
            notes = getattr(self.ctl, "notes", None)
            if notes is not None and hasattr(notes, "set_started"):
                try:
                    notes.set_started(p.tag, time.time(), "phone")   # v1.0.46 Filter 'Last used from phone'
                except Exception as e:
                    log(f"phone link: set_started {p.tag}: {e}")
            starting[tile] = time.time()
            log(f"phone link: Open (start) {p.tag} '{p.name}' from the phone")
            return {"ok": True, "starting": True, "msg": f"Starting {p.name}\u2026"}
        return self.ui(run)

    def usage(self, tile):
        def run():
            info = self._tile(tile)
            p = self.ctl.profile(info["dir"]) if info else None
            if p is None:
                return {"ok": False, "err": "This tile is not in Multi-View"}
            if not self.ctl.bridge_seen(p, 75):
                return {"ok": False, "err": "This profile's bridge isn't connected (can't check usage)"}
            self.ctl.usage_check(p, "phone link")
            return {"ok": True, "msg": "Usage check sent… 5-15 s", "checked": info.get("checked") or 0}
        return self.ui(run)

    def voice_begin(self, tile):
        off = self._control_off()
        if off:
            return off
        def run():
            info = self._tile(tile)
            p = self.ctl.profile(info["dir"]) if info else None
            if p is None:
                return {"ok": False, "err": "This tile is not in Multi-View"}
            url, title, send_url = self.ctl.getnote.active_chat(p)
            if not send_url:
                why = "This profile's bridge isn't connected" if not self.ctl.bridge_seen(p, 75) else "No Hark chat open in this tile"
                return {"ok": False, "err": why}
            vid = secrets.token_hex(8)
            now = time.time()
            for k in [k for k, j in self.jobs.items() if now - j["t0"] > 3600]:
                self.jobs.pop(k, None)
            self.jobs[vid] = {"vid": vid, "tag": p.tag, "dir": p.directory, "name": p.name, "url": send_url, "title": title or "",
                              "t0": now, "state": "recording", "msg": "", "bytes": 0, "kind": "", "data": None, "tries": 0,
                              "queued": 0, "picked": 0, "dispatch": ""}
            log(f"phone link: voice {vid} recording for {p.tag} in {send_url.replace('https://hark.com', '')}")
            return {"ok": True, "vid": vid, "name": p.name, "title": title or ""}
        return self.ui(run)

    def voice_upload(self, vid, data, kind):
        off = self._control_off()
        if off:
            return off
        def run():
            j = self.jobs.get(vid)
            if j is None:
                return {"ok": False, "state": "error", "err": "Recording not found (Manager restarted?). Record again."}
            if j["state"] in ("queued", "delivering", "sent", "attached"):
                return self._status(j)                # pressed twice / retried upload: never a second send
            p = self.ctl.profile(j["dir"])
            if p is None:
                j.update(state="error", msg="Profile no longer exists")
                return self._status(j)
            j.update(data=data, kind=kind, bytes=len(data), tries=j["tries"] + 1, state="queued", msg="", queued=time.time(), picked=0)
            j["dispatch"] = f"ph{vid}-{j['tries']}"
            key = self.ctl.bridge_key(p)
            self.ctl.bridge.drop_command(key, lambda c: c.get("type") == "phone_voice" and c.get("vid") == vid)
            self.ctl.bridge.queue_command(key, {
                "type": "phone_voice", "vid": vid, "dispatch_id": j["dispatch"], "url": j["url"], "title": j["title"],
                "tag": p.tag, "mime": phone_link.AUDIO_MIME[kind], "b64": base64.b64encode(data).decode(),
                "expires_ms": int((time.time() + PICK_WAIT + 30) * 1000)})
            log(f"phone link: voice {vid} uploaded ({len(data) / 1048576:.2f} MB {kind}), queued for {p.tag} (try {j['tries']})")
            return self._status(j)
        return self.ui(run)

    # ---------- v1.0.34 phone message: text + attachments (+ the voice note) as ONE Hark message ----------
    def msg_begin(self, tile):
        """Start a phone message for the tile's profile + its active Hark chat (fixed now, like a voice note)."""
        r = self.voice_begin(tile)
        if not r.get("ok"):
            return r
        j = self.jobs[r["vid"]]
        j.update(is_msg=True, state="collecting", files=[], voice=None, text="")
        return {"ok": True, "mid": r["vid"], "name": r["name"], "title": r["title"]}

    def msg_file(self, mid, name, mime, data, voice=False):
        """One attachment (or the voice recording) of a phone message, kept until Send. Size limits: per file (server)
        and per message (here); {ok:false, err, code} names the file that did not fit."""
        off = self._control_off()
        if off:
            return dict(off, code=403)
        def run():
            j = self.jobs.get(mid)
            if j is None or not j.get("is_msg"):
                return {"ok": False, "err": "Message not found (Manager restarted?). Press Send again.", "code": 404}
            if j["state"] != "collecting":
                return {"ok": False, "err": "This message was already sent", "code": 409}
            nm = os.path.basename(str(name).replace("\\", "/")).strip()
            nm = "".join(ch for ch in nm if ch >= " " and ch not in '<>:"|?*')[:120] or "file"
            total = sum(len(f["data"]) for f in j["files"]) + (len(j["voice"]["data"]) if j["voice"] else 0) + len(data)
            if total > phone_link.MSG_MAX_TOTAL:
                return {"ok": False, "err": f"{nm}: too big for one message ({phone_link.MSG_MAX_TOTAL // 1048576} MB max for all files together)", "code": 413}
            if voice:
                kind = phone_link.audio_kind(data)
                if not kind:
                    return {"ok": False, "err": "The voice note is not a recognised audio file", "code": 415}
                j["voice"] = {"mime": phone_link.AUDIO_MIME[kind], "data": data}
            else:
                if len(j["files"]) >= phone_link.MSG_MAX_FILES:
                    return {"ok": False, "err": f"{nm}: at most {phone_link.MSG_MAX_FILES} files per message", "code": 413}
                mt = str(mime or "").split(";")[0].strip().lower()
                if not mt or "/" not in mt or len(mt) > 100:
                    mt = "application/octet-stream"
                j["files"].append({"name": nm, "mime": mt, "data": data})
            j["bytes"] = total
            return {"ok": True, "n": len(j["files"]), "voice": bool(j["voice"]), "bytes": total, "name": nm}
        return self.ui(run)

    def msg_send(self, mid, text):
        """Hand the whole message (text + files + voice) ONCE to the profile's bridge: its page attaches every file
        through Hark's own attach input, waits until each upload is finished, then presses Send (nothing is sent when
        an upload fails). Pressed twice: the state answers, never a second hand-over."""
        off = self._control_off()
        if off:
            return off
        def run():
            j = self.jobs.get(mid)
            if j is None or not j.get("is_msg"):
                return {"ok": False, "state": "error", "err": "Message not found (Manager restarted?). Press Send again."}
            if j["state"] in ("queued", "delivering", "sent", "attached"):
                return self._status(j)
            if j["state"] != "collecting":
                return self._status(j)
            if not j["files"] and not j["voice"] and not str(text).strip():
                return {"ok": False, "state": "error", "err": "Nothing to send"}
            p = self.ctl.profile(j["dir"])
            if p is None:
                j.update(state="error", msg="Profile no longer exists")
                return self._status(j)
            j.update(state="queued", text=text, tries=j["tries"] + 1, msg="", queued=time.time(), picked=0)
            j["dispatch"] = f"pm{mid}-{j['tries']}"
            key = self.ctl.bridge_key(p)
            self.ctl.bridge.drop_command(key, lambda c: c.get("type") == "phone_msg" and c.get("vid") == mid)
            self.ctl.bridge.queue_command(key, {
                "type": "phone_msg", "vid": mid, "dispatch_id": j["dispatch"], "url": j["url"], "title": j["title"], "tag": p.tag,
                "text": text, "files": [{"name": f["name"], "mime": f["mime"], "b64": base64.b64encode(f["data"]).decode()} for f in j["files"]],
                "voice": ({"mime": j["voice"]["mime"], "b64": base64.b64encode(j["voice"]["data"]).decode()} if j["voice"] else None),
                "expires_ms": int((time.time() + PICK_WAIT + 30) * 1000)})
            log(f"phone link: message {mid} for {p.tag}: {len(text)} chars, {len(j['files'])} file(s), "
                f"{'voice, ' if j['voice'] else ''}{j['bytes'] / 1048576:.2f} MB, queued (try {j['tries']})")
            j["files"] = [{"name": f["name"], "mime": f["mime"], "data": b""} for f in j["files"]]   # handed over: memory freed
            j["voice"] = {"mime": j["voice"]["mime"], "data": b""} if j["voice"] else None
            return self._status(j)
        return self.ui(run)

    def voice_status(self, vid):
        j = self.jobs.get(vid)
        if j is None:
            return {"ok": False, "state": "error", "err": "Recording not found"}
        return self._status(j)

    def _status(self, j):
        msgs = {"recording": "Recording…", "collecting": "Uploading…", "queued": "Uploading… sending to the profile on the PC",
                "delivering": "Sending to Hark…", "sent": "Sent ✓",
                "attached": "Added to Hark's message box (it already had text or a file). Press Send in Hark on the PC"}
        ok = j["state"] != "error"
        return {"ok": ok, "state": j["state"], "msg": j["msg"] or msgs.get(j["state"], ""), "err": "" if ok else j["msg"],
                "name": j["name"], "title": j["title"], "bytes": j["bytes"]}

    # ---------- voice delivery (UI thread) ----------
    def _voice_tick(self):
        now = time.time()
        for j in list(self.jobs.values()):
            if j["state"] == "queued":
                if self.ctl.bridge.picked.get(j["dispatch"]):
                    j.update(state="delivering", picked=now)
                elif now - j["queued"] > PICK_WAIT:
                    p = self.ctl.profile(j["dir"])
                    if p is not None:
                        self.ctl.bridge.drop_command(self.ctl.bridge_key(p), lambda c: c.get("dispatch_id") == j["dispatch"])
                    j.update(state="error", msg=f"This profile's bridge on the PC didn't answer in {int(PICK_WAIT)} s. Not sent. Press Send again.")
                    log(f"phone link: voice {j['vid']} not picked up by {j['tag']} in {PICK_WAIT:.0f} s")
            elif j["state"] == "delivering" and now - j["picked"] > DELIVER_WAIT:
                j.update(state="error", msg="Hark didn't confirm. Check the chat; pressing Send again never sends it twice (the chat is checked first).")
                log(f"phone link: voice {j['vid']} not confirmed in {DELIVER_WAIT:.0f} s")

    def on_voice_result(self, tag, r):
        """The profile's bridge reported what its page did with a phone voice note (core._on_voice)."""
        vid = str(r.get("phone_vid") or "")
        j = self.jobs.get(vid)
        if j is None or j["tag"] != tag:
            log(f"phone link: voice result for unknown note {vid or '-'} from {tag}")
            return
        if r.get("ok") and r.get("attached"):
            j.update(state="attached", msg=("Added to Hark's message box (it already had text or a file). Press Send in Hark on the PC"
                                           + (f". Note: {r.get('warn')}" if r.get("warn") else "")))
        elif r.get("ok"):
            j.update(state="sent", msg="Sent ✓" + (" (already in the chat)" if r.get("already") else ""), data=None)
        else:
            j.update(state="error", msg="Not sent: " + str(r.get("err") or "unknown error")[:220])
        log(f"phone link: voice {vid} {j['state']}: {j['msg'][:160]}")


def _version():
    try:
        from .version import APP_VERSION
        return APP_VERSION
    except Exception:
        return ""
