"""Add Profile > Multiple profiles: per-row DOB (email | password | YYYY-MM-DD) and Parallel Setup controls (isolated,
no browser launched: ProfileSetup.start is a no-op). usage: python tests/test_add_profile_dob.py <code_root> <out_dir>"""
import json, os, shutil, sys, time
sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT = sys.argv[1], sys.argv[2]
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
sys.path.insert(0, ROOT)
from hark_manager import config
config.BRIDGE_PORT = 48003
_mem = {}
config.get_secret = lambda n: _mem.get(n)
config.set_secret = lambda n, v: _mem.__setitem__(n, v)
PROF = os.path.join(OUT, "profiles")
os.makedirs(PROF)
config.browser_profiles_dir = lambda: PROF
from hark_manager import bridge as bm
bm.BRIDGE_PORT = 48003
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
os.makedirs(config.APPDATA, exist_ok=True)
st = dict(config.DEFAULTS)
st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, keep_docked=False)
json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv)
from hark_manager.ui import style
from hark_manager import core, setup as su
STARTED = []
su.ProfileSetup.start = lambda self: STARTED.append((self.p.name, self.email, self.dob, bool(self._pw)))
ctl = core.Controller()
style.apply_theme("light")
from hark_manager.ui.main_window import MainWindow
win = MainWindow(ctl)
page = win.profiles
res = []


def check(n, ok, ev):
    res.append(ok)
    print(("PASS " if ok else "FAIL ") + n + " :: " + str(ev)[:700], flush=True)


def pump(s):
    t = time.time() + s
    while time.time() < t:
        app.processEvents()
        time.sleep(0.03)


page.add_profile()
pump(1)
d = page._add_dlg
d.t_multi.setChecked(True)
d.b_auto.setChecked(True)
check("Parallel Setup: OFF by default, selector 2 / 3 (disabled while OFF)", not d.par.isChecked() and not d.par_n.isEnabled()
      and [d.par_n.itemText(i) for i in range(d.par_n.count())] == ["2 at once", "3 at once"], d.par.isChecked())
d.count.setText("3")
d.paste.setPlainText("a1@example.com|pw-one|2001-12-02\na2@example.com|pw-two|1999-12-08\na3@example.com|pw-three|2002-02-08")
pump(0.5)
shown = d.paste.toPlainText()
good, bad = d.accounts()
check("Per-row DOB: 3 rows valid, passwords shown as dots, DOB column stays visible",
      len(good) == 3 and bad == 0 and "pw-one" not in shown and "• | 2001-12-02" in shown and d.create.isEnabled(),
      {"shown": shown.replace("•", "*"), "ready": d.ready.text()})
check("Per-row DOB kept in memory per account; passwords intact", d._dobs == {"a1@example.com": "2001-12-02", "a2@example.com": "1999-12-08",
      "a3@example.com": "2002-02-08"} and d._pws == {"a1@example.com": "pw-one", "a2@example.com": "pw-two", "a3@example.com": "pw-three"},
      d._dobs)
d.paste.setPlainText("b1@example.com|pw|2001-13-40")
pump(0.3)
d.count.setText("1")
pump(0.3)
check("Invalid DOB column refused (Create disabled)", d.accounts() == ([], 1) and not d.create.isEnabled(), d.ready.text())
d.paste.setPlainText("a1@example.com|pw-one|2001-12-02\na2@example.com|pw-two|1999-12-08\na3@example.com|pw-three|2002-02-08")
d.count.setText("3")
d.ref.setText("hark.com/r/6EN9FK")
d.par.setChecked(True)
d.par_n.setCurrentIndex(1)
pump(0.5)
d.grab().save(os.path.join(OUT, "dob_form.png"))
d.go()
pump(3)
check("Parallel 3: all three start at once, each with ITS OWN DOB and its password",
      sorted(STARTED) == sorted([("a1", "a1@example.com", (2001, 12, 2), True), ("a2", "a2@example.com", (1999, 12, 8), True),
                                 ("a3", "a3@example.com", (2002, 2, 8), True)]), STARTED)
ss = {r["email"]: r.get("dob") for r in ctl.setup_state.data.values()}
check("setup_state.json keeps each profile's own DOB (no password)", ss == {"a1@example.com": "2001-12-02", "a2@example.com": "1999-12-08",
      "a3@example.com": "2002-02-08"} and "pw-" not in open(ctl.setup_state.path, encoding="utf-8").read(), ss)
check("Per-account DOB saved for Auto-fill date (in-memory secret store in this test)",
      _mem.get("signin_dob:a2@example.com") == "1999-12-08" and _mem.get("signin_dob:a3@example.com") == "2002-02-08", 
      {k: v for k, v in _mem.items() if k.startswith("signin_dob")})
d.grab().save(os.path.join(OUT, "dob_started.png"))
print("SUMMARY", f"{sum(res)}/{len(res)}", flush=True)
os._exit(0 if all(res) else 1)
