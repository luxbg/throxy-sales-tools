"""Language-agnostic IPA phoneme strings (facebook/wav2vec2-xlsr-53-espeak-cv-ft, greedy CTC) per checkpoint, n <= 6 s.
Writes phonemes.jsonl: {file, n, ipa, ms}. Each checkpoint re-runs on the whole prefix (simple, not streaming).
Run: ../asr_bench/.venv/bin/python phonemes.py"""
import json, time, wave
from pathlib import Path
import numpy as np, torch
from transformers import Wav2Vec2ForCTC, Wav2Vec2Processor
HERE = Path(__file__).parent; A = HERE.parent; SR = 16000
M = "facebook/wav2vec2-xlsr-53-espeak-cv-ft"
proc, model = Wav2Vec2Processor.from_pretrained(M), Wav2Vec2ForCTC.from_pretrained(M).eval()

def load(f):
    with wave.open(str(A.parent / "live_calls" / f)) as w: return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768

if __name__ == "__main__":
    rows = [d for d in map(json.loads, open(HERE / "features.jsonl")) if d["n"] <= 6]
    cache, out = {}, open(HERE / "phonemes.jsonl", "w")
    for d in rows:
        a = cache.setdefault(d["file"], load(d["file"]))[: int(d["n"] * SR)]
        t0 = time.perf_counter()
        with torch.no_grad():
            ids = model(proc(a, sampling_rate=SR, return_tensors="pt").input_values).logits.argmax(-1)
        ipa = proc.batch_decode(ids)[0]
        out.write(json.dumps({"file": d["file"], "n": d["n"], "ipa": ipa, "ms": round((time.perf_counter() - t0) * 1000)}, ensure_ascii=False) + "\n")
    print("ok")
