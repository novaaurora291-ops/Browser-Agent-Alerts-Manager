// node tests/content_cover.test.js  (needs: npm i jsdom@24) -- content.js `cover` (v1.0.32 Get Cover) on a mock Hark DOM
// Hark's real markup for file attachments (2026-12-14): <div data-attachment-thumb role=button aria-label="Open preview
// for NAME"><img alt="NAME" src="/api/files/<conv>/<file>"></div>; file chips: <button data-attachment-file
// aria-label="Open preview for NAME"><span>NAME</span></button>.
const { JSDOM } = require("jsdom");
const fs = require("fs");
const path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "extension", "content.js"), "utf8");
// v1.0.33 prompt (no Current UI, keep it quick); P_OLD = the v1.0.32 prompt, whose replies must still be found
const P = "Isi chat ke current project ka short title do. `Cover` ke naam se ek wide image attach karo jo project ka main idea ek nazar mein samjha de. Main visual center mein rakho taake image 6:1 strip mein fit ho. Roman Urdu mein do short lines likho. Pehli mein project ka maqsad aur doosri mein abhi kya kaam chal raha hai. Jaldi karo: sirf yeh cover image, title aur do lines. Koi extra research nahi aur koi screenshot nahi.";
const P_OLD = "Isi chat ke current project ka short title do. `Cover` ke naam se ek wide image attach karo jo project ka main idea ek nazar mein samjha de. Main visual center mein rakho taake image 6:1 strip mein fit ho. Roman Urdu mein do short lines likho. Pehli mein project ka maqsad aur doosri mein abhi kya kaam chal raha hai. `Current UI` ke naam se isi project ki running app ka actual screenshot attach karo. Agar screenshot capture nahi ho sakta to `Current UI unavailable` likho.";
const F = "/api/files/6359ccf8-a6e4-44e4-a54a-b3d0079bc473/";
const user = (id, text, imgs) => `<div data-row-slot><div data-entry-kind="message" data-role="user" data-message-id="${id}"><div data-testid="message-text"><span>${text}</span></div>${imgs || ""}</div></div>`;
const hark = (id, html) => `<div data-row-slot><div data-entry-kind="message" data-role="assistant" data-message-id="${id}"><div data-testid="bubble-wrap-host">${html}</div></div></div>`;
const thumb = (name, file) => `<div data-attachment-thumb role="button" tabindex="0" aria-label="Open preview for ${name}"><img alt="${name}" src="${F}${file}"></div>`;
function page(rows, url) {
  const html = `<!doctype html><body><div data-testid="message-list">${rows.join("")}</div></body>`;
  const dom = new JSDOM(html, { url: url || "https://hark.com/project/11111111-aaaa-4bbb-8ccc-000000000001", runScripts: "outside-only" });
  dom.window.chrome = { runtime: { getManifest: () => ({ version: "1.0.32" }), sendMessage: () => {}, onMessage: { addListener() {} } } };
  dom.window.eval(src);
  return dom.window;
}
const out = [];
const ok = (n, c, e) => out.push(`${c ? "PASS" : "FAIL"} ${n} :: ${JSON.stringify(e).slice(0, 400)}`);

// no Get Cover prompt in the chat -> no cover field
let w = page([user("u1", "hi"), hark("a1", `<div data-testid="message-text"><p>Hello</p></div>`)]);
ok("no Get Cover prompt -> no cover", !("cover" in w.__harkDetect()), Object.keys(w.__harkDetect()));

// prompt sent, Hark still working -> cover with no reply yet
w = page([user("u1", "older"), hark("a1", `<div data-testid="message-text"><p>old</p></div>`), user("u2", P)]);
let c = w.__harkDetect().cover;
ok("prompt is last: cover bound to the user message, nothing yet", c && c.afterUser === "u2" && c.ids.length === 0 && c.text === "" && c.images.length === 0, c);

// v1.0.33 reply: text + Cover image only
w = page([user("u2", P), hark("a1", `<div data-testid="message-text"><p>Title: Fast Cover</p><p>Maqsad: a b.</p><p>Abhi: c d.</p></div>` + thumb("Cover.png", "fast"))]);
c = w.__harkDetect().cover;
ok("new prompt (v1.0.33): reply = text + the one Cover image", c && c.afterUser === "u2" && c.text.includes("Fast Cover") && c.images.length === 1 && c.images[0].name === "Cover.png", c);

