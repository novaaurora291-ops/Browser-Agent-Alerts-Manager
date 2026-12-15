"""v1.0.36 VPN fallback with a REAL Cent + the REAL bridge, fully isolated (profiles under D:\\hbm37_test, ports 4816x; never
the user's profiles / port 47823). Browsec's real broken state cannot be reproduced, so a test "Browsec" (named so the
bridge treats it as Browsec) holds the proxy with a PAC to tests/vpn_auth_proxy.py (407 proxy auth like Browsec), and
that proxy is switched to 'down' = "Browsec connected but no internet".
The fallback VPN is:
  SIM  a stand-in with Planet VPN's store key (= the same id hipncndjamdcmphkgngojegjblibadbe), Planet VPN's screen
       screens (privacy screen with two ticked data boxes + Agree and Continue, main screen "Germany - Free / Not
       Protected / Connect to VPN", free location list, a full-screen Premium offer after connecting) and the
       Manager's REAL patch (vpn_fallback._patch -> hbm_auto.js); Connect sets fixed_servers to a second, working test proxy
  REAL the real Planet VPN from the Chrome Web Store, through vpn_fallback.ensure_package (download + unpack + patch);
       needs Planet VPN's own servers - reported, not faked, when they cannot be reached
Chain (the bridge commands the Manager sends, in its order):
  W0 internet works through the "Browsec" proxy -> real test OK (never a fallback)
  E1 proxy down -> badge 'noinet', real internet test fails (2 tries)        E2 Browsec reconnect -> still fails
  E3 vpn_fallback without Planet VPN loaded -> need_install                    E4 relaunch with bridge + Planet VPN (Manager's list)
  E5 vpn_fallback -> Browsec off, Planet VPN on, privacy boxes unticked + Agree by hbm_auto, Browsec's NL picked
  E6 real internet test OK, vpnState on + ext 'Planet VPN'                     E7 Back to Browsec -> Browsec on, Planet VPN off
  R1 real Planet VPN package: store id kept, loads in Cent; R2 its popup auto-connect (needs its servers)
usage: python tests/vpn_fallback_e2e.py [code_root]"""
import json, os, re, shutil, subprocess, sys, time, urllib.request
import websocket

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
CENT = os.environ.get("HBM_TEST_CENT") or r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
BASE = os.environ.get("HBM_E2E_DIR") or r"D:\hbm37_test\e2e"
PX, CTRL, MGR, DBG, PX2, CTRL2 = 48161, 48162, 48163, 48164, 48165, 48167
assert "hbm37_test" in BASE or os.environ.get("HBM_E2E_DIR"), "isolated test dir only"
from hark_manager import config, vpn_fallback as vf   # noqa: E402
R, NR = [], []
def check(name, ok, info=""):
    R.append(bool(ok)); print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"[:700]) + ("" if not ok or not info else f"  [{str(info)[:260]}]"), flush=True)
def not_run(name, why):
    NR.append(name); print(f"NOT RUN {name}  -> {why}", flush=True)

