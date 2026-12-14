#!/bin/zsh
# Stops recording; the analyzer is stopped too (unanalyzed last clips can be finished later).
cd "$(dirname "$0")"
kill $(cat rec.pid audiorec.pid analyze.pid) 2>/dev/null
echo "stopped $(date +%T)"
