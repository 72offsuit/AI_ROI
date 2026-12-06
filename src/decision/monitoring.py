"""모델 모니터링 — Feature 드리프트(PSI·KS) · 성능 추이 · 경보 (스프린트 1 D12, 이슈 #94 · SRS MON-001~004).

입력은 두 시점의 Feature 테이블(`sprint_table.build_feature_table` 의 결과)과 시점별 (y, p)다.
시뮬레이터 내부·숨김 영역은 모른다.

PSI 규칙:
  - 구간은 **기준(expected) 분포의 분위수**로 정한다(기본 10 분위). 같은 분위 경계가 겹치면
    합친다(이산 값·0 이 많은 횟수 Feature). 기준 최솟값 아래·최댓값 위 값도 각자 구간에 들어간다.
  - **결손(NaN)은 별도 구간이다.** 0 으로 채우지 않는다 — 결손률이 바뀌는 것 자체가 드리프트다.
  - 비율이 0 인 구간은 ``EPS`` 로 바닥을 깐다(ln 0 회피). 이 값이 PSI 를 키우는 쪽이라 보수적이다.
  - 수치가 아닌 열은 범주 값마다 구간을 둔다.
  - **비유한 값(±∞)은 데이터 오류다**(#361 리뷰). 분위 구간에도 결손 구간에도 넣지 않는다 — 어느 한쪽에 하나라도
    있으면 그 Feature 의 PSI · KS 를 내지 않고 ``계산 불가`` 로 둔다(사유에 건수). 결손률은 NaN 만 세고, 비유한
    비율은 ``nonfinite_ref`` · ``nonfinite_cur`` 로 따로 싣는다.
  - 기준에 유한값이 하나도 없으면(전부 결손) 값 구간이 하나뿐이라 PSI 는 결손률 변화만 반영한다 — 값은 그대로
    내고 ``note`` 에 그 사실을 적는다.
  - **수치형 · 범주형 판정은 한 곳(``feature_basis``)에서 한다**(#361 2차 리뷰). 기준과 현재의 자료형 종류가
    다르면(수치 ↔ 문자열 등) 그것도 데이터 오류다 — PSI · KS 를 내지 않고 ``계산 불가`` 로 둔다. ±∞ 는 수치 열뿐
    아니라 object 열 안의 실수 값에서도 센다. 오류가 있어도 각 측의 근거(``nonfinite_*`` · ``dtype_*``)는 싣는다.

등급(업계 관행 — 근거 문헌 없음, 스프린트 가정): PSI < 0.1 안정 · 0.1 ≤ PSI < 0.25 주의 · ≥ 0.25 경보.
값을 낼 수 없으면 ``계산 불가`` 다(통과가 아니다).

임계 비교의 정밀도: 값(PSI · 지표 변화폭)을 소수 ``COMPARE_DECIMALS`` 자리로 반올림해 임계와 비교한다(#361 리뷰).
``0.85 → 0.80`` 의 하락폭은 부동소수점으로 0.04999999999999993 이라 그대로 비교하면 ``≥ 0.05`` 에서 빠진다.
"""

from __future__ import annotations

import math
from typing import Any, Iterable, Mapping

import numpy as np
import pandas as pd

EPS = 1e-4
#: 임계 비교 전 반올림 자릿수 — 부동소수점 표현 오차(~1e-16)보다 훨씬 크고 지표의 의미 있는 자릿수보다 훨씬 작다.
COMPARE_DECIMALS = 9
PSI_WARNING = 0.10
PSI_ALERT = 0.25
LEVEL_STABLE, LEVEL_WARNING, LEVEL_ALERT, LEVEL_NA = "안정", "주의", "경보", "계산 불가"

DEFAULT_THRESHOLDS: dict[str, float] = {
    "psi_warning": PSI_WARNING,
    "psi_alert": PSI_ALERT,
    # 기준 시점 대비 하락폭(절대값). 근거 문헌 없음 — 스프린트 가정.
    "roc_auc_drop": 0.05,
    "pr_auc_drop": 0.05,
    "brier_rise": 0.02,
}


