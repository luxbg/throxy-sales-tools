#!/usr/bin/env python3
"""Build restructured.json. Fixed parts are copied; only gen/<file>.json fields are new.
usage: build.py SOURCE GEN OUT"""
import json, sys, re

# older duplicate -> newer one it is hidden behind (user decision: hide older)
DUPS = {"jci": "jci-net-zero", "harbor-lab": "harbor-lab-apac", "ergodic": "ergodic-inventory"}
# pronunciation also lives in the blurb for these four; subagent value wins if present
PRON = {"caribou": "Cari-boo", "cleard": "Cleared", "ngrok": "en-grock", "tandm": "tandem"}
# Best-guess respellings for names the data does not pronounce (the four above are from the client sheets). Plain English names are left out.
PRON_GUESS = {
 "aerium": "AIR-ee-um", "almetra": "al-MET-ra", "arc intelligence": "ARK intelligence", "arden": "AR-den", "avarra": "a-VAR-ra", "axiom": "AK-see-um",
 "axya": "AX-ya", "azumuta": "a-zoo-MOO-ta", "cargofy": "CAR-go-fy", "casco": "CAS-koh", "chieftns": "chieftains", "cloudaware": "cloud-a-WARE",
 "commenda": "koh-MEN-da", "conlio": "KON-lee-oh", "conveo": "kon-VAY-oh", "cylindo": "sih-LIN-doh", "damm": "dam", "datacy": "DAY-ta-see",
 "dojo ai": "DOH-joh A-I", "doppel": "DOP-ul", "draftaid": "draft-aid", "ergodic": "er-GOD-ik", "eulen": "OY-len", "evos": "EV-ohs",
 "fleevo": "FLEE-voh", "holocene": "HOL-oh-seen", "imnoo": "IM-noo", "isembard": "IZ-um-bard", "jarmin": "JAR-min", "juryo": "JOOR-yoh",
 "lenovo uk": "leh-NO-voh U-K", "lucius": "LOO-shus", "minitap": "MIN-ee-tap", "morphik": "MOR-fik", "nacar": "na-KAR", "nebuly": "NEB-yoo-lee",
 "orbio": "OR-bee-oh", "optimo route": "OP-tih-moh route", "panopto": "pa-NOP-toh", "permisso": "per-MEE-soh", "permisso italy": "per-MEE-soh Italy",
 "pleo": "PLEE-oh", "pockla": "POK-la", "qualiwise": "KWAL-ee-wise", "quotivity": "kwoh-TIV-ih-tee", "revion": "REV-ee-on", "rugui steel": "ROO-gwee steel",
 "safi technologies": "SAH-fee technologies", "seneca": "SEN-ih-ka", "si ware": "see-ware", "smarkia": "SMAR-kee-a", "strusoft": "STROO-soft",
 "sybilion": "sih-BIL-ee-on", "synthesia": "sin-THEE-zhuh", "teign trees": "TEEN trees", "tercero analytics": "ter-SEH-roh analytics",
 "throxy": "THROK-see", "valent": "VAY-lent", "zaro": "ZAH-roh", "zeki data": "ZEH-kee data", "zymbly": "ZIM-blee",
}
KEEP = ("Objection Responses", "Client References", "Industry Jargon", "Competitive Quick Dismiss")
GEN_FIELDS = ("target", "what", "spoken", "area", "oneliner")  # required; proof/step2/branches are optional extras

def groups(blocks):
    """Split a Qualifying section into question groups: a question plus its notes."""
    out, cur = [], None
    for b in blocks:
        if b["kind"] == "question":
            cur = {"q": b, "notes": []}; out.append(cur)
        elif cur: cur["notes"].append(b)
        else: out.append({"q": None, "notes": [b]})
    return out

def assemble(c, g):
    sec = {s["title"]: s["blocks"] for s in c["sections"]}
    gs = [x for x in groups(sec["Qualifying Questions"])]
    qs = [x for x in gs if x["q"]]
    dq = [b["text"] for x in qs for b in x["notes"] if b["kind"] == "para" and "DISQUALIFY" in b["text"]]
    new = {k: g.get(k) for k in GEN_FIELDS + ("proof", "step2", "branches", "bridge", "rq")}
    r = {
        "slug": c["slug"], "clientName": c["clientName"], "version": c["version"], "updatedAt": c["updatedAt"],
        "hidden": c["slug"] in DUPS, "duplicateOf": DUPS.get(c["slug"]),
        "incomplete": g.get("incomplete"), "rules": [x for x in g.get("rules", []) if not (x.startswith("Close on") and not re.search(r"never|only once", x, re.I)) and "dealership's name" not in x],  # plain closes and glossary lines are not hard rules
        "gloss": g.get("gloss"), "pron": g.get("pron") or PRON.get(c["slug"]) or PRON_GUESS.get((g.get("spoken") or c["clientName"]).lower()), "pronGuess": not (g.get("pron") or PRON.get(c["slug"])) and (g.get("spoken") or c["clientName"]).lower() in PRON_GUESS, "new": new,
        "flow": {
            "q1": qs[0] if qs else None,
            "followups": qs[1:],
            "ask": sec["Close the call"],               # original close, untouched
            "exit": {"line": "No problem, thanks for your time.", "dq": dq},  # dq = original notes, verbatim
        },
        "opener": sec.get("Opener"),                    # shown only for comparison
        "collapsed": [{"title": s["title"], "blocks": s["blocks"]} for s in c["sections"] if s["title"] in KEEP],
        "vigil": c["vigil"], "original": c,             # full original kept for compare
    }
    # fixed-part guard: questions must come out byte-identical
    orig_q = [b for b in sec["Qualifying Questions"] if b["kind"] == "question"]
    assert [x["q"] for x in qs] == orig_q, c["slug"]
    return r

