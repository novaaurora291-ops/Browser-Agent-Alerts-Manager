"""Project Cover (v1.0.32): Get Cover in a Live Multi-View tile asks Hark, in the profile's active project chat, for
a short project title, a wide `Cover` image (6:1 strip), a two-line Roman Urdu summary and a `Current UI` screenshot.

Reuses the Get Note flow (get_note.NoteRequests: the chat is fixed at the click, verify -> ONE send with its own
dispatch ID -> only Hark's reply to OUR message counts). What differs:
  reply      content.js reports `cover` for the latest Get Cover prompt in a chat: Hark's entries after it (text and
             the Hark file attachments /api/files/..., by file name), wherever the prompt sits. It is read from ANY tab
             of the profile that shows the chat captured at the click, so a project switch in the tile never moves the
             result to another chat: it is saved to the click's chat once that chat's reply is seen.
  files      the Cover / Current UI images are downloaded by the profile's own bridge (sw.js fetch_file, this
             profile's cookies, hark.com only) and handed back as file_result.
  storage    CoverStore: LOCALDATA\\covers\\index.json + image files, keyed by profile ID + chat URL. A new cover
             replaces the old one only after everything was saved; a failed Get Cover keeps the old cover.
"""
import base64
import hashlib
import json
import os
import re
import urllib.parse
import time
import uuid

from . import config
from .config import log
from .get_note import NoteRequests
from .project_notes import chat_url, project_of

# the ONE Get Cover prompt (exact text from the user's spec)
PROMPT = ("Isi chat ke current project ka short title do. `Cover` ke naam se ek wide image attach karo jo project ka main "
          "idea ek nazar mein samjha de. Main visual center mein rakho taake image 6:1 strip mein fit ho. Roman Urdu mein "
          "do short lines likho. Pehli mein project ka maqsad aur doosri mein abhi kya kaam chal raha hai. `Current UI` ke "
          "naam se isi project ki running app ka actual screenshot attach karo. Agar screenshot capture nahi ho sakta to "
          "`Current UI unavailable` likho.")
PROMPT_START = "isi chat ke current project ka short title do"      # content.js COVER_START (lower case)
UNAVAILABLE = "Current UI unavailable"

ACTIVE = ("queued", "verifying", "waiting", "sending", "reading", "fetching")
FILE_HOST = "https://hark.com/"
MAX_FILE = 15 * 1024 * 1024
ROOT = os.path.join(config.LOCALDATA, "covers")


# ---------------------------------------------------------------- parsing (pure, unit tested)
_MD = re.compile(r"[*_`#>]+")
_LABEL = re.compile(r"^(short\s+)?(project\s+)?(title|naam|name|heading|unwan)\s*[:\-\u2013\u2014]\s*", re.I)
_L1 = re.compile(r"^((pehli|pahli|first)(\s+line)?|line\s*1|1\s*[.)]|maqsad|purpose|goal)\s*[:\-\u2013\u2014]\s*", re.I)
_L2 = re.compile(r"^((doosri|dusri|dosri|second)(\s+line)?|line\s*2|2\s*[.)]|abhi(\s+kya\s+kaam\s+chal\s+raha\s+hai)?|"
                 r"current\s+work|kaam|status|progress)\s*[:\-\u2013\u2014]\s*", re.I)
_FILE = re.compile(r"\.(png|jpe?g|webp|gif|bmp)$", re.I)
_SKIP = re.compile(r"^(cover|cover image|current ui|current ui screenshot|screenshot|summary|khulasa|project ka khulasa|"
                   r"roman urdu|lines?|image|images|attachment|attachments)\s*[:.]?$", re.I)
_INTRO = re.compile(r"^(yeh|ye|here|lijiye|lo|done|theek|ok|okay|sure|zaroor)\b.*[:!]$", re.I)


def _clean_line(x):
    x = _MD.sub("", x or "").strip()
    x = re.sub(r"^[\-\u2022\u25cf\u25aa]\s*", "", x).strip()
    x = re.sub(r"^\(?[0-9][.)]\s+", "", x).strip()             # '1. Maqsad: ...' / '2) Abhi: ...'

    return x.strip("\"'\u201c\u201d\u2018\u2019 ").strip()


