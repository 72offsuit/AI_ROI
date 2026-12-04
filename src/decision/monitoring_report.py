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

기록이 서로 다른 실행의 것이면(run_id · 기준 시각 불일치) 멈춘다. 기록된 성능 값이 유한한 수가 아니면 멈춘다.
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
STATUS_OK, STATUS_NOT_RUN = "ok", "not_run"

NOTES = (
    "성능 추이는 개발 세계 실행의 두 시점뿐이다 — 추세가 아니라 두 시점 비교다.",
    "두 시점은 같은 절차(모델 종류 · 하이퍼파라미터)를 각 기준일에 다시 학습한 것이다 — 한 번 학습한 모델의 열화가 아니다.",
    "첫 시점(t1)은 모델을 고른 데이터라 낙관적일 수 있다(DR-303) — 하락의 일부는 그 되돌림일 수 있다.",
    "PSI 임계(0.10 · 0.25)는 관례이고 성능 하락 기준(0.05 · 0.02)은 근거 문헌이 없다(DR-222).",
    "t1 → t2 드리프트에는 t1 탐색 RCT 처치 효과가 섞인다. 누적형 Feature(tenure_days 등)는 시점 차이만으로 움직인다.",
    "KS 는 싣기만 한다 — 표본이 커서 작은 이동도 p ≈ 0 이라 경보에 쓰지 않는다.",
    "가상 고객의 결과다.",
)


def _stop(message: str) -> "SystemExit":
    return SystemExit(f"monitoring_report: {message}")


