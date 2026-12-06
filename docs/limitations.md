# 한계 (Limitations) — 스프린트 v0

| | |
|---|---|
| 범위 | 스프린트 v0(`sprint-v0`) 결과 — 실행 루프(#154) · 의사결정 계층(#156) · 시뮬레이터 S4~S6(#160) · 분석/모니터링(D11·D12) |
| 상태 | **GATE 1 조건부 부분 봉인(`PARTIAL_FREEZE`) · GATE 2 봉인(2026-12-03) · GATE 4 정식 판정 보류(관찰 결과).** 근거는 `config/gate2_lock.yaml` · DR-170-gate2-lock 「봉인 실행 뒤 기록」 · DR-226. 결과 JSON 의 `"sealed": false` 는 실행 루프가 모든 결과 파일에 쓰는 상수라 봉인 여부를 말하지 않는다(#147 · #367). *(12/06 갱신 — 전에는 「미봉인 · GATE 2 는 정식 봉인 전」이라고 적혀 있었다)* |
| 작성 원칙 | 수치는 출처(PR 본문 · `docs/research/data_grounding.md`)에 있는 것만 옮긴다. 여기서 새로 재거나 추정한 수치는 없다 |
| 작성 쪽 | 시스템 팀. 시뮬레이터 내부 · 숨김 영역 · ground truth 는 읽지 않았다 — 그래서 **정답 대비 성능이나 잠재결과 기반 수치는 이 문서에 없다** |

결과를 읽기 전에 아래를 먼저 본다. 이 목록에 있는 항목은 "결과가 틀렸다"는 뜻이 아니라 **결과를 어디까지 믿을 수 있는지의 경계**다.

---

## 1. 외부 타당성 — 시뮬레이터 위의 결과다

- 모든 학습 · 평가 · 전략 비교는 **시뮬레이터가 생성한 행동 로그** 위에서 이뤄졌다. 실제 서비스 고객에게 처치를 집행한 결과가 아니다. 성능 · 증분이익 · ROI 는 "생성 모형이 현실과 닮은 만큼만" 현실로 옮겨진다.
- 생성 모수의 외부 근거는 고르지 않다. 대조 35개 항목 중 정량 근거가 있는 것은 23개(정합 16 · 조정 권고 7), 방향 근거만 있는 것 5개, 근거가 없는 것 7개다(`docs/research/data_grounding.md` §1-5). 근거 없음에는 페르소나 구성비와 가격 · 쿠폰 · 피로 · 리뷰 성향 분포가 들어간다.
- 그래서 "유의미성"은 모수가 아니라 **실현 로그가 외부 stylized fact 17개(F1~F17)를 재현하는지**로 보기로 했다(같은 문서 §4). 이 판정의 최신 결과는 `docs/research/realism_report.json` 이 있을 때만 결과 폴더에 실린다 — 없으면 `run_meta.realism_report` 가 `not_run` 이다(#154).
- Sleeping Dog 비율 가드레일(8~15%)은 실데이터로 확인된 값이 아니라 **문헌 기반 가정**이다. 공개 실험 원자료를 세그먼트로 직접 집계했을 때 95% CI 상한이 0 미만인 음수 세그먼트는 0개였다(`data_grounding.md` §1-3).
- 시뮬레이터 쪽이 스스로 적은 한계 중 결과 해석에 걸리는 것: 행동 계수에 외부 출처가 없다는 점, 가드레일 실측이 seed 1~2개 · T0 1~2곳에 한정된다는 점, 이탈률 모집단 정의(직전 42일 구매 고객 vs eligible)가 아직 결정되지 않았다는 점(#160 "한계·미실행"). 이탈률 수치는 **모집단 정의를 함께 적지 않으면 비교하지 않는다.**
- 일부 이벤트 종류(`search` · `return_visit` · `review` · `cs_contact`)는 이 판의 시뮬레이터가 아직 생성하지 않는다(#160). 이 이벤트에 기대는 Feature 는 값이 아니라 결손이다. ANA-005(이탈 직전 CS 문의 빈도)는 이 판에서 의미 있게 계산할 수 없다.

## 2. 봉인 · 기준선

- **봉인 상태(12/06 갱신).** GATE 1 은 조건부 부분 봉인이다 — 결과에 「GATE 1 부분 봉인 조건부」를 함께 적는다(DR-170-gate2-lock 「추가 결정(2026-12-01)」). GATE 2 는 2026-12-03 봉인했다 — Baseline 실행 `SP-20261201-202413-2de9fbc0`(커밋 `ac9dbe3`, 태그 `gate1-sealed`, seed 42 · 50,000명), 광진 서명(#345), 기록 `config/gate2_lock.yaml`. 그보다 앞선 스프린트 실행은 봉인 이전 실행이라 "최종 비교"가 아니다. 봉인 후 `simulator/` 가 바뀌면 Baseline 부터 전 전략을 재실행한다(SRS FREEZE-003).
- **S1(Rule-based) 기준선은 AI 결과 이전에 커밋했고(`ce05a66`, 태그 `gate2-s1-rule`) GATE 2 봉인에 들어갔다** — 기록의 `baseline_rule`(`src/decision/strategies.py` 의 규칙 이름별 지문). 경로는 `src/decision/strategies.py` 로 정했다(#170 · DR-170).
- **C_rule 은 정의 · 계산 코드가 GATE 2 에 잠겼다(12/06 갱신 — 전에는 「정의만 정했고 Lock 하지 않았다」).** C_rule = S1 을 상한 없이 실행한 배정의 계획 비용 합(쿠폰 전량 사용 상한 · 캠페인 고정비 제외)이고 S2~S5 의 예산이다. `--budget-krw` 없이 S1 이 없으면 S2~S5 · What-if 는 `not_run` 이다 — 추정 예산으로 메우지 않는다. `--budget-krw` 를 주면 S1 단계가 실패해도 그 예산으로 돌지만 탐색 실행이다 — C_rule 이 없어 가드레일과 S1 기준 ROI 요약이 `not_run` 이고, S1 대비 정식 비교로 읽지 않는다. 출처는 `strategy_comparison.budget`, 가드레일 `Marketing Cost ≤ C_rule` 대조는 `strategy_details.*.budget_guardrail` 에 남긴다(#170 · DR-170). 잠근 것: 정의와 계산 코드(`budget_cap`: `planning_costs` · `C_RULE_DEFINITION` · `plan_costs` · `assignment_planned_cost` · `resolve_budget`)의 지문과 Baseline 실행(seed 42)의 값 55,459,670원이 기록에 있다. 다른 seed 의 실행은 같은 정의로 그 실행의 S1 배정에서 C_rule 을 다시 계산한다.

## 3. 지표 정의의 근사

- **CLV 는 42일 매출이다.** 12개월 CLV 가 아니다(#154). 이익으로 환산할 근거(마진율)가 측정 계층에 없으면 S4 · S5 의 가치는 매출 기준이고 `run_meta.margin_rate` 에 그렇게 적는다.
- **증분이익은 측정 계층 실측 기여이익으로만 낸다** (#169 · `docs/decisions/DR-169-measured-contribution-profit.md`). 오케스트레이션이 분기마다 시뮬레이터 교환 묶음(`sim.exchange_bundle`)을 받아 측정 계층 `publish.build_kpi_report` 로 기여이익(묶음의 주문 시점 원가로 COGS 차감)을 계산한다. 전략·기준선 어느 한쪽에라도 같은 키의 기여이익이 없으면 **증분이익 · ROI · AI ROI 는 계산 불가**(`incremental_profit_status` 가 사유)이고 `CONTRIBUTION_PROFIT_MISSING` 이 붙는다. 그때만 방향 확인용 `Δ(매출 − 마케팅비)` 를 **별도 필드** `directional_revenue_minus_marketing_vs_S1` 에 싣고 `PROFIT_FALLBACK_REVENUE_BASED` 를 붙인다 — COGS 미차감 · 쿠폰 할인 이중 차감이라 부호도 보장하지 않는다. 매출↑/이익↓ 가드레일은 공통 기여이익 차이가 없으면 `guardrails.revenue_up_profit_down.status = not_run` 이다.
- **분기 창의 금액 대조(DQ-09)는 창의 주문만 대조한다.** 묶음은 계보 전량이라 분기 창 시뮬레이터 purchase 의 주문 ID 로 좁혀 측정 계층 검사에 넘긴다. 같은 주문의 purchase 가 여럿이면 DQ-09 는 마지막 금액만 보므로 주문당 purchase 1건(DQ-02b)을 같은 창 이벤트에 함께 돌린다. 둘 중 하나라도 실패하면 그 분기의 정식 기여이익 · 증분이익 · ROI 가 계산 불가다(`measured_economics.status = quality_failed`). 묶음에만 있고 창 이벤트가 빠진 주문은 잡지 못한다 — 교환 계약에는 `ordered_at` 이 있지만 로더가 돌려주는 `ExchangeOrder` 에 그 필드가 없다(DR-169).
- **전략 비교표의 매출 · 마케팅비 · 기여이익은 분기 창 전 고객**(측정 계층)이고 이탈률 · 이벤트 매출은 **Eligible(t2)** 모집단(이벤트 결과)이다(DR-169 · DR-234).
- **배정 모집단은 data_spec §4.1 Eligible 이다**(#194 · DR-234) — 탐색 RCT(t1)와 S1~S5(t2) 모두 가입 ≥ 60일 · 구매 ≥ 1 · 마지막 구매 ≥ 14일(KST 날짜 차) 고객 안에서만 배정한다. 가입일은 교환 묶음 고객 명부 값이다. Eligible 을 판정할 수 없는 실행(purchase 미생성 판 · 명부 없음)에서는 S1~S5 가 `not_run` 이다. Churn 모델도 RCT T0 군으로 학습하므로 학습 모집단이 Eligible 이다 — data_spec §1 의 Churn 대상(마지막 구매 ≤ 42일)과 다르다.
- **계획 비용과 실현 비용.** 마케팅비가 측정값이 아니라 계획치(`planned_treatment_cost_krw`)면 `MARKETING_COST_PLANNED_NOT_REALIZED` 가 붙는다. 계획 비용은 쿠폰 전량 사용 상한이라 같은 예산에서 AI 전략이 고르는 고객 수가 보수적으로 적다(#156).
- **증분 ROI** 는 기준선 대비 추가 마케팅비가 0 이하이면 계산 불가(`null`)다 — 비율이 음수 · 무한대가 되어 해석이 뒤집힌다(`roi.py`).
- AI ROI(PRD §64)는 AI 투자비가 주어질 때만 계산한다. 스프린트 실행은 투자비를 넘기지 않으므로 계산 불가다.

## 4. 모델 · 최적화

- S5 예산 최적화는 다중선택 배낭의 **탐욕 근사**다. 소규모 문제에서 전수 탐색 최적의 70% 이상만 테스트로 확인했고 LP 상계와는 비교하지 않았다(#156).
- X-learner 성향점수는 무작위 배정을 전제한 표본 비율 상수다(#156). 탐색 RCT 밖의 관측 데이터에는 그대로 쓸 수 없다.
- 세그먼트의 '≈0 띠'는 |uplift| 60% 분위수라 비-중립 고객 비율이 구조적으로 제한된다(#156).
- 신뢰구간(Bootstrap) · Final Holdout · 다중 T0(rolling)는 스프린트 범위 밖이다(#154). temporal holdout 은 t1 모델을 Feature(t2) 와 S0 분기의 42일 churn 으로 평가한 1회다.

## 5. 분석 · 모니터링 (D11 · D12, 이 문서와 같은 PR)

- **코호트는 가입월이 아니라 첫 구매월**이다. 관측 이벤트 16종에 가입 이벤트가 없다(SRS ANA-001 과 다름). 관측 첫 달 코호트에는 관측 이전 고객이 섞이므로 `left_censored_cohort` 로 표시한다. 관측이 끝나지 않은 경과 기간은 0 이 아니라 `null` 이다 — 스프린트 실행 기간이 짧아 M6 · M12 는 대부분 `null` 이다.
- **퍼널은 세션 구매 퍼널**(방문 → 상품조회 → 장바구니 → 결제시작 → 구매)이고 순서 퍼널이다. 방문은 `session_start` ∪ `return_visit` 으로 센다 — 시뮬레이터(#252)는 구매 뒤 첫 방문 세션을 `return_visit` 으로만 열어서 `session_start` 만 세면 기간 퍼널에서 재구매 여정이 빠졌다(#255 · DR-255). `return_visit` 의 정의 통일은 #256 이다. ANA-006 의 가입 → 첫 구매 → 재구매 → 충성 → 이탈 여정 퍼널은 가입 이벤트와 이탈 라벨 정의가 필요해 계산하지 않았다.
- **PSI 등급 기준(0.1 · 0.25)과 성능 하락 경보 기준(AUC −0.05 · Brier +0.02)은 업계 관행 값이며 근거 문헌이 없다** — 스프린트 가정이다. 비율 0 인 구간의 바닥값(1e-4)은 PSI 를 키우는 쪽이다.
- t1 · t2 Feature 드리프트는 **탐색 RCT 처치가 t1~t2 사이에 들어간 모집단**을 비교한다. 드리프트의 일부는 처치 효과 자체다 — "데이터가 변했다"와 "처치가 행동을 바꿨다"를 이 판에서는 가르지 않는다.
- 시간이 지나면 정의상 커지는 Feature(`tenure_days` = 첫 관측 이벤트 후 경과일)는 두 시점 사이에 **항상** 드리프트로 잡힌다. 이런 경보는 분포 변화가 아니라 시점 차이다 — 경보를 읽을 때 Feature 정의를 함께 본다.
- 관측용 CLI(`analytics_report`)의 성능 추이(MON-002)는 `not_run` 이다 — 모델을 학습하지 않는다. 과제 산출물 `monitoring_report.json` 은 끝난 실행의 기록으로 따로 만든다(`python -m src.decision.monitoring_report`, #222 · [DR-222-monitoring-report](decisions/DR-222-monitoring-report.md)) — 이미 기록된 두 시점(t1 · t2)의 성능과 기준일 사이 Feature PSI 를 싣는다. 시점이 2개뿐이고, 실행 루프가 자동으로 쓰지는 않는다.

## 6. 검증 범위

- 의존성(numpy · pandas · scikit-learn) 테스트는 의존성 없는 CI 잡에서 `BLOCKED: … 미설치` 로 skip 된다. **CI 의 skip 은 통과가 아니다**(#154 · #156).
- Python 3.10 실행은 로컬에서 하지 못했고 `python-compat` CI 잡에 맡긴다(#156 · #160).
