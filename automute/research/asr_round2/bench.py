"""Run one engine over clips.jsonl (warm, sequential) -> out/<name>/results.jsonl + meta.json.
Usage: ../asr_bench/.venv/bin/python bench.py <engine> [cc|auto] [--ids file] [--lang id->lang.json] [--tag outname]
(cc = force phone-country language; --lang = force per-clip language, e.g. router_base.json or ref_lang.json)
Engines: v3 turbo q06 q17 canary cohere voxtral"""
import json, resource, sys, time
import numpy as np
import mlx.core as mx
from clips import ROOT, SR, load_clips, load_wav

NAMES = {"en": "English", "de": "German", "fr": "French", "nl": "Dutch", "es": "Spanish", "it": "Italian", "pt": "Portuguese",
         "sv": "Swedish", "da": "Danish", "pl": "Polish", "cs": "Czech", "ar": "Arabic", "fi": "Finnish"}

class Whisper:
    def __init__(self, repo):
        import mlx_whisper; self.m, self.repo = mlx_whisper, repo
    def __call__(self, a, lang=None):
        r = self.m.transcribe(a, path_or_hf_repo=self.repo, language=lang, condition_on_previous_text=False, temperature=0.0, verbose=None)
        return {"text": r["text"].strip(), "lang": r.get("language")}

class Qwen3:
    def __init__(self, repo):
        from mlx_qwen3_asr import Session
        self.s, self.repo = Session(repo), repo
    def __call__(self, a, lang=None):
        r = self.s.transcribe((a, SR), language=NAMES.get(lang))
        return {"text": r.text.strip(), "lang": r.language}

class MlxAudio:  # canary / cohere / voxtral via mlx_audio; no LID -> unsupported or unknown language falls back to en
    def __init__(self, repo, langs, kw):
        from mlx_audio.stt import load
        self.m, self.repo, self.langs, self.kw = load(repo), repo, langs, kw
    def __call__(self, a, lang=None):
        l = lang if lang in self.langs else "en"
        if "voxtral" in self.repo:  # its HF processor only takes a file path; temp wav write is ~1 ms
            import tempfile; from clips import write
            p = tempfile.gettempdir() + "/vox.wav"; write(p, (a * 32767).astype(np.int16)); a = p
        else: a = mx.array(a)
        r = self.m.generate(a, **{k: l for k in self.kw})
        return {"text": r.text.strip(), "lang": l}

CANARY = set("bg hr cs da nl en et fi fr de el hu it lv lt mt pl pt ro sk sl es sv ru uk".split())
COHERE = set("ar de el en es fr it ja ko nl pl pt vi zh".split())
VOXTRAL = set("en es fr pt hi de nl it".split())
ENGINES = {
    "v3": lambda: Whisper("mlx-community/whisper-large-v3-mlx"),
    "turbo": lambda: Whisper("mlx-community/whisper-large-v3-turbo"),
    "q06": lambda: Qwen3("mlx-community/Qwen3-ASR-0.6B-8bit"),
    "q17": lambda: Qwen3("mlx-community/Qwen3-ASR-1.7B-8bit"),
    "canary": lambda: MlxAudio("Mediform/canary-1b-v2-mlx-q8", CANARY, ["source_lang", "target_lang"]),
    "cohere": lambda: MlxAudio("beshkenadze/cohere-transcribe-03-2026-mlx-fp16", COHERE, ["language"]),
    "voxtral": lambda: MlxAudio("mzbac/voxtral-mini-3b-8bit", VOXTRAL, ["language"]),
}

if __name__ == "__main__":
    name, mode = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].startswith("--") else "cc")
    ids = set(open(sys.argv[sys.argv.index("--ids") + 1]).read().split()) if "--ids" in sys.argv else None
    langmap = json.load(open(sys.argv[sys.argv.index("--lang") + 1])) if "--lang" in sys.argv else None  # id -> lang (reference run)
    t = time.perf_counter(); eng = ENGINES[name](); load_s = time.perf_counter() - t
    clips = [c for c in load_clips() if ids is None or c["id"] in ids]
    for c in clips[:3]: eng(load_wav(c), c["cc_lang"])  # warm
    tag = name + ("" if mode == "cc" else f"_{mode}") + ("_ref" if langmap else "")
    if "--tag" in sys.argv: tag = sys.argv[sys.argv.index("--tag") + 1]
    out = ROOT / "out" / tag; out.mkdir(parents=True, exist_ok=True)
    with open(out / "results.jsonl", "w") as fh:
        for c in clips:
            a = load_wav(c); lang = langmap.get(c["id"]) if langmap else (c["cc_lang"] if mode == "cc" else None)
            t = time.perf_counter(); r = eng(a, lang); ms = (time.perf_counter() - t) * 1000
            fh.write(json.dumps({"id": c["id"], "ms": round(ms, 1), "dur": round(len(a) / SR, 2), **r}, ensure_ascii=False) + "\n"); fh.flush()
    meta = {"engine": tag, "repo": eng.repo, "load_s": round(load_s, 1), "peak_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 2**20,
            "mlx_peak_mb": mx.get_peak_memory() // 2**20}
    json.dump(meta, open(out / "meta.json", "w"), indent=1); print(meta)
