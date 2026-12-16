r"""v1.0.36 automatic VPN fallback: when Browsec says "connected" but a profile has no internet, switch THAT profile to
"hide.me Proxy" (Chrome Web Store id ohjocgmpmlfahafbipehkhbaacoemojp, EVENTURE LIMITED), and back on request.

Why this way (tested on Cent 5.3, see tests/vpn_fallback_e2e.py):
- Install: no extension may script the Web Store page or press its native "Add extension" dialog, and the Manager's
  profiles run without remote debugging. So the Manager downloads the store CRX once (clients2.google.com update
  service), unpacks it to TOOL_DIR\vpn_fallback\hideme with the store public key as manifest "key" (the unpacked copy
  keeps the store id) and adds that folder to the profile's --load-extension list next to the bridge = one relaunch.
- Connect: Chrome lets no extension script or debug another extension's pages, and hide.me has no external API. Our
  copy of its popup page gets one extra script (hbm_auto.js): opened as a tab with ?hbm_auto=1 by the bridge it picks a
  free location and switches the proxy on through hide.me's own background messages, checks a real page load through
  the proxy, and writes its progress into the tab title for the bridge to read.
hide.me free plan: no account, no sign-up, no data cap; free locations (Dec 2026, from its server list): USA,
Netherlands, Switzerland. Connect = chrome.proxy fixed_servers SOCKS5 (no proxy password). The user tested it by
hand on his own PC (Dec 2026) and picked it.

The steps for one profile (auto: Settings > VPN > Auto fallback VPN, default ON):
  bad VPN badge (no internet / VPN ?) for >= 20 s -> real internet test (2 tries, ~10 s apart) -> still failing:
  Reconnect Browsec once -> test -> still failing: hide.me in (relaunch when it is not loaded yet; never while a Hark
  reply streams), Browsec off, hide.me on + connected (Browsec's country when hide.me has it free, else USA) -> test ->
  "VPN on . XX (hide.me)" or red "Fallback VPN failed" + notification (and Browsec back on).
  At most ONE attempt per profile per 10 minutes; every step is logged ("vpn fallback <tag>: ...").

v1.0.37: no VPN buttons in the header any more. The badge's refresh icon runs the SAME steps now (start_check), without
the 10-minute wait: fresh look + internet test; no internet -> Browsec reconnect once -> hide.me (only when Auto
fallback VPN is ON; OFF = test + Browsec reconnect only). On hide.me a click first tries Browsec again (hide.me off,
Browsec on, internet test): Browsec works -> it stays on Browsec; else back to hide.me.

v1.0.38: the Refresh recovery (master Refresh / the refresh icon) runs these steps VISIBLY (start_check(visible=True):
each bridge step opens its page as the active tab of that profile) and with need_vpn=True: a VPN that is OFF / not
holding the proxy (internet works without it) is fixed too (Browsec reconnect, then hide.me) instead of "internet works".
Every step is also written to the profile's recovery log (Controller.rec_log)."""
import base64
import hashlib
import io
import json
import os
import shutil
import struct
import threading
import time
import urllib.request
import zipfile

from . import config
from .config import log

HIDEME_ID = "ohjocgmpmlfahafbipehkhbaacoemojp"
HIDEME_NAME = "hide.me"
CRX_URL = ("https://clients2.google.com/service/update2/crx?response=redirect&prodversion={ver}"
           "&acceptformat=crx2,crx3&x=id%3D" + HIDEME_ID + "%26uc")
PATCH_VER = "3"                      # bump when hbm_auto.js changes: the unpacked copy is patched again
COOLDOWN = 600                       # one fallback attempt per profile per 10 minutes
BAD_FOR = 20                         # a bad badge must last this long before the internet test (no blips)
OK_QUIET = 180                       # after a test said "internet works": no new test for 3 minutes
JOB_TIMEOUT = {"vpn_nettest": 75, "vpn_fallback": 170, "vpn_back": 60}
RELAUNCH_WAIT = 120
STREAM_WAIT = 600                    # wait at most this long for a streaming Hark reply before giving up this round
# badge reasons that mean "a VPN proxy is set but nothing was verified through it" (the bridge can act on these)
BAD_UNKNOWN = {"Proxy not answering", "Not verified", "No Hark tab to check", "Check failed"}


def tool_dir():
    return os.path.join(config.TOOL_DIR, "vpn_fallback")


def ext_dir():
    return os.path.join(tool_dir(), "hideme")


