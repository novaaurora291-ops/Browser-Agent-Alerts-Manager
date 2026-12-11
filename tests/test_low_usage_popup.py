"""v1.0.18 unit tests: Low Usage Alert popup (trigger Daily OR Monthly <= 15 % for RUNNING profiles, one popup per
profile, Usage | Prompt tabs, Copy Prompt = the fixture byte for byte), Focus Profile targeting, Multi-View tile
highlight (2 pulses, gone by 5 s, restart on re-press, click-through overlay, off-screen scroll keeps the tile size),
Get Note spinner (per profile, bulk independent, stops on save / fail / timeout / close / bridge loss, restored on
Multi-View reopen, header does not shift) and Auto Handoff (toggle persisted, < 15 vs = 15, daily or monthly,
running-only, once per episode, re-arm, restart no-dup, stale ignored, one send through the Get Note path).
Isolated APPDATA / LOCALAPPDATA, no browser, no bridge port, no Hark traffic, horn muted. The user's clipboard text is
saved first and put back at the end. Windows (real clipboard + Win32 window styles); widgets off screen.
usage: python tests/test_low_usage_popup.py [code_root]"""
import hashlib, json, os, sys, tempfile, time, types
ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp()
os.environ["HBM_MUTE_SOUND"] = "1"
sys.stdout.reconfigure(encoding="utf-8")
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtCore import Qt, QObject, Signal, QRect, QPoint
app = QApplication.instance() or QApplication([])
from hark_manager import config, low_usage, clipboard
from hark_manager.low_usage import LowUsageAlerts, reset_ts
from hark_manager.low_usage_prompt import PROMPT, PROMPT_SHA256

R = []
def check(name, ok, info=""):
    R.append(bool(ok)); print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {str(info)[:500]}"), flush=True)

def pump(s):
    e = time.time() + s
    while time.time() < e:
        app.processEvents(); time.sleep(0.01)

FIX = os.path.join(ROOT, "tests", "fixtures", "low_usage_prompt.txt")
fix = open(FIX, "rb").read()
SAVED_CLIP = clipboard.get_text()

# ---------------- the prompt constant vs the checked-in fixture ----------------
check("PROMPT == fixture bytes (UTF-8, LF, no trailing newline)", PROMPT.encode("utf-8") == fix and not fix.endswith(b"\n") and b"\r" not in fix)
check("PROMPT sha256 == fixture sha256", hashlib.sha256(PROMPT.encode("utf-8")).hexdigest() == hashlib.sha256(fix).hexdigest() == PROMPT_SHA256)
check("bullets: '   \u2022 ' (3 spaces) x10", PROMPT.count("\n   \u2022 ") == 10, PROMPT.count("\u2022"))

# ---------------- trigger: Daily OR Monthly <= 15 %, per metric once ----------------
RESET1 = "Fri 2026-12-11 3:00 PM PKT (UTC+05:00)"
MRESET = "Sun 2027-01-10 3:00 PM PKT (UTC+05:00)"
def rd(d, m=60, reset=RESET1, mreset=MRESET):
    return {"daily_used": 100 - d, "monthly_used": 100 - m, "daily_reset": reset, "monthly_reset": mreset, "plan": "free"}
T0 = reset_ts(RESET1) - 5 * 3600
d0 = tempfile.mkdtemp()
s = LowUsageAlerts(os.path.join(d0, "low.json"))
ev = lambda tag, r, running=True, on=True, fresh=True, now=T0: s.evaluate(tag, r, running, on, fresh, now=now)
check("Daily 16% / Monthly 60%: no alert", ev("A", rd(16))[0] is False)
a = ev("A", rd(15))
check("Daily 15% (<= 15): ALERT, fired=daily", a[0] is True and s.fired == ("daily",), (a, s.fired))
check("Daily 14%: no repeat", ev("A", rd(14), now=T0 + 60)[0] is False)
a = ev("A", rd(14, 15), now=T0 + 120)
check("then Monthly 15%: ALERT again for monthly only", a[0] is True and s.fired == ("monthly",), (a, s.fired))
check("Monthly 10%: no repeat", ev("A", rd(14, 10), now=T0 + 180)[0] is False)
a = ev("B", rd(80, 9))
check("Monthly-only low (Daily 80%, Monthly 9%): ALERT, fired=monthly", a[0] is True and s.fired == ("monthly",), a)
a = ev("C", rd(12, 7))
check("both low at once: ONE alert, fired=daily+monthly", a[0] is True and s.fired == ("daily", "monthly"), a)
check("Idle (not Running) profile: silent, nothing marked", ev("D", rd(5, 5), running=False)[0] is False and not s.alerted("D"))
check("toggle OFF: silent", ev("E", rd(5), on=False)[0] is False and not s.alerted("E"))
check("stale reading: silent", ev("F", rd(5), fresh=False)[0] is False)
check("partial reading: silent", ev("F", {"daily_used": 95})[0] is False)
check("Daily back to 16%: daily re-armed", ev("A", rd(16, 10), now=T0 + 240)[0] is False and not s.alerted("A", "daily") and s.alerted("A", "monthly"))
check("Daily 15% again: ALERT", ev("A", rd(15, 10), now=T0 + 300)[0] is True and s.fired == ("daily",))
a = s.evaluate("A", rd(13, 10, reset="Sat 2026-12-12 3:00 PM PKT (UTC+05:00)"), True, True, True, now=reset_ts(RESET1) + 60)
check("daily reset passed while low: daily alerts again (monthly unchanged)", a[0] is True and s.fired == ("daily",), a)
s2 = LowUsageAlerts(os.path.join(d0, "low.json"))
check("restart: per-metric state loaded, no repeat", s2.alerted("A", "daily") and s2.alerted("A", "monthly") and
      s2.evaluate("A", rd(12, 9), True, True, True, now=reset_ts(RESET1) + 120)[0] is False)
