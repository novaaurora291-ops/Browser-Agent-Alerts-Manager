"""v1.0.30 regression E2E (real Cent, a COPY of a signed-in test profile; nothing of the user's): the Multi-View 'bot'
command (it turns on the lime voice mic + the running bot in a tile's Hark chat) must reach the bridge.

Root cause of "no lime mic in any tile" (v1.0.28 / v1.0.29, bridge 1.0.30): the bridge keeps a /castwait long poll
open (Phone Link live view). The Manager woke that poll whenever a command was queued and handed the command to it,
but sw.js castWait() never ran r.commands, so the command was taken and lost. core.sync_bot remembered it as sent and
never sent it again -> chrome.storage hbm_bot stayed false -> content.js hid the mic.

  python bot_castwait_e2e.py <bridge_code_root> <ext_code_root> <out> [<upgrade_ext_code_root>]
    bridge_code_root: whose hark_manager/bridge.py serves the bridge (isolated port 47995)
    ext_code_root:    whose extension/ is loaded in the profile copy first (--load-extension, like the Manager)
    upgrade_ext_code_root: then its files replace the running copy and the bridge gets 'reload_ext' (the Manager's
                      update path); the mic must be there again and the extension enabled on the new version.
Checks: the 'bot' command queued while the bridge's long poll waits ends up in chrome.storage (hbm_bot = true) and
the lime mic (#hbm-vnote, shadow .mic) is visible above Hark's composer in the real hark.com chat."""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")
CODE, EXTROOT, OUT = sys.argv[1:4]
UPG = sys.argv[4] if len(sys.argv) > 4 else ""
PORT, CDP = 47995, 9396
TAG, TOKEN = "bc30", "bc30-token-0123456789abcdef"
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
SRCPROF = r"D:\hbm_ume\fixed7\profiles\umb001"           # approved signed-in test profile: only read
os.makedirs(OUT, exist_ok=True)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
os.environ["HBM_BRIDGE_PORT"] = str(PORT)
os.environ["HBM_KEYRING_SERVICE"] = "HBM30_E2E_BOT"
sys.path.insert(0, CODE)
import psutil       # noqa: E402
import websocket    # noqa: E402
from hark_manager.bridge import Bridge   # noqa: E402

PROF = os.path.join(OUT, "prof")
EXT = os.path.join(PROF, "_hbm_bridge")
res = []


def check(n, ok, ev="", status=None):
    st = status or ("PASS" if ok else "FAIL")
    res.append((n, st))
    print(f"{st} {n} :: {str(ev)[:700]}", flush=True)
    with open(os.path.join(OUT, "checks.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"status": st, "check": n, "ev": str(ev)[:3000]}, ensure_ascii=False) + "\n")


def put_ext(root):
    """The bridge copy the Manager writes (config.ensure_profile_extension): port stamped, tag.json with the token."""
    src = os.path.join(root, "extension")
    os.makedirs(EXT, exist_ok=True)
    for fn in os.listdir(src):
        data = open(os.path.join(src, fn), "rb").read()
        if fn in ("sw.js", "manifest.json"):
            data = data.replace(b"47823", str(PORT).encode())
        open(os.path.join(EXT, fn), "wb").write(data)
    json.dump({"tag": TAG, "token": TOKEN}, open(os.path.join(EXT, "tag.json"), "w"))
    return json.load(open(os.path.join(src, "manifest.json")))["version"]


def ours():
    out = []
    for p in psutil.process_iter(["name", "cmdline"]):
        try:
            if (p.info["name"] or "").lower() == "chrome.exe" and PROF.lower() in " ".join(p.info["cmdline"] or []).lower():
                out.append(p)
        except Exception:
            pass
    return out


def targets():
    try:
        return json.load(urllib.request.urlopen(f"http://127.0.0.1:{CDP}/json/list", timeout=5))
    except Exception:
        return []


def ev(ws_url, expr):
    ws = websocket.create_connection(ws_url, timeout=15, suppress_origin=True)
    try:
        ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"expression": expr, "awaitPromise": True, "returnByValue": True}}))
        while True:
            m = json.loads(ws.recv())
            if m.get("id") == 1:
                return ((m.get("result") or {}).get("result") or {}).get("value")
    finally:
        ws.close()


