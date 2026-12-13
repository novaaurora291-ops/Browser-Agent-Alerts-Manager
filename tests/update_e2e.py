"""v1.0.29 Update-from-phone E2E on Windows, fully isolated (nothing of the user's: own bare GitHub stand-in, own clone,
own EXE, own APPDATA / LOCALAPPDATA / pipe hbm29_up / bridge port 47993 / keyring HBM29_E2E_UP; fixed link = the fake
ngrok agent on 127.0.0.1:48012).

  origin.git (bare, branch step1-cent-team)  <- seed commits: v1.0.29 (this code), then v1.0.30, then v1.0.31 + broken build
  app\\  = the user's layout: a clone of origin with HarkBrowserManager.exe (built by its build.bat) next to BrowserProfiles\\

  1 the v1.0.29 EXE runs with Phone Link ON (Fixed link); GitHub (origin) gets v1.0.30
  2 the Manager's check finds it: PC notice + the phone (Playwright Pixel 7) shows "New update available: v1.0.30-getnote"
  3 phone: Update now -> confirm -> progress "Updating… pulling / installing / building / restarting" -> the Manager closes,
    the detached updater puts the new EXE in app\\ (old one kept as .exe.old), starts it -> the phone reconnects on the
    same link and reloads into v1.0.30. BrowserProfiles\\ and the PIN / settings untouched
  4 failure: origin gets v1.0.31 with a broken build.bat -> Update now -> "Update failed" + log tail on the phone and PC;
    the v1.0.30 Manager keeps running (same pid), the EXE is unchanged, the source is back on v1.0.30
usage: python update_e2e.py <code_src_dir> <out_dir> <stub_ngrok_exe>"""
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")
SRC, OUT, STUB = sys.argv[1:4]
PUB = 48012
INST = "hbm29_up"
KR = "HBM29_E2E_UP"
TOKEN = "2e2eUPDATEfakeTOKENabcdefghijklmnop_0123456789"
DOMAIN = "hbm-upd-29.ngrok-free.app"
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


def md5(p):
    return hashlib.md5(open(p, "rb").read()).hexdigest()


def tree_hash(d):
    h = hashlib.md5()
    for root, _, files in sorted(os.walk(d)):
        for fn in sorted(files):
            p = os.path.join(root, fn)
            h.update(p.encode() + open(p, "rb").read())
    return h.hexdigest()


shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
SHOTS = os.path.join(OUT, "shots")
os.makedirs(SHOTS)
bare, seed, app = (os.path.join(OUT, x) for x in ("origin.git", "seed", "app"))
data = os.path.join(OUT, "data")
probe = os.path.join(OUT, "probe")

# ---------- 0 GitHub stand-in + the user's folder ----------
g(OUT, "init", "-q", "--bare", "-b", "step1-cent-team", bare)
shutil.copytree(SRC, seed, ignore=shutil.ignore_patterns(".git", "__pycache__", "cloudflared.exe", "ngrok.exe", "build", "dist"))
if os.path.exists(os.path.join(seed, ".git")):     # never let git act on a repo outside this test folder
    sys.exit("seed has a .git: refusing to run")
g(seed, "init", "-q", "-b", "step1-cent-team")
if os.path.normcase(os.path.abspath(g(seed, "rev-parse", "--absolute-git-dir"))) != os.path.normcase(os.path.join(seed, ".git")):
    sys.exit("seed's git dir is not its own: refusing to run")
for k, v in (("user.email", "e2e@test"), ("user.name", "e2e"), ("core.autocrlf", "true")):
    g(seed, "config", k, v)
g(seed, "add", "-A")
g(seed, "commit", "-q", "-m", "v1.0.29-getnote (test base)")
g(seed, "remote", "add", "origin", bare)
g(seed, "push", "-q", "origin", "step1-cent-team")
g(OUT, "clone", "-q", "-b", "step1-cent-team", bare, app)
log("building the v1.0.29 EXE in app\\ (build.bat)")
b = subprocess.run(["cmd", "/c", "build.bat"], cwd=app, env=dict(os.environ, HBM_NOPAUSE="1"), capture_output=True, text=True,
                   encoding="utf-8", errors="replace")
built = os.path.join(app, "dist", "HarkBrowserManager.exe")
check("base: build.bat builds dist\\HarkBrowserManager.exe (default output unchanged)", b.returncode == 0 and os.path.isfile(built),
      b.stdout[-600:] + b.stderr[-300:])
