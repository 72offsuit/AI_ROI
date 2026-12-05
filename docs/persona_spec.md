# S2 명세 — Persona 6종 · Hidden Trait 16종 (#76)

> **이 문서 하나로 S2 를 이해하는 것이 목표다.** 처음 붙는 팀원은 1절부터 순서대로 읽는다.
>
> | 무엇이 정본인가 | 위치 |
> |---|---|
> | **값**(구성비·모수) | `config/simulator_config.yaml` — 내용은 JSON 문법. 이 문서의 표지(`<!-- config:… -->`) 사이 표는 `tests/test_simulator_persona.py` 가 config 와 대조한다 |
> | **결정과 근거**(왜 6종, 왜 Beta, 왜 정수 매듭표) | `docs/decisions/DR-S2-persona-mix.md` · `DR-S2-hidden-trait-dist.md` · `DR-S2-trait-sampling.md` |
> | **코드** | `src/simulator/_internal/{genconfig,traits,fixedpoint,persona,world}.py` |
> | **설명**(이 문서) | 위 셋을 한 흐름으로 묶는다. 숫자를 새로 정하지 않는다 |
> | **지금 행동 기제**(sim-0.9) | `docs/simulator_generation.md` §9 「현재 구현 기제 (sim-0.9)」. 이 문서는 S2 당시 명세이고, 그 뒤 구현과 달라진 서술은 그 자리에 「S2 당시」 · 「처리됨」으로 표시했다(#225 정정) |
>
> 현재 생성 config: `sim-gen-v7` · 생성 부분 다이제스트 `5a2301b07b16f00098fe5781f54e24d62640c245845e2b5e197d6220e2a8e56f` · `SIMULATOR_VERSION` `sim-0.9`
> (S3 #77 `sim-gen-v2`·`sim-0.3`: P6 `signup_day_range` 추가 — `docs/decisions/DR-S3-p6-signup.md`. 페르소나·Trait 값은 `sim-gen-v1` 과 같다)
> (#183: 관측 중 가입 고객의 첫 구매 뒤 재구매 게이트로 `sim-0.5` — `docs/decisions/DR-183-purchase-calibration.md`. 생성 config·Trait 값은 그대로다)
> (S4~S6 #143 `sim-gen-v3`·`sim-0.4`: `behavior`·`catalog` 블록 추가 — Trait 이 행동·이탈·처치 반응을 구동한다. `docs/decisions/DR-143-sim-sprint.md`. 페르소나·Trait 값은 그대로다)
> (#183 `sim-gen-v4`·`sim-0.6`: `behavior` 의 구매 의향·이탈 onset·쿠폰 받기 보정, 반복 노출 감쇠(`treatment.repeat_exposure`), 게이트 탈락 이탈의 회복 배율(`churn.gate_recovery_scale_pct`) — `docs/decisions/DR-183-purchase-calibration.md` · `DR-183-repeat-exposure.md`. 상태 형식 `sim-state-v4`. 페르소나·Trait 값은 그대로다)
> (#196 `sim-gen-v5`·`sim-0.7`: Sleeping Dog 직접 경로 — Negative 고객은 노출 순간 이탈 진행에 들어간다(`treatment.negative_effect.onset_at_exposure_pct`), Negative 비율 배율 40 → 100, 반복 노출 상한 60 → 100 — `docs/decisions/DR-196-sleeping-dog-path.md`. 상태 형식·페르소나·Trait 값은 그대로다)
> (#198 `sim-gen-v6`·`sim-0.8`: `behavior.aux_events` 추가 — 부수 이벤트 4종(search·return_visit·review·cs_contact)이 검색·리뷰·CS 문의 성향 Trait 을 처음 쓴다. `docs/decisions/DR-198-aux-events.md`. 상태 형식 `sim-state-v5`. 페르소나·Trait 값은 그대로다)
> (#282 `sim-gen-v7`·`sim-0.9`: GATE 1 봉인 전 T3 처치 반응 계수 재보정 — 방문 22 · 구매 의도 28 · 이탈 보호 52 · 회복 35,000ppm. `docs/decisions/DR-282-t3-recalibration.md`. 상태 형식 그대로. 페르소나·Trait 값은 그대로다)

---

## 0. 한눈에

| | |
|---|---|
| **S2 가 만드는 것** | 가상 고객마다 **페르소나 1개**와 **Hidden Trait 16개**(정수). 시뮬레이터 상태 JSON(`data/hidden/simulator/states/`)에만 저장한다 |
| **S2 가 바꾸지 않는 것** | 이벤트 생성 규칙. S2 당시에는 Trait 이 행동에 연결되지 않아(S4 몫) 이벤트는 판 라벨(`sim-0.1` → `sim-0.2`)만 달랐다. **지금(sim-0.9)은 S4~S6(#143)부터 Trait 이 방문·구매·이탈·처치 반응을 구동한다** — 읽는 곳은 3절 표(`price_sensitivity` 만 읽는 곳이 없다), 기제 요약은 `docs/simulator_generation.md` §9 |
| **재현성** | 같은 seed → 같은 페르소나·Trait. 고객을 추가해도 기존 고객 그대로. profile 무관. Trait 하나의 모수를 바꿔도 다른 Trait 그대로. 정수 연산만 쓴다 — macOS 에서 Python 3.10·3.12·3.14 결과가 같음을 확인했고, Linux 는 PR CI 가 확인한다 |
| **숨김** | 페르소나·Trait 값은 이벤트·공개 API 반환값·출력 루트·오류 메시지 어디에도 나오지 않는다. `tests/test_isolation.py` 가 정적·동적으로 강제한다 |
| **config 결속** | config 를 바꾸면 옛 상태·계보는 **명시 오류로 거부**된다. 조용히 다른 세계가 되지 않는다 |
| **근거의 수준** | 분포족(Beta·LogNormal·Gamma)은 문헌 근거가 있다. **구성비와 모수 값에는 외부 근거가 없다**(data_spec 초안). 그 대신 민감도를 DR 에 남겼다 |

---

## 1. 쉬운 개요

### 1.1 3층 구조

가상 고객은 세 층으로 만든다(`docs/data_spec.html` §3, PRD §17~§21).

```
① Persona        "어떤 부류의 고객인가"            — 6종 중 하나 (S2)
      │  페르소나마다 Trait 분포의 중심이 다르다
      ▼
② Hidden Trait   "그 고객 고유의 성향 수치 16개"     — 쿠폰 민감도, 이탈 성향 … (S2)
      │  행동 규칙이 Trait 을 읽어 확률을 정한다
      ▼
③ 관측 행동       방문·장바구니·구매·쿠폰 사용 이벤트  — 측정 계약 형식 (S1 골격, S4 가 Trait 과 연결)
```

- ①과 ②는 **실제 서비스에서는 절대 알 수 없는 값**이다. 실제 커머스는 고객의 "쿠폰 민감도 0.73"을 모른다. 행동 기록(③)만 남는다.
- 같은 페르소나 안에서도 Trait 은 고객마다 다르다(분포에서 뽑는다). 페르소나를 맞혀도 Trait 을 맞히지는 못한다(4.2절 겹침).

### 1.2 왜 숨기나

이 저장소는 **출제자(시뮬레이터)** 와 **수험생(의사결정 시스템)** 으로 나뉜다(`src/AGENTS.md`).

- 시뮬레이터는 정답을 안다. Trait 이 곧 정답의 재료다. 예를 들어 처치 반응 유형(Positive · Neutral · Negative)은 `marketing_fatigue`, 처치별 민감도 Trait(config `behavior.treatment.arms.*.sensitivity`), `marketing_responsiveness` 로 고객 × 처치 × 앞선 노출 수(#183 반복 노출)에 따라 정해진다(S6, `src/simulator/_internal/treatment.py` `response_type`). S2 당시에는 τ 를 `coupon_sensitivity` · `marketing_fatigue` 식으로 계산할 계획이었으나 그 식은 구현되지 않았다(#225 정정).
- 수험생이 Trait 을 보면 점수는 100점이지만 실력은 0점이다. 그래서 Trait 은 측정 계약(`src/measurement/schema.py` `FORBIDDEN_FIELD_NAMES`)을 통과하지 않고, 이벤트에 실리지 않고, `data/hidden/` 밖으로 나가지 않는다.
- 반대 방향의 누수도 막는다. **AI 성능을 보고 Trait 분포를 고치면 안 된다**(PRD §80 Risk 1). 8절 변경 절차를 따른다.

### 1.3 S2 의 범위 (사용자 확정 U1~U5)

| # | 결정 |
|---|---|
| U1 | **생성·저장만.** `engine.py`·`behavior.py` 는 그대로다. Trait → 행동 연결은 S4, P6 중도 가입 일정은 S3 가 맡는다. S2 에서는 전원 Day 0 에 가입한다 |
| U2 | config 는 `config/simulator_config.yaml`, **내용은 JSON 문법**. 표준 `json` 으로 읽어 의존성 없는 Python 3.10 에서도 돈다. PyYAML 이 있으면 `yaml.safe_load == json.loads` 를 테스트로 대조한다 |
| U3 | 격리 강제는 `tests/test_isolation.py` 에 두 클래스를 더해서 한다(표준 라이브러리만) |
| U4 | `SIMULATOR_VERSION` 을 `sim-0.1` → `sim-0.2` 로 올린다. 라벨만 `sim-0.1` 로 되돌리면 S1 이벤트 골든과 같다는 것을 테스트로 보인다(행동 불변 증명) |
| U5 | Trait 은 SRS SIM-002 의 16종이다. AOV Trait 은 관측 KPI `average_order_value` 와 겹치지 않게 **`base_order_value`** 로 저장한다 |

---

## 2. 페르소나 6종

### 2.1 표

<!-- config:personas -->
| 별칭 | 상태에 저장하는 id | 이름 | ratio_bp | 26,000명 기대 인원 |
|---|---|---|---:|---:|
| P1 | `vip_loyal` | VIP 충성 | 800 | 2,080 |
| P2 | `loyal` | 일반 충성 | 2700 | 7,020 |
| P3 | `price_sensitive` | 가격민감 | 2200 | 5,720 |
| P4 | `explorer` | 탐색형 | 1800 | 4,680 |
| P5 | `churn_progressing` | 이탈진행 | 1500 | 3,900 |
| P6 | `new_customer` | 신규가입 | 1000 | 2,600 |
<!-- /config:personas -->

- **상태에는 id(CFG-001 키)를 저장한다.** `P1` 같은 두 글자는 격리 테스트의 지문 검색에서 우연히 일치하기 쉬워서 쓰지 않는다. 별칭 P1~P6 은 문서용이다.
- `ratio_bp` 는 1/10000 단위다. 합은 정확히 10000 이어야 하고 로더가 검사한다(이슈 완료 조건 "구성비 합 1.0" 을 부동소수 없이 정확히 검사한다).
- **구성비에는 외부 근거가 없다.** data_spec §3.2 초안 값이다(그 원문은 #310 으로 `docs/simulator_generation.md` §1 에 옮겨졌다). 국내 온라인 식료품의 행동 세그먼트 비중은 공개 자료를 찾지 못했다. 근거 대신 민감도 표가 `DR-S2-persona-mix` 「민감도」에 있다.

### 2.2 왜 6종인가 (리뷰 질문 "5종이면 무엇이 안 되나?")

1. **요구사항이다.** SRS SIM-001·PRD §17 이 6종을 MUST 로 정했다. 5종은 요구사항 위반이다.
2. **5종이면 실제로 무언가가 사라진다.** 결합 방식(4.2절)에서 Trait 사이의 상관과 꼬리는 **전부 페르소나 혼합에서만 나온다.** 한 페르소나를 빼면 그 성분이 만들던 꼬리가 없어진다.

| 뺀 페르소나 | 가장 크게 사라지는 것 (해석해, `DR-S2-persona-mix`) |
|---|---|
| P1 VIP | 객단가 꼬리 — P(`base_order_value` > 10만 원) 3.94% → 2.26% |
| P2 일반 충성 | 기준 질량 — 빠지면 모든 꼬리가 부푼다 |
| P3 가격민감 | 쿠폰·가격 동반 민감 — Persuadable 후보 질량 33.8% → 15.8% |
| P4 탐색형 | 장바구니 이탈 꼬리 — P(`cart_abandonment_propensity` > 0.6) 17.3% → 6.6% |
| P5 이탈진행 | Sleeping Dog 후보 — P(`marketing_fatigue` > 0.6) 6.18% → 0.70% |
| P6 신규가입 | Trait 꼬리가 아니라 **시간**(이력 길이). S3 의 중도 가입에서 드러난다 |

배송민감·프로모션피로는 **페르소나가 아니다.** PRD §19 대로 Trait 상위 분위로 표현한다(`shipping_fee_sensitivity > 0.7`, `marketing_fatigue > 0.6`).

### 2.3 배정과 가입

- **배정은 고객별 독립 가중 추첨이다.** `Stream(seed, customer_id, "persona", -1).weighted(ratio_bp…)`, config 배열 순서가 곧 추첨 순서다.
  - 열쇠에 `num_customers`·`profile` 이 없다. 그래서 15명 세계는 16명 세계의 앞 15명과 같다.
  - 실현 구성비는 선언값에서 표본 오차만큼 벗어난다(n=26,000 에서 P2 표준편차 27.5 bp). 구성비 자체의 불확실성(±20% 면 P2 ±540 bp)보다 훨씬 작다. S3 는 층(페르소나 × recency) 안에서 정확한 1:1 로 나누므로 처치·통제 균형에는 영향이 없다.
  - 비중을 바꾸면 누적 경계를 넘는 고객만 페르소나가 바뀌고, 그 고객의 Trait 분위는 그대로다(짝지은 민감도 분석의 전제).
- **가입은 S2 에서 전원 Day 0(`calendar_start`)이었다.** P6 의 Day 1~272 가입은 S3(#77, `sim-gen-v2`·`sim-0.3`)가 구현했다 — config `personas[].signup_day_range`(반열림 구간), `persona.signup_day`, `docs/decisions/DR-S3-p6-signup.md`. 원문 계획은 `docs/simulator_generation.md` §1(#225 정정).

---

## 3. Hidden Trait 16종

| # | 저장 이름 | SRS 이름 | 의미 | 분포족 | 저장 단위(정수) | 읽는 곳 (sim-0.9 · 엔진 별칭) |
|---:|---|---|---|---|---|---|
| 1 | `base_visit_frequency` | 같음 | 기준 방문 빈도(회/주) | Gamma k=4 | 밀리회/주 (`milli_per_week`) — 1.4회/주 = 1400 | 하루 방문 확률 (`visit`, `engine._day_start`) |
| 2 | `base_purchase_probability` | 같음 | 방문당 기준 구매확률 | Beta κ=12 | ppm (0 … 1,000,000) | 방문 세션의 구매 의도 확률 (`purchase`, `engine._intent_ppm`) |
| 3 | `base_order_value` | `average_order_value` | 기준 객단가 | LogNormal σ=0.45 | 원 (`krw`) | 구매 의도 세션의 목표 금액 (`order_value`, `engine._visit`) |
| 4 | `purchase_cycle` | 같음 | 기준 구매 간격 | LogNormal σ=0.45 | 밀리일 (`milli_day`) — 6일 = 6000 | 구매 의도의 주기 배수 (`cycle`, `engine._intent_ppm`) |
| 5 | `price_sensitivity` | 같음 | 가격 민감도 | Beta κ=12 | ppm | **읽는 곳 없음** — 생성·저장만 하고 행동에 쓰지 않는다(엔진 별칭 표 `world._BEHAVIOR_ALIASES` 에 없음). S2 당시 계획한 `price_factor` 는 구현되지 않았다. GATE 1 봉인 뒤라 연결하려면 FREEZE-003 절차가 필요하다 |
| 6 | `coupon_sensitivity` | 같음 | 쿠폰 민감도 | Beta κ=12 | ppm | 노출 때 쿠폰 받기 (`coupon`, `engine._treat`), 쿠폰 최소주문 채우기 (`engine._topped_up`), T2·T3 처치 민감도 (`behavior.treatment.arms.*.sensitivity` → `treatment.response_type`) |
| 7 | `shipping_fee_sensitivity` | 같음 | 배송비 민감도 | Beta κ=12 | ppm | 무료배송 기준 채우기 (`shipping`, `engine._topped_up`), 배송비가 붙은 주문의 장바구니 이탈 가산 (`engine._complete`), T1 처치 민감도. PRD §19 배송민감 = 0.7 초과 |
| 8 | `brand_loyalty` | 같음 | 브랜드·상품 충성 | Beta κ=12 | ppm | 상품 조회 중 과거 구매 상품을 다시 보는 비중 (`loyalty`, `engine._product_view`) |
| 9 | `repurchase_propensity` | 같음 | 구매 1건 뒤 다음 구매로 이어질 고유 성향(R1) | Beta κ=12 | ppm | 관측 중 가입 고객의 생애 첫 구매 뒤 재구매 게이트 (`repurchase`, `engine._repurchase_gate`, #183), T4 처치 민감도. **모수는 잠정값, 근거 없음** |
| 10 | `base_churn_propensity` | 같음 | 이탈 진행 성향 | Beta κ=12 | ppm | 하루 이탈 진입 위험 (`churn`, `engine._day_start`) |
| 11 | `marketing_responsiveness` | 같음 | 마케팅 반응성 | Beta κ=12 | ppm | 처치 Positive 확률의 절반 — 처치별 민감도와 평균 (`responsiveness`, `treatment.response_type`) |
| 12 | `marketing_fatigue` | 같음 | 마케팅 피로 | Beta κ=12 | ppm | 처치 Negative(Sleeping Dog) 확률 (`fatigue`, `treatment.response_type`). PRD §19 프로모션피로 = 0.6 초과 |
| 13 | `search_propensity` | 같음 | 탐색 성향 | Beta κ=12 | ppm | 세션 시작 때 검색 이벤트 (`search`, `engine._search`, #198) |
| 14 | `cart_abandonment_propensity` | 같음 | 장바구니 이탈 성향 | Beta κ=12 | ppm | 탐색 세션의 담기 가중치 (`abandon`, `engine._weights`), 주문 직전 장바구니 이탈 (`engine._complete`) |
| 15 | `cs_contact_propensity` | 같음 | 고객센터 문의 성향 | Beta κ=12 | ppm | 하루 CS 문의 (`cs`, `engine._schedule_cs`, #198) |
| 16 | `review_propensity` | 같음 | 리뷰 작성 성향 | Beta κ=12 | ppm | 구매 뒤 리뷰 (`review`, `engine._schedule_review`, #198) |

- **읽는 곳 열은 sim-0.9 기준이다**(#225 정정). 엔진은 숨은 이름 대신 별칭(괄호 안 첫 이름)으로 읽는다 — `world._BEHAVIOR_ALIASES`, 처치 민감도는 `world.behavior_traits` 가 config 로 고른다. S2 당시 이 열은 data_spec 식(원문은 지금 `docs/simulator_generation.md` §3 · §5)을 가리켰고, 구현은 그 식과 구조가 다르다. 기제 요약은 같은 문서 §9.
- **왜 `base_order_value` 인가.** `average_order_value` 는 관측 가능한 측정 KPI 이름이다(`src/measurement/kpi.py`, PRD §21). 숨은 값이 같은 이름을 쓰면 사람의 읽기와 격리 지문 검사 모두에서 관측값과 섞인다.
- **정수만 저장한다.** 시뮬레이터는 결과에 들어가는 값에 float 을 쓰지 않는다(`DR-S1-rng`). S4 는 [0,1] Trait 을 `Stream.bernoulli(값, 1_000_000)` 로 바로 쓸 수 있다.
- **분포족을 고른 이유.** 고객 간 이질성을 Gamma(빈도)와 Beta(확률)로 두는 것은 NBD·베타-이항·Pareto/NBD·BG/NBD 계열이 60년 동안 써 온 표준 부품이다. **분포족은 근거가 있고, 모수 값은 근거가 없다**(`DR-S2-hidden-trait-dist` 「조사한 것」).
- **Uniform 이 아닌 이유.** Uniform 이면 P(`marketing_fatigue` > 0.6) 이 40% 가 되어 Sleeping Dog 가드레일(8~15%)과 양립할 수 없고, 누가 Persuadable 인지가 페르소나와 무관한 동전 던지기가 된다.

---

## 4. 페르소나 × Trait 모수

### 4.1 모수 표 (config 값 그대로 — 드리프트 가드 대상)

아래 표의 숫자는 **config 의 정수 그대로**다. 문서와 config 가 어긋나면 `tests/test_simulator_persona.py` 가 실패한다. 값을 바꾸려면 config 를 먼저 바꾸고 이 표를 맞춘다(8절).

<!-- config:hidden_traits -->
| Trait | 분포 | 모양 모수 | 단위 | P1 | P2 | P3 | P4 | P5 | P6 |
|---|---|---|---|---:|---:|---:|---:|---:|---:|
| `base_visit_frequency` | gamma | shape_milli 4000 | milli_per_week | 4500 | 2800 | 2000 | 3500 | 1400 | 2200 |
| `base_purchase_probability` | beta | kappa_milli 12000 | ppm | 420000 | 300000 | 180000 | 100000 | 120000 | 200000 |
| `base_order_value` | lognormal | sigma_ppm 450000 | krw | 72000 | 48000 | 34000 | 39000 | 31000 | 36000 |
| `purchase_cycle` | lognormal | sigma_ppm 450000 | milli_day | 6000 | 10000 | 16000 | 21000 | 30000 | 14000 |
| `price_sensitivity` | beta | kappa_milli 12000 | ppm | 200000 | 350000 | 800000 | 500000 | 450000 | 450000 |
| `coupon_sensitivity` | beta | kappa_milli 12000 | ppm | 250000 | 400000 | 850000 | 450000 | 500000 | 600000 |
| `shipping_fee_sensitivity` | beta | kappa_milli 12000 | ppm | 150000 | 400000 | 700000 | 500000 | 450000 | 550000 |
| `brand_loyalty` | beta | kappa_milli 12000 | ppm | 850000 | 700000 | 250000 | 300000 | 300000 | 400000 |
| `repurchase_propensity` | beta | kappa_milli 12000 | ppm | 850000 | 750000 | 600000 | 500000 | 400000 | 550000 |
| `base_churn_propensity` | beta | kappa_milli 12000 | ppm | 40000 | 100000 | 220000 | 280000 | 550000 | 300000 |
| `marketing_responsiveness` | beta | kappa_milli 12000 | ppm | 350000 | 450000 | 750000 | 400000 | 300000 | 650000 |
| `marketing_fatigue` | beta | kappa_milli 12000 | ppm | 300000 | 250000 | 150000 | 300000 | 550000 | 100000 |
| `search_propensity` | beta | kappa_milli 12000 | ppm | 300000 | 350000 | 550000 | 850000 | 250000 | 600000 |
| `cart_abandonment_propensity` | beta | kappa_milli 12000 | ppm | 150000 | 250000 | 450000 | 650000 | 400000 | 400000 |
| `cs_contact_propensity` | beta | kappa_milli 12000 | ppm | 100000 | 100000 | 180000 | 120000 | 220000 | 200000 |
| `review_propensity` | beta | kappa_milli 12000 | ppm | 300000 | 200000 | 150000 | 200000 | 100000 | 250000 |
<!-- /config:hidden_traits -->

**읽는 법.**

| 분포 | 모양 모수 | 페르소나 칸 | 뜻 |
|---|---|---|---|
| `beta` | `kappa_milli 12000` = κ 12 | `mu_ppm` — 420000 = 평균 0.42 | Beta(α = μκ, β = (1−μ)κ). 분산 μ(1−μ)/(κ+1) |
| `lognormal` | `sigma_ppm 450000` = σ 0.45 | `median` — 정수 단위의 중앙값 | X = 중앙값 · e^(σZ), Z ~ N(0,1). 평균 = 중앙값 · e^(σ²/2) |
| `gamma` | `shape_milli 4000` = k 4 | `mean` — 정수 단위의 평균 | Gamma(형상 k, 평균 = 칸 값). 변동계수 1/√k = 0.5 |

- κ 는 Trait 마다 칸이 있다(지금은 전부 12). 표적 민감도 분석을 하려는 칸이지 값을 바꾸려는 칸이 아니다.
- 로더는 수치 엔진이 정확도를 검증한 범위만 받는다: Beta α·β ∈ [0.3, 100], κ ∈ [1, 100], σ ∈ (0, 1], Gamma k ∈ [1, 100], LogNormal 중앙값·Gamma 평균 ∈ [1,000, 10¹²] 정수 단위. 지금 가장 작은 값은 P1 `base_churn_propensity` 의 α = 0.04 × 12 = 0.48, P5 방문 빈도 평균 1,400 이다.
  - 중앙값·평균 하한 1,000 은 정수 1 단위가 척도의 0.1% 이하가 되게 한다(DR 해상도 근거). 그보다 작은 척도는 값이 몇 개 정수로 뭉개지는데도 반올림 띠가 오차를 흡수해 정확도 관문이 잡지 못한다.
  - **퍼짐 하한 100 단위.** 척도 하한만으로는 σ·k 가 작을 때 분포가 몇 개 정수로 뭉개지는 것을 막지 못한다(σ = 1 ppm 이면 전원이 중앙값 한 값인데 관문은 통과한다). 해상도는 척도가 아니라 퍼짐 대비로 정해지므로 LogNormal 은 σ·중앙값, Gamma 는 평균/√k(표준편차)가 100 단위 이상이어야 한다. 정수 1 단위가 표준편차의 1% 이하라 ±3 표준편차 안에 서로 다른 값이 수백 개 남는다. 지금 config 의 최솟값은 LogNormal 2,700(`purchase_cycle` P1 = 0.45 × 6,000), Gamma 700(P5 방문 = 1,400 / 2)이다. Gamma 는 지금 범위(k ≤ 100, 평균 ≥ 1,000)에서 늘 성립하고, 범위를 넓힐 때를 대비한 검사다.
  - **이 범위는 GATE 1 전 조정 공간을 좁힌다.** 예: κ=12 에서 Beta μ 는 0.025 아래로 내릴 수 없다(α ≥ 0.3). S5 가 이탈률을 맞추다 이 벽에 닿으면 정확도 테스트로 새 모양을 먼저 검증하고 범위를 넓힌다.

### 4.2 결합과 겹침 (J2)

- **페르소나를 먼저 뽑고, Trait 마다 그 페르소나의 분포에서 독립으로 한 번씩 뽑는다.** 페르소나 안에서 Trait 사이 상관은 0 이다.
- 그래서 모집단에서 보이는 Trait 상관은 **전부 페르소나 혼합에서 나온다.** 예: corr(coupon, price) = +0.65, corr(coupon, brand_loyalty) = −0.52, corr(fatigue, churn) = +0.38 (해석해, `DR-S2-hidden-trait-dist`).
- **페르소나를 완벽히 맞혀도 Trait 을 맞히지 못한다.** 페르소나가 설명하는 분산 비율 η² 는 `coupon_sensitivity` 0.68, `cs_contact_propensity` 0.19 ~ `brand_loyalty` 0.75 다. 쿠폰 민감도 분산의 32% 는 개인차로 남는다. 페르소나 자체도 관측되지 않는다.
- 페르소나 안 상관(copula)은 근거 없는 모수 120개가 필요해 두지 않았다. S4·S6 의 실현 분포가 필요하다고 보여 주면 다시 연다.

---

## 5. 표집·재현성·저장·config 결속

### 5.1 표집 — 정수 역CDF 매듭표 (`DR-S2-trait-sampling` S-B)

```
페르소나   p = Stream(seed, customer_id, "persona", -1).weighted([ratio_bp …])
Trait t    u = Stream(seed, customer_id, "trait:" + t, -1).next_u64()      # 64비트 한 번, 거부 표집 없음
           i = u >> 52                          # 셀 번호 0 … 4095
           f = u & (2⁵² − 1)                    # 셀 안 위치
           값 = Q[p,t][i] + ((Q[p,t][i+1] − Q[p,t][i]) · f + 2⁵¹) >> 52   # 셀 안 보간 뒤 반올림
```

- **매듭표 Q** 는 (Trait, 페르소나)마다 정수 4097 개다. 안쪽 매듭은 Q[i] = round(F⁻¹(i/4096)), 양끝 매듭은 끝 셀 안 선형 보간의 평균이 실제 조건부 평균과 같게 고른다: Q[0] = max(하한, 2·E[X | X ≤ Q[1]] − Q[1]), Q[4096] = 2·E[X | X ≥ Q[4095]] − Q[4095] (Beta 는 1,000,000 이하로 자른다).
- **매듭표는 로드 시 config 에서 만든다.** config 가 유일한 원천이다 — μ 하나를 바꾸면 표가 자동으로 다시 만들어진다. config 다이제스트로 프로세스 안에 캐시한다. 같은 모양은 Trait 사이에서도 한 번만 푼다(지금 고유 Beta 모양 22개 + 정규 1 + Gamma 1).
- **수치는 정수 고정소수점(2⁶⁴ 척도)이다** (`fixedpoint.py`). ln·exp·lgamma·불완전 감마·불완전 베타(연분수)를 정수로 구현했다. 판·플랫폼마다 달라질 수 있는 libm 을 쓰지 않는다.
- **구현 세부.** 4095 개를 모두 Newton–Halley 로 풀면 시간 예산을 넘긴다. 양 꼬리 64개씩과 가운데 16칸마다(표당 375개)만 정확히 풀고, 그 사이는 분위함수의 1·2차 도함수(Q′ = 1/f, Q″ = −(ln f)′·Q′², 초월함수 없이 유리식)를 쓴 5차 Hermite 로 채운다. 반올림 전 고정소수점 매듭의 오차 |F(x_i) − i/4096| 는 config 모양에서 Beta 4.98×10⁻⁹ · 정규 4.28×10⁻⁹ · Gamma(4) 5.17×10⁻⁹ 가 최대다(부록 A 첫 줄, 관문 10⁻⁶).
- **반올림.** DR 공식은 셀 안 보간값을 내림(`>> 52`)했다. 사용자 결정(2026-10-11)으로 반올림(`+ 2⁵¹`)으로 바꿨다. 내림이면 값이 평균 최대 0.5 단위 아래로 치우친다. 반올림 뒤 뽑힌 정수의 정확한 기댓값과 참 평균의 차이는 Trait 별 최대 0.91 단위(상대 2.3×10⁻⁵ 이하)로, 매듭표 꼬리 처리와 보간에서 오는 크기다(부록 A 정밀도 표).
- **u 에 단조다.** 같은 고객은 모수를 바꿔도 같은 분위에 머문다. μ 를 올리면 같은 고객의 값은 줄지 않는다(테스트로 확인). 페르소나가 바뀐 고객도 Trait 분위는 그대로다.
- **α < 1 인 칸**은 P1 `base_churn_propensity`(α=0.48) 하나다. P1 안에서 **0.330%** 가 0 ppm 으로 저장된다(매듭표에서 정확히 계산한 값, 참조 P(X < 0.5 ppm) = 0.341%, DR 의 0.34% 와 같은 크기). 분포 그대로가 맞으므로 1 로 올려 잡지 않는다. S4·S5 가 이 값을 `bernoulli(0, …)` 로 쓰면 그 고객(26,000명 중 약 7명)은 그 사건이 결정적으로 일어나지 않는다.

### 5.2 재현성

| 성질 | 왜 성립하나 | 테스트 |
|---|---|---|
| 같은 seed → 같은 페르소나·Trait | 난수가 sha256 카운터(`rng.py`)이고 매듭표가 정수 연산이다 | `GENERATION_GOLDEN`(seed 42 · 50명 다이제스트). CI 가 Linux 의 Python 3.10 · 3.12 에서 돌린다(`.github/workflows/python-compat.yml` · `isolation.yml` · `tests-with-deps.yml`). 3 판(3.10 · 3.12 · 3.14) × `PYTHONHASHSEED` 는 S2 당시 macOS 수동 확인이고 자동 시험이 아니다(#225 정정) |
| 고객을 추가해도 기존 고객 불변 | 열쇠에 `num_customers` 가 없다 | 15명 = 16명의 앞 15명 |
| profile 무관 | 열쇠에 profile 이 없다 | 프로파일 6개(`profiles.py` `_AXES`) 중 5개(`smoke` 기준, `short` · `reference` · `long` · `rolling`)의 모집단이 같다(`test_profile_does_not_change_the_population`). `small` 은 이 대조에 없고 가입일 대조(`test_signup_day_does_not_depend_on_profile_or_population_size`)에만 있다(#225 정정) |
| Trait 하나의 모수를 바꿔도 다른 Trait 불변 | Trait 마다 난수 용도(`trait:<name>`)가 따로다 | κ 를 바꾼 Trait 만 값이 바뀐다 |
| 행동 스트림과 겹치지 않음 | 생성(페르소나·Trait·가입일)은 day = −1, 처치 반응 유형은 day = −2, 생애 첫 구매 뒤 재구매 게이트(#183)는 day = −3, 행동은 day ≥ 0(`rng.GENERATION_DAY` · `RESPONSE_DAY` · `REPURCHASE_DAY`). 열쇠 형식이 같아 `RNG_SCHEME = sim-rng-v1` 그대로 | S2 당시: 라벨만 되돌리면 S1 이벤트 골든과 같았다(지금 판에서는 건너뛴다 — 5.5절) |

### 5.3 저장

상태 JSON 의 고객 항목에 두 필드가 생긴다. 상태 파일은 `data/hidden/simulator/states/` 아래에만 있다(구조 예시이며 값은 자리표시자다). 아래 `config_version` 은 지금 판의 예다 — 고객 항목에는 S2 뒤 `signup_ms` · `gate_churning` · `pending_reviews` 등이 더해졌고, 전체 키는 `world._CUSTOMER_KEYS` 가 정본이다(#225 정정).

```json
{
  "generation": {"config_version": "sim-gen-v7", "config_digest": "<생성 부분 sha256>"},
  "customers": [
    {
      "customer_id": "C00000001",
      "persona": "<페르소나 id>",
      "hidden_traits": {"base_order_value": "<정수 원>", "coupon_sensitivity": "<정수 ppm>", "…": "…"},
      "…": "S1 필드(cart · session · rfm · assignments …)"
    }
  ]
}
```

- 상태를 읽을 때(`decode`) 검사하는 것: 페르소나가 config 에 있는 id 인가, Trait 이름 집합이 config 와 정확히 같은가, 값이 정수(bool 제외)이고 **그 페르소나 매듭표의 [Q[0], Q[4096]] 안**인가. Trait 을 다시 생성하지 않는다 — `advance` 마다 도는 검사라서다.
- **범위 안의 위조는 계보가 잡는다.** 이어받을 계보의 첫 상태는 같은 seed 로 새로 만든 세계의 다이제스트여야 한다.
- **공개 오류 메시지 정책 — 이름도 값도 싣지 않는다.** 공개 예외(`StateFormatError`·`SimulatorError` 등) 메시지에는 숨은 필드의 이름(`persona`·`hidden_traits`·Trait 16종, 그리고 S2 뒤 더해진 `gate_churning`(#183 재구매 게이트 탈락 표시) · `pending_reviews`(#198 리뷰 대기) — `world._HIDDEN_KEYS`), 페르소나 id, Trait 값을 싣지 않는다. 위치는 고객 순번과 Trait 번호(3절 `#`)로 가리킨다(예: `customers[0]: Trait #1 값이 그 페르소나가 낼 수 있는 범위 밖이다`). config 오류의 자세한 사유(키·모수·페르소나 id)는 원인 예외(`__cause__`)에만 둔다. `tests/test_isolation.py` `TestHiddenValuesStayHidden` 이 대표 오류 경로(탐침 `_PROBE` 의 `attempt` — 공개 호출 인자 오류 · 위조 상태 · config 위반 · config 변경 · 실험 설정 파일)의 메시지를 같은 지문으로 검사한다. 경로 목록과 수는 그 시험이 정본이다(#225 정정 — S2 당시 15개였고 그 뒤 늘었다).
  - **원인 예외는 예외다.** `__cause__` 의 config 오류 문구에는 Trait 이름·페르소나 id·모수 값이 들어가고, 호출자가 트레이스백을 로그로 남기면 함께 찍힌다. S2 당시에는 이 경로를 막을지(`raise … from None` + 숨김 영역 기록)를 시스템 팀 읽기 경계에 대한 리드 결정 뒤로 미뤘다. 그 경계는 지금 정해져 있다(`docs/team_boundaries.json` `teams.sys.must_not_read`, 리드 결정 #163). 남은 것은 그 경계에 비춰 `__cause__` 를 막을지의 결정뿐이고, 아직 정하지 않았다(7절, #225 정정).
- `hidden_traits.parquet` 표 산출물(data_spec §15.1)은 **만들지 않는다.** S2 당시에는 읽는 쪽이 생기는 S6·S8 이 상태에서 유도하기로 했다. **미처리** — S6(#143)은 parquet 을 만들지 않았고 지금 코드에 생성처가 없다. 필요해지면 상태에서 유도한다(#225 정정).
- 크기: 26,000명 상태 파일이 6.47 MB → 19.18 MB 로 는다(고객당 +489 B, 부록 B — S2 당시 `sim-state-v2` 측정, 지금 판에서 다시 재지 않았다).

### 5.4 config 결속

```
config_digest = sha256(정준 JSON {config_version, personas, hidden_traits, behavior, catalog})
                # 생성 부분만(genconfig.GENERATION_KEYS). notes·guardrails·churn 은 뺀다. S2 당시는 앞 셋이었다
상태 최상위   generation = {config_version, config_digest}
world_id      = "W-" + sha256(["sim-world-v2", seed, n, profile, start_ms, config_digest])[:16]
초기 다이제스트 캐시 열쇠 = (seed, n, profile, config_digest)
```

| 상황 | 어디서 걸리나 | 공개 예외 |
|---|---|---|
| config 를 읽을 수 없거나 계약 위반(정수 자릿수 한계 등 파서 한계 포함) — `init` | 로더 | `SimulatorError`("생성 설정 config/simulator_config.yaml 을 쓸 수 없다 … 원인 예외(__cause__)") |
| 같은 경우 — `load_state` | 상태 검증 | `StateFormatError` |
| 상태의 `generation` 이 현재 config 와 다르다 | `decode` | `StateFormatError`("상태 … 의 판을 읽지 않는다: generation 이 다르다 — 이 상태를 만든 생성 config 와 현재 config 가 다르다 (기대 sim-gen-v7·5a2301b07b16, 발견 …) — 지금 고른 생성 설정은 … 이다. 이 상태를 만든 설정 파일을 다시 지정한다 …", 판 이름이 같아도 다이제스트 앞 12자로 구분된다) |
| 실행 중인 세계의 계보가 다른 config 에서 나왔다 — `advance`·`events` | 계보 검증 | `OutputRootError`("생성 설정이 이 계보를 만든 설정과 다르다") |
| 계보가 아직 없는 세계에서 config 가 바뀌었다 — `advance`·`restore` | 상태 재적재 | `SimulatorError`("활성 세계를 만든 생성 설정이 지금 설정과 다르다") |

- **계약: 활성 세계가 있는 동안 config 는 바뀌지 않는다**(`genconfig.active()` docstring). S2 당시 계약은 "프로세스 수명 동안 불변"이었다. #183 이 실험 config(API `config_path` · CLI `--config`, `docs/decisions/DR-183-experiment-config.md`)를 더해, 지금은 `genconfig.switch` 를 부르는 `api.init` · `api.load_state` 만 config 를 바꾸고 세계와 함께 바꾼다. 기본 경로는 캐시하고 실험 파일에서 돌아올 때만 다시 읽으며, 실험 파일은 고를 때마다 다시 읽는다. 판 고정(`CONFIG_PINS`)은 기본 경로 파일에만 걸린다(#225 정정). 위 마지막 두 줄은 이 계약이 깨질 때(테스트가 캐시를 바꿔 끼울 때)만 닿는 방어선이다.

- 로더가 거부하는 것: 소수·NaN·Infinity, 4300자리를 넘는 정수 같은 파서 한계, 중복 키, 모르는·빠진 키, `ratio_bp` 합 ≠ 10000, 페르소나 6종 미만, id·별칭 중복, μ ∉ (0, 1,000,000), 검증 범위 밖 모수(4.1절), 단위와 분포족 불일치, `signup_day_range` 위반(두 정수 [from, until) 가 아니거나 범위 밖 — S3), `behavior` · `catalog` · `guardrails` · `churn` 이 객체가 아님, `behavior` · `catalog` · `guardrails` 블록 위반(`params.Params` 검증 — S4~S6 이후), `config_version` 형식 위반, `notes` 가 비지 않은 문자열의 배열이 아님(`genconfig.parse`).
- **판 관리.** 생성 부분을 바꾸면 `config_version` 을 올리고 `tests/test_simulator_persona.py` 의 `CONFIG_PINS` 에 새 다이제스트를 더한다. 내용만 바꾸고 판을 올리지 않으면 테스트가 실패한다. `notes` · `guardrails` · `churn` 은 다이제스트에 들어가지 않는다.
- 다이제스트를 생성 부분으로 한정한 이유: 뒤 태스크가 CFG-001 의 `simulation`·`churn`·`experiment` 블록을 더해도 S2 생성 결과는 같다. S2 당시 로더는 모르는 최상위 키를 거부해 "그 블록을 더하는 태스크가 로더를 함께 고친다"고 적었다. **처리됨** — S4~S6(#143)이 `behavior` · `catalog` 를 생성 부분으로 더하며 로더와 `GENERATION_KEYS` 를 고쳤고, 결과를 바꾸지 않는 `guardrails`(검사 범위) · `churn`(측정 계층이 읽는 이탈 정의)은 선택 블록으로 받되 다이제스트에서 뺀다(`genconfig._OPTIONAL_TOP`). 모르는 최상위 키는 여전히 거부한다(#225 정정).

### 5.5 판 상향과 행동 불변

| 상수 | S1 | S2 | 이유 |
|---|---|---|---|
| `FORMAT_VERSION` | sim-state-v1 | **sim-state-v2** | 최상위 `generation`, 고객 `persona` 추가. `hidden_traits` 의 의미가 바뀐다 |
| `SIMULATOR_VERSION` | sim-0.1 | **sim-0.2** | 생성 결과가 바뀐다. 이벤트에 라벨이 실려 이벤트 골든도 바뀐다 |
| `WORLD_ID_SCHEME` | sim-world-v1 | **sim-world-v2** | 열쇠에 config 다이제스트 추가 |
| `RNG_SCHEME` | sim-rng-v1 | 그대로 | 열쇠 형식이 같다. 새 용도는 새 스트림일 뿐이다 |

`tests/test_simulator_reproducibility.py` 의 `BEHAVIOR_BASELINE = {"sim-0.2": "sim-0.1"}` 이 행동 불변을 증명한다: sim-0.2 이벤트의 `simulator_version` 만 `sim-0.1` 로 바꾸면 S1 골든(`fdfbc1e4…`, 716건)과 같다. S2 당시에는 "S4 에서 이 항목을 지운다"였으나 지우지 않고 기록으로 남겼다 — 행동을 바꾼 판(`sim-0.3` 이후, 지금 `sim-0.9`)은 `BEHAVIOR_BASELINE` 에 없어 `TestBehaviorUnchangedSinceBaseline` 이 건너뛴다(#225 정정).

---

## 6. 후속 태스크 인계

> S2 당시 뒤 태스크에 넘긴 일이다. **처리됨** 표시가 지금(sim-0.9 · GATE 1 봉인 뒤) 상태와 처리 위치다(#225 정정).

### S3 (#77) — 규모·배정

- **P6 가입 일정.** data_spec §3.2(원문은 지금 `docs/simulator_generation.md` §1)의 P6 Day 1~272 균등 가입은 S3 몫이다. 이벤트가 바뀌므로 `SIMULATOR_VERSION` 을 올리고 골든을 새로 고정한다. **처리됨** — S3(#77)가 `signup_day_range` 로 구현하고 `sim-gen-v2` · `sim-0.3` 으로 올렸다(`DR-S3-p6-signup`). Trait 열쇠에 가입일이 없으므로 가입일을 바꿔도 Trait 은 그대로다.
- 층 = 페르소나(6) × recency(4). 페르소나 배정이 고객별 독립이라 실현 구성비가 ±수십 bp 흔들린다. 층 안 1:1 분할이면 영향이 없다.

### S4 (#78) — 행동 규칙

- **Trait → 행동 연결.** S2 당시 3절 "읽을 태스크" 열은 data_spec 식(원문은 지금 `docs/simulator_generation.md` §3)을 가리켰다. **처리됨** — S4~S6(#143)부터 Trait 이 행동을 구동한다. 구현은 원문 식과 구조가 다르고, 지금 읽는 곳은 3절 표, 기제 요약은 `docs/simulator_generation.md` §9 다. [0,1] Trait 은 `bernoulli(값, 1_000_000)` 처럼 ppm 확률로 쓴다.
- **S2 당시 소비처가 없던 Trait 3종(지금은 셋 다 소비처가 있다)** — `brand_loyalty`, `marketing_responsiveness`(S6 와 함께), `repurchase_propensity`. 당시 지시는 "쓸 곳을 정하거나 '쓰지 않는다'고 DR 에 적는다. 그러지 않으면 GATE 1 에 죽은 값으로 봉인된다"였다. 현재 소비처:
  - `brand_loyalty` — 재주문 비중(엔진 별칭 `loyalty`, `DR-143-sim-sprint`).
  - `marketing_responsiveness` — 처치 반응 민감도의 절반(별칭 `responsiveness`, `treatment.py`).
  - `repurchase_propensity` — T4 처치 민감도(`behavior.treatment.arms.T4.sensitivity`), #183 부터 관측 중 가입 고객의 첫 구매 뒤 재구매 게이트(`DR-183-purchase-calibration`).
- **반대로 S2 당시 소비처를 예정한 `price_sensitivity`(`price_factor`)는 구현되지 않아 지금 읽는 곳이 없다.** 생성·저장만 되고 행동에 쓰이지 않은 채 GATE 1 에 봉인됐다(`HIDDEN_TRAIT_RULE_v1`, `config/gate1_lock.yaml`). 봉인 뒤라 연결하려면 FREEZE-003 절차(8절 2.)가 필요하다(#225 기록).
- **`repurchase_propensity` × `base_churn_propensity` 이중 계산.** 둘 다 그대로 쓰면 이탈을 두 번 센다(Pareto/NBD 는 시간 기반, BG/NBD 는 거래 기반 — 문헌은 둘 중 하나를 고른다). 합성 규칙이나 한쪽만 쓰는 이유를 S4 DR 에 적는다.
  - #183: 재구매 게이트는 생애 첫 구매라는 사건에 한 번만 걸리고, 그 뒤 이탈은 `base_churn_propensity` 의 시간 기반 hazard 만 쓴다 — 같은 이탈을 두 번 세지 않는다(`DR-183-purchase-calibration`).
- 실현 구매 빈도·객단가를 국내 자릿수(컬리 이용자 월 2.5회, 44,800원 — 오픈서베이 2023)와 다시 대조한다. 생성 모수만으로는 월 2.53회(상한)·45,889원이다. **처리됨** — #183 F4 가 월 구매 빈도의 측정 정의를 활성 고객 기준으로 바로잡고 행동 계수를 보정했다(Trait 평균은 그대로, `DR-183-purchase-calibration`). GATE 1 판정 기준과 공식 실측은 `DR-208-gate1-acceptance-criteria`.
- `BEHAVIOR_BASELINE` 항목을 지운다(행동이 바뀌므로). **처리됨(다르게)** — 지우지 않고 기록으로 남겼고, 행동을 바꾼 판은 항목이 없어 검사가 건너뛴다(5.5절).

### S5 (#79) — 이탈

- `base_churn_propensity` 가 감쇠 진입과 λ 를 정한다(S2 당시 계획 — 원문 `docs/simulator_generation.md` §3 ① · §4, 구현 아님). 생성 이탈률 15~25%(SIM-005)가 이 분포와 P5 비중(1500 bp)에 걸린다. 범위를 벗어나면 GATE 1 전에 이 분포·비중을 다시 연다 — 근거는 가드레일뿐이다.
- **처리됨** — 지금은 하루 이탈 진입 위험이 이 Trait 에 비례하고(`behavior.churn.onset_hazard_scale_ppm`, `engine._day_start`), 이탈 진행 중에는 참여도가 감쇠했다가 회복 hazard 로 돌아온다(기제 요약 `docs/simulator_generation.md` §9). Trait 분포·구성비는 다시 열지 않았고(부록 A 머리), 이탈률은 행동 계수로 맞췄다(`DR-183-purchase-calibration`, 이탈률 모집단 `DR-194-population`, 실측 `DR-196-sleeping-dog-path`). GATE 1 판정은 `DR-208-gate1-acceptance-criteria`.

### S6 (#80) — 처치 반응

- **Sleeping Dog 상한 신호(S2 당시 분석).** data_spec τ 식(원문 `docs/simulator_generation.md` §5 — 구현 아님)에서 τ < 0 이려면 `marketing_fatigue > 0.6` 이어야 한다. 그 질량이 **6.18%(해석해) · 6.13%(n=26,000 표본)** 로 가드레일 하한 8% 보다 낮다. 실제 Sleeping Dog 는 Y(0)=1 까지 요구해 더 작다.
  - S2 에서 고치지 않은 이유: 가드레일은 Eligible 모집단의 실현값에 대한 것이고, 손잡이가 여럿이다(P5 fatigue μ, κ, 임계 0.6, P5 비중). data_spec 이 지목한 `τ_base` 는 양 성분 계수라 이 상한을 올리지 못한다.
  - 가장 민감한 손잡이는 fatigue μ 다(±20% 에 2.16~11.92%). 조정이 필요하면 GATE 1 전에 `DR-S2-hidden-trait-dist`·`DR-S2-persona-mix` 를 번복하고 **근거로 가드레일만 적는다.**
  - **처리됨** — τ 식은 구현되지 않았다. S6(#143)은 처치 반응을 반응 유형 추첨(`treatment.response_type`)으로 구현했고, Sleeping Dog 부족은 #196 이 Negative 확률 배율을 상한(Negative 확률 = 피로 Trait)으로 올리고 Negative 고객이 노출 순간 이탈 진행에 들어가는 경로를 열어 풀었다(`DR-196-sleeping-dog-path`). Trait 분포(config `hidden_traits`)는 다시 열지 않았다(부록 A 머리). 기제 요약 `docs/simulator_generation.md` §9.
- Persuadable 후보 질량 P(coupon > 0.6, fatigue ≤ 0.6) = 33.81%(해석해) · 33.72%(표본). 4분면 목표 Persuadables 는 **11~21%** 다(2026-10-22 교정, 사용자 확정 — 결정 원문은 `docs/simulator_generation.md` §7.3(원문 data_grounding §3 머리, #338 로 옮김). PRD 원문 20~30% 에서 내림. 근거: `docs/decisions/DR-143-sim-sprint.md`).
- `hidden_traits.parquet`(data_spec §15.1)가 필요하면 상태 JSON 에서 유도하는 파생물로 만든다(원천을 둘로 만들지 않는다). **미처리** — S6 은 parquet 을 만들지 않았다(5.3절).

### S7 (#81) — GATE 1

- 봉인 대상: `CUSTOMER_PERSONA_v1`(구성비·배정) · `HIDDEN_TRAIT_RULE_v1`(분포족·모수·결합·표집). 봉인 시점의 `config_version`·다이제스트·`simulator_commit` 을 기록한다. **처리됨** — #163 이 GATE 1 을 부분 봉인했고 두 항목 모두 LOCKED 다(`config/gate1_lock.yaml` — config 파일 해시와 `simulator_commit` 기록).

---

## 7. 알려진 한계

- **구성비·모수에 외부 근거가 없다.** 분포족만 문헌 근거가 있다. 국내 온라인 식품 커머스의 고객 단위 이질성 추정치가 공개되면 해소된다.
- **정밀도는 두 가지로 나눠 잰다**(`tests/test_simulator_trait_distribution.py`, 사용자 결정 2026-10-11 — 단위는 그대로 둔다).
  - **(a) 매듭표 오차 — 저장 단위 양자화를 뺀다. 관문이다.** 매듭값 |F(Q[i]) − i/K| ≤ 10⁻⁶(±0.5 단위 반올림 띠를 뺀 초과분), 정수 매듭 사이 연속 보간값 y 에 대해 sup dist(u, [F(y−0.5), F(y+0.5)]) ≤ 10⁻⁴. 실측 최대는 2.75×10⁻⁹ · 4.05×10⁻⁵ 다.
  - **(b) 저장 단위 해상도 포함 오차 — 관문이 아니라 회귀 상한이다.** 실제로 뽑히는 정수 v 로 sup dist(u, [F(v−0.5), F(v+0.5)]) 를 잰다. 매듭 반올림(±0.5)과 추첨 반올림(±0.5)이 겹쳐, 단위가 거친 Trait 은 원리상 10⁻⁴ 를 보장할 수 없다. 실측은 `base_visit_frequency`(밀리회)·P1 `base_churn_propensity`(0 근처 ppm) 1.22×10⁻⁴(= 셀 절반 0.5/4096), `purchase_cycle`(밀리일) 6.1×10⁻⁵, 나머지 4.05×10⁻⁵ 이하다. Trait 별 실측에 20% 여유를 둔 값을 `RESOLUTION_CEILINGS` 로 고정했다. 셀 폭이 16 단위 이하인 셀(양자화가 큰 곳)은 정수 수준마다 정확히 계산하고, 넓은 셀은 표본점으로 잰다.
  - DR 문구 "F(v ± 0.5 단위)로 감싼다"는 (a)·(b) 를 구분하지 않았다. 정수 매듭 + 정수 추첨 구조에서 ±0.5 띠의 10⁻⁴ 는 (b) 에서 원리상 달성할 수 없어 이렇게 나눴다. DR 보완 절에 기록할 항목이다.
- **꼬리 절단.** 매듭표 최댓값 위의 질량은 Trait 당 약 3.3×10⁻⁵ 다(n=26,000 에서 기대 0.86명).
- **격리 검사의 원리상 한계 — 이름 없이 숫자만 새는 누수는 잡지 못한다.** `tests/test_isolation.py` 는 Trait 사전 JSON, 페르소나 id(식별자 경계 — 따옴표 없이 `seg-<id>-v1`·`C00000001,<id>`·`segment=<id>` 로 붙어도 잡는다), Trait 이름과 생성 라벨을 출력 루트의 파일 내용·경로 이름, Sink 실행 기록, 공개 반환값, 대표 오류 메시지, 검사 프로세스의 stdout·stderr 에서 찾는다. stdout·stderr 를 UTF-8 로 읽을 수 없으면(대체 문자·NUL — 예: UTF-16 으로 쓴 id) 검사하지 못하므로 실패로 본다. 출력 루트의 파일은 최상위까지 모두 파싱되는 `.json`·풀리는 `.gz` 여야 한다. 그러나 `session_duration = 812345` 처럼 **Trait 값 하나가 이름 없이 숫자로만** 실리면 잡지 못한다. Trait 값은 평범한 정수라 이벤트의 수량·시간·금액과 구분할 수 없고, 값을 지문으로 쓰면 우연 일치로 거짓 실패가 난다. S4 이후에는 Trait 에서 관측값을 정당하게 만들기 시작해 구분이 더 어려워진다. 이 경로는 코드 리뷰가 맡는다(후속 이슈 후보: 고객별 값 일치 건수 상한 같은 통계적 검사).
- **격리 검사가 보지 않는 것.** 대문자·base64·순번·경계 없는 연결(`segmentvip_loyal`) 같은 부호화 누수, 출력 루트 밖 경로, 피검 코드가 탐침의 자기 보고를 위조하는 경우는 범위 밖이다(우발 누수 방어용 장치다). **페르소나 별칭(`P1`~`P6`)은 지문에 넣지 않는다**(사용자 결정 2026-10-11). 측정 코드의 정당한 문자열(`src/measurement/publish.py` 가 게시하는 분모 정의 `(P1)`, 지표 배지 `[P1]`, `economics.py` doctest 의 상품 id `"P1"`)과 겹쳐 거짓 실패 위험이 있기 때문이다. 상태에는 별칭이 아니라 id 를 저장하므로(2.1절) 별칭이 새는 경로는 config 를 읽어 바꿔 쓰는 코드뿐이고, 그 경로는 코드 리뷰가 맡는다.
- **원인 예외(`__cause__`)의 config 상세.** 공개 메시지는 고정 문구지만 `__cause__` 에는 Trait 이름·페르소나 id·모수 값이 남아 트레이스백 로그에 찍힐 수 있다. 시스템 팀 읽기 경계는 정해져 있다(`docs/team_boundaries.json` `teams.sys.must_not_read`, 리드 결정 #163). 그 경계에 비춰 `__cause__` 를 막을지는 아직 정하지 않았다 — 지금은 사용자 결정으로 그대로 둔다(#225 정정).
- **성능.** 26,000명 상태가 6.47 MB → 19.18 MB 로 커졌고 `encode`·`decode` 가 약 2.5~3배다(부록 B — S2 당시 측정). `advance` 1회에 약 +0.17 s(3.12) 가 붙어, S3 에서 365회 일 단위로 부르면 약 +60 s 다. S3 가 `advance` 안의 상태 재검증(`_Identity`)을 상태 적재 시점으로만 한정할지 검토한다. **검토 완료(유지)** — 안전 검사를 빼는 결정이라 줄이지 않고, S4 뒤 실측으로 다시 판단하기로 했다(`DR-S3-sample-size` 「구현 전 실측」, 사용자 결정 P2).

---

## 8. 변경 절차

1. **GATE 1 전.** 구성비·모수를 바꿀 수 있다. 근거는 **가드레일(생성 이탈률 15~25%, ATE 3~6%p, 쿠폰 사용률 5~20% — 분모: 쿠폰 처치군(T2·T3) 전체 중 유효기간 안 사용(2026-10-22 교정, 결정 원문 `docs/simulator_generation.md` §7.3 — 원문 data_grounding §3 머리, #338 로 옮김), Sleeping Dog 8~15%)과 외부 자료뿐**이다.
   1. 해당 DR 을 번복하거나 새 DR 을 쓴다(`docs/DECISION_RECORDS.md`).
   2. `config/simulator_config.yaml` 을 고치고 `config_version` 을 올린다.
   3. `tests/test_simulator_persona.py` 의 `CONFIG_PINS` 에 새 다이제스트를 **줄로 더한다. 기존 줄의 값은 고치지 않는다** — 같은 판 이름의 해시를 바꿔 쓰면 테스트가 통과해 버린다. 리뷰에서 `CONFIG_PINS` 기존 줄 diff 가 0 인지 확인한다. 예외는 main 에 한 번도 나가지 않은 판(같은 PR 안에서 다시 보정)뿐이고, 그때는 덮어쓴 사실·이전 다이제스트를 DR 에 남긴다(#183 `sim-gen-v4` — DR-183-purchase-calibration, #198 `sim-gen-v6` — DR-198-aux-events).
   4. 이 문서 4.1절 표를 config 에 맞춘다(테스트가 대조한다). 부록을 `python -m tests.test_simulator_trait_distribution report` 로 다시 만든다.
   5. 정확도 테스트(`tests/test_simulator_trait_distribution.py`)가 새 모양에서 통과하는지 본다. 로더의 검증 범위를 넓혀야 하면 정확도부터 확인한다. 관문 (b) 의 `RESOLUTION_CEILINGS` 는 `report` 로 다시 재서 고친다.
   6. 생성 골든(`GENERATION_GOLDEN`)과 상태 골든을 새로 고정한다. 옛 상태·계보는 거부된다 — 새로 생성한다.
2. **GATE 1 후.** **AI 성능을 이유로 바꾸지 않는다**(SRS FREEZE-002). 설계 결함이면 Issue 기록 → 수정 → `simulator_version` 상향 → Baseline 부터 전 전략 재실행(FREEZE-003).
3. **AUC·Qini·Incremental Profit 이야기가 나오면 멈추고 보고한다.** "성능이 낮으니 쿠폰 민감도 분포를 넓히자" 같은 제안을 하지 않는다. 이 문서의 어떤 값도 AI 성능 지표를 근거로 정하지 않았다.

---

## 부록 A. 증거 — `python -m tests.test_simulator_trait_distribution report`

> **`sim-gen-v7` 까지 유효하다.** 아래 출력은 `sim-gen-v1` 에서 만들었지만 Trait 생성 입력이 그 뒤 판에서 바뀌지 않았다 — `personas` 의 id·별칭·구성비·순서와 `hidden_traits` 전체가 v1 과 같고(v2 가 더한 `signup_day_range` 는 가입일만 정하고 Trait 열쇠에 들지 않는다), 표집 코드 `traits.py` · `fixedpoint.py` 도 v1 이후 그대로다. 생성 부분에서는 v3~v7 이 `behavior` · `catalog` 만 바꿨다(다이제스트 밖의 `guardrails` · `churn` 도 그 사이 더해졌다 — config `notes`, `CONFIG_PINS` 주석). 다이제스트가 다른 것은 그 블록이 생성 부분에 들어서다. 시험 근거: seed 42 · 50명의 페르소나·Trait 다이제스트 `GENERATION_GOLDEN`(`tests/test_simulator_reproducibility.py`)은 `sim-gen-v1` 에서 고정된 뒤 바뀌지 않았고 지금 config 로 통과한다(#225 확인).

아래는 Python 3.12 출력이다. 첫 두 줄(Python 판·매듭표 생성 시간)을 빼면 macOS 의 3.10 · 3.12 · 3.14 출력이 바이트 단위로 같다. 표본은 seed 20261011 · 26,000명이고, 검정 기준은 구성비 카이제곱(자유도 5, α=0.001), (페르소나, Trait)별 KS(α=0.001/96, Bonferroni), 평균·분산 4 SE 다. 꼬리 질량 해석해는 `DR-S2-*` 의 값과 같다.

```text
Python 3.12.13 · config sim-gen-v1 · digest e150e434d1abef461b9491f1e70f0902f83c4ef999d108a04e0e85bd79c19ccc
매듭표 생성(3.12) 0.201s (K=4096, 고유 표 40개)
반올림 전 매듭 오차 최대: beta 4.98e-09 · lognormal(정규 표) 4.28e-09 · gamma 5.17e-09 (관문 1e-06)
```

### 정밀도 — (a) 매듭표(양자화 제외, 관문) · (b) 저장 단위 해상도 포함(회귀 상한) · 평균 편향

| Trait | 단위 | (a) 매듭 최대 | (a) 보간 sup 최대 | (b) 해상도 포함 sup 최대 (페르소나) | (b) 고정 상한 | 평균 편향 최대 (단위 · 상대) |
|---|---|---:|---:|---|---:|---|
| `base_visit_frequency` | milli_per_week | 0.00e+00 | 3.66e-05 | 1.22e-04 (explorer) | 1.5e-04 | +0.021 · +4.7e-06 |
| `base_purchase_probability` | ppm | 0.00e+00 | 3.24e-05 | 3.24e-05 (explorer) | 3.9e-05 | +0.828 · +8.3e-06 |
| `base_order_value` | krw | 0.00e+00 | 4.05e-05 | 4.05e-05 (explorer) | 4.9e-05 | +0.778 · +9.8e-06 |
| `purchase_cycle` | milli_day | 0.00e+00 | 4.05e-05 | 6.10e-05 (vip_loyal) | 7.4e-05 | +0.325 · +9.8e-06 |
| `price_sensitivity` | ppm | 2.00e-09 | 3.13e-05 | 3.13e-05 (vip_loyal) | 3.8e-05 | -0.659 · -8.2e-07 |
| `coupon_sensitivity` | ppm | 2.75e-09 | 3.19e-05 | 3.19e-05 (price_sensitive) | 3.9e-05 | -0.750 · -8.8e-07 |
| `shipping_fee_sensitivity` | ppm | 2.75e-09 | 3.19e-05 | 3.19e-05 (vip_loyal) | 3.9e-05 | +0.750 · +5.0e-06 |
| `brand_loyalty` | ppm | 2.75e-09 | 3.19e-05 | 3.19e-05 (vip_loyal) | 3.9e-05 | -0.750 · -8.8e-07 |
| `repurchase_propensity` | ppm | 2.75e-09 | 3.19e-05 | 3.19e-05 (vip_loyal) | 3.9e-05 | -0.750 · -8.8e-07 |
| `base_churn_propensity` | ppm | 2.00e-09 | 3.33e-05 | 1.22e-04 (vip_loyal) | 1.5e-04 | +0.912 · +2.3e-05 |
| `marketing_responsiveness` | ppm | 2.00e-09 | 3.08e-05 | 3.08e-05 (price_sensitive) | 3.7e-05 | -0.561 · -7.5e-07 |
| `marketing_fatigue` | ppm | 2.75e-09 | 3.24e-05 | 3.24e-05 (new_customer) | 3.9e-05 | +0.828 · +8.3e-06 |
| `search_propensity` | ppm | 2.75e-09 | 3.19e-05 | 3.19e-05 (explorer) | 3.9e-05 | -0.750 · -8.8e-07 |
| `cart_abandonment_propensity` | ppm | 2.75e-09 | 3.19e-05 | 3.19e-05 (vip_loyal) | 3.9e-05 | +0.750 · +5.0e-06 |
| `cs_contact_propensity` | ppm | 0.00e+00 | 3.24e-05 | 3.24e-05 (vip_loyal) | 3.9e-05 | +0.828 · +8.3e-06 |
| `review_propensity` | ppm | 2.75e-09 | 3.24e-05 | 3.24e-05 (churn_progressing) | 3.9e-05 | +0.828 · +8.3e-06 |

0 ppm 으로 저장되는 질량: `base_churn_propensity` · vip_loyal: P(값 = 0 ppm) = 0.3296% (참조 F(0.5 ppm) = 0.3412%)

### 구성비 (seed 20261011, n=26,000)

| 페르소나 | 선언 bp | 실현 bp | 인원 |
|---|---:|---:|---:|
| P1 `vip_loyal` | 800 | 804 | 2,090 |
| P2 `loyal` | 2700 | 2698 | 7,016 |
| P3 `price_sensitive` | 2200 | 2194 | 5,704 |
| P4 `explorer` | 1800 | 1812 | 4,711 |
| P5 `churn_progressing` | 1500 | 1492 | 3,880 |
| P6 `new_customer` | 1000 | 1000 | 2,599 |

카이제곱(자유도 5) = 0.40 · 임계값(α=0.001) 20.515 → PASS

### 꼬리 질량 — 생성 표본 대 해석해(페르소나 혼합, 페르소나 안 독립)

| 질량 | 표본 | 해석해 | 표본 − 해석해 (SE 배수) |
|---|---:|---:|---:|
| P(marketing_fatigue > 0.6) — Sleeping Dog 상한 | 6.13% | 6.18% | -0.33 |
| P(coupon > 0.6, fatigue ≤ 0.6) — Persuadable 후보 | 33.72% | 33.81% | -0.31 |
| P(shipping_fee_sensitivity > 0.7) | 15.18% | 15.62% | -1.95 |
| P(cart_abandonment_propensity > 0.6) | 17.27% | 17.28% | -0.03 |
| P(base_churn_propensity > 0.5) | 11.71% | 11.73% | -0.11 |
| P(base_order_value > 100,000원) | 4.11% | 3.94% | +1.38 |

<details>
<summary>(페르소나, Trait) 96쌍 요약통계·검정 — 평균·표준편차·분위수 대 목표</summary>

| Trait | 페르소나 | n | 평균 (목표) | 표준편차 (목표) | p10 / p50 / p90 (목표) | KS D / 임계 | 평균·분산 z | 판정 |
|---|---|---:|---|---|---|---|---|---|
| `base_visit_frequency` | P1 | 2,090 | 4,454 (4,500) | 2,222 (2,250) | 1,933 / 4,113 / 7,447 (1,963 / 4,131 / 7,516) | 0.0144 / 0.0539 | -0.94 · -0.60 | PASS |
| `base_visit_frequency` | P2 | 7,016 | 2,826 (2,800) | 1,440 (1,400) | 1,211 / 2,592 / 4,729 (1,221 / 2,570 / 4,677) | 0.0097 / 0.0294 | +1.53 · +2.63 | PASS |
| `base_visit_frequency` | P3 | 5,704 | 2,012 (2,000) | 1,005 (1,000) | 895 / 1,855 / 3,352 (872 / 1,836 / 3,340) | 0.0105 / 0.0327 | +0.93 · +0.43 | PASS |
| `base_visit_frequency` | P4 | 4,711 | 3,492 (3,500) | 1,750 (1,750) | 1,502 / 3,218 / 5,838 (1,527 / 3,213 / 5,846) | 0.0112 / 0.0359 | -0.33 · -0.01 | PASS |
| `base_visit_frequency` | P5 | 3,880 | 1,396 (1,400) | 694 (700) | 599 / 1,283 / 2,327 (611 / 1,285 / 2,338) | 0.0094 / 0.0396 | -0.35 · -0.54 | PASS |
| `base_visit_frequency` | P6 | 2,599 | 2,175 (2,200) | 1,084 (1,100) | 967 / 1,970 / 3,690 (960 / 2,020 / 3,674) | 0.0245 / 0.0484 | -1.16 · -0.81 | PASS |
| `base_purchase_probability` | P1 | 2,090 | 0.4156 (0.4200) | 0.1389 (0.1369) | 0.2380 / 0.4088 / 0.6011 (0.2435 / 0.4154 / 0.6029) | 0.0236 / 0.0539 | -1.45 · +1.05 | PASS |
| `base_purchase_probability` | P2 | 7,016 | 0.2999 (0.3000) | 0.1267 (0.1271) | 0.1416 / 0.2885 / 0.4736 (0.1425 / 0.2886 / 0.4734) | 0.0063 / 0.0294 | -0.05 · -0.40 | PASS |
| `base_purchase_probability` | P3 | 5,704 | 0.1777 (0.1800) | 0.1041 (0.1066) | 0.0554 / 0.1603 / 0.3205 (0.0575 / 0.1620 / 0.3278) | 0.0118 / 0.0327 | -1.63 · -2.08 | PASS |
| `base_purchase_probability` | P4 | 4,711 | 0.1008 (0.1000) | 0.0841 (0.0832) | 0.0151 / 0.0791 / 0.2186 (0.0156 / 0.0782 / 0.2153) | 0.0094 / 0.0359 | +0.65 · +0.76 | PASS |
| `base_purchase_probability` | P5 | 3,880 | 0.1190 (0.1200) | 0.0906 (0.0901) | 0.0250 / 0.0973 / 0.2502 (0.0244 / 0.0991 / 0.2453) | 0.0158 / 0.0396 | -0.67 · +0.31 | PASS |
| `base_purchase_probability` | P6 | 2,599 | 0.2017 (0.2000) | 0.1112 (0.1109) | 0.0699 / 0.1846 / 0.3490 (0.0702 / 0.1831 / 0.3536) | 0.0142 / 0.0484 | +0.80 · +0.13 | PASS |
| `base_order_value` | P1 | 2,090 | 79,788 (79,672) | 38,921 (37,746) | 39,755 / 71,558 / 129,554 (40,446 / 72,000 / 128,171) | 0.0185 / 0.0539 | +0.14 · +1.14 | PASS |
| `base_order_value` | P2 | 7,016 | 53,642 (53,115) | 25,717 (25,164) | 26,895 / 48,257 / 86,981 (26,964 / 48,000 / 85,447) | 0.0129 / 0.0294 | +1.75 · +1.47 | PASS |
| `base_order_value` | P3 | 5,704 | 37,489 (37,623) | 17,647 (17,825) | 19,209 / 33,719 / 60,409 (19,100 / 34,000 / 60,525) | 0.0113 / 0.0327 | -0.57 · -0.59 | PASS |
| `base_order_value` | P4 | 4,711 | 43,522 (43,156) | 20,439 (20,446) | 22,112 / 39,416 / 68,571 (21,908 / 39,000 / 69,426) | 0.0159 / 0.0359 | +1.23 · -0.02 | PASS |
| `base_order_value` | P5 | 3,880 | 34,407 (34,303) | 16,245 (16,252) | 17,392 / 31,241 / 55,107 (17,414 / 31,000 / 55,185) | 0.0090 / 0.0396 | +0.40 · -0.02 | PASS |
| `base_order_value` | P6 | 2,599 | 39,762 (39,836) | 18,995 (18,873) | 20,545 / 35,669 / 63,555 (20,223 / 36,000 / 64,085) | 0.0125 / 0.0484 | -0.20 · +0.26 | PASS |
| `purchase_cycle` | P1 | 2,090 | 6,669 (6,639) | 3,280 (3,146) | 3,383 / 5,901 / 10,532 (3,371 / 6,000 / 10,681) | 0.0157 / 0.0539 | +0.42 · +1.58 | PASS |
| `purchase_cycle` | P2 | 7,016 | 11,092 (11,066) | 5,224 (5,243) | 5,665 / 10,032 / 17,823 (5,618 / 10,000 / 17,802) | 0.0129 / 0.0294 | +0.42 · -0.24 | PASS |
| `purchase_cycle` | P3 | 5,704 | 17,548 (17,705) | 8,264 (8,388) | 8,884 / 15,846 / 28,325 (8,988 / 16,000 / 28,482) | 0.0123 / 0.0327 | -1.41 · -0.88 | PASS |
| `purchase_cycle` | P4 | 4,711 | 23,243 (23,238) | 10,953 (11,009) | 11,840 / 20,987 / 37,184 (11,797 / 21,000 / 37,383) | 0.0109 / 0.0359 | +0.03 · -0.28 | PASS |
| `purchase_cycle` | P5 | 3,880 | 33,393 (33,197) | 16,678 (15,728) | 16,733 / 29,737 / 54,606 (16,853 / 30,000 / 53,405) | 0.0103 / 0.0396 | +0.78 · +3.06 | PASS |
| `purchase_cycle` | P6 | 2,599 | 15,687 (15,492) | 7,321 (7,340) | 7,912 / 14,207 / 25,056 (7,865 / 14,000 / 24,922) | 0.0190 / 0.0484 | +1.36 · -0.10 | PASS |
| `price_sensitivity` | P1 | 2,090 | 0.1998 (0.2000) | 0.1125 (0.1109) | 0.0664 / 0.1850 / 0.3560 (0.0702 / 0.1831 / 0.3536) | 0.0156 / 0.0539 | -0.10 · +0.82 | PASS |
| `price_sensitivity` | P2 | 7,016 | 0.3517 (0.3500) | 0.1321 (0.1323) | 0.1818 / 0.3438 / 0.5309 (0.1830 / 0.3414 / 0.5290) | 0.0131 / 0.0294 | +1.09 · -0.23 | PASS |
| `price_sensitivity` | P3 | 5,704 | 0.8000 (0.8000) | 0.1097 (0.1109) | 0.6476 / 0.8164 / 0.9296 (0.6464 / 0.8169 / 0.9298) | 0.0056 / 0.0327 | +0.02 · -1.09 | PASS |
| `price_sensitivity` | P4 | 4,711 | 0.5019 (0.5000) | 0.1364 (0.1387) | 0.3255 / 0.4995 / 0.6837 (0.3177 / 0.5000 / 0.6823) | 0.0113 / 0.0359 | +0.95 · -1.80 | PASS |
| `price_sensitivity` | P5 | 3,880 | 0.4499 (0.4500) | 0.1347 (0.1380) | 0.2749 / 0.4469 / 0.6248 (0.2707 / 0.4471 / 0.6333) | 0.0136 / 0.0396 | -0.03 · -2.30 | PASS |
| `price_sensitivity` | P6 | 2,599 | 0.4508 (0.4500) | 0.1381 (0.1380) | 0.2692 / 0.4504 / 0.6334 (0.2707 / 0.4471 / 0.6333) | 0.0129 / 0.0484 | +0.31 · +0.06 | PASS |
| `coupon_sensitivity` | P1 | 2,090 | 0.2449 (0.2500) | 0.1201 (0.1201) | 0.1006 / 0.2305 / 0.4164 (0.1048 / 0.2358 / 0.4152) | 0.0267 / 0.0539 | -1.93 · +0.03 | PASS |
| `coupon_sensitivity` | P2 | 7,016 | 0.3998 (0.4000) | 0.1364 (0.1359) | 0.2242 / 0.3942 / 0.5812 (0.2258 / 0.3943 / 0.5822) | 0.0090 / 0.0294 | -0.13 · +0.53 | PASS |
| `coupon_sensitivity` | P3 | 5,704 | 0.8500 (0.8500) | 0.0988 (0.0990) | 0.7135 / 0.8702 / 0.9601 (0.7123 / 0.8695 / 0.9601) | 0.0073 / 0.0327 | -0.01 · -0.21 | PASS |
| `coupon_sensitivity` | P4 | 4,711 | 0.4482 (0.4500) | 0.1385 (0.1380) | 0.2635 / 0.4477 / 0.6280 (0.2707 / 0.4471 / 0.6333) | 0.0114 / 0.0359 | -0.90 · +0.43 | PASS |
| `coupon_sensitivity` | P5 | 3,880 | 0.5008 (0.5000) | 0.1357 (0.1387) | 0.3248 / 0.5002 / 0.6780 (0.3177 / 0.5000 / 0.6823) | 0.0150 / 0.0396 | +0.37 · -2.09 | PASS |
| `coupon_sensitivity` | P6 | 2,599 | 0.6006 (0.6000) | 0.1370 (0.1359) | 0.4178 / 0.6063 / 0.7758 (0.4178 / 0.6057 / 0.7742) | 0.0098 / 0.0484 | +0.22 · +0.64 | PASS |
| `shipping_fee_sensitivity` | P1 | 2,090 | 0.1490 (0.1500) | 0.0969 (0.0990) | 0.0393 / 0.1302 / 0.2830 (0.0399 / 0.1305 / 0.2877) | 0.0122 / 0.0539 | -0.46 · -1.12 | PASS |
| `shipping_fee_sensitivity` | P2 | 7,016 | 0.3968 (0.4000) | 0.1357 (0.1359) | 0.2250 / 0.3895 / 0.5815 (0.2258 / 0.3943 / 0.5822) | 0.0164 / 0.0294 | -1.99 · -0.17 | PASS |
| `shipping_fee_sensitivity` | P3 | 5,704 | 0.6967 (0.7000) | 0.1263 (0.1271) | 0.5282 / 0.7065 / 0.8539 (0.5266 / 0.7114 / 0.8575) | 0.0183 / 0.0327 | -1.97 · -0.72 | PASS |
| `shipping_fee_sensitivity` | P4 | 4,711 | 0.4998 (0.5000) | 0.1383 (0.1387) | 0.3162 / 0.5024 / 0.6823 (0.3177 / 0.5000 / 0.6823) | 0.0116 / 0.0359 | -0.09 · -0.26 | PASS |
| `shipping_fee_sensitivity` | P5 | 3,880 | 0.4522 (0.4500) | 0.1372 (0.1380) | 0.2763 / 0.4480 / 0.6339 (0.2707 / 0.4471 / 0.6333) | 0.0108 / 0.0396 | +1.02 · -0.58 | PASS |
| `shipping_fee_sensitivity` | P6 | 2,599 | 0.5528 (0.5500) | 0.1381 (0.1380) | 0.3692 / 0.5524 / 0.7313 (0.3667 / 0.5529 / 0.7293) | 0.0196 / 0.0484 | +1.05 · +0.06 | PASS |
| `brand_loyalty` | P1 | 2,090 | 0.8497 (0.8500) | 0.0992 (0.0990) | 0.7116 / 0.8692 / 0.9594 (0.7123 / 0.8695 / 0.9601) | 0.0142 / 0.0539 | -0.16 · +0.06 | PASS |
| `brand_loyalty` | P2 | 7,016 | 0.6990 (0.7000) | 0.1266 (0.1271) | 0.5243 / 0.7092 / 0.8556 (0.5266 / 0.7114 / 0.8575) | 0.0097 / 0.0294 | -0.64 · -0.43 | PASS |
| `brand_loyalty` | P3 | 5,704 | 0.2495 (0.2500) | 0.1221 (0.1201) | 0.1048 / 0.2334 / 0.4153 (0.1048 / 0.2358 / 0.4152) | 0.0158 / 0.0327 | -0.34 · +1.76 | PASS |
| `brand_loyalty` | P4 | 4,711 | 0.2982 (0.3000) | 0.1287 (0.1271) | 0.1375 / 0.2864 / 0.4739 (0.1425 / 0.2886 / 0.4734) | 0.0177 / 0.0359 | -0.98 · +1.27 | PASS |
| `brand_loyalty` | P5 | 3,880 | 0.3011 (0.3000) | 0.1272 (0.1271) | 0.1440 / 0.2917 / 0.4712 (0.1425 / 0.2886 / 0.4734) | 0.0122 / 0.0396 | +0.52 · +0.05 | PASS |
| `brand_loyalty` | P6 | 2,599 | 0.4034 (0.4000) | 0.1360 (0.1359) | 0.2318 / 0.4001 / 0.5915 (0.2258 / 0.3943 / 0.5822) | 0.0190 / 0.0484 | +1.29 · +0.09 | PASS |
| `repurchase_propensity` | P1 | 2,090 | 0.8472 (0.8500) | 0.1011 (0.0990) | 0.7072 / 0.8676 / 0.9616 (0.7123 / 0.8695 / 0.9601) | 0.0193 / 0.0539 | -1.31 · +1.12 | PASS |
| `repurchase_propensity` | P2 | 7,016 | 0.7496 (0.7500) | 0.1201 (0.1201) | 0.5865 / 0.7618 / 0.8979 (0.5848 / 0.7642 / 0.8952) | 0.0139 / 0.0294 | -0.25 · +0.02 | PASS |
| `repurchase_propensity` | P3 | 5,704 | 0.6019 (0.6000) | 0.1367 (0.1359) | 0.4190 / 0.6098 / 0.7755 (0.4178 / 0.6057 / 0.7742) | 0.0136 / 0.0327 | +1.07 · +0.73 | PASS |
| `repurchase_propensity` | P4 | 4,711 | 0.5002 (0.5000) | 0.1399 (0.1387) | 0.3179 / 0.5003 / 0.6836 (0.3177 / 0.5000 / 0.6823) | 0.0069 / 0.0359 | +0.12 · +0.98 | PASS |
| `repurchase_propensity` | P5 | 3,880 | 0.3998 (0.4000) | 0.1362 (0.1359) | 0.2251 / 0.3941 / 0.5873 (0.2258 / 0.3943 / 0.5822) | 0.0087 / 0.0396 | -0.11 · +0.20 | PASS |
| `repurchase_propensity` | P6 | 2,599 | 0.5521 (0.5500) | 0.1363 (0.1380) | 0.3731 / 0.5564 / 0.7311 (0.3667 / 0.5529 / 0.7293) | 0.0177 / 0.0484 | +0.76 · -0.99 | PASS |
| `base_churn_propensity` | P1 | 2,090 | 0.0418 (0.0400) | 0.0590 (0.0543) | 0.0008 / 0.0206 / 0.1093 (0.0006 / 0.0185 / 0.1097) | 0.0240 / 0.0539 | +1.48 · +2.62 | PASS |
| `base_churn_propensity` | P2 | 7,016 | 0.0996 (0.1000) | 0.0824 (0.0832) | 0.0158 / 0.0780 / 0.2143 (0.0156 / 0.0782 / 0.2153) | 0.0097 / 0.0294 | -0.39 · -0.74 | PASS |
| `base_churn_propensity` | P3 | 5,704 | 0.2189 (0.2200) | 0.1156 (0.1149) | 0.0832 / 0.2027 / 0.3780 (0.0836 / 0.2041 / 0.3787) | 0.0155 / 0.0327 | -0.73 · +0.63 | PASS |
| `base_churn_propensity` | P4 | 4,711 | 0.2809 (0.2800) | 0.1258 (0.1245) | 0.1262 / 0.2718 / 0.4520 (0.1271 / 0.2675 / 0.4505) | 0.0155 / 0.0359 | +0.52 · +1.00 | PASS |
| `base_churn_propensity` | P5 | 3,880 | 0.5480 (0.5500) | 0.1374 (0.1380) | 0.3658 / 0.5513 / 0.7248 (0.3667 / 0.5529 / 0.7293) | 0.0134 / 0.0396 | -0.92 · -0.39 | PASS |
| `base_churn_propensity` | P6 | 2,599 | 0.3000 (0.3000) | 0.1310 (0.1271) | 0.1381 / 0.2890 / 0.4793 (0.1425 / 0.2886 / 0.4734) | 0.0132 / 0.0484 | +0.02 · +2.33 | PASS |
| `marketing_responsiveness` | P1 | 2,090 | 0.3504 (0.3500) | 0.1327 (0.1323) | 0.1845 / 0.3395 / 0.5312 (0.1830 / 0.3414 / 0.5290) | 0.0165 / 0.0539 | +0.12 · +0.20 | PASS |
| `marketing_responsiveness` | P2 | 7,016 | 0.4477 (0.4500) | 0.1375 (0.1380) | 0.2684 / 0.4446 / 0.6286 (0.2707 / 0.4471 / 0.6333) | 0.0102 / 0.0294 | -1.39 · -0.48 | PASS |
| `marketing_responsiveness` | P3 | 5,704 | 0.7510 (0.7500) | 0.1195 (0.1201) | 0.5876 / 0.7648 / 0.8960 (0.5848 / 0.7642 / 0.8952) | 0.0097 / 0.0327 | +0.64 · -0.55 | PASS |
| `marketing_responsiveness` | P4 | 4,711 | 0.4014 (0.4000) | 0.1349 (0.1359) | 0.2298 / 0.3976 / 0.5795 (0.2258 / 0.3943 / 0.5822) | 0.0111 / 0.0359 | +0.70 · -0.79 | PASS |
| `marketing_responsiveness` | P5 | 3,880 | 0.3019 (0.3000) | 0.1282 (0.1271) | 0.1419 / 0.2920 / 0.4746 (0.1425 / 0.2886 / 0.4734) | 0.0169 / 0.0396 | +0.92 · +0.76 | PASS |
| `marketing_responsiveness` | P6 | 2,599 | 0.6516 (0.6500) | 0.1321 (0.1323) | 0.4716 / 0.6654 / 0.8150 (0.4710 / 0.6586 / 0.8170) | 0.0242 / 0.0484 | +0.63 · -0.10 | PASS |
| `marketing_fatigue` | P1 | 2,090 | 0.3007 (0.3000) | 0.1259 (0.1271) | 0.1443 / 0.2902 / 0.4719 (0.1425 / 0.2886 / 0.4734) | 0.0144 / 0.0539 | +0.24 · -0.61 | PASS |
| `marketing_fatigue` | P2 | 7,016 | 0.2512 (0.2500) | 0.1192 (0.1201) | 0.1070 / 0.2361 / 0.4129 (0.1048 / 0.2358 / 0.4152) | 0.0137 / 0.0294 | +0.85 · -0.89 | PASS |
| `marketing_fatigue` | P3 | 5,704 | 0.1534 (0.1500) | 0.1012 (0.0990) | 0.0407 / 0.1340 / 0.2970 (0.0399 / 0.1305 / 0.2877) | 0.0185 / 0.0327 | +2.61 · +1.90 | PASS |
| `marketing_fatigue` | P4 | 4,711 | 0.2986 (0.3000) | 0.1277 (0.1271) | 0.1419 / 0.2863 / 0.4730 (0.1425 / 0.2886 / 0.4734) | 0.0138 / 0.0359 | -0.78 · +0.50 | PASS |
| `marketing_fatigue` | P5 | 3,880 | 0.5520 (0.5500) | 0.1377 (0.1380) | 0.3712 / 0.5568 / 0.7311 (0.3667 / 0.5529 / 0.7293) | 0.0134 / 0.0396 | +0.91 · -0.22 | PASS |
| `marketing_fatigue` | P6 | 2,599 | 0.0998 (0.1000) | 0.0833 (0.0832) | 0.0155 / 0.0784 / 0.2152 (0.0156 / 0.0782 / 0.2153) | 0.0125 / 0.0484 | -0.15 · +0.07 | PASS |
| `search_propensity` | P1 | 2,090 | 0.3035 (0.3000) | 0.1279 (0.1271) | 0.1452 / 0.2917 / 0.4799 (0.1425 / 0.2886 / 0.4734) | 0.0168 / 0.0539 | +1.26 · +0.41 | PASS |
| `search_propensity` | P2 | 7,016 | 0.3507 (0.3500) | 0.1321 (0.1323) | 0.1833 / 0.3424 / 0.5277 (0.1830 / 0.3414 / 0.5290) | 0.0078 / 0.0294 | +0.44 · -0.23 | PASS |
| `search_propensity` | P3 | 5,704 | 0.5508 (0.5500) | 0.1378 (0.1380) | 0.3645 / 0.5544 / 0.7298 (0.3667 / 0.5529 / 0.7293) | 0.0107 / 0.0327 | +0.41 · -0.19 | PASS |
| `search_propensity` | P4 | 4,711 | 0.8497 (0.8500) | 0.0995 (0.0990) | 0.7099 / 0.8689 / 0.9597 (0.7123 / 0.8695 / 0.9601) | 0.0060 / 0.0359 | -0.22 · +0.35 | PASS |
| `search_propensity` | P5 | 3,880 | 0.2522 (0.2500) | 0.1209 (0.1201) | 0.1067 / 0.2374 / 0.4149 (0.1048 / 0.2358 / 0.4152) | 0.0132 / 0.0396 | +1.13 · +0.61 | PASS |
| `search_propensity` | P6 | 2,599 | 0.6029 (0.6000) | 0.1361 (0.1359) | 0.4196 / 0.6072 / 0.7775 (0.4178 / 0.6057 / 0.7742) | 0.0166 / 0.0484 | +1.09 · +0.16 | PASS |
| `cart_abandonment_propensity` | P1 | 2,090 | 0.1491 (0.1500) | 0.1001 (0.0990) | 0.0398 / 0.1294 / 0.2847 (0.0399 / 0.1305 / 0.2877) | 0.0259 / 0.0539 | -0.42 · +0.56 | PASS |
| `cart_abandonment_propensity` | P2 | 7,016 | 0.2477 (0.2500) | 0.1194 (0.1201) | 0.1031 / 0.2328 / 0.4114 (0.1048 / 0.2358 / 0.4152) | 0.0117 / 0.0294 | -1.59 · -0.63 | PASS |
| `cart_abandonment_propensity` | P3 | 5,704 | 0.4525 (0.4500) | 0.1355 (0.1380) | 0.2779 / 0.4516 / 0.6298 (0.2707 / 0.4471 / 0.6333) | 0.0150 / 0.0327 | +1.36 · -2.14 | PASS |
| `cart_abandonment_propensity` | P4 | 4,711 | 0.6492 (0.6500) | 0.1322 (0.1323) | 0.4692 / 0.6579 / 0.8127 (0.4710 / 0.6586 / 0.8170) | 0.0081 / 0.0359 | -0.43 · -0.05 | PASS |
| `cart_abandonment_propensity` | P5 | 3,880 | 0.3992 (0.4000) | 0.1374 (0.1359) | 0.2245 / 0.3899 / 0.5835 (0.2258 / 0.3943 / 0.5822) | 0.0129 / 0.0396 | -0.36 · +1.07 | PASS |
| `cart_abandonment_propensity` | P6 | 2,599 | 0.3951 (0.4000) | 0.1346 (0.1359) | 0.2217 / 0.3900 / 0.5751 (0.2258 / 0.3943 / 0.5822) | 0.0217 / 0.0484 | -1.85 · -0.72 | PASS |
| `cs_contact_propensity` | P1 | 2,090 | 0.0996 (0.1000) | 0.0838 (0.0832) | 0.0148 / 0.0766 / 0.2168 (0.0156 / 0.0782 / 0.2153) | 0.0132 / 0.0539 | -0.22 · +0.30 | PASS |
| `cs_contact_propensity` | P2 | 7,016 | 0.1010 (0.1000) | 0.0841 (0.0832) | 0.0156 / 0.0789 / 0.2153 (0.0156 / 0.0782 / 0.2153) | 0.0123 / 0.0294 | +1.01 · +0.89 | PASS |
| `cs_contact_propensity` | P3 | 5,704 | 0.1795 (0.1800) | 0.1064 (0.1066) | 0.0581 / 0.1611 / 0.3276 (0.0575 / 0.1620 / 0.3278) | 0.0093 / 0.0327 | -0.32 · -0.15 | PASS |
| `cs_contact_propensity` | P4 | 4,711 | 0.1211 (0.1200) | 0.0916 (0.0901) | 0.0234 / 0.1002 / 0.2507 (0.0244 / 0.0991 / 0.2453) | 0.0090 / 0.0359 | +0.80 · +1.19 | PASS |
| `cs_contact_propensity` | P5 | 3,880 | 0.2210 (0.2200) | 0.1162 (0.1149) | 0.0847 / 0.2051 / 0.3793 (0.0836 / 0.2041 / 0.3787) | 0.0094 / 0.0396 | +0.55 · +0.98 | PASS |
| `cs_contact_propensity` | P6 | 2,599 | 0.1990 (0.2000) | 0.1114 (0.1109) | 0.0680 / 0.1818 / 0.3548 (0.0702 / 0.1831 / 0.3536) | 0.0125 / 0.0484 | -0.46 · +0.29 | PASS |
| `review_propensity` | P1 | 2,090 | 0.2988 (0.3000) | 0.1299 (0.1271) | 0.1343 / 0.2875 / 0.4760 (0.1425 / 0.2886 / 0.4734) | 0.0168 / 0.0539 | -0.42 · +1.46 | PASS |
| `review_propensity` | P2 | 7,016 | 0.2004 (0.2000) | 0.1109 (0.1109) | 0.0702 / 0.1838 / 0.3552 (0.0702 / 0.1831 / 0.3536) | 0.0068 / 0.0294 | +0.33 · -0.07 | PASS |
| `review_propensity` | P3 | 5,704 | 0.1493 (0.1500) | 0.1001 (0.0990) | 0.0394 / 0.1279 / 0.2871 (0.0399 / 0.1305 / 0.2877) | 0.0140 / 0.0327 | -0.51 · +0.90 | PASS |
| `review_propensity` | P4 | 4,711 | 0.1992 (0.2000) | 0.1098 (0.1109) | 0.0699 / 0.1825 / 0.3516 (0.0702 / 0.1831 / 0.3536) | 0.0066 / 0.0359 | -0.48 · -0.93 | PASS |
| `review_propensity` | P5 | 3,880 | 0.0993 (0.1000) | 0.0836 (0.0832) | 0.0147 / 0.0763 / 0.2176 (0.0156 / 0.0782 / 0.2153) | 0.0131 / 0.0396 | -0.53 · +0.30 | PASS |
| `review_propensity` | P6 | 2,599 | 0.2468 (0.2500) | 0.1183 (0.1201) | 0.1045 / 0.2316 / 0.4100 (0.1048 / 0.2358 / 0.4152) | 0.0250 / 0.0484 | -1.36 · -1.02 | PASS |

판정: 96/96 PASS

</details>

<details>
<summary>모집단 히스토그램 16종 — 20구간, 양끝 0.1% 를 뺀 범위(양끝 구간은 범위 밖 값을 포함해 기대값을 적지 않는다)</summary>

```text
`base_visit_frequency` (gamma, 단위 milli_per_week)
  [      222,       779)   1495 #############
  [      779,     1,336)   4095 (기대    3990) ###################################
  [    1,336,     1,892)   4677 (기대    4712) ########################################
  [    1,892,     2,449)   4143 (기대    4200) ###################################
  [    2,449,     3,006)   3300 (기대    3317) ############################
  [    3,006,     3,562)   2479 (기대    2466) #####################
  [    3,562,     4,119)   1762 (기대    1773) ###############
  [    4,119,     4,676)   1270 (기대    1249) ###########
  [    4,676,     5,233)    844 (기대     868) #######
  [    5,233,     5,790)    608 (기대     598) #####
  [    5,790,     6,346)    420 (기대     410) ####
  [    6,346,     6,903)    319 (기대     280) ###
  [    6,903,     7,460)    188 (기대     190) ##
  [    7,460,     8,016)    142 (기대     129) #
  [    8,016,     8,573)     91 (기대      88) #
  [    8,573,     9,130)     47 (기대      59)
  [    9,130,     9,687)     41 (기대      40)
  [    9,687,    10,244)     27 (기대      27)
  [   10,244,    10,800)     12 (기대      18)
  [   10,800,    11,357)     40

`base_purchase_probability` (beta, 단위 ppm)
  [   0.0009,    0.0381)   2286 ################################
  [   0.0381,    0.0753)   2811 (기대    2838) #######################################
  [   0.0753,    0.1124)   2879 (기대    2894) ########################################
  [   0.1124,    0.1496)   2796 (기대    2766) #######################################
  [   0.1496,    0.1868)   2550 (기대    2555) ###################################
  [   0.1868,    0.2240)   2258 (기대    2304) ###############################
  [   0.2240,    0.2611)   2028 (기대    2036) ############################
  [   0.2611,    0.2983)   1859 (기대    1765) ##########################
  [   0.2983,    0.3355)   1535 (기대    1500) #####################
  [   0.3355,    0.3726)   1243 (기대    1249) #################
  [   0.3726,    0.4098)   1005 (기대    1016) ##############
  [   0.4098,    0.4470)    741 (기대     806) ##########
  [   0.4470,    0.4842)    636 (기대     623) #########
  [   0.4842,    0.5213)    473 (기대     466) #######
  [   0.5213,    0.5585)    323 (기대     337) ####
  [   0.5585,    0.5957)    225 (기대     234) ###
  [   0.5957,    0.6328)    143 (기대     155) ##
  [   0.6328,    0.6700)     94 (기대      97) #
  [   0.6700,    0.7072)     56 (기대      57) #
  [   0.7072,    0.7443)     59 #

`base_order_value` (lognormal, 단위 krw)
  [    9,097,    18,968)   1647 ############
  [   18,968,    28,840)   4984 (기대    4987) ###################################
  [   28,840,    38,711)   5719 (기대    5691) ########################################
  [   38,711,    48,582)   4525 (기대    4550) ################################
  [   48,582,    58,454)   3156 (기대    3158) ######################
  [   58,454,    68,325)   2080 (기대    2070) ###############
  [   68,325,    78,196)   1327 (기대    1332) #########
  [   78,196,    88,067)    855 (기대     855) ######
  [   88,067,    97,939)    555 (기대     553) ####
  [   97,939,   107,810)    359 (기대     361) ###
  [  107,810,   117,681)    231 (기대     238) ##
  [  117,681,   127,553)    177 (기대     159) #
  [  127,553,   137,424)    118 (기대     108) #
  [  137,424,   147,295)     78 (기대      73) #
  [  147,295,   157,166)     46 (기대      51)
  [  157,166,   167,038)     47 (기대      35)
  [  167,038,   176,909)     26 (기대      25)
  [  176,909,   186,780)     22 (기대      18)
  [  186,780,   196,652)     13 (기대      13)
  [  196,652,   206,523)     35

`purchase_cycle` (lognormal, 단위 milli_day)
  [    2,309,     6,968)   3112 #####################
  [    6,968,    11,628)   6063 (기대    5956) ########################################
  [   11,628,    16,287)   5174 (기대    5241) ##################################
  [   16,287,    20,947)   3791 (기대    3799) #########################
  [   20,947,    25,606)   2634 (기대    2594) #################
  [   25,606,    30,266)   1817 (기대    1736) ############
  [   30,266,    34,925)   1124 (기대    1155) #######
  [   34,925,    39,585)    691 (기대     768) #####
  [   39,585,    44,244)    529 (기대     512) ###
  [   44,244,    48,904)    332 (기대     342) ##
  [   48,904,    53,563)    211 (기대     230) #
  [   53,563,    58,222)    168 (기대     155) #
  [   58,222,    62,882)     90 (기대     105) #
  [   62,882,    67,541)     66 (기대      72)
  [   67,541,    72,201)     62 (기대      49)
  [   72,201,    76,860)     35 (기대      34)
  [   76,860,    81,520)     30 (기대      24)
  [   81,520,    86,179)     24 (기대      17)
  [   86,179,    90,839)     12 (기대      12)
  [   90,839,    95,498)     35

`price_sensitivity` (beta, 단위 ppm)
  [   0.0257,    0.0736)    269 #####
  [   0.0736,    0.1215)    501 (기대     512) #########
  [   0.1215,    0.1694)    820 (기대     832) ##############
  [   0.1694,    0.2173)   1170 (기대    1192) #####################
  [   0.2173,    0.2651)   1513 (기대    1558) ###########################
  [   0.2651,    0.3130)   1872 (기대    1884) #################################
  [   0.3130,    0.3609)   2102 (기대    2120) #####################################
  [   0.3609,    0.4088)   2276 (기대    2234) ########################################
  [   0.4088,    0.4567)   2178 (기대    2210) ######################################
  [   0.4567,    0.5046)   2183 (기대    2061) ######################################
  [   0.5046,    0.5525)   1806 (기대    1820) ################################
  [   0.5525,    0.6004)   1558 (기대    1540) ###########################
  [   0.6004,    0.6483)   1253 (기대    1277) ######################
  [   0.6483,    0.6962)   1100 (기대    1082) ###################
  [   0.6962,    0.7440)    997 (기대     986) ##################
  [   0.7440,    0.7919)    980 (기대     986) #################
  [   0.7919,    0.8398)   1044 (기대    1037) ##################
  [   0.8398,    0.8877)   1018 (기대    1045) ##################
  [   0.8877,    0.9356)    883 (기대     885) ################
  [   0.9356,    0.9835)    477 ########

`coupon_sensitivity` (beta, 단위 ppm)
  [   0.0382,    0.0860)    174 ###
  [   0.0860,    0.1337)    331 (기대     339) ######
  [   0.1337,    0.1815)    645 (기대     621) ############
  [   0.1815,    0.2292)   1012 (기대     967) ##################
  [   0.2292,    0.2770)   1349 (기대    1347) ########################
  [   0.2770,    0.3247)   1645 (기대    1709) #############################
  [   0.3247,    0.3725)   2035 (기대    2000) ####################################
  [   0.3725,    0.4203)   2069 (기대    2176) #####################################
  [   0.4203,    0.4680)   2243 (기대    2215) ########################################
  [   0.4680,    0.5158)   2158 (기대    2119) ######################################
  [   0.5158,    0.5635)   1939 (기대    1913) ###################################
  [   0.5635,    0.6113)   1650 (기대    1643) #############################
  [   0.6113,    0.6590)   1349 (기대    1361) ########################
  [   0.6590,    0.7068)   1091 (기대    1123) ###################
  [   0.7068,    0.7545)   1015 (기대     975) ##################
  [   0.7545,    0.8023)    951 (기대     946) #################
  [   0.8023,    0.8500)    988 (기대    1034) ##################
  [   0.8500,    0.8978)   1179 (기대    1187) #####################
  [   0.8978,    0.9456)   1267 (기대    1259) #######################
  [   0.9456,    0.9933)    910 ################

`shipping_fee_sensitivity` (beta, 단위 ppm)
  [   0.0124,    0.0593)    378 #######
  [   0.0593,    0.1062)    494 (기대     488) #########
  [   0.1062,    0.1530)    574 (기대     568) ##########
  [   0.1530,    0.1999)    685 (기대     725) ############
  [   0.1999,    0.2468)   1068 (기대     989) ###################
  [   0.2468,    0.2936)   1358 (기대    1328) ########################
  [   0.2936,    0.3405)   1716 (기대    1685) ###############################
  [   0.3405,    0.3874)   1957 (기대    1997) ###################################
  [   0.3874,    0.4342)   2234 (기대    2215) ########################################
  [   0.4342,    0.4811)   2233 (기대    2314) ########################################
  [   0.4811,    0.5280)   2249 (기대    2293) ########################################
  [   0.5280,    0.5748)   2176 (기대    2173) #######################################
  [   0.5748,    0.6217)   2113 (기대    1984) ######################################
  [   0.6217,    0.6686)   1746 (기대    1757) ###############################
  [   0.6686,    0.7154)   1544 (기대    1513) ###########################
  [   0.7154,    0.7623)   1194 (기대    1261) #####################
  [   0.7623,    0.8092)   1012 (기대     996) ##################
  [   0.8092,    0.8560)    689 (기대     714) ############
  [   0.8560,    0.9029)    391 (기대     425) #######
  [   0.9029,    0.9498)    189 ###

`brand_loyalty` (beta, 단위 ppm)
  [   0.0269,    0.0749)    422 #######
  [   0.0749,    0.1229)   1057 (기대    1037) ###################
  [   0.1229,    0.1710)   1730 (기대    1700) ##############################
  [   0.1710,    0.2190)   2128 (기대    2151) #####################################
  [   0.2190,    0.2670)   2271 (기대    2329) ########################################
  [   0.2670,    0.3151)   2184 (기대    2261) ######################################
  [   0.3151,    0.3631)   1976 (기대    2026) ###################################
  [   0.3631,    0.4111)   1746 (기대    1712) ###############################
  [   0.4111,    0.4592)   1487 (기대    1402) ##########################
  [   0.4592,    0.5072)   1141 (기대    1157) ####################
  [   0.5072,    0.5552)    990 (기대    1011) #################
  [   0.5552,    0.6033)    955 (기대     972) #################
  [   0.6033,    0.6513)   1097 (기대    1019) ###################
  [   0.6513,    0.6993)   1117 (기대    1113) ####################
  [   0.6993,    0.7474)   1216 (기대    1199) #####################
  [   0.7474,    0.7954)   1219 (기대    1225) #####################
  [   0.7954,    0.8434)   1157 (기대    1154) ####################
  [   0.8434,    0.8914)    921 (기대     980) ################
  [   0.8914,    0.9395)    741 (기대     728) #############
  [   0.9395,    0.9875)    445 ########

`repurchase_propensity` (beta, 단위 ppm)
  [   0.1109,    0.1548)    104 ##
  [   0.1548,    0.1988)    209 (기대     204) ####
  [   0.1988,    0.2427)    445 (기대     377) ########
  [   0.2427,    0.2866)    550 (기대     598) ##########
  [   0.2866,    0.3305)    852 (기대     854) ################
  [   0.3305,    0.3745)   1078 (기대    1125) ####################
  [   0.3745,    0.4184)   1384 (기대    1389) ##########################
  [   0.4184,    0.4623)   1617 (기대    1627) ##############################
  [   0.4623,    0.5062)   1782 (기대    1822) #################################
  [   0.5062,    0.5501)   1941 (기대    1962) ####################################
  [   0.5501,    0.5941)   2057 (기대    2043) ######################################
  [   0.5941,    0.6380)   2100 (기대    2067) #######################################
  [   0.6380,    0.6819)   2152 (기대    2041) ########################################
  [   0.6819,    0.7258)   1978 (기대    1974) #####################################
  [   0.7258,    0.7698)   1858 (기대    1871) ###################################
  [   0.7698,    0.8137)   1709 (기대    1731) ################################
  [   0.8137,    0.8576)   1513 (기대    1540) ############################
  [   0.8576,    0.9015)   1259 (기대    1275) #######################
  [   0.9015,    0.9455)    897 (기대     913) #################
  [   0.9455,    0.9894)    515 ##########

`base_churn_propensity` (beta, 단위 ppm)
  [   0.0000,    0.0430)   3643 ########################################
  [   0.0430,    0.0860)   2800 (기대    2742) ###############################
  [   0.0860,    0.1289)   2616 (기대    2582) #############################
  [   0.1289,    0.1719)   2472 (기대    2467) ###########################
  [   0.1719,    0.2149)   2196 (기대    2306) ########################
  [   0.2149,    0.2579)   2057 (기대    2083) #######################
  [   0.2579,    0.3008)   1880 (기대    1818) #####################
  [   0.3008,    0.3438)   1537 (기대    1544) #################
  [   0.3438,    0.3868)   1315 (기대    1289) ##############
  [   0.3868,    0.4298)   1050 (기대    1073) ############
  [   0.4298,    0.4728)    866 (기대     902) ##########
  [   0.4728,    0.5157)    789 (기대     770) #########
  [   0.5157,    0.5587)    658 (기대     665) #######
  [   0.5587,    0.6017)    549 (기대     572) ######
  [   0.6017,    0.6447)    513 (기대     481) ######
  [   0.6447,    0.6876)    436 (기대     386) #####
  [   0.6876,    0.7306)    261 (기대     289) ###
  [   0.7306,    0.7736)    170 (기대     195) ##
  [   0.7736,    0.8166)    121 (기대     115) #
  [   0.8166,    0.8595)     71 #

`marketing_responsiveness` (beta, 단위 ppm)
  [   0.0549,    0.1005)    208 ####
  [   0.1005,    0.1460)    443 (기대     461) ########
  [   0.1460,    0.1916)    841 (기대     843) ################
  [   0.1916,    0.2372)   1227 (기대    1254) #######################
  [   0.2372,    0.2827)   1607 (기대    1628) ##############################
  [   0.2827,    0.3283)   1941 (기대    1914) ####################################
  [   0.3283,    0.3739)   2115 (기대    2080) ########################################
  [   0.3739,    0.4194)   2139 (기대    2120) ########################################
  [   0.4194,    0.4650)   2039 (기대    2051) ######################################
  [   0.4650,    0.5106)   1916 (기대    1907) ####################################
  [   0.5106,    0.5561)   1702 (기대    1730) ################################
  [   0.5561,    0.6017)   1535 (기대    1561) #############################
  [   0.6017,    0.6473)   1413 (기대    1428) ##########################
  [   0.6473,    0.6928)   1341 (기대    1340) #########################
  [   0.6928,    0.7384)   1322 (기대    1284) #########################
  [   0.7384,    0.7840)   1269 (기대    1226) ########################
  [   0.7840,    0.8295)   1099 (기대    1120) #####################
  [   0.8295,    0.8751)    906 (기대     924) #################
  [   0.8751,    0.9207)    644 (기대     626) ############
  [   0.9207,    0.9662)    293 #####

`marketing_fatigue` (beta, 단위 ppm)
  [   0.0020,    0.0447)   1583 #######################
  [   0.0447,    0.0874)   2161 (기대    2248) ################################
  [   0.0874,    0.1301)   2497 (기대    2575) #####################################
  [   0.1301,    0.1728)   2691 (기대    2696) #######################################
  [   0.1728,    0.2156)   2736 (기대    2646) ########################################
  [   0.2156,    0.2583)   2473 (기대    2460) ####################################
  [   0.2583,    0.3010)   2179 (기대    2186) ################################
  [   0.3010,    0.3437)   1857 (기대    1873) ###########################
  [   0.3437,    0.3865)   1602 (기대    1564) #######################
  [   0.3865,    0.4292)   1336 (기대    1289) ####################
  [   0.4292,    0.4719)   1055 (기대    1061) ###############
  [   0.4719,    0.5146)    879 (기대     879) #############
  [   0.5146,    0.5574)    714 (기대     735) ##########
  [   0.5574,    0.6001)    642 (기대     615) #########
  [   0.6001,    0.6428)    489 (기대     505) #######
  [   0.6428,    0.6855)    391 (기대     400) ######
  [   0.6855,    0.7283)    304 (기대     297) ####
  [   0.7283,    0.7710)    198 (기대     201) ###
  [   0.7710,    0.8137)    130 (기대     119) ##
  [   0.8137,    0.8564)     83 #

`search_propensity` (beta, 단위 ppm)
  [   0.0330,    0.0809)    269 ######
  [   0.0809,    0.1288)    686 (기대     716) ##############
  [   0.1288,    0.1767)   1192 (기대    1194) ########################
  [   0.1767,    0.2246)   1573 (기대    1582) ################################
  [   0.2246,    0.2725)   1884 (기대    1831) #######################################
  [   0.2725,    0.3204)   1871 (기대    1941) ######################################
  [   0.3204,    0.3683)   1950 (기대    1944) ########################################
  [   0.3683,    0.4162)   1860 (기대    1882) ######################################
  [   0.4162,    0.4641)   1721 (기대    1788) ###################################
  [   0.4641,    0.5120)   1772 (기대    1680) ####################################
  [   0.5120,    0.5599)   1561 (기대    1563) ################################
  [   0.5599,    0.6078)   1474 (기대    1433) ##############################
  [   0.6078,    0.6557)   1311 (기대    1288) ###########################
  [   0.6557,    0.7036)   1131 (기대    1138) #######################
  [   0.7036,    0.7515)    989 (기대    1008) ####################
  [   0.7515,    0.7994)    938 (기대     932) ###################
  [   0.7994,    0.8473)    937 (기대     935) ###################
  [   0.8473,    0.8952)   1020 (기대    1006) #####################
  [   0.8952,    0.9431)   1042 (기대    1044) #####################
  [   0.9431,    0.9910)    819 #################

`cart_abandonment_propensity` (beta, 단위 ppm)
  [   0.0106,    0.0561)    526 ##########
  [   0.0561,    0.1015)   1024 (기대     971) ###################
  [   0.1015,    0.1469)   1355 (기대    1367) #########################
  [   0.1469,    0.1923)   1610 (기대    1666) ##############################
  [   0.1923,    0.2377)   1973 (기대    1886) #####################################
  [   0.2377,    0.2832)   1929 (기대    2037) ####################################
  [   0.2832,    0.3286)   2150 (기대    2122) ########################################
  [   0.3286,    0.3740)   2150 (기대    2137) ########################################
  [   0.3740,    0.4194)   2088 (기대    2083) #######################################
  [   0.4194,    0.4648)   1920 (기대    1966) ####################################
  [   0.4648,    0.5102)   1793 (기대    1801) #################################
  [   0.5102,    0.5557)   1598 (기대    1606) ##############################
  [   0.5557,    0.6011)   1429 (기대    1400) ###########################
  [   0.6011,    0.6465)   1238 (기대    1197) #######################
  [   0.6465,    0.6919)    948 (기대    1001) ##################
  [   0.6919,    0.7373)    820 (기대     811) ###############
  [   0.7373,    0.7828)    632 (기대     622) ############
  [   0.7828,    0.8282)    441 (기대     433) ########
  [   0.8282,    0.8736)    223 (기대     257) ####
  [   0.8736,    0.9190)    153 ###

`cs_contact_propensity` (beta, 단위 ppm)
  [   0.0007,    0.0307)   2782 #################################
  [   0.0307,    0.0606)   3329 (기대    3326) ########################################
  [   0.0606,    0.0906)   3228 (기대    3294) #######################################
  [   0.0906,    0.1206)   3063 (기대    3053) #####################################
  [   0.1206,    0.1505)   2745 (기대    2714) #################################
  [   0.1505,    0.1805)   2349 (기대    2338) ############################
  [   0.1805,    0.2105)   1968 (기대    1961) ########################
  [   0.2105,    0.2404)   1574 (기대    1605) ###################
  [   0.2404,    0.2704)   1263 (기대    1284) ###############
  [   0.2704,    0.3004)   1008 (기대    1005) ############
  [   0.3004,    0.3303)    792 (기대     769) ##########
  [   0.3303,    0.3603)    593 (기대     576) #######
  [   0.3603,    0.3902)    426 (기대     421) #####
  [   0.3902,    0.4202)    277 (기대     301) ###
  [   0.4202,    0.4502)    193 (기대     209) ##
  [   0.4502,    0.4801)    171 (기대     141) ##
  [   0.4801,    0.5101)     97 (기대      93) #
  [   0.5101,    0.5401)     53 (기대      59) #
  [   0.5401,    0.5700)     40 (기대      36)
  [   0.5700,    0.6000)     49 #

`review_propensity` (beta, 단위 ppm)
  [   0.0012,    0.0338)   1631 ######################
  [   0.0338,    0.0664)   2503 (기대    2474) ##################################
  [   0.0664,    0.0989)   2897 (기대    2876) #######################################
  [   0.0989,    0.1315)   2965 (기대    2972) ########################################
  [   0.1315,    0.1641)   2808 (기대    2861) ######################################
  [   0.1641,    0.1967)   2557 (기대    2616) ##################################
  [   0.1967,    0.2293)   2357 (기대    2298) ################################
  [   0.2293,    0.2619)   1976 (기대    1951) ###########################
  [   0.2619,    0.2945)   1581 (기대    1606) #####################
  [   0.2945,    0.3271)   1278 (기대    1285) #################
  [   0.3271,    0.3597)   1010 (기대    1000) ##############
  [   0.3597,    0.3923)    738 (기대     757) ##########
  [   0.3923,    0.4249)    582 (기대     558) ########
  [   0.4249,    0.4575)    382 (기대     399) #####
  [   0.4575,    0.4901)    282 (기대     276) ####
  [   0.4901,    0.5227)    167 (기대     185) ##
  [   0.5227,    0.5553)    124 (기대     120) ##
  [   0.5553,    0.5879)     73 (기대      74) #
  [   0.5879,    0.6205)     44 (기대      44) #
  [   0.6205,    0.6530)     45 #
```

</details>

## 부록 B. 시간·크기 실측 (macOS arm64)

> **측정 당시 판: S2(#76) — `sim-0.2` · `sim-state-v2` · `sim-gen-v1`(추정 — 이 부록은 S2 PR 에서 들어온 뒤 바뀌지 않았다).** 그 뒤 판(지금 `sim-0.9` · `sim-state-v5`)에서 다시 재지 않았다. 상태 형식이 그 뒤 `sim-state-v2` → `v5` 로 바뀌어 지금 크기·시간은 이 값과 다를 수 있다(#225 정정).

| 항목 | Python 3.10.20 | Python 3.12.13 | Python 3.14.7 |
|---|---:|---:|---:|
| 매듭표 생성(프로세스당 1회, 고유 표 40개) | 0.21 s | 0.20 s | 0.21 s |
| `new_world` 26,000명(매듭표 캐시 후) | 0.91 s | 0.73 s | 0.76 s |
| 상태 `encode` / `decode` 26,000명 | 0.16 s / 0.21 s | 0.12 s / 0.14 s | 0.12 s / 0.15 s |

- DR 예산: 매듭표 생성 1초 이하(3.10). 실측 약 0.21초다. 넘으면 S-A(오프라인 표 커밋)로 번복하는 조건이었다.
- 상태 크기: 26,000명 19.18 MB(고객당 738 B). S1 형식이면 6.47 MB 이므로 고객당 +489 B 다(DR 추정 517 B).
