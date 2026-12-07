"""실험실(Lab) 엔진 — 세계를 만들고, 기간을 진행하고, 전략을 분기해 비교하는 **탐색 실행** (리드 결정 2026-12-06).

    python -m src.orchestration.lab create  --customers 2000 --seed 7 --warmup-days 312 [--name 이름]
    python -m src.orchestration.lab compare --world W-… --strategies S0,S1,S5 [--days 42] [--budget-krw 금액]
                                            [--arms T1,T2,T3,T4] [--rule-min-days 28 --rule-max-days 90
                                             --rule-min-orders 2 --rule-action T3]
    python -m src.orchestration.lab advance --world W-… --days 30 [--strategy S5 …같은 조건 인자]
    python -m src.orchestration.lab schedule --world W-… --steps "30:,60:S1,60:S5"   # 구간을 차례로

무엇인가 — 실행 루프(`run_sprint`)는 "과거 312일 → 실험 42일 → 일곱 전략 42일"을 한 번에 끝까지 돌리는 **정해진 한 편**이다.
이 모듈은 같은 조각을 **단계로 쪼개** 사람이 고르게 한다: 몇 명을, 며칠 동안 만들지(`create`) · 지금 시점에서 어떤 전략들을
어떤 예산 · 규칙으로 견줄지(`compare` — 같은 시점에서 갈라 본 뒤 본선은 그대로 둔다) · 그중 무엇을 실제로 적용해 시간을
보낼지(`advance`). 단계마다 기록이 `results/lab/<world_id>/world.json` 에 쌓여, 실험 이력을 다시 열고 서로 견줄 수 있다.

지키는 것
  - 시뮬레이터는 공개 계약(`docs/simulator_api.md` — init · advance · snapshot · restore · apply_treatment · metrics ·
    save_state · load_state · exchange_bundle)만 부른다. 생성 설정(`config_path`)은 넘기지 않는다 — 고객의 성향은 시뮬레이터가
    정하고 이 모듈은 인원 · seed · 기간만 고른다. 숨김 영역 · 정답지는 읽지 않는다.
  - 예측 · 전략은 의사결정 모듈을 그대로 부른다(`run_sprint.decision_fn` · `call_plan`). 모델은 저장된 묶음을 **불러와 쓰기만**
    한다(다시 학습하지 않는다). 전략 S0~S6 의 정의는 바꾸지 않는다 — 사용자 규칙은 별도 ID `RULE` 이고, S1 의 규칙 값을
    이 호출 동안만 바꿔 같은 플래너로 고른다(`override_attr`).
  - **봉인된 평가와 섞지 않는다.** 결과는 `results/lab/` 아래에만 쓰고(`results/sprint-v0/` 를 건드리지 않는다), 최종 평가 ·
    재평가에 쓴 seed(``RESERVED_SEEDS``)로는 세계를 만들지 않는다 — 같은 세계를 조건을 바꿔 가며 다시 여는 길이 되기 때문이다
    (DR-226 HOLD-002).
  - 수치의 뜻이 정식 실행과 다르다는 것을 기록에 적는다: 이익 · 매출 · 마케팅비는 `sim.metrics` 의 **세계 전체 · 창
    [T, T+일수)** 값이고(정식 실행은 Eligible 모집단의 측정 계층 재계산 + 구간 추정), 한 번의 실행이다. 방향을 보는 용도다.
  - 값이 없으면 없다고 적는다(`status` · `reason`). 0 으로 채우지 않는다.

한 프로세스에 활성 세계는 하나다(공개 계약). 명령 하나가 프로세스 하나이고, 단계 사이의 세계는 `save_state` / `load_state`
로 잇는다. 분기는 한 명령 안에서 `snapshot` → `restore`(빈 루트) → `apply_treatment` → `advance` 로 만든다.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import secrets
import shutil
import sys
import time
import traceback
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping

from src.measurement import branch_key
from src.measurement import contracts as mc
from src.measurement import sink
from src.orchestration import lab_launch
from src.orchestration import run_sprint as rs
from src.simulator import api as sim

LAB = lab_launch.LAB
REPO_ROOT = rs.REPO_ROOT
KST = rs.KST

#: 최종 평가(DR-226) · 새 세계 재평가(DR-274)에 쓴 seed. 실험실에서 이 세계를 다시 만들지 않는다.
RESERVED_SEEDS: frozenset[int] = frozenset({20260910, 20260911})
STRATEGY_IDS: tuple[str, ...] = (*rs.STRATEGIES, "RULE")
ARMS: tuple[str, ...] = ("T1", "T2", "T3", "T4")
#: 이탈 예측에 쓸 모델. hist_gb = 저장 묶음의 모델(개발 세계에서 학습 · 고정), lstm = 이 세계의 과거로 그 자리에서 학습(`lab_dl`).
CHURN_MODELS: tuple[str, ...] = ("hist_gb", "lstm")
MAX_CUSTOMERS = 20000          # 화면에서 기다릴 수 있는 크기. 5만 명 정식 실행은 run_sprint 의 일이다.
MAX_STEP_DAYS = 180
MAX_SCHEDULE_STEPS = 12
PROFILE = "reference"
MEASURE_NOTE = ("탐색 실행 — 이익 · 매출 · 마케팅비는 sim.metrics 의 세계 전체 · 창 [T, T+일수) 값이다. "
                "정식 실행(run_sprint)의 Eligible 모집단 측정 · 95% 구간과 정의가 다르고, 한 번의 실행이다.")


class LabError(Exception):
    """입력이나 상태가 맞지 않아 실행하지 않는다 — 사유를 그대로 화면에 보인다."""


def results_root() -> Path:
    """기록 폴더 — 접수 창구(`lab_launch`)와 같은 함수다(정의가 두 벌이면 접수 기록과 엔진 기록이 다른 곳에 쌓인다)."""
    return lab_launch.results_root()


def data_root() -> Path:
    return Path(os.environ.get("AIROI_LAB_DATA") or REPO_ROOT / "data" / "lab")


def default_models() -> Path | None:
    value = os.environ.get("AIROI_LAB_MODELS")
    return Path(value) if value else None


def now_iso() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def iso(stamp: Any) -> str | None:
    return stamp.isoformat() if isinstance(stamp, datetime) else None


def parse_stamp(text: str) -> datetime:
    """기록의 시각 문자열 → 시간대가 있는 datetime. 저장소 규칙대로 `timeparse` 를 거친다(3.10 의 `Z` 접미사)."""
    from src.measurement.timeparse import parse_datetime

    return parse_datetime(text)


# ── 기록 ───────────────────────────────────────────────────────────────────
def world_dir(world_id: str) -> Path:
    if not world_id or any(ch not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-" for ch in world_id):
        raise LabError(f"세계 ID 형식이 아니다: {world_id!r}")
    return results_root() / world_id


def write_json(path: Path, body: Mapping[str, Any]) -> None:
    """같은 폴더의 임시 파일에 쓰고 바꿔치기한다 — 화면이 반쯤 쓴 파일을 읽지 않게."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(rs.to_jsonable(body), ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def read_world(world_id: str) -> dict[str, Any]:
    path = world_dir(world_id) / "world.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise LabError(f"세계 기록이 없다: {world_id}") from error


# ── 본선 확인 · 보류 ─────────────────────────────────────────────────────────
# 본선의 진행(이벤트 쓰기 · 상태 저장)은 세계 기록(`world.json`)의 교체보다 앞선다. 그 사이에 멈춘 명령은 「적용이 저장됐는지
# 모른다」 — 그 상태에서 같은 결정을 다시 접수하면 진행 기록(`job.json`)이 덮여 사라지고, 화면은 누를 수 있는 버튼을 보인다
# (#381 재리뷰). 그래서 그 상태는 세계 폴더의 **보류 기록** `hold.json` 으로 따로 남기고, 본선을 바꾸는 명령은 시작할 때
# 세계 기록이 가리키는 본선과 본선 루트의 실제 계보를 맞대 본다. 판정은 여기(엔진) 한 곳이 하고 화면은 그 기록을 읽기만 한다.
#
# 보류 기록은 **본선을 바꾸기 전에** 쓴다(#381 4차 리뷰 P2). 전에는 멈춘 **뒤에** 썼는데, 그때 쓰지 못하면 「적용 불명」이
# 진행 기록에만 남았고 다음 접수가 그것을 덮었다. 이제 순서는 ① 「이 명령이 지금부터 본선을 바꾼다」(``status: "changing"``)를
# 보류 기록에 쓴다 — 못 쓰면 본선을 바꾸지 않는다(`mark_changing`) ② 본선을 바꾼다 ③ 세계 기록을 저장한다 ④ 그 기록을
# 지운다(`settle_saved`). ②와 ③ 사이에 멈추면 — 예외든 강제 종료든 — ①의 기록이 그대로 남아 보류가 된다. 멈춘 뒤의 본선
# 확인(`hold_if_unsettled`)은 그 기록을 지우거나(본선이 그대로다) 확인 결과를 덧붙일 뿐이고, 그 쓰기가 실패해도 보류는 남는다.
HOLD_FILE = lab_launch.HOLD_NAME
HOLD_RELEASE = lab_launch.HOLD_RELEASE
MAIN_LINE_UNSAVED = lab_launch.MAIN_LINE_UNSAVED
#: 보류 기록의 ``status`` — ``changing`` 은 본선을 바꾸는 명령이 시작 전에 남긴 것, ``held`` 는 멈춘 뒤 본선 확인 결과를 적은 것이다.
#: 어느 쪽이든 기록이 있는 동안 본선을 바꾸는 명령은 본선 확인을 통과해야 한다.
HOLD_CHANGING = "changing"
HOLD_HELD = "held"
MAIN_LINE_CHANGING = "이 명령이 본선을 바꾸기 시작했다 — 세계 기록이 저장되면 이 기록은 지워진다. 남아 있으면 저장 전에 멈춘 것이다"
HOLD_NOT_WRITTEN = "본선을 바꾸기 전에 남겨야 하는 보류 기록을 쓰지 못했다 — 본선에는 아무것도 적용하지 않았다"


