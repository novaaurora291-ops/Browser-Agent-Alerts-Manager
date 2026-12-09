"""Referral link for Add profile: 'hark.com/r/DZH3MW' (with or without https://, www.)."""
import re

_RE = re.compile(r"^(?:https?://)?(?:www\.)?hark\.com/r/([A-Za-z0-9]{4,16})/?(?:[?#].*)?$", re.I)
INVITED_RE = re.compile(r"(you['\u2019]ve been invited|invited you|invited by)", re.I)


def parse(text):
    """'' -> ('', '') (no referral); a valid link -> (https URL, code); anything else -> (None, error text)."""
    t = (text or "").strip()
    if not t:
        return "", ""
    m = _RE.match(t)
    if not m:
        return None, "Referral link sahi nahi. Format: hark.com/r/DZH3MW"
    code = m.group(1)
    return f"https://hark.com/r/{code}", code
