"""Fixed 50/50 tune/test split, stratified by label+sub: sort each stratum by sha1(file), alternate. Writes split.json."""
import json, hashlib, collections
from pathlib import Path
HERE = Path(__file__).parent
lab = [d for d in map(json.loads, open(HERE.parent / "amd_eval/labels.jsonl")) if d["label"] in ("human", "machine") and not d["ann"]]
g = collections.defaultdict(list)
for d in lab: g[(d["label"], d["sub"] if d["label"] == "machine" else "")].append(d["file"])
split = {}
for fs in g.values():
    for i, f in enumerate(sorted(fs, key=lambda f: hashlib.sha1(f.encode()).hexdigest())): split[f] = "tune" if i % 2 == 0 else "test"
json.dump(split, open(HERE / "split.json", "w"), indent=0)
print({k: (sum(split[f] == "tune" for f in v), len(v)) for k, v in g.items()})
