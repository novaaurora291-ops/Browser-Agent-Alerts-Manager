// node tests/sw_vpn.test.js -- v1.0.34 the bridge's VPN look (extension/sw.js vpnState), read-only, in a node vm with a
// stubbed chrome API: a verified country survives a service-worker restart for the SAME proxy setup (it used to fall
// to "unknown" when the next IP lookup through the VPN failed), a changed proxy setup is never covered by an old
// result, one retry before Unknown, no proxy -> off. Nothing toggles the VPN (the stub refuses chrome.proxy.set).
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const src = fs.readFileSync(path.join(__dirname, "..", "extension", "sw.js"), "utf8");
const out = [];
const ok = (n, c, e) => { out.push(`${c ? "PASS" : "FAIL"} ${n} :: ${JSON.stringify(e === undefined ? "" : e).slice(0, 300)}`); };

function worker(env) {
  // a generic chrome stub: any API is a no-op returning a resolved promise; the parts vpnState uses are real fakes
  const noop = () => new Proxy(function () {}, { get: (t, k) => (k === "then" ? undefined : noop()), apply: () => Promise.resolve(undefined) });
  const chrome = new Proxy({}, { get: (t, k) => {
    if (k === "proxy") return { settings: { get: async () => JSON.parse(JSON.stringify(env.proxy)), set: () => { env.setCalls++; }, onChange: { addListener() {} } } };
    if (k === "storage") return { local: { get: async k2 => { const o = {}; [].concat(k2).forEach(x => { if (x in env.store) o[x] = JSON.parse(JSON.stringify(env.store[x])); }); return o; },
                                         set: async o => { Object.assign(env.store, JSON.parse(JSON.stringify(o))); } }, onChanged: { addListener() {} } };
    if (k === "runtime") return { id: "hbmtest", getManifest: () => ({ version: "1.0.34" }), getURL: p => "chrome-extension://hbmtest/" + p,
                                  onMessage: { addListener() {} }, onStartup: { addListener() {} }, onInstalled: { addListener() {} }, reload() {} };
    return noop();
  } });
  const fetch = async (u) => {
    if (/country\.is|ipinfo|ipwho|ipapi/.test(String(u))) {
      env.ipCalls++;
      if (env.ipFail) throw new Error("timeout");
      const key = /country\.is|ipinfo/.test(u) ? "country" : "country_code";
      return { ok: true, json: async () => ({ [key]: env.country }) };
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
const PAC = (host) => ({ levelOfControl: "controlled_by_other_extensions", value: { mode: "pac_script", pacScript: { data: "function FindProxyForURL(){return 'HTTPS " + host + ":443';}" } } });

(async () => {
  const env = { proxy: PAC("us1.browsec.net"), store: {}, country: "US", ipFail: false, ipCalls: 0, setCalls: 0 };
  let W = worker(env);
  let v = await W.vpnState(false);
  ok("VPN connected, lookup works -> on · US", v.state === "on" && v.country === "US", v);
  ok("the verified country is kept per proxy setup in chrome.storage.local", env.store.hbm_vpn_good && env.store.hbm_vpn_good.country === "US", env.store.hbm_vpn_good);
  // the service worker is ended by Chrome (MV3) and started again; the IP services fail through the busy VPN exit
  env.ipFail = true;
  W = worker(env);
  v = await W.vpnState(false);
  ok("after a worker restart + failing lookups, SAME proxy setup -> still on · US (was 'unknown' before v1.0.34)", v.state === "on" && v.country === "US" && v.held_last, v);
  const c0 = env.ipCalls;
  v = await W.vpnState(true);
  ok("forced re-check (the badge's refresh icon) with failing lookups: retried once, then the verified setup -> on · US", env.ipCalls - c0 === 8 && v.state === "on" && v.country === "US", [env.ipCalls - c0, v]);
  // Browsec switched to another server: a different proxy setup is never covered by the old result
  env.proxy = PAC("de3.browsec.net");
  W = worker(env);
  v = await W.vpnState(false);
  ok("different proxy setup + failing lookups -> unknown (an old country is never reused for it)", v.state === "unknown", v);
  env.ipFail = false; env.country = "DE";
  v = await W.vpnState(true);
  ok("refresh with working lookups -> on · DE", v.state === "on" && v.country === "DE", v);
  env.proxy = { levelOfControl: "controllable_by_this_extension", value: { mode: "system" } };
  v = await W.vpnState(false);
  ok("no VPN proxy -> off", v.state === "off", v);
  ok("read-only: the VPN / proxy was never changed", env.setCalls === 0, env.setCalls);
  for (const l of out) console.log(l);
  const f = out.filter(l => l.startsWith("FAIL")).length;
  console.log(`SUMMARY ${out.length - f}/${out.length} PASS`);
  process.exit(f ? 1 : 0);
})().catch(e => { console.log("FAIL harness :: " + (e && e.stack)); process.exit(1); });
