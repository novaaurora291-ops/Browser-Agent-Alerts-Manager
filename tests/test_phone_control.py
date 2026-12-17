"""Phone Link "Allow phone control" (v1.0.32-phone) unit tests.

  - default ON (config.DEFAULTS and a fresh settings.json), persisted in settings.json (saved, read back by a new
    Settings), PhoneLink.control_allowed / set_control_allowed (saves only on a change, emits changed)
  - OFF: every input route (/api/input click / right click / scroll / type / key on a monitor and on a tile,
    /api/focus, /api/tile/send, /api/voice/begin, /api/voice/upload) answers 403 control_off with the clear reason and
    the backend is NEVER called; watching keeps working (tiles, frame, screens, data, screen stream, rtc offer, usage)
    and the status answers carry control=false
  - applies live: flipping the flag ON again (no server restart) lets the same requests through to the backend
  - a backend without control_allowed counts as ON; one that fails to answer counts as OFF
  - the backend's own input methods refuse too while OFF (second line of defence)
  - Settings > Phone Link has the "Allow phone control" toggle (offscreen Qt), saves through the backend, and the old
    "after the PIN the phone can click" note is replaced; the phone page has the view-only UI
usage: python tests/test_phone_control.py [code_root]"""
import http.client
import json
import os
import sys
import tempfile
import types

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="hbm_phone_ctl_ut_")
os.environ["APPDATA"] = os.path.join(TMP, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(TMP, "Local")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, ROOT)
from hark_manager import config                    # noqa: E402
from hark_manager import phone_link as pl          # noqa: E402

R = []


