# ewbot Plan 9: 전략 G(4시간봉 채널 돌파) ①②③ 코드와 ① 실행 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 전략 A와 끝난 전략들의 파일을 하나도 바꾸지 않고 `src/ewbot/gtrend/`에 전략 G의 규칙, 1시간봉 엔진, 데이터 가드, 횟수 점검(①), 워크포워드(②), 잠금과 홀드아웃 1회 실행(③)을 만들어 `ewbot gtrend count | walkforward | holdout lock | holdout run`으로 묶고, 마지막에 ①만 한 번 실행해 `reports/gtrend-count.json`을 남기고 사용자에게 보고한다.

**Architecture:** 순수 함수(`rules.py`)가 1시간봉에서 UTC 4시간봉, 신호 봉을 뺀 채널, Wilder ATR, 판단을 만든다. `engine.py`는 E의 엔진과 같은 순서로 1시간봉을 돌고, 롱에만 펀딩을 붙이며, 시작 자본·누적 낙폭 멈춤·시작 시각을 인자로 받는다. `config.py`·`rules.py`·`engine.py`는 ① 실행 뒤 동결되므로 ②와 ③의 상수와 엔진 기능까지 처음부터 들어 있고, ①의 보고서가 세 파일의 sha256을 기록한다. `data.py`는 2024년 이전 봉만 읽고(parquet 필터) 잠금의 유효성을 판정한다. `count.py`는 `entry_ts`만 읽는다. `research.py`는 후보마다 한 번 돌린 결과를 구간별로 잘라 고르고 이어 붙인다. `holdout.py`만 파일을 쓰고, 네트워크를 쓰고, `unlock_holdout_g`를 쓴다: 잠금 작성, G 전용 캐시 파일, 시도 기록 커밋, 1회 실행.

**Tech Stack:** Python 3.12(uv), 기존 의존성만(numpy, pandas, pyarrow의 parquet 필터, requests는 A의 `fetch_1h`를 통해서만), pytest. 새 의존성 없음.

**Spec:** `docs/superpowers/specs/2026-11-30-ewbot-plan9-strategy-g-design.md`

## Global Constraints

### 이 계획의 범위와 작업 방식

- 작업 위치: 브랜치 `docs/strategy-g`(`origin/master` `65e0dbf` 위, 명세 커밋 포함), 저장소 루트. 시작 전에 `git fetch origin`을 한다. 테스트 명령은 `uv run --group live pytest …`.
- **이 계획은 ①②③의 코드를 모두 만들지만 실행하는 단계는 ①뿐이다(Task 9). ②(`ewbot gtrend walkforward`)와 ③(`ewbot gtrend holdout lock`, `ewbot gtrend holdout run`)은 이 계획에서 실행하지 않는다.** 각각 사용자가 따로 승인한 뒤에만 실행한다. 테스트가 아닌 곳에서 이 명령들을 실제 캐시에 대해 돌리지 않는다.
- Task 1~8에서는 `ewbot gtrend count`도 실제 캐시(`data/cache`)에 대해 실행하지 않는다. ①은 Task 9에서 한 번만 실행한다.
- **테스트 원칙:** 테스트는 합성 데이터만 쓴다. `data/cache`를 읽는 테스트, 네트워크를 쓰는 테스트, 실제 `holdout-g.lock`을 쓰는 테스트는 없다. 2024년 이후 시각의 봉이 필요한 테스트는 시드를 고정한 무작위 경로(`tests/gtrend/helpers.py`의 `random_walk`)와 가짜 수집 함수를 쓴다. 엔진의 기댓값은 `helpers.py`의 경로에서 손으로 계산한 수이고, 가드마다 그 가드가 실제로 잡는지 보는 검사가 함께 있다.
- **고칠 수 있는 기존 파일은 `src/ewbot/cli.py`와 `README.md`, 그리고 명세의 9절(진행 기록)뿐이다.** 나머지는 새 파일이다.
- **금지어:** `gtrend/`는 `allow_holdout`, `include_holdout`, `unlock_2024`, `check_before_holdout`, `_map_tasks`, `_init_worker`를 어떤 형태로도(주석과 문서 문자열 포함) 쓰지 않는다. `unlock_holdout_g`는 `gtrend/holdout.py`에만 있다.
- A 지문은 `e0435223a3f9f1ef69c79b54541958f9634989b86728da02332f21d298bac5f1`로 유지된다.
- 커밋은 Task마다 한 번, 로컬에만 한다(푸시하지 않는다). 커밋 메시지는 실행하는 세션의 `Co-Authored-By` 줄로 끝낸다.
- **이 계획의 검증 범위:** 아래 코드 블록은 저장소 밖의 임시 사본(시장 데이터 없음)에서 이 문서만으로 다시 만들어 Task 순서대로 실행했고, 실패와 통과 수는 그 결과다. 규칙을 깨는 변이 36개는 모두 테스트에 잡혔다. 실제 캐시로는 어떤 것도 돌리지 않았고, `uv` 대신 저장소의 `.venv`로 pytest를 직접 실행했다.

### 명세 1절 "범위"의 변경 금지 (그대로)

- 변경 금지:
  - A의 지문 대상: `types.py`, `config.py`, `indicators.py`, `data/candles.py`, `waves/`, `strategy/`, `engine/`, `execution/`, `risk/`. 이 폴더에 새 파일을 더하는 것도 포함한다.
  - `paper/`, `live/`, `backtest/`, `stratb/`, `paperb/`, `aeth/`.
  - `holdout.lock`, `holdout-aeth.lock`, `paper.yml`, `ci.yml`, 기존 캐시 파일(`data/cache/`의 모든 파일).
  - 지금 돌아가는 A의 모의매매와 실거래 런타임은 건드리지 않고 재시작하지 않는다.
- 폴더 이름은 A의 `strategy/`(지문 대상)와 헷갈리지 않게 `gtrend/`로 한다. G의 파일은 `gtrend/`와 `tests/gtrend/`에만 둔다.

### 명세 2절 (그대로)

| 항목 | 값 |
|---|---|
| 자산 | BTC-USD 현물 시세로 시뮬레이션, 비용은 BIP 기준 |
| 판단 봉 | UTC 4시간봉. 1시간봉 4개를 묶고 00, 04, 08, 12, 16, 20시 UTC에 시작한다(A의 `aggregate_4h`). 1시간봉 4개가 모두 있는 묶음만 쓴다 |
| 진입 | 포지션이 없을 때, 4시간봉 종가 > 직전 N개 4시간봉의 최고가면 롱, 종가 < 직전 N개 4시간봉의 최저가면 숏. 다음 1시간봉 시가에 체결 |
| 청산 | 롱은 4시간봉 종가 < 직전 X개 4시간봉의 최저가, 숏은 4시간봉 종가 > 직전 X개 4시간봉의 최고가. 다음 1시간봉 시가에 체결 |
| 초기 손절 | 체결가에서 2 × ATR(4시간봉 20개). 이후 옮기지 않는다. 1시간봉으로 확인한다 |
| 반대 전환 | 청산 신호와 같은 종가가 반대쪽 N개 채널 돌파이면 청산과 같은 시가에 반대로 진입한다 |
| 후보 N | 20, 40, 55, 100개 (약 3.3일, 6.7일, 9.2일, 16.7일) |
| 청산 채널 X | N/2를 정수로 내림: 10, 20, 27, 50개 |
| 위험 | 거래당 자본의 2%, 최대 레버리지 3배, 계약 0.01 BTC, 정수 계약 |
| 금요일 휴장·블랙아웃 | A와 같음 |

세부 규칙:
- **채널:** 최고가는 4시간봉 고가의 최댓값, 최저가는 4시간봉 저가의 최솟값이다. 직전 N개(또는 X개)에는 신호가 나온 그 봉을 넣지 않는다. 비교는 모두 엄격한 부등호이고, 채널이 아직 없는 봉(앞의 봉이 모자람)에서는 신호가 없다.
- **ATR:** A의 Wilder 방식(`atr_series`)을 4시간봉에 길이 20으로 쓴다. 신호가 나온 봉까지 포함한 값이다.
- **손절가:** 진입 체결가(슬리피지를 반영한 값)에서 롱은 아래로, 숏은 위로 2 × ATR 떨어진 값이다. 청산 채널이 추적 손절 역할을 하므로 손절가는 옮기지 않는다.
- **계약 수:** A의 `size_contracts`를 그대로 쓴다. 체결 순간의 시가와 그 시점 자본으로 정한다. 1계약에 못 미치면 그 주문은 버린다.
- **포지션:** 한 번에 하나다. 손절된 뒤에는 새 진입 신호가 나와야 다시 들어간다.
- **고정값:** 위험 2%, 레버리지 3배, ATR 길이 20, ATR 배수 2, 청산 채널 N/2는 그리드에 넣지 않는다. 그리드는 N 하나다.
- **합성 봉:** 빠진 시간은 A의 `fill_gaps`로 채우고(이전 종가의 평평한 봉) 4시간봉에 포함한다. `clip_wicks`는 쓰지 않는다.
- **롱과 숏:** 같은 N, 같은 규칙이다. 방향에 따라 다른 값은 펀딩뿐이다.

#### 1시간봉 한 개 안의 처리 순서 (E의 엔진과 같음)
0. **휴장**(금요일 17:00~18:00 뉴욕 시각에 걸치는 봉): 아무것도 체결하지 않는다. 휴장 중 손절가를 지나갔으면 다음에 열리는 봉의 시가에 손절한다.
1. **시가 체결:** 대기 중인 청산을 시가에 체결하고, 이어서 대기 중인 진입을 같은 시가에 체결한다. 진입은 블랙아웃(금요일 16:00~18:00 뉴욕 시각에 걸치는 봉) 동안 체결하지 않고 블랙아웃이 끝난 첫 봉의 시가까지 기다린다. 청산은 블랙아웃 중에도 체결한다. 기다리는 주문은 다시 확인하지 않고 그대로 체결한다. 손절가와 계약 수는 이때 정한다.
2. **갭:** 시가가 손절가와 같거나 손절가를 넘어 있으면 시가에 손절한다.
3. **봉 안:** 봉의 범위가 손절가에 닿으면 손절가에 손절한다. 진입한 봉에서도 확인한다.
4. **펀딩:** 봉이 끝날 때 열려 있는 포지션에 한 시간치를 붙인다(기준 가격은 종가). 휴장 중에도 붙인다.
5. **판단:** 4시간봉의 마지막 1시간봉이면, 손절 처리 뒤에 판단한다. 한 봉에서 손절과 신호가 겹치면 손절이 먼저다. 대기 중인 청산이나 진입이 있으면 판단하지 않는다.
6. **마지막 봉:** 열려 있는 포지션은 종가에 닫는다. 마지막 봉에서는 판단하지 않는다.
7. 봉마다 자산 값 하나를 종가 기준으로 기록한다.

모든 체결 가격에는 슬리피지를 불리한 쪽으로 붙인다.

#### 비용
| 항목 | 기본 | 1.5배 (③의 4번 기준) |
|---|---|---|
| 수수료 (한쪽, 거래 금액 대비) | 0.114% | 0.171% |
| 슬리피지 (한쪽) | 0.05% | 0.075% |
| 롱 펀딩 | 연 10%를 시간당으로 낸다 | 같음 |
| 숏 펀딩 | 0 (내지도 받지도 않는다) | 같음 |

- 수수료 0.114%는 2026-11-06 실거래 시험 거래의 실측값이다(1계약 한쪽 0.869달러, 거래 금액 759달러). E가 쓴 `CostParams` 기본값 0.05%는 쓰지 않는다.
- 계약당 최소 수수료는 적용하지 않는다(A와 같음).
- A의 비용 모델은 숏이 펀딩을 받는다. G는 하락을 숏으로 따라가는 전략이라 이 가정이 성적을 부풀릴 수 있어 0으로 둔다. `CostParams`는 바꾸지 않고 `gtrend/engine.py`에서 처리한다.
- 1.5배는 전략 B의 방식(`scale_costs`)대로 수수료와 슬리피지에만 곱하고 펀딩은 그대로 둔다.
- 비교 대상인 매수 후 보유는 A의 `buy_hold`(현물, 펀딩 없음)에 같은 수수료와 슬리피지를 넣어 계산한다.

#### 시작 자본과 손실 한도
| 단계 | 시작 자본 | 손실 한도 |
|---|---|---|
| ① 횟수 점검 | `1e60` (F의 방식) | 끔 |
| ② 워크포워드 | 10,000달러 | 끔 (A의 워크포워드와 같음) |
| ③ 홀드아웃 | 10,000달러 | 누적 낙폭 30%에서 멈춤. 하루 손실 한도와 연속 손실 정지는 끔 |

- ①의 큰 자본은 자본이 줄어 0계약이 되는 일을 없애, 횟수가 손익에 좌우되지 않게 하려는 것이다.
- ③의 멈춤: 1시간봉 종가 기준 자산이 그때까지의 최고 자산보다 30% 이상 낮아지면, 다음에 체결할 수 있는 시가에 포지션을 닫고 끝까지 진입하지 않는다.

### 명세 3절의 규칙 (그대로)

- 모듈은 A의 `aggregate_4h`, `fill_gaps`, `to_bars`, `futures_closed`, `entry_blackout`, `atr_series`, `fee`, `slip`, `size_contracts`, `compute_metrics`, `folds`, `buy_hold`를 import만 한다. 파동과 전략 코드는 쓰지 않는다.
- 명령에는 규칙, 후보, 구간, 합격선을 바꾸는 옵션을 두지 않는다. 모두 `config.py`의 상수다.
- 정적 가드: `allow_holdout`, `include_holdout`, `unlock_2024`, `check_before_holdout`, `_map_tasks`, `_init_worker`를 쓰지 않는다. 2024 이후를 여는 키워드는 G만의 `unlock_holdout_g`이고 `gtrend/holdout.py`에서만 쓴다. 새 워크플로는 만들지 않는다.
- ②와 ③에 쓰는 상수(구간, 학습 창 최소 건수, 합격선, 1.5배 비용)와 엔진 기능(시작 자본 인자, 누적 낙폭 30% 멈춤)도 ① 전에 `config.py`와 `engine.py`에 넣고 테스트한다.
- **①을 실행한 뒤에는 `config.py`, `rules.py`, `engine.py`를 바꾸지 않는다.** ①의 보고서에 세 파일의 해시를 적고, ②와 ③은 해시가 같을 때만 실행한다. 버그를 찾으면 고치지 않고 사용자에게 보고하며, 어떻게 할지는 사용자가 정한다.

### 명세 4절 (그대로)

- 2024년 이전: 캐시 `data/cache/BTC-USD_1h.parquet`는 A의 파일이고 2024 이후 봉이 들어 있을 수 있다. G는 이 파일을 고치지 않고, 읽을 때 `2017-01-01 00:00 UTC ≤ ts < 2024-01-01 00:00 UTC`로 거른다(parquet 필터). 잠금 전에는 2024 이후 봉을 메모리에 올리지 않는다.
- 확인: 가격을 읽기 전에 `ts` 열만 읽어 확인한다. 구간이 2017-01-01 00:00부터 2023-12-31 23:00 UTC까지 덮여야 하고, 빠진 시간이 300시간 이하여야 한다(E와 같은 한도, 전체 61,344시간). 어기면 실행을 거부한다.
- 2017-01-01 이전 봉은 쓰지 않는다. 처음 N개 4시간봉은 채널이 없어 신호가 없다.
- 2024년 이후: 잠금을 커밋한 뒤에만 받는다. A의 캐시를 건드리지 않도록 G 전용 파일 `data/cache/BTC-USD_1h_g.parquet`(git 제외)에 `2024-01-01 00:00 UTC ≤ ts ≤ last_bar_ts`의 봉만 저장한다(D 명세의 방식).
- ③의 준비 기간: 채널과 ATR은 2023-10-01 00:00 UTC부터 계산한다(4시간봉 552개. 가장 긴 채널 100개와 ATR의 초기값 영향이 사라지기에 충분하다). 이 구간의 봉은 A의 캐시에서 위 필터로 읽는다.

### 명세 5절 (그대로)

- 떨어지면 G는 영구히 끝난다. 재시도와 다른 변형은 없다.
- 각 단계는 한 번만 실행한다. 결과를 사용자에게 보고하고, 다음 단계는 사용자가 승인한 뒤에 한다.
- 합격선, 후보, 규칙은 결과를 본 뒤 바꾸지 않는다.

#### 5.1 ① 횟수 점검 (2017-01-01 ~ 2023-12-31, 84개월)
- 입력: 4절의 2024년 이전 1시간봉, 후보 4개, 시작 자본 `1e60`, 손실 한도 끔, 기본 비용.
- 방법: 후보마다 엔진으로 한 번 시뮬레이션해 **체결된 진입**을 진입 시각 기준으로 센다. 한 번에 한 포지션이고 손절과 전환이 경로에 달려 있어서 신호 수만 세면 틀린다.
- 출력: 후보별 진입 건수, 월평균 건수, 연도별 건수, 캐시의 행 수와 빠진 시간, `config.py`·`rules.py`·`engine.py`의 해시, 판정. `reports/gtrend-count.json`에 저장한다.
- 계산하지도 출력하지도 않는 것: 수익, R, 승률, 자산 곡선, 청산 사유. `count.py`는 성과 모듈을 import하지 않고, 작업자는 건수만 반환한다. 테스트로 막는다.
- 합격선: 후보 4개의 진입 건수 **중앙값 ≥ 84건**(월평균 1.0건)이면 통과한다. 미달이면 끝낸다. 예비안은 없다.
- 후보 정리: 통과하더라도 **84건에 못 미친 후보는 ②에서 뺀다.** 성과가 아니라 건수만 보고 정한다. 중앙값이 84건 이상이면 후보는 2개 이상 남는다.

#### 5.2 ② 워크포워드 (2017-01-01 ~ 2023-12-31)
- 입력: ①과 같은 봉, ①에서 남은 후보, 시작 자본 10,000달러, 손실 한도 끔, 기본 비용.
- 실행: 후보마다 전체 구간을 **한 번** 이어서 시뮬레이션하고, 구간별 값은 그 결과를 잘라서 구한다(A의 `run_grid` 방식).
- 구간: A의 `folds()`. 학습 24개월, 확인 6개월, 6개월씩 이동, 첫 확인 구간 2019-01-01, 확인 구간 10개(2019 상반기 ~ 2023 하반기).
- 선택 (A의 `pick_plateau`와 같은 규칙을 N 축 하나에 적용한다):
  - 학습 창에서 진입이 **12건 이상**이고 Calmar가 유한한 후보를 유효하다고 한다. E는 6건이었지만 G는 빈도가 높아 A의 12건을 쓴다.
  - 이웃은 ①에서 남은 후보를 N 순서로 놓았을 때 바로 옆 후보다. 유효한 이웃이 하나 이상 있는 유효한 후보만 고를 수 있다.
  - 점수는 자신과 유효한 이웃의 Calmar 평균이다. 점수가 가장 높은 후보를 고른다. 같으면 자신의 Calmar가 높은 쪽, 그래도 같으면 N이 작은 쪽이다.
  - 고를 수 있는 후보가 없는 구간은 포지션 없이 평평하게 둔다.
- 판정 대상: 구간마다 고른 후보의 확인 구간 시간당 수익률을 이어 붙인 표본 외 곡선(2019-01-01 ~ 2023-12-31). 지표는 A의 `compute_metrics`로 계산한다. 최종 후보는 마지막으로 무언가를 고른 구간의 후보다.
- 비교 대상: 같은 구간(2019-01-01 ~ 2023-12-31)의 매수 후 보유(`buy_hold`, 같은 수수료와 슬리피지).
- 진행 조건 (모두 충족, E와 같음):
  1. 표본 외 수익 > 0
  2. 표본 외 최대 낙폭 ≤ 30%
  3. 표본 외 샤프 > 매수 후 보유의 샤프
  4. 표본 외 Calmar > 매수 후 보유의 Calmar
  5. 최종 후보가 마지막 구간(2023 하반기)에서 뽑힘
- 출력: 구간별로 고른 후보와 표본 외 지표, 이어 붙인 곡선의 지표, 매수 후 보유의 지표, 최종 후보, 판정. 참고로 롱과 숏을 나눈 건수와 손익, 0계약으로 버린 주문 수를 적는다(판정에 쓰지 않는다). `reports/gtrend-walkforward.json`에 저장한다.
- 읽지 않는 것: 2024 이후 봉.

#### 5.3 ③ 잠금과 홀드아웃 1회
**잠금**
- `holdout-g.lock`은 2024 이후 봉을 읽기 전에 ②의 보고서에서만 만든다.
- 담는 것: 최종 후보 N, 전체 설정(규칙의 고정값, 위험, 기본 비용과 1.5배 비용, 손실 한도), `gtrend/` 코드 해시, import하는 A 모듈의 해시, 2024년 이전 봉의 해시, ①과 ②의 보고서 해시, 시작일, 준비 기간 시작점, `last_bar_ts`, 합격 기준 6번의 시각(2026-09-21 00:00 UTC), 합격 기준, 다이제스트.
- `last_bar_ts`는 잠금을 만드는 시각에 이미 끝난 마지막 1시간봉의 시작 시각이다. 시계로 정하고 데이터를 읽지 않는다. 2026-11-21 23:00 UTC보다 앞이면 잠금을 거부한다.
- 작업 트리가 깨끗해야 하고, 잠금을 커밋한다.

**실행**
- **사용자 승인 후 1회만** 실행한다.
- 순서: 2024 이후 봉을 G 전용 파일에 받는다 → 받은 봉의 해시와 빠진 시간을 시도 기록으로 잠금 파일에 적고 커밋한다 → 실행한다 → 결과를 `first_run`에 적고 바로 커밋한다.
- 받은 봉에서 빠진 시간이 125시간(①의 한도와 같은 비율)을 넘으면 실행하지 않고 사용자에게 보고한다.
- 시도 기록이 있는 잠금으로는 다시 실행하지 않는다. 기술적 오류로 결과 값이 하나도 나오지 않은 경우에만 사용자에게 보고하고 사용자 승인으로 다시 실행한다.
- 구간: 2024-01-01 00:00 UTC ~ `last_bar_ts`. 포지션 없이 10,000달러로 시작하고, 첫 판단은 2024-01-01 00:00에 시작하는 4시간봉의 종가에서 한다. 잠근 후보 하나만 돌린다. 기본 비용으로 한 번, 1.5배 비용으로 한 번이다. 두 실행 모두 누적 낙폭 30%에서 멈추는 손실 한도를 켠다(2절).
- 합격 기준 (모두 충족):
  1. 수익 > 0
  2. 최대 낙폭 ≤ 30%
  3. 샤프 > 같은 구간 매수 후 보유의 샤프
  4. Calmar > 같은 구간 매수 후 보유의 Calmar
  5. 비용 1.5배에서 수익 > 0
  6. 기본 비용 실행에서 **2026-09-21 00:00 UTC의 자산 > 10,000달러** (2026-09-20 23:00 UTC 봉의 종가 기준 자산 값)
- 1~4번과 6번은 기본 비용 실행으로 판정한다. 거래 수 기준은 두지 않고 기록만 한다.
- 참고 기록 (판정에 쓰지 않는다): 2026-09-21 00:00 ~ 2026-11-22 00:00 UTC 구간의 전략 수익과 방향별 진입 건수, 같은 구간의 가격 변화, 전체 구간의 롱·숏별 건수와 손익, 연도별 건수, 낸 수수료와 펀딩.
- 계산하지 않는 것: 다른 후보, 다른 설정, 다른 구간의 2024 이후 성적. 결과를 본 뒤 다시 돌리거나 값을 고치지 않는다.

## 명세의 모호점과 이 계획의 해석

규칙, 후보, 합격선은 바꾸지 않았다. 명세가 정하지 않았거나 코드로 옮길 때 정해야 했던 곳이다.

1. **명세의 import 목록에 없는 A 함수 둘.** 롱 펀딩은 A의 `execution.costs.funding_per_hour`(E의 엔진이 쓰던 함수)로 계산하고 숏에는 부르지 않는다. 2024년 이후 봉은 A의 `data.coinbase_history.fetch_1h`로 받는다. 둘 다 import만 한다.
2. **모듈의 경계.** `data.py`는 2024년 이전 봉 읽기와 잠금의 유효성 판정만 한다. 2024년 이후 봉을 받고 읽는 함수는 `holdout.py`에 둔다. 명세가 `unlock_holdout_g`를 `holdout.py`에서만 쓴다고 했기 때문이다. 그래서 파일을 쓰는 곳, 네트워크를 쓰는 곳, 그 키워드를 쓰는 곳이 모두 `holdout.py` 하나다(격리 테스트가 확인한다).
3. **③의 커밋은 명령이 직접 한다.** 명세의 순서는 "시도 기록을 잠금 파일에 적고 커밋한다 → 실행한다 → 결과를 적고 바로 커밋한다"이고 명령은 `holdout run` 하나다. 그래서 `run_holdout`이 잠금 파일만 담은 커밋을 두 번 만든다(`git add -- holdout-g.lock`, `git commit -- holdout-g.lock`). 잠금 자체의 커밋은 A-ETH처럼 사용자가 한다.
4. **"한 번만 실행"을 지키는 장치.** 세 단계 명령 모두 `--confirm`이 있어야 실행되고, ①과 ②는 보고서 파일이 이미 있거나 git 이력에 한 번이라도 올라간 적이 있으면(지웠어도) 계산 전에 거부한다. 보고서 경로는 `--out` 없이 저장소 루트의 `reports/gtrend-count.json`, `reports/gtrend-walkforward.json`으로 고정이라, 다른 경로에 다시 실행한 보고서를 남길 수 없다. ②·잠금·③은 입력 보고서가 git HEAD에 커밋돼 있고 바이트까지 같을 때만 받는다. 커밋되지 않았거나 고쳐진 보고서는 계산·fetch 전에 거부한다. ③은 잠금의 `attempts`와 `first_run`으로 막는다. 기술적 오류 뒤의 재실행(명세 5.3)은 `--retry-after-technical-failure`이고, 결과가 없고 같은 봉(해시)일 때만 된다.
5. **①의 보고서에 더한 값.** 명세의 출력에 더해 2024년 이전 봉의 sha256(`data.sha256`), 횟수 점검의 시작 자본(`capital`), ②로 가는 후보(`stage2_candidates`)를 적는다. ②와 ③은 이 봉 해시와 세 파일의 해시가 같을 때만 실행한다. 보고서 키에는 성과 단어가 없다(테스트).
6. **보고서를 git에 올린다.** `reports/`는 `.gitignore`에 있지만 ②와 잠금이 ①의 보고서를 바이트 단위(sha256)로 묶으므로, Task 9에서 `git add -f reports/gtrend-count.json`으로 커밋한다. 파일을 잃으면 ②를 실행할 수 없기 때문이다.
7. **`Trade.r_multiple`.** A의 `compute_metrics`가 읽으므로 거래 기록에 더했다. 값은 `pnl / (|진입가 − 손절가| × BTC 수량)`이고 판정에 쓰이지 않는다.
8. **손실 한도의 계산.** 1시간봉마다 종가 기준 자산을 기록한 뒤 `최고 자산 − 자산 ≥ 0.30 × 최고 자산`이면 멈춘다(최고 자산은 시작 자본에서 출발). 대기 중인 진입은 버리고, 포지션은 다음에 체결할 수 있는 시가에 `HALT` 사유로 닫는다. 마지막 봉에서는 판정하지 않는다(그 봉에서 이미 닫힌다).
9. **`start_ts`.** ③에서 채널과 ATR은 2023-10-01부터의 봉으로 계산하지만 시뮬레이션은 2024-01-01 00:00의 봉에서 포지션 없이 시작한다. 그 전 봉의 신호는 넘어오지 않는다(명세: 첫 판단은 2024-01-01 00:00에 시작하는 4시간봉의 종가).
10. **②의 선택과 이어 붙이기는 `research.py`에 다시 썼다.** A의 `pick_plateau`와 `evaluate_folds`는 A의 3축 그리드에 묶여 있어 import할 수 없다. 규칙은 명세 5.2 그대로이고, 동점 비교는 A처럼 유효숫자 12자리로 한다. `folds`, `compute_metrics`, `buy_hold`는 import한다.
11. **②는 일꾼 없이 순서대로 돈다.** 합성 61,344시간에서 후보 하나가 약 0.2초다.
12. **③의 마지막 시간이 비어 있을 때.** 받은 봉이 `last_bar_ts`보다 일찍 끝나면 마지막 시각에 이전 종가의 평평한 봉을 하나 더한다(다른 빠진 시간과 같은 처리). 빠진 시간으로 센다.
13. **잠금의 "import하는 A 모듈의 해시".** `gtrend/`가 직접 import하는 A 모듈 10개의 sha256이다(`holdout.A_MODULES`, 격리 테스트가 실제 import와 같은지 확인한다). 잠금 뒤에 이 모듈이나 `gtrend/`의 파일이 바뀌면 ③은 거부한다.
14. **③의 매수 후 보유.** 빠진 시간을 채운 봉으로 A의 `buy_hold`를 `[2024-01-01, last_bar_ts + 1시간)`에 돌린다. 비용은 G의 수수료와 슬리피지다.
15. **E와의 동등성 테스트.** E의 코드는 master에 없으므로, 테스트가 E의 `rules.py`와 `config.py`를 git 커밋 `1ef956f`에서 읽어 메모리에서만 실행한다. 그 커밋이 없는 복제본(CI의 얕은 체크아웃)에서는 건너뛴다.
16. **격리 테스트의 기준 커밋.** 로컬 `master`가 `origin/master`보다 뒤처져 있으면 master의 새 커밋이 이 브랜치의 변경으로 보인다. 그래서 `origin/master`와 `master` 중 HEAD에 더 가까운 merge-base를 쓴다.
17. **경로 옵션.** `--cache-dir`, `--count-report`, `--walkforward-report`, `--workers`가 있다(`--out`은 없다: ①②의 보고서 경로는 고정이다). 규칙, 후보, 구간, 합격선, 잠금 경로를 바꾸는 옵션은 없다(테스트).
18. **비용 표의 기준 번호.** 명세 2절 비용 표의 머리글은 1.5배 비용을 "③의 4번 기준"이라고 적었지만, 명세 5.3의 합격 기준 목록에서 "비용 1.5배에서 수익 > 0"은 5번이다(4번은 Calmar). 이 계획과 코드는 5.3의 번호를 따른다(`c5_return_gt_0_costs_x1_5`). 값과 규칙은 같다. 명세의 머리글은 ① 실행 전에 사용자 확인을 받아 고치는 것이 좋다.

## 명세 6절 대응표

| 명세 6절 | 테스트 |
|---|---|
| 4시간봉 묶기 | `test_rules.py`의 4h bars 묶음, `test_engine.py::test_there_is_no_signal_before_the_4h_bar_is_complete`, `test_a_filled_last_hour_counts_in_the_4h_bar` |
| 채널: 신호 봉 미포함, 손으로 계산한 신호와 체결 | `test_rules.py::test_a_channel_holds_the_bars_before_the_bar_not_the_bar_itself`, `test_engine.py`의 진입·청산·전환 경로 |
| 손절: 고정, 갭, 손절 우선, 휴장 | `test_the_stop_never_moves`, `test_an_open_beyond_the_stop_fills_at_the_open_with_slippage`, `test_the_stop_wins_when_it_shares_a_bar_with_the_signal`, `test_a_stop_crossed_in_the_halt_fills_at_the_next_tradable_open` |
| 블랙아웃 | `test_on_the_real_calendar_a_summer_friday_entry_waits_for_the_end_of_the_blackout`, `test_a_blackout_delays_the_entry_of_a_flip_but_not_its_exit`, `test_a_waiting_entry_is_not_decided_again_and_fills_as_ordered` |
| 비용 | `test_rules.py::test_the_fixed_values_of_the_rules_and_the_costs`, `test_long_funding_is_an_hourly_amount_on_the_close`, `test_a_short_pays_and_receives_no_funding`, `test_a_whole_long_trade_with_g_s_costs`, `test_a_whole_short_trade_with_g_s_costs_stopped_out` |
| E와의 동등성 | `test_rules.py::test_the_same_bars_give_strategy_e_s_channels_atr_and_decisions` |
| `1e60`에서 0계약 없음 | `test_engine.py::test_the_count_s_capital_never_sizes_to_zero`, `test_count.py::test_the_worker_returns_counts_by_year_reads_entry_times_only_and_runs_on_the_count_s_capital` |
| 2024 가드 | `test_data.py`의 2024 guard 묶음과 lock validity 묶음, `test_holdout.py::test_nothing_is_fetched_or_read_without_a_valid_committed_lock`, `test_reading_the_bars_from_2024_on_needs_the_keyword` |
| 격리 | `test_isolation.py`, Task 8의 확인 명령과 전체 실행 |
| `count.py`: 성과 값 없음, 캐시 거부, 작업자 실패 | `test_count.py`의 "no performance value" 묶음, `test_a_failed_worker_raises_and_is_never_counted_as_zero_entries`, `test_data.py`의 coverage 묶음, `test_cli_gtrend.py::test_a_short_cache_is_refused_and_writes_nothing` |
| ②와 ③ | `test_research.py`(선택 규칙, 이어 붙이기, 진행 조건, 해시 거부), `test_holdout.py`(잠금, 전용 캐시, 시도 기록, 재실행 거부, 합격 기준 6개) |
| 손실 한도(명세 2절) | `test_engine.py`의 loss limit 묶음 |

## File Structure

| 파일 | 책임 |
|---|---|
| `src/ewbot/gtrend/__init__.py` | 패키지 설명 한 줄 |
| `src/ewbot/gtrend/config.py` | 모든 고정값(①②③). ① 뒤 동결 |
| `src/ewbot/gtrend/rules.py` | 4시간봉, 채널, ATR, 판단. ① 뒤 동결 |
| `src/ewbot/gtrend/engine.py` | 1시간봉 시뮬레이션. ① 뒤 동결 |
| `src/ewbot/gtrend/data.py` | 2024년 이전 봉 읽기, 봉 해시, 잠금 유효성 |
| `src/ewbot/gtrend/count.py` | ① 횟수와 보고서, 세 파일의 해시 |
| `src/ewbot/gtrend/research.py` | ② 워크포워드와 보고서, 동결 확인 |
| `src/ewbot/gtrend/holdout.py` | ③ 잠금, G 전용 캐시, 1회 실행 |
| `src/ewbot/cli.py` (수정) | `ewbot gtrend …` 네 명령 |
| `tests/gtrend/helpers.py` | 손으로 만든 4시간봉 경로, 합성 경로 |
| `tests/gtrend/test_*.py` | 모듈마다 하나, 그리고 `test_cli_gtrend.py`, `test_isolation.py` |
| `README.md` (수정) | Layout 한 줄, Task 9에서 전략 표 |

## Tasks

### Task 1: 고정값과 순수 규칙

**Files:**
- Create: `src/ewbot/gtrend/__init__.py`, `src/ewbot/gtrend/config.py`, `src/ewbot/gtrend/rules.py`
- Create: `tests/gtrend/__init__.py`(빈 파일), `tests/gtrend/helpers.py`, `tests/gtrend/test_rules.py`

**Interfaces:**
- Consumes:
  - `ewbot.config.CostParams(fee_rate, fee_min_per_contract, apply_min_fee, slippage, funding_apr_long, contract_size)`, `ewbot.config.RiskProfile(name: str, risk_pct: float, max_leverage: float)`
  - `ewbot.data.candles.aggregate_4h(df1h: pd.DataFrame) -> pd.DataFrame` (열 `ts, open, high, low, close, volume, synthetic`, `ts`는 묶음의 시작)
  - `ewbot.indicators.atr_series(high, low, close, n: int = 14) -> np.ndarray`
  - `ewbot.types.H1 = 3600`, `ewbot.types.H4 = 14400`
