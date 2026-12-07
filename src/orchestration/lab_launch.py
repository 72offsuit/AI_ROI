"""실험실 엔진의 접수 창구 — 화면이 띄우는 진입점 (#378 · PR #380 리뷰 P2).

    python -m src.orchestration.lab_launch create --world <ID> --customers 2000 --seed 7 …
    python -m src.orchestration.lab_launch compare --world <ID> --strategies S0,S1,S5 …

인자는 엔진(`python -m src.orchestration.lab …`)과 같다. 다른 것은 순서다.

엔진은 pandas · 모델 묶음을 불러오느라 첫 기록(`job.json`)을 쓰기까지 몇 초가 걸린다. 그 사이에 죽으면(초기화 오류 · 잘못된 파이썬
환경) 화면에는 아무 기록도 남지 않았다 — 요청은 「시작됨」으로 돌아갔는데 세계 화면은 「기록 없음」이었다. 그래서 여기서는

  1. **표준 라이브러리만으로** 접수 기록을 먼저 쓴다 — ``status: "starting"``.
  2. 엔진을 자식 프로세스로 띄우고 끝날 때까지 지켜본다.
  3. 엔진이 끝 상태(``done`` · ``failed`` · ``refused``)를 남기지 않고 끝났으면 그 사실과 마지막 출력을 기록에 적는다.
     엔진이 거절하고 끝났으면(종료 코드 2) ``refused`` 와 거절 문장을 적는다.

한 세계에는 한 번에 한 명령만 접수한다. 접수 슬롯은 잠금 파일(``job.lock``)이고, 접수 기록 · 엔진 · 종료가 같은
명령 식별자(``job_id``)를 확인한다 — 다음 명령의 기록을 앞 명령의 창구가 닫는 일이 없다. 슬롯은 엔진이 끝나고 기록을 닫은 뒤에 놓는다.
슬롯을 잡고 · 죽은 명령의 슬롯을 회수하고 · 놓는 판단은 모두 **하나의 보호 구간**(`SlotGuard` — 세계 폴더의 고정 파일에 건 `flock`)
안에서 한다. 살아 있는 잠금이 자리를 비우는 순간이 없다(PR #380 리뷰 3차 P2).
슬롯에는 창구의 PID 와 함께 **엔진의 PID** 를 잇는다(`hand_over`) — 창구가 엔진을 띄운 직후에, 그리고 엔진이 접수를 이어받을 때
같은 보호 구간 안에서 슬롯이 아직 이 명령의 것인지 확인하면서. 창구가 먼저 죽어도 살아 있는 엔진의 슬롯은 회수되지 않고, 그 사이
슬롯이 다른 명령에 넘어갔으면 뒤늦은 엔진은 아무것도 쓰지 않고 거절한다. 창구는 띄운 엔진이 **실제로 끝난 것을 확인한 뒤에만**
슬롯을 놓는다(4차 P2).
보호 잠금을 얻다가 **오류가 나면**(`EIO` · `ENOLCK` 처럼 잠금이 되는 환경에서도 나는 것) 기다리며 다시 시도하고, 끝내 못 얻으면
접수도 인계도 **쓰기 전에 거절**한다. 「이 환경에는 파일 잠금이 없다」로 보는 것은 운영체제가 미지원이라고 답했고 **이 세계에서
아무도 보호 잠금을 쥔 적이 없을 때**뿐이다 — 잠금이 동작한 적 있는 세계에서는 미지원 답을 받아도 보호 없이 가지 않는다(5차 P2).

새 접수는 진행 기록(`job.json`)을 바꾼다. 앞 명령이 「본선을 바꾸기 시작했는데 세계 기록에 저장됐는지 모른다」로 끝났고 그 사실이
진행 기록에만 남아 있으면, 바꾸기 **전에** 보류 기록(`hold.json`)으로 옮긴다(`keep_unsettled`). 옮기지 못하면 접수하지 않는다 —
그 기록이 같은 결정의 재접수를 막는 유일한 근거이기 때문이다(#381 4차 리뷰 P2).

이 모듈은 무거운 것을 import 하지 않는다(시뮬레이터 · pandas · 실행 루프 어느 것도). 엔진의 규칙을 다시 판정하지도 않는다 —
허용 값은 엔진이 정하고, 여기서는 「이미 돌고 있는 명령이 있는가」와 「덮으면 사라지는 근거가 있는가」만 본다(남의 진행 기록을
덮어쓰지 않으려고).
"""

from __future__ import annotations

