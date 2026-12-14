// node tests/content_phone_msg.test.js  (needs jsdom; NODE_PATH may point at it) -- v1.0.34 Phone Link message in
// content.js: text + attachments (+ the phone's voice note) from the phone composer posted as ONE Hark message through
// the chat's own attach input, every upload finished before Send, never twice; an upload that fails -> every file of
// it taken out again, nothing sent, the failed file named. Uses the mock Hark page of content_voice.test.js.
const { JSDOM, VirtualConsole } = require("jsdom");
const fs = require("fs");
const path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "extension", "content.js"), "utf8");
const vsrc = fs.readFileSync(path.join(__dirname, "content_voice.test.js"), "utf8");
const sleep = ms => new Promise(r => setTimeout(r, ms));
// the mock Hark page (attach input -> chip, presign/PUT/finalize seen by the PerformanceObserver, Send posts one
// message with every chip + the typed text) is shared with content_voice.test.js
const page = new Function("JSDOM", "VirtualConsole", "src", "sleep", "require",
  vsrc.slice(vsrc.indexOf("function page(opts)"), vsrc.indexOf("\n(async () => {")) + "\nreturn page;")(JSDOM, VirtualConsole, src, sleep, require);
const out = [];
const ok = (n, c, e) => { out.push(`${c ? "PASS" : "FAIL"} ${n} :: ${JSON.stringify(e === undefined ? "" : e).slice(0, 300)}`); };

const fakeEnc = (w) => {
  w.AudioData = class { constructor(o) { this.numberOfFrames = o.numberOfFrames; this.sampleRate = o.sampleRate; } close() {} };
  w.AudioEncoder = class { constructor(cb) { this.cb = cb; this.left = 0; } configure() {}
    out() { const b = new Uint8Array(80); this.cb.output({ byteLength: 80, duration: 20000, copyTo: t => t.set(b) }); }
    encode(a) { this.left += a.numberOfFrames; while (this.left >= 320) { this.left -= 320; this.out(); } }
    flush() { if (this.left > 0) { this.left = 0; this.out(); } return Promise.resolve(); } close() {} };
  w.AudioEncoder.isConfigSupported = c => Promise.resolve({ supported: c.codec === "opus" && c.sampleRate === 16000, config: c });
};
const fakeOAC = (w) => {
  w.OfflineAudioContext = class { constructor(ch, len, rate) { this.sampleRate = rate; }
    decodeAudioData() { const n = Math.round(2 * this.sampleRate), f = new Float32Array(n); for (let i = 0; i < n; i++) f[i] = 0.25 * Math.sin(i / 7);
      return Promise.resolve({ numberOfChannels: 1, sampleRate: this.sampleRate, length: n, duration: 2, getChannelData: () => f }); } };
};
const b64 = s => Buffer.from(s).toString("base64");
const LONG = "Please do this: " + "x".repeat(12000) + " end.";
const msg = o => Object.assign({ type: "hbm_phone_msg", vid: "aaaa1111bbbb2222", url: "https://hark.com/chat", tag: "umb001", title: "Chat", text: LONG,
  files: [{ name: "photo1.png", mime: "image/png", b64: b64("PNGDATA1") }, { name: "photo2.jpg", mime: "image/jpeg", b64: b64("JPGDATA2") },
          { name: "notes.pdf", mime: "application/pdf", b64: b64("%PDF-1.4 x") }],
  voice: { mime: "audio/webm", b64: Buffer.from([0x1a, 0x45, 0xdf, 0xa3, 1, 2, 3, 4]).toString("base64") } }, o || {});
const res = P => P.msgs.filter(m => m.type === "voice_result" && m.result && m.result.phone_vid);

