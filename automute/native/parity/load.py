"""Load run for memory / CPU: streams saved calls to a bridge over its WebSocket at real-time pace, 48 kHz, with content.js-style dom
messages and dashboard polls. Plays nothing. Never aim it at the live bridge (8765).
  python3 native/parity/load.py serve-python PORT CALLS_DIR [--no-mic]    live.py's acoustic bridge, no transcript, offline stub Jev
  python3 native/parity/load.py stream PORT SOURCE_CALLS_DIR SECONDS [--dash]"""
import asyncio, hashlib, json, sys, time, wave
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parents[2]; sys.path.insert(0, str(ROOT))

def serve_python(port, calls, mic):
    import live; from acoustic import Acoustic
    class Jev:
        def jev(self, st):
            pm = hashlib.sha256(st.encode()).digest()[0] / 255; time.sleep(0.3)
            return {"voicemail": pm, "human": 1 - pm}, 300
    live.CALLS = calls
    m = None
    if mic: m = live.MIC_DEV = live.Mic()
    live.serve(Acoustic(Jev(), send=None, save=live.save, disagree="jev"), port=port, mic=m)

async def stream(port, source, seconds, dash):
    import aiohttp, soxr
    assert port != 8765, "that is the live bridge"
    files = sorted(Path(source).glob("2*.wav")); files = files[:: max(1, len(files) // 80)]
    stats = {"calls": 0, "state": 0, "tx": 0}
    async with aiohttp.ClientSession() as s, s.ws_connect(f"http://127.0.0.1:{port}/") as ws:
        async def reader():
            async for m in ws: stats[json.loads(m.data)["type"]] += 1
        async def poll():
            while True:
                async with s.get(f"http://127.0.0.1:{port}/api/calls") as r: await r.read()
                await asyncio.sleep(3)
        tasks = [asyncio.create_task(reader())] + ([asyncio.create_task(poll())] if dash else [])
        await ws.send_str(json.dumps({"type": "rate", "rate": 48000}))
        start = time.monotonic(); sent = 0
        for i, f in enumerate(files * 20):
            if time.monotonic() - start > seconds: break
            with wave.open(str(f)) as w: a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32).reshape(-1, w.getnchannels())[:, 0] / 32768
            a = soxr.resample(np.concatenate([a, np.zeros(32000, np.float32)]), 16000, 48000).astype(np.float32)
            dom = lambda c: ws.send_str(json.dumps({"type": "dom", "connected": c, "inbound": False, "name": f"load {i}", "phone": "+10000000000"}))
            await dom(False)
            for k in range(0, len(a), 512):
                if k <= 48000 < k + 512: await dom(True)
                if k <= len(a) - 96000 < k + 512: await dom(False)
                await ws.send_bytes(a[k:k + 512].tobytes()); sent += len(a[k:k + 512])
                await asyncio.sleep(max(0, start + sent / 48000 - time.monotonic()))
            stats["calls"] += 1
        for t in tasks: t.cancel()
    print(f"port {port}: {stats} in {time.monotonic() - start:.0f} s")

if __name__ == "__main__":
    if sys.argv[1] == "serve-python": serve_python(int(sys.argv[2]), sys.argv[3], "--no-mic" not in sys.argv)
    else: asyncio.run(stream(int(sys.argv[2]), sys.argv[3], float(sys.argv[4]), "--dash" in sys.argv))
