"""v1.0.31 Source-mode update E2E on Windows (no EXE anywhere), fully isolated: own bare GitHub stand-in, own clone,
own APPDATA / LOCALAPPDATA / pipe hbm31_src / bridge port 47994 / keyring HBM31_E2E_SRC; fixed link = the fake ngrok
agent on 127.0.0.1:48013. Nothing of the user's is touched.

  origin.git (bare, step1-cent-team) <- seed: this code (vN), then vN+1, vN+2 (syntax error), vN+3 (crash at start-up)
  app\\ = a clone of origin, started from source by its own RUN_HARK_MANAGER.bat (pythonw run.py, no console)

  1 vN runs from source, Phone Link live on the fixed link; origin gets vN+1
  2 phone (Playwright Pixel 7): banner "New update available: vN+1" + "Source mode" -> Update now -> progress with the
    steps Pull / Install / Restart (no Build) -> the Manager closes, the updater starts it again from source the way
    RUN_HARK_MANAGER.bat does -> the phone reconnects on the same link showing vN+1. No dist\\ / build\\ / EXE made
  3 failure A: vN+2 has a syntax error -> stops before closing; vN+1 keeps running (same pid), source back on vN+1
  4 failure B: vN+3 crashes at start-up -> the Manager was closed, the new one dies, the source goes back to vN+1 and
    vN+1 is started again from source; phone + PC show the error with the log tail (the traceback)
usage: python update_source_e2e.py <code_src_dir> <out_dir> <stub_ngrok_exe>"""
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")
SRC, OUT, STUB = sys.argv[1:4]
PUB = 48013
INST = "hbm31_src"
KR = "HBM31_E2E_SRC"
TOKEN = "3e3eSOURCEfakeTOKENabcdefghijklmnop_0123456789"
DOMAIN = "hbm-src-31.ngrok-free.app"
import keyring   # noqa: E402
import psutil    # noqa: E402

res = []
T0 = time.time()


def log(*a):
    print(time.strftime("%H:%M:%S"), f"+{time.time() - T0:.0f}s", *a, flush=True)


