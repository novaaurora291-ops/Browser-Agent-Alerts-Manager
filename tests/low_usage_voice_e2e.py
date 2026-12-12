"""v1.0.21 real Windows E2E: Low Usage Voice Alert (the horn is replaced by the calm voice line
"Some profiles are nearing their usage limits.").
Real MainWindow + Controller, everything isolated: own APPDATA / LOCALAPPDATA, Multi-View settings in an .ini
(HBM_QSETTINGS_INI), own bridge port (default 47988, never 47823), NEW empty test Cent profiles inside the test dir
(no Hark account: nothing can reach Hark). Two test Cent windows are started (undocked) so the profiles really run;
"Running" is simulated (Controller.is_working patched for the test profiles only) and the usage readings are
INJECTED through the controller's real bridge report handler (fresh 'at', check queued by this Manager).
The REAL winsound.PlaySound is used (audio plays on this PC) and wrapped by a counter, so each play of the voice
WAV is counted. Settings clicks go through Qt (QTest.mouseClick on the real widgets).
  ON : Settings toggle "Low Usage Voice Alert" ON -> Running vA 40% -> 14%: voice played exactly once + popup;
       14% -> 11% -> 6%: no repeat
  OFF: toggle OFF -> Running vB 40% -> 10% -> 5%: voice played zero times (popup as before: none)
  Test Voice button click (toggle OFF): plays the same WAV exactly once, no popup
Only processes of this test's own profile folders are ever killed.
usage: python tests/low_usage_voice_e2e.py <code_root> <out_dir> [port]"""
import json, os, shutil, subprocess, sys, time, wave
sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT = sys.argv[1], sys.argv[2]
PORT = int(sys.argv[3]) if len(sys.argv) > 3 else 47988
assert "hbm21_test" in OUT.lower(), "isolated test dir only"
assert PORT != 47823
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
os.environ["HBM_QSETTINGS_INI"] = os.path.join(OUT, "multiview.ini")
os.environ.pop("HBM_MUTE_SOUND", None)          # the real audio path runs
sys.path.insert(0, ROOT)
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
PROF = os.path.join(OUT, "profiles")
VA, VB = "voice211", "voice212"
NAMES = {VA: "voice A", VB: "voice B"}
R = []


def hard_exit(code):
    """End the test process with `code` WITHOUT DLL-detach teardown. os._exit() still runs Qt's DLL_PROCESS_DETACH
    with the QApplication never destroyed and Python / Qt worker threads Qt still tracks (QThreadStorage warnings);
    that intermittently crashed with 0xC0000005 (-1073741819) AFTER the summary. The real app is not affected: it
    returns from app.exec() and Python finalises normally (isolated probe: 3/3 exit 0). TerminateProcess keeps the
    exit code and skips that teardown."""
    sys.stdout.flush(); sys.stderr.flush()
    try:
        import ctypes
        from ctypes import wintypes
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = wintypes.HANDLE          # 64-bit pseudo-handle -1: needs the real types,
        k.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]   # a default c_int truncates it
        k.TerminateProcess.restype = wintypes.BOOL
        if not k.TerminateProcess(k.GetCurrentProcess(), int(code) & 0xFFFFFFFF):
            print(f"TerminateProcess failed: {ctypes.GetLastError()}", flush=True)
    except Exception as e:
        print(f"hard_exit note: {e!r}", flush=True)
    os._exit(int(code))


def check(name, ok, ev=""):
    R.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name} :: {str(ev)[:600]}", flush=True)


import psutil
import winsound
PLAYS = []
_real_play = winsound.PlaySound


def counting_play(snd, flags):
    PLAYS.append((time.time(), snd, flags))
    return _real_play(snd, flags)
winsound.PlaySound = counting_play


def test_cents():
    out = []
    for x in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            if (x.info["name"] or "").lower() == "chrome.exe" and PROF.lower() in " ".join(x.info["cmdline"] or []).lower():
                out.append(x.info["pid"])
        except Exception:
            pass
    return out


def kill_test_cents():
    for pid in test_cents():
        try:
            psutil.Process(pid).kill()
        except Exception:
            pass


from hark_manager import config
config.BRIDGE_PORT = PORT
_mem = {}
config.get_secret = lambda n: _mem.get(n)
config.set_secret = lambda n, v: _mem.__setitem__(n, v)
_o = config.stamped
config.stamped = lambda fn, data: _o(fn, data).replace(b"47823", str(PORT).encode()) if fn in ("sw.js", "manifest.json") else _o(fn, data)
config.browser_profiles_dir = lambda: (os.makedirs(PROF, exist_ok=True), PROF)[1]
from hark_manager import bridge as bm
bm.BRIDGE_PORT = PORT
check("APPDATA isolated (not the live HarkBrowserManager)", config.APPDATA.lower().startswith(OUT.lower()), config.APPDATA)
recs = []
for t in (VA, VB):
    os.makedirs(os.path.join(PROF, t), exist_ok=True)
    recs.append({"id": t, "name": NAMES[t], "exe": CENT, "data_dir": os.path.join(PROF, t), "created": time.time(), "tagged": True})