def check(name, ok, info=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"[:700]), flush=True)


# ---------- default + persistence ----------
check("isolated APPDATA (never the user's settings.json)", config.SETTINGS_PATH.startswith(TMP), config.SETTINGS_PATH)
check("config default: phone_control is ON", config.DEFAULTS.get("phone_control") is True, config.DEFAULTS.get("phone_control"))
st = config.Settings()
check("fresh settings.json: Allow phone control reads ON", st.get("phone_control", None) is True)
st["phone_control"] = False
st.save()
st2 = config.Settings()
check("OFF is saved to settings.json and read back by a new Settings (persists across restarts)",
      st2.get("phone_control") is False and json.load(open(config.SETTINGS_PATH, encoding="utf-8")).get("phone_control") is False)
st2["phone_control"] = True
st2.save()
check("ON again is saved too", config.Settings().get("phone_control") is True)

# ---------- PhoneLink.control_allowed / set_control_allowed (no Qt objects made) ----------
from hark_manager import phone_backend as pb       # noqa: E402


class FSettings(dict):
    saves = 0

    def save(self):
        self.saves += 1


class FakePL:
    control_allowed = pb.PhoneLink.control_allowed
    set_control_allowed = pb.PhoneLink.set_control_allowed
    _control_off = pb.PhoneLink._control_off
    input = pb.PhoneLink.input
    focus = pb.PhoneLink.focus
    tile_send = pb.PhoneLink.tile_send
    voice_begin = pb.PhoneLink.voice_begin
    voice_upload = pb.PhoneLink.voice_upload
    msg_begin = pb.PhoneLink.msg_begin
    msg_file = pb.PhoneLink.msg_file
    msg_send = pb.PhoneLink.msg_send
    start_profile = pb.PhoneLink.start_profile

    def __init__(self, s):
        self.ctl = types.SimpleNamespace(settings=s)
        self.emits = 0
        self.changed = types.SimpleNamespace(emit=self._emit)
        self.touched = []

    def _emit(self):
        self.emits += 1

    def ui(self, fn):                 # would run on the Qt thread: must never be reached while OFF
        self.touched.append("ui")
        return {"ok": True}

    def _input(self):
        self.touched.append("input")
        raise AssertionError("SendInput reached while control is OFF")


fs = FSettings()
ph = FakePL(fs)
check("backend: no phone_control key (older settings.json) = ON", ph.control_allowed() is True)
ph.set_control_allowed(False)
check("backend: set OFF saves phone_control=False once and tells the Settings section (changed)",
      fs.get("phone_control") is False and fs.saves == 1 and ph.emits == 1 and ph.control_allowed() is False, (fs, fs.saves, ph.emits))
ph.set_control_allowed(False)
check("backend: setting the same value again does not write settings.json again", fs.saves == 1, fs.saves)
outs = [ph.input({"action": "click", "kind": "monitor", "id": 1, "x": .5, "y": .5}), ph.focus("lvA"), ph.tile_send("lvA", "hi"),
        ph.voice_begin("lvA"), ph.voice_upload("abcdef0123456789", b"x", "webm"), ph.msg_begin("lvA"),
        ph.msg_file("abcdef0123456789", "a.png", "image/png", b"x"), ph.msg_send("abcdef0123456789", "hi"), ph.start_profile("lvA")]
check("backend second line of defence: input / focus / tile_send / voice / phone message (begin, file, send) / v1.0.42 Open (start profile) refuse while OFF, nothing touched",
      all(o.get("ok") is False and o.get("error") == "control_off" and o.get("err") == pl.CONTROL_OFF_MSG for o in outs) and not ph.touched,
      (outs, ph.touched))
ph.set_control_allowed(True)
check("backend: set ON saves phone_control=True", fs.get("phone_control") is True and fs.saves == 2 and ph.control_allowed() is True)
r = ph.focus("lvA")
check("backend: ON again, focus goes on to the Qt thread (normal path)", ph.touched == ["ui"] and r.get("ok"), (r, ph.touched))


# ---------- server ----------
class FB:
    def __init__(self):
        self.calls = []
        self.control = True
        self.raise_ctl = False

    def control_allowed(self):
        if self.raise_ctl:
            raise RuntimeError("settings broken")
        return self.control

    def tiles(self):
        self.calls.append("tiles"); return {"ok": True, "tiles": [{"id": "lvA", "name": "A", "usage": pl.usage_pill(50, 9)}], "mv_open": True}

    def frame(self, t):
        self.calls.append("frame"); return {"jpeg": b"\xff\xd8\xff\xe0JFIF-test", "at": 1}

    def screens(self):
        self.calls.append("screens"); return {"ok": True, "screens": [{"id": 1}], "rtc": False}

    def screen_stream(self, mon, fps, q, alive):
        self.calls.append("stream")
        yield "jpeg", b"\xff\xd8\xff\xe0" + b"0" * 50
        yield "state", {"why": ""}

    def data_info(self):
        self.calls.append("data"); return {"ok": True, "data": {"session": 1}}

    def rtc_offer(self, body):
        self.calls.append("offer"); return {"ok": False, "fallback": True}

    def rtc_close(self, pid):
        self.calls.append("close"); return {"ok": True}

    def usage(self, t):
        self.calls.append("usage"); return {"ok": True}

    def input(self, cmd):
        self.calls.append(("input", cmd["action"], cmd["kind"])); return {"ok": True}

    def focus(self, t):
        self.calls.append("focus"); return {"ok": True}

    def tile_send(self, t, text):
        self.calls.append("send"); return {"ok": True, "did": "ab" * 16}

    def voice_begin(self, t):
        self.calls.append("begin"); return {"ok": True, "vid": "abcdef0123456789"}

    def voice_upload(self, v, data, kind):
        self.calls.append("upload"); return {"ok": True, "state": "queued"}

    def msg_begin(self, t):
        self.calls.append("msg_begin"); return {"ok": True, "mid": "abcdef0123456789"}

    def msg_file(self, m, name, mime, data, voice):
        self.calls.append(("msg_file", name, mime, len(data), voice)); return {"ok": True}

    def msg_send(self, m, text):
        self.calls.append(("msg_send", len(text))); return {"ok": True, "state": "queued"}

    def start_profile(self, t):
        self.calls.append(("start", t)); return {"ok": True, "starting": True}

    def thumbs(self):
        self.calls.append("thumbs"); return [{"id": "lvA", "jpeg": b"\xff\xd8A"}, {"id": "lvB", "jpeg": b"\xff\xd8BB"}]

    def count(self, n, kind):
        pass


fb = FB()
LOG = []
srv = pl.PhoneServer(fb, pl.PhoneStore(os.path.join(TMP, "srv.json")), os.path.join(ROOT, "hark_manager", "phone_web"), log=LOG.append)
srv.store.set_pin("975310")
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
    hdrs = dict(r.getheaders())
    h.close()
    return r.status, hdrs, (json.loads(data) if data[:1] == b"{" else data)


s, hd, _ = req("POST", "/api/login", {"pin": "975310"}, {"X-HBM-Phone": "1"})
C = {"Cookie": hd["Set-Cookie"].split(";")[0], "X-HBM-Phone": "1"}
MON, TILE = {"kind": "monitor", "id": 1}, {"kind": "tile", "id": "lvA"}
AUDIO = b"\x1a\x45\xdf\xa3" + b"0" * 4096
INPUT = [
    ("tap / click (Screens)", "/api/input", {"action": "click", "target": MON, "x": .4, "y": .6}),
    ("right click (long-press)", "/api/input", {"action": "rclick", "target": MON, "x": .4, "y": .6}),
    ("scroll (Screens)", "/api/input", {"action": "scroll", "target": MON, "x": .5, "y": .5, "dy": 3}),
    ("keyboard text", "/api/input", {"action": "type", "target": MON, "text": "hello"}),
    ("keyboard key", "/api/input", {"action": "key", "target": MON, "key": "enter"}),
    ("tile Control tap", "/api/input", {"action": "click", "target": TILE, "x": .5, "y": .5}),
    ("tile Control scroll", "/api/input", {"action": "scroll", "target": TILE, "x": .5, "y": .5, "dy": -3}),
    ("Focus on PC", "/api/focus", {"tile": "lvA"}),
    ("message agent (composer send)", "/api/tile/send", {"tile": "lvA", "text": "Status please"}),
    ("phone voice: begin", "/api/voice/begin", {"tile": "lvA"}),
    ("phone voice: send (upload)", "/api/voice/upload?vid=abcdef0123456789", AUDIO),
    ("phone message: begin", "/api/msg/begin", {"tile": "lvA"}),
    ("phone message: attachment upload", "/api/msg/file?mid=abcdef0123456789&name=photo%201.png", b"\x89PNG\r\n" + b"0" * 2048),
    ("phone message: send", "/api/msg/send", {"mid": "abcdef0123456789", "text": "with files"}),
    ("v1.0.42 Agents > Offline > Open (start profile)", "/api/profile/start", {"tile": "lvA"}),
]

# ON (default): everything reaches the backend
fb.calls.clear()
on_res = [(name, req("POST", path, body, C)[0]) for name, path, body in INPUT]
check("ON (default): every input route answers 200", all(s == 200 for _, s in on_res), on_res)
check("ON: every input reached the backend (15 calls)", len(fb.calls) == len(INPUT), fb.calls)
check("ON: the attachment name is URL-decoded and its type passed on", ("msg_file", "photo 1.png", "application/octet-stream", 2054, False) in fb.calls
      or any(c[0] == "msg_file" and c[1] == "photo 1.png" for c in fb.calls if isinstance(c, tuple)), fb.calls)
# v1.0.34 limits: long text, big files, one answer with every tile's picture
fb.calls.clear()
s, _, j = req("POST", "/api/tile/send", {"tile": "lvA", "text": "x" * 20000}, C)
check("long prompt: 20 000 characters accepted by /api/tile/send (was cut at 8 000: 'Type a message first')", s == 200 and ("send" in fb.calls), (s, j))
s, _, j = req("POST", "/api/msg/send", {"mid": "abcdef0123456789", "text": "y" * 150000}, C)
check("long prompt: 150 000 characters accepted by /api/msg/send", s == 200 and ("msg_send", 150000) in fb.calls, (s, j))
s, _, j = req("POST", "/api/tile/send", {"tile": "lvA", "text": "x" * (pl.MAX_TEXT + 1)}, C)
check("over the limit (200 000 characters) -> 413 with a clear message", s == 413 and "too long" in j.get("err", ""), (s, j))
def req_big(path, n):
    """a request that announces n bytes (over the limit) and sends only 1 KB: the server must refuse it unread"""
    h = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h.putrequest("POST", path)
    for k, v in C.items():
        h.putheader(k, v)
    h.putheader("Content-Length", str(n))
    h.endheaders(b"0" * 1024)
    r = h.getresponse(); data = r.read(); hd = dict(r.getheaders()); h.close()
    return r.status, hd, json.loads(data)


s, hdrs, j = req_big("/api/msg/file?mid=abcdef0123456789&name=big.mov", pl.MSG_MAX_FILE + 1)
check("attachment over 25 MB -> 413 'File too big (25 MB max per file)', body not read (connection closed)",
      s == 413 and j.get("err") == "File too big (25 MB max per file)" and hdrs.get("Connection", "").lower() == "close", (s, j))
s, hdrs, body = req("GET", "/api/thumbs", None, C)
recs, i = [], 0
while isinstance(body, bytes) and i + 5 <= len(body):
    n = int.from_bytes(body[i + 1:i + 5], "big"); pl_ = body[i + 5:i + 5 + n]; recs.append((body[i], pl_[1:1 + pl_[0]].decode(), pl_[1 + pl_[0]:])); i += 5 + n
check("/api/thumbs: every tile's picture in ONE answer (records type 4: id + jpeg)", s == 200 and hdrs.get("Content-Type") == "application/octet-stream"
      and recs == [(4, "lvA", b"\xff\xd8A"), (4, "lvB", b"\xff\xd8BB")], (s, recs))
s, _, j = req("GET", "/api/tiles", None, C)
check("ON: status poll (/api/tiles) says control=true", s == 200 and j.get("control") is True, j)

# OFF: 403 control_off, backend never called
fb.control = False
fb.calls.clear()
for name, path, body in INPUT:
    s, hdrs, j = req("POST", path, body, C)
    check(f"OFF: {name} -> 403 'Control is turned off on the PC'",
          s == 403 and isinstance(j, dict) and j.get("error") == "control_off" and j.get("err") == "Control is turned off on the PC"
          and j.get("ok") is False, (s, j))
check("OFF: nothing reached the backend (no input / focus / send / voice call)", fb.calls == [], fb.calls)
s, hdrs, j = req("POST", "/api/voice/upload?vid=abcdef0123456789", AUDIO, C)
check("OFF: voice upload is refused before its body is read (connection closed)", s == 403 and hdrs.get("Connection", "").lower() == "close", hdrs)
s, hdrs, j = req("POST", "/api/msg/file?mid=abcdef0123456789&name=a.png", b"0" * 4096, C)
check("OFF: attachment upload is refused before its body is read (connection closed)", s == 403 and hdrs.get("Connection", "").lower() == "close", hdrs)
check("OFF: refusals are counted and logged (not per tap: once per 30 s)",
      srv.hits.get("control_off", 0) >= len(INPUT) and sum("Allow phone control is OFF" in m for m in LOG) == 1, (srv.hits, LOG[-3:]))
s, _, _ = req("POST", "/api/input", {"action": "click", "target": MON, "x": .4, "y": .6}, {"Cookie": C["Cookie"]})
check("OFF: no X-HBM-Phone header is still 403 forbidden (no cross-site posting)", s == 403)
s, _, _ = req("POST", "/api/input", {"action": "click", "target": MON, "x": .4, "y": .6}, {"X-HBM-Phone": "1"})
check("OFF: without the PIN session still 401 first (no hint about the setting to strangers)", s == 401)

# OFF: watching keeps working
fb.calls.clear()
s1, _, j1 = req("GET", "/api/tiles", None, C)
s2, _, b2 = req("GET", "/api/frame?tile=lvA", None, C)
s3, _, j3 = req("GET", "/api/screens", None, C)
s4, _, j4 = req("GET", "/api/data", None, C)
s5, _, b5 = req("GET", "/api/screen/stream?mon=1&fps=5&q=low", None, C)
s6, _, j6 = req("POST", "/api/rtc/offer", {"sdp": "v=0", "type": "offer", "src": MON}, C)
s7, _, j7 = req("POST", "/api/usage", {"tile": "lvA"}, C)
check("OFF: live grid (tiles + thumbnails) still works", s1 == 200 and j1.get("tiles") and s2 == 200 and b2[:2] == b"\xff\xd8", (s1, s2))
check("OFF: Screens list + video (JPEG stream and WebRTC offer) still work", s3 == 200 and j3.get("screens") and s5 == 200 and b5[:1] == b"\x01"
      and s6 == 200 and "offer" in fb.calls, (s3, s5, s6))
check("OFF: usage check + data meter still work", s7 == 200 and "usage" in fb.calls and s4 == 200 and j4.get("data"), (s7, s4))
check("OFF: status answers carry control=false (tiles every 3 s, screens, data)",
      j1.get("control") is False and j3.get("control") is False and j4.get("control") is False, (j1, j3, j4))

# live: ON again without a restart
fb.control = True
fb.calls.clear()
back = [(name, req("POST", path, body, C)[0]) for name, path, body in INPUT]
check("applies live: ON again (same server, no restart) -> every input works again",
      all(s == 200 for _, s in back) and len(fb.calls) == len(INPUT), (back, fb.calls))
s, _, j = req("GET", "/api/tiles", None, C)
check("applies live: next status poll says control=true", j.get("control") is True, j)

# fail-safe
fb.raise_ctl = True
fb.calls.clear()
s, _, j = req("POST", "/api/input", {"action": "click", "target": MON, "x": .4, "y": .6}, C)
check("a backend that can't answer control_allowed counts as OFF (403, no input)", s == 403 and not fb.calls, (s, j, fb.calls))
fb.raise_ctl = False
srv.stop()


class Old:                                    # a backend without control_allowed (older code / other tests)
    def __init__(self):
        self.n = 0

    def tiles(self):
        return {"ok": True, "tiles": []}

    def focus(self, t):
        self.n += 1; return {"ok": True}


ob = Old()
srv2 = pl.PhoneServer(ob, pl.PhoneStore(os.path.join(TMP, "srv2.json")), os.path.join(ROOT, "hark_manager", "phone_web"))
check("a backend without control_allowed = control ON", srv2.control_allowed() is True)

# ---------- v1.0.34 phone message on the real backend methods: one hand-over with every file + the text ----------
class Br:
    def __init__(self):
        self.cmds = []
        self.picked = {}

    def queue_command(self, key, c):
        self.cmds.append((key, c))

    def drop_command(self, key, pred):
        n = len(self.cmds); self.cmds = [(k, c) for k, c in self.cmds if not (k == key and pred(c))]; return n - len(self.cmds)


class Prof2:
    tag, directory, name = "lvA", "dirA", "Cent 1"


class GN:
    def active_chat(self, p):
        return "https://hark.com/chat/x", "Chat X", "https://hark.com/chat/x"


class MsgPL:
    _control_off = pb.PhoneLink._control_off
    control_allowed = pb.PhoneLink.control_allowed
    voice_begin = pb.PhoneLink.voice_begin
    msg_begin = pb.PhoneLink.msg_begin
    msg_file = pb.PhoneLink.msg_file
    msg_send = pb.PhoneLink.msg_send
    _status = pb.PhoneLink._status
    on_voice_result = pb.PhoneLink.on_voice_result
    voice_status = pb.PhoneLink.voice_status

    def __init__(self):
        self.jobs = {}
        self.ctl = types.SimpleNamespace(settings=FSettings(phone_control=True), bridge=Br(), getnote=GN(), bridge_seen=lambda p, s: True,
                                         profile=lambda d: Prof2() if d == "dirA" else None, bridge_key=lambda p: p.tag)

    def ui(self, fn):
        return fn()

    def _tile(self, t):
        return {"id": "lvA", "dir": "dirA"} if t == "lvA" else None


import base64 as _b64   # noqa: E402
mp = MsgPL()
b = mp.msg_begin("lvA")
mid = b.get("mid", "")
up = [mp.msg_file(mid, "photo1.png", "image/png", b"\x89PNG1" * 10), mp.msg_file(mid, "photo2.jpg", "image/jpeg", b"\xff\xd8JPG" * 10),
      mp.msg_file(mid, "C:\\fake\\..\\report.pdf", "application/pdf", b"%PDF-1.4"), mp.msg_file(mid, "voice-note", "audio/webm", AUDIO, True)]
check("message: begin + 3 files + voice accepted (file name stripped of any path)", b.get("ok") and all(u.get("ok") for u in up) and up[2].get("name") == "report.pdf", (b, up))
r1 = mp.msg_send(mid, "the text " + "z" * 30000)
r2 = mp.msg_send(mid, "the text " + "z" * 30000)
cm = [c for k, c in mp.ctl.bridge.cmds if c.get("type") == "phone_msg"]
check("message: Send (pressed twice) -> exactly ONE phone_msg hand-over to that profile's bridge", len(cm) == 1 and r1.get("state") == "queued" and r2.get("state") == "queued", (len(cm), r1, r2))
c0 = cm[0] if cm else {}
check("message: the hand-over carries the 3 files (name, type, bytes), the voice note and the whole text, for the chat fixed at begin",
      [f["name"] for f in c0.get("files", [])] == ["photo1.png", "photo2.jpg", "report.pdf"] and [f["mime"] for f in c0.get("files", [])] == ["image/png", "image/jpeg", "application/pdf"]
      and _b64.b64decode(c0["files"][0]["b64"]) == b"\x89PNG1" * 10 and c0.get("voice", {}).get("mime") == "audio/webm" and len(c0.get("text", "")) == 30009
      and c0.get("url") == "https://hark.com/chat/x" and c0.get("vid") == mid, {k: (v if k not in ("files", "voice") else "...") for k, v in c0.items()})
check("message: a file after Send is refused (already sent)", mp.msg_file(mid, "late.png", "image/png", b"x").get("ok") is False)
mp.on_voice_result("lvA", {"phone_vid": mid, "ok": True, "msg": True, "msgId": "m1", "files": 4})
check("message: the page's result -> 'Sent ✓' for the phone's status poll", mp.voice_status(mid).get("state") == "sent", mp.voice_status(mid))
b2 = mp.msg_begin("lvA"); m2 = b2["mid"]
mp.msg_file(m2, "a.bin", "application/octet-stream", b"0" * (30 * 1048576))
big = mp.msg_file(m2, "b.bin", "application/octet-stream", b"0" * (11 * 1048576))
check("message: over 40 MB for all files together -> refused naming the file, 413", big.get("ok") is False and big.get("code") == 413 and "b.bin" in big.get("err", "") and "40 MB" in big.get("err", ""), big)
b3 = mp.msg_begin("lvA"); m3 = b3["mid"]
check("message: nothing to send (no file, no voice, empty text) -> refused", mp.msg_send(m3, "  ").get("ok") is False)

# ---------- Settings > Phone Link toggle (offscreen Qt) ----------
try:
    from PySide6.QtCore import QObject, Signal
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from hark_manager.ui import phone_ui

    class FakePhone(QObject):
        changed = Signal()

        def __init__(self, s):
            super().__init__()
            self.ctl = types.SimpleNamespace(settings=s)
            self.state, self.pin, self.url, self.warn, self.error, self.link = "off", "123456", "", "", "", "quick"

        control_allowed = pb.PhoneLink.control_allowed
        set_control_allowed = pb.PhoneLink.set_control_allowed

        def enabled(self):
            return False

        def link_type(self):
            return "quick"

        def ngrok_domain(self):
            return ""

        def token_mask(self):
            return ""

    fs2 = FSettings()
    fp = FakePhone(fs2)
    sec = phone_ui.PhoneLinkSection(types.SimpleNamespace(phone=fp))
    check("Settings > Phone Link: 'Allow phone control' toggle, ON by default",
          sec.control.accessibleName() == "Allow phone control" and sec.control.isChecked() is True, sec.control.isChecked())
    sec.control.setChecked(False)
    check("Settings toggle OFF -> saved phone_control=False through the backend, shows 'View only'",
          fs2.get("phone_control") is False and fs2.saves == 1 and sec.ctl_state.text() == "View only", (fs2, sec.ctl_state.text()))
    sec2 = phone_ui.PhoneLinkSection(types.SimpleNamespace(phone=fp))
    check("Settings section opened again reads OFF", sec2.control.isChecked() is False)
    sec.control.setChecked(True)
    check("Settings toggle ON -> saved phone_control=True", fs2.get("phone_control") is True and sec.ctl_state.text() == "Tap, type and send")
except Exception as e:
    import traceback
    traceback.print_exc()
    check("Settings > Phone Link toggle (offscreen Qt)", False, repr(e))

ui_src = open(os.path.join(ROOT, "hark_manager", "ui", "phone_ui.py"), encoding="utf-8").read()
check("Settings note: the old 'after the PIN the phone can ... click, scroll and type' line is replaced",
      "and tiles and click, scroll and" not in ui_src and "only while Allow phone control is ON" in phone_ui.CONTROL_NOTE, phone_ui.CONTROL_NOTE)

# ---------- phone page ----------
page = open(os.path.join(ROOT, "hark_manager", "phone_web", "index.html"), encoding="utf-8").read()
need = ['id="ctlOff"', "Control is turned off on the PC", "function setControl(", 'if ("control" in j) setControl(j.control)',
        'j.error === "control_off"', "body.viewonly .composer", "body.viewonly #kbB", "body.viewonly .fab.sc", "body.viewonly #sstrip",
        '$("#modeCtl").disabled = !on', '$("#focus").disabled = !on', "ctlOk(",
        'if (!S.control) { $("#focus").disabled = true']
check("phone page: view-only UI (banner, hidden composer / keyboard / scroll, Control disabled, flag from status polls)",
      all(n in page for n in need), [n for n in need if n not in page])

print(f"SUMMARY {sum(R)}/{len(R)} PASS", flush=True)
sys.exit(0 if all(R) else 1)