// OLD (v1.0.32) prompt: full reply over 3 Hark entries: text, Cover image, Current UI image; avatar / icons ignored
// (content.js reports every Hark file; the Manager ignores the Current UI one)
w = page([
  user("u1", "older"), hark("a0", `<div data-testid="message-text"><p>old reply</p></div>${thumb("old_cover.png", "old")}`),
  user("u2", P_OLD),
  hark("a1", `<img src="https://auth.hark.com/api/avatars/abc" alt=""><div data-testid="message-text"><p>**Title:** YouTube Workflow</p>\n<p>Videos ki production ek jagah.</p>\n<p>Tabs chal rahe hain.</p></div>`),
  hark("a2", thumb("Cover.png", "c0ver") + `<img src="https://hark.com/connector-icons/google.svg">`),
  hark("a3", `<div data-testid="message-text"><p>Current UI:</p></div>` + thumb("Current UI.png", "cur-ui")),
]);
c = w.__harkDetect().cover;
ok("reply entries after OUR prompt only (old reply / old image never taken)", c.afterUser === "u2" && JSON.stringify(c.ids) === '["a1","a2","a3"]' && c.lastId === "a3", c.ids);
ok("text of every Hark entry, in order", c.text.includes("YouTube Workflow") && c.text.includes("Tabs chal rahe hain.") && c.text.indexOf("Title") < c.text.indexOf("Current UI:"), c.text);
ok("images: Hark files only, by file name, absolute hark.com URLs", c.images.length === 2 && c.images[0].name === "Cover.png" && c.images[0].src === "https://hark.com" + F + "c0ver"
   && c.images[1].name === "Current UI.png", c.images);

// the user's own attachment on the prompt message is not part of Hark's reply
w = page([user("u2", P, thumb("my_photo.webp", "mine")), hark("a1", `<div data-testid="message-text"><p>Title: X</p></div>` + thumb("cover.png", "cv"))]);
c = w.__harkDetect().cover;
ok("the user's own attachment is never taken as the cover", c.images.length === 1 && c.images[0].name === "cover.png", c.images);

// a later user message ends the reply; Get Cover asked again -> the newest prompt wins
w = page([user("u2", P), hark("a1", thumb("Cover.png", "first")), user("u3", "thanks"), hark("a2", `<div data-testid="message-text"><p>np</p></div>`)]);
c = w.__harkDetect().cover;
ok("reply stops at the next user message", JSON.stringify(c.ids) === '["a1"]' && c.images[0].src.endsWith("first"), c);
w = page([user("u2", P), hark("a1", thumb("Cover.png", "first")), user("u4", P), hark("a2", thumb("Cover.png", "second"))]);
c = w.__harkDetect().cover;
ok("asked again: the newest prompt's reply", c.afterUser === "u4" && c.images.length === 1 && c.images[0].src.endsWith("second"), c);

// queued while busy: Hark's answer quotes the prompt
w = page([user("u1", "make a video"), user("u2", P),
  `<div data-row-slot><div data-entry-kind="message" data-message-id="a9"><div data-testid="reply-chain"><div data-reply-parent role="button"><div data-testid="message-text"><span>${P}</span></div></div></div><div data-testid="bubble-wrap-host"><div data-testid="message-text"><p>Title: Queued One</p></div>${thumb("Cover.png", "q")}</div></div></div>`]);
c = w.__harkDetect().cover;
ok("queued prompt: the reply that quotes it (quoted text not in the reply text)", c && c.quoted === true && c.ids[0] === "a9" && c.text === "Title: Queued One" && c.images[0].src.endsWith("/q"), c);

// a file chip without a picture is listed by name (no src: the Manager cannot download it)
w = page([user("u2", P), hark("a1", `<button type="button" data-attachment-file aria-label="Open preview for Current UI.pdf"><span>Current UI.pdf</span></button>`)]);
c = w.__harkDetect().cover;
ok("file chip: name only", c.images.length === 1 && c.images[0].name === "Current UI.pdf" && c.images[0].src === "", c.images);

// lastReply (Get Note) still works next to it
w = page([user("u2", P), hark("a1", `<div data-testid="message-text"><p>Title: X</p></div>`)]);
const st = w.__harkDetect();
ok("Get Note lastReply unchanged", st.lastReply && st.lastReply.afterUser === "u2" && st.lastReply.id === "a1", st.lastReply);

console.log(out.join("\n"));
const fails = out.filter(x => x.startsWith("FAIL")).length;
console.log(`SUMMARY content_cover PASS=${out.length - fails} FAIL=${fails}`);
process.exit(fails ? 1 : 0);