BROWSEC_BG = """
const PAC = "const globalReturn=\\"nl\\";function FindProxyForURL(url,host){ if (host=='127.0.0.1'||host=='localhost') return 'DIRECT'; return 'PROXY 127.0.0.1:%d'; }";
chrome.proxy.settings.set({ scope: "regular", value: { mode: "pac_script", pacScript: { data: PAC } } });
chrome.webRequest.onAuthRequired.addListener(d => ({ authCredentials: { username: "hbmtest", password: "secret" } }), { urls: ["<all_urls>"] }, ["blocking"]);
""" % PX
PLANET_BG = """
chrome.webRequest.onAuthRequired.addListener(d => ({ authCredentials: { username: "hbmtest", password: "secret" } }), { urls: ["<all_urls>"] }, ["blocking"]);
chrome.runtime.onMessage.addListener((m, s, send) => {
  if (m && m.connect) chrome.proxy.settings.set({ scope: "regular", value: { mode: "fixed_servers", rules: { singleProxy: { scheme: "http", host: "127.0.0.1", port: %d }, bypassList: ["127.0.0.1"] } } }).then(() => send({ ok: true }));
  return true;
});
""" % PX2
# Planet VPN's screens as hbm_auto.js sees them (texts from the real Planet VPN 3.12.1 popup, seen on the test PC)
PLANET_POPUP_JS = r"""
const app = document.getElementById("app");
const S = { loc: "Germany - Free", state: "off", offer: true };
const FREE = ["Netherlands - Free", "Germany - Free", "USA New York - Free", "USA Portland - Free", "United Kingdom - Free", "France - Free"];
async function render() {
  const st = await chrome.storage.local.get(["agreed"]);
  if (!st.agreed) {
    app.innerHTML = '<h2>Your privacy is important</h2><label><input type="checkbox" checked> Non-personal data</label>' +
      '<label><input type="checkbox" checked> Personal data</label><p>Ads for free users</p><button id="ag">Agree and Continue</button>';
    document.getElementById("ag").onclick = async () => {
      const boxes = Array.from(document.querySelectorAll("input[type=checkbox]")).map(x => x.checked);
      await chrome.storage.local.set({ agreed: true, optional_boxes_at_agree: boxes }); render();
    };
    return;
  }
  const prot = S.state === "on";
  app.innerHTML = '<div>' + S.loc + '</div><div>Your location:</div><div>' + (prot ? 'Protected' : (S.state === 'busy' ? 'Connecting' : 'Not Protected')) + '</div>' +
    (S.state === "off" ? '<button id="c">Connect to VPN</button>' : S.state === "busy" ? '<button id="x">Cancel</button>' : '<button id="d">Disconnect</button>') +
    '<a>More options with PREMIUM</a><div>Available locations</div>' + FREE.map((n, i) => '<div class="loc" data-i="' + i + '"><div>' + n + '</div></div>').join("") +
    '<a>Get Premium</a>' +
    (S.offer && prot ? '<div id="ov" style="position:fixed;left:0;top:0;width:100%;height:100%;background:#fff"><button id="xo"></button><h1>Get Premium -70% offer</h1><a>Get Premium</a></div>' : '');
  const go = async () => { S.state = "busy"; render(); await new Promise(r => setTimeout(r, 1500));
                           await chrome.runtime.sendMessage({ connect: S.loc }); S.state = "on"; render(); };
  if (document.getElementById("c")) document.getElementById("c").onclick = go;
  document.querySelectorAll(".loc").forEach(el => el.onclick = () => { S.loc = FREE[+el.dataset.i]; go(); });
  if (document.getElementById("xo")) document.getElementById("xo").onclick = () => { S.offer = false; render(); };
}
render();
"""

def mode(m, ctrl=CTRL): return urllib.request.urlopen(f"http://127.0.0.1:{ctrl}/mode?m={m}", timeout=5).read().decode()
def targets(): return json.loads(urllib.request.urlopen(f"http://127.0.0.1:{DBG}/json/list", timeout=5).read())
N = [0]
def call(ws, method, params=None):
    N[0] += 1; ws.send(json.dumps({"id": N[0], "method": method, "params": params or {}}))
    while True:
        m = json.loads(ws.recv())
        if m.get("id") == N[0]: return m.get("result", m)
def page_ws(match):
    for t in targets():
        if t["type"] == "page" and match in t["url"]: return websocket.create_connection(t["webSocketDebuggerUrl"], timeout=200, suppress_origin=True)
def bridge_ws(ext_id):
    for _ in range(60):
        for t in targets():
            if t["type"] == "service_worker" and t["url"] == f"chrome-extension://{ext_id}/sw.js":
                return websocket.create_connection(t["webSocketDebuggerUrl"], timeout=200, suppress_origin=True)
        pg = page_ws("")
        if pg:
            try: call(pg, "ServiceWorker.enable"); call(pg, "ServiceWorker.startWorker", {"scopeURL": f"chrome-extension://{ext_id}/"})
            except Exception: pass
        time.sleep(0.5)
    raise RuntimeError("bridge worker not found")