def reaches(value: float, threshold: float) -> bool:
    """``value ≥ threshold`` — 계약 정밀도(소수 ``COMPARE_DECIMALS`` 자리)로 비교한다."""
    return round(float(value), COMPARE_DECIMALS) >= float(threshold)


def below(value: float, threshold: float) -> bool:
    """``value < threshold`` — ``reaches`` 의 부정(같은 정밀도)."""
    return not reaches(value, threshold)


KIND_NUMERIC, KIND_BOOLEAN, KIND_CATEGORICAL = "numeric", "boolean", "categorical"


def _kind(dtype: Any) -> str:
    """열의 종류 — 수치(정수 · 실수) · 참거짓 · 범주(그 밖 전부: object · 문자열 · category)."""
    if pd.api.types.is_bool_dtype(dtype):
        return KIND_BOOLEAN
    if pd.api.types.is_numeric_dtype(dtype):
        return KIND_NUMERIC
    return KIND_CATEGORICAL


def _nonfinite_count(series: pd.Series) -> int:
    """±∞ 의 개수. NaN(결손)과 문자열(``'inf'``)은 세지 않는다.

    수치 열은 값으로 센다. 그 밖의 열(object 등)은 **실수 객체인 원소**만 본다 — 자료형이 object 로 바뀌어도
    그 안의 무한대는 무한대다.
    """
    kind = _kind(series.dtype)
    if kind == KIND_NUMERIC:
        return int(np.isinf(series.astype(float).to_numpy()).sum())
    if kind == KIND_BOOLEAN:
        return 0
    return sum(1 for v in series.to_numpy(dtype=object) if isinstance(v, (float, np.floating)) and math.isinf(v))


def feature_basis(expected, actual) -> dict[str, Any]:
    """한 Feature 의 기준 · 현재를 비교할 수 있는가 — 종류 판정과 데이터 오류 확인의 **한 곳**.

    ``psi`` · KS · ``feature_drift`` 가 모두 이 판정을 쓴다(판정이 두 벌이면 한쪽만 오류를 본다 — #361 2차 리뷰).
    ``error`` 가 있으면 PSI · KS 를 내지 않는다: 자료형 종류 불일치(수치 ↔ 범주 ↔ 참거짓), 어느 한쪽의 ±∞.
    """
    e, a = pd.Series(expected), pd.Series(actual)
    kind_ref, kind_cur = _kind(e.dtype), _kind(a.dtype)
    inf_ref, inf_cur = _nonfinite_count(e), _nonfinite_count(a)
    problems = []
    if kind_ref != kind_cur:
        problems.append(f"자료형 불일치 — 기준 {e.dtype}({kind_ref}) · 현재 {a.dtype}({kind_cur})")
    if inf_ref or inf_cur:
        problems.append(f"비유한 값(±∞) — 기준 {inf_ref}건 · 현재 {inf_cur}건")
    return {
        "kind": kind_ref if kind_ref == kind_cur else None, "kind_ref": kind_ref, "kind_cur": kind_cur,
        "dtype_ref": str(e.dtype), "dtype_cur": str(a.dtype),
        "nonfinite_ref": inf_ref, "nonfinite_cur": inf_cur,
        "error": (" · ".join(problems) + ": 데이터 오류라 PSI · KS 를 내지 않는다") if problems else None,
    }


def _proportions(codes: np.ndarray, n_bins: int) -> np.ndarray:
    counts = np.bincount(codes, minlength=n_bins).astype(float)
    total = counts.sum()
    return counts / total if total else counts