check("alert text names the metrics", low_usage.alert_text("ref 2", 14) == "ref 2 \u00b7 Daily 14% left" and
      low_usage.alert_text("ref 2", 80, 9, ("monthly",)) == "ref 2 \u00b7 Monthly 9% left" and
      low_usage.alert_text("ref 2", 12, 7, ("daily", "monthly")) == "ref 2 \u00b7 Daily 12% \u00b7 Monthly 7% left")

# controller wiring (unbound Controller methods on a fake)
from hark_manager import core
class Sig:
    def __init__(s): s.got = []
    def emit(s, *a): s.got.append(a)
class Prof:
    def __init__(s, tag, name, d=None):
        s.tag, s.name, s.directory = tag, name, d or ("dir_" + tag)
        s.data_dir = s.directory
F = types.SimpleNamespace()
F.settings = {"low_usage_sound": True, "auto_handoff": False}
F.usage_asked = {}
F.low_usage = LowUsageAlerts(os.path.join(d0, "ctl.json"))
F.low_usage_alert = Sig()
RUN = {"t1", "t2"}
F.status = lambda p: "Running" if p.tag in RUN else "Idle"
F.usage_fresh = lambda p, res, now=None: core.Controller.usage_fresh(F, p, res, now)
def chk(p, d, m=60, at=None):
    F.usage_asked[p.tag] = time.time()
    core.Controller.low_usage_check(F, p, rd(d, m), {"at": (at or time.time()) * 1000})
p1, p2, p3 = Prof("t1", "ref 2"), Prof("t2", "ref 3"), Prof("t3", "idle one")
n0 = len(low_usage.PLAYED)
chk(p1, 80, 12)
check("ctl: Running Monthly 12%: horn + popup signal 'ref 2 \u00b7 Monthly 12% left'",
      len(low_usage.PLAYED) == n0 + 1 and F.low_usage_alert.got and F.low_usage_alert.got[-1][1]["text"] == "ref 2 \u00b7 Monthly 12% left"
      and F.low_usage_alert.got[-1][1]["metrics"] == ["monthly"], F.low_usage_alert.got)
chk(p2, 15)
check("ctl: Running Daily 15%: horn + popup", len(low_usage.PLAYED) == n0 + 2 and F.low_usage_alert.got[-1][0] == "dir_t2")
chk(p3, 5, 5)
check("ctl: Idle profile low: silent", len(low_usage.PLAYED) == n0 + 2 and len(F.low_usage_alert.got) == 2)

# ---------------- popup ----------------
from hark_manager.ui import style
style.apply_theme("light")
from hark_manager.ui.low_usage_popup import LowUsagePopup
from hark_manager.usage import UsageStore
US = UsageStore(os.path.join(d0, "usage.json"))
US.put("t1", rd(14, 81, reset="2026-12-12T10:00:00Z", mreset=""))
class PCtl:
    def __init__(s):
        s.embedded, s.calls = {"dir_t1": 1234}, []
        s.ps = {"dir_t1": Prof("t1", "ref 2"), "dir_t2": Prof("t2", "ref 3")}
        s.usage = US
        s.settings = {"auto_handoff": False}
        s.handoff = None
    def profile(s, d): return s.ps.get(d)
    def focus_profile(s, p): s.calls.append(p.tag); return True
pc = PCtl()
raised = []
pop = LowUsagePopup(pc, "dir_t1", {"tag": "t1", "name": "ref 2", "left": 14, "text": "ref 2 \u00b7 Daily 14% left"}, on_focus=raised.append)
pop.setAttribute(Qt.WA_DontShowOnScreen, True)
pop.show(); pump(0.2)
check("popup title 'Low Usage Alert', name, pills", pop.title.text() == "Low Usage Alert" and pop.name.text() == "ref 2" and
      pop.p_daily.text() == "Daily 14% left" and pop.p_month.text() == "Monthly 81% left", (pop.name.text(), pop.p_daily.text(), pop.p_month.text()))
