"""v1.0.36/v1.0.37 VPN fallback with a REAL Cent + the REAL bridge, fully isolated (profiles under D:\\hbm38_test, ports 4818x; never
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
v1.0.37 the refresh icon (the only VPN control in the header), driven through the REAL Manager logic: the real
VpnRefreshButton + Controller.vpn_refresh + vpn_fallback.Fallback; each command it queues is run in the real bridge of
a real Cent profile (CDP evaluate of the same bridge function the command runs) and the answer is fed back the way core
does (state + Fallback.on_job); stop/relaunch = the real profile restarted with Fallback.launch_dirs:
  M0 the header has no Reconnect VPN / Use fallback VPN / Back to Browsec buttons (widgets, Open card, row, tile)
  M1 click on 'VPN ?' (proxy down, 10-min wait active) -> test, Browsec reconnect, test, hide.me not loaded -> restart
     with hide.me -> connected -> test OK -> 'VPN on . XX (hide.me)'
  M2 click while on hide.me, Browsec still dead -> hide.me off/Browsec on, test fails -> back to hide.me
  M3 click while on hide.me, Browsec works -> stays on Browsec (hide.me off, not in the launch list any more)
  M4 click while Browsec works -> test only (nothing changed)
  M5 Auto fallback VPN OFF + Browsec dead -> click = test + Browsec reconnect only, no hide.me
v1.0.39 FAST + kill switch: the M cases now expect ONE quick test and ONE vpn_switch job (no Browsec reconnect loop); a
  leak probe page (tests/ks_leak_lib.py, echo server on this PC's LAN IP) runs in the profile during M1/M2: ZERO direct
  requests allowed. The bridge's test page gets the simulated exit country through the test-only hook HBM_TEST_GEO.
v1.0.39 US lock:
  E5 hide.me is asked for NL on purpose (what v1.0.36-38 sent for Browsec's NL) and the stand-in offers a WORKING
     Netherlands: hbm_auto must still pick USA only
  M6 Browsec exits outside the US (simulated country, see LiveCtl.look) -> click -> Browsec reconnect -> still not US ->
     hide.me asked for US -> USA -> 'VPN on · US (hide.me)'; M7 geo lookup failing on a working Browsec -> nothing fixed
  R2 REAL hide.me: USA selected + exit US; R3 REAL hide.me asked for NL -> still USA, exit US
  The local test proxies have no geography (their exit is this PC's own line), so in the M section the exit country the
  Manager sees is set by the test (LiveCtl.cc: Browsec stand-in -> cc["browsec"], hide.me stand-in -> "US"); the real
  hide.me (R) uses the real IP lookup.
usage: python tests/vpn_fallback_e2e.py [code_root]"""
import json, os, re, shutil, subprocess, sys, time, urllib.request
import websocket

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
CENT = os.environ.get("HBM_TEST_CENT") or r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
BASE = os.environ.get("HBM_E2E_DIR") or r"D:\hbm38_test\e2e"
PX, CTRL, MGR, DBG, PX2, CTRL2 = 48181, 48182, 48183, 48184, 48185, 48187
assert "hbm38_test" in BASE or "hbm39_test" in BASE or "hbm40_test" in BASE or os.environ.get("HBM_E2E_DIR"), "isolated test dir only"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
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
def make_hideme_sim(run, key, d=None):
    d = d or os.path.join(run, "hideme_sim"); os.makedirs(d)
    json.dump({"manifest_version": 3, "name": "hide.me Proxy", "version": "2.0.1", "key": key,
               "permissions": ["proxy", "storage", "alarms", "privacy"], "host_permissions": ["https://hide.me/*"],
               "background": {"service_worker": "bg.js"}, "action": {"default_popup": "popup.html"}}, open(os.path.join(d, "manifest.json"), "w"))
    open(os.path.join(d, "bg.js"), "w").write(HIDEME_BG)
    open(os.path.join(d, "popup.html"), "w").write(HIDEME_POPUP_HTML)
    # v1.0.39: the stand-in's servers are local proxies without geography (they exit through this PC's own line), so the
    # stand-in's page answers the IP-country services itself with its simulated server country (USA -> US); every other
    # request (the real page loads hbm_auto checks first) still goes through the proxy. hbm_auto.js itself is the real one.
    open(os.path.join(d, "jq.js"), "w").write(
        "window.jQuery = function () {};\n"
        "(function () { const real = window.fetch.bind(window);\n"
        "  window.fetch = async function (u, o) { const s = String(u);\n"
        "    if (/ipinfo\\.io|api\\.country\\.is|ipwho\\.is/.test(s)) {\n"
        "      const g = await chrome.storage.sync.get(['_selected_server']); const n = String(((g || {})._selected_server || {}).name || '');\n"
        "      await real('https://hark.com/favicon.ico?hbmgeo=' + Date.now(), { mode: 'no-cors', cache: 'no-store' });\n"
        "      const cc = /usa|united/i.test(n) ? 'US' : /nether/i.test(n) ? 'NL' : 'CH';\n"
        "      return new Response(JSON.stringify({ country: cc, country_code: cc }), { status: 200, headers: { 'Content-Type': 'application/json' } }); }\n"
        "    return real(u, o); }; })();\n")
    vf._patch(d)                       # the Manager's real patch: hbm_auto.js into the popup
    return d
