# -*- coding: utf-8 -*-
"""시뮬레이션 입력 생성: 정제된 주문 → 자동화 적합성/bag 판정 → 마감 부여 → sim_orders/sim_lines 생성.

출력:
  out/sim_orders.csv : order_id, ts_sec, day, hour, wave, deadline_sec, bag, pre_exc
  out/sim_lines.csv  : order_id, line_no, sku_id, qty, packaging_type
  (--g35 플래그 시 growth_G35_replicas.csv 복제 주문 추가: order_id에 '-G')
"""
import csv, json, sys, os
from collections import defaultdict
from datetime import datetime, timedelta

DATA = os.path.join(os.path.dirname(__file__), '..', 'data')
OUT = os.path.join(os.path.dirname(__file__), '..', 'out')
T0 = datetime(2026, 11, 9, 0, 0, 0)
BAG = {'S': (340, 260, 70), 'M': (440, 340, 110), 'L': (540, 420, 170)}

def wave_deadline(day_dt, hour):
    if hour < 9:      dl = day_dt.replace(hour=11, minute=30)
    elif hour < 15:   dl = day_dt.replace(hour=17, minute=30)
    elif hour < 21:   dl = day_dt + timedelta(days=1); dl = dl.replace(hour=0, minute=0)
    else:             dl = day_dt + timedelta(days=1); dl = dl.replace(hour=3, minute=30)
    return dl

NORM_PK = {'BOX':'BOX','box':'BOX','Box':'BOX','박스':'BOX',
 'BOTTLE':'BOTTLE','bottle':'BOTTLE','BOTTLE ':'BOTTLE','병':'BOTTLE',
 'TUBE':'TUBE','tube':'TUBE','튜브':'TUBE',
 'POUCH':'POUCH','pouch':'POUCH','파우치':'POUCH',
 'SOFT_PB':'SOFT_PB','soft_pb':'SOFT_PB','SOFT-PB':'SOFT_PB','의류폴리백':'SOFT_PB',
 'BLISTER':'BLISTER','blister':'BLISTER','블리스터':'BLISTER',
 'IRREG':'IRREG','irreg':'IRREG','비정형':'IRREG'}