check("Daily pill amber (<= 15%), Monthly 81% not amber (usage_colors rule)", "#FFF1E0" in pop.p_daily.styleSheet() and "#FFF1E0" not in pop.p_month.styleSheet())
check("tabs Usage | Prompt, Usage active (lime)", pop.tab() == "Usage" and pop.tab_usage.isChecked() and not pop.tab_prompt.isChecked()
      and "#9BEA2C" in pop.tab_usage.styleSheet())
lt = time.localtime(reset_ts("2026-12-12T10:00:00Z"))
want_dr = time.strftime("%a %d %b, ", lt) + time.strftime("%I:%M %p", lt).lstrip("0")
check("Usage tab: name, Daily / Monthly left, Daily reset in local time, Monthly reset '\u2014' (bridge gave none)",
      pop.u["profile"].text() == "ref 2" and pop.u["daily"].text() == "14% left (86% used)" and pop.u["monthly"].text() == "81% left (19% used)"
      and pop.u["daily_reset"].text() == want_dr and pop.u["monthly_reset"].text() == "\u2014", {k: v.text() for k, v in pop.u.items()})
pop.set_tab(1); pump(0.1)
check("Prompt tab: read-only preview with the FULL text, active tab lime", pop.tab() == "Prompt" and pop.tab_prompt.isChecked()
      and pop.preview.isReadOnly() and pop.preview.toPlainText() == PROMPT)
pop.preview.verticalScrollBar().setValue(0); pump(0.05)
ok = pop.copy_prompt()
got = clipboard.get_text()
check("Copy Prompt (preview at top): clipboard == fixture byte for byte", ok and got is not None and got.encode("utf-8") == fix,
      (ok, got and hashlib.sha256(got.encode()).hexdigest()))
check("Copy Prompt shows 'Copied'", pop.copy_b.text() == "Copied")
pump(pop.COPIED_MS / 1000 + 0.3)
check("'Copied' returns to 'Copy Prompt'", pop.copy_b.text() == "Copy Prompt")
pop.preview.verticalScrollBar().setValue(pop.preview.verticalScrollBar().maximum()); clipboard.set_text("x")
pop.copy_prompt()
check("Copy Prompt (preview scrolled to the bottom): still the whole text exactly", (clipboard.get_text() or "").encode("utf-8") == fix)
check("Auto Handoff line: '\u2014' without a handoff sender", pop.u["handoff"].text() == "\u2014")
# Focus targeting
pop.focus_b.click()
check("Focus Profile (docked ref 2): Multi-View hook gets THAT profile + focus_profile(that profile)", raised == ["dir_t1"] and pc.calls == ["t1"] and pop.focused is True)
pop2 = LowUsagePopup(pc, "dir_t2", {"tag": "t2", "name": "ref 3", "left": 9, "text": "ref 3 \u00b7 Daily 9% left"}, on_focus=raised.append)
pop2.focus_b.click()
check("Focus Profile (undocked ref 3): only ref 3 focused on the desktop, no Multi-View hook", pc.calls == ["t1", "t2"] and raised == ["dir_t1"])

# one popup per profile (MainWindow.on_low_usage on a light fake)
from hark_manager.ui import main_window as mw
class FakeWin:
    def __init__(s):
        s.low_popups, s.ctl = {}, pc
    def screen(s): return QApplication.primaryScreen()
    def _front_for_docked(s, d): pass
W = FakeWin()
import hark_manager.ui.low_usage_popup as lup
_orig_show = lup.LowUsagePopup.show
lup.LowUsagePopup.show = lambda self: (self.setAttribute(Qt.WA_DontShowOnScreen, True), _orig_show(self))[1]
mw.MainWindow.on_low_usage(W, "dir_t1", {"tag": "t1", "name": "ref 2", "left": 14, "text": "ref 2 \u00b7 Daily 14% left"})
mw.MainWindow.on_low_usage(W, "dir_t2", {"tag": "t2", "name": "ref 3", "left": 9, "text": "ref 3 \u00b7 Daily 9% left"})
pA, pB = W.low_popups.get("dir_t1"), W.low_popups.get("dir_t2")
check("two profiles -> two popups, the second does not overwrite the first", pA is not None and pB is not None and pA is not pB
      and pA.text() == "ref 2 \u00b7 Daily 14% left" and pB.text() == "ref 3 \u00b7 Daily 9% left" and pA.isVisible() and pB.isVisible())
check("second popup cascaded (not on top of the first)", pA.pos() != pB.pos(), (pA.pos(), pB.pos()))
mw.MainWindow.on_low_usage(W, "dir_t1", {"tag": "t1", "name": "ref 2", "left": 13, "text": "ref 2 \u00b7 Monthly 13% left"})
check("a newer alert for the SAME profile updates its own popup (still 2 popups)", len(W.low_popups) == 2 and W.low_popups["dir_t1"] is pA
      and pA.text() == "ref 2 \u00b7 Monthly 13% left")
lup.LowUsagePopup.show = _orig_show
for x in (pop, pop2, pA, pB):
    x.close()

