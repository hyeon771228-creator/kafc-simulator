# -*- coding: utf-8 -*-
"""K-AFC 무인풀필먼트 시뮬레이터 — 웹 서비스 (F1~F7).

실행:  python3 web/app.py   →   http://localhost:8000
"""
import csv, gzip, json, os, subprocess, sys, threading, time
from collections import defaultdict
import numpy as np
from flask import Flask, Response, jsonify, request, send_file, send_from_directory

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUTD = os.path.join(ROOT, 'out')
DATAD = os.path.join(ROOT, 'data')
sys.path.insert(0, HERE)
from capex import calc_capex, calc_bag_cost, BAG_PRICE

app = Flask(__name__, static_folder=os.path.join(HERE, 'static'), static_url_path='/static')
JOBS = {}
_job_seq = 0

B0_CHARGERS = ['C01', 'C03', 'C04', 'C06', 'C09', 'C11', 'C13', 'C14',
               'C17', 'C19', 'C20', 'C22', 'C24', 'C27', 'C28', 'C30']
B0_STATIONS = {'P02': 'S', 'P04': 'M', 'P06': 'S', 'P08': 'L', 'P10': 'S',
               'P12': 'M', 'P14': 'S', 'P16': 'L', 'P18': 'S', 'P20': 'M'}
SEG = np.dtype([('r', '<u2'), ('t0', '<f8'), ('t1', '<f8'), ('x0', '<f8'), ('y0', '<f8'),
                ('z0', '<f8'), ('x1', '<f8'), ('y1', '<f8'), ('z1', '<f8'), ('c', 'u1')])
assert SEG.itemsize == 67, SEG.itemsize


def _bg(jid, cmd):
    j = JOBS[jid]
    try:
        p = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, bufsize=1)
        j['pid'] = p.pid
        for line in p.stdout:
            j['log'] = (j['log'] + line)[-8000:]
        p.wait()
        j['rc'] = p.returncode
    except Exception as e:
        j['rc'] = -1
        j['log'] += '\n' + repr(e)
    j['done'] = time.time()


def _start(cmd, kind, name=None):
    global _job_seq
    _job_seq += 1
    jid = f'{kind[0]}{_job_seq}'
    JOBS[jid] = {'log': '', 'done': None, 'rc': None, 'kind': kind, 'name': name}
    threading.Thread(target=_bg, args=(jid, cmd), daemon=True).start()
    return jid


def run_dir(name):
    return os.path.join(OUTD, 'run_' + name)


def load_kpi(name):
    p = os.path.join(run_dir(name), 'kpi.json')
    if not os.path.exists(p):
        return None
    return json.load(open(p, encoding='utf-8'))


def load_cfg(name):
    p = os.path.join(run_dir(name), 'config.json')
    if not os.path.exists(p):
        return {'stations': B0_STATIONS, 'chargers': B0_CHARGERS, 'n_robots': 180,
                'wip': 6, 'labor_day': 2, 'labor_night': 0}
    return json.load(open(p, encoding='utf-8'))


@app.route('/')
def index():
    return send_from_directory(app.static_folder, 'index.html')


@app.route('/api/meta')
def meta():
    return jsonify({'b0_stations': B0_STATIONS, 'b0_chargers': B0_CHARGERS,
                    'bag_price': BAG_PRICE,
                    'slots_p': [f'P{i:02d}' for i in range(1, 21)],
                    'slots_c': [f'C{i:02d}' for i in range(1, 31)],
                    'limit': 470})


# ================= F1 데이터 적재·검증 =================
@app.route('/api/validate', methods=['POST'])
def validate():
    jid = _start([sys.executable, os.path.join(ROOT, 'sim', 'prep.py')], 'validate')
    return jsonify({'job': jid})


@app.route('/api/diagnosis')
def diagnosis():
    p = os.path.join(OUTD, 'diagnosis.json')
    if not os.path.exists(p):
        return jsonify({'error': '아직 검증 결과가 없습니다. [검증 실행]을 누르십시오.'}), 404
    return jsonify(json.load(open(p, encoding='utf-8')))


@app.route('/api/job/<jid>')
def job(jid):
    j = JOBS.get(jid)
    if not j:
        return jsonify({'error': 'no job'}), 404
    return jsonify({'done': j['done'] is not None, 'rc': j['rc'], 'log': j['log'][-1500:]})


