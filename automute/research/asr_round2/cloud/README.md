# Cloud streaming scripts (prepared, NOT run)

No call audio has been sent anywhere. Every script exits with a dry-run summary unless `--send` is passed, and `--send` should only be used after the user has approved sending real call audio to that vendor.

```bash
python3 -m venv .venv-cloud && .venv-cloud/bin/pip install -r cloud/requirements.txt
python3 stream_prep.py /path/to/wins         # writes clip windows + wins.jsonl (same windows as the local bench)
DEEPGRAM_API_KEY=... .venv-cloud/bin/python cloud/deepgram.py /path/to/wins --limit 5 --send   # smoke test
DEEPGRAM_API_KEY=... .venv-cloud/bin/python cloud/deepgram.py /path/to/wins --send --par 4    # full: 523 clips, ~21.5 min of audio
../asr_bench/.venv/bin/python score_stream.py   # cloud_<vendor> rows appear next to the local engines
```

Event times are wall-clock arrival from the utterance start, network included (EU endpoints where offered). Untested against the live APIs (no keys): expect small protocol fixes on the first `--limit 5` run.
