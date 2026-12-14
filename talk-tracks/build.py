#!/usr/bin/env python3
"""Source export + content/<slug>.json -> tracks.v2.json -> self-contained dist/index.html.

  build.py                 build everything, fail on any check
  build.py --partial       build only the clients that are written and pass
  build.py --check a b c   check only these slugs (used while writing a batch)
  build.py --dump a b c    print source tracks as readable text
"""
import json, re, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = json.loads((HERE.parent / "pulse-talk-tracks.json").read_text()) if (HERE.parent / "pulse-talk-tracks.json").exists() else json.loads((HERE / "source.json").read_text())
TRACKS = {t["slug"]: t for t in SRC["tracks"]}

BUSY = "If busy: \"Totally get it, I'll be quick.\""
CALENDAR = [
    "Great. Do you have your calendar handy?",
    "I've got [Day] at [Time] or [Day] at [Time]. Which works better?",
    "No problem, what does [Day] look like for you?",
]
GROUPS = {
    "Conveo": {"conveo": "CPG / FMCG", "conveo-media-entertainment": "Media", "conveo-retail": "Retail", "conveo-tech": "Tech"},
    "Johnson Controls": {"jci-net-zero": "Net Zero", "jci-airwall": "Airwall", "jci-critical-environments": "Critical Environments", "jci-cupo": "CUPO", "jci-equipment-performance": "Equipment Performance", "jci-workplace": "Workplace", "johnson-controls-middle-east": "Middle East"},
    "Ergodic": {"ergodic": "Inventory (allocation)", "ergodic-inventory": "Inventory (replenishment)", "ergodic-constrained": "Constrained", "ergodic-disruption": "Disruption"},
    "Harbor Lab": {"harbor-lab-apac": "APAC", "harbor-lab-emea": "EMEA", "harbor-lab-greece": "Greece"},
    "ngrok": {"ngrok": "Core", "ngrok-ai": "AI", "ngrok-robotics": "Robotics"},
    "Almetra": {"almetra": "Main", "almetra-north-america": "North America"},
    "Basetwo": {"basetwo": "Pharma", "basetwo-specialty": "Specialty Chemicals"},
    "Caribou": {"caribou": "Main", "caribou-research-and-development": "R&D"},
    "IES": {"ies-live": "Live", "ies-ve": "VE"},
    "Imnoo": {"imnoo": "Main", "imnoo-sheet-metal": "Sheet Metal"},
    "Isembard": {"isembard": "Main", "isembard-demand-side": "Demand Side"},
    "Permisso": {"permisso": "Main", "permisso-italy": "Italy"},
    "Spire": {"spire": "Main", "spire-americas": "Americas"},
}
GROUP_OF = {slug: (g, v) for g, m in GROUPS.items() for slug, v in m.items()}
assert set(GROUP_OF) <= set(TRACKS), "unknown slug in GROUPS"


def clean(s):
    return s.replace("**", "").strip()


def unquote(s):
    s = clean(s)
    return s[1:-1] if s[:1] == "'" and s[-1:] == "'" else s


def kind(full):
    after = full.split("->", 1)[-1].strip()
    if after.startswith("'") or after.lower().startswith("ask "):
        return "ask"
    if "-> continue" in full and "-> DISQUALIFY" in full:
        return "split"
    if "DISQUALIFY" in after:
        return "stop"
    if "flag it for the reviewer" in after:
        return "flag"
    if "continue" in after.lower():
        return "go"
    return "note"


def table(block):
    out = []
    for r in block["rows"]:
        cells = r["cells"] if isinstance(r, dict) else r
        out.append([{"paras": [clean(p) for p in c.get("paras", [])], "sub": [clean(p) for p in c.get("sub", [])]} for c in cells])
    return out


def blocks(t, section, kind_):
    return [b for s in t["sections"] if s["id"] == section for b in s["blocks"] if b["kind"] == kind_]


