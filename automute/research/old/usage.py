"""Share of Claude usage in the last N hours (default 5): automute's Haiku bridge vs everything else.
Reads the local transcripts in ~/.claude/projects and weights tokens by API price (a proxy for plan limits).
Usage: python3 usage.py [hours]"""
import collections, datetime as D, glob, json, os, sys

PRICE = {"haiku": (1, 1.25, .1, 5), "sonnet": (3, 3.75, .3, 15), "opus": (5, 6.25, .5, 25)}  # $/M in, write, read, out
KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
since = (D.datetime.now(D.timezone.utc) - D.timedelta(hours=float(sys.argv[1]) if len(sys.argv) > 1 else 5)).isoformat()
cost, calls = collections.Counter(), collections.Counter()
for f in glob.glob(os.path.expanduser("~/.claude/projects/*/*.jsonl")):
    proj = os.path.basename(os.path.dirname(f))
    for line in open(f, errors="ignore"):
        try: r = json.loads(line)
        except ValueError: continue
        m = r.get("message")
        if not isinstance(m, dict) or not m.get("usage") or r.get("timestamp", "") < since: continue
        model = m.get("model", "?"); fam = next((k for k in PRICE if k in model), "sonnet")
        who = "automute Haiku bridge" if proj.endswith("automute") and fam == "haiku" else f"other ({model})"
        cost[who] += sum((m["usage"].get(k) or 0) * PRICE[fam][i] for i, k in enumerate(KEYS)) / 1e6; calls[who] += 1
total = sum(cost.values()) or 1
for who, c in cost.most_common(): print(f"{100 * c / total:5.1f}%  {calls[who]:5d} calls  {who}")
