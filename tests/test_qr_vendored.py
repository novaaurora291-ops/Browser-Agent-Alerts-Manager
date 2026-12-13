"""v1.0.28 Phone Link QR: the QR always renders, with or without the `qrcode` package.

  - `qrcode` blocked (import raises ImportError, as on a PC / EXE without it): the vendored qrcodegen draws the QR,
    qr_pixmap (Qt QImage + QPainter) makes the picture and OpenCV decodes it to the exact trycloudflare URL
  - `qrcode` present: both renderers decode to the URL (same QR version)
  - a failing renderer is logged with its exact exception and the next one is used
  - every renderer failing: RuntimeError, logged; the QR dialog then shows "Can't make the QR" (link still shown)
  - the QR dialog (offscreen Qt) shows a decodable QR while qrcode is blocked
usage: python tests/test_qr_vendored.py [code_root] [out_dir]   (needs PySide6 + opencv-python + numpy)"""
import os
import sys
import tempfile

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = sys.argv[2] if len(sys.argv) > 2 else tempfile.mkdtemp(prefix="hbm_qr_ut_")
os.makedirs(OUT, exist_ok=True)
TMP = tempfile.mkdtemp(prefix="hbm_qr_env_")
os.environ["APPDATA"] = os.path.join(TMP, "Roaming")
os.environ["LOCALAPPDATA"] = os.path.join(TMP, "Local")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
sys.path.insert(0, ROOT)

import cv2                                         # noqa: E402
import numpy as np                                 # noqa: E402

R = []


def check(name, ok, info=""):
    R.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {info!r}"), flush=True)


URLS = ["https://glossary-instead-delivered-plates.trycloudflare.com",
        "https://abc-def-ghi.trycloudflare.com/",
        "https://knowing-staying-mile-smart-extra-long-words-here.trycloudflare.com/?v=1.0.28-getnote"]

# ---- block the qrcode package: `import qrcode` raises ImportError ----
REAL = {k: v for k, v in sys.modules.items() if k == "qrcode" or k.startswith("qrcode.")}
for k in list(REAL):
    del sys.modules[k]
sys.modules["qrcode"] = None                       # import qrcode -> ImportError
try:
    import qrcode                                  # noqa: F401
    blocked = False
except ImportError:
    blocked = True
check("qrcode package blocked (import raises ImportError)", blocked)

from PySide6.QtWidgets import QApplication        # noqa: E402
app = QApplication.instance() or QApplication([])
from hark_manager import phone_link as pl          # noqa: E402
from hark_manager.ui import phone_ui                # noqa: E402

LOG = []


def decode_qimage(img):
    img = img.convertToFormat(img.Format.Format_RGB888)
    w, h = img.width(), img.height()
    bpl = img.bytesPerLine()
    arr = np.frombuffer(img.constBits(), np.uint8, bpl * h).reshape(h, bpl)[:, :w * 3].reshape(h, w, 3)
    data = cv2.QRCodeDetector().detectAndDecode(arr)[0]
    if not data and hasattr(cv2, "QRCodeDetectorAruco"):
        data = cv2.QRCodeDetectorAruco().detectAndDecode(arr)[0]
    return data


def decode_matrix(m, k=8, quiet=4):
    n = len(m) + 2 * quiet
    a = np.full((n * k, n * k), 255, np.uint8)
    for y, row in enumerate(m):
        for x, on in enumerate(row):
            if on:
                a[(y + quiet) * k:(y + quiet + 1) * k, (x + quiet) * k:(x + quiet + 1) * k] = 0
    return cv2.QRCodeDetector().detectAndDecode(a)[0]


for i, u in enumerate(URLS):
    LOG.clear()
    m = pl.qr_matrix(u, log=LOG.append)
    check(f"qrcode blocked: qr_matrix works for URL {i + 1} ({len(m)}x{len(m)} modules), nothing logged", m and not LOG, LOG)
    pm = phone_ui.qr_pixmap(u, 380)
    img = pm.toImage()
    if i == 0:
        img.save(os.path.join(OUT, "qr_blocked.png"))
    got = decode_qimage(img)
    check(f"qrcode blocked: qr_pixmap (QImage + QPainter) decodes with OpenCV to the exact URL {i + 1}", got == u, got)

