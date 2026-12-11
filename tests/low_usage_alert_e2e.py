"""Real Windows E2E for v1.0.18 Low Usage Alert popup + Multi-View tile highlight + Closed table (checks a-j).
Isolated APPDATA / LOCALAPPDATA, bridge port 47987, Multi-View QSettings in an .ini (never the registry), NEW empty Cent
profiles (no Hark account: nothing can reach Hark). Usage readings are INJECTED through the controller's real bridge
report handler; Running is simulated (Controller.is_working patched for the test profiles); horn muted (hook + log).
Screens are captured with win.grab() (Qt-only views) and the screen pixels of the Multi-View window (ImageGrab: the
docked Cent windows and the overlay are native windows a Qt grab cannot see). The user's clipboard text is put back.
usage: python low_usage_alert_e2e.py <code_root> <out_dir>"""
import ctypes, datetime, hashlib, json, os, shutil, subprocess, sys, time
sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT = sys.argv[1], sys.argv[2]
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
L1, L2, L3, L4, C1, C2 = "lua181", "lua182", "lua183", "lua184", "lua185", "lua186"
NAMES = {L1: "ref 2", L2: "ref 3", L3: "cent 8", L4: "work", C1: "closed long", C2: "closed short"}
PROF = os.path.join(OUT, "profiles")
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
FR = os.path.join(OUT, "frames")
os.environ["APPDATA"] = os.path.join(OUT, "Roaming"); os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
os.environ["HBM_MUTE_SOUND"] = "1"
sys.path.insert(0, ROOT)
PORT = 47987
import psutil
import win32gui, win32process
from PIL import ImageGrab, Image


def kill_cents():
    for x in psutil.process_iter(["name", "cmdline"]):
        try:
            if (x.info["name"] or "").lower() == "chrome.exe" and PROF.lower() in " ".join(x.info["cmdline"] or []).lower():
                x.kill()
        except Exception:
            pass


def udd_of_pid(pid):
    try:
        cl = psutil.Process(pid).cmdline()
        u = next((a.split("=", 1)[1].strip('"') for a in cl if a.startswith("--user-data-dir=")), "")
        return os.path.normcase(os.path.abspath(u)) if u else ""
    except Exception:
        return ""


def procs_for(d):
    d = os.path.normcase(os.path.abspath(d))
    out = []
    for x in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            cl = x.info["cmdline"] or []
            if (x.info["name"] or "").lower() == "chrome.exe" and not any(a.startswith("--type=") for a in cl) and \
                    any(a.startswith("--user-data-dir=") and os.path.normcase(os.path.abspath(a.split("=", 1)[1].strip('"'))) == d for a in cl):
                out.append(x.info["pid"])
        except Exception:
            pass
    return out


kill_cents(); time.sleep(1)
from hark_manager import config
config.BRIDGE_PORT = PORT
_mem = {}
config.get_secret = lambda n: _mem.get(n); config.set_secret = lambda n, v: _mem.__setitem__(n, v)
_o = config.stamped
config.stamped = lambda fn, data: _o(fn, data).replace(b"47823", str(PORT).encode()) if fn in ("sw.js", "manifest.json") else _o(fn, data)
config.browser_profiles_dir = lambda: (os.makedirs(PROF, exist_ok=True), PROF)[1]
from hark_manager import bridge as bm
bm.BRIDGE_PORT = PORT
LOGF = os.path.join(OUT, "checks.jsonl")
res = []
def check(n, ok, ev="", status=None):
    st = status or ("PASS" if ok else "FAIL")
    res.append((n, st))
    print(f"{st} {n} :: {str(ev)[:700]}", flush=True)
    with open(LOGF, "a", encoding="utf-8") as f:
        f.write(json.dumps({"status": st, "check": n, "ev": str(ev)[:3000]}, ensure_ascii=False) + "\n")


recs = []
for t in (L1, L2, L3, L4, C1, C2):
    os.makedirs(os.path.join(PROF, t), exist_ok=True)
    recs.append({"id": t, "name": NAMES[t], "exe": CENT, "data_dir": os.path.join(PROF, t), "created": time.time(), "tagged": True})