# ================= F2 구성·정책 설정 =================
@app.route('/api/config', methods=['GET', 'POST'])
def config():
    os.makedirs(os.path.join(HERE, 'configs'), exist_ok=True)
    cdir = os.path.join(HERE, 'configs')
    if request.method == 'POST':
        d = request.get_json(force=True)
        name = ''.join(c for c in d.get('name', 'cfg') if c.isalnum() or c in '_-') or 'cfg'
        json.dump(d, open(os.path.join(cdir, name + '.json'), 'w', encoding='utf-8'),
                  ensure_ascii=False, indent=1)
        return jsonify({'ok': True, 'name': name})
    return jsonify({f[:-5]: json.load(open(os.path.join(cdir, f), encoding='utf-8'))
                    for f in os.listdir(cdir) if f.endswith('.json') and not f.startswith('_')})


# ================= F3 시뮬레이션 실행 =================
@app.route('/api/run', methods=['POST'])
def run_sim():
    d = request.get_json(force=True)
    name = ''.join(c for c in d.get('name', 'run') if c.isalnum() or c in '_-') or 'run'
    scenario = d.get('scenario', 'S0')
    extra = d.get('extra') or None
    efile = None
    if extra:
        os.makedirs(os.path.join(HERE, 'configs'), exist_ok=True)
        efile = os.path.join(HERE, 'configs', f'_extra_{name}.json')
        json.dump(extra, open(efile, 'w', encoding='utf-8'), ensure_ascii=False)
    cmd = [sys.executable, os.path.join(ROOT, 'sim', 'engine.py'), '--scenario', scenario,
           '--out', run_dir(name)]
    if efile:
        cmd += ['--extra', efile]
    jid = _start(cmd, 'run', name)
    return jsonify({'job': jid, 'name': name})


@app.route('/api/runs')
def runs():
    out = []
    if os.path.isdir(OUTD):
        for d in sorted(os.listdir(OUTD)):
            k = load_kpi(d[4:]) if d.startswith('run_') else None
            if k is None:
                continue
            cfg = load_cfg(d[4:])
            out.append({'name': d[4:],
                        'eligible': k.get('eligible'), 'completed': k.get('completed'),
                        'undone': k.get('undone'), 'exceptions': k.get('exceptions'),
                        'end_hour': k.get('sim_end_hour'),
                        'rates': {day: v['rate'] for day, v in k.get('on_time_by_day', {}).items()},
                        'waves': {w: v['rate'] for w, v in k.get('on_time_by_wave', {}).items()},
                        'counts': k.get('counts', {}),
                        'capex': calc_capex(cfg),
                        'config': {x: cfg.get(x) for x in ('n_robots', 'wip', 'labor_day',
                                                           'labor_night', 'splicer', 'gripper',
                                                           'dock_relaxed', 'roll_cap_scale')}})
    return jsonify(out)


@app.route('/api/run/<name>/kpi')
def run_kpi(name):
    k = load_kpi(name)
    if k is None:
        return jsonify({'error': 'no run'}), 404
    return jsonify(k)


# ================= F4 애니메이션 데이터 =================
@app.route('/api/run/<name>/segments')
def segments(name):
    t0 = float(request.args.get('t0', 216000))
    t1 = float(request.args.get('t1', t0 + 1800))
    p = os.path.join(run_dir(name), 'segments.bin')
    if not os.path.exists(p):
        return jsonify({'error': 'no run'}), 404
    a = np.fromfile(p, dtype=SEG)
    a = a[(a['t1'] >= t0) & (a['t0'] <= t1)]
    trunc = False
    if len(a) > 80000:
        idx = np.sort(np.linspace(0, len(a) - 1, 80000).astype(int))
        a = a[idx]; trunc = True
    rows = [[int(x['r']), round(float(x['t0']), 2), round(float(x['t1']), 2),
             round(float(x['x0']), 2), round(float(x['y0']), 2), round(float(x['z0']), 2),
             round(float(x['x1']), 2), round(float(x['y1']), 2), round(float(x['z1']), 2),
             int(x['c'])] for x in a]
    n_robots = int(a['r'].max()) if len(a) else 0
    return jsonify({'t0': t0, 't1': t1, 'n': len(rows), 'trunc': trunc,
                    'n_robots': max(n_robots, 1), 'segments': rows})


@app.route('/api/run/<name>/events')
def events(name):
    t0 = float(request.args.get('t0', 216000))
    t1 = float(request.args.get('t1', t0 + 1800))
    p = os.path.join(run_dir(name), 'stations_events.csv')
    out = []
    if os.path.exists(p):
        for r in csv.DictReader(open(p, encoding='utf-8')):
            t = float(r['t_sec'])
            if t0 <= t <= t1:
                out.append([t, r['station'], r['event'], r['detail']])
    return jsonify({'t0': t0, 't1': t1, 'events': out[:20000]})