os.makedirs(config.APPDATA, exist_ok=True)
os.makedirs(config.LOCALDATA, exist_ok=True)
st = dict(config.DEFAULTS)
st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, keep_docked=False,
          usage_monitor=False, restore_last_view=False, view_mode="list", managed_profiles=recs)
json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
app = QApplication(sys.argv)
app.setApplicationName(config.APP_TITLE)
app.setQuitOnLastWindowClosed(False)
from hark_manager.ui import style
from hark_manager import core, low_usage
RUN = set()
_iw = core.Controller.is_working
core.Controller.is_working = lambda self, p: (p.tag in RUN) if p.tag in NAMES else _iw(self, p)
ctl = core.Controller()
style.apply_theme("light")
from hark_manager.ui.main_window import MainWindow
win = MainWindow(ctl)
win.resize(1400, 900)
win.show()
prof = {p.tag: p for p in ctl.profiles}
alerts = []
ctl.low_usage_alert.connect(lambda d, info: alerts.append((d, dict(info))))
VP = low_usage.VOICE_PATH


def pump(s):
    t = time.time() + s
    while time.time() < t:
        app.processEvents()
        time.sleep(0.02)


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


def reset_str(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(ts)) + ".000Z"


D_RESET, M_RESET = time.time() + 7 * 3600, time.time() + 19 * 86400


def inject(tag, d_left, m_left=81):
    ctl.usage_asked[tag] = time.time()
    rep = {"tag": tag, "_auth": True, "email": "", "usage_result": {
        "id": f"us{int(time.time() * 1000)}", "via": "e2e", "status": 200, "at": time.time() * 1000,
        "usage": {"dailyUsed": 100 - d_left, "dailyLimit": 100, "poolUsed": 100 - m_left, "poolLimit": 100,
                  "dailyResetsAt": reset_str(D_RESET), "poolResetsAt": reset_str(M_RESET), "plan": "free", "unlimited": False}}}
    ctl.handle_report(rep)
    pump(0.6)


def voice_plays():
    return [x for x in PLAYS if x[1] == VP]


def log_count(s):
    try:
        return open(config.LOG_PATH, encoding="utf-8", errors="replace").read().count(s)
    except Exception:
        return 0


