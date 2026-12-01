# -*- coding: utf-8 -*-
"""R10/R11 — CAPEX·OPEX 계산 (기준정보 05_비용단가 기준).

검산(B0): 랙+빈 110,000×13만원=143.0 + 로봇 180×0.85=153.0 + 스테이션 10×8.3=83.0
         + 충전기 16×0.2=3.2  →  하드웨어 382.2억, SW·통합 12% 45.9억 → CAPEX 428.1억
"""
RACK_BINS = 143.0            # 억원 (랙+빈, 110,000 로케이션 고정)
P_ROBOT, P_RENT_M = 0.85, 0.025
P_STATION, P_CMES, P_BAGGER = 4.2, 2.6, 1.5
P_CHG, P_GRIP, P_SPLICE = 0.2, 0.45, 0.38
SW_RATE, MAINT_RATE = 0.12, 0.05
P_LABOR_D, P_LABOR_N = 1.5, 2.0
BAG_PRICE = {'S': 95, 'M': 130, 'L': 180}
B0_CHARGERS = ['C01', 'C03', 'C04', 'C06', 'C09', 'C11', 'C13', 'C14',
               'C17', 'C19', 'C20', 'C22', 'C24', 'C27', 'C28', 'C30']
B0_STATIONS = {'P02': 'S', 'P04': 'M', 'P06': 'S', 'P08': 'L', 'P10': 'S',
               'P12': 'M', 'P14': 'S', 'P16': 'L', 'P18': 'S', 'P20': 'M'}
CAPEX_LIMIT = 470.0


def calc_capex(cfg=None):
    cfg = cfg or {}
    nR = int(cfg.get('n_robots', 180) or 180)
    st = cfg.get('stations') or B0_STATIONS
    nSt = len(st)
    nCh = len(cfg.get('chargers') or B0_CHARGERS)
    hw = RACK_BINS + nR * P_ROBOT + nSt * (P_STATION + P_CMES + P_BAGGER) + nCh * P_CHG
    if cfg.get('gripper'): hw += nSt * P_GRIP
    if cfg.get('splicer'): hw += nSt * P_SPLICE
    sw = hw * SW_RATE
    capex = hw + sw
    maint = (hw - RACK_BINS) * MAINT_RATE
    labor = int(cfg.get('labor_day', 2) or 0) * P_LABOR_D + int(cfg.get('labor_night', 0) or 0) * P_LABOR_N
    return {'hw': round(hw, 1), 'sw': round(sw, 1), 'capex': round(capex, 1),
            'maint_y': round(maint, 1), 'labor_y': round(labor, 1),
            'opex_y': round(maint + labor, 1), 'limit': CAPEX_LIMIT,
            'ok': capex <= CAPEX_LIMIT}


def calc_bag_cost(bag_counts):
    """bag 소모비(억원/주간): {S:n, M:n, L:n}"""
    return round(sum(bag_counts.get(b, 0) * p for b, p in BAG_PRICE.items()) / 1e8, 3)
