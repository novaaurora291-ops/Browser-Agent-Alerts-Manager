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
Every step is also written to the profile's recovery log (Controller.rec_log).

v1.0.39 US lock (the user's requirement, Dec 17 2026: during ANY recovery the exit location must never change from
United States):
  - hide.me is ALWAYS connected to USA (its free NL / CH locations are never used, Browsec's country is no longer
    copied); USA not connecting / not exiting in the US = "Fallback VPN failed (US unavailable)", never another country.
  - the exit IP's country (the bridge's lookup through the profile's own page traffic) must be US: anything else is
    badge "VPN · Not US" (Controller.vpn_base -> 'notus') and counts as a failing VPN: the automatic watcher, the ↻ icon
    and the master Refresh fix it like "no internet": Browsec reconnect -> still not US -> hide.me USA.
  - Browsec's selected location: after the reconnect the exit country (else Browsec's PAC location) is checked. Chrome
    lets no extension script another extension's popup and Browsec has no API, so the Manager cannot pick "United
    States" inside Browsec: a Browsec that is not on US is treated as failed and hide.me USA takes over (Auto fallback
    VPN OFF: the run ends with the red "Not US" badge and the reason, hide.me is not used).
  - a failed geo lookup alone never breaks a working VPN (country unknown = the VPN stays, it is logged).
  - every country decision goes into the recovery log.

v1.0.39 FAST switch + kill switch (the user's requirement, Dec 17 2026 00:57: recovery must be quick, and the real IP
must never leak while the VPN changes):
  - no Browsec off/on retry loop any more: a bad badge (no internet / VPN ? / Not US) -> ONE quick real page-load test
    (1 try) -> it fails -> ONE bridge job "vpn_switch" (order hide.me USA, then Browsec): kill switch ON (page/network
    block rules + a blackhole proxy PAC, no DIRECT; the Hark tabs paused to about:blank; WebRTC disable_non_proxied_udp),
    Browsec off, hide.me USA on; released only when hide.me holds the proxy AND a test page loads with a US exit. hide.me
    fails -> Browsec is switched on only if it then passes the US + internet test; both fail -> the kill switch STAYS ON:
    red "VPN failed · traffic blocked" (automatic retry every 10 min, ↻ retries now). See extension/sw.js vpnSwitch.
  - Auto fallback VPN OFF: report only (no switch, no Browsec retry); a switched-off Browsec is still switched on (that
    is not a fallback), under the kill switch.
  - on hide.me the ↻ click runs ONE switch job with order Browsec, then hide.me USA (kill switch on the whole time).
  - every step of the bridge job (time-stamped, UTC + seconds since start) is copied into the profile's recovery log."""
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
PATCH_VER = "6"                      # bump when hbm_auto.js changes: the unpacked copy is patched again (4: USA only; 5: kill-switch handshake; 6: v1.0.40 "another extension controls" -> free + Try again)
LOCK_CC = "US"                       # v1.0.39: the only exit country allowed (hide.me USA, Browsec United States)
US_FAIL = "Fallback VPN failed (US unavailable)"
BLOCKED = "VPN failed · traffic blocked"      # v1.0.39 kill switch: every VPN failed, nothing goes direct
COOLDOWN = 600                       # one fallback attempt per profile per 10 minutes
BAD_FOR = 10                         # a bad badge must last this long before the ONE quick test (v1.0.39: 10 s, was 20)
OK_QUIET = 180                       # after a test said "internet works": no new test for 3 minutes
JOB_TIMEOUT = {"vpn_nettest": 45, "vpn_fallback": 170, "vpn_back": 60, "vpn_switch": 330}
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
        if ok:      # v1.0.40: the script itself must be this version's (a same-numbered older copy is re-patched too)
            with open(os.path.join(d, "hbm_auto.js"), encoding="utf-8") as f:
                ok = f.read() == HBM_AUTO_JS
        return ok and os.path.isfile(os.path.join(d, "manifest.json"))
    except OSError:
        return False


