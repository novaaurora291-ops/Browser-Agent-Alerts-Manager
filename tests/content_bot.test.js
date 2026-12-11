// node tests/content_bot.test.js  (needs: npm i jsdom@24) -- v1.0.18 running bot in content.js on a mock Hark DOM:
// running / idle state mapping, Manager ON/OFF (chrome.storage hbm_bot), position left of the avatar, no clicks taken,
// no layout change, the chat untouched, hidden within ~0.5 s after the agent goes idle, shown again when it runs.
const { JSDOM } = require("jsdom");
const fs = require("fs");
const src = fs.readFileSync(require("path").join(__dirname, "..", "extension", "content.js"), "utf8");
const out = [];
const ok = (n, c, e) => { out.push(`${c ? "PASS" : "FAIL"} ${n} :: ${JSON.stringify(e)}`); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
function page(running, enabled, url) {
  const html = `<!doctype html><body><header id="top"><button aria-label="Menu" id="menu">=</button><nav id="nav"><a href="/home">Home</a><a href="/chat">Chat</a></nav>
    <button id="avatar" aria-label="Account"><img id="avimg" alt=""></button></header>
    <div data-testid="message-list"><div data-row-slot><div data-entry-kind="message" data-role="user" data-message-id="u1"><div data-testid="message-text"><span>hello</span></div></div></div>
    <div data-row-slot><div data-entry-kind="message" data-role="assistant" data-message-id="a1"><div data-testid="bubble-wrap-host"><div data-testid="message-text"><p>Working...</p></div></div></div></div></div>
    <form id="f"><textarea data-testid="chat-input"></textarea>${running ? '<button type="button" aria-label="Stop" id="stop">Stop</button>' : ""}<button type="button" aria-label="Send">Send</button></form></body>`;
  const dom = new JSDOM(html, { url: url || "https://hark.com/chat/abc", runScripts: "outside-only", pretendToBeVisual: true });
  const w = dom.window;
  Object.defineProperty(w, "innerWidth", { value: 1200, configurable: true });
  const rects = { avatar: { left: 1150, top: 12, width: 36, height: 36 }, avimg: { left: 1152, top: 14, width: 32, height: 32 } };
  w.HTMLElement.prototype.getBoundingClientRect = function () {
    const r = rects[this.id] || { left: 10, top: 300, width: 80, height: 30 };
    return { left: r.left, top: r.top, width: r.width, height: r.height, right: r.left + r.width, bottom: r.top + r.height, x: r.left, y: r.top };
  };
  const listeners = [];
  const store = { hbm_bot: enabled };
  w.chrome = { runtime: { getManifest: () => ({ version: "1.0.24" }), sendMessage: () => {}, onMessage: { addListener() {} } },
               storage: { local: { get: () => Promise.resolve(store) }, onChanged: { addListener: f => listeners.push(f) } } };
  w.eval(src);
  const setEnabled = v => listeners.forEach(f => f({ hbm_bot: { newValue: v } }, "local"));
  return { w, setEnabled };
}
const host = w => w.document.getElementById("hbm-running-bot");
const visible = w => !!host(w) && host(w).style.display === "block";
(async () => {
  // ---- pure mapping (enabled, liveRun reasons, path) ----
  const { w: w0 } = page(false, false);
  const want = w0.__hbmBotWant;
  ok("mapping: Manager OFF + running -> hidden", want(false, ["stop-button"], "/chat/x") === false);
  ok("mapping: Manager ON + idle (no running reason) -> hidden", want(true, [], "/chat/x") === false);
  ok("mapping: Manager ON + running (Stop button) -> shown", want(true, ["stop-button"], "/chat/x") === true);
  ok("mapping: Manager ON + running (live run pill) -> shown", want(true, ["pill:run:Working"], "/project/1/2") === true);
  ok("mapping: sign-in page -> hidden", want(true, ["stop-button"], "/login") === false);
  // ---- running page, Manager ON ----
  const { w, setEnabled } = page(true, true);
  const bodyKids = w.document.body.children.length;
  const listHtml = w.document.querySelector("[data-testid=message-list]").outerHTML;
  await sleep(150);
  const h = host(w);
  ok("running + ON: bot shown at once", visible(w), h && h.style.display);
  ok("bot is fixed, pointer-events none, top layer, outside body (no layout shift)", h && h.style.position === "fixed" && h.style.pointerEvents === "none"
     && h.parentElement === w.document.documentElement && w.document.body.children.length === bodyKids, h && h.style.cssText);
  ok("placed just left of the user avatar, vertically centred on it", h && h.style.right === (1200 - 1150 + 6) + "px" && h.style.top === (12 + 18 - 24) + "px",
     h && [h.style.right, h.style.top]);
  const sr = h && h.shadowRoot;
  ok("inline SVG robot (round head, antenna, visor eyes, sparkle) + CSS keyframes, nothing fetched",
     !!sr && !!sr.querySelector("svg .ant") && !!sr.querySelector("svg .eyes") && !!sr.querySelector("svg .spark") && /@keyframes hbmBob/.test(sr.querySelector("style").textContent)
     && !/url\(|https?:/.test(sr.innerHTML.replace('xmlns="http://www.w3.org/2000/svg"', "")), sr && sr.innerHTML.length);
  ok("animations: bob + antenna blink + sparkle + eye blink, infinite, transform/opacity only",
     /\.bob\{animation:hbmBob [^}]*infinite/.test(sr.querySelector("style").textContent) && /\.ant\{animation:hbmBlink[^}]*infinite/.test(sr.querySelector("style").textContent)
     && /\.spark\{animation:hbmSpark[^}]*infinite/.test(sr.querySelector("style").textContent)
     && !/@keyframes[^{]+\{[^@]*(top|left|width|height|margin)\s*:/.test(sr.querySelector("style").textContent));
  ok("the chat is untouched (message list HTML identical, no user message added)", w.document.querySelector("[data-testid=message-list]").outerHTML === listHtml
     && JSON.stringify(w.__harkDetect().userTexts) === JSON.stringify(["hello"]));
  ok("clicks on the avatar / nav still reach them (bot takes no pointer events)", h.style.pointerEvents === "none" && !h.contains(w.document.getElementById("avatar")));
  // ---- goes idle -> hidden within ~0.5 s; runs again -> shown again ----
  const t0 = Date.now();
  w.document.getElementById("stop").remove();
  let hiddenAfter = null;
  for (let i = 0; i < 30; i++) { await sleep(50); if (!visible(w)) { hiddenAfter = Date.now() - t0; break; } }
  ok("agent idle (Stop button gone) -> bot hidden within 1 s", hiddenAfter !== null && hiddenAfter <= 1000, { hiddenAfterMs: hiddenAfter });
  const b = w.document.createElement("button"); b.type = "button"; b.setAttribute("aria-label", "Stop"); b.id = "stop";
  w.document.getElementById("f").appendChild(b);
  let shownAfter = null; const t1 = Date.now();
  for (let i = 0; i < 30; i++) { await sleep(50); if (visible(w)) { shownAfter = Date.now() - t1; break; } }
  ok("agent runs again -> bot shown again", shownAfter !== null && shownAfter <= 1000, { shownAfterMs: shownAfter });
  setEnabled(false); await sleep(60);
  ok("Manager turns it OFF (tile left the Multi-View) -> hidden even while running", !visible(w));
  setEnabled(true); await sleep(60);
  ok("Manager ON again -> shown", visible(w));
  // ---- waiting for Hark's answer (user message last) and streaming (Hark's last message still growing) ----
  {
    const { w: ws } = page(false, true);
    await sleep(3200);                       // past the page's first render
    ok("idle page (assistant last, not growing): no bot", !visible(ws), ws.__hbmBot());
    const list = ws.document.querySelector("[data-testid=message-list]");
    const d = ws.document.createElement("div");
    d.innerHTML = '<div data-row-slot><div data-entry-kind="message" data-role="user" data-message-id="u2"><div data-testid="message-text"><span>Get Note prompt</span></div></div></div>';
    list.appendChild(d.firstChild);
    await sleep(600);
    ok("user message last (Hark has not answered yet) -> bot shown", visible(ws), ws.__hbmBot());
    const a = ws.document.createElement("div");
    a.innerHTML = '<div data-row-slot><div data-entry-kind="message" data-role="assistant" data-message-id="a2"><div data-testid="bubble-wrap-host"><div data-testid="message-text"><p>Silk</p></div></div></div></div>';
    list.appendChild(a.firstChild);
    const p2 = ws.document.querySelector("[data-message-id=a2] p");
    for (const t of ["Silk Road", "Silk Road \u00b7 Write", "Silk Road \u00b7 Write Historical Essay"]) { await sleep(300); p2.textContent = t; }
    await sleep(200);
    ok("Hark's reply still growing (streaming) -> bot stays shown", visible(ws), ws.__hbmBot());
    const ts = Date.now(); let hid = null;
    for (let i = 0; i < 50; i++) { await sleep(50); if (!visible(ws)) { hid = Date.now() - ts; break; } }
    ok("reply stopped growing -> bot hidden within ~1.4 s of the last change (0.9 s settle + <= 0.5 s)", hid !== null && hid <= 1500, { hiddenAfterMs: hid });
  }
  // ---- idle page, Manager ON ----
  const { w: wi } = page(false, true);
  await sleep(150);
  ok("idle tile (Manager ON): no bot", !visible(wi), wi.__hbmBot());
  // ---- running page, Manager OFF (not a Multi-View tile) ----
  const { w: wo } = page(true, false);
  await sleep(150);
  ok("running but not a Multi-View tile (OFF): no bot", !visible(wo), wo.__hbmBot());
  console.log(out.join("\n"));
  process.exit(out.every(l => l.startsWith("PASS")) ? 0 : 1);
})();
