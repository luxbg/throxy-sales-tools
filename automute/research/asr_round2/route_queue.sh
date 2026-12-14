# after the streaming queue + kyutai: routing prep and the two extra forced runs (GPU, so not concurrent with timing runs)
until grep -q "KYUTAI DONE" kyutai_run.log 2>/dev/null; do sleep 30; done
P=../asr_bench/.venv/bin/python
$P route_prep.py
$P bench.py q06 --ids route_alt_ids.txt --lang route_alt.json --tag q06_alt
$P bench.py canary --ids route_alt_ids.txt --lang route_alt.json --tag canary_alt
echo ROUTE DONE
