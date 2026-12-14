"""Test window for phone_screens_e2e.py (never the user's work): a borderless, topmost Tk window at a known spot that
records every click / right click / wheel / key it gets in PHYSICAL screen pixels, plus the text typed into its entry.
usage: python phone_target_window.py <state.json> <x> <y> <w> <h>
Animation (a moving box, ~15 fps) runs while <state.json>.anim exists."""
import ctypes
import json
import os
import sys
import time

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)        # per-monitor: Tk reports physical pixels
except Exception:
    pass
import tkinter as tk   # noqa: E402

OUT = sys.argv[1]
X, Y, W, H = map(int, sys.argv[2:6])
TARGETS = [(0.25, 0.30), (0.72, 0.58), (0.50, 0.15)]
ev = []
root = tk.Tk()
root.overrideredirect(True)
root.geometry(f"{W}x{H}+{X}+{Y}")
root.attributes("-topmost", True)
c = tk.Canvas(root, width=W, height=H, bg="#ffffff", highlightthickness=0)
c.pack()
c.create_rectangle(0, 0, W - 1, H - 1, outline="#9ad21c", width=6)
c.create_text(W // 2, 34, text="HBM phone e2e test window", font=("Segoe UI", 22, "bold"), fill="#111418")
for fx, fy in TARGETS:
    cx, cy = int(fx * W), int(fy * H)
    c.create_oval(cx - 22, cy - 22, cx + 22, cy + 22, outline="#ef4444", width=4)
    c.create_line(cx - 30, cy, cx + 30, cy, fill="#ef4444", width=2)
    c.create_line(cx, cy - 30, cx, cy + 30, fill="#ef4444", width=2)
box = c.create_rectangle(20, H - 170, 120, H - 110, fill="#3b82f6", outline="")
entry = tk.Entry(root, font=("Segoe UI", 20))
entry.place(x=40, y=H - 80, width=W - 80, height=50)


def rec(kind, e, **kw):
    ev.append(dict({"kind": kind, "x": e.x_root, "y": e.y_root, "t": time.time()}, **kw))


c.bind("<Button-1>", lambda e: rec("click", e))
c.bind("<Double-Button-1>", lambda e: rec("dblclick", e))
c.bind("<Button-3>", lambda e: rec("rclick", e))
c.bind("<MouseWheel>", lambda e: rec("wheel", e, delta=e.delta))
entry.bind("<Button-1>", lambda e: rec("entry_click", e))
root.bind_all("<Key>", lambda e: ev.append({"kind": "key", "keysym": e.keysym, "t": time.time()}))
pos = [20]


def tick():
    if os.path.exists(OUT + ".anim"):
        pos[0] = (pos[0] + 18) % (W - 140)
        c.coords(box, 20 + pos[0], H - 170, 120 + pos[0], H - 110)
    root.after(66, tick)


def dump():
    st = {"hwnd": int(root.wm_frame(), 16), "rect": [root.winfo_rootx(), root.winfo_rooty(), root.winfo_width(), root.winfo_height()],
          "targets": [[X + int(fx * W), Y + int(fy * H)] for fx, fy in TARGETS], "events": ev, "entry": entry.get(),
          "focus": str(root.focus_get() or ""), "t": time.time()}
    try:
        tmp = OUT + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f)
        os.replace(tmp, OUT)                 # the harness may be reading it this very moment (Windows lock): next tick
    except OSError:
        pass
    root.after(100, dump)


root.after(66, tick)
root.after(100, dump)
root.mainloop()
