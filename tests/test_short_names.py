"""v1.0.40 short profile names (C1, C2, C3): migration, numbering, Undo, prefix change, uniqueness, idempotency,
lock / rename, live update of the SAME Profile objects (open cards / tiles), add_profile, ids + folders unchanged.
Pure script (no pytest). Isolated APPDATA in a temp dir; never the live %APPDATA%.
usage: python tests/test_short_names.py [code_root]"""
import copy, json, os, sys, tempfile, types
ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
_T = tempfile.mkdtemp(prefix="hbm_sn_")
os.environ["APPDATA"] = os.path.join(_T, "Roaming"); os.environ["LOCALAPPDATA"] = os.path.join(_T, "Local")
os.environ["HBM_QSETTINGS_INI"] = os.path.join(_T, "multiview_qsettings.ini")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
R = []


def check(name, ok, info=""):
    R.append(bool(ok)); print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"), flush=True)


from hark_manager import short_names as sn, config, chrome   # noqa: E402
assert config.APPDATA.lower().startswith(_T.lower()), config.APPDATA


class S(dict):
    """Settings stand-in: [] like config.Settings (missing key -> DEFAULTS), save() counts."""
    saves = 0

    def __getitem__(self, k):
        return self.get(k, copy.deepcopy(config.DEFAULTS.get(k)))

    def save(self):
        S.saves += 1


def recs(names):
    return [{"id": f"id{i}", "name": n, "exe": "x", "data_dir": f"D:\\P\\{n}_{i}", "created": 100 + i} for i, n in enumerate(names)]


def shown(s):
    al = s["aliases"] or {}
    out = []
    for m in s["managed_profiles"]:
        if m.get("legacy"):
            continue
        d = "hbm:" + m["id"]
        a = al.get(d, "")
        a = "" if (a and sn.enabled(s) and sn.locked(s)) else a
        out.append(a or sn.display_name(s, m))
    return out


logs = []
L = logs.append

# ---- M: migration ----
s = S(managed_profiles=recs(["abigail.ramoselli", "Cent 8", "reedthea.jeffrey", "Old legacy", "zeta"]),
      aliases={"hbm:id2": "reedthea.jeffrey@agastach", "hbm:id4": "Zed alias"})
s["managed_profiles"][3]["legacy"] = True
before = copy.deepcopy(s["managed_profiles"])
check("M1 migrate returns True on the first start", sn.migrate(s, L) is True)
check("M2 shown names C1..C4 in list (creation) order, legacy skipped", shown(s) == ["C1", "C2", "C3", "C4"], shown(s))
check("M3 numbers 1..4, legacy has no number", [m.get("num") for m in s["managed_profiles"]] == [1, 2, 3, None, 4],
      [m.get("num") for m in s["managed_profiles"]])
check("M4 old_name = old shown name (alias first, else name)",
      [m.get("old_name") for m in s["managed_profiles"]] == ["abigail.ramoselli", "Cent 8", "reedthea.jeffrey@agastach", None, "Zed alias"],
      [m.get("old_name") for m in s["managed_profiles"]])
check("M5 aliases moved to old_alias (Undo puts them back)", s["aliases"] == {} and s["managed_profiles"][2]["old_alias"] == "reedthea.jeffrey@agastach"
      and s["managed_profiles"][4]["old_alias"] == "Zed alias", (s["aliases"], s["managed_profiles"][2]))
check("M6 ids, data_dirs, record names, created untouched (no folder rename)",
      all(a[k] == b[k] for a, b in zip(before, s["managed_profiles"]) for k in ("id", "data_dir", "name", "created", "exe")))
check("M7 settings marked migrated 1.0.40, prefix C, lock ON", s["short_names"].get("migrated") == "1.0.40" and s["short_names"]["prefix"] == "C"
      and s["short_names"]["lock"] is True and s["short_names"]["enabled"] is True, s["short_names"])
check("M8 migration logged with the order", any("abigail.ramoselli -> C1" in x and "Zed alias -> C4" in x for x in logs), logs)

# ---- I: idempotency ----
snap = json.dumps(s, sort_keys=True)
check("I1 second start: migrate returns False", sn.migrate(s, L) is False)
check("I2 second start changes nothing", json.dumps(s, sort_keys=True) == snap)
s["aliases"] = {"hbm:id0": "typed later"}               # e.g. an alias made while unlocked
sn.migrate(s, L)
check("I3 a later start never re-renames (alias stays, numbers stay)", s["aliases"] == {"hbm:id0": "typed later"}
      and [m.get("num") for m in s["managed_profiles"]] == [1, 2, 3, None, 4])
s["aliases"] = {}

