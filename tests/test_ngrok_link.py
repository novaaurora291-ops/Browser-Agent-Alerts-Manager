"""v1.0.29 Fixed phone link (ngrok) unit tests: settings values (domain, link types, defaults), the authtoken in
Windows Credential Manager (isolated keyring service), masked, never logged, never on the command line, scrubbed from
ngrok's lines; the ngrok command + our own agent config; parsing REAL ngrok 3.39 output (captured from ngrok.exe with
a fake token: ERR_NGROK_105 / 4018, logfmt + json + ERROR: lines, --domain deprecation); error classification
(token, 334 domain already online, 313/319/320 not your domain, 108, no internet, too old); the local API
/api/tunnels; download_ngrok from a local zip server; the phone server's public /healthz and the /api/update routes
(auth, confirm). No real ngrok account. usage: python tests/test_ngrok_link.py [code_root]"""
import http.client
import http.server
import io
import json
import os
import sys
import tempfile
import threading
import zipfile

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="hbm_ngrok_ut_")
os.environ["APPDATA"] = os.path.join(TMP, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(TMP, "Local")
os.environ["HBM_KEYRING_SERVICE"] = "HBM29_UNIT_TEST_ngrok"
os.environ.pop("HBM_NGROK_EXE", None)
sys.path.insert(0, ROOT)
from hark_manager import config, ngrok_link as ng, phone_link as pl     # noqa: E402

R = []


def check(name, ok, info=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"), flush=True)


TOKEN = "2fakeTOKENabcdefghijklmnopqrstuv_0123456789ABCDEFG"

# ---------- settings ----------
check("config uses the isolated keyring service (never the live HarkBrowserManager one)",
      config.KEYRING_SERVICE == "HBM29_UNIT_TEST_ngrok", config.KEYRING_SERVICE)
check("defaults: phone_link_type quick, ngrok_domain empty, update_check on",
      config.DEFAULTS.get("phone_link_type") == "quick" and config.DEFAULTS.get("ngrok_domain") == "" and config.DEFAULTS.get("update_check") is True)
check("link types: Quick link (changes on restart) first, Fixed link (ngrok)",
      ng.LINK_TYPES == [("quick", "Quick link (changes on restart)"), ("ngrok", "Fixed link (ngrok)")])
cases = {"xyz.ngrok-free.app": "xyz.ngrok-free.app", "https://Xyz-12.ngrok-free.app/": "xyz-12.ngrok-free.app",
         "  http://abc.ngrok.app/path?x=1 ": "abc.ngrok.app", "my-dev.ngrok-free.dev": "my-dev.ngrok-free.dev",
         "": "", "not a domain": "", "localhost": "", "xyz.ngrok-free.app:443": "", "-bad.ngrok-free.app": "", "a..b.app": ""}
got = {k: ng.normalize_domain(k) for k in cases}
check("normalize_domain: pasted URLs cleaned, junk refused", got == cases, got)

# ---------- token: masked, Credential Manager, never logged ----------
m = ng.mask_authtoken(TOKEN)
check("mask: only first 4 + last 4 visible", m == "2fak" + "•" * 8 + "DEFG" and TOKEN[4:-4] not in m, m)
check("mask: short token fully hidden, none = ''", ng.mask_authtoken("abc123") == "•" * 8 and ng.mask_authtoken("") == "")
check("valid_authtoken", ng.valid_authtoken(TOKEN) and not ng.valid_authtoken("short") and not ng.valid_authtoken("has space in it 1234567890")
      and not ng.valid_authtoken(""))
logged = []
try:
    ng.set_token(TOKEN, lambda s: logged.append(s))
    back = ng.get_token()
    import keyring
    raw = keyring.get_password("HBM29_UNIT_TEST_ngrok", ng.TOKEN_KEY)
    check("token saved in Windows Credential Manager (test service) and read back", back == TOKEN and raw == TOKEN, (back[:4], raw and raw[:4]))
    check("the save log line has the length, never the token", logged and TOKEN not in " ".join(logged) and "chars" in logged[0], logged)
    ng.set_token("", lambda s: logged.append(s))
    check("empty token removes it from Credential Manager", ng.get_token() == "" and keyring.get_password("HBM29_UNIT_TEST_ngrok", ng.TOKEN_KEY) is None)
except Exception as e:
    check("Credential Manager round trip", False, repr(e))
check("scrub: token replaced in an ngrok line", TOKEN not in ng.scrub(f"Your authtoken: {TOKEN} bad", TOKEN)
      and "[authtoken]" in ng.scrub(f"Your authtoken: {TOKEN}", TOKEN))
check("scrub: an authtoken-shaped value after 'authtoken' is hidden even with no token known",
      "abcdefghijklmnopqrstuvwxyz123" not in ng.scrub("authtoken=abcdefghijklmnopqrstuvwxyz123"))

# ---------- command + config ----------
cmd = ng.ngrok_command(r"C:\t\ngrok.exe", "xyz.ngrok-free.app", 51234, r"C:\c\hbm-ngrok.yml")
check("command: ngrok http --url=https://<domain> <port> + logfmt on stdout + our config",
      cmd == [r"C:\t\ngrok.exe", "http", "--url=https://xyz.ngrok-free.app", "51234", "--log=stdout", "--log-format=logfmt",
              r"--config=C:\c\hbm-ngrok.yml"], cmd)
cmd2 = ng.ngrok_command("ngrok.exe", "xyz.ngrok-free.app", 80, flag="domain")
check("older agents: --domain=<domain>", "--domain=xyz.ngrok-free.app" in cmd2 and not any(a.startswith("--url") for a in cmd2), cmd2)
check("the token is never on the command line", not any(TOKEN in a for a in cmd + cmd2))
env = ng.ngrok_env(TOKEN, {"PATH": "x"})
check("the token goes in NGROK_AUTHTOKEN (environment)", env == {"PATH": "x", "NGROK_AUTHTOKEN": TOKEN})
cfgp = ng.write_config(os.path.join(TMP, "ng", "hbm-ngrok.yml"), 47999)
txt = open(cfgp, encoding="utf-8").read()
check("our agent config: version 3, inspector on 127.0.0.1:<port>, no update check, no token",
      'version: "3"' in txt and "web_addr: 127.0.0.1:47999" in txt and "update_check: false" in txt and "authtoken" not in txt, txt)
p = ng.free_port()
check("free_port gives a usable port", 1024 < p < 65536)

# ---------- parsing REAL ngrok 3.39.14 output (fake token, captured on the tunnel PC 2026-12-13) ----------
L105 = ('t=2026-12-13T20:28:11+0500 lvl=eror msg="failed to reconnect session" obj=tunnels.session err="authentication failed: '
        'The authtoken you specified does not look like a proper ngrok authtoken.\\nInstructions to install your authtoken are '
        'on your ngrok dashboard:\\nhttps://dashboard.ngrok.com/get-started/your-authtoken\\r\\n\\r\\nERR_NGROK_105\\r\\n"')
J4018 = ('{"t":"2026-12-13T20:28:20+0500","lvl":"eror","msg":"failed to reconnect session","obj":"tunnels.session","err":'
         '"authentication failed: This ngrok session is not authenticated. ngrok requires an account and a valid credential to '
         'start a session.\\n\\nSign up for an account: https://dashboard.ngrok.com/signup\\nGet your credential: '
         'https://dashboard.ngrok.com/get-started/your-authtoken\\r\\n\\r\\nERR_NGROK_4018\\r\\n"}')
WEB = 't=2026-12-13T20:28:11+0500 lvl=info msg="starting web service" obj=web addr=127.0.0.1:47999 allow_hosts=[]'
UP = ('t=2026-12-13T20:28:12+0500 lvl=info msg="started tunnel" obj=tunnels name=command_line addr=http://localhost:51234 '
      'url=https://xyz.ngrok-free.app')
DEP = 't=2026-12-13T20:28:30+0500 lvl=info msg="command usage" msg="Flag --domain has been deprecated, use --url instead"'
e = ng.parse_line(L105)
check("real logfmt ERR_NGROK_105 line -> error + code", e.get("code") == "ERR_NGROK_105" and "authentication failed" in e.get("err", ""), e)
e = ng.parse_line(J4018)
check("real json ERR_NGROK_4018 line -> error + code", e.get("code") == "ERR_NGROK_4018" and e.get("lvl") == "eror", e)
e = ng.parse_line("ERROR:  authentication failed: The authtoken you specified does not look like a proper ngrok authtoken.")
check("real 'ERROR:' stderr line -> error", "authentication failed" in e.get("err", ""), e)
check("real 'ERROR:  ERR_NGROK_105' line -> code", ng.parse_line("ERROR:  ERR_NGROK_105").get("code") == "ERR_NGROK_105")
check("starting web service -> inspector address", ng.parse_line(WEB).get("web_addr") == "127.0.0.1:47999")
check("started tunnel -> the https URL", ng.parse_line(UP).get("url") == "https://xyz.ngrok-free.app")
check("--domain deprecation note is not an error", not ng.parse_line(DEP).get("err"), ng.parse_line(DEP))
check("unknown flag: --url -> fall back to --domain", ng.parse_line("ERROR:  unknown flag: --url").get("flag_error") is True)
NET = ('t=x lvl=eror msg="failed to reconnect session" obj=tunnels.session err="failed to dial ngrok server with address '
       '\\"connect.ngrok-agent.com:443\\": dial tcp: lookup connect.ngrok-agent.com: no such host"')
k, msg = ng.classify_error(ng.parse_line(NET).get("code", ""), ng.parse_line(NET).get("err", ""))
check("no internet (dial / no such host) -> network", k == "network" and "internet" in msg, (k, msg))
check("info lines give nothing", ng.parse_line('t=x lvl=info msg="FIPS 140 mode" enabled=false') == {"lvl": "info"})

# ---------- error classification ----------
want = {"ERR_NGROK_105": "token", "ERR_NGROK_107": "token", "ERR_NGROK_4018": "token", "ERR_NGROK_334": "domain_in_use",
        "ERR_NGROK_313": "domain_not_yours", "ERR_NGROK_319": "domain_not_yours", "ERR_NGROK_320": "domain_not_yours",
        "ERR_NGROK_108": "sessions", "ERR_NGROK_121": "old_agent"}
got = {c: ng.classify_error(c, "x")[0] for c in want}
check("classify: token / 334 / not-your-domain / 108 / too old", got == want, got)
k, msg = ng.classify_error("ERR_NGROK_334", "failed to start tunnel: The endpoint 'https://xyz.ngrok-free.app' is already online.")
check("334 message: already online somewhere else + use the Quick link", k == "domain_in_use" and "already online" in msg and "Quick link" in msg, msg)
k, msg = ng.classify_error("ERR_NGROK_105", "authentication failed")
check("token message points at dashboard.ngrok.com › Your Authtoken", "Your Authtoken" in msg and "Settings" in msg, msg)
k, msg = ng.classify_error("ERR_NGROK_320", "")
check("domain message points at dashboard.ngrok.com › Domains", "Domains" in msg, msg)
k, msg = ng.classify_error("", "something odd happened")
check("unknown error -> 'other' with its text", k == "other" and "something odd" in msg, msg)
check("every message is English (no Roman Urdu words)", not any(w in " ".join(ng.classify_error(c, "x")[1] for c in want).lower().split()
                                                               for w in ("karein", "nahi", "hai", "mein", "ka")))

# ---------- local API ----------
api = {"tunnels": [{"name": "command_line", "public_url": "https://xyz.ngrok-free.app", "proto": "https",
                    "config": {"addr": "http://localhost:51234"}}], "uri": "/api/tunnels"}
check("api /api/tunnels -> our domain's URL", ng.parse_api_tunnels(json.dumps(api), "xyz.ngrok-free.app") == "https://xyz.ngrok-free.app")
check("api: another domain / empty / junk -> ''", ng.parse_api_tunnels(json.dumps(api), "other.ngrok-free.app") == ""
      and ng.parse_api_tunnels('{"tunnels":[]}', "xyz.ngrok-free.app") == "" and ng.parse_api_tunnels("<html>", "x.app") == "")


class API(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/api/tunnels":
            b = json.dumps(api).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        elif self.path.startswith("/zip"):
            b = ZIPS[self.path]
            self.send_response(200)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        else:
            self.send_response(404)
            self.end_headers()


def mkzip(name, data):
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w") as z:
        z.writestr(name, data)
    return bio.getvalue()


FAKE = b"MZ" + os.urandom(1_200_000)
ZIPS = {"/zip/ok": mkzip("ngrok.exe", FAKE), "/zip/noexe": mkzip("readme.txt", b"x"), "/zip/notpe": mkzip("ngrok.exe", b"x" * 1_200_000),
        "/zip/notzip": b"<html>not a zip</html>"}
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), API)
threading.Thread(target=srv.serve_forever, daemon=True).start()
port = srv.server_address[1]
check("api_tunnels() reads a running agent's local API", ng.api_tunnels(f"127.0.0.1:{port}", "xyz.ngrok-free.app") == "https://xyz.ngrok-free.app")

# ---------- download ----------
tool = os.path.join(TMP, "tool")
prog = []
exe = ng.download_ngrok(tool, os.path.join(TMP, "Local"), lambda d, t: prog.append((d, t)), url=f"http://127.0.0.1:{port}/zip/ok")
check("download_ngrok: zip unpacked to TOOL_DIR\\ngrok.exe, progress reported", exe == os.path.join(tool, "ngrok.exe")
      and open(exe, "rb").read() == FAKE and prog and prog[-1][0] == len(ZIPS["/zip/ok"]), (exe, prog[-1:]))
check("find_ngrok finds it next to the Manager", ng.find_ngrok(tool, os.path.join(TMP, "Local")) == exe)
check("no leftover .part files", not [f for f in os.listdir(tool) if f.endswith(".part")], os.listdir(tool))
for bad, why in (("noexe", "not in the download"), ("notpe", "not a Windows program"), ("notzip", "not a zip")):
    try:
        ng.download_ngrok(os.path.join(TMP, "t_" + bad), os.path.join(TMP, "Local"), url=f"http://127.0.0.1:{port}/zip/{bad}")
        check(f"download refuses {bad}", False, "no error")
    except Exception as e:
        check(f"download refuses {bad} ({why})", why in str(e) and not os.path.exists(os.path.join(TMP, "t_" + bad, "ngrok.exe")), str(e))
os.environ["HBM_NGROK_EXE"] = exe
check("HBM_NGROK_EXE (tests only) overrides the search", ng.find_ngrok("", "") == exe)
os.environ.pop("HBM_NGROK_EXE")
check("the official download URL (ngrok.com/download, Windows amd64 zip)", ng.NGROK_DOWNLOAD.startswith("https://bin.equinox.io/")
      and ng.NGROK_DOWNLOAD.endswith("ngrok-v3-stable-windows-amd64.zip"))

# ---------- phone server: /healthz + /api/update routes ----------
class Backend:
    def __init__(self):
        self.started = []

    def tiles(self):
        return {"ok": True, "tiles": []}

    def update_info(self):
        return {"state": "idle", "available": True, "latest": "1.0.30-getnote", "current": "1.0.29-getnote"}

    def update_check(self):
        return {"ok": True, "msg": "Checking GitHub…"}

    def update_start(self, v):
        self.started.append(v)
        return {"ok": True, "msg": "Updating to v" + v}


store = pl.PhoneStore(os.path.join(TMP, "phone_link.json"))
be = Backend()
ps = pl.PhoneServer(be, store, os.path.join(ROOT, "hark_manager", "phone_web"))
sp = ps.start(0)


def req(method, path, body=None, cookie="", hdr=True):
    c = http.client.HTTPConnection("127.0.0.1", sp, timeout=10)
    h = {"Content-Type": "application/json"}
    if hdr:
        h["X-HBM-Phone"] = "1"
        h["ngrok-skip-browser-warning"] = "1"
    if cookie:
        h["Cookie"] = cookie
    c.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=h)
    r = c.getresponse()
    data = r.read()
    out = (r.status, data, r.getheader("Set-Cookie") or "")
    c.close()
    return out


