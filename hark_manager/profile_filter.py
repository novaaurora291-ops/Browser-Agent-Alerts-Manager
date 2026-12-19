"""v1.0.46 Profiles page Filter: which profiles the Open / Closed tabs show (multi-select, OR inside a section, AND
across sections, on top of the search box), the sort order, and user-defined profile groups.

Pure logic (no Qt) so it is unit-tested directly. State lives in settings.json, backward compatible (both keys are
new and optional; an older build simply ignores them):
  "profile_filter": {"sel": ["usage:daily_low", "group:g2", ...], "sort": "last_used"}
  "profile_groups": [{"id": "g1", "name": "Team A", "members": ["<profile tag>", ...]}, ...]
Group IDs are 'g<n>', never reused (next number = highest ever + 1, kept in "profile_groups_next"), so a filter or
member list keeps pointing at the same group after a rename."""
import re
import time

DAY = 86400

# (section, [(key, label)])
SECTIONS = [
    ("Usage", [("usage:daily_low", "Daily low (<25%)"), ("usage:monthly_low", "Monthly low (<25%)"),
               ("usage:daily_empty", "Daily empty (0%)"), ("usage:full", "Full (100% both)"),
               ("usage:stale", "Not checked recently (>24 h)")]),
    ("Last used", [("used:today", "Today"), ("used:7d", "Last 7 days"), ("used:older", "Older than 7 days"),
                   ("used:never", "Never"), ("used:phone", "Last used from phone")]),
    ("Project", [("project:yes", "Has last project"), ("project:no", "No project")]),
]
SORTS = [("last_used", "Last used (newest first)"), ("usage", "Usage left (low first)"),
         ("name", "Name (C1, C2\u2026)"), ("checked", "Last checked")]
DEFAULT_SORT = "last_used"
LABELS = {k: lab for _, items in SECTIONS for k, lab in items}
SECTION_OF = {k: sec for sec, items in SECTIONS for k, _ in items}


def section_of(key):
    return "Groups" if key.startswith("group:") else SECTION_OF.get(key, "")


def _midnight(now):
    t = time.localtime(now)
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))


def test_key(key, info, now):
    """info: {"d", "m" (left %, None = no reading), "checked" (ts|0), "last_used" (ts|0), "last_src",
    "has_project" (bool), "groups" (set of ids)}."""
    d, m = info.get("d"), info.get("m")
    if key == "usage:daily_low":
        return d is not None and d < 25
    if key == "usage:monthly_low":
        return m is not None and m < 25
    if key == "usage:daily_empty":
        return d is not None and d <= 0
    if key == "usage:full":
        return d is not None and m is not None and d >= 100 and m >= 100
    if key == "usage:stale":
        c = info.get("checked") or 0
        return not c or now - c > DAY
    lu = info.get("last_used") or 0
    if key == "used:today":
        return bool(lu) and lu >= _midnight(now)
    if key == "used:7d":
        return bool(lu) and now - lu <= 7 * DAY
    if key == "used:older":
        return bool(lu) and now - lu > 7 * DAY
    if key == "used:never":
        return not lu
    if key == "used:phone":
        return info.get("last_src") == "phone"
    if key == "project:yes":
        return bool(info.get("has_project"))
    if key == "project:no":
        return not info.get("has_project")
    if key.startswith("group:"):
        return key[6:] in (info.get("groups") or ())
    return True


def matches(sel, info, now=None):
    """OR inside a section, AND across sections. An empty selection matches everything."""
    now = now or time.time()
    by = {}
    for k in sel or ():
        by.setdefault(section_of(k), []).append(k)
    return all(any(test_key(k, info, now) for k in ks) for ks in by.values())


def natural_key(s):
    """'C2' < 'C10' (numbers compared as numbers), case-insensitive."""
    return [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.split(r"(\d+)", (s or "").lower()) if x != ""]


def sort_key(sort, info, name):
    nk = natural_key(name)
    if sort == "usage":
        d, m = info.get("d"), info.get("m")
        if d is None:
            return (1, 0, nk)                  # no reading: last
        return (0, min(d, m), d + m, nk)
    if sort == "name":
        return (nk,)
    if sort == "checked":
        return (-(info.get("checked") or 0), nk)
    return (-(info.get("last_used") or 0), nk)


# ---------- persisted state ----------
def load_state(settings):
    st = settings.get("profile_filter") if hasattr(settings, "get") else None
    st = st if isinstance(st, dict) else {}
    gids = {g["id"] for g in groups(settings)}
    sel = [k for k in (st.get("sel") or []) if isinstance(k, str) and (k in LABELS or (k.startswith("group:") and k[6:] in gids))]
    sort = st.get("sort") if st.get("sort") in dict(SORTS) else DEFAULT_SORT
    return sel, sort


def save_state(settings, sel, sort):
    settings["profile_filter"] = {"sel": list(sel), "sort": sort}
    try:
        settings.save()
    except Exception:
        pass


def groups(settings):
    g = settings.get("profile_groups") if hasattr(settings, "get") else None
    return [x for x in (g or []) if isinstance(x, dict) and x.get("id")]


def _put_groups(settings, gs):
    settings["profile_groups"] = gs
    try:
        settings.save()
    except Exception:
        pass


def create_group(settings, name):
    name = (name or "").strip()
    if not name:
        return None
    gs = groups(settings)
    hi = max([int(g["id"][1:]) for g in gs if re.fullmatch(r"g\d+", g["id"])] + [int(settings.get("profile_groups_next") or 1) - 1, 0])
    gid = f"g{hi + 1}"
    settings["profile_groups_next"] = hi + 2
    gs.append({"id": gid, "name": name, "members": []})
    _put_groups(settings, gs)
    return gid


def rename_group(settings, gid, name):
    name = (name or "").strip()
    gs = groups(settings)
    for g in gs:
        if g["id"] == gid and name:
            g["name"] = name
            _put_groups(settings, gs)
            return True
    return False


def delete_group(settings, gid):
    gs = groups(settings)
    left = [g for g in gs if g["id"] != gid]
    if len(left) == len(gs):
        return False
    _put_groups(settings, left)
    st = settings.get("profile_filter")
    if isinstance(st, dict) and f"group:{gid}" in (st.get("sel") or []):
        save_state(settings, [k for k in st["sel"] if k != f"group:{gid}"], st.get("sort") or DEFAULT_SORT)
    return True


def add_members(settings, gid, tags):
    gs = groups(settings)
    for g in gs:
        if g["id"] == gid:
            mem = list(g.get("members") or [])
            mem += [t for t in tags if t and t not in mem]
            g["members"] = mem
            _put_groups(settings, gs)
            return True
    return False


def remove_members(settings, gid, tags):
    """gid None = remove the profiles from every group."""
    gs = groups(settings)
    tags = set(tags)
    hit = False
    for g in gs:
        if gid is None or g["id"] == gid:
            before = list(g.get("members") or [])
            g["members"] = [t for t in before if t not in tags]
            hit = hit or g["members"] != before
    _put_groups(settings, gs)
    return hit


def groups_of(settings, tag):
    return {g["id"] for g in groups(settings) if tag in (g.get("members") or [])}


def label_of(settings, key):
    if key.startswith("group:"):
        g = next((g for g in groups(settings) if g["id"] == key[6:]), None)
        return ("Group: " + g["name"]) if g else key
    return LABELS.get(key, key)


def chip_text(settings, key):
    sec = section_of(key)
    lab = label_of(settings, key)
    if sec in ("Groups",):
        return lab
    return f"{sec}: {lab}"
