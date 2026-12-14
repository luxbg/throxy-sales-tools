#!/usr/bin/env python3
"""Generate dashboard/clients/<slug>.js from the original talk-tracks JSON.
usage: build_clients.py talk-tracks-all-129.json | <dir of <slug>.json from Pulse /api/talk-tracks/<slug>>
zaro.js is hand-written and never overwritten."""
import json, re, sys, os

HAND = {"zaro"}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "clients")

def norm(t):
    t = re.sub(r"</?(b|strong)>", "**", t)
    t = re.sub(r"<[^>]+>", "", t).strip()
    t = re.sub(r"^['\"‘“]+|['\"’”]+$", "", t).strip()
    t = re.sub(r"\[(first )?name\]|\{\{\s*first_?name\s*\}\}", "{name}", t, flags=re.I)
    t = re.sub(r"\[company( name)?\]", "{co}", t, flags=re.I)
    t = re.sub(r"\[your name\]|\{\{\s*your_?name\s*\}\}", "{me}", t, flags=re.I)
    return t

def unparen(t):
    t = t.strip()
    return t[1:-1].strip() if t.startswith("(") and t.endswith(")") else t

def sentences(t):
    return [s for s in re.split(r"(?<=[.!?])\s+", t.strip()) if s]

def cap(t):
    t = t.strip()
    return t[:1].upper() + t[1:]

def cell(c, sub=False):
    return " ".join(c["paras"]) if not sub else c.get("sub", [])

def sec(d, title):
    return next((s["blocks"] for s in d["sections"] if s["title"] == title), [])

def parse_question(q, notes):
    ok, dq, maybe, unclear, extra = [], [], [], [], []
    for b in notes:
        t = unparen(b["text"])
        if "->" not in t:
            extra.append(norm(t)); continue
        cond, act = [x.strip() for x in t.split("->", 1)]
        head = re.split(r"[\s.,:;)]", act.lower(), 1)[0]
        rest = re.sub(r"^\W*" + re.escape(head) + r"\W*", "", act, flags=re.I).strip().rstrip(")")
        cond = norm(cond)
        if head == "disqualify":
            dq.append(cond + (f" ({norm(rest)})" if rest else ""))
        elif head in ("weaker", "weak"):
            maybe.append(cond + (f": {norm(rest)}" if rest else ""))
        elif "disqualify" not in act.lower() and re.match(r"(continue|qualify|keep|still|strong|good|fit|ideal|best|sweet|lean|buying|the best|stronger|that is the reason|that\u2019s|move to close)", act, re.I):
            ok.append(cond + (f": {norm(rest)}" if rest and head not in ("continue", "qualify", "keep") else ""))
        else:
            unclear.append({"when": cond, "say": cap(norm(act.rstrip(")")))})
    return {"ok": ok, "dq": dq, "maybe": maybe, "unclear": unclear, "note": " ".join(extra)}

def parse_objections(d):
    blocks = sec(d, "Objection Responses")
    coach = next((norm(b["text"]) for b in blocks if b["kind"] == "coach"), "")
    objs, dnc = [], None
    for b in blocks:
        if b["kind"] != "table":
            continue
        for r in b["rows"]:
            label = norm(r[0]["paras"][0]).rstrip(".")
            said = [norm(x) for x in r[0].get("sub", [])]
            quotes, notes = [], []
            for p in r[1]["paras"]:
                (notes if p.strip().startswith("(") else quotes).append(p)
            blob = " ".join(r[1]["paras"])
            if re.search(r"off your list|do not contact|do not call|remove me|stop calling|unsubscribe", label + blob, re.I) and re.search(r"improvise|word for word|Do Not Contact", blob, re.I):
                script = next((norm(q) for q in quotes), "")
                warn = " ".join(unparen(n) for n in notes) or "Read word for word. Do not improvise."
                dnc = {"id": "dnc", "label": label, "said": said, "warn": warn, "script": script}
                continue
            quotes = [norm(q) for q in quotes]
            say, ask = quotes, ""
            if len(quotes) >= 2 and quotes[-1].endswith("?"):
                say, ask = quotes[:-1], quotes[-1]
            elif len(quotes) == 1:
                ss = sentences(quotes[0])
                if len(ss) > 1 and ss[-1].endswith("?"):
                    say, ask = [" ".join(ss[:-1])], ss[-1]
            objs.append({"id": f"o{len(objs)}", "label": label, "said": said, "say": say, "ask": ask,
                         "note": " ".join(unparen(n) for n in notes), "back": ""})
    return objs, dnc, coach

