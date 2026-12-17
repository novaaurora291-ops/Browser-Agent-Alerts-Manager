// Hark Browser Manager Bridge - service worker (Cent Browser, managed profiles only)
const APP = "http://127.0.0.1:47823";
let email = null;
async function getEmail() {
  if (email !== null) return email;
  try {
    const info = await chrome.identity.getProfileUserInfo({ accountStatus: "ANY" });
    email = info.email || "";
  } catch (e) { email = ""; }
  return email;
}
// a profile the Manager made with its own user-data-dir is identified by a tag (its managed profile ID) and
// authenticated by its own secret token; both come from tag.json in this profile's copy of the extension
let tag = null, token = null;
// THIS script's own build. The Manager stamps it into the profile's copy of sw.js (config.ensure_profile_extension).
// It is never read from tag.json: Chrome can keep running an older cached service worker under the same version,
// and such a script used to report the build from the current tag.json, so it looked current while its VPN check
// was the old one (VPN off shown although Browsec was on). Now a stale script reports its own old build and is
// told to reload.
const CODE_BUILD = "";
async function readTagFile() {
  try { const r = await fetch(chrome.runtime.getURL("tag.json"), { cache: "no-store" }); if (r.ok) return await r.json(); } catch (e) {}
  return null;
}
async function getTag() {
  if (tag !== null) return tag;
  const j = await readTagFile();
  if (j && j.tag) { tag = j.tag + ""; token = (j.token || "") + ""; return tag; }
  try { const r = await chrome.storage.local.get("hbm_tag"); tag = r.hbm_tag || ""; } catch (e) { tag = ""; }
  token = "";
  return tag;
}
async function getToken() { await getTag(); return token || ""; }
chrome.tabs.onUpdated.addListener((id, info, t) => {
  const u = info.url || (t && t.url) || "";
  const m = u.match(/^http:\/\/127\.0\.0\.1:47823\/hbm-tag\?p=([A-Za-z0-9_-]+)/);
  if (!m) return;
  // a per-profile tag.json (managed profiles) always wins over a pairing tag
  getTag().then(cur => {
    if (m[1] !== cur) {
      fetch(chrome.runtime.getURL("tag.json")).then(r => r.ok ? r.json() : null).catch(() => null).then(j => {
        if (j && j.tag) return;
        tag = m[1]; chrome.storage.local.set({ hbm_tag: tag });
      }).finally(() => report().catch(() => {}));
    } else report().catch(() => {});
    if (/[?&]close=1/.test(u)) setTimeout(() => chrome.tabs.remove(id).catch(() => {}), 300);
  });
});
async function post(path, body) {
  const t = await getTag(), k = await getToken();
  const r = await fetch(APP + path, { method: "POST", headers: { "Content-Type": "application/json", "X-HBM-Tag": t, "X-HBM-Auth": k }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (r.status === 401) {
    // refused: the Manager may have issued a new token (tag.json rewritten). Read it again next time.
    tag = null; token = null;
    return { commands: (j.commands || []).filter(c => c.type === "reload_ext") };
  }
  return j;
}
const sleep = ms => new Promise(r => setTimeout(r, ms));
// every report may hand back queued commands for this profile: run them, never drop them
async function postReport(body) {
  const res = await post("/report", body);
  if (res && res.commands && res.commands.length) runCommands(res.commands).catch(() => {});
  return res;
}
// READ-ONLY look at a Hark tab: limit popup, reset time, chat loaded, message box active. Clicks/typing nothing.
function hbmLimitProbe() {
  const shown = el => { for (let a = el, i = 0; a && i < 8; a = a.parentElement, i++) { const cs = getComputedStyle(a); if (cs.display === "none" || cs.visibility === "hidden" || parseFloat(cs.opacity) === 0) return false; } const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const LIM = /reached your (daily |weekly |monthly |usage )*limit/i;
  const hits = Array.from(document.querySelectorAll("body *")).filter(e => { const t = e.textContent || ""; return t.length < 500 && LIM.test(t) && !Array.from(e.children).some(k => LIM.test(k.textContent || "")) && shown(e); });
  let reached = hits.length > 0, reset = "";
  if (reached) {
    let c = hits[0];
    for (let i = 0; i < 10 && c && !/\breset/i.test(c.innerText || ""); i++) c = c.parentElement;
    const t = c ? (c.innerText || "") : "";
    for (const m of t.matchAll(/resets?\s*(?:at|on|in)?[\s:]*([^\n]{2,40})/gi)) { if (/\d/.test(m[1])) { reset = m[1].trim(); break; } }
  }
  const ed = Array.from(document.querySelectorAll("textarea, [contenteditable=true], [role=textbox]")).find(e => shown(e) && e.getBoundingClientRect().width > 80);
  const active = !!ed && !ed.disabled && !ed.readOnly && ed.getAttribute("aria-disabled") !== "true" && !ed.closest("[inert],[aria-disabled=true],fieldset[disabled]");
  const p = location.pathname;
  const signin = /sign-?in|login|verify-age/i.test(p) || !!document.querySelector("iframe[src*=framed-sign-in]");
  const loaded = !signin && document.readyState === "complete" && (p.startsWith("/chat") || p.startsWith("/project")) && !!(document.querySelector("[data-testid=message-list]") || ed);
  return { reached, reset, composer: !!ed, active, loaded, signin, url: location.href.split("#")[0] };
}
async function checkLimit(c) {
  let tabs = (await chrome.tabs.query({ url: "https://hark.com/*" })).filter(t => !/\/(framed-)?sign-in/.test(t.url || ""));
  let opened = null;
  if (!tabs.length) {   // no Hark tab: look in a background tab, then close it again
    opened = await chrome.tabs.create({ url: "https://hark.com/chat", active: false });
    for (let i = 0; i < 40; i++) { await sleep(500); const t = await chrome.tabs.get(opened.id); if (t.status === "complete") break; }
    await sleep(5000);
    tabs = [await chrome.tabs.get(opened.id)];
  }
  const out = [];
  for (const t of tabs) {
    try { const [r] = await chrome.scripting.executeScript({ target: { tabId: t.id }, func: hbmLimitProbe }); out.push(r.result); }
    catch (e) { out.push({ err: String(e), url: t.url }); }
  }
  if (opened) { try { await chrome.tabs.remove(opened.id); } catch (e) {} }
  const body = { email: await getEmail(), tag: await getTag(), ext_id: chrome.runtime.id, ver: chrome.runtime.getManifest().version,
                 tabs: [], windows: [], hark: null, limit_result: { id: c.id, tabs: out, opened: !!opened } };
  await postReport(body);
}
// ---- Live Usage Monitor ----
// READ-ONLY: Hark's own usage numbers (the same JSON its Settings > Usage and plan screen shows). No tab is
// opened, focused or changed: the service worker asks hark.com itself (host permission, this profile's cookies);
// if that is refused it asks from inside an already open Hark tab (same origin), still without touching the tab.
function hbmUsageFetch() {
  // runs in the service worker AND (fallback) inside an open Hark tab; never waits more than 12 s
  const url = (self.location && self.location.origin === "https://hark.com") ? "/api/billing/summary" : "https://hark.com/api/billing/summary";
  const ac = new AbortController();
  const tm = setTimeout(() => ac.abort(), 12000);
  return fetch(url, { credentials: "include", cache: "no-store", signal: ac.signal })
    .then(async r => ({ status: r.status, body: r.ok ? await r.json().catch(() => null) : null }))
    .catch(e => ({ status: 0, err: String(e) }))
    .finally(() => clearTimeout(tm));
}
function usagePick(j) {
  const m = ((j || {}).meters || {}).harkTokens;
  if (!m) return null;
  return { dailyUsed: m.dailyUsed, dailyLimit: m.dailyLimit, dailyResetsAt: m.dailyResetsAt || "",
           poolUsed: m.poolUsed, poolLimit: m.poolLimit, poolResetsAt: m.poolResetsAt || "",
           plan: ((j || {}).plan || {}).id || "", unlimited: !!((j || {}).plan || {}).unlimited };
}
async function usageCheck(c) {
  let res = { id: c.id || "", via: "sw", status: 0 };
  try {
    const r = await hbmUsageFetch();
    res.status = r.status;
    const u = r.body && usagePick(r.body);
    if (u) res.usage = u;
  } catch (e) { res.err = String(e); }
  if (!res.usage) {
    const tabs = (await chrome.tabs.query({ url: "https://hark.com/*" })).filter(t => !/\/(framed-)?sign-in/.test(t.url || "") && !t.discarded);
    for (const t of tabs) {
      try {
        const [x] = await Promise.race([chrome.scripting.executeScript({ target: { tabId: t.id }, func: hbmUsageFetch }),
                                        new Promise(ok => setTimeout(() => ok([null]), 15000))]);
        const r = x && x.result;
        if (r) { res.status = r.status; res.via = "tab"; }
        const u = r && r.body && usagePick(r.body);
        if (u) { res.usage = u; break; }
      } catch (e) { res.err = String(e); }
    }
  }
  res.signed_out = !res.usage && (res.status === 401 || res.status === 403);
  res.at = Date.now();
  await postReport(Object.assign(await baseBody(), { usage_result: res }));
}
// ---- Safe Dispatch ----
// READ-ONLY look at one Hark tab's composer and run state (in the page). Types/clicks nothing.
function hbmComposerProbe() {
  const shown = el => { for (let a = el, i = 0; a && i < 8; a = a.parentElement, i++) { const cs = getComputedStyle(a); if (cs.display === "none" || cs.visibility === "hidden") return false; } const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const ed = document.querySelector("textarea[data-testid=chat-input]") || Array.from(document.querySelectorAll("textarea, [contenteditable=true], [role=textbox]")).find(e => shown(e) && e.getBoundingClientRect().width > 80);
  const val = ed ? (ed.tagName === "TEXTAREA" ? ed.value : (ed.innerText || "")) : "";
  const disabled = !ed || ed.disabled || ed.readOnly || ed.getAttribute("aria-disabled") === "true" || !!ed.closest("[inert],[aria-disabled=true],fieldset[disabled]");
  const stop = Array.from(document.querySelectorAll("button[aria-label]")).some(b => /^stop( generating| run| task)?$/i.test(b.getAttribute("aria-label")) && shown(b));
  const p = location.pathname;
  const signin = /sign-?in|login|verify-age/i.test(p) || !!document.querySelector("iframe[src*=framed-sign-in]");
  const list = !!document.querySelector("[data-testid=message-list]");
  // v1.0.32 fix: a chat whose image never finishes loading (seen with Hark's Cover.png artifact) stays 'interactive'
  // forever; after 15 s with the message list and an enabled composer it counts as loaded
  const loaded = document.readyState === "complete" || (document.readyState === "interactive" && list && performance.now() > 15000);
  return { url: location.href.split("#")[0], composer: !!ed && shown(ed), ready: !!ed && !disabled && loaded,
           empty: !val.trim(), draft: val.trim().slice(0, 40), running: stop, signin, list, visible: document.visibilityState };
}
async function baseBody() {
  return { email: await getEmail(), tag: await getTag(), ext_id: chrome.runtime.id, ver: chrome.runtime.getManifest().version, tabs: [], windows: [], hark: null };
}
async function verifyTab(c) {
  // every tab of this profile whose URL is EXACTLY the project URL (no prefix match, no fallback tab)
  const all = await chrome.tabs.query({});
  const out = [];
  for (const t of all) {
    const u = (t.url || "").split("#")[0];
    if (u !== c.url) continue;
    let probe = null;
    try { const [r] = await chrome.scripting.executeScript({ target: { tabId: t.id }, func: hbmComposerProbe }); probe = r.result; }
    catch (e) { probe = { err: String(e) }; }
    let wfocused = false;
    try { wfocused = (await chrome.windows.get(t.windowId)).focused; } catch (e) {}
    out.push({ id: t.id, windowId: t.windowId, active: t.active, url: u, status: t.status, discarded: !!t.discarded, wfocused, probe });
  }
  await postReport(Object.assign(await baseBody(), { verify_result: { vid: c.vid, url: c.url, tabs: out, at: Date.now() } }));
}
const doneIds = new Set();
async function seenDispatch(id) {
  if (doneIds.has(id)) return true;
  try { const r = await chrome.storage.session.get("hbm_done"); if ((r.hbm_done || []).includes(id)) return true; } catch (e) {}
  return false;
}
async function markDispatch(id) {
  doneIds.add(id);
  try { const r = await chrome.storage.session.get("hbm_done"); const l = (r.hbm_done || []).slice(-200); l.push(id); await chrome.storage.session.set({ hbm_done: l }); } catch (e) {}
}
async function sendText(c) {
  const res = { dispatch_id: c.dispatch_id || "", tab_id: c.tab_id, url: c.url };
  const finish = async (status, reason, extra) => {
    Object.assign(res, { status, reason: reason || "" }, extra || {});
    await postReport(Object.assign(await baseBody(), { dispatch_result: res }));
  };
  if (!c.dispatch_id) return;                       // never send without a dispatch ID
  if (await seenDispatch(c.dispatch_id)) return finish("duplicate", "dispatch ID already used");
  await markDispatch(c.dispatch_id);                // before anything is typed: the same ID can never send twice
  if (!c.expires_ms || Date.now() > c.expires_ms) return finish("expired", "dispatch ID expired");
  const t = await chrome.tabs.get(c.tab_id).catch(() => null);
  if (!t) return finish("blocked", "Tab Missing");
  if ((t.url || "").split("#")[0] !== c.url) return finish("blocked", "Tab URL changed");
  if (!t.active) return finish("blocked", "Tab not active");
  const msg = { type: "hbm_send", text: c.text, url: c.url, dispatch_id: c.dispatch_id, allow_busy: !!c.allow_busy };
  let r = await chrome.tabs.sendMessage(t.id, msg).catch(e => ({ noscript: true, err: String(e) }));
  if (r && r.noscript) {
    // content script missing in that tab (nothing was typed): load it and try once more
    try { await chrome.scripting.executeScript({ target: { tabId: t.id }, files: ["content.js"] }); } catch (e) {}
    await sleep(800);
    const t2 = await chrome.tabs.get(c.tab_id).catch(() => null);
    if (!t2 || !t2.active || (t2.url || "").split("#")[0] !== c.url) return finish("blocked", "Tab changed");
    r = await chrome.tabs.sendMessage(t.id, msg).catch(e => ({ err: String(e) }));
  }
  if (!r || r.err) return finish("unconfirmed", "no answer from the tab: " + ((r && r.err) || "none"));
  return finish(r.status || "unconfirmed", r.reason || "", { via: r.via || "", msgId: r.msgId || "" });
}
// v1.0.26 Phone Link: a voice note the user recorded on his phone for THIS profile's chat. Handed once (dispatch ID)
// to the Hark tab showing exactly that chat; the page converts + delivers it and reports voice_result.phone_vid.
// v1.0.34: a phone MESSAGE (text + attachments + optional voice note, type phone_msg) takes the same hand-over to the
// tab of exactly that chat; the page attaches every file, waits for every upload, then sends ONE message.
async function phoneVoice(c, kind) {
  const fail = async err => postReport(Object.assign(await baseBody(), { voice_result: { ok: false, err, phone: true, phone_vid: c.vid || "", tag: c.tag || "", url: c.url || "", at: Date.now() } }));
  if (!c.dispatch_id || !c.vid) return;
  if (await seenDispatch(c.dispatch_id)) return;           // the same hand-over never runs twice
  await markDispatch(c.dispatch_id);
  if (c.expires_ms && Date.now() > c.expires_ms) return fail("Expired: the profile took the note too late, nothing sent");
  const want = String(c.url || "").split("#")[0];
  const tabs = await chrome.tabs.query({ url: "https://hark.com/*" });
  const t = tabs.find(x => (x.url || "").split("#")[0] === want);
  if (!t) return fail("Chat changed: the chat this note was recorded for (" + want.replace("https://hark.com", "") + ") is not open in this profile any more. Nothing sent");
  const msg = kind === "hbm_phone_msg"
    ? { type: "hbm_phone_msg", vid: c.vid, text: c.text || "", files: c.files || [], voice: c.voice || null, url: want, title: c.title || "", tag: c.tag || "" }
    : { type: "hbm_phone_voice", vid: c.vid, b64: c.b64, mime: c.mime, url: want, title: c.title || "", tag: c.tag || "" };
  let r = await chrome.tabs.sendMessage(t.id, msg).catch(e => ({ noscript: true, err: String(e) }));
  if (r && r.noscript) {
    try { await chrome.scripting.executeScript({ target: { tabId: t.id }, files: ["content.js"] }); } catch (e) {}
    await sleep(1200);
    r = await chrome.tabs.sendMessage(t.id, msg).catch(e => ({ err: String(e) }));
  }
  if (!r || r.err || !r.accepted) return fail("The Hark tab did not take the note: " + ((r && r.err) || "no answer") + ". Nothing sent");
}
// v1.0.30 Phone Link live view of THIS profile when its window gives the Manager no picture (minimized, hidden):
// DevTools screenshots (chrome.debugger, Page.captureScreenshot) of the active tab at the rate the Manager asks for,
// posted to it (/frame). Only started by the Manager, and only when this browser runs with
// --silent-debugger-extension-api (no "started debugging" bar); stops as soon as the Manager stops asking (want
// false) or stops answering. Nothing on the page is clicked, typed or changed. /castwait is a long poll, so a
// request from the phone starts the live view at once (the Manager answers it the moment a phone asks).
let cast = null;      // { target, cfg: {fps, q, w}, tabUrl }
async function castTab() {
  const w = await chrome.windows.getLastFocused({ windowTypes: ["normal"] }).catch(() => null);
  let [t] = w ? await chrome.tabs.query({ active: true, windowId: w.id }) : [];
  if (!t || !/^https?:/.test(t.url || "")) [t] = (await chrome.tabs.query({ active: true })).filter(x => /^https?:/.test(x.url || ""));
  if (!t) [t] = await chrome.tabs.query({ url: "https://hark.com/*" });
  return t || null;
}
async function castStop() {
  const c = cast; cast = null;
  if (c) { try { await chrome.debugger.detach(c.target); } catch (e) {} }
}
function castCfg(cfg) {
  return { fps: Math.max(0.5, Math.min(8, +cfg.fps || 2)), q: Math.max(25, Math.min(85, Math.round(+cfg.q || 60))), w: Math.max(320, Math.min(1400, Math.round(+cfg.w || 900))) };
}
async function castStart(cfg) {
  cfg = castCfg(cfg);
  if (cast) { cast.cfg = cfg; return; }
  const t = await castTab();
  if (!t) return;
  const target = { tabId: t.id };
  await chrome.debugger.attach(target, "1.3");
  const c = cast = { target, cfg, tabUrl: t.url || "" };
  let lastOk = Date.now(), n = 0, vpAt = 0, w = 0, h = 0, tabAt = Date.now();
  while (cast === c) {
    const t0 = Date.now();
    let data = "";
    try {
      if (t0 - vpAt > 2000) {                    // the page size, every 2 s
        const m = await chrome.debugger.sendCommand(c.target, "Page.getLayoutMetrics");
        const vp = m.cssVisualViewport || m.visualViewport || { clientWidth: 1000, clientHeight: 700 };
        w = Math.round(vp.clientWidth); h = Math.round(vp.clientHeight); vpAt = t0;
      }
      const scale = Math.min(1, c.cfg.w / Math.max(1, w));
      const r = await chrome.debugger.sendCommand(c.target, "Page.captureScreenshot",
        { format: "jpeg", quality: c.cfg.q, optimizeForSpeed: true, clip: { x: 0, y: 0, width: w, height: h, scale } });
      data = r.data || "";
    } catch (e) {
      if (!cast || cast !== c) break;
      if (/detached|No tab|Cannot access/i.test(String(e && e.message))) { cast = null; break; }
    }
    try {
      const r = await post("/frame", { jpeg: data, w, h, n: ++n, url: c.tabUrl });
      if (!r || r.error || !r.want) break;
      lastOk = Date.now();
      if (r.cfg) c.cfg = castCfg(r.cfg);
      if (r.commands && r.commands.length) runCommands(r.commands).catch(() => {});
    } catch (e) { if (Date.now() - lastOk > 6000) break; }
    // the tab in front changed: follow it (checked every 2 s)
    if (Date.now() - tabAt > 2000) {
      tabAt = Date.now();
      const nt = await castTab();
      if (cast === c && nt && nt.id !== c.target.tabId) { await castStop(); return castStart(c.cfg); }
    }
    await sleep(Math.max(15, 1000 / c.cfg.fps - (Date.now() - t0)));
  }
  if (cast === c) await castStop();
}
chrome.debugger.onDetach.addListener(src => { if (cast && src.tabId === cast.target.tabId) cast = null; });
chrome.tabs.onUpdated.addListener((id, ch) => { if (cast && id === cast.target.tabId && ch.url) cast.tabUrl = ch.url; });
async function castCmd(c) {
  if (c.on) castStart(c).catch(() => {});
  else await castStop();
}
// long poll: the Manager answers the moment a phone wants this profile's live view (or after ~20 s with nothing)
let castWaiting = false;
async function castWait() {
  if (castWaiting) return;
  castWaiting = true;
  try {
    for (let i = 0; i < 100000; i++) {
      await chrome.storage.local.get("hbm_tag").catch(() => null);      // an extension call keeps this worker alive
      let r = null;
      // v1.0.31 (bridge 1.0.31): the Manager hands queued commands to this long poll too (cmds: true says this script
      // runs them). 1.0.30 took them here and never ran them, so e.g. the Multi-View 'bot' command (lime mic + running
      // bot) was lost.
      try { r = await post("/castwait", { busy: !!cast, cmds: true }); } catch (e) { r = null; }
      if (r && r.commands && r.commands.length) runCommands(r.commands).catch(() => {});
      if (r && r.cast && !cast) castStart(r.cast).catch(() => {});
      if (!r || r.error) await sleep(5000);
    }
  } finally { castWaiting = false; }
}
castWait();
chrome.alarms.onAlarm.addListener(() => castWait());
async function runCommands(cmds) {
  // a reload always runs last so it never cuts another command short
  cmds = (cmds || []).filter(c => c.type !== "reload_ext").concat((cmds || []).filter(c => c.type === "reload_ext"));
  for (const c of cmds) {
    try {
      if (c.type === "open_task") {
        const tabs = await chrome.tabs.query({ url: "https://hark.com/*" });
        let t = tabs.find(x => x.url && c.url && x.url.split("#")[0].split("?")[0] === c.url.split("?")[0]);
        if (t) {
          await chrome.tabs.update(t.id, { active: true });
          await chrome.windows.update(t.windowId, { focused: true, drawAttention: true, state: "normal" });
        } else {
          const w = await chrome.windows.getLastFocused().catch(() => null);
          t = await chrome.tabs.create({ url: c.url, active: true, windowId: w ? w.id : undefined });
          await chrome.windows.update(t.windowId, { focused: true });
        }
      } else if (c.type === "focus") {
        const w = await chrome.windows.getLastFocused();
        await chrome.windows.update(w.id, { focused: true, state: "normal" });
      } else if (c.type === "check_limit") {
        await checkLimit(c);
      } else if (c.type === "show_hark") {
        // the Manager's Multi-View pane hosts this profile's window: put its Hark chat tab in front (no window focus)
        const tabs = await chrome.tabs.query({ url: "https://hark.com/*" });
        // a team worker's own project tab (exact URL) first; otherwise the first signed-in Hark tab
        const t = (c.url && tabs.find(x => (x.url || "").split("#")[0] === c.url)) || tabs.find(x => !/sign-in|login/.test(x.url || "")) || tabs[0];
        if (t) await chrome.tabs.update(t.id, { active: true });
        else {
          const w = await chrome.windows.getLastFocused().catch(() => null);
          await chrome.tabs.create({ url: "https://hark.com/chat", active: true, windowId: w ? w.id : undefined });
        }
      } else if (c.type === "usage_check") {
        await usageCheck(c);
      } else if (c.type === "vpn_check") {
        vpnCache.at = 0;
        await postReport({ email: await getEmail(), tag: await getTag(), ext_id: chrome.runtime.id, ver: chrome.runtime.getManifest().version, build: CODE_BUILD,
                           tabs: [], windows: [], hark: null, vpn_only: true, vpn: await vpnState(true) });
      } else if (c.type === "vpn_reconnect") {
        // v1.0.35: ONLY when the user pressed "Reconnect VPN" (and confirmed) in the Manager for THIS profile
        // v1.0.38: visible = the user's Refresh click: Browsec's own Extensions page is the active tab while it turns off/on
        const rc = await vpnReconnect(!!c.visible);
        vpnCache.at = 0;
        await postReport({ email: await getEmail(), tag: await getTag(), ext_id: chrome.runtime.id, ver: chrome.runtime.getManifest().version, build: CODE_BUILD,
                           tabs: [], windows: [], hark: null, vpn_only: true, vpn_reconnect: rc, vpn: await vpnState(true) });
      } else if (c.type === "vpn_nettest" || c.type === "vpn_fallback" || c.type === "vpn_back" || c.type === "vpn_switch") {
        // v1.0.39 vpn_switch: the FAST switch with the kill switch (see vpnSwitch)
        // v1.0.36: the VPN fallback steps the Manager runs (auto when Browsec has no internet, or the user's
        // "Use fallback VPN" / "Back to Browsec"). They take up to ~90 s: run in the background (one at a time) and
        // post their own answer, so other commands for this profile are not held up.
        vpnJob(c).catch(() => {});
      } else if (c.type === "rec_begin" || c.type === "rec_end" || c.type === "rec_tab" || c.type === "hark_check") {
        // v1.0.38 Refresh recovery (master Refresh / VPN refresh icon): visible steps in this profile + the Hark check
        recCmd(c).catch(() => {});
      } else if (c.type === "rescan") {
        // Manager Refresh: every Hark tab re-sends its live state now, then a fresh tab/window report
        const tabs = await chrome.tabs.query({ url: "https://hark.com/*" });
        for (const t of tabs) {
          let ok = await chrome.tabs.sendMessage(t.id, { type: "rescan" }).catch(() => null);
          if (!ok) {   // content script missing (tab opened before the bridge loaded): inject it, it reports on load
            try { await chrome.scripting.executeScript({ target: { tabId: t.id }, files: ["content.js"] }); } catch (e) {}
          }
        }
        await report();
      } else if (c.type === "reload_ext") {
        chrome.runtime.reload();
      } else if (c.type === "reload_hark") {
        const tabs = await chrome.tabs.query({ url: "https://hark.com/*" });
        for (const t of tabs) await chrome.tabs.reload(t.id);
      } else if (c.type === "verify_tab") {
        await verifyTab(c);
      } else if (c.type === "send_text") {
        await sendText(c);
      } else if (c.type === "screencast") {
        await castCmd(c);
      } else if (c.type === "phone_voice") {
        await phoneVoice(c);
      } else if (c.type === "phone_msg") {
        await phoneVoice(c, "hbm_phone_msg");
      } else if (c.type === "fetch_file") {
        await fetchFile(c);
      } else if (c.type === "bot") {
        // v1.0.18 running bot: ON only while the Manager shows this profile in its Live Multi-View
        await chrome.storage.local.set({ hbm_bot: !!c.on });
        if (c.on) await injectExisting("tile on");          // the tile's chat must run the current voice UI
      }
    } catch (e) { console.warn("cmd failed", c, e); }
  }
}
// ---- v1.0.32 Get Cover: download one Hark file attachment (the Cover / Current UI image of Hark's reply) ----
// READ-ONLY, hark.com/api/files/ only: the service worker asks with this profile's cookies (host permission); if that
// is refused it asks from inside an open Hark tab (same origin). No tab is opened, focused or changed.
const FILE_MAX = 15 * 1024 * 1024;
function hbmFileFetch(url, max, ms) {
  // runs inside an open Hark tab (first: same origin, the way the page loads it) AND in the service worker (fallback)
  const ac = new AbortController();
  const tm = setTimeout(() => ac.abort(), ms || 60000);
  return fetch(url, { credentials: "include", cache: "no-store", signal: ac.signal })
    .then(async r => {
      if (!r.ok) return { ok: false, status: r.status, err: "HTTP " + r.status };
      const buf = new Uint8Array(await r.arrayBuffer());
      if (buf.length > max) return { ok: false, status: r.status, err: "file too large (" + buf.length + " bytes)" };
      let bin = "";
      for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
      return { ok: true, status: r.status, mime: r.headers.get("content-type") || "", bytes: buf.length, b64: btoa(bin) };
    })
    .catch(e => ({ ok: false, status: 0, err: String(e && e.message || e) }))
    .finally(() => clearTimeout(tm));
}
// Allowed (strict, same origin): https://hark.com/api/files/<a>/<b> (no query), or a Hark artifact link
// https://hark.com/api/files/<uuid>/artifact?key=<one storage key> (the real Cover / Current UI attachments).
const FILE_UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
function fileUrlAllowed(url) {
  let u;
  try { u = new URL(url); } catch (e) { return false; }
  if (u.protocol !== "https:" || u.hostname !== "hark.com" || u.port || u.username || u.password || u.hash) return false;
  if (!u.search && /^\/api\/files\/[A-Za-z0-9_.\/-]+$/.test(u.pathname) && !u.pathname.includes("..")) return true;
  if (!new RegExp("^/api/files/" + FILE_UUID + "/artifact$", "i").test(u.pathname)) return false;
  const keys = Array.from(u.searchParams.keys());
  if (keys.length !== 1 || keys[0] !== "key") return false;
  const k = u.searchParams.get("key") || "";
  return k.length > 0 && k.length <= 512 && !k.includes("..") && !k.includes("\\") && !/[\u0000-\u001f]/.test(k);
}
async function fetchFile(c) {
  // v1.0.32 fix: Hark's artifact links redirect to S3. From the service worker that fetch can hang (seen: 60-70 s, then
  // abort) while the same fetch inside the Hark tab takes 5-15 s, so the tab goes first and the service worker is the
  // fallback (no Hark tab open / tab refused).
  let res = { ok: false, status: 0, err: "url not allowed" };
  const url = String(c.url || "");
  if (fileUrlAllowed(url)) {
    const errs = [];
    const tabs = (await chrome.tabs.query({ url: "https://hark.com/*" })).filter(t => !/sign-in|login/.test(t.url || "") && !t.discarded);
    tabs.sort((a, b) => (b.active ? 1 : 0) - (a.active ? 1 : 0));
    for (const t of tabs.slice(0, 2)) {
      try {
        const [r] = await chrome.scripting.executeScript({ target: { tabId: t.id }, func: hbmFileFetch, args: [url, FILE_MAX, 60000] });
        if (r && r.result) {
          res = Object.assign(r.result, { via: "tab" });
          if (res.ok) break;
          errs.push("tab: " + (res.err || res.status));
        }
      } catch (e) { errs.push("tab: " + String(e && e.message || e)); }
    }
    if (!res.ok) {
      const sw = await hbmFileFetch(url, FILE_MAX, 30000);
      if (sw.ok) res = Object.assign(sw, { via: "sw" });
      else {
        errs.push("sw: " + (sw.err || sw.status));
        res = Object.assign(res.via === "tab" ? res : sw, { ok: false, via: res.via || "sw", err: errs.join("; ").slice(0, 300) });
      }
    }
  }
  await postReport(Object.assign(await baseBody(), { file_result: Object.assign(res, { id: c.id || "", url, at: Date.now() }) }));
}
// VPN status of THIS profile, read-only: who controls the proxy (Browsec sets it through chrome.proxy) and,
// when a VPN extension holds it, the country of the public IP this profile's traffic actually leaves from.
// v1.0.35: Browsec's servers need proxy auth, which Browsec answers in its webRequest.onAuthRequired listener. Chrome
// never shows an extension's own requests to OTHER extensions' webRequest listeners, so a fetch from THIS service worker
// is invisible to Browsec: when Chrome holds no cached proxy credentials (new server, rotated token) its 407 is never
// answered and the lookup fails although the VPN works ("VPN ? · Proxy not answering"). Proved with a 407 test proxy +
// a test VPN extension (tests/vpn_auth_e2e.py). So the lookup now runs first INSIDE an open hark.com tab (a page request
// Browsec does see and answers), then from the worker. A page request that loads nothing at all = real "no internet".
const IPS = [["https://api.country.is/", "country"], ["https://ipinfo.io/json", "country"], ["https://ipwho.is/", "country_code"], ["https://ipapi.co/json/", "country_code"]];
let vpnCache = { key: "", country: "", at: 0, page: null, via: "" };
let vpnGood = { key: "", country: "", at: 0 };   // last country a check really got, for this proxy key
let ipBusy = null;                               // one VPN look at a time: parallel reports share it
async function ipCountry() {
  for (const [u, k] of IPS) {
    const ac = new AbortController(); const tm = setTimeout(() => ac.abort(), 6000);
    try {
      const r = await fetch(u, { cache: "no-store", signal: ac.signal });
      if (!r.ok) continue;
      const c = ((await r.json())[k] || "").toUpperCase();   // the body read is inside the 6 s abort too
      if (/^[A-Z]{2}$/.test(c)) return c;
    } catch (e) {
    } finally { clearTimeout(tm); }
  }
  return "";
}
// runs IN the page (injected): the same IP services, then - when none of them answered at all - one same-origin
// request to the page's own site, to tell "the IP services are blocked" from "nothing loads through this proxy"
async function pageIpLook(ips) {
  const one = async (u, k) => {
    const ac = new AbortController(); const tm = setTimeout(() => ac.abort(), 5000);
    try {
      const r = await fetch(u, { cache: "no-store", credentials: "omit", signal: ac.signal });
      if (!r.ok) return { net: true, c: "" };
      return { net: true, c: String((await r.json())[k] || "").toUpperCase() };
    } catch (e) { return { net: false, c: "" }; } finally { clearTimeout(tm); }
  };
  let net = false;
  for (const [u, k] of ips) {
    const x = await one(u, k);
    if (x.net) net = true;
    if (/^[A-Z]{2}$/.test(x.c)) return { net: true, country: x.c };
  }
  if (!net) {
    const ac = new AbortController(); const tm = setTimeout(() => ac.abort(), 6000);
    try { await fetch(location.origin + "/favicon.ico?hbm=" + Date.now(), { cache: "no-store", signal: ac.signal }); net = true; } catch (e) {} finally { clearTimeout(tm); }
  }
  return { net, country: "" };
}
async function vpnPageTab() {
  let ts = [];
  try { ts = await chrome.tabs.query({ url: "https://hark.com/*" }); } catch (e) {}
  ts = ts.filter(t => !t.discarded && t.status !== "unloaded");
  ts.sort((a, b) => (b.status === "complete") - (a.status === "complete") || (b.active === true) - (a.active === true));
  return ts[0] || null;
}
async function pageCountry(tabId) {
  // ISOLATED world first (the page's CSP / scripts cannot interfere), MAIN world if the injection itself failed
  for (const world of ["ISOLATED", "MAIN"]) {
    try {
      const [r] = await chrome.scripting.executeScript({ target: { tabId }, world, func: pageIpLook, args: [IPS] });
      if (r && r.result && typeof r.result.net === "boolean") return r.result;
    } catch (e) {
      // the hark.com tab shows Chrome's own error page ("This site can't be reached"): the page itself could not load
      if (/error page/i.test(String(e && e.message))) return { net: false, country: "", errpage: true };
    }
  }
  return null;
}
// { country, via: "page" | "sw" | "", page: true (page traffic works) / false (nothing loads in the page) / null (no page check) }
async function vpnLook() {
  let page = null;
  const t = await vpnPageTab();
  if (t) {
    const r = await Promise.race([pageCountry(t.id), sleep(26000).then(() => ({ net: false, country: "", slow: true }))]);
    if (r) { page = r.net; if (r.country) return { country: r.country, via: "page", page: true }; }
  }
  const c = await Promise.race([ipCountry(), sleep(26000).then(() => "")]);
  if (c) return { country: c, via: "sw", page };
  return { country: "", via: "", page };
}
function ipCountryOnce() {
  // never more than ~55 s: a look that hangs must not hold every later report (they share this promise)
  if (!ipBusy) ipBusy = Promise.race([vpnLook(), sleep(55000).then(() => ({ country: "", via: "", page: null }))]).finally(() => { ipBusy = null; });
  return ipBusy;
}
// v1.0.35: no network needed: the country the VPN's own proxy setup points at. Browsec's PAC carries
// `const globalReturn="nl"` (its chosen country) and servers like "HTTPS nl12.example.com:443" (country = the letters
// of the first label); another VPN with fixed_servers gives its host. "uk" is GB; Browsec's "eu" is a region.
function pacCountry(ps) {
  const v = (ps && ps.value) || {}, data = (v.pacScript || {}).data || "", r = v.rules || {};
  const norm = c => { c = String(c || "").toUpperCase(); return c === "UK" ? "GB" : c; };
  const g = data.match(/\bglobalReturn\s*=\s*["']([a-zA-Z]{2})["']/);
  if (g) return norm(g[1]);
  if (data && /\bglobalReturn\s*=\s*null\b/.test(data)) return "";     // Browsec "smart" rules only: no one country
  let host = "";
  const h = data.match(/\b(?:HTTPS|PROXY|SOCKS5?)\s+([a-z0-9.-]+):\d+/i);
  if (h) host = h[1];
  else { const sp = r.singleProxy || r.proxyForHttps || r.proxyForHttp; if (sp && sp.host) host = sp.host; }
  const m = String(host).toLowerCase().match(/^([a-z]{2})-?\d+\./);
  return m ? norm(m[1]) : "";
}
// v1.0.34: the last country a lookup really got is kept in chrome.storage.local per EXACT proxy setup (mode + the
// PAC / server it points at). MV3 ends this service worker after ~30 s idle, which used to wipe the in-memory
// result; the next lookup through a busy shared VPN exit often fails (IP services rate-limit or time out), so the
// badge fell to "VPN unknown" while Browsec stayed connected. Same proxy setup held by the VPN = same exit: keep it.
// v1.0.35: never when the page check just showed that nothing loads through the proxy ("no internet").
function vpnSig(ps) {
  const v = ps.value || {}, pac = v.pacScript || {}, r = v.rules || {};
  const raw = (pac.url || "") + "|" + (pac.data || "") + "|" + JSON.stringify(r.singleProxy || r.proxyForHttps || r.proxyForHttp || "");
  let h = 0; for (let i = 0; i < raw.length; i++) h = (h * 31 + raw.charCodeAt(i)) | 0;
  return String(h >>> 0);
}
async function vpnGoodLoad(key) {
  if (vpnGood.key === key && vpnGood.country) return;
  try { const g = ((await chrome.storage.local.get("hbm_vpn_good")) || {}).hbm_vpn_good; if (g && g.key === key && g.country) vpnGood = g; } catch (e) {}
}
function vpnGoodSave() { try { chrome.storage.local.set({ hbm_vpn_good: vpnGood }); } catch (e) {} }
async function webrtcGet() {
  try { const g = await chrome.privacy.network.webRTCIPHandlingPolicy.get({}); return { value: g.value || "", lvl: g.levelOfControl || "" }; } catch (e) { return null; }
}
async function vpnState(force) {
  let ps;
  try { ps = await chrome.proxy.settings.get({ incognito: false }); } catch (e) { return { state: "unknown", why: "proxy api" }; }
  const lvl = ps.levelOfControl || "", mode = (ps.value || {}).mode || "";
  // v1.0.39 kill switch: while it is ON (a switch running, or every VPN failed) the profile's traffic is blocked on
  // purpose: no IP lookups (they could not pass anyway), the badge says "VPN failed · traffic blocked"
  const ks = await ksGet();
  const ourPac = lvl === "controlled_by_this_extension" && ((ps.value || {}).pacScript || {}).data === KS_PAC_DATA;
  if ((ks && ks.on) || ourPac) {
    vpnCache = { key: "", country: "", at: 0, page: null, via: "" };
    return { state: "blocked", why: (ks && ks.why) || "kill switch on", lvl, mode, at: Date.now(), exts: await vpnExtList(), webrtc: await webrtcGet(),
             ks: { since: (ks && ks.since) || 0, dnr: !!(ks && ks.dnr), proxy: ourPac || !!(ks && ks.proxy), busy: ksBusy, tabs: ((ks && ks.tabs) || []).length } };
  }
  // the bridge never sets a proxy itself, so a pac/fixed proxy that policy does not hold is a VPN extension's
  // (Browsec). Its level reads "controllable_by_this_extension" (not "controlled_by_other_extensions") once the
  // bridge was (re)loaded after the VPN: Chrome ranks the newest-installed extension first.
  const held = lvl === "controlled_by_other_extensions" || lvl === "controllable_by_this_extension" || lvl === "controlled_by_this_extension";
  if (!held || !(mode === "pac_script" || mode === "fixed_servers")) { vpnCache = { key: "", country: "", at: 0, page: null, via: "" }; vpnGood = { key: "", country: "", at: 0 }; return { state: "off", lvl, mode, at: Date.now(), exts: await vpnExtList() }; }
  const key = lvl + "|" + mode + "|" + vpnSig(ps);
  await vpnGoodLoad(key);
  if (force || vpnCache.key !== key || Date.now() - vpnCache.at > 180000 || !vpnCache.country) {
    // a failed re-check right after a good one (one IP service timing out through the VPN) must not flip
    // the badge to Unknown and back: retry soon, keep the last good country (same proxy key, < 5 min old).
    // A forced check (Manager Refresh) reports exactly what it got.
    if (!force && vpnCache.key === key && !vpnCache.country && Date.now() - vpnCache.at < 20000 && (vpnGood.key === key || vpnCache.page !== null)) {
      // a failed lookup a moment ago: do not hammer the IP services on every report
    } else {
      let r = await ipCountryOnce();
      // one retry before anything shows Unknown / no internet (not when the page already proved traffic works)
      if (!r.country && r.page !== true && (force || vpnGood.key !== key || r.page === false)) { await sleep(2500); r = await ipCountryOnce(); }
      vpnCache = { key, country: r.country, at: Date.now(), page: r.page, via: r.via };
      if (vpnCache.country) { vpnGood = { key, country: vpnCache.country, at: vpnCache.at }; vpnGoodSave(); }
    }
  }
  const pc = pacCountry(ps);
  const ext = await vpnHolder(mode);
  const r = vpnState2(force, ps, key, lvl, mode, pc);
  r.ext = ext.name || ""; r.ext_id = ext.id || "";
  r.exts = await vpnExtList();
  r.webrtc = await webrtcGet();
  return r;
}
function vpnState2(force, ps, key, lvl, mode, pc) {
  if (vpnCache.country) return { state: "on", country: vpnCache.country, lvl, mode, at: vpnCache.at, via: vpnCache.via, pac_country: pc };
  // a real page in this profile could not load ANYTHING through the VPN's proxy (and the worker check failed too):
  // the VPN extension may say "connected", but this profile has no internet
  if (vpnCache.page === false) return { state: "noinet", why: "no internet through vpn", lvl, mode, at: vpnCache.at, pac_country: pc };
  // page traffic works through the proxy, only the IP-country services did not answer: VPN on, country from the
  // last verified look of this same setup, else from the proxy setup itself, else "?"
  if (vpnCache.page === true) {
    if (vpnGood.key === key && vpnGood.country) return { state: "on", country: vpnGood.country, lvl, mode, at: vpnGood.at, held_last: true, why: "country check blocked" };
    return { state: "on", country: pc, lvl, mode, at: vpnCache.at, via: pc ? "pac" : "", why: "country check blocked" };
  }
  // no hark.com tab to test real page traffic: the v1.0.34 rule (same verified setup = same exit), else unknown
  if (vpnGood.key === key && vpnGood.country)
    return { state: "on", country: vpnGood.country, lvl, mode, at: vpnGood.at, held_last: true };
  return { state: "unknown", why: "no page check", lvl, mode, at: vpnCache.at, pac_country: pc };
}
// v1.0.35 "Reconnect VPN" (manual, the user confirms it in the Manager; never automatic): turn the VPN extension that
// holds this profile's proxy (Browsec) off and on again. Browsec restores its last connection when it loads, with a
// fresh server list and session - the fix for "Browsec says connected but nothing loads". Needs "management".
async function vpnExtension() {
  if (!chrome.management || !chrome.management.getAll) return { err: "no management permission" };
  const all = (await chrome.management.getAll()).filter(x => x.type === "extension" && x.id !== chrome.runtime.id && x.enabled && (x.permissions || []).includes("proxy"));
  const b = all.filter(x => /browsec/i.test(x.name || ""));
  if (b.length === 1) return { ext: b[0] };
  let mode = "";
  try { mode = (((await chrome.proxy.settings.get({ incognito: false })) || {}).value || {}).mode || ""; } catch (e) {}
  const held = mode === "pac_script" || mode === "fixed_servers";
  if (!held) {
    // v1.0.38: nothing holds the proxy ("VPN not connected") and Browsec is switched OFF: switch Browsec on again
    // (also when an idle hide.me copy is enabled: it is only the fallback)
    const offB = (await chrome.management.getAll()).filter(x => x.type === "extension" && x.id !== chrome.runtime.id && !x.enabled
      && /browsec/i.test(x.name || "") && (x.permissions || []).includes("proxy"));
    if (offB.length === 1) return { ext: offB[0], off: true };
  }
  if (all.length === 1) return { ext: all[0] };
  if (!all.length) {
    // v1.0.38: Browsec is there but switched OFF ("VPN not connected"): the reconnect switches it on again
    const off = (await chrome.management.getAll()).filter(x => x.type === "extension" && x.id !== chrome.runtime.id && !x.enabled
      && /browsec/i.test(x.name || "") && (x.permissions || []).includes("proxy"));
    if (off.length === 1) return { ext: off[0], off: true };
  }
  return { err: all.length ? "more than one VPN extension" : "no VPN extension found" };
}
async function vpnReconnect(visible) {
  const t0 = Date.now();
  try {
    const { ext, err, off } = await vpnExtension();
    if (!ext) return { ok: false, err };
    // v1.0.38 visible (the user's Refresh click): Browsec's Extensions page in front, so its switch is seen going off/on
    if (visible) { await recTab("chrome://extensions/?id=" + ext.id, "ext"); await sleep(1500); }
    if (!off) {
      await chrome.management.setEnabled(ext.id, false);
      await sleep(2000);
    }
    await chrome.management.setEnabled(ext.id, true);
    // give it time to set its proxy again (Browsec: PAC back within a few seconds)
    let mode = "";
    for (let i = 0; i < 20; i++) {
      await sleep(500);
      try { const ps = await chrome.proxy.settings.get({ incognito: false }); mode = (ps.value || {}).mode || ""; if (mode === "pac_script" || mode === "fixed_servers") break; } catch (e) {}
    }
    await sleep(1500);
    return { ok: true, name: ext.name || "", proxy_back: mode === "pac_script" || mode === "fixed_servers", ms: Date.now() - t0, visible: !!visible, was_off: !!off };
  } catch (e) { return { ok: false, err: String(e && e.message || e).slice(0, 200) }; }
}
// ---------- v1.0.36 VPN fallback (hide.me) ----------
// When Browsec says "connected" but nothing loads, the Manager (Settings > VPN > Auto fallback VPN, or the user's
// "Use fallback VPN") switches THIS profile to "hide.me Proxy" (free, no account, no data cap): Browsec off, hide.me on
// and connected. hide.me has no API for other extensions and Chrome lets no extension script or debug another
// extension's pages ("Cannot access a chrome-extension:// URL of different extension", tested). The Manager therefore
// loads its own unpacked copy of hide.me (same store id, from the store CRX) with one extra file, hbm_auto.js, in the
// popup page: opened as a tab with ?hbm_auto=1 it picks a free location and switches the proxy on, checks a real page
// load through it, and reports its state in the tab title ("HBM:<state>:<detail>"), which this bridge can read (tabs).
const HIDEME_ID = "ohjocgmpmlfahafbipehkhbaacoemojp";
const HIDEME_RX = /hide\.?me/i;   // "hide.me Proxy"
function isHideme(x) { return x && (x.id === HIDEME_ID || HIDEME_RX.test(x.name || "")); }
async function vpnExts() {
  if (!chrome.management || !chrome.management.getAll) return [];
  return (await chrome.management.getAll()).filter(x => x.type === "extension" && x.id !== chrome.runtime.id && (x.permissions || []).includes("proxy"));
}
// which VPN extension holds this profile's proxy (Chrome does not say which one): the only enabled one; with both on,
// hide.me sets fixed_servers (SOCKS5) and Browsec a PAC script
async function vpnHolder(mode) {
  try {
    const on = (await vpnExts()).filter(x => x.enabled);
    if (!on.length || !(mode === "pac_script" || mode === "fixed_servers")) return {};
    if (on.length === 1) return { name: isHideme(on[0]) ? "hide.me" : on[0].name, id: on[0].id };
    const one = on.find(isHideme), other = on.find(x => !isHideme(x));
    if (mode === "fixed_servers" && one) return { name: "hide.me", id: one.id };
    if (mode === "pac_script" && other) return { name: other.name, id: other.id };
  } catch (e) {}
  return {};
}
// runs IN a page (injected): can this profile load anything? opaque no-cors loads of two well-known small pages
async function pageNetLook() {
  const one = async u => {
    const ac = new AbortController(); const tm = setTimeout(() => ac.abort(), 7000);
    try { await fetch(u, { mode: "no-cors", cache: "no-store", credentials: "omit", signal: ac.signal }); return true; } catch (e) { return false; } finally { clearTimeout(tm); }
  };
  // hark.com's own site first (same origin: never blocked by the page's CSP), then two well-known pages
  for (const u of [location.origin + "/favicon.ico?hbm=" + Date.now(), "https://www.google.com/generate_204?hbm=" + Date.now(), "https://example.com/?hbm=" + Date.now()])
    if (await one(u)) return { net: true, url: u.split("?")[0] };
  return { net: false };
}
// a real page load in this profile (when no hark.com tab is open): a background tab to example.com
async function tabNetLook(visible) {
  let t = null;
  try {
    // v1.0.38 visible (the user's Refresh click): the test page is the ACTIVE tab and stays open until the run ends
    if (visible) t = await recTab("https://example.com/?hbm_nettest=" + Date.now(), "test");
    else t = await chrome.tabs.create({ url: "https://example.com/?hbm_nettest=" + Date.now(), active: false });
    const end = Date.now() + 15000;
    while (Date.now() < end) {
      await sleep(700);
      const x = await chrome.tabs.get(t.id).catch(() => null);
      if (!x) return { net: false, why: "tab gone" };
      if (x.status === "complete") {
        try {
          const [r] = await chrome.scripting.executeScript({ target: { tabId: t.id }, func: () => document.title || "" });
          return { net: true, url: "example.com", title: (r && r.result) || "" };
        } catch (e) {
          if (/error page/i.test(String(e && e.message))) return { net: false, why: "error page" };
          // no script access: the real page's title is "Example Domain"; Chrome's error page is titled with the host
          return { net: /^Example Domain$/i.test(x.title || ""), why: "title " + (x.title || "").slice(0, 40) };
        }
      }
    }
    return { net: false, why: "timeout" };
  } catch (e) { return { net: false, why: String(e && e.message || e).slice(0, 120) }; }
  finally { if (t && !visible) chrome.tabs.remove(t.id).catch(() => {}); else if (t) await sleep(1200); }
}
// v1.0.36 the REAL internet test before any fallback: a page-context load inside the hark.com tab (Browsec answers
// proxy auth for page traffic, not for this worker's own fetches), else a background test tab. Two tries ~10 s
// apart: one blip never counts as "no internet".
async function vpnNetTest(tries, visible) {
  const out = [];
  for (let i = 0; i < (tries || 2); i++) {
    if (i) await sleep(10000);
    let r = null;
    const t = await vpnPageTab();
    if (t) {
      if (visible) { await chrome.tabs.update(t.id, { active: true }).catch(() => {}); await sleep(1000); }
      for (const world of ["ISOLATED", "MAIN"]) {
        try {
          const [x] = await chrome.scripting.executeScript({ target: { tabId: t.id }, world, func: pageNetLook });
          if (x && x.result && typeof x.result.net === "boolean") { r = Object.assign({ via: "hark tab" }, x.result); break; }
        } catch (e) { if (/error page/i.test(String(e && e.message))) { r = { net: false, via: "hark tab", why: "error page" }; break; } }
      }
    }
    if (!r || !r.net) {
      const y = await tabNetLook(visible);
      r = Object.assign({ via: "test tab" }, y, r && !r.net ? { hark_tab: false } : {});
    }
    out.push(r);
    if (r.net) return { ok: true, tries: out, at: Date.now() };
  }
  return { ok: false, tries: out, at: Date.now() };
}
async function waitProxy(pred, ms) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    try { const ps = await chrome.proxy.settings.get({ incognito: false }); if (pred(ps)) return ps; } catch (e) {}
    await sleep(500);
  }
  return null;
}
async function closeHidemeTabs(keepId) {
  try {
    for (const t of await chrome.tabs.query({})) {
      const u = t.url || t.pendingUrl || "";
      if (t.id === keepId) continue;
      // hide.me opens its welcome page (chrome-extension://<id>/welcome.html) on install; its links go to hide.me
      if (/^https?:\/\/([a-z0-9-]+\.)?hide\.me\//i.test(u) || u.startsWith(`chrome-extension://${HIDEME_ID}/`)) await chrome.tabs.remove(t.id).catch(() => {});
    }
  } catch (e) {}
}
// Browsec off, hide.me on + connected (its free location in Browsec's country when it has one: US, NL, CH; else US)
async function vpnFallback(c) {
  const t0 = Date.now(), steps = [];
  const step = s => { steps.push(Math.round((Date.now() - t0) / 1000) + "s " + s); };
  let tab = null, prevTab = null;
  try {
    const all = await vpnExts();
    const one = all.find(isHideme);
    if (!one) return { ok: false, err: "hide.me not installed", need_install: true, steps };
    // remember what we turn off, for "Back to Browsec"
    const others = all.filter(x => !isHideme(x) && x.enabled);
    const prev = ((await chrome.storage.local.get("hbm_vpn_prev").catch(() => ({}))) || {}).hbm_vpn_prev || [];
    const ids = Array.from(new Set(prev.concat(others.map(x => x.id))));
    await chrome.storage.local.set({ hbm_vpn_prev: ids });
    for (const x of others) { await chrome.management.setEnabled(x.id, false); step("off " + x.name); }
    if (!one.enabled) { await chrome.management.setEnabled(one.id, true); step("on hide.me"); await sleep(2500); }
    // the popup page as a tab, with our automation switched on
    const cc = /^[A-Z]{2}$/.test(c.country || "") ? c.country : "";
    // v1.0.36: the popup tab opens in the FOREGROUND (a VPN popup page in a background tab was seen to stall on the
    // test PC); the tab the user was on is made active again as soon as the popup tab is closed
    try { const [a] = await chrome.tabs.query({ active: true, lastFocusedWindow: true }); if (a) prevTab = a.id; } catch (e) {}
    tab = await chrome.tabs.create({ url: `chrome-extension://${one.id}/popup.html?hbm_auto=1&cc=${cc}`, active: true });
    step("popup tab open" + (cc ? " (wants " + cc + ")" : ""));
    let state = "", detail = "", last = "";
    const end = Date.now() + (c.timeout_ms || 125000);
    while (Date.now() < end) {
      await sleep(800);
      const x = await chrome.tabs.get(tab.id).catch(() => null);
      if (!x) { state = "fail"; detail = "popup tab closed"; break; }
      const m = String(x.title || "").match(/^HBM:([a-z_]+):?(.*)$/);
      if (m && m[0] !== last) { last = m[0]; step("popup " + m[1] + (m[2] ? " " + m[2] : "")); }
      if (m && (m[1] === "connected" || m[1] === "fail")) { state = m[1]; detail = m[2]; break; }
    }
    if (!state) { state = "fail"; detail = "timeout (" + (last || "no answer from the hide.me page") + ")"; }
    if (c.visible) await sleep(1500);         // v1.0.38: the user sees hide.me's page with the result
    const ps = await waitProxy(p => (p.value || {}).mode === "fixed_servers", state === "connected" ? 8000 : 1000);
    const held = !!ps;
    step("proxy " + (held ? "fixed_servers (hide.me)" : "not set by hide.me"));
    const country = state === "connected" ? (detail.match(/^[A-Z]{2}/) || [""])[0] : "";
    return { ok: state === "connected" && held, state, err: state === "connected" ? (held ? "" : "connected but no proxy") : detail, country,
             wanted: cc, steps, ms: Date.now() - t0 };
  } catch (e) {
    return { ok: false, err: String(e && e.message || e).slice(0, 200), steps, ms: Date.now() - t0 };
  } finally {
    if (tab) await chrome.tabs.remove(tab.id).catch(() => {});
    await closeHidemeTabs(-1);
    // v1.0.38 visible run: the tab the user was on comes back when the whole Refresh is over (rec_end)
    if (prevTab != null && !c.visible) await chrome.tabs.update(prevTab, { active: true }).catch(() => {});
  }
}
// "Back to Browsec": hide.me off, the VPN it replaced (Browsec) on again
async function vpnBack() {
  const t0 = Date.now();
  try {
    const all = await vpnExts();
    const prev = ((await chrome.storage.local.get("hbm_vpn_prev").catch(() => ({}))) || {}).hbm_vpn_prev || [];
    for (const x of all.filter(isHideme)) if (x.enabled) await chrome.management.setEnabled(x.id, false);
    let back = all.filter(x => !isHideme(x) && prev.includes(x.id));
    if (!back.length) back = all.filter(x => !isHideme(x) && /browsec/i.test(x.name || ""));
    for (const x of back) await chrome.management.setEnabled(x.id, true);
    await chrome.storage.local.remove("hbm_vpn_prev").catch(() => {});
    const ps = await waitProxy(p => ["pac_script", "fixed_servers"].includes((p.value || {}).mode), 10000);
    await sleep(1500);
    return { ok: back.length > 0, names: back.map(x => x.name), proxy_back: !!ps, err: back.length ? "" : "no Browsec to turn on", ms: Date.now() - t0 };
  } catch (e) { return { ok: false, err: String(e && e.message || e).slice(0, 200), ms: Date.now() - t0 }; }
}
// ---------- v1.0.39 FAST switch + kill switch (no real-IP leak while the VPN changes) ----------
// The user's requirement (Dec 17 2026): Browsec without internet -> straight to hide.me USA (no long Browsec retry loop),
// and from the moment Browsec is switched off until hide.me USA is proven (exit US + a real page load) the profile must
// never send traffic DIRECTLY. Two layers, both held by this bridge:
//  1 declarativeNetRequest dynamic rules: block every http(s)/ws(s) request of the profile's pages and workers (loopback
//    excluded: the Manager's 127.0.0.1 bridge port). Independent of proxy precedence. Chrome never applies one
//    extension's rules to ANOTHER extension's requests, so hide.me's own server-list / connect checks still work.
//  2 chrome.proxy blackhole: a mandatory PAC 'PROXY 127.0.0.1:9' (no DIRECT fallback) for everything else.
//    Chrome ranks extensions that control the proxy by install time (newest wins). Measured on Chromium 156
//    (tests/killswitch_e2e.py): an outranked extension's set() still SUCCEEDS and is STORED, and becomes effective the
//    moment every newer controller is disabled / cleared. So the blackhole is set BEFORE Browsec is switched off (no gap
//    either way), and when the bridge outranks hide.me, hide.me cannot take the proxy (its popup reports "another
//    extension controls the proxy"): hbm_auto.js then says HBM:need_release, the bridge clears ONLY its proxy layer
//    (pages stay blocked by layer 1) and hide.me connects.
//  The Hark tabs are blanked (about:blank, URLs kept) during the switch and reopened only when a VPN is proven; WebRTC is
//  locked to disable_non_proxied_udp in every profile (bridge start + every switch). Both layers are released ONLY after
//  the new VPN holds the proxy AND a test page (the only tab let through, by a session allow rule) loads with exit US.
//  hide.me USA fails (and Browsec does not pass the US + internet test either) -> both layers stay ON: badge
//  "VPN failed · traffic blocked"; nothing goes direct. Every step is time-stamped in the job's steps (recovery log).
const KS_RULES = [39001, 39002], KS_ALLOW = 39010;
const KS_TYPES = ["main_frame", "sub_frame", "stylesheet", "script", "image", "font", "object", "xmlhttprequest", "ping", "csp_report",
                  "media", "websocket", "webtransport", "webbundle", "other"];
const KS_PAC_DATA = "function FindProxyForURL(url, host) { return 'PROXY 127.0.0.1:9'; }";
const KS_PAC = { mode: "pac_script", pacScript: { data: KS_PAC_DATA, mandatory: true } };
let ksBusy = false;
async function ksGet() { try { return ((await chrome.storage.local.get("hbm_ks")) || {}).hbm_ks || null; } catch (e) { return null; } }
async function ksSave(o) { try { if (o) await chrome.storage.local.set({ hbm_ks: o }); else await chrome.storage.local.remove("hbm_ks"); } catch (e) {} }
function ksErr(e) { return String((e && e.message) || e || "").slice(0, 160); }
async function webrtcLock() {
  // v1.0.39: never a non-proxied UDP path (WebRTC could show the real IP while the VPN changes)
  try {
    const p = chrome.privacy && chrome.privacy.network && chrome.privacy.network.webRTCIPHandlingPolicy;
    if (!p) return { value: "", lvl: "", err: "no privacy api" };
    await p.set({ value: "disable_non_proxied_udp" }).catch(() => {});
    const g = await p.get({});
    return { value: g.value || "", lvl: g.levelOfControl || "" };
  } catch (e) { return { value: "", lvl: "", err: ksErr(e) }; }
}
async function ksProxyGet() {
  try {
    const ps = await chrome.proxy.settings.get({ incognito: false });
    const v = ps.value || {}, pac = (v.pacScript || {}).data || "";
    return { lvl: ps.levelOfControl || "", mode: v.mode || "", ours: ps.levelOfControl === "controlled_by_this_extension" && pac === KS_PAC_DATA, ps };
  } catch (e) { return { lvl: "", mode: "", ours: false, err: ksErr(e) }; }
}
async function ksProxyOn() {
  let err = "";
  try { await chrome.proxy.settings.set({ scope: "regular", value: KS_PAC }); } catch (e) { err = ksErr(e); }
  const g = await ksProxyGet();
  // stored = set() accepted (it may sit under a newer VPN extension and take effect when that one is switched off)
  return { stored: !err, effective: g.ours, lvl: g.lvl, mode: g.mode, err };
}
async function ksProxyOff() {
  try { await chrome.proxy.settings.clear({ scope: "regular" }); return { ok: true }; } catch (e) { return { ok: false, err: ksErr(e) }; }
}
async function ksDnrOn() {
  try {
    const cond = f => ({ urlFilter: f, resourceTypes: KS_TYPES, excludedRequestDomains: ["127.0.0.1", "localhost"] });
    await chrome.declarativeNetRequest.updateDynamicRules({ removeRuleIds: KS_RULES, addRules: [
      { id: KS_RULES[0], priority: 1, action: { type: "block" }, condition: cond("|http") },
      { id: KS_RULES[1], priority: 1, action: { type: "block" }, condition: cond("|ws") }] });
    const have = (await chrome.declarativeNetRequest.getDynamicRules()).map(r => r.id);
    return { ok: KS_RULES.every(id => have.includes(id)) };
  } catch (e) { return { ok: false, err: ksErr(e) }; }
}
async function ksDnrOff() {
  try {
    await chrome.declarativeNetRequest.updateDynamicRules({ removeRuleIds: KS_RULES });
    await chrome.declarativeNetRequest.updateSessionRules({ removeRuleIds: [KS_ALLOW] });
    return { ok: true };
  } catch (e) { return { ok: false, err: ksErr(e) }; }
}
async function ksAllowTab(tabId) {
  try {
    await chrome.declarativeNetRequest.updateSessionRules({ removeRuleIds: [KS_ALLOW], addRules: [
      { id: KS_ALLOW, priority: 100, action: { type: "allow" }, condition: { tabIds: [tabId], urlFilter: "|http", resourceTypes: KS_TYPES } }] });
    return true;
  } catch (e) { return false; }
}
async function ksAllowOff() { try { await chrome.declarativeNetRequest.updateSessionRules({ removeRuleIds: [KS_ALLOW] }); } catch (e) {} }
// v1.0.40: the Hark tabs are CLOSED (not blanked) when the traffic is blocked; their URLs are kept and reopened once a
// VPN is proven. A window whose only tabs are Hark tabs gets an empty tab first, so the window (and Cent) stays open.
const HARK_RX = /^https:\/\/([a-z0-9-]+\.)?hark\.com\//i;
async function ksCloseHark(ks) {
  const out = Array.isArray(ks.tabs) ? ks.tabs : [];
  let n = 0;
  try {
    const all = await chrome.tabs.query({});
    const hark = all.filter(t => HARK_RX.test(t.url || t.pendingUrl || ""));
    for (const w of new Set(hark.map(t => t.windowId))) {
      if (!all.some(t => t.windowId === w && !HARK_RX.test(t.url || t.pendingUrl || "")))
        await chrome.tabs.create({ windowId: w, url: "about:blank", active: true }).catch(() => {});
    }
    for (const t of hark) {
      const u = t.url || t.pendingUrl || "";
      if (!out.find(x => x.url === u)) out.push({ url: u, active: !!t.active });
      await chrome.tabs.remove(t.id).catch(() => {});
      n++;
    }
  } catch (e) {}
  ks.tabs = out;
  return n;
}
async function ksRestoreTabs(ks) {
  let n = 0;
  const open = {};
  try { for (const t of await chrome.tabs.query({})) open[t.url || t.pendingUrl || ""] = t.id; } catch (e) {}
  for (const x of (ks && ks.tabs) || []) {
    if (!HARK_RX.test(x.url || "")) continue;
    // a tab already on that URL (e.g. reopened by a restart while blocked) is reloaded, not opened twice
    if (open[x.url] != null) await chrome.tabs.reload(open[x.url]).catch(() => {});
    else await chrome.tabs.create({ url: x.url, active: !!x.active }).catch(() => {});
    n++;
  }
  return n;
}
// v1.0.40 kill switch = page/network BLOCK RULES only (declarativeNetRequest; hide.me's own requests are not touched,
// Chrome never applies one extension's rules to another extension). The bridge NEVER holds chrome.proxy any more:
// a proxy held by the bridge outranked hide.me ("another extension is controlling your proxy settings").
async function ksOn(why, step) {
  const ks = Object.assign((await ksGet()) || {}, { on: true, why: why || "", since: Date.now() });
  const w = await webrtcLock();
  const d = await ksDnrOn();
  const g = await ksProxyGet();
  if (g.ours) await ksProxyOff();          // an old (1.0.39) blackhole of ours: never hold the proxy
  ks.dnr = !!d.ok; ks.proxy = false;
  await ksSave(ks);                        // saved before the tabs close: a restart keeps the block + the URLs
  const n = d.ok ? await ksCloseHark(ks) : 0;     // no block = nothing closed (the switch does not run)
  await ksSave(ks);
  step(`1 traffic BLOCKED (${why}): block rules ${d.ok ? "ON" : "FAILED " + (d.err || "")}, WebRTC ${w.value || "?"}; bridge holds no proxy`);
  step(`2 Hark tabs closed: ${n} (reopened when the VPN is proven)`);
  return { ok: !!d.ok, dnr: !!d.ok, webrtc: w };
}
async function ksOff(step) {
  const ks = (await ksGet()) || {};
  const a = await ksProxyOff();
  const d = await ksDnrOff();
  await ksSave(null);
  const n = await ksRestoreTabs(ks);
  step(`kill switch OFF: block rules ${d.ok ? "removed" : "remove FAILED " + d.err}${a.ok ? "" : ", proxy clear FAILED " + a.err}, ${n} Hark tab(s) reopened`);
  return a.ok && d.ok;
}
// a REAL page load + exit country through the proxy that holds the profile now, in the ONE tab the block rules let
// through (a session allow rule for its tab id). v1.0.40: only when a VPN holds a FIXED proxy (hide.me: SOCKS5 fixed
// servers never fall back to DIRECT). A PAC proxy (Browsec) may send hosts DIRECT, so it is never tested this way
// (v1.0.39 "Browsec exit PK" = the test tab went out DIRECT from the real IP).
async function ksTestTab(step, visible, who) {
  let t = null;
  try {
    const h = await ksHeldByVpn();
    if (!h.ok || h.g.mode !== "fixed_servers") return { net: false, country: "", why: "no fixed VPN proxy (" + (h.g.mode || "none") + "): test not run (it could go direct)" };
    const sp = (((h.g.ps || {}).value || {}).rules || {}).singleProxy || {};
    if (!sp.host) return { net: false, country: "", why: "fixed proxy without a server" };
    t = await chrome.tabs.create({ url: "about:blank", active: !!visible });
    if (!(await ksAllowTab(t.id))) return { net: false, country: "", why: "allow rule failed" };
    await chrome.tabs.update(t.id, { url: "https://hark.com/robots.txt?hbm_kstest=" + Date.now() });
    const end = Date.now() + 20000;
    let x = null;
    while (Date.now() < end) {
      await sleep(500);
      x = await chrome.tabs.get(t.id).catch(() => null);
      if (!x) return { net: false, country: "", why: "test tab gone" };
      if (x.status === "complete" && /^https:/.test(x.url || "")) break;
    }
    let r = null;
    for (const world of ["ISOLATED", "MAIN"]) {
      try {
        const [y] = await chrome.scripting.executeScript({ target: { tabId: t.id }, world, func: pageIpLook, args: [IPS] });
        if (y && y.result && typeof y.result.net === "boolean") { r = y.result; break; }
      } catch (e) { if (/error page/i.test(String(e && e.message))) { r = { net: false, country: "", why: "error page" }; break; } }
    }
    r = r || { net: false, country: "", why: "no script access (" + ((x && x.status) || "?") + ")" };
    // TEST-ONLY hook (tests/killswitch_e2e.py, vpn_fallback_e2e.py, recovery_e2e.py): the local test proxies have no
    // geography (they exit through the test PC's own line), so a test sets the simulated exit country per VPN
    // ({browsec: "NL", hideme: "US"} or one code). Never set in real profiles (only a test writes hbm_test_geo).
    let g = self.HBM_TEST_GEO;
    if (g === undefined) { try { g = ((await chrome.storage.local.get("hbm_test_geo")) || {}).hbm_test_geo; } catch (e) {} }
    if (r.net && g !== undefined && g !== null) r.country = typeof g === "object" ? String(g[who] || "") : String(g);
    return r;
  } catch (e) { return { net: false, country: "", why: ksErr(e) }; }
  finally {
    await ksAllowOff();
    if (t) await chrome.tabs.remove(t.id).catch(() => {});
  }
}
async function ksHeldByVpn() {
  const g = await ksProxyGet();
  return { ok: !g.ours && (g.mode === "pac_script" || g.mode === "fixed_servers") && g.lvl !== "controlled_by_this_extension", g };
}
// every enabled proxy-controlling extension except hide.me (Browsec, other VPNs) off: nothing may outrank hide.me
async function ksOthersOff(step) {
  const out = [];
  for (const x of (await vpnExts()).filter(x => !isHideme(x) && x.enabled)) {
    const prev = ((await chrome.storage.local.get("hbm_vpn_prev").catch(() => ({}))) || {}).hbm_vpn_prev || [];
    await chrome.storage.local.set({ hbm_vpn_prev: Array.from(new Set(prev.concat([x.id]))) });
    await chrome.management.setEnabled(x.id, false).catch(() => {});
    out.push(x.name || x.id);
  }
  if (out.length) step("4 off: " + out.join(", "));
  return out;
}
// the Manager's own hide.me copy (unpacked, with its auto-connect page) = installType "development". The Chrome Web
// Store copy cannot be driven (Chrome lets no extension script another extension's page and hide.me takes no outside
// messages): the Manager restarts the profile with its copy (same store id; an unpacked copy outranks a store install).
function hidemeOurs(x) { return !!x && x.installType === "development"; }
async function ksTryHideme(c, step) {
  let all = await vpnExts();
  let one = all.find(isHideme);
  if (!one) return { ok: false, err: "hide.me not installed", need_install: true, short: "hide.me not installed" };
  if (!hidemeOurs(one) && !c.no_install) {
    step(`3 hide.me is the Chrome Web Store copy (${one.installType}): the Manager loads its own copy (profile restart)`);
    return { ok: false, err: "hide.me Web Store copy: the Manager's copy is needed", need_install: true, short: "loading hide.me" };
  }
  await ksOthersOff(step);
  const g0 = await ksProxyGet();
  if (g0.ours) await ksProxyOff();
  if (!one.enabled) { await chrome.management.setEnabled(one.id, true); step("3 hide.me enabled"); await sleep(2500); }
  else step("3 hide.me installed + enabled" + (hidemeOurs(one) ? "" : " (Web Store copy: " + one.installType + ")"));
  const g1 = await ksProxyGet();
  step(`proxy before hide.me connects: ${g1.mode || "none"} (${g1.lvl}); bridge holds none`);
  let tab = null, state = "", detail = "", last = "", freed = 0, answered = false;
  try {
    tab = await chrome.tabs.create({ url: `chrome-extension://${one.id}/popup.html?hbm_auto=1&cc=US&ks=1`, active: true });
    step("5 hide.me: connecting USA");
    const t0 = Date.now(), end = t0 + (c.timeout_ms || 125000);
    while (Date.now() < end) {
      await sleep(600);
      const x = await chrome.tabs.get(tab.id).catch(() => null);
      if (!x) { state = "fail"; detail = "popup tab closed"; break; }
      const m = String(x.title || "").match(/^HBM:([a-z_]+):?(.*)$/);
      if (m) answered = true;
      if (!answered && Date.now() - t0 > 20000) { state = "fail"; detail = "noscript"; break; }
      if (m && m[0] !== last) { last = m[0]; step("popup " + m[1] + (m[2] ? " " + m[2] : "")); }
      if (m && m[1] === "need_release" && freed < 2) {
        // hide.me says another extension holds the proxy: free it (ours cleared, every other proxy extension off)
        freed++;
        const a = await ksProxyOff();
        const off = await ksOthersOff(step);
        step(`proxy freed for hide.me (bridge clear ${a.ok ? "ok" : a.err}${off.length ? ", off " + off.join(", ") : ""}); pages still blocked`);
      }
      if (m && (m[1] === "connected" || m[1] === "fail")) { state = m[1]; detail = m[2]; break; }
    }
    if (!state) { state = "fail"; detail = "timeout (" + (last || "no answer from the hide.me page") + ")"; }
    if (c.visible) await sleep(1200);
  } finally {
    if (tab) await chrome.tabs.remove(tab.id).catch(() => {});
    await closeHidemeTabs(-1);
  }
  if (detail === "noscript") {
    step("hide.me page did not answer in 20 s: not the Manager's copy (Web Store copy?)");
    if (!c.no_install) return { ok: false, err: "hide.me page did not answer (Web Store copy?)", need_install: true, short: "loading hide.me" };
    detail = "hide.me page did not answer (the Web Store copy may still be loaded instead of the Manager's)";
  }
  let country = state === "connected" ? (detail.match(/^[A-Z]{2}/) || [""])[0] : "";
  let short = "hide.me didn't connect";
  if (state === "connected") {
    const h = await ksHeldByVpn();
    step("proxy now " + h.g.mode + " (" + h.g.lvl + ")" + (h.ok ? ": held by hide.me" : ": NOT held by hide.me"));
    if (h.ok) {
      const tt = await ksTestTab(step, c.visible, "hideme");
      step(`6 test page through hide.me: ${tt.net ? "loads" : "FAILED " + (tt.why || "")}, exit ${tt.country || "?"}`);
      const cc = tt.country || country;
      if (tt.net && cc === "US") return { ok: true, holder: "hide.me", country: "US" };
      detail = !tt.net ? "nothing loads through hide.me" : `exit ${cc || "unknown"} is not US`;
      short = !tt.net ? "no internet via hide.me" : "hide.me exit not US";
    } else detail = "hide.me says connected but does not hold the proxy";
  } else if (/another extension|not release|still holds/i.test(detail)) short = "proxy held by another extension";
  // failed: hide.me off (nothing half-on); the block rules stay -> nothing goes direct
  try { await chrome.management.setEnabled(one.id, false); } catch (e) {}
  step(`hide.me USA failed (${detail}): hide.me off, traffic stays blocked`);
  return { ok: false, err: "hide.me USA: " + (detail || state), country, short };
}
// Browsec on again (only when the Manager asks: Auto fallback VPN OFF and Browsec switched off). Its PAC may send hosts
// DIRECT, so no test page is loaded through it (that could leak); it holding the proxy is the result.
async function ksTryBrowsec(c, step) {
  const all = await vpnExts();
  const b = all.find(x => !isHideme(x) && /browsec/i.test(x.name || ""));
  if (!b) return { ok: false, err: "no Browsec in this profile", short: "no Browsec" };
  for (const x of all.filter(isHideme)) if (x.enabled) { await chrome.management.setEnabled(x.id, false); step("off hide.me"); }
  if (b.enabled) { await chrome.management.setEnabled(b.id, false); await sleep(1000); }
  await chrome.management.setEnabled(b.id, true);
  step("on " + b.name);
  let h = null;
  for (let i = 0; i < 10; i++) { await sleep(1000); h = await ksHeldByVpn(); if (h.ok) break; }
  step("proxy now " + h.g.mode + " (" + h.g.lvl + ")" + (h.ok ? ": held by Browsec (not page-tested: its PAC may go direct)" : ": NOT held by Browsec"));
  if (h.ok) return { ok: true, holder: b.name || "Browsec", country: pacCountry(h.g.ps) || "" };
  await chrome.management.setEnabled(b.id, false).catch(() => {});
  return { ok: false, err: "Browsec did not take the proxy", short: "Browsec didn't connect" };
}
// the Manager's ONE job (v1.0.40, the user's simple flow): 1 block traffic (rules), 2 close the Hark tabs, 3 hide.me
// installed (else the Manager loads its copy: profile restart, the block stays) + enabled, 4 Browsec (+ any other proxy
// extension) off, 5 hide.me USA connected, 6 proven (fixed proxy held by hide.me, test page exit US) -> block off, Hark
// tabs back, badge "VPN on · US". Failed -> traffic stays blocked ("VPN failed · traffic blocked"). order ["hideme"]
// (default) or ["browsec"] (Auto fallback VPN OFF: Browsec switched back on).
async function vpnSwitch(c) {
  const t0 = Date.now(), steps = [];
  const step = s => { const d = new Date(); steps.push(d.toISOString().slice(11, 23) + "Z +" + ((Date.now() - t0) / 1000).toFixed(1) + "s " + s); };
  const order = (Array.isArray(c.order) && c.order.length ? c.order : ["hideme"]).filter(x => x === "hideme" || x === "browsec");
  ksBusy = true;
  try {
    let prevTab = null;
    try { const [a] = await chrome.tabs.query({ active: true, lastFocusedWindow: true }); if (a && !HARK_RX.test(a.url || "")) prevTab = a.id; } catch (e) {}
    const k = await ksOn(c.why || "VPN switch", step);
    if (!k.ok) {
      // the block rules could not be set: switching now could leak -> nothing is switched, the Hark tabs come back
      const ks0 = await ksGet(); await ksDnrOff(); await ksSave(null); await ksRestoreTabs(ks0);
      return { ok: false, err: "traffic block (rules) could not be set: VPN not switched", ks_failed: true, short: "block failed", steps };
    }
    const errs = [];
    let short = "";
    for (const cand of order) {
      const r = cand === "hideme" ? await ksTryHideme(c, step) : await ksTryBrowsec(c, step);
      if (r.need_install && !c.no_install) {
        // the block stays (rules persist over the restart, the Hark tabs stay closed); the Manager restarts the profile
        step("waiting for the Manager to load hide.me (profile restart); traffic stays blocked");
        return { ok: false, need_install: true, err: r.err, short: r.short || "loading hide.me", steps, ms: Date.now() - t0 };
      }
      if (r.ok) {
        await ksOff(step);
        if (cand === "browsec") await chrome.storage.local.remove("hbm_vpn_prev").catch(() => {});
        if (prevTab != null && !c.visible) await chrome.tabs.update(prevTab, { active: true }).catch(() => {});
        step(`DONE: ${r.holder} holds the proxy` + (r.country ? `, exit ${r.country}` : "") + (cand === "hideme" ? ", real page load OK" : ""));
        return { ok: true, holder: r.holder, country: r.country || "", via: cand, steps, ms: Date.now() - t0 };
      }
      errs.push(r.err || cand + " failed");
      short = short || r.short || "";
    }
    const ks = (await ksGet()) || {};
    ks.on = true; ks.why = "VPN failed: " + (short || errs.join("; ")); ks.blocked_at = Date.now();
    await ksSave(ks);
    step(`ALL FAILED: traffic stays BLOCKED (block rules ${ks.dnr ? "on" : "off"}); nothing goes direct`);
    return { ok: false, blocked: true, err: errs.join("; "), short: short || "VPN didn't connect", steps, ms: Date.now() - t0 };
  } catch (e) {
    step("error: " + ksErr(e) + " (traffic block kept ON)");
    return { ok: false, blocked: true, err: ksErr(e), short: "error", steps, ms: Date.now() - t0 };
  } finally { ksBusy = false; }
}
async function ksBoot() {
  // every bridge start: WebRTC locked; a 1.0.39 blackhole of ours is CLEARED (the bridge never holds the proxy now: it
  // outranked hide.me); a block that was ON (blocked profile / a restart to load hide.me) stays ON (rules re-asserted)
  await webrtcLock();
  const g = await ksProxyGet();
  if (g.ours || g.lvl === "controlled_by_this_extension") await ksProxyOff();
  const ks = await ksGet();
  if (ks && ks.on && !ksBusy) { await ksDnrOn(); if (ks.proxy) { ks.proxy = false; await ksSave(ks); } }
}
ksBoot().catch(() => {});
// v1.0.38: the VPN extensions this profile has (name, id, enabled): the Manager sees "Browsec not installed"
async function vpnExtList() {
  try { return (await vpnExts()).map(x => ({ name: x.name || "", id: x.id, en: !!x.enabled })); } catch (e) { return null; }
}
// ---------- v1.0.38 Refresh recovery: visible steps ----------
// The user's Refresh click (master Refresh / VPN refresh icon) runs every step IN FRONT of the user in this profile:
// rec_begin brings this window up and remembers the tab the user was on; each step's page opens as the ACTIVE tab
// (recTab: one tab per kind, reused) and stays open; rec_end closes those tabs and gives the user's tab back - or, when
// a step failed, leaves the failing step's tab on screen. Automatic recovery never sends these (it stays quiet).
async function recGet() { try { return ((await chrome.storage.local.get("hbm_rec")) || {}).hbm_rec || null; } catch (e) { return null; } }
async function recSet(r) { try { if (r) await chrome.storage.local.set({ hbm_rec: r }); else await chrome.storage.local.remove("hbm_rec"); } catch (e) {} }
async function recTab(url, kind) {
  const r = (await recGet()) || { opened: {}, prev: null };
  r.opened = r.opened || {};
  let t = null;
  const id = r.opened[kind];
  if (id != null) {
    t = await chrome.tabs.get(id).catch(() => null);
    if (t) t = await chrome.tabs.update(id, { url, active: true }).catch(() => null);
  }
  if (!t) {
    let w = null;
    if (r.win != null) w = await chrome.windows.get(r.win).catch(() => null);
    t = await chrome.tabs.create({ url, active: true, windowId: w ? w.id : undefined });
  }
  r.opened[kind] = t.id;
  await recSet(r);
  try { await chrome.windows.update(t.windowId, { focused: true }); } catch (e) {}
  return t;
}
async function harkProbe(tabId, ms) {
  const end = Date.now() + (ms || 25000);
  let x = null;
  while (Date.now() < end) {
    x = await chrome.tabs.get(tabId).catch(() => null);
    if (!x) return { ok: false, why: "tab closed" };
    if (x.status === "complete") break;
    await sleep(500);
  }
  if (!x || x.status !== "complete") return { ok: false, why: "page did not finish loading", url: (x && x.url) || "" };
  for (const world of ["ISOLATED", "MAIN"]) {
    try {
      const [r] = await chrome.scripting.executeScript({ target: { tabId }, world, func: () => {
        const p = location.pathname, txt = (document.body && document.body.innerText) || "";
        // Chrome's own "This site can't be reached" page (it can keep the site's address): never counts as loaded
        const neterr = location.protocol === "chrome-error:" || !!document.getElementById("main-frame-error")
          || !!(document.body && document.body.classList && document.body.classList.contains("neterror"));
        return { host: location.hostname, url: location.href.split("#")[0], title: document.title || "", len: txt.length, neterr,
                 signin: /sign-?in|login|verify-age/i.test(p) || !!document.querySelector("iframe[src*=framed-sign-in]"),
                 chat: p.startsWith("/chat") || p.startsWith("/project") };
      } });
      const v = r && r.result;
      if (v) {
        const ok = !v.neterr && /(^|\.)hark\.com$/.test(v.host) && (v.len > 0 || !!v.title);
        return Object.assign({ ok, why: ok ? "" : (v.neterr ? "error page (site can't be reached)" : "blank page") }, v);
      }
    } catch (e) {
      if (/error page/i.test(String(e && e.message))) return { ok: false, why: "error page (site can't be reached)", url: x.url || "" };
    }
  }
  return { ok: false, why: "no script access", url: x.url || "" };
}
async function harkCheck(c) {
  const vis = !!c.visible;
  let ts = [];
  try { ts = (await chrome.tabs.query({ url: "https://hark.com/*" })).filter(t => !t.discarded); } catch (e) {}
  ts.sort((a, b) => (b.active === true) - (a.active === true));
  let t = ts[0] || null, opened = false;
  if (!t) {
    if (vis) t = await recTab("https://hark.com/chat", "hark");
    else t = await chrome.tabs.create({ url: "https://hark.com/chat", active: false });
    opened = true;
  } else if (vis) {
    await chrome.tabs.update(t.id, { active: true }).catch(() => {});
    try { await chrome.windows.update(t.windowId, { focused: true }); } catch (e) {}
  }
  let r = await harkProbe(t.id, 30000), reloaded = false;
  if (!r.ok && !/tab closed/.test(r.why || "")) {
    await chrome.tabs.reload(t.id).catch(() => {});
    reloaded = true;
    await sleep(1500);
    r = await harkProbe(t.id, 30000);
  }
  if (vis) await sleep(1500);
  else if (opened && r.ok) chrome.tabs.remove(t.id).catch(() => {});
  return Object.assign({ id: c.id || "", opened, reloaded, tab: t.id, at: Date.now() }, r);
}
async function recCmd(c) {
  let out = { id: c.id || "", type: c.type, at: Date.now() };
  try {
    if (c.type === "rec_begin") {
      const w = await chrome.windows.getLastFocused({ populate: true }).catch(() => null);
      const a = w && (w.tabs || []).find(t => t.active);
      await recSet({ id: c.id || "", prev: a ? a.id : null, win: w ? w.id : null, opened: {}, visible: !!c.visible });
      if (c.visible && w) {
        const upd = { focused: true, drawAttention: true };
        if (w.state === "minimized") upd.state = "normal";
        await chrome.windows.update(w.id, upd).catch(() => {});
      }
      out.ok = true; out.prev_url = a ? (a.url || "") : "";
    } else if (c.type === "rec_tab") {
      const t = await recTab(c.url, c.kind || "step");
      out.ok = !!t; out.tab = t && t.id;
    } else if (c.type === "hark_check") {
      out = Object.assign(out, await harkCheck(c));
    } else if (c.type === "rec_end") {
      const r = await recGet();
      if (r && c.restore !== false) {
        for (const k of Object.keys(r.opened || {})) await chrome.tabs.remove(r.opened[k]).catch(() => {});
        if (r.prev != null) await chrome.tabs.update(r.prev, { active: true }).catch(() => {});
      }
      await recSet(null);
      out.ok = true; out.kept = c.restore === false;
    }
  } catch (e) { out.ok = false; out.err = String(e && e.message || e).slice(0, 200); }
  const body = Object.assign(await baseBody(), { build: CODE_BUILD, vpn_only: false, rec_ack: out });
  if (c.type === "hark_check") body.hark_check = out;
  await postReport(body);
}
let vpnJobBusy = false;
async function vpnJob(c) {
  if (vpnJobBusy) {
    await postReport(Object.assign(await baseBody(), { build: CODE_BUILD, vpn_only: true, vpn_job: { type: c.type, id: c.id || "", ok: false, err: "busy", at: Date.now() }, vpn: await vpnState(false).catch(() => ({ state: "unknown", why: "error" })) }));
    return;
  }
  vpnJobBusy = true;
  let res;
  try {
    if (c.type === "vpn_nettest") res = await vpnNetTest(c.tries || 2, !!c.visible);
    else if (c.type === "vpn_fallback") res = await vpnFallback(c);
    else if (c.type === "vpn_switch") res = await vpnSwitch(c);
    else res = await vpnBack();
  } catch (e) { res = { ok: false, err: String(e && e.message || e).slice(0, 200) }; }
  finally { vpnJobBusy = false; }
  vpnCache.at = 0;
  await postReport(Object.assign(await baseBody(), { build: CODE_BUILD, tabs: [], windows: [], hark: null, vpn_only: true,
    vpn_job: Object.assign({ type: c.type, id: c.id || "", at: Date.now() }, res), vpn: await vpnState(true).catch(() => ({ state: "unknown", why: "error" })) }));
}
try { chrome.proxy.settings.onChange.addListener(() => { vpnCache.at = 0; report().catch(() => {}); }); } catch (e) {}
async function report(extra) {
  const tabs = await chrome.tabs.query({});
  const wins = await chrome.windows.getAll();
  const body = {
    email: await getEmail(),
    tag: await getTag(),
    ext_id: chrome.runtime.id,
    ver: chrome.runtime.getManifest().version,
    build: CODE_BUILD,
    windows: wins.map(w => ({ id: w.id, focused: w.focused, state: w.state })),
    tabs: tabs.map(t => ({ id: t.id, windowId: t.windowId, active: t.active, url: t.url || "", title: t.title || "" })),
    hark: extra || null,
    vpn: await vpnState(false).catch(() => ({ state: "unknown", why: "error" })),
    // v1.0.31: the Multi-View flag this bridge really has (the Manager sends 'bot' again when it differs)
    bot: !!((await chrome.storage.local.get("hbm_bot").catch(() => ({}))) || {}).hbm_bot
  };
  const res = await post("/report", body);
  await runCommands(res && res.commands);
}
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg && msg.type === "hbm_who") {
    // v1.0.22 voice notes: the page captures this profile's ID when a draft starts
    getTag().then(t => sendResponse({ tag: t || "" })).catch(() => sendResponse({ tag: "" }));
    return true;
  }
  if (msg && msg.type === "voice_result") {
    // v1.0.22: tell the Manager what a voice note send did (no audio data)
    baseBody().then(b => postReport(Object.assign(b, { voice_result: Object.assign({}, msg.result || {}, { tabId: sender.tab && sender.tab.id }) })))
      .then(() => sendResponse({ ok: true })).catch(e => sendResponse({ ok: false, err: String(e) }));
    return true;
  }
  if (msg && msg.type === "hark_state") {
    const st = Object.assign({}, msg.state, { tabId: sender.tab && sender.tab.id, windowId: sender.tab && sender.tab.windowId });
    report(st).then(() => sendResponse({ ok: true })).catch(e => sendResponse({ ok: false, err: String(e) }));
    return true;
  }
});
chrome.tabs.onActivated.addListener(() => report().catch(() => {}));
chrome.tabs.onRemoved.addListener(() => report().catch(() => {}));
chrome.runtime.onStartup.addListener(() => { report().catch(() => {}); injectExisting("startup").catch(() => {}); });
// heartbeat: a profile with no Hark tab still checks in (and picks up Manager commands) every 30 s
try { chrome.alarms.create("hbm-beat", { periodInMinutes: 0.5 }); chrome.alarms.onAlarm.addListener(a => { if (a.name === "hbm-beat") report().catch(() => {}); }); } catch (e) {}
// v1.0.24: every open Hark tab runs THIS version's content script. After an update / reload Chrome does not put the
// new content.js into tabs that are already open (their old copy keeps running, orphaned): inject it where no live
// copy of this version answers. The new copy retires the old one's UI itself. Runs on install / update / reload,
// browser start and whenever the Manager turns the Multi-View tile on.
async function injectExisting(why) {
  const want = chrome.runtime.getManifest().version;
  const tabs = await chrome.tabs.query({ url: "https://hark.com/*" });
  for (const t of tabs) {
    const r = await chrome.tabs.sendMessage(t.id, { type: "hbm_ping" }).catch(() => null);
    if (r && r.ver === want) continue;
    try { await chrome.scripting.executeScript({ target: { tabId: t.id }, files: ["content.js"] }); console.info("[hbm] content.js injected", t.id, why || ""); } catch (e) {}
  }
}
chrome.runtime.onInstalled.addListener(d => { injectExisting("installed:" + ((d && d.reason) || "")).catch(() => {}); report().catch(() => {}); });
