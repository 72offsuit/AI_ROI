"""AI 대 규칙 증분이익의 고객 단위 쌍 부트스트랩 구간 · 탐색 RCT 팔 Balance Check (#220 · DR-226 H3).

판정 규칙은 `docs/decisions/DR-226-gate3-freeze.md` H3 이 결과를 보기 전에 정했다. 이 스크립트는 그 규칙을
그대로 옮긴다. 반복 수 · 난수 seed · 신뢰수준 · 비교 쌍 · SMD 기준은 모듈 상수이고 명령 인자로 바꿀 수 없다 —
결과를 보고 바꾸면 Holdout 으로 고른 것이 된다(HOLD-002).

실행(저장소 루트, 실행과 같은 커밋):
    python scripts/ai_vs_rule.py <결과 폴더> --out <json 경로>
    python scripts/ai_vs_rule.py <결과 폴더> --blind    # 수치 없이 일치 여부만 — 개발 실행 점검용

읽는 것은 실행이 남긴 것뿐이다. 결과 폴더의 `strategy_comparison.json` · `run_meta.json` · `branch_invariance.json`(B-9),
그 안에 적힌 분기 원본(`raw`) · 본선 t2 원본 · 교환 묶음 경로, 탐색 RCT 배정표 · 분기 배정 파일(S1 · S6), Feature Store
`features_t1`. 실행 루프는 바꾸지 않는다.

순서 — 앞 단계가 막히면 뒤 단계를 하지 않는다(#344 리뷰):
    1. 같은 실행인가 — 세 결과 파일의 run_id 가 같아야 한다.
    2. Balance Check · AT-STR-01 — 통과 여부만 내는 점검.
    3. B-9(분기 간 대조)가 `same` 이고, 그 보고서의 분기별 내용 근거가 같은 실행의 실행 당시 읽기 근거와 같은가
       (`gate2_lock` B-9 와 같은 함수). 아니면 판정 불가 — 구간 · 판정을 계산하지 않는다.
    4. 분석이 실제로 읽는 분기 원본(S1 · S5 · S6)이 B-9 가 대조한 원본이고, 행 내용이 실행 당시 지문과 같은가.
       `branch_invariance` 의 검증 함수를 그대로 부르고, 지문을 낸 그 한 번의 읽기로 고객별 값을 계산한다.
    5. identity — 고객별 값의 합 − 고정비 = 기록된 분기 기여이익, 쌍의 합 = 기록된 `incremental_profit_vs_S1`.
    6. 쌍 부트스트랩 구간과 통계적 방향.

고객별 기여이익 — H3 "Σ(고객별 S5 기여이익 − S1 기여이익)":
    기여이익 = 매출 − COGS − 배송보조 − 메시지 − 캠페인 고정비   (`economics.contribution_profit`)
    앞의 넷은 주문 · 발송 단위라 고객으로 나뉜다. 고객별 이벤트에 측정 계층의 조립(`assemble_orders` ·
    `assemble_campaign`)과 계산 함수(`cogs` · `shipping_subsidy` · `message_cost`)를 그대로 부른다 — 정의를
    다시 쓰지 않는다. 캠페인 고정비는 캠페인 수 × 단가라 고객에게 나눌 근거가 없다. 분기 상수로 두고
    합계에서만 뺀다. 그래서 부트스트랩에서도 고정비 차이는 상수다.

종료 코드
    0  분석 완료
    1  불일치 — 분기 원본 내용 지문 또는 identity. 구간 · 판정을 내지 않았다
    2  입력 오류 — 파일 · 키 없음, 값을 읽을 수 없음, run_id 다름, 팔 결손 · 표본 부족, 고객 ID 중복, 명부 밖 고객
    3  판정 불가 — B-9 가 `same` 이 아니거나 확인되지 않았다(DR-226 H3). 구간 · 판정을 계산하지 않았다
`--blind` 에서는 어떤 오류도 데이터에 달린 문장 없이 고정 문구와 종료 코드만 낸다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
import warnings
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# ── DR-226 H3 — 결과 전에 고정한 값. 바꾸려면 DR-226 「번복 기록」이 먼저다 ─────────────────────────────

BOOTSTRAP_B = 10_000
BOOTSTRAP_SEED = 20260910
CI_LEVEL = 0.95
#: 한 번에 뽑는 반복 수. 난수 흐름이 이 값에 달려 있으므로 seed 와 함께 고정한다.
BOOTSTRAP_CHUNK = 200
BASELINE = "S1"
PRIMARY = ("S5", BASELINE)
SECONDARY = ("S6", BASELINE)
#: 분석이 읽는 분기 — 원본 내용 지문을 실행 당시와 대조하는 대상.
ANALYZED_BRANCHES: tuple[str, ...] = tuple(sorted({*PRIMARY, *SECONDARY}))
SMD_THRESHOLD = 0.1
CONTROL_ARM = "T0"
#: H3 이 정한 탐색 RCT 팔 — 대조군 T0 과 처치 팔 T1~T4. 하나라도 빠지거나 다른 팔이 있으면 판정하지 않는다.
REQUIRED_ARMS: tuple[str, ...] = ("T0", "T1", "T2", "T3", "T4")
#: 팔마다 공변량별로 결측 아닌 값이 이만큼은 있어야 SMD 를 낸다. 표본분산(ddof=1)은 2명부터 정의된다 — 그보다 적으면
#: 균형을 판정할 수 없으므로 통과로 세지 않고 입력 오류로 멈춘다(빠진 팔이 "전부 통과"로 읽히지 않게, #344 리뷰).
MIN_ARM_N = 2
#: 탐색 RCT 팔 균형을 보는 관측 공변량 — Feature Store `features_t1`(t1 미만 이벤트) 열 이름.
BALANCE_COVARIATES: tuple[str, ...] = ("frequency_90d", "aov_90d", "recency", "monetary_90d", "tenure_days")
FEATURE_TABLE = "features_t1"
#: identity · 금액 비교 허용 오차(원). 값이 정수 원의 합이라 float64 에서 정확해야 한다.
IDENTITY_TOL = 1e-6

EXIT_OK = 0
EXIT_MISMATCH = 1
EXIT_INPUT = 2
EXIT_B9 = 3

VERDICT_AI = "같은 예산 상한에서 AI 전략의 증분이익이 규칙(S1)보다 크다"
VERDICT_RULE = "같은 예산 상한에서 규칙(S1)의 증분이익이 AI 전략보다 크다"
VERDICT_NONE = "이 실험에서 차이를 확인하지 못했다"
#: 주 비교 판정 문장은 통계적 방향이다 — 프로젝트 성공 여부와 같은 말이 아니다(#344 리뷰, ROI-006).
STATISTICAL_DIRECTION = "통계적 방향"
PROJECT_SUCCESS_NOTE = ("프로젝트 성공 여부는 통계적 방향만으로 정하지 않는다 — ROI-006 점검(roi_case · guardrails) · "
                        "보조 비교 · Balance Check 를 함께 적는다(DR-226 H3)")
SECONDARY_LABEL = "보조 비교 — 판정 문장은 주 비교 하나로만 쓴다. 다중성 보정을 하지 않았다"
AT_STR_01_FAIL = "AT-STR-01 미충족 — 보조 비교 해석 불가"

OUTCOME_TEXT = {
    "ok": "분석 완료",
    "identity_mismatch": "identity 불일치 — 구간 · 판정을 내지 않았다",
    "content_mismatch": "분기 원본 내용이 실행 당시 지문과 다르다 — 구간 · 판정을 계산하지 않았다",
    "b9_unconfirmed": "판정 불가 — B-9 가 same 이 아니거나 확인되지 않았다. 구간 · 판정을 계산하지 않았다",
}
BLIND_MESSAGES = {
    EXIT_MISMATCH: "ai_vs_rule: 불일치 — blind 모드라 세부를 숨긴다",
    EXIT_INPUT: "ai_vs_rule: 입력 오류 — blind 모드라 세부를 숨긴다",
    EXIT_B9: "ai_vs_rule: 판정 불가(B-9) — blind 모드라 세부를 숨긴다",
}


#: 고객 단위로 나뉘는 기여이익 구성요소를 낳는 이벤트. 나머지 경제 이벤트(캠페인 ID 만 가진 것)는 캠페인 수,
#: 곧 분기 상수인 고정비에만 들어간다.
CUSTOMER_EVENT_TYPES = frozenset({"purchase", "coupon_use", "push_sent"})


class InputError(Exception):
    """판정하지 않았다 — 입력이 이 분석의 전제와 맞지 않는다(종료 코드 2)."""


# ── 읽기 ──────────────────────────────────────────────────────────────────────────────────────────


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """JSON 객체의 키가 겹치면 거부한다 — 기본 해석은 뒤의 값으로 조용히 덮는다(배정표의 고객 ID 중복을 놓친다)."""
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise InputError(f"JSON 키가 겹친다 — {key!r}")
        out[key] = value
    return out


def _read_json(path: Path) -> dict[str, Any]:
    path = Path(path)
    if not path.is_file():
        raise InputError(f"파일이 없다 — {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_no_duplicate_keys)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise InputError(f"JSON 을 읽을 수 없다 — {path}: {error}") from error
    if not isinstance(data, dict):
        raise InputError(f"JSON 최상위가 객체가 아니다 — {path}")
    return data


def _number(value: Any, what: str) -> float:
    """기록된 금액을 숫자로. 없거나 · 숫자가 아니거나 · 유한하지 않으면 입력 오류다(원 값은 `--out` 진단에만 남는다)."""
    if value is None or isinstance(value, bool):
        raise InputError(f"{what} 값이 없거나 숫자가 아니다 — {value!r}")
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise InputError(f"{what} 값을 숫자로 읽을 수 없다 — {value!r}") from error
    if not math.isfinite(number):
        raise InputError(f"{what} 값이 유한하지 않다 — {value!r}")
    return number


# ── 고객별 기여이익 ─────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class BranchProfit:
    per_customer: Mapping[str, float]
    """고객별 매출 − COGS − 배송보조 − 메시지 비용. 경제 이벤트가 없는 고객은 빠진다(값 0)."""
    fixed_cost: float
    """캠페인 고정비 — 분기 상수."""
    total: float
    """측정 계층 `contribution_profit` 을 분기 전체에 한 번 부른 값."""
    customers: frozenset[str]
    """교환 묶음 고객 명부 — 부트스트랩의 모집단."""


def _ok(metric: Any, what: str) -> float:
    from src.measurement.schema import MetricStatus

    if metric.status is not MetricStatus.OK:
        raise InputError(f"{what} 이 ok 가 아니다 — {metric.reason_code}: {metric.reason_detail}")
    return float(metric.value)


def customer_profit(events: Sequence[Mapping[str, object]], bundle: Any, config: Any,
                    customers: Iterable[str]) -> BranchProfit:
    """분기 창 이벤트를 고객으로 나눠 측정 계층 함수로 고객별 기여이익(고정비 제외)을 낸다."""
    from src.measurement import economics as ec
    from src.measurement import publish as mp

    simulator = mp.partition_by_source(events).simulator
    by_customer: dict[str, list[Mapping[str, object]]] = defaultdict(list)
    for event in simulator:
        if event.get("event_type") not in CUSTOMER_EVENT_TYPES:
            continue
        customer = event.get("customer_id")
        if not isinstance(customer, str):
            raise InputError(f"{event.get('event_type')} 이벤트에 customer_id 가 없다 — 고객으로 나눌 수 없다")
        by_customer[customer].append(event)

    roster = frozenset(customers)
    outside = sorted(set(by_customer) - roster)
    if outside:
        raise InputError(f"명부 밖 고객 {len(outside)}명의 이벤트 — 예: {outside[:3]}")

    per_customer: dict[str, float] = {}
    for customer, own in by_customer.items():
        orders = mp.assemble_orders(own, bundle)
        campaign = mp.assemble_campaign(own, bundle)
        value = -_ok(ec.message_cost(campaign, config=config), f"{customer} 메시지 비용")
        if orders:
            value += sum(order.order_amount for order in orders)
            value -= sum(_ok(ec.cogs(order), f"{customer} 주문 {order.order_id} COGS") for order in orders)
            value -= _ok(ec.shipping_subsidy(orders, config=config), f"{customer} 배송보조")
        per_customer[customer] = value

    orders_all = mp.assemble_orders(simulator, bundle)
    campaign_all = mp.assemble_campaign(simulator, bundle)
    return BranchProfit(
        per_customer=per_customer,
        fixed_cost=_ok(ec.campaign_fixed_cost(campaign_all, config=config), "캠페인 고정비"),
        total=_ok(ec.contribution_profit(orders_all, campaign_all, config=config), "분기 기여이익"),
        customers=roster,
    )


def is_economic(event: Mapping[str, Any]) -> bool:
    """실행의 `run_sprint.economic_events` 와 같은 거르기 — 시험이 같은 원본에서 두 결과를 대조한다.

    그 함수는 경로를 받아 직접 읽는다. 여기서는 내용 지문을 낸 그 한 번의 읽기에서 거르기 위해 조건만 같게 쓴다.
    """
    from src.orchestration import run_sprint as rs

    return event.get("event_type") in rs.ECONOMIC_EVENT_TYPES or isinstance(event.get("campaign_id"), str)


def load_bundle(bundle_root: Path) -> Any:
    from src.measurement import exchange as ex
    from src.measurement.sink import EventSource

    bundle = ex.read_exchange(bundle_root, EventSource.SIMULATOR)
    if bundle is None:
        raise InputError(f"교환 묶음이 없다 — {bundle_root}")
    return bundle


def branch_profit(events: Sequence[Mapping[str, object]], bundle: Any) -> BranchProfit:
    """실행과 같은 경제 설정으로 `customer_profit` 을 부른다."""
    from src.measurement import config_loader
    from src.orchestration import run_sprint as rs

    config = config_loader.load_economic_config(rs.ECONOMIC_CONFIG).cost_accounting
    return customer_profit(events, bundle, config, bundle.signup_dates)


def residual(branch: BranchProfit) -> float:
    """Σ 고객별 값 − 고정비 − 측정 계층 합계. 0 이어야 한다."""
    return math.fsum(branch.per_customer.values()) - branch.fixed_cost - branch.total


# ── 같은 실행 · B-9 · 분기 원본 내용 (#344 리뷰) ───────────────────────────────────────────────────


def bind_run(comparison: Mapping[str, Any], run_meta: Mapping[str, Any], report: Mapping[str, Any]) -> str:
    """세 결과 파일이 같은 실행을 가리키는지 — run_id 가 모두 있고 같아야 한다."""
    from src.orchestration import branch_invariance as bi

    ids = {"strategy_comparison.json": comparison.get("run_id"), "run_meta.json": run_meta.get("run_id"),
           bi.RESULT_FILE: report.get("run_id")}
    if not all(isinstance(v, str) and v.strip() for v in ids.values()) or len(set(ids.values())) != 1:
        raise InputError(f"결과 파일의 run_id 가 같은 실행을 가리키지 않는다 — {ids}")
    return str(ids["run_meta.json"])


def b9_state(report: Mapping[str, Any], comparison: Mapping[str, Any], run_id: str) -> dict[str, Any]:
    """B-9(분기 간 대조) 상태. `same` 은 보고서가 same 이고 그 근거가 같은 실행의 실행 당시 읽기 근거와 같을 때뿐이다.

    근거 대조는 GATE 2 봉인 조건 B-9 와 같은 함수(`reads_in_comparison` · `report_evidence_problems`)를 부른다.
    `status`: ok · incomplete · not_run, `result`: same · differs · None(`branch_invariance.branch_invariance`).
    """
    from src.orchestration import branch_invariance as bi

    problems = bi.report_evidence_problems(report, bi.reads_in_comparison(comparison, run_id))
    status, complete, result = report.get("status"), report.get("complete"), report.get("result")
    return {
        "rule": "status = ok · complete = true · result = same · 분기별 내용 근거 = 같은 실행의 실행 당시 읽기 근거",
        "status": status, "complete": complete, "result": result,
        "evidence_problems": problems,
        "same": status == "ok" and complete is True and result == "same" and not problems,
    }


def verified_events(strategy: str, record: Mapping[str, Any], run_meta: Mapping[str, Any], recorded: Any,
                    history_t2: Any, history: list[bytes]) -> tuple[list[dict[str, Any]] | None, str | None]:
    """분석이 읽을 분기 원본을 B-9 와 같은 근거로 검증하면서 한 번 읽는다 — `(경제 이벤트, None)` 또는 `(None, 사유)`.

    1. 측정 기록의 `raw_root` = 실행 기록 `run_meta.raw_roots[분기]`(B-9 가 대조한 원본).
    2. `verify_branch_read` — 실행 당시 읽기 근거(실행 ID · 파일 · 크기 · 행 수)와 지금 디스크.
    3. 같은 한 번의 읽기로 행 내용 지문을 모으고(`_hashed`) 경제 이벤트를 거른다. 읽는 동안 파일이 그대로였는지(`_unchanged`),
       본선 + 분기 내용 다이제스트가 실행 당시 값과 같은지(`content_mismatch`) 본다 — 두 고객의 귀속을 바꾸면 여기서 드러난다.
    4. 거른 경제 이벤트 수 = 실행이 기록한 `n_events_read`.
    """
    from src.measurement import sink
    from src.orchestration import branch_invariance as bi

    raw_roots = run_meta.get("raw_roots") or {}
    if strategy not in raw_roots:
        raise InputError(f"run_meta.raw_roots 에 {strategy} 가 없다")
    root = Path(str(record["raw_root"]))
    if root.resolve() != Path(str(raw_roots[strategy])).resolve():
        return None, "분석이 읽을 분기 원본이 실행 기록(run_meta.raw_roots)의 분기 원본과 다르다"
    proof, why = bi.verify_branch_read(root, recorded, history_t2)
    if why is not None:
        return None, why
    hashes: list[bytes] = []
    try:
        events = [event for event in bi._hashed(sink.read_events(root), hashes) if is_economic(event)]
    except ValueError as error:
        return None, f"분기 원본 행의 내용 지문을 낼 수 없다: {error}"
    except OSError as error:
        raise InputError(f"{strategy} 분기 원본을 읽을 수 없다 — {error}") from error
    if not bi._unchanged(root, proof):
        return None, "읽는 도중 분기 원본 파일이 바뀌었다"
    mismatch = bi.content_mismatch(recorded, history, hashes)
    if mismatch is not None:
        return None, mismatch
    if record.get("n_events_read") != len(events):
        return None, f"경제 이벤트 수가 실행 기록과 다르다(기록 {record.get('n_events_read')!r} · 지금 {len(events)})"
    return events, None


def bundle_problem(bundle: Any, record: Mapping[str, Any]) -> str | None:
    """교환 묶음이 실행이 읽은 묶음인지 — 실행 기록의 주문 수 · 생성 시각과 대조한다. 내용 다이제스트는 실행 기록에 없다."""
    from src.measurement.timeparse import parse_datetime

    then = record.get("bundle") or {}
    if then.get("status") != "ok":
        return "실행 당시 교환 묶음 기록이 ok 가 아니다"
    if then.get("orders") != len(bundle.orders):
        return f"교환 묶음 주문 수가 실행 기록과 다르다(기록 {then.get('orders')!r} · 지금 {len(bundle.orders)})"
    try:
        recorded_at = parse_datetime(str(then.get("generated_at")))
    except ValueError:
        return "실행 기록의 교환 묶음 생성 시각을 읽을 수 없다"
    if recorded_at != bundle.generated_at:
        return "교환 묶음 생성 시각이 실행 기록과 다르다"
    return None


# ── 쌍 부트스트랩 ────────────────────────────────────────────────────────────────────────────────


def paired_diffs(strategy: BranchProfit, baseline: BranchProfit) -> tuple[Any, float]:
    """(고객별 차이 배열, 고정비 차이). 모집단은 두 분기의 같은 명부다 — 다르면 입력 오류."""
    import numpy as np

    if strategy.customers != baseline.customers:
        raise InputError("두 분기의 고객 명부가 다르다 — 같은 세계의 분기가 아니다")
    order = sorted(baseline.customers)
    diffs = np.fromiter(
        (strategy.per_customer.get(c, 0.0) - baseline.per_customer.get(c, 0.0) for c in order),
        dtype=np.float64, count=len(order))
    return diffs, strategy.fixed_cost - baseline.fixed_cost


def bootstrap_totals(diffs: Any, constant: float, *, b: int = BOOTSTRAP_B, seed: int = BOOTSTRAP_SEED,
                     chunk: int = BOOTSTRAP_CHUNK) -> Any:
    """고객을 복원 추출해 N 명을 뽑고 Σ 차이 − 고정비 차이를 b 번. 반환은 길이 b 배열."""
    import numpy as np

    n = len(diffs)
    if n == 0:
        raise InputError("모집단이 비었다")
    rng = np.random.default_rng(seed)
    out = np.empty(b, dtype=np.float64)
    for start in range(0, b, chunk):
        size = min(chunk, b - start)
        index = rng.integers(0, n, size=(size, n))
        out[start:start + size] = diffs[index].sum(axis=1) - constant
    return out


def percentile_interval(totals: Any, level: float = CI_LEVEL) -> tuple[float, float]:
    import numpy as np

    tail = (1.0 - level) / 2.0 * 100.0
    lower, upper = np.percentile(totals, [tail, 100.0 - tail])
    return float(lower), float(upper)


def verdict(lower: float, upper: float) -> str:
    """H3 판정(통계적 방향) — 하한 > 0 · 상한 < 0 · 그 밖(0 포함). 경계 0 은 '포함'이다."""
    if lower > 0:
        return VERDICT_AI
    if upper < 0:
        return VERDICT_RULE
    return VERDICT_NONE


# ── AT-STR-01 ────────────────────────────────────────────────────────────────────────────────────


def _assignments(path: Any, what: str) -> dict[str, str]:
    data = _read_json(Path(str(path)))
    assigned = data.get("assignments")
    if not isinstance(assigned, dict) or not all(isinstance(v, str) for v in assigned.values()):
        raise InputError(f"{what} 배정 파일의 assignments 가 {{고객: 처치}} 가 아니다")
    return assigned


def at_str_01(comparison: Mapping[str, Any], run_meta: Mapping[str, Any]) -> dict[str, Any]:
    """SRS AT-STR-01 — S6 대상 = S1 대상(T0 제외) · S6 계획 비용 ≤ C_rule. 값 없이 판정 상태만 본다(#343 리뷰).

    실행 루프와 같은 함수(`run_sprint.s6_rule_check`)를 분기 배정 파일에 다시 부르고, 실행이 남긴
    `rule_target_check` · `budget_guardrail`(계획 비용 ≤ C_rule) 과 대조한다. 셋이 모두 충족일 때만 `met`.
    """
    from src.orchestration import run_sprint as rs

    s6 = (comparison.get("strategy_details") or {}).get(SECONDARY[0]) or {}
    files = (run_meta.get("assignment_files") or {}).get("strategies") or {}
    missing = [s for s in (BASELINE, SECONDARY[0]) if s not in files]
    if missing:
        raise InputError(f"run_meta.assignment_files.strategies 에 {missing} 가 없다")
    recorded = s6.get("rule_target_check")
    if not isinstance(recorded, Mapping):
        raise InputError("S6 의 rule_target_check(AT-STR-01 실행 기록)가 없다")
    planned = s6.get("planned_cost_krw")
    check = rs.s6_rule_check(_assignments(files[BASELINE], BASELINE), _assignments(files[SECONDARY[0]], SECONDARY[0]),
                             None if planned is None else _number(planned, "S6 계획 비용"), run_meta.get("budget"),
                             explicit_budget_krw=recorded.get("explicit_budget_krw"))
    guard = s6.get("budget_guardrail") or {}
    guard_planned = guard.get("planned") or {}
    guard_within = None
    if guard.get("status") == "ok" and guard_planned.get("value_krw") is not None and guard.get("c_rule_krw") is not None:
        guard_within = (_number(guard_planned["value_krw"], "S6 budget_guardrail 계획 비용")
                        <= _number(guard["c_rule_krw"], "S6 budget_guardrail C_rule") + IDENTITY_TOL)
    within = check.get("within_c_rule") is True and guard_within is True
    return {
        "rule": "SRS AT-STR-01 — S6 대상 = S1 대상(T0 제외) · S6 계획 비용 ≤ C_rule",
        "same_targets": check.get("same_targets"),
        "planned_within_c_rule": within,
        "budget_guardrail_status": guard.get("status"),
        "recomputed_passed": check.get("passed"),
        "recorded_passed": recorded.get("passed"),
        "matches_record": check.get("passed") == recorded.get("passed"),
        "reason": check.get("reason"),
        "met": check.get("passed") is True and recorded.get("passed") is True and within,
        "detail": {k: check.get(k) for k in ("n_s1_targets", "n_s6_targets", "n_only_in_s1", "n_only_in_s6",
                                             "s6_planned_cost_krw", "c_rule_krw")},
    }


# ── Balance Check ────────────────────────────────────────────────────────────────────────────────


def smd(treated: Sequence[float], control: Sequence[float]) -> float:
    """표준화 평균 차 (평균_t − 평균_c) / √((분산_t + 분산_c) / 2), 표본분산(ddof=1)."""
    import numpy as np

    t = np.asarray(treated, dtype=np.float64)
    c = np.asarray(control, dtype=np.float64)
    if len(t) < 2 or len(c) < 2:
        return math.nan
    pooled = math.sqrt((t.var(ddof=1) + c.var(ddof=1)) / 2.0)
    diff = float(t.mean() - c.mean())
    if pooled == 0.0:
        return 0.0 if diff == 0.0 else math.inf
    return diff / pooled


def balance_check(features: Any, arms: Mapping[str, str], covariates: Sequence[str] = BALANCE_COVARIATES,
                  control: str = CONTROL_ARM, required: Sequence[str] = REQUIRED_ARMS) -> dict[str, Any]:
    """H3 의 처치 팔(T1~T4) 각각 대 대조군(T0)의 공변량별 SMD. 결측이 있으면 결측 여부의 SMD 도 함께 본다.

    팔이 빠지거나 더 있거나, Feature Store 와 맞춘 뒤 어느 팔 · 공변량의 결측 아닌 값이 `MIN_ARM_N` 명보다 적으면
    판정하지 않는다(입력 오류) — 남은 팔만으로 "전부 통과"를 내지 않는다.
    """
    missing_cols = [c for c in covariates if c not in features.columns]
    if missing_cols:
        raise InputError(f"Feature Store 에 공변량이 없다 — {missing_cols}")
    if features.index.has_duplicates:
        raise InputError("Feature Store 의 고객 ID 가 겹친다")
    seen = set(arms.values())
    if seen != set(required):
        raise InputError(f"배정표의 팔이 {list(required)} 와 다르다 — 빠짐 {sorted(set(required) - seen)} · "
                         f"추가 {sorted(seen - set(required))}")
    groups: dict[str, list[str]] = {arm: [] for arm in required}
    missing_by_arm: dict[str, int] = {arm: 0 for arm in required}
    for cid, arm in sorted(arms.items()):
        if cid in features.index:
            groups[arm].append(cid)
        else:
            missing_by_arm[arm] += 1
    rows: list[dict[str, Any]] = []
    for arm in (a for a in required if a != control):
        for name in covariates:
            t = features.loc[groups[arm], name]
            c = features.loc[groups[control], name]
            short = {a: int(v.notna().sum()) for a, v in ((arm, t), (control, c)) if int(v.notna().sum()) < MIN_ARM_N}
            if short:
                raise InputError(f"{arm} 대 {control} · {name}: 결측 아닌 값이 {MIN_ARM_N}명 미만인 팔 {short} — "
                                 "표본분산(ddof=1)을 낼 수 없어 균형을 판정하지 않는다")
            checks = [(name, t.dropna().tolist(), c.dropna().tolist())]
            if t.isna().any() or c.isna().any():
                checks.append((f"{name}__missing", t.isna().astype(float).tolist(), c.isna().astype(float).tolist()))
            for label, tv, cv in checks:
                value = smd(tv, cv)
                rows.append({"arm": arm, "covariate": label, "n_treated": len(tv), "n_control": len(cv),
                             "smd": value, "pass": bool(math.isfinite(value) and abs(value) < SMD_THRESHOLD)})
    return {
        "definition": f"|SMD| < {SMD_THRESHOLD} (Austin 2009), 각 팔 대 {control}, ddof=1 · 결측은 빼고 결측 여부를 따로",
        "required_arms": list(required),
        "covariates": list(covariates),
        "n_assigned": len(arms),
        "n_without_features": sum(missing_by_arm.values()),
        "without_features_by_arm": missing_by_arm,
        "arm_counts": {arm: len(ids) for arm, ids in groups.items()},
        "rows": rows,
        "all_pass": bool(rows) and all(row["pass"] for row in rows),
        "persona_balance": "시뮬 팀 통보 필요 — 페르소나 분포(SIM-010)는 시스템 팀이 볼 수 없다. 미충족이면 uplift 해석에 '판정 불가'",
    }


def load_balance_inputs(run_meta: Mapping[str, Any]) -> tuple[Any, dict[str, str]]:
    import pandas as pd

    try:
        rct_path = Path(run_meta["assignment_files"]["rct"])
        store = Path(run_meta["persistence"]["features"]["root"])
    except (KeyError, TypeError) as error:
        raise InputError(f"run_meta.json 에 RCT 배정표 · Feature Store 경로가 없다 — {error}") from error
    rct = _read_json(rct_path)
    if rct.get("kind") != "exploration_rct":
        raise InputError(f"탐색 RCT 배정표가 아니다 — kind={rct.get('kind')!r}")
    assigned = rct.get("assignments")
    if not isinstance(assigned, dict) or not all(isinstance(v, str) for v in assigned.values()):
        raise InputError("탐색 RCT 배정표의 assignments 가 {고객: 팔} 이 아니다")
    manifest = _read_json(store / "manifest.json")
    table = (manifest.get("tables") or {}).get(FEATURE_TABLE)
    if not isinstance(table, Mapping) or "file" not in table:
        raise InputError(f"Feature Store manifest 에 {FEATURE_TABLE} 가 없다")
    try:
        frame = pd.read_parquet(store / table["file"])
    except (OSError, ValueError) as error:
        raise InputError(f"Feature Store {FEATURE_TABLE} 를 읽을 수 없다 — {error}") from error
    return index_by_customer(frame, table.get("index_name")), dict(assigned)


def index_by_customer(frame: Any, index_name: str | None) -> Any:
    """Feature Store parquet 는 고객 ID 를 열로 싣는다(manifest `index_name`). 그 열을 인덱스로 세운다.

    이미 그 이름의 인덱스여도, 열이어도 고객 ID 가 겹치면 입력 오류다 — 겹치면 팔별 행이 부풀거나 줄어든다.
    """
    name = index_name or "customer_id"
    if frame.index.name == name:
        if frame.index.has_duplicates:
            raise InputError(f"Feature Store 표의 {name!r} 인덱스가 겹친다")
        return frame
    if name not in frame.columns:
        raise InputError(f"Feature Store 표에 고객 ID 열 {name!r} 이 없다")
    if frame[name].duplicated().any():
        raise InputError(f"Feature Store 표의 {name!r} 이 겹친다")
    return frame.set_index(name)


# ── 조립 ──────────────────────────────────────────────────────────────────────────────────────────


def _recorded_profit(details: Mapping[str, Any], strategy: str) -> float:
    record = (details.get(strategy) or {}).get("measured_economics") or {}
    metric = (record.get("metrics") or {}).get("contribution_profit") or {}
    if record.get("status") != "ok" or metric.get("status") != "ok":
        raise InputError(f"{strategy} 의 기록된 기여이익이 ok 가 아니다")
    return _number(metric.get("value"), f"{strategy} 기록된 기여이익")


def _row(rows: Iterable[Mapping[str, Any]], strategy: str) -> Mapping[str, Any]:
    for row in rows:
        if row.get("id") == strategy:
            return row
    raise InputError(f"strategies 에 {strategy} 행이 없다")


TABLE_KEYS = ("id", "name", "n_targeted", "revenue", "marketing_cost", "contribution_profit", "retention_rate",
              "churn_rate", "incremental_profit_vs_S1", "incremental_marketing_cost", "roi", "roi_status",
              "roi_case", "guardrails", "flags")


def _finish(result: dict[str, Any], outcome: str) -> dict[str, Any]:
    codes = {"ok": EXIT_OK, "identity_mismatch": EXIT_MISMATCH, "content_mismatch": EXIT_MISMATCH,
             "b9_unconfirmed": EXIT_B9}
    return {**result, "outcome": outcome, "outcome_text": OUTCOME_TEXT[outcome], "exit_code": codes[outcome]}


def analyze(run_dir: Path) -> dict[str, Any]:
    """결과 폴더 하나를 분석한다. 모듈 설명의 순서대로 보고, 막힌 단계 뒤는 계산하지 않는다."""
    from src.orchestration import branch_invariance as bi

    run_dir = Path(run_dir)
    comparison = _read_json(run_dir / "strategy_comparison.json")
    run_meta = _read_json(run_dir / "run_meta.json")
    report = _read_json(run_dir / bi.RESULT_FILE)
    run_id = bind_run(comparison, run_meta, report)
    details = comparison.get("strategy_details") or {}
    rows = comparison.get("strategies") or []
    config_path = REPO_ROOT / "config" / "economic_config.yaml"
    result: dict[str, Any] = {
        "run_id": run_id,
        "seed": run_meta.get("seed"),
        "rule": "docs/decisions/DR-226-gate3-freeze.md H3",
        "method": {
            "unit": "고객 단위 쌍 부트스트랩 — 교환 묶음 고객 명부 N 명에서 복원 추출 N 명",
            "b": BOOTSTRAP_B, "seed": BOOTSTRAP_SEED, "chunk": BOOTSTRAP_CHUNK,
            "interval": f"{int(CI_LEVEL * 100)}% 백분위",
            "fixed_cost": "캠페인 고정비는 분기 상수 — 고객에게 나누지 않고 차이를 합계에서만 뺀다",
        },
        "economic_config_sha256": hashlib.sha256(config_path.read_bytes()).hexdigest(),
    }
    # 분기 원본 읽기가 오래 걸리므로 가벼운 점검을 먼저 한다.
    result["balance"] = balance_check(*load_balance_inputs(run_meta))
    result["at_str_01"] = at_str_01(comparison, run_meta)
    result["b9"] = b9_state(report, comparison, run_id)
    if not result["b9"]["same"]:
        return _finish(result, "b9_unconfirmed")

    history_t2 = (run_meta.get("event_read_evidence") or {}).get("t2")
    history, why = bi.history_hashes(history_t2)
    recorded = bi.reads_in_comparison(comparison, run_id)
    content: dict[str, dict[str, Any]] = {}
    branches: dict[str, BranchProfit] = {}
    for strategy in ANALYZED_BRANCHES:
        record = (details.get(strategy) or {}).get("measured_economics") or {}
        if "raw_root" not in record or "bundle_root" not in record:
            raise InputError(f"{strategy} 의 분기 원본 · 묶음 경로가 기록에 없다")
        if history is None:
            content[strategy] = {"match": False, "problem": why}
            continue
        events, problem = verified_events(strategy, record, run_meta, recorded.get(strategy), history_t2, history)
        if problem is None:
            bundle = load_bundle(Path(record["bundle_root"]))
            problem = bundle_problem(bundle, record)
            if problem is None:
                branches[strategy] = branch_profit(events, bundle)
            del bundle
        del events
        content[strategy] = {"match": problem is None, "problem": problem}
    del history
    result["content"] = content
    if not all(entry["match"] for entry in content.values()):
        return _finish(result, "content_mismatch")

    identity: dict[str, Any] = {}
    for strategy, branch in branches.items():
        recorded_total = _recorded_profit(details, strategy)
        identity[strategy] = {
            "n_customers": len(branch.customers),
            "n_customers_with_economic_events": len(branch.per_customer),
            "fixed_cost": branch.fixed_cost,
            "per_customer_sum_minus_fixed": math.fsum(branch.per_customer.values()) - branch.fixed_cost,
            "measurement_total": branch.total,
            "recorded_total": recorded_total,
            "match": abs(residual(branch)) <= IDENTITY_TOL and abs(branch.total - recorded_total) <= IDENTITY_TOL,
        }

    comparisons: dict[str, Any] = {}
    arrays: dict[str, tuple[Any, float]] = {}
    for label, (strategy, base) in (("primary", PRIMARY), ("secondary", SECONDARY)):
        diffs, constant = paired_diffs(branches[strategy], branches[base])
        point = math.fsum(diffs.tolist()) - constant
        recorded_point = _number(_row(rows, strategy).get("incremental_profit_vs_S1"),
                                 f"{strategy} 기록된 incremental_profit_vs_S1")
        arrays[label] = (diffs, constant)
        comparisons[label] = {
            "pair": f"{strategy} − {base}",
            "metric": "incremental_profit_vs_S1 (Incremental Profit, 원)",
            "n_customers": int(len(diffs)),
            "n_customers_nonzero_diff": int((diffs != 0).sum()),
            "fixed_cost_diff": constant,
            "point": point,
            "recorded_incremental_profit_vs_S1": recorded_point,
            "point_match": abs(point - recorded_point) <= IDENTITY_TOL,
        }
    comparisons["secondary"]["label"] = SECONDARY_LABEL if result["at_str_01"]["met"] else AT_STR_01_FAIL

    ok = all(v["match"] for v in identity.values()) and all(v["point_match"] for v in comparisons.values())
    for label, entry in comparisons.items():
        if label == "primary":
            entry["statistical_direction"] = None
        if not ok:
            entry["interval"] = None
            continue
        diffs, constant = arrays[label]
        started = time.perf_counter()
        lower, upper = percentile_interval(bootstrap_totals(diffs, constant))
        entry["interval"] = {"level": CI_LEVEL, "lower": lower, "upper": upper,
                             "seconds": round(time.perf_counter() - started, 2)}
        if label == "primary":
            entry["statistical_direction"] = verdict(lower, upper)

    result.update({
        "identity_ok": ok,
        "identity": identity,
        "comparisons": comparisons,
        "statistical_direction_label": STATISTICAL_DIRECTION,
        "roi": {s: {k: _row(rows, s).get(k) for k in ("roi", "roi_status", "roi_case", "roi_case_note")}
                for s in (PRIMARY[0], SECONDARY[0])},
        "roi_006": {s: _row(rows, s).get("guardrails") for s in (PRIMARY[0], SECONDARY[0])},
        "project_success_note": PROJECT_SUCCESS_NOTE,
        "table": [{k: row.get(k) for k in TABLE_KEYS} for row in rows],
    })
    return _finish(result, "ok" if ok else "identity_mismatch")


def _yes(value: Any) -> str:
    return {True: "예", False: "아니오"}.get(value, "판정 못 함")


def blind_lines(result: Mapping[str, Any]) -> list[str]:
    """금액 · 구간 · 판정을 빼고 일치 · 통과 여부만. 개발 실행을 DR 병합 전에 점검할 때 쓴다."""
    lines = [f"run_id {result['run_id']} · seed {result['seed']}"]
    balance = result["balance"]
    passed = sum(row["pass"] for row in balance["rows"])
    lines.append(f"Balance Check: {passed}/{len(balance['rows'])} 통과 · 팔 {balance['arm_counts']} · "
                 f"Feature Store 없는 고객 {balance['without_features_by_arm']}")
    at = result["at_str_01"]
    lines.append(f"AT-STR-01: 대상 일치 {_yes(at['same_targets'])} · 계획 비용 ≤ C_rule {_yes(at['planned_within_c_rule'])} · "
                 f"실행 기록과 같은 판정 {_yes(at['matches_record'])} → {'충족' if at['met'] else '미충족'}")
    b9 = result["b9"]
    problems = sorted(b9["evidence_problems"])
    lines.append(f"B-9 분기 간 대조: status={b9['status']} · complete={b9['complete']} · result={b9['result']} · "
                 f"실행 당시 근거와 대조 {'일치' if not problems else '불일치 ' + ','.join(problems)}")
    if result["outcome"] == "b9_unconfirmed":
        lines.append(OUTCOME_TEXT["b9_unconfirmed"])
        return lines
    for strategy, entry in result["content"].items():
        lines.append(f"분기 원본 내용 지문 {strategy}: {'일치' if entry['match'] else '불일치'}")
    if result["outcome"] == "content_mismatch":
        lines.append(OUTCOME_TEXT["content_mismatch"])
        return lines
    for strategy, entry in result["identity"].items():
        lines.append(f"identity {strategy}: {'일치' if entry['match'] else '불일치'} "
                     f"(고객 {entry['n_customers']}명 중 경제 이벤트 {entry['n_customers_with_economic_events']}명)")
    for label, entry in result["comparisons"].items():
        lines.append(f"점추정 {entry['pair']} = 기록된 incremental_profit_vs_S1: "
                     f"{'일치' if entry['point_match'] else '불일치'} · 차이 있는 고객 {entry['n_customers_nonzero_diff']}명")
        if entry.get("interval"):
            lines.append(f"  부트스트랩 B={BOOTSTRAP_B} 계산 {entry['interval']['seconds']}초 — 구간 · 판정은 출력하지 않는다")
    lines.append(OUTCOME_TEXT[result["outcome"]] if result["outcome"] != "ok" else "분석 완료 — 수치는 출력하지 않았다")
    return lines


def _jsonable(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def _main_blind(run_dir: Path) -> int:
    """blind — 어떤 오류도 데이터에 달린 문장 · traceback · 경고 없이 고정 문구와 종료 코드만 낸다(#344 리뷰)."""
    lines: list[str] | None = None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            result = analyze(run_dir)
            code = int(result["exit_code"])
            lines = blind_lines(result)
    except Exception:  # noqa: BLE001 — 세부(원 값이 들어 있을 수 있다)를 내보내지 않는 것이 이 모드의 계약이다
        code, lines = EXIT_INPUT, None
    if lines is not None:
        print("\n".join(lines))
    if code != EXIT_OK:
        print(BLIND_MESSAGES[code], file=sys.stderr)
    return code


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("run_dir", type=Path, help="실행 결과 폴더(strategy_comparison.json · run_meta.json · branch_invariance.json)")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path, help="분석 결과 JSON 경로")
    mode.add_argument("--blind", action="store_true", help="수치 없이 일치 · 통과 여부만 출력하고 파일을 쓰지 않는다")
    args = parser.parse_args(argv)
    if args.blind:
        return _main_blind(args.run_dir)
    try:
        result = analyze(args.run_dir)
    except InputError as error:
        print(f"입력 오류 — {error}", file=sys.stderr)
        return EXIT_INPUT
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(_jsonable(result), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if result["outcome"] == "ok":
        primary = result["comparisons"]["primary"]
        print(f"{STATISTICAL_DIRECTION}({primary['pair']}): {primary['statistical_direction']}")
        print(f"ROI-006 점검({PRIMARY[0]}): roi_case={result['roi'][PRIMARY[0]].get('roi_case')} · "
              f"guardrails={json.dumps(result['roi_006'][PRIMARY[0]], ensure_ascii=False)}")
        print(PROJECT_SUCCESS_NOTE)
    else:
        print(f"판정 없음 — {result['outcome_text']}")
    print(f"→ {args.out}")
    return int(result["exit_code"])


if __name__ == "__main__":
    sys.exit(main())