_bins_cache = None

@app.route('/api/bins')
def bins():
    global _bins_cache
    if _bins_cache is None:
        def loc_xyz(loc):
            a, fc, lv = loc.split('-')
            return 1.2 + (int(a[1:]) - 1) * 2.4, 6.0 + (int(fc[1:]) - 1) * 0.7, 0.35 + (int(lv) - 1) * 0.5
        bins_xyz, empty = [], []
        occupied = set()
        for r in csv.DictReader(open(os.path.join(DATAD, 'bins_inventory.csv'), encoding='utf-8')):
            occupied.add(r['location_id'])
        for r in csv.DictReader(open(os.path.join(DATAD, 'locations.csv'), encoding='utf-8')):
            xyz = loc_xyz(r['location_id'])
            (bins_xyz if r['location_id'] in occupied else empty).append(xyz)
        _bins_cache = {'bins': bins_xyz, 'empty': empty,
                       'stations': {s: [1.2 + (int(s[1:]) - 1) * 2.4, 0.0, 0.0] for s in B0_STATIONS},
                       'chargers': {c: [0.8 + (int(c[1:]) - 1) * 1.6, 0.0, 0.0] for c in B0_CHARGERS}}
    buf = io_bytes(json.dumps(_bins_cache))
    return Response(buf, mimetype='application/json', headers={'Content-Encoding': 'gzip'})


def io_bytes(s):
    import io
    b = io.BytesIO()
    with gzip.GzipFile(fileobj=b, mode='wb') as f:
        f.write(s.encode('utf-8'))
    return b.getvalue()


# ================= F5 시계열 =================
@app.route('/api/run/<name>/series')
def series(name):
    k = load_kpi(name)
    if k is None:
        return jsonify({'error': 'no run'}), 404
    if 'hourly_arr' in k:
        return jsonify({'hourly_arr': k['hourly_arr'], 'hourly_done': k['hourly_done'],
                        'hourly_backlog': k['hourly_backlog'],
                        'hourly_late_backlog': k['hourly_late_backlog'],
                        'hourly_state': k.get('hourly_state', {})})
    return jsonify({'error': '이 실행은 구버전 출력입니다. 다시 실행하십시오.'}), 400


# ================= F6 시나리오 비교 =================
@app.route('/api/compare')
def compare():
    names = [n for n in request.args.get('names', '').split(',') if n]
    out = []
    bag_rows = None
    for name in names:
        k = load_kpi(name)
        if k is None:
            continue
        cfg = load_cfg(name)
        c = calc_capex(cfg)
        # bag 소모비: 완료 주문의 bag 크기별 건수
        bg = defaultdict(int)
        base = cfg.get('base') or os.path.join(OUTD)
        so = os.path.join(base, 'sim_orders.csv')
        if 'G35' in name.upper():
            so = os.path.join(OUTD, 'g35_sim_orders.csv')
        bag_of = {}
        for r in csv.DictReader(open(so, encoding='utf-8')):
            if r['bag']:
                bag_of[r['order_id']] = r['bag']
        for r in csv.DictReader(open(os.path.join(run_dir(name), 'orders_result.csv'), encoding='utf-8')):
            b = bag_of.get(r['order_id'])
            if b:
                bg[b] += 1
        bags_y = calc_bag_cost(dict(bg)) * (52.0 / 1)   # 1주 → 연 환산(52주)
        wave = k.get('on_time_by_wave', {})
        out.append({'name': name, 'capex': c, 'bag_cost_y': round(bags_y, 2),
                    'completed': k.get('completed'), 'exceptions': k.get('exceptions'),
                    'undone': k.get('undone'),
                    'ot_min_day': min((v['rate'] for v in k.get('on_time_by_day', {}).values()
                                       if v['rate'] is not None), default=None),
                    'ot_peak_day': (k.get('on_time_by_day', {}).get('2026-11-11') or {}).get('rate'),
                    'wave_rates': {w: v['rate'] for w, v in wave.items()},
                    'counts': k.get('counts', {}),
                    'config': {x: cfg.get(x) for x in ('n_robots', 'wip', 'labor_day',
                                                       'labor_night', 'splicer', 'gripper',
                                                       'dock_relaxed', 'roll_cap_scale')}})
    return jsonify(out)


