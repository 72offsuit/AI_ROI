"""12개월 CLV 예측을 **실제로 12개월을 보낸 가상 세계**의 매출과 대조한다 (SRS CLV-004 · DR-217 의 2b · 2026-12-10).

    python -m src.orchestration.lab_clv_check --world W-… [--days 365] [--out 요약.json] [--keep-branch]

왜 따로 있나 — 정식 실행은 기준 시점 뒤 42일만 관측해서, 12개월 CLV(BG/NBD + Gamma-Gamma)는 42일 창으로만 실제와
견줬다(`clv_eval.clv_12m.validation_42d`). DR-217 은 12개월 실제 대조를 「무처치 분기를 365일까지 연장 관측해 같은 함수를
``window_days=365`` 로 부른다」로 미뤄 두었다. 이 명령이 그 연장 관측을 **실험실의 탐색용 세계**에서 한다.

무엇을 하나
  1. 실험실 세계(`lab create` 로 만든 것)의 본선을 잇고, 지금 시점(T0)까지의 이벤트로 고객별 12개월 CLV 를 예측한다 —
     저장된 `clv_12m` 모델을 **불러와 쓰기만** 한다(다시 학습하지 않는다).
  2. 같은 시점에서 본선을 갈라(`snapshot` → `restore`) **처치 없이** ``--days`` 일을 한 번에 보낸다. 실험실의 비교 단계(S0
     분기)와 같은 순서이고, 기간만 길다(비교 · 진행 명령의 상한 180일은 화면에서 기다릴 수 있는 길이를 정한 것이다).
  3. 그 분기의 관측 근거를 비교 단계와 같은 방법으로 확인하고(`verify_event_run` · `outcome_observation`), 학습과 같은 라벨
     함수(`build_outcomes`)로 고객별 실제 주문 수 · 매출을 센다. 근거가 모자라면 값을 내지 않는다.
  4. 예측과 실제를 견준다 — 관측 창의 예측 구매 수 · 매출(`evaluate_lifetime`, 42일 대조와 같은 함수)과, 전략 · 고가치 판정이
     쓰는 고객별 12개월 할인 CLV(`clv_actual.lifetime_vs_actual`).

지키는 것
  - **본선은 그대로 둔다.** 세계 기록(`world.json`)을 쓰지 않고 상태를 저장하지 않는다. 분기 폴더는 끝나면 지운다
    (``--keep-branch`` 로 남길 수 있다).
  - 시뮬레이터는 실험실 엔진이 쓰는 공개 계약만 부른다. 숨김 영역 · 정답지는 읽지 않는다.
  - 봉인된 평가와 섞지 않는다 — 실험실 세계만 받는다(최종 평가에 쓴 seed 로는 실험실 세계를 만들 수 없다). 이 대조는
    **탐색 실행 1회**이고 최종 평가 세계의 값이 아니다. 기록에 그렇게 적는다.
  - 요약 파일에는 집계만 쓴다(고객별 값 · 경로 · 실행 ID 는 싣지 않는다). 값이 없으면 없다고 적는다.
  - 같은 세계에 다른 실험실 명령이 도는 동안에는 부르지 않는다(이 명령은 접수 창구를 거치지 않는다).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Mapping

from src.orchestration import lab
from src.orchestration import run_sprint as rs
from src.simulator import api as sim

KIND = "clv_12m_actual_check"
MIN_DAYS, MAX_DAYS = 42, 400
BRANCH_PREFIX = "clv"
NOTE = ("탐색용 실험실 세계에서 한 번 돌린 대조다 — 최종 평가 세계의 값이 아니다. 모델은 개발 세계에서 학습해 저장한 것을 "
        "불러와 썼고, 실제 매출은 같은 시점에서 갈라 처치 없이 보낸 분기에서 셌다.")


def branch_root(world_id: str, days: int, attempt: str) -> Path:
    """이 대조가 쓰는 분기 폴더 — 비교 단계의 ``step…`` 폴더와 이름이 겹치지 않는다."""
    return lab.data_root() / world_id / "raw" / f"{BRANCH_PREFIX}{days}-{attempt}"


def remove_branch(world_id: str, root: Path) -> dict[str, Any]:
    """이 명령이 만든 분기 폴더만 지운다. 이 세계의 ``raw/clv…`` 아래가 아니면 손대지 않는다."""
    base = (lab.data_root() / world_id / "raw").resolve()
    try:
        target = Path(root).resolve()
        if target.parent != base or not target.name.startswith(BRANCH_PREFIX):
            return {"removed": False, "reason": "이 대조의 분기 폴더가 아니다"}
        if target.exists():
            shutil.rmtree(target)
        return {"removed": True, "reason": None}
    except OSError as error:
        return {"removed": False, "reason": f"{type(error).__name__}: {error}"}


def check_world(world: Mapping[str, Any], world_id: str) -> None:
    """시작해도 되는 세계인지 — 준비 상태이고 보류가 없어야 한다. 아니면 아무것도 하지 않고 사유를 올린다."""
    if world.get("status") != "ready":
        raise lab.LabError(f"세계가 준비 상태가 아니다: {world.get('status')}")
    if lab.read_hold(world_id) is not None:
        raise lab.LabError("이 세계는 보류 중이다 — 본선 확인(lab check)이 먼저다")


def model_record(world: Mapping[str, Any], loaded: Mapping[str, Any], manifest: Mapping[str, Any]) -> dict[str, Any]:
    model, meta = loaded["clv_12m"]
    return {"kind": "clv_12m", "name": getattr(model, "name", None),
            "model_version": (meta or {}).get("model_version"),
            "trained_run": (manifest.get("run") or {}).get("run_id"),
            "fitted_at": getattr(model, "fitted_at", None),
            "horizon_months": getattr(model, "horizon_months", None),
            "annual_discount_rate": getattr(model, "annual_discount_rate", None),
            "source": "저장된 모델을 불러와 썼다(다시 학습하지 않음)"}


def run(world_id: str, days: int = 365, *, keep_branch: bool = False, log: Any = None) -> dict[str, Any]:
    """대조 1회. 집계 요약을 돌려준다. 시작할 수 없으면 ``lab.LabError``."""
    if not (MIN_DAYS <= days <= MAX_DAYS):
        raise lab.LabError(f"대조 기간은 {MIN_DAYS} ~ {MAX_DAYS} 일 사이로 고른다")
    say = log or (lambda text: None)
    t_start = time.time()
    world = lab.read_world(world_id)
    check_world(world, world_id)
    settings = dict(rs.load_model_config().clv.lifetime)
    share = float(settings["high_value_share"])

    say("세계 이어 붙이기")
    main_root, at = lab.resume(world)
    start = lab.parse_stamp(world["timeline"]["start"])
    say("이벤트 읽기")
    events = rs.decision_fn("load_events")(main_root)
    loaded, manifest = lab.load_models(world)
    config = world.get("config") or {}
    summary_out: dict[str, Any] = {
        "lab": lab.LAB, "kind": KIND, "world_id": world_id, "created_at": lab.now_iso(),
        "status": "not_run", "reason": None,
        "world": {"num_customers": config.get("num_customers"), "history_days": config.get("warmup_days"),
                  "start": lab.iso(start), "index_time": lab.iso(at), "window_days": int(days)},
        "treatment": "없음 — 같은 시점에서 본선을 갈라 처치 없이 보낸 분기",
        "note": NOTE,
    }
    if "clv_12m" not in loaded:
        summary_out["reason"] = "저장 묶음에 12개월 CLV 모델이 없다 — 다시 학습하지 않는다"
        return summary_out
    model = loaded["clv_12m"][0]
    summary_out["model"] = model_record(world, loaded, manifest)

    say("예측 — 고객별 12개월 가치")
    predicted = rs.decision_fn("predict_lifetime")(model, events, at)
    main_proof = rs.verify_event_run(main_root, world["state"]["main_run_id"])

    root = branch_root(world_id, days, lab.new_attempt())
    snapshot = sim.snapshot()
    outcomes = both = None
    try:
        say(f"처치 없이 {days}일 진행(분기)")
        sim.restore(snapshot, output_root=root)
        run_summary = sim.advance(days)
        metrics, raw = lab.window_metrics(at, run_summary.end)
        summary_out["world"]["window_end"] = lab.iso(run_summary.end)
        summary_out["world_window_metrics"] = {key: metrics[key] for key in ("revenue", "events_total") if key in metrics}
        say("관측 근거 확인 · 실제 매출 세기")
        proof = rs.verify_event_run(root, run_summary.run_id)
        if proof.get("status") != "ok":
            proof = rs.verify_event_run(root, run_summary.run_id, history_evidence=main_proof)
        observation = rs.outcome_observation(run_summary, root, raw, proof)
        branch = rs.decision_fn("load_events")(root)
        both = rs._pd().concat([events, branch], ignore_index=True)
        try:
            outcomes = rs.decision_fn("build_outcomes")(both, at, window_days=days, observation=observation)
        except ValueError as error:
            summary_out["reason"] = f"실제 매출의 관측 근거가 모자라다 — {error}"
        summary_out["observation"] = {"read_complete": bool(observation.get("read_complete")),
                                      "rejected": observation.get("rejected"),
                                      "purchase_generated": observation.get("purchase_generated")}
    finally:
        sim.discard_snapshot(snapshot)
        if not keep_branch:
            summary_out["branch_cleanup"] = remove_branch(world_id, root)

    if outcomes is None:
        return summary_out
    say("예측 대 실제")
    from src.decision.clv_actual import lifetime_vs_actual

    summary_out["window"] = rs.decision_fn("evaluate_lifetime")(model, both, at, outcomes, window_days=days,
                                                                high_value_share=share)
    summary_out["clv_12m"] = lifetime_vs_actual(predicted.reindex(outcomes.index), outcomes["revenue"],
                                                high_value_share=share)
    summary_out["status"] = "ok" if summary_out["clv_12m"].get("status") == "ok" else "not_run"
    if summary_out["status"] != "ok":
        summary_out["reason"] = summary_out["clv_12m"].get("reason")
    summary_out["seconds"] = round(time.time() - t_start, 1)
    return summary_out


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m src.orchestration.lab_clv_check",
                                     description="12개월 CLV 예측 대 실제 12개월 매출 — 실험실 세계의 무처치 분기(탐색 실행)")
    parser.add_argument("--world", required=True, help="실험실 세계 ID")
    parser.add_argument("--days", type=int, default=365, help=f"실제를 관측할 기간(일). 기본 365, {MIN_DAYS} ~ {MAX_DAYS}")
    parser.add_argument("--out", help="집계 요약을 쓸 파일(JSON). 없으면 표준 출력에만")
    parser.add_argument("--keep-branch", action="store_true", help="분기 폴더(시뮬레이터 출력)를 지우지 않는다")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    t0 = time.time()
    try:
        summary = run(args.world, args.days, keep_branch=args.keep_branch,
                      log=lambda text: print(f"[{time.time() - t0:6.1f}s] {text}", file=sys.stderr, flush=True))
    except lab.LabError as error:
        print(f"실행하지 않았다: {error}", file=sys.stderr)
        return 2
    text = json.dumps(summary, ensure_ascii=False, indent=1, default=str)
    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    brief = {"world_id": summary["world_id"], "status": summary["status"], "reason": summary["reason"]}
    print(json.dumps(brief, ensure_ascii=False))
    return 0 if summary["status"] == "ok" else 3


if __name__ == "__main__":
    sys.exit(main())
