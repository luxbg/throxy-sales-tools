"""WebSocket test of the acoustic path with a fake extension client (no browser, no audio output). Starts live.serve() with
acoustic.Acoustic + live Jev + Whisper large-v3 panel transcript on port 8798 (never 8765), media pause stubbed, recordings to a temp dir. Streams recorded calls
at 48 kHz in odd chunk sizes at real-time pace with content.js-style dom messages, and checks the panel messages:
state + key, the check line (tx, not final) carrying rule + Jev, and the transcript lines (tx, final). Run: python3 tests/ws_acoustic.py"""
import asyncio, json, subprocess, sys, tempfile, time, wave
from pathlib import Path
import aiohttp, numpy as np, soxr
A = Path(__file__).resolve().parent.parent; PORT = 8798; LOG = A / "tests/ws_acoustic_server.log"
CALLS = [  # (expect, recording, inbound)
    ("unmute", "20261127-191620", False),
    ("unmute", "20261127-170111", False),  # must never hang up
    ("ends_hangup", "20261127-191505", False),  # voicemail; "any" may leak it briefly first
    ("ends_hangup", "20261127-164837", False),  # screener: hang-up, maybe after a leak
    ("inbound", "20261127-191505", True),
]
def load48(f, secs):  # same as ws_test.load48 (importing ws_test would run it)
    f = next((A / "live_calls").glob(f + "-*.wav"))  # recordings named by timestamp only: lead names stay out of git
    with wave.open(str(f)) as w: a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
    return soxr.resample(a[: secs * 16000], 16000, 48000).astype(np.float32)

SERVER = f"""import sys; sys.path.insert(0, {str(A)!r})
import live; from acoustic import Acoustic, Jev, Transcript
tr = Transcript(); print(f"whisper loaded in {{tr.load_s:.1f}} s", flush=True)
live.CALLS = {tempfile.mkdtemp()!r}
live.serve(Acoustic(Jev(), send=None, pause=lambda: print("pause_media (stubbed)", flush=True), save=live.save, transcript=tr), port={PORT})"""

async def main():
    log = open(LOG, "w")
    srv = subprocess.Popen([sys.executable, "-c", SERVER], stdout=log, stderr=subprocess.STDOUT, cwd=A)
    try:
        while "bridge ready" not in LOG.read_text():
            if srv.poll() is not None: sys.exit(f"server died, see {LOG}")
            await asyncio.sleep(0.5)
        async with aiohttp.ClientSession() as s, s.ws_connect(f"http://127.0.0.1:{PORT}/") as ws:
            got = []
            async def reader():
                async for m in ws: got.append((time.monotonic(), json.loads(m.data)))
            rt = asyncio.create_task(reader())
            await ws.send_str(json.dumps({"type": "rate", "rate": 48000}))
            await ws.send_str(json.dumps({"type": "cfg", "enabled": True}))
            rng, results = np.random.default_rng(1), []
            for expect, f, inbound in CALLS:
                phone = next((A / "live_calls").glob(f + "-*.wav")).name.rsplit("_", 1)[-1][:-4]; name = f"test {expect} {f}"  # real phone: picks the transcript language
                dom = lambda c: ws.send_str(json.dumps({"type": "dom", "connected": c, "inbound": inbound, "name": name, "phone": phone}))
                a, i, t0, k0 = load48(f, 11), 0, time.monotonic(), len(got)
                await dom(False); connected_at = None
                while i < len(a):
                    n = int(rng.choice([128, 384, 512, 1000, 2048])); await ws.send_bytes(a[i:i + n].tobytes()); i += n
                    if connected_at is None and i >= 48000: await dom(True); connected_at = time.monotonic()
                    await asyncio.sleep(max(0, t0 + i / 48000 - time.monotonic()))
                await asyncio.sleep(3.0)  # late verdicts + transcript
                await dom(False); await asyncio.sleep(0.5)
                msgs = [(round(t - connected_at, 2), m) for t, m in got[k0:]]
                cid = max((m.get("cid", 0) for _, m in msgs), default=0)
                st = [(t, m["state"], m["why"]) for t, m in msgs if m["type"] == "state" and m["cid"] == cid]
                tx = [m for _, m in msgs if m["type"] == "tx" and m["cid"] == cid and not m["final"]]
                words = [(t, m["lang"], m["text"]) for t, m in msgs if m["type"] == "tx" and m["cid"] == cid and m["final"]]
                keyok = all(m["key"] == f"{name}|{phone}" for _, m in msgs if m["type"] == "state" and m["cid"] == cid)
                txok = all(m["id"] == cid * 1000 and "rule " in m["text"] and ("Jev P(m)" in m["text"] or "Jev down" in m["text"]) for m in tx)
                seq = [x for _, x, _ in st if x != "muted"]
                ok = keyok and txok and {"unmute": seq == ["unmuted"], "hangup": seq == ["hangup"], "ends_hangup": seq[-1:] == ["hangup"],
                                         "inbound": seq == ["unmuted"] and not tx}[expect] and (bool(tx) or inbound)
                results.append(ok)
                print(f"{'ok  ' if ok else 'FAIL'} {expect:11} {f[16:45]} states={st} verdict_msgs={len(tx)} last={tx[-1]['text'] if tx else None!r}", flush=True)
                for t, lang, text in words: print(f"      transcript +{t:5.2f}s [{lang}] {text}", flush=True)
            await ws.close(); rt.cancel()
        print(f"{sum(results)}/{len(results)} calls as expected")
        sys.exit(0 if all(results) else 1)
    finally:
        srv.terminate()

asyncio.run(main())
