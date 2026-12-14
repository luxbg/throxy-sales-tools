"""Pick the ~80-clip hand-check subset: humans' first words + machine openers (voicemail/screener/carrier/ivr),
non-English over-sampled. Writes ref_ids.txt. Deterministic."""
import random
from collections import defaultdict
from clips import ROOT, load_clips

random.seed(7)
sp = [c for c in load_clips() if c["kind"] == "speech"]
first = {}
for c in sorted(sp, key=lambda c: c["start"]): first.setdefault(c["file"], c)  # first utterance per call
by = defaultdict(list)
for c in first.values(): by[c["lang"]].append(c)
QUOTA = {"en": 26, "fr": 16, "de": 10, "es": 6, "nl": 6, "da": 4, "sv": 4, "it": 3, "pt": 2, "is": 2}
pick = []
for l, n in QUOTA.items():  # machines per label language
    h = [c for c in by[l] if c["label"] == "human"]; m = sorted((c for c in by[l] if c["label"] == "machine"), key=lambda c: c["sub"])
    pick += random.sample(m, min(len(m), n - len(h) // 2))
pick += [c for c in first.values() if c["label"] == "human"]  # all 28 humans (label lang often wrong: Dutch "Hallo" -> en)
open(ROOT / "ref_ids.txt", "w").write("\n".join(c["id"] for c in pick) + "\n")
print(len(pick), sorted((c["label"], c["sub"], c["lang"]) for c in pick).__len__())
