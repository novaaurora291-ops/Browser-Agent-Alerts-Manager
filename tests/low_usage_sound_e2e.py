"""Real Windows E2E: Low Usage Sound (v1.0.17; v1.0.21: the horn is now the voice line, Test Sound is Test Voice). Isolated APPDATA / LOCALAPPDATA + bridge port 47982; two NEW empty
Cent profiles (no Hark account: nothing can ever be sent to Hark). The real Manager window, Settings page, Controller
and popup are used; usage readings are INJECTED through the controller's real bridge-report handler
(handle_report -> _on_usage -> low_usage_check), and Running is simulated (Controller.is_working patched for the test
profiles). The horn is detected by its hook (low_usage.PLAYED) + the app.log line; HBM_MUTE_SOUND=1 for the threshold
transitions, real audio for Test Sound.
usage: python low_usage_sound_e2e.py <code_root> <out_dir> <phase1|phase2|phase3>
  phase1: toggle OFF by default -> ON (saved); Test Sound; R1 (docked) 16%->14% horn + popup, 14->13 no repeat;
          Idle R2 silent; Toggle OFF silent; R2 (undocked) alert; Focus Profile docked + undocked -> right window front
  phase2: (restart) toggle restored ON; R1 12% no repeat; R1 15% -> 14% re-armed + horn; R2's daily reset passed ->
          new period alert; toggle OFF saved
  phase3: (restart) toggle restored OFF"""
import datetime, json, os, re, shutil, sys, time
sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT, PHASE = sys.argv[1], sys.argv[2], sys.argv[3]
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
R1, R2 = "lus001", "lus002"
NAMES = {R1: "ref 2", R2: "ref 3"}
PROF = os.path.join(OUT, "profiles")
if PHASE == "phase1":
    shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT, exist_ok=True)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming"); os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
os.environ["HBM_MUTE_SOUND"] = "1"
sys.path.insert(0, ROOT)
PORT = 47982
import psutil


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


def kill_cents(paths):
    for x in psutil.process_iter(["name", "cmdline"]):
        try:
            if (x.info["name"] or "").lower() == "chrome.exe" and any(pp.lower() in " ".join(x.info["cmdline"] or []).lower() for pp in paths):
                x.kill()
        except Exception:
            pass


kill_cents([PROF]); time.sleep(1.5)
if PHASE != "phase1" and not os.path.exists(os.path.join(OUT, "phase1_done.json")):
    print(f"NOT RUN [{PHASE}]: phase1 did not finish", flush=True)
    os._exit(2)
from hark_manager import config
config.BRIDGE_PORT = PORT
SECF = os.path.join(OUT, "secrets_test.json")
_mem = json.load(open(SECF)) if os.path.exists(SECF) else {}
def _setsec(n, v):
    _mem[n] = v
    json.dump(_mem, open(SECF, "w"))
config.get_secret = lambda n: _mem.get(n); config.set_secret = _setsec
_o = config.stamped
config.stamped = lambda fn, data: _o(fn, data).replace(b"47823", str(PORT).encode()) if fn in ("sw.js", "manifest.json") else _o(fn, data)
from hark_manager import bridge as bm
bm.BRIDGE_PORT = PORT
LOGF = os.path.join(OUT, f"checks_{PHASE}.jsonl")
res = []
def check(n, ok, ev=""):
    st = "PASS" if ok else "FAIL"
    res.append(st)
    print(f"{st} [{PHASE}] {n} :: {str(ev)[:600]}", flush=True)
    with open(LOGF, "a", encoding="utf-8") as f:
        f.write(json.dumps({"status": st, "check": n, "phase": PHASE, "ev": str(ev)[:2000]}, ensure_ascii=False) + "\n")
if PHASE == "phase1":
    for t in (R1, R2):
        os.makedirs(os.path.join(PROF, t), exist_ok=True)
    os.makedirs(config.APPDATA, exist_ok=True); os.makedirs(config.LOCALDATA, exist_ok=True)
    st = dict(config.DEFAULTS)
    st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, keep_docked=True,
              usage_monitor=False, restore_last_view=False,
              managed_profiles=[{"id": t, "name": NAMES[t], "exe": CENT, "data_dir": os.path.join(PROF, t), "created": time.time(), "tagged": True} for t in (R1, R2)])
    json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv); app.setApplicationName(config.APP_TITLE); app.setQuitOnLastWindowClosed(False)