# ---------------- package: download + unpack + patch ----------------
def _varint(b, i):
    r = s = 0
    while True:
        c = b[i]
        i += 1
        r |= (c & 0x7f) << s
        s += 7
        if c < 0x80:
            return r, i


def _fields(b):
    i, out = 0, []
    while i < len(b):
        k, i = _varint(b, i)
        f, t = k >> 3, k & 7
        if t == 2:
            n, i = _varint(b, i)
            out.append((f, b[i:i + n]))
            i += n
        elif t == 0:
            v, i = _varint(b, i)
            out.append((f, v))
        else:
            raise ValueError(f"crx header wire type {t}")
    return out


def crx_id(pub):
    h = hashlib.sha256(pub).hexdigest()[:32]
    return "".join(chr(ord("a") + int(c, 16)) for c in h)


def unpack_crx(data, out):
    """CRX3 -> folder; manifest "key" = the store public key (same extension id when loaded unpacked)."""
    if data[:4] != b"Cr24":
        raise ValueError("not a CRX file")
    ver, hl = struct.unpack("<II", data[4:12])
    if ver != 3:
        raise ValueError(f"CRX version {ver}")
    hdr, z = data[12:12 + hl], data[12 + hl:]
    keys = [w for f, v in _fields(hdr) if f in (2, 3) for g, w in _fields(v) if g == 1]
    pub = next((k for k in keys if crx_id(k) == HIDEME_ID), None)
    if not pub:
        raise ValueError("CRX is not signed by hide.me's store key")
    tmp = out + ".new"
    shutil.rmtree(tmp, ignore_errors=True)
    zipfile.ZipFile(io.BytesIO(z)).extractall(tmp)
    mf = os.path.join(tmp, "manifest.json")
    with open(mf, encoding="utf-8-sig") as f:
        m = json.load(f)
    m["key"] = base64.b64encode(pub).decode()
    m.pop("update_url", None)
    with open(mf, "w", encoding="utf-8") as f:
        json.dump(m, f, indent=2)
    shutil.rmtree(os.path.join(tmp, "_metadata"), ignore_errors=True)   # store hashes: our copy has one changed file
    _patch(tmp)
    shutil.rmtree(out, ignore_errors=True)
    os.replace(tmp, out)
    return m.get("version", "")


def _patch(d):
    pop = os.path.join(d, "popup.html")
    with open(pop, encoding="utf-8") as f:
        html = f.read()
    tag = '<script src="./hbm_auto.js"></script>'
    if tag not in html:
        html = html.replace("</body>", tag + "\n</body>") if "</body>" in html else html + tag
        with open(pop, "w", encoding="utf-8") as f:
            f.write(html)
    with open(os.path.join(d, "hbm_auto.js"), "w", encoding="utf-8") as f:
        f.write(HBM_AUTO_JS)
    with open(os.path.join(d, ".hbm_patch"), "w") as f:
        f.write(PATCH_VER)


def package_ready(d=None):
    d = d or ext_dir()
    try:
        with open(os.path.join(d, ".hbm_patch")) as f:
            ok = f.read().strip() == PATCH_VER
        return ok and os.path.isfile(os.path.join(d, "manifest.json")) and os.path.isfile(os.path.join(d, "hbm_auto.js"))
    except OSError:
        return False


def ensure_package(fetch=None, chromium="131.0.0.0"):
    """The unpacked, patched hide.me folder (downloaded once). Returns (dir, error)."""
    d = ext_dir()
    if package_ready(d):
        return d, ""
    os.makedirs(tool_dir(), exist_ok=True)
    crx = os.path.join(tool_dir(), "hideme.crx")
    try:
        data = b""
        if os.path.isfile(crx):
            data = open(crx, "rb").read()
        if not data.startswith(b"Cr24"):
            data = (fetch or _fetch)(CRX_URL.format(ver=chromium))
            if not data.startswith(b"Cr24"):
                return "", "the Chrome Web Store did not send the hide.me package"
            with open(crx, "wb") as f:
                f.write(data)
        try:
            v = unpack_crx(data, d)
        except (ValueError, zipfile.BadZipFile) as e:
            # a cut download (it is ~3 MB) is not kept: next try downloads it again
            try:
                os.remove(crx)
            except OSError:
                pass
            return "", f"hide.me package broken ({e}); it is downloaded again next time"
        log(f"vpn fallback: hide.me {v} unpacked to {d} (store id kept, Hark auto-connect page added)")
        return d, ""
    except Exception as e:
        log(f"vpn fallback: hide.me package failed: {e}")
        return "", f"hide.me package: {e}"


