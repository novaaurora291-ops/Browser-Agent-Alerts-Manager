"""v1.0.36 VPN fallback with a REAL Cent + the REAL bridge, fully isolated (profiles under D:\\hbm37_test, ports 4816x; never
the user's profiles / port 47823). Browsec's real broken state cannot be reproduced, so a test "Browsec" (named so the
bridge treats it as Browsec) holds the proxy with a PAC to tests/vpn_auth_proxy.py (407 proxy auth like Browsec), and
that proxy is switched to 'down' = "Browsec connected but no internet".
The fallback VPN is:
  SIM  a stand-in with hide.me's store key (= the same id ohjocgmpmlfahafbipehkhbaacoemojp) and hide.me's own interface as
       hbm_auto.js uses it: background messages "refresh_servers" (fills _servers_list in storage.sync with USA,
       Netherlands, Switzerland) and "connect_proxy" (fixed_servers to _selected_server, connected=true), the popup's
       error marks (label.proxy_toggle / .not_controllable), plus the Manager's REAL patch (vpn_fallback._patch ->
       hbm_auto.js). Its "servers" are a second, working local test proxy without a password (hide.me: SOCKS5, no
       password); "Switzerland" points at a dead port.
  REAL the real hide.me from the Chrome Web Store, through vpn_fallback.ensure_package (download + unpack + patch);
       needs hide.me's own servers - reported, not faked, when they cannot be reached
Chain (the bridge commands the Manager sends, in its order):
  W0 internet works through the "Browsec" proxy -> real test OK (never a fallback)
  E1 proxy down -> badge 'noinet', real internet test fails (2 tries)        E2 Browsec reconnect -> still fails
  E3 vpn_fallback without hide.me loaded -> need_install                    E4 relaunch with bridge + hide.me (Manager's list)
  E5 vpn_fallback -> Browsec off, hide.me on, popup tab in the foreground, Browsec's NL picked, real page load via the
     proxy before "connected", the user's tab active again afterwards
  E6 real internet test OK, vpnState on + ext 'hide.me'                     E7 Back to Browsec -> Browsec on, hide.me off
  R1 real hide.me package: store id kept, loads in Cent; R2 its auto-connect (needs its servers + a network that lets
     SOCKS5 through)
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
HIDEME_BG = """
const S = { get: k => chrome.storage.sync.get(k), set: o => chrome.storage.sync.set(o) };
const LIST = { automatic: { name: "Automatic", host: "127.0.0.1", port: %d, ttl: 60 },
               usa: { name: "USA", host: "127.0.0.1", port: %d, ttl: 60 }, netherlands: { name: "Netherlands", host: "127.0.0.1", port: %d, ttl: 60 },
               switzerland: { name: "Switzerland", host: "127.0.0.1", port: 1, ttl: 60 } };
