"""New-profile setup for a managed (own user-data-dir) profile:
1. install Browsec VPN from the official Chrome Web Store page (Cent Browser only),
2. connect Browsec to United States and confirm the public IP is in the US,
3. sign in to Hark: Auto fills the official Google sign-in form, Manual opens the form for the user.

The browser is driven over a local DevTools port opened only for this setup launch (127.0.0.1).
The password lives only in this object for the one sign-in attempt and is dropped right after it is typed.
Anything the user must approve (extension install, Google verification, Hark's age check) is left to the user
in the same Cent window; the step status says so and the worker waits for it.

v1.0.14 robustness:
- every step's progress is saved per profile (setup_state.py); Retry / a Manager restart resumes the same step in
  the same profile (reusing its open DevTools port, else relaunching it with one) after checking the real browser
  state first (Browsec installed? US IP? Hark session?), so verified steps are not redone;
- waits look for the element/screen they need instead of fixed sleeps;
- a network outage (Manager probe, or this profile's tab offline / Chrome net-error page) shows "Waiting for network"
  and pauses the step's timeout until it returns; a Google verification ("Action required") pauses it too;
- CDP HTTP / websocket calls survive WinError 10053/10054, resets and closed sockets: logged with which connection
  and which step, reconnected and retried with backoff (5/15/30 s);
- Cent's own "Sign in to Cent Browser?" dialog after the Google sign-in is answered with the exact button
  "Use Cent Browser without an account" (never "Continue as ..."), only in this profile's own windows, one click
  at a time across all parallel setups."""
import datetime
import glob
import json
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.request

from PySide6.QtCore import QObject, Signal

from .config import log

BROWSEC_ID = "omghfjlpggmjjaagoclmmobgdodcjboh"
BROWSEC_URL = "https://chromewebstore.google.com/detail/browsec-vpn-free-vpn-for/omghfjlpggmjjaagoclmmobgdodcjboh"
POPUP = f"chrome-extension://{BROWSEC_ID}/popup/popup.html"
# several public "what is my IP" services; shared VPN exits often hit one service's rate limit
IPCHECKS = [("https://ipinfo.io/json", "country", "ip"), ("https://api.country.is/", "country", "ip"),
            ("https://ipwho.is/", "country_code", "ip"), ("https://ipapi.co/json/", "country_code", "ip")]

# deep query through open shadow roots (Browsec's popup is built from web components)
DEEP = """window.__deep=(sel)=>{const res=[];const walk=r=>{r.querySelectorAll('*').forEach(e=>{if(e.matches(sel))res.push(e);if(e.shadowRoot)walk(e.shadowRoot)})};walk(document);return res};true"""

CENT_SIGNIN_TITLE = "Sign in to Cent Browser?"
CENT_NO_ACCOUNT = "Use Cent Browser without an account"     # the only button ever pressed on that dialog
CLICK_LOCK = threading.Lock()      # one native click (extension approval / Cent dialog) at a time, all setups
BACKOFF = (5, 15, 30)              # s between retries of a dropped CDP / HTTP connection
NET_EVERY = 4.0                    # s between network checks while a step waits
NET_ERR_RE = re.compile(r"ERR_(INTERNET_DISCONNECTED|PROXY_CONNECTION_FAILED|NAME_NOT_RESOLVED|NETWORK_CHANGED|"
                        r"CONNECTION_(RESET|REFUSED|TIMED_OUT|CLOSED|FAILED)|TIMED_OUT|ADDRESS_UNREACHABLE|"
                        r"NETWORK_ACCESS_DENIED|TUNNEL_CONNECTION_FAILED|NETWORK_IO_SUSPENDED)")
SESSION_JS = """(async()=>{try{const r=await fetch('/api/auth/get-session',{credentials:'include',cache:'no-store'});
if(!r.ok)return JSON.stringify({status:r.status});const j=await r.json();const u=(j&&j.user)||null;
return JSON.stringify({status:r.status,user:!!u,email:u?u.email||'':'',created:u?String(u.createdAt||''):'',
onboarding:u?u.onboarding:null})}catch(e){return JSON.stringify({err:String(e)})}})()"""


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


from .referral import INVITED_RE


class Stop(Exception):
    pass


class ConnLost(RuntimeError):
    """A connection kept dropping after every retry; the message names the connection and the step."""


def is_transient(e):
    """A dropped / reset / refused local connection (CDP http, CDP websocket, an HTTP probe): worth a retry."""
    try:
        import websocket
        if isinstance(e, (websocket.WebSocketConnectionClosedException, websocket.WebSocketTimeoutException)):
            return True
    except Exception:
        pass
    if isinstance(e, (ConnectionResetError, ConnectionAbortedError, ConnectionRefusedError, BrokenPipeError,
                      socket.timeout, TimeoutError)):
        return True
    if isinstance(e, urllib.error.URLError) and not isinstance(e, urllib.error.HTTPError):
        r = getattr(e, "reason", None)
        return is_transient(r) if isinstance(r, BaseException) else True
    if isinstance(e, OSError) and getattr(e, "winerror", None) in (10053, 10054, 10060, 10061):
        return True
    return False


def with_retry(owner, what, fn, reconnect=None, backoff=None):
    """fn() with up to len(backoff) retries on a transient connection error. Each retry is logged with the
    connection (what) and the step it happened in; reconnect() runs before the next try."""
    waits = BACKOFF if backoff is None else backoff
    for i in range(len(waits) + 1):
        try:
            return fn()
        except Stop:
            raise
        except Exception as e:
            if not is_transient(e):
                raise
            step = getattr(owner, "cur_step", 0) if owner else 0
            tag = owner.p.tag if owner is not None and getattr(owner, "p", None) is not None else "-"
            if i == len(waits):
                log(f"setup {tag} step{step}: {what} failed after {len(waits)} retries: {type(e).__name__}: {e}")
                raise ConnLost(f"{what}: connection baar baar toot gaya ({type(e).__name__}: {e})")
            log(f"setup {tag} step{step}: {what} dropped ({type(e).__name__}: {e}); reconnect + retry "
                f"{i + 1}/{len(waits)} in {waits[i]} s")
            if owner is not None and hasattr(owner, "_sleep"):
                owner._sleep(waits[i], gate=False)
            else:
                time.sleep(waits[i])
            if reconnect:
                try:
                    reconnect()
                except Stop:
                    raise
                except Exception as e2:
                    log(f"setup {tag} step{step}: {what} reconnect failed: {type(e2).__name__}: {e2}")


class CDP:
    def __init__(self, port, owner=None):
        self.port = port
        self.owner = owner

    def _get_raw(self, path, method="GET", timeout=5):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method)
        return json.loads(urllib.request.urlopen(req, timeout=timeout).read() or b"null")

    def _get(self, path, method="GET"):
        return with_retry(self.owner, f"CDP http {path.split('?')[0]} (port {self.port})",
                          lambda: self._get_raw(path, method))

    def alive(self):
        try:
            self._get_raw("/json/version", timeout=3)
            return True
        except Exception:
            return False

    def targets(self):
        return self._get("/json")

    def pages(self):
        return [t for t in self.targets() if t.get("type") == "page"]

    def new(self, url):
        return self._get("/json/new?" + url, "PUT")

    def close(self, tid):
        try:
            self._get_raw(f"/json/close/{tid}")
        except Exception:
            pass

    def activate(self, tid):
        try:
            self._get_raw(f"/json/activate/{tid}")
        except Exception:
            pass

    def session(self, target):
        """A DevTools session bound to this one tab: all input goes to it, never to the OS cursor/keyboard."""
        return Session(target["webSocketDebuggerUrl"], owner=self.owner, cdp=self, tid=target.get("id"),
                       label=(target.get("url") or "")[:80])