def ensure_package(fetch=None, chromium="131.0.0.0"):
    """The unpacked, patched hide.me folder (downloaded once). Returns (dir, error)."""
    d = ext_dir()
    if package_ready(d):
        return d, ""
    if os.path.isfile(os.path.join(d, "manifest.json")) and os.path.isfile(os.path.join(d, "popup.html")):
        # v1.0.39: an older patch (it could pick NL / CH): only hbm_auto.js is rewritten, in place (no download, the
        # folder a running profile has loaded stays; its next hide.me popup page reads the new script from disk)
        try:
            _patch(d)
            log(f"vpn fallback: hide.me auto-connect script updated to patch {PATCH_VER} (USA only, kill-switch handshake) in {d}")
            return d, ""
        except Exception as e:
            log(f"vpn fallback: in-place patch failed ({e}); unpacking again")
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
        if ph == "failed":
            st, _info = self.ctl.vpn_base(p)
            if st == "on":                    # the VPN works again (user fixed it): the red note goes
                return None
            if r.get("blocked") or st == "blocked":
                return "blocked", r.get("why") or "every VPN failed"
            return "fbfail", r.get("msg") or "Fallback VPN failed"
        return "fbrun", r.get("msg") or "Switching VPN…"

    # ----- v1.0.39 US lock -----
    def not_us(self, p):
        """The exit country is known and it is not United States (a failed lookup = not known = no fault)."""
        return self.ctl.vpn_base(p)[0] == "notus"

    def _country_note(self, p, ph):
        st, info = self.ctl.vpn_base(p)
        cc, pac = (self.ctl.vpn_country(p) if hasattr(self.ctl, "vpn_country") else ("", ""))
        if st == "on" and info:
            self.log(p, f"country check ({ph}): exit {info} = United States: OK" + (f" (Browsec location {pac})" if pac else ""))
        elif st == "on":
            self.log(p, f"country check ({ph}): exit country unknown (geo lookup failed / blocked): VPN kept, not a fault")
        elif st == "notus":
            self.log(p, f"country check ({ph}): exit {info} is NOT United States" + (f" (Browsec location {pac})" if pac else ""))

    def _has_browsec(self, p):
        """Browsec is installed in this profile (switched on or off)."""
        exts = (self.ctl.vpn_raw(p) or {}).get("exts") or []
        return any("browsec" in (x.get("name") or "").lower() for x in exts)

    # ----- entry points -----
    def start_check(self, p, visible=False, need_vpn=False):
        """The VPN badge's refresh icon / the master Refresh's VPN step (the user clicked): the same steps as the automatic
        watcher, now, without the 10-minute wait. Returns 'busy' (a run is already going: the icon follows it), 'look'
        (browser or bridge not reachable: the caller asks one read-only look), 'browsec' (on hide.me: one switch job that
        tries Browsec first, under the kill switch), 'switch' (traffic is blocked by the kill switch: switch again at once)
        or 'test' (fresh look + ONE quick internet test; the fast switch follows only when it fails)."""
        if self.busy(p):
            self.log(p, "manual check: a run is already going (the refresh icon follows it)")
            return "busy"
        if not self.ctl.bridge_seen(p, 75):
            return "look"
        now = self.now()
        r = self.fb.setdefault(p.directory, {"phase": "idle"})
        r.update({"manual": True, "t": now, "bad_since": 0, "ok_at": 0, "end_t": 0, "relaunched": False, "job": "",
                  "visible": bool(visible), "need_vpn": bool(need_vpn), "fixes": 0, "why": "", "blocked": False, "order": None})
        if self.ctl.vpn_base(p)[0] == "blocked":
            order = ["hideme"] if self.auto_on() else ["browsec"]
            self.log(p, f"manual check: traffic is BLOCKED by the kill switch (an earlier switch failed) -> switching again now ({' -> '.join(order)})")
            self._switch(p, order, "manual retry while blocked")
            return "switch"
        holder = self.ctl.vpn_holder(p)
        if holder == HIDEME_NAME or (not holder and self.rec(p).get("active") and r.get("phase") == "on"):
            # v1.0.40 (the user's simple flow): on hide.me the click connects hide.me USA again (traffic blocked meanwhile);
            # Browsec is no longer tried first (its PAC can send a test page DIRECT: the v1.0.39 "exit PK")
            self.log(p, "manual check (refresh icon): on hide.me -> ONE switch job: hide.me USA again; traffic blocked meanwhile")
            self._switch(p, ["hideme"], "manual: hide.me USA again")
            return "switch"
        self.log(p, "manual check (refresh icon): fresh VPN look + ONE quick internet test (no 10-min wait)")
        r.update({"phase": "test", "msg": "Testing internet…"})
        self.ctl.vpn_check(p)
        self._job(p, "vpn_nettest", tries=1)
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
                self._switch(p, r.get("order") or ["hideme"], r.get("why_sw") or "after the hide.me restart", relaunched=True)
            elif now - r.get("t", now) > RELAUNCH_WAIT:
                self._fail(p, "profile did not come back after the restart")
            return
        if ph == "package":
            if not self.pkg["busy"]:
                if self.pkg["dir"]:
                    self._switch(p, r.get("order") or ["hideme"], r.get("why_sw") or "hide.me package ready")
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
        bad = st in ("noinet", "notus", "blocked") or (st == "unknown" and info in BAD_UNKNOWN)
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
        r.update({"t": now, "manual": False, "visible": False, "need_vpn": False, "fixes": 0, "why": "", "blocked": False, "order": None})
        if st == "blocked":
            # the kill switch holds the traffic (an earlier switch failed): no test can pass, switch again at once
            self.save_rec(p, last_attempt=now)
            self.log(p, "traffic still BLOCKED by the kill switch (every VPN failed last time): automatic retry of the switch")
            self._switch(p, ["hideme"] if self.auto_on() else ["browsec"], "automatic retry while blocked")
            return
        self.log(p, f"VPN badge {st} ({info}) for {int(now - r['bad_since'])} s: ONE quick internet test, then the fast switch"
                    + (f" (exit country {info} is not {LOCK_CC}: it is fixed back to {LOCK_CC})" if st == "notus" else ""))
        r.update({"phase": "test", "msg": "Testing internet…"})
        self._job(p, "vpn_nettest", tries=1)
        self.ctl.changed_soon()

    # ----- bridge answers -----
    def on_job(self, p, job):
        r = self.fb.get(p.directory) or {}
        if job.get("type") != r.get("job"):
            self.log(p, f"answer {job.get('type')} ignored (waiting for {r.get('job') or 'nothing'})")
            return
        self._on_result(p, job["type"], job)
        self._mark_end(p)

    def _order_for(self, p):
        """v1.0.39 FAST: which VPNs the ONE switch job may use, in order (None = report only, nothing switched)."""
        holder = (self.ctl.vpn_raw(p) or {}).get("ext") or ""
        st = self.ctl.vpn_base(p)[0]
        # v1.0.40 (the user's simple flow, Dec 17 16:47): block -> Hark tabs closed -> hide.me in + on -> Browsec off ->
        # hide.me USA -> proven -> "VPN on · US". No Browsec fallback after hide.me (a Browsec PAC can send the test page
        # DIRECT = the v1.0.39 "Browsec exit PK" leak).
        if holder == HIDEME_NAME:
            return ["hideme"] if self.auto_on() else None      # hide.me itself broken: hide.me USA again
        if st == "off" and self._has_browsec(p) and not self.auto_on():
            # Auto fallback OFF and no VPN holds the proxy (Browsec switched off): switching Browsec back on is not a fallback
            return ["browsec"]
        if not self.auto_on():
            return None
        return ["hideme"]

    def _on_result(self, p, typ, res):
        r = self.fb.setdefault(p.directory, {"phase": "idle"})
        r["job"] = ""
        ph = r.get("phase")
        now = self.now()
        ok = bool(res.get("ok"))
        if typ == "vpn_nettest":
            tries = "; ".join(f"{x.get('via', '')}:{'ok' if x.get('net') else (x.get('why') or 'fail')}" for x in (res.get("tries") or []))
            self.log(p, f"internet test ({ph}): {'OK' if ok else 'FAILED'} [{tries or res.get('err', '')}]")
            if ph != "test":
                self.ctl.changed_soon()
                return
            if ok:
                self._country_note(p, ph)
            if ok and self.not_us(p):
                ok = False
                r["why"] = f"exit country {self.ctl.vpn_base(p)[1]} is not United States"
                self.log(p, f"US lock: internet works but the exit country is {self.ctl.vpn_base(p)[1]}, not {LOCK_CC}: fixing it back to US")
            if ok and r.get("need_vpn") and self.ctl.vpn_base(p)[0] != "on":
                # v1.0.38 Refresh recovery: the internet works but the VPN is not connected -> fix the VPN
                ok = False
                self.log(p, f"internet works but the VPN is not connected ({' '.join(x for x in self.ctl.vpn_base(p) if x)}): fixing the VPN")
            if ok:
                r.update({"phase": "idle", "ok_at": now, "bad_since": 0})
                self.log(p, "internet works in this profile: nothing switched (badge only)")
                self.ctl.changed_soon()
                return
            self.save_rec(p, last_attempt=now)
            order = self._order_for(p)
            if order is None:
                notus = self.not_us(p)
                why = (f"Browsec is not on United States (exit {self.ctl.vpn_base(p)[1]}); set Browsec to United States or "
                       "turn on Auto fallback VPN (hide.me USA)") if notus else \
                    "Browsec has no internet; Auto fallback VPN (hide.me) is OFF: not switched (report only)"
                r.update({"phase": "idle", "msg": "", "bad_since": 0, "why": why})
                self.log(p, ("Browsec not on United States" if notus else "Browsec has no internet")
                            + "; Auto fallback VPN is OFF: report only, nothing switched, no Browsec retry")
                self.ctl.changed_soon()
                return
            self.log(p, "FAST path: no Browsec off/on retry loop -> ONE switch job with the kill switch: " + " -> ".join(
                {"hideme": "hide.me USA", "browsec": "Browsec (US + internet check)"}[x] for x in order))
            self._switch(p, order, ("exit not US" if self.not_us(p) else "VPN not connected" if self.ctl.vpn_base(p)[0] == "off" else "no internet"))
            return
        if typ == "vpn_switch":
            for s in res.get("steps") or []:
                self.log(p, f"  {s}")
            r["short"] = res.get("short") or ""
            if res.get("need_install") and not r.get("relaunched"):
                self._install(p)
                return
            if res.get("need_install"):
                self._fail(p, (res.get("err") or "hide.me not loaded") + " even after the restart with the Manager's hide.me copy: "
                           "if hide.me was added from the Chrome Web Store in this profile, remove it on the profile's Extensions page "
                           "(the Manager loads its own copy with the same id) and press Refresh",
                           msg=BLOCKED, blocked=True, short="remove Web Store hide.me")
                self.ctl.changed_soon()
                return
            if ok:
                via = res.get("via") or ("hideme" if res.get("holder") == HIDEME_NAME else "browsec")
                r.update({"phase": "on" if via == "hideme" else "idle", "msg": "", "bad_since": 0, "ok_at": now, "blocked": False, "why": ""})
                self.save_rec(p, active=(via == "hideme"), on_at=now)
                self.log(p, f"DONE: {res.get('holder') or via} holds the proxy, exit US, real page load OK; kill switch released"
                            + (" (hide.me stays loaded on the next start)" if via == "hideme" else " (back on Browsec; hide.me not loaded on the next start)"))
                self.ctl.vpn_check(p)
            elif res.get("ks_failed"):
                self._fail(p, res.get("err") or "kill switch could not be set", msg="VPN not switched (kill switch unavailable)", short="block failed")
            elif res.get("blocked"):
                self._fail(p, res.get("err") or "every VPN failed", msg=BLOCKED, blocked=True, short=res.get("short") or "")
            else:
                self._fail(p, res.get("err") or "the switch did not finish", msg=BLOCKED, blocked=True, short=res.get("short") or "")
            self.ctl.changed_soon()
            return

    # ----- steps -----
    def _job(self, p, typ, **kw):
        r = self.fb.setdefault(p.directory, {"phase": "idle"})
        r["job"], r["job_t"] = typ, self.now()
        cmd = {"type": typ, "id": f"{typ}-{int(self.now() * 1000)}"}
        if r.get("visible"):
            cmd["visible"] = True          # v1.0.38: the user's Refresh click: the step's page is the active tab
        cmd.update(kw)
        self.ctl.bridge.queue_command(self.ctl.bridge_key(p), cmd)

    def _switch(self, p, order, why="", relaunched=False):
        """v1.0.39: ONE bridge job (vpn_switch): kill switch ON -> Browsec off -> hide.me USA (proven: holds the proxy, exit
        US, real page load) -> kill switch OFF; hide.me fails -> Browsec only if it passes the US + internet test; all fail ->
        traffic stays BLOCKED ("VPN failed · traffic blocked"). Never direct."""
        r = self.fb.setdefault(p.directory, {"phase": "idle"})
        r.update({"order": list(order), "why_sw": why, "relaunched": relaunched or r.get("relaunched", False)})
        if "hideme" in order and not package_ready() and not r.get("relaunched"):
            if not self.pkg["busy"]:
                self._get_package()
            r.update({"phase": "package", "msg": "Getting hide.me…"})
            self.log(p, "getting the hide.me package (download once)")
            self.ctl.changed_soon()
            return
        v = self.ctl.vpn_raw(p) or {}
        was = (v.get("country") or v.get("pac_country") or "").upper()
        r.update({"phase": "switch", "msg": "Switching to hide.me…" if order[0] == "hideme" else "Trying Browsec…"})
        r["fixes"] = r.get("fixes", 0) + 1
        self.log(p, f"switch ({why}): kill switch ON, then " + " -> ".join(
            {"hideme": f"Browsec off + hide.me USA, location United States (locked; was {was or '?'}; NL / CH never used)", "browsec": "Browsec (US + internet)"}[x]
            for x in order) + "; released only when a US exit is proven")
        kw = {"order": list(order), "country": LOCK_CC, "only": LOCK_CC, "why": why}
        if r.get("relaunched"):
            kw["no_install"] = True
        self._job(p, "vpn_switch", **kw)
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
        # v1.0.40: the bridge closed the Hark tabs (traffic blocked); they come back once hide.me USA is proven
        urls = [u for u in (self.ctl.tab_urls(p.directory) or []) if "hark.com" not in (u or "").lower()] or ["about:blank"]
        r.update({"phase": "relaunch", "t": self.now(), "urls": urls, "msg": "Loading hide.me…"})
        self.log(p, f"restart with hide.me (nothing switched yet); reopening {len(urls)} tab(s): {urls[0]}")
        self.ctl.stop_profile(p)

    def on_stop_done(self, d, ok, msg):
        r = self.fb.get(d) or {}
        if r.get("phase") != "relaunch":
            return
        p = self.ctl.profile(d)
        if p is None:
            return
        urls = r.get("urls") or ["about:blank"]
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

    def _fail(self, p, why, msg="Fallback VPN failed", blocked=False, short=""):
        r = self.fb.setdefault(p.directory, {"phase": "idle"})
        r.update({"phase": "failed", "msg": msg, "why": why, "t": self.now(), "job": "", "blocked": bool(blocked),
                  "short": short or r.get("short") or ""})
        self.log(p, f"FAILED: {why}" + (" -> traffic stays BLOCKED by the kill switch (nothing goes direct)" if blocked else ""))
        try:
            self.ctl.vpn_alert(p.directory, f"{p.name}: {msg[0].lower() + msg[1:]} - {r.get('short') or why}")
        except Exception:
            pass
        self.ctl.changed_soon()