- Produces:
  - `ewbot.gtrend.config`: `BAR`, `CANDIDATES = (20, 40, 55, 100)`, `ATR_BARS = 20`, `ATR_STOP_MULT = 2.0`, `RISK`, `COSTS`, `COST_MULT = 1.5`, `scaled_costs(mult: float) -> CostParams`, `INITIAL_EQUITY = 10_000.0`, `COUNT_EQUITY = 1e60`, `MAX_DD = 0.30`, `START_TS`, `END_TS`, `MONTHS = 84`, `GATE_MEDIAN_ENTRIES = 84`, `MAX_MISSING_HOURS = 300`, `MIN_TRAIN_TRADES = 12`, `WF_OOS_START`, `WF_OOS_END`, `HOLDOUT_START`, `REPLAY_ANCHOR`, `SPLIT_TS`, `WINDOW_END_TS`, `MIN_LAST_BAR_TS`, `HOLDOUT_MAX_MISSING_HOURS = 125`, `exit_bars(n: int) -> int`
  - `ewbot.gtrend.rules`: `Levels(close, upper, lower, exit_upper, exit_lower, atr)`, `bars_4h(df1h) -> pd.DataFrame`, `channel_high(high: np.ndarray, bars: int) -> np.ndarray`, `channel_low(low, bars)`, `atr_4h(d4: pd.DataFrame) -> np.ndarray`, `levels(df1h: pd.DataFrame, n: int) -> dict[int, Levels]`(키는 4시간봉의 마지막 1시간봉 `ts`), `decide(direction: int, lv: Levels) -> tuple[bool, int]`
  - `tests.gtrend.helpers`: `T0`, `H`, `B`, `FREE`, `FUNDING_ONLY`, `NO_FUNDING`, `at(i, hour=0)`, `bar4(i, o, hi, lo, c, *, low_hour=2, high_hour=1)`, `quiet(i, p)`, `flat(i, p)`, `with_hour(rows, k, o, hi, lo, c)`, `frame(*bars)`, `base()`, `long_setup()`, `short_setup()`, `flip_path()`

- [ ] **Step 1: 테스트와 도우미를 쓴다**

`tests/gtrend/__init__.py`는 빈 파일로 만든다.

**`tests/gtrend/helpers.py`**

```python
"""Hand-built hourly paths for strategy G's tests. Every expected number in the tests is computed by hand from these.

A "bar" here is one UTC 4h bar = 4 hourly rows. Bar i starts at T0 + i x 4h."""

from __future__ import annotations

import dataclasses

import pandas as pd

from ewbot.config import CostParams
from ewbot.gtrend.config import COSTS

T0 = 1_483_228_800  # 2017-01-01 00:00 UTC, a Sunday; bar 161 is Friday 2017-01-27 20:00-24:00 UTC
H = 3600
B = 14_400
FREE = CostParams(fee_rate=0.0, slippage=0.0, funding_apr_long=0.0)
FUNDING_ONLY = CostParams(fee_rate=0.0, slippage=0.0, funding_apr_long=0.10)
NO_FUNDING = dataclasses.replace(COSTS, funding_apr_long=0.0)  # G's fee 0.114% and slippage 0.05%


def at(i: int, hour: int = 0) -> int:
    """The open time of hour ``hour`` (0-3) of 4h bar i."""
    return T0 + i * B + hour * H


def bar4(i: int, o: float, hi: float, lo: float, c: float, *, low_hour: int = 2, high_hour: int = 1) -> list[dict]:
    """4h bar i's 4 hourly rows: flat at o, the bar's high in high_hour, its low in low_hour, the close in the last hour."""
    rows = []
    for k in range(4):
        close = c if k == 3 else o
        rows.append({
            "ts": at(i, k),
            "open": o,
            "high": max(o, close, hi if k == high_hour else o),
            "low": min(o, close, lo if k == low_hour else o),
            "close": close,
            "volume": 1.0,
        })
    return rows


def quiet(i: int, p: float) -> list[dict]:
    """A bar at p with high p + 5 and low p - 5: a true range of 10 while the previous close is within 5 of p."""
    return bar4(i, p, p + 5.0, p - 5.0, p)


def flat(i: int, p: float) -> list[dict]:
    """A bar that never leaves p."""
    return bar4(i, p, p, p, p)


def with_hour(rows: list[dict], k: int, o: float, hi: float, lo: float, c: float) -> list[dict]:
    out = [dict(r) for r in rows]
    out[k].update(open=o, high=hi, low=lo, close=c)
    return out


def frame(*bars: list[dict]) -> pd.DataFrame:
    return pd.DataFrame([r for b in bars for r in b]).astype({"ts": "int64"})


def base() -> list[list[dict]]:
    """Bars 0-19 at 100: the 20-bar channel is 105 / 95 and the 20-bar ATR is exactly 10."""
    return [quiet(i, 100.0) for i in range(20)]


def long_setup() -> list[list[dict]]:
    """base + bar 20 closing at 109 with a high of 110: long signal (109 > 105), and only because bar 20 is not in its own
    channel. True range 10 (110 - 100), so ATR stays 10. The entry fills at bar 21's open."""
    return [*base(), bar4(20, 100.0, 110.0, 100.0, 109.0)]


def short_setup() -> list[list[dict]]:
    """base + bar 20 closing at 91 with a low of 90: short signal (91 < 95). True range 10, so ATR stays 10."""
    return [*base(), bar4(20, 100.0, 100.0, 90.0, 91.0)]


def flip_path() -> pd.DataFrame:
    """Long from bar 21 at 110 (stop 90), then a close at 91 on bar 25, below both channels (95): flip at bar 26's open, 92.
    Without costs: 1000 contracts long, -180; 915 contracts short, closed at the end at 92. Two entries for N = 20."""
    return frame(*long_setup(), *[quiet(i, 110.0) for i in range(21, 25)], bar4(25, 110.0, 115.0, 90.5, 91.0), quiet(26, 92.0))
```

**`tests/gtrend/test_rules.py`**

```python
from __future__ import annotations

import math

import numpy as np
import pytest

from ewbot.backtest.runner import utc_ts
from ewbot.backtest.walkforward import HOLDOUT_START
from ewbot.config import BotConfig
from ewbot.data.candles import fill_gaps
from ewbot.gtrend import config
from ewbot.gtrend.rules import Levels, atr_4h, bars_4h, channel_high, channel_low, decide, levels
from ewbot.types import H1, H4
from tests.gtrend.helpers import B, H, T0, at, bar4, base, frame, long_setup, quiet

NAN = float("nan")


def test_the_fixed_values_of_the_rules_and_the_costs():
    assert config.BAR == H4 == B == 4 * H1
    assert config.CANDIDATES == (20, 40, 55, 100)
    assert [config.exit_bars(n) for n in config.CANDIDATES] == [10, 20, 27, 50]
    assert (config.ATR_BARS, config.ATR_STOP_MULT) == (20, 2.0)
    assert (config.RISK.risk_pct, config.RISK.max_leverage) == (0.02, 3.0)
    assert (config.COSTS.fee_rate, config.COSTS.slippage, config.COSTS.funding_apr_long) == (0.00114, 0.0005, 0.10)
    assert (config.COSTS.contract_size, config.COSTS.apply_min_fee) == (0.01, False)
    dear = config.scaled_costs(config.COST_MULT)
    assert config.COST_MULT == 1.5
    assert (dear.fee_rate, dear.slippage) == (pytest.approx(0.00171), pytest.approx(0.00075))
    assert (dear.funding_apr_long, dear.contract_size, dear.apply_min_fee) == (0.10, 0.01, False)  # funding is not scaled


def test_the_fixed_values_of_the_stages():
    assert config.INITIAL_EQUITY == BotConfig().initial_equity == 10_000.0
    assert config.COUNT_EQUITY == 1e60 and config.MAX_DD == 0.30
    assert config.START_TS == utc_ts("2017-01-01") == T0
    assert config.END_TS == utc_ts("2024-01-01") == HOLDOUT_START == config.HOLDOUT_START
    assert (config.MONTHS, config.GATE_MEDIAN_ENTRIES, config.MAX_MISSING_HOURS) == (84, 84, 300)
    assert config.MIN_TRAIN_TRADES == 12
    assert (config.WF_OOS_START, config.WF_OOS_END) == ("2019-01-01", "2024-01-01")
    assert config.REPLAY_ANCHOR == utc_ts("2023-10-01")
    assert (config.END_TS - config.REPLAY_ANCHOR) // H4 == 552
    assert config.SPLIT_TS == utc_ts("2026-09-21")
    assert config.WINDOW_END_TS == utc_ts("2026-11-22")
    assert config.MIN_LAST_BAR_TS == utc_ts("2026-11-22") - H1  # 2026-11-21 23:00 UTC
    assert config.HOLDOUT_MAX_MISSING_HOURS == 125


# ----------------------------------------------------------------------------- 4h bars


def test_a_4h_bar_runs_from_its_first_hour_to_its_fourth_on_the_utc_grid():
    d = bars_4h(frame(bar4(0, 10.0, 12.0, 9.0, 11.0), bar4(1, 20.0, 22.0, 19.0, 21.0)))
    assert d["ts"].tolist() == [T0, T0 + B]
    assert d.loc[0, ["open", "high", "low", "close"]].tolist() == [10.0, 12.0, 9.0, 11.0]
    assert d.loc[1, ["open", "high", "low", "close"]].tolist() == [20.0, 22.0, 19.0, 21.0]
    assert all(ts % B == 0 for ts in d["ts"])  # 00, 04, 08, 12, 16, 20 UTC


def test_incomplete_4h_bars_make_no_bar():
    rows = bar4(0, 10.0, 12.0, 9.0, 11.0)[1:] + bar4(1, 20.0, 22.0, 19.0, 21.0) + bar4(2, 30.0, 32.0, 29.0, 31.0)[:3]
    assert bars_4h(frame(rows))["ts"].tolist() == [T0 + B]


def test_filled_hours_belong_to_the_4h_bar_and_mark_it_synthetic():
    raw = frame(bar4(0, 10.0, 12.0, 9.0, 11.0)[:3], bar4(1, 20.0, 22.0, 19.0, 21.0))  # bar 0 lost its last hour
    assert bars_4h(raw)["ts"].tolist() == [T0 + B]  # before fill_gaps the bar is incomplete
    d = bars_4h(fill_gaps(raw))
    assert d["ts"].tolist() == [T0, T0 + B]
    assert d["synthetic"].tolist() == [True, False]
    assert d.loc[0, "close"] == 10.0  # the filled hour is flat at the previous close


# ----------------------------------------------------------------------------- channels


def test_a_channel_holds_the_bars_before_the_bar_not_the_bar_itself():
    up = channel_high(np.array([10.0, 11.0, 12.0, 50.0, 13.0]), 2)
    dn = channel_low(np.array([5.0, 4.0, 3.0, 1.0, 2.0]), 2)
    assert np.isnan(up[:2]).all() and up[2:].tolist() == [11.0, 12.0, 50.0]  # index 3: 12, not its own 50
    assert np.isnan(dn[:2]).all() and dn[2:].tolist() == [4.0, 3.0, 1.0]  # index 3: 3, not its own 1


def test_a_later_bar_never_changes_an_earlier_channel():
    high = np.array([10.0, 11.0, 12.0, 50.0, 13.0])
    changed = high.copy()
    changed[4] = 999.0
    np.testing.assert_array_equal(channel_high(high, 2), channel_high(changed, 2))
    changed[3] = 999.0  # non-vacuity: the channel of index 4 does read index 3
    assert channel_high(changed, 2)[4] == 999.0


def test_the_entry_and_exit_channels_cover_n_and_n_over_2_bars():
    bars = [quiet(i, 100.0) for i in range(21)]
    bars[5] = bar4(5, 100.0, 140.0, 60.0, 100.0)  # in the 20 bars before bar 20, not in the 10 bars before it
    lv = levels(fill_gaps(frame(*bars)), 20)[at(20, 3)]
    assert (lv.upper, lv.lower, lv.exit_upper, lv.exit_lower) == (140.0, 60.0, 105.0, 95.0)


def test_there_is_no_entry_channel_before_n_bars_and_levels_are_keyed_by_the_last_hour():
    lv = levels(fill_gaps(frame(*long_setup())), 20)
    assert set(lv) == {at(i, 3) for i in range(21)}
    assert math.isnan(lv[at(19, 3)].upper)  # 19 earlier bars
    assert lv[at(19, 3)].exit_upper == 105.0  # 10 earlier bars exist
    assert lv[at(20, 3)] == Levels(109.0, 105.0, 95.0, 105.0, 95.0, 10.0)


# ----------------------------------------------------------------------------- ATR


def test_atr_is_wilder_over_20_bars_and_includes_the_bar_it_is_read_on():
    atr = atr_4h(bars_4h(frame(*base(), bar4(20, 100.0, 111.0, 99.0, 110.0))))
    assert np.isnan(atr[:19]).all()
    assert atr[19] == 10.0  # every true range of bars 0-19 is 10
    assert atr[20] == pytest.approx((10.0 * 19 + 12.0) / 20)  # bar 20's true range: 111 - 99 = 12


# ----------------------------------------------------------------------------- the decision


def lv(close: float, upper: float = 105.0, lower: float = 95.0, xup: float = 103.0, xdn: float = 97.0) -> Levels:
    return Levels(close, upper, lower, xup, xdn, 10.0)


@pytest.mark.parametrize(
    ("direction", "level", "want"),
    [
        (0, lv(105.1), (False, 1)),
        (0, lv(105.0), (False, 0)),  # strict
        (0, lv(94.9), (False, -1)),
        (0, lv(95.0), (False, 0)),  # strict
        (0, lv(100.0), (False, 0)),
        (0, lv(200.0, upper=NAN, lower=NAN), (False, 0)),  # no channel, no signal
        (0, lv(1.0, upper=NAN, lower=NAN), (False, 0)),
        (1, lv(200.0), (False, 0)),  # no second entry
        (1, lv(97.0), (False, 0)),  # strict
        (1, lv(96.9), (True, 0)),  # exit only
        (1, lv(95.0), (True, 0)),  # exit only: the N-bar channel is strict too
        (1, lv(94.9), (True, -1)),  # flip
        (-1, lv(1.0), (False, 0)),
        (-1, lv(103.0), (False, 0)),
        (-1, lv(103.1), (True, 0)),
        (-1, lv(105.0), (True, 0)),
        (-1, lv(105.1), (True, 1)),
    ],
)
def test_decide(direction, level, want):
    assert decide(direction, level) == want


# ----------------------------------------------------------------------------- the same rules as strategy E (spec 6)

E_COMMIT = "1ef956fb519f199accd9e5aaf83eac4092eb6968"  # strategy E's code: branch docs/strategy-e, never merged


def _strategy_e_rules():
    """Strategy E's rules module as it ended, read from git and executed here; None when that commit is not in this clone.
    Nothing of E is on disk: its config and rules are registered as modules only while they are being executed."""
    import subprocess
    import sys
    import types
    from pathlib import Path

    import ewbot

    root = Path(ewbot.__file__).resolve().parents[2]
    sources = {}
    for name in ("config", "rules"):
        r = subprocess.run(["git", "-C", str(root), "show", f"{E_COMMIT}:src/ewbot/strate/{name}.py"],
                           capture_output=True, text=True)
        if r.returncode != 0:
            return None
        sources[name] = r.stdout
    names = ("ewbot.strate", "ewbot.strate.config", "ewbot.strate.rules")
    saved = {k: sys.modules.get(k) for k in names}
    mods = {k: types.ModuleType(k) for k in names}
    try:
        sys.modules.update(mods)
        exec(compile(sources["config"], "strate/config.py", "exec"), mods["ewbot.strate.config"].__dict__)
        exec(compile(sources["rules"], "strate/rules.py", "exec"), mods["ewbot.strate.rules"].__dict__)
    finally:
        for k, old in saved.items():
            if old is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = old
    return mods["ewbot.strate.rules"]


def _ohlc(k: int) -> list[tuple[float, float, float, float]]:
    """k seeded bars (open, high, low, close): each opens at the previous close."""
    rng = np.random.default_rng(3)
    out, prev = [], 100.0
    for _ in range(k):
        c = prev * float(np.exp(rng.normal(0.0, 0.03)))
        hi = max(prev, c) * (1.0 + abs(float(rng.normal(0.0, 0.01))))
        lo = min(prev, c) * (1.0 - abs(float(rng.normal(0.0, 0.01))))
        out.append((prev, hi, lo, c))
        prev = c
    return out


def _spread(i: int, hours: int, o: float, hi: float, lo: float, c: float) -> list[dict]:
    """Bar i as ``hours`` hourly rows: flat at o, the high in hour 1, the low in hour 2, the close in the last hour."""
    rows = []
    for k in range(hours):
        close = c if k == hours - 1 else o
        rows.append({"ts": T0 + (i * hours + k) * H, "open": o, "high": max(o, close, hi if k == 1 else o),
                     "low": min(o, close, lo if k == 2 else o), "close": close, "volume": 1.0})
    return rows


def test_the_same_bars_give_strategy_e_s_channels_atr_and_decisions():
    """Spec 6: one OHLC series, fed to G as 4h bars and to E's own rule functions as daily bars, gives the same levels on
    every bar and the same decision from every position."""
    e = _strategy_e_rules()
    if e is None:
        pytest.skip(f"strategy E's commit {E_COMMIT[:7]} is not in this clone (it lives on a local branch)")
    series = _ohlc(140)
    g_df = fill_gaps(frame(*[_spread(i, 4, *bar) for i, bar in enumerate(series)]))
    e_df = fill_gaps(frame(*[_spread(i, 24, *bar) for i, bar in enumerate(series)]))
    for n in config.CANDIDATES:
        g_levels = [lv_ for _, lv_ in sorted(levels(g_df, n).items())]
        e_levels = [lv_ for _, lv_ in sorted(e.day_levels(e_df, n).items())]
        assert len(g_levels) == len(e_levels) == 140
        fields = ("close", "upper", "lower", "exit_upper", "exit_lower", "atr")
        for f in fields:
            np.testing.assert_array_equal([getattr(x, f) for x in g_levels], [getattr(x, f) for x in e_levels], err_msg=f"{n} {f}")
        decisions = [(decide(d, a), e.decide(d, b)) for a, b in zip(g_levels, e_levels) for d in (0, 1, -1)]
        assert all(x == y for x, y in decisions)
        if n == 20:  # non-vacuity: on this series N = 20 meets every kind of decision
            assert len({x for x, _ in decisions}) == 6
```

- [ ] **Step 2: 실패를 확인한다**

Run: `uv run --group live pytest tests/gtrend/test_rules.py -q`
Expected: 수집 오류, `ModuleNotFoundError: No module named 'ewbot.gtrend'`

- [ ] **Step 3: 구현을 쓴다**

**`src/ewbot/gtrend/__init__.py`**

```python
"""Strategy G (Plan 9): strategy E's channel breakout on 4h bars. Research code, separate from strategy A."""
```

**`src/ewbot/gtrend/config.py`**

```python
"""Strategy G's fixed values (Plan 9 spec 2, 4, 5). None of them is an option of any command.

This file, rules.py and engine.py are frozen once stage 1 has run (spec 3): the stage-1 report records their sha256 and
stages 2 and 3 run only while they are unchanged. So the constants of stages 2 and 3 are here from the start."""

from __future__ import annotations

from ewbot.config import CostParams, RiskProfile
from ewbot.types import H1, H4

# ----------------------------------------------------------------------------- rules (spec 2)
BAR = H4  # the decision bar: UTC 4h bars starting at 00, 04, 08, 12, 16, 20
CANDIDATES = (20, 40, 55, 100)  # N, the entry channel in 4h bars
ATR_BARS = 20
ATR_STOP_MULT = 2.0
RISK = RiskProfile("strategy-g", 0.02, 3.0)  # 2% per trade, leverage at most 3

# ----------------------------------------------------------------------------- costs (spec 2)
# Fee 0.114% a side (measured on 2026-11-06), slippage 0.05% a side, long funding 10% a year. A short pays and receives no
# funding: engine.py charges funding to longs only. No per-contract minimum fee, contract 0.01 BTC (CostParams defaults).
COSTS = CostParams(fee_rate=0.00114, slippage=0.0005, funding_apr_long=0.10)
COST_MULT = 1.5  # stage 3, criterion 5: fee and slippage times 1.5, funding unchanged


def scaled_costs(mult: float) -> CostParams:
    """COSTS with the fee and the slippage times ``mult``; funding unchanged (strategy B's scale_costs rule)."""
    return CostParams(fee_rate=COSTS.fee_rate * mult, slippage=COSTS.slippage * mult, funding_apr_long=COSTS.funding_apr_long)


# ----------------------------------------------------------------------------- capital and loss limit (spec 2)
INITIAL_EQUITY = 10_000.0  # stages 2 and 3
COUNT_EQUITY = 1e60  # stage 1: no order can size to 0 contracts, so the count cannot depend on profit and loss
MAX_DD = 0.30  # stage 3 stops at this drawdown from the peak; also the drawdown bar of stages 2 and 3

# ----------------------------------------------------------------------------- stage 1 (spec 4, 5.1)
START_TS = 1_483_228_800  # 2017-01-01 00:00 UTC
END_TS = 1_704_067_200  # 2024-01-01 00:00 UTC, exclusive
MONTHS = 84  # 2017-01 .. 2023-12
GATE_MEDIAN_ENTRIES = 84  # 1.0 per month over 84 months; also the floor a candidate needs to reach stage 2
MAX_MISSING_HOURS = 300  # of the 61,344 hours of the window

# ----------------------------------------------------------------------------- stage 2 (spec 5.2)
MIN_TRAIN_TRADES = 12  # entries a candidate needs in a 24-month training window
WF_OOS_START = "2019-01-01"  # the first test window; folds() default
WF_OOS_END = "2024-01-01"

# ----------------------------------------------------------------------------- stage 3 (spec 4, 5.3)
HOLDOUT_START = END_TS
REPLAY_ANCHOR = 1_696_118_400  # 2023-10-01 00:00 UTC: channels and ATR are computed from here
SPLIT_TS = 1_789_948_800  # 2026-09-21 00:00 UTC: criterion 6 reads the equity at this instant
WINDOW_END_TS = 1_795_305_600  # 2026-11-22 00:00 UTC: end of the descriptive window that starts at SPLIT_TS
MIN_LAST_BAR_TS = WINDOW_END_TS - H1  # 2026-11-21 23:00 UTC: a lock whose last bar is earlier is refused
HOLDOUT_MAX_MISSING_HOURS = 125


def exit_bars(n: int) -> int:
    """The exit channel: N/2 4h bars, rounded down."""
    return n // 2
```

**`src/ewbot/gtrend/rules.py`**

```python
"""Strategy G's rules as pure functions (Plan 9 spec 2): UTC 4h bars from 1h bars, channels, ATR, the decision.

A channel holds the bars BEFORE a bar, never the bar itself. ATR is A's Wilder ATR on 4h bars and includes the bar it is read
on, which is known at that bar's close. The decision is strategy E's, unchanged."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ewbot.data.candles import aggregate_4h
from ewbot.gtrend.config import ATR_BARS, BAR, exit_bars
from ewbot.indicators import atr_series
from ewbot.types import H1


@dataclass(frozen=True, slots=True)
class Levels:
    """What is known at the close of one 4h bar. Channels are NaN until enough earlier bars exist."""

    close: float
    upper: float  # highest high of the N bars before this one
    lower: float  # lowest low of the N bars before this one
    exit_upper: float  # the same over N/2 bars
    exit_lower: float
    atr: float


def bars_4h(df1h: pd.DataFrame) -> pd.DataFrame:
    """A's aggregate_4h: UTC buckets starting at 00/04/08/12/16/20 with ts = the bucket's start. Only buckets with all 4
    hours: run fill_gaps first, so only the two ends of the data can be incomplete."""
    return aggregate_4h(df1h)


def channel_high(high: np.ndarray, bars: int) -> np.ndarray:
    """Highest high of the ``bars`` bars before each bar; NaN until that many earlier bars exist."""
    return pd.Series(high, dtype="float64").rolling(bars).max().shift(1).to_numpy(dtype=np.float64)


def channel_low(low: np.ndarray, bars: int) -> np.ndarray:
    """Lowest low of the ``bars`` bars before each bar; NaN until that many earlier bars exist."""
    return pd.Series(low, dtype="float64").rolling(bars).min().shift(1).to_numpy(dtype=np.float64)


def atr_4h(d4: pd.DataFrame) -> np.ndarray:
    """A's Wilder ATR over ATR_BARS 4h bars; NaN until ATR_BARS bars have been seen."""
    return atr_series(
        d4["high"].to_numpy(dtype=np.float64),
        d4["low"].to_numpy(dtype=np.float64),
        d4["close"].to_numpy(dtype=np.float64),
        ATR_BARS,
    )


def levels(df1h: pd.DataFrame, n: int) -> dict[int, Levels]:
    """{ts of the 4h bar's last 1h bar: that bar's levels}, for complete 4h bars only. ``df1h`` is gap-filled."""
    d = bars_4h(df1h)
    high = d["high"].to_numpy(dtype=np.float64)
    low = d["low"].to_numpy(dtype=np.float64)
    x = exit_bars(n)
    rows = zip(
        d["ts"].to_numpy(dtype=np.int64),
        d["close"].to_numpy(dtype=np.float64),
        channel_high(high, n),
        channel_low(low, n),
        channel_high(high, x),
        channel_low(low, x),
        atr_4h(d),
    )
    return {
        int(ts) + BAR - H1: Levels(float(c), float(up), float(dn), float(xup), float(xdn), float(atr))
        for ts, c, up, dn, xup, xdn, atr in rows
    }


def decide(direction: int, lv: Levels) -> tuple[bool, int]:
    """(exit the held position?, side to enter or 0) at one 4h close. ``direction`` is 0 when flat. All comparisons are
    strict and a NaN channel compares False, so there is no signal before the channel exists. The N-bar channel lies outside
    the N/2-bar channel, so a close through the opposite N-bar channel is always an exit too: that is the flip."""
    if direction == 0:
        if lv.close > lv.upper:
            return False, 1
        if lv.close < lv.lower:
            return False, -1
        return False, 0
    if direction == 1:
        if lv.close < lv.exit_lower:
            return True, -1 if lv.close < lv.lower else 0
        return False, 0
    if lv.close > lv.exit_upper:
        return True, 1 if lv.close > lv.upper else 0
    return False, 0
```

- [ ] **Step 4: 통과를 확인한다**

Run: `uv run --group live pytest tests/gtrend/test_rules.py -q`
Expected: `28 passed` (E의 커밋 `1ef956f`가 없는 복제본에서는 `27 passed, 1 skipped`)

- [ ] **Step 5: 커밋**

```bash
git add src/ewbot/gtrend/__init__.py src/ewbot/gtrend/config.py src/ewbot/gtrend/rules.py tests/gtrend/__init__.py tests/gtrend/helpers.py tests/gtrend/test_rules.py
git commit -m "feat(gtrend): fixed values and pure rules of strategy G (4h bars, channels, ATR, decision)"
```

### Task 2: 1시간봉 엔진

**Files:**
- Create: `src/ewbot/gtrend/engine.py`
- Test: `tests/gtrend/test_engine.py`

**Interfaces:**
- Consumes:
  - Task 1의 `ewbot.gtrend.config`(`ATR_BARS`, `ATR_STOP_MULT`, `COSTS`, `INITIAL_EQUITY`, `RISK`, `COUNT_EQUITY`, `MAX_DD`), `ewbot.gtrend.rules`(`Levels`, `decide`, `levels`), `tests.gtrend.helpers`
  - `ewbot.data.candles.entry_blackout(ts: int) -> bool`, `futures_closed(ts: int) -> bool`, `fill_gaps(df, tf=H1) -> pd.DataFrame`, `to_bars(df) -> list[Bar]`
  - `ewbot.execution.costs.fee(price, contracts, c) -> float`, `slip(price, side, c) -> float`, `funding_per_hour(mark, contracts, direction, c) -> float`
  - `ewbot.risk.sizing.size_contracts(equity, entry, stop, direction, risk, risk_mult, c) -> int`
- Produces:
  - `EquityPoint(ts: int, equity: float)`
  - `Trade(entry_ts, exit_ts, direction, contracts, entry_price, exit_price, stop, pnl, fees, funding, exit_reason, r_multiple)`; `exit_reason`은 `"STOP" | "EXIT" | "FLIP" | "HALT" | "END"`
  - `SimResult(entry_ts: tuple[int, ...], trades: tuple[Trade, ...], equity: tuple[EquityPoint, ...], skipped: int, halted_ts: int | None)`
  - `simulate(df1h: pd.DataFrame, n: int, costs: CostParams = COSTS, risk: RiskProfile = RISK, equity0: float = INITIAL_EQUITY, *, halt_dd: float | None = None, start_ts: int | None = None) -> SimResult`

- [ ] **Step 1: 테스트를 쓴다**

**`tests/gtrend/test_engine.py`**

