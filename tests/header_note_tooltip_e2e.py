"""Real Windows visual check for v1.0.19 header note elide + hover tooltip, on COPIES of the two closed signed-in Cent
test profiles in D:\\hbm_ume\\fixed7 (uma001, umb001). Isolated APPDATA / LOCALAPPDATA, bridge port 47989, Multi-View
QSettings in an .ini via HBM_QSETTINGS_INI (never the registry). NO Hark message is sent: the long notes are written
straight into this copy's project_notes.json (ctl.notes.save_purpose); Get Note is never pressed; usage monitor, low
usage sound and Auto Handoff are OFF. The tooltip is opened by REALLY hovering the mouse over the note text (cursor
moved with SetCursorPos and put back afterwards) so Qt's own hover path runs; the screen pixels are captured because the
tooltip is its own top-level window and the docked Cent windows are native (a Qt grab cannot see them); the header is
also captured with win.grab().
usage: python header_note_tooltip_e2e.py <code_root> <out_dir>"""
import ctypes, json, os, shutil, sys, time
sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT = sys.argv[1], sys.argv[2]
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
SRC = {"uma001": r"D:\hbm_ume\fixed7\profiles\uma001", "umb001": r"D:\hbm_ume\fixed7\profiles\umb001"}
A, B = "uma001", "umb001"
NAMES = {A: "ref A", B: "ref B"}
NOTES = {
    A: "Creator Manager · Building Creator Manager desktop app that schedules uploads, writes SEO titles, tracks "
       "analytics and answers comments across six faceless YouTube channels every single day, with <b>no</b> manual work & full logs.",
    B: "Silk Road · Write a long historical essay about Silk Road caravans, oasis cities, silk, spices and paper, and the "
       "exchange of ideas between Han China, Parthia and Rome, with cited sources and a timeline.",
}
PROF = os.path.join(OUT, "profiles")
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming"); os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
os.environ["HBM_QSETTINGS_INI"] = os.path.join(OUT, "multiview_qsettings.ini")
os.environ["HBM_MUTE_SOUND"] = "1"
sys.path.insert(0, ROOT)
PORT = 47989
import psutil, win32gui, win32api
from PIL import ImageGrab, Image

LOGF = os.path.join(OUT, "checks.jsonl")
res = []
def check(n, ok, ev="", status=None):
    st = status or ("PASS" if ok else "FAIL")
    res.append((n, st))
    print(f"{st} {n} :: {str(ev)[:700]}", flush=True)
    with open(LOGF, "a", encoding="utf-8") as f:
        f.write(json.dumps({"status": st, "check": n, "ev": str(ev)[:3000]}, ensure_ascii=False) + "\n")


def procs_by_dir():
    out = {}
    for x in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            cl = x.info["cmdline"] or []
            if (x.info["name"] or "").lower() != "chrome.exe":
                continue
            u = next((a.split("=", 1)[1].strip('"') for a in cl if a.startswith("--user-data-dir=")), None)
            if u and not any(a.startswith("--type=") for a in cl):
                out.setdefault(os.path.normcase(os.path.abspath(u)), []).append(x.info["pid"])
        except Exception:
            pass
    return out


def kill_ours():
    for x in psutil.process_iter(["name", "cmdline"]):
        try:
            if (x.info["name"] or "").lower() == "chrome.exe" and PROF.lower() in " ".join(x.info["cmdline"] or []).lower():
                x.kill()
        except Exception:
            pass


busy = [v for v in SRC.values() if os.path.normcase(v) in procs_by_dir()]
if busy:
    print("NOT RUN: source profile open in Cent (not touched):", busy, flush=True)
    os._exit(2)
kill_ours(); time.sleep(1)
from hark_manager import config
config.BRIDGE_PORT = PORT
_mem = {}
config.get_secret = lambda n: _mem.get(n); config.set_secret = lambda n, v: _mem.__setitem__(n, v)
_o = config.stamped
config.stamped = lambda fn, data: _o(fn, data).replace(b"47823", str(PORT).encode()) if fn in ("sw.js", "manifest.json") else _o(fn, data)
config.browser_profiles_dir = lambda: (os.makedirs(PROF, exist_ok=True), PROF)[1]
from hark_manager import bridge as bm
bm.BRIDGE_PORT = PORT
assert "HarkBrowserManager" in config.APPDATA and config.APPDATA.lower().startswith(OUT.lower()), config.APPDATA
skip = shutil.ignore_patterns("Cache", "Code Cache", "GPUCache", "DawnCache", "GrShaderCache", "ShaderCache",
                              "Service Worker", "_hbm_bridge", "*.log", "LOCK", "lockfile", "Singleton*")
