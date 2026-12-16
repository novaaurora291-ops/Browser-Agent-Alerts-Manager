// node tests/sw_vpn.test.js -- the bridge's VPN look (extension/sw.js vpnState), read-only, in a node vm with a stubbed
// chrome API. v1.0.34: a verified country survives a worker restart for the SAME proxy setup, a changed setup is never
// covered by an old result, one retry before Unknown, no proxy -> off.
// v1.0.35: Browsec answers its servers' proxy-auth (407) only for requests it can SEE; Chrome hides this extension's
// own worker fetch from it, so the look now runs first inside an open hark.com tab (chrome.scripting, a page request):
//   worker fetch fails + page works -> on + country; IP services blocked but the page's own site loads -> "VPN on"
//   (country from the PAC, else ""); NOTHING loads in the page + worker fails -> "noinet" (never masked as on, not even
//   by a verified country of the same setup); the hark tab shows Chrome's error page -> "noinet"; no hark tab -> the
//   v1.0.34 rule / "no page check"; PAC / fixed_servers country parse. Nothing toggles the VPN (chrome.proxy.set refused).
// v1.0.36 VPN fallback (hide.me): which VPN holds the proxy (badge name), the real internet test (page + test tab,
//   2 tries), vpnFallback (Browsec off, hide.me on, its popup tab with ?hbm_auto=1, state read from the tab title,
//   tab closed, needs-install / failure answers) and vpnBack (hide.me off, Browsec on).
// v1.0.38 Refresh recovery: visible steps (Browsec's page in front for the reconnect, the test page active and kept,
//   one tab per kind, rec_end closes them or keeps the failing one), Browsec switched OFF -> switched ON, exts listed.
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const src = fs.readFileSync(path.join(__dirname, "..", "extension", "sw.js"), "utf8");
const out = [];
const ok = (n, c, e) => { out.push(`${c ? "PASS" : "FAIL"} ${n} :: ${JSON.stringify(e === undefined ? "" : e).slice(0, 300)}`); };
const IPRE = /country\.is|ipinfo|ipwho|ipapi/;
const ipBody = (u, cc) => ({ ok: true, json: async () => ({ [/country\.is|ipinfo/.test(u) ? "country" : "country_code"]: cc }) });