(async () => {
  // ---- 2 images + 1 file + long text + voice -> ONE message with 4 attachments + the text ----
  const P = page({ before: w => { fakeEnc(w); fakeOAC(w); }, enabled: false }); await sleep(80);
  const ack = await P.rt(msg());
  ok("phone message: the page takes it at once ({accepted})", ack && ack.accepted === true, ack);
  await P.until(() => res(P).length > 0, 15000);
  const p = P.hark.posts[0] || {}, r = (res(P)[0] || {}).result || {};
  ok("ONE message posted with the 4 attachments (2 images, 1 file, the voice note as .ogg)", P.hark.posts.length === 1 && p.names && p.names.length === 4
     && p.names.slice(0, 3).join("|") === "photo1.png|photo2.jpg|notes.pdf" && p.names[3] === "voice-note-phaaaa1111bbbb2222-1.ogg", [P.hark.posts.length, p.names]);
  ok("the long text went in as-is (no length cut) in the same message", p.text === LONG, (p.text || "").length);
  ok("Send pressed once, only after every upload had finished (no ignored press)", P.hark.ignored === 0 && P.w.__hbmPhoneMsgClicks === 1 && P.hark.attaches === 4, [P.hark.ignored, P.w.__hbmPhoneMsgClicks, P.hark.attaches]);
  ok("result for the Manager: ok, phone_vid, msgId, 4 files", r.ok && r.phone_vid === "aaaa1111bbbb2222" && r.msgId === "m1" && r.files === 4 && r.msg, r);
  await P.rt(msg()); await sleep(800);
  ok("the same message handed over again -> 'already', NOT posted twice", P.hark.posts.length === 1 && ((res(P)[1] || {}).result || {}).already, [P.hark.posts.length, res(P).map(x => x.result)]);

  // ---- an upload fails -> nothing sent, the other files taken out again, the failed file named ----
  const F = page({ before: w => { fakeEnc(w); fakeOAC(w); }, enabled: false, refuse: /notes\.pdf$/ }); await sleep(80);
  await F.rt(msg({ vid: "cccc3333dddd4444", voice: null }));
  await F.until(() => res(F).length > 0, 15000);
  const rf = (res(F)[0] || {}).result || {};
  ok("upload failure -> nothing sent", F.hark.posts.length === 0 && !rf.ok, [F.hark.posts.length, rf]);
  ok("upload failure -> the error names the file", /notes\.pdf/.test(rf.err || "") && rf.file === "notes.pdf", rf.err);
  ok("upload failure -> the files already attached were taken out of Hark's box, text not left behind",
     F.hark.box.length === 0 && F.d.querySelector("textarea").value === "", [F.hark.box.map(x => x.name), F.d.querySelector("textarea").value.length]);

  // ---- Hark's box already holds the user's own text on the PC -> refused, nothing touched ----
  const B = page({ before: w => { fakeEnc(w); fakeOAC(w); }, enabled: false }); await sleep(80);
  B.d.querySelector("textarea").value = "typed on the PC"; B.hark.drawBox();
  await B.rt(msg({ vid: "eeee5555ffff6666", voice: null }));
  await B.until(() => res(B).length > 0, 8000);
  const rb = (res(B)[0] || {}).result || {};
  ok("box not empty on the PC -> not sent, PC text kept, clear error", !rb.ok && B.hark.posts.length === 0 && B.hark.attaches === undefined
     && B.d.querySelector("textarea").value === "typed on the PC" && /already has text/.test(rb.err || ""), rb);

  // ---- another chat open now -> nothing sent ----
  const C = page({ before: w => { fakeEnc(w); fakeOAC(w); }, enabled: false }); await sleep(80);
  await C.rt(msg({ vid: "abab1212cdcd3434", url: "https://hark.com/chat/other", voice: null }));
  await C.until(() => res(C).length > 0, 8000);
  const rc = (res(C)[0] || {}).result || {};
  ok("chat changed -> nothing sent, says so", !rc.ok && C.hark.posts.length === 0 && /Chat changed/.test(rc.err || ""), rc);

  for (const l of out) console.log(l);
  const f = out.filter(l => l.startsWith("FAIL")).length;
  console.log(`SUMMARY ${out.length - f}/${out.length} PASS`);
  process.exit(f ? 1 : 0);
})().catch(e => { console.log("FAIL harness :: " + (e && e.stack)); process.exit(1); });
