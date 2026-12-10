"""순서 · 여정 Feature 를 끝난 실행의 관측 기록으로 계산해 보는 명령 (SRS FE-006 · FE-008 · feature_dictionary F36 ~ F41).

    python -m src.decision.features.sequence_journey_report --results <results/sprint-v0/RUN_ID> --out <요약.json> [--table <고객별.parquet>]

**봉인 뒤에 더한 별도 명령이다(2026-12-10).** 실행 루프 · 모델 · 전략을 바꾸지 않고, 모델을 학습하거나 평가하지 않는다.
코호트 · 여정 보고서(`cohort_report`)와 같은 방식으로 끝난 실행이 남긴 공개 기록만 읽는다.

  - 본선 관측 이벤트(``run_meta.raw_roots.main``) — `cohort_report.verify_stream` 으로 실행 기록 · 읽은 때의 파일 지문과 대조한다.
  - 공통 명부(``split_roster.csv``) — sha256 이 실행 기록과 같을 때만. 역할(`train` · `validation`)과 기준일을 여기서 읽는다.
  - 본선 교환 묶음의 고객 명부(가입일) — `cohort_report.verify_signups` 로 대조한다.
**읽지 않는 것** — 숨김 영역 · 정답지 · 시뮬레이터 코드 · 모델 파일 · 라벨.

무엇을 계산하나
  - 순서 Feature: 표현의 축과 군집의 중심은 **학습 역할 고객의 앞 기준일(t_prior) 전 기록만으로** 정하고, 검증 역할 고객에게는
    뒤 기준일(t1) 전 기록에 그 축 · 중심을 적용만 한다(모델의 시간 순서 검증과 같은 방향).
  - 여정 Feature: 명부의 고객 전부에 대해 t1 기준. 가입 시점을 아는 고객만 값이 있고 나머지는 사유가 남는다.
요약 파일에는 고객 수 · 분포 같은 집계만 싣는다. 고객별 값은 ``--table`` 을 줄 때만 따로 쓴다.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.decision.cohort_report import Stop, _restat, read_roster_frame, read_run, verify_signups, verify_stream
from src.decision.features import journey_features as jf
from src.decision.features import sequence_features as sf

NOTE = ("봉인 뒤에 더한 계산이다 — 저장된 모델 · 학습 · 전략에는 들어가지 않았다. 표현 방식(종류 비중 · 이어진 종류 비중 · 간격 요약의 "
        "주성분)과 군집 수는 이번에 고른 구현 선택이다(다른 표현과 견주지 않았다). 가상 고객의 시뮬레이션 기록으로 계산했다.")


def _partition_day(name: str) -> str | None:
    for piece in Path(name).parts:
        if piece.startswith("date="):
            return piece[5:]
    return None


def read_events(root: Path, fingerprints: dict[str, Any], *, until: pd.Timestamp, customers: set[str],
                sequence_customers: set[str]) -> dict[str, Any]:
    """``until`` 전의 이벤트만 — 순서 Feature 용 세 열(고객 · 시각 · 종류 + 파일 순서 번호, ``sequence_customers`` 만)과 구매 행."""
    from src.decision.observation_contract import read_event_part

    last_day = (until - pd.Timedelta(days=1)).strftime("%Y-%m-%d")      # 파티션은 KST 날짜다 — until 이 그날 0시면 전날까지
    slim, purchases, rows, read = [], [], 0, 0
    for name in sorted(fingerprints):
        day = _partition_day(name)
        if day is not None and day > last_day and until == until.normalize():
            continue
        frame = read_event_part(root / name)
        read += 1
        if frame.empty:
            continue
        raw = frame["timestamp"].astype("string")
        naive = raw.notna() & ~raw.str.contains(r"(?:Z|[+-]\d{2}:?\d{2})$", regex=True, na=False)
        if naive.any():
            raise Stop(f"{name}: timestamp 에 UTC 오프셋이 없다 — 순간을 특정할 수 없다")
        frame["timestamp"] = pd.to_datetime(raw, utc=True, format="ISO8601").dt.tz_convert("Asia/Seoul")
        frame = frame[(frame["timestamp"] < until) & frame["customer_id"].astype(str).isin(customers)]
        frame = frame.drop_duplicates("event_id", keep="first")
        part = frame.loc[frame["customer_id"].astype(str).isin(sequence_customers), ["customer_id", "timestamp", "event_type"]].copy()
        part["event_id"] = np.arange(rows, rows + len(part), dtype=np.int64)       # 파일 · 줄 순서 — 같은 시각의 순서를 정한다
        rows += len(part)
        part["customer_id"] = part["customer_id"].astype("category")
        part["event_type"] = part["event_type"].astype("category")
        slim.append(part)
        bought = frame[frame["event_type"].astype(str) == "purchase"]
        for column in ("order_id", "order_amount"):
            if column not in bought.columns:
                bought = bought.assign(**{column: None})
        purchases.append(bought[["event_id", "customer_id", "timestamp", "order_id", "order_amount"]])
    _restat(root, fingerprints)
    events = pd.concat(slim, ignore_index=True) if slim else pd.DataFrame(columns=["customer_id", "timestamp", "event_type", "event_id"])
    events["customer_id"] = events["customer_id"].astype(str)
    events["event_type"] = events["event_type"].astype(str)
    bought = pd.concat(purchases, ignore_index=True) if purchases else pd.DataFrame(
        columns=["event_id", "customer_id", "timestamp", "order_id", "order_amount"])
    bought["order_amount"] = pd.to_numeric(bought["order_amount"], errors="raise").astype("Int64")
    return {"events": events, "purchases": bought, "n_files_read": read, "n_rows_kept": int(len(events))}


def _last(events: pd.DataFrame, ids: list[str], before: pd.Timestamp, length: int) -> pd.DataFrame:
    """고객마다 ``before`` 전 마지막 ``length`` 개만 남긴다 — 큰 표를 통째로 넘기지 않으려는 사전 정리(결과는 같다)."""
    frame = events[(events["timestamp"] < before) & events["customer_id"].isin(set(ids))]
    frame = frame.sort_values(["customer_id", "timestamp", "event_id"], kind="mergesort")
    return frame.groupby("customer_id", sort=False).tail(length)


def _sizes(labels: pd.Series) -> dict[str, int]:
    counts = labels.dropna().value_counts()
    return {name: int(counts[name]) for name in sorted(counts.index)}


def build(results: Path) -> tuple[dict[str, Any], pd.DataFrame]:
    from src.measurement import exchange
    from src.measurement.sink import EventSource

    ctx = read_run(results)
    meta, t1 = ctx["meta"], ctx["t1"]
    origin = ((meta.get("split_roster") or {}).get("origins") or {}).get("t_prior") or {}
    if not isinstance(origin.get("index_time"), str):
        raise Stop("run_meta.split_roster.origins.t_prior.index_time 이 없다 — 학습 역할의 기준일을 알 수 없다")
    t_prior = pd.Timestamp(origin["index_time"]).tz_convert("Asia/Seoul")
    if not ctx["start"] < t_prior < t1:
        raise Stop("앞 기준일이 관측 시작과 t1 사이가 아니다")
    roster = read_roster_frame(results, meta)
    train = sorted(roster.loc[(roster["origin"] == "t_prior") & (roster.get("role") == "train"), "customer_id"])
    valid = sorted(roster.loc[(roster["origin"] == "t1") & (roster.get("role") == "validation"), "customer_id"])
    if len(train) < 2 or not valid:
        raise Stop("공통 명부에 학습(t_prior · train) 또는 검증(t1 · validation) 역할 고객이 없다")

    bundle = exchange.read_exchange(exchange.default_roots(ctx["main_root"])[EventSource.SIMULATOR], EventSource.SIMULATOR)
    if bundle is None or not bundle.signup_dates:
        raise Stop("본선 교환 묶음의 고객 명부(가입일)가 없다")
    signups = {str(c): d for c, d in bundle.signup_dates.items()}
    link = verify_signups(signups, bundle.generated_at, ctx, results)

    audit = verify_stream(ctx["main_root"], ctx["main_evidence"])
    wanted = set(train) | set(valid) | set(signups)
    read = read_events(ctx["main_root"], audit["fingerprints"], until=t1, customers=wanted,
                       sequence_customers=set(train) | set(valid))
    events = read["events"]

    # 순서 Feature — 축 · 중심은 학습 역할 고객의 t_prior 전 기록으로만 정한다.
    recent_train = sf.recent_event_tokens(_last(events, train, t_prior, sf.SEQUENCE_LENGTH), train, t_prior)
    profile_train = sf.sequence_profile(recent_train)
    embedding = sf.SequenceEmbedding.fit(profile_train)
    vectors_train = embedding.transform(profile_train)
    clusters = sf.PatternClusters.fit(vectors_train)
    recent_valid = sf.recent_event_tokens(_last(events, valid, t1, sf.SEQUENCE_LENGTH), valid, t1)
    vectors_valid = embedding.transform(sf.sequence_profile(recent_valid))

    def table_of(recent: sf.RecentEvents, vectors: np.ndarray, origin_name: str) -> pd.DataFrame:
        has = recent.lengths > 0
        label = clusters.assign(vectors)
        index = pd.Index(recent.customer_ids, name="customer_id")
        return pd.DataFrame({
            "origin": origin_name,
            "recent_event_sequence_embedding": pd.Series([vectors[i].tolist() if has[i] else None for i in range(len(has))], index=index, dtype=object),
            "behavior_pattern_cluster_id": pd.Series([f"P{label[i]}" if has[i] else None for i in range(len(has))], index=index, dtype=object),
            "sequence_length": pd.Series(recent.lengths.astype(int), index=index),
            "sequence_status": pd.Series(np.where(has, sf.STATUS_OK, sf.STATUS_NO_EVENTS), index=index, dtype=object),
        }, index=index)

    seq_train, seq_valid = table_of(recent_train, vectors_train, "t_prior"), table_of(recent_valid, vectors_valid, "t1")

    journey = jf.journey_features(signups, read["purchases"], ctx["start"], t1)
    known = journey[journey["journey_status"] == jf.STATUS_OK]
    stage_counts = known["current_journey_stage"].value_counts()

    def side(table: pd.DataFrame, at: pd.Timestamp) -> dict[str, Any]:
        return {"index_time": at.isoformat(), "n_customers": int(len(table)),
                "n_with_value": int((table["sequence_status"] == sf.STATUS_OK).sum()),
                "n_no_events_before_index_time": int((table["sequence_status"] == sf.STATUS_NO_EVENTS).sum()),
                "median_sequence_length": float(table["sequence_length"].median()),
                "cluster_sizes": _sizes(table["behavior_pattern_cluster_id"])}

    summary = {
        "run_id": ctx["run_id"], "status": "ok" if link["status"] == "ok" else "partial",
        "status_reasons": [] if link["status"] == "ok" else [f"가입일 명부를 실행 기록과 전부 대조하지 못했다: {link.get('reason')}"],
        "note": NOTE,
        "inputs": {"main": {"verified_run_ids": audit["verified_run_ids"], "n_files_read": read["n_files_read"],
                            "n_event_rows_kept": read["n_rows_kept"], "fingerprints": "실행 기록과 같음"},
                   "roster": "split_roster.csv(run_meta.split_roster.file_sha256 과 같음)",
                   "signups": {"n_customers": len(signups), "run_link": link}},
        "sequence": {
            "features": ["recent_event_sequence_embedding", "behavior_pattern_cluster_id"],
            "definition": f"최근 {sf.SEQUENCE_LENGTH}개 이벤트의 종류 비중 · 이어진 종류 비중 · 간격 요약을 학습 역할 고객으로 표준화해 "
                          f"주성분 {sf.EMBEDDING_DIM}개에 놓은 값, 그 값의 k-평균 군집 {sf.N_CLUSTERS}개(seed 42)",
            "fitted_on": {"role": "train", **side(seq_train, t_prior), "n_fit_rows": embedding.n_train},
            "applied_to": {"role": "validation", **side(seq_valid, t1)},
        },
        "journey": {
            "features": ["current_journey_stage", "days_in_current_stage", "days_signup_to_first_purchase", "repurchase_count"],
            "definition": f"단계 = 기준일 전 주문 수(0 · 1 · 2 이상 · {jf.LOYAL_MIN_ORDERS} 이상 = 가입 · 첫 구매 · 재구매 · 충성). 규칙은 DR-221 과 같다",
            "index_time": t1.isoformat(), "n_customers": int(len(journey)), "coverage": jf.coverage(journey),
            "stage_counts": {name: int(stage_counts.get(name, 0)) for name in jf.STAGES},
            "median_days_in_current_stage": None if known.empty else float(known["days_in_current_stage"].median()),
            "median_days_signup_to_first_purchase": None if known["days_signup_to_first_purchase"].dropna().empty
            else float(known["days_signup_to_first_purchase"].dropna().astype(float).median()),
            "median_repurchase_count": None if known.empty else float(known["repurchase_count"].astype(float).median()),
        },
    }
    table = pd.concat([seq_train.reset_index(), seq_valid.reset_index()], ignore_index=True)
    table = table.merge(journey.reset_index(), on="customer_id", how="left")
    return summary, table


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.decision.features.sequence_journey_report",
                                     description="순서 · 여정 Feature 를 끝난 실행의 관측 기록으로 계산한다(모델에는 넣지 않는다)")
    parser.add_argument("--results", required=True, type=Path, help="끝난 실행의 결과 폴더(results/sprint-v0/RUN_ID)")
    parser.add_argument("--out", required=True, type=Path, help="요약 JSON 을 쓸 경로(결과 폴더 밖이어도 된다)")
    parser.add_argument("--table", type=Path, help="고객별 값을 쓸 parquet 경로(선택)")
    args = parser.parse_args(argv)
    try:
        summary, table = build(args.results.resolve())
    except Stop as error:
        print(f"실행하지 않았다: {error}", file=sys.stderr)
        return 3
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.table is not None:
        args.table.parent.mkdir(parents=True, exist_ok=True)
        table.to_parquet(args.table, index=False)
    print(json.dumps({"run_id": summary["run_id"], "status": summary["status"], "out": str(args.out)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