_UNAV = re.compile(r"current\s*ui(\s+screenshot)?\s*[:\-\u2013\u2014]?\s*(is\s+)?(unavailable|not\s+available|"
                   r"available\s+nahi(\s+hai)?|dastiyab\s+nahi(\s+hai)?)\s*[.!]?", re.I)
_SENT = re.compile(r"(?<=[.!?])\s+(?=\S)")
_INLINE_LABEL = re.compile(r"\s+(?=(maqsad|purpose|goal|abhi|doosri\s+line|pehli\s+line|title)\s*[:\-\u2013\u2014]\s)", re.I)
_ABHI = re.compile(r"^abhi\b", re.I)


def parse_cover_text(text):
    """Hark's Get Cover reply text -> {"title", "lines": [l1, l2], "ui_unavailable"}. Labels such as `Title:`,
    `Pehli line:` / `Doosri line:` are removed; image captions, file names and an intro line are skipped.
    When Hark writes everything inline in one paragraph ("Title. Maqsad: ... Abhi ... Current UI unavailable."),
    the text before the first '.' or ':' (up to 6 words) is the title and the rest splits into maqsad / abhi."""
    r = _parse_lines((text or "").splitlines())
    if r["title"] and all(r["lines"]):
        return r
    r2 = _parse_lines(_inline_lines(text or ""))
    score = lambda x: bool(x["title"]) + sum(1 for l in x["lines"] if l)
    return r2 if score(r2) > score(r) else r


def _inline_lines(text):
    """Split one-paragraph replies into separate lines: a short title head, then one line per labelled part
    (Maqsad / Abhi ...); plain follow-on sentences stay with the part before them."""
    out, first = [], True
    for raw in text.splitlines():
        x = _clean_line(raw)
        if not x:
            continue
        x = _UNAV.sub(" Current UI unavailable. ", x).strip()
        _lw = re.compile(r"(maqsad|purpose|goal|abhi|doosri\s+line|pehli\s+line|title)", re.I)
        pieces = [p.strip() for p in _INLINE_LABEL.split(x) if p and p.strip() and not _lw.fullmatch(p.strip())]
        segs = []
        for p in pieces:
            segs += [q.strip() for q in _SENT.split(p) if q.strip()]
        if first and segs:
            m = re.match(r"^([^.:]{2,80}?)\s*[.:]\s+(\S.*)$", segs[0])
            head = m.group(1).strip() if m else ""
            if head and len(head.split()) <= 6 and not (_LABEL.match(head + ":") or _L1.match(head + ":") or
                                                         _L2.match(head + ":") or UNAVAILABLE.lower() in head.lower()):
                segs = [head, m.group(2).strip()] + segs[1:]
                out.append(segs.pop(0))
            elif head == "" and len(segs) == 1 and len(segs[0].split()) <= 6:
                out.append(segs.pop(0))
            first = False
        for q in segs:
            new_part = bool(_L1.match(q) or _L2.match(q) or _LABEL.match(q) or _ABHI.match(q) or
                            UNAVAILABLE.lower() in q.lower() or _SKIP.match(q) or _FILE.search(q))
            if out and not new_part and out[-1] and not _SKIP.match(out[-1]) and UNAVAILABLE.lower() not in out[-1].lower() \
                    and len(out) > 1:
                out[-1] = out[-1] + " " + q
            else:
                out.append(q)
    return out


def _parse_lines(lines):
    title, l1, l2, rest = "", "", "", []
    unavailable = False
    for raw in lines:
        x = _clean_line(raw)
        if not x:
            continue
        if _UNAV.search(x) or UNAVAILABLE.lower() in x.lower():
            unavailable = True
            x = _UNAV.sub("", x)
            x = re.sub(re.escape(UNAVAILABLE), "", x, flags=re.I).strip(" .:-\u2013\u2014`")
            if not x:
                continue
        if _FILE.search(x) or _SKIP.match(x):
            continue
        m = _LABEL.match(x)
        if m and not title:
            title = x[m.end():].strip()
            continue
        m = _L1.match(x)
        if m and not l1:
            l1 = x[m.end():].strip()
            continue
        m = _L2.match(x)
        if m and not l2:
            l2 = x[m.end():].strip()
            continue
        if _ABHI.match(x) and not l2 and len(x.split()) >= 3:     # 'Abhi phone se ... chal rahi hai.' (no colon)
            l2 = x
            continue
        rest.append(x)
    rest = [x for x in rest if not (_INTRO.match(x) and len(x.split()) <= 12)]
    if not title:
        for i, x in enumerate(rest):
            if len(x) <= 60 and len(x.split()) <= 8 and not x.endswith(":"):
                title = x.rstrip(".")
                rest = rest[:i] + rest[i + 1:]
                break
    rest = [x for x in rest if len(x.split()) >= 2]
    if not l1 and rest:
        l1 = rest.pop(0)
    if not l2 and rest:
        l2 = rest.pop(0)
    return {"title": title.strip()[:80], "lines": [l1[:240], l2[:240]], "ui_unavailable": unavailable}


