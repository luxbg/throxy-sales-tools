"""End-to-end socket test of the native bridge with a fake extension client (stub Jev, no mic, no media, temp recordings, plays nothing):
restart-mid-call, new call, 48 kHz odd chunks (resampled audio compared with Python's soxr), origin check, SIGTERM saves the open call.
  python3 native/parity/ws.py"""
import asyncio, json, signal, subprocess, tempfile, wave
from pathlib import Path
import aiohttp, numpy as np, soxr
ROOT = Path(__file__).resolve().parents[2]; PORT = 8794

async def main():
    calls = Path(tempfile.mkdtemp())
    srv = subprocess.Popen([str(ROOT / "native/.build/release/automute-bridge"), "--home", str(ROOT), "--calls", str(calls), "--port", str(PORT),
                            "--stub-jev", "--no-mic", "--no-media"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        while "bridge ready" not in (line := srv.stdout.readline()): assert line, "server died"
        url = f"http://127.0.0.1:{PORT}/"
        async with aiohttp.ClientSession() as s:
            try: await s.ws_connect(url, headers={"Origin": "https://evil.test"}); raise AssertionError("foreign origin accepted")
            except aiohttp.WSServerHandshakeError as e: assert e.status == 403
            async with s.ws_connect(url, headers={"Origin": "chrome-extension://abc"}) as ws:
                got = []
                async def read():
                    async for m in ws: got.append(json.loads(m.data))
                rt = asyncio.create_task(read())
                dom = lambda c, n: ws.send_str(json.dumps({"type": "dom", "connected": c, "inbound": False, "name": n, "phone": "+44"}))
                await ws.send_str(json.dumps({"type": "rate", "rate": 48000})); await ws.send_str(json.dumps({"type": "cfg", "enabled": True}))
                await asyncio.sleep(0.3); assert got[0]["state"] == "unmuted" and got[0]["why"] == "no call" and got[0]["key"] is None, got
                await dom(True, "mid"); await asyncio.sleep(0.3)  # connected at first sight: never judged
                assert got[-1]["why"] == "bridge restarted mid-call" and got[-1]["key"] == "mid|+44", got[-1]
                await dom(False, "mid")
                rng = np.random.default_rng(1)
                x = (0.1 * rng.standard_normal(48000 * 6)).astype(np.float32); rs = soxr.ResampleStream(48000, 16000, 1, dtype="float32"); ref = []
                async def send(a):
                    i = 0
                    while i < len(a):
                        n = int(rng.choice([128, 384, 512, 1000, 2048])); chunk = a[i:i + n]; i += n
                        ref.append(rs.resample_chunk(chunk)); await ws.send_bytes(chunk.tobytes())
                await send(x[:48000 * 3]); await asyncio.sleep(0.5); await dom(True, "b"); await asyncio.sleep(0.2)
                st = [m for m in got if m["type"] == "state" and m["cid"] == 2]; assert st and st[0]["state"] == "muted", got[-3:]
                await send(x[48000 * 3:]); await asyncio.sleep(1.5)
                assert any(m["type"] == "tx" and m["cid"] == 2 and m["id"] == 2000 and "Jev P(m)" in m["text"] for m in got), "no check line"
                srv.send_signal(signal.SIGTERM); srv.wait(10)
                await asyncio.wait_for(rt, 5)  # socket closed: the extension fails safe
        wavs = sorted(calls.glob("*.wav"), key=lambda p: p.stat().st_mtime_ns)
        saved = next(p for p in wavs if p.name.endswith("-b_+44.wav"))
        with wave.open(str(saved)) as w: a = np.frombuffer(w.readframes(w.getnframes()), np.int16).reshape(-1, 2)
        meta = json.loads(saved.with_suffix(".json").read_text())
        full = np.concatenate(ref); full = (np.clip(full[: len(full) // 512 * 512], -1, 1) * 32767).astype(np.int16)
        # the saved call = 1 s pre-roll + call; find it in Python's resampling of the same chunks
        offs = [o for o in range(0, len(full) - len(a) + 1, 512) if np.abs(full[o:o + 512].astype(int) - a[:512, 0]).max() <= 2]
        assert offs, "saved audio not found in python's resample"
        d = np.abs(full[offs[0]:offs[0] + len(a)].astype(int) - a[:, 0]).max()
        assert d <= 2 and not a[:, 1].any() and meta["name"] == "b" and abs(meta["connect_s"] - 0.992) < 1e-6, (d, meta)
        print(f"ok: protocol, origin check, restart-mid-call, SIGTERM save ({len(a) / 16000:.1f} s), resampling within {d} LSB of python soxr")
    finally:
        srv.kill()

asyncio.run(main())
