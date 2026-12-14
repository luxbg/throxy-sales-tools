# maestro-automute

Personal tool for the Maestro web dialer. It keeps the dialer tab muted until a human answers, and hangs up on voicemail, call screeners and phone menus.

A Chrome/Dia extension (`extension/`) captures the dialer tab's audio and streams it to a local Python bridge (`live.py`, WebSocket on `127.0.0.1:8765`). The bridge decides per call and sends back `muted` / `unmuted` / `hangup`. The extension sets the tab's gain and clicks End call. If the bridge goes down, the extension fails safe (gain 1, audible).

## How it decides (default: acoustic policy)
No transcription is used for decisions.
1. **Timing unmute** (`fast.FastUnmute`): Silero VAD on every 32 ms frame. A short greeting (<= 0.8 s) followed by a 0.8 s pause unmutes within the first 3 s; a silent pickup unmutes at 2 s.
2. **Hang-up checks** every 0.5 s while t <= 5 s: acoustic features (`features.py`) go to Jev (`jev-1.14.0`, typesafe.ai) as text: machine when P(voicemail + screener + menu) >= 0.5 -> hang up (re-mute first if already unmuted). Still muted at t >= 2.5 s (longer greeting) and P(human) >= 0.9 -> unmute. Jev down or slower than 1.5 s: no hang-up.

   A free local rule (>= 1.5 s of speech with no 0.6 s pause yet, or a >= 500 Hz pure tone) is shown in the panel only. `--any` restores the older policy (both machine: hang up; they disagree: unmute), `--rule-only` its narrower variant. Replay: Jev alone lets 20/315 talking machines through vs 82 for `--any`, 0/41 humans hung up (before the 2.5 s human unmute; with it: 23/315 heard).
3. **Panel transcript** (display only, never a decision): Whisper large-v3 on each finished utterance.

Detailed reports and numbers stay local (they quote real calls).

## Native bridge (`native/`)
The same bridge in Swift, without Python and without the panel transcript: same extension, same WebSocket protocol, same decisions (Jev alone hangs up, timing unmute; `--any` / `--rule-only` too), same recordings, dashboard, usage log and media pause. It reads `.env`, `jev_prompt.json`, `silero_vad_v6.onnx`, `dashboard.html` from the repo folder and writes `live_calls/`, `jev_usage.jsonl`, `ext.log` there.

```bash
brew install libsoxr          # same resampler library the Python bridge uses; media-control as below
```
```bash
native/run.sh                 # builds with swift build (Command Line Tools are enough), then runs on 127.0.0.1:8765
```

Switch over: stop `./run.sh` (Ctrl-C, between calls), then `native/run.sh`. The extension reconnects by itself. Switch back the same way. No auto-restart on edits, no `--old`. To try it from another checkout: `native/run.sh --home /path/to/automute`.

Your mic (right channel) follows the default input: on default-device changes, after every call, and when the stream stops or delivers only zeros.

Checks (silent, offline):
```bash
native/.build/release/automute-bridge --home . selftest
python3 native/parity/parity.py --calls live_calls cached research   # decisions vs Python, cached Jev verdicts (also: --dis any / rule_only)
python3 native/parity/parity.py --calls live_calls hash 300          # any recordings, fake Jev = hash of the state text
python3 native/parity/ws.py                                          # socket protocol on port 8794
```
`native/parity/load.py` streams recordings to either bridge for memory / CPU measurements. Constants in `native/Sources/automute-bridge/Policy.swift` and `Features.swift` mirror `fast.py`, `acoustic.py`, `features.py`: change both, then run parity.

## Setup
macOS on Apple Silicon, system `python3` (3.12).
```bash
pip3 install -r requirements.txt
brew install media-control            # optional: pauses other media on unmute, resumes it when the call is over
echo 'TYPESAFE_API_KEY=...' > .env    # Jev key, read by acoustic.Jev (never printed)
```
`silero_vad_v6.onnx` ships in the repo. Whisper weights download from Hugging Face on first run (~3 GB).

Extension: open `chrome://extensions` in Dia (or Chrome), turn on Developer mode, **Load unpacked** and pick `extension/`. On the Maestro tab, click the Automute toolbar icon (Alt+Shift+A) once. Alt+Shift+M toggles automute.

