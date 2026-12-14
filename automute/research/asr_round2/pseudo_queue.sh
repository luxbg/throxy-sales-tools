# pseudo-streaming with a 1.0 s minimum buffer (0.25 s buffers hallucinate 'Yeah.' -> false human cues); speech + unpadded noise
# memory guard (peer request 2026-11-28: machine was swapping): skip a job unless >= 40% free and swap < 6.5 GB
ok() { f=$(memory_pressure | awk '/free percentage/{print $5+0}'); s=$(sysctl -n vm.swapusage | awk '{print $6+0}'); [ "$f" -ge 40 ] && [ "${s%.*}" -lt 6500 ] || { echo "SKIPPED (memory: free ${f}%, swap ${s}M): $1"; return 1; }; }
P=../asr_bench/.venv/bin/python
ok "stream.py" && $P stream.py pq06 --min 1.0 --kind speech --tag pseudo_q06_rhyb_250_min1
ok "stream.py" && $P stream.py pq06 --min 1.0 --kind noise --tag pseudo_q06_rhyb_250_min1__noise
ok "stream.py" && $P stream.py pcanary --min 1.0 --kind speech --tag pseudo_canary_router_250_min1
ok "stream.py" && $P stream.py pcanary --min 1.0 --kind noise --tag pseudo_canary_router_250_min1__noise
# voxtral retry dropped: 4B model, machine ran out of memory (peer request)
echo PSEUDO DONE
