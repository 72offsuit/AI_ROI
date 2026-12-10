"""순서 · 여정 Feature 를 더하면 이탈 예측이 달라지는가 — 개발 실행 검증 구간의 **참고 비교** (SRS FE-006 · FE-008).

    python -m src.decision.features.sequence_journey_compare --results <results/sprint-v0/RUN_ID> \\
        --feature-store <data/processed/RUN_ID> --out <비교.json>

**판정 · 모델 선택에 쓰지 않는다.** 딥러닝 참고 비교(`scripts/dl_reference_comparison.py`)와 같은 자리에서 같은 방식으로 한 번 잰다.
저장된 모델을 읽거나 바꾸지 않고, 여기서 적합한 모델은 메모리에만 있다가 버린다. 규칙은 결과를 보기 전에
`docs/decisions/DR-D1-sequence-journey-features.md` 의 「참고 비교 — 미리 정한 것」 절에 적었다.

무엇을 견주나
  - 같은 모델 종류 · 같은 설정 · 같은 seed(실행이 `churn_eval.json` 에 기록한 `best_proposed` · `best_params` · `seed`)를
    **앞 기준일(t_prior)의 학습 역할 고객**으로 적합해 **뒤 기준일(t1)의 검증 역할 고객**에서 잰다. 입력만 다르다:
    기존 Feature · 기존 + 순서 · 기존 + 여정 · 기존 + 순서 + 여정.
  - 더하는 Feature 는 각 고객의 **자기 기준일 전** 기록으로 계산한다 — 학습 고객은 t_prior 전, 검증 고객은 t1 전. 순서 표현의 축과
    군집 중심은 학습 고객만으로 정한다. 여정 Feature 가 없는 고객(가입 시점 모름)은 결측으로 넣는다(모델의 전처리가 결측 표시 열을 만든다).
  - 지표는 ROC-AUC, 차이의 구간은 같은 고객의 두 점수에 대한 DeLong 95%. 여정 값이 있는 검증 고객만 따로도 잰다.

멈추는 경우: 개발 실행이 아니다(불러온 모델 실행 — 최종 평가 세계가 그 모양이다) · 기존 Feature 로 다시 적합한 점수가 기록과 다르다 ·
어느 점수든 ROC-AUC 가 0.95 를 넘는다(누수 의심 — 결과를 내지 않는다).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

from src.decision.cohort_report import Stop, read_roster_frame, read_run, verify_signups, verify_stream
from src.decision.features import journey_features as jf
from src.decision.features import sequence_features as sf
from src.decision.features.sequence_journey_report import _last, read_events

BASE = "base"
SETS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (BASE, "기존 Feature", ()),
    ("base_sequence", "기존 + 순서 Feature 2종", ("sequence",)),
    ("base_journey", "기존 + 여정 Feature 4종", ("journey",)),
    ("base_sequence_journey", "기존 + 순서 2종 + 여정 4종", ("sequence", "journey")),
)
LEAK_AUC = 0.95
REPRODUCTION_TOLERANCE = 1e-9
STAGE_CODE = {name: float(i) for i, name in enumerate(jf.STAGES)}
NOTE = ("참고 비교 1회 — 판정 · 모델 선택에 쓰지 않는다. 개발 세계의 검증 구간에서 쟀고 최종 평가 세계 · 공식 시험 고객은 쓰지 않았다. "
        "저장된 모델은 그대로다. 가상 고객의 시뮬레이션 기록이다.")


def sequence_columns(recent: sf.RecentEvents, vectors: np.ndarray, clusters: sf.PatternClusters) -> pd.DataFrame:
    """순서 Feature 2종을 모델 입력 열로 — 표현 8칸과 군집 지시 열. 이벤트가 없는 고객은 전부 결측이다."""
    label = clusters.assign(vectors)
    has = recent.lengths > 0
    data = {f"seq_emb_{j}": np.where(has, vectors[:, j].astype(float), np.nan) for j in range(vectors.shape[1])}
    for c in range(len(clusters.centers)):
        data[f"seq_cluster_P{c}"] = np.where(has, (label == c).astype(float), np.nan)
    return pd.DataFrame(data, index=pd.Index(recent.customer_ids, name="customer_id"))


def journey_columns(journey: pd.DataFrame) -> pd.DataFrame:
    """여정 Feature 4종을 모델 입력 열로 — 단계는 순서 있는 수(가입 0 … 충성 3). 값이 없는 고객은 결측 그대로다."""
    out = pd.DataFrame({
        "journey_stage_code": journey["current_journey_stage"].map(STAGE_CODE).astype(float),
        "journey_days_in_stage": journey["days_in_current_stage"].astype(float),
        "journey_days_signup_to_first_purchase": journey["days_signup_to_first_purchase"].astype("Float64").astype(float),
        "journey_repurchase_count": journey["repurchase_count"].astype("Float64").astype(float),
    }, index=journey.index)
    return out


def _auc_diff(y: np.ndarray, reference: np.ndarray, candidate: np.ndarray) -> dict[str, Any] | None:
    from src.decision import churn

    result = churn.delong(y, [reference, candidate])
    if result is None:
        return None
    aucs, cov = result
    diff = float(aucs[1] - aucs[0])
    half = 1.959963984540054 * math.sqrt(max(float(cov[0, 0] + cov[1, 1] - 2 * cov[0, 1]), 0.0))
    low, high = diff - half, diff + half
    text = "더한 쪽이 높다" if low > 0 else "기존 Feature 쪽이 높다" if high < 0 else "구분되지 않는다"
    return {"method": "DeLong(1988) · 같은 고객 · 95%", "diff": diff, "ci95": [low, high], "verdict": text}


def _metrics(y: np.ndarray, score: np.ndarray) -> dict[str, Any]:
    from sklearn.metrics import average_precision_score, roc_auc_score

    if len(np.unique(y)) != 2:
        return {"n": int(len(y)), "pos_rate": float(np.mean(y)) if len(y) else None, "roc_auc": None, "pr_auc": None,
                "reason": "라벨이 한 값뿐이라 잴 수 없다"}
    return {"n": int(len(y)), "pos_rate": float(np.mean(y)), "roc_auc": float(roc_auc_score(y, score)),
            "pr_auc": float(average_precision_score(y, score))}


def reference_comparison(x_train: pd.DataFrame, y_train: np.ndarray, x_valid: pd.DataFrame, y_valid: np.ndarray,
                         extra_train: Mapping[str, pd.DataFrame], extra_valid: Mapping[str, pd.DataFrame], *,
                         name: str, params: Mapping[str, Any], seed: int, journey_known: np.ndarray) -> dict[str, Any]:
    """입력만 바꿔 같은 모델을 네 번 적합하고 검증 고객에서 견준다. 행 순서는 ``x_train`` · ``x_valid`` 그대로다.

    ``journey_known`` — 검증 고객 가운데 여정 값이 있는 고객(같은 순서의 참 · 거짓). 그 고객만의 지표를 따로 낸다.
    """
    from threadpoolctl import threadpool_limits

    from src.decision import churn

    y_train, y_valid = np.asarray(y_train).astype(int), np.asarray(y_valid).astype(int)
    known = np.asarray(journey_known, dtype=bool)
    for key, frame in list(extra_train.items()) + list(extra_valid.items()):
        if frame.isna().all(axis=None):
            raise Stop(f"{key} Feature 가 전부 결측이다 — 비교할 것이 없다")
    scores: dict[str, np.ndarray] = {}
    rows: list[dict[str, Any]] = []
    for key, title, parts in SETS:
        xt = pd.concat([x_train] + [extra_train[p].reindex(x_train.index) for p in parts], axis=1).astype(float)
        xv = pd.concat([x_valid] + [extra_valid[p].reindex(x_valid.index) for p in parts], axis=1).astype(float)
        with threadpool_limits(limits=churn.N_THREADS, user_api="openmp"):
            result = churn.temporal_validation(name, dict(params), xv, y_valid, seed, (xt, y_train))
        scores[key] = np.asarray(result["_predictions"]["score"], dtype=float)
        rows.append({"set": key, "title": title, "n_features": int(xt.shape[1]), "all": _metrics(y_valid, scores[key]),
                     "journey_known": _metrics(y_valid[known], scores[key][known])})
    leaks = {row["set"]: row[scope]["roc_auc"] for row in rows for scope in ("all", "journey_known")
             if row[scope]["roc_auc"] is not None and row[scope]["roc_auc"] > LEAK_AUC}
    if leaks:
        raise Stop(f"ROC-AUC 가 {LEAK_AUC} 를 넘는다 — 누수를 의심해 결과를 내지 않는다: {leaks}")
    for row in rows:
        if row["set"] == BASE:
            continue
        row["all"]["vs_base"] = _auc_diff(y_valid, scores[BASE], scores[row["set"]])
        row["journey_known"]["vs_base"] = (None if row["journey_known"]["roc_auc"] is None
                                           else _auc_diff(y_valid[known], scores[BASE][known], scores[row["set"]][known]))
    return {"model": {"name": name, "params": dict(params), "seed": seed}, "n_train": int(len(y_train)),
            "n_validation": int(len(y_valid)), "n_validation_journey_known": int(known.sum()), "rows": rows}


def _cover(frame: pd.DataFrame, ids: list[str], name: str) -> pd.DataFrame:
    if not frame.index.is_unique:
        raise Stop(f"{name}: 고객 ID 가 중복된다")
    missing = sorted(set(ids) - set(frame.index))
    if missing:
        raise Stop(f"{name}: 명부 고객 {len(missing)}명의 행이 없다 — 빼고 적합하지 않는다")
    return frame.loc[frame.index.isin(set(ids))]


def build(results: Path, feature_root: Path) -> dict[str, Any]:
    from src.decision import feature_store
    from src.decision.features.sprint_table import model_columns
    from src.measurement import exchange
    from src.measurement.sink import EventSource

    ctx = read_run(results)
    meta, t1 = ctx["meta"], ctx["t1"]
    requested = (meta.get("persistence") or {}).get("requested")
    if not isinstance(requested, Mapping) or "load_models" not in requested or requested["load_models"] is not None:
        raise Stop("개발 실행이 아니다(모델을 불러온 실행이거나 그 기록이 없다) — 최종 평가 세계에는 돌리지 않는다")
    churn_eval = json.loads((results / "churn_eval.json").read_text(encoding="utf-8"))
    if churn_eval.get("run_id") != ctx["run_id"]:
        raise Stop("churn_eval.json 의 run_id 가 실행 기록과 다르다")
    name, params, seed = churn_eval.get("best_proposed"), churn_eval.get("best_params"), churn_eval.get("seed")
    if not isinstance(name, str) or not isinstance(params, dict) or type(seed) is not int:
        raise Stop("churn_eval.json 에 best_proposed · best_params · seed 기록이 없다 — 어떤 설정으로 적합했는지 알 수 없다")
    recorded = next(m for m in churn_eval["models"] if m.get("name") == name)["temporal_validation"]["roc_auc"]

    origin = ((meta.get("split_roster") or {}).get("origins") or {}).get("t_prior") or {}
    if not isinstance(origin.get("index_time"), str):
        raise Stop("run_meta.split_roster.origins.t_prior.index_time 이 없다")
    t_prior = pd.Timestamp(origin["index_time"]).tz_convert("Asia/Seoul")
    roster = read_roster_frame(results, meta)
    train = sorted(roster.loc[(roster["origin"] == "t_prior") & (roster["role"] == "train"), "customer_id"])
    valid = sorted(roster.loc[(roster["origin"] == "t1") & (roster["role"] == "validation"), "customer_id"])

    tables = (meta.get("split_roster") or {}).get("feature_store") or {}
    frames = {}
    for table in ("features_t_prior", "labels_t_prior", "features_t1", "labels_t1"):
        record = tables.get(table) or {}
        if record.get("status") != "ok":
            raise Stop(f"실행 기록에 {table} 표가 ok 로 남아 있지 않다")
        frames[table] = feature_store.read_table(feature_root, table)     # 파일 · 값의 지문을 manifest 와 대조한다
        if len(frames[table]) != record.get("rows"):
            raise Stop(f"{table}: 행 수가 실행 기록과 다르다")
    x_train = _cover(frames["features_t_prior"], train, "features_t_prior")
    x_valid = _cover(frames["features_t1"], valid, "features_t1")
    columns = model_columns(frames["features_t_prior"])
    y_train = frames["labels_t_prior"]["churn"].reindex(x_train.index)
    y_valid = frames["labels_t1"]["churn"].reindex(x_valid.index)
    if y_train.isna().any() or y_valid.isna().any():
        raise Stop("라벨이 없는 명부 고객이 있다")

    bundle = exchange.read_exchange(exchange.default_roots(ctx["main_root"])[EventSource.SIMULATOR], EventSource.SIMULATOR)
    if bundle is None or not bundle.signup_dates:
        raise Stop("본선 교환 묶음의 고객 명부(가입일)가 없다")
    signups = {str(c): d for c, d in bundle.signup_dates.items()}
    link = verify_signups(signups, bundle.generated_at, ctx, results)
    audit = verify_stream(ctx["main_root"], ctx["main_evidence"])
    cohort = set(train) | set(valid)
    read = read_events(ctx["main_root"], audit["fingerprints"], until=t1, customers=cohort, sequence_customers=cohort)

    # 순서 Feature — 축 · 중심은 학습 고객의 t_prior 전 기록으로만.
    recent_train = sf.recent_event_tokens(_last(read["events"], train, t_prior, sf.SEQUENCE_LENGTH), train, t_prior)
    profile_train = sf.sequence_profile(recent_train)
    embedding = sf.SequenceEmbedding.fit(profile_train)
    vectors_train = embedding.transform(profile_train)
    clusters = sf.PatternClusters.fit(vectors_train)
    recent_valid = sf.recent_event_tokens(_last(read["events"], valid, t1, sf.SEQUENCE_LENGTH), valid, t1)
    vectors_valid = embedding.transform(sf.sequence_profile(recent_valid))
    unlisted = sorted(cohort - set(signups))
    if unlisted:
        raise Stop(f"가입일 명부에 없는 명부 고객이 {len(unlisted)}명 있다")
    # 여정 Feature — 각자의 기준일 전 주문으로.
    journey_train = jf.journey_features({c: signups[c] for c in train}, read["purchases"], ctx["start"], t_prior)
    journey_valid = jf.journey_features({c: signups[c] for c in valid}, read["purchases"], ctx["start"], t1)
    known_valid = (journey_valid["journey_status"].reindex(x_valid.index) == jf.STATUS_OK).to_numpy()

    comparison = reference_comparison(
        x_train[columns], y_train.to_numpy(), x_valid[columns], y_valid.to_numpy(),
        {"sequence": sequence_columns(recent_train, vectors_train, clusters), "journey": journey_columns(journey_train)},
        {"sequence": sequence_columns(recent_valid, vectors_valid, clusters), "journey": journey_columns(journey_valid)},
        name=name, params=params, seed=seed, journey_known=known_valid)
    base_auc = comparison["rows"][0]["all"]["roc_auc"]
    gap = abs(base_auc - recorded)
    if gap > REPRODUCTION_TOLERANCE:
        raise Stop(f"기존 Feature 로 다시 적합한 ROC-AUC({base_auc})가 기록({recorded})과 다르다 — 같은 조건의 비교가 아니다")
    return {
        "run_id": ctx["run_id"], "kind": "sequence-journey-reference-comparison/v1", "note": NOTE,
        "record": "docs/decisions/DR-D1-sequence-journey-features.md",
        "timeline": {"t_prior": t_prior.isoformat(), "t1": t1.isoformat()},
        "inputs": {"main": {"verified_run_ids": audit["verified_run_ids"], "n_files_read": read["n_files_read"]},
                   "feature_store": "features · labels 의 t_prior · t1 표(manifest 지문과 같음)",
                   "signups_run_link": link["status"],
                   "journey_coverage": {"train": jf.coverage(journey_train), "validation": jf.coverage(journey_valid)}},
        "baseline_reproduction": {"recorded_roc_auc": recorded, "refit_roc_auc": base_auc, "abs_gap": gap},
        **comparison,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.decision.features.sequence_journey_compare",
                                     description="순서 · 여정 Feature 를 더한 참고 비교(개발 실행 검증 구간 — 판정에 쓰지 않는다)")
    parser.add_argument("--results", required=True, type=Path)
    parser.add_argument("--feature-store", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        summary = build(args.results.resolve(), args.feature_store.resolve())
    except Stop as error:
        print(f"실행하지 않았다: {error}", file=sys.stderr)
        return 3
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"run_id": summary["run_id"], "out": str(args.out)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
