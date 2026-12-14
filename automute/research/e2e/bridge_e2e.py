"""STALE: imports fast.Text, removed with the Qwen3 path (2026-11-28); kept for the record.
live.py's fast path, but call recordings go to e2e/rec/ (not live_calls/) and media pause is off. For ext_test.py."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import live
from fast import Fast, Text
live.CALLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rec")
live.serve(Fast(Text(), send=None, pause=lambda: print("pause_media (stubbed)", flush=True), save=live.save))
