"""v1.0.37 VPN header: the badge + its refresh icon are the only VPN controls, and the header does not change width or
shift when the VPN state changes. Real Windows Qt (no offscreen), the real Controller + MainWindow with an isolated
APPDATA / LOCALAPPDATA, bridge port 48188, secrets in memory only (never Credential Manager), two managed test profiles
in the test folder that are never launched (no Cent, no Hark message). For every VPN state (VPN on . US (hide.me),
VPN on . US, VPN on, VPN off, VPN . No internet, VPN ? . <reason>, the fix steps, Fallback VPN failed, VPN checking...)
the Open-tab card header, the list row and the Live Multi-View tile header are refreshed and measured: badge width,
refresh icon / ••• / expand button positions, header minimum width; each state is grabbed (QWidget.grab()) and the
grabs are stacked into one picture with the state names.
  H1 no 'Reconnect VPN' / 'Use fallback VPN' / 'Back to Browsec' buttons; only the refresh icon next to the badge
  H2 badge width + every position identical in all states (card, row, tile); H3 grabs the same size
  H4 the refresh icon's tooltip; H5 the phone pages have no VPN controls
usage: python tests/vpn_header_e2e.py <code_root> <out_dir>"""
import json, os, re, shutil, sys, time
sys.stdout.reconfigure(encoding="utf-8")
ROOT, OUT = sys.argv[1], sys.argv[2]
assert "hbm38_test" in OUT.lower() or "hbm39_test" in OUT.lower() or "hbm40_test" in OUT.lower() or "hbm41_test" in OUT.lower() or "hbm42_test" in OUT.lower() or "hbm43_test" in OUT.lower() or "hbm44_test" in OUT.lower() or "hbm45_test" in OUT.lower() or "hbm46_test" in OUT.lower(), "isolated test dir only"
PORT = 48188
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
os.environ["APPDATA"] = os.path.join(OUT, "Roaming"); os.environ["LOCALAPPDATA"] = os.path.join(OUT, "Local")
os.environ["HBM_QSETTINGS_INI"] = os.path.join(OUT, "multiview_qsettings.ini")
os.environ["HBM_MUTE_SOUND"] = "1"
os.environ["HBM_BRIDGE_PORT"] = str(PORT)
sys.path.insert(0, ROOT)
R = []


def check(n, ok, ev=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"  -> {str(ev)[:900]}"), flush=True)


from hark_manager import config   # noqa: E402
config.BRIDGE_PORT = PORT
_mem = {}
config.get_secret = lambda n: _mem.get(n); config.set_secret = lambda n, v: _mem.__setitem__(n, v)
PROF = os.path.join(OUT, "profiles")
config.browser_profiles_dir = lambda: (os.makedirs(PROF, exist_ok=True), PROF)[1]
from hark_manager import bridge as bm   # noqa: E402
bm.BRIDGE_PORT = PORT
assert config.APPDATA.lower().startswith(OUT.lower()), config.APPDATA
os.makedirs(config.APPDATA, exist_ok=True); os.makedirs(config.LOCALDATA, exist_ok=True)
CENT = r"C:\Users\PC LINK\AppData\Local\CentBrowser\Application\chrome.exe"
TAGS = {"hdr001": "Header test A", "hdr002": "Header B"}
for t in TAGS:
    os.makedirs(os.path.join(PROF, t), exist_ok=True)
st = dict(config.DEFAULTS)
st.update(browser_exe=CENT, telegram_enabled=False, desktop_alerts=False, show_previews=False, usage_monitor=False, low_usage_sound=False,
          auto_handoff=False, restore_last_view=False, phone_link=False, update_check=False,
          managed_profiles=[{"id": t, "name": n, "exe": CENT, "data_dir": os.path.join(PROF, t), "created": time.time(), "tagged": True} for t, n in TAGS.items()])
json.dump(st, open(config.SETTINGS_PATH, "w", encoding="utf-8"))
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QPushButton   # noqa: E402
from PySide6.QtCore import QPoint   # noqa: E402
app = QApplication(sys.argv); app.setApplicationName(config.APP_TITLE); app.setQuitOnLastWindowClosed(False)
from hark_manager.ui import style, pages, multiview, widgets as W   # noqa: E402
from hark_manager import core   # noqa: E402
ctl = core.Controller(); style.apply_theme("light")
from hark_manager.ui.main_window import MainWindow   # noqa: E402
win = MainWindow(ctl); win.resize(1500, 950); win.show()


