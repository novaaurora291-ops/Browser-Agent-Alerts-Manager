"""Phone Link (v1.0.26): the user's own phone controls THIS Manager (Settings > Phone Link, default OFF).

Pure parts (no Qt), unit tested on their own:
  - PIN (6 digits, generated, changeable), LoginGuard (5 wrong PINs -> 5 minute lockout for every phone),
    Tokens (HMAC-signed session token in an HttpOnly cookie; "Logout all phones" rotates the secret)
  - PhoneStore: PIN + signing secret in %APPDATA%\\HarkBrowserManager\\phone_link.json, DPAPI-protected on Windows
  - PhoneServer: HTTP server bound to 127.0.0.1 on a free port; static phone page (public) + /api/* (every route but
    /api/login needs a valid session cookie; POSTs also need the X-HBM-Phone header, so another site cannot post)
  - Tunnel: a Cloudflare quick tunnel (cloudflared.exe) to that port, https for the phone mic; its trycloudflare URL
    is parsed from cloudflared's log. The process is in a Windows job object (killed with the Manager, never orphaned)
  - download_cloudflared: the official Windows amd64 release from github.com/cloudflare/cloudflared, once, into TOOL_DIR

Nothing here moves work between Hark accounts: the phone only sees and acts on the Manager's own open Multi-View tiles.
The PIN is never logged."""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from .phone_screens import validate_input

PIN_LEN = 6
MAX_TRIES = 5                 # wrong PINs in a row before the lockout
LOCK_S = 300                  # lockout: 5 minutes
TOKEN_TTL = 30 * 86400        # a phone stays signed in up to 30 days (the URL changes on every restart anyway)
COOKIE = "hbm_phone"
MAX_AUDIO = 20 * 1024 * 1024  # one voice note upload
MAX_JSON = 64 * 1024
MAX_TEXT_JSON = 1024 * 1024    # v1.0.34: a long prompt typed / pasted on the phone (no length cut below this)
MAX_TEXT = 200000              # characters of one phone message
MSG_MAX_FILE = 25 * 1024 * 1024    # v1.0.34 phone attachments: one file
MSG_MAX_TOTAL = 40 * 1024 * 1024   # all files + voice of one message (they travel to the profile's page in one hand-over)
MSG_MAX_FILES = 10
TILE_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
VID_RE = re.compile(r"^[a-f0-9]{8,32}$")
URL_RE = re.compile(r"https://([a-z0-9]+(?:-[a-z0-9]+)+)\.trycloudflare\.com\b")
CF_DOWNLOAD = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
CF_API = "https://api.github.com/repos/cloudflare/cloudflared/releases/latest"
CF_NAME = "cloudflared.exe"
# v1.0.32-phone: Settings > Phone Link > Allow phone control. While it is OFF every route that acts on the PC answers
# 403 control_off and the backend is never called; watching (tiles, frames, streams, Screens, WebRTC video, usage) stays.
CONTROL_OFF_MSG = "Control is turned off on the PC"
CONTROL_ROUTES = ("/api/input", "/api/focus", "/api/tile/send", "/api/voice/begin", "/api/voice/upload",
                  "/api/msg/begin", "/api/msg/file", "/api/msg/send", "/api/profile/start")
STEPS = [
    "Scan with phone camera (or open the link)",
    "Enter the PIN",
    "Chrome menu (⋮) → Add to Home screen",
]


def _noop(*_a, **_k):
    pass


# ---------------- PIN / lockout / tokens ----------------
def new_pin():
    return f"{secrets.randbelow(10 ** PIN_LEN):0{PIN_LEN}d}"


def valid_pin(p):
    return isinstance(p, str) and len(p) == PIN_LEN and p.isdigit()


class LoginGuard:
    """Wrong PINs in a row, for every phone together (all requests reach the Manager through one tunnel, so a per-IP
    count could be dodged). The 5th wrong PIN locks logins for LOCK_S; while locked even the right PIN is refused.
    A right PIN resets the count."""

    def __init__(self, max_tries=MAX_TRIES, lock_s=LOCK_S, clock=time.time):
        self.max_tries, self.lock_s, self.clock = max_tries, lock_s, clock
        self.wrong = 0
        self.until = 0.0
        self.lock = threading.Lock()

    def locked_for(self):
        with self.lock:
            return self._locked_for()

    def _locked_for(self):
        left = self.until - self.clock()
        if left > 0:
            return int(left + 0.999)
        if self.until:
            self.until, self.wrong = 0.0, 0      # the lockout ran out: a fresh count
        return 0

    def attempt(self, pin, want):
        """-> ("ok", 0) | ("bad", tries left) | ("locked", seconds left)."""
        with self.lock:
            lf = self._locked_for()
            if lf:
                return "locked", lf
            good = valid_pin(pin) and valid_pin(want) and hmac.compare_digest(pin, want)
            if good:
                self.wrong = 0
                return "ok", 0
            self.wrong += 1
            if self.wrong >= self.max_tries:
                self.until = self.clock() + self.lock_s
                return "locked", self.lock_s
            return "bad", self.max_tries - self.wrong

    def reset(self):
        with self.lock:
            self.wrong, self.until = 0, 0.0


