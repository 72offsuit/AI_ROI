# docs/research — 생성 데이터의 외부 근거

스프린트 1(#142) · 이슈 #148. 시뮬레이터가 **데이터를 가져오지 않고 생성**하므로, 생성 모수와 실현 데이터가 외부 실데이터·통계와 맞는지를 여기서 증빙한다.

| 파일 | 내용 |
|---|---|
| `data_grounding.md` | 외부 근거와 판정어. §1 발표용 요약 · §2 근거 확보 현황(35항목) · §3 조정 권고의 외부 근거 · §4 실현 데이터로 볼 stylized fact 와 외부 참고값 · §5 참고문헌. 생성 설정과의 세부 대조 · 기준값 · 판정 규칙은 시뮬 팀 내부 문서에 있다(#163 · #338) |
| `sources.json` | 출처 52건 (url · 연도 · 유형 · 인용 수치 · 어떤 근거로 쓰였는지) |
| `raw_korea.md` · `raw_uplift.md` | 국내 통계 · 업리프트 실험 원자료 메모 |
| `computed/research_*_out.txt` | 외부 원자료 직접 집계 출력 |
| `../../scripts/research/*.py` | 집계 재현 스크립트 (Instacart · dunnhumby Complete Journey · 우리 혼합 모집단) |

원칙: AI 성능 지표(AUC · Qini 등)는 이 근거에 쓰지 않는다. 비교 기준값은 결과를 보기 전에 고정한다(§4).
| `reference_stats.md` · `reference_stats.json` | 공개 실데이터 4종(UCI Online Retail II · Hillstrom · Lenta · X5) 직접 집계 — 구매 간격·객단가 분포 적합, Pareto·지니, 이탈 비율, 처치 ATE·CI, 세그먼트별 음수 ATE 탐색 |
| `../../scripts/research/compute_reference_stats.py` | 위 집계 재현 (입력 경로 인자, 약 1분) |
| `realism_report.md` · `realism_report.json` | 실현 데이터 ↔ stylized fact F1~F17 판정 (`scripts/research/realism_check.py`). ⚠ **F16 은 ground truth(잠재결과 4분면) 집계값**이다 — 시스템 팀은 F16 을 모델 개발 근거로 쓰지 않는다 |
| `customer_model_rationale.md` | 고객 · 고객군 정의 근거(SRS DOC-007 · PRD §5.4 · §17.1, #225) — 가정한 회사 상황, 참고 자료, 고객군별 가정 행동, 생성 수치의 점검 흐름. 공개 문서(숨은 값 없음) |