# ---------------- Auto Handoff ----------------
check("Auto Handoff setting default OFF + independent key", config.DEFAULTS["auto_handoff"] is False and config.Settings()["auto_handoff"] is False)
st = config.Settings(); st["auto_handoff"] = True; st.save()
check("Auto Handoff toggle persists across restart (settings.json)", config.Settings()["auto_handoff"] is True and config.Settings()["low_usage_sound"] is False)
st["auto_handoff"] = False; st.save()
h = LowUsageAlerts(os.path.join(d0, "ho.json"))
hev = lambda tag, r, running=True, on=True, fresh=True, now=T0: h.handoff_evaluate(tag, r, running, on, fresh, now=now)
check("Daily 15% (= 15): NO handoff (strictly < 15)", hev("H", rd(15))[0] is False)
check("Monthly 15% (= 15): NO handoff", hev("H", rd(70, 15))[0] is False)
a = hev("H", rd(14))
check("Daily 14% Running ON fresh: handoff episode starts (pending)", a[0] is True and h.handoff("H")["status"] == "pending" and h.handoff("H")["metrics"] == ["daily"], a)
check("once per episode: 13% / 5% do not start again", hev("H", rd(13), now=T0 + 60)[0] is False and hev("H", rd(5), now=T0 + 120)[0] is False)
check("Monthly-only < 15: starts", hev("M", rd(90, 14))[0] is True and h.handoff("M")["metrics"] == ["monthly"])
check("handoff state is separate from the sound flags", not h.alerted("H") and h.get("H").get("handoff", {}).get("episode") is True)
check("not Running: no handoff", hev("I", rd(3), running=False)[0] is False and not h.handoff("I"))
check("toggle OFF: no handoff", hev("J", rd(3), on=False)[0] is False and not h.handoff("J"))
check("stale reading: ignored", hev("K", rd(3), fresh=False)[0] is False and not h.handoff("K"))
check("partial reading: ignored", hev("K", {"daily_used": 99})[0] is False)
h.set_handoff("H", status="sent", sent_at=T0 + 10)
check("back to 15% (daily) re-arms", hev("H", rd(15), now=T0 + 200)[0] is False and h.handoff("H").get("episode") is False)
check("then 14% again: a new episode", hev("H", rd(14), now=T0 + 300)[0] is True)
h.set_handoff("H", status="sent", sent_at=T0 + 310)
a = h.handoff_evaluate("H", rd(10, reset="Sat 2026-12-12 3:00 PM PKT (UTC+05:00)"), True, True, True, now=reset_ts(RESET1) + 30)
check("daily reset passed while still low: re-armed + new episode", a[0] is True, a)
h.set_handoff("H", status="sent", sent_at=T0)
h2 = LowUsageAlerts(os.path.join(d0, "ho.json"))
check("restart: episode state loaded -> no second start", h2.handoff_evaluate("H", rd(9), True, True, True, now=reset_ts(RESET1) + 90)[0] is False)

# sender: one send through the Get Note path (verify -> send_prompt allow_busy -> confirmed by msg id)
from hark_manager import auto_handoff as ah
class HCtl(QObject):
    verify_done = Signal(str, dict)
    dispatch_update = Signal(str, dict)
    def __init__(s, store):
        super().__init__()
        s.state, s.windows, s.embedded, s.by_tag = {}, {}, set(), {}
        s.sent, s.verifies = [], []
        s.settings = {"auto_handoff": True}
    def bridge_seen(s, p, within=75):
        st = s.state.get(p.directory); return bool(st and time.time() - st["t"] < within)
    def verify_tab(s, tag, url):
        vid = f"v{len(s.verifies)}"; s.verifies.append((vid, tag, url)); return vid
    def send_prompt(s, tag, tab_id, url, text, alias="", key_extra="", allow_chat=False, allow_busy=False):
        rec = {"id": f"d{len(s.sent)}", "tag": tag, "tab_id": tab_id, "url": url, "text": text, "alias": alias,
               "allow_chat": allow_chat, "allow_busy": allow_busy, "key_extra": key_extra}
        s.sent.append(rec); return rec
CHAT = "https://hark.com/chat/abc"
def hark(p, ctl, user_last="hello", has_list=True):
    ctl.state[p.directory] = {"t": time.time(), "tabs": [{"id": 7, "url": CHAT, "active": True}],
                              "hark": {7: {"url": CHAT, "hasList": has_list, "_t": time.time(), "userTexts": [user_last[:80]],
                                           "lastReply": {"afterUserText": user_last[:300]}}}}