def main(g35=False):
    # ---- sku master (cleaned) ----
    sku_rows = defaultdict(list)
    for r in csv.DictReader(open(f'{DATA}/sku_master.csv', encoding='utf-8')):
        r['sku_id'] = r['sku_id'].strip(); sku_rows[r['sku_id']].append(r)
    sku = {}
    pk_raw = 0
    for s, rr in sku_rows.items():
        for r in rr:
            pk = r['packaging_type']
            if pk != pk.strip() or pk not in NORM_PK: pk_raw += 1
            r['packaging_type'] = NORM_PK.get(pk.strip(), NORM_PK.get(pk, pk))
        sku[s] = max(rr, key=lambda r: r['updated_at']) if len(rr) > 1 else rr[0]
    print('packaging_type 표기 불일치 정규화:', pk_raw, '행')

    # ---- bins: sku -> max qty & any bin exists ----
    sku_maxqty = defaultdict(int); sku_has_bin = set()
    for r in csv.DictReader(open(f'{DATA}/bins_inventory.csv', encoding='utf-8')):
        q = int(r['qty_on_hand'])
        if q > 0:
            sku_maxqty[r['sku_id']] = max(sku_maxqty[r['sku_id']], q); sku_has_bin.add(r['sku_id'])

    # ---- orders: aggregate per order (bag 판정) ----
    orders = {}   # oid -> [tot_w, m1, m2, s3, flag]
    seen = set()
    def parse_dt(s):
        if '/' in s: return datetime.strptime(s.strip(), '%Y/%m/%d %H:%M'), True
        s = s.strip()
        return datetime.strptime(s, '%Y-%m-%d %H:%M:%S') if len(s) > 16 else datetime.strptime(s, '%Y-%m-%d %H:%M'), False
    lines_out = []
    for r in csv.DictReader(open(f'{DATA}/orders_2026W46.csv', encoding='utf-8')):
        oid = r['order_id'].strip(); key = (oid, r['line_no'])
        if key in seen: continue
        seen.add(key)
        if r['status'].strip() == '취소': continue
        dt, _ = parse_dt(r['order_dt'])
        sid = r['sku_id'].strip(); qty = int(r['qty'])
        m = sku.get(sid)
        o = orders.get(oid)
        if o is None: o = orders[oid] = [0.0, 0.0, 0.0, 0.0, '']
        if m is None:
            o[4] = 'no_sku'; lines_out.append((oid, r['line_no'], dt, sid, qty, 'NA')); continue
        try:
            d = sorted([float(m['length_mm']), float(m['width_mm']), float(m['height_mm'])], reverse=True)
            w = float(m['weight_g'])
        except Exception:
            o[4] = 'master_defect'; lines_out.append((oid, r['line_no'], dt, sid, qty, 'NA')); continue
        bad = min(d) <= 0 or w <= 0
        unfit = bad or w > 3000 or d[0] > 450 or m['fragile'].strip() == 'Y'
        if unfit: o[4] = 'item_unfit'
        o[0] += w * qty; o[1] = max(o[1], d[0]); o[2] = max(o[2], d[1]); o[3] += d[2] * qty
        lines_out.append((oid, r['line_no'], dt, sid, qty, m['packaging_type']))

    # bag 판정 + 마감
    recs = {}
    for oid, o in orders.items():
        recs[oid] = o
    order_bag = {}; order_ts = {}; order_dl = {}; pre_exc = set()
    for oid, o in orders.items():
        flag = o[4]
        bag = None
        if flag == '' and o[0] <= 5000:
            for b in ('S', 'M', 'L'):
                c1, c2, c3 = BAG[b]
                if o[1] <= c1 and o[2] <= c2 and o[3] <= c3: bag = b; break
        order_ts[oid] = None
    # line 별 최소 접수시각 = 주문 접수시각(첫 라인). orders는 라인별 동일 order_dt가 원칙 → 최솟값 사용
    first_dt = {}
    for oid, ln, dt, sid, qty, pk in lines_out:
        if oid not in first_dt or dt < first_dt[oid]: first_dt[oid] = dt
    for oid, o in orders.items():
        dt = first_dt.get(oid)
        if dt is None: continue
        order_ts[oid] = (dt - T0).total_seconds()
        dl = wave_deadline(dt.replace(hour=dt.hour, minute=dt.minute, second=0), dt.hour)
        order_dl[oid] = (dl - T0).total_seconds()
        flag = o[4]; bag = None
        if flag == '' and o[0] <= 5000:
            for b in ('S', 'M', 'L'):
                c1, c2, c3 = BAG[b]
                if o[1] <= c1 and o[2] <= c2 and o[3] <= c3: bag = b; break
        order_bag[oid] = bag
        if bag is None: pre_exc.add(oid)

    # ---- 빈 공급 불가 라인 → 라인 단위 예외 (order는 계속 진행, 예외 플래그) ----
    line_nobin = set()
    for oid, ln, dt, sid, qty, pk in lines_out:
        if oid in pre_exc: continue
        if sid not in sku_has_bin or sku_maxqty.get(sid, 0) < qty:
            line_nobin.add((oid, ln))

    # ---- G35 복제 ----
    replicas = []
    if g35:
        for r in csv.DictReader(open(f'{DATA}/growth_G35_replicas.csv', encoding='utf-8')):
            src = r['src_order_id']
            if src not in order_ts: continue   # 비대상 주문 복제 제외
            ts = order_ts[src] + float(r['shift_sec'])
            dt = T0 + timedelta(seconds=ts)
            dl = wave_deadline(dt.replace(hour=dt.hour, minute=0, second=0), dt.hour)
            nid = r['new_order_id']
            replicas.append((nid, ts, dt.strftime('%Y-%m-%d'), dl - ts if False else (dl - T0).total_seconds()))
            order_bag[nid] = order_bag[src]
            order_ts[nid] = ts; order_dl[nid] = (dl - T0).total_seconds()
            if order_bag[nid] is None: pre_exc.add(nid)

    # ---- write ----
    os.makedirs(OUT, exist_ok=True)
    all_oids = [o for o in order_ts if order_ts[o] is not None and (o in orders or o.endswith('-G'))]
    with open(f'{OUT}/sim_orders.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f); w.writerow(['order_id', 'ts_sec', 'day', 'wave', 'deadline_sec', 'bag', 'pre_exc'])
        for oid in sorted(all_oids, key=lambda o: (order_ts[o], o)):
            ts = order_ts[oid]; dt = T0 + timedelta(seconds=ts)
            wave = 'W1' if dt.hour < 9 else 'W2' if dt.hour < 15 else 'W3' if dt.hour < 21 else 'W4'
            pre = 1 if oid in pre_exc else 0
            w.writerow([oid, f'{ts:.0f}', dt.strftime('%Y-%m-%d'), wave, f'{order_dl[oid]:.0f}', order_bag[oid] or '', pre])
    with open(f'{OUT}/sim_lines.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f); w.writerow(['order_id', 'line_no', 'sku_id', 'qty', 'packaging_type'])
        for oid, ln, dt, sid, qty, pk in sorted(lines_out, key=lambda x: (x[0], int(x[1]))):
            if oid not in order_ts: continue
            if order_bag.get(oid) is None and oid not in pre_exc: continue
            w.writerow([oid, ln, sid, qty, pk])
    n_elig = sum(1 for o in all_oids if order_bag[o] is not None)
    print(f'sim input written: orders={len(all_oids)} eligible={n_elig} pre_exc={len(pre_exc)} lines={len(lines_out)} nobin_lines={len(line_nobin)} replicas={len(replicas)}')
    json.dump({'line_nobin': [f'{o}|{l}' for o, l in line_nobin]}, open(f'{OUT}/line_nobin.json', 'w'))

if __name__ == '__main__':
    main(g35='--g35' in sys.argv)