```python
"""Hand-computed paths. FREE = no fee, no slippage, no funding: 2% of 10,000 is 200, so a stop 20 away is 10 BTC = 1000 contracts."""

from __future__ import annotations

import pytest

from ewbot.config import RiskProfile
from ewbot.data.candles import entry_blackout, futures_closed
from ewbot.gtrend import engine
from ewbot.gtrend.config import COSTS, COUNT_EQUITY, MAX_DD, RISK
from ewbot.gtrend.engine import simulate
from tests.gtrend.helpers import (
    FREE,
    FUNDING_ONLY,
    NO_FUNDING,
    H,
    T0,
    at,
    bar4,
    base,
    flat,
    flip_path,
    frame,
    long_setup,
    quiet,
    short_setup,
    with_hour,
)

FEE = 0.00114  # G's fee a side; the slippage is 0.0005 a side


def check_consistent(res) -> None:
    assert res.entry_ts == tuple(t.entry_ts for t in res.trades)


# ----------------------------------------------------------------------------- entry, exit, flip


def test_a_long_fills_at_the_next_open_and_exits_at_the_open_after_the_short_channel_breaks():
    # Bar 31 closes at 100, below the 10-bar low of 105 and above the 20-bar low of 95: exit only, at bar 32's open, 101.
    df = frame(*long_setup(), *[quiet(i, 110.0) for i in range(21, 31)], bar4(31, 110.0, 110.0, 100.0, 100.0), quiet(32, 101.0))
    res = simulate(df, 20, FREE)
    assert res.entry_ts == (at(21),)
    (t,) = res.trades
    assert (t.entry_ts, t.direction, t.contracts, t.entry_price, t.stop) == (at(21), 1, 1000, 110.0, 90.0)
    assert (t.exit_ts, t.exit_price, t.exit_reason) == (at(32), 101.0, "EXIT")
    assert t.pnl == pytest.approx(-90.0)  # (101 - 110) x 10 BTC
    assert t.r_multiple == pytest.approx(-0.45)  # -90 over a risk of 20 x 10 BTC
    eq = {p.ts: p.equity for p in res.equity}
    assert eq[at(20, 3)] == 10_000.0  # the signal bar: not filled yet
    assert eq[at(31, 3)] == pytest.approx(9_900.0)  # marked at 100: -10 x 10 BTC
    assert res.equity[-1].equity == pytest.approx(9_910.0)
    assert (res.skipped, res.halted_ts) == (0, None)
    check_consistent(res)


def test_a_short_mirrors_the_long():
    # Short at 90, stop 110. Bar 31 closes at 100, above the 10-bar high of 95 and below the 20-bar high of 105: exit only.
    df = frame(*short_setup(), *[quiet(i, 90.0) for i in range(21, 31)], bar4(31, 90.0, 100.0, 90.0, 100.0), quiet(32, 99.0))
    res = simulate(df, 20, FREE)
    (t,) = res.trades
    assert (t.entry_ts, t.direction, t.contracts, t.entry_price, t.stop) == (at(21), -1, 1000, 90.0, 110.0)
    assert (t.exit_ts, t.exit_price, t.exit_reason) == (at(32), 99.0, "EXIT")
    assert t.pnl == pytest.approx(-90.0)  # (90 - 99) x 10 BTC


def test_a_flip_exits_and_enters_on_the_same_open():
    res = simulate(flip_path(), 20, FREE)
    assert res.entry_ts == (at(21), at(26))
    first, second = res.trades
    assert (first.exit_ts, first.exit_price, first.exit_reason) == (at(26), 92.0, "FLIP")
    assert first.pnl == pytest.approx(-180.0)  # (92 - 110) x 10 BTC; cash 9,820
    # Bar 25's true range: 115 - 90.5 = 24.5, so ATR = (10 x 19 + 24.5) / 20 = 10.725 and the stop is 92 + 21.45 = 113.45.
    # 2% of 9,820 = 196.4; 196.4 / 21.45 = 9.156 BTC = 915 contracts.
    assert (second.entry_ts, second.direction, second.contracts, second.entry_price) == (at(26), -1, 915, 92.0)
    assert second.stop == pytest.approx(113.45)
    assert (second.exit_ts, second.exit_price, second.exit_reason) == (at(26, 3), 92.0, "END")
    assert res.equity[-1].equity == pytest.approx(9_820.0)
    check_consistent(res)


def test_a_flip_with_g_s_fee_and_slippage_charges_each_fee_once_and_sizes_from_the_cash_after_the_close():
    # No funding, so the cash is easy to follow. Long: fill 110 x 1.0005 = 110.055, stop 90.055. size_contracts:
    # 110 - 90.055 + 0.0005 x (110 + 90.055) = 20.0450275; 200 / 20.0450275 = 9.9775 BTC = 997 contracts = 9.97 BTC.
    # Bar 25 never touches 90.055 (low 90.5). The flip at bar 26's open, 92: the long exits at 92 x 0.9995 = 91.954 and the
    # short enters at that same 91.954.
    res = simulate(flip_path(), 20, NO_FUNDING)
    first, second = res.trades
    fee_in1 = FEE * 110.055 * 9.97  # 1.250863
    fee_out1 = FEE * 91.954 * 9.97  # 1.045131
    gross1 = (91.954 - 110.055) * 9.97  # -18.101 x 9.97 = -180.466970
    assert (first.contracts, first.exit_ts, first.exit_reason) == (997, at(26), "FLIP")
    assert first.exit_price == pytest.approx(91.954)
    assert first.fees == pytest.approx(fee_in1 + fee_out1)  # 2.295994, once each
    assert first.pnl == pytest.approx(gross1 - fee_in1 - fee_out1)  # -182.762964
    # Cash after the close: 10,000 - 1.250863 - 180.466970 - 1.045131 = 9,817.237036. ATR 10.725 (bar 25's range 24.5), so
    # the stop is 91.954 + 21.45 = 113.404. size_contracts: 92 -> 113.404 is 21.404, plus 0.0005 x (92 + 113.404) = 0.102702,
    # so 21.506702; 2% of 9,817.237036 = 196.344741; 196.344741 / 21.506702 = 9.1295 BTC = 912 contracts.
    assert (second.entry_ts, second.direction, second.contracts) == (at(26), -1, 912)
    assert second.entry_price == pytest.approx(91.954) and second.stop == pytest.approx(113.404)
    cash_after_flip = 10_000.0 - fee_in1 + gross1 - fee_out1
    assert cash_after_flip == pytest.approx(9_817.237036, abs=1e-6)
    fee_in2 = FEE * 91.954 * 9.12  # 0.956027
    eq = {p.ts: p.equity for p in res.equity}
    # Hour 0 of bar 26 closes at 92: the short is 0.046 x 9.12 = 0.41952 in the red.
    assert eq[at(26, 0)] == pytest.approx(cash_after_flip - fee_in2 - 0.046 * 9.12)
    # The end: the short closes at 92 x 1.0005 = 92.046. Gross -(92.046 - 91.954) x 9.12 = -0.83904.
    fee_out2 = FEE * 92.046 * 9.12  # 0.956984
    gross2 = -(92.046 - 91.954) * 9.12
    assert (second.exit_ts, second.exit_reason) == (at(26, 3), "END")
    assert second.fees == pytest.approx(fee_in2 + fee_out2)
    assert second.pnl == pytest.approx(gross2 - fee_in2 - fee_out2)  # -2.752051
    assert res.equity[-1].equity == pytest.approx(cash_after_flip + gross2 - fee_in2 - fee_out2)
    assert res.equity[-1].equity == pytest.approx(9_814.484985, abs=1e-5)
    check_consistent(res)


def test_a_signal_bar_s_own_high_does_not_hide_its_breakout():
    assert simulate(frame(*long_setup(), quiet(21, 110.0)), 20, FREE).entry_ts == (at(21),)  # high 110 > close 109 on bar 20


def test_the_stop_distance_uses_the_atr_of_the_signal_bar():
    # Bar 20's true range is 30: ATR = (10 x 19 + 30) / 20 = 11, stop = 110 - 22 = 88; 200 / 22 = 9.09 BTC = 909 contracts.
    res = simulate(frame(*base(), bar4(20, 100.0, 130.0, 100.0, 110.0), quiet(21, 110.0)), 20, FREE)
    (t,) = res.trades
    assert (t.entry_price, t.stop, t.contracts, t.exit_reason) == (110.0, 88.0, 909, "END")


# ----------------------------------------------------------------------------- no signal


def test_no_entry_channel_no_entry():
    # Bar 19 closes at 109 but only 19 bars precede it; bar 20's channel then holds bar 19's high of 110, so 109 is no break.
    bars = [quiet(i, 100.0) for i in range(19)]
    res = simulate(frame(*bars, bar4(19, 100.0, 110.0, 100.0, 109.0), quiet(20, 109.0), quiet(21, 109.0)), 20, FREE)
    assert res.entry_ts == ()


def test_a_break_inside_the_bar_is_no_signal():
    res = simulate(frame(*base(), bar4(20, 100.0, 120.0, 80.0, 100.0), quiet(21, 100.0)), 20, FREE)
    assert res.entry_ts == ()


def test_there_is_no_signal_before_the_4h_bar_is_complete():
    # Bar 20 has its first 3 hours only, the third already at 109: no 4h bar, so no decision.
    last = with_hour(bar4(20, 100.0, 110.0, 100.0, 109.0), 2, 100.0, 110.0, 100.0, 109.0)[:3]
    assert simulate(frame(*base(), last), 20, FREE).entry_ts == ()


def test_a_signal_on_the_last_bar_never_fills():
    res = simulate(frame(*long_setup()), 20, FREE)
    assert res.entry_ts == () and res.trades == ()
    assert {p.equity for p in res.equity} == {10_000.0}


def test_a_filled_last_hour_counts_in_the_4h_bar():
    # Bar 20's last hour is missing: fill_gaps repeats hour 2's close, 109, which is the bar's close and breaks 105.
    last = with_hour(bar4(20, 100.0, 110.0, 100.0, 109.0), 2, 100.0, 110.0, 100.0, 109.0)[:3]
    res = simulate(frame(*base(), last, quiet(21, 110.0)), 20, FREE)
    assert res.entry_ts == (at(21),)
    assert [p.ts for p in res.equity] == [T0 + k * H for k in range(22 * 4)]  # one point per hour, the filled one too


def test_a_size_of_zero_fills_no_entry_and_is_counted_as_skipped():
    # 0.000001 x 10,000 = 0.01 of risk over a stop 20 away is far below one contract.
    tiny = RiskProfile("tiny", 0.000001, 3.0)
    res = simulate(frame(*long_setup(), quiet(21, 110.0)), 20, FREE, tiny)
    assert res.entry_ts == () and res.trades == () and res.skipped == 1


def test_the_count_s_capital_never_sizes_to_zero():
    # The same tiny risk on 1e60 of capital is 1e54 of risk: far above one contract. Stage 1 runs on that capital.
    tiny = RiskProfile("tiny", 0.000001, 3.0)
    res = simulate(frame(*long_setup(), quiet(21, 110.0)), 20, FREE, tiny, COUNT_EQUITY)
    assert res.entry_ts == (at(21),) and res.skipped == 0 and res.trades[0].contracts > 0
    both = simulate(flip_path(), 20, COSTS, RISK, COUNT_EQUITY)
    assert both.entry_ts == (at(21), at(26)) and both.skipped == 0


def test_the_leverage_cap_holds():
    # Quiet bars with a range of 0.2 and a bar 20 with a range of 1: ATR = (0.2 x 19 + 1) / 20 = 0.24, stop = 110 - 0.48.
    # The risk alone asks for 200 / 0.48 = 416 BTC. The cap is 10,000 x 3 / 110 = 272.72 BTC = 27,272 contracts.
    bars = [bar4(i, 100.0, 100.1, 99.9, 100.0) for i in range(20)]
    res = simulate(frame(*bars, bar4(20, 100.0, 101.0, 100.0, 100.9), flat(21, 110.0)), 20, FREE)
    (t,) = res.trades
    assert t.contracts == 27_272 and t.stop == pytest.approx(109.52)


def test_n_below_the_atr_length_is_refused():
    with pytest.raises(ValueError, match="at least 20"):
        simulate(frame(*long_setup()), 19, FREE)


# ----------------------------------------------------------------------------- the stop


def test_the_stop_never_moves():
    # Long at 110, stop 90. The price runs to 150 and ATR grows; a low of 92 does nothing, a low of 89 fills at 90.
    df = frame(
        *long_setup(),
        quiet(21, 110.0),
        bar4(22, 110.0, 150.0, 110.0, 150.0),
        quiet(23, 150.0),
        bar4(24, 150.0, 150.0, 92.0, 150.0),
        bar4(25, 150.0, 150.0, 89.0, 150.0),
    )
    res = simulate(df, 20, FREE)
    assert res.entry_ts == (at(21),)  # and no second entry during the run
    (t,) = res.trades
    assert (t.stop, t.exit_price, t.exit_ts, t.exit_reason) == (90.0, 90.0, at(25, 2), "STOP")
    assert t.pnl == pytest.approx(-200.0) and t.r_multiple == pytest.approx(-1.0)


def test_a_short_stop_fills_on_the_high():
    # Short at 90, stop 110: a high of 111 in hour 1 of bar 22.
    res = simulate(frame(*short_setup(), quiet(21, 90.0), bar4(22, 90.0, 111.0, 90.0, 90.0)), 20, FREE)
    (t,) = res.trades
    assert (t.exit_price, t.exit_ts, t.exit_reason) == (110.0, at(22, 1), "STOP")
    assert t.pnl == pytest.approx(-200.0)


def test_the_stop_is_checked_on_the_entry_bar_too():
    # The entry hour itself has a low of 85: in at 110 at the open, out at 90 inside the same hour.
    entry_bar = with_hour(quiet(21, 110.0), 0, 110.0, 110.0, 85.0, 110.0)
    (t,) = simulate(frame(*long_setup(), entry_bar), 20, FREE).trades
    assert (t.entry_ts, t.exit_ts, t.exit_price, t.exit_reason) == (at(21), at(21), 90.0, "STOP")


def test_an_open_beyond_the_stop_fills_at_the_open_with_slippage():
    # With G's costs: fill 110.055, stop 90.055, 997 contracts. Hour 1 of bar 22 opens at 80: 80 x 0.9995 = 79.96.
    gap = with_hour(quiet(22, 110.0), 1, 80.0, 80.0, 80.0, 80.0)
    res = simulate(frame(*long_setup(), quiet(21, 110.0), gap), 20, COSTS)
    t = res.trades[0]
    assert (t.contracts, t.exit_ts, t.exit_reason) == (997, at(22, 1), "STOP")
    assert t.stop == pytest.approx(90.055) and t.exit_price == pytest.approx(79.96)


def test_the_stop_wins_when_it_shares_a_bar_with_the_signal():
    # Bar 25's last hour: low 89 (stop 90) and close 91, below both channels (95). The stop fills at 90 inside that hour, not
    # at the next open as a flip, and the close then enters short from flat. True range 115 - 89 = 26: ATR = 10.8, stop
    # 92 + 21.6. Cash 9,800; 196 / 21.6 = 9.07 BTC = 907 contracts.
    df = frame(*long_setup(), *[quiet(i, 110.0) for i in range(21, 25)],
               bar4(25, 110.0, 115.0, 89.0, 91.0, low_hour=3), quiet(26, 92.0))
    res = simulate(df, 20, FREE)
    first, second = res.trades
    assert (first.exit_price, first.exit_ts, first.exit_reason) == (90.0, at(25, 3), "STOP")
    assert (second.entry_ts, second.direction, second.entry_price, second.contracts) == (at(26), -1, 92.0, 907)
    assert second.stop == pytest.approx(113.6)
    check_consistent(res)


# ----------------------------------------------------------------------------- costs


def test_long_funding_is_an_hourly_amount_on_the_close():
    # 10 BTC long. Hour 0 closes at 110, hour 1 at 120, hours 2 and 3 at 110. Long funding: notional x 0.10 / 8760 an hour.
    bar21 = with_hour(flat(21, 110.0), 1, 110.0, 120.0, 110.0, 120.0)
    res = simulate(frame(*long_setup(), bar21), 20, FUNDING_ONLY)
    hour = {p.ts: p.equity for p in res.equity}
    assert hour[at(21, 0)] == pytest.approx(10_000.0 - 1100.0 * 0.10 / 8760)
    assert hour[at(21, 1)] == pytest.approx(10_000.0 + 100.0 - (1100.0 + 1200.0) * 0.10 / 8760)
    total = (3 * 1100.0 + 1200.0) * 0.10 / 8760
    (t,) = res.trades
    assert t.funding == pytest.approx(total) and t.pnl == pytest.approx(-total)
    assert res.equity[-1].equity == pytest.approx(10_000.0 - total)


def test_a_short_pays_and_receives_no_funding():
    res = simulate(frame(*short_setup(), flat(21, 90.0)), 20, FUNDING_ONLY)
    (t,) = res.trades
    assert (t.direction, t.contracts) == (-1, 1000)
    assert t.funding == 0.0 and t.pnl == 0.0
    assert {p.equity for p in res.equity} == {10_000.0}


def test_a_whole_long_trade_with_g_s_costs():
    # Fill 110.055, stop 90.055, 997 contracts = 9.97 BTC. Exit at 101 x 0.9995 = 100.9495. Funding on 44 closes, bars 21-31:
    # 43 at 110 and the last at 100. No funding in the hour of the exit.
    df = frame(*long_setup(), *[quiet(i, 110.0) for i in range(21, 31)], bar4(31, 110.0, 110.0, 100.0, 100.0), quiet(32, 101.0))
    res = simulate(df, 20, COSTS)
    (t,) = res.trades
    fee_in = FEE * 110.055 * 9.97  # 1.250863
    fee_out = FEE * 100.9495 * 9.97  # 1.147372
    funding = (43 * 110.0 + 100.0) * 9.97 * 0.10 / 8760  # 0.549717
    pnl = (100.9495 - 110.055) * 9.97 - fee_in - fee_out - funding  # -90.781835 - 2.398235 - 0.549717
    assert t.contracts == 997 and t.exit_ts == at(32)
    assert t.entry_price == pytest.approx(110.055) and t.exit_price == pytest.approx(100.9495)
    assert t.fees == pytest.approx(fee_in + fee_out) and t.funding == pytest.approx(funding)
    assert t.pnl == pytest.approx(pnl) and t.pnl == pytest.approx(-93.729787, abs=1e-5)
    assert t.r_multiple == pytest.approx(pnl / (20.0 * 9.97))
    assert res.equity[-1].equity == pytest.approx(10_000.0 + pnl)


def test_a_whole_short_trade_with_g_s_costs_stopped_out():
    # Short signal, bar 21 opens at 90. A sell slips down: fill 90 x 0.9995 = 89.955. The stop is 2 x ATR (10) above the FILL,
    # not above the open: 109.955. size_contracts: 109.955 - 90 = 19.955, plus 0.0005 x (90 + 109.955) = 0.0999775, so
    # 20.0549775; 200 / 20.0549775 = 9.9726 BTC = 997 contracts. Bar 22 hour 1 has a high of 111: the stop is touched and the
    # buy-back slips up, 109.955 x 1.0005 = 110.0099775. A short has no funding.
    df = frame(*short_setup(), quiet(21, 90.0), bar4(22, 90.0, 111.0, 90.0, 90.0))
    res = simulate(df, 20, COSTS)
    (t,) = res.trades
    assert (t.direction, t.contracts, t.entry_ts) == (-1, 997, at(21))
    assert t.entry_price == pytest.approx(89.955) and t.stop == pytest.approx(109.955)
    assert (t.exit_ts, t.exit_reason) == (at(22, 1), "STOP") and t.exit_price == pytest.approx(110.0099775)
    fee_in = FEE * 89.955 * 9.97  # 1.022411
    fee_out = FEE * 110.0099775 * 9.97  # 1.250351
    gross = -(110.0099775 - 89.955) * 9.97  # -20.0549775 x 9.97 = -199.948126
    assert t.funding == 0.0
    assert t.fees == pytest.approx(fee_in + fee_out)
    assert t.pnl == pytest.approx(gross - fee_in - fee_out) and t.pnl == pytest.approx(-202.220888, abs=1e-5)
    assert res.equity[-1].equity == pytest.approx(10_000.0 + t.pnl)
    check_consistent(res)


def test_a_short_open_beyond_the_stop_fills_at_the_open_with_slippage():
    # Same short: fill 89.955, stop 109.955, 997 contracts. Hour 1 of bar 22 opens at 115, above the stop: the buy-back is at
    # the open slipped up, 115 x 1.0005 = 115.0575, not at the stop's 110.0099775.
    gap = with_hour(quiet(22, 90.0), 1, 115.0, 115.0, 115.0, 115.0)
    res = simulate(frame(*short_setup(), quiet(21, 90.0), gap), 20, COSTS)
    (t,) = res.trades
    assert (t.contracts, t.exit_ts, t.exit_reason) == (997, at(22, 1), "STOP")
    assert t.stop == pytest.approx(109.955) and t.exit_price == pytest.approx(115.0575)
    gross = -(115.0575 - 89.955) * 9.97  # -250.271925
    fees = FEE * 89.955 * 9.97 + FEE * 115.0575 * 9.97  # 1.022411 + 1.307721
    assert t.pnl == pytest.approx(gross - fees) and t.pnl == pytest.approx(-252.602057, abs=1e-5)


def test_equity_has_one_point_per_bar():
    df = flip_path()
    res = simulate(df, 20, FREE)
    assert [p.ts for p in res.equity] == df["ts"].tolist()


# ----------------------------------------------------------------------------- the Friday calendar

FRIDAY_CLOSED = at(161, 2)  # Fri 2017-01-27 22:00 UTC = 17:00 in New York (EST): hour 2 of bar 161


def test_a_stop_crossed_in_the_halt_fills_at_the_next_tradable_open():
    assert FRIDAY_CLOSED == T0 + 26 * 86_400 + 22 * H
    assert futures_closed(FRIDAY_CLOSED) and not futures_closed(FRIDAY_CLOSED + H)
    friday = with_hour(with_hour(flat(161, 110.0), 2, 110.0, 110.0, 85.0, 110.0), 3, 95.0, 95.0, 95.0, 95.0)
    res = simulate(frame(*long_setup(), *[flat(i, 110.0) for i in range(21, 161)], friday), 20, FREE)
    (t,) = res.trades
    # The open, 95, is above the stop of 90, but the stop was crossed during the halt: it fills there, not at 90.
    assert (t.entry_ts, t.exit_ts, t.exit_price, t.exit_reason) == (at(21), FRIDAY_CLOSED + H, 95.0, "STOP")


def test_long_funding_runs_through_the_halt():
    df = frame(*long_setup(), *[flat(i, 110.0) for i in range(21, 162)])
    hour = {p.ts: p.equity for p in simulate(df, 20, FUNDING_ONLY).equity}
    assert hour[FRIDAY_CLOSED] - hour[FRIDAY_CLOSED - H] == pytest.approx(-1100.0 * 0.10 / 8760)


def test_on_the_real_calendar_a_summer_friday_entry_waits_for_the_end_of_the_blackout():
    """In winter (EST) the blackout, Fri 21:00-23:00 UTC, holds no 4h boundary. In summer (EDT) it is Fri 20:00-22:00 UTC:
    a signal on the bar that closes at 20:00 UTC cannot fill at 20:00 (blackout) or 21:00 (blackout and halt); it fills at
    22:00. The path is the usual one moved by 896 4h bars so that bar 21 starts on Fri 2017-06-02 20:00 UTC."""
    shift = 896 * 14_400
    df = frame(*long_setup(), quiet(21, 110.0))
    df["ts"] += shift
    fri = at(21) + shift
    assert fri == T0 + 152 * 86_400 + 20 * H  # Fri 2017-06-02 20:00 UTC = 16:00 in New York (EDT)
    assert entry_blackout(fri) and entry_blackout(fri + H) and futures_closed(fri + H) and not entry_blackout(fri + 2 * H)
    (t,) = simulate(df, 20, FREE).trades
    assert (t.entry_ts, t.entry_price, t.stop) == (fri + 2 * H, 110.0, 90.0)


def test_an_entry_waits_for_the_next_open_after_a_halt(monkeypatch):
    halted = at(21)
    monkeypatch.setattr(engine, "futures_closed", lambda ts: ts == halted)
    monkeypatch.setattr(engine, "entry_blackout", lambda ts: ts == halted)
    bar21 = with_hour(quiet(21, 110.0), 1, 111.0, 111.0, 111.0, 111.0)
    (t,) = simulate(frame(*long_setup(), bar21), 20, FREE).trades
    assert (t.entry_ts, t.entry_price, t.stop) == (at(21, 1), 111.0, 91.0)


def test_a_blackout_delays_the_entry_of_a_flip_but_not_its_exit(monkeypatch):
    blackout = at(26)
    monkeypatch.setattr(engine, "entry_blackout", lambda ts: ts == blackout)
    first, second = simulate(flip_path(), 20, FREE).trades
    assert (first.exit_ts, first.exit_reason) == (blackout, "FLIP")
    assert second.entry_ts == blackout + H


def test_a_halt_delays_both_sides_of_a_flip(monkeypatch):
    halted = at(26)
    monkeypatch.setattr(engine, "futures_closed", lambda ts: ts == halted)
    monkeypatch.setattr(engine, "entry_blackout", lambda ts: ts == halted)
    first, second = simulate(flip_path(), 20, FREE).trades
    assert first.exit_ts == second.entry_ts == halted + H


def test_a_waiting_entry_is_not_decided_again_and_fills_as_ordered(monkeypatch):
    # The long ordered at bar 20's close waits through all of bar 21 and the first hour of bar 22. Bar 21 closes at 91, below
    # the 20-bar low of 95: from flat that would be a short signal, but an order is waiting, so nothing is decided. The long
    # then fills at 92 with the ATR of bar 20 (10): stop 72.
    waiting = {at(21, k) for k in range(4)} | {at(22, 0)}
    monkeypatch.setattr(engine, "entry_blackout", lambda ts: ts in waiting)
    df = frame(*long_setup(), bar4(21, 110.0, 110.0, 91.0, 91.0), quiet(22, 92.0))
    res = simulate(df, 20, FREE)
    (t,) = res.trades
    assert (t.direction, t.entry_ts, t.entry_price, t.stop) == (1, at(22, 1), 92.0, 72.0)
    assert res.entry_ts == (at(22, 1),)


# ----------------------------------------------------------------------------- the loss limit (stage 3)

BIG = RiskProfile("big", 0.5, 30.0)  # 50% of 10,000 over a stop 20 away: 250 BTC = 25,000 contracts


def _drop(close: float) -> list[dict]:
    """Bar 22 whose first hour falls to ``close`` and stays there (never below 98, so the stop at 90 is not touched)."""
    return with_hour(flat(22, close), 0, 110.0, 110.0, close, close)


def test_a_drawdown_of_exactly_30_percent_closes_at_the_next_open_and_nothing_enters_again():
    # 250 BTC long at 110. Bar 22's first hour closes at 98: 10,000 - 12 x 250 = 7,000, exactly 30% below the peak of 10,000.
    # The position leaves at the next open, 98: -3,000. Bar 24 then closes at 150, far above the channel: no entry.
    df = frame(*long_setup(), flat(21, 110.0), _drop(98.0), flat(23, 98.0), bar4(24, 98.0, 150.0, 98.0, 150.0), flat(25, 150.0))
    res = simulate(df, 20, FREE, BIG, halt_dd=MAX_DD)
    (t,) = res.trades
    assert (t.contracts, t.entry_ts) == (25_000, at(21))
    assert (t.exit_ts, t.exit_price, t.exit_reason) == (at(22, 1), 98.0, "HALT")
    assert res.halted_ts == at(22, 0)
    assert res.entry_ts == (at(21),)
    assert res.equity[-1].equity == pytest.approx(7_000.0)
    free = simulate(df, 20, FREE, BIG)  # non-vacuity: without the limit the long is still there at bar 24's close of 150
    assert free.halted_ts is None and free.trades[-1].exit_reason == "END" and free.equity[-1].equity > 10_000.0


def test_a_drawdown_just_under_30_percent_does_not_stop_the_run():
    # A close of 98.1: 10,000 - 11.9 x 250 = 7,025, 29.75% down.
    df = frame(*long_setup(), flat(21, 110.0), _drop(98.1), flat(23, 98.1))
    res = simulate(df, 20, FREE, BIG, halt_dd=MAX_DD)
    assert res.halted_ts is None and res.trades[-1].exit_reason == "END"


def test_the_drawdown_is_measured_from_the_peak_not_from_the_start():
    # The long first gains: bar 22 closes at 130, equity 10,000 + 20 x 250 = 15,000. Bar 23's first hour closes at 112:
    # 10,500, exactly 30% below 15,000 and still above the start.
    bar23 = with_hour(flat(23, 112.0), 0, 130.0, 130.0, 112.0, 112.0)
    df = frame(*long_setup(), flat(21, 110.0), bar4(22, 110.0, 130.0, 110.0, 130.0), bar23, flat(24, 112.0))
    res = simulate(df, 20, FREE, BIG, halt_dd=MAX_DD)
    assert res.halted_ts == at(23, 0)
    (t,) = res.trades
    assert (t.exit_ts, t.exit_price, t.exit_reason) == (at(23, 1), 112.0, "HALT")


def test_the_loss_limit_drops_the_entry_of_a_flip():
    # Bar 22's last hour closes at 91 with a low of 91: below both channels (a flip) and 10,000 - 19 x 250 = 5,250 (47.5%
    # down). The long leaves at the next open as HALT and the short of the flip never enters.
    bar22 = with_hour(flat(22, 110.0), 3, 110.0, 110.0, 91.0, 91.0)
    df = frame(*long_setup(), flat(21, 110.0), bar22, flat(23, 91.0))
    res = simulate(df, 20, FREE, BIG, halt_dd=MAX_DD)
    (t,) = res.trades
    assert (t.exit_ts, t.exit_price, t.exit_reason) == (at(23), 91.0, "HALT")
    assert res.entry_ts == (at(21),)
    free = simulate(df, 20, FREE, BIG)  # non-vacuity: without the limit it is a flip
    assert [x.exit_reason for x in free.trades] == ["FLIP", "END"]


def test_the_exit_of_the_loss_limit_waits_for_a_tradable_open(monkeypatch):
    halted = at(22, 1)
    monkeypatch.setattr(engine, "futures_closed", lambda ts: ts == halted)
    df = frame(*long_setup(), flat(21, 110.0), _drop(98.0), flat(23, 98.0))
    (t,) = simulate(df, 20, FREE, BIG, halt_dd=MAX_DD).trades
    assert (t.exit_ts, t.exit_reason) == (at(22, 2), "HALT")


# ----------------------------------------------------------------------------- start_ts (stage 3's warm-up)


def test_bars_before_start_ts_feed_the_channel_and_the_atr_but_not_the_run():
    # The run starts at bar 21. Bar 21 closes at 109 above the channel of bars 1-20 (105): the long fills at bar 22's open.
    df = frame(*base(), quiet(20, 100.0), bar4(21, 100.0, 110.0, 100.0, 109.0), quiet(22, 110.0))
    res = simulate(df, 20, FREE, start_ts=at(21))
    assert [p.ts for p in res.equity] == [at(21, k) for k in range(4)] + [at(22, k) for k in range(4)]
    (t,) = res.trades
    assert (t.entry_ts, t.entry_price, t.stop, t.contracts) == (at(22), 110.0, 90.0, 1000)


def test_a_signal_before_start_ts_is_not_carried_into_the_run():
    # Bar 20's close is a long signal, but the run starts at bar 21: nothing was decided at bar 20, so nothing fills.
    df = frame(*long_setup(), quiet(21, 110.0), quiet(22, 110.0))
    assert simulate(df, 20, FREE).entry_ts == (at(21),)  # non-vacuity
    assert simulate(df, 20, FREE, start_ts=at(21)).entry_ts == ()
```

- [ ] **Step 2: 실패를 확인한다**

Run: `uv run --group live pytest tests/gtrend/test_engine.py -q`
Expected: 수집 오류, `ImportError: cannot import name 'engine' from 'ewbot.gtrend'`

- [ ] **Step 3: 구현을 쓴다**

**`src/ewbot/gtrend/engine.py`**

```python
"""Strategy G's 1h simulation (Plan 9 spec 2): one position at a time, decided at the UTC 4h close, filled on 1h opens.

Order inside one 1h bar, the same as strategy E's engine and A's PaperBroker:
  0. Friday halt (futures_closed): nothing fills; a stop crossed during the halt fills at the next tradable open.
  1. Pending exit at the open, then the pending entry at the same open. An entry also waits out entry_blackout. The entry
     is sized here: its stop is 2 x ATR from the fill price and never moves. An order that sizes to 0 contracts is dropped.
  2. Gap: the open is at or beyond the stop (or the stop was crossed during the halt) -> fill at the open.
  3. Intrabar: the stop is touched -> fill at the stop. Prices slip against the position in both cases.
  4. Funding for the hour on a LONG still open at the close (mark = close), during the halt too. A short pays and receives
     nothing (spec 2: costs).
  5. On a 4h bar's last hour, unless it is the last bar: the decision, after the stop, so the stop wins on one bar. No
     decision while an exit or an entry is pending.
  6. Last bar: any position closes at the close; a decision there could not fill.
  7. One equity point per bar, marked at the close.

The loss limit (``halt_dd``, stage 3 only): when the equity at a 1h close is ``halt_dd`` or more below its peak, the position
is closed at the next tradable open (reason HALT), a pending entry is dropped and nothing enters until the end. Stages 1 and
2 run with ``halt_dd=None``. ``start_ts`` keeps earlier bars for the channels and the ATR only: the run itself starts flat at
the first bar at or after it. ``trades`` and ``equity`` are for the tests and stages 2 and 3; the entry count reads
``entry_ts`` only."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from ewbot.config import CostParams, RiskProfile
from ewbot.data.candles import entry_blackout, fill_gaps, futures_closed, to_bars
from ewbot.execution.costs import fee, funding_per_hour, slip
from ewbot.gtrend.config import ATR_BARS, ATR_STOP_MULT, COSTS, INITIAL_EQUITY, RISK
from ewbot.gtrend.rules import Levels, decide, levels
from ewbot.risk.sizing import size_contracts
from ewbot.types import Bar


@dataclass(frozen=True, slots=True)
class EquityPoint:
    ts: int
    equity: float


@dataclass(frozen=True, slots=True)
class Trade:
    entry_ts: int
    exit_ts: int
    direction: int
    contracts: int
    entry_price: float
    exit_price: float
    stop: float
    pnl: float  # after fees and funding
    fees: float
    funding: float  # >0 = paid; always 0 for a short
    exit_reason: str  # "STOP" | "EXIT" | "FLIP" | "HALT" | "END"
    r_multiple: float  # pnl / (|entry_price - stop| x BTC held)


@dataclass(frozen=True, slots=True)
class SimResult:
    entry_ts: tuple[int, ...]  # every filled entry; a size of 0 fills nothing
    trades: tuple[Trade, ...]
    equity: tuple[EquityPoint, ...]  # one per 1h bar
    skipped: int  # orders dropped because they sized to 0 contracts
    halted_ts: int | None  # the bar whose close tripped the loss limit


@dataclass(slots=True)
class _Position:
    direction: int
    contracts: int
    entry_ts: int
    entry_price: float
    stop: float
    fees: float
    funding: float = 0.0
    stop_crossed_in_halt: bool = False


class _Simulation:
    def __init__(self, lv: dict[int, Levels], costs: CostParams, risk: RiskProfile, equity0: float,
                 halt_dd: float | None) -> None:
        self.levels = lv
        self.costs = costs
        self.risk = risk
        self.cash = float(equity0)
        self.halt_dd = halt_dd
        self.peak = float(equity0)
        self.halted_ts: int | None = None
        self.pos: _Position | None = None
        self.exit_reason: str | None = None  # a pending exit at the next open
        self.entry_order: tuple[int, float] | None = None  # (side, ATR of the signal bar): a pending entry
        self.entry_ts: list[int] = []
        self.trades: list[Trade] = []
        self.equity: list[EquityPoint] = []
        self.skipped = 0

    def run(self, bars: list[Bar]) -> SimResult:
        last = len(bars) - 1
        for i, bar in enumerate(bars):
            self._fills(bar)
            self._funding(bar)
            if i == last:
                if self.pos is not None:
                    self._close(bar.ts, slip(bar.close, -self.pos.direction, self.costs), "END")
            elif self.halted_ts is None:
                self._decide(bar)
            value = self._mark(bar.close)
            self.equity.append(EquityPoint(bar.ts, value))
            if i != last:
                self._loss_limit(bar.ts, value)
        return SimResult(tuple(self.entry_ts), tuple(self.trades), tuple(self.equity), self.skipped, self.halted_ts)

    def _fills(self, bar: Bar) -> None:
        if futures_closed(bar.ts):
            if self.pos is not None and self._touched(self.pos, bar):
                self.pos.stop_crossed_in_halt = True
            return
        if self.exit_reason is not None:
            reason, self.exit_reason = self.exit_reason, None
            if self.pos is not None:
                self._close(bar.ts, slip(bar.open, -self.pos.direction, self.costs), reason)
        if self.entry_order is not None and self.pos is None and not entry_blackout(bar.ts):
            self._open(bar)
        pos = self.pos
        if pos is None:
            return
        d = pos.direction
        if pos.stop_crossed_in_halt or d * (bar.open - pos.stop) <= 0:
            self._close(bar.ts, slip(bar.open, -d, self.costs), "STOP")
        elif self._touched(pos, bar):
            self._close(bar.ts, slip(pos.stop, -d, self.costs), "STOP")

    @staticmethod
    def _touched(pos: _Position, bar: Bar) -> bool:
        return bar.low <= pos.stop if pos.direction == 1 else bar.high >= pos.stop

    def _open(self, bar: Bar) -> None:
        assert self.entry_order is not None
        d, atr = self.entry_order
        self.entry_order = None
        price = slip(bar.open, d, self.costs)
        stop = price - d * ATR_STOP_MULT * atr
        # flat here, so cash is the equity; size_contracts adds the slippage of both fills to bar.open - stop
        contracts = size_contracts(self.cash, bar.open, stop, d, self.risk, 1.0, self.costs)
        if contracts == 0:
            self.skipped += 1
            return
        f = fee(price, contracts, self.costs)
        self.cash -= f
        self.pos = _Position(d, contracts, bar.ts, price, stop, f)
        self.entry_ts.append(bar.ts)

    def _close(self, ts: int, price: float, reason: str) -> None:
        pos = self.pos
        assert pos is not None
        btc = pos.contracts * self.costs.contract_size
        realized = pos.direction * (price - pos.entry_price) * btc
        f = fee(price, pos.contracts, self.costs)
        self.cash += realized - f
        fees = pos.fees + f
        pnl = realized - fees - pos.funding
        self.trades.append(
            Trade(pos.entry_ts, ts, pos.direction, pos.contracts, pos.entry_price, price, pos.stop, pnl, fees, pos.funding,
                  reason, pnl / (abs(pos.entry_price - pos.stop) * btc))
        )
        self.pos = None

    def _funding(self, bar: Bar) -> None:
        if self.pos is not None and self.pos.direction == 1:
            cost = funding_per_hour(bar.close, self.pos.contracts, 1, self.costs)
            self.cash -= cost
            self.pos.funding += cost

    def _decide(self, bar: Bar) -> None:
        lv = self.levels.get(bar.ts)
        if lv is None or self.exit_reason is not None or self.entry_order is not None:
            return
        leave, side = decide(0 if self.pos is None else self.pos.direction, lv)
        if leave:
            self.exit_reason = "FLIP" if side else "EXIT"
        if side:
            self.entry_order = (side, lv.atr)

    def _loss_limit(self, ts: int, value: float) -> None:
        if self.halt_dd is None or self.halted_ts is not None:
            return
        self.peak = max(self.peak, value)
        if self.peak - value >= self.halt_dd * self.peak:
            self.halted_ts = ts
            self.entry_order = None
            if self.pos is not None:
                self.exit_reason = "HALT"

    def _mark(self, close: float) -> float:
        pos = self.pos
        if pos is None:
            return self.cash
        return self.cash + pos.direction * (close - pos.entry_price) * pos.contracts * self.costs.contract_size


def simulate(
    df1h: pd.DataFrame,
    n: int,
    costs: CostParams = COSTS,
    risk: RiskProfile = RISK,
    equity0: float = INITIAL_EQUITY,
    *,
    halt_dd: float | None = None,
    start_ts: int | None = None,
) -> SimResult:
    """One run of candidate ``n``. Holes become flat synthetic bars (A's fill_gaps), in the 4h bars too. The channels and
    the ATR use every bar of ``df1h``; the run covers the bars at or after ``start_ts`` (all of them when it is None)."""
    if n < ATR_BARS:
        raise ValueError(f"n must be at least {ATR_BARS}, so that ATR exists when the channel does, got {n}")
    df = fill_gaps(df1h)
    lv = levels(df, n)
    run = df if start_ts is None else df[df["ts"] >= start_ts]
    return _Simulation(lv, costs, risk, equity0, halt_dd).run(to_bars(run))
```

- [ ] **Step 4: 통과를 확인한다**

Run: `uv run --group live pytest tests/gtrend/test_engine.py -q`
Expected: `40 passed`

- [ ] **Step 5: 커밋**

```bash
git add src/ewbot/gtrend/engine.py tests/gtrend/test_engine.py
git commit -m "feat(gtrend): 1h engine of strategy G (long-only funding, loss limit, warm-up start)"
```

### Task 3: 2024년 이전 봉 읽기와 잠금의 유효성

**Files:**
- Create: `src/ewbot/gtrend/data.py`
- Test: `tests/gtrend/test_data.py`

**Interfaces:**
- Consumes: Task 1의 `ewbot.gtrend.config`(`START_TS`, `END_TS`, `MAX_MISSING_HOURS`), `ewbot.types.H1`
- Produces:
  - `PRODUCT = "BTC-USD"`, `EXPECTED_HOURS = 61_344`, `LAST_TS`, `DataWindowError(ValueError)`, `LockError(ValueError)`
  - `Coverage(first_ts, last_ts, rows, missing_hours)`, `cache_file(cache_dir: Path) -> Path`, `read_ts(path: Path) -> np.ndarray`, `coverage(ts: np.ndarray) -> Coverage`, `check_coverage(ts: np.ndarray) -> None`, `refuse_2024(df1h: pd.DataFrame) -> None`, `load_btc_1h(cache_dir: Path) -> pd.DataFrame`
  - `bars_sha256(df1h: pd.DataFrame) -> str`
  - `LOCK_KIND = "ewbot-gtrend-holdout"`, `LOCK_VERSION = 1`, `LOCK_BOUND: tuple[str, ...]`, `lock_digest(lock: Mapping[str, Any]) -> str`, `lock_valid(lock_path: Path) -> bool`, `read_lock(lock_path: Path) -> dict[str, Any]`

