"""Real Windows E2E: Get Note -> Closed Profiles + Live Usage Monitor (isolated APPDATA, port 47997, two signed-in
Cent profile copies: uma001 = project chat, umb001 = normal Chat).
usage: python um_e2e.py <code_root> <out_dir> <phase1|phase2> <base|fixed>"""
import json, os, sys, time, shutil, re, urllib.request
sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT, PHASE, MODE = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
SRC = {"uma001": r"D:\hbm_um\profiles\umA", "umb001": os.environ.get("UMB_SRC") or r"D:\hbm_um\profiles\umB"}
NAMES = {"uma001": "ref A (project)", "umb001": "ref B (chat)"}
CDP = {"uma001": 9311, "umb001": 9312}
PROF = os.path.join(OUT, "profiles")
FIXED = MODE == "fixed"
if PHASE == "phase1":
    shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT, exist_ok=True)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming"); os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
sys.path.insert(0, ROOT)
PORT = 47997
import psutil
def kill_cents(paths):
    for x in psutil.process_iter(["name", "cmdline"]):
        try:
            if (x.info["name"] or "").lower() == "chrome.exe" and any(pp.lower() in " ".join(x.info["cmdline"] or []).lower() for pp in paths):
                x.kill()
        except Exception:
            pass
kill_cents([r"D:\hbm_um\profiles", PROF])
time.sleep(2)
from hark_manager import config
config.BRIDGE_PORT = PORT
SECF = os.path.join(OUT, "secrets_test.json")      # stands in for Windows Credential Manager across the restart
_mem = json.load(open(SECF)) if os.path.exists(SECF) else {}
def _setsec(n, v):
    _mem[n] = v
    json.dump(_mem, open(SECF, "w"))
config.get_secret = lambda n: _mem.get(n); config.set_secret = _setsec
_o = config.stamped
config.stamped = lambda fn, data: _o(fn, data).replace(b"47823", str(PORT).encode()) if fn in ("sw.js", "manifest.json") else _o(fn, data)
from hark_manager import bridge as bm
bm.BRIDGE_PORT = PORT
from hark_manager import chrome
import win32gui, win32con
LOGF = os.path.join(OUT, f"checks_{PHASE}.jsonl")
res = []
def check(n, ok, ev, status=None):
    st = status or ("PASS" if ok else "FAIL")
    res.append(st)
    line = f"{st} [{PHASE}] {n} :: {str(ev)[:600]}"
    print(line, flush=True)
    with open(LOGF, "a", encoding="utf-8") as f:
        f.write(json.dumps({"status": st, "check": n, "phase": PHASE, "ev": str(ev)[:2000]}, ensure_ascii=False) + "\n")
if PHASE == "phase1":
    skip = shutil.ignore_patterns("Cache", "Code Cache", "GPUCache", "DawnCache", "GrShaderCache", "ShaderCache", "Service Worker", "_hbm_bridge", "*.log", "LOCK", "lockfile", "Singleton*")
    for t, s in SRC.items():
        shutil.copytree(s, os.path.join(PROF, t), ignore=skip)
    os.makedirs(config.APPDATA, exist_ok=True); os.makedirs(config.LOCALDATA, exist_ok=True)
    st = dict(config.DEFAULTS)
    st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=True, keep_docked=True,
              managed_profiles=[{"id": t, "name": NAMES[t], "exe": CENT, "data_dir": os.path.join(PROF, t), "created": time.time(), "tagged": True} for t in SRC])
    if FIXED:
        st["usage_monitor"] = False
    json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv); app.setApplicationName(config.APP_TITLE); app.setQuitOnLastWindowClosed(False)
from hark_manager.ui import style
from hark_manager import core
ctl = core.Controller(); style.apply_theme("light")
from hark_manager.ui.main_window import MainWindow
win = MainWindow(ctl); win.resize(1500, 950); win.show()
page = win.profiles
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
def shot(name, w=None):
    path = os.path.join(OUT, name)
    try:
        w = w or win
        w.raise_(); w.activateWindow(); pump(0.8)
        l, t, r, b = win32gui.GetWindowRect(int(w.winId()))
        ImageGrab.grab(bbox=(max(l, 0), max(t, 0), r, b), all_screens=True).save(path)
    except Exception as e:
        print("shot fail", name, e)
    return path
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
def api_usage(tag):
    t = hark_tab(tag)
    if not t:
        return None
    j = ev(t, "fetch('/api/billing/summary',{cache:'no-store'}).then(r=>r.json()).then(j=>j.meters.harkTokens)")
    return j