for t, s in SRC.items():
    shutil.copytree(s, os.path.join(PROF, t), ignore=skip)
os.makedirs(config.APPDATA, exist_ok=True); os.makedirs(config.LOCALDATA, exist_ok=True)
st = dict(config.DEFAULTS)
st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, keep_docked=True,
          usage_monitor=False, low_usage_sound=False, auto_handoff=False, restore_last_view=False,
          managed_profiles=[{"id": t, "name": NAMES[t], "exe": CENT, "data_dir": os.path.join(PROF, t),
                             "created": time.time(), "tagged": True} for t in SRC])
json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt, QPoint, QSettings
app = QApplication(sys.argv); app.setApplicationName(config.APP_TITLE); app.setQuitOnLastWindowClosed(False)
from hark_manager.ui import multiview
_q = multiview.mv_settings()
check("Multi-View settings file is the isolated .ini", _q.format() == QSettings.IniFormat and os.path.normcase(os.path.abspath(_q.fileName())).startswith(os.path.normcase(OUT)), _q.fileName())
_q.setValue("multiview/layout", "2 Columns (Portrait)"); _q.sync()
from hark_manager.ui import style
from hark_manager import core
ctl = core.Controller(); style.apply_theme("light")
check("note store is this copy's own project_notes.json", getattr(ctl.notes, "path", "").lower().startswith(OUT.lower()), getattr(ctl.notes, "path", "?"))
P1 = "https://hark.com/project/0f6a3c3e-aaaa-bbbb-cccc-000000000001"
P2 = "https://hark.com/project/0f6a3c3e-aaaa-bbbb-cccc-000000000002"
ctl.notes.save_purpose(A, P1, "Creator Manager", NOTES[A], "vis-a")
ctl.notes.save_purpose(B, P2, "Silk Road", NOTES[B], "vis-b")
from hark_manager.ui.main_window import MainWindow
win = MainWindow(ctl); win.resize(1500, 950); win.show()
prof = {p.tag: p for p in ctl.profiles}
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


def save_jpg(png):
    im = Image.open(png).convert("RGB")
    jp = png.rsplit(".", 1)[0] + ".jpg"
    im.save(jp, quality=88)
    return jp


def grab_qt(w, name):
    pump(0.4)
    path = os.path.join(OUT, name)
    w.grab().save(path)
    return save_jpg(path)


def grab_screen(rect, name):
    pump(0.3)
    im = ImageGrab.grab(bbox=rect, all_screens=True)
    path = os.path.join(OUT, name)
    im.save(path)
    return save_jpg(path)


def phys(w, pt):
    g = w.mapToGlobal(pt)
    k = w.devicePixelRatioF()
    return int(g.x() * k), int(g.y() * k)