def hark_tab():
    pg = page_ws("about:blank") or page_ws("")
    call(pg, "Page.navigate", {"url": "https://hark.com/"}); time.sleep(9)


# ---------------- v1.0.37: the refresh icon through the real Manager logic ----------------
from hark_manager import core   # noqa: E402


class _Settings(dict):
    def __getitem__(self, k):
        return self.get(k, config.DEFAULTS.get(k))

    def save(self):
        pass


class _P:
    def __init__(self, tag, prof):
        self.tag, self.directory, self.name, self.data_dir, self.managed, self.email = tag, prof, "M " + tag, prof, True, ""


class LiveCtl:
    """The real Controller VPN methods + the real Fallback; its bridge commands run in the real bridge of a real Cent."""
    vpn = core.Controller.vpn
    vpn_base = core.Controller.vpn_base
    vpn_raw = core.Controller.vpn_raw
    vpn_holder = core.Controller.vpn_holder
    vpn_check = core.Controller.vpn_check
    vpn_refresh = core.Controller.vpn_refresh
    vpn_refresh_done = core.Controller.vpn_refresh_done
    vpn_fix_step = core.Controller.vpn_fix_step
    vpn_answered = core.Controller.vpn_answered
    vpn_reconnect = core.Controller.vpn_reconnect
    vpn_reconnect_result = core.Controller.vpn_reconnect_result
    bridge_seen = core.Controller.bridge_seen
    fresh_unknown = core.Controller.fresh_unknown

    def __init__(self, prof, base_exts):
        self.prof, self.base_exts = prof, base_exts            # base_exts: [browsec, bridge]
        self.p = _P("m1", prof)
        self.profiles = [self.p]
        self.settings = _Settings()
        self.state, self.windows, self.embedded, self.fr = {}, {self.p.directory: 1}, {}, None
        self.bridge = self
        self.q, self.ran, self.alerts, self.bid = [], [], [], None
        self.cc = {"browsec": "US", "geo_fail": False}     # v1.0.39: simulated exit country of the local test proxies
        self.fb_res, self.rlog, self.sw_res = [], [], []
        self.leak_url = None                                  # v1.0.39: the leak probe page reopened after a restart
        self.vpnfb = vf.Fallback(self)

    vpn_country = core.Controller.vpn_country

    def rec_log(self, p, msg):
        self.rlog.append(msg)

    # what the Controller gives the Fallback
    def bridge_key(self, p):
        return p.tag

    def queue_command(self, key, cmd):
        self.q.append(cmd)

    def is_working(self, p):
        return False

    def tab_urls(self, d):
        return ["https://hark.com/"]

    def profile(self, d):
        return self.p if d == self.p.directory else None

    def changed_soon(self):
        pass

    def vpn_alert(self, d, text):
        self.alerts.append(text)

    def stop_profile(self, p):
        self.ran.append(("restart", True))
        kill(self.prof)
        self.vpnfb.on_stop_done(p.directory, True, "closed")

    def open_in(self, p, url=None, new_window=False, extra=None):
        dirs = self.vpnfb.launch_dirs(p, self.base_exts[1])
        dirs = dirs if isinstance(dirs, list) else [dirs]
        self.launched = [self.base_exts[0]] + dirs
        launch(self.prof, self.launched, url or "https://hark.com/"); time.sleep(10)
        if self.leak_url:
            pg = page_ws("")
            if pg:
                call(pg, "Target.createTarget", {"url": self.leak_url})
        self.bid = bridge_id()

    # the bridge side
    def beat(self):
        st = self.state.setdefault(self.p.directory, {})
        st["t"] = time.time()

    def look(self):
        v = ev(self.bid, "vpnState(true)")
        if isinstance(v, dict) and v.get("state") == "on":
            # v1.0.39: the local test proxies exit through this PC's own line; the country is what the test simulates
            v["real_country"] = v.get("country")
            v["country"] = "" if self.cc["geo_fail"] else ("US" if v.get("ext") == "hide.me" else self.cc["browsec"])
            if self.cc["geo_fail"]:
                v["why"] = "country check blocked"
        st = self.state.setdefault(self.p.directory, {})
        now = time.time()
        st.update(vpn=v if isinstance(v, dict) else {"state": "unknown", "why": "error"}, vpn_t=now, vpn_fresh_t=now, t=now)
        return v

    def pump(self):
        while self.q:
            c = self.q.pop(0)
            typ = c["type"]
            if typ == "vpn_check":
                self.look(); self.ran.append((typ, None)); continue
            if typ == "vpn_reconnect":
                rc = ev(self.bid, "vpnReconnect()")
                st = self.state.setdefault(self.p.directory, {})
                self.look()
                st["vpn_reconnect"], st["vpn_reconnect_t"] = rc, time.time()
                self.ran.append((typ, bool(rc.get("ok")))); continue
            if typ == "vpn_nettest":
                res = ev(self.bid, f"vpnNetTest({int(c.get('tries') or 2)})")
            elif typ == "vpn_fallback":
                res = ev(self.bid, "vpnFallback(" + json.dumps({"country": c.get("country") or "", "timeout_ms": 90000}) + ")")
                self.fb_res.append((c.get("country"), res))
            elif typ == "vpn_back":
                res = ev(self.bid, "vpnBack()")
            elif typ == "vpn_switch":
                # v1.0.39: the bridge's ONE fast job with the kill switch; the simulated exit country per VPN goes in
                # through the test-only hook (the local test proxies exit through this PC's own line)
                geo = {"browsec": "" if self.cc["geo_fail"] else self.cc["browsec"], "hideme": "US"}
                arg = {"order": c.get("order") or ["hideme", "browsec"], "why": c.get("why") or "", "timeout_ms": 90000}
                if c.get("no_install"):
                    arg["no_install"] = True
                res = ev(self.bid, "(self.HBM_TEST_GEO = " + json.dumps(geo) + ", vpnSwitch(" + json.dumps(arg) + "))")
                self.sw_res.append((arg["order"], res))
            else:
                self.ran.append((typ, "ignored")); continue
            res = res if isinstance(res, dict) else {"ok": False, "err": str(res)[:200]}
            self.look()
            self.ran.append((typ, bool(res.get("ok")) if not res.get("need_install") else "need_install"))
            self.vpnfb.on_job(self.p, dict(res, type=typ, id=c.get("id", "")))