hs = LowUsageAlerts(os.path.join(d0, "send.json"))
hc = HCtl(hs)
ph = Prof("hx1", "handoff test"); hc.by_tag["hx1"] = ph; hc.windows[ph.directory] = [(1, "Hark", "", False)]
sender = ah.AutoHandoff(hc, hs)
sender.t.stop()
hark(ph, hc)
hs.handoff_evaluate("hx1", rd(12), True, True, True, now=time.time())
sender.start(ph)
check("sender: verify of the ACTIVE chat tab queued (nothing typed yet)", len(hc.verifies) == 1 and hc.verifies[0][2] == CHAT and not hc.sent, hc.verifies)
hc.verify_done.emit("v0", {"ok": False, "reason": "Agent running", "tab_id": 7})
check("busy agent (Running) does not hold it back: ONE send_prompt with the exact PROMPT, allow_busy, allow_chat",
      len(hc.sent) == 1 and hc.sent[0]["text"] == PROMPT and hc.sent[0]["allow_busy"] and hc.sent[0]["allow_chat"] and hc.sent[0]["alias"] == "auto-handoff", hc.sent)
check("'sending' + dispatch id saved BEFORE the page confirms", hs.handoff("hx1")["status"] == "sending" and hs.handoff("hx1")["did"] == "d0")
hc.dispatch_update.emit("d0", {"status": "sent", "msg_id": "m-123"})
check("confirmed by the new message id -> sent", hs.handoff("hx1")["status"] == "sent" and hs.handoff("hx1")["msg_id"] == "m-123")
check("popup line 'Auto Handoff sent H:MM AM/PM'", sender.status_text("hx1", True).startswith("Auto Handoff sent ") and
      sender.status_text("hx1", True).endswith(("AM", "PM")), sender.status_text("hx1", True))
check("popup line 'Auto Handoff OFF' when OFF and nothing sent", sender.status_text("nobody", False) == "Auto Handoff OFF")
hc.dispatch_update.emit("d0", {"status": "sent", "msg_id": "m-123"})
for _ in range(3):
    sender.tick()
check("never resent in the episode (no new verify / send)", len(hc.sent) == 1 and len(hc.verifies) == 1)
# restart while 'sending' -> 'check': the chat already shows the prompt -> sent, no second send
hs.set_handoff("hx1", status="sending", did="d9")
sender2 = ah.AutoHandoff(hc, LowUsageAlerts(os.path.join(d0, "send.json")))
sender2.t.stop()
check("restart: 'sending' becomes 'check' (never sent blind)", sender2.get("hx1")["status"] == "check")
hark(ph, hc, user_last=PROMPT)
sender2.tick()
check("restart: the chat's latest user message is the prompt -> sent (chat check), no second send",
      sender2.get("hx1")["status"] == "sent" and sender2.get("hx1").get("confirmed_by") == "chat check" and len(hc.sent) == 1, sender2.get("hx1"))
# new episode while the chat's latest user message is already the prompt (state lost) -> no duplicate
hs3 = LowUsageAlerts(os.path.join(d0, "send3.json"))
sender3 = ah.AutoHandoff(hc, hs3); sender3.t.stop()
hs3.handoff_evaluate("hx1", rd(9), True, True, True, now=time.time())
sender3.start(ph)
check("lost state + prompt already the chat's latest message: no send (dup guard)", sender3.get("hx1")["status"] == "sent" and len(hc.sent) == 1)
check("is_prompt matches the rendered (numbers / bullets lost) prompt, not other text",
      ah.is_prompt(PROMPT.replace("\u2022", "").replace("1. ", "")) and ah.is_prompt(PROMPT[:80]) and not ah.is_prompt("Hi") and not ah.is_prompt("Usage kam bachi hai. Kuch aur"))
# unconfirmed -> check -> not found -> unclear (never resent)
hs4 = LowUsageAlerts(os.path.join(d0, "send4.json"))
sender4 = ah.AutoHandoff(hc, hs4); sender4.t.stop()
ph4 = Prof("hx4", "unclear"); hc.by_tag["hx4"] = ph4; hc.windows[ph4.directory] = [(1, "Hark", "", False)]
hark(ph4, hc)
hs4.handoff_evaluate("hx4", rd(9), True, True, True, now=time.time())
sender4.start(ph4)
vid = hc.verifies[-1][0]
hc.verify_done.emit(vid, {"ok": True, "tab_id": 7})
did = hc.sent[-1]["id"]
hc.dispatch_update.emit(did, {"status": "unconfirmed"})
check("unconfirmed -> 'check' (look in the chat)", sender4.get("hx4")["status"] == "check")
ah.UNCLEAR_WAIT = 0.2
sender4.live["hx4"]["t0"] = time.time() - 5
sender4.live["hx4"]["next"] = 0
sender4.tick()
n_sent = len(hc.sent)
check("not found in the chat -> 'unclear', NOT resent", sender4.get("hx4")["status"] == "unclear" and n_sent == len(hc.sent))
for _ in range(3):
    sender4.tick()
check("unclear is final (no verify / send afterwards)", len(hc.sent) == n_sent)

