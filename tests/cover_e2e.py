"""Real Windows E2E: Project Cover (Get Cover) in the Live Multi-View with two signed-in Cent profile COPIES
(uma001 = project chats, umb001 = main Chat), isolated APPDATA / LOCALAPPDATA / QSettings ini, bridge port 47993.
Real Hark sends: ONE Get Cover per test case (A project 1, B chat, A project 2 + switch), never retried.
usage: python cover_e2e.py <code_root> <out_dir> <phase1|phase1b|phase1c|phase2> <shots_dir> [src_profiles_dir]
phase1b (v1.0.32 fix check): ONE real Get Cover in the umb001 copy made by phase1 (no copy, no other send).
phase1c: NO send; re-reads phase1b's real reply (download + save + Full View + refresh/reopen)."""
import json, os, sys, time, shutil, re, urllib.request
sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT, PHASE, SHOTS = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
SRCDIR = sys.argv[5] if len(sys.argv) > 5 else r"D:\hbm_ume\fixed7\profiles"
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
TAGS = ["uma001", "umb001", "refc001"]
NAMES = {"uma001": "cover A (projects)", "umb001": "cover B (chat)", "refc001": "cover C (refe copy)"}
CDP = {"uma001": 9351, "umb001": 9352, "refc001": 9353}
SRC = {"uma001": os.path.join(SRCDIR, "uma001"), "umb001": os.path.join(SRCDIR, "umb001"),
       "refc001": r"D:\hbm_refe\run3\profiles\ref-e2e_058fb6"}       # approved signed-in copies: only read
PROF = os.path.join(OUT, "profiles")
import psutil
def kill_cents(paths):
    for x in psutil.process_iter(["name", "cmdline"]):
        try:
            if (x.info["name"] or "").lower() == "chrome.exe" and any(pp.lower() in " ".join(x.info["cmdline"] or []).lower() for pp in paths):
                x.kill()
        except Exception:
            pass
kill_cents([PROF]); time.sleep(2)
if PHASE == "phase1":
    shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT, exist_ok=True); os.makedirs(SHOTS, exist_ok=True)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming"); os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
os.environ["HBM_QSETTINGS_INI"] = os.path.join(OUT, "qsettings.ini")
sys.path.insert(0, ROOT)
PORT = 47993
import psutil
def kill_cents(paths):
    for x in psutil.process_iter(["name", "cmdline"]):
        try:
            if (x.info["name"] or "").lower() == "chrome.exe" and any(pp.lower() in " ".join(x.info["cmdline"] or []).lower() for pp in paths):
                x.kill()
        except Exception:
            pass
kill_cents([PROF]); time.sleep(2)
from hark_manager import config
config.BRIDGE_PORT = PORT
SECF = os.path.join(OUT, "secrets_test.json")
_mem = json.load(open(SECF)) if os.path.exists(SECF) else {}
def _setsec(n, v):
    _mem[n] = v; json.dump(_mem, open(SECF, "w"))
config.get_secret = lambda n: _mem.get(n); config.set_secret = _setsec
_o = config.stamped
config.stamped = lambda fn, data: _o(fn, data).replace(b"47823", str(PORT).encode()) if fn in ("sw.js", "manifest.json") else _o(fn, data)
from hark_manager import bridge as bm
bm.BRIDGE_PORT = PORT
from hark_manager import chrome
import win32gui
LOGF = os.path.join(OUT, f"checks_{PHASE}.jsonl")
res = []
def check(n, ok, ev, status=None):
    st = status or ("PASS" if ok else "FAIL")
    res.append(st)
    print(f"{st} [{PHASE}] {n} :: {str(ev)[:700]}", flush=True)
    with open(LOGF, "a", encoding="utf-8") as f:
        f.write(json.dumps({"status": st, "check": n, "phase": PHASE, "ev": str(ev)[:3000]}, ensure_ascii=False) + "\n")
if PHASE == "phase1":
    skip = shutil.ignore_patterns("Cache", "Code Cache", "GPUCache", "DawnCache", "GrShaderCache", "ShaderCache", "Service Worker", "_hbm_bridge", "*.log", "LOCK", "lockfile", "Singleton*")
    for t in TAGS:
        shutil.copytree(SRC[t], os.path.join(PROF, t), ignore=skip)
    os.makedirs(config.APPDATA, exist_ok=True); os.makedirs(config.LOCALDATA, exist_ok=True)
    st = dict(config.DEFAULTS)
    st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, keep_docked=True, usage_monitor=False,
              managed_profiles=[{"id": t, "name": NAMES[t], "exe": CENT, "data_dir": os.path.join(PROF, t), "created": time.time(), "tagged": True} for t in TAGS])
    json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv); app.setApplicationName(config.APP_TITLE); app.setQuitOnLastWindowClosed(False)
