"""실험실의 딥러닝 이탈 예측 — 이 세계의 과거만으로 LSTM 을 맞춰 `at` 시점의 고객별 이탈 확률을 낸다.

    scores, info = lstm_churn_scores(events, at, seed=7, observation=observation)

저장된 HistGB 모델은 개발 세계에서 학습해 고정한 것이다. 이 함수는 그와 달리 **지금 실험 중인 세계의 기록**으로 그 자리에서
학습한다 — 그래서 과거가 충분히 쌓인 뒤에만 쓸 수 있고, 걸리는 시간이 예측에 더해진다.

기존 준비 구현을 그대로 부른다(#218 · DR-218-lstm-comparison). 시퀀스는 `churn_sequence.build_event_sequences`, 학습 · 예측은
`churn_lstm.fit_lstm` · `refit_lstm` · `predict_lstm`, 라벨은 학습과 같은 `sprint_table.build_outcomes`, 설정은
`config/decision_dl.yaml`(seed 만 호출자가 준 값으로 바꾼다). 이 파일에는 모델 · 라벨 · 시퀀스 로직이 없다 — 기준일을 정하고
이어 부를 뿐이다.

시간 순서(누수 방지) — 라벨 창을 `w = window_days` 라 할 때:

    학습 기준일   at − 2w   입력: [at − 2w − lookback, at − 2w)   라벨 창: [at − 2w, at − w)
    선택 기준일   at − w    입력: [at − w − lookback, at − w)     라벨 창: [at − w, at)      ← epoch 수를 고른다
    예측 기준일   at        입력: [at − lookback, at)             라벨 없음

  - 어느 단계도 `at` 이후의 이벤트를 받지 않는다(들어온 frame 에서 먼저 잘라 낸다). 각 기준일의 입력은 그 기준일 **이전**
    이벤트만이고, 라벨 창은 그 기준일에서 시작한다 — 입력의 가장 늦은 시각 < 라벨 창 시작.
  - 선택 기준일의 표본으로 고른 epoch 수만큼 그 표본에 다시 맞춘 뒤(`refit_lstm` — 기존 절차) `at` 을 예측한다. 그래서
    `validation_roc_auc` 는 **그 점수로 epoch 를 고른 값**이라 낙관적이다(그대로 적는다).

돌리지 못하는 경우는 값을 지어내지 않고 `NotRun` 을 사유와 함께 낸다 — torch 가 없다(선택 의존성 · `requirements-ml.txt`),
라벨 관측 근거가 없다, 과거가 `lookback + 2w` 일보다 짧다(짧으면 `2w` 도 못 채운다), 라벨 창이 42일보다 짧다(기존 학습 절차의
라벨 창 검사가 42일 고정이다), 한쪽 라벨만 있다.

한계 — 과거 구간에 쿠폰 처치가 있었다면(실험실에서 전략을 적용해 시간을 보낸 뒤) 그 창의 「구매 없음」 라벨은 처치의 영향을 받은
값이다. 무처치 이탈을 배운 것이 아니다. 창 안에 처치 표시가 있는 고객 수를 `info["treated_in_label_windows"]` 에 남긴다.
"""

from __future__ import annotations

import importlib.util
import time
from dataclasses import asdict, replace
from datetime import datetime, timedelta
from typing import Any, Mapping

from src.orchestration.run_sprint import NotRun

MODEL = "lstm-event-v1"
MIN_WINDOW_DAYS = 42   # churn_dl_compare.LABEL_WINDOW — fit_lstm 의 시간 분리 검사가 이 값으로 고정돼 있다
OBSERVATION_KEYS = ("start", "end", "run_id")
TREATMENT_NOTE = ("이 세계의 과거 구간으로 학습했다. 그 구간에 쿠폰 처치가 있었다면 「창 안 구매 없음」 라벨은 처치의 영향을 받은 "
                  "값이라, 무처치 이탈 확률을 배운 것이 아니다.")
OPTIMISTIC_NOTE = "validation_roc_auc 는 epoch 수를 이 점수로 고른 값이다(낙관적). 예측 시점의 적중은 따로 잰다."


def _aware(value: Any, name: str) -> datetime:
    if isinstance(value, bool) or not isinstance(value, datetime):
        raise TypeError(f"{name} 은 datetime 이어야 한다: {type(value).__name__}")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} 에 시간대가 없다 — 시간대 없는 시각은 받지 않는다")
    return value


