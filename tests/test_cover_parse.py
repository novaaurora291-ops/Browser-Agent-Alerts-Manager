"""Get Cover parsing + file-URL allowlist on REAL Hark replies (v1.0.32 fix). Pure: no Qt, no browser, no Hark send.
The two reply texts are what content.js read from Hark's real Get Cover replies (2026-12-14 e2e, fixtures in
tests/fixtures/cover_real_*.json; tests/content_cover_real.test.js checks content.js gives exactly these texts).
Run:  python tests/test_cover_parse.py [code_root]"""
import os, sys
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from hark_manager import cover as C

res = []
def check(n, ok, ev=""):
    res.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {n} :: {str(ev)[:400]}", flush=True)

U = "https://hark.com/api/files/6359ccf8-a6e4-44e4-a54a-b3d0079bc473/artifact?key=sessions%2F6359ccf8-a6e4-44e4-a54a-b3d0079bc473%2Fuploads%2Fa8f3d99e-5f6%2FCover.png"
REAL_T1 = ("Hark Setup aur Upload Testing. Maqsad: Hark ko roz marra zindagi aasaan banane ke liye set up karna. Abhi phone se voice "
           "notes aur photos ki testing chal rahi hai. Current UI unavailable.\n\nCover")
REAL_T2 = ("Hark Setup aur Upload Testing\nMaqsad: Hark ko roz marra zindagi aasaan banane ke liye set up karna.\n"
           "Abhi: phone se voice notes aur photos ki testing chal rahi hai.\nCurrent UI unavailable\n\nCover")
TITLE = "Hark Setup aur Upload Testing"
L1 = "Hark ko roz marra zindagi aasaan banane ke liye set up karna."

r = C.parse_cover_text(REAL_T1)
check("real reply T1 (all inline in one paragraph): title = text before the first '.'", r["title"] == TITLE, r)
check("real reply T1: line 1 = maqsad (label removed)", r["lines"][0] == L1, r["lines"])
check("real reply T1: line 2 = abhi kaam", r["lines"][1] == "Abhi phone se voice notes aur photos ki testing chal rahi hai.", r["lines"])
check("real reply T1: 'Current UI unavailable' recognized and not in the lines", r["ui_unavailable"] and not any("unavailable" in x.lower() for x in r["lines"]), r)
r = C.parse_cover_text(REAL_T2)
check("real reply T2 (title on its own line): title + maqsad + abhi + unavailable",
      r == {"title": TITLE, "lines": [L1, "phone se voice notes aur photos ki testing chal rahi hai."], "ui_unavailable": True}, r)

inline = [
    ("YouTube Workflow: Videos ki production ek jagah. Abhi: tabs fix ho rahe hain.", "YouTube Workflow",
     ["Videos ki production ek jagah.", "tabs fix ho rahe hain."], False),
    ("Hark Setup. Maqsad: setup karna. Phir test karna. Abhi: voice notes test. Current UI: unavailable", "Hark Setup",
     ["setup karna. Phir test karna.", "voice notes test."], True),
    ("Phone Link. Maqsad: phone se PC control. Abhi QR pairing par kaam. Current UI screenshot unavailable.", "Phone Link",
     ["phone se PC control.", "Abhi QR pairing par kaam."], True),
    # head longer than 6 words: no title from the text (the Manager then uses the chat title), lines still split
    ("Ek bohat lamba title jo chhe lafzon se zyada hai yahan. Maqsad: a b c. Abhi kuch kaam chal raha.", "",
     ["a b c.", "Abhi kuch kaam chal raha."], False),
]
for i, (t, ti, ls, un) in enumerate(inline):
    r = C.parse_cover_text(t)
    check(f"inline variant {i + 1}", r["title"] == ti and r["lines"] == ls and r["ui_unavailable"] == un, r)

old = [   # the separate-line formats from test_cover.py keep working
    ("**Title:** YouTube Workflow\n\nPehli line: Videos ki production, review aur uploads ek jagah manage hote hain.\nDoosri line: Tabs chal rahe hain. Agla faisla channels jorne ka hai.",
     "YouTube Workflow", ["Videos ki production, review aur uploads ek jagah manage hote hain.", "Tabs chal rahe hain. Agla faisla channels jorne ka hai."], False),
    ("Yeh raha cover:\n\n# Hark Phone Link\n\nPhone se PC ke Hark profiles control karna.\nAbhi QR pairing aur live view par kaam chal raha hai.\n\n`Current UI unavailable`",
     "Hark Phone Link", ["Phone se PC ke Hark profiles control karna.", "Abhi QR pairing aur live view par kaam chal raha hai."], True),
    ("Short title: The Listening Line\n1. Maqsad: Radio show ke episodes record aur publish karna.\n2. Abhi: Episode 4 ki editing chal rahi hai.\nCover\ncover.png\nCurrent UI unavailable.",
     "The Listening Line", ["Radio show ke episodes record aur publish karna.", "Episode 4 ki editing chal rahi hai."], True),
    ("Title: YouTube Workflow v2\nNaya maqsad: videos ka pura workflow ek jagah.\nAbhi: review queue ka design.",
     "YouTube Workflow v2", ["Naya maqsad: videos ka pura workflow ek jagah.", "review queue ka design."], False),
]
for i, (t, ti, ls, un) in enumerate(old):
    r = C.parse_cover_text(t)
    check(f"separate-line format {i + 1} unchanged", r["title"] == ti and r["lines"] == ls and r["ui_unavailable"] == un, r)

allowed = [U, "https://hark.com/api/files/c0ffee00-0000-4000-8000-000000000001/00000001-aaaa-4bbb-8ccc-000000000001", "https://hark.com/api/files/a/1"]
refused = ["http://hark.com/api/files/a/1", "https://evil.com/api/files/a/1", "https://hark.com.evil.com/api/files/a/1",
           "https://auth.hark.com/api/files/a/1", "https://hark.com:444/api/files/a/1", "https://u@hark.com/api/files/a/1",
           U.replace("/artifact?", "/other?"), U + "&x=1", U + "#f", "https://hark.com/api/files/not-a-uuid/artifact?key=a",
           U.replace("key=", "key=..%2F"), "https://hark.com/api/files/a/../../x", "https://hark.com/api/billing/summary",
           "https://hark.com/api/files/6359ccf8-a6e4-44e4-a54a-b3d0079bc473/artifact?key=", "https://hark.com/api/files/a/1?x=1"]
check("allowlist accepts the real artifact URL + plain /api/files/<a>/<b>", all(C.file_url_allowed(x) for x in allowed), [C.file_url_allowed(x) for x in allowed])
bad = [x for x in refused if C.file_url_allowed(x)]
check("allowlist refuses other schemes / hosts / ports / paths / extra params / traversal", not bad, bad)
pk = C.pick_images([{"name": "Cover.png", "src": U, "w": 0, "h": 0}])
check("pick_images takes the real Cover.png artifact link (size not loaded yet: 0x0)", (pk["cover"] or {}).get("src") == U and pk["ui"] is None, pk)
pk = C.pick_images([{"name": "Cover.png", "src": U.replace("https://hark.com", "https://evil.com"), "w": 2544, "h": 416}])
check("pick_images ignores a foreign-host Cover.png", pk["cover"] is None, pk)

n_ok = sum(res); n_fail = len(res) - n_ok
print(f"SUMMARY test_cover_parse PASS={n_ok} FAIL={n_fail}", flush=True)
sys.exit(1 if n_fail else 0)
