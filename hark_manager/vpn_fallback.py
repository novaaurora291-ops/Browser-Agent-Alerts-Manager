r"""v1.0.36 automatic VPN fallback: when Browsec says "connected" but a profile has no internet, switch THAT profile to
"Urban VPN Proxy" (Chrome Web Store id eppiocemhmnlbhjplcgkofciiegomcon), and back on request.

Why this way (tested on Cent 5.3, see tests/vpn_fallback_e2e.py):
- Install: no extension may script the Web Store page or press its native "Add extension" dialog, and the Manager's
  profiles run without remote debugging. So the Manager downloads the store CRX once (clients2.google.com update
  service), unpacks it to TOOL_DIR\vpn_fallback\urbanvpn with the store public key as manifest "key" (the unpacked copy
  keeps the store id) and adds that folder to the profile's --load-extension list next to the bridge = one relaunch.
- Connect: Chrome lets no extension script or debug another extension's pages, and Urban VPN has no external API. Our
  copy of its popup page gets one extra script (hbm_auto.js): opened as a tab with ?hbm_auto=1 by the bridge it walks the
  first-run screens and presses Connect, and writes its progress into the tab title for the bridge to read.
Security note shown in Settings: Urban VPN was reported (Koi Security, Dec 2025) to collect AI chat text. The user
asked for this fallback knowing that.

The steps for one profile (auto: Settings > VPN > Auto fallback VPN, default ON):
  bad VPN badge (no internet / VPN ?) for >= 20 s -> real internet test (2 tries, ~10 s apart) -> still failing:
  Reconnect Browsec once -> test -> still failing: Urban VPN in (relaunch when it is not loaded yet; never while a Hark
  reply streams), Browsec off, Urban VPN on + connected (Browsec's country when Urban VPN offers it) -> test ->
  "VPN on . XX (Urban VPN)" or red "Fallback VPN failed" + notification (and Browsec back on).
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

URBAN_ID = "eppiocemhmnlbhjplcgkofciiegomcon"
URBAN_NAME = "Urban VPN"
CRX_URL = ("https://clients2.google.com/service/update2/crx?response=redirect&prodversion={ver}"
           "&acceptformat=crx2,crx3&x=id%3D" + URBAN_ID + "%26uc")
PATCH_VER = "1"                      # bump when hbm_auto.js changes: the unpacked copy is patched again
COOLDOWN = 600                       # one fallback attempt per profile per 10 minutes
BAD_FOR = 20                         # a bad badge must last this long before the internet test (no blips)
OK_QUIET = 180                       # after a test said "internet works": no new test for 3 minutes
JOB_TIMEOUT = {"vpn_nettest": 75, "vpn_fallback": 150, "vpn_back": 60}
RELAUNCH_WAIT = 120
STREAM_WAIT = 600                    # wait at most this long for a streaming Hark reply before giving up this round
WARNING = "Urban VPN was reported (Koi Security, Dec 2025) to collect AI chat text."
# badge reasons that mean "a VPN proxy is set but nothing was verified through it" (the bridge can act on these)
BAD_UNKNOWN = {"Proxy not answering", "Not verified", "No Hark tab to check", "Check failed"}


def tool_dir():
    return os.path.join(config.TOOL_DIR, "vpn_fallback")


def ext_dir():
    return os.path.join(tool_dir(), "urbanvpn")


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
    pub = next((k for k in keys if crx_id(k) == URBAN_ID), None)
    if not pub:
        raise ValueError("CRX is not signed by Urban VPN's store key")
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
    pop = os.path.join(d, "popup", "index.html")
    with open(pop, encoding="utf-8") as f:
        html = f.read()
    tag = '<script src="./hbm_auto.js"></script>'
    if tag not in html:
        html = html.replace("</body>", tag + "\n</body>") if "</body>" in html else html + tag
        with open(pop, "w", encoding="utf-8") as f:
            f.write(html)
    with open(os.path.join(d, "popup", "hbm_auto.js"), "w", encoding="utf-8") as f:
        f.write(HBM_AUTO_JS)
    with open(os.path.join(d, ".hbm_patch"), "w") as f:
        f.write(PATCH_VER)


def package_ready(d=None):
    d = d or ext_dir()
    try:
        with open(os.path.join(d, ".hbm_patch")) as f:
            ok = f.read().strip() == PATCH_VER
        return ok and os.path.isfile(os.path.join(d, "manifest.json")) and os.path.isfile(os.path.join(d, "popup", "hbm_auto.js"))
    except OSError:
        return False


def ensure_package(fetch=None, chromium="131.0.0.0"):
    """The unpacked, patched Urban VPN folder (downloaded once). Returns (dir, error)."""
    d = ext_dir()
    if package_ready(d):
        return d, ""
    os.makedirs(tool_dir(), exist_ok=True)
    crx = os.path.join(tool_dir(), "urbanvpn.crx")
    try:
        data = b""
        if os.path.isfile(crx):
            data = open(crx, "rb").read()
        if not data.startswith(b"Cr24"):
            data = (fetch or _fetch)(CRX_URL.format(ver=chromium))
            if not data.startswith(b"Cr24"):
                return "", "the Chrome Web Store did not send the Urban VPN package"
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
            return "", f"Urban VPN package broken ({e}); it is downloaded again next time"
        log(f"vpn fallback: Urban VPN {v} unpacked to {d} (store id kept, Hark auto-connect page added)")
        return d, ""
    except Exception as e:
        log(f"vpn fallback: Urban VPN package failed: {e}")
        return "", f"Urban VPN package: {e}"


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
        """This profile should load Urban VPN (it was switched to it and not back yet)."""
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
        """The user's "Use fallback VPN": straight to Urban VPN (no test, no Browsec reconnect, no 10-min wait)."""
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
                self._fail(p, "a Hark reply kept streaming; Urban VPN was not loaded (needs a restart of this profile)")
            return
        if ph == "relaunch_wait":
            st = self.ctl.state.get(p.directory) or {}
            if st.get("t", 0) > r.get("t", now) + 3 and self.ctl.bridge_seen(p, 30):
                self.log(p, "profile back with Urban VPN loaded")
                self._fallback(p, relaunched=True)
            elif now - r.get("t", now) > RELAUNCH_WAIT:
                self._fail(p, "profile did not come back after the restart")
            return
        if ph == "package":
            if not self.pkg["busy"]:
                if self.pkg["dir"]:
                    self._fallback(p)
                else:
                    self._fail(p, self.pkg["err"] or "Urban VPN could not be downloaded")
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
                    if holder == URBAN_NAME:
                        self.log(p, "the profile already uses Urban VPN: reconnecting it")
                        self._fallback(p)
                    else:
                        r.update({"phase": "reconnect", "rc_t": self.ctl.vpn_reconnect(p), "msg": "Reconnecting Browsec…"})
                        self.log(p, "step 1: reconnect Browsec (off/on)")
            elif ph == "reconnect_test":
                if ok:
                    r.update({"phase": "idle", "ok_at": now, "bad_since": 0})
                    self.log(p, "Browsec reconnect fixed it: no fallback")
                else:
                    self.log(p, "step 2: still no internet after the Browsec reconnect -> Urban VPN")
                    self._fallback(p)
            elif ph == "fallback_test":
                if ok:
                    v = self.ctl.vpn_raw(p) or {}
                    r.update({"phase": "on", "msg": "", "bad_since": 0, "ok_at": now})
                    self.save_rec(p, active=True, on_at=now)
                    self.log(p, f"DONE: internet back through Urban VPN ({v.get('country') or r.get('country') or '?'})")
                else:
                    self.log(p, "Urban VPN connected but the internet test still fails")
                    self._fail(p, "Urban VPN connected but nothing loads")
            self.ctl.changed_soon()
            return
        if typ == "vpn_fallback":
            for s in res.get("steps") or []:
                self.log(p, f"  {s}")
            if res.get("need_install") and not r.get("relaunched"):
                self._install(p)
                return
            if ok:
                r.update({"phase": "fallback_test", "country": res.get("country", ""), "msg": "Testing Urban VPN…"})
                self.log(p, f"Urban VPN connected ({res.get('country') or '?'}{', wanted ' + res['wanted'] if res.get('wanted') and res.get('wanted') != res.get('country') else ''}): internet test")
                self._job(p, "vpn_nettest", tries=2)
            else:
                self._fail(p, f"Urban VPN: {res.get('err') or res.get('state') or 'did not connect'}", back=True)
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
            r.update({"phase": "package", "msg": "Getting Urban VPN…"})
            self.log(p, "getting the Urban VPN package (download once)")
            return
        v = self.ctl.vpn_raw(p) or {}
        cc = (v.get("country") or v.get("pac_country") or self.rec(p).get("country") or "").upper()
        if (v.get("ext") or "") != URBAN_NAME and len(cc) == 2:
            self.save_rec(p, country=cc)
        r.update({"phase": "fallback", "msg": "Connecting Urban VPN…", "relaunched": relaunched or r.get("relaunched", False)})
        self.log(p, f"step 3: Browsec off, Urban VPN on + connect (country {cc or 'any'})")
        self._job(p, "vpn_fallback", country=cc if len(cc) == 2 else "")
        self.ctl.changed_soon()

    def _install(self, p):
        r = self.fb[p.directory]
        self.save_rec(p, active=True)
        if self.ctl.is_working(p):
            r.update({"phase": "wait_idle", "t": self.now(), "msg": "Waiting for the Hark reply…"})
            self.log(p, "Urban VPN not loaded yet; a Hark reply is streaming: waiting before the restart")
            return
        self._relaunch(p)

    def _relaunch(self, p):
        r = self.fb[p.directory]
        urls = self.ctl.tab_urls(p.directory) or ["https://hark.com/chat"]
        r.update({"phase": "relaunch", "t": self.now(), "urls": urls, "msg": "Restarting profile with Urban VPN…"})
        self.log(p, f"restart with Urban VPN (it has no internet anyway); reopening {len(urls)} tab(s): {urls[0]}")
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
        self.log(p, "restart: launched with the bridge + Urban VPN")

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
            # leave the profile as it was: Urban VPN off, Browsec on again
            r["phase"] = "failed_back"
            self.log(p, "putting Browsec back on")
            self.save_rec(p, active=False)
            self._job(p, "vpn_back")
        self.ctl.changed_soon()


