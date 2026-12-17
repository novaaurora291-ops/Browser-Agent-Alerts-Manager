"""v1.0.41 compact VPN badge: shield + one short word + a small exit-country flag (globe when unknown); one fixed
width for every state; the full message (state, country name, which VPN, last check) in the tooltip.
Offscreen Qt, no profiles, no network. usage: python tests/test_vpn_badge.py"""
import os, sys, time
sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
R = []


def check(n, ok, ev=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"  -> {str(ev)[:600]}"), flush=True)


from PySide6.QtWidgets import QApplication   # noqa: E402
app = QApplication.instance() or QApplication([])
from hark_manager.ui import widgets as W   # noqa: E402
from hark_manager.ui.widgets import VpnBadge, flag_code, flag_pixmap   # noqa: E402

CASES = [  # state, info, short word, flag
    ("on", "US", "On", "US"), ("on", "US (hide.me)", "On", "US"), ("on", "", "On", "globe"), ("on", "(hide.me)", "On", "globe"),
    ("off", "", "Off", ""), ("noinet", "No internet", "No net", ""), ("notus", "NL", "Not US", "NL"),
    ("notus", "CH (hide.me)", "Not US", "CH"), ("notus", "PK", "Not US", "PK"), ("notus", "GB", "Not US", "GB"),
    ("notus", "DE", "Not US", "DE"), ("notus", "ZZ", "Not US", "globe"), ("notus", "BR", "Not US", "globe"),
    ("blocked", "VPN failed: x", "Blocked", ""), ("fbrun", "Switching to hide.me…", "Switching…", ""),
    ("fbrun", "Testing internet…", "Testing…", ""), ("fbrun", "Loading hide.me…", "Switching…", ""),
    ("fbfail", "Fallback VPN failed", "Failed", ""), ("fbfail", "Step 3 failed: Vpn", "Failed", ""),
    ("unknown", "Extension not connected", "Unknown", ""), ("unknown", "Browser closed", "Closed", ""),
    ("unknown", "No Hark tab to check", "Unknown", ""), ("unknown", "", "Unknown", "")]
for size in (13, 14):
    b = VpnBadge(size)
    b.show(); app.processEvents()
    widths, bad, words = set(), [], []
    for st, info, word, fl in CASES:
        b.set_state(st, info, who="C1", meta={"ext": "Browsec" if "hide.me" not in info else "hide.me", "t": time.time()})
        app.processEvents()
        widths.add((b.sizeHint().width(), b.width()))
        words.append(b.tx.text())
        if b.tx.text() != word or b.flag != fl or b.short_text != word:
            bad.append((st, info, b.tx.text(), b.flag))
        if b.fl.isVisibleTo(b) != bool(fl):
            bad.append((st, info, "flag visible", b.fl.isVisibleTo(b)))
        if b.tx.sizeHint().width() > b.tx.width() + 1 or b._fm.horizontalAdvance(word) > b.tx.width():
            bad.append((st, info, "cut", b.tx.width(), b._fm.horizontalAdvance(word)))
    b.set_checking(True); app.processEvents()
    widths.add((b.sizeHint().width(), b.width()))
    check(f"B1[{size}] checking shows 'Checking…' uncut", b.tx.text() == "Checking…" and b._fm.horizontalAdvance("Checking…") <= b.tx.width(), (b.tx.text(), b.tx.width()))
    b.set_checking(False); app.processEvents()
    check(f"B2[{size}] every state shows its short word + the right flag, uncut ({len(CASES)} states)", not bad, bad)
    check(f"B3[{size}] ONE width for every state (incl. Checking…)", len(widths) == 1, widths)
    w = list(widths)[0][0]
    a = b._fm.horizontalAdvance
    old_w = max(a(t) for t in ("VPN on · US (hide.me)", "Reconnecting Browsec…", "Fallback VPN failed", "VPN failed · traffic blocked")) + 4 + (size + 4) + 5 + 20
    check(f"B4[{size}] much narrower than v1.0.40 (<= 60% of the old width with the same font: {w} vs {old_w} px)", w <= 0.6 * old_w, (w, old_w))
    check(f"B5[{size}] no badge word contains 'VPN', 'hide.me' or a bare country code",
          all("VPN" not in x and "hide.me" not in x and x not in ("US", "NL", "CH", "PK") for x in words + ["Checking…"]), words)

b = VpnBadge(14)
b.set_state("on", "US (hide.me)", meta={"ext": "hide.me", "t": time.time()})
tip = b.toolTip()
check("T1 On via hide.me: tooltip has full text, state, country name + code, VPN hide.me, last check",
      tip.startswith("VPN on · US (hide.me)") and "State: On" in tip and "Country: United States (US)" in tip and "VPN: hide.me" in tip and "Last check: " in tip, tip)