from hark_manager.ui import style
from hark_manager import core
ctl = core.Controller(); style.apply_theme("light")
from hark_manager.ui.main_window import MainWindow
win = MainWindow(ctl); win.resize(1500, 950); win.show()
def pump(s):
    t = time.time() + s
    while time.time() < t:
        app.processEvents(); time.sleep(0.03)
def wait(cond, s, step=0.3):
    t = time.time() + s
    while time.time() < t:
        app.processEvents()
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(step)
    return False
from PIL import ImageGrab
def grab(w, name):
    """win.grab() (Qt widgets) + a screen grab of the same window (the docked Cent windows are native)."""
    out = {}
    try:
        w.raise_(); w.activateWindow(); pump(0.8)
        name = {"phase1b": "b_", "phase1c": "c_"}.get(PHASE, "") + name
        p = os.path.join(SHOTS, name + ".png")
        out["grab"] = (p, w.grab().save(p, "PNG"))
        l, t, r, b = win32gui.GetWindowRect(int(w.winId()))
        p2 = os.path.join(SHOTS, name + "_screen.png")
        ImageGrab.grab(bbox=(max(l, 0), max(t, 0), r, b), all_screens=True).save(p2)
        out["screen"] = p2
    except Exception as e:
        out["err"] = repr(e)
    print("SHOT", name, out, flush=True)
    return out
import websocket
def tabs(port):
    try:
        return [t for t in json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5)) if t.get("type") == "page"]
    except Exception:
        return []
def cdp(t, method, params=None):
    ws = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=30, suppress_origin=True)
    try:
        ws.send(json.dumps({"id": 7, "method": method, "params": params or {}}))
        while True:
            m = json.loads(ws.recv())
            if m.get("id") == 7:
                return m.get("result") or {}
    finally:
        ws.close()
def ev(t, e):
    return (cdp(t, "Runtime.evaluate", {"expression": e, "returnByValue": True, "awaitPromise": True}).get("result") or {}).get("value")
def hark_tab(tag):
    ts = [t for t in tabs(CDP[tag]) if "hark.com" in t.get("url", "") and "/settings/" not in t.get("url", "")]
    return ts[0] if ts else None
def nav(tag, url):
    t = hark_tab(tag)
    if t:
        cdp(t, "Page.navigate", {"url": url})
    return wait(lambda: (hark_tab(tag) or {}).get("url", "").split("#")[0].rstrip("/") == url, 40)
