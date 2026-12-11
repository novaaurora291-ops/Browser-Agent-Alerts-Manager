"""Real Windows E2E for v1.0.18 Get Note spinner (Live Multi-View) + Auto Handoff, on COPIES of two closed signed-in
Cent test profiles (A raymond.chenrae, B uma001). Isolated APPDATA / LOCALAPPDATA, bridge port 47988, Multi-View
QSettings in an .ini (never the registry). Approved Hark traffic only: Get Note prompts (exactly one per profile per
test) and exactly ONE auto handoff prompt in B's test chat. Usage readings are INJECTED through the controller's real
bridge report handler; Running is simulated (Controller.is_working patched for the test profiles).
  phase1: launch A + B (docked, CDP for reading the chats), Multi-View; single Get Note on A (ring while pending, gone
          after save); Bulk Get Notes A + B (B's verify is held back so NOTHING is sent to B, then B's 10-min step
          limit is forced to expire: its ring clears while A's continues); Auto Handoff ON + fake low reading on B ->
          the prompt once in B's chat (exact text compared); recording getnote_spinner.mp4
  phase2: Manager restart: toggle restored ON, B low again -> no second send; toggle OFF + A low -> nothing sent
usage: python getnote_handoff_e2e.py <code_root> <out_dir> <phase1|phase2>"""
import json, os, re, shutil, subprocess, sys, time, uuid, datetime, urllib.request
sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT, PHASE = sys.argv[1], sys.argv[2], sys.argv[3]
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
SRC = {"db2948": r"D:\hbm_usage_left_test\run1\profiles\raymond-chenrae_db2948", "uma001": r"D:\hbm_usage_left_test\run1\profiles\uma001"}
A, B = "db2948", "uma001"
NAMES = {A: "raymond.chenrae", B: "ref A (fixed7)"}
CDP = {A: 9341, B: 9342}
PROF = os.path.join(OUT, "profiles")
if PHASE == "phase1":
    shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT, exist_ok=True)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming"); os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
os.environ["HBM_MUTE_SOUND"] = "1"
sys.path.insert(0, ROOT)
PORT = 47988
import psutil, win32gui
from PIL import ImageGrab, Image


def procs_by_dir():
    out = {}
    for x in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            cl = x.info["cmdline"] or []
            if (x.info["name"] or "").lower() != "chrome.exe":
                continue
            u = next((a.split("=", 1)[1].strip('"') for a in cl if a.startswith("--user-data-dir=")), None)
            if u and not any(a.startswith("--type=") for a in cl):
                out.setdefault(os.path.normcase(os.path.abspath(u)), []).append(x.info["pid"])
        except Exception:
            pass
    return out


def kill_ours():
    for x in psutil.process_iter(["name", "cmdline"]):
        try:
            if (x.info["name"] or "").lower() == "chrome.exe" and PROF.lower() in " ".join(x.info["cmdline"] or []).lower():
                x.kill()
        except Exception:
            pass


LOGF = os.path.join(OUT, f"checks_{PHASE}.jsonl")
res = []
def check(n, ok, ev="", status=None):
    st = status or ("PASS" if ok else "FAIL")
    res.append((n, st))
    print(f"{st} [{PHASE}] {n} :: {str(ev)[:900]}", flush=True)
    with open(LOGF, "a", encoding="utf-8") as f:
        f.write(json.dumps({"status": st, "check": n, "phase": PHASE, "ev": str(ev)[:4000]}, ensure_ascii=False) + "\n")


if PHASE == "phase1":
    busy = [v for v in SRC.values() if os.path.normcase(v) in procs_by_dir()]
    if busy:
        print("NOT RUN: source profile open in Cent (not touched):", busy, flush=True)
        os._exit(2)
    kill_ours(); time.sleep(1)
elif PHASE != "bot" and not os.path.exists(os.path.join(OUT, "phase1_done.json")):
    print("NOT RUN [phase2]: phase1 did not finish", flush=True)
    os._exit(2)
from hark_manager import config
config.BRIDGE_PORT = PORT
SECF = os.path.join(OUT, "secrets_test.json")
_mem = json.load(open(SECF)) if os.path.exists(SECF) else {}
def _setsec(n, v):
    _mem[n] = v
    json.dump(_mem, open(SECF, "w"))
config.get_secret = lambda n: _mem.get(n); config.set_secret = _setsec
_o = config.stamped
config.stamped = lambda fn, data: _o(fn, data).replace(b"47823", str(PORT).encode()) if fn in ("sw.js", "manifest.json") else _o(fn, data)
config.browser_profiles_dir = lambda: (os.makedirs(PROF, exist_ok=True), PROF)[1]
from hark_manager import bridge as bm
bm.BRIDGE_PORT = PORT
if PHASE == "phase1":
    skip = shutil.ignore_patterns("Cache", "Code Cache", "GPUCache", "DawnCache", "GrShaderCache", "ShaderCache", "Service Worker", "_hbm_bridge", "*.log", "LOCK", "lockfile", "Singleton*")
    for t, s in SRC.items():
        shutil.copytree(s, os.path.join(PROF, os.path.basename(s)), ignore=skip)
    os.makedirs(config.APPDATA, exist_ok=True); os.makedirs(config.LOCALDATA, exist_ok=True)
    st = dict(config.DEFAULTS)
    st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, keep_docked=True, usage_monitor=False,
              low_usage_sound=True, auto_handoff=False, restore_last_view=False,
              managed_profiles=[{"id": t, "name": NAMES[t], "exe": CENT, "data_dir": os.path.join(PROF, os.path.basename(SRC[t])),
                                 "created": time.time(), "tagged": True} for t in SRC])
    json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
