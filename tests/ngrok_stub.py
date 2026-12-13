"""A FAKE ngrok agent for the v1.0.29 fixed-link tests (no ngrok account needed). Built into ngrok.exe with PyInstaller by
the e2e harness, so the Manager runs it exactly like the real agent: `ngrok http --url=https://<domain> <port>
--log=stdout --log-format=logfmt --config=<file>`, token in NGROK_AUTHTOKEN.

It prints the real agent's log lines (format captured from ngrok 3.39.14), serves the local inspector API
(GET http://<web_addr from --config, default 127.0.0.1:4040>/api/tunnels), and stands in for the public endpoint on
127.0.0.1:<NGROK_STUB_PUBLIC_PORT>: requests are forwarded to the Manager's phone server (bodies + chunked live
stream passed through), and a browser request without the ngrok-skip-browser-warning header (and without the
"Visit Site" cookie) gets ngrok's free-plan warning page (ERR_NGROK_6024), like the real thing.

NGROK_STUB_MODE: ok | badtoken (ERR_NGROK_105) | inuse (ERR_NGROK_334 every time) | inuse_once (334 on the first start
only, then ok) | offline (keeps failing to dial, never connects) | oldflag (no --url flag, --domain works) | notyours
(ERR_NGROK_320). NGROK_STUB_STATS=<file>: counts of warning pages / proxied requests (JSON)."""
import http.client
import http.server
import json
import os
import re
import sys
import threading
import time

MODE = os.environ.get("NGROK_STUB_MODE", "ok")
STATS = os.environ.get("NGROK_STUB_STATS", "")
PUB = int(os.environ.get("NGROK_STUB_PUBLIC_PORT") or 0)
LOCK = threading.Lock()
COUNTS = {"warning_pages": 0, "proxied": 0, "skip_header": 0, "starts": 0, "cookie_pass": 0}


def ts():
    return time.strftime("%Y-%m-%dT%H:%M:%S+0500")


def out(line):
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def lf(lvl, msg, **kv):
    parts = [f"t={ts()}", f"lvl={lvl}", f'msg="{msg}"']
    for k, v in kv.items():
        v = str(v)
        parts.append(f'{k}="{v}"' if (" " in v or '"' in v or "\\" in v) else f"{k}={v}")
    out(" ".join(parts))


def stat(k, n=1):
    if not STATS:
        return
    with LOCK:
        COUNTS[k] = COUNTS.get(k, 0) + n
        try:
            d = json.load(open(STATS))
        except Exception:
            d = {}
        d[k] = d.get(k, 0) + n
        tmp = STATS + ".tmp"
        json.dump(d, open(tmp, "w"))
        os.replace(tmp, STATS)


def fail(code_line_err, code, exit_code=1):
    esc = code_line_err.replace("\n", "\\n").replace("\r", "\\r")
    lf("eror", "failed to reconnect session", obj="tunnels.session", err=esc)
    lf("eror", "session closing", obj="tunnels.session", err=esc)
    lf("crit", "command failed", err=esc)
    for ln in code_line_err.replace("\r", "").split("\n"):
        sys.stderr.write("ERROR:  " + ln + "\n")
    sys.stderr.write(f"ERROR:  https://ngrok.com/docs/errors/{code.lower()}\nERROR:  \n")
    sys.stderr.flush()
    sys.exit(exit_code)


WARN = """<!DOCTYPE html><html><head><title>ngrok</title></head><body>
<h1>You are about to visit %s</h1><p>This website is served for free through ngrok.com. You should only visit this website
if you trust whoever sent the link to you. (ERR_NGROK_6024)</p>
<button id="visit" onclick="document.cookie='abuse_interstitial=%s; path=/'; location.reload()">Visit Site</button>
</body></html>"""


