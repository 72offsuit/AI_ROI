"""개발 세계 검증 구간에서 이탈 예측 LSTM 을 기존 ML 과 나란히 재는 **참고 비교**(#218).

공식 세 모델 비교가 아니다 — 그 비교는 미실시로 남는다(DR-226 H4). 운영 모델을 바꾸지 않는다. 규칙은
``docs/decisions/MC-218-lstm-reference-comparison.md`` 의 「사전 고정」 절이 결과보다 먼저 정했다.

읽는 것(모두 한 개발 실행이 남긴 것):
- 결과 폴더의 ``split_roster.csv``(명부 — ``t_prior`` train · ``t1`` validation 역할만) · ``churn_eval.json``(기록된 ML 점수) ·
  ``run_meta.json``(기준일 · 이벤트 읽기 근거)
- Feature Store 의 ``labels_t_prior`` · ``labels_t1``(이탈 라벨), ML 재현용 ``features_t_prior`` · ``features_t1``
- 공개 이벤트 원본 ``<raw>/events/date=YYYY-MM-DD/`` — 각 기준일 앞 180일 구간의 날짜 폴더만

읽지 않는 것: 명부의 ``test`` · ``future_existing`` 역할(t2), 분기 원본, 모델 파일, 숨김 영역. **모델을 불러와 평가만 한
실행(``--load-models`` — 최종 평가 세계가 그 모양이다)은 거부한다.**

LSTM 은 ``src.decision.churn_lstm`` 을 그대로 쓴다(내부를 고치지 않는다). 두 가지로 잰다.
- ``strict``   학습 구간(t_prior) 안에서 80/20 으로 나눠 조기 종료한다. t1 검증 라벨은 학습 중 한 번도 쓰지 않는다 — **주 결과**.
- ``protocol`` #218 공통 시간 분할 합의 그대로 — t1 검증 ROC-AUC 로 epoch 를 고른다. 고른 자리에서 다시 잰 점수라 낙관적이다.

    python scripts/dl_reference_comparison.py --results <결과 폴더> --feature-store <Feature Store 폴더> \\
        --raw-root <raw/main> --run-id <RUN_ID> --out <새 출력 폴더>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
from dataclasses import asdict, replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

RECORD = "docs/decisions/MC-218-lstm-reference-comparison.md"
KIND = "dl-reference-comparison/v1"
TRAIN_ROLE, VALIDATION_ROLE = ("t_prior", "train"), ("t1", "validation")
INNER_STOP_FRACTION = 0.2
ML_REPRODUCTION_TOLERANCE = 1e-9
LEAK_AUC = 0.95
EVENT_COLUMNS = ["customer_id", "event_id", "timestamp", "event_type",
                 "service_version", "customer_version", "simulator_version", "random_seed"]
NOTICE = ("참고 비교(비공식) — 가상 고객 · 개발 세계 · 시간 순서 검증 1회. 공식 세 모델 비교는 미실시로 남고(DR-226 H4) "
          "운영 모델을 바꾸지 않는다")


class ReferenceError(ValueError):
    """참고 비교를 돌릴 수 없는 입력 — 조용히 줄이거나 바꾸지 않고 멈춘다."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def guard_development_run(run_meta: dict, run_id: str) -> None:
    """개발 실행만 받는다. 불러온 모델로 평가만 한 실행(최종 평가 세계)의 라벨은 쓰지 않는다."""
    if run_meta.get("run_id") != run_id:
        raise ReferenceError(f"run_meta 의 run_id({run_meta.get('run_id')!r})가 --run-id 와 다르다")
    requested = (run_meta.get("persistence") or {}).get("requested") or {}
    if requested.get("load_models"):
        raise ReferenceError("불러온 모델로 평가만 한 실행이다(--load-models) — 참고 비교는 모델을 학습한 개발 실행에서만 한다")


