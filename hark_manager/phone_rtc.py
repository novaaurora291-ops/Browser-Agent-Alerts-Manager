"""Phone Link video over WebRTC (v1.0.32-phone): peer to peer from this PC to the phone with aiortc.

Only the login and the offer / answer go through the phone link (ngrok / Cloudflare): POST /api/rtc/offer (PIN
session required) carries the phone's SDP offer, this hub answers with its own SDP (ICE candidates included, gathered
with Google's public STUN server), and the video then flows directly between the phone and this PC (UDP). When no
direct path can be found (strict NAT / firewall) the phone falls back to JPEG pictures over the link after ~8 s.

  ScreenTrack   a VideoStreamTrack fed by a grab() callable (a monitor via mss, or a Multi-View tile's picture),
                at most fps pictures / s, changed pictures only (FrameDiff; one keep-alive picture every 2 s)
  RtcHub        the asyncio loop on its own thread, the peer connections (at most MAX_PCS), the data meter (bytes
                sent read from each connection's RTCP stats every 2 s)

aiortc / av are optional imports: without them available() is False and the phone uses the JPEG path."""
import asyncio
import fractions
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .phone_screens import FrameDiff, KEEPALIVE_S

STUN = "stun:stun.l.google.com:19302"
MAX_PCS = 4
BITRATE = {"low": (120_000, 350_000, 700_000), "medium": (250_000, 800_000, 1_600_000),
           "high": (400_000, 1_500_000, 3_000_000)}      # (min, start, max) bits / s for the VP8 / H.264 encoder


def available():
    try:
        import aiortc  # noqa: F401
        import av  # noqa: F401
        return True
    except Exception:
        return False


def _even(im):
    w, h = im.width & ~1, im.height & ~1
    return im if (w, h) == im.size else im.crop((0, 0, w, h))


def set_bitrate(qname):
    """aiortc's encoders read their bitrate limits from module constants: set them for the asked quality."""
    lo, start, hi = BITRATE.get(qname, BITRATE["medium"])
    for mod in ("aiortc.codecs.vpx", "aiortc.codecs.h264"):
        try:
            import importlib
            m = importlib.import_module(mod)
            m.MIN_BITRATE, m.DEFAULT_BITRATE, m.MAX_BITRATE = lo, start, hi
        except Exception:
            pass


def make_track_class():
    import av
    from aiortc import VideoStreamTrack
    from aiortc.mediastreams import MediaStreamError

    class ScreenTrack(VideoStreamTrack):
        kind = "video"

        def __init__(self, grab, fps, keepalive=KEEPALIVE_S):
            super().__init__()
            self.grab, self.fps = grab, max(0.5, min(15.0, float(fps)))
            self.diff = FrameDiff(keepalive=keepalive)
            self.pool = ThreadPoolExecutor(1, thread_name_prefix="phone-rtc-grab")
            self.t0 = time.time()
            self.next_t = 0.0
            self.sent = 0
            self.sent_t = []
            self.err = ""

        async def recv(self):
            loop = asyncio.get_running_loop()
            while True:
                if self.readyState != "live":
                    raise MediaStreamError
                wait = self.next_t - time.time()
                if wait > 0:
                    await asyncio.sleep(wait)
                self.next_t = max(self.next_t + 1.0 / self.fps, time.time())
                try:
                    im = await loop.run_in_executor(self.pool, self.grab)
                    self.err = ""
                except Exception as e:
                    self.err = repr(e)[:160]
                    im = None
                if im is None:
                    await asyncio.sleep(0.25)
                    continue
                if not self.diff.changed(im):
                    continue
                frame = av.VideoFrame.from_image(_even(im.convert("RGB")))
                frame.pts = int((time.time() - self.t0) * 90000)
                frame.time_base = fractions.Fraction(1, 90000)
                self.sent += 1
                now = time.time()
                self.sent_t = [t for t in self.sent_t if now - t < 5] + [now]
                return frame

        def stop(self):
            super().stop()
            self.pool.shutdown(wait=False)

    return ScreenTrack