from hark_manager.ui import style
from hark_manager import core, chrome, low_usage
RUN = set()
_iw = core.Controller.is_working
core.Controller.is_working = lambda self, p: (p.tag in RUN) if p.tag in (R1, R2) else _iw(self, p)
ctl = core.Controller(); style.apply_theme("light")
from hark_manager.ui.main_window import MainWindow
win = MainWindow(ctl); win.show()
prof = {p.tag: p for p in ctl.profiles}
alerts = []
ctl.low_usage_alert.connect(lambda d, info: alerts.append((d, dict(info))))
import win32gui
GA_ROOT = 2


def pump(s):
    t = time.time() + s
    while time.time() < t:
        app.processEvents(); time.sleep(0.03)


def wait(cond, s, step=0.3):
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


def shot(name, w=None):
    try:
        pump(0.6)
        (w or win).grab().save(os.path.join(OUT, name))
    except Exception as e:
        print("shot fail", name, e)


def reset_str(ts):
    """Hark's reset form as the bridge passes it: 'Fri 2026-12-11 6:44 AM PKT (UTC+05:00)' (PC local zone)."""
    lt = datetime.datetime.fromtimestamp(ts).astimezone()
    off = lt.utcoffset().total_seconds() / 60
    sign = "+" if off >= 0 else "-"
    off = abs(int(off))
    return lt.strftime("%a %Y-%m-%d ") + f"{int(lt.strftime('%I'))}:{lt.strftime('%M %p')} PKT (UTC{sign}{off // 60:02d}:{off % 60:02d})"


NEXT_DAY = reset_str(time.time() + 20 * 3600)


def inject(tag, left, reset=NEXT_DAY, at=None):
    """A fresh bridge usage_result for this profile, through the controller's real report handler."""
    ctl.usage_asked[tag] = time.time()            # the Manager asked (as usage_check does)
    used = 100 - left
    rep = {"tag": tag, "_auth": True, "email": "", "usage_result": {
        "id": f"us{int(time.time() * 1000)}", "via": "e2e", "status": 200, "at": (at or time.time()) * 1000,
        "usage": {"dailyUsed": used, "dailyLimit": 100, "poolUsed": 40, "poolLimit": 100, "dailyResetsAt": reset,
                  "poolResetsAt": reset_str(time.time() + 20 * 86400), "plan": "free", "unlimited": False}}}
    ctl.handle_report(rep)
    pump(0.6)


def horns():
    return len(low_usage.PLAYED)


def log_horns():
    try:
        return open(config.LOG_PATH, encoding="utf-8", errors="replace").read().count("low usage voice played")
    except OSError:
        return 0


def fg_root():
    h = win32gui.GetForegroundWindow()
    try:
        import ctypes
        return ctypes.windll.user32.GetAncestor(h, GA_ROOT), h
    except Exception:
        return h, h


def root_of(h):
    import ctypes
    return ctypes.windll.user32.GetAncestor(int(h), GA_ROOT)


def is_open(t):
    return bool(ctl.windows.get(prof[t].directory)) or prof[t].directory in ctl.embedded


pump(3)
S = win.settings
D = json.load(open(os.path.join(OUT, "phase1_done.json"))) if PHASE != "phase1" else {}

