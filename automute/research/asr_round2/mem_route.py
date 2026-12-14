"""Memory of the routed set loaded together in one process (Whisper-base LID + Qwen3-0.6B + Canary-1B-v2), warm on 20 clips.
Parakeet CoreML runs in its own Swift process (~0.1 GB RSS + ANE, see lat/parakeet_coreml.json). Usage: ../asr_bench/.venv/bin/python mem_route.py"""
import resource
import mlx.core as mx
import bench
from clips import load_clips, load_wav
from lid import LID

lid, q, c = LID("base"), bench.ENGINES["q06"](), bench.ENGINES["canary"]()
for x in [x for x in load_clips() if x["kind"] == "speech"][:20]:
    a = load_wav(x); p = lid(a, x["cc_lang"]); l = max(p, key=p.get); q(a, l); c(a, l)
print({"peak_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 2**20, "mlx_active_mb": mx.get_active_memory() // 2**20,
       "mlx_peak_mb": mx.get_peak_memory() // 2**20})