import errno
import json
import os
import secrets
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

try:  # 표준 라이브러리지만 POSIX 전용이다 — 없으면 보호 구간 없이, 빈자리만 잡는 안전한 경로로 떨어진다(`acquire_slot`)
    import fcntl
except ImportError:  # pragma: no cover — Windows
    fcntl = None  # type: ignore[assignment]

LAB = "lab-v0"
REPO_ROOT = Path(__file__).resolve().parents[2]
KST = timezone(timedelta(hours=9))
WORLD_ID_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-")
#: 아직 끝나지 않은 진행 기록의 상태.
ACTIVE = ("starting", "running")
#: 엔진이 스스로 남기는 끝 상태.
TERMINAL = ("done", "failed", "refused")
#: 엔진(자식)이 자기 창구를 알아보는 환경 변수 — 창구가 쓴 접수 기록을 「다른 명령」으로 보지 않게 한다.
LAUNCH_PID_ENV = "AIROI_LAB_LAUNCH_PID"
#: 명령 하나의 식별자. 화면이 정해 넘기면 그 값을 쓰고(화면은 이 값이 든 접수 기록이 보일 때 「접수됨」으로 답한다), 없으면 만든다.
#: 접수 · 엔진 인수 · 종료가 모두 이 값으로 「자기 명령의 기록」인지 확인한다.
JOB_ID_ENV = "AIROI_LAB_JOB_ID"
LOCK_NAME = "job.lock"
#: 접수 판단의 보호 구간을 거는 고정 파일. 지우지 않는다 — 다른 프로세스가 열어 둔 채로 지우면 서로 다른 파일에 잠금을 걸게 된다.
GUARD_NAME = ".job.guard"
#: 보호 구간을 기다리는 시간. 구간은 파일 몇 개를 읽고 쓰는 동안만 잡히므로 길 필요가 없다.
GUARD_WAIT_S = 5.0
GUARD_POLL_S = 0.02
#: 「이 파일시스템에는 파일 잠금이 없다」는 뜻의 오류 번호. 호출 한 번의 사정이 아니라 환경의 성질을 말하는 것만 든다 —
#: `EIO` · `ENOLCK` · `EINTR` 같은 것은 잠금이 되는 환경에서도 나므로 여기에 넣지 않는다(다시 시도하고, 안 되면 거절한다).
NO_LOCKS_ERRNO = frozenset(code for code in (getattr(errno, name, None) for name in ("ENOTSUP", "EOPNOTSUPP", "ENOSYS"))
                           if code is not None)
#: 보호 잠금을 실제로 쥔 프로세스가 잠금 파일에 한 번 남기는 표식. 이 표식이 있는 세계에서 「잠금이 없다」는 답을 받은 참여자는
#: 보호 없이 가지 않는다 — 다른 참여자는 잠금을 쥐고 죽은 슬롯을 회수할 수 있기 때문이다.
GUARD_MARK = b"flock\n"
REFUSED_EXIT = 2
STDERR_TAIL_CHARS = 2000
#: 보류 기록 — 엔진(`lab`)이 쓰고 풀고, 화면이 읽는다. 이름과 문장은 엔진과 창구가 같은 것을 쓰도록 여기에 둔다.
HOLD_NAME = "hold.json"
HOLD_RELEASE = "본선의 마지막 실행 기록이 세계 기록의 것과 같다고 확인되면 풀린다 — 「본선 확인」(check)이나 본선을 바꾸는 다음 명령이 확인한다"
MAIN_LINE_UNSAVED = "본선에 적용 · 진행을 시작한 뒤 세계 기록을 저장하기 전에 멈췄다"
#: 닫는 기록의 ``apply_state.state`` 가운데 「적용이 어떻게 됐는지 안다」는 값.
SETTLED_APPLY_STATES = ("applied", "not_applied")


def results_root() -> Path:
    """실험실 기록 폴더 — 엔진(`lab.results_root`)이 이 함수를 그대로 쓴다(정의가 두 벌이 되지 않게)."""
    return Path(os.environ.get("AIROI_LAB_RESULTS") or REPO_ROOT / "results" / "lab")


def valid_world_id(world_id: Any) -> bool:
    return isinstance(world_id, str) and 0 < len(world_id) <= 64 and all(ch in WORLD_ID_CHARS for ch in world_id)


def job_path(world_id: str) -> Path:
    return results_root() / world_id / "job.json"


def now_iso() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def pid_alive(pid: Any) -> bool:
    try:
        os.kill(int(pid), 0)
    except (OSError, TypeError, ValueError):
        return False
    return True


