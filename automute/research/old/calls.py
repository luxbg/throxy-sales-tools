"""Calls from the dialer's end-call sound (wideband chime, template-matched in the call audio) -> calls.jsonl.
Each call runs from one end sound to the next. Phone + inbound come from the screens.jsonl OCR rows inside it;
labels carry over from labels_ocr.jsonl (the earlier OCR-boundary labels) by largest overlap, else 'unlabeled'."""
import json, re, datetime as D
from pathlib import Path
import numpy as np

HERE = Path(__file__).parent
STUDY = HERE.resolve().parents[2] / "shift-study"
sec = lambda t: (lambda h, m, s: h * 3600 + m * 60 + s)(*map(int, t.split(":")))
hms = lambda x: str(D.timedelta(seconds=x)).split(".")[0] + (f".{int(round(x % 1 * 10)) % 10}")

def end_sounds(audio, thr=0.6):
    """Start times (s on the audio timeline) of the end-call chime."""
    from scipy.signal import fftconvolve
    tpl = np.load(HERE / "endcall_template.npy"); tpl = tpl - tpl.mean(); tpl /= np.linalg.norm(tpl); n = len(tpl)
    num = fftconvolve(audio, tpl[::-1], mode="valid")
    c = np.concatenate([[0], np.cumsum(audio.astype(np.float64) ** 2)])
    e = np.sqrt(c[n:] - c[:-n])[: len(num)]
    floor = 0.003 * np.sqrt(n)  # ignore near-silence, where normalising blows up
    ncc = np.where(e > floor, num / np.maximum(e, floor), 0)
    hits = []
    for j in np.where(ncc > thr)[0]:
        if hits and j - hits[-1][0] < 16000:
            if ncc[j] > hits[-1][1]: hits[-1] = (j, ncc[j])
        else: hits.append((j, ncc[j]))
    return [j / 16000 for j, _ in hits], n / 16000

def ocr_rows():
    cur = []
    for line in open(STUDY / "screens.jsonl"):
        r = json.loads(line)
        if "full" in r: cur = list(r["full"])
        else:
            gone = set(r["gone"]); cur = [x for x in cur if x not in gone] + r["new"]
        f = " | ".join(cur)
        ph = re.findall(r"\+\d{9,14}", f.replace(" ", ""))
        yield sec(r["t"]), ph[0] if ph else None, "INBOUND" in f

if __name__ == "__main__":
    from replay import load_shift
    audio, t0 = load_shift("call")
    hits, tlen = end_sounds(audio)
    json.dump([round(t0 + h, 2) for h in hits], open(HERE / "endsounds.json", "w"))
    rows = list(ocr_rows())
    old = [json.loads(l) for l in open(HERE / "calls_ocr.jsonl")]
    oldlab = {l["id"]: l for l in map(json.loads, open(HERE / "labels_ocr.jsonl"))}
    bounds = [0.0] + [h + tlen for h in hits]
    ends = hits + [len(audio) / 16000]
    calls, labels = [], []
    for a, b in zip(bounds, ends):
        if b - a < 1.0: continue
        A, B = t0 + a, t0 + b
        inside = [(ph, inb) for t, ph, inb in rows if A - 1 <= t <= B + 1 and ph]
        phone = max(set(p for p, _ in inside), key=[p for p, _ in inside].count) if inside else None
        inbound = sum(i for _, i in inside) * 2 > len(inside) if inside else False
        ov = lambda o: max(0, min(B, sec(o["end"])) - max(A, sec(o["connect"])))
        best = max(old, key=ov); lab = oldlab[best["id"]] if ov(best) >= 0.5 * min(B - A, sec(best["end"]) - sec(best["connect"])) else None
        cid = len(calls)
        calls.append({"id": cid, "phone": phone, "connect": hms(A), "end": hms(B), "inbound": inbound,
                      "ocr_id": best["id"] if lab else None})
        labels.append({"id": cid, "label": lab["label"] if lab else "unlabeled", "note": (lab or {}).get("note", ""),
                       "from_ocr_call": best["id"] if lab else None})
    with open(HERE / "calls.jsonl", "w") as f: f.writelines(json.dumps(c) + "\n" for c in calls)
    with open(HERE / "labels.jsonl", "w") as f: f.writelines(json.dumps(l, ensure_ascii=False) + "\n" for l in labels)
    import collections
    print(len(hits), "end sounds ->", len(calls), "calls;", collections.Counter(l["label"] for l in labels))