os.makedirs(config.APPDATA, exist_ok=True); os.makedirs(config.LOCALDATA, exist_ok=True)
st = dict(config.DEFAULTS)
st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, keep_docked=True,
          usage_monitor=False, restore_last_view=False, view_mode="list", managed_profiles=recs)
json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt, QPoint, QRect, QSettings
app = QApplication(sys.argv); app.setApplicationName(config.APP_TITLE); app.setQuitOnLastWindowClosed(False)
from hark_manager.ui import multiview
QS_INI = os.path.join(OUT, "multiview_qsettings.ini")
multiview.QSettings = lambda *a, **k: QSettings(QS_INI, QSettings.IniFormat)
_q = QSettings(QS_INI, QSettings.IniFormat)
_q.setValue("multiview/layout", "2 Rows (Horizontal)")      # 1 column, 2 rows visible: the 3rd tile is off-screen
_q.sync()
from hark_manager.ui import style
from hark_manager import core, chrome, low_usage, clipboard
from hark_manager.low_usage_prompt import PROMPT
RUN = set()
_iw = core.Controller.is_working
core.Controller.is_working = lambda self, p: (p.tag in RUN) if p.tag in NAMES else _iw(self, p)
ctl = core.Controller(); style.apply_theme("light")
from hark_manager.ui.main_window import MainWindow
win = MainWindow(ctl); win.resize(1500, 950); win.show()
prof = {p.tag: p for p in ctl.profiles}
alerts = []
ctl.low_usage_alert.connect(lambda d, info: alerts.append((d, dict(info))))
FIX = os.path.join(ROOT, "tests", "fixtures", "low_usage_prompt.txt")
FIX_SHA = hashlib.sha256(open(FIX, "rb").read()).hexdigest()
user32 = ctypes.windll.user32


def pump(s):
    t = time.time() + s
    while time.time() < t:
        app.processEvents(); time.sleep(0.02)


def wait(cond, s, step=0.2):
    t = time.time() + s
    while time.time() < t:
        app.processEvents()
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(step)
    return False


def grab_widget(w, name):
    pump(0.4)
    pm = w.grab()
    path = os.path.join(OUT, name)
    pm.save(path)
    im = Image.open(path).convert("RGBA")
    bg = Image.new("RGBA", im.size, (246, 247, 248, 255))
    bg.alpha_composite(im)
    bg.convert("RGB").save(path)
    return path


def screen_rect_of(w):
    return win32gui.GetWindowRect(int(w.winId()))


def shot_screen(name, rect=None, w=None):
    pump(0.3)
    l, t, r, b = rect or screen_rect_of(w or win)
    im = ImageGrab.grab(bbox=(max(l, 0), max(t, 0), r, b), all_screens=True)
    path = os.path.join(OUT, name)
    im.convert("RGB").save(path, quality=88)
    return path


def fg_root():
    h = user32.GetForegroundWindow()
    return user32.GetAncestor(h, 2), h


def reset_str(ts):
    lt = datetime.datetime.fromtimestamp(ts).astimezone()
    off = lt.utcoffset().total_seconds() / 60
    sign = "+" if off >= 0 else "-"
    off = abs(int(off))
    return lt.strftime("%a %Y-%m-%d ") + f"{int(lt.strftime('%I'))}:{lt.strftime('%M %p')} PKT (UTC{sign}{off // 60:02d}:{off % 60:02d})"


D_RESET, M_RESET = time.time() + 7 * 3600, time.time() + 19 * 86400


def inject(tag, d_left, m_left=81, reset=None, mreset=None):
    ctl.usage_asked[tag] = time.time()
    rep = {"tag": tag, "_auth": True, "email": "", "usage_result": {
        "id": f"us{int(time.time() * 1000)}", "via": "e2e", "status": 200, "at": time.time() * 1000,
        "usage": {"dailyUsed": 100 - d_left, "dailyLimit": 100, "poolUsed": 100 - m_left, "poolLimit": 100,
                  "dailyResetsAt": reset if reset is not None else reset_str(D_RESET),
                  "poolResetsAt": mreset if mreset is not None else reset_str(M_RESET), "plan": "free", "unlimited": False}}}
    ctl.handle_report(rep)
    pump(0.6)