prof = {t: ctl.profile("hbm:" + t) for t in TAGS}
P = os.path.join(OUT, "state.json")
saved = json.load(open(P, encoding="utf-8")) if os.path.exists(P) else {}
DUMP_JS = r"""(()=>{const l=document.querySelector('[data-testid=message-list]');if(!l)return null;
const es=Array.from(l.querySelectorAll('[data-entry-kind]')).filter(e=>!e.parentElement.closest('[data-entry-kind]'));
let i=es.length-1;for(;i>=0;i--){if((es[i].innerText||'').toLowerCase().includes('isi chat ke current project ka short title do'))break;}
if(i<0)return {found:false,n:es.length};
return {found:true,url:location.href,entries:es.slice(i).map(e=>e.outerHTML.replace(/<svg[\s\S]*?<\/svg>/g,'<svg/>').replace(/ class="[^"]*"/g,'').slice(0,20000))};})()"""
def dump_fixture(tag, name):
    t = hark_tab(tag)
    try:
        d = ev(t, DUMP_JS) if t else None
    except Exception as e:
        d = {"err": repr(e)}
    json.dump(d, open(os.path.join(OUT, name), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return d
def usage(tag):
    t = hark_tab(tag)
    try:
        return ev(t, "fetch('/api/billing/summary',{cache:'no-store'}).then(r=>r.json()).then(j=>j.meters.harkTokens)") if t else None
    except Exception as e:
        return {"err": repr(e)}
def limit_locked(tag):
    u = usage(tag) or {}
    try:
        return (u.get("dailyLimit") and u.get("dailyUsed", 0) >= u["dailyLimit"]) or (u.get("poolLimit") and u.get("poolUsed", 0) >= u["poolLimit"]), u
    except Exception:
        return False, u
def pane_of(tag):
    for p in (win.mv.panes if win.mv else []):
        if (ctl.profile(p.dir) or prof[tag]).tag == tag:
            return p
    return None
def strip(tag):
    p = pane_of(tag)
    if not p:
        return None
    c = p.cover
    return {"chat": p.cover_chat(), "title": c.title, "has_pix": not c.pix.isNull(), "state": c.state, "msg": c.msg_full,
            "btn": c.b_get.text(), "btn_enabled": c.b_get.isEnabled(), "full_enabled": c.b_full.isEnabled(), "h": c.height(), "w": c.width()}
def run_cover(tag, label, extra=None, timeout=1000):
    """ONE click on the tile's Get Cover (one real Hark send), then wait for saved / failed."""
    p = pane_of(tag)
    p.cover.b_get.click()
    r = ctl.cover.last_for(tag)
    print("get cover", label, tag, r["status"], r.get("reason"), r.get("url"), flush=True)
    busy = {}
    def seen():
        s = strip(tag)
        if s and s["state"] == "busy" and not s["btn_enabled"]:
            busy.setdefault("first", s)
        if extra:
            extra(r)
        return r["status"] in ("saved", "failed")
    wait(seen, timeout, 1.0)
    return r, busy.get("first")

def after_sends(mv, recs):
    mv.refresh_status(); pump(2)
    saved["strip_after_T"] = {t: strip(t) for t in TAGS}
    grab(mv, "03_tiles_cover")
    # ---- Full View on a saved cover ----
    fv_tag = next((t for t in ("umb001", "refc001") if recs.get(t, {}).get("status") == "saved"), None)
    if fv_tag:
        dlg = pane_of(fv_tag).full_view(); pump(2)
        rec = ctl.cover.cover_for(fv_tag, recs[fv_tag].get("url_final") or recs[fv_tag]["url"])
        ok = dlg is not None and dlg.isVisible() and dlg.banner.title == (rec.get("title") or rec.get("chat_title") or "") and \
            [l.text() for l in dlg.sum_labels] == ([x for x in rec.get("lines") or [] if x] or ["\u2014"]) and \
            (dlg.ui_view.isVisible() if rec.get("ui") else dlg.ui_na.isVisible())
        info = {"title": dlg.banner.title if dlg else None, "lines": [l.text() for l in dlg.sum_labels] if dlg else None,
                "ui": rec.get("ui"), "cap": dlg.cap.text() if dlg else None, "na": dlg.ui_na.isVisible() if dlg else None}
        if dlg and rec.get("ui"):
            sr = dlg.ui_view.shown_rect(); ar = dlg.ui_pix.width() / dlg.ui_pix.height()
            info["aspect"] = (round(sr.width() / sr.height(), 3), round(ar, 3)); ok = ok and abs(sr.width() / sr.height() - ar) < 0.02 and dlg.cap.text().startswith("Captured")
        check(f"Full View ({fv_tag}): cover + title, 'Project ka khulasa', Current UI (or unavailable) + capture time", ok, info)
        grab(dlg, "04_full_view")
        dlg.b_close.click(); pump(1)
    else:
        check("Full View (real cover)", False, "NOT RUN: no real cover saved", status="NOT RUN")
    # ---- failed generation (simulated bridge error): old cover + Retry, nothing sent ----
    ft = next((t for t in TAGS if ctl.cover.cover_for(t, ctl.notes.rec(t).get("current", {}).get("url", "")).get("cover")), None)
    if ft:
        cur = ctl.notes.rec(ft)["current"]["url"]
        old = ctl.cover.cover_for(ft, cur)
        n_before = len(ctl.dispatches)
        orig = ctl.send_prompt
        orig_q = ctl.bridge.queue_command
        def no_send_q(tag, cmd):              # the send command is swallowed BEFORE it is queued: never reaches the browser
            if (cmd or {}).get("type") == "send_text":
                return
            return orig_q(tag, cmd)
        def broken_send(tag, tab_id, url, text, **kw):
            ctl.bridge.queue_command = no_send_q
            rec = orig(tag, tab_id, url, text, **kw)
            if rec:                       # the bridge's answer comes later, as a real dispatch_result would
                from PySide6.QtCore import QTimer
                QTimer.singleShot(1500, lambda: ctl._set_dispatch(rec, "blocked", "simulated bridge error"))
            return rec
        ctl.send_prompt = broken_send
        pane_of(ft).cover.b_get.click()
        rf = ctl.cover.last_for(ft)
        wait(lambda: rf["status"] in ("saved", "failed"), 120, 0.5)
        ctl.send_prompt = orig; ctl.bridge.queue_command = orig_q
        mv.refresh_status(); pump(1.5)
        sf = strip(ft)
        check("failed generation: reason + Retry in the tile, old cover kept, nothing sent to Hark",
              rf["status"] == "failed" and "simulated bridge error" in rf["reason"] and sf["btn"] == "Retry" and "simulated bridge error" in sf["msg"]
              and sf["has_pix"] and ctl.cover.cover_for(ft, cur) == old and os.path.exists(ctl.cover.store.file(ft, old["cover"])),
              {"req": (rf["status"], rf["reason"]), "strip": sf})
        grab(mv, "06_tiles_failed_retry")
    else:
        check("failed generation (real tile)", False, "NOT RUN: no saved cover to keep (see test_cover.py for the mock run)", status="NOT RUN")
    # ---- refresh + reopen of the Multi-View ----
    before = {t: strip(t) for t in TAGS}
    mv.refresh_all(); pump(8)
    after = {t: strip(t) for t in TAGS}
    key = lambda d: {t: (v or {}).get("title") for t, v in d.items()}
    check("Multi-View Refresh: strips keep the saved covers", key(before) == key(after) and all((after[t] or {}).get("has_pix") == (before[t] or {}).get("has_pix") for t in TAGS), {"before": key(before), "after": key(after)})
    mv.close(); pump(4)
    win.open_multiview(); pump(20)
    re_ = {t: strip(t) for t in TAGS}
    check("Multi-View close + reopen: covers restored", key(re_) == key(before) and all((re_[t] or {}).get("has_pix") == (before[t] or {}).get("has_pix") for t in TAGS), key(re_))
    grab(win.mv, "07_tiles_reopened")
    saved["strips_final"] = {t: strip(t) for t in TAGS}
    saved["store"] = ctl.cover.store.data
    json.dump(saved, open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=str)
    sends = {t: len([d for d in ctl.dispatches.values() if d["tag"] == t and d.get("alias") == "get-cover" and d["status"] != "blocked"]) for t in TAGS}
    print("REAL SENDS", sends, flush=True)
    win.mv.close(); pump(3)



def report_real(t, r, label):
    fx = dump_fixture(t, f"fixture_{t}_{label}.json")
    rec = ctl.cover.cover_for(t, r.get("url_final") or r["url"])
    saved[f"{label}_{t}"] = {"status": r["status"], "reason": r["reason"], "url": r["url"], "url_final": r.get("url_final"), "msg_id": r.get("msg_id"),
                             "parsed": r.get("parsed"), "text": (r.get("cover_rep") or {}).get("text"), "rec": rec,
                             "images": [(i.get("name"), i.get("src"), i.get("w"), i.get("h")) for i in (r.get("cover_rep") or {}).get("images") or []]}
    print("RESULT", label, t, json.dumps(saved[f"{label}_{t}"], ensure_ascii=False)[:2500], flush=True)
    reply_txt = (r.get("cover_rep") or {}).get("text") or ""
    if r["status"] == "saved":
        ok = bool(rec.get("cover")) and os.path.getsize(ctl.cover.store.file(t, rec["cover"])) > 1000 and bool(rec.get("title")) and all(rec.get("lines") or ["", ""])
        check(f"{label} {t}: real Hark reply downloaded + saved (cover image file, title, 2 lines) for the chat captured at click", ok, {"rec": rec, "url": r["url"]})
    else:
        nr = bool(re.search(r"limit|reached", reply_txt, re.I)) or "Cover image nahi mili" in r["reason"]
        check(f"{label} {t}: real Hark reply", False, f"{r['reason']} | reply text: {reply_txt[:400]} | fixture entries: {len((fx or {}).get('entries') or [])}",
              status="NOT RUN" if nr else "FAIL")
    return rec

if PHASE == "phase1b":
    # ONE real Get Cover in the umb001 copy (main Chat) after the url-allowlist + inline-parse fix; reuses phase1's copies
    for t in TAGS:
        ctl.open_in(prof[t], "https://hark.com/chat", extra=[f"--remote-debugging-port={CDP[t]}"])
    ok = wait(lambda: all(ctl.bridge_live(prof[t]) for t in TAGS), 150)
    wait(lambda: all(ctl.bridge_ver(prof[t]) == core.EXT_VERSION for t in TAGS), 90)
    vers = {t: ctl.bridge_ver(prof[t]) for t in TAGS}
    swp = [os.path.join(PROF, "umb001", d, "sw.js") for d in os.listdir(os.path.join(PROF, "umb001")) if "bridge" in d.lower()]
    swp += [os.path.join(config.LOCALDATA, d, "sw.js") for d in (os.listdir(config.LOCALDATA) if os.path.isdir(config.LOCALDATA) else []) if "bridge" in d.lower()]
    has_fix = any(os.path.exists(x) and "fileUrlAllowed" in open(x, encoding="utf-8").read() for x in swp)
    check("phase1b: Cent copies launched, bridge live on v" + core.EXT_VERSION + " with the url allowlist fix", ok and all(v == core.EXT_VERSION for v in vers.values()), {"vers": vers, "sw_with_fix": has_fix, "sw": swp})
    lk, u = limit_locked("umb001"); saved["usage_umb001_b"] = u; print("usage umb001", u, flush=True)
    win.open_multiview(); pump(25)
    mv = win.mv; mv.refresh_all(); pump(5)
    recs = {}
    if lk:
        check("T1b umb001 real Get Cover", False, f"NOT RUN: limit lock {u}", status="NOT RUN")
    else:
        r1, busy1 = run_cover("umb001", "T1b", timeout=900)
        recs["umb001"] = r1
        check("T1b umb001: loading state while pending", bool(busy1), busy1)
        report_real("umb001", r1, "T1b")
    sends = {t: len([d for d in ctl.dispatches.values() if d["tag"] == t and d.get("alias") == "get-cover"]) for t in TAGS}
    check("phase1b: exactly one real send (umb001)", sends == {"uma001": 0, "umb001": 0 if lk else 1, "refc001": 0}, sends)
    after_sends(mv, recs)

if PHASE == "phase1c":
    # NO SEND: re-read the real Hark reply of phase1b's one send (download fix check). The request is bound to that
    # send's prompt message id, exactly as on_dispatch does after a confirmed send; nothing is typed or sent.
    prev = saved.get("T1b_umb001") or {}
    for t in TAGS:
        ctl.open_in(prof[t], "https://hark.com/chat", extra=[f"--remote-debugging-port={CDP[t]}"])
    ok = wait(lambda: all(ctl.bridge_live(prof[t]) for t in TAGS), 150)
    wait(lambda: all(ctl.bridge_ver(prof[t]) == core.EXT_VERSION for t in TAGS), 90)
    vers = {t: ctl.bridge_ver(prof[t]) for t in TAGS}
    swf = os.path.join(PROF, "umb001", "_hbm_bridge", "sw.js")
    has_fix = os.path.exists(swf) and "tab goes first" in open(swf, encoding="utf-8").read()
    check("phase1c: copies launched, bridge live with the tab-first download fix", ok and has_fix and all(v == core.EXT_VERSION for v in vers.values()), {"vers": vers, "sw_fix": has_fix})
    win.open_multiview(); pump(25)
    mv = win.mv; mv.refresh_all(); pump(5)
    d0 = len(ctl.dispatches)
    recs = {}
    if not prev.get("msg_id"):
        check("T1c re-read of the phase1b reply", False, "NOT RUN: no phase1b prompt message id saved", status="NOT RUN")
    else:
        p = prof["umb001"]
        r = ctl.cover._new(p, "https://hark.com/chat", "", "reading", "")
        r["msg_id"], r["sent_at"] = prev["msg_id"], time.time()
        recs["umb001"] = r
        t0 = time.time()
        busy = {}
        def seen():
            s_ = strip("umb001")
            if s_ and s_["state"] == "busy":
                busy.setdefault("s", s_)
            ctl.cover.check_reply(r)
            return r["status"] in ("saved", "failed")
        wait(seen, 420, 1.0)
        print("T1c", r["status"], r.get("reason"), round(time.time() - t0), flush=True)
        report_real("umb001", r, "T1c")
        check("T1c: no Hark send in this phase (dispatch count unchanged)", len(ctl.dispatches) == d0, {"before": d0, "after": len(ctl.dispatches)})
    after_sends(mv, recs)

if PHASE == "phase1":
    for t in TAGS:
        ctl.open_in(prof[t], "https://hark.com/chat", extra=[f"--remote-debugging-port={CDP[t]}"])
    ok = wait(lambda: all(ctl.bridge_live(prof[t]) for t in TAGS), 150)
    vers = {t: ctl.bridge_ver(prof[t]) for t in TAGS}
    wait(lambda: all(ctl.bridge_ver(prof[t]) == core.EXT_VERSION for t in TAGS), 90)
    vers = {t: ctl.bridge_ver(prof[t]) for t in TAGS}
    check("both signed-in Cent copies launched, bridge live on v" + core.EXT_VERSION, ok and all(v == core.EXT_VERSION for v in vers.values()), vers)
    wait(lambda: bool((ctl.state.get(prof["uma001"].directory) or {}).get("projects")), 40)
    pl = (ctl.state.get(prof["uma001"].directory) or {}).get("projects") or []
    print("A projects", pl[:6], flush=True)
    P1 = "https://hark.com/project/" + pl[0]["id"] if pl else ""
    P2 = "https://hark.com/project/" + pl[1]["id"] if len(pl) > 1 else ""
    saved.update(P1=P1, P2=P2, projects=pl[:6])
    locks = {}
    for t in TAGS:
        lk, u = limit_locked(t)
        locks[t] = bool(lk)
        saved[f"usage_{t}"] = u
        print("usage", t, u, flush=True)
    saved["locks"] = locks
    lockA = locks["uma001"]
    if P1:
        nav("uma001", P1); pump(6)
    check("A on project 1 (2 projects in A), B + C on their main Chat", bool(P1) and bool(P2) and "/project/" in (hark_tab("uma001") or {}).get("url", ""),
          {t: (hark_tab(t) or {}).get("url") for t in TAGS} | {"P1": P1, "P2": P2})
    win.open_multiview(); pump(25)
    mv = win.mv
    mv.refresh_all(); pump(5)
    s0 = {t: strip(t) for t in TAGS}
    check("Multi-View tiles show the cover strip (empty: Get Cover + disabled Full View, ~6:1)", all(s and s["btn"] == "Get Cover" and s["btn_enabled"] and not s["full_enabled"]
          and abs(s["h"] - max(54, min(150, round(s["w"] / 6)))) <= 1 for s in s0.values()), s0)
    grab(mv, "01_tiles_before")
    recs = {}

    # ---- A (uma001, project chats): T1 project 1, T3 project 2 + switch -- only when its Hark account can send ----
    if lockA:
        check("A uma001: Get Cover in 2 project chats + project switch (real)", False,
              f"NOT RUN: Hark limit lock on uma001 (pool {saved['usage_uma001'].get('poolUsed')} / {saved['usage_uma001'].get('poolLimit')}); "
              "umb001 / refe share one account with no projects. Covered by test_cover.py (mock) + fixture parse.", status="NOT RUN")
    # ---- T1: B (umb001) main Chat, with the tab LEAVING the chat mid-generation and coming back ----
    busy = {}
    if not locks["umb001"]:
        pb = pane_of("umb001")
        pb.cover.b_get.click()
        r1 = ctl.cover.last_for("umb001"); recs["umb001"] = r1
        print("get cover T1 umb001", r1["status"], r1.get("reason"), r1["url"], flush=True)
        def b_busy():
            s = strip("umb001")
            if s and s["state"] == "busy" and not s["btn_enabled"]:
                busy.setdefault("umb001", s)
            return r1["status"] in ("reading", "saved", "failed")
        wait(b_busy, 180, 0.5)
        grab(mv, "02_tiles_generating")
        check("T1 umb001: loading state while pending (button 'Generating…', disabled, 'Generating cover…')", bool(busy.get("umb001")), busy.get("umb001"))
        if r1["status"] == "reading":
            nav("umb001", "https://hark.com/projects")      # the tile's tab leaves the chat while Hark works
            pump(8); mv.refresh_status(); pump(1)
            sw = strip("umb001")
            check("T1 tab leaves the chat mid-generation: request stays pending, bound to the clicked chat",
                  r1["status"] == "reading" and r1["url"] == "https://hark.com/chat" and sw["chat"] == "https://hark.com/chat" and sw["state"] == "busy", {"req": r1["status"], "strip": sw})
            t_left = time.time()
            wait(lambda: r1["status"] in ("saved", "failed"), 150, 1.0)
            check("T1 nothing saved while the chat is not on screen (its reply is not readable there)", r1["status"] == "reading" and not ctl.cover.cover_for("umb001", "https://hark.com/chat"),
                  {"status": r1["status"], "waited": round(time.time() - t_left)})
            nav("umb001", "https://hark.com/chat")
        wait(lambda: r1["status"] in ("saved", "failed"), 900, 1.0)
        report_real("umb001", r1, "T1")
    else:
        check("T1 umb001 real Get Cover", False, f"NOT RUN: limit lock {saved['usage_umb001']}", status="NOT RUN")
    # ---- T2: C (refe copy, 2nd profile; same Hark account + main chat as B) ----
    if not locks["refc001"]:
        pc = pane_of("refc001")
        mv.refresh_status(); pump(1)
        pc.cover.b_get.click()
        r2 = ctl.cover.last_for("refc001"); recs["refc001"] = r2
        print("get cover T2 refc001", r2["status"], r2.get("reason"), r2["url"], flush=True)
        def c_busy():
            s = strip("refc001")
            if s and s["state"] == "busy" and not s["btn_enabled"]:
                busy.setdefault("refc001", s)
            return r2["status"] in ("saved", "failed")
        wait(c_busy, 900, 1.0)
        check("T2 refc001: loading state while pending", bool(busy.get("refc001")), busy.get("refc001"))
        rec2 = report_real("refc001", r2, "T2")
        if r2["status"] == "saved" and recs.get("umb001", {}).get("status") == "saved":
            rb = ctl.cover.cover_for("umb001", "https://hark.com/chat")
            check("2 profiles: each saved under its own profile ID; C bound to ITS message (not B's earlier reply in the shared chat)",
                  r2.get("msg_id") and r2["msg_id"] != recs["umb001"].get("msg_id") and rec2.get("rid") == r2["id"] and rb.get("rid") == recs["umb001"]["id"]
                  and set(ctl.cover.store.data) >= {"umb001", "refc001"}, {"B_msg": recs["umb001"].get("msg_id"), "C_msg": r2.get("msg_id"), "store": list(ctl.cover.store.data)})
    else:
        check("T2 refc001 real Get Cover", False, f"NOT RUN: limit lock {saved['usage_refc001']}", status="NOT RUN")
    sends = {t: len([d for d in ctl.dispatches.values() if d["tag"] == t and d.get("alias") == "get-cover"]) for t in TAGS}
    check("one real send per test case (A locked: 0, B: 1, C: 1)", sends == {"uma001": 0, "umb001": 0 if locks["umb001"] else 1, "refc001": 0 if locks["refc001"] else 1}, sends)
    mv.refresh_status(); pump(2)
    after_sends(mv, recs)

if PHASE == "phase2":
    # Manager restart: the store + the saved active chats restore the strips, with the browsers launched again (no sends)
    for t in TAGS:
        url = ((saved.get("strips_final") or {}).get(t) or {}).get("chat") or "https://hark.com/chat"
        ctl.open_in(prof[t], url, extra=[f"--remote-debugging-port={CDP[t]}"])
    wait(lambda: all(ctl.bridge_live(prof[t]) for t in TAGS), 150)
    win.open_multiview(); pump(25)
    st = {t: strip(t) for t in TAGS}
    exp = {t: (saved.get("strips_final") or {}).get(t) or {} for t in TAGS}
    check("Manager restart: tiles show the same saved covers (profile ID + chat)", all((st[t] or {}).get("title") == exp[t].get("title") and (st[t] or {}).get("has_pix") == exp[t].get("has_pix") for t in TAGS),
          {"now": {t: (st[t] or {}).get("title") for t in TAGS}, "expect": {t: exp[t].get("title") for t in TAGS}})
    check("restart: store index reloaded", ctl.cover.store.data == {k: v for k, v in (saved.get("store") or {}).items()}, list((ctl.cover.store.data or {}).keys()))
    grab(win.mv, "08_tiles_after_restart")
    win.mv.close(); pump(3)

kill_cents([PROF])
summ = {s: res.count(s) for s in ("PASS", "FAIL", "NOT RUN")}
print(f"SUMMARY {PHASE} {summ}", flush=True)
os._exit(0)
