"""NeMo engines (CPU / MPS) over clips.jsonl -> out/<name>/results.jsonl + meta.json. Run with .venv-nemo/bin/python.
Usage: bench_nemo.py fc|c180|c1bf [--ids file] [--lat]   (--lat: only the lat.py timing sets -> lat/<name>.json)
fc   = nvidia/stt_multilingual_fastconformer_hybrid_large_pc (114M; be de en es fr hr it pl ru uk; no LID input, RNNT head)
c180 = nvidia/canary-180m-flash, c1bf = nvidia/canary-1b-flash (en de fr es; source_lang forced, else en)"""
import json, resource, sys, time, wave
from pathlib import Path
import numpy as np
import torch

ROOT = Path(__file__).resolve().parent
SR = 16000
def load_clips(): return [json.loads(l) for l in open(ROOT / "clips.jsonl")]
def read(p):
    with wave.open(str(p)) as w: return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
DEV = "mps" if "--mps" in sys.argv else "cpu"
torch.set_num_threads(6)

class FC:
    repo = "stt_multilingual_fastconformer_hybrid_large_pc"  # NGC only, not on HF
    def __init__(self):
        from nemo.collections.asr.models import ASRModel
        self.m = ASRModel.from_pretrained(self.repo, map_location=DEV).eval()
    def __call__(self, a, lang=None):
        with torch.inference_mode():
            h = self.m.transcribe([a], batch_size=1, verbose=False)
        h = h[0] if isinstance(h, tuple) else h
        h = h[0]; return {"text": (h.text if hasattr(h, "text") else str(h)).strip(), "lang": None}

class Canary:
    LANGS = {"en", "de", "fr", "es"}
    def __init__(self, repo):
        from nemo.collections.asr.models import EncDecMultiTaskModel
        self.repo = repo; self.m = EncDecMultiTaskModel.from_pretrained(repo, map_location=DEV).eval()
        dc = self.m.cfg.decoding; dc.beam.beam_size = 1; self.m.change_decoding_strategy(dc)
    def __call__(self, a, lang=None):
        l = lang if lang in self.LANGS else "en"
        with torch.inference_mode():
            h = self.m.transcribe([a], batch_size=1, source_lang=l, target_lang=l, pnc="yes", verbose=False)
        return {"text": h[0].text.strip(), "lang": l}

ENGINES = {"fc": FC, "c180": lambda: Canary("nvidia/canary-180m-flash"), "c1bf": lambda: Canary("nvidia/canary-1b-flash")}

if __name__ == "__main__":
    name = sys.argv[1]
    t = time.perf_counter(); eng = ENGINES[name](); load_s = time.perf_counter() - t
    if "--lat" in sys.argv:
        import importlib.util
        clips = load_clips()
        short = [c for c in clips if c["kind"] == "speech" and 1.0 <= c["end"] - c["start"] <= 3.0][:30]
        S = [(read(ROOT / "clips" / f"{c['id']}.wav"), c["cc_lang"]) for c in short]
        L = []
        for f in sorted({c["file"] for c in clips}):
            a = read(ROOT.parent.parent / "live_calls" / f)
            if len(a) >= 10 * SR: L.append((a[:10 * SR], next(c["cc_lang"] for c in clips if c["file"] == f)))
            if len(L) == 10: break
        for a, l in S[:3]: eng(a, l)
        def run(s):
            ms = []
            for a, l in s: t = time.perf_counter(); eng(a, l); ms.append((time.perf_counter() - t) * 1000)
            return sorted(ms)
        s, lg = run(S), run(L); p = lambda v, x: v[min(len(v) - 1, int(x * len(v)))]
        out = {"short_p50": p(s, .5), "short_p95": p(s, .95), "long_p50": p(lg, .5), "long_p95": p(lg, .95), "load_s": load_s,
               "rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 2**20, "mlx_mb": f"{DEV}", "n": [len(s), len(lg)]}
        (ROOT / "lat").mkdir(exist_ok=True); json.dump(out, open(ROOT / "lat" / f"{name}.json", "w"), indent=1); print(out); sys.exit()
    ids = set(open(sys.argv[sys.argv.index("--ids") + 1]).read().split()) if "--ids" in sys.argv else None
    clips = [c for c in load_clips() if ids is None or c["id"] in ids]
    out = ROOT / "out" / name; out.mkdir(parents=True, exist_ok=True)
    for c in clips[:3]: eng(read(ROOT / "clips" / f"{c['id']}.wav"), c["cc_lang"])
    with open(out / "results.jsonl", "w") as fh:
        for c in clips:
            a = read(ROOT / "clips" / f"{c['id']}.wav")
            t = time.perf_counter(); r = eng(a, c["cc_lang"]); ms = (time.perf_counter() - t) * 1000
            fh.write(json.dumps({"id": c["id"], "ms": round(ms, 1), "dur": round(len(a) / SR, 2), **r}, ensure_ascii=False) + "\n"); fh.flush()
    meta = {"engine": name, "repo": getattr(eng, "repo", FC.repo), "load_s": round(load_s, 1), "device": DEV,
            "peak_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 2**20}
    json.dump(meta, open(out / "meta.json", "w"), indent=1); print(meta)