# ---------------- Get Note spinner (NoteRequests + Multi-View tile header) ----------------
from hark_manager import get_note
from hark_manager.project_notes import ProjectNotes
class GCtl(QObject):
    verify_done = Signal(str, dict)
    dispatch_update = Signal(str, dict)
    changed = Signal()
    def __init__(s):
        super().__init__()
        s.state, s.windows, s.embedded, s.by_tag, s.profiles = {}, {}, set(), {}, []
        s.verifies, s.sent = [], []
        s.notes = ProjectNotes(os.path.join(d0, "notes.json"))
        s.usage = UsageStore(os.path.join(d0, "u2.json"))
        s.no_dock = set()
    def profile(s, d): return next((p for p in s.profiles if p.directory == d), None)
    def bridge_seen(s, p, within=75):
        st = s.state.get(p.directory); return bool(st and time.time() - st["t"] < within)
    def verify_tab(s, tag, url):
        vid = f"gv{len(s.verifies)}"; s.verifies.append((vid, tag, url)); return vid
    def send_prompt(s, tag, tab_id, url, text, alias="", key_extra="", allow_chat=False, allow_busy=False):
        rec = {"id": f"gd{len(s.sent)}", "tag": tag}; s.sent.append(rec); return rec
    def chat_title(s, p, url, h=None): return "Chat"
    def vpn(s, p): return "unknown", "test"
    def is_planner(s, p): return False
    def bridge_key(s, p): return p.tag
    def refresh_windows(s): pass
gc = GCtl()
gn = get_note.NoteRequests(gc)
gn.t.stop()
gc.getnote = gn
PS = {}
for t in ("ga", "gb", "gc", "gd", "ge"):
    p = Prof(t, "tile " + t, "hbm:" + t)
    PS[t] = p; gc.profiles.append(p); gc.by_tag[t] = p
    gc.windows[p.directory] = [(1, "Hark", "", False)]
    hark(p, gc)
from hark_manager.ui import multiview
from hark_manager import chrome
chrome.windows_for = lambda p: []
class _Dock:
    released = set()
    def window_of(self, *a): return None
    def has(self, *a): return False
    def forget(self, *a): pass
    def __getattr__(self, k): return lambda *a, **kw: None
multiview.MultiView.poll = lambda self: None
from PySide6.QtCore import QSettings
_QS_INI = os.path.join(d0, "multiview_qsettings.ini")       # never the user's registry (live Multi-View layout / order)
multiview.QSettings = lambda *a, **k: QSettings(_QS_INI, QSettings.IniFormat)
mv = multiview.MultiView(gc, dock=_Dock())
mv.setAttribute(Qt.WA_DontShowOnScreen, True)
mv.layout_box.setCurrentText("2 Columns (Portrait)")
mv.resize(1400, 700)
mv.show()
mv.build([PS[t].directory for t in ("ga", "gb", "gc", "gd", "ge")])
pump(0.6)
pane = {p.dir.split(":")[1]: p for p in mv.panes}
geo0 = {t: [w.geometry() for w in (pane[t].b_note, pane[t].usage, pane[t].vpn, pane[t].b_exp, pane[t].name)] for t in pane}
check("no spinner before Get Note", not any(p.b_note.spinning() for p in mv.panes))
pane["ga"].b_note.click()                      # single Get Note: the click starts the ring at once
pump(0.3)
check("Get Note click: THAT tile's ring spins at once, the others do not", pane["ga"].b_note.spinning() and not pane["gb"].b_note.spinning())
f0 = pane["ga"].b_note.frames; a0 = pane["ga"].b_note.angle(); pump(0.5)
check("ring animates (~60 fps timer, frames painted, angle moves)", pane["ga"].b_note._t.interval() == 16 and pane["ga"].b_note._t.isActive()
      and pane["ga"].b_note.angle() != a0, (pane["ga"].b_note.frames - f0, a0, pane["ga"].b_note.angle()))
check("icon stays (disabled-mode pixmap = the normal icon)", not pane["ga"].b_note.icon().isNull())
gn.request_many([PS["gb"], PS["gc"]]); mv.refresh_status(); pump(0.2)
check("Bulk Get Notes: each selected tile spins with ITS OWN request", all(pane[t].b_note.spinning() for t in ("ga", "gb", "gc")) and not pane["gd"].b_note.spinning())
geo1 = {t: [w.geometry() for w in (pane[t].b_note, pane[t].usage, pane[t].vpn, pane[t].b_exp, pane[t].name)] for t in pane}
check("header layout does not shift when the ring appears", geo0 == geo1, (geo0["ga"], geo1["ga"]))
# ga: verify ok -> sent -> reply -> saved
ra = gn.active_for("ga")
vid = next(v for v, t, u in gc.verifies if t == "ga")
gc.verify_done.emit(vid, {"ok": True, "tab_id": 7, "tag": "ga", "url": CHAT})
did = ra["did"]
gc.dispatch_update.emit(did, {"status": "sent", "msg_id": "um1"})
hk = gc.state[PS["ga"].directory]["hark"][7]
hk.update(lastReply={"afterUser": "um1", "afterUserText": get_note.PROMPT, "id": "r1", "text": "Tile Test \u00b7 Build Spinner Ring Now"})
gn.on_hark_state(PS["ga"], dict(hk, tabId=7))
gn.REPLY_STABLE = 0.1; time.sleep(0.2); gn.tick(); mv.refresh_status(); pump(0.2)
check("note saved -> its ring stops; the others keep spinning", ra["status"] == "saved" and not pane["ga"].b_note.spinning()
      and pane["gb"].b_note.spinning() and pane["gc"].b_note.spinning(), ra["status"])