HBM_AUTO_JS = r"""// Hark Browser Manager (v1.0.36, v1.0.39 USA only + kill-switch handshake): added by the Manager to ITS OWN unpacked copy of "hide.me Proxy" (Chrome Web Store
// id ohjocgmpmlfahafbipehkhbaacoemojp). Does nothing unless this popup page was opened as a tab with ?hbm_auto=1 (the
// Manager's VPN fallback, through the profile's Hark Bridge). Then it does what a person does in the popup - pick a
// free location, switch the proxy on - through hide.me's own background messages ("refresh_servers",
// "connect_proxy"), and writes its progress into the tab title ("HBM:<state>:<detail>") for the bridge to read.
// hide.me free plan: no account, no data cap; free locations (Dec 2026): USA, Netherlands, Switzerland (SOCKS5).
// "connected" is reported ONLY when hide.me holds the proxy, shows no error, AND a real page load through it works
// (hark.com + an IP lookup for the exit country). v1.0.39 US lock: ONLY the USA location is ever used (2 tries); an
// exit country that is known and not US is "fail" too. Never Netherlands / Switzerland, whatever ?cc= asks.
(function () {
  const q = new URLSearchParams(location.search);
  if (q.get("hbm_auto") !== "1") return;
  const asked = (q.get("cc") || "").toUpperCase();
  const ks = q.get("ks") === "1";                  // v1.0.39: opened by the bridge's kill-switch switch (vpn_switch)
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
      if (es === "PROXY_NOT_CONTROLLABLE") return { err: "hide.me says another extension controls the proxy (" + h.lvl + ")", notctl: true };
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
    if (ks && /controlled_by_other_extensions/.test(p0.levelOfControl || "")) {
      // v1.0.39 kill switch: the Hark bridge holds a blackhole proxy (no traffic goes direct while the VPN changes) and
      // it is the newer extension, so hide.me cannot take the proxy. Ask the bridge to release ITS proxy layer (the
      // profile's pages stay blocked by its block rules), then reload this page once so hide.me's own popup re-reads it.
      say("need_release", p0.levelOfControl);
      let free = false;
      for (let i = 0; i < 60 && !free; i++) { await sleep(300); free = !/controlled_by_other_extensions/.test((await proxy()).levelOfControl || ""); }
      if (!free) return say("fail", "the bridge did not release the proxy (kill switch kept)");
      if (q.get("rel") !== "1") { say("reload", "proxy released by the bridge"); location.replace(location.pathname + location.search + "&rel=1"); return; }
    } else if (/controlled_by_other_extensions|not_controllable/.test(p0.levelOfControl || ""))
      return say("fail", "another extension still holds the proxy (" + p0.levelOfControl + ")");
    // v1.0.40: hide.me remembers "another extension controls the proxy" from an earlier moment (e.g. the 1.0.39 bridge's
    // blackhole) and its popup keeps showing that view although the proxy is free now = "Try again": the stale error is
    // cleared and this page reloaded once (hide.me's own Try again restarts the whole extension)
    if (/another extension/.test(popupError()) && /controllable_by_this_extension|controlled_by_this_extension/.test((await proxy()).levelOfControl || "")) {
      await del("_error_state"); await del("_error_message");
      if (q.get("rel") !== "1") { say("reload", "stale hide.me error view cleared (Try again)"); location.replace(location.pathname + location.search + "&rel=1"); return; }
    }
    if (await get("_enable_socks")) await set({ _enable_socks: false });   // the paid "hide.me SOCKS" mode: off
    say("servers", "refresh");
    // v1.0.40: a fresh hide.me (just installed / enabled) can still be fetching its own list: up to 4 tries, 3 s apart
    let rf = null, list = {}, free = [];
    for (let i = 0; i < 4 && !free.length; i++) {
      if (i) { await sleep(3000); say("servers", "refresh again (" + (i + 1) + "/4)"); }
      rf = await msg({ type: "refresh_servers" });
      list = (await get("_servers_list")) || {};
      free = Object.keys(list).filter(k => k !== "automatic" && k !== "hideme" && list[k] && list[k].host);
    }
    if (!free.length) return say("fail", "hide.me has no server list (" + ((rf && rf.error) || "refresh failed") + ")");
    // v1.0.39 US lock: the USA location only (by id, else by its name), tried twice; never another country
    const isUS = k => k === "usa" || k === "united_states" || /^(usa|united states)\b/i.test(String((list[k] && list[k].name) || ""));
    const us = free.filter(isUS);
    if (!us.length) return say("fail", "US unavailable: hide.me lists no free USA server (" + free.join(",") + ")");
    const order = [us[0], us[0]];
    say("servers", "USA only (" + us[0] + ")" + (asked && asked !== "US" ? " (asked " + asked + ", ignored)" : ""));
    let lastErr = "", tryAgain = 0;
    for (let k = 0; k < order.length; k++) {
      const id = order[k];
      if (Date.now() - t0 > LIMIT) { lastErr = lastErr || "timeout"; break; }
      const c = await connectTo(id, list);
      if (c.notctl && ks && tryAgain < 1) {
        // v1.0.40: hide.me shows "cannot work because another extension is controlling your proxy settings": ask the
        // bridge to free the proxy (its own setting cleared, Browsec / other VPNs off), then "Try again" once
        tryAgain++;
        say("need_release", "hide.me: another extension controls the proxy");
        let free = false;
        for (let i = 0; i < 60 && !free; i++) { await sleep(300); free = !/controlled_by_other_extensions|not_controllable/.test((await proxy()).levelOfControl || ""); }
        if (!free) { lastErr = c.err + "; still not free after the bridge freed it"; break; }
        say("try_again", "proxy free");
        k--;
        continue;
      }
      if (c.err) { lastErr = c.err; if (c.stop || c.notctl) break; continue; }
      say("testing", id + " " + c.host);
      let n = await netLook();
      if (!n.net) { await sleep(3000); n = await netLook(); }
      const es = await get("_error_state"), hh = await held();
      // a "not controllable" view left from before the connect is stale when hide.me now holds the proxy with no error
      const pe = (popupError() && !(hh.ok && !es && /another extension/.test(popupError()))) ? popupError() : "";
      if (n.net && !pe && !es && hh.ok) {
        if (n.country && n.country !== "US") { lastErr = "USA server exits in " + n.country + ", not US"; say("retry", lastErr); continue; }
        const cc = n.country || "US";
        return say("connected", cc + "|" + ((list[id] && list[id].name) || id) + " via " + n.page + (asked && asked !== cc ? " (asked " + asked + ")" : ""));
      }
      lastErr = (list[id] && list[id].name || id) + ": " + (pe || (es ? "hide.me error " + es : "") || "connected but nothing loads through it");
      say("retry", lastErr);
    }
    say("fail", "US unavailable: hide.me USA did not give internet (" + (lastErr || "no server") + ")");
  }
  setTimeout(() => main().catch(e => say("fail", "script error " + String(e && e.message || e).slice(0, 80))), 300);
})();
"""