S = win.settings
rc = 1
try:
    with wave.open(VP) as w:
        dur = w.getnframes() / w.getframerate()
    check("voice WAV bundled, 2-5 s", os.path.isfile(VP) and 2.0 <= dur <= 5.0, (VP, round(dur, 2)))
    win.go(2); pump(0.8)
    check("Settings shows 'Low Usage Voice Alert' toggle + 'Test Voice' button, default OFF",
          S.t_lowsound.accessibleName() == "Low Usage Voice Alert" and S.test_voice_b.text() == "Test Voice"
          and S.test_voice_b.isVisible() and not S.t_lowsound.isChecked() and ctl.settings["low_usage_sound"] is False,
          (S.t_lowsound.accessibleName(), S.test_voice_b.text(), S.t_lowsound.isChecked()))
    S.low_voice_row.grab().save(os.path.join(OUT, "settings_low_voice_row.png"))
    # ---- Test Voice click (toggle OFF): real Qt mouse click, real audio, once ----
    p0, l0 = len(voice_plays()), log_count("low usage voice played (Test Voice)")
    QTest.mouseClick(S.test_voice_b, Qt.LeftButton)
    pump(1.0)
    check("Test Voice click (QTest) -> the voice WAV played exactly once (real winsound), app.log line, no popup",
          len(voice_plays()) == p0 + 1 and log_count("low usage voice played (Test Voice)") == l0 + 1 and not alerts
          and not win.low_popups and "low usage voice failed" not in open(config.LOG_PATH, encoding="utf-8").read(),
          voice_plays()[p0:])
    pf = voice_plays()[-1][2] if voice_plays() else 0
    check("played async, once (SND_ASYNC, no SND_LOOP)", pf & winsound.SND_ASYNC and not pf & winsound.SND_LOOP, hex(pf))
    pump(4.0)                                                   # let the line finish before the next phase
    # ---- toggle ON through Qt, saved ----
    QTest.mouseClick(S.t_lowsound, Qt.LeftButton)
    pump(0.5)
    sj = json.load(open(config.SETTINGS_PATH, encoding="utf-8"))
    check("toggle clicked ON (QTest) -> saved at once (low_usage_sound true)", S.t_lowsound.isChecked() and sj.get("low_usage_sound") is True,
          (S.t_lowsound.isChecked(), sj.get("low_usage_sound")))
    # ---- real test Cent windows for both profiles ----
    ctl.no_dock.update({prof[VA].directory, prof[VB].directory})
    for t in (VA, VB):
        ctl.launch(prof[t])
    ok = wait(lambda: all(ctl.windows.get(prof[t].directory) for t in (VA, VB)), 90)
    pump(2)
    check("setup: both test Cent windows open (undocked)", ok, {t: bool(ctl.windows.get(prof[t].directory)) for t in (VA, VB)})
    win.go(0); pump(0.5)
    RUN.update({VA, VB})
    # ---- ON: low reading -> exactly one voice play ----
    p0, a0 = len(voice_plays()), len(alerts)
    inject(VA, 40)
    check("ON: Running voice A at 40%: no voice", len(voice_plays()) == p0 and len(alerts) == a0, ctl.status(prof[VA]))
    inject(VA, 14)
    pop = win.low_popups.get(prof[VA].directory)
    check("ON: Running voice A 40% -> 14%: voice played EXACTLY once + Low Usage Alert popup",
          len(voice_plays()) == p0 + 1 and len(alerts) == a0 + 1 and pop is not None and pop.isVisible(),
          {"plays": voice_plays()[p0:], "alerts": alerts[a0:], "status": ctl.status(prof[VA])})
    check("ON: app.log 'low usage voice played (voice211 daily 14% left)'", log_count("low usage voice played (voice211 daily 14% left)") == 1)
    pump(4.0)
    inject(VA, 11); inject(VA, 6)
    check("ON: 14% -> 11% -> 6%: no repeat (still exactly once)", len(voice_plays()) == p0 + 1 and len(alerts) == a0 + 1, voice_plays()[p0:])
    # ---- OFF: zero plays ----
    win.go(2); pump(0.6)
    QTest.mouseClick(S.t_lowsound, Qt.LeftButton)
    pump(0.5)
    check("toggle clicked OFF (QTest) -> saved", not S.t_lowsound.isChecked() and json.load(open(config.SETTINGS_PATH, encoding="utf-8")).get("low_usage_sound") is False)
    win.go(0); pump(0.4)
    p1, a1 = len(voice_plays()), len(alerts)
    inject(VB, 40); inject(VB, 10); inject(VB, 5)
    check("OFF: Running voice B 40% -> 10% -> 5%: voice played ZERO times", len(voice_plays()) == p1, voice_plays()[p1:])
    check("OFF: popup behaviour unchanged (follows the toggle as before: no popup)", len(alerts) == a1 and prof[VB].directory not in win.low_popups, alerts[a1:])
    check("total voice plays = 1 Test Voice + 1 ON alert", len(voice_plays()) == 2, [(round(t, 1), f) for t, _s, f in voice_plays()])
    rc = 0 if all(R) else 1
finally:
    RUN.clear()
    kill_test_cents()
    time.sleep(3)
    check("cleanup: no test Cent left", not test_cents(), test_cents())
    try:
        ctl.bridge.stop()
        ctl.bridge.server.server_close()
    except Exception:
        pass
    print(f"SUMMARY {sum(R)}/{len(R)} PASS", flush=True)
    # Clean teardown before the hard exit. Without it the process died AFTER the summary with -1073741819
    # (0xC0000005 access violation, preceded by "QThreadStorage: entry ... destroyed before end of thread"):
    # os._exit() ran while the MainWindow, its popups, tray icon and Qt's worker threads were still alive, and Qt's
    # DLL detach then tore them down under running threads. Now: stop any async voice, close the popups and quit
    # the window through the app's OWN exit path (MainWindow.quit: release docks, hide tray, stop bridge,
    # QApplication.quit), let Qt finish its deferred deletes, then exit with hard_exit (TerminateProcess).
    try:
        _real_play(None, 0)                         # stop a still-playing async voice line
    except Exception:
        pass
    try:
        for p in list(win.low_popups.values()):
            p.close()
        win.quit()
        pump(0.8)
        from PySide6.QtCore import QCoreApplication, QEvent, QThreadPool
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        QThreadPool.globalInstance().waitForDone(3000)
        app.processEvents()
    except Exception as e:
        print(f"teardown note: {e!r}", flush=True)
    hard_exit(0 if all(R) else 1)
