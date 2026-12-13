"""v1.0.28 startup splash, real launches of run.py (or the EXE), fully isolated: own APPDATA / LOCALAPPDATA, .ini,
HBM_INSTANCE, bridge port, keyring service (HBM_KEYRING_SERVICE) and synthetic Cent profiles; Telegram and Phone Link
OFF. Each launch writes startup.json through hark_manager.startup_probe (HBM_SELFTEST_OUT).

  A normal start: splash within ~300 ms of the process start, status lines advance in order, main window shown only
    after every step, fade to opacity 1, splash closed, the UI thread never blocked > 200 ms (10 ms tick gaps)
  B --minimized: no splash, no main window (tray only), still fully started
  C a step fails once: the splash shows the error card with Retry + Quit; Retry finishes the start
  D single instance: a second launch while the first runs exits at once (rc 0); `--quit` closes the first
usage: python tests/test_splash_startup.py <out_dir> [code_root | path\\to\\HarkBrowserManager.exe] [--real] [--profiles N]
  --real: the normal Windows platform (windows show on screen) instead of offscreen"""
import json
import os
import shutil
import subprocess
import sys
import time

OUT = os.path.abspath(sys.argv[1])
TARGET = sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].startswith("--") else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL = "--real" in sys.argv
NPROF = int(sys.argv[sys.argv.index("--profiles") + 1]) if "--profiles" in sys.argv else 12
EXE = TARGET.lower().endswith(".exe")
CENT = os.path.join(os.environ.get("LOCALAPPDATA", ""), "CentBrowser", "Application", "chrome.exe")
KR = "HarkBrowserManager-hbm28test"
PORT = "47998"
INST = "hbm28_splash"
os.makedirs(OUT, exist_ok=True)
R = []


def check(name, ok, info="", status=None):
    st = status or ("PASS" if ok else "FAIL")
    R.append(st)
    print(f"{st} {name}" + ("" if ok else f"  -> {str(info)[:600]}"), flush=True)