# ---- the QR dialog while qrcode is blocked ----


from PySide6.QtCore import QObject, Signal       # noqa: E402


class FakePhone(QObject):
    changed = Signal()
    progress = Signal(int, int)

    def __init__(self, url):
        super().__init__()
        self.url, self.state, self.pin, self.error, self.dl = url, "live", "246810", "", (0, 0)


dlg = phone_ui.QrDialog(FakePhone(URLS[0]))
dlg.show()
app.processEvents()
qpm = dlg.qr.pixmap()
ok = qpm is not None and not qpm.isNull()
check("QR dialog (qrcode blocked): a QR picture, not \"Can't make the QR\"", ok and "Can't make" not in dlg.qr.text(), dlg.qr.text())
if ok:
    got = decode_qimage(qpm.toImage())
    check("QR dialog (qrcode blocked): its QR decodes to the exact URL", got == URLS[0], got)
dlg.grab().save(os.path.join(OUT, "qr_dialog_blocked.png"))
dlg.close()

# ---- a failing renderer is logged with its exception, the next one is used ----
orig = list(pl.QR_RENDERERS)


def broken(_t):
    raise ValueError("boom from test")


pl.QR_RENDERERS[:] = [("broken one", broken), orig[0]]
LOG.clear()
m = pl.qr_matrix(URLS[1], log=LOG.append)
check("failing renderer: logged with its exact exception, next renderer used",
      decode_matrix(m) == URLS[1] and any("broken one" in x and "ValueError('boom from test')" in x for x in LOG), LOG)

# ---- every renderer failing: RuntimeError + log, dialog falls back to the link ----
pl.QR_RENDERERS[:] = [("broken one", broken), orig[1]]       # qrcode blocked -> ImportError
LOG.clear()
try:
    pl.qr_matrix(URLS[1], log=LOG.append)
    raised = ""
except RuntimeError as e:
    raised = str(e)
check("all renderers fail: RuntimeError naming each failure; the blocked package's ImportError logged",
      "broken one" in raised and "Error('import of qrcode" in raised and any("import of qrcode" in x for x in LOG), (raised, LOG))
dlg = phone_ui.QrDialog(FakePhone(URLS[1]))
app.processEvents()
check("all renderers fail: dialog says \"Can't make the QR\" and still shows the link",
      "Can't make the QR" in dlg.qr.text() and dlg.url.text() == URLS[1], (dlg.qr.text(), dlg.url.text()))
dlg.close()
pl.QR_RENDERERS[:] = orig

# ---- qrcode present (when installed) ----
del sys.modules["qrcode"]
sys.modules.update(REAL)
try:
    import qrcode                                  # noqa: F401
    have = True
except ImportError:
    have = False
if have:
    for i, u in enumerate(URLS):
        a = pl._qr_lib(u)
        b = pl._qr_vendored(u)
        check(f"qrcode present: qrcode package matrix decodes to URL {i + 1}", decode_matrix(a) == u, decode_matrix(a))
        # both are valid QR codes of the same version; the mask pattern each encoder picks may differ
        check(f"qrcode present: vendored matrix decodes to URL {i + 1}, same QR version as the package's",
              decode_matrix(b) == u and len(a) == len(b), (len(a), len(b)))
    LOG.clear()
    pm = phone_ui.qr_pixmap(URLS[0], 380)
    pm.toImage().save(os.path.join(OUT, "qr_present.png"))
    check("qrcode present: qr_pixmap decodes to the exact URL", decode_qimage(pm.toImage()) == URLS[0])
else:
    print("NOT RUN qrcode present checks: the qrcode package is not installed for this Python", flush=True)

lic = os.path.join(ROOT, "hark_manager", "vendor", "LICENSE-qrcodegen.txt")
check("vendored qrcodegen keeps its MIT license file", os.path.isfile(lic) and "MIT" in open(lic, encoding="utf-8").read())
print(f"SUMMARY {sum(R)}/{len(R)} PASS  (pictures in {OUT})", flush=True)
sys.exit(0 if all(R) else 1)