def tab_sig(tag):
    return [(t["id"], t["url"]) for t in tabs(CDP[tag])]
prof = {t: ctl.profile("hbm:" + t) for t in SRC}
P = os.path.join(OUT, "state.json")
saved = json.load(open(P, encoding="utf-8")) if os.path.exists(P) else {}
def log_lines(pat):
    try:
        return [l for l in open(config.LOG_PATH, encoding="utf-8") if re.search(pat, l)]
    except OSError:
        return []

def get_note(tags, label):
    recs = {}
    for t in tags:
        wait(lambda: ctl.bridge_live(prof[t]), 45)      # the harness waits for a fresh report (fair for base too)
        r, err = ctl.getnote.request(prof[t])
        recs[t] = r
        print("get note", t, r.get("status"), err, r.get("url"), flush=True)
    wait(lambda: all(recs[t]["status"] in ("saved", "failed") for t in tags), 330)
    out = {}
    for t in tags:
        r = recs[t]
        out[t] = {"status": r["status"], "reason": r.get("reason"), "purpose": r.get("purpose") or (r.get("cand") or [None, ""])[1],
                  "url": r.get("url"), "url_final": r.get("url_final", "")}
        print("get note result", label, t, out[t], flush=True)
    return out

def close_browsers():
    if win.mv:
        try:
            win.mv.close()
        except Exception:
            pass
    pump(2)
    for t in SRC:
        for h, _t in chrome.windows_for(prof[t]):
            win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
    pump(6)
    kill_cents([PROF])
    wait(lambda: not any(chrome.windows_for(prof[t]) for t in SRC), 20)
    ctl.refresh_windows(); pump(3)

def closed_texts():
    page.set_tab("closed"); pump(2)
    out = {}
    for t in SRC:
        w = page.items.get(prof[t].directory)
        if not w:
            out[t] = None
            continue
        txt = w.proj.text()
        if hasattr(w, "purpose") and w.purpose.isVisible():
            txt = (txt + " || " + w.purpose.text())
        out[t] = txt
    return out