def select_cohorts(roster) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """명부에서 (t_prior, train) · (t1, validation) 고객만 고른다. 다른 역할은 읽지 않는다."""
    need = {"customer_id", "origin", "role", "observation_complete"}
    if not need <= set(roster.columns):
        raise ReferenceError(f"명부에 필요한 열이 없다: {sorted(need - set(roster.columns))}")
    picked = []
    for origin, role in (TRAIN_ROLE, VALIDATION_ROLE):
        rows = roster[(roster["origin"] == origin) & (roster["role"] == role)]
        ids = tuple(rows["customer_id"].astype(str))
        if not ids or len(set(ids)) != len(ids):
            raise ReferenceError(f"명부 {origin}/{role}: 고객이 없거나 중복된다")
        if not rows["observation_complete"].map(lambda v: v is True or str(v) == "True").all():
            raise ReferenceError(f"명부 {origin}/{role}: 관측이 완전하지 않은 고객이 있다 — 빼고 진행하지 않는다")
        picked.append(tuple(sorted(ids)))
    return picked[0], picked[1]


def inner_split(ids: tuple[str, ...], labels, seed: int, fraction: float = INNER_STOP_FRACTION):
    """학습 고객을 (적합, 조기 종료)로 나눈다 — 라벨 층화 · 고정 seed. 순서는 정렬한 고객 ID 기준이다."""
    import numpy as np
    from sklearn.model_selection import StratifiedShuffleSplit

    ordered = tuple(sorted(ids))
    y = np.asarray([int(labels[c]) for c in ordered])
    splitter = StratifiedShuffleSplit(n_splits=1, test_size=fraction, random_state=seed)
    fit_idx, stop_idx = next(splitter.split(np.zeros(len(ordered)), y))
    fit = tuple(ordered[i] for i in sorted(fit_idx))
    stop = tuple(ordered[i] for i in sorted(stop_idx))
    if set(fit) & set(stop) or set(fit) | set(stop) != set(ordered):
        raise ReferenceError("내부 분할이 고객을 겹치거나 빠뜨렸다")
    return fit, stop


def window_dates(index_time, lookback_days: int) -> list[str]:
    """[T0 − lookback, T0) 를 덮는 KST 날짜 폴더 이름. T0 가 자정이 아니면 T0 날짜도 넣는다."""
    import pandas as pd

    t0 = pd.Timestamp(index_time).tz_convert("Asia/Seoul")
    start = t0 - pd.Timedelta(days=lookback_days)
    last = t0 if t0 != t0.normalize() else t0 - pd.Timedelta(days=1)
    days = pd.date_range(start.normalize(), last.normalize(), freq="D")
    return [d.strftime("%Y-%m-%d") for d in days]


def load_window_events(raw_root: Path, index_time, lookback_days: int, ids):
    """기준일 앞 구간의 날짜 폴더만 읽어 시퀀스 입력 열 8개를 돌려준다. 시각은 로더와 같은 규칙으로 KST 로 바꾼다."""
    import pandas as pd

    from src.decision.observation_contract import read_event_part

    events_dir = Path(raw_root) / "events"
    if not events_dir.is_dir():
        raise ReferenceError(f"이벤트 폴더가 없다: {events_dir}")
    wanted = set(ids)
    frames, n_files, missing_days = [], 0, []
    for day in window_dates(index_time, lookback_days):
        parts = sorted(p for p in (events_dir / f"date={day}").glob("part-*") if p.suffix == ".parquet")
        if not parts:
            missing_days.append(day)
            continue
        for part in parts:
            frame = read_event_part(part).reindex(columns=EVENT_COLUMNS)
            frames.append(frame[frame["customer_id"].isin(wanted)])
            n_files += 1
    if missing_days:
        raise ReferenceError(f"구간 안에 이벤트 파일이 없는 날짜가 있다: {missing_days[:5]} … ({len(missing_days)}일)")
    events = pd.concat(frames, ignore_index=True)
    raw = events["timestamp"].astype("string")
    naive = raw.notna() & ~raw.str.contains(r"(?:Z|[+-]\d{2}:?\d{2})$", regex=True, na=False)
    if raw.isna().any() or naive.any():
        raise ReferenceError("timestamp 가 없거나 UTC 오프셋이 없는 이벤트가 있다")
    events["timestamp"] = pd.to_datetime(raw, utc=True, format="ISO8601").dt.tz_convert("Asia/Seoul")
    duplicates = int(events["event_id"].duplicated().sum())
    if duplicates:
        raise ReferenceError(f"구간 안에 중복 event_id {duplicates}건 — 검증된 읽기와 다르다")
    events.attrs["source_files"] = n_files
    return events


