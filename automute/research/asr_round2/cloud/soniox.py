"""Soniox stt-rt-v6 ($0.12/h). Language hints = phone-country candidates. SONIOX_API_KEY. python soniox.py <wins dir> [--send] ..."""
import asyncio, json, websockets
from common import CANDS, chunks, main, paced

async def run_clip(key, wav, cc, log):
    async with websockets.connect("wss://stt-rt.soniox.com/transcribe-websocket", additional_headers={"Authorization": f"Bearer {key}"}) as ws:
        await ws.send(json.dumps({"model": "stt-rt-v6", "audio_format": "pcm_s16le", "sample_rate": 16000, "num_channels": 1,
                                  "language_hints": CANDS.get(cc, ["en"]), "enable_language_identification": True}))
        async def recv():
            async for m in ws:
                d = json.loads(m)
                if d.get("error_code"): raise RuntimeError(d)
                toks = d.get("tokens", [])
                fin = "".join(t["text"] for t in toks if t.get("is_final")); part = "".join(t["text"] for t in toks if not t.get("is_final"))
                if toks:
                    log.lang = log.lang or next((t.get("language") for t in toks if t.get("language")), None)
                    log.final = (log.final + fin).strip() if fin else log.final; log.update(partial=part)
                if d.get("finished"): return
        r = asyncio.create_task(recv())
        await paced(log, chunks(wav), ws.send)
        await ws.send("")  # empty text frame ends the stream
        await r

if __name__ == "__main__": main("soniox", "SONIOX_API_KEY", run_clip)