def _norm_name(n):
    n = re.sub(r"\.[a-z0-9]{2,5}$", "", (n or "").lower())
    return re.sub(r"[^a-z0-9]+", "", n)


def label_of(name):
    """'cover' / 'ui' / '' from an attachment's file name ('Cover.png', 'current_ui.webp', 'Current UI.png')."""
    n = _norm_name(name)
    if "currentui" in n or ("current" in n and ("ui" in n or "screen" in n)) or n.startswith("ui") or "screenshot" in n:
        return "ui"
    if "cover" in n or "banner" in n:
        return "cover"
    return ""


_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"


def file_url_allowed(url):
    """Same rule as sw.js fileUrlAllowed (strict, same origin): https://hark.com/api/files/<a>/<b> with no query, or
    a Hark artifact link https://hark.com/api/files/<uuid>/artifact?key=<one storage key> (real Cover attachments)."""
    try:
        u = urllib.parse.urlsplit(str(url or ""))
    except ValueError:
        return False
    if u.scheme != "https" or u.netloc != "hark.com" or u.fragment:
        return False
    if ".." in u.path:
        return False
    if not u.query:
        return bool(re.fullmatch(r"/api/files/[A-Za-z0-9_./-]+", u.path))
    if not re.fullmatch(r"/api/files/" + _UUID + r"/artifact", u.path, re.I):
        return False
    q = urllib.parse.parse_qsl(u.query, keep_blank_values=True)
    if len(q) != 1 or q[0][0] != "key":
        return False
    k = q[0][1]
    return 0 < len(k) <= 512 and ".." not in k and "\\" not in k and not re.search(r"[\x00-\x1f]", k)


def pick_images(images):
    """{"cover": img|None, "ui": img|None} from content.js cover.images [{name, src, w, h}] (Hark file attachments).
    By file name first; an unnamed wide image (>= 2:1) is the cover, the other unnamed one the Current UI."""
    imgs = [i for i in images or [] if isinstance(i, dict) and file_url_allowed(i.get("src"))]
    out = {"cover": None, "ui": None}
    rest = []
    for i in imgs:
        lab = label_of(i.get("name"))
        if lab and not out[lab]:
            out[lab] = i
        else:
            rest.append(i)
    ratio = lambda i: (float(i.get("w") or 0) / float(i.get("h") or 1)) if i.get("h") else 0.0
    if not out["cover"] and rest:
        wide = sorted([i for i in rest if ratio(i) >= 2.0], key=ratio, reverse=True)
        c = wide[0] if wide else (rest[0] if not out["ui"] or len(rest) == 1 else None)
        if c:
            out["cover"] = c
            rest = [i for i in rest if i is not c]
    if not out["ui"] and rest:
        out["ui"] = rest[0]
    return out


def ext_for(mime, data=b""):
    m = (mime or "").lower()
    if data[:8] == b"\x89PNG\r\n\x1a\n" or "png" in m:
        return ".png"
    if data[:3] == b"\xff\xd8\xff" or "jpeg" in m or "jpg" in m:
        return ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP" or "webp" in m:
        return ".webp"
    if data[:4] == b"GIF8" or "gif" in m:
        return ".gif"
    return ".img"


def capture_text(ts):
    """'Captured 2:41 AM · 14 Dec' (local time)."""
    if not ts:
        return ""
    t = time.localtime(ts)
    h = t.tm_hour % 12 or 12
    mon = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")[t.tm_mon - 1]
    return f"Captured {h}:{t.tm_min:02d} {'AM' if t.tm_hour < 12 else 'PM'} \u00b7 {t.tm_mday} {mon}"


# ---------------------------------------------------------------- storage
def _safe(tag):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", tag or "_")[:60] or "_"


