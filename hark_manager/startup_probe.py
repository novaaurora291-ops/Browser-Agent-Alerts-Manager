"""Startup self-test probe (v1.0.28). Does nothing unless HBM_SELFTEST_OUT names a folder (isolated test runs only).

When on it records, as JSON in that folder (startup.json): when the splash appeared, each startup step's start / end,
the gaps between 10 ms UI-thread ticks (a gap > 200 ms = the UI froze for that long) with the step running, and when
the main window was shown. It also saves PNGs: the splash mid-load (splash_midload.png), the error card when a step
fails, the ready main window, and with HBM_SELFTEST_QR=1 the Phone Link QR dialog once the tunnel link is live.

  HBM_SELFTEST_GRAB_AT=<status line>   splash picture at that step (default 'Loading profiles…')
  HBM_SELFTEST_FAIL_AT=<status line>   that step fails once (error card test); HBM_SELFTEST_RETRY_MS=<ms> presses Retry
  HBM_SELFTEST_QR=1, HBM_SELFTEST_QR_WAIT=<s>   QR dialog picture (waits for the trycloudflare link)
  HBM_SELFTEST_QUIT_MS=<ms>            quits the Manager that long after it is ready (after the QR picture)
  HBM_SELFTEST_WATCH=1                 v1.0.29: Phone Link + update state changes -> states.jsonl, and pictures of
                                       Settings > Phone Link (live / each error) and of the update notice / Updates section
  HBM_SELFTEST_CLICK_QUICK=1           v1.0.29: on a fixed-link error, press "Use Quick link instead" once"""
import json
import os
import time

OUT = os.environ.get("HBM_SELFTEST_OUT", "").strip()
ON = bool(OUT)
_t0 = time.perf_counter()
_d = {"marks": [], "steps": [], "gaps": [], "files": {}}
_cur = {"step": "before splash"}
_failed = set()
_keep = []


def _ms():
    return round((time.perf_counter() - _t0) * 1000, 1)


def begin(t0):
    global _t0
    if not ON:
        return
    _t0 = t0
    os.makedirs(OUT, exist_ok=True)
    try:
        import psutil
        _d["python_start_after_process_ms"] = round((time.time() - psutil.Process().create_time()) * 1000 - _ms())
    except Exception:
        pass


def mark(name):
    if ON:
        _d["marks"].append([name, _ms()])
        _save()


def step(text, fn):
    if not ON:
        return
    _cur["step"] = text
    _d["steps"].append({"step": text, "start": _ms()})
    if text == os.environ.get("HBM_SELFTEST_GRAB_AT", "Loading profiles…") and "splash_midload" not in _d["files"]:
        from PySide6.QtWidgets import QApplication
        for w in QApplication.topLevelWidgets():
            if w.objectName() == "hbmSplash" and w.isVisible():
                _grab(w, "splash_midload")
    if text == os.environ.get("HBM_SELFTEST_FAIL_AT") and text not in _failed:
        _failed.add(text)
        _orig = fn

        def boom():
            raise RuntimeError("selftest: injected failure")
        # the runner calls the function it holds; swap it for this one try only
        _swap_once(text, _orig, boom)


def _swap_once(text, orig, boom):
    from PySide6.QtWidgets import QApplication
    st = next((o for o in _keep if hasattr(o, "queue")), None)
    if st and st.queue and st.queue[0][0] == text:
        lbl, _f, th = st.queue[0]
        st.queue[0] = (lbl, boom, th)

        def restore():
            if st.queue and st.queue[0][0] == text:
                st.queue[0] = (lbl, orig, th)
        _cur["restore"] = restore


def step_end(text):
    if ON:
        for s in reversed(_d["steps"]):
            if s["step"] == text and "end" not in s:
                s["end"] = _ms()
                s["ms"] = round(s["end"] - s["start"], 1)
                break


def watch_gui(startup):
    if not ON:
        return
    from PySide6.QtCore import QTimer
    _keep.append(startup)
    last = [time.perf_counter()]

    def tick():
        n = time.perf_counter()
        g = (n - last[0]) * 1000
        last[0] = n
        if g > 30:
            _d["gaps"].append([round(g, 1), _ms(), _cur["step"]])
    t = QTimer()
    t.setInterval(10)
    t.timeout.connect(tick)
    t.start()
    _keep.append(t)
    _d["gap_timer"] = t


def error_shown(splash):
    if not ON:
        return
    _d["error_card"] = {"visible": splash.isVisible(), "retry_visible": splash.b_retry.isVisible(),
                        "quit_visible": splash.b_quit.isVisible(), "text": splash.err.text()}
    _grab(splash, "splash_error")
    r = _cur.pop("restore", None)
    if r:
        r()
    ms = os.environ.get("HBM_SELFTEST_RETRY_MS")
    if ms:
        from PySide6.QtCore import QTimer
        QTimer.singleShot(int(ms), splash.b_retry.click)


