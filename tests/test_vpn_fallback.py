"""v1.0.36 automatic VPN fallback to hide.me: the Manager's per-profile steps (hark_manager/vpn_fallback.Fallback) with a
fake clock + a fake bridge (no browser, no network), the badge / buttons (offscreen Qt), the launch list and the package
step (a CRX built here, signed-shape only).
  F1 working internet never triggers (badge on; or badge bad but the real test passes -> no fallback, 3 min quiet)
  F2 a blip (< 20 s bad) never triggers
  F3 full chain: bad 20 s -> test fails -> Browsec reconnect -> test fails -> hide.me not loaded -> restart (tabs kept)
     -> fallback -> test ok -> 'on', badge 'VPN on . NL (hide.me)', profile remembered to load hide.me
  F4 reconnect fixes it -> no fallback
  F5 10-minute rule: a second bad spell inside 10 min does nothing (logged), after 10 min one new attempt
  F6 fallback fails -> 'Fallback VPN failed' (red) + notification + Browsec back on; no loop
  F7 a streaming Hark reply delays the restart
  F8 Settings OFF -> nothing automatic; manual 'Use fallback VPN' still works; 'Back to Browsec'
  F9 badge + buttons: '(hide.me)' suffix, 'Fallback VPN failed', Use fallback VPN / Back to Browsec visibility
  F10 launch list: bridge + hide.me only for a profile switched to it; package: CRX -> unpacked with the store key + patch
usage: python tests/test_vpn_fallback.py [code_root]"""
import base64
import hashlib
import io
import json
import os
import struct
import sys
import tempfile
import zipfile

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
from hark_manager import config, vpn_fallback as vf, core   # noqa: E402

TMP = tempfile.mkdtemp(prefix="hbm_vpnfb_")
config.TOOL_DIR = TMP                  # the package goes to a temp folder, never the real tool folder
R = []