# ---- N: numbering of new profiles ----
r = s["managed_profiles"]
check("N1 next free = 5 (no gaps)", sn.next_free(r) == 5)
del r[1]                                                 # delete C2
check("N2 after deleting C2 the next new profile gets C2 (smallest free)", sn.next_free(r) == 2)
r.append({"id": "idN", "name": "new.person", "exe": "x", "data_dir": "D:\\P\\new", **sn.new_record_fields(s, r, "new.person")})
check("N3 new record: num 2, old_name = requested name", r[-1]["num"] == 2 and r[-1]["old_name"] == "new.person", r[-1])
check("N4 others keep their numbers (C1, C3, C4 unchanged)", shown(s) == ["C1", "C3", "C4", "C2"], shown(s))
r.append({"id": "idM", "name": "from old version", "exe": "x", "data_dir": "D:\\P\\m"})      # record without a number
check("N5 a record without a number is numbered at the next start (smallest free = 5)", sn.migrate(s, L) is True and r[-1]["num"] == 5
      and r[-1]["old_name"] == "from old version", r[-1])

# ---- U: uniqueness ----
r[-1]["num"] = 3                                         # hand-edited duplicate
sn.ensure_numbers(r, {})
nums = [m["num"] for m in sn.eligible(r)]
check("U1 duplicate number repaired, all unique", len(nums) == len(set(nums)) and r[1]["num"] == 3 and r[-1]["num"] == 5, nums)
check("U2 shown names unique", len(set(shown(s))) == len(shown(s)), shown(s))

# ---- P: prefix ----
ok, msg = sn.set_prefix(s, "Cent", L)
check("P1 prefix 'Cent' -> Cent1, Cent3 ... for every profile", ok and shown(s)[0] == "Cent1" and all(x.startswith("Cent") for x in shown(s)), (ok, msg, shown(s)))
for bad in ("", "  ", "C 1", "C1", "ABCDEFGHI"):
    ok, msg = sn.set_prefix(s, bad, L)
    check(f"P2 prefix {bad!r} refused ({msg})", not ok and msg and sn.prefix(s) == "Cent")
ok, _ = sn.set_prefix(s, " C ", L)
check("P3 back to 'C' (trimmed)", ok and sn.prefix(s) == "C" and shown(s)[0] == "C1", shown(s))

# ---- K: lock / rename ----
al = {"hbm:id0": "My main"}
s["aliases"] = al
check("K1 locked: an alias never shows", shown(s)[0] == "C1")
sn.set_lock(s, False, L)
check("K2 unlocked: the Rename alias shows", shown(s)[0] == "My main", shown(s))
check("K3 name_taken: another profile's shown name refused (case-insensitive)", sn.name_taken(s, r, al, "c3", skip_dir="hbm:id0"))
check("K4 name_taken: own name / a free name allowed", not sn.name_taken(s, r, al, "My main", skip_dir="hbm:id0") and
      not sn.name_taken(s, r, al, "Fresh", skip_dir="hbm:id0"))
sn.set_lock(s, True, L)
s["aliases"] = {}

# ---- D: Undo (Restore old names) + Use short names again ----
nums_before = {m["id"]: m["num"] for m in sn.eligible(r)}
sn.restore(s, L)
check("D1 Undo: old names back (record names + old aliases)", shown(s) == ["abigail.ramoselli", "reedthea.jeffrey@agastach", "Zed alias", "new.person", "from old version"], shown(s))
check("D2 Undo keeps the numbers", {m["id"]: m["num"] for m in sn.eligible(r)} == nums_before)
check("D3 Undo stays after a restart (no re-migration)", sn.migrate(s, L) is False and shown(s)[0] == "abigail.ramoselli")
sn.reapply(s, L)
check("D4 'Use short names': the same numbers again", shown(s) == ["C1", "C3", "C4", "C2", "C5"] and s["aliases"] == {}, (shown(s), s["aliases"]))
check("D5 ids / folders still untouched after all of it", [m["data_dir"] for m in r[:3]] == [before[0]["data_dir"], before[2]["data_dir"], before[3]["data_dir"]])

# ---- E: empty / fresh install ----
e = S(managed_profiles=[])
check("E1 fresh install: migrate marks done, first new profile = C1", sn.migrate(e, L) and sn.next_free(e["managed_profiles"]) == 1 and sn.enabled(e))

# ---- C: Controller.reload_profiles / add_profile / rename with the real code ----
from hark_manager import core   # noqa: E402


class Sig:
    def __init__(self): self.n = 0
    def emit(self, *a): self.n += 1


chrome.set_cent_exe = lambda exe: None
chrome.norm_path = lambda x: x
chrome.managed_email = lambda d: ""
config.bridge_token = lambda tag: "tok"
config.ensure_profile_extension = lambda d, t: None
set_names = []
chrome.set_profile_name = lambda d, n: set_names.append((d, n))
PROF = os.path.join(_T, "profiles")
config.browser_profiles_dir = lambda: (os.makedirs(PROF, exist_ok=True), PROF)[1]
cs = S(managed_profiles=[{"id": t, "name": n, "exe": "C:\\Cent\\chrome.exe", "data_dir": os.path.join(PROF, t)} for t, n in
                         (("a1", "abigail.ramoselli"), ("b2", "Cent 8"), ("c3", "reedthea.jeffrey"))],
       aliases={"hbm:c3": "reedthea.jeffrey@agastach.alvias.us"}, browser_exe="C:\\Cent\\chrome.exe")
