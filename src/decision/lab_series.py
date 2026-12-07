"""실험실 타임라인 — 관측된 구매 이벤트를 날짜별 · 고객별로 모은다.

실험실 엔진(`src/orchestration/lab_auto.py`)이 본선과 평행 세계 분기의 이벤트 표를 넘기면, 여기서 창 `[start, end)` 안의
`purchase` 이벤트만 세어 돌려준다. 화면이 계산하지 않도록(대시보드 DG-3) 날짜마다 한 줄, 고객마다 한 줄로 미리 만든다.

지키는 선
  - 재료는 관측 이벤트의 네 칸(`event_type` · `timestamp` · `customer_id` · `order_amount`)뿐이다. 시뮬레이터 내부 · 숨김
    영역은 이 모듈이 모른다.
  - 매출은 `order_amount` 의 합이다 — 측정 계약이 할인 뒤 상품 합계(배송비 제외)로 정의한 순매출(DR-101)이라 쿠폰 할인을
    다시 빼지 않는다. 이익 · 마케팅비는 원가 · 처치 단가가 있어야 해서 여기서 내지 않는다(그 값은 창 지표 `sim.metrics` 가 낸다).
  - 구매가 없는 날은 「측정된 0」이라 줄을 만든다(주문 0건 · 매출 0). 금액이 빈 구매 행이 하나라도 있으면 그 날 · 그 고객의
    매출은 0 으로 채우지 않고 ``None`` 으로 둔다.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Mapping

import pandas as pd

from src.decision.observation_contract import read_event_part
from src.measurement.schema import TIMEZONE, EventType

PURCHASE = "purchase"
COLUMNS = ("event_type", "timestamp", "customer_id", "order_amount")


def _window(events: pd.DataFrame, start: datetime, end: datetime) -> pd.DataFrame:
    missing = [name for name in COLUMNS if name not in events.columns]
    if missing:
        raise ValueError(f"이벤트 표에 필요한 칸이 없다: {missing}")
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("창의 시작 · 끝에 시간대가 없다(순간을 특정할 수 없다)")
    if end < start:
        raise ValueError("창의 끝이 시작보다 앞이다")
    stamp = events["timestamp"]
    keep = (events["event_type"] == PURCHASE) & (stamp >= pd.Timestamp(start)) & (stamp < pd.Timestamp(end))
    return events.loc[keep, ["timestamp", "customer_id", "order_amount"]]


def daily_purchases(events: pd.DataFrame, start: datetime, end: datetime) -> list[dict[str, Any]]:
    """창 `[start, end)` 의 날짜(KST)별 구매 — ``{"date", "orders", "revenue"}`` 를 날짜 순으로, 빈 날도 한 줄.

    창의 양 끝은 KST 자정이어야 한다(실험실의 시각은 늘 자정이다) — 아니면 하루가 반쪽이 되므로 거절한다.
    """
    rows = _window(events, start, end)          # 시간대 없는 창 · 뒤집힌 창은 여기서 거절한다
    lo, hi = pd.Timestamp(start).tz_convert(TIMEZONE), pd.Timestamp(end).tz_convert(TIMEZONE)
    if lo != lo.normalize() or hi != hi.normalize():
        raise ValueError("날짜별 집계의 창은 자정에서 자정까지여야 한다")
    day = rows["timestamp"].dt.tz_convert(TIMEZONE).dt.strftime("%Y-%m-%d")
    grouped = rows.assign(day=day).groupby("day", sort=True)["order_amount"]
    orders = grouped.size()
    revenue = grouped.sum(min_count=1)
    blank = grouped.apply(lambda amounts: bool(amounts.isna().any()))
    out: list[dict[str, Any]] = []
    for offset in range(int((hi - lo) / timedelta(days=1))):
        key = (lo + timedelta(days=offset)).strftime("%Y-%m-%d")
        n = int(orders.get(key, 0))
        if n == 0:
            out.append({"date": key, "orders": 0, "revenue": 0})
        elif bool(blank.get(key, False)) or pd.isna(revenue.get(key)):
            out.append({"date": key, "orders": n, "revenue": None})        # 금액이 빈 구매가 있다 — 0 으로 채우지 않는다
        else:
            out.append({"date": key, "orders": n, "revenue": int(revenue[key])})
    return out


def customer_purchases(events: pd.DataFrame, start: datetime, end: datetime) -> pd.DataFrame:
    """창 `[start, end)` 의 고객별 구매 — 색인 ``customer_id``, 칸 ``orders``(주문 수) · ``revenue``(매출, 금액이 빈 구매가 있으면 ``<NA>``).

    창 안에 구매가 없는 고객은 줄이 없다 — 「0건」으로 읽을지는 부르는 쪽이 고객 명단과 맞춰 정한다.
    """
    rows = _window(events, start, end)
    grouped = rows.groupby("customer_id", sort=True)["order_amount"]
    frame = pd.DataFrame({"orders": grouped.size().astype("Int64"), "revenue": grouped.sum(min_count=1).astype("Int64")})
    blank = grouped.apply(lambda amounts: bool(amounts.isna().any()))
    if len(frame):
        frame.loc[blank[blank].index, "revenue"] = pd.NA
    frame.index = frame.index.map(str)
    frame.index.name = "customer_id"
    return frame


def totals(rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    """날짜별 줄의 합계와 가장 큰 값 — 화면이 더하거나 고르지 않게 여기서 낸다.

    매출이 빈 날이 하나라도 있으면 합계는 내지 않는다(부분 합계가 전체처럼 보이지 않게). 가장 큰 값은 값이 있는 날 가운데서 고른다.
    """
    known = [row["revenue"] for row in rows if row.get("revenue") is not None]
    return {
        "days": len(rows), "days_without_amount": len(rows) - len(known),
        "revenue_max": max(known) if known else None,
        "revenue_total": sum(known) if rows and len(known) == len(rows) else None,
        "orders_total": sum(row["orders"] for row in rows) if rows else None,
    }


def _pair(frame: pd.DataFrame, cid: str) -> tuple[int, int | None]:
    """그 고객의 (주문 수, 구매 금액). 줄이 없으면 그 창에 구매가 없었다 — 측정된 0 이다. 금액이 빈 구매가 있으면 ``None``."""
    if cid not in frame.index:
        return 0, 0
    orders, revenue = frame.at[cid, "orders"], frame.at[cid, "revenue"]
    return int(orders), (None if pd.isna(revenue) else int(revenue))


def compare_customers(sent_world: pd.DataFrame, unsent_world: pd.DataFrame, sent: Mapping[str, str], top: int) -> dict[str, Any]:
    """같은 고객을 두 세계에서 나란히 본다 — ``sent_world`` 는 보낸 세계, ``unsent_world`` 는 아무것도 보내지 않은 세계의
    `customer_purchases` 결과, ``sent`` 는 보낸 세계의 배정(고객 → 처치, ``T0`` 은 보내지 않음).

    돌려주는 것: 보낸 고객 수 · 각 세계에서 구매한 고객 수와 주문 수 · 더 산/같은/덜 산 고객 수 · 구매 금액 합과 차이 ·
    차이가 큰 고객 ``top`` 명(늘어난 쪽 · 줄어든 쪽 모두, 같으면 고객 번호 순) · 보내지 않은 고객 가운데 두 세계의 구매가
    달랐던 수. 금액이 빈 구매가 있는 고객은 더 산/덜 산 판정과 합계에서 빼고 그 수를 적는다 — 그런 고객이 있으면 합계를 내지 않는다.
    """
    targeted = sorted(str(cid) for cid, arm in sent.items() if arm != "T0")
    arm_of = {str(cid): arm for cid, arm in sent.items()}
    rows: list[dict[str, Any]] = []
    unknown = more = same = less = buyers_sent = buyers_unsent = orders_sent = orders_unsent = revenue_sent = revenue_unsent = 0
    for cid in targeted:
        (oa, ra), (ob, rb) = _pair(sent_world, cid), _pair(unsent_world, cid)
        buyers_sent += oa > 0
        buyers_unsent += ob > 0
        orders_sent += oa
        orders_unsent += ob
        if ra is None or rb is None:
            unknown += 1
            continue
        revenue_sent += ra
        revenue_unsent += rb
        more += ra > rb
        same += ra == rb
        less += ra < rb
        rows.append({"customer_id": cid, "treatment": arm_of[cid], "orders_with": oa, "orders_without": ob,
                     "revenue_with": ra, "revenue_without": rb, "difference": ra - rb})
    rows.sort(key=lambda row: (-abs(row["difference"]), row["customer_id"]))
    shown = rows[:max(0, top)]
    aimed = set(targeted)
    others = sorted((set(map(str, sent_world.index)) | set(map(str, unsent_world.index))) - aimed)
    changed = sum(1 for cid in others if _pair(sent_world, cid) != _pair(unsent_world, cid))
    complete = unknown == 0
    return {
        "n_targeted": len(targeted),
        "buyers_with": int(buyers_sent), "buyers_without": int(buyers_unsent),
        "orders_with": int(orders_sent), "orders_without": int(orders_unsent),
        "bought_more": int(more), "bought_same": int(same), "bought_less": int(less), "amount_unknown": int(unknown),
        "revenue_with": int(revenue_sent) if complete else None, "revenue_without": int(revenue_unsent) if complete else None,
        "revenue_difference": int(revenue_sent - revenue_unsent) if complete else None,
        "revenue_reason": None if complete else f"금액이 빈 구매가 있는 고객 {unknown}명이 있어 합계를 내지 않았다",
        "others": {"n_with_purchases": len(others), "changed": int(changed)},
        "rows": shown,
        "row_scale": max((max(row["revenue_with"], row["revenue_without"]) for row in shown), default=None),
    }


def add_recorded_counts(tally: dict[str, int], raw_root: Any, start: datetime, end: datetime) -> int:
    """창 `[start, end)` 에 기록된 이벤트를 종류별로 세어 ``tally`` 에 더하고, 이번에 센 건수를 돌려준다.

    세계를 만드는 동안 주마다 부른다 — 그래서 전체를 다시 읽지 않고 그 창의 날짜 폴더(`events/date=YYYY-MM-DD/part-*`)만 읽는다.
    처음 부를 때 관측 이벤트 종류 전부를 0 으로 놓는다: 창의 모든 줄을 셌으므로 한 번도 안 나온 종류는 측정된 0 이다.
    창의 양 끝은 KST 자정이어야 한다. 부르는 쪽은 돌려받은 건수를 그 구간의 기록 건수와 대조한다(다르면 쓰지 않는다).
    """
    lo, hi = pd.Timestamp(start).tz_convert(TIMEZONE), pd.Timestamp(end).tz_convert(TIMEZONE)
    if lo != lo.normalize() or hi != hi.normalize() or hi < lo:
        raise ValueError("이벤트를 세는 창은 자정에서 자정까지여야 한다")
    events_dir = Path(raw_root) / "events"
    if not events_dir.is_dir():
        raise FileNotFoundError(f"이벤트 폴더가 없다: {events_dir}")
    if not tally:
        tally.update({kind.value: 0 for kind in EventType})
    counted = 0
    for offset in range(int((hi - lo) / timedelta(days=1))):
        folder = events_dir / f"date={(lo + timedelta(days=offset)).strftime('%Y-%m-%d')}"
        for part in sorted(folder.glob("part-*")) if folder.is_dir() else []:
            frame = read_event_part(part)
            if "event_type" not in frame.columns:
                raise ValueError(f"event_type 칸이 없는 파티션: {part.name}")
            for name, n in frame["event_type"].value_counts(dropna=False).items():
                if not isinstance(name, str):
                    raise ValueError(f"이벤트 종류가 빈 줄이 있다: {part.name}")
                tally[name] = tally.get(name, 0) + int(n)
                counted += int(n)
    return counted
