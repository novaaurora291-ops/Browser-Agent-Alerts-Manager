// Hark Browser Manager Bridge - content script on hark.com (runs in background tabs too)
(function () {
  const HBM_VER = chrome.runtime.getManifest().version;
  if (window.__hbmLoaded === HBM_VER) return; window.__hbmLoaded = HBM_VER;
  function compact(el, depth) {
    if (!el || depth > 14) return null;
    const o = { t: el.tagName.toLowerCase() };
    if (el.id) o.id = el.id;
    const cls = (el.getAttribute("class") || "").trim(); if (cls) o.c = cls.slice(0, 120);
    for (const a of el.getAttributeNames()) if (a.startsWith("data-") || a.startsWith("aria-") || a === "role") o[a] = (el.getAttribute(a) || "").slice(0, 80);
    const kids = Array.from(el.children);
    if (!kids.length) { const tx = (el.textContent || "").trim(); if (tx) o.x = tx.slice(0, 160); }
    else o.k = kids.slice(-25).map(k => compact(k, depth + 1)).filter(Boolean);
    return o;
  }
  function txt(el) { return (el ? (el.innerText || el.textContent || "") : "").replace(/\s+\n/g, "\n").trim(); }
  function isUser(e) {
    const kind = (e.getAttribute("data-entry-kind") || "") + " " + (e.getAttribute("data-role") || "");
    if (/user|human|outgoing|self|me\b/i.test(kind)) return true;
    if (/assistant|agent|bot|hark/i.test(kind)) return false;
    if (e.querySelector("[data-testid=bubble-wrap-host]")) return false;
    // Hark's document / summary cards (an essay, a report) are Hark's, not the user's
    if (e.querySelector("[data-testid=summary-card], [data-artifact-card], [data-testid=reply-chain]") || e.querySelector("[data-rich-entry]") || e.hasAttribute("data-rich-entry")) return false;
    // an entry with plain text and no assistant bubble is the user's own (also while it is still sending)
    if (!e.querySelector("[data-testid=bubble-wrap-host], button, input, form") && txt(e)) return true;
    return !!e.querySelector("[data-testid=message-text] > span:not([aria-hidden])");
  }
  // a Hark answer to a QUEUED message (sent while it was busy) quotes that message above the answer
  function quotedText(e) {
    const q = e.querySelector("[data-reply-parent] [data-testid=message-text]");
    return q ? txt(q) : "";
  }
  function replyText(e) {
    const c = e.cloneNode(true);
    c.querySelectorAll("[data-reply-parent]").forEach(x => x.remove());
    const m = c.querySelector("[data-testid=message-text]") || c;
    return (m.textContent || "").replace(/\s+\n/g, "\n").trim();
  }
  function isBrief(e) {
    const row = e.closest("[data-row-slot]");
    const div = row && row.querySelector("[data-row-divider]");
    return !!(div && /brief/i.test(div.textContent || ""));
  }
  function convTitle() {
    const p = location.pathname;
    if (!p.startsWith("/project/")) return "Chat";
    const cur = document.querySelector("[data-testid=projects-panel] [aria-current], [data-testid=projects-panel] [aria-selected=true], [data-testid=projects-panel] [data-active=true]");
    if (cur && txt(cur)) return txt(cur).split("\n")[0].slice(0, 80);
    const h = document.querySelector("[data-testid=chat-column] h1, [data-testid=project-title], header h1");
    if (h && txt(h)) return txt(h).slice(0, 80);
    return "Project " + p.split("/")[2].slice(0, 8);
  }
  // ---- live run state (what Hark itself shows) ----
  const IDLE_PHASE = /^(done|idle|complete|completed|finished|stopped|error)$/i;
  const OFFER = /^(want me to|would you like|would a |would an |shall i|should i also|do you want me to|if you('d| would) like|i can also)/i;
  function projectId() { const m = location.pathname.match(/^\/project\/([0-9a-f-]{8,})/i); return m ? m[1] : ""; }
  function convKey() { const id = projectId(); return id ? "project:" + id : (location.pathname.startsWith("/chat") || location.pathname === "/" ? "chat" : location.pathname); }
  function runningProjects() {
    const out = [];
    document.querySelectorAll("[data-project-id]").forEach(el => {
      if (/(^|\n)\s*(Working|Waiting for your task to finish)\s*($|\n)/i.test(txt(el))) out.push(el.getAttribute("data-project-id"));
    });
    return out;
  }
  // the projects this Hark account shows in its sidebar (id + title), so the Manager can offer exact project URLs
  function projectList() {
    const out = [], seen = {};
    document.querySelectorAll("[data-project-id]").forEach(el => {
      const id = el.getAttribute("data-project-id");
      if (!id || seen[id] || out.length >= 40) return;
      seen[id] = 1;
      out.push({ id, title: (txt(el).split("\n")[0] || "").slice(0, 60) });
    });
    return out;
  }
  function shown(el) {
    if (!el || !el.isConnected) return false;
    for (let a = el, i = 0; a && i < 6; a = a.parentElement, i++) {
      const cs = getComputedStyle(a);
      if (cs.display === "none" || cs.visibility === "hidden" || parseFloat(cs.opacity) === 0) return false;
    }
    return true;
  }
  // what Hark itself shows RIGHT NOW for a running task (whole page, not old messages)
  function liveRun() {
    const reasons = [];
    document.querySelectorAll("[data-testid=live-run-pill], [data-testid=run-narration]").forEach(el => {
      const ph = el.getAttribute("data-phase") || (el.querySelector("[data-phase]") || el).getAttribute("data-phase") || "";
      if (IDLE_PHASE.test(ph) || !shown(el)) return;
      reasons.push("pill:" + (ph || "run") + ":" + txt(el).slice(0, 40));
    });
    // "Waiting for your task to finish" chip
    const w = document.evaluate("//*[normalize-space(text())='Waiting for your task to finish']", document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue;
    if (w && shown(w)) reasons.push("waiting-task");
    // composer Stop button only exists while a run is going
    const stop = Array.from(document.querySelectorAll("button[aria-label]")).find(b => /^stop( generating| run| task)?$/i.test(b.getAttribute("aria-label")) && shown(b));
    if (stop) reasons.push("stop-button");
    const pid = projectId();
    if (pid && runningProjects().includes(pid)) reasons.push("badge");
    return Array.from(new Set(reasons));
  }
  window.__harkDetect = function () {
    const list = document.querySelector("[data-testid=message-list]");
    const base = { pending: false, working: false, convTitle: convTitle(), convKey: convKey(), hasList: !!list, running: runningProjects(), projects: projectList() };
    if (!list) return base;
    const entries = Array.from(list.querySelectorAll("[data-entry-kind]")).filter(e => !e.parentElement.closest("[data-entry-kind]"));
    const why = liveRun();
    base.workWhy = why;
    // the user's own messages in this chat (newest last): the Manager checks a one-time message (setup 'Hi')
    // against all of them, not only the latest, before it would ever send it
    base.userTexts = entries.filter(isUser).slice(-40).map(u => txt(u).slice(0, 80));
    // Hark's answers that quote the message they answer (queued while busy): [{id, quote, text}]
    base.quoted = entries.filter(x => !isUser(x) && quotedText(x)).slice(-10).map(x => ({
      id: x.getAttribute("data-message-id") || "", quote: quotedText(x).slice(0, 400), text: replyText(x).slice(0, 400) }));
    if (!entries.length) return Object.assign(base, { working: why.length > 0 });
    // assistant messages the user has already replied after (used to mark alerts Resolved)
    const answered = [];
    let seenUser = false;
    for (let i = entries.length - 1; i >= 0 && answered.length < 12; i--) {
      if (isUser(entries[i])) { seenUser = true; continue; }
      if (seenUser) { const id = entries[i].getAttribute("data-message-id"); if (id) answered.push(id); }
    }
    base.answered = answered;
    // Get Note: Hark's reply to the user's LATEST message (id + text), and which user message it answers, so the
    // Manager saves only the fresh reply to its own prompt (never an older answer)
    try {
      let ui = -1;
      for (let i = entries.length - 1; i >= 0; i--) if (isUser(entries[i])) { ui = i; break; }
      if (ui >= 0) {
        const u = entries[ui];
        const after = entries.slice(ui + 1).filter(x => !isBrief(x));
        const r = after.length ? after[after.length - 1] : null;
        base.lastReply = {
          afterUser: u.getAttribute("data-message-id") || u.getAttribute("data-entry-id") || "",
          afterUserText: txt(u).slice(0, 300),
          id: r ? (r.getAttribute("data-message-id") || r.getAttribute("data-entry-id") || "") : "",
          text: r ? (quotedText(r) ? replyText(r) : txt(r.querySelector("[data-testid=message-text]") || r)).slice(0, 400) : ""
        };
      }
    } catch (e) {}
    const last = entries[entries.length - 1];
    base.lastId = last.getAttribute("data-message-id") || "";
    if (isUser(last)) return Object.assign(base, { working: true, workWhy: why.concat("user-last") });
    if (why.length) return Object.assign(base, { working: true });
    // Hark is idle: only its LAST real message (after the user's latest message) can be waiting on the user
    let e = null;
    for (let i = entries.length - 1; i >= 0 && !isUser(entries[i]); i--) {
      if (isBrief(entries[i])) continue;
      e = entries[i]; break;
    }
    if (!e) return base;
    const t = txt(e.querySelector("[data-testid=message-text]") || e);
    const hasForm = !!e.querySelector("input:not([type=hidden]), textarea, button[aria-label*=pprove i], form");
    const paras = Array.from(e.querySelectorAll("p, li")).map(txt).filter(Boolean);
    const qs = paras.filter(x => x.includes("?") || x.includes("\u061F"));
    if (!qs.length && !hasForm && !(t.includes("?") || t.includes("\u061F"))) return base;
    let q = qs.pop() || t;
    // the question sentence itself (last sentence ending in ?)
    const sent = q.split(/(?<=[.!\u06D4])\s+/).filter(x => /[?\u061F]/.test(x)).pop() || q;
    const optional = !hasForm && OFFER.test(sent.trim());
    return Object.assign(base, { pending: !optional, optional, qid: e.getAttribute("data-message-id") || e.getAttribute("data-entry-id") || ("h" + t.length + t.slice(0, 40)), question: q.slice(0, 600), full: t.slice(0, 1200) });
  };
  let seenQ = "", seenAt = 0;
  function detect() {
    const st = window.__harkDetect ? window.__harkDetect() : { pending: false };
    if (st.pending) {
      if (st.qid !== seenQ) { seenQ = st.qid; seenAt = Date.now(); }
      if (Date.now() - seenAt < 6000) { st.pending = false; st.settling = true; }
    } else { seenQ = ""; }
    try {
      const l = document.querySelector("[data-testid=message-list]");
      if (l) st.kinds = Array.from(l.querySelectorAll("[data-entry-kind]")).slice(-3).map(e => e.getAttribute("data-entry-kind"));
    } catch (e) {}
    return st;
  }
  let last = "";
  function tick(force) {
    let st;
    try { st = detect(); } catch (e) { st = { pending: false, err: String(e) }; }
    st.url = location.href.split("#")[0];
    st.title = document.title;
    const key = JSON.stringify(st);
    if (!force && key === last && (Date.now() - (window.__hbmSent || 0)) < 4000) return; // changes at once, heartbeat every ~4s
    window.__hbmSent = Date.now();
    last = key;
    try { if (window.__hbmLoaded !== HBM_VER) return; chrome.runtime.sendMessage({ type: "hark_state", state: st }); } catch (e) {}
  }
  // ---- Safe Dispatch: type one prompt into THIS tab's empty composer and confirm a new user message appears ----
  const norm = s => (s || "").replace(/\s+/g, " ").trim();
  function composer() {
    return document.querySelector("textarea[data-testid=chat-input]") ||
      Array.from(document.querySelectorAll("textarea, [contenteditable=true], [role=textbox]")).find(e => shown(e) && e.getBoundingClientRect().width > 80);
  }
  function edValue(ed) { return ed ? (ed.tagName === "TEXTAREA" ? ed.value : (ed.innerText || "")) : ""; }
  function userEntries() {
    const list = document.querySelector("[data-testid=message-list]");
    if (!list) return [];
    return Array.from(list.querySelectorAll("[data-entry-kind]")).filter(e => !e.parentElement.closest("[data-entry-kind]") && isUser(e));
  }
  function setValue(ed, text) {
    ed.focus();
    if (ed.tagName === "TEXTAREA") {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set;
      setter.call(ed, text); ed.dispatchEvent(new Event("input", { bubbles: true }));
    } else {
      document.execCommand("selectAll", false, null);
      document.execCommand("insertText", false, text);
    }
  }
  const wait = ms => new Promise(r => setTimeout(r, ms));
  window.__hbmSentIds = window.__hbmSentIds || {};
  async function hbmSend(msg) {
    if (!msg.dispatch_id) return { status: "blocked", reason: "no dispatch ID" };
    if (window.__hbmSentIds[msg.dispatch_id]) return { status: "duplicate", reason: "already sent in this tab" };
    if (location.href.split("#")[0] !== msg.url) return { status: "blocked", reason: "Tab URL changed" };
    if (/sign-?in|login/i.test(location.pathname)) return { status: "blocked", reason: "Not signed in" };
    const ed = composer();
    if (!ed || !shown(ed)) return { status: "blocked", reason: "Composer not found" };
    if (ed.disabled || ed.readOnly || ed.getAttribute("aria-disabled") === "true") return { status: "blocked", reason: "Composer not ready" };
    // our own text left in the composer by an earlier try that did not go out is the same message: send it
    const leftover = norm(edValue(ed));
    if (leftover && leftover !== norm(msg.text)) return { status: "blocked", reason: "Composer not empty" };
    // Get Note never interrupts running work: Hark queues / answers it after, so a busy agent does not block it
    if (liveRun().length && !msg.allow_busy) return { status: "blocked", reason: "Agent running" };
    window.__hbmSentIds[msg.dispatch_id] = Date.now();
    const before = userEntries();
    const beforeIds = new Set(before.map(e => e.getAttribute("data-message-id") || e.getAttribute("data-entry-id") || ""));
    const nBefore = before.length;
    setValue(ed, msg.text);
    await wait(350);
    if (norm(edValue(ed)) !== norm(msg.text)) { setValue(ed, ""); return { status: "blocked", reason: "Text insert failed (composer cleared)" }; }
    if (location.href.split("#")[0] !== msg.url) { setValue(ed, ""); return { status: "blocked", reason: "Tab URL changed" }; }
    let btn = null;
    for (let i = 0; i < 20 && !btn; i++) {
      // the send button of THIS composer (its form, or the closest box around it), never another "Send" on the page
      let scope = ed.closest("form");
      for (let a = ed.parentElement, k = 0; !scope && a && k < 6; a = a.parentElement, k++) if (a.querySelector("button[aria-label]")) scope = a;
      btn = Array.from((scope || document).querySelectorAll("button[aria-label]")).find(b => /^send\b/i.test(b.getAttribute("aria-label") || "") && !b.disabled && shown(b));
      if (!btn) await wait(100);
    }
    let via = "button";
    const press = () => {
      if (btn && btn.isConnected) btn.click();
      else { via = "enter"; ed.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true })); }
    };
    press();
    let presses = 1;
    // confirmed only when a NEW user message with this text shows in the conversation
    // the WHOLE prompt must be in the new message (markdown/whitespace ignored): two workers of the same project
    // send prompts that differ only in their worktree line, so a prefix/suffix match is not enough
    const canon = s => (s || "").toLowerCase().replace(/[\s*_`#>\[\]\\|~-]/g, "");
    const want = canon(msg.text);
    for (let i = 0; i < 60; i++) {
      await wait(500);
      // the page took no notice (e.g. it was still hydrating): our text is still in the composer and nothing new in
      // the chat. Put the text in again (so the page's own state has it) and press Send again: still ONE message,
      // because a message that went out clears the composer.
      if (i > 0 && i % 6 === 0 && presses < 4 && norm(edValue(ed)) === norm(msg.text) && !userEntries().some(e => {
            const id = e.getAttribute("data-message-id") || e.getAttribute("data-entry-id") || ""; return id && !beforeIds.has(id); })) {
        setValue(ed, ""); await wait(150); setValue(ed, msg.text); await wait(300);
        let scope = ed.closest("form");
        for (let a = ed.parentElement, k = 0; !scope && a && k < 6; a = a.parentElement, k++) if (a.querySelector("button[aria-label]")) scope = a;
        btn = Array.from((scope || document).querySelectorAll("button[aria-label]")).find(b => /^send\b/i.test(b.getAttribute("aria-label") || "") && !b.disabled && shown(b)) || btn;
        press(); presses++;
      }
      const now = userEntries();
      // a long chat is virtualised: old entries leave the DOM as new ones arrive, so the COUNT can stay the same.
      // A new message is one whose ID was not there before (or, for entries without an ID, a grown list).
      const fresh = now.filter(e => { const id = e.getAttribute("data-message-id") || e.getAttribute("data-entry-id") || ""; return id ? !beforeIds.has(id) : now.length > nBefore; });
      if (!fresh.length) continue;
      const hit = fresh.slice().reverse().find(e => canon(txt(e)).includes(want));
      if (hit) return { status: "sent", reason: "new user message confirmed", via, msgId: hit.getAttribute("data-message-id") || "" };
    }
    return { status: "unconfirmed", reason: "sent, but no new user message seen in 30 s", via };
  }
  chrome.runtime.onMessage.addListener((msg, _s, send) => {
    if (msg && msg.type === "rescan") { last = ""; tick(true); send({ ok: true }); return; }
    if (msg && msg.type === "hbm_send") { hbmSend(msg).then(send).catch(e => send({ status: "unconfirmed", reason: "error: " + e })); return true; }
    if (msg && msg.type === "dump") {
      const ids = {}; document.querySelectorAll("[data-testid]").forEach(e => { const k = e.getAttribute("data-testid"); ids[k] = (ids[k] || 0) + 1; });
      const ml = document.querySelector("[data-testid=message-list]");
      const rows = Array.from(document.querySelectorAll("[data-testid=message-list] [data-row-slot]")).slice(-4).map(r => {
        const b = r.querySelector("[data-testid=message-bubble]"); const rr = b ? b.getBoundingClientRect() : null;
        return { html: r.outerHTML.replace(/<path[^>]*>/g, "").slice(0, 2500), rect: rr ? [rr.left, rr.right, rr.width] : null, listW: document.querySelector("[data-testid=message-list]").getBoundingClientRect().width };
      });
      const tail = document.querySelector("[data-testid=message-list]");
      const marks = [];
      document.querySelectorAll("body *").forEach(e => {
        if (e.children.length) return;
        const t = (e.textContent || "").trim();
        if (t && t.length < 60 && /working|waiting|thinking|paused|needs|reply|running/i.test(t)) {
          let a = e; for (let i = 0; i < 4 && a.parentElement; i++) a = a.parentElement;
          marks.push({ t, html: a.outerHTML.replace(/<path[^>]*>/g, "").replace(/<svg.*?<\/svg>/gs, "").slice(0, 1500) });
        }
      });
      const side = document.querySelector("[data-testid=projects-panel]");
      const col = document.querySelector("[data-testid=chat-column]") || (ml && ml.parentElement && ml.parentElement.parentElement);
      send({ url: location.href, ids, rows, marks: marks.slice(0, 40), side: side ? side.outerHTML.replace(/<path[^>]*>/g, "").replace(/<svg.*?<\/svg>/gs, "").slice(0, 8000) : null,
             colTail: col ? Array.from(col.children).slice(-3).map(c => c.outerHTML.replace(/<path[^>]*>/g, "").replace(/<svg.*?<\/svg>/gs, "").slice(-3000)) : null, tailHtml: tail ? tail.outerHTML.slice(-3000) : "", text: document.body.innerText.slice(-3000), list: ml ? compact(ml, 0) : null,
             composer: Array.from(document.querySelectorAll("textarea, [contenteditable], [role=textbox]")).map(e => compact(e, 12)),
             buttons: Array.from(document.querySelectorAll("button")).map(b => b.getAttribute("aria-label") || b.textContent.trim().slice(0,30)) });
      return;
    }
    if (false) {
      const main = document.querySelector("main") || document.body;
      send({ url: location.href, text: document.body.innerText.slice(-4000), tree: compact(main, 0) });
    }
  });
  // ---- Running bot (v1.0.18): a small mint robot at the top right of the chat, left of the user avatar, ONLY while
  // this page's Hark agent is running (the same liveRun() check that guards Safe Dispatch / Get Note) and only when
  // the Manager shows this profile in its Live Multi-View (chrome.storage.local hbm_bot, set by the bridge command
  // "bot"). Fixed + pointer-events:none in its own shadow root: no layout shift, no clicks taken, the chat untouched.
  // CSS transform / opacity animation (compositor, low CPU), inline SVG, nothing fetched.
  const BOT_ID = "hbm-running-bot";
  let botEnabled = false, botHost = null, botShown = false, botPosT = 0;
  const botLoadT = Date.now();
  let botLast = { key: "", t: 0 };
  // running = what Get Note / Safe Dispatch treat as busy: liveRun() (Stop button, live-run pill, waiting chip, running
  // badge), the user's message still last (Hark has not answered yet), or Hark's last message still growing (streaming)
  function botReasons() {
    const r = liveRun();
    const list = document.querySelector("[data-testid=message-list]");
    if (!list) return r;
    const es = Array.from(list.querySelectorAll("[data-entry-kind]")).filter(e => !e.parentElement.closest("[data-entry-kind]"));
    if (!es.length) return r;
    const last = es[es.length - 1];
    if (isUser(last)) { r.push("user-last"); return r; }
    const key = (last.getAttribute("data-message-id") || last.getAttribute("data-entry-id") || "") + ":" + (last.textContent || "").length;
    if (key !== botLast.key) {
      if (botLast.key && Date.now() - botLoadT > 3000) botLast.t = Date.now();      // not the first render of the page
      botLast.key = key;
    }
    if (Date.now() - botLast.t < 900) r.push("streaming");     // ~1 s after the last token: idle
    return r;
  }
  const BOT_SVG = '<svg viewBox="0 0 64 64" width="44" height="44" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">' +
    '<g class="bob">' +
    '<line x1="32" y1="15" x2="32" y2="7" stroke="#3FC79E" stroke-width="2.4" stroke-linecap="round"/>' +
    '<circle class="ant" cx="32" cy="5.5" r="3.4" fill="#7CF5D2" stroke="#3FC79E" stroke-width="1.2"/>' +
    '<circle cx="11" cy="32" r="4" fill="#A8F0DA" stroke="#3FC79E" stroke-width="1.4"/>' +
    '<circle cx="53" cy="32" r="4" fill="#A8F0DA" stroke="#3FC79E" stroke-width="1.4"/>' +
    '<rect x="13" y="14" width="38" height="36" rx="18" fill="#EFFFF9" stroke="#3FC79E" stroke-width="2.2"/>' +
    '<rect x="18.5" y="24" width="27" height="14" rx="7" fill="#1E3A40"/>' +
    '<g class="eyes"><rect x="24" y="28" width="5" height="6" rx="2.5" fill="#7CF5D2"/><rect x="35" y="28" width="5" height="6" rx="2.5" fill="#7CF5D2"/></g>' +
    '<path d="M27 43.5 Q32 46.5 37 43.5" stroke="#3FC79E" stroke-width="1.8" fill="none" stroke-linecap="round"/>' +
    '</g>' +
    '<ellipse class="shadow" cx="32" cy="59" rx="11" ry="2.6" fill="#3FC79E" opacity=".28"/>' +
    '<path class="spark" d="M55 4 L56.6 8.4 L61 10 L56.6 11.6 L55 16 L53.4 11.6 L49 10 L53.4 8.4 Z" fill="#7CF5D2" stroke="#3FC79E" stroke-width=".8"/>' +
    '</svg>';
  const BOT_CSS = ":host{all:initial}" +
    "svg{display:block;overflow:visible}" +
    ".bob{animation:hbmBob 1.6s ease-in-out infinite alternate;transform-box:fill-box;transform-origin:center}" +
    ".shadow{animation:hbmShadow 1.6s ease-in-out infinite alternate;transform-box:fill-box;transform-origin:center}" +
    ".ant{animation:hbmBlink 1.2s ease-in-out infinite}" +
    ".spark{animation:hbmSpark 1.4s ease-in-out infinite;transform-box:fill-box;transform-origin:center}" +
    ".eyes{animation:hbmEyes 3.6s ease-in-out infinite;transform-box:fill-box;transform-origin:center}" +
    "@keyframes hbmBob{from{transform:translateY(1.5px)}to{transform:translateY(-2.5px)}}" +
    "@keyframes hbmShadow{from{transform:scaleX(1);opacity:.32}to{transform:scaleX(.8);opacity:.18}}" +
    "@keyframes hbmBlink{0%,100%{opacity:1}50%{opacity:.3}}" +
    "@keyframes hbmSpark{0%,100%{transform:scale(.55) rotate(0deg);opacity:.35}50%{transform:scale(1.1) rotate(20deg);opacity:1}}" +
    "@keyframes hbmEyes{0%,90%,100%{transform:scaleY(1)}94%{transform:scaleY(.15)}}";
  function botAvatar() {
    // the user avatar: the right-most small round control in the top bar of the page
    const W = window.innerWidth || document.documentElement.clientWidth || 0;
    let best = null;
    document.querySelectorAll("img, button, [role=button], a, [data-testid*=avatar i]").forEach(e => {
      if (botHost && botHost.contains(e)) return;
      const r = e.getBoundingClientRect();
      if (r.width < 18 || r.width > 64 || r.height < 18 || r.height > 64 || r.top > 90 || r.bottom <= 0 || r.right < W - 170) return;
      if (!best || r.right > best.right) best = r;
    });
    return best;
  }
  function botPlace() {
    if (!botHost) return;
    const W = window.innerWidth || document.documentElement.clientWidth || 0;
    const a = botAvatar();
    const top = a ? Math.max(2, Math.round(a.top + a.height / 2 - 24)) : 10;
    const right = a ? Math.max(4, Math.round(W - a.left + 6)) : 64;
    botHost.style.top = top + "px";
    botHost.style.right = right + "px";
    botPosT = Date.now();
  }
  function botMake() {
    if (botHost && botHost.isConnected) return botHost;
    botHost = document.getElementById(BOT_ID) || document.createElement("div");
    botHost.id = BOT_ID;
    botHost.setAttribute("aria-hidden", "true");
    botHost.style.cssText = "position:fixed;top:10px;right:64px;width:44px;height:48px;margin:0;padding:0;border:0;" +
      "pointer-events:none;z-index:2147483646;display:none;contain:layout style;background:transparent";
    if (!botHost.shadowRoot) {
      const sr = botHost.attachShadow({ mode: "open" });
      sr.innerHTML = "<style>" + BOT_CSS + "</style>" + BOT_SVG;
    }
    if (!botHost.isConnected) document.documentElement.appendChild(botHost);
    return botHost;
  }
  // the pure decision (unit tested): shown only when the Manager enabled it AND the agent is running on a signed-in page
  window.__hbmBotWant = function (enabled, reasons, path) {
    return !!enabled && Array.isArray(reasons) && reasons.length > 0 && !/sign-?in|login/i.test(path || "");
  };
  function botUpdate() {
    let reasons = [];
    try { reasons = botEnabled ? botReasons() : []; } catch (e) { reasons = []; }
    const want = window.__hbmBotWant(botEnabled, reasons, location.pathname);
    if (want) {
      botMake();
      if (!botShown || Date.now() - botPosT > 3000) botPlace();
      if (botHost.style.display !== "block") botHost.style.display = "block";
    } else if (botHost && botHost.style.display !== "none") {
      botHost.style.display = "none";
    }
    botShown = want;
    return want;
  }
  window.__hbmBot = function () {
    return { enabled: botEnabled, shown: botShown, host: !!(botHost && botHost.isConnected), reasons: botEnabled ? botReasons() : [] };
  };
  try {
    if (chrome.storage && chrome.storage.local) {
      chrome.storage.local.get("hbm_bot").then(v => { botEnabled = !!(v && v.hbm_bot); botUpdate(); }).catch(() => {});
      chrome.storage.onChanged.addListener((ch, area) => {
        if (area === "local" && ch.hbm_bot) { botEnabled = !!ch.hbm_bot.newValue; botUpdate(); }
      });
    }
  } catch (e) {}
  window.__hbmBotSet = function (on) { botEnabled = !!on; return botUpdate(); };     // test hook
  setInterval(() => { if (botEnabled || botShown) botUpdate(); }, 400);              // hidden within ~0.5 s after idle
  window.addEventListener("resize", () => { if (botShown) botPlace(); });
  setInterval(() => tick(false), 2000);
  let lastMut = 0;
  new MutationObserver(() => {
    const now = Date.now();
    if (now - lastMut > 700) { lastMut = now; tick(false); }  // run inline: timers are throttled in background tabs
    clearTimeout(window.__hbmT); window.__hbmT = setTimeout(() => tick(false), 800);
    if (botEnabled || botShown) { clearTimeout(window.__hbmBT); window.__hbmBT = setTimeout(botUpdate, 120); }
  })
    .observe(document.documentElement, { subtree: true, childList: true, characterData: true });
  tick(true);
})();
