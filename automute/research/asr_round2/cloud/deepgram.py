"""Deepgram Nova-3 multilingual streaming ($0.0058/min). DEEPGRAM_API_KEY. python deepgram.py <wins dir> [--send] ..."""
import asyncio, json, websockets
from common import main, paced

URL = ("wss://api.deepgram.com/v1/listen?model=nova-3&language=multi&encoding=linear16&sample_rate=16000&channels=1"
       "&interim_results=true&endpointing=100&punctuate=true")

async def run_clip(key, wav, cc, log):
    from common import chunks
    async with websockets.connect(URL, additional_headers={"Authorization": f"Token {key}"}) as ws:
        async def recv():
            async for m in ws:
                d = json.loads(m)
                if d.get("type") != "Results": continue
                t = d["channel"]["alternatives"][0]["transcript"]
                log.update(final=t) if d.get("is_final") else log.update(partial=t)
        r = asyncio.create_task(recv())
        await paced(log, chunks(wav), ws.send)
        await ws.send(json.dumps({"type": "Finalize"})); await ws.send(json.dumps({"type": "CloseStream"}))
        await r

if __name__ == "__main__": main("deepgram", "DEEPGRAM_API_KEY", run_clip)