- [ ] **Step 1: 테스트를 쓴다**

**`tests/gtrend/test_data.py`**

```python
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ewbot.gtrend import data
from ewbot.gtrend.config import END_TS, MAX_MISSING_HOURS, START_TS
from ewbot.gtrend.data import (
    EXPECTED_HOURS,
    LAST_TS,
    LOCK_BOUND,
    LOCK_KIND,
    DataWindowError,
    LockError,
    bars_sha256,
    cache_file,
    check_coverage,
    coverage,
    load_btc_1h,
    lock_digest,
    lock_valid,
    read_lock,
    refuse_2024,
)
from ewbot.types import H1

WINDOW = np.arange(START_TS, END_TS, H1, dtype=np.int64)


def frame(ts: np.ndarray, price: float = 1.0) -> pd.DataFrame:
    prices = {c: price for c in ("open", "high", "low", "close", "volume")}
    return pd.DataFrame({"ts": pd.Series(ts, dtype="int64"), **prices})


def holes(k: int) -> np.ndarray:
    """The window without k hours from its middle."""
    return np.delete(WINDOW, np.arange(1000, 1000 + k))


def write(tmp_path: Path, df: pd.DataFrame) -> Path:
    df.to_parquet(cache_file(tmp_path), index=False)
    return tmp_path


def test_the_cache_file_is_a_s_btc_1h_cache(tmp_path):
    assert cache_file(tmp_path) == tmp_path / "BTC-USD_1h.parquet"


def test_the_window_and_the_limit():
    assert EXPECTED_HOURS == 2_556 * 24 == 61_344 == WINDOW.size
    assert LAST_TS == WINDOW[-1]
    assert MAX_MISSING_HOURS == 300


# ----------------------------------------------------------------------------- coverage, from ts alone


def test_missing_hours_are_measured_from_the_distinct_ts_in_the_window():
    assert coverage(WINDOW).missing_hours == 0
    assert coverage(holes(3)).missing_hours == 3
    assert coverage(np.concatenate([holes(3), WINDOW[:5]])).missing_hours == 3  # duplicates hide no hole
    cov = coverage(holes(3))
    assert (cov.first_ts, cov.last_ts, cov.rows) == (START_TS, LAST_TS, EXPECTED_HOURS - 3)
    assert coverage(np.array([], dtype=np.int64)).missing_hours == EXPECTED_HOURS


def test_the_limit_of_missing_hours_is_inclusive():
    check_coverage(holes(MAX_MISSING_HOURS))
    with pytest.raises(DataWindowError, match="misses 301 of 61344 hours"):
        check_coverage(holes(MAX_MISSING_HOURS + 1))


@pytest.mark.parametrize("ts", [WINDOW[1:], WINDOW[:-1], np.array([], dtype=np.int64)], ids=["first", "last", "empty"])
def test_a_cache_that_does_not_cover_the_window_is_refused(ts):
    with pytest.raises(DataWindowError, match="2017-01-01"):
        check_coverage(ts)


# ----------------------------------------------------------------------------- the 2024 guard


def test_a_frame_with_a_2024_bar_is_refused():
    refuse_2024(frame(WINDOW[-2:]))
    refuse_2024(frame(np.array([], dtype=np.int64)))
    with pytest.raises(DataWindowError, match="2024"):
        refuse_2024(frame(np.array([LAST_TS, END_TS])))


def test_a_parquet_with_2024_bars_and_bars_before_2017_gives_only_the_window(tmp_path):
    outside = np.array([START_TS - 2 * H1, START_TS - H1, END_TS, END_TS + H1, END_TS + 2 * H1])
    write(tmp_path, pd.concat([frame(outside, 1e9), frame(WINDOW)]))
    raw = pd.read_parquet(cache_file(tmp_path), columns=["ts"])["ts"]
    assert raw.max() == END_TS + 2 * H1 and raw.min() == START_TS - 2 * H1  # non-vacuity: they are in the file
    df = load_btc_1h(tmp_path)
    assert df["ts"].tolist() == WINDOW.tolist()
    assert df["close"].max() == 1.0


def test_every_read_is_filtered_by_the_parquet_reader_and_the_check_reads_ts_alone_first(tmp_path, monkeypatch):
    write(tmp_path, frame(WINDOW))
    calls = []
    real = pd.read_parquet

    def spy(path, **kw):
        calls.append(kw)
        return real(path, **kw)

    monkeypatch.setattr(data.pd, "read_parquet", spy)
    load_btc_1h(tmp_path)
    assert [c["columns"] for c in calls] == [["ts"], ["ts", "open", "high", "low", "close", "volume"]]
    for c in calls:
        assert ("ts", "<", END_TS) in c["filters"] and ("ts", ">=", START_TS) in c["filters"]
        assert c["engine"] == "pyarrow"


def test_a_refused_cache_has_no_price_read(tmp_path, monkeypatch):
    write(tmp_path, frame(holes(MAX_MISSING_HOURS + 1)))
    calls = []
    real = pd.read_parquet

    def spy(path, **kw):
        calls.append(kw["columns"])
        return real(path, **kw)

    monkeypatch.setattr(data.pd, "read_parquet", spy)
    with pytest.raises(DataWindowError, match="misses 301"):
        load_btc_1h(tmp_path)
    assert calls == [["ts"]]


def test_no_keyword_of_the_pre_2024_reader_opens_2024(tmp_path):
    write(tmp_path, frame(WINDOW))
    with pytest.raises(TypeError, match="unlock_holdout_g"):
        load_btc_1h(tmp_path, unlock_holdout_g=True)


def test_reading_leaves_the_cache_file_as_it_was(tmp_path):
    write(tmp_path, frame(WINDOW))
    path = cache_file(tmp_path)
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    load_btc_1h(tmp_path)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert [p.name for p in tmp_path.iterdir()] == [path.name]


# ----------------------------------------------------------------------------- the hash of the bars


def test_the_hash_of_the_bars_follows_every_value_and_not_the_row_order():
    df = frame(WINDOW[:5])
    assert bars_sha256(df) == bars_sha256(df.iloc[::-1])
    assert len(bars_sha256(df)) == 64
    for col in ("ts", "open", "high", "low", "close", "volume"):
        changed = df.copy()
        changed.loc[2, col] += 1
        assert bars_sha256(changed) != bars_sha256(df), col
    assert bars_sha256(frame(WINDOW[:4])) != bars_sha256(df)


# ----------------------------------------------------------------------------- holdout-g.lock validity


def a_lock() -> dict:
    lock = {k: f"value of {k}" for k in LOCK_BOUND}
    lock["kind"] = LOCK_KIND
    lock["sha256"] = lock_digest(lock)
    return lock


def test_a_lock_is_valid_only_when_its_sha256_is_the_digest_of_its_bound_fields(tmp_path):
    path = tmp_path / "holdout-g.lock"
    assert not lock_valid(path)  # missing
    lock = a_lock()
    path.write_text(json.dumps(lock), encoding="utf-8")
    assert lock_valid(path) and read_lock(path) == lock
    lock["attempts"] = [{"started": "x"}]  # fields outside LOCK_BOUND are not in the digest
    path.write_text(json.dumps(lock), encoding="utf-8")
    assert lock_valid(path)
    for field in LOCK_BOUND:
        changed = {**a_lock(), field: "changed"}
        path.write_text(json.dumps(changed), encoding="utf-8")
        assert not lock_valid(path), field


@pytest.mark.parametrize("text", ["", "{}", "[]", "not json", json.dumps({"kind": LOCK_KIND}),
                                  json.dumps({"kind": LOCK_KIND, "sha256": "0" * 64})],
                         ids=["empty", "object", "list", "text", "kind-only", "wrong-digest"])
def test_a_file_that_only_has_the_name_or_the_shape_is_no_lock(tmp_path, text):
    path = tmp_path / "holdout-g.lock"
    path.write_text(text, encoding="utf-8")
    assert not lock_valid(path)
    with pytest.raises(LockError, match="not a valid strategy-G lock"):
        read_lock(path)


def test_a_lock_of_another_kind_is_no_lock(tmp_path):
    lock = {**a_lock(), "kind": "ewbot-aeth-holdout"}
    lock["sha256"] = lock_digest(lock)
    path = tmp_path / "holdout-g.lock"
    path.write_text(json.dumps(lock), encoding="utf-8")
    assert not lock_valid(path)
```

- [ ] **Step 2: 실패를 확인한다**

Run: `uv run --group live pytest tests/gtrend/test_data.py -q`
Expected: 수집 오류, `ImportError: cannot import name 'data' from 'ewbot.gtrend'`

- [ ] **Step 3: 구현을 쓴다**

**`src/ewbot/gtrend/data.py`**

```python
"""Strategy G's bars before 2024 and the validity of holdout-g.lock (Plan 9 spec 4, 5.3).

Bars: A's BTC 1h cache, read-only, [2017-01-01, 2024-01-01) only. Every read carries a parquet filter, so a bar at or after
2024-01-01 never reaches memory, and no argument lifts it: bars from 2024 on are read only by holdout.py, from strategy G's
own file, after a valid lock.

The number of missing hours is measured at run time from the ts column alone: EXPECTED_HOURS minus the distinct ts in the
window. It is checked before any price is read, because a failed gate ends strategy G for good and a damaged cache must not
reach it.

The lock: lock_valid is True only for a JSON object of kind LOCK_KIND whose sha256 is the digest of its LOCK_BOUND fields. A
file that merely has the name or the shape opens nothing."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

from ewbot.gtrend.config import END_TS, MAX_MISSING_HOURS, START_TS
from ewbot.types import H1

PRODUCT = "BTC-USD"
EXPECTED_HOURS = (END_TS - START_TS) // H1  # 61,344: 2,556 days
LAST_TS = END_TS - H1  # 2023-12-31 23:00 UTC
_WINDOW = [("ts", ">=", START_TS), ("ts", "<", END_TS)]
_COLUMNS = ["ts", "open", "high", "low", "close", "volume"]

LOCK_KIND = "ewbot-gtrend-holdout"
LOCK_VERSION = 1
LOCK_BOUND = ("kind", "version", "product", "n", "config", "criteria", "code", "a_modules", "pre2024", "count_sha256",
              "walkforward_sha256", "holdout_start", "replay_anchor", "last_bar_ts", "split_ts", "window_end_ts")


class DataWindowError(ValueError):
    """The bars reach 2024, do not cover the window, or miss too many hours."""


class LockError(ValueError):
    """holdout-g.lock is missing or is not a valid strategy-G lock."""


@dataclass(frozen=True, slots=True)
class Coverage:
    first_ts: int | None
    last_ts: int | None
    rows: int  # distinct hours in the window
    missing_hours: int


def cache_file(cache_dir: Path) -> Path:
    return Path(cache_dir) / f"{PRODUCT}_1h.parquet"


def read_ts(path: Path) -> np.ndarray:
    """The ts column of the window. No price is read."""
    return pd.read_parquet(path, engine="pyarrow", columns=["ts"], filters=_WINDOW)["ts"].to_numpy(dtype=np.int64)


def coverage(ts: np.ndarray) -> Coverage:
    uniq = np.unique(ts[(ts >= START_TS) & (ts < END_TS)])
    first, last = (int(uniq[0]), int(uniq[-1])) if uniq.size else (None, None)
    return Coverage(first, last, int(uniq.size), EXPECTED_HOURS - int(uniq.size))


def check_coverage(ts: np.ndarray) -> None:
    cov = coverage(ts)
    if cov.first_ts != START_TS or cov.last_ts != LAST_TS:
        raise DataWindowError(
            f"the cache must run from 2017-01-01 00:00 to 2023-12-31 23:00 UTC, got ts {cov.first_ts} .. {cov.last_ts}: "
            "the stage needs the whole window"
        )
    if cov.missing_hours > MAX_MISSING_HOURS:
        raise DataWindowError(
            f"the cache misses {cov.missing_hours} of {EXPECTED_HOURS} hours, the limit is {MAX_MISSING_HOURS}: "
            "too many flat filled bars for a stage that cannot be repeated"
        )


def refuse_2024(df1h: pd.DataFrame) -> None:
    if len(df1h) and int(df1h["ts"].max()) >= END_TS:
        raise DataWindowError("the bars reach 2024-01-01: strategy G reads nothing from 2024 on before its lock")


def load_btc_1h(cache_dir: Path) -> pd.DataFrame:
    """The window's bars, sorted. Refuses a cache that fails check_coverage before reading a price."""
    path = cache_file(cache_dir)
    check_coverage(read_ts(path))
    df = pd.read_parquet(path, engine="pyarrow", columns=_COLUMNS, filters=_WINDOW)
    df = df.astype({"ts": "int64", **{c: "float64" for c in _COLUMNS[1:]}})
    df = df.sort_values("ts", kind="stable").reset_index(drop=True)
    refuse_2024(df)
    return df


def bars_sha256(df1h: pd.DataFrame) -> str:
    """sha256 of the bars in ts order: their ts (int64) and open/high/low/close/volume (float64). Stages 2 and 3 run only on
    the bars stage 1 ran on."""
    w = df1h.sort_values("ts", kind="stable")
    h = hashlib.sha256()
    h.update(w["ts"].to_numpy(dtype=np.int64).tobytes())
    for col in _COLUMNS[1:]:
        h.update(w[col].to_numpy(dtype=np.float64).tobytes())
    return h.hexdigest()


def lock_digest(lock: Mapping[str, Any]) -> str:
    """sha256 of the sorted compact JSON of the lock's LOCK_BOUND fields."""
    blob = json.dumps({k: lock.get(k) for k in LOCK_BOUND}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def lock_valid(lock_path: Path) -> bool:
    p = Path(lock_path)
    if not p.is_file():
        return False
    try:
        lock = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(lock, dict) and lock.get("kind") == LOCK_KIND and lock.get("sha256") == lock_digest(lock)


def read_lock(lock_path: Path) -> dict[str, Any]:
    if not lock_valid(lock_path):
        raise LockError(f"{lock_path} is missing or not a valid strategy-G lock (its sha256 must be the digest of its fields)")
    return json.loads(Path(lock_path).read_text(encoding="utf-8"))
```

- [ ] **Step 4: 통과를 확인한다**

Run: `uv run --group live pytest tests/gtrend/test_data.py -q`
Expected: `22 passed`

- [ ] **Step 5: 커밋**

```bash
git add src/ewbot/gtrend/data.py tests/gtrend/test_data.py
git commit -m "feat(gtrend): pre-2024 reader with the parquet filter, bar hash and lock validity"
```

### Task 4: ① 횟수 점검

**Files:**
- Create: `src/ewbot/gtrend/count.py`
- Test: `tests/gtrend/test_count.py`

**Interfaces:**
- Consumes:
  - `ewbot.gtrend.config`: `CANDIDATES`, `COUNT_EQUITY`, `GATE_MEDIAN_ENTRIES`, `MAX_MISSING_HOURS`, `MONTHS`, `exit_bars`
  - `ewbot.gtrend.data`: `bars_sha256`, `coverage`, `refuse_2024`
  - `ewbot.gtrend.engine.simulate` (`.entry_ts`만 읽는다)
- Produces:
  - `REPORT_KIND = "ewbot-gtrend-count"`, `FROZEN_FILES = ("config.py", "rules.py", "engine.py")`, `PROCEED = "PROCEED"`, `STOP = "STOP"`
  - `frozen_hashes() -> dict[str, str]`, `tally_entries(entry_ts: Iterable[int]) -> dict[int, int]`, `run_count(df1h: pd.DataFrame, workers: int = 1) -> dict[int, dict[int, int]]`, `decide(totals: Mapping[int, int]) -> dict[str, Any]`, `build_report(results, df1h) -> dict[str, Any]`, `report_lines(rep) -> list[str]`
  - 보고서 키: `kind, window, data{first_ts,last_ts,rows,missing_hours,max_missing_hours,sha256}, code{config.py,rules.py,engine.py}, capital, candidates[{n,exit_bars,entries,monthly,by_year}], threshold_entries, threshold_monthly, median_entries, median_monthly, passed, verdict, stage2_candidates`

- [ ] **Step 1: 테스트를 쓴다**

**`tests/gtrend/test_count.py`**

```python
from __future__ import annotations

import ast
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

import ewbot.gtrend
from ewbot.backtest.runner import utc_ts
from ewbot.gtrend import count
from ewbot.gtrend.config import CANDIDATES, COUNT_EQUITY, END_TS, GATE_MEDIAN_ENTRIES, START_TS
from ewbot.gtrend.data import LAST_TS, DataWindowError, bars_sha256
from tests.gtrend.helpers import T0, B, flip_path

PRICES = {c: 1.0 for c in ("open", "high", "low", "close", "volume")}
FRAME = pd.DataFrame({"ts": pd.Series([START_TS, LAST_TS], dtype="int64"), **PRICES})


def totals(a: int, b: int, c: int, d: int) -> dict[int, int]:
    return dict(zip(CANDIDATES, (a, b, c, d)))


def results(n: int) -> dict[int, dict[int, int]]:
    return {c: {2019: n} for c in CANDIDATES}


# ----------------------------------------------------------------------------- counting


def test_the_fixed_values():
    assert GATE_MEDIAN_ENTRIES == 84
    assert len(CANDIDATES) == 4
    assert count.FROZEN_FILES == ("config.py", "rules.py", "engine.py")


def test_tally_groups_by_the_utc_year_of_the_entry():
    boundary = utc_ts("2018-01-01")
    assert count.tally_entries([boundary - 3600, boundary, boundary + 3600]) == {2017: 1, 2018: 2}
    assert count.tally_entries([]) == {}


class OnlyEntries:
    """A run result that fails if anything but the entry times is read."""

    entry_ts = (utc_ts("2019-03-01"), utc_ts("2019-04-01"), utc_ts("2021-05-01"))

    @property
    def equity(self) -> Any:
        raise AssertionError("the count read the equity curve")

    @property
    def trades(self) -> Any:
        raise AssertionError("the count read a trade")


def test_the_worker_returns_counts_by_year_reads_entry_times_only_and_runs_on_the_count_s_capital(monkeypatch):
    seen = {}

    def fake_simulate(df1h, n, **kw):
        seen.update(df=df1h, n=n, kw=kw)
        return OnlyEntries()

    monkeypatch.setattr(count, "simulate", fake_simulate)
    marker = object()
    count._setup_worker(marker)
    assert count._count_candidate(55) == (55, {2019: 2, 2021: 1})
    assert seen == {"df": marker, "n": 55, "kw": {"equity0": COUNT_EQUITY}}
    assert COUNT_EQUITY == 1e60


def test_counts_of_a_hand_computed_path():
    """flip_path has two entries for N = 20 (test_engine has the prices) and is too short for the other candidates."""
    assert count.run_count(flip_path()) == {20: {2017: 2}, 40: {}, 55: {}, 100: {}}


def test_two_worker_processes_match_one_process():
    assert count.run_count(flip_path(), workers=2) == count.run_count(flip_path(), workers=1) == {
        20: {2017: 2}, 40: {}, 55: {}, 100: {}}


def test_a_frame_reaching_2024_is_refused_before_any_run(monkeypatch):
    def boom(*a: Any, **kw: Any) -> None:
        raise AssertionError("a run started")

    monkeypatch.setattr(count, "simulate", boom)
    with pytest.raises(DataWindowError, match="2024"):
        count.run_count(pd.DataFrame({"ts": [END_TS]}))


def test_a_failed_worker_raises_and_is_never_counted_as_zero_entries(monkeypatch):
    def fail_on_55(df1h, n, **kw):
        if n == 55:
            raise RuntimeError("worker died")
        return OnlyEntries()

    monkeypatch.setattr(count, "simulate", fail_on_55)
    with pytest.raises(RuntimeError, match="worker died"):
        count.run_count(flip_path())


# ----------------------------------------------------------------------------- the gate


def test_a_median_of_exactly_84_entries_proceeds():
    out = count.decide(totals(84, 84, 84, 84))
    assert out["verdict"] == count.PROCEED and out["passed"] is True
    assert out["median_entries"] == 84 and out["median_monthly"] == 1.0
    assert out["threshold_entries"] == 84 and out["threshold_monthly"] == 1.0
    assert out["stage2_candidates"] == [20, 40, 55, 100]


def test_the_median_of_four_is_the_mean_of_the_middle_two():
    assert count.decide(totals(0, 83, 85, 500))["median_entries"] == 84.0
    assert count.decide(totals(0, 83, 85, 500))["verdict"] == count.PROCEED
    assert count.decide(totals(500, 85, 83, 0))["verdict"] == count.PROCEED  # the order of the candidates does not matter
    assert count.decide(totals(0, 83, 84, 500))["median_entries"] == 83.5
    assert count.decide(totals(0, 83, 84, 500))["verdict"] == count.STOP


def test_one_large_candidate_does_not_carry_the_gate():
    assert count.decide(totals(10, 10, 10, 10_000))["verdict"] == count.STOP


def test_the_gate_takes_the_four_candidates_only():
    with pytest.raises(ValueError, match="candidates"):
        count.decide({20: 500})
    with pytest.raises(ValueError, match="candidates"):
        count.decide({**totals(1, 1, 1, 1), 30: 1})


def test_a_candidate_below_84_entries_is_left_out_of_stage_2_even_when_the_gate_passes():
    assert count.decide(totals(390, 234, 204, 83))["stage2_candidates"] == [20, 40, 55]
    assert count.decide(totals(390, 234, 204, 84))["stage2_candidates"] == [20, 40, 55, 100]
    assert count.decide(totals(390, 100, 68, 50))["stage2_candidates"] == [20, 40]  # median 84: at least two always remain
    assert count.decide(totals(390, 100, 67, 50))["stage2_candidates"] == []  # median 83.5: the gate failed, no stage 2


# ----------------------------------------------------------------------------- the report


def test_the_report_has_per_candidate_counts_the_median_the_verdict_the_measured_hours_and_the_frozen_code():
    res = results(84)
    res[55] = {2023: 2, 2017: 100}
    rep = count.build_report(res, FRAME)
    row = next(r for r in rep["candidates"] if r["n"] == 55)
    assert row == {"n": 55, "exit_bars": 27, "entries": 102, "monthly": 102 / 84, "by_year": {"2017": 100, "2023": 2}}
    assert list(row["by_year"]) == ["2017", "2023"]
    assert [r["n"] for r in rep["candidates"]] == [20, 40, 55, 100]
    assert rep["kind"] == count.REPORT_KIND == "ewbot-gtrend-count"
    assert rep["window"] == {"start": "2017-01-01", "end": "2024-01-01", "months": 84}
    assert rep["data"] == {"first_ts": START_TS, "last_ts": LAST_TS, "rows": 2, "missing_hours": 61_342,
                           "max_missing_hours": 300, "sha256": bars_sha256(FRAME)}
    assert rep["median_entries"] == 84 and rep["verdict"] == count.PROCEED
    assert rep["stage2_candidates"] == [20, 40, 55, 100] and rep["capital"] == 1e60
    json.dumps(rep)


def test_the_report_records_the_sha256_of_the_three_frozen_files():
    pkg = Path(ewbot.gtrend.__file__).resolve().parent
    want = {name: hashlib.sha256((pkg / name).read_bytes()).hexdigest() for name in ("config.py", "rules.py", "engine.py")}
    assert count.frozen_hashes() == want
    assert count.build_report(results(84), FRAME)["code"] == want


def test_the_printed_lines_show_each_candidate_the_median_the_verdict_and_the_frozen_files():
    rep = count.build_report(results(84), FRAME)
    lines = count.report_lines(rep)
    assert f"cache: 2 hours, 61342 missing (limit 300), sha256 {bars_sha256(FRAME)[:12]}" in lines
    assert "N=20 exit=10: 84 entries, 1.00 per month" in lines
    assert "N=100 exit=50: 84 entries, 1.00 per month" in lines
    assert sum(line.startswith("N=") for line in lines) == 4
    assert "median of 4 candidates = 84.0 entries = 1.000 per month (needs >= 84 entries)" in lines
    assert "verdict: PROCEED" in lines
    assert "stage 2 candidates (>= 84 entries): N=20, N=40, N=55, N=100" in lines
    frozen = next(line for line in lines if line.startswith("frozen from now on: "))
    assert all(f"{name} {digest[:12]}" in frozen for name, digest in rep["code"].items())


def test_a_failed_gate_says_strategy_g_ends():
    lines = count.report_lines(count.build_report(results(83), FRAME))
    assert "verdict: STOP" in lines and any("strategy G ends here" in line for line in lines)
    assert not any(line.startswith("stage 2 candidates") for line in lines)


# ----------------------------------------------------------------------------- no performance value (spec 5.1, 6)

ALLOWED_KEYS = {"kind", "window", "start", "end", "months", "data", "first_ts", "last_ts", "rows", "missing_hours",
                "max_missing_hours", "sha256", "code", "config.py", "rules.py", "engine.py", "capital", "candidates", "n",
                "exit_bars", "entries", "monthly", "by_year", "threshold_entries", "threshold_monthly", "median_entries",
                "median_monthly", "passed", "verdict", "stage2_candidates"}
PERFORMANCE_WORDS = re.compile(
    r"\b(pnl|profit|loss|returns?|sharpe|sortino|calmar|drawdown|max_dd|cagr|win_rate|avg_r|r_multiple|equity|exposure|"
    r"exit_reason|funding|fees?)\b", re.I)
PERFORMANCE_MODULES = {"metrics", "report", "benchmarks", "holdout", "walkforward", "research"}
PERFORMANCE_NAMES = {"compute_metrics", "evaluate_criteria", "trade_stats", "bootstrap_ci", "breakdowns", "buy_hold", "folds",
                     "walk_forward"}
RESULT_ATTRS = {"trades", "equity", "pnl", "fees", "funding", "exit_reason", "exit_ts", "exit_price", "entry_price", "contracts",
                "direction", "stop", "cash", "r_multiple", "skipped", "halted_ts"}


def _performance_refs(tree: ast.AST) -> list[str]:
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name.split(".")[-1] in PERFORMANCE_MODULES]
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[-1] in PERFORMANCE_MODULES:
                found.append(str(node.module))
            found += [a.name for a in node.names if a.name in PERFORMANCE_MODULES | PERFORMANCE_NAMES]
        elif isinstance(node, ast.Attribute) and node.attr in RESULT_ATTRS | PERFORMANCE_NAMES:
            found.append(node.attr)
        elif isinstance(node, ast.Name) and node.id in PERFORMANCE_NAMES:
            found.append(node.id)
    return found


@pytest.mark.parametrize(
    "src",
    [
        "import ewbot.backtest.metrics",
        "from ewbot.backtest.metrics import compute_metrics",
        "from ewbot.backtest import metrics",
        "from ewbot.gtrend import research",
        "compute_metrics(a, b)",
        "t.pnl",
        "res.equity",
        "res.trades",
    ],
)
def test_the_performance_guard_catches(src):
    assert _performance_refs(ast.parse(src))


def test_count_py_refers_to_no_performance_code_and_no_trade_result():
    assert _performance_refs(ast.parse(Path(count.__file__).read_text(encoding="utf-8"))) == []


def test_importing_the_count_loads_no_performance_wave_or_strategy_code():
    code = ("import sys, ewbot.gtrend.count\n"
            "bad = ('ewbot.backtest', 'ewbot.waves', 'ewbot.strategy', 'ewbot.engine', 'ewbot.paper', 'ewbot.live',\n"
            "       'ewbot.stratb', 'ewbot.paperb', 'ewbot.aeth', 'ewbot.execution.paper', 'ewbot.gtrend.research',\n"
            "       'ewbot.gtrend.holdout')\n"
            "print(sorted(m for m in sys.modules if m.startswith(bad)), 'ewbot.gtrend.engine' in sys.modules)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "[] True"  # True: the guard looked at a process that did load the engine


def _keys(o: Any) -> set[str]:
    if isinstance(o, dict):
        return set(o) | {k for v in o.values() for k in _keys(v)}
    if isinstance(o, (list, tuple)):
        return {k for v in o for k in _keys(v)}
    return set()


@pytest.mark.parametrize("n", [84, 83], ids=["proceed", "stop"])
def test_the_report_and_the_printed_lines_hold_no_performance_value(n):
    rep = count.build_report(results(n), FRAME)
    years = {k for k in _keys(rep) if re.fullmatch(r"\d{4}", k)}
    assert years and _keys(rep) - years <= ALLOWED_KEYS
    assert not PERFORMANCE_WORDS.search(json.dumps(rep))
    assert not PERFORMANCE_WORDS.search("\n".join(count.report_lines(rep)))


def test_the_word_guard_catches():
    assert PERFORMANCE_WORDS.search('{"sharpe": 1.0}') and PERFORMANCE_WORDS.search("equity 10000")


def test_a_real_run_s_report_holds_no_performance_value():
    df = flip_path()
    rep = count.build_report(count.run_count(df), df)
    assert rep["candidates"][0]["entries"] == 2  # non-vacuity: a run with entries
    assert not PERFORMANCE_WORDS.search(json.dumps(rep))
    assert df["ts"].iloc[0] == T0 and df["ts"].iloc[-1] == T0 + 27 * B - 3600
```

- [ ] **Step 2: 실패를 확인한다**

Run: `uv run --group live pytest tests/gtrend/test_count.py -q`
Expected: 수집 오류, `ImportError: cannot import name 'count' from 'ewbot.gtrend'`

- [ ] **Step 3: 구현을 쓴다**

**`src/ewbot/gtrend/count.py`**

```python
"""Stage 1 of strategy G (Plan 9 spec 5.1): how many entries, and nothing else.

Every candidate runs once through the engine over [2017-01-01, 2024-01-01), with no loss limit and on COUNT_EQUITY, so that no
order can size to 0 contracts: one position at a time, and stops and flips depend on the path, so counting signals would be
wrong. A worker reads the entry times of the run and returns counts by UTC year. It never reads a trade or the equity curve,
and this module refers to no performance code.

The gate: a median over the 4 candidates of at least 84 entries, which is 1.0 per month, proceeds to stage 2. Otherwise
strategy G ends. A candidate below 84 entries is left out of stage 2 even when the gate passes. The window, the candidates
and the bar are constants, not options.

The report also records the sha256 of config.py, rules.py and engine.py: they are frozen from this run on (spec 3).

Run it through `ewbot gtrend count`: the workers are spawned, which needs the main guard of that entry point."""

from __future__ import annotations

import hashlib
import multiprocessing as mp
import statistics
import sys
from collections.abc import Iterable, Mapping
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from ewbot.gtrend.config import CANDIDATES, COUNT_EQUITY, GATE_MEDIAN_ENTRIES, MAX_MISSING_HOURS, MONTHS, exit_bars
from ewbot.gtrend.data import bars_sha256, coverage, refuse_2024
from ewbot.gtrend.engine import simulate

REPORT_KIND = "ewbot-gtrend-count"
FROZEN_FILES = ("config.py", "rules.py", "engine.py")
PROCEED = "PROCEED"
STOP = "STOP"
_NEXT = {
    PROCEED: "next: report to the user; stage 2 needs the user's approval",
    STOP: "spec 5: strategy G ends here; no walk-forward, no other variant",
}

ByYear = dict[int, int]

_WORKER: dict[str, Any] = {}  # per-process, set by the pool initializer


def frozen_hashes() -> dict[str, str]:
    """{file name: sha256 of its bytes} for the three files that are frozen once stage 1 has run."""
    here = Path(__file__).resolve().parent
    return {name: hashlib.sha256((here / name).read_bytes()).hexdigest() for name in FROZEN_FILES}


def tally_entries(entry_ts: Iterable[int]) -> ByYear:
    """{UTC year of the entry: entries}."""
    out: ByYear = {}
    for ts in entry_ts:
        year = datetime.fromtimestamp(ts, UTC).year
        out[year] = out.get(year, 0) + 1
    return out


def _setup_worker(df1h: pd.DataFrame) -> None:
    _WORKER["df1h"] = df1h


def _count_candidate(n: int) -> tuple[int, ByYear]:
    """One engine run of one candidate. Returns the counts and nothing else."""
    return n, tally_entries(simulate(_WORKER["df1h"], n, equity0=COUNT_EQUITY).entry_ts)


def run_count(df1h: pd.DataFrame, workers: int = 1) -> dict[int, ByYear]:
    """Every candidate once, in order. Refuses bars from 2024 on before any run. A worker that fails raises here."""
    refuse_2024(df1h)
    out: dict[int, ByYear] = {}
    if workers <= 1:
        _setup_worker(df1h)
        for n in CANDIDATES:
            out[n] = _count_candidate(n)[1]
            print(f"[count] N={n} done", file=sys.stderr, flush=True)
    else:
        with ProcessPoolExecutor(
            max_workers=min(workers, len(CANDIDATES)),
            mp_context=mp.get_context("spawn"),
            initializer=_setup_worker,
            initargs=(df1h,),
        ) as pool:
            for n, by_year in pool.map(_count_candidate, CANDIDATES):
                out[n] = by_year
                print(f"[count] N={n} done", file=sys.stderr, flush=True)
    return out


def decide(totals: Mapping[int, int]) -> dict[str, Any]:
    """Spec 5.1 on each candidate's entries over the window: the gate, and the candidates that reach stage 2."""
    if set(totals) != set(CANDIDATES):
        raise ValueError(f"the gate needs the candidates {CANDIDATES}, got {sorted(totals)}")
    median = statistics.median(totals.values())
    passed = median >= GATE_MEDIAN_ENTRIES
    return {
        "threshold_entries": GATE_MEDIAN_ENTRIES,
        "threshold_monthly": GATE_MEDIAN_ENTRIES / MONTHS,
        "median_entries": median,
        "median_monthly": median / MONTHS,
        "passed": passed,
        "verdict": PROCEED if passed else STOP,
        "stage2_candidates": [n for n in CANDIDATES if totals[n] >= GATE_MEDIAN_ENTRIES] if passed else [],
    }


def build_report(results: Mapping[int, ByYear], df1h: pd.DataFrame) -> dict[str, Any]:
    totals = {n: sum(by_year.values()) for n, by_year in results.items()}
    cov = coverage(df1h["ts"].to_numpy())
    return {
        "kind": REPORT_KIND,
        "window": {"start": "2017-01-01", "end": "2024-01-01", "months": MONTHS},
        "data": {"first_ts": cov.first_ts, "last_ts": cov.last_ts, "rows": cov.rows, "missing_hours": cov.missing_hours,
                 "max_missing_hours": MAX_MISSING_HOURS, "sha256": bars_sha256(df1h)},
        "code": frozen_hashes(),
        "capital": COUNT_EQUITY,
        "candidates": [
            {
                "n": n,
                "exit_bars": exit_bars(n),
                "entries": totals[n],
                "monthly": totals[n] / MONTHS,
                "by_year": {str(y): by_year[y] for y in sorted(by_year)},
            }
            for n, by_year in results.items()
        ],
        **decide(totals),
    }


def report_lines(rep: Mapping[str, Any]) -> list[str]:
    win, data = rep["window"], rep["data"]
    lines = [
        f"strategy G entries, {win['start']} .. {win['end']} (end exclusive), {win['months']} months",
        f"cache: {data['rows']} hours, {data['missing_hours']} missing (limit {data['max_missing_hours']}), "
        f"sha256 {data['sha256'][:12]}",
    ]
    for row in rep["candidates"]:
        lines.append(f"N={row['n']} exit={row['exit_bars']}: {row['entries']} entries, {row['monthly']:.2f} per month")
    lines.append(f"median of {len(rep['candidates'])} candidates = {rep['median_entries']} entries = "
                 f"{rep['median_monthly']:.3f} per month (needs >= {rep['threshold_entries']} entries)")
    lines.append(f"verdict: {rep['verdict']}")
    if rep["verdict"] == PROCEED:
        lines.append("stage 2 candidates (>= {} entries): {}".format(
            rep["threshold_entries"], ", ".join(f"N={n}" for n in rep["stage2_candidates"])))
    lines.append("frozen from now on: " + ", ".join(f"{name} {digest[:12]}" for name, digest in rep["code"].items()))
    lines.append(_NEXT[rep["verdict"]])
    return lines
```

