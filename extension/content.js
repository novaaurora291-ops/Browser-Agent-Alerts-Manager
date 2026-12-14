// Hark Browser Manager Bridge - content script on hark.com (runs in background tabs too)
(function () {
  const HBM_VER = chrome.runtime.getManifest().version;
  // v1.0.24: one live instance per tab. When the Manager updates the bridge, Chrome reloads the extension and the
  // service worker injects the new content.js into the open Hark tabs, but the OLD script keeps running there
  // (orphaned: no extension APIs) and its shadow-DOM UI stays in the page. Older versions (<= 1.0.26) then reused
  // that old UI (no lock target, old click handlers -> Restart did nothing visible). Now: a same-version guard only
  // when that instance is still alive, older UI hosts are retired (emptied + renamed, never reused), a
  // "hbm-bridge-takeover" DOM event stops any older instance from 1.0.27 on, and an orphaned instance stops itself.
  const HBM_RT = chrome.runtime;
  const HBM_ID0 = (() => { try { return (HBM_RT && HBM_RT.id) || ""; } catch (e) { return ""; } })();
  const hbmAliveFn = () => { try { return !HBM_ID0 || !!(HBM_RT && HBM_RT.id); } catch (e) { return false; } };
  if (window.__hbmLoaded === HBM_VER && typeof window.__hbmAlive === "function" && window.__hbmAlive()) return;
  const HBM_INST = HBM_VER + ":" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
  window.__hbmLoaded = HBM_VER; window.__hbmAlive = hbmAliveFn; window.__hbmInst = HBM_INST;
  let hbmDead = false;
  const hbmTimers = [], hbmStops = [];
  const hbmEvery = (fn, ms) => { const id = setInterval(() => { if (!hbmDead) fn(); }, ms); hbmTimers.push(id); return id; };
  function hbmStop(why) {
    if (hbmDead) return;
    hbmDead = true;
    hbmTimers.forEach(clearInterval);
    hbmStops.forEach(f => { try { f(); } catch (e) {} });
    try { console.info("[hbm] content " + HBM_INST + " stopped: " + why); document.documentElement.setAttribute("data-hbm-stopped", HBM_INST + " " + why); } catch (e) {}
  }
  // UI hosts of any other instance (older ones never set data-inst): emptied and renamed, kept in the page so an old
  // orphaned script keeps holding its own (now empty, invisible) element instead of grabbing a new one by id
  const HBM_LEGACY_IDS = ["hbm-voice-note", "hbm-running-bot", "hbm-vnote", "hbm-runbot"];
  function hbmRetireHosts() {
    HBM_LEGACY_IDS.forEach(id => document.querySelectorAll("[id='" + id + "']").forEach(h => {
      if (h.getAttribute("data-inst") === HBM_INST) return;
      h.id = id + "-retired";
      try { if (h.shadowRoot) h.shadowRoot.innerHTML = ""; } catch (e) {}
      h.setAttribute("aria-hidden", "true");
      h.style.setProperty("pointer-events", "none", "important");
    }));
  }
  window.__hbmRetireHosts = hbmRetireHosts;
  document.dispatchEvent(new CustomEvent("hbm-bridge-takeover", { detail: HBM_INST }));
  document.addEventListener("hbm-bridge-takeover", e => { if (e.detail !== HBM_INST) hbmStop("newer bridge script took over"); });
  hbmRetireHosts();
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
  // ---- v1.0.32 Get Cover: Hark's reply to the latest Get Cover prompt in this chat (text + its file attachments) ----
  const COVER_START = "isi chat ke current project ka short title do";
  const idOf = e => e.getAttribute("data-message-id") || e.getAttribute("data-entry-id") || "";
  function isCoverPrompt(t) { return (t || "").replace(/\s+/g, " ").trim().toLowerCase().startsWith(COVER_START); }
  function coverText(e) {
    // every message text block of a Hark entry (not the quoted user message), line breaks kept
    const ms = Array.from(e.querySelectorAll("[data-testid=message-text]")).filter(m => !m.closest("[data-reply-parent]"));
    return ms.map(blockText).filter(Boolean).join("\n");
  }
  function blockText(m) {
    // v1.0.32 fix: the reply's line structure from the markup itself (<p>, <br>, list items), the same as innerText
    // gives on screen but also when innerText is not laid out (hidden / background tab), so a title on its own
    // <p> never runs into the next line
    const c = m.cloneNode(true);
    c.querySelectorAll("[aria-hidden=true], time, svg, button").forEach(x => x.remove());
    const w = c.ownerDocument.createTreeWalker(c, 4);
    for (let n = w.nextNode(); n; n = w.nextNode()) if (!n.parentElement || !n.parentElement.closest("pre, code")) n.nodeValue = n.nodeValue.replace(/\s+/g, " ");
    c.querySelectorAll("br").forEach(b => b.replaceWith("\n"));
    c.querySelectorAll("p, li, h1, h2, h3, h4, h5, h6, pre, blockquote, tr").forEach(b => b.append("\n"));
    const t = (c.textContent || "").replace(/[ \t]*\n[ \t]*/g, "\n").replace(/\n{3,}/g, "\n\n").trim();
    return t || txt(m);
  }
  function coverImages(e) {
    // Hark file attachments only (hark.com/api/files/...): avatars, icons and the quoted message are never taken
    const out = [], seen = {};
    e.querySelectorAll("img").forEach(i => {
      if (i.closest("[data-reply-parent]")) return;
      const src = (i.currentSrc || i.src || "").split("#")[0];
      if (!/^https:\/\/hark\.com\/api\/files\//.test(src) || seen[src]) return;
      seen[src] = 1;
      const host = i.closest("[data-attachment-thumb], [data-attachment-file], [aria-label]");
      const name = (i.getAttribute("alt") || (host ? (host.getAttribute("aria-label") || "").replace(/^open preview for\s*/i, "") : "") || "").trim();
      out.push({ name: name.slice(0, 120), src, w: i.naturalWidth || 0, h: i.naturalHeight || 0 });
    });
    e.querySelectorAll("[data-attachment-file]").forEach(b => {     // a file chip without a picture: name only
      if (b.closest("[data-reply-parent]") || b.querySelector("img")) return;
      const name = (b.getAttribute("aria-label") || "").replace(/^open preview for\s*/i, "").trim();
      if (name) out.push({ name: name.slice(0, 120), src: "", w: 0, h: 0 });
    });
    return out;
  }
  window.__hbmCoverReply = function (entries) {
    let ui = -1, quoted = false;
    for (let i = entries.length - 1; i >= 0; i--) {
      const e = entries[i];
      if (isUser(e)) { if (isCoverPrompt(txt(e))) { ui = i; break; } continue; }
      if (isCoverPrompt(quotedText(e))) { ui = i; quoted = true; break; }
    }
    if (ui < 0) return null;
    const reps = quoted ? [entries[ui]] : [];
    for (let i = ui + 1; i < entries.length; i++) {
      if (isUser(entries[i])) break;
      if (!isBrief(entries[i])) reps.push(entries[i]);
    }
    const ids = reps.map(idOf);
    return { afterUser: quoted ? "" : idOf(entries[ui]), quoted, ids, lastId: ids.length ? ids[ids.length - 1] : "",
             text: reps.map(coverText).filter(Boolean).join("\n\n").slice(0, 3000),
             images: [].concat(...reps.map(coverImages)).slice(0, 8) };
  };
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
    try { const cv = window.__hbmCoverReply(entries); if (cv) base.cover = cv; } catch (e) {}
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
    try { if (hbmDead) return; chrome.runtime.sendMessage({ type: "hark_state", state: st }); } catch (e) {}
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
    if (hbmDead) return;
    if (msg && msg.type === "hbm_ping") { send({ ver: HBM_VER, inst: HBM_INST }); return; }
    if (msg && msg.type === "rescan") { last = ""; tick(true); send({ ok: true }); return; }
    if (msg && msg.type === "hbm_send") { hbmSend(msg).then(send).catch(e => send({ status: "unconfirmed", reason: "error: " + e })); return true; }
    // v1.0.26 Phone Link: a voice note recorded on the user's phone for THIS profile + chat (the page reports the
    // result itself with voice_result.phone_vid; the answer here only says it was taken)
    if (msg && msg.type === "hbm_phone_msg") { pmPhone(msg).catch(e => vnPhoneResult(msg, { ok: false, msg: true, err: "Phone message failed: " + String((e && e.message) || e).slice(0, 100) })); send({ accepted: true, ver: HBM_VER }); return; }
    if (msg && msg.type === "hbm_phone_voice") { vnPhone(msg).catch(e => vnPhoneResult(msg, { ok: false, err: "Phone note failed: " + String((e && e.message) || e).slice(0, 100) })); send({ accepted: true, ver: HBM_VER }); return; }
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
  const BOT_ID = "hbm-runbot";          // v1.0.24 (was hbm-running-bot): an old orphaned script never finds this one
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
    hbmRetireHosts();                                 // never reuse another instance's element
    botHost = document.createElement("div");
    botHost.id = BOT_ID;
    botHost.setAttribute("data-inst", HBM_INST); botHost.setAttribute("data-ver", HBM_VER);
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
    if (hbmDead) return false;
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
  hbmEvery(() => { if (botEnabled || botShown) botUpdate(); }, 400);              // hidden within ~0.5 s after idle
  window.addEventListener("resize", () => { if (botShown && !hbmDead) botPlace(); });
  hbmStops.push(() => { if (botHost) botHost.remove(); botHost = null; botShown = false; });
  // ---- Voice notes (v1.0.22): a lime mic at the bottom right of the chat, above the "Message Hark" box, ONLY while
  // the Manager shows this profile as a Live Multi-View tile (the same hbm_bot flag as the running bot).
  // Hold = record (red mic, live waveform, timer, "Release to pause"); release = a Paused draft (nothing is sent);
  // hold again = resume the same audio + timer; Restart = clear the draft; the green paper-plane Send = attach the
  // draft as ONE .wav file to THIS chat's own message box ("+" file input), press Hark's Send, and confirm the new
  // message with that attachment appeared (Hark shows it as a file chip whose preview is a playable audio player).
  // v1.0.23: "Slide up to lock" - while holding, a lock target sits above the mic; dragging up into it (pointer capture,
  // so it works in a docked Cent tile) shows "Locked" and releasing there keeps recording hands-free, the mic turning
  // into a red Pause button; leaving the lock zone before the release = a normal release (pause). The Paused draft has a
  // local Play / Pause preview (left of the waveform) of the whole combined draft; it never sends anything and stops on
  // resume, Restart and Send. A locked recording can also be sent directly (it is paused first, then sent).
  // Drafts are auto-saved in the bridge extension's own storage for this profile (chrome.storage.local, unlimitedStorage,
  // one key per recorded part + a meta key, plus a "live" part every 5 s while recording), keyed by profile ID + chat
  // URL. A reload of that chat restores the draft as Paused (preview / hold to resume / Send); another chat never shows
  // it. Restart and a CONFIRMED send delete it; a failed send keeps it.
  // Recorded in the page (getUserMedia + Web Audio, 16 kHz mono 16-bit PCM WAV); the mic is released while paused.
  // The profile ID and chat (URL + conversation key) are captured on the FIRST hold of a draft and checked before
  // the send; a draft is sent at most once (send key = draft id + segment count, and a retry first looks in the chat).
  // v1.0.25: Send when Hark's message box already holds the user's attachment(s) and / or typed text = ADD the note
  // (.ogg Opus, WAV fallback) to that box next to them and do NOT press Hark's Send: the pill says "Attached - press
  // Send in Hark", the draft stays saved until the message with the file is seen in the chat (then Sent), ✕ takes it
  // out again (Paused), pressing Send twice never attaches twice (our file is found in the box by its name). An empty
  // box still auto-sends and confirms by message id as before.
  const VN_ID = "hbm-vnote", VN_RATE = 16000, VN_MAX_S = 300, VN_MIN_SEG = 0.3;
  // pure state machine (unit tested): idle | starting | recording | paused | sending | sent
  window.__hbmVoiceReduce = function (s0, ev) {
    const s = Object.assign({ st: "idle", draft: null, err: "", sentIds: [], sending: "", sent: null, locked: false, attached: null }, s0 || {});
    const n = Object.assign({}, s, { draft: s.draft ? Object.assign({}, s.draft) : null, sentIds: (s.sentIds || []).slice() });
    const t = ev && ev.t;
    if (t === "press") {
      if (s.st === "idle" || s.st === "sent") {
        n.draft = { id: ev.id || String(Date.now()), tag: ev.tag || "", url: ev.url || "", key: ev.key || "", title: ev.title || "", dur: 0, segs: 0 };
        n.st = "starting"; n.err = ""; n.sent = null; n.locked = false; n.restored = false; return n;
      }
      if (s.st === "paused" && s.draft) { n.st = "starting"; n.err = ""; n.locked = false; return n; }      // resume: same draft, same chat
      return s0 || s;
    }
    if (t === "started") { if (s.st !== "starting") return s0 || s; n.st = "recording"; return n; }
    // slide up to lock: "lock" while held inside the lock zone, "unlock" when the held pointer leaves it again
    if (t === "lock") { if ((s.st !== "starting" && s.st !== "recording") || s.locked) return s0 || s; n.locked = true; return n; }
    if (t === "unlock") { if (!s.locked || (s.st !== "starting" && s.st !== "recording")) return s0 || s; n.locked = false; return n; }
    // a mouse release in locked mode keeps recording; only "pause" (the red Pause button) or an unlocked release pauses
    if (t === "release" || t === "pause") {
      if (s.st !== "starting" && s.st !== "recording") return s0 || s;
      if (t === "release" && s.locked) return s0 || s;
      n.locked = false;
      const seg = s.st === "recording" ? Number(ev.seg) || 0 : 0;
      if (seg >= VN_MIN_SEG) { n.draft.dur = Math.round((n.draft.dur + seg) * 1000) / 1000; n.draft.segs += 1; }
      if (n.draft && n.draft.dur > 0) n.st = "paused"; else { n.st = "idle"; n.draft = null; }
      return n;
    }
    if (t === "mic_fail") {
      if (s.st !== "starting") return s0 || s;
      n.err = ev.err || "Microphone error"; n.locked = false;
      if (n.draft && n.draft.dur > 0) n.st = "paused"; else { n.st = "idle"; n.draft = null; }
      return n;
    }
    if (t === "restart") {
      if (s.st !== "paused" && s.st !== "sent" && s.st !== "idle") return s0 || s;
      n.st = "idle"; n.draft = null; n.err = ""; n.sending = ""; n.sent = null; n.locked = false; n.restored = false; return n;
    }
    if (t === "send") {
      if (s.st !== "paused" || !s.draft || !(s.draft.dur > 0)) return s0 || s;
      const key = s.draft.id + "." + s.draft.segs;
      if (n.sentIds.includes(key)) return s0 || s;            // this exact audio already went out
      n.st = "sending"; n.sending = key; n.err = ""; return n;
    }
    if (t === "send_ok") {
      if (s.st !== "sending" || ev.key !== s.sending) return s0 || s;
      n.sentIds.push(s.sending); n.sentIds = n.sentIds.slice(-50);
      n.sent = { dur: s.draft.dur, msgId: ev.msgId || "", name: ev.name || "", url: s.draft.url, tag: s.draft.tag, bytes: Number(ev.bytes) || 0, together: !!ev.together };
      n.st = "sent"; n.draft = null; n.sending = ""; n.err = ""; n.restored = false; return n;
    }
    if (t === "send_fail") {
      if (s.st !== "sending" || ev.key !== s.sending) return s0 || s;
      n.st = "paused"; n.sending = ""; n.err = ev.err || "Send failed"; return n;      // the draft stays for a retry
    }
    // v1.0.25: the message box already had an attachment or text -> the note was only ADDED to Hark's box (nothing posted).
    // The draft stays (and stays saved) until the message with that file is seen in the chat ("posted"); the user can
    // take it out again ("detach" -> Paused, same draft). The send key is remembered only once it was really posted.
    if (t === "attach_ok") {
      if (s.st !== "sending" || ev.key !== s.sending) return s0 || s;
      n.st = "attached"; n.attached = { key: s.sending, name: ev.name || "", bytes: Number(ev.bytes) || 0, at: ev.at || 0 }; n.sending = ""; n.err = ev.warn || ""; return n;
    }
    if (t === "attach_seen") {                                // our own file found in the box (reload / Hark kept the box)
      if (s.st !== "paused" || !s.draft || !ev.name) return s0 || s;
      n.st = "attached"; n.attached = { key: s.draft.id + "." + s.draft.segs, name: ev.name, bytes: Number(ev.bytes) || 0, at: 0 }; n.err = ""; return n;
    }
    if (t === "posted") {
      if (s.st !== "attached" || !s.attached || (ev.name && ev.name !== s.attached.name)) return s0 || s;
      n.sentIds.push(s.attached.key); n.sentIds = n.sentIds.slice(-50);
      n.sent = { dur: s.draft.dur, msgId: ev.msgId || "", name: s.attached.name, url: s.draft.url, tag: s.draft.tag, bytes: s.attached.bytes, together: true };
      n.st = "sent"; n.draft = null; n.attached = null; n.err = ""; n.restored = false; return n;
    }
    if (t === "detach") {
      if (s.st !== "attached") return s0 || s;
      n.st = "paused"; n.attached = null; n.err = ev.err || ""; return n;
    }
    if (t === "done") { if (s.st !== "sent") return s0 || s; n.st = "idle"; n.sent = null; return n; }
    // a saved draft of THIS chat comes back after a reload as Paused; "stash" hides a paused draft of another chat
    if (t === "restore") {
      if ((s.st !== "idle" && s.st !== "sent") || !ev.draft || !(ev.draft.dur > 0)) return s0 || s;
      n.st = "paused"; n.draft = Object.assign({}, ev.draft); n.err = ""; n.sent = null; n.locked = false; n.restored = true; return n;
    }
    if (t === "stash") { if (s.st !== "paused" && s.st !== "attached") return s0 || s; n.st = "idle"; n.draft = null; n.attached = null; n.err = ""; n.locked = false; n.restored = false; return n; }
    if (t === "clear_err") { n.err = ""; return n; }
    return s0 || s;
  };
  window.__hbmVoiceFmt = function (sec) {
    sec = Math.max(0, Math.floor(Number(sec) || 0));
    return String(Math.floor(sec / 60)).padStart(2, "0") + ":" + String(sec % 60).padStart(2, "0");
  };
  window.__hbmVoiceMicErr = function (e) {
    const n = (e && e.name) || "";
    if (n === "NotAllowedError" || n === "PermissionDeniedError" || n === "SecurityError") return "Microphone permission denied: allow the mic for hark.com (address bar) and hold again";
    if (n === "NotFoundError" || n === "DevicesNotFoundError" || n === "OverconstrainedError") return "No microphone found on this PC";
    if (n === "NotReadableError" || n === "TrackStartError" || n === "AbortError") return "Microphone is busy or could not start";
    if (n === "NoMediaDevices") return "Microphone not available in this page";
    return "Microphone error: " + (n || String(e)).slice(0, 80);
  };
  // 16 kHz mono 16-bit WAV from Int16 chunks (pure, unit tested)
  window.__hbmVoiceWav = function (chunks, rate) {
    rate = rate || VN_RATE;
    const n = chunks.reduce((a, c) => a + c.length, 0);
    const buf = new ArrayBuffer(44 + n * 2), v = new DataView(buf);
    const w = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
    w(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); w(8, "WAVE"); w(12, "fmt "); v.setUint32(16, 16, true);
    v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true);
    v.setUint16(32, 2, true); v.setUint16(34, 16, true); w(36, "data"); v.setUint32(40, n * 2, true);
    let o = 44;
    for (const c of chunks) for (let i = 0; i < c.length; i++, o += 2) v.setInt16(o, c[i], true);
    return buf;
  };
  // ---- v1.0.24: compressed voice notes. The draft stays 16 kHz PCM (resume / restore / preview unchanged); at Send
  // the whole draft is encoded to Opus (WebCodecs AudioEncoder, 16 kHz mono, 32 kbps, voip / voice signal, 20 ms
  // frames) and muxed into an Ogg Opus file (.ogg, audio/ogg) that Hark takes and its preview plays. ~0.75 MB for
  // 3 minutes instead of 6.1 MB WAV. No encoder (or an encode error / Hark refusing the file) -> the WAV as before.
  const VN_OPUS = { codec: "opus", sampleRate: 16000, numberOfChannels: 1, bitrate: 32000,
                    opus: { application: "voip", signal: "voice", frameDuration: 20000, complexity: 9 } };
  window.__hbmOggCrc = (function () {
    const T = new Uint32Array(256);
    for (let i = 0; i < 256; i++) { let r = i << 24; for (let j = 0; j < 8; j++) r = (r & 0x80000000) ? ((r << 1) ^ 0x04c11db7) : (r << 1); T[i] = r >>> 0; }
    return function (b) { let c = 0; for (let i = 0; i < b.length; i++) c = ((c << 8) ^ T[((c >>> 24) ^ b[i]) & 255]) >>> 0; return c >>> 0; };
  })();
  // packets: [{data: Uint8Array, samples48}], opts: {rate, preSkip, total48 (real audio length at 48 kHz), serial}
  // -> Uint8Array of a complete Ogg Opus stream (OpusHead, OpusTags, audio pages of <= 50 packets, EOS). Pure.
  window.__hbmOggOpus = function (packets, opts) {
    const o = Object.assign({ rate: 16000, preSkip: 312, total48: 0, serial: 0x48424d31 }, opts || {});
    const chunks = []; let seq = 0;
    const page = (pk, granule, flags) => {
      const lace = [];
      for (const p of pk) { let n = p.length; while (n >= 255) { lace.push(255); n -= 255; } lace.push(n); }
      const body = pk.reduce((a, p) => a + p.length, 0);
      const b = new Uint8Array(27 + lace.length + body), v = new DataView(b.buffer);
      b.set([79, 103, 103, 83], 0); b[4] = 0; b[5] = flags;
      v.setUint32(6, granule % 4294967296, true); v.setUint32(10, Math.floor(granule / 4294967296), true);
      v.setUint32(14, o.serial, true); v.setUint32(18, seq++, true); v.setUint32(22, 0, true); b[26] = lace.length;
      b.set(lace, 27); let off = 27 + lace.length; for (const p of pk) { b.set(p, off); off += p.length; }
      v.setUint32(22, window.__hbmOggCrc(b), true);
      chunks.push(b);
    };
    const head = new Uint8Array(19), hv = new DataView(head.buffer);
    head.set([79, 112, 117, 115, 72, 101, 97, 100], 0); head[8] = 1; head[9] = 1;
    hv.setUint16(10, o.preSkip, true); hv.setUint32(12, o.rate, true); hv.setInt16(16, 0, true); head[18] = 0;
    page([head], 0, 2);
    const vendor = "Hark Browser Manager", tags = new Uint8Array(8 + 4 + vendor.length + 4), tv = new DataView(tags.buffer);
    tags.set([79, 112, 117, 115, 84, 97, 103, 115], 0); tv.setUint32(8, vendor.length, true);
    for (let i = 0; i < vendor.length; i++) tags[12 + i] = vendor.charCodeAt(i);
    tv.setUint32(12 + vendor.length, 0, true);
    page([tags], 0, 0);
    const end = o.preSkip + (o.total48 || packets.reduce((a, p) => a + p.samples48, 0));
    let g = o.preSkip;
    for (let i = 0; i < packets.length; i += 50) {
      const grp = packets.slice(i, i + 50);
      g += grp.reduce((a, p) => a + p.samples48, 0);
      const last = i + 50 >= packets.length;
      page(grp.map(p => p.data), last ? end : Math.min(g, end), last ? 4 : 0);
    }
    if (!packets.length) page([], end, 4);
    const out = new Uint8Array(chunks.reduce((a, c) => a + c.length, 0)); let off = 0;
    for (const c of chunks) { out.set(c, off); off += c.length; }
    return out;
  };
  // size shown in the pill: "0.73 MB" / "1.2 MB" (pure, unit tested)
  window.__hbmVoiceSize = function (bytes) {
    const mb = (Number(bytes) || 0) / 1048576;
    if (mb <= 0) return "0.00 MB";
    return (mb < 1 ? mb.toFixed(2) : mb < 10 ? mb.toFixed(1) : Math.round(mb).toString()) + " MB";
  };
  // estimated file size of a draft of `sec` seconds: Opus (+ Ogg overhead), or the 16 kHz WAV (pure)
  window.__hbmVoiceEst = function (sec, opus) {
    sec = Math.max(0, Number(sec) || 0);
    // Opus at 32 kbps VBR, voip / voice: measured ~25 kbps on speech (3:23 -> 643769 B), so ~3200 B/s + headers
    return opus ? Math.round(sec * 3200 + 120) : 44 + Math.round(sec * VN_RATE) * 2;
  };
  let vnOpusOk = null;                                   // null = unknown yet, then true / false (AudioEncoder support)
  try {
    if (typeof AudioEncoder === "function") AudioEncoder.isConfigSupported(VN_OPUS).then(r => { vnOpusOk = !!(r && r.supported); }).catch(() => { vnOpusOk = false; });
    else vnOpusOk = false;
  } catch (e) { vnOpusOk = false; }
  async function vnEncodeOpus(chunks) {
    if (typeof AudioEncoder !== "function") throw new Error("no AudioEncoder");
    const total = chunks.reduce((a, c) => a + c.length, 0);
    if (!total) throw new Error("empty draft");
    const pk = []; let preSkip = 312, err = null;
    const enc = new AudioEncoder({
      output: (chunk, meta) => {
        const b = new Uint8Array(chunk.byteLength); chunk.copyTo(b);
        pk.push({ data: b, samples48: Math.max(1, Math.round((chunk.duration || 20000) * 48 / 1000)) });
        const d = meta && meta.decoderConfig && meta.decoderConfig.description;
        if (d) { try { const u = new Uint8Array(d.buffer ? d.buffer.slice(d.byteOffset || 0, (d.byteOffset || 0) + d.byteLength) : d);
          if (u.length >= 12 && String.fromCharCode.apply(null, u.slice(0, 8)) === "OpusHead") preSkip = u[10] | (u[11] << 8); } catch (e) {} }
      },
      error: e => { err = e; } });
    enc.configure(VN_OPUS);
    let ts = 0;
    for (const c of chunks) {
      for (let i = 0; i < c.length; i += VN_RATE) {
        const n = Math.min(VN_RATE, c.length - i), f = new Float32Array(n);
        for (let k = 0; k < n; k++) f[k] = c[i + k] / 32768;
        const ad = new AudioData({ format: "f32", sampleRate: VN_RATE, numberOfFrames: n, numberOfChannels: 1, timestamp: Math.round(ts * 1e6 / VN_RATE), data: f });
        enc.encode(ad); ad.close(); ts += n;
        if (err) throw err;
      }
      await vnWait(0);                                    // keep the page responsive on long drafts
    }
    await enc.flush(); enc.close();
    if (err) throw err;
    if (!pk.length) throw new Error("encoder gave no packets");
    const ogg = window.__hbmOggOpus(pk, { rate: VN_RATE, preSkip, total48: total * 3 });
    return new Blob([ogg], { type: "audio/ogg" });
  }
  // float chunks at the context rate -> Int16 at 16 kHz (box average; pure, unit tested)
  window.__hbmVoiceResample = function (chunks, from, to) {
    to = to || VN_RATE;
    const n = chunks.reduce((a, c) => a + c.length, 0);
    const all = new Float32Array(n); let o = 0;
    for (const c of chunks) { all.set(c, o); o += c.length; }
    const ratio = from / to, m = Math.floor(n / ratio), out = new Int16Array(Math.max(0, m));
    for (let i = 0; i < m; i++) {
      const a = Math.floor(i * ratio), b = Math.max(a + 1, Math.floor((i + 1) * ratio));
      let sum = 0; for (let k = a; k < b && k < n; k++) sum += all[k];
      const x = Math.max(-1, Math.min(1, sum / (b - a)));
      out[i] = x < 0 ? x * 0x8000 : x * 0x7fff;
    }
    return out;
  };
  // Int16 PCM <-> base64 for the saved draft (pure, unit tested)
  window.__hbmVoiceB64 = function (i16) {
    const u = new Uint8Array(i16.buffer, i16.byteOffset, i16.byteLength);
    let s = "";
    for (let i = 0; i < u.length; i += 0x8000) s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000));
    return btoa(s);
  };
  window.__hbmVoiceUnB64 = function (b) {
    const s = atob(b || ""), u = new Uint8Array(s.length & ~1);
    for (let i = 0; i < u.length; i++) u[i] = s.charCodeAt(i);
    return new Int16Array(u.buffer);
  };
  window.__hbmVoiceKey = function (tag, url) { return "hbmvn:" + (tag || "") + "|" + String(url || "").split("#")[0]; };
  let vnEnabled = false, vnHost = null, vnS = window.__hbmVoiceReduce(null, {});
  let vnPcm = [], vnLevels = [], vnSeg = null, vnHeld = false, vnTag = "", vnSentUrl = "", vnSentAudio = null, vnDoneT = 0, vnSegLv = 0;
  let vnSendSub = "", vnEncErr = "", vnBtnEv = "", vnAttBlob = null, vnAttGoneT = 0, vnPausedScanT = 0;
  let vnLockUi = "", vnPrev = null, vnPrevUrl = "", vnPrevKey = "", vnPrevPlays = 0;
  let vnSaveQ = Promise.resolve(), vnSavedN = {}, vnLiveT = 0, vnUrlSeen = location.href.split("#")[0], vnRestoring = false, vnSaves = 0, vnSavedInfo = "";
  const VN_CSS = ":host{all:initial}*{box-sizing:border-box;font-family:'Segoe UI',system-ui,sans-serif}" +
    ".wrap{display:flex;flex-direction:column;align-items:flex-end;gap:6px}" +
    ".row{display:flex;align-items:center;gap:10px}" +
    ".mic{width:56px;height:56px;border-radius:50%;border:0;background:#9BE15D;color:#0b1a07;display:flex;align-items:center;justify-content:center;" +
    "cursor:pointer;box-shadow:0 6px 18px rgba(0,0,0,.35);touch-action:none;user-select:none;position:relative;outline:none;transition:background .15s,transform .1s}" +
    ".mic:hover{background:#A9EA6E}.mic:active{transform:scale(.96)}" +
    ".mic.rec{background:#EF4444;color:#fff;animation:vnRing 1.2s ease-out infinite}" +
    "@keyframes vnRing{0%{box-shadow:0 0 0 0 rgba(239,68,68,.55),0 6px 18px rgba(0,0,0,.35)}100%{box-shadow:0 0 0 14px rgba(239,68,68,0),0 6px 18px rgba(0,0,0,.35)}}" +
    ".mic svg{width:26px;height:26px;pointer-events:none}" +
    ".hint{position:absolute;right:66px;top:50%;transform:translateY(-50%);white-space:nowrap;background:#1d2230;color:#f2f4f8;font-size:12px;" +
    "padding:5px 10px;border-radius:12px;border:1px solid rgba(255,255,255,.12);opacity:0;pointer-events:none;transition:opacity .15s}" +
    ".mic:hover .hint{opacity:1}.mic.rec .hint,.mic.busy .hint,.mic.paused .hint{display:none}" +
    ".pill{display:flex;align-items:center;gap:10px;background:rgba(24,28,40,.94);color:#f2f4f8;border:1px solid rgba(255,255,255,.14);" +
    "border-radius:26px;padding:8px 14px;min-height:52px;box-shadow:0 6px 18px rgba(0,0,0,.3)}" +
    ".pill[hidden]{display:none}.col{display:flex;flex-direction:column;align-items:center;gap:2px}" +
    ".top{display:flex;align-items:center;gap:10px}.dot{width:10px;height:10px;border-radius:50%;background:#EF4444;animation:vnBlink 1s infinite}" +
    "@keyframes vnBlink{50%{opacity:.25}}canvas{width:92px;height:26px;display:block}" +
    ".time{font-size:14px;font-variant-numeric:tabular-nums;letter-spacing:.3px}.size{font-size:11px;color:#c7ccd8;font-variant-numeric:tabular-nums;white-space:nowrap}.sub{font-size:11px;color:#c7ccd8}" +
    ".tagok{font-size:11px;font-weight:600;color:#bbf7d0;background:rgba(34,197,94,.2);border-radius:8px;padding:2px 7px;white-space:nowrap}" +
    ".tagp{font-size:11px;font-weight:600;color:#ffd37a;background:rgba(255,211,122,.12);border-radius:8px;padding:2px 7px}" +
    ".ib{width:32px;height:32px;border-radius:50%;border:0;display:flex;align-items:center;justify-content:center;cursor:pointer;padding:0}" +
    ".ib svg{width:17px;height:17px;pointer-events:none}.restart{background:rgba(255,255,255,.1);color:#e6e9f0}.restart:hover{background:rgba(255,255,255,.18)}" +
    ".send{background:#22C55E;color:#fff;width:36px;height:36px}.send:hover{background:#2fd56b}.send[disabled]{opacity:.5;cursor:default}" +
    ".play{background:rgba(255,255,255,.12);color:#fff}.ok{color:#86efac;font-size:16px;font-weight:700}" +
    ".spin{width:16px;height:16px;border-radius:50%;border:2px solid rgba(255,255,255,.25);border-top-color:#9BE15D;animation:vnSpin .8s linear infinite}" +
    "@keyframes vnSpin{to{transform:rotate(360deg)}}" +
    ".err{max-width:300px;background:rgba(127,29,29,.92);color:#fecaca;border:1px solid #ef4444;font-size:12px;line-height:1.35;padding:5px 10px;border-radius:10px}" +
    ".err[hidden]{display:none}" +
    ".micbox{position:relative;width:56px;height:56px}" +
    ".lock{position:absolute;left:50%;bottom:66px;transform:translateX(-50%);width:44px;height:64px;border-radius:22px;background:rgba(24,28,40,.94);" +
    "border:1px solid rgba(255,255,255,.18);display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;color:#f2f4f8;" +
    "box-shadow:0 6px 18px rgba(0,0,0,.3);pointer-events:none;transition:background .12s,transform .12s}" +
    ".lock[hidden]{display:none}.lock .ico{font-size:18px;line-height:1}.lock .chev{font-size:12px;opacity:.7;line-height:1}" +
    ".lock.armed{background:#9BE15D;color:#0b1a07;border-color:#9BE15D;transform:translateX(-50%) scale(1.08)}" +
    ".lockhint{position:absolute;right:52px;top:50%;transform:translateY(-50%);white-space:nowrap;background:#1d2230;color:#f2f4f8;font-size:12px;" +
    "padding:4px 9px;border-radius:12px;border:1px solid rgba(255,255,255,.12)}" +
    ".lock.armed .lockhint{background:#14532d;color:#bbf7d0;border-color:#22C55E}" +
    ".pausebtn{width:56px;height:56px;border-radius:50%;border:0;background:#EF4444;color:#fff;display:flex;flex-direction:column;align-items:center;justify-content:center;" +
    "cursor:pointer;box-shadow:0 6px 18px rgba(0,0,0,.35);padding:0;gap:1px;font-size:10px;font-weight:600;animation:vnRing 1.2s ease-out infinite}" +
    ".pausebtn[hidden]{display:none}.pausebtn svg{width:20px;height:20px;pointer-events:none}.pausebtn span{pointer-events:none}.pausebtn:hover{background:#f05a5a}.mic[hidden]{display:none}" +
    ".pv{background:rgba(255,255,255,.12);color:#fff}.pv:hover{background:rgba(255,255,255,.2)}.pv.on{background:#9BE15D;color:#0b1a07}" +
    ".tagl{font-size:11px;font-weight:600;color:#fecaca;background:rgba(239,68,68,.18);border-radius:8px;padding:2px 7px}";
  const VN_MIC = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0"/><line x1="12" y1="18" x2="12" y2="21"/></svg>';
  const VN_PLANE = '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M3.4 20.4 21 12 3.4 3.6 3.4 10.2 15 12 3.4 13.8z"/></svg>';
  const VN_RESTART = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12a9 9 0 1 0 3-6.7"/><polyline points="3 3 3 9 9 9"/></svg>';
  const VN_PLAY = '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M8 5v14l11-7z"/></svg>';
  const VN_PAUSE = '<svg viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/></svg>';
  function vnEl(sel) { return vnHost && vnHost.shadowRoot ? vnHost.shadowRoot.querySelector(sel) : null; }
  function vnMake() {
    if (vnHost && vnHost.isConnected) return vnHost;
    hbmRetireHosts();                                 // an older script's UI (old markup + old click handlers) is never reused
    vnHost = document.createElement("div");
    vnHost.id = VN_ID;
    vnHost.setAttribute("data-inst", HBM_INST); vnHost.setAttribute("data-ver", HBM_VER);
    vnHost.style.cssText = "position:fixed;right:24px;bottom:110px;z-index:2147483645;display:none;margin:0;padding:0;border:0;background:transparent";
    if (!vnHost.shadowRoot) {
      const sr = vnHost.attachShadow({ mode: "open" });
      sr.innerHTML = "<style>" + VN_CSS + "</style><div class='wrap'><div class='err' hidden></div><div class='row'>" +
        "<div class='pill' hidden></div>" +
        "<div class='micbox'><div class='lock' hidden><span class='ico'>🔒</span><span class='chev'>⌃</span><span class='lockhint'>Slide up to lock</span></div>" +
        "<button class='mic' type='button' aria-label='Hold to record' title='Hold to record'>" + VN_MIC + "<span class='hint'>Hold to record</span></button>" +
        "<button class='pausebtn' type='button' title='Pause' aria-label='Pause' hidden>" + VN_PAUSE + "<span>Pause</span></button></div></div></div>";
      const mic = sr.querySelector(".mic");
      mic.addEventListener("pointerdown", vnPress);
      mic.addEventListener("pointerup", vnRelease);
      mic.addEventListener("pointermove", vnMove);
      sr.querySelector(".pausebtn").addEventListener("click", e => { e.preventDefault(); e.stopPropagation(); vnPauseLocked(); });
      mic.addEventListener("pointercancel", vnRelease);
      mic.addEventListener("lostpointercapture", vnRelease);
      mic.addEventListener("mousedown", e => e.preventDefault());
      mic.addEventListener("contextmenu", e => e.preventDefault());
      // v1.0.24: the pill buttons act on the PRESS (pointerdown), not only on "click": in a docked Cent tile the first
      // press after a focus change can lose its pointerup / get a pointercancel (window activation), and then no
      // "click" ever fires, which looked like a dead Restart. A click (keyboard, or a press that was not seen) still works;
      // a click right after a handled press is the same press and is ignored.
      const pill = sr.querySelector(".pill");
      let pressAt = 0;
      const act = b => {
        if (b.classList.contains("send")) vnSend();
        else if (b.classList.contains("pv")) vnPreviewToggle();
        else if (b.classList.contains("restart")) vnRestart();
        else if (b.classList.contains("play")) vnPlay();
        else if (b.classList.contains("detach")) vnDetach();
      };
      const note = (b, t) => { try { vnBtnEv = (vnBtnEv + " " + (b.className.replace("ib ", "") + ":" + t)).slice(-160); } catch (x) {} };
      pill.addEventListener("pointerdown", e => {
        const b = e.target.closest && e.target.closest("button");
        if (!b || (e.button !== undefined && e.button !== 0)) return;
        e.preventDefault(); e.stopPropagation();
        note(b, "down"); pressAt = Date.now();
        act(b);
      });
      ["pointerup", "pointercancel"].forEach(t => pill.addEventListener(t, e => { const b = e.target.closest && e.target.closest("button"); if (b) note(b, t.slice(7)); }));
      pill.addEventListener("click", e => {
        const b = e.target.closest && e.target.closest("button");
        if (!b) return;
        e.preventDefault(); e.stopPropagation();
        note(b, "click");
        if (Date.now() - pressAt < 1500) return;                                   // the press already did it
        act(b);
      });
    }
    if (!vnHost.isConnected) document.documentElement.appendChild(vnHost);
    return vnHost;
  }
  function vnComposerRect() {
    const ed = document.querySelector("textarea[data-testid=chat-input]");
    if (!ed) return null;
    const box = ed.closest("[data-composer-pill]") || ed;
    const r = box.getBoundingClientRect();
    if (!(r.width > 40)) return null;
    // v1.0.25: attachment chips sit above the box (the user's image + our note): keep the mic / pill above them too,
    // so the chips stay visible
    const car = box.parentElement && box.parentElement.querySelector("[data-testid=carousel]");
    const cr = car && !car.closest("[data-testid=message-list]") ? car.getBoundingClientRect() : null;
    if (cr && cr.height > 0 && cr.top < r.top && r.top - cr.top < 260) return { left: r.left, right: r.right, width: r.width, top: cr.top, bottom: r.bottom, height: r.bottom - cr.top };
    return r;
  }
  function vnPlace() {
    if (!vnHost) return;
    const W = window.innerWidth || document.documentElement.clientWidth || 0, H = window.innerHeight || document.documentElement.clientHeight || 0;
    const r = vnComposerRect();
    vnHost.style.right = (r ? Math.max(8, Math.round(W - r.right)) : 24) + "px";
    vnHost.style.bottom = (r ? Math.max(8, Math.round(H - r.top + 14)) : 110) + "px";
  }
  window.__hbmVoiceWant = function (enabled, st, path, hasComposer) {
    if (st && st !== "idle") return true;                 // a draft / recording / send in progress stays visible
    return !!enabled && !!hasComposer && !/sign-?in|login|verify-age/i.test(path || "");
  };
  function vnDraw(levels, live) {
    const c = vnEl("canvas");
    if (!c) return;
    const k = 2, w = 92, h = 26;
    if (c.width !== w * k) { c.width = w * k; c.height = h * k; }
    const g = c.getContext("2d");
    if (!g) return;
    g.clearRect(0, 0, c.width, c.height);
    const N = 23, bw = (w * k) / N;
    let lv;
    if (live) lv = levels.slice(-N);
    else {
      lv = [];
      for (let i = 0; i < N; i++) {
        const a = Math.floor(i * levels.length / N), b = Math.max(a + 1, Math.floor((i + 1) * levels.length / N));
        let m = 0; for (let j = a; j < b && j < levels.length; j++) m = Math.max(m, levels[j]);
        lv.push(m);
      }
    }
    while (lv.length < N) lv.unshift(0);
    g.fillStyle = "#e9edf5";
    lv.forEach((x, i) => {
      const bh = Math.max(2 * k, Math.min(1, x * 3.2) * h * k);
      g.fillRect(i * bw + bw * 0.25, (h * k - bh) / 2, bw * 0.5, bh);
    });
  }
  function vnTimerExact() {
    if (vnS.st === "sent" && vnS.sent) return vnS.sent.dur;
    let t = vnS.draft ? vnS.draft.dur : 0;
    if ((vnS.st === "recording" || vnS.st === "starting") && vnSeg) t += vnSeg.n / vnSeg.rate;
    return t;
  }
  function vnTimer() {
    const d = vnS.draft;
    let t = d ? d.dur : 0;
    if (vnS.st === "recording" && vnSeg) t += vnSeg.n / vnSeg.rate;
    if (vnS.st === "sent" && vnS.sent) t = vnS.sent.dur;
    return t;
  }
  function vnRender() {
    if (hbmDead) return false;                         // a stopped copy never draws (or retires the live copy's UI)
    const want = window.__hbmVoiceWant(vnEnabled, vnS.st, location.pathname, !!document.querySelector("textarea[data-testid=chat-input]"));
    if (!want) { if (vnHost) vnHost.style.display = "none"; return false; }
    vnMake(); vnPlace();
    vnHost.style.display = "block";
    const st = vnS.st, mic = vnEl(".mic"), pill = vnEl(".pill"), err = vnEl(".err"), hint = vnEl(".hint");
    const recNow = st === "recording" || st === "starting";
    const lockedFree = recNow && vnS.locked && !vnHeld;               // locked + mouse released: red Pause instead of the mic
    const lockShow = recNow && vnHeld ? (vnS.locked ? "armed" : "shown") : "";
    const lk = vnEl(".lock"), pb = vnEl(".pausebtn");
    if (vnLockUi !== lockShow) {
      vnLockUi = lockShow;
      lk.hidden = !lockShow; lk.classList.toggle("armed", lockShow === "armed");
      lk.querySelector(".lockhint").textContent = lockShow === "armed" ? "Locked" : "Slide up to lock";
    }
    mic.hidden = lockedFree; pb.hidden = !lockedFree;
    const hintText = st === "paused" ? "Hold to resume" : st === "attached" ? "Attached: press Send in Hark (or ✕ to take it out)" : "Hold to record";
    mic.classList.toggle("rec", st === "recording" || st === "starting");
    mic.classList.toggle("busy", st === "sending" || st === "attached");
    mic.classList.toggle("paused", st === "paused");     // the pill already says "Hold mic to resume" (+ native tooltip)
    if (hint.textContent !== hintText) { hint.textContent = hintText; mic.title = hintText; mic.setAttribute("aria-label", hintText); }
    const t = window.__hbmVoiceFmt(vnTimer());
    const mode = recNow ? (vnS.locked && !vnHeld ? "locked" : "rec") : st;
    if (pill.getAttribute("data-mode") !== mode) {
      pill.setAttribute("data-mode", mode);
      if (mode === "rec") pill.innerHTML = "<div class='col'><div class='top'><span class='dot'></span><canvas></canvas><span class='time'></span><span class='size'></span></div><span class='sub'>Release to pause</span></div>";
      else if (mode === "locked") pill.innerHTML = "<div class='col'><div class='top'><span class='dot'></span><span class='tagl'>🔒 Locked</span><canvas></canvas><span class='time'></span><span class='size'></span></div><span class='sub'>Recording · Pause to stop</span></div>" +
        "<button class='ib send' type='button' title='Send' aria-label='Send'>" + VN_PLANE + "</button>";
      else if (mode === "paused") pill.innerHTML = "<div class='col'><div class='top'><span class='tagp'>Paused</span><button class='ib pv' type='button' title='Play' aria-label='Play'>" + VN_PLAY + "</button><canvas></canvas><span class='time'></span><span class='size'></span></div><span class='sub'>Hold mic to resume</span></div>" +
        "<button class='ib restart' type='button' title='Restart' aria-label='Restart'>" + VN_RESTART + "</button>" +
        "<button class='ib send' type='button' title='Send' aria-label='Send'>" + VN_PLANE + "</button>";
      else if (mode === "attached") pill.innerHTML = "<div class='col'><div class='top'><span class='tagok'>📎 Attached</span><canvas></canvas><span class='time'></span><span class='size'></span></div><span class='sub'>Press Send in Hark to post it</span></div>" +
        "<button class='ib detach' type='button' title='Take it out of the message box' aria-label='Remove from message'>✕</button>";
      else if (mode === "sending") pill.innerHTML = "<span class='spin'></span><canvas></canvas><span class='time'></span><span class='size'></span><span class='sub'>Sending…</span>";
      else if (mode === "sent") pill.innerHTML = "<button class='ib play' type='button' title='Play' aria-label='Play'>" + VN_PLAY + "</button><canvas></canvas><span class='time'></span><span class='size'></span><span class='ok' title='Sent'>✓</span>";
      else pill.innerHTML = "";
    }
    pill.hidden = mode === "idle";
    const te = vnEl(".time"); if (te && te.textContent !== t) te.textContent = t;
    // v1.0.24 size: the sent file's real size; otherwise the estimate of the file Send makes (Opus, or WAV fallback)
    const opus = vnOpusOk !== false && !window.__hbmVoiceNoOpus;
    const real = st === "sent" && vnS.sent && vnS.sent.bytes ? vnS.sent.bytes : st === "attached" && vnS.attached && vnS.attached.bytes ? vnS.attached.bytes : 0;
    const bytes = real || window.__hbmVoiceEst(vnTimerExact(), opus);
    const sz = (real ? "" : "≈") + window.__hbmVoiceSize(bytes);
    const se = vnEl(".pill .size"); if (se && se.textContent !== sz) { se.textContent = sz; se.title = (opus ? "Opus voice (compressed)" : "WAV") + " · " + sz; }
    if (mode === "sending") { const sb = vnEl(".pill .sub"); const sx = vnSendSub || "Sending…"; if (sb && sb.textContent !== sx) sb.textContent = sx; }
    if (mode === "rec") { const sb = vnEl(".pill .sub"); const sx = vnS.locked ? "Locked" : "Release to pause"; if (sb && sb.textContent !== sx) sb.textContent = sx; }
    const pv = vnEl(".pill .pv"), playing = vnPreviewPlaying();
    if (pv && pv.getAttribute("data-on") !== String(playing)) {
      pv.setAttribute("data-on", String(playing)); pv.classList.toggle("on", playing);
      pv.innerHTML = playing ? VN_PAUSE : VN_PLAY; pv.title = playing ? "Pause" : "Play"; pv.setAttribute("aria-label", pv.title);
    }
    vnDraw(vnLevels, mode === "rec" || mode === "locked");
    if (err.textContent !== (vnS.err || "")) err.textContent = vnS.err || "";
    err.hidden = !vnS.err;
    // state for the Manager's tests (read-only attributes, no audio data)
    const d = vnS.draft || {};
    const a = { "data-state": st, "data-timer": t, "data-dur": String(d.dur || 0), "data-segs": String(d.segs || 0), "data-err": vnS.err || "",
                "data-tag": d.tag || "", "data-url": d.url || "", "data-sent-name": (vnS.sent && vnS.sent.name) || "",
                "data-sent-msg": (vnS.sent && vnS.sent.msgId) || "", "data-samples": String(vnPcm.reduce((x, c) => x + c.length, 0)),
                "data-locked": String(!!vnS.locked), "data-lock-ui": lockShow || (lockedFree ? "pausebtn" : ""), "data-preview": playing ? "playing" : "stopped",
                "data-restored": vnS.restored ? "1" : "", "data-size": (vnEl(".pill .size") || {}).textContent || "", "data-bytes": String(bytes),
                "data-sending": vnSendSub || "", "data-attached": (vnS.attached && vnS.attached.name) || "", "data-together": vnS.sent && vnS.sent.together ? "1" : "", "data-btn-ev": vnBtnEv, "data-opus": String(vnOpusOk), "data-saves": String(vnSaves), "data-saved": vnSavedInfo,
                "data-prev-cur": vnPrev ? vnPrev.currentTime.toFixed(2) : "0", "data-prev-dur": vnPrev && isFinite(vnPrev.duration) ? vnPrev.duration.toFixed(3) : "0" };
    for (const k in a) if (vnHost.getAttribute(k) !== a[k]) vnHost.setAttribute(k, a[k]);
    return true;
  }
  function vnDispatch(ev) { vnS = window.__hbmVoiceReduce(vnS, ev); vnRender(); return vnS; }
  function vnWho() {
    return new Promise(ok => {
      try { chrome.runtime.sendMessage({ type: "hbm_who" }, r => { void chrome.runtime.lastError; if (r && r.tag) vnTag = r.tag + ""; ok(vnTag); }); }
      catch (e) { ok(vnTag); }
      setTimeout(() => ok(vnTag), 1500);
    });
  }
  async function vnPress(e) {
    if (e.button !== undefined && e.button !== 0) return;
    e.preventDefault(); e.stopPropagation();
    if (!["idle", "paused", "sent"].includes(vnS.st)) return;
    vnPreviewStop();                                         // resume stops the draft preview
    try { e.currentTarget.setPointerCapture(e.pointerId); } catch (x) {}
    vnHeld = true;
    const first = vnS.st !== "paused";
    if (first) { vnPcm = []; vnLevels = []; }
    vnDispatch({ t: "press", id: Date.now().toString(36) + Math.random().toString(36).slice(2, 6), tag: vnTag,
                 url: location.href.split("#")[0], key: convKey(), title: convTitle() });
    if (first && !vnTag) { await vnWho(); if (vnS.draft && !vnS.draft.tag) vnS.draft.tag = vnTag; }
    let stream;
    try {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) throw { name: "NoMediaDevices" };
      stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    } catch (err) {
      return vnDispatch({ t: "mic_fail", err: window.__hbmVoiceMicErr(err) });
    }
    if (vnS.st !== "starting" || (!vnHeld && !vnS.locked)) {   // released (unlocked) while the mic was opening: nothing recorded
      stream.getTracks().forEach(x => x.stop());
      if (vnS.st === "starting") vnDispatch({ t: "release", seg: 0 });
      return;
    }
    try {
      const ctx = new AudioContext();
      if (ctx.state === "suspended") await ctx.resume().catch(() => {});
      const src = ctx.createMediaStreamSource(stream), an = ctx.createAnalyser(), proc = ctx.createScriptProcessor(4096, 1, 1), mute = ctx.createGain();
      an.fftSize = 1024; mute.gain.value = 0;
      const seg = { stream, ctx, src, an, proc, mute, chunks: [], rate: ctx.sampleRate, n: 0, lv0: vnLevels.length };
      proc.onaudioprocess = ev => { if (vnSeg !== seg) return; const d = ev.inputBuffer.getChannelData(0); seg.chunks.push(new Float32Array(d)); seg.n += d.length; };
      src.connect(an); src.connect(proc); proc.connect(mute); mute.connect(ctx.destination);
      vnSeg = seg;
      vnDispatch({ t: "started" });
      if (!vnHeld && !vnS.locked) { vnHeld = true; vnRelease(); }
    } catch (err) {
      stream.getTracks().forEach(x => x.stop());
      vnDispatch({ t: "mic_fail", err: "Recorder could not start: " + String((err && err.message) || err).slice(0, 80) });
    }
  }
  function vnStopSeg() {
    const seg = vnSeg;
    vnSeg = null;
    if (!seg) return 0;
    try { seg.src.disconnect(); seg.proc.disconnect(); seg.mute.disconnect(); } catch (x) {}
    try { seg.stream.getTracks().forEach(x => x.stop()); } catch (x) {}
    try { seg.ctx.close(); } catch (x) {}
    const pcm = window.__hbmVoiceResample(seg.chunks, seg.rate, VN_RATE);
    const secs = pcm.length / VN_RATE;
    if (secs >= VN_MIN_SEG) vnPcm.push(pcm); else vnLevels.length = seg.lv0;      // a mis-tap adds nothing
    return secs;
  }
  function vnRelease(e) {
    if (e && e.type === "pointerup") { e.preventDefault(); e.stopPropagation(); }
    if (!vnHeld) return;
    vnHeld = false;
    if (vnS.locked && (vnS.st === "starting" || vnS.st === "recording")) { vnRender(); return; }   // locked: keeps recording
    if (vnS.st === "starting") { if (!vnSeg) vnDispatch({ t: "release", seg: 0 }); return; }
    if (vnS.st !== "recording") return;
    vnEndSeg("release");
  }
  // slide up to lock: the lock zone is the lock target (+ a margin); pointer capture keeps moves coming to the mic
  window.__hbmVoiceInLock = function (x, y, r) {
    if (!r || !(r.width > 0)) return false;
    return x >= r.left - 28 && x <= r.right + 28 && y >= r.top - 70 && y <= r.bottom + 10;
  };
  function vnMove(e) {
    if (!vnHeld || (vnS.st !== "starting" && vnS.st !== "recording")) return;
    const lk = vnEl(".lock");
    if (!lk || lk.hidden) return;
    const inz = window.__hbmVoiceInLock(e.clientX, e.clientY, lk.getBoundingClientRect());
    if (inz && !vnS.locked) vnDispatch({ t: "lock" });
    else if (!inz && vnS.locked) vnDispatch({ t: "unlock" });
  }
  function vnPauseLocked() {
    vnHeld = false;
    if (vnS.st === "starting" && !vnSeg) return vnDispatch({ t: "pause", seg: 0 });
    if (vnS.st !== "recording") return;
    vnEndSeg("pause");
  }
  function vnEndSeg(kind) {
    const secs = vnStopSeg();
    // the reducer adds exactly what the WAV holds (samples / 16000), so the draft time = the audio length
    const total = vnPcm.reduce((x, c) => x + c.length, 0) / VN_RATE;
    const before = (vnS.draft && vnS.draft.dur) || 0;
    vnDispatch({ t: kind, seg: secs >= VN_MIN_SEG ? Math.max(0, total - before) : 0 });
    if (vnS.st === "paused") vnSave();
  }
  // local preview of the whole paused draft (all segments); nothing leaves the page
  function vnPreviewPlaying() { return !!(vnPrev && !vnPrev.paused && !vnPrev.ended); }
  function vnPreviewStop() {
    if (!vnPrev) return;
    try { vnPrev.pause(); vnPrev.currentTime = 0; } catch (e) {}
    vnRender();
  }
  function vnPreviewToggle() {
    if (vnS.st !== "paused" || !vnPcm.length) return;
    if (vnPreviewPlaying()) { try { vnPrev.pause(); } catch (e) {} return vnRender(); }
    const key = vnS.draft.id + "." + vnS.draft.segs + "." + vnPcm.length;
    if (!vnPrev || vnPrevKey !== key) {
      try { if (vnPrev) vnPrev.pause(); if (vnPrevUrl) URL.revokeObjectURL(vnPrevUrl); } catch (e) {}
      vnPrevUrl = URL.createObjectURL(new Blob([window.__hbmVoiceWav(vnPcm, VN_RATE)], { type: "audio/wav" }));
      vnPrev = new Audio(vnPrevUrl); vnPrevKey = key;
      const re = () => vnRender();
      vnPrev.addEventListener("play", re); vnPrev.addEventListener("pause", re);
      vnPrev.addEventListener("ended", () => { try { vnPrev.currentTime = 0; } catch (e) {} vnRender(); });
    }
    if (vnPrev.ended) vnPrev.currentTime = 0;
    vnPrevPlays += 1;
    vnPrev.play().then(() => vnRender()).catch(err => { vnS = Object.assign({}, vnS, { err: "Preview could not play: " + String((err && err.message) || err).slice(0, 60) }); vnRender(); });
    vnRender();
  }
  window.__hbmVoicePreview = function () {
    return { has: !!vnPrev, playing: vnPreviewPlaying(), cur: vnPrev ? vnPrev.currentTime : 0, dur: vnPrev ? vnPrev.duration : 0, plays: vnPrevPlays,
             samples: vnPcm.reduce((x, c) => x + c.length, 0) };
  };
  // ---- saved drafts (chrome.storage.local of this profile's bridge extension) ----
  const vnStore = () => (chrome && chrome.storage && chrome.storage.local) || null;
  async function vnGet(keys) { const st = vnStore(); if (!st) return {}; return (await st.get(keys)) || {}; }
  function vnSave(live) {
    const st = vnStore(), d = vnS.draft;
    if (!st || !d || !d.url) return vnSaveQ;
    const dd = Object.assign({}, d), pcm = vnPcm.slice(), lv = vnLevels.slice(-3000).map(x => Math.round(x * 1000) / 1000);
    vnSaveQ = vnSaveQ.then(async () => {
      const k = window.__hbmVoiceKey(dd.tag || vnTag, dd.url);
      const old = (await vnGet(k))[k];
      if (old && old.id !== dd.id) await vnDrop(k, old);
      const from = old && old.id === dd.id ? Math.min(vnSavedN[dd.id] || 0, old.nseg || 0) : 0;
      const o = {};
      for (let i = from; i < pcm.length; i++) o[k + "#s" + i] = window.__hbmVoiceB64(pcm[i]);
      const samples = pcm.reduce((x, c) => x + c.length, 0);
      o[k] = { v: 1, id: dd.id, tag: dd.tag || vnTag, url: dd.url, key: dd.key || "", title: dd.title || "", nseg: pcm.length, samples,
               dur: Math.round(samples / 16) / 1000, live: live ? live.length : 0, levels: lv, savedAt: Date.now() };
      if (live) o[k + "#live"] = window.__hbmVoiceB64(live);
      await st.set(o);
      if (!live) await st.remove(k + "#live");
      vnSavedN[dd.id] = pcm.length; vnSaves += 1; vnSavedInfo = pcm.length + "/" + samples + (live ? "+" + live.length : ""); vnRender();
    }).catch(() => {});
    return vnSaveQ;
  }
  async function vnDrop(k, m) {
    const st = vnStore(); if (!st) return;
    const ks = [k, k + "#live"]; for (let i = 0; i < Math.max((m && m.nseg) || 0, 0); i++) ks.push(k + "#s" + i);
    await st.remove(ks);
  }
  function vnClearSaved(d) {
    if (!d || !d.url) return vnSaveQ;
    vnSaveQ = vnSaveQ.then(async () => { const k = window.__hbmVoiceKey(d.tag || vnTag, d.url); const m = (await vnGet(k))[k]; await vnDrop(k, m); delete vnSavedN[d.id]; vnSavedInfo = (await vnGet(k))[k] ? "?" : "none"; vnRender(); }).catch(() => {});
    return vnSaveQ;
  }
  async function vnRestore() {
    if (vnRestoring || !vnStore()) return false;
    vnRestoring = true;
    try {
      const url = location.href.split("#")[0];
      if (!vnTag) await vnWho();
      await vnSaveQ;
      const k = window.__hbmVoiceKey(vnTag, url);
      const m = (await vnGet(k))[k];
      if (!m || m.v !== 1 || (vnS.st !== "idle" && vnS.st !== "sent") || location.href.split("#")[0] !== url) return false;
      const ks = []; for (let i = 0; i < m.nseg; i++) ks.push(k + "#s" + i);
      if (m.live) ks.push(k + "#live");
      const got = await vnGet(ks);
      const pcm = [];
      for (let i = 0; i < m.nseg; i++) { if (!got[k + "#s" + i]) return false; pcm.push(window.__hbmVoiceUnB64(got[k + "#s" + i])); }
      const live = m.live && got[k + "#live"] ? window.__hbmVoiceUnB64(got[k + "#live"]) : null;
      if (live && live.length >= VN_MIN_SEG * VN_RATE) pcm.push(live);
      const samples = pcm.reduce((x, c) => x + c.length, 0);
      if (!samples || (vnS.st !== "idle" && vnS.st !== "sent")) return false;
      vnPcm = pcm; vnLevels = (m.levels || []).slice(); vnSavedN[m.id] = m.nseg; vnSavedInfo = m.nseg + "/" + m.samples + (m.live ? "+" + m.live : "");
      vnDispatch({ t: "restore", draft: { id: m.id, tag: m.tag || vnTag, url: m.url, key: m.key || "", title: m.title || "", dur: Math.round(samples / 16) / 1000, segs: pcm.length } });
      if (live) vnSave();                                   // fold the live part into a saved part
      return true;
    } catch (e) { return false; } finally { vnRestoring = false; }
  }
  function vnUrlCheck() {
    const u = location.href.split("#")[0];
    if (u === vnUrlSeen) return;
    vnUrlSeen = u;
    if ((vnS.st === "paused" || vnS.st === "attached") && vnS.draft && vnS.draft.url !== u) {        // another chat: hide this chat's draft (it stays saved)
      vnPreviewStop(); vnPcm = []; vnLevels = []; vnDispatch({ t: "stash" });
    }
    if (vnS.st === "idle" || vnS.st === "sent") vnRestore();
  }
  window.__hbmVoiceSaved = async function (url) {
    await vnSaveQ;
    const k = window.__hbmVoiceKey(vnTag, url || location.href.split("#")[0]);
    const m = (await vnGet(k))[k];
    return m ? { id: m.id, nseg: m.nseg, samples: m.samples, dur: m.dur, live: m.live, url: m.url, tag: m.tag } : null;
  };
  function vnRestart() {
    if (vnS.st !== "paused" && vnS.st !== "sent") return;
    if (vnS.draft) vnClearSaved(vnS.draft);
    vnPreviewStop();
    vnPcm = []; vnLevels = [];
    vnDispatch({ t: "restart" });
  }
  function vnPlay() {
    try { if (vnSentAudio) { vnSentAudio.currentTime = 0; vnSentAudio.play().catch(() => {}); } } catch (e) {}
  }
  function vnTick() {
    if (vnS.st === "recording" && vnSeg) {
      try {
        const a = new Uint8Array(vnSeg.an.fftSize); vnSeg.an.getByteTimeDomainData(a);
        let s = 0; for (let i = 0; i < a.length; i++) { const x = (a[i] - 128) / 128; s += x * x; }
        vnLevels.push(Math.sqrt(s / a.length));
      } catch (e) {}
      if (Date.now() - vnLiveT > 5000 && vnSeg.n / vnSeg.rate >= VN_MIN_SEG) {      // live auto-save while recording / locked
        vnLiveT = Date.now(); vnSave(window.__hbmVoiceResample(vnSeg.chunks.slice(), vnSeg.rate, VN_RATE));
      }
      if (vnTimer() >= VN_MAX_S && (vnHeld || vnS.locked)) { vnPauseLocked(); vnS = Object.assign({}, vnS, { err: "Paused at the 5 minute limit: press Send or Restart" }); }
      vnRender();
    }
    if (vnPreviewPlaying()) vnRender();                      // preview position for the Play / Pause icon + tests
    if (vnS.st === "sent" && vnDoneT && Date.now() > vnDoneT) { vnDoneT = 0; vnDispatch({ t: "done" }); }
  }
  const vnWait = ms => new Promise(r => setTimeout(r, ms));
  function vnChip(name, root) {
    return Array.from((root || document).querySelectorAll("[aria-label]")).find(x => x.getAttribute("aria-label") === "Open preview for " + name) || null;
  }
  function vnInChat(name) {
    const list = document.querySelector("[data-testid=message-list]");
    if (!list) return null;
    for (const e of Array.from(list.querySelectorAll("[data-entry-kind]"))) {
      // v1.0.25: a message can carry several files (the user's image + the note): look at every one
      if (Array.from(e.querySelectorAll("[data-attachment-file]")).some(c => c.getAttribute("aria-label") === "Open preview for " + name)) return e;
    }
    return null;
  }
  function vnRemoveChip(name) {
    const b = Array.from(document.querySelectorAll("button[aria-label]")).find(x => x.getAttribute("aria-label") === "Remove " + name);
    if (b) b.click();
  }
  // v1.0.25: the file names in Hark's message box (the composer's attachment carousel), never the chat's messages
  function vnBoxChips(scope) {
    return Array.from((scope || document).querySelectorAll("[data-testid=carousel] [aria-label^='Open preview for ']"))
      .filter(x => !x.closest("[data-testid=message-list]")).map(x => x.getAttribute("aria-label").slice("Open preview for ".length));
  }
  function vnBoxScope() {
    const ed = document.querySelector("textarea[data-testid=chat-input]");
    const pillBox = ed && ed.closest("[data-composer-pill]");
    return (pillBox && pillBox.parentElement) || (ed ? document : null);
  }
  // ✕ on the Attached pill: take our file out of Hark's box again -> Paused (same draft, still saved)
  function vnDetach() {
    if (vnS.st !== "attached" || !vnS.attached) return;
    vnRemoveChip(vnS.attached.name);
    vnAttGoneT = 0; vnDispatch({ t: "detach", err: "" });
  }
  // while Attached: the message with our file shows up in the chat (the user pressed Hark's Send) -> Sent, saved draft
  // deleted; our file gone from the box with no such message for 10 s (the user took it out) -> Paused, draft kept.
  // While Paused: our file of this draft found in the box -> Attached; already in the chat -> Sent (never twice).
  function vnAttachedCheck() {
    if (hbmDead || !vnS.draft) return;
    const d = vnS.draft;
    if (location.href.split("#")[0] !== d.url) return;          // vnUrlCheck hides it; the box belongs to another chat
    if (vnS.st === "attached" && vnS.attached) {
      const name = vnS.attached.name, e = vnInChat(name);
      if (e) return vnPostedTogether(d, name, e.getAttribute("data-message-id") || "");
      const sc = vnBoxScope();
      if (sc && vnBoxChips(sc).includes(name)) { vnAttGoneT = 0; return; }
      if (!vnAttGoneT) { vnAttGoneT = Date.now(); return; }
      if (Date.now() - vnAttGoneT > 10000) {
        vnAttGoneT = 0;
        vnDispatch({ t: "detach", err: "The voice note was taken out of Hark's message box (not posted). Draft kept: press Send to attach it again" });
      }
      return;
    }
    if (vnS.st === "paused" && Date.now() - vnPausedScanT > 1000) {
      vnPausedScanT = Date.now();
      const sc = vnBoxScope(), base = "voice-note-" + d.id + "-" + d.segs + ".";
      const inBox = sc ? vnBoxChips(sc).find(n => n.startsWith(base)) : "";
      if (inBox) { vnDispatch({ t: "attach_seen", name: inBox }); return; }
      const pr = vnPosted(d);
      if (pr) {
        vnDispatch({ t: "attach_seen", name: pr.name });
        vnPostedTogether(d, pr.name, pr.e.getAttribute("data-message-id") || "");
      }
    }
  }
  function vnPostedTogether(d, name, msgId) {
    const bytes = (vnS.attached && vnS.attached.bytes) || 0;
    vnDispatch({ t: "posted", name, msgId });
    if (vnS.st !== "sent") return;
    vnAttGoneT = 0;
    try { if (vnAttBlob) { if (vnSentUrl) URL.revokeObjectURL(vnSentUrl); vnSentUrl = URL.createObjectURL(vnAttBlob); vnSentAudio = new Audio(vnSentUrl); } } catch (e) {}
    vnAttBlob = null;
    vnClearSaved(d);                                          // posted (by the user's own Send): the saved draft is done
    vnPcm = []; vnDoneT = Date.now() + 12000;
    try { chrome.runtime.sendMessage({ type: "voice_result", result: { ok: true, posted: true, together: true, err: "", msgId, name, bytes,
      tag: d.tag, url: d.url, key: d.key, dur: d.dur, segs: d.segs, send_key: d.id + "." + d.segs, at: Date.now() } }); } catch (e) {}
  }
  // a voice note of this draft (any format) already in the chat: an earlier try that went out (never send twice)
  function vnPosted(d) {
    const base = "voice-note-" + d.id + "-" + d.segs + ".";
    const list = document.querySelector("[data-testid=message-list]");
    if (!list) return null;
    for (const e of Array.from(list.querySelectorAll("[data-entry-kind]"))) {
      const c = Array.from(e.querySelectorAll("[data-attachment-file]")).find(x => (x.getAttribute("aria-label") || "").startsWith("Open preview for " + base));
      if (c) return { e, name: c.getAttribute("aria-label").replace("Open preview for ", "") };
    }
    return null;
  }
  function vnStopBtn(root) {
    return Array.from((root || document).querySelectorAll("button[aria-label]")).find(b => /^stop( generating| run| task)?$/i.test(b.getAttribute("aria-label") || "") && shown(b)) || null;
  }
  function vnStatus(txt) { vnSendSub = txt || ""; vnRender(); }
  const VN_BUSY = "Hark is busy: the agent is still running. Wait for it to finish, then press Send (draft kept)";
  // Hark's upload, read with a PerformanceObserver (never the resource-timing buffer: it is full after a few seconds
  // in a long-open tab, so the old check missed the upload and pressed Send while the file was still uploading):
  // POST /api/files/upload/<user>/presign -> PUT of the file itself (its URL carries the file name) -> .../finalize
  function vnUploadWatch(name, t0) {
    const w = { presign: 0, put: 0, fin: 0, err: "", po: null };
    const enc = encodeURIComponent(name), seen = e => {
      if (e.startTime < t0 - 5) return;
      const u = e.name || "", st = e.responseStatus || 0;
      if (/\/api\/files\/upload\/[^/]+\/presign/.test(u)) { w.presign = st || 200; if (st >= 400) w.err = "Upload failed: Hark refused the file (HTTP " + st + ")"; }
      else if ((u.includes(enc) || u.includes(name)) && /^(xmlhttprequest|fetch)$/.test(e.initiatorType)) { w.put = st || 200; if (st >= 400) w.err = "Upload failed: the file upload returned HTTP " + st; }
      else if (/\/api\/files\/.+\/finalize/.test(u) && (w.put || w.presign)) { w.fin = st || 200; if (st >= 400) w.err = "Upload failed: Hark could not finish the upload (HTTP " + st + ")"; }
    };
    try { w.po = new PerformanceObserver(l => l.getEntries().forEach(seen)); w.po.observe({ type: "resource", buffered: false }); } catch (e) { w.po = null; }
    w.stop = () => { try { if (w.po) w.po.disconnect(); } catch (e) {} };
    return w;
  }
  // attach one file to THIS chat's composer and wait until Hark has really uploaded it -> {ok} | {ok:false, err, other}
  async function vnAttach(f, scope, pillBox) {
    const inp = (pillBox && pillBox.querySelector("input[type=file]")) || document.querySelector("input[type=file]");
    if (!inp) return { ok: false, err: "Upload failed: Hark's attach input not found" };
    const t0 = performance.now(), w = vnUploadWatch(f.name, t0);
    try {
      const dt = new DataTransfer();
      dt.items.add(new File([f.blob], f.name, { type: f.type, lastModified: Date.now() }));
      inp.files = dt.files;
      inp.dispatchEvent(new Event("change", { bubbles: true }));
    } catch (e) { w.stop(); return { ok: false, err: "Upload failed: " + String(e).slice(0, 80) }; }
    let chip = null;
    for (let i = 0; i < 60 && !chip && !w.err; i++) { await vnWait(250); chip = vnChip(f.name, scope); }
    if (!chip) { w.stop(); return { ok: false, other: true, err: w.err || "Upload failed: Hark did not take the ." + f.ext + " file" }; }
    // progress-aware: up to 60 s + 40 s per MB (max 6 min) for presign -> upload -> finalize
    const mb = f.blob.size / 1048576, limit = Math.min(360000, 60000 + 40000 * mb);
    while (!w.err && !w.fin) {
      const el = performance.now() - t0;
      if (!w.po && el > 8000) break;                          // no observer: go by the chip after 8 s
      if (!w.presign && el > 15000) break;                    // Hark changed how it uploads: go by the chip
      if (el > limit) { w.stop(); vnRemoveChip(f.name); return { ok: false, err: "Upload not finished after " + Math.round(el / 1000) + " s (" + window.__hbmVoiceSize(f.blob.size) + "): slow connection? Draft kept, press Send to retry" }; }
      if (!vnChip(f.name, scope)) { w.stop(); return { ok: false, err: "Upload failed: the file was removed from the message box" }; }
      vnStatus("Uploading " + window.__hbmVoiceSize(f.blob.size) + "… " + Math.round(el / 1000) + " s");
      await vnWait(250);
    }
    w.stop();
    if (w.err) { vnRemoveChip(f.name); return { ok: false, other: !!w.presign && w.presign >= 400, err: w.err }; }
    await vnWait(w.fin ? 300 : 1500);
    return { ok: true, uploaded: !!w.fin };
  }
  // attach + send + confirm in THIS tab; {ok, msgId, name, bytes} or {ok:false, err}
  async function vnDeliver(d, key, files) {
    if (d.tag && vnTag && d.tag !== vnTag) return { ok: false, err: "Profile changed: this note belongs to another profile" };
    const here = location.href.split("#")[0];
    if (here !== d.url) return { ok: false, err: "Chat changed: this note was recorded in " + (d.title || "another chat") + " (" + d.url.replace("https://hark.com", "") + "). Open that chat again and press Send." };
    if (/sign-?in|login/i.test(location.pathname)) return { ok: false, err: "Not signed in to Hark" };
    const prior = vnPosted(d);
    if (prior) return { ok: true, msgId: prior.e.getAttribute("data-message-id") || "", name: prior.name, already: true };   // an earlier try went out
    const ed = document.querySelector("textarea[data-testid=chat-input]");
    if (!ed) return { ok: false, err: "Chat not found: no Hark message box in this tab" };
    const locked = ed.disabled || ed.readOnly || !!ed.closest("[inert],[aria-disabled=true],fieldset[disabled]");
    if (locked) {
      const lim = /reached your (daily |weekly |monthly |usage )*limit/i.test(document.body.innerText || document.body.textContent || "");
      return { ok: false, err: lim ? "Not sent: Hark usage limit reached (message box locked)" : "Not sent: Hark message box is locked" };
    }
    const pillBox = ed.closest("[data-composer-pill]");
    const scope = (pillBox && pillBox.parentElement) || document;
    // v1.0.25: what is already in Hark's message box. Our own file of THIS draft + parts (pressed twice, or Hark kept
    // the box over a reload) is never attached again; an older version of this draft (resumed since) is replaced.
    const own = "voice-note-" + d.id + "-", base = own + d.segs + ".";
    const chips0 = vnBoxChips(scope);
    const mine = chips0.find(n => n.startsWith(base));            // v1.0.34: already in the box -> not attached again, sent below
    const stale = chips0.filter(n => n.startsWith(own) && n !== mine);
    for (const n of stale) vnRemoveChip(n);
    for (let i = 0; i < 20 && stale.some(n => vnChip(n, scope)); i++) await vnWait(150);
    const others = chips0.filter(n => !n.startsWith(own)), text = (ed.value || "").trim();
    // v1.0.34: the user's own attachments / text in the box go in the SAME message: the note is added, every upload in
    // the box must finish, then Hark's Send is pressed once (v1.0.25-v1.0.33 only attached it: "📎 Attached")
    const together = others.length > 0 || !!text;
    const sendBtn = () => Array.from((pillBox || document).querySelectorAll("button[aria-label]")).find(b => /^send message$/i.test(b.getAttribute("aria-label") || "") && !b.disabled && shown(b)) || null;
    if (vnStopBtn(pillBox || document) && !sendBtn()) return { ok: false, err: VN_BUSY };
    let f = null, at = null;
    if (mine) f = { name: mine, blob: { size: 0 }, ext: mine.split(".").pop(), had: true };
    else {
      for (const cand of files) {
        vnStatus("Uploading " + window.__hbmVoiceSize(cand.blob.size) + "…");
        at = await vnAttach(cand, scope, pillBox);
        if (at.ok) { f = cand; break; }
        if (!at.other) return at;                               // a real upload problem: do not try another format
      }
    }
    if (!f) return at || { ok: false, err: "Upload failed" };
    const takeOut = () => { if (!f.had) vnRemoveChip(f.name); };
    if (location.href.split("#")[0] !== d.url) { takeOut(); return { ok: false, err: "Chat changed while sending: nothing sent" }; }
    if (together) {
      // every upload in the box (the user's own files too) finished before Send; nothing of theirs got lost
      const pending = () => !!scope.querySelector("[data-testid=carousel] [aria-busy=true], [data-testid=carousel] [role=progressbar], [data-testid=carousel] progress");
      const tw = Date.now();
      while (pending() && Date.now() - tw < 600000) { vnStatus("Waiting for the uploads in Hark's box… " + Math.round((Date.now() - tw) / 1000) + " s"); await vnWait(250); }
      if (pending()) { takeOut(); return { ok: false, err: "Not sent: the other uploads in Hark's message box did not finish in 10 min. Draft kept, press Send to retry" }; }
      await vnWait(300);
      const now = vnBoxChips(scope);
      if (!now.includes(f.name)) return { ok: false, err: "Not sent: the voice note is not in Hark's message box after the upload. Draft kept, press Send to try again" };
      const lost = others.filter(n => !now.includes(n));
      if (lost.length) { takeOut(); return { ok: false, err: "Not sent: Hark's message box dropped " + lost[0] + (lost.length > 1 ? " (+" + (lost.length - 1) + ")" : "") + " when the voice note was added. Attach it again, then press Send (draft kept)" }; }
      if (text && (ed.value || "").trim() !== text) { takeOut(); return { ok: false, err: "Not sent: Hark changed the typed text when the voice note was added. Check it, then press Send (draft kept)" }; }
    }
    let btn = null;
    for (let i = 0; i < 40 && !btn; i++) { btn = sendBtn(); if (!btn) await vnWait(150); }
    if (!btn) { takeOut(); return { ok: false, err: vnStopBtn(pillBox || document) ? VN_BUSY : "Not sent: Hark's Send button did not get ready" }; }
    const list = document.querySelector("[data-testid=message-list]");
    const ids = () => list ? Array.from(list.querySelectorAll("[data-entry-kind]")).map(e => e.getAttribute("data-message-id") || "") : [];
    const beforeIds = new Set(ids());
    vnStatus("Sending…");
    window.__hbmVoiceClicks = (window.__hbmVoiceClicks || 0) + 1;
    btn.click();
    let clicks = 1;
    const t1 = Date.now(), TO = Object.assign({ confirm: 90000, reclick: 12000 }, window.__hbmVoiceTimeouts || {});
    while (Date.now() - t1 < TO.confirm) {
      await vnWait(500);
      const e = vnInChat(f.name);
      if (e && !beforeIds.has(e.getAttribute("data-message-id") || "")) return { ok: true, msgId: e.getAttribute("data-message-id") || "", name: f.name, bytes: f.blob.size, ext: f.ext, together, others: others.length, text: !!text };
      const fresh = ids().filter(x => x && !beforeIds.has(x));
      const inBox = !!vnChip(f.name, scope);
      // Hark ignored the press (file still in the box, nothing new in the chat, no run started): press once more
      if (clicks === 1 && inBox && !fresh.length && Date.now() - t1 > TO.reclick && !vnStopBtn(pillBox || document) && location.href.split("#")[0] === d.url) {
        const b2 = sendBtn();
        if (b2) { clicks = 2; window.__hbmVoiceClicks += 1; b2.click(); }
      }
      vnStatus((inBox ? "Sending… " : "Confirming… ") + Math.round((Date.now() - t1) / 1000) + " s");
    }
    if (vnChip(f.name, scope)) {
      vnRemoveChip(f.name);
      if (liveRun().length) return { ok: false, err: VN_BUSY };
      return { ok: false, err: "Send failed: Hark did not post the voice note (" + window.__hbmVoiceSize(f.blob.size) + ", Send pressed " + clicks + "x, the file stayed in the box). Draft kept, press Send to retry" };
    }
    return { ok: false, err: "Not confirmed in the chat after " + Math.round(TO.confirm / 1000) + " s (draft kept; Send again checks the chat first, never twice)" };
  }
  async function vnSend() {
    if (vnS.st === "recording" && vnS.locked) vnPauseLocked();      // Send in locked mode = stop + send
    vnPreviewStop();
    if (vnS.st !== "paused" || !vnS.draft || !(vnS.draft.dur > 0)) return;
    const d = Object.assign({}, vnS.draft), key = d.id + "." + d.segs;
    if ((window.__hbmVoiceSending || {})[key]) return;
    vnDispatch({ t: "send" });
    if (vnS.st !== "sending" || vnS.sending !== key) return;
    window.__hbmVoiceSending = Object.assign(window.__hbmVoiceSending || {}, { [key]: Date.now() });
    await vnSaveQ;                                           // the draft is saved before anything is attached
    const base = "voice-note-" + d.id + "-" + d.segs;
    const wav = { blob: new Blob([window.__hbmVoiceWav(vnPcm, VN_RATE)], { type: "audio/wav" }), name: base + ".wav", type: "audio/wav", ext: "wav" };
    const files = [];
    if (vnOpusOk !== false && !window.__hbmVoiceNoOpus) {
      vnStatus("Compressing…");
      try { const b = await vnEncodeOpus(vnPcm); files.push({ blob: b, name: base + ".ogg", type: "audio/ogg", ext: "ogg" }); }
      catch (e) { vnEncErr = String((e && e.message) || e).slice(0, 80); }
    }
    files.push(wav);                                         // fallback when the Opus file cannot be made or Hark refuses it
    let r;
    try { r = await vnDeliver(d, key, files); } catch (e) { r = { ok: false, err: "Send failed: " + String((e && e.message) || e).slice(0, 80) }; }
    delete window.__hbmVoiceSending[key];
    vnSendSub = "";
    if (r.ok && r.attached) {
      // added to Hark's box next to the user's attachment(s) / text; NOT posted. The draft stays saved until the
      // message is seen in the chat, so a removed file, a reload or a failed post never loses the recording.
      const af = files.find(x => x.name === r.name);
      vnAttBlob = af ? af.blob : null; vnAttGoneT = 0;
      vnDispatch({ t: "attach_ok", key, name: r.name, bytes: r.bytes || (af ? af.blob.size : 0), warn: r.warn || "", at: Date.now() });
      vnRender();
    } else if (r.ok) {
      const sentF = files.find(x => x.name === r.name) || files[0];
      try { if (vnSentUrl) URL.revokeObjectURL(vnSentUrl); vnSentUrl = URL.createObjectURL(sentF.blob); vnSentAudio = new Audio(vnSentUrl); } catch (e) {}
      vnDispatch({ t: "send_ok", key, msgId: r.msgId, name: r.name, bytes: r.bytes || (r.already ? 0 : sentF.blob.size), together: !!r.together });
      vnClearSaved(d);                                         // confirmed in the chat: the saved draft is done
      vnPcm = []; vnDoneT = Date.now() + 12000;
    } else vnDispatch({ t: "send_fail", key, err: r.err });
    try {
      chrome.runtime.sendMessage({ type: "voice_result", result: { ok: !!r.ok, err: r.err || "", msgId: r.msgId || "", name: r.name || "", already: !!r.already,
        attached: !!r.attached, together: !!r.together, others: r.others || 0, text: !!r.text, warn: r.warn || "",
        bytes: r.bytes || 0, wav_bytes: wav.blob.size, enc_err: vnEncErr,
        tag: d.tag, url: d.url, key: d.key, dur: d.dur, segs: d.segs, send_key: key, at: Date.now() } });
    } catch (e) {}
  }
  // ---- v1.0.26 Phone Link: a note recorded on the user's phone (webm/opus from Android Chrome, mp4/aac from iOS) ----
  // decoded by this page (OfflineAudioContext at 16 kHz), encoded with the same Opus encoder as a tile note (WAV
  // fallback) and delivered by vnDeliver: auto-send into an empty box, attach-only next to the user's text / files,
  // never twice (voice-note-ph<vid>-1.* is looked for in the chat first), confirmed by the posted message.
  const vnPhoneBusy = {};
  function vnPhoneResult(m, o) {
    try { chrome.runtime.sendMessage({ type: "voice_result", result: Object.assign({ phone: true, phone_vid: String(m.vid || ""), tag: m.tag || "", url: String(m.url || "").split("#")[0], segs: 1, at: Date.now() }, o) }); } catch (e) {}
  }
  // float channels at any rate -> mono Int16 at 16 kHz (pure, unit tested)
  window.__hbmPhonePcm = function (chans, rate) {
    const n = chans.length ? chans[0].length : 0, mono = new Float32Array(n);
    for (let i = 0; i < n; i++) { let x = 0; for (const c of chans) x += c[i]; mono[i] = x / chans.length; }
    return window.__hbmVoiceResample([mono], rate || VN_RATE, VN_RATE);
  };
  window.__hbmB64Bytes = function (b64) {
    const s = atob(b64 || ""), u = new Uint8Array(s.length);
    for (let i = 0; i < s.length; i++) u[i] = s.charCodeAt(i);
    return u;
  };
  async function vnPhoneDecode(b64, mime) {
    const u = window.__hbmB64Bytes(b64);
    if (!u.length) throw new Error("empty upload");
    const ctx = new OfflineAudioContext(1, 1, VN_RATE);
    const ab = await ctx.decodeAudioData(u.buffer.slice(0));
    const chans = []; for (let c = 0; c < ab.numberOfChannels; c++) chans.push(ab.getChannelData(c));
    const pcm = window.__hbmPhonePcm(chans, ab.sampleRate);
    return { pcm, dur: pcm.length / VN_RATE, rate: ab.sampleRate, mime };
  }
  function vnPhoneWatch(m, name) {
    // attach-only: the user posts it with Hark's own Send; report it once it shows up in the chat (or was taken out)
    const t0 = Date.now(); let gone = 0;
    const id = setInterval(() => {
      if (hbmDead || Date.now() - t0 > 900000) return clearInterval(id);
      const e = vnInChat(name);
      if (e) { clearInterval(id); return vnPhoneResult(m, { ok: true, posted: true, name, msgId: e.getAttribute("data-message-id") || "" }); }
      const sc = vnBoxScope();
      if (sc && vnBoxChips(sc).includes(name)) { gone = 0; return; }
      if (!gone) { gone = Date.now(); return; }
      if (Date.now() - gone > 10000) { clearInterval(id); vnPhoneResult(m, { ok: false, err: "The voice note was taken out of Hark's message box (not posted)", name }); }
    }, 1000);
  }
  async function vnPhone(m) {
    const vid = String(m.vid || "");
    if (!/^[a-f0-9]{8,32}$/.test(vid) || vnPhoneBusy[vid]) return;
    vnPhoneBusy[vid] = Date.now();
    try {
      // a tile note being sent in this tab right now goes first (one upload at a time in Hark's box)
      for (let i = 0; i < 240 && Object.keys(window.__hbmVoiceSending || {}).length; i++) await vnWait(500);
      let dec;
      try { dec = await vnPhoneDecode(m.b64, m.mime); }
      catch (e) { return vnPhoneResult(m, { ok: false, err: "Could not read the phone recording (" + (m.mime || "?") + "): " + String((e && e.message) || e).slice(0, 80) }); }
      if (!(dec.dur >= VN_MIN_SEG)) return vnPhoneResult(m, { ok: false, err: "The phone recording is empty (" + dec.dur.toFixed(1) + " s)" });
      if (dec.dur > VN_MAX_S + 2) return vnPhoneResult(m, { ok: false, err: "The phone recording is too long (" + Math.round(dec.dur) + " s, max " + VN_MAX_S + " s)" });
      const d = { id: "ph" + vid, segs: 1, url: String(m.url || "").split("#")[0], tag: m.tag || "", title: m.title || "", dur: dec.dur, key: "" };
      const base = "voice-note-" + d.id + "-1", key = d.id + ".1", files = [];
      let encErr = "";
      if (vnOpusOk !== false && !window.__hbmVoiceNoOpus) {
        try { files.push({ blob: await vnEncodeOpus([dec.pcm]), name: base + ".ogg", type: "audio/ogg", ext: "ogg" }); }
        catch (e) { encErr = String((e && e.message) || e).slice(0, 80); }
      }
      const wav = new Blob([window.__hbmVoiceWav([dec.pcm], VN_RATE)], { type: "audio/wav" });
      files.push({ blob: wav, name: base + ".wav", type: "audio/wav", ext: "wav" });
      window.__hbmVoiceSending = Object.assign(window.__hbmVoiceSending || {}, { [key]: Date.now() });
      let r;
      try { r = await vnDeliver(d, key, files); }
      catch (e) { r = { ok: false, err: "Send failed: " + String((e && e.message) || e).slice(0, 80) }; }
      finally { delete window.__hbmVoiceSending[key]; vnSendSub = ""; vnRender(); }
      window.__hbmPhoneLast = { vid, r, dur: dec.dur, rate: dec.rate, at: Date.now() };
      vnPhoneResult(m, { ok: !!r.ok, err: r.err || "", msgId: r.msgId || "", name: r.name || "", already: !!r.already, attached: !!r.attached, together: !!r.together,
        others: r.others || 0, text: !!r.text, warn: r.warn || "", bytes: r.bytes || 0, wav_bytes: wav.size, enc_err: encErr, dur: dec.dur, src_rate: dec.rate });
      if (r.ok && r.attached && r.name) vnPhoneWatch(m, r.name);
    } finally { delete vnPhoneBusy[vid]; }
  }
  // ---- v1.0.34 Phone Link: a MESSAGE from the phone's composer: text + attachments (+ the phone's voice note) ----
  // posted as ONE Hark message: every file goes through this chat's own attach input (vnAttach: waits until Hark has
  // really uploaded it), the text is put in the box as-is (no length cut), then Hark's Send is pressed once and the new
  // message is confirmed in the chat. One upload fails -> every file of this message is taken out again, nothing is
  // sent, the phone gets which file failed. Never twice (a message id is handled once per tab).
  const pmBusy = {}, pmDone = {};
  function pmCanon(s) { return (s || "").toLowerCase().replace(/[\s*_`#>\[\]\\|~-]/g, ""); }
  async function pmDeliver(m, items, text) {
    const url = String(m.url || "").split("#")[0];
    if (m.tag && vnTag && m.tag !== vnTag) return { ok: false, err: "Profile changed: this message belongs to another profile" };
    if (location.href.split("#")[0] !== url) return { ok: false, err: "Chat changed: open " + (m.title || "that chat") + " again on the PC and press Send" };
    if (/sign-?in|login/i.test(location.pathname)) return { ok: false, err: "Not signed in to Hark" };
    const ed = document.querySelector("textarea[data-testid=chat-input]");
    if (!ed) return { ok: false, err: "Chat not found: no Hark message box in this tab" };
    if (ed.disabled || ed.readOnly || !!ed.closest("[inert],[aria-disabled=true],fieldset[disabled]")) {
      const lim = /reached your (daily |weekly |monthly |usage )*limit/i.test(document.body.innerText || document.body.textContent || "");
      return { ok: false, err: lim ? "Hark usage limit reached (message box locked)" : "Hark message box is locked" };
    }
    const pillBox = ed.closest("[data-composer-pill]");
    const scope = (pillBox && pillBox.parentElement) || document;
    if (vnBoxChips(scope).length || (ed.value || "").trim())
      return { ok: false, err: "Hark's message box on the PC already has text or files: clear it, then press Send again" };
    const done = [];
    const undo = async () => { for (const n of done) vnRemoveChip(n); for (let i = 0; i < 20 && done.some(n => vnChip(n, scope)); i++) await vnWait(150); setValue(ed, ""); };
    for (const it of items) {
      let at = null, got = null;
      for (const f of it.cands) {
        at = await vnAttach(f, scope, pillBox);
        if (at.ok) { got = f; break; }
        if (!at.other) break;                                   // a real upload problem: no other format
      }
      if (!got) { await undo(); return { ok: false, file: it.label, err: it.label + ": " + ((at && at.err) || "upload failed") }; }
      done.push(got.name);
      if (location.href.split("#")[0] !== url) { await undo(); return { ok: false, err: "Chat changed while attaching: nothing sent" }; }
    }
    if (text) {
      setValue(ed, text);
      await vnWait(350);
      if (norm(edValue(ed)) !== norm(text)) { await undo(); return { ok: false, err: "The text could not be put into Hark's message box: nothing sent" }; }
    }
    const sendBtn = () => Array.from((pillBox || document).querySelectorAll("button[aria-label]")).find(b => /^send message$/i.test(b.getAttribute("aria-label") || "") && !b.disabled && shown(b)) || null;
    let btn = null;
    for (let i = 0; i < 40 && !btn; i++) { btn = sendBtn(); if (!btn) await vnWait(150); }
    if (!btn) { const busy = !!vnStopBtn(pillBox || document); await undo(); return { ok: false, err: busy ? "Hark is busy: the agent is still running. Nothing sent" : "Hark's Send button did not get ready: nothing sent" }; }
    const list = document.querySelector("[data-testid=message-list]");
    const ids = () => list ? Array.from(list.querySelectorAll("[data-entry-kind]")).map(e => e.getAttribute("data-message-id") || "") : [];
    const before = new Set(ids());
    window.__hbmPhoneMsgClicks = (window.__hbmPhoneMsgClicks || 0) + 1;
    btn.click();
    let clicks = 1;
    const t1 = Date.now(), TO = Object.assign({ confirm: 90000, reclick: 12000 }, window.__hbmVoiceTimeouts || {}), want = pmCanon(text);
    while (Date.now() - t1 < TO.confirm) {
      await vnWait(500);
      const e = done.length ? vnInChat(done[0]) : null;
      if (e && !before.has(e.getAttribute("data-message-id") || "")) return { ok: true, msgId: e.getAttribute("data-message-id") || "", files: done.length };
      if (!done.length && list) {
        const hit = Array.from(list.querySelectorAll("[data-entry-kind]")).find(x => !before.has(x.getAttribute("data-message-id") || "") && pmCanon(x.textContent).includes(want));
        if (hit) return { ok: true, msgId: hit.getAttribute("data-message-id") || "", files: 0 };
      }
      const inBox = done.length ? !!vnChip(done[0], scope) : norm(edValue(ed)) === norm(text);
      const fresh = ids().filter(x => x && !before.has(x));
      if (clicks === 1 && inBox && !fresh.length && Date.now() - t1 > TO.reclick && !vnStopBtn(pillBox || document) && location.href.split("#")[0] === url) {
        const b2 = sendBtn();
        if (b2) { clicks = 2; window.__hbmPhoneMsgClicks += 1; b2.click(); }
      }
    }
    return { ok: false, err: "Not confirmed in the chat after " + Math.round(TO.confirm / 1000) + " s (check the chat on the PC)" };
  }
  async function pmPhone(m) {
    const mid = String(m.vid || "");
    if (!/^[a-f0-9]{8,32}$/.test(mid) || pmBusy[mid]) return;
    if (pmDone[mid]) return vnPhoneResult(m, { ok: true, msg: true, already: true, msgId: pmDone[mid] });
    pmBusy[mid] = Date.now();
    try {
      for (let i = 0; i < 240 && Object.keys(window.__hbmVoiceSending || {}).length; i++) await vnWait(500);
      const items = [];
      for (const f of (m.files || [])) {
        const nm = String(f.name || "file"), ext = (nm.includes(".") ? nm.split(".").pop() : "").toLowerCase();
        items.push({ label: nm, cands: [{ blob: new Blob([window.__hbmB64Bytes(f.b64)], { type: f.mime || "application/octet-stream" }), name: nm, type: f.mime || "application/octet-stream", ext }] });
      }
      if (m.voice && m.voice.b64) {
        let dec;
        try { dec = await vnPhoneDecode(m.voice.b64, m.voice.mime); }
        catch (e) { return vnPhoneResult(m, { ok: false, msg: true, err: "Could not read the phone recording: " + String((e && e.message) || e).slice(0, 80) }); }
        const base = "voice-note-ph" + mid + "-1", cands = [];
        if (vnOpusOk !== false && !window.__hbmVoiceNoOpus) {
          try { cands.push({ blob: await vnEncodeOpus([dec.pcm]), name: base + ".ogg", type: "audio/ogg", ext: "ogg" }); } catch (e) {}
        }
        cands.push({ blob: new Blob([window.__hbmVoiceWav([dec.pcm], VN_RATE)], { type: "audio/wav" }), name: base + ".wav", type: "audio/wav", ext: "wav" });
        items.push({ label: "voice note", cands });
      }
      const key = "pm" + mid;
      window.__hbmVoiceSending = Object.assign(window.__hbmVoiceSending || {}, { [key]: Date.now() });
      let r;
      try { r = await pmDeliver(m, items, String(m.text || "")); }
      catch (e) { r = { ok: false, err: "Send failed: " + String((e && e.message) || e).slice(0, 80) }; }
      finally { delete window.__hbmVoiceSending[key]; }
      if (r.ok) pmDone[mid] = r.msgId || "sent";
      window.__hbmPhoneMsgLast = { mid, r, at: Date.now() };
      vnPhoneResult(m, { ok: !!r.ok, msg: true, err: r.err || "", file: r.file || "", msgId: r.msgId || "", files: r.files || 0 });
    } finally { delete pmBusy[mid]; }
  }
  window.__hbmVoice = function () { return { enabled: vnEnabled, st: vnS.st, draft: vnS.draft, err: vnS.err, tag: vnTag, attached: vnS.attached, samples: vnPcm.reduce((x, c) => x + c.length, 0) }; };
  window.__hbmVoiceSet = function (on) { vnEnabled = !!on; return vnRender(); };     // test hook
  try {
    if (chrome.storage && chrome.storage.local) {
      chrome.storage.local.get("hbm_bot").then(v => { vnEnabled = !!(v && v.hbm_bot); vnRender(); }).catch(() => {});
      chrome.storage.onChanged.addListener((ch, area) => { if (area === "local" && ch.hbm_bot) { vnEnabled = !!ch.hbm_bot.newValue; vnRender(); } });
    }
  } catch (e) {}
  setTimeout(() => { vnWho().then(() => vnRestore()); }, 50);               // after the first hark_state report; then a saved draft of this chat
  hbmEvery(vnUrlCheck, 500);
  hbmEvery(vnAttachedCheck, 500);
  hbmEvery(vnTick, 100);
  hbmEvery(() => { if (vnEnabled || vnS.st !== "idle") vnRender(); }, 500);
  window.addEventListener("resize", () => { if (!hbmDead) vnRender(); });
  hbmEvery(() => tick(false), 2000);
  // orphaned (the extension was reloaded / updated / removed): this copy can no longer save or report, stop it; the
  // service worker of the new version injects a fresh copy, which restores a saved draft of this chat
  hbmEvery(() => { if (!hbmAliveFn()) hbmStop("extension context gone"); }, 1500);
  hbmStops.push(() => {
    try { vnPreviewStop(); } catch (e) {}
    try { const seg = vnSeg; vnSeg = null; if (seg) { seg.stream.getTracks().forEach(x => x.stop()); seg.ctx.close(); } } catch (e) {}
    if (vnHost) vnHost.remove(); vnHost = null;
  });
  let lastMut = 0;
  const hbmMo = new MutationObserver(() => {
    if (hbmDead) return;
    const now = Date.now();
    if (now - lastMut > 700) { lastMut = now; tick(false); }  // run inline: timers are throttled in background tabs
    clearTimeout(window.__hbmT); window.__hbmT = setTimeout(() => tick(false), 800);
    if (botEnabled || botShown) { clearTimeout(window.__hbmBT); window.__hbmBT = setTimeout(botUpdate, 120); }
  })
    .observe(document.documentElement, { subtree: true, childList: true, characterData: true });
  tick(true);
})();
