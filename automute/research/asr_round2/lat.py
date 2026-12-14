"""Clean latency per engine: 30 speech clips of 1-3 s + 10 call openings of 10 s, warm, nothing else running.
Usage: ../asr_bench/.venv/bin/python lat.py <engine> [auto]   -> lat/<engine>.json"""
import json, resource, sys, time
import mlx.core as mx
from clips import A, ROOT, SR, load_clips, load_wav, read
from bench import ENGINES

def sets():
    cl = load_clips()
    short = [c for c in cl if c["kind"] == "speech" and 1.0 <= c["end"] - c["start"] <= 3.0][:30]
    long_ = []
    for f in sorted({c["file"] for c in cl}):
        pcm = read(A.parent / "live_calls" / f)
        if len(pcm) >= 10 * SR: long_.append((pcm[:10 * SR].astype("float32") / 32768, next(c["cc_lang"] for c in cl if c["file"] == f)))
        if len(long_) == 10: break
    return [(load_wav(c), c["cc_lang"]) for c in short], long_

if __name__ == "__main__":
    name, auto = sys.argv[1], sys.argv[2:] == ["auto"]  # auto: no forced language
    t = time.perf_counter(); eng = ENGINES[name](); load_s = time.perf_counter() - t
    short, long_ = sets()
    for a, l in short[:3] + long_[:1]: eng(a, l)
    def run(s):
        ms = []
        for a, l in s:
            t = time.perf_counter(); eng(a, None if auto else l); ms.append((time.perf_counter() - t) * 1000)
        return sorted(ms)
    S, L = run(short), run(long_)
    p = lambda v, x: v[min(len(v) - 1, int(x * len(v)))]
    out = {"short_p50": p(S, .5), "short_p95": p(S, .95), "long_p50": p(L, .5), "long_p95": p(L, .95), "load_s": load_s,
           "rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 2**20, "mlx_mb": mx.get_peak_memory() // 2**20, "n": [len(S), len(L)]}
    (ROOT / "lat").mkdir(exist_ok=True); json.dump(out, open(ROOT / "lat" / f"{name}{'_auto' if auto else ''}.json", "w"), indent=1); print(name, out)
