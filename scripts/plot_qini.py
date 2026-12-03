"""실행 결과 폴더에서 쿠폰 효과(Uplift) 모델의 Qini 곡선을 그린다 — 과제 산출물 「Uplift 분석 문서」의 그림.

읽는 것(모두 그 실행이 남긴 것, 다시 학습하지 않는다):
- 결과 폴더의 ``cate.jsonl``(고객별 처치 효과 예측, t1 행) · ``uplift_eval.json``(기록된 Qini) · ``run_meta.json``
- 탐색 무작위 실험 배정 파일(``run_meta.assignment_files.rct``)
- Feature Store 의 ``labels_t1.parquet``(t1 뒤 42일 이탈 라벨 → 결과 = 1 − 이탈)

곡선은 실행 루프가 Qini 를 기록할 때 쓰는 함수 ``src.decision.uplift.qini_curve`` 를 그대로 부른다. **그린 곡선의 Qini 가
``uplift_eval.json`` 의 기록과 다르면 그리지 않고 종료 1** — 그림이 실행 기록과 다른 계산이 되지 않게 한다.

    python scripts/plot_qini.py <결과 폴더> --out docs/assets/qini_curve.png
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ARMS = ("T1", "T2", "T3", "T4")
ARM_LABELS = {"T1": "배송비 면제", "T2": "3,000원 쿠폰", "T3": "7,000원 쿠폰", "T4": "재구매 알림"}
TOLERANCE = 1e-9
KOREAN_FONTS = ("Pretendard", "AppleGothic", "NanumGothic", "Noto Sans CJK KR", "Malgun Gothic")


def load_inputs(run_dir: Path, rct: Path | None, labels: Path | None):
    import pandas as pd

    meta = json.loads((run_dir / "run_meta.json").read_text(encoding="utf-8"))
    rct_path = rct or Path(meta["assignment_files"]["rct"])
    labels_path = labels or Path(meta["persistence"]["features"]["root"]) / "labels_t1.parquet"
    t1 = str(meta["timeline"]["t1"])[:10]
    arms = json.loads(rct_path.read_text(encoding="utf-8"))["assignments"]
    churn = pd.read_parquet(labels_path, columns=["customer_id", "churn"]).set_index("customer_id")["churn"]
    cate = pd.read_json(run_dir / "cate.jsonl", lines=True)
    cate = cate[cate["t0"].astype(str).str.startswith(t1)].set_index("customer_id")
    ids = [c for c in arms if c in churn.index and c in cate.index]
    if len(ids) != len(arms):
        raise SystemExit(f"배정 {len(arms)}명 중 라벨 · 예측이 모두 있는 고객이 {len(ids)}명뿐이다 — 기록과 같은 모집단이 아니다")
    treatment = pd.Series({c: arms[c] for c in ids})
    outcome = 1 - churn.loc[ids].astype(float)
    recorded = {r["arm"]: r["qini"] for r in
                json.loads((run_dir / "uplift_eval.json").read_text(encoding="utf-8"))["fitted_evaluation"]["by_arm"]
                if r.get("status") == "ok"}
    return meta["run_id"], treatment, outcome, cate, recorded


def curves(treatment, outcome, cate, recorded):
    from src.decision.uplift import qini_curve

    out = {}
    for arm in ARMS:
        mask = treatment.isin(["T0", arm])
        ids = treatment[mask].index
        q = qini_curve(cate.loc[ids, f"cate_{arm}"].to_numpy(), (treatment[mask] == arm).astype(int).to_numpy(),
                       outcome[mask].to_numpy(), points=101)
        if arm not in recorded or abs(q["qini"] - recorded[arm]) > TOLERANCE:
            raise SystemExit(f"{arm}: 다시 계산한 Qini {q['qini']:.9f} ≠ 기록 {recorded.get(arm)} — 그리지 않는다")
        out[arm] = {"qini": q["qini"], "recorded_qini": recorded[arm], "curve": q["curve"], "n": int(mask.sum())}
    return out


def plot(result, run_id: str, path: Path) -> str:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager

    names = {f.name for f in font_manager.fontManager.ttflist}
    font = next((f for f in KOREAN_FONTS if f in names), None)
    if font:
        plt.rcParams["font.family"] = font
    plt.rcParams["axes.unicode_minus"] = False
    label = (lambda arm: ARM_LABELS[arm]) if font else (lambda arm: arm)
    fig, axes = plt.subplots(2, 2, figsize=(10, 7.2), sharex=True, sharey=True)
    for ax, arm in zip(axes.flat, ARMS):
        xs = [p[0] for p in result[arm]["curve"]]
        ys = [p[1] for p in result[arm]["curve"]]
        ax.plot(xs, ys, color="#3182F6", lw=2.2, label="모델 순서" if font else "model")
        ax.plot([0, 1], [0, ys[-1]], color="#8B95A1", lw=1.4, ls="--", label="무작위 순서" if font else "random")
        ax.fill_between(xs, ys, [x * ys[-1] for x in xs], color="#3182F6", alpha=0.12)
        ax.set_title(f"{label(arm)}  ·  Qini {result[arm]['qini']:.3f}", fontsize=12)
        ax.grid(alpha=0.25)
    for ax in axes[1]:
        ax.set_xlabel("보낸 고객 비율(예측 효과가 큰 순)" if font else "share of customers targeted")
    for ax in axes[:, 0]:
        ax.set_ylabel("처치군 1인당 늘어난 재구매" if font else "incremental retention per treated")
    axes[0, 0].legend(loc="lower right", fontsize=9)
    fig.suptitle((f"Qini 곡선 — 최종 평가 무작위 실험 · {run_id}" if font else f"Qini curves — {run_id}"), fontsize=13)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=160)
    return font or "default (English labels)"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run_dir", type=Path, help="실행 결과 폴더(results/sprint-v0/<run_id>)")
    parser.add_argument("--out", type=Path, required=True, help="그림 파일(.png). 같은 이름의 .json 에 곡선 좌표를 쓴다")
    parser.add_argument("--rct", type=Path, help="배정 파일 경로(기본: run_meta 의 기록)")
    parser.add_argument("--labels", type=Path, help="labels_t1.parquet 경로(기본: run_meta 의 Feature Store)")
    args = parser.parse_args(argv)
    run_id, treatment, outcome, cate, recorded = load_inputs(args.run_dir, args.rct, args.labels)
    result = curves(treatment, outcome, cate, recorded)
    font = plot(result, run_id, args.out)
    args.out.with_suffix(".json").write_text(json.dumps({"run_id": run_id, "outcome": "retention = 1 − churn (t1 뒤 42일)",
                                                         "population": "탐색 무작위 실험 — 처치별 (그 처치 + 대조군)",
                                                         "function": "src.decision.uplift.qini_curve",
                                                         "arms": result}, ensure_ascii=False, indent=1), encoding="utf-8")
    for arm in ARMS:
        print(f"{arm} Qini {result[arm]['qini']:.6f} = 기록 {result[arm]['recorded_qini']:.6f} · n {result[arm]['n']}")
    print(f"→ {args.out} (글꼴 {font})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
