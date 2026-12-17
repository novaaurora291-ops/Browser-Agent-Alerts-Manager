"""v1.0.35 VPN look with a REAL Cent + the REAL bridge, fully isolated (own profile under D:\\hbm38_test\\e2e_auth, ports 4819x
(v1.0.37 run), a copy of the bridge pointed at port 48198 where nothing listens; never the user's profiles / port 47823). A test "VPN" extension
holds chrome.proxy (PAC, like Browsec) to tests/vpn_auth_proxy.py, which demands proxy auth (407) like Browsec's servers;
the test VPN answers it in webRequest.onAuthRequired, like Browsec.
  E1 the bridge sees the VPN's PAC; normal mode -> vpnState on + country, looked up in the hark.com page
  E2 re-challenge mode (the proxy asks for auth again on every new connection = rotated token / new server):
     the worker's own fetch FAILS (the VPN never sees it: the v1.0.34 cause of "Proxy not answering"),
     the page-context look still works -> on + country
  E3 proxy dead -> 'noinet' (red "VPN · No internet" since v1.0.37), also with the hark tab on Chrome's error page
  E4 proxy back -> on again
  E5 Reconnect VPN (management, manual): the VPN extension is turned off and on, sets its proxy again, look -> on
  E6 the bridge with the new "management" permission loads in Cent (unpacked --load-extension) with no prompt and enabled
usage: python tests/vpn_auth_e2e.py [code_root]"""
import json, os, re, shutil, subprocess, sys, time, urllib.request
import websocket

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CENT = os.environ.get("HBM_TEST_CENT") or r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
BASE = os.environ.get("HBM_E2E_DIR") or r"D:\hbm39_test\e2e_auth"
PX, CTRL, MGR, DBG = 48190, 48196, 48198, 48199     # v1.0.37 run: 4819x (1.0.36: 4816x, 1.0.35: 4815x)
assert ("hbm36_test" in BASE or "hbm37_test" in BASE or "hbm38_test" in BASE or "hbm39_test" in BASE or "hbm40_test" in BASE or "hbm41_test" in BASE) or os.environ.get("HBM_E2E_DIR"), "isolated test dir only"
R = []
def check(name, ok, info=""):
    R.append(bool(ok)); print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"[:600]) + ("" if not ok or not info else f"  [{str(info)[:200]}]"), flush=True)

AUTHVPN_BG = """
const PAC = "const countries={\\"nl\\":\\"PROXY 127.0.0.1:%d\\"};const globalReturn=\\"nl\\";function FindProxyForURL(url,host){ if (host=='127.0.0.1'||host=='localhost') return 'DIRECT'; return 'PROXY 127.0.0.1:%d'; }";
chrome.proxy.settings.set({ scope: "regular", value: { mode: "pac_script", pacScript: { data: PAC } } });
chrome.webRequest.onAuthRequired.addListener(d => ({ authCredentials: { username: "hbmtest", password: "secret" } }), { urls: ["<all_urls>"] }, ["blocking"]);
""" % (PX, PX)

def mode(m): return urllib.request.urlopen(f"http://127.0.0.1:{CTRL}/mode?m={m}", timeout=5).read().decode()
def targets(): return json.loads(urllib.request.urlopen(f"http://127.0.0.1:{DBG}/json/list", timeout=5).read())
N = [0]
def call(ws, method, params=None):
    N[0] += 1; ws.send(json.dumps({"id": N[0], "method": method, "params": params or {}}))
    while True:
        m = json.loads(ws.recv())
        if m.get("id") == N[0]: return m.get("result", m)
def page_ws(match):
    for t in targets():
        if t["type"] == "page" and match in t["url"]: return websocket.create_connection(t["webSocketDebuggerUrl"], timeout=120, suppress_origin=True)
def bridge_ws(ext_id):
    for _ in range(40):
        for t in targets():
            if t["type"] == "service_worker" and t["url"] == f"chrome-extension://{ext_id}/sw.js":
                return websocket.create_connection(t["webSocketDebuggerUrl"], timeout=120, suppress_origin=True)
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
def launch(prof, exts):
    return subprocess.Popen([CENT, "--user-data-dir=" + prof, f"--remote-debugging-port={DBG}", "--no-first-run", "--no-default-browser-check",
                             "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding", "--silent-debugger-extension-api",
                             "--disable-features=DisableLoadExtensionCommandLineSwitch", "--load-extension=" + ",".join(exts), "about:blank"])
def kill(prof):
    import psutil
    for x in psutil.process_iter(["name", "cmdline"]):
        try:
            if (x.info["name"] or "").lower() == "chrome.exe" and prof.lower() in " ".join(x.info["cmdline"] or []).lower(): x.kill()
        except Exception: pass
    time.sleep(2)
def ext_ids():
    ids = {}
    for t in targets():
        m = re.match(r"chrome-extension://([a-p]{32})/(sw|bg)\.js", t["url"])
        if m: ids[m.group(2)] = m.group(1)
    return ids

