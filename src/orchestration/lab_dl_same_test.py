"""처음 보는 실험실 세계에서 지금 모델(저장된 hist_gb)과 딥러닝(LSTM)을 **같은 시험 고객**으로 견준다 — SRS DL-005.

    python -m src.orchestration.lab_dl_same_test predict  --world W-… --out <예측 폴더>
    python -m src.orchestration.lab_dl_same_test evaluate --world W-… --predictions <예측 폴더> --out <결과 폴더>

왜 두 단계인가
  기존 참고 비교(MC-218-lstm-reference-comparison)는 개발 세계의 **검증** 고객에서 쟀다. 공식 시험에서의 비교는 「결과 전에
  확정했다는 증거가 없어」 하지 않았다(DR-226 H4). 여기서는 그 증거를 순서로 만든다.

  predict   과거 기간만 만든 세계의 지금 시각 T 에서 두 모델의 떠날 확률을 Eligible 고객마다 매겨 파일과 지문으로 굳힌다.
            이때 그 세계에는 [T, T+42일) 의 기록이 **아직 없다** — 결과를 볼 수 없는 시점이다. 세계가 이미 시간을 보냈으면 거절한다.
  evaluate  그 세계를 처치 없이 42일 보낸 뒤, 굳혀 둔 예측(지문 대조)을 실제(42일 동안 구매 없음)와 견준다. 한 목적지에 한 번만.

지키는 것
  - 최종 평가 세계 · 과제 공식 시험 고객 · Final Holdout 은 읽지 않는다. 실험실 엔진이 만든 새 세계만 쓴다.
  - 저장 모델을 다시 학습하거나 쓰지 않는다(읽기만). 딥러닝은 실험실의 기존 선택지(`lab_dl.lstm_churn_scores`)를 그대로 부른다 —
    이 세계의 T 이전 기록만으로 학습한다. 모델 · 라벨 · 시퀀스 로직은 이 파일에 없다.
  - 모집단 · 라벨은 정식 실행과 같은 함수(Eligible 판정 · `build_outcomes`)다. 라벨에 결손이 있으면 0 으로 채우지 않고 멈춘다.
  - 가르는 규칙은 결과 전에 정했다(DR-218-dl-same-test): 같은 고객의 DeLong 95% 구간(LSTM − 지금 모델)이 전부 0 아래면
    「지금 모델이 높다」, 전부 0 위면 「LSTM 이 높다」, 0 을 포함하면 「구분되지 않는다」. 단순 평균은 가중 0.5 고정이다.
  - 어느 ROC-AUC 든 0.95 를 넘으면 결과를 내지 않고 멈춘다(누수부터 조사 — 프로젝트 공통 기준).
  - 이 결과로 운영 모델 · 임계 · 전략 · 예산을 고르지 않는다. 탐색용 세계의 1회 결과다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Mapping, Sequence

from src.measurement.timeparse import parse_datetime

KIND = "dl_same_test"
WINDOW_DAYS = 42
LSTM_SEED = 42                # config/decision_dl.yaml 의 seed 와 같다 — 결과를 보고 바꾸지 않는다
MEAN_WEIGHT = 0.5             # 단순 평균(참고) — 고르지 않는다
LEAK_AUC = 0.95
TOP_SHARE = 0.2
RULE = ("같은 고객의 DeLong 95% 구간(LSTM − 지금 모델): 전부 0 아래 → 지금 모델이 높다 · 전부 0 위 → LSTM 이 높다 · "
        "0 을 포함 → 구분되지 않는다")
NOTE = ("탐색용 세계 — 가상 고객을 한 번 돌린 결과다. 최종 평가 세계 · 과제 공식 시험이 아니다. 지금 모델은 개발 세계에서 학습해 "
        "고정한 것이고, LSTM 은 이 세계의 기준일 이전 기록으로 학습했다(학습 자료가 다르다). 운영 모델을 바꾸지 않는다.")


class SameTestError(Exception):
    """입력이 맞지 않아 돌리지 않는다 — 사유를 그대로 낸다."""


# ── 순수 판정 ────────────────────────────────────────────────────────────────
def require_fresh(world: Mapping[str, Any]) -> str:
    """예측을 굳힐 수 있는 세계인지 — 과거 기간만 만들고 아직 한 번도 시간을 보내지 않은 세계. 기준일(지금 시각)을 돌려준다."""
    if world.get("status") != "ready":
        raise SameTestError(f"세계가 준비 상태가 아니다: {world.get('status')}")
    kinds = [step.get("kind") for step in world.get("steps", []) if isinstance(step, Mapping)]
    if kinds != ["create"]:
        raise SameTestError(f"이미 단계를 더 실행한 세계다({kinds}) — 예측을 결과보다 먼저 굳힐 수 없다. 새 세계를 만든다")
    timeline = world.get("timeline") if isinstance(world.get("timeline"), Mapping) else {}
    now = timeline.get("now")
    if not isinstance(now, str) or not now:
        raise SameTestError("세계 기록에 지금 시각이 없다")
    return now


def require_one_untreated_advance(world: Mapping[str, Any], index_time: str, window_days: int = WINDOW_DAYS) -> None:
    """평가할 수 있는 세계인지 — 기준일 뒤로 처치 없는 진행 한 번(창 길이 이상)만 있었다."""
    if world.get("status") != "ready":
        raise SameTestError(f"세계가 준비 상태가 아니다: {world.get('status')}")
    steps = [step for step in world.get("steps", []) if isinstance(step, Mapping)]
    kinds = [step.get("kind") for step in steps]
    if kinds != ["create", "advance"]:
        raise SameTestError(f"기준일 뒤 단계가 「처치 없는 진행 한 번」이 아니다: {kinds}")
    advance = steps[1]
    applied = advance.get("applied") if isinstance(advance.get("applied"), Mapping) else {}
    if applied.get("id") not in (None, "S0"):
        raise SameTestError(f"진행 단계에 처치를 적용했다({applied.get('id')}) — 쿠폰이 결과를 바꾼 세계에서는 견주지 않는다")
    try:
        same = parse_datetime(str(advance.get("at"))) == parse_datetime(str(index_time))
    except ValueError:
        same = False
    if not same:
        raise SameTestError(f"진행이 시작한 시각({advance.get('at')})이 예측을 굳힌 기준일({index_time})과 다르다")
    days = advance.get("days")
    if isinstance(days, bool) or not isinstance(days, int) or days < window_days:
        raise SameTestError(f"진행한 날수({days})가 결과 창({window_days}일)보다 짧다")


def fingerprint(ids: Sequence[str], values: Sequence[float]) -> str:
    """고객 ID 순으로 정렬한 (ID, 값) 의 SHA-256 — 순서가 달라도 같은 내용이면 같은 지문이다."""
    if len(ids) != len(values):
        raise SameTestError("ID 와 값의 수가 다르다")
    if len(set(ids)) != len(ids):
        raise SameTestError("고객 ID 가 겹친다")
    lines = []
    for cid, value in sorted(zip(ids, values)):
        number = float(value)
        if not math.isfinite(number) or not 0.0 <= number <= 1.0:
            raise SameTestError("확률이 0 ~ 1 의 유한한 수가 아니다")
        lines.append(f"{cid}\t{number!r}")
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def verdict(ci95: Sequence[float] | None) -> str:
    """사전 고정 판정 문장(RULE). 구간이 없으면 판정하지 않는다."""
    if ci95 is None:
        return "판정 보류 — 구간을 계산하지 못했다"
    low, high = float(ci95[0]), float(ci95[1])
    return "지금 모델이 높다" if high < 0 else "LSTM 이 높다" if low > 0 else "구분되지 않는다"


def leak_stop(aucs: Mapping[str, float], threshold: float = LEAK_AUC) -> str | None:
    over = {name: value for name, value in aucs.items() if value is not None and value > threshold}
    return None if not over else f"ROC-AUC 가 {threshold} 를 넘는다({over}) — 결과를 내지 않고 누수부터 조사한다"


# ── 세계 읽기(본선을 바꾸지 않는다) ────────────────────────────────────────────
def _context(world: Mapping[str, Any]):
    from types import SimpleNamespace

    from src.orchestration import lab
    from src.orchestration import run_sprint as rs

    main_root, now = lab.resume(world)
    start = lab.parse_stamp(world["timeline"]["start"])
    events = rs.decision_fn("load_events")(main_root)
    _, history_raw = lab.window_metrics(start, now)
    main_run_id = world["state"]["main_run_id"]
    observation = rs.outcome_observation(SimpleNamespace(run_id=main_run_id, start=start, end=now), main_root, history_raw,
                                         rs.verify_event_run(main_root, main_run_id))
    return lab, rs, events, now, observation


def predict(world_id: str, out: Path, seed: int = LSTM_SEED) -> dict[str, Any]:
    """기준일(세계의 지금 시각)에서 두 모델의 떠날 확률을 굳힌다. 그 뒤의 기록이 아직 없는 세계에서만 돈다."""
    import pandas as pd

    from src.decision.churn_artifacts import atomic_artifact_directory
    from src.orchestration import lab, lab_dl

    out = Path(out)
    if out.exists():
        raise SameTestError(f"예측 폴더가 이미 있다: {out} — 덮어쓰지 않는다")
    world = lab.read_world(world_id)
    index_time = require_fresh(world)
    lab_mod, rs, events, now, observation = _context(world)
    at = lab_mod.parse_stamp(index_time)
    if now != at:
        raise SameTestError("본선의 지금 시각이 세계 기록과 다르다")
    stamps = events["timestamp"]
    if bool((stamps >= at).any()):
        raise SameTestError("기준일 뒤의 이벤트가 이미 있다 — 결과보다 먼저 굳힐 수 없다")
    loaded, manifest = lab_mod.load_models(world)
    if "churn" not in loaded:
        raise SameTestError("저장 묶음에 이탈 모델이 없다")
    model, meta = loaded["churn"][0], loaded["churn"][1] or {}
    X = rs.decision_fn("build_feature_table")(events, at)
    ml_all = rs.decision_fn("predict_churn_proba")(model, X)
    judged = rs.eligibility(events, at, X.index, rs.customer_signups(now))
    eligible = sorted(cid for cid, flag in judged["flags"].items() if flag)
    try:
        dl_all, dl_info = lab_dl.lstm_churn_scores(events, at, seed=seed, window_days=WINDOW_DAYS, observation=observation)
    except rs.NotRun as reason:      # 못 돌리면 멈춘다 — 다른 모델로 조용히 대신하지 않는다
        raise SameTestError(f"딥러닝(LSTM) 예측을 돌리지 못했다 — {reason}") from reason
    missing = [cid for cid in eligible if cid not in dl_all.index or cid not in ml_all.index]
    ids = [cid for cid in eligible if cid not in set(missing)]
    if not ids:
        raise SameTestError("두 모델의 점수가 함께 있는 Eligible 고객이 없다")
    frame = pd.DataFrame({"customer_id": ids, "ml": ml_all.reindex(ids).astype(float).to_numpy(),
                          "lstm": dl_all.reindex(ids).astype(float).to_numpy()})
    config = world.get("config") if isinstance(world.get("config"), Mapping) else {}
    receipt = {
        "lab": lab_mod.LAB, "kind": f"{KIND}/predictions", "world_id": world_id, "created_at": lab_mod.now_iso(), "note": NOTE,
        "world": {"num_customers": config.get("num_customers"), "seed": config.get("seed"), "history_days": config.get("warmup_days")},
        "index_time": index_time, "label_window": [index_time, (at + timedelta(days=WINDOW_DAYS)).isoformat()],
        "outcomes_exist": False, "outcomes_note": "이 세계는 기준일 뒤로 시간을 보낸 적이 없다 — 결과 창의 기록이 아직 없다",
        "population": "기준일의 Eligible 고객(정식 실행과 같은 판정)", "n_eligible": len(eligible), "n": len(ids),
        "dropped_without_both_scores": len(missing),
        "models": {"ml": {"name": "hist_gb(저장 묶음)", "trained_run": (manifest.get("run") or {}).get("run_id"),
                          "model_version": meta.get("model_version"), "trained_on": "개발 세계 — 다시 학습하지 않는다"},
                   "lstm": {**{k: dl_info.get(k) for k in ("model", "seed", "origins", "n_fit", "n_select", "best_epoch",
                                                              "validation_roc_auc", "validation_note", "seconds", "config")},
                            "trained_on": "이 세계의 기준일 이전 기록(lab_dl.lstm_churn_scores)"}},
        "rule": RULE, "mean_weight": MEAN_WEIGHT, "provenance": rs.provenance(rs.repo_state()),
    }
    with atomic_artifact_directory(out) as staging:
        frame.to_csv(staging / "predictions.csv", index=False)
        # 지문은 메모리의 값이 아니라 **디스크에 쓴 파일을 다시 읽어** 계산한다 — 평가 때 읽는 것과 같은 것을 굳힌다.
        receipt["fingerprints"] = fingerprints(load_predictions_csv(staging / "predictions.csv"))
        (staging / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=1), encoding="utf-8")
    return receipt


def load_predictions_csv(path: Path) -> Any:
    """예측 파일을 읽는다. 소수는 쓴 그대로 되읽는다(`round_trip`) — 기본 파서는 끝자리가 달라질 수 있어 지문이 어긋난다."""
    import pandas as pd

    return pd.read_csv(path, dtype={"customer_id": str}, float_precision="round_trip")


def fingerprints(frame: Any) -> dict[str, str]:
    ids = frame["customer_id"].tolist()
    return {"ids": hashlib.sha256("\n".join(ids).encode("utf-8")).hexdigest(),
            "ml": fingerprint(ids, frame["ml"].tolist()), "lstm": fingerprint(ids, frame["lstm"].tolist())}


def _read_predictions(directory: Path) -> tuple[dict[str, Any], Any]:
    receipt = json.loads((directory / "receipt.json").read_text(encoding="utf-8"))
    frame = load_predictions_csv(directory / "predictions.csv")
    if fingerprints(frame) != receipt.get("fingerprints"):
        raise SameTestError("예측 파일이 굳힐 때의 지문과 다르다 — 고친 예측으로는 견주지 않는다")
    return receipt, frame


def _row(name: str, y, score) -> dict[str, Any]:
    import numpy as np
    from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

    order = np.argsort(-score, kind="stable")
    top = order[: max(1, int(round(len(score) * TOP_SHARE)))]
    base = float(np.mean(y))
    return {"name": name, "n": int(len(y)), "roc_auc": float(roc_auc_score(y, score)),
            "pr_auc": float(average_precision_score(y, score)), "brier": float(brier_score_loss(y, score)),
            "top20_lift": (float(np.mean(y[top]) / base) if base > 0 else None)}


def evaluate(world_id: str, predictions: Path, out: Path) -> dict[str, Any]:
    """굳혀 둔 예측을 실제와 견준다. 한 목적지에 한 번 — 결과 폴더가 있으면 거절한다."""
    import numpy as np

    from src.decision import churn
    from src.decision.churn_artifacts import atomic_artifact_directory, claim_evaluation
    from src.orchestration import lab

    predictions, out = Path(predictions), Path(out)
    if out.exists():
        raise SameTestError(f"결과 폴더가 이미 있다: {out} — 두 번 견주지 않는다")
    receipt, frame = _read_predictions(predictions)
    if receipt.get("world_id") != world_id:
        raise SameTestError("예측을 굳힌 세계와 평가하려는 세계가 다르다")
    world = lab.read_world(world_id)
    index_time = receipt["index_time"]
    require_one_untreated_advance(world, index_time)
    lab_mod, rs, events, now, observation = _context(world)
    at = lab_mod.parse_stamp(index_time)
    end = at + timedelta(days=WINDOW_DAYS)
    if now < end:
        raise SameTestError("세계의 지금 시각이 결과 창의 끝보다 앞이다")
    try:
        claim = claim_evaluation(out, {"status": "claimed_before_outcome_read", "predictions": receipt.get("fingerprints"),
                                       "notice": "결과를 읽기 전에 남기는 예약 — 실패해도 남는다"})
    except FileExistsError as error:
        raise SameTestError(f"이 목적지로 이미 한 번 결과를 읽으려 했다({error}) — 두 번 견주지 않는다") from error
    ids = frame["customer_id"].tolist()
    outcomes = rs.decision_fn("build_outcomes")(events.loc[events["timestamp"] < end], at, window_days=WINDOW_DAYS,
                                                observation=observation)
    labels = outcomes["churn"].reindex(ids)
    if bool(labels.isna().any()):
        raise SameTestError("시험 고객의 라벨에 결손이 있다 — 0 으로 채우지 않는다")
    y = labels.to_numpy(dtype=int)
    ml, dl = frame["ml"].to_numpy(dtype=float), frame["lstm"].to_numpy(dtype=float)
    mean = (1 - MEAN_WEIGHT) * ml + MEAN_WEIGHT * dl
    rows = [_row("ml", y, ml), _row("lstm", y, dl), _row("mean", y, mean)]
    stop = leak_stop({row["name"]: row["roc_auc"] for row in rows})
    report: dict[str, Any] = {
        "lab": lab_mod.LAB, "kind": KIND, "world_id": world_id, "created_at": lab_mod.now_iso(), "note": NOTE,
        "index_time": index_time, "label_window": [index_time, end.isoformat()], "n": int(len(ids)),
        "positive_rate": float(np.mean(y)), "rule": RULE, "mean_weight": MEAN_WEIGHT, "predictions": receipt.get("fingerprints"),
        "prediction_receipt_created_at": receipt.get("created_at"), "access_claim": claim.name,
        "formal_evaluation": False, "final_holdout_used": False, "runs": 1,
    }
    if stop is not None:
        report.update(status="aborted", reason=stop)
    else:
        result = churn.delong(y, [ml, dl])
        difference = None
        if result is not None:
            aucs, cov = result
            diff = float(aucs[1] - aucs[0])
            half = 1.959963984540054 * math.sqrt(max(float(cov[0, 0] + cov[1, 1] - 2 * cov[0, 1]), 0.0))
            difference = {"method": "DeLong(1988) · 같은 고객 · 95%", "diff": diff, "ci95": [diff - half, diff + half]}
        report.update(status="ok", reason=None, models=rows, lstm_minus_ml=difference,
                      verdict=verdict(None if difference is None else difference["ci95"]))
    with atomic_artifact_directory(out) as staging:
        (staging / "dl_same_test.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m src.orchestration.lab_dl_same_test",
                                     description="처음 보는 실험실 세계에서 지금 모델과 LSTM 을 같은 시험 고객으로 견준다(DL-005)")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("predict", help="기준일에서 두 모델의 예측을 굳힌다(결과 창의 기록이 아직 없는 세계에서만)")
    p.add_argument("--world", required=True)
    p.add_argument("--out", required=True, help="예측을 쓸 새 폴더")
    e = sub.add_parser("evaluate", help="처치 없이 42일을 보낸 뒤, 굳혀 둔 예측을 실제와 견준다(한 번)")
    e.add_argument("--world", required=True)
    e.add_argument("--predictions", required=True)
    e.add_argument("--out", required=True, help="결과를 쓸 새 폴더")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "predict":
            record = predict(args.world, Path(args.out))
            print(json.dumps({"world_id": record["world_id"], "index_time": record["index_time"], "n": record["n"],
                              "fingerprints": record["fingerprints"]}, ensure_ascii=False))
            return 0
        record = evaluate(args.world, Path(args.predictions), Path(args.out))
        print(json.dumps({"world_id": record["world_id"], "status": record["status"], "reason": record.get("reason"),
                          "verdict": record.get("verdict")}, ensure_ascii=False))
        return 0 if record["status"] == "ok" else 3
    except SameTestError as error:
        print(f"실행하지 않았다: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