def _b64u(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


class Tokens:
    """Session token = random id . issued-at . HMAC-SHA256(secret). No server-side list: rotating the secret
    ('Logout all phones', a new PIN) makes every token issued before invalid."""

    def __init__(self, secret, ttl=TOKEN_TTL, clock=time.time):
        self.secret = bytes(secret)
        self.ttl, self.clock = ttl, clock

    def _sig(self, msg):
        return _b64u(hmac.new(self.secret, msg.encode(), hashlib.sha256).digest())

    def issue(self):
        msg = f"{secrets.token_urlsafe(18)}.{int(self.clock())}"
        return f"{msg}.{self._sig(msg)}"

    def valid(self, tok):
        if not tok or not isinstance(tok, str) or len(tok) > 200:
            return False
        parts = tok.split(".")
        if len(parts) != 3:
            return False
        msg = parts[0] + "." + parts[1]
        if not hmac.compare_digest(self._sig(msg), parts[2]):
            return False
        try:
            ts = int(parts[1])
        except ValueError:
            return False
        age = self.clock() - ts
        return -60 <= age <= self.ttl

    def rotate(self, secret):
        self.secret = bytes(secret)


def cookie_token(header):
    """The session token from a Cookie header ('' when there is none)."""
    for part in (header or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == COOKIE:
            return v.strip()
    return ""


# ---------------- tunnel URL / usage pill ----------------
def parse_tunnel_url(line):
    """The quick tunnel's public URL from one cloudflared log line, '' when the line has none (api.trycloudflare.com,
    the service cloudflared asks for a tunnel, is never the answer)."""
    for m in URL_RE.finditer(line or ""):
        if m.group(1) != "api":
            return m.group(0)
    return ""


def usage_pill(d, m):
    """The phone's usage-left pill: the Closed tab's rule and colours (usage.usage_colors): grey = no reading,
    amber = Daily or Monthly left <= 15 %, green otherwise."""
    from .usage import usage_colors, LOW_LEFT
    bg, fg = usage_colors(d, m)
    if d is None or m is None:
        return {"text": "\u2014", "bg": bg, "fg": fg, "level": "none"}
    return {"text": f"D {d}% \u00b7 M {m}%", "bg": bg, "fg": fg, "level": "low" if min(d, m) <= LOW_LEFT else "ok"}


def _qr_vendored(text):
    """Project Nayuki's qrcodegen, vendored in hark_manager/vendor (MIT): pure Python, always present, also in the EXE."""
    from .vendor import qrcodegen
    q = qrcodegen.QrCode.encode_text(text, qrcodegen.QrCode.Ecc.MEDIUM)
    n = q.get_size()
    return [[q.get_module(x, y) for x in range(n)] for y in range(n)]


def _qr_lib(text):
    """The optional `qrcode` package (requirements.txt): used only when the vendored encoder fails."""
    import qrcode
    import qrcode.constants
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=0)
    qr.add_data(text)
    qr.make(fit=True)
    return qr.get_matrix()


QR_RENDERERS = [("vendored qrcodegen", _qr_vendored), ("qrcode package", _qr_lib)]


def qr_matrix(text, log=None):
    """The QR code's modules (rows of bools, error correction M, border 0) for text. v1.0.28: the vendored pure-Python
    encoder first (needs no install: before this the QR needed the `qrcode` package, and a PC / EXE without it showed
    "Can't make the QR"), then the qrcode package. Each failure is logged with its exact exception; raises only when
    every renderer failed."""
    if log is None:
        from .config import log
    errs = []
    for name, fn in QR_RENDERERS:
        try:
            m = fn(text)
            if not m or len(m) != len(m[0]):
                raise ValueError(f"bad matrix {len(m) if m else 0}x{len(m[0]) if m else 0}")
            return [[bool(v) for v in row] for row in m]
        except Exception as e:
            errs.append(f"{name}: {e!r}")
            log(f"phone link: QR renderer '{name}' failed: {e!r}")
    raise RuntimeError("no QR renderer worked: " + "; ".join(errs))


def audio_kind(data, mime=""):
    """'webm' | 'mp4' | 'ogg' | 'wav' | '' from the first bytes (the phone's MediaRecorder: webm/opus on Android,
    mp4/aac on iOS)."""
    b = bytes(data[:16]) if data else b""
    if b[:4] == b"\x1a\x45\xdf\xa3":
        return "webm"
    if b[4:8] == b"ftyp":
        return "mp4"
    if b[:4] == b"OggS":
        return "ogg"
    if b[:4] == b"RIFF" and b[8:12] == b"WAVE":
        return "wav"
    return ""


AUDIO_MIME = {"webm": "audio/webm", "mp4": "audio/mp4", "ogg": "audio/ogg", "wav": "audio/wav"}


# ---------------- PIN + secret at rest ----------------
def _protect(b):
    try:
        import win32crypt
        return "dpapi:" + base64.b64encode(win32crypt.CryptProtectData(b, "HBM Phone Link", None, None, None, 0)).decode()
    except Exception:
        return "plain:" + base64.b64encode(b).decode()


def _unprotect(s):
    kind, _, v = str(s or "").partition(":")
    raw = base64.b64decode(v) if v else b""
    if kind == "dpapi":
        import win32crypt
        return win32crypt.CryptUnprotectData(raw, None, None, None, 0)[1]
    if kind == "plain":
        return raw
    raise ValueError("unknown")


class PhoneStore:
    """PIN + token-signing secret, in their own file next to settings.json (DPAPI: only this Windows user can read
    them). A missing / unreadable file gives a fresh PIN and secret."""

    def __init__(self, path):
        self.path = path
        self.pin, self.secret = "", b""
        self.load()

    def load(self):
        d = {}
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        try:
            self.pin = _unprotect(d.get("pin")).decode()
        except Exception:
            self.pin = ""
        try:
            self.secret = _unprotect(d.get("secret"))
        except Exception:
            self.secret = b""
        changed = False
        if not valid_pin(self.pin):
            self.pin, changed = new_pin(), True
        if len(self.secret) < 32:
            self.secret, changed = secrets.token_bytes(32), True
        if changed:
            self.save()

    def save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"v": 1, "pin": _protect(self.pin.encode()), "secret": _protect(self.secret)}, f)
        os.replace(tmp, self.path)

    def set_pin(self, pin):
        if not valid_pin(pin):
            raise ValueError("PIN must be 6 digits")
        self.pin = pin
        self.save()

    def rotate_secret(self):
        self.secret = secrets.token_bytes(32)
        self.save()
        return self.secret