- [ ] **Step 4: 통과를 확인한다**

Run: `uv run --group live pytest tests/gtrend/test_count.py -q`
Expected: `30 passed`

- [ ] **Step 5: 커밋**

```bash
git add src/ewbot/gtrend/count.py tests/gtrend/test_count.py
git commit -m "feat(gtrend): stage 1 count gate (counts only, frozen-file hashes, stage-2 candidates)"
```

### Task 5: ② 워크포워드

이 Task는 코드와 합성 데이터 테스트만 만든다. **`ewbot gtrend walkforward`를 실제 캐시에 대해 실행하지 않는다.**

**Files:**
- Create: `src/ewbot/gtrend/research.py`
- Modify: `tests/gtrend/helpers.py`(끝에 함수 둘을 더한다)
- Test: `tests/gtrend/test_research.py`

**Interfaces:**
- Consumes:
  - `ewbot.backtest.benchmarks.buy_hold(df1h, start_ts, end_ts, costs, equity0) -> tuple[list[EquityPoint], list[Trade]]`
  - `ewbot.backtest.metrics.compute_metrics(equity, trades, start_ts=None, end_ts=None) -> Metrics`(`total_return, cagr, max_dd, sharpe, sortino, calmar, win_rate, avg_r, n_trades, exposure`)
  - `ewbot.backtest.walkforward.folds() -> list[tuple[int, int, int, int]]`(학습 시작, 학습 끝, 확인 시작, 확인 끝)
  - `ewbot.gtrend.count`: `PROCEED`, `STOP`, `REPORT_KIND`, `decide`, `frozen_hashes`
  - `ewbot.gtrend.data`: `bars_sha256`, `refuse_2024`; `ewbot.gtrend.engine`: `EquityPoint`, `SimResult`, `Trade`, `simulate`
- Produces:
  - `REPORT_KIND = "ewbot-gtrend-walkforward"`, `ResearchError(ValueError)`
  - `file_sha256(path: Path) -> str`, `load_count_report(path: Path) -> tuple[dict[str, Any], str]`, `check_frozen(count_report) -> None`, `stage2_candidates(count_report) -> tuple[int, ...]`
  - `run_candidates(df1h, candidates) -> dict[int, SimResult]`, `pick(calmar: Mapping[int, float], n_trades: Mapping[int, int], order: Sequence[int]) -> int | None`, `evaluate(results, fold_list, equity0=INITIAL_EQUITY) -> dict[str, Any]`, `conditions(oos, bh, final_from_fold, n_folds) -> dict[str, bool]`, `sides(trades) -> dict`
  - `walk_forward(df1h: pd.DataFrame, count_report: Mapping[str, Any], count_sha256: str) -> dict[str, Any]`, `verify_report(rep) -> int`, `report_lines(rep) -> list[str]`
  - 보고서 키: `kind, window, count_sha256, code, data_sha256, candidates, min_train_trades, folds, oos, buy_hold, final, final_from_fold, conditions, verdict, info`
  - `tests.gtrend.helpers.random_walk(start_ts, end_ts, seed=7, price=1_000.0) -> pd.DataFrame`, `count_report(df, entries=(390, 234, 204, 132)) -> dict`

- [ ] **Step 1: 도우미를 더하고 테스트를 쓴다**

`tests/gtrend/helpers.py`의 끝에 아래를 더한다(앞의 내용은 그대로 둔다).

**`tests/gtrend/helpers.py`** (끝에 더한다. 앞의 마지막 줄과 사이에 빈 줄 둘)

```python
def random_walk(start_ts: int, end_ts: int, seed: int = 7, price: float = 1_000.0) -> pd.DataFrame:
    """Seeded hourly bars on [start_ts, end_ts): a synthetic path for the tests of stages 2 and 3. No market data."""
    import numpy as np

    rng = np.random.default_rng(seed)
    ts = np.arange(start_ts, end_ts, H, dtype=np.int64)
    close = price * np.exp(np.cumsum(rng.normal(0.00002, 0.008, ts.size)))
    open_ = np.concatenate([[price], close[:-1]])
    high = np.maximum(open_, close) * (1.0 + np.abs(rng.normal(0.0, 0.002, ts.size)))
    low = np.minimum(open_, close) * (1.0 - np.abs(rng.normal(0.0, 0.002, ts.size)))
    return pd.DataFrame({"ts": ts, "open": open_, "high": high, "low": low, "close": close, "volume": 1.0})


def count_report(df: pd.DataFrame, entries: tuple[int, int, int, int] = (390, 234, 204, 132)) -> dict:
    """A stage-1 report for ``df`` with the given entries of N = 20, 40, 55, 100 (hand-made counts; the real hashes)."""
    from ewbot.gtrend import count

    return count.build_report({n: {2019: e} for n, e in zip((20, 40, 55, 100), entries)}, df)
```

**`tests/gtrend/test_research.py`**

```python
"""Stage 2 on synthetic data only: hand-made scores and curves for the rules, a seeded random walk for the whole run."""

from __future__ import annotations

import copy
import json
import math

import pytest

from ewbot.backtest.runner import utc_ts
from ewbot.backtest.walkforward import folds
from ewbot.gtrend import research
from ewbot.gtrend.config import END_TS, INITIAL_EQUITY, MIN_TRAIN_TRADES, START_TS, WF_OOS_END, WF_OOS_START
from ewbot.gtrend.count import PROCEED, STOP
from ewbot.gtrend.data import DataWindowError
from ewbot.gtrend.engine import EquityPoint, SimResult, Trade
from ewbot.gtrend.research import ResearchError, conditions, evaluate, pick
from tests.gtrend.helpers import H, count_report, random_walk

ALL = (20, 40, 55, 100)
ENOUGH = dict.fromkeys(ALL, MIN_TRAIN_TRADES)


# ----------------------------------------------------------------------------- the pick of one training window


def test_the_fixed_values_of_stage_2():
    assert MIN_TRAIN_TRADES == 12
    f = folds()
    assert len(f) == 10 and f[0][2] == utc_ts(WF_OOS_START) and f[-1][3] == utc_ts(WF_OOS_END) == END_TS
    assert f[0][0] == START_TS  # the first training window starts with the data


def test_the_score_is_the_mean_calmar_of_a_candidate_and_its_neighbours():
    # 20: (1 + 2) / 2 = 1.5; 40: (1 + 2 + 3) / 3 = 2; 55: (2 + 3 + 0) / 3 = 1.67; 100: (3 + 0) / 2 = 1.5. Not 55, the highest
    # single Calmar.
    assert pick({20: 1.0, 40: 2.0, 55: 3.0, 100: 0.0}, ENOUGH, ALL) == 40


def test_a_candidate_needs_12_entries_and_a_finite_calmar():
    calmar = {20: 9.0, 40: 1.0, 55: 1.0, 100: 1.0}
    assert pick(calmar, ENOUGH, ALL) == 20  # (9 + 1) / 2 = 5
    assert pick(calmar, {**ENOUGH, 20: 11}, ALL) == 40  # 20 is out: 40 scores (1 + 1) / 2 = 1, a tie, the smaller N
    assert pick({**calmar, 20: math.inf}, ENOUGH, ALL) == 40
    assert pick({**calmar, 20: math.nan}, ENOUGH, ALL) == 40
    assert pick({40: 1.0, 55: 1.0, 100: 1.0}, ENOUGH, ALL) == 40  # a candidate without a score is out


def test_an_ineligible_neighbour_is_left_out_of_the_mean():
    # 40 has too few entries. 20 has no eligible neighbour left. 55: (5 + 1) / 2 = 3; 100: (5 + 1) / 2 = 3: a tie on the
    # score, so the higher own Calmar wins: 55.
    assert pick({20: 100.0, 40: 100.0, 55: 5.0, 100: 1.0}, {**ENOUGH, 40: 0}, ALL) == 55


def test_a_lone_eligible_candidate_is_not_picked():
    assert pick({20: 9.0, 40: 1.0, 55: 1.0, 100: 1.0}, {20: 12, 40: 0, 55: 0, 100: 0}, ALL) is None
    assert pick({20: 9.0, 40: 1.0, 55: 9.0, 100: 1.0}, {20: 12, 40: 0, 55: 12, 100: 0}, ALL) is None  # 20 and 55 are not adjacent
    assert pick({}, {}, ALL) is None


def test_neighbours_are_adjacent_among_the_candidates_that_reached_stage_2():
    # With N = 40 left out by stage 1, 20 and 55 are neighbours: 20 scores (9 + 1) / 2 = 5.
    assert pick({20: 9.0, 55: 1.0, 100: 1.0}, ENOUGH, (20, 55, 100)) == 20
    # Two candidates: both score the same mean, the higher own Calmar wins.
    assert pick({20: 1.0, 40: 3.0}, ENOUGH, (20, 40)) == 40
    assert pick({20: 2.0, 40: 2.0}, ENOUGH, (40, 20)) == 20  # a full tie: the smaller N, whatever the order given


def test_ties_go_to_the_higher_own_calmar_then_to_the_smaller_n():
    # 20: (2 + 2) / 2 = 2; 40: (2 + 2 + 1) / 3 = 1.67; 55: (2 + 1 + 3) / 3 = 2; 100: (1 + 3) / 2 = 2. Three scores of 2:
    # the own Calmars are 2, 1 and 3, so 100.
    assert pick({20: 2.0, 40: 2.0, 55: 1.0, 100: 3.0}, ENOUGH, ALL) == 100
    # 20: (3 + 1) / 2 = 2; 40 and 55: 5 / 3; 100: (1 + 3) / 2 = 2. Same score, same own Calmar: the smaller N.
    assert pick({20: 3.0, 40: 1.0, 55: 1.0, 100: 3.0}, ENOUGH, ALL) == 20
    # All four at 1.0: every score is 1.0 and every own Calmar is 1.0: the smallest N.
    assert pick(dict.fromkeys(ALL, 1.0), ENOUGH, ALL) == 20


# ----------------------------------------------------------------------------- stitching


def curve(values: list[float], t0: int = 0) -> tuple[EquityPoint, ...]:
    return tuple(EquityPoint(t0 + i * H, v) for i, v in enumerate(values))


def trade(entry_ts: int, direction: int = 1, pnl: float = 1.0) -> Trade:
    return Trade(entry_ts, entry_ts + H, direction, 1, 100.0, 101.0, 90.0, pnl, 0.0, 0.0, "EXIT", 0.1)


def result(values: list[float], entries: list[tuple[int, int, float]]) -> SimResult:
    trades = tuple(trade(ts, d, p) for ts, d, p in entries)
    return SimResult(tuple(t.entry_ts for t in trades), trades, curve(values), 0, None)


def test_the_stitched_curve_compounds_the_hourly_returns_of_each_fold_s_pick(monkeypatch):
    # Two folds of 2 hours each, tests [4h, 6h) and [6h, 8h). The scores are given: fold 1 picks 20, fold 2 picks 40.
    a = result([100, 100, 100, 100, 110, 121, 121, 121], [(4 * H, 1, 5.0), (7 * H, -1, -2.0)])  # +10%, +10% in fold 1
    b = result([50, 50, 50, 50, 50, 50, 25, 50], [(6 * H, -1, 7.0)])  # -50%, +100% in fold 2
    scores = iter([({20: 2.0, 40: 1.0}, {20: 12, 40: 12}), ({20: 1.0, 40: 2.0}, {20: 12, 40: 12})])
    monkeypatch.setattr(research, "_train_scores", lambda results, t0, t1: next(scores))
    ev = evaluate({20: a, 40: b}, [(0, 4 * H, 4 * H, 6 * H), (2 * H, 6 * H, 6 * H, 8 * H)], 1_000.0)
    assert [(p.ts, round(p.equity, 9)) for p in ev["stitched"]] == [
        (3 * H, 1_000.0), (4 * H, 1_100.0), (5 * H, 1_210.0), (6 * H, 605.0), (7 * H, 1_210.0)]
    assert [r["chosen"] for r in ev["folds"]] == [20, 40]
    assert [(t.entry_ts, t.direction) for t in ev["oos_trades"]] == [(4 * H, 1), (6 * H, -1)]  # each fold's own pick only
    assert (ev["final"], ev["final_from_fold"]) == (40, 1)
    assert ev["folds"][0]["oos"]["total_return"] == pytest.approx(0.21)


def test_a_fold_with_nothing_to_pick_stays_flat_and_the_final_candidate_is_the_last_pick(monkeypatch):
    a = result([100, 100, 100, 100, 110, 121, 121, 242], [])
    scores = iter([({20: 2.0, 40: 1.0}, {20: 12, 40: 12}), ({20: 2.0, 40: 1.0}, {20: 0, 40: 0})])
    monkeypatch.setattr(research, "_train_scores", lambda results, t0, t1: next(scores))
    ev = evaluate({20: a, 40: a}, [(0, 4 * H, 4 * H, 6 * H), (2 * H, 6 * H, 6 * H, 8 * H)], 1_000.0)
    assert [(p.ts, round(p.equity, 9)) for p in ev["stitched"]] == [
        (3 * H, 1_000.0), (4 * H, 1_100.0), (5 * H, 1_210.0), (6 * H, 1_210.0), (7 * H, 1_210.0)]
    assert [r["chosen"] for r in ev["folds"]] == [20, None] and ev["folds"][1]["oos"] is None
    assert (ev["final"], ev["final_from_fold"]) == (20, 0)  # not the last fold: condition 5 fails


def test_the_training_scores_come_from_the_training_window_of_each_single_run():
    # 13 entries, hours 1-13. Training window [0, 12h): 11 of them; [2h, 14h): 12.
    res = result([100.0 + i for i in range(16)], [(i * H, 1, 1.0) for i in range(1, 14)])
    calmar, ntr = research._train_scores({20: res}, 0, 12 * H)
    assert ntr == {20: 11} and calmar == {20: 0.0}  # a curve that never falls: max drawdown 0, Calmar 0.0 by A's definition
    assert research._train_scores({20: res}, 2 * H, 14 * H)[1] == {20: 12}


# ----------------------------------------------------------------------------- the verdict

GOOD = {"total_return": 0.5, "max_dd": 0.30, "sharpe": 1.2, "calmar": 0.9}
BH = {"total_return": 10.0, "max_dd": 0.77, "sharpe": 1.1, "calmar": 0.8}


def test_all_five_conditions_pass_together():
    c = conditions(GOOD, BH, 9, 10)
    assert c == {"oos_return_gt_0": True, "oos_max_dd_le_30pct": True, "sharpe_gt_buy_hold": True,
                 "calmar_gt_buy_hold": True, "final_from_last_fold": True, "passed": True}


@pytest.mark.parametrize(
    ("oos", "final_from_fold", "failed"),
    [
        ({**GOOD, "total_return": 0.0}, 9, "oos_return_gt_0"),  # strict
        ({**GOOD, "max_dd": 0.3001}, 9, "oos_max_dd_le_30pct"),  # 30% itself passes (GOOD)
        ({**GOOD, "sharpe": 1.1}, 9, "sharpe_gt_buy_hold"),  # strict
        ({**GOOD, "calmar": 0.8}, 9, "calmar_gt_buy_hold"),  # strict
        (GOOD, 8, "final_from_last_fold"),
        (GOOD, None, "final_from_last_fold"),
    ],
)
def test_each_condition_fails_alone(oos, final_from_fold, failed):
    c = conditions(oos, BH, final_from_fold, 10)
    assert c["passed"] is False
    assert [k for k, ok in c.items() if not ok and k != "passed"] == [failed]


def test_sides_split_the_trades_into_longs_and_shorts():
    s = research.sides([trade(0, 1, 5.0), trade(H, 1, -2.0), trade(2 * H, -1, 7.5)])
    assert s == {"long": {"n": 2, "pnl": 3.0}, "short": {"n": 1, "pnl": 7.5}}


# ----------------------------------------------------------------------------- stage 1's report as the entry ticket

WALK = random_walk(START_TS, END_TS)


def test_the_stage_2_candidates_are_decided_again_from_the_report_s_counts():
    assert research.stage2_candidates(count_report(WALK)) == (20, 40, 55, 100)
    assert research.stage2_candidates(count_report(WALK, (390, 234, 204, 83))) == (20, 40, 55)
    with pytest.raises(ResearchError, match="did not pass"):
        research.stage2_candidates(count_report(WALK, (390, 83, 84, 22)))
    edited = count_report(WALK, (390, 234, 204, 83))
    edited["stage2_candidates"] = [20, 40, 55, 100]
    with pytest.raises(ResearchError, match="do not follow"):
        research.stage2_candidates(edited)
    with pytest.raises(ResearchError, match="no usable counts"):
        research.stage2_candidates({"candidates": [{"n": 20}]})


def test_a_changed_frozen_file_is_refused(monkeypatch):
    rep = count_report(WALK)
    research.check_frozen(rep)
    for name in ("config.py", "rules.py", "engine.py"):
        changed = copy.deepcopy(rep)
        changed["code"][name] = "0" * 64
        with pytest.raises(ResearchError, match=name.replace(".", r"\.")):
            research.check_frozen(changed)
    with pytest.raises(ResearchError, match="does not record"):
        research.check_frozen({"code": {"config.py": rep["code"]["config.py"]}})


def test_the_count_report_is_read_with_the_sha256_of_its_bytes(tmp_path):
    path = tmp_path / "gtrend-count.json"
    with pytest.raises(ResearchError, match="comes first"):
        research.load_count_report(path)
    path.write_text(json.dumps(count_report(WALK), indent=1), encoding="utf-8")
    rep, sha = research.load_count_report(path)
    assert rep["kind"] == "ewbot-gtrend-count" and sha == research.file_sha256(path) and len(sha) == 64
    path.write_text(json.dumps({"kind": "ewbot-strate-count"}), encoding="utf-8")
    with pytest.raises(ResearchError, match="not a strategy-G stage-1 report"):
        research.load_count_report(path)


# ----------------------------------------------------------------------------- the whole stage on a random walk


@pytest.fixture(scope="module")
def walk_report() -> dict:
    return research.walk_forward(WALK, count_report(WALK, (390, 234, 204, 83)), "c" * 64)


def test_the_whole_walk_forward_runs_on_the_candidates_of_stage_1_and_reports_them(walk_report):
    rep = walk_report
    assert rep["kind"] == "ewbot-gtrend-walkforward" and rep["candidates"] == [20, 40, 55]
    assert rep["count_sha256"] == "c" * 64 and rep["code"] == count_report(WALK)["code"]
    assert rep["data_sha256"] == count_report(WALK)["data"]["sha256"]
    assert rep["window"]["oos_start_ts"] == utc_ts("2019-01-01") and rep["window"]["oos_end_ts"] == END_TS
    assert len(rep["folds"]) == 10 and rep["min_train_trades"] == 12
    for row in rep["folds"]:
        assert set(row["train_calmar"]) == set(row["train_trades"]) == {"20", "40", "55"}
        assert row["chosen"] in (20, 40, 55, None)
    assert rep["conditions"] == conditions(rep["oos"], rep["buy_hold"], rep["final_from_fold"], 10)
    assert rep["verdict"] == (PROCEED if rep["conditions"]["passed"] else STOP)
    assert rep["buy_hold"]["n_trades"] == 1
    assert set(rep["info"]["skipped_orders"]) == set(rep["info"]["full_window_trades"]) == {"20", "40", "55"}
    assert rep["info"]["oos_sides"]["long"]["n"] + rep["info"]["oos_sides"]["short"]["n"] == rep["oos"]["n_trades"] > 0
    json.dumps(rep, allow_nan=False)


def test_the_stitched_curve_of_the_whole_run_is_the_product_of_the_folds(walk_report):
    growth = 1.0
    for row in walk_report["folds"]:
        if row["oos"] is not None:
            growth *= 1.0 + row["oos"]["total_return"]
    assert walk_report["oos"]["total_return"] == pytest.approx(growth - 1.0)


def test_the_printed_lines_show_the_folds_both_curves_the_conditions_and_the_verdict(walk_report):
    lines = research.report_lines(walk_report)
    assert sum(line.startswith("fold ") for line in lines) == 10
    assert any(line.startswith("out of sample: return ") for line in lines)
    assert any(line.startswith("buy & hold: return ") for line in lines)
    assert sum(line.startswith(("ok  ", "FAIL")) for line in lines) == 5
    assert f"verdict: {walk_report['verdict']}" in lines


def test_the_walk_forward_refuses_other_bars_a_failed_stage_1_changed_code_and_2024():
    rep = count_report(WALK)
    other = random_walk(START_TS, END_TS, seed=8)
    with pytest.raises(ResearchError, match="not the ones stage 1 counted"):
        research.walk_forward(other, rep, "c" * 64)
    with pytest.raises(ResearchError, match="did not pass"):
        research.walk_forward(WALK, count_report(WALK, (10, 10, 10, 10)), "c" * 64)
    changed = copy.deepcopy(rep)
    changed["code"]["engine.py"] = "0" * 64
    with pytest.raises(ResearchError, match="engine"):
        research.walk_forward(WALK, changed, "c" * 64)
    late = random_walk(START_TS, END_TS + H)
    with pytest.raises(DataWindowError, match="2024"):
        research.walk_forward(late, rep, "c" * 64)


# ----------------------------------------------------------------------------- reading a stage-2 report back (for the lock)


def passing(rep: dict) -> dict:
    """The report with numbers that pass, its conditions and verdict made consistent."""
    out = copy.deepcopy(rep)
    out["oos"].update(GOOD)
    out["buy_hold"].update(BH)
    out["final"], out["final_from_fold"] = 40, 9
    out["conditions"] = conditions(out["oos"], out["buy_hold"], 9, 10)
    out["verdict"] = PROCEED
    return out


def test_a_passed_report_gives_its_final_candidate_and_an_inconsistent_or_failed_one_is_refused(walk_report):
    good = passing(walk_report)
    assert research.verify_report(good) == 40
    failed = copy.deepcopy(good)
    failed["oos"]["total_return"] = -0.1
    with pytest.raises(ResearchError, match="does not follow"):
        research.verify_report(failed)  # the numbers changed, the verdict did not
    failed["conditions"] = conditions(failed["oos"], failed["buy_hold"], 9, 10)
    failed["verdict"] = STOP
    with pytest.raises(ResearchError, match="did not pass"):
        research.verify_report(failed)
    with pytest.raises(ResearchError, match="not a strategy-G stage-2 report"):
        research.verify_report({"kind": "ewbot-gtrend-count"})
    outside = {**good, "final": 100}  # 100 did not reach stage 2 in this report
    with pytest.raises(ResearchError, match="did not pass"):
        research.verify_report(outside)
    assert INITIAL_EQUITY == 10_000.0
```

- [ ] **Step 2: 실패를 확인한다**

Run: `uv run --group live pytest tests/gtrend/test_research.py -q`
Expected: 수집 오류, `ImportError: cannot import name 'research' from 'ewbot.gtrend'`

- [ ] **Step 3: 구현을 쓴다**

**`src/ewbot/gtrend/research.py`**

```python
"""Stage 2 of strategy G (Plan 9 spec 5.2): the walk-forward on [2017-01-01, 2024-01-01).

Each candidate that reached stage 2 (stage 1's report: at least 84 entries) runs ONCE over the whole window on 10,000, with
G's costs and no loss limit; the folds slice those single runs (A's run_grid way). Folds are A's folds(): 24 months of
training, 6 of test, rolling by 6, test windows 2019H1 .. 2023H2.

Selection (A's pick_plateau rule on the one N axis): a candidate is eligible in a training window with at least
MIN_TRAIN_TRADES entries and a finite Calmar. Its neighbours are the candidates next to it in N order among those that
reached stage 2. Only an eligible candidate with at least one eligible neighbour can be picked. Score = mean Calmar of itself
and its eligible neighbours; the highest wins, ties go to the higher own Calmar, then to the smaller N. A fold with nothing to
pick stays flat.

Verdict on the stitched out-of-sample curve (2019-01-01 .. 2023-12-31): return > 0, max drawdown <= 30%, Sharpe and Calmar
above buy & hold of the same window with the same fee and slippage, and the final candidate picked in the last fold.

It runs only on the bars stage 1 counted (their sha256) and only while config.py, rules.py and engine.py are the files stage
1 recorded. Nothing here reads a bar from 2024 on."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pandas as pd

from ewbot.backtest.benchmarks import buy_hold
from ewbot.backtest.metrics import compute_metrics
from ewbot.backtest.walkforward import folds
from ewbot.data.candles import fill_gaps
from ewbot.gtrend.config import COSTS, INITIAL_EQUITY, MAX_DD, MIN_TRAIN_TRADES, WF_OOS_END, WF_OOS_START
from ewbot.gtrend.count import PROCEED, STOP, decide, frozen_hashes
from ewbot.gtrend.count import REPORT_KIND as COUNT_KIND
from ewbot.gtrend.data import bars_sha256, refuse_2024
from ewbot.gtrend.engine import EquityPoint, SimResult, Trade, simulate
from ewbot.types import H1

REPORT_KIND = "ewbot-gtrend-walkforward"
Fold = tuple[int, int, int, int]  # train start, train end, test start, test end
_NEXT = {
    PROCEED: "next: report to the user; the lock and the holdout need the user's approval",
    STOP: "spec 5: strategy G ends here; no lock, no 2024 data, no other variant",
}


class ResearchError(ValueError):
    """Stage 2 cannot run: stage 1 did not pass, or the code or the bars are not the ones stage 1 ran on."""


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_count_report(path: Path) -> tuple[dict[str, Any], str]:
    """(stage 1's report, the sha256 of the file's bytes)."""
    p = Path(path)
    if not p.is_file():
        raise ResearchError(f"{p} not found: stage 1 (`ewbot gtrend count`) comes first")
    try:
        rep = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ResearchError(f"{p} is not JSON: {exc}") from exc
    if not isinstance(rep, dict) or rep.get("kind") != COUNT_KIND:
        raise ResearchError(f"{p} is not a strategy-G stage-1 report")
    return rep, file_sha256(p)


def check_frozen(count_report: Mapping[str, Any]) -> None:
    """Refuse unless config.py, rules.py and engine.py are byte for byte the files stage 1 recorded (spec 3)."""
    now, then = frozen_hashes(), count_report.get("code")
    if not isinstance(then, dict) or set(then) != set(now):
        raise ResearchError("the stage-1 report does not record the frozen files")
    changed = sorted(name for name in now if then[name] != now[name])
    if changed:
        raise ResearchError(f"{changed} changed after stage 1 ran: the frozen files must not change (report to the user)")


def stage2_candidates(count_report: Mapping[str, Any]) -> tuple[int, ...]:
    """The candidates with at least 84 entries, decided again from the report's own counts."""
    try:
        totals = {int(row["n"]): int(row["entries"]) for row in count_report["candidates"]}
        verdict = decide(totals)
    except (KeyError, TypeError, ValueError) as exc:
        raise ResearchError(f"the stage-1 report has no usable counts: {exc!r}") from exc
    if verdict["verdict"] != PROCEED:
        raise ResearchError("stage 1 did not pass: strategy G ended at the count gate")
    if count_report.get("stage2_candidates") != verdict["stage2_candidates"]:
        raise ResearchError("the stage-1 report's stage2_candidates do not follow from its counts")
    return tuple(verdict["stage2_candidates"])


def run_candidates(df1h: pd.DataFrame, candidates: Sequence[int]) -> dict[int, SimResult]:
    """One run of each candidate over all of ``df1h``: G's costs and risk, 10,000, no loss limit."""
    refuse_2024(df1h)
    out: dict[int, SimResult] = {}
    for n in candidates:
        out[n] = simulate(df1h, n)
        print(f"[walkforward] N={n} done", file=sys.stderr, flush=True)
    return out


def _tie_key(x: float) -> float:
    """x rounded to 12 significant digits: equal means of differently sized sets compare equal."""
    return float(f"{x:.12g}")


def pick(calmar: Mapping[int, float], n_trades: Mapping[int, int], order: Sequence[int]) -> int | None:
    """The candidate of one training window, or None. ``order``: the stage-2 candidates in N order."""
    order = sorted(order)
    valid = {n for n in order if n_trades.get(n, 0) >= MIN_TRAIN_TRADES and math.isfinite(calmar.get(n, math.nan))}
    best: tuple[tuple[float, float], int] | None = None
    for i, n in enumerate(order):
        if n not in valid:
            continue
        near = [order[j] for j in (i - 1, i + 1) if 0 <= j < len(order) and order[j] in valid]
        if not near:
            continue  # a lone eligible candidate is a spike, not a plateau
        score = sum(calmar[m] for m in (n, *near)) / (1 + len(near))
        key = (_tie_key(score), _tie_key(calmar[n]))
        if best is None or key > best[0]:  # strictly greater: on a full tie the smaller N stays
            best = (key, n)
    return None if best is None else best[1]


def _train_scores(results: Mapping[int, SimResult], t0: int, t1: int) -> tuple[dict[int, float], dict[int, int]]:
    calmar: dict[int, float] = {}
    ntr: dict[int, int] = {}
    for n, res in results.items():
        m = compute_metrics(res.equity, res.trades, t0, t1)
        calmar[n], ntr[n] = m.calmar, m.n_trades
    return calmar, ntr


def _oos_returns(res: SimResult, t0: int, t1: int) -> list[tuple[int, float]]:
    """Hourly returns of the equity points with t0 <= ts < t1; the first is measured against the last point before t0."""
    out: list[tuple[int, float]] = []
    eq = res.equity
    for i in range(1, len(eq)):
        t = eq[i].ts
        if t < t0:
            continue
        if t >= t1:
            break
        prev = eq[i - 1].equity
        out.append((t, eq[i].equity / prev - 1.0 if prev > 0 else 0.0))
    return out


def evaluate(results: Mapping[int, SimResult], fold_list: Sequence[Fold], equity0: float = INITIAL_EQUITY) -> dict[str, Any]:
    """Pick on each training window, then stitch each fold's test slice of the picked candidate's hourly returns into one
    compounded curve. ``final`` is the pick of the LAST fold that picked anything, ``final_from_fold`` that fold's index."""
    order = sorted(results)
    rows: list[dict[str, Any]] = []
    stitched: list[EquityPoint] = []
    oos_trades: list[Trade] = []
    cur = float(equity0)
    if fold_list:
        stitched.append(EquityPoint(fold_list[0][2] - H1, cur))
    final: int | None = None
    final_from_fold: int | None = None
    for k, (tr0, tr1, te0, te1) in enumerate(fold_list):
        calmar, ntr = _train_scores(results, tr0, tr1)
        chosen = pick(calmar, ntr, order)
        row: dict[str, Any] = {"train": [tr0, tr1], "test": [te0, te1], "chosen": chosen,
                               "train_calmar": {str(n): calmar[n] for n in order},
                               "train_trades": {str(n): ntr[n] for n in order}, "oos": None}
        if chosen is None:
            stitched.extend(EquityPoint(t, cur) for t in range(te0, te1, H1))
        else:
            res = results[chosen]
            for t, r in _oos_returns(res, te0, te1):
                cur *= 1.0 + r
                stitched.append(EquityPoint(t, cur))
            oos_trades.extend(t for t in res.trades if te0 <= t.entry_ts < te1)
            row["oos"] = dataclasses.asdict(compute_metrics(res.equity, res.trades, te0, te1))
            final, final_from_fold = chosen, k
        rows.append(row)
    return {"folds": rows, "stitched": stitched, "oos_trades": oos_trades, "final": final, "final_from_fold": final_from_fold}


def conditions(oos: Mapping[str, Any], bh: Mapping[str, Any], final_from_fold: int | None, n_folds: int) -> dict[str, bool]:
    """Spec 5.2's five conditions; ``passed`` is all of them."""
    c = {
        "oos_return_gt_0": bool(oos["total_return"] > 0),
        "oos_max_dd_le_30pct": bool(oos["max_dd"] <= MAX_DD),
        "sharpe_gt_buy_hold": bool(oos["sharpe"] > bh["sharpe"]),
        "calmar_gt_buy_hold": bool(oos["calmar"] > bh["calmar"]),
        "final_from_last_fold": final_from_fold is not None and final_from_fold == n_folds - 1,
    }
    c["passed"] = all(c.values())
    return c


def sides(trades: Sequence[Trade]) -> dict[str, dict[str, float | int]]:
    """Entries and profit and loss of the longs and of the shorts (information only)."""
    out: dict[str, dict[str, float | int]] = {}
    for name, d in (("long", 1), ("short", -1)):
        sel = [t for t in trades if t.direction == d]
        out[name] = {"n": len(sel), "pnl": float(sum(t.pnl for t in sel))}
    return out


def walk_forward(df1h: pd.DataFrame, count_report: Mapping[str, Any], count_sha256: str) -> dict[str, Any]:
    """Stage 2's report. Refuses changed frozen files, a stage 1 that did not pass, and bars other than stage 1's."""
    check_frozen(count_report)
    candidates = stage2_candidates(count_report)
    refuse_2024(df1h)
    data_sha = bars_sha256(df1h)
    if data_sha != count_report.get("data", {}).get("sha256"):
        raise ResearchError("the cached bars before 2024 are not the ones stage 1 counted")
    results = run_candidates(df1h, candidates)
    fold_list = folds()
    ev = evaluate(results, fold_list)
    oos0, oos1 = fold_list[0][2], fold_list[-1][3]
    oos = dataclasses.asdict(compute_metrics(ev["stitched"], ev["oos_trades"]))
    bh_equity, bh_trades = buy_hold(fill_gaps(df1h), oos0, oos1, COSTS, INITIAL_EQUITY)
    bh = dataclasses.asdict(compute_metrics(bh_equity, bh_trades))
    cond = conditions(oos, bh, ev["final_from_fold"], len(fold_list))
    return {
        "kind": REPORT_KIND,
        "window": {"start": "2017-01-01", "end": "2024-01-01", "oos_start": WF_OOS_START, "oos_end": WF_OOS_END,
                   "oos_start_ts": oos0, "oos_end_ts": oos1},
        "count_sha256": count_sha256,
        "code": frozen_hashes(),
        "data_sha256": data_sha,
        "candidates": list(candidates),
        "min_train_trades": MIN_TRAIN_TRADES,
        "folds": ev["folds"],
        "oos": oos,
        "buy_hold": bh,
        "final": ev["final"],
        "final_from_fold": ev["final_from_fold"],
        "conditions": cond,
        "verdict": PROCEED if cond["passed"] else STOP,
        "info": {
            "oos_sides": sides(ev["oos_trades"]),
            "skipped_orders": {str(n): results[n].skipped for n in candidates},
            "full_window_trades": {str(n): len(results[n].trades) for n in candidates},
        },
    }


def verify_report(rep: Mapping[str, Any]) -> int:
    """The final candidate of a stage-2 report that passed, with its verdict decided again from its own numbers."""
    try:
        ok = rep.get("kind") == REPORT_KIND
        cond = conditions(rep["oos"], rep["buy_hold"], rep["final_from_fold"], len(rep["folds"]))
        final = rep["final"]
    except (KeyError, TypeError, AttributeError) as exc:
        raise ResearchError(f"not a strategy-G stage-2 report: {exc!r}") from exc
    if not ok:
        raise ResearchError("not a strategy-G stage-2 report")
    if cond != rep.get("conditions") or rep.get("verdict") != (PROCEED if cond["passed"] else STOP):
        raise ResearchError("the stage-2 report's verdict does not follow from its numbers")
    if not cond["passed"] or final not in rep.get("candidates", []):
        raise ResearchError("stage 2 did not pass: strategy G ended at the walk-forward")
    return int(final)


def report_lines(rep: Mapping[str, Any]) -> list[str]:
    win, oos, bh, cond = rep["window"], rep["oos"], rep["buy_hold"], rep["conditions"]
    lines = [f"strategy G walk-forward, candidates {rep['candidates']}, out of sample {win['oos_start']} .. {win['oos_end']}"]
    for k, row in enumerate(rep["folds"]):
        o = row["oos"]
        tail = "flat (nothing to pick)" if o is None else (
            f"N={row['chosen']}: return {o['total_return']:+.2%}, max dd {o['max_dd']:.2%}, {o['n_trades']} trades")
        lines.append(f"fold {k + 1}: {tail}")
    for name, m in (("out of sample", oos), ("buy & hold", bh)):
        lines.append(f"{name}: return {m['total_return']:+.2%}, max dd {m['max_dd']:.2%}, Sharpe {m['sharpe']:.2f}, "
                     f"Calmar {m['calmar']:.2f}, {m['n_trades']} trades")
    lines.append(f"final candidate: N={rep['final']} (picked in fold {None if rep['final_from_fold'] is None else rep['final_from_fold'] + 1}"
                 f" of {len(rep['folds'])})")
    lines += [f"{'ok  ' if ok else 'FAIL'} {name}" for name, ok in cond.items() if name != "passed"]
    s = rep["info"]["oos_sides"]
    lines.append(f"information only - long: {s['long']['n']} trades, pnl {s['long']['pnl']:+.2f}; short: {s['short']['n']} trades, "
                 f"pnl {s['short']['pnl']:+.2f}; orders dropped at 0 contracts: {rep['info']['skipped_orders']}")
    lines.append(f"verdict: {rep['verdict']}")
    lines.append(_NEXT[rep["verdict"]])
    return lines
```

