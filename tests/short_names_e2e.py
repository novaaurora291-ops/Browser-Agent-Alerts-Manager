"""v1.0.40 short names, end to end on Windows: the real Controller + MainWindow + Live Multi-View Grid + Settings page
with an isolated APPDATA / LOCALAPPDATA / QSettings ini, bridge port 48189, secrets in memory only, three managed test
profiles in the test folder that are never launched (no Cent, no Hark message).
The test settings start like the user's screenshot: 'abigail.ramoselli', 'Cent 8', 'reedthea.jeffrey' (+ an alias).
  S1 first start migrates: C1, C2, C3 in creation order; ids / folders unchanged; old names kept
  S2 the real Live Multi-View Grid headers show C1 / C2 / C3 (grab -> grid_header.png)
  S3 tooltips carry the old name ('C1 · was abigail.ramoselli')
  S4 live: prefix change / Restore old names / Use short names reach the open grid tiles, cards and the phone list
     without a restart (the same Profile objects, ctl.changed -> refresh)
  S5 Settings > Profiles: prefix field, lock toggle, Restore old names button
  S6 restart: settings reloaded from disk -> migration not run again, names unchanged
usage: python tests/short_names_e2e.py <code_root> <out_dir>"""
import json, os, shutil, sys, time
sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT = sys.argv[1], sys.argv[2]
assert "hbm41_test" in OUT.lower() or "hbm42_test" in OUT.lower() or "hbm43_test" in OUT.lower() or "hbm44_test" in OUT.lower() or "hbm45_test" in OUT.lower() or "hbm46_test" in OUT.lower(), "isolated test dir only"
PORT = 48189
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming"); os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
os.environ["HBM_QSETTINGS_INI"] = os.path.join(OUT, "multiview_qsettings.ini")
os.environ["HBM_MUTE_SOUND"] = "1"
os.environ["HBM_BRIDGE_PORT"] = str(PORT)
sys.path.insert(0, ROOT)
R = []


def check(n, ok, ev=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"  -> {str(ev)[:900]}"), flush=True)


from hark_manager import config   # noqa: E402
config.BRIDGE_PORT = PORT
_mem = {}
config.get_secret = lambda n: _mem.get(n); config.set_secret = lambda n, v: _mem.__setitem__(n, v)
PROF = os.path.join(OUT, "profiles")
config.browser_profiles_dir = lambda: (os.makedirs(PROF, exist_ok=True), PROF)[1]
from hark_manager import bridge as bm   # noqa: E402
bm.BRIDGE_PORT = PORT
assert config.APPDATA.lower().startswith(OUT.lower()), config.APPDATA
os.makedirs(config.APPDATA, exist_ok=True); os.makedirs(config.LOCALDATA, exist_ok=True)
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
TAGS = [("sn0001", "abigail.ramoselli"), ("sn0002", "Cent 8"), ("sn0003", "reedthea.jeffrey")]
for t, _n in TAGS:
    os.makedirs(os.path.join(PROF, t), exist_ok=True)
st = dict(config.DEFAULTS)
st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, usage_monitor=False, low_usage_sound=False,
          auto_handoff=False, restore_last_view=False, phone_link=False, update_check=False,
          aliases={"hbm:sn0003": "reedthea.jeffrey@agastach"},
          managed_profiles=[{"id": t, "name": n, "exe": CENT, "data_dir": os.path.join(PROF, t), "created": 1000 + i, "tagged": True}
                            for i, (t, n) in enumerate(TAGS)])
st.pop("short_names", None)          # a v1.0.39 settings file has no short_names key
json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
from PySide6.QtWidgets import QApplication   # noqa: E402
app = QApplication(sys.argv); app.setApplicationName(config.APP_TITLE); app.setQuitOnLastWindowClosed(False)
from hark_manager.ui import style, pages   # noqa: E402
from hark_manager import core, short_names   # noqa: E402
ctl = core.Controller(); style.apply_theme("light")
from hark_manager.ui.main_window import MainWindow   # noqa: E402
win = MainWindow(ctl); win.resize(1500, 950); win.show()


def pump(s):
    t = time.time() + s
    while time.time() < t:
        app.processEvents(); time.sleep(0.02)


pump(2)
names = [p.name for p in ctl.profiles]
check("S1 first start: C1, C2, C3 in creation order", names == ["C1", "C2", "C3"], names)
disk = json.load(open(config.SETTINGS_PATH, encoding="utf-8"))
check("S1 settings on disk: migrated 1.0.40, prefix C, lock ON", (disk.get("short_names") or {}).get("migrated") == "1.0.40"
      and disk["short_names"]["prefix"] == "C" and disk["short_names"]["lock"] is True, disk.get("short_names"))
check("S1 ids / data folders / record names unchanged (no folder rename)",
      [(m["id"], m["data_dir"], m["name"]) for m in disk["managed_profiles"]] == [(t, os.path.join(PROF, t), n) for t, n in TAGS]
      and all(os.path.isdir(os.path.join(PROF, t)) for t, _ in TAGS) and sorted(os.listdir(PROF)) == [t for t, _ in TAGS])
check("S1 old names kept", [p.old_name for p in ctl.profiles] == ["abigail.ramoselli", "Cent 8", "reedthea.jeffrey@agastach"],
      [p.old_name for p in ctl.profiles])

