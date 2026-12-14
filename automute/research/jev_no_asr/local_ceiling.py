"""How much machine/human signal is in features.jsonl, without Jev: gradient boosting on tune checkpoints,
threshold = just above the highest human score on tune, threshold from 5-fold grouped out-of-fold scores on tune; tune row = out-of-fold.
Run: python3 local_ceiling.py"""
import json
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.model_selection import GroupKFold, cross_val_predict
R = [json.loads(l) for l in open("features.jsonl")]
K = ["t", "speech", "longest", "silence_now", "first_onset", "speech_db", "floor_db", "loud_std", "flatness", "bandwidth_hz",
     "f0_med", "f0_range_st", "end_rise_st", "voiced_share", "aiamd"]
def x(d, aiamd=True):
    v = [np.nan if d[k] is None else d[k] for k in K] + [len(d["segs"]), len(d["tones"]), max((du for _, du, _ in d["tones"]), default=0)]
    return v if aiamd else v[:K.index("aiamd")] + v[K.index("aiamd") + 1:]

for aiamd in (True, False):
    tr = [d for d in R if d["part"] == "tune"]
    X, y, g = [x(d, aiamd) for d in tr], [d["label"] == "machine" for d in tr], [d["file"] for d in tr]
    mk = lambda: HistGradientBoostingClassifier(max_iter=100, learning_rate=0.05, max_leaf_nodes=7, min_samples_leaf=40)
    cv = cross_val_predict(mk(), X, y, groups=g, cv=GroupKFold(5), method="predict_proba")[:, 1]  # threshold from out-of-fold
    thr = max(p for d, p in zip(tr, cv) if d["label"] == "human") + 0.01
    m = mk().fit(X, y)
    for part in ("tune", "test"):
        rs = [d for d in R if d["part"] == part]
        s = m.predict_proba([x(d, aiamd) for d in rs])[:, 1]
        for d, p in zip(rs, s): d["p"] = p
        if part == "tune": s = cv; [d.__setitem__("p", p) for d, p in zip(rs, s)]
        calls = {}
        for d in rs: calls.setdefault(d["file"], []).append(d)
        hum = sum(any(d["p"] >= thr for d in c) for c in calls.values() if c[0]["label"] == "human")
        mac = [c for c in calls.values() if c[0]["label"] == "machine"]
        caught = [min(d["t"] for d in c if d["p"] >= thr) for c in mac if any(d["p"] >= thr for d in c)]
        print(f"aiamd={aiamd} {part}: thr {thr:.3f} humans hit {hum}, machines caught {len(caught)}/{len(mac)}"
              f" ({len(caught)/len(mac):.0%}), decision t p50 {np.median(caught):.2f} s")
        hmax = sorted(max(d["p"] for d in c) for c in calls.values() if c[0]["label"] == "human")
        mmax = np.array([max(d["p"] for d in c) for c in mac])
        print("   human max p (top 5):", [round(v, 3) for v in hmax[-5:]],
              "| machines caught if thr just above k-th highest human:", {k: int((mmax > hmax[-1 - k]).sum()) for k in range(4)})