class RtcHub:
    """make_grab(src: dict, qname, fps) -> grab() callable returning a PIL image (or None); raises ValueError for an
    unknown source. meter: phone_screens.DataMeter (or None)."""

    def __init__(self, make_grab, meter=None, log=lambda *_: None, stun=STUN):
        self.make_grab, self.meter, self.log, self.stun = make_grab, meter, log, stun
        self.loop = None
        self.thread = None
        self.pcs = {}          # id -> {"pc", "track", "src", "t0", "bytes", "state"}
        self.lock = threading.Lock()
        self.Track = None

    # ---- loop thread ----
    def _ensure(self):
        with self.lock:
            if self.loop is not None:
                return
            ready = threading.Event()

            def run():
                self.loop = asyncio.new_event_loop()
                asyncio.set_event_loop(self.loop)
                ready.set()
                self.loop.create_task(self._stats_loop())
                self.loop.run_forever()
            self.thread = threading.Thread(target=run, daemon=True, name="phone-rtc")
            self.thread.start()
            ready.wait(5)

    def _run(self, coro, timeout):
        self._ensure()
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    # ---- API (HTTP threads) ----
    def offer(self, sdp, typ, src, fps=5, qname="medium", timeout=20):
        if not available():
            return {"ok": False, "err": "WebRTC is not installed on the PC (pip install aiortc)"}
        if typ != "offer" or not isinstance(sdp, str) or not sdp.startswith("v=0") or len(sdp) > 20000:
            return {"ok": False, "err": "bad offer"}
        grab = self.make_grab(src, qname, fps)        # ValueError: unknown source (answered 400 by the server)
        return self._run(self._offer(sdp, grab, src, fps, qname), timeout)

    def close(self, pid):
        if self.loop is None:
            return {"ok": True}
        try:
            self._run(self._close(pid), 5)
        except Exception:
            pass
        return {"ok": True}

    def info(self):
        out = {}
        now = time.time()
        for pid, r in list(self.pcs.items()):
            tr = r["track"]
            fps = len([t for t in tr.sent_t if now - t < 5]) / 5.0
            out[pid] = {"state": r["state"], "src": r["src"], "frames": tr.sent, "fps": round(fps, 2),
                        "skipped": tr.diff.skipped, "bytes": r["bytes"], "age": round(now - r["t0"], 1), "err": tr.err}
        return out

    def stop(self):
        if self.loop is None:
            return
        try:
            self._run(self._close_all(), 5)
        except Exception:
            pass
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.loop = None

    # ---- coroutines (loop thread) ----
    async def _offer(self, sdp, grab, src, fps, qname):
        from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription
        if self.Track is None:
            self.Track = make_track_class()
        set_bitrate(qname)
        while len(self.pcs) >= MAX_PCS:              # the oldest connection makes room
            await self._close(min(self.pcs, key=lambda k: self.pcs[k]["t0"]))
        pc = RTCPeerConnection(RTCConfiguration(iceServers=[RTCIceServer(urls=self.stun)] if self.stun else []))
        pid = secrets.token_hex(6)
        track = self.Track(grab, fps)
        rec = {"pc": pc, "track": track, "src": src, "t0": time.time(), "bytes": 0, "state": "new"}
        self.pcs[pid] = rec

        @pc.on("connectionstatechange")
        async def _st():
            rec["state"] = pc.connectionState
            self.log(f"phone link: webrtc {pid} {pc.connectionState}")
            if pc.connectionState in ("failed", "closed"):
                await self._close(pid)

        await pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type="offer"))
        pc.addTrack(track)
        ans = await pc.createAnswer()
        await pc.setLocalDescription(ans)           # aiortc gathers every candidate here (host + STUN)
        self.log(f"phone link: webrtc {pid} answer for {src} at {fps} fps, {qname}")
        return {"ok": True, "pc": pid, "sdp": pc.localDescription.sdp, "type": pc.localDescription.type}

    async def _close(self, pid):
        r = self.pcs.pop(pid, None)
        if not r:
            return
        await self._count(r)
        try:
            r["track"].stop()
        except Exception:
            pass
        try:
            await r["pc"].close()
        except Exception:
            pass

    async def _close_all(self):
        for pid in list(self.pcs):
            await self._close(pid)
        if self.meter:
            self.meter.flush()
        me = asyncio.current_task()
        for t in asyncio.all_tasks():
            if t is not me:
                t.cancel()

    async def _count(self, r):
        try:
            st = await r["pc"].getStats()
        except Exception:
            return
        total = 0
        for s in st.values():
            if getattr(s, "type", "") == "outbound-rtp":
                total += int(getattr(s, "bytesSent", 0) or 0)
        d = total - r["bytes"]
        if d > 0:
            r["bytes"] = total
            if self.meter:
                self.meter.add(d, "webrtc")

    async def _stats_loop(self):
        while True:
            await asyncio.sleep(2.0)
            for r in list(self.pcs.values()):
                await self._count(r)
