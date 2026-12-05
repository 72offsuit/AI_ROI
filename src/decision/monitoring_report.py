"""모니터링 보고서 CLI — 끝난 실행의 기록으로 ``monitoring_report.json`` 을 만든다 (#222 · SRS MON-001~004).

    python -m src.decision.monitoring_report \\
        --results <results/sprint-v0/RUN_ID> --feature-store <data/processed/RUN_ID> \\
        --out <…/monitoring_report.json> [--observe-feature-store <다른 실행의 data/processed/RUN_ID>] \\
        [--observe-results <다른 실행의 results/sprint-v0/RUN_ID>]

기준 시점 · 임계 · 경보 규칙은 ``docs/decisions/DR-222-monitoring-report.md`` 가 결과 전에 고정했다.

읽는 것 — 결과 폴더의 ``churn_eval.json`` · ``run_meta.json``, Feature Store 의 ``features_<기준일>`` 과
``observed_tiers_<기준일>``(명부 고객 목록으로만). **읽지 않는 것** — 라벨 표 · 이벤트 원본 · 모델 파일 ·
숨김 영역. 모델을 다시 학습하거나 평가하지 않는다: 성능 추이는 실행 루프가 이미 기록한 값(시간 순서 검증 ·
시간 홀드아웃)을 옮기고, Precision · Recall 만 기록된 혼동행렬에서 계산한다.

  - 드리프트(MON-001) — 「학습 기준일 → 그 모델을 쓴 다음 기준일」 쌍(``t_prior → t1`` · ``t1 → t2``)마다
    명부 고객(Eligible)의 Feature PSI. 최상위 ``features`` · ``threshold_exceeded`` 는 가장 최근 쌍이다.
  - 성능 추이(MON-002) — t1(시간 순서 검증) · t2(시간 홀드아웃) 두 시점.
  - 경보(MON-003) — PSI 주의/경보, 첫 시점 대비 성능 하락, ROC-AUC 하한(SRS ML-004 의 0.78).
  - ``--observe-feature-store`` — 다른 세계(예: Final Holdout)의 Feature 분포만 비교하는 **관찰**이다.
    라벨을 쓰지 않고, 최상위 ``alerts`` 에 넣지 않으며, 어떤 선택에도 쓰지 않는다(HOLD-002).
  - ``--observe-results`` — 다른 실행이 **이미 기록한** 이탈 모델 성능(``churn_eval.fitted_evaluation``)을 그대로
    옮기는 **관찰**이다(재평가 아님). ``performance_over_time`` · ``alerts`` 에 넣지 않는다 — 경보 규칙 대상이 아니다.

입력을 믿는 근거(#361 리뷰):
  - Feature Store 의 표는 **그 실행이 남긴 지문**(``run_meta.persistence.features.tables`` 의 SHA-256 · 행 수 · 저장
    상태)과 같아야 쓴다. 지문이 다르면 멈추고, 실행 기록에 저장 기록이나 기준일이 없는 표는 쓰지 않는다(그 기간은
    ``not_run``). 폴더 이름과 Store 안의 정합성만으로는 같은 실행이라고 보지 않는다.
  - 기록된 성능 값은 있는 칸을 전부 검증한다 — 수가 아니거나 범위 밖이거나 표본 수가 서로 다르면 멈춘다. 비어 있는
    칸은 ``missing`` 에 적고 그 시점을 ``partial`` 로 둔다.
  - ``--out`` 이 읽은 기록(입력 JSON · manifest)과 같은 파일이면 쓰기 전에 거부한다. 이미 있는 파일은 이 CLI 가 쓴
    보고서일 때만 다시 쓴다.

  - 기준일은 한 함수(``checked_time``)로 검증한다 — Feature 표 대조 · 성능 시점 · 관찰 비교가 함께 쓴다. 기록이
    없거나 읽을 수 없는 기준일(``None`` · ``NaT`` · 빈 문자열 · 해석 불가)은 「없는 것」으로 본다: 그 기준일의 표는
    쓰지 않고 그 시점의 성능 행은 집계와 경보에서 뺀다(사유를 남긴다). 읽을 수 있는데 서로 다르면 멈춘다.

상태는 층으로 나눈다 — ``drift_status``(가장 최근 기간) · ``drift_aggregate_status``(두 기간) ·
``performance_over_time_status``(MON-002 필수 지표의 충족) · ``alert_rule_evaluation``(MON-003 규칙을 평가했는지),
그리고 이들과 모집단 대조를 합친 최상위 ``status``. 하나라도 비면 ``ok`` 가 아니다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import tempfile
from pathlib import Path
from typing import Any, Mapping

from src.measurement.contracts import kst_now

SPRINT = "sprint-v0"
DECISION = "docs/decisions/DR-222-monitoring-report.md"
#: SRS ML-004 의 과제 기준 — 어느 시점이든 이 값 미만이면 경보(DR-222).
ROC_AUC_FLOOR = 0.78
ORIGINS = ("t_prior", "t1", "t2")
#: (기준, 현재) — 앞 기준일에 학습한 모델을 뒤 기준일에 쓴다.
PERIODS = (("t_prior", "t1"), ("t1", "t2"))
STATUS_OK, STATUS_PARTIAL, STATUS_NOT_RUN = "ok", "partial", "not_run"
#: MON-002 가 시점마다 요구하는 것 — 하나라도 비면 그 시점은 ``partial`` 이다(분모 0 으로 정의되지 않는 값은 제외).
REQUIRED_PERFORMANCE_FIELDS = ("time", "roc_auc", "precision", "recall")
#: MON-002 필수는 아니지만 MON-003 경보 규칙(PR-AUC 하락 · Brier 상승)이 쓰는 지표.
ALERT_RULE_FIELDS = ("pr_auc", "brier")
LINKAGE_BASIS = "run_meta.persistence.features.tables 의 status · file_sha256 · rows"

NOTES = (
    "성능 추이는 개발 세계 실행의 두 시점뿐이다 — 추세가 아니라 두 시점 비교다.",
    "두 시점은 같은 절차(모델 종류 · 하이퍼파라미터)를 각 기준일에 다시 학습한 것이다 — 한 번 학습한 모델의 열화가 아니다.",
    "첫 시점(t1)은 모델을 고른 데이터라 낙관적일 수 있다(DR-303) — 하락의 일부는 그 되돌림일 수 있다.",
    "PSI 임계(0.10 · 0.25)는 관례이고 성능 하락 기준(0.05 · 0.02)은 근거 문헌이 없다(DR-222).",
    "t1 → t2 드리프트에는 t1 탐색 RCT 처치 효과가 섞인다. 누적형 Feature(tenure_days 등)는 시점 차이만으로 움직인다.",
    "KS 는 싣기만 한다 — 표본이 커서 작은 이동도 p ≈ 0 이라 경보에 쓰지 않는다.",
    "임계 비교는 소수 9자리로 반올림한 값으로 한다(부동소수점 오차로 경계 값이 빠지지 않게).",
    "가상 고객의 결과다.",
)


def _stop(message: str) -> "SystemExit":
    return SystemExit(f"monitoring_report: {message}")


def _number(value: Any, where: str, *, integer: bool = False, low: float | None = None,
            high: float | None = None) -> float | int | None:
    """기록된 수. 없으면(None) None — **결손**이다. 수가 아니거나 유한하지 않거나 범위 밖이면 멈춘다 — **잘못된 값**이다.

    깨진 기록을 값으로 옮기지 않는다. 결손과 잘못된 값을 섞지 않는다.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _stop(f"{where} 가 수가 아니다({value!r}) — 기록을 확인한다")
    if isinstance(value, float) and not math.isfinite(value):
        raise _stop(f"{where} 가 유한하지 않다({value!r})")
    if integer:
        if isinstance(value, float) and not value.is_integer():
            raise _stop(f"{where} 가 정수가 아니다({value!r})")
        value = int(value)
    else:
        value = float(value)
    if (low is not None and value < low) or (high is not None and value > high):
        bounds = f"{'' if low is None else low} ~ {'' if high is None else high}".strip()
        raise _stop(f"{where} 가 범위({bounds}) 밖이다({value!r}) — 기록을 확인한다")
    return value


