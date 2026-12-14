# Voicemail auto-mute: plan, then build on test audio

## Goal
I make cold calls on a web dialer. I want a local tool that keeps **the call audio muted by default** and **unmutes it only when a real human answers**, so I never hear voicemails, carrier messages or call screeners. This is for personal use on my own Mac.

**Mute only the dialer's call audio, never the headset or system output.** I listen to other things while dialing. Everything else must keep playing normally the whole time.

Work in two phases:
1. **Plan.** Write the plan, end it with an "Unresolved Questions" list, then STOP and wait for my OK.
2. **Build the offline pipeline on recorded test audio.** Replay real call audio as if it were live, then measure latency and accuracy. The browser extension comes after the pipeline works.

## Hard constraints
- **No Anthropic API key.** I have no API credits. Use my Claude Code subscription through a warm headless session:
  - binary: `claude` (v2.0.76). Use this absolute path; an older 2.0.22 is also on PATH.
  - command: `claude -p --model haiku --tools "" --system-prompt <...> --input-format stream-json --output-format stream-json --verbose`
  - each input line: `{"type":"user","message":{"role":"user","content":"..."}}`
  - read the `"result"` lines from the output.
  - Haiku wraps its JSON in ```json fences, so parse the label with a regex.
  - Use stdin pipes (not DEVNULL) for the warm session.
- **Latency:** under 1 s from the end of the prospect's utterance to the mute decision.
  - Measured: cold `claude -p` takes about 5.0 s; a warm session takes about 0.6 s median.
  - Keep one warm session plus a spare, and reset every ~100 checks.
  - Add this line to the system prompt: "Each user message is a new, independent snapshot, usually from a different call. Ignore all earlier messages and judge only the latest snapshot."
- **Languages:** STT must handle European, North American, South American and Mexican languages (EN, DE, FR, ES, PT, NL, DA, IT…), with language auto-detected per utterance.
- Everything runs locally. Mac is an M3 Pro with 18 GB RAM, macOS 27. ffmpeg is at /opt/homebrew/bin, and BlackHole 16ch is installed.

## Behavior spec (my decisions, do not change without asking)
- **Call audio muted by default.** It stays muted until a real human is detected, and only then unmutes. Never mute anything outside the dialer.
- **Fail safe:**
  - If the transcript is garbage or just "hello", unmute and alert me.
  - If there's silence after connect, unmute after a short grace period (about 2 s, tunable).
- **Inbound calls:** when the dialer shows "INBOUND — THEY CALLED YOU", unmute instantly and alert me.
- **Voicemail stays muted** only when the classifier gives voicemail with confidence ≥ 0.9.
- **Mid-sentence starts:** a definite voicemail counts as voicemail; if it's uncertain, treat it as human.
- **Count as voicemail:**
  - carrier messages, e.g. "…is not available, please leave…" and "…بعد سماع الصفارة"
  - AI call screeners: "Hi, I'm Gemini, on a recorded line…" and iPhone's "If you record your name and reason for calling…", which is very frequent
  - "number not in service" messages
- **Judge per call, not per snapshot.**
  - A new call starts when the prospect name + phone number changes, or when the call timer resets.
  - Within a call, the tool accumulates the transcript.
  - Once the tool unmutes for a human, it stays unmuted for that call. This lock lives in code, not in the model.
- Calls are short. The dialer already hangs up on most voicemails; this tool only spares me hearing them.

## The dialer (seen in a screen study)
- URL: `app.maestro.throxy.com` (page title "Cockpit - Maestro"), running in the **Dia** browser (Chromium). Confirm Dia can load an unpacked extension.
- Fields visible in the DOM:
  - call status: "CALL CONNECTED"; "Talk track - Starting/Listening"
  - inbound label
  - prospect: name, title · company, Phone (+49…), Location, Timezone
  - call timer
  - buttons: End call, Voicemail, Lead, Calendar
- The dialer **does not provide live transcription** (it only transcribes calls over 20 s), so we need our own STT.
- "Pulse — SDR performance" is a company panel in the same tab. Ignore it and don't touch it.

## Audio findings
- System output carries the prospect audio. The mic track bleeds prospect audio too, so **detect on the system/call track only**.
- System capture also picks up my other audio (music, videos), so it must not be the detection source live. We need **the dialer tab's audio alone**. Options to compare in the plan:
  - **Preferred:** the extension captures the dialer tab with `chrome.tabCapture` in an offscreen document, which takes over that tab's playback.
    - It sends the audio to the local bridge for STT.
    - It plays the audio back through an AudioContext only while unmuted.
    - Other apps and tabs are untouched, and no BlackHole is needed.
  - Fallback: route only the dialer's output through BlackHole, with the bridge forwarding it to the headset only while unmuted. This is harder per-app, since Dia is one app.
- STT tried: `mlx-whisper` with `mlx-community/whisper-large-v3-turbo` on silence-split utterances.
  - Accurate, but about **2.4 s per utterance**, which is too slow. Evaluate faster options: a smaller model, streaming/partial decoding, or other on-device engines.
  - Benchmark at least two options on the test audio.
- Whisper hallucinates on short silence ("Thank you.", "시청해주셔서 감사합니다", "おやすみなさい"). These need a filter, and a hallucination must never cause an unmute.

## Test data: `./`
Real shift data from 17:45–18:16:
- `audio/*-call.caf`: system audio, 16 kHz mono, 5-minute files. `*-me.caf` is my mic and is ignored for detection.
- `transcripts.jsonl` (371 rows): `{"t","who":"call"|"me","lang","dur","text"}`, from whisper large-v3-turbo. This is a starting point for hand labels.
- `screens.jsonl` (584 rows): dialer OCR per screen change, with `frames/HHMMSS.jpg`. Use them to find call boundaries, names and inbound calls by timestamp.
- `analyze.py`: existing silence-split and transcribe code to reuse (`speech_spans`, `transcribe`).
- Earlier classifier test results (text-only, 40+ cases, all languages): mostly correct.
  - Failures: C2 and C9 above.
  - Streaming pairs: partial snapshots of "Hi, this is Mark…" got labelled voicemail too early.

Classifier prompt changes I proposed earlier and never applied. Fold them in:
- per-language voicemail phrases
- a rule for recording-only fragments
- a third-person receptionist rule
- the mid-sentence rule above
- empty-transcript handling for the default-muted design
- AI call screener examples

## Phase 2 deliverable (after I approve the plan)
- A replay harness:
  - streams `*-call.caf` in real time
  - segments speech and runs STT
  - splits calls using the boundaries from `screens.jsonl`
  - runs the warm Haiku session and applies the mute logic
- Report per call:
  - the decision
  - latency from speech end to decision
  - the STT latency vs. the LLM latency
- A small hand-labeled set built from the test data, covering human, voicemail, screener, silence and inbound. Report accuracy, with **dangerous errors first** (a human left muted).
- Keep code minimal. No extension or BlackHole routing yet, just the pipeline proven on recordings.