if PHASE == "phase1":
    check("setting default OFF (toggle + settings.json)", not S.t_lowsound.isChecked() and ctl.settings["low_usage_sound"] is False)
    win.go(2); pump(1)
    S.t_lowsound.setChecked(True); pump(0.5)
    sj = json.load(open(config.SETTINGS_PATH, encoding="utf-8"))
    check("toggle ON saved at once (settings.json, no Save click)", sj.get("low_usage_sound") is True, sj.get("low_usage_sound"))
    shot("1_settings_low_usage_sound.png")
    # Test Sound: real audio (unmuted) once
    os.environ["HBM_MUTE_SOUND"] = "0"
    h0, l0 = horns(), log_horns()
    S.test_voice_b.click(); pump(1.2)
    os.environ["HBM_MUTE_SOUND"] = "1"
    check("Test Voice plays (hook + app.log 'low usage voice played (Test Voice)', real winsound, no error)",
          horns() == h0 + 1 and low_usage.PLAYED[-1][1] == "Test Voice" and log_horns() == l0 + 1 and
          "low usage voice failed" not in open(config.LOG_PATH, encoding="utf-8").read() and os.path.getsize(low_usage.VOICE_PATH) > 1000,
          low_usage.PLAYED[-1:])
    check("Test Sound shows no popup", not alerts and not win.low_popups)
    # browsers: R1 docked (Manager), R2 undocked (desktop)
    ctl.no_dock.add(prof[R2].directory)
    ctl.launch(prof[R1]); ctl.launch(prof[R2])
    ok = wait(lambda: prof[R1].directory in ctl.embedded and ctl.windows.get(prof[R2].directory), 90)
    pump(3)
    check("R1 Cent docked in the Manager, R2 Cent on the desktop", ok and prof[R2].directory not in ctl.embedded,
          {"embedded": list(ctl.embedded), "r2_windows": ctl.windows.get(prof[R2].directory)})
    # Running R1: 16% -> 14% -> 13%
    RUN.add(R1)
    check("R1 status Running, R2 Idle", ctl.status(prof[R1]) == "Running" and ctl.status(prof[R2]) == "Idle", (ctl.status(prof[R1]), ctl.status(prof[R2])))
    h0 = horns()
    inject(R1, 16)
    check("Running R1 16%: no horn, no popup", horns() == h0 and not alerts)
    inject(R1, 14)
    pop = win.low_popups.get(prof[R1].directory)
    check("Running R1 16% -> 14%: horn plays once + popup 'ref 2 · Daily 14% left'",
          horns() == h0 + 1 and len(alerts) == 1 and pop is not None and pop.isVisible() and pop.text() == "ref 2 \u00b7 Daily 14% left",
          {"played": low_usage.PLAYED[h0:], "alerts": alerts, "popup": pop and pop.text()})
    shot("2_popup_ref2.png", pop)
    lj = json.load(open(os.path.join(config.APPDATA, "low_usage.json"), encoding="utf-8"))["profiles"]
    check("alerted state saved per profile ID (low_usage.json)", lj.get(R1, {}).get("alerted") is True and lj[R1]["left"] == 14, lj)
    inject(R1, 13)
    check("Running R1 14% -> 13%: no repeat (horn / popup signal)", horns() == h0 + 1 and len(alerts) == 1, low_usage.PLAYED[h0:])
    inject(R1, 13, at=time.time() - 900)
    check("stale reading (taken 15 min ago) ignored", horns() == h0 + 1 and len(alerts) == 1)
    # Idle R2 silent; toggle OFF silent
    inject(R2, 14)
    check("Idle R2 at 14%: silent", horns() == h0 + 1 and len(alerts) == 1 and not lj.get(R2))
    S.t_lowsound.setChecked(False); pump(0.5)
    RUN.add(R2)
    inject(R2, 12)
    check("Toggle OFF, Running R2 at 12%: silent", horns() == h0 + 1 and len(alerts) == 1 and
          json.load(open(config.SETTINGS_PATH))["low_usage_sound"] is False)
    S.t_lowsound.setChecked(True); pump(0.5)
    # partial / failed reading
    ctl.usage_asked[R2] = time.time()
    ctl.handle_report({"tag": R2, "_auth": True, "usage_result": {"id": "x", "status": 200, "at": time.time() * 1000, "usage": {"dailyUsed": 90, "dailyLimit": 100}}})
    ctl.handle_report({"tag": R2, "_auth": True, "usage_result": {"id": "y", "status": 401, "at": time.time() * 1000, "signed_out": True}})
    pump(0.5)
    check("partial / failed reading on Running R2 (toggle ON): silent", horns() == h0 + 1 and len(alerts) == 1)
    # R2 alert with a daily reset ~25 s from now (phase2 runs after it passed)
    r2_reset_ts = time.time() + 25
    inject(R2, 12, reset=reset_str(r2_reset_ts))
    pop2 = win.low_popups.get(prof[R2].directory)
    check("Running R2 (toggle ON again) 12%: horn + popup 'ref 3 · Daily 12% left'",
          horns() == h0 + 2 and len(alerts) == 2 and pop2 is not None and pop2.isVisible() and pop2.text() == "ref 3 \u00b7 Daily 12% left",
          {"alerts": alerts})
    # Focus Profile: docked R1 -> (v1.0.18 rule, was: the Manager's single view) the Live Multi-View opens / comes up
    # with R1's own Cent window in its tile, and that tile is highlighted
    win.go(0); pump(1)
    pop.show(); pop.raise_(); pump(0.5)
    pop.focus_b.click()
    ok = wait(lambda: win.mv is not None and win.mv.isVisible()
              and any(pn.dir == prof[R1].directory and pn.hwnd for pn in win.mv.panes)
              and win.mv.highlight is not None and win.mv.highlight.starts >= 1, 25)
    pane = next((pn for pn in win.mv.panes if pn.dir == prof[R1].directory), None) if win.mv is not None else None
    hosted = pane.hwnd if pane is not None else None
    pump(1)
    check("Focus Profile (docked R1): Live Multi-View shows R1's own Cent window in its tile + tile highlighted",
          ok and pop.focused is True and not pop.isVisible() and hosted and chrome.window_profile_ok(int(hosted), prof[R1].data_dir),
          {"mv": bool(win.mv is not None and win.mv.isVisible()), "panes": [pn.dir for pn in win.mv.panes] if win.mv is not None else [],
           "hosted": hosted, "hl_starts": win.mv.highlight.starts if win.mv is not None and win.mv.highlight is not None else None})
    shot("3_focus_docked_r1.png")
    # Focus Profile: undocked R2 -> R2's desktop Cent window becomes the foreground window
    win.go(0); pump(0.5)
    win._front_for_docked("")          # Manager first, so R2 is behind it
    pump(1)
    before = fg_root()
    pop2.show(); pop2.raise_(); pump(0.5)
    pop2.focus_b.click()
    r2h = {int(w[0]) for w in chrome.windows_for(prof[R2])}
    ok = wait(lambda: fg_root()[0] in r2h, 10)
    fgw = fg_root()[0]
    check("Focus Profile (undocked R2): R2's own Cent window is the foreground window",
          ok and pop2.focused is True and chrome.window_profile_ok(fgw, prof[R2].data_dir) and fgw not in
          {int(w[0]) for w in chrome.windows_for(prof[R1])},
          {"before": before, "fg": fgw, "r2": sorted(r2h), "title": win32gui.GetWindowText(fgw)})
    json.dump({"r2_reset_ts": r2_reset_ts, "horns": horns()}, open(os.path.join(OUT, "phase1_done.json"), "w"))