orig_cursor = win32api.GetCursorPos()
try:
    pump(2)
    for t in SRC:
        ctl.open_in(prof[t], "https://hark.com/chat")
    ok = wait(lambda: all(ctl.running(prof[t]) if hasattr(ctl, "running") else True for t in SRC), 60)
    pump(12)
    win.open_multiview()
    ok = wait(lambda: win.mv is not None and all(any(p.dir == prof[t].directory and p.hwnd for p in win.mv.panes) for t in SRC), 90)
    mv = win.mv
    mv.showNormal(); mv.setGeometry(60, 60, 1500, 900); mv.raise_(); mv.activateWindow()
    pump(8)
    pane = {t: mv.pane_for(prof[t].directory) for t in SRC}
    check("Live Multi-View: both copies docked as tiles (native Cent child windows)", ok and all(pane[t] and pane[t].hwnd for t in SRC),
          [(p.dir, p.hwnd) for p in mv.panes])
    for t in SRC:
        pane[t].refresh()
    pump(1)
    # 1. elided header
    for t in SRC:
        pr = pane[t].proj
        shown = pr.shown_text()
        adv = pr.fontMetrics().horizontalAdvance(shown)
        check(f"{NAMES[t]}: long note elided with '\u2026' and fits the header ({adv} <= {pr.avail_width()} px)",
              shown.endswith("\u2026") and adv <= pr.avail_width() and pr.text() == "|  " + NOTES[t], (shown, adv, pr.avail_width()))
    geo0 = {t: [getattr(pane[t], k).geometry().getRect() for k in ("name", "b_note", "usage", "vpn", "b_exp")] + [pane[t].head.height()] for t in SRC}
    shots = {}
    shots["1_header_elided"] = grab_qt(mv, "1_header_elided.png")
    l, tp, r, b = win32gui.GetWindowRect(int(mv.winId()))
    shots["1b_header_elided_screen"] = grab_screen((l, tp, r, b), "1b_header_elided_screen.png")
    # resize: drag the splitter between the two tiles (the window itself has a minimum width set by its top bar)
    row = mv.rows[0] if mv.rows else mv.outer
    tot = sum(row.sizes())
    w0 = pane[A].width(); s0 = pane[A].proj.shown_text()
    row.setSizes([int(tot * 0.36), tot - int(tot * 0.36)]); pump(1.5)
    w1 = pane[A].width(); s1 = pane[A].proj.shown_text(); a1 = pane[A].proj.avail_width()
    fit1 = pane[A].proj.fontMetrics().horizontalAdvance(s1) <= a1
    xr1 = pane[A].b_exp.geometry().right() <= pane[A].head.width()
    shots["1c_header_elided_narrow_tile"] = grab_qt(mv, "1c_header_elided_narrow_tile.png")
    row.setSizes([tot // 2, tot - tot // 2]); pump(1.5)
    w2 = pane[A].width(); s2 = pane[A].proj.shown_text()
    check("tile resize re-elides the note (narrower tile -> shorter text that still fits, controls inside; back -> same text)",
          w1 < w0 and (s1 == "" or (len(s1) < len(s0) and s1.endswith("\u2026"))) and fit1 and xr1 and s2 == s0,
          (w0, w1, w2, s0[-25:], s1[-25:], s2[-25:], a1))
    # 2. real hover over the note text of tile A (docked)
    win32api.SetCursorPos((0, 0)); pump(0.3)
    for t in (A, B):
        pr = pane[t].proj
        tr = pr.text_rect()
        mv.raise_(); mv.activateWindow(); pump(0.5)
        x, y = phys(pr, QPoint(tr.left() + min(160, tr.width() // 2), tr.center().y()))
        win32api.SetCursorPos((x - 8, y)); pump(0.15); win32api.SetCursorPos((x, y))
        shown_ok = wait(lambda: pr.tip_visible(), 4, 0.05)
        tip = multiview.NoteTip._inst
        check(f"{NAMES[t]}: real mouse hover over the note text opens the tooltip", shown_ok, (x, y, tip and tip.isVisible()))
        if not shown_ok:
            continue
        pump(0.5)
        check(f"{NAMES[t]}: tooltip shows THIS profile's FULL saved note (not the elided label)",
              tip.note == NOTES[t] == ctl.notes.latest_reply(t) and tip.text() == multiview.note_tip_html(NOTES[t]), tip.note)
        lh = tip.fontMetrics().lineSpacing()
        check(f"{NAMES[t]}: wrapped (max width 420 px, {tip.width()}x{tip.height()}, >= 3 lines)",
              tip.maximumWidth() == 420 and tip.width() <= 420 and tip.height() >= 3 * lh, (tip.width(), tip.height(), lh))
        if t == A:
            check("HTML in the note is escaped in the tooltip", "&lt;b&gt;no&lt;/b&gt;" in tip.text() and "&amp;" in tip.text(), tip.text()[-120:])
        th = int(tip.winId())
        tl, tt, trr, tb = win32gui.GetWindowRect(th)
        cx, cy = (tl + trr) // 2, (tt + tb) // 2
        top = win32gui.WindowFromPoint((cx, cy))
        cent = pane[t].hwnd
        over_docked = any(win32gui.GetWindowRect(p.hwnd)[0] <= cx <= win32gui.GetWindowRect(p.hwnd)[2] and
                          win32gui.GetWindowRect(p.hwnd)[1] <= cy <= win32gui.GetWindowRect(p.hwnd)[3] for p in mv.panes if p.hwnd)
        check(f"{NAMES[t]}: tooltip window is on top of the docked Cent window (WindowFromPoint at its centre = the tooltip)",
              top == th and over_docked, (hex(top), hex(th), over_docked, hex(cent or 0)))
        tag = "A" if t == A else "B"
        rect = (min(l, tl) , tp, max(r, trr), max(b, tb))
        shots[f"2_tooltip_open_{tag}"] = grab_screen(rect, f"2_tooltip_open_{tag}.png")
        shots[f"2b_tooltip_window_{tag}"] = grab_qt(tip, f"2b_tooltip_window_{tag}.png")
        geo1 = [getattr(pane[t], k).geometry().getRect() for k in ("name", "b_note", "usage", "vpn", "b_exp")] + [pane[t].head.height()]
        check(f"{NAMES[t]}: header did not shift while the tooltip is open", geo1 == geo0[t], (geo0[t], geo1))
        # 3. leave: move onto the docked browser below the header
        hx, hy = phys(pane[t].host, QPoint(pane[t].host.width() // 2, 80))
        win32api.SetCursorPos((hx, hy))
        gone = wait(lambda: not tip.isVisible(), 2, 0.05)
        check(f"{NAMES[t]}: mouse leaves the note (onto the docked browser) -> tooltip hidden", gone, tip.isVisible())
        shots[f"3_after_leave_{tag}"] = grab_screen((l, tp, r, b), f"3_after_leave_{tag}.png")
        # empty header space beyond the text: no tooltip
        if pr.text_rect().right() < pr.width() - 20:
            ex, ey = phys(pr, QPoint(pr.width() - 8, pr.height() // 2))
            win32api.SetCursorPos((ex, ey)); pump(1.4)
            check(f"{NAMES[t]}: hovering the empty header space (not the text) shows no tooltip", not tip.isVisible(), tip.isVisible())
        else:
            check(f"{NAMES[t]}: empty-space hover", True, "note fills the label: no empty space", status="NOT RUN")
    shots["3b_after_leave_qt"] = grab_qt(mv, "3b_after_leave_qt.png")
    # a SHORT note leaves empty header space after the text: hovering there must not open the tooltip
    ctl.notes.save_purpose(B, P2, "Clipro", "Clipro · Captions", "vis-b2"); pane[B].refresh(); pump(0.5)
    prb = pane[B].proj
    ex, ey = phys(prb, QPoint(prb.width() - 10, prb.height() // 2))
    win32api.SetCursorPos((ex - 6, ey)); pump(0.2); win32api.SetCursorPos((ex, ey)); pump(1.5)
    tipb = multiview.NoteTip._inst
    check("short note: hovering the empty header space after the text shows no tooltip",
          not prb.text_rect().contains(QPoint(prb.width() - 10, 5)) and not (tipb and tipb.isVisible()), (prb.text_rect(), prb.width()))
    tr = prb.text_rect(); x, y = phys(prb, QPoint(tr.left() + 20, tr.center().y()))
    win32api.SetCursorPos((x - 4, y)); pump(0.2); win32api.SetCursorPos((x, y))
    ok = wait(lambda: prb.tip_visible(), 4, 0.05)
    check("short note: hovering its text shows the (full, short) note", ok and multiview.NoteTip._inst.note == "Clipro · Captions",
          multiview.NoteTip._inst.note if multiview.NoteTip._inst else None)
    win32api.SetCursorPos((0, 0)); pump(0.4)
    # note updated (as a Get Note save would do) -> next hover shows new text
    NEWA = "Creator Manager · UPDATED: note saved again while the Multi-View is open, the next hover must show this new full text."
    ctl.notes.save_purpose(A, P1, "Creator Manager", NEWA, "vis-a2"); pane[A].refresh(); pump(0.5)
    pr = pane[A].proj; tr = pr.text_rect()
    x, y = phys(pr, QPoint(tr.left() + 100, tr.center().y()))
    win32api.SetCursorPos((x - 6, y)); pump(0.2); win32api.SetCursorPos((x, y))
    ok = wait(lambda: pr.tip_visible(), 4, 0.05)
    check("after a new note is saved the next hover shows the NEW full note", ok and multiview.NoteTip._inst.note == NEWA,
          multiview.NoteTip._inst.note if multiview.NoteTip._inst else None)
    win32api.SetCursorPos((0, 0)); pump(0.5)
    check("tooltip hidden after the cursor moved away", not multiview.NoteTip._inst.isVisible(), None)
    json.dump(shots, open(os.path.join(OUT, "shots.json"), "w"))
finally:
    try:
        win32api.SetCursorPos(orig_cursor)
    except Exception:
        pass
    kill_ours()
    print("SUMMARY", {s: sum(1 for _, x in res if x == s) for s in ("PASS", "FAIL", "NOT RUN")}, flush=True)
    os._exit(0)
