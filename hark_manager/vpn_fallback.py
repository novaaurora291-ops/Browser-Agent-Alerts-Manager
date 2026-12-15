r"""v1.0.36 automatic VPN fallback: when Browsec says "connected" but a profile has no internet, switch THAT profile to
"Free VPN for Chrome & Ad blocker - Planet VPN" (Chrome Web Store id hipncndjamdcmphkgngojegjblibadbe), and back on request.

Why this way (tested on Cent 5.3, see tests/vpn_fallback_e2e.py):
- Install: no extension may script the Web Store page or press its native "Add extension" dialog, and the Manager's
  profiles run without remote debugging. So the Manager downloads the store CRX once (clients2.google.com update
  service), unpacks it to TOOL_DIR\vpn_fallback\planetvpn with the store public key as manifest "key" (the unpacked copy
  keeps the store id) and adds that folder to the profile's --load-extension list next to the bridge = one relaunch.
- Connect: Chrome lets no extension script or debug another extension's pages, and Planet VPN has no external API. Our
  copy of its popup page gets one extra script (hbm_auto.js): opened as a tab with ?hbm_auto=1 by the bridge it walks the
  first-run screens and presses Connect, and writes its progress into the tab title for the bridge to read.
Planet VPN free plan: no sign-up, no data cap, free locations US (New York, Portland), UK, France, Netherlands, Germany.
Tested on the test PC (Dec 2026): it connects without any registration, sets fixed_servers (*.freeconnect.link:9251)
and pages leave through the chosen country (NL, DE, US seen). The user picked it.

The steps for one profile (auto: Settings > VPN > Auto fallback VPN, default ON):
  bad VPN badge (no internet / VPN ?) for >= 20 s -> real internet test (2 tries, ~10 s apart) -> still failing:
  Reconnect Browsec once -> test -> still failing: Planet VPN in (relaunch when it is not loaded yet; never while a Hark
  reply streams), Browsec off, Planet VPN on + connected (Browsec's country when Planet VPN offers it) -> test ->
  "VPN on . XX (Planet VPN)" or red "Fallback VPN failed" + notification (and Browsec back on).
  At most ONE attempt per profile per 10 minutes; every step is logged ("vpn fallback <tag>: ...")."""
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

PLANET_ID = "hipncndjamdcmphkgngojegjblibadbe"
PLANET_NAME = "Planet VPN"
CRX_URL = ("https://clients2.google.com/service/update2/crx?response=redirect&prodversion={ver}"
           "&acceptformat=crx2,crx3&x=id%3D" + PLANET_ID + "%26uc")
PATCH_VER = "2"                      # bump when hbm_auto.js changes: the unpacked copy is patched again
COOLDOWN = 600                       # one fallback attempt per profile per 10 minutes
BAD_FOR = 20                         # a bad badge must last this long before the internet test (no blips)
OK_QUIET = 180                       # after a test said "internet works": no new test for 3 minutes
JOB_TIMEOUT = {"vpn_nettest": 75, "vpn_fallback": 150, "vpn_back": 60}
RELAUNCH_WAIT = 120
STREAM_WAIT = 600                    # wait at most this long for a streaming Hark reply before giving up this round
# badge reasons that mean "a VPN proxy is set but nothing was verified through it" (the bridge can act on these)
BAD_UNKNOWN = {"Proxy not answering", "Not verified", "No Hark tab to check", "Check failed"}


def tool_dir():
    return os.path.join(config.TOOL_DIR, "vpn_fallback")


