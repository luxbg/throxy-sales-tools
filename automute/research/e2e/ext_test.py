"""End-to-end test of the extension + fast bridge without a real call.
Chrome for Testing (Playwright cache) loads extension/; a mock dialer page is served AT https://app.maestro.throxy.com/
by CDP request interception (nothing goes to the network) and plays recorded calls into the tab. tabCapture is started
from the service worker (--allowlisted-extension-id stands in for the menu click). Polls the panel, offscreen gain,
chimes, End-call clicks and the page's real mic state every 100 ms. Writes e2e/ext_test.jsonl.
Run: python3 e2e/ext_test.py   (needs port 8765 free; starts its own bridge)"""
import asyncio, base64, glob, hashlib, json, os, shutil, subprocess, sys, tempfile, time, wave
from pathlib import Path
import aiohttp, numpy as np
HERE = Path(__file__).parent; A = HERE.parent; EXT = A.parent / "extension"
CHROME = glob.glob(os.path.expanduser("~/Library/Caches/ms-playwright/chromium-*/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"))[-1]
EXT_ID = "".join(chr(ord("a") + int(c, 16)) for c in hashlib.sha256(str(EXT).encode()).hexdigest()[:32])
CALLS = [  # (label, recording, inbound)
    ("human", "20261127-191620", False),
    ("voicemail", "20261127-191505", False),
    ("screener", "20261127-202802", False),
    ("silent", "20261127-161213", False),
    ("remute", "20261127-161511", False),
    ("inbound", "20261127-191505", True),
]
PAGE = """<!doctype html><title>Cockpit · Maestro (mock)</title><body style="font:16px sans-serif;padding:120px 20px">
<div data-testid="call-status" id="st">Idle</div><div class="text-xl" id="nm"></div><a id="tel" href="tel:"></a><span id="org"></span>
<p><button data-testid="end-call-btn" id="end" disabled>End call</button></p><audio id="au"></audio>
<script>
window.__ends = 0; window.__state = 'idle';
navigator.mediaDevices.getUserMedia({audio: true}).then((s) => { window.__mic = s.getAudioTracks()[0]; window.__mic.enabled = true; });
let timer;
function hang() { au.pause(); st.textContent = 'Call ended'; end.disabled = true; clearTimeout(timer); window.__state = 'ended'; }
end.onclick = () => { window.__ends++; hang(); };
window.runCall = (name, phone, url, inbound, hold) => {
  window.__state = 'ringing'; nm.textContent = name; tel.href = 'tel:' + phone; tel.textContent = phone;
  org.innerHTML = inbound ? '<span data-testid="call-origin">Inbound</span>' : '';
  st.textContent = 'Connecting to ' + name + '…'; au.src = url; au.currentTime = 0; au.play();
  setTimeout(() => { if (window.__state !== 'ringing') return; st.textContent = 'Call connected'; end.disabled = false;
    window.__state = 'connected'; window.__t0 = performance.now(); timer = setTimeout(hang, hold * 1000); }, 1000);
};
window.probe = () => { const h = [...document.body.children].find((e) => e.shadowRoot); const r = h && h.shadowRoot;
  const real = window.__mic && Object.getOwnPropertyDescriptor(MediaStreamTrack.prototype, 'enabled').get.call(window.__mic);
  return {st: r && r.querySelector('.st').textContent, why: r && r.querySelector('.why').textContent,
    tx: r && [...r.querySelectorAll('.l')].map((l) => l.textContent).join(' | '), call: window.__state, ends: window.__ends, mic: real,
    t: window.__t0 ? (performance.now() - window.__t0) / 1000 : null}; };
</script>"""