if PHASE == "phase1":
    for t in SRC:
        ctl.open_in(prof[t], "https://hark.com/chat", extra=[f"--remote-debugging-port={CDP[t]}"])
    ok = wait(lambda: all(ctl.bridge_live(prof[t]) for t in SRC), 120)
    check("both signed-in Cent copies launched, bridge live", ok, {t: ctl.bridge_live(prof[t]) for t in SRC})
    # ref A into a real project chat (most recent project of that account)
    ta = hark_tab("uma001")
    purl = ""
    wait(lambda: bool((ctl.state.get(prof["uma001"].directory) or {}).get("projects")), 40)
    pl = (ctl.state.get(prof["uma001"].directory) or {}).get("projects") or []
    if pl:
        purl = "https://hark.com/project/" + pl[0]["id"]
    elif ta:
        cdp(ta, "Page.navigate", {"url": "https://hark.com/projects"}); pump(12)
        ta = hark_tab("uma001")
        pid = ev(ta, "(()=>{const e=document.querySelector('[data-project-id]');return e?e.getAttribute('data-project-id'):''})()") or ""
        if pid:
            purl = "https://hark.com/project/" + pid
    if ta and purl:
        cdp(ta, "Page.navigate", {"url": purl})
        wait(lambda: "/project/" in (hark_tab("uma001") or {}).get("url", ""), 30); pump(6)
    print("projects", pl[:3], flush=True)
    check("ref A is on a Project chat, ref B on normal Chat", bool(purl) and "/project/" in (hark_tab("uma001") or {}).get("url", "") and
          (hark_tab("umb001") or {}).get("url", "").startswith("https://hark.com/chat"),
          {"A": (hark_tab("uma001") or {}).get("url"), "B": (hark_tab("umb001") or {}).get("url")})
    wait(lambda: False, 6)
    win.open_multiview(); pump(25)
    mv = win.mv
    mv.refresh_all(); pump(4)
    shot("1_multiview_before.png", mv)
    if FIXED:
        # ---- Usage: monitor OFF, manual Refresh still checks ----
        before = {t: tab_sig(t) for t in SRC}
        fg0 = win32gui.GetForegroundWindow()
        n0 = len(log_lines(r"usage (uma001|umb001): daily used"))
        page.refresh_btn.click()
        ok = wait(lambda: all(ctl.usage.has(t) and ctl.usage.get(t).get("checked", 0) > time.time() - 120 for t in SRC), 90)
        check("Monitor OFF: manual Refresh reads usage for both profiles", ok,
              {t: ctl.usage.get(t) for t in SRC})
        api = {t: api_usage(t) for t in SRC}
        from hark_manager.usage import used_pct, reset_text
        cmp = {}
        for t in SRC:
            a, r = api[t] or {}, ctl.usage.get(t)
            cmp[t] = {"api_daily_used": used_pct(a.get("dailyUsed"), a.get("dailyLimit")), "mgr_daily_used": r.get("daily_used"),
                      "api_month_used": used_pct(a.get("poolUsed"), a.get("poolLimit")), "mgr_month_used": r.get("monthly_used"),
                      "api_reset": (a.get("dailyResetsAt"), a.get("poolResetsAt")), "mgr_reset": (r.get("daily_reset"), r.get("monthly_reset")),
                      "card": ctl.usage.card_text(t)}
        check("Usage numbers + reset times == Hark billing data (both profiles)",
              all(c["api_daily_used"] is not None and c["mgr_daily_used"] is not None and abs(c["api_daily_used"] - c["mgr_daily_used"]) <= 1 and abs(c["api_month_used"] - (c["mgr_month_used"] or -99)) <= 1
                  and c["api_reset"] == c["mgr_reset"] for c in cmp.values()), cmp)
        pump(2)
        after = {t: tab_sig(t) for t in SRC}
        ids = lambda d: {t: sorted(i for i, _ in v) for t, v in d.items()}
        check("usage check kept tabs (same tab ids, nothing opened or closed)", ids(before) == ids(after), {"before": before, "after": after})
        mv.refresh_status(); pump(1)
        pane_txt = {ctl.profile(p.dir).tag: p.usage.text() for p in mv.panes}
        check("Multi-View compact 'D x% • M y% left'", all(pane_txt.get(t) == ctl.usage.compact_text(t) and re.match(r"^D \d+% \u2022 M \d+% left$", pane_txt.get(t) or "") for t in SRC), pane_txt)
        pa = next(p for p in mv.panes if ctl.profile(p.dir).tag == "uma001")
        pa.usage.click(); pump(1.2)
        pop = pa.usage.popup
        print("popup after click:", pop, getattr(pa.usage, "store", None) is not None, flush=True)
        ptxt = list(pop.texts) if pop else []
        shot("2_multiview_usage_popup.png", mv)
        if pop:
            pop.close(); pump(0.5)
        check("usage badge click: daily/monthly left + both reset times + Last checked",
              len(ptxt) >= 7 and ptxt[0] == "Hark usage" and ptxt[1].startswith("Daily ") and ptxt[2].startswith("Resets ") and ptxt[3].startswith("Monthly ")
              and ptxt[4].startswith("Resets ") and ptxt[5] == "Last checked", ptxt)
        # ---- monitor ON ----
        t_on = time.time()
        win.settings.t_usage.setChecked(True); pump(1)
        sj = json.load(open(config.SETTINGS_PATH, encoding="utf-8"))
        check("Settings toggle ON saved", sj.get("usage_monitor") is True and ctl.t_usage.isActive(), {"settings": sj.get("usage_monitor"), "timer": ctl.t_usage.isActive()})
        ok = wait(lambda: all(ctl.usage.get(t).get("checked", 0) > t_on for t in SRC), 60)
        check("ON: immediate check (new reading for both)", ok, {t: round(ctl.usage.get(t).get("checked", 0) - t_on, 1) for t in SRC})
        u_before_note = {t: dict(ctl.usage.get(t)) for t in SRC}
    # ---- Get Note on both ----
    gn = get_note(list(SRC), "first")
    saved["gn1"] = gn
    nf = json.load(open(os.path.join(config.APPDATA, "project_notes.json"), encoding="utf-8")) if os.path.exists(os.path.join(config.APPDATA, "project_notes.json")) else {}
    saved["notes_file_after_gn1"] = nf
    check("Get Note saved for both (Project + normal Chat)", all(gn[t]["status"] == "saved" for t in SRC), gn)
    check("fresh reply saved in project_notes.json under the right profile ID",
          all(any((c.get("purpose") or "") == gn[t]["purpose"] for c in ((nf.get("profiles") or {}).get(t, {}).get("chats") or {}).values()) for t in SRC if gn[t]["purpose"]) and all(gn[t]["purpose"] for t in SRC),
          {t: (nf.get("profiles") or {}).get(t) for t in SRC})
    mv.refresh_status(); pump(1)
    head = {ctl.profile(p.dir).tag: p.proj.text() for p in mv.panes}
    saved["mv_head"] = head
    check("Multi-View header shows each profile's exact reply", all(head.get(t) == "|  " + (gn[t]["purpose"] or "") and gn[t]["purpose"] for t in SRC), head)
    shot("3_multiview_after_getnote.png", mv)
    if FIXED:
        # ---- auto update after Hark's usage changed (Get Note used tokens) ----
        t_gn = time.time()
        ok = wait(lambda: all(ctl.usage.get(t).get("checked", 0) > t_gn for t in SRC), 75)
        apia = {t: api_usage(t) for t in SRC}
        from hark_manager.usage import used_pct
        diff = {t: {"before": (u_before_note[t].get("daily_used"), u_before_note[t].get("monthly_used")),
                    "after": (ctl.usage.get(t).get("daily_used"), ctl.usage.get(t).get("monthly_used")),
                    "api_now": (used_pct(apia[t]["dailyUsed"], apia[t]["dailyLimit"]), used_pct(apia[t]["poolUsed"], apia[t]["poolLimit"])) if apia[t] else None}
                for t in SRC}
        changed = any(d["before"] != d["after"] for d in diff.values())
        check("auto update (no Refresh) after Hark's reading changed", ok and all(d["after"] == d["api_now"] for d in diff.values()) and changed, diff,
              status=None if (changed or not ok) else "NOT RUN")
        times = [l[:19] for l in log_lines(r"usage uma001: daily used")]
        saved["usage_times_A"] = times
        # interval: two more monitor checks ~60 s apart
        n1 = len(log_lines(r"usage check uma001 queued \(monitor\)"))
        t1 = time.time()
        wait(lambda: len(log_lines(r"usage check uma001 queued \(monitor\)")) >= n1 + 2, 140)
        qs = [l[:19] for l in log_lines(r"usage check uma001 queued \(monitor\)")]
        import datetime as dt
        gaps = [(dt.datetime.strptime(qs[i], "%Y-%m-%d %H:%M:%S") - dt.datetime.strptime(qs[i - 1], "%Y-%m-%d %H:%M:%S")).seconds for i in range(1, len(qs))]
        check("background check every 60 s while ON", len(gaps) >= 2 and all(55 <= g <= 65 for g in gaps[-2:]), {"queued": qs[-4:], "gaps": gaps[-3:]})
        # ---- bridge reconnect ----
        stA = ctl.state.get(prof["uma001"].directory)
        stA["t"] = 0                       # bridge silent long enough -> the next report is a reconnect
        n2 = len(log_lines(r"usage check uma001 queued \(bridge reconnected\)"))
        tr = time.time()
        ok = wait(lambda: len(log_lines(r"usage check uma001 queued \(bridge reconnected\)")) > n2 and ctl.usage.get("uma001").get("checked", 0) > tr, 70)
        check("bridge reconnect -> fresh usage check (simulated silence, real report)", ok, ctl.usage.get("uma001"))
        # ---- OFF: no background checks, manual Refresh works ----
        win.settings.t_usage.setChecked(False); pump(1)
        sj = json.load(open(config.SETTINGS_PATH, encoding="utf-8"))
        k0 = len(log_lines(r"usage check (uma001|umb001) queued \(monitor"))
        r0 = len(log_lines(r"usage (uma001|umb001): daily used"))
        pump(72)
        k1 = len(log_lines(r"usage check (uma001|umb001) queued \(monitor"))
        check("Toggle OFF: saved, no background check for 72 s", sj.get("usage_monitor") is False and not ctl.t_usage.isActive() and k1 == k0,
              {"settings": sj.get("usage_monitor"), "timer": ctl.t_usage.isActive(), "monitor_checks_in_72s": k1 - k0})
        tm = time.time()
        page.refresh_btn.click()
        ok = wait(lambda: all(ctl.usage.get(t).get("checked", 0) > tm for t in SRC), 90)
        check("Toggle OFF: manual Refresh still updates usage", ok, {t: round(ctl.usage.get(t).get("checked", 0) - tm, 1) for t in SRC})
        win.settings.t_usage.setChecked(True); pump(1)      # leave ON: phase2 checks it is restored after restart
        # ---- billing SCREEN compare (background tab opened by the TEST only, then closed) ----
        scr = {}
        for t in SRC:
            ht = hark_tab(t)
            try:
                r0 = cdp(ht, "Target.createTarget", {"url": "https://hark.com/settings/billing", "background": True})
                tid = r0.get("targetId")
                pump(14)
                tgt = next(x for x in tabs(CDP[t]) if x["id"] == tid)
                txt = ev(tgt, "document.body.innerText")
                cdp(ht, "Target.closeTarget", {"targetId": tid})
            except Exception as e:
                txt = f"ERR {e!r}"
            m = re.search(r"(\d+)% of daily limit used.*?(\d+)% of monthly limit used.*?Daily resets\s*(.+?)\s*Monthly resets\s*(.+?)(\n|$)", txt or "", re.S)
            r = ctl.usage.get(t)
            from hark_manager.usage import reset_text
            raw = [ln.strip() for ln in (txt or "").splitlines() if re.search(r"%|reset|left|used", ln, re.I)][:12]
            scr[t] = {"raw": raw, "screen": m.groups()[:4] if m else (txt or "")[:200], "mgr": (r.get("daily_used"), r.get("monthly_used"), reset_text(r.get("daily_reset")), reset_text(r.get("monthly_reset"))),
                      "mgr_left": ctl.usage.card_text(t)}
        def same(s):
            if not isinstance(s["screen"], tuple):
                return False
            a, b, c, d = s["screen"]
            return abs(int(a) - s["mgr"][0]) <= 1 and abs(int(b) - s["mgr"][1]) <= 1 and c.strip() == s["mgr"][2] and d.strip() == s["mgr"][3]
        check("Usage == hark.com/settings/billing screen (used %, reset times; Left = 100 - used)", all(same(s) for s in scr.values()), scr)
        mv.refresh_status(); pump(1)
        shot("4_multiview_usage.png", mv)
        win.raise_(); page.set_tab("open"); pump(2)
        shot("5_profiles_cards_usage.png")
        cards = {t: (page.items[prof[t].directory].usage.text() if prof[t].directory in page.items else None) for t in SRC}
        check("Profiles card full-width 'Daily x% • Monthly y% left'", all(re.match(r"^Daily \d+% \u2022 Monthly \d+% left$", c or "") for c in cards.values()), cards)
    # ---- close -> Closed rows ----
    close_browsers()
    ct = closed_texts()
    saved["closed_after_close"] = ct
    shot("6_closed_after_close.png")
    check("Closed row 'Last Project' == exact Multi-View reply (no Refresh)", all(ct.get(t) == gn[t]["purpose"] and gn[t]["purpose"] for t in SRC), {"closed": ct, "replies": {t: gn[t]["purpose"] for t in SRC}})
    if FIXED:
        # a note saved while the Closed list is on screen shows up without Refresh / rebuild
        wB = page.items.get(prof["umb001"].directory)
        NEWB = "Test note: Closed row updates live without pressing Refresh."
        ctl.notes.save_purpose("umb001", "https://hark.com/chat/test-live", "Chat", NEWB, "t-live")
        ctl.getnote.changed.emit("umb001"); pump(1.5)
        wB2 = page.items.get(prof["umb001"].directory)
        check("Closed row updates live when a note is saved (same signal as Get Note, no Refresh)", wB2 is not None and wB2.proj.text() == NEWB, {"text": wB2.proj.text() if wB2 else None, "same_widget": wB is wB2})
        saved["B_expect"] = NEWB
    saved["A_expect"] = gn["uma001"]["purpose"]
    json.dump(saved, open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

if PHASE == "phase2":
    pump(4)
    if FIXED:
        check("restart: Live Usage Monitor ON restored", bool(ctl.settings["usage_monitor"]) and ctl.t_usage.isActive(), {"setting": ctl.settings["usage_monitor"], "timer": ctl.t_usage.isActive()})
        check("restart: saved usage reading + Last checked loaded", all(ctl.usage.has(t) and ctl.usage.get(t).get("checked") for t in SRC), {t: ctl.usage.card_text(t) for t in SRC})
    ct = closed_texts()
    shot("7_closed_after_restart.png")
    check("restart: Closed rows show the same notes", ct.get("uma001") == saved.get("A_expect") and ct.get("umb001") == saved.get("B_expect", saved.get("gn1", {}).get("umb001", {}).get("purpose")), {"closed": ct, "expect": (saved.get("A_expect"), saved.get("B_expect"))})
    # Launch from the Closed row opens the same profile
    rowA = page.items.get(prof["uma001"].directory)
    real_launch = ctl.open_in
    def open_dbg(p, url=None, new_window=False, extra=None):
        return real_launch(p, url, new_window, (extra or []) + [f"--remote-debugging-port={CDP.get(p.tag, 9319)}"])
    ctl.open_in = open_dbg
    tL = time.time()
    rowA.action.click()
    ok = wait(lambda: bool(chrome.windows_for(prof["uma001"])) and (ctl.state.get(prof["uma001"].directory) or {}).get("t", 0) > tL, 150)
    print("launch -> fresh bridge report after", round(time.time() - tL, 1), "s", flush=True)
    dirs = set()
    for x in psutil.process_iter(["name", "cmdline"]):
        try:
            cl = " ".join(x.info["cmdline"] or [])
            if (x.info["name"] or "").lower() == "chrome.exe" and "--user-data-dir=" in cl and PROF.lower() in cl.lower():
                dirs.add(re.sub(r"\s+/prefetch:\d+$", "", re.search(r"--user-data-dir=\"?([^\"]+?)\"?(\s--|$)", cl).group(1)).strip())
        except Exception:
            pass
    check("Launch from Closed row opens the same profile (user-data-dir)", ok and dirs == {prof["uma001"].data_dir}, {"live": ok, "dirs": list(dirs)})
    ctl.refresh_windows(); pump(3)
    if FIXED:
        tl = time.time()
        okU = wait(lambda: ctl.usage.get("uma001").get("checked", 0) > tl - 5, 75)
        check("after Launch: monitor reads usage for the reopened profile", okU, ctl.usage.get("uma001"))
    # back to its project chat and a NEW Get Note
    wait(lambda: bool(tabs(CDP["uma001"])), 30)
    ta = hark_tab("uma001")
    purl = (saved.get("gn1", {}).get("uma001", {}) or {}).get("url") or ""
    if not ta and purl and tabs(CDP["uma001"]):
        cdp(tabs(CDP["uma001"])[0], "Page.navigate", {"url": purl}); pump(14)
        ta = hark_tab("uma001")
    print("phase2 tabs", [x.get("url") for x in tabs(CDP["uma001"])], flush=True)
    if ta and purl:
        cdp(ta, "Page.navigate", {"url": purl}); pump(14)
    gn2 = get_note(["uma001"], "second")
    nf = json.load(open(os.path.join(config.APPDATA, "project_notes.json"), encoding="utf-8"))
    latestA = max(((c.get("at") or 0, c.get("purpose")) for c in nf["profiles"]["uma001"]["chats"].values()), default=(0, ""))
    check("new Get Note saved for the same profile ID", gn2["uma001"]["status"] == "saved" and latestA[1] == gn2["uma001"]["purpose"], {"gn2": gn2["uma001"], "latest": latestA})
    close_browsers()
    ct2 = closed_texts()
    shot("8_closed_after_new_note.png")
    check("Closed row of that profile shows the NEW note; other row unchanged", ct2.get("uma001") == gn2["uma001"]["purpose"] and ct2.get("umb001") == ct.get("umb001"), {"closed": ct2, "new": gn2["uma001"]["purpose"]})

kill_cents([PROF])
summ = {s: res.count(s) for s in ("PASS", "FAIL", "NOT RUN")}
print(f"SUMMARY {MODE} {PHASE} {summ}", flush=True)
os._exit(0)
