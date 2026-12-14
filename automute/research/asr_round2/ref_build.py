"""Build reference.jsonl from large-v3 (full) forced to the hand-decided language (ref_lang.json), plus hand fixes
(ref_fix.json: id -> text or [text, conf], where every other engine plus the label reason contradicts v3). Confidence:
  high = v3 agrees with >=2 other engines (CER <= 0.2), med = with 1, low = with none (or hand-fixed against v3).
Usage: python3 ref_build.py  (user labels: cp ~/Downloads/reference_user.json .)   (after: bench.py v3 x --ids ref_ids.txt --lang ref_lang.json -> out/v3_x_ref)"""
import json
from score import err, load_res
from clips import ROOT

langs = json.load(open(ROOT / "ref_lang.json"))
fix = json.load(open(ROOT / "ref_fix.json")) if (ROOT / "ref_fix.json").exists() else {}
# user's by-ear labels from label.html (copied here from ~/Downloads); they beat everything, empty = unintelligible
user = json.load(open(ROOT / "reference_user.json")) if (ROOT / "reference_user.json").exists() else {}
res = load_res()
v3 = res["v3_x_ref"]
others = [e for e in ("turbo", "q06", "q17", "canary", "parakeet_coreml", "cohere", "voxtral", "v3_auto") if e in res]
with open(ROOT / "reference.jsonl", "w") as fh:
    for i in open(ROOT / "ref_ids.txt").read().split():
        f = fix.get(i); f = [f, None] if isinstance(f, str) else f  # value: text or [text, forced conf]
        text = f[0] if f else v3[i]["text"]
        agree = [e for e in others if i in res[e] and (x := err(res[e][i]["text"], text, "c")) is not None and x <= 0.2]
        conf = "high" if len(agree) >= 2 else "med" if agree else "low"
        if f and conf == "high": conf = "med"  # hand fix of audio I could not hear: never 'high'
        if f and f[1]: conf = f[1]
        if i in user: text, conf = user[i], "user"
        fh.write(json.dumps({"id": i, "lang": langs[i], "text": text, "conf": conf, "src": "user" if i in user else "hand" if i in fix else "v3-forced",
                             "agree": agree}, ensure_ascii=False) + "\n")
print(open(ROOT / "reference.jsonl").read().count("\n"), "lines")
