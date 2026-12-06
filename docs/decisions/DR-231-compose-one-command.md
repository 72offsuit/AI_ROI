# DR-231-compose-one-command — `docker compose up` 한 번에 무엇을 돌리나

| | |
|---|---|
| 태스크 | 리드 인프라 · #231 (부모 범위 #191) · SRS SYS-001 · AT-DOCKER-01 · PRD §90 |
| 작성 | 인성(Danto7632, 에이전트 구현) · 2026-12-05 |
| 상태 | 제안 — 광진 리뷰 전 |

## 무엇을 정하는가

과제 기능 4가지 중 「명령 한 번(`docker-compose up`)으로 전체 실행」을 채운다. `docker compose up` 이 **무엇을, 어떤 규모로,
어떤 순서로** 돌리고, 컨테이너에 **무엇을 붙이고 무엇을 안 붙이는지**를 정한다.

#231 은 2026-10-23 에 "백로그로 옮긴다 — 해당 스프린트 계획 때 다시 연다"로 닫혔고(계획 문서 `docs/sprint_plan.md` §6 은 12/02
기한으로 적었다), 그 뒤 다시 열리지 않았다. 기각된 결정을 뒤집는 것이 아니라 **미뤄 둔 일을 하는 것**이다. 지금 하는 이유는 12/10
발표의 과제 요구 점검표에서 이 줄이 「없음」이기 때문이다.

## 정하지 않으면 무엇이 막히나

- SRS SYS-001(MUST) · AT-DOCKER-01("Fresh Clone 에서 `docker-compose up` 성공")이 미충족으로 남는다.
- README 「실행 방법」이 "Python · Node 를 따로 설치하고 명령 여러 개"로 남는다 — 처음 보는 사람이 실행까지 가는 길이 길다.
- `docker compose up` 이 5만 명 정식 실행(약 2시간 46분)을 돌리는지 스모크를 돌리는지 정하지 않으면, 받은 사람은 명령이 멈춘
  것인지 도는 중인지 알 수 없다.

## 선택지

| 안 | 내용 | 장점 | 단점 |
|---|---|---|---|
| A | `pipeline`(main CLI `--mode full`, **스모크 규모** 고객 2,000명 · `small`)이 끝나면 `dashboard` 가 뜬다. 규모는 환경변수로 바꾼다 | 명령 하나로 생성 → 학습 → 전략 비교 → 화면까지 몇 분 안에 끝난다. 화면이 뜰 때 결과가 이미 있다 | 화면의 숫자는 스모크 규모의 것이다 — 발표 · 문서의 숫자(5만 명)와 다르다 |
| B | 같은 구성, 기본 규모를 정식(50,000명 · `reference`)으로 | 화면의 숫자가 정식 실행과 같은 규모다 | 약 2시간 46분 동안 화면이 안 뜬다. Docker 기본 메모리에서 끝나는지 확인하지 못했다 |
| C | `dashboard` 만 기본으로 띄우고 `pipeline` 은 compose profile 로 분리 | 화면이 바로 뜬다 | `docker compose up` 한 번으로는 파이프라인이 돌지 않는다 — 요구("하나로 전체 실행")와 다르다 |
| D | A 와 같되 둘을 동시에 띄운다(대시보드는 결과가 생기면 새로고침으로 보인다) | 화면이 바로 뜬다. 파이프라인이 실패해도 화면은 안내를 보인다 | 첫 화면이 "아직 없음" 안내다. 지금 `/` 의 안내 문구가 낡았다(아래 조사) |
| E | 정식 실행의 결과 파일을 저장소나 이미지에 넣어 바로 보여 준다 | 발표와 같은 숫자가 바로 보인다 | 파이프라인을 돌리지 않는다. 생성물을 커밋하지 않는다는 규칙(AGENTS.md)과도 어긋난다 |

## 조사한 것

