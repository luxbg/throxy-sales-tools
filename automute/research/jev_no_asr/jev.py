"""Jev client for no-ASR states. ask(state, questions, assets=None) -> answers + usage + ms.
Key from ../../.env (TYPESAFE_API_KEY, never printed). Images need jev-1.14.0 + the Danger-Zone header."""
import json, ssl, time, urllib.request
from pathlib import Path
import certifi
A = Path(__file__).parent.parent
KEY = next(l.split("=", 1)[1].strip() for l in open(A.parent / ".env") if l.startswith("TYPESAFE_API_KEY="))
CTX = ssl.create_default_context(cafile=certifi.where())
URL = "https://api.typesafe.ai/v1/systemone"
PRICE = 0.042 / 1e6  # $ per input token

def ask(state, questions, assets=None, model="jev-1.14.0"):
    body = {"model": model, "state": state, "questions": questions}
    h = {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"}
    if assets: body["assets"] = assets; h["TypeSafe-Danger-Zone-Images"] = "true"
    req = urllib.request.Request(URL, json.dumps(body).encode(), h)
    err = None
    for attempt in range(4):
        try:
            t = time.perf_counter()
            r = json.load(urllib.request.urlopen(req, timeout=30, context=CTX))
            return {"answers": r["answers"], "tok": r.get("usage", {}).get("input_tokens"), "jev_ms": round((time.perf_counter() - t) * 1000)}
        except urllib.error.HTTPError as e:
            err = f"{e.code} {e.read()[:300]!r}"
            if e.code < 500 and e.code != 429: break
        except Exception as e: err = str(e)
        time.sleep(2 ** attempt)
    return {"error": err}