st, data, _ = req("GET", "/healthz", hdr=False)
j = json.loads(data)
check("/healthz is public and answers this server's id (no data)", st == 200 and j == {"ok": True, "app": "hbm", "id": ps.sid}, j)
check("server ids are random per start", len(ps.sid) == 16 and pl.PhoneServer(be, store, "").sid != ps.sid)
for m_, pth in (("GET", "/api/update"), ("POST", "/api/update/check"), ("POST", "/api/update/start")):
    st, data, _ = req(m_, pth, {} if m_ == "POST" else None)
    check(f"{m_} {pth} without the PIN session: 401", st == 401, (st, data[:80]))
st, data, ck = req("POST", "/api/login", {"pin": store.pin})
cookie = ck.split(";")[0]
check("login with the PIN (ngrok header accepted)", st == 200 and cookie.startswith("hbm_phone="), (st, data))
st, data, _ = req("GET", "/api/update", cookie=cookie)
check("GET /api/update -> the update info", st == 200 and json.loads(data)["latest"] == "1.0.30-getnote", data)
st, data, _ = req("POST", "/api/update/start", {"version": "1.0.30-getnote"}, cookie=cookie)
check("POST /api/update/start without confirm: refused (400), nothing started", st == 400 and not be.started, (st, data))
st, data, _ = req("POST", "/api/update/start", {"confirm": True, "version": "1.0.30-getnote"}, cookie=cookie, hdr=False)
check("POST /api/update/start without the X-HBM-Phone header: 403", st == 403 and not be.started, (st, data))
st, data, _ = req("POST", "/api/update/start", {"confirm": True, "version": "1.0.30-getnote"}, cookie=cookie)
check("POST /api/update/start confirmed -> backend.update_start(version)", st == 200 and be.started == ["1.0.30-getnote"], (st, data))
st, data, _ = req("POST", "/api/update/check", {}, cookie=cookie)
check("POST /api/update/check -> backend.update_check()", st == 200 and json.loads(data).get("ok"), data)
ps.stop()
srv.shutdown()