# ---- the real Live Multi-View Grid with the three profiles as tiles (no browser windows: headers only) ----
win.open_multiview(); pump(1)
mv = win.mv
dirs = [p.directory for p in ctl.profiles]
mv.build(dirs)
pump(2.5)
heads = [pn.name.text() for pn in mv.panes]
check("S2 Live Multi-View Grid tile headers: C1, C2, C3", heads == ["C1", "C2", "C3"], heads)
shot = os.path.join(OUT, "grid_header.png")
mv.grab().save(shot)
check("S2 grid grabbed", os.path.getsize(shot) > 10000, os.path.getsize(shot))
tips = [pn.name.toolTip() for pn in mv.panes]
check("S3 tile name tooltip = short name + old name", tips[0].startswith("C1 \u00b7 was abigail.ramoselli") and "was Cent 8" in tips[1]
      and "was reedthea.jeffrey@agastach" in tips[2], tips)
check("S3 tile header tooltip has the old name too", "was abigail.ramoselli" in mv.panes[0].head.toolTip(), mv.panes[0].head.toolTip())

# Profiles page card + closed row hold Profile objects made before the changes below
card = pages.ProfileCard(win.profiles, ctl.profiles[0]); card.refresh()
crow = pages.ClosedRow(win.profiles, ctl.profiles[1]); crow.refresh()
check("S3 card / closed row names + tooltips", card.name.text() == "C1" and "was abigail.ramoselli" in card.name.toolTip()
      and crow.name.text() == "C2" and "was Cent 8" in crow.name.toolTip(), (card.name.text(), card.name.toolTip(), crow.name.toolTip()))
ctl.changed.connect(card.refresh); ctl.changed.connect(crow.refresh)


# ---- S4 live changes ----
ok, msg = ctl.set_short_prefix("Cent")
pump(1.2)
heads2 = [pn.name.text() for pn in mv.panes]
check("S4 prefix 'Cent': open grid tiles show Cent1..Cent3 at once (no restart)", ok and heads2 == ["Cent1", "Cent2", "Cent3"], (msg, heads2))
check("S4 prefix 'Cent': card + closed row too", card.name.text() == "Cent1" and crow.name.text() == "Cent2", (card.name.text(), crow.name.text()))
mv.grab().save(os.path.join(OUT, "grid_prefix_cent.png"))
ok, msg = ctl.set_short_prefix("C")
ctl.restore_old_names(); pump(1.2)
heads3 = [pn.name.text() for pn in mv.panes]
check("S4 Restore old names: tiles show the old names live", heads3 == ["abigail.ramoselli", "Cent 8", "reedthea.jeffrey@agastach"], heads3)
mv.grab().save(os.path.join(OUT, "grid_restored.png"))
ctl.use_short_names(); pump(1.2)
heads4 = [pn.name.text() for pn in mv.panes]
check("S4 Use short names: C1, C2, C3 again (same numbers)", heads4 == ["C1", "C2", "C3"], heads4)
try:
    rec = ctl.phone._tile_rec(ctl.profile(dirs[0]), 0, True)
    check("S4 phone page tile record uses the new name (read per request)", rec["name"] == "C1" and rec["id"] == "sn0001", rec)
except Exception as e:
    check("S4 phone page tile record uses the new name (read per request)", False, repr(e))

# ---- S5 Settings > Profiles ----
sp = win.settings
sp.load(); pump(0.3)
check("S5 Settings > Profiles: prefix 'C', lock ON, button 'Restore old names'", sp.sn_prefix.text() == "C" and sp.t_snlock.isChecked()
      and sp.sn_undo.text() == "Restore old names", (sp.sn_prefix.text(), sp.t_snlock.isChecked(), sp.sn_undo.text()))
sp.sn_prefix.setText("C 1"); sp._sn_apply_prefix(); pump(0.3)
check("S5 a bad prefix is refused with a message, names unchanged", "space" in sp.sn_state.text().lower() and [p.name for p in ctl.profiles] == ["C1", "C2", "C3"],
      sp.sn_state.text())
sp.sn_undo.click(); pump(0.8)
check("S5 the button restores the old names (Undo) and becomes 'Use short names'", sp.sn_undo.text() == "Use short names"
      and [pn.name.text() for pn in mv.panes][0] == "abigail.ramoselli", sp.sn_undo.text())
sp.sn_undo.click(); pump(0.8)
check("S5 'Use short names' -> C1..C3", [pn.name.text() for pn in mv.panes] == ["C1", "C2", "C3"])
sp.t_snlock.setChecked(False); pump(0.3)
check("S5 lock OFF saved", ctl.short_names_info()["lock"] is False)
sp.t_snlock.setChecked(True); pump(0.3)
check("S5 lock ON again; rename refused while locked", ctl.short_names_info()["lock"] is True and ctl.rename(ctl.profiles[0], "X") is False)
sp.sn_undo.parentWidget().parentWidget().grab().save(os.path.join(OUT, "settings_profiles.png"))

# ---- S6 restart: settings from disk again ----
s2 = config.Settings()
check("S6 restart: migration not run again", short_names.migrate(s2) is False)
check("S6 restart: the same names", [short_names.display_name(s2, m) for m in s2["managed_profiles"]] == ["C1", "C2", "C3"])
check("S6 the live %APPDATA% was never used", config.SETTINGS_PATH.lower().startswith(OUT.lower()), config.SETTINGS_PATH)

print(f"SUMMARY {sum(R)}/{len(R)} PASS, {len(R) - sum(R)} FAIL", flush=True)
sys.stdout.flush()
os._exit(0 if all(R) else 1)          # no Qt teardown (it can crash at exit on Windows: 0xC0000005, a known harness quirk)
