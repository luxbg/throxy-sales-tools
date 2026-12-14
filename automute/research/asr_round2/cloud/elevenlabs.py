"""ElevenLabs Scribe realtime ($0.22/h; ~150 ms documented). Default scribe_v2_realtime; --model scribe_v3_live.
ELEVENLABS_API_KEY. python elevenlabs.py <wins dir> [--send] ..."""
import asyncio, base64, json, websockets
from common import arg, chunks, main, paced

URL = (f"wss://api.elevenlabs.io/v1/speech-to-text/realtime?model_id={arg('--model', 'scribe_v2_realtime')}"
       "&audio_format=pcm_16000&commit_strategy=vad&include_language_detection=true")

async def run_clip(key, wav, cc, log):
    async with websockets.connect(URL, additional_headers={"xi-api-key": key}) as ws:
        done = asyncio.Event()
        async def recv():
            async for m in ws:
                d = json.loads(m); k = d.get("message_type")
                if k == "partial_transcript": log.update(partial=d.get("text", ""))
                elif k == "committed_transcript":
                    log.update(final=d.get("text", ""))
                    if done.is_set(): return
                elif k and "error" in k: raise RuntimeError(d)
        r = asyncio.create_task(recv())
        send = lambda c: ws.send(json.dumps({"message_type": "input_audio_chunk", "audio_base_64": base64.b64encode(c).decode(),
                                             "commit": False, "sample_rate": 16000}))
        await paced(log, chunks(wav), send)
        done.set()
        await ws.send(json.dumps({"message_type": "input_audio_chunk", "audio_base_64": "", "commit": True, "sample_rate": 16000}))
        try: await asyncio.wait_for(r, 5)  # no documented end message: wait for the last commit
        except asyncio.TimeoutError: pass

if __name__ == "__main__": main("elevenlabs", "ELEVENLABS_API_KEY", run_clip)
