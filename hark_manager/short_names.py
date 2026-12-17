"""v1.0.40 short sequential profile names: C1, C2, C3 ...

Only the DISPLAY name changes. A profile's id, its folder / user-data-dir and everything stored under its id stay
exactly as they are (no folder is ever renamed).

Settings (settings["short_names"]):
    {"enabled": True, "prefix": "C", "lock": True, "migrated": "1.0.40", "t": <time>}
Per managed profile record (settings["managed_profiles"][i]):
    "num"       its number N (unique; the display name is <prefix><N>)
    "old_name"  the name it showed before it got its number (alias, else its name): shown in tooltips / details
    "old_alias" its Rename alias before the migration (moved out of settings["aliases"]; Undo puts it back)
The record's own "name" is never changed, so Undo ("Restore old names") only has to switch the short names off and put
the old aliases back.

Rules:
  - Migration runs once (first start of v1.0.40): every non-legacy profile in the order of
    settings["managed_profiles"] (= creation order, the list is append-only) gets 1, 2, 3 ...; a second start only
    numbers profiles that have no number yet (nothing is re-renamed).
  - A new profile gets the SMALLEST FREE number (after deleting C2 of C1..C4 the next new one is C2 again; no gaps
    are closed by renumbering the others).
  - Numbers are unique; a duplicate (hand-edited settings) is repaired by giving the later record a free number.
  - Lock ON (default): every profile shows <prefix><N>, Rename is refused. Lock OFF: Rename may give a profile its
    own name (it must not equal another profile's shown name).
  - The prefix must not be empty, has no spaces, at most 8 characters and must not end with a digit ("C1" + 2 would
    read like C12).
"""
import time

KEY = "short_names"
DEFAULT_PREFIX = "C"
MIGRATION = "1.0.40"
MAX_PREFIX = 8


def _dir(m):
    return "hbm:" + str(m.get("id"))


def cfg(settings):
    c = settings[KEY]
    return dict(c) if isinstance(c, dict) else {}


def enabled(settings):
    return bool(cfg(settings).get("enabled"))


def prefix(settings):
    return cfg(settings).get("prefix") or DEFAULT_PREFIX


def locked(settings):
    c = cfg(settings)
    return bool(c.get("lock", True))


def short(pfx, num):
    return f"{pfx}{int(num)}"


def check_prefix(text):
    """(clean prefix, '') or ('', error text)."""
    t = (text or "").strip()
    if not t:
        return "", "The prefix cannot be empty."
    if any(ch.isspace() for ch in t):
        return "", "The prefix cannot contain spaces."
    if len(t) > MAX_PREFIX:
        return "", f"The prefix can have at most {MAX_PREFIX} characters."
    if t[-1].isdigit():
        return "", "The prefix cannot end with a digit (C1 + 2 would read like C12)."
    return t, ""


def eligible(recs):
    return [m for m in recs if not m.get("legacy") and m.get("id")]


def used_numbers(recs, skip=None):
    out = set()
    for m in eligible(recs):
        if m is skip:
            continue
        try:
            n = int(m.get("num") or 0)
        except (TypeError, ValueError):
            n = 0
        if n > 0:
            out.add(n)
    return out


def next_free(recs, skip=None):
    """The smallest positive number no profile uses."""
    used = used_numbers(recs, skip)
    n = 1
    while n in used:
        n += 1
    return n


def _old_display(m, aliases):
    return (aliases.get(_dir(m)) or m.get("name") or m.get("id") or "").strip()


def ensure_numbers(recs, aliases):
    """Give every eligible record without a (valid, unique) number the next free one, in list order. Records that
    already have a number keep it. Returns the number of records changed."""
    changed = 0
    seen = set()
    for m in eligible(recs):
        try:
            n = int(m.get("num") or 0)
        except (TypeError, ValueError):
            n = 0
        if n <= 0 or n in seen:
            # not numbered yet, or a duplicate of an earlier record: the smallest number nobody else holds
            taken = seen | {int(x.get("num") or 0) for x in eligible(recs) if x is not m and str(x.get("num") or "").isdigit()}
            n = 1
            while n in taken:
                n += 1
            m["num"] = n
            if not m.get("old_name"):
                m["old_name"] = _old_display(m, aliases)
            changed += 1
        seen.add(n)
    return changed


