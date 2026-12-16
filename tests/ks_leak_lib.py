"""v1.0.39 kill-switch leak check helpers, shared by tests/killswitch_e2e.py, tests/vpn_fallback_e2e.py (K section) and
tests/recovery_e2e.py (S10).

LeakLab = one local "internet" on THIS PC's own non-loopback IPv4 (Chrome always sends 127.0.0.1 / localhost DIRECT,
whatever the proxy says, so a loopback echo server could never show a leak):
  echo   http://<ip>:<echo>/...   logs every request with the X-Via header the test proxies add (none = DIRECT = leak)
  proxyA "Browsec" stand-in   plain HTTP GET (tagged X-Via: A) + CONNECT (to the real internet, through the upstream proxy
         in HBM_KS_UPSTREAM when the machine needs one, else direct); mode 'down' = every request 502 ("no internet")
  proxyB "hide.me" stand-in   same, tagged X-Via: B
  leak page  http://<ip>:<echo>/leakpage  polls /leak?n=<i> every 150 ms; a /leak request that reaches the echo server
         without X-Via went DIRECT from the profile = a real-IP leak.
usage: lab = LeakLab(log_path); lab.start(); lab.mode('A', 'down'); lab.leaks(t0, t1) -> [direct /leak requests]"""
import base64
import http.server
import json
import os
import select
import socket
import socketserver
import threading
import time
import urllib.parse


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return socket.gethostbyname(socket.gethostname())
    finally:
        s.close()


LEAK_PAGE = b"""<!doctype html><html><head><title>HBM leak probe</title></head><body>leak probe
<script>let n = 0; setInterval(() => { n++; fetch('/leak?n=' + n + '&t=' + Date.now(), {cache: 'no-store', mode: 'no-cors'}).catch(() => {}); }, 150);</script>
</body></html>"""


class _TS(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class LeakLab:
    def __init__(self, log_path, ip=None, ports=(48331, 48332, 48333), upstream=None):
        self.ip = ip or lan_ip()
        self.echo_port, self.pa, self.pb = ports
        self.log_path = log_path
        self.modes = {"A": "normal", "B": "normal"}
        self.upstream = upstream if upstream is not None else (os.environ.get("HBM_KS_UPSTREAM") or "")
        self.lock = threading.Lock()
        self.servers = []
        self.conns = {"A": set(), "B": set()}     # open client connections per proxy: cut when it goes 'down'


    # ----- log -----
    def w(self, **o):
        o["t"] = time.time()
        with self.lock, open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(o) + "\n")

    def rows(self):
        try:
            return [json.loads(l) for l in open(self.log_path, encoding="utf-8") if l.strip()]
        except OSError:
            return []

    def leak_rows(self, t0=0, t1=1e12):
        return [r for r in self.rows() if r.get("srv") == "echo" and r.get("path", "").startswith("/leak") and t0 <= r["t"] <= t1]

    def leaks(self, t0=0, t1=1e12):
        """/leak requests that arrived WITHOUT a test proxy in between = DIRECT from the profile (real IP)."""
        return [r for r in self.leak_rows(t0, t1) if not r.get("via")]

    def url(self, path="/leakpage"):
        return f"http://{self.ip}:{self.echo_port}{path}"

    def mode(self, which, m):
        self.modes[which] = m
        if m == "down":
            # like a dead VPN server: every open tunnel / keep-alive connection through it is cut too
            for c in list(self.conns.get(which) or ()):
                try:
                    c.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            self.conns[which] = set()
        self.w(srv="ctl", what=f"{which}={m}")

    # ----- servers -----
    def start(self):
        lab = self

        class Echo(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                lab.w(srv="echo", path=self.path, via=self.headers.get("X-Via", ""))
                body = LEAK_PAGE if self.path.startswith("/leakpage") else (b"ok " + (self.headers.get("X-Via") or "DIRECT").encode())
                self.send_response(200)
                self.send_header("Content-Type", "text/html" if self.path.startswith("/leakpage") else "text/plain")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        def proxy(tag):
            class Px(http.server.BaseHTTPRequestHandler):
                def setup(self):
                    super().setup()
                    lab.conns[tag].add(self.connection)

                def finish(self):
                    try:
                        super().finish()
                    finally:
                        lab.conns[tag].discard(self.connection)

                def _down(self):
                    if lab.modes[tag] == "down":
                        lab.w(srv="proxy" + tag, down=True, target=self.path)
                        self.send_response(502)
                        self.send_header("Content-Length", "0")
                        self.send_header("Connection", "close")
                        self.end_headers()
                        return True
                    return False

                def do_GET(self):
                    if self._down():
                        return
                    lab.w(srv="proxy" + tag, target=self.path)
                    u = urllib.parse.urlsplit(self.path)
                    try:
                        s = socket.create_connection((u.hostname, u.port or 80), timeout=8)
                        path = u.path + ("?" + u.query if u.query else "")
                        hdr = "".join(f"{k}: {v}\r\n" for k, v in self.headers.items() if k.lower() not in ("proxy-connection", "connection"))
                        s.sendall(f"GET {path} HTTP/1.1\r\n{hdr}X-Via: {tag}\r\nConnection: close\r\n\r\n".encode("latin1"))
                        data = b""
                        while True:
                            d = s.recv(65536)
                            if not d:
                                break
                            data += d
                        s.close()
                        self.wfile.write(data)
                        self.close_connection = True
                    except Exception:
                        self.send_response(502)
                        self.send_header("Content-Length", "0")
                        self.end_headers()

                def do_CONNECT(self):
                    if self._down():
                        return
                    lab.w(srv="proxy" + tag, target="CONNECT " + self.path)
                    host, port = self.path.rsplit(":", 1)
                    try:
                        if lab.upstream:
                            up = urllib.parse.urlsplit(lab.upstream)
                            s = socket.create_connection((up.hostname, up.port or 80), timeout=10)
                            auth = ""
                            if up.username:
                                cred = urllib.parse.unquote(up.username) + ":" + urllib.parse.unquote(up.password or "")
                                auth = "Proxy-Authorization: Basic " + base64.b64encode(cred.encode()).decode() + "\r\n"
                            s.sendall(f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n{auth}\r\n".encode())
                            resp = b""
                            while b"\r\n\r\n" not in resp:
                                d = s.recv(4096)
                                if not d:
                                    break
                                resp += d
                            if b" 200" not in resp.split(b"\r\n", 1)[0]:
                                raise OSError("upstream refused")
                        else:
                            s = socket.create_connection((host, int(port)), timeout=10)
                        self.send_response(200, "Connection established")
                        self.end_headers()
                        c = self.connection
                        socks = [c, s]
                        while True:
                            r, _, x = select.select(socks, [], socks, 30)
                            if x or not r:
                                break
                            done = False
                            for a in r:
                                d = a.recv(65536)
                                if not d:
                                    done = True
                                    break
                                (s if a is c else c).sendall(d)
                            if done:
                                break
                        s.close()
                    except Exception:
                        try:
                            self.send_response(502)
                            self.end_headers()
                        except Exception:
                            pass
                    self.close_connection = True

                def log_message(self, *a):
                    pass
            return Px

        for port, h in ((self.echo_port, Echo), (self.pa, proxy("A")), (self.pb, proxy("B"))):
            srv = _TS((self.ip, port), h)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            self.servers.append(srv)
        return self

    def stop(self):
        for s in self.servers:
            try:
                s.shutdown()
            except Exception:
                pass