def ev(ext_id, expr):
    ws = bridge_ws(ext_id)
    try:
        r = call(ws, "Runtime.evaluate", {"expression": expr, "awaitPromise": True, "returnByValue": True})
        return r.get("result", {}).get("value", r)
    finally: ws.close()
def launch(prof, exts, url="about:blank"):
    # the Manager's launch: ONE --load-extension with every folder (chrome.launch_managed with a list)
    return subprocess.Popen([CENT, "--user-data-dir=" + prof, f"--remote-debugging-port={DBG}", "--no-first-run", "--no-default-browser-check",
                             "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding", "--silent-debugger-extension-api",
                             "--disable-features=DisableLoadExtensionCommandLineSwitch", "--load-extension=" + ",".join(exts), url])
def kill(prof):
    import psutil
    for x in psutil.process_iter(["name", "cmdline"]):
        try:
            if (x.info["name"] or "").lower() == "chrome.exe" and prof.lower() in " ".join(x.info["cmdline"] or []).lower(): x.kill()
        except Exception: pass
    time.sleep(3)
def bridge_id():
    for _ in range(30):
        for t in targets():
            m = re.match(r"chrome-extension://([a-p]{32})/sw\.js", t["url"])
            if m: return m.group(1)
        time.sleep(0.5)
    print("   no bridge worker; targets:", [(t["type"], t["url"][:90]) for t in targets()], flush=True)
def exts(bid):
    return ev(bid, "chrome.management.getAll().then(a=>a.filter(x=>x.permissions.includes('proxy')).map(x=>({id:x.id,name:x.name,en:x.enabled})))")
def make_bridge(run):
    bridge = os.path.join(run, "bridge"); shutil.copytree(os.path.join(ROOT, "extension"), bridge)
    for f in ("sw.js", "content.js", "manifest.json"):
        fp = os.path.join(bridge, f); s = open(fp, encoding="utf-8").read()
        open(fp, "w", encoding="utf-8").write(s.replace("127.0.0.1:47823", f"127.0.0.1:{MGR}").replace("127\\.0\\.0\\.1:47823", f"127\\.0\\.0\\.1:{MGR}"))
    assert "47823" not in open(os.path.join(bridge, "sw.js"), encoding="utf-8").read()
    return bridge
def make_browsec(run):
    d = os.path.join(run, "browsec_test"); os.makedirs(d)
    json.dump({"manifest_version": 3, "name": "Browsec VPN (HBM test stand-in)", "version": "1.0", "permissions": ["proxy", "webRequest", "webRequestAuthProvider"],
               "host_permissions": ["<all_urls>"], "background": {"service_worker": "bg.js"}}, open(os.path.join(d, "manifest.json"), "w"))
    open(os.path.join(d, "bg.js"), "w").write(BROWSEC_BG)
    return d
def make_planet_sim(run, key):
    d = os.path.join(run, "planet_sim"); os.makedirs(d)
    json.dump({"manifest_version": 3, "name": "Free VPN for Chrome & Ad blocker - Planet VPN Proxy", "version": "5.16.0", "key": key,
               "permissions": ["proxy", "webRequest", "webRequestAuthProvider", "storage", "management", "tabs"], "host_permissions": ["<all_urls>"],
               "background": {"service_worker": "bg.js"}, "action": {"default_popup": "popup.html"}}, open(os.path.join(d, "manifest.json"), "w"))
    open(os.path.join(d, "bg.js"), "w").write(PLANET_BG)
    open(os.path.join(d, "popup.html"), "w").write('<!doctype html><html><head><meta charset="UTF-8"/><title>PlanetVPN</title></head><body><div id="app"></div><script type="module" src="./popup.js"></script></body></html>')
    open(os.path.join(d, "popup.js"), "w").write(PLANET_POPUP_JS)
    vf._patch(d)                       # the Manager's real patch: hbm_auto.js into the popup
    return d
def hark_tab():
    pg = page_ws("about:blank") or page_ws("")
    call(pg, "Page.navigate", {"url": "https://hark.com/"}); time.sleep(9)