# ================= F7 병목·리스크 리포트 =================
@app.route('/api/report/<name>')
def report(name):
    k = load_kpi(name)
    if k is None:
        return jsonify({'error': 'no run'}), 404
    cfg = load_cfg(name)
    rob = k['robot_states_sec']
    rob_tot = sum(rob.values()) or 1
    rob_util = {s: round(100 * v / rob_tot, 1) for s, v in rob.items()}
    arm_tot = defaultdict(float)
    for slot, d in k.get('arm_states_by_slot', {}).items():
        for s, v in d.items():
            arm_tot[s] += v
    arm_sum = sum(arm_tot.values()) or 1
    arm_util = {s: round(100 * v / arm_sum, 1) for s, v in arm_tot.items()}
    hd = {int(h): v for h, v in k.get('hourly_done', {}).items() for h in [int(h)]}
    peak_uph = max(hd.values()) if hd else None
    peak_h = max(hd, key=hd.get) if hd else None
    day = k.get('on_time_by_day', {})
    worst_day = min((v['rate'] for v in day.values() if v['rate'] is not None), default=None)
    late_orders = None
    p = os.path.join(run_dir(name), 'orders_result.csv')
    if os.path.exists(p):
        late_orders = sum(1 for r in csv.DictReader(open(p, encoding='utf-8')) if r['on_time'] == '0')
    # 리스크 레지스터(시스템 산출값 기반)
    cnt = k.get('counts', {})
    waves = k.get('on_time_by_wave', {})
    risks = [
        {'id': 'R1', '조건': '피크일(11/11) W4 도착보장 물량 집중',
         '영향': f"W4 정시율 {waves.get('W4', {}).get('rate')}%, 지연 {late_orders}건",
         '조기경보': 'hourly_late_backlog 20시 이후 증가 추세',
         '대응': 'W4 우선 투입 정책 / 피크 임차 로봇 / 야간 인력'},
        {'id': 'R2', '조건': '로봇팔 TECH 고장(야간 무인)',
         '영향': f"로봇팔 고장 {cnt.get('arm_faults')}건 중 TECH는 야간 즉시 복구 불가",
         '조기경보': '스테이션 정지 시간(stopped) 비율',
         '대응': '야간 기술인력 1명(2억/년) 또는 AUTO 복구율 제고 계약'},
        {'id': 'R3', '조건': '폴리배거 잼 TECH 복구(인력 대기)',
         '영향': f"잼 {cnt.get('jams')}건, 인력 복구 대기 시 bagger 정지",
         '조기경보': '스테이션별 잼 건수 편차',
         '대응': '스플라이서/예비 롤 운영, 잼 다발 스테이션 예방정비'},
        {'id': 'R4', '조건': 'PoC 성공률이 벤더 주장(0.99) 대비 낮음',
         '영향': f"예외 주문 {k.get('exceptions')}건(수작업 완결), arm work 증가",
         '조기경보': 'PoC 주간 성공률 모니터링(포장형태별)',
         '대응': '그리퍼 업그레이드(POUCH·SOFT_PB·BLISTER·IRREG 실패 50% 감소)'},
        {'id': 'R5', '조건': '소모품(롤·패드) 한도 도달',
         '영향': f"롤 교체 {cnt.get('roll_changes')}회, 패드 교체 {cnt.get('pad_changes')}회 — 인력 없으면 정지",
         '조기경보': '잔여 롤/패드 카운터',
         '대응': '선제 교체 스케줄, 스플라이서 옵션'},
        {'id': 'R6', '조건': '2028년 물량 +35%(G35)',
         '영향': '동일 구성 시 정시율 추가 하락(비교 탭 참조)',
         '조기경보': '주간 처리량 추세',
         '대응': '2단계 증설(스테이션·로봇) 또는 피크 임차'},
    ]
    return jsonify({'robot_util': rob_util, 'arm_util': arm_util,
                    'peak_uph': peak_uph, 'peak_hour': peak_h,
                    'worst_day_rate': worst_day, 'late_orders': late_orders,
                    'counts': cnt, 'risks': risks, 'capex': calc_capex(cfg),
                    'vendor_claim_uph': 6000})


if __name__ == '__main__':
    PORT = int(os.environ.get('PORT', sys.argv[sys.argv.index('--port') + 1] if '--port' in sys.argv else 8000))
    if not os.path.isdir(OUTD) or not os.path.isdir(DATAD):
        print('[안내] 데이터/실행결과가 없습니다: data/ 폭원본 23종 CSV)와 out/ 실행 결과가 필요합니다.')
        print('       준비 후:  python3 sim/prep.py && python3 sim/engine.py --scenario S2 --out out/run_S2')
        print('       (자세한 절차는 README.md 참조)')
    if not os.path.isdir(os.path.join(OUTD)):
        os.makedirs(OUTD, exist_ok=True)
    print(f'* Serving on http://localhost:{PORT}')
    app.run(host='0.0.0.0', port=PORT, threaded=True)
