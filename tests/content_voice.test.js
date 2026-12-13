// node tests/content_voice.test.js  (needs: npm i jsdom@24; NODE_PATH may point at it) -- v1.0.22 voice notes in
// content.js: the pure state machine (hold = record, release = Paused draft, hold again = resume, Restart, Send once,
// a failed send keeps the draft), WAV / resample / timer helpers, and the whole flow on a mock Hark page with a fake
// microphone (getUserMedia + Web Audio stubs): mic shown only for Multi-View tiles, "Hold to record" hover text,
// recording UI, resume appends audio, Restart clears it, Send attaches ONE .wav through the chat's own file input and
// confirms it in the chat, chat changed / limit-locked / permission denied / no mic errors on this page only.
// v1.0.23: slide up to lock (lock target + "Slide up to lock", "Locked", release keeps recording, red Pause button,
// leaving the zone = normal release, Send straight from Locked) and the local Play / Pause preview of the paused draft;
// the saved draft (chrome.storage.local, profile + chat URL): restored after a reload, resume appends, Restart / a
// confirmed send delete it, a failed send keeps it, another chat / profile never shows it (pages sharing one store).
const { JSDOM, VirtualConsole } = require("jsdom");
const fs = require("fs");
const src = fs.readFileSync(require("path").join(__dirname, "..", "extension", "content.js"), "utf8");
const out = [];
const ok = (n, c, e) => { out.push(`${c ? "PASS" : "FAIL"} ${n} :: ${JSON.stringify(e === undefined ? "" : e).slice(0, 300)}`); };
const sleep = ms => new Promise(r => setTimeout(r, ms));

function page(opts) {
  opts = opts || {};
  const html = `<!doctype html><body><header><button id="avatar" aria-label="Account">A</button></header>
    <div data-testid="message-list"><div data-row-slot><div data-entry-kind="message" data-role="assistant" data-message-id="a1"><div data-testid="bubble-wrap-host"><div data-testid="message-text"><p>Hi there</p></div></div></div></div></div>
    <div id="cwrap" ${opts.locked ? "inert" : ""}><div id="carousel-slot"></div><div data-composer-pill="true" id="pill"><textarea data-testid="chat-input" aria-label="Message input"></textarea>
    <input type="file" multiple id="file"><button type="button" aria-label="Add attachment">+</button>
    <button type="button" data-testid="send-button" aria-label="Start dictation" id="sendb">mic</button></div></div>
    ${opts.locked ? "<p>You’ve reached your monthly limit. Upgrade to Hark Pro² to continue.</p>" : ""}</body>`;
  const vc = new VirtualConsole();
  const dom = new JSDOM(html, { url: opts.url || "https://hark.com/chat", runScripts: "outside-only", pretendToBeVisual: true, virtualConsole: vc });
  const w = dom.window, d = w.document;
  Object.defineProperty(w, "innerWidth", { value: 1200, configurable: true });
  Object.defineProperty(w, "innerHeight", { value: 900, configurable: true });
  w.HTMLElement.prototype.getBoundingClientRect = function () {
    if (this.id === "pill") return { left: 100, top: 800, width: 900, height: 52, right: 1000, bottom: 852, x: 100, y: 800 };
    return { left: 10, top: 300, width: 80, height: 30, right: 90, bottom: 330, x: 10, y: 300 };
  };
  // ---- fake microphone ----
  const mic = { mode: opts.mic || "ok", procs: [], opened: 0, stopped: 0 };
  w.navigator.mediaDevices = { getUserMedia: () => {
    mic.opened++;
    if (mic.mode !== "ok") { const e = new Error(mic.mode); e.name = mic.mode; return Promise.reject(e); }
    return Promise.resolve({ getTracks: () => [{ stop: () => { mic.stopped++; } }] });
  } };
  class Node0 { connect() {} disconnect() {} }
  w.AudioContext = class { constructor() { this.sampleRate = 48000; this.state = "running"; this.destination = new Node0(); }
    resume() { return Promise.resolve(); } close() { return Promise.resolve(); }
    createMediaStreamSource() { return new Node0(); }
    createAnalyser() { const a = new Node0(); a.fftSize = 1024; a.getByteTimeDomainData = arr => { for (let i = 0; i < arr.length; i++) arr[i] = 128 + Math.round(40 * Math.sin(i / 5)); }; return a; }
    createGain() { const g = new Node0(); g.gain = { value: 1 }; return g; }
    createScriptProcessor() { const p = new Node0(); mic.procs.push(p); return p; } };
  mic.feed = (buffers) => {           // push N buffers of 4096 samples (48 kHz) into the live segment
    const p = mic.procs[mic.procs.length - 1];
    for (let i = 0; i < buffers; i++) { const f = new Float32Array(4096); for (let k = 0; k < 4096; k++) f[k] = 0.3 * Math.sin((i * 4096 + k) / 9); p.onaudioprocess({ inputBuffer: { getChannelData: () => f } }); }
  };
  // ---- mock Hark: attach -> chip, Send message -> a new user message carrying that file ----
  const hark = { posts: [], attachClicks: 0 };
  const file = d.getElementById("file");
  let files = null;
  Object.defineProperty(file, "files", { get: () => files, set: v => { files = v; } });
  w.DataTransfer = class { constructor() { const l = []; this.items = { add: f => l.push(f) }; this.files = l; } };
  w.performance.getEntriesByType = () => [];
  // v1.0.24: Hark's upload as the page's PerformanceObserver sees it: presign -> PUT of the file (URL carries its
  // name) -> finalize. Send presses before the finalize are IGNORED (as the real page does), opts.upMs = upload time
  const pos = [];
  w.PerformanceObserver = class { constructor(cb) { this.cb = cb; } observe() { pos.push(this); } disconnect() { const i = pos.indexOf(this); if (i >= 0) pos.splice(i, 1); } };
  const emit = (name, it, st) => pos.slice().forEach(o => o.cb({ getEntries: () => [{ name, initiatorType: it, startTime: w.performance.now(), responseStatus: st || 200 }] }));
  hark.ignored = 0; hark.uploaded = true;
  const sendb = d.getElementById("sendb");
  // v1.0.25: the box holds SEVERAL attachments (a new file is added to the carousel, as the real page does), Send
  // posts ONE message with every attached file + the typed text
  const box = []; hark.box = box;
  const ta = d.querySelector("textarea");
  const drawBox = () => {
    const slot = d.getElementById("carousel-slot");
    slot.innerHTML = box.length ? `<div data-testid="carousel">${box.map(f => `<div role="button" aria-label="Open preview for ${f.name}">${f.name}</div><button type="button" aria-label="Remove ${f.name}">x</button>`).join("")}</div>` : "";
    box.forEach(f => slot.querySelector(`[aria-label="Remove ${f.name}"]`).addEventListener("click", () => { box.splice(box.indexOf(f), 1); hark.removed = (hark.removed || 0) + 1; drawBox(); }));
    sendb.setAttribute("aria-label", box.length || (opts.textEnablesSend && ta.value.trim()) ? "Send message" : "Start dictation");
  };
  hark.drawBox = drawBox;
  file.addEventListener("change", () => {
    if (opts.noChip) return;
    const f = files[0];
    if (opts.refuse && opts.refuse.test(f.name)) { setTimeout(() => emit("https://hark.com/api/files/upload/u1/presign", "fetch", 415), 30); return; }
    hark.uploaded = false;
    setTimeout(() => emit("https://hark.com/api/files/upload/u1/presign", "fetch", 200), 30);
    setTimeout(() => { emit("https://store.example/u1/files/123_" + encodeURIComponent(f.name), "xmlhttprequest", opts.putFail || 200); if (!opts.putFail) hark.uploaded = true; }, 60 + (opts.upMs || 50));
    setTimeout(() => { if (!opts.putFail) emit("https://hark.com/api/files/u1/abc/finalize", "fetch", 200); }, 90 + (opts.upMs || 50));
    if (opts.replaceBox) box.length = 0;
    box.push(f); hark.attaches = (hark.attaches || 0) + 1;
    drawBox();
    hark.lastFile = f;
  });
  sendb.addEventListener("click", () => {
    if (sendb.getAttribute("aria-label") !== "Send message") { hark.dictation = (hark.dictation || 0) + 1; return; }
    if (!hark.uploaded || opts.ignoreSend) { hark.ignored++; return; }          // still uploading: the real page does nothing
    const fs = box.slice(), id = "m" + (hark.posts.length + 1), text = ta.value;
    const f = fs[0] || { name: "", size: 0, type: "" };
    hark.posts.push({ id, name: f.name, size: f.size, type: f.type, file: f, names: fs.map(x => x.name), text });
    box.length = 0; ta.value = ""; drawBox();
    setTimeout(() => {
      const row = d.createElement("div"); row.setAttribute("data-row-slot", "");
      row.innerHTML = `<div data-entry-kind="message" data-message-id="${id}"><div data-testid="message-bubble">${fs.map(x => `<button type="button" data-attachment-file aria-label="Open preview for ${x.name}">${x.name}</button>`).join("")}<p>${text}</p></div></div>`;
      d.querySelector("[data-testid=message-list]").appendChild(row);
    }, 300);
  });
  const listeners = [], msgs = [], rtl = [];
  const store = opts.store || {};
  store.hbm_bot = opts.enabled !== false;
  const pick = k => { const o = {}; (k == null ? Object.keys(store) : [].concat(k)).forEach(x => { if (store[x] !== undefined) o[x] = JSON.parse(JSON.stringify(store[x])); }); return o; };
  w.chrome = { runtime: { id: "hbmtestext", getManifest: () => ({ version: opts.ver || "1.0.28" }), lastError: null,
                          sendMessage: (m, cb) => { msgs.push(m); if (m.type === "hbm_who" && cb) setTimeout(() => cb({ tag: opts.tag || "umb001" }), 5); },
                          onMessage: { addListener(f) { rtl.push(f); } } },
               storage: { local: { get: k => Promise.resolve(pick(k)), set: o => { Object.assign(store, JSON.parse(JSON.stringify(o))); return Promise.resolve(); },
                                   remove: k => { [].concat(k).forEach(x => delete store[x]); return Promise.resolve(); } },
                          onChanged: { addListener: f => listeners.push(f) } } };
  w.HTMLCanvasElement.prototype.getContext = () => null;
  // ---- fake <audio> for the local draft preview (jsdom has no media playback) ----
  const audio = { made: [], urls: [] };
  w.URL.createObjectURL = b => { audio.urls.push(b); return "blob:hbm-" + audio.urls.length; };
  w.URL.revokeObjectURL = () => {};
  w.Audio = class { constructor(src) { this.src = src; this.paused = true; this.ended = false; this.currentTime = 0; this.l = {}; audio.made.push(this); }
    addEventListener(t, f) { (this.l[t] = this.l[t] || []).push(f); } fire(t) { (this.l[t] || []).forEach(f => f()); }
    play() { this.paused = false; this.ended = false; this.fire("play"); return Promise.resolve(); }
    pause() { if (!this.paused) { this.paused = true; this.fire("pause"); } }
    end() { this.paused = true; this.ended = true; this.fire("ended"); } };
  if (opts.before) opts.before(w, d);
  w.eval(src);
  const setEnabled = v => listeners.forEach(f => f({ hbm_bot: { newValue: v } }, "local"));
  const host = () => d.getElementById("hbm-vnote");
  const sr = () => host() && host().shadowRoot;
  const q = s => sr() && sr().querySelector(s);
  const ev = (type, x, y) => { const e = new w.Event(type, { bubbles: true, cancelable: true, composed: true }); e.button = 0; e.pointerId = 1; e.clientX = x || 0; e.clientY = y || 0; return e; };
  const move = async (x, y) => { q(".mic").dispatchEvent(ev("pointermove", x, y)); await sleep(20); };
  const hold = async () => { q(".mic").dispatchEvent(ev("pointerdown")); await sleep(30); };
  const release = async () => { q(".mic").dispatchEvent(ev("pointerup")); await sleep(30); };
  const A = k => host() && host().getAttribute(k);
  const until = async (f, ms) => { for (let i = 0; i < (ms || 3000) / 50 && !f(); i++) await sleep(50); return f(); };
  // a runtime message from the bridge's service worker to this page (v1.0.26 phone notes): -> the page's answer
  const rt = m => new Promise(res => { let done = false; for (const f of rtl) f(m, {}, x => { if (!done) { done = true; res(x); } }); setTimeout(() => { if (!done) res(undefined); }, 200); });
  return { w, d, mic, hark, msgs, setEnabled, host, q, hold, release, A, file, move, audio, store, until, emit, rt };
}

