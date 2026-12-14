"""Score scores/<model>.jsonl against labels.jsonl -> printed markdown tables (pasted into REPORT.md).
Live rule simulated per call, first hit wins and locks (like live.py):
  steps before speech onset + 0.5 s are ignored (no speech yet);
  p >= tm -> MACHINE (hang up)   p <= TH -> HUMAN (unmute)   still undecided at the last step -> HUMAN.
Silence calls (no speech) can't be judged from audio: reported apart, left out of accuracy."""
import collections, glob, json, os, re, statistics as st

HERE = os.path.dirname(os.path.abspath(__file__))
TH = 0.3  # human release threshold, same for every model
CC = {"+1": "NA", "+31": "NL", "+32": "BE", "+33": "FR", "+34": "ES", "+41": "CH", "+44": "UK", "+45": "DK",
      "+46": "SE", "+47": "NO", "+49": "DE", "+353": "IE", "+354": "IS", "+39": "IT", "+43": "AT", "+351": "PT"}

def country(f):
    ph = f.rsplit("_", 1)[-1][:-4]
    return next((v for k, v in sorted(CC.items(), key=lambda x: -len(x[0])) if ph.startswith(k)), ph[:4])

def load():
    L = {d["file"]: d for d in map(json.loads, open(os.path.join(HERE, "labels.jsonl")))}
    on = {d["file"]: (d["utts"][0]["start"] if d["utts"] else None) for d in map(json.loads, open(os.path.join(HERE, "transcripts.jsonl")))}
    return L, on

def decide(steps, onset, tm, th=None):
    """-> (verdict, seconds after speech onset). th=None: policy B (no early unmute, hang up or unmute by 5 s)."""
    live = [(t, p) for t, p in steps if onset is not None and onset + 0.5 <= t <= onset + 5.1]
    for t, p in live:
        if p >= tm: return "machine", t - onset
        if th is not None and p <= th: return "human", t - onset
    return "human", (live[-1][0] - onset if live else None)

def metrics(rows, L, on, tm, files=None, th=TH):
    c = collections.Counter(); tmach, thum = [], []
    for r in rows:
        f = r["file"]; lab = L[f]
        if lab["label"] == "unsure" or lab["sub"] == "silence" or lab["ann"] or (files and f not in files): continue
        v, t = decide(r["steps"], on[f], tm, th)
        c[(lab["label"], v)] += 1
        if t is not None: (tmach if v == "machine" and lab["label"] == "machine" else thum if lab["label"] == "human" else []).append(t)
    hm, mm, mh, hh = c[("human", "machine")], c[("machine", "machine")], c[("machine", "human")], c[("human", "human")]
    n = hm + mm + mh + hh
    return dict(hm=hm, hum=hm + hh, caught=mm, leaked=mh, acc=(mm + hh) / n if n else 0,
                prec=mm / (mm + hm) if mm + hm else 0, rec=mm / (mm + mh) if mm + mh else 0,
                t_m=st.median(tmach) if tmach else None, t_h=st.median(thum) if thum else None)

def safe_tm(rows, L, on, th=TH):
    """Lowest machine threshold that hangs up on 0 humans."""
    for tm in [x / 1000 for x in range(500, 1000, 5)] + [0.999, 0.9999]:
        if metrics(rows, L, on, tm, th=th)["hm"] == 0: return tm
    return None

def fmt(v, pct=False):
    return "-" if v is None else f"{100 * v:.0f}%" if pct else f"{v:.1f}"

def line(name, tm, m, ms):
    return (f"| {name} | {tm} | **{m['hm']}/{m['hum']}** | {m['caught']} / {m['leaked']} | {fmt(m['acc'], 1)} | "
            f"{fmt(m['prec'], 1)} | {fmt(m['rec'], 1)} | {fmt(m['t_m'])} | {fmt(m['t_h'])} | {ms} |")

def baseline():
    """Live pipeline (STT + Haiku + rules) decisions from ../../live.out -> {file: verdict}; muted at call end = machine."""
    out, state = {}, {}
    for l in open(os.path.join(HERE, "..", "..", "live.out")):
        m = re.search(r'"state": "(\w+)", "why": "[^"]*", "key": "([^"]*)"', l)
        if m and m.group(1) in ("hangup", "unmuted") and m.group(2) not in state: state[m.group(2)] = m.group(1)
        m = re.search(r"saved (\S+\.wav)", l)
        if m:
            k = m.group(1)[16:-4].replace("_", "|", 1)
            out[m.group(1)] = "human" if state.get(next((s for s in state if s.replace(" ", "-") == k), None)) == "unmuted" else "machine"
    return out

