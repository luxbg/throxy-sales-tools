#!/bin/sh
# Bridge with auto-restart: any edit to a top-level .py restarts it (extension fails safe to unmuted during the ~10 s reload).
# A call already connected when the bridge comes back is unmuted and never judged. Flags pass through: ./run.sh --rule-only
cd "$(dirname "$0")" && exec watchfiles --non-recursive --filter python --sigint-timeout 10 "python3 live.py $*" .