if PHASE == "phase2":
    check("after restart: Low Usage Sound toggle restored ON", S.t_lowsound.isChecked() and ctl.settings["low_usage_sound"] is True)
    RUN.update({R1, R2})
    check("after restart: alerted state loaded per profile ID", ctl.low_usage.alerted(R1) and ctl.low_usage.alerted(R2), ctl.low_usage.data)
    h0 = horns()
    inject(R1, 12)
    check("restart: Running R1 12% -> no repeat", horns() == h0 and not alerts)
    inject(R1, 16)                      # v1.0.18 rule: 15 % still alerts, a reading ABOVE 15 % re-arms
    check("R1 back to 16%: re-armed, no voice", horns() == h0 and not ctl.low_usage.alerted(R1))
    inject(R1, 14)
    check("R1 16% -> 14% again: voice + popup again", horns() == h0 + 1 and len(alerts) == 1 and alerts[-1][1]["text"] == "ref 2 \u00b7 Daily 14% left", alerts)
    inject(R1, 13)
    check("R1 14% -> 13%: no repeat after re-arm", horns() == h0 + 1 and len(alerts) == 1)
    wait(lambda: time.time() > D["r2_reset_ts"] + 2, 60)
    inject(R2, 11)                      # still low, but the daily reset time saved with the alert has passed
    check("R2 daily reset passed: new period alert (horn + popup)", horns() == h0 + 2 and len(alerts) == 2 and alerts[-1][1]["text"] == "ref 3 \u00b7 Daily 11% left", alerts)
    inject(R2, 10)
    check("R2 new period: no repeat", horns() == h0 + 2 and len(alerts) == 2)
    win.go(2); pump(0.5)
    S.t_lowsound.setChecked(False); pump(0.5)
    check("toggle OFF saved", json.load(open(config.SETTINGS_PATH))["low_usage_sound"] is False)

if PHASE == "phase3":
    check("after restart: Low Usage Sound toggle restored OFF", not S.t_lowsound.isChecked() and ctl.settings["low_usage_sound"] is False)
    RUN.update({R1, R2})
    h0 = horns()
    inject(R1, 15); inject(R1, 9)
    check("toggle OFF after restart: Running R1 15% -> 9% silent", horns() == h0 and not alerts)

for p in list(win.low_popups.values()):
    p.close()
try:
    win.dock.release_all()
except Exception:
    pass
kill_cents([PROF]); pump(1)
print(f"\n[{PHASE}] {res.count('PASS')}/{len(res)} PASS", flush=True)
# clean teardown through the app's own exit path before the hard exit (v1.0.21: os._exit with the window, popups,
# tray and Qt worker threads still alive crashed with 0xC0000005 after the summary), then hard_exit
try:
    import winsound
    winsound.PlaySound(None, 0)
except Exception:
    pass
try:
    win.quit()                          # quitting=True, Multi-View closed, docks released, tray hidden, bridge stopped
    pump(0.8)
    from PySide6.QtCore import QCoreApplication, QEvent, QThreadPool
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QThreadPool.globalInstance().waitForDone(3000)
    app.processEvents()
except Exception as e:
    print(f"teardown note: {e!r}", flush=True)
hard_exit(0 if res and all(r == "PASS" for r in res) else 1)
