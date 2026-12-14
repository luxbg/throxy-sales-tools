"""End-to-end check of live.py: streams recorded calls over the WebSocket like the extension would.
Start `python3 live.py` first. Expects: human call -> unmuted, voicemail -> hangup, inbound -> unmuted.
`python3 test_live.py live_calls/<file>.wav` replays one saved live call instead and prints the decisions.
Stop the extension's capture first (reload the dialer tab): the bridge serves one client at a time."""
import asyncio, json, sys
import aiohttp, numpy as np
from replay import load_shift, sec, FRAME, SR

CASES = {3: "unmuted", 16: "hangup", 51: "unmuted"}  # labels: human, French voicemail, inbound

async def main():
    calls = {c["id"]: c for c in map(json.loads, open("calls.jsonl")) if c["id"] in CASES}
    audio, t0 = load_shift()
    async with aiohttp.ClientSession() as s, s.ws_connect("ws://127.0.0.1:8765/") as ws:
        got = {}
        async def rx():
            async for m in ws:
                d = json.loads(m.data); print(d, flush=True)
                if d["type"] == "state": got[d["key"]] = d["state"]
        r = asyncio.create_task(rx())
        for cid, want in CASES.items():
            c = calls[cid]; key = f"test {cid}|{c['phone']}"
            dom = {"type": "dom", "connected": True, "inbound": c["inbound"], "name": f"test {cid}", "phone": c["phone"]}
            await ws.send_str(json.dumps(dom))
            a = int((sec(c["connect"]) - t0) * SR)
            for i in range(a, a + 12 * SR, FRAME):  # first 12 s, real time
                await ws.send_bytes(audio[i:i + FRAME].astype(np.float32).tobytes()); await asyncio.sleep(FRAME / SR)
            await asyncio.sleep(3)
            print(f"### call {cid}: {got.get(key)} (want {want})", flush=True)
            assert got.get(key) == want, (cid, got.get(key))
            await ws.send_str(json.dumps({**dom, "connected": False}))
        r.cancel(); print("ok")

async def replay(path):
    import wave
    with wave.open(path) as w: a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32767
    async with aiohttp.ClientSession() as s, s.ws_connect("ws://127.0.0.1:8765/") as ws:
        async def rx():
            async for m in ws: print(m.data, flush=True)
        r = asyncio.create_task(rx()); dom = {"type": "dom", "connected": True, "inbound": False, "name": "replay", "phone": path}
        await ws.send_str(json.dumps(dom))
        for i in range(0, len(a) - FRAME, FRAME):
            await ws.send_bytes(a[i:i + FRAME].tobytes()); await asyncio.sleep(FRAME / SR)
        await asyncio.sleep(3); await ws.send_str(json.dumps({**dom, "connected": False})); await asyncio.sleep(0.5); r.cancel()

asyncio.run(replay(sys.argv[1]) if len(sys.argv) > 1 else main())