def _watch(win, ctl):
    """v1.0.29 self-test: every state change of Phone Link / the update, with pictures of what the PC shows."""
    from PySide6.QtCore import QTimer
    st = {"last": None, "shots": set(), "quick": False}
    path = os.path.join(OUT, "states.jsonl")

    def card(attr):
        w = getattr(getattr(win, "settings", None), attr, None)
        return w.parentWidget() if w is not None else None

    def shoot(name, attr):
        try:
            win.go(2)
        except Exception:
            pass

        def g():
            c = card(attr)
            if c is not None:
                _grab(c, "pc_" + name)
            if getattr(win, "side", None) is not None:
                _grab(win.side, "pc_side_" + name)
            _save()
        QTimer.singleShot(400, g)

    def tick():
        rec = {}
        try:
            ph = getattr(ctl, "phone", None)
            if ph is not None:
                rec["phone"] = {"state": ph.state, "kind": getattr(ph, "error_kind", ""), "error": ph.error, "url": ph.url,
                                "warn": getattr(ph, "warn", ""), "link": getattr(ph, "link", ""), "type": ph.link_type()}
            up = getattr(ctl, "updates", None)
            if up is not None:
                i = up.info()
                rec["update"] = {k: i.get(k) for k in ("current", "latest", "available", "state", "step", "msg", "check_error",
                                                       "mode", "steps")}
            b = getattr(win, "upd_btn", None)
            rec["notice"] = b.text() if b is not None and not b.isHidden() else ""
        except Exception as e:
            rec["err"] = repr(e)
        if rec != st["last"]:
            st["last"] = rec
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(dict(rec, ms=_ms(), t=time.time()), ensure_ascii=False) + "\n")
            p = rec.get("phone") or {}
            if p.get("state") in ("live", "error"):
                key = "phone_" + p["state"] + ("_" + p["kind"] if p.get("kind") else "") + "_" + (p.get("link") or "")
                if key not in st["shots"]:
                    st["shots"].add(key)
                    shoot(key, "phone_sec")
                if (p.get("state") == "error" and os.environ.get("HBM_SELFTEST_CLICK_QUICK") == "1" and not st["quick"]
                        and p.get("type") == "ngrok"):
                    st["quick"] = True

                    def click():
                        sec = getattr(getattr(win, "settings", None), "phone_sec", None)
                        if sec is not None and not sec.b_quick.isHidden():
                            mark("selftest: Use Quick link instead pressed")
                            sec.b_quick.click()
                        else:
                            mark("selftest: Use Quick link instead NOT visible")
                    QTimer.singleShot(1500, click)
            u = rec.get("update") or {}
            uk = u.get("state") if u.get("state") not in (None, "idle") else ("available" if u.get("available") else "")
            if uk and "update_" + uk not in st["shots"]:
                st["shots"].add("update_" + uk)
                shoot("update_" + uk, "update_sec")
        QTimer.singleShot(400, tick)
    tick()


def ready(win, ctl, splash):
    if not ON:
        return
    from PySide6.QtCore import QTimer
    if os.environ.get("HBM_SELFTEST_WATCH") == "1":
        _watch(win, ctl)
    _d["ready_ms"] = _ms()
    _d["main_visible"] = bool(win.isVisible())
    _d["splash_visible_after_ready"] = bool(splash.isVisible()) if splash is not None else False
    _d["opacity"] = win.windowOpacity()
    _save()

    def stop_gaps():
        t = _d.pop("gap_timer", None)
        if t:
            t.stop()
        _d["max_gap_ms"] = max([g[0] for g in _d["gaps"]] or [0])
        if win.isVisible():
            _grab(win, "main_ready")
        _save()
    QTimer.singleShot(2000, stop_gaps)
    if os.environ.get("HBM_SELFTEST_QR") == "1":
        until = time.time() + float(os.environ.get("HBM_SELFTEST_QR_WAIT", "90"))

        def qr():
            ph = getattr(ctl, "phone", None)
            if ph is None or not ph.url:
                if time.time() < until:
                    return QTimer.singleShot(500, qr)
                _d["qr"] = {"error": f"no tunnel link (state {getattr(ph, 'state', None)}, {getattr(ph, 'error', '')})"}
                return _after_qr(win)
            from .ui.phone_ui import QrDialog
            dlg = QrDialog(ph, win)
            _keep.append(dlg)
            dlg.show()

            def shot():
                pm = dlg.qr.pixmap()
                _d["qr"] = {"url": ph.url, "has_pixmap": bool(pm is not None and not pm.isNull()),
                            "label_text": dlg.qr.text()}
                _grab(dlg, "qr_dialog")
                if pm is not None and not pm.isNull():
                    p = os.path.join(OUT, "qr_only.png")
                    pm.save(p)
                    _d["files"]["qr_only"] = p
                _save()
                _after_qr(win)
            QTimer.singleShot(1200, shot)
        QTimer.singleShot(2500, qr)
    else:
        _after_qr(win)


def _after_qr(win):
    from PySide6.QtCore import QTimer
    ms = os.environ.get("HBM_SELFTEST_QUIT_MS")
    if ms:
        QTimer.singleShot(int(ms), lambda: (mark("selftest quit"), win.quit()))


def end():
    if ON:
        _d["exit_ms"] = _ms()
        _save()


def _grab(w, name):
    try:
        p = os.path.join(OUT, name + ".png")
        w.grab().save(p)
        _d["files"][name] = p
    except Exception as e:
        _d["files"][name] = f"grab failed: {e!r}"


def _save():
    try:
        d = {k: v for k, v in _d.items() if k != "gap_timer"}
        with open(os.path.join(OUT, "startup.json"), "w", encoding="utf-8") as f:
            json.dump(d, f, indent=1, ensure_ascii=False)
    except Exception:
        pass
