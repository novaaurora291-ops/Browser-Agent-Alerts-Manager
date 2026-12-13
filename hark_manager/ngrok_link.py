"""Fixed phone link (v1.0.29): Phone Link over an ngrok static domain (Settings > Phone Link > Link type "Fixed link
(ngrok)"), so the phone's link and Home-screen shortcut stay the same after every restart.

Pure parts (no Qt), unit tested on their own:
  - settings values: normalize_domain() (the user may paste https://xyz.ngrok-free.app/), link types
  - the authtoken: kept ONLY in Windows Credential Manager (keyring, config.get_secret / set_secret, name
    "ngrok_authtoken"); shown masked (mask_authtoken), never logged, never on a command line (ngrok reads it from the
    NGROK_AUTHTOKEN environment variable), scrubbed from every ngrok line the Manager keeps (scrub)
  - ngrok_command(): `ngrok http --url=https://<domain> <port>` (older agents: --domain=<domain>) with our own small
    config file (web inspector on a free 127.0.0.1 port, no update check), logfmt log on stdout
  - parse_line(): ngrok's logfmt / json / "ERROR:" lines -> started tunnel url, web inspector address, errors
  - classify_error(): ERR_NGROK_105/107/4018 (token), 334 (domain already online), 313/314/319/320 (domain not on
    this account), 108 (too many agents), no internet, an agent too old for --url -> a clear English message
  - parse_api_tunnels(): the agent's local API (http://<web_addr>/api/tunnels) -> the public URL for our domain
  - download_ngrok(): the official Windows amd64 agent zip (bin.equinox.io, linked from ngrok.com/download), once,
    unpacked into TOOL_DIR (LOCALAPPDATA\\...\\tools when TOOL_DIR is not writable), like cloudflared
  - NgrokTunnel: runs the agent in a Windows job object (killed with the Manager, never orphaned)

ngrok's free plan shows a "You are about to visit…" page (ERR_NGROK_6024) to browsers once; the phone page sends the
ngrok-skip-browser-warning header on every request (and its service worker on page loads), so it is seen at most on
the very first visit."""
import json
import os
import re
import socket
import subprocess
import threading
import time
import zipfile

NGROK_NAME = "ngrok.exe"
NGROK_DOWNLOAD = "https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-windows-amd64.zip"
TOKEN_KEY = "ngrok_authtoken"          # Credential Manager entry (service config.KEYRING_SERVICE)
LINK_QUICK, LINK_NGROK = "quick", "ngrok"
LINK_TYPES = [(LINK_QUICK, "Quick link (changes on restart)"), (LINK_NGROK, "Fixed link (ngrok)")]
SKIP_HEADER = "ngrok-skip-browser-warning"
DOMAIN_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
CODE_RE = re.compile(r"ERR_NGROK_(\d+)")
LOGFMT_RE = re.compile(r'(\w+)=("(?:[^"\\]|\\.)*"|\S*)')
URL_RE = re.compile(r"https://[A-Za-z0-9.-]+")

TOKEN_CODES = {"105", "106", "107", "4018", "109"}
DOMAIN_NOT_YOURS = {"313", "314", "319", "320", "122"}
NET_PATTERNS = ("no such host", "failed to dial", "dial tcp", "i/o timeout", "connection refused", "network is unreachable",
                "tls handshake timeout", "connectex", "lookup connect.", "no route to host", "failed to reconnect session: dial")


def _noop(*_a, **_k):
    pass


# ---------------- settings values ----------------
def normalize_domain(text):
    """'https://Xyz.ngrok-free.app/' -> 'xyz.ngrok-free.app'; '' when it is not a host name."""
    d = str(text or "").strip().lower()
    d = re.sub(r"^[a-z]+://", "", d)
    d = d.split("/", 1)[0].split("?", 1)[0].strip().rstrip(".")
    if ":" in d:
        return ""
    return d if DOMAIN_RE.match(d) else ""


def mask_authtoken(t):
    """What Settings shows of the saved token: never the whole thing ('2abc••••••••WXYZ', '' when none)."""
    t = str(t or "")
    if not t:
        return ""
    if len(t) <= 12:
        return "•" * 8
    return t[:4] + "•" * 8 + t[-4:]


def valid_authtoken(t):
    t = str(t or "").strip()
    return 20 <= len(t) <= 200 and re.fullmatch(r"[A-Za-z0-9_\-]+", t) is not None


def scrub(text, token=""):
    """A line from ngrok with the authtoken (and anything shaped like one after 'authtoken') taken out."""
    s = str(text or "")
    if token and len(token) >= 6:
        s = s.replace(token, "[authtoken]")
    s = re.sub(r"(?i)(authtoken[\"'=: ]+)([A-Za-z0-9_\-]{20,})", r"\1[authtoken]", s)
    return s


