#!/bin/sh
# Helper page + transcriber. Run from Terminal (it has the mic and system-audio permissions). Headphones on. Ctrl-C stops both.
# Does not touch the dialer's automute bridge or the dashboard.
cd "$(dirname "$0")" || exit 1
automute="$(cd ../automute-26 && pwd)"
node server.js & server=$!
trap 'kill $server 2>/dev/null' EXIT
sleep 1
kill -0 $server 2>/dev/null || exit 1
open http://127.0.0.1:8150
"$automute/native/.build/release/automute-bridge" --home "$automute" --coach-port 8150 coach-live || { echo "TRANSCRIBER FAILED (reason above). Page stays up. Ctrl-C stops."; wait $server; }