class CoverStore:
    """covers/index.json {"v": 1, "profiles": {tag: {chat_url: rec}}}; rec = {title, lines, cover, ui, ui_unavailable,
    at, ui_at, rid, chat_title}; cover / ui are file names in covers/<tag>/. Atomic replace."""

    def __init__(self, root=None):
        self.root = root or ROOT
        self.path = os.path.join(self.root, "index.json")
        self.data = {}
        self.load()

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            self.data = d.get("profiles", {}) if isinstance(d, dict) else {}
        except (OSError, ValueError):
            self.data = {}

    def _write(self):
        os.makedirs(self.root, exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"v": 1, "profiles": self.data}, f, indent=1, ensure_ascii=False)
        os.replace(tmp, self.path)

    def get(self, tag, url):
        rec = (self.data.get(tag) or {}).get(chat_url(url) or url or "")
        return dict(rec) if isinstance(rec, dict) else {}

    def file(self, tag, name):
        return os.path.join(self.root, _safe(tag), name) if name else ""

    def save(self, tag, url, rid, parsed, cover_bytes, cover_mime, ui_bytes=None, ui_mime="", chat_title=""):
        """Write the new files, then switch the index to them, then remove the old files of that chat."""
        url = chat_url(url) or url
        d = os.path.join(self.root, _safe(tag))
        os.makedirs(d, exist_ok=True)
        key = hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
        cname = f"{key}_{rid[:8]}_cover{ext_for(cover_mime, cover_bytes)}"
        with open(os.path.join(d, cname), "wb") as f:
            f.write(cover_bytes)
        uname = ""
        if ui_bytes:
            uname = f"{key}_{rid[:8]}_ui{ext_for(ui_mime, ui_bytes)}"
            with open(os.path.join(d, uname), "wb") as f:
                f.write(ui_bytes)
        now = time.time()
        old = self.get(tag, url)
        self.data.setdefault(tag, {})[url] = {
            "title": parsed.get("title") or "", "lines": list(parsed.get("lines") or ["", ""])[:2],
            "cover": cname, "ui": uname, "ui_unavailable": bool(parsed.get("ui_unavailable")) and not uname,
            "at": now, "ui_at": now if uname else 0, "rid": rid, "chat_title": chat_title or ""}
        self._write()
        for k in ("cover", "ui"):
            n = old.get(k)
            if n and n not in (cname, uname):
                try:
                    os.remove(os.path.join(d, n))
                except OSError:
                    pass
        return self.data[tag][url]

    def forget_profile(self, tag):
        if self.data.pop(tag, None) is not None:
            self._write()