def get_token():
    from .config import get_secret
    return get_secret(TOKEN_KEY)


def set_token(value, log=_noop):
    """Saved in Windows Credential Manager only; the log line carries the length, never the token."""
    from .config import set_secret
    v = str(value or "").strip()
    set_secret(TOKEN_KEY, v)
    log(f"phone link: ngrok authtoken {'saved to Credential Manager (' + str(len(v)) + ' chars)' if v else 'removed'}")
    return v


# ---------------- command / config ----------------
def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def write_config(path, web_port):
    """Our own small agent config (never the user's ngrok.yml): local inspector on 127.0.0.1:<web_port>, no update
    check. No authtoken in it (the agent gets it from NGROK_AUTHTOKEN)."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(f'version: "3"\nagent:\n  web_addr: 127.0.0.1:{int(web_port)}\n  update_check: false\n')
    return path


def ngrok_command(exe, domain, port, config_path="", flag="url"):
    """`ngrok http --url=https://<domain> <port>`; flag="domain" for agents older than --url (--domain=<domain>)."""
    cmd = [exe, "http"]
    cmd.append(f"--url=https://{domain}" if flag == "url" else f"--domain={domain}")
    cmd.append(str(int(port)))
    cmd += ["--log=stdout", "--log-format=logfmt"]
    if config_path:
        cmd.append(f"--config={config_path}")
    return cmd


def ngrok_env(token, base=None):
    e = dict(os.environ if base is None else base)
    e["NGROK_AUTHTOKEN"] = token
    return e


# ---------------- output parsing ----------------
def _unq(v):
    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        v = v[1:-1]
        v = v.replace('\\"', '"').replace("\\r", "\r").replace("\\n", "\n").replace("\\\\", "\\")
    return v


def logfmt(line):
    return {k: _unq(v) for k, v in LOGFMT_RE.findall(line or "")}


def parse_line(line):
    """One line of ngrok output -> {} or some of {"url", "web_addr", "err", "code", "lvl", "flag_error"}."""
    s = (line or "").strip()
    if not s:
        return {}
    out = {}
    if s.startswith("{"):
        try:
            d = json.loads(s)
        except ValueError:
            d = {}
    elif s.startswith("ERROR:"):
        d = {"lvl": "eror", "err": s[6:].strip()}
    elif "=" in s:
        d = logfmt(s)
    else:
        d = {"msg": s}
    d = {k: ("" if v is None else str(v)) for k, v in d.items()} if isinstance(d, dict) else {}
    msg = d.get("msg", "")
    if msg == "started tunnel" and d.get("url", "").startswith("https://"):
        out["url"] = d["url"]
    if msg == "starting web service" and d.get("addr"):
        out["web_addr"] = d["addr"]
    lvl = d.get("lvl", "")
    err = d.get("err", "")
    if err and lvl in ("eror", "crit", "error"):
        out["err"] = err.strip()
    low = s.lower()
    if "unknown flag: --url" in low or ("unknown flag" in low and "--url" in low):
        out["flag_error"] = True
        out.setdefault("err", "this ngrok.exe is too old for --url")
    m = CODE_RE.search(s.replace("\\n", "\n"))
    if m:
        out["code"] = "ERR_NGROK_" + m.group(1)
    if lvl:
        out["lvl"] = lvl
    if not out.get("err") and lvl in ("warn", "eror", "crit") and any(p in low for p in NET_PATTERNS):
        out["net"] = True
    return out


def classify_error(code="", text=""):
    """(kind, message for the user). kind: token | domain_in_use | domain_not_yours | sessions | network | old_agent |
    other. The message never contains the token (the caller scrubs ngrok's text first)."""
    n = (code or "").replace("ERR_NGROK_", "")
    low = (text or "").lower()
    if n in TOKEN_CODES or "authentication failed" in low and not n:
        return "token", ("ngrok refused the authtoken (" + (code or "authentication failed") + "). Copy it again from "
                         "dashboard.ngrok.com › Your Authtoken and paste it in Settings › Phone Link.")
    if n == "334" or "already online" in low:
        return "domain_in_use", ("This ngrok domain is already online somewhere else (ERR_NGROK_334): another ngrok "
                                 "with your account is using it (another PC, or a window left open). Close it there "
                                 "and turn Phone Link OFF and ON, or use the Quick link for now.")
    if n in DOMAIN_NOT_YOURS or "reserved for another account" in low or "must reserve" in low:
        return "domain_not_yours", (f"This domain is not on your ngrok account ({code or 'not reserved'}). Copy your "
                                    "domain from dashboard.ngrok.com › Domains (it looks like xyz.ngrok-free.app).")
    if n == "108" or "simultaneous ngrok agent sessions" in low:
        return "sessions", ("Your ngrok account already has an agent running (ERR_NGROK_108; the free plan allows one). "
                            "Close the other ngrok, then turn Phone Link OFF and ON.")
    if n == "121" or "too old" in low:
        return "old_agent", ("This ngrok.exe is too old. Delete ngrok.exe next to the Manager; Phone Link downloads "
                             "the current one.")
    if any(p in low for p in NET_PATTERNS) or "no internet" in low:
        return "network", "Can't reach ngrok: no internet connection (or a firewall blocks ngrok). Check the internet."
    short = re.sub(r"\s+", " ", text or "").strip()[:200]
    return "other", f"ngrok error{(' ' + code) if code else ''}: {short or 'it stopped'}"


def parse_api_tunnels(body, domain):
    """The agent's /api/tunnels JSON -> the https public URL on our domain ('' when not there yet)."""
    try:
        d = json.loads(body) if isinstance(body, (str, bytes)) else (body or {})
    except ValueError:
        return ""
    for t in (d.get("tunnels") or []):
        u = str(t.get("public_url") or "")
        if u.startswith("https://") and u[8:].split("/", 1)[0].lower() == domain.lower():
            return u.rstrip("/")
    return ""


def api_tunnels(web_addr, domain, timeout=3.0):
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://{web_addr}/api/tunnels", timeout=timeout) as r:
            return parse_api_tunnels(r.read(), domain)
    except Exception:
        return ""


def verify_url(url, want_id, timeout=8.0, base=None):
    """GET <url>/healthz (with the skip-warning header) answers our own server's id: the fixed link really reaches this
    Manager. HBM_NGROK_VERIFY_BASE (tests only) checks through another base URL. -> (ok, detail)."""
    import urllib.request
    b = (base or os.environ.get("HBM_NGROK_VERIFY_BASE") or url).rstrip("/")
    try:
        rq = urllib.request.Request(b + "/healthz", headers={SKIP_HEADER: "1", "User-Agent": "HarkBrowserManager-check"})
        with urllib.request.urlopen(rq, timeout=timeout) as r:
            body = r.read(4096)
        d = json.loads(body)
        if d.get("app") == "hbm" and d.get("id") == want_id:
            return True, "ok"
        return False, "another server answered on this domain"
    except Exception as e:
        return False, f"{type(e).__name__}: {str(e)[:120]}"


# ---------------- download ----------------
def ngrok_dirs(tool_dir, local_dir):
    return [d for d in (tool_dir, os.path.join(local_dir, "tools")) if d]


def find_ngrok(tool_dir, local_dir):
    over = os.environ.get("HBM_NGROK_EXE")                 # tests only: a stub agent
    if over and os.path.isfile(over):
        return over
    for d in ngrok_dirs(tool_dir, local_dir):
        p = os.path.join(d, NGROK_NAME)
        if os.path.isfile(p) and os.path.getsize(p) > 1_000_000:
            return p
    return ""


def download_ngrok(tool_dir, local_dir, progress=_noop, log=_noop, cancelled=lambda: False, url=NGROK_DOWNLOAD):
    """The official ngrok agent for Windows amd64 (zip), unpacked once next to the Manager. Returns the exe path."""
    import requests
    last = None
    for d in ngrok_dirs(tool_dir, local_dir):
        try:
            os.makedirs(d, exist_ok=True)
            part = os.path.join(d, "ngrok.zip.part")
            with open(part, "wb"):
                pass
        except OSError as e:
            last = e
            continue
        done = 0
        try:
            with requests.get(url, stream=True, timeout=30, allow_redirects=True) as r:
                r.raise_for_status()
                total = int(r.headers.get("Content-Length") or 0)
                progress(0, total)
                with open(part, "wb") as f:
                    for chunk in r.iter_content(256 * 1024):
                        if cancelled():
                            raise RuntimeError("download cancelled")
                        f.write(chunk)
                        done += len(chunk)
                        progress(done, total)
            if not zipfile.is_zipfile(part):
                raise RuntimeError("the download is not a zip file")
            with zipfile.ZipFile(part) as z:
                names = [n for n in z.namelist() if n.lower().rstrip("/").endswith("ngrok.exe")]
                if not names:
                    raise RuntimeError("ngrok.exe is not in the download")
                data = z.read(names[0])
            if data[:2] != b"MZ" or len(data) < 1_000_000:
                raise RuntimeError("the downloaded ngrok.exe is not a Windows program")
            dst = os.path.join(d, NGROK_NAME)
            tmp = dst + ".part"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, dst)
            log(f"phone link: ngrok downloaded to {dst} ({len(data)} bytes)")
            return dst
        finally:
            try:
                os.remove(part)
            except OSError:
                pass
    raise RuntimeError(f"ngrok could not be saved: {last}")