def build_batch(events, ids, index_time, coverage_claim: dict, config):
    """공개 모듈의 시퀀스 생성기를 그대로 부른다. 관측 근거는 실행 기록의 이벤트 읽기 검증에서 옮긴다."""
    from src.decision.churn_sequence import SequenceCoverage, build_event_sequences

    claim = SequenceCoverage(coverage_claim["start"], coverage_claim["end"], "complete", "simulator",
                             coverage_claim["run_id"], coverage_claim["evidence_ref"])
    batch = build_event_sequences(events, ids, index_time, coverage={cid: claim for cid in ids}, config=config)
    batch.validate(for_model=True)
    return batch


def batch_summary(batch) -> dict:
    meta = batch.metadata
    return {"n": len(batch.ids), "index_time": meta["index_time"], "window_start": meta["window_start"],
            "model_input_sha256": batch.model_input_sha256(), "rows_in_window": meta["rows_in_window"],
            "events_truncated": meta["events_truncated"],
            "customers_with_no_window_events": meta["customers_with_no_window_events"],
            "rows_before_window": meta["rows_before_window"], "rows_at_or_after_t0": meta["rows_at_or_after_t0"]}


def score_metrics(y, score) -> dict:
    """기록된 ML 지표와 같은 함수(리프트 · 보정)로 잰다. 유한하지 않은 점수는 거부한다."""
    import numpy as np
    from sklearn.metrics import average_precision_score, roc_auc_score

    from src.decision import churn

    y = np.asarray(y).astype(int)
    score = np.asarray(score, dtype=float)
    if len(y) != len(score) or not np.isfinite(score).all() or len(np.unique(y)) != 2:
        raise ReferenceError("점수가 유한하지 않거나 라벨이 한 값뿐이다")
    calibration = churn.calibration(y, score)
    return {"n": int(len(y)), "pos_rate": float(y.mean()), "roc_auc": float(roc_auc_score(y, score)),
            "pr_auc": float(average_precision_score(y, score)), "lift_at_20": churn.lift_at(y, score, 0.2),
            "brier": calibration["brier"], "ece": calibration["ece"]}


def auc_difference(y, reference, candidate) -> dict | None:
    """같은 고객의 두 점수 — DeLong 으로 ROC-AUC 차이(candidate − reference)와 95% 구간."""
    from src.decision import churn

    result = churn.delong(y, [reference, candidate])
    if result is None:
        return None
    aucs, cov = result
    diff = float(aucs[1] - aucs[0])
    var = float(cov[0, 0] + cov[1, 1] - 2 * cov[0, 1])
    half = 1.959963984540054 * math.sqrt(max(var, 0.0))
    return {"method": "DeLong(1988) · 같은 고객 · 95%", "diff": diff, "ci95": [diff - half, diff + half]}


def verdict(difference: dict | None, point_diff: float) -> dict:
    """사전 고정 판정 문장. 구간이 있으면 구간으로, 없으면 점 차이 ±0.005 로만 말한다."""
    if difference is not None:
        low, high = difference["ci95"]
        text = ("ML 이 높다" if high < 0 else "LSTM 이 높다" if low > 0 else "구분되지 않는다")
        return {"basis": "DeLong 95% 구간", "text": text}
    text = "ML 이 높다" if point_diff < -0.005 else "LSTM 이 높다" if point_diff > 0.005 else "비슷하다"
    return {"basis": "점 차이 ±0.005(구간 없음 — ML 고객별 점수를 재현하지 못했다)", "text": text}


