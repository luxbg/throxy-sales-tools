"""Routing prep: restricted Whisper-base LID probs for every speech + noise clip (lid_all.json), and for clips where the top
candidate's p < 0.8 the runner-up language that the router did not pick (route_alt.json, route_alt_ids.txt), so bench.py can
produce the second forced run the 'top-2 in parallel' variant needs.
Usage: ../asr_bench/.venv/bin/python route_prep.py   then bench.py q06|canary --ids route_alt_ids.txt --lang route_alt.json --tag <m>_alt"""
import json
from clips import CANDS, ROOT, load_clips, load_wav
from lid import LID

lid, route = LID("base"), json.load(open(ROOT / "router_base.json"))
P, alt = {}, {}
for c in load_clips():
    if c["kind"] not in ("speech", "noise"): continue
    P[c["id"]] = p = lid(load_wav(c), c["cc_lang"])
    top = sorted(CANDS.get(c["cc_lang"], ["en"]), key=lambda l: -p[l])
    if p[top[0]] < 0.8 and len(top) > 1:
        alt[c["id"]] = next(l for l in top[:2] if l != route[c["id"]]) if route[c["id"]] in top[:2] else top[0]
json.dump(P, open(ROOT / "lid_all.json", "w")); json.dump(alt, open(ROOT / "route_alt.json", "w"))
open(ROOT / "route_alt_ids.txt", "w").write("\n".join(alt))
print(len(P), "clips,", len(alt), "unsure")