def parse(t):
    """Everything copied from the export, no hand-written words."""
    sec = {s["id"]: s["blocks"] for s in t["sections"]}
    qualifying, qnotes = [], []
    for b in sec["qualifying-questions"]:
        if b["kind"] == "question":
            qualifying.append({"label": b["label"], "ask": b["ask"], "collects": b["collects"], "original": unquote(b["text"]), "outcomes": []})
            continue
        full = clean(b["text"])
        full = full[1:-1] if full.startswith("(") and full.endswith(")") else full
        if qualifying:
            qualifying[-1]["outcomes"].append({"type": kind(full), "full": full})
        else:
            qnotes.append(full)

    objections = []
    for tb in blocks(t, "objections", "table"):
        for ask, reply in table(tb):
            lines = [unquote(p) for p in reply["paras"] if not p.startswith("(")]
            objections.append({"trigger": " / ".join(ask["paras"]), "also": ask["sub"],
                               "notes": [p.strip("()") for p in reply["paras"] if p.startswith("(")], "original": lines,
                               "dnc": any("take you off our list" in x for x in lines)})

    competitors = [{"mention": " ".join(a["paras"] + a["sub"]), "reply": [unquote(p) for c in rest for p in c["paras"] + c["sub"]]}
                   for tb in blocks(t, "competitive", "table") for a, *rest in table(tb)]

    refs = [{"who": " ".join(w["paras"]), "scale": " ".join(s["paras"] + s["sub"]), "result": " ".join(r["paras"] + r["sub"])}
            for tb in blocks(t, "references", "table") for w, s, r in table(tb)]

    jargon = [{"term": " ".join(r[0]["paras"]), "means": " ".join(r[1]["paras"]), "do": " ".join(r[2]["paras"]),
               "group": "Core" if i == 0 else "Reference"}
              for i, tb in enumerate(blocks(t, "industry", "table")) for r in table(tb)]

    cheat, current = [], None
    for n, p in enumerate(clean(b["text"]) for b in blocks(t, "industry", "para")):
        m = re.match(r"(How this market works|Who you are calling|What a real answer sounds like|Numbers they will quote at you|Do not confuse)\.\s*(.*)", p, re.S)
        if m:
            current = {"title": m[1], "lines": [m[2]] if m[2] else []}
            cheat.append(current)
        elif current:
            current["lines"].append(p.removeprefix("- "))
        else:
            cheat.append({"title": "In one line" if n == 0 else "Note", "lines": [p]})

    return {
        "qualifying": qualifying, "qualifyingNotes": qnotes, "objections": objections,
        "objectionNotes": [clean(b["text"]) for b in blocks(t, "objections", "para")],
        "competitors": competitors, "refs": refs, "refNotes": [clean(b["text"]) for b in blocks(t, "references", "para")],
        "jargon": jargon, "cheat": cheat,
        "coach": [clean(b["text"]) for s in t["sections"] for b in s["blocks"] if b["kind"] == "coach"],
        "original": {s: [clean(b["text"]) + (f"  [{b['persona']}]" if b.get("persona") else "") for b in sec[s] if b["kind"] == "para"] for s in ("pitch", "close")},
        "personaTitles": {b["persona"]: b.get("titles", []) for b in sec["pitch"] if b.get("persona")},
    }


def need(cond, msg):
    if not cond:
        raise ValueError(msg)