def read_job(path: Path) -> dict[str, Any] | None:
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None
    return body if isinstance(body, dict) else None


def write_job(path: Path, body: Mapping[str, Any]) -> None:
    """같은 폴더의 임시 파일에 쓰고 바꿔치기한다 — 화면이 반쯤 쓴 파일을 읽지 않게."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(dict(body), ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def new_job_id() -> str:
    return secrets.token_hex(8)


def valid_job_id(value: Any) -> bool:
    return isinstance(value, str) and 8 <= len(value) <= 64 and all(ch in WORLD_ID_CHARS for ch in value)


def lock_path(world_id: str) -> Path:
    return results_root() / world_id / LOCK_NAME


def guard_path(world_id: str) -> Path:
    return results_root() / world_id / GUARD_NAME


#: 시험이 판단 구간의 단계 사이에 끼어들 때 쓰는 자리 — 기본은 아무것도 하지 않는다.
_STEP: Any = None


def _step(name: str) -> None:
    if _STEP is not None:
        _STEP(name)


class SlotGuard:
    """세계 하나의 접수 판단 구간(잠금 읽기 → 소유자 생사 판정 → 만들기 · 바꾸기 · 지우기)을 한 번에 한 프로세스만 지나게 한다.

    세계 폴더의 고정 파일(``.job.guard``)에 `flock` 을 건다. 커널이 쥐는 잠금이라 쥔 프로세스가 죽으면 저절로 풀린다 — 이 보호
    잠금 자체는 썩지 않아서 「죽은 보호 잠금의 회수」라는 문제가 다시 생기지 않는다.

    ``state``
      - ``"held"``         잡았다. 이 안에서만 죽은 명령의 슬롯을 바꾼다. 처음 잡은 프로세스가 잠금 파일에 표식(`GUARD_MARK`)을 남긴다.
      - ``"busy"``         `GUARD_WAIT_S` 를 기다려도 못 잡았다(다른 프로세스가 쥐고 있다). 접수 · 인계는 거절한다.
      - ``"failed"``       잠금 파일을 열거나 잠그다가 오류가 났고, `GUARD_WAIT_S` 동안 다시 시도해도 못 잡았다. 사유는 ``error``.
                           잠금이 되는 환경에서 이번 호출만 못 얻은 것일 수 있으므로 접수 · 인계는 **쓰기 전에 거절**한다.
      - ``"unsupported"``  이 환경에는 파일 잠금이 없다 — `fcntl` 이 없거나, 운영체제가 미지원(`NO_LOCKS_ERRNO`)이라고 답했고,
                           **이 세계에서 아무도 보호 잠금을 쥔 적이 없다**(표식 없음). 이때만 「걸린 슬롯을 아무도 회수하지 않는다」는
                           전제가 모든 참여자에게 성립한다. 표식이 있는데 미지원 답을 받았으면 ``failed`` 다.

    ``make=False`` 면 세계 폴더가 없을 때 만들지 않는다(놓기 · 닫기는 없는 세계에 흔적을 남기지 않는다).
    """

    def __init__(self, world_id: str, make: bool = True) -> None:
        self.path = guard_path(world_id)
        self.make = make
        self.state = "failed"
        self.error: str | None = "보호 잠금을 아직 시도하지 않았다"
        self._fd: int | None = None

    def __enter__(self) -> "SlotGuard":
        if fcntl is None:
            return self._without_locks()
        deadline = time.monotonic() + GUARD_WAIT_S
        fd: int | None = None
        while True:
            try:
                if fd is None:
                    if self.make:
                        self.path.parent.mkdir(parents=True, exist_ok=True)
                    fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                verdict, self.error = "busy", None
            except FileNotFoundError as error:   # (make=False) 세계 폴더가 없다 — 기다려도 생기지 않는다
                self.state, self.error = "failed", _why(error)
                return self
            except OSError as error:
                if fd is not None and error.errno in NO_LOCKS_ERRNO:   # 잠그기가 「미지원」이라고 답했다
                    os.close(fd)
                    return self._without_locks()
                verdict, self.error = "failed", _why(error)            # 그 밖의 오류 — 다시 시도한다
            else:
                self._fd, self.state, self.error = fd, "held", None
                self._mark(fd)
                return self
            if time.monotonic() >= deadline:
                if fd is not None:
                    os.close(fd)
                self.state = verdict
                return self
            time.sleep(GUARD_POLL_S)

    def _without_locks(self) -> "SlotGuard":
        """「파일 잠금이 없다」는 답을 받았다. 그 답이 이 세계의 모든 참여자에게 성립할 때만 ``unsupported`` 로 둔다."""
        try:
            marked = self.path.stat().st_size > 0
        except FileNotFoundError:
            marked = False
        except OSError as error:
            self.state, self.error = "failed", f"보호 잠금 파일을 확인하지 못했다 — {_why(error)}"
            return self
        if marked:
            self.state = "failed"
            self.error = "이 세계에서 파일 잠금이 동작한 적이 있는데 지금은 잠금이 없다는 답을 받았다"
        else:
            self.state, self.error = "unsupported", None
        return self

    @staticmethod
    def _mark(fd: int) -> None:
        """보호 잠금을 실제로 쥔 적이 있다는 표식을 한 번 남긴다. 남기지 못해도 잠금은 쥐고 있으므로 그대로 간다."""
        try:
            if os.fstat(fd).st_size == 0:
                os.write(fd, GUARD_MARK)
        except OSError:
            pass

    def __exit__(self, *exc: Any) -> None:
        if self._fd is not None:
            try:
                fcntl.flock(self._fd, fcntl.LOCK_UN)
            finally:
                os.close(self._fd)
                self._fd = None


def _why(error: OSError) -> str:
    name = errno.errorcode.get(error.errno, "") if error.errno is not None else ""
    return f"{name or type(error).__name__}: {error.strerror or error}"


def _create(tmp: Path, path: Path) -> bool:
    """빈자리일 때만 잠금을 건다(원자적). 이미 있으면 False."""
    try:
        os.link(tmp, path)   # 내용을 다 쓴 파일을 건다 — 읽는 쪽이 반쯤 쓴 잠금을 보지 않는다
        return True
    except FileExistsError:
        return False
    except OSError:
        # 하드 링크를 걸 수 없는 파일시스템 — 「없을 때만 만들기」(O_EXCL)로 건다. 내용은 만든 뒤에 쓰므로 그 사이의 잠금은
        # 읽히지 않는데, 읽히지 않는 잠금을 회수하는 것은 보호 구간을 쥔 쪽뿐이고 이 줄도 그 구간 안이거나(held) 회수가 아예
        # 없는 환경(unsupported)이라 빈 잠금이 남의 손에 넘어가지 않는다(busy · failed 는 여기까지 오지 않고 거절된다).
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            return False
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(tmp.read_text(encoding="utf-8"))
        return True


def _held_by(world_id: str, holder: Mapping[str, Any] | None) -> str | None:
    """지금 걸린 잠금이 살아 있는 명령의 것이면 그 사유, 죽은 명령이 남긴 것이면 None."""
    if holder is not None and pid_alive(holder.get("pid")):
        return f"이 세계에서 다른 명령이 돌고 있다({holder.get('command')} · pid {holder.get('pid')})"
    # 창구는 죽었어도 그 창구가 띄운 엔진이 아직 세계를 쓰고 있을 수 있다. 회수하면 그 엔진을 멈출 방법이 없어 두 명령이 같은
    # 세계를 쓴다. 슬롯에 이어진 엔진 PID(`hand_over`)가 살아 있으면 회수하지 않는다 — 접수 기록의 PID 는 엔진이 이어받기
    # 전까지 창구의 것이라, 그것만 보면 「창구는 죽고 엔진은 아직 불러오는 중」인 슬롯을 내주게 된다(리뷰 4차의 반례).
    if holder is not None and pid_alive(holder.get("engine_pid")):
        return f"이 세계의 창구는 끝났지만 그 명령의 엔진이 아직 돌고 있다({holder.get('command')} · pid {holder.get('engine_pid')})"
    # 엔진 PID 가 슬롯에 없는 기록(이 규칙 전에 띄운 명령)은 같은 명령의 진행 기록으로 본다.
    record = read_job(job_path(world_id))
    if (holder is not None and record is not None and valid_job_id(holder.get("job_id"))
            and record.get("job_id") == holder.get("job_id") and record.get("status") in ACTIVE and pid_alive(record.get("pid"))):
        return f"이 세계의 창구는 끝났지만 그 명령의 엔진이 아직 돌고 있다({record.get('command')} · pid {record.get('pid')})"
    return None


def acquire_slot(world_id: str, job_id: str, command: str) -> str | None:
    """이 세계의 접수 슬롯을 잡는다. 잡았으면 None, 못 잡았으면 거절 사유(PR #380 리뷰 2차 · 3차 P2).

    한 세계에는 한 번에 한 명령이다. 판단(지금 잠금을 읽기 → 그 소유자가 살아 있는지 → 만들기/바꾸기)은 전부 보호 구간
    (`SlotGuard`) 안에서 한다 — 접수와 죽은 슬롯의 회수가 같은 배타성 규칙을 따른다.

      - 빈자리         내용을 다 쓴 임시 파일을 하드 링크로 건다(이미 있으면 실패 — 원자적).
      - 살아 있는 소유자  거절한다. 창구가 죽었어도 그 명령의 엔진이 살아 있으면 마찬가지다(`_held_by`).
      - 죽은 소유자     `os.replace` 로 **자리를 비우지 않고** 바꾼다. 전에는 잠금을 옆으로 옮긴 뒤 처음 읽은 것과 견줬는데,
                       읽기와 옮기기 사이에 새 명령이 소유자가 되면 살아 있는 잠금이 잠시 사라졌고 그 빈자리를 또 다른 요청이
                       잡을 수 있었다(리뷰의 반례). 이제는 읽기와 바꾸기 사이에 아무도 끼어들지 못한다.

    보호 구간을 쓸 수 없는 환경(``unsupported`` — 이 세계에서 아무도 보호 잠금을 쥔 적이 없을 때만)에서는 조용히 배타성 없이
    가지 않는다 — 빈자리만 원자적으로 잡고, 죽은 명령이 남긴 잠금은 회수하지 않은 채 사유와 함께 거절한다. 보호 구간을 기다려도
    못 잡거나(``busy``) 얻다가 오류가 났으면(``failed``) 빈자리여도 접수를 거절한다 — 슬롯도 접수 기록도 만들지 않는다(5차 P2).
    거절해도 세계 폴더와 빈 보호 잠금 파일(``.job.guard``)은 남을 수 있다 — 그 둘은 접수의 근거가 아니다.
    """
    path = lock_path(world_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{LOCK_NAME}.{job_id}.tmp")
    tmp.write_text(json.dumps({"job_id": job_id, "pid": os.getpid(), "command": command, "at": now_iso()},
                              ensure_ascii=False), encoding="utf-8")
    try:
        with SlotGuard(world_id) as guard:
            if guard.state == "busy":
                return "이 세계의 접수 판단이 다른 명령에 붙잡혀 있다 — 잠시 뒤 다시 실행한다"
            if guard.state == "failed":
                return f"이 세계의 보호 잠금을 얻지 못했다({guard.error}) — 보호 없이 접수하지 않는다. 잠시 뒤 다시 실행한다"
            _step("guarded")
            if _create(tmp, path):
                return None
            holder = read_job(path)
            busy = _held_by(world_id, holder)
            if busy is not None:
                return busy
            if guard.state != "held":
                return (f"죽은 명령이 남긴 잠금이 있지만 이 환경은 파일 잠금을 지원하지 않아 안전하게 회수할 수 없다 — "
                        f"돌고 있는 명령이 없는지 확인하고 {path} 를 지운 뒤 다시 실행한다")
            _step("judged-dead")
            os.replace(tmp, path)   # 죽은 잠금을 내 잠금으로 — 그 사이에 자리가 비지 않는다
            return None
    finally:
        tmp.unlink(missing_ok=True)


def release_slot(world_id: str, job_id: str) -> None:
    """자기가 잡은 슬롯만 놓는다 — 잠금의 명령 식별자가 다르면 남의 것이다.

    보호 구간 안에서 읽고 지운다. 구간을 못 잡아도(busy · failed · unsupported) 놓기는 한다 — 내 잠금은 내가 살아 있는 동안 남이
    바꾸지 못하므로(회수는 소유자가 죽었을 때만 한다) 읽기와 지우기 사이에 다른 명령의 것으로 바뀌지 않고, 못 놓으면 이 세계가
    다음 명령을 영영 받지 못한다. 인계(`hand_over`)는 다르다 — 창구가 죽은 뒤의 엔진은 슬롯의 살아 있는 소유자가 아닐 수 있다.
    """
    path = lock_path(world_id)
    with SlotGuard(world_id, make=False):
        holder = read_job(path)
        if holder is not None and holder.get("job_id") == job_id:
            path.unlink(missing_ok=True)


def hand_over(world_id: str, job_id: str, engine_pid: int, write_first: Any = None) -> str | None:
    """이 명령의 슬롯에 엔진을 잇는다. 이었으면 None, 슬롯이 이 명령의 것이 아니면 거절 사유(PR #380 리뷰 4차 P2).

    부르는 곳은 둘이다 — 창구가 엔진을 띄운 직후(``write_first`` 없이), 그리고 엔진이 접수를 이어받을 때(`lab.Job`).
    회수(`acquire_slot`)와 **같은 보호 구간** 안에서 한 번에 한다.

      1. 지금 걸린 잠금이 이 명령의 것인지 본다. 아니면 그 사이에 다른 명령이 슬롯을 회수한 것이다 — 아무것도 쓰지 않고 거절한다.
      2. ``write_first`` 가 있으면 접수 기록(`job.json`)도 이 명령의 것인지 본다. 아니면 마찬가지로 거절한다.
      3. 잠금에 엔진의 PID 를 적는다. 이때부터 창구가 죽어도 이 슬롯은 엔진이 살아 있는 동안 회수되지 않는다(`_held_by`).
      4. ``write_first(접수 기록)`` 을 부른다 — 엔진이 자기 PID 와 ``running`` 을 쓰는 첫 기록이다. 확인과 쓰기 사이에 구간을 놓지
         않으므로, 확인한 뒤에 다른 명령이 접수 기록을 바꿔 놓고 그 위에 덮어쓰는 순서가 없다.

    보호 구간을 기다려도 못 잡거나(``busy``) 얻다가 오류가 났으면(``failed`` — 다시 시도한 뒤에도) 거절한다. 확인하지 못한 채
    쓰지 않는다: 이번 호출만 잠금을 못 얻은 것이라면 다른 명령은 잠금을 쥐고 죽은 슬롯을 회수할 수 있고, 보호 없이 읽고 쓰면 그
    명령의 슬롯과 접수 기록을 되돌려 놓게 된다(PR #380 리뷰 5차 P2 의 반례).
    파일 잠금이 없는 환경(``unsupported``)에서만 구간 없이 같은 확인을 한다 — 그 상태는 이 세계에서 아무도 보호 잠금을 쥔 적이
    없을 때만 나오고(`SlotGuard`), 그런 환경에서는 걸려 있는 슬롯을 아무도 회수하지 않으므로 확인과 쓰기 사이에 소유자가 바뀌지
    않는다.
    """
    path = lock_path(world_id)
    with SlotGuard(world_id, make=False) as guard:
        if guard.state == "busy":
            return "이 세계의 접수 판단이 다른 명령에 붙잡혀 있어 슬롯을 확인하지 못했다 — 잠시 뒤 다시 실행한다"
        if guard.state == "failed":
            return (f"이 세계의 보호 잠금을 얻지 못해 슬롯을 확인하지 못했다({guard.error}) — 아무것도 쓰지 않았다. "
                    f"잠시 뒤 다시 실행한다")
        holder = read_job(path)
        if holder is None or holder.get("job_id") != job_id:
            return "접수 슬롯이 이 명령의 것이 아니다 — 이 세계에 다른 명령이 접수됐다"
        previous = None
        if write_first is not None:
            previous = read_job(job_path(world_id))
            if previous is None or previous.get("job_id") != job_id:
                return "접수 기록이 이 명령의 것이 아니다 — 이 세계에 다른 명령이 접수됐다"
        _step("handover-verified")
        tmp = path.with_name(f".{LOCK_NAME}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps({**holder, "engine_pid": int(engine_pid)}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
        if write_first is not None:
            write_first(previous)
        return None


def hold_path(world_id: str) -> Path:
    return results_root() / world_id / HOLD_NAME


def unsettled(record: Any) -> bool:
    """이 진행 기록이 「본선을 바꾸기 시작했는데 세계 기록에 저장됐는지 모른다」로 남아 있는가 — 기록의 글자만 읽는다.

    엔진은 본선을 바꾸기 직전에 ``progress.main_line`` 을 ``changing`` 으로 적고, 세계 기록을 저장하면 ``saved`` 로, 멈춘 뒤
    본선이 그대로라고 확인하면 ``unchanged`` 로 바꾼다. 그래서 ``changing`` 으로 남은 기록은 저장도 확인도 되지 않은 것이다.
    예외는 둘 — 끝까지 간 명령(``status: done`` · 이 규칙 전의 기록은 저장 뒤에도 ``changing`` 이었다)과, 닫는 기록이 적용의
    결말을 따로 적은 경우(``apply_state`` 가 ``applied`` · ``not_applied``)다.
    """
    if not isinstance(record, Mapping) or record.get("status") == "done":
        return False
    progress = record.get("progress")
    if not isinstance(progress, Mapping) or progress.get("main_line") != "changing":
        return False
    state = progress.get("apply_state")
    return not (isinstance(state, Mapping) and state.get("state") in SETTLED_APPLY_STATES)


def keep_unsettled(world_id: str) -> str | None:
    """새 접수가 진행 기록을 바꾸기 **전** 에 부른다(슬롯을 잡은 뒤). 옮겼거나 옮길 것이 없으면 None, 못 옮겼으면 거절 사유.

    앞 명령의 진행 기록이 「적용 불명」(`unsettled`)인데 보류 기록이 없으면, 그 기록에서 보류 기록을 만든다 — 누가 · 무엇을
    하다가 · 그때의 본선 확인 결과가 무엇이었는지. 그 뒤에야 진행 기록을 바꿔도 근거가 남는다. 보류 기록을 쓰지 못하면 접수를
    거절한다: 진행 기록은 그대로 두고, 화면은 그 기록을 읽어 결정 버튼을 잠근다.

    풀지는 않는다 — 푸는 것은 엔진의 본선 확인뿐이다(`lab.guard_main_line`).
    """
    previous = read_job(job_path(world_id))
    if not unsettled(previous):
        return None
    path = hold_path(world_id)
    try:
        if path.exists():
            return None                      # 보류 기록이 이미 있다(읽지 못하는 것도 보류다) — 덮어쓰지 않는다
        progress = previous.get("progress") or {}
        check = progress.get("main_line_check")
        if not isinstance(check, Mapping):
            check = {"state": "unknown", "reason": "그 명령의 진행 기록에 본선 확인 결과가 없다", "recorded_run_id": None,
                     "head_run_id": None, "checked_at": None}
        stamp = now_iso()
        write_job(path, {
            "lab": LAB, "world_id": world_id, "status": "held", "created_at": stamp, "updated_at": stamp,
            "by": {"job_id": previous.get("job_id"), "command": previous.get("command"), "args": previous.get("args")},
            "reason": f"{MAIN_LINE_UNSAVED} — 그 명령의 진행 기록에만 남아 있던 것을 다음 접수 전에 옮겼다",
            "main_line": dict(check), "release": HOLD_RELEASE, "carried_from": "job.json",
        })
        if read_job(path) is None:
            raise OSError("쓴 보류 기록이 다시 읽히지 않는다")
    except OSError as error:
        return (f"앞 명령({previous.get('command')})의 적용이 저장됐는지 확인되지 않았는데, 그 사실을 보류 기록에 옮기지 못해 "
                f"접수하지 않는다 — {type(error).__name__}: {error}")
    return None


def _relay(process: Any) -> str:
    """엔진의 표준 오류를 그대로 흘려보내고 그 끝부분을 돌려준다.

    전달은 부가 기능이다. 이쪽 출력이 닫혀 쓰지 못해도(`BrokenPipeError` 등) 전달만 그만두고 엔진의 출력은 끝까지 읽는다 —
    읽지 않으면 엔진이 꽉 찬 파이프에 막힌다. 읽기 자체가 실패하면 이쪽 끝을 닫는다. 어느 쪽이든 예외를 올리지 않는다:
    전달이 실패했다고 엔진의 종료를 기다리지 않은 채 슬롯을 놓으면 안 된다(PR #380 리뷰 4차 P2).
    """
    tail = ""
    relaying = True
    stream = process.stderr
    try:
        for line in stream:
            tail = (tail + line)[-STDERR_TAIL_CHARS:]
            if relaying:
                try:
                    sys.stderr.write(line)
                    sys.stderr.flush()
                except (OSError, ValueError):
                    relaying = False
    except (OSError, ValueError):
        try:
            stream.close()
        except OSError:
            pass
    return tail


def world_of(argv: Sequence[str]) -> str | None:
    """``--world X`` · ``--world=X`` 의 X. 없으면 None(그때는 접수 기록 없이 엔진에 그대로 넘긴다)."""
    for i, token in enumerate(argv):
        if token == "--world" and i + 1 < len(argv):
            return argv[i + 1]
        if token.startswith("--world="):
            return token.split("=", 1)[1]
    return None


def last_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def launch(argv: Sequence[str], child: Sequence[str] | None = None) -> int:
    """접수 슬롯을 잡고 접수 기록을 쓴 뒤 엔진을 띄워 끝까지 지켜본다. 반환값은 엔진의 종료 코드다.

    ``child`` 는 띄울 명령(기본: 같은 파이썬으로 ``-m src.orchestration.lab`` + ``argv``). 시험이 바꿔 끼운다.
    """
    argv = list(argv)
    command = argv[0] if argv else ""
    world_id = world_of(argv)
    engine = list(child) if child is not None else [sys.executable, "-m", "src.orchestration.lab", *argv]
    if world_id is None:
        return subprocess.call(engine, cwd=REPO_ROOT)
    if not valid_world_id(world_id):
        print(f"실행하지 않았다: 세계 ID 형식이 아니다: {world_id!r}", file=sys.stderr)
        return REFUSED_EXIT
    given = os.environ.get(JOB_ID_ENV)
    job_id = given if valid_job_id(given) else new_job_id()
    busy = acquire_slot(world_id, job_id, command)
    if busy is not None:
        print(f"실행하지 않았다: {busy}", file=sys.stderr)   # 남의 진행 기록은 건드리지 않는다
        return REFUSED_EXIT
    path = job_path(world_id)
    process: Any = None
    try:
        kept = keep_unsettled(world_id)     # 앞 명령의 「적용 불명」을 덮기 전에 보류 기록으로 옮긴다 — 못 옮기면 접수하지 않는다
        if kept is not None:
            print(f"실행하지 않았다: {kept}", file=sys.stderr)
            return REFUSED_EXIT
        started = time.time()
        accepted = now_iso()
        body: dict[str, Any] = {
            "lab": LAB, "world_id": world_id, "job_id": job_id, "command": command, "args": {"argv": argv[1:]},
            "pid": os.getpid(), "status": "starting", "accepted_at": accepted, "started_at": accepted, "updated_at": accepted,
            "stage": "접수 — 엔진을 불러오는 중", "log": [], "error": None,
        }
        write_job(path, body)

        def close(status: str, error: str) -> None:
            """엔진이 끝 상태를 남기지 않았을 때만, **자기 명령의 기록일 때만** 창구가 닫는다 — 읽고 쓰는 사이는 보호 구간 안이다."""
            with SlotGuard(world_id, make=False):
                latest = read_job(path)
                if latest is None:
                    latest = body
                if latest.get("job_id") != job_id or latest.get("status") in TERMINAL:
                    return
                write_job(path, {**latest, "status": status, "error": error, "updated_at": now_iso(),
                                 "seconds": round(time.time() - started, 1), "closed_by": "lab_launch"})

        try:
            process = subprocess.Popen(engine, cwd=REPO_ROOT, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                       errors="replace",
                                       env={**os.environ, LAUNCH_PID_ENV: str(os.getpid()), JOB_ID_ENV: job_id})
        except OSError as error:
            close("failed", f"엔진을 시작하지 못했다 — {type(error).__name__}: {error}")
            print(f"엔진을 시작하지 못했다: {error}", file=sys.stderr)
            return 1
        try:
            hand_over(world_id, job_id, process.pid)   # 슬롯에 엔진 PID 를 잇는다 — 창구가 먼저 죽어도 살아 있는 엔진의 슬롯은 남는다
        except OSError:
            pass                                       # 잇지 못해도 엔진이 이어받을 때 스스로 잇는다
        tail = _relay(process)                         # 전달이 실패해도 예외로 빠지지 않는다
        code = process.wait()                          # 엔진이 실제로 끝난 것을 확인한다
        if code == 0:
            close("failed", "엔진이 끝 상태를 남기지 않고 끝났다(종료 코드 0) — 단계가 기록됐는지는 세계 기록에서 확인한다")
        elif code == REFUSED_EXIT:
            reason = last_line(tail)
            close("refused", reason.removeprefix("실행하지 않았다:").strip() or "엔진이 사유 없이 거절했다(종료 코드 2)")
        else:
            detail = last_line(tail)
            close("failed", f"엔진이 종료 코드 {code} 로 끝났다" + (f" — {detail}" if detail else " — 출력 없음"))
        return code
    finally:
        # 엔진이 끝나고 기록을 닫은 뒤에야 다음 명령을 받는다. 띄운 엔진이 아직 살아 있으면(여기까지 예외로 왔다) 슬롯을 놓지 않는다 —
        # 잠금에 엔진 PID 가 이어져 있어, 엔진이 끝난 뒤의 다음 명령이 죽은 슬롯으로 회수한다.
        if process is None or process.poll() is not None:
            release_slot(world_id, job_id)


def main(argv: Sequence[str] | None = None) -> int:
    return launch(sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    sys.exit(main())