def _number(value: Any, where: str, *, integer: bool = False) -> float | int | None:
    """기록된 수. 없으면(None) None, 수가 아니거나 유한하지 않으면 멈춘다 — 깨진 기록을 값으로 옮기지 않는다."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _stop(f"{where} 가 수가 아니다({value!r}) — 기록을 확인한다")
    if isinstance(value, float) and not math.isfinite(value):
        raise _stop(f"{where} 가 유한하지 않다({value!r})")
    if integer:
        if isinstance(value, float) and not value.is_integer():
            raise _stop(f"{where} 가 정수가 아니다({value!r})")
        if value < 0:
            raise _stop(f"{where} 가 음수다({value!r})")
        return int(value)
    return float(value)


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


def _same_time(a: Any, b: Any) -> bool:
    from src.decision.features.sprint_table import to_index_time

    return to_index_time(a) == to_index_time(b)


# ── 성능 추이 (MON-002) ─────────────────────────────────────────────────────────────

def _performance_row(label: str, time: Any, train_time: Any, scheme: str, model: str,
                     block: Mapping[str, Any] | None, n_key: str, source: str, population: str | None,
                     missing_reason: str | None) -> dict[str, Any]:
    row: dict[str, Any] = {
        "time": time, "label": label, "scheme": scheme, "model": model, "train_index_time": train_time,
        "source": source, "population": population,
        "n": None, "n_pos": None, "prevalence": None, "roc_auc": None, "pr_auc": None, "brier": None,
        "threshold": None, "precision": None, "recall": None,
        "status": STATUS_OK, "reason": None,
    }
    if not isinstance(block, Mapping) or block.get("roc_auc") is None:
        row.update(status=STATUS_NOT_RUN, reason=missing_reason or f"{source} 에 기록된 값이 없다")
        return row
    for key in ("roc_auc", "pr_auc", "brier"):
        row[key] = _number(block.get(key), f"{source}.{key}")
    n = _number(block.get(n_key), f"{source}.{n_key}", integer=True)
    row["n"] = n
    report = block.get("report")
    cm = report.get("confusion_matrix") if isinstance(report, Mapping) else None
    if isinstance(cm, Mapping):
        tp, fp, fn, tn = (_number(cm.get(k), f"{source}.report.confusion_matrix.{k}", integer=True)
                          for k in ("tp", "fp", "fn", "tn"))
        if None in (tp, fp, fn, tn):
            raise _stop(f"{source}.report.confusion_matrix 에 빈 칸이 있다")
        total = tp + fp + fn + tn
        if n is not None and total != n:
            raise _stop(f"{source}: 혼동행렬 합 {total} 이 기록된 표본 수 {n} 과 다르다")
        positives = _number(report.get("positives"), f"{source}.report.positives", integer=True)
        if positives is not None and positives != tp + fn:
            raise _stop(f"{source}: 혼동행렬의 양성 {tp + fn} 이 기록된 양성 수 {positives} 와 다르다")
        row.update(
            n=total, n_pos=tp + fn, prevalence=(tp + fn) / total if total else None,
            threshold=_number(report.get("threshold"), f"{source}.report.threshold"),
            # 예측 양성 · 실제 양성이 0 이면 정의되지 않는다 — 0 으로 채우지 않는다.
            precision=tp / (tp + fp) if (tp + fp) else None,
            recall=tp / (tp + fn) if (tp + fn) else None,
        )
    else:
        row["reason"] = "혼동행렬 기록이 없어 Precision · Recall 은 계산 불가"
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
    return [
        _performance_row(
            "t1", timeline.get("t1"), prior.get("index_time"), "temporal_validation", str(best), validation,
            "n_valid", f"churn_eval.models[{best}].temporal_validation",
            "t1 탐색 RCT T0 군 — 앞 기준일(t_prior) 학습 모델로 평가(시간 순서 검증)",
            f"시간 순서 검증 기록이 없다(선택 근거 {churn_eval.get('selection_basis')!r})"),
        _performance_row(
            "t2", timeline.get("t2"), timeline.get("t1"), "temporal_holdout", str(best), holdout,
            "n_test", "churn_eval.temporal_holdout",
            holdout.get("population") if isinstance(holdout, Mapping) else None,
            f"시간 홀드아웃 기록이 없다({holdout_stage.get('status', STATUS_NOT_RUN)} — "
            f"{holdout_stage.get('reason') or '단계 기록 없음'})"),
    ]


def _trend_frame(rows: list[dict[str, Any]]):
    import pandas as pd

    frame = pd.DataFrame([{"time": f"{r['label']} {r['time']}", "roc_auc": r["roc_auc"], "pr_auc": r["pr_auc"],
                           "brier": r["brier"]} for r in rows])
    return frame.set_index("time")


# ── 드리프트 (MON-001) ─────────────────────────────────────────────────────────────

def drift_period(X_ref, X_cur, roster_ref, roster_cur, *, name: str, reference_time: Any, current_time: Any,
                 thresholds: Mapping[str, float], scope: str = "monitoring") -> dict[str, Any]:
    """한 기간의 Feature PSI. 모집단은 두 기준일의 명부 고객이다 — 명부가 없으면 ``not_run``."""
    from src.decision.features.sprint_table import observation_columns
    from src.decision.monitoring import (LEVEL_ALERT, LEVEL_WARNING, alerts, drift_to_records, feature_drift)

    out: dict[str, Any] = {
        "period": name, "scope": scope, "reference_time": reference_time, "current_time": current_time,
        "status": STATUS_OK, "reason": None, "population": "명부 고객(Eligible) — observed_tiers_<기준일> 표의 고객",
        "n_reference": None, "n_current": None, "n_features": 0, "level_counts": {}, "max_psi": None,
        "max_psi_feature": None, "threshold_exceeded": [], "features": {}, "alerts": [],
    }
    missing = [side for side, value in (("기준 Feature", X_ref), ("현재 Feature", X_cur),
                                        ("기준 명부", roster_ref), ("현재 명부", roster_cur)) if value is None]
    if missing:
        out.update(status=STATUS_NOT_RUN, reason=f"{' · '.join(missing)} 표가 없다 — 전체 고객으로 바꿔 재지 않는다")
        return out
    ref = X_ref.loc[X_ref.index.intersection(roster_ref)]
    cur = X_cur.loc[X_cur.index.intersection(roster_cur)]
    out.update(n_reference=int(len(ref)), n_current=int(len(cur)))
    if len(ref) == 0 or len(cur) == 0:
        out.update(status=STATUS_NOT_RUN, reason="기준 또는 현재 모집단이 비었다")
        return out
    columns = [c for c in observation_columns(ref) if c in cur.columns]
    only_one_side = sorted(set(observation_columns(ref)) ^ set(observation_columns(cur)))
    drift = feature_drift(ref[columns], cur[columns], warning=thresholds["psi_warning"], alert=thresholds["psi_alert"])
    records = drift_to_records(drift)
    finite = {f: r["psi"] for f, r in records.items() if r.get("psi") is not None}
    top = max(finite, key=finite.get) if finite else None
    period_alerts = alerts(drift, None, thresholds)
    for alert in period_alerts:
        alert.update(period=name, scope=scope, reference_time=reference_time, current_time=current_time)
    out.update(
        n_features=len(columns), columns_only_on_one_side=only_one_side,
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
    block.update(values)
    return block


def _summary(period: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in period.items() if k not in ("features", "alerts")}


# ── 보고서 ─────────────────────────────────────────────────────────────────────

def build_report(churn_eval: Mapping[str, Any], run_meta: Mapping[str, Any],
                 tables: Mapping[str, Any], *, table_times: Mapping[str, Any] | None = None,
                 observe: Mapping[str, Any] | None = None, inputs: Mapping[str, Any] | None = None,
                 generated_at: str | None = None,
                 observed_performance: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """읽어 온 기록 → MON-004 구조. ``tables`` 는 ``features_<기준일>`` · ``observed_tiers_<기준일>`` 표(없으면 None)."""
    from src.decision.monitoring import DEFAULT_THRESHOLDS, LEVEL_NA, alerts

    thresholds = {**DEFAULT_THRESHOLDS, "roc_auc_floor": ROC_AUC_FLOOR}
    times = dict(table_times or {})

    def roster(origin: str):
        frame = tables.get(f"observed_tiers_{origin}")
        return None if frame is None else frame.index

    periods = [drift_period(tables.get(f"features_{a}"), tables.get(f"features_{b}"), roster(a), roster(b),
                            name=f"{a} → {b}", reference_time=times.get(a), current_time=times.get(b),
                            thresholds=thresholds) for a, b in PERIODS]
    latest = periods[-1]

    rows = performance_rows(churn_eval, run_meta)
    evaluable = [r for r in rows if r["roc_auc"] is not None]
    performance_alerts = alerts(None, _trend_frame(rows), thresholds)
    if len(evaluable) < 2:
        performance_alerts.append({
            "type": "performance_trend_insufficient", "severity": LEVEL_NA, "metric": "roc_auc",
            "n_points": len(evaluable),
            "message": f"성능을 비교할 시점이 {len(evaluable)}개뿐이다 — 경보 없음이 정상이라는 뜻이 아니다"})

    eligibility = (churn_eval.get("prior_origin") or {}).get("eligibility") or {}
    population_check: dict[str, Any] = {}
    for origin in ORIGINS:
        features, ids = tables.get(f"features_{origin}"), roster(origin)
        population_check[origin] = {
            "index_time": times.get(origin),
            "n_feature_rows": None if features is None else int(len(features)),
            "n_roster": None if ids is None else int(len(ids)),
            "n_roster_in_features": None if features is None or ids is None else int(len(features.index.intersection(ids))),
        }
    recorded = eligibility.get("n_eligible")
    population_check["t_prior"].update(
        churn_eval_n_eligible=recorded,
        matches_churn_eval=None if recorded is None or population_check["t_prior"]["n_roster"] is None
        else recorded == population_check["t_prior"]["n_roster"])

    payload: dict[str, Any] = {
        "sprint": SPRINT, "sealed": False, "run_id": churn_eval.get("run_id"),
        "generated_at": generated_at or kst_now(),
        "status": STATUS_OK if latest["status"] == STATUS_OK and len(evaluable) >= 2 else "partial",
        "decision": DECISION,
        "drift_method": "PSI",
        "secondary_method": "KS (scipy.stats.ks_2samp, 결손 제외) — 싣기만 하고 경보에 쓰지 않는다",
        "psi_bins": "기준 분포 10분위(겹치는 경계는 합침) + 기준 범위 밖 2 + 결손 1, 비율 0 은 1e-4 바닥",
        "thresholds": thresholds,
        "reference_time": latest["reference_time"], "current_time": latest["current_time"],
        "drift_period": latest["period"], "drift_status": {"status": latest["status"], "reason": latest["reason"]},
        "features": latest["features"],
        "threshold_exceeded": latest["threshold_exceeded"],
        "drift_periods": [{**_summary(p), "features": p["features"]} for p in periods],
        "performance_over_time": rows,
        "performance_over_time_status": {
            "status": STATUS_OK if len(evaluable) >= 2 else ("partial" if evaluable else STATUS_NOT_RUN),
            "n_points": len(evaluable),
            "basis": "실행 루프가 기록한 값을 읽었다 — 재학습 · 재평가 없음. Precision · Recall 은 기록된 혼동행렬에서 계산",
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
    """다른 세계의 Feature 분포 관찰 — 라벨 미사용, 최상위 경보 · 어떤 선택에도 쓰지 않는다."""
    block: dict[str, Any] = {
        "observation_only": True,
        "use": "관찰 — 최상위 alerts 에 넣지 않고 임계 · 모델 · 전략 · 예산 선택에 쓰지 않는다(HOLD-002). 라벨 · 결과 파일 미사용",
        "observed_run_id": observe.get("run_id"), "observed_index_time": observe.get("index_time"),
        "comparisons": [],
    }
    reason = observe.get("reason")
    observed_features, observed_roster = observe.get("features_t2"), observe.get("roster_t2")
    for name, origin in (("학습 입력(이 실행 t1) → 다른 세계 적용 입력(t2)", "t1"), ("같은 기준일 t2 — 이 실행 → 다른 세계", "t2")):
        own = tables.get(f"observed_tiers_{origin}")
        if reason:
            period = {"period": name, "scope": "observation", "status": STATUS_NOT_RUN, "reason": reason,
                      "features": {}, "alerts": [], "threshold_exceeded": []}
        else:
            period = drift_period(tables.get(f"features_{origin}"), observed_features,
                                  None if own is None else own.index, observed_roster, name=name,
                                  reference_time=times.get(origin), current_time=observe.get("index_time"),
                                  thresholds=thresholds, scope="observation")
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


def _load_store(root: Path, names: tuple[str, ...]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Feature Store 에서 표를 읽는다(지문 대조는 ``read_table``). 없는 표는 None."""
    from src.decision.feature_store import FeatureStoreError, read_table, tables as store_tables

    if not (root / "manifest.json").is_file():
        raise _stop(f"{root} 에 Feature Store manifest 가 없다")
    try:
        records = store_tables(root)
        frames = {name: (read_table(root, name) if name in records else None) for name in names}
    except FeatureStoreError as exc:
        raise _stop(str(exc)) from None
    return frames, {name: records[name] for name in names if name in records}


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
    results_dir, store_dir = Path(results_dir), Path(store_dir)
    churn_path, meta_path = results_dir / "churn_eval.json", results_dir / "run_meta.json"
    churn_eval, run_meta = _load_json(churn_path), _load_json(meta_path)
    run_id = churn_eval.get("run_id")
    names = {"churn_eval.run_id": run_id, "run_meta.run_id": run_meta.get("run_id"),
             "결과 폴더 이름": results_dir.resolve().name, "Feature Store 폴더 이름": store_dir.resolve().name}
    if not run_id or len(set(names.values())) != 1:
        raise _stop(f"서로 다른 실행의 기록이다 — 섞지 않는다: {names}")

    wanted = tuple(f"{kind}_{origin}" for origin in ORIGINS for kind in ("features", "observed_tiers"))
    tables, records = _load_store(store_dir, wanted)
    timeline = run_meta.get("timeline") or {}
    expected = {"t_prior": (churn_eval.get("prior_origin") or {}).get("index_time"),
                "t1": timeline.get("t1"), "t2": timeline.get("t2")}
    times: dict[str, Any] = {}
    versions = set()
    for origin in ORIGINS:
        record = records.get(f"features_{origin}")
        if record is None:
            continue
        times[origin] = record.get("feature_cutoff_time")
        versions.add(record.get("feature_version"))
        if expected[origin] is not None and not _same_time(times[origin], expected[origin]):
            raise _stop(f"features_{origin} 의 기준 시각 {times[origin]} 이 실행 기록 {expected[origin]} 과 다르다")
        tier = records.get(f"observed_tiers_{origin}")
        if tier is not None and not _same_time(tier.get("feature_cutoff_time"), times[origin]):
            raise _stop(f"observed_tiers_{origin} 의 기준 시각이 features_{origin} 과 다르다")
    if len(versions) > 1:
        raise _stop(f"기준일마다 Feature 버전이 다르다({sorted(map(str, versions))}) — PSI 를 재지 않는다")
    from src.decision.features.sprint_table import to_index_time

    ordered = [to_index_time(times[o]) for o in ORIGINS if o in times]
    if ordered != sorted(ordered) or len(set(ordered)) != len(ordered):
        raise _stop(f"기준일 순서가 t_prior < t1 < t2 가 아니다: {times}")

    inputs: dict[str, Any] = {
        "results_dir": str(results_dir), "feature_store": str(store_dir),
        "churn_eval_sha256": _sha256(churn_path), "run_meta_sha256": _sha256(meta_path),
        "feature_version": next(iter(versions), None),
        "tables": {name: {"rows": rec.get("rows"), "file_sha256": rec.get("file_sha256"),
                          "frame_sha256": rec.get("frame_sha256"),
                          "feature_cutoff_time": rec.get("feature_cutoff_time")} for name, rec in records.items()},
        "labels_read": False, "models_loaded": False,
    }

    observe = None
    if observe_store is not None:
        observe_store = Path(observe_store)
        observed, observed_records = _load_store(observe_store, ("features_t2", "observed_tiers_t2"))
        record = observed_records.get("features_t2") or {}
        roster = observed.get("observed_tiers_t2")
        reason = None
        if observed.get("features_t2") is None or roster is None:
            reason = "관찰 실행의 features_t2 또는 observed_tiers_t2 표가 없다"
        elif record.get("feature_version") not in versions:
            reason = (f"Feature 버전이 다르다(이 실행 {sorted(map(str, versions))} · "
                      f"관찰 실행 {record.get('feature_version')!r}) — 비교하지 않는다")
        observe = {"run_id": observe_store.resolve().name, "index_time": record.get("feature_cutoff_time"),
                   "features_t2": observed.get("features_t2"), "roster_t2": None if roster is None else roster.index,
                   "reason": reason}
        inputs["observe_feature_store"] = {
            "path": str(observe_store),
            "tables": {name: {"rows": rec.get("rows"), "file_sha256": rec.get("file_sha256")}
                       for name, rec in observed_records.items()}}

    observed_performance = None
    if observe_results is not None:
        observe_results = Path(observe_results)
        observed_path = observe_results / "churn_eval.json"
        observed_performance = recorded_performance_observation(
            _load_json(observed_path), run_id=run_id, model=churn_eval.get("best_proposed"),
            folder_name=observe_results.resolve().name)
        inputs["observe_results"] = {"path": str(observe_results), "churn_eval_sha256": _sha256(observed_path),
                                     "read": ["churn_eval.json"], "labels_read": False, "predictions_read": False}

    payload = build_report(churn_eval, run_meta, tables, table_times=times, observe=observe, inputs=inputs,
                           observed_performance=observed_performance)
    return write_report(Path(out), payload)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.decision.monitoring_report",
        description="끝난 실행의 기록으로 monitoring_report.json 을 만든다 (MON-001~004, 재학습 · 재평가 없음)")
    parser.add_argument("--results", type=Path, required=True, help="결과 폴더 (results/sprint-v0/<RUN_ID>)")
    parser.add_argument("--feature-store", type=Path, required=True, help="Feature Store (data/processed/<RUN_ID>)")
    parser.add_argument("--out", type=Path, required=True, help="쓸 파일 (…/monitoring_report.json)")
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
    print(f"  status={body['status']} · 임계 초과 Feature {len(body['threshold_exceeded'])}개({body['drift_period']}) · "
          f"성능 시점 {body['performance_over_time_status']['n_points']}개 · 경보 {len(body['alerts'])}건")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
