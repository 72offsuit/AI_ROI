"""개발 세계 검증 구간에서 이탈 예측 LSTM 을 기존 ML 과 나란히 재는 **참고 비교**(#218).

공식 세 모델 비교가 아니다 — 그 비교는 미실시로 남는다(DR-226 H4). 운영 모델을 바꾸지 않는다. 규칙은
``docs/decisions/MC-218-lstm-reference-comparison.md`` 의 「사전 고정」 절이 결과보다 먼저 정했다.

읽는 것(모두 **한 개발 실행**이 남긴 것 — 아래 「계보 대조」가 학습 전에 확인한다):
- 결과 폴더의 ``split_roster.csv``(명부 — ``t_prior`` train · ``t1`` validation 역할만) · ``churn_eval.json``(기록된 ML 점수) ·
  ``run_meta.json``(기준일 · 명부와 표의 지문 · 이벤트 읽기 근거)
- Feature Store 의 ``labels_t_prior`` · ``labels_t1``(이탈 라벨), ML 재현용 ``features_t_prior`` · ``features_t1``
- 공개 이벤트 원본 ``<raw>/events/date=YYYY-MM-DD/`` — 각 기준일 앞 180일 구간의 날짜 폴더만

읽지 않는 것: 명부의 ``test`` · ``future_existing`` 역할(t2), 분기 원본, 모델 파일, 숨김 영역.

계보 대조(#364 리뷰) — 하나라도 근거가 없거나 다르면 학습 전에 멈춘다:
- **개발 실행 상태** ``run_meta.persistence.requested.load_models`` 가 **명시적으로 없음(null)** 이어야 한다. 키가 빠진 기록과
  불러온 모델 실행(``--load-models`` — 최종 평가 세계가 그 모양이다)은 거부한다.
- **명부 · 표** 실행이 ``run_meta.split_roster`` 에 남긴 명부 지문 · Feature Store 표 지문 · 기준일이 실제 파일 · manifest 와 같다.
- **이벤트** 읽는 날짜 폴더의 파일이 ``run_meta.event_read_evidence.t1.fingerprints``(생산자가 검증한 파티션의 크기 · 수정 시각)와
  빠짐없이 같다. 이벤트의 seed · 시뮬레이터 판도 실행 기록과 같다.

LSTM 은 ``src.decision.churn_lstm`` 을 그대로 쓴다(내부를 고치지 않는다). 두 가지로 잰다.
- ``strict``   학습 구간(t_prior) 안에서 80/20 으로 나눠 조기 종료한다. t1 검증 라벨은 학습 중 한 번도 쓰지 않는다 — **주 결과**.
- ``protocol`` #218 공통 시간 분할 합의 그대로 — t1 검증 ROC-AUC 로 epoch 를 고른다. 고른 자리에서 다시 잰 점수다.

ML 고객별 점수는 원래 실행이 저장하지 않았다. 구간 · 평균에 쓰는 ML 점수는 지문을 대조한 같은 입력에서 기록된 설정 · seed 로
**다시 적합한 점수**다 — ROC-AUC 가 기록과 같을 때만 쓰지만, 그것이 점수 배열이 같다는 증명은 아니다.

이 스크립트가 잰 검증 ROC-AUC 중 하나라도 0.95 를 넘으면 결과를 내지 않는다 — 출력 폴더를 만들지 않고 ``<출력>.aborted/`` 에
중단 기록만 남긴 뒤 종료 코드 3 으로 끝난다. 다시 적합한 ML 의 점수는 **채택되지 않은 시도까지** 모두 본다(LSTM 학습 전에 먼저).
``churn_eval.json`` 에 ``best_params`` · ``seed`` 기록이 없으면 다시 적합하지 않고 재현 판정을 보류한다(빈 설정 ``{}`` 을 명시한
기록과 구분한다).

    python scripts/dl_reference_comparison.py --results <결과 폴더> --feature-store <Feature Store 폴더> \\
        --raw-root <raw/main> --run-id <RUN_ID> --out <새 출력 폴더>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import time
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

RECORD = "docs/decisions/MC-218-lstm-reference-comparison.md"
KIND = "dl-reference-comparison/v2"
ROSTER_FILE = "split_roster.csv"
TRAIN_ROLE, VALIDATION_ROLE = ("t_prior", "train"), ("t1", "validation")
LABEL_TABLES = {"labels_t_prior": "t_prior", "labels_t1": "t1"}
FEATURE_TABLES = {"features_t_prior": "t_prior", "features_t1": "t1"}
INNER_STOP_FRACTION = 0.2
ML_REPRODUCTION_TOLERANCE = 1e-9
LEAK_AUC = 0.95
INPUT_EXIT, LEAK_EXIT = 1, 3
EVENT_COLUMNS = ["customer_id", "event_id", "timestamp", "event_type",
                 "service_version", "customer_version", "simulator_version", "random_seed"]
NOTICE = ("참고 비교(비공식) — 가상 고객 · 개발 세계 · 시간 순서 검증 1회. 공식 세 모델 비교는 미실시로 남고(DR-226 H4) "
          "운영 모델을 바꾸지 않는다")
ML_SCORE_SCOPE = ("원래 실행은 고객별 ML 점수를 저장하지 않았다. 여기 쓴 ML 점수는 지문을 대조한 같은 입력에서 기록된 설정 · seed 로 "
                  "다시 적합한 점수다 — ROC-AUC 가 기록과 같다는 것이 점수 배열이 같다는 증명은 아니다")
_HEX64 = re.compile(r"[0-9a-f]{64}")
#: 이 스크립트가 읽어 비교 · 보고서에 옮기는 `churn_eval.json` 시간 순서 검증 기록과 그 값이 있을 수 있는 범위.
#: 값이 있으면(None 이 아니면) 유한한 실수이고 범위 안이어야 한다 — 손상된 기록(예: ROC-AUC 1.5 · NaN)을 입력 단계에서
#: 거부한다(#364 승인 리뷰의 비차단 사항). 비율 · 확률은 [0, 1], 리프트 · 고객 수는 0 이상.
RECORDED_RANGES = {
    **{key: (0.0, 1.0) for key in ("roc_auc", "pr_auc", "f1", "brier", "ece", "pos_rate_train", "pos_rate_valid")},
    **{key: (0.0, math.inf) for key in ("lift_at_10", "lift_at_20", "lift_at_30", "n_train", "n_valid")},
}


class ReferenceError(ValueError):
    """참고 비교를 돌릴 수 없는 입력 — 조용히 줄이거나 바꾸지 않고 멈춘다."""


class LeakStop(RuntimeError):
    """검증 ROC-AUC 가 누수 조사 기준을 넘었다 — 결과를 내지 않는다."""

    def __init__(self, offenders: dict, threshold: float):
        self.offenders, self.threshold = dict(offenders), threshold
        super().__init__(f"검증 ROC-AUC 가 {threshold} 를 넘었다({sorted(offenders)}) — 누수를 먼저 조사한다(결과를 쓰지 않는다)")


def _need(condition, message: str) -> None:
    if not condition:
        raise ReferenceError(message)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_digest(value) -> bool:
    return isinstance(value, str) and _HEX64.fullmatch(value) is not None


def guard_development_run(run_meta: dict, run_id: str, churn_eval: dict | None = None) -> None:
    """개발 실행만 받는다. 개발 실행이라는 **명시적 기록**이 없으면(키 누락 포함) 받지 않는다."""
    _need(run_meta.get("run_id") == run_id, f"run_meta 의 run_id({run_meta.get('run_id')!r})가 --run-id 와 다르다")
    persistence = run_meta.get("persistence")
    requested = persistence.get("requested") if isinstance(persistence, dict) else None
    _need(isinstance(requested, dict) and "load_models" in requested,
          "run_meta.persistence.requested.load_models 기록이 없다 — 개발 실행인지 확인할 수 없어 받지 않는다")
    _need(requested["load_models"] is None,
          "불러온 모델로 평가만 한 실행이다(--load-models) — 참고 비교는 모델을 학습한 개발 실행에서만 한다")
    if churn_eval is not None:
        _need(churn_eval.get("run_id") == run_id, "churn_eval.json 의 run_id 가 --run-id 와 다르다")
        _need("model_source" not in churn_eval and "loaded_from" not in churn_eval,
              "churn_eval.json 이 불러온 모델 실행의 모양이다 — 받지 않는다")
        _need(churn_eval.get("selection_basis") == "temporal_validation" and isinstance(churn_eval.get("models"), list),
              "churn_eval.json 에 시간 순서 검증으로 고른 기록이 없다")
        chosen = churn_eval.get("best_proposed")
        _need(isinstance(chosen, str) and any(isinstance(m, dict) and m.get("name") == chosen
                                              and isinstance((m.get("temporal_validation") or {}).get("roc_auc"), float)
                                              for m in churn_eval["models"]),
              "churn_eval.json 에 선택 모델(best_proposed)과 그 시간 순서 검증 점수 기록이 없다")
        check_recorded_values(churn_eval)


def _in_range(value, low: float, high: float) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and low <= value <= high)


def check_recorded_values(churn_eval: dict) -> None:
    """기록된 평가 값이 값으로 읽힐 수 있는지 입력 단계에서 본다 — 범위 밖 · NaN · 무한대 · 문자열이면 멈춘다.

    비교 · 중단 검사 · 보고서는 이 값들을 그대로 쓴다. 손상된 기록 AUC 로 점 차이 판정을 저장하거나(예: 1.5), 다 돌고 나서
    보고서 직렬화에서 실패하지(NaN) 않도록 적합 전에 거부한다. 값이 없는 것(None · 키 없음)은 여기서 막지 않는다 — 그 값을
    쓰는 자리(모집단 대조 · 재현 판정)가 이미 「기록 없음」으로 따로 다룬다. 선택 모델의 ROC-AUC 는 위에서 필수다.
    """
    places = [(f"{m.get('name')!r} 시간 순서 검증", m["temporal_validation"], RECORDED_RANGES)
              for m in churn_eval.get("models", [])
              if isinstance(m, dict) and isinstance(m.get("temporal_validation"), dict)]
    places.append(("머리", churn_eval, {"n": (0.0, math.inf), "pos_rate": (0.0, 1.0)}))
    for where, record, ranges in places:
        for key, (low, high) in ranges.items():
            value = record.get(key)
            span = f"[{low:g}, {high:g}]" if math.isfinite(high) else f"{low:g} 이상"
            _need(value is None or _in_range(value, low, high),
                  f"churn_eval.json {where} 의 {key} 기록({value!r})이 유한한 값이 아니거나 {span} 밖이다 "
                  "— 손상된 기록으로 보고 받지 않는다")


def verify_run_lineage(run_meta: dict, results: Path, feature_root: Path, tables) -> dict:
    """실행이 남긴 명부 · 표 지문과 기준일을 실제 파일 · manifest 와 대조한다. 근거가 없거나 다르면 멈춘다."""
    from src.decision import feature_store
    from src.decision.churn_dl_compare import LABEL_WINDOW
    from src.decision.churn_sequence import event_time as _event_time

    def event_time(value):
        try:
            return _event_time(value)
        except (ValueError, TypeError) as exc:
            raise ReferenceError(f"실행 기록의 시각 값을 읽을 수 없다({value!r})") from exc

    roster = run_meta.get("split_roster")
    _need(isinstance(roster, dict) and roster.get("status") == "ok", "run_meta.split_roster 가 ok 가 아니다")
    _need(roster.get("file") == ROSTER_FILE and _is_digest(roster.get("file_sha256")),
          "run_meta.split_roster 에 명부 파일 지문이 없다")
    roster_sha = sha256_file(Path(results) / ROSTER_FILE)
    _need(roster_sha == roster["file_sha256"], "명부 파일이 실행 기록의 지문과 다르다 — 이 실행의 명부가 아니다")

    origins = roster.get("origins")
    _need(isinstance(origins, dict), "run_meta.split_roster.origins 가 없다")
    times = {}
    for name in ("t_prior", "t1"):
        origin = origins.get(name)
        _need(isinstance(origin, dict) and origin.get("status") == "ok" and origin.get("index_time"),
              f"run_meta.split_roster.origins.{name} 가 ok 가 아니거나 기준일이 없다")
        times[name] = event_time(origin["index_time"])
    timeline = run_meta.get("timeline") or {}
    _need(timeline.get("t1") and timeline.get("start"), "run_meta.timeline 에 start · t1 이 없다")
    _need(event_time(timeline["t1"]) == times["t1"], "명부의 t1 기준일이 run_meta.timeline.t1 과 다르다")
    _need(times["t_prior"] + LABEL_WINDOW <= times["t1"], "t_prior 라벨 구간이 t1 을 넘는다 — 시간 순서 검증이 아니다")

    verified_runs = (roster.get("inputs") or {}).get("verified_run_ids")
    _need(isinstance(verified_runs, list) and verified_runs and all(isinstance(r, str) and r for r in verified_runs),
          "run_meta.split_roster.inputs.verified_run_ids 가 없다")
    produced = roster.get("feature_store")
    _need(isinstance(produced, dict), "run_meta.split_roster.feature_store(표 지문)가 없다")
    manifest = feature_store.tables(feature_root)
    checked = {}
    for table, origin in tables.items():
        claim, record = produced.get(table), manifest.get(table)
        _need(isinstance(claim, dict) and claim.get("status") == "ok" and _is_digest(claim.get("file_sha256")),
              f"실행 기록에 {table} 표의 지문이 없다")
        _need(isinstance(record, dict), f"Feature Store 에 {table} 표가 없다")
        _need(record.get("file") == f"{table}.parquet", f"{table}: Feature Store 파일 이름이 다르다")
        actual = sha256_file(Path(feature_root) / record["file"])
        _need(claim["file_sha256"] == record.get("file_sha256") == actual,
              f"{table} 표가 실행 기록의 지문과 다르다 — 이 실행의 Feature Store 가 아니다")
        _need(event_time(record.get("feature_cutoff_time")) == times[origin],
              f"{table} 표의 기준일이 명부의 {origin} 기준일과 다르다")
        if table in LABEL_TABLES:
            attrs = record.get("attrs") or {}
            observation = attrs.get("outcome_observation") or {}
            _need(attrs.get("label_window_complete") is True and attrs.get("window_days") == LABEL_WINDOW.days
                  and attrs.get("index_time") and event_time(attrs["index_time"]) == times[origin]
                  and observation.get("status") == "ok",
                  f"{table}: 라벨 관측 근거(42일 구간 완전 · 기준일 · 상태)가 없거나 다르다")
            _need(observation.get("run_id") in verified_runs,
                  f"{table}: 라벨을 만든 이벤트 실행이 이 실행의 검증된 계보에 없다")
        checked[table] = actual
    return {"roster_sha256": roster_sha, "tables": checked,
            "origins": {name: stamp.isoformat() for name, stamp in times.items()},
            "world_start": event_time(timeline["start"]).isoformat(), "verified_run_ids": list(verified_runs)}


def event_evidence(run_meta: dict) -> dict:
    """t1 까지의 이벤트 읽기 근거 — 생산자가 검증한 파티션 지문이 있어야 한다."""
    read = (run_meta.get("event_read_evidence") or {}).get("t1")
    _need(isinstance(read, dict) and read.get("status") == "ok" and read.get("rejected") == 0
          and isinstance(read.get("run_id"), str) and read["run_id"],
          "t1 이벤트 읽기 검증 근거가 ok 가 아니다 — 관측 완전성을 주장할 수 없다")
    prints = read.get("fingerprints")
    _need(isinstance(prints, dict) and prints
          and all(isinstance(v, list) and len(v) == 2 and all(type(x) is int for x in v) for v in prints.values()),
          "t1 이벤트 읽기 근거에 파티션 지문이 없다 — 이벤트 파일의 계보를 대조할 수 없다")
    seeds, versions = run_meta.get("random_seed_observed"), run_meta.get("simulator_versions")
    _need(isinstance(seeds, list) and seeds and isinstance(versions, list) and versions,
          "run_meta 에 관측된 seed · 시뮬레이터 판 기록이 없다")
    return {"run_id": read["run_id"], "fingerprints": prints, "seeds": list(seeds), "versions": list(versions)}


def verify_event_files(raw_root: Path, evidence: dict, days: list[str]) -> list[Path]:
    """구간 날짜 폴더의 파일이 실행 기록의 파티션 지문(크기 · 수정 시각)과 빠짐없이 같은지 본다."""
    raw_root = Path(raw_root)
    _need((raw_root / "events").is_dir(), f"이벤트 폴더가 없다: {raw_root / 'events'}")
    files = []
    for day in days:
        prefix = f"events/date={day}/"
        claimed = sorted(name for name in evidence["fingerprints"] if name.startswith(prefix))
        _need(bool(claimed), f"실행 기록의 이벤트 읽기 근거에 {day} 파티션이 없다")
        folder = raw_root / "events" / f"date={day}"
        on_disk = sorted(f"{prefix}{p.name}" for p in folder.glob("part-*")) if folder.is_dir() else []
        _need(on_disk == claimed, f"{day}: 이벤트 파일 목록이 실행 기록과 다르다(기록 {len(claimed)}개 · 실제 {len(on_disk)}개)")
        for name in claimed:
            path = raw_root / name
            _need(path.suffix == ".parquet", f"{name}: parquet 파티션이 아니다")
            stat = path.stat()
            _need([stat.st_size, stat.st_mtime_ns] == evidence["fingerprints"][name],
                  f"{name}: 이벤트 파일이 실행 기록의 지문과 다르다 — 이 실행의 이벤트가 아니다")
            files.append(path)
    return files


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


def load_window_events(raw_root: Path, index_time, lookback_days: int, ids, evidence: dict):
    """기준일 앞 구간의 날짜 폴더만 읽는다 — 읽기 전후로 파일을 실행 기록의 파티션 지문과 대조한다.

    시퀀스 입력 열 8개를 돌려준다. 시각은 로더와 같은 규칙으로 KST 로 바꾼다. 이벤트의 seed · 시뮬레이터 판이 실행 기록과
    다르면 멈춘다.
    """
    import pandas as pd

    from src.decision.observation_contract import read_event_part

    days = window_dates(index_time, lookback_days)
    files = verify_event_files(raw_root, evidence, days)
    wanted = set(ids)
    seeds, versions, frames = set(), set(), []
    for part in files:
        frame = read_event_part(part).reindex(columns=EVENT_COLUMNS)
        seeds.update(frame["random_seed"].dropna().unique().tolist())
        versions.update(frame["simulator_version"].dropna().unique().tolist())
        frames.append(frame[frame["customer_id"].isin(wanted)])
    verify_event_files(raw_root, evidence, days)  # 읽는 동안 바뀌지 않았다
    _need({int(s) for s in seeds} <= {int(s) for s in evidence["seeds"]} and {str(v) for v in versions} <= set(evidence["versions"]),
          f"이벤트의 seed · 시뮬레이터 판({sorted(seeds)} · {sorted(versions)})이 실행 기록과 다르다")
    events = pd.concat(frames, ignore_index=True)
    raw = events["timestamp"].astype("string")
    naive = raw.notna() & ~raw.str.contains(r"(?:Z|[+-]\d{2}:?\d{2})$", regex=True, na=False)
    if raw.isna().any() or naive.any():
        raise ReferenceError("timestamp 가 없거나 UTC 오프셋이 없는 이벤트가 있다")
    events["timestamp"] = pd.to_datetime(raw, utc=True, format="ISO8601").dt.tz_convert("Asia/Seoul")
    duplicates = int(events["event_id"].duplicated().sum())
    if duplicates:
        raise ReferenceError(f"구간 안에 중복 event_id {duplicates}건 — 검증된 읽기와 다르다")
    events.attrs["source_files"] = len(files)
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


def verdict(difference: dict | None, point_diff: float, hold_reason: str | None = None) -> dict:
    """사전 고정 판정 문장. 구간이 있으면 구간으로, 없으면 점 차이 ±0.005 로만 말한다. 모집단이 다르면 보류한다."""
    if hold_reason is not None:
        return {"basis": hold_reason, "text": "보류"}
    if difference is not None:
        low, high = difference["ci95"]
        text = ("ML 이 높다" if high < 0 else "LSTM 이 높다" if low > 0 else "구분되지 않는다")
        return {"basis": "DeLong 95% 구간", "text": text}
    text = "ML 이 높다" if point_diff < -0.005 else "LSTM 이 높다" if point_diff > 0.005 else "비슷하다"
    return {"basis": "점 차이 ±0.005(구간 없음 — 다시 적합한 ML 고객별 점수를 쓰지 못했다)", "text": text}


def cover_exactly(frame, ids, name: str):
    """표가 명부 고객을 중복 · 누락 없이 덮는지 본 뒤 그 고객의 행만(표 순서 그대로) 돌려준다."""
    _need(frame.index.is_unique, f"{name}: 고객 ID 가 중복된다")
    wanted = set(ids)
    missing = sorted(wanted - set(frame.index))
    _need(not missing, f"{name}: 명부 고객 {len(missing)}명의 행이 없다(예: {missing[:3]}) — 빼고 적합하지 않는다")
    rows = frame.loc[frame.index.isin(wanted)]
    _need(len(rows) == len(wanted), f"{name}: 고른 행 수가 명부 고객 수와 다르다")
    return rows


def compare_population(churn_eval: dict, chosen: str, *, n_train: int, pos_train: float,
                       n_validation: int, pos_validation: float) -> dict:
    """기록된 ML 평가의 모집단(학습 · 검증 고객 수와 양성 비율)이 지금 고른 고객과 같은지 본다."""
    recorded = next((m.get("temporal_validation") or {} for m in churn_eval.get("models", []) if m.get("name") == chosen), {})
    pairs = [("n_train", recorded.get("n_train"), n_train), ("n_valid", recorded.get("n_valid"), n_validation),
             ("pos_rate_train", recorded.get("pos_rate_train"), pos_train),
             ("pos_rate_valid", recorded.get("pos_rate_valid"), pos_validation),
             ("churn_eval.n", churn_eval.get("n"), n_validation), ("churn_eval.pos_rate", churn_eval.get("pos_rate"), pos_validation)]
    checks = []
    for name, was, now in pairs:
        if isinstance(was, bool) or not isinstance(was, (int, float)):
            same = False
        elif isinstance(now, int):
            same = was == now
        else:
            same = math.isclose(was, now, rel_tol=0, abs_tol=1e-12)
        checks.append({"field": name, "recorded": was, "here": now, "same": bool(same)})
    different = [c["field"] for c in checks if not c["same"]]
    return {"comparable": not different, "checks": checks,
            "reason": None if not different else f"기록된 ML 평가 모집단과 다르다({', '.join(different)}) — 비교 판정을 보류한다"}


def reproduce_ml(churn_eval: dict, feature_root: Path, train_ids, validation_ids, y_train, y_validation):
    """기록된 선택 모델을 기록된 설정으로 다시 적합해 고객별 점수를 얻는다. 기록 점수와 같을 때만 채택한다.

    두 Feature 표가 명부 고객을 중복 · 누락 없이 덮어야 한다 — 일부만으로 적합하지 않는다.
    """
    import numpy as np
    import pandas as pd
    from threadpoolctl import threadpool_limits

    from src.decision import churn, feature_store
    from src.decision.features.sprint_table import model_columns

    name = churn_eval["best_proposed"]
    recorded = next(m for m in churn_eval["models"] if m["name"] == name)["temporal_validation"]
    # 「명시적으로 기록한 빈 설정({})」과 「기록 누락」은 다르다 — 누락이면 어떤 설정으로 적합했는지 모르므로 재현을 판정하지 않는다.
    missing = [key for key, ok in (("best_params", isinstance(churn_eval.get("best_params"), dict)),
                                   ("seed", type(churn_eval.get("seed")) is int)) if not ok]
    if missing:
        return {"status": "withheld", "name": name, "recorded_roc_auc": recorded["roc_auc"], "attempts": [],
                "scope": ML_SCORE_SCOPE,
                "reason": f"churn_eval.json 에 {' · '.join(missing)} 기록이 없다 — 기록된 설정을 알 수 없어 다시 적합하지 않고 재현 판정을 보류한다"}, None
    params, seed = dict(churn_eval["best_params"]), churn_eval["seed"]
    xp_all = feature_store.read_table(feature_root, "features_t_prior")
    x1_all = feature_store.read_table(feature_root, "features_t1")
    xp_rows = cover_exactly(xp_all, train_ids, "features_t_prior")
    x1_rows = cover_exactly(x1_all, validation_ids, "features_t1")
    columns = model_columns(xp_all)
    attempts = []
    base = {"name": name, "params": params, "seed": seed, "recorded_roc_auc": recorded["roc_auc"],
            "tolerance": ML_REPRODUCTION_TOLERANCE, "n_train_rows": len(xp_rows), "n_validation_rows": len(x1_rows),
            "scope": ML_SCORE_SCOPE}
    for order in ("feature_table", "roster_sorted"):
        xp, x1 = (xp_rows, x1_rows) if order == "feature_table" else (xp_rows.loc[list(train_ids)], x1_rows.loc[list(validation_ids)])
        yp = np.asarray([int(y_train[c]) for c in xp.index])
        yv = np.asarray([int(y_validation[c]) for c in x1.index])
        with threadpool_limits(limits=churn.N_THREADS, user_api="openmp"):
            result = churn.temporal_validation(name, params, x1[columns].astype(float), yv, seed,
                                               (xp[columns].astype(float), yp))
        gap = abs(result["roc_auc"] - recorded["roc_auc"])
        others = {key: abs(result[key] - recorded[key]) for key in ("pr_auc", "f1", "lift_at_10", "lift_at_20", "lift_at_30",
                                                                    "brier", "ece")
                  if isinstance(result.get(key), float) and isinstance(recorded.get(key), float)}
        attempts.append({"row_order": order, "roc_auc": result["roc_auc"], "abs_gap": gap,
                         "other_recorded_metrics_max_gap": max(others.values()) if others else None,
                         "other_recorded_metrics_compared": sorted(others)})
        if gap <= ML_REPRODUCTION_TOLERANCE:
            score = pd.Series(result["_predictions"]["score"], index=x1.index, dtype=float)
            return {"status": "reproduced", **base, "attempts": attempts}, score
    return {"status": "not_reproduced", **base, "attempts": attempts,
            "reason": "다시 적합한 점수가 기록과 다르다 — 고객별 ML 점수를 쓰지 않는다"}, None


def aligned(validation_ids, **columns):
    """고객 ID 로 맞춘 배열 — 고객 집합이 다르거나 값이 비면 멈춘다. DeLong · 평균은 이 배열로만 계산한다."""
    import pandas as pd

    frame = pd.DataFrame(index=pd.Index(list(validation_ids), name="customer_id"))
    for name, series in columns.items():
        _need(series.index.is_unique and set(series.index) == set(validation_ids),
              f"{name}: 점수의 고객 집합이 검증 고객과 다르다")
        frame[name] = series.loc[list(validation_ids)].to_numpy(dtype=float)
    _need(not frame.isna().any().any(), "고객별 점수에 빈 값이 있다")
    return frame


def ml_attempt_scores(ml_report: dict, chosen: str) -> dict:
    """다시 적합한 ML 의 **모든 시도** 검증 ROC-AUC — 채택됐는지와 무관하게 중단 검사에 넣는다(#364 2차 리뷰)."""
    return {f"ml_{chosen}_refit_attempt[{attempt['row_order']}]": attempt["roc_auc"]
            for attempt in ml_report.get("attempts") or []}


def leak_check(scores: dict, threshold: float = LEAK_AUC) -> dict:
    """이 실행이 잰 **모든** 검증 ROC-AUC 를 본다 — 주 결과가 아닌 seed · 측정도 포함한다."""
    offenders = {name: value for name, value in scores.items() if not value <= threshold}
    if offenders:
        raise LeakStop(offenders, threshold)
    return {"threshold": threshold, "checked": sorted(scores), "max": max(scores.values())}


def write_aborted(out: Path, payload: dict) -> Path:
    """성공 산출물과 섞이지 않게 ``<출력>.aborted/`` 에 중단 기록만 남긴다."""
    folder = out.parent / f"{out.name}.aborted"
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "ABORTED.json").write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf-8")
    return folder