def ext_dir():
    return os.path.join(tool_dir(), "planetvpn")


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
    pub = next((k for k in keys if crx_id(k) == PLANET_ID), None)
    if not pub:
        raise ValueError("CRX is not signed by Planet VPN's store key")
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
    """The unpacked, patched Planet VPN folder (downloaded once). Returns (dir, error)."""
    d = ext_dir()
    if package_ready(d):
        return d, ""
    os.makedirs(tool_dir(), exist_ok=True)
    crx = os.path.join(tool_dir(), "planetvpn.crx")
    try:
        data = b""
        if os.path.isfile(crx):
            data = open(crx, "rb").read()
        if not data.startswith(b"Cr24"):
            data = (fetch or _fetch)(CRX_URL.format(ver=chromium))
            if not data.startswith(b"Cr24"):
                return "", "the Chrome Web Store did not send the Planet VPN package"
            with open(crx, "wb") as f:
                f.write(data)
        try:
            v = unpack_crx(data, d)
        except (ValueError, zipfile.BadZipFile) as e:
            # a cut download (it is ~10 MB) is not kept: next try downloads it again
            try:
                os.remove(crx)
            except OSError:
                pass
            return "", f"Planet VPN package broken ({e}); it is downloaded again next time"
        log(f"vpn fallback: Planet VPN {v} unpacked to {d} (store id kept, Hark auto-connect page added)")
        return d, ""
    except Exception as e:
        log(f"vpn fallback: Planet VPN package failed: {e}")
        return "", f"Planet VPN package: {e}"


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
        """This profile should load Planet VPN (it was switched to it and not back yet)."""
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
        if ph in ("failed", "failed_back"):
            st, _info = self.ctl.vpn_base(p)
            if st == "on":                    # the VPN works again (user fixed it): the red note goes
                return None
            return "fbfail", r.get("msg") or "Fallback VPN failed"
        return "fbrun", r.get("msg") or "Switching VPN…"

    # ----- entry points -----
    def start_manual(self, p):
        """The user's "Use fallback VPN": straight to Planet VPN (no test, no Browsec reconnect, no 10-min wait)."""
        if self.busy(p):
            return False
        self.log(p, "manual: Use fallback VPN pressed")
        self.fb[p.directory] = {"phase": "idle", "manual": True, "t": self.now()}
        self.save_rec(p, last_attempt=self.now())
        self._fallback(p)
        return True

    def back_to_browsec(self, p):
        if self.busy(p):
            return False
        self.log(p, "manual: Back to Browsec pressed")
        self.save_rec(p, active=False)
        self.fb[p.directory] = {"phase": "back", "t": self.now(), "msg": "Back to Browsec…"}
        self._job(p, "vpn_back")
        return True

    def tick(self):
        for p in list(self.ctl.profiles):
            try:
                self._tick(p)
            except Exception as e:
                self.log(p, f"error: {e}")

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
                self._fail(p, "a Hark reply kept streaming; Planet VPN was not loaded (needs a restart of this profile)")
            return
        if ph == "relaunch_wait":
            st = self.ctl.state.get(p.directory) or {}
            if st.get("t", 0) > r.get("t", now) + 3 and self.ctl.bridge_seen(p, 30):
                self.log(p, "profile back with Planet VPN loaded")
                self._fallback(p, relaunched=True)
            elif now - r.get("t", now) > RELAUNCH_WAIT:
                self._fail(p, "profile did not come back after the restart")
            return
        if ph == "package":
            if not self.pkg["busy"]:
                if self.pkg["dir"]:
                    self._fallback(p)
                else:
                    self._fail(p, self.pkg["err"] or "Planet VPN could not be downloaded")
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
        r.update({"phase": "test", "t": now, "manual": False, "msg": "Testing internet…"})
        self._job(p, "vpn_nettest", tries=2)
        self.ctl.changed_soon()

    # ----- bridge answers -----
    def on_job(self, p, job):
        r = self.fb.get(p.directory) or {}
        if job.get("type") != r.get("job"):
            self.log(p, f"answer {job.get('type')} ignored (waiting for {r.get('job') or 'nothing'})")
            return
        self._on_result(p, job["type"], job)

    def _on_result(self, p, typ, res):
        r = self.fb.setdefault(p.directory, {"phase": "idle"})
        r["job"] = ""
        ph = r.get("phase")
        now = self.now()
        ok = bool(res.get("ok"))
        if typ == "vpn_nettest":
            tries = "; ".join(f"{x.get('via', '')}:{'ok' if x.get('net') else (x.get('why') or 'fail')}" for x in (res.get("tries") or []))
            self.log(p, f"internet test ({ph}): {'OK' if ok else 'FAILED'} [{tries or res.get('err', '')}]")
            if ph == "test":
                if ok:
                    r.update({"phase": "idle", "ok_at": now, "bad_since": 0})
                    self.log(p, "internet works in this profile: no fallback (badge only)")
                else:
                    self.save_rec(p, last_attempt=now)
                    holder = (self.ctl.vpn_raw(p) or {}).get("ext") or ""
                    if holder == PLANET_NAME:
                        self.log(p, "the profile already uses Planet VPN: reconnecting it")
                        self._fallback(p)
                    else:
                        r.update({"phase": "reconnect", "rc_t": self.ctl.vpn_reconnect(p), "msg": "Reconnecting Browsec…"})
                        self.log(p, "step 1: reconnect Browsec (off/on)")
            elif ph == "reconnect_test":
                if ok:
                    r.update({"phase": "idle", "ok_at": now, "bad_since": 0})
                    self.log(p, "Browsec reconnect fixed it: no fallback")
                else:
                    self.log(p, "step 2: still no internet after the Browsec reconnect -> Planet VPN")
                    self._fallback(p)
            elif ph == "fallback_test":
                if ok:
                    v = self.ctl.vpn_raw(p) or {}
                    r.update({"phase": "on", "msg": "", "bad_since": 0, "ok_at": now})
                    self.save_rec(p, active=True, on_at=now)
                    self.log(p, f"DONE: internet back through Planet VPN ({v.get('country') or r.get('country') or '?'})")
                else:
                    self.log(p, "Planet VPN connected but the internet test still fails")
                    self._fail(p, "Planet VPN connected but nothing loads")
            self.ctl.changed_soon()
            return
        if typ == "vpn_fallback":
            for s in res.get("steps") or []:
                self.log(p, f"  {s}")
            if res.get("need_install") and not r.get("relaunched"):
                self._install(p)
                return
            if ok:
                r.update({"phase": "fallback_test", "country": res.get("country", ""), "msg": "Testing Planet VPN…"})
                self.log(p, f"Planet VPN connected ({res.get('country') or '?'}{', wanted ' + res['wanted'] if res.get('wanted') and res.get('wanted') != res.get('country') else ''}): internet test")
                self._job(p, "vpn_nettest", tries=2)
            else:
                self._fail(p, f"Planet VPN: {res.get('err') or res.get('state') or 'did not connect'}", back=True)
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
        cmd.update(kw)
        self.ctl.bridge.queue_command(self.ctl.bridge_key(p), cmd)

    def _fallback(self, p, relaunched=False):
        r = self.fb.setdefault(p.directory, {"phase": "idle"})
        if not package_ready():
            if not self.pkg["busy"]:
                self._get_package()
            r.update({"phase": "package", "msg": "Getting Planet VPN…"})
            self.log(p, "getting the Planet VPN package (download once)")
            return
        v = self.ctl.vpn_raw(p) or {}
        cc = (v.get("country") or v.get("pac_country") or self.rec(p).get("country") or "").upper()
        if (v.get("ext") or "") != PLANET_NAME and len(cc) == 2:
            self.save_rec(p, country=cc)
        r.update({"phase": "fallback", "msg": "Connecting Planet VPN…", "relaunched": relaunched or r.get("relaunched", False)})
        self.log(p, f"step 3: Browsec off, Planet VPN on + connect (country {cc or 'any'})")
        self._job(p, "vpn_fallback", country=cc if len(cc) == 2 else "")
        self.ctl.changed_soon()

    def _install(self, p):
        r = self.fb[p.directory]
        self.save_rec(p, active=True)
        if self.ctl.is_working(p):
            r.update({"phase": "wait_idle", "t": self.now(), "msg": "Waiting for the Hark reply…"})
            self.log(p, "Planet VPN not loaded yet; a Hark reply is streaming: waiting before the restart")
            return
        self._relaunch(p)

    def _relaunch(self, p):
        r = self.fb[p.directory]
        urls = self.ctl.tab_urls(p.directory) or ["https://hark.com/chat"]
        r.update({"phase": "relaunch", "t": self.now(), "urls": urls, "msg": "Restarting profile with Planet VPN…"})
        self.log(p, f"restart with Planet VPN (it has no internet anyway); reopening {len(urls)} tab(s): {urls[0]}")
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
        self.log(p, "restart: launched with the bridge + Planet VPN")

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
            # leave the profile as it was: Planet VPN off, Browsec on again
            r["phase"] = "failed_back"
            self.log(p, "putting Browsec back on")
            self.save_rec(p, active=False)
            self._job(p, "vpn_back")
        self.ctl.changed_soon()


