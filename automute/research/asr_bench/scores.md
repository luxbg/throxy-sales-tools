## Latency per clip (warm, ms)

| engine | speech p50 | speech p95 | noise p50 | load s | peak RSS MB | MLX peak MB |
|---|---|---|---|---|---|---|
| turbo | 1236 | 1274 | 1217 | 13 | 1803 | 2360 |
| parakeet | 85 | 117 | 83 | 1 | 1039 | 2113 |
| parakeet/coreml | 40 | 56 | 35 | 106 | 516 | – |
| qwen3 | 114 | 185 | 64 | 2 | 1154 | 1365 |
| qwen3/cc | 92 | 167 | 53 | 1 | 1144 | 1365 |
| nemotron | 136 | 310 | 106 | 1 | 835 | 933 |
| nemotron/cc | 133 | 308 | 107 | 1 | 834 | 933 |
| qwen3/hybrid | 116 | 191 | 64 | 2 | 1154 | 1365 |

## Decision cues per call (first 10 s; any clip)

| engine | machine cue: voicemail | machine cue: screener | machine cue: carrier | machine cue: ivr | machine cue: all | human cue on human | false machine cue on human | false human cue on machine |
|---|---|---|---|---|---|---|---|---|
| turbo | 75% | 78% | 76% | 56% | 75% | 69% | 0% | 2% |
| parakeet | 62% | 58% | 68% | 50% | 61% | 66% | 0% | 3% |
| parakeet/coreml | 64% | 65% | 68% | 56% | 64% | 71% | 0% | 3% |
| qwen3 | 71% | 83% | 70% | 56% | 72% | 54% | 0% | 2% |
| qwen3/cc | 65% | 83% | 70% | 50% | 68% | 66% | 0% | 2% |
| nemotron | 50% | 67% | 73% | 44% | 55% | 37% | 0% | 1% |
| nemotron/cc | 50% | 65% | 70% | 44% | 55% | 31% | 0% | 1% |
| qwen3/hybrid | 71% | 83% | 70% | 56% | 72% | 63% | 0% | 2% |

Calls with speech clips: {'voicemail': 204, 'screener': 60, 'carrier': 37, 'ivr': 18}, human 35

## Agreement with turbo transcript (speech clips; turbo is NOT ground truth) + hallucination + LID

| engine | CER p50 | mean CER | mean WER | empty on speech | text on noise clips | ...after app filter | text on silence calls | LID = label lang | LID = phone country |
|---|---|---|---|---|---|---|---|---|---|
| turbo | 0.00 | 0.14 | 0.18 | 0% | 98% | 17% | 96% | 94% | 80% |
| parakeet | 0.20 | 0.38 | 0.47 | 18% | 18% | 13% | 25% | – | – |
| parakeet/coreml | 0.21 | 0.38 | 0.47 | 16% | 21% | 15% | 46% | – | – |
| qwen3 | 0.16 | 0.29 | 0.39 | 1% | 15% | 15% | 25% | 82% | 73% |
| qwen3/cc | 0.17 | 0.29 | 0.42 | 0% | 77% | 68% | 71% | 81% | 100% |
| nemotron | 0.29 | 0.44 | 0.53 | 24% | 6% | 6% | 25% | 88% | 78% |
| nemotron/cc | 0.33 | 0.46 | 0.56 | 28% | 9% | 8% | 21% | 93% | 94% |
| qwen3/hybrid | 0.15 | 0.27 | 0.38 | 1% | 15% | 13% | 25% | 86% | 81% |

## Per language (label lang): mean CER vs turbo / machine-cue hit on machine calls

| engine | en (n=211) | fr (n=65) | de (n=41) | da (n=7) | es (n=12) | is (n=6) | nl (n=10) | it (n=4) | sv (n=4) | ru (n=1) | pt (n=1) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| turbo | 0.15 / 77% | 0.11 / 63% | 0.09 / 78% | 0.31 / 43% | 0.13 / 100% | 0.36 / 33% | 0.03 / 100% | 0.00 / 100% | 0.23 / 75% | 1.00 / 0% | 0.00 / 100% |
| parakeet | 0.39 / 63% | 0.28 / 65% | 0.40 / 59% | 0.45 / 29% | 0.36 / 73% | 0.67 / 33% | 0.24 / 80% | 1.00 / 0% | 0.31 / 50% | 1.00 / 0% | 0.90 / 100% |
| parakeet/coreml | 0.40 / 64% | 0.27 / 67% | 0.38 / 63% | 0.53 / 29% | 0.32 / 82% | 0.63 / 33% | 0.21 / 80% | 0.51 / 50% | 0.57 / 25% | 1.00 / 0% | 0.50 / 100% |
| qwen3 | 0.29 / 77% | 0.25 / 58% | 0.22 / 76% | 0.49 / 14% | 0.34 / 82% | 0.68 / 67% | 0.20 / 80% | 0.21 / 100% | 0.38 / 50% | 1.00 / 0% | 0.80 / 100% |
| qwen3/cc | 0.28 / 73% | 0.29 / 55% | 0.26 / 66% | 0.52 / 14% | 0.35 / 82% | 0.67 / 67% | 0.10 / 80% | 0.21 / 100% | 0.38 / 50% | 1.00 / 0% | 0.80 / 100% |
| nemotron | 0.41 / 57% | 0.50 / 48% | 0.28 / 66% | 0.76 / 14% | 0.37 / 82% | 0.88 / 0% | 0.53 / 60% | 0.27 / 75% | 0.73 / 0% | 1.00 / 0% | 0.00 / 100% |
| nemotron/cc | 0.43 / 58% | 0.54 / 45% | 0.33 / 66% | 0.79 / 14% | 0.37 / 82% | 0.88 / 0% | 0.57 / 50% | 0.23 / 75% | 0.73 / 0% | 1.00 / 0% | 0.00 / 100% |
| qwen3/hybrid | 0.27 / 77% | 0.23 / 58% | 0.22 / 76% | 0.47 / 14% | 0.34 / 82% | 0.67 / 67% | 0.20 / 80% | 0.21 / 100% | 0.38 / 50% | 1.00 / 0% | 0.80 / 100% |

## When is the cue available? (seconds from clip start, clips whose final text has a cue)

| engine | n | p50 | p95 |
|---|---|---|---|
| turbo | 285 | 3.01 | 4.91 |
| parakeet | 241 | 2.01 | 3.85 |
| parakeet/coreml | 259 | 1.95 | 3.91 |
| qwen3 | 270 | 1.96 | 3.82 |
| qwen3/cc | 263 | 1.87 | 3.80 |
| nemotron | 201 | 1.47 | 3.07 |
| nemotron/cc | 195 | 1.47 | 3.07 |
| qwen3/hybrid | 277 | 1.92 | 3.82 |

Nemotron streaming: per-160ms-chunk compute p50 0 ms / p95 26 ms; finalize after utterance end p50 25 ms / p95 39 ms; delay setting 320 ms