def build_client(slug):
    t, p = TRACKS[slug], parse(TRACKS[slug])
    path = HERE / "content" / f"{slug}.json"
    need(path.exists(), "no content file")
    c = json.loads(path.read_text())

    for q in p["qualifying"]:
        labels = c["outcomes"].get(q["label"], [])
        need(len(labels) == len(q["outcomes"]), f"{q['label']}: need {len(q['outcomes'])} outcome labels, got {len(labels)}")
        for o, label in zip(q["outcomes"], labels):
            o["when"] = label
        need(q["label"] in c["guesses"], f"{q['label']}: no guess line")
        q["guess"] = c["guesses"][q["label"]]

    need(len(c["objections"]) == len(p["objections"]), f"need {len(p['objections'])} objections, got {len(c['objections'])}")
    for o, mine in zip(p["objections"], c["objections"]):
        if o["dnc"]:
            o["answer"], o["back"] = next(x for x in o["original"] if "take you off our list" in x), ""
        else:
            need(mine and mine[0], f"objection '{o['trigger']}' has no answer")
            o["answer"], o["back"] = mine[0], mine[1]
    need(any(o["dnc"] for o in p["objections"]), "no do-not-call row")

    need(len(c["refs"]) == len(p["refs"]), f"need {len(p['refs'])} refs, got {len(c['refs'])}")
    for r, (status, rule) in zip(p["refs"], c["refs"]):
        need(status in ("yes", "asked", "anon", "unclear"), f"bad ref status {status}")
        r["name"], r["rule"] = status, rule

    swaps = []
    for s in c["swaps"]:
        need(s["source"] in p["personaTitles"] and s["step"] == "why", f"swap source/step wrong: {s}")
        swaps.append({**s, "titles": p["personaTitles"][s["source"]]})

    must = [q for q in p["qualifying"] if q["ask"] == "must"]
    in_pain = [q["label"] for q in must if q["guess"] == c["pain"]]
    pre = [x for x in c["preClose"] if x not in in_pain]
    step5 = [q["label"] for q in must if q["label"] not in in_pain + pre]
    opener = f"Hey [Name], it's [Your name] from {c['company']}. Hope I'm not catching you at a bad time?"
    flow = [
        {"id": "opener", "title": "Opener", "say": [opener], "notes": ["Then wait.", BUSY]},
        {"id": "owner", "title": "Find the owner", "say": [c["owner"]], "notes": [n for n in ["Someone else: get the name and stop.", c["ownerNote"]] if n]},
        {"id": "why", "title": "Why them", "say": [c["why"]], "notes": []},
        {"id": "pain", "title": "Pain question", "say": [c["pain"]], "notes": c["painNotes"], "questions": in_pain},
        {"id": "guesses", "title": "Check the fit", "say": [], "notes": ["Guess out loud, let them correct you."], "questions": step5},
        {"id": "product", "title": "What we do", "say": [s for s in (c["product"], c["proofLine"]) if s], "notes": ["Only after they've shown pain."]},
        {"id": "close", "title": "Close", "say": [c["close"], *CALENDAR[:2]], "notes": [f"Busy on those: \"{CALENDAR[2]}\"", "A maybe is not a meeting.", *c["closeNotes"],
                                                          *[x[1:-1] for x in p["original"]["close"] if x.startswith("(") and x.endswith(")")]], "questions": pre},
    ]
    need(sorted(x for s in flow for x in s.get("questions", [])) == sorted(q["label"] for q in must), "must-ask missing from flow")
    for k in ("sells", "money", "calling", "badWeek", "pain", "proof", "meeting", "disqualifiers", "jargon", "confuse"):
        need(k in c["card"], f"card.{k} missing")
    need(all(len(j) == 2 for j in c["card"]["jargon"]), "card.jargon must be [term, meaning] pairs")

    group, variant = GROUP_OF.get(slug, (t["clientName"], ""))
    client = {
        "id": slug, "name": t["clientName"], "group": group, "variant": variant, "company": c["company"],
        "version": t["version"], "updatedAt": t["updatedAt"][:10], "oneLiner": c["oneLiner"], "whoToCall": c["whoToCall"],
        "say": c["say"], "blurb": t["blurb"], "quickCard": c["card"], "flow": flow, "swaps": swaps,
        "stops": c["stops"], "flags": c["flags"],
        "rules": [{"trigger": "Is this a sales call?", "also": [], "answer": c["sales"], "back": "", "notes": []},
                  {"trigger": "What's the catch?", "also": [], "answer": c["catch"], "back": "", "notes": []}],
        **{k: p[k] for k in ("qualifying", "qualifyingNotes", "objections", "objectionNotes", "competitors", "coach", "jargon", "cheat", "personaTitles", "original", "refNotes")},
        "proof": p["refs"],
    }
    check(client, t)
    return client


def spoken(cl):
    return [x for s in cl["flow"] for x in s["say"]] + [s["line"] for s in cl["swaps"]]


def check(cl, t):
    source = json.dumps(t, ensure_ascii=False)
    kept = " ".join(o["full"] for q in cl["qualifying"] for o in q["outcomes"]) + " ".join(cl["qualifyingNotes"])
    for b in blocks(t, "qualifying-questions", "para"):
        if "DISQUALIFY" in b["text"]:
            need(clean(b["text"]).strip("()")[:60] in kept, f"DISQUALIFY branch lost: {b['text'][:80]}")
    need(next(o for o in cl["objections"] if o["dnc"])["answer"] in source, "do-not-call line changed")

    answers = [[o["answer"], o["back"]] for o in cl["objections"]]
    rules = [r["answer"] for r in cl["rules"]]
    mine = json.dumps([spoken(cl), cl["quickCard"], rules, answers, cl["oneLiner"], cl["whoToCall"], cl["stops"], cl["flags"],
                       [s["notes"][1:] for s in cl["flow"]], [q["guess"] for q in cl["qualifying"]],
                       [o["when"] for q in cl["qualifying"] for o in q["outcomes"]], [p["rule"] for p in cl["proof"]]], ensure_ascii=False)
    nums = lambda s: {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,.]*", s)}
    extra = nums(mine) - nums(source) - ({"15"} if "fifteen" in source.lower() else set())
    extra = {n for n in extra if not (n.endswith("000") and n[:-3] in nums(source))}  # "36k" / "150 thousand" written out
    need(not extra, f"numbers not in source: {sorted(extra)}")
    need("this week or next" not in mine.lower(), "'this week or next' used")
    need("not a sales call" not in json.dumps(spoken(cl)).lower(), "says 'not a sales call'")

    # invented names: capitalised words in spoken lines that the source never uses
    said = json.dumps([spoken(cl), rules, answers, cl["quickCard"]["proof"]], ensure_ascii=False)
    allowed = {"hey", "name", "your", "day", "time", "great", "do", "i", "i'm", "i've", "i'd", "i'll"}
    low = source.lower()
    names = {w for w in re.findall(r"(?<=[a-z,;] )[A-Z][A-Za-z0-9&'-]+", said) if w.lower().removesuffix("'s").removesuffix("s") not in low and w.lower() not in allowed | {"european"}}
    need(not names, f"names not in source: {sorted(names)}")

    # customers that may not be volunteered must stay out of the script
    script = " ".join(spoken(cl)).lower()
    for r in cl["proof"]:
        who = r["who"].lower()
        described = any(w.islower() for w in r["who"].split()[1:])  # "Automotive manufacturer" is a description
        if r["name"] != "yes" and len(who) >= 4 and "unnamed" not in who and not described:
            need(not re.search(rf"\b{re.escape(who)}\b", script), f"'{r['who']}' is {r['name']} but named in the script")