def reproduce_ml(churn_eval: dict, feature_root: Path, train_ids, validation_ids, y_train, y_validation):
    """기록된 선택 모델을 기록된 설정으로 다시 적합해 고객별 점수를 얻는다. 기록 점수와 같을 때만 채택한다."""
    import numpy as np
    import pandas as pd
    from threadpoolctl import threadpool_limits

    from src.decision import churn, feature_store
    from src.decision.features.sprint_table import model_columns

    name, params, seed = churn_eval["best_proposed"], churn_eval.get("best_params") or {}, churn_eval["seed"]
    recorded = next(m for m in churn_eval["models"] if m["name"] == name)["temporal_validation"]["roc_auc"]
    xp_all = feature_store.read_table(feature_root, "features_t_prior")
    x1_all = feature_store.read_table(feature_root, "features_t1")
    columns = model_columns(xp_all)
    attempts = []
    for order in ("feature_table", "roster_sorted"):
        if order == "feature_table":
            xp = xp_all.loc[xp_all.index.isin(set(train_ids))]
            x1 = x1_all.loc[x1_all.index.isin(set(validation_ids))]
        else:
            xp, x1 = xp_all.loc[list(train_ids)], x1_all.loc[list(validation_ids)]
        yp = np.asarray([int(y_train[c]) for c in xp.index])
        yv = np.asarray([int(y_validation[c]) for c in x1.index])
        with threadpool_limits(limits=churn.N_THREADS, user_api="openmp"):
            result = churn.temporal_validation(name, params, x1[columns].astype(float), yv, seed,
                                               (xp[columns].astype(float), yp))
        gap = abs(result["roc_auc"] - recorded)
        attempts.append({"row_order": order, "roc_auc": result["roc_auc"], "abs_gap": gap})
        if gap <= ML_REPRODUCTION_TOLERANCE:
            score = pd.Series(result["_predictions"]["score"], index=x1.index, dtype=float)
            return {"status": "reproduced", "name": name, "params": params, "seed": seed, "recorded_roc_auc": recorded,
                    "tolerance": ML_REPRODUCTION_TOLERANCE, "attempts": attempts}, score
    return {"status": "not_reproduced", "name": name, "params": params, "seed": seed, "recorded_roc_auc": recorded,
            "tolerance": ML_REPRODUCTION_TOLERANCE, "attempts": attempts,
            "reason": "다시 적합한 점수가 기록과 다르다 — 고객별 ML 점수를 쓰지 않는다"}, None


def training_summary(model) -> dict:
    log = model.training
    return {key: log[key] for key in ("epochs_run", "best_epoch", "stopped_early", "stop_reason", "selection_metric",
                                      "wall_seconds", "cpu_seconds", "split_scope", "seed", "torch", "python")}


