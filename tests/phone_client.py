"""The 'phone' for phone_link_e2e.py: headless Chromium (Playwright) emulating a Pixel 7, mic permission granted, fake
microphone = a spoken WAV. Talks to the Manager only through the public trycloudflare URL, like a real phone.
Each step writes <out>/hs/<step>.req and waits for the harness's <step>.ack.
usage: python phone_client.py <url> <pin> <out_dir> <wav> <tile_a> <tile_b>"""
import hashlib, io, json, os, sys, time
from playwright.sync_api import sync_playwright

URL, PIN, OUT, WAV, TA, TB = sys.argv[1:7]
HS = os.path.join(OUT, "hs")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def req(name, obj, wait_s=600):
    tmp = os.path.join(HS, name + ".req.tmp")
    json.dump(obj, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
    os.replace(tmp, os.path.join(HS, name + ".req"))
    log("req", name, json.dumps(obj, ensure_ascii=False)[:300])
    t = time.time() + wait_s
    p = os.path.join(HS, name + ".ack")
    while time.time() < t:
        if os.path.exists(p):
            time.sleep(0.1)
            return json.load(open(p, encoding="utf-8"))
        time.sleep(0.2)
    raise RuntimeError("no ack for " + name)


def text(page, sel):
    try:
        return page.locator(sel).inner_text(timeout=2000)
    except Exception:
        return ""


def wait_msg(page, pattern, s):
    import re
    t = time.time() + s
    m = ""
    while time.time() < t:
        m = text(page, "#msg")
        if re.search(pattern, m):
            return m
        time.sleep(0.3)
    return m


def voice_step(page):
    req("voice_ready", {})
    uploads = []
    page.on("request", lambda r: uploads.append(r.url) if "/api/voice/upload" in r.url else None)
    bb = page.locator("#mic").bounding_box()
    x, y = bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.wait_for_timeout(600)
    rec_txt = text(page, "#micT")
    page.wait_for_timeout(4500)
    page.mouse.up()
    page.wait_for_function("() => document.getElementById('draft').textContent.length > 0", timeout=15000)
    draft = text(page, "#draft")
    page.click("#play")
    page.wait_for_timeout(1200)
    played = page.evaluate("() => typeof player !== 'undefined' && !!player && (player.currentTime > 0.2 || !player.paused)")
    page.wait_for_timeout(500)
    page.click("#send")
    try:
        page.click("#send", timeout=1500)
    except Exception:
        pass
    msg = wait_msg(page, "Sent ✓|Not sent|failed|message box", 240)
    vid = page.evaluate("() => S.draft && S.draft.vid")
    page.wait_for_timeout(800)
    page.screenshot(path=os.path.join(OUT, "phone_03_sent.png"))
    req("voice_sent", {"msg": msg, "rec_txt": rec_txt, "draft": draft, "played": played, "vid": vid, "uploads": len(uploads),
                       "mime": page.evaluate("() => S.draft && S.draft.blob.type"), "bytes": page.evaluate("() => S.draft && S.draft.blob.size")})
    again = page.evaluate("""async (vid)=>{const b=S.draft.blob;
      const r=await fetch('/api/voice/upload?vid='+vid,{method:'POST',headers:{'X-HBM-Phone':'1','Content-Type':b.type},body:b}); return r.json();}""", vid)
    req("voice_again", again)


with sync_playwright() as p:
    dev = dict(p.devices["Pixel 7"])
    br = p.chromium.launch(headless=True, args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                                                 f"--use-file-for-fake-audio-capture={WAV}", "--autoplay-policy=no-user-gesture-required"])
    ctx = br.new_context(**dev, permissions=["microphone"], locale="en-US")
    page = ctx.new_page()
    page.on("console", lambda m: log("console", m.type, m.text[:200]))
    page.goto(URL + "/", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_selector("#login:not([hidden])", timeout=30000)
    page.screenshot(path=os.path.join(OUT, "phone_01_login.png"))
    login_txt = text(page, "#login")
    wrong = "000000" if PIN != "000000" else "111111"
    page.fill("#pin", wrong)
    page.wait_for_timeout(1500)
    wrong_msg = text(page, "#loginMsg")
    page.fill("#pin", "")
    page.fill("#pin", PIN)
    page.wait_for_selector("#app:not([hidden])", timeout=20000)
    page.wait_for_function("() => document.querySelectorAll('#tiles .tile').length > 0", timeout=20000)
    tiles = page.evaluate("() => fetch('/api/tiles',{headers:{'X-HBM-Phone':'1'}}).then(r=>r.json())")
    dom = page.evaluate("() => [...document.querySelectorAll('#tiles .tile')].map(b=>({id:b.dataset.id, name:b.querySelector('.nm').textContent, pill:b.querySelector('.pill').textContent, bg:getComputedStyle(b.querySelector('.pill')).backgroundColor}))")
    req("tiles", {"wrong_msg": wrong_msg, "login_has_pin_text": "PIN" in login_txt, "app": True, "tiles": tiles.get("tiles"), "dom": dom, "mv_open": tiles.get("mv_open")})

    # ---- live frames of tile A ----
    page.click(f"#tiles .tile[data-id='{TA}']")
    t_open = time.time()
    page.wait_for_function("() => document.getElementById('ph').hidden === true", timeout=20000)
    first_pic_s = round(time.time() - t_open, 2)
    LIVE = "() => { const V = window.__hbm.views.tile; return {mode: V.mode, frames: V.frames, ph: !document.getElementById('ph').hidden, text: document.getElementById('ph').innerText, vid: !document.getElementById('vidT').hidden, img: !document.getElementById('frame').hidden}; }"
    live0 = page.evaluate(LIVE)
    FR = """async (t)=>{const r=await fetch('/api/frame?tile='+t+'&x='+Date.now(),{headers:{'X-HBM-Phone':'1'}}); const ty=r.headers.get('Content-Type');
      const at=+r.headers.get('X-HBM-Frame-At'); const b=new Uint8Array(await r.arrayBuffer()); let w=0;
      if(ty==='image/jpeg'){const bm=await createImageBitmap(new Blob([b],{type:ty})); w=bm.width;}
      let h=0; for(let i=0;i<b.length;i+=7) h=(h*31+b[i])>>>0; return {type:ty, at, n:b.length, w, h};}"""
    frames = []
    for i in range(3):
        frames.append(page.evaluate(FR, TA)); page.wait_for_timeout(1300)
    req("frame_change", {})
    page.wait_for_timeout(1600)
    for i in range(3):
        frames.append(page.evaluate(FR, TA)); page.wait_for_timeout(1300)
    changed = len({f["h"] for f in frames[:3]} & {f["h"] for f in frames[3:]}) == 0 or frames[2]["h"] != frames[-1]["h"]
    page.screenshot(path=os.path.join(OUT, "phone_02_live.png"))
    live1 = page.evaluate(LIVE)
    req("frames", {"frames": frames, "changed": changed, "md5s": [f["h"] for f in frames], "first_pic_s": first_pic_s, "live0": live0, "live1": live1})

    # ---- hidden tile placeholder ----
    # v1.0.34: a hidden / minimized tile keeps its picture (bridge screencast, else the last picture): no lasting
    # placeholder, and the picture keeps coming (frames counted by the page's own viewer)
    req("hide1", {})
    f0 = page.evaluate(LIVE)["frames"]
    page.wait_for_timeout(4500)
    h1 = page.evaluate(LIVE); h1["new_frames"] = h1["frames"] - f0
    page.screenshot(path=os.path.join(OUT, "phone_04_hidden.png"))
    req("hide1_seen", h1)
    f0 = page.evaluate(LIVE)["frames"]
    page.wait_for_timeout(4500)
    h2 = page.evaluate(LIVE); h2["new_frames"] = h2["frames"] - f0
    req("hide2_seen", h2)
    page.wait_for_timeout(4000)
    req("back_seen", page.evaluate(LIVE))

    # ---- Focus + Usage check ----
    page.click("#focus")
    req("focus", {"msg": wait_msg(page, "focused|failed|not ", 20), "tile": TA})
    page.click("#usage")
    req("usage", {"msg": wait_msg(page, "Usage updated|failed|not |40 s", 50)})

    # ---- voice note: hold to record, preview, Send (twice) -- a REAL Hark send, only with HBM_E2E_VOICE=1 ----
    if os.environ.get("HBM_E2E_VOICE") != "1":
        req("voice_skipped", {})
    else:
        voice_step(page)
    page.click("#logout")
    page.wait_for_selector("#login:not([hidden])", timeout=10000)
    st = page.evaluate("() => fetch('/api/tiles',{headers:{'X-HBM-Phone':'1'}}).then(r=>r.status)")
    req("logout", {"login": True, "status": st})
    json.dump({"ok": True}, open(os.path.join(HS, "done.req.tmp"), "w"))
    os.replace(os.path.join(HS, "done.req.tmp"), os.path.join(HS, "done.req"))
    br.close()
log("client done")