def main():
    run = os.path.join(BASE, time.strftime("run_%H%M%S")); os.makedirs(run)
    bridge = os.path.join(run, "bridge"); shutil.copytree(os.path.join(ROOT, "extension"), bridge)
    for f in ("sw.js", "content.js", "manifest.json"):
        fp = os.path.join(bridge, f); s = open(fp, encoding="utf-8").read(); open(fp, "w", encoding="utf-8").write(s.replace("127.0.0.1:47823", f"127.0.0.1:{MGR}").replace("127\\.0\\.0\\.1:47823", f"127\\.0\\.0\\.1:{MGR}"))
    assert "47823" not in open(os.path.join(bridge, "sw.js"), encoding="utf-8").read()
    vpn = os.path.join(run, "authvpn"); os.makedirs(vpn)
    json.dump({"manifest_version": 3, "name": "HBM test VPN (Browsec-like)", "version": "1.0", "permissions": ["proxy", "webRequest", "webRequestAuthProvider"],
               "host_permissions": ["<all_urls>"], "background": {"service_worker": "bg.js"}}, open(os.path.join(vpn, "manifest.json"), "w"))
    open(os.path.join(vpn, "bg.js"), "w").write(AUTHVPN_BG)
    px = subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "vpn_auth_proxy.py"), str(PX), str(CTRL), os.path.join(run, "proxy.jsonl")])
    time.sleep(2)
    # E6 part 1: the profile first runs the OLD bridge manifest (1.0.35), then the new one = an extension update (v1.0.36)
    NEWV = json.load(open(os.path.join(bridge, "manifest.json")))["version"]
    old = os.path.join(run, "bridge_old"); shutil.copytree(bridge, old)
    mf = os.path.join(old, "manifest.json"); m = json.load(open(mf)); m["version"] = "1.0.35"; json.dump(m, open(mf, "w"))
    prof = os.path.join(run, "prof")
    p = launch(prof, [vpn, old]); time.sleep(7)
    ids = ext_ids(); bid = ids.get("sw")
    ok_old = bid and ev(bid, "chrome.runtime.getManifest().version") == "1.0.35"
    kill(prof)
    # same folder path = same unpacked id; swap the new manifest in, like a SYNC + restart does
    shutil.rmtree(old); shutil.copytree(bridge, old)
    p = launch(prof, [vpn, old]); time.sleep(7)
    try:
        ids = ext_ids(); bid = ids.get("sw")
        info = ev(bid, "chrome.management.getSelf().then(s=>({v:s.version,en:s.enabled,perm:s.permissions.includes('management'),"
                       "ks:s.permissions.includes('privacy')&&s.permissions.includes('declarativeNetRequest'),dis:s.disabledReason||''}))") if bid else None
        check(f"E6 bridge updated 1.0.35 -> {NEWV} ('management' kept; v1.0.39 new 'privacy' + 'declarativeNetRequest' granted): still enabled, no prompt/disable (unpacked --load-extension)",
              ok_old and isinstance(info, dict) and info.get("en") and info.get("perm") and info.get("ks") and info.get("v") == NEWV == "1.0.39", info)
        ps = ev(bid, "chrome.proxy.settings.get({}).then(p=>({lvl:p.levelOfControl,mode:p.value.mode}))")
        check("E1 the bridge sees the test VPN's PAC (held by another extension)", ps.get("mode") == "pac_script", ps)
        call(page_ws("about:blank"), "Page.navigate", {"url": "https://hark.com/"}); time.sleep(10)
        v = ev(bid, "vpnState(true)")
        check("E1 normal: vpnState -> on + country (looked up in the hark.com page)", v.get("state") == "on" and re.fullmatch(r"[A-Z]{2}", v.get("country") or "") and v.get("via") == "page", v)
        mode("rechallenge"); time.sleep(1)
        c = ev(bid, "ipCountry()")
        check("E2 re-challenge: the bridge WORKER's own fetch fails (the VPN's onAuthRequired never sees it) = v1.0.34 'Proxy not answering'", c == "", c)
        mode("rechallenge"); time.sleep(1)
        v = ev(bid, "vpnState(true)")
        check("E2 re-challenge: v1.0.35 page-context look -> on + country", v.get("state") == "on" and v.get("country") and v.get("via") == "page", v)
        mode("down"); time.sleep(1)
        v = ev(bid, "vpnState(true)")
        check("E3 proxy dead -> 'noinet' (not on, not masked by the verified country)", v.get("state") == "noinet", v)
        pg = page_ws("hark.com"); call(pg, "Page.reload", {"ignoreCache": True}); time.sleep(5)
        tid = ev(bid, "chrome.tabs.query({url:'https://hark.com/*'}).then(t=>t[0].id)")
        pc = ev(bid, f"pageCountry({tid})")
        v = ev(bid, "vpnState(true)")
        check("E3 hark tab reloaded on a dead proxy = Chrome error page -> page check says no net, vpnState 'noinet'", (pc or {}).get("net") is False and v.get("state") == "noinet", [pc, v])
        mode("normal"); time.sleep(1)
        call(pg, "Page.navigate", {"url": "https://hark.com/"}); time.sleep(8)
        v = ev(bid, "vpnState(true)")
        check("E4 proxy back -> on again", v.get("state") == "on" and v.get("country"), v)
        rc = ev(bid, "vpnReconnect()")
        time.sleep(3)
        ps = ev(bid, "chrome.proxy.settings.get({}).then(p=>({lvl:p.levelOfControl,mode:p.value.mode}))")
        v = ev(bid, "vpnState(true)")
        check("E5 Reconnect VPN: test VPN turned off + on, its proxy is back and the look is on", rc.get("ok") and rc.get("proxy_back") and ps.get("mode") == "pac_script" and v.get("state") == "on", [rc, ps, v])
        sets = [l for l in open(os.path.join(run, "proxy.jsonl")) if '"MODE"' not in l]
        check("proxy log has traffic (sanity)", len(sets) > 5, len(sets))
    finally:
        try: mode("normal")
        except Exception: pass
        kill(prof); px.kill()
    print(f"SUMMARY {sum(R)}/{len(R)} PASS"); sys.exit(0 if all(R) else 1)

if __name__ == "__main__":
    main()