from PySide6.QtWidgets import QApplication, QDialog
from PySide6.QtCore import Qt, QPoint, QRect, QSettings, QTimer
app = QApplication(sys.argv); app.setApplicationName(config.APP_TITLE); app.setQuitOnLastWindowClosed(False)
from hark_manager.ui import multiview
QS_INI = os.path.join(OUT, "multiview_qsettings.ini")
multiview.QSettings = lambda *a, **k: QSettings(QS_INI, QSettings.IniFormat)
_q = QSettings(QS_INI, QSettings.IniFormat); _q.setValue("multiview/layout", "2 Columns (Portrait)"); _q.sync()
from hark_manager.ui import style
from hark_manager import core, chrome, low_usage, auto_handoff
from hark_manager.low_usage_prompt import PROMPT
RUN = set()
_iw = core.Controller.is_working
core.Controller.is_working = lambda self, p: (p.tag in RUN) if p.tag in SRC else _iw(self, p)
ctl = core.Controller(); style.apply_theme("light")
from hark_manager.ui.main_window import MainWindow
win = MainWindow(ctl); win.resize(1500, 950); win.show()
prof = {p.tag: p for p in ctl.profiles}
import websocket


def pump(s):
    t = time.time() + s
    while time.time() < t:
        app.processEvents(); time.sleep(0.02)


def wait(cond, s, step=0.2):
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


def tabs(port):
    try:
        return [t for t in json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5)) if t.get("type") == "page"]
    except Exception:
        return []


def cdp_eval(t, e):
    ws = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=30, suppress_origin=True)
    try:
        ws.send(json.dumps({"id": 7, "method": "Runtime.evaluate", "params": {"expression": e, "returnByValue": True, "awaitPromise": True}}))
        while True:
            m = json.loads(ws.recv())
            if m.get("id") == 7:
                return ((m.get("result") or {}).get("result") or {}).get("value")
    finally:
        ws.close()


USER_JS = r"""(()=>{const l=document.querySelector('[data-testid=message-list]'); if(!l) return null;
const txt=el=>(el?(el.innerText||el.textContent||''):'').replace(/\s+\n/g,'\n').trim();
const isU=e=>{const k=(e.getAttribute('data-entry-kind')||'')+' '+(e.getAttribute('data-role')||'');
 if(/user|human|outgoing|self|me\b/i.test(k)) return true; if(/assistant|agent|bot|hark/i.test(k)) return false;
 if(e.querySelector('[data-testid=bubble-wrap-host]')) return false;
 if(e.querySelector('[data-testid=summary-card], [data-artifact-card], [data-testid=reply-chain]')||e.querySelector('[data-rich-entry]')||e.hasAttribute('data-rich-entry')) return false;
 if(!e.querySelector('[data-testid=bubble-wrap-host], button, input, form') && txt(e)) return true;
 return !!e.querySelector('[data-testid=message-text] > span:not([aria-hidden])');};
const es=[...l.querySelectorAll('[data-entry-kind]')].filter(e=>!e.parentElement.closest('[data-entry-kind]'));
return {url: location.href, users: es.filter(isU).map(e=>{const m=e.querySelector('[data-testid=message-text]')||e;
  return {id: e.getAttribute('data-message-id')||e.getAttribute('data-entry-id')||'', inner: m.innerText, text: m.textContent}})};})()"""


def chat_users(tag):
    """The user messages of the profile's ACTIVE Hark chat tab, read over CDP (the Manager does not use CDP)."""
    hu = ctl.getnote.active_chat(prof[tag])[2] if prof.get(tag) else ""
    ts = [t for t in tabs(CDP[tag]) if t.get("url", "").split("#")[0] == hu] or \
         [t for t in tabs(CDP[tag]) if re.match(r"https://hark\.com/(chat|project)", t.get("url", ""))]
    if not ts:
        return None
    try:
        return cdp_eval(ts[0], USER_JS)
    except Exception as e:
        return {"err": str(e)}


def n_prompt(cu, text):
    if not cu or not cu.get("users"):
        return 0
    k = auto_handoff.letters(text)
    return sum(1 for u in cu["users"] if auto_handoff.letters(u.get("inner") or "") == k)


def grab_widget(w, name):
    pump(0.4)
    path = os.path.join(OUT, name)
    w.grab().save(path)
    im = Image.open(path).convert("RGBA")
    bg = Image.new("RGBA", im.size, (246, 247, 248, 255)); bg.alpha_composite(im); bg.convert("RGB").save(path)
    return path


def shot_rect(name, rect):
    pump(0.2)
    l, t, r, b = rect
    ImageGrab.grab(bbox=(max(l, 0), max(t, 0), r, b), all_screens=True).convert("RGB").save(os.path.join(OUT, name), quality=88)


