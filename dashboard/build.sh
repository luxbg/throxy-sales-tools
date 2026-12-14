#!/bin/sh
# Copies only the public files into dist/ (Cloudflare build command, output dir: dist)
set -e
cd "$(dirname "$0")"
rm -rf dist && mkdir dist
cp index.html pauses.js pron.js pronlib.js audio.js dist/
cp -R clients audio dist/