# gb: request fails (tab missing) -> stops, gc continues
vid = next(v for v, t, u in gc.verifies if t == "gb")
gc.verify_done.emit(vid, {"ok": False, "reason": "Tab Missing", "tag": "gb", "url": CHAT}); mv.refresh_status(); pump(0.1)
check("request fails -> its ring stops, the other continues", not pane["gb"].b_note.spinning() and pane["gc"].b_note.spinning())
# gc: timeout (the 10-min step limit, shortened for the test)
gn.STUCK_MAX = 0.3; time.sleep(0.4); gn.tick(); mv.refresh_status(); pump(0.1)
check("timeout -> ring stops (never stuck)", not pane["gc"].b_note.spinning() and "timeout" in gn.last_for("gc")["reason"], gn.last_for("gc"))
gn.STUCK_MAX = 610.0
# gd: profile close
gn.request(PS["gd"]); mv.refresh_status(); pump(0.1)
check("gd spinning", pane["gd"].b_note.spinning())
gc.windows.pop(PS["gd"].directory); gn.tick(); mv.refresh_status(); pump(0.1)
check("profile closed -> ring stops", not pane["gd"].b_note.spinning() and gn.last_for("gd")["status"] == "failed", gn.last_for("gd"))
# ge: bridge disconnect
gn.request(PS["ge"]); mv.refresh_status(); pump(0.1)
gn.active_for("ge")["t"] -= 10
gc.state[PS["ge"].directory]["t"] = time.time() - 500
gn.tick(); mv.refresh_status(); pump(0.1)
check("bridge disconnect -> ring stops", not pane["ge"].b_note.spinning() and gn.last_for("ge")["reason"] == "bridge disconnected", gn.last_for("ge"))
# Multi-View close / reopen restores a still-pending ring
hark(PS["gb"], gc)
gn.request(PS["gb"]); mv.refresh_status(); pump(0.1)
mv.build([p.dir for p in mv.panes]); pump(0.3)
pane = {p.dir.split(":")[1]: p for p in mv.panes}
check("Multi-View rebuilt (close/reopen): pending request -> ring restored, finished ones stay off",
      pane["gb"].b_note.spinning() and not pane["ga"].b_note.spinning() and not pane["gd"].b_note.spinning())
gn.cancel_for("gb"); mv.refresh_status(); pump(0.1)
check("cancel_for stops it", not pane["gb"].b_note.spinning())

# ---------------- Multi-View tile highlight ----------------
gc.windows[PS["gd"].directory] = [(1, "Hark", "", False)]
for p in mv.panes:
    p.deadline = time.time() + 3600
vb = mv.scroll.verticalScrollBar()
mv.highlight = multiview.TileHighlight(mv)          # the PC is in use: the overlay is drawn off screen in the unit test
mv.highlight.setAttribute(Qt.WA_DontShowOnScreen, True)
vb.setValue(0); pump(0.3)
vis = mv.panes[0]
check("grid has an off-screen tile (2 columns, 3 rows, view shows ~1 row)", vb.maximum() > 0, vb.maximum())
t0 = time.time()
ok = mv.focus_tile(vis.dir)
pump(0.2)
hl = mv.highlight
check("focus_tile on a visible tile: no scroll, highlight started", ok and mv.last_focus["scroll"] == (0, 0) and hl is not None and hl.starts == 1 and hl.isVisible(), (mv.last_focus, hl and hl.starts))
check("overlay is click-through: WA_TransparentForMouseEvents + WindowTransparentForInput + no focus",
      hl.testAttribute(Qt.WA_TransparentForMouseEvents) and bool(hl.windowFlags() & Qt.WindowTransparentForInput)
      and bool(hl.windowFlags() & Qt.WindowDoesNotAcceptFocus) and hl.focusPolicy() == Qt.NoFocus and hl.testAttribute(Qt.WA_ShowWithoutActivating))
ex = hl.ex_style()
check("Win32 ex-style WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE", (ex & 0x80000) and (ex & 0x20) and (ex & 0x08000000), hex(ex))
check("separate top-level window (not a child drawn under the native browser)", hl.isWindow() and hl.parent() is mv)
tile_g = QRect(vis.mapToGlobal(QPoint(0, 0)), vis.size())
check("overlay covers the whole tile (header to bottom) + glow", hl.geometry().contains(tile_g.adjusted(0, 0, -1, -1)) or
      hl.geometry().contains(tile_g.intersected(QRect(mv.scroll.viewport().mapToGlobal(QPoint(0, 0)), mv.scroll.viewport().size()))), (hl.geometry(), tile_g))
ops = []
while time.time() - t0 < 5.3:
    app.processEvents(); ops.append((round(time.time() - t0, 2), round(hl.op, 3), hl.isVisible())); time.sleep(0.01)
