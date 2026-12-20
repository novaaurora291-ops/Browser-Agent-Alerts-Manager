"""v1.0.48: keep periodic background upkeep out of the frames of a Live Multi-View grid scroll.

The Manager runs many timers on the UI thread (window scans, bridge drain, stray-window guard, previews ...). One tick
of 10-30 ms landing inside a scroll is a visible hitch. While the grid is in scroll mode those ticks are held; each one
held runs once, a little apart from the others, right after the grid is still again. Ticks never pile up: a timer that
fired five times during a long drag runs once."""
import time

_busy = False
_since = 0.0
_held = {}            # key -> fn, in the order they were held
MAX_HOLD_S = 10.0     # never hold upkeep longer than this, however long the scroll lasts
GAP_MS = 25           # held ticks run this far apart after the scroll


def busy():
    if _busy and time.time() - _since > MAX_HOLD_S:
        return False
    return _busy


def set_busy(on):
    """True when scrolling starts, False when it ends (then the held ticks run, one after another)."""
    global _busy, _since
    on = bool(on)
    if on == _busy:
        return
    _busy = on
    if on:
        _since = time.time()
        return
    held = list(_held.items())
    _held.clear()
    if not held:
        return
    try:
        from PySide6.QtCore import QTimer
    except Exception:
        return
    for i, (_k, fn) in enumerate(held):
        QTimer.singleShot(GAP_MS * (i + 1), lambda f=fn: _run(f))


def _run(fn):
    if busy():
        return              # scrolling again: the next timer tick does it
    try:
        fn()
    except Exception as e:
        try:
            from .config import log
            log(f"frame guard: held tick failed: {e}")
        except Exception:
            pass


def later(fn, key=None):
    """Wrap a periodic timer's slot: runs at once normally, is held (once) while the grid scrolls."""
    k = key or getattr(fn, "__qualname__", None) or repr(fn)

    def tick(*a):
        if busy():
            _held[k] = fn
            return
        return fn(*a)
    tick.frame_guarded = True
    return tick
