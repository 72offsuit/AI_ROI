"""가입월 코호트 · 이탈 직전 행동 · 고객 여정 — 순수 계산 (#221 · SRS ANA-001~006 · PRD §35).

입력은 이미 걸러 놓은 표뿐이다. 파일을 읽거나 실행 기록을 검증하는 일은 `cohort_report` 가 한다.

  - ``signups`` — 고객 ID → 가입일(KST 날짜). 교환 묶음 고객 명부(`exchange.read_exchange().signup_dates`).
  - ``purchases`` — 관측 `purchase` 이벤트(`customer_id` · `timestamp` · `order_id` · `event_id` · `order_amount`).
  - ``outcomes`` — `sprint_table.build_outcomes` 의 라벨 표(`churn` 1 = 기준일 뒤 42일 무구매).
  - ``window_events`` — 이탈 직전 창의 관측 활동 이벤트(`customer_id` · `timestamp` · `event_type` · `session_id`).

규율 (`analytics.py` 와 같다):
  - **결손을 0 으로 채우지 않는다.** 분모가 0 이면 비율은 `None` 이다.
  - **관측되지 않은 달은 `None` 이다.** 0 % 로 보이면 이탈로 오독된다.
  - 파생 상태 이벤트(`churn` · `at_risk` · `inactive`)와 배정 필드는 읽지 않는다. 마케팅 노출(`campaign_exposed` ·
    `push_sent` · `coupon_exposed`)은 고객 행동이 아니라 행동 패턴 · 빈도에서 뺀다(`sprint_table.ACTIVITY`).

정의는 `docs/decisions/DR-221-cohort-journey.md` 에 있다. 이 모듈의 상수가 그 문서의 값이다.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any, Iterable, Mapping

import numpy as np
import pandas as pd

from src.decision.analytics import ANA001_OFFSETS
from src.decision.features.sprint_table import ACTIVITY, LABEL_DEF
from src.decision.features.sprint_table import _orders as order_rows  # 학습 라벨과 같은 주문 규칙을 쓴다
from src.measurement.schema import TIMEZONE

#: ANA-004 · 005 — 이탈 직전 창의 길이(일). SRS 의 「마지막 30일」.
PRE_CHURN_DAYS = 30
#: ANA-004 — 패턴은 창 안 마지막 항목 몇 개인가, 상위 몇 개를 싣는가.
PATTERN_LAST_K = 3
PATTERN_TOP_N = 5
#: ANA-006 — 「충성」 단계로 보는 주문 수. **프로젝트에 정한 여정 규칙이 없어(feature_dictionary F38 SD8 보류) 이 기록이
#: 정한 가정이다.** 근거 문헌은 없다 — 결과 파일과 DR 에 가정이라고 적는다.
LOYAL_MIN_ORDERS = 3

NO_ACTIVITY = "30일 동안 활동 없음"
#: 세션 한 개를 그 세션이 간 가장 깊은 단계로 부른다. 순서가 곧 깊이다(앞이 깊다).
SESSION_CLASSES: tuple[tuple[str, str], ...] = (
    ("purchase", "구매"),
    ("checkout_start", "결제 시작 후 이탈"),
    ("add_to_cart", "장바구니 담고 이탈"),
)
BROWSE = "둘러보기"
#: 세션 ID 가 없는 활동 이벤트의 이름(관측 기록에서는 CS 문의만 세션 밖이다).
SESSIONLESS_NAMES = {"cs_contact": "CS 문의", "review": "리뷰 작성"}

#: ANA-005 — 고객당 빈도를 세는 지표. (키, 이름, 세는 법)
FREQUENCY_ITEMS: tuple[tuple[str, str], ...] = (
    ("sessions", "방문 세션"),
    ("cart_abandon_sessions", "장바구니 포기 세션(담았는데 그 세션에 구매 없음)"),
    ("checkout_abandon_sessions", "결제 중단 세션(결제 시작했는데 그 세션에 구매 없음)"),
    ("remove_from_cart", "장바구니에서 빼기"),
    ("cs_contact", "CS 문의"),
    ("search", "검색"),
    ("product_view", "상품 조회"),
    ("purchase_orders", "구매(주문)"),
    ("review", "리뷰 작성"),
)

OBSERVED_START_COHORT = "observed_start"


def _rate(num: int, den: int) -> float | None:
    return None if den == 0 else num / den


def _kst(value) -> pd.Timestamp:
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is None:
        raise ValueError(f"시각에 시간대가 없다 — 순간을 특정할 수 없다: {value!r}")
    return stamp.tz_convert(TIMEZONE)


def _month_start(period: pd.Period) -> pd.Timestamp:
    return period.start_time.tz_localize(TIMEZONE)


def _month_end(period: pd.Period) -> pd.Timestamp:
    return (period + 1).start_time.tz_localize(TIMEZONE)


def cohort_labels(signups: Mapping[str, date], observed_start) -> pd.Series:
    """고객 → 코호트 이름. 가입일이 관측 시작일과 같은 고객은 `observed_start`(가입 시점 불명), 나머지는 `YYYY-MM`.

    관측 시작일에 가입했다고 적힌 고객에는 그 전부터 있던 고객이 섞여 있고, 기록으로는 둘을 가를 수 없다 — 그래서 경과
    개월을 세지 않는 별도 묶음이다. 관측 시작보다 앞선 가입일은 그 달의 코호트로 둔다(경과 달이 관측 밖이면 `None`).
    """
    start_day = _kst(observed_start).date()
    labels = {}
    for customer, day in signups.items():
        if not isinstance(day, date):
            raise TypeError(f"{customer} 의 가입일이 날짜가 아니다: {day!r}")
        labels[str(customer)] = OBSERVED_START_COHORT if day == start_day else f"{day.year:04d}-{day.month:02d}"
    return pd.Series(labels, name="cohort", dtype=object)


def signup_cohort_retention(signups: Mapping[str, date], purchases: pd.DataFrame, observed_start, observed_end, *,
                            max_offset: int = 12, flag_window: tuple[Any, Any] | None = None) -> dict[str, Any]:
    """ANA-001 — 가입월 코호트 × 경과 개월 구매 잔존율.

    - ``retention[m]`` = 코호트 고객 중 (가입월 + m) 달력 달(KST)에 주문이 1건 이상인 비율. 분모는 코호트 전원이다
      (그 달 이전에 떠난 고객도 분모에 있다 — 「m 개월 뒤에도 사는 고객의 비율」).
    - 그 달이 관측 구간 ``[observed_start, observed_end)`` 에 다 들어 있지 않으면 `None` 이다(왼쪽 · 오른쪽 절단).
    - 관측 시작일 가입 묶음(`observed_start`)은 경과 개월을 셀 수 없어 잔존율을 내지 않는다.
    - ``average_by_month`` — 경과 개월마다 코호트 크기 가중 평균(값이 있는 코호트만). 몇 코호트 · 몇 명에서 왔는지 같이 싣는다.
      코호트마다 관측된 달이 달라 개월마다 평균에 든 코호트가 다르다 — 곡선을 한 고객 집단의 추이로 읽지 않는다.
    - ``ana001`` — 그중 M1 · M3 · M6 · M12.
    - ``flag_window`` — 이 구간과 겹치는 달은 `flagged_months` 에 적는다(예: 탐색 RCT 처치 기간).
    """
    start, end = _kst(observed_start), _kst(observed_end)
    if not start < end:
        raise ValueError("관측 구간은 start < end 여야 한다")
    labels = cohort_labels(signups, start)
    orders = order_rows(purchases.assign(event_type="purchase")) if len(purchases) else purchases
    active: dict[str, set[pd.Period]] = {}
    if len(orders):
        stamps = orders["timestamp"].dt.tz_convert(TIMEZONE).dt.tz_localize(None).dt.to_period("M")
        for customer, period in zip(orders["customer_id"].astype(str), stamps):
            active.setdefault(customer, set()).add(period)
    unknown = sorted(set(active) - set(labels.index))

    flagged: list[str] = []
    if flag_window is not None:
        lo, hi = _kst(flag_window[0]), _kst(flag_window[1])
    cohorts: list[dict[str, Any]] = []
    weighted: dict[int, list[tuple[int, float]]] = {}
    groups = labels.groupby(labels).groups
    for name in sorted(groups, key=lambda c: (c != OBSERVED_START_COHORT, c)):
        members = [str(c) for c in groups[name]]
        if name == OBSERVED_START_COHORT:
            cohorts.append({"cohort": name, "size": len(members), "retention": None,
                            "reason": "가입일이 관측 시작일로 적힌 묶음 — 그 전부터 있던 고객이 섞여 있어 경과 개월을 셀 수 없다"})
            continue
        cohort = pd.Period(name, freq="M")
        retention: dict[str, float | None] = {}
        for m in range(1, max_offset + 1):
            month = cohort + m
            lo_m, hi_m = _month_start(month), _month_end(month)
            if lo_m < start or hi_m > end:
                retention[str(m)] = None
                continue
            n_active = sum(1 for c in members if month in active.get(c, ()))
            rate = n_active / len(members)
            retention[str(m)] = rate
            weighted.setdefault(m, []).append((len(members), rate))
            if flag_window is not None and lo_m < hi and hi_m > lo and str(month) not in flagged:
                flagged.append(str(month))
        cohorts.append({"cohort": name, "size": len(members), "retention": retention})
    def average(m: int) -> dict[str, Any]:
        pairs = weighted.get(m) or []
        total = sum(n for n, _ in pairs)
        return {"value": None if total == 0 else sum(n * r for n, r in pairs) / total,
                "n_cohorts": len(pairs), "n_customers": total}

    by_month = {str(m): average(m) for m in range(1, max_offset + 1)}
    ana001 = {f"M{m}": average(m) for m in ANA001_OFFSETS}
    return {
        "definition": "retention[m] = 가입월 코호트 고객 중 (가입월 + m) 달력 달(KST)에 주문 1건 이상인 고객 비율. "
                      "분모는 코호트 전원. 관측 구간에 다 들어 있지 않은 달은 null",
        "cohort_basis": "signup_month",
        "observed": {"start": start.isoformat(), "end": end.isoformat()},
        "max_offset": max_offset,
        "cohorts": cohorts,
        "ana001": ana001,
        "average_by_month": by_month,
        "flagged_months": sorted(flagged),
        "n_purchasers_outside_roster": len(unknown),
    }


def cohort_churn(signups: Mapping[str, date], outcomes: pd.DataFrame, observed_start, *,
                 exclude: Iterable[str] = ()) -> dict[str, Any]:
    """ANA-002 — 가입월 코호트별 이탈률. 이탈 = 학습 라벨과 같은 정의(`LABEL_DEF`), 모집단 = 라벨 모집단에서 ``exclude`` 를 뺀 고객."""
    labels = cohort_labels(signups, observed_start)
    excluded = set(map(str, exclude))
    frame = outcomes.loc[[c for c in outcomes.index.astype(str) if c not in excluded]]
    churn = pd.to_numeric(frame["churn"], errors="coerce")
    if churn.isna().any() or not churn.isin([0, 1]).all():
        raise ValueError("라벨 표의 churn 이 0 · 1 이 아닌 행이 있다 — 라벨 관측 근거가 미충족인 표다")
    rows = []
    by = labels.reindex(frame.index.astype(str))
    outside = int(by.isna().sum())
    for name in sorted(set(labels), key=lambda c: (c != OBSERVED_START_COHORT, c)):
        roster = int((labels == name).sum())
        mask = (by == name).to_numpy()
        n = int(mask.sum())
        k = int(churn.to_numpy()[mask].sum()) if n else 0
        rows.append({"cohort": name, "n_roster": roster, "n_population": n, "n_churn": k, "churn_rate": _rate(k, n)})
    n_all = int(len(churn))
    return {
        "definition": f"이탈 = {LABEL_DEF}(학습 라벨과 같은 정의). 모집단 = 기준일 이전 관측 이벤트가 있는 고객 − 제외 고객",
        "cohorts": rows,
        "overall": {"n_population": n_all, "n_churn": int(churn.sum()), "churn_rate": _rate(int(churn.sum()), n_all)},
        "n_population_outside_roster": outside,
        "n_excluded": len(excluded & set(outcomes.index.astype(str))),
    }


def _sessions(frame: pd.DataFrame) -> pd.DataFrame:
    """세션별 첫 시각과 그 세션에 구매 · 결제 시작 · 장바구니 담기가 있었는지."""
    kinds = frame["event_type"].astype(str)
    flagged = frame.assign(_p=kinds.eq("purchase"), _c=kinds.eq("checkout_start"), _a=kinds.eq("add_to_cart"))
    return flagged.groupby(["customer_id", "session_id"], sort=False, observed=True).agg(
        first=("timestamp", "min"), purchase=("_p", "max"), checkout=("_c", "max"), cart=("_a", "max")).reset_index()


def _items(events: pd.DataFrame) -> pd.DataFrame:
    """창 안 활동을 시간 순 항목으로 — 세션 하나가 한 항목(가장 깊이 간 단계), 세션 밖 이벤트는 그 자체가 한 항목."""
    frame = events[events["event_type"].astype(str).isin(ACTIVITY)]
    parts = []
    in_session = frame[frame["session_id"].notna()]
    if len(in_session):
        sessions = _sessions(in_session)
        names = np.select([sessions["purchase"].to_numpy(bool), sessions["checkout"].to_numpy(bool),
                           sessions["cart"].to_numpy(bool)], [label for _key, label in SESSION_CLASSES], BROWSE)
        parts.append(pd.DataFrame({"customer_id": sessions["customer_id"].astype(str).to_numpy(),
                                   "timestamp": sessions["first"], "item": names}))
    outside = frame[frame["session_id"].isna()]
    if len(outside):
        parts.append(pd.DataFrame({"customer_id": outside["customer_id"].astype(str).to_numpy(),
                                   "timestamp": outside["timestamp"].to_numpy(),
                                   "item": [SESSIONLESS_NAMES.get(k, k) for k in outside["event_type"].astype(str)]}))
    if not parts:
        return pd.DataFrame(columns=["customer_id", "timestamp", "item"])
    out = pd.concat(parts, ignore_index=True)
    return out.sort_values(["customer_id", "timestamp", "item"], kind="mergesort").reset_index(drop=True)


def _groups(outcomes: pd.DataFrame, exclude: Iterable[str]) -> tuple[list[str], list[str]]:
    excluded = set(map(str, exclude))
    churn = pd.to_numeric(outcomes["churn"], errors="coerce")
    if churn.isna().any() or not churn.isin([0, 1]).all():
        raise ValueError("라벨 표의 churn 이 0 · 1 이 아닌 행이 있다")
    ids = outcomes.index.astype(str)
    churned = [c for c, y in zip(ids, churn) if y == 1 and c not in excluded]
    retained = [c for c, y in zip(ids, churn) if y == 0 and c not in excluded]
    return churned, retained


def _window(events: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    stamps = events["timestamp"]
    return events[(stamps >= start) & (stamps < end)]


def pre_churn_patterns(window_events: pd.DataFrame, outcomes: pd.DataFrame, index_time, *,
                       exclude: Iterable[str] = (), days: int = PRE_CHURN_DAYS, last_k: int = PATTERN_LAST_K,
                       top_n: int = PATTERN_TOP_N) -> dict[str, Any]:
    """ANA-004 — 이탈 고객의 기준일 직전 ``days`` 일 행동 순서에서 마지막 ``last_k`` 개 항목의 상위 ``top_n`` 패턴.

    같은 패턴이 이탈하지 않은 고객에게서 얼마나 나오는지도 같이 싣는다 — 이탈 고객에게만 많은 패턴인지 읽으려고.
    """
    t0 = _kst(index_time)
    lo = t0 - pd.Timedelta(days=days)
    churned, retained = _groups(outcomes, exclude)
    items = _items(_window(window_events, lo, t0))
    seqs = items.groupby("customer_id")["item"].agg(list)

    def pattern(customer: str) -> str:
        seq = seqs.get(customer)
        return NO_ACTIVITY if not seq else " → ".join(seq[-last_k:])

    count_churn = Counter(pattern(c) for c in churned)
    count_kept = Counter(pattern(c) for c in retained)
    top = []
    for name, k in sorted(count_churn.items(), key=lambda kv: (-kv[1], kv[0]))[:top_n]:
        share_c = _rate(k, len(churned))
        share_r = _rate(count_kept.get(name, 0), len(retained))
        top.append({"pattern": name, "n_churned": k, "share_churned": share_c,
                    "n_retained": count_kept.get(name, 0), "share_retained": share_r,
                    "ratio": None if share_c is None or not share_r else share_c / share_r})
    return {
        "definition": f"기준일 직전 {days}일 [{lo.isoformat()}, {t0.isoformat()}) 의 관측 활동을 시간 순 항목으로 — 세션 하나 = "
                      f"그 세션이 간 가장 깊은 단계(구매 · 결제 시작 후 이탈 · 장바구니 담고 이탈 · 둘러보기), 세션 밖 이벤트 = "
                      f"그 이벤트(CS 문의 등). 패턴 = 마지막 {last_k}개 항목. 항목이 없으면 「{NO_ACTIVITY}」",
        "window": {"start": lo.isoformat(), "end": t0.isoformat(), "days": days},
        "n_churned": len(churned), "n_retained": len(retained), "n_patterns_churned": len(count_churn),
        "top": top,
    }


def _counts(window_events: pd.DataFrame, customers: list[str]) -> pd.DataFrame:
    """고객 × 지표 개수. 활동이 없는 고객도 행이 있다(관측된 0)."""
    frame = window_events[window_events["event_type"].astype(str).isin(ACTIVITY)]
    frame = frame[frame["customer_id"].astype(str).isin(set(customers))]
    out = pd.DataFrame(0, index=pd.Index(customers, name="customer_id"),
                       columns=[key for key, _ in FREQUENCY_ITEMS], dtype=np.int64)

    def put(column: str, per_customer: pd.Series) -> None:
        per_customer.index = per_customer.index.astype(str)
        out[column] = per_customer.reindex(out.index).fillna(0).astype(np.int64)

    in_session = frame[frame["session_id"].notna()]
    if len(in_session):
        sessions = _sessions(in_session)
        grouped = sessions.assign(_cart=sessions["cart"] & ~sessions["purchase"],
                                  _checkout=sessions["checkout"] & ~sessions["purchase"]).groupby("customer_id", observed=True)
        put("sessions", grouped.size())
        put("cart_abandon_sessions", grouped["_cart"].sum())
        put("checkout_abandon_sessions", grouped["_checkout"].sum())
    kinds = frame["event_type"].astype(str)
    for kind in ("remove_from_cart", "cs_contact", "search", "product_view", "review"):
        put(kind, frame[kinds.eq(kind)].groupby("customer_id", observed=True).size())
    purchases = frame[kinds.eq("purchase")]
    if len(purchases):
        put("purchase_orders", order_rows(purchases.assign(event_type="purchase")).groupby("customer_id", observed=True).size())
    return out


def pre_churn_frequency(window_events: pd.DataFrame, outcomes: pd.DataFrame, index_time, *,
                        exclude: Iterable[str] = (), days: int = PRE_CHURN_DAYS) -> dict[str, Any]:
    """ANA-005 — 기준일 직전 ``days`` 일 주요 이벤트의 고객당 평균 · 1회 이상 고객 비율, 이탈 고객 대 이탈하지 않은 고객."""
    t0 = _kst(index_time)
    lo = t0 - pd.Timedelta(days=days)
    churned, retained = _groups(outcomes, exclude)
    window = _window(window_events, lo, t0)
    c_counts, r_counts = _counts(window, churned), _counts(window, retained)
    rows = []
    for key, name in FREQUENCY_ITEMS:
        def stats(counts: pd.DataFrame) -> dict[str, Any]:
            n = len(counts)
            col = counts[key]
            return {"mean": None if n == 0 else float(col.mean()),
                    "share_any": _rate(int((col > 0).sum()), n)}
        c, r = stats(c_counts), stats(r_counts)
        rows.append({"item": key, "name": name, "churned": c, "retained": r,
                     "mean_ratio": None if c["mean"] is None or not r["mean"] else c["mean"] / r["mean"]})
    return {
        "definition": f"기준일 직전 {days}일 [{lo.isoformat()}, {t0.isoformat()}) 고객당 개수. 활동이 없는 고객은 0(관측된 0)으로 "
                      "평균에 들어간다. 장바구니 포기 · 결제 중단은 세션 단위(그 세션에 구매가 없으면 1)",
        "window": {"start": lo.isoformat(), "end": t0.isoformat(), "days": days},
        "n_churned": len(churned), "n_retained": len(retained),
        "items": rows,
    }


def _days(later: pd.Series, earlier: pd.Series) -> pd.Series:
    return (later - earlier).dt.total_seconds() / 86400.0


def _dwell(values: pd.Series) -> dict[str, Any]:
    values = values.dropna()
    return {"n": int(len(values)),
            "mean_days": None if values.empty else float(values.mean()),
            "median_days": None if values.empty else float(values.median())}


def journey_funnel(signups: Mapping[str, date], purchases: pd.DataFrame, outcomes: pd.DataFrame, observed_start,
                   index_time, *, exclude: Iterable[str] = (), loyal_min_orders: int = LOYAL_MIN_ORDERS) -> dict[str, Any]:
    """ANA-006 — 가입 → 첫 구매 → 재구매 → 충성(주문 ``loyal_min_orders``회 이상) → 이탈.

    - 모집단: 관측 시작일 **뒤** · 기준일 **전**에 가입한 고객(가입 시점을 아는 고객만). 각 단계는 기준일 전 주문으로 센다.
    - **가입일보다 앞선 주문이 있는 고객은 모집단에서 뺀다**(``purchase_before_signup``). 가입일과 주문의 순서가 맞지 않으면 그
      고객의 「가입 → 첫 구매」는 셀 수 없다 — 그대로 두면 첫 구매 전환의 분자에 들어가고 체류일이 음수가 된다. 앞선 주문만 지우면
      둘째 주문이 「첫 구매」가 되므로 주문이 아니라 고객을 뺀다.
    - 단계마다 고객 수 · 직전 단계 대비 전환율 · 이탈(drop-off)율 · 직전 단계에서 이 단계까지 걸린 날(평균 · 중앙값).
    - 이탈: 기준일에 각 고객이 머문 마지막 단계별 이탈률(학습 라벨 정의, ``exclude`` 와 라벨 모집단 밖 고객은 뺀다).
    - 가입이 기준일에 가까운 고객은 다음 단계까지 갈 시간이 짧다(오른쪽 절단) — 전환율이 낮게 나오는 쪽이다.
    """
    start, t0 = _kst(observed_start), _kst(index_time)
    start_day = start.date()
    members = {str(c): d for c, d in signups.items()
               if d > start_day and pd.Timestamp(d).tz_localize(TIMEZONE) < t0}
    window_ids = sorted(members)
    signed_all = pd.Series({c: pd.Timestamp(members[c]).tz_localize(TIMEZONE) for c in window_ids},
                           dtype="datetime64[ns, Asia/Seoul]")
    before = purchases[(purchases["timestamp"] < t0) & purchases["customer_id"].astype(str).isin(members)]
    orders = order_rows(before.assign(event_type="purchase")) if len(before) else before
    # 가입일(그날 0시 KST)보다 앞선 주문이 하나라도 있는 고객 — 순서가 맞지 않아 단계 · 체류일을 셀 수 없다.
    out_of_order: set[str] = set()
    if len(orders):
        owner = orders["customer_id"].astype(str)
        early_rows = orders["timestamp"].to_numpy() < signed_all.reindex(owner).to_numpy()
        out_of_order = set(owner[early_rows])
        orders = orders[~owner.isin(out_of_order)]
    ids = [c for c in window_ids if c not in out_of_order]
    signed = signed_all.reindex(ids)
    nth: dict[int, pd.Series] = {}
    if len(orders):
        orders = orders.sort_values(["customer_id", "timestamp"], kind="mergesort")
        orders = orders.assign(_n=orders.groupby("customer_id").cumcount() + 1)
        for k in (1, 2, loyal_min_orders):
            hit = orders[orders["_n"] == k]
            nth[k] = hit.set_index(hit["customer_id"].astype(str))["timestamp"].reindex(ids)
    for k in (1, 2, loyal_min_orders):
        nth.setdefault(k, pd.Series(pd.NaT, index=ids, dtype="datetime64[ns, Asia/Seoul]"))

    stages = [("signup", "가입", signed.reindex(ids)), ("first_purchase", "첫 구매", nth[1]),
              ("repurchase", "재구매(2번째 주문)", nth[2]),
              ("loyal", f"충성(주문 {loyal_min_orders}회 이상 — 가정)", nth[loyal_min_orders])]
    rows, prev_n, prev_at = [], None, None
    for key, name, at in stages:
        reached = at.notna()
        n = int(reached.sum())
        conversion = None if prev_n is None else _rate(n, prev_n)
        rows.append({"stage": key, "name": name, "n": n, "conversion_from_previous": conversion,
                     "drop_off": None if conversion is None else 1.0 - conversion,
                     "overall_from_signup": _rate(n, len(ids)),
                     "days_from_previous": None if prev_at is None else _dwell(_days(at[reached], prev_at[reached]))})
        prev_n, prev_at = n, at

    excluded = set(map(str, exclude))
    churn = pd.to_numeric(outcomes["churn"], errors="coerce")
    churn.index = outcomes.index.astype(str)
    depth = pd.Series("signup", index=ids, dtype=object)
    for key, _name, at in stages[1:]:
        depth[at.notna().to_numpy()] = key
    by_stage = []
    for key, name, _at in stages:
        group = [c for c in ids if depth[c] == key]
        labelled = [c for c in group if c in churn.index and c not in excluded and churn[c] in (0, 1)]
        k = int(sum(churn[c] for c in labelled))
        by_stage.append({"last_stage": key, "name": name, "n": len(group), "n_population": len(labelled),
                         "n_excluded": sum(1 for c in group if c in excluded),
                         "n_outside_label_population": sum(1 for c in group if c not in churn.index),
                         "n_churn": k, "churn_rate": _rate(k, len(labelled))})
    return {
        "definition": f"모집단 = 관측 시작일 뒤 · 기준일 전에 가입한 고객 중 가입일보다 앞선 주문이 없는 고객. "
                      f"단계 = 기준일 전 주문 수(1 · 2 · {loyal_min_orders}회 이상). 이탈 = {LABEL_DEF}(기준일 {t0.isoformat()})",
        "loyal_rule": {"min_orders": loyal_min_orders,
                       "basis": "가정 — 프로젝트에 정한 여정 규칙이 없다(feature_dictionary F38 · SD8 보류). 근거 문헌 없음"},
        "index_time": t0.isoformat(),
        "n_population": len(ids),
        "n_signed_in_window": len(window_ids),
        "n_purchase_before_signup": len(out_of_order),
        "purchase_before_signup": {
            "n_customers": len(out_of_order),
            "handling": "모집단에서 뺐다 — 가입일보다 앞선 주문이 있어 가입 → 첫 구매의 순서 · 체류일을 셀 수 없다",
        },
        "stages": rows,
        "churn_by_last_stage": by_stage,
        "censoring_note": "기준일에 가까이 가입한 고객은 다음 단계까지 갈 시간이 짧다 — 전환율은 그만큼 낮게 나온다",
    }
