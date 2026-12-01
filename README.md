# K-AFC 1호 무인풀필먼트센터 웹 시뮬레이터

인천대 동북아물류대학원 경진대회 — 카이버 K-AFC 1호 무인풀필먼트센터 도입 투자 판단용
DES(이산사건 시뮬레이션) 엔진 + 웹 시뮬레이터 (과제 필수 기능 F1~F7 전부 포함).

## 구성
| 폴더 | 내용 |
|---|---|
| `sim/` | DES 엔진(`engine.py`, 부록 A 규칙 R1~R11), 데이터 정제(`prep.py`), 검산 테스트(`test_a12.py`), 시나리오 프리셋(`alts/`) |
| `web/` | Flask 서버(`app.py`) + 단일 페이지 프론트(`static/index.html`, Three.js 3D 포함) |
| `docs/` | 분석 보고서, 진행 로그 |
| `out/`(일부) | 샘플 실행 결과(KPI 3종) — 서버 기동 직후 ⑤ KPI·⑥ 비교 탭이 바로 동작 |

## 실행 방법

### 1. 의존성 설치 (Python 3.10+)
```bash
pip install -r requirements.txt
```

### 2. 서버 기동
```bash
python3 web/app.py            # 기본 포트 8000
PORT=8080 python3 web/app.py  # 포트 충돌 시 (또는 --port 8080)
```
→ 브라우저에서 `http://localhost:8000` 열기.

서버는 기동 즉시 열리며, 저장소에 포함된 **샘플 KPI(S0·S2·ALT4)**로
⑤ KPI 대시보드 / ⑥ 시나리오 비교 / ⑦ 리포트 탭이 바로 표시됩니다.

### 3. (전체 기능) 원본 데이터 준비 → 시뮬레이션 실행
⑤⑥⑦ 외의 탭(① 데이터 검증, ② 구성설정 실행, ③ 실행, ④ 3D 애니메이션)은
대회 원본 데이터 23종이 필요합니다(공개 저장소에 미포함 — 대회 데이터 재배포 금지).

데이터를 `data/` 폴더에 넣은 뒤:
```bash
python3 sim/prep.py                                            # 데이터 정제 → out/
python3 sim/engine.py --scenario S0 --out out/run_S0           # 벤더 주장 파라미터
python3 sim/engine.py --scenario S2 --out out/run_S2           # 현실 파라미터
python3 sim/engine.py --scenario G35 --out out/run_G35         # 2028 물량 +35.2%
python3 sim/engine.py --scenario S2 --extra sim/alts/ALT4.json --out out/run_ALT4  # 최종안
```
각 실행 약 70초 (1주 연속, 5.6M 이벤트). 실행 후 웹 새로고침.

### 4. 검산 (모델 신뢰성 확인)
```bash
python3 sim/test_a12.py   # 부록 A.12 예제 타임라인 PASS, R3 40/40, R2 32/32
```

## 웹 탭 구성 (과제 필수 기능)
① 데이터 적재·검증(F1) — ② 구성·정책 설정(F2, CAPEX 실시간) — ③ 시뮬레이션 실행(F3)
— ④ 3D 레이아웃 애니메이션(F4, 로봇 180대·배속·시간 이동) — ⑤ KPI 대시보드(F5)
— ⑥ 시나리오 비교 + CAPEX/OPEX 자동계산(F6) — ⑦ 병목·리스크 리포트(F7)

## 주요 결과 (자체 DES 산출)
- 벤더 제안(S0) 피크일 정시율 99.13% → 현실 파라미터(S2) 93.98% (W4 93.08%) — 11/11 미보장
- 병목: 로봇 수가 아니라 R6 도킹 순서 규칙(선두-블로킹) — 로봇팔 공급대기 70.6%
- 최종안 ALT4(도킹완화+WIP8+스플라이서+그리퍼) 437.4억 ≤ 한도 470억, W4 97.22%