- [ ] **Step 4: 통과를 확인한다**

Run: `uv run --group live pytest tests/gtrend/test_research.py -q`
Expected: `26 passed`

- [ ] **Step 5: 커밋**

```bash
git add src/ewbot/gtrend/research.py tests/gtrend/helpers.py tests/gtrend/test_research.py
git commit -m "feat(gtrend): stage 2 walk-forward code (not run): selection, stitching, verdict, freeze check"
```

### Task 6: ③ 잠금, G 전용 캐시, 1회 실행

이 Task는 코드와 합성 데이터 테스트만 만든다. **`ewbot gtrend holdout lock`과 `ewbot gtrend holdout run`을 실행하지 않는다. 실제 `holdout-g.lock`을 만들지 않는다.**

**Files:**
- Create: `src/ewbot/gtrend/holdout.py`
- Test: `tests/gtrend/test_holdout.py`

**Interfaces:**
- Consumes:
  - `ewbot.data.coinbase_history.fetch_1h(product: str, start_ts: int, end_ts: int) -> pd.DataFrame`(시작 시각이 `[start_ts, end_ts)`인 봉)
  - `ewbot.backtest.benchmarks.buy_hold`, `ewbot.backtest.metrics.compute_metrics`, `ewbot.data.candles.fill_gaps`
  - `ewbot.gtrend.data`: `LOCK_KIND`, `LOCK_VERSION`, `PRODUCT`, `bars_sha256`, `coverage`, `lock_digest`, `read_lock`, `refuse_2024`
  - `ewbot.gtrend.research`: `check_frozen`, `file_sha256`, `load_count_report`, `sides`, `verify_report`
  - `ewbot.gtrend.engine`: `SimResult`, `simulate`; `ewbot.gtrend.config`의 ③ 상수
- Produces:
  - `LOCK_PATH`(저장소 루트의 `holdout-g.lock`), `A_MODULES`, `CHUNK_HOURS = 3000`, `CRITERIA`, `HoldoutGError(ValueError)`
  - `g_cache_file(cache_dir: Path) -> Path`(`BTC-USD_1h_g.parquet`), `gtrend_hashes() -> dict[str, str]`, `a_module_hashes() -> dict[str, str]`, `config_record(n: int) -> dict[str, Any]`
  - `committed_text(path) -> str | None`, `refuse_dirty(anchor, *ignore) -> None`, `commit_lock(path: Path, message: str) -> None`, `write_json(path, obj) -> None`, `committed_lock(lock_path) -> dict[str, Any]`
  - `create_lock(pre2024: pd.DataFrame, *, now_ts: int, count_path: Path, walkforward_path: Path, lock_path: Path = LOCK_PATH) -> dict[str, Any]`
  - `fetch_holdout_bars(cache_dir, *, lock_path=LOCK_PATH, fetch=fetch_1h) -> Path`, `load_holdout_bars(cache_dir, *, unlock_holdout_g: bool = False, lock_path=LOCK_PATH) -> pd.DataFrame`, `holdout_frame(pre2024, g_bars, last: int) -> tuple[pd.DataFrame, dict[str, Any]]`
  - `criteria(base, dear, bh, split_equity: float) -> dict[str, bool]`, `describe(base: SimResult, filled: pd.DataFrame) -> dict[str, Any]`
  - `run_holdout(pre2024: pd.DataFrame, *, confirm: bool, cache_dir: Path, lock_path: Path = LOCK_PATH, retry: bool = False, fetch=fetch_1h, commit=commit_lock) -> dict[str, Any]`, `result_lines(lock) -> list[str]`

- [ ] **Step 1: 테스트를 쓴다**

**`tests/gtrend/test_holdout.py`**

```python
"""Stage 3 on synthetic data only: seeded random-walk bars, hand-made reports, a throw-away git repository and a fake
fetcher. No test uses the network, the real data/cache or the real holdout-g.lock."""

from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path

import pandas as pd
import pytest

from ewbot.gtrend import holdout
from ewbot.gtrend.config import (
    COSTS,
    HOLDOUT_MAX_MISSING_HOURS,
    HOLDOUT_START,
    INITIAL_EQUITY,
    MIN_LAST_BAR_TS,
    REPLAY_ANCHOR,
    SPLIT_TS,
    WINDOW_END_TS,
)
from ewbot.gtrend.count import PROCEED
from ewbot.gtrend.data import LOCK_BOUND, DataWindowError, LockError, bars_sha256, cache_file, lock_digest, lock_valid
from ewbot.gtrend.engine import EquityPoint, SimResult, Trade
from ewbot.gtrend.holdout import HoldoutGError, create_lock, criteria, g_cache_file, holdout_frame, run_holdout
from ewbot.gtrend.research import ResearchError, conditions
from tests.gtrend.helpers import H, count_report, random_walk

LAST = MIN_LAST_BAR_TS + 5 * H  # the lock's last bar in these tests: 2026-11-22 04:00 UTC
NOW = LAST + H + 7  # a lock written at this instant has that last bar
PRE = random_walk(REPLAY_ANCHOR - 30 * 24 * H, HOLDOUT_START)  # the "cached bars before 2024" of these tests
POST = random_walk(HOLDOUT_START, LAST + 50 * H, seed=11, price=float(PRE["close"].iloc[-1]))  # runs past the last bar


def git(root: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True)
    return r.stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A git repository with one commit, a reports folder (untracked) and both stage reports, stage 2 passed with N = 40."""
    root = tmp_path / "repo"
    (root / "reports").mkdir(parents=True)
    git(root, "init", "-q")
    git(root, "config", "user.email", "test@example.com")
    git(root, "config", "user.name", "test")
    (root / "README.md").write_text("x\n", encoding="utf-8")
    git(root, "add", "README.md")
    git(root, "commit", "-q", "-m", "init")
    count_path = root / "reports" / "gtrend-count.json"
    count_path.write_text(json.dumps(count_report(PRE), indent=1), encoding="utf-8")
    (root / "reports" / "gtrend-walkforward.json").write_text(
        json.dumps(walkforward_report(count_path), indent=1), encoding="utf-8")
    return root


def walkforward_report(count_path: Path) -> dict:
    """A hand-made stage-2 report that passed with N = 40, bound to the stage-1 report at ``count_path``."""
    rep = json.loads(count_path.read_text(encoding="utf-8"))
    oos = {"total_return": 0.5, "max_dd": 0.2, "sharpe": 1.2, "calmar": 0.9, "n_trades": 100}
    bh = {"total_return": 10.0, "max_dd": 0.77, "sharpe": 1.1, "calmar": 0.8, "n_trades": 1}
    cond = conditions(oos, bh, 9, 10)
    return {"kind": "ewbot-gtrend-walkforward", "count_sha256": holdout.file_sha256(count_path), "code": rep["code"],
            "data_sha256": rep["data"]["sha256"], "candidates": [20, 40, 55, 100], "folds": [{}] * 10, "oos": oos,
            "buy_hold": bh, "final": 40, "final_from_fold": 9, "conditions": cond, "verdict": PROCEED}


def paths(root: Path) -> dict:
    return {"count_path": root / "reports" / "gtrend-count.json",
            "walkforward_path": root / "reports" / "gtrend-walkforward.json", "lock_path": root / "holdout-g.lock"}


def locked(root: Path) -> Path:
    """Write the lock and commit it; returns its path."""
    create_lock(PRE, now_ts=NOW, **paths(root))
    git(root, "add", "holdout-g.lock")
    git(root, "commit", "-q", "-m", "lock")
    return root / "holdout-g.lock"


class FakeFetch:
    """A's fetch_1h signature over the synthetic bars; records every window it was asked for."""

    def __init__(self, bars: pd.DataFrame = POST) -> None:
        self.bars = bars
        self.calls: list[tuple[str, int, int]] = []

    def __call__(self, product: str, start_ts: int, end_ts: int) -> pd.DataFrame:
        self.calls.append((product, start_ts, end_ts))
        return self.bars[(self.bars["ts"] >= start_ts) & (self.bars["ts"] < end_ts)].reset_index(drop=True)


def run(root: Path, **kw) -> dict:
    kw.setdefault("fetch", FakeFetch())
    return run_holdout(PRE, confirm=True, cache_dir=root / "cache", lock_path=root / "holdout-g.lock", **kw)


# ----------------------------------------------------------------------------- the lock


def test_the_lock_fixes_the_candidate_the_values_the_code_the_bars_the_reports_and_the_instants(repo):
    lock = create_lock(PRE, now_ts=NOW, **paths(repo))
    assert lock_valid(repo / "holdout-g.lock") and json.loads((repo / "holdout-g.lock").read_text()) == lock
    assert (lock["kind"], lock["version"], lock["product"], lock["n"]) == ("ewbot-gtrend-holdout", 1, "BTC-USD", 40)
    cfg = lock["config"]
    assert (cfg["n"], cfg["exit_bars"], cfg["bar_seconds"], cfg["atr_bars"], cfg["atr_stop_mult"]) == (40, 20, 14_400, 20, 2.0)
    assert (cfg["risk"]["risk_pct"], cfg["risk"]["max_leverage"], cfg["initial_equity"], cfg["max_dd"]) == (0.02, 3.0, 10_000.0, 0.30)
    assert (cfg["costs"]["fee_rate"], cfg["costs"]["slippage"], cfg["costs"]["funding_apr_long"]) == (0.00114, 0.0005, 0.10)
    assert cfg["costs_scaled"]["fee_rate"] == pytest.approx(0.00171) and cfg["costs_scaled"]["slippage"] == pytest.approx(0.00075)
    assert (cfg["cost_mult"], cfg["short_funding"], cfg["holdout_max_missing_hours"]) == (1.5, 0.0, 125)
    assert lock["code"] == holdout.gtrend_hashes() and set(lock["code"]) >= {"config.py", "rules.py", "engine.py", "holdout.py"}
    assert lock["a_modules"] == holdout.a_module_hashes() and "data/candles.py" in lock["a_modules"]
    assert lock["pre2024"]["sha256"] == bars_sha256(PRE) and lock["pre2024"]["rows"] == len(PRE)
    assert lock["count_sha256"] == holdout.file_sha256(paths(repo)["count_path"])
    assert lock["walkforward_sha256"] == holdout.file_sha256(paths(repo)["walkforward_path"])
    assert (lock["holdout_start"], lock["replay_anchor"], lock["last_bar_ts"]) == (HOLDOUT_START, REPLAY_ANCHOR, LAST)
    assert (lock["split_ts"], lock["window_end_ts"]) == (SPLIT_TS, WINDOW_END_TS)
    assert len(lock["criteria"]) == 6
    assert lock["sha256"] == lock_digest(lock) and set(LOCK_BOUND) <= set(lock)
    assert lock["attempts"] == [] and lock["first_run"] is None


def test_the_last_bar_is_the_last_complete_hour_of_the_clock_and_not_before_2026_11_21_23_utc(repo):
    with pytest.raises(HoldoutGError, match="2026-11-21 23:00"):
        create_lock(PRE, now_ts=MIN_LAST_BAR_TS + H - 1, **paths(repo))  # the 23:00 bar is not complete yet
    assert not (repo / "holdout-g.lock").exists()
    assert create_lock(PRE, now_ts=MIN_LAST_BAR_TS + H, **paths(repo))["last_bar_ts"] == MIN_LAST_BAR_TS


def test_the_lock_is_written_once_and_only_on_a_clean_tree(repo):
    (repo / "README.md").write_text("changed\n", encoding="utf-8")
    with pytest.raises(HoldoutGError, match="uncommitted changes"):
        create_lock(PRE, now_ts=NOW, **paths(repo))
    git(repo, "checkout", "--", "README.md")
    create_lock(PRE, now_ts=NOW, **paths(repo))
    with pytest.raises(HoldoutGError, match="written once"):
        create_lock(PRE, now_ts=NOW, **paths(repo))


def test_the_lock_needs_a_stage_2_that_passed_on_this_stage_1_report_and_these_bars(repo, monkeypatch):
    p = paths(repo)
    good = json.loads(p["walkforward_path"].read_text())

    def refused(rep: dict, exc: type, match: str) -> None:
        p["walkforward_path"].write_text(json.dumps(rep), encoding="utf-8")
        with pytest.raises(exc, match=match):
            create_lock(PRE, now_ts=NOW, **p)
        assert not p["lock_path"].exists()

    failed = copy.deepcopy(good)
    failed["oos"]["total_return"] = -0.1
    refused(failed, ResearchError, "does not follow")
    failed["conditions"], failed["verdict"] = conditions(failed["oos"], failed["buy_hold"], 9, 10), "STOP"
    refused(failed, ResearchError, "did not pass")
    refused({**good, "count_sha256": "0" * 64}, HoldoutGError, "not run on this stage-1 report")
    refused({**good, "data_sha256": "0" * 64}, HoldoutGError, "not the ones stages 1 and 2 ran on")
    p["walkforward_path"].write_text(json.dumps(good), encoding="utf-8")
    with pytest.raises(HoldoutGError, match="not the ones stages 1 and 2 ran on"):
        create_lock(PRE.iloc[1:], now_ts=NOW, **p)
    with pytest.raises(DataWindowError, match="2024"):
        create_lock(pd.concat([PRE, POST.iloc[:1]]), now_ts=NOW, **p)
    p["walkforward_path"].unlink()
    with pytest.raises(HoldoutGError, match="comes first"):
        create_lock(PRE, now_ts=NOW, **p)
    p["walkforward_path"].write_text(json.dumps(good), encoding="utf-8")
    monkeypatch.setattr("ewbot.gtrend.research.frozen_hashes", lambda: {**good["code"], "engine.py": "0" * 64})
    with pytest.raises(ResearchError, match="engine"):
        create_lock(PRE, now_ts=NOW, **p)
    assert not p["lock_path"].exists()


# ----------------------------------------------------------------------------- strategy G's bars from 2024 on


def test_nothing_is_fetched_or_read_without_a_valid_committed_lock(repo):
    fetch = FakeFetch()
    cache = repo / "cache"
    for text in (None, "{}", json.dumps({"kind": "ewbot-gtrend-holdout", "sha256": "0" * 64})):  # missing, a name, a shape
        if text is not None:
            (repo / "holdout-g.lock").write_text(text, encoding="utf-8")
        with pytest.raises(LockError, match="not a valid strategy-G lock"):
            holdout.fetch_holdout_bars(cache, lock_path=repo / "holdout-g.lock", fetch=fetch)
        with pytest.raises(LockError, match="not a valid strategy-G lock"):
            holdout.load_holdout_bars(cache, unlock_holdout_g=True, lock_path=repo / "holdout-g.lock")
    (repo / "holdout-g.lock").unlink()
    create_lock(PRE, now_ts=NOW, **paths(repo))  # valid, but not committed yet
    with pytest.raises(HoldoutGError, match="not committed as written"):
        holdout.fetch_holdout_bars(cache, lock_path=repo / "holdout-g.lock", fetch=fetch)
    with pytest.raises(HoldoutGError, match="not committed as written"):
        holdout.load_holdout_bars(cache, unlock_holdout_g=True, lock_path=repo / "holdout-g.lock")
    assert fetch.calls == [] and not cache.exists()


def test_the_fetch_fills_strategy_g_s_own_file_up_to_the_last_bar_and_never_a_s_cache(repo):
    lock_path = locked(repo)
    fetch = FakeFetch()
    path = holdout.fetch_holdout_bars(repo / "cache", lock_path=lock_path, fetch=fetch)
    assert path == g_cache_file(repo / "cache") == repo / "cache" / "BTC-USD_1h_g.parquet"
    assert [p.name for p in (repo / "cache").iterdir()] == ["BTC-USD_1h_g.parquet"] and not cache_file(repo / "cache").exists()
    stored = pd.read_parquet(path)
    assert (stored["ts"].iloc[0], stored["ts"].iloc[-1]) == (HOLDOUT_START, LAST)  # POST runs 49 hours further
    assert len(stored) == (LAST - HOLDOUT_START) // H + 1
    assert all(c[0] == "BTC-USD" and HOLDOUT_START <= c[1] < c[2] <= LAST + H for c in fetch.calls)
    assert fetch.calls[0][1] == HOLDOUT_START and fetch.calls[-1][2] == LAST + H
    again = FakeFetch()
    holdout.fetch_holdout_bars(repo / "cache", lock_path=lock_path, fetch=again)
    assert again.calls == []  # complete: nothing more to ask for


def test_an_interrupted_fetch_resumes_after_the_last_saved_bar(repo):
    lock_path = locked(repo)

    class Dies(FakeFetch):
        def __call__(self, product, start_ts, end_ts):
            if self.calls:
                raise RuntimeError("network down")
            return super().__call__(product, start_ts, end_ts)

    with pytest.raises(RuntimeError, match="network down"):
        holdout.fetch_holdout_bars(repo / "cache", lock_path=lock_path, fetch=Dies())
    saved = pd.read_parquet(g_cache_file(repo / "cache"))
    assert len(saved) == holdout.CHUNK_HOURS  # the first chunk was saved
    resume = FakeFetch()
    holdout.fetch_holdout_bars(repo / "cache", lock_path=lock_path, fetch=resume)
    assert resume.calls[0][1] == int(saved["ts"].iloc[-1]) + H
    assert pd.read_parquet(g_cache_file(repo / "cache"))["ts"].iloc[-1] == LAST


def test_reading_the_bars_from_2024_on_needs_the_keyword(repo):
    lock_path = locked(repo)
    holdout.fetch_holdout_bars(repo / "cache", lock_path=lock_path, fetch=FakeFetch())
    with pytest.raises(HoldoutGError, match="unlock_holdout_g=True"):
        holdout.load_holdout_bars(repo / "cache", lock_path=lock_path)
    with pytest.raises(HoldoutGError, match="unlock_holdout_g=True"):
        holdout.load_holdout_bars(repo / "cache", unlock_holdout_g=1, lock_path=lock_path)  # only the literal True
    df = holdout.load_holdout_bars(repo / "cache", unlock_holdout_g=True, lock_path=lock_path)
    assert (df["ts"].iloc[0], df["ts"].iloc[-1]) == (HOLDOUT_START, LAST)


def test_the_holdout_frame_is_the_warm_up_plus_the_fetched_bars_and_counts_the_missing_hours():
    g = POST[POST["ts"] <= LAST]
    df, rec = holdout_frame(PRE, g, LAST)
    assert (df["ts"].iloc[0], df["ts"].iloc[-1]) == (REPLAY_ANCHOR, LAST)  # PRE starts 30 days earlier: cut at the anchor
    assert rec == {"start_ts": HOLDOUT_START, "last_bar_ts": LAST, "rows": len(g), "missing_hours": 0, "sha256": bars_sha256(g)}
    holes = g.drop(index=g.index[[5, 6, 100]])
    assert holdout_frame(PRE, holes, LAST)[1]["missing_hours"] == 3
    short = g.iloc[:-2]  # the last two hours never arrived
    df2, rec2 = holdout_frame(PRE, short, LAST)
    assert rec2["missing_hours"] == 2 and rec2["sha256"] == bars_sha256(short)
    assert df2["ts"].iloc[-1] == LAST and df2["close"].iloc[-1] == short["close"].iloc[-1] and df2["volume"].iloc[-1] == 0.0


# ----------------------------------------------------------------------------- the verdict

M = {"total_return": 0.2, "max_dd": 0.30, "sharpe": 0.6, "calmar": 0.3}
BH = {"total_return": 0.3, "max_dd": 0.56, "sharpe": 0.5, "calmar": 0.2}


def test_all_six_criteria_pass_together():
    assert criteria(M, {"total_return": 0.01}, BH, 10_000.01) == {
        "c1_return_gt_0": True, "c2_max_dd_le_30pct": True, "c3_sharpe_gt_buy_hold": True, "c4_calmar_gt_buy_hold": True,
        "c5_return_gt_0_costs_x1_5": True, "c6_equity_at_split_gt_start": True, "passed": True}


@pytest.mark.parametrize(
    ("base", "dear", "split", "failed"),
    [
        ({**M, "total_return": 0.0}, 0.01, 10_001.0, "c1_return_gt_0"),
        ({**M, "max_dd": 0.3001}, 0.01, 10_001.0, "c2_max_dd_le_30pct"),
        ({**M, "sharpe": 0.5}, 0.01, 10_001.0, "c3_sharpe_gt_buy_hold"),
        ({**M, "calmar": 0.2}, 0.01, 10_001.0, "c4_calmar_gt_buy_hold"),
        (M, 0.0, 10_001.0, "c5_return_gt_0_costs_x1_5"),
        (M, 0.01, 10_000.0, "c6_equity_at_split_gt_start"),  # strictly above the start
    ],
)
def test_each_criterion_fails_alone(base, dear, split, failed):
    c = criteria(base, {"total_return": dear}, BH, split)
    assert c["passed"] is False and [k for k, ok in c.items() if not ok and k != "passed"] == [failed]


def test_the_description_of_the_window_is_computed_from_the_closes_before_and_inside_it():
    w0, w1 = SPLIT_TS - H, WINDOW_END_TS - H
    long_in = Trade(SPLIT_TS, SPLIT_TS + H, 1, 1, 100.0, 101.0, 90.0, 4.0, 1.0, 0.5, "EXIT", 0.1)
    short_in = Trade(WINDOW_END_TS - H, WINDOW_END_TS, -1, 1, 100.0, 99.0, 110.0, 6.0, 2.0, 0.0, "END", 0.1)
    before = Trade(SPLIT_TS - H, SPLIT_TS, -1, 1, 100.0, 99.0, 110.0, -3.0, 0.25, 0.0, "EXIT", 0.1)  # entered before it
    base = SimResult((before.entry_ts, long_in.entry_ts, short_in.entry_ts), (before, long_in, short_in),
                     (EquityPoint(w0, 12_000.0), EquityPoint(w1, 15_000.0)), 3, None)
    filled = pd.DataFrame({"ts": [w0, w1], "close": [80_000.0, 50_000.0]})
    d = holdout.describe(base, filled)
    assert d["window"] == {"start_ts": SPLIT_TS, "end_ts": WINDOW_END_TS, "strategy_return": pytest.approx(0.25),
                           "price_change": pytest.approx(-0.375), "entries": {"long": 1, "short": 1}}
    assert d["sides"] == {"long": {"n": 1, "pnl": 4.0}, "short": {"n": 2, "pnl": 3.0}}
    assert d["entries_by_year"] == {"2026": 3}
    assert (d["fees"], d["funding"], d["skipped_orders"], d["halted_ts"]) == (3.25, 0.5, 3, None)


# ----------------------------------------------------------------------------- the one run


def test_the_holdout_needs_the_confirmation(repo):
    locked(repo)
    with pytest.raises(HoldoutGError, match="confirm=True"):
        run_holdout(PRE, confirm=False, cache_dir=repo / "cache", lock_path=repo / "holdout-g.lock", fetch=FakeFetch())
    assert not (repo / "cache").exists()


def test_the_run_records_the_attempt_and_commits_it_before_anything_is_simulated(repo, monkeypatch):
    lock_path = locked(repo)
    events: list[str] = []
    real_simulate, real_commit = holdout.simulate, holdout.commit_lock

    def spy_simulate(*a, **kw):
        events.append("simulate")
        return real_simulate(*a, **kw)

    def spy_commit(path, message):
        on_disk = json.loads(Path(path).read_text())
        events.append(f"commit attempts={len(on_disk['attempts'])} first_run={on_disk['first_run'] is not None}")
        real_commit(path, message)

    monkeypatch.setattr(holdout, "simulate", spy_simulate)
    out = run(repo, commit=spy_commit)
    assert events == ["commit attempts=1 first_run=False", "simulate", "simulate", "commit attempts=1 first_run=True"]
    assert git(repo, "status", "--porcelain", "--untracked-files=no").strip() == ""  # both records are committed
    assert git(repo, "log", "--format=%s").splitlines()[:2] == [
        "chore(gtrend): record the holdout run", "chore(gtrend): record the holdout attempt, before the run"]
    assert json.loads(lock_path.read_text()) == out and lock_valid(lock_path)
    assert git(repo, "show", "--stat", "--format=", "HEAD").split()[0] == "holdout-g.lock"  # the commit holds the lock only


def test_the_first_run_holds_both_runs_buy_and_hold_the_six_criteria_and_the_description(repo, monkeypatch):
    locked(repo)
    seen: list[dict] = []
    real_simulate = holdout.simulate

    def spy(df, n, costs, risk, equity0, **kw):
        seen.append({"n": n, "fee": costs.fee_rate, "slip": costs.slippage, "funding": costs.funding_apr_long,
                     "equity0": equity0, "first": int(df["ts"].iloc[0]), "last": int(df["ts"].iloc[-1]), **kw})
        return real_simulate(df, n, costs, risk, equity0, **kw)

    monkeypatch.setattr(holdout, "simulate", spy)
    fr = run(repo)["first_run"]
    common = {"n": 40, "funding": 0.10, "equity0": 10_000.0, "first": REPLAY_ANCHOR, "last": LAST, "halt_dd": 0.30,
              "start_ts": HOLDOUT_START}
    assert seen[0] == {**common, "fee": 0.00114, "slip": 0.0005}
    assert seen[1] == {**common, "fee": pytest.approx(0.00171), "slip": pytest.approx(0.00075)}
    assert (fr["n"], fr["start_ts"], fr["end_ts"], fr["last_bar_ts"]) == (40, HOLDOUT_START, LAST + H, LAST)
    g = POST[POST["ts"] <= LAST]
    assert fr["data"] == {"start_ts": HOLDOUT_START, "last_bar_ts": LAST, "rows": len(g), "missing_hours": 0,
                          "sha256": bars_sha256(g)}
    df, _ = holdout_frame(PRE, g, LAST)
    base = real_simulate(df, 40, COSTS, holdout.RISK, INITIAL_EQUITY, halt_dd=0.30, start_ts=HOLDOUT_START)
    assert fr["base"]["n_trades"] == len(base.trades) > 0
    assert fr["base"]["total_return"] == pytest.approx(base.equity[-1].equity / INITIAL_EQUITY - 1.0)
    assert base.equity[0].ts == HOLDOUT_START and base.equity[0].equity == INITIAL_EQUITY  # flat at the first bar
    assert fr["split_equity"] == next(p.equity for p in base.equity if p.ts == SPLIT_TS - H)
    assert fr["buy_hold"]["n_trades"] == 1
    second_open = float(g["open"].iloc[1])
    bh_return = (float(g["close"].iloc[-1]) / second_open) * ((1 - 0.0005) / (1 + 0.0005)) * ((1 - 0.00114) / (1 + 0.00114)) - 1
    assert fr["buy_hold"]["total_return"] == pytest.approx(bh_return)  # A's buy_hold with G's fee and slippage, no funding
    assert fr["criteria"] == criteria(fr["base"], fr["costs_x1_5"], fr["buy_hold"], fr["split_equity"])
    assert fr["passed"] is fr["criteria"]["passed"]
    assert fr["info"]["window"]["start_ts"] == SPLIT_TS and fr["info"]["skipped_orders"] == base.skipped
    assert fr["costs_x1_5"]["total_return"] < fr["base"]["total_return"]  # the same path with dearer fills
    assert any(line.startswith("holdout ") for line in holdout.result_lines({"first_run": fr}))


def test_the_holdout_never_runs_twice(repo):
    locked(repo)
    run(repo)
    with pytest.raises(HoldoutGError, match="already run once"):
        run(repo)
    with pytest.raises(HoldoutGError, match="already run once"):
        run(repo, retry=True)


def test_a_recorded_attempt_blocks_a_second_run_unless_it_is_a_retry_on_the_same_bars(repo, monkeypatch):
    locked(repo)

    def crash(*a, **kw):
        raise RuntimeError("out of memory")

    monkeypatch.setattr(holdout, "simulate", crash)
    with pytest.raises(RuntimeError, match="out of memory"):
        run(repo)
    monkeypatch.undo()
    lock = json.loads((repo / "holdout-g.lock").read_text())
    assert len(lock["attempts"]) == 1 and lock["first_run"] is None
    with pytest.raises(HoldoutGError, match="records an attempt"):
        run(repo)
    other = POST.copy()
    other.loc[other.index[10], "close"] += 1.0
    (repo / "cache" / "BTC-USD_1h_g.parquet").unlink()
    with pytest.raises(HoldoutGError, match="saw other bars"):
        run(repo, retry=True, fetch=FakeFetch(other))
    (repo / "cache" / "BTC-USD_1h_g.parquet").unlink()
    out = run(repo, retry=True)
    assert len(out["attempts"]) == 2 and out["first_run"] is not None


def test_a_retry_needs_a_failed_attempt(repo):
    locked(repo)
    with pytest.raises(HoldoutGError, match="no failed attempt"):
        run(repo, retry=True)


def test_too_many_missing_hours_means_no_attempt_and_no_run(repo, monkeypatch):
    lock_path = locked(repo)
    monkeypatch.setattr(holdout, "simulate", lambda *a, **kw: pytest.fail("a run started"))
    g = POST[POST["ts"] <= LAST]
    drop = g.index[1_000 : 1_000 + HOLDOUT_MAX_MISSING_HOURS + 1]
    with pytest.raises(HoldoutGError, match="miss 126 hours, the limit is 125"):
        run(repo, fetch=FakeFetch(POST.drop(index=drop)))
    assert json.loads(lock_path.read_text())["attempts"] == []
    assert git(repo, "log", "--format=%s").splitlines()[0] == "lock"


def test_the_run_refuses_changed_code_a_dirty_tree_other_bars_and_an_uncommitted_lock(repo, monkeypatch):
    lock_path = locked(repo)
    fetch = FakeFetch()
    with monkeypatch.context() as m:
        m.setattr(holdout, "gtrend_hashes", lambda: {**json.loads(lock_path.read_text())["code"], "engine.py": "0" * 64})
        with pytest.raises(HoldoutGError, match="gtrend/engine.py"):
            run(repo, fetch=fetch)
    with monkeypatch.context() as m:
        m.setattr(holdout, "a_module_hashes", lambda: {**json.loads(lock_path.read_text())["a_modules"], "risk/sizing.py": "0" * 64})
        with pytest.raises(HoldoutGError, match="risk/sizing.py"):
            run(repo, fetch=fetch)
    (repo / "README.md").write_text("changed\n", encoding="utf-8")
    with pytest.raises(HoldoutGError, match="uncommitted changes"):
        run(repo, fetch=fetch)
    git(repo, "checkout", "--", "README.md")
    with pytest.raises(HoldoutGError, match="not the ones the lock records"):
        run_holdout(PRE.iloc[1:], confirm=True, cache_dir=repo / "cache", lock_path=lock_path, fetch=fetch)
    lock = json.loads(lock_path.read_text())
    lock["attempts"] = [{"started": "by hand"}]
    lock_path.write_text(json.dumps(lock), encoding="utf-8")
    with pytest.raises(HoldoutGError, match="uncommitted changes"):
        run(repo, fetch=fetch)
    assert fetch.calls == [] and not (repo / "cache").exists()  # every refusal came before the first request
```

- [ ] **Step 2: 실패를 확인한다**

Run: `uv run --group live pytest tests/gtrend/test_holdout.py -q`
Expected: 수집 오류, `ImportError: cannot import name 'holdout' from 'ewbot.gtrend'`

- [ ] **Step 3: 구현을 쓴다**

**`src/ewbot/gtrend/holdout.py`**