HBM_AUTO_JS = r"""// Hark Browser Manager (v1.0.36): added by the Manager to ITS OWN unpacked copy of "Urban VPN Proxy".
// Does nothing unless this popup page was opened as a tab with ?hbm_auto=1 (the Manager's VPN fallback, through the
// profile's Hark Bridge). Then it walks Urban VPN's first-run screens and presses Connect - the same clicks a person
// would make - and writes its progress into the tab title ("HBM:<state>:<detail>") for the bridge to read.
// Choices: the optional "Advanced Protection & Data Usage" consent is DECLINED; the "Welcome to Urban VPN" consent is
// accepted only when Urban VPN cannot be used without it; "Disable other extension" is NEVER pressed (it turns off every
// extension with the proxy permission, the Hark Bridge too) - the bridge turns Browsec off itself; upgrade/premium
// offers are closed, never bought.
(function () {
  const q = new URLSearchParams(location.search);
  if (q.get("hbm_auto") !== "1") return;
  const want = (q.get("cc") || "").toUpperCase();
  let wantName = "";
  try { if (want) wantName = new Intl.DisplayNames(["en"], { type: "region" }).of(want) || ""; } catch (e) {}
  const t0 = Date.now(), LIMIT = 95000;
  const st = { retries: 0, retryAt: 0, declined: 0, plays: 0, playAt: 0, ccTried: false, ccAt: 0, lastScreen: "", intAt: 0, intReload: 0 };
  const say = (s, d) => { document.title = "HBM:" + s + (d ? ":" + d : ""); };
  const vis = el => { if (!el) return false; const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const txt = el => String((el && (el.innerText || el.textContent)) || "").trim();
  const btns = () => Array.from(document.querySelectorAll("button, [role=button], .base-button, a")).filter(vis);
  const btn = rx => btns().find(b => rx.test(txt(b)));
  const click = el => { el.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, view: window })); };
  async function proxyOn() {
    try { const p = await chrome.proxy.settings.get({ incognito: false }); return (p.value || {}).mode === "fixed_servers" && /this_extension/.test(p.levelOfControl || ""); } catch (e) { return false; }
  }
  function currentName() {
    const w = document.querySelector(".main-page__location-selector-wrapper, .location-selector-wrapper, .location-view");
    const n = w && (w.querySelector(".location-view__name") || w);
    return txt(n).split("\n")[0].trim();
  }
  async function tick() {
    if (Date.now() - t0 > LIMIT) { say("fail", "timeout on " + (st.lastScreen || "start")); return; }
    const body = txt(document.body);
    const now = Date.now();
    if (document.querySelector(".interruption-page") || /being interrupted/i.test(body)) {
      st.lastScreen = "interrupted";
      if (!st.intAt) st.intAt = now;
      // the bridge turns Browsec off before opening this page; give Urban VPN a moment, reload once, never press its button
      if (now - st.intAt > 6000 && !st.intReload) { st.intReload = 1; say("wait", "interrupted, reload"); location.reload(); return; }
      if (now - st.intAt > 20000) { say("fail", "interrupted by another proxy extension"); return; }
      say("wait", "interrupted by another proxy extension");
      return setTimeout(tick, 800);
    }
    if (document.querySelector(".country-restricted-page")) { say("fail", "Urban VPN is restricted in this country"); return; }
    if (/Registration error/i.test(body) || (document.querySelector(".init-page__error-container") && btn(/^(Retry|Reset)$/i))) {
      st.lastScreen = "init error";
      const b = btn(/^(Retry|Reset)$/i);
      if (st.retries >= 4) { say("fail", "registration error (Urban VPN server busy / rate limit)"); return; }
      if (b && now - st.retryAt > 7000) { st.retries++; st.retryAt = now; say("init_retry", String(st.retries)); click(b); }
      return setTimeout(tick, 800);
    }
    if (document.querySelector(".permissions-page")) { say("fail", "Urban VPN asks for site access (permissions page)"); return; }
    const dec = btn(/^Decline$/i), acc = btn(/^Accept$/i);
    if (dec || acc) {
      st.lastScreen = "consent";
      const main = /Welcome to Urban VPN/i.test(body);
      if (dec && !(main && st.declined >= 1)) { st.declined++; say("consent", "declined" + (main ? " welcome" : " data usage")); click(dec); }
      else if (acc) { say("consent", "accepted welcome terms"); click(acc); }
      return setTimeout(tick, 1300);
    }
    // premium / rate-us / notices: close, never upgrade
    const notice = btn(/^(Got it|Ok|Close|No,? thanks|Maybe later|Not now|Skip)$/i);
    if (notice && !document.querySelector(".play-button")) { st.lastScreen = "notice"; click(notice); return setTimeout(tick, 800); }
    if (/Connecting to extension|Initializing/i.test(body) && !document.querySelector(".play-button")) { st.lastScreen = "init"; say("init"); return setTimeout(tick, 800); }
    const play = document.querySelector("button.play-button");
    if (play) {
      st.lastScreen = "main";
      const playing = play.classList.contains("play-button--playing"), loading = play.classList.contains("play-button--loading");
      if (playing && !loading && await proxyOn()) {
        const nm = currentName();
        say("connected", (want && wantName && nm.toLowerCase().includes(wantName.toLowerCase()) ? want : "") + "|" + nm);
        return;
      }
      if (loading || /Connecting/i.test(txt(document.querySelector(".connection-state__status-text")))) { say("connecting"); return setTimeout(tick, 800); }
      // the wanted country first (only while not connected, once): search box, first free match
      if (want && wantName && !st.ccTried && !currentName().toLowerCase().includes(wantName.toLowerCase())) {
        st.ccTried = true; st.ccAt = now;
        const inp = document.querySelector("input.location-selector-input__native");
        const opener = document.querySelector(".main-page__location-selector-wrapper .location-view, .main-page__location-selector-wrapper");
        if (!inp && opener) { click(opener); await new Promise(r => setTimeout(r, 900)); }
        const box = document.querySelector("input.location-selector-input__native");
        if (box) {
          box.value = wantName; box.dispatchEvent(new Event("input", { bubbles: true }));
          await new Promise(r => setTimeout(r, 900));
          const opt = Array.from(document.querySelectorAll(".selector-option")).filter(vis)
            .find(o => !o.classList.contains("selector-option--not-available") && txt(o).toLowerCase().includes(wantName.toLowerCase()));
          if (opt) { say("country", want); click(opt); return setTimeout(tick, 1500); }
          say("country", want + " not free, default");
          box.value = ""; box.dispatchEvent(new Event("input", { bubbles: true }));
          document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
        }
        return setTimeout(tick, 900);
      }
      if (!playing && now - st.playAt > 9000 && st.plays < 3) { st.plays++; st.playAt = now; say("connect", "press " + st.plays); click(play); }
      return setTimeout(tick, 900);
    }
    say("wait", "screen");
    setTimeout(tick, 900);
  }
  say("start", want);
  setTimeout(tick, 1200);
})();
"""