def parse_ref(d):
    tabs = []
    rows = []
    for b in sec(d, "Client References"):
        if b["kind"] == "table":
            rows += [[cell(r[0]) + (f" · {cell(r[1])}" if cell(r[1]) else ""), cell(r[2])] for r in b["rows"]]
    if rows: tabs.append({"label": "Proof", "rows": rows})
    rows = []
    for b in sec(d, "Competitive Quick Dismiss"):
        if b["kind"] == "table":
            rows += [[cell(r[0]), cell(r[1])] for r in b["rows"]]
    if rows: tabs.append({"label": "Competitors", "rows": rows})
    rows, notes = [], []
    for b in sec(d, "Industry Jargon"):
        if b["kind"] == "table":
            rows += [[cell(r[0]).replace("**", ""), cell(r[1]) + (f" → {cell(r[2])}" if len(r) > 2 and cell(r[2]) else "")] for r in b["rows"]]
        elif b["kind"] == "heading":
            notes.append("**" + b["text"] + "**")
        elif b["kind"] == "para":
            notes.append(b["text"])
    if notes: tabs.append({"label": "Notes", "list": notes})
    if rows: tabs.append({"label": "Jargon", "rows": rows, "cols": 2})
    return tabs

def build(d):
    name = d["clientName"]
    pb = [b for b in sec(d, "Pitch") if b["kind"] == "para"]
    personas = [[b["persona"], norm(b["text"])] for b in pb if b.get("part") == "help" and b.get("persona")]
    if personas and not any(b.get("part") == "help" and not b.get("persona") for b in pb):
        personas = personas[1:]  # no generic line: first persona line stays as the pitch
    keep = [b for b in pb if not (b.get("persona") and [b["persona"], norm(b["text"])] in personas)]
    pitch = [norm(b["text"]) for b in keep]
    pitch_q = next((b["question"] for b in keep if b.get("question")), None)
    opener_src = [norm(b["text"]) for b in sec(d, "Opener") if b["kind"] == "para"]
    first = (opener_src or pitch[:1] or [""])[0]
    rest_pitch = pitch[1:] if not opener_src else pitch
    # opener
    ss = sentences(first)
    lines = []
    if ss and re.match(r"is this|hi|hello", ss[0], re.I) and ss[0].endswith("?") and len(ss) > 1:
        lines += [{"k": "say", "t": ss[0]}, {"k": "wait", "t": "Wait for the yes."}]
        ss = ss[1:]
    if len(ss) > 1 and ss[-1].endswith("?"):
        lines.append({"k": "say", "t": " ".join(ss[:-1])})
        perm = ss[-1]
    else:
        perm = " ".join(ss)
    if "out of the blue" not in first.lower():
        lines.append({"k": "say", "t": "I know I’m catching you out of the blue."})
    lines += [{"k": "ask", "t": perm}, {"k": "wait", "t": "Stop. The ask is small. The pause shows you’re not afraid to lose them."}]
    steps = [{"id": "open", "phase": "open", "title": "Opener · buy 30 seconds", "lines": lines,
              "tone": "Slow. Slightly above monotone. Calm, a little unbothered. No “how are you today?”",
              "branches": [{"when": "“I’m busy”", "say": "Understood. When are things quieter? Book only a time they say."}]}]
    # pitch
    pl = []
    if rest_pitch:
        for i, t in enumerate(rest_pitch):
            pl.append({"k": "ask" if i == len(rest_pitch) - 1 and t.endswith("?") else "say", "t": t})
        if pitch_q:
            pl.append({"k": "wait", "t": f"That’s {pitch_q}. Let them answer, then mark it."})
    else:
        pl += [{"k": "cue", "t": "No pitch on the sheet beyond the opener. Say what we do, as a peer, in one sentence"},
               {"k": "say", "t": norm(d.get("blurb", ""))}]
    steps.append({"id": "pitch", "phase": "pitch", "title": "Pitch · short, then a question", "lines": pl,
                  "tone": "Say it, ask, then stop talking.",
                  "guard": ("Know their title? Swap the first line for theirs (R → Who you call). " if personas else "") + "No invented numbers, features or customers."})
    # questions
    qs = []
    blocks = sec(d, "Qualifying Questions")
    i = 0
    while i < len(blocks):
        if blocks[i]["kind"] == "question":
            q = blocks[i]; j = i + 1; notes = []
            while j < len(blocks) and blocks[j]["kind"] != "question":
                notes.append(blocks[j]); j += 1
            p = parse_question(q, notes)
            qs.append({"id": "q" + str(len(qs) + 1), "q": True, "label": q["label"], "must": q.get("ask") == "must",
                       "title": f"{q['label']} · {'must ask' if q.get('ask') == 'must' else 'after booking'}",
                       "say": norm(q["text"]), **{k: v for k, v in p.items() if v}})
            i = j
        else:
            i += 1
    must = [q for q in qs if q["must"]]; late = [q for q in qs if not q["must"]]
    for q in must + late:
        q["phase"] = "fit" if q["must"] else "lock"
    if must and not pitch_q:
        steps.append({"id": "bridge", "phase": "fit", "title": "Bridge · earn the questions",
                      "tone": "Light. Justify the questions, ask permission, then straight into Q1.",
                      "lines": [{"k": "cue", "t": "They didn’t shut you down. Don’t interrogate, ask permission."},
                                {"k": "ask", "t": "Appreciate that, {name}. So I don’t waste your time, and so the team knows what to show you, mind if I ask a few quick ones?"},
                                {"k": "wait", "t": "Wait for the yes. No new pitch. Go straight to the first question."}],
                      "guard": "Must-asks now. The rest wait until the meeting is booked: highest trust, truer answers."})
    steps += must
    objs, dnc, coach = parse_objections(d)
    # book
    close = [norm(b["text"]) for b in sec(d, "Close the call") if b["kind"] == "para"]
    bl = [{"k": "say" if not (i == len(close) - 1 and t.endswith("?")) else "ask", "t": t} for i, t in enumerate(close)]
    steps.append({"id": "book", "phase": "book", "title": "Book · soft ask, small yes", "lines": bl,
                  "tone": "Easy and assumptive. The ask must never be bigger than the trust you’ve built.",
                  "guard": coach or "Never “are you interested?”. Book only a time they say themselves. Read it back in their time zone. Work email only, spell it back."})
    if late:
        steps.append({"id": "lock", "phase": "lock", "title": "Lock in · last thing before I cut you loose",
                      "tone": "Relaxed. They’ve committed, trust is at its peak. Let the answers come.",
                      "lines": [{"k": "say", "t": "Appreciate that. Looking forward to **[Day]**."},
                                {"k": "ask", "t": "Last thing, so the team shows you the right thing: a few quick ones."},
                                {"k": "wait", "t": "Let them talk."}],
                      "guard": "A DQ answer from here still means the client may reject the meeting. Flag it, don’t argue."})
        steps += late
    steps.append({"id": "wrap", "phase": "wrap", "title": "Wrap · confirm and close",
                  "tone": "Same calm tone to the end. Confirm, thank, go.",
                  "lines": [{"k": "say", "t": "Perfect. I’ve got **[Day] at [Time]**, your time zone."},
                            {"k": "say", "t": "I’ll send the invite to your work email. What is it? Let me spell it back to you."},
                            {"k": "say", "t": "Thanks, {name}. Speak on **[Day]**."},
                            {"k": "cue", "t": "Log the call (E). Say it the same way every call, so a bad result tells you which line lost them."}]})
    labels = {"open": "Opener", "pitch": "Pitch", "fit": "Fit check", "book": "Book", "lock": "Lock in", "wrap": "Wrap"}
    phases = [{"id": p, "label": labels[p]} for p in labels if any(s["phase"] == p for s in steps)]
    for o in objs:
        if not o["say"]: o["say"], o["ask"] = [o["ask"] or o["note"]], ""
    more = [[o["label"], " ".join(o["say"] + [o["ask"]]).strip()] for o in objs[10:]]
    ref = ([{"label": "Who you call", "rows": personas}] if personas else []) + ([{"label": "More answers", "rows": more}] if more else []) + parse_ref(d)
    return {"name": name, "slug": d["slug"], "goal": d.get("blurb", ""), "phases": phases, "steps": steps,
            "objections": objs[:10], "dnc": dnc,
            "exit": {"must": "Appreciate you being straight with me. Sounds like this isn’t the right fit, so I won’t take more of your time. Have a good one.",
                     "late": "Flag it: the client may reject meetings like this. Note it in the record and tell your lead before submitting."},
            "ref": ref}

