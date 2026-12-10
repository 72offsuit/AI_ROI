"""여정 Feature 4종 — 고객별 계산 (SRS FE-008 · feature_dictionary F38 ~ F41).

    current_journey_stage · days_in_current_stage · days_signup_to_first_purchase · repurchase_count

**봉인 뒤에 더한 계산이다(2026-12-10).** 저장된 모델 · 학습 · 평가 실행 · 전략은 이 모듈을 부르지 않는다 — 모델이 쓰는
Feature 표(`sprint_table.py`)에도 넣지 않았다. 과제가 이름으로 요구한 네 Feature 를 **계산할 수 있게** 둔 것까지다.

규칙은 새로 만들지 않는다 — 코호트 · 여정 보고서(`cohort_journey.journey_funnel`, DR-221)가 이미 쓰는 것과 같다.

  - 가입일은 교환 묶음 고객 명부(`exchange.read_exchange().signup_dates`), 주문은 관측 `purchase` 이벤트를 학습 라벨과 같은
    주문 규칙(`sprint_table._orders`)으로 센다.
  - 단계 = 기준일(T0) **전** 주문 수: 0 → 가입, 1 → 첫 구매, 2 이상 → 재구매, ``loyal_min_orders`` 이상 → 충성.
    「충성」 기준(주문 3회)은 DR-221 이 **가정**이라고 적은 값이다(근거 문헌 없음).
  - 「이탈」은 단계에 넣지 않는다. 이탈은 기준일 **뒤** 42일의 결과(라벨)라 Feature 가 되면 미래를 보는 것이다(Feature Cutoff).

값을 내지 않는 고객 — 0 이나 임의 단계로 채우지 않고 ``journey_status`` 에 사유를 적는다.

  - ``signup_not_after_observed_start`` — 가입일이 관측 시작일이거나 그 전이다. 관측 전부터 있던 고객과 그날 가입한 고객이
    섞여 있어 가입 시점과 그 전의 주문을 알 수 없다(사전 F41: 관측 이력을 평생 이력으로 대신하지 않는다).
  - ``signup_not_before_index_time`` — 기준일에 아직 가입하지 않았다.
  - ``purchase_before_signup`` — 가입일보다 앞선 주문이 있어 순서가 맞지 않는다(DR-221 과 같은 처리).
"""

from __future__ import annotations

from datetime import date
from typing import Mapping

import numpy as np
import pandas as pd

from src.decision.cohort_journey import LOYAL_MIN_ORDERS
from src.decision.features.sprint_table import _orders as order_rows  # 학습 라벨 · 여정 보고서와 같은 주문 규칙
from src.measurement.schema import TIMEZONE

STAGES: tuple[str, ...] = ("signup", "first_purchase", "repurchase", "loyal")
STATUS_OK = "ok"
STATUS_OBSERVED_START = "signup_not_after_observed_start"
STATUS_NOT_SIGNED = "signup_not_before_index_time"
STATUS_OUT_OF_ORDER = "purchase_before_signup"

COLUMNS: tuple[str, ...] = ("current_journey_stage", "days_in_current_stage", "days_signup_to_first_purchase",
                            "repurchase_count", "journey_status")


def _kst(value) -> pd.Timestamp:
    stamp = pd.Timestamp(value)
    return stamp.tz_localize(TIMEZONE) if stamp.tzinfo is None else stamp.tz_convert(TIMEZONE)


def journey_features(signups: Mapping[str, date], purchases: pd.DataFrame, observed_start, index_time, *,
                     loyal_min_orders: int = LOYAL_MIN_ORDERS) -> pd.DataFrame:
    """고객마다 여정 Feature 4종과 사유. 줄은 ``signups`` 의 고객 전부다(값이 없는 고객도 줄을 지우지 않는다).

    ``purchases`` 는 관측 `purchase` 이벤트(`customer_id` · `timestamp`(시간대 있음) · `order_id` · `event_id` ·
    `order_amount`). 기준일과 같거나 뒤의 주문은 읽지 않는다.
    """
    if loyal_min_orders < 3:
        raise ValueError("loyal_min_orders 는 3 이상이어야 한다 — 2 이면 재구매 단계와 구분되지 않는다")
    start_day, t0 = _kst(observed_start).date(), _kst(index_time)
    ids = sorted(str(c) for c in signups)
    signed_day = {str(c): d for c, d in signups.items()}
    signed_at = {c: pd.Timestamp(signed_day[c]).tz_localize(TIMEZONE) for c in ids}

    status = pd.Series(STATUS_OK, index=ids, dtype=object)
    for c in ids:
        if signed_at[c] >= t0:
            status[c] = STATUS_NOT_SIGNED
        elif signed_day[c] <= start_day:
            status[c] = STATUS_OBSERVED_START

    before = purchases[(purchases["timestamp"] < t0) & purchases["customer_id"].astype(str).isin(set(ids))]
    orders = order_rows(before.assign(event_type="purchase")) if len(before) else before
    times: dict[str, list[pd.Timestamp]] = {}
    if len(orders):
        orders = orders.sort_values(["customer_id", "timestamp"], kind="mergesort")
        for cid, group in orders.groupby(orders["customer_id"].astype(str), sort=False):
            times[cid] = [stamp.tz_convert(TIMEZONE) for stamp in group["timestamp"]]
    for c in ids:
        if status[c] == STATUS_OK and times.get(c) and times[c][0] < signed_at[c]:
            status[c] = STATUS_OUT_OF_ORDER

    stage = pd.Series([None] * len(ids), index=ids, dtype=object)
    dwell = pd.Series(np.nan, index=ids, dtype="float64")
    to_first = pd.Series(pd.NA, index=ids, dtype="Int64")
    repurchase = pd.Series(pd.NA, index=ids, dtype="Int64")
    for c in ids:
        if status[c] != STATUS_OK:
            continue
        made = times.get(c, [])
        n = len(made)
        if n == 0:
            stage[c], entered = "signup", signed_at[c]
        elif n == 1:
            stage[c], entered = "first_purchase", made[0]
        elif n < loyal_min_orders:
            stage[c], entered = "repurchase", made[1]
        else:
            stage[c], entered = "loyal", made[loyal_min_orders - 1]
        dwell[c] = (t0 - entered).total_seconds() / 86400.0
        if n >= 1:
            to_first[c] = (made[0].date() - signed_day[c]).days      # KST 날짜끼리의 차이(사전 F40)
        repurchase[c] = max(n - 1, 0)

    out = pd.DataFrame({"current_journey_stage": stage, "days_in_current_stage": dwell,
                        "days_signup_to_first_purchase": to_first, "repurchase_count": repurchase,
                        "journey_status": status})
    out.index.name = "customer_id"
    return out[list(COLUMNS)]


def coverage(features: pd.DataFrame) -> dict[str, int]:
    """사유별 고객 수 — 값이 있는 고객이 몇 명인지 결과 옆에 함께 적는다."""
    counts = features["journey_status"].value_counts()
    return {name: int(counts.get(name, 0)) for name in (STATUS_OK, STATUS_OBSERVED_START, STATUS_NOT_SIGNED, STATUS_OUT_OF_ORDER)}