peaks = hl.peaks
check("2 smooth pulses (two opacity peaks) within 5 s", len(peaks) == 2 and peaks[-1] < 5.0, peaks)
check("removed by 5 s (hidden, opacity 0)", not hl.isVisible() and hl.op == 0.0 and 0 < hl.stopped_at - hl.started_at <= 5.0, hl.stopped_at - hl.started_at)
mid = [o for t, o, v in ops if 0.9 < t < 1.3]
check("opacity animates (fades in / out)", max(o for _, o, _ in ops) > 0.9 and min(o for t, o, v in ops if 2.1 < t < 2.4) < 0.15, (max(o for _, o, _ in ops), mid[:3]))
# off-screen tile: scroll into view, same size
off = mv.panes[-1]
vb.setValue(0); pump(0.2)
before = QRect(off.mapTo(mv.canvas, QPoint(0, 0)), off.size())
vp = mv.scroll.viewport()
in_view = lambda w: QRect(vp.mapToGlobal(QPoint(0, 0)), vp.size()).contains(QRect(w.mapToGlobal(QPoint(0, 0)), w.size()).adjusted(0, 0, -1, -1)) \
    or (w.height() > vp.height() and QRect(vp.mapToGlobal(QPoint(0, 0)), vp.size()).contains(w.mapToGlobal(QPoint(1, 1))))
check("last tile is off-screen before", not in_view(off))
mv.focus_tile(off.dir); pump(0.3)
lf = mv.last_focus
check("off-screen tile: grid scrolled, tile now in view", lf["scroll"][1] > 0 and in_view(off), lf)
check("tile size unchanged (no resize / re-layout)", lf["before"].size() == lf["after"].size() == before.size() and lf["before"] == before, lf)
check("highlight restarted for that tile (#2), one overlay only", mv.highlight.starts == 2 and mv.highlight.pane is off and
      len([w for w in QApplication.topLevelWidgets() if isinstance(w, multiview.TileHighlight)]) == 1)
pump(1.0)
s_at = mv.highlight.started_at
mv.focus_tile(off.dir); pump(0.15)
check("re-press restarts from the beginning (new start, opacity back near 0, still one overlay)",
      mv.highlight.starts == 3 and mv.highlight.started_at > s_at and mv.highlight.op < 0.3 and mv.highlight.peaks == [] and
      len([w for w in QApplication.topLevelWidgets() if isinstance(w, multiview.TileHighlight)]) == 1, (mv.highlight.op, mv.highlight.peaks))
pump(5.2)
check("after the re-press: gone again by 5 s", not mv.highlight.isVisible())
mv.close()

# ---------------- running bot: Manager side (bridge command 'bot' follows the Multi-View tiles) ----------------
class BBridge:
    def __init__(s): s.q = []
    def drop_command(s, key, f): n = len(s.q); s.q = [x for x in s.q if not (x[0] == key and f(x[1]))]; return n - len(s.q)
    def queue_command(s, key, c): s.q.append((key, c))
BC = types.SimpleNamespace(state={}, bot_dirs=set(), bridge=BBridge())
BP = {d: Prof(t, t, d) for t, d in (("b1", "hbm:b1"), ("b2", "hbm:b2"))}
BC.profile = lambda d: BP.get(d)
BC.bridge_key = lambda p: p.tag
BC.bot_wanted = lambda p: core.Controller.bot_wanted(BC, p)
BC.sync_bot = lambda p, force=False: core.Controller.sync_bot(BC, p, force)
core.Controller.sync_bot(BC, BP["hbm:b1"])
check("bot: a fresh session tells a non-tile profile OFF once", BC.bridge.q == [("b1", {"type": "bot", "on": False})], BC.bridge.q)
core.Controller.sync_bot(BC, BP["hbm:b1"])
check("bot: no repeat while unchanged (every report)", len(BC.bridge.q) == 1)
core.Controller.set_bot_dirs(BC, {"hbm:b1", "hbm:b2"})
check("bot: Multi-View tiles -> ON for exactly those profiles (one pending command each)",
      sorted((k, c["on"]) for k, c in BC.bridge.q) == [("b1", True), ("b2", True)], BC.bridge.q)
core.Controller.set_bot_dirs(BC, {"hbm:b2"})
check("bot: tile gone -> that profile OFF, the other untouched", [c for k, c in BC.bridge.q if k == "b1"] == [{"type": "bot", "on": False}]
      and [c for k, c in BC.bridge.q if k == "b2"] == [{"type": "bot", "on": True}], BC.bridge.q)
core.Controller.set_bot_dirs(BC, set())
check("bot: Multi-View closed -> OFF for all", all(c["on"] is False for k, c in BC.bridge.q), BC.bridge.q)

if SAVED_CLIP is not None:
    clipboard.set_text(SAVED_CLIP)
print(f"\n{sum(R)}/{len(R)} PASS", flush=True)
sys.exit(0 if all(R) else 1)
