# dashboard/ — 에이전트 지침

측정 계층(`src/measurement/`)이 `results/` 에 게시한 산출물을 **읽어서 표시**하는 Next.js 앱이다.
포트 **3001** (3000 은 `Ecommerce_Service` 점유). 결과는 파일을 직접 읽는다.

**실험실(`/lab`)만 예외로 명령을 실행한다**(리드 결정 2026-12-06 — §0 · §7). 제품은 끝난 실행을 보여 주는 데서 그치지 않고
고객 생성과 전략 실험을 제어해야 한다는 결정이다. 실행하는 것은 실험실 엔진(`python -m src.orchestration.lab …`) 하나이고,
그 결과도 `results/lab/` 의 기록으로 읽는다 — 아래의 읽기 · 표시 규칙(DG-1 ~ DG-19)은 실험실 화면에도 그대로다.

> ## 이 디렉터리가 지키는 것 한 줄
> **값이 없다는 사실을 값이 있는 것과 같은 크기로 쓴다.**
> **0 으로 채우는 것과 회색으로 흐리는 것은 같은 실패다** — 둘 다 읽는 사람이 부재를 인지하지 못하게 한다.
> 이 저장소의 USP-1 이 이 한 줄에 걸려 있다.

---

## 0. 화면군 둘

| 화면군 | 산출 주체 | 상태 |
|---|---|---|
| **관측** `(observability)/` | `src/measurement/` | **C1 에서 구현** — 7화면 |
| **결과** `(results)/` | `src/decision/` | **만들지 않는다(2026-12-06).** 처음 계획한 결과 화면군(DB-003~DB-010)이 보여 주려던 것은 아래 스프린트 결과 화면이 보여 준다. 사이드바의 비활성 목록(「이후 사이클」)은 지웠다 — 프로젝트가 12/10 발표로 끝나 「이후」가 없다. 라우트 파일도 만들지 않는다 |
| **실험실** `(lab)/lab/*` · `api/lab/*` | `src/orchestration/lab.py` — `results/lab/<world>/world.json` · `job.json` · `agent/NN.json` | **리드 결정 2026-12-06.** 세계 만들기(인원 · 과거 기간 · seed) → 그 시점의 예측 → 전략 비교(전략 · 예산 · 처치 · 사용자 규칙 · 이탈 예측 모델을 고른다) → 하나를 적용해 진행 → 다시 예측 · 비교. 구간별 일정 실행 · 실험 기록 · 두 비교 나란히 보기 · 분석 에이전트의 제안. **탐색 실행이다** — 화면 머리마다 그렇게 적는다(세계 전체 창 지표 · 1회 · 구간 추정 없음, 봉인된 평가와 별개). 엔진 실행은 `src/lib/lab/run.ts` 한 곳(argv 배열 · 셸 없음 · 같은 출처 JSON 만 · 이 기기에서만 여는 주소가 아니면 기본으로 꺼짐 — §9 `AIROI_LAB_DISABLE`). 띄우는 것은 엔진의 접수 창구(`lab_launch`)다 — 접수 기록(`job.json` `starting`)을 먼저 쓰고 엔진의 끝을 기록하므로, 「시작됨」으로 돌아간 요청에는 늘 보일 기록이 있다(대기 · 거절 · 실패와 어디까지 했는지 — `jobNotice`). 「이걸로 진행」은 그 비교 단계가 기록한 조건(모델 · 예산 · 처치 · 규칙)을 기록에서 다시 읽어 폼에 채우고 제출 전에 보인다(`restoreConditions`), 읽기는 `src/lib/artifacts/lab.ts`(세계 ID 형식 검사 + 화이트리스트), 문구는 `src/lib/format/lab.ts`. 화면은 시뮬레이터 출력(`data/lab/`)을 읽지 않는다. 전략의 쉬운 이름은 발표 자료와 같고, 파일의 ID(S0 ~ S6 · RULE)를 늘 함께 적는다. 값은 `status === "ok"` 일 때만 그린다(DG-5) **기본 경로는 자동 실험이다(리드 결정 2026-12-06 저녁)** — 버튼 한 번으로 세계를 만들고 전략 일곱 가지 + 예산 50 · 200% 를 돌린 뒤, 엔진이 결과 전에 정한 규칙으로 낸 판정(`decision`) · 예산 시나리오 · 대상 고객 목록을 **결론부터** 보인다(`components/lab/auto.tsx`). 가장 센 판정은 「적용 후보」다 — 화면이 「권장」 · 「권고」라고 부르지 않고, 순위 · 합계를 스스로 내지 않으며, 진행 중에는 중간 순위를 보이지 않는다. 결정 카드 하나에 결론(누구에게 · 얼마나 더) → 일곱 방법 막대 → 확인 네 가지 → 버튼 하나 → 주의 문장(접지 않는다)을 둔다. 값이 빠진 칸이 있는 세부 표는 접힌 채로 두지 않는다(DG-11). 직접 실험 폼은 한 단계 아래에 둔다. **타임라인 · 고객별 보기 · 생성 과정(2026-12-07)** — 세계를 만드는 동안 진행 화면이 가상 고객 수 · 살게 한 날 · 기록된 이벤트 수와 주별 막대 · 종류별 건수를 엔진 기록(`job.progress.history`) 그대로 그린다. 세계 화면은 결정 카드 아래에 날짜별 구매 막대와 결정마다의 번호 선 · 「지금」 · 미리 본 구간을, 대상 고객 목록 아래에 같은 고객의 두 세계 비교를 둔다(`components/lab/timeline.tsx` · `lib/format/lab-timeline.ts`). 화면은 단계 기록의 조각을 날짜별로 놓기만 한다 — 엔진이 관측 근거를 확인했다는 표식(`evidence`)을 남긴 조각만 값을 그리고, 같은 날짜에 조각이 둘이면 나중에 실은 것 하나만 쓴다(같은 날짜를 두 번 그리지 않는다). 표식 없는 옛 조각뿐인 날짜는 자리만 두고 값을 그리지 않으며 사유를 적는다 — 그릴지의 판독은 `blockReason` 한 곳이다. 「기록이 이어지지 않음」은 조각을 전부 놓고 구간을 합친 뒤에도 남은 빈 곳만 적는다(나중 조각이 메운 빈 곳은 끊김이 아니다). 합계 · 보여 줄 고객은 엔진 값이다. 막대 높이의 기준만은 실제로 그려지는 날 가운데 가장 큰 값에서 읽는다 — 그림의 축척이고, 조각이 겹쳐 날짜를 내준 조각의 최대값(`revenue_max`)은 차트에 없는 날의 것일 수 있어서다. 그 밖의 값은 더하거나 고르지 않는다. 금액이 빈 날은 높이 0 인 막대가 아니라 다른 표시이며, 시간은 선이 아니라 막대로 그린다(DG-19). 날짜별 값은 순매출이고 이익이 아님을 그 자리에 적는다(DG-14). **분석 에이전트의 화면 둘(리드 결정 2026-12-10)** — ① 결정이 나오면 스스로 도착하는 「AI 브리핑」: 한 줄 결론 → 요약 → 관찰 · 주의 두 칸 → 다음 실험 제안(조건 칩 + 버튼 하나) 순서이고, 주의는 접지 않는다(`components/lab/agent.tsx`). ② 세계 화면 어디서든 여는 「AI에게 묻기」 대화 패널(`components/lab/chat.tsx`): 질문에 답한 기록(`agent/NN.json` 의 `question` 이 있는 것)이 대화이고, 질문 없이 쓴 최신 기록이 브리핑이다 — 질문의 답이 브리핑 자리를 밀어내지 않는다(`lib/format/lab-agent.ts` `agentThread`). 패널은 스스로 저장하는 것이 없고(다시 열어도 같은 대화), 답을 기다리는 동안만 화면을 다시 읽는다. 에이전트가 적은 숫자는 그 자리에서 굵게 할 뿐 고치거나 더하지 않으며(`emphasize`), 이어 물을 질문은 에이전트 기록의 `followups` 를 버튼으로 그린다. |
| **스프린트 결과** `(sprint)/sprint/*` | sprint-v0 파이프라인 — `results/sprint-v0/latest/` 8종 | **이슈 147 — 중간발표용 7화면.** 위 `(results)/` 와 별개다(측정 계약 봉투가 아니라 스프린트 파일을 읽는다). 목업은 `AIROI_SPRINT_SOURCE=mock`(`npm run dev:sprint-mock`)일 때만 쓰고 화면마다 `목업` 배지가 붙는다 — **실파일이 없다고 목업으로 자동 대체하지 않는다.** 숫자 포맷은 `src/lib/format/sprint.ts` 한 곳에서만 한다(DG-3 의 문서화된 예외 — 스프린트 파일에 `*_formatted` 가 없다). `realism_report.json` 은 DG-1 때문에 `docs/research/` 가 아니라 `results/sprint-v0/latest/` 의 사본을 읽는다 — 원본은 **공개판** `docs/research/realism_public.json` 이고 없으면 미생성이다. 내부 리서치 리포트는 시스템 팀 열람 금지라 링크 · 목업(fixture import)으로도 쓰지 않는다(#163) |

---

## 1. 격리·데이터 경로 (`DB-014`)

| # | 규칙 |
|---|---|
| **DG-1** | **읽기 허용은 `results/` 와 `data/processed/` 뿐이다.** `data/raw/` · `data/hidden/` · `data/ground_truth/` 는 **읽지 않는다** |
| **DG-2** | **`src/**` 를 import 하지 않는다.** `src/simulator/` 는 **이름으로도 참조하지 않는다** |
| **DG-3** | **계산하지 않는다.** 합계·비율·분류·지표 파생을 만들지 않는다. **표시 순서 정렬과 필터는 허용.** ★ **단순 합산도 계산이다** |
| **DG-4** | **출처(커머스/시뮬레이터)를 재분류하지 않는다.** 게시물의 `by_source` 를 그대로 쓴다 |
| **DG-5** | **`status !== "ok"` 인 값을 숫자로 그리지 않는다.** 0 과 다른 시각 상태 + 사유를 표시한다. **`not_run` 을 통과로 그리지 않는다** |
| **DG-6** | **파일 읽기는 `src/lib/artifacts/` 안에서만.** 다른 곳에서 `node:fs` 를 쓰지 않는다 |
| **DG-7** | **`src/styles/tokens.generated.css` 를 직접 수정하지 않는다.** 토큰 정본은 `Plan/DESIGN.md` 이고 `Plan/` 은 이 저장소에서 수정하지 않는다. `scripts/` 는 `Ecommerce_Service` 에서 **이식**한 것이며 **로직 변경 시 양쪽을 함께 본다** |
| **DG-8** | **`Ecommerce_Service` 를 편집하지 않는다.** 읽기 전용 조사만 |

> ⚠ **`tests/test_isolation.py` 는 `src/` 하위 `.py` 만 본다. `dashboard/` 를 한 줄도 검사하지 않는다.**
> `tests/test_dashboard_isolation.py` 도입은 **결정 D-22 (W6 Matthias + 사용자 승인)** 이며 **W5 에서 만들지 않는다.**
> 그때까지 DG-1~DG-8 은 **세 겹**으로 지켜진다 — 사람의 규율 · `src/lib/artifacts/paths.ts` 의 런타임 화이트리스트 · `npm run check:isolation`.
> **검사하지 않은 것을 통과로 적지 않는다.**
>
> ★ 세 번째 겹은 이슈 `#64`(보안 F1, CVSS 6.5)로 생겼다. 그전까지 화이트리스트는 **문자열만** 보았고, `results/` 안의 심볼릭 링크가 `data/hidden/` 을 가리키면 **여덟 검사 중 일곱을 통과하고 파일이 읽혔다**(실제로 재현했다). `resolveArtifactPath()` 가 이제 realpath 를 재검증하고, `scripts/check-path-isolation.mjs` 가 벡터 10종을 **디스크에 만들어 실행**한다 — 소스에 `realpathSync` 가 있는지 보는 것으로는 그것이 효력 없는 자리에 있어도 통과한다.
>
> **`check:isolation` 은 `D-22` 가 아니다.** `D-22` 는 파이썬 격리 검사를 `dashboard/` 까지 넓히는 것이고 여전히 열려 있다 — 이 스크립트는 `paths.ts` 한 함수만 본다. `src/**` import 금지(DG-2)나 `node:fs` 사용처 제한(DG-6)은 **아직 사람이 본다.**

---

## 2. ★ 코드 수준 함정 — 이 프로젝트 최대 위험

**계약은 `status != "ok"` 이면 `value` 를 항상 `null` 로 준다**(스키마가 강제). **그 `null` 을 JS 관용구가 조용히 0 으로 바꾼다.**

### DG-9 · 금지 패턴 — 전부 0 채우기다

```ts
value ?? 0                      // ✕ null → 0
value || 0                      // ✕ null·0·"" 전부 → 0
Number(value)                   // ✕ Number(null) === 0
(value ?? 0).toLocaleString()   // ✕ "0"
value?.toLocaleString() ?? '0'  // ✕ "0"
counts[name] || 0               // ✕ 키 부재를 0으로 둔갑
parseFloat(value) || 0          // ✕
value.toFixed(1)                // ✕ null 에서 throw → 막으려고 위 패턴으로 도망간다
filter(d => d.value > 0)        // ✕ 0건 항목이 조용히 사라진다
```

> **`(null).toLocaleString()` 이 예외를 던지기 때문에 구현자는 예외를 막으려고 `?? 0` 을 쓴다. 그 순간 USP-1 이 깨진다.**
> **예외를 막는 올바른 방법은 분기지 기본값이 아니다.**

### 올바른 형태

```ts
// 게시물이 포맷까지 끝낸 문자열을 준다. 화면은 숫자를 포맷하지 않는다 (DG-3)
const EM_DASH = '—';                       // U+2014. hyphen(-) 아니다
const display = m.status === 'ok' ? m.value_formatted : EM_DASH;
```

| 규칙 | 내용 |
|---|---|
| **`status` 로 분기한다** | `value` 의 falsy 여부로 분기하지 않는다. **`value === 0` 은 정직한 값이다.** `0` 과 `null` 을 같은 조건으로 묶는 **모든 코드가 버그다** |
| **`value` 를 숫자로 받아 포맷하지 않는다** | 통화·소수·천단위 결정은 계산이다(DG-3). `toLocaleString()` 은 환경마다 결과가 달라 재현성도 깨진다 |
| **키 부재는 `0` 이 아니라 계약 위반이다** | 계약이 `minProperties: 16`(event_type) · 22 고정(필드) · `minItems: 9`(Lock) 로 키 존재를 보장한다 |

**검사:**
```bash
grep -rn '?? 0\|\|\| 0\|Number(\|parseFloat(\|toFixed(\|toLocaleString(' src   # 0건
```

### ★ `value_formatted` 는 2026-09-11 현재 계약에 없다

M-06 §4.16 이 추가한다. **그 전까지 `ok`·`unconfirmed` 셀은 `계약 준비 중` 으로 렌더된다** (`src/lib/format/metric.ts`).
**`m.value` 를 직접 포맷해 이 자리를 메우지 않는다** — 그 순간 DG-3 을 어기고 `?? 0` 이 따라온다.

### 스프린트 결과 — 봉인 표시 (`sealed`)

`sealed` 는 실행 루프가 모든 스프린트 결과 파일 머리에 **상수로** 쓰는 값이다(`src/orchestration/run_sprint.py` `_header` — #154 부터 `false`).
GATE 기록에서 계산한 값이 아니고, 결과 파일에는 GATE 1 · 2 봉인 상태나 GATE 4 판정을 적는 칸이 없다. 그래서 화면은 `false` 를
**「봉인 판정 기록 없음」** 으로만 적는다 — 「잠정 값」 · 「파라미터 · 라벨 확정 전」 · 「성능 주장에 쓰지 않는다」처럼 실행마다 사실이 다른
단정을 붙이지 않고, 없는 상태 필드를 지어내지 않는다. **판정이 없다는 사실은 경고 톤(`provisional`)으로 계속 보인다** — 화면 머리 칩 ·
개요 상자 모두. `true` 만 봉인이고, boolean 이 아니면 「sealed 표기 없음」이다. 사이드바는 파일을 읽지 않으므로 어느 실행의 봉인 상태도
적지 않는다. 문구는 `src/lib/format/sprint-seal.ts` 한 곳에 있고 `npm run check:state-map` 이 검사한다.

### 스프린트 결과 — 불러온 모델 실행 (`--load-models`)

최종 평가 실행처럼 **모델을 불러와 평가만 한 실행**은 `churn_eval` · `clv_eval` · `uplift_eval` 에 `models` · `selection` · `ate` 가 없고
`fitted_evaluation` · `model_source` · `trained_run` 이 있다. 화면은 **그 실행이 실제로 쓴 블록을 그린다** — 없는 표는 비워 두지 않고
"미실행 · 불러온 모델 실행" 과 사유를 적는다(DG-11 · DG-14). 규칙은 `src/lib/format/sprint-run.ts` 한 곳에 있고 `npm run check:state-map` 이 검사한다.

| 규칙 | 내용 |
|---|---|
| **블록의 `status` 로 분기한다** | `fitted_evaluation` · `by_arm[]` · `shap_summary` · `test_report` 는 자기 `status` 를 가진다. `"ok"` 가 아니면 그 블록의 숫자를 그리지 않고 상태와 `reason` 을 보인다(DG-5). ★ **화면에서 `status` 를 직접 판정하지 않는다** — `blockState` · `armRowState` 를 부른다. `status` 키가 없는 구형 블록 · 행은 그리고, 키가 있는데 `"ok"` 가 아니면(`null` 포함) 그리지 않는다. `typeof status !== "string"` 같은 인라인 판정은 `null` 을 통과시킨다(#359) |
| **다른 파일의 값을 옮길 때는 출처를 적는다** | `uplift_eval` 에 `ate` 가 없으면 **같은 실행**의 `ab_test.json` 대조군 대비 차이를 그대로 옮기고 열 이름 · 설명에 파일 이름을 적는다. ★ **옮기기 전에 두 파일을 직접 대조한다**(`abSupplement`) — 실행 ID(`run_id`) · 결과 이름(`primary_outcome`) · 결과 기간(`outcome_window_days`)이 **모두 적혀 있고 같을 때만** 옮기고, 아니면 사유와 함께 A/B 화면으로 안내한다. `run_meta.json` 이 없거나 깨져 있으면 읽기 계층은 개별 파일을 그대로 보여 주므로 읽기 계층의 run_id 대조에 기대지 않는다(#359) |
| **ROI 가 없으면 파일의 사유를 보인다** | `roi_status` · `roi_case_note` 를 칸과 표에 그대로 싣는다. 사유 없는 "계산 불가" 일곱 줄은 고장으로 읽힌다 |
| **그림 파일은 그대로 싣는다** | `shap_summary.file` 이 `이름.png` 일 때만 `results/sprint-v0/latest/` 에서 읽어 `<img>` 로 싣는다(`loadSprintImage` — 경로 화이트리스트 · 2MB 상한 · PNG 서명 확인). 다시 그리거나 가공하지 않는다 |

근거: `docs/decisions/DR-147-loaded-model-run-display.md`

### 스프린트 결과 — 고객 대조 화면 (`/sprint/customers`)

실행이 쓴 고객별 파일에서 **고객 두 명**을 찾아 나란히 보인다(예측 분류 Persuadables 한 명 · Sleeping Dogs 한 명). 규칙은
`src/lib/format/sprint-customers.ts` 한 곳에 있고 `npm run check:state-map` 이 검사한다.

| 규칙 | 내용 |
|---|---|
| **누구를 보일지는 파일 순서가 정한다** | ① 주소(`?a=` · `?b=`)가 고객을 지정했으면 그 고객 ② 아니면 `churn_eval.shap_local.rows` 의 순서로 처음 나오는 해당 분류 고객 ③ 그 목록에 없으면 고객 파일의 순서로 처음 나오는 해당 분류 고객. **점수를 비교해 고르지 않는다** — 그것은 계산(DG-3)이자 결과를 본 뒤의 선별이다. 규칙 문장을 화면에 적는다 |
| **같은 실행의 값만 카드에 붙인다** | 카드는 `segments.json` 의 고객이다. 개별 설명(`churn_eval.json`)과 처치별 예상 효과(`uplift_eval.json` → CATE 파일)는 **그 파일과 `segments.json` 에 비어 있지 않은 같은 `run_id` 가 적혀 있을 때만** 붙인다(`runSupplement` — `abSupplement` 와 같은 규칙 `runMatch`). 미확인 · 불일치면 그 블록에 사유를 적고 값은 그리지 않으며, 다른 실행의 개별 설명 목록은 「누구를 보일지」도 정하지 못한다. ★ **읽기 계층의 "ok" 를 같은 실행의 증거로 쓰지 않는다** — `run_meta.json` 이 없거나 깨져 있으면 읽기 계층은 대조 없이 통과시킨다(`runMetaVerdict` → `unchecked`). 화면에서 `run_id` 를 직접 비교하지 않는다 |
| **한 요청은 한 실행 폴더에서 읽는다** | `latest` 는 실행이 끝날 때 바뀌는 링크다. 화면은 요청마다 `pinSprintDir()` 를 **한 번** 불러 실제 실행 폴더를 정하고, 그 요청의 모든 읽기(`loadSprint` · `loadSegmentRows` · `loadCateRows`)에 그 폴더를 넘긴다 — 고객별 줄에는 `run_id` 가 없어 도중에 바뀌면 드러나지 않는다. 화이트리스트는 그대로다(`pinArtifactDir` 가 `resolveArtifactPath` 를 지난다 · `npm run check:isolation`) |
| **JSON 이 이름을 적은 파일만 읽는다** | 고객 파일은 `segments.json` 의 `segments_file.file`, CATE 파일은 `uplift_eval.json` 의 `cate_file.file`. 이름은 `dataFileName()`(맨 이름 · 확장자)과 `resolveArtifactPath()`(`results/` 화이트리스트)를 둘 다 지난다. CATE 는 `t0` 가 `segments.index_time` 과 같은 행만 |
| **보일 행만 읽는다** | 5만 줄 파일을 줄 단위로 흘려 읽고 필요한 고객의 줄만 해석한다(`src/lib/artifacts/sprint-customers.ts`). 집계 · 정렬 · 검색 화면을 만들지 않는다 — 고객 목록 · 검색 상자는 범위 밖이다 |
| **빈 칸은 결손이다** | CSV 의 빈 칸은 `csvNum()` 가 `null` 로 돌려 「계산 불가」로 그린다. 문자열을 숫자로 바꾸는 흔한 방법은 빈 칸을 0 으로 만든다(DG-9) |
| **예측이라고 적는다** | 4분면 · 고객군은 예측 분류이고 개인별 실제 처치 효과는 관찰되지 않는다 — 카드 위에 상시 표시한다(DG-14). 두 고객은 예시이고 분류의 평균이 아니다 |

근거: `docs/decisions/DR-147-customer-contrast.md`

### 스프린트 결과 — 고객 가치 화면 (`/sprint/clv` · 2026-12-10 · SRS DB-006)

분포 · 상위 20% · 상위 고객을 보인다. 실행 루프가 쓰지 않는 파일 `clv_distribution.json` 을 읽는다 — 끝난 실행의 고객별 예측에서
`python -m src.decision.clv_distribution_report --results … --out …` 이 만들어 결과 폴더에 더한다(코호트 화면의 `cohort_journey.json` 과
같은 방식 · run_id 대조 대상). 화면은 구간 · 몫 · 순위를 계산하지 않고, 값 없는 고객은 0 이 아니라 수와 사유로 적으며, 예측값이라는 고지를
늘 보인다. 목업은 없다 — 파일이 없으면 「미생성」과 만드는 명령을 적는다(`lib/format/sprint-clv.ts` · `docs/decisions/DR-147-clv-view.md` ·
`npm run check:state-map` 이 검사).

### 스프린트 결과 — 읽기 쉽게 고친 것 (2026-12-06)

발표 영상을 본 리드의 지적("가독성 · 사용성이 떨어진다, 사이드바가 본문과 같이 움직인다")으로 화면의 **모양과 읽는 순서**만 고쳤다.
값 · 상태 판정 · 결손 표시 규칙(DG-5 · DG-9 ~ DG-14)은 그대로다. `npm run check:state-map` 이 아래 규칙을 검사한다.

| 규칙 | 내용 |
|---|---|
| **사이드바는 제자리, 스크롤은 문서가** | 1024px 이상에서 사이드바는 `sticky`(화면 높이 · 넘치면 자체 스크롤)이고 본문은 **문서 스크롤** 그대로다. 본문을 별도 스크롤 상자에 넣지 않는다 — 키보드 스크롤 · 화면 안 앵커 · 「본문으로 건너뛰기」가 달라진다. 1024px 미만에서는 본문 위 블록. 폭은 `--spacing-dashboard-sidebar` 다(전에 쓰던 `--container-dashboard-sidebar` 는 생성물에 없는 변수라 폭이 조용히 `auto` 였다) |
| **현재 화면은 세 가지로 함께 표시** | `aria-current="page"` + 굵기 + 선택 면(`NavLink.tsx`). 색만으로 표시하지 않는다(§8) |
| **바탕은 `surface-muted`, 블록은 `surface` 카드** | 흰 바탕 위 흰 블록은 절의 경계가 읽히지 않았다. 바탕 위에 직접 놓는 글자는 `text` · `text-secondary` 만 쓴다 — `text-muted` 는 이 바탕에서 4.89:1 이고 `planned` 상태 전용이다. 새 색값은 없다(DG-17) |
| **시각은 `fmtStamp`, 값은 파일의 숫자 그대로** | `2026-12-03T16:08:53.079+09:00` → `2026-12-03 16:08 KST`, 자정 경계는 날짜만. 문자열에서 날짜 · 시:분을 잘라 보일 뿐 **시간대를 바꾸거나 계산하지 않는다**(`sprint.ts` 의 DG-3 예외 안). ISO 시각이 아니면 적힌 그대로, 없으면 「미표기」 |
| **전략 설명 문장은 풀이지 결과가 아니다** | `strategyGloss`(`sprint-strategy.ts`)는 `src/decision/strategies.py` 의 계획 함수 정의를 한 문장으로 옮긴 것이다. 파일의 `id` · `name` **옆에만** 놓고 대신하지 않으며, 화면에 「결과 파일의 값이 아닙니다」라고 적는다. 목록에 없는 id 는 문장이 없다(추측하지 않는다). 정의가 바뀌면 이 문장도 같은 PR 에서 고친다 |
| **전략 화면은 비교 조건 → 증분이익 → 비교표 → ROI** | 화면이 답하려는 비교(증분이익)를 아홉 열짜리 표 아래에서 위로 올렸다. 줄 순서는 여전히 파일 순서(S0 … S6)이고, 값이 없는 줄은 막대 없이 「계산 불가」로 남는다(`LabeledBars` — DG-19) |

---

## 3. 시각 규칙 — 전부 "좋은 디자인처럼 느껴지는" 것들

| # | 규칙 | 왜 어기고 싶어지나 |
|---|---|---|
| **DG-10** | **`—` 를 작게·흐리게 만들지 않는다** — 대체한 값과 **같은 타이포그래피 토큰·같은 크기·같은 자리**. **`text-muted` 금지**(5.33:1), **`text-secondary`**(7.82:1) 사용 | *"화면이 시끄럽다 / 결손은 부차적이니 작게"* — **가장 자주 깨질 규칙** |
| **DG-11** | **결손을 숨기지·접지·기본 필터하지 않는다** — accordion · "더 보기" · `<details>` 기본 닫힘 · `status === 'ok'` 기본 필터 · **건수 내림차순 기본 정렬** 금지. 기본은 **고정 순서** (예외: `/coverage` 충족률 오름차순 — 결손이 위) | *"계산 불가 19행은 너무 길다"* — ★ **UX 개선처럼 보이기 때문에 가장 위험하다** |
| **DG-12** | **상태 글리프를 생략하지 않는다** — `gap`·`env_blocked`·`provisional` 이 **같은 `warning` 색**이다. **모든 글리프에 `aria-label`.** ★ 글리프 리터럴은 **`src/components/StateChip.tsx` 한 파일에만** 둔다 | *"색으로 충분하다 / 아이콘이 번잡하다"* |
| **DG-13** | **기준(basis)을 생략하지 않는다** — 모든 `ok` 값은 기준을 동반한다. **기준의 유무가 "측정됨"의 유일한 증거다.** 기준 없는 값은 `계약 위반` 칩 | *"카드가 길어진다"* |
| **DG-14** | **사유를 호버·툴팁·접기에 숨기지 않는다** — 사유 코드·`reason_detail`·기준·영향·조치 **전부 상시 표시** | *"인라인이 지저분하다"* — ★ **호버 상태는 스크린샷에 남지 않는다** |
| **DG-15** | **증감·델타·스파크라인을 만들지 않는다** — `↑`·`↓`·`+12%` 렌더 금지. **슬롯도 두지 않는다** (빈 증감 슬롯은 "변화 없음(0%)"으로 읽힌다) | *"대시보드엔 전기 대비 증감이 있어야"* — **비교 기준이 없다** |
| **DG-16** | **"전체" 히어로 지표를 만들지 않는다** — 계층 1·2 KPI 에 `combined` 가 **스키마 수준에서 금지**다. 항상 **출처 2열**(왼쪽 커머스 `◼ 실측` / 오른쪽 시뮬레이터 `◇ 생성`, **순서 불변**) | *"대시보드라면 큰 숫자가 하나 있어야"* |
| **DG-17** | **새 색값을 도입하지 않는다** — `dashboard/src` 에 **hex 리터럴 0건**. 상태 색은 전부 `--ds-*` 의 별칭(`src/styles/state-rules.css` 한 곳). `accent`·`brand-05`~`brand-09` 를 **상태에 쓰지 않는다** | *"필요한 색이 없어서"* → **별칭으로 해결하거나 멈추고 보고** |
| **DG-18** | **거부 레코드의 값을 렌더링하지 않는다** — `offending_fields`(**이름만**). `rejected.jsonl` 에는 Hidden Trait·τ 가 원문으로 남는다 | *"사유를 이해하려고"* |
| **DG-19** | **차트 함정** — 배열의 `null` 을 라이브러리가 **0 으로 플로팅**하거나 **선을 이어버린다**. `filter(d => d.value > 0)` 는 **0건 항목을 사라지게 한다**. **선 차트를 쓰지 않고 막대를 쓴다** — 결손 구간에서 이으면 없는 값을 만든다 | *"시계열이니까 / 차트를 깔끔하게"* |

**검사:**
```bash
grep -rn '#[0-9A-Fa-f]\{3,6\}' src --exclude=tokens.generated.css   # 0건 (DG-17) — 생성물은 정본 값의 사본이라 제외 (#207)
grep -rn 'node:fs\|from "fs"' src | grep -v lib/artifacts # 0건 (DG-6)
```

---

## 4. 상태는 계약에서 **기계적으로 파생**된다

화면이 새로 판정하지 않는다. `(status, reason_code)` → 시각 상태는 **순수 매핑**이다(DG-3).
정본 구현: **`src/lib/format/state.ts`**. 검증: **`npm run check:state-map`**.

| 계약 `status` | `reason_code` | 시각 상태 | 글리프 | 값 슬롯 |
|---|---|---|---|---|
| `ok` | — | `available` | 없음 | **숫자** (측정된 0 포함) |
| `unconfirmed` | `PARAM_UNCONFIRMED` | `provisional` | **◐** | **숫자** + `params_used` |
| `unavailable` | `NEEDS_TWO_STRATEGIES`·`NEEDS_MODEL_OUTPUT`·`PRECONDITION_MISSING` | `planned` | **·** | `—` |
| `unavailable` | `NO_SOURCE_EVENT` | `unconnected` | **○** | `—` |
| `unavailable` | `NO_COST_BASIS`·`MISSING_FIELD` | `gap` | **⚠** | `—` |
| `blocked` | `BLOCKED` | `env_blocked` | **⊘** | `—` |
| `not_run` | `NOT_RUN` | `not_run` | **?** | **글자 `미실행`** |
| (화면 자기 검사) | — | `violation` | **✕** | `—` |

**★ `not_run` 의 값 슬롯은 `—` 가 아니라 글자 `미실행` 이다** — `—` 는 "없음", `미실행` 은 "모름"이다. **알지 못함이 결손보다 나쁘다.**
**★ `provisional` 은 값이 있다.** 칩에 `계산 불가` 를 쓰지 않는다 — 쓰면 쓸 수 있는 값을 못 쓰게 만든다.

### 검사 상태는 **별도 축이다**

`data_quality_report.checks[].status` 는 `metric_value.status` 와 **다른 enum** 이다. 위 표로 매핑하면 정의되지 않은 default 로 떨어진다.

| `checks[].status` | 시각 상태 | 글리프 | 값 슬롯 |
|---|---|---|---|
| `pass` | `ok` | ✓ | `통과` |
| `fail` | `violation` | ✕ | `실패 N건` |
| **`vacuous`** | **`unconnected`**(info) | ○ | **`공허한 통과 · 검사 대상 0행`** — ★ **`✓` 도 초록도 쓰지 않는다** |
| `not_run` | `not_run` | ? | **`미실행`** |
| `blocked` | `env_blocked` | ⊘ | `—` |

> ★ **`vacuous` 는 오늘 이 저장소의 정상 상태다**(`empty-sink` 18행 중 7행). **실패로 그려도 통과로 그려도 안 된다.**
> ★ **`status === "vacuous"` 로만 분기한다.** `pass ∧ examined_rows == 0` 은 **스키마가 금지해 영원히 거짓**이고, `examined_rows` 를 다시 읽는 것은 게시물이 한 판정을 화면이 반복하는 것이다(DG-3).
> ★ **`vacuous` 의 `reason_code` 는 신뢰하지 않는다** — 현재 픽스처가 전부 `NOT_RUN` 이라 "실행했는데 0행"과 "실행 안 함"이 섞여 있다. `status` 로 분기하고 `reason_detail` 을 문구로 쓴다.

---

## 5. 읽기 계층 — 읽는 쪽이 계약의 마지막 방어선이다

```
1. index.json 을 읽는다          └ 없다 → 게시 방법 안내 (빈 화면을 그리지 않는다)
2. contract_version 확인          └ 다르다 → 렌더링하지 않고 "계약 버전 불일치"
3. views[화면].artifact 의 path
4. run_id 가 index 와 같은지      └ 다르다 → "게시 진행 중 또는 불일치". ★ 값을 섞어 표시하지 않는다
5. 렌더링
```

**4단계가 원자성 계약의 읽는 쪽 절반이다.** `index.json` 은 게시 절차의 **마지막**에 쓰인다.

`src/lib/artifacts/read.ts` 가 읽은 직후 검사하는 불변식:

- `status ∈ {unavailable, blocked, not_run}` 인데 **`value !== null` 이면 던진다** ← ★ **0 채우기의 마지막 방어선**
- `status ∈ {ok, unconfirmed}` 인데 **값이 없으면 던진다**
- 계약이 보장한 봉투 키가 없으면 던진다

> **0 으로 채워진 값을 화면에 올리느니 화면이 비는 편이 낫다.**

**기준(basis) 부재는 던지지 않고 `계약 위반` 칩으로 화면에 드러낸다** — 숨기면 누락이 보이지 않는다.

---

## 6. 토큰 파이프라인

**토큰 값의 정본은 `Plan/DESIGN.md` 하나다.** 생성기 코드가 두 벌인 것은 **코드 중복이지 값 중복이 아니다**(PRD §69 가 금지한 것은 값 중복).

```bash
npm run tokens:generate   # Plan/DESIGN.md → src/styles/tokens.generated.css (생성 후 커밋한다)
npm run tokens:check      # 정본과 다르면 실패
npm run tokens:prebuild   # predev·prebuild 가 부른다 — Plan 이 있으면 tokens:check, 없으면 "미실행" 알림 후 커밋본 사용
npm run tokens:test       # 생성기 자체 검증 — 15 scenarios
```

- ★ **`src/styles/tokens.generated.css` 는 커밋한다** (#207). 정본 `Plan/DESIGN.md` 가 서브모듈에 있어(당시 private · 2026-12-10 부터 public), gitignore 였을 때 Plan 없는 클론·CI·컨테이너에서 `npm run build` 가 `ENOENT` 로 죽었다(재현). 생성기가 결정론적이라 diff 는 DESIGN.md 가 바뀔 때만 생긴다. Plan 포인터를 올리면 `tokens:generate` 를 돌려 생성물을 **같은 커밋에** 넣는다. 근거: `docs/decisions/DR-207-plan-free-tokens.md`
- ★ **커밋본 ↔ 정본 대조는 CI 에 없다** — `tokens:test` 와 같은 이유(Plan 미체크아웃). Plan 이 있는 체크아웃의 `npm run dev`·`build` 가 그 대조다. `tokens:prebuild` 가 `미실행` 을 출력했다면 **대조하지 않은 것**이다

- `scripts/` 4개 파일은 `Ecommerce_Service` 에서 **이식**했다. 각 파일 머리에 **출처 커밋 SHA + sha256** 이 있다
- ★ **`scripts/tokens/verify.mjs` 는 원본과 한 줄이 다르다** (`Plan/DESIGN.md` → `../Plan/DESIGN.md`). 경로 깊이가 달라 그대로 두면 `ENOENT` 로 죽는다. 이유는 파일 머리 주석에 있다
- ★ **`src/styles/design-rules.css` 는 생성물이 아니다.** 손으로 쓴 파일이고 **`tokens:check` 검증 범위 밖**이다. 이 파일의 `rgb(0 0 0 / a)` 는 이식 원본에서 온 그림자·백드롭 알파이며 새 팔레트가 아니다

---

## 7. 만들지 않는 것

| 없음 | 근거 |
|---|---|
| 이벤트 행 목록·검색·필터 | **이벤트 브라우저는 C1 범위 밖.** 요구가 나오면 **멈추고 보고** |
| 기간 필터·날짜 선택 | 단일 시점 스냅샷. 기간 축이 없다 |
| 임계 입력·경보 토글 | **작동하지 않는 컨트롤을 두지 않는다.** 실험실의 입력은 전부 엔진 인자로 실제로 쓰인다 — 쓰이지 않는 입력을 폼에 두지 않는다 |
| 증감 배지·스파크라인·델타 | DG-15 |
| 다크 모드·OS 테마 | `Plan/DESIGN.md` 라이트 고정 |
| **빈 상태 일러스트** | ★ **이벤트 0건을 빈 상태로 대체하지 않는다.** 16종·지표·검사 목록을 **전부 그리고 전부 계산 불가로** 표시하는 것이 USP-1 증명이다 |
| 토스트·모달 | 가정 고지를 사라지게 만든다. 실험실 세계 화면의 「AI에게 묻기」 패널(2026-12-10)은 모달이 아니다 — 배경을 가리는 막이 없어 뒤 화면을 그대로 읽고 쓸 수 있고, 탐색 실행 고지를 패널 머리에 늘 둔다(`npm run check:state-map` 이 검사) |
| API 라우트·서버 액션 | 파일 읽기로 충분하다. **예외는 실험실의 `api/lab/*` 세 개뿐이다**(§0) — 엔진을 띄우는 일만 하고 결과를 돌려주지 않는다(결과는 기록 파일로 읽는다). 다른 화면군에 라우트를 더하지 않는다 |
| 자동 폴링·실시간 | 수동 새로고침. `force-dynamic` 이 매 요청 재읽기를 보장한다 |
| `tests/test_dashboard_isolation.py` | **W6 Matthias + 사용자 승인 (D-22)** |
| Node lint·build CI 게이트 | **없는 게이트를 만들지 않는다** |

---

## 8. 접근성

| 항목 | 명세 |
|---|---|
| 포커스 | `focus` 2px 외곽선 + 2px 간격 (`design-rules.css` `:focus-visible`). **호버와 독립** |
| 현재 화면 (사이드바) | `aria-current="page"` + 굵기 + 선택 면을 **함께**. 색 단독 금지 (`NavLink.tsx`). 판정은 주소의 정확한 일치이고, 하위 화면을 가진 메뉴(실험실 하나)만 `nested` 를 명시해 그 아래 주소에서도 켠다 |
| 비활성 (사이드바 결과 항목) | `button-disabled` 색 + **실제 비활성 동작**(탭 순서 제외 · href 없음) + **사유 문구** |
| 전환 | 120ms ease-out. **`prefers-reduced-motion` 에서 0ms** |
| 글리프 | **전부 `aria-label`.** 아이콘 단독 전달 금지 |
| 200% 확대 | 칩이 **줄바꿈**한다. 고정 높이로 자르지 않는다 |
| 표 | 좁아지면 **해당 영역만** 가로 스크롤. **열을 숨기지 않는다** |
| 대비 | 8조합 전부 4.5:1 이상. ★ **`planned` 가 4.89:1 로 가장 빡빡하다 — 토큰 변경 시 재검산** |

---

## 9. 명령

```bash
npm run dev            # 127.0.0.1:3001 (predev 가 토큰을 대조한다 — Plan 이 없으면 커밋본)
npm run build          # prebuild 가 토큰을 대조한다
npm start              # 127.0.0.1:3001 (build 산출물)
npm run tokens:check   # 토큰 드리프트 = 실패
npm run tokens:test    # 15 scenarios
npm run check:state-map # 상태 파생 + 0 채우기 불변식 25건
npm run lint

# 픽스처로 렌더 (원본을 수정하지 않고 실제 배치로 복사한다)
node scripts/stage-fixture.mjs empty-sink
AIROI_RESULTS_DIR=$PWD/.fixtures/empty-sink/results AIROI_FIXTURE_MODE=1 npm run dev
```

| 환경변수 | 뜻 |
|---|---|
| `AIROI_RESULTS_DIR` | 계약의 `results/` 가 가리킬 디렉터리. 기본값은 `dashboard/` 기준 `../results` |
| `AIROI_FIXTURE_MODE` | 비어 있지 않고 `0` 이 아니면 **`표본 데이터 — 실측이 아닙니다` 배지**를 띄운다. ★ **표본을 실측처럼 보이게 하지 않는다** |
| `AIROI_SPRINT_SOURCE` | `mock` 이면 스프린트 결과 화면이 `fixtures/sprint-v0/` 의 손으로 만든 파일을 읽는다(화면마다 `목업` 배지). 그 밖의 값 · 미설정은 `results/sprint-v0/latest/` |
| `AIROI_SPRINT_MOCK_SET` | `mock` 일 때만 본다. `loaded` 면 `fixtures/sprint-v0-loaded/` — **불러온 모델 실행**(`--load-models`) 모양의 목업이다(`npm run dev:sprint-mock-loaded`). 값은 전부 지어낸 것이고 실제 실행에서 복사하지 않는다. 두 목업 모두 고객 대조 화면용 고객 행(`customers.json`)을 함께 갖는다 |
| `AIROI_PYTHON` | 실험실 엔진을 띄울 파이썬(기본 `python3`). 의존성이 설치된 가상환경의 파이썬을 가리킨다. **상대 경로는 `dashboard/` 기준**이다 — 엔진은 저장소 루트에서 돌므로 `src/lib/lab/paths.ts` 가 절대 경로로 풀어 넘긴다(이름만 적으면 PATH). 딥러닝(LSTM) 선택지는 torch 가 있는 환경에서만 돈다 — 없으면 엔진이 사유와 함께 거절한다 |
| `AIROI_LAB_MODELS` | 실험실이 예측에 쓸 저장 모델 폴더(`models/<run_id>`). 상대 경로는 `dashboard/` 기준(위와 같다). 없으면 세계는 만들어지지만 예측 · 전략 비교는 사유와 함께 실패한다 |
| `AIROI_LAB_DISABLE` | 실험실의 제어(폼 · `api/lab/*`)를 켜고 끈다 — 기록은 어느 쪽이든 읽을 수 있다. **설정하지 않으면 이 기기에서만 여는 주소(`AIROI_DASHBOARD_HOST` 가 비었거나 `127.0.0.1` · `localhost` · `::1`)일 때만 켜진다.** 컨테이너처럼 밖으로 여는 배치(`0.0.0.0`)에서는 꺼져 있고, 거기서 켜려면 `0` 을 명시한다. `0` 이 아닌 값은 어디서든 끈다(`src/lib/lab/enabled.ts`) |
| `AIROI_DASHBOARD_HOST` | `dev`·`start` 의 바인딩 주소(`scripts/serve.mjs`). 비어 있으면 **`127.0.0.1`** — 로컬에서는 밖으로 열지 않는다. 컨테이너는 `0.0.0.0`(Dockerfile 이 설정). 포트는 3001 고정 (#207) |

---

## 10. git 권한 — **L1(제안만)**

commit·push 는 사용자가 **"커밋해"/"푸시해"** 를, 이슈·PR 은 **"이슈 만들어"/"PR 올려"** 를 명시한 뒤에만.
**승격을 스스로 추론하지 않는다.** `main` 직접 커밋 금지 · `git add -A` 금지(경로 명시) · `git add Plan` 금지.

**쓰기 허용 범위는 `dashboard/**` 뿐이다.** `src/**` · `config/**` · `tests/**` · `requirements*.txt` · 루트 `.gitignore` · `Plan/**` · `Ecommerce_Service` 는 **건드리지 않는다.**
검사: `python3 ../.agent-team/04-architecture/tools/check_ownership.py`

## 11. 정직성

1. **미실행 검증을 통과로 표시하지 않는다.** 실행 불가는 `BLOCKED` 로 **이유와 함께**
2. **결함을 조용히 고치지 않는다.** 발견 → 기록 → 수정 → 재시험
3. **결손을 조용히 0 으로 채우지 않는다**
4. **존재하지 않는 명령을 문서·화면에 쓰지 않는다** — 빈 상태 안내가 실행 가능한 게시 명령을 주지 못하는 이유가 이것이다