b.set_state("on", "US", meta={"ext": "Browsec", "t": time.time()})
check("T2 On via Browsec: tooltip says VPN: Browsec + United States", "VPN: Browsec" in b.toolTip() and "Country: United States (US)" in b.toolTip(), b.toolTip())
b.set_state("notus", "NL", meta={"ext": "Browsec", "t": 0})
check("T3 Not US NL: tooltip 'Netherlands (NL)', 'Exit country is NL', locked to US; no last check when unknown",
      "Country: Netherlands (NL)" in b.toolTip() and "Exit country is NL" in b.toolTip() and "locked to United States" in b.toolTip() and "Last check" not in b.toolTip(), b.toolTip())
b.set_state("notus", "PK (hide.me)")
check("T4 Not US PK via hide.me: tooltip 'Pakistan (PK)' + 'VPN: hide.me'", "Country: Pakistan (PK)" in b.toolTip() and "VPN: hide.me" in b.toolTip(), b.toolTip())
b.set_state("on", "")
check("T5 On, country unknown: globe + tooltip 'Country: unknown'", b.flag == "globe" and "Country: unknown" in b.toolTip(), (b.flag, b.toolTip()))
b.set_state("noinet", "No internet")
check("T6 No net: red, tooltip 'VPN · No internet' + Browsec explanation", "#B42318" in b.styleSheet() and b.toolTip().startswith("VPN · No internet") and "nothing loads" in b.toolTip(), b.toolTip())
b.set_state("blocked", "VPN failed: hide.me")
check("T7 Blocked: red + kill switch tooltip + last attempt", "#B42318" in b.styleSheet() and "Kill switch ON" in b.toolTip() and "Last attempt: VPN failed: hide.me" in b.toolTip(), b.toolTip())
b.set_state("fbrun", "Switching to hide.me…")
check("T8 Switching: amber + the step in the tooltip", "#8A5300" in b.styleSheet() and "Switching to hide.me…" in b.toolTip(), b.toolTip())
b.set_state("unknown", "Extension not connected")
check("T9 Unknown: tooltip 'VPN ? · Extension not connected' + why", b.toolTip().startswith("VPN ? · Extension not connected") and "Stop + Play" in b.toolTip(), b.toolTip())
check("T10 text() keeps the full message (old API)", b.text() == "VPN ? · Extension not connected", b.text())
b.set_state("on", "US")
check("T11 accessible name: 'On US'", "On US" in b.accessibleName(), b.accessibleName())

# flags
check("F1 flag_code: US/NL/CH/PK/GB/DE/FR/JP/CA kept, lowercase ok, unknown/'' -> globe",
      [flag_code(x) for x in ("US", "nl", "CH", "PK", "GB", "DE", "FR", "JP", "CA", "ZZ", "", None, "BR")] ==
      ["US", "NL", "CH", "PK", "GB", "DE", "FR", "JP", "CA", "globe", "globe", "globe", "globe"])
from PySide6.QtGui import QColor   # noqa: E402
def px(cc, x, y):
    im = flag_pixmap(cc, 18, 12).toImage()
    return QColor(im.pixel(int(x * 2), int(y * 2)))
red, blue = px("US", 16, 7.8), px("US", 1.5, 1.5)
check("F2 US flag: red stripe (8th) at the right, blue canton at top left", red.red() > 150 and red.blue() < 100 and blue.blue() > 80 and blue.red() < 90, (red.name(), blue.name()))
nl_top, nl_bot = px("NL", 9, 1.5), px("NL", 9, 10.5)
check("F3 NL flag: red top, blue bottom", nl_top.red() > 140 and nl_bot.blue() > 100 and nl_bot.red() < 80, (nl_top.name(), nl_bot.name()))
ch_c, ch_e = px("CH", 9, 6), px("CH", 1.5, 1.5)
check("F4 CH flag: white cross centre, red corner", ch_c.red() > 230 and ch_c.green() > 230 and ch_e.red() > 180 and ch_e.green() < 80, (ch_c.name(), ch_e.name()))
pk_h, pk_f = px("PK", 2, 6), px("PK", 16.5, 10.5)
check("F5 PK flag: white hoist, green field", pk_h.green() > 230 and pk_f.green() > 40 and pk_f.red() < 30, (pk_h.name(), pk_f.name()))
g_c = flag_pixmap("ZZ", 18, 12).toImage()
check("F6 globe for unknown: drawn (some opaque pixels) and transparent corners", QColor(g_c.pixelColor(0, 0)).alpha() == 0 and
      any(g_c.pixelColor(x, 12).alpha() > 0 for x in range(36)), "")
for cc in W.FLAG_CODES:
    if flag_pixmap(cc).isNull():
        check(f"F7 flag {cc} draws", False)
check(f"F7 every bundled flag draws ({len(W.FLAG_CODES)}: {' '.join(W.FLAG_CODES)})", all(not flag_pixmap(c).isNull() for c in W.FLAG_CODES))
src = open(os.path.join(ROOT, "hark_manager", "ui", "widgets.py"), encoding="utf-8").read()
check("F8 no emoji flags (regional indicator characters) in the badge code", not any(0x1F1E6 <= ord(ch) <= 0x1F1FF for ch in src))
print(f"SUMMARY {sum(R)}/{len(R)} PASS")
sys.exit(0 if all(R) else 1)
