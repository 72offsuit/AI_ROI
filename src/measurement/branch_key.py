"""분기 목록과 참 효과 파일을 잇는 연결 키(DR-S8 「아직 남은 것」 · #335).

시뮬레이터는 `apply_treatment` 마다 숨김 영역에 참 효과 파일
`po-<world_id>-<배정 시각 ms>-<배정 전 상태 digest 16자>-<배정 digest 16자>.jsonl` 을 남긴다.
시스템 팀은 실제 파일(숨김 영역)도 시뮬레이터 코드도 볼 수 없으므로, 배정 시각과 배정 내용만으로 이름의
두 조각(배정 시각 ms · 배정 digest 16자)을 이 함수로 재현해 분기 목록에 넣는다.
사후 채점은 파일 이름에서 같은 두 조각을 뽑아 이 키와 비교한다.

★ 이 규칙은 `src/simulator/api.py` `apply_treatment` 의 파일 이름 규칙의 사본이다 — 시뮬레이터는 봉인
  경로라 거기서 import 하지 않는다(측정 계층은 아무것도 import 하지 않는다). 둘이 어긋나면
  `tests/test_simulator_branch_key.py` 가 실제 시뮬레이터 파일 이름과 대조해 잡는다.
"""

from __future__ import annotations

import collections.abc as _abc
import datetime as _dt
import hashlib as _hashlib
import json as _json

from src.measurement import schema as _sc

__all__ = ["assignment_key"]

_EPOCH = _dt.datetime(1970, 1, 1, tzinfo=_dt.timezone.utc)
_ONE_MS = _dt.timedelta(milliseconds=1)
_DIGEST_CHARS = 16


def assignment_key(at: _dt.datetime, assignments: _abc.Mapping[str, str]) -> str | None:
    """`apply_treatment` 한 번이 남기는 참 효과 파일의 연결 키를 계산한다.

    Args:
        at: 배정 시각 — `apply_treatment` 를 부른 순간의 세계 시각. 시간대가 있어야 한다(KST · UTC 무관,
            같은 순간이면 같은 키). 밀리초 미만은 시뮬레이터처럼 올림한다. 시뮬레이터 공개 API 로 얻는 법:
            `apply_treatment` 직전에 부른 `advance(n)` 이 돌려준 `RunSummary.end`, 또는 언제든
            `advance(0).end`(아무것도 쓰지 않고 현재 세계 시각을 돌려준다 — `restore`·`load_state` 직후처럼
            앞선 `RunSummary` 가 없을 때). 세계 시각은 항상 KST 자정이다.
        assignments: `apply_treatment` 에 넘긴 `customer_id`(`^C\\d{8}$`) → `treatment_id`(`^T[0-4]$`)
            그대로. 순서는 키에 영향이 없다. 고객이 그 세계에 있는지는 시뮬레이터만 안다 — 여기서는 형식만 본다.

    Returns:
        `"<배정 시각 epoch ms>-<배정 digest 앞 16자>"` — 예: `"1767193200000-0123456789abcdef"`.
        ms 는 부호 · 앞자리 0 없는 십진수, digest 는 소문자 16진수다. 파일 이름의
        `<배정 시각 ms>` 와 `<배정 digest 16자>` 를 `-` 로 이은 값과 문자 단위로 같다.
        배정이 비면 `None` — 시뮬레이터가 그때 파일을 쓰지 않으므로 "참 효과 없음" 이다.

    Raises:
        TypeError: `at` 이 `datetime` 이 아니거나, `assignments` 가 `Mapping` 이 아니거나, 키 · 값이 `str` 이
            아니다.
        ValueError: `at` 에 시간대가 없거나 1970-01-01T00:00Z 이전이다(키 형식의 `-` 구분이 깨진다), 또는
            `customer_id` · `treatment_id` 형식 위반. 하나라도 틀리면 키를 내지 않는다.
    """
    at_ms = _epoch_ms(at)
    ordered = _checked(assignments)
    if not ordered:
        return None
    return f"{at_ms}-{_digest(ordered)[:_DIGEST_CHARS]}"


def _epoch_ms(at: object) -> int:
    if not isinstance(at, _dt.datetime):
        raise TypeError(f"at 은 datetime 이어야 한다 (받음: {type(at).__name__})")
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError(f"at 에 시간대가 없다: {at!r}")
    # 시뮬레이터 `clock.ceil_ms` 와 같은 식 — 밀리초 미만은 올림한다.
    moment = -((_EPOCH - at) // _ONE_MS)
    if moment < 0:
        raise ValueError(f"at 이 1970-01-01T00:00Z 이전이다: {at.isoformat()}")
    return moment


def _checked(assignments: object) -> dict[str, str]:
    if not isinstance(assignments, _abc.Mapping):
        raise TypeError(
            f"assignments 는 Mapping 이어야 한다 (받음: {type(assignments).__name__})"
        )
    wrong_types: list[str] = []
    problems: list[str] = []
    for cid, tid in assignments.items():
        if not isinstance(cid, str) or not isinstance(tid, str):
            wrong_types.append(f"{cid!r}: {tid!r}")
            continue
        if not _sc.check_identifier("customer_id", cid):
            problems.append(f"customer_id 형식 위반: {cid!r}")
        if not _sc.check_identifier("treatment_id", tid):
            problems.append(f"{cid!r} 의 treatment_id 형식 위반: {tid!r}")
    if wrong_types:
        raise TypeError(f"배정의 키 · 값은 str 이어야 한다: {sorted(wrong_types)[:5]}")
    if problems:
        raise ValueError(f"배정 {len(problems)}건이 틀려 키를 내지 않는다: {sorted(problems)[:5]}")
    # `str()` 로 바꾸지 않는다 — 시뮬레이터는 받은 객체를 그대로 직렬화하고, `(str, Enum)` 은 `str()` 과 json 값이 다르다.
    return {cid: assignments[cid] for cid in sorted(assignments)}


def _digest(ordered: dict[str, str]) -> str:
    # 시뮬레이터 `rng.canonical_json` 과 같은 직렬화여야 같은 digest 가 나온다.
    payload = _json.dumps(
        ordered, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("ascii")
    return _hashlib.sha256(payload).hexdigest()
