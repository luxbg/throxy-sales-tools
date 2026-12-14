"""Google Speech-to-Text v2 Chirp 3 StreamingRecognize (gRPC, not websocket; eu region). Auth: Application Default
Credentials (gcloud auth application-default login) + GOOGLE_CLOUD_PROJECT. Needs: pip install google-cloud-speech.
python google_chirp3.py <wins dir> [--send] ...   (price: not confirmed, Google's pricing page did not render)"""
import asyncio, os
from common import CANDS, chunks, main, paced

LOC = {"en": "en-US", "de": "de-DE", "fr": "fr-FR", "nl": "nl-NL", "es": "es-ES", "it": "it-IT", "pt": "pt-PT", "sv": "sv-SE",
       "da": "da-DK", "no": "no-NO", "pl": "pl-PL", "fi": "fi-FI", "cs": "cs-CZ", "ar": "ar-EG"}

async def run_clip(_, wav, cc, log):
    from google.api_core.client_options import ClientOptions
    from google.cloud.speech_v2 import SpeechAsyncClient
    from google.cloud.speech_v2.types import cloud_speech as cs
    client = SpeechAsyncClient(client_options=ClientOptions(api_endpoint="eu-speech.googleapis.com"))
    cfg = cs.StreamingRecognitionConfig(
        config=cs.RecognitionConfig(explicit_decoding_config=cs.ExplicitDecodingConfig(encoding="LINEAR16", sample_rate_hertz=16000,
                                    audio_channel_count=1), language_codes=[LOC[l] for l in CANDS.get(cc, ["en"]) if l in LOC], model="chirp_3"),
        streaming_features=cs.StreamingRecognitionFeatures(interim_results=True))
    q = asyncio.Queue()
    async def reqs():
        yield cs.StreamingRecognizeRequest(recognizer=f"projects/{os.environ['GOOGLE_CLOUD_PROJECT']}/locations/eu/recognizers/_", streaming_config=cfg)
        while (c := await q.get()) is not None: yield cs.StreamingRecognizeRequest(audio=c)
    async def feed():
        await paced(log, chunks(wav), q.put); await q.put(None)
    f = asyncio.create_task(feed())
    async for resp in await client.streaming_recognize(requests=reqs()):
        for r in resp.results:
            t = r.alternatives[0].transcript if r.alternatives else ""
            log.update(final=t) if r.is_final else log.update(partial=t)
    await f

if __name__ == "__main__": main("google_chirp3", "GOOGLE_CLOUD_PROJECT", run_clip)
