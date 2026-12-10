// node tests/content_lastreply.test.js  (needs: npm i jsdom@24) -- content.js lastReply on a mock Hark DOM
const { JSDOM } = require("jsdom");
const fs = require("fs");
const src = fs.readFileSync(require("path").join(__dirname, "..", "extension", "content.js"), "utf8");
const P = "Is chat ke current project ka maqsad exactly 5 English words mein likho. Pehle project ya topic, phir uska goal. Format `Project \u00b7 Goal` rakho. Sirf ek line do. Misal `Spanish History \u00b7 Monetize YouTube Channel`. `\u00b7` ko word count mein shamil na karo.";
function page(entries) {
  const html = `<!doctype html><body><div data-testid="message-list">${entries.map(e => e.role === "user"
    ? `<div data-row-slot><div data-entry-kind="message" data-role="user" data-message-id="${e.id}"><div data-testid="message-text"><span>${e.text}</span></div></div></div>`
    : `<div data-row-slot><div data-entry-kind="message" data-role="assistant" data-message-id="${e.id}"><div data-testid="bubble-wrap-host"><div data-testid="message-text"><p>${e.text}</p></div></div></div></div>`).join("")}</div></body>`;
  const dom = new JSDOM(html, { url: "https://hark.com/project/11111111-aaaa-4bbb-8ccc-000000000001", runScripts: "outside-only" });
  const sent = [];
  dom.window.chrome = { runtime: { getManifest: () => ({ version: "1.0.19" }), sendMessage: m => sent.push(m), onMessage: { addListener() {} } } };
  dom.window.eval(src);
  return { w: dom.window, sent };
}
const out = [];
const ok = (n, c, e) => { out.push(`${c ? "PASS" : "FAIL"} ${n} :: ${JSON.stringify(e)}`); };
let { w } = page([{ role: "user", id: "u1", text: P }, { role: "assistant", id: "a1", text: "OLD reply." }, { role: "user", id: "u2", text: P }]);
let st = w.__harkDetect();
ok("content.js: user message last -> lastReply has no reply yet, afterUser = new msg", st.lastReply && st.lastReply.afterUser === "u2" && st.lastReply.text === "" && st.working === true, st.lastReply);
({ w } = page([{ role: "user", id: "u1", text: P }, { role: "assistant", id: "a1", text: "OLD reply." }, { role: "user", id: "u2", text: P }, { role: "assistant", id: "a2", text: "Clipro Videos \u00b7 Batch AI Captions" }]));
st = w.__harkDetect();
ok("content.js: fresh reply bound to the new user message (old reply not used)", st.lastReply.afterUser === "u2" && st.lastReply.id === "a2" && st.lastReply.text === "Clipro Videos \u00b7 Batch AI Captions", st.lastReply);
ok("content.js: userTexts lists the user's own messages (a 'Hi' before later prompts is still seen)", JSON.stringify(st.userTexts) === JSON.stringify([P.slice(0, 80), P.slice(0, 80)]), st.userTexts);
ok("content.js: still reports url/convKey for the Manager", st.convKey === "project:11111111-aaaa-4bbb-8ccc-000000000001", st.convKey);
const r = page([{ role: "user", id: "u9", text: "hi" }, { role: "assistant", id: "a9", text: "Hello." }]);
ok("content.js: lastReply rides the hark_state message to sw.js", r.sent.length > 0 && r.sent[0].type === "hark_state" && r.sent[0].state.lastReply && r.sent[0].state.lastReply.id === "a9", r.sent[0] && r.sent[0].state.lastReply);