```python
"""Stage 3 of strategy G (Plan 9 spec 4, 5.3): holdout-g.lock, strategy G's own file of bars from 2024 on, and the one run.

create_lock writes <project root>/holdout-g.lock BEFORE any bar from 2024-01-01 on is fetched or read, from stage 1's and
stage 2's reports only: a stage 2 that passed (its verdict decided again from its own numbers), run on that very stage-1
report, on the cached bars before 2024 as they are now, with config.py, rules.py and engine.py unchanged since stage 1. The
lock fixes the candidate, every fixed value, the sha256 of each gtrend file and of each strategy-A module gtrend imports, the
bars before 2024, both reports, the holdout's start, the warm-up start, its last bar (the last complete hour at lock time,
read from the clock: no data is read for it), the instant of criterion 6, the criteria and their digest. It refuses a dirty
tracked tree and a last bar before 2026-11-21 23:00 UTC. The user commits it.

Bars from 2024 on live in data/cache/BTC-USD_1h_g.parquet, never in A's cache. fetch_holdout_bars and load_holdout_bars work
only for a valid lock that is committed as written; load_holdout_bars also needs unlock_holdout_g=True, and this module is
the only one that passes it.

run_holdout runs ONCE, after the user's approval (confirm=True): it fetches the bars, records the attempt (the sha256 and the
missing hours of the fetched bars) in the lock and COMMITS it, runs the locked candidate with the base costs and with fee and
slippage x 1.5 (both from 10,000, flat at 2024-01-01 00:00 UTC, with the 30% loss limit), writes first_run and commits
again. A lock that holds an attempt does not run again; only an attempt that produced no result at all may be retried, with
retry=True, after the user's approval. More than 125 missing hours: no attempt, no run.

Verdict (all six): return > 0; max drawdown <= 30%; Sharpe and Calmar above buy & hold of the same window with the same fee
and slippage; return > 0 with the costs x 1.5; equity at 2026-09-21 00:00 UTC above 10,000 on the base run. The window
2026-09-21 .. 2026-11-21 is described and decides nothing."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import subprocess
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ewbot.backtest.benchmarks import buy_hold
from ewbot.backtest.metrics import compute_metrics
from ewbot.data.candles import fill_gaps
from ewbot.data.coinbase_history import fetch_1h
from ewbot.gtrend.config import (
    ATR_BARS,
    ATR_STOP_MULT,
    BAR,
    COST_MULT,
    COSTS,
    HOLDOUT_MAX_MISSING_HOURS,
    HOLDOUT_START,
    INITIAL_EQUITY,
    MAX_DD,
    MIN_LAST_BAR_TS,
    REPLAY_ANCHOR,
    RISK,
    SPLIT_TS,
    WINDOW_END_TS,
    exit_bars,
    scaled_costs,
)
from ewbot.gtrend.data import LOCK_KIND, LOCK_VERSION, PRODUCT, bars_sha256, coverage, lock_digest, read_lock, refuse_2024
from ewbot.gtrend.engine import SimResult, simulate
from ewbot.gtrend.research import check_frozen, file_sha256, load_count_report, sides, verify_report
from ewbot.types import H1

PROJECT_ROOT = Path(__file__).resolve().parents[3]  # src/ewbot/gtrend/holdout.py -> repository root
PACKAGE = Path(__file__).resolve().parents[1]  # src/ewbot
LOCK_PATH = PROJECT_ROOT / "holdout-g.lock"
# The strategy-A modules gtrend imports (paths below src/ewbot): the lock records their sha256.
A_MODULES = ("config.py", "types.py", "indicators.py", "data/candles.py", "data/coinbase_history.py", "execution/costs.py",
             "risk/sizing.py", "backtest/metrics.py", "backtest/benchmarks.py", "backtest/walkforward.py")
CHUNK_HOURS = 3000  # one saved chunk = 10 requests of 300 bars
CRITERIA = (
    "1: total return > 0",
    "2: max drawdown <= 30%",
    "3: Sharpe > buy & hold's Sharpe over the same window",
    "4: Calmar > buy & hold's Calmar over the same window",
    "5: total return > 0 with fee and slippage x 1.5",
    "6: equity at 2026-09-21 00:00 UTC > 10,000 on the base run",
)
_COLUMNS = ["ts", "open", "high", "low", "close", "volume"]

Fetch = Callable[[str, int, int], pd.DataFrame]
Commit = Callable[[Path, str], None]


class HoldoutGError(ValueError):
    """The lock cannot be written, or the holdout cannot run (or run again)."""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# ----------------------------------------------------------------------------- what the lock records


def g_cache_file(cache_dir: Path) -> Path:
    return Path(cache_dir) / f"{PRODUCT}_1h_g.parquet"


def _hashes(root: Path, rels: list[str]) -> dict[str, str]:
    return {rel: hashlib.sha256((root / rel).read_bytes()).hexdigest() for rel in rels}


def gtrend_hashes() -> dict[str, str]:
    """{file name: sha256} of every *.py of this package (config.py, rules.py and engine.py among them)."""
    here = Path(__file__).resolve().parent
    return _hashes(here, sorted(f.name for f in here.glob("*.py")))


def a_module_hashes() -> dict[str, str]:
    return _hashes(PACKAGE, list(A_MODULES))


def config_record(n: int) -> dict[str, Any]:
    """Every fixed value the holdout runs on, for candidate ``n``."""
    return {
        "n": int(n),
        "exit_bars": exit_bars(n),
        "bar_seconds": BAR,
        "atr_bars": ATR_BARS,
        "atr_stop_mult": ATR_STOP_MULT,
        "risk": dataclasses.asdict(RISK),
        "costs": dataclasses.asdict(COSTS),
        "cost_mult": COST_MULT,
        "costs_scaled": dataclasses.asdict(scaled_costs(COST_MULT)),
        "short_funding": 0.0,
        "initial_equity": INITIAL_EQUITY,
        "max_dd": MAX_DD,
        "holdout_max_missing_hours": HOLDOUT_MAX_MISSING_HOURS,
    }


# ----------------------------------------------------------------------------- git and files


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        raise HoldoutGError(f"git is not available: {exc}") from exc


def committed_text(path: Path) -> str | None:
    """``path``'s content in git HEAD of the working tree it is in; None when it is not committed there."""
    p = Path(path)
    r = _git(p.parent, "show", f"HEAD:./{p.name}")
    return r.stdout if r.returncode == 0 else None


def refuse_dirty(anchor: Path, *ignore: str) -> None:
    """Refuse tracked files with uncommitted changes in the working tree that holds ``anchor`` (``ignore``: file names next
    to it that may differ)."""
    p = Path(anchor)
    r = _git(p.parent, "status", "--porcelain", "--untracked-files=no", "--", ":/", *[f":!{name}" for name in ignore])
    if r.returncode != 0:
        raise HoldoutGError(f"{p.parent} is not a git working tree: {r.stderr.strip()}")
    dirty = [line[3:] for line in r.stdout.splitlines() if line.strip()]
    if dirty:
        raise HoldoutGError(f"uncommitted changes to tracked files {dirty[:5]}{' ...' if len(dirty) > 5 else ''}: "
                            "strategy G's records are made on a clean tree (commit or discard them)")


def commit_lock(path: Path, message: str) -> None:
    """Commit the lock file, and only it, in the working tree it is in."""
    p = Path(path)
    for args in (("add", "--", p.name), ("commit", "-m", message, "--", p.name)):
        r = _git(p.parent, *args)
        if r.returncode != 0:
            raise HoldoutGError(f"git {args[0]} of {p.name} failed: {(r.stderr or r.stdout).strip()}")


def write_json(path: Path, obj: Any) -> None:
    """Strict JSON, atomically (a temp file next to ``path``, then os.replace)."""
    p = Path(path)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def committed_lock(lock_path: Path) -> dict[str, Any]:
    """The valid lock at ``lock_path``, refused unless git HEAD holds a lock with the same digest."""
    p = Path(lock_path)
    lock = read_lock(p)
    text = committed_text(p)
    try:
        head = json.loads(text) if text else None
    except ValueError:
        head = None
    if not isinstance(head, dict) or head.get("sha256") != lock["sha256"]:
        raise HoldoutGError(f"{p} is not committed as written: commit the lock before any bar from 2024 on is fetched or read")
    return lock


# ----------------------------------------------------------------------------- the lock


def create_lock(
    pre2024: pd.DataFrame,
    *,
    now_ts: int,
    count_path: Path,
    walkforward_path: Path,
    lock_path: Path = LOCK_PATH,
) -> dict[str, Any]:
    """Write the lock (once). ``pre2024``: the cached bars before 2024-01-01 (data.load_btc_1h)."""
    path, wf_path = Path(lock_path), Path(walkforward_path)
    if path.exists():
        raise HoldoutGError(f"{path} exists: the strategy-G lock is written once")
    refuse_2024(pre2024)
    count_rep, count_sha = load_count_report(count_path)
    check_frozen(count_rep)
    if not wf_path.is_file():
        raise HoldoutGError(f"{wf_path} not found: stage 2 (`ewbot gtrend walkforward`) comes first")
    try:
        wf = json.loads(wf_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise HoldoutGError(f"{wf_path} is not JSON: {exc}") from exc
    n = verify_report(wf)
    if wf.get("count_sha256") != count_sha or wf.get("code") != count_rep["code"]:
        raise HoldoutGError("stage 2 was not run on this stage-1 report: the lock binds the stages to each other")
    data_sha = bars_sha256(pre2024)
    if not data_sha == count_rep["data"]["sha256"] == wf.get("data_sha256"):
        raise HoldoutGError("the cached bars before 2024 are not the ones stages 1 and 2 ran on")
    last_bar = int(now_ts) // H1 * H1 - H1  # the last complete hour, from the clock alone
    if last_bar < MIN_LAST_BAR_TS:
        raise HoldoutGError("the lock's last bar would be before 2026-11-21 23:00 UTC: the holdout must hold the whole "
                            "described window")
    refuse_dirty(path, path.name)
    cov = coverage(pre2024["ts"].to_numpy(dtype=np.int64))
    lock: dict[str, Any] = {
        "kind": LOCK_KIND,
        "version": LOCK_VERSION,
        "product": PRODUCT,
        "n": n,
        "config": config_record(n),
        "criteria": list(CRITERIA),
        "code": gtrend_hashes(),
        "a_modules": a_module_hashes(),
        "pre2024": {"rows": cov.rows, "missing_hours": cov.missing_hours, "sha256": data_sha},
        "count_sha256": count_sha,
        "walkforward_sha256": file_sha256(wf_path),
        "holdout_start": HOLDOUT_START,
        "replay_anchor": REPLAY_ANCHOR,
        "last_bar_ts": last_bar,
        "split_ts": SPLIT_TS,
        "window_end_ts": WINDOW_END_TS,
    }
    head = _git(path.parent, "rev-parse", "HEAD")
    lock.update(sha256=lock_digest(lock), locked_at=_now(), git_head=head.stdout.strip() if head.returncode == 0 else None,
                attempts=[], first_run=None)
    write_json(path, lock)
    return lock


# ----------------------------------------------------------------------------- strategy G's bars from 2024 on


def _empty() -> pd.DataFrame:
    return pd.DataFrame({"ts": pd.Series(dtype="int64"), **{c: pd.Series(dtype="float64") for c in _COLUMNS[1:]}})


def _standard(df: pd.DataFrame) -> pd.DataFrame:
    df = df[_COLUMNS].astype({"ts": "int64", **{c: "float64" for c in _COLUMNS[1:]}})
    return df.drop_duplicates("ts").sort_values("ts", kind="stable").reset_index(drop=True)


def _read_g(path: Path, last: int) -> pd.DataFrame:
    """The bars of strategy G's file with 2024-01-01 <= ts <= last (the parquet read itself filters)."""
    return _standard(pd.read_parquet(path, engine="pyarrow", columns=_COLUMNS,
                                     filters=[("ts", ">=", HOLDOUT_START), ("ts", "<=", last)]))


def _save(df: pd.DataFrame, path: Path) -> None:
    tmp = path.with_name(path.name + ".tmp")
    df.to_parquet(tmp, index=False)
    os.replace(tmp, path)


def fetch_holdout_bars(cache_dir: Path, *, lock_path: Path = LOCK_PATH, fetch: Fetch = fetch_1h) -> Path:
    """Create or extend strategy G's file with the bars of [2024-01-01, last_bar_ts], in chunks saved as they arrive.
    ``fetch(product, start_ts, end_ts)`` returns the bars with open time in [start_ts, end_ts) (A's fetch_1h). Network: only
    here. Refused unless the lock is valid and committed."""
    lock = committed_lock(lock_path)
    last = int(lock["last_bar_ts"])
    path = g_cache_file(cache_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    cur = _read_g(path, last) if path.exists() else _empty()
    begin = int(cur["ts"].max()) + H1 if len(cur) else HOLDOUT_START
    end = last + H1
    while begin < end:
        stop = min(begin + CHUNK_HOURS * H1, end)
        page = fetch(PRODUCT, begin, stop)
        page = page[(page["ts"] >= begin) & (page["ts"] < stop)]
        if len(page):
            cur = _standard(pd.concat([cur, page], ignore_index=True))
            _save(cur, path)
        begin = stop
    if not path.exists():
        _save(cur, path)
    return path


def load_holdout_bars(cache_dir: Path, *, unlock_holdout_g: bool = False, lock_path: Path = LOCK_PATH) -> pd.DataFrame:
    """Strategy G's bars from 2024-01-01 to the lock's last bar. Needs unlock_holdout_g=True and a valid, committed lock."""
    if unlock_holdout_g is not True:
        raise HoldoutGError("bars from 2024-01-01 on are read by the holdout only (unlock_holdout_g=True)")
    lock = committed_lock(lock_path)
    path = g_cache_file(cache_dir)
    if not path.is_file():
        raise HoldoutGError(f"{path} not found: the holdout fetches it first")
    return _read_g(path, int(lock["last_bar_ts"]))


def holdout_frame(pre2024: pd.DataFrame, g_bars: pd.DataFrame, last: int) -> tuple[pd.DataFrame, dict[str, Any]]:
    """(the bars the holdout runs on: the warm-up from REPLAY_ANCHOR out of ``pre2024`` plus ``g_bars`` up to ``last``; the
    record of the fetched bars). A missing last hour is added flat at the previous close, like every other missing hour."""
    g = _standard(g_bars)
    g = g[(g["ts"] >= HOLDOUT_START) & (g["ts"] <= last)]
    expected = (last - HOLDOUT_START) // H1 + 1
    record = {"start_ts": HOLDOUT_START, "last_bar_ts": int(last), "rows": int(len(g)),
              "missing_hours": int(expected - len(g)), "sha256": bars_sha256(g)}
    warm = _standard(pre2024)
    warm = warm[(warm["ts"] >= REPLAY_ANCHOR) & (warm["ts"] < HOLDOUT_START)]
    df = pd.concat([warm, g], ignore_index=True)
    if len(df) and int(df["ts"].iloc[-1]) < last:
        c = float(df["close"].iloc[-1])
        pad = pd.DataFrame({"ts": [int(last)], "open": [c], "high": [c], "low": [c], "close": [c], "volume": [0.0]})
        df = pd.concat([df, pad], ignore_index=True)
    return _standard(df), record


# ----------------------------------------------------------------------------- the verdict and the description


def criteria(base: Mapping[str, Any], dear: Mapping[str, Any], bh: Mapping[str, Any], split_equity: float) -> dict[str, bool]:
    """Spec 5.3's six criteria: ``base`` and ``dear`` are the metrics of the run with the base costs and with fee and
    slippage x 1.5, ``bh`` buy & hold's, ``split_equity`` the base run's equity at 2026-09-21 00:00 UTC."""
    c = {
        "c1_return_gt_0": bool(base["total_return"] > 0),
        "c2_max_dd_le_30pct": bool(base["max_dd"] <= MAX_DD),
        "c3_sharpe_gt_buy_hold": bool(base["sharpe"] > bh["sharpe"]),
        "c4_calmar_gt_buy_hold": bool(base["calmar"] > bh["calmar"]),
        "c5_return_gt_0_costs_x1_5": bool(dear["total_return"] > 0),
        "c6_equity_at_split_gt_start": bool(split_equity > INITIAL_EQUITY),
    }
    c["passed"] = all(c.values())
    return c


def describe(base: SimResult, filled: pd.DataFrame) -> dict[str, Any]:
    """Information only (spec 5.3): the window 2026-09-21 00:00 .. 2026-11-22 00:00 UTC and the whole run by side and year."""
    eq = {p.ts: p.equity for p in base.equity}
    close = dict(zip(filled["ts"].to_numpy(dtype=np.int64).tolist(), filled["close"].to_numpy(dtype=np.float64).tolist()))
    w0, w1 = SPLIT_TS - H1, WINDOW_END_TS - H1  # the last closes before the window and inside it
    in_window = [t for t in base.trades if SPLIT_TS <= t.entry_ts < WINDOW_END_TS]
    by_year: dict[str, int] = {}
    for ts in base.entry_ts:
        year = str(datetime.fromtimestamp(ts, UTC).year)
        by_year[year] = by_year.get(year, 0) + 1
    return {
        "window": {
            "start_ts": SPLIT_TS,
            "end_ts": WINDOW_END_TS,
            "strategy_return": eq[w1] / eq[w0] - 1.0,
            "price_change": close[w1] / close[w0] - 1.0,
            "entries": {"long": sum(1 for t in in_window if t.direction == 1),
                        "short": sum(1 for t in in_window if t.direction == -1)},
        },
        "sides": sides(base.trades),
        "entries_by_year": by_year,
        "fees": float(sum(t.fees for t in base.trades)),
        "funding": float(sum(t.funding for t in base.trades)),
        "skipped_orders": base.skipped,
        "halted_ts": base.halted_ts,
    }


# ----------------------------------------------------------------------------- the one run


def _code_changes(lock: Mapping[str, Any]) -> list[str]:
    now = {**{f"gtrend/{k}": v for k, v in gtrend_hashes().items()}, **a_module_hashes()}
    then = {**{f"gtrend/{k}": v for k, v in lock["code"].items()}, **lock["a_modules"]}
    return sorted(k for k in set(now) | set(then) if now.get(k) != then.get(k))


def run_holdout(
    pre2024: pd.DataFrame,
    *,
    confirm: bool,
    cache_dir: Path,
    lock_path: Path = LOCK_PATH,
    retry: bool = False,
    fetch: Fetch = fetch_1h,
    commit: Commit = commit_lock,
) -> dict[str, Any]:
    """The one-shot holdout over [2024-01-01, last_bar_ts]; returns the lock with its first_run. ``pre2024``: the cached bars
    before 2024-01-01 (data.load_btc_1h)."""
    if not confirm:
        raise HoldoutGError("the holdout is single-use: pass confirm=True (CLI: --confirm) after the user's approval")
    path = Path(lock_path)
    lock = committed_lock(path)
    if path.read_text(encoding="utf-8") != committed_text(path):
        raise HoldoutGError(f"{path} has uncommitted changes: inspect it by hand before anything runs")
    if lock.get("first_run") is not None:
        raise HoldoutGError("the holdout has already run once: no rerun (spec 5.3)")
    attempts = lock.get("attempts") or []
    if attempts and not retry:
        raise HoldoutGError("the lock records an attempt: it does not run again. Only an attempt that produced no result at "
                            "all may be retried, after the user's approval (CLI: --retry-after-technical-failure)")
    if retry and not attempts:
        raise HoldoutGError("there is no failed attempt to retry")
    changed = _code_changes(lock)
    if changed:
        raise HoldoutGError(f"{changed} changed after the lock: refusing")
    refuse_dirty(path)
    refuse_2024(pre2024)
    if bars_sha256(pre2024) != lock["pre2024"]["sha256"]:
        raise HoldoutGError("the cached bars before 2024 are not the ones the lock records")
    last = int(lock["last_bar_ts"])
    fetch_holdout_bars(cache_dir, lock_path=path, fetch=fetch)
    df, record = holdout_frame(pre2024, load_holdout_bars(cache_dir, unlock_holdout_g=True, lock_path=path), last)
    if record["missing_hours"] > HOLDOUT_MAX_MISSING_HOURS:
        raise HoldoutGError(f"the fetched bars miss {record['missing_hours']} hours, the limit is "
                            f"{HOLDOUT_MAX_MISSING_HOURS}: not run, no attempt recorded - report to the user")
    if any(a.get("data", {}).get("sha256") != record["sha256"] for a in attempts):
        raise HoldoutGError("the earlier attempt saw other bars: refusing (inspect by hand)")
    attempt: dict[str, Any] = {"started": _now(), "data": record}
    lock["attempts"] = [*attempts, attempt]
    write_json(path, lock)
    commit(path, "chore(gtrend): record the holdout attempt, before the run")

    n = int(lock["n"])
    base = simulate(df, n, COSTS, RISK, INITIAL_EQUITY, halt_dd=MAX_DD, start_ts=HOLDOUT_START)
    dear = simulate(df, n, scaled_costs(COST_MULT), RISK, INITIAL_EQUITY, halt_dd=MAX_DD, start_ts=HOLDOUT_START)
    filled = fill_gaps(df)
    bh_equity, bh_trades = buy_hold(filled, HOLDOUT_START, last + H1, COSTS, INITIAL_EQUITY)
    m_base = dataclasses.asdict(compute_metrics(base.equity, base.trades))
    m_dear = dataclasses.asdict(compute_metrics(dear.equity, dear.trades))
    m_bh = dataclasses.asdict(compute_metrics(bh_equity, bh_trades))
    split_equity = next(p.equity for p in base.equity if p.ts == SPLIT_TS - H1)
    verdict = criteria(m_base, m_dear, m_bh, split_equity)
    attempt["completed"] = _now()
    lock["first_run"] = {
        "started": attempt["started"],
        "completed": attempt["completed"],
        "start_ts": HOLDOUT_START,
        "end_ts": last + H1,
        "last_bar_ts": last,
        "data": record,
        "n": n,
        "base": m_base,
        "costs_x1_5": m_dear,
        "buy_hold": m_bh,
        "split_equity": float(split_equity),
        "criteria": verdict,
        "passed": verdict["passed"],
        "info": describe(base, filled),
    }
    write_json(path, lock)
    commit(path, "chore(gtrend): record the holdout run")
    return lock


def result_lines(lock: Mapping[str, Any]) -> list[str]:
    fr = lock["first_run"]
    lines = [f"strategy G holdout, N={fr['n']}, 2024-01-01 .. last bar {fr['last_bar_ts']} "
             f"({fr['data']['rows']} hours, {fr['data']['missing_hours']} missing)"]
    for name, key in (("base costs", "base"), ("costs x 1.5", "costs_x1_5"), ("buy & hold", "buy_hold")):
        m = fr[key]
        lines.append(f"{name}: return {m['total_return']:+.2%}, max dd {m['max_dd']:.2%}, Sharpe {m['sharpe']:.2f}, "
                     f"Calmar {m['calmar']:.2f}, {m['n_trades']} trades")
    lines.append(f"equity at 2026-09-21 00:00 UTC: {fr['split_equity']:.2f}")
    lines += [f"{'ok  ' if ok else 'FAIL'} {name}" for name, ok in fr["criteria"].items() if name != "passed"]
    w = fr["info"]["window"]
    lines.append(f"information only - 2026-09-21 .. 2026-11-21: strategy {w['strategy_return']:+.2%}, price "
                 f"{w['price_change']:+.2%}, entries long {w['entries']['long']} short {w['entries']['short']}")
    lines.append(f"holdout {'PASSED' if fr['passed'] else 'FAILED - strategy G ends (spec 5)'}")
    return lines
```

- [ ] **Step 4: 통과를 확인한다**

Run: `uv run --group live pytest tests/gtrend/test_holdout.py -q`
Expected: `25 passed`

- [ ] **Step 5: 커밋**

```bash
git add src/ewbot/gtrend/holdout.py tests/gtrend/test_holdout.py
git commit -m "feat(gtrend): stage 3 code (not run): holdout-g.lock, G-only cache file, one-shot run with committed attempt"
```

### Task 7: `ewbot gtrend` 명령

**Files:**
- Modify: `src/ewbot/cli.py`(모듈 문서 문자열, `build_parser`의 끝, `_COMMANDS` 앞의 새 처리기, `_COMMANDS`)
- Test: `tests/gtrend/test_cli_gtrend.py`

**Interfaces:**
- Consumes:
  - `cli._refuse(msg: str) -> NoReturn`(stderr에 `refusing: …`을 쓰고 종료 코드 2), `cli._b_write_json(path: Path, obj: Any) -> None`
  - `ewbot.gtrend.count`: `build_report`, `report_lines`, `run_count`; `ewbot.gtrend.data`: `DataWindowError`, `LockError`, `cache_file`, `load_btc_1h`
  - `ewbot.gtrend.research`: `ResearchError`, `load_count_report`, `report_lines`, `walk_forward`
  - `ewbot.gtrend.holdout`: `LOCK_PATH`, `HoldoutGError`, `create_lock`, `run_holdout`, `result_lines`
- Produces:
  - `ewbot gtrend count [--cache-dir DIR] [--workers N] --confirm`
  - `ewbot gtrend walkforward [--cache-dir DIR] [--count-report PATH] --confirm`(`--count-report`는 커밋된 보고서여야 한다)
  - `ewbot gtrend holdout lock [--cache-dir DIR] [--count-report PATH] [--walkforward-report PATH]`
  - `ewbot gtrend holdout run [--cache-dir DIR] --confirm [--retry-after-technical-failure]`
  - 기본 경로: `data/cache`, `reports/gtrend-count.json`, `reports/gtrend-walkforward.json`. `--confirm`이 없으면 종료 코드 2
  - **고정 보고서 경로(나중에 고침):** ①②에는 `--out`이 없고 보고서는 저장소 루트의 `reports/gtrend-count.json`, `reports/gtrend-walkforward.json`에만 쓴다. 아래 Step의 테스트·diff 블록에 보이는 `--out`은 이 수정 전의 초안이고, 최종 코드와 테스트(`tests/gtrend/test_cli_gtrend.py`)에는 없다. 그 두 경로가 있거나 이력에 있으면 계산 전에 거부하고, `walkforward`·`holdout lock`·`holdout run`은 커밋돼 있고 바이트까지 같은 보고서만 받는다.

- [ ] **Step 1: 테스트를 쓴다**

**`tests/gtrend/test_cli_gtrend.py`**

```python
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from ewbot.cli import build_parser, main
from ewbot.gtrend.config import CANDIDATES, END_TS, START_TS
from ewbot.gtrend.data import cache_file
from tests.gtrend.helpers import count_report, flip_path, random_walk

# Run under spawn with a main guard, as the `ewbot` console script is; only the coverage check is off for the short cache.
DRIVER = '''\
import sys

import ewbot.gtrend.data as data
from ewbot.cli import main

if __name__ == "__main__":
    data.check_coverage = lambda ts: None
    sys.exit(main(sys.argv[1:]))
'''


def _cache(tmp_path: Path, df=None) -> Path:
    cache = tmp_path / "cache"
    cache.mkdir()
    (flip_path() if df is None else df).to_parquet(cache_file(cache), index=False)
    return cache


def _code(argv: list[str]) -> int:
    """main's exit code, also when a refusal exits through SystemExit (cli._refuse)."""
    try:
        return main(argv)
    except SystemExit as exc:
        return int(exc.code)


# ----------------------------------------------------------------------------- the parser


def test_the_parser_has_the_four_commands_and_no_option_changes_a_rule_a_window_or_a_bar():
    p = build_parser()
    ns = p.parse_args(["gtrend", "count"])
    assert (ns.cmd, ns.g_cmd) == ("gtrend", "count")
    assert (ns.cache_dir, ns.out, ns.confirm) == (Path("data/cache"), Path("reports/gtrend-count.json"), False)
    assert ns.workers >= 1 and p.parse_args(["gtrend", "count", "--workers", "3"]).workers == 3
    assert set(vars(ns)) == {"cmd", "g_cmd", "cache_dir", "workers", "out", "confirm"}
    wf = p.parse_args(["gtrend", "walkforward"])
    assert set(vars(wf)) == {"cmd", "g_cmd", "cache_dir", "count_report", "out", "confirm"}
    assert (wf.count_report, wf.out) == (Path("reports/gtrend-count.json"), Path("reports/gtrend-walkforward.json"))
    lock = p.parse_args(["gtrend", "holdout", "lock"])
    assert set(vars(lock)) == {"cmd", "g_cmd", "gh_cmd", "cache_dir", "count_report", "walkforward_report"}
    run = p.parse_args(["gtrend", "holdout", "run"])
    assert set(vars(run)) == {"cmd", "g_cmd", "gh_cmd", "cache_dir", "confirm", "retry_after_technical_failure"}
    assert (run.confirm, run.retry_after_technical_failure) == (False, False)
    for stage in (["count"], ["walkforward"], ["holdout", "lock"], ["holdout", "run"]):
        for extra in (["--threshold", "3"], ["--gate", "60"], ["--start", "2018-01-01"], ["--end", "2023-01-01"],
                      ["--n", "20"], ["--candidates", "20,40"], ["--months", "60"], ["--max-missing", "1000"],
                      ["--fee", "0.0005"], ["--risk", "0.01"], ["--lock-path", "x"], ["--last-bar", "1"]):
            with pytest.raises(SystemExit):
                p.parse_args(["gtrend", *stage, *extra])


def _gtrend_modules_after_importing(module: str) -> str:
    code = (f"import sys, {module}\n"
            "print(sorted(m for m in sys.modules if m == 'ewbot.gtrend' or m.startswith('ewbot.gtrend.')))")
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip()


def test_the_cli_loads_gtrend_only_for_gtrend_commands():
    """`ewbot live …` and `ewbot paper …` run with the same modules as before strategy G."""
    assert _gtrend_modules_after_importing("ewbot.cli") == "[]"
    assert "ewbot.gtrend.count" in _gtrend_modules_after_importing("ewbot.gtrend.count")  # non-vacuity


# ----------------------------------------------------------------------------- stage 1


def test_every_stage_needs_the_confirmation(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("ewbot.gtrend.count.run_count", lambda *a, **kw: pytest.fail("stage 1 ran"))
    monkeypatch.setattr("ewbot.gtrend.research.walk_forward", lambda *a, **kw: pytest.fail("stage 2 ran"))
    monkeypatch.setattr("ewbot.gtrend.holdout.run_holdout", lambda *a, **kw: pytest.fail("stage 3 ran"))
    cache = str(_cache(tmp_path))
    assert _code(["gtrend", "count", "--cache-dir", cache, "--out", str(tmp_path / "c.json")]) == 2
    assert _code(["gtrend", "walkforward", "--cache-dir", cache, "--out", str(tmp_path / "w.json")]) == 2
    assert _code(["gtrend", "holdout", "run", "--cache-dir", cache]) == 2
    assert capsys.readouterr().err.count("re-run with --confirm") == 3
    assert not (tmp_path / "c.json").exists() and not (tmp_path / "w.json").exists()


def test_the_count_writes_the_report_and_prints_the_verdict(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("ewbot.gtrend.data.check_coverage", lambda ts: None)
    seen = {}

    def fake_run(df1h, workers):
        seen["workers"] = workers
        return {n: {2019: 84} for n in CANDIDATES}

    monkeypatch.setattr("ewbot.gtrend.count.run_count", fake_run)
    out = tmp_path / "reports" / "count.json"
    argv = ["gtrend", "count", "--confirm", "--cache-dir", str(_cache(tmp_path)), "--workers", "3", "--out", str(out)]
    assert main(argv) == 0
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["verdict"] == "PROCEED" and [r["n"] for r in rep["candidates"]] == [20, 40, 55, 100]
    assert rep["stage2_candidates"] == [20, 40, 55, 100] and set(rep["code"]) == {"config.py", "rules.py", "engine.py"}
    assert seen["workers"] == 3
    printed = capsys.readouterr().out
    assert "N=20 exit=10: 84 entries, 1.00 per month" in printed
    assert "verdict: PROCEED" in printed and f"json: {out}" in printed


def test_stage_1_does_not_run_a_second_time(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("ewbot.gtrend.count.run_count", lambda *a, **kw: pytest.fail("stage 1 ran again"))
    out = tmp_path / "count.json"
    out.write_text("{}", encoding="utf-8")
    assert _code(["gtrend", "count", "--confirm", "--cache-dir", str(_cache(tmp_path)), "--out", str(out)]) == 2
    assert "it runs once" in capsys.readouterr().err and out.read_text(encoding="utf-8") == "{}"


def test_a_short_cache_is_refused_and_writes_nothing(tmp_path, capsys):
    out = tmp_path / "count.json"
    assert _code(["gtrend", "count", "--confirm", "--cache-dir", str(_cache(tmp_path)), "--out", str(out)]) == 2
    assert "2017-01-01" in capsys.readouterr().err and not out.exists()


def test_a_missing_cache_says_so_and_nothing_is_fetched(tmp_path):
    none = tmp_path / "none"
    with pytest.raises(SystemExit, match="1h cache not found"):
        main(["gtrend", "count", "--confirm", "--cache-dir", str(none), "--out", str(tmp_path / "count.json")])
    assert not none.exists()


def test_the_count_runs_engine_workers_under_spawn_with_a_main_guard(tmp_path):
    driver = tmp_path / "driver.py"
    driver.write_text(DRIVER, encoding="utf-8")
    out = tmp_path / "count.json"
    argv = [sys.executable, str(driver), "gtrend", "count", "--confirm", "--cache-dir", str(_cache(tmp_path)),
            "--workers", "2", "--out", str(out)]
    r = subprocess.run(argv, capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert [(c["n"], c["entries"]) for c in rep["candidates"]] == [(20, 2), (40, 0), (55, 0), (100, 0)]  # hand-computed
    assert rep["median_entries"] == 0 and rep["verdict"] == "STOP" and rep["stage2_candidates"] == []


# ----------------------------------------------------------------------------- stage 2

WALK = random_walk(START_TS, END_TS)


def _stage1(tmp_path: Path) -> tuple[Path, Path]:
    """(the cache dir holding the full synthetic window, the stage-1 report written the way the CLI writes it)."""
    cache = _cache(tmp_path, WALK)
    report = tmp_path / "reports" / "gtrend-count.json"
    report.parent.mkdir()
    report.write_text(json.dumps(count_report(WALK), indent=1), encoding="utf-8")
    return cache, report


def test_the_walk_forward_reads_the_stage_1_report_writes_its_own_and_runs_once(tmp_path, capsys):
    cache, report = _stage1(tmp_path)
    out = tmp_path / "reports" / "gtrend-walkforward.json"
    argv = ["gtrend", "walkforward", "--confirm", "--cache-dir", str(cache), "--count-report", str(report), "--out", str(out)]
    assert main(argv) == 0
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["kind"] == "ewbot-gtrend-walkforward" and rep["candidates"] == [20, 40, 55, 100]
    import hashlib

    assert rep["count_sha256"] == hashlib.sha256(report.read_bytes()).hexdigest()
    printed = capsys.readouterr().out
    assert f"verdict: {rep['verdict']}" in printed and f"json: {out}" in printed
    assert _code(argv) == 2 and "it runs once" in capsys.readouterr().err


def test_the_walk_forward_is_refused_without_a_passed_stage_1(tmp_path, capsys):
    cache, report = _stage1(tmp_path)
    out = tmp_path / "wf.json"
    base = ["gtrend", "walkforward", "--confirm", "--cache-dir", str(cache), "--out", str(out)]
    assert _code([*base, "--count-report", str(tmp_path / "none.json")]) == 2
    assert "comes first" in capsys.readouterr().err
    report.write_text(json.dumps(count_report(WALK, (10, 10, 10, 10))), encoding="utf-8")
    assert _code([*base, "--count-report", str(report)]) == 2
    assert "did not pass" in capsys.readouterr().err and not out.exists()


# ----------------------------------------------------------------------------- stage 3


def test_the_lock_command_passes_the_clock_the_reports_and_the_fixed_lock_path(tmp_path, monkeypatch, capsys):
    from ewbot.gtrend import holdout as gh

    cache, report = _stage1(tmp_path)
    seen = {}

    def fake_create(pre2024, **kw):
        seen.update(rows=len(pre2024), **kw)
        return {"sha256": "ab" * 32, "n": 40, "last_bar_ts": 1_795_302_000}

    monkeypatch.setattr(gh, "create_lock", fake_create)
    monkeypatch.setattr("ewbot.cli.time.time", lambda: 1_795_305_607.5)
    wf = tmp_path / "wf.json"
    assert main(["gtrend", "holdout", "lock", "--cache-dir", str(cache), "--count-report", str(report),
                 "--walkforward-report", str(wf)]) == 0
    assert seen == {"rows": len(WALK), "now_ts": 1_795_305_607, "count_path": report, "walkforward_path": wf,
                    "lock_path": gh.LOCK_PATH}
    assert gh.LOCK_PATH.name == "holdout-g.lock" and (gh.LOCK_PATH.parent / "pyproject.toml").is_file()
    printed = capsys.readouterr().out
    assert "N=40, last bar 2026-11-21 23:00 UTC" in printed and "Commit it NOW" in printed


def test_the_lock_command_refuses_what_create_lock_refuses(tmp_path, monkeypatch, capsys):
    from ewbot.gtrend import holdout as gh

    cache, report = _stage1(tmp_path)
    monkeypatch.setattr(gh, "LOCK_PATH", tmp_path / "holdout-g.lock")
    assert _code(["gtrend", "holdout", "lock", "--cache-dir", str(cache), "--count-report", str(report),
                  "--walkforward-report", str(tmp_path / "none.json")]) == 2
    assert "comes first" in capsys.readouterr().err and not (tmp_path / "holdout-g.lock").exists()


def test_the_run_command_passes_the_confirmation_and_the_retry_flag(tmp_path, monkeypatch, capsys):
    from ewbot.gtrend import holdout as gh

    cache, _ = _stage1(tmp_path)
    seen = []

    def fake_run(pre2024, **kw):
        seen.append(kw)
        return {"first_run": None}

    monkeypatch.setattr(gh, "run_holdout", fake_run)
    monkeypatch.setattr(gh, "result_lines", lambda lock: ["holdout PASSED"])
    assert main(["gtrend", "holdout", "run", "--confirm", "--cache-dir", str(cache)]) == 0
    assert main(["gtrend", "holdout", "run", "--confirm", "--retry-after-technical-failure", "--cache-dir", str(cache)]) == 0
    assert seen == [{"confirm": True, "cache_dir": cache, "lock_path": gh.LOCK_PATH, "retry": False},
                    {"confirm": True, "cache_dir": cache, "lock_path": gh.LOCK_PATH, "retry": True}]
    assert capsys.readouterr().out.count("holdout PASSED") == 2


def test_the_run_command_refuses_without_a_lock(tmp_path, monkeypatch, capsys):
    from ewbot.gtrend import holdout as gh

    cache, _ = _stage1(tmp_path)
    monkeypatch.setattr(gh, "LOCK_PATH", tmp_path / "holdout-g.lock")
    assert _code(["gtrend", "holdout", "run", "--confirm", "--cache-dir", str(cache)]) == 2
    assert "not a valid strategy-G lock" in capsys.readouterr().err
    assert [p.name for p in cache.iterdir()] == ["BTC-USD_1h.parquet"]  # nothing was fetched
```