def training_summary(model) -> dict:
    log = model.training
    return {key: log[key] for key in ("epochs_run", "best_epoch", "stopped_early", "stop_reason", "selection_metric",
                                      "wall_seconds", "cpu_seconds", "split_scope", "seed", "torch", "python")}


def run_reference(*, results: Path, feature_root: Path, raw_root: Path, run_id: str, out: Path,
                  config=None, seeds: tuple[int, ...] | None = None, reproduce: bool = True, log=print) -> dict:
    import pandas as pd

    from src.decision import feature_store
    from src.decision.churn_artifacts import atomic_artifact_directory
    from src.decision.churn_dl_compare import LABEL_WINDOW
    from src.decision.churn_lstm import fit_lstm, predict_lstm, save_lstm
    from src.decision.churn_sequence import id_hash, load_dl_config

    results, feature_root, raw_root, out = Path(results), Path(feature_root), Path(raw_root), Path(out)
    aborted = out.parent / f"{out.name}.aborted"
    if out.exists() or aborted.exists():
        raise ReferenceError(f"출력 폴더(또는 중단 기록 {aborted.name})가 이미 있다: {out} — 덮어쓰지 않는다")
    for inside in (results, feature_root, raw_root):
        if inside.resolve() == out.resolve() or inside.resolve() in out.resolve().parents:
            raise ReferenceError("출력 폴더를 입력 폴더 안에 둘 수 없다")
    config = load_dl_config() if config is None else config
    seeds = (config.seed,) if seeds is None else tuple(seeds)
    if seeds[0] != config.seed:
        raise ReferenceError("첫 seed 는 설정 파일의 seed(주 결과)여야 한다")
    # 규칙 파일의 지문은 입력을 읽기 전에 계산한다(#364 리뷰 — 결과 조립 때가 아니다).
    rules = {"at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
             "script": sha256_file(Path(__file__)),
             "record": sha256_file(ROOT / RECORD) if (ROOT / RECORD).exists() else None,
             "dl_config": sha256_file(ROOT / "config" / "decision_dl.yaml")}

    run_meta = json.loads((results / "run_meta.json").read_text(encoding="utf-8"))
    churn_eval = json.loads((results / "churn_eval.json").read_text(encoding="utf-8"))
    guard_development_run(run_meta, run_id, churn_eval)
    tables = {**LABEL_TABLES, **(FEATURE_TABLES if reproduce else {})}
    lineage = verify_run_lineage(run_meta, results, feature_root, tables)
    evidence = event_evidence(run_meta)
    roster = pd.read_csv(results / ROSTER_FILE)
    train_ids, validation_ids = select_cohorts(roster)

    t_prior, t1 = pd.Timestamp(lineage["origins"]["t_prior"]), pd.Timestamp(lineage["origins"]["t1"])
    claim = {"start": lineage["world_start"], "end": t1.isoformat(), "run_id": evidence["run_id"],
             "evidence_ref": f"run_meta.json#event_read_evidence.t1 · {run_id}"}

    labels_prior = feature_store.read_table(feature_root, "labels_t_prior")["churn"]
    labels_t1 = feature_store.read_table(feature_root, "labels_t1")["churn"]
    y_train = cover_exactly(labels_prior.to_frame(), train_ids, "labels_t_prior")["churn"].loc[list(train_ids)]
    y_validation = cover_exactly(labels_t1.to_frame(), validation_ids, "labels_t1")["churn"].loc[list(validation_ids)]
    if y_train.isna().any() or y_validation.isna().any():
        raise ReferenceError("명부 고객의 라벨이 비어 있다 — 0 으로 채우지 않는다")
    fit_ids, stop_ids = inner_split(train_ids, y_train, config.seed)
    y_val = y_validation.astype(int)

    chosen = churn_eval["best_proposed"]
    population = compare_population(churn_eval, chosen, n_train=len(train_ids), pos_train=float(y_train.astype(int).mean()),
                                    n_validation=len(validation_ids), pos_validation=float(y_val.mean()))

    started = time.perf_counter()
    log(f"[1/5] 이벤트 읽기 — t_prior {t_prior.date()} · t1 {t1.date()} 앞 {config.lookback_days}일(파티션 지문 대조)")
    events_prior = load_window_events(raw_root, t_prior, config.lookback_days, train_ids, evidence)
    events_t1 = load_window_events(raw_root, t1, config.lookback_days, validation_ids, evidence)
    event_files = {"t_prior": events_prior.attrs["source_files"], "t1": events_t1.attrs["source_files"]}
    log(f"      t_prior 구간 {len(events_prior):,}행 · t1 구간 {len(events_t1):,}행 ({time.perf_counter() - started:.0f}s)")

    log("[2/5] 시퀀스 만들기")
    batches = {"prior_full": build_batch(events_prior, train_ids, t_prior, claim, config),
               "prior_fit": build_batch(events_prior, fit_ids, t_prior, claim, config),
               "prior_stop": build_batch(events_prior, stop_ids, t_prior, claim, config),
               "t1_validation": build_batch(events_t1, validation_ids, t1, claim, config)}
    del events_prior, events_t1
    log(f"      끝 ({time.perf_counter() - started:.0f}s)")

    ml_report, ml_score = ({"status": "not_run", "reason": "--no-ml-reproduction", "scope": ML_SCORE_SCOPE}, None)
    try:
        if reproduce and not population["comparable"]:
            ml_report = {"status": "not_run", "reason": population["reason"], "scope": ML_SCORE_SCOPE}
            log(f"[3/5] ML 재현 건너뜀 — {population['reason']}")
        elif reproduce:
            log("[3/5] 기록된 ML 선택 모델 재현")
            ml_report, ml_score = reproduce_ml(churn_eval, feature_root, train_ids, validation_ids, y_train, y_validation)
            log(f"      {ml_report['status']} — {ml_report.get('attempts') or ml_report.get('reason')}")
        # 채택되지 않은 시도의 점수도 이 실행이 잰 검증 ROC-AUC 다 — LSTM 을 학습하기 전에 먼저 본다.
        ml_attempts = ml_attempt_scores(ml_report, chosen)
        if ml_attempts:
            leak_check(ml_attempts)
        with atomic_artifact_directory(out) as staging:
            lstm, predictions = {"strict": {}, "protocol": {}}, {}
            for seed in seeds:
                cfg = replace(config, seed=seed)
                log(f"[4/5] LSTM 학습 seed {seed} — strict(학습 구간 안 조기 종료)")
                strict = fit_lstm(batches["prior_fit"], y_train.loc[list(fit_ids)],
                                  batches["prior_stop"], y_train.loc[list(stop_ids)], config=cfg)
                strict_score = predict_lstm(strict, batches["t1_validation"]).astype(float)
                lstm["strict"][str(seed)] = {**score_metrics(y_val.to_numpy(), strict_score.loc[list(validation_ids)].to_numpy()),
                                             "n_fit": len(fit_ids), "n_stop": len(stop_ids), "training": training_summary(strict)}
                save_lstm(strict, staging / "models" / f"lstm_strict_seed{seed}")
                log(f"      strict 검증 ROC-AUC {lstm['strict'][str(seed)]['roc_auc']:.4f} "
                    f"(epoch {strict.training['best_epoch']}/{strict.training['epochs_run']}, {strict.training['wall_seconds']:.0f}s)")
                log(f"      LSTM 학습 seed {seed} — protocol(t1 검증 ROC-AUC 로 epoch 선택)")
                protocol = fit_lstm(batches["prior_full"], y_train, batches["t1_validation"], y_validation, config=cfg)
                protocol_score = predict_lstm(protocol, batches["t1_validation"]).astype(float)
                lstm["protocol"][str(seed)] = {**score_metrics(y_val.to_numpy(), protocol_score.loc[list(validation_ids)].to_numpy()),
                                               "n_fit": len(train_ids), "training": training_summary(protocol),
                                               "optimistic": "epoch 를 이 검증 점수로 골랐다"}
                save_lstm(protocol, staging / "models" / f"lstm_protocol_seed{seed}")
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
            if ml_score is not None:
                predictions[f"ml_{chosen}_refit"] = ml_score
            frame = aligned(validation_ids, **predictions)
            checked = {**ml_attempts,
                       **{f"lstm_strict_seed{s}": v["roc_auc"] for s, v in lstm["strict"].items()},
                       **{f"lstm_protocol_seed{s}": v["roc_auc"] for s, v in lstm["protocol"].items()}}
            difference = ensemble = None
            if ml_score is not None:
                ml_array, primary_array = frame[f"ml_{chosen}_refit"].to_numpy(), frame[primary_key].to_numpy()
                checked[f"ml_{chosen}_refit"] = score_metrics(y_val.to_numpy(), ml_array)["roc_auc"]
                difference = auc_difference(y_val.to_numpy(), ml_array, primary_array)
                mean_score = (ml_array + primary_array) / 2.0
                ensemble = {"rule": "ML 선택 모델(다시 적합)과 LSTM(strict · 주 seed) 확률의 단순 평균 — 가중 0.5 고정, 고르지 않는다",
                            **score_metrics(y_val.to_numpy(), mean_score),
                            "vs_ml": auc_difference(y_val.to_numpy(), ml_array, mean_score)}
                frame["ensemble_mean"] = mean_score
                checked["ensemble_mean"] = ensemble["roc_auc"]
            leak = leak_check(checked)

            frame.to_csv(staging / "validation_predictions.csv")
            point = primary["roc_auc"] - recorded[chosen]["roc_auc"]
            report = {
                "kind": KIND, "official": False, "notice": NOTICE, "record": RECORD, "run_id": run_id,
                "world_seed": run_meta.get("seed"),
                "origins": {"t_prior": t_prior.isoformat(), "t1": t1.isoformat(), "label_window_days": LABEL_WINDOW.days},
                "cohorts": {"train": {"n": len(train_ids), "pos_rate": float(y_train.astype(int).mean()), "ids_sha256": id_hash(train_ids)},
                            "validation": {"n": len(validation_ids), "pos_rate": float(y_val.mean()), "ids_sha256": id_hash(validation_ids)},
                            "inner_split": {"rule": f"학습 고객을 라벨 층화 {1 - INNER_STOP_FRACTION:.0%}/{INNER_STOP_FRACTION:.0%} · seed {config.seed}",
                                            "n_fit": len(fit_ids), "n_stop": len(stop_ids)}},
                "roles_read": [list(TRAIN_ROLE), list(VALIDATION_ROLE)], "test_accesses": 0, "final_holdout_used": False,
                "lineage": {**lineage, "development_run": "persistence.requested.load_models = null(명시)",
                            "event_run_id": evidence["run_id"], "event_files_checked": event_files,
                            "event_file_check": "event_read_evidence.t1.fingerprints 의 (크기 · 수정 시각) — 읽기 전후",
                            "event_seeds": evidence["seeds"], "event_simulator_versions": evidence["versions"]},
                "coverage_claim": claim, "config": {**asdict(config), "alpha_grid": list(config.alpha_grid)}, "seeds": list(seeds),
                "environment": {"OMP_NUM_THREADS": os.environ.get("OMP_NUM_THREADS"), "lstm_fit_threads": config.cpu_threads},
                "inputs": {ROSTER_FILE: lineage["roster_sha256"],
                           "churn_eval.json": sha256_file(results / "churn_eval.json"),
                           "run_meta.json": sha256_file(results / "run_meta.json"),
                           "feature_store_manifest": sha256_file(feature_root / feature_store.MANIFEST),
                           "script": rules["script"], "record": rules["record"], "dl_config": rules["dl_config"],
                           "rules_hashed_at": rules["at"], "rules_hashed_when": "입력을 읽기 전"},
                "sequences": {name: batch_summary(batch) for name, batch in batches.items()},
                "ml_recorded": recorded, "ml_selected": chosen, "ml_reproduction": dict(ml_report),
                "population_check": population, "leak_check": leak,
                "lstm": lstm, "primary": {"model": primary_key, "roc_auc": primary["roc_auc"]},
                "difference_lstm_minus_ml": difference,
                "point_difference_lstm_minus_ml": point if population["comparable"] else None,
                "ensemble_fixed_mean": ensemble,
                "wall_seconds_total": time.perf_counter() - started,
            }
            report["verdict"] = verdict(difference, point, population["reason"])
            (staging / "dl_reference_comparison.json").write_text(
                json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf-8")
    except LeakStop as stop:
        exceeded = {name: value if isinstance(value, float) and math.isfinite(value) else str(value)
                    for name, value in stop.offenders.items()}
        folder = write_aborted(out, {"kind": KIND, "status": "aborted_leak_investigation", "official": False,
                                     "run_id": run_id, "threshold": stop.threshold, "exceeded": exceeded,
                                     "notice": "검증 ROC-AUC 가 기준을 넘어 결과를 내지 않았다 — 비교 결과 · 예측 · 모델을 게시하지 않는다",
                                     "record": RECORD})
        log(f"중단 기록: {folder}")
        raise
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
    except LeakStop as stop:
        print(f"중단(누수 조사): {stop}", file=sys.stderr)
        return LEAK_EXIT
    except ReferenceError as exc:
        print(f"중단: {exc}", file=sys.stderr)
        return INPUT_EXIT
    primary = report["primary"]
    print(f"{report['notice']}\n주 결과 {primary['model']} ROC-AUC {primary['roc_auc']:.4f} · "
          f"ML({report['ml_selected']}) 기록 {report['ml_recorded'][report['ml_selected']]['roc_auc']:.4f} · "
          f"판정 「{report['verdict']['text']}」({report['verdict']['basis']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
