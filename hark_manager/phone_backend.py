"""Phone Link (v1.0.26), the Qt side: runs the phone server + cloudflared tunnel while Settings > Phone Link is ON and
answers the phone from the Manager's own Live Multi-View.

  tiles      the open Multi-View tiles (profile name + usage-left pill, Closed tab colour rule), read on the UI thread
             every 0.7 s into a snapshot the HTTP threads read
  frame      a JPEG of the tile's docked Cent window (PrintWindow, ~900 px wide, q 70), only for tiles a phone asked for
             in the last few seconds, at most one per second per tile, on its own thread; a minimized / hidden tile
             answers "Tile hidden" instead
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

from . import config, phone_link
from .config import log

FRAME_EVERY = 1.0       # s between two captures of one tile
WANT_FOR = 5.0          # s a frame request keeps a tile's capture running
PICK_WAIT = 60.0        # s for the profile's bridge to take the voice note
DELIVER_WAIT = 420.0    # s for the bridge's page to confirm the send (long upload + Hark's 90 s confirm)
URL_WAIT = 45.0         # s for cloudflared to name the trycloudflare URL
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

    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.mv_getter = lambda: None
        self.store = phone_link.PhoneStore(os.path.join(config.APPDATA, "phone_link.json"))
        self.server = None
        self.tunnel = None
        self.state = "off"             # off | downloading | starting | connecting | live | error
        self.url = ""
        self.error = ""
        self.dl = (0, 0)
        self.restarts = []             # times of automatic tunnel restarts (at most 3 in 10 minutes)
        self.lock = threading.Lock()
        self.snap = {"tiles": [], "mv_open": False, "t": 0}
        self.wanted = {}               # tile -> last time a phone asked for its frame
        self.frames = {}               # tile -> {"t", "jpeg", "why"}
        self.frame_ev = threading.Event()
        self.cap_run = False
        self.jobs = {}                 # vid -> voice note job
        self._ui.connect(self._on_ui, Qt.QueuedConnection)
        self._url.connect(self._on_url, Qt.QueuedConnection)
        self._exit.connect(self._on_exit, Qt.QueuedConnection)
        self._dl_done.connect(self._on_dl, Qt.QueuedConnection)
        self.t_snap = QTimer(self, interval=700, timeout=self._snapshot)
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

    def _set(self, state, error=""):
        self.state, self.error = state, error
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
            return self._set("error", f"Phone server start nahi hua: {e}")
        self.t_snap.start()
        self.t_voice.start()
        self._snapshot()
        self.cap_run = True
        threading.Thread(target=self._cap_loop, daemon=True, name="phone-link-capture").start()
        exe = phone_link.find_cloudflared(config.TOOL_DIR, config.LOCALDATA)
        if exe:
            self._start_tunnel(exe)
        else:
            self._download()

    def _download(self):
        self.dl = (0, 0)
        self._set("downloading")
        log("phone link: cloudflared.exe not found, downloading the official release")

        def prog(done, total):
            self.dl = (done, total)
            self.progress.emit(int(done), int(total))

        def run():
            try:
                exe = phone_link.download_cloudflared(config.TOOL_DIR, config.LOCALDATA, prog, log,
                                                      cancelled=lambda: self.server is None)
                self._dl_done.emit(exe, "")
            except Exception as e:
                log(f"phone link: cloudflared download failed: {e!r}")
                self._dl_done.emit("", str(e))
        threading.Thread(target=run, daemon=True, name="phone-link-download").start()

    def _on_dl(self, exe, err):
        if self.server is None:
            return
        if exe:
            self._start_tunnel(exe)
        else:
            self._set("error", f"cloudflared download nahi hua: {err[:160]}. Internet check karke Phone Link OFF/ON karein.")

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
            return self._set("error", f"cloudflared start nahi hua: {e}")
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
        self._set("live")

    def _url_timeout(self):
        t = self.tunnel
        if t is None or self.url:
            return
        if not t.protocol:
            log("phone link: no tunnel URL in time, retrying with protocol http2")
            return self._start_tunnel(t.exe, "http2")
        t.stop()
        self.tunnel = None
        self._set("error", "Cloudflare tunnel ka link nahi mila (internet / firewall?). Phone Link OFF/ON karein.")

    def _on_exit(self, tunnel, code, lines):
        if tunnel is not self.tunnel or self.server is None:
            return
        now = time.time()
        self.restarts = [x for x in self.restarts if now - x < 600] + [now]
        if len(self.restarts) > 3:
            self.tunnel = None
            self.url = ""
            last = " | ".join(str(x) for x in (lines or [])[-2:])[:200]
            return self._set("error", f"cloudflared baar baar band ho raha hai (code {code}). {last}")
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
        self.url = ""
        with self.lock:
            self.frames.clear()
            self.wanted.clear()
        for j in self.jobs.values():
            if j["state"] in ("recording", "queued", "delivering"):
                j.update(state="error", msg="Phone Link band ho gaya")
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
            raise TimeoutError("Manager abhi masroof hai")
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
        mv = self._mv()
        tiles = []
        mv_open = bool(mv is not None and mv.isVisible())
        mv_min = bool(mv_open and mv.isMinimized())
        if mv_open:
            for pane in list(mv.panes):
                p = self.ctl.profile(pane.dir)
                if p is None:
                    continue
                d, m = self.ctl.usage.left(p.tag)
                hw = int(pane.hwnd or 0)
                why = ""
                if not hw:
                    why = "Tile abhi dock nahi hui"
                elif mv_min:
                    why = "PC par Multi-View minimize hai"
                elif not pane.isVisible() or not pane.host.isVisible():
                    why = "Tile chhupi hai (dusri tile expand hai)"
                else:
                    try:
                        import win32gui
                        if not win32gui.IsWindow(hw):
                            why = "Window band ho gayi"
                        elif not win32gui.IsWindowVisible(hw) or win32gui.IsIconic(hw):
                            why = "Tile hidden (window minimize hai)"
                    except Exception:
                        pass
                rec = self.ctl.usage.get(p.tag)
                tiles.append({"id": p.tag, "dir": p.directory, "name": p.name, "hwnd": hw, "hidden": why,
                              "usage": phone_link.usage_pill(d, m), "checked": rec.get("checked") or 0,
                              "bridge": bool(self.ctl.bridge_seen(p, 75))})
        with self.lock:
            self.snap = {"tiles": tiles, "mv_open": mv_open, "t": time.time()}

    def _tile(self, tile):
        with self.lock:
            return next((dict(t) for t in self.snap["tiles"] if t["id"] == tile), None)

    # ---------- capture thread ----------
    def _cap_loop(self):
        while self.cap_run:
            now = time.time()
            with self.lock:
                want = [t for t, ts in self.wanted.items() if now - ts < WANT_FOR]
                tiles = {t["id"]: t for t in self.snap["tiles"]}
            for tid in want:
                info = tiles.get(tid)
                if not info:
                    continue
                last = self.frames.get(tid)
                if last and now - last["t"] < FRAME_EVERY:
                    continue
                jpg, why = None, info["hidden"]
                if not why:
                    try:
                        jpg = grab_hwnd(info["hwnd"])
                    except Exception as e:
                        log(f"phone link: capture {tid} failed: {e!r}")
                    if jpg is None:
                        why = "Tile hidden (PC par window nazar nahi aa rahi)"
                with self.lock:
                    self.frames[tid] = {"t": time.time(), "jpeg": jpg, "why": why}
                self.frame_ev.set()
            self.frame_ev.clear()
            self.frame_ev.wait(0.15)

    # ---------- backend for PhoneServer (HTTP threads) ----------
    def tiles(self):
        with self.lock:
            s = self.snap
            return {"ok": True, "mv_open": s["mv_open"], "version": _version(),
                    "tiles": [{k: t[k] for k in ("id", "name", "usage", "hidden", "checked", "bridge")} for t in s["tiles"]]}

    def frame(self, tile):
        info = self._tile(tile)
        if info is None:
            return {"why": "Yeh tile ab Multi-View mein nahi"}
        with self.lock:
            self.wanted[tile] = time.time()
        self.frame_ev.set()
        t_end = time.time() + 3.0
        while time.time() < t_end:
            with self.lock:
                f = self.frames.get(tile)
            if f and time.time() - f["t"] < 4.0:
                return {"jpeg": f["jpeg"], "at": f["t"], "why": f["why"]} if f["jpeg"] else {"why": f["why"]}
            time.sleep(0.05)
        return {"why": info["hidden"] or "Tile ki tasveer abhi nahi aayi"}

    def focus(self, tile):
        def run():
            mv, info = self._mv(), self._tile(tile)
            if mv is None or info is None:
                return {"ok": False, "err": "Yeh tile Multi-View mein nahi"}
            ok = mv.focus_tile(info["dir"])
            log(f"phone link: Focus {tile} -> {ok}")
            return {"ok": bool(ok), "msg": "PC par tile focus ho gayi" if ok else "", "err": "" if ok else "Tile nahi mili"}
        return self.ui(run)

    def usage(self, tile):
        def run():
            info = self._tile(tile)
            p = self.ctl.profile(info["dir"]) if info else None
            if p is None:
                return {"ok": False, "err": "Yeh tile Multi-View mein nahi"}
            if not self.ctl.bridge_seen(p, 75):
                return {"ok": False, "err": "Is profile ka bridge connect nahi (Usage check nahi ho sakta)"}
            self.ctl.usage_check(p, "phone link")
            return {"ok": True, "msg": "Usage check bheja… 5-15 s", "checked": info.get("checked") or 0}
        return self.ui(run)

    def voice_begin(self, tile):
        def run():
            info = self._tile(tile)
            p = self.ctl.profile(info["dir"]) if info else None
            if p is None:
                return {"ok": False, "err": "Yeh tile Multi-View mein nahi"}
            url, title, send_url = self.ctl.getnote.active_chat(p)
            if not send_url:
                why = "Is profile ka bridge connect nahi" if not self.ctl.bridge_seen(p, 75) else "Is tile mein Hark chat khuli nahi"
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
        def run():
            j = self.jobs.get(vid)
            if j is None:
                return {"ok": False, "state": "error", "err": "Recording ka record nahi mila (Manager restart?). Dobara record karein."}
            if j["state"] in ("queued", "delivering", "sent", "attached"):
                return self._status(j)                # pressed twice / retried upload: never a second send
            p = self.ctl.profile(j["dir"])
            if p is None:
                j.update(state="error", msg="Profile ab maujood nahi")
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

    def voice_status(self, vid):
        j = self.jobs.get(vid)
        if j is None:
            return {"ok": False, "state": "error", "err": "Recording ka record nahi mila"}
        return self._status(j)

    def _status(self, j):
        msgs = {"recording": "Recording…", "queued": "Uploading… PC par profile ko bheja ja raha hai",
                "delivering": "Hark mein bheja ja raha hai…", "sent": "Bheja gaya ✓",
                "attached": "Hark ke box mein lag gaya (wahan pehle se text/file thi) — PC par Hark ka Send dabayein"}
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
                    j.update(state="error", msg=f"PC par is profile ka bridge {int(PICK_WAIT)} s mein jawab nahi diya. Nahi gaya — Send dobara dabayein.")
                    log(f"phone link: voice {j['vid']} not picked up by {j['tag']} in {PICK_WAIT:.0f} s")
            elif j["state"] == "delivering" and now - j["picked"] > DELIVER_WAIT:
                j.update(state="error", msg="Hark se confirm nahi hua. Chat dekh lein; Send dobara dabane se dubara nahi jata (pehle chat check hoti hai).")
                log(f"phone link: voice {j['vid']} not confirmed in {DELIVER_WAIT:.0f} s")

    def on_voice_result(self, tag, r):
        """The profile's bridge reported what its page did with a phone voice note (core._on_voice)."""
        vid = str(r.get("phone_vid") or "")
        j = self.jobs.get(vid)
        if j is None or j["tag"] != tag:
            log(f"phone link: voice result for unknown note {vid or '-'} from {tag}")
            return
        if r.get("ok") and r.get("attached"):
            j.update(state="attached", msg=("Hark ke box mein lag gaya (wahan pehle se text/file thi) — PC par Hark ka Send dabayein"
                                           + (f". Dhyan: {r.get('warn')}" if r.get("warn") else "")))
        elif r.get("ok"):
            j.update(state="sent", msg="Bheja gaya ✓" + (" (pehle hi chat mein tha)" if r.get("already") else ""), data=None)
        else:
            j.update(state="error", msg="Nahi gaya: " + str(r.get("err") or "unknown error")[:220])
        log(f"phone link: voice {vid} {j['state']}: {j['msg'][:160]}")


def _version():
    try:
        from .version import APP_VERSION
        return APP_VERSION
    except Exception:
        return ""