def ext_sw():
    for t in targets():
        if t.get("type") == "service_worker" and t.get("url", "").startswith("chrome-extension://") and t["url"].endswith("/sw.js"):
            try:
                if ev(t["webSocketDebuggerUrl"], "chrome.runtime.getManifest().name") == "Hark Browser Manager Bridge":
                    return t
            except Exception:
                pass
    return None


def hark_page():
    for t in targets():
        if t.get("type") == "page" and t.get("url", "").startswith("https://hark.com/"):
            return t
    return None


MIC_JS = r"""(() => { const h = document.getElementById('hbm-vnote'); const ta = document.querySelector('textarea[data-testid=chat-input]');
  if (!h) return JSON.stringify({host: false, composer: !!ta, path: location.pathname});
  const m = h.shadowRoot && h.shadowRoot.querySelector('.mic'); const r = m ? m.getBoundingClientRect() : {};
  return JSON.stringify({host: true, display: h.style.display, state: h.getAttribute('data-state'), mic: !!m && !m.hidden && r.width > 10 && r.height > 10,
                         micBox: [Math.round(r.left||0), Math.round(r.top||0), Math.round(r.width||0)], composer: !!ta, path: location.pathname}); })()"""


def mic():
    pg = hark_page()
    if not pg:
        return {"page": None}
    try:
        return json.loads(ev(pg["webSocketDebuggerUrl"], MIC_JS) or "{}")
    except Exception as e:
        return {"err": repr(e)}


def wait(fn, s, step=0.5):
    t = time.time() + s
    v = None
    while time.time() < t:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return v


def prefs_record():
    try:
        st = json.load(open(os.path.join(PROF, "Default", "Preferences"), encoding="utf-8"))["extensions"]["settings"]
    except Exception as e:
        return {"err": repr(e)}
    for k, v in st.items():
        if os.path.normcase((v.get("path") or "")) == os.path.normcase(EXT):
            return {"id": k, "location": v.get("location"), "state": v.get("state"), "disable_reasons": v.get("disable_reasons"),
                    "granted": (v.get("granted_permissions") or {}).get("api")}
    return {}


# ---------- setup: fresh profile copy, bridge, Cent ----------
for p in ours():
    p.kill()
shutil.rmtree(PROF, ignore_errors=True)
subprocess.run(["robocopy", SRCPROF, PROF, "/E", "/XD", "Cache", "Code Cache", "GPUCache", "CacheStorage", "_hbm_bridge",
                "/NFL", "/NDL", "/NJH", "/NJS", "/NP"], capture_output=True)
v0 = put_ext(EXTROOT)
br = Bridge()
br.set_tokens({TAG: TOKEN})
br.start()
reports = []


def drain():
    while True:
        try:
            reports.append(br.inbox.get(timeout=1))
        except Exception:
            if br.server is None:
                return


threading.Thread(target=drain, daemon=True).start()
args = [CENT, f"--user-data-dir={PROF}", "--no-first-run", "--no-default-browser-check", f"--remote-debugging-port={CDP}",
        "--remote-allow-origins=*", "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
        "--silent-debugger-extension-api", f"--load-extension={EXT}", "https://hark.com/chat"]
subprocess.Popen(args, creationflags=0x00000008 | 0x00000200)
r = wait(lambda: [x for x in reports if x.get("ver")], 60)
check(f"bridge {v0} (from {os.path.basename(os.path.normpath(EXTROOT))}) reports to the bridge server of "
      f"{os.path.basename(os.path.normpath(CODE))}", bool(r), [(x.get("ver"), x.get("build")) for x in reports[-2:]])
sw = wait(ext_sw, 30)
ev(sw["webSocketDebuggerUrl"], "chrome.storage.local.set({hbm_bot: false}).then(() => 'ok')")
pg = wait(lambda: hark_page() if mic().get("composer") else None, 60)
check("the real hark.com chat has Hark's composer (textarea[data-testid=chat-input])", bool(pg), mic())
m0 = wait(lambda: (lambda m: m if m.get("host") is False or m.get("display") == "none" else None)(mic()), 15)
check("before the Multi-View 'bot' command: no lime mic (hbm_bot false)", bool(m0), mic())


