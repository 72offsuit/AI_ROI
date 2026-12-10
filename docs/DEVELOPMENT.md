# 개발 문서 — 저장소를 고치는 사람과 에이전트용

> 읽는 순서: [`README.md`](../README.md)(무엇이고 어떻게 돌리나) → **이 문서**(검사 · 규칙 · 봉인 · 구조) →
> `docs/TEAM_SETUP.md` → `docs/DECISION_RECORDS.md` → 자기 이슈
>
> 2026-12-05 에 README 를 처음 보는 사람용으로 다시 쓰면서, 그전 README 의 개발자용 절을 이 문서로 옮겼다. 내용은 옮기면서
> 낡은 사실(봉인 상태 · 없는 것 목록 · Docker)만 고쳤다.

가상의 이커머스 고객을 **만들어 내는 쪽**과, 그 행동 기록만 보고 **누가 떠날지 맞히는 쪽**을 한 저장소 안에서 분리해 세운다.
맞히는 쪽이 잘 맞혔는지는 만든 쪽만 아는 정답으로 채점한다.

기획 문서는 `Plan/` 서브모듈의 PRD/SRS 이고, 커머스 서비스 자체는 `Ecommerce_Service` 에서 따로 구축한다. 이 저장소는
**런타임 의존이 없고 단독으로 돈다.**

---

## 5분 안에 돌려 보기

> **Python 3.12** 가 전체 파이프라인의 지원 런타임이다. 고정 의존성(numpy 2.5.4 · scipy 1.18.1 · shap 0.54.1)이
> 3.12 이상에서만 설치된다. 3.10 은 **측정 계층 하한**이다 — 아래 ①(의존성 0)과 측정 계층은 3.10 에서도 돌지만
> `pip install -r requirements.txt` 는 3.12 부터 된다. 근거 `docs/decisions/DR-207-python-runtime.md` (PRD NFR-04 `>= 3.10` 은 3.12 로 충족).

```bash
git clone https://github.com/72offsuit/AI_ROI.git
cd AI_ROI
git submodule update --init          # Plan/ (기획 문서 — 2026-12-10 부터 public. 건너뛰어도 된다 — 코드는 Plan 없이 돈다)

# ① 의존성 0 으로 실패 없이 끝나야 한다 — 이것이 이 저장소의 기본 상태다
#    (의존성이 필요한 테스트는 실패가 아니라 skip 으로 따로 집계된다)
python3 -m unittest discover -s tests

# ② 게시 파이프라인은 PyYAML 이 필요하다
pip install -r requirements.txt
python3 -m src.measurement.publish --out /tmp/try-results
```

> ★ ②에서 왜 설치가 필요한가: `config_loader` 가 **YAML 파서를 자체 구현하지 않는다.**
> 부분 구현 파서는 조용히 다른 값을 읽고, 경제 규칙에서 그것은 **기여이익이 조용히 틀리는**
> 결과가 된다. 그래서 PyYAML 이 없으면 게시가 **거부**된다 — 추측해서 읽지 않는다.

마지막 명령이 내는 것:

```
run_id           MR-20260917-203058-9afd65ed
publish_result   ok
  ✅ results/measurement/ingestion_report.json
  ✅ results/measurement/kpi_report.json
  ... (6종)

verdict          attention · SINK_EMPTY
                 수집된 이벤트가 0건이다 — 활동 없음과 수집 중단을 현재 데이터로 구분할 수 없다
```

**이 한 줄이 이 저장소의 성격을 그대로 보여 준다.** 데이터가 없을 때 0% 나 빈 화면을 내지 않는다. *"0건이다"* 와 *"0건인지 아닌지 모른다"* 를 구분해서 말한다.

### 의사결정 파이프라인 — `src/main.py`

```bash
pip install -r requirements.txt
python src/main.py --mode train --customers 2000 --profile small     # 스모크 (약 3분 — XGBoost · LightGBM 포함)
python src/main.py --help                                            # 모드별 입력 · 출력 · 종료 코드
```