def core_ran(ran):
    """The jobs a click ran, minus the fresh VPN look (vpn_check) the Manager queues after a PROVEN vpn_switch to
    redraw the badge (vpn_fallback.on_job, same as the old fallback) - it is not a retry or a second switch."""
    r = list(ran)
    if len(r) >= 2 and r[-1] == ("vpn_check", None) and r[-2] == ("vpn_switch", True):
        r.pop()
    return r


def drive(app, ctl, btn, limit):
    t_end = time.time() + limit
    while time.time() < t_end:
        app.processEvents(); ctl.beat(); ctl.pump(); ctl.vpnfb.tick(); app.processEvents()
        if not btn.busy():
            return True
        time.sleep(0.3)
    return False


def live_refresh(run, bridge, browsec, key, lab=None):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from hark_manager.ui import widgets as W
    srcs = {f: open(os.path.join(ROOT, "hark_manager", "ui", f), encoding="utf-8").read() for f in ("widgets.py", "pages.py", "multiview.py")}
    check("M0 header: no 'Reconnect VPN' / 'Use fallback VPN' / 'Back to Browsec' buttons (no such widgets; Open card, row and tile add only the badge + refresh icon)",
          not hasattr(W, "VpnReconnectButton") and not hasattr(W, "VpnFallbackButton")
          and all(x not in t for t in srcs.values() for x in ('"Back to Browsec"', '"Use fallback VPN"', '"Reconnect VPN"', "VpnReconnectButton", "VpnFallbackButton"))
          and srcs["pages.py"].count("VpnRefreshButton(page.ctl") == 2 and srcs["multiview.py"].count("VpnRefreshButton(mv.ctl") == 1)
    tool_save = config.TOOL_DIR
    config.TOOL_DIR = os.path.join(run, "tool_m")                # the Manager's hide.me folder = the stand-in (store key)
    make_hideme_sim(run, key, vf.ext_dir())
    check("M0 the stand-in sits where the Manager loads hide.me from (package ready, store id)", vf.package_ready(), vf.ext_dir())
    prof = os.path.join(run, "prof_m")
    ctl = LiveCtl(prof, [browsec, bridge])
    try:
        mode("down")
        launch(prof, [browsec, bridge]); time.sleep(8)
        ctl.bid = bridge_id(); ctl.beat(); ctl.look()
        if lab:
            # v1.0.39 leak probe: a page in this profile polls an echo server on this PC's LAN IP every 150 ms; a request
            # that arrives there without a test proxy in between went DIRECT (real IP). Reopened after every restart.
            ctl.leak_url = lab.url()
            pg = page_ws("")
            if pg:
                call(pg, "Target.createTarget", {"url": ctl.leak_url})
            time.sleep(2)
        st0 = ctl.vpn(ctl.p)
        badge = W.VpnBadge(13); badge.set_state(*st0, who=ctl.p.name)
        btn = W.VpnRefreshButton(ctl, lambda: ctl.p, badge, 13); btn.show()
        check("M1 start: Browsec 'connected', proxy dead, no Hark tab -> badge 'VPN ?'", st0[0] == "unknown" and badge.text().startswith("VPN ?"), [st0, badge.text()])
        ctl.vpnfb.save_rec(ctl.p, last_attempt=time.time() - 30)      # the automatic 10-min wait is active
        t0 = time.time(); ctl.ran.clear()
        btn.click()
        ok = drive(app, ctl, btn, 420)
        seq = [x[0] for x in ctl.ran]
        v = ctl.vpn(ctl.p)
        print("   M1 ran:", ctl.ran, round(time.time() - t0, 1), "s", flush=True)
        check("M1 v1.0.39 FAST: click on 'VPN ?' -> ONE quick test -> vpn_switch (NO Browsec reconnect) -> hide.me not loaded -> restart -> vpn_switch proven, 10-min wait ignored",
              ok and seq[:2] == ["vpn_check", "vpn_nettest"] and "vpn_reconnect" not in seq and ("vpn_switch", "need_install") in ctl.ran
              and ("restart", True) in ctl.ran and core_ran(ctl.ran)[-1] == ("vpn_switch", True), ctl.ran)
        lk = lab.leaks(t0, time.time()) if lab else []
        check("M1 LEAK CHECK: the leak probe page in the profile sent ZERO requests DIRECTLY during the whole fix", not lk, lk[:5])
        check("M1 ...badge 'VPN on · XX (hide.me)', icon stopped, profile launched with bridge + hide.me",
              v[0] == "on" and v[1].endswith("(hide.me)") and badge.text() == f"VPN on · {v[1]}" and not btn.busy()
              and vf.ext_dir() in getattr(ctl, "launched", []) and ctl.vpnfb.rec(ctl.p).get("active"), [v, badge.text(), getattr(ctl, "launched", None)])
        # M2: on hide.me, Browsec still dead -> back to hide.me
        ctl.ran.clear(); t0 = time.time()
        btn.click()
        ok = drive(app, ctl, btn, 300)
        v = ctl.vpn(ctl.p); ex = exts(ctl.bid)
        print("   M2 ran:", ctl.ran, round(time.time() - t0, 1), "s", flush=True)
        st2 = " | ".join((ctl.sw_res[-1][1].get("steps") or []) if ctl.sw_res else [])
        check("M2 click on hide.me, Browsec still no internet -> ONE vpn_switch: Browsec first (fails its US + internet test) -> hide.me USA proven",
              ok and core_ran(ctl.ran) == [("vpn_switch", True)] and ctl.sw_res[-1][0] == ["browsec", "hideme"] and "Browsec failed" in st2 and "DONE: hide.me" in st2, [ctl.ran, st2])
        lk = lab.leaks(t0, time.time()) if lab else []
        check("M2 LEAK CHECK: zero direct requests while hide.me -> Browsec -> hide.me", not lk, lk[:5])
        check("M2 ...badge on hide.me again; hide.me enabled, Browsec off; still in the launch list",
              v[0] == "on" and v[1].endswith("(hide.me)") and any(x["id"] == vf.HIDEME_ID and x["en"] for x in ex)
              and not any("Browsec" in x["name"] and x["en"] for x in ex) and ctl.vpnfb.rec(ctl.p).get("active"), [v, ex])
        # M3: Browsec works again -> stays on Browsec
        mode("normal")
        ctl.ran.clear(); t0 = time.time()
        btn.click()
        ok = drive(app, ctl, btn, 200)
        v = ctl.vpn(ctl.p); ex = exts(ctl.bid)
        print("   M3 ran:", ctl.ran, round(time.time() - t0, 1), "s", flush=True)
        check("M3 click on hide.me while Browsec works -> ONE vpn_switch, Browsec proven first, NO hide.me again",
              ok and core_ran(ctl.ran) == [("vpn_switch", True)] and (ctl.sw_res[-1][1] or {}).get("via") == "browsec", [ctl.ran, ctl.sw_res[-1][1] if ctl.sw_res else None])
        check("M3 ...stays on Browsec: badge 'VPN on' (Browsec), Browsec enabled, hide.me off, launch list = bridge only",
              v[0] == "on" and "hide.me" not in v[1] and "Browsec" in (ctl.vpn_raw(ctl.p).get("ext") or "")
              and any("Browsec" in x["name"] and x["en"] for x in ex) and not any(x["id"] == vf.HIDEME_ID and x["en"] for x in ex)
              and not ctl.vpnfb.rec(ctl.p).get("active") and ctl.vpnfb.launch_dirs(ctl.p, bridge) == bridge, [v, ex, ctl.vpnfb.rec(ctl.p)])
        # M4: Browsec works -> a click only checks
        ctl.ran.clear()
        btn.click()
        ok = drive(app, ctl, btn, 120)
        print("   M4 ran:", ctl.ran, flush=True)
        check("M4 click while Browsec works -> fresh look + test OK only (no reconnect, no hide.me)",
              ok and ctl.ran == [("vpn_check", None), ("vpn_nettest", True)] and ctl.vpn(ctl.p)[0] == "on", [ctl.ran, ctl.vpn(ctl.p)])
        # M5: Auto fallback OFF + Browsec dead -> test + reconnect only
        ctl.settings["vpn_auto_fallback"] = False
        mode("down")
        ctl.ran.clear(); t0 = time.time()
        btn.click()
        ok = drive(app, ctl, btn, 200)
        print("   M5 ran:", ctl.ran, round(time.time() - t0, 1), "s", flush=True)
        check("M5 Auto fallback VPN OFF: click = ONE quick test, REPORT ONLY - no switch, no Browsec reconnect, no hide.me",
              ok and [x[0] for x in ctl.ran] == ["vpn_check", "vpn_nettest"] and ctl.ran[-1][1] is False
              and not any(x[0] in ("vpn_switch", "vpn_reconnect", "vpn_fallback") for x in ctl.ran) and not any(x["id"] == vf.HIDEME_ID and x["en"] for x in exts(ctl.bid)), ctl.ran)
        # M6 v1.0.39 US lock: Browsec works but exits in NL -> fixed back to US through hide.me USA
        ctl.settings["vpn_auto_fallback"] = True
        mode("normal")
        ctl.cc["browsec"] = "NL"
        ctl.look()
        badge.set_state(*ctl.vpn(ctl.p), who=ctl.p.name)
        check("M6 Browsec works, exit NL -> badge red 'VPN · Not US' (tooltip NL)", ctl.vpn(ctl.p) == ("notus", "NL") and badge.text() == "VPN · Not US" and "NL" in badge.toolTip(),
              [ctl.vpn(ctl.p), badge.text()])
        ctl.ran.clear(); ctl.fb_res.clear(); t0 = time.time()
        btn.click()
        ok = drive(app, ctl, btn, 300)
        v = ctl.vpn(ctl.p)
        print("   M6 ran:", ctl.ran, round(time.time() - t0, 1), "s", flush=True)
        st6 = " | ".join((ctl.sw_res[-1][1].get("steps") or []) if ctl.sw_res else [])
        print("   M6 switch steps:", st6, flush=True)
        check("M6 click -> ONE quick test (internet OK but not US) -> NO Browsec reconnect -> vpn_switch (hide.me USA first) -> proven",
              ok and [x[0] for x in core_ran(ctl.ran)] == ["vpn_check", "vpn_nettest", "vpn_switch"] and core_ran(ctl.ran)[-1] == ("vpn_switch", True)
              and ctl.sw_res and ctl.sw_res[-1][0] == ["hideme", "browsec"], [ctl.ran, [a for a, _r in ctl.sw_res]])
        check("M6 hbm_auto selected USA only (never Netherlands), badge 'VPN on · US (hide.me)'",
              "connect usa" in st6 and "netherlands" not in st6.lower().replace("asked nl", "") and v == ("on", "US (hide.me)") and badge.text() == "VPN on · US (hide.me)", [st6, v, badge.text()])
        check("M6 country decisions in the recovery log", any("NOT United States" in x for x in ctl.rlog) and any("United States (locked" in x for x in ctl.rlog), ctl.rlog[-8:])
        # M7 geo lookup fails on a working Browsec -> nothing fixed
        ctl.ran.clear()
        mode("normal")
        ev(ctl.bid, "vpnBack()")
        ctl.vpnfb.save_rec(ctl.p, active=False)
        ctl.vpnfb.fb[ctl.p.directory] = {"phase": "idle"}
        ctl.cc.update(browsec="US", geo_fail=True)
        ctl.look()
        ctl.ran.clear()
        btn.click()
        ok = drive(app, ctl, btn, 120)
        print("   M7 ran:", ctl.ran, flush=True)
        check("M7 geo lookup fails on a working Browsec -> 'VPN on' (country unknown), test only, no switch",
              ok and ctl.ran == [("vpn_check", None), ("vpn_nettest", True)] and ctl.vpn(ctl.p) == ("on", ""), [ctl.ran, ctl.vpn(ctl.p)])
    finally:
        try: mode("normal")
        except Exception: pass
        kill(prof)
        config.TOOL_DIR = tool_save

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
        check("E5 v1.0.39 US lock: asked NL and a WORKING Netherlands offered -> hbm_auto picks USA only, real page load, connected",
              fb.get("ok") and any("popup connect usa" in x for x in st) and not any(re.search(r"popup (connect|testing) netherlands", x) for x in st)
              and any(re.search(r"popup connected [A-Z]{2}\|USA via", x) for x in st), fb)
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
    # ---- v1.0.37 the refresh icon through the real Manager logic ----
    if hsim and os.environ.get("HBM_E2E_SKIP_M") != "1":
        try:
            sys.path.insert(0, os.path.join(ROOT, "tests"))
            from ks_leak_lib import LeakLab
            lab = LeakLab(os.path.join(run, "leak.jsonl"), ports=(48191, 48192, 48193)).start()
            print(f"   leak probe: echo on {lab.ip}:{lab.echo_port}", flush=True)
            live_refresh(run, bridge, browsec, key, lab)
        except Exception as e:
            import traceback; traceback.print_exc()
            check("M live refresh section ran without an error", False, repr(e))
    # ---- the REAL hide.me ----
    if not pkg:
        not_run("R1/R2 real hide.me", perr); px.kill(); px2.kill(); return
    prof2 = os.path.join(run, "prof_real")
    try:
        launch(prof2, [bridge, pkg]); time.sleep(10)
        bid = bridge_id(); ex = exts(bid)
        check("R1 real hide.me (unpacked store CRX) loads in Cent with its store id, enabled", any(x["id"] == vf.HIDEME_ID and x["en"] for x in ex), ex)
        hark_tab()
        fb = ev(bid, "vpnFallback({country:'US', timeout_ms: 110000})")
        print("   real steps:", fb.get("steps"))
        st = " | ".join(fb.get("steps") or [])
        print("   REAL_CONNECTED:", "yes" if re.search(r"popup (testing|connected|retry)", st) else "no", flush=True)
        if fb.get("ok"):
            nt = ev(bid, "vpnNetTest(2)"); v = ev(bid, "vpnState(true)")
            check("R2 REAL hide.me auto-connected by hbm_auto: USA selected + internet OK + badge 'hide.me' + exit country US",
                  nt.get("ok") and v.get("ext") == "hide.me" and fb.get("country") == "US" and v.get("country") == "US"
                  and "popup connect usa" in st and "netherlands" not in st.lower(), [fb, nt, v])
            print("   REAL_USA_SELECTED:", "yes" if "popup connect usa" in st else "no", "exit", v.get("country"), flush=True)
            fb4 = ev(bid, "vpnBack()")
            fb5 = ev(bid, "vpnFallback({country:'NL', timeout_ms: 110000})")
            v = ev(bid, "vpnState(true)")
            st5 = " | ".join(fb5.get("steps") or [])
            print("   real steps (asked NL):", fb5.get("steps"))
            check("R3 REAL hide.me asked for NL (old behaviour) -> still USA, exit US; Netherlands never selected",
                  fb5.get("ok") and fb5.get("country") == "US" and v.get("country") == "US" and "popup connect usa" in st5
                  and not re.search(r"popup (connect|testing) netherlands", st5), [fb4, fb5, v])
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
