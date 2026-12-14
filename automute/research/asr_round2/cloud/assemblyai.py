"""AssemblyAI streaming v3, assemblyai-stt-3-7-realtime ($0.30/h session time; no pl/cs). ASSEMBLYAI_API_KEY.
python assemblyai.py <wins dir> [--send] [--model assemblyai-stt-3-7-realtime-agent] ..."""
import asyncio, json, websockets
from common import arg, chunks, main, paced

URL = ("wss://streaming.eu.assemblyai.com/v3/ws?sample_rate=16000&encoding=pcm_s16le&language_detection=true"
       f"&speech_model={arg('--model', 'assemblyai-stt-3-7-realtime')}")

async def run_clip(key, wav, cc, log):
    async with websockets.connect(URL, additional_headers={"Authorization": key}) as ws:
        async def recv():
            async for m in ws:
                d = json.loads(m)
                if d.get("type") == "Turn":
                    log.lang = log.lang or d.get("language_code")
                    log.update(final=d["transcript"]) if d.get("end_of_turn") else log.update(partial=d["transcript"])
                elif d.get("type") == "Termination": return
        r = asyncio.create_task(recv())
        await paced(log, chunks(wav), ws.send)
        await ws.send(json.dumps({"type": "Terminate"}))
        await r

if __name__ == "__main__": main("assemblyai", "ASSEMBLYAI_API_KEY", run_clip)