HBM_AUTO_JS = r"""// Hark Browser Manager (v1.0.36): added by the Manager to ITS OWN unpacked copy of "Planet VPN" (Free VPN for Chrome).
// Does nothing unless this popup page was opened as a tab with ?hbm_auto=1 (the Manager's VPN fallback, through the
// profile's Hark Bridge). Then it does what a person would do in the popup - and writes its progress into the tab
// title ("HBM:<state>:<detail>") for the bridge to read:
//   privacy screen: UNTICK every optional data box, then "Agree and Continue";
//   Premium offers / short ads: closed or skipped (never "Get Premium" / "Log in");
//   location: the free location of the wanted country (US, UK, France, Netherlands, Germany), else USA New York;
//   connect, and report "connected" once Planet VPN shows Protected and holds the proxy.
// "Disable other extensions" is NEVER pressed (it would turn off every extension that can set a proxy, the Hark
// Bridge too) - the bridge turns Browsec off itself before it opens this page.
(function () {
  const q = new URLSearchParams(location.search);
  if (q.get("hbm_auto") !== "1") return;
  const FREE = { US: /^USA New York - Free$/i, GB: /^United Kingdom - Free$/i, UK: /^United Kingdom - Free$/i, FR: /^France - Free$/i,
                 NL: /^Netherlands - Free$/i, DE: /^Germany - Free$/i };
  const CODE = [[/^USA/i, "US"], [/^United Kingdom/i, "GB"], [/^France/i, "FR"], [/^Netherlands/i, "NL"], [/^Germany/i, "DE"]];
  let want = (q.get("cc") || "").toUpperCase();
  const asked = want;
  if (!FREE[want]) want = "US";                       // not a free Planet VPN country: US
  const t0 = Date.now(), LIMIT = 95000;
  const st = { picks: 0, pickAt: 0, connects: 0, connectAt: 0, agreed: 0, closed: 0, lastScreen: "" };
  const say = (s, d) => { document.title = "HBM:" + s + (d ? ":" + d : ""); };
  const shown = el => {
    if (!el) return false;
    for (let a = el, i = 0; a && i < 12; a = a.parentElement, i++) {
      const cs = getComputedStyle(a);
      if (cs.display === "none" || cs.visibility === "hidden" || parseFloat(cs.opacity) === 0) return false;
    }
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && r.bottom > 0 && r.right > 0 && r.top < innerHeight + 2000;
  };
  const txt = el => String((el && (el.innerText || el.textContent)) || "").trim();
  const all = sel => Array.from(document.querySelectorAll(sel)).filter(shown);
  const find = (sel, rx) => all(sel).find(e => rx.test(txt(e)));
  const codeOf = name => { for (const [rx, c] of CODE) if (rx.test(name)) return c; return ""; };
  async function proxyOn() {
    try { const p = await chrome.proxy.settings.get({ incognito: false }); return (p.value || {}).mode === "fixed_servers" && /this_extension/.test(p.levelOfControl || ""); } catch (e) { return false; }
  }
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  // the location shown at the top of the main screen ("Netherlands - Free")
  function current() {
    const m = txt(document.body).match(/^([^\n]*? - (Free|Premium))\s*\n/);
    return m ? m[1].trim() : "";
  }
  function closeOffers() {
    // a Premium offer / ad over the popup: Skip / No thanks / Close / an X button inside a fixed overlay
    const skip = find("button, a, [role=button]", /^(Skip( ad)?|No,? thanks|Not now|Maybe later|Close|Continue (for|with) free|Continue free|Later)$/i);
    if (skip) { skip.click(); return "skip " + txt(skip); }
    for (const ov of all("div")) {
      const cs = getComputedStyle(ov);
      if (!(cs.position === "fixed" || cs.position === "absolute")) continue;
      const r = ov.getBoundingClientRect();
      if (r.width < innerWidth * 0.8 || r.height < innerHeight * 0.6) continue;
      if (!/premium|offer|discount|% off|trial|upgrade|\bad\b|advert/i.test(txt(ov).slice(0, 600))) continue;
      if (/Available locations/i.test(txt(ov))) continue;        // that is the main screen itself
      const x = Array.from(ov.querySelectorAll("button, [role=button]")).filter(shown)
        .find(b => !txt(b) || /close|×|✕/i.test((b.getAttribute("aria-label") || "") + txt(b)));
      if (x) { x.click(); return "closed offer"; }
    }
    return "";
  }
  async function tick() {
    if (Date.now() - t0 > LIMIT) { say("fail", "timeout on " + (st.lastScreen || "start")); return; }
    const body = txt(document.body);
    // privacy / consent screen: untick the optional boxes, agree
    // (Planet VPN keeps its privacy layer in the page after Agree: handle it at most twice, then go on)
    const agree = st.agreed < 2 ? find("button", /^Agree and Continue$/i) : null;
    if (agree) {
      st.lastScreen = "privacy";
      let n = 0;
      for (const cb of Array.from(document.querySelectorAll("input[type=checkbox]"))) if (cb.checked && !cb.disabled) { cb.click(); n++; }
      if (n) { say("privacy", "unticked " + n); await sleep(400); }
      st.agreed++; say("privacy", "agreed (optional data off)" + (st.agreed > 1 ? " " + st.agreed : "")); agree.click();
      return setTimeout(safe, 1500);
    }
    const c = closeOffers();
    if (c) { st.closed++; st.lastScreen = "offer"; say("offer", c); return setTimeout(safe, 1000); }
    const connectBtn = find("button", /^Connect to VPN$/i), disc = find("button", /^Disconnect$/i), cancel = find("button", /^Cancel$/i);
    if (!connectBtn && !disc && !cancel) { st.lastScreen = "loading"; say("wait", "screen"); return setTimeout(safe, 800); }
    st.lastScreen = "main";
    const cur = current();
    const protectedNow = /\bProtected\b/.test(body.replace(/Not Protected/g, ""));
    if (disc && protectedNow && await proxyOn()) {
      const cc = codeOf(cur);
      if (cc && cc !== want && FREE[want] && st.picks < 2) {
        // connected, but not to the wanted country: switch once (Planet VPN reconnects on a location click)
        const item = find("div, li, button, a", FREE[want]);
        if (item) { st.picks++; say("country", "switch to " + want); item.click(); return setTimeout(safe, 2500); }
      }
      say("connected", (cc || "") + "|" + cur + (asked && asked !== cc ? " (asked " + asked + ")" : ""));
      return;
    }
    if (cancel) { say("connecting", cur); return setTimeout(safe, 800); }
    const now = Date.now();
    // the wanted free location: one click on it connects
    if (codeOf(cur) !== want && st.picks < 2 && now - st.pickAt > 8000) {
      const items = all("div, li, button, a").filter(e => FREE[want].test(txt(e)));
      const item = items[items.length - 1];
      if (item) { st.picks++; st.pickAt = now; say("country", want + " pick " + st.picks); item.click(); return setTimeout(safe, 2000); }
    }
    if (connectBtn && now - st.connectAt > 9000 && st.connects < 3) {
      st.connects++; st.connectAt = now; say("connect", "press " + st.connects + " " + cur); connectBtn.click();
    } else if (st.connects >= 3 && now - st.connectAt > 15000) {
      say("fail", "Planet VPN did not connect after 3 tries" + (/blocking access to proxy settings/i.test(body) ? " (it says another extension holds the proxy)" : ""));
      return;
    }
    return setTimeout(safe, 900);
  }
  const safe = () => tick().catch(e => { say("wait", "error " + String(e && e.message || e).slice(0, 60)); setTimeout(safe, 1500); });
  say("start", want);
  setTimeout(safe, 1200);
})();
"""