EXE = os.path.join(app, "HarkBrowserManager.exe")
shutil.copy2(built, EXE)
shutil.rmtree(os.path.join(app, "dist"), ignore_errors=True)
os.makedirs(os.path.join(app, "BrowserProfiles", "e2e_profile", "Default"))
open(os.path.join(app, "BrowserProfiles", "e2e_profile", "Default", "Preferences"), "w").write('{"e2e": "keep me"}')
bp_hash0 = tree_hash(os.path.join(app, "BrowserProfiles"))
exe_md5_29 = md5(EXE)
check("user layout: app\\HarkBrowserManager.exe next to app\\BrowserProfiles (the EXE's folder is the GitHub clone)",
      os.path.isdir(os.path.join(app, ".git")) and os.path.isfile(EXE), app)

# ---------- 1 GitHub gets v1.0.30 ----------
vp = os.path.join(seed, "hark_manager", "version.py")
s = open(vp, encoding="utf-8").read()
open(vp, "w", encoding="utf-8").write(s.replace('APP_VERSION = "1.0.29-getnote"', 'APP_VERSION = "1.0.30-getnote"'))
g(seed, "commit", "-qam", "v1.0.30-getnote (test update)")
g(seed, "push", "-q", "origin", "step1-cent-team")
sha30 = g(seed, "rev-parse", "HEAD")

# ---------- start the v1.0.29 EXE ----------
ad = os.path.join(data, "Roaming", "HarkBrowserManager")
os.makedirs(ad)
os.makedirs(os.path.join(data, "Local"))
json.dump({"managed_profiles": [], "telegram_enabled": False, "phone_link": True, "phone_link_type": "ngrok", "ngrok_domain": DOMAIN,
           "usage_monitor": False, "update_check": True, "minimize_to_tray": False, "start_with_windows": False,
           "restore_last_view": False}, open(os.path.join(ad, "settings.json"), "w"))
keyring.set_password(KR, "ngrok_authtoken", TOKEN)
ENV = dict(os.environ, APPDATA=os.path.join(data, "Roaming"), LOCALAPPDATA=os.path.join(data, "Local"),
           HBM_QSETTINGS_INI=os.path.join(data, "mv.ini"), HBM_INSTANCE=INST, HBM_BRIDGE_PORT="47993", HBM_KEYRING_SERVICE=KR,
           HBM_MUTE_SOUND="1", HBM_SELFTEST_OUT=probe, HBM_SELFTEST_WATCH="1", HBM_NGROK_EXE=STUB, NGROK_STUB_MODE="ok",
           NGROK_STUB_PUBLIC_PORT=str(PUB), NGROK_STUB_STATS=os.path.join(OUT, "stub_stats.json"),
           HBM_NGROK_VERIFY_BASE=f"http://127.0.0.1:{PUB}", HBM_UPDATE_FIRST_S="3")
proc = subprocess.Popen([EXE], cwd=app, env=ENV, creationflags=0x00000008 | 0x00000200)


def states():
    try:
        return [json.loads(x) for x in open(os.path.join(probe, "states.jsonl"), encoding="utf-8")]
    except (OSError, ValueError):
        return []


def wait_state(pred, s):
    t = time.time() + s
    while time.time() < t:
        for r in states():
            if pred(r):
                return r
        time.sleep(0.5)
    return None


def mgr_pids():
    out = []
    for x in psutil.process_iter(["pid", "exe", "ppid"]):
        try:
            if (x.info["exe"] or "").lower() == EXE.lower():
                out.append(x.info["pid"])
        except Exception:
            pass
    return out


def applog():
    try:
        return open(os.path.join(ad, "app.log"), encoding="utf-8", errors="replace").read()
    except OSError:
        return ""


def pin():
    import win32crypt
    pj = json.load(open(os.path.join(ad, "phone_link.json")))
    return win32crypt.CryptUnprotectData(base64.b64decode(pj["pin"].split(":", 1)[1]), None, None, None, 0)[1].decode()


r = wait_state(lambda x: (x.get("phone") or {}).get("state") == "live", 120)
check("v1.0.29 EXE running, Phone Link live on the fixed link", r is not None and r["phone"]["url"] == f"https://{DOMAIN}", (r or {}).get("phone"))
r = wait_state(lambda x: (x.get("update") or {}).get("available"), 90)
check("the Manager's GitHub check finds v1.0.30-getnote (PC notice '⬆ Update: v1.0.30')",
      r is not None and r["update"]["latest"] == "1.0.30-getnote" and r.get("notice") == "⬆ Update: v1.0.30", r)