def _numeric_codes(expected: np.ndarray, actual: np.ndarray, bins: int) -> tuple[np.ndarray, np.ndarray, int]:
    """기준 분위수 구간 코드. 마지막 코드는 결손 구간이다."""
    finite = expected[~np.isnan(expected)]
    if finite.size:
        inner = np.quantile(finite, np.linspace(0, 1, bins + 1)[1:-1])
        below = np.nextafter(finite.min(), -np.inf)  # 기준 최솟값 미만 구간
        cuts = np.unique(np.concatenate([[below], inner, [finite.max()]]))
    else:
        cuts = np.array([])
    n_value_bins = len(cuts) + 1
    missing = n_value_bins

    def code(x: np.ndarray) -> np.ndarray:
        out = np.searchsorted(cuts, x, side="left")  # (c_{i-1}, c_i] → i
        return np.where(np.isnan(x), missing, out)

    return code(expected), code(actual), n_value_bins + 1


def _categorical_codes(expected: pd.Series, actual: pd.Series) -> tuple[np.ndarray, np.ndarray, int]:
    values = pd.Index(pd.concat([expected, actual]).dropna().astype(str).unique())
    missing = len(values)

    def code(s: pd.Series) -> np.ndarray:
        idx = values.get_indexer(s.astype(object).where(s.notna(), None).map(
            lambda v: None if v is None else str(v)))
        return np.where(s.isna().to_numpy(), missing, idx)

    return code(expected), code(actual), missing + 1


def psi(expected, actual, bins: int = 10) -> float:
    """Population Stability Index. 표본이 비었거나 데이터 오류(자료형 종류 불일치 · ±∞)면 ``nan``(계산 불가)."""
    e = pd.Series(expected)
    a = pd.Series(actual)
    return _psi(e, a, bins, feature_basis(e, a))


def _psi(e: pd.Series, a: pd.Series, bins: int, basis: Mapping[str, Any]) -> float:
    if len(e) == 0 or len(a) == 0:
        return math.nan
    if basis["error"]:
        return math.nan  # 데이터 오류 — 구간에 넣어 값을 만들지 않는다
    if basis["kind"] == KIND_NUMERIC:
        ec, ac, n = _numeric_codes(e.astype(float).to_numpy(), a.astype(float).to_numpy(), bins)
    else:
        ec, ac, n = _categorical_codes(e, a)
    pe = np.clip(_proportions(ec, n), EPS, None)
    pa = np.clip(_proportions(ac, n), EPS, None)
    return float(np.sum((pa - pe) * np.log(pa / pe)))


def psi_level(value: float | None, warning: float = PSI_WARNING, alert: float = PSI_ALERT) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return LEVEL_NA
    if reaches(value, alert):
        return LEVEL_ALERT
    if reaches(value, warning):
        return LEVEL_WARNING
    return LEVEL_STABLE


def _ks(e: pd.Series, a: pd.Series, basis: Mapping[str, Any]) -> tuple[float | None, float | None]:
    """KS — 두 쪽 모두 수치이고 데이터 오류가 없을 때만. PSI 와 같은 판정(``feature_basis``)을 쓴다."""
    try:
        from scipy.stats import ks_2samp
    except ImportError:  # scipy 없으면 KS 는 계산 불가 — PSI 만 낸다
        return None, None
    if basis["error"] or basis["kind"] != KIND_NUMERIC:
        return None, None
    e, a = e.dropna().astype(float), a.dropna().astype(float)
    if len(e) == 0 or len(a) == 0:
        return None, None
    res = ks_2samp(e.to_numpy(), a.to_numpy())
    return float(res.statistic), float(res.pvalue)


