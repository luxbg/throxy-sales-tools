"""Streaming bench: feed each speech/noise clip (speech: call audio from 0.3 s before the clip to 0.7 s after; noise: exact span) in real-time chunks,
log every partial. Real time is simulated without sleeping: chunk k arrives at its audio end time, is processed when the
engine is free, ready = max(arrival, previous ready) + measured compute. Times in events are seconds from clip (utterance) start.
Usage: ../asr_bench/.venv/bin/python stream.py <engine> [--chunk ms] [--delay ms] [--hop ms] [--min s] [--mode cc|auto|rhyb] [--ids f] [--kind speech,noise] [--tag t]
Engines: nemo (Nemotron 3.5 streaming MLX), voxtral (Voxtral Mini 4B Realtime MLX 4-bit),
         pq06 / pcanary (pseudo-streaming: Qwen3-0.6B / Canary-1B-v2 re-run on the growing buffer every --hop ms)
Output: out_stream/<tag>/results.jsonl {id, text, lang, events: [[ready_s, compute_ms, partial_text]]} + meta.json"""
import json, resource, sys, time
import numpy as np
import mlx.core as mx
from clips import A, CANDS, ROOT, SR, load_clips, read

PRE, POST = 0.3, 0.7
def arg(k, d): return type(d)(sys.argv[sys.argv.index(k) + 1]) if k in sys.argv else d

class Session:  # cache-aware / realtime models with feed/step/close (mlx_audio StreamingSession)
    LOCALES = {"en": "en-US", "de": "de-DE", "fr": "fr-FR", "nl": "nl-NL", "es": "es-ES", "it": "it-IT", "pt": "pt-BR",
               "sv": "sv-SE", "da": "da-DK", "no": "nb-NO", "pl": "pl-PL", "cs": "cs-CZ", "ar": "ar-AR", "fi": "fi-FI"}
    def __init__(self, repo, delay, mode):
        from mlx_audio.stt import load
        self.m, self.repo, self.delay, self.mode, self.nemo = load(repo), repo, delay, mode, "nemotron" in repo
        if self.nemo:
            from mlx_audio.stt.models.nemotron_asr.tokenizer import is_lang_tag; self.is_tag = is_lang_tag
    def _new(self, lang):
        if not self.nemo: return self.m.create_streaming_session(transcription_delay_ms=self.delay)
        return self.m.create_streaming_session(language=self.LOCALES.get(lang, "auto") if lang else "auto", transcription_delay_ms=self.delay)
    def _drain(self, s, st):
        while True:
            d = s.step(max_decode_tokens=64); st["text"] += "".join(d)
            if self.nemo:
                piece = self.m.vocabulary[s._last_token] if s._last_token != self.m.blank_id else ""
                if st["lang"] is None and self.is_tag(piece): st["lang"] = piece.strip("<>")[:2]
                if s.done or (not s._encoded and not s._audio): return
            elif s.done or not d: return
    def run(self, chunks, cc):
        # rhyb: auto session + forced-cc session side by side; show auto text while its language tag is plausible for cc
        modes = {"cc": [cc], "auto": [None], "rhyb": [None, cc]}[self.mode]
        ss = [(self._new(l), {"text": "", "lang": None}) for l in modes]
        out = []
        for k, ch in enumerate(chunks + [None]):
            t = time.perf_counter()
            for s, st in ss:
                s.feed(ch) if ch is not None else s.close(); self._drain(s, st)
                if ch is None:
                    while not s.done: self._drain(s, st)
            ms = (time.perf_counter() - t) * 1000
            a, = ss[:1]; text = a[1]["text"]
            if self.mode == "rhyb" and cc and a[1]["lang"] not in CANDS.get(cc, ["en"]): text = ss[1][1]["text"]
            out.append((ms, text.strip(), a[1]["lang"]))
        return out

class Pseudo:  # batch model re-run on the whole buffer so far
    def __init__(self, name, mode):
        import bench
        self.e = bench.ENGINES[name](); self.repo, self.mode, self.qwen = self.e.repo, mode, name.startswith("q")
        self.router = json.load(open(ROOT / "router_base.json"))
        self.N = {v: k for k, v in bench.NAMES.items()}
    def __call__(self, a, cc, cid):
        if not self.qwen: return self.e(a, self.router.get(cid, cc) if self.mode == "router" else cc)  # router: whole-clip LID (optimistic)
        if self.mode == "cc": return self.e(a, cc)
        r = self.e(a)
        if self.mode == "rhyb" and r["text"] and cc and self.N.get(r["lang"]) not in CANDS.get(cc, ["en"]): r = self.e(a, cc)
        return r

