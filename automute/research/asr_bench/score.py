"""Score every engine's results.jsonl against labels, turbo transcripts and noise clips. Prints markdown tables."""
import json, re, statistics, unicodedata
from collections import defaultdict
from clips import ROOT, load_clips

ENGINES = ["turbo", "parakeet", "parakeet/coreml", "qwen3", "qwen3/cc", "nemotron", "nemotron/cc"]
MACHINE = re.compile(r"voice ?mail|mail ?box|mobilbox|combox|sprachbox|mailbox|messagerie|repondeur|anrufbeantworter"
    r"|not available|unavailable|is not reachable|cannot be reached|can't be reached|leave (a|your) (message|name)"
    r"|after the (tone|beep)|record your (name|message)|state your name|reason for (your )?call|call assist|screening"
    r"|the person you('re| are) (calling|trying)|number you (have )?dialed|subscriber|please hold|stay on the line"
    r"|nicht erreichbar|hinterlassen|nach dem (signal|ton|piep)|weitergeleitet|kein anschluss|momentan nicht"
    r"|laissez|laisser (un|votre) message|apres le (bip|signal)|n'?est pas disponible|indisponible|pas joignable"
    r"|buzon|deje (su|un) mensaje|no esta disponible|ingesproken|inspreken|niet bereikbaar|na de (piep|toon)"
    r"|telefonsvarer|besked|indtal|ikke tilgaengelig|rostbrevlada|meddelande|segreteria|lasciate? un messaggio"
    r"|caixa postal|deixe (sua|uma) mensagem|correo de voz|your call|whom? (is|am i) speaking|with whom"
    r"|you'?ve reached|can'?t (get to|take|come to) the phone|couldn'?t pick up|leave me a message|reason for|name and reason"
    r"|calling assistant|trying to reach|person you'?re calling|messaging service|mobile ?box|movie box|welcome to|thank you for calling"
    r"|ihren namen|grund ihres|teilnehmer|nicht entgegen|erreichbar|willkommen|calmbox|kundenbetreuung"
    r"|enregistrez|votre nom|le motif|boite a messages|abonne|ne souhaite pas|tentez de joindre|bienvenue|au poste"
    r"|telefonica|non e disponibile|tu nombre|movistar|horario|ik ben er (momenteel |nu )?niet|telefonsvar|kommit till|apos o")
HUMAN = re.compile(r"^(hello|hallo|hi|hey|hej|hei|allo|bonjour|oui|ja|yes|yeah|yep|speaking|hola|diga|digame|bueno"
    r"|pronto|si|moin|servus|guten (tag|morgen)|goedemiddag|goedemorgen|goedendag|met)\b|who'?s calling|who is (this|calling)"
    r"|wer ist (da|dran)|qui est a l'appareil|c'est qui|met wie|quien (es|habla)|\?$")

def norm(t):
    t = unicodedata.normalize("NFKD", (t or "").lower())
    return "".join(ch for ch in t if not unicodedata.combining(ch)).strip()

def words(t): return re.findall(r"\w+", norm(t))

def edit(a, b):
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1): cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]

def err(hyp, ref, unit):
    r, h = (words(ref), words(hyp)) if unit == "w" else ("".join(words(ref)), "".join(words(hyp)))
    return None if not r else min(1.0, edit(h, r) / len(r))

def lang2(l):
    if not l: return None
    l = l.lower(); names = {"english": "en", "german": "de", "french": "fr", "dutch": "nl", "spanish": "es", "italian": "it",
        "portuguese": "pt", "swedish": "sv", "danish": "da", "polish": "pl", "czech": "cs", "arabic": "ar", "russian": "ru"}
    return names.get(l, l[:2])

# bridge.clean's text filters (stoplist + filler), copied so the bench needn't import onnxruntime
HALLU = {"thank you", "thank you very much", "thanks for watching", "you", "bye"}
FILLER = {"oh", "well", "mm", "mhm", "hmm", "uh", "um", "ah", "eh", "so"}
def app_kept(t):
    n = re.sub(r"[^\w\s']", "", (t or "").lower()).strip()
    return bool(n) and n not in HALLU and not set(n.split()) <= FILLER