def reset_str(ts):
    lt = datetime.datetime.fromtimestamp(ts).astimezone()
    off = lt.utcoffset().total_seconds() / 60
    sign = "+" if off >= 0 else "-"
    off = abs(int(off))
    return lt.strftime("%a %Y-%m-%d ") + f"{int(lt.strftime('%I'))}:{lt.strftime('%M %p')} PKT (UTC{sign}{off // 60:02d}:{off % 60:02d})"


def inject(tag, d_left, m_left=70):
    ctl.usage_asked[tag] = time.time()
    ctl.handle_report({"tag": tag, "_auth": True, "email": "", "usage_result": {
        "id": f"us{int(time.time() * 1000)}", "via": "e2e", "status": 200, "at": time.time() * 1000,
        "usage": {"dailyUsed": 100 - d_left, "dailyLimit": 100, "poolUsed": 100 - m_left, "poolLimit": 100,
                  "dailyResetsAt": reset_str(time.time() + 8 * 3600), "poolResetsAt": reset_str(time.time() + 20 * 86400),
                  "plan": "free", "unlimited": False}}})
    pump(0.6)


def handoff_dispatches(tag=None):
    return [d for d in ctl.dispatches.values() if d.get("alias") == "auto-handoff" and (tag is None or d.get("tag") == tag)
            and not d.get("restored")]


def ready(tag):
    return ctl.bridge_live(prof[tag]) and bool(ctl.getnote.active_chat(prof[tag])[0])


def last_chat_url(t):
    """The newest hark.com chat this test copy visited (its Cent History db), so a relaunch shows the same chat."""
    import sqlite3
    src = os.path.join(prof[t].data_dir, "Default", "History")
    tmp = os.path.join(OUT, f"history_{t}.db")
    try:
        shutil.copy(src, tmp)
        con = sqlite3.connect(tmp)
        rows = con.execute("select url from urls where url like 'https://hark.com/chat/%' or url like 'https://hark.com/project/%/%' "
                           "order by last_visit_time desc limit 1").fetchall()
        con.close()
        return rows[0][0].split("#")[0].split("?")[0] if rows else "https://hark.com/chat"
    except Exception as e:
        print("history", t, e, flush=True)
        return "https://hark.com/chat"


def ensure_running():
    """The test copies' Cent (relaunched with CDP, on the chat it was last on, when a previous phase closed them)."""
    run = procs_by_dir()
    for t in SRC:
        if os.path.normcase(os.path.abspath(prof[t].data_dir)) not in run:
            u = last_chat_url(t)
            print("relaunch", t, u, flush=True)
            ctl.open_in(prof[t], u, extra=[f"--remote-debugging-port={CDP[t]}"])
    return wait(lambda: all(ready(t) for t in SRC), 150)


def clamp(rect):
    import ctypes
    u = ctypes.windll.user32
    vx, vy, vw, vh = u.GetSystemMetrics(76), u.GetSystemMetrics(77), u.GetSystemMetrics(78), u.GetSystemMetrics(79)
    l, t, r, b = rect
    return max(l, vx), max(t, vy), min(r, vx + vw), min(b, vy + vh)