def feature_drift(X_ref: pd.DataFrame, X_cur: pd.DataFrame, bins: int = 10, *,
                  columns: Iterable[str] | None = None,
                  warning: float = PSI_WARNING, alert: float = PSI_ALERT) -> pd.DataFrame:
    """Feature 별 PSI·KS·결손률·등급. 한쪽에만 있는 열은 ``계산 불가`` 행으로 남긴다(빠뜨리지 않는다).

    데이터 오류(자료형 종류 불일치 · ±∞)가 있는 Feature 는 PSI · KS 를 내지 않는다(``계산 불가``, 사유에 근거).
    ``nonfinite_*`` 는 ±∞ 비율, ``missing_*`` 는 NaN 비율, ``dtype_*`` · ``kind`` 는 판정에 쓴 자료형이다 — 오류가
    있어도 각 측의 근거는 싣는다. ``note`` 는 값은 냈지만 읽을 때 알아야 할 것(기준에 유한값 없음)이다.
    """
    cols = list(columns) if columns is not None else list(dict.fromkeys([*X_ref.columns, *X_cur.columns]))
    rows: list[dict[str, Any]] = []
    for col in cols:
        row: dict[str, Any] = {"feature": col, "n_ref": int(len(X_ref)), "n_cur": int(len(X_cur))}
        if col not in X_ref.columns or col not in X_cur.columns:
            side = "ref" if col not in X_ref.columns else "cur"
            row.update(psi=None, level=LEVEL_NA, reason=f"열 없음({side})", ks_stat=None, ks_pvalue=None,
                       missing_ref=None, missing_cur=None, nonfinite_ref=None, nonfinite_cur=None, note=None,
                       kind=None, dtype_ref=None, dtype_cur=None)
            rows.append(row)
            continue
        e, a = X_ref[col], X_cur[col]
        basis = feature_basis(e, a)
        value = _psi(e, a, bins, basis)
        ks_stat, ks_p = _ks(e, a, basis)
        reason = note = None
        if basis["error"]:
            reason = basis["error"]
        elif math.isnan(value):
            reason = "표본 없음"
        elif basis["kind"] == KIND_NUMERIC and len(e) and int(e.notna().sum()) == 0:
            note = ("기준 · 현재 모두 유한값이 없다 — 비교할 값 분포가 없다(결손률만 같다)" if int(a.notna().sum()) == 0
                    else "기준에 유한값이 없다 — 값 구간이 하나뿐이라 PSI 는 결손률 변화만 반영한다")
        row.update(
            psi=None if math.isnan(value) else value,
            level=psi_level(value, warning, alert),
            reason=reason,
            ks_stat=ks_stat, ks_pvalue=ks_p,
            missing_ref=float(e.isna().mean()) if len(e) else None,
            missing_cur=float(a.isna().mean()) if len(a) else None,
            nonfinite_ref=basis["nonfinite_ref"] / len(e) if len(e) else None,
            nonfinite_cur=basis["nonfinite_cur"] / len(a) if len(a) else None,
            note=note, kind=basis["kind"], dtype_ref=basis["dtype_ref"], dtype_cur=basis["dtype_cur"],
        )
        rows.append(row)
    frame = pd.DataFrame(rows, columns=["feature", "psi", "level", "reason", "ks_stat", "ks_pvalue",
                                        "missing_ref", "missing_cur", "nonfinite_ref", "nonfinite_cur", "note",
                                        "kind", "dtype_ref", "dtype_cur", "n_ref", "n_cur"])
    return frame.set_index("feature")


def _one_period(y: np.ndarray, p: np.ndarray, threshold: float | None) -> dict[str, Any]:
    from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

    mask = ~(np.isnan(y) | np.isnan(p))
    y, p = y[mask].astype(int), p[mask]
    row: dict[str, Any] = {"n": int(len(y)), "n_dropped_missing": int((~mask).sum()),
                           "n_pos": int(y.sum()) if len(y) else 0}
    row["prevalence"] = float(y.mean()) if len(y) else None
    if len(y) == 0:
        row.update(roc_auc=None, pr_auc=None, brier=None, status="계산 불가 — 표본 없음")
    elif len(np.unique(y)) < 2:
        row.update(roc_auc=None, pr_auc=None, brier=float(brier_score_loss(y, p, pos_label=1)),
                   status="계산 불가 — 단일 클래스(AUC 정의 안 됨)")
    else:
        row.update(roc_auc=float(roc_auc_score(y, p)), pr_auc=float(average_precision_score(y, p)),
                   brier=float(brier_score_loss(y, p)), status="ok")
    if threshold is None:
        row.update(threshold=None, precision=None, recall=None)
    else:
        pred = p >= threshold
        tp = int((pred & (y == 1)).sum())
        row.update(threshold=float(threshold),
                   precision=None if pred.sum() == 0 else tp / int(pred.sum()),
                   recall=None if y.sum() == 0 else tp / int(y.sum()))
    return row