PIN0 = pin()
pids29 = mgr_pids()
time.sleep(2)

from playwright.sync_api import sync_playwright   # noqa: E402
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
    banner = page.locator("#updT").inner_text()
    page.screenshot(path=os.path.join(SHOTS, "phone_1_update_banner.png"))
    check("phone: 'New update available: v1.0.30-getnote' with Update now", banner == "New update available: v1.0.30-getnote"
          and page.locator("#updB").is_visible(), banner)
    dialogs = []

    def on_dialog(d):
        dialogs.append(d.message)
        d.accept() if len(dialogs) > 1 else d.dismiss()      # 1st: Cancel (nothing may start), then OK
    page.on("dialog", on_dialog)
    page.click("#updB")
    page.wait_for_timeout(2500)
    st_after_cancel = (states()[-1].get("update") or {}).get("state")
    check("phone: Update now asks to confirm first; Cancel starts nothing", len(dialogs) == 1 and "v1.0.30-getnote" in dialogs[0]
          and st_after_cancel in ("idle", None) and not page.locator("#updP").is_visible(), (dialogs, st_after_cancel))
    page.click("#updB")
    seen, shots, t_end = [], {}, time.time() + 1200
    reloaded = False
    while time.time() < t_end:
        try:
            title = page.locator("#updPT").inner_text(timeout=1000) if page.locator("#updP").is_visible() else ""
            ver = page.locator("#ver").inner_text(timeout=1000)
        except Exception:
            title, ver = "", ""
        if title and (not seen or seen[-1] != title):
            seen.append(title)
            log("phone:", title, "|", page.locator("#updMsg").inner_text() if page.locator("#updP").is_visible() else "")
        for key in ("pulling", "installing", "building", "restarting", "Updated"):
            if key in title and key not in shots:
                shots[key] = os.path.join(SHOTS, f"phone_2_{len(shots) + 1}_{key}.png")
                page.screenshot(path=shots[key])
        if ver == "v1.0.30-getnote":
            reloaded = True
            break
        page.wait_for_timeout(400)
    page.wait_for_timeout(1500)
    page.screenshot(path=os.path.join(SHOTS, "phone_3_after_update_v1.0.30.png"))
    check("phone: confirm text names the version and says the page reconnects", len(dialogs) == 2 and "reconnects by itself" in dialogs[1], dialogs)
    order = [k for k in ("pulling", "installing", "building", "restarting") if any(k in t for t in seen)]
    check("phone: progress 'Updating… pulling / installing / building / restarting' in that order",
          order == ["pulling", "installing", "building", "restarting"], seen)
    check("phone: reconnected on the same link by itself and reloaded into v1.0.30-getnote", reloaded, (seen[-3:], page.url))
    ups = [x.get("update") for x in states() if x.get("update")]
    pids30 = mgr_pids()
    lg = applog()
    check("the new EXE runs from the same place (new pid), the old one is gone", pids30 and not set(pids30) & set(pids29), (pids29, pids30))
    check("app.log: the update ran outside the EXE and the new version marked it done",
          "update: Update now -> v1.0.30-getnote (exe" in lg and "update: done, v1.0.29-getnote -> v1.0.30-getnote" in lg
          and "started v1.0.30-getnote" in lg, [l for l in lg.splitlines() if "update" in l][-12:])
    check("app\\HarkBrowserManager.exe replaced, the old one kept as .exe.old", md5(EXE) != exe_md5_29
          and md5(EXE + ".old") == exe_md5_29, (md5(EXE), exe_md5_29))
    check("the GitHub folder is on v1.0.30 (fast-forward), restore point branch made", g(app, "rev-parse", "HEAD") == sha30
          and "backup/before-update-" in g(app, "branch", "--list", "backup/*"), g(app, "log", "--oneline", "-3"))
    check("BrowserProfiles\\ untouched and the phone PIN unchanged", tree_hash(os.path.join(app, "BrowserProfiles")) == bp_hash0
          and pin() == PIN0)
    r = wait_state(lambda x: (x.get("phone") or {}).get("state") == "live" and (x.get("update") or {}).get("current") == "1.0.30-getnote", 60)
    check("Phone Link came back on the same fixed link after the restart", r is not None and r["phone"]["url"] == f"https://{DOMAIN}",
          (r or {}).get("phone"))
    ulog = open(os.path.join(data, "Local", "HarkBrowserManager", "update", "update.log"), encoding="utf-8", errors="replace").read()
    check("update.log (LOCALAPPDATA\\…\\update) has every step", all(f"STATE {s}" in ulog for s in ("pulling", "installing", "building", "closing", "restarting"))
          and "UPDATE DONE" in ulog, ulog[-500:])

    # ---------- 4 failure: broken build ----------
    s = open(vp, encoding="utf-8").read()
    open(vp, "w", encoding="utf-8").write(s.replace('APP_VERSION = "1.0.30-getnote"', 'APP_VERSION = "1.0.31-getnote"'))
    bb = os.path.join(seed, "build.bat")
    t = open(bb, encoding="utf-8").read()
    open(bb, "w", encoding="utf-8").write(t.replace('--add-data "extension;extension" ^', '--add-data "missing_e2e_folder;x" ^\n  --add-data "extension;extension" ^', 1))
    g(seed, "commit", "-qam", "v1.0.31-getnote (BROKEN build, test)")
    g(seed, "push", "-q", "origin", "step1-cent-team")
    pids_before = mgr_pids()
    exe_md5_30 = md5(EXE)
    page.evaluate("() => post('/api/update/check', {})")
    page.wait_for_selector("#upd:not([hidden])", timeout=60000)
    page.wait_for_function("() => document.getElementById('updT').textContent.includes('1.0.31')", timeout=60000)
    check("phone: Check now -> 'New update available: v1.0.31-getnote'", "1.0.31-getnote" in page.locator("#updT").inner_text())
    page.click("#updB")
    t_end = time.time() + 900
    while time.time() < t_end:
        if page.locator("#updP.err").count() and page.locator("#updP.err").is_visible():
            break
        page.wait_for_timeout(500)
    page.wait_for_timeout(1500)
    page.screenshot(path=os.path.join(SHOTS, "phone_4_update_failed.png"), full_page=True)
    et = page.locator("#updPT").inner_text()
    em = page.locator("#updMsg").inner_text()
    tail = page.locator("#updLog").inner_text() if page.locator("#updLog").is_visible() else ""
    check("phone: 'Update failed' + the reason + the log tail", et == "Update failed" and "build.bat failed" in em and len(tail) > 50, (et, em, tail[-300:]))
    time.sleep(3)
    check("failure: the v1.0.30 Manager keeps running (same pid), the EXE unchanged", mgr_pids() == pids_before and md5(EXE) == exe_md5_30,
          (pids_before, mgr_pids()))
    check("failure: the source went back to v1.0.30", g(app, "rev-parse", "HEAD") == sha30, g(app, "log", "--oneline", "-2"))
    page.reload(wait_until="domcontentloaded")
    page.wait_for_selector("#app:not([hidden])", timeout=20000)
    page.wait_for_timeout(2000)
    check("failure: the phone still talks to v1.0.30", page.locator("#ver").inner_text() == "v1.0.30-getnote", page.locator("#ver").inner_text())
    r = wait_state(lambda x: (x.get("update") or {}).get("state") == "error" and "build.bat failed" in (x.get("update") or {}).get("msg", "")
                   and x.get("notice") == "Update failed: see Settings", 30)
    check("failure: the PC shows it too (notice 'Update failed: see Settings')", r is not None and r.get("notice") == "Update failed: see Settings", r)
    br.close()

# ---------- cleanup ----------
try:
    with open(r"\\.\pipe\HarkBrowserManager-" + INST, "wb", buffering=0) as f:
        f.write(b"quit")
except OSError as e:
    log("pipe", e)
t = time.time() + 40
while mgr_pids() and time.time() < t:
    time.sleep(0.5)
left = mgr_pids()
for pid in left:
    try:
        psutil.Process(pid).kill()
    except Exception:
        pass
check("cleanup: the test Manager quits; no test EXE left", not left, left)
keyring.delete_password(KR, "ngrok_authtoken")
for f in sorted(os.listdir(probe)):
    if f.startswith("pc_") and f.endswith(".png"):
        shutil.copy2(os.path.join(probe, f), os.path.join(SHOTS, f))
print("SHOTS", sorted(os.listdir(SHOTS)))
n = lambda k: sum(1 for _, s in res if s == k)
print(f"SUMMARY {n('PASS')} PASS / {n('FAIL')} FAIL / {n('NOT RUN')} NOT RUN", flush=True)
