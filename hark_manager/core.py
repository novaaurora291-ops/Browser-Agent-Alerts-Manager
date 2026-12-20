"""Controller: profiles + live state from the bridge, alert lifecycle, notifications, previews."""
import threading
import os
import time
EXT_VERSION = "1.0.40"   # must equal extension/manifest.json "version"
# v1.0.34: the bridge's reason for an unverified VPN look -> the short text on the badge
VPN_WHY = {"ip check failed": "Proxy not answering", "proxy api": "Proxy API error", "error": "Check failed",
           "old bridge script": "Extension updating", "no page check": "No Hark tab to check"}
ALERT_GRACE = 15  # an alert Hark no longer shows as waiting (live DOM) is cleared after this many seconds

from PySide6.QtCore import QObject, QTimer, Signal

from . import frame_guard
from . import chrome, notify, config, repo_team, multiselect, short_names
from .alerts import AlertStore
from .bridge import Bridge
from .get_note import NoteRequests
from .project_notes import ProjectNotes, chat_url, project_of
from .usage import UsageStore, reading_from, INTERVAL as USAGE_INTERVAL
from . import low_usage
from .config import Settings, get_bot_token, log

RECONNECT_GAP = 75  # seconds of silence after which a returning bridge gets a fresh usage check
from .vpn_fallback import LOCK_CC   # v1.0.39: every VPN exit must be this country (United States)
STALE = 20  # seconds without a report = bridge not live for that profile


def conv_key(url):
    """Stable id of a Hark conversation: project:<uuid> or chat."""
    import re
    m = re.search(r"hark\.com/project/([0-9a-fA-F-]{8,})", url or "")
    if m:
        return "project:" + m.group(1).lower()
    return "chat"


HOSTED_FILE = os.path.join(config.APPDATA, "hosted.json")


class Hosted(dict):
    """Windows hosted inside the Manager, mirrored to disk: if the Manager dies while hosting them, Windows closes
    those browser windows with it, and the next start reopens them (with their tabs) through each profile's bridge."""
    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl

    def _save(self):
        import json
        try:
            os.makedirs(os.path.dirname(HOSTED_FILE), exist_ok=True)
            with open(HOSTED_FILE, "w", encoding="utf-8") as f:
                json.dump({"dirs": list(self.keys()), "tabs": {d: self.ctl.tab_urls(d) for d in self.keys()},
                           "t": time.time()}, f)
        except Exception as e:
            log(f"hosted save: {e}")

    def __setitem__(self, k, v):
        super().__setitem__(k, v)
        self._save()

    def __delitem__(self, k):
        super().__delitem__(k)
        self._save()

    def pop(self, k, *d):
        r = super().pop(k, *d)
        self._save()
        return r


