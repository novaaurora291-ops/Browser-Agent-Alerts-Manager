"""Phone Link Screens + Control (v1.0.32-phone) unit tests: monitor naming, tap -> pixel mapping (dual monitor,
portrait, negative offsets, 125 / 150 % DPI = physical pixels), SendInput absolute coordinates round trip, input
validation, auth on every new route (no PIN session = 401 / 403 and the backend is never called), the data meter
(session / month, persisted, month rollover), change detection (FrameDiff), the JPEG screen stream (changed frames
only), WebRTC hub refuses a bad offer, and the phone page markup (tabs, Screens, Control, composer, Settings).
No Qt, no real input. usage: python tests/test_phone_screens.py [code_root]"""
import http.client
import json
import os
import sys
import tempfile
import time

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="hbm_phone_scr_ut_")
os.environ["APPDATA"] = os.path.join(TMP, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(TMP, "Local")
sys.path.insert(0, ROOT)
from hark_manager import phone_link as pl          # noqa: E402
from hark_manager import phone_screens as ps       # noqa: E402

R = []


def check(name, ok, info=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"), flush=True)


class Clock:
    def __init__(self, t=1_765_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


# ---------- monitors ----------
raw = [{"left": 2560, "top": -400, "width": 1440, "height": 2560},                    # portrait, right, higher
       {"left": 0, "top": 0, "width": 2560, "height": 1440, "is_primary": True}]      # primary landscape
mons = ps.name_monitors(raw)
check("monitors: primary first = Screen 1 (Landscape), then Screen 2 (Portrait)",
      [(m["id"], m["label"], m["primary"]) for m in mons] == [(1, "Screen 1 (Landscape)", True), (2, "Screen 2 (Portrait)", False)], mons)
left = ps.name_monitors([{"left": -1920, "top": 0, "width": 1920, "height": 1080}, {"left": 0, "top": 0, "width": 2560, "height": 1440, "is_primary": True}])
check("monitors: a monitor LEFT of the primary (negative x) is Screen 2, its x kept", left[1]["x"] == -1920 and left[1]["name"] == "Screen 2", left)
check("monitors: no is_primary flag -> the first is primary", ps.name_monitors([{"left": 0, "top": 0, "width": 800, "height": 600}])[0]["primary"])
check("monitors: zero-size entries dropped", ps.name_monitors([{"left": 0, "top": 0, "width": 0, "height": 0}]) == [])
vr = ps.virtual_rect(mons)
check("virtual desktop around both (0,-400) 4000x2560", vr == (0, -400, 4000, 2560), vr)
check("virtual desktop with a left monitor starts at -1920", ps.virtual_rect(left) == (-1920, 0, 4480, 1440), ps.virtual_rect(left))

# ---------- tap -> pixel ----------
m1, m2 = mons
r1 = (m1["x"], m1["y"], m1["w"], m1["h"])
r2 = (m2["x"], m2["y"], m2["w"], m2["h"])
check("map: centre of Screen 1 -> (1280, 720)", ps.map_point(0.5, 0.5, r1) == (1280, 720), ps.map_point(0.5, 0.5, r1))
check("map: top-left corner -> the monitor's first pixel", ps.map_point(0, 0, r2) == (2560, -400))
check("map: bottom-right corner (1.0) stays ON the monitor (last pixel, not the next monitor)", ps.map_point(1, 1, r1) == (2559, 1439))
check("map: portrait Screen 2, 25 % / 75 % -> (2560+360, -400+1920)", ps.map_point(0.25, 0.75, r2) == (2920, 1520), ps.map_point(0.25, 0.75, r2))
check("map: out-of-range values are clamped to the picture", ps.map_point(-0.3, 1.7, r1) == (0, 1439))
try:
    ps.map_point(float("nan"), 0.5, r1)
    check("map: NaN refused", False)
except ValueError:
    check("map: NaN refused", True)
# DPI: a 150 % monitor 3840x2160 physical: mss reports physical pixels, so the picture's 0.5 is pixel 1920 (not 1280 logical)
hidpi = ps.name_monitors([{"left": 0, "top": 0, "width": 3840, "height": 2160, "is_primary": True}])[0]
check("map: 150 % scaled 4K monitor uses physical pixels (0.5 -> 1920, 1080)",
      ps.map_point(0.5, 0.5, (hidpi["x"], hidpi["y"], hidpi["w"], hidpi["h"])) == (1920, 1080))
# a window's client rect (tile Control): same linear mapping inside the window
check("map: inside a tile window at (100, 200) 800x600, (0.5, 0.25) -> (500, 350)", ps.map_point(0.5, 0.25, (100, 200, 800, 600)) == (500, 350))

# ---------- SendInput absolute coordinates: every pixel round-trips to itself ----------
bad = []
for vrect in (vr, ps.virtual_rect(left), (0, 0, 2560, 1440), (0, 0, 3840, 2160), (-1920, -1080, 5760, 3240)):
    l, t, w, h = vrect
    for px in list(range(l, l + w, max(1, w // 97))) + [l, l + w - 1]:
        for py in (t, t + h // 3, t + h - 1):
            ax, ay = ps.abs_input(px, py, vrect)
            back = ps.from_abs(ax, ay, vrect)
            if back != (px, py) or not (0 <= ax <= 65535 and 0 <= ay <= 65535):
                bad.append((vrect, px, py, ax, ay, back))
check("abs_input: every sampled pixel on 5 desktop layouts lands back on itself (Windows' rounding)", not bad, bad[:5])
check("abs_input: corners stay inside 0..65535", ps.abs_input(0, 0, (0, 0, 2560, 1440))[0] >= 0 and ps.abs_input(2559, 1439, (0, 0, 2560, 1440)) <= (65535, 65535))

# ---------- input validation ----------
V = ps.validate_input
ok1 = V({"action": "click", "target": {"kind": "monitor", "id": 2}, "x": 0.3, "y": 0.9})
check("validate: click on monitor 2", ok1 == {"action": "click", "kind": "monitor", "id": 2, "x": 0.3, "y": 0.9}, ok1)
check("validate: scroll dy clamped to +-15", V({"action": "scroll", "target": {"kind": "tile", "id": "lvA"}, "x": 0.5, "y": 0.5, "dy": 99})["dy"] == 15)
check("validate: type keeps the text", V({"action": "type", "target": {"kind": "monitor", "id": 1}, "text": "héllo\n"})["text"] == "héllo\n")
check("validate: named key + combo", V({"action": "key", "target": {"kind": "monitor", "id": 1}, "key": "Enter"})["key"] == "enter"
      and V({"action": "key", "target": {"kind": "monitor", "id": 1}, "key": "ctrl+v"})["key"] == "ctrl+v")
rej = []
for b in ({"action": "format_c", "target": {"kind": "monitor", "id": 1}}, {"action": "click", "target": {"kind": "window", "id": 1}, "x": 0, "y": 0},
          {"action": "click", "target": {"kind": "monitor", "id": "x"}, "x": 0, "y": 0}, {"action": "click", "target": {"kind": "monitor", "id": 1}},
          {"action": "type", "target": {"kind": "monitor", "id": 1}, "text": ""}, {"action": "type", "target": {"kind": "monitor", "id": 1}, "text": "x" * 2001},
          {"action": "key", "target": {"kind": "monitor", "id": 1}, "key": "win+r"}, {"action": "click", "target": {"kind": "tile", "id": "../x"}, "x": 0, "y": 0},
          "nope"):
    try:
        V(b)
        rej.append(("accepted", b))
    except ValueError:
        pass
check("validate: unknown actions / targets / keys (win+r), bad points, empty or huge text, path-like tile ids refused", not rej, rej)

# ---------- change detection ----------
from PIL import Image, ImageDraw   # noqa: E402
ck = Clock()
fd = ps.FrameDiff(clock=ck)
a = Image.new("RGB", (1280, 720), (240, 240, 240))
check("diff: the first picture is always sent", fd.changed(a))
ck.t += 0.2
check("diff: the same picture again is skipped", not fd.changed(a.copy()))
noisy = a.copy()
noisy.putpixel((10, 10), (238, 240, 241))
ck.t += 0.2
check("diff: tiny noise (JPEG-level) is skipped", not fd.changed(noisy))
b = a.copy()
ImageDraw.Draw(b).rectangle((600, 300, 700, 380), fill=(20, 20, 20))
ck.t += 0.2
check("diff: a real change (a 100x80 dark box) is sent", fd.changed(b))
caret = b.copy()
ImageDraw.Draw(caret).rectangle((100, 100, 121, 140), fill=(0, 0, 0))
ck.t += 0.2
check("diff: a small text caret / glyph (20x40 px of a 1280 picture) is a change", fd.changed(caret))
ck.t += 0.3
check("diff: unchanged again skipped", not fd.changed(caret))
ck.t += ps.KEEPALIVE_S
check("diff: after KEEPALIVE_S an unchanged picture is sent once as keep-alive", fd.changed(caret) and not fd.changed(caret))
check("diff: counters", fd.sent == 4 and fd.skipped == 4, (fd.sent, fd.skipped))

# ---------- data meter ----------
ck = Clock(time.mktime((2026, 12, 14, 12, 0, 0, 0, 0, -1)))
path = os.path.join(TMP, "meter", "phone_data.json")
dm = ps.DataMeter(path, clock=ck, save_every=5)
dm.add(1048576, "webrtc")
dm.add(524288, "jpeg")
dm.add(0)
dm.add(-5)
i = dm.info()
check("meter: session and month add up (1.5 MB), by kind", i["session"] == 1572864 and i["month"] == 1572864 and i["session_mb"] == 1.5
      and i["by_kind"] == {"webrtc": 1048576, "jpeg": 524288}, i)
dm.flush()
d2 = ps.DataMeter(path, clock=ck)
check("meter: the month total is persisted; a new session starts at 0", d2.info()["month"] == 1572864 and d2.info()["session"] == 0, d2.info())
ck.t = time.mktime((2027, 1, 2, 9, 0, 0, 0, 0, -1))
d2.add(1000)
check("meter: a new month starts at 0 (December kept in the file)", d2.info()["month"] == 1000 and d2.months.get("2026-12") == 1572864, d2.months)
d2.flush()
check("meter: file holds both months", json.load(open(path))["months"] == {"2026-12": 1572864, "2027-01": 1000}, open(path).read())
d2.reset_session()
check("meter: reset_session keeps the month", d2.info()["session"] == 0 and d2.info()["month"] == 1000)
open(path, "w").write("{broken")
check("meter: a broken file starts fresh (no crash)", ps.DataMeter(path, clock=ck).info()["month"] == 0)
ck2 = Clock()
d3 = ps.DataMeter(os.path.join(TMP, "m3.json"), clock=ck2, save_every=5)
d3.add(10)
saved1 = os.path.exists(os.path.join(TMP, "m3.json"))
d3.add(10)
check("meter: saves at once, then at most every 5 s", saved1 and json.load(open(os.path.join(TMP, "m3.json")))["months"][d3.month()] == 10)
ck2.t += 6
d3.add(10)
check("meter: ... and again after 5 s", json.load(open(os.path.join(TMP, "m3.json")))["months"][d3.month()] == 30)

# ---------- JPEG screen stream: changed frames only ----------
class FakeGrab:
    def __init__(self):
        self.n = 0
        self.seq = []

    def grab(self, mon, w):
        self.n += 1
        self.w = w
        im = self.seq[min(self.n - 1, len(self.seq) - 1)]
        return im.resize((w, round(im.height * w / im.width))) if im.width > w else im


fg = FakeGrab()
fg.seq = [a, a, a, b, b, b, b, caret, caret, caret]
ck = Clock()
slept = []


def fsleep(s):
    slept.append(s)
    ck.t += s


left_n = [10]


def alive():
    left_n[0] -= 1
    return left_n[0] >= 0


out = list(ps.screen_stream(fg, m1, 10, "low", alive, clock=ck, sleep=fsleep, diff=ps.FrameDiff(clock=ck)))
jp = [x for x in out if x[0] == "jpeg"]
check("stream: 10 grabs of 3 distinct pictures -> 3 JPEGs sent, not 10", len(jp) == 3 and all(x[1][:2] == b"\xff\xd8" for x in jp), [x[0] for x in out])
check("stream: low quality asks the grabber for 720 px wide pictures", fg.w == 720 and Image.open(__import__("io").BytesIO(jp[0][1])).width == 720)
check("stream: paced at the asked fps (sleeps ~0.1 s per grab)", slept and abs(sum(slept) / len(slept) - 0.1) < 0.02, slept[:3])
check("stream: a state record (keep-alive) is sent", any(x[0] == "state" for x in out))
check("quality / fps helpers", ps.quality("HIGH") == ps.QUALITY["high"] and ps.quality("bogus") == ps.QUALITY["medium"]
      and ps.fps_of("99") == 15 and ps.fps_of("x") == 5.0 and ps.fps_of(0) == 0.5)

# ---------- server: auth on the new routes ----------
class FB:
    def __init__(self):
        self.calls = []

    def tiles(self):
        return {"ok": True, "tiles": []}

    def screens(self):
        self.calls.append("screens"); return {"ok": True, "screens": mons, "rtc": False}

    def screen_stream(self, mon, fps, q, alive):
        self.calls.append(("stream", mon))
        yield "jpeg", b"\xff\xd8\xff\xe0" + b"0" * 100
        yield "state", {"why": ""}

    def data_info(self):
        self.calls.append("data"); return {"ok": True, "data": {}}

    def input(self, cmd):
        self.calls.append(("input", cmd)); return {"ok": True}

    def rtc_offer(self, body):
        self.calls.append("offer"); return {"ok": False, "fallback": True}

    def rtc_close(self, pid):
        self.calls.append("close"); return {"ok": True}

    def tile_send(self, t, text):
        self.calls.append(("send", t, text)); return {"ok": True, "did": "ab" * 16}

    def tile_send_status(self, d):
        self.calls.append("sstatus"); return {"ok": True, "state": "sent"}

    def count(self, n, kind):
        self.calls.append(("count", n, kind))


fb = FB()
srv = pl.PhoneServer(fb, pl.PhoneStore(os.path.join(TMP, "srv.json")), os.path.join(ROOT, "hark_manager", "phone_web"))
srv.store.set_pin("135790")
srv.tokens.rotate(srv.store.secret)
port = srv.start(0)


def req(method, path, body=None, headers=None):
    h = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    hd = dict(headers or {})
    if body is not None and not isinstance(body, bytes):
        body = json.dumps(body).encode()
        hd.setdefault("Content-Type", "application/json")
    h.request(method, path, body=body, headers=hd)
    r = h.getresponse()
    data = r.read()
    h.close()
    return r.status, dict(r.getheaders()), (json.loads(data) if data[:1] == b"{" else data)


P = {"X-HBM-Phone": "1"}
CLICK = {"action": "click", "target": {"kind": "monitor", "id": 1}, "x": 0.5, "y": 0.5}
new_routes = [("POST", "/api/input", CLICK), ("POST", "/api/input", {"action": "type", "target": {"kind": "monitor", "id": 1}, "text": "rm -rf"}),
              ("POST", "/api/input", {"action": "key", "target": {"kind": "monitor", "id": 1}, "key": "enter"}),
              ("POST", "/api/rtc/offer", {"sdp": "v=0", "type": "offer", "src": {"kind": "monitor", "id": 1}}), ("POST", "/api/rtc/close", {"pc": "x"}),
              ("POST", "/api/tile/send", {"tile": "lvA", "text": "hi"}), ("GET", "/api/screens", None), ("GET", "/api/screen/stream?mon=1", None),
              ("GET", "/api/data", None), ("GET", "/api/tile/send/status?did=" + "ab" * 16, None)]
den = []
for m, path, b in new_routes:
    s, _, _ = req(m, path, b, P)
    den.append((path, s))
check("no PIN session: input / rtc / screens / stream / data / tile send all refused 401, backend never called",
      all(s == 401 for _, s in den) and not fb.calls, (den, fb.calls))
s, _, _ = req("POST", "/api/input", CLICK, {"Cookie": f"{pl.COOKIE}=forged.1.x", "X-HBM-Phone": "1"})
check("forged cookie: input refused", s == 401 and not fb.calls)
s, hd, _ = req("POST", "/api/login", {"pin": "135790"}, P)
C = {"Cookie": hd["Set-Cookie"].split(";")[0], "X-HBM-Phone": "1"}
s, _, _ = req("POST", "/api/input", CLICK, {"Cookie": C["Cookie"]})
check("signed in but no X-HBM-Phone header (another site posting): input refused 403", s == 403 and not fb.calls, (s, fb.calls))
s, _, j = req("POST", "/api/input", CLICK, C)
check("signed in: a click reaches the backend, validated", s == 200 and j.get("ok") and fb.calls[-1] == ("input", {"action": "click", "kind": "monitor", "id": 1, "x": 0.5, "y": 0.5}), (s, j, fb.calls))
fb.calls.clear()
s, _, j = req("POST", "/api/input", {"action": "key", "target": {"kind": "monitor", "id": 1}, "key": "win+r"}, C)
check("signed in: a key outside the list is refused 400, backend not called", s == 400 and not fb.calls, (s, j))
s, _, j = req("POST", "/api/tile/send", {"tile": "lvA", "text": "   "}, C)
check("tile send: empty text refused", s == 400 and not fb.calls, (s, j))
s, _, j = req("POST", "/api/tile/send", {"tile": "lvA", "text": "hello"}, C)
check("tile send: reaches the backend", s == 200 and fb.calls[-1] == ("send", "lvA", "hello"), fb.calls)
s, _, j = req("GET", "/api/screen/stream?mon=99", None, C)
check("screen stream: bad monitor number refused 400", s == 400)
fb.calls.clear()
s, _, body = req("GET", "/api/screen/stream?mon=1&fps=5&q=low", None, C)
check("screen stream: records [1][len][jpeg] then [2][len][json], and the bytes are counted for the meter",
      s == 200 and body[:1] == b"\x01" and int.from_bytes(body[1:5], "big") == 104 and body[5:7] == b"\xff\xd8"
      and ("count", 104, "jpeg") in fb.calls, (s, body[:12], fb.calls))
s, _, j = req("POST", "/api/rtc/offer", {"sdp": "v=0", "type": "offer", "src": {"kind": "monitor", "id": 1}}, C)
check("rtc offer (signed in) reaches the backend", s == 200 and j.get("fallback") is True and "offer" in fb.calls)
srv.logout_all()
s, _, _ = req("POST", "/api/input", CLICK, C)
check("after 'Logout all phones' the old cookie can't click any more", s == 401)
srv.stop()

# ---------- WebRTC hub refuses junk ----------
from hark_manager import phone_rtc  # noqa: E402
hub = phone_rtc.RtcHub(lambda src, q, fps: (lambda: None))
if phone_rtc.available():
    check("rtc: a non-SDP offer is refused before any connection", hub.offer("hello", "offer", {"kind": "monitor", "id": 1})["ok"] is False and not hub.pcs)
    check("rtc: an 'answer' type is refused", hub.offer("v=0\r\n", "answer", {"kind": "monitor", "id": 1})["ok"] is False)
else:
    print("NOTE aiortc not installed here: hub junk checks skipped", flush=True)
check("rtc: bitrate per quality, low < medium < high", phone_rtc.BITRATE["low"][2] < phone_rtc.BITRATE["medium"][2] < phone_rtc.BITRATE["high"][2])
hub.stop()

# ---------- phone page ----------
page = open(os.path.join(ROOT, "hark_manager", "phone_web", "index.html"), encoding="utf-8").read()
need = ['data-tab="grid"', 'data-tab="screens"', 'data-tab="agents"', 'data-tab="settings"', ">Live grid<", ">Screens<", ">Agents<",
        ">Usage<", 'id="monSeg"', '" (" + m.orient + ")"', "Tap to click", "Pinch to zoom", 'id="kbB"', 'id="scUp"', 'id="scDown"',
        'id="modeLive"', 'id="modeCtl"', ">Control<", 'placeholder="Message agent…"', "Slide up to lock", "Focus on PC",
        "/api/rtc/offer", "RTCPeerConnection", "RTC_WAIT = 8000", "/api/screen/stream?mon=", "/api/input", "/api/tile/send",
        'id="setFps"', 'id="setQ"', 'id="setVideo"', "This session", "This month", "Only changed frames are sent", "normPoint(", "stun:stun.l.google.com:19302"]
check("phone page: tabs, Screens (monitor switch, keyboard, scroll), Control, composer, WebRTC + fallback, Settings, data meter",
      all(n in page for n in need), [n for n in need if n not in page])
req_txt = open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8").read()
check("requirements.txt lists aiortc, av, mss (auto-installed by SYNC / RUN)", all(x in req_txt for x in ("\naiortc", "\nav", "\nmss")), req_txt)

print(f"SUMMARY {sum(R)}/{len(R)} PASS", flush=True)
sys.exit(0 if all(R) else 1)
