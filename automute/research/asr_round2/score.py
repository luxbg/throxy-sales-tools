"""Score every out/<engine>/results.jsonl: CER/WER vs reference.jsonl (per ref language), cue hit rates on all clean calls,
hallucination on noise clips, latency from lat/<engine>.json. Prints markdown (-> scores.md)."""
import importlib.util, json, statistics
from collections import defaultdict
from clips import A, CANDS, ROOT, load_clips

_s = importlib.util.spec_from_file_location("bench_score", A / "asr_bench/score.py"); S = importlib.util.module_from_spec(_s)
_s.loader.exec_module(S)
err, words, is_machine, is_human, app_kept, pct, q = S.err, S.words, S.is_machine, S.is_human, S.app_kept, S.pct, S.q

def mean(v): return sum(v) / len(v) if v else None

def load_res():
    res, clips_ = {}, {c["id"]: c for c in load_clips()}
    for p in sorted((ROOT / "out").glob("*/results.jsonl")):
        res[p.parent.name] = {r["id"]: r for r in map(json.loads, open(p))}
    pk = ROOT / "parakeet/coreml/results.jsonl"
    if pk.exists(): res["parakeet_coreml"] = {r["id"]: r for r in map(json.loads, open(pk))}
    for k in ("q06", "q17"):  # hybrid: auto, but off-list language -> forced run (as asr_bench)
        if k in res and f"{k}_auto" in res:
            OK = {"English", "German", "French", "Dutch", "Spanish", "Italian", "Portuguese", "Swedish", "Danish", "Polish", "Czech", "Arabic"}
            a, f = res[f"{k}_auto"], res[k]
            res[f"{k}_hybrid"] = {i: (r if r["lang"] in OK or not words(r["text"]) or i not in f else {**f[i], "ms": r["ms"] + f[i]["ms"]}) for i, r in a.items()}
            # restricted hybrid: keep auto only if its language is plausible for the phone country (CANDS), else forced run
            N = {"English": "en", "German": "de", "French": "fr", "Dutch": "nl", "Spanish": "es", "Italian": "it", "Portuguese": "pt", "Swedish": "sv", "Danish": "da", "Polish": "pl", "Czech": "cs", "Arabic": "ar"}
            res[f"{k}_rhyb"] = {i: (r if not words(r["text"]) or not clips_[i]["cc_lang"] or N.get(r["lang"]) in CANDS.get(clips_[i]["cc_lang"], ["en"]) or i not in f
                                   else {**f[i], "ms": r["ms"] + f[i]["ms"]}) for i, r in a.items()}
    return res

if __name__ == "__main__":
    clips = {c["id"]: c for c in load_clips()}
    ref = {r["id"]: r for r in map(json.loads, open(ROOT / "reference.jsonl"))} if (ROOT / "reference.jsonl").exists() else {}
    res = load_res()
    lat = {p.stem: json.load(open(p)) for p in (ROOT / "lat").glob("*.json")} if (ROOT / "lat").exists() else {}
    full = {e: R for e, R in res.items() if not e.endswith("_ref") and len(R) >= 0.95 * len(clips)}  # complete runs only

    langs = sorted({r["lang"] for r in ref.values()}, key=lambda l: -sum(r["lang"] == l for r in ref.values()))
    print(f"## Accuracy vs reference ({len(ref)} clips; high+med confidence only in brackets)\n")
    print("| engine | n | CER | WER | CER [hi/med] | humans CER | " + " | ".join(f"{l} ({sum(r['lang'] == l for r in ref.values())})" for l in langs) + " |")
    print("|---" * (6 + len(langs)) + "|")
    for e, R in res.items():
        rows = [(r, R[i]) for i, r in ref.items() if i in R]
        if len(rows) < len(ref) * 0.9: continue
        ce = lambda rs: mean([x for r, h in rs if (x := err(h["text"], r["text"], "c")) is not None])
        we = lambda rs: mean([x for r, h in rs if (x := err(h["text"], r["text"], "w")) is not None])
        f2 = lambda x: f"{x:.2f}" if x is not None else "–"
        cells = [f2(ce([x for x in rows if x[0]["lang"] == l])) for l in langs]
        print(f"| {e} | {len(rows)} | **{f2(ce(rows))}** | {f2(we(rows))} | {f2(ce([x for x in rows if x[0]['conf'] != 'low']))} | "
              f"{f2(ce([x for x in rows if clips[x[0]['id']]['label'] == 'human']))} | " + " | ".join(cells) + " |")

    calls = defaultdict(list)
    for c in clips.values(): calls[c["file"]].append(c)
    print("\n## Cues on all clean calls (machine cue on machine calls / human cue on human calls)\n")
    print("| engine | utterances: machine cue | voicemail | screener | carrier | ivr | human cue | false machine on human | "
          "first 3 s window: machine cue | human cue | false machine on human | noise: text | noise after app filter |")
    print("|---" * 14 + "|")
    for e, R in full.items():
        def cue(kind):
            hit, hh, fm = defaultdict(list), [], []
            for f, cs in calls.items():
                cs = [c for c in cs if c["kind"] == kind and c["id"] in R]
                if not cs: continue
                t = [R[c["id"]]["text"] for c in cs]; m, h = any(map(is_machine, t)), any(map(is_human, t))
                if cs[0]["label"] == "machine": hit[cs[0]["sub"]].append(m); hit["all"].append(m)
                else: hh.append(h); fm.append(m)
            return hit, hh, fm
        hit, hh, fm = cue("speech"); w, wh, wf = cue("win3")
        if not hit["all"]: continue
        noise = [R[i]["text"] for i, c in clips.items() if c["kind"] == "noise" and i in R]
        print(f"| {e} | **{pct(mean(hit['all']))}** | " + " | ".join(pct(mean(hit[s])) for s in ("voicemail", "screener", "carrier", "ivr")) +
              f" | **{pct(mean(hh))}** | {pct(mean(fm))} | {pct(mean(w['all']))} | {pct(mean(wh))} | {pct(mean(wf))} | "
              f"{pct(mean([bool(words(t)) for t in noise]))} | {pct(mean([bool(words(t)) and app_kept(t) for t in noise]))} |")
    n_h = sum(1 for cs in calls.values() if cs[0]["label"] == "human" and any(c["kind"] == "speech" for c in cs))
    n_m = sum(1 for cs in calls.values() if cs[0]["label"] == "machine" and any(c["kind"] == "speech" for c in cs))
    print(f"\nCalls with speech clips: {n_m} machine, {n_h} human. Noise clips: {sum(c['kind'] == 'noise' for c in clips.values())}.")

    if lat:
        print("\n## Latency (warm, M3 Pro, nothing else running; ms)\n\n| engine | 1-3 s p50 | 1-3 s p95 | 10 s p50 | 10 s p95 | load s | peak RSS MB | MLX/GPU peak MB |\n|---|---|---|---|---|---|---|---|")
        for e, L in lat.items():
            print(f"| {e} | {L['short_p50']:.0f} | {L['short_p95']:.0f} | {L['long_p50']:.0f} | {L['long_p95']:.0f} | {L['load_s']:.1f} | {L['rss_mb']} | {L.get('mlx_mb', '–')} |")
