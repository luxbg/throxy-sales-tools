## Routing table (tuned per half; held-out half uses the other half's table)

| routed language | en | de | fr | nl | es | pt | it | da | sv | other |
|---|---|---|---|---|---|---|---|---|---|---|
| table used on half 0 | q06r (85) | q06r (27) | parakeet (30) | parakeet (12) | q06r (7) | q06r (0) | q06r (2) | q06r (2) | q06r (5) | q06r (0) |
| table used on half 1 | q06 (93) | q06r (24) | parakeet (42) | q06r (9) | canary (5) | q06r (1) | q06r (1) | canary (8) | q06r (1) | q06r (1) |
| noise-aware table used on half 0 | q06r (85) | q06r (27) | parakeet (30) | parakeet (12) | q06r (7) | q06r (0) | q06r (2) | q06r (2) | q06r (5) | q06r (0) |
| noise-aware table used on half 1 | q06r (93) | q06r (24) | q06r (42) | q06r (9) | q06r (5) | q06r (1) | q06r (1) | q06r (8) | q06r (1) | q06r (1) |
| **tuned on all (for deployment)** | **q06r** (178) | **q06r** (51) | **parakeet** (72) | **parakeet** (21) | **canary** (12) | **q06r** (1) | **q06r** (3) | **canary** (10) | **canary** (6) | **q06r** (1) |

(n) = speech clips routed to that language in the tuning half. 'other' = no, pl, cs, ar, fi, unknown.

## Per routed language, each model forced to the routed language (all clips, in-sample)

| model | en | de | fr | nl | es | pt | it | da | sv |
|---|---|---|---|---|---|---|---|---|---|
| q06r (clip cue / CER) | 69% / 0.27 | 71% / 0.13 | 51% / 0.28 | 67% / 0.29 | 83% / 0.19 | 100% / 0.82 | 100% / 0.08 | 10% / 0.41 | 50% / 0.30 |
| q06 (clip cue / CER) | 69% / 0.28 | 63% / 0.14 | 51% / 0.28 | 67% / 0.32 | 83% / 0.19 | 100% / 0.82 | 100% / 0.08 | 10% / 0.41 | 33% / 0.30 |
| canary (clip cue / CER) | 66% / 0.28 | 51% / 0.16 | 53% / 0.16 | 71% / 0.43 | 83% / 0.16 | 100% / 0.73 | 100% / 0.02 | 10% / 0.33 | 50% / 0.30 |
| parakeet (clip cue / CER) | 58% / 0.28 | 65% / 0.21 | 57% / 0.28 | 71% / 0.35 | 75% / 0.10 | 100% / 0.36 | 67% / 0.33 | 10% / 0.55 | 33% / 0.52 |

## End-to-end (mis-routes included; every routed number is held-out)

| pipeline | machine cue | human cue | false machine on human | false human on machine | noise text | CER | ms p50 per check | ms mean | CER en | CER de | CER fr | CER nl | CER es | CER pt | CER it | CER da | CER sv |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Qwen3-0.6B rhyb (single model, baseline) | **72%** | **75%** | 0% | 4% | 17% | 0.26 | 122 | 129 | 0.30 | 0.17 | 0.19 | 0.30 | 0.22 | 0.82 | 0.08 | 0.41 | 0.30 |
| Canary + Whisper-base router (single model) | **67%** | **79%** | 0% | 4% | 59% | 0.25 | 78 | 78 | 0.34 | 0.16 | 0.20 | 0.12 | 0.09 | 0.73 | 0.02 | 0.33 | 0.30 |
| Parakeet v3 CoreML (single model, no LID) | **65%** | **82%** | 0% | 7% | 26% | 0.30 | 39 | 39 | 0.32 | 0.31 | 0.19 | 0.33 | 0.12 | 0.36 | 0.33 | 0.55 | 0.52 |
| Routed (held-out) | **73%** | **75%** | 0% | 4% | 41% | 0.28 | 106 | 110 | 0.32 | 0.20 | 0.19 | 0.43 | 0.21 | 0.82 | 0.08 | 0.33 | 0.30 |
| Routed + top-2 when p < 0.8 (held-out) | **74%** | **82%** | 0% | 5% | 42% | 0.26 | 106 | 139 | 0.29 | 0.20 | 0.19 | 0.33 | 0.15 | 0.82 | 0.08 | 0.33 | 0.30 |
| Routed, noise-aware table (held-out) | **72%** | **75%** | 0% | 4% | 18% | 0.27 | 123 | 127 | 0.29 | 0.20 | 0.18 | 0.43 | 0.22 | 0.82 | 0.08 | 0.41 | 0.30 |
| Routed, noise-aware + top-2 (held-out) | **73%** | **79%** | 0% | 5% | 20% | 0.25 | 144 | 168 | 0.28 | 0.20 | 0.18 | 0.33 | 0.16 | 0.82 | 0.08 | 0.41 | 0.30 |

274 machine calls, 28 human calls (small: one human call = 3.6 points). Router accuracy on labelled speech: see REPORT (85% at p >= 0.8). Unsure clips (top p < 0.8): 251. Latency = 10 ms LID + each model's 1-3 s p50 (lat/*.json); baseline row uses its measured per-clip ms.
