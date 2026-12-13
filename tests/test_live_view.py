"""v1.0.28 Phone Link live view, unit tests (no browser, no network beyond 127.0.0.1):
  - bridge /frame and /castwait: refused without the profile's token; a frame is kept; want / cfg only while a phone
    asks; /castwait answers at once when a phone asks (long poll), and with nothing after its timeout
  - phone server /api/stream: refused without the session cookie; records [type][len][payload]: pictures (type 1)
    and states (type 2); a profile that is gone ends the stream with its reason
  - capture choice (PhoneLink._capture): window picture first; minimized -> bridge screenshots when the browser has
    --silent-debugger-extension-api; without it / without a bridge -> the reason, no screenshots asked
  - phone page: stream reader + polling fallback present, 'Tile hidden' only with a reason; launch flag present
usage: python tests/test_live_view.py [code_root]"""
import base64
import http.client
import json
import os
import sys
import tempfile
import threading
import time

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="hbm_live_ut_")
os.environ["APPDATA"] = os.path.join(TMP, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(TMP, "Local")
os.environ["HBM_BRIDGE_PORT"] = "47993"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, ROOT)
R = []


def check(name, ok, info=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"), flush=True)


from hark_manager import bridge as bmod, phone_link as pl     # noqa: E402

# ---------------- bridge /frame + /castwait ----------------
br = bmod.Bridge()
br.set_tokens({"lvA": "tok-A"})
check("bridge on the isolated port", br.start(), br.error)


def bpost(path, body, tag="lvA", tok="tok-A", timeout=30):
    c = http.client.HTTPConnection("127.0.0.1", 47993, timeout=timeout)
    c.request("POST", path, body=json.dumps(body), headers={"Content-Type": "application/json", "X-HBM-Tag": tag, "X-HBM-Auth": tok})
    r = c.getresponse()
    return r.status, json.loads(r.read() or b"{}")


JPG = b"\xff\xd8\xff\xe0" + b"x" * 300
s, j = bpost("/frame", {"jpeg": base64.b64encode(JPG).decode()}, tok="wrong")
check("/frame refused with a wrong token (401), nothing kept", s == 401 and br.cast_frame("lvA") is None, (s, j))
s, j = bpost("/frame", {"jpeg": base64.b64encode(JPG).decode(), "w": 800, "h": 600})
f = br.cast_frame("lvA")
check("/frame with the token: picture kept; want false when no phone asks", s == 200 and j.get("want") is False and f and f["jpeg"] == JPG, (s, j))
br.cast_request("lvA", 5, 62, 820)
s, j = bpost("/frame", {"jpeg": ""})
check("/frame while a phone asks: want true + cfg (fps / quality / width)", j.get("want") is True and j.get("cfg") == {"fps": 5, "q": 62, "w": 820}, j)
with br.lock:
    br.cast_want.clear()
res = {}
th = threading.Thread(target=lambda: res.update(r=bpost("/castwait", {"busy": False}), t=time.time()))
th.start()
time.sleep(0.8)
t_ask = time.time()
br.cast_request("lvA", 4, 52, 700)
th.join(10)
st, jj = res.get("r", (0, {}))
check("/castwait answers at once when a phone asks (long poll)", st == 200 and jj.get("cast") == {"fps": 4, "q": 52, "w": 700}
      and res["t"] - t_ask < 1.5, (st, jj, round(res.get("t", 0) - t_ask, 2)))
s, j = bpost("/castwait", {"busy": False}, tok="nope")
check("/castwait refused without the token", s == 401, (s, j))
with br.lock:
    br.cast_want.clear()
br.queue_command("lvA", {"type": "rescan"})
t0 = time.time()
s, j = bpost("/castwait", {"busy": False, "cmds": True})
check("/castwait (bridge 1.0.31: cmds) hands out a queued command at once", s == 200 and j.get("cast") is None
      and j.get("commands") == [{"type": "rescan"}] and time.time() - t0 < 1.5, (s, j))
# v1.0.30 fix: bridge 1.0.30's castWait never ran the commands it got: it must get none (they wait for /report)
br.queue_command("lvA", {"type": "bot", "on": True})
th = threading.Thread(target=lambda: res.update(r2=bpost("/castwait", {"busy": False}, timeout=40)))
t0 = time.time()
th.start()
th.join(4)
check("/castwait of a 1.0.30 bridge (no cmds flag) does not take a queued command and does not return early for it",
      th.is_alive() and br.commands.get("lvA") == [{"type": "bot", "on": True}], (br.commands.get("lvA"), res.get("r2")))
s, j = bpost("/report", {"tabs": []})
check("... the 'bot' command reaches it with its next /report", s == 200 and {"type": "bot", "on": True} in (j.get("commands") or []), (s, j))
th.join(25)
check("... and its long poll ends with no commands", res.get("r2", (0, {}))[1].get("commands") == [], res.get("r2"))

# ---------------- phone server /api/stream ----------------


class FB:
    def __init__(self):
        self.n = 0

    def tiles(self):
        return {"ok": True, "tiles": []}

    def stream_next(self, t, after, fps, lvl, timeout=2.5):
        if t == "gone":
            return None
        time.sleep(0.05)
        self.n += 1
        if self.n % 5 == 0:
            return {"n": after, "why": "Starting live view…", "src": "starting", "at": 0}
        return {"jpeg": JPG + bytes([self.n % 256]), "n": self.n, "why": "", "src": "window", "at": time.time()}


store = pl.PhoneStore(os.path.join(TMP, "p.json"))
store.set_pin("246810")
srv = pl.PhoneServer(FB(), store, os.path.join(ROOT, "hark_manager", "phone_web"))
srv.tokens.rotate(store.secret)
port = srv.start(0)
c = http.client.HTTPConnection("127.0.0.1", port)
c.request("POST", "/api/login", body=json.dumps({"pin": "246810"}), headers={"Content-Type": "application/json", "X-HBM-Phone": "1"})
r = c.getresponse()
ck = (r.getheader("Set-Cookie") or "").split(";")[0]
r.read()
c = http.client.HTTPConnection("127.0.0.1", port)
c.request("GET", "/api/stream?tile=lvA&fps=5")
r = c.getresponse()
r.read()
check("/api/stream refused without the session cookie (401)", r.status == 401, r.status)


def records(tile, secs):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request("GET", f"/api/stream?tile={tile}&fps=5", headers={"Cookie": ck, "X-HBM-Phone": "1"})
    r = c.getresponse()
    out, t0 = [], time.time()
    try:
        while time.time() - t0 < secs:
            h = r.read(5)
            if len(h) < 5:
                break
            out.append((h[0], r.read(int.from_bytes(h[1:], "big"))))
    except Exception:
        pass
    c.close()
    return r.status, dict(r.getheaders()), out


s, hd, recs = records("lvA", 1.5)
pics = [p for k, p in recs if k == 1]
states = [json.loads(p) for k, p in recs if k == 2]
check("stream: chunked octet-stream, no-store", s == 200 and hd.get("Transfer-Encoding") == "chunked"
      and hd.get("Content-Type") == "application/octet-stream" and "no-store" in hd.get("Cache-Control", ""), hd)
check(f"stream: {len(pics)} pictures (type 1, the exact JPEG bytes) and state records (type 2)",
      len(pics) >= 10 and all(p.startswith(JPG) for p in pics) and states and "lvl" in states[0], (len(pics), states[:2]))
check("stream: a 'starting' state is sent as a state, never as a picture",
      any(st.get("src") == "starting" and st.get("why") for st in states), states[:6])
s, hd, recs = records("gone", 1.0)
check("stream: a profile that is gone ends the stream with its reason",
      recs and recs[-1][0] == 2 and json.loads(recs[-1][1]).get("gone"), recs)
srv.stop()

# ---------------- capture choice ----------------
from PySide6.QtCore import QCoreApplication                    # noqa: E402
app = QCoreApplication.instance() or QCoreApplication([])
from hark_manager import phone_backend as pb                   # noqa: E402


class FakeBridge:
    def __init__(self):
        self.req, self.cmds, self.frame, self.alive = [], [], None, 0

    def cast_request(self, tag, fps, q, w):
        self.req.append((tag, fps, q, w))

    def cast_frame(self, tag):
        return self.frame

    def cast_alive(self, tag):
        return self.alive

    def queue_command(self, tag, cmd):
        self.cmds.append((tag, cmd))


class FakeCtl:
    def __init__(self):
        self.bridge = FakeBridge()
        self.settings = {"phone_link": False}


ctl = FakeCtl()
ph = pb.PhoneLink.__new__(pb.PhoneLink)
ph.ctl, ph._silent, ph._cast_cmd = ctl, {}, {}
info = {"id": "lvA", "hwnd": 0, "bridge": True, "data_dir": r"D:\x\lvA"}
orig_grab, orig_silent = pb.grab_hwnd, pb.PhoneLink._silent_debugger
pb.PhoneLink._silent_debugger = lambda self, d: True
r = ph._capture(info, 5, 1)
check("no window picture, bridge + flag: screenshots asked from the bridge (cast_request + command), 'starting' meanwhile",
      r[1] == "starting" and ctl.bridge.req and ctl.bridge.cmds and ctl.bridge.cmds[0][1]["type"] == "screencast", r)
ctl.bridge.frame, ctl.bridge.alive = {"jpeg": JPG, "t": time.time(), "n": 7}, time.time()
r = ph._capture(info, 5, 1)
check("bridge picture used (source 'bridge', its frame number)", r[0] == JPG and r[1] == "bridge" and r[3] == 7, r)
pb.PhoneLink._silent_debugger = lambda self, d: False
ctl.bridge.req.clear()
r = ph._capture(info, 5, 1)
check("browser without --silent-debugger-extension-api: no screenshots asked, the reason says Stop and Play once",
      r[0] is None and "Stop and Play" in r[2] and not ctl.bridge.req, r)
info2 = dict(info, bridge=False)
r = ph._capture(info2, 5, 1)
check("no bridge connected: the reason says so", r[0] is None and "bridge isn't connected" in r[2], r)
if os.name == "nt":
    import win32gui
    hw = win32gui.GetDesktopWindow()
    pb.grab_hwnd = lambda h, w, q: b"\xff\xd8WIN"
    r = ph._capture(dict(info, hwnd=hw), 5, 0)
    check("a window that paints: its picture (PrintWindow path) comes first", r[0] == b"\xff\xd8WIN" and r[1] == "window", r)
pb.grab_hwnd, pb.PhoneLink._silent_debugger = orig_grab, orig_silent

# ---------------- sources ----------------
page = open(os.path.join(ROOT, "hark_manager", "phone_web", "index.html"), encoding="utf-8").read()
check("phone page: stream reader (fetch + getReader), double-buffered pictures, polling fallback",
      "/api/stream?tile=" in page and "getReader()" in page and "new Image()" in page and "frameNow()" in page, "")
chrome_src = open(os.path.join(ROOT, "hark_manager", "chrome.py"), encoding="utf-8").read()
check("Manager launches profiles with --silent-debugger-extension-api", '"--silent-debugger-extension-api"' in chrome_src)
man = json.load(open(os.path.join(ROOT, "extension", "manifest.json"), encoding="utf-8"))
from hark_manager import core                                   # noqa: E402
check("bridge extension: 'debugger' permission, version = core.EXT_VERSION",
      "debugger" in man["permissions"] and man["version"] == core.EXT_VERSION, (man["version"], core.EXT_VERSION))

# ---------------- v1.0.30: the Manager sends 'bot' again when the bridge reports another flag ----------------
class FakeP:
    directory, tag = "dirA", "lvA"


class FakeCtl:
    def __init__(self):
        self.state, self.bridge, self.want = {}, bmod.Bridge(), True

    def bot_wanted(self, p):
        return self.want

    def bridge_key(self, p):
        return p.tag


fc = FakeCtl()
sb = lambda **kw: core.Controller.sync_bot(fc, FakeP(), **kw)
sent1 = sb()
check("sync_bot: first report -> 'bot' ON queued", sent1 and fc.bridge.commands.get("lvA") == [{"type": "bot", "on": True}])
fc.bridge.commands.clear()
check("sync_bot: bridge 1.0.30 (no 'bot' in its report) -> not resent (as before)", not sb(has=None) and not fc.bridge.commands.get("lvA"))
check("sync_bot: bridge reports OFF within 10 s of the send -> not resent yet", not sb(has=False))
fc.state["dirA"]["bot_sent_t"] -= 11
check("sync_bot: bridge still reports OFF 10 s after the send -> 'bot' ON sent again (a lost command is repaired)",
      sb(has=False) and fc.bridge.commands.get("lvA") == [{"type": "bot", "on": True}])
fc.bridge.commands.clear()
fc.state["dirA"]["bot_sent_t"] -= 11
check("sync_bot: bridge reports ON = wanted -> nothing sent", not sb(has=True) and not fc.bridge.commands.get("lvA"))
sw_js = open(os.path.join(ROOT, "extension", "sw.js"), encoding="utf-8").read()
check("sw.js castWait asks for commands (cmds: true) and runs them; /report carries the real hbm_bot flag",
      'post("/castwait", { busy: !!cast, cmds: true })' in sw_js and "if (r && r.commands && r.commands.length) runCommands(r.commands)" in sw_js
      and "bot: !!((await chrome.storage.local.get(\"hbm_bot\")" in sw_js)
br.stop()
print(f"SUMMARY {sum(R)}/{len(R)} PASS", flush=True)
sys.exit(0 if all(R) else 1)