# ---------------- HTTP server ----------------
STREAM_LEVELS = 5          # picture size / quality steps (phone_backend.LEVELS): 0 = best
STREAM_MAX_S = 600         # a stream ends after 10 min; the page opens the next one at once
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
    "/favicon.ico": ("icon-192.png", "image/png"),
}
PAGE_VER_MARK = b"__HBM_PAGE_VERSION__"      # v1.0.33: index.html / sw.js get the app version stamped in (cache-bust)


def _page_version():
    try:
        from .version import APP_VERSION
        v = str(APP_VERSION)
    except Exception:
        v = "dev"
    return re.sub(r"[^0-9A-Za-z._-]", "", v)[:40] or "dev"


CSP = ("default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
       "script-src 'self' 'unsafe-inline'; connect-src 'self'; manifest-src 'self'; worker-src 'self'; frame-ancestors 'none'; "
       "base-uri 'none'; form-action 'none'")


class PhoneServer:
    """backend: an object with tiles(), frame(tile), focus(tile), usage(tile), voice_begin(tile),
    voice_upload(vid, data, kind), voice_status(vid) (see phone_backend.PhoneLink). Every backend answer is a dict."""

    def __init__(self, backend, store, web_dir, log=_noop, guard=None):
        self.backend, self.store, self.web_dir, self.log = backend, store, web_dir, log
        self.guard = guard or LoginGuard()
        self.tokens = Tokens(store.secret)
        self.httpd = None
        self.port = 0
        self.hits = {"auth_fail": 0, "login_ok": 0, "login_bad": 0}
        self.sid = secrets.token_hex(8)        # v1.0.29: /healthz answers it, so a fixed link is checked to reach THIS server
        self._off_logged = 0.0

    # ---- v1.0.32-phone: Allow phone control ----
    def control_allowed(self):
        """Read live on every request (no restart): backend.control_allowed() when it has one, else ON. A backend that
        fails to answer counts as OFF (never let input through by accident)."""
        fn = getattr(self.backend, "control_allowed", None)
        if fn is None:
            return True
        try:
            return bool(fn())
        except Exception:
            return False

    def control_off(self, path):
        self.hits["control_off"] = self.hits.get("control_off", 0) + 1
        now = time.time()
        if now - self._off_logged > 30:        # a scroll drag sends many: log once per 30 s
            self._off_logged = now
            self.log(f"phone link: {path} refused, Allow phone control is OFF")
        return {"ok": False, "error": "control_off", "err": CONTROL_OFF_MSG, "control": False}

    # ---- auth ----
    def logout_all(self):
        """'Logout all phones': a new signing secret; every phone has to enter the PIN again."""
        self.tokens.rotate(self.store.rotate_secret())
        self.log("phone link: all phones logged out (new session secret)")

    def count(self, n, kind="jpeg"):
        """Bytes sent to a phone, for the data-used meter (backend.count, when it has one)."""
        c = getattr(self.backend, "count", None)
        if c:
            try:
                c(n, kind)
            except Exception:
                pass

    def authed(self, headers):
        return self.tokens.valid(cookie_token(headers.get("Cookie", "")))

    def start(self, port=0):
        srv = self

        class H(BaseHTTPRequestHandler):
            server_version = "HBM"
            sys_version = ""
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _send(self, code, body, ctype, extra=None):
                if isinstance(body, str):
                    body = body.encode()
                # a request body that was not read (refused before it) would be read as the NEXT request on this
                # kept-alive connection (cloudflared reuses connections): close it instead
                if self.command == "POST" and not getattr(self, "_body_read", False):
                    self.close_connection = True
                    extra = dict(extra or {}, Connection="close")
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Content-Security-Policy", CSP)
                self.send_header("Permissions-Policy", "microphone=(self), camera=(), geolocation=()")
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def _json(self, obj, code=200, extra=None):
                self._send(code, json.dumps(obj), "application/json", extra)

            def _route(self):
                u = urlparse(self.path)
                return u.path, {k: v[-1] for k, v in parse_qs(u.query).items()}

            def _body(self, limit):
                if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
                    self.close_connection = True
                    return None, 411
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    return None, 400
                if n < 0 or n > limit:
                    self.close_connection = True       # the body is not read: this connection cannot carry another request
                    return None, 413
                self._body_read = True
                return (self.rfile.read(n) if n else b""), 0

            def _stream(self, tile, q):
                """v1.0.28 live view: one long chunked response of records [type 1 B][length 4 B BE][payload]:
                type 1 = a JPEG picture, type 2 = JSON state {why, src, n, lvl, fps} (also every ~2.5 s as a
                keep-alive). The picture size / quality adapts to how fast this phone takes them (mobile data)."""
                try:
                    fps = max(0.5, min(8.0, float(q.get("fps") or 5)))
                except ValueError:
                    fps = 5.0
                lvl = max(0, min(STREAM_LEVELS - 1, int(q.get("lvl") or 1) if str(q.get("lvl") or "1").isdigit() else 1))
                self.close_connection = True
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Transfer-Encoding", "chunked")
                self.send_header("Cache-Control", "no-store, no-transform")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Accel-Buffering", "no")
                self.send_header("Connection", "close")
                self.end_headers()

                def put(kind, payload):
                    rec = bytes([kind]) + len(payload).to_bytes(4, "big") + payload
                    self.wfile.write(b"%x\r\n" % len(rec) + rec + b"\r\n")
                    self.wfile.flush()
                n, slow, fast, t_auth, t_end = 0, 0, 0, time.time(), time.time() + STREAM_MAX_S
                last_state = None
                try:
                    while srv.httpd is not None and time.time() < t_end:
                        if time.time() - t_auth > 10:
                            if not srv.authed(self.headers):
                                break                  # logged out / PIN changed: the stream ends
                            t_auth = time.time()
                        f = srv.backend.stream_next(tile, n, fps, lvl, 2.5)
                        if f is None:
                            put(2, json.dumps({"why": "This profile is no longer running", "gone": True}).encode())
                            break
                        if f.get("jpeg") and f["n"] != n:
                            t0 = time.time()
                            put(1, f["jpeg"])
                            srv.count(len(f["jpeg"]), "jpeg")
                            dt = time.time() - t0
                            n = f["n"]
                            # adaptive: a phone that takes a picture slower than half the frame time gets smaller ones
                            if dt > 0.5 / fps:
                                slow, fast = slow + 1, 0
                                if slow >= 2 and lvl < STREAM_LEVELS - 1:
                                    lvl, slow = lvl + 1, 0
                            elif dt < 0.08 / fps:
                                fast, slow = fast + 1, 0
                                if fast >= 15 and lvl > 0:
                                    lvl, fast = lvl - 1, 0
                        st = {"why": f.get("why", ""), "src": f.get("src", ""), "n": n, "lvl": lvl, "fps": fps}
                        if st != last_state or not f.get("jpeg"):
                            put(2, json.dumps(st).encode())
                            last_state = st
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionError, OSError):
                    pass
                except Exception as e:
                    srv.log(f"phone link: stream {tile} failed: {e!r}")

            def _stream_screen(self, mon, q):
                """v1.0.32 Screens, JPEG fallback (WebRTC did not connect / is off): the same records as _stream
                ([1][len][JPEG] pictures, [2][len][JSON] state), changed pictures only, at the phone's fps / quality."""
                self.close_connection = True
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Transfer-Encoding", "chunked")
                self.send_header("Cache-Control", "no-store, no-transform")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Accel-Buffering", "no")
                self.send_header("Connection", "close")
                self.end_headers()
                st = {"t_auth": time.time(), "t_end": time.time() + STREAM_MAX_S, "ok": True}

                def alive():
                    if srv.httpd is None or time.time() > st["t_end"] or not st["ok"]:
                        return False
                    if time.time() - st["t_auth"] > 10:
                        st["t_auth"] = time.time()
                        if not srv.authed(self.headers):
                            return False               # logged out / PIN changed: the stream ends
                    return True

                def put(kind, payload):
                    rec = bytes([kind]) + len(payload).to_bytes(4, "big") + payload
                    self.wfile.write(b"%x\r\n" % len(rec) + rec + b"\r\n")
                    self.wfile.flush()
                try:
                    for kind, val in srv.backend.screen_stream(mon, q.get("fps"), q.get("q"), alive):
                        if kind == "jpeg":
                            put(1, val)
                            srv.count(len(val), "jpeg")
                        else:
                            put(2, json.dumps(val).encode())
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionError, OSError):
                    pass
                except Exception as e:
                    srv.log(f"phone link: screen stream {mon} failed: {e!r}")

            def _deny(self):
                srv.hits["auth_fail"] += 1
                self._json({"error": "auth", "msg": "Enter the PIN"}, 401)

            def do_HEAD(self):
                self.do_GET()

            def do_GET(self):
                self._body_read = True                 # a GET carries no body
                path, q = self._route()
                if path == "/healthz":
                    # v1.0.29: public, no data: the Manager checks its fixed (ngrok) link reaches this very server
                    return self._json({"ok": True, "app": "hbm", "id": srv.sid})
                if path in STATIC:
                    fn, ctype = STATIC[path]
                    try:
                        with open(os.path.join(srv.web_dir, fn), "rb") as f:
                            data = f.read()
                    except OSError:
                        return self._json({"error": "missing"}, 404)
                    if fn in ("index.html", "sw.js"):
                        data = data.replace(PAGE_VER_MARK, _page_version().encode())
                    extra = {"Service-Worker-Allowed": "/"} if fn == "sw.js" else None
                    return self._send(200, data, ctype, extra)
                if not path.startswith("/api/"):
                    return self._json({"error": "not found"}, 404)
                if not srv.authed(self.headers):
                    return self._deny()
                try:
                    if path == "/api/tiles":
                        return self._json(dict(srv.backend.tiles(), control=srv.control_allowed()))
                    if path == "/api/frame":
                        t = q.get("tile", "")
                        if not TILE_RE.match(t):
                            return self._json({"error": "bad tile"}, 400)
                        r = srv.backend.frame(t)
                        if r.get("jpeg"):
                            srv.count(len(r["jpeg"]), "thumb")
                            return self._send(200, r["jpeg"], "image/jpeg", {"X-HBM-Frame-At": str(r.get("at", 0))})
                        return self._json({"hidden": True, "why": r.get("why") or "Tile hidden"})
                    if path == "/api/thumbs" and hasattr(srv.backend, "thumbs"):
                        # v1.0.34: every tile's latest picture in one answer, records [4][len 4 B][id len 1 B][id][jpeg]
                        out = bytearray()
                        for x in srv.backend.thumbs():
                            bid = x["id"].encode()[:255]
                            pl = bytes([len(bid)]) + bid + x["jpeg"]
                            out += bytes([4]) + len(pl).to_bytes(4, "big") + pl
                            srv.count(len(x["jpeg"]), "thumb")
                        return self._send(200, bytes(out), "application/octet-stream")
                    if path == "/api/stream":
                        t = q.get("tile", "")
                        if not TILE_RE.match(t):
                            return self._json({"error": "bad tile"}, 400)
                        return self._stream(t, q)
                    if path == "/api/screens" and hasattr(srv.backend, "screens"):
                        return self._json(dict(srv.backend.screens(), control=srv.control_allowed()))
                    if path == "/api/screen/stream" and hasattr(srv.backend, "screen_stream"):
                        m = q.get("mon", "")
                        if not m.isdigit() or not 1 <= int(m) <= 16:
                            return self._json({"error": "bad monitor"}, 400)
                        return self._stream_screen(int(m), q)
                    if path == "/api/data" and hasattr(srv.backend, "data_info"):
                        return self._json(dict(srv.backend.data_info(), control=srv.control_allowed()))
                    if path == "/api/tile/send/status" and hasattr(srv.backend, "tile_send_status"):
                        d = q.get("did", "")
                        if not re.match(r"^[a-f0-9]{8,40}$", d):
                            return self._json({"error": "bad id"}, 400)
                        return self._json(srv.backend.tile_send_status(d))
                    if path == "/api/update":
                        return self._json(srv.backend.update_info() if hasattr(srv.backend, "update_info") else {"state": "idle"})
                    if path == "/api/voice/status":
                        v = q.get("vid", "")
                        if not VID_RE.match(v):
                            return self._json({"error": "bad vid"}, 400)
                        return self._json(srv.backend.voice_status(v))
                except (BrokenPipeError, ConnectionError):
                    return                             # the phone went away (page reload / tab switch): nothing to answer
                except Exception as e:
                    srv.log(f"phone link: GET {path} failed: {e!r}")
                    return self._json({"error": "server", "msg": "Manager error: " + str(e)[:120]}, 500)
                return self._json({"error": "not found"}, 404)

            def do_POST(self):
                # the handler object lives as long as the (kept-alive) connection: per-request state is reset here,
                # and the body is ALWAYS read first, so a refused request never leaves bytes behind for the next one
                self._body_read = False
                path, q = self._route()
                big = path in ("/api/voice/upload", "/api/msg/file")
                if big and not srv.authed(self.headers):
                    return self._deny()                # never read 20 MB for a stranger: refused, connection closed
                if big and not srv.control_allowed():
                    return self._json(srv.control_off(path), 403)   # Allow phone control OFF: body not read, connection closed
                lim = {"/api/voice/upload": MAX_AUDIO, "/api/msg/file": MSG_MAX_FILE,
                       "/api/tile/send": MAX_TEXT_JSON, "/api/msg/send": MAX_TEXT_JSON}.get(path, MAX_JSON)
                raw, err = self._body(lim)
                if err:
                    if err == 413 and path == "/api/voice/upload":
                        return self._json({"ok": False, "err": "Recording too big (20 MB max)"}, 413)
                    if err == 413 and path == "/api/msg/file":
                        return self._json({"ok": False, "err": f"File too big ({MSG_MAX_FILE // 1048576} MB max per file)"}, 413)
                    if err == 413 and path in ("/api/tile/send", "/api/msg/send"):
                        return self._json({"ok": False, "err": "Message too long"}, 413)
                    return self._json({"error": "bad request"}, err)
                if not path.startswith("/api/"):
                    return self._json({"error": "not found"}, 404)
                # another site cannot add this header without a CORS preflight (which is never answered)
                if self.headers.get("X-HBM-Phone") != "1":
                    return self._json({"error": "forbidden"}, 403)
                if path == "/api/login":
                    try:
                        pin = str((json.loads(raw or b"{}") or {}).get("pin") or "")
                    except Exception:
                        pin = ""
                    st, n = srv.guard.attempt(pin, srv.store.pin)
                    if st == "ok":
                        srv.hits["login_ok"] += 1
                        srv.log("phone link: phone signed in with the PIN")
                        ck = f"{COOKIE}={srv.tokens.issue()}; Path=/; Max-Age={TOKEN_TTL}; HttpOnly; Secure; SameSite=Strict"
                        return self._json({"ok": True}, 200, {"Set-Cookie": ck})
                    srv.hits["login_bad"] += 1
                    if st == "locked":
                        srv.log(f"phone link: logins locked for {n} s (too many wrong PINs)")
                        return self._json({"error": "locked", "seconds": n,
                                           "msg": f"Too many tries. Try again in {max(1, (n + 59) // 60)} min"}, 429)
                    srv.log(f"phone link: wrong PIN ({n} tries left)")
                    return self._json({"error": "wrong_pin", "left": n, "msg": f"Wrong PIN. {n} {'try' if n == 1 else 'tries'} left"}, 401)
                if not srv.authed(self.headers):
                    return self._deny()
                if path == "/api/logout":
                    return self._json({"ok": True}, 200, {"Set-Cookie": f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Strict"})
                if path in CONTROL_ROUTES and not srv.control_allowed():
                    return self._json(srv.control_off(path), 403)
                try:
                    if path == "/api/msg/file" and hasattr(srv.backend, "msg_file"):
                        # v1.0.34: one attachment (or the voice note) of a phone message, raw bytes
                        v = q.get("mid", "")
                        if not VID_RE.match(v):
                            return self._json({"error": "bad mid"}, 400)
                        if not raw:
                            return self._json({"ok": False, "err": "Empty file"}, 400)
                        r = srv.backend.msg_file(v, q.get("name", "") or "file", self.headers.get("Content-Type") or "",
                                                 raw, q.get("voice") == "1")
                        return self._json(r, int(r.pop("code", 200)))
                    if path == "/api/voice/upload":
                        v = q.get("vid", "")
                        if not VID_RE.match(v):
                            return self._json({"error": "bad vid"}, 400)
                        kind = audio_kind(raw)
                        if not kind:
                            return self._json({"ok": False, "err": "Not a recognised audio file"}, 415)
                        return self._json(srv.backend.voice_upload(v, raw, kind))
                    try:
                        body = json.loads(raw or b"{}") or {}
                    except Exception:
                        return self._json({"error": "bad json"}, 400)
                    t = str(body.get("tile") or "")
                    if path in ("/api/focus", "/api/usage", "/api/voice/begin") and not TILE_RE.match(t):
                        return self._json({"ok": False, "err": "Tile not found"}, 400)
                    if path == "/api/focus":
                        return self._json(srv.backend.focus(t))
                    # v1.0.32 Screens + Control: remote input, WebRTC signalling, the tile composer. All of them are
                    # below the session check above: without the PIN login nothing reaches the PC's mouse / keyboard, and
                    # with Allow phone control OFF (CONTROL_ROUTES check above) nothing does either.
                    if path == "/api/input" and hasattr(srv.backend, "input"):
                        try:
                            cmd = validate_input(body)
                        except ValueError as e:
                            return self._json({"ok": False, "err": str(e)}, 400)
                        srv.hits["input"] = srv.hits.get("input", 0) + 1
                        return self._json(srv.backend.input(cmd))
                    if path == "/api/rtc/offer" and hasattr(srv.backend, "rtc_offer"):
                        try:
                            return self._json(srv.backend.rtc_offer(body))
                        except ValueError as e:
                            return self._json({"ok": False, "err": str(e)}, 400)
                    if path == "/api/rtc/close" and hasattr(srv.backend, "rtc_close"):
                        return self._json(srv.backend.rtc_close(str(body.get("pc") or "")[:40]))
                    if path == "/api/tile/send" and hasattr(srv.backend, "tile_send"):
                        if not TILE_RE.match(t):
                            return self._json({"ok": False, "err": "Tile not found"}, 400)
                        txt = body.get("text")
                        if not isinstance(txt, str) or not txt.strip():
                            return self._json({"ok": False, "err": "Type a message first"}, 400)
                        if len(txt) > MAX_TEXT:
                            return self._json({"ok": False, "err": f"Message too long ({MAX_TEXT} characters max)"}, 413)
                        return self._json(srv.backend.tile_send(t, txt))
                    if path == "/api/msg/begin" and hasattr(srv.backend, "msg_begin"):
                        if not TILE_RE.match(t):
                            return self._json({"ok": False, "err": "Tile not found"}, 400)
                        return self._json(srv.backend.msg_begin(t))
                    if path == "/api/msg/send" and hasattr(srv.backend, "msg_send"):
                        m, txt = str(body.get("mid") or ""), body.get("text") or ""
                        if not VID_RE.match(m) or not isinstance(txt, str):
                            return self._json({"ok": False, "err": "Message not found"}, 400)
                        if len(txt) > MAX_TEXT:
                            return self._json({"ok": False, "err": f"Message too long ({MAX_TEXT} characters max)"}, 413)
                        return self._json(srv.backend.msg_send(m, txt))
                    if path == "/api/profile/start" and hasattr(srv.backend, "start_profile"):
                        # v1.0.42 Agents > Offline > Open: start a closed profile on the PC (Play path); a control route
                        if not TILE_RE.match(t):
                            return self._json({"ok": False, "err": "Profile not found"}, 400)
                        srv.hits["start"] = srv.hits.get("start", 0) + 1
                        return self._json(srv.backend.start_profile(t))
                    if path == "/api/usage":
                        return self._json(srv.backend.usage(t))
                    if path == "/api/voice/begin":
                        return self._json(srv.backend.voice_begin(t))
                    # v1.0.29 Update from GitHub: check now / update now (the page asks the user to confirm first)
                    if path == "/api/update/check" and hasattr(srv.backend, "update_check"):
                        return self._json(srv.backend.update_check())
                    if path == "/api/update/start" and hasattr(srv.backend, "update_start"):
                        if body.get("confirm") is not True:
                            return self._json({"ok": False, "err": "Confirm the update first"}, 400)
                        srv.log(f"phone link: Update now pressed on the phone (v{str(body.get('version') or '')[:30]})")
                        return self._json(srv.backend.update_start(str(body.get("version") or "")[:40]))
                except Exception as e:
                    srv.log(f"phone link: POST {path} failed: {e!r}")
                    return self._json({"ok": False, "err": "Manager error: " + str(e)[:120]}, 500)
                return self._json({"error": "not found"}, 404)

        class S(ThreadingHTTPServer):
            daemon_threads = True
            allow_reuse_address = False

        self.httpd = S(("127.0.0.1", port), H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.3}, daemon=True,
                         name="phone-link-http").start()
        self.log(f"phone link: server on 127.0.0.1:{self.port}")
        return self.port

    def stop(self):
        h, self.httpd = self.httpd, None
        if h:
            try:
                h.shutdown()
                h.server_close()
            except Exception:
                pass
            self.log("phone link: server stopped")


# ---------------- cloudflared ----------------
def cloudflared_dirs(tool_dir, local_dir):
    """Where cloudflared.exe is looked for / kept: next to the Manager (TOOL_DIR) first, then LOCALAPPDATA."""
    return [d for d in (tool_dir, os.path.join(local_dir, "tools")) if d]


def find_cloudflared(tool_dir, local_dir):
    for d in cloudflared_dirs(tool_dir, local_dir):
        p = os.path.join(d, CF_NAME)
        if os.path.isfile(p) and os.path.getsize(p) > 1_000_000:
            return p
    return ""


def _release_sha256(session=None):
    """The SHA-256 the latest cloudflared release lists for cloudflared-windows-amd64.exe ('' when not found)."""
    try:
        import requests
        r = (session or requests).get(CF_API, timeout=15, headers={"Accept": "application/vnd.github+json"})
        body = (r.json() or {}).get("body") or ""
        m = re.search(r"cloudflared-windows-amd64\.exe:\s*([0-9a-f]{64})", body)
        return m.group(1) if m else ""
    except Exception:
        return ""


def download_cloudflared(tool_dir, local_dir, progress=_noop, log=_noop, cancelled=lambda: False):
    """Download the official Windows amd64 cloudflared once (github.com/cloudflare/cloudflared release), verified
    against the SHA-256 in the release notes when they list one, kept in TOOL_DIR (LOCALAPPDATA\\...\\tools when
    TOOL_DIR is not writable). progress(done_bytes, total_bytes). Returns the exe path; raises on failure."""
    import requests
    want = _release_sha256()
    last = None
    for d in cloudflared_dirs(tool_dir, local_dir):
        try:
            os.makedirs(d, exist_ok=True)
            part = os.path.join(d, CF_NAME + ".part")
            with open(part, "wb"):
                pass
        except OSError as e:
            last = e
            continue
        h = hashlib.sha256()
        done = 0
        try:
            with requests.get(CF_DOWNLOAD, stream=True, timeout=30, allow_redirects=True) as r:
                r.raise_for_status()
                total = int(r.headers.get("Content-Length") or 0)
                progress(0, total)
                with open(part, "wb") as f:
                    for chunk in r.iter_content(256 * 1024):
                        if cancelled():
                            raise RuntimeError("download cancelled")
                        f.write(chunk)
                        h.update(chunk)
                        done += len(chunk)
                        progress(done, total)
            with open(part, "rb") as f:
                if f.read(2) != b"MZ":
                    raise RuntimeError("downloaded file is not a Windows program")
            if done < 1_000_000:
                raise RuntimeError(f"download too small ({done} bytes)")
            if want and h.hexdigest() != want:
                raise RuntimeError("SHA-256 does not match the release notes")
            dst = os.path.join(d, CF_NAME)
            os.replace(part, dst)
            log(f"phone link: cloudflared downloaded to {dst} ({done} bytes, sha256 {h.hexdigest()[:16]}…"
                f"{' verified' if want else ' (release notes list no checksum)'})")
            return dst
        except Exception:
            try:
                os.remove(part)
            except OSError:
                pass
            raise
    raise RuntimeError(f"cloudflared could not be saved: {last}")


class _Job:
    """A Windows job object that kills its processes when the Manager's handle closes (also on a crash)."""

    def __init__(self):
        self.h = None
        try:
            import win32job
            self.h = win32job.CreateJobObject(None, "")
            info = win32job.QueryInformationJobObject(self.h, win32job.JobObjectExtendedLimitInformation)
            info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            win32job.SetInformationJobObject(self.h, win32job.JobObjectExtendedLimitInformation, info)
        except Exception:
            self.h = None

    def add(self, proc):
        if not self.h:
            return False
        try:
            import win32api
            import win32con
            import win32job
            ph = win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, proc.pid)
            win32job.AssignProcessToJobObject(self.h, ph)
            win32api.CloseHandle(ph)
            return True
        except Exception:
            return False

    def close(self):
        h, self.h = self.h, None
        if h:
            try:
                h.Close()
            except Exception:
                pass


