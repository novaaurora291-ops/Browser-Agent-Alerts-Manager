"""Profiles page multi-select (v1.0.16): the selection model (checkboxes, master tri-state, drag range, Ctrl/Shift
click), the right-click menu's items, safe Delete Profile (path + running checks, store cleanup) and Stop Browser
(one profile's own Cent process tree, matched by its --user-data-dir). Pure logic: no Qt, so it is unit-tested alone."""
import json
import os
import stat
import time

NONE, PARTIAL, ALL = "none", "partial", "all"


# ======================= selection model =======================
class Selection:
    """Selected keys (profile dirs) among the VISIBLE rows of the current tab + search filter, in visible order.
    The selection never holds a key that is not visible: a new filter / tab drops what it hides."""

    def __init__(self):
        self.order = []          # visible keys, top to bottom (row number = index + 1)
        self.keys = set()
        self.anchor = None       # last single click / toggle: the start of a Shift+click range

    def set_visible(self, order):
        self.order = list(order)
        vis = set(self.order)
        self.keys &= vis
        if self.anchor not in vis:
            self.anchor = None
        return self.keys

    def number(self, k):
        """1-based row number in the visible order (0 when not visible)."""
        try:
            return self.order.index(k) + 1
        except ValueError:
            return 0

    def count(self):
        return len(self.keys)

    def state(self):
        """Master checkbox: none / partial (indeterminate '–') / all, over the visible rows only."""
        if not self.order or not self.keys:
            return NONE
        return ALL if self.keys >= set(self.order) else PARTIAL

    def select_all(self):
        self.keys = set(self.order)
        return self.keys

    def clear(self):
        self.keys = set()
        return self.keys

    def master_click(self):
        """All selected -> none; none or some -> all visible."""
        return self.clear() if self.state() == ALL else self.select_all()

    def toggle(self, k):
        if k in self.order:
            self.keys ^= {k}
            self.anchor = k
        return self.keys

    def only(self, k):
        self.keys = {k} if k in self.order else set()
        self.anchor = k if k in self.order else None
        return self.keys

    def span(self, a, b):
        """Keys between a and b (inclusive) in the visible order."""
        if a not in self.order or b not in self.order:
            return set()
        i, j = sorted((self.order.index(a), self.order.index(b)))
        return set(self.order[i:j + 1])

    def shift_to(self, k, add=False):
        """Shift+click: the range from the anchor to k (Ctrl+Shift adds it to what is selected)."""
        a = self.anchor if self.anchor in self.order else k
        rng = self.span(a, k)
        self.keys = (self.keys | rng) if add else rng
        return self.keys

    def drag(self, base, a, b):
        """Mouse drag from row a to row b: base (kept with Ctrl) plus every row in between."""
        self.keys = (set(base) & set(self.order)) | self.span(a, b)
        return self.keys

    def set(self, keys):
        self.keys = set(keys) & set(self.order)
        return self.keys


# ======================= right-click menu =======================
SEP = None


def stop_label(n):
    return "Stop Browser" if n <= 1 else f"Stop Browser ({n})"


def menu_items(n, tab="closed", n_open=None):
    """(id, text, icon) in menu order; None = divider. n = the live selection count. On the Open tab a
    'Stop Browser' section (n_open = selected profiles whose browser runs, default n) sits just above Delete."""
    items = [("select_all", "Select All", "checkbox"), ("unselect_all", "Unselect All", "box"), SEP,
             ("usage", "Check Usage", "gauge"), ("limit", "Check Limit", "shieldcheck"),
             ("install", "Install Hark Bridge", "puzzle"), SEP]
    if tab == "open":
        items += [("stop", stop_label(n if n_open is None else n_open), "stopfill"), SEP]
    return items + [("delete", f"Delete Profile ({n})", "trash")]


# ======================= Delete Profile =======================
def _norm(p):
    return os.path.normcase(os.path.abspath(p)).rstrip("\\/")


def _real(p):
    return os.path.normcase(os.path.realpath(p)).rstrip("\\/")


def is_link(p):
    """A symlink or an NTFS junction (never followed when deleting)."""
    try:
        if os.path.islink(p):
            return True
        isj = getattr(os.path, "isjunction", None)
        return bool(isj and isj(p))
    except OSError:
        return True


def path_inside(path, roots):
    """'' when `path` is a real folder strictly inside one of the roots (resolved, no link / junction on the way),
    else the reason it is refused."""
    if not path:
        return "no data folder recorded"
    if not os.path.isabs(path):
        return "data folder is not an absolute path"
    if is_link(path):
        return "data folder is a link / junction (not followed)"
    real = _real(path)
    if real != _norm(path):
        return "data folder resolves somewhere else (link / junction on its path)"
    for r in roots:
        if not r:
            continue
        rr = _real(r)
        try:
            inside = os.path.commonpath([rr, real]) == rr
        except ValueError:          # another drive
            inside = False
        if inside and real != rr:
            return ""
    return "outside the tool's BrowserProfiles folder"


def plan_delete(profiles, roots, running, protected=()):
    """profiles: [{key, tag, name, data_dir}]. running(profile) -> True while its browser runs. Returns
    (ok, refused) lists; refused items carry 'why'. Nothing is changed here."""
    ok, refused = [], []
    for p in profiles:
        why = path_inside(p.get("data_dir") or "", roots)
        if not why and p.get("tag") in protected:
            why = "part of the Shared Repo Team (remove it from the team first)"
        if not why:
            try:
                if running(p):
                    why = "running: Stop it first"
            except Exception as e:
                why = f"running check failed ({e})"
        (refused if why else ok).append(dict(p, why=why) if why else dict(p))
    return ok, refused


