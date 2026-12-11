"""Low Usage Sound (v1.0.17, threshold updated in v1.0.18): horn + popup once when a RUNNING profile's FRESH reading
shows Daily left at or below 15 % (v1.0.17: strictly below 15 %; v1.0.18 also Monthly, see test_low_usage_popup.py).
Unit tests (no browser, no Hark traffic, no audio: HBM_MUTE_SOUND=1, the horn is detected by its hook/log).
usage: python tests/test_low_usage_sound.py [code_root]"""
import json, os, sys, tempfile, time, types, wave
ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp()
os.environ["HBM_MUTE_SOUND"] = "1"
sys.stdout.reconfigure(encoding="utf-8")
from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
from hark_manager import config, low_usage
from hark_manager.low_usage import LowUsageAlerts, reset_ts, alert_text, THRESHOLD
from hark_manager.usage import reading_from

R = []
def check(name, ok, info=""):
    R.append(ok); print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"), flush=True)

RESET1 = "2026-12-11T10:00:00.000Z"
RESET2 = "2026-12-12T10:00:00.000Z"
def rd(left, reset=RESET1):
    return {"daily_used": 100 - left, "monthly_used": 40, "daily_reset": reset, "monthly_reset": "", "plan": "free"}
T0 = reset_ts(RESET1) - 5 * 3600          # 5 h before the first reset

d = tempfile.mkdtemp()
P = os.path.join(d, "low_usage.json")
s = LowUsageAlerts(P)
ev = lambda tag, r, running=True, on=True, fresh=True, now=T0: s.evaluate(tag, r, running, on, fresh, now=now)

check("threshold 15 (v1.0.18: at or below)", THRESHOLD == 15)
check("16% left: no alert", ev("A", rd(16))[0] is False)
a, why = ev("A", rd(15))
check("16% -> 15% Running + ON + fresh: ALERT (v1.0.18: <= 15 %)", a is True, why)
check("alerted state saved to disk per profile ID", json.load(open(P))["profiles"]["A"]["alerted"] is True and json.load(open(P))["profiles"]["A"]["left"] == 15)
check("15% -> 14%: no repeat", ev("A", rd(14), now=T0 + 30)[0] is False)
check("14% -> 13%: no repeat", ev("A", rd(13), now=T0 + 60)[0] is False)
check("13% -> 5%: no repeat", ev("A", rd(5), now=T0 + 120)[0] is False)
s2 = LowUsageAlerts(P)                                   # Manager restart
check("restart: state loaded, still alerted", s2.alerted("A"))
check("restart: next low reading does not repeat", s2.evaluate("A", rd(12), True, True, True, now=T0 + 600)[0] is False)
# back to >= 15 then down again re-arms
check("back to 16%: re-armed, no alert", s2.evaluate("A", rd(16), True, True, True, now=T0 + 700)[0] is False and not s2.alerted("A"))
check("then 14% again: ALERT again", s2.evaluate("A", rd(14), True, True, True, now=T0 + 800)[0] is True)
check("and no repeat after that", s2.evaluate("A", rd(14), True, True, True, now=T0 + 900)[0] is False)
# daily reset passed while still low -> new period alerts again
nxt = reset_ts(RESET1) + 60
check("after the daily reset time, a low reading of the NEW period alerts again",
      s2.evaluate("A", rd(10, RESET2), True, True, True, now=nxt)[0] is True, s2.get("A"))
check("new period: no repeat afterwards", s2.evaluate("A", rd(9, RESET2), True, True, True, now=nxt + 60)[0] is False)
check("before the reset time, a changed reset string alone does not re-arm (rolling stamps)",
      s2.evaluate("A", rd(9, "2026-12-12T10:05:00.000Z"), True, True, True, now=nxt + 120)[0] is False)
# idle / off / stale / partial
check("Idle (not Running) profile: silent", ev("B", rd(14), running=False)[0] is False and not s.alerted("B"))
check("Toggle OFF: silent", ev("C", rd(14), on=False)[0] is False and not s.alerted("C"))
check("stale reading: silent", ev("D", rd(14), fresh=False)[0] is False and not s.alerted("D"))
check("failed reading (None): silent", ev("D", None)[0] is False)
check("partial reading: silent", ev("D", {"daily_used": 90})[0] is False and ev("D", {"daily_used": "x", "monthly_used": 1})[0] is False)
check("partial bridge payload -> no reading -> silent", reading_from({"dailyUsed": 90, "dailyLimit": 100}) is None)
check("Idle profile that becomes Running with a fresh low reading: alerts then", ev("B", rd(14))[0] is True)
check("other profiles independent (A alerted does not block E)", ev("E", rd(3))[0] is True)
check("popup text 'ref 2 · Daily 14% left'", alert_text("ref 2", 14) == "ref 2 \u00b7 Daily 14% left")
check("reset_ts reads the bridge ISO form + Hark screen form",
      reset_ts(RESET1) == 1796983200.0 and reset_ts("Thu 2026-12-10 3:12 PM PKT (UTC+05:00)") == reset_ts("2026-12-10T10:12:00Z") and reset_ts("") is None)

# horn: WAV is valid and short; play hook + log
hp = low_usage.make_horn(os.path.join(d, "horn.wav"))
with wave.open(hp) as w:
    dur = w.getnframes() / w.getframerate()
