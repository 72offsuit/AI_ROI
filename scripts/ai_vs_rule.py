"""AI 대 규칙 증분이익의 고객 단위 쌍 부트스트랩 구간 · 탐색 RCT 팔 Balance Check (#220 · DR-226 H3).

판정 규칙은 `docs/decisions/DR-226-gate3-freeze.md` H3 이 결과를 보기 전에 정했다. 이 스크립트는 그 규칙을
그대로 옮긴다. 반복 수 · 난수 seed · 신뢰수준 · 비교 쌍 · SMD 기준은 모듈 상수이고 명령 인자로 바꿀 수 없다 —
결과를 보고 바꾸면 Holdout 으로 고른 것이 된다(HOLD-002).

실행(저장소 루트, 실행과 같은 커밋):
    python scripts/ai_vs_rule.py <결과 폴더> --out <json 경로>
    python scripts/ai_vs_rule.py <결과 폴더> --blind    # 수치 없이 일치 여부만 — 개발 실행 점검용

읽는 것은 실행이 남긴 것뿐이다. 결과 폴더의 `strategy_comparison.json` · `run_meta.json`, 그 안에 적힌 분기
원본(`raw`) · 교환 묶음 경로, 탐색 RCT 배정표, Feature Store `features_t1`. 실행 루프는 바꾸지 않는다.

고객별 기여이익 — H3 "Σ(고객별 S5 기여이익 − S1 기여이익)":
    기여이익 = 매출 − COGS − 배송보조 − 메시지 − 캠페인 고정비   (`economics.contribution_profit`)
    앞의 넷은 주문 · 발송 단위라 고객으로 나뉜다. 고객별 이벤트에 측정 계층의 조립(`assemble_orders` ·
    `assemble_campaign`)과 계산 함수(`cogs` · `shipping_subsidy` · `message_cost`)를 그대로 부른다 — 정의를
    다시 쓰지 않는다. 캠페인 고정비는 캠페인 수 × 단가라 고객에게 나눌 근거가 없다. 분기 상수로 두고
    합계에서만 뺀다. 그래서 부트스트랩에서도 고정비 차이는 상수다.
    → Σ 고객별 값 − 고정비 가 실행이 기록한 분기 기여이익과, 쌍의 합이 기록된 `incremental_profit_vs_S1` 과
      같아야 한다(identity). 하나라도 다르면 구간을 내지 않고 종료 코드 1 이다.

종료 코드
    0  분석 완료(identity 전부 일치)
    1  identity 불일치 — 구간 · 판정을 내지 않았다
    2  입력 오류 — 파일 · 키 없음, 측정 값이 ok 가 아님, 명부 밖 고객
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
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
SMD_THRESHOLD = 0.1
CONTROL_ARM = "T0"
#: 탐색 RCT 팔 균형을 보는 관측 공변량 — Feature Store `features_t1`(t1 미만 이벤트) 열 이름.
BALANCE_COVARIATES: tuple[str, ...] = ("frequency_90d", "aov_90d", "recency", "monetary_90d", "tenure_days")
FEATURE_TABLE = "features_t1"
#: identity 허용 오차(원). 값이 정수 원의 합이라 float64 에서 정확해야 한다.
IDENTITY_TOL = 1e-6

VERDICT_AI = "같은 예산 상한에서 AI 전략의 증분이익이 규칙(S1)보다 크다"
VERDICT_RULE = "같은 예산 상한에서 규칙(S1)의 증분이익이 AI 전략보다 크다"
VERDICT_NONE = "이 실험에서 차이를 확인하지 못했다"

#: 고객 단위로 나뉘는 기여이익 구성요소를 낳는 이벤트. 나머지 경제 이벤트(캠페인 ID 만 가진 것)는 캠페인 수,
#: 곧 분기 상수인 고정비에만 들어간다.
CUSTOMER_EVENT_TYPES = frozenset({"purchase", "coupon_use", "push_sent"})


class InputError(Exception):
    """판정하지 않았다 — 입력이 이 분석의 전제와 맞지 않는다(종료 코드 2)."""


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


def load_branch(raw_root: Path, bundle_root: Path) -> BranchProfit:
    """실행이 기록한 분기 원본 · 교환 묶음을 읽어 `customer_profit` 을 부른다(실행과 같은 이벤트 거르기)."""
    from src.measurement import config_loader
    from src.measurement import exchange as ex
    from src.measurement.sink import EventSource
    from src.orchestration import run_sprint as rs

    bundle = ex.read_exchange(bundle_root, EventSource.SIMULATOR)
    if bundle is None:
        raise InputError(f"교환 묶음이 없다 — {bundle_root}")
    config = config_loader.load_economic_config(rs.ECONOMIC_CONFIG).cost_accounting
    return customer_profit(rs.economic_events(raw_root), bundle, config, bundle.signup_dates)


def residual(branch: BranchProfit) -> float:
    """Σ 고객별 값 − 고정비 − 측정 계층 합계. 0 이어야 한다."""
    return math.fsum(branch.per_customer.values()) - branch.fixed_cost - branch.total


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
    """H3 판정 — 하한 > 0 · 상한 < 0 · 그 밖(0 포함). 경계 0 은 '포함'이다."""
    if lower > 0:
        return VERDICT_AI
    if upper < 0:
        return VERDICT_RULE
    return VERDICT_NONE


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
                  control: str = CONTROL_ARM) -> dict[str, Any]:
    """각 처치 팔 대 대조군(T0)의 공변량별 SMD. 결측이 있으면 결측 여부의 SMD 도 함께 본다."""
    missing_cols = [c for c in covariates if c not in features.columns]
    if missing_cols:
        raise InputError(f"Feature Store 에 공변량이 없다 — {missing_cols}")
    present = {cid: arm for cid, arm in arms.items() if cid in features.index}
    groups: dict[str, list[str]] = defaultdict(list)
    for cid, arm in sorted(present.items()):
        groups[arm].append(cid)
    if control not in groups:
        raise InputError(f"대조군 {control} 이 배정표에 없다(Feature Store 와 겹치는 배정 {len(present)}/{len(arms)}명)")
    rows: list[dict[str, Any]] = []
    for arm in sorted(a for a in groups if a != control):
        for name in covariates:
            t = features.loc[groups[arm], name]
            c = features.loc[groups[control], name]
            checks = [(name, t.dropna().tolist(), c.dropna().tolist())]
            if t.isna().any() or c.isna().any():
                checks.append((f"{name}__missing", t.isna().astype(float).tolist(), c.isna().astype(float).tolist()))
            for label, tv, cv in checks:
                value = smd(tv, cv)
                rows.append({"arm": arm, "covariate": label, "n_treated": len(tv), "n_control": len(cv),
                             "smd": value, "pass": bool(math.isfinite(value) and abs(value) < SMD_THRESHOLD)})
    return {
        "definition": f"|SMD| < {SMD_THRESHOLD} (Austin 2009), 각 팔 대 {control}, ddof=1 · 결측은 빼고 결측 여부를 따로",
        "covariates": list(covariates),
        "n_assigned": len(arms),
        "n_without_features": len(arms) - len(present),
        "arm_counts": {arm: len(ids) for arm, ids in sorted(groups.items())},
        "rows": rows,
        "all_pass": all(row["pass"] for row in rows),
        "persona_balance": "시뮬 팀 통보 필요 — 페르소나 분포(SIM-010)는 시스템 팀이 볼 수 없다. 미충족이면 uplift 해석에 '판정 불가'",
    }


def load_balance_inputs(run_meta: Mapping[str, Any]) -> tuple[Any, dict[str, str]]:
    import pandas as pd

    try:
        rct_path = Path(run_meta["assignment_files"]["rct"])
        store = Path(run_meta["persistence"]["features"]["root"])
    except (KeyError, TypeError) as error:
        raise InputError(f"run_meta.json 에 RCT 배정표 · Feature Store 경로가 없다 — {error}") from error
    rct = json.loads(rct_path.read_text(encoding="utf-8"))
    if rct.get("kind") != "exploration_rct":
        raise InputError(f"탐색 RCT 배정표가 아니다 — kind={rct.get('kind')!r}")
    manifest = json.loads((store / "manifest.json").read_text(encoding="utf-8"))
    table = manifest["tables"][FEATURE_TABLE]
    return index_by_customer(pd.read_parquet(store / table["file"]), table.get("index_name")), dict(rct["assignments"])


def index_by_customer(frame: Any, index_name: str | None) -> Any:
    """Feature Store parquet 는 고객 ID 를 열로 싣는다(manifest `index_name`). 그 열을 인덱스로 세운다."""
    name = index_name or "customer_id"
    if frame.index.name == name:
        return frame
    if name not in frame.columns:
        raise InputError(f"Feature Store 표에 고객 ID 열 {name!r} 이 없다")
    if frame[name].duplicated().any():
        raise InputError(f"Feature Store 표의 {name!r} 이 겹친다")
    return frame.set_index(name)


# ── 조립 ──────────────────────────────────────────────────────────────────────────────────────────


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise InputError(f"파일이 없다 — {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _recorded_profit(details: Mapping[str, Any], strategy: str) -> float:
    record = (details.get(strategy) or {}).get("measured_economics") or {}
    metric = (record.get("metrics") or {}).get("contribution_profit") or {}
    if record.get("status") != "ok" or metric.get("status") != "ok":
        raise InputError(f"{strategy} 의 기록된 기여이익이 ok 가 아니다")
    return float(metric["value"])


def _row(rows: Iterable[Mapping[str, Any]], strategy: str) -> Mapping[str, Any]:
    for row in rows:
        if row.get("id") == strategy:
            return row
    raise InputError(f"strategies 에 {strategy} 행이 없다")


TABLE_KEYS = ("id", "name", "n_targeted", "revenue", "marketing_cost", "contribution_profit", "retention_rate",
              "churn_rate", "incremental_profit_vs_S1", "incremental_marketing_cost", "roi", "roi_status",
              "roi_case", "guardrails", "flags")


def analyze(run_dir: Path) -> dict[str, Any]:
    """결과 폴더 하나를 분석한다. identity 가 하나라도 어긋나면 `intervals` 를 비운다."""
    comparison = _read_json(run_dir / "strategy_comparison.json")
    run_meta = _read_json(run_dir / "run_meta.json")
    details = comparison.get("strategy_details") or {}
    rows = comparison.get("strategies") or []
    # 분기 원본 읽기가 오래 걸리므로 Balance Check 입력을 먼저 확인한다.
    balance = balance_check(*load_balance_inputs(run_meta))

    branches: dict[str, BranchProfit] = {}
    identity: dict[str, Any] = {}
    for strategy in sorted({*PRIMARY, *SECONDARY}):
        record = (details.get(strategy) or {}).get("measured_economics") or {}
        if "raw_root" not in record or "bundle_root" not in record:
            raise InputError(f"{strategy} 의 분기 원본 · 묶음 경로가 기록에 없다")
        branch = load_branch(Path(record["raw_root"]), Path(record["bundle_root"]))
        branches[strategy] = branch
        recorded = _recorded_profit(details, strategy)
        identity[strategy] = {
            "n_customers": len(branch.customers),
            "n_customers_with_economic_events": len(branch.per_customer),
            "fixed_cost": branch.fixed_cost,
            "per_customer_sum_minus_fixed": math.fsum(branch.per_customer.values()) - branch.fixed_cost,
            "measurement_total": branch.total,
            "recorded_total": recorded,
            "match": abs(residual(branch)) <= IDENTITY_TOL and abs(branch.total - recorded) <= IDENTITY_TOL,
        }

    comparisons: dict[str, Any] = {}
    for label, (strategy, base) in (("primary", PRIMARY), ("secondary", SECONDARY)):
        diffs, constant = paired_diffs(branches[strategy], branches[base])
        point = math.fsum(diffs.tolist()) - constant
        recorded = _row(rows, strategy).get("incremental_profit_vs_S1")
        comparisons[label] = {
            "pair": f"{strategy} − {base}",
            "metric": "incremental_profit_vs_S1 (Incremental Profit, 원)",
            "n_customers": int(len(diffs)),
            "n_customers_nonzero_diff": int((diffs != 0).sum()),
            "fixed_cost_diff": constant,
            "point": point,
            "recorded_incremental_profit_vs_S1": recorded,
            "point_match": recorded is not None and abs(point - float(recorded)) <= IDENTITY_TOL,
            "_diffs": diffs,
            "_constant": constant,
        }

    ok = all(v["match"] for v in identity.values()) and all(v["point_match"] for v in comparisons.values())
    for label, entry in comparisons.items():
        diffs, constant = entry.pop("_diffs"), entry.pop("_constant")
        if not ok:
            entry["interval"] = None
            entry["verdict"] = None
            continue
        started = time.perf_counter()
        lower, upper = percentile_interval(bootstrap_totals(diffs, constant))
        entry["interval"] = {"level": CI_LEVEL, "lower": lower, "upper": upper,
                             "seconds": round(time.perf_counter() - started, 2)}
        entry["verdict"] = verdict(lower, upper) if label == "primary" else None
        if label == "secondary":
            entry["note"] = "보조 비교 — 판정 문장은 주 비교 하나로만 쓴다. 다중성 보정을 하지 않았다"

    config_path = REPO_ROOT / "config" / "economic_config.yaml"
    return {
        "run_id": comparison.get("run_id") or run_meta.get("run_id"),
        "seed": run_meta.get("seed"),
        "rule": "docs/decisions/DR-226-gate3-freeze.md H3",
        "method": {
            "unit": "고객 단위 쌍 부트스트랩 — 교환 묶음 고객 명부 N 명에서 복원 추출 N 명",
            "b": BOOTSTRAP_B, "seed": BOOTSTRAP_SEED, "chunk": BOOTSTRAP_CHUNK,
            "interval": f"{int(CI_LEVEL * 100)}% 백분위",
            "fixed_cost": "캠페인 고정비는 분기 상수 — 고객에게 나누지 않고 차이를 합계에서만 뺀다",
        },
        "economic_config_sha256": hashlib.sha256(config_path.read_bytes()).hexdigest(),
        "identity_ok": ok,
        "identity": identity,
        "comparisons": comparisons,
        "roi": {s: {k: _row(rows, s).get(k) for k in ("roi", "roi_status", "roi_case", "roi_case_note")}
                for s in (PRIMARY[0], SECONDARY[0])},
        "roi_006": {s: _row(rows, s).get("guardrails") for s in (PRIMARY[0], SECONDARY[0])},
        "table": [{k: row.get(k) for k in TABLE_KEYS} for row in rows],
        "balance": balance,
    }


def blind_lines(result: Mapping[str, Any]) -> list[str]:
    """수치를 빼고 일치 · 통과 여부만. 개발 실행을 DR 병합 전에 점검할 때 쓴다."""
    lines = [f"run_id {result['run_id']} · seed {result['seed']}"]
    for strategy, entry in result["identity"].items():
        lines.append(f"identity {strategy}: {'일치' if entry['match'] else '불일치'} "
                     f"(고객 {entry['n_customers']}명 중 경제 이벤트 {entry['n_customers_with_economic_events']}명)")
    for label, entry in result["comparisons"].items():
        lines.append(f"점추정 {entry['pair']} = 기록된 incremental_profit_vs_S1: "
                     f"{'일치' if entry['point_match'] else '불일치'} · 차이 있는 고객 {entry['n_customers_nonzero_diff']}명")
        if entry.get("interval"):
            lines.append(f"  부트스트랩 B={BOOTSTRAP_B} 계산 {entry['interval']['seconds']}초 — 구간 · 판정은 출력하지 않는다")
    balance = result["balance"]
    passed = sum(row["pass"] for row in balance["rows"])
    lines.append(f"Balance Check: {passed}/{len(balance['rows'])} 통과 · 팔 {balance['arm_counts']} · "
                 f"Feature Store 없는 고객 {balance['n_without_features']}명")
    return lines


def _jsonable(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("run_dir", type=Path, help="실행 결과 폴더(strategy_comparison.json · run_meta.json)")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path, help="분석 결과 JSON 경로")
    mode.add_argument("--blind", action="store_true", help="수치 없이 일치 · 통과 여부만 출력하고 파일을 쓰지 않는다")
    args = parser.parse_args(argv)
    try:
        result = analyze(args.run_dir)
    except InputError as error:
        print(f"입력 오류 — {error}", file=sys.stderr)
        return 2
    if args.blind:
        print("\n".join(blind_lines(result)))
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(_jsonable(result), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        primary = result["comparisons"]["primary"]
        print(f"{primary['pair']}: {primary['verdict'] or '판정 없음(identity 불일치)'} → {args.out}")
    return 0 if result["identity_ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