def is_machine(t): return bool(MACHINE.search(norm(t)))
def is_human(t): return bool(HUMAN.search(norm(t))) and not is_machine(t) and len(words(t)) <= 10

def pct(x): return f"{100 * x:.0f}%" if x is not None else "–"
def q(v, p): return sorted(v)[min(len(v) - 1, int(p * len(v)))] if v else None

if __name__ == "__main__":
    clips = {c["id"]: c for c in load_clips()}
    res = {}
    for e in ENGINES:
        p = ROOT / e / "results.jsonl"
        if p.exists(): res[e] = {r["id"]: r for r in map(json.loads, open(p))}
    meta = {e: json.load(open(ROOT / e / "meta.json")) for e in res}
    if "qwen3" in res and "qwen3/cc" in res:  # auto first; off-list language (mostly Chinese on unclear clips) -> rerun forced
        Q = {"English", "German", "French", "Dutch", "Spanish", "Italian", "Portuguese", "Swedish", "Danish", "Polish", "Czech", "Arabic"}
        a, f = res["qwen3"], res["qwen3/cc"]
        res["qwen3/hybrid"] = {i: (r if r["lang"] in Q or not words(r["text"]) or not clips[i]["cc_lang"] else {**f[i], "ms": r["ms"] + f[i]["ms"]}) for i, r in a.items()}
        meta["qwen3/hybrid"] = meta["qwen3"]
    calls = defaultdict(list)
    for c in clips.values(): calls[c["file"]].append(c)

    print("## Latency per clip (warm, ms)\n\n| engine | speech p50 | speech p95 | noise p50 | load s | peak RSS MB | MLX peak MB |\n|---|---|---|---|---|---|---|")
    for e, R in res.items():
        sp = [R[i]["ms"] for i, c in clips.items() if c["kind"] == "speech" and i in R]
        no = [R[i]["ms"] for i, c in clips.items() if c["kind"] == "noise" and i in R]
        m = meta[e]
        print(f"| {e} | {q(sp, .5):.0f} | {q(sp, .95):.0f} | {q(no, .5):.0f} | {m.get('load_s', 0):.0f} | {m.get('peak_rss_mb')} | {m.get('mlx_peak_mb', '–')} |")

    print("\n## Decision cues per call (first 10 s; any clip)\n")
    subs = ["voicemail", "screener", "carrier", "ivr"]
    print("| engine | " + " | ".join(f"machine cue: {s}" for s in subs) + " | machine cue: all | human cue on human | false machine cue on human | false human cue on machine |")
    print("|---" * (len(subs) + 5) + "|")
    for e, R in res.items():
        hit = defaultdict(list); hh, fm, fh = [], [], []
        for f, cs in calls.items():
            cs = [c for c in cs if c["kind"] == "speech"]
            texts = [R[c["id"]]["text"] for c in cs if c["id"] in R]
            lab, sub = cs[0]["label"] if cs else None, cs[0]["sub"] if cs else None
            if not cs: continue
            m, h = any(map(is_machine, texts)), any(map(is_human, texts))
            if lab == "machine": hit[sub].append(m); hit["all"].append(m); fh.append(h and not m)
            else: hh.append(h); fm.append(m)
        mean = lambda v: sum(v) / len(v) if v else None
        print(f"| {e} | " + " | ".join(pct(mean(hit[s])) for s in subs + ["all"]) + f" | {pct(mean(hh))} | {pct(mean(fm))} | {pct(mean(fh))} |")
    n_m = {s: sum(1 for cs in calls.values() if cs[0]["label"] == "machine" and cs[0]["sub"] == s and any(c["kind"] == "speech" for c in cs)) for s in subs}
    print(f"\nCalls with speech clips: {n_m}, human {sum(1 for cs in calls.values() if cs[0]['label'] == 'human' and any(c['kind'] == 'speech' for c in cs))}")

    print("\n## Agreement with turbo transcript (speech clips; turbo is NOT ground truth) + hallucination + LID\n")
    print("| engine | CER p50 | mean CER | mean WER | empty on speech | text on noise clips | ...after app filter | text on silence calls | LID = label lang | LID = phone country |\n|---|---|---|---|---|---|---|---|---|---|")
    for e, R in res.items():
        sp = [(c, R[i]) for i, c in clips.items() if c["kind"] == "speech" and i in R]
        ce = [x for c, r in sp if (x := err(r["text"], c["turbo_ref"], "c")) is not None]
        we = [x for c, r in sp if (x := err(r["text"], c["turbo_ref"], "w")) is not None]
        empty = sum(not words(r["text"]) for c, r in sp) / len(sp)
        noise = [(c, R[i]) for i, c in clips.items() if c["kind"] == "noise" and i in R]
        hal = sum(bool(words(r["text"])) for c, r in noise) / len(noise)
        hf = sum(bool(words(r["text"])) and app_kept(r["text"]) for c, r in noise) / len(noise)
        sil = [r for c, r in noise if c["sub"] == "silence"]; hs = sum(bool(words(r["text"])) for r in sil) / len(sil)
        lid = [(lang2(r.get("lang")), c["lang"], c["cc_lang"]) for c, r in sp if c["lang"] and words(r["text"])]
        has = [x for x in lid if x[0]]
        l1 = sum(a == b for a, b, _ in has) / len(has) if has else None
        l2 = [a == cc for a, _, cc in has if cc]; l2 = sum(l2) / len(l2) if l2 else None
        print(f"| {e} | {q(ce, .5):.2f} | {statistics.mean(ce):.2f} | {statistics.mean(we):.2f} | {pct(empty)} | {pct(hal)} | {pct(hf)} | {pct(hs)} | {pct(l1)} | {pct(l2)} |")

    print("\n## Per language (label lang): mean CER vs turbo / machine-cue hit on machine calls\n")
    langs = [l for l, _ in sorted(((l, sum(c["lang"] == l for c in clips.values())) for l in {c["lang"] for c in clips.values() if c["lang"]}), key=lambda x: -x[1])]
    print("| engine | " + " | ".join(f"{l} (n={sum(1 for cs in calls.values() if cs[0]['lang'] == l)})" for l in langs) + " |\n" + "|---" * (len(langs) + 1) + "|")
    for e, R in res.items():
        cells = []
        for l in langs:
            ce = [x for i, c in clips.items() if c["kind"] == "speech" and c["lang"] == l and i in R and (x := err(R[i]["text"], c["turbo_ref"], "c")) is not None]
            mc = [any(is_machine(R[c["id"]]["text"]) for c in cs if c["kind"] == "speech") for cs in calls.values()
                  if cs[0]["lang"] == l and cs[0]["label"] == "machine" and any(c["kind"] == "speech" for c in cs)]
            cells.append(f"{statistics.mean(ce):.2f} / {pct(sum(mc) / len(mc)) if mc else '–'}" if ce else "–")
        print(f"| {e} | " + " | ".join(cells) + " |")

    print("\n## When is the cue available? (seconds from clip start, clips whose final text has a cue)\n")
    print("| engine | n | p50 | p95 |\n|---|---|---|---|")
    for e, R in res.items():
        t = []
        for i, c in clips.items():
            r = R.get(i)
            if not r or c["kind"] != "speech" or not (is_machine(r["text"]) or is_human(r["text"])): continue
            if "events" in r:  # streaming: first partial with a cue, at audio time + compute of that step
                hit = next((ev for ev in r["events"] if is_machine(ev[2]) or is_human(ev[2])), r["events"][-1])
                t.append(hit[0] + hit[1] / 1000)
            else: t.append(c["end"] - c["start"] + r["ms"] / 1000)  # batch: utterance end + latency
        print(f"| {e} | {len(t)} | {q(t, .5):.2f} | {q(t, .95):.2f} |")
    if "nemotron" in res:
        R = res["nemotron"]
        fin = [r["final_ms"] for r in R.values()]; ch = [x for r in R.values() for x in r["chunk_ms"]]
        print(f"\nNemotron streaming: per-160ms-chunk compute p50 {q(ch, .5):.0f} ms / p95 {q(ch, .95):.0f} ms; "
              f"finalize after utterance end p50 {q(fin, .5):.0f} ms / p95 {q(fin, .95):.0f} ms; delay setting {meta['nemotron'].get('delay_ms')} ms")
