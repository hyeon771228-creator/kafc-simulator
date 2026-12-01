# -*- coding: utf-8 -*-
"""K-AFC 1호 이산사건 시뮬레이션 엔진 — 부록 A 표준 규칙 (R1~R11).

검증: check_travel_time 40/40, check_bag_fit 32/32, A.12 스테이션 타임라인 예제.
"""
import csv, json, math, heapq, struct, random, os, sys, time
from collections import deque, defaultdict
import numpy as np

# ---- 표준 파라미터 (기준정보 06_운영파라미터) ----
V_F, A_F, V_L, A_L = 4.0, 2.0, 2.0, 1.0
T_TURN, T_MOUNT = 1.5, 1.0
T_EXTRACT = T_PUTAWAY = 3.5
T_DOCK, T_UNDOCK = 3.0, 2.0
BATT_FULL, CHARGE_RATIO, BATT_TH = 3600.0, 12.0, 600.0
T_SCAN, T_RETURN, T_TRANSFER, T_INSERT = 0.5, 1.0, 1.4, 0.8
MAX_ATT, T_CYCLE, PAD_LIFE = 3, 4.5, 30000
T_ROLL, T_PAD, T_MANUAL = 360.0, 300.0, 180.0
T_JAM = {'AUTO': 40.0, 'TECH': 240.0}
T_ARMF = {'AUTO': 90.0, 'TECH': 720.0}
T_ROBF = {'AUTO': 120.0, 'TECH': 900.0}
VISION_VENDOR, P_VENDOR = 1.0, 0.99
GRASP_VENDOR = {'BOX': 1.5, 'BOTTLE': 1.8, 'TUBE': 1.7, 'POUCH': 2.1, 'SOFT_PB': 2.0, 'BLISTER': 2.3, 'IRREG': 2.4}

# ---- R3 이동시간 ----
def leg(d, v, a):
    if d <= 1e-12: return 0.0
    if d < v * v / a: return 2.0 * math.sqrt(d / a)
    return d / v + v / a

def loc_xyz(loc):
    a, fc, lv = loc.split('-')
    return 1.2 + (int(a[1:]) - 1) * 2.4, 6.0 + (int(fc[1:]) - 1) * 0.7, 0.35 + (int(lv) - 1) * 0.5

def move_time(x1, y1, z1, x2, y2, z2):
    if y1 > 1e-9 and y2 > 1e-9 and abs(x1 - x2) < 1e-9:
        segs = [abs(y1 - y2)]
    else:
        segs = [y1, abs(x1 - x2), y2]
    t, n = 0.0, 0
    for s in segs:
        if s > 1e-9: t += leg(s, V_F, A_F); n += 1
    if n > 1: t += T_TURN * (n - 1)
    if y1 > 1e-9: t += leg(z1, V_L, A_L) + T_MOUNT
    if y2 > 1e-9: t += leg(z2, V_L, A_L) + T_MOUNT
    return t

def _legv(d):
    d = np.maximum(d, 0.0)
    return np.where(d < 8.0, 2.0 * np.sqrt(d / 2.0), d / 4.0 + 2.0) * (d > 1e-12)

def travel_vec(px, py, pz, tx, ty, tz, dst_rack):
    rack_src = py > 1e-9
    same = rack_src & dst_rack & (np.abs(px - tx) < 1e-9)
    dx = np.abs(px - tx)
    nseg = (py > 1e-9).astype(np.int32) + (dx > 1e-9).astype(np.int32) + (np.int32(1) if ty > 1e-9 else 0)
    floor = np.where(same, _legv(np.abs(py - ty)),
                     _legv(py) + _legv(dx) + _legv(ty) + np.maximum(nseg - 1, 0) * T_TURN)
    lift = np.where(rack_src, _legv(pz) + T_MOUNT, 0.0)
    if dst_rack: lift = lift + (_legv(tz) + T_MOUNT)
    return floor + lift

B0_STATIONS = {'P02': 'S', 'P04': 'M', 'P06': 'S', 'P08': 'L', 'P10': 'S',
               'P12': 'M', 'P14': 'S', 'P16': 'L', 'P18': 'S', 'P20': 'M'}
B0_CHARGERS = ['C01', 'C03', 'C04', 'C06', 'C09', 'C11', 'C13', 'C14',
               'C17', 'C19', 'C20', 'C22', 'C24', 'C27', 'C28', 'C30']
ROLL_CAP = {'S': 2500, 'M': 1800, 'L': 1200}