class Controller(QObject):
    changed = Signal()                 # profiles/status/alerts changed
    previews_changed = Signal()
    new_alert = Signal(dict)           # fresh alert -> desktop notification
    telegram_status = Signal(bool, str)
    need_telegram_setup = Signal(str)
    limit_result = Signal(str, dict)   # profile_dir, read-only Hark limit probe from the bridge
    view_request = Signal(str, str)    # profile_dir, preferred window title -> show it inside the Manager
    team_changed = Signal()            # Shared Repo Team saved / worktrees verified
    verify_done = Signal(str, dict)    # verify id, result
    dispatch_update = Signal(str, dict)  # dispatch id, record
    refresh_progress = Signal(int, int)  # profiles fully answered, profiles asked (Profiles page Refresh)
    refresh_done = Signal(dict)          # profile_dir -> {"vpn", "activity", "limit"}: fresh value or "unknown"
    stop_done = Signal(str, bool, str)   # profile_dir, closed, detail (Stop button: that profile's own Cent only)
    delete_done = Signal(list, list)     # deleted [{key, name, ...}], refused / failed [{key, name, why}]
    low_usage_alert = Signal(str, dict)  # profile_dir, {tag, name, left, text}: Low Usage Alert popup (voice already played)
    vpn_alert_sig = Signal(str, str)     # v1.0.36 profile_dir, text: "Fallback VPN failed" desktop notification
    recovery_changed = Signal(str)       # v1.0.38 Refresh recovery: a step of this profile changed ('' = header run)
    _del_finish = Signal(list, list)     # worker thread -> UI thread: folders removed / refused

    def __init__(self, staged=False):
        """staged=True (v1.0.28 startup splash): nothing is loaded here; the splash runs startup_steps() one per
        event-loop turn (the slow keyring / file part of loading profiles on a worker thread) so it never freezes.
        staged=False loads everything at once, in the same order (tests, older callers)."""
        super().__init__()
        self._staged = staged
        self._steps = [("Loading settings…", self._init_settings, False),
                       ("Starting bridge…", self._init_bridge, False),
                       ("Loading data…", self._init_stores, False),
                       ("Loading profiles…", self._prefetch_profiles, True),
                       ("Loading profiles…", self.reload_profiles, False),
                       ("Checking usage…", self._init_timers, False),
                       ("Starting Phone Link…", self._init_phone, False),
                       ("Checking for updates…", self._init_updates, False)]
        if not staged:
            for _label, f, _thread in self._steps:
                f()

    def startup_steps(self):
        """[(status line, step, run_on_worker_thread)] in order; a worker step touches no Qt object."""
        return list(self._steps)

    def _init_settings(self):
        self.settings = Settings()
        self._del_finish.connect(self._finish_delete)
        self.alerts = AlertStore()

    def _init_bridge(self):
        from .vpn_fallback import Fallback
        self.vpnfb = Fallback(self)
        self.stop_done.connect(self.vpnfb.on_stop_done)
        from .recovery import Recovery
        self.ext_version = EXT_VERSION
        self.recovery = Recovery(self)        # v1.0.38 master Refresh / VPN refresh icon / header Refresh
        self.bridge = Bridge()
        self.bridge.ext_version = EXT_VERSION
        self.bridge_ok = self.bridge.start()

    def _init_stores(self):
        self.verifies = {}    # verify id -> {tag, url, t}
        self.dispatches = {}  # dispatch id -> record (Safe Dispatch)
        self.sent_keys = {}   # (tag, url, sha256(prompt)) -> dispatch id: the same prompt is never sent twice
        self.worktrees_ok = {}  # alias -> (ok, reason) from the last git check
        self._load_dispatches()  # Sent / Unconfirmed survive a restart: the same prompt is never sent twice
        self.notes = ProjectNotes()          # Get Note: per profile + chat, survives browser close and restart
        self._prev_snapshot = self._read_prev_snapshot()   # last run's open profiles -> Last Used for closes we missed
        QTimer.singleShot(6000, self._seed_closed_from_snapshot)
        self.getnote = NoteRequests(self)
        self.getnote.changed.connect(lambda _tag: self.changed.emit())
        from .cover import CoverRequests
        self.cover = CoverRequests(self)     # v1.0.32 Project Cover: Get Cover per profile + chat (Live Multi-View)
        self.cover.changed.connect(lambda _tag: self.changed.emit())
        from .setup_state import SetupState
        self.setup_state = SetupState()      # per-profile setup progress: Retry / restart resume the same step
        from .hello import HelloSender
        self.hello = HelloSender(self)       # referral signup: 'Hi' once per profile, survives Retry + restart
        self.hello.changed.connect(lambda _tag: self.changed.emit())
        self.usage = UsageStore()            # Live Usage Monitor: last reading per profile, survives close + restart
        self.usage_asked = {}                # profile tag -> time the last usage_check was queued
        self.low_usage = low_usage.LowUsageAlerts()   # Low Usage Voice Alert: alerted state per profile ID, survives restart
        from .auto_handoff import AutoHandoff
        self.handoff = AutoHandoff(self, self.low_usage)   # Auto Handoff: the handoff prompt once per low episode
        self.handoff.changed.connect(lambda _tag: self.changed.emit())
        self.cent_error = ""
        self.fr = {}          # last Profiles-page Refresh: {"t0", "end", "running", "res": {dir: {check: value}}}
        self.profiles = []
        self.by_email = {}
        self.by_tag = {}
        self.state = {}       # profile_dir -> {"t":..., "tabs":[...], "hark":{tabId: state}}
        self.windows = {}     # profile_dir -> [(hwnd,title,aumid,minimized)]
        self.embedded = Hosted(self)  # profile_dir -> hwnd of its browser window currently hosted inside the Manager
        self.no_dock = set()  # profile dirs whose windows must stay on the desktop for now (setup, bridge install)
        self.bot_dirs = set() # v1.0.18: profiles shown in the Live Multi-View (their bridge shows the running bot)
        self.voice_log = []   # v1.0.22: (profile tag, voice note send result) reported by the bridges

        self.previews = {}    # profile_dir -> png bytes
        self.tg_ok = False
        self.tg_msg = "Telegram not set up"
        self._capturing = False
        self.seen = {}        # alert qid -> last time a live Hark tab showed it still waiting
        # alerts made by the older detector (scanned old messages for "?") are not trustworthy: clear them once
        for a in self.alerts.open_alerts():
            if a.get("v") != 2:
                self.alerts.resolve(a, "made by older detector, re-checked live")

    def _prefetch_profiles(self):
        """Worker thread, before reload_profiles: each managed profile's bridge token (Windows Credential Manager,
        slow on first use) and its bridge copy on disk, so reload_profiles on the UI thread only hits warm caches."""
        cent = self.cent_exe()
        cdir = os.path.dirname(chrome.norm_path(cent)) if cent else ""
        done = set()
        for m in self.settings["managed_profiles"] or []:
            try:
                rexe = chrome.norm_path((m.get("exe") or "").strip('"'))
                if m.get("legacy") or not cent or (rexe and os.path.dirname(rexe) != cdir):
                    continue
                config.bridge_token(m["id"])
                if os.path.isdir(m["data_dir"]):
                    config.ensure_profile_extension(m["data_dir"], m["id"])
                    done.add(m["data_dir"])
            except Exception as e:
                log(f"startup prefetch {m.get('id')}: {e}")
        self._prefetched = done           # the next reload_profiles (right after, UI thread) skips these copies

    def _init_timers(self):
        self.t_bridge = QTimer(self, timeout=frame_guard.later(self.drain_bridge, "drain_bridge"), interval=400)
        self.t_bridge.start()
        if not self._staged:
            QTimer.singleShot(1500, self.recover_hosted)   # staged: the splash's last step, once the window exists
        self.t_hosted = QTimer(self, interval=10000, timeout=lambda: self.embedded and self.embedded._save())
        self.t_hosted.start()
        self.t_windows = QTimer(self, timeout=frame_guard.later(self.refresh_windows, "refresh_windows"), interval=1500)
        self.t_windows.start()
        self.t_prev = QTimer(self, timeout=frame_guard.later(self.refresh_previews, "refresh_previews"))
        self.apply_preview_interval()
        QTimer.singleShot(300, self.refresh_windows)
        QTimer.singleShot(800, self.refresh_previews)
        QTimer.singleShot(500, self.check_telegram)
        self.t_dispatch = QTimer(self, timeout=frame_guard.later(self._dispatch_tick, "dispatch"), interval=500)
        self.t_dispatch.start()
        self.t_snap = QTimer(self, timeout=frame_guard.later(lambda: self._write_snapshot(background=True), "write_snapshot"), interval=4000)
        self.t_snap.start()
        # v1.0.36 VPN fallback (hide.me) watcher: every 5 s, per profile, never more than one attempt per 10 min
        self.t_vpnfb = QTimer(self, timeout=frame_guard.later(self.vpnfb.tick, "vpnfb"), interval=5000)
        self.t_vpnfb.start()
        QTimer.singleShot(8000, self.vpnfb.prefetch)
        self.t_usage = QTimer(self, timeout=lambda: self.usage_check_all("monitor"), interval=USAGE_INTERVAL * 1000)
        if self.settings["usage_monitor"]:
            self.t_usage.start()
            QTimer.singleShot(3000, lambda: self.usage_check_all("monitor start"))

    def _init_phone(self):
        # v1.0.26 Phone Link (Settings, default OFF): the user's own phone controls this Manager; ON survives a restart
        from .phone_backend import PhoneLink
        self.phone = PhoneLink(self)
        if self.settings["phone_link"]:
            if self._staged:
                self.phone.start()       # splash step: server up + tunnel starting (its own threads) before the window
            else:
                QTimer.singleShot(2500, self.phone.start)

    def _init_updates(self):
        # v1.0.29 Update from GitHub: checks every 30 min; Update now runs the detached updater (update_runner.py);
        # a version started by the updater marks the update done here
        from .update_mgr import UpdateManager
        self.updates = UpdateManager(self)

    # ---------- profiles ----------
    def reload_profiles(self):
        """Only Cent Browser profiles made by this tool, linked to the configured Cent install. Google Chrome's
        own profiles (and Edge / Brave) are not scanned at all."""
        # v1.0.40 short names C1, C2, C3: the one-time migration on the first start of 1.0.40, later only numbering
        # of profiles without a number (never a re-rename); ids / folders never change
        try:
            if short_names.migrate(self.settings, log):
                self.settings.save()
        except Exception as e:
            log(f"short names migrate: {e}")
        aliases = self.settings["aliases"] or {}
        cent = self.cent_exe()
        chrome.set_cent_exe(cent)
        self.cent_error = self.cent_status()[1]
        cdir = os.path.dirname(chrome.norm_path(cent)) if cent else ""
        managed = []
        # v1.0.40: the same Profile object per directory across reloads, so every card / row / tile / window that
        # holds one shows a renamed profile (C1, a new prefix, Undo) at its next refresh: no Stop + Play needed
        known = {p.directory: p for p in (getattr(self, "profiles", None) or [])}
        for m in self.settings["managed_profiles"] or []:
            rexe = chrome.norm_path((m.get("exe") or "").strip('"'))
            if m.get("legacy") or not cent or (rexe and os.path.dirname(rexe) != cdir):
                continue      # made with another browser / another Cent install: kept in settings, not linked
            d = "hbm:" + m["id"]
            p = known.get(d) or chrome.Profile(d, m.get("name") or m["id"])
            p.chrome_name = short_names.display_name(self.settings, m) or m["id"]
            p.kind, p.tag, p.data_dir, p.exe = "managed", m["id"], m["data_dir"], m.get("exe", "")
            p.email = chrome.managed_email(p.data_dir) or m.get("email", "")
            al = aliases.get(p.directory, "")
            # short names locked: an old alias never shows; unlocked: a Rename alias shows instead of C<N>
            p.alias = "" if (al and short_names.enabled(self.settings) and short_names.locked(self.settings)) else al
            p.old_name = short_names.old_name(m)
            p.num = int(m.get("num") or 0)
            managed.append(p)
        self.profiles = managed
        self.alerts.only = {p.directory for p in managed}
        # bridge reports are matched by each profile's own tag only (a bridge in personal Chrome maps to nothing)
        self.by_email = {}
        self.by_tag = {p.tag: p for p in managed}
        # each managed profile's own bridge token: only requests carrying it are accepted
        toks = {}
        for p in managed:
            try:
                toks[p.tag] = config.bridge_token(p.tag)
                # current bridge files + this profile's token in its own copy: a running older bridge is told to
                # reload (bridge.py) and comes back as the new version, authenticated
                if os.path.isdir(p.data_dir) and p.data_dir not in getattr(self, "_prefetched", ()):
                    config.ensure_profile_extension(p.data_dir, p.tag)
            except Exception as e:
                log(f"bridge token {p.tag}: {e}")
        self.bridge.set_tokens(toks)
        self._prefetched = set()          # later reloads check the bridge copies again
        self.changed.emit()

    def bridge_key(self, p):
        if p.managed:
            return p.tag
        st = self.state.get(p.directory) or {}
        return st.get("tag") or (p.email or "").lower()

    def cent_exe(self):
        """The configured Cent Browser chrome.exe (Settings), else Cent found in its usual install folders.
        Any other browser is refused: this tool works with Cent Browser only."""
        exe = (self.settings["browser_exe"] or "").strip().strip('"')
        if exe and chrome.is_cent_exe(exe):
            return exe
        found = chrome.detect_cent()
        if found and not exe:
            self.settings["browser_exe"] = found
            self.settings.save()
        return found if found and not exe else ""

    browser_exe = cent_exe

    def cent_status(self):
        """(ok, message) about the Cent Browser exe, shown in Settings when something is wrong."""
        exe = (self.settings["browser_exe"] or "").strip().strip('"')
        if exe:
            if not os.path.isfile(exe):
                return False, f"Cent Browser exe nahi mili: {exe}. Settings mein sahi Cent chrome.exe chunein."
            if not chrome.is_cent_exe(exe):
                return False, f"Yeh Cent Browser nahi hai: {exe}. Sirf Cent Browser supported hai."
            return True, ""
        found = chrome.detect_cent()
        if not found:
            return False, "Cent Browser install nahi mila. Settings mein Cent Browser ki chrome.exe chunein."
        return True, ""

    def exe_for(self, p):
        """Every profile runs on the configured Cent exe (the one its windows are matched against)."""
        return self.cent_exe()

    def open_in(self, p, url=None, new_window=False, extra=None):
        exe = self.cent_exe()
        if not exe:
            log(f"open {p.directory}: Cent Browser path not set, nothing launched")
            return False
        # the name given in Add profile / Rename is Cent's own profile name (avatar menu), set while Cent is closed
        if not self.windows.get(p.directory) and p.directory not in self.embedded:
            try:
                chrome.set_profile_name(p.data_dir, p.name)
            except Exception as e:
                log(f"profile name {p.directory}: {e}")
            try:
                chrome.ensure_developer_mode(p.data_dir)
            except Exception as e:
                log(f"developer mode {p.directory}: {e}")
        m = self._managed_rec(p.tag) or {}
        if not m.get("tagged") and not url:
            url = "https://hark.com/"
        dock = bool(self.settings["keep_docked"]) and p.directory not in self.no_dock
        try:
            ext = config.ensure_profile_extension(p.data_dir, p.tag)
            # v1.0.36: a profile switched to the fallback VPN loads hide.me next to the bridge
            ext = self.vpnfb.launch_dirs(p, ext) if getattr(self, "vpnfb", None) else ext
            chrome.launch_managed(p, exe, url, new_window, ext, extra, minimized=dock)
        except Exception as e:
            log(f"open {p.directory}: {e}")
            return False
        return True

    def _managed_rec(self, tag):
        for m in self.settings["managed_profiles"] or []:
            if m["id"] == tag:
                return m
        return None

    def profile(self, directory):
        for p in self.profiles:
            if p.directory == directory:
                return p
        return None

    def live_tabs(self, p):
        st = self.state.get(p.directory)
        if not st or time.time() - st["t"] >= STALE:
            return []
        return list(st["hark"].values())

    def is_working(self, p):
        tabs = self.live_tabs(p)
        return any(h.get("working") or h.get("running") for h in tabs)

    def fresh_unknown(self, p, check):
        """True when the last Refresh got no fresh answer for this check ("vpn", "activity", "limit") of this
        profile and nothing newer has come in since: the card shows Unknown instead of an older value."""
        fr = self.fr
        if not fr or fr.get("running") or not fr.get("end"):
            return False
        r = (fr.get("res") or {}).get(p.directory)
        if not r or r.get(check) != "unknown":
            return False
        st = self.state.get(p.directory) or {}
        if check == "activity":
            return st.get("full_t", 0) < fr["end"]
        if check == "vpn":
            return st.get("vpn_t", 0) < fr["end"]
        return True

    def status(self, p):
        if (self.windows.get(p.directory) or p.directory in self.embedded) and self.fresh_unknown(p, "activity"):
            return "Unknown"
        # RUNNING wins: if Hark shows a running task in this profile (live pill, Stop button, Working badge,
        # "Waiting for your task to finish", or the user's message is last) the profile is Working.
        if self.is_working(p):
            return "Running"
        if any(a["profile_dir"] == p.directory for a in self.alerts.open_alerts()):
            return "Needs reply"
        if not self.windows.get(p.directory):
            return "Closed"
        return "Idle"

    def pair_bridge(self, p):
        """Tell this profile's bridge which profile it is: open the Manager's local tag page in that profile;
        the bridge stores the tag, reports, and closes the tab itself."""
        url = f"http://127.0.0.1:{config.BRIDGE_PORT}/hbm-tag?p={p.tag}&close=1"
        log(f"pairing bridge in {p.directory}")
        self.state.setdefault(p.directory, {"t": 0, "tabs": [], "hark": {}, "email": ""})["checking"] = time.time()
        self.open_in(p, url)

    def reload_bridge(self, p):
        try:
            config.ensure_profile_extension(p.data_dir, p.tag)
        except Exception as e:
            log(f"bridge files update {p.directory}: {e}")
        st = self.state.setdefault(p.directory, {"t": 0, "tabs": [], "hark": {}, "email": ""})
        st["reload_asked"] = time.time()
        self.bridge.queue_command(self.bridge_key(p), {"type": "reload_ext"})
        self.pair_bridge(p)      # the pairing tab makes the old bridge report now and take the reload

    def check_limit(self, p, cid):
        """Ask this profile's bridge for a read-only look at its Hark tab (limit popup / message box)."""
        st = self.state.setdefault(p.directory, {"t": 0, "tabs": [], "hark": {}, "email": ""})
        st["checking"] = time.time()
        key = self.bridge_key(p)
        with self.bridge.lock:   # a reload still waiting to be picked up would cut the check short
            q = self.bridge.commands.get(key) or []
            self.bridge.commands[key] = [c for c in q if c.get("type") != "reload_ext"]
        self.bridge.queue_command(key, {"type": "check_limit", "id": cid})

    def bridge_seen(self, p, within=75):
        """The bridge checked in recently (Hark tab reports or the 30 s heartbeat)."""
        st = self.state.get(p.directory)
        return bool(st and time.time() - st["t"] < within)

    def bridge_ver(self, p):
        return (self.state.get(p.directory) or {}).get("ver", "")

    def vpn(self, p):
        """The VPN badge: vpn_base() plus v1.0.36 fallback states: ('on', 'US (hide.me)') when hide.me holds the
        proxy, ('fbrun', step) while the fallback runs, ('fbfail', ...) when it failed and the VPN is still bad."""
        fb = getattr(self, "vpnfb", None)
        o = fb.badge(p) if fb else None
        if o:
            return o
        st, info = self.vpn_base(p)
        # v1.0.38: a Refresh recovery that stopped at a step says which one (until the VPN works / 10 min)
        rec = getattr(self, "recovery", None)
        r = rec.run_for(p.directory) if rec is not None else None
        if r is not None and r.done and r.failed and st != "on" and time.time() - r.end_t < 600:
            i = r.steps.index(r.failed)
            return "fbfail", f"Step {i + 1} failed: {r.failed.capitalize() if r.failed != 'hark' else 'Hark'}"
        if st in ("on", "notus") and (self.vpn_raw(p) or {}).get("ext") == "hide.me":
            return st, (info + " (hide.me)") if info else "(hide.me)"
        return st, info

    def _country_log(self, p, old, v):
        """v1.0.39 US lock: every change of the exit country goes into the profile's recovery log too."""
        if p is None or v.get("state") not in ("on", "noinet", "off"):
            return
        cc = str(v.get("country") or "").upper()
        if v.get("state") == "on" and cc and cc != (old[1] or "").upper():
            what = "OK (United States)" if cc == LOCK_CC else f"NOT US -> the VPN fix puts it back on {LOCK_CC}"
            src = {"page": "IP lookup in the hark.com tab", "sw": "IP lookup by the bridge", "pac": "Browsec's PAC"}.get(v.get("via") or "", "last verified look" if v.get("held_last") else "IP lookup")
            msg = f"exit country {cc} ({src}): {what}"
        elif v.get("state") == "on" and not cc and old[1]:
            msg = "exit country unknown (geo lookup failed / blocked): VPN kept as it is (a failed lookup alone is no fault)"
        else:
            return
        try:
            self.rec_log(p, "[country] " + msg + (f"; Browsec location {v.get('pac_country')}" if v.get("pac_country") else ""))
        except Exception:
            pass

    def vpn_country(self, p):
        """v1.0.39: (exit country, Browsec's selected location) as this profile's bridge last saw them ('' = unknown)."""
        v = self.vpn_raw(p)
        cc = str(v.get("country") or "").upper() if v.get("state") == "on" else ""
        return cc, str(v.get("pac_country") or "").upper()

    def vpn_meta(self, p):
        """v1.0.41: details for the VPN badge's tooltip: which VPN holds the proxy ('Browsec' / 'hide.me' / '') and the
        time of the bridge's last VPN report (epoch seconds, 0 = none)."""
        st = self.state.get(p.directory) or {}
        return {"ext": self.vpn_holder(p), "t": st.get("vpn_t", 0) or 0}

    def vpn_raw(self, p):
        return (self.state.get(p.directory) or {}).get("vpn") or {}

    def vpn_holder(self, p):
        """v1.0.36: name of the VPN extension that holds this profile's proxy ('Browsec', 'hide.me', '')."""
        return self.vpn_raw(p).get("ext") or ""

    def changed_soon(self):
        QTimer.singleShot(0, self.changed.emit)

    def vpn_alert(self, d, text):
        log(f"vpn alert {d}: {text}")
        self.vpn_alert_sig.emit(d, text)

    def vpn_base(self, p):
        """('on', 'US') / ('off', '') / ('unknown', why) - read by this profile's own bridge, never guessed."""
        st = self.state.get(p.directory) or {}
        # v1.0.34: an unknown state carries a short, plain reason (shown on the badge + its tooltip)
        if not self.windows.get(p.directory) and p.directory not in self.embedded:
            return "unknown", "Browser closed"
        if self.fresh_unknown(p, "vpn"):
            return "unknown", "Check timed out"
        if not st or time.time() - st.get("vpn_t", 0) > 90:
            return "unknown", "Extension not connected"
        v = st.get("vpn") or {}
        if v.get("state") == "blocked":
            # v1.0.39 kill switch: the bridge blocks this profile's traffic on purpose (a VPN switch running, or every VPN
            # failed): red "VPN failed · traffic blocked"; nothing goes out from the real IP
            return "blocked", str(v.get("why") or "kill switch on")
        if v.get("state") == "on" and v.get("country"):
            # v1.0.39 US lock: the exit IP's country (looked up through this profile's own proxied page traffic, the
            # same path as the hark.com-tab check) must be United States. Anything else is a failing VPN ("Not US"):
            # the recovery / refresh / automatic fix puts it back on US (Browsec US, else hide.me USA).
            cc = str(v["country"]).upper()
            if cc != LOCK_CC:
                return "notus", cc
            return "on", cc
        # v1.0.35: pages load through the VPN, only the IP-country services were blocked -> "VPN on" (country ?)
        if v.get("state") == "on" and v.get("why") == "country check blocked":
            return "on", ""
        # v1.0.35: a real page in this profile loads nothing through the VPN's proxy (Browsec may still say Connected)
        if v.get("state") == "noinet":
            return "noinet", "No internet"
        if v.get("state") == "off":
            return "off", ""
        return "unknown", VPN_WHY.get(v.get("why") or "", "Not verified")

    def tab_urls(self, d):
        """URLs of the open tabs in this profile (from its bridge), Hark tabs first; the Manager's own pages left out."""
        tabs = (self.state.get(d) or {}).get("tabs") or []
        urls = [t.get("url", "") for t in tabs if (t.get("url") or "").startswith("http") and "127.0.0.1" not in t.get("url", "")]
        urls = sorted(dict.fromkeys(urls), key=lambda u: 0 if "hark.com" in u else 1)
        return urls[:20]

    def recover_hosted(self):
        import json
        try:
            with open(HOSTED_FILE, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return
        dirs = [d for d in data.get("dirs", []) if self.profile(d)]
        if not dirs:
            return
        # Windows destroys a browser window together with the app hosting it, so the browser's own
        # "recently closed" list does not have it: open it again with the tabs it had (saved while hosted).
        tabs = data.get("tabs") or {}
        self.refresh_windows()
        log(f"last run ended while hosting {len(dirs)} browser window(s): reopening the ones that were closed with it")
        self.embedded._save()
        for d in dirs:
            p = self.profile(d)
            if self.windows.get(d) or d in self.embedded:
                log(f"restore {d}: its window is still running, nothing reopened")
                continue        # the window survived (the Manager was not hosting it any more): no duplicate
            urls = tabs.get(d) or ["https://hark.com/chat"]
            log(f"restore {d}: {len(urls)} tab(s)")
            self.open_in(p, urls[0], new_window=bool(self.windows.get(d)), extra=urls[1:])
        QTimer.singleShot(2500, self.refresh_windows)

    def vpn_check(self, p):
        self.bridge.queue_command(self.bridge_key(p), {"type": "vpn_check"})

    def vpn_refresh(self, p):
        """v1.0.37 the VPN badge's refresh icon (the only VPN control in the header): the SAME logic as the automatic
        watcher, now (Fallback.start_check): fresh VPN look + ONE quick internet test; no internet / not US -> v1.0.39 the
        FAST switch with the kill switch (hide.me USA at once, Browsec only if it passes; Settings > VPN > Auto fallback
        VPN; no 10-minute wait for a click); on hide.me one switch job tries Browsec first. Browser / bridge not reachable -> one read-only look. Returns the time asked;
        vpn_refresh_done(p, t0) says when it is over."""
        t0 = time.time()
        fb = getattr(self, "vpnfb", None)
        mode = fb.start_check(p) if fb is not None else "look"
        if mode == "look":
            self.vpn_check(p)
            log(f"vpn refresh {p.tag}: fresh look asked (browser/bridge not reachable: nothing to fix)")
        if not hasattr(self, "_vpn_ref"):
            self._vpn_ref = {}
        self._vpn_ref[p.directory] = mode
        return t0

    def vpn_refresh_done(self, p, t0, look_timeout=60.0):
        mode = (getattr(self, "_vpn_ref", None) or {}).get(p.directory, "look")
        if mode == "look":
            return self.vpn_answered(p, t0) or time.time() - t0 > look_timeout
        return self.vpnfb.done_since(p, t0)

    def vpn_fix_step(self, p):
        """A fix step (reconnect / hide.me / back to Browsec) is running in this profile: the badge shows it."""
        fb = getattr(self, "vpnfb", None)
        return bool(fb and fb.busy(p) and fb.badge(p))

    def vpn_reconnect(self, p, visible=False):
        """Browsec reconnect: THIS profile's bridge turns its VPN extension (Browsec) off and on again, then sends a fresh
        VPN look. v1.0.39: no longer used by the FAST path (kept for older callers). v1.0.38 visible: the user's
        Refresh click shows Browsec's Extensions page while it happens. Returns the time asked."""
        t0 = time.time()
        cmd = {"type": "vpn_reconnect"}
        if visible:
            cmd["visible"] = True
        self.bridge.queue_command(self.bridge_key(p), cmd)
        log(f"vpn reconnect {p.tag}: Browsec off/on in this profile only")
        return t0

    def vpn_reconnect_result(self, p, t0):
        """The bridge's answer to vpn_reconnect asked at t0: {'ok', 'name', 'proxy_back', 'err'} or None."""
        st = self.state.get(p.directory) or {}
        rc = st.get("vpn_reconnect")
        return rc if rc and st.get("vpn_reconnect_t", 0) >= t0 else None

    def vpn_answered(self, p, t0):
        return (self.state.get(p.directory) or {}).get("vpn_fresh_t", 0) >= t0

    def bridge_live(self, p):
        st = self.state.get(p.directory)
        return bool(st and time.time() - st["t"] < STALE)

    # ---------- v1.0.38 Refresh recovery: what the steps (recovery.Recovery) use ----------
    def profile_open(self, p):
        return bool(self.windows.get(p.directory) or p.directory in self.embedded)

    def recover(self, p, kind="master", visible=True):
        """The profile's Refresh (master) / the VPN refresh icon ('vpn'): one run per profile, a second click follows it."""
        return self.recovery.start(p, kind, visible)

    def recover_log_path(self, p):
        from .recovery import log_path
        return log_path(p)

    def rec_log(self, p, msg):
        from .recovery import write_log
        write_log(p, msg)

    def bridge_disk_state(self, p):
        return chrome.bridge_devmode_state(p)

    def rec_install_bridge(self, p, visible=True):
        """Install the bridge into this profile (Extensions > Load unpacked, its own _hbm_bridge copy). Worker thread."""
        from . import installer
        self.no_dock.add(p.directory)
        try:
            ext = config.ensure_profile_extension(p.data_dir, p.tag)
            return installer.install_bridge(p, ext, self.exe_for(p), visible=visible)
        finally:
            self.no_dock.discard(p.directory)

    def rec_enable_devmode(self, p, visible=True):
        from . import installer
        self.no_dock.add(p.directory)
        try:
            return installer.enable_developer_mode(p, self.exe_for(p), visible=visible)
        finally:
            self.no_dock.discard(p.directory)

    def rec_enable_bridge(self, p, visible=True):
        """The bridge is in the profile but switched off: its own Extensions page, switch On."""
        from . import installer
        self.no_dock.add(p.directory)
        try:
            return installer.enable_bridge(p, self.exe_for(p), visible=visible)
        finally:
            self.no_dock.discard(p.directory)

    def rec_restart(self, p, timeout=40):
        """Stop this profile's Cent and open it again with the tabs it had (from its bridge's last report). Worker thread."""
        urls = self.tab_urls(p.directory) or ["https://hark.com/chat"]
        done = threading.Event()
        res = {}

        def on_stop(d, ok, msg):
            if d == p.directory:
                res.update(ok=ok, msg=msg)
                done.set()
        self.stop_done.connect(on_stop)
        try:
            self.recovery.call_main(lambda: self.stop_profile(p))
            if not done.wait(timeout):
                return False, "stop timed out"
        finally:
            try:
                self.stop_done.disconnect(on_stop)
            except Exception:
                pass
        if not res.get("ok"):
            return False, res.get("msg") or "stop failed"
        time.sleep(1.5)
        ok = self.recovery.call_main(lambda: self.open_in(p, urls[0], extra=urls[1:]))
        log(f"recovery {p.tag}: restarted with {len(urls)} tab(s)")
        return bool(ok), f"reopened {len(urls)} tab(s)"

    def clear_stuck(self, p):
        """Statuses that can be stuck from an earlier run: the Unknown marks of an old Refresh, a Check Limit that never
        answered, a failed VPN fallback note while the VPN works. Returns what was cleared."""
        out = []
        r = (self.fr or {}).get("res") or {}
        if not (self.fr or {}).get("running") and p.directory in r and "unknown" in r[p.directory].values():
            r.pop(p.directory, None)
            out.append("old 'Unknown'")
        st = self.state.get(p.directory) or {}
        if st.get("checking") and time.time() - st["checking"] > 60:
            st["checking"] = 0
            out.append("stuck Check Limit")
        fb = getattr(self, "vpnfb", None)
        if fb is not None:
            run = fb.fb.get(p.directory) or {}
            if run.get("phase") in ("failed", "failed_back") and self.vpn_base(p)[0] == "on":   # never clears "traffic blocked"
                run.update(phase="idle", msg="")
                out.append("old 'Fallback VPN failed'")
        if out:
            log(f"recovery {p.tag}: cleared {', '.join(out)}")
            self.changed_soon()
        return out

    def usage_answered(self, p, t0):
        r = self.usage.get(p.tag) or {}
        return max(float(r.get("checked") or 0), float(r.get("failed") or 0)) >= t0

    def usage_text(self, p):
        try:
            return self.usage.card_text(p.tag)
        except Exception:
            return "?"

    def refresh_windows(self):
        try:
            mwins = chrome.managed_windows([p.data_dir for p in self.profiles])
        except Exception as e:
            log(f"cent windows: {e}")
            mwins = {}
        new = {p.directory: chrome.windows_for(p, None, mwins) for p in self.profiles}
        # a window hosted inside the Manager is a child window now, so EnumWindows no longer lists it
        for d, h in list(self.embedded.items()):
            if chrome.is_window(h):
                if d in new and not any(w[0] == h for w in new[d]):
                    new[d] = [(h, chrome.window_title(h), "", False)] + new[d]
            else:
                self.embedded.pop(d, None)
        sig = lambda d: {k: [w[0] for w in v] for k, v in d.items()}
        # Last Used: the profile's LAST window went away -> save the close time under its profile ID
        now = time.time()
        for p in self.profiles:
            if self.windows.get(p.directory) and not new.get(p.directory):
                if self.notes.set_closed(p.tag, now, "seen"):
                    log(f"last used {p.tag}: browser closed at {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now))}")
        if sig(new) != sig(self.windows):
            self.windows = new
            self.changed.emit()
        else:
            self.windows = new

    def apply_preview_interval(self):
        self.t_prev.setInterval(int(self.settings["preview_refresh"]) * 1000)
        if self.settings["show_previews"]:
            self.t_prev.start()
        else:
            self.t_prev.stop()

    def refresh_previews(self):
        if self._capturing or not self.settings["show_previews"]:
            return
        self._capturing = True
        jobs = [(d, w[0][0]) for d, w in self.windows.items() if w]

        def run():
            out = {}
            for d, h in jobs:
                img = chrome.capture(h)
                if img:
                    out[d] = img
            self._prev_result = out
            self._capturing = False

        def done():
            if self._capturing:
                QTimer.singleShot(200, done)
                return
            self.previews.update(getattr(self, "_prev_result", {}))
            self.previews_changed.emit()

        threading.Thread(target=run, daemon=True).start()
        QTimer.singleShot(300, done)

    # ---------- bridge reports ----------
    def drain_bridge(self):
        dirty = False
        while not self.bridge.inbox.empty():
            rep = self.bridge.inbox.get()
            dirty |= self.handle_report(rep)
        # profiles whose bridge went silent keep their open alerts (we can't know it was answered)
        if dirty:
            self.changed.emit()

    def handle_report(self, rep):
        email = (rep.get("email") or "").lower()
        tag = rep.get("tag") or ""
        p = self.by_tag.get(tag) or (self.by_email.get(email) if email else None)
        if not p and time.time() - getattr(self, "_reloaded", 0) > 10:
            self._reloaded = time.time()
            self.reload_profiles()
            p = self.by_tag.get(tag) or (self.by_email.get(email) if email else None)
        if not p or not rep.get("_auth"):
            if not getattr(self, "_unmapped_logged", None) or time.time() - self._unmapped_logged > 60:
                self._unmapped_logged = time.time()
                log(f"bridge report not mapped to a profile (email={email or '-'} tag={tag or '-'}, ext {rep.get('ext_id')})")
            return False
        if rep.get("verify_result") is not None:
            self._on_verify(p, rep["verify_result"])
            return False
        if rep.get("dispatch_result") is not None:
            self._on_dispatch_result(p, rep["dispatch_result"])
            return False
        if rep.get("usage_result") is not None:
            return self._on_usage(p, rep["usage_result"])
        if rep.get("voice_result") is not None:
            self._on_voice(p, rep["voice_result"])
            return False
        if rep.get("file_result") is not None:       # v1.0.32 Get Cover: an image the bridge downloaded from hark.com
            self.cover.on_file(p, rep["file_result"])
            return False
        if True:
            m = self._managed_rec(p.tag)
            if m and not m.get("tagged"):
                m["tagged"] = True
                self.settings.save()
                log(f"managed profile {p.tag} bridge connected")
        st = self.state.setdefault(p.directory, {"t": 0, "tabs": [], "hark": {}, "email": email})
        st["tag"] = st.get("tag", "")
        st["ver"] = rep.get("ver") or ""
        # the script this profile is really running (its own stamped build): an older one is reloaded below
        old_script = rep.get("ver") != EXT_VERSION or (rep.get("build") or "") != config.extension_build()
        if "vpn" in rep:
            old = (st.get("vpn") or {}).get("state"), (st.get("vpn") or {}).get("country")
            st["vpn"] = rep["vpn"] or {}
            if old_script:
                # an older bridge script's VPN look is not trusted (it showed VPN off while Browsec was on):
                # Unknown until the reloaded current script answers
                st["vpn"] = {"state": "unknown", "why": "old bridge script",
                             "lvl": st["vpn"].get("lvl", ""), "mode": st["vpn"].get("mode", "")}
            st["vpn_t"] = rep["_t"]
            if old != (st["vpn"].get("state"), st["vpn"].get("country")):
                log(f"vpn {p.directory}: {st['vpn'].get('state')} {st['vpn'].get('country', '')} ({st['vpn'].get('lvl', '')}/{st['vpn'].get('mode', '')})")
                self._country_log(p, old, st["vpn"])
                QTimer.singleShot(0, self.changed.emit)
        if rep.get("vpn_reconnect") is not None:
            st["vpn_reconnect"], st["vpn_reconnect_t"] = rep["vpn_reconnect"], rep["_t"]
            log(f"vpn reconnect {p.directory}: {rep['vpn_reconnect']}")
        if rep.get("vpn_job") is not None and not old_script:     # v1.0.36 fallback step answers
            st["vpn_job"], st["vpn_job_t"] = rep["vpn_job"], rep["_t"]
            QTimer.singleShot(0, lambda p=p, j=rep["vpn_job"]: self.vpnfb.on_job(p, j))
        if rep.get("rec_ack") is not None:            # v1.0.38 Refresh recovery: a visible step / the Hark check
            ack = rep["rec_ack"]
            st["t"] = rep["_t"]
            st.setdefault("rec_acks", {})[ack.get("type") or ""] = (rep["_t"], ack)
            if rep.get("hark_check") is not None:
                st["hark_check"], st["hark_check_t"] = rep["hark_check"], rep["_t"]
            log(f"recovery {p.tag}: bridge {ack.get('type')} -> " + ", ".join(f"{k}={v}" for k, v in ack.items() if k in ("ok", "why", "url", "opened", "reloaded", "signin", "err", "kept"))[:300])
            return False
        if rep.get("vpn_only"):
            st["t"] = rep["_t"]
            if not old_script:     # an older script's answer is no fresh VPN look (Refresh shows Unknown)
                st["vpn_fresh_t"] = rep["_t"]          # answer to vpn_check: a fresh IP / proxy look
            return False
        if rep.get("limit_result") is not None:      # answer to Check Limit: not a tab/state report
            st["t"] = rep["_t"]
            st["checking"] = 0
            self._fr_limit(p, rep["limit_result"])
            self.limit_result.emit(p.directory, rep["limit_result"])
            return False
        # an older bridge copy is running in this profile: ask it to reload itself (at most once a minute)
        checking = time.time() - st.get("checking", 0) < 60     # never reload the bridge in the middle of a Check Limit
        stale = old_script
        if any(d["tag"] == p.tag and d["status"] in ("queued", "sending") for d in self.dispatches.values()):
            stale = False         # never reload a bridge in the middle of a dispatch
        if rep.get("limit_result") is None and stale and not checking and time.time() - st.get("reload_asked", 0) > 60:
            st["reload_asked"] = time.time()
            try:   # put the current files where this profile loads the bridge from, then let it reload itself
                config.ensure_profile_extension(p.data_dir, p.tag)
            except Exception as e:
                log(f"bridge files update {p.directory}: {e}")
            self.bridge.queue_command(self.bridge_key(p), {"type": "reload_ext"})
            log(f"bridge in {p.directory} is {rep.get('ver')}/{rep.get('build') or '-'}, asked to reload to {EXT_VERSION}/{config.extension_build()}")
        if time.time() - st["t"] >= STALE:
            st["live_since"] = time.time()  # bridge (re)connected: give alerts a fresh grace window
            # a usage check only after a REAL gap: an idle / docked bridge can report every ~30 s, which is past STALE
            # and would queue a 'reconnected' check on every report (twice the 60 s monitor rate)
            if self.settings["usage_monitor"] and time.time() - st["t"] >= RECONNECT_GAP:
                QTimer.singleShot(0, lambda p=p: self.usage_check(p, "bridge reconnected"))
        st["t"] = rep["_t"]
        st["full_t"] = rep["_t"]
        self.sync_bot(p, has=rep.get("bot"))  # a tab / Hark state report (not a VPN or Check Limit answer)
        st["tabs"] = rep.get("tabs", [])
        live_tabs = {t["id"] for t in st["tabs"]}
        st["hark"] = {k: v for k, v in st["hark"].items() if k in live_tabs}
        h = rep.get("hark")
        changed = False
        if h and h.get("projects"):
            st["projects"] = h["projects"][:40]
        if h and h.get("tabId") is not None:
            prev = st["hark"].get(h["tabId"])
            h["_t"] = rep["_t"]
            st["hark"][h["tabId"]] = h
            changed = {k: v for k, v in (prev or {}).items() if k != "_t"} != {k: v for k, v in h.items() if k != "_t"}
            kinds = lambda x: tuple(sorted({str(r).split(":")[0] for r in (x.get("workWhy") or [])}))
            sig = (h.get("working"), h.get("pending"), h.get("optional"), h.get("qid"), kinds(h))
            if not prev or sig != (prev.get("working"), prev.get("pending"), prev.get("optional"), prev.get("qid"), kinds(prev)):
                log(f"state {p.name} {conv_key(h.get('url',''))} working={h.get('working')} why={h.get('workWhy')} "
                    f"pending={h.get('pending')} optional={h.get('optional')} q={(h.get('question') or '')[:60]!r}")
            self.process_hark_state(p, h)
            self.getnote.on_hark_state(p, h)
            self.cover.on_hark_state(p, h)
        # Get Note: the chat this profile's ACTIVE Hark tab is on (a background tab never changes it)
        act = [t for t in st["tabs"] if t.get("active") and chat_url(t.get("url"))]
        if act:
            t = act[0]
            if self.notes.set_current(p.tag, t["url"], self.chat_title(p, t["url"], st["hark"].get(t.get("id")) or {})):
                changed = True
        # alerts follow the state of THEIR OWN conversation (matched by profile + conversation)
        tabs = list(st["hark"].values())
        running = set()
        for v in tabs:
            running.update("project:" + r for r in (v.get("running") or []))
        for a in self.alerts.open_alerts():
            if a["profile_dir"] != p.directory:
                continue
            ck = conv_key(a.get("conv_url", ""))
            why = None
            if any(a["qid"] in (v.get("answered") or []) for v in tabs):
                why = "answered in Hark"
            elif ck in running:
                why = "Hark resumed work (Working badge)"
            else:
                for v in tabs:
                    if conv_key(v.get("url", "")) != ck or not v.get("hasList"):
                        continue
                    if v.get("working"):
                        why = "Hark resumed work in this chat"
                    elif v.get("optional") and v.get("qid") == a["qid"]:
                        why = "optional suggestion, not a question"
                    elif v.get("lastId") and v.get("lastId") != a["qid"] and not (v.get("pending") and v.get("qid") == a["qid"]):
                        why = "conversation moved on"
                    if why:
                        break
            if why and self.alerts.resolve(a, why):
                changed = True
        # live check: an alert stays only while a Hark tab of this profile still shows THAT question waiting
        now = time.time()
        for v in tabs:
            if v.get("qid") and (v.get("pending") or v.get("settling")) and not v.get("working"):
                self.seen[v["qid"]] = now
        for a in self.alerts.open_alerts():
            if a["profile_dir"] != p.directory:
                continue
            last = self.seen.setdefault(a["qid"], a.get("received", now))
            if now - max(last, st.get("live_since", now)) > ALERT_GRACE:
                if self.alerts.resolve(a, "no longer waiting in Hark (live check)"):
                    changed = True
        return changed

    def process_hark_state(self, p, h):
        if h.get("working") or not h.get("pending") or not h.get("qid"):
            return
        self.seen[h["qid"]] = time.time()
        if self.alerts.reopen_if_resolved(h["qid"]):
            self.changed.emit()  # a question still waiting was marked resolved too early: reopen it, no repeat alert
            return
        a = self.alerts.add(h["qid"], p.directory, p.name, p.email, h.get("question", ""), h.get("url", ""), h.get("convTitle", "Chat"))
        if not a:
            return
        self.changed.emit()
        self.new_alert.emit(a)
        if self.settings["telegram_enabled"]:
            self.send_telegram_for(a)

    # ---------- telegram ----------
    def send_telegram_for(self, a):
        token, chat = get_bot_token(), str(self.settings["telegram_chat_id"] or "").strip()
        if not token or not chat:
            a["telegram"] = "missing token/chat id"
            self.alerts.save()
            self.need_telegram_setup.emit("Telegram alert bhejne ke liye Bot Token aur Chat ID chahiye.")
            return
        text = notify.format_alert(a["profile_name"], a["question"], a["conv_title"], a["conv_url"])

        def run():
            ok, info = notify.send_alert(token, chat, text)
            a["telegram"] = ("sent " + info) if ok else ("failed: " + info)
            self.alerts.save()
            if not ok:
                QTimer.singleShot(0, lambda: self.telegram_status.emit(False, info))
        threading.Thread(target=run, daemon=True).start()

    def check_telegram(self):
        try:
            config.load_proxy(self.settings)
        except Exception as e:
            log(f"proxy parse failed: {notify.scrub(e)}")
        token, chat = get_bot_token(), str(self.settings["telegram_chat_id"] or "").strip()
        if self.settings["telegram_enabled"] and (not token or not chat):
            self.tg_ok, self.tg_msg = False, "Telegram not set up"
            self.telegram_status.emit(False, self.tg_msg)
            self.need_telegram_setup.emit("Telegram alerts on hain, lekin Bot Token ya Chat ID save nahi hai.")
            return
        if not token:
            self.tg_ok, self.tg_msg = False, "Telegram not set up"
            self.telegram_status.emit(False, self.tg_msg)
            return

        def run():
            ok, msg = notify.check_bot(token)
            self.tg_ok, self.tg_msg = ok, ("Telegram connected" if ok else "Telegram error: " + msg)
            self._emit_tg = True
        self._emit_tg = False
        threading.Thread(target=run, daemon=True).start()

        def poll():
            if self._emit_tg:
                self.telegram_status.emit(self.tg_ok, self.tg_msg)
                if self.tg_ok and self.settings["telegram_enabled"]:
                    # questions still waiting that never reached Telegram (token was missing): send each once
                    for a in self.alerts.open_alerts():
                        if not a.get("telegram") or str(a["telegram"]).startswith("missing"):
                            a["telegram"] = "sending"
                            self.send_telegram_for(a)
            else:
                QTimer.singleShot(300, poll)
        QTimer.singleShot(300, poll)

    def send_test(self, token, chat, callback):
        def run():
            ok, info = notify.test(token, chat)
            self._test_res = (ok, info)

        self._test_res = None
        threading.Thread(target=run, daemon=True).start()

        def poll():
            if self._test_res is None:
                QTimer.singleShot(250, poll)
            else:
                callback(*self._test_res)
        QTimer.singleShot(250, poll)

    # ---------- actions ----------
    def focus_profile(self, p):
        if p.directory in self.embedded:
            self.view_request.emit(p.directory, "")
            return True
        if chrome.focus_profile(p):
            return True
        self.open_in(p)
        return False

    def launch(self, p):
        try:
            self.notes.set_started(p.tag, time.time(), "pc")     # v1.0.46 Filter 'Last used' (phone_backend marks 'phone')
        except Exception as e:
            log(f"set_started {getattr(p, 'tag', '')}: {e}")
        self.open_in(p, new_window=bool(self.windows.get(p.directory)))
        QTimer.singleShot(1500, self.refresh_windows)

    def view_profile(self, p, url=None):
        """Show the profile's own browser window inside the Manager (launching it first when it is closed)."""
        if not self.windows.get(p.directory) and p.directory not in self.embedded:
            self.open_in(p, url or "https://hark.com/chat")
            QTimer.singleShot(1500, self.refresh_windows)
        self.view_request.emit(p.directory, "Hark")

    def open_task(self, a):
        p = self.profile(a["profile_dir"])
        if not p:
            return
        url = a["conv_url"] or "https://hark.com/chat"
        open_ = bool(self.windows.get(p.directory)) or p.directory in self.embedded
        if open_ and self.bridge_live(p):
            # the extension finds the tab of that exact chat (or opens it) and activates it
            self.bridge.queue_command(self.bridge_key(p), {"type": "open_task", "url": url})
        else:
            self.open_in(p, url)
            QTimer.singleShot(1500, self.refresh_windows)
        self.view_request.emit(p.directory, "Hark")
        log(f"open_task {a['qid']} -> {p.directory} {url}")

    def set_managed_field(self, tag, key, value):
        recs = list(self.settings["managed_profiles"] or [])
        for m in recs:
            if m["id"] == tag:
                m[key] = value
        self.settings["managed_profiles"] = recs
        self.settings.save()

    def add_profile(self, name, launch=True):
        """A new Cent Browser profile with its own user-data-dir in <tool>\\BrowserProfiles."""
        exe = self.cent_exe()
        if not exe:
            raise RuntimeError("Settings mein Cent Browser ki chrome.exe set karein (sirf Cent Browser supported hai)")
        import re
        import uuid
        recs = list(self.settings["managed_profiles"] or [])
        n = len(recs) + 1
        name = name or f"Cent {n}"
        # v1.0.40 short names: the new profile gets the smallest free number (C<N>); the requested name is kept as
        # its record name + old_name (Undo / tooltip). The folder is still named after the requested name, as before.
        try:
            short_names.migrate(self.settings, log)
        except Exception as e:
            log(f"short names migrate: {e}")
        recs = list(self.settings["managed_profiles"] or [])
        sn = short_names.new_record_fields(self.settings, recs, name)
        pid = uuid.uuid4().hex[:6]
        slug = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-")[:32] or "Profile"
        root = config.browser_profiles_dir()
        data_dir = os.path.join(root, f"{slug}_{pid}")
        os.makedirs(data_dir, exist_ok=False)
        rec = {"id": pid, "name": name, "exe": exe, "data_dir": data_dir, "created": time.time()}
        rec.update(sn)
        recs.append(rec)
        self.settings["managed_profiles"] = recs
        self.settings.save()
        shown = short_names.display_name(self.settings, rec)
        log(f"managed profile created {pid} '{shown}' (requested '{name}') -> {data_dir}")
        self.reload_profiles()
        if launch:
            self.open_in(self.profile("hbm:" + pid))
            QTimer.singleShot(2500, self.refresh_windows)
        return {"kind": "managed", "tag": pid, "dir": data_dir, "browser": "Cent Browser", "name": shown}

    def rename_blocked(self, p, name=None):
        """v1.0.40: '' when Rename may run, else the reason (short names locked / name used by another profile)."""
        if short_names.enabled(self.settings) and short_names.locked(self.settings):
            return ("Names are locked to short names (" + short_names.prefix(self.settings) + "1, "
                    + short_names.prefix(self.settings) + "2, ...). Turn off 'Lock short names' in Settings > Profiles to rename.")
        if name and short_names.name_taken(self.settings, list(self.settings["managed_profiles"] or []),
                                           dict(self.settings["aliases"] or {}), name, skip_dir=p.directory):
            return f"'{name}' is already the name of another profile."
        return ""

    # ---------- v1.0.40 short names (Settings > Profiles) ----------
    def next_short_name(self):
        """v1.0.40: the name the next new profile gets ('' when short names are off)."""
        if not short_names.enabled(self.settings):
            return ""
        return short_names.short(short_names.prefix(self.settings),
                                 short_names.next_free(list(self.settings["managed_profiles"] or [])))

    def short_names_info(self):
        s = self.settings
        return {"enabled": short_names.enabled(s), "prefix": short_names.prefix(s), "lock": short_names.locked(s),
                "count": sum(1 for p in self.profiles if p.num)}

    def _short_names_changed(self):
        self.settings.save()
        self.reload_profiles()             # same Profile objects -> every open card / tile / window shows it now

    def set_short_prefix(self, text):
        ok, msg = short_names.set_prefix(self.settings, text, log)
        if ok:
            self._short_names_changed()
        return ok, msg

    def set_short_lock(self, on):
        short_names.set_lock(self.settings, on, log)
        self._short_names_changed()

    def restore_old_names(self):
        n = short_names.restore(self.settings, log)
        self._short_names_changed()
        return n

    def use_short_names(self):
        short_names.reapply(self.settings, log)
        self._short_names_changed()

    def rename(self, p, name):
        why = self.rename_blocked(p, name)
        if why:
            log(f"rename {p.directory} refused: {why}")
            return False
        al = dict(self.settings["aliases"] or {})
        if name:
            al[p.directory] = name
        else:
            al.pop(p.directory, None)
        self.settings["aliases"] = al
        self.settings.save()
        self.reload_profiles()
        q = self.profile(p.directory)
        if q and not self.windows.get(q.directory) and q.directory not in self.embedded:
            try:      # Cent closed: write it now; otherwise it is written at the next launch
                chrome.set_profile_name(q.data_dir, q.name)
            except Exception as e:
                log(f"profile name {q.directory}: {e}")
        return True

    # ---------- v1.0.16: Stop one profile / Delete profiles ----------
    def profile_state(self, p, snap=None):
        """v1.0.20: 'open' = a window of it is seen / docked (or one of its own processes shows a visible window);
        'background' = no window, only leftover Cent processes of ITS OWN user-data-dir (Cent kept running in the
        background / helpers still exiting); '' = closed. Reads a fresh process snapshot unless one is given."""
        k = p.directory
        seen = bool(self.windows.get(k) or k in self.embedded)
        if seen:
            return multiselect.OPEN
        pids, _r = multiselect.pid_tree(multiselect.snapshot() if snap is None else snap, p.data_dir, self.cent_exe())
        st = multiselect.run_state(False, pids, multiselect.visible_window_pids(pids) if pids else ())
        if st == multiselect.BACKGROUND:
            me = multiselect._norm(p.data_dir)
            if any(q.directory != k and q.data_dir and multiselect._norm(q.data_dir) == me for q in self.profiles):
                return multiselect.OPEN     # its user-data-dir is shared with another profile: never end it
        return st

    def profile_running(self, p):
        """The profile's browser runs: a window of it is seen / docked, or a Cent process has its user-data-dir."""
        return bool(self.profile_state(p))

    def stop_profile(self, p, grace=6.0):
        """Stop: close ONLY this profile's Cent (its own --user-data-dir process tree, never another Cent instance).
        Its windows get WM_CLOSE first (a clean exit); whatever still runs after `grace` seconds is ended. The
        Manager then sees the last window go (Last Used saved as on a normal close) and the row moves to Closed."""
        k = p.directory
        exe = self.cent_exe()
        hosted = self.embedded.get(k)

        def run():
            ok, msg = False, ""
            try:
                pids, roots = multiselect.pid_tree(multiselect.snapshot(), p.data_dir, exe)
                log(f"stop {p.tag}: {len(pids)} process(es) of {p.data_dir} (browser pid {sorted(roots)})")
                if not pids:
                    ok, msg = True, "already closed"
                else:
                    try:
                        import win32gui
                        import win32process
                        import win32con
                        hw = []

                        def cb(h, _):
                            try:
                                if win32gui.GetClassName(h) == "Chrome_WidgetWin_1" and \
                                        win32process.GetWindowThreadProcessId(h)[1] in roots:
                                    hw.append(h)
                            except Exception:
                                pass
                            return True
                        win32gui.EnumWindows(cb, None)
                        if hosted and chrome.is_window(hosted):
                            hw.append(hosted)
                        for h in hw:
                            win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
                    except Exception as e:
                        log(f"stop {p.tag}: WM_CLOSE {e}")
                    import psutil
                    end = time.time() + grace
                    while time.time() < end and any(psutil.pid_exists(x) for x in roots):
                        time.sleep(0.3)
                    left = [x for x in pids if psutil.pid_exists(x)]
                    forced = False
                    if left:
                        # re-read the tree: only processes that STILL carry this user-data-dir (no reused PIDs)
                        now, _ = multiselect.pid_tree(multiselect.snapshot(), p.data_dir, exe)
                        for x in sorted(now):
                            try:
                                psutil.Process(x).kill()
                                forced = True
                            except Exception:
                                pass
                        end = time.time() + 10
                        while time.time() < end and multiselect.pid_tree(multiselect.snapshot(), p.data_dir, exe)[0]:
                            time.sleep(0.3)
                    still = multiselect.pid_tree(multiselect.snapshot(), p.data_dir, exe)[0]
                    if forced and not still:
                        multiselect.mark_clean_exit(p.data_dir)
                    ok = not still
                    msg = ("closed" + (" (ended)" if forced else "")) if ok else f"{len(still)} process(es) still running"
                log(f"stop {p.tag}: {msg}")
            except Exception as e:
                msg = f"stop failed: {e}"
                log(f"stop {p.tag}: {e}")
            self.stop_done.emit(k, ok, msg)
        threading.Thread(target=run, daemon=True).start()

    def delete_roots(self):
        """The tool's own BrowserProfiles folder(s): Delete never touches a folder outside them."""
        return [config.browser_profiles_dir(), os.path.join(config.LOCALDATA, "BrowserProfiles")]

    def plan_delete(self, dirs):
        ps = [self.profile(k) for k in dirs]
        items = [{"key": p.directory, "tag": p.tag, "name": p.name, "data_dir": p.data_dir} for p in ps if p]
        pid, wids = self.team_profile_ids()
        protected = {x for x in [pid] + list(wids) if x}
        snap = multiselect.snapshot()       # one fresh snapshot right before deciding (a profile closed seconds ago)
        return multiselect.plan_delete(items, self.delete_roots(), lambda it: self.profile_state(self.profile(it["key"]), snap),
                                       protected)

    def delete_profiles(self, dirs, background=True):
        """Delete exactly these profiles (after the user confirmed): each one is re-checked (inside BrowserProfiles,
        no link / junction, not running), its OWN data folder is removed from disk (worker thread), then its entries:
        settings (managed profile, alias, hidden), usage / notes + Last Used / setup / 'Hi' state keyed by its ID,
        its alerts. delete_done reports what was deleted and what was refused (with the reason)."""
        ok, refused = self.plan_delete(dirs)
        roots = self.delete_roots()

        exe = self.cent_exe()

        def run():
            done = []
            for it in ok:
                # v1.0.20: re-check right before deleting; a background-only profile's OWN leftover Cent processes
                # are ended first (never another user-data-dir, never personal Chrome); a window = refused.
                p = self.profile(it["key"])
                try:
                    st = self.profile_state(p) if p else ""
                except Exception as e:
                    st = f"check failed ({e})"
                if st == multiselect.OPEN:
                    refused.append(dict(it, why=multiselect.RUNNING_WHY))
                    log(f"delete {it['tag']}: refused, a window is open now")
                    continue
                if st and st != multiselect.BACKGROUND:
                    refused.append(dict(it, why=f"running {st}"))
                    continue
                if st == multiselect.BACKGROUND:
                    left, killed = multiselect.end_tree(it["data_dir"], exe)
                    log(f"delete {it['tag']}: background Cent ended {sorted(killed)}" + (f", still running {left}" if left else ""))
                    if left:
                        refused.append(dict(it, why=f"background Cent process band nahi hua (pid {', '.join(map(str, left))})"))
                        continue
                why = multiselect.delete_folder(it["data_dir"], roots)
                if why:
                    refused.append(dict(it, why=why))
                    log(f"delete {it['tag']}: folder NOT deleted ({why})")
                    continue
                done.append(it)
                log(f"delete {it['tag']} '{it['name']}': folder removed {it['data_dir']}")
            self._del_finish.emit(done, refused)
        if background:
            threading.Thread(target=run, daemon=True).start()
        else:
            run()

    def _finish_delete(self, done, refused):
        if done:
            tags = [it["tag"] for it in done]
            keys = [it["key"] for it in done]
            multiselect.purge_settings(self.settings.data, tags, keys)
            self.settings.save()
            for store in (self.usage, self.notes, self.hello, self.low_usage):
                if any(t in store.data for t in tags):
                    for t in tags:
                        store.data.pop(t, None)
                    store.save()
            with self.setup_state.lock:
                if any(t in self.setup_state.data for t in tags):
                    for t in tags:
                        self.setup_state.data.pop(t, None)
                    self.setup_state.save()
            n = len(self.alerts.alerts)
            self.alerts.alerts = [a for a in self.alerts.alerts if a.get("profile_dir") not in keys]
            if len(self.alerts.alerts) != n:
                self.alerts.save()
            for k in keys:
                self.windows.pop(k, None)
                self.state.pop(k, None)
                self.previews.pop(k, None)
            for t in tags:
                self.usage_asked.pop(t, None)
            self.reload_profiles()
        for it in refused:
            log(f"delete {it.get('tag')}: refused ({it['why']})")
        self.delete_done.emit(done, refused)

    def recheck_all(self, done=None, wait_ms=6000):
        """Refresh button: re-read the live Hark state of every Cent profile and sync cards + Needs reply.
        Each open profile's bridge re-sends every Hark tab's state now; after the wait, tabs that did not answer
        are dropped and open alerts whose question no tab still shows waiting are resolved."""
        t0 = time.time()
        self.refresh_windows()
        asked = []
        for p in self.profiles:
            if self.windows.get(p.directory) or p.directory in self.embedded or self.bridge_live(p):
                self.bridge.queue_command(self.bridge_key(p), {"type": "rescan"})
                asked.append(p)
        log(f"refresh: rescan asked in {len(asked)} profile(s)")

        def finish():
            self.refresh_windows()
            now = time.time()
            for p in self.profiles:
                st = self.state.get(p.directory)
                open_ = bool(self.windows.get(p.directory)) or p.directory in self.embedded
                if not st:
                    continue
                if not open_:
                    st["hark"] = {}           # browser closed: nothing can be running there
                elif st.get("t", 0) >= t0:
                    # the bridge answered: keep only the tabs that re-reported their state just now
                    st["hark"] = {k: v for k, v in st["hark"].items() if v.get("_t", 0) >= t0}
                else:
                    continue                  # no answer: keep what we know, the normal live check handles it
                waiting = {v.get("qid") for v in st["hark"].values()
                           if v.get("qid") and (v.get("pending") or v.get("settling")) and not v.get("working")}
                for a in self.alerts.open_alerts():
                    if a["profile_dir"] == p.directory and a["qid"] not in waiting:
                        self.alerts.resolve(a, "refresh: no longer waiting in Hark")
                for q in waiting:
                    self.seen[q] = now
            counts = {}
            for p in self.profiles:
                s = self.status(p)
                counts[s] = counts.get(s, 0) + 1
            summary = ", ".join(f"{k} {counts[k]}" for k in ("Running", "Needs reply", "Idle", "Closed") if counts.get(k)) or "no profiles"
            log(f"refresh done: {summary}")
            self.changed.emit()
            if done:
                done(summary)
        QTimer.singleShot(wait_ms, finish)

    # ---------- voice notes (v1.0.22) ----------
    def _on_voice(self, p, r):
        """A Live Multi-View voice note send, reported by that profile's own bridge (recorded and sent inside its Hark
        page; no audio reaches the Manager). Logged and kept per profile for the tile / tests."""
        r = dict(r or {})
        r["t"] = time.time()
        if r.get("phone_vid") and getattr(self, "phone", None) is not None:
            self.phone.on_voice_result(p.tag, r)        # v1.0.26 Phone Link: a note recorded on the user's phone
        if not hasattr(self, "voice_log"):
            self.voice_log = []
        self.voice_log.append((p.tag, r))
        self.voice_log = self.voice_log[-200:]
        url = str(r.get("url") or "").replace("https://hark.com", "")
        if r.get("ok") and r.get("attached"):
            log(f"voice note {p.tag}: ATTACHED {r.get('name') or '?'} to the message box next to {int(r.get('others') or 0)} attachment(s)"
                f"{' + typed text' if r.get('text') else ''} in {url or '?'} ({float(r.get('dur') or 0):.1f} s, {int(r.get('bytes') or 0) / 1048576:.2f} MB), "
                f"not sent: waiting for Hark's Send{' (already in the box)' if r.get('already') else ''}{' WARN ' + str(r.get('warn'))[:120] if r.get('warn') else ''}")
        elif r.get("ok") and r.get("posted"):
            log(f"voice note {p.tag}: {r.get('name') or '?'} posted with the user's message in {url or '?'} msg {r.get('msgId') or '-'}")
        elif r.get("ok"):
            log(f"voice note {p.tag}: sent {r.get('name') or '?'} ({float(r.get('dur') or 0):.1f} s, {r.get('segs')} part(s), "
                f"{int(r.get('bytes') or 0) / 1048576:.2f} MB, WAV would be {int(r.get('wav_bytes') or 0) / 1048576:.2f} MB) "
                f"to {url or '?'} msg {r.get('msgId') or '-'}{' (already in chat)' if r.get('already') else ''}")
        else:
            log(f"voice note {p.tag}: NOT sent to {url or '?'}: {str(r.get('err') or '')[:160]}")

    # ---------- running bot (v1.0.18) ----------
    def bot_wanted(self, p):
        """The mint running-bot is enabled in this profile's Hark pages only while it is a Live Multi-View tile (the
        page itself shows it only while its agent runs)."""
        return p.directory in self.bot_dirs

    def sync_bot(self, p, force=False, has=None):
        """Tell the profile's bridge (command 'bot') when the wanted state differs from what it was last told. Runs on
        every report, so a bridge that restarted / reloaded and a Manager restart converge (a fresh session first sends
        OFF to every profile that is not a tile). v1.0.30: has = the flag the bridge reports it really has (bridge
        1.0.31+); when it still differs 10 s after a send, the command is sent again (a lost command no longer leaves
        a tile without its lime mic for the rest of the session)."""
        st = self.state.setdefault(p.directory, {"t": 0, "tabs": [], "hark": {}})
        want = self.bot_wanted(p)
        if (not force and st.get("bot_sent") == want and isinstance(has, bool) and has != want
                and time.time() - st.get("bot_sent_t", 0) > 10):
            log(f"running bot {p.tag}: bridge reports {'ON' if has else 'OFF'}, wanted {'ON' if want else 'OFF'}: sending again")
            force = True
        if force or st.get("bot_sent") != want:
            key = self.bridge_key(p)
            self.bridge.drop_command(key, lambda c: c.get("type") == "bot")
            self.bridge.queue_command(key, {"type": "bot", "on": want})
            st["bot_sent"] = want
            st["bot_sent_t"] = time.time()
            log(f"running bot {p.tag}: {'ON' if want else 'OFF'} (multi-view tile: {want})")
            return True
        return False

    def set_bot_dirs(self, dirs):
        """The Live Multi-View's current tiles (empty when it closes)."""
        dirs = set(dirs)
        if dirs == self.bot_dirs:
            return
        changed = dirs ^ self.bot_dirs
        self.bot_dirs = dirs
        for d in changed:
            p = self.profile(d)
            if p is not None:
                self.sync_bot(p)

    # ---------- Live Usage Monitor ----------
    def usage_open_profiles(self):
        return [p for p in self.profiles if (self.windows.get(p.directory) or p.directory in self.embedded)
                and not self.is_planner(p)]

    def usage_check(self, p, why=""):
        """Ask this profile's bridge, read-only, for Hark's usage numbers (no tab opened / focused / changed)."""
        key = self.bridge_key(p)
        self.bridge.drop_command(key, lambda c: c.get("type") == "usage_check")   # one pending check per profile
        cid = f"us{int(time.time() * 1000)}"
        self.bridge.queue_command(key, {"type": "usage_check", "id": cid})
        self.usage_asked[p.tag] = time.time()
        log(f"usage check {p.tag} queued ({why})")

    def usage_check_all(self, why=""):
        for p in self.usage_open_profiles():
            self.usage_check(p, why)

    def set_usage_monitor(self, on):
        """Settings toggle: saved (restored after a restart); ON checks right away, then every 60 s."""
        on = bool(on)
        if bool(self.settings["usage_monitor"]) != on:
            self.settings["usage_monitor"] = on
            self.settings.save()
        if on:
            self.t_usage.start()
            self.usage_check_all("monitor ON")
        else:
            self.t_usage.stop()
        log(f"usage monitor {'ON' if on else 'OFF'}")
        self.changed.emit()

    def _on_usage(self, p, res):
        st = self.state.setdefault(p.directory, {"t": 0, "tabs": [], "hark": {}})
        st["t"] = time.time()
        r = reading_from(res.get("usage"))
        if r:
            self.usage.put(p.tag, r)
            log(f"usage {p.tag}: daily used {r['daily_used']}% monthly used {r['monthly_used']}% "
                f"(left {100 - r['daily_used']}% / {100 - r['monthly_used']}%) via {res.get('via')}")
        else:
            why = "signed out" if res.get("signed_out") else f"no reading (HTTP {res.get('status')})"
            self.usage.fail(p.tag, why)
            log(f"usage {p.tag}: {why} {res.get('err') or ''}".rstrip())
        self.low_usage_check(p, r, res)
        return True

    # ---------- Low Usage Voice Alert (v1.0.17 horn, v1.0.21 voice) ----------
    def usage_fresh(self, p, res, now=None):
        """A reading is FRESH when the bridge took it just now (its 'at' within FRESH_S) in answer to a check this
        Manager queued for this profile in this run (never a leftover / replayed report)."""
        now = now or time.time()
        try:
            at = float(res.get("at") or 0) / 1000.0
        except (TypeError, ValueError):
            return False
        asked = self.usage_asked.get(p.tag)
        if not at or abs(now - at) > low_usage.FRESH_S:
            return False
        return bool(asked) and now - asked <= low_usage.FRESH_S + 120

    def low_usage_check(self, p, r, res):
        """After every usage reading: the voice line + Low Usage Alert popup once when a RUNNING profile's fresh reading shows
        Daily OR Monthly left at 15 % or below (per metric, once); then the separate Auto Handoff decision."""
        try:
            fresh = bool(r) and not res.get("err") and self.usage_fresh(p, res)
            running = self.status(p) == "Running"
            on = bool(self.settings["low_usage_sound"])
            alert, why = self.low_usage.evaluate(p.tag, r, running, on, fresh)
            if r and (alert or max(r.get("daily_used", 0), r.get("monthly_used", 0)) >= 100 - low_usage.THRESHOLD):
                log(f"low usage {p.tag}: {why} (running={running}, voice={'ON' if on else 'OFF'}, fresh={fresh})")
            if alert:
                left = low_usage.daily_left(r)
                mleft = low_usage.monthly_left(r)
                fired = self.low_usage.fired or ("daily",)
                what = " + ".join(f"{m} {left if m == 'daily' else mleft}%" for m in fired)
                low_usage.play_voice(f"{p.tag} {what} left")   # once per episode; never when OFF (evaluate)
                info = {"tag": p.tag, "name": p.name, "left": left,
                        "text": low_usage.alert_text(p.name, left, mleft, fired)}
                if fired != ("daily",):
                    info.update(monthly=mleft, metrics=list(fired))
                self.low_usage_alert.emit(p.directory, info)
        except Exception as e:
            log(f"low usage {getattr(p, 'tag', '?')}: check error {e}")
        fn = getattr(self, "auto_handoff_check", None)
        if fn is not None:
            fn(p, r, res)

    def auto_handoff_check(self, p, r, res):
        """Auto Handoff (own toggle): a new low episode (Daily OR Monthly left < 15 %) of a RUNNING profile's fresh
        reading sends the handoff prompt once (auto_handoff.AutoHandoff)."""
        h = getattr(self, "handoff", None)
        if h is None:
            return
        try:
            fresh = bool(r) and not res.get("err") and self.usage_fresh(p, res)
            running = self.status(p) == "Running"
            on = bool(self.settings["auto_handoff"])
            start, why = self.low_usage.handoff_evaluate(p.tag, r, running, on, fresh)
            if r and (start or min(100 - r.get("daily_used", 0), 100 - r.get("monthly_used", 0)) < low_usage.HANDOFF_BELOW):
                log(f"auto handoff {p.tag}: {why} (running={running}, auto handoff={'ON' if on else 'OFF'}, fresh={fresh})")
            if start:
                h.start(p)
        except Exception as e:
            log(f"auto handoff {getattr(p, 'tag', '?')}: check error {e}")

    def set_auto_handoff(self, on):
        """Settings toggle: saved at once (restored after a restart); independent of Low Usage Voice Alert."""
        on = bool(on)
        if bool(self.settings["auto_handoff"]) != on:
            self.settings["auto_handoff"] = on
            self.settings.save()
        log(f"auto handoff {'ON' if on else 'OFF'}")
        self.changed.emit()

    def set_low_usage_sound(self, on):
        """Settings > Low Usage Voice Alert (v1.0.21; was Low Usage Sound): saved at once under the same settings key
        `low_usage_sound` (restored after a restart, default OFF)."""
        on = bool(on)
        if bool(self.settings["low_usage_sound"]) != on:
            self.settings["low_usage_sound"] = on
            self.settings.save()
        log(f"low usage voice alert {'ON' if on else 'OFF'}")

    # ---------- Profiles page Refresh: fresh VPN + activity + Check Limit for every open profile ----------
    REFRESH_TIMEOUT = 45      # s: a bridge picks commands up on its next report (Hark tab change or 30 s heartbeat)

    def fresh_refresh(self, timeout=None, only=None):
        """Ask every open Cent profile's bridge, read-only, for a FRESH VPN look (vpn_check), its live Hark state
        (rescan: every Hark tab re-reports) and the Check Limit probe. Answers that arrive after the command was
        handed out count; any check without one by the deadline is "unknown" (shown as Unknown, never an older
        value). Nothing is typed or clicked in Hark. Progress / result: refresh_progress / refresh_done."""
        if self.fr.get("running"):
            return False
        t0 = time.time()
        self.refresh_windows()
        ps = [p for p in self.profiles if self.windows.get(p.directory) or p.directory in self.embedded]
        if only is not None:          # v1.0.38: one profile's Refresh (master recovery step 5)
            ps = [p for p in ps if p.directory in set(only)]
        self.fr = {"only": list(only) if only is not None else None, "t0": t0, "end": None, "running": True, "deadline": t0 + (timeout or self.REFRESH_TIMEOUT),
                   "res": {p.directory: {"vpn": None, "activity": None, "limit": None} for p in ps},
                   "cid": {}, "ans": {}}
        for i, p in enumerate(ps):
            key = self.bridge_key(p)
            cid = f"fr{int(t0)}-{i}"
            self.fr["cid"][cid] = p.directory
            self.bridge.queue_command(key, {"type": "rescan"})
            self.bridge.queue_command(key, {"type": "vpn_check"})
            self.usage_check(p, "refresh")      # manual Refresh checks usage too, monitor ON or OFF
            if self.is_planner(p):
                # the Shared Repo Team's Planner works in ChatGPT: no Hark limit to read, and the probe would
                # open a hark.com tab in it (and wait the whole timeout). Its result is "planner", not Unknown.
                self.fr["res"][p.directory]["limit"] = {"id": cid, "planner": True, "tabs": []}
                continue
            self.check_limit(p, cid)
        # closed profiles: nothing can be running there
        for p in self.profiles:
            if only is not None:
                break
            if p.directory not in self.fr["res"] and self.state.get(p.directory):
                self.state[p.directory]["hark"] = {}
        log(f"refresh: fresh VPN + activity + limit asked in {len(ps)} open profile(s)")
        self._fr_t = getattr(self, "_fr_t", None) or QTimer(self, interval=400, timeout=self._fr_tick)
        self._fr_t.start()
        self.refresh_progress.emit(0, len(ps))
        return True

    def _fr_limit(self, p, res):
        fr = self.fr
        d = fr.get("cid", {}).get(res.get("id")) if fr.get("running") else None
        if d == p.directory:
            fr["res"][d]["limit"] = res

    def _fr_tick(self):
        fr = self.fr
        if not fr.get("running"):
            self._fr_t.stop()
            return
        now = time.time()
        for d, r in fr["res"].items():
            p = self.profile(d)
            st = self.state.get(d) or {}
            if not p:
                continue
            key = self.bridge_key(p)
            if r["vpn"] is None and st.get("vpn_fresh_t", 0) >= fr["t0"]:
                r["vpn"] = self.vpn(p)
            if r["activity"] is None:
                tp = (self.bridge.taken.get(key) or {}).get("rescan", 0)
                if tp >= fr["t0"] and st.get("full_t", 0) > tp:
                    # the bridge answered the rescan; give its Hark tabs' own reports a moment to land
                    fr["ans"].setdefault(d, now)
                    if now - fr["ans"][d] >= 2.0:
                        self._fr_activity(p, tp)
                        r["activity"] = self.status(p)
        n = sum(1 for r in fr["res"].values() if all(v is not None for v in r.values()))
        self.refresh_progress.emit(n, len(fr["res"]))
        if n == len(fr["res"]) or now > fr["deadline"]:
            self._fr_finish()

    def _fr_activity(self, p, tp):
        """Keep only the Hark tabs that re-reported after the rescan; alerts follow what they show."""
        st = self.state.get(p.directory) or {}
        st["hark"] = {k: v for k, v in (st.get("hark") or {}).items() if v.get("_t", 0) >= tp}
        waiting = {v.get("qid") for v in st["hark"].values()
                   if v.get("qid") and (v.get("pending") or v.get("settling")) and not v.get("working")}
        for a in self.alerts.open_alerts():
            if a["profile_dir"] == p.directory and a["qid"] not in waiting:
                self.alerts.resolve(a, "refresh: no longer waiting in Hark")
        for q in waiting:
            self.seen[q] = time.time()

    def _fr_finish(self):
        fr = self.fr
        self._fr_t.stop()
        for d, r in fr["res"].items():
            for k in r:
                if r[k] is None:
                    r[k] = "unknown"
        fr["running"] = False
        fr["end"] = time.time()
        out = {}
        for d, r in fr["res"].items():
            p = self.profile(d)
            lim = r["limit"]
            out[d] = {"name": p.name if p else d, "vpn": r["vpn"] if r["vpn"] == "unknown" else "/".join(x for x in r["vpn"] if x),
                      "activity": r["activity"], "limit": lim}
            log(f"refresh result {out[d]['name']}: vpn={out[d]['vpn']} activity={r['activity']} "
                f"limit={'unknown' if lim == 'unknown' else ('planner (skipped)' if isinstance(lim, dict) and lim.get('planner') else 'answered')}")
        log(f"refresh done in {fr['end'] - fr['t0']:.1f}s: {sum(1 for r in fr['res'].values() if 'unknown' in (r['vpn'], r['activity'], r['limit']))} profile(s) with Unknown")
        self.changed.emit()
        self.refresh_done.emit(out)

    def needs_reply_count(self):
        return len(self.alerts.open_alerts())

    # ---------- Shared Repo Team ----------
    def team(self):
        return repo_team.load(self.settings)

    def team_profile_ids(self):
        t = self.team()
        if not repo_team.is_configured(t):
            return "", []
        return (t.get("planner") or {}).get("profile_id", ""), [w.get("profile_id") for w in t.get("workers") or []]

    def project_urls(self, tag):
        """[(url, title)] of the Hark projects this profile's sidebar shows (from its bridge)."""
        p = self.by_tag.get(tag)
        st = self.state.get(p.directory) if p else None
        return [(f"https://hark.com/project/{x['id']}", x.get("title", "")) for x in (st or {}).get("projects") or []
                if repo_team.PROJECT_URL_RE.match(f"https://hark.com/project/{x.get('id', '')}")]

    def team_worker_url(self, p):
        t = self.team()
        if not p or not repo_team.is_configured(t):
            return ""
        return next((w.get("project_url") or "" for w in t.get("workers") or [] if w.get("profile_id") == p.tag), "")

    def is_planner(self, p):
        return bool(p) and self.team_profile_ids()[0] == p.tag

    def save_team(self, team):
        """Save the team and create/reuse one worktree per worker from ONE base commit (git, no shell)."""
        team, res = repo_team.setup_worktrees(team)
        repo_team.save(self.settings, team)
        self.worktrees_ok = res
        self.team_changed.emit()
        return team, res

    def check_worktrees(self):
        t = self.team()
        self.worktrees_ok = repo_team.verify_all(t) if repo_team.is_configured(t) else {}
        self.team_changed.emit()
        return self.worktrees_ok

    def worktrees_ready(self):
        t = self.team()
        ws = t.get("workers") or []
        return bool(ws) and all((self.worktrees_ok.get(w.get("alias")) or (False,))[0] for w in ws)

    # ---------- Safe Dispatch (bridge side) ----------
    VERIFY_TIMEOUT = 35     # s for a profile's bridge to answer a fresh tab check (it reports every <= 30 s)
    PICKUP_TTL = 45         # s a send command may wait for its bridge; after that its dispatch ID is dead
    ACK_TIMEOUT = 60        # s after pickup without a result -> Unconfirmed (never re-sent)

    def verify_tab(self, tag, url):
        """Fresh check of this profile's exact project tab. Answer comes as verify_done(vid, result)."""
        import uuid
        vid = uuid.uuid4().hex
        p = self.by_tag.get(tag)
        self.verifies[vid] = {"tag": tag, "url": url, "t": time.time()}
        if not p:
            QTimer.singleShot(0, lambda: self._verify_finish(vid, {"ok": False, "code": "no_profile", "reason": "Profile not found"}))
            return vid
        if not (self.windows.get(p.directory) or p.directory in self.embedded):
            QTimer.singleShot(0, lambda: self._verify_finish(vid, {"ok": False, "code": "closed", "reason": "Browser closed"}))
            return vid
        self.bridge.drop_command(tag, lambda c: c.get("type") == "verify_tab" and c.get("url") == url)
        self.bridge.queue_command(tag, {"type": "verify_tab", "vid": vid, "url": url})
        return vid

    def _verify_finish(self, vid, res):
        v = self.verifies.pop(vid, None)
        if v is None:
            return
        res = dict(res, tag=v["tag"], url=v["url"], vid=vid, at=time.time())
        self.verify_done.emit(vid, res)

    def _on_verify(self, p, vr):
        vid = vr.get("vid") or ""
        v = self.verifies.get(vid)
        if not v or v["tag"] != p.tag or vr.get("url") != v["url"]:
            log(f"verify result ignored (unknown id or wrong profile) from {p.tag}")
            return
        url = v["url"]
        tabs = [t for t in (vr.get("tabs") or []) if (t.get("url") or "") == url]
        if not tabs:
            return self._verify_finish(vid, {"ok": False, "code": "tab_missing", "reason": "Tab Missing"})
        act = [t for t in tabs if t.get("active")]
        if not act:
            return self._verify_finish(vid, {"ok": False, "code": "not_active", "reason": "Tab not active", "tabs": len(tabs)})
        if len(act) > 1:
            return self._verify_finish(vid, {"ok": False, "code": "ambiguous", "reason": f"{len(act)} active tabs with this URL"})
        t = act[0]
        pr = t.get("probe") or {}
        if pr.get("err"):
            why = "Tab not readable"
        elif pr.get("url") != url:
            why = "Tab URL changed"
        elif pr.get("signin"):
            why = "Not signed in"
        elif not pr.get("composer"):
            why = "Composer not found"
        elif not pr.get("ready"):
            why = "Composer not ready"
        elif not pr.get("empty"):
            why = "Composer not empty"
        elif pr.get("running"):
            why = "Agent running"
        else:
            why = ""
        if why:
            return self._verify_finish(vid, {"ok": False, "code": "not_ready", "reason": why, "tab_id": t.get("id"),
                                             "draft": pr.get("draft") or ""})
        self._verify_finish(vid, {"ok": True, "code": "verified", "reason": "Tab Verified", "tab_id": t.get("id"),
                                  "window_id": t.get("windowId")})

    @staticmethod
    def prompt_key(tag, url, text):
        import hashlib
        return f"{tag}|{url}|" + hashlib.sha256((text or "").encode("utf-8")).hexdigest()

    def already_sent(self, tag, url, text):
        did = self.sent_keys.get(self.prompt_key(tag, url, text))
        return self.dispatches.get(did) if did else None

    def chat_title(self, p, url, h=None):
        """Project name of a Hark chat: the page's own title (bridge convTitle), else the profile's sidebar entry for
        that project id (bridge projects list), else 'Chat' for the main chat. '' when unknown."""
        t = ((h or {}).get("convTitle") or "").strip()
        pid = project_of(url)
        if t and not (pid and t.startswith("Project ")) and not (pid and t == "Chat"):
            return t
        for x in (self.state.get(p.directory) or {}).get("projects") or []:
            if pid and (x.get("id") or "").lower() == pid and x.get("title"):
                return x["title"]
        return "" if pid else "Chat"

    def send_prompt(self, tag, tab_id, url, text, alias="", key_extra="", allow_chat=False, allow_busy=False):
        """Queue ONE send of `text` to the verified tab. Returns the dispatch record (or None if refused).
        The same (profile, project, prompt) is never queued twice in a session; a dispatch ID expires."""
        import uuid
        # key_extra (Get Note request id): the same fixed prompt may be asked again by a NEW request, never twice by one
        key = self.prompt_key(tag, url, text) + (f"|{key_extra}" if key_extra else "")
        prev = self.sent_keys.get(key)
        if prev and self.dispatches.get(prev, {}).get("status") not in self.RETRYABLE:
            log(f"dispatch {alias}: refused, same prompt already dispatched ({prev[:8]})")
            return None
        if not (repo_team.PROJECT_URL_RE.match(url or "") or (allow_chat and chat_url(url))) or tab_id is None:
            return None
        did = uuid.uuid4().hex
        now = time.time()
        rec = {"id": did, "tag": tag, "alias": alias, "url": url, "tab_id": tab_id, "status": "queued", "reason": "",
               "t": now, "expires": now + self.PICKUP_TTL, "picked": 0, "key": key, "chars": len(text)}
        self.dispatches[did] = rec
        self.sent_keys[key] = did
        self.bridge.queue_command(tag, {"type": "send_text", "dispatch_id": did, "tab_id": tab_id, "url": url,
                                        "text": text, "expires_ms": int(rec["expires"] * 1000),
                                        "allow_busy": bool(allow_busy)})
        log(f"dispatch {did[:8]} {alias} -> {tag} tab {tab_id} {url} ({len(text)} chars) queued")
        self._dispatch_log(rec)
        self.dispatch_update.emit(did, dict(rec))
        return rec

    def _set_dispatch(self, rec, status, reason):
        rec["status"], rec["reason"], rec["done"] = status, reason, time.time()
        log(f"dispatch {rec['id'][:8]} {rec.get('alias')}: {status} {reason}")
        self._dispatch_log(rec)
        self.dispatch_update.emit(rec["id"], dict(rec))

    def _on_dispatch_result(self, p, dr):
        did = dr.get("dispatch_id") or ""
        rec = self.dispatches.get(did)
        if not rec or rec["tag"] != p.tag:
            log(f"dispatch result ignored (unknown id or wrong profile {p.tag})")
            return
        st = dr.get("status") or "unconfirmed"
        if rec["status"] in ("sent", "blocked", "expired", "duplicate"):
            return                        # final already: a late or repeated answer changes nothing
        if rec["status"] == "unconfirmed" and st != "sent":
            return                        # only a late confirmation may still turn Unconfirmed into Sent
        if st not in ("sent", "unconfirmed", "blocked", "expired", "duplicate"):
            st = "unconfirmed"
        if st == "sent":
            rec["msg_id"] = dr.get("msgId") or ""     # the user message the page confirmed (Get Note matches its reply)
        self._set_dispatch(rec, st, dr.get("reason") or "")

    def _dispatch_tick(self):
        now = time.time()
        for vid, v in list(self.verifies.items()):
            if now - v["t"] > self.VERIFY_TIMEOUT:
                self.bridge.drop_command(v["tag"], lambda c, vid=vid: c.get("vid") == vid)
                self._verify_finish(vid, {"ok": False, "code": "no_answer", "reason": "Bridge did not answer"})
        for did, rec in list(self.dispatches.items()):
            if rec["status"] != "queued" and rec["status"] != "sending":
                continue
            picked = self.bridge.picked.get(did)
            if picked and rec["status"] == "queued":
                rec["status"], rec["picked"] = "sending", picked
                self.dispatch_update.emit(did, dict(rec))
            if not picked and now > rec["expires"]:
                n = self.bridge.drop_command(rec["tag"], lambda c, did=did: c.get("dispatch_id") == did)
                self._set_dispatch(rec, "expired", "bridge did not pick it up in time; not sent" + ("" if n else " (gone)"))
            elif picked and now - picked > self.ACK_TIMEOUT:
                self._set_dispatch(rec, "unconfirmed", "no confirmation from the page (not re-sent)")

    def _dispatch_log(self, rec):
        import json
        try:
            # "key" = profile|project URL|sha256(prompt): no prompt text, but it lets a restart restore the record
            with open(os.path.join(config.APPDATA, "dispatch_log.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
        except Exception:
            pass

    RETRYABLE = ("blocked", "expired")   # confirmed NOT typed into the page: the same prompt may be dispatched again

    def _load_dispatches(self):
        """Rebuild dispatches + sent_keys from dispatch_log.jsonl (last line per dispatch ID wins).
        A dispatch still queued/sending when the Manager stopped is restored as Unconfirmed (never re-sent)."""
        import json
        path = os.path.join(config.APPDATA, "dispatch_log.jsonl")
        last = {}
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(r, dict) and r.get("id") and r.get("key"):
                        last[r["id"]] = r
        except OSError:
            return
        for did, r in sorted(last.items(), key=lambda x: x[1].get("t", 0)):
            if r.get("status") in ("queued", "sending"):
                r["status"], r["reason"] = "unconfirmed", "Manager restarted before the page confirmed it (not re-sent)"
            r["restored"] = True
            self.dispatches[did] = r
            prev = self.sent_keys.get(r["key"])
            # a key keeps its non-retryable record: a later blocked retry never hides an earlier Sent
            if not prev or self.dispatches.get(prev, {}).get("status") in self.RETRYABLE:
                self.sent_keys[r["key"]] = did
        if last:
            log(f"dispatch log: {len(last)} earlier dispatch(es) restored, "
                f"{sum(1 for d in self.sent_keys.values() if self.dispatches[d]['status'] not in self.RETRYABLE)} not re-sendable")

    def _read_prev_snapshot(self):
        import json
        try:
            with open(os.path.join(config.APPDATA, "bridge_state.json"), encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def _seed_closed_from_snapshot(self):
        """A profile the last run saw open that is closed now was closed while the Manager was not running:
        its Last Used is the bridge's last report in that run (snapshot time - age). Never overrides a newer time."""
        snap, self._prev_snapshot = self._prev_snapshot or {}, None
        t = snap.get("t") or 0
        for tag, r in (snap.get("profiles") or {}).items():
            p = self.by_tag.get(tag)
            if not p or not r.get("open") or self.windows.get(p.directory) or p.directory in self.embedded:
                continue
            ts = t - (r.get("age") or 0) if r.get("age", 1e9) < 3600 else t
            if t and self.notes.set_closed(tag, ts, "snapshot"):
                log(f"last used {tag}: closed while the Manager was off, last seen {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(ts))}")
                self.changed.emit()

    def _write_snapshot(self, background=False):
        """Live tabs per managed profile (no secrets, no page text) for troubleshooting: bridge_state.json."""
        import json
        try:
            out = {}
            for p in self.profiles:
                st = self.state.get(p.directory) or {}
                out[p.tag] = {"name": p.name, "ver": st.get("ver", ""), "age": round(time.time() - st.get("t", 0), 1),
                              "open": bool(self.windows.get(p.directory)) or p.directory in self.embedded,
                              "tabs": [{"id": t.get("id"), "active": t.get("active"), "url": t.get("url", "")[:200]}
                                       for t in st.get("tabs") or []],
                              "projects": st.get("projects") or []}
            data = {"t": time.time(), "ext": EXT_VERSION, "profiles": out}
        except Exception:
            return
        # v1.0.48: the file write (measured up to 65 ms on the UI thread, every 4 s: a visible hitch in a grid scroll or
        # while typing) runs on a worker thread; a write still running is not stacked
        import threading
        if getattr(self, "_snap_writing", False):
            return
        self._snap_writing = True

        def write():
            try:
                tmp = os.path.join(config.APPDATA, "bridge_state.json.tmp")
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=1)
                os.replace(tmp, os.path.join(config.APPDATA, "bridge_state.json"))
            except Exception:
                pass
            finally:
                self._snap_writing = False
        if background:
            threading.Thread(target=write, name="hbm-bridge-state", daemon=True).start()
        else:
            write()