# ---------- phone page + service worker send the skip-warning header ----------
html = open(os.path.join(ROOT, "hark_manager", "phone_web", "index.html"), encoding="utf-8").read()
sw = open(os.path.join(ROOT, "hark_manager", "phone_web", "sw.js"), encoding="utf-8").read()
check("phone page: one header set (X-HBM-Phone + ngrok-skip-browser-warning) used by api(), the stream and the upload",
      'const HDR = { "X-HBM-Phone": "1", "ngrok-skip-browser-warning": "1" }' in html and "headers: HDR" in html
      and 'x.setRequestHeader("ngrok-skip-browser-warning", "1")' in html and "Object.assign({}, HDR" in html)
check("service worker: page loads + own files fetched with ngrok-skip-browser-warning",
      '"ngrok-skip-browser-warning": "1"' in sw and 'req.mode === "navigate"' in sw)
check("phone page: update banner + Update now + confirm + progress steps",
      "New update available: v" in html and "⬆ Update now" in html and "confirm(t)" in html and "Updating… " in html
      and "<li>Pull</li><li>Install</li><li>Build</li><li>Restart</li>" in html and "location.reload()" in html)
ui = open(os.path.join(ROOT, "hark_manager", "ui", "phone_ui.py"), encoding="utf-8").read()
check("Settings > Phone Link: Link type, authtoken (password field, masked placeholder), static domain, first-visit note",
      "Link type" in ui and "QLineEdit.Password" in ui and "Saved: {m}" in ui and "Static domain" in ui
      and "Visit Site" in ui and "Use Quick link instead" in ui)

print(f"SUMMARY {sum(R)} PASS / {len(R) - sum(R)} FAIL")
sys.exit(0 if all(R) else 1)