def run_reference(*, results: Path, feature_root: Path, raw_root: Path, run_id: str, out: Path,
                  config=None, seeds: tuple[int, ...] | None = None, reproduce: bool = True, log=print) -> dict:
    import numpy as np
    import pandas as pd

    from src.decision import feature_store
    from src.decision.churn_dl_compare import LABEL_WINDOW
    from src.decision.churn_lstm import fit_lstm, predict_lstm, save_lstm
    from src.decision.churn_sequence import id_hash, load_dl_config

    results, feature_root, raw_root, out = Path(results), Path(feature_root), Path(raw_root), Path(out)
    if out.exists():
        raise ReferenceError(f"출력 폴더가 이미 있다: {out} — 덮어쓰지 않는다")
    for inside in (results, feature_root, raw_root):
        if inside.resolve() == out.resolve() or inside.resolve() in out.resolve().parents:
            raise ReferenceError("출력 폴더를 입력 폴더 안에 둘 수 없다")
    config = load_dl_config() if config is None else config
    seeds = (config.seed,) if seeds is None else tuple(seeds)
    if seeds[0] != config.seed:
        raise ReferenceError("첫 seed 는 설정 파일의 seed(주 결과)여야 한다")

    run_meta = json.loads((results / "run_meta.json").read_text(encoding="utf-8"))
    guard_development_run(run_meta, run_id)
    churn_eval = json.loads((results / "churn_eval.json").read_text(encoding="utf-8"))
    roster = pd.read_csv(results / "split_roster.csv")
    train_ids, validation_ids = select_cohorts(roster)

    origins = run_meta["split_roster"]["origins"]
    t_prior = pd.Timestamp(origins["t_prior"]["index_time"])
    t1 = pd.Timestamp(run_meta["timeline"]["t1"])
    world_start = pd.Timestamp(run_meta["timeline"]["start"])
    if t_prior + LABEL_WINDOW > t1:
        raise ReferenceError("t_prior 라벨 구간이 t1 을 넘는다 — 시간 순서 검증이 아니다")
    read = (run_meta.get("event_read_evidence") or {}).get("t1") or {}
    if read.get("status") != "ok" or read.get("rejected") != 0 or not read.get("run_id"):
        raise ReferenceError("t1 이벤트 읽기 검증 근거가 ok 가 아니다 — 관측 완전성을 주장할 수 없다")
    claim = {"start": world_start.isoformat(), "end": t1.isoformat(), "run_id": read["run_id"],
             "evidence_ref": f"run_meta.json#event_read_evidence.t1 · {run_id}"}

    labels_prior = feature_store.read_table(feature_root, "labels_t_prior")["churn"]
    labels_t1 = feature_store.read_table(feature_root, "labels_t1")["churn"]
    y_train = labels_prior.loc[list(train_ids)]
    y_validation = labels_t1.loc[list(validation_ids)]
    if y_train.isna().any() or y_validation.isna().any():
        raise ReferenceError("명부 고객의 라벨이 비어 있다 — 0 으로 채우지 않는다")
    fit_ids, stop_ids = inner_split(train_ids, y_train, config.seed)

    started = time.perf_counter()
    log(f"[1/5] 이벤트 읽기 — t_prior {t_prior.date()} · t1 {t1.date()} 앞 {config.lookback_days}일")
    events_prior = load_window_events(raw_root, t_prior, config.lookback_days, train_ids)
    events_t1 = load_window_events(raw_root, t1, config.lookback_days, validation_ids)
    log(f"      t_prior 구간 {len(events_prior):,}행 · t1 구간 {len(events_t1):,}행 ({time.perf_counter() - started:.0f}s)")

    log("[2/5] 시퀀스 만들기")
    batches = {"prior_full": build_batch(events_prior, train_ids, t_prior, claim, config),
               "prior_fit": build_batch(events_prior, fit_ids, t_prior, claim, config),
               "prior_stop": build_batch(events_prior, stop_ids, t_prior, claim, config),
               "t1_validation": build_batch(events_t1, validation_ids, t1, claim, config)}
    del events_prior, events_t1
    log(f"      끝 ({time.perf_counter() - started:.0f}s)")

    y_val = y_validation.astype(int)
    ml_report, ml_score = ({"status": "not_run", "reason": "--no-ml-reproduction"}, None)
    if reproduce:
        log("[3/5] 기록된 ML 선택 모델 재현")
        ml_report, ml_score = reproduce_ml(churn_eval, feature_root, train_ids, validation_ids, y_train, y_validation)
        log(f"      {ml_report['status']} — {ml_report['attempts']}")

    out.mkdir(parents=True)
    lstm, predictions = {"strict": {}, "protocol": {}}, {}
    for seed in seeds:
        cfg = replace(config, seed=seed)
        log(f"[4/5] LSTM 학습 seed {seed} — strict(학습 구간 안 조기 종료)")
        strict = fit_lstm(batches["prior_fit"], y_train.loc[list(fit_ids)],
                          batches["prior_stop"], y_train.loc[list(stop_ids)], config=cfg)
        strict_score = predict_lstm(strict, batches["t1_validation"]).astype(float).loc[list(validation_ids)]
        lstm["strict"][str(seed)] = {**score_metrics(y_val.to_numpy(), strict_score.to_numpy()),
                                     "n_fit": len(fit_ids), "n_stop": len(stop_ids), "training": training_summary(strict)}
        save_lstm(strict, out / "models" / f"lstm_strict_seed{seed}")
        log(f"      strict 검증 ROC-AUC {lstm['strict'][str(seed)]['roc_auc']:.4f} "
            f"(epoch {strict.training['best_epoch']}/{strict.training['epochs_run']}, {strict.training['wall_seconds']:.0f}s)")
        log(f"      LSTM 학습 seed {seed} — protocol(t1 검증 ROC-AUC 로 epoch 선택)")
        protocol = fit_lstm(batches["prior_full"], y_train, batches["t1_validation"], y_validation, config=cfg)
        protocol_score = predict_lstm(protocol, batches["t1_validation"]).astype(float).loc[list(validation_ids)]
        lstm["protocol"][str(seed)] = {**score_metrics(y_val.to_numpy(), protocol_score.to_numpy()),
                                       "n_fit": len(train_ids), "training": training_summary(protocol),
                                       "optimistic": "epoch 를 이 검증 점수로 골랐다"}
        save_lstm(protocol, out / "models" / f"lstm_protocol_seed{seed}")
        log(f"      protocol 검증 ROC-AUC {lstm['protocol'][str(seed)]['roc_auc']:.4f} "
            f"(epoch {protocol.training['best_epoch']}/{protocol.training['epochs_run']}, {protocol.training['wall_seconds']:.0f}s)")
        predictions[f"lstm_strict_seed{seed}"] = strict_score
        predictions[f"lstm_protocol_seed{seed}"] = protocol_score

    log("[5/5] 비교 정리")
    primary_key = f"lstm_strict_seed{config.seed}"
    primary = lstm["strict"][str(config.seed)]
    recorded = {m["name"]: {"kind": m["kind"], **{k: m["temporal_validation"].get(k) for k in
                                                  ("roc_auc", "pr_auc", "lift_at_20", "brier", "ece", "n_train", "n_valid")}}
                for m in churn_eval["models"] if m.get("temporal_validation")}
    chosen = churn_eval["best_proposed"]
    same_population = {"n_recorded": recorded[chosen]["n_valid"], "n_here": len(validation_ids),
                       "pos_rate_recorded": churn_eval.get("pos_rate"), "pos_rate_here": float(y_val.mean())}
    same_population["same_counts"] = (same_population["n_recorded"] == same_population["n_here"]
                                      and math.isclose(same_population["pos_rate_recorded"] or float("nan"),
                                                       same_population["pos_rate_here"], rel_tol=0, abs_tol=1e-12))
    difference = ensemble = None
    if ml_score is not None:
        ml_aligned = ml_score.loc[list(validation_ids)]
        predictions[f"ml_{chosen}"] = ml_aligned
        difference = auc_difference(y_val.to_numpy(), ml_aligned.to_numpy(), predictions[primary_key].to_numpy())
        mean_score = (ml_aligned.to_numpy(dtype=float) + predictions[primary_key].to_numpy(dtype=float)) / 2.0
        ensemble = {"rule": "ML 선택 모델과 LSTM(strict · 주 seed) 확률의 단순 평균 — 가중 0.5 고정, 고르지 않는다",
                    **score_metrics(y_val.to_numpy(), mean_score),
                    "vs_ml": auc_difference(y_val.to_numpy(), ml_aligned.to_numpy(), mean_score)}
        predictions["ensemble_mean"] = pd.Series(mean_score, index=ml_aligned.index)
    top = max([primary["roc_auc"], *(v["roc_auc"] for v in lstm["protocol"].values()),
               *([ensemble["roc_auc"]] if ensemble else [])])
    if top > LEAK_AUC:
        raise ReferenceError(f"검증 ROC-AUC {top:.3f} > {LEAK_AUC} — 누수를 먼저 조사한다(결과를 쓰지 않는다)")

    frame = pd.DataFrame(predictions).loc[list(validation_ids)]
    frame.index.name = "customer_id"
    frame.to_csv(out / "validation_predictions.csv")
    report = {
        "kind": KIND, "official": False, "notice": NOTICE, "record": RECORD, "run_id": run_id,
        "world_seed": run_meta.get("seed"),
        "origins": {"t_prior": t_prior.isoformat(), "t1": t1.isoformat(), "label_window_days": LABEL_WINDOW.days},
        "cohorts": {"train": {"n": len(train_ids), "pos_rate": float(y_train.astype(int).mean()), "ids_sha256": id_hash(train_ids)},
                    "validation": {"n": len(validation_ids), "pos_rate": float(y_val.mean()), "ids_sha256": id_hash(validation_ids)},
                    "inner_split": {"rule": f"학습 고객을 라벨 층화 {1 - INNER_STOP_FRACTION:.0%}/{INNER_STOP_FRACTION:.0%} · seed {config.seed}",
                                    "n_fit": len(fit_ids), "n_stop": len(stop_ids)}},
        "roles_read": [list(TRAIN_ROLE), list(VALIDATION_ROLE)], "test_accesses": 0, "final_holdout_used": False,
        "coverage_claim": claim, "config": {**asdict(config), "alpha_grid": list(config.alpha_grid)}, "seeds": list(seeds),
        "inputs": {"split_roster.csv": sha256_file(results / "split_roster.csv"),
                   "churn_eval.json": sha256_file(results / "churn_eval.json"),
                   "run_meta.json": sha256_file(results / "run_meta.json"),
                   "feature_store_manifest": sha256_file(feature_root / feature_store.MANIFEST),
                   "script": sha256_file(Path(__file__)),
                   "record": sha256_file(ROOT / RECORD) if (ROOT / RECORD).exists() else None,
                   "dl_config": sha256_file(ROOT / "config" / "decision_dl.yaml")},
        "sequences": {name: batch_summary(batch) for name, batch in batches.items()},
        "ml_recorded": recorded, "ml_selected": chosen, "ml_reproduction": {k: v for k, v in ml_report.items()},
        "same_validation_population": same_population,
        "lstm": lstm, "primary": {"model": primary_key, "roc_auc": primary["roc_auc"]},
        "difference_lstm_minus_ml": difference,
        "point_difference_lstm_minus_ml": primary["roc_auc"] - recorded[chosen]["roc_auc"],
        "ensemble_fixed_mean": ensemble,
        "wall_seconds_total": time.perf_counter() - started,
    }
    report["verdict"] = verdict(difference, report["point_difference_lstm_minus_ml"])
    (out / "dl_reference_comparison.json").write_text(
        json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf-8")
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="개발 세계 검증 구간의 LSTM 대 ML 참고 비교(#218, 비공식)")
    parser.add_argument("--results", type=Path, required=True, help="개발 실행의 결과 폴더")
    parser.add_argument("--feature-store", type=Path, required=True, help="같은 실행의 Feature Store 폴더")
    parser.add_argument("--raw-root", type=Path, required=True, help="같은 실행의 공개 이벤트 원본(raw/main)")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--out", type=Path, required=True, help="새 출력 폴더(있으면 멈춘다)")
    parser.add_argument("--extra-seeds", type=int, nargs="*", default=[],
                        help="흔들림 확인용 추가 seed — 주 결과(설정 파일 seed)를 바꾸지 않는다")
    parser.add_argument("--no-ml-reproduction", action="store_true")
    args = parser.parse_args(argv)
    from src.decision.churn_sequence import load_dl_config

    config = load_dl_config()
    try:
        report = run_reference(results=args.results, feature_root=args.feature_store, raw_root=args.raw_root,
                               run_id=args.run_id, out=args.out, config=config,
                               seeds=(config.seed, *args.extra_seeds), reproduce=not args.no_ml_reproduction)
    except ReferenceError as exc:
        print(f"중단: {exc}", file=sys.stderr)
        return 1
    primary = report["primary"]
    print(f"{report['notice']}\n주 결과 {primary['model']} ROC-AUC {primary['roc_auc']:.4f} · "
          f"ML({report['ml_selected']}) 기록 {report['ml_recorded'][report['ml_selected']]['roc_auc']:.4f} · "
          f"판정 「{report['verdict']['text']}」({report['verdict']['basis']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