def performance_trend(by_time: Mapping[str, tuple[Any, Any]] | pd.DataFrame, *,
                      threshold: float | None = None, time_col: str = "time",
                      y_col: str = "y", p_col: str = "p") -> pd.DataFrame:
    """시점별 ROC-AUC · PR-AUC · Brier(보정) · (임계값이 있으면) Precision·Recall.

    입력: ``{시점: (y, p)}`` 또는 ``time``·``y``·``p`` 열의 DataFrame. 시점 순서는 입력 순서다
    (dict) 또는 정렬 순서(DataFrame). 단일 클래스 시점의 AUC 는 ``None`` 이다(0.5 로 채우지 않는다).
    임계값은 학습에서 정한 값을 넘긴다 — 여기서 고르지 않는다(Test 로 임계값을 고르면 누수다).
    """
    if isinstance(by_time, pd.DataFrame):
        items = [(str(t), (g[y_col].to_numpy(), g[p_col].to_numpy()))
                 for t, g in by_time.groupby(time_col, sort=True)]
    else:
        items = [(str(t), v) for t, v in by_time.items()]
    rows = []
    for t, (y, p) in items:
        row = _one_period(np.asarray(y, dtype=float), np.asarray(p, dtype=float), threshold)
        rows.append({"time": t, **row})
    return pd.DataFrame(rows).set_index("time") if rows else pd.DataFrame(
        columns=["n", "roc_auc", "pr_auc", "brier"]).rename_axis("time")


def _finite(v: Any) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


#: (지표, 임계 이름, 나빠지는 방향) — 첫 시점 대비 변화 규칙. 규칙 이름 = 임계 이름.
PERFORMANCE_RULES = (("roc_auc", "roc_auc_drop", -1), ("pr_auc", "pr_auc_drop", -1), ("brier", "brier_rise", +1))
CHECK_EVALUATED, CHECK_NOT_EVALUABLE = "evaluated", "not_evaluable"


CAUSE_INVALID_TIME, CAUSE_MISSING_METRIC = "invalid_time", "missing_metric"
#: 한 경보에 묶인 규칙들의 사유가 서로 다를 때의 경보 ``cause`` — 규칙별 사유는 ``rule_reasons`` 에 있다(#361 P3).
CAUSE_MIXED = "mixed"


def _time_issue(row: Any) -> str | None:
    """추이 표의 ``time_problem`` 칸 — 그 시점의 기준일을 쓸 수 없는 이유. 칸이 없으면(기존 호출자) None."""
    value = row.get("time_problem") if hasattr(row, "get") else None
    return value if isinstance(value, str) and value else None