def dump(slug):
    t, p = TRACKS[slug], parse(TRACKS[slug])
    o = [f"=== {slug} | clientName: {t['clientName']}", "BLURB: " + t.get("blurb", "")]
    o.append("\n## PITCH\n" + "\n".join(f"{b.get('part', '')} {'[' + b['persona'] + ']' if b.get('persona') else ''}: {clean(b['text'])}" for b in blocks(t, "pitch", "para")))
    o.append("\n## QUALIFYING (give one short label per numbered branch, in order)")
    o += p["qualifyingNotes"]
    for q in p["qualifying"]:
        o.append(f"{q['label']} [{q['ask']}] ({q['collects']}): {q['original']}")
        o += [f"   branch {n + 1} <{x['type']}>: {x['full']}" for n, x in enumerate(q["outcomes"])]
    o.append("\n## CLOSE\n" + "\n".join(p["original"]["close"]))
    o.append(f"\n## OBJECTIONS ({len(p['objections'])} rows, your list needs exactly {len(p['objections'])} entries in this order)")
    o += p["coach"] + p["objectionNotes"]
    for n, x in enumerate(p["objections"]):
        o.append(f"{n + 1}. {x['trigger']} {' '.join(x['also'])}" + ("  [DO-NOT-CALL ROW: put null]" if x["dnc"] else "\n   " + " | ".join(x["original"] + [f"({y})" for y in x["notes"]])))
    o += [f"RIVAL {x['mention']}: {' '.join(x['reply'])}" for x in p["competitors"]]
    o.append(f"\n## REFERENCES ({len(p['refs'])} rows, your refs list needs exactly {len(p['refs'])} entries in this order)")
    o += [f"{n + 1}. {r['who']} | {r['scale']} | {r['result']}" for n, r in enumerate(p["refs"])] + p["refNotes"]
    o.append("\n## JARGON")
    o += [f"{j['term']}: {j['means']} -> {j['do']}" for j in p["jargon"]]
    o.append("\n## CHEAT SHEET")
    o += [f"{s['title']}: " + " ".join(s["lines"]) for s in p["cheat"]]
    return "\n".join(o)


def main():
    args = sys.argv[1:]
    if args[:1] == ["--dump"]:
        print("\n\n".join(dump(s) for s in args[1:]))
        return
    slugs = args[1:] if args[:1] == ["--check"] else sorted(TRACKS, key=lambda s: TRACKS[s]["clientName"].lower())
    clients, failed = [], []
    for slug in slugs:
        try:
            clients.append(build_client(slug))
        except (ValueError, KeyError, TypeError, StopIteration) as e:
            failed.append(f"{slug}: {type(e).__name__}: {e}")
    print(f"{len(clients)} ok, {len(failed)} failed")
    print("\n".join(failed))
    if failed and args != ["--partial"]:
        sys.exit(1)
    if args[:1] == ["--check"]:
        return
    data = {"schema": "talk-tracks/v2", "sourceFetchedAt": SRC["fetchedAt"], "clients": clients}
    (HERE / "tracks.v2.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))
    ui, dist = HERE / "ui", HERE / "dist"
    dist.mkdir(exist_ok=True)
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = (ui / "cockpit.html").read_text()
    html = html.replace("/*CORE_CSS*/", (ui / "core.css").read_text()).replace("/*CORE_JS*/", f"const DATA={blob};\n" + (ui / "core.js").read_text())
    (dist / "index.html").write_text(html)
    print("built dist/index.html", len(html) // 1024, "KB")


main()
