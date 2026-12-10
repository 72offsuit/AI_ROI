"""실험실 세계에서 이탈 예측의 **시점별 성능**을 잰다 — SRS MON-002(AUC · Precision · Recall 의 시간별 추적).

    python -m src.orchestration.lab_monitoring --world W-… [--window-days 42] [--out 요약.json]

무엇을 하나
  한 번 학습해 고정한 저장 모델(개발 세계에서 학습한 묶음)을 **그대로 두고**, 처치 없이 시간을 보낸 실험실 세계의 여러 기준일에서
  고객별 떠날 확률을 매긴 뒤 그 뒤 ``window_days`` 일의 실제 구매 여부와 견준다. 기준일은 세계가 「과거 기간」을 마친 날부터
  창 길이만큼씩 뒤로 가며, 라벨 창이 세계의 지금 시각 안에 다 들어온 것만 잰다. 시점마다 한 줄 —
  ROC-AUC · PR-AUC · Brier · Precision · Recall · 대상 수 · 실제로 떠난 비율.

  과제 산출물 ``monitoring_report.json``(DR-222-monitoring-report)의 성능 추이는 **두 시점**이고 시점마다 다시 학습한 값이다.
  이 명령은 그것을 바꾸지 않는다. 같은 모델을 고정해 둔 채 시간이 지날 때의 추이를 **탐색용 세계에서 따로** 재는 덧붙임이다.

지키는 것
  - **다시 학습하지 않는다.** 저장 묶음을 읽기만 한다. 최종 평가 세계 · Final Holdout 의 라벨은 쓰지 않는다(새 세계를 쓴다).
  - **임계는 하나다.** 저장 모델에 딸린 임계를 모든 시점에 그대로 쓴다 — 시점마다 다시 고르지 않는다(결과를 보고 고르면 누수다).
    임계가 없는 묶음이면 Precision · Recall 을 비운다(다른 값을 빌리지 않는다).
  - **처치가 섞인 창은 재지 않는다.** 그 기준일의 라벨 창이 끝나기 전에 본선에 처치를 적용한 진행 단계가 하나라도 있으면
    건너뛰고 사유를 남긴다 — 쿠폰이 결과를 바꾸면 「예측이 틀렸다」와 구분할 수 없다.
  - 라벨은 학습과 같은 함수(``build_outcomes``) · 같은 모집단(Eligible) · 같은 관측 근거 판정을 쓴다. 근거가 모자라면 그 시점은
    ``not_run`` 이다 — 다른 정의로 대신하지 않는다.
  - 지표 계산과 경보 규칙은 의사결정 계층의 기존 함수(``monitoring.performance_trend`` · ``alerts``)를 그대로 부른다.
  - 본선을 바꾸지 않는다(상태를 읽어 이어 붙일 뿐 — ``apply_treatment`` · ``advance`` · ``save_state`` 를 부르지 않는다).
  - 탐색 실행이다 — 가상 고객의 한 번 돌린 결과이고 구간 추정이 없다. 기록에 그렇게 적는다.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Mapping

from src.measurement.timeparse import parse_datetime

KIND = "monitoring_trend"
DEFAULT_WINDOW_DAYS = 42
MIN_POINTS_FOR_TREND = 3
#: SRS ML-004 의 과제 기준 — DR-222-monitoring-report 가 성능 하한 경보에 쓰는 값과 같다.
ROC_AUC_FLOOR = 0.78
NOTE = ("탐색 실행 — 가상 고객 세계를 한 번 돌린 결과이고 구간 추정이 없다. 저장 모델을 다시 학습하지 않고 여러 기준일에 그대로 "
        "적용했다. 과제 산출물 monitoring_report.json 의 두 시점(시점마다 다시 학습한 값)과는 다른 세계 · 다른 절차다.")


class TrendError(Exception):
    """입력이 맞지 않아 재지 않는다(세계 기록의 형식 · 상태 등)."""


def _stamp(value: Any, what: str) -> datetime:
    if not isinstance(value, str) or not value:
        raise TrendError(f"세계 기록에 {what} 시각이 없다")
    try:
        parsed = parse_datetime(value)
    except ValueError as error:
        raise TrendError(f"세계 기록의 {what} 시각을 읽지 못했다: {value!r}") from error
    if parsed.tzinfo is None:
        raise TrendError(f"세계 기록의 {what} 시각에 시간대가 없다: {value!r}")
    return parsed


def index_points(world: Mapping[str, Any], window_days: int = DEFAULT_WINDOW_DAYS) -> list[dict[str, Any]]:
    """잴 기준일의 목록 — 「과거 기간」이 끝난 날부터 ``window_days`` 간격, 라벨 창이 지금 시각 안에 다 들어온 것만.

    각 항목: ``index_time`` · ``label_end``(datetime) · ``status``(``ok`` | ``skipped``) · ``reason``.
    그 기준일의 라벨 창이 끝나기 전에 처치를 적용한 진행 단계가 있으면 ``skipped`` 다(모듈 머리말).
    """
    if isinstance(window_days, bool) or not isinstance(window_days, int) or window_days <= 0:
        raise TrendError(f"창 길이는 양의 정수(일)여야 한다: {window_days!r}")
    steps = world.get("steps")
    if not isinstance(steps, list) or not steps or not isinstance(steps[0], Mapping) or steps[0].get("kind") != "create":
        raise TrendError("세계 기록의 첫 단계가 「만들기」가 아니다")
    first = _stamp(steps[0].get("end"), "과거 기간이 끝난")
    timeline = world.get("timeline") if isinstance(world.get("timeline"), Mapping) else {}
    now = _stamp(timeline.get("now"), "지금")
    treated: list[tuple[datetime, str]] = []
    for step in steps:
        if not isinstance(step, Mapping) or step.get("kind") != "advance":
            continue
        applied = step.get("applied") if isinstance(step.get("applied"), Mapping) else {}
        if applied.get("id") not in (None, "", "S0"):
            treated.append((_stamp(step.get("at"), "진행 단계의 시작"), str(applied.get("id"))))
    window = timedelta(days=window_days)
    points: list[dict[str, Any]] = []
    at = first
    while at + window <= now:
        end = at + window
        early = sorted(when for when, _ in treated if when < end)
        point: dict[str, Any] = {"index_time": at, "label_end": end, "status": "ok", "reason": None}
        if early:
            point.update(status="skipped",
                         reason=f"라벨 창이 끝나기 전({early[0].isoformat()})에 본선에 처치를 적용했다 — 처치가 섞인 창은 재지 않는다")
        points.append(point)
        at = end
    return points


def trend_rows(samples: Mapping[str, tuple[Any, Any]], threshold: float | None) -> list[dict[str, Any]]:
    """시점별 지표 — 의사결정 계층의 ``performance_trend`` 를 그대로 부르고, 임계 이상으로 고른 고객 수만 옆에 붙인다.

    ``samples``: ``{시점: (y, p)}`` — y 는 떠났는지(1/0), p 는 떠날 확률. 임계는 모든 시점에 같은 값이다.
    """
    import numpy as np

    from src.decision.monitoring import performance_trend

    frame = performance_trend(samples, threshold=threshold)
    rows: list[dict[str, Any]] = []
    for time, row in frame.iterrows():
        y, p = (np.asarray(v, dtype=float) for v in samples[time])
        seen = ~(np.isnan(y) | np.isnan(p))
        flagged = None if threshold is None else int((p[seen] >= threshold).sum())
        values = {key: (None if value is None or (isinstance(value, float) and value != value) else value)
                  for key, value in row.to_dict().items()}
        for key in ("n", "n_dropped_missing", "n_pos"):
            if values.get(key) is not None:
                values[key] = int(values[key])
        rows.append({"time": str(time), **values, "n_flagged": flagged})
    return rows


def trend_alerts(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """MON-003 의 성능 규칙(첫 시점 대비 하락 · 과제 하한)을 같은 함수로 본다 — 규칙과 임계는 DR-222 의 것 그대로다."""
    import pandas as pd

    from src.decision.monitoring import DEFAULT_THRESHOLDS, alerts

    thresholds = {**DEFAULT_THRESHOLDS, "roc_auc_floor": ROC_AUC_FLOOR}
    measured = [row for row in rows if row.get("status") == "ok"]
    if not measured:
        return {"thresholds": thresholds, "alerts": [], "evaluated": False, "reason": "잰 시점이 없다"}
    frame = pd.DataFrame(measured).set_index("time")
    return {"thresholds": thresholds, "alerts": alerts(None, frame, thresholds), "evaluated": True, "reason": None}


def measure(world_id: str, window_days: int = DEFAULT_WINDOW_DAYS) -> dict[str, Any]:
    """세계 하나의 시점별 성능 기록(dict). 본선을 읽어 이어 붙일 뿐 바꾸지 않는다."""
    from types import SimpleNamespace

    from src.orchestration import lab
    from src.orchestration import run_sprint as rs

    world = lab.read_world(world_id)
    if world.get("status") != "ready":
        raise TrendError(f"세계가 준비 상태가 아니다: {world.get('status')}")
    points = index_points(world, window_days)
    config = world.get("config") if isinstance(world.get("config"), Mapping) else {}
    record: dict[str, Any] = {
        "lab": lab.LAB, "kind": KIND, "world_id": world_id, "created_at": lab.now_iso(), "status": "not_run", "reason": None,
        "note": NOTE, "window_days": window_days,
        "world": {"num_customers": config.get("num_customers"), "seed": config.get("seed"),
                  "history_days": config.get("warmup_days"), "start": (world.get("timeline") or {}).get("start"),
                  "now": (world.get("timeline") or {}).get("now")},
        "definition": {
            "label": f"기준일 뒤 {window_days}일 동안 구매가 없으면 떠남(학습과 같은 함수 build_outcomes)",
            "population": "그 기준일의 Eligible 고객(가입 · 구매 이력 · 마지막 구매 뒤 경과일 조건 — 정식 실행과 같은 판정)",
            "score": "저장 모델의 떠날 확률 — 다시 학습하지 않는다",
            "threshold": "저장 모델에 딸린 임계 하나를 모든 시점에 쓴다",
            "treatment": "처치 없이 보낸 구간만 잰다",
        },
        "points": [], "provenance": rs.provenance(rs.repo_state()),
    }
    usable = [p for p in points if p["status"] == "ok"]
    if not usable:
        record["reason"] = "잴 수 있는 기준일이 없다 — 과거 기간 뒤로 창 하나만큼도 처치 없이 지나지 않았다"
        record["points"] = [_skipped(p) for p in points]
        return record

    main_root, now = lab.resume(world)
    start = lab.parse_stamp(world["timeline"]["start"])
    events = rs.decision_fn("load_events")(main_root)
    loaded, manifest = lab.load_models(world)
    if "churn" not in loaded:
        raise TrendError("저장 묶음에 이탈 모델이 없다")
    model, meta = loaded["churn"][0], loaded["churn"][1] or {}
    deployed = rs.deployed_threshold(model)
    threshold = deployed.get("value")
    record["model"] = {"trained_run": (manifest.get("run") or {}).get("run_id"), "model_version": meta.get("model_version"),
                       "threshold": {"value": threshold, "rule": deployed.get("rule")}}
    _, history_raw = lab.window_metrics(start, now)
    main_run_id = world["state"]["main_run_id"]
    observation = rs.outcome_observation(SimpleNamespace(run_id=main_run_id, start=start, end=now), main_root, history_raw,
                                         rs.verify_event_run(main_root, main_run_id))
    record["observation"] = {"read_complete": observation.get("read_complete"), "rejected": observation.get("rejected"),
                             "purchase_generated": observation.get("purchase_generated")}
    signups = rs.customer_signups(now)      # 가입일은 시점에 따라 바뀌지 않는다 — 기준일 뒤 가입자는 가입 기간 조건에서 빠진다
    build_features, build_outcomes = rs.decision_fn("build_feature_table"), rs.decision_fn("build_outcomes")
    predict = rs.decision_fn("predict_churn_proba")
    stamps = events["timestamp"]

    samples: dict[str, tuple[Any, Any]] = {}
    extras: dict[str, dict[str, Any]] = {}
    out_points: list[dict[str, Any]] = []
    for point in points:
        label = point["index_time"].isoformat()
        if point["status"] != "ok":
            out_points.append(_skipped(point))
            continue
        at, end = point["index_time"], point["label_end"]
        try:
            past = events.loc[stamps < at]                       # 예측 재료는 기준일 전 기록만
            X = build_features(past, at)
            p_all = predict(model, X)
            judged = rs.eligibility(past, at, X.index, signups)
            eligible = [cid for cid, flag in judged["flags"].items() if flag]
            outcomes = build_outcomes(events.loc[stamps < end], at, window_days=window_days, observation=observation)
            y = outcomes["churn"].reindex(eligible).dropna()
            p = p_all.reindex(y.index).astype(float)
            samples[label] = (y.to_numpy(dtype=float), p.to_numpy(dtype=float))
            extras[label] = {"index_time": label, "label_window_end": end.isoformat(), "n_scored": int(len(X)),
                             "n_eligible": int(len(eligible))}
            out_points.append({"time": label})                   # 자리만 — 아래에서 지표를 채운다
        except Exception as error:  # noqa: BLE001 — 한 시점을 못 재도 나머지는 남긴다. 사유를 적는다
            out_points.append({"time": label, "index_time": label, "label_window_end": end.isoformat(), "status": "not_run",
                               "reason": f"{type(error).__name__}: {error}"[:300]})
    rows = {row["time"]: row for row in trend_rows(samples, threshold)}
    for i, slot in enumerate(out_points):
        if slot.get("time") in rows and "status" not in slot:
            row = rows[slot["time"]]
            measured_ok = row.get("status") == "ok"
            out_points[i] = {**extras[slot["time"]], **{k: v for k, v in row.items() if k != "time"}, "time": slot["time"],
                             "status": "ok" if measured_ok else "not_run", "reason": None if measured_ok else row.get("status")}
    record["points"] = out_points
    measured = [p for p in out_points if p.get("status") == "ok"]
    record["monitoring"] = trend_alerts(measured)
    if len(measured) >= MIN_POINTS_FOR_TREND and len(measured) == len(out_points):
        record["status"] = "ok"
    elif measured:
        record["status"] = "partial"
        record["reason"] = (f"잰 시점 {len(measured)}개 — 건너뛰거나 재지 못한 시점이 있다" if len(measured) != len(out_points)
                            else f"잰 시점이 {len(measured)}개뿐이다(추이라 부르려면 {MIN_POINTS_FOR_TREND}개 이상)")
    else:
        record["reason"] = "어느 시점도 재지 못했다 — 시점마다의 사유를 본다"
    return record


def _skipped(point: Mapping[str, Any]) -> dict[str, Any]:
    label = point["index_time"].isoformat()
    return {"time": label, "index_time": label, "label_window_end": point["label_end"].isoformat(),
            "status": "skipped" if point["status"] == "skipped" else point["status"], "reason": point.get("reason")}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m src.orchestration.lab_monitoring",
                                     description="실험실 세계에서 이탈 예측의 시점별 성능을 잰다(다시 학습하지 않는다 · 본선을 바꾸지 않는다)")
    parser.add_argument("--world", required=True, help="세계 ID (results/lab/<world_id>/world.json)")
    parser.add_argument("--window-days", type=int, default=DEFAULT_WINDOW_DAYS, help="라벨 창이자 기준일 간격(일). 기본 42")
    parser.add_argument("--out", help="기록을 쓸 파일. 기본: 그 세계 폴더의 monitoring_trend.json")
    return parser


EXIT_CODES = {"ok": 0, "partial": 0, "not_run": 3}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        from src.orchestration import lab

        record = measure(args.world, args.window_days)
        out = Path(args.out) if args.out else lab.world_dir(args.world) / f"{KIND}.json"
        lab.write_json(out, record)
    except TrendError as error:
        print(f"재지 않았다: {error}", file=sys.stderr)
        return 2
    except Exception as error:  # noqa: BLE001 — 세계 기록 없음 · 모델 불러오기 실패 등은 엔진의 사유를 그대로 낸다
        print(f"재지 않았다: {type(error).__name__}: {error}", file=sys.stderr)
        return 2
    print(json.dumps({"world_id": record["world_id"], "status": record["status"], "reason": record["reason"],
                      "points": [{k: p.get(k) for k in ("time", "status", "n", "roc_auc", "precision", "recall")}
                                 for p in record["points"]], "record": str(out)}, ensure_ascii=False))
    return EXIT_CODES.get(record["status"], 1)


if __name__ == "__main__":
    sys.exit(main())
