"""코호트 · 이탈 직전 행동 · 여정 보고서 CLI — 끝난 실행의 관측 기록으로 ``cohort_journey.json`` 을 만든다 (#221 · SRS ANA-001~006).

    python -m src.decision.cohort_report --results <results/sprint-v0/RUN_ID> --out <…/cohort_journey.json>

정의 · 창 · 하지 않은 것은 ``docs/decisions/DR-221-cohort-journey.md`` 에 있다. 계산은 `cohort_journey` 의 순수 함수가 한다.

읽는 것 — 모두 그 실행이 남긴 공개 기록이다.
  - 결과 폴더의 ``run_meta.json`` · ``strategy_comparison.json`` · ``split_roster.csv``(탐색 RCT 배정 팔).
  - 본선 관측 이벤트(``run_meta.raw_roots.main``)와 무처치 분기 S0 의 관측 이벤트(``raw_roots.S0``) — 측정 계층 Sink 출력.
  - 본선 교환 묶음의 고객 명부(가입일) — `exchange.read_exchange`. 실행의 Eligible 판정이 쓰는 그 명부다.
**읽지 않는 것** — 숨김 영역 · 정답지 · 시뮬레이터 코드 · 모델 파일. 모델을 학습하거나 평가하지 않는다. 실행 루프(`run_sprint`)를
바꾸지 않는 별도 명령이다.

입력을 믿는 근거:
  - 이벤트 폴더는 `observation_contract.verify_event_run` 으로 실행 기록(파일 목록 · 바이트 다이제스트 · 원시 행 수)과 대조하고, 그
    파일들의 크기 · 수정 시각이 **이 실행이 읽은 때의 지문**(``run_meta.event_read_evidence.t2`` · ``strategy_details.S0
    .event_read_evidence``)과 같아야 쓴다. 다 읽은 뒤 다시 대조한다(읽는 도중 바뀌면 멈춘다).
  - 라벨(이탈)은 학습과 같은 `sprint_table.build_outcomes` 로 낸다. 관측 근거는 이 실행이 기록한 라벨 관측 판정
    (``run_meta.label_observation`` — status ok)을 그대로 넘긴다. 라벨 모집단 수는 실행이 기록한 t1 관측 고객 수
    (``run_meta.rct.n_population``)와 같아야 쓴다.
  - 배정 팔은 ``split_roster.csv`` 바이트의 sha256 이 ``run_meta.split_roster.file_sha256`` 과 같아야 쓴다.

상태: 본선 대조가 실패하면 ``not_run``(수치 없음, 종료 코드 3). S0 대조만 실패하면 잔존율의 관측 끝이 t2 로 줄고 ``partial``.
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
REPORT = "cohort_journey"
DECISION = "docs/decisions/DR-221-cohort-journey.md"
ROSTER_FILE = "split_roster.csv"
PICTURE = "cohort_retention.png"
TREATED_ARMS = frozenset({"T1", "T2", "T3", "T4"})
EXIT_NOT_RUN = 3


class Stop(Exception):
    """입력을 믿을 근거가 없다 — 수치를 내지 않는다."""


def _read_json(path: Path) -> dict[str, Any]:
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise Stop(f"{path.name} 이 없다") from error
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise Stop(f"{path.name} 을 읽을 수 없다: {error}") from error
    if not isinstance(body, dict):
        raise Stop(f"{path.name} 최상위가 객체가 아니다")
    return body


def _ts(value: Any, what: str) -> pd.Timestamp:
    try:
        stamp = pd.Timestamp(value)
    except (TypeError, ValueError) as error:
        raise Stop(f"{what} 을 시각으로 읽을 수 없다: {value!r}") from error
    if pd.isna(stamp) or stamp.tzinfo is None:
        raise Stop(f"{what} 에 시간대가 없거나 비었다: {value!r}")
    return stamp


def read_run(results: Path) -> dict[str, Any]:
    """실행 기록에서 이 보고서가 쓰는 값을 꺼내고 서로 맞는지 본다."""
    meta = _read_json(results / "run_meta.json")
    comparison = _read_json(results / "strategy_comparison.json")
    run_id = meta.get("run_id")
    if not isinstance(run_id, str) or not run_id or comparison.get("run_id") != run_id:
        raise Stop("run_meta 와 strategy_comparison 의 run_id 가 없거나 다르다")
    timeline = meta.get("timeline") or {}
    start, t1, t2, end = (_ts(timeline.get(k), f"timeline.{k}") for k in ("start", "t1", "t2", "end"))
    if not start < t1 < t2 <= end:
        raise Stop("timeline 이 start < t1 < t2 ≤ end 가 아니다")
    window = meta.get("label_window_days")
    if type(window) is not int or window <= 0 or t1 + pd.Timedelta(days=window) > t2:
        raise Stop("라벨 창(label_window_days)이 없거나 t1 + 창이 t2 를 넘는다")
    roots = meta.get("raw_roots") or {}
    evidence = (meta.get("event_read_evidence") or {}).get("t2")
    if not isinstance(roots.get("main"), str) or not isinstance(evidence, Mapping) or evidence.get("status") != "ok":
        raise Stop("본선 이벤트 폴더 또는 그 읽기 근거(event_read_evidence.t2)가 없다")
    s0 = ((comparison.get("strategy_details") or {}).get("S0") or {}).get("event_read_evidence")
    return {"run_id": run_id, "meta": meta, "comparison": comparison, "start": start, "t1": t1, "t2": t2, "end": end,
            "window_days": window, "main_root": Path(roots["main"]), "main_evidence": evidence,
            "s0_root": Path(roots["S0"]) if isinstance(roots.get("S0"), str) else None,
            "s0_evidence": s0 if isinstance(s0, Mapping) else None}


def verify_stream(root: Path, evidence: Mapping[str, Any], history: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """실행 기록 대조(`verify_event_run`) + 이 실행이 읽은 때의 파일 지문과 같은가.

    분기 폴더는 실행 루프(`run_sprint._branch_proof`)와 같은 순서로 본다 — 폴더 안 사슬만으로 먼저, 안 되면 본선 머리(``history``)를
    외부 부모로 두고 다시.
    """
    from src.decision.observation_contract import verify_event_run

    audit = verify_event_run(root, evidence.get("run_id"))
    if audit.get("status") != "ok" and history is not None:
        local = audit.get("reason")
        audit = verify_event_run(root, evidence.get("run_id"), history_evidence=history)
        if audit.get("status") != "ok":
            raise Stop(f"{root} 실행 기록 대조 실패: 폴더 안 사슬 {local}; 본선 머리 기준 {audit.get('reason')}")
    if audit.get("status") != "ok":
        raise Stop(f"{root} 실행 기록 대조 실패: {audit.get('reason')}")
    recorded = evidence.get("fingerprints")
    if not isinstance(recorded, Mapping) or not recorded:
        raise Stop(f"{root} 의 실행 당시 파일 지문 기록이 없다")
    now = {k: list(v) for k, v in audit["fingerprints"].items()}
    if now != {k: list(v) for k, v in recorded.items()}:
        raise Stop(f"{root} 의 파일이 실행이 읽은 때와 다르다(목록 · 크기 · 수정 시각)")
    return audit


def _restat(root: Path, fingerprints: Mapping[str, Any]) -> None:
    for name, (size, mtime) in fingerprints.items():
        stat = (root / name).stat()
        if (stat.st_size, stat.st_mtime_ns) != (size, mtime):
            raise Stop(f"{root / name} 이 읽는 도중 바뀌었다")


def read_stream(root: Path, fingerprints: Mapping[str, Any], *, t1: pd.Timestamp, window: tuple[pd.Timestamp, pd.Timestamp],
                first_seen: bool) -> dict[str, Any]:
    """대조한 파일만 읽어 필요한 행만 남긴다 — 구매 전부 · 이탈 직전 창의 활동 · (본선이면) 고객별 t1 이전 첫 이벤트 한 행.

    `data.load_events` 와 같은 규칙: 시각에 오프셋이 없으면 멈추고, 같은 `event_id` 는 파일 순서의 첫 행만 남긴다.
    """
    from src.decision.features.sprint_table import ACTIVITY, EVENT_TYPES
    from src.decision.observation_contract import read_event_part

    keep_p = ["event_id", "customer_id", "timestamp", "event_type", "order_id", "order_amount"]
    keep_w = ["event_id", "customer_id", "timestamp", "event_type", "session_id", "order_id", "order_amount"]
    purchases, windows, firsts = [], [], []
    rows = 0
    lo, hi = window
    for name in sorted(fingerprints):
        frame = read_event_part(root / name)
        rows += len(frame)
        if frame.empty:
            continue
        missing = [c for c in set(keep_p + keep_w) if c not in frame.columns]
        for column in missing:
            frame[column] = None
        raw = frame["timestamp"].astype("string")
        naive = raw.notna() & ~raw.str.contains(r"(?:Z|[+-]\d{2}:?\d{2})$", regex=True, na=False)
        if naive.any():
            raise Stop(f"{name}: timestamp 에 UTC 오프셋이 없다 — 순간을 특정할 수 없다")
        frame["timestamp"] = pd.to_datetime(raw, utc=True, format="ISO8601").dt.tz_convert("Asia/Seoul")
        kinds = frame["event_type"].astype(str)
        purchases.append(frame.loc[kinds.eq("purchase"), keep_p])
        in_window = (frame["timestamp"] >= lo) & (frame["timestamp"] < hi) & kinds.isin(ACTIVITY)
        windows.append(frame.loc[in_window, keep_w])
        if first_seen:
            early = frame[(frame["timestamp"] < t1) & kinds.isin(EVENT_TYPES)]
            if len(early):
                firsts.append(early.sort_values("timestamp", kind="mergesort")
                              .drop_duplicates("customer_id")[["event_id", "customer_id", "timestamp", "event_type"]])
    _restat(root, fingerprints)

    def dedupe(parts: list[pd.DataFrame], columns: list[str]) -> tuple[pd.DataFrame, int]:
        frame = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=columns)
        before = len(frame)
        frame = frame.drop_duplicates("event_id", keep="first")
        return frame.sort_values(["timestamp", "event_id"], kind="mergesort").reset_index(drop=True), before - len(frame)

    p, p_dup = dedupe(purchases, keep_p)
    w, w_dup = dedupe(windows, keep_w)
    for frame in (p, w):
        frame["order_amount"] = pd.to_numeric(frame["order_amount"], errors="raise").astype("Int64")
    out = {"purchases": p, "window": w, "raw_rows": rows, "n_files": len(fingerprints),
           "duplicate_event_ids": {"purchase": p_dup, "window": w_dup}}
    if first_seen:
        f = pd.concat(firsts, ignore_index=True) if firsts else pd.DataFrame(columns=["customer_id", "timestamp"])
        out["first_seen"] = f.sort_values("timestamp", kind="mergesort").drop_duplicates("customer_id").reset_index(drop=True)
    return out


def label_frame(purchases: pd.DataFrame, first_seen: pd.DataFrame) -> pd.DataFrame:
    """`build_outcomes` 에 넘길 표 — 구매 전부 + 고객별 t1 이전 첫 이벤트 한 행.

    `build_outcomes` 가 쓰는 것은 (1) t1 이전 관측 이벤트가 있는 고객 목록(`population`)과 (2) 라벨 창의 구매뿐이다. 이 둘이 전체
    이벤트 표와 같으므로 라벨도 같다(시험 `test_label_frame_equals_full_events` 가 대조한다). 28M 행을 다 들지 않으려고 줄인다.
    """
    marker = first_seen.assign(order_id=None, order_amount=pd.NA)
    frame = pd.concat([purchases, marker[purchases.columns]], ignore_index=True)
    frame["order_amount"] = frame["order_amount"].astype("Int64")
    return frame.drop_duplicates("event_id", keep="first")


def read_roster(results: Path, meta: Mapping[str, Any]) -> dict[str, str]:
    """탐색 RCT 배정 팔(t1) — 결과 폴더 사본의 sha256 이 실행 기록과 같을 때만."""
    record = meta.get("split_roster") if isinstance(meta.get("split_roster"), Mapping) else None
    if not (record and record.get("status") == "ok" and record.get("file") == ROSTER_FILE
            and isinstance(record.get("file_sha256"), str)):
        raise Stop("run_meta.split_roster 에 ok · 파일 · 지문 기록이 없다")
    path = results / ROSTER_FILE
    if path.is_symlink() or not path.is_file():
        raise Stop(f"{ROSTER_FILE} 이 없다")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != record["file_sha256"]:
        raise Stop(f"{ROSTER_FILE} 의 sha256 이 실행 기록과 다르다")
    frame = pd.read_csv(io.BytesIO(data), dtype=str, keep_default_na=False)
    if not {"customer_id", "origin", "rct_arm"} <= set(frame.columns):
        raise Stop(f"{ROSTER_FILE} 에 customer_id · origin · rct_arm 열이 없다")
    t1 = frame[frame["origin"] == "t1"]
    if t1.empty or t1["customer_id"].duplicated().any():
        raise Stop(f"{ROSTER_FILE} 의 t1 행이 없거나 고객이 겹친다")
    return dict(zip(t1["customer_id"], t1["rct_arm"]))


def _observation(meta: Mapping[str, Any], t1: pd.Timestamp, window_days: int) -> dict[str, Any]:
    """이 실행이 기록한 t1 라벨 관측 판정을 `build_outcomes` 의 입력 형식으로 — 새 근거를 만들지 않는다."""
    record = meta.get("label_observation")
    if not isinstance(record, Mapping) or record.get("status") != "ok":
        raise Stop("run_meta.label_observation 이 ok 가 아니다 — 라벨을 낼 근거가 없다")
    if (_ts(record.get("window_start"), "label_observation.window_start") != t1
            or _ts(record.get("window_end"), "label_observation.window_end") != t1 + pd.Timedelta(days=window_days)):
        raise Stop("기록된 라벨 관측 창이 [t1, t1 + label_window_days) 가 아니다")
    return {"start": record.get("observation_start"), "end": record.get("observation_end"), "run_id": record.get("run_id"),
            "rejected": record.get("rejected"), "read_complete": record.get("read_complete"),
            "purchase_generated": record.get("purchase_generated")}


def draw_retention(retention: Mapping[str, Any], path: Path) -> dict[str, Any]:
    """ANA-003 — 가입월 코호트 잔존 곡선 그림. 값이 없는 달은 선을 끊는다(0 으로 그리지 않는다)."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError as error:
        return {"file": None, "status": "not_run", "reason": f"matplotlib 없음: {error}"}
    cohorts = [c for c in retention["cohorts"] if isinstance(c.get("retention"), Mapping)]
    if not cohorts:
        return {"file": None, "status": "not_run", "reason": "잔존율이 있는 코호트가 없다"}
    fig, ax = plt.subplots(figsize=(9, 5), dpi=120)
    months = list(range(1, int(retention["max_offset"]) + 1))
    for c in cohorts:
        ys = [c["retention"].get(str(m)) for m in months]
        ax.plot(months, [math.nan if y is None else y for y in ys], marker="o", linewidth=1.2,
                label=f"{c['cohort']} (n={c['size']})")
    ax.set_xlabel("Months since signup")
    ax.set_ylabel("Customers with an order in that month")
    ax.set_xticks(months)
    ax.set_ylim(bottom=0)
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.grid(alpha=0.3)
    ax.legend(fontsize=7, ncol=2, title="Signup month", title_fontsize=8)
    ax.set_title("Signup-month cohort retention (virtual customers)")
    fig.tight_layout()
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    os.close(fd)
    try:
        fig.savefig(tmp, format="png")
        os.replace(tmp, path)
    finally:
        plt.close(fig)
        Path(tmp).unlink(missing_ok=True)
    return {"file": path.name, "status": "ok", "reason": None}


