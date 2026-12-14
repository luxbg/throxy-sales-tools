#!/bin/sh
# Build (if needed) and run the native bridge; flags pass through: native/run.sh --rule-only
# No auto-restart: rebuild by running it again. Needs: brew install libsoxr (and media-control for media pause).
cd "$(dirname "$0")" && swift build -c release && exec .build/release/automute-bridge --home "$(cd .. && pwd)" "$@"