def _long(p):
    if os.name == "nt" and not p.startswith("\\\\?\\") and len(p) > 200:
        return "\\\\?\\" + os.path.abspath(p)
    return p


def _rm_file(p):
    try:
        os.unlink(p)
    except PermissionError:
        os.chmod(p, stat.S_IWRITE)
        os.unlink(p)


def rm_tree(path):
    """Delete a folder tree without ever following a link / junction: a link inside is removed itself, its target
    is not touched."""
    path = _long(path)
    with os.scandir(path) as it:
        entries = list(it)
    for e in entries:
        full = e.path
        try:
            junc = getattr(e, "is_junction", lambda: False)()
        except OSError:
            junc = False
        if e.is_symlink() or junc:
            try:
                os.rmdir(full)            # directory symlink / junction: removes the link only
            except OSError:
                _rm_file(full)
        elif e.is_dir(follow_symlinks=False):
            rm_tree(full)
        else:
            _rm_file(full)
    try:
        os.rmdir(path)
    except PermissionError:
        os.chmod(path, stat.S_IWRITE)
        os.rmdir(path)


def delete_folder(path, roots):
    """Re-checks the path right before deleting. Returns '' on success (folder gone) or the reason."""
    why = path_inside(path, roots)
    if why:
        return why
    if not os.path.exists(path):
        return ""
    last = ""
    for i in range(3):          # a just-closed browser can hold a file for a moment
        try:
            rm_tree(path)
        except OSError as e:
            last = str(e)
        if not os.path.exists(path):
            return ""
        time.sleep(1 + i)
    return f"could not delete the folder: {last[:120]}"


def _drop_json(path, tags):
    """Remove profiles[tag] entries from one of the per-profile JSON stores ({"v", "profiles": {tag: ...}})."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return []
    profs = d.get("profiles") if isinstance(d, dict) else None
    if not isinstance(profs, dict):
        return []
    gone = [t for t in tags if t in profs]
    if not gone:
        return []
    for t in gone:
        profs.pop(t, None)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)
    return gone


def purge_settings(data, tags, keys):
    """Remove the profiles from the settings dict: managed_profiles by ID, aliases + hidden_profiles by key."""
    tags, keys = set(tags), set(keys)
    before = len(data.get("managed_profiles") or [])
    data["managed_profiles"] = [m for m in (data.get("managed_profiles") or []) if m.get("id") not in tags]
    data["aliases"] = {k: v for k, v in (data.get("aliases") or {}).items() if k not in keys}
    data["hidden_profiles"] = [k for k in (data.get("hidden_profiles") or []) if k not in keys]
    return before - len(data["managed_profiles"])


# ======================= Stop: one profile's own process tree =======================
def _udd(cmdline):
    for a in cmdline or []:
        if a.startswith("--user-data-dir="):
            return _norm(a.split("=", 1)[1].strip('"'))
    return None


def pid_tree(procs, data_dir, exe):
    """procs: [{pid, ppid, name, exe, cmdline}] (a process snapshot). The PIDs of the Cent browser running with
    this --user-data-dir: its browser process(es), their chrome.exe descendants, and any helper carrying the same
    user-data-dir. A process of another user-data-dir (another Cent profile / personal Chrome) is never included."""
    want, exe = _norm(data_dir), _norm(exe) if exe else ""
    cent = {p["pid"]: p for p in procs if (p.get("name") or "").lower() == "chrome.exe"
            and (not exe or _norm(p.get("exe") or "") == exe)}
    roots = {pid for pid, p in cent.items() if _udd(p.get("cmdline")) == want
             and not any(a.startswith("--type=") for a in p.get("cmdline") or [])}
    out = {pid for pid, p in cent.items() if _udd(p.get("cmdline")) == want}
    kids = {}
    for pid, p in cent.items():
        kids.setdefault(p.get("ppid"), []).append(pid)
    stack = list(out)
    while stack:
        for c in kids.get(stack.pop(), []):
            u = _udd(cent[c].get("cmdline"))
            if c not in out and (u is None or u == want):
                out.add(c)
                stack.append(c)
    return out, roots


def snapshot():
    import psutil
    out = []
    for pr in psutil.process_iter(["pid", "ppid", "name", "exe", "cmdline"]):
        try:
            i = pr.info
            if (i.get("name") or "").lower() == "chrome.exe":
                out.append({"pid": i["pid"], "ppid": i.get("ppid"), "name": i.get("name"), "exe": i.get("exe") or "",
                            "cmdline": i.get("cmdline") or []})
        except Exception:
            continue
    return out


def mark_clean_exit(data_dir):
    """After a forced stop: tell Cent the last session ended normally (no 'Restore pages?' bubble next launch)."""
    p = os.path.join(data_dir, "Default", "Preferences")
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        prof = d.setdefault("profile", {})
        if prof.get("exit_type") == "Normal" and prof.get("exited_cleanly") is True:
            return False
        prof["exit_type"], prof["exited_cleanly"] = "Normal", True
        tmp = p + ".hbm.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, separators=(",", ":"))
        os.replace(tmp, p)
        return True
    except (OSError, ValueError):
        return False
