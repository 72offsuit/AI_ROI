"""고객 가치(12개월 CLV 예측)의 분포 묶음 CLI — 끝난 실행의 고객별 예측으로 ``clv_distribution.json`` 을 만든다 (SRS DB-006).

    python -m src.decision.clv_distribution_report --results <results/sprint-v0/RUN_ID> --out <…/clv_distribution.json>

과제의 대시보드 요구 DB-006(CLV View — 분포 · 상위 고객 · 상위 20%)을 화면이 그릴 수 있게 하는 파일이다. 대시보드는 계산하지
않으므로(`dashboard/AGENTS.md` DG-3) 구간별 고객 수 · 상위 20% 의 몫 · 상위 고객 목록을 **여기서** 낸다. 정의와 기각한 안은
``docs/decisions/DR-147-clv-view.md``.

읽는 것 — 모두 그 실행이 결과 폴더에 남긴 파일이다.
  - ``run_meta.json`` · ``clv_eval.json``(고객별 파일의 이름 · 행 수 · 값 없는 행 수 · 상위 고객 수 · 모형 판본)
  - ``clv_eval.clv_predictions_file.file`` 이 가리키는 ``clv_predictions.csv`` — 고객별 예측 · 백분위 · 상위 표시(CLV-005)
  - ``segments.json`` 과 그것이 가리키는 고객군 파일 — 상위 고객 줄에 고객군 · 4분면 · 떠날 확률을 붙일 때만
**하지 않는 것** — 모델을 불러오거나 다시 예측 · 학습 · 평가하지 않는다. 상위 20% 를 다시 가르지 않는다(실행이 적은
``high_value_flag`` 를 그대로 센다). 원래 결과 파일을 고치지 않는다 — 새 파일 하나를 더할 뿐이다. 실행 루프 · 전략 · 학습 경로는
이 모듈을 부르지 않는다(`tests/test_clv_distribution_report.py` 가 import 를 검사한다).

입력을 믿는 근거:
  - ``clv_eval.json`` 과 ``run_meta.json`` 의 ``run_id`` 가 같아야 한다.
  - 고객별 파일의 **행 수 · 값 없는 행 수 · 상위 표시 행 수 · 모형 판본**이 ``clv_eval.clv_predictions_file`` 의 기록과 같아야
    쓴다. 하나라도 다르면 그 실행이 쓴 파일이라고 볼 근거가 없어 수치를 내지 않는다(``not_run`` · 종료 코드 3).
  - 고객군 파일은 ``segments.json`` 의 ``run_id`` · 행 수가 맞고, 두 파일의 고객 가치가 같은 고객에서 같을 때만 붙인다. 아니면
    고객군 칸 없이 내고 ``partial`` 로 적는다.

값이 없는 고객(구매 이력이 없어 추정 불가)은 0 으로 채우지 않는다 — 분포 · 합계 · 평균에서 빼고 몇 명인지 따로 적는다.
예측값이다. 실제 12개월 매출이 아니다.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import tempfile
from pathlib import Path
from typing import Any, Mapping

import pandas as pd

from src.measurement.contracts import kst_now

SPRINT = "sprint-v0"
REPORT = "clv_distribution"
DECISION = "docs/decisions/DR-147-clv-view.md"
EXIT_NOT_RUN = 3

#: 분포 막대의 구간 수(넘는 값은 마지막 「이상」 구간 하나) · 상위 고객 목록의 길이. 결과를 보기 전에 정했다(DR-147-clv-view).
N_BINS = 10
TOP_N = 20
#: 구간 폭을 정할 때 덮으려는 범위 — 값 있는 고객의 95% 지점까지를 N_BINS 개로 나눈다(꼬리는 「이상」 구간).
COVER_QUANTILE = 0.95
_NICE = (1.0, 2.0, 2.5, 5.0, 10.0)
CLV_COLUMNS = ("customer_id", "clv_model_version", "predicted_clv_12m", "clv_percentile", "high_value_flag")
SEGMENT_COLUMNS = ("customer_id", "segment", "quadrant", "churn_probability", "predicted_clv_12m")


class Stop(Exception):
    """입력을 믿을 근거가 없다 — 수치를 내지 않는다."""


def _read_json(path: Path) -> dict[str, Any]:
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise Stop(f"{path.name} 이 없다") from error
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise Stop(f"{path.name} 을 읽을 수 없다: {type(error).__name__}") from error
    if not isinstance(body, dict):
        raise Stop(f"{path.name} 최상위가 객체가 아니다")
    return body


def _bare_csv(name: Any, what: str) -> str:
    """결과 파일이 적은 파일 이름 — 폴더 없는 ``이름.csv`` 만 받는다(결과 폴더 밖을 가리키지 못하게)."""
    if not isinstance(name, str) or not name.endswith(".csv") or name != Path(name).name or name.startswith("."):
        raise Stop(f"{what} 의 파일 이름이 맨 이름의 csv 가 아니다: {name!r}")
    return name


def _int(value: Any, what: str) -> int:
    if type(value) is not int or value < 0:
        raise Stop(f"{what} 이 0 이상의 정수가 아니다: {value!r}")
    return value


def nice_step(target: float) -> float:
    """``target`` 이상인 가장 작은 「읽기 쉬운」 폭 — 1 · 2 · 2.5 · 5 × 10ⁿ."""
    if not math.isfinite(target) or target <= 0:
        raise Stop(f"구간 폭을 정할 수 없다(기준 값 {target!r})")
    power = 10.0 ** math.floor(math.log10(target))
    for factor in _NICE:
        if factor * power >= target * (1 - 1e-12):
            return factor * power
    return 10.0 * power   # pragma: no cover — _NICE 의 마지막이 10 이라 닿지 않는다


def read_predictions(results: Path, clv_eval: Mapping[str, Any]) -> tuple[pd.DataFrame, dict[str, Any]]:
    """고객별 예측 파일을 읽고, 실행이 적은 기록(행 수 · 값 없는 수 · 상위 수 · 판본)과 맞는지 본다."""
    record = clv_eval.get("clv_predictions_file")
    if not isinstance(record, Mapping) or record.get("status") != "ok":
        raise Stop("clv_eval.clv_predictions_file 이 ok 가 아니다 — 고객별 예측 파일의 기록이 없다")
    name = _bare_csv(record.get("file"), "clv_eval.clv_predictions_file")
    path = results / name
    try:
        raw = path.read_bytes()
    except FileNotFoundError as error:
        raise Stop(f"{name} 이 없다") from error
    except OSError as error:
        raise Stop(f"{name} 을 읽을 수 없다: {type(error).__name__}") from error
    try:
        frame = pd.read_csv(io.BytesIO(raw), dtype=str, keep_default_na=False, encoding="utf-8")
    except (ValueError, UnicodeDecodeError) as error:
        raise Stop(f"{name} 을 표로 읽을 수 없다: {type(error).__name__}") from error
    missing = [c for c in CLV_COLUMNS if c not in frame.columns]
    if missing:
        raise Stop(f"{name} 에 열이 없다: {missing}")
    if frame["customer_id"].eq("").any() or frame["customer_id"].duplicated().any():
        raise Stop(f"{name} 의 customer_id 가 비었거나 겹친다")
    value = pd.to_numeric(frame["predicted_clv_12m"].where(frame["predicted_clv_12m"] != ""), errors="coerce")
    typed = frame["predicted_clv_12m"].ne("")
    if (typed & value.isna()).any() or (value.dropna() < 0).any() or not value.dropna().map(math.isfinite).all():
        raise Stop(f"{name} 의 predicted_clv_12m 에 수가 아니거나 음수인 값이 있다")
    flag = frame["high_value_flag"].str.strip().str.lower()
    if not flag.isin(["true", "false", ""]).all():
        raise Stop(f"{name} 의 high_value_flag 에 True · False · 빈 칸이 아닌 값이 있다")
    if (flag.eq("true") & value.isna()).any():
        raise Stop(f"{name} 에 값이 없는데 상위로 표시된 고객이 있다")
    out = pd.DataFrame({
        "customer_id": frame["customer_id"],
        "clv": value,
        "percentile": pd.to_numeric(frame["clv_percentile"].where(frame["clv_percentile"] != ""), errors="coerce"),
        "high_value": flag.eq("true"),
        "version": frame["clv_model_version"],
    })
    rows, blank, high = len(out), int(out["clv"].isna().sum()), int(out["high_value"].sum())
    checks = {"rows": (rows, _int(record.get("rows"), "clv_predictions_file.rows")),
              "rows_without_clv": (blank, _int(record.get("rows_without_clv"), "clv_predictions_file.rows_without_clv")),
              "high_value_rows": (high, _int(record.get("high_value_rows"), "clv_predictions_file.high_value_rows"))}
    for key, (found, recorded) in checks.items():
        if found != recorded:
            raise Stop(f"{name} 의 {key} {found} 이 실행 기록({recorded})과 다르다 — 그 실행이 쓴 파일이라고 볼 수 없다")
    version = record.get("clv_model_version")
    versions = sorted(set(out.loc[out["clv"].notna(), "version"]))
    if not isinstance(version, str) or versions != [version]:
        raise Stop(f"{name} 의 모형 판본 {versions} 이 실행 기록({version!r})과 다르다")
    source = {"file": name, "sha256": hashlib.sha256(raw).hexdigest(), "rows": rows, "clv_model_version": version,
              "checked_against": "clv_eval.clv_predictions_file — 행 수 · 값 없는 행 수 · 상위 표시 행 수 · 모형 판본이 같음",
              "note": record.get("note") if isinstance(record.get("note"), str) else None}
    return out.drop(columns=["version"]), source


def read_segments(results: Path, run_id: str, predictions: pd.DataFrame) -> tuple[pd.DataFrame | None, dict[str, Any]]:
    """상위 고객 줄에 붙일 고객군 · 4분면 · 떠날 확률. 같은 실행의 파일이고 고객 가치가 서로 같을 때만 쓴다."""
    try:
        seg = _read_json(results / "segments.json")
        if seg.get("run_id") != run_id:
            raise Stop(f"segments.json 의 run_id({seg.get('run_id')!r})가 이 실행과 다르다")
        record = seg.get("segments_file")
        if not isinstance(record, Mapping) or record.get("status") != "ok":
            raise Stop("segments.json 의 고객 파일 기록이 ok 가 아니다")
        name = _bare_csv(record.get("file"), "segments.segments_file")
        try:
            raw = (results / name).read_bytes()
            frame = pd.read_csv(io.BytesIO(raw), dtype=str, keep_default_na=False, encoding="utf-8")
        except FileNotFoundError as error:
            raise Stop(f"{name} 이 없다") from error
        except (OSError, ValueError, UnicodeDecodeError) as error:
            raise Stop(f"{name} 을 읽을 수 없다: {type(error).__name__}") from error
        missing = [c for c in SEGMENT_COLUMNS if c not in frame.columns]
        if missing:
            raise Stop(f"{name} 에 열이 없다: {missing}")
        if len(frame) != _int(record.get("rows"), "segments_file.rows") or frame["customer_id"].duplicated().any():
            raise Stop(f"{name} 의 행 수가 실행 기록과 다르거나 고객이 겹친다")
        frame = frame.set_index("customer_id")
        theirs = pd.to_numeric(frame["predicted_clv_12m"].where(frame["predicted_clv_12m"] != ""), errors="coerce")
        ours = predictions.set_index("customer_id")["clv"]
        if set(theirs.index) != set(ours.index):
            raise Stop(f"{name} 의 고객이 예측 파일의 고객과 다르다")
        theirs = theirs.reindex(ours.index)
        same = (ours.isna() & theirs.isna()) | ((ours - theirs).abs() <= 1e-6 * ours.abs().clip(lower=1.0))
        if not bool(same.all()):
            raise Stop(f"{name} 의 고객 가치가 예측 파일과 다른 고객이 {int((~same).sum())}명 있다")
        out = pd.DataFrame({
            "segment": frame["segment"].where(frame["segment"] != ""),
            "quadrant": frame["quadrant"].where(frame["quadrant"] != ""),
            "churn_probability": pd.to_numeric(frame["churn_probability"].where(frame["churn_probability"] != ""), errors="coerce"),
        })
        return out, {"status": "ok", "file": name, "rows": len(frame), "sha256": hashlib.sha256(raw).hexdigest(),
                     "checked_against": "segments.json(run_id · 행 수)과 예측 파일(같은 고객 · 같은 고객 가치)"}
    except Stop as error:
        return None, {"status": "not_run", "reason": str(error)}


def histogram(values: pd.Series) -> dict[str, Any]:
    """0 부터 같은 폭의 구간 N_BINS 개와 그 위의 「이상」 구간 하나. 폭은 95% 지점을 덮는 가장 작은 읽기 쉬운 값."""
    cover = float(values.quantile(COVER_QUANTILE))
    step = nice_step(max(cover, 1.0) / N_BINS)
    n = int(len(values))
    bins: list[dict[str, Any]] = []
    for i in range(N_BINS + 1):
        lo = i * step
        hi = (i + 1) * step if i < N_BINS else None
        inside = values >= lo if hi is None else (values >= lo) & (values < hi)
        count = int(inside.sum())
        bins.append({"lo_krw": lo, "hi_krw": hi, "count": count, "share": count / n})
    if sum(b["count"] for b in bins) != n:   # pragma: no cover — 음수는 읽을 때 거부한다
        raise Stop("구간별 고객 수의 합이 값 있는 고객 수와 다르다")
    return {"status": "ok", "unit": "krw", "step_krw": step, "n": n, "bins": bins,
            "rule": (f"0원부터 같은 폭 {N_BINS}개 구간과 그 위의 「이상」 구간 하나. 폭은 값 있는 고객의 "
                     f"{int(COVER_QUANTILE * 100)}% 지점({cover:,.0f}원)을 {N_BINS}개로 덮는 가장 작은 1 · 2 · 2.5 · 5 × 10ⁿ 원. "
                     "구간은 아래 값 이상 · 위 값 미만이고, 값 없는 고객은 세지 않는다")}


def build(results: Path) -> dict[str, Any]:
    """보고서 본문. 예측 파일을 믿을 근거가 없으면 `Stop` — 호출자가 not_run 으로 쓴다."""
    meta = _read_json(results / "run_meta.json")
    clv_eval = _read_json(results / "clv_eval.json")
    run_id = meta.get("run_id")
    if not isinstance(run_id, str) or not run_id:
        raise Stop("run_meta.json 에 run_id 가 없다")
    if clv_eval.get("run_id") != run_id:
        raise Stop(f"clv_eval.json 의 run_id({clv_eval.get('run_id')!r})가 run_meta 의 것({run_id!r})과 다르다")
    predictions, source = read_predictions(results, clv_eval)
    valued = predictions[predictions["clv"].notna()]
    if valued.empty:
        raise Stop("고객 가치가 있는 고객이 없다")
    reasons: list[str] = []
    segments, segment_source = read_segments(results, run_id, predictions)
    if segments is None:
        reasons.append(f"고객군 파일을 붙이지 못해 상위 고객 줄에 고객군 · 4분면 · 떠날 확률이 없다: {segment_source['reason']}")

    clv = valued["clv"]
    total = float(clv.sum())
    high = valued[valued["high_value"]]
    rest = valued[~valued["high_value"]]
    model = clv_eval.get("clv_12m") if isinstance(clv_eval.get("clv_12m"), Mapping) else {}
    settings = model.get("settings") if isinstance(model.get("settings"), Mapping) else {}

    high_value: dict[str, Any]
    if high.empty:
        high_value = {"status": "not_run", "reason": "실행이 상위로 표시한 고객이 없다"}
    else:
        high_value = {
            "status": "ok", "n": int(len(high)), "share_of_valued_customers": len(high) / len(valued),
            "threshold_krw": float(high["clv"].min()), "total_krw": float(high["clv"].sum()),
            "share_of_total": (float(high["clv"].sum()) / total) if total > 0 else None,
            "mean_krw": float(high["clv"].mean()),
            "rest": {"n": int(len(rest)), "mean_krw": float(rest["clv"].mean()) if len(rest) else None},
            "rule": "실행이 고객별 파일에 적은 high_value_flag 를 그대로 셌다 — 여기서 다시 가르지 않았다",
            "configured_share": settings.get("high_value_share") if isinstance(settings.get("high_value_share"), (int, float)) else None,
        }
        if segments is not None:
            joined = high.join(segments, on="customer_id")
            counts = joined["segment"].fillna("고객군 없음").value_counts()
            high_value["by_segment"] = [{"segment": str(name), "n": int(count), "share": int(count) / len(high)}
                                        for name, count in sorted(counts.items(), key=lambda item: (-item[1], str(item[0])))]

    ranked = valued.sort_values(["clv", "customer_id"], ascending=[False, True], kind="mergesort").head(TOP_N)
    rows: list[dict[str, Any]] = []
    for rank, row in enumerate(ranked.itertuples(index=False), start=1):
        entry: dict[str, Any] = {"rank": rank, "customer_id": row.customer_id, "predicted_clv_12m": float(row.clv),
                                 "clv_percentile": None if pd.isna(row.percentile) else float(row.percentile),
                                 "high_value": bool(row.high_value)}
        if segments is not None:
            seg = segments.loc[row.customer_id]
            entry.update(segment=None if pd.isna(seg["segment"]) else str(seg["segment"]),
                         quadrant=None if pd.isna(seg["quadrant"]) else str(seg["quadrant"]),
                         churn_probability=None if pd.isna(seg["churn_probability"]) else float(seg["churn_probability"]))
        rows.append(entry)

    return {
        "run_id": run_id, "status": "ok" if not reasons else "partial", "status_reasons": reasons,
        "what": "고객 가치 = 앞으로 12개월의 예측 매출(할인 현재가치). 예측값이다 — 실제 12개월 매출이 아니다",
        "basis": model.get("basis") if isinstance(model.get("basis"), str) else None,
        "settings": {key: settings.get(key) for key in ("horizon_months", "annual_discount_rate", "high_value_share") if key in settings},
        "source": {"predictions": source, "segments": segment_source},
        "customers": {"n": int(len(predictions)), "n_with_clv": int(len(valued)), "n_without_clv": int(len(predictions) - len(valued)),
                      "without_reason": source["note"] or "값이 비어 있는 고객 — 추정 불가(0 으로 채우지 않았다)"},
        "summary": {"status": "ok", "unit": "krw", "n": int(len(valued)), "total_krw": total, "mean_krw": float(clv.mean()),
                    "median_krw": float(clv.median()), "p10_krw": float(clv.quantile(0.10)), "p90_krw": float(clv.quantile(0.90)),
                    "max_krw": float(clv.max())},
        "histogram": histogram(clv),
        "high_value": high_value,
        "top_customers": {"status": "ok", "n": len(rows), "rows": rows,
                          "rule": f"고객 가치가 큰 순서로 {TOP_N}명(같으면 고객 ID 순). 가상 고객이다"},
    }


def _same_file(a: Path, b: Path) -> bool:
    try:
        if a.exists() and b.exists() and os.path.samefile(a, b):
            return True
    except OSError:
        pass
    return os.path.normcase(str(a.resolve())) == os.path.normcase(str(b.resolve()))


def guard_destination(out: Path, results: Path) -> None:
    """목적지가 읽는 기록과 같은 파일이거나, 이 CLI 가 쓴 보고서가 아닌 기존 파일이면 멈춘다."""
    if out.suffix != ".json":
        raise SystemExit(f"--out 은 .json 파일이다({out})")
    protected = [results / name for name in ("run_meta.json", "clv_eval.json", "segments.json")]
    if results.is_dir():
        protected += [path for path in results.iterdir() if path.suffix in (".csv", ".jsonl")]
    for path in protected:
        if _same_file(out, path):
            raise SystemExit(f"--out({out})이 읽는 기록({path.name})과 같은 파일이다 — 입력을 덮어쓰지 않는다")
    if out.is_symlink() or (out.exists() and not out.is_file()):
        raise SystemExit(f"{out} 가 일반 파일이 아니다 — 쓰지 않는다")
    if out.exists():
        try:
            body = json.loads(out.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            body = None
        if not (isinstance(body, dict) and body.get("report") == REPORT and body.get("decision") == DECISION):
            raise SystemExit(f"{out} 가 이미 있고 이 CLI 가 쓴 보고서가 아니다 — 덮어쓰지 않는다")


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        try:
            value = value.item()
        except (AttributeError, ValueError):
            pass
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    return value


def write_report(out: Path, payload: Mapping[str, Any]) -> Path:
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


def _header(run_id: str) -> dict[str, Any]:
    return {"sprint": SPRINT, "sealed": False, "run_id": run_id, "generated_at": kst_now(),
            "report": REPORT, "decision": DECISION}


def run(results: Path, out: Path) -> tuple[Path, int]:
    results, out = Path(results), Path(out)
    guard_destination(out, results)
    try:
        body = build(results)
    except Stop as error:
        run_id = ""
        try:
            found = _read_json(results / "run_meta.json").get("run_id")
            run_id = found if isinstance(found, str) else ""
        except Stop:
            pass
        return write_report(out, {**_header(run_id), "status": "not_run", "status_reasons": [str(error)]}), EXIT_NOT_RUN
    return write_report(out, {**_header(body.pop("run_id")), **body}), 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m src.decision.clv_distribution_report",
                                     description="끝난 실행의 고객별 고객 가치 예측으로 분포 묶음(clv_distribution.json)을 만든다 — 모델을 다시 돌리지 않는다")
    parser.add_argument("--results", required=True, type=Path, help="실행의 결과 폴더(results/sprint-v0/RUN_ID)")
    parser.add_argument("--out", required=True, type=Path, help="쓸 파일(.json) — 보통 같은 폴더의 clv_distribution.json")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    path, code = run(args.results, args.out)
    body = json.loads(path.read_text(encoding="utf-8"))
    print(f"clv_distribution: {path}")
    print(f"  status={body['status']}")
    for reason in body.get("status_reasons", []):
        print(f"  - {reason}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