def check(n, ok, ev="", status=None):
    st = status or ("PASS" if ok else "FAIL")
    res.append((n, st))
    print(f"{st} {n} :: {str(ev)[:900]}", flush=True)
    with open(os.path.join(OUT, "checks.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"status": st, "check": n, "ev": str(ev)[:4000]}, ensure_ascii=False) + "\n")


def g(cwd, *a, ok=True):
    r = subprocess.run(["git"] + list(a), cwd=cwd, capture_output=True, text=True)
    if ok and r.returncode:
        raise RuntimeError(f"git {a}: {r.stderr}")
    return r.stdout.strip()


def tree_hash(d):
    h = hashlib.md5()
    for root, _, files in sorted(os.walk(d)):
        for fn in sorted(files):
            p = os.path.join(root, fn)
            h.update(p.encode() + open(p, "rb").read())
    return h.hexdigest()


def bump(v, n):
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)(.*)$", v)
    return f"{m.group(1)}.{m.group(2)}.{int(m.group(3)) + n}{m.group(4)}"


def _rm_ro(fn, path, _exc):          # git object files are read-only on Windows
    os.chmod(path, 0o666)
    fn(path)


if os.path.exists(OUT):
    shutil.rmtree(OUT, onerror=_rm_ro)
os.makedirs(OUT)
SHOTS = os.path.join(OUT, "shots")
os.makedirs(SHOTS)
bare, seed, app = (os.path.join(OUT, x) for x in ("origin.git", "seed", "app"))
data = os.path.join(OUT, "data")
probe = os.path.join(OUT, "probe")

# ---------- 0 GitHub stand-in + the user's folder (a clone, run from source) ----------
g(OUT, "init", "-q", "--bare", "-b", "step1-cent-team", bare)
shutil.copytree(SRC, seed, ignore=shutil.ignore_patterns(".git", "__pycache__", "cloudflared.exe", "ngrok.exe", "build", "dist", "*.b64"))
if os.path.exists(os.path.join(seed, ".git")):     # never let git act on a repo outside this test folder
    sys.exit("seed has a .git: refusing to run")
g(seed, "init", "-q", "-b", "step1-cent-team")
if os.path.normcase(os.path.abspath(g(seed, "rev-parse", "--absolute-git-dir"))) != os.path.normcase(os.path.join(seed, ".git")):
    sys.exit("seed's git dir is not its own: refusing to run")
for k, v in (("user.email", "e2e@test"), ("user.name", "e2e"), ("core.autocrlf", "true")):
    g(seed, "config", k, v)
vp = os.path.join(seed, "hark_manager", "version.py")
V0 = re.search(r'APP_VERSION = "([^"]+)"', open(vp, encoding="utf-8").read()).group(1)
V1, V2, V3 = bump(V0, 1), bump(V0, 2), bump(V0, 3)
g(seed, "add", "-A")
g(seed, "commit", "-q", "-m", f"v{V0} (test base)")
g(seed, "remote", "add", "origin", bare)
g(seed, "push", "-q", "origin", "step1-cent-team")
g(OUT, "clone", "-q", "-b", "step1-cent-team", bare, app)
os.makedirs(os.path.join(app, "BrowserProfiles", "e2e_profile", "Default"))
open(os.path.join(app, "BrowserProfiles", "e2e_profile", "Default", "Preferences"), "w").write('{"e2e": "keep me"}')
bp_hash0 = tree_hash(os.path.join(app, "BrowserProfiles"))


def set_version(v, msg, extra=None):
    s = open(vp, encoding="utf-8").read()
    open(vp, "w", encoding="utf-8").write(re.sub(r'APP_VERSION = "[^"]+"', f'APP_VERSION = "{v}"', s))
    if extra:
        extra()
    g(seed, "add", "-A")
    g(seed, "commit", "-qm", msg)
    g(seed, "push", "-q", "origin", "step1-cent-team")
    return g(seed, "rev-parse", "HEAD")


sha1 = set_version(V1, f"v{V1} (test update)")

# ---------- start vN from source with the folder's own RUN_HARK_MANAGER.bat ----------
ad = os.path.join(data, "Roaming", "HarkBrowserManager")
os.makedirs(ad)
os.makedirs(os.path.join(data, "Local"))
json.dump({"managed_profiles": [], "telegram_enabled": False, "phone_link": True, "phone_link_type": "ngrok", "ngrok_domain": DOMAIN,
           "usage_monitor": False, "update_check": True, "minimize_to_tray": False, "start_with_windows": False,
           "restore_last_view": False}, open(os.path.join(ad, "settings.json"), "w"))
keyring.set_password(KR, "ngrok_authtoken", TOKEN)
ENV = dict(os.environ, APPDATA=os.path.join(data, "Roaming"), LOCALAPPDATA=os.path.join(data, "Local"),
           HBM_QSETTINGS_INI=os.path.join(data, "mv.ini"), HBM_INSTANCE=INST, HBM_BRIDGE_PORT="47994", HBM_KEYRING_SERVICE=KR,
           HBM_MUTE_SOUND="1", HBM_SELFTEST_OUT=probe, HBM_SELFTEST_WATCH="1", HBM_NGROK_EXE=STUB, NGROK_STUB_MODE="ok",
           NGROK_STUB_PUBLIC_PORT=str(PUB), NGROK_STUB_STATS=os.path.join(OUT, "stub_stats.json"),
           HBM_NGROK_VERIFY_BASE=f"http://127.0.0.1:{PUB}", HBM_UPDATE_FIRST_S="3")
# the bat's output goes to a FILE: pythonw started by "start" inherits the bat's handles, so a pipe would never close
bat_log = os.path.join(OUT, "run_bat.log")
with open(bat_log, "w", encoding="utf-8") as bl:
    rb = subprocess.run(["cmd", "/c", os.path.join(app, "RUN_HARK_MANAGER.bat")], cwd=app, env=ENV, stdin=subprocess.DEVNULL,
                        stdout=bl, stderr=subprocess.STDOUT, timeout=300)
rb.stdout = open(bat_log, encoding="utf-8", errors="replace").read()
RUNPY = os.path.normcase(os.path.join(app, "run.py"))


def mgrs():
    out = []
    for x in psutil.process_iter(["pid", "cmdline", "cwd", "exe"]):
        try:
            cl = x.info["cmdline"] or []
            if any(os.path.normcase(c) == RUNPY for c in cl):
                out.append({"pid": x.info["pid"], "cmdline": cl, "cwd": x.info["cwd"], "exe": x.info["exe"]})
        except Exception:
            pass
    return out


def pids():
    return sorted(m["pid"] for m in mgrs())


def states():
    try:
        return [json.loads(x) for x in open(os.path.join(probe, "states.jsonl"), encoding="utf-8")]
    except (OSError, ValueError):
        return []


def wait_state(pred, s, since=0):
    t = time.time() + s
    while time.time() < t:
        for r in states()[since:]:
            if pred(r):
                return r
        time.sleep(0.5)
    return None


def applog():
    try:
        return open(os.path.join(ad, "app.log"), encoding="utf-8", errors="replace").read()
    except OSError:
        return ""


def ulog():
    try:
        return open(os.path.join(data, "Local", "HarkBrowserManager", "update", "update.log"), encoding="utf-8", errors="replace").read()
    except OSError:
        return ""


def pin():
    import win32crypt
    pj = json.load(open(os.path.join(ad, "phone_link.json")))
    return win32crypt.CryptUnprotectData(base64.b64decode(pj["pin"].split(":", 1)[1]), None, None, None, 0)[1].decode()


def no_build_output():
    bad = [os.path.join(app, d) for d in ("dist", "build") if os.path.exists(os.path.join(app, d))]
    for root, dirs, files in os.walk(app):
        dirs[:] = [d for d in dirs if d != ".git"]
        bad += [os.path.join(root, f) for f in files if f.lower().endswith((".exe", ".spec"))]
    return bad


time.sleep(3)
m0 = mgrs()
check(f"v{V0} started from source by RUN_HARK_MANAGER.bat (pythonw.exe run.py in the folder, no console)",
      rb.returncode == 0 and len(m0) == 1 and os.path.basename(m0[0]["cmdline"][0]).lower() == "pythonw.exe"
      and os.path.normcase(m0[0]["cwd"]) == os.path.normcase(app), (rb.returncode, rb.stdout[-300:], m0))
r = wait_state(lambda x: (x.get("phone") or {}).get("state") == "live", 120)
check("Phone Link live on the fixed link", r is not None and r["phone"]["url"] == f"https://{DOMAIN}", (r or {}).get("phone"))
r = wait_state(lambda x: (x.get("update") or {}).get("available"), 90)
check(f"the GitHub check finds v{V1}; source run -> mode source, steps Pull / Install / Restart",
      r is not None and r["update"]["latest"] == V1 and r["update"].get("mode") == "source"
      and r["update"].get("steps") == ["Pull", "Install", "Restart"], r)
PIN0 = pin()
pids0 = pids()
time.sleep(2)

from playwright.sync_api import sync_playwright   # noqa: E402


def follow(page, until, t_s, prefix):
    """Watches the progress card until until(title, ver) is true. -> (titles, steps lists, shots)"""
    seen, steps_seen, shots, t_end = [], [], {}, time.time() + t_s
    while time.time() < t_end:
        try:
            vis = page.locator("#updP").is_visible()
            title = page.locator("#updPT").inner_text(timeout=1000) if vis else ""
            ver = page.locator("#ver").inner_text(timeout=1000)
            lis = page.locator("#updSteps li").all_inner_texts() if vis else []
            pm = page.locator("#updPM").inner_text(timeout=1000) if vis else ""
            err = vis and page.locator("#updP.err").count() > 0
        except Exception:
            title, ver, lis, pm, err = "", "", [], "", False
        if title and (not seen or seen[-1] != title):
            seen.append(title)
            log("phone:", title, "|", lis, "|", pm)
        if lis and (not steps_seen or steps_seen[-1] != lis):
            steps_seen.append(lis)
        for key in ("pulling", "installing", "building", "restarting", "Updated", "failed"):
            if key in title and key not in shots:
                shots[key] = os.path.join(SHOTS, f"{prefix}_{len(shots) + 1}_{key}.png")
                page.screenshot(path=shots[key])
        if until(title, ver, err):
            break
        page.wait_for_timeout(300)
    return seen, steps_seen, shots


with sync_playwright() as p:
    br = p.chromium.launch(headless=True)
    ctx = br.new_context(**p.devices["Pixel 7"], locale="en-US")
    page = ctx.new_page()
    page.goto(f"http://127.0.0.1:{PUB}/", wait_until="domcontentloaded", timeout=30000)
    if page.locator("#visit").count():
        page.click("#visit")
    page.wait_for_selector("#login:not([hidden])", timeout=20000)
    page.fill("#pin", PIN0)
    page.wait_for_selector("#app:not([hidden])", timeout=20000)
    page.wait_for_selector("#upd:not([hidden])", timeout=30000)
    page.wait_for_function("() => document.getElementById('updMode').textContent.length > 0", timeout=15000)
    banner, bmode = page.locator("#updT").inner_text(), page.locator("#updMode").inner_text()
    page.screenshot(path=os.path.join(SHOTS, "phone_s1_banner_source_mode.png"))
    check(f"phone banner: 'New update available: v{V1}' + 'Source mode: sync + restart, no build · Pull / Install / Restart'",
          banner == f"New update available: v{V1}" and bmode == "Source mode: sync + restart, no build · Pull / Install / Restart", (banner, bmode))
    dialogs = []
    page.on("dialog", lambda d: (dialogs.append(d.message), d.accept()))
    page.click("#updB")
    seen, steps_seen, shots = follow(page, lambda t, v, e: v == f"v{V1}" or e, 600, "phone_s2")
    page.wait_for_timeout(1500)
    page.screenshot(path=os.path.join(SHOTS, "phone_s3_after_update.png"))
    check("phone confirm (source mode): no EXE build, reconnects by itself", dialogs and "no EXE build" in dialogs[0]
          and "reconnects by itself" in dialogs[0] and "builds it" not in dialogs[0], dialogs)
    order = [k for k in ("pulling", "installing", "building", "restarting") if any(k in t for t in seen)]
    check("phone progress: 'Updating… pulling / installing / restarting' in that order, never 'building'",
          order == ["pulling", "installing", "restarting"], seen)
    check("phone progress shows the steps Pull / Install / Restart (no Build) with the mode line",
          steps_seen and all(s == ["Pull", "Install", "Restart"] for s in steps_seen), steps_seen)
    ver = page.locator("#ver").inner_text()
    check(f"phone reconnected on the same link by itself and shows v{V1}", ver == f"v{V1}" and page.url.startswith(f"http://127.0.0.1:{PUB}"),
          (ver, page.url, seen[-3:]))
    time.sleep(2)
    m1 = mgrs()
    check("the new Manager runs from source exactly like RUN_HARK_MANAGER.bat started the old one (same pythonw, run.py, folder)",
          len(m1) == 1 and not set(pids()) & set(pids0) and [os.path.normcase(c) for c in m1[0]["cmdline"]]
          == [os.path.normcase(c) for c in m0[0]["cmdline"]] and os.path.normcase(m1[0]["cwd"]) == os.path.normcase(app), (m0, m1))
    check("no build: no dist\\, build\\, .spec or EXE in the folder", not no_build_output(), no_build_output())
    lg, ul = applog(), ulog()
    check("app.log: Update now (source, no build) and the new version marked it done",
          f"update: Update now -> v{V1} (source, no build" in lg and f"update: done, v{V0} -> v{V1}" in lg,
          [x for x in lg.splitlines() if "update" in x][-10:])
    check("update.log: pulling, installing, compile check, closing, restarting, UPDATE DONE; no building, no build.bat",
          all(f"STATE {s}" in ul for s in ("pulling", "installing", "closing", "restarting")) and "STATE building" not in ul
          and "build.bat" not in ul and "compileall" in ul and "UPDATE DONE" in ul, ul[-700:])
    check(f"the folder is on v{V1} (fast-forward) + restore point", g(app, "rev-parse", "HEAD") == sha1
          and "backup/before-update-" in g(app, "branch", "--list", "backup/*"))
    check("BrowserProfiles\\ untouched and the PIN unchanged", tree_hash(os.path.join(app, "BrowserProfiles")) == bp_hash0 and pin() == PIN0)
    r = wait_state(lambda x: (x.get("phone") or {}).get("state") == "live" and (x.get("update") or {}).get("current") == V1, 60)
    check("Phone Link came back on the same fixed link", r is not None and r["phone"]["url"] == f"https://{DOMAIN}", (r or {}).get("phone"))

    # ---------- 3 failure A: syntax error -> stops before closing ----------
    def add_broken():
        open(os.path.join(seed, "hark_manager", "hbm31_e2e_broken.py"), "w").write("def oops(:\n    pass\n")
    set_version(V2, f"v{V2} (SYNTAX ERROR, test)", add_broken)
    pids_a = pids()
    page.evaluate("() => post('/api/update/check', {})")
    page.wait_for_function(f"() => !document.getElementById('upd').hidden && document.getElementById('updT').textContent.includes('{V2}')",
                           timeout=90000)
    page.click("#updB")
    seen, _, shots_a = follow(page, lambda t, v, e: e, 300, "phone_s4_syntax")
    page.wait_for_timeout(1500)
    page.screenshot(path=os.path.join(SHOTS, "phone_s4_syntax_failed.png"), full_page=True)
    et, em = page.locator("#updPT").inner_text(), page.locator("#updMsg").inner_text()
    tail = page.locator("#updLog").inner_text() if page.locator("#updLog").is_visible() else ""
    check("failure A (syntax error): phone 'Update failed' + 'Python error' + log tail naming the file",
          et == "Update failed" and "Python error" in em and "hbm31_e2e_broken.py" in tail, (et, em, tail[-300:]))
    time.sleep(2)
    check(f"failure A: v{V1} keeps running (same pid, never closed), source back on v{V1}",
          pids() == pids_a and g(app, "rev-parse", "HEAD") == sha1 and "STATE closing" not in ulog().split("=" * 70)[-1],
          (pids_a, pids(), g(app, "log", "--oneline", "-1")))
    page.click("#updClose")

    # ---------- 4 failure B: crash at start-up -> rollback + the old version started again ----------
    def crash():
        os.remove(os.path.join(seed, "hark_manager", "hbm31_e2e_broken.py"))
        ap = os.path.join(seed, "hark_manager", "app.py")
        with open(ap, "a", encoding="utf-8") as f:
            f.write('\nraise RuntimeError("HBM31 e2e: broken start-up")\n')
    set_version(V3, f"v{V3} (CRASHES AT START, test)", crash)
    pids_b = pids()
    since = len(states())
    page.evaluate("() => post('/api/update/check', {})")
    page.wait_for_function(f"() => !document.getElementById('upd').hidden && document.getElementById('updT').textContent.includes('{V3}')",
                           timeout=90000)
    page.click("#updB")
    seen, _, shots_b = follow(page, lambda t, v, e: e, 600, "phone_s5_crash")
    page.wait_for_timeout(1500)
    page.screenshot(path=os.path.join(SHOTS, "phone_s5_crash_failed.png"), full_page=True)
    et, em = page.locator("#updPT").inner_text(), page.locator("#updMsg").inner_text()
    tail = page.locator("#updLog").inner_text() if page.locator("#updLog").is_visible() else ""
    check("failure B (crash at start-up): phone 'Update failed', 'didn't start' + 'old version was started again', traceback in the tail",
          et == "Update failed" and "didn't start" in em and "started again" in em and "HBM31 e2e: broken start-up" in tail,
          (seen, et, em, tail[-400:]))
    check("failure B: the progress went through restarting (the Manager really was closed)", any("restarting" in t for t in seen), seen)
    time.sleep(3)
    mb = mgrs()
    r = wait_state(lambda x: (x.get("update") or {}).get("current") == V1 and (x.get("update") or {}).get("state") == "error"
                   and x.get("notice") == "Update failed: see Settings", 60, since)
    check(f"failure B: source back on v{V1}, v{V1} started again from source (new pid, same launch), PC notice 'Update failed'",
          g(app, "rev-parse", "HEAD") == sha1 and len(mb) == 1 and mb[0]["pid"] not in pids_b
          and [os.path.normcase(c) for c in mb[0]["cmdline"]] == [os.path.normcase(c) for c in m0[0]["cmdline"]] and r is not None,
          (g(app, "log", "--oneline", "-1"), pids_b, mb, r))
    r = wait_state(lambda x: (x.get("phone") or {}).get("state") == "live", 60, since)
    page.reload(wait_until="domcontentloaded")
    page.wait_for_selector("#app:not([hidden])", timeout=30000)
    page.wait_for_timeout(2000)
    check(f"failure B: the phone is back on the same link with v{V1}", page.locator("#ver").inner_text() == f"v{V1}"
          and r is not None and r["phone"]["url"] == f"https://{DOMAIN}", (page.locator("#ver").inner_text(), (r or {}).get("phone")))
    check("still no build output after all three updates", not no_build_output(), no_build_output())
    br.close()

# ---------- cleanup ----------
try:
    with open(r"\\.\pipe\HarkBrowserManager-" + INST, "wb", buffering=0) as f:
        f.write(b"quit")
except OSError as e:
    log("pipe", e)
t = time.time() + 40
while pids() and time.time() < t:
    time.sleep(0.5)
left = pids()
for pid in left:
    try:
        psutil.Process(pid).kill()
    except Exception:
        pass
check("cleanup: the test Manager quits", not left, left)
try:
    keyring.delete_password(KR, "ngrok_authtoken")
except Exception:
    pass
for f in sorted(os.listdir(probe)):
    if f.startswith("pc_") and f.endswith(".png"):
        shutil.copy2(os.path.join(probe, f), os.path.join(SHOTS, f))
print("SHOTS", sorted(os.listdir(SHOTS)))
n = lambda k: sum(1 for _, s in res if s == k)
print(f"SUMMARY {n('PASS')} PASS / {n('FAIL')} FAIL / {n('NOT RUN')} NOT RUN", flush=True)