def _same_file(a: Path, b: Path) -> bool:
    try:
        if a.exists() and b.exists() and os.path.samefile(a, b):
            return True
    except OSError:
        pass
    return os.path.normcase(str(a.resolve())) == os.path.normcase(str(b.resolve()))


def guard_destination(out: Path, protected: list[Path]) -> None:
    """목적지가 읽은 기록과 같은 파일이거나, 이 CLI 가 쓴 보고서가 아닌 기존 파일이면 멈춘다(그림도 같다)."""
    if out.suffix != ".json":
        raise SystemExit(f"--out 은 .json 파일이다({out})")
    picture = out.parent / PICTURE
    for path in protected:
        if _same_file(out, path) or _same_file(picture, path):
            raise SystemExit(f"--out({out}) 또는 그림이 읽는 기록({path})과 같은 파일이다 — 입력을 덮어쓰지 않는다")
    for target in (out, picture):
        if target.is_symlink() or (target.exists() and not target.is_file()):
            raise SystemExit(f"{target} 가 일반 파일이 아니다 — 쓰지 않는다")
    ours = False
    if out.exists():
        try:
            body = json.loads(out.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            body = None
        ours = isinstance(body, dict) and body.get("report") == REPORT and body.get("decision") == DECISION
        if not ours:
            raise SystemExit(f"{out} 가 이미 있고 이 CLI 가 쓴 보고서가 아니다 — 덮어쓰지 않는다")
    if picture.exists() and not ours:
        raise SystemExit(f"{picture} 가 이미 있는데 이 CLI 의 보고서가 없다 — 덮어쓰지 않는다")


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


NOT_DONE = [
    {"item": "세그먼트 ROI(이슈 #221 셋째 줄)",
     "reason": "실행 루프가 세그먼트 단위 전략 결과를 내지 않는다 — `analytics.roi_by_segment` 가 계산 불가로 말한다. "
               "세그먼트별 예산 배분은 budget_allocation.json 의 segments 에 이미 있다"},
    {"item": "가입 시점을 모르는 고객의 코호트",
     "reason": "가입일이 관측 시작일로 적힌 고객(그 전부터 있던 고객 포함)은 경과 개월을 셀 수 없어 잔존율을 내지 않는다 — 이탈률만 낸다"},
]


def _header(run_id: str) -> dict[str, Any]:
    return {"sprint": SPRINT, "sealed": False, "run_id": run_id, "generated_at": kst_now(),
            "report": REPORT, "decision": DECISION}


def build(results: Path) -> dict[str, Any]:
    """보고서 본문. 본선 대조 실패 · 라벨 근거 없음은 `Stop` — 호출자가 not_run 으로 쓴다."""
    from src.decision import cohort_journey as cj
    from src.decision.features.sprint_table import build_outcomes
    from src.measurement import exchange
    from src.measurement.sink import EventSource

    ctx = read_run(results)
    t1, t2 = ctx["t1"], ctx["t2"]
    window = (t1 - pd.Timedelta(days=cj.PRE_CHURN_DAYS), t1)
    main_audit = verify_stream(ctx["main_root"], ctx["main_evidence"])
    main = read_stream(ctx["main_root"], main_audit["fingerprints"], t1=t1, window=window, first_seen=True)
    reasons: list[str] = []
    inputs: dict[str, Any] = {
        "main": {"root": str(ctx["main_root"]), "status": "ok", "verified_run_ids": main_audit["verified_run_ids"],
                 "n_files": main["n_files"], "raw_rows": main["raw_rows"], "fingerprints": "실행 기록과 같음",
                 "duplicate_event_ids": main["duplicate_event_ids"]},
    }
    observed_end = t2
    s0_purchases = None
    if ctx["s0_root"] is not None and ctx["s0_evidence"] is not None and ctx["s0_evidence"].get("status") == "ok":
        try:
            s0_audit = verify_stream(ctx["s0_root"], ctx["s0_evidence"], history=main_audit)
            s0 = read_stream(ctx["s0_root"], s0_audit["fingerprints"], t1=t1, window=window, first_seen=False)
            if not s0["purchases"].empty and s0["purchases"]["timestamp"].min() < t2:
                raise Stop("S0 분기에 t2 이전 구매가 있다 — 본선과 겹친다")
            s0_purchases, observed_end = s0["purchases"], ctx["end"]
            inputs["S0"] = {"root": str(ctx["s0_root"]), "status": "ok", "verified_run_ids": s0_audit["verified_run_ids"],
                            "n_files": s0["n_files"], "raw_rows": s0["raw_rows"], "fingerprints": "실행 기록과 같음",
                            "duplicate_event_ids": s0["duplicate_event_ids"],
                            "used_for": "잔존율의 t2 뒤 달(무처치 분기 — 캠페인 없이 이어진 세계)"}
        except Stop as error:
            inputs["S0"] = {"root": str(ctx["s0_root"]), "status": "not_run", "reason": str(error)}
            reasons.append(f"S0 분기를 쓰지 못해 잔존율의 관측 끝이 t2 다: {error}")
    else:
        inputs["S0"] = {"status": "not_run", "reason": "S0 분기 읽기 근거가 없다"}
        reasons.append("S0 분기 읽기 근거가 없어 잔존율의 관측 끝이 t2 다")

    bundle = exchange.read_exchange(exchange.default_roots(ctx["main_root"])[EventSource.SIMULATOR], EventSource.SIMULATOR)
    if bundle is None or not bundle.signup_dates:
        raise Stop("본선 교환 묶음의 고객 명부(가입일)가 없다")
    signups = dict(bundle.signup_dates)
    inputs["roster"] = {"source": "본선 교환 묶음 customers.jsonl (exchange.read_exchange)", "n_customers": len(signups),
                        "generated_at": bundle.generated_at.isoformat()}

    purchases_all = main["purchases"] if s0_purchases is None else pd.concat(
        [main["purchases"], s0_purchases], ignore_index=True).drop_duplicates("event_id", keep="first")
    retention = cj.signup_cohort_retention(signups, purchases_all, ctx["start"], observed_end, flag_window=(t1, t2))

    sections: dict[str, Any] = {"retention": {"status": "ok", **retention}}
    try:
        arms = read_roster(results, ctx["meta"])
        treated = sorted(c for c, arm in arms.items() if arm in TREATED_ARMS)
        observation = _observation(ctx["meta"], t1, ctx["window_days"])
        outcomes = build_outcomes(label_frame(main["purchases"], main["first_seen"]), t1,
                                  window_days=ctx["window_days"], observation=observation)
        recorded = (ctx["meta"].get("rct") or {}).get("n_population")
        if type(recorded) is not int or recorded != len(outcomes):
            raise Stop(f"라벨 모집단 {len(outcomes)}명이 실행이 기록한 t1 관측 고객 수({recorded!r})와 다르다")
        inputs["label"] = {"index_time": t1.isoformat(), "window_days": ctx["window_days"],
                           "n_population": len(outcomes), "population_check": "run_meta.rct.n_population 과 같음",
                           "observation": "run_meta.label_observation(status ok) 그대로",
                           "excluded": {"rule": "탐색 RCT 처치군 T1~T4 — [t1, t2) 에 쿠폰 · 메시지를 받아 이탈 여부가 처치의 영향을 받는다",
                                        "n": len(set(treated) & set(outcomes.index.astype(str))),
                                        "source": f"{ROSTER_FILE}(run_meta.split_roster.file_sha256 과 같음)"}}
        sections["cohort_churn"] = {"status": "ok", **cj.cohort_churn(signups, outcomes, ctx["start"], exclude=treated)}
        sections["pre_churn_patterns"] = {"status": "ok", **cj.pre_churn_patterns(main["window"], outcomes, t1, exclude=treated)}
        sections["pre_churn_frequency"] = {"status": "ok", **cj.pre_churn_frequency(main["window"], outcomes, t1, exclude=treated)}
        sections["journey_funnel"] = {"status": "ok", **cj.journey_funnel(signups, main["purchases"], outcomes, ctx["start"], t1,
                                                                         exclude=treated)}
    except (Stop, ValueError) as error:
        for key in ("cohort_churn", "pre_churn_patterns", "pre_churn_frequency", "journey_funnel"):
            sections[key] = {"status": "not_run", "reason": str(error)}
        reasons.append(f"라벨이 필요한 분석(코호트 이탈률 · 이탈 직전 행동 · 여정)을 내지 못했다: {error}")
    status = "ok" if not reasons else "partial"
    return {"run_id": ctx["run_id"], "status": status, "status_reasons": reasons,
            "timeline": {k: ctx[k].isoformat() for k in ("start", "t1", "t2", "end")},
            "inputs": inputs, **sections, "not_done": NOT_DONE}


def run(results: Path, out: Path) -> tuple[Path, int]:
    results = Path(results)
    guard_destination(out, [results / "run_meta.json", results / "strategy_comparison.json", results / ROSTER_FILE])
    try:
        body = build(results)
    except Stop as error:
        meta_id = None
        try:
            meta_id = _read_json(results / "run_meta.json").get("run_id")
        except Stop:
            pass
        payload = {**_header(meta_id if isinstance(meta_id, str) else ""), "status": "not_run",
                   "status_reasons": [str(error)], "not_done": NOT_DONE}
        return write_report(out, payload), EXIT_NOT_RUN
    picture = draw_retention(body["retention"], out.parent / PICTURE) if body["retention"].get("status") == "ok" else None
    payload = {**_header(body.pop("run_id")), **body,
               "retention_curve": picture or {"file": None, "status": "not_run", "reason": "잔존율 없음"}}
    return write_report(out, payload), 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.decision.cohort_report",
        description="끝난 실행의 관측 기록으로 cohort_journey.json(가입월 코호트 · 이탈 직전 행동 · 여정, ANA-001~006)을 만든다")
    parser.add_argument("--results", type=Path, required=True, help="결과 폴더 (results/sprint-v0/<RUN_ID>)")
    parser.add_argument("--out", type=Path, required=True,
                        help="쓸 파일 (…/cohort_journey.json). 같은 폴더에 cohort_retention.png 도 쓴다")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    path, code = run(args.results, args.out)
    body = json.loads(path.read_text(encoding="utf-8"))
    print(f"cohort_journey: {path}")
    print(f"  status={body['status']}")
    for reason in body.get("status_reasons", []):
        print(f"  - {reason}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