function worker(env) {
  const noop = () => new Proxy(function () {}, { get: (t, k) => (k === "then" ? undefined : noop()), apply: () => Promise.resolve(undefined) });
  // the page the bridge injects into: its own fetch (a page request the VPN extension sees) + location
  const pageFetch = async (u) => {
    u = String(u);
    if (IPRE.test(u)) { env.pageIpCalls++; if (env.page !== "ok") throw new TypeError("Failed to fetch"); return ipBody(u, env.country); }
    if (u.startsWith("https://hark.com/")) { env.pageSiteCalls++; if (env.page === "dead") throw new TypeError("Failed to fetch"); return { ok: true }; }
    if (/google\.com\/generate_204|example\.com/.test(u)) { env.netCalls = (env.netCalls || 0) + 1; if (env.page === "dead") throw new TypeError("Failed to fetch"); return { ok: false, type: "opaque" }; }
    throw new TypeError("Failed to fetch");
  };
  const chrome = new Proxy({}, { get: (t, k) => {
    if (k === "proxy") return { settings: { get: async () => JSON.parse(JSON.stringify(env.proxy)), set: () => { env.setCalls++; }, clear: () => { env.setCalls++; }, onChange: { addListener() {} } } };
    if (k === "storage") return { local: { get: async k2 => { const o = {}; [].concat(k2).forEach(x => { if (x in env.store) o[x] = JSON.parse(JSON.stringify(env.store[x])); }); return o; },
                                         set: async o => { Object.assign(env.store, JSON.parse(JSON.stringify(o))); },
                                         remove: async k2 => { [].concat(k2).forEach(x => { delete env.store[x]; }); } }, onChanged: { addListener() {} } };
    if (k === "runtime") return { id: "hbmtest", getManifest: () => ({ version: "1.0.35" }), getURL: p => "chrome-extension://hbmtest/" + p,
                                  onMessage: { addListener() {} }, onStartup: { addListener() {} }, onInstalled: { addListener() {} }, reload() {} };
    if (k === "management") return { getAll: async () => JSON.parse(JSON.stringify(env.mgmt || [])),
                                     setEnabled: async (id, on) => { const x = (env.mgmt || []).find(m => m.id === id); if (x) { x.enabled = on; env.mgmtLog.push((on ? "on " : "off ") + x.name); if (env.onEnable) env.onEnable(x, on); } } };
    if (k === "tabs") return new Proxy({ query: async q => JSON.parse(JSON.stringify((q && q.url === "https://hark.com/*") ? env.tabs : env.tabs.concat(env.extra || []))),
                                         create: async o => { const t = { id: 900 + (env.created || []).length, url: o.url, status: "complete", title: "", active: !!o.active }; (env.created = env.created || []).push(t); env.extra = (env.extra || []).concat([t]); return t; },
                                         get: async id => { const t = (env.extra || []).find(x => x.id === id); if (!t) throw new Error("no tab"); if (env.titleSeq && t.url.includes("hbm_auto=1")) t.title = env.titleSeq.length > 1 ? env.titleSeq.shift() : env.titleSeq[0]; if (env.onTitle) env.onTitle(t.title); return JSON.parse(JSON.stringify(t)); },
                                         remove: async id => { env.removed = (env.removed || []).concat([id]); env.extra = (env.extra || []).filter(x => x.id !== id); },
                                         update: async (id, o) => { env.updated = (env.updated || []).concat([[id, o]]); env.updOrder = (env.removed || []).length; return { id }; } },
                                       { get: (t2, k2) => t2[k2] || noop() });
    if (k === "scripting") return { executeScript: async ({ target, world, func, args }) => {
      env.injects.push({ tabId: target.tabId, world });
      if (target.tabId >= 900) { if (env.page === "dead") throw new Error("Frame with ID 0 is showing error page"); return [{ result: "Example Domain" }]; }
      if (env.page === "errpage") throw new Error("Frame with ID 0 is showing error page");
      const f = vm.runInNewContext("(" + func.toString() + ")", { fetch: pageFetch, location: { origin: "https://hark.com" }, AbortController, setTimeout, clearTimeout, Date, String, JSON, Promise });
      return [{ result: await f(...(args || [])) }];
    } };
    return noop();
  } });
  const fetch = async (u) => {
    if (IPRE.test(String(u))) {
      env.ipCalls++;
      if (env.ipFail) throw new TypeError("Failed to fetch");
      return ipBody(String(u), env.country);
    }
    throw new Error("no manager in this test");          // the bridge's posts to the Manager
  };
  const ctx = { chrome, fetch, console: { log() {}, warn() {}, error() {} }, setTimeout: (f, ms) => setTimeout(f, Math.min(ms, 30)), clearTimeout, setInterval: () => 0,
                clearInterval() {}, AbortController, URL, TextEncoder, TextDecoder, atob, btoa, Date, Math, JSON, Promise, Object, Array, String, Number };
  ctx.self = ctx; ctx.globalThis = ctx;
  vm.createContext(ctx);
  vm.runInContext(src, ctx);
  return ctx;
}
// Browsec-like PAC (its real shape: const countries={...};const globalReturn="nl"; ... FindProxyForURL)
const BPAC = (cc, host) => ({ levelOfControl: "controlled_by_other_extensions", value: { mode: "pac_script", pacScript: { data:
  `const countries={"${cc || "de"}":"HTTPS ${host}:443; HTTPS ${host.replace(/\d+/, "9")}:443"};const globalReturn=${cc ? JSON.stringify(cc) : "null"};function FindProxyForURL(url,host){return globalReturn?countries[globalReturn]:"DIRECT";}` } } });
const PAC = (host) => ({ levelOfControl: "controlled_by_other_extensions", value: { mode: "pac_script", pacScript: { data: "function FindProxyForURL(){return 'HTTPS " + host + ":443';}" } } });
const HARK = [{ id: 7, url: "https://hark.com/chat", status: "complete", active: true }];
const fresh = (o) => Object.assign({ proxy: PAC("us1.browsec.net"), store: {}, country: "US", ipFail: false, ipCalls: 0, pageIpCalls: 0, pageSiteCalls: 0,
                                    setCalls: 0, tabs: HARK, page: "ok", injects: [] }, o);

