"""Phone Link (v1.0.26) unit tests: PIN, 5-try lockout, session tokens, every API route refused without auth, the
usage pill colours (Closed tab rule), cloudflared URL parsing, audio sniffing, PIN storage, the tunnel process,
v1.0.27: every phone / QR dialog text in English (no Roman Urdu left).
No Qt, no network. usage: python tests/test_phone_link.py [code_root]"""
import http.client
import json
import os
import sys
import tempfile
import time

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="hbm_phone_ut_")
os.environ["APPDATA"] = os.path.join(TMP, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(TMP, "Local")
sys.path.insert(0, ROOT)
from hark_manager import phone_link as pl          # noqa: E402
from hark_manager.usage import usage_colors        # noqa: E402

R = []


def check(name, ok, info=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"), flush=True)


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


# ---------- PIN ----------
pins = {pl.new_pin() for _ in range(300)}
check("new_pin: always 6 digits, random", all(len(p) == 6 and p.isdigit() for p in pins) and len(pins) > 250, list(pins)[:5])
check("valid_pin", pl.valid_pin("012345") and not pl.valid_pin("12345") and not pl.valid_pin("1234567") and not pl.valid_pin("12a456")
      and not pl.valid_pin(123456) and not pl.valid_pin(""))

# ---------- lockout ----------
c = Clock()
g = pl.LoginGuard(clock=c)
res = [g.attempt("000000", "123456") for _ in range(4)]
check("4 wrong PINs: 'bad' with 4,3,2,1 tries left", res == [("bad", 4), ("bad", 3), ("bad", 2), ("bad", 1)], res)
check("5th wrong PIN: locked for 300 s", g.attempt("000001", "123456") == ("locked", 300))
check("while locked even the RIGHT PIN is refused", g.attempt("123456", "123456")[0] == "locked")
c.t += 299
check("still locked at 299 s (1 s left)", g.attempt("123456", "123456") == ("locked", 1))
c.t += 1.5
check("after 5 minutes: the right PIN works", g.attempt("123456", "123456") == ("ok", 0) and g.locked_for() == 0)
g.attempt("1", "123456"); g.attempt("2", "123456")
g.attempt("123456", "123456")
check("a right PIN resets the wrong count", g.attempt("9", "123456") == ("bad", 4))
check("malformed PIN counts as wrong, never crashes", pl.LoginGuard(clock=Clock()).attempt(None, "123456")[0] == "bad")

# ---------- tokens ----------
c = Clock()
tk = pl.Tokens(b"k" * 32, clock=c)
t1 = tk.issue()
check("token issued is valid", tk.valid(t1), t1)
check("two tokens differ", tk.issue() != t1)
bad = t1[:-2] + ("AA" if t1[-2:] != "AA" else "BB")
check("tampered signature refused", not tk.valid(bad))
parts = t1.split(".")
check("changed issue time refused", not tk.valid(parts[0] + "." + str(int(parts[1]) + 5) + "." + parts[2]))
check("garbage refused", not any(tk.valid(x) for x in ("", "a.b", "a.b.c.d", None, "x" * 300)))
c.t += pl.TOKEN_TTL + 1
check("expired after 30 days", not tk.valid(t1))
c.t -= pl.TOKEN_TTL + 1
tk.rotate(b"z" * 32)
check("rotated secret ('Logout all phones') refuses old tokens", not tk.valid(t1))
check("cookie_token reads hbm_phone among others", pl.cookie_token("a=1; hbm_phone=abc.1.sig; b=2") == "abc.1.sig" and pl.cookie_token("x=1") == "")

# ---------- cloudflared URL parsing ----------
lines = [
    "2026-12-13T07:10:01Z INF Thank you for trying Cloudflare Tunnel. Doing so, without a Cloudflare account, is a quick way",
    "2026-12-13T07:10:01Z INF Requesting new quick Tunnel on trycloudflare.com...",
    "2026-12-13T07:10:05Z INF +--------------------------------------------------------------------------------------------+",
    "2026-12-13T07:10:05Z INF |  Your quick Tunnel has been created! Visit it at (it may take some time to be reachable):  |",
    "2026-12-13T07:10:05Z INF |  https://knowing-staying-mile-smart.trycloudflare.com                                      |",
]
got = [pl.parse_tunnel_url(x) for x in lines]
check("cloudflared banner: URL parsed from the box line only", got == ["", "", "", "", "https://knowing-staying-mile-smart.trycloudflare.com"], got)
check("api.trycloudflare.com (error lines) is never the URL",
      pl.parse_tunnel_url('ERR failed to request quick Tunnel: Post "https://api.trycloudflare.com/tunnel": dial tcp') == "")
check("other hosts ignored", pl.parse_tunnel_url("https://evil.example.com/x.trycloudflare.com") == "" and pl.parse_tunnel_url(None) == "")
check("URL with digits", pl.parse_tunnel_url("|  https://abc-12-def-34.trycloudflare.com  |") == "https://abc-12-def-34.trycloudflare.com")

# ---------- usage pill (Closed tab rule) ----------
cases = {(None, None): "none", (15, 80): "low", (80, 15): "low", (16, 16): "ok", (0, 100): "low", (100, 100): "ok", (71, None): "none"}
okc = True
for (d, m), lvl in cases.items():
    p = pl.usage_pill(d, m)
    bg, fg = usage_colors(d, m)
    if p["bg"] != bg or p["fg"] != fg or p["level"] != lvl:
        okc = False
        print("   pill", d, m, p, bg, fg)
check("usage pill colours = usage_colors (grey none / amber <=15 % / green)", okc)
check("pill text 'D 71% · M 68%' / '—'", pl.usage_pill(71, 68)["text"] == "D 71% \u00b7 M 68%" and pl.usage_pill(None, None)["text"] == "\u2014")
check("pill colours: amber #FFF1E0 at 15 %, green #F4FCE8 at 16 %, grey #F0F2F4 without a reading",
      pl.usage_pill(15, 90)["bg"] == "#FFF1E0" and pl.usage_pill(16, 90)["bg"] == "#F4FCE8" and pl.usage_pill(None, None)["bg"] == "#F0F2F4")

# ---------- audio sniffing ----------
check("audio_kind webm / mp4 / ogg / wav / unknown",
      pl.audio_kind(b"\x1a\x45\xdf\xa3....") == "webm" and pl.audio_kind(b"\x00\x00\x00\x1cftypM4A ") == "mp4"
      and pl.audio_kind(b"OggS\x00\x02") == "ogg" and pl.audio_kind(b"RIFF\x10\x00\x00\x00WAVEfmt ") == "wav"
      and pl.audio_kind(b"<html>") == "" and pl.audio_kind(b"") == "")

# ---------- PIN storage ----------
sp = os.path.join(TMP, "store", "phone_link.json")
st = pl.PhoneStore(sp)
check("store: fresh PIN + 32-byte secret", pl.valid_pin(st.pin) and len(st.secret) == 32)
st2 = pl.PhoneStore(sp)
check("store: survives a reload (same PIN + secret)", st2.pin == st.pin and st2.secret == st.secret)
st2.set_pin("482193")
raw = open(sp, encoding="utf-8").read()
check("store: PIN is not in the file as plain text", "482193" not in raw and json.loads(raw).get("v") == 1, raw[:120])
check("store: DPAPI on Windows", (not sys.platform.startswith("win")) or '"dpapi:' in raw, raw[:60])
try:
    st2.set_pin("12345")
    check("store: a 5-digit PIN is refused", False)
except ValueError:
    check("store: a 5-digit PIN is refused", pl.PhoneStore(sp).pin == "482193")
old = st2.secret
check("store: rotate_secret gives a new secret, saved", st2.rotate_secret() != old and pl.PhoneStore(sp).secret == st2.secret)

# ---------- server: every route needs auth ----------
LOG = []


class FakeBackend:
    calls = []

    def tiles(self):
        self.calls.append("tiles"); return {"ok": True, "tiles": [{"id": "umb001", "name": "A", "usage": pl.usage_pill(50, 9)}], "mv_open": True}

    def frame(self, t):
        self.calls.append("frame"); return {"jpeg": b"\xff\xd8\xff\xe0JFIF-test", "at": 1} if t == "umb001" else {"why": "Tile hidden"}

    def focus(self, t):
        self.calls.append("focus"); return {"ok": True}

    def usage(self, t):
        self.calls.append("usage"); return {"ok": True}

    def voice_begin(self, t):
        self.calls.append("begin"); return {"ok": True, "vid": "abcdef0123456789"}

    def voice_upload(self, v, data, kind):
        self.calls.append(("upload", kind, len(data))); return {"ok": True, "state": "queued"}

    def voice_status(self, v):
        self.calls.append("status"); return {"ok": True, "state": "sent"}


fb = FakeBackend()
web = os.path.join(ROOT, "hark_manager", "phone_web")
srv = pl.PhoneServer(fb, pl.PhoneStore(os.path.join(TMP, "srv.json")), web, log=LOG.append)
srv.store.set_pin("246810")
srv.tokens.rotate(srv.store.secret)
port = srv.start(0)


def req(method, path, body=None, headers=None, raw=False):
    h = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    hd = dict(headers or {})
    if body is not None and not isinstance(body, bytes):
        body = json.dumps(body).encode()
        hd.setdefault("Content-Type", "application/json")
    h.request(method, path, body=body, headers=hd)
    r = h.getresponse()
    data = r.read()
    out = (r.status, dict(r.getheaders()), data if raw else (json.loads(data) if data[:1] in (b"{", b"[") else data))
    h.close()
    return out


P = {"X-HBM-Phone": "1"}
check("server bound to 127.0.0.1 on a free port", srv.httpd.server_address[0] == "127.0.0.1" and port > 0, srv.httpd.server_address)
s, hd, body = req("GET", "/")
check("phone page (public, no data) served with CSP + no-store", s == 200 and b"Hark Manager" in body and "frame-ancestors 'none'" in hd.get("Content-Security-Policy", "")
      and hd.get("Cache-Control") == "no-store", (s, hd))
for path in ("/manifest.webmanifest", "/sw.js", "/icon-192.png", "/icon-512.png"):
    s, hd, body = req("GET", path, raw=True)
    check(f"PWA asset {path} served", s == 200 and len(body) > 100, (s, len(body)))
from hark_manager.version import APP_VERSION as _AV       # noqa: E402
_, _, pg = req("GET", "/?v=old", raw=True)
_, _, swb = req("GET", "/sw.js", raw=True)
check("v1.0.33 cache-bust: page + service worker carry the app version (no placeholder), page reloads on a new version",
      f'const PAGE_VER = "{_AV}";'.encode() in pg and b"__HBM_PAGE_VERSION__" not in pg and _AV.encode() in swb
      and b"__HBM_PAGE_VERSION__" not in swb and b"checkPageVersion(j.version)" in pg and b'updateViaCache: "none"' in pg, _AV)
routes = [("GET", "/api/tiles", None), ("GET", "/api/frame?tile=umb001", None), ("GET", "/api/voice/status?vid=abcdef0123456789", None),
          ("POST", "/api/focus", {"tile": "umb001"}), ("POST", "/api/usage", {"tile": "umb001"}), ("POST", "/api/voice/begin", {"tile": "umb001"}),
          ("POST", "/api/profile/start", {"tile": "umb001"}),
          ("POST", "/api/voice/upload?vid=abcdef0123456789", b"\x1a\x45\xdf\xa3" + b"0" * 64), ("POST", "/api/logout", {})]
fb.calls.clear()
den = []
for m, path, b in routes:
    s, _, j = req(m, path, b, P)
    den.append((path, s))
check("every API route refused without the session cookie (401), backend never called",
      all(s == 401 for _, s in den) and not fb.calls, (den, fb.calls))
s, _, _ = req("GET", "/api/tiles", headers={"Cookie": f"{pl.COOKIE}=forged.123.abc"})
check("forged cookie refused", s == 401)
s, _, _ = req("POST", "/api/login", {"pin": "246810"})
check("POST without the X-HBM-Phone header refused (403), even login", s == 403)
s, _, j = req("POST", "/api/login", {"pin": "111111"}, P)
check("wrong PIN: 401 'Wrong PIN. 4 tries left'", s == 401 and j.get("left") == 4 and j.get("msg") == "Wrong PIN. 4 tries left", (s, j))
for _ in range(3):
    req("POST", "/api/login", {"pin": "111111"}, P)
s, _, j = req("POST", "/api/login", {"pin": "111111"}, P)
check("5th wrong PIN: 429 locked 300 s, 'Too many tries. Try again in 5 min'", s == 429 and j.get("error") == "locked" and j.get("seconds") == 300
      and j.get("msg") == "Too many tries. Try again in 5 min", (s, j))
s, hd, j = req("POST", "/api/login", {"pin": "246810"}, P)
check("right PIN during the lockout: still 429, no cookie", s == 429 and "Set-Cookie" not in hd, (s, hd))
check("the PIN never appears in the log", not any("246810" in x or "111111" in x for x in LOG), LOG)
srv.guard.until = time.time() - 1          # lockout over
s, hd, j = req("POST", "/api/login", {"pin": "246810"}, P)
ck = hd.get("Set-Cookie", "")
check("right PIN: 200 + session cookie HttpOnly; Secure; SameSite=Strict; 30 days",
      s == 200 and j.get("ok") and ck.startswith(pl.COOKIE + "=") and "HttpOnly" in ck and "Secure" in ck and "SameSite=Strict" in ck
      and f"Max-Age={pl.TOKEN_TTL}" in ck, (s, ck))
C = dict(P, Cookie=ck.split(";")[0])
s, _, j = req("GET", "/api/tiles", headers=C)
check("with the cookie: /api/tiles works", s == 200 and j["tiles"][0]["id"] == "umb001", (s, j))
s, hd, body = req("GET", "/api/frame?tile=umb001", headers=C, raw=True)
check("frame: image/jpeg", s == 200 and hd.get("Content-Type") == "image/jpeg" and body.startswith(b"\xff\xd8"), (s, hd))
s, _, j = req("GET", "/api/frame?tile=other", headers=C)
check("hidden tile: JSON {hidden, why}", s == 200 and j.get("hidden") and j.get("why") == "Tile hidden", j)
s, _, j = req("GET", "/api/frame?tile=../../etc", headers=C)
check("bad tile id refused (400)", s == 400)
s, _, j = req("POST", "/api/voice/upload?vid=abcdef0123456789", b"<html>not audio</html>", C)
check("upload: non-audio refused (415)", s == 415 and not j.get("ok"), (s, j))
s, _, j = req("POST", "/api/voice/upload?vid=abcdef0123456789", b"\x1a\x45\xdf\xa3" + b"0" * 64, C)
check("upload: webm accepted -> backend", s == 200 and ("upload", "webm", 68) in fb.calls, (s, j, fb.calls))
h = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
h.putrequest("POST", "/api/voice/upload?vid=abcdef0123456789"); h.putheader("X-HBM-Phone", "1"); h.putheader("Cookie", C["Cookie"])
h.putheader("Content-Length", str(pl.MAX_AUDIO + 1)); h.endheaders()
r = h.getresponse(); check("upload over 20 MB refused (413) before reading it", r.status == 413, r.status); h.close()
for m, path, b in routes[3:6]:
    s, _, j = req(m, path, b, C)
    check(f"{path} with the cookie -> 200", s == 200 and j.get("ok"), (s, j))
# kept-alive connection (cloudflared reuses them): a refused POST whose body was never read must not poison the
# next request on the same connection
h = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
seq = []
for m, path, b, hh in (("POST", "/api/focus", b'{"tile":"umb001"}', dict(P, **{"Content-Type": "application/json"})),
                       ("POST", "/api/usage", b'{"tile":"umb001"}', dict(P, **{"Content-Type": "application/json"})),
                       ("POST", "/api/login", b'{"pin":"999999"}', {"Content-Type": "application/json"}),
                       ("POST", "/api/voice/upload?vid=abcdef0123456789", b"\x1a\x45\xdf\xa3" + b"0" * 64, P),
                       ("GET", "/api/tiles", None, {})):
    try:
        h.request(m, path, body=b, headers=hh)
        r = h.getresponse(); r.read(); seq.append(r.status)
    except (http.client.HTTPException, OSError):
        h.close(); h = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        h.request(m, path, body=b, headers=hh)
        r = h.getresponse(); r.read(); seq.append(r.status)
h.close()
h = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
seq2 = []
for m, path, b, hh in (("POST", "/api/focus", b'{"tile":"umb001"}', dict(C, **{"Content-Type": "application/json"})),
                       ("POST", "/api/logout", b"{}", dict(C, **{"Content-Type": "application/json"})), ("GET", "/api/tiles", None, C)):
    try:
        h.request(m, path, body=b, headers=hh); r = h.getresponse(); r.read(); seq2.append(r.status)
    except (http.client.HTTPException, OSError):
        h.close(); h = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        h.request(m, path, body=b, headers=hh); r = h.getresponse(); r.read(); seq2.append(r.status)
h.close()
check("kept-alive: Focus (body read), Logout (body '{}' not read), then the next request on the same connection -> 200, 200, 200", seq2 == [200, 200, 200], seq2)
check("one kept-alive connection: refused POSTs with unread bodies never poison the next request (401,401,403,401,401; no 400/501)",
      seq == [401, 401, 403, 401, 401], seq)
srv.logout_all()
s, _, _ = req("GET", "/api/tiles", headers=C)
check("'Logout all phones' (new secret): the old cookie is refused", s == 401)
check("new secret saved to the store", pl.PhoneStore(os.path.join(TMP, "srv.json")).secret == srv.store.secret)
srv.stop()
try:
    req("GET", "/")
    check("server stopped: port closed", False)
except OSError:
    check("server stopped: port closed", True)

# ---------- tunnel process (a fake cloudflared that prints the banner, then waits) ----------
fake = os.path.join(TMP, "fake_cf.py")
open(fake, "w").write("import sys,time\nprint('INF Requesting new quick Tunnel on trycloudflare.com...',flush=True)\n"
                      "time.sleep(0.5)\nprint('INF |  https://unit-test-tunnel-words.trycloudflare.com   |',flush=True)\ntime.sleep(120)\n")


class FakeTunnel(pl.Tunnel):
    def command(self):
        return [sys.executable, fake]


got = []
ft = FakeTunnel(sys.executable, 1234, on_url=got.append, log=LOG.append)
pid = ft.start()
t0 = time.time()
while not got and time.time() - t0 < 15:
    time.sleep(0.1)
check("tunnel: on_url gets the parsed trycloudflare URL", got == ["https://unit-test-tunnel-words.trycloudflare.com"], got)
ft.stop()
alive = True
try:
    import psutil
    alive = psutil.pid_exists(pid) and psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
except Exception:
    alive = ft.proc is not None
check("tunnel: stop() ends the process (no orphan)", not alive and not ft.alive(), pid)
check("tunnel command: quick tunnel to 127.0.0.1:<port>, no autoupdate",
      pl.Tunnel("C:\\x\\cloudflared.exe", 5555).command() == ["C:\\x\\cloudflared.exe", "tunnel", "--no-autoupdate", "--url", "http://127.0.0.1:5555"])
check("find_cloudflared: '' when missing", pl.find_cloudflared(os.path.join(TMP, "no"), os.path.join(TMP, "no2")) == "")

# ---------- v1.0.27: English text only (phone page, offline page, manifest, QR dialog / Settings, phone messages) ----------
import re                                                    # noqa: E402
OLD_WORDS = r"\b(nahi|karein|kholein|chunein|dalein|dabayein|bolein|bheja|koshish|baqi|ghalat|rabta|masla|tayyar|suno|roko|" \
            r"chhorein|mehfooz|jawab|maujood|masroof|chhupi|tasveer|dobara|pehle|abhi|mein|hai|hua|hui|gaya|gayi|naya|kaise|" \
            r"bohat|wapas|badal|ijazat|istemal|sirf|dhyan|yeh|wala|lag)\b"
SRC = ["hark_manager/phone_web/index.html", "hark_manager/phone_web/sw.js", "hark_manager/phone_web/manifest.webmanifest",
       "hark_manager/ui/phone_ui.py", "hark_manager/phone_link.py", "hark_manager/phone_backend.py"]
left = []
for rel in SRC:
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            for m in re.finditer(OLD_WORDS, line, re.I):
                left.append(f"{rel}:{i}: {m.group(0)}")
check("no Roman Urdu words left in the Phone Link sources", not left, left[:20])
with open(os.path.join(ROOT, "hark_manager/phone_web/index.html"), encoding="utf-8") as f:
    page = f.read()
need = ['lang="en"', "Hold to talk", "▶ Play", "✈ Send", "Focus on PC", "🔄 Check usage", "Sent ✓", "Uploading…",
        "Already sent", "Tile hidden", "Can't reach your PC", "Enter the PIN from Settings"]
check("phone page: the English labels", all(n in page for n in need), [n for n in need if n not in page])
check("phone page: the two-column buttons never wrap (white-space:nowrap)", re.search(r"\.btn\{[^}]*white-space:nowrap", page), "")
with open(os.path.join(ROOT, "hark_manager/phone_web/sw.js"), encoding="utf-8") as f:
    check("offline page: 'Can't reach your PC'", "<h2>Can't reach your PC</h2>" in f.read())
check("QR steps in English", pl.STEPS == ["Scan with phone camera (or open the link)", "Enter the PIN", "Chrome menu (⋮) → Add to Home screen"], pl.STEPS)
with open(os.path.join(ROOT, "hark_manager/ui/phone_ui.py"), encoding="utf-8") as f:
    ui = f.read()
need = ['"Copy link"', '"Close"', '"New PIN"', '"How:"', "The link changes when the Manager restarts. Scan the new QR here."]
check("QR dialog / Settings: English buttons and note", all(n in ui for n in need), [n for n in need if n not in ui])

print(f"SUMMARY {sum(R)}/{len(R)} PASS", flush=True)
sys.exit(0 if all(R) else 1)