class Tunnel:
    """cloudflared quick tunnel to 127.0.0.1:<port>. on_url(url) when cloudflared names the public URL,
    on_exit(code, last_lines) when the process ends by itself (not by stop())."""

    def __init__(self, exe, port, on_url=_noop, on_exit=_noop, log=_noop, protocol=""):
        self.exe, self.port, self.on_url, self.on_exit, self.log, self.protocol = exe, port, on_url, on_exit, log, protocol
        self.proc = None
        self.url = ""
        self.lines = []
        self.stopping = False
        self.job = None

    def command(self):
        cmd = [self.exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{self.port}"]
        if self.protocol:
            cmd += ["--protocol", self.protocol]
        return cmd

    def start(self):
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.job = _Job()
        self.proc = subprocess.Popen(self.command(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     creationflags=flags, cwd=os.path.dirname(self.exe) or None)
        jobbed = self.job.add(self.proc)
        self.log(f"phone link: cloudflared pid {self.proc.pid} started{' (job object)' if jobbed else ''}"
                 f"{' protocol ' + self.protocol if self.protocol else ''}")
        threading.Thread(target=self._read, daemon=True, name="phone-link-cloudflared").start()
        return self.proc.pid

    def _read(self):
        p = self.proc
        try:
            for raw in iter(p.stdout.readline, b""):
                line = raw.decode("utf-8", "replace").rstrip()
                self.lines = (self.lines + [line])[-40:]
                if not self.url:
                    u = parse_tunnel_url(line)
                    if u:
                        self.url = u
                        self.on_url(u)
        except Exception:
            pass
        code = p.wait()
        if not self.stopping:
            self.log(f"phone link: cloudflared exited by itself (code {code})")
            self.on_exit(code, list(self.lines[-6:]))

    def alive(self):
        return bool(self.proc) and self.proc.poll() is None

    def stop(self, wait=5.0):
        self.stopping = True
        p = self.proc
        if p and p.poll() is None:
            try:
                p.terminate()
                p.wait(wait)
            except Exception:
                try:
                    p.kill()
                    p.wait(3)
                except Exception:
                    pass
        if self.job:
            self.job.close()
        if p:
            self.log(f"phone link: cloudflared pid {p.pid} stopped (exit {p.poll()})")
        self.proc = None