ctl = types.SimpleNamespace(settings=cs, changed=Sig(), alerts=types.SimpleNamespace(only=set()),
                            bridge=types.SimpleNamespace(set_tokens=lambda t: None), windows={}, embedded={})
ctl.cent_exe = lambda: "C:\\Cent\\chrome.exe"
ctl.cent_status = lambda: (True, "")
for f in ("reload_profiles", "profile", "rename", "rename_blocked", "short_names_info", "_short_names_changed", "set_short_prefix",
          "set_short_lock", "restore_old_names", "use_short_names", "next_short_name", "add_profile", "open_in", "refresh_windows"):
    setattr(ctl, f, types.MethodType(getattr(core.Controller, f), ctl))
ctl.profiles = []
ctl.reload_profiles()
names = [p.name for p in ctl.profiles]
check("C1 Controller: existing profiles shown C1, C2, C3 on the first start", names == ["C1", "C2", "C3"], names)
p3 = ctl.profile("hbm:c3")
check("C2 old name kept for the tooltip / details", p3.old_name == "reedthea.jeffrey@agastach.alvias.us" and "was reedthea.jeffrey@agastach.alvias.us" in p3.name_tip(), p3.name_tip())
check("C3 directory / tag / data_dir unchanged", p3.directory == "hbm:c3" and p3.tag == "c3" and p3.data_dir == os.path.join(PROF, "c3"))
objs = [id(p) for p in ctl.profiles]
ok, msg = ctl.set_short_prefix("Cent")
check("C4 prefix change: the SAME Profile objects (open cards / tiles) now say Cent1..Cent3", ok and [id(p) for p in ctl.profiles] == objs
      and [p.name for p in ctl.profiles] == ["Cent1", "Cent2", "Cent3"], (msg, [p.name for p in ctl.profiles]))
check("C5 changed signal emitted (UI refresh)", ctl.changed.n >= 2, ctl.changed.n)
ctl.set_short_prefix("C")
check("C6 locked: rename refused with a reason", ctl.rename(p3, "Mine") is False and "locked" in ctl.rename_blocked(p3).lower() and p3.name == "C3")
ctl.set_short_lock(False)
check("C7 unlocked: rename to another profile's name refused", ctl.rename(p3, "c1") is False and p3.name == "C3")
check("C8 unlocked: rename to a free name works", ctl.rename(p3, "Mine") is True and p3.name == "Mine", p3.name)
ctl.rename(p3, "")
ctl.set_short_lock(True)
n = ctl.restore_old_names()
check("C9 Restore old names: old names back on the same objects", [p.name for p in ctl.profiles] == ["abigail.ramoselli", "Cent 8", "reedthea.jeffrey@agastach.alvias.us"]
      and [id(p) for p in ctl.profiles] == objs, [p.name for p in ctl.profiles])
check("C10 next_short_name is '' while short names are off", ctl.next_short_name() == "")
ctl.use_short_names()
check("C11 Use short names: C1, C2, C3 again", [p.name for p in ctl.profiles] == ["C1", "C2", "C3"])
saved = json.loads(json.dumps(dict(cs)))
ctl.reload_profiles(); ctl.reload_profiles()
check("C12 idempotent: more starts / reloads change nothing", json.loads(json.dumps(dict(cs))) == saved)
check("C13 next new profile = C4", ctl.next_short_name() == "C4")
r = ctl.add_profile("julia.newmail", launch=False)
q = ctl.profile("hbm:" + r["tag"])
check("C14 add_profile: the new profile is C4, old name = requested name, folder from the requested name",
      r["name"] == "C4" and q.name == "C4" and q.old_name == "julia.newmail" and os.path.basename(q.data_dir).startswith("julia-newmail_"), (r, q.old_name, q.data_dir))
del cs["managed_profiles"][1]                            # delete C2 (as delete_profiles does)
ctl.reload_profiles()
check("C15 after deleting C2 the others keep their names (no renumbering)", [p.name for p in ctl.profiles] == ["C1", "C3", "C4"])
check("C16 next new profile fills the gap: C2", ctl.next_short_name() == "C2")
check("C17 short_names_info", ctl.short_names_info() == {"enabled": True, "prefix": "C", "lock": True, "count": 3}, ctl.short_names_info())
check("C18 a closed profile renamed (unlocked) gets Cent's own profile name written; nothing written for the C-name changes",
      (os.path.join(PROF, "c3"), "Mine") in set_names and all(n_ in ("Mine", "C3") for _d, n_ in set_names), set_names)

print(f"SUMMARY {sum(R)}/{len(R)} PASS, {len(R) - sum(R)} FAIL")
sys.exit(0 if all(R) else 1)
