#!/bin/bash
cd /home/user/workspace/kafc
mkdir -p out/base_snapshot sim/alts
cp out/sim_orders.csv out/sim_lines.csv out/line_nobin.json out/poc_estimate.json out/base_snapshot/
python3 sim/engine.py --scenario S0 --out out/run_S0 > out/run_S0.log 2>&1
echo "STEP S0 done $(date +%H:%M:%S)" >> out/progress.log
python3 sim/engine.py --scenario G35 --out out/run_G35 > out/run_G35.log 2>&1
echo "STEP G35 done $(date +%H:%M:%S)" >> out/progress.log
cp out/sim_orders.csv out/g35_sim_orders.csv
cp out/sim_lines.csv out/g35_sim_lines.csv
cp out/line_nobin.json out/g35_line_nobin.json
cp out/base_snapshot/sim_orders.csv out/base_snapshot/sim_lines.csv out/base_snapshot/line_nobin.json out/
cat > sim/alts/ALT1.json <<'EOF'
{"base": "/home/user/workspace/kafc/out/base_snapshot", "dock_relaxed": true, "wip": 8}
EOF
cat > sim/alts/ALT2.json <<'EOF'
{"base": "/home/user/workspace/kafc/out/base_snapshot", "dock_relaxed": true, "wip": 8, "n_robots": 200, "chargers": ["C01","C02","C03","C04","C05","C06","C09","C11","C13","C14","C17","C19","C20","C22","C24","C27","C28","C30"]}
EOF
cat > sim/alts/ALT3.json <<'EOF'
{"base": "/home/user/workspace/kafc/out/base_snapshot", "dock_relaxed": true, "wip": 8, "stations": {"P01":"S","P02":"S","P04":"M","P06":"S","P08":"L","P10":"S","P12":"M","P14":"S","P16":"L","P18":"S","P19":"M","P20":"M"}, "chargers": ["C01","C02","C03","C04","C06","C09","C11","C13","C14","C17","C19","C20","C22","C24","C27","C28","C30"]}
EOF
cat > sim/alts/ALT4.json <<'EOF'
{"base": "/home/user/workspace/kafc/out/base_snapshot", "dock_relaxed": true, "wip": 8, "splicer": true, "gripper": true}
EOF
for a in ALT1 ALT2 ALT3 ALT4; do
  python3 sim/engine.py --scenario S2 --extra sim/alts/$a.json --out out/run_$a > out/run_$a.log 2>&1
  echo "STEP $a done $(date +%H:%M:%S)" >> out/progress.log
done
echo ALL_RUNS_DONE >> out/progress.log
echo ALL_RUNS_DONE