- [ ] **Step 2: 실패를 확인한다**

Run: `uv run --group live pytest tests/gtrend/test_cli_gtrend.py -q`
Expected: `13 failed, 1 passed` (`gtrend`가 아직 `ewbot`의 명령이 아니어서 `invalid choice: 'gtrend'`로 끝난다. 통과하는 하나는 `test_the_cli_loads_gtrend_only_for_gtrend_commands`다)

- [ ] **Step 3: `cli.py`를 고친다**

아래 패치를 그대로 적용한다. 기존 줄은 하나도 지우지 않고, 문서 문자열의 마지막 줄 하나만 이어 쓴다.

```bash
git apply <<'PATCH'
diff --git a/src/ewbot/cli.py b/src/ewbot/cli.py
index d6a255a..a43bc0c 100644
--- a/src/ewbot/cli.py
+++ b/src/ewbot/cli.py
@@ -14,7 +14,11 @@ ledger (paper-b branch); its research commands never read a bar from 2024-01-01
 `aeth fetch | stage1 | holdout lock | holdout run | paper run | paper status` (Plan 5a) is A-ETH (ewbot.aeth):
 strategy A, frozen, on ETH-USD with its own 1h cache, stage-1 record (aeth-stage1.json), lock (holdout-aeth.lock)
 and ledger (paper-aeth branch); like `paper` it has no strategy or config options, and ewbot.aeth is imported only
-inside its handlers, so `ewbot live …` and `ewbot paper …` never load it."""
+inside its handlers, so `ewbot live …` and `ewbot paper …` never load it.
+`gtrend count | walkforward | holdout lock | holdout run` (Plan 9) is strategy G (ewbot.gtrend): strategy E's channel
+breakout on 4h bars, on A's BTC 1h cache before 2024 and, after holdout-g.lock, on its own file of bars from 2024 on. Each
+stage runs once and needs --confirm; no option changes a rule, a candidate, a window or a bar; ewbot.gtrend is imported
+only inside its handlers."""
 
 from __future__ import annotations
 
@@ -188,6 +192,28 @@ def build_parser() -> argparse.ArgumentParser:
     p_epr.add_argument("--ledger-dir", type=Path, required=True)
     p_eps = ep_sub.add_parser("status", help="print the paper-A-ETH ledger's status (read-only, no network)")
     p_eps.add_argument("--ledger-dir", type=Path, required=True)
+
+    p_g = sub.add_parser("gtrend", help="strategy G (Plan 9): 4h channel breakout - count, walk-forward, one-shot holdout")
+    g_sub = p_g.add_subparsers(dest="g_cmd", required=True)
+    g_cache = argparse.ArgumentParser(add_help=False)
+    g_cache.add_argument("--cache-dir", type=Path, default=Path("data/cache"))
+    p_gc = g_sub.add_parser("count", parents=[g_cache],
+                            help="stage 1, ONCE: entries per month of the 4 candidates, 2017-01..2023-12 (counts only)")
+    p_gc.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
+    p_gc.add_argument("--out", type=Path, default=Path("reports/gtrend-count.json"))
+    p_gc.add_argument("--confirm", action="store_true")
+    p_gw = g_sub.add_parser("walkforward", parents=[g_cache], help="stage 2, ONCE: the walk-forward on 2017-2023")
+    p_gw.add_argument("--count-report", type=Path, default=Path("reports/gtrend-count.json"))
+    p_gw.add_argument("--out", type=Path, default=Path("reports/gtrend-walkforward.json"))
+    p_gw.add_argument("--confirm", action="store_true")
+    p_gh = g_sub.add_parser("holdout", help="holdout-g.lock and the ONE-SHOT strategy-G holdout")
+    gh_sub = p_gh.add_subparsers(dest="gh_cmd", required=True)
+    p_ghl = gh_sub.add_parser("lock", parents=[g_cache], help="write holdout-g.lock from the two stage reports (commit it)")
+    p_ghl.add_argument("--count-report", type=Path, default=Path("reports/gtrend-count.json"))
+    p_ghl.add_argument("--walkforward-report", type=Path, default=Path("reports/gtrend-walkforward.json"))
+    p_ghr = gh_sub.add_parser("run", parents=[g_cache], help="run the holdout ONCE (the user's approval: --confirm)")
+    p_ghr.add_argument("--confirm", action="store_true")
+    p_ghr.add_argument("--retry-after-technical-failure", action="store_true")
     return parser
 
 
@@ -1414,6 +1440,108 @@ def cmd_aeth(args: argparse.Namespace) -> int:
     return {"fetch": _e_fetch, "stage1": _e_stage1}[args.e_cmd](args)
 
 
+# ----------------------------------------------------------------------------- strategy G (Plan 9)
+# ewbot.gtrend is imported inside these handlers only: `ewbot live …` and `ewbot paper …` never load it.
+
+
+def _g_unconfirmed(args: argparse.Namespace, what: str) -> bool:
+    if args.confirm:
+        return False
+    print(f"refusing: {what} runs once, after the user's approval: re-run with --confirm", file=sys.stderr)
+    return True
+
+
+def _g_pre2024(args: argparse.Namespace) -> pd.DataFrame:
+    """A's cached BTC bars before 2024-01-01 (load_btc_1h filters the rest out while reading and checks the window)."""
+    from ewbot.gtrend.data import cache_file, load_btc_1h
+
+    path = cache_file(args.cache_dir)
+    if not path.exists():
+        raise SystemExit(f"1h cache not found: {path} - strategy G reads A's BTC cache and never fetches bars before 2024")
+    return load_btc_1h(args.cache_dir)
+
+
+def _g_count(args: argparse.Namespace) -> int:
+    from ewbot.gtrend.count import build_report, report_lines, run_count
+    from ewbot.gtrend.data import DataWindowError
+
+    if _g_unconfirmed(args, "stage 1 of strategy G"):
+        return 2
+    if args.out.exists():
+        _refuse(f"{args.out} exists: stage 1 of strategy G has run, and it runs once")
+    try:
+        df = _g_pre2024(args)
+        rep = build_report(run_count(df, args.workers), df)
+    except DataWindowError as exc:
+        _refuse(str(exc))
+    _b_write_json(args.out, rep)
+    for line in report_lines(rep):
+        print(line)
+    print(f"json: {args.out}")
+    return 0
+
+
+def _g_walkforward(args: argparse.Namespace) -> int:
+    from ewbot.gtrend.data import DataWindowError
+    from ewbot.gtrend.research import ResearchError, load_count_report, report_lines, walk_forward
+
+    if _g_unconfirmed(args, "stage 2 of strategy G"):
+        return 2
+    if args.out.exists():
+        _refuse(f"{args.out} exists: stage 2 of strategy G has run, and it runs once")
+    try:
+        count_rep, count_sha = load_count_report(args.count_report)
+        rep = walk_forward(_g_pre2024(args), count_rep, count_sha)
+    except (DataWindowError, ResearchError) as exc:
+        _refuse(str(exc))
+    _b_write_json(args.out, rep)
+    for line in report_lines(rep):
+        print(line)
+    print(f"json: {args.out}")
+    return 0
+
+
+def _g_holdout_lock(args: argparse.Namespace) -> int:
+    from ewbot.gtrend import holdout as gh
+    from ewbot.gtrend.data import DataWindowError, LockError
+    from ewbot.gtrend.research import ResearchError
+
+    try:
+        lock = gh.create_lock(_g_pre2024(args), now_ts=int(time.time()), count_path=args.count_report,
+                              walkforward_path=args.walkforward_report, lock_path=gh.LOCK_PATH)
+    except (DataWindowError, LockError, ResearchError, gh.HoldoutGError) as exc:
+        _refuse(str(exc))
+    print(f"holdout-g.lock written: {gh.LOCK_PATH} (sha256 {lock['sha256'][:12]}, N={lock['n']}, last bar "
+          f"{time.strftime('%Y-%m-%d %H:%M', time.gmtime(lock['last_bar_ts']))} UTC).\n"
+          "Commit it NOW, before the holdout runs:\n"
+          f'  git add "{gh.LOCK_PATH}"\n  git commit -m "chore(gtrend): lock the strategy-G holdout {lock["sha256"][:12]}"')
+    return 0
+
+
+def _g_holdout_run(args: argparse.Namespace) -> int:
+    from ewbot.gtrend import holdout as gh
+    from ewbot.gtrend.data import DataWindowError, LockError
+    from ewbot.gtrend.research import ResearchError
+
+    if _g_unconfirmed(args, "the strategy-G holdout"):
+        return 2
+    try:
+        lock = gh.run_holdout(_g_pre2024(args), confirm=True, cache_dir=args.cache_dir, lock_path=gh.LOCK_PATH,
+                              retry=args.retry_after_technical_failure)
+    except (DataWindowError, LockError, ResearchError, gh.HoldoutGError) as exc:
+        _refuse(str(exc))
+    for line in gh.result_lines(lock):
+        print(line)
+    print(f"result in {gh.LOCK_PATH} first_run; the attempt and the result are committed (2 commits)")
+    return 0
+
+
+def cmd_gtrend(args: argparse.Namespace) -> int:
+    if args.g_cmd == "holdout":
+        return _g_holdout_lock(args) if args.gh_cmd == "lock" else _g_holdout_run(args)
+    return {"count": _g_count, "walkforward": _g_walkforward}[args.g_cmd](args)
+
+
 _COMMANDS = {
     "fetch": cmd_fetch,
     "backtest": cmd_backtest,
@@ -1424,6 +1552,7 @@ _COMMANDS = {
     "live": cmd_live,
     "stratb": cmd_stratb,
     "aeth": cmd_aeth,
+    "gtrend": cmd_gtrend,
 }
 
 
PATCH
```

`git apply`가 거부하면(다른 변경으로 줄이 밀린 경우) 같은 내용을 손으로 넣는다: ① 모듈 문서 문자열 끝에 `gtrend` 문단, ② `build_parser`의 `return parser` 바로 앞에 `p_g` 블록, ③ `_COMMANDS` 바로 앞에 `strategy G (Plan 9)` 처리기 묶음, ④ `_COMMANDS`에 `"gtrend": cmd_gtrend`.

- [ ] **Step 4: 통과를 확인한다**

Run: `uv run --group live pytest tests/gtrend/test_cli_gtrend.py -q`
Expected: `14 passed`

- [ ] **Step 5: 커밋**

```bash
git add src/ewbot/cli.py tests/gtrend/test_cli_gtrend.py
git commit -m "feat(gtrend): ewbot gtrend count | walkforward | holdout lock | holdout run (each needs --confirm)"
```

### Task 8: 격리 가드, 변경 금지 경로와 A 지문 확인, 전체 테스트

**Files:**
- Create: `tests/gtrend/test_isolation.py`
- Modify: `README.md`(Layout에 한 줄)

**Interfaces:**
- Consumes: `ewbot.paper.fingerprint`의 `PROJECT_ROOT`, `current_fingerprint() -> str`, `is_fingerprinted(rel: str) -> bool`, `tree_files() -> dict[str, bytes]`; `ewbot.gtrend.holdout.A_MODULES`
- Produces: 없음(가드와 확인만)

- [ ] **Step 1: 격리 테스트를 쓴다**

이 테스트는 이미 만든 코드를 지키는 가드다. 가드마다 그 가드가 실제로 잡는지 보는 매개변수 테스트(`test_the_name_guard_catches`, `test_the_writer_guard_catches`, `test_the_protected_list_catches`)가 함께 있다.

**`tests/gtrend/test_isolation.py`**

```python
"""Strategy-A protection (Plan 9 spec 1, 3, 6): G must not change anything A's paper, live or research depends on, nor the
ended strategies' code. These run in the full suite; tests/paper/test_static.py (run by ci.yml) scans gtrend/ too."""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path

import pytest

import ewbot
from ewbot.paper.fingerprint import PROJECT_ROOT, current_fingerprint, is_fingerprinted, tree_files

SRC = Path(ewbot.__file__).resolve().parent
FROZEN_A = "e0435223a3f9f1ef69c79b54541958f9634989b86728da02332f21d298bac5f1"
PROTECTED = (
    "src/ewbot/types.py", "src/ewbot/config.py", "src/ewbot/indicators.py", "src/ewbot/data/",
    "src/ewbot/waves/", "src/ewbot/strategy/", "src/ewbot/engine/", "src/ewbot/execution/", "src/ewbot/risk/",
    "src/ewbot/paper/", "src/ewbot/live/", "src/ewbot/backtest/", "src/ewbot/stratb/", "src/ewbot/paperb/",
    "src/ewbot/aeth/", "holdout.lock", "holdout-aeth.lock", "holdout-b.lock", "aeth-stage1.json", ".github/workflows/",
    "scripts/", "ops/", "deploy/", "uv.lock", "pyproject.toml",
)
G_PATHS = ("src/ewbot/gtrend/", "tests/gtrend/")
MODULES = {"gtrend/__init__.py", "gtrend/config.py", "gtrend/rules.py", "gtrend/engine.py", "gtrend/data.py",
           "gtrend/count.py", "gtrend/research.py", "gtrend/holdout.py"}
FORBIDDEN = {"allow_holdout", "include_holdout", "unlock_2024", "check_before_holdout", "_map_tasks", "_init_worker"}
FOREIGN_PACKAGES = ("ewbot.paper", "ewbot.paperb", "ewbot.live", "ewbot.aeth", "ewbot.stratb", "ewbot.waves", "ewbot.strategy",
                    "ewbot.engine")
A_ARTIFACTS = {"paper.yml", "ci.yml", "holdout.lock", "refs/heads/paper", "origin/paper", "BTC-USD_1h.parquet"}
WRITERS = {"to_parquet", "to_csv", "to_pickle", "write_table", "write_bytes", "write_text", "update_cache", "unlink", "rename",
           "replace"}
NETWORK = {"fetch_1h", "requests", "coinbase_history", "urlopen", "Session"}


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(PROJECT_ROOT), *args], capture_output=True, text=True, timeout=60)


def _merge_base() -> str | None:
    """The merge-base with master that is nearest to HEAD: a local master that lags origin/master must not make master's own
    newer commits look like this branch's changes."""
    best: tuple[int, str] | None = None
    for ref in ("origin/master", "master"):
        r = _git("merge-base", "HEAD", ref)
        if r.returncode != 0:
            continue
        base = r.stdout.strip()
        ahead = _git("rev-list", "--count", f"{base}..HEAD")
        if ahead.returncode == 0 and (best is None or int(ahead.stdout) < best[0]):
            best = (int(ahead.stdout), base)
    return None if best is None else best[1]


def _files() -> list[Path]:
    return sorted((SRC / "gtrend").rglob("*.py"))


def _modules():
    for f in _files():
        yield f.relative_to(SRC).as_posix(), ast.parse(f.read_text(encoding="utf-8"), filename=str(f))


def _names(tree: ast.AST) -> set[str]:
    """Every identifier and whole string of a module: names, attributes, keywords, parameters, imports, definitions."""
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            out.add(node.id)
        elif isinstance(node, ast.Attribute):
            out.add(node.attr)
        elif isinstance(node, ast.keyword) and node.arg:
            out.add(node.arg)
        elif isinstance(node, ast.arg):
            out.add(node.arg)
        elif isinstance(node, ast.alias):
            out.add(node.name.split(".")[-1])
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(node.name)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            out.add(node.value)
    return out


def test_strategy_a_fingerprint_is_unchanged():
    assert current_fingerprint() == FROZEN_A
    assert FROZEN_A.startswith("e0435223a3f9")


def test_gtrend_is_outside_strategy_a_fingerprinted_folders():
    assert not is_fingerprinted("gtrend/x.py") and not is_fingerprinted("gtrend/sub/y.py")
    assert {rel for rel, _ in _modules()} == MODULES
    assert not [p for p in tree_files() if p.startswith("src/ewbot/gtrend/")]


def test_gtrend_work_changes_no_protected_path():
    """Since the merge-base with master (tracked changes and new untracked files): a branch that touches strategy G touches no
    protected path. A branch that does not touch G is not concerned."""
    base = _merge_base()
    if base is None:
        pytest.skip("no master branch in this clone (shallow CI checkout)")
    diff = _git("diff", "--name-only", base)
    new = _git("ls-files", "--others", "--exclude-standard")
    assert diff.returncode == 0 and new.returncode == 0
    changed = set(diff.stdout.split()) | set(new.stdout.split())
    if any(p.startswith(G_PATHS) for p in changed):
        assert sorted(p for p in changed if p.startswith(PROTECTED)) == []


@pytest.mark.parametrize("path", ["src/ewbot/strategy/base.py", "src/ewbot/data/candles.py", "holdout.lock",
                                  ".github/workflows/paper.yml", "src/ewbot/backtest/metrics.py", "src/ewbot/aeth/data.py"])
def test_the_protected_list_catches(path):
    assert path.startswith(PROTECTED)


def test_gtrend_and_strategy_are_different_folders():
    assert not "src/ewbot/gtrend/config.py".startswith(PROTECTED) and not "src/ewbot/cli.py".startswith(PROTECTED)
    assert "holdout-g.lock" not in PROTECTED and not "holdout-g.lock".startswith(PROTECTED)


@pytest.mark.parametrize(
    "src",
    [
        "run(cfg, allow_holdout=True)",
        "load_1h(path, include_holdout=True)",
        "def f(unlock_2024=False): ...",
        "from ewbot.backtest.runner import _map_tasks",
        "import ewbot.backtest.runner as r\nr._init_worker(1)",
        'x = "check_before_holdout"',
    ],
)
def test_the_name_guard_catches(src):
    assert _names(ast.parse(src)) & FORBIDDEN


def test_gtrend_uses_none_of_the_forbidden_names_in_any_form():
    for f in _files():
        text = f.read_text(encoding="utf-8")
        assert not _names(ast.parse(text)) & FORBIDDEN, f.name
        assert not [name for name in FORBIDDEN if name in text], f.name  # comments and docstrings too


def test_only_gtrend_holdout_uses_the_unlock_keyword():
    users = {rel for rel, tree in _modules() if "unlock_holdout_g" in _names(tree)}
    assert users == {"gtrend/holdout.py"}  # == and not <=: the guard looks at a module that does use it


def test_gtrend_reads_candles_only_in_data_py_and_holdout_py():
    readers = {rel for rel, tree in _modules() if "read_parquet" in _names(tree)}
    assert readers == {"gtrend/data.py", "gtrend/holdout.py"}


@pytest.mark.parametrize("src", ["df.to_parquet(p)", "p.write_bytes(b)", "p.unlink()", "update_cache(p)", "os.replace(a, b)"])
def test_the_writer_guard_catches(src):
    assert _names(ast.parse(src)) & WRITERS


def test_only_gtrend_holdout_writes_a_file_and_it_never_names_a_s_cache():
    """A's cache stays as it is: the lock and strategy G's own file of bars are written by holdout.py; the reports by the
    CLI. holdout.py builds its file name with g_cache_file and does not use data.cache_file, A's path."""
    writers = {rel for rel, tree in _modules() if _names(tree) & WRITERS}
    assert writers == {"gtrend/holdout.py"}
    names = _names(ast.parse((SRC / "gtrend" / "holdout.py").read_text(encoding="utf-8")))
    assert "g_cache_file" in names and "cache_file" not in names and "load_btc_1h" not in names


def test_only_gtrend_holdout_can_reach_the_network():
    users = {rel for rel, tree in _modules() if _names(tree) & NETWORK}
    assert users == {"gtrend/holdout.py"}


def test_gtrend_imports_no_runtime_no_waves_and_no_strategy_code():
    seen: set[str] = set()
    for rel, tree in _modules():
        mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        mods |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        seen |= mods
        assert not [m for m in mods if m.startswith(FOREIGN_PACKAGES)], rel
    assert {"ewbot.execution.costs", "ewbot.risk.sizing", "ewbot.data.candles", "ewbot.indicators",
            "ewbot.backtest.metrics", "ewbot.backtest.benchmarks", "ewbot.backtest.walkforward"} <= seen  # imported only


def test_the_lock_records_every_strategy_a_module_gtrend_imports():
    from ewbot.gtrend.holdout import A_MODULES

    imported: set[str] = set()
    for _, tree in _modules():
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("ewbot.") and not (n.module or "").startswith(
                    "ewbot.gtrend"):
                imported.add((n.module or "")[len("ewbot."):].replace(".", "/") + ".py")
    assert imported == set(A_MODULES)
    assert all((SRC / rel).is_file() for rel in A_MODULES)


def test_gtrend_never_names_strategy_a_runtime_artifacts():
    for rel, tree in _modules():
        assert not _names(tree) & A_ARTIFACTS, rel
```

- [ ] **Step 2: 격리 테스트를 실행한다**

Run: `uv run --group live pytest tests/gtrend/test_isolation.py -q`
Expected: `29 passed`

- [ ] **Step 3: 변경 금지 경로가 그대로인지 확인한다**

Run:
```bash
git fetch origin
git diff --name-only origin/master...HEAD
```
Expected: 아래 경로만 나온다. `src/ewbot/` 아래에서는 `cli.py`와 `gtrend/`만 있어야 한다.
```
README.md
docs/superpowers/plans/2026-11-30-ewbot-plan9-strategy-g.md
docs/superpowers/specs/2026-11-30-ewbot-plan9-strategy-g-design.md
src/ewbot/cli.py
src/ewbot/gtrend/__init__.py
src/ewbot/gtrend/config.py
src/ewbot/gtrend/count.py
src/ewbot/gtrend/data.py
src/ewbot/gtrend/engine.py
src/ewbot/gtrend/holdout.py
src/ewbot/gtrend/research.py
src/ewbot/gtrend/rules.py
tests/gtrend/__init__.py
tests/gtrend/helpers.py
tests/gtrend/test_cli_gtrend.py
tests/gtrend/test_count.py
tests/gtrend/test_data.py
tests/gtrend/test_engine.py
tests/gtrend/test_holdout.py
tests/gtrend/test_isolation.py
tests/gtrend/test_research.py
tests/gtrend/test_rules.py
```

Run:
```bash
git diff --name-only origin/master...HEAD | grep -E '^(src/ewbot/(types|config|indicators)\.py|src/ewbot/(data|waves|strategy|engine|execution|risk|paper|live|backtest|stratb|paperb|aeth)/|holdout(-aeth|-b)?\.lock|\.github/|scripts/|ops/|deploy/|uv\.lock|pyproject\.toml)' ; echo "exit=$?"
```
Expected: 경로가 한 줄도 나오지 않고 `exit=1`

Run: `git status --porcelain -- data/cache holdout.lock holdout-aeth.lock`
Expected: 출력 없음

- [ ] **Step 4: A 지문을 확인한다**

Run: `uv run python -c "from ewbot.paper.fingerprint import current_fingerprint as f; print(f()[:12])"`
Expected: `e0435223a3f9`

Run: `uv run --group live pytest tests/paper/test_fingerprint.py tests/paper/test_static.py -q`
Expected: `48 passed`

- [ ] **Step 5: 동결될 세 파일이 이 계획의 코드와 바이트 단위로 같은지 확인한다**

Run: `shasum -a 256 src/ewbot/gtrend/config.py src/ewbot/gtrend/rules.py src/ewbot/gtrend/engine.py`
Expected:
```
f49fcd5801db8cba4a2ceafd8b7b94e3a3032c7f56b047ec991d65ce3e58fd6c  src/ewbot/gtrend/config.py
0f530b80a19f93e668706192d62112e8b7b979f682e26132e587778676461bbc  src/ewbot/gtrend/rules.py
ff059e04cc76212caca598cc858b2e75cb4d25bd696d3eb42bf5988d705e3053  src/ewbot/gtrend/engine.py
```

값이 다르면 그 파일이 Task 1, 2의 코드 블록과 다른 것이다(끝의 줄바꿈 하나까지 같아야 한다). 테스트가 모두 통과하더라도 계획의 코드로 되돌리고, 일부러 바꿨다면 Task 9 전에 사용자에게 보고한다. ①을 실행하면 이 세 파일이 동결되기 때문이다.

- [ ] **Step 6: README의 Layout에 한 줄을 더한다**

`README.md`의 `## Layout` 코드 블록에서 `src/ewbot/aeth/` 줄 바로 아래에 다음 줄을 넣는다.

```
src/ewbot/gtrend/     strategy G (Plan 9): 4h channel breakout - rules, 1h engine, count gate, walk-forward, lock and one-shot holdout
```

- [ ] **Step 7: 전체 테스트를 실행한다**

Run: `uv run --group live pytest -q`
Expected: `2021 passed, 1 skipped` (약 6분. E의 커밋 `1ef956f`가 없는 복제본에서는 통과가 하나 줄고 건너뜀이 하나 는다)

- [ ] **Step 8: 커밋**

```bash
git add tests/gtrend/test_isolation.py README.md
git commit -m "test(gtrend): isolation guards - frozen paths, A fingerprint, writer, network and unlock-keyword guards"
```

### Task 9: ① 실제 실행 (한 번만)

**이 Task가 이 계획의 끝이다. ②와 ③은 실행하지 않는다.** ①을 실행하면 `config.py`, `rules.py`, `engine.py`가 동결된다. 실패하면 G는 끝난다. 그러므로 실행 전에 아래 조건을 모두 확인한다.

**Files:**
- Create: `reports/gtrend-count.json`(명령이 쓴다. `git add -f`로 커밋한다)
- Modify: `docs/superpowers/specs/2026-11-30-ewbot-plan9-strategy-g-design.md`(9절), `README.md`(전략 표의 G 행)

**Interfaces:**
- Consumes: `ewbot gtrend count --confirm`, `ewbot.gtrend.data`의 `cache_file`, `read_ts`, `coverage`
- Produces: ①의 보고서와 그 sha256. ②의 유일한 입력이다

- [ ] **Step 1: 실행 조건을 확인한다**

1. Task 1~8이 모두 커밋됐고 작업 트리가 깨끗하다: `git status --porcelain --untracked-files=no`의 출력이 없다.
2. Task 8의 전체 테스트가 통과했다.
3. 사용자에게 "①을 지금 한 번 실행한다. 실행하면 세 파일이 동결되고, 미달이면 G는 끝난다"고 알렸다.
4. 캐시 위치를 정한다. 작업 사본에 `data/cache/BTC-USD_1h.parquet`가 없으면(git worktree에는 없다) 주 체크아웃의 `data/cache`를 절대 경로로 `--cache-dir`에 준다. 읽기만 한다. 아래에서는 그 경로를 `$CACHE`라고 쓴다.

```bash
CACHE="$(git rev-parse --path-format=absolute --git-common-dir)/../data/cache"
ls "$CACHE/BTC-USD_1h.parquet"
```
Expected: 파일 경로가 나온다. 없으면 멈추고 사용자에게 보고한다(G는 2024년 이전 봉을 받지 않는다).

- [ ] **Step 2: 가격을 읽지 않고 캐시를 잰다**

Run:
```bash
uv run python -c "
import sys
from pathlib import Path
from ewbot.gtrend.data import cache_file, read_ts, coverage
print(coverage(read_ts(cache_file(Path(sys.argv[1])))))" "$CACHE"
```
Expected: `Coverage(first_ts=1483228800, last_ts=1704063600, rows=…, missing_hours=…)`이고 `missing_hours`가 300 이하다(E의 실행 때는 `rows=61301, missing_hours=43`이었다). 첫 봉이나 마지막 봉이 다르거나 300을 넘으면 실행하지 않고 수치를 사용자에게 보고한다. 한도와 캐시는 고치지 않는다.

- [ ] **Step 3: 동결할 코드의 커밋을 적어 둔다**

Run: `git rev-parse --short HEAD`
Expected: Task 8의 커밋 해시. 9절의 기록에 쓴다.

- [ ] **Step 4: ①을 한 번 실행한다**

Run: `uv run ewbot gtrend count --confirm --cache-dir "$CACHE"`
Expected: 아래 모양의 출력(숫자는 실행 결과). 수익, 자산, 승률 같은 성과 값은 한 줄도 없다.
```
strategy G entries, 2017-01-01 .. 2024-01-01 (end exclusive), 84 months
cache: <rows> hours, <missing> missing (limit 300), sha256 <12자리>
N=20 exit=10: <건수> entries, <월평균> per month
N=40 exit=20: <건수> entries, <월평균> per month
N=55 exit=27: <건수> entries, <월평균> per month
N=100 exit=50: <건수> entries, <월평균> per month
median of 4 candidates = <중앙값> entries = <월평균> per month (needs >= 84 entries)
verdict: PROCEED 또는 STOP
stage 2 candidates (>= 84 entries): …        (PROCEED일 때만)
frozen from now on: config.py <12자리>, rules.py <12자리>, engine.py <12자리>
next: …
json: <저장소 루트>/reports/gtrend-count.json
```

명령이 `refusing: …`으로 끝나면(캐시 거부) 보고서는 쓰이지 않는다. 고치지 않고 사용자에게 보고한다. **결과가 나온 뒤에는 어떤 이유로도 다시 실행하지 않는다**(보고서가 있으면 명령이 거부한다).

- [ ] **Step 5: 보고서를 커밋한다**

```bash
shasum -a 256 reports/gtrend-count.json
git add -f reports/gtrend-count.json
git commit -m "chore(gtrend): record stage 1 (count gate) of strategy G"
```

`reports/`는 `.gitignore`에 있어서 `-f`가 필요하다. ②와 잠금이 이 파일의 sha256을 묶으므로 파일을 고치거나 다시 쓰지 않는다. **이 커밋이 ②의 선행 조건이다:** ②(`walkforward`), 잠금, ③은 git HEAD에 커밋돼 있고 바이트까지 같은 보고서만 읽는다. 커밋하지 않았거나 커밋 뒤에 고친 파일은 계산 전에 거부된다.

- [ ] **Step 6: 명세 9절과 README에 결과를 적는다**

명세의 `## 9. 진행 기록` 끝에 아래 줄을 더한다. 꺾쇠 안의 값은 `reports/gtrend-count.json`에서 그대로 옮긴다(`candidates[].entries`, `candidates[].monthly`, `median_entries`, `median_monthly`, `data.rows`, `data.missing_hours`, `verdict`, `stage2_candidates`, `code`의 앞 12자리).

PROCEED일 때:
```
- <실행한 날짜>: ① 횟수 점검을 한 번 실행했다(`uv run ewbot gtrend count --confirm`, 코드 커밋 `<Step 3의 해시>`, 1시간봉 <data.rows>개, 빠진 시간 <data.missing_hours>시간). N = 20, 40, 55, 100의 진입은 <건수 4개>건(월 <월평균 4개>건)이다. 중앙값 <median_entries>건, 월 <median_monthly>건 ≥ 84건. 판정: **PROCEED.** ②의 후보는 <stage2_candidates>다. 수익은 계산하지도 보지도 않았다. `config.py`, `rules.py`, `engine.py`는 이 실행부터 동결한다(sha256 앞 12자리: <세 값>). 보고서 `reports/gtrend-count.json`의 sha256은 <Step 5의 값>이다. ②는 사용자 승인 뒤에 실행한다.
```

STOP일 때:
```
- <실행한 날짜>: **전략 G는 ① 횟수 점검에서 끝났다. 수익은 계산하지도 보지도 않았다.** 실행 `uv run ewbot gtrend count --confirm`, 코드 커밋 `<Step 3의 해시>`, 1시간봉 <data.rows>개, 빠진 시간 <data.missing_hours>시간. N = 20, 40, 55, 100의 진입은 <건수 4개>건(월 <월평균 4개>건)이다. 중앙값 <median_entries>건, 월 <median_monthly>건 < 84건. 판정: **STOP.** 합격선은 결과를 본 뒤 바꾸지 않았다. 워크포워드, `holdout-g.lock`, 2024 이후 데이터는 G를 위해 쓰지 않았다. 후속 변형은 없다.
```

`README.md`의 전략 표에서 `| **Strategy G** (Plan 9) |`로 시작하는 행의 마지막 칸(상태)을 바꾼다.

PROCEED일 때:
```
In progress: stage 1 (count gate) passed on <실행한 날짜> with a median of <median_monthly> entries/month in 2017–2023 (bar 1.0); no performance computed; stage 2 awaits the user's approval ([spec §9](docs/superpowers/specs/2026-11-30-ewbot-plan9-strategy-g-design.md)).
```

STOP일 때:
```
Ended at the pre-registered count check before walk-forward: median <median_monthly> entries/month in 2017–2023, bar 1.0; no performance computed ([spec §9](docs/superpowers/specs/2026-11-30-ewbot-plan9-strategy-g-design.md)).
```

STOP일 때는 README의 Documents 목록에서 `Plan 9: strategy G`의 `(in progress)`도 `(ended)`로 바꾼다.

```bash
git add docs/superpowers/specs/2026-11-30-ewbot-plan9-strategy-g-design.md README.md
git commit -m "docs(gtrend): record the result of stage 1 of strategy G"
```

- [ ] **Step 7: 동결을 확인하고 사용자에게 보고한다**

Run:
```bash
uv run python -c "
import json
from ewbot.gtrend.count import frozen_hashes
rep = json.load(open('reports/gtrend-count.json'))
print(rep['code'] == frozen_hashes(), rep['verdict'], rep['stage2_candidates'])"
```
Expected: `True PROCEED [...]` 또는 `True STOP []`

사용자에게 보고할 것: 후보별 건수와 월평균, 중앙값, 판정, ②로 가는 후보, 캐시의 행 수와 빠진 시간, 동결된 세 파일의 해시, 보고서의 sha256. 그리고 다음을 분명히 말한다.

- **②(워크포워드)와 ③(잠금, 홀드아웃)은 이 계획에서 실행하지 않았다.** PROCEED이면 ②는 사용자가 승인한 뒤 `uv run ewbot gtrend walkforward --confirm --cache-dir "$CACHE"`로 한 번 실행한다(Step 5에서 ①의 보고서를 이미 커밋했으므로 읽을 수 있다. 보고서 경로는 고정이라 `--out`은 없다). ③은 ②가 통과하고 사용자가 다시 승인한 뒤에 한다.
- **②를 실행한 직후(결과를 본 뒤 어떤 파일도 고치기 전에) 보고서를 커밋한다.** `reports/`는 `.gitignore`에 있으므로 Task 9의 ① 보고서와 같이 `-f`가 필요하다. 이 커밋이 "한 번만"을 지키는 장치의 일부다(잠금과 ③도 이 보고서를 커밋된 그대로만 받는다): `ewbot gtrend count`와 `walkforward`는 보고서가 git 이력에 한 번이라도 올라간 적이 있으면(파일을 지웠어도) 계산 전에 거부한다.
  ```bash
  shasum -a 256 reports/gtrend-walkforward.json
  git add -f reports/gtrend-walkforward.json
  git commit -m "chore(gtrend): record stage 2 (walk-forward) of strategy G"
  ```
  ②의 보고서는 실행 시점의 `gtrend/*.py` 전부의 sha256(`gtrend_code`)을 적는다. 잠금(`holdout lock`)은 그 값이 지금의 `gtrend/*.py`와 같을 때만 만들어지므로, ② 뒤에 `research.py`를 포함한 어떤 `gtrend/*.py`든 고치고 ②를 다시 실행해 더 나은 결과를 남길 수는 없다. 그러므로 ②를 실행한 뒤에는 `src/ewbot/gtrend/`의 파일을 고치지 않고, 고쳐야 하면 사용자에게 보고한다. ①의 보고서에 적힌 전략 A 모듈의 해시(`a_modules`)가 ② 실행 시점과 다르면 ②는 실행되지 않는다.
- STOP이면 G는 끝났고 다음 단계는 없다.
- 이제부터 `src/ewbot/gtrend/config.py`, `rules.py`, `engine.py`는 바꾸지 않는다. 버그를 찾으면 고치지 않고 사용자에게 보고한다.
