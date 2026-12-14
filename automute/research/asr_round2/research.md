## Research: candidates and whether they run on this Mac (2026-11-28)

Builds on `../ASR_RESEARCH.md` (2026-11-27). New here: what actually loads on the M3 Pro and how.

| model | params | our languages | Mac path that works | streaming | licence | benched? |
|---|---|---|---|---|---|---|
| Qwen3-ASR 0.6B | 0.6B | en de fr nl es pt it sv da pl cs ar (no no/is) | MLX 8-bit (`mlx_qwen3_asr`) | no (2 s chunks, vLLM only) | Apache-2.0 | yes |
| Qwen3-ASR 1.7B | 1.7B | same | MLX 8-bit | no | Apache-2.0 | yes |
| Whisper large-v3 (full) | 1.55B | all | mlx-whisper fp16 | no (30 s window) | MIT | yes (reference + bench) |
| Whisper large-v3-turbo, forced | 0.8B | all | mlx-whisper | no | MIT | yes |
| Whisper base/small LID only | 74M/244M | all | mlx-whisper, truncated encoder (`lid.py`) | n/a | MIT | yes (as a language router) |
| Parakeet TDT 0.6B v3 | 0.6B | 25 EU (no no/ar/is), no LID input | CoreML/ANE via FluidAudio (Swift) | chunked | CC-BY-4.0 | yes |
| Canary-1B-v2 | 1B | 25 EU (no no/is), language must be given | MLX q8 (`mlx_audio`, `Mediform/canary-1b-v2-mlx-q8`) | no | CC-BY-4.0 | yes |
| Canary-1B-flash / 180M-flash | 0.9B / 182M | en de fr es only | NeMo 3.0 on CPU | no | CC-BY-4.0 | yes (NeMo CPU) |
| FastConformer hybrid multilingual large pc | 114M | be de en es fr hr it pl ru uk (**no nl pt sv da**) | NeMo on CPU (NGC only, not on HF) | no (multilingual cache-aware FastConformer = Nemotron 3.5, row below) | CC-BY-4.0 | yes (NeMo CPU) |
| Nemotron 3.5 ASR streaming 0.6B (cache-aware FastConformer) | 0.6B | all incl. no | MLX (`mlx_audio`) / CoreML | **yes** | OpenMDW | round 1 (55% machine cue, weak) |
| Cohere Transcribe 03-2026 | 2B | en de fr nl es pt it pl ar (no sv da no) | official weights gated; ungated MLX mirror broken | no | Apache-2.0 | attempted, failed |
| Voxtral Mini 3B | 3B | en es fr pt de nl it (no Nordic) | community MLX 8-bit does not load in mlx_audio | no (Realtime 4B is, but vLLM only) | Apache-2.0 | attempted, failed |
| Granite Speech 5.0 2B | 2B | en fr de es pt | MLX (`mlx_audio`) | no | Apache-2.0 | no: misses nl/it/Nordic |
| Granite Speech 5.0 470M TurboCTC | 470M | **English only** | MLX | no | Apache-2.0 | no |
| SenseVoice-Small | 234M | en only of ours (zh ja ko yue) | sherpa-onnx / MLX | no | custom FunASR | no |
| Moonshine v2 | 26–200M | en (es ar separate, non-commercial) | ONNX | yes | MIT (en) | no: English only |
| Kyutai STT 1B | 1B | en fr only | moshi-mlx | yes | CC-BY-4.0 | no: en/fr only |
| Meta MMS-1B / Omnilingual CTC | 0.3–1B | all | PyTorch / Swift MLX port | no | CC-BY-NC / Apache | no: no punctuation, adapter per language, no Mac Python path quickly usable |

### Cloud streaming (not benchmarked: no key in this environment, and call audio is real people's speech)

List prices read from the vendors' pricing pages on 2026-11-28 (Google's page did not render; not included).

| service | streaming price | multilingual | free tier | documented latency |
|---|---|---|---|---|
| Deepgram Nova-3 | $0.0048/min mono-lingual, **$0.0058/min multilingual** | yes (code-switching) | $200 credit | not on page (vendor marketing: sub-300 ms) |
| AssemblyAI STT-3.7 Realtime | $0.30/h = $0.005/min | yes | $50 credit | not on page |
| Speechmatics Melia 1 realtime | $0.40/h = $0.0067/min | yes | $100 credit | not on page |
| OpenAI gpt-4o-transcribe / mini | $0.006 / $0.003 per min (batch); gpt-live-transcribe $0.017/min | yes | none | not on page |
| ElevenLabs Scribe v2 Realtime / v3 Live | $0.22/h = $0.0037/min | 90+ langs | 2.5 h realtime | "~150 ms" (Scribe v2 Realtime) |

At ~10 s of audio per call and ~500 calls/day, any of these is ≈ $0.30–0.50/day. Network round trip (Europe ↔ US) adds 100–200 ms on top.
