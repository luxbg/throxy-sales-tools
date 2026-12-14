#!/bin/zsh
# Starts screen recording, call+mic audio recording and the analyzer in the background.
cd "$(dirname "$0")"
nohup ffmpeg -hide_banner -loglevel error -f avfoundation -capture_cursor 1 -framerate 2 -i "3:none" -r 2 -vf "scale=1280:-2" -c:v libx264 -preset veryfast -crf 32 -g 10 -f segment -segment_time 300 -segment_format mpegts -strftime 1 "clips/%Y%m%d-%H%M%S.ts" > rec.log 2>&1 &
echo $! > rec.pid
nohup ./audiorec audio > audiorec.log 2>&1 &
echo $! > audiorec.pid
nohup python3 -u analyze.py > analyze.log 2>&1 &
echo $! > analyze.pid
echo "recording started $(date +%T)"