def main_line_check(world: Mapping[str, Any]) -> dict[str, Any]:
    """세계 기록이 가리키는 본선과 본선 루트의 실제 계보를 맞댄다 — 측정 계층의 `verify_lineage` · `latest_run_id` 로.

      ``same``     본선의 마지막 실행 기록이 세계 기록의 것과 같고 계보가 디스크와 맞다 — 본선은 기록보다 나아가지 않았다.
      ``ahead``    본선의 마지막 실행 기록이 세계 기록의 것보다 뒤다 — 진행은 됐고 세계 기록만 저장되지 않았다.
      ``damaged``  계보가 디스크와 어긋나거나(쓰다 만 흔적) 사슬이 갈라졌거나 세계 기록의 실행 기록이 본선에 없다.
      ``unknown``  대조하지 못했다 — 세계 기록에 본선 정보가 없다 · 본선에 실행 기록 폴더가 없다 · 읽지 못했다.

    읽기만 한다. 시뮬레이터를 부르지 않는다(상태를 불러오면 그 자체가 본선에 손을 대는 일이다).
    """
    state = world.get("state") if isinstance(world.get("state"), Mapping) else {}
    root, recorded = state.get("main_root"), state.get("main_run_id")
    out: dict[str, Any] = {"state": "unknown", "reason": None, "recorded_run_id": recorded if isinstance(recorded, str) else None,
                           "head_run_id": None, "checked_at": now_iso()}
    if not isinstance(root, str) or not root or not isinstance(recorded, str) or not recorded:
        return {**out, "reason": "세계 기록에 본선의 위치나 마지막 실행 기록이 없다"}
    try:
        lineage = sink.verify_lineage(root)
        known = {record.get("run_id") for record in sink.run_records(root) if not record.get("unreadable")}
        head = sink.latest_run_id(root)
    except Exception as error:  # noqa: BLE001 — 읽지 못한 것 자체가 답이다
        return {**out, "reason": f"본선의 실행 기록을 읽지 못했다 — {type(error).__name__}: {error}"}
    out["head_run_id"] = head
    if lineage.verification == "not_run":
        return {**out, "reason": f"본선에 실행 기록이 없어 대조하지 못했다 — {lineage.detail}"}
    if lineage.verification != "ok":
        return {**out, "state": "damaged", "reason": f"본선의 실행 기록과 디스크가 어긋난다(쓰다 만 흔적일 수 있다) — {lineage.detail}"}
    if head is None:
        return {**out, "state": "damaged", "reason": "본선의 실행 기록 사슬에 머리가 하나가 아니다(갈라졌거나 비었다)"}
    if head == recorded:
        return {**out, "state": "same"}
    if recorded in known:
        return {**out, "state": "ahead",
                "reason": f"본선의 마지막 실행 기록({head})이 세계 기록의 것({recorded})보다 뒤다 — 본선은 진행됐고 세계 기록만 저장되지 않았다"}
    return {**out, "state": "damaged", "reason": f"세계 기록이 가리키는 실행 기록({recorded})이 본선에 없다"}


def hold_path(world_id: str) -> Path:
    return world_dir(world_id) / HOLD_FILE


def read_hold(world_id: str) -> dict[str, Any] | None:
    """보류 기록 — 없으면 ``None``. 파일은 있는데 읽지 못하면 보류로 본다(풀렸다고 볼 근거가 없다)."""
    path = hold_path(world_id)
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        return {"lab": LAB, "world_id": world_id, "status": "held", "unreadable": f"{type(error).__name__}: {error}"}
    return body if isinstance(body, dict) else {"lab": LAB, "world_id": world_id, "status": "held", "unreadable": "보류 기록의 형식이 맞지 않는다"}


def write_hold(world_id: str, job: "Job | None", check: Mapping[str, Any], reason: str, previous: Mapping[str, Any] | None = None,
               status: str = HOLD_HELD) -> dict[str, Any]:
    """보류를 건다(이미 있으면 처음 건 명령 · 시각은 두고 본선 확인 결과와 사유만 새로 적는다)."""
    by = (previous or {}).get("by")
    if not isinstance(by, Mapping):
        by = None if job is None else {"job_id": job.job_id, "command": job.body.get("command"), "args": job.body.get("args")}
    body = {"lab": LAB, "world_id": world_id, "status": status, "created_at": (previous or {}).get("created_at") or now_iso(),
            "updated_at": now_iso(), "by": by, "reason": reason, "main_line": dict(check), "release": HOLD_RELEASE}
    if (previous or {}).get("carried_from"):
        body["carried_from"] = previous["carried_from"]      # 앞 명령의 진행 기록에서 옮겨 온 보류라는 표시는 지우지 않는다
    write_json(hold_path(world_id), body)
    return body


def _own_mark(hold: Mapping[str, Any] | None, job: "Job") -> bool:
    """이 보류 기록이 이 명령이 본선을 바꾸기 전에 남긴 것인가(다른 명령의 보류는 이 명령이 지우지 않는다)."""
    by = hold.get("by") if isinstance(hold, Mapping) else None
    return isinstance(by, Mapping) and hold.get("status") == HOLD_CHANGING and by.get("job_id") == job.job_id


def mark_changing(world_id: str, job: "Job") -> None:
    """본선을 바꾸기 **직전** 에 부른다 — 「이 명령이 지금부터 본선을 바꾼다」를 보류 기록에 먼저 남긴다(#381 4차 리뷰 P2).

    이 기록이 디스크에서 다시 읽힌 뒤에만 본선을 바꾼다. 쓰지 못했거나 읽어 보니 이 명령의 것이 아니면 `LabError` 로 멈춘다 —
    본선은 그대로다. 세계 기록이 저장되면 `settle_saved` 가 지우고, 저장 전에 멈추면(예외 · 강제 종료 어느 쪽이든) 그대로 남아
    보류가 된다. 다른 명령이 남긴 보류가 있으면 덮어쓰지 않는다(`guard_main_line` 을 지난 뒤라 올 수 없는 자리지만, 왔다면 멈춘다).
    """
    existing = read_hold(world_id)
    if existing is not None and not _own_mark(existing, job):
        raise LabError("이 세계에 풀리지 않은 보류 기록이 있다 — 본선에는 아무것도 적용하지 않았다")
    check = {"state": "unknown", "reason": "아직 대조하지 않았다 — 본선을 바꾸는 명령이 끝을 남기지 않았다", "recorded_run_id": None,
             "head_run_id": None, "checked_at": None}
    try:
        write_hold(world_id, job, check, MAIN_LINE_CHANGING, previous=existing, status=HOLD_CHANGING)
        _sync(hold_path(world_id))
        written = read_hold(world_id)
    except Exception as error:  # noqa: BLE001 — 남기지 못했으면 바꾸지 않는다
        raise LabError(f"{HOLD_NOT_WRITTEN} — {type(error).__name__}: {error}") from error
    if not _own_mark(written, job):
        raise LabError(f"{HOLD_NOT_WRITTEN} — 쓴 기록이 다시 읽히지 않는다")