class Pub(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    target = 0
    host = ""

    def log_message(self, *a):
        pass

    def _proxy(self):
        ua = self.headers.get("User-Agent", "")
        skip = self.headers.get("ngrok-skip-browser-warning") is not None
        ck = "abuse_interstitial=" in (self.headers.get("Cookie") or "")
        if skip:
            stat("skip_header")
        browser = "Mozilla" in ua and "text/html" in (self.headers.get("Accept") or "")
        if browser and not skip and not ck and self.command == "GET":
            stat("warning_pages")
            b = (WARN % (self.host, self.host)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
            return
        if browser and ck and not skip:
            stat("cookie_pass")
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else None
        hdr = {k: v for k, v in self.headers.items() if k.lower() not in ("host", "connection", "content-length", "accept-encoding")}
        hdr["Host"] = f"127.0.0.1:{self.target}"
        try:
            c = http.client.HTTPConnection("127.0.0.1", self.target, timeout=60)
            c.request(self.command, self.path, body=body, headers=hdr)
            r = c.getresponse()
        except Exception:
            b = b"ERR_NGROK_8012: the agent failed to establish a connection to the upstream web service"
            self.send_response(502)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
            return
        stat("proxied")
        chunked = "chunked" in (r.getheader("Transfer-Encoding") or "").lower()
        self.send_response(r.status)
        for k, v in r.getheaders():
            if k.lower() in ("transfer-encoding", "connection", "content-length"):
                continue
            self.send_header(k, v)
        if chunked:
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            self.close_connection = True
            self.end_headers()
            try:
                while True:
                    chunk = r.read1(65536) if hasattr(r, "read1") else r.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(b"%x\r\n" % len(chunk) + chunk + b"\r\n")
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
            except Exception:
                pass
        else:
            data = r.read()
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)
        c.close()

    do_GET = do_POST = do_HEAD = _proxy


def main():
    a = sys.argv[1:]
    if a[:1] == ["version"]:
        out("ngrok version 3.39.14 (stub)")
        return 0
    if a[:1] != ["http"]:
        sys.stderr.write("ERROR:  stub only knows 'ngrok http'\n")
        return 1
    url = next((x.split("=", 1)[1] for x in a if x.startswith("--url=")), "")
    dom = next((x.split("=", 1)[1] for x in a if x.startswith("--domain=")), "")
    cfg = next((x.split("=", 1)[1] for x in a if x.startswith("--config=")), "")
    port = next((x for x in a[1:] if x.isdigit()), "")
    if url and MODE == "oldflag":
        sys.stderr.write("ERROR:  unknown flag: --url\n")
        sys.stderr.flush()
        return 1
    if dom:
        lf("info", "command usage", msg2="Flag --domain has been deprecated, use --url instead")
    host = re.sub(r"^https?://", "", url or dom).strip("/")
    web = "127.0.0.1:4040"
    if cfg:
        lf("info", "open config file", path=cfg, err="<nil>")
        try:
            m = re.search(r"web_addr:\s*(\S+)", open(cfg, encoding="utf-8").read())
            if m:
                web = m.group(1)
        except OSError:
            pass
    lf("info", "FIPS 140 mode", enabled="false")
    tunnels = {"tunnels": [], "uri": "/api/tunnels"}

    class Api(http.server.BaseHTTPRequestHandler):
        def log_message(self, *x):
            pass

        def do_GET(self):
            b = json.dumps(tunnels).encode() if self.path.startswith("/api/tunnels") else b"{}"
            self.send_response(200 if self.path.startswith("/api/") else 404)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
    wh, wp = web.rsplit(":", 1)
    api = http.server.ThreadingHTTPServer((wh, int(wp)), Api)
    threading.Thread(target=api.serve_forever, daemon=True).start()
    lf("info", "starting web service", obj="web", addr=web, allow_hosts="[]")
    stat("starts")
    tok = os.environ.get("NGROK_AUTHTOKEN", "")
    time.sleep(0.4)
    if not tok:
        fail("authentication failed: This ngrok session is not authenticated. ngrok requires an account and a valid credential "
             "to start a session.\n\nSign up for an account: https://dashboard.ngrok.com/signup\nGet your credential: "
             "https://dashboard.ngrok.com/get-started/your-authtoken\r\n\r\nERR_NGROK_4018\r\n", "ERR_NGROK_4018")
    if MODE == "badtoken" or tok.startswith("bad"):
        fail("authentication failed: The authtoken you specified does not look like a proper ngrok authtoken.\n"
             "Instructions to install your authtoken are on your ngrok dashboard:\n"
             "https://dashboard.ngrok.com/get-started/your-authtoken\r\n\r\nERR_NGROK_105\r\n", "ERR_NGROK_105")
    if MODE == "offline":
        while True:
            lf("eror", "failed to reconnect session", obj="tunnels.session",
               err='failed to dial ngrok server with address \\"connect.ngrok-agent.com:443\\": dial tcp: lookup connect.ngrok-agent.com: no such host')
            time.sleep(2)
    lf("info", "client session established", obj="tunnels.session")
    lf("info", "tunnel session started", obj="tunnels.session")
    first = True
    if MODE == "inuse_once" and STATS:
        try:
            first = json.load(open(STATS)).get("starts", 0) <= 1
        except Exception:
            first = True
    if MODE == "inuse" or (MODE == "inuse_once" and first):
        fail(f"failed to start tunnel: The endpoint 'https://{host}' is already online. Either\n1. stop your existing endpoint "
             "first, or\n2. start both endpoints with `--pooling-enabled` to load balance between them.\r\n\r\nERR_NGROK_334\r\n",
             "ERR_NGROK_334")
    if MODE == "notyours":
        fail(f"failed to start tunnel: This domain is reserved for another account. Failed to bind the domain '{host}' to the "
             "account.\r\n\r\nERR_NGROK_320\r\n", "ERR_NGROK_320")
    if PUB:
        Pub.target, Pub.host = int(port), host
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", PUB), Pub)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    tunnels["tunnels"] = [{"name": "command_line", "ID": "stub", "uri": "/api/tunnels/command_line", "public_url": f"https://{host}",
                           "proto": "https", "config": {"addr": f"http://localhost:{port}", "inspect": True}}]
    lf("info", "started tunnel", obj="tunnels", name="command_line", addr=f"http://localhost:{port}", url=f"https://{host}")
    while True:
        time.sleep(1)


if __name__ == "__main__":
    sys.exit(main() or 0)