class Sim:
    def __init__(self, cfg):
        self.cfg = cfg
        self.rng = random.Random(cfg.get('seed', 20261109))
        self.verbose = cfg.get('verbose', True)
        base = cfg.get('base', os.path.join(os.path.dirname(__file__), '..', 'out'))
        # ---- 주문 ----
        self.orders = {}
        ts_max = cfg.get('ts_max', None)
        for r in csv.DictReader(open(f'{base}/sim_orders.csv', encoding='utf-8')):
            if ts_max is not None and float(r['ts_sec']) >= ts_max: continue
            self.orders[r['order_id']] = {
                'ts': float(r['ts_sec']), 'day': r['day'], 'wave': r['wave'], 'dl': float(r['deadline_sec']),
                'bag': r['bag'] or None, 'pre_exc': r['pre_exc'] == '1',
                'lines': [], 'items_left': 0, 'inserted': 0, 'exc': r['pre_exc'] == '1',
                'st': None, 'fin': False, 'done': False, 'done_t': None,
            }
        nobin = set(tuple(x.split('|')) for x in json.load(open(f'{base}/line_nobin.json'))['line_nobin'])
        self.lines_nobin = nobin
        for r in csv.DictReader(open(f'{base}/sim_lines.csv', encoding='utf-8')):
            o = self.orders.get(r['order_id'])
            if o is None or o['bag'] is None: continue
            o['lines'].append((r['line_no'], r['sku_id'], int(r['qty']), r['packaging_type']))
        for oid, o in self.orders.items():
            if o['bag'] is None: continue
            serv = [l for l in o['lines'] if (oid, l[0]) not in nobin]
            o['items_left'] = len(serv)
            if len(serv) < len(o['lines']): o['exc'] = True
        # ---- 빈 ----
        self.bins_by_sku = defaultdict(list)
        self.bin_lock = {}
        dfile = cfg.get('data_dir', os.path.join(os.path.dirname(__file__), '..', 'data'))
        for r in csv.DictReader(open(f'{dfile}/bins_inventory.csv', encoding='utf-8')):
            q = int(r['qty_on_hand'])
            if q <= 0: continue
            x, y, z = loc_xyz(r['location_id'])
            self.bins_by_sku[r['sku_id']].append([r['bin_id'], r['location_id'], x, y, z, q])
        for v in self.bins_by_sku.values(): v.sort(key=lambda b: b[0])
        self.bin_pos = {}
        for v in self.bins_by_sku.values():
            for b in v: self.bin_pos[b[0]] = (b[2], b[3], b[4])
        # ---- 스테이션 ----
        self.st_cfg = cfg['stations']
        self.slots = sorted(self.st_cfg, key=lambda s: int(s[1:]))
        self.st = {}
        jams = cfg.get('jam_map', {})
        for slot in self.slots:
            n = int(slot[1:])
            self.st[slot] = {
                'slot': slot, 'x': 1.2 + (n - 1) * 2.4, 'bag': self.st_cfg[slot],
                'wip': 0, 'ports': [None, None], 'waitq': [], 'docked': [],
                'tasks': [], 'ptr': 0, 'aptr': 0,
                'arm_busy_until': -1.0, 'arm_state': 'idle', 'arm_stop_until': -1.0, 'arm_inflight': False,
                'arm_fault_q': deque(), 'pad_cnt': 0, 'pad_stopped': False,
                'bag_open_at': 0.0, 'bag_seq': 0, 'cycle_oid': None,
                'roll_rem': ROLL_CAP[self.st_cfg[slot]] * cfg.get('roll_cap_scale', 1.0) if cfg.get('rolls') else None,
                'bagger_stopped': False, 'roll_busy': False,
                'jam_list': jams.get(slot, []), 'jam_idx': 0,
                'n_dock': 0, 'n_cycle': 0, 'n_jam': 0, 'n_roll': 0, 'n_pad': 0, 'n_afault': 0,
                'arm_log': [(0.0, 'idle')], 'wip_log': [(0.0, 0)],
            }
        # ---- 충전기 ----
        self.chg = {c: {'x': 0.8 + (int(c[1:]) - 1) * 1.6, 'y': 0.0, 'busy_until': -1.0,
                        'queue': deque(), 'busy_t': 0.0, 'n_chg': 0} for c in cfg['chargers']}
        self.chg_names = sorted(self.chg)
        # ---- 로봇 ----
        self.nR = cfg['n_robots']
        self.R = {}
        self.rx = np.zeros(self.nR); self.ry = np.zeros(self.nR); self.rz = np.zeros(self.nR)
        self.ridle = np.ones(self.nR, dtype=bool)
        for k in range(1, self.nR + 1):
            x = 1.2 + ((k - 1) % 20) * 2.4
            self.R[k] = {'x': x, 'y': 0.0, 'z': 0.0, 'state': 'idle', 'task': None,
                         'batt': BATT_FULL, 'pend_fault': [], 'chg_t0': None,
                         'log': [(0.0, 'idle')], 'n_task': 0}
            self.rx[k - 1] = x
        # ---- 고장 이벤트 (S2) ----
        self.ev_robot = [(t, rid, m) for (t, rid, m) in cfg.get('robot_faults', []) if rid <= self.nR]
        self.ev_arm = [(t, s, m) for (t, s, m) in cfg.get('arm_faults', []) if s in self.st]
        # ---- 노동 ----
        self.labor_day = cfg.get('labor_day', 2); self.labor_night = cfg.get('labor_night', 0)
        self.labor_q = []; self.labor_seq = 0
        self.labor_active = {}; self.labor_id = 0
        # ---- 실행 상태 ----
        self.hv = []; self.seq = 0
        self.pool = {'S': deque(), 'M': deque(), 'L': deque()}
        self.pull_seq = 0
        os.makedirs(os.path.dirname(cfg.get('seg_path', f'{base}/segments.bin')), exist_ok=True)
        self.seg_f = open(cfg.get('seg_path', f'{base}/segments.bin'), 'wb')
        self.seg_buf = bytearray()
        self.results = []
        self.hourly_items = defaultdict(int); self.hourly_done = defaultdict(int); self.hourly_arr = defaultdict(int)
        self.n_charge = 0; self.stat = defaultdict(int)
        self.sim_end = 0.0
        self.st_ev = []          # (t, slot, kind, detail) 스테이션 이벤트 로그
        self.cur_hour = -1
        self.hourly_state = {}

    def push(self, t, kind, *a):
        heapq.heappush(self.hv, (t, self.seq, kind, a)); self.seq += 1

    def seg(self, rid, t0, t1, code, x0, y0, z0, x1, y1, z1):
        self.seg_buf += struct.pack('<H8dB', rid, t0, t1, x0, y0, z0, x1, y1, z1, code)
        if len(self.seg_buf) > (1 << 22):
            self.seg_f.write(self.seg_buf); self.seg_buf = bytearray()

    def rlog(self, k, t, state):
        self.R[k]['log'].append((t, state))

    def alog(self, s, t, state):
        s['arm_log'].append((t, state))

    # ================= 실행 =================
    def run(self):
        elig = sorted(((o['ts'], oid) for oid, o in self.orders.items() if o['bag'] is not None))
        if not self.cfg.get('skip_arrivals'):
            for ts, oid in elig:
                self.push(ts, 'ARR', oid)
                self.hourly_arr[int(ts) // 3600] += 1
        for d in range(9):
            for h in (8, 20):
                t = d * 86400 + h * 3600
                self.push(t, 'SHIFT')
        for t, rid, m in self.ev_robot: self.push(t, 'RFAULT', rid, m)
        for t, s, m in self.ev_arm: self.push(t, 'AFAULT', s, m)
        self.push(0.0, 'PULLG')
        cap = self.cfg.get('event_cap', 60_000_000)
        t_day = -86400.0
        while self.hv:
            t, _, kind, a = heapq.heappop(self.hv)
            if self.seq > cap: print('EVENT CAP EXCEEDED', flush=True); break
            if self.verbose and t - t_day >= 86400:
                t_day = t if t > t_day else t_day + 86400
                print(f'  [sim] t={t/86400:.2f}일 events={self.seq} results={len(self.results)}', flush=True)
            self.sim_end = max(self.sim_end, t)
            h = int(t // 3600)
            if h != self.cur_hour:
                self.cur_hour = h
                self.hourly_state[h] = {
                    'pool': {b: len(q) for b, q in self.pool.items()},
                    'stations': {sl: {'waitq': len(s['waitq']), 'wip': s['wip'], 'docked': len(s['docked']), 'stopped': bool(s['bagger_stopped'] or s['pad_stopped'] or s['arm_stop_until'] > t)} for sl, s in self.st.items()},
                    'robots_idle': int(self.ridle.sum())}
            if   kind == 'ARR':    self.on_arrive(t, a[0])
            elif kind == 'PULLG':  self.pull_all(t)
            elif kind == 'PULL':   self.pull_station(t, self.st[a[0]])
            elif kind == 'ASSIGN': self.on_assign(t)
            elif kind == 'TOBIN':  self.on_tobin(t, a[0])
            elif kind == 'TOST':   self.on_tost(t, a[0])
            elif kind == 'DOCK':   self.on_dock_done(t, a[0], a[1], a[2])
            elif kind == 'UNDOCK': self.on_undock(t, a[0], a[1], a[2])
            elif kind == 'PORTFREE': self.on_portfree(t, a[0], a[1], a[2], a[3])
            elif kind == 'TOHOME': self.on_tohome(t, a[0])
            elif kind == 'PUTAWAY':self.on_putaway(t, a[0])
            elif kind == 'TREND':  self.on_transfer_end(t, a[0], a[1])
            elif kind == 'F3END':  self.on_fail3_end(t, a[0], a[1])
            elif kind == 'INS':    self.on_insert_done(t, a[0], a[1])
            elif kind == 'CYCEND': self.on_cycle_end(t, a[0])
            elif kind == 'TOCHG':  self.on_tochg(t, a[0], a[1])
            elif kind == 'CHGEND': self.on_chg_done(t, a[0], a[1])
            elif kind == 'RFAULT': self.on_rfault(t, a[0], a[1])
            elif kind == 'AFAULT': self.on_afault(t, a[0], a[1])
            elif kind == 'RFEND':  self.on_rf_end(t, a[0])
            elif kind == 'AFEND':  self.on_af_end(t, a[0])
            elif kind == 'LDONE':  self.on_labor_done(t, a[0])
            elif kind == 'SHIFT':  self.labor_check(t)
        self.seg_f.write(self.seg_buf); self.seg_f.close()
        return self.report()

    # ================= 주문 도착/투입 (R1, R6) =================
    def on_arrive(self, t, oid):
        self.pool[self.orders[oid]['bag']].append((self.orders[oid]['ts'], oid))
        self.push(t, 'PULLG')

    def pull_all(self, t):
        for slot in self.slots: self.pull_station(t, self.st[slot])

    def pull_station(self, t, s):
        wip_max = self.cfg.get('wip', 6)
        while s['wip'] < wip_max:
            oid = self._pick_order(s)
            if oid is None: return
            self.insert_order(t, s, oid)

    def _pick_order(self, s):
        b = s['bag']
        if self.pool[b]:
            return self.pool[b].popleft()[1]
        smaller = ['M', 'S'] if b == 'L' else (['S'] if b == 'M' else [])
        best = None
        for sb in smaller:
            if self.pool[sb]:
                cand = self.pool[sb][0]
                if best is None or cand[0] < best[0]: best = cand
        if best is None: return None
        for sb in smaller:
            if self.pool[sb] and self.pool[sb][0] == best:
                return self.pool[sb].popleft()[1]
        return None

    def insert_order(self, t, s, oid):
        o = self.orders[oid]
        o['st'] = s['slot']
        if o['pre_exc'] or o['items_left'] == 0:
            # 빈 공급 불가(전 라인) 주문: 투입 즉시 예외 전환(스테이션 WIP 점유 없음)
            # 빈 공급 불가 주문: 투입 즉시 예외 전환(스테이션 WIP 점유 없음)
            o['fin'] = True
            self.labor_enq(t, 3, 'manual', oid)
            self.push(t, 'PULL', s['slot'])
            return
        s['wip'] += 1; s['wip_log'].append((t, s['wip']))
        for ln, sid, q, pk in o['lines']:
            if (oid, ln) in self.lines_nobin: continue
            task = {'oid': oid, 'ln': ln, 'sku': sid, 'qty': q, 'qty_left': q, 'pk': pk,
                    'st': s['slot'], 'state': 'wait', 'robot': None, 'bin': None,
                    'seq': self.pull_seq, 't_assign': None, 'scanned': False}
            self.pull_seq += 1
            s['tasks'].append(task)
        self.push(t, 'PULLG') if False else None
        self.push(t, 'ASSIGN')

    # ================= 배정 (R4) =================
    def on_assign(self, t):
        if not self.ridle.any(): return
        heads = []
        for slot in self.slots:
            s = self.st[slot]
            task = self._next_assignable(s)
            if task is not None: heads.append((task['seq'], slot, task))
        if not heads: return
        heads.sort(key=lambda x: x[0])
        blocked = set()
        for seq, slot, task in heads:
            if not self.ridle.any(): break
            if slot in blocked: continue
            s = self.st[slot]
            cands = self.bins_by_sku.get(task['sku'])
            if not cands: blocked.add(slot); continue
            sx = s['x']
            best = None; best_t = 1e18
            for b in cands:
                if b[0] in self.bin_lock: continue
                tt = move_time(b[2], b[3], b[4], sx, 0.0, 0.0)
                if tt < best_t - 1e-12: best_t, best = tt, b
            if best is None: blocked.add(slot); continue
            mask = self.ridle
            tt = travel_vec(self.rx[mask], self.ry[mask], self.rz[mask], best[2], best[3], best[4], True)
            sub = np.nonzero(mask)[0]
            j = int(sub[int(np.argmin(tt))]); k = j + 1
            r = self.R[k]
            r['state'] = 'work'; self.ridle[j] = False; self.rlog(k, t, 'work')
            r['task'] = task; task['state'] = 'go_bin'; task['robot'] = k; task['bin'] = best[0]; task['t_assign'] = t
            self.bin_lock[best[0]] = True
            tv = move_time(r['x'], r['y'], r['z'], best[2], best[3], best[4])
            self.seg(k, t, t + tv, 1, r['x'], r['y'], r['z'], best[2], best[3], best[4])
            r['x'], r['y'], r['z'] = best[2], best[3], best[4]
            self.rx[j], self.ry[j], self.rz[j] = best[2], best[3], best[4]
            self.push(t + tv, 'TOBIN', k)

    def _next_assignable(self, s):
        T = s['tasks']; i = s['aptr']
        while i < len(T) and T[i]['state'] != 'wait': i += 1
        s['aptr'] = i
        return T[i] if i < len(T) else None

    def _next_dockable(self, s):
        while s['ptr'] < len(s['tasks']) and s['tasks'][s['ptr']]['state'] in ('done', 'docked'):
            s['ptr'] += 1
        if s['ptr'] >= len(s['tasks']): return None
        t = s['tasks'][s['ptr']]
        return t if t['state'] in ('go_bin', 'go_st', 'wait') else None

    def on_tobin(self, t, k):
        r = self.R[k]; task = r['task']; s = self.st[task['st']]
        self.seg(k, t, t + T_EXTRACT, 1, r['x'], r['y'], r['z'], r['x'], r['y'], r['z'])
        tv = move_time(r['x'], r['y'], r['z'], s['x'], 0.0, 0.0)
        self.seg(k, t + T_EXTRACT, t + T_EXTRACT + tv, 1, r['x'], r['y'], r['z'], s['x'], 0.0, 0.0)
        r['x'], r['y'], r['z'] = s['x'], 0.0, 0.0
        j = k - 1; self.rx[j], self.ry[j], self.rz[j] = r['x'], r['y'], r['z']
        task['state'] = 'go_st'
        self.push(t + T_EXTRACT + tv, 'TOST', k)

    def on_tost(self, t, k):
        r = self.R[k]; task = r['task']; s = self.st[task['st']]
        s['waitq'].append((t, k))
        self.try_dock(t, s)

    def try_dock(self, t, s):
        if self.cfg.get('dock_relaxed'):
            # 정책 옵션: 작업 순서와 무관하게 도킹 대기 로봇을 선착순으로 도킹(도킹 순서 완화)
            cands = [(at, wk) for at, wk in s['waitq']
                     if self.R[wk]['task'] is not None and self.R[wk]['task']['state'] == 'go_st']
            if not cands: return
            _, k = min(cands); task = self.R[k]['task']
        else:
            nxt = self._next_dockable(s)
            if nxt is None or nxt['state'] != 'go_st': return
            k = nxt['robot']; task = nxt
            if not any(wk == k for _, wk in s['waitq']): return
        port = 0 if s['ports'][0] is None else 1
        if s['ports'][port] is not None: return
        s['waitq'] = [(at, wk) for at, wk in s['waitq'] if wk != k]
        task['state'] = 'docking'
        s['ports'][port] = {'task': task, 'robot': k}
        s['n_dock'] += 1
        self.st_ev.append((t, s['slot'], 'dock', k))
        self.push(t + T_DOCK, 'DOCK', s['slot'], port, k)

    def on_dock_done(self, t, slot, port, k):
        s = self.st[slot]
        ent = s['ports'][port]
        if ent is None: return
        ent['task']['state'] = 'docked'
        s['docked'].append((port, ent['task']))
        self.arm_step(t, s)
        self.try_dock(t, s)

    # ================= 로봇팔 (R7) =================
    def arm_step(self, t, s):
        if s['arm_inflight'] or t < s['arm_stop_until'] or t < s['arm_busy_until']: return
        # 손이 비는 시점: 고장·패드 정지 적용
        if s['arm_fault_q']:
            mode = s['arm_fault_q'].popleft()
            s['n_afault'] += 1
            s['arm_stop_until'] = t + T_ARMF[mode]
            self.alog(s, t, 'stop')
            self.st_ev.append((t, s['slot'], 'afault', mode))
            if mode == 'TECH': self.labor_enq(t, 1, 'arm_tech', s['slot'])
            else: self.push(t + T_ARMF['AUTO'], 'AFEND', s['slot'])
            return
        if self.cfg.get('pads') and not s['pad_stopped'] and s['pad_cnt'] >= PAD_LIFE:
            s['pad_stopped'] = True; s['n_pad'] += 1
            s['arm_stop_until'] = t + T_PAD
            self.alog(s, t, 'stop')
            self.st_ev.append((t, s['slot'], 'pad', None))
            self.labor_enq(t, 1, 'pad', s['slot'])
            return
        if not s['docked']:
            if s['arm_state'] != 'supply': self.alog(s, t, 'supply')
            return
        port, task = s['docked'][0]
        pk = task['pk']
        vis = self.cfg['vision']; grp = self.cfg['grasp'][pk]; p = self.cfg['p'][pk]
        if self.cfg.get('gripper') and pk in ('POUCH', 'SOFT_PB', 'BLISTER', 'IRREG'):
            p = 1.0 - (1.0 - p) * 0.5; grp += 0.3   # 그리퍼 업그레이드: 실패확률 50% 감소, 파지 +0.3 s
        t0 = t
        if not task['scanned']: t0 += T_SCAN; task['scanned'] = True
        fail = False
        for att in range(1, MAX_ATT + 1):
            s['pad_cnt'] += 1
            t0 += vis + grp
            if self.rng.random() < p: break
            if att < MAX_ATT: t0 += T_RETURN
            else: fail = True
        self.alog(s, t, 'work')
        s['arm_inflight'] = True
        if fail:
            s['arm_busy_until'] = t0
            self.push(t0, 'F3END', s['slot'], task)
        else:
            s['arm_busy_until'] = t0 + T_TRANSFER
            self.push(t0 + T_TRANSFER, 'TREND', s['slot'], task)

    def on_transfer_end(self, t, slot, task):
        s = self.st[slot]
        task['qty_left'] -= 1
        if task['qty_left'] <= 0:
            port = self._port_of(s, task)
            if port is not None:
                s['docked'] = [(p2, tk) for p2, tk in s['docked'] if tk is not task]
                self.st_ev.append((t, slot, 'undock', task['robot']))
                self.push(t, 'UNDOCK', slot, port, task['robot'])
        start = max(t, s['bag_open_at'])
        s['arm_busy_until'] = start + T_INSERT
        self.alog(s, t, 'bagwait' if start > t else 'work')
        self.push(start + T_INSERT, 'INS', slot, task)

    def on_fail3_end(self, t, slot, task):
        s = self.st[slot]; o = self.orders[task['oid']]
        s['arm_inflight'] = False
        o['exc'] = True
        task['qty_left'] -= 1
        if task['qty_left'] <= 0:
            port = self._port_of(s, task)
            if port is not None:
                s['docked'] = [(p2, tk) for p2, tk in s['docked'] if tk is not task]
                self.st_ev.append((t, slot, 'undock', task['robot']))
                self.push(t, 'UNDOCK', slot, port, task['robot'])
        self.alog(s, t, 'idle')
        if task['qty_left'] <= 0:
            o['items_left'] -= 1
            self.finalize_order(t, task['oid'])
        self.arm_step(t, s)

    def on_insert_done(self, t, slot, task):
        s = self.st[slot]; o = self.orders[task['oid']]
        s['arm_inflight'] = False
        o['inserted'] += 1
        self.hourly_items[int(t) // 3600] += 1
        if task['qty_left'] <= 0:   # 라인(작업)의 마지막 상품 → 작업 완료
            o['items_left'] -= 1
            self.finalize_order(t, task['oid'])
        self.arm_step(t, s)

    def _port_of(self, s, task):
        for i in (0, 1):
            if s['ports'][i] and s['ports'][i]['task'] is task: return i
        return None

    # ================= 주문 완결 / bag 사이클 (R8) =================
    def finalize_order(self, t, oid):
        o = self.orders[oid]
        if o['fin'] or o['items_left'] > 0: return
        o['fin'] = True
        s = self.st[o['st']]
        if o['inserted'] > 0:
            s['bag_seq'] += 1
            if s['roll_rem'] is not None: s['roll_rem'] -= 1
            s['cycle_oid'] = oid
            s['bag_open_at'] = t + T_CYCLE
            self.push(t + T_CYCLE, 'CYCEND', s['slot'])
        else:
            s['wip'] -= 1; s['wip_log'].append((t, s['wip']))
            self.labor_enq(t, 3, 'manual', oid)
            self.push(t, 'PULL', s['slot'])

    def on_cycle_end(self, t, slot):
        s = self.st[slot]
        s['n_cycle'] += 1
        oid = s['cycle_oid']; s['cycle_oid'] = None
        o = self.orders[oid]
        s['wip'] -= 1; s['wip_log'].append((t, s['wip']))
        s['bag_open_at'] = t
        # 잼 (S2)
        if s['jam_idx'] < len(s['jam_list']) and s['jam_list'][s['jam_idx']][0] == s['bag_seq']:
            _, mode = s['jam_list'][s['jam_idx']]; s['jam_idx'] += 1
            s['n_jam'] += 1
            self.st_ev.append((t, slot, 'jam', mode))
            if mode == 'AUTO':
                s['bag_open_at'] = t + T_JAM['AUTO']
            else:
                s['bagger_stopped'] = True
                self.labor_enq(t, 1, 'jam_tech', slot)
        # 롤 소진 (S2)
        if s['roll_rem'] is not None and s['roll_rem'] <= 0 and not s['bagger_stopped'] and not s['roll_busy']:
            s['n_roll'] += 1
            if self.cfg.get('splicer'):
                # 스플라이서: bagger 정지 없이 예비 롤로 이어 감기(인력 300 s)
                s['roll_busy'] = True
                self.labor_enq(t, 1, 'splice', slot)
            else:
                s['bagger_stopped'] = True
                self.st_ev.append((t, slot, 'roll_empty', None))
                self.labor_enq(t, 1, 'roll', slot)
        if o['exc']:
            self.labor_enq(t, 3, 'manual', oid)   # 예외 주문: 수작업 완결 시 완료
        else:
            o['done'] = True; o['done_t'] = t
            self.results.append((oid, t, o['dl'], o['wave'], o['day'], 0))
            self.hourly_done[int(t) // 3600] += 1
        self.push(t, 'PULL', slot)
        self.arm_step(t, s)

    # ================= 언도킹/귀환 (R4) =================
    def on_undock(self, t, slot, port, k):
        # 언도킹 2.0s 뒤에 포트 해제 (R6: 포트는 언도킹이 끝나야 빈다)
        task = self.st[slot]['ports'][port]['task'] if self.st[slot]['ports'][port] else None
        self.push(t + T_UNDOCK, 'PORTFREE', slot, port, k, task)

    def on_portfree(self, t, slot, port, k, task):
        s = self.st[slot]
        ent = s['ports'][port]
        if ent is not None and task is not None and ent['task'] is task:
            s['ports'][port] = None
        r = self.R[k]; tk = r['task']
        if tk is None: return
        bx, by, bz = self.bin_pos[tk['bin']]
        tv = move_time(s['x'], 0.0, 0.0, bx, by, bz)
        self.seg(k, t, t + tv, 1, s['x'], 0.0, 0.0, bx, by, bz)
        r['x'], r['y'], r['z'] = bx, by, bz
        j = k - 1; self.rx[j], self.ry[j], self.rz[j] = bx, by, bz
        self.push(t + tv, 'TOHOME', k)
        self.try_dock(t, s)

    def on_tohome(self, t, k):
        self.push(t + T_PUTAWAY, 'PUTAWAY', k)

    def on_putaway(self, t, k):
        r = self.R[k]; task = r['task']
        if task is None:
            print(f'[DBG] putaway with no task: R{k:03d} t={t:.1f} log={r["log"][-4:]}', flush=True)
            return
        task['state'] = 'done'
        self.bin_lock.pop(task['bin'], None)
        r['task'] = None
        self.push(t, 'PULL', task['st'])
        self.push(t, 'ASSIGN')
        if task['t_assign'] is not None:
            r['batt'] -= (t - task['t_assign'])
            r['n_task'] += 1
        if r['pend_fault']:
            self._robot_stop(t, k, r['pend_fault'].pop(0)); return
        if r['batt'] < BATT_TH:
            self.go_charge(t, k); return
        r['state'] = 'idle'; self.ridle[k - 1] = True; self.rlog(k, t, 'idle')

    # ================= 배터리/충전 (R5) =================
    def go_charge(self, t, k):
        r = self.R[k]
        best = None; best_key = None
        for c in self.chg_names:
            ch = self.chg[c]
            busy = ch['busy_until'] > t
            n_q = len(ch['queue']) + (1 if busy else 0)
            key = (n_q, move_time(r['x'], r['y'], r['z'], ch['x'], 0.0, 0.0), c)
            if best_key is None or key < best_key: best_key, best = key, c
        ch = self.chg[best]
        tv = move_time(r['x'], r['y'], r['z'], ch['x'], 0.0, 0.0)
        self.seg(k, t, t + tv, 1, r['x'], r['y'], r['z'], ch['x'], 0.0, 0.0)
        r['x'], r['y'], r['z'] = ch['x'], 0.0, 0.0
        j = k - 1; self.rx[j], self.ry[j], self.rz[j] = r['x'], r['y'], r['z']
        r['state'] = 'charge'; self.rlog(k, t, 'charge')
        r['chg_t0'] = t
        ch['queue'].append((t + tv, k))
        self.push(t + tv, 'TOCHG', k, best)

    def on_tochg(self, t, k, cname):
        ch = self.chg[cname]; r = self.R[k]
        r['batt'] = max(0.0, r['batt'] - (t - r['chg_t0']))
        ch['queue'] = deque((at, wk) for at, wk in ch['queue'] if wk != k)
        ch['queue'].append((t, k))
        self._charge_next(t, ch, cname)

    def _charge_next(self, t, ch, cname):
        if ch['busy_until'] > t: return
        arr = [(at, wk) for at, wk in ch['queue'] if at <= t]
        if not arr: return
        at, k = min(arr)
        ch['queue'] = deque((at2, wk) for at2, wk in ch['queue'] if wk != k)
        r = self.R[k]
        dur = (BATT_FULL - r['batt']) / CHARGE_RATIO
        ch['busy_until'] = t + dur; ch['busy_t'] += dur; ch['n_chg'] += 1
        self.n_charge += 1
        self.seg(k, t, t + dur, 2, r['x'], 0.0, 0.0, r['x'], 0.0, 0.0)
        self.push(t + dur, 'CHGEND', k, cname)

    def on_chg_done(self, t, k, cname):
        ch = self.chg[cname]; r = self.R[k]
        r['batt'] = BATT_FULL
        if r['pend_fault']:
            self._robot_stop(t, k, r['pend_fault'].pop(0))
        else:
            r['state'] = 'idle'; self.ridle[k - 1] = True; self.rlog(k, t, 'idle')
            self.push(t, 'ASSIGN')
        self._charge_next(t, ch, cname)

    # ================= 고장 (R9, S2) =================
    def on_rfault(self, t, rid, mode):
        r = self.R.get(rid)
        if r is None: return
        if r['state'] in ('work', 'charge'):
            r['pend_fault'].append(mode)
        else:
            self._robot_stop(t, rid, mode)

    def _robot_stop(self, t, k, mode):
        r = self.R[k]
        r['state'] = 'fault'; self.ridle[k - 1] = False; self.rlog(k, t, 'fault')
        self.stat['robot_fault'] += 1
        if mode == 'AUTO': self.push(t + T_ROBF['AUTO'], 'RFEND', k)
        else: self.labor_enq(t, 2, 'robot_tech', k)

    def on_rf_end(self, t, k):
        r = self.R[k]
        if r['batt'] < BATT_TH: self.go_charge(t, k)
        else:
            r['state'] = 'idle'; self.ridle[k - 1] = True; self.rlog(k, t, 'idle')
            self.push(t, 'ASSIGN')

    def on_afault(self, t, slot, mode):
        if slot not in self.st: return
        s = self.st[slot]
        s['arm_fault_q'].append(mode)
        self.arm_step(t, s)

    def on_af_end(self, t, slot):
        s = self.st[slot]
        s['arm_stop_until'] = -1.0
        self.alog(s, t, 'idle')
        self.st_ev.append((t, slot, 'afault_off', None))
        self.arm_step(t, s)

    # ================= 노동 (R9) =================
    def labor_enq(self, t, pri, kind, payload):
        heapq.heappush(self.labor_q, (pri, self.labor_seq, kind, payload)); self.labor_seq += 1
        self.labor_check(t)

    def _n_workers(self, t):
        h = (int(t // 3600)) % 24
        return self.labor_day if 8 <= h < 20 else self.labor_night

    def labor_check(self, t):
        free = self._n_workers(t) - len(self.labor_active)
        while free > 0 and self.labor_q:
            pri, _, kind, payload = heapq.heappop(self.labor_q)
            dur = {'arm_tech': T_ARMF['TECH'], 'pad': T_PAD, 'jam_tech': T_JAM['TECH'],
                   'roll': T_ROLL, 'splice': 300.0, 'robot_tech': T_ROBF['TECH'], 'manual': T_MANUAL}[kind]
            self.labor_id += 1
            self.labor_active[self.labor_id] = (t + dur, kind, payload)
            self.push(t + dur, 'LDONE', self.labor_id)
            free -= 1

    def on_labor_done(self, t, lid):
        ent = self.labor_active.pop(lid, None)
        if ent is None: return
        _, kind, payload = ent
        if kind == 'manual':
            o = self.orders[payload]
            o['done'] = True; o['done_t'] = t
            self.results.append((payload, t, o['dl'], o['wave'], o['day'], 1))
            self.hourly_done[int(t) // 3600] += 1
        elif kind == 'robot_tech':
            self.push(t, 'RFEND', payload)
        elif kind == 'arm_tech':
            self.push(t, 'AFEND', payload)
        elif kind == 'pad':
            s = self.st[payload]
            s['pad_cnt'] = 0; s['pad_stopped'] = False; s['arm_stop_until'] = -1.0
            self.st_ev.append((t, payload, 'pad_off', None))
            self.push(t, 'AFEND', payload)
        elif kind == 'jam_tech':
            s = self.st[payload]
            s['bagger_stopped'] = False
            s['bag_open_at'] = max(s['bag_open_at'], t)
            self.st_ev.append((t, payload, 'jam_off', None))
        elif kind == 'roll':
            s = self.st[payload]
            s['roll_rem'] = ROLL_CAP[s['bag']] * self.cfg.get('roll_cap_scale', 1.0)
            s['bagger_stopped'] = False
            s['bag_open_at'] = max(s['bag_open_at'], t)
            self.st_ev.append((t, payload, 'roll_off', None))
        elif kind == 'splice':
            s = self.st[payload]
            s['roll_rem'] = ROLL_CAP[s['bag']] * self.cfg.get('roll_cap_scale', 1.0)
            s['roll_busy'] = False
            self.st_ev.append((t, payload, 'roll_off', None))
        self.labor_check(t)

    # ================= 결과 =================
    def report(self):
        for oid, o in self.orders.items():
            if o['bag'] is not None and not o['done'] and not o['fin']:
                pass
        undone = sum(1 for o in self.orders.values() if o['bag'] is not None and not o['done'])
        end = self.sim_end
        def integrate(log):
            tot = defaultdict(float); prev_t = 0.0; prev_s = log[0][1] if log else 'idle'
            for t, s in log:
                if t > prev_t: tot[prev_s] += t - prev_t
                prev_t = max(prev_t, t); prev_s = s
            if end > prev_t: tot[prev_s] += end - prev_t
            return dict(tot)
        rob = defaultdict(float)
        for k, r in self.R.items():
            for s, v in integrate(r['log']).items(): rob[s] += v
        arm = {slot: integrate(s['arm_log']) for slot, s in self.st.items()}
        # 정시출고율
        on_time = defaultdict(lambda: [0, 0]); on_time_wave = defaultdict(lambda: [0, 0])
        for oid, t, dl, wave, day, exc in self.results:
            key = day; on_time[key][1] += 1; on_time_wave[wave][1] += 1
            if t <= dl + 1e-9: on_time[key][0] += 1; on_time_wave[wave][0] += 1
        # ---- 시간대별 지표(유입/처리/백로그/지연백로그) ----
        maxh = max(int(end // 3600) + 1, 1)
        arr_c = [0] * (maxh + 1); done_c = [0] * (maxh + 1)
        for h, v in self.hourly_arr.items():
            if h < maxh: arr_c[h] += v
        for h, v in self.hourly_done.items():
            if h < maxh: done_c[h] += v
        for i in range(1, maxh + 1):
            arr_c[i] += arr_c[i - 1]; done_c[i] += done_c[i - 1]
        late_at = [0] * (maxh + 1)
        for oid, o in self.orders.items():
            if o['bag'] is None: continue
            dt = o['done_t'] if o['done'] else end
            if dt <= o['dl']: continue
            h0 = int(o['dl'] // 3600) + 1; h1 = min(int(dt // 3600), maxh - 1)
            for h in range(h0, h1 + 1): late_at[h] += 1
        kpi = {
            'hourly_arr': {str(h): arr_c[h] for h in range(maxh)},
            'hourly_done': {str(h): done_c[h] for h in range(maxh)},
            'hourly_backlog': {str(h): arr_c[h] - done_c[h] for h in range(maxh)},
            'hourly_late_backlog': {str(h): late_at[h] for h in range(maxh)},
            'hourly_state': {str(h): v for h, v in sorted(self.hourly_state.items())},
            'eligible': sum(1 for o in self.orders.values() if o['bag'] is not None),
            'completed': len(self.results), 'undone': undone,
            'exceptions': sum(1 for r in self.results if r[5]),
            'on_time_by_day': {d: {'n': v[1], 'ot': v[0], 'rate': round(100 * v[0] / v[1], 2) if v[1] else None} for d, v in sorted(on_time.items())},
            'on_time_by_wave': {w: {'n': v[1], 'ot': v[0], 'rate': round(100 * v[0] / v[1], 2) if v[1] else None} for w, v in sorted(on_time_wave.items())},
            'robot_states_sec': {k: round(v, 1) for k, v in rob.items()},
            'arm_states_by_slot': {sl: {k: round(v, 1) for k, v in d.items()} for sl, d in arm.items()},
            'charger': {c: {'n_chg': ch['n_chg'], 'busy_t': round(ch['busy_t'], 1)} for c, ch in self.chg.items()},
            'counts': {'charge_events': self.n_charge, 'jams': sum(s['n_jam'] for s in self.st.values()),
                       'roll_changes': sum(s['n_roll'] for s in self.st.values()),
                       'pad_changes': sum(s['n_pad'] for s in self.st.values()),
                       'robot_faults': self.stat['robot_fault'], 'arm_faults': sum(s['n_afault'] for s in self.st.values())},
            'sim_end_hour': round(end / 3600, 2),
        }
        return kpi

    def write_outputs(self, out_dir, kpi):
        os.makedirs(out_dir, exist_ok=True)
        with open(f'{out_dir}/orders_result.csv', 'w', newline='', encoding='utf-8') as f:
            w = csv.writer(f); w.writerow(['order_id', 'done_sec', 'deadline_sec', 'wave', 'day', 'exception', 'on_time'])
            for oid, t, dl, wave, day, exc in self.results:
                w.writerow([oid, f'{t:.2f}', f'{dl:.0f}', wave, day, exc, 1 if t <= dl + 1e-9 else 0])
        json.dump(kpi, open(f'{out_dir}/kpi.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        cfg_s = {}
        for k2, v in self.cfg.items():
            try: json.dumps(v)
            except TypeError: continue
            cfg_s[k2] = v
        json.dump(cfg_s, open(f'{out_dir}/config.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        with open(f'{out_dir}/stations_events.csv', 'w', newline='', encoding='utf-8') as f:
            w = csv.writer(f); w.writerow(['t_sec', 'station', 'event', 'detail'])
            for tt, sl, kd, det in self.st_ev:
                w.writerow([f'{tt:.2f}', sl, kd, '' if det is None else det])


def scenario_cfg(name, base=None, data_dir=None, out_dir=None, ts_max=None, seed=20261109, extra=None):
    base = base or os.path.join(os.path.dirname(__file__), '..', 'out')
    data_dir = data_dir or os.path.join(os.path.dirname(__file__), '..', 'data')
    poc = json.load(open(f'{base}/poc_estimate.json', encoding='utf-8'))
    cfg = {
        'base': base, 'data_dir': data_dir, 'seed': seed,
        'stations': dict(B0_STATIONS), 'chargers': list(B0_CHARGERS),
        'n_robots': 180, 'wip': 6, 'labor_day': 2, 'labor_night': 0,
        'vision': VISION_VENDOR, 'grasp': dict(GRASP_VENDOR),
        'p': {k: P_VENDOR for k in GRASP_VENDOR},
        'rolls': False, 'pads': False, 'jam_map': {}, 'robot_faults': [], 'arm_faults': [],
        'ts_max': ts_max,
    }
    if name in ('S1', 'S2', 'G35'):
        cfg['vision'] = float(np.mean([poc[k]['vision_s'] for k in GRASP_VENDOR]))
        cfg['grasp'] = {k: poc[k]['grasp_s'] for k in GRASP_VENDOR}
        cfg['p'] = {k: poc[k]['success_p'] for k in GRASP_VENDOR}
    if name in ('S2', 'G35'):
        cfg['rolls'] = True; cfg['pads'] = True
        jams = defaultdict(list); je = []
        for r in csv.DictReader(open(f'{data_dir}/event_bagger_jams.csv', encoding='utf-8')):
            jams[r['station_slot']].append((int(r['bag_seq_no']), r['recovery_type']))
            je.append((r['station_slot'], int(r['bag_seq_no']), r['recovery_type']))
        cfg['jam_map'] = {k: sorted(v) for k, v in jams.items()}; cfg['jam_events'] = je
        cfg['robot_faults'] = [(t, int(r['robot_id'][1:]), r['recovery_type'])
                               for r in csv.DictReader(open(f'{data_dir}/event_robot_faults.csv', encoding='utf-8'))
                               for t in [None] for t in [__import__('datetime').datetime.strptime(r['fault_time'], '%Y-%m-%d %H:%M:%S')]
                               for t in [(t - __import__('datetime').datetime(2026, 11, 9)).total_seconds()]]
        cfg['arm_faults'] = [(t, r['station_slot'], r['recovery_type'])
                             for r in csv.DictReader(open(f'{data_dir}/event_arm_faults.csv', encoding='utf-8'))
                             for t in [__import__('datetime').datetime.strptime(r['fault_time'], '%Y-%m-%d %H:%M:%S')]
                             for t in [(t - __import__('datetime').datetime(2026, 11, 9)).total_seconds()]]
    if name == 'G35':
        import subprocess
        subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), 'prep.py'), '--g35'], check=True)
    if extra: cfg.update(extra)
    return cfg


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--scenario', default='S0')
    ap.add_argument('--max-day', type=float, default=None, help='이 날짜 이전 주문만 (스모크용)')
    ap.add_argument('--seed', type=int, default=20261109)
    ap.add_argument('--out', default=None)
    ap.add_argument('--extra', default=None, help='설정 덮어쓰기 JSON 파일')
    a = ap.parse_args()
    ts_max = a.max_day * 86400 if a.max_day else None
    extra = json.load(open(a.extra, encoding='utf-8')) if a.extra else None
    cfg = scenario_cfg(a.scenario, ts_max=ts_max, seed=a.seed, extra=extra)
    out_dir = a.out or os.path.join(os.path.dirname(__file__), '..', 'out', f'run_{a.scenario}')
    cfg['seg_path'] = f'{out_dir}/segments.bin'
    t0 = time.time()
    sim = Sim(cfg)
    kpi = sim.run()
    sim.write_outputs(out_dir, kpi)
    print(json.dumps({k: v for k, v in kpi.items() if k in ('eligible', 'completed', 'undone', 'exceptions', 'on_time_by_day', 'sim_end_hour')}, ensure_ascii=False, indent=1))
    print(f'elapsed {time.time()-t0:.1f}s, events={sim.seq}')