chrome.runtime.onMessage.addListener((m, s, send) => {
  (async () => {
    if (m && m.type === "refresh_servers") { await S.set({ _servers_list: LIST }); send({ ok: true }); return; }
    if (m && m.type === "connect_proxy") {
      const sel = (await S.get("_selected_server"))._selected_server || LIST.automatic;
      await chrome.proxy.settings.set({ scope: "regular", value: { mode: "fixed_servers", rules: { singleProxy: { scheme: "http", host: sel.host, port: sel.port }, bypassList: ["localhost"] } } });
      await S.set({ connected: true, hbm_connects: ((await S.get("hbm_connects")).hbm_connects || 0) + 1 }); send({ ok: true }); return;
    }
    send(null);
  })();
  return true;
});
""" % (PX2, PX2, PX2)
# hide.me's popup page as far as hbm_auto.js reads it (the real one: jQuery + popup.js module + these marks)
HIDEME_POPUP_HTML = ('<!doctype html><html><head><meta charset="UTF-8"/><title>hide.me Proxy for Chrome</title><script src="jq.js"></script></head>'
                     '<body><div class="main"><section class="connection_status disconnected">Not connected</section>'
                     '<input id="cmn-toggle-1" type="checkbox"/><label class="proxy_toggle" for="cmn-toggle-1"></label>'
                     '<div class="not_controllable" style="display:none">hide.me Proxy cannot work because another extension is controlling your proxy settings.</div></div></body></html>')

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
def make_hideme_sim(run, key):
    d = os.path.join(run, "hideme_sim"); os.makedirs(d)
    json.dump({"manifest_version": 3, "name": "hide.me Proxy", "version": "2.0.1", "key": key,
               "permissions": ["proxy", "storage", "alarms", "privacy"], "host_permissions": ["https://hide.me/*"],
               "background": {"service_worker": "bg.js"}, "action": {"default_popup": "popup.html"}}, open(os.path.join(d, "manifest.json"), "w"))
    open(os.path.join(d, "bg.js"), "w").write(HIDEME_BG)
    open(os.path.join(d, "popup.html"), "w").write(HIDEME_POPUP_HTML)
    open(os.path.join(d, "jq.js"), "w").write("window.jQuery = function () {};")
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
    check("R0 real hide.me package from the Chrome Web Store: unpacked + patched, store key kept", bool(pkg) and vf.package_ready(pkg), perr or pkg)
    hsim = make_hideme_sim(run, key) if key else None
    px = subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "vpn_auth_proxy.py"), str(PX), str(CTRL), os.path.join(run, "proxy.jsonl")])
    px2 = subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "vpn_auth_proxy.py"), str(PX2), str(CTRL2), os.path.join(run, "proxy2.jsonl"), "noauth"])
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
        check("E3 vpn_fallback with hide.me not loaded -> need_install, nothing turned off", fb.get("need_install") and any(x["en"] for x in exts(bid) if "Browsec" in x["name"]), fb)
        if not hsim:
            not_run("E4-E7", "no hide.me key (package download failed)")
        kill(prof)
        if not hsim:
            return
        launch(prof, [browsec, bridge, hsim], "https://hark.com/"); time.sleep(10)
        bid = bridge_id(); ex = exts(bid)
        u = [x for x in ex if x["id"] == vf.HIDEME_ID]
        check("E4 relaunched with the Manager's list: hide.me (store id) loaded + enabled, Browsec still there", u and u[0]["en"] and any("Browsec" in x["name"] for x in ex), ex)
        t0 = time.time()
        fb = ev(bid, "vpnFallback({country:'NL', timeout_ms: 90000})")
        ex = exts(bid)
        check("E5 Browsec turned off, hide.me on", any(x["id"] == vf.HIDEME_ID and x["en"] for x in ex) and not any("Browsec" in x["name"] and x["en"] for x in ex), ex)
        st = fb.get("steps", [])
        check("E5 hbm_auto: Netherlands (Browsec's country) picked, a real page load through it, then connected (exit = what the IP lookup saw)",
              fb.get("ok") and any("popup testing netherlands" in x for x in st) and any(re.search(r"popup connected [A-Z]{2}\|Netherlands via", x) for x in st)
              and re.fullmatch(r"[A-Z]{2}", fb.get("country") or ""), fb)
        print("   steps:", st, round(time.time() - t0, 1), "s")
        act = ev(bid, "chrome.tabs.query({active:true}).then(t=>t.map(x=>x.url))")
        check("E5 the user's tab (hark.com) is the active tab again after the popup tab closed", any("hark.com" in (u or "") for u in act), act)
        tabs = ev(bid, "chrome.tabs.query({}).then(t=>t.map(x=>x.url))")
        check("E5 hide.me's popup tab closed again", not any(vf.HIDEME_ID in (u or "") for u in tabs), tabs)
        nt = ev(bid, "vpnNetTest(2)")
        v = ev(bid, "vpnState(true)")
        check("E6 internet back: real test OK, badge on + ext 'hide.me' + a country", nt.get("ok") and v.get("state") == "on" and v.get("ext") == "hide.me" and re.fullmatch(r"[A-Z]{2}", v.get("country") or ""), [nt, v])
        used = sum(1 for l in open(os.path.join(run, "proxy2.jsonl")) if '"MODE"' not in l)
        check("E6 traffic really goes through the fallback proxy", used > 3, used)
        bk = ev(bid, "vpnBack()")
        ex = exts(bid); v = ev(bid, "vpnState(true)")
        check("E7 Back to Browsec: hide.me off, Browsec on, its (still dead) proxy back -> noinet", bk.get("ok") and not any(x["id"] == vf.HIDEME_ID and x["en"] for x in ex)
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
    # ---- the REAL hide.me ----
    if not pkg:
        not_run("R1/R2 real hide.me", perr); px.kill(); px2.kill(); return
    prof2 = os.path.join(run, "prof_real")
    try:
        launch(prof2, [bridge, pkg]); time.sleep(10)
        bid = bridge_id(); ex = exts(bid)
        check("R1 real hide.me (unpacked store CRX) loads in Cent with its store id, enabled", any(x["id"] == vf.HIDEME_ID and x["en"] for x in ex), ex)
        hark_tab()
        fb = ev(bid, "vpnFallback({country:'NL', timeout_ms: 110000})")
        print("   real steps:", fb.get("steps"))
        st = " | ".join(fb.get("steps") or [])
        print("   REAL_CONNECTED:", "yes" if re.search(r"popup (testing|connected|retry)", st) else "no", flush=True)
        if fb.get("ok"):
            nt = ev(bid, "vpnNetTest(2)"); v = ev(bid, "vpnState(true)")
            check("R2 REAL hide.me auto-connected by hbm_auto (NL picked) + internet OK + badge 'hide.me' + exit country NL",
                  nt.get("ok") and v.get("ext") == "hide.me" and fb.get("country") == "NL" and v.get("country") == "NL", [fb, nt, v])
            fb4 = ev(bid, "vpnBack()")
            fb5 = ev(bid, "vpnFallback({country:'PK', timeout_ms: 110000})")
            v = ev(bid, "vpnState(true)")
            check("R3 REAL hide.me, Browsec country not free on hide.me (PK) -> USA, exit US", fb5.get("ok") and fb5.get("country") == "US" and v.get("country") == "US", [fb4, fb5, v])
        elif re.search(r"popup (testing|retry)", st) and "nothing loads" in (fb.get("err") or ""):
            not_run("R2 real hide.me traffic", f"hide.me took the proxy (SOCKS5) but nothing loaded through it on THIS network: {fb.get('err')}")
        else:
            check("R2 REAL hide.me auto-connect", False, fb)
    finally:
        kill(prof2); px.kill(); px2.kill()

if __name__ == "__main__":
    try:
        main()
    finally:
        print(f"SUMMARY {sum(R)}/{len(R)} PASS, {len(NR)} NOT RUN: {NR}")
    sys.exit(0 if all(R) else 1)