(async () => {
  // ---------- v1.0.34 behaviour kept ----------
  const env = fresh({ tabs: [] });
  let W = worker(env);
  let v = await W.vpnState(false);
  ok("no hark tab, worker lookup works -> on · US (via sw)", v.state === "on" && v.country === "US" && v.via === "sw", v);
  ok("the verified country is kept per proxy setup in chrome.storage.local", env.store.hbm_vpn_good && env.store.hbm_vpn_good.country === "US", env.store.hbm_vpn_good);
  env.ipFail = true;
  W = worker(env);
  v = await W.vpnState(false);
  ok("no hark tab: worker restart + failing worker lookups, SAME proxy setup -> still on · US (held_last, v1.0.34 rule)", v.state === "on" && v.country === "US" && v.held_last, v);
  env.proxy = PAC("de3.browsec.net");
  W = worker(env);
  v = await W.vpnState(false);
  ok("no hark tab, different setup + failing worker lookups -> unknown 'no page check' (never an old country)", v.state === "unknown" && v.why === "no page check", v);
  env.ipFail = false; env.country = "DE";
  v = await W.vpnState(true);
  ok("refresh with working lookups -> on · DE", v.state === "on" && v.country === "DE", v);

  // ---------- v1.0.35: page-context look ----------
  const e2 = fresh({ proxy: BPAC("nl", "nl12.cachequick.live"), ipFail: true, country: "NL" });
  W = worker(e2);
  v = await W.vpnState(true);
  ok("worker fetch FAILS (Browsec cannot see it) but the hark.com page lookup works -> on · NL via page", v.state === "on" && v.country === "NL" && v.via === "page", v);
  ok("the page lookup ran in the hark.com tab, ISOLATED world first", e2.injects.length >= 1 && e2.injects[0].tabId === 7 && e2.injects[0].world === "ISOLATED", e2.injects);
  ok("page lookup answered -> no worker fetch needed", e2.ipCalls === 0, e2.ipCalls);

  const e3 = fresh({ proxy: BPAC("nl", "nl12.cachequick.live"), ipFail: true, page: "ipfail" });
  W = worker(e3);
  v = await W.vpnState(true);
  ok("IP services blocked everywhere but the page's own site loads -> 'VPN on', country from Browsec's PAC (NL), why 'country check blocked'",
     v.state === "on" && v.country === "NL" && v.via === "pac" && v.why === "country check blocked" && e3.pageSiteCalls >= 1, v);
  ok("…and that is NOT 'Proxy not answering' (no unknown state)", v.state !== "unknown", v.state);

  const e4 = fresh({ proxy: PAC("proxy.example.com"), ipFail: true, page: "ipfail" });
  W = worker(e4);
  v = await W.vpnState(true);
  ok("same, but no country in the proxy setup -> 'VPN on' with country '' (Manager shows 'VPN on')", v.state === "on" && v.country === "" && v.why === "country check blocked", v);

  // no internet: Browsec says connected, nothing loads through its server
  const e5 = fresh({ proxy: BPAC("nl", "nl12.cachequick.live"), country: "NL" });
  W = worker(e5);
  v = await W.vpnState(true);
  ok("setup verified once (on · NL)", v.state === "on" && v.country === "NL", v);
  e5.page = "dead"; e5.ipFail = true;
  v = await W.vpnState(true);
  ok("page loads NOTHING through the proxy + worker fails -> 'noinet' (NOT masked by the verified NL of the same setup)", v.state === "noinet" && v.why === "no internet through vpn", v);
  W = worker(e5);
  v = await W.vpnState(false);
  ok("…also after a worker restart (the stored good country never hides 'no internet')", v.state === "noinet", v);
  ok("'noinet' was retried once before it showed", e5.pageSiteCalls >= 2, e5.pageSiteCalls);

  const e6 = fresh({ proxy: BPAC("de", "de176.staticvaultcdn.xyz"), ipFail: true, page: "errpage" });
  W = worker(e6);
  v = await W.vpnState(true);
  ok("the hark.com tab shows Chrome's error page (could not load) + worker fails -> 'noinet'", v.state === "noinet", v);

  const e7 = fresh({ proxy: BPAC("de", "de176.staticvaultcdn.xyz"), page: "dead", ipFail: false, country: "DE" });
  W = worker(e7);
  v = await W.vpnState(true);
  ok("page check fails but the worker lookup works -> on · DE (the proxy does work)", v.state === "on" && v.country === "DE" && v.via === "sw", v);

  const e8 = fresh({ proxy: { levelOfControl: "controllable_by_this_extension", value: { mode: "system" } } });
  W = worker(e8);
  v = await W.vpnState(true);
  ok("no VPN proxy -> off (no page injection, no lookup)", v.state === "off" && e8.injects.length === 0 && e8.ipCalls === 0, v);
  const e9 = fresh({ proxy: { levelOfControl: "controllable_by_this_extension", value: { mode: "direct" } } });
  W = worker(e9);
  v = await W.vpnState(false);
  ok("direct -> off", v.state === "off", v);

  // ---------- PAC / fixed_servers country parse (no network) ----------
  W = worker(fresh({}));
  const pc = p => W.pacCountry(p);
  const fixed = host => ({ value: { mode: "fixed_servers", rules: { singleProxy: { scheme: "https", host, port: 443 } } } });
  const cases = [
    ["Browsec PAC globalReturn nl", pc(BPAC("nl", "nl12.cachequick.live")), "NL"],
    ["Browsec PAC globalReturn uk -> GB", pc(BPAC("uk", "uk3.speedcdn.me")), "GB"],
    ["Browsec PAC globalReturn eu (region) -> EU", pc(BPAC("eu", "eu26.fastassetnode.click")), "EU"],
    ["Browsec PAC globalReturn null (smart rules only) -> ''", pc(BPAC(null, "de1.x.com")), ""],
    ["plain PAC host de176.staticvaultcdn.xyz -> DE", pc(PAC("de176.staticvaultcdn.xyz")), "DE"],
    ["fixed_servers host us12.vpn.example -> US", pc(fixed("us12.vpn.example")), "US"],
    ["fixed_servers host proxy.example.com -> ''", pc(fixed("proxy.example.com")), ""],
    ["no proxy -> ''", pc({ value: { mode: "system" } }), ""]];
  for (const [n, got, want] of cases) ok("PAC parse: " + n, got === want, got);
  const all = [env, e2, e3, e4, e5, e6, e7, e8, e9];
  ok("read-only: the VPN / proxy was never changed", all.every(e => e.setCalls === 0), all.map(e => e.setCalls));
  ok("page lookups only ever went into the hark.com tab", all.every(e => e.injects.every(i => i.tabId === 7)), all.map(e => e.injects.length));
  // ---------- v1.0.36 VPN fallback (hide.me) ----------
  const BROWSEC = { id: "omghfjlpggmjjaagoclmmobgdodcjboh", name: "Browsec VPN - Free VPN for Chrome", type: "extension", enabled: true, permissions: ["proxy", "management"] };
  const HIDEME = { id: "ohjocgmpmlfahafbipehkhbaacoemojp", name: "hide.me Proxy", type: "extension", enabled: false, permissions: ["proxy", "management"] };
  const fixedU = { levelOfControl: "controlled_by_other_extensions", value: { mode: "fixed_servers", rules: { singleProxy: { scheme: "socks5", host: "213.111.146.36", port: 14877 } } } };
  const mk = o => fresh(Object.assign({ mgmt: [Object.assign({}, BROWSEC), Object.assign({}, HIDEME)], mgmtLog: [], proxy: BPAC("nl", "nl12.cachequick.live"), country: "NL" }, o));
  let f1 = mk({});
  W = worker(f1);
  v = await W.vpnState(true);
  ok("holder: only Browsec enabled -> badge names Browsec", v.state === "on" && /Browsec/.test(v.ext), v);
  f1.mgmt[1].enabled = true; f1.proxy = fixedU;
  v = await W.vpnState(true);
  ok("holder: Browsec + hide.me both enabled, fixed_servers -> 'hide.me'", v.ext === "hide.me", v);
  f1.mgmt[0].enabled = false;
  v = await W.vpnState(true);
  ok("holder: only hide.me enabled -> 'hide.me'", v.ext === "hide.me", v);
  // real internet test
  let f2 = mk({});
  W = worker(f2);
  let nt = await W.vpnNetTest(2);
  ok("net test: page in the hark tab loads google generate_204 -> ok after ONE try", nt.ok && nt.tries.length === 1 && nt.tries[0].via === "hark tab", nt);
  f2.page = "dead";
  nt = await W.vpnNetTest(2);
  ok("net test: nothing loads (page + test tab error page) -> fails only after 2 tries", !nt.ok && nt.tries.length === 2 && nt.tries.every(t => !t.net), nt);
  ok("net test: the test tab was closed again", (f2.created || []).every(t => (f2.removed || []).includes(t.id)), [f2.created, f2.removed]);
  let f3 = mk({ tabs: [] });
  W = worker(f3);
  nt = await W.vpnNetTest(2);
  ok("net test with no hark tab: a background test tab (example.com) loads -> ok", nt.ok && nt.tries[0].via === "test tab", nt);
  // fallback: hide.me not loaded
  let f4 = mk({ mgmt: [Object.assign({}, BROWSEC)] });
  W = worker(f4);
  let fb = await W.vpnFallback({ country: "NL" });
  ok("fallback without hide.me in the profile -> need_install (nothing turned off)", !fb.ok && fb.need_install && f4.mgmtLog.length === 0, [fb, f4.mgmtLog]);
  // fallback: happy path
  let f5 = mk({ titleSeq: ["HBM:start:NL", "HBM:servers:netherlands,usa,switzerland", "HBM:connect:netherlands", "HBM:testing:netherlands 213.111.146.36:14877", "HBM:connected:NL|Netherlands via hark.com"] });
  f5.onTitle = t => { if (/connected/.test(t)) f5.proxy = fixedU; };
  W = worker(f5);
  fb = await W.vpnFallback({ country: "NL", timeout_ms: 20000 });
  ok("fallback: Browsec turned off, hide.me on (in that order)", f5.mgmtLog[0] === "off " + BROWSEC.name && f5.mgmtLog[1] === "on " + HIDEME.name, f5.mgmtLog);
  ok("fallback: hide.me's popup opened as a tab with ?hbm_auto=1&cc=NL", f5.created && /^chrome-extension:\/\/ohjocgmpmlfahafbipehkhbaacoemojp\/popup\.html\?hbm_auto=1&cc=NL/.test(f5.created[0].url), f5.created);
  ok("fallback: connected (title) + hide.me holds fixed_servers -> ok, country NL", fb.ok && fb.state === "connected" && fb.country === "NL", fb);
  ok("fallback: steps logged (popup states)", fb.steps.some(x => /popup testing/.test(x)) && fb.steps.some(x => /popup connected/.test(x)), fb.steps);
  ok("fallback: popup tab closed afterwards", (f5.removed || []).includes(f5.created[0].id), f5.removed);
  ok("fallback: the popup tab opens in the FOREGROUND (active: true)", f5.created[0].active === true, f5.created[0]);
  ok("fallback: the tab the user was on (hark tab 7) is made active again after the popup tab closed", JSON.stringify(f5.updated) === JSON.stringify([[7, { active: true }]]) && f5.updOrder >= 1, [f5.updated, f5.updOrder]);
  ok("fallback: the VPN it turned off is remembered for Back to Browsec", JSON.stringify(f5.store.hbm_vpn_prev) === JSON.stringify([BROWSEC.id]), f5.store.hbm_vpn_prev);
  ok("fallback never sets a proxy itself", f5.setCalls === 0, f5.setCalls);
  // fallback: hide.me does not connect
  let f6 = mk({ titleSeq: ["HBM:start:any", "HBM:connect:usa", "HBM:retry:USA: connected but nothing loads through it", "HBM:fail:hide.me did not give internet (Switzerland: proxy error shown in hide.me)"] });
  f6.onTitle = t => { if (/connect:/.test(t)) f6.proxy = fixedU; };     // hide.me holds the proxy, but its page says error
  W = worker(f6);
  fb = await W.vpnFallback({ country: "", timeout_ms: 20000 });
  ok("fallback: popup reports fail (error shown / nothing loads) -> ok false with its reason, even though hide.me holds the proxy", !fb.ok && fb.state === "fail" && /did not give internet/.test(fb.err), fb);
  ok("fallback fail: the user's tab is active again too", JSON.stringify(f6.updated) === JSON.stringify([[7, { active: true }]]), f6.updated);
  // fallback: popup never answers -> timeout
  let f7 = mk({ titleSeq: ["hide.me"] });
  W = worker(f7);
  fb = await W.vpnFallback({ timeout_ms: 300 });
  ok("fallback: no answer from the popup -> timeout fail (tab closed)", !fb.ok && /timeout/.test(fb.err) && (f7.removed || []).length >= 1, fb);
  // back to Browsec
  W = worker(f5);
  const bk = await W.vpnBack();
  ok("back: hide.me off, Browsec on again", bk.ok && f5.mgmt[1].enabled === false && f5.mgmt[0].enabled === true && /Browsec/.test(bk.names[0]), [bk, f5.mgmt.map(x => x.enabled)]);
  ok("back: the remembered list is cleared", !("hbm_vpn_prev" in f5.store) || f5.store.hbm_vpn_prev === undefined, f5.store);
  ok("our bridge never turns itself off (never in the management list it changes)", ![f1, f4, f5, f6, f7].some(e => e.mgmtLog.some(l => /Hark/.test(l))), "");

  // ---------- v1.0.36 hbm_auto.js (the script the Manager adds to its hide.me copy), in a vm with hide.me stubbed ----------
  const py = fs.readFileSync(path.join(__dirname, "..", "hark_manager", "vpn_fallback.py"), "utf8");
  const AUTO = py.slice(py.indexOf('HBM_AUTO_JS = r"""') + 18, py.lastIndexOf('"""'));
  const LIST = { automatic: { name: "Automatic", host: "1.1.1.1", port: 1 }, hideme: { name: "hide.me SOCKS", host: "2.2.2.2", port: 2 },
                 netherlands: { name: "Netherlands", host: "213.111.146.36", port: 14877 }, usa: { name: "USA", host: "107.150.41.226", port: 32245 },
                 switzerland: { name: "Switzerland", host: "185.195.71.218", port: 43577 } };
  const CCOF = { netherlands: "NL", usa: "US", switzerland: "CH" };
  async function auto(o) {
    const e = Object.assign({ titles: [], sync: { _servers_list: JSON.parse(JSON.stringify(LIST)), connected: false }, lvl: "controllable_by_this_extension", mode: "system", host: "",
                              works: { netherlands: true, usa: true, switzerland: true }, errLabel: false, msgs: [] }, o);
    const doc = { set title(t) { e.titles.push(t); }, get title() { return e.titles[e.titles.length - 1] || ""; },
                  querySelector: sel => (sel === "label.proxy_toggle.error" && e.errLabel) ? {} : null };
    const sel = () => { const s2 = e.sync._selected_server; return Object.keys(LIST).find(k => s2 && LIST[k].host === s2.host) || ""; };
    const chrome = {
      runtime: { lastError: undefined, sendMessage: (m, cb) => { e.msgs.push(m.type); setTimeout(() => {
        if (m.type === "connect_proxy") {
          if (e.connectFails) { e.sync._error_state = "proxy_error"; e.sync._error_message = "Error Setting Regular Proxy"; }
          else { e.mode = "fixed_servers"; e.lvl = "controlled_by_this_extension"; e.host = e.sync._selected_server.host; e.sync.connected = true; }
        }
        cb({ ok: true }); }, 1); } },
      storage: { sync: { get: (k, cb) => { const o2 = {}; k.forEach(x => { if (x in e.sync) o2[x] = JSON.parse(JSON.stringify(e.sync[x])); }); cb(o2); },
                         set: (o2, cb) => { Object.assign(e.sync, JSON.parse(JSON.stringify(o2))); cb && cb(); }, remove: (k, cb) => { k.forEach(x => delete e.sync[x]); cb && cb(); } },
                 local: { get: (k, cb) => cb({}), set: (o2, cb) => cb && cb(), remove: (k, cb) => cb && cb() } },
      proxy: { settings: { get: (q, cb) => cb({ levelOfControl: e.lvl, value: e.mode === "fixed_servers" ? { mode: e.mode, rules: { singleProxy: { scheme: "socks5", host: e.host, port: 1 } } } : { mode: e.mode } }) } } };
    const fetch = async (u, opt) => {
      const id = sel();
      if (e.mode !== "fixed_servers" || !e.works[id]) throw new TypeError("Failed to fetch");
      if (/ipinfo|country\.is|ipwho/.test(u)) return { ok: true, json: async () => ({ country: e.exit || CCOF[id], country_code: e.exit || CCOF[id] }) };
      return { ok: false, type: "opaque" };
    };
    let done; const fin = new Promise(r => { done = r; });
    const ctx = { chrome, fetch, document: doc, location: { search: "?hbm_auto=1&cc=" + (e.cc || "") }, window: { jQuery: function () {} }, URLSearchParams, AbortController,
                  getComputedStyle: () => ({ display: "block", visibility: "visible" }), console, Date, Math, JSON, Promise, Object, Array, String, Number,
                  setTimeout: (f, ms) => setTimeout(f, Math.min(ms, 3)), clearTimeout };
    vm.createContext(ctx); vm.runInContext(AUTO, ctx);
    const end = Date.now() + 8000;
    while (Date.now() < end && !/^HBM:(connected|fail)/.test(doc.title)) await new Promise(r => setTimeout(r, 5));
    return Object.assign(e, { last: doc.title });
  }
  let a = await auto({ cc: "NL" });
  ok("hbm_auto: Browsec country NL free on hide.me -> Netherlands, real page load works -> connected NL", /^HBM:connected:NL\|Netherlands via hark\.com$/.test(a.last) && a.msgs.includes("refresh_servers") && a.msgs.includes("connect_proxy"), a.titles);
  a = await auto({ cc: "PK" });
  ok("hbm_auto: Browsec country PK (not free) -> USA, connected US", /^HBM:connected:US\|USA/.test(a.last), a.titles);
  a = await auto({ cc: "NL", works: { netherlands: false, usa: true, switzerland: true } });
  ok("hbm_auto: NL holds the proxy but NOTHING loads -> NOT connected there; next free location USA works -> connected US", /^HBM:connected:US/.test(a.last) && a.titles.some(t => /^HBM:retry:Netherlands: connected but nothing loads/.test(t)), a.titles);
  a = await auto({ cc: "NL", errLabel: true });
  ok("hbm_auto: hide.me's popup shows its proxy error (red toggle) -> never 'connected', ends 'fail'", /^HBM:fail:/.test(a.last) && !a.titles.some(t => /^HBM:connected/.test(t)) && /proxy error shown/.test(a.last), a.titles);
  a = await auto({ cc: "", works: { netherlands: false, usa: false, switzerland: false } });
  ok("hbm_auto: proxy set on every free location but no page loads (blocked network) -> fail after 3, never connected", /^HBM:fail:hide\.me did not give internet/.test(a.last) && !a.titles.some(t => /^HBM:connected/.test(t)) && a.msgs.filter(m => m === "connect_proxy").length === 3, a.titles);
  a = await auto({ cc: "US", connectFails: true });
  ok("hbm_auto: hide.me sets its own error on connect -> fail, never connected", /^HBM:fail:/.test(a.last) && !a.titles.some(t => /^HBM:connected/.test(t)), a.titles);
  a = await auto({ cc: "US", lvl: "controlled_by_other_extensions" });
  ok("hbm_auto: another extension still holds the proxy -> fail at once, nothing connected", /^HBM:fail:another extension/.test(a.last) && !a.msgs.includes("connect_proxy"), a.titles);
  a = await auto({ cc: "CH", exit: "DE" });
  ok("hbm_auto: the exit country reported is the one the IP lookup saw (not the server's label)", /^HBM:connected:DE\|Switzerland/.test(a.last), a.titles);
  // ---------- v1.0.38 Refresh recovery: visible steps ----------
  const BS = { id: "bsid", name: "Browsec VPN", type: "extension", enabled: true, permissions: ["proxy"] };
  const HM = { id: "ohjocgmpmlfahafbipehkhbaacoemojp", name: "hide.me Proxy", type: "extension", enabled: true, permissions: ["proxy"] };
  let r8 = fresh({ mgmt: [Object.assign({}, BS)], mgmtLog: [], tabs: [], extra: [] });
  W = worker(r8);
  let rcv = await W.vpnReconnect(true);
  ok("v1.0.38 visible reconnect: Browsec's Extensions page opens as the ACTIVE tab before the off/on",
     rcv.ok && r8.created && r8.created[0].url === "chrome://extensions/?id=bsid" && r8.created[0].active && r8.mgmtLog.join(",") === "off Browsec VPN,on Browsec VPN", [rcv, r8.created, r8.mgmtLog]);
  r8 = fresh({ mgmt: [Object.assign({}, BS)], mgmtLog: [], tabs: [], extra: [] });
  W = worker(r8);
  rcv = await W.vpnReconnect(false);
  ok("v1.0.38 automatic reconnect stays quiet: no tab opened", rcv.ok && !(r8.created || []).length, r8.created);
  r8 = fresh({ mgmt: [Object.assign({}, BS, { enabled: false }), Object.assign({}, HM)], mgmtLog: [], tabs: [], extra: [],
               proxy: { levelOfControl: "controllable_by_this_extension", value: { mode: "system" } } });
  W = worker(r8);
  rcv = await W.vpnReconnect(false);
  ok("v1.0.38 VPN not connected + Browsec switched OFF (idle hide.me copy enabled): the reconnect switches Browsec ON only",
     rcv.ok && rcv.was_off && r8.mgmtLog.join(",") === "on Browsec VPN", [rcv, r8.mgmtLog]);
  v = await W.vpnState(true);
  ok("v1.0.38 vpnState lists the VPN extensions (Browsec missing / off is visible to the Manager)", Array.isArray(v.exts) && v.exts.some(x => x.name === "hide.me Proxy"), v);
  r8 = fresh({ tabs: [], extra: [], page: "ok" });
  W = worker(r8);
  let nl8 = await W.tabNetLook(true);
  ok("v1.0.38 visible internet test: the test page is the ACTIVE tab and stays open (closed at the run's end)",
     nl8.net && r8.created[0].active && !(r8.removed || []).includes(r8.created[0].id), [nl8, r8.created, r8.removed]);
  r8 = fresh({ tabs: [], extra: [], page: "ok" });
  W = worker(r8);
  nl8 = await W.tabNetLook(false);
  ok("automatic internet test unchanged: background tab, closed after", nl8.net && !r8.created[0].active && (r8.removed || []).includes(r8.created[0].id), [r8.created, r8.removed]);
  r8 = fresh({ tabs: [], extra: [] });
  W = worker(r8);
  try { await W.recCmd({ type: "rec_begin", id: "r1", visible: true }); } catch (e) {}
  const t1 = await W.recTab("https://example.com/?hbm_nettest=1", "test");
  const t2 = await W.recTab("https://example.com/?hbm_nettest=2", "test");
  try { await W.recCmd({ type: "rec_end", id: "r1", restore: true }); } catch (e) {}
  ok("v1.0.38 rec: one tab per kind (reused), rec_end closes the run's tabs", t1.id === t2.id && (r8.created || []).length === 1 && (r8.removed || []).includes(t1.id) && !r8.store.hbm_rec, [t1, t2, r8.removed, r8.store]);
  r8 = fresh({ tabs: [], extra: [] });
  W = worker(r8);
  try { await W.recCmd({ type: "rec_begin", id: "r2", visible: true }); } catch (e) {}
  const t3 = await W.recTab("https://hark.com/chat", "hark");
  try { await W.recCmd({ type: "rec_end", id: "r2", restore: false }); } catch (e) {}
  ok("v1.0.38 rec_end after a FAILED step keeps the failing step's tab on screen", !(r8.removed || []).includes(t3.id) && !r8.store.hbm_rec, [r8.removed]);
  for (const l of out) console.log(l);
  const f = out.filter(l => l.startsWith("FAIL")).length;
  console.log(`SUMMARY ${out.length - f}/${out.length} PASS`);
  process.exit(f ? 1 : 0);
})().catch(e => { console.log("FAIL harness :: " + (e && e.stack)); process.exit(1); });
