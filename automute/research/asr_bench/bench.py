"""Run one engine over every clip, warm, and write <engine>/results.jsonl + <engine>/meta.json.
Usage: .venv/bin/python bench.py turbo|parakeet|qwen3|nemotron [cc]"""
import json, resource, sys, time
from pathlib import Path
import numpy as np
import mlx.core as mx
from clips import ROOT, SR, load_clips, load_wav

class Turbo:  # same call as bridge.STT
    repo = "mlx-community/whisper-large-v3-turbo"
    def __init__(self):
        import mlx_whisper; self.m = mlx_whisper
    def __call__(self, a):
        r = self.m.transcribe(a, path_or_hf_repo=self.repo, condition_on_previous_text=False, temperature=0.0, verbose=None)
        return {"text": r["text"].strip(), "lang": r.get("language")}

class Parakeet:  # same call as bridge.Parakeet (parakeet-mlx, GPU); no language id
    repo = "mlx-community/parakeet-tdt-0.6b-v3"
    def __init__(self):
        from parakeet_mlx import from_pretrained
        from parakeet_mlx.audio import get_logmel
        self.m, self.mel = from_pretrained(self.repo), get_logmel
    def __call__(self, a):
        return {"text": self.m.generate(self.mel(mx.array(a), self.m.preprocessor_config))[0].text.strip(), "lang": None}

class Qwen3:
    repo = "mlx-community/Qwen3-ASR-0.6B-8bit"
    def __init__(self):
        from mlx_qwen3_asr import Session
        self.s = Session(self.repo)
    NAMES = {"en": "English", "de": "German", "fr": "French", "nl": "Dutch", "es": "Spanish", "it": "Italian", "pt": "Portuguese",
             "sv": "Swedish", "da": "Danish", "pl": "Polish", "cs": "Czech", "ar": "Arabic"}
    def __call__(self, a, lang=None):
        r = self.s.transcribe((a, SR), language=self.NAMES.get(lang))
        return {"text": r.text.strip(), "lang": r.language}

class Nemotron:
    """Cache-aware streaming: feed 160 ms chunks, drain after each, log when text appears (audio time + compute)."""
    repo, CHUNK = "mlx-community/nemotron-3.5-asr-streaming-0.6b-8bit", int(0.16 * SR)
    def __init__(self):
        from mlx_audio.stt import load
        from mlx_audio.stt.models.nemotron_asr.tokenizer import is_lang_tag
        self.m, self.is_tag = load(self.repo), is_lang_tag
        self.delay = 160
        try: self.m.create_streaming_session(transcription_delay_ms=160)
        except ValueError: self.delay = 320  # 3.5 multilingual may only ship 80/320/560/1120
    def _drain(self, s, lang):
        out = []
        while True:
            out += s.step(max_decode_tokens=10_000)
            piece = self.m.vocabulary[s._last_token] if s._last_token != self.m.blank_id else ""
            if lang[0] is None and self.is_tag(piece): lang[0] = piece.strip("<>")
            if s.done or (not s._encoded and not s._audio): return out
    LOCALES = {"en": "en-US", "de": "de-DE", "fr": "fr-FR", "nl": "nl-NL", "es": "es-ES", "it": "it-IT", "pt": "pt-BR",
               "sv": "sv-SE", "da": "da-DK", "no": "nb-NO", "pl": "pl-PL", "cs": "cs-CZ", "ar": "ar-AR"}
    def __call__(self, a, lang=None):
        s, lang, text, events = self.m.create_streaming_session(language=self.LOCALES.get(lang, "auto"), transcription_delay_ms=self.delay), [None], "", []
        for i in range(0, len(a), self.CHUNK):
            t = time.perf_counter(); s.feed(a[i:i + self.CHUNK]); d = "".join(self._drain(s, lang))
            ms = (time.perf_counter() - t) * 1000
            text += d; events.append([round(min(i + self.CHUNK, len(a)) / SR, 2), round(ms, 1), text])
        t = time.perf_counter(); s.close(); text += "".join(self._drain(s, lang)); final_ms = (time.perf_counter() - t) * 1000
        events.append([round(len(a) / SR, 2), round(final_ms, 1), text])
        return {"text": text.strip(), "lang": lang[0], "events": events, "final_ms": round(final_ms, 1),
                "chunk_ms": [e[1] for e in events[:-1]]}

if __name__ == "__main__":
    name, cc = sys.argv[1], sys.argv[2:] == ["cc"]  # cc: force language from the phone number's country
    eng_cls = {"turbo": Turbo, "parakeet": Parakeet, "qwen3": Qwen3, "nemotron": Nemotron}[name]
    if cc: name += "/cc"
    t = time.perf_counter(); eng = eng_cls(); load_s = time.perf_counter() - t
    clips = load_clips()
    for c in clips[:3]: eng(load_wav(c))  # warm
    out = ROOT / name; out.mkdir(parents=True, exist_ok=True)
    with open(out / "results.jsonl", "w") as fh:
        for c in clips:
            a = load_wav(c)
            t = time.perf_counter(); r = eng(a, c["cc_lang"]) if cc else eng(a); ms = (time.perf_counter() - t) * 1000
            fh.write(json.dumps({"id": c["id"], "ms": round(ms, 1), **r}, ensure_ascii=False) + "\n")
    meta = {"engine": name, "repo": eng.repo, "load_s": round(load_s, 1), "peak_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 2**20,
            "mlx_peak_mb": mx.get_peak_memory() // 2**20, "delay_ms": getattr(eng, "delay", None)}
    json.dump(meta, open(out / "meta.json", "w"), indent=1); print(meta)
