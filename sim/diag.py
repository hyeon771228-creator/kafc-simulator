# -*- coding: utf-8 -*-
import os, sys, json
from collections import Counter
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine import Sim, scenario_cfg

cfg = scenario_cfg('S0', ts_max=86400.0)
cfg['seg_path'] = 'out/diag_segments.bin'
cfg['verbose'] = False
sim = Sim(cfg)
kpi = sim.run()
print('events:', sim.seq, 'results:', len(sim.results))
print('pool:', {b: len(q) for b, q in sim.pool.items()})
print('labor_q:', len(sim.labor_q), 'labor_active:', len(sim.labor_active))
rc = Counter(r['state'] for r in sim.R.values())
print('robots:', dict(rc))
tstate = Counter(); wip_sum = 0
for slot, s in sim.st.items():
    st_states = Counter(t['state'] for t in s['tasks'])
    tstate.update(st_states)
    wip_sum += s['wip']
    if st_states.get('wait', 0) or st_states.get('go_bin', 0) or st_states.get('go_st', 0) or s['wip']:
        print(f"{slot}: wip={s['wip']} tasks={len(s['tasks'])} {dict(st_states)} waitq={len(s['waitq'])} "
              f"ports={[p is not None for p in s['ports']]} docked={len(s['docked'])} "
              f"arm_busy={s['arm_busy_until']:.1f} bag_open={s['bag_open_at']:.1f} stopped={s['bagger_stopped']} aptr={s['aptr']} ptr={s['ptr']}")
print('task states total:', dict(tstate))
# 대기 로봇 상세
for slot, s in sim.st.items():
    for at, k in s['waitq'][:3]:
        tk = sim.R[k]['task']
        print(f"  waitq {slot} R{k:03d} task {tk['oid']}/{tk['ln']} state={tk['state']}")
# go_bin/go_st 로봇의 task 상태 분포
rb = [r for r in sim.R.values() if r['state'] == 'work' and r['task']]
print('busy robots with task:', len(rb), Counter(t['state'] for t in (r['task'] for r in rb)))
# 트레일: 처음 200개 미완 주문의 상태
undone = [oid for oid, o in sim.orders.items() if o['bag'] and not o['done']][:5]
for oid in undone:
    o = sim.orders[oid]
    print('undone', oid, 'st=', o['st'], 'items_left=', o['items_left'], 'fin=', o['fin'],
          'exc=', o['exc'], 'inserted=', o['inserted'])