def training_plan(at: datetime, window_days: int, lookback_days: int) -> dict[str, datetime]:
    """세 기준일과 각 입력 · 라벨 창. 순수 계산 — 누수 검사가 이 표를 본다."""
    at = _aware(at, "at")
    window, lookback = timedelta(days=window_days), timedelta(days=lookback_days)
    fit_at, select_at = at - 2 * window, at - window
    return {
        "fit_at": fit_at, "fit_input_start": fit_at - lookback, "fit_label_end": fit_at + window,
        "select_at": select_at, "select_input_start": select_at - lookback, "select_label_end": select_at + window,
        "predict_at": at, "predict_input_start": at - lookback,
        "history_needed_from": fit_at - lookback,
    }


def events_before(events: Any, cutoff: datetime) -> Any:
    """`cutoff` 이전 이벤트만 — 뒤 단계가 그 이후를 볼 길을 없앤다. 행을 바꾸지 않는다(같은 열 · 같은 값)."""
    stamps = events["timestamp"]
    if getattr(stamps.dt, "tz", None) is None:
        raise ValueError("이벤트 시각에 시간대가 없다 — 시간대 없는 시각으로 기준일과 견주지 않는다")
    return events.loc[stamps < cutoff]


def input_window(events: Any, origin: datetime, lookback_days: int) -> Any:
    """기준일의 시퀀스 입력 `[origin − lookback, origin)`. 시퀀스 생성기도 같은 창으로 다시 거른다 — 여기서는 미리 줄일 뿐이다."""
    stamps = events["timestamp"]
    return events.loc[(stamps >= origin - timedelta(days=lookback_days)) & (stamps < origin)]


