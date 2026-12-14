"""Clean clip set: asr_bench's cut (turbo VAD utterances in first 10 s + noise spans), restricted to e2e/clean_calls.json
(calls before 20:25 on 2026-11-27; 20:25-20:39 have capture clicks). Also writes 'win' clips = first 3 s and 6 s of each
call from the 1 s pre-roll (what the live 1 s ticks actually see). Writes clips/<id>.wav + clips.jsonl."""
import json
from pathlib import Path
ROOT = Path(__file__).resolve().parent
A = ROOT.parent
import importlib.util  # asr_bench/clips.py has the same module name
_s = importlib.util.spec_from_file_location("bench_clips", A / "asr_bench/clips.py"); _m = importlib.util.module_from_spec(_s); _s.loader.exec_module(_m)
SR, country_lang, read, write = _m.SR, _m.country_lang, _m.read, _m.write

# phone country -> languages actually spoken (Canada, Belgium, Switzerland, Lux are multilingual; English everywhere)
CANDS = {"en": ["en", "fr"], "nl": ["nl", "en", "fr"], "de": ["de", "en", "fr"], "fr": ["fr", "en"], "sv": ["sv", "en"],
         "da": ["da", "en"], "no": ["no", "en"], "es": ["es", "en"], "it": ["it", "en"], "pt": ["pt", "en"], "pl": ["pl", "en"],
         "fi": ["fi", "sv", "en"], "is": ["is", "en"], "cs": ["cs", "en"], "ar": ["ar", "en"]}

def load_clips(): return [json.loads(l) for l in open(ROOT / "clips.jsonl")]
def load_wav(c): return read(ROOT / "clips" / f"{c['id']}.wav").astype("float32") / 32768

if __name__ == "__main__":
    clean = json.load(open(A / "e2e/clean_calls.json"))
    old = [json.loads(l) for l in open(A / "asr_bench/clips.jsonl")]
    labels = {(l := json.loads(x))["file"]: l for x in open(A / "amd_eval/labels.jsonl")}
    (ROOT / "clips").mkdir(exist_ok=True)
    out = []
    for c in old:
        if c["file"] not in clean: continue
        pcm = read(A / "asr_bench/clips" / f"{c['id']}.wav")
        write(ROOT / "clips" / f"{c['id']}.wav", pcm); out.append(c)
    for f in sorted(clean):  # live-like windows: whole call start incl. pre-roll
        lab = labels[f]
        if lab["label"] not in ("human", "machine") or lab["ann"]: continue
        pcm = read(A.parent / "live_calls" / f)
        for w in (3, 6):
            if len(pcm) < (w - 0.5) * SR: continue
            cid = f"w{w}_{lab['i']:03d}"
            write(ROOT / "clips" / f"{cid}.wav", pcm[:w * SR])
            out.append({"id": cid, "file": f, "label": lab["label"], "sub": lab["sub"], "lang": lab["lang"],
                        "cc_lang": country_lang(f), "kind": f"win{w}", "start": 0.0, "end": min(w, len(pcm) / SR), "turbo_ref": None})
    with open(ROOT / "clips.jsonl", "w") as fh:
        for c in out: fh.write(json.dumps(c, ensure_ascii=False) + "\n")
    from collections import Counter
    print(len(out), Counter(c["kind"] for c in out), "calls", len({c["file"] for c in out}))
