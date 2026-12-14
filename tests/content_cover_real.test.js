// node tests/content_cover_real.test.js  (needs: npm i jsdom@24) -- v1.0.32 fix check on REAL Hark Get Cover replies:
// content.js `cover` on the saved DOM of two real replies (tests/fixtures/cover_real_T1.json: everything inline in one
// paragraph; cover_real_T2.json: title on its own line), and sw.js fileUrlAllowed on the real artifact URL. No Hark send.
// v1.0.33: these are replies to the OLD prompt (they still say "Current UI unavailable"); content.js reads them
// unchanged and test_cover_parse.py checks that the Manager ignores the Current UI part.
const { JSDOM } = require("jsdom");
const fs = require("fs");
const path = require("path");
const ROOT = path.join(__dirname, "..");
const src = fs.readFileSync(path.join(ROOT, "extension", "content.js"), "utf8");
const sw = fs.readFileSync(path.join(ROOT, "extension", "sw.js"), "utf8");
const out = [];
const ok = (n, c, e) => out.push(`${c ? "PASS" : "FAIL"} ${n} :: ${JSON.stringify(e).slice(0, 400)}`);
const U = "https://hark.com/api/files/6359ccf8-a6e4-44e4-a54a-b3d0079bc473/artifact?key=sessions%2F6359ccf8-a6e4-44e4-a54a-b3d0079bc473%2Fuploads%2Fa8f3d99e-5f6%2FCover.png";
const EXPECT = {
  T1: "Hark Setup aur Upload Testing. Maqsad: Hark ko roz marra zindagi aasaan banane ke liye set up karna. Abhi phone se voice notes aur photos ki testing chal rahi hai. Current UI unavailable.\n\nCover",
  T2: "Hark Setup aur Upload Testing\nMaqsad: Hark ko roz marra zindagi aasaan banane ke liye set up karna.\nAbhi: phone se voice notes aur photos ki testing chal rahi hai.\nCurrent UI unavailable\n\nCover",
};
for (const k of ["T1", "T2"]) {
  const fx = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", `cover_real_${k}.json`), "utf8"));
  const html = `<!doctype html><body><div data-testid="message-list">${fx.entries.join("")}</div></body>`;
  const dom = new JSDOM(html, { url: fx.url || "https://hark.com/chat", runScripts: "outside-only" });
  dom.window.chrome = { runtime: { getManifest: () => ({ version: "1.0.32" }), sendMessage: () => {}, onMessage: { addListener() {} } } };
  dom.window.eval(src);
  const c = dom.window.__harkDetect().cover;
  ok(`real ${k}: reply found after the Get Cover prompt`, c && c.ids.length >= 1 && !!c.afterUser, c && { ids: c.ids, afterUser: c.afterUser });
  ok(`real ${k}: reply text read exactly (what test_cover_parse.py parses)`, c && c.text.replace(/\s+$/,"") === EXPECT[k], c && c.text);
  const img = c && c.images.find(i => i.name === "Cover.png");
  ok(`real ${k}: Cover.png attachment read with its absolute artifact URL`, img && img.src === U, c && c.images);
}
// sw.js fileUrlAllowed (strict same-origin allowlist), taken from the real sw.js source
const a = sw.indexOf("const FILE_UUID"), b = sw.indexOf("async function fetchFile");
const fileUrlAllowed = new Function(sw.slice(a, b) + "\nreturn fileUrlAllowed;")();
const allowed = [U, "https://hark.com/api/files/c0ffee00-0000-4000-8000-000000000001/00000001-aaaa-4bbb-8ccc-000000000001", "https://hark.com/api/files/a/1"];
const refused = ["http://hark.com/api/files/a/1", "https://evil.com/api/files/a/1", "https://hark.com.evil.com/api/files/a/1",
  "https://auth.hark.com/api/files/a/1", "https://hark.com:444/api/files/a/1", "https://u@hark.com/api/files/a/1",
  U.replace("/artifact?", "/other?"), U + "&x=1", U + "#f", "https://hark.com/api/files/not-a-uuid/artifact?key=a",
  U.replace("key=", "key=..%2F"), "https://hark.com/api/files/a/../../x", "https://hark.com/api/billing/summary",
  "https://hark.com/api/files/6359ccf8-a6e4-44e4-a54a-b3d0079bc473/artifact?key=", "https://hark.com/api/files/a/1?x=1"];
