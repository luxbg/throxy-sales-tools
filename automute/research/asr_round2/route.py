"""Per-language routing: Whisper-base restricted LID (router_base.json, p >= 0.8 rule) picks a language L, a per-language
table picks the model, which runs forced to L. Candidates (<~200 ms per 1-3 s check): Qwen3-0.6B (q06_router), Canary-1B-v2
(canary_router), Qwen3-0.6B restricted hybrid (q06r: its own auto LID, forced to the
phone language only when off-list; forcing Qwen3 makes it write text on 74-78% of noise clips vs 17%), Parakeet v3 CoreML (no language input). End-to-end includes mis-routes. The table is tuned on one half of the
calls and scored on the other (2-fold by call), so every reported number is held-out.
Variant 'top2': when LID's top candidate has p < 0.8, also run the runner-up language's model (q06_alt / canary_alt) and keep
the output that has a cue (machine or human phrase); if both or neither, keep the router's pick.
Usage: ../asr_bench/.venv/bin/python route.py  (-> markdown on stdout)"""
import hashlib, json
from collections import defaultdict
from clips import ROOT, load_clips
from score import load_res, err, words, is_machine, is_human, pct, mean

clips = {c["id"]: c for c in load_clips()}
ref = {r["id"]: r for r in map(json.loads, open(ROOT / "reference.jsonl"))}
route = json.load(open(ROOT / "router_base.json"))
alt = json.load(open(ROOT / "route_alt.json")) if (ROOT / "route_alt.json").exists() else {}
res = load_res()
MODELS = {"q06r": "q06_rhyb", "q06": "q06_router", "canary": "canary_router", "parakeet": "parakeet_coreml"}
ALT = {"q06r": "q06_alt", "q06": "q06_alt", "canary": "canary_alt", "parakeet": "parakeet_coreml"}  # parakeet takes no language: same output
LANGS = {"q06": set("en de fr nl es it pt sv da pl cs ar fi".split()), "q06r": set("en de fr nl es it pt sv da pl cs ar fi".split()), "parakeet": set("en de fr nl es it pt sv da pl cs fi".split()),
         "canary": set("en de fr nl es it pt sv da pl cs fi".split())}
MS = {m: json.load(open(ROOT / "lat" / f"{n}.json"))["short_p50"] for m, n in (("q06", "q06"), ("canary", "canary"), ("parakeet", "parakeet_coreml"))}
LID_MS = 10
ms_of = lambda m, i: res[MODELS[m]][i]["ms"] if m == "q06r" else MS[m]  # q06r: measured (rhyb may run twice)
ROW = ["en", "de", "fr", "nl", "es", "pt", "it", "da", "sv"]
fold = lambda f: hashlib.md5(f.encode()).digest()[0] % 2
grp = lambda l: l if l in ROW else "other"
speech = [i for i, c in clips.items() if c["kind"] == "speech"]
noise = [i for i, c in clips.items() if c["kind"] == "noise"]

def clip_cue(i, text):  # clip-level: right cue for this clip's call label
    return (is_machine if clips[i]["label"] == "machine" else is_human)(text)

def pick_table(ids, nz=None):  # nz: also penalise text on noise clips routed to the group (cue rate - noise text rate)  # per routed-language group: best model by clip cue rate, tie -> lower CER; default for thin groups
    def score(m, xs):
        xs = [i for i in xs if route[i] in LANGS[m]]
        cue = mean([clip_cue(i, res[MODELS[m]][i]["text"]) for i in xs]) or 0
        ce = mean([e for i in xs if i in ref and (e := err(res[MODELS[m]][i]["text"], ref[i]["text"], "c")) is not None]) or 1
        nt = mean([bool(words(res[MODELS[m]][i]["text"])) for i in (nz or []) if grp(route[i]) == g_[0]]) or 0
        return (cue - (nt if nz is not None else 0), -ce)
    g_ = [None]
    default = max(MODELS, key=lambda m: score(m, ids))
    by = defaultdict(list)
    for i in ids: by[grp(route[i])].append(i)
    table = {}
    for g in ROW + ["other"]:
        xs = by.get(g, [])
        g_[0] = g
        ok = [m for m in MODELS if g == "other" or g in LANGS[m]]
        table[g] = max(ok, key=lambda m: score(m, xs)) if len(xs) >= 5 else (default if default in ok else "q06")
    return table, {g: len(by.get(g, [])) for g in ROW + ["other"]}

def run(table, i, top2):
    m = table[grp(route[i])] if route[i] in LANGS[table[grp(route[i])]] else "q06"
    out, ms = res[MODELS[m]][i]["text"], LID_MS + ms_of(m, i)
    if top2 and i in alt:
        m2 = table[grp(alt[i])] if alt[i] in LANGS[table[grp(alt[i])]] else "q06"
        if i in res.get(ALT[m2], {}):
            o2 = res[ALT[m2]][i]["text"]; cue = lambda t: is_machine(t) or is_human(t)
            if cue(o2) and not cue(out): out = o2
            # MLX models share the GPU (serial); Parakeet runs on the ANE in parallel
            ms += ms_of(m2, i) if "parakeet" not in (m, m2) else max(ms_of(m2, i) - ms_of(m, i), 0)
    return out, ms