def check(name, ok, info=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"[:600]), flush=True)


class P:
    def __init__(self, tag):
        self.tag, self.directory, self.name, self.data_dir = tag, "dir_" + tag, "Cent " + tag, os.path.join(TMP, tag)


class Settings(dict):
    def __getitem__(self, k):
        return self.get(k, config.DEFAULTS.get(k))

    def save(self):
        pass


class Bridge:
    def __init__(self):
        self.cmds = []

    def queue_command(self, key, cmd):
        self.cmds.append((key, cmd))


class Ctl:
    vpn = core.Controller.vpn
    vpn_base = core.Controller.vpn_base
    vpn_raw = core.Controller.vpn_raw
    vpn_holder = core.Controller.vpn_holder
    fresh_unknown = core.Controller.fresh_unknown
    vpn_use_fallback = core.Controller.vpn_use_fallback
    vpn_back_to_browsec = core.Controller.vpn_back_to_browsec

    def __init__(self, clock):
        self.clock = clock
        self.settings = Settings()
        self.bridge = Bridge()
        self.state, self.windows, self.embedded, self.fr = {}, {}, {}, None
        self.p = P("t1")
        self.profiles = [self.p]
        self.windows[self.p.directory] = 1
        self.working = False
        self.alerts, self.stops, self.opens, self.rc_asked, self.checks = [], [], [], [], 0
        self.vpnfb = vf.Fallback(self, now=lambda: clock[0])
        self.set_vpn("on", country="NL")

    # what the Controller gives the Fallback
    def bridge_key(self, p):
        return p.tag

    def bridge_seen(self, p, within=75):
        return self.clock[0] - (self.state.get(p.directory) or {}).get("t", 0) < within

    def is_working(self, p):
        return self.working

    def tab_urls(self, d):
        return ["https://hark.com/chat/abc", "https://example.org/"]

    def stop_profile(self, p):
        self.stops.append(p.tag)

    def open_in(self, p, url=None, new_window=False, extra=None):
        self.opens.append((url, list(extra or [])))

    def profile(self, d):
        return self.p if d == self.p.directory else None

    def vpn_reconnect(self, p):
        self.rc_asked.append(self.clock[0])
        st = self.state[p.directory]
        st["vpn_reconnect"], st["vpn_reconnect_t"] = {"ok": True, "proxy_back": True}, self.clock[0] + 1
        return self.clock[0]

    def vpn_reconnect_result(self, p, t0):
        st = self.state.get(p.directory) or {}
        return st.get("vpn_reconnect") if st.get("vpn_reconnect_t", 0) >= t0 else None

    def vpn_check(self, p):
        self.checks += 1

    def changed_soon(self):
        pass

    def vpn_alert(self, d, text):
        self.alerts.append(text)

    # test helpers
    def set_vpn(self, state, country="", why="", ext="Browsec VPN"):
        self.state[self.p.directory] = dict(self.state.get(self.p.directory) or {}, t=self.clock[0], vpn_t=self.clock[0],
                                            vpn={"state": state, "country": country, "why": why, "ext": ext, "pac_country": "NL"})

    def beat(self):
        st = self.state[self.p.directory]
        st["t"] = st["vpn_t"] = self.clock[0]

    def cmds(self, typ=None):
        return [c for _k, c in self.bridge.cmds if typ is None or c["type"] == typ]


def run(ctl, secs, step=5):
    for _ in range(int(secs / step)):
        ctl.clock[0] += step
        ctl.beat()
        ctl.vpnfb.tick()


def answer(ctl, typ, **res):
    ctl.vpnfb.on_job(ctl.p, dict({"type": typ}, **res))


def ready_package():
    d = vf.ext_dir()
    os.makedirs(d, exist_ok=True)
    for f, c in (("manifest.json", "{}"), ("hbm_auto.js", "x"), (".hbm_patch", vf.PATCH_VER)):
        with open(os.path.join(d, f), "w") as fh:
            fh.write(c)


def new():
    import time as _t
    clock = [_t.time()]
    return Ctl(clock)


ready_package()
# ---- F1 ----
c = new()
run(c, 120)
check("F1 badge on (internet works): no test, no command at all", not c.bridge.cmds, c.bridge.cmds)
c.set_vpn("unknown", why="Proxy not answering")
run(c, 30)
check("F1 badge 'VPN ?' for 20 s -> ONE real internet test (2 tries)", len(c.cmds("vpn_nettest")) == 1 and c.cmds("vpn_nettest")[0]["tries"] == 2, c.bridge.cmds)
answer(c, "vpn_nettest", ok=True, tries=[{"via": "hark tab", "net": True}])
run(c, 150)
check("F1 the real test says internet works -> no reconnect, no fallback, no new test for 3 min", len(c.cmds("vpn_nettest")) == 1 and not c.rc_asked and not c.cmds("vpn_fallback"), c.bridge.cmds)
run(c, 60)
check("F1 ...a new test only after the quiet time", len(c.cmds("vpn_nettest")) == 2, len(c.cmds("vpn_nettest")))
check("F1 no last_attempt recorded for a passing test (the 10-min rule is for real attempts)", not c.vpnfb.rec(c.p).get("last_attempt"), c.vpnfb.rec(c.p))

# ---- F2 ----
c = new()
c.set_vpn("noinet")
run(c, 10)
c.set_vpn("on", country="NL")
run(c, 60)
check("F2 a 10 s 'no internet' blip never triggers a test", not c.bridge.cmds, c.bridge.cmds)
c.windows.pop(c.p.directory)          # the browser closed: 'VPN ? . Browser closed' (the bridge cannot act)
run(c, 60)
check("F2 'Browser closed' / not-actionable unknowns never trigger", not c.bridge.cmds, c.bridge.cmds)

# ---- F3 full chain ----
c = new()
c.set_vpn("noinet")
run(c, 25)
check("F3 bad 20 s -> internet test", len(c.cmds("vpn_nettest")) == 1)
check("F3 badge shows the run (amber)", c.vpn(c.p)[0] == "fbrun", c.vpn(c.p))
answer(c, "vpn_nettest", ok=False, tries=[{"via": "hark tab", "net": False}, {"via": "test tab", "net": False, "why": "error page"}])
check("F3 test failed -> Browsec reconnect asked once", len(c.rc_asked) == 1 and c.vpnfb.run(c.p)["phase"] == "reconnect", c.vpnfb.run(c.p))
run(c, 5)
check("F3 after the reconnect answer -> internet test again", len(c.cmds("vpn_nettest")) == 2, c.bridge.cmds)
answer(c, "vpn_nettest", ok=False, tries=[])
fbc = c.cmds("vpn_fallback")
check("F3 still failing -> vpn_fallback with Browsec's country NL", len(fbc) == 1 and fbc[0]["country"] == "NL", fbc)
answer(c, "vpn_fallback", ok=False, need_install=True, err="hide.me not installed")
check("F3 hide.me not loaded -> the profile is stopped for a restart (not streaming)", c.stops == ["t1"] and c.vpnfb.rec(c.p).get("active"), (c.stops, c.vpnfb.rec(c.p)))
c.vpnfb.on_stop_done(c.p.directory, True, "closed")
check("F3 relaunched with the same tabs (chat first)", c.opens == [("https://hark.com/chat/abc", ["https://example.org/"])], c.opens)
check("F3 launch list now = bridge + hide.me", c.vpnfb.launch_dirs(c.p, "B") == ["B", vf.ext_dir()], c.vpnfb.launch_dirs(c.p, "B"))
run(c, 10)
check("F3 bridge back -> vpn_fallback again", len(c.cmds("vpn_fallback")) == 2, c.cmds("vpn_fallback"))
answer(c, "vpn_fallback", ok=True, state="connected", country="NL", wanted="NL", steps=["0s off Browsec", "1s on hide.me", "9s popup connected NL|Netherlands"])
check("F3 connected -> internet test", len(c.cmds("vpn_nettest")) == 3)
c.set_vpn("on", country="NL", ext="hide.me")
answer(c, "vpn_nettest", ok=True, tries=[{"via": "hark tab", "net": True}])
check("F3 done: phase on, badge 'VPN on . NL (hide.me)'", c.vpnfb.run(c.p)["phase"] == "on" and c.vpn(c.p) == ("on", "NL (hide.me)"), (c.vpnfb.run(c.p), c.vpn(c.p)))
check("F3 no notification on success", not c.alerts, c.alerts)
log = open(config.LOG_PATH, encoding="utf-8").read() if os.path.exists(config.LOG_PATH) else ""
check("F3 every step logged ('vpn fallback t1: ...')", all(x in log for x in ("real internet test", "step 1: reconnect Browsec", "step 3", "restart with hide.me", "DONE")), log[-1500:])

# ---- F4 ----
c = new()
c.set_vpn("noinet")
run(c, 25)
answer(c, "vpn_nettest", ok=False)
run(c, 5)
answer(c, "vpn_nettest", ok=True, tries=[{"via": "hark tab", "net": True}])
check("F4 the Browsec reconnect fixed it -> no fallback, idle", not c.cmds("vpn_fallback") and c.vpnfb.run(c.p)["phase"] == "idle", c.vpnfb.run(c.p))

# ---- F5 10-minute rule ----
c.set_vpn("on", country="NL")
run(c, 200)
c.set_vpn("noinet")
run(c, 120)
n_test = len(c.cmds("vpn_nettest"))
check("F5 bad again 5 min after an attempt -> nothing new (max one attempt per 10 min)", n_test == 2 and len(c.rc_asked) == 1, (n_test, c.rc_asked))
run(c, 400)
check("F5 after 10 min -> one new attempt (an unanswered test counts as failed: one more Browsec reconnect)",
      len(c.cmds("vpn_nettest")) >= 3 and len(c.rc_asked) == 2, (len(c.cmds("vpn_nettest")), c.rc_asked))

# ---- F6 failure ----
c = new()
c.set_vpn("noinet")
run(c, 25)
answer(c, "vpn_nettest", ok=False)
run(c, 5)
answer(c, "vpn_nettest", ok=False)
answer(c, "vpn_fallback", ok=False, state="fail", err="hide.me did not give internet (USA: connected but nothing loads through it)")
check("F6 fallback failed -> notification + Browsec put back (vpn_back)", c.alerts and "fallback VPN failed" in c.alerts[0] and len(c.cmds("vpn_back")) == 1, (c.alerts, c.bridge.cmds))
answer(c, "vpn_back", ok=True, names=["Browsec VPN"])
check("F6 badge red 'Fallback VPN failed' while the VPN is still bad", c.vpn(c.p)[0] == "fbfail", c.vpn(c.p))
check("F6 the profile does not keep loading hide.me", not c.vpnfb.rec(c.p).get("active"), c.vpnfb.rec(c.p))
before = len(c.bridge.cmds)
run(c, 300)
check("F6 no loop: nothing more within 10 min", len(c.bridge.cmds) == before, c.bridge.cmds[before:])
c.set_vpn("on", country="DE")
check("F6 the red note goes once the VPN works again", c.vpn(c.p) == ("on", "DE"), c.vpn(c.p))

# ---- F7 streaming ----
c = new()
c.working = True
c.set_vpn("noinet")
run(c, 25)
answer(c, "vpn_nettest", ok=False)
run(c, 5)
answer(c, "vpn_nettest", ok=False)
answer(c, "vpn_fallback", ok=False, need_install=True)
run(c, 60)
check("F7 a Hark reply is streaming -> no restart yet", not c.stops and c.vpnfb.run(c.p)["phase"] == "wait_idle", (c.stops, c.vpnfb.run(c.p)))
c.working = False
run(c, 5)
check("F7 reply finished -> restart", c.stops == ["t1"], c.stops)

# ---- F8 setting off + manual ----
c = new()
c.settings["vpn_auto_fallback"] = False
c.set_vpn("noinet")
run(c, 120)
check("F8 Settings OFF: nothing automatic", not c.bridge.cmds, c.bridge.cmds)
check("F8 default is ON", config.DEFAULTS["vpn_auto_fallback"] is True)
ok = c.vpnfb.start_manual(c.p)
check("F8 manual 'Use fallback VPN': straight to vpn_fallback (no test, no reconnect)", ok and len(c.cmds("vpn_fallback")) == 1 and not c.cmds("vpn_nettest") and not c.rc_asked, c.bridge.cmds)
check("F8 a second press while it runs does nothing", not c.vpnfb.start_manual(c.p))
answer(c, "vpn_fallback", ok=True, country="NL")
answer(c, "vpn_nettest", ok=True)
ok = c.vpnfb.back_to_browsec(c.p)
check("F8 'Back to Browsec': vpn_back sent, profile no longer loads hide.me", ok and len(c.cmds("vpn_back")) == 1 and not c.vpnfb.rec(c.p).get("active"), c.vpnfb.rec(c.p))
answer(c, "vpn_back", ok=True, names=["Browsec VPN"], proxy_back=True)
check("F8 after Back to Browsec: fresh VPN look asked, idle", c.checks >= 1 and c.vpnfb.run(c.p)["phase"] == "idle", c.vpnfb.run(c.p))
check("F8 launch list = the bridge only again", c.vpnfb.launch_dirs(c.p, "B") == "B")

# ---- F9 widgets ----
from PySide6.QtWidgets import QApplication   # noqa: E402
app = QApplication.instance() or QApplication([])
from hark_manager.ui.widgets import VpnBadge, VpnFallbackButton, VpnReconnectButton   # noqa: E402
c = new()
b = VpnBadge(13)
rc = VpnReconnectButton(c, c.p, b)
fbb = VpnFallbackButton(c, c.p, b)
b.set_state("on", "NL (hide.me)")
check("F9 badge 'VPN on · NL (hide.me)'", b.tx.text() == "VPN on · NL (hide.me)", b.tx.text())
check("F9 hide.me on -> 'Back to Browsec' shown, Reconnect hidden", fbb.isVisibleTo(b) is not None and fbb.mode == "back" and fbb.text() == "Back to Browsec" and not rc.isVisibleTo(b), (fbb.mode, fbb.text()))
check("F9 tooltip names the fallback and the way back (no privacy warning any more)", "Back to Browsec" in b.toolTip() and "Koi" not in b.toolTip(), b.toolTip())
b.set_state("noinet", "No internet")
check("F9 no internet -> 'Use fallback VPN' next to Reconnect VPN", fbb.mode == "use" and fbb.text() == "Use fallback VPN" and rc.wanted("noinet", ""), fbb.mode)
b.set_state("fbfail", "Fallback VPN failed")
check("F9 'Fallback VPN failed' (red) keeps Use fallback VPN + Reconnect", b.tx.text() == "Fallback VPN failed" and fbb.mode == "use" and rc.wanted("fbfail", ""), b.tx.text())
b.set_state("fbrun", "Connecting hide.me…")
check("F9 while it runs: amber 'VPN · Connecting hide.me…', no buttons", b.tx.text() == "VPN · Connecting hide.me…" and fbb.mode == "", (b.tx.text(), fbb.mode))
b.set_state("on", "US")
check("F9 Browsec on -> no fallback button", fbb.mode == "", fbb.mode)
c.set_vpn("noinet")
fbb.confirm = lambda: True
b.set_state("noinet", "No internet")
fbb.act()
check("F9 pressing 'Use fallback VPN' (after Yes) starts the manual fallback", fbb.asks == 1 and len(c.cmds("vpn_fallback")) == 1, c.bridge.cmds)
fbb2 = VpnFallbackButton(c, c.p, VpnBadge(13))
fbb2.confirm = lambda: False
fbb2.mode = "use"
fbb2.act()
check("F9 'No' in the question -> nothing", fbb2.asks == 0 and len(c.cmds("vpn_fallback")) == 1)

# ---- F10 package ----
from cryptography.hazmat.primitives.asymmetric import rsa   # noqa: E402
from cryptography.hazmat.primitives import serialization     # noqa: E402
key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
pub = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
real_id = vf.crx_id(pub)
zb = io.BytesIO()
with zipfile.ZipFile(zb, "w") as z:
    z.writestr("manifest.json", json.dumps({"name": "hide.me Proxy", "version": "2.0.1", "manifest_version": 3, "update_url": "https://x"}))
    z.writestr("popup.html", "<html><head><script src=\"javascripts/jquery.min.js\"></script><script type=\"module\" src=\"javascripts/popup.js\"></script></head><body><div class=main></div></body></html>")
    z.writestr("_metadata/verified_contents.json", "{}")


def pb(field, data):
    def var(n):
        o = b""
        while True:
            b7 = n & 0x7f
            n >>= 7
            o += bytes([b7 | (0x80 if n else 0)])
            if not n:
                return o
    return var((field << 3) | 2) + var(len(data)) + data


idb = bytes((ord(real_id[i]) - 97) << 4 | (ord(real_id[i + 1]) - 97) for i in range(0, 32, 2))
hdr = pb(2, pb(1, pub) + pb(2, b"sig")) + pb(10000, pb(1, idb))
crx = b"Cr24" + struct.pack("<II", 3, len(hdr)) + hdr + zb.getvalue()
vf.HIDEME_ID_SAVE = vf.HIDEME_ID
vf.HIDEME_ID = real_id                  # our test key stands in for the store key
out = os.path.join(TMP, "unp")
v = vf.unpack_crx(crx, out)
m = json.load(open(os.path.join(out, "manifest.json")))
check("F10 CRX unpacked; manifest key = the signing public key (same id as the store when loaded unpacked)", v == "2.0.1" and base64.b64decode(m["key"]) == pub and "update_url" not in m, m.keys())
html = open(os.path.join(out, "popup.html")).read()
check("F10 popup patched with hbm_auto.js (after the app script), store hashes removed",
      'src="./hbm_auto.js"' in html and html.index("hbm_auto") > html.index("popup.js") and not os.path.exists(os.path.join(out, "_metadata"))
      and vf.package_ready(out), html)
js = open(os.path.join(out, "hbm_auto.js")).read()
code = "\n".join(l for l in js.splitlines() if not l.strip().startswith("//"))
check("F10 hbm_auto runs only with ?hbm_auto=1, uses hide.me's own messages (refresh_servers / connect_proxy), never the paid SOCKS mode, "
      "and reports connected only after a real page load + no error mark",
      'hbm_auto") !== "1") return' in code and '"connect_proxy"' in code and '"refresh_servers"' in code and "_enable_socks: false" in code
      and "netLook()" in code and "popupError()" in code and code.index("popupError()", code.index("netLook()")) < code.index('say("connected"'), "")
bad = crx[:200]
try:
    vf.unpack_crx(bad, os.path.join(TMP, "bad"))
    check("F10 a cut download is refused", False)
except Exception:
    check("F10 a cut download is refused", True)
vf.HIDEME_ID = vf.HIDEME_ID_SAVE
try:
    vf.unpack_crx(crx, os.path.join(TMP, "other"))
    check("F10 a CRX not signed by hide.me's store key is refused", False)
except ValueError:
    check("F10 a CRX not signed by hide.me's store key is refused", True)
print(f"SUMMARY {sum(R)}/{len(R)} PASS")
sys.exit(0 if all(R) else 1)