ok("sw.js allowlist accepts the real artifact URL + plain /api/files/<a>/<b>", allowed.every(fileUrlAllowed), allowed.map(fileUrlAllowed));
const bad = refused.filter(fileUrlAllowed);
ok("sw.js allowlist refuses other schemes / hosts / ports / paths / extra params / traversal", bad.length === 0, bad);

// sw.js fetchFile: the Hark tab goes first (same origin); the service worker fetch only when no tab gives the file
(async () => {
  const fa = sw.indexOf("const FILE_MAX"), fb = sw.indexOf("// VPN status of THIS profile");
  async function run(tabResults, swOk) {
    const calls = [], reports = [];
    const env = {
      chrome: { tabs: { query: async () => tabResults.map((_, i) => ({ id: i + 1, url: "https://hark.com/chat", active: i === 0 })) },
                scripting: { executeScript: async ({ target }) => { calls.push("tab" + target.tabId); const r = tabResults[target.tabId - 1];
                  if (r === "throw") throw new Error("no access"); return [{ result: r }]; } } },
      fetch: async () => { calls.push("sw"); if (!swOk) throw new Error("hang"); return { ok: true, status: 200, headers: { get: () => "image/png" }, arrayBuffer: async () => new Uint8Array([137, 80, 78, 71]).buffer }; },
      postReport: async b => reports.push(b.file_result), baseBody: async () => ({}),
    };
    const f = new Function("chrome", "fetch", "postReport", "baseBody", "btoa", sw.slice(fa, fb) + "\nreturn fetchFile;")(env.chrome, env.fetch, env.postReport, env.baseBody, x => Buffer.from(x, "binary").toString("base64"));
    await f({ id: "f1", url: U });
    return { calls, rep: reports[0] };
  }
  const good = { ok: true, status: 200, mime: "image/png", bytes: 4, b64: "iVBORw==" };
  let r = await run([good], true);
  ok("fetchFile: Hark tab first, no service worker fetch when the tab gives the file", r.calls.join() === "tab1" && r.rep.ok && r.rep.via === "tab", r);
  r = await run([{ ok: false, status: 0, err: "Failed to fetch" }], true);
  ok("fetchFile: tab fails -> service worker fallback gives the file", r.calls.join() === "tab1,sw" && r.rep.ok && r.rep.via === "sw", r);
  r = await run(["throw"], false);
  ok("fetchFile: tab + service worker both fail -> one clear reason with both errors", !r.rep.ok && /tab: no access/.test(r.rep.err) && /sw: hang/.test(r.rep.err), r.rep);
  r = await run([], true);
  ok("fetchFile: no Hark tab open -> service worker fetch", r.calls.join() === "sw" && r.rep.ok && r.rep.via === "sw", r);
  // hbmComposerProbe: a chat stuck at readyState 'interactive' (an image that never finishes) is ready after 15 s
  const pa = sw.indexOf("function hbmComposerProbe"), pb = sw.indexOf("async function baseBody");
  function probe(rs, nowMs) {
    const d = new JSDOM(`<!doctype html><body><div data-testid="message-list"></div><textarea data-testid="chat-input"></textarea></body>`, { url: "https://hark.com/chat", runScripts: "outside-only", pretendToBeVisual: true });
    Object.defineProperty(d.window.document, "readyState", { get: () => rs });
    d.window.HTMLElement.prototype.getBoundingClientRect = () => ({ width: 300, height: 40 });
    d.window.performance.now = () => nowMs;
    return d.window.eval("(" + sw.slice(pa, pb) + ")()");
  }
  ok("composer probe: 'complete' -> ready", probe("complete", 1000).ready === true, probe("complete", 1000));
  ok("composer probe: stuck 'interactive' under 15 s -> not ready yet", probe("interactive", 5000).ready === false, probe("interactive", 5000));
  ok("composer probe: stuck 'interactive' after 15 s with the chat list -> ready", probe("interactive", 16000).ready === true, probe("interactive", 16000));
  ok("composer probe: 'loading' -> never ready", probe("loading", 60000).ready === false, probe("loading", 60000));
  console.log(out.join("\n"));
  const f = out.filter(x => x.startsWith("FAIL")).length;
  console.log(`SUMMARY content_cover_real PASS=${out.length - f} FAIL=${f}`);
  process.exit(f ? 1 : 0);
})();