def _fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 HarkBrowserManager"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return r.read()


# ---------------- the per-profile steps ----------------
class Fallback:
    """Runs on the Controller's Qt thread (tick() every few seconds + on_job() from bridge reports).
    ctl gives: settings, profiles, vpn(p), vpn_raw(p), is_working(p), bridge_seen(p, within), bridge_key(p),
    bridge.queue_command, tab_urls(dir), stop_profile(p), open_in(p, url, extra=), vpn_alert(dir, text), changed()."""

    def __init__(self, ctl, now=time.time):
        self.ctl, self.now = ctl, now
        self.fb = {}                      # profile dir -> run record
        self.pkg = {"busy": False, "dir": "", "err": ""}

    # ----- persisted per-profile facts (settings "vpn_fallback": {tag: {...}}) -----
    def rec(self, p):
        allr = self.ctl.settings["vpn_fallback"] or {}
        return dict(allr.get(p.tag) or {})

    def save_rec(self, p, **kw):
        allr = dict(self.ctl.settings["vpn_fallback"] or {})
        r = dict(allr.get(p.tag) or {})
        r.update(kw)
        allr[p.tag] = r
        self.ctl.settings["vpn_fallback"] = allr
        try:
            self.ctl.settings.save()
        except Exception:
            pass

    def active(self, p):
        """This profile should load hide.me (it was switched to it and not back yet)."""
        return bool(self.rec(p).get("active")) and package_ready()

    def launch_dirs(self, p, bridge_dir):
        if self.active(p):
            return [bridge_dir, ext_dir()]
        return bridge_dir

    def auto_on(self):
        v = self.ctl.settings["vpn_auto_fallback"]
        return True if v is None else bool(v)

    def log(self, p, msg):
        log(f"vpn fallback {p.tag}: {msg}")
        w = getattr(self.ctl, "rec_log", None)        # v1.0.38: the profile's recovery log file too
        if w is not None:
            try:
                r = self.fb.get(p.directory) or {}
                w(p, ("[visible] " if r.get("visible") else "[auto] " if not r.get("manual") else "") + "VPN: " + msg)
            except Exception:
                pass

    def run(self, p):
        return self.fb.get(p.directory) or {}

    def busy(self, p):
        return (self.run(p).get("phase") or "idle") not in ("idle", "on", "failed")

    def badge(self, p):
        """(state, info) override for the VPN badge while a run is busy or after it failed, else None."""
        r = self.run(p)
        ph = r.get("phase") or "idle"
        if ph in ("idle", "on"):
            return None
        if ph == "test" and r.get("manual"):
            return None                       # the refresh icon's own test: the badge says "VPN checking…"
        if ph in ("failed", "failed_back"):
            st, _info = self.ctl.vpn_base(p)
            if st == "on":                    # the VPN works again (user fixed it): the red note goes
                return None
            return "fbfail", r.get("msg") or "Fallback VPN failed"
        return "fbrun", r.get("msg") or "Switching VPN…"

    # ----- entry points -----
    def start_check(self, p, visible=False, need_vpn=False):
        """v1.0.37 the VPN badge's refresh icon (the user clicked it): the same steps as the automatic watcher, now,
        without the 10-minute wait. Returns 'busy' (a run is already going: the icon follows it), 'look' (browser or
        bridge not reachable: the caller asks one read-only look), 'browsec' (on hide.me: tries Browsec first) or
        'test' (fresh look + real internet test; the fix steps follow only when it fails)."""
        if self.busy(p):
            self.log(p, "manual check: a run is already going (the refresh icon follows it)")
            return "busy"
        if not self.ctl.bridge_seen(p, 75):
            return "look"
        now = self.now()
        r = self.fb.setdefault(p.directory, {"phase": "idle"})
        r.update({"manual": True, "t": now, "bad_since": 0, "ok_at": 0, "end_t": 0, "relaunched": False, "job": "",
                  "visible": bool(visible), "need_vpn": bool(need_vpn), "fixes": 0, "why": ""})
        holder = self.ctl.vpn_holder(p)
        if holder == HIDEME_NAME or (not holder and self.rec(p).get("active") and r.get("phase") == "on"):
            self.log(p, "manual check (refresh icon): on hide.me -> trying Browsec first (hide.me off, Browsec on, internet test)")
            r.update({"phase": "try_browsec", "msg": "Trying Browsec…"})
            r["fixes"] = r.get("fixes", 0) + 1
            self._job(p, "vpn_back")
            self.ctl.changed_soon()
            return "browsec"
        self.log(p, "manual check (refresh icon): fresh VPN look + real internet test (no 10-min wait)")
        r.update({"phase": "test", "msg": "Testing internet…"})
        self.ctl.vpn_check(p)
        self._job(p, "vpn_nettest", tries=2)
        self.ctl.changed_soon()
        return "test"

    def done_since(self, p, t0):
        """The run that the refresh icon clicked at t0 started or joined is over."""
        return not self.busy(p) and float(self.run(p).get("end_t") or 0) >= t0

    def _mark_end(self, p):
        r = self.fb.get(p.directory)
        if r and not self.busy(p) and float(r.get("end_t") or 0) < float(r.get("t") or 0):
            r["end_t"] = self.now()

    def tick(self):
        for p in list(self.ctl.profiles):
            try:
                self._tick(p)
            except Exception as e:
                self.log(p, f"error: {e}")
            self._mark_end(p)

    def _tick(self, p):
        r = self.fb.setdefault(p.directory, {"phase": "idle"})
        now = self.now()
        ph = r.get("phase", "idle")
        # a step waiting for the bridge that never answered
        if r.get("job") and now - r.get("job_t", now) > JOB_TIMEOUT.get(r["job"], 90):
            self.log(p, f"{r['job']}: no answer from the bridge in time")
            self._on_result(p, r["job"], {"ok": False, "err": "no answer from the bridge"})
            return
        if ph == "reconnect":
            rc = self.ctl.vpn_reconnect_result(p, r.get("rc_t", now))
            if rc is not None or now - r.get("rc_t", now) > 60:
                self.log(p, f"Browsec reconnect: {rc or 'no answer'}")
                r["phase"] = "reconnect_test"
                self._job(p, "vpn_nettest", tries=2)
            return
        if ph == "wait_idle":
            if not self.ctl.is_working(p):
                self._relaunch(p)
            elif now - r.get("t", now) > STREAM_WAIT:
                self._fail(p, "a Hark reply kept streaming; hide.me was not loaded (needs a restart of this profile)")
            return
        if ph == "relaunch_wait":
            st = self.ctl.state.get(p.directory) or {}
            if st.get("t", 0) > r.get("t", now) + 3 and self.ctl.bridge_seen(p, 30):
                self.log(p, "profile back with hide.me loaded")
                self._fallback(p, relaunched=True)
            elif now - r.get("t", now) > RELAUNCH_WAIT:
                self._fail(p, "profile did not come back after the restart")
            return
        if ph == "package":
            if not self.pkg["busy"]:
                if self.pkg["dir"]:
                    self._fallback(p)
                else:
                    self._fail(p, self.pkg["err"] or "hide.me could not be downloaded")
            return
        if ph not in ("idle", "on", "failed"):
            return
        # ---- watch for a bad VPN ----
        if not self.auto_on():
            r["bad_since"] = 0
            return
        if not self.ctl.bridge_seen(p, 75):
            r["bad_since"] = 0
            return
        st, info = self.ctl.vpn_base(p)
        bad = st == "noinet" or (st == "unknown" and info in BAD_UNKNOWN)
        if not bad:
            r["bad_since"] = 0
            return
        if not r.get("bad_since"):
            r["bad_since"] = now
            return
        if now - r["bad_since"] < BAD_FOR:
            return
        if now - r.get("ok_at", 0) < OK_QUIET:
            return
        last = float(self.rec(p).get("last_attempt") or 0)
        if now - last < COOLDOWN:
            if not r.get("cool_logged") or now - r["cool_logged"] > 120:
                r["cool_logged"] = now
                self.log(p, f"VPN still bad ({st} {info}) but the last attempt was {int(now - last)} s ago: waiting (max one per 10 min)")
            return
        self.log(p, f"VPN badge {st} ({info}) for {int(now - r['bad_since'])} s: real internet test")
        r.update({"phase": "test", "t": now, "manual": False, "msg": "Testing internet…", "visible": False, "need_vpn": False, "fixes": 0})
        self._job(p, "vpn_nettest", tries=2)
        self.ctl.changed_soon()

    # ----- bridge answers -----
    def on_job(self, p, job):
        r = self.fb.get(p.directory) or {}
        if job.get("type") != r.get("job"):
            self.log(p, f"answer {job.get('type')} ignored (waiting for {r.get('job') or 'nothing'})")
            return
        self._on_result(p, job["type"], job)
        self._mark_end(p)

    def _on_result(self, p, typ, res):
        r = self.fb.setdefault(p.directory, {"phase": "idle"})
        r["job"] = ""
        ph = r.get("phase")
        now = self.now()
        ok = bool(res.get("ok"))
        if typ == "vpn_nettest":
            tries = "; ".join(f"{x.get('via', '')}:{'ok' if x.get('net') else (x.get('why') or 'fail')}" for x in (res.get("tries") or []))
            self.log(p, f"internet test ({ph}): {'OK' if ok else 'FAILED'} [{tries or res.get('err', '')}]")
            if ph == "test" and ok and r.get("need_vpn") and self.ctl.vpn_base(p)[0] != "on":
                # v1.0.38 Refresh recovery: the internet works but the VPN is not connected -> fix the VPN
                ok = False
                self.log(p, f"internet works but the VPN is not connected ({' '.join(x for x in self.ctl.vpn_base(p) if x)}): fixing the VPN")
            if ph == "test":
                if ok:
                    r.update({"phase": "idle", "ok_at": now, "bad_since": 0})
                    self.log(p, "internet works in this profile: no fallback (badge only)")
                else:
                    self.save_rec(p, last_attempt=now)
                    holder = (self.ctl.vpn_raw(p) or {}).get("ext") or ""
                    if holder == HIDEME_NAME:
                        self.log(p, "the profile already uses hide.me: reconnecting it")
                        self._fallback(p)
                    else:
                        rc_t = self.ctl.vpn_reconnect(p, visible=True) if r.get("visible") else self.ctl.vpn_reconnect(p)
                        r.update({"phase": "reconnect", "rc_t": rc_t, "msg": "Reconnecting Browsec…"})
                        r["fixes"] = r.get("fixes", 0) + 1
                        self.log(p, "step 1: reconnect Browsec (off/on)")
            elif ph == "reconnect_test":
                if ok and r.get("need_vpn") and self.ctl.vpn_base(p)[0] != "on":
                    ok = False
                    self.log(p, "internet works after the Browsec reconnect but the VPN is still not connected")
                if ok:
                    r.update({"phase": "idle", "ok_at": now, "bad_since": 0})
                    self.log(p, "Browsec reconnect fixed it: no fallback")
                elif not self.auto_on():
                    r.update({"phase": "idle", "msg": "", "bad_since": 0, "why": "Browsec reconnect did not fix it; Auto fallback VPN (hide.me) is OFF"})
                    self.log(p, "still no internet after the Browsec reconnect; Auto fallback VPN is OFF: hide.me not used")
                else:
                    self.log(p, "step 2: still no internet after the Browsec reconnect -> hide.me")
                    self._fallback(p)
            elif ph == "browsec_test":
                if ok:
                    r.update({"phase": "idle", "ok_at": now, "bad_since": 0, "msg": ""})
                    self.save_rec(p, active=False)
                    self.log(p, "manual check: Browsec works again -> staying on Browsec (hide.me off, not loaded on the next start)")
                else:
                    self.log(p, "manual check: Browsec still has no internet -> back to hide.me")
                    self._fallback(p)
            elif ph == "fallback_test":
                if ok:
                    v = self.ctl.vpn_raw(p) or {}
                    r.update({"phase": "on", "msg": "", "bad_since": 0, "ok_at": now})
                    self.save_rec(p, active=True, on_at=now)
                    self.log(p, f"DONE: internet back through hide.me ({v.get('country') or r.get('country') or '?'})")
                else:
                    self.log(p, "hide.me connected but the internet test still fails")
                    self._fail(p, "hide.me connected but nothing loads")
            self.ctl.changed_soon()
            return
        if typ == "vpn_fallback":
            for s in res.get("steps") or []:
                self.log(p, f"  {s}")
            if res.get("need_install") and not r.get("relaunched"):
                self._install(p)
                return
            if ok:
                r.update({"phase": "fallback_test", "country": res.get("country", ""), "msg": "Testing hide.me…"})
                self.log(p, f"hide.me connected ({res.get('country') or '?'}{', wanted ' + res['wanted'] if res.get('wanted') and res.get('wanted') != res.get('country') else ''}): internet test")
                self._job(p, "vpn_nettest", tries=2)
            else:
                self._fail(p, f"hide.me: {res.get('err') or res.get('state') or 'did not connect'}", back=True)
            return
        if typ == "vpn_back" and ph == "try_browsec":
            self.log(p, f"manual check: hide.me off, Browsec on: {res}")
            if ok:
                r.update({"phase": "browsec_test", "msg": "Testing Browsec…"})
                self._job(p, "vpn_nettest", tries=2)
            else:
                self.log(p, "manual check: Browsec could not be turned on -> back to hide.me")
                self._fallback(p)
            self.ctl.changed_soon()
            return
        if typ == "vpn_back":
            self.log(p, f"back to Browsec: {res}")
            r.update({"phase": "idle", "msg": "", "bad_since": 0, "ok_at": now if res.get("ok") else 0})
            if ph == "failed_back":
                r["phase"] = "failed"
            self.ctl.vpn_check(p)
            self.ctl.changed_soon()

    # ----- steps -----
    def _job(self, p, typ, **kw):
        r = self.fb.setdefault(p.directory, {"phase": "idle"})
        r["job"], r["job_t"] = typ, self.now()
        cmd = {"type": typ, "id": f"{typ}-{int(self.now() * 1000)}"}
        if r.get("visible"):
            cmd["visible"] = True          # v1.0.38: the user's Refresh click: the step's page is the active tab
        cmd.update(kw)
        self.ctl.bridge.queue_command(self.ctl.bridge_key(p), cmd)

    def _fallback(self, p, relaunched=False):
        r = self.fb.setdefault(p.directory, {"phase": "idle"})
        if not package_ready():
            if not self.pkg["busy"]:
                self._get_package()
            r.update({"phase": "package", "msg": "Getting hide.me…"})
            self.log(p, "getting the hide.me package (download once)")
            return
        v = self.ctl.vpn_raw(p) or {}
        cc = (v.get("country") or v.get("pac_country") or self.rec(p).get("country") or "").upper()
        if (v.get("ext") or "") != HIDEME_NAME and len(cc) == 2:
            self.save_rec(p, country=cc)
        r.update({"phase": "fallback", "msg": "Connecting hide.me…", "relaunched": relaunched or r.get("relaunched", False)})
        r["fixes"] = r.get("fixes", 0) + 1
        self.log(p, f"step 3: Browsec off, hide.me on + connect (country {cc or 'any'})")
        self._job(p, "vpn_fallback", country=cc if len(cc) == 2 else "")
        self.ctl.changed_soon()

    def _install(self, p):
        r = self.fb[p.directory]
        self.save_rec(p, active=True)
        if self.ctl.is_working(p):
            r.update({"phase": "wait_idle", "t": self.now(), "msg": "Waiting for reply…"})
            self.log(p, "hide.me not loaded yet; a Hark reply is streaming: waiting before the restart")
            return
        self._relaunch(p)

    def _relaunch(self, p):
        r = self.fb[p.directory]
        urls = self.ctl.tab_urls(p.directory) or ["https://hark.com/chat"]
        r.update({"phase": "relaunch", "t": self.now(), "urls": urls, "msg": "Loading hide.me…"})
        self.log(p, f"restart with hide.me (it has no internet anyway); reopening {len(urls)} tab(s): {urls[0]}")
        self.ctl.stop_profile(p)

    def on_stop_done(self, d, ok, msg):
        r = self.fb.get(d) or {}
        if r.get("phase") != "relaunch":
            return
        p = self.ctl.profile(d)
        if p is None:
            return
        urls = r.get("urls") or ["https://hark.com/chat"]
        if not ok:
            self.log(p, f"restart: stop failed ({msg})")
            self._fail(p, f"could not restart the profile ({msg})")
            return
        r.update({"phase": "relaunch_wait", "t": self.now(), "relaunched": True})
        self.ctl.open_in(p, urls[0], extra=urls[1:])
        self.log(p, "restart: launched with the bridge + hide.me")

    def _get_package(self):
        self.pkg.update(busy=True, dir="", err="")

        def work():
            d, err = ensure_package()
            self.pkg.update(busy=False, dir=d, err=err)
        threading.Thread(target=work, daemon=True).start()

    def prefetch(self):
        """Settings ON at start-up: have the package ready before it is needed (download only, nothing loaded)."""
        if self.auto_on() and not package_ready() and not self.pkg["busy"]:
            self._get_package()

    def _fail(self, p, why, back=False):
        r = self.fb.setdefault(p.directory, {"phase": "idle"})
        r.update({"phase": "failed", "msg": "Fallback VPN failed", "why": why, "t": self.now(), "job": ""})
        self.log(p, f"FAILED: {why}")
        try:
            self.ctl.vpn_alert(p.directory, f"{p.name}: fallback VPN failed - {why}")
        except Exception:
            pass
        if back:
            # leave the profile as it was: hide.me off, Browsec on again
            r["phase"] = "failed_back"
            self.log(p, "putting Browsec back on")
            self.save_rec(p, active=False)
            self._job(p, "vpn_back")
        self.ctl.changed_soon()