# ---------------------------------------------------------------- requests
class CoverRequests(NoteRequests):
    """One Get Cover per profile at a time. Statuses: queued -> verifying (-> waiting) -> sending -> reading
    ('Generating cover...') -> fetching (images) -> saved | failed (reason + Retry; the old cover stays)."""
    PROMPT = PROMPT
    ALIAS = "get-cover"
    ACTIVE = ACTIVE
    REPLY_MAX = 900.0              # s: Hark makes an image and maybe a screenshot, that takes minutes
    REPLY_MAX_BUSY = 1200.0
    REPLY_STABLE = 5.0             # s the reply (text + attachments) must hold still with Hark idle
    STUCK_MAX = 1260.0
    FETCH_MAX = 200.0              # s for the bridge to hand back the images (tab 60 s + service worker 30 s, one retry)

    def __init__(self, ctl, store=None):
        super().__init__(ctl)
        self.store = store if store is not None else CoverStore()
        self.by_fid = {}           # file id -> (request id, label)

    # ---------- public ----------
    def status_text(self, tag):
        r = self.last_for(tag)
        if not r:
            return ""
        return {"queued": "Get Cover: queued", "verifying": "Get Cover: chat check\u2026",
                "waiting": f"Get Cover: waiting ({r['reason']})", "sending": "Get Cover: bhej raha hoon\u2026",
                "reading": ("Generating cover\u2026 (project badla: jawab pehli chat mein save hoga)" if r.get("away")
                            else "Generating cover\u2026"),
                "fetching": "Cover download ho raha hai\u2026", "saved": "", "failed": f"Cover fail: {r['reason']}",
                }.get(r["status"], "")

    def failed_for(self, tag):
        """The profile's last request when it failed (the tile shows its reason + Retry), else None."""
        r = self.last_for(tag)
        return r if r and r["status"] == "failed" else None

    def cover_for(self, tag, url):
        return self.store.get(tag, url)

    # ---------- reply ----------
    def _reply_ids(self, r, tab_id):
        """What already existed before our prompt: Hark's message ids and the user message of an older Get Cover."""
        ids = set(super()._reply_ids(r, tab_id))
        st = self.ctl.state.get(r["dir"]) or {}
        for h in (st.get("hark") or {}).values():
            c = h.get("cover") or {}
            if chat_url(h.get("url")) == r["url"] and c:
                if c.get("afterUser"):
                    ids.add("U:" + c["afterUser"])
                ids |= set(c.get("ids") or [])
        return ids

    def tick(self):
        super().tick()
        now = time.time()
        for r in list(self.reqs.values()):
            if r["status"] == "reading":
                p = self.ctl.by_tag.get(r["tag"])
                away = False
                if p is not None:
                    cur, _, _ = self.active_chat(p)
                    away = bool(cur) and cur != (r.get("url_final") or r["url"]) and cur != r["url"]
                if away != bool(r.get("away")):
                    r["away"] = away
                    log(f"get cover {r['id'][:8]} {r['tag']}: " + ("tab moved to another chat, the reply stays bound to "
                        f"{r['url']}" if away else "back on the request's chat"))
                    self.changed.emit(r["tag"])
            elif r["status"] == "fetching" and now - r.get("fetch_t", now) > self.FETCH_MAX:
                self._set(r, "failed", "image download nahi hui (bridge ne file nahi di)")

    def on_hark_state(self, p, h):
        for r in self.reqs.values():
            if r["tag"] == p.tag and r["status"] == "reading":
                self.check_reply(r, h)

    def _mine(self, r, h):
        c = h.get("cover") or {}
        if not c:
            return None
        pre = r.get("pre_ids") or set()
        if c.get("quoted"):
            ids = [i for i in c.get("ids") or [] if i]
            return c if ids and not (set(ids) & pre) else None
        u = c.get("afterUser") or ""
        if r.get("msg_id"):
            return c if u == r["msg_id"] else None
        return c if u and ("U:" + u) not in pre else None

    def check_reply(self, r, h=None):
        if h is None:
            st = self.ctl.state.get(r["dir"]) or {}
            for hh in list((st.get("hark") or {}).values()):
                self.check_reply(r, hh)
            return
        cur = chat_url(h.get("url"))
        want = r.get("url_final") or r["url"]
        if cur != want:
            # a fresh main Chat / project start page got its own URL in OUR tab after the send (as in Get Note)
            if not (h.get("tabId") == r["tab_id"] and cur and not r.get("url_final") and (
                    (r["url"] == "https://hark.com/chat" and cur.startswith("https://hark.com/chat/")) or
                    (project_of(r["url"]) and r["url"].count("/") == 4 and cur.startswith(r["url"] + "/")))):
                return
            if not self._mine(r, h):
                return
            r["url_final"] = cur
            log(f"get cover {r['id'][:8]} {r['tag']}: chat got its own URL {cur}")
        c = self._mine(r, h)
        if c is None:
            return
        if (h.get("working") or h.get("pending")) and not r.get("busy"):
            r["busy"] = True
            self.changed.emit(r["tag"])
        imgs = tuple(sorted((i.get("name") or "", i.get("src") or "") for i in c.get("images") or []))
        text = (c.get("text") or "").strip()
        if h.get("working") or (not text and not imgs):
            r["cand"] = None
            return
        cand = (c.get("lastId") or "", text, imgs)
        if cand != r["cand"]:
            r["cand"], r["cand_t"] = cand, time.time()
            r["cover_rep"] = c
            r["reply_tab"] = h.get("tabId")

    # ---------- after the reply: parse, download, save ----------
    def _save(self, r):
        c = r.get("cover_rep") or {}
        parsed = parse_cover_text(c.get("text") or "")
        pick = pick_images(c.get("images"))
        r["parsed"], r["pick"] = parsed, pick
        log(f"get cover {r['id'][:8]} {r['tag']}: reply {c.get('lastId')!r} title={parsed['title']!r} "
            f"lines={parsed['lines']!r} images={[i.get('name') for i in c.get('images') or []]} "
            f"cover={(pick['cover'] or {}).get('name')!r} ui={(pick['ui'] or {}).get('name')!r} "
            f"unavailable={parsed['ui_unavailable']}")
        if not pick["cover"]:
            names = [i.get("name") or "?" for i in c.get("images") or []]
            return self._set(r, "failed", "Hark ke jawab mein Cover image nahi mili" + (f" ({', '.join(names)[:80]})" if names else ""))
        if not parsed["title"]:
            parsed["title"] = (self.ctl.chat_title(self.ctl.by_tag.get(r["tag"]), r["url"]) if self.ctl.by_tag.get(r["tag"]) else "") or ""
        r["files"] = {}
        r["want"] = [k for k in ("cover", "ui") if pick[k]]
        r["fetch_t"] = time.time()
        p = self.ctl.by_tag.get(r["tag"])
        if not p:
            return self._set(r, "failed", "profile nahi mila")
        key = self.ctl.bridge_key(p)
        for k in r["want"]:
            if not file_url_allowed(pick[k]["src"]):
                return self._set(r, "failed", f"{'Cover' if k == 'cover' else 'Current UI'} image ka link allowed nahi")
            fid = uuid.uuid4().hex
            self.by_fid[fid] = (r["id"], k)
            self.ctl.bridge.queue_command(key, {"type": "fetch_file", "id": fid, "url": pick[k]["src"]})
        self._set(r, "fetching", "")

    def on_file(self, p, res):
        fid = (res or {}).get("id") or ""
        rid, k = self.by_fid.pop(fid, (None, None))
        r = self.reqs.get(rid) if rid else None
        if not r or r["tag"] != p.tag or r["status"] != "fetching":
            log(f"get cover: file result {fid[:8]} from {p.tag} ignored (unknown / not fetching)")
            return
        data = b""
        if res.get("ok") and res.get("b64"):
            try:
                data = base64.b64decode(res["b64"])
            except Exception:
                data = b""
        if not data or len(data) > MAX_FILE:
            why = res.get("err") or ("file bahut bari" if data else "khaali file")
            tries = r.setdefault("fetch_tries", {})
            if not data and tries.get(k, 0) < 1 and (r.get("pick") or {}).get(k):
                # one more download of the same reply's image (a stalled S3 redirect); nothing is sent to Hark
                tries[k] = tries.get(k, 0) + 1
                fid2 = uuid.uuid4().hex
                self.by_fid[fid2] = (r["id"], k)
                r["fetch_t"] = time.time()
                log(f"get cover {r['id'][:8]} {r['tag']}: {k} image download failed ({why}), trying once more")
                self.ctl.bridge.queue_command(self.ctl.bridge_key(p), {"type": "fetch_file", "id": fid2, "url": r["pick"][k]["src"]})
                return
            if k == "ui":          # the cover alone is still a result: Current UI shows 'unavailable'
                log(f"get cover {r['id'][:8]} {r['tag']}: Current UI download failed ({why}), saving without it")
                r["want"] = [x for x in r["want"] if x != "ui"]
                r["parsed"]["ui_unavailable"] = True
            else:
                return self._set(r, "failed", f"Cover image download fail: {why}"[:160])
        else:
            r["files"][k] = (data, res.get("mime") or "")
            log(f"get cover {r['id'][:8]} {r['tag']}: {k} image {len(data)} bytes ({res.get('mime')}, via {res.get('via')})")
        if all(x in r["files"] for x in r["want"]):
            self._store(r)

    def _store(self, r):
        p = self.ctl.by_tag.get(r["tag"])
        url = r.get("url_final") or r["url"]
        cb, cm = r["files"]["cover"]
        ub, um = r["files"].get("ui", (None, ""))
        title = r.get("title") or ""
        if p:
            st = self.ctl.state.get(p.directory) or {}
            title = self.ctl.chat_title(p, url, (st.get("hark") or {}).get(r.get("reply_tab")) or {}) or title
        try:
            self.store.save(r["tag"], url, r["id"], r["parsed"], cb, cm, ub, um, chat_title=title)
        except OSError as e:
            return self._set(r, "failed", f"save fail: {e}"[:160])
        log(f"get cover {r['id'][:8]} {r['tag']}: saved for {url} (clicked on {r['url']}): {r['parsed']['title']!r}")
        r["files"] = {}
        self._set(r, "saved", "")
