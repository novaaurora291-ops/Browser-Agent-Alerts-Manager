"""v1.0.21 unit tests: the Low Usage horn is replaced by a calm English voice line
"Some profiles are nearing their usage limits." (hark_manager/ui/assets/low_usage_voice.wav, Windows SAPI, bundled).
  * the WAV exists, is a valid PCM WAV of 2-5 s and is not silent
  * play_voice plays that file ONCE (SND_FILENAME | SND_ASYNC, never SND_LOOP), records the hook + logs
  * Controller.low_usage_check: toggle ON -> the voice plays once for a low episode (no repeat); toggle OFF -> no voice
    (popup behaviour as before: the popup follows the same toggle)
  * Settings: toggle label exactly "Low Usage Voice Alert", button exactly "Test Voice", the old "Low Usage Sound" /
    "Test Sound" texts are gone, Test Voice plays the line once (toggle ON or OFF, no popup), the toggle keeps the
    saved key low_usage_sound (default OFF, saved at once)
Isolated APPDATA / LOCALAPPDATA + HBM_QSETTINGS_INI + own bridge port; nothing is launched, no audio is heard
(winsound is replaced by a recorder; HBM_MUTE_SOUND is NOT set for the play_voice checks so the real code path runs).
usage: python tests/test_low_usage_voice.py <code_root> <out_dir>"""
import json, os, shutil, struct, sys, time, types, wave
sys.stdout.reconfigure(encoding="utf-8")
ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.environ.get("TEMP", "/tmp"), "hbm_voice_ut")
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
os.environ["HBM_QSETTINGS_INI"] = os.path.join(OUT, "multiview.ini")
os.environ.pop("HBM_MUTE_SOUND", None)
sys.path.insert(0, ROOT)
R = []


def check(name, ok, ev=""):
    R.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {name} :: {str(ev)[:400]}", flush=True)


# a recording stand-in for winsound (no audio in the unit test; the e2e plays the real file)
CALLS = []
fake = types.ModuleType("winsound")
fake.SND_FILENAME, fake.SND_ASYNC, fake.SND_NODEFAULT, fake.SND_LOOP, fake.SND_PURGE = 0x20000, 0x1, 0x2, 0x8, 0x40
fake.MB_ICONEXCLAMATION = 0x30
fake.PlaySound = lambda snd, flags: CALLS.append((snd, flags))
fake.MessageBeep = lambda *a: CALLS.append(("beep", a))
sys.modules["winsound"] = fake

from hark_manager import config, low_usage
from hark_manager.low_usage import LowUsageAlerts
check("APPDATA isolated", config.APPDATA.lower().startswith(OUT.lower()), config.APPDATA)

# ---- the WAV ----
VP = low_usage.VOICE_PATH
check("voice text exact", low_usage.VOICE_TEXT == "Some profiles are nearing their usage limits.", low_usage.VOICE_TEXT)
check("WAV bundled at hark_manager/ui/assets/low_usage_voice.wav", os.path.normcase(VP) == os.path.normcase(
    os.path.join(ROOT, "hark_manager", "ui", "assets", "low_usage_voice.wav")) and os.path.isfile(VP), VP)
with wave.open(VP) as w:
    nch, sw, rate, nfr = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
    pcm = w.readframes(nfr)
