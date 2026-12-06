"""실험실 타임라인 — 자동 실험 단계에 「날짜별 구매」 · 「미리 본 다음 구간」 · 「고객별 두 세계 비교」를 싣는다.

리드 요청(2026-12-07): 전체 타임라인을 날짜별 · 고객별로 그래프로 보고, 결정마다 표시선이 생겨 「이때 이렇게 적용했다」가 보이게.

싣는 것(자동 실험 단계의 ``timeline``)
  - ``main``     본선의 날짜별 구매(주문 수 · 순매출). 지난 자동 실험이 실은 곳 다음 날부터 지금까지 — 단계들의 조각을 이으면
                 세계의 처음부터 마지막 자동 실험 시점까지가 된다(화면은 잇기만 한다).
  - ``preview``  엔진이 고른 방법으로 **평행 세계에서 미리 돌린** 다음 구간의 날짜별 구매. 그 방법을 같은 조건으로 적용하면 본선이
                 이 값과 같아진다(같은 시점 · 같은 배정 · 같은 기간 — 장부의 「실험에서 잰 값과 같음」과 같은 근거).
  - ``customers`` 고른 방법이 보낸 고객을, 보낸 세계와 아무것도 보내지 않은 세계(S0)에서 나란히 본 것 — 구매한 고객 수 ·
                 더 산/같은/덜 산 고객 수 · 차이가 큰 고객 몇 명. 보내지 않은 고객 가운데 두 세계의 구매가 달랐던 수도 함께 적는다
                 (두 세계가 보낸 것 말고도 달랐는지 읽는 사람이 판단하게).

지키는 선
  - 날짜별 · 고객별 값은 관측된 ``purchase`` 이벤트의 순매출과 주문 수다(`src/decision/lab_series.py`). 이익 · 마케팅비 · 쓴 돈
    1원당 값은 원가와 처치 비용 근거가 필요해 결정 구간(창) 단위로만 잰다 — 그 값은 단계의 전략 줄과 장부에 있다.
  - 재료가 없으면 그 칸은 ``not_run`` 과 사유다. 타임라인을 만들지 못해도 자동 실험 자체는 기록한다(여기서 예외를 올리지 않는다).
  - 화면이 더하거나 고르지 않도록 합계 · 가장 큰 값 · 보여 줄 고객을 여기서 정한다(대시보드 DG-3).
"""

from __future__ import annotations

import importlib
from datetime import datetime
from typing import Any, Mapping

from src.orchestration import lab

#: 고객별 표에 싣는 줄 수 — 차이(보낸 세계 − 보내지 않은 세계)의 크기가 큰 순, 늘어난 쪽 · 줄어든 쪽 모두.
CUSTOMER_ROWS = 12

NOTE = ("날짜별 막대는 그날 관측된 구매의 순매출(할인 뒤 상품 합계, 배송비 제외)입니다. 이익과 마케팅비는 원가 · 쿠폰 비용 근거가 "
        "있어야 해서 결정 구간 단위로만 잽니다.")
PREVIEW_NOTE = ("결정 전에 평행 세계에서 미리 돌려 본 값입니다. 같은 조건으로 적용하면 본선이 이 값과 같아집니다 — 실제 서비스에서는 "
                "미리 볼 수 없는 구간입니다.")
CUSTOMER_NOTE = ("같은 가상 고객을 두 세계에서 본 값입니다(보낸 세계 대 아무것도 보내지 않은 세계). 실제 서비스에서는 한 고객의 두 "
                 "세계를 함께 볼 수 없습니다. 값은 구매 금액이고 이익이 아닙니다.")


def _series() -> Any:
    return importlib.import_module("src.decision.lab_series")


def _not_run(reason: str) -> dict[str, Any]:
    return {"status": "not_run", "reason": reason}


def branch_series(events: Any, start: datetime, end: datetime) -> dict[str, Any]:
    """분기 하나의 이벤트 표에서 날짜별 · 고객별 구매를 뽑는다. 못 뽑으면 사유."""
    if events is None:
        return _not_run("이 분기의 이벤트 표를 읽지 못했다")
    try:
        module = _series()
        return {"status": "ok", "reason": None, "daily": module.daily_purchases(events, start, end),
                "customers": module.customer_purchases(events, start, end)}
    except Exception as error:  # noqa: BLE001 — 타임라인을 못 만들어도 실험은 남긴다
        return _not_run(f"{type(error).__name__}: {error}")


