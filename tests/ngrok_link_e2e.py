"""v1.0.29 Fixed phone link E2E on Windows with a FAKE ngrok agent (tests/ngrok_stub.py built as ngrok.exe; no ngrok
account exists for tests, so the real agent with a real token is NOT RUN). Each case runs the real Manager from source,
fully isolated (own APPDATA / LOCALAPPDATA / pipe / bridge port 47992 / keyring service HBM29_E2E), Phone Link ON with
Link type "Fixed link (ngrok)", and reads what the PC shows (startup_probe HBM_SELFTEST_WATCH: states.jsonl + pictures).

  ok          live on https://<domain>, checked through the public endpoint (/healthz = this server); phone (Playwright
              Pixel 7) sees ngrok's warning page ONCE, then the page; reload / expired cookie: no warning (service worker
              header); Manager restart -> same link, the phone reloads straight in (session kept); token never in a file
  badtoken    ERR_NGROK_105 -> "ngrok refused the authtoken", then "Use Quick link instead" pressed -> Quick link live
  inuse       ERR_NGROK_334 every time -> retried 3x, then "already online somewhere else"
  inuse_once  334 on the first start only (old agent still closing after a restart) -> retried -> live
  offline     no internet -> "Can't reach ngrok: no internet"
  oldflag     an agent without --url -> started again with --domain -> live
  notyours    ERR_NGROK_320 -> "This domain is not on your ngrok account"
usage: python ngrok_link_e2e.py <code_root> <out_dir> <stub_ngrok_exe> <cloudflared_exe> [cases]"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")
CODE, OUT, STUB, CF = sys.argv[1:5]
CASES = (sys.argv[5].split(",") if len(sys.argv) > 5 else ["ok", "badtoken", "inuse", "inuse_once", "offline", "oldflag", "notyours"])
DOMAIN = "hbm-e2e-29.ngrok-free.app"
PUB = 48011
INST = "hbm29_ng"
KR = "HBM29_E2E"
TOKEN = "2e2eFAKEtokenNOTREALabcdefghijklmnop_0123456789XYZ"
os.makedirs(OUT, exist_ok=True)
import keyring   # noqa: E402
import psutil    # noqa: E402

res = []
LOGF = os.path.join(OUT, "checks.jsonl")


def check(n, ok, ev="", status=None):
    st = status or ("PASS" if ok else "FAIL")
    res.append((n, st))
    print(f"{st} {n} :: {str(ev)[:700]}", flush=True)
    with open(LOGF, "a", encoding="utf-8") as f:
        f.write(json.dumps({"status": st, "check": n, "ev": str(ev)[:3000]}, ensure_ascii=False) + "\n")


def stubs():
    out = []
    for x in psutil.process_iter(["pid", "exe"]):
        try:
            if (x.info["exe"] or "").lower() == STUB.lower():
                out.append(x.info["pid"])
        except Exception:
            pass
    return out


def cfs(tool):
    out = []
    for x in psutil.process_iter(["pid", "exe"]):
        try:
            if (x.info["exe"] or "").lower().startswith(tool.lower()) and "cloudflared" in (x.info["exe"] or "").lower():
                out.append(x.info["pid"])
        except Exception:
            pass
    return out


PYW = sys.executable.replace("python.exe", "pythonw.exe")


class Run:
    def __init__(self, case, mode, extra=None, base=None):
        self.case, self.mode = case, mode
        self.dir = base or os.path.join(OUT, case)
        self.probe = os.path.join(self.dir, "probe")
        self.extra = extra or {}
        self.proc = None

    def setup(self):
        shutil.rmtree(self.dir, ignore_errors=True)
        ad = os.path.join(self.dir, "Roaming", "HarkBrowserManager")
        os.makedirs(ad)
        os.makedirs(os.path.join(self.dir, "Local"))
        json.dump({"managed_profiles": [], "telegram_enabled": False, "phone_link": True, "phone_link_type": "ngrok",
                   "ngrok_domain": "https://" + DOMAIN.upper() + "/", "usage_monitor": False, "update_check": False,
                   "minimize_to_tray": False, "start_with_windows": False, "restore_last_view": False},
                  open(os.path.join(ad, "settings.json"), "w"))

    def env(self):
        e = dict(os.environ, APPDATA=os.path.join(self.dir, "Roaming"), LOCALAPPDATA=os.path.join(self.dir, "Local"),
                 HBM_QSETTINGS_INI=os.path.join(self.dir, "mv.ini"), HBM_INSTANCE=INST, HBM_BRIDGE_PORT="47992",
                 HBM_KEYRING_SERVICE=KR, HBM_MUTE_SOUND="1", HBM_SELFTEST_OUT=self.probe, HBM_SELFTEST_WATCH="1",
                 HBM_NGROK_EXE=STUB, NGROK_STUB_MODE=self.mode, NGROK_STUB_PUBLIC_PORT=str(PUB),
                 NGROK_STUB_STATS=os.path.join(self.dir, "stub_stats.json"), HBM_NGROK_VERIFY_BASE=f"http://127.0.0.1:{PUB}",
                 HBM_NGROK_URL_WAIT="12")
        e.update(self.extra)
        return e

    def start(self):
        self.t0 = time.time()
        self.proc = subprocess.Popen([PYW, os.path.join(CODE, "run.py")], cwd=CODE, env=self.env())

    def states(self):
        try:
            return [json.loads(x) for x in open(os.path.join(self.probe, "states.jsonl"), encoding="utf-8")]
        except OSError:
            return []

    def wait(self, pred, s):
        t = time.time() + s
        while time.time() < t:
            for r in self.states():
                if pred(r):
                    return r
            time.sleep(0.4)
        return None

    def quit(self):
        try:
            with open(r"\\.\pipe\HarkBrowserManager-" + INST, "wb", buffering=0) as f:
                f.write(b"quit")
        except OSError:
            pass
        try:
            self.proc.wait(40)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        time.sleep(1.5)
        return self.proc.returncode

    def applog(self):
        try:
            return open(os.path.join(self.dir, "Roaming", "HarkBrowserManager", "app.log"), encoding="utf-8", errors="replace").read()
        except OSError:
            return ""


def phone_live(r):
    return (r.get("phone") or {}).get("state") == "live"


def phone_err(r):
    return (r.get("phone") or {}).get("state") == "error"


def leaks(d):
    hits = []
    for root, _, files in os.walk(d):
        for fn in files:
            p = os.path.join(root, fn)
            try:
                if TOKEN.encode() in open(p, "rb").read():
                    hits.append(p)
            except OSError:
                pass
    return hits


keyring.set_password(KR, "ngrok_authtoken", TOKEN)
check("e2e token saved in the ISOLATED Credential Manager service (not HarkBrowserManager)",
      keyring.get_password(KR, "ngrok_authtoken") == TOKEN, KR)
if os.path.isfile(CF) and not os.path.isfile(os.path.join(CODE, "cloudflared.exe")):
    shutil.copy2(CF, os.path.join(CODE, "cloudflared.exe"))      # the Quick-link fallback (code copy = TOOL_DIR)

for case in CASES:
    print(f"===== {case}", flush=True)
    mode = case
    extra = {"HBM_SELFTEST_CLICK_QUICK": "1"} if case == "badtoken" else {}
    R = Run(case, mode, extra)
    R.setup()
    R.start()
    if case in ("ok", "inuse_once", "oldflag"):
        r = R.wait(phone_live, 90)
        st = R.states()
        url = (r or {}).get("phone", {}).get("url")
        check(f"[{case}] Phone Link live on the fixed link https://{DOMAIN} (pasted 'https://DOMAIN/' normalized)",
              r is not None and url == f"https://{DOMAIN}" and r["phone"]["link"] == "ngrok", [x.get("phone") for x in st][-4:])
        lg = R.applog()
        check(f"[{case}] the link was checked through the public endpoint (/healthz answered this Manager)",
              "fixed link checked from this PC" in lg and not (r or {}).get("phone", {}).get("warn"),
              [l for l in lg.splitlines() if "ngrok" in l or "fixed link" in l][-8:])
        if case == "inuse_once":
            check("[inuse_once] ERR_NGROK_334 on the first start -> retried, then live", "ERR_NGROK_334: the domain is still online" in lg
                  and "retry 1/3" in lg, [l for l in lg.splitlines() if "334" in l or "retry" in l][-4:])
        if case == "oldflag":
            check("[oldflag] an agent without --url -> started again with --domain", "starting it again with --domain" in lg
                  and "ngrok http --domain=…" in lg, [l for l in lg.splitlines() if "flag" in l or "ngrok http" in l][-4:])
        if case == "ok":
            check("[ok] the agent was started as 'ngrok http --url=… <port>' with our own config (no token on the command line)",
                  "ngrok http --url=…" in lg and TOKEN not in lg, [l for l in lg.splitlines() if "ngrok pid" in l][-2:])
            cfgp = os.path.join(R.dir, "Local", "HarkBrowserManager", "ngrok", "hbm-ngrok.yml")
            cfg = open(cfgp, encoding="utf-8").read() if os.path.isfile(cfgp) else ""
            check("[ok] our agent config: inspector on a free 127.0.0.1 port, no token in it", "web_addr: 127.0.0.1:" in cfg and TOKEN not in cfg, cfg)
            for _ in range(20):
                if os.path.isfile(os.path.join(R.probe, "pc_phone_live_ngrok.png")):
                    break
                time.sleep(0.5)
            pngs = sorted(f for f in os.listdir(R.probe) if f.endswith(".png"))
            check("[ok] PC picture of Settings > Phone Link while live", "pc_phone_live_ngrok.png" in pngs, pngs)
            # ---- the phone ----
            from playwright.sync_api import sync_playwright
            pin = None
            try:
                import base64
                import win32crypt
                pj = json.load(open(os.path.join(R.dir, "Roaming", "HarkBrowserManager", "phone_link.json")))
                pin = win32crypt.CryptUnprotectData(base64.b64decode(pj["pin"].split(":", 1)[1]), None, None, None, 0)[1].decode()
            except Exception as e:
                check("[ok] read the test PIN", False, repr(e))
            stats = os.path.join(R.dir, "stub_stats.json")
            S = lambda: json.load(open(stats)) if os.path.isfile(stats) else {}
            with sync_playwright() as p:
                br = p.chromium.launch(headless=True)
                ctx = br.new_context(**p.devices["Pixel 7"], locale="en-US")
                page = ctx.new_page()
                page.goto(f"http://127.0.0.1:{PUB}/", wait_until="domcontentloaded", timeout=30000)
                warn = page.locator("h1").inner_text(timeout=5000) if page.locator("h1").count() else ""
                page.screenshot(path=os.path.join(R.dir, "phone_01_ngrok_warning_first_visit.png"))
                check("[ok] phone, first visit: ngrok's 'You are about to visit' page (ERR_NGROK_6024), as the dialog says",
                      "You are about to visit" in warn and S().get("warning_pages") == 1, (warn, S()))
                page.click("#visit")
                page.wait_for_selector("#login:not([hidden])", timeout=20000)
                page.fill("#pin", pin or "000000")
                page.wait_for_selector("#app:not([hidden])", timeout=20000)
                page.wait_for_timeout(2500)
                page.screenshot(path=os.path.join(R.dir, "phone_02_fixed_link_signed_in.png"))
                sw = page.evaluate("() => navigator.serviceWorker.getRegistration().then(r => !!(r && r.active))")
                check("[ok] PIN accepted through the fixed link; service worker active", sw is True, sw)
                w0 = S().get("warning_pages")
                page.reload(wait_until="domcontentloaded")
                page.wait_for_selector("#app:not([hidden])", timeout=20000)
                ctx.clear_cookies()
                ctx.add_cookies([])       # 'Visit Site' cookie gone (expired), session cookie gone too
                page.reload(wait_until="domcontentloaded")
                page.wait_for_selector("#login:not([hidden]), #app:not([hidden])", timeout=20000)
                h1 = page.locator("h1").inner_text()
                check("[ok] reloads (even with ngrok's cookie gone): never the warning page again (service worker sends the header)",
                      S().get("warning_pages") == w0 and h1 == "Hark Manager" and S().get("skip_header", 0) > 3, (h1, S()))
                page.fill("#pin", pin or "000000")
                page.wait_for_selector("#app:not([hidden])", timeout=20000)
                hdr = page.evaluate("() => fetch('/api/tiles', {headers: HDR}).then(r => r.status)")
                check("[ok] the page's API calls carry ngrok-skip-browser-warning (HDR) and work", hdr == 200, hdr)
                # ---- Manager restart: same link, phone reconnects without a new QR ----
                rc = R.quit()
                check("[ok] Manager quits cleanly; no ngrok agent left running", rc == 0 and not stubs(), (rc, stubs()))
                os.rename(os.path.join(R.probe, "states.jsonl"), os.path.join(R.probe, "states_run1.jsonl"))
                R.start()
                r2 = R.wait(phone_live, 90)
                check("[ok] after a restart the link is the SAME https://" + DOMAIN, r2 is not None and r2["phone"]["url"] == f"https://{DOMAIN}",
                      (r2 or {}).get("phone"))
                page.reload(wait_until="domcontentloaded")
                page.wait_for_selector("#app:not([hidden]), #login:not([hidden])", timeout=30000)
                page.wait_for_timeout(2000)
                inside = page.evaluate("() => !document.getElementById('app').hidden")
                page.screenshot(path=os.path.join(R.dir, "phone_03_after_restart_same_link.png"))
                check("[ok] the phone (Home-screen shortcut = same URL) opens straight into the page after the restart (session kept)",
                      inside is True, inside)
                br.close()
        rc = R.quit()
        check(f"[{case}] quit: no ngrok agent left", not stubs(), stubs())
    else:
        r = R.wait(phone_err, 90)
        p = (r or {}).get("phone") or {}
        want = {"badtoken": ("token", "ngrok refused the authtoken"), "inuse": ("domain_in_use", "already online somewhere else"),
                "offline": ("network", "no internet"), "notyours": ("domain_not_yours", "not on your ngrok account")}[case]
        check(f"[{case}] clear error on the PC: {want[1]!r}", p.get("kind") == want[0] and want[1] in p.get("error", ""), p)
        time.sleep(1.5)
        pngs = sorted(f for f in os.listdir(R.probe) if f.endswith(".png"))
        check(f"[{case}] PC picture of the error in Settings > Phone Link", f"pc_phone_error_{want[0]}_ngrok.png" in pngs, pngs)
        lg = R.applog()
        if case == "inuse":
            check("[inuse] retried 3 times before giving up (an old agent may still be closing)", lg.count("retry ") >= 3, lg.count("retry "))
        if case == "badtoken":
            r2 = R.wait(lambda x: (x.get("phone") or {}).get("state") == "live" and (x.get("phone") or {}).get("link") == "quick", 90)
            check("[badtoken] 'Use Quick link instead' pressed -> Quick link (cloudflared) live", r2 is not None
                  and "trycloudflare.com" in r2["phone"]["url"], (r2 or {}).get("phone"))
            sj = json.load(open(os.path.join(R.dir, "Roaming", "HarkBrowserManager", "settings.json")))
            check("[badtoken] the choice is saved (phone_link_type quick), the fixed-link settings kept",
                  sj.get("phone_link_type") == "quick" and sj.get("ngrok_domain", "").strip("/").lower().endswith(DOMAIN), {k: sj.get(k) for k in ("phone_link_type", "ngrok_domain")})
            time.sleep(1.5)
        if case == "offline":
            check("[offline] gave up after the wait (12 s in this test), agent stopped", not stubs(), stubs())
        rc = R.quit()
        check(f"[{case}] quit: no ngrok agent / cloudflared left", not stubs() and not cfs(CODE), (stubs(), cfs(CODE)))
    lk = leaks(R.dir)
    check(f"[{case}] the authtoken is in NO file (app.log, settings, config, probe)", not lk, lk)

keyring.delete_password(KR, "ngrok_authtoken")
n_f = sum(1 for _, s in res if s == "FAIL")
print(f"SUMMARY {sum(1 for _, s in res if s == 'PASS')} PASS / {n_f} FAIL / {sum(1 for _, s in res if s == 'NOT RUN')} NOT RUN", flush=True)
