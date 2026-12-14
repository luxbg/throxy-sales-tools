"""Cut the shared clip set: turbo VAD utterances in the first 10 s of every scored call, plus noise-only spans.
Writes clips/<id>.wav (16 kHz int16 mono) and clips.jsonl. Run once with any python3 (stdlib + numpy)."""
import json, re, wave
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent
A = ROOT.parent
SR, WINDOW = 16000, 10.0
CC = {"1": "en", "44": "en", "353": "en", "61": "en", "49": "de", "43": "de", "41": "de", "31": "nl", "32": "nl",
      "33": "fr", "352": "fr", "34": "es", "52": "es", "39": "it", "351": "pt", "55": "pt", "46": "sv", "45": "da",
      "47": "no", "48": "pl", "420": "cs", "354": "is", "358": "fi", "971": "ar", "966": "ar"}

def country_lang(file):
    m = re.search(r"_\+(\d+)\.wav$", file)
    d = m.group(1) if m else ""
    for n in (3, 2, 1):
        if d[:n] in CC: return CC[d[:n]]
    return None

def read(path):
    with wave.open(str(path)) as w:
        assert w.getframerate() == SR and w.getnchannels() == 1 and w.getsampwidth() == 2
        return np.frombuffer(w.readframes(w.getnframes()), np.int16)

def write(path, pcm):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())

def load_clips():
    return [json.loads(l) for l in open(ROOT / "clips.jsonl")]

def load_wav(clip):  # float32 [-1, 1]
    return read(ROOT / "clips" / f"{clip['id']}.wav").astype(np.float32) / 32768

if __name__ == "__main__":
    labels = [json.loads(l) for l in open(A / "amd_eval/labels.jsonl")]
    trans = {(t := json.loads(l))["file"]: t for l in open(A / "amd_eval/transcripts.jsonl")}
    (ROOT / "clips").mkdir(exist_ok=True)
    out = []
    for lab in labels:
        if lab["label"] not in ("human", "machine") or lab["ann"]: continue
        f = lab["file"]; pcm = read(A.parent / "live_calls" / f)
        base = {"file": f, "label": lab["label"], "sub": lab["sub"], "lang": lab["lang"], "cc_lang": country_lang(f)}
        utts = [u for u in trans[f]["utts"] if u["start"] < WINDOW]
        spans = []
        if lab["sub"] == "silence":  # whole call is noise
            spans.append(("noise", 0.0, min(len(pcm) / SR, 5.0), None))
        else:
            for u in utts:
                s, e = max(0.0, u["start"]), min(u["end"], len(pcm) / SR)
                if e - s >= 0.3: spans.append(("speech", s, e, u["text"]))
            prev = 0.0  # gaps >= 1 s between utterances inside the window
            for u in utts + [{"start": min(WINDOW, len(pcm) / SR), "end": 0}]:
                if u["start"] - prev >= 1.0: spans.append(("noise", prev + 0.1, min(u["start"] - 0.1, prev + 3.1), None))
                prev = max(prev, u["end"])
        for k, (kind, s, e, text) in enumerate(spans):
            cid = f"{lab['i']:03d}_{k}"
            write(ROOT / "clips" / f"{cid}.wav", pcm[int(s * SR):int(e * SR)])
            out.append({"id": cid, **base, "kind": kind, "start": round(s, 2), "end": round(e, 2), "turbo_ref": text})
    with open(ROOT / "clips.jsonl", "w") as fh:
        for c in out: fh.write(json.dumps(c, ensure_ascii=False) + "\n")
    print(len(out), "clips:", sum(c["kind"] == "speech" for c in out), "speech,", sum(c["kind"] == "noise" for c in out), "noise")
