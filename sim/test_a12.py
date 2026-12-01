# -*- coding: utf-8 -*-
"""A.12 스테이션 타임라인 예제 검증 (부록 A.12, S0 값).
기대: A 완료 12.7 s, B 완료 27.9 s. 도킹 완료 시각(3.0/5.0/12.4)을 예제값으로 주입.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine import Sim

cfg = {'base': os.path.join(os.path.dirname(__file__), '..', 'out'), 'seed': 1, 'verbose': False,
       'skip_arrivals': True, 'stations': {'P02': 'S'}, 'chargers': ['C01'], 'n_robots': 3, 'wip': 6,
       'labor_day': 2, 'labor_night': 0, 'vision': 1.0,
       'grasp': {'BOX': 1.5, 'POUCH': 2.1}, 'p': {'BOX': 0.99, 'POUCH': 0.99},
       'rolls': False, 'pads': False, 'jam_map': {}, 'ts_max': None}
sim = Sim(cfg)
sim.orders = {
    'A': {'ts': 0, 'day': 'd', 'wave': 'W1', 'dl': 1e9, 'bag': 'S', 'pre_exc': False,
          'lines': [('1', 'SKU-A', 1, 'BOX')], 'items_left': 1, 'inserted': 0, 'exc': False,
          'st': None, 'fin': False, 'done': False, 'done_t': None},
    'B': {'ts': 0, 'day': 'd', 'wave': 'W1', 'dl': 1e9, 'bag': 'S', 'pre_exc': False,
          'lines': [('1', 'SKU-B', 1, 'BOX'), ('2', 'SKU-P', 1, 'POUCH')], 'items_left': 2, 'inserted': 0,
          'exc': False, 'st': None, 'fin': False, 'done': False, 'done_t': None},
}
sim.bins_by_sku = {'SKU-A': [['B1', 'A01-L001-01', 1.2, 6.0, 0.35, 10]],
                   'SKU-B': [['B2', 'A01-L002-01', 1.2, 6.7, 0.35, 10]],
                   'SKU-P': [['B3', 'A01-L003-01', 1.2, 7.4, 0.35, 10]]}
sim.bin_pos = {'B1': (1.2, 6.0, 0.35), 'B2': (1.2, 6.7, 0.35), 'B3': (1.2, 7.4, 0.35)}
sim.lines_nobin = set()

class FakeRng:
    def __init__(self, vals): self.v = list(vals)
    def random(self): return self.v.pop(0)
# 드로우 순서: A 성공, B1 성공, B2 1차 실패(0.99), 2차 성공
sim.rng = FakeRng([0.01, 0.01, 0.99, 0.01])

s = sim.st['P02']
sim.insert_order(0.0, s, 'A')
sim.insert_order(0.0, s, 'B')
tasks = s['tasks']

def plant(t, port, k, task, bin_id):
    task['state'] = 'docking'; task['robot'] = k; task['bin'] = bin_id; task['t_assign'] = 0.0
    s['ports'][port] = {'task': task, 'robot': k}
    sim.R[k]['task'] = task

plant(0.0, 0, 1, tasks[0], 'B1')   # A  (포트1, 도킹완료 3.0)
plant(0.0, 1, 2, tasks[1], 'B2')   # B1 (포트2, 도킹완료 5.0)
sim.push(3.0, 'DOCK', 'P02', 0, 1)
sim.push(5.0, 'DOCK', 'P02', 1, 2)
# B2는 A 언도킹(9.4 포트 해제) 이후 도킹 → DOCK 이벤트 시점에 동적으로 plant
orig_dock = sim.on_dock_done
def dock_patch(t, slot, port, k):
    if k == 3:
        plant(t, port, 3, tasks[2], 'B3')
    orig_dock(t, slot, port, k)
sim.on_dock_done = dock_patch
sim.push(12.4, 'DOCK', 'P02', 0, 3)   # B2 도킹완료 12.4 (예제: 9.4 도킹 개시)
sim.on_assign = lambda t: None        # 수동 주입 테스트 → 자연 배정 비활성

kpi = sim.run()
res = {oid: (None if o['done_t'] is None else round(o['done_t'], 3)) for oid, o in sim.orders.items()}
print('A done:', res['A'], '(expect 12.7)')
print('B done:', res['B'], '(expect 27.9)')
ok = res['A'] == 12.7 and res['B'] == 27.9
print('A.12 TEST', 'PASS' if ok else 'FAIL')
sys.exit(0 if ok else 1)
