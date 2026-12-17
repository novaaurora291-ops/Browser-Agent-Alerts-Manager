"""v1.0.40: the switch is block rules only (the bridge never holds the proxy), the Hark tabs are CLOSED, hide.me USA only;
  K6 = the REAL hide.me (Chrome Web Store package + the Manager's patch 6) with the bridge NEWEST and an old 1.0.39 blackhole
  left over (the user's case after the update): ZERO direct requests while blocked, hide.me connects, exit US;
  K7 = the REAL hide.me WITHOUT the Manager's patch (like the Web Store copy): the page never answers -> need_install
  (the Manager loads its copy), traffic stays blocked, zero direct.
v1.0.39 kill switch e2e: the REAL bridge (extension/sw.js vpnSwitch) + the Manager's REAL hide.me patch (hbm_auto.js) in a
REAL Chromium-family browser, with a leak probe. Runs on the PC with Cent (--load-extension, like the Manager) and in a
Linux sandbox with Chromium (extensions loaded in order through the DevTools pipe, Extensions.loadUnpacked - Chromium
156 no longer honours --load-extension). Fully isolated: own profile folders, ports 4833x/4834x, never 47823.
Stand-ins (tests/ks_leak_lib.py): "Browsec" = an extension named Browsec holding a PAC to proxy A; "hide.me" = the
stand-in with hide.me's interface (refresh_servers / connect_proxy, fixed_servers to proxy B) + the Manager's real
hbm_auto.js patch; the "internet" for the leak probe = an echo server on this PC's non-loopback IP (loopback always goes
DIRECT in Chrome). A leak page in the profile polls the echo server every 150 ms during the whole switch: any request
that arrives without a test proxy's X-Via tag went DIRECT = real-IP leak.
  P0 the precedence facts the design relies on (measured here, not assumed): an outranked extension's proxy set() is
     stored and takes effect when the newer controller is switched off; a newer extension wins
  K1 bridge NEWEST (loaded after Browsec + hide.me: the bridge outranks both): Browsec 'no internet' -> vpnSwitch ->
     need_release handshake -> hide.me USA proven -> released. Leak probe: ZERO direct requests; probe traffic during the
     switch only after release and via B; Hark tab paused (about:blank) and back; WebRTC disable_non_proxied_udp
  K2 bridge OLDEST (the VPNs outrank it): same switch, no handshake needed, ZERO direct requests
  K3 hide.me down too -> traffic stays BLOCKED: no probe request arrives at all, vpnState 'blocked', Browsec off
  K4 from blocked, hide.me back -> vpnSwitch -> released, probe via B, still zero direct
  K5 bridge restart while blocked (its service worker stopped + started: ksBoot) -> still blocked, zero direct
usage: python tests/killswitch_e2e.py [code_root]   (env: HBM_TEST_CENT = browser exe, HBM_KS_DIR = work dir,
       HBM_KS_UPSTREAM = upstream proxy for the stand-in proxies' CONNECT when the machine needs one)"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
for _k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
    os.environ.pop(_k, None)
os.environ["NO_PROXY"] = "*"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
import websocket   # noqa: E402
from ks_leak_lib import LeakLab   # noqa: E402
from hark_manager import vpn_fallback as vf   # noqa: E402

WIN = sys.platform == "win32"
BROWSER = os.environ.get("HBM_TEST_CENT") or (r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe" if WIN else "/usr/lib/chromium/chromium")
BASE = os.environ.get("HBM_KS_DIR") or (r"D:\hbm41_test\e2e_ks" if WIN else tempfile.mkdtemp(prefix="hbm_ks_"))
DBG, MGR = 48341, 48342
R, NR = [], []


def check(n, ok, ev=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"  -> {str(ev)[:900]}") + ("" if not ok or not ev else f"  [{str(ev)[:240]}]"), flush=True)


def not_run(n, why):
    NR.append(n)
    print(f"NOT RUN {n}  -> {why}", flush=True)


# ---------------- browser driving ----------------
N = [0]


def targets():
    return json.loads(urllib.request.urlopen(f"http://127.0.0.1:{DBG}/json/list", timeout=5).read())


def call(ws, m, p=None):
    N[0] += 1
    ws.send(json.dumps({"id": N[0], "method": m, "params": p or {}}))
    while True:
        r = json.loads(ws.recv())
        if r.get("id") == N[0]:
            return r.get("result", r)


def sw_target(ext_id, file):
    for _ in range(60):
        for t in targets():
            if t["type"] == "service_worker" and t["url"] == f"chrome-extension://{ext_id}/{file}":
                return t
        pg = [t for t in targets() if t["type"] == "page"]
        if pg:
            ws = websocket.create_connection(pg[0]["webSocketDebuggerUrl"], timeout=20, suppress_origin=True)
            try:
                call(ws, "ServiceWorker.enable")
                call(ws, "ServiceWorker.startWorker", {"scopeURL": f"chrome-extension://{ext_id}/"})
            except Exception:
                pass
            ws.close()
        time.sleep(0.3)
    raise RuntimeError(f"worker of {ext_id} not found")


def ev(ext_id, expr, file="sw.js", timeout=400):
    t = sw_target(ext_id, file)
    ws = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=timeout, suppress_origin=True)
    try:
        r = call(ws, "Runtime.evaluate", {"expression": expr, "awaitPromise": True, "returnByValue": True})
        return r.get("result", {}).get("value", r)
    finally:
        ws.close()


def page_eval(url_part, expr):
    for t in targets():
        if t["type"] == "page" and url_part in t["url"]:
            ws = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=30, suppress_origin=True)
            try:
                r = call(ws, "Runtime.evaluate", {"expression": expr, "awaitPromise": True, "returnByValue": True})
                return r.get("result", {}).get("value", r)
            finally:
                ws.close()
    return None


class Browser:
    """Win: the Manager's own way (ONE --load-extension list, in order). Linux: Chromium + DevTools pipe loadUnpacked."""

    def __init__(self, prof, exts, url):
        shutil.rmtree(prof, ignore_errors=True)
        os.makedirs(prof, exist_ok=True)
        self.ids, self.prof = {}, prof
        args = [BROWSER, "--user-data-dir=" + prof, f"--remote-debugging-port={DBG}", "--no-first-run", "--no-default-browser-check",
                "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding"]
        if WIN:
            self.p = subprocess.Popen(args + ["--disable-features=DisableLoadExtensionCommandLineSwitch", "--load-extension=" + ",".join(exts), url])
            time.sleep(8)
            for e in exts:
                self.ids[os.path.basename(e)] = None
            self._find_ids(exts)
        else:
            r1, w1 = os.pipe()
            r2, w2 = os.pipe()

            def pre():
                a, b = os.dup(r1), os.dup(w2)
                os.dup2(a, 3)
                os.dup2(b, 4)
                os.set_inheritable(3, True)
                os.set_inheritable(4, True)
            self.p = subprocess.Popen(args + ["--headless=new", "--no-sandbox", "--remote-debugging-pipe", "--enable-unsafe-extension-debugging", url],
                                      preexec_fn=pre, close_fds=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            os.close(r1)
            os.close(w2)
            self.w, self.r, self.buf, self.n = w1, r2, b"", 0
            time.sleep(2.5)
            for e in exts:
                res = self.pipe("Extensions.loadUnpacked", {"path": e})
                self.ids[os.path.basename(e)] = (res.get("result") or {}).get("id")
                time.sleep(0.5)

    def pipe(self, method, params):
        self.n += 1
        os.write(self.w, json.dumps({"id": self.n, "method": method, "params": params}).encode() + b"\0")
        while True:
            while b"\0" not in self.buf:
                self.buf += os.read(self.r, 1 << 16)
            m, self.buf = self.buf.split(b"\0", 1)
            o = json.loads(m)
            if o.get("id") == self.n:
                return o

    def _find_ids(self, exts):
        # Cent: read the ids from the profile's Secure Preferences (path -> id)
        for _ in range(20):
            for t in targets():
                m = re.match(r"chrome-extension://([a-p]{32})/(\w+)\.js", t["url"])
                if m:
                    for e in exts:
                        if os.path.isfile(os.path.join(e, m.group(2) + ".js")) and not self.ids.get(os.path.basename(e)):
                            self.ids[os.path.basename(e)] = m.group(1)
            if all(self.ids.values()):
                return
            time.sleep(0.5)

    def kill(self):
        try:
            self.p.kill()
        except Exception:
            pass
        if WIN:
            try:
                import psutil
                for x in psutil.process_iter(["name", "cmdline"]):
                    if (x.info["name"] or "").lower() == "chrome.exe" and self.prof.lower() in " ".join(x.info["cmdline"] or []).lower():
                        x.kill()
            except Exception:
                pass
        time.sleep(1.5 if not WIN else 3)


# ---------------- stand-ins ----------------
def make_exts(run, lab):
    bridge = os.path.join(run, "bridge")
    shutil.copytree(os.path.join(ROOT, "extension"), bridge)
    for f in ("sw.js", "content.js", "manifest.json"):
        fp = os.path.join(bridge, f)
        s = open(fp, encoding="utf-8").read()
        open(fp, "w", encoding="utf-8").write(s.replace("127.0.0.1:47823", f"127.0.0.1:{MGR}").replace("127\\.0\\.0\\.1:47823", f"127\\.0\\.0\\.1:{MGR}"))
    browsec = os.path.join(run, "browsec")
    os.makedirs(browsec)
    # each test extension has its own worker file name: on Cent the ids are found from the worker targets (sw.js / bgb.js / bg.js)
    json.dump({"manifest_version": 3, "name": "Browsec VPN (HBM kill-switch stand-in)", "version": "1.0", "permissions": ["proxy"],
               "background": {"service_worker": "bgb.js"}}, open(os.path.join(browsec, "manifest.json"), "w"))
    open(os.path.join(browsec, "bgb.js"), "w").write(
        'const PAC = "const globalReturn=\\"us\\";function FindProxyForURL(u,h){ return \'PROXY %s:%d\'; }";\n'
        'chrome.proxy.settings.set({scope: "regular", value: {mode: "pac_script", pacScript: {data: PAC}}});\n' % (lab.ip, lab.pa))
    hm = os.path.join(run, "hideme")
    os.makedirs(hm)
    json.dump({"manifest_version": 3, "name": "hide.me Proxy", "version": "2.0.1", "permissions": ["proxy", "storage", "alarms"],
               "host_permissions": ["<all_urls>"], "background": {"service_worker": "bg.js"}, "action": {"default_popup": "popup.html"}},
              open(os.path.join(hm, "manifest.json"), "w"))
    open(os.path.join(hm, "bg.js"), "w").write("""
const S = { get: k => chrome.storage.sync.get(k), set: o => chrome.storage.sync.set(o) };
const LIST = { automatic: { name: "Automatic", host: "%(ip)s", port: %(pb)d }, usa: { name: "USA", host: "%(ip)s", port: %(pb)d },
               netherlands: { name: "Netherlands", host: "%(ip)s", port: %(pb)d }, switzerland: { name: "Switzerland", host: "%(ip)s", port: 1 } };
chrome.runtime.onMessage.addListener((m, s, send) => {
  (async () => {
    if (m && m.type === "refresh_servers") { await S.set({ _servers_list: LIST }); send({ ok: true }); return; }
    if (m && m.type === "connect_proxy") {
      const sel = (await S.get("_selected_server"))._selected_server || LIST.usa;
      await chrome.proxy.settings.set({ scope: "regular", value: { mode: "fixed_servers", rules: { singleProxy: { scheme: "http", host: sel.host, port: sel.port } } } });
      await S.set({ connected: true }); send({ ok: true }); return;
    }
    send(null);
  })();
  return true;
});
""" % {"ip": lab.ip, "pb": lab.pb})
    open(os.path.join(hm, "popup.html"), "w").write(
        '<!doctype html><html><head><meta charset="UTF-8"/><title>hide.me Proxy</title><script src="jq.js"></script></head>'
        '<body><div class="main"><label class="proxy_toggle"></label><div class="not_controllable" style="display:none">x</div></div></body></html>')
    # the stand-in's servers have no geography: its page answers the IP-country services with its server's country
    open(os.path.join(hm, "jq.js"), "w").write(
        "window.jQuery = function () {};\n(function () { const real = window.fetch.bind(window);\n"
        "  window.fetch = async function (u, o) { const s = String(u);\n"
        "    if (/ipinfo\\.io|api\\.country\\.is|ipwho\\.is/.test(s)) {\n"
        "      const g = await chrome.storage.sync.get(['_selected_server']); const n = String(((g || {})._selected_server || {}).name || '');\n"
        "      await real('https://hark.com/favicon.ico?hbmgeo=' + Date.now(), { mode: 'no-cors', cache: 'no-store' });\n"
        "      const cc = /usa|united/i.test(n) ? 'US' : /nether/i.test(n) ? 'NL' : 'CH';\n"
        "      return new Response(JSON.stringify({ country: cc, country_code: cc }), { status: 200, headers: { 'Content-Type': 'application/json' } }); }\n"
        "    return real(u, o); }; })();\n")
    vf._patch(hm)                       # the Manager's REAL hbm_auto.js (patch 5: kill-switch handshake)
    return bridge, browsec, hm


def precedence_probe(run, lab):
    """P0: measure the two facts the design relies on in THIS browser."""
    d = os.path.join(run, "p0")
    a = os.path.join(d, "a")
    b = os.path.join(d, "b")
    for x, nm, wf in ((a, "P0 older", "wa.js"), (b, "P0 newer", "wb.js")):
        os.makedirs(x)
        json.dump({"manifest_version": 3, "name": nm, "version": "1.0", "permissions": ["proxy"], "background": {"service_worker": wf}},
                  open(os.path.join(x, "manifest.json"), "w"))
        open(os.path.join(x, wf), "w").write(
            "self.setP = h => new Promise(r => chrome.proxy.settings.set({scope:'regular', value:{mode:'fixed_servers', rules:{singleProxy:{scheme:'http', host:h, port:1}}}}, () => r(chrome.runtime.lastError ? chrome.runtime.lastError.message : 'ok')));\n"
            "self.clr = () => new Promise(r => chrome.proxy.settings.clear({scope:'regular'}, () => r('ok')));\n"
            "self.get = () => chrome.proxy.settings.get({}).then(p => ({lvl: p.levelOfControl, host: ((p.value.rules||{}).singleProxy||{}).host || p.value.mode}));\n")
    br = Browser(os.path.join(run, "prof_p0"), [a, b], "about:blank")
    try:
        ia, ib = br.ids["a"], br.ids["b"]
        ev(ib, "setP('10.0.0.2')", "wb.js")
        r1 = ev(ia, "setP('10.0.0.1')", "wa.js")
        g1 = ev(ia, "get()", "wa.js")
        ev(ib, "clr()", "wb.js")
        g2 = ev(ia, "get()", "wa.js")
        check("P0 an OLDER extension's proxy set() is accepted while a newer one controls (stored, not effective)",
              r1 == "ok" and g1.get("lvl") == "controlled_by_other_extensions" and g1.get("host") == "10.0.0.2", [r1, g1])
        check("P0 ...and takes effect the moment the newer one clears (no gap: the blackhole design)", g2.get("lvl") == "controlled_by_this_extension" and g2.get("host") == "10.0.0.1", g2)
    finally:
        br.kill()


def scenario(run, lab, name, order_kind):
    bridge, browsec, hm = make_exts(os.path.join(run, name), lab)
    exts = [browsec, hm, bridge] if order_kind == "bridge_newest" else [bridge, browsec, hm]
    br = Browser(os.path.join(run, name, "prof"), exts, lab.url("/leakpage"))
    out = {}
    try:
        bid = br.ids["bridge"]
        time.sleep(2)
        # a Hark tab (paused by the switch) + the leak page (kept open, never paused: it is not Hark)
        ev(bid, "chrome.tabs.create({url: 'https://hark.com/robots.txt?hbm_hark=1', active: false}).then(t => t.id)")
        time.sleep(4)
        lab.mode("A", "normal")
        lab.mode("B", "normal")
        t0 = time.time()
        time.sleep(2.5)
        pre = lab.leak_rows(t0, time.time())
        check(f"{name} start: the leak page goes through 'Browsec' (proxy A), nothing direct",
              pre and all(r["via"] == "A" for r in pre), [len(pre), pre[:3]])
        lab.mode("A", "down")                 # Browsec "connected" but no internet
        time.sleep(1.5)
        t1 = time.time()
        res = ev(bid, "(self.HBM_TEST_GEO = 'US', vpnSwitch({order: ['hideme'], why: 'no internet', timeout_ms: 90000}))")
        t2 = time.time()
        time.sleep(3)
        t3 = time.time()
        steps = (res or {}).get("steps") or []
        print(f"   {name} steps:", *steps, sep="\n      ", flush=True)
        during = lab.leak_rows(t1, t2)
        after = lab.leak_rows(t2, t3)
        out.update(res=res, steps=steps, bid=bid)
        check(f"{name} vpnSwitch: hide.me USA proven -> ok, holder hide.me (ONE job, Browsec never tried)",
              res.get("ok") and res.get("holder") == "hide.me" and res.get("country") == "US" and not any("on Browsec" in s for s in steps), res.get("err"))
        hs = any("popup need_release" in s for s in steps)
        check(f"{name} the bridge holds NO proxy during the switch (no blackhole): hide.me never had to ask for a release",
              not hs and any("bridge holds no proxy" in s for s in steps) and not any("blackhole" in s for s in steps), steps)
        leaks = lab.leaks(t0, t3)
        check(f"{name} LEAK CHECK: ZERO probe requests reached the echo server DIRECTLY (before, during, after the switch)",
              not leaks, leaks[:5])
        check(f"{name} during the switch the probe got through only via the new VPN (B) after the release, never via a dead/direct path",
              all(r["via"] == "B" for r in during), [r["via"] for r in during][:20])
        check(f"{name} after the switch the probe goes through hide.me (proxy B)", after and all(r["via"] == "B" for r in after), [len(after)])
        ks_i = next((i for i, s in enumerate(steps) if "1 traffic BLOCKED" in s), 99)
        cl_i = next((i for i, s in enumerate(steps) if "2 Hark tabs closed: 1" in s), 99)
        off_i = next((i for i, s in enumerate(steps) if re.search(r"4 off: .*Browsec", s)), 99)
        con_i = next((i for i, s in enumerate(steps) if "5 hide.me: connecting USA" in s), 99)
        rel_i = next((i for i, s in enumerate(steps) if "kill switch OFF" in s), -1)
        us_i = next((i for i, s in enumerate(steps) if "test page through hide.me: loads, exit US" in s), 99)
        check(f"{name} the user's order: 1 block -> 2 Hark tabs closed -> 4 Browsec off -> 5 hide.me USA -> 6 US test page -> released",
              ks_i < cl_i < off_i < con_i < us_i < rel_i, [ks_i, cl_i, off_i, con_i, us_i, rel_i])
        tabs = ev(bid, "chrome.tabs.query({}).then(t => t.map(x => x.url || x.pendingUrl))")
        check(f"{name} the Hark tab was CLOSED during the switch and is open again on its URL", any("hbm_hark=1" in (u or "") for u in tabs)
              and cl_i < 99, [tabs, [s for s in steps if "Hark tabs" in s]])
        wr = ev(bid, "webrtcGet()")
        check(f"{name} WebRTC IP handling = disable_non_proxied_udp", (wr or {}).get("value") == "disable_non_proxied_udp", wr)
        rules = ev(bid, "chrome.declarativeNetRequest.getDynamicRules().then(r => r.length)")
        px = ev(bid, "ksProxyGet().then(g => ({ours: g.ours, mode: g.mode, lvl: g.lvl}))")
        check(f"{name} after success: no block rules left, the bridge holds no proxy (hide.me does)", rules == 0 and not px.get("ours") and px.get("mode") == "fixed_servers", [rules, px])
        if order_kind != "bridge_newest":
            return out
        # ---- K3: hide.me down too -> blocked ----
        lab.mode("B", "down")
        t4 = time.time()
        res3 = ev(bid, "(self.HBM_TEST_GEO = 'US', vpnSwitch({order: ['hideme'], why: 'no internet', timeout_ms: 60000}))")
        t5 = time.time()
        time.sleep(3)
        t6 = time.time()
        print("   K3 steps:", *((res3 or {}).get("steps") or []), sep="\n      ", flush=True)
        v3 = ev(bid, "vpnState(true)")
        ex = ev(bid, "chrome.management.getAll().then(a => a.filter(x => x.id !== chrome.runtime.id && x.permissions.includes('proxy')).map(x => [x.name, x.enabled]))")
        got = lab.leak_rows(t5, t6)
        check("K3 hide.me down -> ok:false, blocked:true, short 'no internet via hide.me' / 'hide.me didn't connect'; vpnState 'blocked'",
              not res3.get("ok") and res3.get("blocked") and v3.get("state") == "blocked" and res3.get("short") in ("no internet via hide.me", "hide.me didn't connect"),
              [res3.get("err"), res3.get("short"), v3.get("state")])
        check("K3 LEAK CHECK while blocked: zero direct, and NO probe request arrives at all after the switch gave up", not lab.leaks(t4, t6) and not got, [len(got), got[:3]])
        check("K3 Browsec and hide.me are both switched off (nothing half-on)", not any(en for _n, en in ex), ex)
        # ---- K5: bridge restart while blocked (its service worker is stopped and started again: ksBoot runs) ----
        try:
            pg = [t for t in targets() if t["type"] == "page"]
            ws = websocket.create_connection(pg[0]["webSocketDebuggerUrl"], timeout=20, suppress_origin=True)
            call(ws, "ServiceWorker.enable")
            call(ws, "ServiceWorker.stopAllWorkers")
            ws.close()
        except Exception as e:
            print("   K5 stop workers:", e, flush=True)
        time.sleep(2)
        t7 = time.time()
        time.sleep(3)
        v5 = ev(bid, "vpnState(false)")
        check("K5 bridge reloaded while blocked -> still 'blocked', zero direct", v5.get("state") == "blocked" and not lab.leaks(t7, time.time()), v5.get("state"))
        # ---- K4: hide.me back -> switch -> released ----
        lab.mode("B", "normal")
        t8 = time.time()
        res4 = ev(bid, "(self.HBM_TEST_GEO = 'US', vpnSwitch({order: ['hideme'], why: 'retry while blocked', timeout_ms: 90000}))")
        time.sleep(3)
        t9 = time.time()
        aft = lab.leak_rows(t9 - 2.5, t9)
        check("K4 from blocked, hide.me back -> vpnSwitch ok, released, probe via B, zero direct over the whole run",
              res4.get("ok") and aft and all(r["via"] == "B" for r in aft) and not lab.leaks(t0, time.time()), [res4.get("err"), len(aft)])
        return out
    finally:
        br.kill()


def real_hideme(run, lab, patched):
    """K6 / K7: the REAL hide.me package (downloaded from the Chrome Web Store update service, unpacked with its store id)."""
    name = "K6" if patched else "K7"
    d = os.path.join(run, name)
    os.makedirs(d)
    bridge, browsec, _hm = make_exts(d, lab)
    vf.tool_dir = lambda: os.path.join(BASE, "tool")      # the test's own download folder (never the Manager's)
    pkg, err = vf.ensure_package()
    if not pkg:
        not_run(f"{name} real hide.me", f"package: {err}")
        return
    hm = os.path.join(d, "hideme_real")
    shutil.copytree(pkg, hm)
    if not patched:                                        # like the Web Store copy: no Manager page script
        pop = os.path.join(hm, "popup.html")
        open(pop, "w", encoding="utf-8").write(open(pop, encoding="utf-8").read().replace('<script src="./hbm_auto.js"></script>', ""))
        os.remove(os.path.join(hm, "hbm_auto.js"))
    exts = [browsec, hm, bridge]                           # the bridge NEWEST (installed / updated after hide.me)
    br = Browser(os.path.join(d, "prof"), exts, lab.url("/leakpage"))
    try:
        bid = br.ids["bridge"]
        time.sleep(2)
        ex = ev(bid, "chrome.management.getAll().then(a => a.filter(x => x.permissions.includes('proxy')).map(x => [x.name, x.id, x.enabled, x.installType]))")
        check(f"{name} the REAL hide.me is loaded with its store id ({'Manager patch 6' if patched else 'NO patch, like the Web Store copy'})",
              any(x[1] == vf.HIDEME_ID for x in ex) and (not patched or vf.PATCH_VER == "6"), ex)
        # the user's state after the update: the 1.0.39 bridge left its blackhole PAC set -> the new bridge start clears it
        ev(bid, "chrome.proxy.settings.set({scope:'regular', value: KS_PAC}).then(() => 1)")
        b0 = ev(bid, "ksProxyGet().then(g => g.ours)")
        ev(bid, "ksBoot().then(() => 1)")
        b1 = ev(bid, "ksProxyGet().then(g => ({ours: g.ours, lvl: g.lvl, mode: g.mode}))")
        check(f"{name} an old 1.0.39 blackhole of the bridge is cleared at the bridge start (it outranked hide.me)", b0 is True and not b1.get("ours"), [b0, b1])
        ev(bid, "chrome.storage.local.remove('hbm_test_geo').then(() => (self.HBM_TEST_GEO = undefined, 1))")   # REAL geo only
        ev(bid, "chrome.tabs.create({url: 'https://hark.com/robots.txt?hbm_hark=1', active: false}).then(t => t.id)")
        time.sleep(4)
        lab.mode("A", "normal")
        lab.mode("B", "normal")
        lab.mode("A", "down")                              # Browsec "connected" but no internet
        time.sleep(1.5)
        t1 = time.time()
        res = ev(bid, "vpnSwitch({order: ['hideme'], why: 'no internet', timeout_ms: 120000})", timeout=600)
        t2 = time.time()
        steps = (res or {}).get("steps") or []
        print(f"   {name} REAL steps:", *steps, sep="\n      ", flush=True)
        direct = lab.leaks(t1, t2 - 0.3)
        check(f"{name} LEAK CHECK (REAL hide.me): ZERO direct probe requests from the start of the block to the release", not direct, direct[:5])
        check(f"{name} the bridge never held the proxy: no 'another extension controls' release needed for the bridge",
              any("bridge holds no proxy" in x for x in steps) and not any("blackhole" in x for x in steps), steps)
        if patched:
            px = ev(bid, "ksProxyGet().then(g => ({ours: g.ours, mode: g.mode, lvl: g.lvl}))")
            time.sleep(2)              # the reopened Hark tab may still be loading (url '' + pendingUrl)
            tabs = ev(bid, "chrome.tabs.query({}).then(t => t.map(x => x.url || x.pendingUrl))")
            if res.get("ok"):
                check("K6 REAL hide.me USA connected with the bridge NEWEST: ok, holder hide.me, exit US (real geo through hide.me)",
                      res.get("holder") == "hide.me" and res.get("country") == "US" and px.get("mode") == "fixed_servers" and not px.get("ours"), [res.get("err"), px])
                check("K6 Hark tab back, block rules removed", any("hbm_hark=1" in (u or "") for u in tabs)
                      and ev(bid, "chrome.declarativeNetRequest.getDynamicRules().then(r => r.length)") == 0, tabs)
                time.sleep(3)
                after = lab.leak_rows(t2, time.time())
                print(f"   K6 after release: {len(after)} probe rows, vias {sorted(set(str(r.get('via')) for r in after))} "
                      "(the probe targets a LAN address: hide.me's own bypass list may send LAN traffic direct; that is not the public IP)", flush=True)
            else:
                check("K6 REAL hide.me USA connected with the bridge NEWEST", False, [res.get("err"), steps[-6:]])
                v = ev(bid, "vpnState(false)")
                check("K6 ...if it failed it stayed BLOCKED (never direct)", v.get("state") == "blocked" and not lab.leaks(t1, time.time()), v.get("state"))
        else:
            v = ev(bid, "vpnState(false)")
            check("K7 REAL hide.me WITHOUT the Manager's page script (Web Store copy): the page never answers -> need_install (the Manager loads its copy)",
                  res.get("need_install") and not res.get("ok") and any("did not answer" in x for x in steps), [res, steps[-4:]])
            check("K7 ...meanwhile traffic stays BLOCKED (rules on, Hark tab closed), zero direct", v.get("state") == "blocked"
                  and not lab.leaks(t1, time.time()) and not any("hbm_hark=1" in (u or "") for u in ev(bid, "chrome.tabs.query({}).then(t => t.map(x => x.url || x.pendingUrl))")), v.get("state"))
    finally:
        br.kill()


def main():
    run = os.path.join(BASE, time.strftime("run_%H%M%S"))
    os.makedirs(run)
    if not os.path.isfile(BROWSER):
        not_run("all", f"browser not found: {BROWSER}")
        return
    lab = LeakLab(os.path.join(run, "lab.jsonl")).start()
    print(f"   leak lab on {lab.ip}: echo {lab.echo_port}, A {lab.pa}, B {lab.pb}; browser {BROWSER}", flush=True)
    try:
        precedence_probe(run, lab)
    except Exception as e:
        check("P0 precedence probe ran", False, repr(e))
    only = (os.environ.get("HBM_KS_ONLY") or "").split(",")
    for name, kind in (("K1", "bridge_newest"), ("K2", "bridge_oldest")):
        if only != [""] and name not in only:
            continue
        try:
            scenario(run, lab, name, kind)
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(f"{name} scenario ran without an error", False, repr(e))
    for name, patched in (("K6", True), ("K7", False)):
        if only != [""] and name not in only:
            continue
        try:
            real_hideme(run, lab, patched)
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(f"{name} scenario ran without an error", False, repr(e))
    lab.stop()


if __name__ == "__main__":
    try:
        main()
    finally:
        print(f"SUMMARY {sum(R)}/{len(R)} PASS, {len(NR)} NOT RUN: {NR}")
    sys.exit(0 if R and all(R) else 1)
