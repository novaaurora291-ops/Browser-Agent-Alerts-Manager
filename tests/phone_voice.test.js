// node tests/phone_voice.test.js  (needs jsdom; NODE_PATH may point at it) -- v1.0.34 phone page (phone_web/index.html)
// tile composer voice: the left icon is "Reset voice" (throws away a recording / paused / locked note or the unsent
// draft, the next hold records a fresh note; never sends, never checks usage), Pause / Resume above the mic in hold
// and locked mode (lifting the finger after Pause neither sends nor discards; Resume records on into the same note;
// Send sends the whole note once, pressed twice), usage only from the Usage buttons, composer hidden with control OFF.
// The real page runs in jsdom with a fake PC (fetch / XHR), a fake microphone and a fake MediaRecorder that records
// the segment letter it is in ("A" before Pause, "B" after Resume) so the sent blob shows which parts it holds.
const { JSDOM, VirtualConsole } = require("jsdom");
const fs = require("fs");
const path = require("path");
const html = fs.readFileSync(path.join(__dirname, "..", "hark_manager", "phone_web", "index.html"), "utf8");
const out = [];
const ok = (n, c, e) => { out.push(`${c ? "PASS" : "FAIL"} ${n} :: ${JSON.stringify(e === undefined ? "" : e).slice(0, 300)}`); };
const sleep = ms => new Promise(r => setTimeout(r, ms));