def migrate(settings, log=lambda m: None):
    """One-time switch to short names (first start of v1.0.40), then only numbering of new records.
    Returns True when the settings changed (the caller saves)."""
    c = cfg(settings)
    recs = list(settings["managed_profiles"] or [])
    aliases = dict(settings["aliases"] or {})
    if c.get("migrated"):
        n = ensure_numbers(recs, aliases)
        if n:
            settings["managed_profiles"] = recs
            log(f"short names: {n} new profile(s) numbered")
        return bool(n)
    order = []
    for m in eligible(recs):
        old = _old_display(m, aliases)
        m["old_name"] = old
        al = aliases.pop(_dir(m), None)
        if al:
            m["old_alias"] = al
        m.pop("num", None)
    ensure_numbers(recs, {})
    pfx = c.get("prefix") or DEFAULT_PREFIX
    for m in eligible(recs):
        order.append(f"{m.get('old_name')} -> {short(pfx, m['num'])}")
    settings["managed_profiles"] = recs
    settings["aliases"] = aliases
    settings[KEY] = {"enabled": True, "prefix": pfx, "lock": c.get("lock", True), "migrated": MIGRATION,
                     "t": time.time()}
    log("short names: migration " + MIGRATION + " (ids / folders unchanged): " + "; ".join(order))
    return True


def display_name(settings, m, alias=""):
    """The name a profile record shows (Manager UI, phone page, Cent's own profile name)."""
    c = cfg(settings)
    base = (alias or m.get("name") or m.get("id") or "")
    if not c.get("enabled") or not m.get("num"):
        return base
    if alias and not c.get("lock", True):
        return alias
    return short(c.get("prefix") or DEFAULT_PREFIX, m["num"])


def old_name(m):
    return (m.get("old_name") or "").strip()


def set_prefix(settings, text, log=lambda m: None):
    """(ok, message). Takes effect at once for every profile (open ones included)."""
    pfx, err = check_prefix(text)
    if err:
        return False, err
    c = cfg(settings)
    if (c.get("prefix") or DEFAULT_PREFIX) == pfx:
        return True, f"Prefix is already {pfx}."
    old = c.get("prefix") or DEFAULT_PREFIX
    c["prefix"] = pfx
    settings[KEY] = c
    log(f"short names: prefix {old} -> {pfx}")
    return True, f"Profiles are now named {pfx}1, {pfx}2, {pfx}3 ..."


def set_lock(settings, on, log=lambda m: None):
    c = cfg(settings)
    c["lock"] = bool(on)
    settings[KEY] = c
    log(f"short names: lock {'ON' if on else 'OFF'}")


def restore(settings, log=lambda m: None):
    """Undo: the old names come back (record names untouched, old aliases put back). Numbers are kept so
    'Use short names' gives every profile the same number again. Returns the number of profiles affected."""
    c = cfg(settings)
    recs = list(settings["managed_profiles"] or [])
    aliases = dict(settings["aliases"] or {})
    n = 0
    for m in eligible(recs):
        al = m.get("old_alias")
        if al and not aliases.get(_dir(m)):
            aliases[_dir(m)] = al
        n += 1
    c["enabled"] = False
    c.setdefault("migrated", MIGRATION)      # never migrated again: Undo stays undone after a restart
    settings[KEY] = c
    settings["aliases"] = aliases
    settings["managed_profiles"] = recs
    log(f"short names: restored old names for {n} profile(s)")
    return n


def reapply(settings, log=lambda m: None):
    """'Use short names' after an Undo: the same numbers again; aliases move back into old_alias."""
    c = cfg(settings)
    recs = list(settings["managed_profiles"] or [])
    aliases = dict(settings["aliases"] or {})
    ensure_numbers(recs, aliases)
    for m in eligible(recs):
        al = aliases.pop(_dir(m), None)
        if al:
            m["old_alias"] = al
    c["enabled"] = True
    c.setdefault("prefix", DEFAULT_PREFIX)
    c.setdefault("migrated", MIGRATION)
    settings[KEY] = c
    settings["aliases"] = aliases
    settings["managed_profiles"] = recs
    log("short names: short names on again")
    return True


def new_record_fields(settings, recs, requested=""):
    """For add_profile: {num, old_name} of a new record (the smallest free number)."""
    return {"num": next_free(recs), "old_name": (requested or "").strip()}


def name_taken(settings, recs, aliases, name, skip_dir=None):
    """True when `name` equals (case-insensitive) the shown name of another profile."""
    k = (name or "").strip().lower()
    for m in eligible(recs):
        if _dir(m) == skip_dir:
            continue
        if display_name(settings, m, aliases.get(_dir(m), "")).lower() == k:
            return True
    return False