def _require(observation: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not isinstance(observation, Mapping):
        raise NotRun("라벨 관측 근거(observation)가 없다 — 본선의 관측 창 · 실행 ID 없이 라벨을 만들지 않는다")
    absent = [key for key in OBSERVATION_KEYS if observation.get(key) in (None, "")]
    if absent:
        raise NotRun(f"라벨 관측 근거에 값이 없다: {absent}")
    return observation


def lstm_churn_scores(events: Any, at: datetime, *, seed: int, window_days: int = 42,
                      observation: Mapping[str, Any] | None = None, config: Any = None) -> tuple[Any, dict[str, Any]]:
    """`at` 시점 고객(그 전에 이벤트가 있던 고객)의 이탈 확률 Series 와 학습 기록 dict.

    events: 본선 이벤트(시간대 있는 `timestamp`). `at` 이후 행이 섞여 있어도 쓰지 않는다.
    seed: 학습 난수(0 ≤ seed < 2³²) — 설정의 seed 만 이 값으로 바꾼다.
    observation: 본선의 라벨 관측 근거(`run_sprint.outcome_observation` 의 반환과 같은 키 — start · end · run_id · rejected ·
      read_complete · purchase_generated). `build_outcomes` 가 이 근거로 라벨 창이 다 관측됐는지 판정한다.
    config: `DLConfig`(시험용). 없으면 `config/decision_dl.yaml`.
    """
    at = _aware(at, "at")
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2 ** 32:
        raise ValueError(f"seed 는 0 이상 2³² 미만의 정수여야 한다: {seed!r}")
    if isinstance(window_days, bool) or not isinstance(window_days, int) or window_days <= 0:
        raise ValueError(f"window_days 는 양의 정수여야 한다: {window_days!r}")
    if window_days < MIN_WINDOW_DAYS:
        raise NotRun(f"라벨 창 {window_days}일 — 기존 LSTM 학습 절차의 시간 분리 검사가 {MIN_WINDOW_DAYS}일 고정이라 그보다 짧게는 돌리지 않는다")
    if importlib.util.find_spec("torch") is None:
        raise NotRun("선택 의존성 torch 가 없다(requirements-ml.txt) — 딥러닝 예측을 돌리지 않았다")
    observation = _require(observation)

    import pandas as pd

    from src.decision.churn_lstm import fit_lstm, predict_lstm, refit_lstm
    from src.decision.churn_sequence import (SequenceContractError, SequenceCoverage, build_event_sequences,
                                             load_dl_config)
    from src.decision.features.sprint_table import build_outcomes, population

    cfg = replace(load_dl_config() if config is None else config, seed=seed)
    plan = training_plan(at, window_days, cfg.lookback_days)
    observed_from = pd.Timestamp(observation["start"])
    if observed_from.tzinfo is None:
        raise NotRun("라벨 관측 근거의 시작 시각에 시간대가 없다")
    if observed_from > plan["history_needed_from"]:
        have = (at - observed_from.to_pydatetime()).days
        raise NotRun(f"과거가 짧다 — 관측 {have}일, 필요한 것은 입력 {cfg.lookback_days}일 + 라벨 창 2 × {window_days}일 = "
                     f"{cfg.lookback_days + 2 * window_days}일")

    t0 = time.perf_counter()
    past = events_before(events, at)
    claim = SequenceCoverage(observation["start"], observation["end"], "complete", "simulator", str(observation["run_id"]),
                             f"lab main line · verify_event_run · {observation.get('root') or 'root 미표기'}")

    def batch(ids: Any, origin: datetime) -> Any:
        made = build_event_sequences(input_window(past, origin, cfg.lookback_days), list(ids), origin,
                                     coverage={cid: claim for cid in ids}, config=cfg)
        made.validate(for_model=True)
        return made

    def labels(origin: datetime) -> Any:
        # 학습과 같은 라벨 함수. 근거가 모자라면 ValueError — 다른 정의로 대신하지 않는다.
        frame = build_outcomes(past, origin, window_days=window_days, observation=observation)
        churn = frame["churn"]
        if churn.isna().any():
            raise NotRun(f"기준일 {origin.isoformat()} 의 라벨에 결손이 있다 — 결손을 0 으로 채우지 않는다")
        return churn.astype(int)

    try:
        y_fit, y_select = labels(plan["fit_at"]), labels(plan["select_at"])
        fit_batch, select_batch = batch(y_fit.index, plan["fit_at"]), batch(y_select.index, plan["select_at"])
        predict_ids = population(past, at)
        predict_batch = batch(predict_ids, at)
        t1 = time.perf_counter()
        selected = fit_lstm(fit_batch, y_fit, select_batch, y_select, config=cfg)
        final = refit_lstm(select_batch, y_select, selected)
        t2 = time.perf_counter()
        scores = predict_lstm(final, predict_batch).astype(float).rename("churn_proba")
        t3 = time.perf_counter()
    except SequenceContractError as error:
        raise NotRun(f"LSTM 입력 · 학습 계약 위반 — {error}") from error
    except ValueError as error:
        raise NotRun(f"라벨 또는 입력을 만들지 못했다 — {error}") from error

    label_window = past.loc[past["timestamp"] >= plan["fit_at"]]
    treated = (int(label_window.loc[label_window["treatment_id"].notna(), "customer_id"].nunique())
               if "treatment_id" in label_window.columns else None)
    best = selected.training["best_epoch"]
    info: dict[str, Any] = {
        "model": MODEL, "status": "ok", "seed": seed, "window_days": window_days,
        "origins": {key: value.isoformat() for key, value in plan.items()},
        "n_fit": int(len(y_fit)), "positive_rate_fit": float(y_fit.mean()),
        "n_select": int(len(y_select)), "positive_rate_select": float(y_select.mean()),
        "n_scored": int(len(scores)),
        "best_epoch": best, "epochs_run": selected.training["epochs_run"], "stop_reason": selected.training["stop_reason"],
        "validation_roc_auc": selected.training["history"][best - 1].get("validation_roc_auc"),
        "validation_note": OPTIMISTIC_NOTE,
        "seconds": {"sequences_and_labels": round(t1 - t0, 1), "fit_and_refit": round(t2 - t1, 1),
                    "predict": round(t3 - t2, 1), "total": round(t3 - t0, 1)},
        "config": {key: value for key, value in asdict(cfg).items() if key != "alpha_grid"},
        "torch": selected.training.get("torch"), "device": selected.training.get("device"),
        "treated_in_label_windows": treated, "note": TREATMENT_NOTE,
        "protocol": "기준일 at−2w 로 학습 · at−w 로 epoch 선택 · at−w 표본에 다시 맞춤 · at 예측 (DR-218-lstm-comparison 의 절차)",
    }
    return scores, info
