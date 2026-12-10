"""순서(시퀀스) Feature 2종 — 고객별 계산 (SRS FE-006 · feature_dictionary F36 · F37).

    recent_event_sequence_embedding · behavior_pattern_cluster_id

**봉인 뒤에 더한 계산이다(2026-12-10).** 저장된 모델 · 학습 · 평가 실행 · 전략은 이 모듈을 부르지 않는다 — 모델이 쓰는
Feature 표(`sprint_table.py`)에도 넣지 않았다. 과제가 이름으로 요구한 두 Feature 를 **계산할 수 있게** 둔 것까지다.
표현 방식(아래)은 이번에 고른 구현 선택이다 — 다른 표현과 견줘 정한 것이 아니고(사전의 SD4 보류), 예측에 보태는 정도는 참고 비교
(`sequence_journey_compare`)에서 한 번 쟀다.

무엇을 하나 (사전의 정의 — 「최근 30 이벤트의 유형 · 간격으로 만든 Train 적합 표현」과 「그 표현의 Train 적합 군집」)

  1. ``recent_event_tokens`` — 고객마다 기준일(T0) **전** 관측 이벤트의 마지막 ``length`` 개(기본 30)를 시간 순서로 놓는다.
     기준일과 같거나 뒤의 이벤트, 파생 상태 이벤트(`churn` · `at_risk` · `inactive`)는 읽지 않는다(Feature Cutoff).
  2. ``sequence_profile`` — 그 순서를 고정 길이 벡터로 바꾼다: 이벤트 종류의 비중, 「앞 종류 → 뒤 종류」로 이어진 비중,
     이벤트 사이 간격(시간)의 요약 세 가지. 순서 정보는 「무엇 다음에 무엇이 왔는가」로 들어간다.
  3. ``SequenceEmbedding.fit`` — **Train 고객의 벡터만으로** 표준화와 주성분 축을 정한다. ``transform`` 은 그 축에 놓을 뿐이라
     한 고객의 값이 다른 고객(검증 · 시험 고객 포함)의 기록에 따라 바뀌지 않는다.
  4. ``PatternClusters.fit`` — Train 고객의 표현으로 k-평균 중심을 정하고, ``assign`` 은 가장 가까운 중심의 번호를 준다.

값을 내지 않는 고객 — 기준일 전에 이벤트가 없으면 표현도 군집도 없다(0 벡터 · 임의 군집으로 채우지 않는다).
``sequence_status`` 에 ``no_events_before_index_time`` 으로 적는다.

표준 라이브러리 · numpy · pandas 만 쓴다(torch · scikit-learn 없이 돈다). 난수는 군집의 첫 중심을 고를 때만 쓰고 seed 로 고정한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

import numpy as np
import pandas as pd

from src.measurement.schema import EventType, FEATURE_FORBIDDEN_EVENT_TYPES, TIMEZONE

SEQUENCE_LENGTH = 30
EMBEDDING_DIM = 8
N_CLUSTERS = 6
PAD = 0
#: 토큰 번호 — 관측 이벤트 16종의 이름순. 0 은 빈 칸(PAD)이다.
VOCAB: dict[str, int] = {name: i + 1 for i, name in enumerate(sorted(e.value for e in EventType))}
N_TOKENS = len(VOCAB)
SHORT_GAP_HOURS = 1.0     # 이보다 짧은 간격은 「이어서 한 행동」으로 센다(요약값 하나)

STATUS_OK = "ok"
STATUS_NO_EVENTS = "no_events_before_index_time"


def _kst(value) -> pd.Timestamp:
    stamp = pd.Timestamp(value)
    return stamp.tz_localize(TIMEZONE) if stamp.tzinfo is None else stamp.tz_convert(TIMEZONE)


@dataclass(frozen=True)
class RecentEvents:
    """고객 × ``length`` 칸. 뒤쪽 정렬이다 — 가장 최근 이벤트가 마지막 칸이고 앞의 빈 칸은 PAD."""

    customer_ids: tuple[str, ...]
    tokens: np.ndarray          # (n, length) int16, PAD = 0
    gap_hours: np.ndarray       # (n, length) float64 — 바로 앞 이벤트와의 간격. 첫 이벤트 · 빈 칸은 NaN

    @property
    def lengths(self) -> np.ndarray:
        return (self.tokens != PAD).sum(axis=1)


def recent_event_tokens(events: pd.DataFrame, customers: Iterable[str], index_time, *,
                        length: int = SEQUENCE_LENGTH) -> RecentEvents:
    """고객마다 기준일 전 마지막 ``length`` 개 이벤트. 줄은 ``customers`` 의 순서 그대로다(이벤트 없는 고객도 남는다).

    ``events`` 는 `customer_id` · `timestamp`(시간대 있음) · `event_type` 을 가진다. `event_id` 가 있으면 같은 시각의 순서를
    그것으로 정한다(없으면 입력 순서).
    """
    if length < 2:
        raise ValueError("length 는 2 이상이어야 한다 — 이어진 순서를 보려면 이벤트가 둘은 있어야 한다")
    ids = tuple(str(c) for c in customers)
    if len(set(ids)) != len(ids):
        raise ValueError("customers 에 같은 고객이 두 번 있다")
    t0 = _kst(index_time)
    frame = events[["customer_id", "timestamp", "event_type"] + (["event_id"] if "event_id" in events.columns else [])].copy()
    frame["customer_id"] = frame["customer_id"].astype(str)
    unknown = set(frame["event_type"].unique()) - set(VOCAB) - set(FEATURE_FORBIDDEN_EVENT_TYPES)
    if unknown:
        raise ValueError(f"관측 이벤트 16종에 없는 event_type: {sorted(map(str, unknown))}")
    keep = (frame["timestamp"] < t0) & frame["customer_id"].isin(set(ids)) & ~frame["event_type"].isin(FEATURE_FORBIDDEN_EVENT_TYPES)
    frame = frame[keep]
    order = ["customer_id", "timestamp"] + (["event_id"] if "event_id" in frame.columns else [])
    frame = frame.sort_values(order, kind="mergesort")

    tokens = np.full((len(ids), length), PAD, dtype=np.int16)
    gaps = np.full((len(ids), length), np.nan, dtype=np.float64)
    row_of = {c: i for i, c in enumerate(ids)}
    for cid, group in frame.groupby("customer_id", sort=False):
        tail = group.tail(length)
        k = len(tail)
        stamps = tail["timestamp"]
        tokens[row_of[cid], length - k:] = [VOCAB[name] for name in tail["event_type"]]
        hours = stamps.diff().dt.total_seconds().to_numpy() / 3600.0      # 첫 칸은 NaN — 창 밖 이벤트와의 간격은 싣지 않는다
        gaps[row_of[cid], length - k:] = hours
    return RecentEvents(ids, tokens, gaps)


def sequence_profile(recent: RecentEvents) -> np.ndarray:
    """(n, 16 + 16×16 + 3) — 종류 비중 · 이어진 종류 비중 · 간격 요약. 이벤트가 없는 고객의 줄은 전부 NaN 이다."""
    n, length = recent.tokens.shape
    width = N_TOKENS + N_TOKENS * N_TOKENS + 3
    out = np.full((n, width), np.nan, dtype=np.float64)
    for i in range(n):
        seq = recent.tokens[i][recent.tokens[i] != PAD]
        if len(seq) == 0:
            continue
        row = np.zeros(width, dtype=np.float64)
        row[:N_TOKENS] = np.bincount(seq - 1, minlength=N_TOKENS) / len(seq)
        if len(seq) >= 2:
            pair = (seq[:-1].astype(np.int64) - 1) * N_TOKENS + (seq[1:].astype(np.int64) - 1)
            row[N_TOKENS:N_TOKENS + N_TOKENS * N_TOKENS] = np.bincount(pair, minlength=N_TOKENS * N_TOKENS) / len(pair)
        gap = recent.gap_hours[i][~np.isnan(recent.gap_hours[i])]
        if len(gap):      # 이벤트가 하나뿐이면 간격이 없다 — 세 칸은 0 으로 두되, 「이벤트 한 개」는 종류 비중으로 구분된다
            row[-3] = np.log1p(np.median(gap))
            row[-2] = np.log1p(np.mean(gap))
            row[-1] = float(np.mean(gap < SHORT_GAP_HOURS))
        out[i] = row
    return out


@dataclass(frozen=True)
class SequenceEmbedding:
    """Train 고객의 벡터로 정한 표준화와 주성분 축."""

    mean: np.ndarray
    scale: np.ndarray
    components: np.ndarray      # (dim, width)
    n_train: int

    @classmethod
    def fit(cls, train_profile: np.ndarray, *, dim: int = EMBEDDING_DIM) -> "SequenceEmbedding":
        rows = train_profile[~np.isnan(train_profile).any(axis=1)]
        if len(rows) < 2:
            raise ValueError("표현을 정하려면 이벤트가 있는 Train 고객이 둘 이상 있어야 한다")
        mean = rows.mean(axis=0)
        scale = rows.std(axis=0)
        scale = np.where(scale > 0, scale, 1.0)
        _u, _s, vt = np.linalg.svd((rows - mean) / scale, full_matrices=False)
        components = np.zeros((dim, rows.shape[1]), dtype=np.float64)
        take = min(dim, vt.shape[0])
        components[:take] = vt[:take]
        # 축의 부호는 분해가 정해 주지 않는다 — 가장 큰 성분이 양수가 되게 맞춰 실행마다 같게 한다.
        for j in range(take):
            if components[j, np.argmax(np.abs(components[j]))] < 0:
                components[j] = -components[j]
        return cls(mean, scale, components, int(len(rows)))

    def transform(self, profile: np.ndarray) -> np.ndarray:
        """(n, dim) float32 — 줄마다 따로 계산한다. 이벤트가 없는 고객의 줄은 NaN 이다."""
        return (((profile - self.mean) / self.scale) @ self.components.T).astype(np.float32)


@dataclass(frozen=True)
class PatternClusters:
    """Train 고객의 표현으로 정한 k-평균 중심. 번호는 첫 축의 값이 작은 중심부터 0, 1, 2 … 다."""

    centers: np.ndarray         # (k, dim)

    @classmethod
    def fit(cls, train_embedding: np.ndarray, *, k: int = N_CLUSTERS, seed: int = 42, iterations: int = 100) -> "PatternClusters":
        rows = np.asarray(train_embedding, dtype=np.float64)
        rows = rows[~np.isnan(rows).any(axis=1)]
        distinct = np.unique(rows, axis=0)
        if len(distinct) < k:
            raise ValueError(f"군집 {k}개를 정하려면 서로 다른 Train 표현이 {k}개 이상 있어야 한다(지금 {len(distinct)}개)")
        rng = np.random.default_rng(seed)
        centers = [rows[rng.integers(len(rows))]]
        for _ in range(1, k):       # k-means++ — 이미 고른 중심에서 먼 줄을 더 자주 고른다
            dist = np.min(((rows[:, None, :] - np.asarray(centers)[None, :, :]) ** 2).sum(axis=2), axis=1)
            centers.append(rows[rng.choice(len(rows), p=dist / dist.sum())])
        centers = np.asarray(centers)
        for _ in range(iterations):
            label = np.argmin(((rows[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2), axis=1)
            moved = np.array([rows[label == j].mean(axis=0) if np.any(label == j) else centers[j] for j in range(k)])
            if np.allclose(moved, centers):
                break
            centers = moved
        return cls(centers[np.lexsort(centers.T[::-1])])

    def assign(self, embedding: np.ndarray) -> np.ndarray:
        """(n,) — 가장 가까운 중심의 번호. 표현이 없는 고객은 -1 이다."""
        rows = np.asarray(embedding, dtype=np.float64)
        missing = np.isnan(rows).any(axis=1)
        label = np.argmin(((np.nan_to_num(rows)[:, None, :] - self.centers[None, :, :]) ** 2).sum(axis=2), axis=1)
        return np.where(missing, -1, label)


@dataclass(frozen=True)
class SequenceFeatures:
    table: pd.DataFrame
    embedding: SequenceEmbedding
    clusters: PatternClusters


def sequence_features(events: pd.DataFrame, customers: Sequence[str], train_customers: Iterable[str], index_time, *,
                      length: int = SEQUENCE_LENGTH, dim: int = EMBEDDING_DIM, k: int = N_CLUSTERS,
                      seed: int = 42) -> SequenceFeatures:
    """고객마다 `recent_event_sequence_embedding`(길이 ``dim`` 의 수 목록)과 `behavior_pattern_cluster_id`("P0" …).

    표현의 축과 군집의 중심은 ``train_customers`` 의 기록만으로 정한다. 값이 없는 고객은 None 과 사유다.
    """
    recent = recent_event_tokens(events, customers, index_time, length=length)
    profile = sequence_profile(recent)
    train = set(map(str, train_customers))
    in_train = np.array([c in train for c in recent.customer_ids], dtype=bool)
    embedding = SequenceEmbedding.fit(profile[in_train], dim=dim)
    vectors = embedding.transform(profile)
    clusters = PatternClusters.fit(vectors[in_train], k=k, seed=seed)
    label = clusters.assign(vectors)
    has = recent.lengths > 0
    index = pd.Index(recent.customer_ids, name="customer_id")
    # 값이 없는 칸은 None 이다 — 글자 열로 추론되어 NaN 으로 바뀌지 않게 object 로 둔다.
    table = pd.DataFrame({
        "recent_event_sequence_embedding": pd.Series([vectors[i].tolist() if has[i] else None for i in range(len(has))],
                                                     index=index, dtype=object),
        "behavior_pattern_cluster_id": pd.Series([f"P{label[i]}" if has[i] else None for i in range(len(has))],
                                                 index=index, dtype=object),
        "sequence_length": pd.Series(recent.lengths.astype(int), index=index),
        "sequence_status": pd.Series(np.where(has, STATUS_OK, STATUS_NO_EVENTS), index=index, dtype=object),
    }, index=index)
    return SequenceFeatures(table, embedding, clusters)
