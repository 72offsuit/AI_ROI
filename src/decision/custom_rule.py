"""사용자 규칙 전략(``RULE``) — 실험실(`src/orchestration/lab.py`) 전용.

S1 과 같은 꼴의 규칙(마지막 구매 후 며칠 · 누적 구매 몇 회 이상 · 어떤 처치)을 **값만 바꿔** 고른다. 사람이 규칙을
고쳐 가며 견주기 위한 것이다.

★ S1 이 아니다. S1 의 봉인된 정의(`strategies.S1_RULE` · `plan_S1` — GATE 2, `config/gate2_lock.yaml`)는 읽지도 바꾸지도
  않는다. 이 모듈은 그 파일의 이름을 하나도 고치지 않고, 기준 전략(S1)과 예산 상한 C_rule 의 정의는 그대로다.
  규칙 값은 호출자가 넘긴다 — 여기에는 기본값도 두지 않는다(기본값이 "두 번째 S1" 이 되지 않게).

고르는 방식은 S1 과 같게 맞췄다(그래야 "값만 다른 규칙" 이 된다):
  - Eligible 고객 안에서만 고른다(`strategies.within_eligible` — data_spec §4.1 · DR-234).
  - 마지막 구매 후 일수가 결손인 고객은 판정할 수 없으므로 배정하지 않는다(0 일로 채우지 않는다).
  - 우선순위는 미구매 일수 내림차순, 동률은 customer_id 오름차순.
  - 예산이 있으면 그 순서대로 고객당 계획 비용을 누적해 **넘기기 직전에 멈춘다**(뒤의 고객을 건너뛰어 채우지 않는다).
"""

from __future__ import annotations

import math
from typing import Any, Mapping

from .strategies import TREATMENTS, within_eligible

RULE_KEYS = ("min_days_since_last_purchase", "max_days_since_last_purchase", "min_lifetime_order_count", "action")


def _missing(value: Any) -> bool:
    if value is None:
        return True
    try:
        return math.isnan(float(value))
    except (TypeError, ValueError):
        return True


def _mapping(series: Any) -> dict[str, Any]:
    return {} if series is None else {str(k): v for k, v in series.items()}


def validate_rule(rule: Mapping[str, Any]) -> dict[str, Any]:
    """규칙 값을 검사해 정리한 사본. 틀리면 ValueError — 조용히 고쳐 쓰지 않는다."""
    absent = [key for key in RULE_KEYS if key not in rule]
    if absent:
        raise ValueError(f"사용자 규칙에 값이 없다: {absent}")
    lo, hi, orders = (rule["min_days_since_last_purchase"], rule["max_days_since_last_purchase"],
                      rule["min_lifetime_order_count"])
    for name, value in (("min_days_since_last_purchase", lo), ("max_days_since_last_purchase", hi),
                        ("min_lifetime_order_count", orders)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} 는 0 이상의 정수여야 한다: {value!r}")
    if lo > hi:
        raise ValueError(f"미구매 일수 범위가 뒤집혔다: {lo} > {hi}")
    if rule["action"] not in TREATMENTS:
        raise ValueError(f"처치는 {', '.join(TREATMENTS)} 중 하나여야 한다: {rule['action']!r}")
    return {"min_days_since_last_purchase": lo, "max_days_since_last_purchase": hi,
            "min_lifetime_order_count": orders, "action": rule["action"]}


def plan_custom_rule(scores: Mapping[str, Any], rule: Mapping[str, Any], budget_krw: float | None,
                     costs: Mapping[str, Any] | None) -> dict[str, str]:
    """``{customer_id: 처치}`` — 규칙에 맞는 Eligible 고객을 우선순위 순서로, 예산을 넘기기 직전까지.

    scores: ``days_since_last_purchase`` · ``eligible``(필수), ``lifetime_order_count``(구매 횟수 조건을 쓰면 필수).
    """
    rule = validate_rule(rule)
    for key in ("days_since_last_purchase", "eligible"):
        if scores.get(key) is None:
            raise KeyError(f"사용자 규칙에는 scores[{key!r}] 가 필요하다")
    if rule["min_lifetime_order_count"] > 0 and scores.get("lifetime_order_count") is None:
        raise KeyError("구매 횟수 조건을 쓰려면 scores['lifetime_order_count'] 가 필요하다")
    pool = within_eligible(scores)
    days = _mapping(pool.get("days_since_last_purchase"))
    orders = _mapping(pool.get("lifetime_order_count")) if pool.get("lifetime_order_count") is not None else None

    picked: list[tuple[float, str]] = []
    for cid, value in days.items():
        if _missing(value):
            continue
        value = float(value)
        if not (rule["min_days_since_last_purchase"] <= value <= rule["max_days_since_last_purchase"]):
            continue
        if rule["min_lifetime_order_count"] > 0:
            count = orders.get(cid) if orders is not None else None
            if _missing(count) or float(count) < rule["min_lifetime_order_count"]:
                continue
        picked.append((value, cid))
    picked.sort(key=lambda item: (-item[0], item[1]))

    action = rule["action"]
    if budget_krw is None:
        return {cid: action for _, cid in picked}
    if costs is None or _missing(costs.get(action)):
        raise ValueError(f"예산이 있으면 costs[{action!r}](고객당 계획 비용)가 필요하다")
    unit, spent, out = float(costs[action]), 0.0, {}
    for _, cid in picked:
        if spent + unit > budget_krw:
            break
        out[cid] = action
        spent += unit
    return out
