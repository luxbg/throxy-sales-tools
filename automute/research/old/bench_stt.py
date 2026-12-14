"""Benchmark STT engines on VAD-split call utterances from the shift: latency + agreement with large-v3-turbo."""
import difflib, statistics, sys, time
from pathlib import Path
import numpy as np
from replay import load_shift  # also puts the repo root on sys.path
from bridge import Segmenter, STT, SR, FRAME

def utterances(audio, limit):
    seg, out = Segmenter(max_len=15), []
    for i in range(0, len(audio) - FRAME, FRAME):
        for kind, t, buf in seg.feed(audio[i:i + FRAME], i / SR):
            if kind == "final": out.append(buf)
        if len(out) >= limit: break
    return out

class Tiny:  # sherpa-onnx whisper-tiny int8 (multilingual, cached locally)
    def __init__(self):
        import sherpa_onnx
        d = next(Path.home().glob(".cache/huggingface/hub/models--csukuangfj--sherpa-onnx-whisper-tiny/snapshots/*"))
        self.r = sherpa_onnx.OfflineRecognizer.from_whisper(
            encoder=str(d / "tiny-encoder.int8.onnx"), decoder=str(d / "tiny-decoder.int8.onnx"),
            tokens=str(d / "tiny-tokens.txt"), language="", task="transcribe", num_threads=4)
    def __call__(self, audio):
        s = self.r.create_stream(); s.accept_waveform(SR, audio); self.r.decode_stream(s)
        return {"text": s.result.text.strip(), "lang": getattr(s.result, "lang", "")}

if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 80
    utts = utterances(load_shift()[0], n)
    print(len(utts), "utterances, median", round(statistics.median(len(u) / SR for u in utts), 1), "s")
    engines = {"turbo": STT()}
    for name, model in [("small", "mlx-community/whisper-small-mlx"), ("base", "mlx-community/whisper-base-mlx")]:
        try: engines[name] = STT(model)
        except Exception as e: print(name, "unavailable:", type(e).__name__)
    engines["tiny-onnx"] = Tiny()
    ref, res = None, {}
    for name, eng in engines.items():
        ms, texts = [], []
        for u in utts:
            t = time.perf_counter(); r = eng(u); ms.append((time.perf_counter() - t) * 1000); texts.append(r["text"])
        ref = ref or texts
        sim = statistics.mean(difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio() for a, b in zip(ref, texts))
        q = sorted(ms)
        print(f"{name:10s} p50 {statistics.median(ms):6.0f} ms  p95 {q[int(.95 * len(q))]:6.0f} ms  "
              f"agreement vs turbo {sim:.2f}")
        res[name] = texts
    for i in range(0, len(utts), max(1, len(utts) // 12)):
        print(f"\n[{len(utts[i]) / SR:.1f}s]", *(f"\n  {k:9s} {v[i][:90]}" for k, v in res.items()))