def auc(rows, L, on):
    """Threshold-free: max p(machine) within 5 s of speech, humans vs machines (silence/unsure left out)."""
    sc = {"human": [], "machine": []}
    for r in rows:
        lab = L[r["file"]]
        if lab["label"] == "unsure" or lab["sub"] == "silence" or lab["ann"] or on[r["file"]] is None: continue
        ps = [p for t, p in r["steps"] if on[r["file"]] + 0.5 <= t <= on[r["file"]] + 5.1]
        sc[lab["label"]].append(max(ps) if ps else 0.0)
    h, m = sc["human"], sc["machine"]
    return sum((x > y) + 0.5 * (x == y) for x in m for y in h) / (len(m) * len(h)) if h and m else None

if __name__ == "__main__":
    L, on = load()
    import sys
    masked = "--masked" in sys.argv  # announcement silenced in the 29 calls that start with it
    models = {}
    for p in sorted(glob.glob(os.path.join(HERE, "scores", "*.jsonl"))):
        if os.path.basename(p).count(".") > 1: continue  # .masked / shard files merged below
        rows = {r["file"]: r for r in map(json.loads, open(p)) }
        for sp in glob.glob(p[:-6] + ".*of*.jsonl"):  # parallel shards: CPU times not comparable, drop them
            rows.update({r["file"]: dict(r, ms=[]) for r in map(json.loads, open(sp))})
        if masked:
            mp = p[:-6] + ".masked.jsonl"
            if not os.path.exists(mp): continue
            rows.update({r["file"]: r for r in map(json.loads, open(mp))})
        models[os.path.basename(p)[:-6]] = list(rows.values())
    if masked:
        for d in map(json.loads, open(os.path.join(HERE, "transcripts.jsonl"))):
            if L[d["file"]]["ann"]: on[d["file"]] = d["utts"][1]["start"] if len(d["utts"]) > 1 else None
    hdr = ("| model | machine thr | humans → machine (dangerous) | machines caught / leaked | accuracy | precision (machine) | "
           "recall (machine) | s to hang-up after speech (p50) | s to unmute human after speech (p50) | CPU ms/window (p50) |\n|" + "---|" * 10)
    ms_, safe = {}, {}
    print("AUC (max p within 5 s of speech):", {n: round(a, 3) for n, r in models.items() if (a := auc(r, L, on)) is not None})
    for pol, th in (("A: unmute as soon as p <= 0.3", TH), ("B: no early unmute; hang up if p >= thr within 5 s of speech, else unmute at 5 s", None)):
        print(f"\n### Policy {pol}\n\n" + hdr)
        for name, rows in models.items():
            ms = [x for r in rows for x in r["ms"][1:]] or [x for r in rows for x in r["ms"]]
            ms_[name] = ms = f"{st.median(ms):.0f}" if ms else "-"
            s = safe_tm(rows, L, on, th)
            if th is None: safe[name] = s
            for tm in [0.5, 0.8, 0.95] + ([s] if s and s not in (0.5, 0.8, 0.95) else []):
                print(line(name + (" ✱" if tm == s else ""), tm, metrics(rows, L, on, tm, th=th), ms))
    # per country, policy B at each model's 0-human threshold
    big = [c for c, n in collections.Counter(country(f) for f in L if L[f]["label"] != "unsure").most_common() if n >= 10]
    grp = lambda f: country(f) if country(f) in big else "other"
    cs = big + ["other"]
    print("\nPer country, policy B at each model's ✱ threshold: machines caught/machines, humans hung up/humans\n")
    print("| model | " + " | ".join(cs) + " |\n|" + "---|" * (len(cs) + 1))
    for name, rows in models.items():
        if safe[name] is None: continue
        cells = []
        for c in cs:
            m = metrics(rows, L, on, safe[name], {f for f in L if grp(f) == c}, th=None)
            cells.append(f"{m['caught']}/{m['caught'] + m['leaked']}, {m['hm']}/{m['hum']}")
        print(f"| {name} @{safe[name]} | " + " | ".join(cells) + " |")
    b = baseline(); files = set(b)
    c = collections.Counter((L[f]["label"], v) for f, v in b.items() if L[f]["label"] != "unsure" and L[f]["sub"] != "silence" and not L[f]["ann"])
    print(f"\nBaseline subset ({len(b)} calls in live.out, 20:25-20:39): live pipeline humans→machine "
          f"{c[('human', 'machine')]}/{c[('human', 'machine')] + c[('human', 'human')]}, machines not heard "
          f"{c[('machine', 'machine')]} / leaked {c[('machine', 'human')]}")
    for name, rows in models.items():
        m = metrics(rows, L, on, safe[name] or 0.95, files, th=None)
        print(f"  {name} @ {safe[name]} (policy B): humans→machine {m['hm']}/{m['hum']}, caught {m['caught']} / leaked {m['leaked']}")