function makePage(opts) {
  opts = opts || {};
  const pc = { calls: [], uploads: [], vids: 0, control: opts.control !== false, files: [], sends: [], texts: [], begins: 0, failName: opts.failName || "" };
  const vc = new VirtualConsole();
  vc.on("jsdomError", e => { if (!/Not implemented/.test(String(e && e.message))) pc.calls.push("JSERR " + (e && e.message)); });
  const dom = new JSDOM(html, {
    url: "https://phone.test/", runScripts: "dangerously", pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.localStorage.setItem("hbm_sel", "t1");
      w.localStorage.setItem("hbm_tab", "agents");
      w.localStorage.setItem("hbm_cfg", JSON.stringify({ video: "jpeg", fps: 5, q: "medium", thumb: 0 }));
      Object.defineProperty(w, "isSecureContext", { value: true, configurable: true });
      w.scrollTo = () => {};
      w.CSS = w.CSS || {}; w.CSS.escape = s => String(s).replace(/["\\]/g, "\\$&");
      w.TextDecoder = w.TextDecoder || require("util").TextDecoder;
      w.HTMLElement.prototype.setPointerCapture = function () {};
      w.HTMLMediaElement.prototype.play = function () { return Promise.resolve(); };
      w.HTMLMediaElement.prototype.pause = function () {};
      w.URL.createObjectURL = b => "blob:fake/" + Math.random().toString(36).slice(2);
      w.URL.revokeObjectURL = () => {};
      w.navigator.vibrate = () => true;
      // ---- fake PC ----
      const J = (obj, status) => ({ ok: (status || 200) < 400, status: status || 200, headers: { get: k => (k.toLowerCase() === "content-type" ? "application/json" : null) },
        json: async () => obj, text: async () => JSON.stringify(obj), clone() { return this; }, body: null,
        arrayBuffer: async () => new ArrayBuffer(0), blob: async () => new w.Blob([]) });
      w.fetch = async (url, o) => {
        const u = new URL(url, "https://phone.test/"), p = u.pathname;
        let body = {};
        try { body = o && o.body ? JSON.parse(o.body) : {}; } catch (e) {}
        pc.calls.push(p);
        if (p === "/api/tiles") return J({ ok: true, version: "1.0.34-getnote", control: pc.control, mv_open: true,
          tiles: [{ id: "t1", name: "Cent 1", usage: { text: "D 50% · M 60%", bg: "#fff", fg: "#000", level: "ok" }, hidden: "", online: true, checked: 0, bridge: true, mv: true }] });
        if (p === "/api/voice/begin") { if (!pc.control) return J({ ok: false, error: "control_off" }, 403); pc.vids++; return J({ ok: true, vid: "v" + String(pc.vids).padStart(15, "0"), name: "Cent 1", title: "Chat" }); }
        if (p === "/api/usage") return J({ ok: true, msg: "Usage check sent" });
        if (p === "/api/tile/send") { pc.texts.push(body.text); return J({ ok: true, did: "d1" }); }
        if (p === "/api/tile/send/status") return J({ ok: true, state: "sent", msg: "Sent ✓" });
        if (p === "/api/msg/begin") { pc.begins++; return J({ ok: true, mid: "abcdef00000000" + String(pc.begins).padStart(2, "0"), name: "Cent 1", title: "Chat" }); }
        if (p === "/api/msg/send") { pc.sends.push(body); return J({ ok: true, state: "queued", msg: "Sending…" }); }
        if (p === "/api/voice/status") return J({ ok: true, state: "sent", msg: "Sent ✓" });
        return J({ error: "not found" }, 404);
      };
      w.XMLHttpRequest = class {
        constructor() { this.upload = {}; this.h = {}; }
        open(m, u) { this.m = m; this.u = u; }
        setRequestHeader(k, v) { this.h[k] = v; }
        send(blob) {
          pc.calls.push("UPLOAD " + this.u);
          if (this.u.startsWith("/api/msg/file")) {
            const q = new URL(this.u, "https://phone.test/").searchParams, me = this, bad = pc.failName && q.get("name") === pc.failName;
            pc.files.push({ mid: q.get("mid"), name: q.get("name"), voice: q.get("voice") === "1", size: blob.size, type: this.h["Content-Type"] });
            setTimeout(() => { me.status = bad ? 413 : 200; me.responseText = JSON.stringify(bad ? { ok: false, err: "File too big (25 MB max per file)" } : { ok: true });
                               me.upload.onprogress && me.upload.onprogress({ lengthComputable: true, loaded: 1, total: 1 }); me.onload && me.onload(); }, 20);
            return;
          }
          const me = this;
          const fr = new w.FileReader();
          fr.onload = () => pc.uploads.push({ url: me.u, text: String(fr.result), size: blob.size });
          fr.readAsText(blob);
          setTimeout(() => { me.status = 200; me.responseText = JSON.stringify({ ok: true, state: "sent", msg: "Sent ✓" }); me.onload && me.onload(); }, 30);
        }
      };
      // ---- fake microphone + recorder ----
      const mic = pc.mic = { opened: 0, recorders: [] };
      w.navigator.mediaDevices = { getUserMedia: async () => { mic.opened++; return { active: true, getTracks: () => [{ stop() {} }] }; } };
      w.MediaRecorder = class {
        static isTypeSupported(m) { return m === "audio/webm;codecs=opus"; }
        constructor(stream, o) { this.mimeType = (o && o.mimeType) || "audio/webm"; this.state = "inactive"; this.seg = "A"; this.paused = 0; mic.recorders.push(this); }
        _emit() { if (this.ondataavailable) this.ondataavailable({ data: new w.Blob([this._buf || ""]) }); this._buf = ""; }
        start() { this.state = "recording"; this._buf = ""; this.iv = setInterval(() => { if (this.state === "recording") { this._buf += this.seg; this._emit(); } }, 50); }
        pause() { if (this.state !== "recording") throw new Error("not recording"); this.state = "paused"; this.paused++; }
        resume() { if (this.state !== "paused") throw new Error("not paused"); this.state = "recording"; this.seg = "B"; }
        requestData() { if (this.state === "inactive") throw new Error("inactive"); this._emit(); }
        stop() { if (this.state === "inactive") return; clearInterval(this.iv); this.state = "inactive"; this._emit(); setTimeout(() => this.onstop && this.onstop(), 5); }
      };
    } });
  return { dom, w: dom.window, d: dom.window.document, pc };
}

function ptr(w, el, type, y) {
  const e = new w.MouseEvent(type, { bubbles: true, cancelable: true, clientX: 10, clientY: y === undefined ? 500 : y });
  Object.defineProperty(e, "pointerId", { value: 1 });
  el.dispatchEvent(e);
}

(async () => {
  // ================= static: the left icon =================
  {
    const P = makePage(); const { w, d, pc } = P;
    await sleep(300);
    const att = d.getElementById("attB");
    ok("left composer icon is 'Reset voice' (aria-label + tooltip) with the reset (restart) icon",
       att.getAttribute("aria-label") === "Reset voice" && att.title === "Reset voice" && att.querySelector("use").getAttribute("href") === "#i-reset",
       [att.getAttribute("aria-label"), att.title, att.querySelector("use").getAttribute("href")]);
    ok("Reset voice is disabled while there is no voice note", att.disabled === true);
    att.click(); await sleep(100);
    ok("Reset voice with nothing recorded: no request at all (no usage check, no send)", !pc.calls.some(c => /usage|send|UPLOAD|voice/.test(c)), pc.calls);
    ok("Pause button exists, hidden while not recording", !!d.getElementById("pauseB") && d.getElementById("recBar").hidden === true);
    const src = html;
    ok("the page never wires the composer's left icon to the usage check", !/#attB"\)\.onclick\s*=\s*\(\)\s*=>\s*checkUsage/.test(src) && /\$\("#attB"\)\.onclick = resetVoice;/.test(src));
    const calls = (src.match(/checkUsage\(/g) || []).length;
    ok("checkUsage is called only from the Usage button and the Agents rows (function + 2 calls)", calls === 3, calls);
    w.close();
  }

  // ================= hold -> reset -> next hold is a fresh note =================
  {
    const P = makePage(); const { w, d, pc } = P;
    await sleep(300);
    const mic = d.getElementById("mic"), att = d.getElementById("attB"), V = () => w.__hbm.voice();
    ptr(w, mic, "pointerdown"); await sleep(250);
    const v1 = V();
    ok("hold the mic: recording starts (fresh note), Pause shown above the mic, Reset voice enabled",
       v1.rec && !v1.paused && d.getElementById("recBar").hidden === false && d.getElementById("pauseB").getAttribute("aria-label") === "Pause" && !att.disabled, v1);
    att.click(); await sleep(150);
    const v2 = V();
    ok("Reset voice while recording (holding): recording thrown away, no draft, mic reset", !v2.rec && !v2.draft && !v2.holding && d.getElementById("recBar").hidden && att.disabled, v2);
    ptr(w, mic, "pointerup"); await sleep(100);
    ok("lifting the finger after Reset voice makes no draft", !V().draft && !V().rec, V());
    ptr(w, mic, "pointerdown"); await sleep(250);
    const v3 = V();
    ok("the next hold starts a fresh recording right away (new note id)", v3.rec && v3.vid && v3.vid !== v1.vid, [v1.vid, v3.vid]);
    await sleep(700);
    ptr(w, mic, "pointerup"); await sleep(150);
    const v4 = V();
    ok("release -> draft ready (Play / Send shown)", v4.draft && !v4.rec && d.getElementById("draftRow").hidden === false && !d.getElementById("send").disabled, v4);
    att.click(); await sleep(100);
    const v5 = V();
    ok("Reset voice on a released draft: draft gone, Play / Send hidden", !v5.draft && d.getElementById("draftRow").hidden === true && d.getElementById("draft").textContent === "", v5);
    ok("reset flow: no usage request, no upload, no text send", !pc.calls.some(c => c === "/api/usage" || /UPLOAD|tile\/send/.test(c)) && pc.uploads.length === 0, pc.calls);
    w.close();
  }

  // ================= hold -> pause -> (finger up) -> resume -> send = ONE note with both parts =================
  {
    const P = makePage(); const { w, d, pc } = P;
    await sleep(300);
    const mic = d.getElementById("mic"), pb = d.getElementById("pauseB"), V = () => w.__hbm.voice();
    ptr(w, mic, "pointerdown"); await sleep(700);
    ptr(w, pb, "pointerdown"); await sleep(60);
    const a = V();
    ok("hold mode: Pause -> paused, the button becomes Resume", a.rec && a.paused && pb.getAttribute("aria-label") === "Resume" && pb.title === "Resume", a);
    const s0 = V().secs; await sleep(500); const s1 = V().secs;
    ok("paused: the timer stops", Math.abs(s1 - s0) < 0.05 && s0 > 0.5, [s0, s1]);
    ptr(w, mic, "pointerup"); ptr(w, mic, "lostpointercapture"); await sleep(200);
    const b = V();
    ok("lifting the finger after Pause neither sends nor discards (still paused, no draft, no upload)", b.rec && b.paused && !b.draft && pc.uploads.length === 0, b);
    ok("paused: ▶ Play and ✈ Send offered", d.getElementById("draftRow").hidden === false && !d.getElementById("play").disabled && !d.getElementById("send").disabled);
    d.getElementById("play").click(); await sleep(50);
    ok("paused: ▶ Play previews the note so far", d.getElementById("play").textContent.includes("Pause"), d.getElementById("play").textContent);
    ptr(w, pb, "pointerdown"); await sleep(50);
    const c = V();
    ok("Resume -> recording again in the SAME note (same id), button back to Pause", c.rec && !c.paused && c.vid === a.vid && pb.getAttribute("aria-label") === "Pause", [c, a.vid]);
    await sleep(600);
    ptr(w, pb, "pointerdown"); await sleep(60);
    const secs = V().secs;
    d.getElementById("send").click(); d.getElementById("send").click(); await sleep(50); d.getElementById("send").click();
    await sleep(600);
    const e = V();
    ok("Send (pressed 3 times) from Paused -> exactly ONE upload of that note", pc.uploads.length === 1 && pc.calls.filter(x => x.startsWith("UPLOAD")).length === 1 && pc.uploads[0].url.includes(a.vid), pc.uploads.map(u => u.url));
    const t = (pc.uploads[0] || {}).text || "";
    ok("the sent note holds both parts (before Pause 'A' and after Resume 'B') and nothing from the pause", /A/.test(t) && /B/.test(t) && /^A+B+$/.test(t), t);
    ok("note length = recording time only (pause not counted)", e.dur > 1.0 && e.dur < 1.8 && Math.abs(e.dur - secs) < 0.2, [e.dur, secs]);
    ok("after Send: 'Sent ✓', no second send possible", e.sent && d.getElementById("send").disabled && /Sent/.test(d.getElementById("amsg").textContent), [e, d.getElementById("amsg").textContent]);
    ok("pause/resume/send: no usage request", !pc.calls.includes("/api/usage"), pc.calls);
    w.close();
  }

  // ================= locked -> pause -> reset = nothing sent; next hold fresh =================
  {
    const P = makePage(); const { w, d, pc } = P;
    await sleep(300);
    const mic = d.getElementById("mic"), pb = d.getElementById("pauseB"), V = () => w.__hbm.voice();
    ptr(w, mic, "pointerdown", 500); await sleep(250);
    ptr(w, mic, "pointermove", 400); await sleep(30);
    ptr(w, mic, "pointerup", 400); await sleep(150);
    const a = V();
    ok("slide up -> Locked: recording goes on after the finger lifts, Pause shown", a.rec && a.locked && !a.paused && d.getElementById("recBar").hidden === false, a);
    ptr(w, pb, "pointerdown"); await sleep(60);
    ok("locked mode: Pause -> paused (Resume)", V().paused && pb.getAttribute("aria-label") === "Resume", V());
    ptr(w, pb, "pointerdown"); await sleep(200);
    ok("locked mode: Resume -> recording again, same note", V().rec && !V().paused && V().vid === a.vid, V());
    ptr(w, pb, "pointerdown"); await sleep(60);
    d.getElementById("attB").click(); await sleep(200);
    const b = V();
    ok("pause -> Reset voice: note thrown away, nothing uploaded or sent", !b.rec && !b.draft && pc.uploads.length === 0 && !pc.calls.some(c => /UPLOAD|tile\/send|\/api\/usage/.test(c)), [b, pc.calls]);
    ok("the recorder of the thrown-away note is stopped", pc.mic.recorders.every(r => r.state === "inactive"), pc.mic.recorders.map(r => r.state));
    ptr(w, mic, "pointerdown"); await sleep(250);
    ok("next hold after Reset voice: a fresh recording right away", V().rec && V().vid !== a.vid && !V().paused, V());
    ptr(w, mic, "pointerup"); await sleep(100);
    // locked + tap on the mic while paused finishes it as a draft (no send)
    d.getElementById("attB").click(); await sleep(100);
    ptr(w, mic, "pointerdown", 500); await sleep(250); ptr(w, mic, "pointermove", 400); ptr(w, mic, "pointerup", 400); await sleep(800);
    ptr(w, pb, "pointerdown"); await sleep(60);
    ptr(w, mic, "pointerdown"); await sleep(150); ptr(w, mic, "pointerup"); await sleep(100);
    ok("paused + tap on the mic -> finished as a draft (not sent)", V().draft && !V().rec && pc.uploads.length === 0, V());
    // the Usage button is the one place that checks usage
    d.getElementById("usage").click(); await sleep(100);
    ok("the tile's Usage button checks usage (once)", pc.calls.filter(c => c === "/api/usage").length === 1, pc.calls.filter(c => c === "/api/usage"));
    w.close();
  }

  // ================= v1.0.34 attachments: 2 images + 1 file + text + voice -> ONE message =================
  {
    const P = makePage(); const { w, d, pc } = P;
    await sleep(300);
    const fin = d.getElementById("fileIn"), att = d.getElementById("attF");
    ok("attach button (paperclip) in the composer, Reset voice stays on the left", att && att.getAttribute("aria-label") === "Attach files"
       && d.querySelector(".composer > button").id === "attB", [att && att.getAttribute("aria-label"), d.querySelector(".composer > button").id]);
    ok("file picker takes several files", fin.multiple === true && fin.type === "file");
    const mk = (n, t, size) => new w.File([new Uint8Array(size || 2048)], n, { type: t });
    Object.defineProperty(fin, "files", { configurable: true, value: [mk("photo1.png", "image/png"), mk("photo2.jpg", "image/jpeg", 3 * 1048576), mk("report.pdf", "application/pdf")] });
    fin.dispatchEvent(new w.Event("change"));
    await sleep(50);
    const chips = [...d.querySelectorAll("#chips .chipf")];
    ok("3 chips with name + size + ✕ remove", chips.length === 3 && chips[0].querySelector(".n").textContent === "photo1.png" && /KB|MB/.test(chips[1].querySelector(".z").textContent)
       && chips[2].querySelector("button").getAttribute("aria-label") === "Remove report.pdf", chips.map(c => c.textContent));
    ok("Send button shows with attachments (mic still there for a voice note)", !d.getElementById("ctSend").hidden && !d.getElementById("mic").hidden);
    // a 4th, removed again
    Object.defineProperty(fin, "files", { configurable: true, value: [mk("extra.txt", "text/plain")] });
    fin.dispatchEvent(new w.Event("change")); await sleep(30);
    d.querySelector('#chips [aria-label="Remove extra.txt"]').click(); await sleep(30);
    ok("✕ removes that file only", [...d.querySelectorAll("#chips .chipf .n")].map(x => x.textContent).join() === "photo1.png,photo2.jpg,report.pdf");
    // too big
    Object.defineProperty(fin, "files", { configurable: true, value: [mk("huge.mov", "video/quicktime", 26 * 1048576)] });
    fin.dispatchEvent(new w.Event("change")); await sleep(30);
    ok("a file over 25 MB is refused with a clear error, not added", d.querySelectorAll("#chips .chipf").length === 3 && /huge\.mov is too big.*25 MB max/.test(d.getElementById("amsg").textContent), d.getElementById("amsg").textContent);
    // voice draft
    const mic = d.getElementById("mic");
    ptr(w, mic, "pointerdown"); await sleep(800); ptr(w, mic, "pointerup"); await sleep(150);
    ok("voice draft recorded next to the attachments", w.__hbmVoice ? true : w.__hbm.voice().draft, w.__hbm.voice());
    const LONGT = "Long prompt " + "y".repeat(30000);
    d.getElementById("ctext").value = LONGT; d.getElementById("ctext").dispatchEvent(new w.Event("input"));
    d.getElementById("ctSend").click(); d.getElementById("ctSend").click(); await sleep(50); d.getElementById("send").click();
    await sleep(1500);
    const mid = (pc.sends[0] || {}).mid;
    ok("ONE message: begin once, 3 files + the voice note uploaded to it, ONE send with the whole text",
       pc.begins === 1 && pc.sends.length === 1 && pc.files.length === 4 && pc.files.filter(f => f.voice).length === 1 && pc.files.every(f => f.mid === mid)
       && pc.files.filter(f => !f.voice).map(f => f.name).join() === "photo1.png,photo2.jpg,report.pdf" && pc.sends[0].text === LONGT,
       [pc.begins, pc.sends.length, pc.files.map(f => f.name + (f.voice ? "(v)" : "")), (pc.sends[0] || {}).text && pc.sends[0].text.length]);
    ok("attachments keep their type (image/png, image/jpeg, application/pdf)", pc.files.slice(0, 3).map(f => f.type).join() === "image/png,image/jpeg,application/pdf", pc.files.map(f => f.type));
    ok("after Sent: chips + text cleared, voice draft marked sent, 'Sent ✓'", d.querySelectorAll("#chips .chipf").length === 0 && d.getElementById("ctext").value === ""
       && w.__hbm.voice().sent && /Sent/.test(d.getElementById("amsg").textContent), [d.querySelectorAll("#chips .chipf").length, w.__hbm.voice(), d.getElementById("amsg").textContent]);
    ok("no usage request, no plain text send", !pc.calls.includes("/api/usage") && pc.texts.length === 0, pc.calls.filter(c => !c.startsWith("/api/tiles")));
    w.close();
  }
  // ================= an upload fails -> nothing sent, the file named =================
  {
    const P = makePage({ failName: "photo2.jpg" }); const { w, d, pc } = P;
    await sleep(300);
    const fin = d.getElementById("fileIn"), mk = (n, t) => new w.File([new Uint8Array(1024)], n, { type: t });
    Object.defineProperty(fin, "files", { configurable: true, value: [mk("photo1.png", "image/png"), mk("photo2.jpg", "image/jpeg"), mk("report.pdf", "application/pdf")] });
    fin.dispatchEvent(new w.Event("change")); await sleep(30);
    d.getElementById("ctext").value = "with files"; d.getElementById("ctext").dispatchEvent(new w.Event("input"));
    d.getElementById("ctSend").click(); await sleep(800);
    const bad = d.querySelector('#chips .chipf.err');
    ok("upload failure -> NO send, the failed file's chip shows the error, message says nothing was sent",
       pc.sends.length === 0 && bad && bad.querySelector(".n").textContent === "photo2.jpg" && /25 MB/.test(bad.querySelector(".z").textContent)
       && /Nothing was sent/.test(d.getElementById("amsg").textContent), [pc.sends.length, bad && bad.textContent, d.getElementById("amsg").textContent]);
    ok("files + text kept for another try", d.querySelectorAll("#chips .chipf").length === 3 && d.getElementById("ctext").value === "with files");
    w.close();
  }
  // ================= a long text with no attachment still goes the plain way, uncut =================
  {
    const P = makePage(); const { w, d, pc } = P;
    await sleep(300);
    const LT = "z".repeat(20000);
    d.getElementById("ctext").value = LT; d.getElementById("ctext").dispatchEvent(new w.Event("input"));
    d.getElementById("ctSend").click(); await sleep(400);
    ok("long text (20 000 chars), no files -> plain text send with the whole text", pc.texts.length === 1 && pc.texts[0].length === 20000 && pc.begins === 0, [pc.texts.map(t => t.length), pc.begins]);
    w.close();
  }

  // ================= Allow phone control OFF: composer hidden =================
  {
    const P = makePage({ control: false }); const { w, d, pc } = P;
    await sleep(400);
    const css = [...d.querySelectorAll("style")].map(s => s.textContent).join("\n");
    ok("control OFF: page is view-only and the composer + recording bar are hidden by the view-only rule",
       d.body.classList.contains("viewonly") && /body\.viewonly \.composer/.test(css) && /body\.viewonly #recBar/.test(css) && /body\.viewonly #chips/.test(css) && w.getComputedStyle(d.querySelector(".composer")).display === "none",
       [d.body.className, w.getComputedStyle(d.querySelector(".composer")).display]);
    w.close();
  }
  for (const l of out) console.log(l);
  const f = out.filter(l => l.startsWith("FAIL")).length;
  console.log(`SUMMARY ${out.length - f}/${out.length} PASS`);
  process.exit(f ? 1 : 0);
})().catch(e => { console.log("FAIL harness :: " + (e && e.stack)); process.exit(1); });