if __name__ == "__main__":
    name = sys.argv[1]; chunk_ms, delay, hop, mode = arg("--chunk", 160), arg("--delay", 0), arg("--hop", 250), arg("--mode", "")
    ids = set(open(sys.argv[sys.argv.index("--ids") + 1]).read().split()) if "--ids" in sys.argv else None
    t = time.perf_counter()
    if name == "nemo": eng = Session("mlx-community/nemotron-3.5-asr-streaming-0.6b-8bit", delay or 320, mode or "rhyb")
    elif name == "voxtral": eng = Session("mlx-community/Voxtral-Mini-4B-Realtime-2602-4bit", delay or 480, "auto")
    else: eng = Pseudo(name[1:], mode or ("rhyb" if name == "pq06" else "router"))
    load_s = time.perf_counter() - t
    tag = arg("--tag", name)
    kinds = arg("--kind", "speech,noise").split(",")
    clips = [c for c in load_clips() if c["kind"] in kinds and (ids is None or c["id"] in ids)]
    out = ROOT / "out_stream" / tag; out.mkdir(parents=True, exist_ok=True)
    calls, all_ms = {}, []
    with open(out / "results.jsonl", "w") as fh:
        for n, c in enumerate(clips):
            pcm = calls.get(c["file"])
            if pcm is None: calls = {c["file"]: (pcm := read(A.parent / "live_calls" / c["file"]).astype("float32") / 32768)}
            pre, post = (PRE, POST) if c["kind"] == "speech" else (0, 0)  # noise clips sit between utterances: padding would pull speech in
            s0 = max(0, int((c["start"] - pre) * SR)); a = pcm[s0:min(len(pcm), int((c["end"] + post) * SR))]
            off = c["start"] - s0 / SR  # audio time -> seconds from utterance start
            ev, ready = [], 0.0
            if isinstance(eng, Session):
                C = int(chunk_ms / 1000 * SR); chunks = [a[i:i + C] for i in range(0, len(a), C)]
                if n == 0:
                    for _ in range(2): eng.run(chunks, c["cc_lang"])  # warm
                for k, (ms, text, lang) in enumerate(eng.run(chunks, c["cc_lang"])):
                    arrive = min((k + 1) * C, len(a)) / SR; ready = max(arrive, ready) + ms / 1000
                    ev.append([round(ready - off, 3), round(ms, 1), text]); all_ms.append(ms) if k < len(chunks) else None
            else:
                if n == 0:
                    for _ in range(2): eng(a, c["cc_lang"], c["id"])
                H, T = hop / 1000, len(a) / SR; tt = max(H, arg("--min", 0.0))  # --min: first decode only once this much audio is buffered
                while True:
                    tt = min(tt, T); x = time.perf_counter(); r = eng(a[:int(tt * SR)], c["cc_lang"], c["id"]); ms = (time.perf_counter() - x) * 1000
                    ready = tt + ms / 1000; ev.append([round(ready - off, 3), round(ms, 1), r["text"]]); all_ms.append(ms); lang = r["lang"]
                    if tt >= T: break
                    tt = max(tt + H, np.ceil(ready / H) * H)
            fh.write(json.dumps({"id": c["id"], "text": ev[-1][2], "lang": lang, "events": ev}, ensure_ascii=False) + "\n"); fh.flush()
    q = np.percentile(all_ms, [50, 95])
    meta = {"engine": tag, "repo": eng.repo, "chunk_ms": chunk_ms, "delay_ms": delay or getattr(eng, "delay", None), "hop_ms": hop,
            "mode": getattr(eng, "mode", None), "load_s": round(load_s, 1), "step_ms_p50": round(q[0], 1), "step_ms_p95": round(q[1], 1),
            "peak_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 2**20, "mlx_peak_mb": mx.get_peak_memory() // 2**20}
    json.dump(meta, open(out / "meta.json", "w"), indent=1); print(meta)
