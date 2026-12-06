# DR-170-gate2-lock — GATE 2 봉인 기록 · S1 일수 단위 · 분기 간 대조

| | |
|---|---|
| 태스크 | 이슈 #170 (GATE 2 정식 봉인 — Rule Baseline 경로 · 예산 상한) |
| 작성 | 인성(시스템 팀 리드, 에이전트 구현) · 2026-11-26 |
| 상태 | 제안 — 광진 리뷰(PR #327, 11/26 · 11/27 2차 · 11/28 3차 · 4차) 반영(아래 「리뷰 반영」). 재리뷰 뒤 확정. 12/01 B-1 부분 봉인 조건 추가(아래 「추가 결정(2026-12-01)」), 12/03 #342 리뷰 반영(근거 2 · H-B1P 의 검사 구분, 부분 봉인 수용 범위와 남은 Plan 요구). 봉인(서명)은 GATE 1 봉인(#163 · #334) 뒤 Baseline 실행에서 광진이 한다. **12/03 봉인 완료** — 광진 서명(#345), 아래 「봉인 실행 뒤 기록」 |
| 관련 | DR-170-c-rule-budget(C_rule) · DR-145-strategy-sprint(S1 규칙) · DR-234-population-experiment-scale(Eligible · P3) · DR-211-experiment-scale-config(FR-05) |

## 무엇을 정하는가

1. **G1** S1 규칙 입력 `days_since_last_purchase` 의 단위 — 시각 차(소수 일)인가, KST 날짜 차인가(DR-234 남은 불확실성).
2. **G2** GATE 2 가 무엇을 잠그나 — Baseline 규칙의 범위, 예산 상한, Baseline 결과.
3. **G3** 봉인 기록의 형식 · 쓰는 방법 · 서명.
4. **G4** 봉인 전에 모두 충족해야 하는 조건.
5. **G5** 50,000명 분기 간 대조(DR-234 P3 반증 조건)의 방법과 판정.

## 정하지 않으면 무엇이 막히나

GATE 2(PRD §83 · SRS GATE 2, v3.0)는 S0 · S1 을 실행해 결과를 저장한 뒤 Baseline Rule 을 잠근다. 그런데 저장소에 잠그는 장치가
없다 — `src/measurement/freeze.py` 는 GATE 1 전용(`gate1-lock/v1`)이고 `gate2_lock` 은 일정표(`docs/sprint_plan.md`)에만 이름이
있다. 무엇을 잠갔는지 기록이 없으면 "AI 결과를 본 뒤 Baseline Rule 을 바꾸지 않았다"(SRS BASE-003)를 GATE 3 · 4 에서 확인할 수
없다. S1 일수 단위는 DR-234 가 "봉인 전에 정한다"고 미뤘다 — 봉인 뒤에 바꾸면 Baseline 부터 다시 돌려야 한다.

## 선택지

| 결정 | 안 | 내용 |
|---|---|---|
| G1 | A | 시각 차(소수 일) 유지 |
| G1 | B | KST 날짜 차(t2 날짜 − 마지막 구매 날짜) — Eligible 과 같은 단위 |
| G2 | A | 파일 전체(`strategies.py` · `run_sprint.py`) 해시 |
| G2 | B | S1 대상 · 예산 상한을 정하는 이름(함수 · 상수)만 지문 + C_rule 값 + S0 · S1 결과 |
| G2 | C | 태그 `gate2-s1-rule`(`ce05a66`)만 |
| G3 | A | GATE 1 처럼 코드가 쓰는 YAML + 사람 서명 |
| G3 | B | 사람이 쓰는 문서(DR 표) |
| G5 | A | DR-234 방법 그대로 — 고객별 이벤트 수 · 유형별 수 · purchase 수 · 매출이 모든 분기에서 같은가 |
| G5 | B | 분기별 합계만 비교 |

## 조사한 것

| 출처 | 무엇을 말하나 | 우리 맥락에 얼마나 맞나 |
|---|---|---|
| PRD §83 · SRS GATE 2 (v3.0) | S0 · S1 을 실행하고 결과를 저장한 뒤 Baseline Rule 을 잠근다 | 잠그는 대상 = Baseline Rule + 결과. 무엇을 "Rule" 로 볼지는 적혀 있지 않다 |
| SRS BASE-002 · PRD §60 (v3.0 확정 표기) | "마지막 구매 후 28~90일 · 주문 2회 이상 → T3, 마지막 구매가 오래된 순서". 정본은 `strategies.py` `S1_RULE` 과 DR-145, GATE 2 에서 잠근다 | 규칙 값의 정본이 있다. 일수를 시각으로 셀지 날짜로 셀지는 적혀 있지 않다 |
| SRS BASE-003 | AI 결과를 본 뒤 Baseline Rule 을 바꾸지 않는다 | G1 을 결과와 무관하게 정해야 하는 이유 |
| PRD §84 · SRS GATE 3 | GATE 3 에서 바꿀 수 있는 것 — Feature · Model · Threshold · Uplift · CLV · Priority · Treatment Policy · Budget Policy | `strategies.py` · `run_sprint.py` 에 GATE 3 에서 바뀌는 코드(S2~S6 · 예산 배분)가 함께 있다 |
| DR-234 결정 · 기각 표 | Eligible 일수 = KST 날짜 차(정의가 "가입일" · "마지막 구매일"). 시각 차는 T0 − 14일 날짜의 구매를 모두 13.x 일로 봐 정의보다 하루 좁았다. 남은 불확실성: S1 일수는 아직 시각 차 — 봉인 전에 정한다 | G1 의 직접 근거. 같은 저장소의 같은 종류의 정의다 |
| DR-234 조사 표 마지막 행 · 반증 조건 | 분기 간 대조(2,000명 · small 1회, 스크래치 스크립트): 비Eligible · 어느 전략도 처치하지 않은 Eligible 고객의 분기 창 결과가 6분기에서 같았다. 다르면 P3 기각을 다시 본다 | G5 방법. 스크립트가 저장소에 없다 |
| DR-211 FR-05 | T0 ≥ 10,000 · T1~T4 합 ≥ 10,000 | G4 규모 조건 |
| #170 11/05 코멘트(PR #261 · #263 리뷰) | Baseline 으로 쓸 조건 — 규모 · 실행 커밋 = 태그 · 깨끗한 시작 · 실행 중 변경 없음 · 저장소 조회 실패 없음 | G4 |
| #170 10/22 코멘트 · DR-145 | `ce05a66`(태그 `gate2-s1-rule`)은 규칙 코드(`S1_RULE` · `plan_S1` · `plan_S0` · `s1_eligibility`)를 AI 결과 전에 고정한 증거. 대상자 입력(`s1_inputs` · eligible)은 뒤에 추가돼 선행 고정이라 쓰지 않는다 | G1 은 선행 고정 대상이 아닌 입력 계산만 바꾼다. G2 는 태그와 같은지를 사실로만 남긴다 |
| DR-170-c-rule-budget | C_rule = S1 계획 비용 합. 값의 Lock 은 GATE 2 봉인 실행의 일 | G2 예산 상한 |
| `src/measurement/freeze.py` (GATE 1) | 기록은 코드(`record()`)만 쓰고 `locked_by` 는 사람 이름("agent" 등 거부). 정본 파일 sha256. 선행 조건이 하나라도 미충족이거나 **확인하지 않았으면** 거부. 손으로 고치면 해시 대조가 실패 | G3 · G4 형식 — 같은 프로젝트의 봉인 방식을 따른다 |
| `docs/team_boundaries.json` `lead_only` | `config/gate1_lock.yaml` 은 "봉인 기록"이라 리드 전용 | `config/gate2_lock.yaml` 도 같은 이유 |

## 결정

**G1 = B. S1 일수 = KST 날짜 차(t2 날짜 − 마지막 구매 날짜).** 구현: `run_sprint.s1_inputs`(Eligible 의 `eligibility` 와 같은 계산).

- 근거: DR-234 가 Eligible 에서 시각 차를 버린 이유가 그대로다. 정의가 날짜("마지막 구매 후 N일")이고, 시각 차는 하한 쪽 하루를
  뺀다. S1 은 Eligible 안에서만 고르므로(DR-234 P2) 시각 차를 두면 한 고객의 "마지막 구매 후 일수"가 조건마다 다른 단위가 된다.
- 규칙 값(28 · 90일 · 2회 · T3 · 순서)과 `S1_RULE` · `plan_S1` 은 바꾸지 않는다 — 태그와의 본문 대조가 그대로다. 바뀌는 것은
  오케스트레이션의 입력 계산이고, 10/22 기록대로 그것은 선행 고정 대상이 아니었다.
- 영향(정의상): t2 가 KST 자정이면 하한 쪽에 t2 − 28일 날짜에 산 고객이 새로 들어오고(시각 차로는 27.x 일), 상한 쪽(t2 − 90일
  날짜)은 두 방식이 같다. 순서는 규칙 그대로(일수 내림차순, 동률은 customer_id 오름차순)인데 날짜 단위라 동률이 늘어난다. 순서는
  예산이 S1 전원보다 작을 때(S6 의 작은 예산 · What-if)만 배정을 바꾸고, S1 자체는 상한 없음이라 영향이 없다.
- 범위: S1 이 쓰는 값은 실행 루프가 `s1_inputs` 로 덮어쓴 것 하나다. 모델 Feature `recency`(와 그 별칭 열)는 모델 입력이라
  이 결정 밖이고 S1 에 쓰이지 않는다. CLI(`src/main.py`)는 S1 을 계획하지 않는다(S5 예산 배분만).

**G2 = B. 잠그는 것은 세 묶음이다.**

1. **Baseline 규칙 — S1 대상을 정하는 이름.** `strategies.py` 의 `S1_RULE` · `plan_S0` · `s1_eligibility` · `plan_S1` ·
   `within_eligible` · `_missing` · `_as_mapping` · `REQUIRED_SCORES["S1"]`, `run_sprint.py` 의 `ELIGIBLE_MIN_TENURE_DAYS` ·
   `ELIGIBLE_MIN_ORDERS` · `ELIGIBLE_MIN_DAYS_SINCE_PURCHASE` · `_timestamps` · `_kst_dates` · `eligibility` · `s1_inputs`.
   - 지문: 함수는 소스 구간 그대로의 sha256(문서 문자열 · 안쪽 주석 포함 — 한 글자라도 바뀌면 다르다. GATE 1 의 파일 해시와 같은
     엄격함), 리터럴 상수는 값의 정규 JSON sha256(값이 같으면 같다 — 상수는 값이 곧 동작이다).
   - 태그 `gate2-s1-rule` 과의 대조: 태그에 있는 이름(`S1_RULE` · `plan_S0` · `s1_eligibility` · `plan_S1` 등)이 같은지를
     사실로만 적는다. 같아야 한다는 조건은 두지 않는다 — 10/22 기록이 고정했다고 쓴 범위가 규칙 코드뿐이기 때문이다.
     2026-11-26 대조: `S1_RULE` · `plan_S0` · `s1_eligibility` · `plan_S1` · `_missing` · `_as_mapping` 이 태그와 같다. 나머지는
     태그에 없다(뒤에 추가된 입력 계산 · 상수).
2. **예산 상한.** `strategies.py` 의 `planning_costs`, `run_sprint.py` 의 `C_RULE_DEFINITION` · `plan_costs` ·
   `assignment_planned_cost`(처치별 배정 수 × 고객당 계획 비용 합 — S1 이면 C_rule) · `resolve_budget` 지문(모두 20개 이름)
   + Baseline 실행의 C_rule 값(`budget.c_rule_planned_krw`) ·
   처치 단가(`planning_costs_krw`) · 그 출처. 처치 단가 자체는 GATE 1 경제 파라미터 Lock 대상이라 값만 적는다.
3. **Baseline 결과.** S0 · S1 의 배정 수 · 처치 수 · 계획 비용 · 측정 계층 경제 지표(분기 창), 결과 파일(`run_meta.json` ·
   `strategy_comparison.json`) sha256, 실행 정보(run_id · repo_commit · simulator_commit · seed · 고객 수).
   - 실측 경제 지표 중 **반드시 있어야 하는 것** = `revenue` · `marketing_cost` · `contribution_profit`(`gate2_lock.REQUIRED_MEASURED`
     = `run_sprint.MEASURED_KEYS`, 시험이 대조). 근거: 실행 루프가 이 셋을 `measured_revenue` · `measured_marketing_cost` · `measured_contribution_profit` 으로 비교(`roi.summarize_strategy`)에
     넘기고 비교는 이 값을 가장 먼저 쓴다(`roi.CANDIDATES`). 하나라도 없으면 비교는 시뮬레이터 값이나 계획 비용으로 내려가고, 그러면
     잠근 Baseline 이 측정 계층 실측이 아니다. 나머지 지표(cogs 등)는 상태 그대로 기록만 한다.
   - 허용 상태: 분기의 정식 경제 입력 관측(`economics_input_observation`)이 `ok`, `measured_economics.status` 가 `ok`, 세 지표 각각
     `ok` 이고 유한한 수. `not_run`(교환 묶음 · 읽기 근거 없음) · `failed` · `quality_failed`(분기 창 DQ-09 · DQ-02b 실패 — 값은 남아도
     실행 루프의 `measured_value` 가 꺼내지 않는다, #237) 는 봉인하지 않는다(B-7).

잠그지 않는 것: S2~S6 플래너 · `plan()` 디스패치 · 예산 배분 · What-if — GATE 3 에서 바꿀 수 있다(PRD §84).

**G3 = A.** 기록은 `config/gate2_lock.yaml`, `src/orchestration/gate2_lock.py` 의 `record()` 만 쓴다.

- CLI(RUN_DIR = Baseline 실행의 결과 폴더, TAG = 그 실행의 태그 · 커밋): `python -m src.orchestration.gate2_lock check RUN_DIR --expected-commit TAG` — 조건 · 기록 미리 보기(쓰지 않음). 조건이 하나라도 충족이 아니면 종료 코드 1.
  `record ... --locked-by NAME` — 기록을 쓴다. `verify` — 지금 저장소의 지문을 기록과 대조한다.
- `locked_by` 는 사람 이름이다(GATE 1 과 같은 거부 목록). **에이전트는 `record` 를 실행하지 않는다** — 서명은 광진이 한다(#170).
- `config/gate2_lock.yaml` 을 `team_boundaries.json` `lead_only` 에 넣는다(GATE 1 기록과 같은 이유).
- `verify` 상태: `not_started`(기록 없음) · `match` · `mismatch` · `unreadable`. 지금 잠그는 이름이 기록에 없으면(`not_in_record`)
  대조하지 않은 것이라 `mismatch` 다. GATE 3 동결 · GATE 4 실행 전에 돌린다.

**G4 — 봉인 조건. 모두 충족이어야 기록한다. 확인하지 못한 것(None)도 미충족이다(GATE 1 `can_lock` 과 같다).**

| ID | 조건 | 근거 |
|---|---|---|
| B-1 | 실행 환경 = GATE 1 봉인: 실행 커밋의 `config/gate1_lock.yaml` 이 `FULL_FREEZE`, 또는 아래 「추가 결정(2026-12-01)」 조건을 모두 채운 `PARTIAL_FREEZE`, 기록의 `simulator_commit` = 실행 `provenance.simulator_commit`(어느 쪽이든 없으면 미충족), `LOCKED` 항목마다 GATE 1 공용 계약 `freeze.LockItem` 이 서고(비어 있지 않은 정본 목록 — 경로 문자열 — 과 범위 문장, 아니면 미충족 · 근거에 항목 이름), 그 정본이 **모두** 기록에 해시가 있고(`freeze.verify` 의 "LOCKED 항목의 정본인데 기록에 해시가 없다"와 같은 판정, 항목 목록이 없거나 LOCKED 정본이 없어도 미충족), 기록의 정본 파일(`canonical_files`) 해시 = **실행 커밋**의 그 파일 해시(`freeze.file_sha256`) | PRD 순서 "GATE 1 봉인 → GATE 2", #170 11/13 "GATE 1 봉인 커밋에서", #213 "S0 · S1 Baseline 결과가 GATE 1 봉인 환경(`simulator_commit`)에서 나왔는지" |
| B-2 | `provenance.repo_commit` = 지정한 커밋(태그) | #170 11/05 표 |
| B-3 | `require_clean = true` · `repo_worktree_dirty = false` | #170 11/05 표 · DR-262 |
| B-4 | `repo_changed_during_run = false` | #170 11/05 표 |
| B-5 | `provenance.null_reason` 없음 | #170 11/05 표 |
| B-6 | `rct.arm_counts` T0 ≥ 10,000 · T1~T4 합 ≥ 10,000 | DR-211 FR-05 |
| B-7 | `strategy_S0` · `strategy_S1` 단계 `ok`, 같은 실행(`run_id`)의 `strategy_comparison.json` 이 있고 S0 · S1 상세에 배정 수 · 계획 비용이 있으며, S0 · S1 모두 실측 경제 지표 3종이 허용 상태(G2 3)다 | PRD §83 "S0 · S1 을 실행하고 결과를 저장" · G2 3(잠그는 결과에 실측 경제 지표가 있다) — 측정이 빠진 Baseline 을 잠그면 S1 대비 증분이익의 기준선이 비어 있다 |
| B-8 | `budget.status = ok`, 출처가 C_rule(`--budget-krw` 아님), C_rule = 결과 파일의 S1 계획 비용 = S1 처치별 배정 수 × 처치 단가(`planning_costs_krw`) 합 | DR-170 D2 · D3 — 기록할 C_rule 이 실제 S1 배정에서 나왔는지 원천끼리 대조한다 |
| B-9 | 같은 실행의 분기 간 대조(G5)가 봉인 대상 분기 S0~S6 을 **모두** 대조했고(`complete`) 결과가 같으며, 보고서에 분기마다 내용 검증 근거(`branch_reads[분기].content_verified` · `public_stream_content`, `history_content`)가 있고 그 다이제스트 · 분기 실행 ID 가 같은 실행의 `strategy_comparison.json` 실행 당시 읽기 근거와 같다(4차 리뷰). 분기 실행 ID 는 양쪽 모두 비어 있지 않아야 한다(없는 값끼리는 같은 실행의 증거가 아니다 — #331 후속) | DR-234 반증 조건(6분기) — 다르면 S0 · S1 경제 지표의 모집단이 바뀐다. 빠진 분기가 있으면 판정할 수 없다. 보고서의 결론만 읽으면 내용 대조 전 판이 만든 `same` 이 내용이 바뀐 폴더에서도 통과한다 — 결론과 함께 그 결론을 낸 근거를 요구한다 |
| B-10 | 기록할 지문 = 실행 커밋의 지문(지금 저장소가 실행 커밋과 다르면 거부) | 잠그는 것은 Baseline 을 낸 코드다 |

**G5 = A.** `src/orchestration/branch_invariance.py`(`python -m src.orchestration.branch_invariance RUN_DIR`).

- 대상: (가) 비Eligible(t2) — 분기 창 이벤트가 있는 고객 중 명부(`split_roster.csv`) t2 행 밖, (나) Eligible(t2) 중 어느 분기에서도
  처치 대상이 아닌 고객(분기별 배정 파일).
- 고객별 [t2, end) 이벤트 수 · 유형별 수 · purchase 수 · purchase `order_amount` 합을 기준 분기 S0 과 다른 분기 모두에 대조한다.
  모든 분기 · 모든 고객이 같으면 `same`, 하나라도 다르면 `differs` — 그때 B-9 미충족이고 DR-234 P3 를 다시 본다(측정 계층 수치를
  Eligible 로 좁힌다).
- 대조할 분기 = 실행 루프가 만드는 분기 전부(`run_sprint.STRATEGIES` = S0~S6, 시험이 대조). S6 은 #305 에서 같은 t2 스냅샷의 분기가 됐다
  (DR-305 D6 — S6 − S1 을 처치 선택 몫으로 읽으려면 같은 이력에서 출발해야 한다). 하나라도 단계가 `ok` 가 아니거나 배정 파일 · 원본이 없으면 `incomplete` 와 빠진 분기 · 사유 — 있는 분기만으로 `same` 을 내지
  않는다. 명부가 없으면 `not_run`. 결과에 `run_id` 를 싣는다(B-9 가 같은 실행인지 대조).
- **원본이 실행 당시와 같은지 다시 대조한다.** 경로가 있다는 것만으로는 파티션이 빠졌는지 모른다. 분기마다:
  1. 같은 실행의 `strategy_comparison.json` 에 남은 분기 읽기 근거(`event_read_evidence`, 실행 당시 `verify_event_run` 결과)가
     `ok` 이고 실행 ID 가 있어야 한다.
  2. 그 실행 ID 로 `verify_event_run` 을 다시 돌린다 — 실행 기록의 파일 목록 · 다이제스트 · 행 수와 디스크가 같은지, 기록하지
     않은 파티션이 없는지. 실행 루프(`_branch_proof`)처럼 분기 루트만으로 먼저 보고, 안 되면 본선 t2 읽기 근거를 외부 부모로 넘긴다.
  3. 결과 파일에 남은 행 수 · 파일 수 · 파일별 크기가 지금과 같아야 한다(분기 루트의 실행 기록까지 함께 바뀐 경우를 잡는다).
     mtime 은 결과 폴더를 옮기면 바뀌므로 대조하지 않는다 — 내용은 2의 다이제스트가 본다.
  4. 읽은 뒤 파일 크기 · mtime 이 재검증 때와 같아야 한다(실행 루프 `_unchanged_files` 와 같다).
  5. **내용이 실행 당시와 같아야 한다(3차 리뷰).** 실행 루프의 통제된 분기 읽기는 이미 내용 근거를 남긴다 —
     `public_stream_content` = `event_content_digest(본선 t2 행 지문 + 분기 행 지문)`, `history_content` = 본선 t2 행 지문의
     다이제스트(공개 22필드 `event_content_hash`, 행 순서 무관 · 중복 유지). 대조할 때 본선 t2 원본(`event_read_evidence.t2.root`)과
     분기 원본을 같은 함수로 다시 해시해 둘 다 같아야 한다. 분기 행 지문은 서명을 만드는 **같은 한 번의 읽기**에서 낸다(대조한 행과
     센 행이 다를 틈이 없다). 근거가 없거나(통제된 분기 읽기가 아닌 읽기) 본선 원본 경로를 모르면 대조할 수 없으므로 `incomplete`.
     2 · 3 만으로는 지금의 디스크와 지금의 실행 기록이 서로 맞는지 · 크기만 본다 — 같은 크기로 값만 바꾸고 실행 기록을 다시 쓰면
     통과했다. 새 해시를 결과에 더 남기지 않고 이미 있는 근거를 쓴 이유: 실행 루프가 분기 읽기를 받아들일 때 쓴 바로 그 값이라
     기준이 둘이 되지 않고, 결과 파일 형식을 바꾸지 않는다. 본선 원본은 t2 뒤로 쓰이지 않는다(분기는 각자 `branches/S0~S6/raw` 로
     복원 · 진행한다) — 그래서 본선 다이제스트를 다시 낼 수 있다.
  하나라도 어긋나면 그 분기는 `incomplete` 다. 근거: `src/decision/observation_contract.verify_event_run` 이 실험 입력 검증의 단일
  구현이고(#179), 실행 루프도 같은 함수로 분기 읽기를 받아들였다 — 대조 때 다른 기준을 쓰면 실행 때 받아들인 원본과 대조한 원본이
  다를 수 있다.
- **`same` 보고서는 내용 검증 근거를 싣고, B-9 는 그 근거를 읽는다(4차 리뷰).** 대조 명령은 5 를 통과한 분기에만
  `branch_reads[분기]` 에 `content_verified: true` · `public_stream_content` 를, 보고서에 `history_content` 를 쓴다. B-9 는
  `branch_invariance.report_evidence_problems` 로 분기마다 그 근거가 있는지, 다이제스트 · 분기 실행 ID 가 같은 실행의
  `strategy_comparison.json` 근거(대조 명령과 같은 `reads_in_comparison`)와 같은지 본다 — 근거가 없거나 어긋나면 미충족이고
  사유에 분기를 적는다. 대조 명령을 다시 돌리면 고칠 수 있는 상태라 "확인 못 함"이 아니라 미충족으로 둔다. 이 대조는 보고서를
  만든 **뒤**에 원본이 바뀐 것을 보지 못한다 — 그래서 봉인 때는 대조 명령을 돌린 바로 뒤에 `check` · `record` 를 돌리고, 기록이
  보고서와 결과 파일의 sha256(`baseline_results.files`)을 남겨 그 뒤의 교체를 드러낸다(아래 「남은 불확실성」).
- 결과 파일(`branch_invariance.json`)에는 고객 ID 를 넣지 않는다 — 수와 합계만. 근사하지 않는다.

## 기각한 안과 기각 사유

| 안 | 왜 택하지 않았나 |
|---|---|
| G1 A 시각 차 유지 | 정의보다 하루 좁고 Eligible 과 단위가 갈린다(DR-234 와 같은 이유). "봉인 대상이라 바꾸지 않는다"(DR-234 당시 사유)는 봉인 전인 지금은 성립하지 않는다 |
| G2 A 파일 전체 해시 | GATE 3 에서 바꿀 수 있는 S2~S6 · 예산 배분 코드가 같은 파일에 있다 — GATE 3 작업마다 봉인이 깨져 대조가 의미를 잃는다 |
| G2 C 태그만 | 태그는 규칙 코드의 선행 고정 증거다. 입력 계산(`s1_inputs` · `eligibility`) · C_rule 값 · 결과를 담지 않는다 |
| G3 B 사람이 쓰는 문서 | 손으로 옮기면 값이 틀려도 모른다 — GATE 1 이 코드 기록을 택한 이유와 같다 |
| G5 B 합계만 | 고객 사이의 증감이 상쇄되면 같아 보인다. DR-234 는 고객별로 대조했다 |
| 분기 간 대조를 참고로만(봉인 조건에서 뺀다) | 다르면 측정 계층 수치의 모집단이 바뀌어 S0 · S1 경제 지표가 달라진다 — 그 결과를 잠글 수 없다 |
| 지문을 실행 뒤 지금 저장소에서 계산 | 실행과 서명 사이에 다른 PR 이 들어오면 Baseline 을 내지 않은 코드를 잠그게 된다(B-10) |

## 노출 기록

- S1 · AI 비교 결과는 개발 실행(11/16 사전 실행 CLI 요약, 11/17 시연 실행 대시보드 — DR-170-c-rule-budget 「노출 기록」)에서 봤다.
  **일수 단위별 S1 결과나 비교는 어느 실행에서도 내 보지 않았다.** G1 은 정의(DR-234 와 같은 해석)만으로 정했다.

## 이 결정이 틀렸다면 어떻게 드러나나

- **G1:** PRD §60 의 "마지막 구매 후 28~90일"을 시각 기준으로 읽어야 할 근거(예: 실제 캠페인 도구의 판정 방식 자료)가 나오면 틀렸다.
  봉인 전이면 고치고, 봉인 뒤면 해제 절차(사용자 승인 · Baseline 재실행)를 탄다.
- **G2 범위가 좁았다:** GATE 3 · 4 실행의 S1 배정 수가 같은 seed · 같은 판의 Baseline 과 다른데 `verify` 가 `match` 면, 잠그지 않은
  코드가 S1 대상을 바꾼 것이다. 그 이름을 더하고 기록 판을 올린다.
- **G2 범위가 넓었다:** GATE 3 작업이 잠근 이름을 고쳐야 하면(예: Eligible 정의 결함) 넓었던 것이다. 그때도 조용히 고치지 않고
  해제 절차를 탄다.
- **G5:** 5만 명에서 `differs` 면 DR-234 P3 기각이 틀렸다(DR-234 반증 조건).
- **B-6:** `arm_counts` 가 미달이면 DR-211 비율 가정이 틀렸다 — DR-211 대로 고객 수를 다시 계산한다.

## 민감도

- **G1 하한 하루:** 날짜 기준 28~90일은 63일, 시각 기준은 사실상 62일이다. 마지막 구매일이 구간 안에 고르게 퍼져 있다고 가정한
  산술로 S1 대상이 약 1/62 ≈ 1.6% 늘고 C_rule 도 같은 비율로 는다(실측 아님). AI 예산도 C_rule 이라 같은 비율로 움직인다
  (DR-170-c-rule-budget 민감도와 같은 구조).
- **G2 지문 방식:** 잠근 함수의 문서 문자열이나 주석만 고쳐도 `mismatch` 다. 봉인 뒤 그 이름을 손대지 않는 것이 규칙이라 엄격한
  쪽을 택했다.
- **B-6 10,000:** FR-05 고정값이다.

## 리뷰 반영(2026-11-26, PR #327 광진 리뷰 — `166e71e` 에서 찾은 반례)

| 리뷰 | 반례 | 바꾼 것 |
|---|---|---|
| B-9 는 봉인 대상 분기가 모두 확인된 경우에만 | 6분기 중 다른 S2 의 원본을 빼면 `differs` 가 `same` 이 됐다. 미실행 분기는 건너뛴 목록에도 없었다 | G5 · B-9 — 필수 분기(S0~S5) · 단계 `ok` · `complete` · 같은 `run_id` |
| B-1 은 실제 실행 환경이 GATE 1 봉인과 일치하는지 | GATE 1 기록을 둔 채 기록에 든 경제 설정만 바꾼 커밋에서 B-1 이 통과했다 | B-1 — `simulator_commit` 대조 · 정본 해시를 실행 커밋 기준으로 |
| Baseline 결과 파일과 C_rule 원천 | `strategy_comparison.json` 이 없어도 `check` 가 0 이었고, 결과 파일의 S1 계획 비용만 바꿔도 B-8 이 통과했다 | B-7 · B-8 — 결과 파일 · S0 · S1 상세 · C_rule 원천 대조, 기록 시 결과 파일 해시가 없으면 거부 |
| 지문이 실제 합산식과 필수 이름 전체를 | `run()` 안 합산식만 바꿔 C_rule 이 21,090원에서 31,090원이 돼도 B-10 · `verify` 가 통과했다. 기록에서 이름 하나를 빼도 `verify` 가 `match` 였다 | 합산식을 `assignment_planned_cost` 로 떼어 잠근다(S2~S6 범위는 그대로). 필수 이름이 기록에 없으면 `mismatch` |

### 2차(2026-11-27, `04e0a34` 에서 찾은 반례)

| 리뷰 | 반례 | 바꾼 것 |
|---|---|---|
| 분기 원본은 존재 여부와 함께 실제 파티션의 완전성까지 | 단계 · 원본 경로가 모두 살아 있는 채 S2 에서 비Eligible 고객의 차이가 든 파티션 하나만 빼면 `differs` 가 `same` · `complete` 가 됐고 `check` 가 0 이었다 | G5 — 결과 파일의 분기 읽기 근거 · `verify_event_run` 재검증 · 파일 목록 · 크기 · 행 수 대조, 어긋나면 `incomplete`(B-9 미충족) |
| B-1 은 GATE 1 LOCKED 항목이 요구하는 해시도 모두 | LOCKED 항목의 정본 둘 중 경제 설정의 해시 하나만 기록에서 빠진 GATE 1 기록에서 `freeze.verify` 는 `mismatch` 였는데 B-1 은 통과했다 | B-1 — 대조 대상 = 기록의 `canonical_files` ∪ LOCKED 항목의 정본, 기록에 해시가 없으면 미충족. 항목 목록이 없거나 LOCKED 정본이 없어도 미충족 |
| 실측 경제 지표가 생성되지 않은 Baseline 을 B-7 에서 | 교환 묶음을 받지 못해 `branch_economics` 가 `not_run` 이고 S1 실측 값이 `{}` 여도 `check` 가 0 이었다 | G2 3 · B-7 — 필수 지표 3종 · 허용 상태를 정하고 S0 · S1 모두 검사 |

### 3차(2026-11-28, `0199c80` 에서 찾은 반례)

| 리뷰 | 반례 | 바꾼 것 |
|---|---|---|
| B-9 는 원본의 **내용**을 실행 당시 근거와 대조 | S2 주문액만 12,500원 → 12,000원으로 바꾼 같은 크기의 파티션과 그 내용에 맞춘 실행 기록을 두니, 실행 당시 `strategy_comparison.json` 을 그대로 두었는데도 `differs` 가 `same` 이 되고 `check` 가 0 이었다 | G5 5 — 실행 당시 `public_stream_content` · `history_content` 를 본선 · 분기 원본에서 다시 계산해 대조, 어긋나거나 근거 · 본선 경로가 없으면 `incomplete`(B-9 미충족) |
| B-1 은 LOCKED 항목마다 정본 목록을 | 한 LOCKED 항목의 목록만 빼고 다른 항목의 정본과 일치하는 해시를 남기면 B-1 이 통과했다(`canonical_files or ()` 가 그 항목을 건너뛰었다) | B-1 — LOCKED 항목마다 `freeze.LockItem` 을 세운다: 목록 없음 · 빈 목록 · 문자열 · 경로가 아닌 원소 · 범위 문장 없음이면 미충족(항목 이름) |

### 4차(2026-11-28, `27adb5e` 에서 찾은 반례)

| 리뷰 | 반례 | 바꾼 것 |
|---|---|---|
| B-9 는 내용 검증 근거를 갖춘 보고서만 통과 | S2 주문액을 같은 크기로 바꾸고 실행 기록을 다시 쓴 폴더에 직전 `0199c80` 대조 명령이 만든 `same` 보고서(내용 근거 없음)를 두니, `_invariance_check` 가 `status` · `result` · `complete` · 분기 목록 · `run_id` 만 읽어 `check` 가 0 이었다(새 대조 명령으로 보고서를 갱신하면 1) | G5 · B-9 — 분기마다 `content_verified` · 내용 다이제스트 필수, 보고서 다이제스트 · 분기 실행 ID = 같은 실행 `strategy_comparison.json` 의 실행 당시 근거(`report_evidence_problems`, 결과 파일은 대조 명령과 같은 `reads_in_comparison` 으로 읽는다). 어긋나면 미충족(분기 · 사유) |

결과(실측)를 보고 바꾼 것이 아니다 — 합성 반례로 드러난 검사의 빈틈이다. 각 반례는 시험(`tests/test_strategy_gate2_lock.py` ·
`tests/test_strategy_branch_invariance.py`)으로 남겼다.

### 승인 리뷰의 비차단 의견(2026-11-30, `3e83853` — #331 후속 커밋에서 반영)

| 리뷰 | 반례 | 바꾼 것 |
|---|---|---|
| 분기 실행 ID 누락도 거부 | 보고서와 결과 파일 양쪽에서 같은 분기의 실행 ID 만 함께 빠진 합성 사례가 `None == None` 으로 B-9 를 통과했다 | G5 · B-9 — `report_evidence_problems` 가 분기 실행 ID 를 대조하기 전에 양쪽 모두 비어 있지 않은 문자열인지 본다. 한쪽 · 양쪽 누락, 빈 문자열은 미충족(분기 · 사유). 시험 `test_b9_branch_run_ids_must_both_exist` |

### 5차(2026-11-30, `6a8f6c0` 에서 찾은 반례 — 아래 「추가 결정」)

| 리뷰 | 반례 | 바꾼 것 |
|---|---|---|
| 실행 전 `verify` 를 돌린 커밋 SHA 도 기록 | 합성 봉인 기록으로 실제 CLI 에서 `match` · 종료 코드 0 을 받았는데 출력의 `run_commit` 은 Baseline SHA 였다. 지문 대상 밖의 문서가 달라도 JSON 전체가 같았다 — 다른 커밋에서 받은 `match` 를 붙였는지 알 수 없고, `run_commit` 과 비교하면 Baseline 뒤의 정상 실행을 잘못 뺀다 | 「추가 결정」 절차 1 — `verify` 직전 `git rev-parse HEAD` 전체 SHA(`verify_head`)를 출력과 함께 남기고 `run_commit` 은 대조에 쓰지 않는다. 절차 3 — `verify_head` = `provenance.repo_commit` · `match` · B-3~B-5 조건(`require_clean` · `repo_worktree_dirty` · `repo_changed_during_run` · `null_reason`)을 판정 기록의 수동 확인 조건으로 |

문서(절차)만 바뀌었고 코드 · 시험은 그대로다.

### 6차(2026-11-30, `704191e` 에서 찾은 반례 — 아래 「추가 결정」 절차 1 · 3)

| 리뷰 | 반례 | 바꾼 것 |
|---|---|---|
| `verify` 당시 worktree 가 깨끗했다는 근거도 남긴다 | `verify` 는 그 순간의 worktree 파일을 읽는다(`fingerprints(worktree_reader(root))`). 절차 3 의 `repo_worktree_dirty = false` 는 **본 실행 시작** 때의 증거다. 같은 HEAD 에서 커밋 전 변경이 있는 채로 `verify` 가 `match` · 0 을 내고, 본 실행이 `--require-clean` 으로 거부된 뒤 변경을 정리하고 그 `match` 를 재사용하면 `verify_head` 와 실행 출처 조건이 모두 맞는다. 광진이 합성 입력으로 실제 CLI · 출처 함수를 돌려, 같은 SHA 의 깨끗한 상태에서 다시 돌린 `verify` 는 `resolve_budget` 지문 `mismatch` · 1 임을 재현했다 | 절차 1 — `verify` 직전 상태 조회(DR-262 와 같은 기준) 명령 · 종료 코드 · 출력을 `verify_head` · `verify` 출력과 한 묶음으로 남긴다. 실행이 거부돼 worktree 를 정리했거나 checkout · 파일을 바꿨으면 절차 1 부터 다시 한다(이전 출력 재사용 금지). 절차 3 — 상태 증거 조건 + **판정 재확인**(판정하는 사람이 `repo_commit` 을 새 worktree 에 깨끗하게 체크아웃해 `verify` 를 다시 돌린다) |

문서(절차)만 바뀌었고 코드 · 시험은 그대로다.

### #342 리뷰(2026-12-02, `2c7cfdc` — 아래 「추가 결정(2026-12-01)」 근거 2 · H-B1P · 수용 범위)

| 리뷰 | 반례 | 바꾼 것 |
|---|---|---|
| B-1 의 실행 시점 검증과 봉인 이후 변경 감지를 구분 | `collect` 는 GATE 1 기록과 대조할 정본을 실행 커밋에서 읽는다. 합성 입력에서도 현재 파일을 읽는 호출 없이 통과했다. 그 뒤 현재 브랜치의 측정 정본만 바뀌어도 같은 실행의 B-1 은 충족이다 | 근거 2 를 셋으로 나눴다 — 실행 당시 일관성(B-1) · Baseline 뒤 정본 변경(현재 트리 GATE 1 대조, 명령 추가) · 두 지문 범위 밖(DR-226 H2 · H5). H-B1P 의 평가 수단을 현재 트리 GATE 1 대조로 고쳤다 |
| 부분 봉인 수용과 Plan v3.0 미충족 항목 기록 | PRD §82 · SRS FREEZE-001 이 요구하는 항목 확정을 정본 해시 일치가 채우지 않는다 | 「부분 봉인의 수용 범위와 남은 Plan 요구」 — 승인 범위 셋(GATE 1 · B-1 · 예외), 채우지 못한 항목, 정식 실행에 남는 것. `SERVICE v1` 은 요구하지 않는다(리뷰 그대로) |

문서만 바뀌었고 코드 · 시험은 그대로다.

## 추가 결정(2026-11-30) — 실행 기록에 `verify` 를 싣지 않는다

「남은 불확실성」 첫 항목(GATE 3 동결 전에 정하기로 한 것)의 결정이다.

**결정:** 실행 루프는 `gate2_lock verify` 결과를 `run_meta` 에 쓰지 않는다. 대신 GATE 3 · 4 정식 실행마다 아래 절차를 지키고,
그 기록(PR 본문 · 「봉인 실행 뒤 기록」과 같은 자리)을 판정의 입력으로 삼는다.

1. **실행 전 — 상태 · 검증한 커밋 · `verify` 를 한 묶음으로 캡처한다.** 태그한 커밋을 체크아웃한 worktree 에서 아래 세 명령을
   이 순서로 이어서 돌리고, 셋의 명령 · 종료 코드 · 출력 전체를 함께 남긴다. 실행 전에 돌리는 것은 `mismatch` 인 3시간 실행을
   시작 전에 거르기 위해서다.
   1. **상태 조회** — `git status --porcelain=v1 -z --untracked-files=all --ignore-submodules=all`. DR-262 의 `repo_state()` 와
      같은 기준(추적 파일 변경 · `.gitignore` 밖 새 파일, 서브모듈 제외)이다. 종료 코드 0 이고 출력이 **0바이트**여야 깨끗하다.
   2. **`verify_head`** — `git rev-parse HEAD` 의 **전체 SHA**.
   3. **`verify`** — `python -m src.orchestration.gate2_lock verify`.

   `verify` 는 그 순간의 worktree 파일로 지문을 낸다(`fingerprints(worktree_reader(root))`). 그래서 상태 조회가 없으면 커밋 전
   변경 위에서 받은 `match` 와 커밋 그대로에서 받은 `match` 를 기록에서 구분할 수 없다(6차 리뷰). `verify` 출력의 `run_commit` 은
   **봉인 당시 Baseline 커밋**이지 검증한 커밋이 아니다 — 대조에 쓰지 않는다(5차 리뷰). `verify` 출력에는 검증 시점 HEAD 가 없고,
   지문 대상 밖의 파일이 달라도 출력 전체가 같다. 그래서 SHA 를 따로 잡지 않으면 다른 커밋에서 받은 `match` 를 붙였는지 기록에서
   알 수 없다.

   **다시 하는 경우.** 묶음을 남긴 뒤 본 실행 시작 전에 worktree 를 건드렸으면 — `--require-clean` 거부로 변경을 정리했거나,
   checkout 을 바꿨거나, 파일을 고쳤으면 — 이전 묶음을 버리고 1 부터 다시 한다. 이전 `verify` 출력을 재사용하지 않는다.
2. **실행 — 같은 worktree 에서 `--require-clean` 으로 돌린다**(DR-262).
3. **실행 뒤 — 판정 기록에 적는 수동 확인 조건.** GATE 3 · 4 에서는 Baseline `check` 의 B-2~B-5 가 자동으로 돌지 않는다. 그래서
   그 실행의 `run_meta.provenance` 를 보고 아래를 **모두** 확인해 적는다.
   - 절차 1 묶음의 상태 조회가 있고, 종료 코드 0 · 출력 0바이트다. 없거나, 조회에 실패했거나, 출력이 있으면 미충족이다
   - `verify_head` = `provenance.repo_commit`(둘 다 전체 SHA — 시작 때 HEAD, DR-262)
   - `verify` 의 `status` = `match`(종료 코드 0)
   - **판정 재확인** — 판정하는 사람이 `provenance.repo_commit` 을 새 worktree 에 체크아웃하고(`git worktree add --detach` 에 새 경로와
     `repo_commit` 전체 SHA 를 넘긴다), 그 자리에서 절차 1 의 세 명령을 다시 돌려 상태 조회 0바이트 · `rev-parse HEAD` = `repo_commit` · `verify`
     `match`(종료 코드 0)를 받는다. 이 출력도 판정 기록에 붙인다. 실행 쪽 기록이 어떻게 만들어졌든 지문은 **커밋 그대로**에서
     다시 계산되므로, 커밋 전 변경 위에서 받은 `match` 를 재사용한 경우가 여기서 `mismatch` 로 드러난다(6차 리뷰)
   - `require_clean = true` · `repo_worktree_dirty = false`(B-3 과 같은 조건)
   - `repo_changed_during_run = false`(B-4). 실행 중 HEAD 가 바뀌면 시작 SHA 와 `match` 가 맞아도 `true` 다. 끝 상태를 읽지 못하면
     `null` 이고, 그것도 충족이 아니다
   - `provenance` 에 `null_reason` 이 없다(B-5)

   상태 조회 · `verify_head` · `verify` 출력 · 판정 재확인 출력 중 하나라도 빠졌거나 위 조건 중 하나라도 어긋나면 그 실행은
   GATE 3 · 4 판정에 쓰지 않는다. 상태 증거와 판정 재확인을 둘 다 두는 이유: 앞의 것은 3시간 실행을 시작하기 전에 거르고,
   뒤의 것은 실행 쪽 기록을 믿지 않고 커밋만으로 다시 확인한다. Baseline 뒤
   커밋에서 돈 정상 실행은 `run_commit`(Baseline 커밋)과 달라도 위 조건을 모두 채우면 쓴다.

**근거:**

1. **새 정보가 없다.** `verify` 는 그 커밋의 소스와 `config/gate2_lock.yaml` 만으로 정해진다(`fingerprints(worktree_reader(root))` 를
   기록과 대조하고 실행 결과는 읽지 않는다). 정식 실행 기록에는 이미 `provenance.repo_commit` · `repo_worktree_dirty = false` ·
   `repo_changed_during_run = false` · `require_clean = true` 가 남는다(DR-262). 그래서 같은 값을 언제든 다시 낼 수 있다.
   다만 그 대조의 열쇠는 **검증한 커밋**이다 — `verify` 출력에는 없으므로 절차 1 에서 따로 캡처한다.
2. **값이 달라질 수 있는 경우는 이미 정식 실행이 아니다.** 커밋 전 변경이 있으면 worktree 지문이 커밋과 다를 수 있다. 그런 실행은
   B-3 · DR-262 로 봉인 · 판정 실행에서 빠진다.
3. **지금 실행 루프를 또 고치는 비용.** `run_sprint.py` 는 리뷰 대기 PR 셋(#327 · #329 · #331)이 함께 고치고 있다. GATE 3 동결 직전에
   하나를 더 얹으면 리뷰 · 재승인이 늘어난다. 잠근 이름의 지문은 바뀌지 않지만 그 확인도 리뷰 몫이 된다.

**기각한 안:**

| 안 | 장점 | 기각 사유 |
|---|---|---|
| B. `run_meta` 에 `verify` 결과를 싣는다(막지 않음) | 결과 폴더만 보고 GATE 2 일치 여부를 안다 | 근거 1 대로 중복이고 근거 3 의 비용이 든다. 대시보드나 S8 이 결과 폴더만으로 GATE 2 상태를 보여야 할 때 다시 본다 |
| C. `mismatch` 면 정식 실행을 시작 전에 막는다 | 잠근 이름을 잘못 바꾼 실행을 시작 전에 막는다 | Baseline 은 기록 전이라 `not_started` 다. Baseline 을 예외로 두는 분기와 정식 · 개발 구분 옵션이 하나 더 는다. 실행 전 `verify` 로 같은 실수를 같은 시점에 잡는다 |

**가설 H-G6(결과 전, 2026-11-30):** GATE 3 · 4 정식 실행마다 상태 조회 · `verify_head` · `verify` 출력(`match`) 묶음, 판정 재확인
출력, 절차 3 의 수동 확인 조건이 기록에 붙고, 조건이 하나라도 어긋난 실행을 판정에 쓰는 일이 없다. **평가:** GATE 3 동결 기록과 GATE 4 기록을 볼 때 확인한다.
하나라도 빠졌거나 어긋난 실행을 썼으면 기각한다. 그때는 C(시작 전 차단)로 바꾸고 이 절에 적는다.

## 추가 결정(2026-12-01) — B-1 은 조건부 부분 봉인을 받는다

**무엇이 문제였나.** GATE 1 은 11/30 에 부분 봉인(`PARTIAL_FREEZE`)으로 서명됐고 12/01 에 병합됐다(#334 merge commit `5a09dd8`).
시뮬레이터 4종은 `LOCKED`, 이벤트 스키마 · 경제 규칙은 `PENDING`, 이탈 정의 · KPI 정의는 `PARTIAL` 이다. 그런데 B-1 은 `FULL_FREEZE`
만 받았다. 그래서 이 봉인에서 나온 Baseline 은 어떤 경우에도 GATE 2 를 통과할 수 없었다. 리드는 11/29 #163 에서 부분 봉인을
승인했고 #334 도 승인했는데, 두 번 모두 B-1 과 대조하지 않았다(리드 리뷰 누락).

**FULL 로 올릴 수 없는 이유.**
- KPI 정의의 역할 배정(Primary · Guardrail · Secondary)은 결정 D-4 로 GATE 2 의 일이다. 그래서 GATE 2 를 통과해야 FULL 이 되고,
  FULL 이어야 GATE 2 를 통과하는 순환이 된다.
- 이탈 임계값 28/42/60 은 확인 seed 실측에서 기준을 충족하지 못했다(`met=false`). 후속은 #341 이고, 적용은 최종 평가 뒤로 11/16 에
  합의했다.
- 경제 규칙은 AI 투자 비용 추정치(A-AI-INVESTMENT 미결)와 환불 미차감(A-REFUND) 가정이 남아 `PENDING` 이다.

**결정.** B-1 은 `FULL_FREEZE` 와 함께, 아래를 **모두** 채운 `PARTIAL_FREEZE` 를 받는다. B-1 의 나머지 대조(LOCKED 항목마다 정본 목록 ·
그 정본의 해시 · 기록 정본 해시 = 실행 커밋 해시)는 그대로다.

1. 시뮬레이터 4종(GATE 1 `freeze.SIMULATOR_LOCK_ITEMS` — `CUSTOMER_PERSONA_v1` · `HIDDEN_TRAIT_RULE_v1` · `BEHAVIOR_RULE_v1` ·
   `TREATMENT_RESPONSE_v1`)이 모두 `LOCKED` 다. Baseline 의 고객 · 행동 · 처치 반응 세계가 고정됐다는 뜻이다.
2. 측정 정본 4개(`GATE1_PARTIAL_HASHED` — `src/measurement/schema.py` · `config/economic_config.yaml` · `docs/event_schema.md` ·
   `docs/measurement_contract.md`)가 기록에 해시가 있다. 실행 커밋의 해시와 같은지는 기존 B-1 대조가 본다. 그래서 상태가
   `PENDING` · `PARTIAL` 인 측정 항목도 **내용**은 해시로 고정된다.
3. 기록의 `simulator_commit` = 실행의 `simulator_commit`(기존 B-1).
4. `LOCKED` 가 아닌 항목(이름 · 상태 · 범위 문장)을 GATE 2 기록 `gate1_lock.not_locked` 에 옮기고, `check` 의 B-1 근거 줄에도
   적는다.

`FULL_FREEZE` · `PARTIAL_FREEZE` 가 아닌 선언은 지금처럼 미충족이다.

**결과 전 변경이다.** 이 결정은 Baseline 실행(`SP-20261201-202413-2de9fbc0`, 태그 `gate1-sealed` = `ac9dbe3`, 12/01 20:24 시작)을
시작한 뒤에 썼다. 하지만 결과를 보기 전이고, 실행은 `gate2_lock` 을 부르지 않는다. 바꾼 것은 GATE 1 상태를 받는 조건이지 Baseline
결과 값의 기준이 아니다. B-10 이 대조하는 잠그는 이름(`strategies.py` · `run_sprint.py`)은 건드리지 않았다. 그래서 이 변경이 병합된
뒤의 체크아웃에서 그 실행 폴더에 `check` 를 다시 돌릴 수 있다.

**근거:**

1. PRD 순서 "GATE 1 봉인 → GATE 2"가 요구하는 것은 Baseline 을 만든 **세계와 계약이 고정됐다**는 것이다. 세계는 시뮬레이터 4종과
   `simulator_commit` 이고, 계약은 측정 정본 해시다. 조건 1~3 이 둘 다 대조한다.
2. `PENDING` · `PARTIAL` 인 이유는 내용이 흔들려서가 아니라, 확정 절차나 근거가 남아서다(경제 규칙 가정 · 이탈 임계값 실측 ·
   GATE 2 에서 할 KPI 역할 배정). 내용은 해시로 고정돼 있다. 다만 어느 검사가 어떤 변경을 잡는지는 셋으로 나뉜다(12/03 고침,
   #342 리뷰).
   - **실행 당시 일관성 — B-1.** `collect` 는 GATE 1 기록과 대조할 정본 바이트를 **Baseline 의 실행 커밋**에서 읽는다
     (`gate1_canonical_at`). 그래서 B-1 이 보이는 것은 "Baseline 이 봉인된 계약으로 돌았다"뿐이다. 그 뒤 현재 브랜치의 정본이
     바뀌어도 같은 실행의 B-1 은 그대로 충족이다.
   - **Baseline 뒤 정본 변경 — 현재 트리에 대한 GATE 1 대조.** GATE 1 `freeze.verify` 를 현재 worktree 파일로 돌린다(아래 명령.
     게시 V6 과 같은 함수다). GATE 1 기록의 정본 5개(측정 정본 4개 + `config/simulator_config.yaml`) 중 하나라도 기록 해시와
     다르면 `mismatch` 다(FREEZE-003). GATE 2 `verify` 는 S1 · 예산 잠금 이름의 지문만 보므로 이 변경을 잡지 않는다.
   - **두 지문 범위 밖의 변경 — 이 DR 의 검사로는 잡지 않는다.** GATE 1 정본도 GATE 2 잠금 이름도 아닌 파일(예: `src/decision/**`
     의 다른 모듈)이 바뀌면 둘 다 `match` 다. 이것은 GATE 3 동결 경로 diff(DR-226 H2 의 `git diff --quiet ac9dbe3 gate3-frozen`)와
     동결 뒤 병합 금지(DR-226 H5)가 막는다.

   ```bash
   # 현재 트리에 대한 GATE 1 대조 — 대조할 커밋을 깨끗하게 체크아웃한 worktree 의 저장소 루트에서. match 가 아니면 멈춘다
   $PY -c "from src.measurement.publish import build_freeze_status as b; print(b()['verification'])"
   ```

   12/03 B-1 수정 브랜치(`2c7cfdc` — 정본 5개는 `ac9dbe3` 과 같다)에서 돌려 `match` 를 받았다.
3. 남은 가정을 GATE 2 기록에 옮겨 두면, GATE 4 결과를 해석할 때 무엇이 가정인지 기록만 보고 알 수 있다. 최종 보고서의 한계 절에도
   이것을 쓴다.

**기각한 안:**

| 안 | 장점 | 기각 사유 |
|---|---|---|
| GATE 1 을 FULL 로 다시 서명 | B-1 을 고치지 않는다 | KPI 역할 배정이 순환하고(D-4), 이탈 임계값은 `met=false` 다 — 근거 없이 `LOCKED` 로 적는 것이 된다 |
| B-1 에서 선언을 보지 않는다 | 코드가 가장 짧다 | 무엇이 잠기지 않았는지가 기록에서 사라지고, 시뮬레이터 4종이 `PENDING` 인 기록도 통과한다 |
| GATE 2 를 GATE 1 FULL 뒤로 미룬다 | 원래 순서 그대로다 | 12/03 리허설판 · 12/10 발표 전에 GATE 3 · 4 를 할 수 없다. 이탈 임계값 적용은 이미 최종 평가 뒤로 합의했다(11/16) |

**가설 H-B1P(결과 전, 2026-12-01 · 12/03 범위 고침):** 부분 봉인으로 받은 Baseline 의 계약을 뒤에서 흔들 수 있는 경로는 GATE 1
정본 5개의 내용 변경이고, 그 변경은 **현재 트리에 대한 GATE 1 대조**(근거 2 의 명령)로 모두 드러난다. B-1 은 실행 당시 일관성만
보이므로 이 가설의 평가 수단이 아니다. 두 지문 범위 밖의 변경은 이 가설이 다루지 않는다(DR-226 H2 · H5 몫). **평가:** GATE 3 동결
태그(`gate3-frozen`)를 만들기 전과 GATE 4 실행 직전에, 그 커밋을 깨끗하게 체크아웃한 worktree 에서 근거 2 의 명령을 돌려 출력과
커밋 SHA 를 남긴다. 그 사이 정본 5개 중 하나라도 바꾼 PR 이 병합됐는데 `match` 였으면 기각한다. 그때는 GATE 1 대조 대상과
`GATE1_PARTIAL_HASHED` 를 고치고 이 절에 적는다.

**부분 봉인의 수용 범위와 남은 Plan 요구(12/03 추가, #342 리뷰).** 정본 해시 일치는 당시 계약을 재현할 근거다. 항목이 확정됐다는
근거는 아니다. 그래서 누가 무엇을 받아들였는지와 Plan 의 무엇이 남았는지를 따로 적는다.

| 범위 | 받아들인 것 | 근거 |
|---|---|---|
| GATE 1 부분 봉인(#163 · #334) | 시뮬레이터 4종 `LOCKED`, 이벤트 스키마 · 경제 규칙 `PENDING`, 이탈 정의 · KPI 정의 `PARTIAL`, 서비스 `OUT_OF_SCOPE` 인 `PARTIAL_FREEZE` 기록 | 리드 11/29 [#163 답](https://github.com/72offsuit/AI_ROI/issues/163#issuecomment-7258968188) · 11/30 [#334 승인](https://github.com/72offsuit/AI_ROI/pull/334#pullrequestreview-6116742094) · 12/01 병합 `5a09dd8` |
| GATE 2 B-1(#342) | 그 기록으로 만든 Baseline 을 조건 1~4 로 받는다. 받는 것은 "세계와 계약이 해시로 고정됐다"이다. `PENDING` · `PARTIAL` 항목이 확정됐다는 뜻은 아니다 | 이 절 |
| Plan 요구 예외 | 아래 미충족 항목을 남긴 채 Baseline · GATE 3 · GATE 4 를 진행한다 | 리드(인성) 12/03 결정. 남은 항목을 채우려면 동결 경로를 고치고 Baseline 을 다시 돌려야 해서 12/05 개발 종료 안에 끝나지 않는다 |

| Plan 요구 | 채우지 못한 항목 | 지금 상태 |
|---|---|---|
| PRD §82 GATE 1 — Baseline 시작 전 "Done" | Product Economics · Event Schema · Churn Rule | 경제 규칙 `PENDING`(가정 남음) · 이벤트 스키마 `PENDING` · 이탈 정의 `PARTIAL`(임계값 실측 `met=false`). 세 정본의 내용은 실행 커밋 해시로 고정돼 있다 |
| SRS FREEZE-001 — Main Experiment 전 9종 Lock | ECONOMIC RULE v1 · EVENT SCHEMA v1 · CHURN DEFINITION v1 · KPI DEFINITION v1 | 위 셋 + KPI 정의 `PARTIAL`(역할 배정 순환, D-4). `SERVICE v1` 은 공용 계약상 커머스 소관이라 이 저장소의 선언 유도에서 빠진다(`OUT_OF_SCOPE`). B-1 조건으로 요구하지 않는다(#342 리뷰) |

정식 Baseline · 후속 Main Experiment 에 남는 것:

- 이번 Baseline(`SP-20261201-202413-2de9fbc0`) · GATE 3 동결 · GATE 4 Final Holdout 결과에는 "GATE 1 부분 봉인 조건부"를 붙인다.
  붙이는 곳은 GATE 2 기록 `gate1_lock.not_locked`, DR-226 「동결 실행 뒤 기록」, 12/10 발표, 최종 보고서 한계 절이다.
- Plan 이 말하는 정식 실행은 네 항목이 `LOCKED` 가 된 GATE 1 재서명(FULL) 뒤의 Baseline 과 Main Experiment 다. 이 프로젝트
  일정(12/05 개발 종료) 안에는 하지 않는다. 한다면 새 Baseline 부터 다시 돌리고, 이번 결과를 고쳐 쓰지 않는다.

## 남은 불확실성

- 실행 기록(`run_meta`)에 `verify` 결과를 자동으로 싣는 것 — 11/30 에 싣지 않기로 정했다(위 「추가 결정(2026-11-30)」, 가설 H-G6).
- 분기 간 대조는 분기 원본(`branches/S0~S6/raw`)을 모두 읽는다. 2차 리뷰 뒤로는 읽기 전에 `verify_event_run` 이 파티션을 한 번 더
  전부 읽는다(행 수 · 다이제스트). 3차 리뷰 뒤로는 본선 t2 원본도 한 번 읽어 행 지문을 낸다(분기 행 지문은 서명과 같은 읽기).
  5만 명 · 7분기(S6 포함, #305)에서 걸리는 시간은 재지 않았다.
- B-9 는 보고서의 내용 근거가 같은 실행의 실행 당시 근거와 같은지까지 본다(4차 리뷰). 보고서를 만든 뒤 원본이 바뀐 것은 `check`
  가 원본을 다시 읽지 않아 보지 못한다 — 봉인 때 대조 명령과 `check` · `record` 를 이어서 돌리는 것으로 막고, 그 순서를 지켰는지는
  기록의 파일 해시와 서명 시각(`locked_at`)으로만 남는다.
- **가설 H-B7(결과 전, 2026-11-27):** 5만 명 Baseline 실행에서 S0 · S1 모두 필수 실측 지표 3종이 `ok` 로 나온다. 근거는 코드
  경로뿐이다 — 교환 묶음이 `ok` 이고 분기 창 품질 검사가 통과하면 `branch_economics` 가 `ok` 를 낸다. 처치가 없는 S0 의
  `marketing_cost` 는 코드상 `ok`(0원)다 — 구성 요소 셋(`economics.message_cost` = 발송 수 × 단가, `coupon_cost` = 쿠폰이 쓰인
  주문만 합산, `campaign_fixed_cost` = 실행 캠페인 수 × 고정비)이 해당 이벤트 0건이면 모두 `ok` 0 을 낸다. 예외는 `coupon_use` 가
  있는데 실제 할인액도 쿠폰 처치 ID 도 없는 주문으로, 그때 `coupon_cost` 가 계산 불가(#108)가 되어 B-7 이 막는다 — S0 세계에 그런
  주문이 생기는지는 실측으로 확인하지 않았다. 광진 3차 리뷰(11/28)가 공용 측정 함수에 정상 무처치 합성 입력을 넣어 실측
  마케팅비 `ok` 0원과 B-7 통과를 확인했다 — 코드 경로의 근거이고 5만 명 실측은 아니다. **평가:** Baseline 실행 뒤 `check` 의 B-7 근거 줄. 하나라도
  `ok` 가 아니면 먼저 원인(교환 묶음 · DQ)을 고친다. 구조적으로 `ok` 가 될 수 없는 지표로 드러나면 그 사실과 근거를 여기 적고 리뷰를
  받은 뒤 필수 목록을 고친다 — 지표 값이 아니라 상태만 보고 정한다.
- B-1 은 GATE 1 기록의 LOCKED 정본 해시가 빠짐없이 있는지까지 본다. 기록 전체의 불변식(9종 · 선언 유도 · 서명 증거)은 다시 보지
  않는다 — 그것은 GATE 1 `freeze.verify`(`gate1_lock_items`)의 몫이고, 봉인 전 GATE 1 `verify` 가 `match` 인지 함께 확인한다.
- t2 가 KST 자정이 아닌 실행에서는 G1 의 상한 쪽도 바뀐다.
- 봉인 날짜는 GATE 1 봉인(#334 병합, 12/01) 뒤 Baseline 실행의 `check` 다. 일정표는 봉인일이 정해진 뒤 고친다.
- 부분 봉인의 측정 정본 목록(`GATE1_PARTIAL_HASHED`)은 #334 기록의 정본과 같게 손으로 적었다. GATE 1 이 정본을 늘리거나 옮기면
  이 목록도 함께 고친다 — 고치지 않으면 새 정본은 부분 봉인 조건에서 빠진다(기록에 해시가 있으면 기존 B-1 대조는 여전히 본다).

## 봉인 실행 뒤 기록

GATE 2 실행 뒤 여기에 적는다 — G5 결과(`same` · `differs`), B-6 `arm_counts`, `check` 결과, 서명자 · 시각 · 실행 커밋. 기록을 본 뒤
위 결정 · 조건을 고치지 않는다.

**기록(2026-12-03).** 위 결정 · 조건은 고치지 않았다.

| | |
|---|---|
| 실행 | `SP-20261201-202413-2de9fbc0` · 커밋 `ac9dbe3`(태그 `gate1-sealed`) · seed 42 · 50,000명 · 12/01 20:24:13 → 23:13:03 KST(2시간 49분) · 종료 0 |
| 실행 전 묶음(「추가 결정(2026-11-30)」 절차 1) | 상태 조회 종료 0 · 0바이트 · `verify_head` = `ac9dbe3` 전체 SHA · `verify` = `not_started`(봉인 전이라 정상) |
| G5 분기 간 대조 | `same` · `complete` · 7분기(S0~S6) · 내용 검증 근거 = 실행 당시 다이제스트 |
| B-6 `arm_counts` | T0 = 12,978 · T1~T4 합 = 12,979(FR-05 각 10,000 이상) |
| B-7 · 가설 H-B7 | S0 · S1 `ok` — **가설대로**(5만 명 실측) |
| `check` | 12/01 main 코드: B-1 만 미충족(`declaration = PARTIAL_FREEZE`), B-2~B-10 충족. 실행을 다시 돌리지 않고 #342(B-1 조건부 부분 봉인, 「추가 결정(2026-12-01)」) 병합 뒤 main `4de6336` 에서 같은 결과 폴더로 B-1~B-10 충족 · 종료 0 |
| 서명 | 광진(`kwung0206`) · 2026-12-03 13:14:19 KST · `config/gate2_lock.yaml`(#345 → main `cf2acd1`, 리드 승인 뒤 병합) |
| 리드 대조 | 동결 worktree 의 결과 폴더로 #345 코드에서 만든 `check --json` 기록 미리 보기와 서명 기록이 `locked_at` · `locked_by` 를 빼고 모든 키 · 값이 같다(차이 0). 서명 뒤 `verify` = `match` |
| GATE 1 | 조건부 부분 봉인 — 결과에 "GATE 1 부분 봉인 조건부"를 표시한다(「부분 봉인의 수용 범위와 남은 Plan 요구」) |
| 봉인일 | 2026-12-03(서명) — 위 「남은 불확실성」의 일정 항목 |
