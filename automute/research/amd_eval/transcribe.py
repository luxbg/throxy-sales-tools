"""VAD-split each of today's calls, transcribe each utterance with whisper large-v3-turbo -> transcripts.jsonl."""
import glob, json, os, sys
import numpy as np, soundfile as sf
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from bridge import Segmenter, STT, SR, FRAME

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "transcripts.jsonl")
done = {json.loads(l)["file"] for l in open(OUT)} if os.path.exists(OUT) else set()
stt, seg = STT(), Segmenter(tail=0.6, max_len=15)
with open(OUT, "a") as out:
    for f in sorted(glob.glob(os.path.join(os.path.dirname(OUT), "..", "..", "live_calls", "20261127-*.wav"))):
        name = os.path.basename(f)
        if name in done: continue
        a, sr = sf.read(f, dtype="float32"); assert sr == SR
        a = np.concatenate([a, np.zeros(SR, np.float32)])  # flush the last utterance
        seg.reset(); utts, onset = [], None
        for i in range(0, len(a) - FRAME + 1, FRAME):
            for kind, t, buf in seg.feed(a[i:i + FRAME], i / SR):
                if kind == "sound" and onset is None: onset = t
                if kind == "final":
                    r = stt(buf); end = t - seg.tail
                    utts.append({"start": round(end - len(buf) / SR, 2), "end": round(end, 2), "text": r["text"],
                                 "lang": r["lang"], "no_speech": round(r["no_speech"], 2), "logprob": round(r["logprob"], 2)})
        out.write(json.dumps({"file": name, "dur": round((len(a) - SR) / SR, 2), "onset": onset, "utts": utts}, ensure_ascii=False) + "\n"); out.flush()