def _jsonable(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        try:
            value = value.item()
        except (AttributeError, ValueError):
            pass
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def checked_time(value: Any) -> tuple[Any, str | None]:
    """기준일 검증의 **한 곳** → (정규화한 시각 또는 None, 문제 또는 None).

    Feature 표 대조 · 성능 시점 · 관찰 비교가 모두 이 함수를 쓴다(#361 2차 리뷰 — 성능 시점만 ``None`` 여부만 봤다).
    쓸 수 있는 기준일은 **ISO 8601 문자열뿐**이다(#361 3차 리뷰). 프로젝트 ISO 파서(``measurement.timeparse.
    parse_datetime`` — ``datetime.fromisoformat`` + 끝의 ``Z``)를 먼저 통과해야 하고, 그 뒤에 기존 시간대 정규화
    (``to_index_time`` — 시간대 없는 값은 KST)를 한다. 그래서 상대 시각(``"now"`` · ``"today"``) · 로캘 날짜
    (``"12/21/2025"``) · ``"NaT"`` · 빈 문자열 · 문자열이 아닌 값은 쓰지 않는다. 같은 순간의 다른 오프셋은 같은
    시각이다.
    """
    import pandas as pd

    from src.decision.features.sprint_table import to_index_time
    from src.measurement.timeparse import parse_datetime

    if value is None:
        return None, "기록이 없다"
    if not isinstance(value, str) or not value.strip():
        return None, f"읽을 수 없다({value!r})"
    try:
        parsed = parse_datetime(value)
    except ValueError:
        return None, f"ISO 8601 시각이 아니다({value!r}) — 상대 시각 · 로캘 날짜는 받지 않는다"
    try:
        stamp = to_index_time(parsed)
    except (TypeError, ValueError) as error:
        return None, f"읽을 수 없다({value!r} — {error})"
    if pd.isna(stamp):
        return None, f"읽을 수 없다({value!r})"
    return stamp, None


def _same_time(a: Any, b: Any) -> bool:
    """둘 다 읽을 수 있고 같은 순간인가. 하나라도 읽을 수 없으면 같다고 보지 않는다."""
    (first, first_problem), (second, second_problem) = checked_time(a), checked_time(b)
    return first_problem is None and second_problem is None and first == second


def _time_problem(reference: Any, current: Any, *, require_order: bool) -> str | None:
    """두 기준일을 비교할 수 없는 이유. 없으면 None."""
    (ref, ref_problem), (cur, cur_problem) = checked_time(reference), checked_time(current)
    problems = [f"{side} 기준일 — {problem}" for side, problem in (("기준", ref_problem), ("현재", cur_problem)) if problem]
    if problems:
        return "기준일 기록이 없거나 읽을 수 없다(" + " · ".join(problems) + ")"
    if require_order and not ref < cur:
        return f"기준일 순서가 기준 < 현재가 아니다({reference} · {current})"
    return None


def _aggregate(statuses: list[str]) -> str:
    if statuses and all(s == STATUS_OK for s in statuses):
        return STATUS_OK
    if not statuses or all(s == STATUS_NOT_RUN for s in statuses):
        return STATUS_NOT_RUN
    return STATUS_PARTIAL


# ── 성능 추이 (MON-002) ─────────────────────────────────────────────────────────────

def _performance_row(label: str, time: Any, train_time: Any, scheme: str, model: str,
                     block: Any, n_key: str, source: str, population: str | None,
                     missing_reason: str | None, time_source: str) -> dict[str, Any]:
    """한 시점의 기록 → 한 행. 기록된 칸은 **있는 대로 전부** 검증한다(한 칸이 비었다고 다른 칸의 검사를 건너뛰지 않는다)."""
    row: dict[str, Any] = {
        "time": time, "label": label, "scheme": scheme, "model": model, "train_index_time": train_time,
        "source": source, "population": population,
        "n": None, "n_pos": None, "prevalence": None, "roc_auc": None, "pr_auc": None, "brier": None,
        "threshold": None, "precision": None, "recall": None,
        "status": STATUS_OK, "reason": None, "missing": [], "invalid": [], "undefined": [],
        "missing_for_alert_rules": [],
    }
    reasons: list[str] = []
    _, time_problem = checked_time(time)
    if time is None:
        reasons.append(f"{time_source} 에 이 시점의 기준일 기록이 없다")
    elif time_problem:
        # 값은 있는데 기준일로 쓸 수 없다 — 결손(missing)과 구분해 적는다. 이 시점은 집계 · 경보에서 뺀다.
        row["invalid"] = ["time"]
        reasons.append(f"{time_source} 의 기준일을 {time_problem} — 이 시점을 집계와 경보에서 뺀다")
    if block is not None and not isinstance(block, Mapping):
        raise _stop(f"{source} 가 객체가 아니다({type(block).__name__})")
    if block is None:
        row.update(status=STATUS_NOT_RUN,
                   missing=list(REQUIRED_PERFORMANCE_FIELDS[1:]) + (["time"] if time is None else []),
                   missing_for_alert_rules=list(ALERT_RULE_FIELDS),
                   reason=" · ".join([missing_reason or f"{source} 기록이 없다", *reasons]))
        return row

    for key in ("roc_auc", "pr_auc", "brier"):
        row[key] = _number(block.get(key), f"{source}.{key}", low=0.0, high=1.0)
    counts: dict[str, int | None] = {f"{source}.{n_key}": _number(block.get(n_key), f"{source}.{n_key}", integer=True, low=1)}
    report = block.get("report")
    if report is not None and not isinstance(report, Mapping):
        raise _stop(f"{source}.report 가 객체가 아니다({type(report).__name__})")
    if isinstance(report, Mapping):
        counts[f"{source}.report.n"] = _number(report.get("n"), f"{source}.report.n", integer=True, low=1)
        positives = _number(report.get("positives"), f"{source}.report.positives", integer=True, low=0)
        probability = report.get("threshold_unit") in (None, "probability")
        row["threshold"] = _number(report.get("threshold"), f"{source}.report.threshold",
                                   low=0.0 if probability else None, high=1.0 if probability else None)
        cm = report.get("confusion_matrix")
        if cm is not None and not isinstance(cm, Mapping):
            raise _stop(f"{source}.report.confusion_matrix 가 객체가 아니다({type(cm).__name__})")
        if isinstance(cm, Mapping):
            tp, fp, fn, tn = (_number(cm.get(k), f"{source}.report.confusion_matrix.{k}", integer=True, low=0)
                              for k in ("tp", "fp", "fn", "tn"))
            if None in (tp, fp, fn, tn):
                raise _stop(f"{source}.report.confusion_matrix 에 빈 칸이 있다")
            if tp + fp + fn + tn < 1:
                raise _stop(f"{source}.report.confusion_matrix 의 합이 0 이다")
            counts[f"{source}.report.confusion_matrix 합"] = tp + fp + fn + tn
            if positives is not None and positives != tp + fn:
                raise _stop(f"{source}: 혼동행렬의 양성 {tp + fn} 이 기록된 양성 수 {positives} 와 다르다")
            # 예측 양성 · 실제 양성이 0 이면 정의되지 않는다 — 0 으로 채우지 않고 「미정」으로 적는다.
            row.update(n_pos=tp + fn, precision=tp / (tp + fp) if (tp + fp) else None,
                       recall=tp / (tp + fn) if (tp + fn) else None)
            row["undefined"] = [name for name, denominator in (("precision", tp + fp), ("recall", tp + fn))
                                if denominator == 0]
        elif positives is not None:
            row["n_pos"] = positives
    known = {where: value for where, value in counts.items() if value is not None}
    if len(set(known.values())) > 1:
        raise _stop(f"{source}: 표본 수 기록이 서로 다르다 — {known}")
    row["n"] = next(iter(known.values()), None)
    if row["n"] is not None and row["n_pos"] is not None:
        if row["n_pos"] > row["n"]:
            raise _stop(f"{source}: 양성 수 {row['n_pos']} 이 표본 수 {row['n']} 보다 많다")
        row["prevalence"] = row["n_pos"] / row["n"]

    row["missing"] = [key for key in REQUIRED_PERFORMANCE_FIELDS if row[key] is None and key not in row["undefined"]]
    row["missing_for_alert_rules"] = [key for key in ALERT_RULE_FIELDS if row[key] is None]
    if row["roc_auc"] is None:
        row["status"] = STATUS_NOT_RUN
        reasons.insert(0, missing_reason or f"{source}.roc_auc 기록이 없다")
    elif row["missing"] or row["invalid"]:
        row["status"] = STATUS_PARTIAL
        absent = [key for key in row["missing"] if key != "time"]
        if absent:
            reasons.append(f"MON-002 필수 근거가 비었다({' · '.join(absent)}) — "
                           + ("혼동행렬 기록이 없다" if set(absent) <= {"precision", "recall"} else "기록 없음"))
    if row["roc_auc"] is not None and row["missing_for_alert_rules"]:
        # MON-002 필수 지표는 아니다 — 행의 상태는 그대로 두고, 그 규칙을 평가하지 못한다는 사실만 적는다.
        reasons.append(f"경보 규칙이 쓰는 지표가 비었다({' · '.join(row['missing_for_alert_rules'])}) — "
                       "그 규칙은 평가하지 못한다(alert_rule_evaluation)")
    if row["undefined"]:
        reasons.append(f"정의되지 않는 값({' · '.join(row['undefined'])} — 분모 0)")
    row["reason"] = " · ".join(reasons) or None
    return row


def performance_rows(churn_eval: Mapping[str, Any], run_meta: Mapping[str, Any]) -> list[dict[str, Any]]:
    """기록된 두 시점(t1 시간 순서 검증 · t2 시간 홀드아웃)의 성능. 다시 계산하지 않는다."""
    timeline = run_meta.get("timeline") or {}
    prior = churn_eval.get("prior_origin") or {}
    best = churn_eval.get("best_proposed")
    entry = next((m for m in churn_eval.get("models") or [] if isinstance(m, Mapping) and m.get("name") == best), None)
    stages = churn_eval.get("stages") or {}
    validation = entry.get("temporal_validation") if isinstance(entry, Mapping) else None
    holdout = churn_eval.get("temporal_holdout")
    if isinstance(holdout, Mapping) and holdout.get("name") not in (None, best):
        raise _stop(f"temporal_holdout 의 모델({holdout.get('name')!r})이 고른 모델({best!r})과 다르다")
    holdout_stage = stages.get("churn_temporal_holdout") or {}
    rows = [
        _performance_row(
            "t1", timeline.get("t1"), prior.get("index_time"), "temporal_validation", str(best), validation,
            "n_valid", f"churn_eval.models[{best}].temporal_validation",
            "t1 탐색 RCT T0 군 — 앞 기준일(t_prior) 학습 모델로 평가(시간 순서 검증)",
            f"시간 순서 검증 기록이 없다(선택 근거 {churn_eval.get('selection_basis')!r})", "run_meta.timeline.t1"),
        _performance_row(
            "t2", timeline.get("t2"), timeline.get("t1"), "temporal_holdout", str(best), holdout,
            "n_test", "churn_eval.temporal_holdout",
            holdout.get("population") if isinstance(holdout, Mapping) else None,
            f"시간 홀드아웃 기록이 없다({holdout_stage.get('status', STATUS_NOT_RUN)} — "
            f"{holdout_stage.get('reason') or '단계 기록 없음'})", "run_meta.timeline.t2"),
    ]
    (first, first_problem), (second, second_problem) = checked_time(rows[0]["time"]), checked_time(rows[1]["time"])
    if first_problem is None and second_problem is None and not first < second:
        # 두 기준일을 읽을 수는 있는데 순서가 틀렸다 — 뒤 시점을 추이에서 뺀다.
        later = rows[1]
        later["invalid"] = ["time"]
        if later["status"] == STATUS_OK:
            later["status"] = STATUS_PARTIAL
        later["reason"] = " · ".join(filter(None, [
            later["reason"], f"기준일 순서가 t1 < t2 가 아니다({rows[0]['time']} · {later['time']}) — "
                             "이 시점을 집계와 경보에서 뺀다"]))
    return rows


def _evaluable(row: Mapping[str, Any]) -> bool:
    """MON-002 의 성능 시점 — ROC-AUC 가 기록돼 있고 기준일을 쓸 수 있다(``checked_time``). 시점 집계에 쓴다."""
    return row["roc_auc"] is not None and _row_time_problem(row) is None


def _row_time_problem(row: Mapping[str, Any]) -> str | None:
    """그 성능 행의 기준일을 쓸 수 없는 이유 — 기록 없음 · ISO 8601 아님 · 순서 오류. 쓸 수 있으면 None."""
    _, problem = checked_time(row["time"])
    if problem:
        return problem
    if "time" in row["invalid"]:
        return "기준일 순서가 t1 < t2 가 아니다"
    return None


def _trend_frame(rows: list[dict[str, Any]]):
    """MON-003 규칙 평가의 입력 — 시점마다 기준일 문제(``time_problem``)와 지표 값.

    ROC-AUC 가 없다고 그 시점의 다른 지표를 비우지 않는다(#361 3차 리뷰): 규칙마다 「유효한 기준일 + 그 규칙이
    읽는 지표」로 평가한다(``monitoring.performance_rule_checks``). 기준일을 쓸 수 없는 시점은 값을 싣지 않고
    ``time_problem`` 으로 그 이유를 넘긴다 — 지표 결손과 다른 사유로 남는다.
    """
    import pandas as pd

    records = []
    for r in rows:
        problem = _row_time_problem(r)
        records.append({"time": f"{r['label']} {r['time']}", "time_problem": problem,
                        **{k: (None if problem else r[k]) for k in ("roc_auc", "pr_auc", "brier")}})
    return pd.DataFrame(records).set_index("time")


# ── 드리프트 (MON-001) ─────────────────────────────────────────────────────────────

def drift_period(X_ref, X_cur, roster_ref, roster_cur, *, name: str, reference_time: Any, current_time: Any,
                 thresholds: Mapping[str, float], scope: str = "monitoring", require_order: bool = True,
                 missing_reasons: Mapping[str, str] | None = None) -> dict[str, Any]:
    """한 기간의 Feature PSI. 모집단은 두 기준일의 명부 고객이다.

    ``not_run`` — 표 · 명부 · 기준일이 없다, 기준일 순서가 틀렸다, 모집단이 비었다, 비교할 열이 없다.
    ``partial`` — 계산은 했지만 명부 고객 일부가 Feature 표에 없다, 한쪽에만 있는 열이 있다, 계산 불가 Feature 가 있다.
    """
    from src.decision.features.sprint_table import observation_columns
    from src.decision.monitoring import (LEVEL_ALERT, LEVEL_NA, LEVEL_WARNING, alerts, drift_to_records,
                                         feature_drift)

    out: dict[str, Any] = {
        "period": name, "scope": scope, "reference_time": reference_time, "current_time": current_time,
        "status": STATUS_OK, "reason": None, "population": "명부 고객(Eligible) — observed_tiers_<기준일> 표의 고객",
        "n_reference": None, "n_current": None, "n_reference_roster": None, "n_current_roster": None,
        "n_reference_roster_missing": None, "n_current_roster_missing": None,
        "n_features": 0, "columns_only_on_one_side": [], "features_not_evaluable": [],
        "features_without_reference_values": [], "level_counts": {}, "max_psi": None,
        "max_psi_feature": None, "threshold_exceeded": [], "features": {}, "alerts": [],
    }

    def not_run(reason: str) -> dict[str, Any]:
        out.update(status=STATUS_NOT_RUN, reason=reason)
        return out

    sides = (("기준 Feature", X_ref), ("현재 Feature", X_cur), ("기준 명부", roster_ref), ("현재 명부", roster_cur))
    missing = [side for side, value in sides if value is None]
    if missing:
        detail = [f"{side}: {(missing_reasons or {}).get(side)}" for side in missing if (missing_reasons or {}).get(side)]
        return not_run(f"{' · '.join(missing)} 표가 없다 — 전체 고객으로 바꿔 재지 않는다"
                       + (f"({'; '.join(detail)})" if detail else ""))
    problem = _time_problem(reference_time, current_time, require_order=require_order)
    if problem:
        return not_run(problem)
    ref = X_ref.loc[X_ref.index.intersection(roster_ref)]
    cur = X_cur.loc[X_cur.index.intersection(roster_cur)]
    out.update(n_reference=int(len(ref)), n_current=int(len(cur)),
               n_reference_roster=int(len(roster_ref)), n_current_roster=int(len(roster_cur)),
               n_reference_roster_missing=int(len(roster_ref) - len(ref)),
               n_current_roster_missing=int(len(roster_cur) - len(cur)))
    if len(ref) == 0 or len(cur) == 0:
        return not_run("기준 또는 현재 모집단이 비었다(명부 고객이 Feature 표에 없다)")
    columns = [c for c in observation_columns(ref) if c in cur.columns]
    only_one_side = sorted(set(observation_columns(ref)) ^ set(observation_columns(cur)))
    out["columns_only_on_one_side"] = only_one_side
    if not columns:
        return not_run("비교할 Feature 열이 없다(두 표의 공통 열 0개) — 경보 없음이 정상이라는 뜻이 아니다")

    drift = feature_drift(ref[columns], cur[columns], warning=thresholds["psi_warning"], alert=thresholds["psi_alert"])
    records = drift_to_records(drift)
    finite = {f: r["psi"] for f, r in records.items() if r.get("psi") is not None}
    top = max(finite, key=finite.get) if finite else None
    not_evaluable = [f for f, level in drift["level"].items() if level == LEVEL_NA]
    period_alerts = alerts(drift, None, thresholds)
    # 계산 불가 Feature 는 「경보 없음」으로 읽히지 않게 따로 남긴다.
    period_alerts += [{"type": "drift_not_evaluable", "feature": f, "metric": "psi", "severity": LEVEL_NA,
                       "message": f"{f} PSI 계산 불가 — {records[f].get('reason')}"} for f in not_evaluable]
    for alert in period_alerts:
        alert.update(period=name, scope=scope, reference_time=reference_time, current_time=current_time)

    caveats = []
    if out["n_reference_roster_missing"] or out["n_current_roster_missing"]:
        caveats.append(f"명부 고객 일부가 Feature 표에 없다(기준 {out['n_reference_roster_missing']}명 · "
                       f"현재 {out['n_current_roster_missing']}명) — 있는 고객만으로 쟀다")
    if only_one_side:
        caveats.append(f"한쪽 표에만 있는 열 {len(only_one_side)}개는 재지 못했다")
    if not_evaluable:
        caveats.append(f"계산 불가 Feature {len(not_evaluable)}개")
    out.update(
        status=STATUS_PARTIAL if caveats else STATUS_OK, reason=" · ".join(caveats) or None,
        n_features=len(columns), features_not_evaluable=not_evaluable,
        features_without_reference_values=[f for f, r in records.items() if r.get("note")],
        level_counts={str(k): int(v) for k, v in drift["level"].value_counts().items()},
        max_psi=finite.get(top) if top else None, max_psi_feature=top,
        threshold_exceeded=[f for f, level in drift["level"].items() if level in (LEVEL_WARNING, LEVEL_ALERT)],
        features=records, alerts=period_alerts,
    )
    return out


#: 다른 실행의 기록에서 옮기는 칸 — 이름 그대로.
RECORDED_TEXT_FIELDS = ("name", "scheme", "model_source")
RECORDED_NUMBER_FIELDS = ("n", "pos_rate", "roc_auc", "pr_auc", "brier", "f1")
RECORDED_USE = ("관찰 — 선택에 쓰지 않음(HOLD-002). performance_over_time · alerts 에 넣지 않는다(경보 규칙 대상이 아니다). "
                "그 실행이 기록한 값을 옮김 — 재평가 아님, 라벨 · 예측 파일 미사용")


def recorded_performance_observation(observed: Mapping[str, Any], *, run_id: Any, model: Any,
                                     folder_name: str | None = None) -> dict[str, Any]:
    """다른 실행의 ``churn_eval.fitted_evaluation`` 기록을 관찰 칸으로 옮긴다. 다시 계산하지 않는다.

    싣지 않는 경우(사유를 적는다) — 기록이 없거나 ``status`` 가 ok 가 아니다 · 값이 수가 아니거나 유한하지 않다 ·
    그 실행이 불러온 모델의 학습 실행(``trained_run``)이나 모델 이름이 이 실행과 다르다 · 폴더 이름과 run_id 가 다르다.
    """
    block: dict[str, Any] = {
        "observation_only": True, "use": RECORDED_USE, "source": "churn_eval.fitted_evaluation",
        "status": STATUS_OK, "reason": None,
        "observed_run_id": observed.get("run_id"), "trained_run": observed.get("trained_run"),
        "recorded_at": observed.get("generated_at"),
        "population": observed.get("population") if isinstance(observed.get("population"), str) else None,
        "label": observed.get("label") if isinstance(observed.get("label"), str) else None,
    }

    def withheld(reason: str) -> dict[str, Any]:
        block.update(status=STATUS_NOT_RUN, reason=reason)
        return block

    recorded = observed.get("fitted_evaluation")
    if not isinstance(recorded, Mapping):
        return withheld("fitted_evaluation 기록이 없다")
    if recorded.get("status") != STATUS_OK:
        return withheld(f"fitted_evaluation.status 가 ok 가 아니다({recorded.get('status')!r} — {recorded.get('reason')!r})")
    if folder_name is not None and observed.get("run_id") != folder_name:
        return withheld(f"결과 폴더 이름({folder_name!r})과 기록의 run_id({observed.get('run_id')!r})가 다르다")
    if observed.get("trained_run") != run_id:
        return withheld(f"그 실행이 불러온 모델의 학습 실행({observed.get('trained_run')!r})이 이 실행({run_id!r})이 아니다")
    if recorded.get("name") != model:
        return withheld(f"기록의 모델({recorded.get('name')!r})이 이 실행이 고른 모델({model!r})과 다르다")
    values: dict[str, Any] = {}
    for key in RECORDED_TEXT_FIELDS:
        if not isinstance(recorded.get(key), str):
            return withheld(f"fitted_evaluation.{key} 가 문자열이 아니다({recorded.get(key)!r})")
        values[key] = recorded[key]
    for key in RECORDED_NUMBER_FIELDS:
        value = recorded.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return withheld(f"fitted_evaluation.{key} 가 유한한 수가 아니다({value!r}) — 싣지 않는다")
        values[key] = value
    if not isinstance(values["n"], int) or values["n"] <= 0:
        return withheld(f"fitted_evaluation.n 이 양의 정수가 아니다({values['n']!r})")
    for key in ("pos_rate", "roc_auc", "pr_auc", "brier", "f1"):
        if not 0.0 <= values[key] <= 1.0:
            return withheld(f"fitted_evaluation.{key} 가 범위(0 ~ 1) 밖이다({values[key]!r}) — 싣지 않는다")
    block.update(values)
    return block


def _summary(period: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in period.items() if k not in ("features", "alerts")}


# ── 보고서 ─────────────────────────────────────────────────────────────────────

def build_report(churn_eval: Mapping[str, Any], run_meta: Mapping[str, Any],
                 tables: Mapping[str, Any], *, table_times: Mapping[str, Any] | None = None,
                 observe: Mapping[str, Any] | None = None, inputs: Mapping[str, Any] | None = None,
                 generated_at: str | None = None,
                 observed_performance: Mapping[str, Any] | None = None,
                 unavailable: Mapping[str, str] | None = None) -> dict[str, Any]:
    """읽어 온 기록 → MON-004 구조. ``tables`` 는 ``features_<기준일>`` · ``observed_tiers_<기준일>`` 표(없으면 None).

    ``unavailable`` 은 쓰지 않은 표의 사유(표 이름 → 사유)다 — 그 표가 걸린 기간의 ``not_run`` 사유에 싣는다.
    """
    from src.decision.monitoring import (CHECK_EVALUATED, DEFAULT_THRESHOLDS, LEVEL_NA, alerts,
                                         performance_rule_checks)

    thresholds = {**DEFAULT_THRESHOLDS, "roc_auc_floor": ROC_AUC_FLOOR}
    times = dict(table_times or {})
    why = dict(unavailable or {})

    def roster(origin: str):
        frame = tables.get(f"observed_tiers_{origin}")
        return None if frame is None else frame.index

    def reasons(a: str, b: str) -> dict[str, str]:
        named = {"기준 Feature": f"features_{a}", "현재 Feature": f"features_{b}",
                 "기준 명부": f"observed_tiers_{a}", "현재 명부": f"observed_tiers_{b}"}
        return {side: why[table] for side, table in named.items() if table in why}

    periods = [drift_period(tables.get(f"features_{a}"), tables.get(f"features_{b}"), roster(a), roster(b),
                            name=f"{a} → {b}", reference_time=times.get(a), current_time=times.get(b),
                            thresholds=thresholds, missing_reasons=reasons(a, b)) for a, b in PERIODS]
    latest = periods[-1]
    drift_aggregate = _aggregate([p["status"] for p in periods])

    rows = performance_rows(churn_eval, run_meta)
    evaluable = [r for r in rows if _evaluable(r)]
    trend = _trend_frame(rows)
    performance_alerts = alerts(None, trend, thresholds)
    # MON-003 — 규칙을 평가했는지는 MON-002 필수 지표의 충족과 따로 본다(같은 규칙 구현에서 나온 목록).
    rule_checks = performance_rule_checks(trend, thresholds)
    skipped = [c for c in rule_checks if c["status"] != CHECK_EVALUATED]
    drift_rules = [{"period": p["period"], "status": p["status"],
                    "n_features_evaluated": p["n_features"] - len(p["features_not_evaluable"]),
                    "n_features_not_evaluable": len(p["features_not_evaluable"])} for p in periods]
    rules_evaluated = sum(c["status"] == CHECK_EVALUATED for c in rule_checks) + sum(
        d["n_features_evaluated"] for d in drift_rules)
    if not skipped and len(evaluable) >= 2 and all(d["status"] == STATUS_OK for d in drift_rules):
        rule_status = STATUS_OK
    else:
        rule_status = STATUS_PARTIAL if rules_evaluated else STATUS_NOT_RUN
    if len(evaluable) < 2:
        performance_alerts.append({
            "type": "performance_trend_insufficient", "severity": LEVEL_NA, "metric": "roc_auc",
            "n_points": len(evaluable),
            "message": f"성능을 비교할 시점이 {len(evaluable)}개뿐이다 — 경보 없음이 정상이라는 뜻이 아니다"})
    if all(r["status"] == STATUS_OK for r in rows):
        performance_status = STATUS_OK
    else:
        performance_status = STATUS_PARTIAL if evaluable else STATUS_NOT_RUN

    eligibility = (churn_eval.get("prior_origin") or {}).get("eligibility") or {}
    population_check: dict[str, Any] = {}
    for origin in ORIGINS:
        features, ids = tables.get(f"features_{origin}"), roster(origin)
        both = features is not None and ids is not None
        in_features = int(len(features.index.intersection(ids))) if both else None
        population_check[origin] = {
            "index_time": times.get(origin),
            "n_feature_rows": None if features is None else int(len(features)),
            "n_roster": None if ids is None else int(len(ids)),
            "n_roster_in_features": in_features,
            "n_roster_missing_from_features": int(len(ids)) - in_features if both else None,
        }
    recorded = eligibility.get("n_eligible")
    matches = (None if recorded is None or population_check["t_prior"]["n_roster"] is None
               else recorded == population_check["t_prior"]["n_roster"])
    population_check["t_prior"].update(churn_eval_n_eligible=recorded, matches_churn_eval=matches)
    population_check["status"] = "mismatch" if matches is False else ("unverified" if matches is None else STATUS_OK)

    parts = [drift_aggregate, performance_status, rule_status, STATUS_PARTIAL if matches is False else STATUS_OK]
    if drift_aggregate == STATUS_NOT_RUN and performance_status == STATUS_NOT_RUN:
        status = STATUS_NOT_RUN
    else:
        status = STATUS_OK if all(p == STATUS_OK for p in parts) else STATUS_PARTIAL
    status_reasons = [f"드리프트 {p['period']}: {p['status']} — {p['reason']}" for p in periods if p["status"] != STATUS_OK]
    status_reasons += [f"성능 {r['label']}: {r['status']} — {r['reason']}" for r in rows if r["status"] != STATUS_OK]
    status_reasons += [f"경보 규칙 {c['rule']}({c['time']}): 평가하지 못했다 — {c['reason']}" for c in skipped]
    if matches is False:
        status_reasons.append(f"모집단: t_prior 명부 {population_check['t_prior']['n_roster']}명이 churn_eval 의 "
                              f"Eligible {recorded}명과 다르다")

    payload: dict[str, Any] = {
        "sprint": SPRINT, "sealed": False, "run_id": churn_eval.get("run_id"),
        "generated_at": generated_at or kst_now(),
        "status": status, "status_reasons": status_reasons,
        "decision": DECISION,
        "drift_method": "PSI",
        "secondary_method": "KS (scipy.stats.ks_2samp, 결손 제외) — 싣기만 하고 경보에 쓰지 않는다",
        "psi_bins": ("기준 분포 10분위(겹치는 경계는 합침) + 기준 범위 밖 2 + 결손 1, 비율 0 은 1e-4 바닥. "
                     "±∞ 가 있는 Feature 는 계산 불가"),
        "thresholds": thresholds,
        "reference_time": latest["reference_time"], "current_time": latest["current_time"],
        "drift_period": latest["period"], "drift_status": {"status": latest["status"], "reason": latest["reason"]},
        "drift_aggregate_status": {"status": drift_aggregate,
                                   "periods": {p["period"]: p["status"] for p in periods}},
        "features": latest["features"],
        "threshold_exceeded": latest["threshold_exceeded"],
        "drift_periods": [{**_summary(p), "features": p["features"]} for p in periods],
        "performance_over_time": rows,
        "performance_over_time_status": {
            "status": performance_status,
            "scope": "MON-002 필수 지표(기준일 · ROC-AUC · Precision · Recall)의 충족 — 경보 규칙을 평가했는지는 "
                     "alert_rule_evaluation 이 따로 말한다",
            "n_points": len(evaluable),
            "n_complete": sum(r["status"] == STATUS_OK for r in rows),
            "required": list(REQUIRED_PERFORMANCE_FIELDS),
            "basis": "실행 루프가 기록한 값을 읽었다 — 재학습 · 재평가 없음. Precision · Recall 은 기록된 혼동행렬에서 계산",
        },
        "alert_rule_evaluation": {
            "status": rule_status,
            "scope": "MON-003 규칙을 실제로 평가했는가 — 평가하지 못한 규칙은 「경보 없음」이 아니다",
            "performance": rule_checks,
            "performance_not_evaluable": [{"rule": c["rule"], "metric": c["metric"], "time": c["time"],
                                           "cause": c["cause"], "reason": c["reason"]} for c in skipped],
            "drift": drift_rules,
        },
        "alerts": [a for p in periods for a in p["alerts"]] + performance_alerts,
        "population_check": population_check,
        "inputs": dict(inputs or {}),
        "notes": list(NOTES),
    }
    if observe is not None:
        payload.setdefault("observations", {})["cross_world"] = _cross_world(tables, times, observe, thresholds)
    if observed_performance is not None:
        # 관찰 칸에만 둔다 — performance_over_time · alerts 는 위에서 이미 정해졌고 이 값을 보지 않는다.
        payload.setdefault("observations", {})["cross_world_recorded_performance"] = dict(observed_performance)
    return payload


def _cross_world(tables: Mapping[str, Any], times: Mapping[str, Any], observe: Mapping[str, Any],
                 thresholds: Mapping[str, float]) -> dict[str, Any]:
    """다른 세계의 Feature 분포 관찰 — 라벨 미사용, 최상위 경보 · 어떤 선택에도 쓰지 않는다.

    「t2」 비교이므로 관찰 Feature · 관찰 명부 · 이 실행의 t2 기준일이 모두 같아야 한다. 다르면 이 블록 안에서만
    ``not_run`` 으로 남긴다(최상위 상태 · 경보에는 닿지 않는다).
    """
    block: dict[str, Any] = {
        "observation_only": True,
        "use": "관찰 — 최상위 alerts 에 넣지 않고 임계 · 모델 · 전략 · 예산 선택에 쓰지 않는다(HOLD-002). 라벨 · 결과 파일 미사용",
        "observed_run_id": observe.get("run_id"), "observed_index_time": observe.get("index_time"),
        "observed_roster_index_time": observe.get("roster_index_time"),
        "verification": "관찰 Store 는 그 Store 의 manifest 지문만 대조했다 — 그 실행의 run_meta 와는 대조하지 않았다",
        "comparisons": [],
    }
    reason = observe.get("reason")
    own_t2, seen, seen_roster = times.get("t2"), observe.get("index_time"), observe.get("roster_index_time")
    if not reason:
        unreadable = [f"{side} — {problem}" for side, value in (("이 실행 t2", own_t2), ("관찰 Feature", seen),
                                                                ("관찰 명부", seen_roster))
                      for problem in [checked_time(value)[1]] if problem]
        if unreadable:
            reason = f"기준일 기록이 없거나 읽을 수 없어 「t2」 비교인지 확인할 수 없다({' · '.join(unreadable)})"
        elif not _same_time(seen, seen_roster):
            reason = f"관찰 Feature 의 기준일({seen})과 관찰 명부의 기준일({seen_roster})이 다르다"
        elif not _same_time(seen, own_t2):
            reason = f"관찰 실행의 t2 기준일({seen})이 이 실행의 t2({own_t2})와 다르다 — 「t2」 비교가 아니다"
    observed_features, observed_roster = observe.get("features_t2"), observe.get("roster_t2")
    for name, origin in (("학습 입력(이 실행 t1) → 다른 세계 적용 입력(t2)", "t1"), ("같은 기준일 t2 — 이 실행 → 다른 세계", "t2")):
        own = tables.get(f"observed_tiers_{origin}")
        if reason:
            period = {"period": name, "scope": "observation", "status": STATUS_NOT_RUN, "reason": reason,
                      "features": {}, "alerts": [], "threshold_exceeded": []}
        else:
            period = drift_period(tables.get(f"features_{origin}"), observed_features,
                                  None if own is None else own.index, observed_roster, name=name,
                                  reference_time=times.get(origin), current_time=seen,
                                  thresholds=thresholds, scope="observation", require_order=False)
        block["comparisons"].append(period)
    return block


# ── 입출력 ─────────────────────────────────────────────────────────────────────

def _load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise _stop(f"{path} 가 없다")
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise _stop(f"{path} 를 JSON 으로 읽을 수 없다({exc})") from None
    if not isinstance(body, dict):
        raise _stop(f"{path} 의 최상위가 객체가 아니다")
    return body


def _store_records(root: Path) -> dict[str, Any]:
    from src.decision.feature_store import FeatureStoreError, tables as store_tables

    if not (root / "manifest.json").is_file():
        raise _stop(f"{root} 에 Feature Store manifest 가 없다")
    try:
        return store_tables(root)
    except FeatureStoreError as exc:
        raise _stop(str(exc)) from None


def _read_tables(root: Path, names: list[str]) -> dict[str, Any]:
    """Feature Store 에서 표를 읽는다 — ``read_table`` 이 manifest 의 파일 · 프레임 지문을 대조한다."""
    from src.decision.feature_store import FeatureStoreError, read_table

    try:
        return {name: read_table(root, name) for name in names}
    except FeatureStoreError as exc:
        raise _stop(str(exc)) from None


def linked_tables(run_meta: Mapping[str, Any], records: Mapping[str, Any],
                  wanted: tuple[str, ...]) -> tuple[list[str], dict[str, str], dict[str, Any]]:
    """Store 의 표가 **그 실행이 남긴 지문**과 같은지 본다 → (쓸 표, 쓰지 않는 표의 사유, 대조 기록).

    지문 · 행 수가 다르거나 실행 기록은 저장했다는데 Store 에 없으면 멈춘다(다른 실행의 Store 다). 실행 기록에
    온전한 저장 기록이 없는 표는 같은 실행이라고 확인할 수 없으므로 쓰지 않는다. 온전한 기록 = 생산자
    (``run_sprint.persist_features``)가 저장에 성공하면 **항상** 남기는 세 칸 — ``status == "ok"`` · ``file_sha256`` ·
    ``rows``. 하나라도 빠진 기록은 그 계약의 기록이 아니다(#361 2차 리뷰 — ``rows`` 가 빠져도 ``matched`` 였다).
    대조한 칸은 ``checked`` 에 칸마다 적는다.
    """
    persisted = (run_meta.get("persistence") or {}).get("features")
    recorded = persisted.get("tables") if isinstance(persisted, Mapping) else None
    recorded = recorded if isinstance(recorded, Mapping) else {}
    usable: list[str] = []
    unavailable: dict[str, str] = {}
    linkage: dict[str, Any] = {}
    for name in wanted:
        link, record = recorded.get(name), records.get(name)
        has_sha = isinstance(link, Mapping) and isinstance(link.get("file_sha256"), str) and bool(link.get("file_sha256"))
        has_rows = (isinstance(link, Mapping) and isinstance(link.get("rows"), int)
                    and not isinstance(link.get("rows"), bool) and link.get("rows") >= 0)
        linked = isinstance(link, Mapping) and link.get("status") == STATUS_OK and has_sha and has_rows
        if record is None:
            if linked:
                raise _stop(f"실행 기록은 {name} 을 저장했다고 적었는데 Feature Store 에 없다 — 그 실행의 Store 가 아니다")
            reason = (f"실행 기록의 {name} 저장 기록이 온전하지 않다(상태 {link.get('status')!r} — {link.get('reason')})"
                      if isinstance(link, Mapping) else f"실행 기록과 Feature Store 어디에도 {name} 이 없다")
            unavailable[name] = reason
            linkage[name] = {"status": "absent", "reason": reason}
            continue
        if not linked:
            absent = ([] if not isinstance(link, Mapping) else
                      [field for field, present in (("status == ok", link.get("status") == STATUS_OK),
                                                    ("file_sha256", has_sha), ("rows", has_rows)) if not present])
            reason = (f"실행 기록({LINKAGE_BASIS})에 {name} 의 온전한 저장 기록(ok · SHA-256 · 행 수)이 없다"
                      + (f"(빠지거나 잘못된 칸: {' · '.join(absent)})" if absent else "")
                      + " — 같은 실행의 표인지 확인할 수 없어 쓰지 않는다")
            unavailable[name] = reason
            linkage[name] = {"status": "unlinked", "reason": reason}
            continue
        if link["file_sha256"] != record.get("file_sha256"):
            raise _stop(f"{name}: Feature Store 의 SHA-256({record.get('file_sha256')})이 실행 기록의 "
                        f"SHA-256({link['file_sha256']})과 다르다 — 다른 실행의 Store 다")
        if link["rows"] != record.get("rows"):
            raise _stop(f"{name}: Feature Store 의 행 수({record.get('rows')})가 실행 기록({link['rows']})과 다르다")
        usable.append(name)
        linkage[name] = {"status": "matched", "file_sha256": link["file_sha256"], "rows": link["rows"],
                         "checked": {"status": "ok", "file_sha256": "equal", "rows": "equal"}}
    return usable, unavailable, linkage


def _same_file(a: Path, b: Path) -> bool:
    """같은 파일인가 — 경로 별칭(상대 경로 · 심볼릭 링크 · 하드 링크 · 대소문자)을 포함해 본다."""
    try:
        if a.exists() and b.exists() and os.path.samefile(a, b):
            return True
    except OSError:
        pass
    return os.path.normcase(str(a.resolve())) == os.path.normcase(str(b.resolve()))


def guard_destination(out: Path, protected: list[Path]) -> None:
    """쓰기 전에 본다 — 목적지가 읽은 기록과 같은 파일이거나 이 CLI 의 보고서가 아닌 기존 파일이면 멈춘다."""
    if out.suffix != ".json":
        raise _stop(f"--out 은 .json 파일이다({out})")
    for path in protected:
        if _same_file(out, path):
            raise _stop(f"--out({out})이 읽는 기록({path})과 같은 파일이다 — 입력을 덮어쓰지 않는다")
    if out.is_symlink() or (out.exists() and not out.is_file()):
        raise _stop(f"{out} 가 일반 파일이 아니다 — 쓰지 않는다")
    if out.exists():
        try:
            body = json.loads(out.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            body = None
        if not (isinstance(body, dict) and body.get("decision") == DECISION and "drift_method" in body):
            raise _stop(f"{out} 가 이미 있고 이 CLI 가 쓴 모니터링 보고서가 아니다 — 덮어쓰지 않는다")


def write_report(out: Path, payload: Mapping[str, Any]) -> Path:
    """임시 파일에 다 쓴 뒤 교체한다. 목적지가 일반 파일이 아니면 아무것도 쓰지 않는다."""
    if out.is_symlink() or (out.exists() and not out.is_file()):
        raise _stop(f"{out} 가 일반 파일이 아니다 — 쓰지 않는다")
    if out.suffix != ".json":
        raise _stop(f"--out 은 .json 파일이다({out})")
    text = json.dumps(_jsonable(payload), ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{out.name}.", suffix=".tmp", dir=out.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, out)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return out


def run(results_dir: Path, store_dir: Path, out: Path, observe_store: Path | None = None,
        observe_results: Path | None = None) -> Path:
    results_dir, store_dir, out = Path(results_dir), Path(store_dir), Path(out)
    observe_store = None if observe_store is None else Path(observe_store)
    observe_results = None if observe_results is None else Path(observe_results)
    churn_path, meta_path = results_dir / "churn_eval.json", results_dir / "run_meta.json"
    protected = [churn_path, meta_path, store_dir / "manifest.json"]
    if observe_store is not None:
        protected.append(observe_store / "manifest.json")
    if observe_results is not None:
        protected.append(observe_results / "churn_eval.json")
    guard_destination(out, protected)  # 아무것도 읽거나 쓰기 전에

    churn_eval, run_meta = _load_json(churn_path), _load_json(meta_path)
    run_id = churn_eval.get("run_id")
    names = {"churn_eval.run_id": run_id, "run_meta.run_id": run_meta.get("run_id"),
             "결과 폴더 이름": results_dir.resolve().name, "Feature Store 폴더 이름": store_dir.resolve().name}
    if not run_id or len(set(names.values())) != 1:
        raise _stop(f"서로 다른 실행의 기록이다 — 섞지 않는다: {names}")

    wanted = tuple(f"{kind}_{origin}" for origin in ORIGINS for kind in ("features", "observed_tiers"))
    records = _store_records(store_dir)
    usable, unavailable, linkage = linked_tables(run_meta, records, wanted)

    timeline = run_meta.get("timeline") or {}
    expected = {"t_prior": (churn_eval.get("prior_origin") or {}).get("index_time"),
                "t1": timeline.get("t1"), "t2": timeline.get("t2")}
    where = {"t_prior": "churn_eval.prior_origin.index_time", "t1": "run_meta.timeline.t1", "t2": "run_meta.timeline.t2"}
    times: dict[str, Any] = {}
    stamps: dict[str, Any] = {}
    for origin in ORIGINS:
        # 실행 기록의 기준일 — 성능 시점과 같은 검증(checked_time). 없거나 읽을 수 없으면 그 기준일의 표를 쓰지 않는다.
        stamp, problem = checked_time(expected[origin])
        for name in (f"features_{origin}", f"observed_tiers_{origin}"):
            if name not in usable:
                continue
            cutoff = records[name].get("feature_cutoff_time")
            if problem:
                usable.remove(name)
                unavailable[name] = (f"실행 기록({where[origin]})의 {origin} 기준일 — {problem}. 표의 기준 시각({cutoff})을 "
                                     "대조할 수 없어 쓰지 않는다")
                linkage[name] = {**linkage[name], "status": "time_unverified", "reason": unavailable[name]}
                continue
            cutoff_stamp, cutoff_problem = checked_time(cutoff)
            if cutoff_problem:
                raise _stop(f"{name} 의 기준 시각을 {cutoff_problem} — Feature Store 의 기록이 깨졌다")
            if cutoff_stamp != stamp:
                raise _stop(f"{name} 의 기준 시각 {cutoff} 이 실행 기록({where[origin]}) {expected[origin]} 과 다르다")
        if problem is None:
            times[origin], stamps[origin] = expected[origin], stamp
    ordered = [stamps[o] for o in ORIGINS if o in stamps]
    if ordered != sorted(ordered) or len(set(ordered)) != len(ordered):
        raise _stop(f"기준일 순서가 t_prior < t1 < t2 가 아니다: {times}")

    versions = {records[name].get("feature_version") for name in usable if name.startswith("features_")}
    if len(versions) > 1:
        raise _stop(f"기준일마다 Feature 버전이 다르다({sorted(map(str, versions))}) — PSI 를 재지 않는다")
    persisted = (run_meta.get("persistence") or {}).get("features")
    recorded_version = persisted.get("feature_version") if isinstance(persisted, Mapping) else None
    if recorded_version is not None and versions and recorded_version not in versions:
        raise _stop(f"Feature Store 의 Feature 버전({sorted(map(str, versions))})이 실행 기록({recorded_version!r})과 다르다")

    tables: dict[str, Any] = {name: None for name in wanted}
    tables.update(_read_tables(store_dir, usable))

    inputs: dict[str, Any] = {
        "results_dir": str(results_dir), "feature_store": str(store_dir),
        "churn_eval_sha256": _sha256(churn_path), "run_meta_sha256": _sha256(meta_path),
        "feature_version": next(iter(versions), None),
        "linkage": {"basis": LINKAGE_BASIS, "tables": linkage},
        "tables": {name: {"rows": records[name].get("rows"), "file_sha256": records[name].get("file_sha256"),
                          "frame_sha256": records[name].get("frame_sha256"),
                          "feature_cutoff_time": records[name].get("feature_cutoff_time")} for name in usable},
        "labels_read": False, "models_loaded": False,
    }

    observe = None
    if observe_store is not None:
        observed_records = _store_records(observe_store)
        present = [name for name in ("features_t2", "observed_tiers_t2") if name in observed_records]
        observed = {"features_t2": None, "observed_tiers_t2": None, **_read_tables(observe_store, present)}
        record = observed_records.get("features_t2") or {}
        roster_record = observed_records.get("observed_tiers_t2") or {}
        roster = observed.get("observed_tiers_t2")
        reason = None
        if observed.get("features_t2") is None or roster is None:
            reason = "관찰 실행의 features_t2 또는 observed_tiers_t2 표가 없다"
        elif record.get("feature_version") not in versions:
            reason = (f"Feature 버전이 다르다(이 실행 {sorted(map(str, versions))} · "
                      f"관찰 실행 {record.get('feature_version')!r}) — 비교하지 않는다")
        observe = {"run_id": observe_store.resolve().name, "index_time": record.get("feature_cutoff_time"),
                   "roster_index_time": roster_record.get("feature_cutoff_time"),
                   "features_t2": observed.get("features_t2"), "roster_t2": None if roster is None else roster.index,
                   "reason": reason}
        inputs["observe_feature_store"] = {
            "path": str(observe_store),
            "tables": {name: {"rows": observed_records[name].get("rows"),
                              "file_sha256": observed_records[name].get("file_sha256"),
                              "feature_cutoff_time": observed_records[name].get("feature_cutoff_time")}
                       for name in present}}

    observed_performance = None
    if observe_results is not None:
        observed_path = observe_results / "churn_eval.json"
        observed_performance = recorded_performance_observation(
            _load_json(observed_path), run_id=run_id, model=churn_eval.get("best_proposed"),
            folder_name=observe_results.resolve().name)
        inputs["observe_results"] = {"path": str(observe_results), "churn_eval_sha256": _sha256(observed_path),
                                     "read": ["churn_eval.json"], "labels_read": False, "predictions_read": False}

    payload = build_report(churn_eval, run_meta, tables, table_times=times, observe=observe, inputs=inputs,
                           observed_performance=observed_performance, unavailable=unavailable)
    return write_report(out, payload)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.decision.monitoring_report",
        description="끝난 실행의 기록으로 monitoring_report.json 을 만든다 (MON-001~004, 재학습 · 재평가 없음)")
    parser.add_argument("--results", type=Path, required=True, help="결과 폴더 (results/sprint-v0/<RUN_ID>)")
    parser.add_argument("--feature-store", type=Path, required=True, help="Feature Store (data/processed/<RUN_ID>)")
    parser.add_argument("--out", type=Path, required=True,
                        help="쓸 파일 (…/monitoring_report.json) — 읽는 기록과 같은 파일이면 거부한다")
    parser.add_argument("--observe-feature-store", type=Path, default=None,
                        help="다른 실행의 Feature Store — Feature 분포만 비교하는 관찰(라벨 미사용, 경보 · 선택에 쓰지 않음)")
    parser.add_argument("--observe-results", type=Path, default=None,
                        help="다른 실행의 결과 폴더 — 그 실행이 이미 기록한 이탈 모델 성능(churn_eval.fitted_evaluation)을 "
                             "관찰로 옮긴다(재평가 아님, 성능 추이 · 경보에 넣지 않음)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    path = run(args.results, args.feature_store, args.out, args.observe_feature_store, args.observe_results)
    body = json.loads(path.read_text(encoding="utf-8"))
    print(f"monitoring_report: {path}")
    print(f"  status={body['status']} (드리프트 {body['drift_aggregate_status']['status']} · "
          f"성능 {body['performance_over_time_status']['status']}) · "
          f"임계 초과 Feature {len(body['threshold_exceeded'])}개({body['drift_period']}) · "
          f"성능 시점 {body['performance_over_time_status']['n_points']}개 · 경보 {len(body['alerts'])}건")
    for reason in body["status_reasons"]:
        print(f"  - {reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
