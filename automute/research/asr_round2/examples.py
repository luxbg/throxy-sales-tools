"""Side-by-side transcripts on the reference clips (humans first) -> examples.md. Usage: python3 examples.py [engines...]"""
import json, sys
from clips import ROOT, load_clips
from score import load_res

E = sys.argv[1:] or ["q06_auto", "q06", "q06_rhyb", "canary", "parakeet_coreml", "turbo"]
res, clips = load_res(), {c["id"]: c for c in load_clips()}
ref = [json.loads(l) for l in open(ROOT / "reference.jsonl")]
ref.sort(key=lambda r: clips[r["id"]]["label"] != "human")
with open(ROOT / "examples.md", "w") as fh:
    fh.write("| id | label | phone | ref lang | reference (conf) | " + " | ".join(E) + " |\n" + "|---" * (5 + len(E)) + "|\n")
    for r in ref:
        c = clips[r["id"]]
        cell = lambda e: (res[e].get(r["id"]) or {}).get("text", "–").replace("|", "/")[:60] if e in res else "–"
        fh.write(f"| {r['id']} | {c['label']}/{c['sub'] or ''} | {c['cc_lang']} | {r['lang']} | {r['text'][:60]} ({r['conf']}) | " + " | ".join(cell(e) for e in E) + " |\n")
print("examples.md written")