# ---- SendInput helpers ----
class KI(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort), ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_size_t)]
class MI(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_size_t)]
class _U(ctypes.Union):
    _fields_ = [("ki", KI), ("mi", MI), ("pad", ctypes.c_byte * 32)]
class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("u", _U)]


def send(inputs):
    arr = (INPUT * len(inputs))(*inputs)
    return user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))


def key(vk, up=False):
    i = INPUT(); i.type = 1; i.u.ki = KI(vk, 0, 2 if up else 0, 0, 0); return i


def uni(ch, up=False):
    i = INPUT(); i.type = 1; i.u.ki = KI(0, ord(ch), 0x4 | (2 if up else 0), 0, 0); return i


def click_at(x, y):
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.05)
    a = INPUT(); a.type = 0; a.u.mi = MI(0, 0, 0, 0x2, 0, 0)
    b = INPUT(); b.type = 0; b.u.mi = MI(0, 0, 0, 0x4, 0, 0)
    return send([a, b])


def type_text(s):
    for ch in s:
        send([uni(ch), uni(ch, True)])
        time.sleep(0.012)


def ctrl(vk):
    send([key(0x11), key(vk), key(vk, True), key(0x11, True)])


def gdigrab(name, seconds, fps=12, w=None):
    """ffmpeg gdigrab of the Multi-View window's screen area in its own process (the Qt loop keeps running): H.264 MP4."""
    l, t, r, b = screen_rect_of(w or win.mv)
    vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)          # virtual screen (a maximized window overhangs it)
    vw, vh = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    l, t, r, b = max(l, vx), max(t, vy), min(r, vx + vw), min(b, vy + vh)
    W, H = (r - l) // 2 * 2, (b - t) // 2 * 2
    mp4 = os.path.join(OUT, name + ".mp4")
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "gdigrab", "-framerate", str(fps), "-offset_x", str(l), "-offset_y", str(t),
                          "-video_size", f"{W}x{H}", "-draw_mouse", "1", "-t", str(seconds), "-i", "desktop", "-vf", "scale=1280:-2",
                          "-c:v", "libx264", "-preset", "veryfast", "-crf", "27", "-pix_fmt", "yuv420p", mp4],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return p, mp4, time.time()


def finish_video(p, mp4, name, frame_at):
    try:
        _, err = p.communicate(timeout=60)
    except Exception as e:
        err = str(e)
    gif = os.path.join(OUT, name + ".gif")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp4, "-vf",
                    "fps=8,scale=640:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96[p];[b][p]paletteuse", gif], capture_output=True)
    jpg = os.path.join(OUT, name + "_frame.jpg")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{max(0, frame_at):.2f}", "-i", mp4, "-frames:v", "1", "-q:v", "3", jpg], capture_output=True)
    probe = subprocess.run(["ffmpeg", "-i", mp4], capture_output=True, text=True).stderr
    info = [x.strip() for x in probe.splitlines() if "Stream" in x or "Duration" in x]
    return (os.path.getsize(mp4) if os.path.exists(mp4) else 0), gif, jpg, (err or "")[-300:], info


def record(name, seconds, fps=11, during=None, rect_fn=None):
    """Screen frames of the Multi-View window (ImageGrab) at ~fps while the Qt loop keeps running."""
    d = os.path.join(FR, name)
    os.makedirs(d, exist_ok=True)
    n, t0 = 0, time.time()
    stamps = []
    fired = False
    while time.time() - t0 < seconds:
        tf = time.time()
        if during and not fired and tf - t0 >= during[0]:
            fired = True
            during[1]()
        l, t, r, b = rect_fn() if rect_fn else screen_rect_of(win.mv)
        im = ImageGrab.grab(bbox=(max(l, 0), max(t, 0), r, b), all_screens=True).convert("RGB")
        if im.width > 1280:
            im = im.resize((1280, int(im.height * 1280 / im.width)))
        im.save(os.path.join(d, f"f{n:04d}.jpg"), quality=80)
        stamps.append(round(tf - t0, 3))
        n += 1
        while time.time() - tf < 1.0 / fps:
            app.processEvents(); time.sleep(0.004)
    fps_real = n / max(0.01, (time.time() - t0))
    return d, n, round(fps_real, 1), stamps


