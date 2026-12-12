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
  const sendb = d.getElementById("sendb");
  file.addEventListener("change", () => {
    if (opts.noChip) return;
    const f = files[0];
    d.getElementById("carousel-slot").innerHTML = `<div data-testid="carousel"><div role="button" aria-label="Open preview for ${f.name}">${f.name}</div><button type="button" aria-label="Remove ${f.name}">x</button></div>`;
    d.querySelector(`[aria-label="Remove ${f.name}"]`).addEventListener("click", () => { d.getElementById("carousel-slot").innerHTML = ""; sendb.setAttribute("aria-label", "Start dictation"); });
    sendb.setAttribute("aria-label", "Send message");
    hark.lastFile = f;
  });
  sendb.addEventListener("click", () => {
    if (sendb.getAttribute("aria-label") !== "Send message") { hark.dictation = (hark.dictation || 0) + 1; return; }
    const f = hark.lastFile, id = "m" + (hark.posts.length + 1);
    hark.posts.push({ id, name: f.name, size: f.size, type: f.type, file: f });
    d.getElementById("carousel-slot").innerHTML = "";
    sendb.setAttribute("aria-label", "Start dictation");
    setTimeout(() => {
      const row = d.createElement("div"); row.setAttribute("data-row-slot", "");
      row.innerHTML = `<div data-entry-kind="message" data-message-id="${id}"><div data-testid="message-bubble"><button type="button" data-attachment-file aria-label="Open preview for ${f.name}">${f.name}</button></div></div>`;
      d.querySelector("[data-testid=message-list]").appendChild(row);
    }, 300);
  });
  const listeners = [], msgs = [];
  const store = opts.store || {};
  store.hbm_bot = opts.enabled !== false;
  const pick = k => { const o = {}; (k == null ? Object.keys(store) : [].concat(k)).forEach(x => { if (store[x] !== undefined) o[x] = JSON.parse(JSON.stringify(store[x])); }); return o; };
  w.chrome = { runtime: { getManifest: () => ({ version: "1.0.26" }), lastError: null,
                          sendMessage: (m, cb) => { msgs.push(m); if (m.type === "hbm_who" && cb) setTimeout(() => cb({ tag: opts.tag || "umb001" }), 5); },
                          onMessage: { addListener() {} } },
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
  w.eval(src);
  const setEnabled = v => listeners.forEach(f => f({ hbm_bot: { newValue: v } }, "local"));
  const host = () => d.getElementById("hbm-voice-note");
  const sr = () => host() && host().shadowRoot;
  const q = s => sr() && sr().querySelector(s);
  const ev = (type, x, y) => { const e = new w.Event(type, { bubbles: true, cancelable: true, composed: true }); e.button = 0; e.pointerId = 1; e.clientX = x || 0; e.clientY = y || 0; return e; };
  const move = async (x, y) => { q(".mic").dispatchEvent(ev("pointermove", x, y)); await sleep(20); };
  const hold = async () => { q(".mic").dispatchEvent(ev("pointerdown")); await sleep(30); };
  const release = async () => { q(".mic").dispatchEvent(ev("pointerup")); await sleep(30); };
  const A = k => host() && host().getAttribute(k);
  const until = async (f, ms) => { for (let i = 0; i < (ms || 3000) / 50 && !f(); i++) await sleep(50); return f(); };
  return { w, d, mic, hark, msgs, setEnabled, host, q, hold, release, A, file, move, audio, store, until };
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
  S2.d.querySelector("textarea").value = "typed";
  S2.q(".pill .send").click(); await S2.until(() => S2.A("data-state") === "paused" && !!S2.A("data-err"), 3000);
  ok("save: failed send -> error, draft kept + still saved", /message box has text/.test(S2.A("data-err")) && !!ST[KEY] && ST[KEY].samples === 49152 && S2.hark.posts.length === 0, S2.A("data-err"));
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
  const pass = out.filter(x => x.startsWith("PASS")).length, fail = out.length - pass;
  console.log(out.join("\n"));
  console.log(`\n${pass}/${out.length} PASS, ${fail} FAIL`);
  process.exit(fail ? 1 : 0);
})().catch(e => { console.log(out.join("\n")); console.log("CRASH", e && e.stack); process.exit(2); });