> macOS 는 Churn 제안 모델 XGBoost · LightGBM 에 OpenMP 런타임이 필요하다 — `brew install libomp`. 없으면 두 패키지가
> 설치돼도 불러오지 못하고, 두 모델은 비교에서 빠지며 `churn_eval.models_unavailable` 에 사유가 남는다(PR #281).

모드는 `train` · `uplift` · `optimize --budget 금액(원)` · `evaluate` · `full`(SRS SYS-004 · PRD §73). 실행 루프
(`src/orchestration/run_sprint.py`)의 단계 중 무엇을 돌릴지만 고르는 디스패처이고, 모델 하이퍼파라미터 · 세그먼트 경계 ·
실험 값은 `config/model_config.yaml` · `config/experiment_config.yaml` 에서 읽는다. 근거와 한계: `docs/decisions/DR-206-main-cli-config.md`.

**학습한 모델과 Feature 는 기본으로 남는다**(#214) — 모델은 `models/` 아래 실행 번호 폴더(ML-008 메타데이터와 SHA-256), Feature ·
라벨은 `data/processed/` 아래 실행 번호 폴더(FS-002 메타 열을 붙인 parquet). `--no-persist` 로 끈다. 저장한 모델은 다른 seed 실행이
**다시 학습하지 않고** 불러와 평가만 할 수 있다 — Final Holdout(GATE 4)의 전제다. 결정 기록: `docs/decisions/DR-214-model-feature-store.md`.

```bash
python src/main.py --mode full --seed 42                                       # 학습 · 저장 → models/ 아래 실행 번호 폴더
RUN_ID="SP-20261205-101500-ab12cd34"                                           # 예시 값 — 위 실행의 번호로 바꾼다
python src/main.py --mode full --seed 7 --load-models "models/${RUN_ID}"       # 불러와 평가만 (다시 학습 없음)
```

### 대시보드까지

```bash
cd dashboard
npm install
npm run dev            # http://127.0.0.1:3001  (AIROI_DASHBOARD_HOST 로 바인딩 주소를 바꾼다)
```

`results/` 의 게시물을 **읽기만** 한다. 계산하지 않는다.

### 실험실 — 고객 생성과 전략 실험을 화면에서 (#378)

대시보드에서 **실험실(`/lab`)만** 엔진을 실행한다. 나머지 화면은 지금처럼 읽기만 한다. 근거와 기각한 안은
`docs/decisions/DR-378-experiment-lab.md`.

```bash
# 저장된 모델 묶음이 하나 있어야 한다 — 예측은 다시 학습하지 않고 불러와 쓴다(위의 학습 · 저장 실행이 만든 models/ 폴더)
cd dashboard
AIROI_LAB_MODELS="../models/${RUN_ID}" AIROI_PYTHON="../.venv/bin/python" npm run dev   # → http://127.0.0.1:3001/lab
```

두 경로는 **명령을 친 폴더(`dashboard/`) 기준**으로 적는다. 엔진은 저장소 루트에서 돌기 때문에 대시보드가 상대 경로를 `dashboard/`
기준 절대 경로로 풀어 넘긴다(`dashboard/src/lib/lab/paths.ts`). 절대 경로는 그대로 쓰고, `python3` 처럼 이름만 적으면 PATH 에서 찾는다.
아래 명령줄 예는 저장소 루트에서 치는 것이라 `models/…` 가 루트 기준이다.

화면이 하는 일은 명령줄로도 그대로 된다(명령 하나가 프로세스 하나다).

```bash
python -m src.orchestration.lab auto     --world <세계 ID> --customers 2000 --seed 7 --models "models/${RUN_ID}"   # 원클릭: 만들고 → 일곱 전략 + 예산 50 · 200% → 판정
python -m src.orchestration.lab cycle    --world <세계 ID> --from-step <자동 실험 단계> --strategy S3  # 결정: 적용 → 진행 → 다음 자동 실험
python -m src.orchestration.lab explore  --world <세계 ID>                                         # 지금 시점에서 자동 실험만
python -m src.orchestration.lab check    --world <세계 ID>                                         # 본선 확인: 세계 기록과 본선의 실행 기록을 맞댄다(같으면 보류를 푼다)
python -m src.orchestration.lab create   --customers 2000 --seed 7 --models "models/${RUN_ID}"   # (직접 실험) 세계 만들기
python -m src.orchestration.lab compare  --world <세계 ID> --strategies S0,S1,S5,RULE              # 같은 시점에서 갈라 비교
python -m src.orchestration.lab advance  --world <세계 ID> --days 42 --strategy S5                 # 하나를 적용해 진행
python -m src.orchestration.lab schedule --world <세계 ID> --steps "30:,60:S1,60:S5"               # 구간을 차례로
python -m src.orchestration.lab_agent    --world <세계 ID>                                         # 브리핑: 기록 요약 · 다음 실험 제안
python -m src.orchestration.lab_agent    --world <세계 ID> --question "예산을 절반으로 줄이면?"        # 대화: 질문에 답(같은 단계 수의 앞선 문답을 이어서)
```

| 환경 변수 | 뜻 |
|---|---|
| `AIROI_LAB_MODELS` | 예측에 쓸 저장 모델 폴더. 대시보드에 줄 때 상대 경로는 `dashboard/` 기준(명령줄에서 엔진을 바로 부를 때는 친 폴더 기준). 없으면 세계를 만들 때 `--models` 로 준다 |
| `AIROI_PYTHON` | 대시보드가 엔진을 실행할 파이썬(기본 `python3`). 상대 경로는 `dashboard/` 기준. 딥러닝 선택지는 torch 가 있는 환경이어야 돈다 |
| `AIROI_LAB_DISABLE` | 화면의 실행 제어를 켜고 끈다. 설정하지 않으면 이 기기에서만 여는 주소(기본 `127.0.0.1`)일 때만 켜진다 — 컨테이너(`0.0.0.0`)에서는 꺼져 있고 `0` 을 줘야 켜진다. `1` 은 어디서든 끈다(기록 보기만) |
| `ANTHROPIC_API_KEY` | 분석 에이전트용. 없으면 에이전트만 「미실행」으로 남고 나머지는 그대로 돈다. 대시보드 서버 환경(`dashboard/.env.local` — 커밋되지 않는다)에 있으면 자동 실험이 끝날 때 브리핑을 누르지 않아도 한 번 요청한다 |
| `AIROI_LAB_AUTO_BRIEF` | `0` 이면 브리핑을 요청할 때만 부른다(기본은 키가 있으면 자동) |

- 기록은 `results/lab/<세계 ID>/` 에만 쓴다. 정식 실행 결과(`results/sprint-v0/`)를 건드리지 않는다.
- **기본 경로는 자동 실험이다.** `/lab` 의 「자동 실험 시작」이 `auto` 를, 결정 화면의 「이 방법으로 진행」이 `cycle` 을 부른다.
  자동 실험 단계(`kind: "explore"`)는 판정(`decision` — 결과 전에 정한 규칙 `lab_auto.DECISION_RULE`) · 예산 시나리오
  (`budget_scenarios`) · 대상 고객 목록(`targets`, 전체는 `targets-stepNN.csv`)을 함께 적는다. 가장 센 판정은 「적용 후보」이고
  「권장」은 내지 않는다. 직접 실험(`compare` · `advance` · `schedule`)은 표준 묶음에 없는 조건을 볼 때 쓴다.
- 화면은 엔진을 바로 띄우지 않고 접수 창구(`python -m src.orchestration.lab_launch …`, 인자는 엔진과 같다)를 띄운다. 창구가
  표준 라이브러리만으로 접수 기록(`job.json` 의 `status: starting`)을 먼저 쓰고 엔진을 지켜본다 — 엔진이 불러오다 죽거나 거절해도
  사유가 기록에 남아 화면에 보인다. 명령줄에서는 엔진(`lab`)을 바로 불러도 된다.
- **보류(`hold.json`)** — 본선을 바꾸는 명령은 바꾸기 **전에** 세계 폴더에 보류 기록을 먼저 쓰고(쓰지 못하면 본선을 바꾸지 않는다),
  세계 기록을 저장한 뒤에 지운다. 그 사이에 멈추면 기록이 남는다 — 엔진이 그 자리에서 세계 기록과 본선의 실행 기록을 맞대 보고,
  본선이 기록보다 나아가지 않았다고 확인되면 지우고, 아니면 확인 결과를 덧붙여 둔다. 보류 기록이 있는 동안 본선을 바꾸는
  명령(`cycle` · `advance` · `schedule`)은 거절된다(화면은 결정 · 진행 버튼을 잠근다). 푸는 것은 본선 확인(`check`, 또는 본선을
  바꾸는 다음 명령의 시작 확인)이 「같다」고 볼 때뿐이다. 본선이 기록보다 앞서 있으면 그 세계는 이어서 쓸 수 없다 — 새 세계로 시작한다.
  앞 명령의 진행 기록에만 「적용이 저장됐는지 모른다」가 남아 있으면, 다음 접수가 그 기록을 바꾸기 전에 보류 기록으로 옮긴다
  (옮기지 못하면 접수하지 않는다).
- 전략 비교가 도중에 실패하면 단계는 늘지 않고, 그 시도가 만든 분기 폴더는 지운다. 분기 폴더는 시도마다 새로 만들어 같은 조건으로
  다시 실행할 수 있다. 일정이 도중에 실패하면 끝난 구간까지는 단계로 남고, 어디서 멈췄는지가 진행 기록에 있다.
- **기본 `docker compose` 배치에서는 실험실이 돌지 않는다.** 대시보드 컨테이너는 밖으로 여는 주소라 제어가 꺼져 있고
  (`AIROI_LAB_DISABLE` 참고), `results` 볼륨을 **읽기 전용**으로 물린다 — `AIROI_LAB_DISABLE=0` 만 줘서는 실험실 기록을 쓸 수 없다.
  컨테이너에서 쓰려면 `results` 를 쓰기 가능으로 물리고 저장 모델 폴더(`AIROI_LAB_MODELS`)와 `data` 볼륨도 함께 물려야 하며,
  밖으로 열린 주소에서 제어를 켜는 배치는 접근을 따로 막아야 한다. 이 저장소는 그 구성을 제공하지 않는다.
- 최종 평가 · 재평가에 쓴 seed 로는 세계를 만들지 않는다(거절).
- **수치는 탐색용이다** — 세계 전체 창 지표 · 1회 · 구간 추정 없음. 정식 결과처럼 인용하지 않는다.
- 사용자 규칙(`RULE`)은 값만 다른 별도 전략이다. S1 과 C_rule 의 정의는 바뀌지 않는다.

> **`Plan/` 없이도 빌드된다** (#207). 디자인 토큰 CSS(`dashboard/src/styles/tokens.generated.css`)를 커밋해 두었고,
> `Plan/DESIGN.md` 가 있으면 `npm run dev`·`build` 가 그것과 대조한다. 없으면 `tokens:check 미실행` 을 출력하고 커밋본을 쓴다 —
> **대조하지 않았다는 뜻이다.** 토큰을 다시 생성(`npm run tokens:generate`)하려면 `Plan/` 접근 권한이 필요하다.

### Docker

한 번에 실행(`docker compose up --build` — 파이프라인 → `results` 볼륨 → 대시보드)은 README 「실행 방법」에 있다. 근거와 기각한
안은 `docs/decisions/DR-231-compose-one-command.md`. 이미지만 따로 쓸 때:

```bash
docker build -t airoi .                                  # 서브모듈 없는 클론에서 된다 — Plan/ 은 이미지에 넣지 않는다
docker run --rm -p 3001:3001 airoi                       # 대시보드 → http://localhost:3001
docker run --rm airoi python -m src.measurement.publish  # 파이프라인 명령 예
docker build --build-arg WITH_TORCH=1 -t airoi .         # 선택: CPU torch(requirements-ml.txt)
```

Python 3.12 + Node 22 이미지 하나다.

---

## 왜 두 팀으로 나누나

| | 하는 일 | 비유 |
|---|---|---|
| **시뮬레이터 팀** | 가상 고객을 만들고 행동시킨다. 쿠폰 민감도·이탈 성향 같은 **정답을 안다** | 출제자 |
| **시스템 팀** | 행동 기록만 보고 이탈·처치 효과·생애가치를 맞힌다 | 수험생 |

수험생이 답안지를 보면 점수는 100점이 나오고 실력은 0이다. 그래서 두 팀은 **서로의 파일을 읽지 않는다.**

가장 위험한 누수는 코드가 파일을 훔쳐보는 것이 아니라, **AI 성능이 낮다는 이유로 시뮬레이터를 고치는 것**이다 (PRD §80 Risk 1). 사람도 에이전트도 이 유혹에 빠진다.

```
src/measurement/    계약 — 두 팀이 만나는 유일한 지점 (읽기 전용)
src/simulator/      시뮬 팀 — 가상 고객 생성 · 행동 · 쿠폰 반응
src/decision/       시스템 팀 — 이탈 · 쿠폰 효과 · 고객 가치 · 전략 · 최적화
src/orchestration/  시스템 팀 — 실행 루프 · main CLI
src/diagnostics/    시뮬 팀 — 정답 대비 사후 채점 (두 GATE 이후)
```

---

## 지금 있는 것 / 없는 것 (2026-12-05)

**있다** — 가상 고객 생성부터 전략 비교까지 한 번에 돈다(`python src/main.py --mode full`, 5만 명 약 3시간 —
2026-11-16 `ab420d1` 를 노트북에서 돌려 2시간 54분, 환경에 따라 다르다)

- `src/measurement/` — 이벤트 스키마 22컬럼·16종, KPI, 경제 규칙, Event Sink, 게시 파이프라인
- `src/simulator/` — 가상 고객 · 행동 · 쿠폰 반응. 판 `sim-0.9`(#282)
- `src/decision/`
  - 이탈 예측 — 규칙 기준선 · 로지스틱 · 랜덤 포레스트 · HistGB · XGBoost · LightGBM, 시간 순서 검증으로 튜닝 · 선택(#215 · #303). 딥러닝 GRU 는 별도 구현(torch 필요, 기본 `train` · `full` 의 모델 선택에는 연결돼 있지 않다), LSTM 은 준비 구현과 개발 세계 검증 구간의 **참고 비교**(#218 — `scripts/dl_reference_comparison.py`, `docs/decisions/MC-218-lstm-reference-comparison.md`)
  - 쿠폰 효과(Uplift) — 메타러너 · 규제를 Validation Qini 로 선택, 공개 실험 데이터(Hillstrom · Lenta) 외부 검증(#217)
  - 고객 가치 — 42일 단기 · 12개월 생애가치(BG/NBD + Gamma-Gamma)(#217)
    - 분포 묶음 — 끝난 실행의 고객별 예측으로 `clv_distribution.json`(분포 · 상위 20% · 상위 고객)을 만드는 **별도 명령**이다(`python -m src.decision.clv_distribution_report --results results/sprint-v0/RUN_ID --out results/sprint-v0/RUN_ID/clv_distribution.json`). 모델을 다시 돌리지 않고 실행 루프가 자동으로 만들지 않는다 — 대시보드 `/sprint/clv` 가 읽는다(SRS DB-006 · `docs/decisions/DR-147-clv-view.md`)
  - 세그먼트 · 전략 S0~S6 · 예산 최적화 · What-if · ROI
    - S5 가 고객을 고를 때 빼는 비용을 고르는 선택 사항 `--s5-objective-cost {planned,expected}` — 기본은 1판(`planned`, 계획 단가). 2판(`expected`)의 결과는 참고 재평가 중이다(#274 · `docs/decisions/DR-274-s5-expected-cost.md`)
  - 모니터링 — PSI · 시점별 성능 · 경보. 끝난 실행의 저장된 기록으로 `monitoring_report.json` 을 만드는 **별도 명령**이다(`python -m src.decision.monitoring_report --results … --feature-store … --out …`, 선택 `--observe-feature-store` · `--observe-results` 는 다른 실행을 관찰로만 싣는다) — 실행 루프가 자동으로 만들지 않고, 라벨 · 모델로 새로 평가하지 않는다(#222, `docs/decisions/DR-222-monitoring-report.md`)
- `src/orchestration/` — 실행 루프(`run_sprint`) · `src/main.py` 5개 모드 · 모델과 Feature 저장 · 불러오기(#214) · GATE 2 봉인 기록(`gate2_lock`) · 실험실 엔진(`lab` · `lab_dl` · `lab_agent`, #378)
- `scripts/` — AI 대 규칙 증분이익 구간 · 균형 점검(`ai_vs_rule.py`, #220) · 과제 Test 1회 평가 진입점(`evaluate_ml004.py`, #218) · Qini 그림(`plot_qini.py`)
- `dashboard/` — Next.js. 측정 게시물 화면과 실행 결과 화면(이탈 · Uplift · 세그먼트 · 고객 가치 · 고객 대조 · 전략·ROI · A/B · 데이터 근거). `results/` 를 읽기만 한다 — 실험실(`/lab`, #378)만 엔진을 실행하고 `results/lab/` 에 쓴다. 불러온 모델 실행(`--load-models`)은 그 실행의 평가 블록을 그대로 그리고, 하지 않은 것은 「미실행」과 사유로 표시한다(`docs/decisions/DR-147-loaded-model-run-display.md`). 고객 대조 화면 규칙은 `docs/decisions/DR-147-customer-contrast.md`
- 봉인 · 평가
  - GATE 1 **부분 봉인** (`PARTIAL_FREEZE`, 2026-11-30, 태그 `gate1-sealed`) — 완전 봉인은 아니다(#163)
  - GATE 2 봉인(2026-12-03, 광진 서명 — `config/gate2_lock.yaml`, `docs/decisions/DR-170-gate2-lock.md`)
  - GATE 3 동결(태그 `gate3-frozen`) · GATE 4 Final Holdout 1회 실행(2026-12-03) — **관찰 결과로 기록, 정식 판정은 보류**
    (`docs/decisions/DR-226-gate3-freeze.md` 「동결 실행 뒤 기록」). 동결(H5)은 2026-12-04 에 풀었다(같은 문서 「H5 동결 해제 결정」)
  - 과제 Test(ML-004) 단독 평가 1회 완료(#218)
- 과제 산출물 문서 — `docs/feature_dictionary.md` · `docs/model_report.md` · `docs/retention_strategy.md` · `docs/uplift_analysis.md` · `docs/ab_test_report.md`
- `docker compose up --build` — 한 번에 실행(2,000명 스모크 규모)
- 테스트 · CI 4종 — **건수는 여기 적지 않는다.** 명령을 돌리면 나오고, 문서에 박아 둔 숫자는
  테스트를 추가한 바로 다음 커밋에 낡는다 (이슈 `#59` 가 닫은 결함이 그 모양이었다)

**아직 없다**

- GATE 1 완전 봉인(#163) — 지금 결과는 모두 「GATE 1 부분 봉인 조건부」다
- GATE 4 정식 판정 — 미리 정한 공식 분석 요건 하나를 기록하지 못해 보류했다. 블라인드 게시를 다시 할 수 없어 이 상태는 바뀌지 않는다
- LSTM · 앙상블의 공식 비교(#218) — 세 모델 공식 비교는 미실시. 개발 세계 검증 구간의 참고 비교만 있고(딥러닝이 낮았다 · 설정 무조정) 운영 모델은 그대로다
- 성능 추이의 여러 시점(기준일 반복 검증 #304) — 모니터링 보고서의 성능 추이는 기록된 두 시점뿐이다
- SRS §72 결과 파일 묶음 전체 점검 · 실행 루프의 모니터링 보고서 자동 생성(#222 의 남은 범위)
- 대시보드 분석 에이전트(#306) — 설계 단계. 실험실의 분석 에이전트(#378)는 세계 기록만 읽는 별도 구현이다. 화면에는 자동으로 도착하는 「AI 브리핑」과 세계 화면 어디서든 여는 「AI에게 묻기」 대화 패널 둘로 나온다. 2026-12-10 에 시연 기기에서 실제 호출(브리핑 · 질문 답)을 확인했다(모델 claude-opus-5-5) — CI 는 키가 없어 호출하지 않으며, 테스트는 전송부 대역으로 요청 · 응답 형식만 본다
- 실험실에서 실제 서비스 데이터를 중간부터 받는 경로 · 탐색 결과의 구간 추정(#378 범위 밖)
- 커머스 서비스(`Ecommerce_Service`)와 시뮬레이터의 실시간 연결 — 지금은 같은 이벤트 · 교환 파일 계약을 공유한다

---

## 어디서 시작하나

| 읽는 순서 | |
|---|---|
| 1 | `README.md` 와 **이 문서** |
| 2 | `docs/TEAM_SETUP.md` — 팀·소유 경로·태스크 번호·착수 절차 |
| 3 | `docs/DECISION_RECORDS.md` — **왜 그렇게 만들었는지 남기는 법** |
| 4 | 자기 이슈 (`gh issue list --label team/sys` 또는 `team/sim`) |
| 5 | 자기 파트의 `src/*/AGENTS.md` |

```bash
gh issue list --label team/sim   # S1~S8  시뮬레이터
gh issue list --label team/sys   # D1~D12 시스템
```

### ★ 이슈는 태스크 목록이 아니다

각 이슈는 **무엇을 정해야 하고, 무엇을 조사해야 하고, 무엇을 증거로 남겨야 하는지**를 함께 담는다. 체크박스를 다 채워도 **결정 기록이 없으면 그 태스크는 끝난 것이 아니다.**

```
"페르소나를 왜 6종으로 했나요?"     → docs/decisions/DR-S2-*.md 가 답한다
"AUC 0.82 는 믿을 만한가요?"        → docs/decisions/MC-D2-*.md 가 답한다
```

이 프로젝트에서 나올 수 있는 최악의 결과는 **작동하는데 왜 작동하는지 아무도 모르는 것**이다. 틀린 근거는 반박할 수 있지만 없는 근거는 반박할 수조차 없다.

---

## 검증

```bash
python3 -m unittest discover -s tests                        # 의존성 0 — 실패 0, 일부 skip
python3 -m unittest tests.test_isolation                     # 파트 경계
python3 -m unittest tests.test_team_boundaries               # 팀 경계
python3 -m unittest tests.test_decision_records              # 결정 기록
python3 .agent-team/04-architecture/tools/check_ownership.py # 파일 소유
```

의존성을 설치하면 검사가 **늘어난다.**

```bash
pip install -r requirements.txt -r requirements-dev.txt
python3 -m unittest discover -s tests
```

> ★ **PyYAML 이 없으면 봉인 해시 대조가 `not_run` 이 된다.** 그것은 통과가 아니라 *"대조하지 않았다"* 다. 무의존 실행만 보고 초록이라고 판단하지 않는다 — 실제로 봉인 변조를 잡은 것은 의존성 있는 잡뿐이었다.

CI 4종이 PR 마다 돈다: 격리 경계 · 의존성 설치 후 전건(3.12) · **Python 3.10**(SRS 가 선언한 최소 버전 — 의존성 없이, 측정 계층까지) · 대시보드 경로 격리.

`npm run tokens:test` 는 **CI 에 없다** — CI 가 `Plan/` 을 체크아웃하지 않는다(`Plan` 은 2026-12-10 에 public 이 됐지만 워크플로는 그대로다). **사람이 돌려야 하는 검사다.**

---

## 이 저장소의 규율

의견이 아니라 **테스트로 강제되는 것**들이다.

- **결손을 0으로 채우지 않는다.** 노출 0인 세그먼트의 전환율은 0% 가 아니라 **계산 불가**다. 0%로 적으면 그 세그먼트가 최악이라는 결론이 나오고 예산이 거기서 빠진다. `?? 0` · `.get(k, 0)` · `or 0` 이 이 규율을 깨는 전형이다
- **미실행을 통과로 적지 않는다.** 실행 못 한 검사는 `BLOCKED` 로 사유와 함께
- **선언에는 대조 장치를 붙인다.** "이렇다"고 적었으면 실제와 맞대는 검사가 있어야 한다. 이 사이클이 찾아낸 결함은 거의 전부 이 모양이었다
- **가정은 문서가 아니라 산출물에 붙인다.** 문서는 아무도 다시 열지 않는다. 게시물 `notices` 가 가정을 나른다
- **결함을 조용히 고치지 않는다.** 발견 → Issue → 수정 → 재시험

### git

- **에이전트 기본 권한은 L1(제안만).** commit·push·PR 은 사람이 명시한 뒤에만
- `main` 에 직접 커밋하지 않는다. 브랜치는 `<type>/<short-kebab-description>`
- merge · Issue close · 브랜치 삭제 · `push --force` · `reset --hard` · `rebase` 는 **항상 개별 승인**
- **서브모듈 포인터를 커밋하지 않는다** (`git add Plan` 금지)

전문: `docs/GIT_WORKFLOW.md` · `Plan/docs/GIT_WORKFLOW_CORE.md`

---

## 봉인 (GATE)

| | 언제 | 무엇이 잠기나 |
|---|---|---|
| **GATE 1** | `S7` (#81 → 진행 #163) | 페르소나 구성비 · Hidden Trait 분포 · 행동 규칙 · Churn 임계값 · 처치 반응 · 경제 파라미터 · 이벤트 스키마 |
| **GATE 2** | `D7` (#89 → 비교 조건 #274 · 봉인 #170) | S1 대상을 정하는 규칙 · 입력(`strategies.py` `S1_RULE` · `plan_S1` · Eligible · S1 일수) · 예산 상한 `C_rule` · S0 · S1 결과 |
| **GATE 3** | #226 | 모델 · 정책 · 판정 규칙 — 개발 실행의 모델 묶음과 동결 경로(`src/**` · `config/**`), 태그 `gate3-frozen` |
| **GATE 4** | #226 | Final Holdout — 동결한 모델을 다른 seed 의 가상 세계에서 1회 평가 |

GATE 3 · 4 의 규칙과 기록은 `docs/decisions/DR-226-gate3-freeze.md` 에 있다.

봉인 후 변경 비용은 `FREEZE-003` — **버전 상향 → 전 데이터 재생성 → Baseline 부터 전 전략 재실행.**

봉인 기록(`config/gate1_lock.yaml` · `config/gate2_lock.yaml`)은 **사람이 손으로 쓰지 않는다.** `freeze.record()` · `src/orchestration/gate2_lock.py record` 가 쓰고, `locked_by` 는 **사람 서명**이다 — 에이전트가 대신 적지 않는다. 손으로 고치면 해시 · 지문 대조가 실패한다. GATE 2 의 잠그는 범위 · 봉인 조건은 `docs/decisions/DR-170-gate2-lock.md`.

---

## 저장소 구조

```
src/measurement/     계약 — 스키마·KPI·경제 규칙·Sink·게시
src/simulator/       가상 고객 생성·행동·처치 반응                  시뮬 팀
src/decision/        Feature·Churn·Uplift·CLV·전략·최적화·모니터링  시스템 팀
src/orchestration/   실행 루프 · main CLI · GATE 2 봉인 기록        시스템 팀
src/diagnostics/     Ground-truth 대비 사후 채점                    시뮬 팀
scripts/             공식 분석 · 평가 진입점 · 그림 생성
dashboard/           Next.js — results/ 를 읽기만 한다(실험실 /lab 만 엔진 실행)
config/              경제 규칙 · 실험 · 모델 설정 · 봉인 기록
docs/decisions/      결정 기록 · 모델 카드
Plan/                PRD/SRS 서브모듈 (2026-12-10 부터 public · 읽기 전용)
```

---

## 라이선스·공개

**2026-11-14 public 으로 전환했다** — 2026-09-05 "전환 계획 없음" 결정의 번복(근거 · 지킬 것은 `AGENTS.md` 머리). 라이선스 파일이 없다 —
열람은 자유지만 저작권은 팀에 있고 재사용 · 재배포를 허락하지 않는다. `Plan` 서브모듈과 `Ecommerce_Service` 도 2026-12-10 에 public 으로 전환했다.