def performance_rule_checks(trend: pd.DataFrame | None,
                            thresholds: Mapping[str, float] | None = None) -> list[dict[str, Any]]:
    """MON-003 성능 규칙을 **평가했는지** — 규칙 · 시점마다 한 줄. ``alerts`` 가 이 목록에서 경보를 만든다.

    ``status`` 는 ``evaluated``(``fired`` 가 참 · 거짓) 또는 ``not_evaluable``. 평가 여부는 **규칙마다** 「유효한
    기준일 + 그 규칙이 읽는 지표」로 정한다(#361 3차 리뷰 — ROC-AUC 가 비었다고 Brier 규칙까지 건너뛰지 않는다).
    평가하지 못한 이유는 ``cause`` 로 가른다 — ``invalid_time``(추이 표의 ``time_problem`` 칸: 기준일 오류) ·
    ``missing_metric``(그 규칙이 읽는 지표의 값이 없다). ``reason`` 은 사람이 읽는 같은 내용이다.
    하한(``roc_auc_floor``)은 임계에 있을 때만, 모든 시점에 대해 낸다. 변화 규칙은 첫 시점 대비 그 뒤 시점마다 낸다.
    """
    th = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
    checks: list[dict[str, Any]] = []
    if trend is None or not len(trend):
        return checks

    def blocked(cause: str | None, reason: str | None) -> dict[str, Any]:
        return {"status": CHECK_NOT_EVALUABLE, "fired": None, "cause": cause, "reason": reason}

    floor = th.get("roc_auc_floor")
    if floor is not None:
        for t, row in trend.iterrows():
            issue, cur = _time_issue(row), _finite(row.get("roc_auc"))
            check = {"rule": "roc_auc_floor", "metric": "roc_auc", "time": str(t), "reference_time": None,
                     "threshold": float(floor), "value": cur, "reference_value": None, "change": None}
            if issue:
                check.update(blocked(CAUSE_INVALID_TIME, f"기준일 오류 — {issue}"))
            elif cur is None:
                check.update(blocked(CAUSE_MISSING_METRIC, "이 시점 값 결손"))
            else:
                check.update(status=CHECK_EVALUATED, fired=below(cur, floor), cause=None, reason=None)
            checks.append(check)
    ref_time, ref = trend.index[0], trend.iloc[0]
    ref_issue = _time_issue(ref)
    for t, row in trend.iloc[1:].iterrows():
        issue = _time_issue(row)
        for metric, key, sign in PERFORMANCE_RULES:
            base, cur = _finite(ref.get(metric)), _finite(row.get(metric))
            check = {"rule": key, "metric": metric, "time": str(t), "reference_time": str(ref_time),
                     "threshold": th[key], "value": cur, "reference_value": base, "change": None}
            if issue:
                check.update(blocked(CAUSE_INVALID_TIME, f"기준일 오류 — {issue}"))
            elif ref_issue:
                check.update(blocked(CAUSE_INVALID_TIME, f"기준 시점 기준일 오류 — {ref_issue}"))
            elif base is None or cur is None:
                check.update(blocked(CAUSE_MISSING_METRIC,
                                     "두 시점 값 결손" if base is None and cur is None
                                     else "기준 시점 값 결손" if base is None else "이 시점 값 결손"))
            else:
                check.update(change=cur - base, status=CHECK_EVALUATED, cause=None, reason=None,
                             fired=reaches((cur - base) * sign, th[key]))  # 양수 = 나빠짐
            checks.append(check)
    return checks