| 출처 | 무엇을 말하나 | 우리 맥락에 얼마나 맞나 |
|---|---|---|
| SRS SYS-001 수용 기준(`Plan/`) | fresh clone 에서 build 성공 · Dashboard 실행(`http://localhost:3001`, DB-002) · Config 로드 성공 · 필요한 volume/directories 자동 생성 · 필수 결과가 없는 초기 상태에서는 생성/실행 안내 · 비밀값 하드코딩 금지 | 그대로 수용 기준이다. 규모 · 순서는 적혀 있지 않다 — **정할 근거를 원문에서 찾지 못했다** |
| #231 본문 · 닫은 코멘트(2026-10-23) | 범위 "`docker-compose up` → 파이프라인 → 대시보드 `:3001`", 완료 조건 "fresh clone 에서 한 명령으로 대시보드까지". 닫은 사유는 백로그 이관 | 순서(파이프라인 → 대시보드)의 출처다 |
| `.agent-team/04-architecture/dependency-plan.md` §6 (C1 설계안, 결정 D-20 은 "C1 범위 밖") | 서비스 2개 · DB · API 서버 없음 · `results/` 는 `:ro` · `data/` 는 대시보드에 붙이지 않는다 · 먼저 끝난 뒤 대시보드 · 포트 3001. 호스트 폴더와 `./Plan` 을 붙이는 구성이었다 | 판단은 그대로 쓴다. 호스트 폴더 · `Plan` 마운트는 #207(이미지 하나 · `Plan` 없이 빌드) 이전 설계라 버린다 |
| `config/experiment_config.yaml` 머리 주석 · README 「의사결정 파이프라인」 | 스모크는 `--customers 2000 --profile small`. 기본(`num_customers 50000` · `reference`)은 정식 실행 규모 | 규모를 바꾸는 공개된 수단은 main CLI 의 `--customers` · `--profile` 둘이다. 그 밖의 프로파일 값은 시뮬 팀 문서에 있어 시스템 팀이 열지 않는다 |
| 이 장비에서 실제 실행(2026-12-05, Docker 29.6.1 · Compose v5.2.0 · Docker Desktop arm64 · CPU 6 · 메모리 약 3.8 GiB) | 빈 볼륨에서 `docker compose up -d --build`(호스트 포트 3101 · 프로젝트 이름 `airoi-test`) 두 번 — 1차는 동시 시작 구성(안 D), 2차는 이 결정의 구성(안 A). **빌드:** 첫 빌드 1분 41초, `libgomp1` 추가 뒤 1분 21초, 이미지 2.51 GB. **파이프라인**(seed 42 · 2,000명 · `small`): 1차 4분 50초 · 2차 5분 53초(2차 때는 같은 장비에서 다른 작업이 함께 돌았다). 둘 다 종료 코드 0 · OOM 아님 · 모든 단계와 S0~S6 `ok` · Churn 후보 6종(`models_unavailable = []`)이고, 두 번의 S0~S6 증분이익이 원 단위까지 같았다. 메모리는 Churn 단계의 한 시점에 약 1 GiB 였다(최댓값은 재지 않았다). **명령 전체**(2차, 빌드 캐시 있음): 6분 7초 뒤 대시보드가 시작됐고, 몇 초 뒤 `/` · `/sprint` · `/sprint/churn` · `uplift` · `segments` · `strategy` · `ab` 가 모두 200, `/sprint` 가 그 실행의 run_id 를 보였다. **격리:** 대시보드 컨테이너에서 `touch /app/results/x` 는 `Read-only file system`, `/app/data` · `/app/models` 는 비어 있었다. **결과 없는 상태:** 빈 볼륨에서 `up --no-deps dashboard` → `/sprint` 200 과 "미생성" 안내. 그 뒤 `pipeline` 컨테이너가 같은 볼륨에 쓸 수 있었다. 하이픈 명령 `docker-compose`(v5.2.0)도 같은 파일을 읽었다. 2차 실행 뒤에는 주석 · 시험 · 이 문서와 최상위 `name:` 줄 삭제만 바꿨고, 그 최종 파일로 빌드(15초, 캐시)와 대시보드 단독 시작까지 다시 확인했다 — 파이프라인은 최종 파일로 다시 돌리지 않았다. 끝난 뒤 `down --volumes` 로 컨테이너 · 볼륨을 지웠다 | 한 장비 · 한 번이다. amd64 · 다른 기기 fresh clone 은 확인하지 못했다(#232) |
| 같은 이미지에서 `import lightgbm` | 수정 전: `OSError: libgomp.so.1: cannot open shared object file`. `libgomp1` 을 넣은 뒤: `lightgbm 4.7.0` | slim 베이스에 OpenMP 런타임이 없다. 그대로 두면 Churn 후보에서 LightGBM 이 빠지고(`churn_eval.models_unavailable`) 이미지 안의 비교가 로컬과 달라진다 |
| 같은 이미지에서 `results` 볼륨을 붙이고 `python -m src.measurement.publish` | 종료 코드 6 — `[Errno 18] Invalid cross-device link: 'results.staging/…' -> 'results/…'` | 게시는 `results/` **옆**의 `results.staging/` 에서 파일을 옮긴다. `results/` 가 볼륨이면 둘이 다른 파일시스템이다. 측정 게시를 이 볼륨 구성에 넣으려면 볼륨 자리를 바꿔야 한다 |
| 결과가 없을 때 대시보드 화면(같은 실행) | `/sprint`: "미생성 · 파일이 아직 없습니다 … 스프린트 파이프라인이 이 파일을 쓰면 새로고침으로 표시됩니다". `/`: "게시물이 없습니다 … 게시 명령은 W5-A 에서 신설됩니다 — 2026-09-11 현재 실행할 수 없습니다" | `/` 의 문구는 낡았다(게시 명령은 지금 있다). 대시보드 소유 파일이라 이 PR 에서 고치지 않는다 |

## 결정

**안 A.** 파일은 `docker-compose.yml` 하나, 서비스는 둘이다.

| | `pipeline` | `dashboard` |
|---|---|---|
| 하는 일 | `python src/main.py --mode full --customers ${AIROI_CUSTOMERS:-2000} --profile ${AIROI_PROFILE:-small}` 한 번 돌고 끝난다 | `pipeline` 이 종료 코드 0 으로 끝난 뒤 뜬다(`service_completed_successfully`) |
| 붙는 볼륨 | `results` · `data` · `models`(쓰기) | `results` **만**, 읽기 전용 |
| 포트 | 없음 | `${AIROI_DASHBOARD_PORT:-3001}:3001` |

- **이미지는 #207 의 `Dockerfile` 하나**를 두 서비스가 같이 쓴다(`airoi:local`). `Plan/` 은 빌드 컨텍스트에서 빠지고(`.dockerignore`)
  볼륨으로도 붙이지 않는다 — fresh clone 에서 서브모듈 없이 된다(DR-207-plan-free-tokens).
- **호스트 폴더를 붙이지 않는다.** 이름 있는 볼륨 셋만 쓴다. 볼륨이 붙는 자리(`/app/results` · `/app/data` · `/app/models`)는
  이미지가 `app`(uid 1000) 소유로 미리 만들어 둔 자리라, 새 볼륨이 그 소유를 물려받는다("필요한 volume/directories 자동 생성").
- **대시보드 컨테이너에는 `data` · `models` 가 없다.** 시뮬레이터 출력과 정답 데이터가 그 컨테이너에 존재하지 않는다 — DB-014 를
  파일시스템으로 지킨다(C1 설계안의 판단 그대로).
- **포트는 3001** 이다(DB-002). 과제 원문의 8501 은 Streamlit 기본 포트를 전제한 값이다. 호스트 쪽만 `AIROI_DASHBOARD_PORT` 로 바꾼다.
- **`libgomp1` 을 이미지에 넣는다**(`Dockerfile`). 이미지 안에서도 Churn 후보가 로컬과 같게(LightGBM 포함) 돈다.
- **`.env` 를 `.gitignore` · `.dockerignore` 에 넣는다.** compose 가 루트의 `.env` 를 자동으로 읽으므로, 커밋되거나 `COPY . .` 로
  이미지에 구워지지 않게 한다.
- 결과를 다시 만들지 않고 화면만 띄우려면 `docker compose up --no-deps dashboard` 다. 결과가 없으면 화면이 "미생성" 안내를 보인다.
- **최상위에는 `services` · `volumes` 만 둔다.** `name:` 은 Compose v2 에서 생긴 키라 예전 `docker-compose`(v1)에서 막힐 수 있어
  쓰지 않는다 — v1 로 직접 돌려 확인하지는 못했다. 프로젝트 이름은 폴더 이름을 따르고 이미지 이름만 `airoi:local` 로 고정한다.
  두 서비스 모두 `build` 를 적어 `--no-deps dashboard` 만 띄울 때도 이미지가 만들어진다(같은 이미지, 캐시로 한 번).
- 정적 검사: `tests/test_docker_context.py` 의 `TestComposeFile`(표준 라이브러리만 — 의존성 없는 CI 잡에서도 돈다).

**근거:** 수용 기준은 규모를 정하지 않았고(조사 1행), 요구는 "하나로 전체 실행"이다. 정식 규모(B)는 몇 시간 동안 화면이 없고 이
장비의 Docker 메모리에서 끝나는지 확인하지 못했다. 스모크 규모는 저장소가 이미 공개 문서로 안내하는 규모이고(조사 4행), 같은 코드
경로 전체(가상 고객 생성 → 학습 → 예산 배분 → S0~S6 분기 비교 → 결과 파일 → 화면)를 몇 분 안에 지난다(조사 5행). 순서는 #231 의
범위 문장과 C1 설계안의 판단("먼저 끝난 뒤 대시보드")을 따랐다 — 화면이 뜰 때 결과가 있다.

**이 실행의 숫자는 판정 근거가 아니다.** 고객 2,000명의 스모크 결과이고, 발표 · 문서의 숫자는 5만 명 정식 실행
(`SP-20261203-160853-f81e0e1d`, DR-226)의 것이다. `docker-compose.yml` 머리와 README 에 그 사실을 적는다.

## 기각한 안과 기각 사유

| 안 | 왜 택하지 않았나 |
|---|---|
| B (기본을 정식 규모로) | 명령 하나가 약 2시간 46분 동안 화면 없이 돈다. 컨테이너 안에서 5만 명 실행은 한 번도 돌려 보지 않았다 — 확인하지 않은 것을 기본값으로 두지 않는다. 환경변수로 고를 수는 있게 했다 |
| C (파이프라인을 profile 로 분리) | `docker compose up` 만으로는 파이프라인이 돌지 않아 SYS-001 "하나로 전체 실행"을 채우지 못한다 |
| D (동시에 띄운다) | 화면이 바로 뜨는 장점은 있다. 그러나 결과가 생기기 전 몇 분 동안 첫 화면이 "없음" 안내이고, 그중 `/` 의 문구는 지금 낡았다. 파이프라인이 실패했을 때도 화면은 떠 있어 실패가 덜 드러난다 |
| E (결과 파일을 넣어 둔다) | 파이프라인을 돌리지 않는 "실행"이다. 생성물을 커밋하지 않는 규칙과 어긋난다 |
| 측정 게시(`python -m src.measurement.publish`)도 `pipeline` 에 넣는다 | `results/` 가 볼륨이면 게시가 cross-device 오류로 실패한다(조사 7행). 볼륨 자리를 바꾸면 되지만, 컨테이너의 Event Sink(`data/raw`)는 비어 있어 게시물은 "수집 0건"뿐이다. 스프린트 세계의 이벤트를 측정 게시로 넘기는 흐름은 검토 · 리뷰된 적이 없어 여기서 새로 만들지 않는다 |
| 호스트의 `./results` · `./data` 를 붙인다(C1 설계안) | 호스트에 남은 예전 결과 · `data/hidden` 이 컨테이너에 섞여 들어올 수 있고, 컨테이너 사용자(uid 1000)와 호스트 소유가 어긋나면 쓰기에 실패한다. 이름 있는 볼륨은 fresh clone 과 같은 빈 상태에서 시작한다 |
| 딥러닝(torch) 포함 이미지를 기본으로 | `WITH_TORCH=1` 은 #207 그대로 선택 사항이다. main CLI 의 `full` 은 torch 없이 돈다 |

## 이 결정이 틀렸다면 어떻게 드러나나

- 다른 기기(amd64 · 메모리가 더 적은 Docker)의 fresh clone 에서 `docker compose up --build` 가 빌드나 `pipeline` 단계에서 실패한다(#232 가 확인할 것).
- 스모크 규모에서 어떤 단계가 `not_run` · `failed` 로 남아 화면이 빈다 — `main_cli.json` 의 단계 상태와 `/sprint` 개요 표로 드러난다.
- 받은 사람이 화면의 스모크 숫자를 발표 숫자와 비교해 "다르다"고 묻는다 — 머리 주석 · README 의 안내가 부족했다는 뜻이다.
- `pipeline` 이 몇 분이 아니라 훨씬 오래 걸린다(느린 장비 · 에뮬레이션) — 기본 규모를 다시 봐야 한다.

## 민감도

- **규모.** `AIROI_CUSTOMERS` 를 키우면 시간과 메모리가 함께 는다. 로컬 정식 실행(5만 명)은 약 2시간 46분이었고, 컨테이너 안
  5만 명 실행은 돌려 보지 않았다 — Docker Desktop 기본 메모리(이 장비 약 3.8 GiB)에서 끝난다고 말할 근거가 없다.
- **순서.** `service_completed_successfully` 를 `service_started` 로 바꾸면 안 D 가 된다. 볼륨 구성 · 격리는 그대로다.
- **포트.** 호스트 3001 이 이미 쓰이면 `dashboard` 가 뜨지 않는다 — `AIROI_DASHBOARD_PORT` 로 피한다.

## 남은 불확실성

- **다른 기기 fresh clone 검증(#232)은 하지 않았다.** 이 기록의 실행은 리드 장비 한 대(arm64)다.
- **컨테이너 안 정식 규모 실행은 하지 않았다.**
- 예전 `docker-compose`(v1) · Docker Desktop 이 아닌 Linux 엔진에서의 동작은 확인하지 못했다(이 장비는 Compose v5.2.0).
- 대시보드는 `Started` 표시 뒤 몇 초가 지나야 응답한다. 상태 검사(healthcheck)는 넣지 않았다.
- `apt` 로 받는 `libgomp1` 의 판은 고정하지 않았다(베이스 이미지는 다이제스트로 고정). OpenMP 런타임 판이 모델 수치를 바꾼다는
  근거는 찾지 못했지만, 정식 수치는 이미지가 아니라 로컬 3.12 가상환경(DR-226)에서 나왔다.
- 대시보드 첫 화면(`/`)은 측정 계층 게시물 화면이라, compose 실행 뒤에도 "게시물이 없습니다"와 낡은 안내 문구가 보인다.
  스프린트 결과는 `/sprint` 에 있다. 문구 수정과 첫 화면을 무엇으로 할지는 대시보드 쪽 결정으로 남긴다.
- 매번 `docker compose up` 이 파이프라인을 다시 돌려 `data` · `models` · `results` 볼륨에 실행이 쌓인다. 지우는 것은
  `docker compose down --volumes` 다.
