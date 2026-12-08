// node tests/content_lastreply.test.js  (needs: npm i jsdom@24) -- content.js lastReply on a mock Hark DOM
const { JSDOM } = require("jsdom");
const fs = require("fs");
const src = fs.readFileSync(require("path").join(__dirname, "..", "extension", "content.js"), "utf8");
const P = "Is project ka maqsad kya hai? English mein 9 ya 10 words ki ek line mein jawab do.";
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
({ w } = page([{ role: "user", id: "u1", text: P }, { role: "assistant", id: "a1", text: "OLD reply." }, { role: "user", id: "u2", text: P }, { role: "assistant", id: "a2", text: "Downloads videos in batches and generates AI captions automatically." }]));
st = w.__harkDetect();
ok("content.js: fresh reply bound to the new user message (old reply not used)", st.lastReply.afterUser === "u2" && st.lastReply.id === "a2" && st.lastReply.text === "Downloads videos in batches and generates AI captions automatically.", st.lastReply);
ok("content.js: still reports url/convKey for the Manager", st.convKey === "project:11111111-aaaa-4bbb-8ccc-000000000001", st.convKey);
const r = page([{ role: "user", id: "u9", text: "hi" }, { role: "assistant", id: "a9", text: "Hello." }]);
ok("content.js: lastReply rides the hark_state message to sw.js", r.sent.length > 0 && r.sent[0].type === "hark_state" && r.sent[0].state.lastReply && r.sent[0].state.lastReply.id === "a9", r.sent[0] && r.sent[0].state.lastReply);
console.log(out.join("\n"));
process.exit(out.every(l => l.startsWith("PASS")) ? 0 : 1);