def covered_until(steps: list[Mapping[str, Any]]) -> str | None:
    """지난 자동 실험들이 본선의 날짜별 구매를 어디까지 실었나 — 없으면 ``None``(세계의 처음부터 싣는다)."""
    for step in reversed(steps):
        main = ((step.get("timeline") or {}).get("main") or {}) if isinstance(step, Mapping) else {}
        if step.get("kind") == "explore" and main.get("status") == "ok" and isinstance(main.get("to"), str):
            return main["to"]
    return None


def main_segment(events: Any, world: Mapping[str, Any], at: datetime) -> dict[str, Any]:
    """본선의 날짜별 구매 — 지난 자동 실험이 실은 곳부터 ``at`` 까지."""
    try:
        since = covered_until(world.get("steps", [])) or world["timeline"]["start"]
        start = lab.parse_stamp(since)
        if start > at:
            return _not_run("지난 기록이 지금 시점보다 뒤까지 실려 있다")
        rows = _series().daily_purchases(events, start, at)
        return {"status": "ok", "reason": None, "from": lab.iso(start), "to": lab.iso(at), "rows": rows, **_series().totals(rows)}
    except Exception as error:  # noqa: BLE001
        return _not_run(f"{type(error).__name__}: {error}")


def preview(series: Mapping[str, Any], pick: str | None, at: datetime, end: datetime,
            window_revenue: float | None = None) -> dict[str, Any]:
    """고른 방법의 평행 세계가 미리 본 다음 구간. ``window_revenue`` 는 그 분기의 창 지표(매출)다 — 날짜별 합과 대조해 적는다."""
    if pick is None:
        return _not_run("고른 방법이 없다")
    mine = series.get(pick) or {}
    if mine.get("status") != "ok":
        return _not_run(f"{pick} 의 날짜별 구매를 내지 못했다 — {mine.get('reason') or '분기가 끝나지 않았다'}")
    rows = mine["daily"]
    totals = _series().totals(rows)
    # 날짜별 합이 그 분기의 창 지표와 같은가 — 두 값은 다른 길(이벤트 표 대 측정 계층)로 나온다. 재료가 없으면 판정하지 않는다.
    total = totals["revenue_total"]
    matches = None if window_revenue is None or total is None else abs(float(window_revenue) - float(total)) < 0.5
    return {"status": "ok", "reason": None, "strategy": pick, "from": lab.iso(at), "to": lab.iso(end), "rows": rows, **totals,
            "window_revenue": window_revenue, "matches_window": matches, "note": PREVIEW_NOTE}


def customer_view(series: Mapping[str, Any], pick: str | None, plan: Mapping[str, str] | None) -> dict[str, Any]:
    """고른 방법이 보낸 고객을 두 세계(보낸 세계 · 보내지 않은 세계)에서 나란히 본다 — 계산은 의사결정 계층의 일이다."""
    if pick is None:
        return _not_run("고른 방법이 없다")
    if pick == "S0":
        return _not_run("고른 방법이 아무것도 보내지 않는 것이라 견줄 두 세계가 없다")
    for sid in (pick, "S0"):
        if (series.get(sid) or {}).get("status") != "ok":
            return _not_run(f"{sid} 의 고객별 구매를 내지 못했다 — {(series.get(sid) or {}).get('reason') or '분기가 끝나지 않았다'}")
    if not any(arm != "T0" for arm in (plan or {}).values()):
        return _not_run(f"{pick} 는 이번에 보낸 고객이 없다")
    try:
        compared = _series().compare_customers(series[pick]["customers"], series["S0"]["customers"], plan or {}, CUSTOMER_ROWS)
        shown = len(compared["rows"])
        return {"status": "ok", "reason": None, "strategy": pick, "against": "S0", **compared,
                "rows_order": f"두 세계의 구매 금액 차이가 큰 순으로 {shown}명(늘어난 쪽 · 줄어든 쪽 모두, 같으면 고객 번호 순)",
                "note": CUSTOMER_NOTE}
    except Exception as error:  # noqa: BLE001
        return _not_run(f"{type(error).__name__}: {error}")


def build(world: Mapping[str, Any], events: Any, at: datetime, end: datetime, series: Mapping[str, Any], pick: str | None,
          plans: Mapping[str, Mapping[str, str]], rows: list[Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """자동 실험 단계에 실을 ``timeline`` — 세 칸 각각이 자기 상태와 사유를 가진다. ``rows`` 는 그 단계의 전략 줄(창 지표 대조용)."""
    mine = next((row for row in rows or [] if row.get("id") == pick), None) or {}
    window_revenue = lab.ok_value((mine.get("metrics") or {}).get("revenue"))
    return {"note": NOTE, "main": main_segment(events, world, at), "preview": preview(series, pick, at, end, window_revenue),
            "customers": customer_view(series, pick, plans.get(pick) if pick else None)}