def main(src):
    data = [json.load(open(os.path.join(src, f))) for f in sorted(os.listdir(src)) if f.endswith(".json")] if os.path.isdir(src) else json.load(open(src))
    os.makedirs(OUT, exist_ok=True)
    manifest = []
    for d in data:
        manifest.append([d["slug"], d["clientName"]])
        if d["slug"] in HAND:
            continue
        c, path = build(d), os.path.join(OUT, d["slug"] + ".js")
        m = os.path.exists(path) and re.search(r'pron: "([^"]+)"', open(path).read())
        if m: c["pron"] = m.group(1)
        js = "window.CLIENTS=window.CLIENTS||{};window.CLIENTS[%s]=%s;\n" % (json.dumps(d["slug"]), json.dumps(c, ensure_ascii=False))
        open(path, "w").write(js)
    mp = os.path.join(OUT, "manifest.js")  # keep dashboard-only clients that the source doesn't have
    if os.path.exists(mp):
        manifest += [m for m in json.loads(open(mp).read().split("=", 1)[1].rstrip().rstrip(";")) if m[0] not in {x[0] for x in manifest}]
    manifest.sort(key=lambda m: m[1].lower())
    open(os.path.join(OUT, "manifest.js"), "w").write("window.MANIFEST=%s;\n" % json.dumps(manifest, ensure_ascii=False))
    print(len(manifest), "clients")

if __name__ == "__main__":
    main(sys.argv[1])
