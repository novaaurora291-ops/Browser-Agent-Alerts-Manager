"""v1.0.35 test proxy for tests/vpn_auth_e2e.py: needs Basic proxy auth like Browsec's servers. CONNECT only. Logs every request.
Modes (GET http://127.0.0.1:CTRL/mode?m=...): normal | rechallenge (first request on each new connection gets 407
even with credentials -> forces Chrome to ask onAuthRequired again, models rotating tokens) | down (every request 502) |
nohark (v1.0.38: only hark.com gets 502 - "Hark unreachable" with a working VPN).
v1.0.36: 4th argument "noauth" = no proxy password (the stand-in for hide.me's servers in tests/vpn_fallback_e2e.py)."""
import asyncio, base64, sys, time, json
from aiohttp import web
PORT = int(sys.argv[1]); CTRL = int(sys.argv[2]); LOG = sys.argv[3]
NOAUTH = len(sys.argv) > 4 and sys.argv[4] == "noauth"   # v1.0.36: a proxy without a password (like hide.me's SOCKS5 servers)
GOOD = "Basic " + base64.b64encode(b"hbmtest:secret").decode()
MODE = {"m": "normal"}
CONNS = set()
def log(**k):
    k["t"] = round(time.time(), 3); k["mode"] = MODE["m"]
    with open(LOG, "a", encoding="utf-8") as f: f.write(json.dumps(k) + "\n")
async def pipe(r, w):
    try:
        while True:
            d = await r.read(65536)
            if not d: break
            w.write(d); await w.drain()
    except Exception: pass
    finally:
        try: w.close()
        except Exception: pass
async def handle(r, w):
    first = True
    CONNS.add(w)
    try:
        while True:
            head = await r.readuntil(b"\r\n\r\n")
            lines = head.decode("latin1").split("\r\n")
            method, target, _ = lines[0].split(" ", 2)
            hdr = {}
            for l in lines[1:]:
                if ":" in l: a, b = l.split(":", 1); hdr[a.strip().lower()] = b.strip()
            auth = hdr.get("proxy-authorization", "")
            ok = NOAUTH or (auth == GOOD and not (MODE["m"] == "rechallenge" and first))
            first = False
            log(method=method, target=target, auth=bool(auth), ok=ok and MODE["m"] != "down")
            # v1.0.38 recovery e2e: "nohark" = hark.com does not load through this proxy, everything else does: the tunnel
            # is accepted and cut at once (a 502 lets Chrome retry hark.com DIRECT, seen in the e2e)
            if MODE["m"] == "nohark" and "hark.com" in target and method == "CONNECT":
                w.write(b"HTTP/1.1 200 Connection established\r\n\r\n"); await w.drain(); w.close(); return
            if MODE["m"] == "down":
                w.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"); await w.drain(); w.close(); return
            if not ok:
                w.write(b'HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: Basic realm="HbmTest"\r\nContent-Length: 0\r\n\r\n'); await w.drain()
                continue
            if method == "CONNECT":
                h, p = target.rsplit(":", 1)
                ur, uw = await asyncio.open_connection(h, int(p))
                w.write(b"HTTP/1.1 200 Connection established\r\n\r\n"); await w.drain()
                await asyncio.gather(pipe(r, uw), pipe(ur, w)); return
            else:
                w.write(b"HTTP/1.1 501 Not Implemented\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"); await w.drain(); w.close(); return
    except Exception:
        try: w.close()
        except Exception: pass
async def mode(req):
    MODE["m"] = req.query.get("m", "normal")
    for w in list(CONNS):          # drop every open tunnel: the next request must open (and authenticate) a new one
        try: w.close()
        except Exception: pass
    CONNS.clear(); log(method="MODE", target=MODE["m"], auth=False, ok=True); return web.Response(text=MODE["m"])
async def result(req):
    body = await req.text()
    with open(LOG.replace(".jsonl", "_results.jsonl"), "a", encoding="utf-8") as f: f.write(body + "\n")
    return web.Response(text="ok", headers={"Access-Control-Allow-Origin": "*"})
async def main():
    srv = await asyncio.start_server(handle, "127.0.0.1", PORT)
    app = web.Application(); app.router.add_get("/mode", mode); app.router.add_post("/r", result)
    run = web.AppRunner(app); await run.setup(); await web.TCPSite(run, "127.0.0.1", CTRL).start()
    async with srv: await srv.serve_forever()
asyncio.run(main())