def slim(r):
    """Smaller copy for the site: original reduced to what the compare view needs, vigil to team."""
    o = r["original"]; sec = {x["title"]: x["blocks"] for x in o["sections"]}
    t = lambda k: [b.get("text", "") for b in sec.get(k, []) if b["kind"] == "para"]
    return {**r, "vigil": {"team": {k: ((o["vigil"] or {}).get("team") or {}).get(k) for k in ("know", "expect")}},
            "original": {"blurb": o["blurb"], "pitch": t("Pitch"), "opener": t("Opener"), "note": o["note"]}}

if __name__ == "__main__":
    import glob, os
    src, gendir, out, site = sys.argv[1:5]
    G = {}
    for f in sorted(os.path.basename(x) for x in glob.glob(gendir + "/out-*.json")):
        G.update(json.load(open(os.path.join(gendir, f))))
    # bridge line (what the client does, said before the ask) comes from the first generation pass
    for f in sorted(glob.glob(gendir + "/old/out-*.json")) + [gendir + "/old/samples.json"]:
        for s, v in json.load(open(f)).items():
            if s in G and not G[s].get("bridge") and v.get("bridge"): G[s]["bridge"] = v["bridge"]
    for f in sorted(glob.glob(gendir + "/rq/out-*.json")):  # relevance-check opening question, replaces Q1 in the lead-in only
        for s, v in json.load(open(f)).items():
            if s in G and isinstance(v, str) and v.strip() and not G[s].get("step2"): G[s]["rq"] = v.strip()
    for f in sorted(glob.glob(gendir + "/fix-*.json")):  # grammar/spoken-ease review overrides
        for s, v in json.load(open(f)).items():
            if s in G: G[s].update({k: v[k] for k in ("area", "oneliner", "bridge") + (("step2",) if G[s].get("step2") else ()) if v.get(k)})  # step2 only exists for non-English clients
    for f in sorted(glob.glob(gendir + "/area-*.json")):  # broader "handles ..." phrases, applied last
        for s, v in json.load(open(f)).items():
            if s in G and isinstance(v, str) and v.strip() and not G[s].get("step2"): G[s]["area"] = v.strip()
    for f in sorted(glob.glob(gendir + "/s2/out-*.json")):  # area fixes so the "Is X something you oversee" opener reads naturally
        for s, v in json.load(open(f)).items():
            if s in G and isinstance(v, str) and v.strip() and not G[s].get("step2"): G[s]["area"] = v.strip()
    for f in sorted(glob.glob(gendir + "/s2/out3-*.json")):  # area fixes for the "has a say in how your team handles" opener, applied last
        for s, v in json.load(open(f)).items():
            if s in G and isinstance(v, str) and v.strip() and not G[s].get("step2"): G[s]["area"] = v.strip()
    for f in sorted(glob.glob(gendir + "/s2/out4-*.json")):  # openers broadened so a qualifying company is never disqualified by the wording of area or rq
        for s, v in json.load(open(f)).items():
            if s in G and isinstance(v, dict) and not G[s].get("step2"):
                for k in ("area", "rq"):
                    if isinstance(v.get(k), str) and v[k].strip(): G[s][k] = v[k].strip()
    V = {}
    for f in sorted(glob.glob(gendir + "/vs/out-*.json")): V.update(json.load(open(f)))
    L = json.load(open(src))
    res, miss = [], []
    for c in L:
        g = G.get(c["slug"])
        if not g: miss.append(c["slug"]); continue
        r = assemble(c, g)
        r["vsay"] = V.get(c["slug"])  # spoken versions of the team's objection guidance, same order as vigil.team.expect
        if not r["incomplete"]:
            bad = [k for k in GEN_FIELDS if not r["new"].get(k)]
            if bad: miss.append(c["slug"] + ":" + ",".join(bad))
        res.append(r)
    json.dump(res, open(out, "w"), ensure_ascii=False, indent=1)
    body = "window.DATA=" + json.dumps([slim(r) for r in res], ensure_ascii=False) + ";"
    import hashlib, re as _re
    h = hashlib.md5(body.encode()).hexdigest()[:8]  # content hash: busts the browser cache and invalidates stale imports
    open(os.path.join(site, "data.js"), "w").write(body + f'window.DATA_SIG="{h}";')
    p = os.path.join(site, "index.html"); html = open(p).read()
    html = _re.sub(r'data\.js(\?v=\w+)?"', f'data.js?v={h}"', html)
    for f in ("app.js", "style.css"):  # same trick for code and styles, so an edit is never served stale
        fh = hashlib.md5(open(os.path.join(site, f), "rb").read()).hexdigest()[:8]
        html = _re.sub(_re.escape(f) + r'(\?v=\w+)?"', f + f'?v={fh}"', html)
    open(p, "w").write(html)
    print(len(res), "built ->", out, "| problems:", miss or "none")