dur = nfr / float(rate)
check("WAV duration 2-5 s", 2.0 <= dur <= 5.0, round(dur, 2))
check("WAV is PCM mono 16-bit", nch == 1 and sw == 2 and rate >= 16000, (nch, sw, rate))
smp = struct.unpack(f"<{len(pcm) // 2}h", pcm[:len(pcm) // 2 * 2])
rms = int((sum(x * x for x in smp) / max(1, len(smp))) ** 0.5)
peak = max(abs(x) for x in smp)
clipped = sum(1 for x in smp if abs(x) >= 32767)
check("WAV is not silent and not clipped (normal volume)", rms > 300 and clipped < len(smp) / 1000, {"rms": rms, "peak": peak, "clipped": clipped})
check("old generated horn code removed", not hasattr(low_usage, "make_horn") and not hasattr(low_usage, "play_horn")
      and not hasattr(low_usage, "HORN_PATH"))

# ---- play_voice ----
n0 = len(low_usage.PLAYED)
ok = low_usage.play_voice("unit")
snd, flags = CALLS[-1] if CALLS else (None, 0)
check("play_voice -> PlaySound(the bundled WAV) once", ok and len(CALLS) == 1 and snd == VP, CALLS)
check("played asynchronously, ONCE (SND_FILENAME | SND_ASYNC, no SND_LOOP)", flags & fake.SND_FILENAME and flags & fake.SND_ASYNC
      and not flags & fake.SND_LOOP, hex(flags))
check("play_voice records the hook + logs 'low usage voice played (unit)'", len(low_usage.PLAYED) == n0 + 1 and
      "low usage voice played (unit)" in open(config.LOG_PATH, encoding="utf-8").read())
os.environ["HBM_MUTE_SOUND"] = "1"
CALLS.clear()
low_usage.play_voice("muted")
check("HBM_MUTE_SOUND=1: recorded, no audio call", not CALLS and low_usage.PLAYED[-1][1] == "muted")
os.environ.pop("HBM_MUTE_SOUND", None)
_vp = low_usage.VOICE_PATH
low_usage.VOICE_PATH = os.path.join(OUT, "missing.wav")
CALLS.clear()
low_usage.play_voice("missing")
check("missing WAV: logged 'low usage voice failed', falls back to a beep (no crash)", CALLS and CALLS[0][0] == "beep" and
      "low usage voice failed (missing)" in open(config.LOG_PATH, encoding="utf-8").read(), CALLS)
low_usage.VOICE_PATH = _vp

# ---- Controller.low_usage_check: ON plays once, OFF plays nothing ----
from PySide6.QtWidgets import QApplication, QLabel, QAbstractButton
app = QApplication.instance() or QApplication(sys.argv)
from hark_manager import core


class Sig:
    def __init__(s): s.got = []
    def emit(s, *a): s.got.append(a)


class Prof:
    def __init__(s, tag, name): s.tag, s.name, s.directory = tag, name, "dir_" + tag


F = types.SimpleNamespace()
F.settings = {"low_usage_sound": True, "auto_handoff": False}
F.usage_asked = {}
F.low_usage = LowUsageAlerts(os.path.join(OUT, "ctl_low.json"))
F.low_usage_alert = Sig()
F.status = lambda p: "Running"
F.usage_fresh = lambda p, res, now=None: core.Controller.usage_fresh(F, p, res, now)
FUTURE = time.strftime("%a %Y-%m-%d ", time.localtime(time.time() + 86400)) + "3:00 PM"
rd = lambda left: {"daily_used": 100 - left, "monthly_used": 40, "daily_reset": FUTURE, "monthly_reset": "", "plan": "free"}
chk = lambda p, left: core.Controller.low_usage_check(F, p, rd(left), {"at": time.time() * 1000})
pa, pb = Prof("va", "voice A"), Prof("vb", "voice B")
F.usage_asked.update(va=time.time(), vb=time.time())
CALLS.clear()
n0 = len(low_usage.PLAYED)
chk(pa, 40); chk(pa, 15)
check("toggle ON: Running profile at Daily 15% -> voice played exactly once (real PlaySound call) + popup signal",
      len(CALLS) == 1 and CALLS[0][0] == VP and len(low_usage.PLAYED) == n0 + 1 and len(F.low_usage_alert.got) == 1,
      (CALLS, low_usage.PLAYED[n0:], F.low_usage_alert.got))
chk(pa, 12); chk(pa, 9); chk(pa, 3)
check("toggle ON: further low readings -> no repeat (once per episode, no loop)", len(CALLS) == 1 and len(F.low_usage_alert.got) == 1, CALLS)
F.settings["low_usage_sound"] = False
chk(pb, 40); chk(pb, 10); chk(pb, 5)
check("toggle OFF: Running profile at Daily 10% -> NO voice", len(CALLS) == 1 and len(low_usage.PLAYED) == n0 + 1, CALLS)
check("toggle OFF: popup behaviour unchanged from v1.0.20 (the popup follows the same toggle: none)", len(F.low_usage_alert.got) == 1)
check("toggle OFF: nothing marked, so turning ON later still alerts", not F.low_usage.alerted("vb"))
F.settings["low_usage_sound"] = True
chk(pb, 4)
check("toggle back ON: next fresh low reading -> voice once", len(CALLS) == 2 and len(F.low_usage_alert.got) == 2, CALLS)

# ---- Settings page (real Controller, isolated) ----
PORT = 47987
assert PORT != 47823
config.BRIDGE_PORT = PORT
_mem = {}
config.get_secret = lambda n: _mem.get(n)
config.set_secret = lambda n, v: _mem.__setitem__(n, v)
from hark_manager import bridge as bm
bm.BRIDGE_PORT = PORT
TROOT = os.path.join(OUT, "tool", "BrowserProfiles")
config.browser_profiles_dir = lambda: (os.makedirs(TROOT, exist_ok=True), TROOT)[1]
os.makedirs(config.APPDATA, exist_ok=True)
check("setting key kept: low_usage_sound, default OFF", config.DEFAULTS.get("low_usage_sound") is False)
from hark_manager.ui import style, pages
from PySide6.QtCore import Qt
ctl = core.Controller(); style.apply_theme("light")
ctl.t_windows.stop()
alerts = []
ctl.low_usage_alert.connect(lambda d, i: alerts.append(d))
S = pages.SettingsPage(ctl)
S.setAttribute(Qt.WA_DontShowOnScreen, True)
S.resize(1200, 900); S.show()


def pump(t=0.3):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.02)
pump(0.5)
texts = [l.text() for l in S.findChildren(QLabel)]
btexts = [b.text() for b in S.findChildren(QAbstractButton)]
row_labels = [l.text() for l in S.low_voice_row.findChildren(QLabel)]
check("toggle row label exactly 'Low Usage Voice Alert'", "Low Usage Voice Alert" in row_labels and pages.LOW_VOICE_LABEL == "Low Usage Voice Alert"
      and S.t_lowsound.accessibleName() == "Low Usage Voice Alert", row_labels)
check("button text exactly 'Test Voice'", S.test_voice_b.text() == "Test Voice" and S.test_voice_b.accessibleName() == "Test Voice", S.test_voice_b.text())
check("old 'Low Usage Sound' / 'Test Sound' texts gone", not any(t in ("Low Usage Sound", "Test Sound") for t in texts + btexts)
      and not hasattr(S, "test_sound_b"), [t for t in texts + btexts if "Sound" in (t or "")])
check("toggle shows the saved default (OFF)", not S.t_lowsound.isChecked() and ctl.settings["low_usage_sound"] is False)
CALLS.clear(); n0 = len(low_usage.PLAYED)
S.test_voice_b.click(); pump(0.3)
check("Test Voice (toggle OFF) plays the same line once, no popup", len(CALLS) == 1 and CALLS[0][0] == VP and
      low_usage.PLAYED[-1][1] == "Test Voice" and len(low_usage.PLAYED) == n0 + 1 and not alerts, CALLS)
S.t_lowsound.setChecked(True); pump(0.3)
sj = json.load(open(config.SETTINGS_PATH, encoding="utf-8"))
check("toggle ON saved at once under low_usage_sound", sj.get("low_usage_sound") is True and ctl.settings["low_usage_sound"] is True, sj.get("low_usage_sound"))
S.test_voice_b.click(); pump(0.3)
check("Test Voice (toggle ON) plays the line once more", len(CALLS) == 2 and not alerts, CALLS)
S.t_lowsound.setChecked(False); pump(0.3)
check("toggle OFF saved", json.load(open(config.SETTINGS_PATH, encoding="utf-8")).get("low_usage_sound") is False)
ctl.bridge.stop()
try:
    ctl.bridge.server.server_close()
except Exception:
    pass
print(f"SUMMARY {sum(R)}/{len(R)} PASS", flush=True)
os._exit(0 if all(R) else 1)
