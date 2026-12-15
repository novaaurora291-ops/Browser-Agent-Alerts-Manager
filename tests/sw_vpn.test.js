// node tests/sw_vpn.test.js -- the bridge's VPN look (extension/sw.js vpnState), read-only, in a node vm with a stubbed
// chrome API. v1.0.34: a verified country survives a worker restart for the SAME proxy setup, a changed setup is never
// covered by an old result, one retry before Unknown, no proxy -> off.
// v1.0.35: Browsec answers its servers' proxy-auth (407) only for requests it can SEE; Chrome hides this extension's
// own worker fetch from it, so the look now runs first inside an open hark.com tab (chrome.scripting, a page request):
//   worker fetch fails + page works -> on + country; IP services blocked but the page's own site loads -> "VPN on"
//   (country from the PAC, else ""); NOTHING loads in the page + worker fails -> "noinet" (never masked as on, not even
//   by a verified country of the same setup); the hark tab shows Chrome's error page -> "noinet"; no hark tab -> the
//   v1.0.34 rule / "no page check"; PAC / fixed_servers country parse. Nothing toggles the VPN (chrome.proxy.set refused).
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
    throw new TypeError("Failed to fetch");
  };
  const chrome = new Proxy({}, { get: (t, k) => {
    if (k === "proxy") return { settings: { get: async () => JSON.parse(JSON.stringify(env.proxy)), set: () => { env.setCalls++; }, clear: () => { env.setCalls++; }, onChange: { addListener() {} } } };
    if (k === "storage") return { local: { get: async k2 => { const o = {}; [].concat(k2).forEach(x => { if (x in env.store) o[x] = JSON.parse(JSON.stringify(env.store[x])); }); return o; },
                                         set: async o => { Object.assign(env.store, JSON.parse(JSON.stringify(o))); } }, onChanged: { addListener() {} } };
    if (k === "runtime") return { id: "hbmtest", getManifest: () => ({ version: "1.0.35" }), getURL: p => "chrome-extension://hbmtest/" + p,
                                  onMessage: { addListener() {} }, onStartup: { addListener() {} }, onInstalled: { addListener() {} }, reload() {} };
    if (k === "tabs") return new Proxy({ query: async q => (q && q.url === "https://hark.com/*") ? JSON.parse(JSON.stringify(env.tabs)) : JSON.parse(JSON.stringify(env.tabs)) },
                                       { get: (t2, k2) => t2[k2] || noop() });
    if (k === "scripting") return { executeScript: async ({ target, world, func, args }) => {
      env.injects.push({ tabId: target.tabId, world });
      if (env.page === "errpage") throw new Error("Frame with ID 0 is showing error page");
      const f = vm.runInNewContext("(" + func.toString() + ")", { fetch: pageFetch, location: { origin: "https://hark.com" }, AbortController, setTimeout, clearTimeout, Date, String, JSON, Promise });
      return [{ result: await f(...args) }];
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
  for (const l of out) console.log(l);
  const f = out.filter(l => l.startsWith("FAIL")).length;
  console.log(`SUMMARY ${out.length - f}/${out.length} PASS`);
  process.exit(f ? 1 : 0);
})().catch(e => { console.log("FAIL harness :: " + (e && e.stack)); process.exit(1); });