P = os.path.join(OUT, "state.json")
saved = json.load(open(P, encoding="utf-8")) if os.path.exists(P) else {}
pump(3)
try:
    if PHASE == "phase1":
        for t in SRC:
            ctl.open_in(prof[t], "https://hark.com/chat", extra=[f"--remote-debugging-port={CDP[t]}"])
        ok = wait(lambda: all(ready(t) for t in SRC), 150)
        check("A + B signed-in Cent copies launched, bridge live, an active Hark chat tab each", ok,
              {t: (ctl.bridge_live(prof[t]), ctl.getnote.active_chat(prof[t])) for t in SRC})
        win.open_multiview()
        ok = wait(lambda: win.mv is not None and all(any(p.dir == prof[t].directory and p.hwnd for p in win.mv.panes) for t in SRC), 60)
        mv = win.mv
        pump(6)
        wait(lambda: all(ready(t) for t in SRC), 60)
        check("Live Multi-View: A + B docked tiles", ok, [(p.dir, p.hwnd) for p in mv.panes])
        pane = {t: mv.pane_for(prof[t].directory) for t in SRC}
        cu0 = {t: chat_users(t) for t in SRC}
        n0 = {t: len((cu0[t] or {}).get("users") or []) for t in SRC}
        print("chat users before", n0, flush=True)
        # header strip of both tiles (screen pixels) for the recording / frames
        def strip():
            l, t, r, b = win32gui.GetWindowRect(int(mv.winId()))
            hb = pane[A].head.mapToGlobal(QPoint(0, pane[A].head.height()))
            k = mv.devicePixelRatioF()
            bottom = int(hb.y() * k) + int(160 * k)
            return clamp((l, t, r, min(b, bottom)))
        L, T, R, Bm = strip()
        W, H = (R - L) // 2 * 2, (Bm - T) // 2 * 2
        mp4 = os.path.join(OUT, "getnote_spinner.mp4")
        rec = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "gdigrab", "-framerate", "12", "-offset_x", str(L), "-offset_y", str(T),
                                "-video_size", f"{W}x{H}", "-t", "240", "-i", "desktop", "-vf", "scale=1280:-2", "-c:v", "libx264", "-preset", "veryfast",
                                "-crf", "27", "-pix_fmt", "yuv420p", mp4], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        t_rec = time.time()
        geo0 = [w.geometry() for w in (pane[A].b_note, pane[A].usage, pane[A].vpn, pane[A].b_exp, pane[A].name)]
        # ---- single Get Note on A ----
        t_click = time.time()
        pane[A].b_note.click()
        pump(0.25)
        on_fast = pane[A].b_note.spinning()
        geo1 = [w.geometry() for w in (pane[A].b_note, pane[A].usage, pane[A].vpn, pane[A].b_exp, pane[A].name)]
        r1 = ctl.getnote.last_for(A)
        samples = []
        def sampler(rr, tag):
            return lambda: (samples.append((round(time.time() - t_click, 2), tag, rr["status"], pane[tag].b_note.spinning())), rr["status"] in ("saved", "failed"))[1]
        ok = wait(sampler(r1, A), 240, 0.25)
        pump(0.6)
        off_after = not pane[A].b_note.spinning()
        pend = [s for s in samples if s[2] not in ("saved", "failed")]
        check("(spinner single) Get Note on docked A: ring on at once, on for the whole pending time, off after the note is saved",
              on_fast and ok and r1["status"] == "saved" and pend and all(s[3] for s in pend) and off_after and geo0 == geo1,
              {"status": r1["status"], "reason": r1.get("reason"), "purpose": r1.get("purpose"), "on_at_0.25s": on_fast,
               "pending_samples": len(pend), "all_on_while_pending": all(s[3] for s in pend), "off_after": off_after,
               "header_same": geo0 == geo1, "pending_s": pend[-1][0] if pend else None})
        shot_rect("spinner_single_done.jpg", strip())
        # ---- Bulk Get Notes… A + B (B never sent: its verify held back, then its 10-min limit forced) ----
        held = []
        _vt = ctl.verify_tab
        def vt(tag, url):
            if tag == B:
                vid = "held-" + uuid.uuid4().hex
                held.append(vid)
                config.log(f"e2e: verify for {tag} held back (nothing is sent to B)")
                return vid
            return _vt(tag, url)
        ctl.verify_tab = vt
        def pick():
            d = QApplication.activeModalWidget()
            if isinstance(d, multiview.GetNotesDialog):
                for c in d.boxes:
                    c.setChecked(c.property("dir") in (prof[A].directory, prof[B].directory))
                d.accept()
            else:
                QTimer.singleShot(200, pick)
        QTimer.singleShot(400, pick)
        t_bulk = time.time()
        mv.get_notes()
        pump(0.3)
        ra, rb = ctl.getnote.active_for(A), ctl.getnote.active_for(B)
        both = pane[A].b_note.spinning() and pane[B].b_note.spinning()
        pump(1.2)
        shot_rect("getnote_2_spinners.jpg", strip())
        both2 = pane[A].b_note.spinning() and pane[B].b_note.spinning()
        check("(spinner bulk) Bulk Get Notes A + B: each tile's ring starts with its own request", ra is not None and rb is not None
              and ra is not rb and both and both2, {"A": ra and ra["status"], "B": rb and rb["status"], "both": (both, both2)})
        # force B's timeout (the 10-min step limit) -> its ring clears, A continues
        t_force = time.time()
        rb["st_t"] -= 700
        ok_b = wait(lambda: rb["status"] == "failed", 5, 0.1)
        pump(0.4)
        a_still = ra["status"] not in ("saved", "failed") and pane[A].b_note.spinning()
        b_off = not pane[B].b_note.spinning()
        shot_rect("getnote_b_cleared_a_running.jpg", strip())
        check("(spinner timeout) B's request times out -> B's ring clears while A's keeps spinning (A still pending)",
              ok_b and b_off and a_still and "timeout" in (rb.get("reason") or ""),
              {"B": (rb["status"], rb.get("reason")), "A": ra["status"], "a_spinning": pane[A].b_note.spinning(), "b_spinning": not b_off})
        ok = wait(lambda: ra["status"] in ("saved", "failed"), 240, 0.25)
        pump(0.6)
        check("(spinner bulk) A's note saved -> A's ring gone; B nothing sent",
              ok and ra["status"] == "saved" and not pane[A].b_note.spinning() and not pane[B].b_note.spinning()
              and not [d for d in ctl.dispatches.values() if d.get("tag") == B],
              {"A": (ra["status"], ra.get("purpose")), "B dispatches": [d for d in ctl.dispatches.values() if d.get("tag") == B]})
        ctl.verify_tab = _vt
        pump(1.5)
        try:
            rec.stdin.write(b"q"); rec.stdin.flush()
        except Exception:
            pass
        try:
            rec.wait(30)
        except Exception:
            rec.kill()
        probe = subprocess.run(["ffmpeg", "-i", mp4], capture_output=True, text=True).stderr
        check("recording getnote_spinner.mp4", os.path.exists(mp4) and 0 < os.path.getsize(mp4) < 8 * 1024 * 1024,
              {"bytes": os.path.getsize(mp4) if os.path.exists(mp4) else 0, "probe": [x.strip() for x in probe.splitlines() if "Duration" in x or "Stream" in x],
               "t_single_click_s": round(t_click - t_rec, 1), "t_bulk_s": round(t_bulk - t_rec, 1), "t_force_b_s": round(t_force - t_rec, 1)})
        cu1 = {t: chat_users(t) for t in SRC}
        n1 = {t: len((cu1[t] or {}).get("users") or []) for t in SRC}
        gn_prompts = {t: n_prompt(cu1[t], __import__("hark_manager.get_note", fromlist=["PROMPT"]).PROMPT) for t in SRC}
        check("Get Note prompts in the chats: A exactly 2 (single + bulk, one per test), B 0", n1[A] - n0[A] == 2 and n1[B] == n0[B],
              {"before": n0, "after": n1, "get_note_prompt_count": gn_prompts})
        # ---- Auto Handoff: toggle ON, fake low reading on B -> the prompt ONCE ----
        win.go(2); pump(0.8)
        S = win.settings
        S.t_handoff.setChecked(True); pump(0.5)
        sj = json.load(open(config.SETTINGS_PATH, encoding="utf-8"))
        check("Settings: Auto Handoff toggle ON saved at once (Low Usage Sound independent)", sj.get("auto_handoff") is True and S.t_handoff.isChecked(),
              {"auto_handoff": sj.get("auto_handoff"), "low_usage_sound": sj.get("low_usage_sound")})
        grab_widget(win, "settings_auto_handoff_on.png")
        mv.open(); pump(1)
        RUN.add(B)
        nb0 = n1[B]
        wait(lambda: ready(B), 60)
        inject(B, 12, 70)
        ok = wait(lambda: ctl.low_usage.handoff(B).get("status") in ("sent", "failed", "unclear"), 120, 0.3)
        h = ctl.low_usage.handoff(B)
        pump(4)
        cu2 = chat_users(B)
        users = (cu2 or {}).get("users") or []
        last = users[-1] if users else {}
        exact_inner = (last.get("inner") or "") == PROMPT
        exact_text = (last.get("text") or "") == PROMPT
        norm = auto_handoff.letters(last.get("inner") or "") == auto_handoff.letters(PROMPT)
        ws_norm = " ".join((last.get("inner") or "").split()) == " ".join(PROMPT.split())
        check("Auto Handoff ON + Running B fresh Daily 12%: the prompt sent ONCE into B's active chat (confirmed)",
              ok and h.get("status") == "sent" and len(handoff_dispatches(B)) == 1 and len(users) == nb0 + 1 and n_prompt(cu2, PROMPT) == 1,
              {"handoff": h, "dispatches": handoff_dispatches(B), "users_before": nb0, "users_after": len(users)})
        check("chat text of the sent message == the prompt (exact innerText / normalized)", norm and (exact_inner or exact_text or ws_norm),
              {"exact_innerText": exact_inner, "exact_textContent": exact_text, "whitespace_normalized": ws_norm, "letters_equal": norm,
               "msg_id_dom": last.get("id"), "msg_id_mgr": h.get("msg_id"), "inner_repr": repr((last.get("inner") or "")[:400])})
        open(os.path.join(OUT, "chat_last_user_message.txt"), "w", encoding="utf-8").write(last.get("inner") or "")
        pop = win.low_popups.get(prof[B].directory)
        if pop is not None:
            pop.refresh(); pop.set_tab(0)
            grab_widget(pop, "popup_usage_auto_handoff_sent.png")
            check("popup Usage tab shows 'Auto Handoff sent <time>'", pop.u["handoff"].text().startswith("Auto Handoff sent "), pop.u["handoff"].text())
            pop.close()
        pb = mv.pane_for(prof[B].directory)
        if pb and pb.hwnd:
            shot_rect("chat_handoff_B.jpg", win32gui.GetWindowRect(int(mv.winId())))
        pump(20)
        cu3 = chat_users(B)
        check("no resend within the episode (20 s later: still one prompt, one dispatch)", n_prompt(cu3, PROMPT) == 1 and len(handoff_dispatches(B)) == 1,
              {"prompts": n_prompt(cu3, PROMPT), "dispatches": len(handoff_dispatches(B))})
        saved.update(n_users={A: n1[A], B: len((cu3 or {}).get("users") or [])}, handoff=h)
        json.dump(saved, open(P, "w", encoding="utf-8"), indent=1)
        json.dump({"t": time.time()}, open(os.path.join(OUT, "phase1_done.json"), "w"))
    if PHASE == "phase2":
        S = win.settings
        check("restart: Auto Handoff toggle restored ON", S.t_handoff.isChecked() and ctl.settings["auto_handoff"] is True)
        check("restart: B's handoff episode loaded as sent", ctl.low_usage.handoff(B).get("status") == "sent", ctl.low_usage.handoff(B))
        ok = ensure_running()
        check("restart: A + B bridges live again (Cent relaunched when it was closed)", ok, {t: ctl.bridge_live(prof[t]) for t in SRC})
        pump(8)
        RUN.update({A, B})
        cu0 = {t: chat_users(t) for t in SRC}
        inject(B, 11, 70)
        pump(25)
        cu1 = chat_users(B)
        check("restart + B still low (fresh 11%): NO second send (no dispatch, still one prompt in the chat)",
              not handoff_dispatches(B) and n_prompt(cu1, PROMPT) == 1 and len((cu1 or {}).get("users") or []) == saved["n_users"][B],
              {"dispatches": handoff_dispatches(B), "prompts": n_prompt(cu1, PROMPT), "users": len((cu1 or {}).get("users") or []), "phase1": saved["n_users"][B]})
        win.go(2); pump(0.6)
        S.t_handoff.setChecked(False); pump(0.5)
        grab_widget(win, "settings_auto_handoff_off.png")
        check("toggle OFF saved", json.load(open(config.SETTINGS_PATH, encoding="utf-8"))["auto_handoff"] is False)
        inject(A, 10, 70)
        pump(25)
        cuA = chat_users(A)
        check("toggle OFF + Running A fresh Daily 10%: nothing sent (no dispatch, no episode, chat unchanged)",
              not handoff_dispatches(A) and not ctl.low_usage.handoff(A) and len((cuA or {}).get("users") or []) == saved["n_users"][A],
              {"dispatches": handoff_dispatches(A), "episode": ctl.low_usage.handoff(A), "users": len((cuA or {}).get("users") or []), "phase1": saved["n_users"][A]})
        if win.mv is None:
            win.open_multiview(); pump(15)
        shot_rect("chat_after_restart.jpg", win32gui.GetWindowRect(int(win.mv.winId())))
    if PHASE == "rec":
        from hark_manager import get_note
        ok = ensure_running()
        check("rec: A + B running, bridge live, active Hark chat", ok, {t: ctl.getnote.active_chat(prof[t]) for t in SRC})
        win.open_multiview()
        ok = wait(lambda: win.mv is not None and all(any(p.dir == prof[t].directory and p.hwnd for p in win.mv.panes) for t in SRC), 60)
        mv = win.mv
        pump(8)
        wait(lambda: all(ready(t) for t in SRC), 60)
        pane = {t: mv.pane_for(prof[t].directory) for t in SRC}
        gp0 = {t: n_prompt(chat_users(t), get_note.PROMPT) for t in SRC}
        def strip():
            l, t, r, b = win32gui.GetWindowRect(int(mv.winId()))
            hb = pane[A].head.mapToGlobal(QPoint(0, pane[A].head.height()))
            k = mv.devicePixelRatioF()
            return clamp((l, t, r, min(b, int(hb.y() * k) + int(160 * k))))
        L, T, R, Bm = strip()
        W, H = (R - L) // 2 * 2, (Bm - T) // 2 * 2
        mp4 = os.path.join(OUT, "getnote_spinner.mp4")
        rec = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "gdigrab", "-framerate", "12", "-offset_x", str(L), "-offset_y", str(T),
                                "-video_size", f"{W}x{H}", "-t", "620", "-i", "desktop", "-vf", "scale=1280:-2", "-c:v", "libx264", "-preset", "veryfast",
                                "-crf", "30", "-pix_fmt", "yuv420p", mp4], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        t_rec = time.time()
        pump(1.5)
        def pick():
            d = QApplication.activeModalWidget()
            if isinstance(d, multiview.GetNotesDialog):
                for c in d.boxes:
                    c.setChecked(c.property("dir") in (prof[A].directory, prof[B].directory))
                d.accept()
            else:
                QTimer.singleShot(200, pick)
        QTimer.singleShot(400, pick)
        t_bulk = time.time()
        mv.get_notes()
        pump(0.3)
        ra, rb = ctl.getnote.active_for(A), ctl.getnote.active_for(B)
        both = bool(ra and rb) and pane[A].b_note.spinning() and pane[B].b_note.spinning()
        pump(1.0)
        shot_rect("getnote_2_spinners.jpg", strip())
        samples = []
        def done():
            samples.append((round(time.time() - t_bulk, 2), ra["status"], pane[A].b_note.spinning(), rb["status"], pane[B].b_note.spinning()))
            return ra["status"] in ("saved", "failed") and rb["status"] in ("saved", "failed")
        ok = wait(done, 600, 0.25)
        pump(2.0)
        offs = (pane[A].b_note.spinning(), pane[B].b_note.spinning())
        shot_rect("getnote_spinners_done.jpg", strip())
        pend_ok = all((s[2] == (s[1] not in ("saved", "failed"))) and (s[4] == (s[3] not in ("saved", "failed"))) for s in samples)
        check("rec: Bulk Get Notes A + B (both real): each ring on while ITS request is pending, off right after its own save",
              both and ok and ra["status"] == "saved" and rb["status"] == "saved" and pend_ok and offs == (False, False),
              {"A": (ra["status"], ra.get("purpose")), "B": (rb["status"], rb.get("purpose")), "both_at_start": both, "ring==pending in all samples": pend_ok,
               "samples": len(samples), "A_pending_s": max([s[0] for s in samples if s[1] not in ("saved", "failed")] or [0]),
               "B_pending_s": max([s[0] for s in samples if s[3] not in ("saved", "failed")] or [0])})
        try:
            rec.stdin.write(b"q"); rec.stdin.flush()
        except Exception:
            pass
        try:
            rec.wait(30)
        except Exception:
            rec.kill()
        err = rec.stderr.read().decode(errors="replace")[-300:] if rec.stderr else ""
        probe = subprocess.run(["ffmpeg", "-i", mp4], capture_output=True, text=True).stderr
        check("rec: getnote_spinner.mp4 recorded", os.path.exists(mp4) and 0 < os.path.getsize(mp4) < 8 * 1024 * 1024,
              {"bytes": os.path.getsize(mp4) if os.path.exists(mp4) else 0, "err": err,
               "probe": [x.strip() for x in probe.splitlines() if "Duration" in x or "Stream" in x], "t_bulk_s": round(t_bulk - t_rec, 1)})
        gp1 = {t: n_prompt(chat_users(t), get_note.PROMPT) for t in SRC}
        check("rec: exactly ONE Get Note prompt per profile in this test", all(gp1[t] - gp0[t] == 1 for t in SRC), {"before": gp0, "after": gp1})
    if PHASE == "bot":
        # v1.0.18 running bot: A runs (one approved Get Note prompt), B stays idle, side by side in the Multi-View
        import ctypes
        ok = ensure_running()
        check("bot: A + B running, bridge live", ok, {t: ctl.bridge_live(prof[t]) for t in SRC})
        ok = wait(lambda: all((ctl.state.get(prof[t].directory) or {}).get("ver") == core.EXT_VERSION for t in SRC), 120)
        check("bot: both bridges run extension " + core.EXT_VERSION, ok, {t: (ctl.state.get(prof[t].directory) or {}).get("ver") for t in SRC})
        win.open_multiview()
        ok = wait(lambda: win.mv is not None and all(any(p.dir == prof[t].directory and p.hwnd for p in win.mv.panes) for t in SRC), 60)
        mv = win.mv
        pane = {t: mv.pane_for(prof[t].directory) for t in SRC}
        ok2 = wait(lambda: ctl.bot_dirs == {prof[A].directory, prof[B].directory} and all((ctl.state.get(prof[t].directory) or {}).get("bot_sent") is True for t in SRC), 30)
        pump(8)
        wait(lambda: all(ready(t) for t in SRC), 60)
        check("bot: Multi-View tiles -> bot enabled for exactly these profiles (bridge command 'bot' ON)", ok and ok2,
              {"bot_dirs": sorted(ctl.bot_dirs), "sent": {t: (ctl.state.get(prof[t].directory) or {}).get("bot_sent") for t in SRC}})
        BOT_JS = r"""(()=>{const h=document.getElementById('hbm-running-bot'); const stop=[...document.querySelectorAll('button[aria-label]')].some(b=>/^stop( generating| run| task)?$/i.test(b.getAttribute('aria-label')));
          const l=document.querySelector('[data-testid=message-list]'); const es=l?[...l.querySelectorAll('[data-entry-kind]')].filter(e=>!e.parentElement.closest('[data-entry-kind]')):[];
          const le=es[es.length-1]; const lastKey=le?((le.getAttribute('data-message-id')||'')+':'+(le.textContent||'').length):'';
          if(!h) return {host:false, stop, lastKey};
          const r=h.getBoundingClientRect(); const cs=getComputedStyle(h); const bob=h.shadowRoot&&h.shadowRoot.querySelector('.bob');
          const an=bob?bob.getAnimations():[]; const el=document.elementFromPoint(r.left+r.width/2, r.top+r.height/2);
          return {host:true, stop, lastKey, display:h.style.display, shown: h.style.display==='block' && r.width>0, rect:[Math.round(r.left),Math.round(r.top),Math.round(r.width),Math.round(r.height)],
            pe:cs.pointerEvents, pos:cs.position, anims: an.map(a=>({state:a.playState, t:Math.round(a.currentTime||0)})), hit_is_bot: el===h,
            body_h: document.body.scrollHeight, vis: document.visibilityState, focus: document.hasFocus()};})()"""
        def bot_state(t):
            hu = ctl.getnote.active_chat(prof[t])[2]
            ts = [x for x in tabs(CDP[t]) if x.get("url", "").split("#")[0] == hu] or [x for x in tabs(CDP[t]) if "hark.com" in x.get("url", "")]
            try:
                return cdp_eval(ts[0], BOT_JS) if ts else None
            except Exception as e:
                return {"err": str(e)}
        s0 = {t: bot_state(t) for t in SRC}
        check("bot: both tiles idle -> no bot shown", all(not (s0[t] or {}).get("shown") for t in SRC), s0)
        pane[A].b_note.click()
        t_click = time.time()
        log_ = []
        def a_shown():
            sa = bot_state(A)
            log_.append((round(time.time() - t_click, 2), (sa or {}).get("stop"), (sa or {}).get("shown")))
            return (sa or {}).get("shown")
        ok = wait(a_shown, 90, 0.15)
        t_shown = time.time()
        sa, sb = bot_state(A), bot_state(B)
        check("bot: A's agent runs -> mint bot shown on A only (B idle: none)", ok and sa.get("shown") and not (sb or {}).get("shown")
              and sa.get("pe") == "none" and sa.get("pos") == "fixed" and not sa.get("hit_is_bot"),
              {"A": sa, "B": sb, "shown_after_click_s": round(t_shown - t_click, 2)})
        # record the two tiles side by side (gdigrab, own process)
        l, t_, r, b = clamp(win32gui.GetWindowRect(int(mv.winId())))
        W, H = (r - l) // 2 * 2, (b - t_) // 2 * 2
        mp4 = os.path.join(OUT, "bot_running.mp4")
        rec = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "gdigrab", "-framerate", "12", "-offset_x", str(l), "-offset_y", str(t_),
                                "-video_size", f"{W}x{H}", "-t", "7", "-i", "desktop", "-vf", "scale=1280:-2", "-c:v", "libx264", "-preset", "veryfast",
                                "-crf", "26", "-pix_fmt", "yuv420p", mp4], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        u32 = ctypes.windll.user32
        def click_center(hwnd, fy=0.55):
            L, T, R, B_ = win32gui.GetWindowRect(hwnd)
            u32.SetCursorPos((L + R) // 2, T + int((B_ - T) * fy)); time.sleep(0.05)
            u32.mouse_event(2, 0, 0, 0, 0); u32.mouse_event(4, 0, 0, 0, 0)
        pump(1.0)
        a1 = bot_state(A)
        click_center(pane[B].hwnd)            # focus to the IDLE tile while A's bot animates
        pump(0.6)
        fgB = u32.GetForegroundWindow() == pane[B].hwnd
        if not fgB:
            config.log("e2e bot: focus flakiness, B click did not take the foreground, retry once")
            click_center(pane[B].hwnd); pump(0.6)
            fgB = u32.GetForegroundWindow() == pane[B].hwnd
        a2 = bot_state(A); pump(1.0); a3 = bot_state(A)
        click_center(pane[A].hwnd)            # and back to A
        pump(0.8)
        a4 = bot_state(A)
        rec.wait(20)
        def t_of(sx):
            return max([x["t"] for x in (sx or {}).get("anims") or []] or [-1])
        running_anim = all(any(x["state"] == "running" for x in (sx or {}).get("anims") or []) for sx in (a1, a2, a3, a4) if sx and sx.get("shown"))
        adv_bg = t_of(a3) - t_of(a2)
        check("bot: animates continuously on the focused AND the unfocused tile (bob animation time advances while B has the focus)",
              running_anim and adv_bg >= 700 and fgB, {"anim_t": [t_of(x) for x in (a1, a2, a3, a4)], "advance_while_B_focused_ms": adv_bg,
                                                      "B_foreground": fgB, "A_focus_flags": [(x or {}).get("focus") for x in (a1, a2, a3, a4)]})
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "0.8", "-i", mp4, "-frames:v", "1", "-q:v", "3", os.path.join(OUT, "bot_running.jpg")], capture_output=True)
        probe = subprocess.run(["ffmpeg", "-i", mp4], capture_output=True, text=True).stderr
        check("bot: recording bot_running.mp4 (7 s) + frame", os.path.exists(mp4) and os.path.getsize(mp4) > 0,
              {"bytes": os.path.getsize(mp4) if os.path.exists(mp4) else 0, "probe": [x.strip() for x in probe.splitlines() if "Duration" in x or "Stream" in x]})
        # idle again -> gone within ~1 s of the reply's last change (last message stops growing)
        trace = []
        def gone():
            sa = bot_state(A) or {}
            trace.append((time.time(), sa.get("lastKey"), bool(sa.get("shown")), sa.get("stop")))
            return len(trace) > 3 and not trace[-1][2] and trace[-1][1] == trace[-2][1] == trace[-3][1]
        ok = wait(gone, 240, 0.1)
        last_change = None
        for i in range(1, len(trace)):
            if trace[i][1] != trace[i - 1][1]:
                last_change = trace[i][0]
        idle_t = last_change if last_change is not None else (trace[0][0] if trace else None)
        hid_t = next((tt for tt, k, sh, stp in trace if not sh and tt >= (idle_t or 0)), None)
        r1 = ctl.getnote.last_for(A)
        wait(lambda: r1["status"] in ("saved", "failed"), 120)
        pump(2)
        sa, sb = bot_state(A), bot_state(B)
        check("bot: A idle again (reply stopped growing) -> bot gone within ~1-1.5 s (B never showed it)", ok and not sa.get("shown") and not (sb or {}).get("shown")
              and idle_t is not None and hid_t is not None and hid_t - idle_t <= 1.6,
              {"hidden_after_idle_s": round(hid_t - idle_t, 2) if idle_t and hid_t else None, "A": sa, "B": sb, "get_note": r1["status"]})
        shot_rect("bot_after_idle.jpg", clamp(win32gui.GetWindowRect(int(mv.winId()))))
        mv.close(); pump(2)
        check("bot: Multi-View closed -> bot disabled (bridge told OFF)", not ctl.bot_dirs and
              wait(lambda: all((ctl.state.get(prof[t].directory) or {}).get("bot_sent") is False for t in SRC), 10),
              {t: (ctl.state.get(prof[t].directory) or {}).get("bot_sent") for t in SRC})
except Exception:
    import traceback
    check("harness error", False, traceback.format_exc())
finally:
    for p in list(win.low_popups.values()):
        p.close()
    try:
        if win.mv is not None:
            win.mv.close()
        win.dock.release_all()
    except Exception:
        pass
    if PHASE in ("phase2", "rec", "bot"):
        kill_ours()
    pump(1)
    print(f"\n[{PHASE}] {sum(1 for _, s in res if s == 'PASS')}/{len(res)} PASS", flush=True)
    win.quitting = True
    ctl.bridge.stop()
    os._exit(0 if res and all(s == "PASS" for _, s in res) else 1)