def _sync(path: Path) -> None:
    """파일 내용을 디스크까지 내려보낸다(되는 만큼). 못 해도 멈추지 않는다 — 기록 자체는 이미 바꿔치기로 놓였다."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def settle_saved(world_id: str, job: "Job") -> None:
    """세계 기록을 저장한 **직후** 에 부른다 — 이 명령의 「바꾸는 중」 기록을 지우고 진행 기록에 저장됐다고 적는다. 예외를 올리지 않는다.

    지우지 못하면 보류가 남는다(막히는 쪽으로 틀린다) — 다음 본선 확인이 「같다」를 확인하고 푼다. 진행 기록의 ``main_line`` 은
    ``saved`` 로 바꾼다: 뒤 구간이 본선을 바꾸기 전에 멈췄을 때 앞 구간의 ``changing`` 이 「바꾸는 중」으로 읽히지 않게.
    """
    left = False
    try:
        if _own_mark(read_hold(world_id), job):
            hold_path(world_id).unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        left = True
    try:
        if left:
            job.progress(main_line="saved", held=True)
        else:
            job.progress(main_line="saved")
    except Exception:  # noqa: BLE001 — 세계 기록은 이미 저장됐다. 진행 기록을 못 써도 그 사실은 바뀌지 않는다
        pass


def guard_main_line(world_id: str, world: Mapping[str, Any], job: "Job", explicit: bool = False) -> dict[str, Any]:
    """본선을 바꾸기 **전** 에 부른다 — 세계 기록과 본선이 맞는지 보고, 보류가 있으면 풀거나 유지한다. 본선 확인 결과를 돌려준다.

      - 같다(``same``): 보류가 있었으면 푼다(적용 전에 멈췄다고 확인된 것이다). 진행한다.
      - 본선이 앞서 있다 · 어긋났다: 보류를 걸고(있으면 유지하고) 거절한다 — 그 세계는 이어서 쓸 수 없다.
      - 대조하지 못했다: 보류가 있으면 거절한다(유지). 보류가 없으면 막지 않는다 — 어긋났다는 근거 없이 멈추지 않는다
        (실행 기록을 남기기 전의 세계 · 시험 대역). ``explicit`` (사람이 누른 「본선 확인」)이면 그 사실을 거절로 알린다.

    보류는 ``held`` (멈춘 뒤 확인 결과를 적은 것)와 ``changing`` (본선을 바꾸던 명령이 시작 전에 남기고 끝을 남기지 못한 것)을
    같이 본다. 앞 명령의 「적용 불명」이 진행 기록에만 남은 경우는 접수할 때 이미 보류 기록으로 옮겨져 있다
    (`lab_launch.keep_unsettled` — 옮기지 못하면 접수 자체가 거절된다). 그래서 「보류가 없다」는 「불명이 없다」와 같다.
    """
    hold = read_hold(world_id)
    check = main_line_check(world)
    if check["state"] == "same":
        if hold is not None:
            hold_path(world_id).unlink(missing_ok=True)
            job.progress(hold_released={"by": hold.get("by"), "reason": hold.get("reason"), "held_since": hold.get("created_at"),
                                        "main_line": check})
        return check
    if check["state"] == "unknown":
        if hold is None:
            if explicit:
                raise LabError(f"본선을 대조하지 못했다 — {check['reason']}")
            return check
        reason = hold.get("reason") if hold.get("status") == HOLD_HELD else None
        try_hold(world_id, job, check, reason or MAIN_LINE_UNSAVED, hold)      # 못 써도 있던 보류 기록은 그대로 남는다
        raise LabError(f"지난 명령의 적용이 저장됐는지 확인하지 못해 이 세계의 진행을 보류하고 있고, 지금도 본선을 대조하지 못했다 — {check['reason']}")
    what = "본선이 세계 기록보다 앞서 있어" if check["state"] == "ahead" else "본선의 실행 기록과 디스크가 어긋나"
    # 보류 기록을 못 써도 거절한다 — 이 판정은 본선 루트에서 매번 다시 읽는 것이라, 기록이 없어도 다음 명령이 같은 답을 받는다
    try_hold(world_id, job, check, check["reason"], hold)
    raise LabError(f"이 세계는 {what} 이어서 쓸 수 없다 — 새 세계로 시작한다({check['reason']})")


def try_hold(world_id: str, job: "Job | None", check: Mapping[str, Any], reason: str, previous: Mapping[str, Any] | None) -> bool:
    """보류 기록에 본선 확인 결과를 적는다. 쓰지 못해도 예외를 올리지 않고 False — 부르는 쪽은 어느 쪽이든 멈춘다."""
    try:
        write_hold(world_id, job, check, reason, previous=previous)
        return True
    except Exception:  # noqa: BLE001
        return False


def hold_if_unsettled(world_id: str, job: "Job") -> None:
    """본선을 바꾸기 시작한 뒤 세계 기록을 저장하지 못하고 멈춘 명령을 닫기 직전에 부른다.

    보류 기록은 본선을 바꾸기 전에 이미 남겼다(`mark_changing`). 여기서는 본선을 맞대 보고 그 기록을 정리한다.

      - 본선이 기록보다 나아가지 않았다(``same``): 그 기록을 지우고 진행 기록에 ``unchanged`` 로 적는다 — 아무것도 남지 않았다.
        지우지 못하면 보류는 남는다(``held: true``) — 다음 본선 확인이 푼다.
      - 그 밖(앞서 있다 · 어긋났다 · 대조하지 못했다): 보류 기록에 확인 결과와 사유를 덧붙인다. **그 쓰기가 실패해도 먼저 남긴
        기록이 디스크에 있으므로 보류는 유지된다** — ``held`` 는 「지금 보류 기록이 있는가」를 다시 읽어 적는다.

    어떤 예외도 올리지 않는다.
    """
    try:
        progress = job.body.get("progress") or {}
        if progress.get("main_line") != "changing":
            return
        try:
            check = main_line_check(read_world(world_id))
        except Exception as error:  # noqa: BLE001
            check = {"state": "unknown", "reason": f"세계 기록을 읽지 못했다 — {type(error).__name__}: {error}",
                     "recorded_run_id": None, "head_run_id": None, "checked_at": now_iso()}
        if check["state"] == "same":
            left = False
            try:
                if _own_mark(read_hold(world_id), job):
                    hold_path(world_id).unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                left = True
            job.body["progress"] = {**progress, "main_line": "unchanged", "main_line_check": check, **({"held": True} if left else {})}
            return
        try_hold(world_id, job, check, f"{MAIN_LINE_UNSAVED} — {check['reason']}", read_hold(world_id))
        try:
            held = read_hold(world_id) is not None
        except Exception:  # noqa: BLE001
            held = False
        job.body["progress"] = {**progress, "main_line_check": check, "held": held}
    except Exception:  # noqa: BLE001
        pass


class Job:
    """한 명령의 진행 기록 `job.json` — 화면이 이것을 읽어 지금 무엇을 하는지 보인다.

    화면에서 띄운 명령은 접수 창구(`lab_launch`)가 먼저 ``status: "starting"`` 기록을 써 둔다. 여기서는 그 기록을 이어받아
    ``running`` 으로 바꾼다(접수 시각은 남긴다). 창구 없이 명령줄에서 바로 돌려도 똑같이 동작한다.
    """

    def __init__(self, world_id: str, command: str, args: Mapping[str, Any]) -> None:
        self.world_id = world_id
        self.path = world_dir(world_id) / "job.json"
        #: 실제 일을 시작했는가 — 그 전에 조건이 맞지 않아 멈추면 「거절」이고(아무것도 하지 않았다), 그 뒤면 「실패」다.
        self.working = False
        #: 실패로 닫기 직전에 불린다(``before_fail(error)``) — 닫는 기록과 **같은 쓰기** 에 「어디까지 저장됐나」를 싣는 자리다.
        self.before_fail: Any = None
        launcher = _launcher_pid()
        given = os.environ.get(lab_launch.JOB_ID_ENV)

        def begin(accepted: Any) -> None:
            self.body: dict[str, Any] = {
                "lab": LAB, "world_id": world_id, "job_id": self.job_id, "command": command, "args": dict(args), "pid": os.getpid(),
                "status": "running", "accepted_at": accepted, "started_at": now_iso(), "updated_at": now_iso(), "stage": "시작",
                "log": [], "error": None, "progress": None,
            }
            self._t0 = time.time()
            write_json(self.path, self.body)

        if launcher is not None:
            # 창구가 접수 슬롯을 잡고 접수 기록을 써 뒀다. 슬롯과 그 기록이 **이 명령의 것**일 때만 이어받는다(식별자 대조).
            # 확인 → 슬롯에 이 엔진의 PID 잇기 → 첫 기록 쓰기를 회수와 같은 보호 구간 안에서 한 번에 한다(`lab_launch.hand_over`).
            # 그 사이 창구가 죽어 다른 명령이 슬롯을 회수했다면 여기서 아무것도 쓰지 않고 멈춘다(PR #380 리뷰 4차 P2).
            if not lab_launch.valid_job_id(given):
                raise LabError("접수 기록이 이 명령의 것이 아니다 — 이 세계에 다른 명령이 접수됐다")
            self.job_id, self._owns_slot = given, False
            refused = lab_launch.hand_over(world_id, given, os.getpid(), lambda previous: begin(previous.get("accepted_at")))
            if refused is not None:
                raise LabError(refused)
        else:
            # 창구 없이 바로 부른 경우(명령줄 · 시험) — 같은 슬롯을 여기서 잡는다. 끝낼 때 놓는다.
            self.job_id = lab_launch.new_job_id()
            busy = lab_launch.acquire_slot(world_id, self.job_id, command)
            if busy is not None:
                raise LabError(busy)
            self._owns_slot = True
            # 이 접수가 진행 기록을 바꾸기 전에 — 앞 명령의 「적용 불명」이 그 기록에만 남아 있으면 보류 기록으로 옮긴다.
            # 옮기지 못하면 접수하지 않는다(창구를 거친 접수는 창구가 같은 일을 한다 — `lab_launch.launch`).
            kept = lab_launch.keep_unsettled(world_id)
            if kept is not None:
                lab_launch.release_slot(world_id, self.job_id)
                self._owns_slot = False
                raise LabError(kept)
            begin(None)

    def stage(self, message: str) -> None:
        self.working = True
        self.body["stage"] = message
        self.body["updated_at"] = now_iso()
        self.body["log"].append({"t": round(time.time() - self._t0, 1), "message": message})
        write_json(self.path, self.body)
        print(f"[{time.time() - self._t0:6.1f}s] {message}", flush=True)

    def progress(self, **fields: Any) -> None:
        """어디까지 끝났고 지금 무엇을 하는지 — 실패했을 때 「무엇이 기록에 남았고 어디서 멈췄나」를 화면이 말할 수 있게 한다."""
        self.body["progress"] = {**(self.body.get("progress") or {}), **fields}
        self.body["updated_at"] = now_iso()
        write_json(self.path, self.body)

    def finish(self, status: str, error: str | None = None) -> None:
        try:
            self.body.update(status=status, error=error, updated_at=now_iso(), seconds=round(time.time() - self._t0, 1))
            write_json(self.path, self.body)
        finally:
            if self._owns_slot:
                lab_launch.release_slot(self.world_id, self.job_id)
                self._owns_slot = False

    def fail(self, error: BaseException) -> None:
        """예외로 끝난 명령을 닫는다 — 일을 시작하기 전에 조건이 맞지 않아 멈춘 것은 ``refused``, 그 밖은 ``failed``."""
        refused = isinstance(error, LabError) and not self.working
        if self.before_fail is not None:
            try:
                self.before_fail(error)
            except Exception:  # noqa: BLE001 — 덧붙일 기록을 못 만들어도 실패는 그대로 닫는다
                pass
        self.finish("refused" if refused else "failed", failure_reason(error))


def failure_reason(error: BaseException) -> str:
    """진행 기록에 남길 실패 사유. 조건이 맞지 않아 멈춘 것(`LabError`)은 그 문장 그대로, 그 밖의 예외는 종류를 앞에 붙인다."""
    return str(error) if isinstance(error, LabError) else f"{type(error).__name__}: {error}"


def _launcher_pid() -> int | None:
    try:
        return int(os.environ.get(lab_launch.LAUNCH_PID_ENV) or "")
    except ValueError:
        return None


# ── 분기 폴더 ───────────────────────────────────────────────────────────────
def new_attempt() -> str:
    """비교 한 번의 시도 이름 — 분기 폴더가 시도마다 새로 생기게 한다."""
    return f"{datetime.now(KST):%Y%m%d%H%M%S}-{secrets.token_hex(2)}"


def branch_root(world_id: str, index: int, attempt: str, strategy: str) -> Path:
    """비교 단계의 전략 하나가 쓰는 시뮬레이터 출력 폴더 — **시도마다 다르다**(PR #380 리뷰 P2).

    공개 계약의 ``restore`` 는 비어 있는 새 폴더를 요구한다. 폴더 이름이 단계 번호 · 전략뿐이면, 비교가 도중에 실패했을 때
    (단계 번호가 늘지 않는다) 같은 조건으로 다시 실행한 비교가 앞 시도가 남긴 폴더에 걸려 또 실패한다.
    """
    return data_root() / world_id / "raw" / f"step{index:02d}-{attempt}-{strategy}"


def remove_branches(world_id: str, roots: list[Path]) -> dict[str, Any]:
    """실패한 시도가 만든 분기 폴더를 지운다. 이 세계의 ``raw/step…`` 아래가 아니면 손대지 않는다. 못 지운 것은 사유를 남긴다."""
    base = (data_root() / world_id / "raw").resolve()
    removed, kept = 0, []
    for root in roots:
        try:
            target = root.resolve()
            if target.parent != base or not target.name.startswith("step"):
                kept.append({"path": str(root), "reason": "이 세계의 분기 폴더가 아니다"})
                continue
            if target.exists():
                shutil.rmtree(target)
                removed += 1
        except OSError as error:
            kept.append({"path": str(root), "reason": f"{type(error).__name__}: {error}"})
    return {"removed": removed, "not_removed": kept}


# ── 값 꺼내기 ───────────────────────────────────────────────────────────────
def metric_record(metrics: Mapping[str, Any] | None, key: str) -> dict[str, Any]:
    """`sim.metrics` 한 칸 → `{status, value, reason}`. ok 가 아니면 값은 None 이다."""
    metric = (metrics or {}).get(key)
    if metric is None:
        return {"status": "not_run", "value": None, "reason": f"sim.metrics 에 {key} 가 없다"}
    body = mc.metric_to_json(metric)
    ok = body.get("status") == "ok"
    return {"status": body.get("status"), "value": body.get("value") if ok else None,
            "reason": None if ok else (body.get("reason_detail") or body.get("reason_code") or "값 없음")}


def window_metrics(start: datetime, end: datetime) -> tuple[dict[str, Any], Mapping[str, Any] | None]:
    try:
        raw = sim.metrics(start, end)
    except Exception as error:  # noqa: BLE001 — 지표를 못 받아도 단계 기록은 남긴다
        reason = f"{type(error).__name__}: {error}"
        return {key: {"status": "not_run", "value": None, "reason": reason}
                for key in ("revenue", "contribution_profit", "marketing_cost", "events_total")}, None
    out = {key: metric_record(raw, key) for key in ("revenue", "contribution_profit", "marketing_cost", "events_total")}
    out["events_by_type"] = {key.split(".", 1)[1]: metric_record(raw, key)["value"]
                             for key in sorted(raw) if key.startswith("events.")}
    return out, raw


def ok_value(record: Mapping[str, Any] | None) -> float | None:
    if not record or record.get("status") != "ok" or record.get("value") is None:
        return None
    return float(record["value"])


# ── 조건 ───────────────────────────────────────────────────────────────────
def parse_conditions(args: argparse.Namespace, *, single: bool) -> dict[str, Any]:
    """명령 인자 → 실험 조건. 틀린 값은 여기서 멈춘다(조용히 고쳐 쓰지 않는다)."""
    raw = [args.strategy] if single else [s for s in (args.strategies or "").split(",") if s]
    strategies = list(dict.fromkeys(s.strip() for s in raw if s))
    unknown = [s for s in strategies if s not in STRATEGY_IDS]
    if unknown:
        raise LabError(f"알 수 없는 전략: {unknown} (고를 수 있는 것: {', '.join(STRATEGY_IDS)})")
    if not single and len(strategies) < 2:
        raise LabError("비교하려면 전략을 둘 이상 고른다")
    arms = [a.strip() for a in (args.arms or ",".join(ARMS)).split(",") if a.strip()]
    if not arms or any(a not in ARMS for a in arms):
        raise LabError(f"처치는 {', '.join(ARMS)} 중에서 고른다: {arms}")
    budget = args.budget_krw
    if budget is not None and budget <= 0:
        raise LabError("예산은 0 보다 커야 한다")
    rule = None
    if "RULE" in strategies:
        rule = {"min_days_since_last_purchase": args.rule_min_days, "max_days_since_last_purchase": args.rule_max_days,
                "min_lifetime_order_count": args.rule_min_orders, "action": args.rule_action}
        if not (0 <= rule["min_days_since_last_purchase"] <= rule["max_days_since_last_purchase"]):
            raise LabError("사용자 규칙의 미구매 일수 범위가 맞지 않는다(최소 ≤ 최대)")
        if rule["min_lifetime_order_count"] < 0 or rule["action"] not in ARMS:
            raise LabError("사용자 규칙의 구매 횟수 · 처치 값이 맞지 않는다")
    churn_model = getattr(args, "churn_model", None) or "hist_gb"
    if churn_model not in CHURN_MODELS:
        raise LabError(f"이탈 예측 모델은 {', '.join(CHURN_MODELS)} 중에서 고른다: {churn_model!r}")
    return {"strategies": strategies, "arms": arms, "rule": rule, "churn_model": churn_model,
            "budget": {"mode": "explicit" if budget is not None else "c_rule", "krw": budget}}


# ── 세계 잇기 · 예측 ─────────────────────────────────────────────────────────
def resume(world: Mapping[str, Any]) -> tuple[Path, datetime]:
    """저장된 상태를 본선 루트에 이어 붙인다. 본선 루트의 마지막 실행이 그 상태에서 끝났어야 한다(공개 계약)."""
    state = world["state"]
    main_root = Path(state["main_root"])
    sim.load_state(state["state_id"], main_root)
    return main_root, parse_stamp(world["timeline"]["now"])


def load_models(world: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    path = (world.get("models") or {}).get("path")
    if not path:
        raise LabError("이 세계에 쓸 저장 모델이 정해지지 않았다(--models 또는 AIROI_LAB_MODELS)")
    try:
        loaded, manifest = rs.load_saved_models(Path(path))
    except rs.ModelLoadError as error:
        raise LabError(f"저장 모델을 불러오지 못했다: {error}") from error
    return loaded, manifest


def predict(events: Any, at: datetime, loaded: Mapping[str, Any], history_metrics: Mapping[str, Any] | None,
            arms: list[str], lstm: Mapping[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, Any], Any]:
    """`at` 시점의 고객별 점수와 그 요약. 점수가 없으면 그 키를 빼고 사유를 남긴다(run_sprint 의 scores_t2 와 같은 순서)."""
    X = rs.decision_fn("build_feature_table")(events, at)
    scores: dict[str, Any] = {}
    missing: dict[str, str] = {}
    if "churn" in loaded:
        scores["churn_p"] = rs.decision_fn("predict_churn_proba")(loaded["churn"][0], X)
    else:
        missing["churn_p"] = "저장 묶음에 이탈 모델이 없다"
    if "uplift" in loaded:
        cate = rs.decision_fn("predict_cate")(loaded["uplift"][0], X)
        scores["cate"] = cate[[a for a in cate.columns if a in arms]]
    else:
        missing["cate"] = "저장 묶음에 Uplift 모델이 없다"
    if "clv_12m" in loaded:
        scores["clv"] = rs.decision_fn("predict_lifetime")(loaded["clv_12m"][0], events, at, customers=X.index)
    else:
        missing["clv"] = "저장 묶음에 12개월 CLV 모델이 없다"
    eligible_counts: dict[str, Any] = {}
    try:
        judged = rs.eligibility(events, at, X.index, rs.customer_signups(at))
        scores.update(rs.s1_inputs(events, at, X.index, judged["flags"]))
        eligible_counts = judged["counts"]
    except rs.NotRun as reason:
        for key in ("days_since_last_purchase", "lifetime_order_count", "eligible"):
            missing[key] = f"Eligible 을 판정하지 못했다 — {reason}"
    rate, basis = rs.margin_rate_basis(history_metrics)
    if rate is not None:
        scores["margin_rate"] = rate
    else:
        missing["margin_rate"] = basis.get("reason", "기여이익률 근거 없음")

    summary: dict[str, Any] = {"index_time": iso(at), "n_scored": int(len(X)), "eligible": eligible_counts,
                               "scores_available": sorted(scores), "scores_missing": missing,
                               "margin_rate": {"value": rate, "source": basis.get("source")}}
    dl_info = None
    if lstm is not None:
        # 딥러닝을 골랐으면 그 확률로 바꾼다. 못 돌리면 멈춘다 — 저장 모델로 조용히 대신하지 않는다.
        from src.orchestration.lab_dl import lstm_churn_scores

        try:
            scored, dl_info = lstm_churn_scores(events, at, seed=lstm["seed"], observation=lstm["observation"])
        except rs.NotRun as reason:
            raise LabError(f"딥러닝(LSTM) 이탈 예측을 돌리지 못했다 — {reason}") from reason
        scores["churn_p"] = scored.reindex(X.index)
    if "churn_p" in scores:
        p = scores["churn_p"].astype(float)
        edges = [i / 10 for i in range(11)]
        counts = [int(((p >= lo) & ((p < hi) if hi < 1 else (p <= hi))).sum()) for lo, hi in zip(edges, edges[1:])]
        # 「위험 고객」의 임계는 저장 모델에 딸린 값이다. 딥러닝 확률에는 그 임계가 없으므로 세지 않는다(다른 모델의 임계를 빌리지 않는다).
        threshold = None if dl_info is not None else rs.deployed_threshold(loaded["churn"][0]).get("value")
        summary["churn"] = {
            "mean": float(p.mean()) if p.notna().any() else None, "histogram": {"edges": edges, "counts": counts},
            "threshold": threshold,
            "n_at_risk": None if threshold is None else int((p >= threshold).sum()),
            "model": "lstm" if dl_info is not None else "hist_gb",
            "model_version": (dl_info or {}).get("model") if dl_info is not None else (loaded["churn"][1] or {}).get("model_version"),
            "n_missing": int(p.isna().sum()),
            "training": dl_info,
        }
    if "churn_p" in scores and "cate" in scores:
        try:
            uplift = rs.decision_fn("uplift_score")(scores["cate"])
            summary["quadrants"] = rs.decision_fn("quadrant_summary")(uplift, scores["churn_p"])
        except Exception as error:  # noqa: BLE001 — 요약은 보조다. 못 내면 사유만 남긴다
            summary["quadrants"] = {"status": "not_run", "reason": f"{type(error).__name__}: {error}"}
    if "clv" in scores:
        clv = scores["clv"].astype(float)
        summary["clv"] = {"median": float(clv.median()) if clv.notna().any() else None,
                          "n_missing": int(clv.isna().sum())}
    return scores, summary, X


def plan_for(strategy: str, scores: Mapping[str, Any], budget: float | None, costs: Mapping[str, float],
             rule: Mapping[str, Any] | None) -> dict[str, str]:
    """전략 하나의 배정. S0 은 무처치, S1 은 상한 없이(그 비용이 C_rule), 나머지는 같은 예산 안에서."""
    if strategy == "S0":
        return {}
    if strategy == rs.BASELINE_STRATEGY:
        return dict(rs.call_plan(strategy, scores, None, costs))
    if budget is None:
        raise rs.NotRun("예산이 정해지지 않았다 — S1 계획 비용(C_rule)도 직접 준 예산도 없다")
    if strategy == "RULE":
        if rule is None:
            raise rs.NotRun("사용자 규칙 값이 없다")
        from src.decision.custom_rule import plan_custom_rule

        try:
            return dict(plan_custom_rule(scores, rule, budget, costs))
        except KeyError as error:
            raise rs.NotRun(f"사용자 규칙에 필요한 점수가 없다: {error}") from error
    return dict(rs.call_plan(strategy, scores, budget, costs))


def churn_rate_in(events: Any, branch_root: Path, at: datetime, days: int, summary: Any, raw_metrics: Any,
                  main_proof: Mapping[str, Any], eligible: list[str], keep: dict[str, Any] | None = None) -> dict[str, Any]:
    """분기 창의 이탈률 — 학습과 같은 라벨 함수(`build_outcomes`)로, Eligible 고객 안에서 센다.

    ``keep`` 을 주면 읽은 분기 이벤트 표를 ``keep["events"]`` 에, 그 실행의 관측 근거를 ``keep["observation"]`` 에 남긴다 —
    타임라인(`lab_timeline`)이 같은 표를 다시 읽지 않고, 근거가 부족한 표를 「구매 0」으로 읽지 않게."""
    try:
        proof = rs.verify_event_run(branch_root, summary.run_id)
        if proof.get("status") != "ok":
            proof = rs.verify_event_run(branch_root, summary.run_id, history_evidence=main_proof)
        observation = rs.outcome_observation(summary, branch_root, raw_metrics, proof)
        if keep is not None:
            keep["observation"] = observation      # 같은 실행의 읽기 · 쓰기 근거 — 표만으로는 「빠짐없이 관측됐다」를 말할 수 없다
        branch = rs.decision_fn("load_events")(branch_root)
        if keep is not None:
            keep["events"] = branch
        both = rs._pd().concat([events, branch], ignore_index=True)
        outcomes = rs.decision_fn("build_outcomes")(both, at, window_days=days, observation=observation)
        labels = outcomes["churn"].reindex(eligible).dropna()
        if len(labels) == 0:
            return {"status": "not_run", "value": None, "reason": "라벨이 있는 Eligible 고객이 없다", "outcomes": None}
        return {"status": "ok", "value": float(labels.mean()), "n": int(len(labels)), "reason": None, "outcomes": outcomes}
    except Exception as error:  # noqa: BLE001 — 이탈률을 못 내도 이익 비교는 남긴다
        return {"status": "not_run", "value": None, "reason": f"{type(error).__name__}: {error}", "outcomes": None}


def prediction_check(churn_p: Any, outcomes: Any, eligible: list[str]) -> dict[str, Any]:
    """무처치 분기(S0)에서 이탈 예측이 맞았는지 — 구별 점수(ROC-AUC)와 상위 10% 적중."""
    try:
        from sklearn.metrics import roc_auc_score

        y = outcomes["churn"].reindex(eligible).dropna()
        p = churn_p.reindex(y.index).astype(float)
        keep = p.notna()
        y, p = y[keep], p[keep]
        if len(y) < 50 or y.nunique() < 2:
            return {"status": "not_run", "reason": "표본이 적거나 한 가지 결과만 있다", "n": int(len(y))}
        top = p.sort_values(ascending=False).head(max(1, len(p) // 10)).index
        return {"status": "ok", "n": int(len(y)), "roc_auc": float(roc_auc_score(y, p)),
                "top10_hit_rate": float(y.reindex(top).mean()), "base_rate": float(y.mean()),
                "population": "Eligible 고객 · 무처치 분기(S0)의 창 안 구매 여부"}
    except Exception as error:  # noqa: BLE001
        return {"status": "not_run", "reason": f"{type(error).__name__}: {error}"}


def assignment_id(at: Any, assignments: Mapping[str, str]) -> str | None:
    """배정의 식별값 — **누구에게 · 무엇을 · 언제** 배정했나(#381 리뷰: 대상 수 · 처치별 수 · 비용 합이 같아도 고객이 바뀌었거나
    처치를 맞바꾼 배정은 다른 배정이다).

    측정 계층의 연결 키(`branch_key.assignment_key` — 배정 시각 epoch ms + 정렬한 (고객, 처치) 쌍의 digest 16자)를 그대로 쓴다.
    시뮬레이터가 `apply_treatment` 마다 남기는 파일 이름과 같은 규칙이라, 같은 값이면 같은 시각의 같은 배정이다. 빈 배정은 그 키가
    없으므로(시뮬레이터가 파일을 쓰지 않는다) ``"<배정 시각 ms>-empty"`` 로 적는다. 시각이나 고객 · 처치 형식이 맞지 않아 키를 내지
    못하면 ``None`` — 「대조할 근거가 없다」는 뜻이고, 그런 배정은 결정으로 적용하지 않는다.
    """
    try:
        if assignments:
            return branch_key.assignment_key(at, assignments)
        if not isinstance(at, datetime) or at.tzinfo is None or at.utcoffset() is None:
            return None
        moment = -((datetime(1970, 1, 1, tzinfo=timezone.utc) - at) // timedelta(milliseconds=1))   # `assignment_key` 와 같은 올림
        return None if moment < 0 else f"{moment}-empty"
    except (TypeError, ValueError):
        return None


def strategy_entry(strategy: str, assignments: Mapping[str, str], costs: Mapping[str, float], at: Any = None) -> dict[str, Any]:
    """전략 하나의 배정 요약. ``at`` (배정 시각)을 주면 배정의 식별값(`assignment_id`)도 싣는다."""
    counts = Counter(assignments.values())
    entry = {"id": strategy, "name": "사용자 규칙" if strategy == "RULE" else rs._strategy_name(strategy),
             "n_targeted": sum(n for arm, n in counts.items() if arm != "T0"),
             "treatment_mix": {arm: n for arm, n in sorted(counts.items()) if arm != "T0"},
             "planned_cost_krw": rs.assignment_planned_cost(counts, costs)}
    if at is not None:
        entry["assignment_id"] = assignment_id(at, assignments)
    return entry


HISTORY_CHUNK_DAYS = 7


def week_plan(days: int) -> list[int]:
    """``days`` 일을 끊는 구간들의 날 수 — 남는 날이 맨 앞, 그 뒤는 7일씩."""
    if type(days) is not int or days < 1:
        raise LabError("진행할 날 수는 1 이상의 정수다")
    head = days % HISTORY_CHUNK_DAYS
    return ([head] if head else []) + [HISTORY_CHUNK_DAYS] * (days // HISTORY_CHUNK_DAYS)


def advance_in_weeks(days: int, on_week: Any = None) -> Any:
    """``days`` 일을 주 단위로 끊어 진행하고, 끊을 때마다 그 구간에 기록된 이벤트 수를 알린다(세계를 만드는 동안의 진행 화면).

    공개 계약이 `advance(a)` 뒤 `advance(b)` 는 `advance(a+b)` 와 이벤트 단위로 같다고 보장한다(`docs/simulator_api.md`) —
    끊어도 세계는 같다. 7 로 나누어떨어지지 않으면 남는 날을 **맨 앞** 구간에 둔다(뒤 구간들이 결정 시점에서 주 단위로 끝나게).
    돌려주는 요약은 전체 창(`start` ~ `end`) · 건수의 합 · 마지막 실행 기록의 ID 다.
    """
    from types import SimpleNamespace

    first = last = None
    total = 0
    for n in week_plan(days):
        last = sim.advance(n)
        first = first or last
        total += last.event_count
        if on_week is not None:
            on_week({"start": iso(last.start), "end": iso(last.end), "days": n, "events": last.event_count})
    return SimpleNamespace(run_id=last.run_id, start=first.start, end=last.end, event_count=total)


# ── 명령 ───────────────────────────────────────────────────────────────────
def cmd_create(args: argparse.Namespace, outer: "Job | None" = None, on_phase: Any = None) -> str:
    """세계를 만든다. ``outer`` 는 자동 실험(`lab_auto`)이 넘기는 진행 기록이다 — 있으면 이 단계가 끝내지 않는다.
    ``on_phase`` 는 「만들기」 · 「과거 생활」 단계가 시작될 때 불린다(화면의 단계 판)."""
    if args.seed in RESERVED_SEEDS:
        raise LabError(f"seed {args.seed} 는 최종 평가 · 재평가에 쓴 세계다 — 실험실에서 다시 만들지 않는다(DR-226 HOLD-002)")
    if not (100 <= args.customers <= MAX_CUSTOMERS):
        raise LabError(f"고객 수는 100 ~ {MAX_CUSTOMERS:,} 명 사이로 고른다")
    if not (60 <= args.warmup_days <= 720):
        raise LabError("과거 기간은 60 ~ 720 일 사이로 고른다(예측 재료가 최근 90일 기록을 쓴다)")
    models = Path(args.models) if args.models else default_models()
    world_id = args.world or f"W-{datetime.now(KST):%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
    folder = world_dir(world_id)
    main_root = data_root() / world_id / "raw" / "main"
    job = outer or Job(world_id, "create", {"customers": args.customers, "seed": args.seed, "warmup_days": args.warmup_days})
    if (folder / "world.json").exists():   # 슬롯을 잡은 뒤에 본다 — 같은 ID 의 만들기 둘이 함께 통과하지 않게
        if outer is None:
            job.fail(LabError(f"이미 있는 세계다: {world_id}"))
        raise LabError(f"이미 있는 세계다: {world_id}")
    world: dict[str, Any] = {
        "lab": LAB, "world_id": world_id, "name": args.name or world_id, "created_at": now_iso(), "status": "running",
        "config": {"seed": args.seed, "num_customers": args.customers, "profile": PROFILE, "warmup_days": args.warmup_days},
        "timeline": {"start": None, "now": None}, "state": None,
        "models": {"path": str(models) if models else None},
        "provenance": rs.provenance(rs.repo_state()),
        "note": MEASURE_NOTE, "steps": [],
    }
    write_json(folder / "world.json", world)
    try:
        t0 = time.time()
        if on_phase is not None:
            on_phase("create", f"{args.customers:,}명")
        job.stage(f"고객 {args.customers:,}명 생성")
        sim.init(seed=args.seed, num_customers=args.customers, profile=PROFILE, output_root=main_root)
        if on_phase is not None:
            on_phase("history", f"{args.warmup_days}일")
        job.stage(f"과거 {args.warmup_days}일 시뮬레이션")
        weeks: list[dict[str, Any]] = []
        tally: dict[str, int] = {}
        types: dict[str, Any] = {"status": "ok", "reason": None}

        def count_types(week: Mapping[str, Any]) -> None:
            """그 구간에 기록된 이벤트를 종류별로 센다(의사결정 계층의 함수). 구간의 기록 건수와 다르면 그 뒤로는 싣지 않는다."""
            if types["status"] != "ok":
                return
            try:
                counted = importlib.import_module("src.decision.lab_series").add_recorded_counts(
                    tally, main_root, parse_stamp(week["start"]), parse_stamp(week["end"]))
                if counted != week["events"]:
                    raise ValueError(f"날짜 폴더에서 센 {counted:,}건이 그 구간의 기록 {week['events']:,}건과 다르다")
            except Exception as error:  # noqa: BLE001 — 종류별 건수를 못 내도 세계는 만든다
                types.update(status="not_run", reason=f"{type(error).__name__}: {error}")

        def recorded(week: dict[str, Any] | None = None) -> None:
            # 화면이 더하지 않도록(DG-3) 지금까지의 날 수 · 건수를 여기서 더해 적는다
            if week is not None:
                weeks.append(week)
                count_types(week)
            job.progress(history={"customers": args.customers, "days_total": args.warmup_days,
                                  "days_done": sum(w["days"] for w in weeks), "events": sum(w["events"] for w in weeks),
                                  "weeks_total": len(week_plan(args.warmup_days)), "weeks": list(weeks),
                                  "by_type": {**types, "counts": dict(sorted(tally.items())) if types["status"] == "ok" else None}})

        recorded()
        summary = advance_in_weeks(args.warmup_days, recorded)
        job.stage("기록 집계")
        metrics, _ = window_metrics(summary.start, summary.end)
        state_id = sim.save_state()
        if models is not None:
            loaded, manifest = rs.load_saved_models(models)
            world["models"].update(kinds=sorted(loaded), trained_run=(manifest.get("run") or {}).get("run_id"))
        world["timeline"] = {"start": iso(summary.start), "now": iso(summary.end)}
        world["state"] = {"state_id": state_id, "main_root": str(main_root), "main_run_id": summary.run_id}
        world["steps"].append({
            "index": 0, "kind": "create", "at": iso(summary.start), "end": iso(summary.end), "days": args.warmup_days,
            "customers": args.customers, "event_count": summary.event_count, "metrics": metrics, "weeks": weeks,
            "created_at": now_iso(), "seconds": round(time.time() - t0, 1),
        })
        world["status"] = "ready"
        write_json(folder / "world.json", world)
        if outer is None:
            job.finish("done")
    except Exception as error:
        world["status"] = "failed"
        world["error"] = f"{type(error).__name__}: {error}"
        write_json(folder / "world.json", world)
        if outer is None:
            job.finish("failed", world["error"])
        raise
    return world_id


def _decision_point(world: Mapping[str, Any], job: Job, conditions: Mapping[str, Any]) -> dict[str, Any]:
    """본선을 잇고, 지금 시점의 예측 · 비용 · 예산을 준비한다. `compare` 와 `advance --strategy` 가 같이 쓴다."""
    job.stage("세계 이어 붙이기")
    main_root, at = resume(world)
    start = parse_stamp(world["timeline"]["start"])
    job.stage("이벤트 읽기")
    events = rs.decision_fn("load_events")(main_root)
    job.stage("예측 — 이탈 · 쿠폰 효과 · 고객 가치")
    loaded, manifest = load_models(world)
    # 이 단계가 실제로 불러온 묶음의 출처 — 세계를 만들 때 적은 값이 아니라 지금 읽은 manifest 의 값이다(같은 경로에 다른 묶음이
    # 놓였을 수 있다).
    models = {"path": (world.get("models") or {}).get("path"), "kinds": sorted(loaded),
              "trained_run": (manifest.get("run") or {}).get("run_id")}
    _, history_raw = window_metrics(start, at)
    lstm = None
    if conditions.get("churn_model") == "lstm":
        job.stage("딥러닝(LSTM) — 이 세계의 과거로 학습")
        from types import SimpleNamespace

        main_run_id = world["state"]["main_run_id"]
        observation = rs.outcome_observation(SimpleNamespace(run_id=main_run_id, start=start, end=at), main_root,
                                             history_raw, rs.verify_event_run(main_root, main_run_id))
        lstm = {"seed": world["config"]["seed"], "observation": observation}
    scores, prediction, _ = predict(events, at, loaded, history_raw, conditions["arms"], lstm)
    basis, why = rs.load_cost_basis()
    costs, cost_source = rs.plan_costs(basis)
    if costs is None:
        raise LabError(f"처치 비용을 읽지 못했다: {why}")
    budget = dict(conditions["budget"])
    c_rule = None
    try:
        s1 = dict(rs.call_plan(rs.BASELINE_STRATEGY, scores, None, costs))
        c_rule = rs.assignment_planned_cost(Counter(s1.values()), costs)
    except rs.NotRun as reason:
        budget["c_rule_reason"] = str(reason)
    budget["c_rule_krw"] = c_rule
    budget["planning_krw"] = budget["krw"] if budget["mode"] == "explicit" else c_rule
    eligible = [cid for cid, flag in scores["eligible"].items() if flag] if "eligible" in scores else []
    return {"main_root": main_root, "at": at, "events": events, "history_raw": history_raw, "scores": scores, "prediction": prediction,
            "costs": costs, "cost_source": cost_source, "budget": budget, "eligible": eligible, "models": models}


def cmd_compare(args: argparse.Namespace) -> str:
    conditions = parse_conditions(args, single=False)
    if not (7 <= args.days <= MAX_STEP_DAYS):
        raise LabError(f"비교 기간은 7 ~ {MAX_STEP_DAYS} 일 사이로 고른다")
    job = Job(args.world, "compare", {**conditions, "days": args.days})
    t0 = time.time()
    attempt = new_attempt()
    branches: list[Path] = []
    saved = False
    try:
        # 세계의 상태는 접수 슬롯을 잡은 **뒤에** 읽는다 — 앞 명령이 방금 바꾼 기록을 놓치지 않는다.
        world = read_world(args.world)
        if world.get("status") != "ready":
            raise LabError(f"세계가 준비 상태가 아니다: {world.get('status')}")
        index = len(world["steps"])
        job.progress(kind="compare", step_index=index, attempt=attempt, strategies=list(conditions["strategies"]), done=[],
                     current=None, recorded=False)
        point = _decision_point(world, job, conditions)
        at, scores, costs, budget = point["at"], point["scores"], point["costs"], point["budget"]
        main_proof = rs.verify_event_run(point["main_root"], world["state"]["main_run_id"])
        snapshot = sim.snapshot()
        rows: list[dict[str, Any]] = []
        check: dict[str, Any] = {"status": "not_run", "reason": "무처치(S0)를 비교에 넣어야 예측을 실제와 견줄 수 있다"}
        for strategy in conditions["strategies"]:
            job.stage(f"{strategy} — 같은 시점에서 갈라 {args.days}일 진행")
            job.progress(current=strategy)
            entry: dict[str, Any] = {"id": strategy, "name": "사용자 규칙" if strategy == "RULE" else rs._strategy_name(strategy)}
            rows.append(entry)
            try:
                assignments = plan_for(strategy, scores, budget["planning_krw"], costs, conditions["rule"])
            except rs.NotRun as reason:
                entry.update(status="not_run", reason=str(reason))
                job.progress(done=[*job.body["progress"]["done"], strategy])
                continue
            entry.update(strategy_entry(strategy, assignments, costs))
            root = branch_root(world["world_id"], index, attempt, strategy)
            branches.append(root)
            sim.restore(snapshot, output_root=root)
            if assignments:
                sim.apply_treatment(assignments)
            summary = sim.advance(args.days)
            metrics, raw = window_metrics(at, summary.end)
            churn = churn_rate_in(point["events"], root, at, args.days, summary, raw, main_proof, point["eligible"])
            outcomes = churn.pop("outcomes")
            entry.update(status="ok", reason=None, end=iso(summary.end), event_count=summary.event_count,
                         metrics={k: metrics[k] for k in ("revenue", "contribution_profit", "marketing_cost")},
                         churn_rate=churn)
            if strategy == "S0" and outcomes is not None and "churn_p" in scores:
                check = prediction_check(scores["churn_p"], outcomes, point["eligible"])
            job.progress(done=[*job.body["progress"]["done"], strategy])
        job.progress(current=None)
        sim.discard_snapshot(snapshot)

        done = [r for r in rows if r.get("status") == "ok"]
        baseline = next((r["id"] for r in done if r["id"] == rs.BASELINE_STRATEGY), done[0]["id"] if done else None)
        base_profit = ok_value(next((r["metrics"]["contribution_profit"] for r in done if r["id"] == baseline), None))
        for row in rows:
            profit = ok_value((row.get("metrics") or {}).get("contribution_profit"))
            if profit is None or base_profit is None:
                row["incremental_profit"] = {"status": "not_run", "value": None,
                                             "reason": row.get("reason") or "이익을 재지 못했다"}
            else:
                row["incremental_profit"] = {"status": "ok", "value": profit - base_profit, "reason": None}
        world["steps"].append({
            "index": index, "kind": "compare", "at": iso(at), "end": iso(at + timedelta(days=args.days)), "days": args.days,
            "note": args.note or None, "conditions": {**conditions, "budget": budget, "costs": costs,
                                                      "cost_source": point["cost_source"]},
            "prediction": point["prediction"], "prediction_check": check, "baseline": baseline, "strategies": rows,
            "attempt": attempt, "models": point["models"],
            "world_advanced": False, "measure": MEASURE_NOTE, "created_at": now_iso(), "seconds": round(time.time() - t0, 1),
        })
        write_json(world_dir(args.world) / "world.json", world)
        saved = True
        job.progress(recorded=True)
        job.finish("done")
    except Exception as error:
        if saved:
            # 단계는 이미 세계 기록에 있다 — 그 뒤(진행 기록 쓰기)에서 난 오류로 분기 폴더를 지우지 않는다(PR #380 리뷰 2차 P2).
            # 단계 · 분기 · 진행 기록이 같은 말을 하도록 진행 기록만 다시 닫아 본다. 그것도 안 되면 사유를 표준 오류에 남긴다.
            try:
                job.progress(recorded=True)
                job.finish("done")
            except Exception:  # noqa: BLE001
                traceback.print_exc()
                print(f"비교 단계는 저장됐지만 진행 기록을 닫지 못했다: {failure_reason(error)}", file=sys.stderr)
            return args.world
        # 비교는 전략이 전부 끝나야 단계로 남는다 — 이번 시도는 기록에 없다. 만든 분기 폴더를 지워 같은 조건으로 다시 실행할 수 있게 한다.
        try:
            job.progress(recorded=False, cleanup=remove_branches(args.world, branches))
        finally:
            job.fail(error)
        raise
    return args.world


def cmd_advance(args: argparse.Namespace, outer: Job | None = None, before_apply: Any = None, before_save: Any = None) -> str:
    """본선의 시간을 보낸다. ``outer`` 는 일정 실행(`schedule`)이 넘기는 진행 기록이다 — 있으면 이 단계가 끝내지 않는다.

    ``before_apply(applied, point)`` 는 배정을 만든 뒤 · 본선에 적용하기 **전** 에 불린다 — 여기서 예외를 올리면 아무것도
    적용되지 않는다(자동 실험의 결정이 그 실험과 같은 조건인지 확인하는 자리). ``before_save(world, step)`` 는 새 단계를
    세계 기록에 붙인 뒤 · 쓰기 **전** 에 불린다 — 단계와 함께 한 번에 저장할 것(결정의 출처 · 장부)을 여기서 붙인다.
    """
    if not (1 <= args.days <= MAX_STEP_DAYS):
        raise LabError(f"진행 기간은 1 ~ {MAX_STEP_DAYS} 일 사이로 고른다")
    conditions = parse_conditions(args, single=True) if args.strategy else None
    job = outer or Job(args.world, "advance", {"days": args.days, "strategy": args.strategy})
    t0 = time.time()
    saved = False
    marked = False

    def about_to_change() -> None:
        """본선을 바꾸는 호출 바로 앞에서 부른다 — 보류 기록을 먼저 남기고(못 남기면 여기서 멈춘다) 진행 기록에 적는다."""
        nonlocal marked
        if not marked:
            mark_changing(args.world, job)
            marked = True
        job.progress(main_line="changing")     # 여기부터 본선이 바뀐다 — 뒤에서 멈추면 「세계가 그대로」라고 말할 수 없다

    try:
        world = read_world(args.world)   # 접수 슬롯을 잡은 뒤의 최신 기록
        if world.get("status") != "ready":
            raise LabError(f"세계가 준비 상태가 아니다: {world.get('status')}")
        guard_main_line(args.world, world, job)      # 세계 기록과 본선이 어긋났거나 보류 중이면 여기서 멈춘다 — 아무것도 바꾸기 전이다
        applied: dict[str, Any] = {"id": None, "name": "처치 없이 진행"}
        prediction = None
        if conditions is not None:
            point = _decision_point(world, job, conditions)
            at, strategy = point["at"], conditions["strategies"][0]
            try:
                assignments = plan_for(strategy, point["scores"], point["budget"]["planning_krw"], point["costs"],
                                       conditions["rule"])
            except rs.NotRun as reason:
                raise LabError(f"{strategy} 배정을 만들지 못했다 — {reason}") from reason
            applied = {**strategy_entry(strategy, assignments, point["costs"], at),
                       "conditions": {**conditions, "budget": point["budget"]}, "models": point["models"],
                       "costs": point["costs"], "cost_source": point["cost_source"]}
            prediction = point["prediction"]
            if before_apply is not None:
                before_apply(applied, point)
            if assignments:
                job.stage(f"{strategy} 적용 — {len(assignments):,}명")
                about_to_change()
                sim.apply_treatment(assignments)
        else:
            job.stage("세계 이어 붙이기")
            _, at = resume(world)
        job.stage(f"{args.days}일 진행")
        about_to_change()
        summary = sim.advance(args.days)
        metrics, _ = window_metrics(at, summary.end)
        state_id = sim.save_state()
        world["timeline"]["now"] = iso(summary.end)
        world["state"].update(state_id=state_id, main_run_id=summary.run_id)
        step = {
            "index": len(world["steps"]), "kind": "advance", "at": iso(at), "end": iso(summary.end), "days": args.days,
            "note": args.note or None, "applied": applied, "prediction": prediction, "event_count": summary.event_count,
            "metrics": metrics, "world_advanced": True, "measure": MEASURE_NOTE, "created_at": now_iso(),
            "seconds": round(time.time() - t0, 1),
        }
        world["steps"].append(step)
        if before_save is not None:
            before_save(world, step)          # 단계와 같은 쓰기에 실려야 하는 것 — 따로 쓰면 한쪽만 남을 수 있다
        write_json(world_dir(args.world) / "world.json", world)
        saved = True
        settle_saved(args.world, job)               # 세계 기록이 저장됐다 — 시작 전에 남긴 「바꾸는 중」 기록을 지운다
        if outer is None:
            job.finish("done")
    except Exception as error:
        if not saved:
            hold_if_unsettled(args.world, job)      # 본선을 바꾸기 시작했는데 기록을 저장하지 못했으면 — 본선을 맞대 보고 보류를 정리한다
        job.fail(error)
        raise
    return args.world


def cmd_check(args: argparse.Namespace) -> str:
    """본선 확인 — 세계 기록이 가리키는 본선과 본선 루트의 실제 계보를 맞댄다(읽기만 한다).

    같으면 보류를 풀고 끝난다. 본선이 앞서 있거나 어긋났으면 보류를 걸거나 유지하고 **거절** 로 끝난다(사유가 진행 기록과 보류
    기록에 남는다). 화면의 「본선 상태 확인」 버튼과 명령줄이 같은 이 명령을 부른다.
    """
    job = Job(args.world, "check", {})
    try:
        world = read_world(args.world)
        job.progress(kind="check", main_line_check=guard_main_line(args.world, world, job, explicit=True))
        job.finish("done")
    except Exception as error:
        job.fail(error)
        raise
    return args.world


def parse_schedule(text: str) -> list[tuple[int, str | None]]:
    """``"30:,60:S1,60:S5"`` → ``[(30, None), (60, "S1"), (60, "S5")]``. 전략 자리가 비었거나 ``none`` 이면 처치 없이 진행."""
    items: list[tuple[int, str | None]] = []
    for part in (piece.strip() for piece in (text or "").split(",")):
        if not part:
            continue
        days, _, strategy = part.partition(":")
        strategy = strategy.strip()
        if not days.strip().isdigit():
            raise LabError(f"일정의 기간은 숫자(일)로 적는다: {part!r}")
        if strategy.lower() in ("", "none"):
            strategy = None
        elif strategy not in STRATEGY_IDS or strategy == "S0":
            raise LabError(f"일정에 쓸 수 없는 전략: {strategy!r} (처치 없이 진행은 전략을 비운다)")
        n = int(days)
        if not (1 <= n <= MAX_STEP_DAYS):
            raise LabError(f"일정의 한 구간은 1 ~ {MAX_STEP_DAYS} 일 사이로 고른다: {part!r}")
        items.append((n, strategy))
    if not items:
        raise LabError("일정이 비어 있다")
    if len(items) > MAX_SCHEDULE_STEPS:
        raise LabError(f"일정은 한 번에 {MAX_SCHEDULE_STEPS} 구간까지 넣는다")
    return items


def cmd_schedule(args: argparse.Namespace) -> str:
    """구간을 차례로 진행한다 — 「한 달은 그대로, 다음 두 달은 S1, 그다음 두 달은 S5」 같은 운영 일정.

    구간마다 그 시점의 예측으로 대상을 다시 정한다(`advance` 를 차례로 부른 것과 같다). 구간 하나가 실패하면 거기서 멈추고,
    그 앞 구간까지의 기록은 남는다.
    """
    items = parse_schedule(args.steps)
    if any(strategy == "RULE" for _, strategy in items):
        parse_conditions(argparse.Namespace(**{**vars(args), "strategy": "RULE"}), single=True)  # 규칙 값을 먼저 검사한다
    job = Job(args.world, "schedule", {"steps": [{"days": d, "strategy": s} for d, s in items]})
    try:
        world = read_world(args.world)   # 접수 슬롯을 잡은 뒤의 최신 기록
        if world.get("status") != "ready":
            raise LabError(f"세계가 준비 상태가 아니다: {world.get('status')}")
        guard_main_line(args.world, world, job)      # 보류 중이거나 본선이 어긋난 세계는 첫 구간을 시작하기 전에 거절한다
    except Exception as error:
        job.fail(error)
        raise
    job.progress(kind="schedule", total=len(items), completed=0, completed_until=world["timeline"].get("now"),
                 steps_recorded=[], current=None)
    for number, (days, strategy) in enumerate(items, start=1):
        job.stage(f"일정 {number}/{len(items)} — {days}일 · {strategy or '처치 없이'}")
        # 이 구간이 실패하면 `cmd_advance` 가 이 기록을 failed 로 닫는다 — 그때 「몇 구간까지 남았고 어디서 멈췄나」가 여기 있다.
        job.progress(current={"number": number, "days": days, "strategy": strategy})
        note = f"일정 {number}/{len(items)}" + (f" · {args.note}" if args.note else "")
        cmd_advance(argparse.Namespace(**{**vars(args), "days": days, "strategy": strategy, "note": note}), outer=job)
        after = read_world(args.world)
        job.progress(completed=number, completed_until=after["timeline"].get("now"),
                     steps_recorded=[*job.body["progress"]["steps_recorded"], len(after["steps"]) - 1], current=None)
    job.finish("done")
    return args.world


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m src.orchestration.lab", description="실험실 엔진 — 탐색 실행")
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create", help="세계를 만들고 과거 기간을 시뮬레이션한다")
    create.add_argument("--customers", type=int, required=True)
    create.add_argument("--seed", type=int, required=True)
    create.add_argument("--warmup-days", type=int, default=rs.EXPERIMENT.run.warmup_days)
    create.add_argument("--name")
    create.add_argument("--world", help="세계 ID(기본: 자동)")
    create.add_argument("--models", help="저장 모델 폴더(models/<run_id>). 기본: AIROI_LAB_MODELS")

    def conditions(p: argparse.ArgumentParser) -> None:
        p.add_argument("--budget-krw", type=int, help="S2~S6 · RULE 의 예산(원). 없으면 C_rule(S1 계획 비용)")
        p.add_argument("--arms", help="AI 전략이 고를 수 있는 처치(기본 T1,T2,T3,T4)")
        p.add_argument("--rule-min-days", type=int, default=28)
        p.add_argument("--rule-max-days", type=int, default=90)
        p.add_argument("--rule-min-orders", type=int, default=2)
        p.add_argument("--rule-action", default="T3")
        p.add_argument("--churn-model", default="hist_gb", help="이탈 예측 모델 — hist_gb(저장 모델) · lstm(이 세계의 과거로 학습)")
        p.add_argument("--note")

    compare = sub.add_parser("compare", help="지금 시점에서 전략들을 갈라 견준다(본선은 그대로)")
    compare.add_argument("--world", required=True)
    compare.add_argument("--strategies", required=True, help="쉼표로 구분 — 예: S0,S1,S5,RULE")
    compare.add_argument("--days", type=int, default=rs.LABEL_WINDOW_DAYS)
    conditions(compare)

    advance = sub.add_parser("advance", help="본선의 시간을 보낸다(전략을 주면 적용한 뒤에)")
    advance.add_argument("--world", required=True)
    advance.add_argument("--days", type=int, required=True)
    advance.add_argument("--strategy")
    advance.add_argument("--strategies", default=None, help=argparse.SUPPRESS)
    conditions(advance)

    schedule = sub.add_parser("schedule", help="구간을 차례로 진행한다 — 예: 30:,60:S1,60:S5")
    schedule.add_argument("--world", required=True)
    schedule.add_argument("--steps", required=True, help="일수:전략 을 쉼표로 — 전략을 비우면 처치 없이")
    schedule.add_argument("--strategies", default=None, help=argparse.SUPPRESS)
    schedule.add_argument("--strategy", default=None, help=argparse.SUPPRESS)
    conditions(schedule)
    # 자동 실험(`lab_auto`) — 사람이 실험을 짜지 않는다. 표준 묶음을 한 번에 돌리고 권고를 낸다.
    auto = sub.add_parser("auto", help="세계를 만들고(없으면) 표준 묶음을 한 번에 돈다 — 일곱 전략 + 예산 50 · 200%")
    auto.add_argument("--world", required=True)
    auto.add_argument("--customers", type=int, default=2000)
    auto.add_argument("--seed", type=int, default=7)
    auto.add_argument("--warmup-days", type=int, default=rs.EXPERIMENT.run.warmup_days)
    auto.add_argument("--name")
    auto.add_argument("--models", help="저장 모델 폴더(models/<run_id>). 기본: AIROI_LAB_MODELS")
    auto.add_argument("--days", type=int, default=rs.LABEL_WINDOW_DAYS)

    explore = sub.add_parser("explore", help="지금 시점에서 표준 묶음을 돌고 판정을 낸다(본선은 그대로)")
    explore.add_argument("--world", required=True)
    explore.add_argument("--days", type=int, default=rs.LABEL_WINDOW_DAYS)

    check = sub.add_parser("check", help="본선 확인 — 세계 기록과 본선의 실행 기록을 맞대고, 같으면 보류를 푼다")
    check.add_argument("--world", required=True)

    cycle = sub.add_parser("cycle", help="결정한 전략을 적용해 진행한 뒤 다시 표준 묶음을 돈다")
    cycle.add_argument("--world", required=True)
    cycle.add_argument("--from-step", type=int, required=True, help="결정의 근거가 된 자동 실험 단계 번호")
    cycle.add_argument("--strategy", help="적용할 전략(S1 ~ S6). 비우거나 S0 이면 처치 없이 진행")
    cycle.add_argument("--days", type=int, default=None,
                       help="적지 않는다 — 기간은 그 자동 실험의 기록에서 온다. 적으면 그 기간과 같은지만 확인한다")
    return parser


def _auto(name: str) -> Any:
    """자동 실험 명령은 `lab_auto` 에 있다 — 그 모듈이 이 모듈을 불러 쓰므로 여기서는 늦게 불러온다."""
    def run(args: argparse.Namespace) -> str:
        from src.orchestration import lab_auto

        return getattr(lab_auto, name)(args)
    return run


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        world_id = {"create": cmd_create, "compare": cmd_compare, "advance": cmd_advance, "check": cmd_check,
                    "schedule": cmd_schedule, "auto": _auto("cmd_auto"), "explore": _auto("cmd_explore"),
                    "cycle": _auto("cmd_cycle")}[args.command](args)
    except LabError as error:
        print(f"실행하지 않았다: {error}", file=sys.stderr)
        return 2
    except Exception:  # noqa: BLE001 — 사유는 job.json 에 남겼다
        traceback.print_exc()
        return 1
    print(json.dumps({"world_id": world_id, "record": str(world_dir(world_id) / "world.json")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