def pump(s):
    t = time.time() + s
    while time.time() < t:
        app.processEvents(); time.sleep(0.02)


pump(2)
p = next(x for x in ctl.profiles if x.tag == "hdr001")
win.open_multiview(); pump(1)
host = QWidget(); host.setWindowTitle("VPN header test"); lay = QVBoxLayout(host); lay.setSpacing(14)
card = pages.ProfileCard(win.profiles, p); card.setFixedWidth(600)
row = pages.ProfileRow(win.profiles, p); row.setFixedWidth(1100)
pane = multiview.Pane(win.mv, p.directory); pane.setFixedSize(760, 260)
for w in (card, row, pane):
    lay.addWidget(w)
lay.addStretch(1)
host.resize(1140, 1100); host.show(); pump(1.5)
BANNED = ("Reconnect VPN", "Use fallback VPN", "Back to Browsec", "Reconnecting…")


def buttons(w):
    return [b for b in w.findChildren(QPushButton) if b.isVisibleTo(host)]


heads = {"card": card, "row": row, "tile": pane.head}
STATES = [("on", "US (hide.me)"), ("on", "US"), ("on", ""), ("off", ""), ("noinet", "No internet"), ("unknown", "Extension not connected"),
          ("unknown", "No Hark tab to check"), ("unknown", "Proxy not answering"), ("fbrun", "Reconnecting Browsec…"), ("fbrun", "Loading hide.me…"),
          ("fbrun", "Trying Browsec…"), ("fbfail", "Fallback VPN failed"), ("checking", ""),
          ("notus", "NL"), ("blocked", ""), ("notus", "CH (hide.me)"), ("notus", "PK"), ("notus", "ZZ"), ("fbrun", "Testing internet…")]   # v1.0.39 US lock + kill switch states ('Fallback VPN failed (US unavailable)'
#   is no longer shown by the v1.0.39 Manager: the fast switch ends in 'VPN failed · traffic blocked' instead)
geo, shots, texts, bad_btn = {}, [], [], []
from PIL import Image, ImageDraw   # noqa: E402
for stt, info in STATES:
    if stt == "checking":
        for w in (card, row, pane):
            w.vpn.set_checking(True)
    else:
        ctl.vpn = (lambda s, i: (lambda prof: (s, i)))(stt, info)
        for w in (card, row, pane):
            w.vpn.set_checking(False)
        card.refresh(); row.refresh(); pane.refresh()
    pump(0.6)
    g = {}
    for k, w in (("card", card), ("row", row), ("tile", pane)):
        b, r = w.vpn, w.vpn_ref
        g[k] = (b.width(), b.mapTo(w, QPoint(0, 0)).x(), r.mapTo(w, QPoint(0, 0)).x())
    g["card_dots"] = card.dots.mapTo(card, QPoint(0, 0)).x()
    g["tile_exp"] = pane.b_exp.mapTo(pane, QPoint(0, 0)).x()
    g["tile_head_min"] = pane.head.minimumSizeHint().width()
    g["row_min"] = row.minimumSizeHint().width()
    g["card_min"] = card.minimumSizeHint().width()
    geo[f"{stt}:{info}"] = g
    texts.append((stt, info, pane.vpn.text(), pane.vpn.tx.text(), pane.vpn.flag))
    for k, w in heads.items():
        for bt in buttons(w):
            if bt.text() in BANNED or bt.accessibleName() in BANNED:
                bad_btn.append((stt, k, bt.text()))
    path = os.path.join(OUT, f"st_{len(shots):02d}.png")
    host.grab().save(path)
    shots.append((f"{stt} {info}".strip() + f"  ->  badge '{pane.vpn.tx.text()}' flag {pane.vpn.flag or '-'}", path))
tile_btns = sorted(b.objectName() or b.toolTip()[:20] for b in buttons(pane.head))
print("   tile header buttons:", tile_btns, flush=True)
print("   texts:", texts, flush=True)
check("H1 no 'Reconnect VPN' / 'Use fallback VPN' / 'Back to Browsec' button in the card, row or tile header in any state", not bad_btn, bad_btn)
check("H1 tile header buttons = Get Note, usage, the VPN refresh icon, the profile Refresh icon (v1.0.38, fixed size), Expand (nothing else)",
      tile_btns == ["link", "noteBtn", "recBtn", "usageBadge", "vpnRefresh"], tile_btns)