def evaluate(get):  # get(i) -> (text, ms); same per-call cue aggregation as score.py
    calls = defaultdict(list)
    for i in speech: calls[clips[i]["file"]].append(i)
    mh, hh, fm, fh, ms = [], [], [], [], []
    for f, ids in calls.items():
        t = [get(i)[0] for i in ids]; m, h = any(map(is_machine, t)), any(map(is_human, t))
        if clips[ids[0]]["label"] == "machine": mh.append(m); fh.append(h)
        else: hh.append(h); fm.append(m)
    ce = mean([e for i in ref if (e := err(get(i)[0], ref[i]["text"], "c")) is not None])
    cel = {g: mean([e for i in ref if grp(ref[i]["lang"]) == g and (e := err(get(i)[0], ref[i]["text"], "c")) is not None]) for g in ROW}
    ms = sorted(get(i)[1] for i in speech)
    return {"m": mean(mh), "h": mean(hh), "fm": mean(fm), "fh": mean(fh), "noise": mean([bool(words(get(i)[0])) for i in noise]), "cer": ce,
            "ms50": ms[len(ms) // 2], "ms_mean": mean(ms), "n_h": len(hh), "n_m": len(mh), "cel": cel}

if __name__ == "__main__":
    f2 = lambda x: f"{x:.2f}" if x is not None else "–"
    tables = {}
    for k in (0, 1):  # tune on fold k, apply to the other fold
        tables[1 - k] = pick_table([i for i in speech if fold(clips[i]["file"]) == k])
        tables[("nz", 1 - k)] = pick_table([i for i in speech if fold(clips[i]["file"]) == k], [i for i in noise if fold(clips[i]["file"]) == k])
    print("## Routing table (tuned per half; held-out half uses the other half's table)\n")
    print("| routed language | " + " | ".join(ROW + ["other"]) + " |\n" + "|---" * 11 + "|")
    for k in (0, 1):
        t, n = tables[k]; print(f"| table used on half {k} | " + " | ".join(f"{t[g]} ({n[g]})" for g in ROW + ["other"]) + " |")
    for k in (0, 1):
        t, n = tables[("nz", k)]; print(f"| noise-aware table used on half {k} | " + " | ".join(f"{t[g]} ({n[g]})" for g in ROW + ["other"]) + " |")
    full, nfull = pick_table(speech)
    print("| **tuned on all (for deployment)** | " + " | ".join(f"**{full[g]}** ({nfull[g]})" for g in ROW + ["other"]) + " |")
    print("\n(n) = speech clips routed to that language in the tuning half. 'other' = no, pl, cs, ar, fi, unknown.\n")

    # per routed language: each candidate's clip-level cue rate and CER on all data (in-sample: for reading the table only)
    print("## Per routed language, each model forced to the routed language (all clips, in-sample)\n")
    print("| model | " + " | ".join(ROW) + " |\n|---" + "|---" * len(ROW) + "|")
    for m in MODELS:
        cells = []
        for g in ROW:
            xs = [i for i in speech if grp(route[i]) == g]
            cue = mean([clip_cue(i, res[MODELS[m]][i]["text"]) for i in xs])
            ce = mean([e for i in xs if i in ref and (e := err(res[MODELS[m]][i]["text"], ref[i]["text"], "c")) is not None])
            cells.append(f"{pct(cue)} / {f2(ce)}")
        print(f"| {m} (clip cue / CER) | " + " | ".join(cells) + " |")

    rows = {"Qwen3-0.6B rhyb (single model, baseline)": lambda i: (res["q06_rhyb"][i]["text"], res["q06_rhyb"][i]["ms"]),
            "Canary + Whisper-base router (single model)": lambda i: (res["canary_router"][i]["text"], LID_MS + MS["canary"]),
            "Parakeet v3 CoreML (single model, no LID)": lambda i: (res["parakeet_coreml"][i]["text"], MS["parakeet"]),
            "Routed (held-out)": lambda i: run(tables[fold(clips[i]["file"])][0], i, False),
            "Routed + top-2 when p < 0.8 (held-out)": lambda i: run(tables[fold(clips[i]["file"])][0], i, True),
            "Routed, noise-aware table (held-out)": lambda i: run(tables[("nz", fold(clips[i]["file"]))][0], i, False),
            "Routed, noise-aware + top-2 (held-out)": lambda i: run(tables[("nz", fold(clips[i]["file"]))][0], i, True)}
    print("\n## End-to-end (mis-routes included; every routed number is held-out)\n")
    print("| pipeline | machine cue | human cue | false machine on human | false human on machine | noise text | CER | ms p50 per check | ms mean | " +
          " | ".join(f"CER {g}" for g in ROW) + " |\n" + "|---" * (10 + len(ROW)) + "|")
    for name, get in rows.items():
        if "top-2" in name and not alt: continue
        r = evaluate(get)
        print(f"| {name} | **{pct(r['m'])}** | **{pct(r['h'])}** | {pct(r['fm'])} | {pct(r['fh'])} | {pct(r['noise'])} | {f2(r['cer'])} | {r['ms50']:.0f} | {r['ms_mean']:.0f} | "
              + " | ".join(f2(r["cel"][g]) for g in ROW) + " |")
    r = evaluate(rows["Routed (held-out)"])
    print(f"\n{r['n_m']} machine calls, {r['n_h']} human calls (small: one human call = {100 / r['n_h']:.1f} points). "
          f"Router accuracy on labelled speech: see REPORT (85% at p >= 0.8). Unsure clips (top p < 0.8): {len(alt)}. "
          "Latency = 10 ms LID + each model's 1-3 s p50 (lat/*.json); baseline row uses its measured per-clip ms.")
