r"""v1.0.38 Refresh recovery: ONE click checks a whole profile and fixes what it can, IN FRONT of the user.

Who starts it
  - the profile's own Refresh (master Refresh: Open card / list row button, Multi-View tile icon, ••• > Refresh profile)
    runs ALL steps: 1 bridge -> 2 Hark -> 3 VPN -> 4 usage + status -> 5 the existing refresh (VPN, activity, limit);
  - the VPN badge's refresh icon runs steps 1-3 (the VPN needs a working bridge and a Hark tab to be checked at all);
  - the Profiles page header Refresh runs steps 1-4 for every open profile, one profile at a time, then the existing
    refresh for all of them (step 5) and shows a summary (OK / FIXED / FAILED per profile).
  A manual click is VISIBLE: the profile's window comes to the front (restored when minimized; a docked one shows in the
  Manager / its Multi-View tile is raised), every page a step uses is the ACTIVE tab and stays on screen a moment, and the
  tab the user was on comes back only when the whole run is over. When a step FAILS the run stops there and that step's
  page stays on screen; the step is named on the badge, in the step list and in the log.
  Automatic recovery (the VPN watcher) stays quiet as before; it writes the same log.

Steps (each reports OK / FIXED / FAILED; WARN = works but needs the user, e.g. Hark signed out)
  1 bridge   closed browser -> opened; bridge missing -> installed (Extensions > Load unpacked, visible); Developer mode
             OFF -> ON; bridge switched off -> switched on (its Extensions page); old script -> reloaded; still silent ->
             reload + pairing tab -> the profile restarted with its tabs (not while a Hark reply streams).
  2 hark     the Hark tab (opened when there is none) is checked for a real page load, reloaded once when it shows an
             error. Not reachable while the VPN is bad -> the VPN is fixed first and Hark checked again after step 3.
  3 vpn      v1.0.39 FAST: one quick test -> (fails) ONE switch job with the kill switch: hide.me USA at once, Browsec
             only if it passes the US + internet test, else traffic stays blocked; also when the VPN is OFF / Unknown;
             v1.0.39 US lock: an exit country that is not United States fails this step too and is fixed back to US
             (Browsec on United States, else hide.me USA; never NL / CH); a failed geo lookup alone is no fault;
             Browsec not installed -> its Chrome Web Store page opens in that profile, hide.me gives internet meanwhile.
  4 status   stuck / old statuses cleared (Unknown from an old Refresh, a failed fallback note), usage re-checked.
  5 refresh  the existing Refresh for this profile (fresh VPN look, Hark activity, Check Limit).

Every step is written with a timestamp to <APPDATA>\recovery_logs\<profile id>.log (••• > Open recovery log)."""
import os
import threading
import time

from . import config

OK, FIXED, FAILED, WARN, RUN, WAIT, SKIP = "OK", "FIXED", "FAILED", "WARN", "RUN", "WAIT", "SKIPPED"
FULL = ("bridge", "hark", "vpn", "status", "refresh")
VPN_STEPS = ("bridge", "hark", "vpn")
ALL_STEPS = ("bridge", "hark", "vpn", "status")       # header Refresh: step 5 runs once for all profiles afterwards
TITLE = {"bridge": "Checking bridge", "hark": "Checking Hark", "vpn": "Checking VPN",
         "status": "Re-checking usage + status", "refresh": "Refreshing VPN · activity · limit"}
BROWSEC_STORE = "https://chromewebstore.google.com/detail/browsec-vpn-free-vpn-for-ch/omghfjlpggmjjaagoclmmobgdodcjboh"
HOLD = 1.5               # visible mode: each step's page stays in front at least this long
BEAT_WAIT = 45           # s for a fresh bridge report after a fix
PING_WAIT = 35           # s: an idle bridge reports every 30 s (heartbeat); a command wakes it sooner
RELOAD_WAIT = 30         # s for a silent bridge after reload + pairing tab
RESTART_WAIT = 75        # s for the bridge after the profile was restarted
OPEN_WAIT = 40           # s for a browser that was closed to come up with its bridge
HARK_WAIT = 75           # s for the bridge's Hark check (it loads / reloads the page itself, max ~65 s)
VPN_WAIT = 900           # s for the whole VPN check + fix (a hide.me restart included)
STATUS_WAIT = 30
REFRESH_WAIT = 60
VPN_BAD = ("noinet", "unknown", "off", "fbfail", "notus", "blocked")   # v1.0.39: "notus" = exit not US; "blocked" = kill switch holds the traffic


