"""Score out_stream/*/results.jsonl (+ parakeet/stream_*.jsonl from the Swift runner): final CER/WER vs reference.jsonl,
cue hit rates over the partials (what a live check would act on), time from utterance start to the first correct cue,
partial flips, noise text, per-step compute. Prints markdown (-> scores_stream.md)."""
import json
from collections import defaultdict
from clips import ROOT, load_clips
from score import err, words, is_machine, is_human, pct, mean

def q(v, p): v = sorted(v); return v[min(len(v) - 1, int(p * len(v)))] if v else None

def flips(ev):  # partial rewrote something it had shown (last word may still grow)
    n, prev = 0, []
    for _, _, t in ev:
        w = words(t)
        if prev and w[:len(prev) - 1] != prev[:-1]: n += 1
        if w: prev = w
    return n

import sys
STABLE = "--stable" in sys.argv  # a cue counts only once two consecutive partials both match (debounce)
ONLY = set(open(sys.argv[sys.argv.index("--ids") + 1]).read().split()) if "--ids" in sys.argv else None  # e.g. ref_ids.txt (Voxtral subset)
clips = {c["id"]: c for c in load_clips()}
ref = {r["id"]: r for r in map(json.loads, open(ROOT / "reference.jsonl"))}
runs = {p.parent.name: p.parent for p in sorted((ROOT / "out_stream").glob("*/results.jsonl")) if not p.parent.name.startswith("t_") and "__" not in p.parent.name}
f2 = lambda x: f"{x:.2f}" if x is not None else "–"
s1 = lambda x: f"{x:.2f}" if x is not None else "–"
print("| engine | CER | WER | CER hi/med | humans CER | machine cue | human cue | false machine on human | "
      "machine cue time p50 s | p90 | human cue time p50 s | p90 | flips/clip | clips with flip | noise text | compute ms per audio s | step ms p50 | p95 | RSS MB |")
print("|---" * 20 + "|")
for e, d in runs.items():
    R = {r["id"]: r for r in map(json.loads, open(d / "results.jsonl"))}
    nz = d.parent / (e + "__noise") / "results.jsonl"  # noise clips re-run without padding (padding pulled in neighbouring speech)
    if nz.exists(): R.update({r["id"]: r for r in map(json.loads, open(nz))})
    if ONLY: R = {i: r for i, r in R.items() if i in ONLY}
    if not R: continue
    meta = json.load(open(d / "meta.json")) if (d / "meta.json").exists() else {}
    rows = [(r, R[i]) for i, r in ref.items() if i in R]
    ce = lambda rs, u="c": mean([x for r, h in rs if (x := err(h["text"], r["text"], u)) is not None])
    calls = defaultdict(list)
    for i, r in R.items():
        if clips[i]["kind"] == "speech": calls[clips[i]["file"]].append((clips[i], r))
    mh, hh, fm, fh, tcue, th = [], [], [], [], [], []
    for f, cs in calls.items():
        lab = cs[0][0]["label"]; good = is_machine if lab == "machine" else is_human
        hit_at = lambda r, f: [ev[0] for k, ev in enumerate(r["events"]) if f(ev[2]) and ev[0] >= 0 and (not STABLE or (k > 0 and f(r["events"][k - 1][2])))]
        hits = [t for c, r in cs for t in hit_at(r, good)]  # a cue before the utterance starts is a guess
        (mh if lab == "machine" else hh).append(bool(hits))
        if hits: (tcue if lab == "machine" else th).append(min(hits))
        if lab == "human": fm.append(any(hit_at(r, is_machine) for c, r in cs))
        else: fh.append(any(hit_at(r, is_human) for c, r in cs))  # e.g. 'Yeah.' hallucinated on a short buffer
    sp = [r for i, r in R.items() if clips[i]["kind"] == "speech"]
    fl = [flips(r["events"]) for r in sp]
    noise = [r for i, r in R.items() if clips[i]["kind"] == "noise"]
    rtf = sum(e[1] for r in R.values() for e in r["events"]) / sum(clips[i]["end"] - clips[i]["start"] + 1.0 for i in R)  # approx window length
    print(f"| {e} | **{f2(ce(rows))}** | {f2(ce(rows, 'w'))} | {f2(ce([x for x in rows if x[0]['conf'] != 'low']))} | "
          f"{f2(ce([x for x in rows if clips[x[0]['id']]['label'] == 'human']))} | **{pct(mean(mh))}** | **{pct(mean(hh))}** | {pct(mean(fm))} | {pct(mean(fh))} | "
          f"**{s1(q(tcue, .5))}** | {s1(q(tcue, .9))} | **{s1(q(th, .5))}** | {s1(q(th, .9))} | {f2(mean(fl))} | {pct(mean([x > 0 for x in fl]))} | "
          f"{pct(mean([bool(words(r['text'])) for r in noise]))} | {rtf:.0f} | {meta.get('step_ms_p50', '–')} | {meta.get('step_ms_p95', '–')} | {meta.get('peak_rss_mb', '–')} |")
n_m = sum(1 for cs in {c["file"]: c for c in clips.values() if c["kind"] == "speech" and c["label"] == "machine"}.values())
n_h = sum(1 for cs in {c["file"]: c for c in clips.values() if c["kind"] == "speech" and c["label"] == "human"}.values())
print(f"\n{len(ref)} reference clips; {n_m} machine calls, {n_h} human calls with speech clips; "
      f"{sum(c['kind'] == 'noise' for c in clips.values())} noise clips. Cue = any partial or final of the call's utterances matches.")