def tone(path, s=6.0):  # clean 440 + 1000 Hz tone with a 1 s lead-in of silence, for the click check
    t = np.arange(int(s * 16000)) / 16000; x = (0.2 * np.sin(2 * np.pi * 440 * t) + 0.1 * np.sin(2 * np.pi * 1000 * t)) * (t > 1)
    with wave.open(str(path), "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes((x * 32767).astype(np.int16).tobytes())

class CDP:
    def __init__(self, ws): self.ws, self.i, self.wait, self.handlers = ws, 0, {}, []
    async def send(self, method, params=None, sid=None):
        self.i += 1; f = asyncio.get_event_loop().create_future(); self.wait[self.i] = f
        await self.ws.send_json({"id": self.i, "method": method, "params": params or {}, **({"sessionId": sid} if sid else {})})
        r = await asyncio.wait_for(f, 20)
        if "error" in r: raise RuntimeError(f"{method}: {r['error']}")
        return r.get("result", {})
    async def loop(self):
        async for m in self.ws:
            d = json.loads(m.data)
            if "id" in d and d["id"] in self.wait: self.wait.pop(d["id"]).set_result(d)
            else:
                for h in self.handlers: asyncio.create_task(h(d))
    async def ev(self, sid, expr):
        r = await self.send("Runtime.evaluate", {"expression": expr, "awaitPromise": True, "returnByValue": True}, sid)
        return r.get("result", {}).get("value")

async def main():
    shutil.rmtree(HERE / "rec", ignore_errors=True); tone(HERE / "tone.wav")
    br = subprocess.Popen([sys.executable, str(HERE / "bridge_e2e.py")], stdout=open(HERE / "ext_bridge.log", "w"), stderr=subprocess.STDOUT, cwd=A)
    while "bridge ready" not in open(HERE / "ext_bridge.log").read():
        if br.poll() is not None: sys.exit("bridge died, see e2e/ext_bridge.log")
        await asyncio.sleep(1)
    prof = tempfile.mkdtemp()
    ch = subprocess.Popen([CHROME, f"--user-data-dir={prof}", f"--load-extension={EXT}", f"--disable-extensions-except={EXT}",
                           f"--allowlisted-extension-id={EXT_ID}", "--autoplay-policy=no-user-gesture-required",
                           "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--remote-debugging-port=9333",
                           "--no-first-run", "--no-default-browser-check", "--window-size=1100,700", "about:blank"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    out = open(HERE / "ext_test.jsonl", "w")
    try:
        async with aiohttp.ClientSession() as s:
            for _ in range(50):
                try: info = await (await s.get("http://127.0.0.1:9333/json/version")).json(); break
                except Exception: await asyncio.sleep(0.3)
            ws = await s.ws_connect(info["webSocketDebuggerUrl"], max_msg_size=0); c = CDP(ws); asyncio.create_task(c.loop())
            async def targets(): return (await c.send("Target.getTargets"))["targetInfos"]
            page = next(t for t in await targets() if t["type"] == "page")
            psid = (await c.send("Target.attachToTarget", {"targetId": page["targetId"], "flatten": True}))["sessionId"]
            async def on(d):  # serve the mock dialer + clips at the Maestro URL
                if d.get("method") != "Fetch.requestPaused": return
                url, rid = d["params"]["request"]["url"], d["params"]["requestId"]
                name = url.split("/clips/")[-1].split("?")[0] if "/clips/" in url else None
                body, ct = (open(HERE / "tone.wav" if name == "tone.wav" else next((A.parent / "live_calls").glob(name + "-*.wav")), "rb").read(), "audio/wav") if name else (PAGE.encode(), "text/html")
                await c.send("Fetch.fulfillRequest", {"requestId": rid, "responseCode": 200, "body": base64.b64encode(body).decode(),
                                                      "responseHeaders": [{"name": "Content-Type", "value": ct}]}, d.get("sessionId"))
            c.handlers.append(on)
            await c.send("Fetch.enable", {"patterns": [{"urlPattern": "https://app.maestro.throxy.com/*"}]}, psid)
            await c.send("Page.navigate", {"url": "https://app.maestro.throxy.com/cockpit"}, psid); await asyncio.sleep(3)
            sw = next(t for t in await targets() if t["type"] == "service_worker" and EXT_ID in t["url"])
            swid = (await c.send("Target.attachToTarget", {"targetId": sw["targetId"], "flatten": True}))["sessionId"]
            async def cfg(**kw): await c.ev(swid, f"chrome.storage.local.set({json.dumps(kw)})"); await asyncio.sleep(0.5)
            await cfg(enabled=True, mute=False, hangup=False)
            print("start:", await c.ev(swid, "chrome.tabs.query({active: true}).then((ts) => start(ts[0])).then(() => 'ok', (e) => String(e))"))
            await asyncio.sleep(2)
            off = next(t for t in await targets() if "offscreen.html" in t["url"])
            osid = (await c.send("Target.attachToTarget", {"targetId": off["targetId"], "flatten": True}))["sessionId"]
            await c.ev(osid, "window.__chimes = 0; const _c = chime; chime = () => { window.__chimes++; _c(); }; 'ok'")

            async def call(tag, label, f, inbound, hold=9):
                await c.ev(psid, f"runCall({json.dumps(label + ' test')}, {json.dumps(f.rsplit('_', 1)[-1][:-4] if '_+' in f else '+15550000000')}, '/clips/{f}', {str(inbound).lower()}, {hold})")
                rows, t_end = [], time.time() + hold + 3
                while time.time() < t_end:
                    p = await c.ev(psid, "probe()"); g = await c.ev(osid, "({g: gain ? gain.gain.value : null, ch: window.__chimes, st: state})")
                    rows.append({**p, **g}); await asyncio.sleep(0.1)
                    if p["call"] == "ended" and len(rows) > 5 and rows[-6]["call"] == "ended": break
                rec = {"tag": tag, "label": label, "file": f, "inbound": inbound, "rows": rows}
                out.write(json.dumps(rec, ensure_ascii=False) + "\n"); out.flush()
                seq = []  # condensed timeline: changes of panel status / gain / chimes / call / mic
                for r in rows:
                    k = (r["st"], round(r["g"] or 0, 1), r["ch"], r["call"], r["mic"], r["ends"])
                    if not seq or seq[-1][1] != k: seq.append((r["t"], k))
                print(f"\n## {tag} {label} {f[16:45]}")
                for t, k in seq: print(f"  t={'%+.2f' % t if t is not None else '  -  '} panel={k[0]:14} gain={k[1]} chimes={k[2]} call={k[3]} mic_on={k[4]} endclicks={k[5]}")
                await asyncio.sleep(1.5)

            for label, f, inbound in CALLS[:1]: await call("dry-run (defaults)", label, f, inbound)
            await cfg(mute=True, hangup=False)
            for label, f, inbound in CALLS: await call("mute real, hang-up dry run", label, f, inbound)
            await cfg(mute=True, hangup=True)
            await call("mute real, hang-up real", "voicemail", CALLS[1][1], False)
            await cfg(enabled=False); await call("automute OFF", "voicemail", CALLS[1][1], False)
            await cfg(enabled=True, mute=True, hangup=False); await call("tone (click check)", "tone", "tone.wav", False, hold=6)
    finally:
        ch.terminate(); br.terminate(); out.close()

asyncio.run(main())
