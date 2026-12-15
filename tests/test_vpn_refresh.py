"""v1.0.34 VPN badge refresh icon (offscreen Qt, no browser, no network): a click asks ONE fresh read-only VPN look of
THAT profile only (exactly one vpn_check command to its bridge, none to any other profile), the badge shows
"VPN checking..." with the icon spinning, and the answer (None/unknown -> on . US) lands on the badge; no answer ->
back to what the Manager knows after the timeout; a second click while it waits asks nothing more. The icon sits next
to the badge on the Open-tab card, the list row and the Live Multi-View tile header.
usage: python tests/test_vpn_refresh.py [code_root]"""
import os
import sys
import time

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
from PySide6.QtWidgets import QApplication   # noqa: E402
app = QApplication.instance() or QApplication([])
from hark_manager import core                 # noqa: E402
from hark_manager.bridge import Bridge        # noqa: E402
from hark_manager.ui.widgets import VpnBadge, VpnRefreshButton   # noqa: E402

R = []


def check(name, ok, info=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"[:500]), flush=True)


class P:
    def __init__(self, tag):
        self.tag, self.directory, self.name, self.managed, self.email = tag, "dir_" + tag, "Cent " + tag[-1], True, ""


class Ctl:
    """The real Controller VPN methods on a small stand-in (no Qt object, no browsers)."""
    vpn = core.Controller.vpn
    vpn_check = core.Controller.vpn_check
    vpn_refresh = core.Controller.vpn_refresh
    vpn_answered = core.Controller.vpn_answered
    bridge_key = core.Controller.bridge_key
    fresh_unknown = core.Controller.fresh_unknown

    def __init__(self):
        self.bridge = Bridge()
        self.state, self.windows, self.embedded = {}, {}, {}
        self.fr = None


def pump(s):
    t = time.time() + s
    while time.time() < t:
        app.processEvents()
        time.sleep(0.01)


def answer(ctl, p, country):
    """What core does with the bridge's vpn_only report (answer to vpn_check)."""
    st = ctl.state.setdefault(p.directory, {"t": time.time()})
    now = time.time()
    st.update(vpn={"state": "on", "country": country, "lvl": "controlled_by_other_extensions", "mode": "pac_script"}, vpn_t=now, vpn_fresh_t=now, t=now)


ctl = Ctl()
a, b = P("cent001"), P("cent002")
for p in (a, b):
    ctl.windows[p.directory] = [(1, "w", "", False)]
    # a stale look: the last VPN report is old -> the badge shows unknown (the user's "None")
    ctl.state[p.directory] = {"t": time.time(), "vpn": {"state": "unknown", "why": "ip check failed"}, "vpn_t": time.time() - 200}
try:
    st0 = ctl.vpn(a)
except Exception as e:
    st0 = ("EXC", repr(e))
check("start: profile A's badge state is unknown (stale VPN look)", st0[0] == "unknown", st0)
badge = VpnBadge(13)
badge.set_state(*ctl.vpn(a), who=a.name)
btn = VpnRefreshButton(ctl, lambda: a, badge, 13)
badge_b = VpnBadge(13)
btn_b = VpnRefreshButton(ctl, lambda: b, badge_b, 13)
btn.show()
check("refresh icon: tooltip + accessible name say it re-checks the VPN (read-only)",
      "read-only" in btn.toolTip() and btn.accessibleName() == "Refresh VPN status", (btn.toolTip(), btn.accessibleName()))
check("badge before: unknown WITH its reason on the badge + tooltip ('VPN ? · Extension not connected')", badge.tx.text() == "VPN ? · Extension not connected"
      and "Extension not connected" in badge.toolTip() and "re-check" in badge.toolTip(), (badge.tx.text(), badge.toolTip()))
btn.click()
pump(0.15)
cmds = dict(ctl.bridge.commands)
check("click -> exactly ONE vpn_check, for profile A only (none for B)",
      [c["type"] for c in cmds.get("cent001", [])] == ["vpn_check"] and not cmds.get("cent002"), cmds)
check("while waiting: 'VPN checking…' on the badge, icon disabled + spinning", badge.tx.text() == "VPN checking…" and not btn.isEnabled() and btn.busy() and btn.angle != 0,
      (badge.tx.text(), btn.isEnabled(), btn.busy(), btn.angle))
btn.click()
pump(0.1)
check("a second click while waiting asks nothing more", len(ctl.bridge.commands.get("cent001", [])) == 1 and btn.checks == 1, ctl.bridge.commands)
badge.set_state("unknown", "periodic refresh", who=a.name)       # a periodic UI refresh during the check does not flash
check("a periodic refresh during the check keeps 'VPN checking…'", badge.tx.text() == "VPN checking…", badge.tx.text())
answer(ctl, a, "US")
pump(0.3)
check("fresh answer -> badge 'VPN on · US', spinner stopped, icon enabled again", badge.tx.text() == "VPN on · US" and btn.isEnabled() and not btn.busy(),
      (badge.tx.text(), btn.isEnabled(), btn.busy()))
check("profile B untouched (still unknown, no command)", ctl.vpn(b)[0] == "unknown" and not ctl.bridge.commands.get("cent002"), ctl.vpn(b))
# no answer: back to what the Manager knows after the timeout
btn_b.TIMEOUT = 0.5
btn_b.click()
pump(0.9)
check("no answer -> after the timeout the badge shows the known state again (unknown), icon enabled",
      badge_b.tx.text() == "VPN ? · Extension not connected" and btn_b.isEnabled() and not btn_b.busy() and len(ctl.bridge.commands.get("cent002", [])) == 1,
      (badge_b.tx.text(), btn_b.isEnabled(), ctl.bridge.commands.get("cent002")))
# reasons from the bridge
ctl.state[b.directory].update(vpn={"state": "unknown", "why": "ip check failed"}, vpn_t=time.time())
badge_b.set_state(*ctl.vpn(b), who=b.name)
check("bridge 'ip check failed' -> 'VPN ? · Proxy not answering' with the explanation in the tooltip", badge_b.tx.text() == "VPN ? · Proxy not answering"
      and "no answer" in badge_b.toolTip(), (badge_b.tx.text(), badge_b.toolTip()))
# v1.0.35: the page-context look's answers
ctl.state[b.directory].update(vpn={"state": "noinet", "why": "no internet through vpn", "pac_country": "NL"}, vpn_t=time.time())
badge_b.set_state(*ctl.vpn(b), who=b.name)
check("v1.0.35 bridge 'noinet' -> red 'VPN connected but no internet' + the Browsec tooltip (never 'VPN on')",
      ctl.vpn(b) == ("noinet", "No internet") and badge_b.tx.text() == "VPN connected but no internet"
      and "Browsec says connected, but nothing loads through its server. Reconnect Browsec or change its country." in badge_b.toolTip()
      and "#B42318" in badge_b.styleSheet(), (ctl.vpn(b), badge_b.tx.text(), badge_b.toolTip()))
ctl.state[b.directory].update(vpn={"state": "on", "country": "", "why": "country check blocked"}, vpn_t=time.time())
badge_b.set_state(*ctl.vpn(b), who=b.name)
check("v1.0.35 pages load, IP-country services blocked -> green 'VPN on' (country ?) with 'Connected, country check blocked' tooltip, not 'Proxy not answering'",
      ctl.vpn(b) == ("on", "") and badge_b.tx.text() == "VPN on" and "Connected, country check blocked" in badge_b.toolTip()
      and "#1F7A1F" in badge_b.styleSheet(), (ctl.vpn(b), badge_b.tx.text(), badge_b.toolTip()))
ctl.state[b.directory].update(vpn={"state": "on", "country": "NL", "via": "pac", "why": "country check blocked"}, vpn_t=time.time())
badge_b.set_state(*ctl.vpn(b), who=b.name)
check("v1.0.35 country from the VPN's proxy setup -> 'VPN on · NL'", badge_b.tx.text() == "VPN on · NL", badge_b.tx.text())
ctl.state[b.directory].update(vpn={"state": "unknown", "why": "no page check"}, vpn_t=time.time())
badge_b.set_state(*ctl.vpn(b), who=b.name)
check("v1.0.35 no hark.com tab to test page traffic -> 'VPN ? · No Hark tab to check' with how to fix it",
      badge_b.tx.text() == "VPN ? · No Hark tab to check" and "Open Hark in this profile" in badge_b.toolTip(), (badge_b.tx.text(), badge_b.toolTip()))
ctl.state[b.directory].update(vpn={"state": "off"}, vpn_t=time.time())
check("v1.0.35 VPN off stays 'off'", ctl.vpn(b) == ("off", ""), ctl.vpn(b))
ctl.windows.pop(b.directory)
check("browser not running -> 'Browser closed'", ctl.vpn(b) == ("unknown", "Browser closed"), ctl.vpn(b))
ctl.windows[b.directory] = [(1, "w", "", False)]
# placement: next to the badge on the Open card, the list row and the Multi-View tile header
src = {f: open(os.path.join(ROOT, "hark_manager", "ui", f), encoding="utf-8").read() for f in ("pages.py", "multiview.py")}
check("the refresh icon is placed right after the VPN badge on the Open card + row (pages) and the tile header (multiview)",
      src["pages.py"].count("VpnRefreshButton(page.ctl, lambda: self.p, self.vpn, 13)") == 2
      and "VpnRefreshButton(mv.ctl, lambda: mv.ctl.profile(self.dir), self.vpn, 14)" in src["multiview.py"])
check("read-only: the refresh only queues vpn_check (no proxy / VPN change command exists)",
      all(c["type"] == "vpn_check" for q in ctl.bridge.commands.values() for c in q))
print(f"SUMMARY {sum(R)}/{len(R)} PASS")
sys.exit(0 if all(R) else 1)