def make_video(d, name, fps):
    mp4 = os.path.join(OUT, name + ".mp4")
    gif = os.path.join(OUT, name + ".gif")
    r1 = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps), "-i", os.path.join(d, "f%04d.jpg"),
                         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "26", "-vf", "scale=1280:-2", mp4], capture_output=True, text=True)
    r2 = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps), "-i", os.path.join(d, "f%04d.jpg"),
                         "-vf", "fps=8,scale=640:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96[p];[b][p]paletteuse", gif],
                        capture_output=True, text=True)
    return mp4, (os.path.getsize(mp4) if os.path.exists(mp4) else 0), gif, (r1.stderr + r2.stderr)[-400:]


pump(3)
SAVED_CLIP = clipboard.get_text()
S = win.settings
try:
    # ---------------- setup: Low Usage Sound ON, browsers ----------------
    win.go(2); pump(0.8)
    S.t_lowsound.setChecked(True); pump(0.4)
    check("setup: Low Usage Sound ON (Settings toggle, saved)", json.load(open(config.SETTINGS_PATH))["low_usage_sound"] is True)
    ctl.no_dock.add(prof[L2].directory)
    for t in (L1, L2, L3, L4):
        ctl.launch(prof[t])
    ok = wait(lambda: all(prof[t].directory in ctl.embedded for t in (L1, L3, L4)) and ctl.windows.get(prof[L2].directory), 120)
    pump(4)
    check("setup: L1/L3/L4 Cent docked in the Manager, L2 Cent on the desktop", ok and prof[L2].directory not in ctl.embedded,
          {"embedded": list(ctl.embedded), "L2": ctl.windows.get(prof[L2].directory)})
    win.go(0); pump(0.5)
    RUN.update({L1, L2, L4})
    # ---------------- (a) fake low reading on a running profile -> horn + popup ----------------
    h0 = len(low_usage.PLAYED)
    inject(L1, 14, 81)
    pop = win.low_popups.get(prof[L1].directory)
    check("(a) Running ref 2 at Daily 14%: horn once + Low Usage Alert popup for THAT profile",
          len(low_usage.PLAYED) == h0 + 1 and pop is not None and pop.isVisible() and pop.name.text() == "ref 2"
          and pop.title.text() == "Low Usage Alert" and len(alerts) == 1 and alerts[0][0] == prof[L1].directory,
          {"played": low_usage.PLAYED[h0:], "alerts": alerts, "popup": pop and pop.text()})
    grab_widget(pop, "a_popup.png")
    shot_screen("a_popup_screen.jpg", w=pop)
    # ---------------- (b) Usage tab ----------------
    pop.set_tab(0); pump(0.3)
    u = {k: v.text() for k, v in pop.u.items()}
    lt = time.localtime(D_RESET)
    want_d = time.strftime("%a %d %b, ", lt) + time.strftime("%I:%M %p", lt).lstrip("0")
    lt = time.localtime(M_RESET)
    want_m = time.strftime("%a %d %b, ", lt) + time.strftime("%I:%M %p", lt).lstrip("0")
    check("(b) Usage tab: name, Daily 14% / Monthly 81% left, both reset times (local), pills (Daily amber)",
          u["profile"] == "ref 2" and u["daily"].startswith("14% left") and u["monthly"].startswith("81% left")
          and u["daily_reset"] == want_d and u["monthly_reset"] == want_m and pop.p_daily.text() == "Daily 14% left"
          and pop.p_month.text() == "Monthly 81% left" and "#FFF1E0" in pop.p_daily.styleSheet() and "#FFF1E0" not in pop.p_month.styleSheet(),
          {"u": u, "want": (want_d, want_m)})
    grab_widget(pop, "b_usage_tab.png")
    # ---------------- (c) Prompt tab ----------------
    pop.set_tab(1); pump(0.3)
    sb = pop.preview.verticalScrollBar()
    check("(c) Prompt tab: read-only scrollable preview with the full text", pop.tab() == "Prompt" and pop.preview.isReadOnly()
          and pop.preview.toPlainText() == PROMPT and sb.maximum() > 0, {"scroll_max": sb.maximum()})
    sb.setValue(0); pump(0.2)
    grab_widget(pop, "c_prompt_tab.png")
    # ---------------- (d) Copy Prompt at scroll top -> clipboard SHA256 == fixture ----------------
    sb.setValue(0); pump(0.1)
    pop.copy_b.click(); pump(0.15)
    copied_label = pop.copy_b.text()
    grab_widget(pop, "d_copied.png")
    cf = os.path.join(OUT, "clip_getclipboard.txt")
    r = subprocess.run(["powershell", "-NoProfile", "-Command",
                        f"$t = Get-Clipboard -Raw; [IO.File]::WriteAllText('{cf}', $t, (New-Object System.Text.UTF8Encoding $false))"],
                       capture_output=True, text=True, timeout=30)
    gc_sha = hashlib.sha256(open(cf, "rb").read()).hexdigest() if os.path.exists(cf) else ""
    import win32clipboard
    win32clipboard.OpenClipboard()
    try:
        w32 = win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()
    w32_sha = hashlib.sha256(w32.encode("utf-8")).hexdigest()
    check("(d) Copy Prompt with the preview at the top: clipboard == fixture EXACTLY (Get-Clipboard -Raw + win32clipboard SHA256)",
          gc_sha == FIX_SHA and w32_sha == FIX_SHA and copied_label == "Copied" and pop.copied is True,
          {"fixture_sha256": FIX_SHA, "get_clipboard_raw_sha256": gc_sha, "win32clipboard_sha256": w32_sha, "label": copied_label,
           "ps_err": r.stderr[-200:]})
    if SAVED_CLIP is not None:
        clipboard.set_text(SAVED_CLIP)
    pop.set_tab(0)
    # ---------------- (e) Focus Profile on an UNDOCKED profile ----------------
    inject(L2, 12, 70)
    pop2 = win.low_popups.get(prof[L2].directory)
    check("(e0) second profile's alert = its own popup (the first is kept)", pop2 is not None and pop2 is not pop and pop2.isVisible()
          and pop.isVisible() and pop2.name.text() == "ref 3", list(win.low_popups))
    pop2.raise_(); pump(0.3)
    pop2.focus_b.click()
    l2dir = os.path.normcase(os.path.abspath(prof[L2].data_dir))
    ok = wait(lambda: udd_of_pid(win32process.GetWindowThreadProcessId(fg_root()[0])[1]) == l2dir, 10)
    fgw = fg_root()[0]
    pid = win32process.GetWindowThreadProcessId(fgw)[1]
    check("(e) Focus Profile (undocked ref 3): foreground window = ref 3's Cent (its PID runs that user-data-dir)",
          ok and pop2.focused is True, {"fg": fgw, "title": win32gui.GetWindowText(fgw), "pid": pid, "udd": udd_of_pid(pid), "want": l2dir})
    shot_screen("e_focus_undocked.jpg", rect=win32gui.GetWindowRect(fgw))
    # ---------------- (f) Focus on a docked VISIBLE tile -> Multi-View + highlight, 2 pulses, gone at 5 s ----------------
    pop.show(); pop.raise_(); pump(0.4)
    focus_t = {}
    def press_focus_l1():
        focus_t["t"] = time.time()
        pop.focus_b.click()
    press_focus_l1()
    ok = wait(lambda: win.mv is not None and win.mv.isVisible() and any(p.dir == prof[L1].directory and p.hwnd for p in win.mv.panes), 25, 0.05)
    mv = win.mv
    pump(1.5)                                   # let the grid settle, then record the highlight from its start
    wait(lambda: mv.highlight is not None and mv.highlight.starts >= 1 and not mv.highlight.isVisible(), 8, 0.05)
    popup_starts = mv.highlight.starts if mv.highlight else 0
    popup_removed = round(mv.highlight.stopped_at - mv.highlight.started_at, 2) if mv.highlight else None
    popup_peaks = list(mv.highlight.peaks) if mv.highlight else []
    proc, mp4, t_rec = gdigrab("highlight", 6.5, 12)
    pump(0.7)
    mv.focus_tile(prof[L1].directory)           # (the popup's Focus already showed it once; recorded from a fresh start)
    t_press = time.time()
    wait(lambda: mv.highlight.isVisible(), 3, 0.02)
    pump(5.4)
    hl = mv.highlight
    pane1 = mv.pane_for(prof[L1].directory)
    check("(f) popup Focus (docked ref 2): Multi-View opened + ONE highlight start, 2 pulses, removed by 5 s",
          ok and popup_starts == 1 and len(popup_peaks) == 2 and popup_removed is not None and 0 < popup_removed <= 5.0,
          {"starts": popup_starts, "peaks": popup_peaks, "removed_after_s": popup_removed})
    check("(f) docked visible tile: the highlight showed on ref 2's tile (no scroll)",
          ok and hl.pane is pane1 and mv.last_focus and mv.last_focus["dir"] == prof[L1].directory and mv.last_focus["scroll"][0] == mv.last_focus["scroll"][1],
          {"last_focus": str(mv.last_focus), "panes": [p.dir for p in mv.panes]})
    check("(f) 2 pulses, removed by 5 s", len(hl.peaks) == 2 and not hl.isVisible() and 0 < hl.stopped_at - hl.started_at <= 5.0,
          {"peaks_s": hl.peaks, "removed_after_s": round(hl.stopped_at - hl.started_at, 2), "starts": hl.starts})
    pk = (hl.peaks[0] if hl.peaks else 1.1) + (hl.started_at - t_rec)
    sz, gif, jpg, ferr, info = finish_video(proc, mp4, "highlight", pk)
    check("(f) recording highlight.mp4 (H.264, gdigrab 12 fps) + GIF", 0 < sz < 8 * 1024 * 1024 and os.path.exists(gif),
          {"mp4": mp4, "bytes": sz, "err": ferr, "probe": info})
    # ---------------- (g) Focus on a docked OFF-SCREEN tile ----------------
    pane4 = mv.pane_for(prof[L4].directory)
    vb = mv.scroll.verticalScrollBar()
    vb.setValue(0); pump(0.8)
    vp = mv.scroll.viewport()
    view_g = QRect(vp.mapToGlobal(QPoint(0, 0)), vp.size())
    tile_g = QRect(pane4.mapToGlobal(QPoint(0, 0)), pane4.size())
    offscreen = not view_g.intersects(tile_g) or not view_g.contains(tile_g)
    rect_before = QRect(pane4.mapTo(mv.canvas, QPoint(0, 0)), pane4.size())
    host_before = win32gui.GetWindowRect(pane4.hwnd) if pane4.hwnd else None
    inject(L4, 10, 60)
    pop4 = win.low_popups.get(prof[L4].directory)
    pump(0.3)
    n_starts = mv.highlight.starts
    proc, mp4, t_rec = gdigrab("offscreen", 6.8, 12)
    pump(0.6)
    pop4.focus_b.click()
    wait(lambda: mv.highlight.starts > n_starts and mv.highlight.isVisible(), 3, 0.02)
    pump(5.6)
    lf = mv.last_focus
    host_after = win32gui.GetWindowRect(pane4.hwnd) if pane4.hwnd else None
    rect_after = QRect(pane4.mapTo(mv.canvas, QPoint(0, 0)), pane4.size())
    hsz = lambda r: (r[2] - r[0], r[3] - r[1]) if r else None
    check("(g) off-screen tile (3 tiles, 2-row layout): grid scrolled, tile size unchanged (canvas rect + Cent window rect)",
          offscreen and lf["dir"] == prof[L4].directory and lf["scroll"][1] > lf["scroll"][0] and rect_before.size() == rect_after.size()
          and lf["before"].size() == lf["after"].size() and hsz(host_before) == hsz(host_after),
          {"offscreen_before": offscreen, "scroll": lf["scroll"], "tile_before": [rect_before.x(), rect_before.y(), rect_before.width(), rect_before.height()],
           "tile_after": [rect_after.x(), rect_after.y(), rect_after.width(), rect_after.height()],
           "cent_rect_before": host_before, "cent_rect_after": host_after})
    check("(g) highlight shown on the off-screen tile, ONE start per press, 2 pulses, gone by 5 s", mv.highlight.pane is pane4
          and mv.highlight.starts == n_starts + 1 and len(mv.highlight.peaks) == 2
          and not mv.highlight.isVisible() and 0 < mv.highlight.stopped_at - mv.highlight.started_at <= 5.0,
          {"peaks": mv.highlight.peaks, "starts": (n_starts, mv.highlight.starts), "removed_after": round(mv.highlight.stopped_at - mv.highlight.started_at, 2)})
    pk = (mv.highlight.peaks[0] if mv.highlight.peaks else 1.1) + (mv.highlight.started_at - t_rec)
    sz, gif, jpg, ferr, info = finish_video(proc, mp4, "offscreen", pk)
    check("(g) recording offscreen.mp4 + GIF", 0 < sz < 8 * 1024 * 1024 and os.path.exists(gif), {"bytes": sz, "err": ferr, "probe": info})
    # ---------------- (h) click + typing into the docked browser during the highlight ----------------
    vb.setValue(0); pump(0.8)
    mv.focus_tile(prof[L1].directory)
    wait(lambda: mv.highlight.isVisible(), 3, 0.05)
    pump(0.4)
    ex = mv.highlight.ex_style()
    l, t, r_, b = win32gui.GetWindowRect(pane1.hwnd)
    cx, cy = (l + r_) // 2, t + int((b - t) * 0.62)
    import ctypes.wintypes as wt
    user32.GetAncestor.restype = wt.HWND
    user32.WindowFromPoint.argtypes = [wt.POINT]
    user32.WindowFromPoint.restype = wt.HWND
    under = user32.WindowFromPoint(wt.POINT(cx, cy)) or 0
    hl_vis_click = mv.highlight.isVisible()
    click_at(cx, cy)
    pump(0.5)
    fg_after_click = fg_root()
    ctrl(0x4C)                                 # Ctrl+L: the address bar of THIS browser
    pump(0.4)
    type_text("data:text/html,<title>HBM18TYPED</title><h1>typed</h1>")
    send([key(0x0D), key(0x0D, True)])
    hl_vis_type = mv.highlight.isVisible()
    ok = wait(lambda: "HBM18TYPED" in win32gui.GetWindowText(pane1.hwnd), 6)
    title = win32gui.GetWindowText(pane1.hwnd)
    check("(h) during the highlight: a click lands in the docked Cent (overlay click-through) and typing reaches its address bar",
          hl_vis_click and ok and (ex & 0x20) and (ex & 0x80000) and (ex & 0x08000000)
          and user32.GetAncestor(under, 2) != int(mv.highlight.winId()),
          {"overlay_visible_at_click": hl_vis_click, "overlay_visible_while_typing": hl_vis_type, "ex_style": hex(ex),
           "window_under_cursor": under, "under_root": user32.GetAncestor(under, 2), "overlay_hwnd": int(mv.highlight.winId()),
           "fg_after_click": fg_after_click, "cent_hwnd": pane1.hwnd, "cent_title": title})
    shot_screen("h_typed_during_highlight.jpg", w=mv)
    # ---------------- (i) re-press restarts ----------------
    wait(lambda: not mv.highlight.isVisible(), 6)
    mv.focus_tile(prof[L1].directory)
    wait(lambda: mv.highlight.isVisible(), 3, 0.05)
    s1, st1 = mv.highlight.starts, mv.highlight.started_at
    pump(1.6)
    op_before = mv.highlight.op
    mv.focus_tile(prof[L1].directory)
    pump(0.12)
    s2, st2, op_after = mv.highlight.starts, mv.highlight.started_at, mv.highlight.op
    n_overlays = len([w for w in QApplication.topLevelWidgets() if isinstance(w, multiview.TileHighlight)])
    wait(lambda: not mv.highlight.isVisible(), 6, 0.05)
    check("(i) re-press restarts from the beginning (no stacking), gone <= 5 s after the 2nd press",
          s2 == s1 + 1 and st2 > st1 and op_after < 0.35 and n_overlays == 1 and len(mv.highlight.peaks) == 2
          and mv.highlight.stopped_at - st2 <= 5.0,
          {"starts": (s1, s2), "op_before_repress": round(op_before, 3), "op_after_repress": round(op_after, 3), "overlays": n_overlays,
           "peaks_after": mv.highlight.peaks, "removed_after_2nd": round(mv.highlight.stopped_at - st2, 2)})
    # ---------------- (j) Closed table ----------------
    LONG = ("Clipro \u00b7 Downloads videos in batches, generates AI captions automatically, uploads them to five channels, "
            "tracks every upload and retries failed ones overnight without asking anyone for help at all. It also keeps a "
            "daily log of views, likes and comments per video, writes a short weekly report for the owner, plans the next "
            "week's uploads from what worked best, and flags any video that breaks a platform rule before it goes live, "
            "so nothing has to be fixed by hand later on")
    ctl.notes.save_purpose(C1, "https://hark.com/chat/e2e1", "Clipro", LONG, "e2e1")
    ctl.notes.save_purpose(C2, "https://hark.com/chat/e2e2", "Chat", "Spanish History \u00b7 Monetize YouTube Channel", "e2e2")
    mv.close(); pump(1.5)
    win.show_normal(); win.showMaximized(); win.go(0); pump(0.8)
    page = win.profiles
    page.set_tab("closed"); pump(1.0)
    rows = {r.p.tag: r for r in page.items.values() if r.__class__.__name__ == "ClosedRow"}
    r1 = rows.get(C1)
    from PySide6.QtWidgets import QLabel
    av = [x for r in rows.values() for x in r.findChildren(QLabel) if x.pixmap() is not None and not x.pixmap().isNull() and x.width() == 38]
    head = page.findChild(QLabel, "closedHeadProfile")
    gx = lambda w: w.mapToGlobal(QPoint(0, 0)).x()
    check("(j) Closed table: no avatar / star, Profile header aligned with the names, long Last Project = 2 lines + '\u2026' (+ tooltip)",
          r1 is not None and not av and not any(hasattr(r, "pin") for r in rows.values()) and abs(gx(head) - gx(r1.name)) <= 1
          and r1.proj.shown().count("\n") == 1 and r1.proj.shown().endswith("\u2026") and LONG in r1.proj.toolTip(),
          {"shown": r1 and r1.proj.shown(), "head_x": gx(head), "name_x": r1 and gx(r1.name), "rows": list(rows)})
    grab_widget(win, "j_closed_table.png")
    page.set_selection(set()); pump(0.2)
    gp = r1.cb.mapToGlobal(r1.cb.rect().center())
    page.drag_press(gp, r1, Qt.NoModifier, True); page.drag_release(gp); pump(0.3)
    sel_ok = page.selected == {prof[C1].directory}
    grab_widget(win, "j_closed_selected.png")
    r1.action.click()
    ok = wait(lambda: bool(procs_for(prof[C1].data_dir)), 40)
    pump(2)
    check("(j) checkbox select + Play opens THAT profile (its own user-data-dir), nothing else",
          sel_ok and ok and not procs_for(prof[C2].data_dir),
          {"selected": list(page.selected), "c1_pids": procs_for(prof[C1].data_dir), "c2_pids": procs_for(prof[C2].data_dir)})
except Exception as e:
    import traceback
    check("harness error", False, traceback.format_exc())
finally:
    if SAVED_CLIP is not None:
        try:
            clipboard.set_text(SAVED_CLIP)
        except Exception:
            pass
    for p in list(win.low_popups.values()):
        p.close()
    try:
        if win.mv is not None:
            win.mv.close()
        win.dock.release_all()
    except Exception:
        pass
    kill_cents(); pump(1)
    print(f"\n{sum(1 for _, s in res if s == 'PASS')}/{len(res)} PASS", flush=True)
    json.dump(res, open(os.path.join(OUT, "results.json"), "w"), indent=1, ensure_ascii=False)
    win.quitting = True
    ctl.bridge.stop()
    os._exit(0 if res and all(s == "PASS" for _, s in res) else 1)