def alerts(drift_df: pd.DataFrame | None, trend: pd.DataFrame | None,
           thresholds: Mapping[str, float] | None = None) -> list[dict[str, Any]]:
    """경보 목록 (MON-003). 드리프트: Feature PSI 가 주의/경보 기준 이상. 성능: **첫 시점 대비**
    ROC-AUC·PR-AUC 하락폭 또는 Brier 상승폭이 기준 이상. 값이 없는 시점은 비교하지 않는다
    (경보 없음 ≠ 정상 — 계산 불가 시점은 ``performance_not_evaluable`` 경보로 남긴다). 평가하지 못한 규칙은
    지표마다 남긴다(ROC-AUC 뿐 아니라 PR-AUC · Brier 도 — #361 2차 리뷰). 규칙의 평가 여부 자체는
    ``performance_rule_checks`` 가 낸다 — 이 함수는 그 목록에서 경보를 만든다(규칙은 한 벌).

    ``thresholds`` 에 ``roc_auc_floor`` 가 있으면 **어느 시점이든**(첫 시점 포함) ROC-AUC 가 그 값 미만일 때
    ``performance_floor`` 경보를 낸다(DR-222-monitoring-report — SRS ML-004 의 0.78). 기본 임계에는 없다.
    """
    th = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
    out: list[dict[str, Any]] = []
    if drift_df is not None and len(drift_df):
        for feature, row in drift_df.iterrows():
            value = _finite(row.get("psi"))
            if value is None or below(value, th["psi_warning"]):
                continue
            severe = reaches(value, th["psi_alert"])
            out.append({
                "type": "drift", "feature": str(feature), "metric": "psi", "value": value,
                "severity": LEVEL_ALERT if severe else LEVEL_WARNING,
                "threshold": th["psi_alert"] if severe else th["psi_warning"],
                "message": f"{feature} PSI {value:.3f} ≥ {th['psi_alert'] if severe else th['psi_warning']}",
            })
    pending: dict[tuple[str, str], dict[str, Any]] = {}
    for check in performance_rule_checks(trend, th):
        t, metric = check["time"], check["metric"]
        if check["status"] != CHECK_EVALUATED:
            # 평가하지 못한 규칙 — 시점 · 지표마다 한 건, 걸린 규칙 이름과 **규칙별 사유**를 모은다(#361 P3 — 같은
            # 시점 · 지표의 하한은 「값 결손」, 하락은 「기준 시점 기준일 오류」처럼 사유가 다를 수 있다).
            alert = pending.get((t, metric))
            if alert is None:
                alert = pending[(t, metric)] = {
                    "type": "performance_not_evaluable", "time": t, "metric": metric,
                    "reference_time": check["reference_time"], "severity": LEVEL_NA, "rules": [],
                    "rule_reasons": [], "cause": None, "message": None}
                out.append(alert)
            alert["rules"].append(check["rule"])
            alert["rule_reasons"].append({"rule": check["rule"], "cause": check["cause"], "reason": check["reason"]})
            if check["reference_time"] is not None:
                alert["reference_time"] = check["reference_time"]
        elif check["fired"] and check["rule"] == "roc_auc_floor":
            out.append({"type": "performance_floor", "time": t, "metric": metric, "value": check["value"],
                        "threshold": check["threshold"], "severity": LEVEL_ALERT,
                        "message": f"{t} roc_auc {check['value']:.3f} < 하한 {check['threshold']}"})
        elif check["fired"]:
            out.append({
                "type": "performance", "time": t, "metric": metric, "value": check["value"],
                "reference_time": check["reference_time"], "reference_value": check["reference_value"],
                "change": check["change"], "threshold": check["threshold"], "severity": LEVEL_ALERT,
                "message": f"{metric} {check['reference_value']:.3f} → {check['value']:.3f} (기준 {check['threshold']})",
            })
    for (t, metric), alert in pending.items():
        _settle_not_evaluable(alert, t, metric)
    return out


def _settle_not_evaluable(alert: dict[str, Any], t: str, metric: str) -> None:
    """묶인 규칙들의 사유로 경보의 ``cause`` · ``message`` 를 정한다 — 하나로 같으면 그 값, 다르면 규칙마다 적는다.

    ``cause`` 는 규칙들의 사유가 모두 같으면 그 사유(``invalid_time`` · ``missing_metric``), 다르면 ``mixed`` 다 — 첫 규칙의
    사유만 대표로 남기지 않는다. 규칙별 정확한 사유는 언제나 ``rule_reasons`` 에 있다.
    """
    reasons = alert["rule_reasons"]
    causes = {r["cause"] for r in reasons}
    alert["cause"] = next(iter(causes)) if len(causes) == 1 else CAUSE_MIXED
    texts = {r["reason"] for r in reasons}
    if len(texts) == 1:
        alert["message"] = f"{t} {metric} 비교 불가 — {reasons[0]['reason']}"
    else:
        alert["message"] = f"{t} {metric} 비교 불가 — " + " · ".join(f"{r['rule']}: {r['reason']}" for r in reasons)


def drift_to_records(drift_df: pd.DataFrame) -> dict[str, dict[str, Any]]:
    """MON-004 ``features`` 꼴(``{feature: {...}}``). NaN 은 ``None``."""
    out: dict[str, dict[str, Any]] = {}
    for feature, row in drift_df.iterrows():
        out[str(feature)] = {k: (None if isinstance(v, float) and math.isnan(v) else v)
                             for k, v in row.to_dict().items()}
    return out