check("horn WAV valid, short (0.3-1.0 s)", 0.3 <= dur <= 1.0, dur)
n0 = len(low_usage.PLAYED)
check("play_horn records the hook + logs", low_usage.play_horn("unit") and len(low_usage.PLAYED) == n0 + 1 and
      "low usage horn played (unit)" in open(config.LOG_PATH, encoding="utf-8").read())

# controller logic (unbound Controller methods on a fake): fresh / running / toggle wiring, signal + horn
from hark_manager import core
class Sig:
    def __init__(s): s.got = []
    def emit(s, *a): s.got.append(a)
class Prof:
    def __init__(s, tag, name): s.tag, s.name, s.directory = tag, name, "dir_" + tag
F = types.SimpleNamespace()
F.settings = {"low_usage_sound": True}
F.usage_asked = {}
F.low_usage = LowUsageAlerts(os.path.join(d, "ctl_low.json"))
F.low_usage_alert = Sig()
RUN = {"t1"}
F.status = lambda p: "Running" if p.tag in RUN else "Idle"
F.usage_fresh = lambda p, res, now=None: core.Controller.usage_fresh(F, p, res, now)
FUTURE = time.strftime("%a %Y-%m-%d ", time.localtime(time.time() + 86400)) + "3:00 PM"     # next day's reset (this PC's local time)
chk = lambda p, left, at=None, err=None: core.Controller.low_usage_check(F, p, rd(left, FUTURE) if left is not None else None,
                                                                         {"at": (at or time.time()) * 1000, **({"err": err} if err else {})})
p1, p2 = Prof("t1", "ref 2"), Prof("t2", "ref 3")
n0 = len(low_usage.PLAYED)
chk(p1, 14)
check("ctl: reading with no check asked by this Manager = not fresh -> silent", not F.low_usage_alert.got and len(low_usage.PLAYED) == n0)
F.usage_asked["t1"] = F.usage_asked["t2"] = time.time()
chk(p1, 14, at=time.time() - 600)
check("ctl: reading taken 10 min ago = stale -> silent", not F.low_usage_alert.got)
chk(p1, 14, err="TypeError")
check("ctl: reading with an error = silent", not F.low_usage_alert.got)
chk(p1, 16); chk(p1, 14)
check("ctl: Running 16% -> 14%: horn played once + popup signal with name + left",
      len(low_usage.PLAYED) == n0 + 1 and F.low_usage_alert.got == [("dir_t1", {"tag": "t1", "name": "ref 2", "left": 14, "text": "ref 2 \u00b7 Daily 14% left"})],
      (low_usage.PLAYED[n0:], F.low_usage_alert.got))
chk(p1, 13)
check("ctl: 14% -> 13%: no repeat", len(low_usage.PLAYED) == n0 + 1 and len(F.low_usage_alert.got) == 1)
chk(p2, 10)
check("ctl: Idle profile silent", len(low_usage.PLAYED) == n0 + 1 and len(F.low_usage_alert.got) == 1)
F.settings["low_usage_sound"] = False; RUN.add("t2")
chk(p2, 10)
check("ctl: Toggle OFF silent", len(low_usage.PLAYED) == n0 + 1 and len(F.low_usage_alert.got) == 1)
chk(p2, None)
check("ctl: failed reading silent, no crash", len(F.low_usage_alert.got) == 1)

# setting default + persistence across a restart (Settings object reload)
check("setting default OFF", config.DEFAULTS["low_usage_sound"] is False and config.Settings()["low_usage_sound"] is False)
st = config.Settings(); st["low_usage_sound"] = True; st.save()
check("setting persists across restart", config.Settings()["low_usage_sound"] is True)

# popup: text + Focus Profile -> ctl.focus_profile(that profile); docked also raises the Manager
from hark_manager.ui import style
style.apply_theme("light")
from hark_manager.ui.low_usage_popup import LowUsagePopup
class Ctl:
    def __init__(s):
        s.embedded, s.calls = {"dir_t1": 1234}, []
        s.ps = {"dir_t1": Prof("t1", "ref 2"), "dir_t2": Prof("t2", "ref 3")}
    def profile(s, d): return s.ps.get(d)
    def focus_profile(s, p): s.calls.append(p.tag); return True
c = Ctl(); raised = []
pop = LowUsagePopup(c, "dir_t1", {"text": "ref 2 \u00b7 Daily 14% left"}, on_focus=raised.append)
check("popup shows 'ref 2 · Daily 14% left' + Focus Profile button", pop.text() == "ref 2 \u00b7 Daily 14% left" and pop.focus_b.text() == "Focus Profile")
pop.focus_b.click()
check("Focus Profile (docked): focuses THAT profile + raises the Manager", c.calls == ["t1"] and raised == ["dir_t1"] and pop.focused is True)
pop2 = LowUsagePopup(c, "dir_t2", {"text": "ref 3 \u00b7 Daily 9% left"}, on_focus=raised.append)
pop2.focus_b.click()
check("Focus Profile (undocked): focuses THAT profile on the desktop (no Manager raise)", c.calls == ["t1", "t2"] and raised == ["dir_t1"])

print(f"\n{sum(R)}/{len(R)} PASS", flush=True)
sys.exit(0 if all(R) else 1)
