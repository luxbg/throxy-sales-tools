"""Speechmatics realtime, Melia 1 multilingual ($0.40/h), EU endpoint, max_delay 0.7 s (minimum). SPEECHMATICS_API_KEY.
python speechmatics.py <wins dir> [--send] ..."""
import asyncio, json, websockets
from common import CANDS, chunks, main, paced

async def run_clip(key, wav, cc, log):
    async with websockets.connect("wss://eu.rt.speechmatics.com/v2", additional_headers={"Authorization": f"Bearer {key}"}) as ws:
        await ws.send(json.dumps({"message": "StartRecognition", "audio_format": {"type": "raw", "encoding": "pcm_s16le", "sample_rate": 16000},
                                  "transcription_config": {"language": "multi", "model": "melia-1", "language_hints": CANDS.get(cc, ["en"]),
                                                           "enable_partials": True, "max_delay": 0.7}}))
        started, n = asyncio.Event(), 0
        async def recv():
            async for m in ws:
                d = json.loads(m); k = d.get("message")
                if k == "RecognitionStarted": started.set()
                elif k == "AddPartialTranscript": log.update(partial=d["metadata"]["transcript"])
                elif k == "AddTranscript": log.update(final=d["metadata"]["transcript"])
                elif k == "Error": raise RuntimeError(d)
                elif k == "EndOfTranscript": return
        r = asyncio.create_task(recv()); await started.wait()
        cks = chunks(wav)
        await paced(log, cks, ws.send)
        await ws.send(json.dumps({"message": "EndOfStream", "last_seq_no": len(cks)}))  # seq_no counts audio frames sent
        await r

if __name__ == "__main__": main("speechmatics", "SPEECHMATICS_API_KEY", run_clip)