## Run
```bash
python3 live.py
```
Wait for `ACOUSTIC path (disagree=jev): Jev ok`, `Whisper large-v3 loaded`, then `bridge ready on ws://127.0.0.1:8765`. After reloading the extension and the Maestro tab, the log shows `capture rate 48000`. The panel's dry-run switches ("WOULD MUTE" / "WOULD HANG UP") start off.

The panel is a small state badge: hold it to drag it anywhere (spot is remembered; double-click the grip to reset). Hover it, or click the state, for the reason and switches. A dashed edge means something is still a dry run.

While developing, `./run.sh` (same flags) restarts the bridge whenever a top-level `.py` file changes. The extension unmutes while the bridge is down, and a call already connected when the bridge comes back is unmuted and never judged; the interrupted call's recording is saved on exit.

**Media:** when the bridge unmutes a call it pauses whatever is playing. When that call is muted again, hung up or over, and it had paused something, it resumes playback.

**Dashboard:** http://127.0.0.1:8765/dash. It lists every recording with play-back "as you heard it" (silent until the bridge unmuted, with the chime) or everything, markers for connect / unmute / hang-up / Jev checks / when you started talking, and Jev tokens and cost (today, live total, per call; `jev_usage.jsonl`). Calls recorded before decisions were logged show replayed-policy markers, tagged "replay".

| flag | effect |
|---|---|
| `--any` | older policy: rule + Jev both machine hangs up, disagreement unmutes |
| `--rule-only` | like `--any`, but unmute only when the rule says machine and Jev doesn't (plus P(human) >= 0.9 after 3 s) |
| `--no-transcript` | no Whisper (saves ~2-4 GB); decisions identical |
| `--no-mic` | don't record your mic into the right channel |
| `--old` | previous decider: Whisper-small + Haiku via the `claude` CLI (`bridge.py`, `haiku_prompt.txt`) |

## Tests
All silent (no audio played, no browser). Some use the real Jev API a little, and the replays read recordings in `live_calls/` plus reference data under `research/`.
```bash
python3 tests/test_fast.py          # call base: call split/rejoin, inbound, timing unmute, media pause
python3 tests/test_acoustic.py      # acoustic policy, threading, Jev timeout, transcript
python3 tests/test_rec.py           # stereo recording, load, prune
python3 tests/test_resampler.py     # capture resampler: no clicks at frame edges
python3 tests/replay_acoustic.py jev        # all labelled calls through Acoustic, cached Jev (also: any, rule_only)
python3 tests/replay_acoustic.py rule_only
python3 tests/ws_acoustic.py        # real live.serve() on port 8798 with a fake extension client
python3 bridge.py                   # --old path self-check
```

## Layout
| path | what |
|---|---|
| `live.py` | entry: WebSocket bridge, recording, mic, `--old` decider (`Live`) |
| `acoustic.py` | default decider (`Acoustic`), Jev client, panel transcript |
| `fast.py` | shared call base: call split/rejoin, pre-roll, inbound, state push, timing unmute |
| `features.py` | acoustic features + Jev state text |
| `bridge.py` | VAD, segmenter, Whisper STT, hallucination filter, `--old` Haiku pool and rules |
| `jev_prompt.json`, `haiku_prompt.txt` | Jev questions (feat_v2), Haiku system prompt (`--old`) |
| `extension/` | Dia/Chrome MV3 extension: tab capture, gain, panel, End-call click |
| `tests/` | tests above |
| `docs/` | test report |
| `research/` | experiments behind the policy, one folder per topic (reports stay local: they quote real calls); `research/old/` holds the first prototypes |

Research scripts are not needed to run the bridge. Some use their own venvs (`research/asr_bench/.venv`, `research/asr_round2/.venv-*`), which are not in git.

## Privacy
Recordings (`live_calls/`, `mic_rec/`, `clips_human/`, `demo/`), transcripts and logs (`*.jsonl`, `*.log`), audio files, pages with embedded audio (`*.html`), `.env` and model weights are gitignored. `live.py` keeps `live_calls/` under 3 GB, oldest first.