(async () => {
  // ================= pure state machine =================
  const { w: w0 } = page({ enabled: false });
  const R = w0.__hbmVoiceReduce;
  const kl0 = () => R(R(R(null, {}), { t: "press", id: "q" }), { t: "started" });
  let s = R(null, {});
  ok("sm: starts idle, no draft", s.st === "idle" && s.draft === null, s);
  s = R(s, { t: "press", id: "d1", tag: "umb001", url: "https://hark.com/chat", key: "chat", title: "Chat" });
  ok("sm: first hold -> starting, captures profile ID + chat URL + key", s.st === "starting" && s.draft.tag === "umb001" && s.draft.url === "https://hark.com/chat" && s.draft.key === "chat" && s.draft.dur === 0, s.draft);
  s = R(s, { t: "started" });
  ok("sm: mic open -> recording", s.st === "recording", s.st);
  ok("sm: Send while recording does nothing", R(s, { t: "send" }) === s);
  ok("sm: Restart while recording does nothing", R(s, { t: "restart" }) === s);
  s = R(s, { t: "release", seg: 2.048 });
  ok("sm: release -> Paused draft (nothing sent), 2.048 s, 1 part", s.st === "paused" && s.draft.dur === 2.048 && s.draft.segs === 1 && !s.sending, s.draft);
  s = R(s, { t: "press", id: "OTHER", tag: "zzz", url: "https://hark.com/project/x", key: "project:x" });
  ok("sm: hold again = resume the SAME draft (first-hold profile + chat kept)", s.st === "starting" && s.draft.id === "d1" && s.draft.tag === "umb001" && s.draft.url === "https://hark.com/chat", s.draft);
  s = R(R(s, { t: "started" }), { t: "release", seg: 1.024 });
  ok("sm: resume adds to the time (2.048 + 1.024 = 3.072), 2 parts", s.st === "paused" && s.draft.dur === 3.072 && s.draft.segs === 2, s.draft);
  const s2 = R(R(R(s, { t: "press" }), { t: "started" }), { t: "release", seg: 0.1 });
  ok("sm: a mis-tap (< 0.3 s) while paused keeps the draft unchanged", s2.st === "paused" && s2.draft.dur === 3.072 && s2.draft.segs === 2, s2.draft);
  const sr0 = R(s, { t: "restart" });
  ok("sm: Restart clears the draft + its capture (next hold starts at 00:00)", sr0.st === "idle" && sr0.draft === null && !sr0.err, sr0);
  const sr1 = R(sr0, { t: "press", id: "d2", tag: "uma001", url: "https://hark.com/chat", key: "chat" });
  ok("sm: after Restart a hold starts a NEW draft at 0 with a fresh capture", sr1.draft.id === "d2" && sr1.draft.dur === 0 && sr1.draft.tag === "uma001", sr1.draft);
  let ss = R(s, { t: "send" });
  ok("sm: Send on a paused draft -> sending with key id.parts", ss.st === "sending" && ss.sending === "d1.2", ss.sending);
  ok("sm: a second Send while sending is ignored", R(ss, { t: "send" }) === ss);
  ok("sm: hold while sending is ignored", R(ss, { t: "press" }) === ss);
  const sf = R(ss, { t: "send_fail", key: "d1.2", err: "Chat changed" });
  ok("sm: send failure -> Paused, SAME draft kept, error shown", sf.st === "paused" && sf.draft.id === "d1" && sf.draft.dur === 3.072 && sf.err === "Chat changed", sf);
  ok("sm: a stale result for another key is ignored", R(ss, { t: "send_ok", key: "zz.1" }) === ss);
  ss = R(R(sf, { t: "send" }), { t: "send_ok", key: "d1.2", msgId: "m1", name: "voice-note-d1-2.wav" });
  ok("sm: retry Send ok -> sent (msg id, duration), draft cleared, key remembered", ss.st === "sent" && ss.draft === null && ss.sent.msgId === "m1" && ss.sent.dur === 3.072 && ss.sentIds.includes("d1.2") && !ss.err, ss);
  const sentAgain = R(Object.assign({}, sf, { sentIds: ["d1.2"] }), { t: "send" });
  ok("sm: the same audio (key) can never be sent twice", sentAgain.st === "paused" && !sentAgain.sending, sentAgain.st);
  ok("sm: sent -> done -> idle", R(ss, { t: "done" }).st === "idle");
  ok("sm: hold after sent starts a new draft", R(ss, { t: "press", id: "d3" }).draft.id === "d3");
  let sm = R(R(null, {}), { t: "press", id: "e1" });
  const mf = R(sm, { t: "mic_fail", err: "Microphone permission denied" });
  ok("sm: mic failure on a new draft -> idle + error", mf.st === "idle" && mf.draft === null && /denied/.test(mf.err), mf);
  const mf2 = R(R(s, { t: "press" }), { t: "mic_fail", err: "No microphone found on this PC" });
  ok("sm: mic failure on resume keeps the paused draft", mf2.st === "paused" && mf2.draft.dur === 3.072 && /No microphone/.test(mf2.err), mf2);
  const rs = R(R(R(null, {}), { t: "press", id: "f" }), { t: "release", seg: 0 });
  ok("sm: released before the mic opened -> idle, nothing", rs.st === "idle" && rs.draft === null, rs);
  ok("sm: a too-short first tap -> idle (no empty draft)", R(R(R(R(null, {}), { t: "press", id: "g" }), { t: "started" }), { t: "release", seg: 0.2 }).st === "idle");
  ok("sm: Send in idle does nothing", R(R(null, {}), { t: "send" }).st === "idle");
  // ---- saved drafts (v1.0.23) ----
  const rr = R(R(null, {}), { t: "restore", draft: { id: "r1", tag: "umb001", url: "https://hark.com/chat", dur: 2.048, segs: 1 } });
  ok("sm save: restore of a saved draft -> Paused with its time + capture", rr.st === "paused" && rr.draft.id === "r1" && rr.draft.dur === 2.048 && rr.restored === true, rr);
  ok("sm save: restore ignored while recording / paused, or with no audio", R(kl0(), { t: "restore", draft: { id: "x", dur: 1 } }).st === "recording" && R(rr, { t: "restore", draft: { id: "x", dur: 1 } }).draft.id === "r1"
     && R(R(null, {}), { t: "restore", draft: { id: "x", dur: 0 } }).st === "idle");
  ok("sm save: stash (another chat) hides a paused draft -> idle", R(rr, { t: "stash" }).st === "idle" && R(rr, { t: "stash" }).draft === null);
  const i16 = new w0.Int16Array([0, 1, -1, 32767, -32768, 1234]);
  ok("b64: Int16 PCM round trip", Array.from(w0.__hbmVoiceUnB64(w0.__hbmVoiceB64(i16))).join() === Array.from(i16).join());
  ok("key: profile ID + chat URL (hash ignored), different chat / profile = different key", w0.__hbmVoiceKey("umb001", "https://hark.com/chat#x") === "hbmvn:umb001|https://hark.com/chat"
     && w0.__hbmVoiceKey("umb001", "https://hark.com/chat") !== w0.__hbmVoiceKey("uma001", "https://hark.com/chat")
     && w0.__hbmVoiceKey("umb001", "https://hark.com/chat") !== w0.__hbmVoiceKey("umb001", "https://hark.com/project/p/c"));
  // ---- slide up to lock (v1.0.23) ----
  let k = R(R(R(null, {}), { t: "press", id: "k1", tag: "umb001", url: "https://hark.com/chat" }), { t: "started" });
  const kl = R(k, { t: "lock" });
  ok("sm lock: drag into the lock zone while recording -> locked", kl.st === "recording" && kl.locked === true, kl);
  ok("sm lock: a release in locked mode keeps recording (same state object)", R(kl, { t: "release", seg: 2 }) === kl);
  ok("sm lock: leaving the zone before release -> unlocked; then release pauses", (() => { const u = R(kl, { t: "unlock" }); const p = R(u, { t: "release", seg: 1.5 }); return !u.locked && p.st === "paused" && p.draft.dur === 1.5 && !p.locked; })());
  const kp = R(kl, { t: "pause", seg: 2.5 });
  ok("sm lock: Pause button -> Paused draft (2.5 s), lock cleared", kp.st === "paused" && kp.draft.dur === 2.5 && kp.draft.segs === 1 && !kp.locked, kp);
  const kr = R(R(kp, { t: "press" }), { t: "started" });
  ok("sm lock: hold to resume -> same draft, unlocked again (lock offered again)", kr.st === "recording" && kr.draft.id === "k1" && !kr.locked && kr.draft.dur === 2.5, kr);
  const kr2 = R(R(kr, { t: "lock" }), { t: "pause", seg: 1 });
  ok("sm lock: resume + lock + Pause adds to the same draft (3.5 s, 2 parts)", kr2.st === "paused" && kr2.draft.dur === 3.5 && kr2.draft.segs === 2, kr2.draft);
  ok("sm lock: lock is ignored when not recording (paused / idle)", R(kp, { t: "lock" }) === kp && R(R(null, {}), { t: "lock" }).locked === false);
  ok("sm lock: Send while locked-recording is ignored by the reducer (the page pauses first)", R(kl, { t: "send" }) === kl);
  ok("sm lock: Restart resets a locked-then-paused draft to idle", (() => { const z = R(kp, { t: "restart" }); return z.st === "idle" && !z.draft && !z.locked; })());
  ok("sm lock: lock zone = lock target + margin", w0.__hbmVoiceInLock(50, 310, { left: 10, right: 90, top: 300, bottom: 330, width: 80 })
     && w0.__hbmVoiceInLock(50, 250, { left: 10, right: 90, top: 300, bottom: 330, width: 80 }) && !w0.__hbmVoiceInLock(50, 400, { left: 10, right: 90, top: 300, bottom: 330, width: 80 })
     && !w0.__hbmVoiceInLock(400, 310, { left: 10, right: 90, top: 300, bottom: 330, width: 80 }));
  // ================= helpers =================
  ok("fmt: 7 s -> 00:07, 65.9 -> 01:05, 0 -> 00:00", w0.__hbmVoiceFmt(7) === "00:07" && w0.__hbmVoiceFmt(65.9) === "01:05" && w0.__hbmVoiceFmt(0) === "00:00");
  ok("mic errors: denied / not found / busy mapped to plain text", /permission denied/i.test(w0.__hbmVoiceMicErr({ name: "NotAllowedError" })) && /No microphone/.test(w0.__hbmVoiceMicErr({ name: "NotFoundError" }))
     && /busy/.test(w0.__hbmVoiceMicErr({ name: "NotReadableError" })));
  const pcm = w0.__hbmVoiceResample([new w0.Float32Array(48000)], 48000, 16000);
  ok("resample: 1 s at 48 kHz -> 16000 samples", pcm.length === 16000, pcm.length);
  const wav = w0.__hbmVoiceWav([new w0.Int16Array(16000), new w0.Int16Array(8000)], 16000);
  const dv = new DataView(wav);
  const tag4 = o => String.fromCharCode(dv.getUint8(o), dv.getUint8(o + 1), dv.getUint8(o + 2), dv.getUint8(o + 3));
  ok("wav: RIFF/WAVE PCM mono 16 kHz 16-bit, two parts appended = 1.5 s of data", tag4(0) === "RIFF" && tag4(8) === "WAVE" && dv.getUint16(20, true) === 1 && dv.getUint16(22, true) === 1
     && dv.getUint32(24, true) === 16000 && dv.getUint16(34, true) === 16 && dv.getUint32(40, true) === 48000 && wav.byteLength === 44 + 48000, wav.byteLength);
  ok("want: hidden when not a tile and idle; shown for a tile with a composer; kept while a draft exists", !w0.__hbmVoiceWant(false, "idle", "/chat", true)
     && w0.__hbmVoiceWant(true, "idle", "/chat", true) && !w0.__hbmVoiceWant(true, "idle", "/chat", false) && w0.__hbmVoiceWant(false, "paused", "/chat", true)
     && !w0.__hbmVoiceWant(true, "idle", "/sign-in", true));
  // ================= flow on a mock Hark page =================
  const P = page({ enabled: false });
  await sleep(50);
  ok("flow: not a Multi-View tile -> no mic", !P.host() || P.host().style.display === "none", P.host() && P.host().style.display);
  P.setEnabled(true); await sleep(30);
  ok("flow: tile ON -> lime mic shown, fixed, top layer, outside body", P.host() && P.host().style.display === "block" && P.host().style.position === "fixed"
     && P.host().parentElement === P.d.documentElement, P.host() && P.host().style.cssText);
  ok("flow: mic sits above the composer at its right edge", P.host().style.right === "200px" && P.host().style.bottom === "114px", [P.host().style.right, P.host().style.bottom]);
  ok("flow: hover text 'Hold to record' (tooltip + hover label)", P.q(".mic").title === "Hold to record" && P.q(".hint").textContent === "Hold to record"
     && /\.mic:hover \.hint\{opacity:1\}/.test(P.q("style").textContent), P.q(".mic").title);
  await P.hold();
  ok("flow: hold -> recording: red mic, pill with dot + waveform + timer + 'Release to pause'", P.A("data-state") === "recording" && P.q(".mic").classList.contains("rec")
     && !!P.q(".pill .dot") && !!P.q(".pill canvas") && P.q(".pill .sub").textContent === "Release to pause" && P.q(".pill .time").textContent === "00:00", P.A("data-state"));
  ok("flow: first hold captured profile ID + chat URL", P.A("data-tag") === "umb001" && P.A("data-url") === "https://hark.com/chat", [P.A("data-tag"), P.A("data-url")]);
  P.mic.feed(24); await sleep(150);                     // 24 x 4096 @ 48 kHz = 2.048 s
  ok("flow: timer runs while held", P.q(".pill .time").textContent === "00:02", P.q(".pill .time").textContent);
  await P.release();
  ok("flow: release -> 'Paused' draft with its time, Restart + green Send, NOTHING sent", P.A("data-state") === "paused" && P.q(".tagp").textContent === "Paused"
     && P.q(".pill .time").textContent === "00:02" && !!P.q(".pill .restart") && !!P.q(".pill .send") && P.hark.posts.length === 0 && P.mic.stopped === 1, [P.A("data-state"), P.A("data-dur"), P.hark.posts.length]);
  ok("flow: paused: tooltip 'Hold to resume'; the hover label is hidden so it never covers Restart / Send", P.q(".mic").title === "Hold to resume"
     && P.q(".mic").classList.contains("paused") && /\.mic\.paused \.hint\{display:none\}|\.mic\.paused \.hint\{/.test(P.q("style").textContent) && P.q(".pill .sub").textContent === "Hold mic to resume");
  await P.hold();
  ok("flow: hold again resumes (same capture, timer continues from 00:02)", P.A("data-state") === "recording" && P.q(".pill .time").textContent === "00:02" && P.A("data-tag") === "umb001", P.q(".pill .time").textContent);
  P.mic.feed(12); await sleep(150);                     // + 1.024 s
  await P.release();
  ok("flow: resumed audio appended: 3.072 s = 2.048 + 1.024, 2 parts, 49152 samples", P.A("data-dur") === "3.072" && P.A("data-segs") === "2" && P.A("data-samples") === "49152"
     && P.q(".pill .time").textContent === "00:03", [P.A("data-dur"), P.A("data-segs"), P.A("data-samples")]);
  // chat changed -> error, draft kept, nothing attached / sent
  P.w.history.pushState({}, "", "/project/abc/xyz");
  P.q(".pill .send").click(); await sleep(100);
  ok("flow: Send after the chat changed -> red error on this page, draft kept, nothing attached or sent", P.A("data-state") === "paused" && /Chat changed/.test(P.A("data-err"))
     && !P.q(".err").hidden && P.A("data-dur") === "3.072" && P.hark.posts.length === 0 && !P.d.querySelector("[data-testid=carousel]"), P.A("data-err"));
  P.w.history.pushState({}, "", "/chat");
  await P.until(() => P.A("data-state") === "paused" && !!P.q(".pill .send"), 3000);   // (a stashed draft comes back for its own chat)
  P.q(".pill .send").click(); P.q(".pill .send") && P.q(".pill .send").click();      // double click
  await sleep(50);
  ok("flow: Send -> 'Sending…'", P.A("data-state") === "sending", P.A("data-state"));
  for (let i = 0; i < 40 && P.A("data-state") === "sending"; i++) await sleep(200);
  const post = P.hark.posts[0] || {};
  ok("flow: retry Send -> exactly ONE message with ONE .wav, confirmed by its message id", P.hark.posts.length === 1 && P.A("data-state") === "sent" && P.A("data-sent-msg") === "m1"
     && /^voice-note-.+-2\.wav$/.test(post.name || "") && post.type === "audio/wav" && !P.hark.dictation, [P.hark.posts.length, P.A("data-state"), post.name, P.A("data-err")]);
  ok("flow: the .wav holds the whole draft (44 + 49152*2 bytes = 3.072 s)", post.size === 44 + 49152 * 2, post.size);
  ok("flow: sent pill: play button + waveform + duration + check", !!P.q(".pill .play") && !!P.q(".pill canvas") && P.q(".pill .time").textContent === "00:03" && P.q(".pill .ok").textContent === "✓");
  ok("flow: the bridge was told (voice_result ok, tag, chat URL, msg id)", P.msgs.some(m => m.type === "voice_result" && m.result.ok && m.result.tag === "umb001" && m.result.url === "https://hark.com/chat" && m.result.msgId === "m1"),
     P.msgs.filter(m => m.type === "voice_result").map(m => m.result));
  await sleep(300);
  ok("flow: nothing more is sent later", P.hark.posts.length === 1);
  // Restart
  await P.hold(); P.mic.feed(12); await sleep(120); await P.release();
  ok("flow: new draft after a send starts at 0 (1.024 s)", P.A("data-dur") === "1.024" && P.A("data-segs") === "1", P.A("data-dur"));
  P.q(".pill .restart").click(); await sleep(30);
  ok("flow: Restart -> idle, draft + audio gone, mic back to 'Hold to record'", P.A("data-state") === "idle" && P.A("data-samples") === "0" && P.q(".pill").hidden && P.q(".mic").title === "Hold to record");
  await P.hold();
  ok("flow: after Restart the next hold starts at 00:00", P.q(".pill .time").textContent === "00:00" && P.A("data-dur") === "0");
  P.mic.feed(6); await sleep(120); await P.release();
  ok("flow: after Restart only the new audio is in the draft", P.A("data-samples") === "8192" && P.A("data-dur") === "0.512", [P.A("data-samples"), P.A("data-dur")]);
  ok("flow: still exactly one message posted overall", P.hark.posts.length === 1);
  // tile OFF while a draft exists: the draft stays visible; idle + OFF hides
  P.setEnabled(false); await sleep(30);
  ok("flow: Multi-View tile gone with a draft -> still shown (draft not lost)", P.host().style.display === "block");
  P.q(".pill .restart").click(); await sleep(30);
  ok("flow: idle + not a tile -> hidden", P.host().style.display === "none");
  // ================= slide up to lock + preview (v1.0.23) =================
  const K = page({}); await sleep(50);
  await K.hold();
  ok("lock: hold -> lock target shown with 'Slide up to lock'", !K.q(".lock").hidden && K.q(".lockhint").textContent === "Slide up to lock" && K.A("data-lock-ui") === "shown" && K.A("data-state") === "recording",
     [K.A("data-lock-ui"), K.q(".lockhint").textContent]);
  K.mic.feed(12); await sleep(120);
  await K.move(50, 310);
  ok("lock: drag up into the lock -> 'Locked' (armed)", K.A("data-locked") === "true" && K.q(".lock").classList.contains("armed") && K.q(".lockhint").textContent === "Locked" && K.q(".pill .sub").textContent === "Locked",
     [K.A("data-locked"), K.q(".lockhint").textContent]);
  await K.move(600, 700);
  ok("lock: leaving the lock zone while held -> unlocked again", K.A("data-locked") === "false" && K.q(".lockhint").textContent === "Slide up to lock");
  await K.move(40, 320);
  await K.release();
  ok("lock: release in locked mode -> still recording, red Pause button replaces the mic, '🔒 Locked' pill", K.A("data-state") === "recording" && K.A("data-locked") === "true"
     && K.q(".mic").hidden && !K.q(".pausebtn").hidden && K.q(".pausebtn").title === "Pause" && /Locked/.test(K.q(".pill").textContent) && K.q(".lock").hidden && K.A("data-lock-ui") === "pausebtn" && K.mic.stopped === 0,
     [K.A("data-state"), K.A("data-lock-ui")]);
  K.mic.feed(12); await sleep(150);
  ok("lock: timer keeps running after the mouse was released (00:02)", K.q(".pill .time").textContent === "00:02" && !!K.q(".pill canvas") && !!K.q(".pill .dot"), K.q(".pill .time").textContent);
  K.q(".pausebtn").click(); await sleep(30);
  ok("lock: Pause -> Paused draft 2.048 s, mic back, nothing sent", K.A("data-state") === "paused" && K.A("data-dur") === "2.048" && !K.q(".mic").hidden && K.q(".pausebtn").hidden
     && K.A("data-locked") === "false" && K.hark.posts.length === 0 && K.mic.stopped === 1, [K.A("data-state"), K.A("data-dur")]);
  ok("preview: Paused pill has a Play button LEFT of the waveform", (() => { const pv = K.q(".pill .pv"), cv = K.q(".pill canvas"); return !!pv && pv.title === "Play" && !!(pv.compareDocumentPosition(cv) & 4); })());
  K.q(".pill .pv").click(); await sleep(20);
  const a1 = K.audio.made[K.audio.made.length - 1];
  ok("preview: Play -> local audio of the whole draft plays, icon becomes Pause, nothing sent", !!a1 && !a1.paused && K.q(".pill .pv").title === "Pause" && K.A("data-preview") === "playing"
     && K.audio.urls[K.audio.urls.length - 1].size === 44 + 32768 * 2 && K.hark.posts.length === 0, [K.A("data-preview"), K.audio.urls.length && K.audio.urls[K.audio.urls.length - 1].size]);
  K.q(".pill .pv").click(); await sleep(20);
  ok("preview: Pause -> playback paused, icon back to Play", a1.paused && K.q(".pill .pv").title === "Play" && K.A("data-preview") === "stopped");
  K.q(".pill .pv").click(); await sleep(20);
  await K.hold();
  ok("preview: hold to resume stops playback; resume continues from 00:02, lock offered again", a1.paused && K.A("data-preview") === "stopped" && K.A("data-state") === "recording"
     && K.q(".pill .time").textContent === "00:02" && !K.q(".lock").hidden, [K.A("data-preview"), K.q(".pill .time").textContent]);
  K.mic.feed(12); await sleep(120);
  await K.release();
  ok("lock: unlocked release after resume -> Paused 3.072 s (2 parts)", K.A("data-state") === "paused" && K.A("data-dur") === "3.072" && K.A("data-segs") === "2", K.A("data-dur"));
  K.q(".pill .pv").click(); await sleep(20);
  const a2 = K.audio.made[K.audio.made.length - 1];
  ok("preview: plays the FULL combined draft (all resumed parts: 49152 samples)", a2 !== a1 && !a2.paused && K.audio.urls[K.audio.urls.length - 1].size === 44 + 49152 * 2, K.audio.urls[K.audio.urls.length - 1].size);
  a2.end(); await sleep(10);
  ok("preview: at the end the icon goes back to Play", K.q(".pill .pv").title === "Play" && K.A("data-preview") === "stopped");
  K.q(".pill .pv").click(); await sleep(20);
  K.q(".pill .restart").click(); await sleep(20);
  ok("preview: Restart stops playback and resets to 00:00 / idle", a2.paused && K.A("data-state") === "idle" && K.A("data-samples") === "0" && K.hark.posts.length === 0);
  // locked -> Send directly (stop + send), preview stops on Send
  await K.hold(); K.mic.feed(12); await sleep(100); await K.move(50, 310); await K.release();
  K.mic.feed(12); await sleep(100);
  ok("lock: new locked recording (2.048 s so far)", K.A("data-state") === "recording" && K.A("data-locked") === "true" && !!K.q(".pill .send"));
  K.q(".pill .send").click(); await sleep(50);
  for (let i = 0; i < 40 && K.A("data-state") === "sending"; i++) await sleep(200);
  ok("lock: Send straight from Locked = stop + send ONE note of the whole recording", K.hark.posts.length === 1 && K.A("data-state") === "sent" && K.hark.posts[0].size === 44 + 32768 * 2,
     [K.hark.posts.length, K.A("data-state"), K.A("data-err")]);
  await K.hold(); K.mic.feed(12); await sleep(100); await K.release();
  K.q(".pill .pv").click(); await sleep(20);
  const a3 = K.audio.made[K.audio.made.length - 1];
  K.q(".pill .send").click(); await sleep(30);
  for (let i = 0; i < 40 && K.A("data-state") === "sending"; i++) await sleep(200);
  ok("preview: Send stops playback; exactly one more note", a3.paused && K.hark.posts.length === 2 && K.A("data-state") === "sent", [a3.paused, K.hark.posts.length]);
  // ================= saved drafts: reload / other chat / other profile (v1.0.23) =================
  const ST = {}, KEY = "hbmvn:umb001|https://hark.com/chat";
  const S1 = page({ store: ST }); await sleep(60);
  await S1.hold(); S1.mic.feed(24); await sleep(120); await S1.release();
  await S1.until(() => ST[KEY] && ST[KEY].nseg === 1);
  ok("save: pause -> draft saved for profile + chat (1 part, 32768 samples, 2.048 s)", !!ST[KEY] && ST[KEY].nseg === 1 && ST[KEY].samples === 32768 && ST[KEY].dur === 2.048 && !!ST[KEY + "#s0"],
     ST[KEY] && { nseg: ST[KEY].nseg, samples: ST[KEY].samples });
  const S2 = page({ store: ST }); await S2.until(() => S2.A("data-state") === "paused");
  ok("save: reload of the same chat -> draft restored as Paused, timer 00:02, same audio", S2.A("data-state") === "paused" && S2.A("data-restored") === "1" && S2.q(".pill .time").textContent === "00:02"
     && S2.A("data-samples") === "32768" && S2.A("data-tag") === "umb001" && S2.A("data-url") === "https://hark.com/chat", [S2.A("data-state"), S2.A("data-samples")]);
  S2.q(".pill .pv").click(); await sleep(20);
  ok("save: preview plays the restored audio", S2.A("data-preview") === "playing" && S2.audio.urls[S2.audio.urls.length - 1].size === 44 + 32768 * 2);
  await S2.hold();
  ok("save: hold to resume the restored draft: timer continues from 00:02, playback stopped", S2.A("data-state") === "recording" && S2.q(".pill .time").textContent === "00:02" && S2.A("data-preview") === "stopped");
  S2.mic.feed(12); await sleep(120); await S2.release();
  await S2.until(() => ST[KEY] && ST[KEY].nseg === 2);
  ok("save: resumed draft = old + new parts (3.072 s, 49152 samples), saved as 2 parts", S2.A("data-dur") === "3.072" && S2.A("data-samples") === "49152" && ST[KEY].nseg === 2 && ST[KEY].samples === 49152,
     [S2.A("data-dur"), ST[KEY] && ST[KEY].samples]);
  const O1 = page({ store: ST, url: "https://hark.com/project/p1/c9" }); await sleep(300);
  ok("save: another chat of the same profile shows no draft", O1.A("data-state") === "idle" && O1.A("data-samples") === "0");
  const O2 = page({ store: ST, tag: "uma001" }); await sleep(300);
  ok("save: another profile shows no draft", O2.A("data-state") === "idle");
  S2.w.history.pushState({}, "", "/project/p1/c9"); await S2.until(() => S2.A("data-state") === "idle", 2000);
  ok("save: in-page switch to another chat hides the draft (still saved)", S2.A("data-state") === "idle" && !!ST[KEY]);
  S2.w.history.pushState({}, "", "/chat"); await S2.until(() => S2.A("data-state") === "paused", 2000);
  ok("save: back to its chat -> the draft is back (3.072 s)", S2.A("data-state") === "paused" && S2.A("data-samples") === "49152");
  S2.file.dispatchEvent = () => true;                     // Hark never takes the file -> the send fails
  S2.q(".pill .send").click(); await S2.until(() => S2.A("data-state") === "paused" && !!S2.A("data-err"), 20000);
  ok("save: failed send -> error, draft kept + still saved", /Upload failed/.test(S2.A("data-err")) && !!ST[KEY] && ST[KEY].samples === 49152 && S2.hark.posts.length === 0, S2.A("data-err"));
  const S3 = page({ store: ST }); await S3.until(() => S3.A("data-state") === "paused");
  ok("save: reload after the failed send -> draft restored (3.072 s, 2 parts)", S3.A("data-state") === "paused" && S3.A("data-samples") === "49152" && S3.A("data-segs") === "2");
  S3.q(".pill .send").click(); await S3.until(() => S3.A("data-state") === "sent", 8000);
  await S3.until(() => !ST[KEY], 2000);
  ok("save: Send from the restored draft -> ONE note (whole audio), saved draft cleared", S3.hark.posts.length === 1 && S3.hark.posts[0].size === 44 + 49152 * 2 && !ST[KEY] && !ST[KEY + "#s0"] && !ST[KEY + "#s1"],
     [S3.hark.posts.length, Object.keys(ST)]);
  const S4 = page({ store: ST }); await sleep(300);
  ok("save: reload after the confirmed send -> no draft", S4.A("data-state") === "idle");
  await S4.hold(); S4.mic.feed(12); await sleep(120); await S4.release(); await S4.until(() => !!ST[KEY]);
  S4.q(".pill .restart").click(); await S4.until(() => !ST[KEY], 2000);
  const S5 = page({ store: ST }); await sleep(300);
  ok("save: Restart deletes the saved draft (reload shows none)", !ST[KEY] && S5.A("data-state") === "idle");
  await S5.hold(); S5.mic.feed(12); await S5.until(() => ST[KEY] && ST[KEY].live > 0, 1500);
  ok("save: while recording a live part is auto-saved", !!ST[KEY] && ST[KEY].live === 16384 && !!ST[KEY + "#live"], ST[KEY] && ST[KEY].live);
  const S6 = page({ store: ST }); await S6.until(() => S6.A("data-state") === "paused");
  ok("save: reload during a recording -> the live part comes back as a Paused draft (1.024 s)", S6.A("data-state") === "paused" && S6.A("data-samples") === "16384");
  // ================= errors on THIS page only =================
  const D = page({ mic: "NotAllowedError" }); await sleep(40);
  await D.hold(); await sleep(30);
  ok("error: permission denied -> red message on this tile, idle, nothing sent", D.A("data-state") === "idle" && /permission denied/i.test(D.A("data-err")) && !D.q(".err").hidden && D.hark.posts.length === 0, D.A("data-err"));
  await D.release();
  const N = page({ mic: "NotFoundError" }); await sleep(40);
  await N.hold();
  ok("error: no microphone -> 'No microphone found on this PC'", /No microphone found/.test(N.A("data-err")) && N.A("data-state") === "idle", N.A("data-err"));
  ok("error: another page (the permission-denied one) is not affected by this one", /permission denied/i.test(D.A("data-err")) && !/No microphone/.test(D.A("data-err")));
  const L = page({ locked: true }); await sleep(40);
  await L.hold(); L.mic.feed(12); await sleep(120); await L.release();
  L.q(".pill .send").click(); for (let i = 0; i < 20 && L.A("data-state") === "sending"; i++) await sleep(100);
  ok("error: limit-locked chat -> 'usage limit reached', draft kept, nothing attached", L.A("data-state") === "paused" && /usage limit/.test(L.A("data-err")) && L.A("data-dur") === "1.024"
     && L.hark.posts.length === 0 && !L.file.files, [L.A("data-state"), L.A("data-err"), L.A("data-dur")]);
  const U = page({ noChip: true }); await sleep(40);
  await U.hold(); U.mic.feed(12); await sleep(120); await U.release();
  U.q(".pill .send").click(); for (let i = 0; i < 80 && U.A("data-state") === "sending"; i++) await sleep(200);
  ok("error: upload not taken by Hark -> 'Upload failed', draft kept, Send never pressed", U.A("data-state") === "paused" && /Upload failed/.test(U.A("data-err")) && U.hark.posts.length === 0 && !U.hark.dictation, [U.A("data-state"), U.A("data-err"), U.hark.posts.length]);
  const T = page({ tag: "uma001" }); await sleep(40);
  ok("pages are independent: a second page shows its own idle mic", T.A("data-state") === "idle" && !T.A("data-err"));

  // ================= v1.0.24: size, Opus / Ogg, upload wait, busy, retired old UI, takeover, orphan =================
  ok("size: 0.73 MB / 1.2 MB / 12 MB formatting", w0.__hbmVoiceSize(0.73 * 1048576) === "0.73 MB" && w0.__hbmVoiceSize(1.24 * 1048576) === "1.2 MB" && w0.__hbmVoiceSize(12.4 * 1048576) === "12 MB",
     [w0.__hbmVoiceSize(0.73 * 1048576), w0.__hbmVoiceSize(1.24 * 1048576)]);
  ok("size: 3:12 estimate = 6144044 B WAV (5.9 MB) vs ~0.59 MB Opus (measured ~25 kbps)", w0.__hbmVoiceEst(192, false) === 6144044 && w0.__hbmVoiceEst(192, true) === 614520,
     [w0.__hbmVoiceEst(192, false), w0.__hbmVoiceEst(192, true)]);
  // Ogg Opus muxer: parse it back and check every page
  const crcRef = b => { let c = 0; for (const x of b) { c ^= x << 24; for (let j = 0; j < 8; j++) c = (c & 0x80000000) ? ((c << 1) ^ 0x04c11db7) : (c << 1); c >>>= 0; } return c >>> 0; };
  const pk = []; for (let i = 0; i < 150; i++) { const b = new w0.Uint8Array(i === 7 ? 300 : 80); b.fill(i & 255); pk.push({ data: b, samples48: 960 }); }
  const ogg = w0.__hbmOggOpus(pk, { rate: 16000, preSkip: 312, total48: 150 * 960 - 500 });
  const pages = []; let off = 0, crcOk = true, packetsBack = 0;
  while (off < ogg.length) {
    const v = new DataView(ogg.buffer, ogg.byteOffset + off);
    const tagS = String.fromCharCode(ogg[off], ogg[off + 1], ogg[off + 2], ogg[off + 3]);
    const nseg = ogg[off + 26], lace = Array.from(ogg.slice(off + 27, off + 27 + nseg)), len = 27 + nseg + lace.reduce((a, x) => a + x, 0);
    const pg = ogg.slice(off, off + len), want = v.getUint32(22, true); pg[22] = pg[23] = pg[24] = pg[25] = 0;
    if (crcRef(pg) !== want) crcOk = false;
    packetsBack += lace.filter(x => x < 255).length;
    pages.push({ tagS, flags: ogg[off + 5], gran: v.getUint32(6, true), seq: v.getUint32(18, true), body: String.fromCharCode.apply(null, Array.from(ogg.slice(off + 27 + nseg, off + 27 + nseg + 8))) });
    off += len;
  }
  const hd = new DataView(ogg.buffer, ogg.byteOffset + 28);
  ok("ogg: OggS pages, CRC valid on every page, OpusHead (BOS) + OpusTags, sequence numbers 0..n", crcOk && pages.every((p, i) => p.tagS === "OggS" && p.seq === i) && pages[0].flags === 2
     && pages[0].body === "OpusHead" && pages[1].body === "OpusTags" && pages.length === 5, pages.map(p => [p.flags, p.gran, p.body.slice(0, 4)]));
  ok("ogg: OpusHead v1, mono, pre-skip 312, input rate 16000", ogg[28 + 8] === 1 && ogg[28 + 9] === 1 && hd.getUint16(10, true) === 312 && hd.getUint32(12, true) === 16000);
  ok("ogg: all 150 packets (one > 255 B laced in 2 segments), last page EOS with granule = pre-skip + real length", packetsBack === 152 && pages[4].flags === 4 && pages[4].gran === 312 + 150 * 960 - 500
     && pages[2].gran === 312 + 50 * 960 && pages[3].gran === 312 + 100 * 960, [packetsBack, pages[4].gran]);
  // fake WebCodecs Opus encoder in the page: 320 samples (20 ms @ 16 kHz) -> one 80-byte packet
  const fakeEnc = (w) => {
    w.AudioData = class { constructor(o) { this.numberOfFrames = o.numberOfFrames; this.sampleRate = o.sampleRate; } close() {} };
    w.AudioEncoder = class { constructor(cb) { this.cb = cb; this.left = 0; w.__encMade = (w.__encMade || 0) + 1; } configure(c) { w.__encCfg = c; }
      out() { const b = new Uint8Array(80); this.cb.output({ byteLength: 80, duration: 20000, copyTo: t => t.set(b) }, w.__encMeta ? { decoderConfig: { description: w.__encMeta } } : undefined); }
      encode(a) { this.left += a.numberOfFrames; while (this.left >= 320) { this.left -= 320; this.out(); } }
      flush() { if (this.left > 0) { this.left = 0; this.out(); } return Promise.resolve(); } close() {} };
    w.AudioEncoder.isConfigSupported = c => Promise.resolve({ supported: c.codec === "opus" && c.sampleRate === 16000, config: c });
  };
  const O = page({ before: fakeEnc }); await sleep(60);
  await O.hold(); O.mic.feed(24); await sleep(150);
  ok("size: live while recording: '≈0.01 MB' estimate next to the timer (Opus available)", /^≈0\.0\d MB$/.test(O.q(".pill .size").textContent) && O.A("data-opus") === "true", [O.q(".pill .size").textContent, O.A("data-bytes")]);
  await O.release();
  ok("size: paused pill shows the estimated compressed size", /^≈0\.0\d MB$/.test(O.q(".pill .size").textContent) && Number(O.A("data-bytes")) < 20000, [O.q(".pill .size").textContent, O.A("data-bytes")]);
  O.q(".pill .send").click();
  await O.until(() => O.A("data-state") === "sent", 8000);
  const op = O.hark.posts[0] || {};
  const ob = op.file ? new Uint8Array(await new Promise(r => { const fr = new O.w.FileReader(); fr.onload = () => r(fr.result); fr.readAsArrayBuffer(op.file); })) : new Uint8Array(0);
  ok("opus: Send posts ONE .ogg (audio/ogg, OggS + OpusHead), 16 kHz mono 32 kbps voip/voice config, confirmed", O.hark.posts.length === 1 && /^voice-note-.+-1\.ogg$/.test(op.name || "") && op.type === "audio/ogg"
     && String.fromCharCode.apply(null, Array.from(ob.slice(0, 4))) === "OggS" && String.fromCharCode.apply(null, Array.from(ob.slice(28, 36))) === "OpusHead"
     && O.w.__encCfg.sampleRate === 16000 && O.w.__encCfg.bitrate === 32000 && O.w.__encCfg.opus.signal === "voice", [op.name, op.type, op.size, O.A("data-err")]);
  ok("opus: the .ogg is much smaller than the WAV (2.048 s: " + op.size + " B vs 65580 B) and the sent pill shows its real size", op.size > 0 && op.size < 65580 / 4 && O.q(".pill .size").textContent === O.w.__hbmVoiceSize(op.size),
     [op.size, O.q(".pill .size") && O.q(".pill .size").textContent]);
  const vr = O.msgs.filter(m => m.type === "voice_result").pop();
  ok("opus: bridge told bytes + wav_bytes", vr && vr.result.ok && vr.result.bytes === op.size && vr.result.wav_bytes === 65580, vr && vr.result);
  const F = page({ before: fakeEnc, refuse: /\.ogg$/ }); await sleep(60);
  await F.hold(); F.mic.feed(12); await sleep(120); await F.release();
  F.q(".pill .send").click(); await F.until(() => F.A("data-state") === "sent" || !!F.A("data-err"), 25000);
  ok("opus refused by Hark (presign HTTP 415) -> falls back to ONE .wav, sent once", F.hark.posts.length === 1 && /\.wav$/.test((F.hark.posts[0] || {}).name || "") && F.A("data-state") === "sent",
     [F.hark.posts.map(x => x.name), F.A("data-err")]);
  // upload still running: Send is pressed only after Hark finished the upload (finalize), never before
  const W2 = page({ upMs: 2500 }); await sleep(60);
  await W2.hold(); W2.mic.feed(12); await sleep(120); await W2.release();
  W2.q(".pill .send").click(); await sleep(1200);
  const subUp = W2.A("data-sending");
  await W2.until(() => W2.A("data-state") !== "sending", 10000);
  ok("upload: waits for Hark's upload (presign -> PUT -> finalize) before pressing Send: 0 ignored presses, ONE note, 'Uploading…' shown", W2.hark.ignored === 0 && W2.hark.posts.length === 1
     && W2.A("data-state") === "sent" && /^Uploading .*MB/.test(subUp || ""), [W2.hark.ignored, W2.hark.posts.length, subUp, W2.A("data-err")]);
  const W3 = page({ putFail: 403 }); await sleep(60);
  await W3.hold(); W3.mic.feed(12); await sleep(120); await W3.release();
  W3.q(".pill .send").click(); await W3.until(() => W3.A("data-state") !== "sending", 6000);
  ok("upload: file PUT HTTP 403 -> 'Upload failed: … HTTP 403', draft kept, chip removed, Send never pressed", W3.A("data-state") === "paused" && /Upload failed.*403/.test(W3.A("data-err"))
     && W3.hark.posts.length === 0 && !W3.d.querySelector("[data-testid=carousel]") && W3.hark.ignored === 0, W3.A("data-err"));
  // Hark ignores Send: pressed once more after the re-click delay, then a specific error, draft kept, nothing posted
  const G = page({ ignoreSend: true, before: w => { w.__hbmVoiceTimeouts = { confirm: 3000, reclick: 1000 }; } }); await sleep(60);
  await G.hold(); G.mic.feed(12); await sleep(120); await G.release();
  G.q(".pill .send").click(); await G.until(() => G.A("data-state") !== "sending", 8000);
  ok("send ignored: Send pressed 2x max, then 'Hark did not post … (size, Send pressed 2x …)', draft kept, chip removed", G.A("data-state") === "paused" && /did not post.*MB.*pressed 2x/.test(G.A("data-err"))
     && G.hark.ignored === 2 && G.hark.posts.length === 0 && !G.d.querySelector("[data-testid=carousel]"), [G.A("data-err"), G.hark.ignored]);
  // agent running: Stop button instead of Send -> clear busy error, nothing attached
  const Bz = page({ before: (w, d) => { const b = d.createElement("button"); b.setAttribute("aria-label", "Stop"); b.type = "button"; d.getElementById("pill").appendChild(b); } }); await sleep(60);
  await Bz.hold(); Bz.mic.feed(12); await sleep(120); await Bz.release();
  Bz.q(".pill .send").click(); await Bz.until(() => Bz.A("data-state") !== "sending", 3000);
  ok("busy: agent running (Stop button) -> 'Hark is busy … wait for it to finish, then press Send', draft kept, nothing attached", Bz.A("data-state") === "paused" && /Hark is busy.*wait for it to finish, then press Send/i.test(Bz.A("data-err"))
     && !Bz.file.files && Bz.hark.posts.length === 0, Bz.A("data-err"));
  // retry after a send that DID go out (posted, only the confirmation was missed): no second note
  const Rt = page(); await sleep(60);
  await Rt.hold(); Rt.mic.feed(12); await sleep(120); await Rt.release();
  const did = Rt.A("data-url") && Rt.d.querySelector("[data-testid=message-list]");
  const nm = "voice-note-" + JSON.parse(JSON.stringify(Rt.w.__hbmVoice().draft)).id + "-1.ogg";
  const row = Rt.d.createElement("div"); row.innerHTML = `<div data-entry-kind="message" data-message-id="mx"><button type="button" data-attachment-file aria-label="Open preview for ${nm}">x</button></div>`;
  did.appendChild(row);
  Rt.q(".pill .send").click(); await Rt.until(() => Rt.A("data-state") !== "sending", 3000);
  ok("retry: the note is already in the chat (any format, same draft + parts) -> treated as sent, NOTHING attached again", Rt.A("data-state") === "sent" && Rt.A("data-sent-msg") === "mx" && !Rt.file.files && Rt.hark.posts.length === 0,
     [Rt.A("data-state"), Rt.A("data-sent-msg")]);
  // an OLDER bridge's voice UI (<= 1.0.26, id hbm-voice-note, its own shadow DOM + handlers) already in the page
  const legacy = (w, d) => { const h = d.createElement("div"); h.id = "hbm-voice-note"; h.style.display = "block";
    const r = h.attachShadow({ mode: "open" }); r.innerHTML = "<div class='pill'>Paused</div><button class='mic'>old</button>"; d.documentElement.appendChild(h);
    const b = d.createElement("div"); b.id = "hbm-running-bot"; b.attachShadow({ mode: "open" }).innerHTML = "<svg></svg>"; d.documentElement.appendChild(b); };
  const Lg = page({ before: legacy }); await sleep(80);
  const old1 = Lg.d.getElementById("hbm-voice-note-retired");
  ok("upgrade: the old script's UI is retired (renamed, emptied, inert) and NOT reused; the new UI has the lock target + Pause button", !Lg.d.getElementById("hbm-voice-note") && !!old1 && old1.shadowRoot.childElementCount === 0
     && old1.style.getPropertyValue("pointer-events") === "none" && !!Lg.d.getElementById("hbm-running-bot-retired") && !!Lg.q(".lock") && !!Lg.q(".pausebtn") && Lg.host().getAttribute("data-ver") === "1.0.28",
     [!!old1, old1 && old1.shadowRoot.childElementCount, !!Lg.q(".lock")]);
  await Lg.hold(); Lg.mic.feed(12); await sleep(120); await Lg.release();
  Lg.q(".pill .restart").click(); await sleep(50);
  ok("upgrade: after that, hold -> Paused -> Restart -> plain idle lime mic (no pill, timer 00:00)", Lg.A("data-state") === "idle" && Lg.q(".pill").hidden && Lg.A("data-timer") === "00:00" && !Lg.q(".mic").hidden
     && Lg.q(".mic").title === "Hold to record" && Lg.d.querySelectorAll("[id^=hbm-vnote]").length === 1, [Lg.A("data-state"), Lg.A("data-timer")]);
  // a newer copy injected into the same tab: the older (1.0.27+) one stops and removes its own UI
  const inst1 = Lg.host().getAttribute("data-inst");
  Lg.w.eval(src);                                    // same version, still alive: no second copy
  ok("guard: the same live version injected again does nothing", Lg.host().getAttribute("data-inst") === inst1 && Lg.d.querySelectorAll("#hbm-vnote").length === 1);
  Lg.w.chrome.runtime.getManifest = () => ({ version: "1.0.29" });
  Lg.w.eval(src); await sleep(80); Lg.setEnabled(true); await sleep(600);
  const hs = Array.from(Lg.d.querySelectorAll("[id^=hbm-vnote]"));
  ok("takeover: a newer copy -> the older copy stops and removes its UI; exactly one voice UI (the new one)", hs.length === 1 && hs[0].getAttribute("data-ver") === "1.0.29" && hs[0].getAttribute("data-inst") !== inst1,
     hs.map(h => [h.id, h.getAttribute("data-ver")]));
  // orphaned (extension reloaded, nothing injected): the copy stops itself and takes its UI away
  const Or = page(); await sleep(80);
  ok("orphan: UI shown while the extension is alive", !!Or.host() && Or.host().style.display === "block");
  delete Or.w.chrome.runtime.id; await sleep(1800);
  ok("orphan: extension context gone -> this copy stops and removes its voice UI", !Or.d.querySelector("[id^=hbm-vnote]"));
  // ================= v1.0.25: Send with the user's attachment(s) / text already in the box = ADD only =================
  {
    let a = R(R(R(R(null, {}), { t: "press", id: "z1", tag: "umb001", url: "https://hark.com/chat" }), { t: "started" }), { t: "release", seg: 2 });
    const as = R(a, { t: "send" });
    const at = R(as, { t: "attach_ok", key: "z1.1", name: "voice-note-z1-1.ogg", bytes: 7000 });
    ok("sm 25: attach_ok -> 'attached', draft KEPT, key not yet remembered", at.st === "attached" && at.draft.id === "z1" && at.attached.name === "voice-note-z1-1.ogg" && !at.sentIds.includes("z1.1") && !at.sending, at);
    ok("sm 25: Send / hold / Restart while attached do nothing", R(at, { t: "send" }) === at && R(at, { t: "press", id: "x" }) === at && R(at, { t: "restart" }) === at);
    ok("sm 25: a stale attach_ok (other key) is ignored", R(as, { t: "attach_ok", key: "zz.1", name: "x" }) === as);
    const pd = R(at, { t: "posted", name: "voice-note-z1-1.ogg", msgId: "m9" });
    ok("sm 25: posted (seen in the chat) -> sent, msg id, key remembered, draft cleared", pd.st === "sent" && pd.sent.msgId === "m9" && pd.sent.together && pd.sentIds.includes("z1.1") && !pd.draft && !pd.attached, pd);
    ok("sm 25: posted for another file name is ignored", R(at, { t: "posted", name: "other.ogg" }) === at);
    const dt = R(at, { t: "detach", err: "taken out" });
    ok("sm 25: detach -> Paused, same draft, can Send again", dt.st === "paused" && dt.draft.id === "z1" && dt.err === "taken out" && R(dt, { t: "send" }).st === "sending");
    ok("sm 25: another chat hides an attached draft (stash -> idle)", R(at, { t: "stash" }).st === "idle" && !R(at, { t: "stash" }).attached);
    const se = R(a, { t: "attach_seen", name: "voice-note-z1-1.wav" });
    ok("sm 25: our file seen in the box while Paused -> attached (no second attach)", se.st === "attached" && se.attached.key === "z1.1");
  }
  const imgFile = (w, name) => new w.File([new Uint8Array(500)], name || "photo.png", { type: "image/png" });
  const userAttach = async (P, name) => { const dt = new P.w.DataTransfer(); dt.items.add(imgFile(P.w, name)); P.file.files = dt.files; P.file.dispatchEvent(new P.w.Event("change", { bubbles: true })); await sleep(200); };
  const boxNames = P => P.hark.box.map(f => f.name);
  // (a) an image already in the box, then voice Send
  const ST25 = {}, K25 = "hbmvn:umb001|https://hark.com/chat";
  const A5 = page({ before: fakeEnc, store: ST25 }); await sleep(60);
  await userAttach(A5, "photo.png");
  await A5.hold(); A5.mic.feed(24); await sleep(120); await A5.release();
  await A5.until(() => ST25[K25] && ST25[K25].nseg === 1);
  const clicks0 = A5.w.__hbmVoiceClicks || 0;
  A5.q(".pill .send").click(); A5.q(".pill .send") && A5.q(".pill .send").click();        // double press
  await A5.until(() => A5.A("data-state") === "attached" || !!A5.A("data-err"), 8000);
  const nm5 = A5.A("data-attached");
  ok("25a: image in the box + Send -> voice note ADDED next to it (both chips), NOT posted, Hark's Send never pressed", A5.A("data-state") === "attached" && boxNames(A5).length === 2
     && boxNames(A5)[0] === "photo.png" && /^voice-note-.+-1\.ogg$/.test(boxNames(A5)[1]) && nm5 === boxNames(A5)[1] && A5.hark.posts.length === 0 && (A5.w.__hbmVoiceClicks || 0) === clicks0
     && !A5.hark.dictation && A5.hark.ignored === 0, [A5.A("data-state"), boxNames(A5), A5.A("data-err"), A5.hark.posts.length]);
  ok("25a: double press attached the voice note ONCE (2 file changes total: image + 1 voice)", A5.hark.attaches === 2, A5.hark.attaches);
  ok("25a: tile shows '📎 Attached' + 'Press Send in Hark to post it', ✕ to take it out, real size, no Send / Restart", /Attached/.test(A5.q(".tagok").textContent) && A5.q(".pill .sub").textContent === "Press Send in Hark to post it"
     && !!A5.q(".pill .detach") && !A5.q(".pill .send") && !A5.q(".pill .restart") && !/≈/.test(A5.q(".pill .size").textContent) && !A5.A("data-err"), [A5.q(".pill").textContent]);
  ok("25a: the draft stays saved while only attached (not posted yet)", !!ST25[K25] && ST25[K25].nseg === 1);
  const vr5 = A5.msgs.filter(m => m.type === "voice_result").pop();
  ok("25a: bridge told: ok + attached (1 other attachment), not posted", vr5 && vr5.result.ok && vr5.result.attached && vr5.result.others === 1 && !vr5.result.msgId, vr5 && vr5.result);
  A5.w.__hbmVoiceSendCall = true; A5.q(".mic").dispatchEvent(new A5.w.Event("pointerdown", { bubbles: true })); await sleep(100);
  ok("25a: holding the mic while attached does nothing (no new recording)", A5.A("data-state") === "attached" && A5.mic.opened === 1, [A5.A("data-state"), A5.mic.opened]);
  A5.d.getElementById("sendb").click();                                         // the user's own Hark Send
  await A5.until(() => A5.A("data-state") === "sent", 4000);
  ok("25a: the user's Hark Send posts ONE message with BOTH files -> tile 'Sent' (msg id), saved draft deleted", A5.hark.posts.length === 1 && A5.hark.posts[0].names.length === 2
     && A5.hark.posts[0].names[0] === "photo.png" && A5.hark.posts[0].names[1] === nm5 && A5.A("data-state") === "sent" && A5.A("data-sent-msg") === "m1" && A5.A("data-together") === "1",
     [A5.hark.posts, A5.A("data-state")]);
  await A5.until(() => !ST25[K25], 2000);
  ok("25a: saved draft gone after the post; bridge told 'posted'", !ST25[K25] && A5.msgs.some(m => m.type === "voice_result" && m.result.posted && m.result.msgId === "m1"));
  await sleep(600);
  ok("25a: nothing more posted later", A5.hark.posts.length === 1);
  // (b) typed text, no attachment
  const B5 = page({ before: fakeEnc, textEnablesSend: true }); await sleep(60);
  B5.d.querySelector("textarea").value = "hello with a note"; B5.hark.drawBox();
  await B5.hold(); B5.mic.feed(12); await sleep(120); await B5.release();
  B5.q(".pill .send").click(); await B5.until(() => B5.A("data-state") === "attached" || !!B5.A("data-err"), 8000);
  ok("25b: text typed (no attachment) + Send -> note attached, text kept, NOT sent", B5.A("data-state") === "attached" && boxNames(B5).length === 1 && /\.ogg$/.test(boxNames(B5)[0])
     && B5.d.querySelector("textarea").value === "hello with a note" && B5.hark.posts.length === 0, [B5.A("data-state"), B5.A("data-err"), B5.hark.posts.length]);
  B5.d.getElementById("sendb").click(); await B5.until(() => B5.A("data-state") === "sent", 4000);
  ok("25b: the user's Send -> one message with the text + the note; tile Sent", B5.hark.posts.length === 1 && B5.hark.posts[0].text === "hello with a note" && B5.hark.posts[0].names.length === 1 && B5.A("data-state") === "sent");
  // (c) empty box: unchanged auto-send (also covered above), once
  const C5 = page({ before: fakeEnc }); await sleep(60);
  await C5.hold(); C5.mic.feed(12); await sleep(120); await C5.release();
  C5.q(".pill .send").click(); C5.q(".pill .send") && C5.q(".pill .send").click();
  await C5.until(() => C5.A("data-state") === "sent", 8000); await sleep(500);
  ok("25c: empty box -> auto-sent ONCE, confirmed by message id", C5.hark.posts.length === 1 && C5.A("data-sent-msg") === "m1" && C5.hark.attaches === 1, [C5.hark.posts.length, C5.hark.attaches]);
  // ✕ takes it out -> Paused, then Send attaches again (once)
  const X5 = page({ before: fakeEnc }); await sleep(60);
  await userAttach(X5, "doc.pdf");
  await X5.hold(); X5.mic.feed(12); await sleep(120); await X5.release();
  X5.q(".pill .send").click(); await X5.until(() => X5.A("data-state") === "attached", 8000);
  X5.q(".pill .detach").click(); await sleep(100);
  ok("25 ✕: take it out -> Paused (draft kept), only the user's file stays in the box", X5.A("data-state") === "paused" && boxNames(X5).join() === "doc.pdf" && X5.A("data-dur") === "1.024" && !X5.A("data-err"), [X5.A("data-state"), boxNames(X5)]);
  X5.q(".pill .send").click(); await X5.until(() => X5.A("data-state") === "attached", 8000);
  ok("25 ✕: Send again -> attached again, exactly one voice chip", X5.A("data-state") === "attached" && boxNames(X5).length === 2 && X5.hark.posts.length === 0);
  // the user removes our chip with Hark's own x -> after 10 s Paused + specific message, draft kept
  X5.d.querySelector(`[aria-label="Remove ${X5.A("data-attached")}"]`).click();
  await X5.until(() => X5.A("data-state") === "paused", 13000);
  ok("25 removed in Hark: -> Paused with 'taken out of Hark's message box (not posted)', draft kept", X5.A("data-state") === "paused" && /taken out of Hark's message box \(not posted\)/.test(X5.A("data-err")) && X5.A("data-samples") === "16384", X5.A("data-err"));
  // reload with our file still in the box (Hark kept it): restored -> Attached, Send never attaches twice
  const ST2 = {};
  const Y1 = page({ before: fakeEnc, store: ST2 }); await sleep(60);
  await userAttach(Y1, "photo.png");
  await Y1.hold(); Y1.mic.feed(12); await sleep(120); await Y1.release(); await Y1.until(() => ST2[K25]);
  Y1.q(".pill .send").click(); await Y1.until(() => Y1.A("data-state") === "attached", 8000);
  const keep = Y1.hark.box.slice();
  const Y2 = page({ before: (w, d) => { fakeEnc(w); }, store: ST2 }); await sleep(30);
  keep.forEach(f => Y2.hark.box.push(f)); Y2.hark.drawBox();
  await Y2.until(() => Y2.A("data-state") === "attached", 4000);
  ok("25 twice: our file already in the box after a reload -> 'Attached' found by NAME, nothing attached again", Y2.A("data-state") === "attached" && Y2.A("data-attached") === keep[1].name && (Y2.hark.attaches || 0) === 0 && Y2.hark.box.length === 2,
     [Y2.A("data-state"), Y2.hark.attaches]);
  // Send pressed in the race window (paused, own file in the box): vnDeliver finds it by name -> no second chip
  const Z1 = page({ before: fakeEnc }); await sleep(60);
  await userAttach(Z1, "photo.png");
  await Z1.hold(); Z1.mic.feed(12); await sleep(120); await Z1.release();
  const dz = Z1.w.__hbmVoice().draft;
  Z1.hark.box.push(new Z1.w.File([new Uint8Array(10)], "voice-note-" + dz.id + "-1.ogg", { type: "audio/ogg" })); Z1.hark.drawBox();
  Z1.q(".pill .send").click(); await Z1.until(() => Z1.A("data-state") === "attached", 4000);
  ok("25 twice: Send with our own file of this draft already in the box -> attached by name, no second file", Z1.A("data-state") === "attached" && Z1.hark.box.length === 2 && (Z1.hark.attaches || 0) === 1, [Z1.hark.box.map(f => f.name), Z1.hark.attaches]);
  // a box Hark REPLACES (drops the user's file): specific warning on the tile
  const Q5 = page({ before: fakeEnc, replaceBox: true }); await sleep(60);
  await userAttach(Q5, "photo.png");
  await Q5.hold(); Q5.mic.feed(12); await sleep(120); await Q5.release();
  Q5.q(".pill .send").click(); await Q5.until(() => Q5.A("data-state") === "attached" || !!Q5.A("data-err"), 8000);
  ok("25 warn: Hark dropped the user's file when ours was added -> specific warning (not sent)", Q5.A("data-state") === "attached" && /dropped photo\.png/.test(Q5.A("data-err")) && Q5.hark.posts.length === 0, Q5.A("data-err"));
  // the agent is busy but the user is composing: attaching is fine (Send is the user's), no busy error
  const H5 = page({ before: (w, d) => { fakeEnc(w); const b = d.createElement("button"); b.setAttribute("aria-label", "Stop"); b.type = "button"; d.getElementById("pill").appendChild(b); } }); await sleep(60);
  await userAttach(H5, "photo.png");
  await H5.hold(); H5.mic.feed(12); await sleep(120); await H5.release();
  H5.q(".pill .send").click(); await H5.until(() => H5.A("data-state") === "attached" || !!H5.A("data-err"), 8000);
  ok("25 busy: agent running + user's attachment -> still only attached (no busy error, nothing sent)", H5.A("data-state") === "attached" && !H5.A("data-err") && H5.hark.posts.length === 0, H5.A("data-err"));
  // errors stay on that tile and are specific
  const E5 = page({ before: fakeEnc, putFail: 403 }); await sleep(60);
  await userAttach(E5, "photo.png");
  E5.hark.uploaded = true;
  await E5.hold(); E5.mic.feed(12); await sleep(120); await E5.release();
  E5.q(".pill .send").click(); await E5.until(() => E5.A("data-state") !== "sending", 8000);
  ok("25 error: upload HTTP 403 while attaching -> specific error on this tile, draft kept, the user's image untouched, nothing posted", E5.A("data-state") === "paused" && /Upload failed.*403/.test(E5.A("data-err"))
     && boxNames(E5).join() === "photo.png" && E5.hark.posts.length === 0, [E5.A("data-err"), boxNames(E5)]);
  ok("25 error: other pages unaffected", !A5.A("data-err") && !B5.A("data-err"));
  // the mic + pill move above Hark's attachment chips so they stay visible
  const M5 = page({ before: (w, d) => { const g = w.HTMLElement.prototype.getBoundingClientRect; w.HTMLElement.prototype.getBoundingClientRect = function () {
    if (this.getAttribute && this.getAttribute("data-testid") === "carousel") return { left: 100, top: 720, width: 300, height: 70, right: 400, bottom: 790, x: 100, y: 720 }; return g.call(this); }; } });
  await sleep(60);
  const b0m = M5.host().style.bottom;
  await userAttach(M5, "photo.png"); await sleep(600);
  ok("25 place: with chips above the box the mic sits above the chips (bottom 114px -> 194px)", b0m === "114px" && M5.host().style.bottom === "194px", [b0m, M5.host().style.bottom]);
  // ================= v1.0.26 Phone Link: a note recorded on the phone, delivered by this page =================
  const fakeOAC = (w, opts) => {
    opts = opts || {};
    w.OfflineAudioContext = class { constructor(ch, len, rate) { this.sampleRate = rate; w.__oacRate = rate; }
      decodeAudioData(buf) {
        w.__decoded = (w.__decoded || 0) + 1; w.__decBytes = buf.byteLength;
        if (opts.fail) return Promise.reject(new Error("EncodingError: Unable to decode audio data"));
        const rate = opts.rate || this.sampleRate, n = Math.round((opts.sec || 2.5) * rate);
        const mk = k => { const f = new Float32Array(n); for (let i = 0; i < n; i++) f[i] = 0.25 * Math.sin((i + k) / 7); return f; };
        const ch = [mk(0), mk(3)];
        return Promise.resolve({ numberOfChannels: 2, sampleRate: rate, length: n, duration: n / rate, getChannelData: c => ch[c] });
      } };
  };
  const phoneMsg = (o) => Object.assign({ type: "hbm_phone_voice", vid: "abcdef0123456789", mime: "audio/webm", url: "https://hark.com/chat", tag: "umb001", title: "Chat",
    b64: Buffer.from([0x1a, 0x45, 0xdf, 0xa3, 1, 2, 3, 4, 5, 6, 7, 8]).toString("base64") }, o || {});
  const phRes = P => P.msgs.filter(m => m.type === "voice_result" && m.result && m.result.phone_vid);
  const PH = page({ before: w => { fakeEnc(w); fakeOAC(w); }, enabled: false }); await sleep(80);
  const ack = await PH.rt(phoneMsg());
  ok("phone: the page takes the note at once ({accepted})", ack && ack.accepted === true, ack);
  await PH.until(() => phRes(PH).length > 0, 8000);
  const p1 = PH.hark.posts[0] || {}, r1 = (phRes(PH)[0] || {}).result || {};
  const pb = p1.file ? new Uint8Array(await new Promise(r => { const fr = new PH.w.FileReader(); fr.onload = () => r(fr.result); fr.readAsArrayBuffer(p1.file); })) : new Uint8Array(0);
  ok("phone: empty box -> decoded at 16 kHz, ONE Opus .ogg 'voice-note-phabcdef0123456789-1.ogg' posted (auto-send), even with the tile mic OFF",
     PH.w.__oacRate === 16000 && PH.w.__decBytes === 12 && PH.hark.posts.length === 1 && p1.name === "voice-note-phabcdef0123456789-1.ogg" && p1.type === "audio/ogg"
     && String.fromCharCode.apply(null, Array.from(pb.slice(0, 4))) === "OggS", [p1.name, p1.type, PH.hark.posts.length, PH.w.__oacRate]);
  ok("phone: voice_result {ok, phone_vid, msgId, dur 2.5 s, tag, url} reported for the Manager", r1.ok && r1.phone_vid === "abcdef0123456789" && r1.msgId === "m1" && Math.abs(r1.dur - 2.5) < 0.01
     && r1.tag === "umb001" && r1.url === "https://hark.com/chat" && !r1.attached, r1);
  await PH.rt(phoneMsg()); await sleep(600);
  await PH.until(() => phRes(PH).length > 1, 4000);
  const r2 = (phRes(PH)[1] || {}).result || {};
  ok("phone: the same note handed over again (retry) -> found in the chat, NOT posted twice", PH.hark.posts.length === 1 && r2.ok && r2.already, [PH.hark.posts.length, r2]);
  ok("phone: the tile's own voice UI untouched (idle, nothing saved)", (PH.A("data-state") || "idle") === "idle" && !Object.keys(PH.store).some(k => k.startsWith("hbmvn:")), [PH.A("data-state"), Object.keys(PH.store)]);
  // typed text in Hark's box -> attach only, then the user's own Send posts it
  const PT = page({ before: w => { fakeEnc(w); fakeOAC(w); }, textEnablesSend: true }); await sleep(80);
  PT.d.querySelector("textarea").value = "my own text"; PT.hark.drawBox();
  await PT.rt(phoneMsg({ vid: "0123456789abcdef" }));
  await PT.until(() => phRes(PT).length > 0, 8000);
  const ra = (phRes(PT)[0] || {}).result || {};
  ok("phone: box has typed text -> note ATTACHED next to it, nothing posted, result attached", ra.ok && ra.attached && PT.hark.posts.length === 0 && PT.hark.box.length === 1
     && PT.hark.box[0].name === "voice-note-ph0123456789abcdef-1.ogg" && PT.d.querySelector("textarea").value === "my own text", [ra, PT.hark.box.map(f => f.name)]);
  PT.d.getElementById("sendb").click();
  await PT.until(() => phRes(PT).length > 1, 6000);
  const rp = (phRes(PT)[1] || {}).result || {};
  ok("phone: the user's own Send posts it -> result posted (msg id) for the phone", PT.hark.posts.length === 1 && rp.ok && rp.posted && rp.msgId === "m1" && rp.phone_vid === "0123456789abcdef", rp);
  // errors: another chat, another profile, a recording that cannot be decoded, an empty one
  const PE = page({ before: w => { fakeEnc(w); fakeOAC(w); } }); await sleep(80);
  await PE.rt(phoneMsg({ vid: "1111111111111111", url: "https://hark.com/project/p1/c" }));
  await PE.until(() => phRes(PE).length > 0, 4000);
  ok("phone error: recorded for another chat -> 'Chat changed', nothing posted", /^Chat changed/.test(((phRes(PE)[0] || {}).result || {}).err || "") && PE.hark.posts.length === 0, phRes(PE)[0]);
  await PE.rt(phoneMsg({ vid: "2222222222222222", tag: "uma001" }));
  await PE.until(() => phRes(PE).length > 1, 4000);
  ok("phone error: another profile's note -> 'Profile changed', nothing posted", /^Profile changed/.test(((phRes(PE)[1] || {}).result || {}).err || "") && PE.hark.posts.length === 0, phRes(PE)[1]);
  const PD = page({ before: w => { fakeEnc(w); fakeOAC(w, { fail: true }); } }); await sleep(80);
  await PD.rt(phoneMsg({ vid: "3333333333333333" }));
  await PD.until(() => phRes(PD).length > 0, 4000);
  ok("phone error: undecodable recording -> 'Could not read the phone recording (audio/webm)'", /^Could not read the phone recording \(audio\/webm\)/.test(((phRes(PD)[0] || {}).result || {}).err || "") && PD.hark.posts.length === 0, phRes(PD)[0]);
  const PZ = page({ before: w => { fakeEnc(w); fakeOAC(w, { sec: 0.1 }); } }); await sleep(80);
  await PZ.rt(phoneMsg({ vid: "4444444444444444" }));
  await PZ.until(() => phRes(PZ).length > 0, 4000);
  ok("phone error: 0.1 s recording -> 'empty', nothing posted", /empty/.test(((phRes(PZ)[0] || {}).result || {}).err || "") && PZ.hark.posts.length === 0, phRes(PZ)[0]);
  const PV = page({ before: w => { fakeEnc(w); fakeOAC(w); } }); await sleep(80);
  await PV.rt(phoneMsg({ vid: "not-a-vid" })); await sleep(400);
  ok("phone: a malformed note id is ignored (nothing decoded / posted)", !PV.w.__decoded && PV.hark.posts.length === 0);
  const pc = PV.w.__hbmPhonePcm([new PV.w.Float32Array(48000).fill(0.5), new PV.w.Float32Array(48000).fill(-0.5)], 48000);
  const pc2 = PV.w.__hbmPhonePcm([new PV.w.Float32Array(16000).fill(0.5)], 16000);
  ok("phone pcm: 2 channels mixed to mono, 48 kHz -> 16 kHz (16000 samples), 16 kHz mono kept 1:1", pc.length === 16000 && pc[100] === 0 && pc2.length === 16000 && Math.abs(pc2[5] - 0.5 * 0x7fff) <= 1, [pc.length, pc[100], pc2.length, pc2[5]]);
  const pass = out.filter(x => x.startsWith("PASS")).length, fail = out.length - pass;
  console.log(out.join("\n"));
  console.log(`\n${pass}/${out.length} PASS, ${fail} FAIL`);
  process.exit(fail ? 1 : 0);
})().catch(e => { console.log(out.join("\n")); console.log("CRASH", e && e.stack); process.exit(2); });
