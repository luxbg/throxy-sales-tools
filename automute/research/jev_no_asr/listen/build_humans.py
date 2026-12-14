"""All human calls (minus mid-call splits) for the humans page -> listen/humans.json. Run from jev_no_asr/: python3 listen/build_humans.py"""
import json, sys
from pathlib import Path
HERE = Path(__file__).parent
sys.argv = [sys.argv[0]]
import importlib.util
spec = importlib.util.spec_from_file_location("b", HERE / "build.py")
src = (HERE / "build.py").read_text().split("by = lambda")[0]  # reuse helpers only, not the example picks
ns = {"__file__": str(HERE / "build.py")}; exec(compile(src, "build.py", "exec"), ns)
MID = ns["MID"]; P = [json.loads(l) for l in open(ns["J"] / "policy_user.jsonl")]
out = []
for r in P:
    if r["label"] != "human" or r["file"] in MID: continue
    clicky = r["file"][9:15] >= "202500"
    why = ("Recorded during the 20:25–20:39 capture glitch, so the audio has clicks. " if clicky else "")
    if r["unmute_t"] is None: why += "Never unmuted: the first turn is about 1 s, too long for the timing rule, and the two checks never disagreed."
    e = ns["item"](r, "", why); e["clicky"] = clicky; e["time"] = r["file"][9:15]
    out.append(e)
json.dump(out, open(HERE / "humans.json", "w"), ensure_ascii=False)
for e in sorted(out, key=lambda e: -(e["unmute_t"] if e["unmute_t"] is not None else 99))[:8]: print(e["who"], e["unmute_t"], e["clicky"])
print(len(out), "humans")
