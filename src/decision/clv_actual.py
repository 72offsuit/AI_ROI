"""12개월 CLV 예측과 **실제 12개월 매출**의 대조 (SRS CLV-004 「Actual vs Predicted」 · DR-217 의 2b).

`clv_lifetime.evaluate_lifetime` 은 관측 창의 예측 구매 수 · 매출(할인 전)을 실제와 견준다. 이 모듈은 그 옆에서, 전략과
「고가치(상위 20%)」 판정이 실제로 쓰는 값 — **고객별 12개월 할인 CLV(`clv_12m`)** — 이 같은 고객의 실제 12개월 매출을
얼마나 잘 가려내는지를 본다. 순위 일치(스피어만) · 상위 구간 적중 · 예측 순 열 묶음의 실제 평균이다.

지키는 것
  - 입력은 고객별 예측과 고객별 실제 매출 두 열뿐이다. 모델을 학습하지도, 이벤트를 읽지도 않는다 — 실제 매출을 어떻게
    관측했는지(처치 없는 분기 · 관측 근거)는 부르는 쪽(`src/orchestration/lab_clv_check.py`)의 일이다.
  - 예측이 없는 고객(기준 시각 전 구매 이력이 없어 모형이 예측하지 않은 고객)과 실제 매출을 모르는 고객은 **0 으로 채우지 않고
    비교에서 빼며 수를 남긴다.** 예측이 없는 고객의 실제 평균은 따로 적는다 — 모형이 보지 못하는 몫이 얼마인지 보이게.
  - 예측은 할인 현재가치(월말 현금흐름, 연 할인율)이고 실제는 할인하지 않은 합이다. 합계 비교는 그만큼 예측이 작게 나오는
    쪽으로 치우친다 — 기록의 ``basis`` 에 적는다. 순위 지표는 이 차이의 영향을 받지 않는다.
  - 봉인 경로(학습 · 평가 실행 · 전략)는 이 모듈을 부르지 않는다.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from src.decision.clv import top_hit

#: 열 묶음을 내기 위한 최소 비교 고객 수 — 묶음마다 10명은 있어야 평균을 말할 수 있다.
MIN_PER_BIN = 10


def _spearman(a: np.ndarray, b: np.ndarray) -> float | None:
    from scipy.stats import spearmanr

    if len(a) < 3 or np.std(a) == 0 or np.std(b) == 0:
        return None
    return float(spearmanr(a, b).statistic)


def _bins(pred: np.ndarray, actual: np.ndarray, n_bins: int) -> list[dict[str, Any]] | None:
    """예측이 낮은 순 → 높은 순으로 같은 크기 ``n_bins`` 묶음. 묶음마다 인원 · 예측 평균 · 실제 평균 · 실제로 산 고객 비율."""
    if len(pred) < n_bins * MIN_PER_BIN:
        return None
    order = np.argsort(pred, kind="mergesort")
    rows = []
    for k, chunk in enumerate(np.array_split(order, n_bins), start=1):
        rows.append({"bin": k, "n": int(len(chunk)), "predicted_mean": float(pred[chunk].mean()),
                     "actual_mean": float(actual[chunk].mean()),
                     "share_with_purchase": float((actual[chunk] > 0).mean())})
    return rows


def lifetime_vs_actual(predicted: pd.Series, actual_revenue: pd.Series, *, high_value_share: float,
                       n_bins: int = 10) -> dict[str, Any]:
    """고객별 12개월 CLV 예측과 실제 12개월 매출의 대조 — 집계만 돌려준다(고객별 값은 싣지 않는다).

    ``actual_revenue`` 의 index 가 비교 모집단이다(기준 시각에 알려진 고객). ``predicted`` 는 그 고객의 예측이고, 없으면 NaN.
    """
    if not (0 < high_value_share < 1):
        raise ValueError(f"high_value_share 는 0 과 1 사이여야 한다: {high_value_share!r}")
    actual = pd.Series(actual_revenue).astype(float)
    pred = pd.Series(predicted).reindex(actual.index).astype(float)
    has_pred = np.isfinite(pred.to_numpy())
    has_actual = np.isfinite(actual.to_numpy())
    keep = has_pred & has_actual
    out: dict[str, Any] = {
        "n_population": int(len(actual)),
        "n_no_prediction": int((~has_pred).sum()),
        "n_actual_missing": int((~has_actual).sum()),
        "n_compared": int(keep.sum()),
        "high_value_share": float(high_value_share),
        "basis": "예측 = 12개월 할인 매출 현재가치(월말 현금흐름), 실제 = 같은 12개월의 주문 금액 합(할인하지 않음). "
                 "합계 · 오차는 그만큼 예측이 작게 나오는 쪽으로 치우친다. 순위 지표는 영향이 없다.",
    }
    # 모형이 예측하지 않은 고객(구매 이력 없음)이 실제로 얼마나 샀는지 — 0 으로 섞지 않고 따로 둔다
    unseen = (~has_pred) & has_actual
    out["no_prediction"] = {"n_with_actual": int(unseen.sum()),
                            "actual_mean": float(actual.to_numpy()[unseen].mean()) if unseen.any() else None,
                            "actual_total": float(actual.to_numpy()[unseen].sum()) if unseen.any() else None}
    if not keep.any():
        out.update(status="not_run", reason="예측과 실제가 둘 다 있는 고객이 없다")
        return out
    p, a = pred.to_numpy()[keep], actual.to_numpy()[keep]
    k = max(1, int(math.ceil(len(p) * high_value_share)))
    top = np.argsort(-p, kind="mergesort")[:k]
    rest = np.setdiff1d(np.arange(len(p)), top, assume_unique=True)
    total = float(a.sum())
    out.update(
        status="ok", reason=None,
        predicted={"mean": float(p.mean()), "total": float(p.sum())},
        actual={"mean": float(a.mean()), "total": total, "share_with_purchase": float((a > 0).mean())},
        total_ratio_predicted_over_actual=float(p.sum() / total) if total > 0 else None,
        mean_error=float(np.mean(p - a)), mae=float(np.mean(np.abs(p - a))),
        spearman=_spearman(p, a),
        high_value={
            "n": int(k),
            # 예측 상위와 실제 상위가 겹치는 비율 — 42일 대조의 top20_hit 과 같은 정의(`clv.top_hit`)
            "hit": float(top_hit(a, p, high_value_share)),
            "actual_mean": float(a[top].mean()),
            "rest_actual_mean": float(a[rest].mean()) if len(rest) else None,
            "actual_revenue_share": float(a[top].sum() / total) if total > 0 else None,
        },
        bins=_bins(p, a, n_bins),
    )
    if out["bins"] is None:
        out["bins_reason"] = f"비교 고객이 {n_bins * MIN_PER_BIN}명 미만이라 묶음 평균을 내지 않는다"
    return out