def log_dir():
    return os.path.join(config.APPDATA, "recovery_logs")


def log_path(p):
    tag = getattr(p, "tag", "") or "profile"
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in tag)
    return os.path.join(log_dir(), f"{safe}.log")


_log_lock = threading.Lock()


def write_log(p, line):
    """One timestamped line in this profile's recovery log (kept to the last ~2000 lines)."""
    try:
        os.makedirs(log_dir(), exist_ok=True)
        fp = log_path(p)
        with _log_lock:
            with open(fp, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S") + "  " + line.rstrip() + "\n")
            if os.path.getsize(fp) > 400_000:
                with open(fp, encoding="utf-8", errors="replace") as f:
                    keep = f.readlines()[-2000:]
                with open(fp, "w", encoding="utf-8") as f:
                    f.writelines(keep)
    except Exception as e:
        config.log(f"recovery log {getattr(p, 'tag', '?')}: {e}")


NAME = {"bridge": "Bridge", "hark": "Hark", "vpn": "VPN", "status": "Status", "refresh": "Refresh"}
SHORT_MAX = 44


def shorten(detail):
    """v1.0.40: one short line for the UI (the full detail goes to the log): the text before the first '(' / ';' /
    ' - ' / ' · ', at most SHORT_MAX characters."""
    d = (detail or "").strip()
    for sep in (" (", ";", " - ", " \u00b7 ", ": "):
        if sep in d:
            d = d.split(sep)[0]
    d = d.strip().rstrip("\u2026.").strip()
    return d if len(d) <= SHORT_MAX else d[:SHORT_MAX - 1].rstrip() + "\u2026"


class Stop(Exception):
    """A step failed: the run stops here (its page stays on screen). short = the one line the UI shows."""

    def __init__(self, detail, short=""):
        super().__init__(detail)
        self.detail = detail
        self.short = short


class Run:
    def __init__(self, p, steps, visible, kind):
        self.dir, self.tag, self.name = p.directory, p.tag, p.name
        self.steps, self.visible, self.kind = tuple(steps), bool(visible), kind
        self.t0 = time.time()
        self.rows = [{"step": s, "title": TITLE[s], "state": "", "detail": "", "short": ""} for s in self.steps]
        self.cur = -1
        self.done = False
        self.end_t = 0.0
        self.failed = ""            # the step that failed
        self.joins = 0              # clicks that followed this run instead of starting another
        self.hark_again = False     # step 2 waits for the VPN fix

    def row(self, step):
        return next(r for r in self.rows if r["step"] == step)

    def overall(self):
        st = [r["state"] for r in self.rows]
        if FAILED in st:
            return FAILED
        if not self.done:
            return RUN
        if WARN in st:
            return WARN
        if FIXED in st:
            return FIXED
        return OK

    def line_full(self, i):
        """The full line (recovery log)."""
        r = self.rows[i]
        n = f"{i + 1}/{len(self.rows)} {r['title']}"
        if r["state"] in ("", RUN):
            return n + "\u2026" + (f" {r['detail']}" if r["detail"] else "")
        return n + f"\u2026 {r['state']}" + (f": {r['detail']}" if r["detail"] else "")

    def short_of(self, i):
        """v1.0.40: the one short line of a step for the UI ('Bridge OK', 'Hark not reachable', 'VPN: switching to
        hide.me…', 'VPN failed: hide.me didn't connect'); the details are only in the log."""
        r = self.rows[i]
        nm, st, sh = NAME.get(r["step"], r["title"]), r["state"], r.get("short") or ""
        if st in ("", RUN):
            d = sh or shorten(r["detail"])
            return f"{nm}: {d[:1].lower() + d[1:]}\u2026" if d else f"{nm}\u2026"
        if sh:
            return sh
        return {OK: f"{nm} OK", FIXED: f"{nm} fixed", WARN: f"{nm}: needs you", FAILED: f"{nm} failed",
                WAIT: f"{nm}: waiting", SKIP: f"{nm} skipped"}.get(st, f"{nm} {st}")

    def line(self, i):
        return f"{i + 1}/{len(self.rows)} {self.short_of(i)}"

    def lines(self):
        return [self.line(i) for i in range(len(self.rows)) if self.rows[i]["state"] or i == self.cur]

    def status_full(self):
        """The long text (tooltips that may show details, the log)."""
        if not self.done:
            return self.line_full(max(self.cur, 0))
        o = self.overall()
        if o == FAILED:
            i = next(i for i, r in enumerate(self.rows) if r["state"] == FAILED)
            return f"Step {i + 1} failed: {self.rows[i]['title']}" + (f" ({self.rows[i]['detail']})" if self.rows[i]["detail"] else "")
        return self.status_text()

    def status_text(self):
        """Short text for the card badge / tooltip (v1.0.40: one short line)."""
        if not self.done:
            return self.line(max(self.cur, 0))
        o = self.overall()
        if o == FAILED:
            i = next(i for i, r in enumerate(self.rows) if r["state"] == FAILED)
            return self.short_of(i)
        fixed = [NAME.get(r["step"], r["title"]) for r in self.rows if r["state"] == FIXED]
        warn = [self.short_of(i) for i, r in enumerate(self.rows) if r["state"] == WARN]
        if warn:
            return "Needs you: " + "; ".join(warn)
        if fixed:
            return "Fixed: " + ", ".join(fixed)
        return "All OK"


class AllRun:
    """The header Refresh: master recovery for every open profile, one at a time, then the existing refresh."""

    def __init__(self, ps):
        self.dirs = [p.directory for p in ps]
        self.names = {p.directory: p.name for p in ps}
        self.runs = {}
        self.cur = ""
        self.done = False
        self.t0 = time.time()

    def summary(self):
        out = []
        for d in self.dirs:
            r = self.runs.get(d)
            out.append((self.names[d], r.overall() if r else ("SKIPPED" if self.done else "WAITING"), r.status_text() if r else ""))
        return out


class Recovery:
    """Runs the steps on a worker thread; every call into Qt-owned parts goes through call_main (the Qt thread)."""

    def __init__(self, ctl, call_main=None, sleep=time.sleep, threaded=True):
        self.ctl = ctl
        self.sleep = sleep
        self.threaded = threaded
        self.runs = {}             # profile dir -> latest Run
        self.all = None            # the latest AllRun
        self._lock = threading.Lock()
        self.call_main = call_main or _MainCaller.make()

    # ---------------- public ----------------
    def run_for(self, d):
        return self.runs.get(d)

    def busy(self, d):
        r = self.runs.get(d)
        return bool(r and not r.done)

    def all_busy(self):
        return bool(self.all and not self.all.done)

    def start(self, p, kind="master", visible=True):
        """Start a run for p, or follow the one already going (one run per profile). Returns the Run."""
        steps = {"master": FULL, "vpn": VPN_STEPS, "all": ALL_STEPS}[kind]
        with self._lock:
            cur = self.runs.get(p.directory)
            if cur and not cur.done:
                cur.joins += 1
                self._log(p, cur, f"click while a {cur.kind} run is going: following it")
                return cur
            run = Run(p, steps, visible, kind)
            self.runs[p.directory] = run
        self._go(lambda: self._run(p, run))
        return run

    def start_all(self, ps, visible=True, after=None):
        """Header Refresh: steps 1-4 for every profile in ps, one at a time; after() (the existing refresh) at the end."""
        with self._lock:
            if self.all and not self.all.done:
                return self.all
            ar = AllRun(ps)
            self.all = ar

        def work():
            try:
                for p in ps:
                    ar.cur = p.directory
                    cur = self.runs.get(p.directory)
                    if cur and not cur.done:            # its own Refresh is running: follow it
                        cur.joins += 1
                        run = cur
                        while not run.done:
                            self.sleep(0.5)
                    else:
                        run = Run(p, ALL_STEPS, visible, "all")
                        with self._lock:
                            self.runs[p.directory] = run
                        self._run(p, run)
                    ar.runs[p.directory] = run
                ar.cur = ""
                if after is not None:
                    self.call_main(after)
            finally:
                ar.done = True
                self._changed("")
        self._go(work)
        return ar

    # ---------------- engine ----------------
    def _go(self, fn):
        if self.threaded:
            threading.Thread(target=fn, daemon=True).start()
        else:
            fn()

    def _changed(self, d):
        f = getattr(self.ctl, "recovery_changed", None)
        if f is not None:
            try:
                f.emit(d)
            except Exception:
                pass

    def _log(self, p, run, msg):
        mode = "visible" if run is not None and run.visible else "background"
        write_log(p, f"[{mode}] {msg}")
        config.log(f"recovery {p.tag}: {msg}")

    def _set(self, p, run, step, state, detail="", short=""):
        r = run.row(step)
        r["state"], r["detail"], r["short"] = state, detail, short
        i = run.steps.index(step)
        if state not in ("", RUN, WAIT):
            self._log(p, run, run.line_full(i))
        elif state == WAIT:
            self._log(p, run, f"{i + 1}/{len(run.rows)} {r['title']}\u2026 WAIT: {detail}")
        self._changed(p.directory)

    def _progress(self, p, run, step, detail):
        r = run.row(step)
        if r["detail"] != detail:
            r["detail"] = detail
            r["short"] = ""
            if detail:
                self._log(p, run, f"{run.steps.index(step) + 1}/{len(run.rows)} {r['title']}\u2026 {detail}")
            self._changed(p.directory)

    def _run(self, p, run):
        ctl = self.ctl
        self._log(p, run, f"=== {('Refresh (master)' if run.kind == 'master' else 'VPN refresh' if run.kind == 'vpn' else 'Refresh all')} "
                          f"{p.name} started: {' -> '.join(run.steps)}")
        began = False
        try:
            if run.visible and ctl.profile_open(p):
                self.call_main(lambda: ctl.focus_profile(p))
                if ctl.bridge_live(p):
                    self._cmd(p, {"type": "rec_begin", "visible": True})
                    began = True
            for i, step in enumerate(run.steps):
                run.cur = i
                self._set(p, run, step, RUN)
                fn = getattr(self, "_step_" + step)
                try:
                    res = fn(p, run)
                    state, detail = res[0], res[1]
                    short = res[2] if len(res) > 2 else ""
                except Stop as e:
                    self._set(p, run, step, FAILED, e.detail, e.short)
                    run.failed = step
                    break
                except Exception as e:          # a bug or an unexpected error is a failed step, never a hang
                    config.log(f"recovery {p.tag}: step {step} error {e!r}")
                    self._set(p, run, step, FAILED, f"error: {str(e)[:80]}")
                    run.failed = step
                    break
                if state == WAIT:
                    self._set(p, run, step, WAIT, detail, short)
                    continue
                self._set(p, run, step, state, detail, short)
                if step == "bridge" and run.visible and not began and ctl.bridge_seen(p, 30):
                    self.call_main(lambda: ctl.focus_profile(p))
                    self._cmd(p, {"type": "rec_begin", "visible": True})
                    began = True
                if step == "vpn" and run.hark_again:
                    self._hark_again(p, run)
                    if run.failed:
                        break
        finally:
            if run.visible and began and ctl.bridge_seen(p, 75):
                # success: close the step tabs, the user's tab back; failure: the failing step's page stays on screen
                self._cmd(p, {"type": "rec_end", "restore": not run.failed})
            run.done = True
            run.end_t = time.time()
            self._log(p, run, f"=== {p.name}: {run.overall()} \u2014 {run.status_full()} ({run.end_t - run.t0:.0f} s)")
            self._changed(p.directory)
        return run

    # ---------------- helpers ----------------
    def _cmd(self, p, cmd):
        cmd = dict(cmd)
        cmd.setdefault("id", f"rec{int(time.time() * 1000)}")
        self.ctl.bridge.queue_command(self.ctl.bridge_key(p), cmd)
        return cmd["id"]

    def _st(self, p):
        return self.ctl.state.get(p.directory) or {}

    def _wait(self, cond, timeout, step=0.5):
        end = time.time() + timeout
        while time.time() < end:
            try:
                if cond():
                    return True
            except Exception:
                pass
            self.sleep(step)
        try:
            return bool(cond())
        except Exception:
            return False

    def _fresh_beat(self, p, t0, timeout=BEAT_WAIT, pair_after=12):
        """A bridge report newer than t0 (pairs the bridge once when it stays silent)."""
        paired = [False]

        def cond():
            if self._st(p).get("t", 0) > t0:
                return True
            if not paired[0] and time.time() - t0 > pair_after:
                paired[0] = True
                self.call_main(lambda: self.ctl.pair_bridge(p))
            return False
        return self._wait(cond, timeout)

    def _ver_ok(self, p):
        want = getattr(self.ctl, "ext_version", "")
        return not want or self.ctl.bridge_ver(p) == want

    # ---------------- step 1: bridge ----------------
    def _step_bridge(self, p, run):
        ctl = self.ctl
        fixed = []
        if not ctl.profile_open(p):
            self._progress(p, run, "bridge", "browser closed: opening it")
            t0 = time.time()
            self.call_main(lambda: ctl.open_in(p, "https://hark.com/chat"))
            ok = self._wait(lambda: ctl.profile_open(p) and self._st(p).get("t", 0) > t0, OPEN_WAIT, 1.0)
            if not ctl.profile_open(p):
                raise Stop("browser did not open")
            fixed.append("browser opened")
            if ok and self._ver_ok(p):
                return FIXED, ", ".join(fixed) + f" · bridge live v{ctl.bridge_ver(p)}"
        if not ctl.bridge_live(p) and ctl.bridge_seen(p, 120):
            # an idle bridge (no Hark tab) only reports every ~30 s: ask it for a report before calling it dead
            self._progress(p, run, "bridge", "waiting for the bridge's report")
            t0 = time.time()
            self._cmd(p, {"type": "rescan"})
            self._wait(lambda: self._st(p).get("t", 0) > t0, PING_WAIT)
            self._progress(p, run, "bridge", "")
        if ctl.bridge_live(p) and self._ver_ok(p):
            return (FIXED if fixed else OK), ", ".join(fixed + [f"live v{ctl.bridge_ver(p)}"])
        if ctl.bridge_live(p):
            old = ctl.bridge_ver(p) or "?"
            self._progress(p, run, "bridge", f"old bridge v{old}: reloading it")
            t0 = time.time()
            self.call_main(lambda: ctl.reload_bridge(p))
            if self._wait(lambda: self._st(p).get("t", 0) > t0 and self._ver_ok(p), BEAT_WAIT):
                return FIXED, f"bridge v{old} -> v{ctl.bridge_ver(p)} (reloaded)"
            self._progress(p, run, "bridge", f"still v{ctl.bridge_ver(p) or '?'} after the reload")
        # not live (or the reload did not take): what is wrong with it?
        try:
            disk = ctl.bridge_disk_state(p)
        except Exception as e:
            disk = {"installed": True, "dev_mode": None, "records": [], "err": str(e)}
        self._log(p, run, f"bridge not live: installed={disk.get('installed')} developer_mode={disk.get('dev_mode')} records={disk.get('records')}")
        if not disk.get("installed"):
            self._progress(p, run, "bridge", "bridge not installed: installing it (Extensions > Load unpacked)")
            t0 = time.time()
            ok, msg = ctl.rec_install_bridge(p, run.visible)
            if not ok and not ctl.bridge_disk_state(p).get("installed"):
                self._progress(p, run, "bridge", f"install: {msg}; trying once more")
                self.sleep(2)
                t0 = time.time()
                ok, msg = ctl.rec_install_bridge(p, run.visible)
            if not ok:
                raise Stop(f"bridge install failed: {msg}")
            if not self._fresh_beat(p, t0, BEAT_WAIT, pair_after=6):
                raise Stop("bridge installed but it did not connect (no report in time)")
            return FIXED, f"bridge installed + connected v{ctl.bridge_ver(p) or '?'}"
        if disk.get("dev_mode") is not True:
            self._progress(p, run, "bridge", "Developer mode is OFF: switching it ON")
            t0 = time.time()
            res, msg = ctl.rec_enable_devmode(p, run.visible)
            if res == "blocked":
                raise Stop(f"Developer mode blocked by policy ({msg})")
            if res in ("on", "already"):
                if self._fresh_beat(p, t0):
                    return FIXED, "Developer mode ON, bridge live"
                fixed.append("Developer mode ON")
            else:
                self._progress(p, run, "bridge", f"Developer mode: {msg}")
        if any(st == 0 for _loc, st in disk.get("records") or []) and not ctl.bridge_live(p):
            self._progress(p, run, "bridge", "bridge is switched off: switching it on (its Extensions page)")
            t0 = time.time()
            ok, msg = ctl.rec_enable_bridge(p, run.visible)
            self._log(p, run, f"switch bridge on: {ok} ({msg})")
            if ok and self._fresh_beat(p, t0):
                return FIXED, "bridge switched on, live"
        if not ctl.bridge_live(p):
            self._progress(p, run, "bridge", "bridge silent: reloading it + pairing tab")
            t0 = time.time()
            self.call_main(lambda: ctl.reload_bridge(p))
            if self._fresh_beat(p, t0, RELOAD_WAIT):
                return FIXED, "bridge reloaded, live" if self._ver_ok(p) else f"bridge live v{ctl.bridge_ver(p)}"
        # last resort: restart this profile with its tabs (never while a Hark reply streams)
        if ctl.is_working(p):
            raise Stop("bridge not responding; a Hark reply is streaming, so the profile was not restarted")
        self._progress(p, run, "bridge", "bridge still silent: restarting this profile (tabs reopened)")
        t0 = time.time()
        ok, msg = ctl.rec_restart(p)
        if not ok:
            raise Stop(f"restart failed: {msg}")
        if self._wait(lambda: self._st(p).get("t", 0) > t0 and self._ver_ok(p), RESTART_WAIT, 1.0):
            return FIXED, f"profile restarted, bridge live v{ctl.bridge_ver(p)}"
        if ctl.bridge_live(p):
            return WARN, f"bridge live but v{ctl.bridge_ver(p)} (Stop + Play this profile once)"
        raise Stop("bridge not responding (reload, re-pair and restart did not help)")

    # ---------------- step 2: Hark ----------------
    def _hark_check(self, p, run):
        t0 = time.time()
        self._cmd(p, {"type": "hark_check", "visible": run.visible})
        if not self._wait(lambda: self._st(p).get("hark_check_t", 0) >= t0, HARK_WAIT):
            return None
        return self._st(p).get("hark_check") or {}

    def _step_hark(self, p, run):
        self._progress(p, run, "hark", "opening the Hark tab" if not self.ctl.tab_urls(p.directory) else "loading the Hark tab")
        r = self._hark_check(p, run)
        if r is None:
            raise Stop("the bridge did not answer the Hark check")
        return self._hark_result(p, run, r, first=True)

    def _hark_result(self, p, run, r, first):
        how = ("opened, " if r.get("opened") else "") + ("reloaded, " if r.get("reloaded") else "")
        if r.get("ok"):
            if r.get("signin"):
                return WARN, f"{how}reachable but signed out: sign in to Hark in this profile", "Hark: sign in needed"
            return (FIXED if (r.get("reloaded") or r.get("opened")) else OK), f"{how}hark.com loads".replace(", hark", " · hark")
        why = r.get("why") or "not reachable"
        st, info = self.ctl.vpn(p)
        if first and "vpn" in run.steps:
            # most often the VPN (the badge can still show the last good look): the VPN step runs a REAL internet test
            # and fixes it, then Hark is checked again; a Hark that still does not load then fails step 2
            run.hark_again = True
            return WAIT, f"not reachable ({why}); checking / fixing the VPN first (badge: {' '.join(x for x in (st, info) if x)}), Hark re-checked after", "Hark not reachable"
        raise Stop(f"hark.com not reachable ({why})" + ("" if first else " although the VPN check passed"), "Hark not reachable")

    def _hark_again(self, p, run):
        run.hark_again = False
        self._set(p, run, "hark", RUN, "re-checking after the VPN fix")
        r = self._hark_check(p, run)
        try:
            if r is None:
                raise Stop("the bridge did not answer the Hark check")
            res = self._hark_result(p, run, r, first=False)
            state, detail = res[0], res[1]
            self._set(p, run, "hark", FIXED if state == OK else state, ("after the VPN fix: " + detail),
                      res[2] if len(res) > 2 else ("Hark OK" if state in (OK, FIXED) else ""))
        except Stop as e:
            self._set(p, run, "hark", FAILED, e.detail, e.short)
            run.failed = "hark"

    # ---------------- step 3: VPN ----------------
    def _step_vpn(self, p, run):
        ctl = self.ctl
        fb = ctl.vpnfb
        raw = ctl.vpn_raw(p) or {}
        exts = raw.get("exts")
        notes = []
        if exts is not None and not any("browsec" in (x.get("name") or "").lower() for x in exts):
            # Browsec is not in this profile: its store page in front (adding it needs the user's click on the store's
            # own "Add to Chrome"); hide.me gives internet meanwhile
            self._progress(p, run, "vpn", "Browsec not installed: opening its Chrome Web Store page")
            if run.visible:
                self._cmd(p, {"type": "rec_tab", "url": BROWSEC_STORE, "kind": "store"})
                self.sleep(HOLD)
            notes.append("Browsec not installed (store page opened: click 'Add to Chrome')")
            if not fb.auto_on() and not any(x.get("en") for x in exts):
                raise Stop(notes[0] + "; Auto fallback VPN (hide.me) is OFF")
        before = ctl.vpn(p)
        t0 = time.time()
        mode = self.call_main(lambda: fb.start_check(p, visible=run.visible, need_vpn=True))
        self._log(p, run, f"VPN check started ({mode}); badge before: {' '.join(x for x in before if x)}")
        if mode == "look":
            raise Stop("bridge not reachable for the VPN check")

        def cond():
            fr = fb.run(p)
            self._progress(p, run, "vpn", fr.get("msg") or "")
            return fb.done_since(p, t0) if mode != "busy" else not fb.busy(p)
        if not self._wait(cond, VPN_WAIT, 1.0):
            raise Stop("VPN check did not finish in time", "VPN: timed out")
        t1 = time.time()
        self.call_main(lambda: ctl.vpn_check(p))
        self._wait(lambda: self._st(p).get("vpn_fresh_t", 0) >= t1, 30)
        st, info = ctl.vpn(p)
        fr = fb.run(p)
        fixes = int(fr.get("fixes") or 0)
        now = " ".join(x for x in (st, info) if x)
        if st == "on":
            detail = f"VPN on · {info}" if info else "VPN on (country unknown: geo lookup failed, VPN kept)"
            short = f"VPN on · {info}" if info else "VPN on"
            if notes:
                return WARN, detail + " · " + "; ".join(notes), short + " · Browsec missing"
            return (FIXED if fixes else OK), detail + (f" (was {' '.join(x for x in before if x)})" if fixes else ""), short
        why = fr.get("why") or fr.get("msg") or ""
        base = ctl.vpn_base(p) if hasattr(ctl, "vpn_base") else (st, info)
        if st == "blocked" or base[0] == "blocked":
            self._log(p, run, "[killswitch] VPN step FAILED: hide.me USA and Browsec both failed the US + internet test; "
                              "traffic stays BLOCKED (nothing goes direct from the real IP)")
            raise Stop("VPN failed · traffic blocked" + (f": {why}" if why else "") + ("; " + "; ".join(notes) if notes else ""),
                       "VPN failed: " + (fr.get("short") or "hide.me didn't connect"))
        if st == "notus" or base[0] == "notus":
            cc = (info if st == "notus" else base[1]) or "?"
            self._log(p, run, f"[country] VPN step FAILED: exit country {cc} is not United States (location locked to US)")
            raise Stop(f"VPN not in United States (exit {cc})" + (f": {why}" if why else "") + ("; " + "; ".join(notes) if notes else ""),
                       f"VPN not US (exit {cc})")
        raise Stop(f"VPN still '{now}'" + (f": {why}" if why else "") + ("; " + "; ".join(notes) if notes else ""),
                   "VPN failed" + (": " + fr["short"] if fr.get("short") else ""))

    # ---------------- step 4: usage + status ----------------
    def _step_status(self, p, run):
        ctl = self.ctl
        cleared = self.call_main(lambda: ctl.clear_stuck(p)) or []
        t0 = time.time()
        self.call_main(lambda: ctl.usage_check(p, "refresh recovery"))
        self._cmd(p, {"type": "rescan"})
        got = self._wait(lambda: ctl.usage_answered(p, t0) and self._st(p).get("full_t", 0) > t0, STATUS_WAIT)
        detail = ("cleared: " + ", ".join(cleared) + " · ") if cleared else ""
        if not got:
            if self._st(p).get("full_t", 0) > t0:
                return WARN, detail + "status fresh, usage gave no answer"
            raise Stop(detail + "no fresh status from the bridge")
        u = ctl.usage_text(p)
        return (FIXED if cleared else OK), detail + f"status {ctl.status(p)} · usage {u}"

    # ---------------- step 5: the existing refresh ----------------
    def _step_refresh(self, p, run):
        ctl = self.ctl
        if not self._wait(lambda: not (ctl.fr or {}).get("running"), REFRESH_WAIT):
            raise Stop("another Refresh is still running")
        t0 = time.time()
        started = self.call_main(lambda: ctl.fresh_refresh(only=[p.directory]))
        if not started:
            raise Stop("refresh did not start")
        if not self._wait(lambda: not ctl.fr.get("running") and (ctl.fr.get("end") or 0) >= t0, REFRESH_WAIT):
            raise Stop("refresh did not finish")
        r = (ctl.fr.get("res") or {}).get(p.directory) or {}
        unk = [k for k in ("vpn", "activity", "limit") if r.get(k) == "unknown"]
        act = r.get("activity")
        if unk:
            return WARN, "no fresh answer for " + ", ".join(unk)
        return OK, f"activity {act} · VPN, limit fresh"


class _MainCaller:
    """Runs a callable on the Qt (GUI) thread and waits for its result; direct call when already there / no Qt app."""

    @staticmethod
    def make():
        try:
            from PySide6.QtCore import QObject, Signal, QCoreApplication

            class _Relay(QObject):
                sig = Signal(object)

                def __init__(self):
                    super().__init__()
                    self.sig.connect(self._run)

                def _run(self, job):
                    fn, box, ev = job
                    try:
                        box.append((True, fn()))
                    except Exception as e:
                        box.append((False, e))
                    finally:
                        ev.set()

            app = QCoreApplication.instance()
            if app is None:
                return lambda fn: fn()
            relay = _Relay()
            relay.moveToThread(app.thread())
            main = app.thread()

            def call(fn, timeout=120):
                from PySide6.QtCore import QThread
                if QThread.currentThread() == main:
                    return fn()
                box, ev = [], threading.Event()
                relay.sig.emit((fn, box, ev))
                if not ev.wait(timeout):
                    raise TimeoutError("UI thread busy")
                ok, v = box[0]
                if not ok:
                    raise v
                return v
            call.relay = relay
            return call
        except Exception:
            return lambda fn: fn()