# ---------------- the agent process ----------------
class NgrokTunnel:
    """ngrok agent for http://127.0.0.1:<port> on https://<domain>.
    on_url(url) when the agent reports the tunnel (log line or local API); on_error(kind, msg, code) when it reports a
    failure; on_exit(code, last_lines) when the process ends by itself (not by stop()). Falls back to --domain once
    when the agent does not know --url."""

    def __init__(self, exe, port, domain, token, config_path, on_url=_noop, on_error=_noop, on_exit=_noop, log=_noop):
        self.exe, self.port, self.domain, self.token, self.config_path = exe, port, domain, token, config_path
        self.on_url, self.on_error, self.on_exit, self.log = on_url, on_error, on_exit, log
        self.flag = "url"
        self.proc = None
        self.url = ""
        self.web_addr = ""
        self.lines = []
        self.stopping = False
        self.job = None
        self.err = None
        self.net_seen = 0
        self.gen = 0

    def command(self):
        return ngrok_command(self.exe, self.domain, self.port, self.config_path, self.flag)

    def start(self):
        from .phone_link import _Job
        self.stopping = False
        self.err = None
        self.url = ""
        self.gen += 1
        if self.config_path:
            write_config(self.config_path, free_port())
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.job = _Job()
        self.proc = subprocess.Popen(self.command(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     creationflags=flags, cwd=os.path.dirname(self.exe) or None, env=ngrok_env(self.token))
        jobbed = self.job.add(self.proc)
        # the command line has no secret in it (the token is in the environment), still only its shape is logged
        self.log(f"phone link: ngrok pid {self.proc.pid} started{' (job object)' if jobbed else ''}: "
                 f"ngrok http --{self.flag}=… {self.port}")
        g = self.gen
        threading.Thread(target=self._read, args=(self.proc, g), daemon=True, name="phone-link-ngrok").start()
        threading.Thread(target=self._poll_api, args=(g,), daemon=True, name="phone-link-ngrok-api").start()
        return self.proc.pid

    def _found(self, url, how):
        if self.url:
            return
        self.url = url.rstrip("/")
        self.log(f"phone link: ngrok tunnel up ({how}): {self.url}")
        self.on_url(self.url)

    def _poll_api(self, g):
        t_end = time.time() + 120
        while g == self.gen and not self.stopping and not self.url and time.time() < t_end:
            if self.web_addr:
                u = api_tunnels(self.web_addr, self.domain, 2.0)
                if u and g == self.gen:
                    return self._found(u, "local API")
            time.sleep(0.7)

    def _read(self, p, g):
        flag_retry = False
        try:
            for raw in iter(p.stdout.readline, b""):
                line = scrub(raw.decode("utf-8", "replace").rstrip(), self.token)
                self.lines = (self.lines + [line])[-60:]
                ev = parse_line(line)
                if ev.get("web_addr"):
                    self.web_addr = ev["web_addr"]
                if ev.get("url") and ev["url"][8:].split("/", 1)[0].lower() == self.domain.lower():
                    self._found(ev["url"], "log")
                if ev.get("flag_error") and self.flag == "url":
                    flag_retry = True
                elif ev.get("net"):
                    self.net_seen += 1
                elif ev.get("err") and self.err is None and not self.url:
                    kind, msg = classify_error(ev.get("code", ""), ev["err"])
                    if kind == "network":
                        self.net_seen += 1             # the agent keeps retrying; the caller's wait decides
                    elif ev.get("code") or kind != "other" or ev.get("lvl") == "crit":
                        self.err = (kind, msg, ev.get("code", ""))
                        self.log(f"phone link: ngrok error {ev.get('code') or kind}: {scrub(ev['err'], self.token)[:200]!r}")
                        self.on_error(kind, msg, ev.get("code", ""))
        except Exception:
            pass
        code = p.wait()
        if g != self.gen:
            return
        if flag_retry and not self.stopping:
            self.log("phone link: this ngrok.exe has no --url flag, starting it again with --domain")
            self.flag = "domain"
            try:
                self.start()
            except Exception as e:
                self.on_error("other", f"ngrok didn't start: {e}", "")
            return
        if not self.stopping:
            self.log(f"phone link: ngrok exited by itself (code {code})")
            self.on_exit(code, list(self.lines[-8:]))

    def alive(self):
        return bool(self.proc) and self.proc.poll() is None

    def stop(self, wait=5.0):
        self.stopping = True
        self.gen += 1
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
            self.log(f"phone link: ngrok pid {p.pid} stopped (exit {p.poll()})")
        self.proc = None