def bot_flag():
    try:
        return ev(ext_sw()["webSocketDebuggerUrl"], "chrome.storage.local.get('hbm_bot').then(v => !!v.hbm_bot)")
    except Exception:
        return None


def bot_and_mic(label, s=25):
    # the command goes in while the bridge's /castwait long poll is waiting (it always is), as core.sync_bot does it
    time.sleep(3)
    br.queue_command(TAG, {"type": "bot", "on": True})
    t0 = time.time()
    on = wait(lambda: bot_flag() is True, s)
    m = wait(lambda: (lambda x: x if x.get("mic") and x.get("display") == "block" else None)(mic()), 10 if on else 1)
    left = br.commands.get(TAG)
    check(f"{label}: the queued 'bot' command reaches the bridge (chrome.storage hbm_bot = true)", bool(on),
          {"after_s": round(time.time() - t0, 1), "still queued": left, "taken": br.taken.get(TAG)})
    check(f"{label}: the lime mic is visible above Hark's composer in the tile's chat", bool(m), m or mic())
    pgt = hark_page()
    if pgt:
        try:
            import base64
            ws = websocket.create_connection(pgt["webSocketDebuggerUrl"], timeout=15, suppress_origin=True)
            ws.send(json.dumps({"id": 2, "method": "Page.captureScreenshot", "params": {"format": "png"}}))
            while True:
                x = json.loads(ws.recv())
                if x.get("id") == 2:
                    break
            ws.close()
            open(os.path.join(OUT, f"chat_{label.replace(' ', '_').replace('/', '_')}.png"), "wb").write(base64.b64decode(x["result"]["data"]))
        except Exception as e:
            print("shot", e)
    return bool(on and m)


bot_and_mic(f"bridge {v0}")
check(f"extension enabled in Preferences ({v0})", (lambda r_: r_ and not r_.get("disable_reasons"))(prefs_record()), prefs_record())

if UPG:
    # ---------- the Manager's update path: new files in place, reload_ext, mic there again ----------
    ev(ext_sw()["webSocketDebuggerUrl"], "chrome.storage.local.set({hbm_bot: false}).then(() => 'ok')")
    v1 = put_ext(UPG)
    n0 = len(reports)
    time.sleep(2)
    br.queue_command(TAG, {"type": "reload_ext"})
    r = wait(lambda: [x for x in reports[n0:] if x.get("ver") == v1], 60)
    check(f"upgrade: the running bridge {v0} takes 'reload_ext' and comes back as {v1} (no user click)", bool(r),
          [(x.get("ver"), x.get("build")) for x in reports[-3:]])
    sw2 = wait(ext_sw, 30)
    check(f"upgrade: extension enabled on {v1} (service worker running, chrome.debugger available)",
          bool(sw2) and ev(sw2["webSocketDebuggerUrl"], "chrome.runtime.getManifest().version + ' ' + typeof chrome.debugger") == f"{v1} object",
          sw2 and ev(sw2["webSocketDebuggerUrl"], "chrome.runtime.getManifest().version + ' ' + typeof chrome.debugger"))
    bot_and_mic(f"after upgrade to {v1}")
    rb = [x for x in reports if x.get("ver") == v1 and "bot" in x]
    check(f"upgrade: bridge {v1} reports the flag it really has (bot)", bool(rb) and rb[-1]["bot"] is True, [x.get("bot") for x in rb[-3:]])

# ---------- cleanup ----------
try:
    v = json.load(urllib.request.urlopen(f"http://127.0.0.1:{CDP}/json/version", timeout=5))
    w = websocket.create_connection(v["webSocketDebuggerUrl"], timeout=10, suppress_origin=True)
    w.send(json.dumps({"id": 1, "method": "Browser.close"}))
    time.sleep(2)
except Exception:
    pass
wait(lambda: not ours(), 20)
for p in ours():
    p.kill()
check(f"extension still enabled in Preferences after the browser closed", (lambda r_: r_ and not r_.get("disable_reasons"))(prefs_record()), prefs_record())
br.stop()
n = lambda k: sum(1 for _, s in res if s == k)
print(f"SUMMARY {n('PASS')} PASS / {n('FAIL')} FAIL", flush=True)