class Session:
    def __init__(self, ws_url, owner=None, cdp=None, tid=None, label=""):
        self.ws_url, self.owner, self.cdp, self.tid, self.label = ws_url, owner, cdp, tid, label
        self.n = 0
        self.ws = None
        if owner is not None and tid:
            owner._net_tid = tid           # the tab this step works in: the network check reads it
        with_retry(owner, self._what(), self._connect)

    def _what(self):
        return f"CDP websocket tab {self.tid or '?'} ({self.label or 'page'})"

    def _connect(self):
        import websocket
        if self.ws is not None:
            try:
                self.ws.close()
            except Exception:
                pass
        if self.cdp is not None and self.tid:
            # the tab's websocket URL is stable, but re-read it so a reconnect follows a changed target
            try:
                for t in self.cdp._get_raw("/json"):
                    if t.get("id") == self.tid and t.get("webSocketDebuggerUrl"):
                        self.ws_url = t["webSocketDebuggerUrl"]
                        self.label = (t.get("url") or self.label)[:80]
                        break
            except Exception:
                pass
        self.ws = websocket.create_connection(self.ws_url, suppress_origin=True, timeout=20)
        try:
            self._call_raw("Emulation.setFocusEmulationEnabled", {"enabled": True})   # page acts focused in background
        except Exception:
            pass

    def _call_raw(self, method, params=None):
        self.n += 1
        n = self.n
        self.ws.send(json.dumps({"id": n, "method": method, "params": params or {}}))
        while True:
            r = json.loads(self.ws.recv())
            if r.get("id") == n:
                return r.get("result", {})

    def call(self, method, params=None):
        return with_retry(self.owner, f"{self._what()} {method}", lambda: self._call_raw(method, params),
                          reconnect=self._connect)

    def js(self, expr):
        r = self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
        return r.get("result", {}).get("value")

    def click_at(self, x, y):
        for t in ("mousePressed", "mouseReleased"):
            self.call("Input.dispatchMouseEvent", {"type": t, "x": x, "y": y, "button": "left", "clickCount": 1})

    def type_text(self, text):
        self.call("Input.insertText", {"text": text})

    def gesture_js(self, expr):
        """Run JS in this tab as if the user acted (user activation), without focus or the real cursor."""
        r = self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "userGesture": True})
        return r.get("result", {}).get("value")

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


class Deadline:
    """A step timeout that does not run while the setup is paused (network down, Google verification)."""

    def __init__(self, owner, secs):
        self.o, self.end, self.p0 = owner, time.time() + secs, owner.paused

    def left(self):
        return self.end + (self.o.paused - self.p0) - time.time()

    def over(self):
        return self.left() <= 0


_net_cache = {"t": 0.0, "ok": True}
_net_lock = threading.Lock()


def manager_online():
    """The Manager's own internet probe (TCP 443 to two hosts), cached for a few seconds across all setups."""
    with _net_lock:
        if time.time() - _net_cache["t"] < 3:
            return _net_cache["ok"]
    ok = False
    for host in ("hark.com", "www.google.com"):
        try:
            socket.create_connection((host, 443), timeout=3).close()
            ok = True
            break
        except OSError:
            continue
    with _net_lock:
        _net_cache.update(t=time.time(), ok=ok)
    return ok


def parse_created(text):
    """Hark's user.createdAt ('Thu 2026-12-10 3:42 AM PKT (UTC+05:00)' or ISO) -> unix time, or None."""
    t = (text or "").strip()
    if not t:
        return None
    try:
        return datetime.datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp()
    except ValueError:
        pass
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(AM|PM)?", t, re.I)
    if not m:
        return None
    y, mo, d, h, mi = (int(m.group(i)) for i in range(1, 6))
    sec = int(m.group(6) or 0)
    ap = (m.group(7) or "").upper()
    if ap == "PM" and h != 12:
        h += 12
    if ap == "AM" and h == 12:
        h = 0
    z = re.search(r"UTC([+-])(\d{2}):?(\d{2})", t)
    off = (1 if not z or z.group(1) == "+" else -1) * ((int(z.group(2)) * 60 + int(z.group(3))) if z else 0)
    tz = datetime.timezone(datetime.timedelta(minutes=off))
    return datetime.datetime(y, mo, d, h, mi, sec, tzinfo=tz).timestamp()


def parse_dob(text):
    """'1999-05-12' -> (1999, 5, 12); anything else -> None."""
    import datetime
    try:
        d = datetime.date.fromisoformat((text or "").strip())
        return (d.year, d.month, d.day) if 1900 <= d.year <= datetime.date.today().year - 13 else None
    except Exception:
        return None


GOOGLE_BTN_CLICK = """(()=>{try{const f=[...document.querySelectorAll('iframe')].find(f=>/framed-sign-in/.test(f.src)&&f.getBoundingClientRect().top<1500);
const find=d=>d&&d.body?[...d.querySelectorAll('button,a,[role=button]')].find(x=>/Continue with Google/i.test(x.innerText||'')&&x.getBoundingClientRect().width>0):null;
const b=find(f?f.contentDocument:null)||find(document);
if(!b)return 'nobtn';b.click();return 'clicked'}catch(e){return 'err'}})()"""

BIRTHDAY_JS = """(()=>{const v=%s;const ss=[...document.querySelectorAll('select')];if(ss.length<3)return 'wait';
const set=Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'value').set;
for(const s of ss){const k=(s.getAttribute('aria-label')||s.name||s.id||'');
 const key=/month/i.test(k)?'m':/day/i.test(k)?'d':/year/i.test(k)?'y':null;if(!key)return 'nolabel';
 if(![...s.options].some(o=>o.value===v[key]))return 'noopt';
 set.call(s,v[key]);s.dispatchEvent(new Event('input',{bubbles:true}));s.dispatchEvent(new Event('change',{bubbles:true}));}
const b=[...document.querySelectorAll('button')].find(x=>/continue/i.test(x.innerText)&&!x.disabled);
if(!b)return 'nobtn';b.click();return 'ok'})()"""