HBM_AUTO_JS = r"""// Hark Browser Manager (v1.0.36): added by the Manager to ITS OWN unpacked copy of "hide.me Proxy" (Chrome Web Store
// id ohjocgmpmlfahafbipehkhbaacoemojp). Does nothing unless this popup page was opened as a tab with ?hbm_auto=1 (the
// Manager's VPN fallback, through the profile's Hark Bridge). Then it does what a person does in the popup - pick a
// free location, switch the proxy on - through hide.me's own background messages ("refresh_servers",
// "connect_proxy"), and writes its progress into the tab title ("HBM:<state>:<detail>") for the bridge to read.
// hide.me free plan: no account, no data cap; free locations (Dec 2026): USA, Netherlands, Switzerland (SOCKS5).
// "connected" is reported ONLY when hide.me holds the proxy, shows no error, AND a real page load through it works
// (hark.com + an IP lookup for the exit country). Otherwise the next free location is tried (max 3), then "fail".
(function () {
  const q = new URLSearchParams(location.search);
  if (q.get("hbm_auto") !== "1") return;
  const ID_OF = { US: "usa", NL: "netherlands", CH: "switzerland", DE: "germany", CA: "canada", SG: "singapore" };
  const CC_OF = { usa: "US", united_states: "US", netherlands: "NL", switzerland: "CH", germany: "DE", canada: "CA", singapore: "SG" };
  const asked = (q.get("cc") || "").toUpperCase();
  const t0 = Date.now(), LIMIT = 110000;
  const say = (s, d) => { document.title = "HBM:" + s + (d ? ":" + String(d).replace(/[\r\n]+/g, " ").slice(0, 160) : ""); };
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const msg = m => new Promise(r => {
    const tm = setTimeout(() => r(null), 25000);
    try { chrome.runtime.sendMessage(m, x => { void chrome.runtime.lastError; clearTimeout(tm); r(x || null); }); } catch (e) { clearTimeout(tm); r(null); }
  });
  // hide.me keeps its state in storage.sync (storage.local when sync fails), like its own Utils.getStorage
  const get = k => new Promise(r => {
    try {
      chrome.storage.sync.get([k], i => {
        if (chrome.runtime.lastError) return chrome.storage.local.get([k], j => { void chrome.runtime.lastError; r(j ? j[k] : undefined); });
        r(i ? i[k] : undefined);
      });
    } catch (e) { r(undefined); }
  });
  const set = o => new Promise(r => {
    try { chrome.storage.sync.set(o, () => { if (chrome.runtime.lastError) chrome.storage.local.set(o, () => { void chrome.runtime.lastError; r(); }); else r(); }); } catch (e) { r(); }
  });
  const del = k => new Promise(r => { try { chrome.storage.sync.remove([k], () => { void chrome.runtime.lastError; chrome.storage.local.remove([k], () => { void chrome.runtime.lastError; r(); }); }); } catch (e) { r(); } });
  const proxy = () => new Promise(r => { try { chrome.proxy.settings.get({ incognito: false }, p => { void chrome.runtime.lastError; r(p || {}); }); } catch (e) { r({}); } });
  const shown = sel => { const e = document.querySelector(sel); if (!e) return false; const cs = getComputedStyle(e); return cs.display !== "none" && cs.visibility !== "hidden"; };
  // the popup's own error marks: red toggle (proxy error) or the "cannot work because another extension..." view
  const popupError = () => (document.querySelector("label.proxy_toggle.error") ? "proxy error shown in hide.me" : "") ||
                           (shown(".main .not_controllable") ? "hide.me says another extension controls the proxy" : "");
  async function held() {
    const p = await proxy(), v = p.value || {}, sp = (v.rules || {}).singleProxy || {};
    return { ok: v.mode === "fixed_servers" && /controlled_by_this_extension/.test(p.levelOfControl || "") && !!sp.host,
             lvl: p.levelOfControl || "", host: sp.host || "", port: sp.port || "" };
  }
  async function fetchT(u, opt, ms) {
    const ac = new AbortController(); const tm = setTimeout(() => ac.abort(), ms || 12000);
    try { return await fetch(u, Object.assign({ cache: "no-store", credentials: "omit", signal: ac.signal }, opt || {})); } finally { clearTimeout(tm); }
  }
  // a REAL page load through the proxy (this page's fetches use the profile's proxy = hide.me's SOCKS5 server)
  async function netLook() {
    let page = false;
    for (const u of ["https://hark.com/favicon.ico", "https://www.google.com/generate_204"]) {
      try { await fetchT(u + "?hbm=" + Date.now(), { mode: "no-cors" }, 8000); page = u.replace(/^https:\/\/([^/]+).*/, "$1"); break; } catch (e) {}
    }
    if (!page) return { net: false };
    let cc = "";
    for (const [u, f] of [["https://ipinfo.io/json", j => j.country], ["https://api.country.is/", j => j.country], ["https://ipwho.is/", j => j.country_code]]) {
      try { const r = await fetchT(u, {}, 10000); if (r.ok) { cc = String(f(await r.json()) || "").toUpperCase(); if (/^[A-Z]{2}$/.test(cc)) break; cc = ""; } } catch (e) {}
    }
    return { net: true, page, country: cc };
  }
  async function connectTo(id, list) {
    await del("_error_state");
    await set({ _selected_server: list[id] });                 // = a click on that location in the popup
    say("connect", id);
    const r = await msg({ type: "connect_proxy" });            // = the On switch (hide.me's background connects)
    if (r && r.ok === false) return { err: "hide.me: " + (r.error || "connect failed") };
    for (let i = 0; i < 24; i++) {                             // up to ~12 s for the proxy to be set
      await sleep(500);
      const h = await held(), es = await get("_error_state"), con = await get("connected");
      if (es === "PROXY_NOT_CONTROLLABLE") return { err: "hide.me says another extension controls the proxy (" + h.lvl + ")", stop: true };
      if (es) return { err: "hide.me error: " + ((await get("_error_message")) || es) };
      if (h.ok && con === true) return { host: h.host + ":" + h.port };
    }
    const h = await held();
    return { err: "hide.me did not take the proxy (" + (h.lvl || "?") + ")" };
  }
  async function main() {
    say("start", asked || "any");
    for (let i = 0; i < 30 && !window.jQuery; i++) await sleep(200);
    await sleep(800);                                          // let the popup run its own start-up checks
    const p0 = await proxy();
    if (/controlled_by_other_extensions|not_controllable/.test(p0.levelOfControl || ""))
      return say("fail", "another extension still holds the proxy (" + p0.levelOfControl + ")");
    if (await get("_enable_socks")) await set({ _enable_socks: false });   // the paid "hide.me SOCKS" mode: off
    say("servers", "refresh");
    const rf = await msg({ type: "refresh_servers" });
    const list = (await get("_servers_list")) || {};
    const free = Object.keys(list).filter(k => k !== "automatic" && k !== "hideme" && list[k] && list[k].host);
    if (!free.length) return say("fail", "hide.me has no server list (" + ((rf && rf.error) || "refresh failed") + ")");
    // order: the country Browsec had (when hide.me has it free), then USA, then the rest
    const order = [];
    const pushId = id => { if (id && free.includes(id) && !order.includes(id)) order.push(id); };
    pushId(ID_OF[asked]); pushId("usa"); pushId("united_states"); free.sort().forEach(pushId);
    say("servers", order.join(","));
    let lastErr = "";
    for (const id of order.slice(0, 3)) {
      if (Date.now() - t0 > LIMIT) { lastErr = lastErr || "timeout"; break; }
      const c = await connectTo(id, list);
      if (c.err) { lastErr = c.err; if (c.stop) break; continue; }
      say("testing", id + " " + c.host);
      let n = await netLook();
      if (!n.net) { await sleep(3000); n = await netLook(); }
      const pe = popupError(), es = await get("_error_state");
      if (n.net && !pe && !es && (await held()).ok) {
        const cc = n.country || CC_OF[id] || "";
        return say("connected", cc + "|" + ((list[id] && list[id].name) || id) + " via " + n.page + (asked && asked !== cc ? " (asked " + asked + ")" : ""));
      }
      lastErr = (list[id] && list[id].name || id) + ": " + (pe || (es ? "hide.me error " + es : "") || "connected but nothing loads through it");
      say("retry", lastErr);
    }
    say("fail", "hide.me did not give internet (" + (lastErr || "no server") + ")");
  }
  setTimeout(() => main().catch(e => say("fail", "script error " + String(e && e.message || e).slice(0, 80))), 300);
})();
"""