// Hark's answer to a queued prompt QUOTES it; a summary card (essay) is Hark's, never a user message
{
  const html = `<!doctype html><body><div data-testid="message-list">
    <div data-row-slot><div data-entry-kind="message" data-message-id="u1"><div data-testid="message-text"><span>Write an essay</span></div></div></div>
    <div data-row-slot><div data-entry-kind="message" data-message-id="u2"><div data-testid="message-text"><span>${P}</span></div></div></div>
    <div data-row-slot><div data-entry-kind="message" data-message-id="c1"><div data-rich-entry><div data-testid="summary-card" data-artifact-card="true"><p>The History of the Printing Press</p></div></div></div></div>
    <div data-row-slot><div data-entry-kind="message" data-message-id="a2"><div data-testid="reply-chain"><div data-reply-parent role="button"><div data-testid="message-text"><span>${P}</span></div></div></div><div data-testid="bubble-wrap-host"><div data-testid="message-text"><p>Printing Press \u00b7 Write Detailed Essay</p></div></div></div></div>
  </div></body>`;
  const dom = new JSDOM(html, { url: "https://hark.com/chat", runScripts: "outside-only" });
  dom.window.chrome = { runtime: { getManifest: () => ({ version: "1.0.23" }), sendMessage: () => {}, onMessage: { addListener() {} } } };
  dom.window.eval(src);
  const s2 = dom.window.__harkDetect();
  ok("content.js: summary card is not a user message", JSON.stringify(s2.userTexts) === JSON.stringify(["Write an essay", P.slice(0, 80)]), s2.userTexts);
  ok("content.js: quoted reply reported with its quote and the answer text only", s2.quoted.length === 1 && s2.quoted[0].id === "a2"
     && s2.quoted[0].quote === P && s2.quoted[0].text === "Printing Press \u00b7 Write Detailed Essay", s2.quoted);
  ok("content.js: lastReply text of a quoting reply excludes the quote", s2.lastReply.afterUser === "u2" && s2.lastReply.text === "Printing Press \u00b7 Write Detailed Essay", s2.lastReply);
}
// Get Note while Hark is busy: send_text with allow_busy goes out at once; without it the old guard still blocks
function busyPage() {
  const html = `<!doctype html><body><div data-testid="message-list"><div data-row-slot><div data-entry-kind="message" data-role="assistant" data-message-id="a1"><div data-testid="bubble-wrap-host"><div data-testid="message-text"><p>Working on your task...</p></div></div></div></div></div>
    <form><textarea data-testid="chat-input"></textarea><button type="button" aria-label="Stop">Stop</button><button type="button" aria-label="Send">Send</button></form></body>`;
  const dom = new JSDOM(html, { url: "https://hark.com/chat", runScripts: "outside-only", pretendToBeVisual: true });
  const w = dom.window;
  let listener = null;
  w.chrome = { runtime: { getManifest: () => ({ version: "1.0.21" }), sendMessage: () => {}, onMessage: { addListener(f) { listener = f; } } } };
  w.HTMLElement.prototype.getBoundingClientRect = function () { return { width: 400, height: 30, top: 0, left: 0, right: 400, bottom: 30 }; };
  w.eval(src);
  let sends = 0;
  w.document.querySelector("button[aria-label=Send]").addEventListener("click", () => {
    sends++;
    const ta = w.document.querySelector("textarea");
    const d = w.document.createElement("div");
    d.innerHTML = `<div data-row-slot><div data-entry-kind="message" data-role="user" data-message-id="u${sends}"><div data-testid="message-text"><span>${ta.value}</span></div></div></div>`;
    w.document.querySelector("[data-testid=message-list]").appendChild(d.firstChild);
    ta.value = "";
  });
  const call = m => new Promise(res => listener(Object.assign({ type: "hbm_send", url: "https://hark.com/chat" }, m), {}, res));
  return { w, call, sends: () => sends };
}
(async () => {
  const b1 = busyPage();
  const r1 = await b1.call({ dispatch_id: "d1", text: P });
  ok("content.js: busy agent + normal send -> still blocked 'Agent running' (Team Dispatch unchanged)", r1.status === "blocked" && r1.reason === "Agent running" && b1.sends() === 0, r1);
  const b2 = busyPage();
  const r2 = await b2.call({ dispatch_id: "d2", text: P, allow_busy: true });
  ok("content.js: busy agent + Get Note (allow_busy) -> sent at once, confirmed by its new message id", r2.status === "sent" && r2.msgId === "u1" && b2.sends() === 1, r2);
  const r3 = await b2.call({ dispatch_id: "d2", text: P, allow_busy: true });
  ok("content.js: same dispatch id never sent twice", r3.status === "duplicate" && b2.sends() === 1, r3);
  console.log(out.join("\n"));
  process.exit(out.every(l => l.startsWith("PASS")) ? 0 : 1);
})();