class ProfileSetup(QObject):
    step = Signal(int, str, str)      # step number (1..3), state (wait|run|ok|user|net|fail|skip), text
    finished = Signal(bool, str)
    field = Signal(str, str, object)  # (tag, key, value) saved on the GUI thread

    def __init__(self, ctl, profile, mode, email="", password="", dob="", referral="", resume=False):
        super().__init__()
        self.ctl, self.p, self.mode = ctl, profile, mode
        self.referral = referral or ""     # https://hark.com/r/<code>: the signup starts from this link
        self.email = email.strip()
        self.dob = parse_dob(dob)    # (year, month, day) or None
        self._pw = password
        self.stopped = False
        self.resume = resume         # Retry / restart: check the real browser state before each step
        self.cent = "cent" in (profile.browser_name or "").lower()
        self.paused = 0.0            # s this setup spent paused (network down, Google verification)
        self.cur_step = 0            # step (1..3) running now, for logs
        self._net_tid = None
        self._net_t = 0.0
        self._in_net = False
        self._last_say = (0, "", "")
        self._popup_t = 0.0
        self.store = getattr(ctl, "setup_state", None)
        rec = self.store.get(profile.tag) if self.store else {}
        self.verified = int(rec.get("verified") or 0)      # progress-row step numbers (2 Browsec, 3 VPN, 4 sign-in)
        self.started = float(rec.get("started") or time.time())
        self.evidence = list(rec.get("signup_evidence") or [])
        if self.store:
            self.store.update(profile.tag, started=self.started)

    # ---------- plumbing ----------
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def stop(self):
        self.stopped = True
        self._pw = None

    def _say(self, n, state, text):
        self.cur_step = n
        if (n, state, text) == self._last_say:
            return
        self._last_say = (n, state, text)
        log(f"setup {self.p.tag} step{n} {state}: {text}")
        if self.store:
            try:
                self.store.step(self.p.tag, n + 1, state, text)
            except Exception as e:
                log(f"setup_state save: {e}")
        self.step.emit(n, state, text)

    def _evidence(self, what):
        if what not in self.evidence:
            self.evidence.append(what)
            log(f"setup {self.p.tag}: signup evidence '{what}'")
            if self.store:
                self.store.update(self.p.tag, signup_evidence=list(self.evidence))

    def _sleep(self, s, gate=True):
        end = time.time() + s
        while time.time() < end:
            if self.stopped:
                raise Stop()
            if gate and not self._in_net and time.time() - self._net_t >= NET_EVERY:
                self._net_gate()
            time.sleep(0.25)

    # ---------- network ----------
    TAB_NET_JS = ("JSON.stringify([navigator.onLine,location.href,document.readyState,"
                  "(document.body&&document.body.innerText||'').slice(0,2000)])")

    def _tab_offline(self, reload=False):
        """'' when this profile's working tab looks online, else why (navigator.onLine false / net-error page).
        reload=True (while waiting for the network): a tab left on Chrome's error page is reloaded to see whether
        the network is back (an error page never recovers on its own)."""
        tid = self._net_tid
        if not tid or not getattr(self, "cdp", None):
            return ""
        try:
            t = next((x for x in self.cdp._get_raw("/json", timeout=3) if x.get("id") == tid), None)
            if not t or not t.get("webSocketDebuggerUrl"):
                return ""
            import websocket
            ws = websocket.create_connection(t["webSocketDebuggerUrl"], suppress_origin=True, timeout=10)
            n = [0]

            def call(method, params=None):
                n[0] += 1
                ws.send(json.dumps({"id": n[0], "method": method, "params": params or {}}))
                while True:
                    r = json.loads(ws.recv())
                    if r.get("id") == n[0]:
                        return r.get("result", {})

            def read():
                v = call("Runtime.evaluate", {"expression": self.TAB_NET_JS, "returnByValue": True})
                return json.loads(v["result"]["value"])
            try:
                on, href, rs, body = read()
                m = NET_ERR_RE.search(body or "")
                err = (href or "").startswith("chrome-error://") or ("chromewebdata" in (href or "") and m)
                if err and reload and on:
                    call("Page.reload", {"ignoreCache": True})
                    end = time.time() + 12
                    while time.time() < end:
                        time.sleep(0.8)
                        try:
                            on, href, rs, body = read()
                        except Exception:
                            continue
                        if rs == "complete":
                            break
                    m = NET_ERR_RE.search(body or "")
                    err = (href or "").startswith("chrome-error://") or ("chromewebdata" in (href or "") and m)
            finally:
                ws.close()
            if not on:
                return "is profile ka tab offline hai"
            if err and m:
                return f"page load nahi hua ({m.group(0)})"
        except Exception:
            return ""          # a tab that cannot be read is not proof of a network outage
        return ""

    def _net_probe(self, reload=False):
        if not manager_online():
            return "PC / Manager ka internet band hai"
        return self._tab_offline(reload)

    def _net_gate(self):
        """Network down: show 'Waiting for network', pause this step's timeout, resume the same step after."""
        self._net_t = time.time()
        why = self._net_probe()
        if not why:
            return
        self._in_net = True
        t0 = time.time()
        n = self.cur_step or 1
        try:
            self._say(n, "net", f"Waiting for network: {why} (step ka timer ruka hua hai)")
            while True:
                self._sleep(3, gate=False)
                why = self._net_probe(reload=True)
                if not why:
                    break
        finally:
            self.paused += time.time() - t0
            self._in_net = False
            self._net_t = time.time()
        log(f"setup {self.p.tag} step{n}: network back after {time.time() - t0:.0f} s, same step resumes")
        self._say(n, "run", "Network wapas aa gaya, wahi step resume…")

    def _wait_js(self, s, expr, secs, every=0.7):
        """Wait (network-aware) until expr returns a truthy value; returns it, or None at the timeout."""
        dl = Deadline(self, secs)
        while not dl.over():
            try:
                v = s.js(expr)
            except ConnLost:
                raise
            except Exception:
                v = None
            if v:
                return v
            self._sleep(every)
        return None

    def _focus(self):
        try:
            from . import chrome
            wins = chrome.managed_windows([self.p.data_dir]).get(chrome.norm_dir(self.p.data_dir), [])
            if wins:
                chrome.focus_hwnd(wins[-1][0])
        except Exception as e:
            log(f"setup focus: {e}")

    def _page(self, url_part, timeout=30):
        dl = Deadline(self, timeout)
        while True:
            for t in self.cdp.pages():
                if url_part in t.get("url", ""):
                    return t
            if dl.over():
                return None
            self._sleep(0.5)

    # ---------- browser: reuse this profile's DevTools port or (re)launch it with one ----------
    def _our_procs(self):
        """[(pid, debug port or None)] of Cent processes running THIS profile's user-data-dir."""
        from . import chrome
        out = []
        try:
            import psutil
            want = chrome.norm_dir(self.p.data_dir)
            for pr in psutil.process_iter(["name", "cmdline", "exe"]):
                try:
                    if (pr.info["name"] or "").lower() != "chrome.exe":
                        continue
                    if chrome.CENT_EXE and not chrome.is_cent_process_exe(pr.info.get("exe") or ""):
                        continue
                    cl = pr.info["cmdline"] or []
                    if any(a.startswith("--type=") for a in cl):
                        continue
                    udd = next((chrome.norm_dir(a.split("=", 1)[1].strip('"')) for a in cl if a.startswith("--user-data-dir=")), "")
                    if udd != want:
                        continue
                    port = next((int(a.split("=", 1)[1]) for a in cl if a.startswith("--remote-debugging-port=")), None)
                    out.append((pr.pid, port))
                except Exception:
                    continue
        except Exception as e:
            log(f"setup {self.p.tag}: process scan: {e}")
        return out

    def _close_profile(self):
        """This profile runs without a DevTools port: close its windows (then its process) to relaunch it."""
        import psutil
        from . import chrome
        log(f"setup {self.p.tag}: profile open without a DevTools port, closing it to relaunch for resume")
        try:
            import win32con
            import win32gui
            for h, *_ in chrome.managed_windows([self.p.data_dir]).get(chrome.norm_dir(self.p.data_dir), []):
                win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
        except Exception as e:
            log(f"setup close: {e}")
        end = time.time() + 15
        while time.time() < end and self._our_procs():
            self._sleep(0.5, gate=False)
        for pid, _ in self._our_procs():
            try:
                psutil.Process(pid).kill()
            except Exception:
                pass
        self._sleep(1.5, gate=False)

    def _attach_or_launch(self):
        rec = self.store.get(self.p.tag) if self.store else {}
        procs = self._our_procs()
        port = next((pt for _, pt in procs if pt), None)
        if port and CDP(port).alive():
            self.port = port
            self.cdp = CDP(port, owner=self)
            log(f"setup {self.p.tag}: reusing the open window (DevTools port {port}, saved {rec.get('port')})")
            if self.store:
                self.store.update(self.p.tag, port=port)
            return
        if procs:
            self._close_profile()
        self.port = free_port()
        self.cdp = CDP(self.port, owner=self)
        if self.store:
            self.store.update(self.p.tag, port=self.port)
        first = BROWSEC_URL if (self.cent and self.verified < 2) else "https://hark.com/"
        # keep this profile's tabs fully alive even when its window is behind the dashboard,
        # so the in-tab typing/clicks never need the real foreground window
        self.ctl.open_in(self.p, first, extra=[f"--remote-debugging-port={self.port}", "--remote-allow-origins=*",
                                                "--disable-backgrounding-occluded-windows",
                                                "--disable-renderer-backgrounding",
                                                "--disable-background-timer-throttling",
                                                "--disable-features=CalculateNativeWinOcclusion"])
        end = time.time() + 40
        while not self.cdp.alive():
            if time.time() > end:
                raise RuntimeError("Browser DevTools port nahi khula")
            self._sleep(0.7, gate=False)

    def _run(self):
        ok, msg = False, ""
        self.ctl.no_dock.add(self.p.directory)     # setup drives this window on the desktop; docked afterwards
        try:
            self._attach_or_launch()
            if self.cent:
                self.install_browsec()
                self.connect_vpn()
            else:
                self._say(1, "skip", "Sirf Cent Browser ke liye")
                self._say(2, "skip", "Sirf Cent Browser ke liye")
            self.sign_in()
            ok, msg = True, "Setup mukammal"
        except Stop:
            msg = "Setup rok diya gaya"
        except Exception as e:
            msg = f"Setup ruk gaya: {e}"
            log(f"setup {self.p.tag} error (step{self.cur_step}): {type(e).__name__}: {e}")
            if self._last_say[1] != "fail":
                self._say(self.cur_step or 1, "fail", str(e))
        finally:
            self._pw = None
            self.ctl.no_dock.discard(self.p.directory)
        if self.store:
            try:
                self.store.finish(self.p.tag, ok, "" if ok else msg, stopped=msg == "Setup rok diya gaya")
            except Exception as e:
                log(f"setup_state save: {e}")
        self.finished.emit(ok, msg)

    # ---------- step 1: Browsec ----------
    def _browsec_installed(self):
        if glob.glob(os.path.join(self.p.data_dir, "Default", "Extensions", BROWSEC_ID, "*", "manifest.json")):
            return True
        try:
            return any(BROWSEC_ID in t.get("url", "") and t.get("type") in ("service_worker", "background_page")
                       for t in self.cdp._get_raw("/json"))
        except Exception:
            return False

    def install_browsec(self):
        self.cur_step = 1
        if self._browsec_installed():
            self._say(1, "ok", "Browsec pehle se installed hai" + (" (verified)" if self.verified >= 2 else ""))
            return
        self._say(1, "run", "Chrome Web Store ka official page khul raha hai…")
        t = self._page("chromewebstore.google.com", 40)
        if not t:
            t = self.cdp.new(BROWSEC_URL)
        s = self.cdp.session(t)
        try:
            clicked = False
            dl = Deadline(self, 60)
            while not dl.over():
                r = s.js("""(()=>{const b=[...document.querySelectorAll('button')].find(x=>/Add to (Chrome|browser)/i.test(x.innerText));if(!b)return 'wait';if(b.disabled)return 'disabled';b.click();return 'clicked'})()""")
                if r == "clicked":
                    clicked = True
                    break
                if self._browsec_installed():
                    break
                self._sleep(1)
        finally:
            s.close()
        if clicked:
            self._say(1, "run", "\"Add to Chrome\" dabaya, extension approval…")
        approved, asked, t0 = False, False, time.time()
        dl = Deadline(self, 300)
        while not dl.over():
            if self._browsec_installed():
                break
            if clicked and not approved:
                approved = self._approve_dialog()
            if not asked and time.time() - t0 > 15:
                asked = True
                self._say(1, "user", "Cent window mein \"Add extension\" approve karein")
                self._focus()
            self._sleep(1.5)
        if not self._browsec_installed():
            self._say(1, "fail", "Browsec install nahi hua (5 min)")
            raise RuntimeError("Browsec install nahi hua")
        # ready = its service worker is up (instead of a fixed wait)
        dl = Deadline(self, 15)
        while not dl.over():
            try:
                if any(BROWSEC_ID in t.get("url", "") and t.get("type") == "service_worker" for t in self.cdp._get_raw("/json")):
                    break
            except Exception:
                pass
            self._sleep(0.7)
        self._say(1, "ok", "Browsec VPN installed (Chrome Web Store)")

    def _profile_hwnds(self, top_only=False):
        """Visible windows (incl. owned dialogs/bubbles) of processes that run THIS profile with the Cent exe."""
        import win32gui
        import win32process
        from . import chrome
        want = chrome.norm_dir(self.p.data_dir)
        out = []

        def cb(h, _):
            try:
                if not win32gui.IsWindowVisible(h):
                    return True
                if top_only and win32gui.GetWindow(h, 4):
                    return True
                _, pid = win32process.GetWindowThreadProcessId(h)
                pexe, udd = chrome._proc_info(pid)
                if udd == want and (not chrome.CENT_EXE or pexe == chrome.CENT_EXE):
                    out.append(h)
            except Exception:
                pass
            return True
        win32gui.EnumWindows(cb, None)
        return out

    def _approve_dialog(self):
        """Press 'Add extension' on the browser's own confirm dialog, in this profile's window only."""
        try:
            import pythoncom
            pythoncom.CoInitialize()
            from pywinauto import Desktop
            from . import chrome
            with CLICK_LOCK:
                for h in self._profile_hwnds():
                    if not chrome.window_profile_ok(h, self.p.data_dir) and chrome.CENT_EXE:
                        continue
                    w = Desktop(backend="uia").window(handle=h)
                    for e in w.descendants(control_type="Button"):
                        if (e.element_info.name or "").strip().lower() == "add extension":
                            e.invoke()
                            log(f"setup {self.p.tag}: extension approval pressed")
                            return True
        except Exception as e:
            log(f"setup approve: {e}")
        return False

    # ---------- Cent's own "Sign in to Cent Browser?" dialog ----------
    def cent_popup(self, force=False):
        """After the Google sign-in, Cent may ask 'Sign in to Cent Browser?' (Continue as <name> / Use Cent Browser
        without an account) and that blocks the flow. Answer it with the exact 'Use Cent Browser without an account'
        button, only in this profile's own windows, and check it is gone. Returns 'clicked', 'none' or 'stuck'."""
        now = time.time()
        if not force and now - self._popup_t < 3:
            return "none"
        self._popup_t = now
        r = self._popup_cdp()
        if r == "none":
            r = self._popup_uia(deep=force or (now - getattr(self, "_popup_deep_t", 0) > 9))
        return r

    POPUP_FIND_JS = """(()=>{const all=[];const walk=r=>{r.querySelectorAll('*').forEach(e=>{all.push(e);if(e.shadowRoot)walk(e.shadowRoot)})};walk(document);
const txt=all.map(e=>e.childElementCount?'':(e.textContent||'').trim()).filter(Boolean).join(' | ');
const b=all.find(e=>/^(CR-BUTTON|BUTTON)$/.test(e.tagName)&&(e.innerText||e.textContent||'').trim()===%s);
return JSON.stringify({title:txt.indexOf(%s)>=0,btn:!!b,txt:txt.slice(0,200)})})()"""
    POPUP_CLICK_JS = """(()=>{const all=[];const walk=r=>{r.querySelectorAll('*').forEach(e=>{all.push(e);if(e.shadowRoot)walk(e.shadowRoot)})};walk(document);
const b=all.find(e=>/^(CR-BUTTON|BUTTON)$/.test(e.tagName)&&(e.innerText||e.textContent||'').trim()===%s);if(!b)return 'nobtn';b.click();return 'clicked'})()"""

    def _popup_cdp(self):
        """The dialog's WebUI (chrome://signin-dice-web-intercept...) when Cent lists it as a DevTools target of
        this profile's own browser (the port belongs to this profile)."""
        try:
            tg = [t for t in self.cdp._get_raw("/json") if "signin-dice-web-intercept" in (t.get("url") or "")
                  or "signin-reauth" in (t.get("url") or "")]
        except Exception:
            return "none"
        for t in tg:
            try:
                s = Session(t["webSocketDebuggerUrl"], owner=None, cdp=None, tid=None, label="cent signin dialog")
            except Exception:
                continue
            try:
                info = json.loads(s.js(self.POPUP_FIND_JS % (json.dumps(CENT_NO_ACCOUNT), json.dumps(CENT_SIGNIN_TITLE))) or "{}")
                if not info.get("btn"):
                    continue
                with CLICK_LOCK:
                    r = s.gesture_js(self.POPUP_CLICK_JS % json.dumps(CENT_NO_ACCOUNT))
                log(f"setup {self.p.tag}: Cent sign-in dialog (DevTools target {t.get('url')}, title seen={info.get('title')}) "
                    f"-> '{CENT_NO_ACCOUNT}': {r}")
            except Exception as e:
                log(f"setup {self.p.tag}: Cent dialog via DevTools: {type(e).__name__}: {e}")
                continue
            finally:
                s.close()
            for _ in range(20):
                time.sleep(0.5)
                try:
                    if not any(x.get("id") == t.get("id") for x in self.cdp._get_raw("/json")):
                        log(f"setup {self.p.tag}: Cent sign-in dialog gone (verified)")
                        return "clicked"
                except Exception:
                    pass
            return "stuck"
        return "none"

    def _popup_uia(self, deep=False):
        """Native (views) dialog: UIA button with the exact name, in this profile's windows only."""
        try:
            import pythoncom
            pythoncom.CoInitialize()
            from pywinauto import Desktop
            from . import chrome
        except Exception:
            return "none"
        if deep:
            self._popup_deep_t = time.time()
        with CLICK_LOCK:
            try:
                tops = set(self._profile_hwnds(top_only=True))
                hws = self._profile_hwnds()
            except Exception as e:
                log(f"setup {self.p.tag}: popup scan: {e}")
                return "none"
            # owned bubbles / dialogs first (small trees); the main browser windows only on a deep pass
            order = [h for h in hws if h not in tops] + ([h for h in hws if h in tops] if deep else [])
            for h in order:
                try:
                    if chrome.CENT_EXE and not chrome.window_profile_ok(h, self.p.data_dir):
                        continue
                    w = Desktop(backend="uia").window(handle=h)
                    btn = None
                    for e in w.descendants(control_type="Button"):
                        if (e.element_info.name or "").strip() == CENT_NO_ACCOUNT:
                            btn = e
                            break
                    if btn is None:
                        continue
                    title_seen = False
                    try:
                        title_seen = any(CENT_SIGNIN_TITLE in (x.element_info.name or "")
                                         for x in w.descendants(control_type="Text"))
                    except Exception:
                        pass
                    try:
                        btn.invoke()
                    except Exception:
                        btn.click_input()
                    log(f"setup {self.p.tag}: Cent sign-in dialog (window {h}, own={h not in tops}, title seen={title_seen}) "
                        f"-> '{CENT_NO_ACCOUNT}' pressed")
                    for _ in range(16):
                        time.sleep(0.5)
                        try:
                            import win32gui
                            if not win32gui.IsWindow(h) or not win32gui.IsWindowVisible(h):
                                log(f"setup {self.p.tag}: Cent sign-in dialog gone (window closed, verified)")
                                return "clicked"
                            still = any((e.element_info.name or "").strip() == CENT_NO_ACCOUNT
                                        for e in Desktop(backend="uia").window(handle=h).descendants(control_type="Button"))
                            if not still:
                                log(f"setup {self.p.tag}: Cent sign-in dialog gone (verified)")
                                return "clicked"
                        except Exception:
                            return "clicked"
                    return "stuck"
                except Exception as e:
                    log(f"setup {self.p.tag}: popup window {h}: {type(e).__name__}: {e}")
        return "none"

    # ---------- step 2: VPN ----------
    IP_READY = """(()=>{if(document.readyState!=='complete')return '';const t=(document.body&&document.body.innerText||'').trim();
if(!t)return '';try{JSON.parse(t);return t}catch(e){return location.href.startsWith('chrome-error')?'ERR':''}})()"""

    def _ip(self, s):
        for url, ck, ik in IPCHECKS:
            try:
                s.call("Page.navigate", {"url": url})
                r = self._wait_js(s, self.IP_READY, 12, every=0.5) or ""
                if r == "ERR":
                    continue
                j = json.loads(r)
                c = (j.get(ck) or "").upper()
                if len(c) == 2:
                    return c, j.get(ik, "")
                log(f"setup {self.p.tag}: ip check {url} gave no country")
            except (Stop, ConnLost):
                raise
            except Exception as e:
                log(f"setup {self.p.tag} step2: IP check URL {url}: {type(e).__name__}: {e}")
                continue
        return "", ""

    def _ip_us_now(self):
        """Real state: is this profile's public IP already in the US? (no Browsec clicks)"""
        t = self.cdp.new("about:blank")
        s = self.cdp.session(t)
        try:
            c, ip = self._ip(s)
            return c == "US", ip
        finally:
            s.close()
            self.cdp.close(t["id"])

    def connect_vpn(self):
        self.cur_step = 2
        if self.resume or self.verified >= 3:
            self._say(2, "run", "VPN ka asal status check kar raha hoon…")
            ok, ip = self._ip_us_now()
            if ok:
                masked = ip.rsplit(".", 1)[0] + ".x" if "." in ip else ip
                self._say(2, "ok", f"Connected: United States (IP {masked}, pehle se)")
                self.field.emit(self.p.tag, "vpn", "US")
                return
        self._say(2, "run", "Browsec mein United States chun raha hoon…")
        t = self.cdp.new(POPUP)
        s = self.cdp.session(t)
        try:
            s.js(DEEP)
            # the popup is ready once its country / terms / start controls exist
            self._wait_js(s, DEEP + " && (__deep('.Active_Country_Name,.Country,.ChangeButton,button').length>0)", 20)
            self._accept_terms(s)
            for attempt in range(3):
                s.js(DEEP)
                st = s.js("""(()=>{const a=__deep('.Active_Country_Name')[0];const on=__deep('.Title').some(e=>/protected/i.test(e.textContent));return (on?'on':'off')+'|'+(a?a.textContent.trim():'')})()""") or "off|"
                if st == "on|United States":
                    break
                s.js("""(async()=>{const w=ms=>new Promise(r=>setTimeout(r,ms));const c=__deep('.ChangeButton')[0];if(c){c.click();await w(1800)}
                        const us=__deep('.Country').find(e=>e.textContent.trim()==='United States');if(us){us.click();await w(2200)}
                        const b=__deep('button').find(x=>/Start VPN/i.test(x.textContent));if(b){b.click();await w(3000)}return 1})()""")
                self._wait_js(s, DEEP + """ && __deep('.Title').some(e=>/protected/i.test(e.textContent))""", 8)
        finally:
            s.close()
            self.cdp.close(t["id"])
        # confirm from a normal page: the public IP must be in the US
        self._say(2, "run", "VPN connection confirm kar raha hoon…")
        t = self.cdp.new("about:blank")
        s = self.cdp.session(t)
        try:
            dl, asked, t0 = Deadline(self, 240), False, time.time()
            while not dl.over():
                c, ip = self._ip(s)
                if c == "US":
                    masked = ip.rsplit(".", 1)[0] + ".x" if "." in ip else ip
                    self._say(2, "ok", f"Connected: United States (IP {masked})")
                    self.field.emit(self.p.tag, "vpn", "US")
                    return
                if dl.left() < 225 and not asked:
                    asked = True
                    self._say(2, "user", f"VPN US nahi dikha ({c or 'no IP'}). Browsec icon se United States connect karein")
                    self._focus()
                self._sleep(4)
        finally:
            s.close()
            self.cdp.close(t["id"])
        self._say(2, "fail", "United States connection confirm nahi hua")
        raise RuntimeError("VPN US confirm nahi hua; sign-in shuru nahi kiya")

    def _accept_terms(self, s):
        """Browsec's first-run terms screen: press its Accept button (found by text across shadow DOM)."""
        try:
            s.call("DOM.getDocument", {"depth": -1, "pierce": True})
            r = s.call("DOM.performSearch", {"query": "Accept", "includeUserAgentShadowDOM": True})
            n = r.get("resultCount", 0)
            if not n:
                return
            ids = s.call("DOM.getSearchResults", {"searchId": r["searchId"], "fromIndex": 0, "toIndex": n}).get("nodeIds", [])
            for nid in ids:
                try:
                    q = s.call("DOM.getBoxModel", {"nodeId": nid}).get("model", {}).get("content")
                    if not q:
                        d = s.call("DOM.describeNode", {"nodeId": nid}).get("node", {})
                        pid = d.get("parentId")
                        if not pid:
                            continue
                        q = s.call("DOM.getBoxModel", {"nodeId": pid}).get("model", {}).get("content")
                    if q:
                        x, y = (q[0] + q[4]) / 2, (q[1] + q[5]) / 2
                        s.click_at(x, y)
                        log(f"setup {self.p.tag}: browsec terms accepted")
                        self._sleep(2)
                        return
                except Exception:
                    continue
        except Exception as e:
            log(f"setup terms: {e}")

    # ---------- step 3: Hark sign-in ----------
    @staticmethod
    def _signed_in(url):
        return url.startswith("https://hark.com/") and any(k in url for k in ("/chat", "/projects", "/home", "/c/"))

    def _hark_session(self, s):
        """Hark's own session check from a hark.com tab: {'user': bool, 'email', 'created', ...} or {}."""
        try:
            if not (s.js("location.origin") or "").startswith("https://hark.com"):
                return {}
            return json.loads(s.js(SESSION_JS) or "{}")
        except (Stop, ConnLost):
            raise
        except Exception:
            return {}

    HARK_READY = """(()=>{if(document.readyState==='loading')return '';const u=location.href;
if(/^https:\\/\\/hark\\.com\\/(chat|projects|home|c\\/)/.test(u))return 'signed';
const t=(document.body&&document.body.innerText)||'';
if(/you['\\u2019]ve been invited|invited you|invited by/i.test(t))return 'invite';
const f=[...document.querySelectorAll('iframe')].find(f=>/framed-sign-in/.test(f.src));
let d=document;try{if(f&&f.contentDocument)d=f.contentDocument}catch(e){}
if([...d.querySelectorAll('button,a,[role=button]')].some(x=>/Continue with Google/i.test(x.innerText||'')))return 'form';
if(location.href.startsWith('chrome-error'))return '';
return document.readyState==='complete'&&t.length>40&&!f?'page':''})()"""

    def sign_in(self):
        self.cur_step = 3
        self._say(3, "run", "Hark sign-in page khul raha hai…")
        for x in self.cdp.pages():
            u = x.get("url", "")
            if "staticstream.org" in u or "installed_compare" in u or "browsec.com" in u:
                self.cdp.close(x["id"])
        t = self._page("hark.com", 3) or self.cdp.new("https://hark.com/" if self.resume else (self.referral or "https://hark.com/"))
        if self.mode == "manual":
            self.cdp.activate(t["id"])     # manual: the user signs in here, so show this tab
        s = self.cdp.session(t)
        try:
            if self.resume or self.verified >= 4:
                # real state first: this profile may already be signed in (an earlier try got that far)
                self._say(3, "run", "Hark session check kar raha hoon…")
                if not (s.js("location.href") or "").startswith("https://hark.com"):
                    s.call("Page.navigate", {"url": "https://hark.com/"})
                self._wait_js(s, self.HARK_READY, 45)
                if self._hark_session(s).get("user"):
                    log(f"setup {self.p.tag}: resume found this profile already signed in to Hark")
                    self._done(s)
                    return
            if self.referral:
                # the signup starts from the referral link in THIS new profile; Hark shows 'You've been invited by
                # <name>' on its sign-in page only for a real referral code
                self._say(3, "run", "Referral link khul raha hai…")
                s.call("Page.navigate", {"url": self.referral})
                st = self._wait_js(s, self.HARK_READY.replace("return 'form'", "return ''").replace("?'page':''", "?'':''"), 45)
                body = s.js("document.body ? document.body.innerText : ''") or ""
                if st == "signed" or self._hark_session(s).get("user"):
                    if self.resume:
                        self._done(s)
                        return
                    raise RuntimeError("Is profile mein pehle se Hark account signed in hai: referral signup nahi ho sakta")
                if not INVITED_RE.search(body):
                    raise RuntimeError("Referral link Hark par valid nahi (invite page nahi mila)")
                inviter = re.search(r"invited by ([^\n!.]{1,40})", body, re.I)
                log(f"setup {self.p.tag}: referral {self.referral} verified ({inviter.group(0) if inviter else 'invite'})")
                self._evidence("invite")
                self.field.emit(self.p.tag, "referral", self.referral)
                self._say(3, "run", "Referral verified" + (f" ({inviter.group(0)})" if inviter else "") + ", sign-up…")
            elif "hark.com" not in (s.js("location.href") or "") or "robots" in t.get("url", ""):
                s.call("Page.navigate", {"url": "https://hark.com/"})
            st = self._wait_js(s, self.HARK_READY, 45)
            url = s.js("location.href") or ""
            if st == "signed" or self._signed_in(url):
                self._done(s)
                return
            if self.mode == "manual":
                self._say(3, "user", "Sign-in form khul gaya. Cent window mein khud login karein")
                self._focus()
            else:
                self._auto_google(s)
        finally:
            s.close()
        self._wait_signed_in()

    def _auto_google(self, s):
        if not self.email:
            raise RuntimeError("Auto sign-in ke liye email nahi")
        js = """(()=>{try{let f=[...document.querySelectorAll('iframe')].find(f=>/framed-sign-in/.test(f.src)&&f.getBoundingClientRect().top<1500);
                 const fd=f?f.contentDocument:null;const find=d=>d&&d.body?[...d.querySelectorAll('button,a,[role=button]')].find(x=>/Continue with Google/i.test(x.innerText||'')&&x.getBoundingClientRect().width>0):null;
                 let b=find(fd),d=fd;if(!b){b=find(document);d=document;if(b)f=null}
                 if(!b)return 'wait';b.scrollIntoView({block:'center'});const o=f?f.getBoundingClientRect():{left:0,top:0};
                 const q=b.getBoundingClientRect();return JSON.stringify([o.left+q.left+q.width/2,o.top+q.top+q.height/2])}catch(e){return 'wait'}})()"""
        clicked = False
        dl = Deadline(self, 60)
        while not dl.over() and not clicked:
            r = s.js(js)
            if not r or r == "wait":
                self._sleep(1)
                continue
            self._sleep(0.8)
            r = s.js(js)
            if not r or r == "wait":
                continue
            # click inside this tab only, with user activation: works even when the tab/window is in the
            # background, so the dashboard (or any other window) can stay in front
            s.gesture_js(GOOGLE_BTN_CLICK)
            for _ in range(10):
                self._sleep(1)
                if self._page("accounts.google.com", 0.1) or "accounts.google.com" in (s.js("location.href") or ""):
                    clicked = True
                    break
        if not clicked:
            raise RuntimeError("Hark par 'Continue with Google' nahi mila")
        self._say(3, "run", "Google ka official sign-in form, email…")
        g = self._page("accounts.google.com", 25)
        if not g:
            u = s.js("location.href") or ""
            if "accounts.google.com" in u:
                g = self._page("accounts.google.com", 5)
        if not g:
            raise RuntimeError("Google sign-in form nahi khula")
        gs = self.cdp.session(g)
        try:
            # Google's form is ready when the email field, an account chooser or the password field shows
            st = self._wait_js(gs, """(()=>{const v=e=>e&&e.getBoundingClientRect().width>0;
                if(v(document.querySelector('input[name=Passwd]')))return 'pw';
                if(v(document.querySelector('input#identifierId, input[type=email]')))return 'email';
                if(/\\/challenge\\//.test(location.href))return 'challenge';
                if(!/accounts\\.google\\.com/.test(location.href))return 'left';
                const c=[...document.querySelectorAll('[data-identifier],[data-email]')].find(x=>x.getBoundingClientRect().width>0);
                return c?'chooser':''})()""", 40)
            if st == "chooser":
                pick = gs.js("""(()=>{const em=%s.toLowerCase();const c=[...document.querySelectorAll('[data-identifier],[data-email]')]
                    .find(x=>((x.getAttribute('data-identifier')||x.getAttribute('data-email')||'').toLowerCase()===em));
                    if(!c)return 'none';c.click();return 'ok'})()""" % json.dumps(self.email))
                log(f"setup {self.p.tag}: Google account chooser -> {pick}")
            elif st == "email":
                if not self._fill(gs, "input#identifierId, input[type=email]", self.email):
                    raise RuntimeError("Google email field nahi mila")
                gs.js("""(()=>{const b=document.querySelector('#identifierNext button, #identifierNext');if(b)b.click()})()""")
            elif st is None:
                raise RuntimeError("Google sign-in form tayyar nahi hua")
            if st in ("email", "chooser", "pw"):
                self._say(3, "run", "Google form, password…")
                st2 = self._wait_js(gs, """(()=>{const e=document.querySelector('input[name=Passwd]');
                    if(e&&e.getBoundingClientRect().width>0)return 'pw';const u=location.href;
                    if(/\\/challenge\\//.test(u)&&!/\\/pwd/.test(u))return 'challenge';
                    if(!/accounts\\.google\\.com/.test(u)||/consent|oauth/.test(u)&&!/identifier|pwd/.test(u))return 'left';return ''})()""", 30)
                if st2 == "pw":
                    if not self._pw:
                        self._say(3, "user", "Google password maang raha hai: Cent window mein khud likhein (Retry par password save nahi rehta)")
                        self._focus()
                    else:
                        self._sleep(0.6)
                        ok = self._fill(gs, "input[name=Passwd]", self._pw)
                        self._pw = None          # used once; drop it
                        self._pw_typed = True
                        self.field.emit(self.p.tag, "_pw_used", True)
                        if ok:
                            gs.js("""(()=>{const b=document.querySelector('#passwordNext button, #passwordNext');if(b)b.click()})()""")
                            self._say(3, "run", "Google ne password le liya, Hark par wapas…")
        finally:
            self._pw = None
            gs.close()

    def _fill(self, s, sel, text):
        q = json.dumps(sel)
        for _ in range(30):
            if s.js(f"""(()=>{{const e=document.querySelector({q});if(!e||e.getBoundingClientRect().width==0)return false;e.focus();e.value='';return true}})()"""):
                s.type_text(text)          # typed into this tab's field only
                n = s.js(f"""(()=>{{const e=document.querySelector({q});return e?e.value.length:-1}})()""")
                if n != len(text):          # background tab didn't take the keystrokes: set the field directly
                    s.call("Runtime.callFunctionOn", {
                        "functionDeclaration": "function(v){const e=document.querySelector(" + q + ");"
                        "const set=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;"
                        "e.focus();set.call(e,v);e.dispatchEvent(new Event('input',{bubbles:true}));"
                        "e.dispatchEvent(new Event('change',{bubbles:true}));}",
                        "objectId": s.call("Runtime.evaluate", {"expression": "window"})["result"]["objectId"],
                        "arguments": [{"value": text}]})
                    log(f"setup {self.p.tag}: field set directly (tab in background)")
                return True
            self._sleep(0.7)
        return False

    def _wait_signed_in(self):
        dl = Deadline(self, 1800)
        last = ""
        chk_t = 0.0
        google_seen = False
        verify_t = None          # Google verification ('Action required') on screen since: the timeout is paused
        while not dl.over():
            pages = self.cdp.pages()
            urls = [t.get("url", "") for t in pages]
            google_seen = google_seen or any("accounts.google.com" in u for u in urls)
            # Cent's own 'Sign in to Cent Browser?' dialog blocks the flow after the Google sign-in
            if google_seen or any("hark.com" in u for u in urls):
                if self.cent_popup() == "clicked":
                    self._evidence("cent dialog answered")
                    self._say(3, "run", f"Cent dialog: '{CENT_NO_ACCOUNT}' dabaya, Hark session check…")
                    last = ""
            done = [t for t in pages if self._signed_in(t.get("url", ""))]
            if not done and time.time() - chk_t > 8 and not any("hark.com/verify-age" in u for u in urls):
                # Hark sometimes stays on hark.com/ after the sign-in: its own session answer counts too
                chk_t = time.time()
                for t in pages:
                    if (t.get("url") or "").startswith("https://hark.com") and "verify-age" not in t.get("url", ""):
                        s = self.cdp.session(t)
                        try:
                            if self._hark_session(s).get("user"):
                                done = [t]
                                break
                        finally:
                            s.close()
            if done:
                s = self.cdp.session(done[0])
                try:
                    self._done(s)
                finally:
                    s.close()
                return
            note = ""
            verifying = False
            for t in pages:
                u = t.get("url", "")
                if "accounts.google.com" in u:
                    if self.mode == "auto" and ("consent" in u or "oauth" in u or "signin/oauth" in u):
                        s = self.cdp.session(t)
                        try:
                            r = s.js("""(()=>{const b=[...document.querySelectorAll('button')].find(x=>/^(Continue|Allow)$/i.test(x.innerText.trim()));if(b){b.click();return 1}return 0})()""")
                        finally:
                            s.close()
                        if r:
                            note = "Google consent: Continue"
                    if ("/challenge/" in u and "/challenge/pwd" not in u) or "/signin/rejected" in u or "speedbump" in u:
                        seen = self.__dict__.setdefault("_chal", {})
                        seen[u] = seen.get(u, 0) + 1
                        if seen[u] >= 3:   # only if it stays (~6s), not a passing redirect
                            note = "user:Action required: Google verification Cent window mein complete karein"
                            verifying = True
                    elif "/challenge/pwd" in u and not self._pw and not getattr(self, "_pw_typed", False) and not note:
                        note = "user:Action required: Google password Cent window mein likhein"
                    elif self.mode == "manual" and not note:
                        note = "user:Cent window mein Google sign-in complete karein"
                elif "hark.com/verify-age" in u:
                    self._evidence("verify-age")
                    note = self._birthday(t)
                elif "hark.com/onboarding" in u or "hark.com/welcome" in u:
                    self._evidence("onboarding")
            now = time.time()
            if verifying:
                if verify_t is not None:
                    self.paused += now - verify_t     # waiting for the user is not a timeout
                verify_t = now
            else:
                verify_t = None
            if last.startswith("user:") and not note.startswith("user:") and not any(
                    "/challenge/" in u for u in urls):
                note = note or "Verification ho gayi, setup resume…"
            if note and note != last:
                last = note
                if note.startswith("user:"):
                    self._say(3, "user", note[5:])
                    self._focus()
                else:
                    self._say(3, "run", note)
            self._sleep(2)
        self._say(3, "fail", "30 min mein sign-in mukammal nahi hua")
        raise RuntimeError("sign-in timeout")

    def _birthday(self, t):
        """Hark's age check: fill the batch birthday and press Continue (auto mode only)."""
        if self.mode != "auto" or not self.dob:
            return "user:Hark birthday maang raha hai: Cent window mein bhar dein"
        tries = self.__dict__.setdefault("_bd_tries", [0])
        if tries[0] >= 3:
            return "user:Birthday auto-fill nahi chala: Cent window mein bhar dein"
        y, m, d = self.dob
        s = self.cdp.session(t)
        try:
            r = s.js(BIRTHDAY_JS % json.dumps({"y": str(y), "m": str(m), "d": str(d)}))
        finally:
            s.close()
        if r == "wait":
            return ""
        tries[0] += 1
        log(f"setup {self.p.tag}: birthday fill -> {r}")
        return "Hark birthday (age check) auto-fill, Continue…" if r == "ok" else ""

    def _age_check(self):
        """A NEW Hark account has a session right after the Google sign-in, but Hark first asks its age check
        (hark.com/verify-age). The sign-in is not done until the birthday is in and that page is gone."""
        dl = Deadline(self, 600)
        filled = False
        while True:
            pages = self.cdp.pages()
            age = [t for t in pages if "hark.com/verify-age" in t.get("url", "")]
            if not age:
                return
            if filled and any(self._signed_in(t.get("url", "")) for t in pages):
                for t in age:              # a second tab still showing the old age page: reload it once
                    self.cdp.close(t["id"]) if len(pages) > 1 else None
                return
            self._evidence("verify-age")
            note = self._birthday(age[0])
            if note.startswith("user:"):
                self._say(3, "user", note[5:])
            elif note:
                filled = True
                self._say(3, "run", note)
            if dl.over():
                raise RuntimeError("Hark age check (birthday) complete nahi hua")
            self._sleep(2)

    def _done(self, s):
        """Signed in: Hark's session must answer with a user (not only a signed-in looking URL). With a referral,
        the account must be NEW (made by this signup), else the referral did not apply and the setup says so."""
        self._age_check()
        if not (s.js("location.href") or "").startswith("https://hark.com"):
            s.call("Page.navigate", {"url": "https://hark.com/"})
            self._wait_js(s, "document.readyState==='complete'", 30)
            self._age_check()
        sess = {}
        dl = Deadline(self, 30)
        while not dl.over():
            # the Cent dialog can still be up right after the sign-in
            self.cent_popup()
            sess = self._hark_session(s)
            if sess.get("user"):
                break
            self._sleep(1.5)
        if not sess.get("user"):
            raise RuntimeError("Hark session tayyar nahi (signed-in URL mila lekin session ne user nahi diya)")
        # a NEW account gets Hark's age check only after its session exists (the page redirects there a moment
        # later): signed in = Hark's own chat/home page is reached with no age check left
        dl = Deadline(self, 90)
        while not dl.over():
            self._age_check()
            pages = self.cdp.pages()
            if any(self._signed_in(t.get("url", "")) for t in pages) and \
                    not any("hark.com/verify-age" in t.get("url", "") for t in pages):
                break
            if not any(self._signed_in(t.get("url", "")) or "hark.com/verify-age" in t.get("url", "") for t in pages):
                try:
                    if (s.js("location.href") or "").rstrip("/") == "https://hark.com":
                        s.call("Page.navigate", {"url": "https://hark.com/chat"})
                except (Stop, ConnLost):
                    raise
                except Exception:
                    pass
            self._sleep(2)
        self._age_check()
        em = sess.get("email") or self.email
        created = parse_created(sess.get("created"))
        if self.referral:
            new = created is not None and created >= self.started - 900
            if new:
                self._evidence("account created during this setup")
            log(f"setup {self.p.tag}: Hark account created_at={sess.get('created')!r} setup started "
                f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.started))} -> new={new}, evidence={self.evidence}")
            if self.store:
                self.store.update(self.p.tag, account_created=sess.get("created") or "", account_new=bool(new))
            if not new and created is not None:
                self._say(3, "fail", "Referral apply nahi hua: ye Hark account pehle se bana hua tha (naya signup nahi)")
                raise RuntimeError("Referral apply nahi hua: Hark account pehle se mojood tha "
                                   f"(created {sess.get('created')})")
        if em:
            self.field.emit(self.p.tag, "email", em)
        self._say(3, "ok", f"Hark signed in{(': ' + em) if em else ''}")