row_btns = sorted(b.objectName() for b in buttons(row) if "vpn" in b.objectName().lower() or "VPN" in b.text())
card_btns = sorted(b.objectName() for b in buttons(card) if "vpn" in b.objectName().lower() or "VPN" in b.text())
check("H1 card + row: the refresh icon is their only VPN button", row_btns == ["vpnRefresh"] and card_btns == ["vpnRefresh"], (row_btns, card_btns))
check("H1 v1.0.41 no state is cut on the tile badge (the short word is shown whole)", all(t[3] == pane.vpn.short_for(t[0] if t[0] != "checking" else "x", t[1]) or (t[0] == "checking" and t[3] == "Checking…") for t in texts), texts)
vals = list(geo.values())
diff = {k: sorted({json.dumps(v[k]) for v in vals}) for k in vals[0] if len({json.dumps(v[k]) for v in vals}) > 1}
check(f"H2 badge width + positions of badge / refresh icon / ••• / expand and the header minimum widths are identical in all {len(STATES)} states",
      not diff, diff)
print("   geometry (first state):", vals[0], flush=True)
sizes = {Image.open(pth).size for _n, pth in shots}
check("H3 every grab has the same size", len(sizes) == 1, sizes)
check("H4 refresh icon tooltip 'Check VPN (auto-fixes if needed)' on the card, row and tile",
      all(w.vpn_ref.toolTip() == "Check VPN (auto-fixes if needed)" for w in (card, row, pane)), [w.vpn_ref.toolTip() for w in (card, row, pane)])
check("H4 v1.0.41 the badge never shows 'VPN', 'hide.me' or a bare country code; the full text is the tooltip's first line",
      all("VPN" not in t[3] and "hide.me" not in t[3] and t[3] not in ("US", "NL", "CH", "PK") for t in texts), texts)
check("H6 v1.0.41 the badge is much narrower than v1.0.40 (<= 130 px; v1.0.40 was ~230 px)", all(v["tile"][0] <= 130 for v in geo.values()), vals[0]["tile"] if (vals := list(geo.values())) else "")
phone_hits = []
for dp, _dn, fns in os.walk(os.path.join(ROOT, "hark_manager")):
    for fn in fns:
        if fn.endswith((".html", ".js", ".css")) or (fn.endswith(".py") and "phone" in fn):
            txt = open(os.path.join(dp, fn), encoding="utf-8", errors="ignore").read()
            for x in ("Back to Browsec", "Use fallback VPN", "Reconnect VPN", "vpn_use_fallback", "vpn_back_to_browsec", "vpn_reconnect"):
                if x in txt:
                    phone_hits.append((fn, x))
check("H5 phone pages / phone server: no VPN buttons or VPN-changing calls", not phone_hits, phone_hits)
# one picture: for each state the card header line, the row header line and the tile header, labelled
def strip(im, k, w, y0, h):
    top = int((w.mapTo(host, QPoint(0, 0)).y() + y0) * k)
    left = int(w.mapTo(host, QPoint(0, 0)).x() * k)
    return im.crop((left, top, left + int(w.width() * k), top + int(h * k)))


crop = []
for name, pth in shots:
    im = Image.open(pth).convert("RGB")
    k = im.width / host.width()
    parts = []
    for w in (card, row):
        y = w.vpn.mapTo(w, QPoint(0, 0)).y()
        parts.append(strip(im, k, w, y - 10, w.vpn.height() + 20))
    parts.append(strip(im, k, pane, 0, pane.head.height()))
    crop.append((name, parts))
W_ = max(p.width for _n, ps in crop for p in ps)
H = sum(34 + sum(p.height + 6 for p in ps) for _n, ps in crop)
sheet = Image.new("RGB", (W_, H), "white")
d = ImageDraw.Draw(sheet); y = 0
for name, ps in crop:
    d.text((10, y + 10), name, fill=(20, 24, 29)); y += 34
    for pimg in ps:
        sheet.paste(pimg, (0, y)); y += pimg.height + 6
sheet_path = os.path.join(OUT, "header.png")
if sheet.width > 1400:
    sheet = sheet.resize((1400, int(sheet.height * 1400 / sheet.width)))
sheet.save(sheet_path, optimize=True)
print("   sheet:", sheet_path, sheet.size, flush=True)
print(f"SUMMARY {sum(R)}/{len(R)} PASS")
sys.stdout.flush()
os._exit(0 if all(R) else 1)