def main():
    run = os.path.join(BASE, time.strftime("run_%H%M%S")); os.makedirs(run)
    config.TOOL_DIR = os.path.join(BASE, "tool")      # the package lands in the test folder, never the real tool folder
    bridge = make_bridge(run); browsec = make_browsec(run)
    pkg, perr = vf.ensure_package()
    key = json.load(open(os.path.join(pkg, "manifest.json")))["key"] if pkg else None
    check("R0 real Planet VPN package from the Chrome Web Store: unpacked + patched, store key kept", bool(pkg) and vf.package_ready(pkg), perr or pkg)
    planet = make_planet_sim(run, key) if key else None
    px = subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "vpn_auth_proxy.py"), str(PX), str(CTRL), os.path.join(run, "proxy.jsonl")])
    px2 = subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "vpn_auth_proxy.py"), str(PX2), str(CTRL2), os.path.join(run, "proxy2.jsonl")])
    time.sleep(2)
    prof = os.path.join(run, "prof")
    try:
        launch(prof, [browsec, bridge]); time.sleep(7)
        bid = bridge_id(); hark_tab()
        nt = ev(bid, "vpnNetTest(2)")
        v = ev(bid, "vpnState(true)")
        check("W0 internet works through 'Browsec' -> real test OK at the first try, badge on (no fallback)", nt.get("ok") and len(nt["tries"]) == 1 and v.get("state") == "on" and "Browsec" in (v.get("ext") or ""), [nt, v])
        mode("down")
        v = ev(bid, "vpnState(true)")
        check("E1 proxy down -> 'noinet' (Browsec 'connected' but nothing loads)", v.get("state") == "noinet", v)
        t0 = time.time(); nt = ev(bid, "vpnNetTest(2)")
        check("E1 real internet test fails after 2 tries ~10 s apart", not nt.get("ok") and len(nt["tries"]) == 2 and time.time() - t0 >= 9, [nt, round(time.time() - t0, 1)])
        rc = ev(bid, "vpnReconnect()"); time.sleep(2)
        nt = ev(bid, "vpnNetTest(1)")
        check("E2 Browsec reconnect (off/on) ran, still no internet", rc.get("ok") and not nt.get("ok"), [rc, nt])
        fb = ev(bid, "vpnFallback({country:'NL'})")
        check("E3 vpn_fallback with Planet VPN not loaded -> need_install, nothing turned off", fb.get("need_install") and any(x["en"] for x in exts(bid) if "Browsec" in x["name"]), fb)
        if not planet:
            not_run("E4-E7", "no Planet VPN key (package download failed)")
        kill(prof)
        if not planet:
            return
        launch(prof, [browsec, bridge, planet], "https://hark.com/"); time.sleep(10)
        bid = bridge_id(); ex = exts(bid)
        u = [x for x in ex if x["id"] == vf.PLANET_ID]
        check("E4 relaunched with the Manager's list: Planet VPN (store id) loaded + enabled, Browsec still there", u and u[0]["en"] and any("Browsec" in x["name"] for x in ex), ex)
        t0 = time.time()
        fb = ev(bid, "vpnFallback({country:'NL', timeout_ms: 90000})")
        ex = exts(bid)
        check("E5 Browsec turned off, Planet VPN on", any(x["id"] == vf.PLANET_ID and x["en"] for x in ex) and not any("Browsec" in x["name"] and x["en"] for x in ex), ex)
        check("E5 hbm_auto: privacy boxes unticked + Agree, Netherlands (Browsec's country) picked -> connected NL",
              fb.get("ok") and fb.get("country") == "NL" and any("privacy" in s for s in fb.get("steps", [])) and any("connected" in s for s in fb.get("steps", [])), fb)
        print("   steps:", fb.get("steps"), round(time.time() - t0, 1), "s")
        check("E5 both optional data boxes were unticked before Agree", any("unticked 2" in s for s in fb.get("steps", [])), fb.get("steps"))
        tabs = ev(bid, "chrome.tabs.query({}).then(t=>t.map(x=>x.url))")
        check("E5 Planet VPN's popup tab closed again", not any(vf.PLANET_ID in (u or "") for u in tabs), tabs)
        nt = ev(bid, "vpnNetTest(2)")
        v = ev(bid, "vpnState(true)")
        check("E6 internet back: real test OK, badge on + ext 'Planet VPN' + a country", nt.get("ok") and v.get("state") == "on" and v.get("ext") == "Planet VPN" and re.fullmatch(r"[A-Z]{2}", v.get("country") or ""), [nt, v])
        used = sum(1 for l in open(os.path.join(run, "proxy2.jsonl")) if '"MODE"' not in l)
        check("E6 traffic really goes through the fallback proxy", used > 3, used)
        bk = ev(bid, "vpnBack()")
        ex = exts(bid); v = ev(bid, "vpnState(true)")
        check("E7 Back to Browsec: Planet VPN off, Browsec on, its (still dead) proxy back -> noinet", bk.get("ok") and not any(x["id"] == vf.PLANET_ID and x["en"] for x in ex)
              and any("Browsec" in x["name"] and x["en"] for x in ex) and v.get("state") == "noinet", [bk, ex, v])
        mode("normal")
        pg = page_ws("hark.com")
        if pg: call(pg, "Page.navigate", {"url": "https://hark.com/"}); time.sleep(8)   # the tab still shows the error page
        v = ev(bid, "vpnState(true)")
        check("E7 Browsec's proxy works again -> on (Browsec)", v.get("state") == "on" and "Browsec" in (v.get("ext") or ""), v)
    finally:
        try: mode("normal")
        except Exception: pass
        kill(prof)
    # ---- the REAL Planet VPN ----
    if not pkg:
        not_run("R1/R2 real Planet VPN", perr); px.kill(); px2.kill(); return
    prof2 = os.path.join(run, "prof_real")
    try:
        launch(prof2, [bridge, pkg]); time.sleep(10)
        bid = bridge_id(); ex = exts(bid)
        check("R1 real Planet VPN (unpacked store CRX) loads in Cent with its store id, enabled", any(x["id"] == vf.PLANET_ID and x["en"] for x in ex), ex)
        hark_tab()
        fb = ev(bid, "vpnFallback({country:'NL', timeout_ms: 100000})")
        print("   real steps:", fb.get("steps"))
        if fb.get("ok"):
            nt = ev(bid, "vpnNetTest(2)"); v = ev(bid, "vpnState(true)")
            check("R2 REAL Planet VPN auto-connected by hbm_auto (privacy boxes unticked, NL picked) + internet OK + badge 'Planet VPN' + exit country NL",
                  nt.get("ok") and v.get("ext") == "Planet VPN" and fb.get("country") == "NL" and v.get("country") == "NL", [fb, nt, v])
            fb2 = ev(bid, "vpnBack()")
            fb3 = ev(bid, "vpnFallback({country:'FR', timeout_ms: 100000})")
            v = ev(bid, "vpnState(true)")
            check("R3 REAL Planet VPN second run (already set up), Browsec country FR -> France, exit FR", fb3.get("ok") and fb3.get("country") == "FR" and v.get("country") == "FR", [fb2, fb3, v])
            fb4 = ev(bid, "vpnBack()")
            fb5 = ev(bid, "vpnFallback({country:'PK', timeout_ms: 100000})")
            v = ev(bid, "vpnState(true)")
            check("R4 REAL Planet VPN, Browsec country not free on Planet (PK) -> US", fb5.get("ok") and fb5.get("country") == "US" and v.get("country") == "US", [fb5, v])
        elif re.search(r"timeout on (loading|start)", fb.get("err") or ""):
            not_run("R2 real Planet VPN connect", f"Planet VPN's popup never loaded its servers here: {fb.get('err')}")
        else:
            check("R2 REAL Planet VPN auto-connect", False, fb)
    finally:
        kill(prof2); px.kill(); px2.kill()

if __name__ == "__main__":
    try:
        main()
    finally:
        print(f"SUMMARY {sum(R)}/{len(R)} PASS, {len(NR)} NOT RUN: {NR}")
    sys.exit(0 if all(R) else 1)