def env_for(run):
    base = os.path.join(OUT, run)
    shutil.rmtree(base, ignore_errors=True)
    ad = os.path.join(base, "Roaming", "HarkBrowserManager")
    os.makedirs(ad, exist_ok=True)
    os.makedirs(os.path.join(base, "Local"), exist_ok=True)
    prof = os.path.join(OUT, "synthprof")
    mp = []
    for i in range(NPROF):
        d = os.path.join(prof, f"p{i:02d}")
        os.makedirs(os.path.join(d, "Default"), exist_ok=True)
        mp.append({"id": f"syn{i:02d}", "name": f"Synthetic {i:02d}", "exe": CENT, "data_dir": d, "created": time.time(), "tagged": True})
    with open(os.path.join(ad, "settings.json"), "w", encoding="utf-8") as f:
        json.dump({"browser_exe": CENT, "managed_profiles": mp, "telegram_enabled": False, "phone_link": False,
                   "usage_monitor": False, "minimize_to_tray": True}, f)
    e = dict(os.environ, APPDATA=os.path.join(base, "Roaming"), LOCALAPPDATA=os.path.join(base, "Local"),
             HBM_QSETTINGS_INI=os.path.join(base, "mv.ini"), HBM_INSTANCE=INST, HBM_BRIDGE_PORT=PORT,
             HBM_KEYRING_SERVICE=KR, HBM_MUTE_SOUND="1", HBM_SELFTEST_OUT=os.path.join(base, "probe"),
             HBM_SELFTEST_QUIT_MS="2600", QT_QPA_FONTDIR=os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
    if not REAL:
        e["QT_QPA_PLATFORM"] = "offscreen"
    for k in ("HBM_SELFTEST_FAIL_AT", "HBM_SELFTEST_RETRY_MS", "HBM_SELFTEST_QR"):
        e.pop(k, None)
    return e, os.path.join(base, "probe", "startup.json")


def launch(e, *args):
    cmd = [TARGET] if EXE else [sys.executable, os.path.join(TARGET, "run.py")]
    return subprocess.Popen(cmd + list(args), env=e, cwd=OUT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run(name, *args, timeout=90, **extra):
    e, js = env_for(name)
    e.update(extra)
    p = launch(e, *args)
    try:
        rc = p.wait(timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        rc = "timeout"
    try:
        with open(js, encoding="utf-8") as f:
            return json.load(f), rc
    except Exception as ex:
        return {"error": repr(ex)}, rc


def mark(d, name):
    return next((t for n, t in d.get("marks", []) if n.startswith(name)), None)


# ---------------- A: normal start ----------------
d, rc = run("A_normal")
json.dump(d, open(os.path.join(OUT, "A_startup.json"), "w"), indent=1)
pre = d.get("python_start_after_process_ms", 0) or 0
sp = mark(d, "splash shown")
check("A: exits cleanly (rc 0)", rc == 0, rc)
check(f"A: splash on screen {pre + (sp or 0):.0f} ms after the process started (<= 300 ms target{', EXE: from Python start' if EXE else ''})",
      sp is not None and (sp if EXE else pre + sp) <= 300, (pre, sp))
real_steps = [s for s in d.get("steps", []) if s["step"] != "showing main window"]
steps = [s["step"] for s in real_steps]
uniq = list(dict.fromkeys(steps))
want = ["Loading modules…", "Loading settings…", "Starting bridge…", "Loading profiles…", "Checking usage…", "Building window…", "Restoring windows…"]
check("A: status lines advance in order (" + " > ".join(uniq) + ")",
      all(w in uniq for w in want) and [uniq.index(w) for w in want] == sorted(uniq.index(w) for w in want)
      and all(s.get("end") for s in real_steps), uniq)
shown = mark(d, "main window shown")
last_end = max([s.get("end", 0) for s in d.get("steps", [])] or [0])
check(f"A: main window shown at {shown} ms, only after every startup step ended ({last_end} ms)", shown and shown >= last_end, (shown, last_end))
check("A: main window visible, fade ended at opacity 1.0, splash closed",
      d.get("main_visible") and d.get("opacity") == 1.0 and d.get("splash_visible_after_ready") is False,
      (d.get("main_visible"), d.get("opacity"), d.get("splash_visible_after_ready")))
gaps = sorted(d.get("gaps", []), reverse=True)
mg = d.get("max_gap_ms", gaps[0][0] if gaps else 0)
check(f"A: UI thread never blocked > 200 ms (max gap {mg} ms in '{gaps[0][2] if gaps else '-'}')", mg <= 200, gaps[:5])
print("   A step times (ms): " + ", ".join(f"{s['step']} {s.get('ms')}" for s in d.get("steps", [])), flush=True)
print(f"   A ready at {d.get('ready_ms')} ms (+{pre} ms before Python), biggest gaps: {gaps[:4]}", flush=True)

# ---------------- B: --minimized ----------------
d, rc = run("B_minimized", "--minimized")
check("B: --minimized: no splash, main window hidden (tray), start completed, rc 0",
      mark(d, "start minimized: no splash") is not None and mark(d, "splash shown") is None and d.get("main_visible") is False
      and mark(d, "ready (start minimized") is not None and rc == 0, (d.get("marks"), rc))

# ---------------- C: error card + Retry ----------------
d, rc = run("C_error", HBM_SELFTEST_FAIL_AT="Starting bridge…", HBM_SELFTEST_RETRY_MS="900")
ec = d.get("error_card") or {}
check("C: a failing step shows the error card with Retry and Quit and the error text",
      ec.get("visible") and ec.get("retry_visible") and ec.get("quit_visible") and "injected failure" in ec.get("text", ""), ec)
check("C: Retry runs the step again and the Manager finishes starting (main window shown, rc 0)",
      mark(d, "retry") is not None and d.get("main_visible") and rc == 0, (d.get("marks"), rc))
if (d.get("files") or {}).get("splash_error"):
    shutil.copy(d["files"]["splash_error"], os.path.join(OUT, "splash_error.png"))

# ---------------- D: single instance ----------------
e, js = env_for("D_single")
e["HBM_SELFTEST_QUIT_MS"] = "60000"
p1 = launch(e)
t = time.time()
while time.time() - t < 40 and not (os.path.exists(js) and '"ready_ms"' in open(js, encoding="utf-8").read()):
    time.sleep(0.3)
e2 = dict(e, HBM_SELFTEST_OUT=os.path.join(OUT, "D_single", "probe2"))
t2 = time.time()
p2 = launch(e2)
try:
    rc2 = p2.wait(15)
except subprocess.TimeoutExpired:
    p2.kill()
    rc2 = "timeout"
check(f"D: second launch hands over to the running one and exits (rc {rc2}, {time.time() - t2:.1f} s), first keeps running",
      rc2 == 0 and p1.poll() is None, (rc2, p1.poll()))
p3 = launch(e2, "--quit")
try:
    p3.wait(15)
    rc1 = p1.wait(30)
except subprocess.TimeoutExpired:
    rc1 = "still running"
check("D: `--quit` from a second launch closes the first cleanly", rc1 == 0, rc1)
for p in (p1, p2, p3):
    if p.poll() is None:
        p.kill()

# ---------------- cleanup: the isolated keyring entries of the synthetic profiles ----------------
try:
    import keyring
    for i in range(NPROF):
        try:
            keyring.delete_password(KR, f"bridge_token_syn{i:02d}")
        except Exception:
            pass
except Exception:
    pass
print(f"SUMMARY {R.count('PASS')} PASS / {R.count('FAIL')} FAIL / {R.count('NOT RUN')} NOT RUN", flush=True)
sys.exit(0 if "FAIL" not in R else 1)
