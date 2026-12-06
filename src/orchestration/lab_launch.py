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

한 세계에는 한 번에 한 명령만 접수한다. 접수 슬롯은 잠금 파일(``job.lock``)로 원자적으로 잡고, 접수 기록 · 엔진 · 종료가 같은
명령 식별자(``job_id``)를 확인한다 — 다음 명령의 기록을 앞 명령의 창구가 닫는 일이 없다. 슬롯은 엔진이 끝나고 기록을 닫은 뒤에 놓는다.

이 모듈은 무거운 것을 import 하지 않는다(시뮬레이터 · pandas · 실행 루프 어느 것도). 엔진의 규칙을 다시 판정하지도 않는다 —
허용 값은 엔진이 정하고, 여기서는 「이미 돌고 있는 명령이 있는가」만 본다(남의 진행 기록을 덮어쓰지 않으려고).
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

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
REFUSED_EXIT = 2
STDERR_TAIL_CHARS = 2000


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


def acquire_slot(world_id: str, job_id: str, command: str) -> str | None:
    """이 세계의 접수 슬롯을 **원자적으로** 잡는다. 잡았으면 None, 못 잡았으면 거절 사유(PR #380 리뷰 2차 P2).

    한 세계에는 한 번에 한 명령이다. `job.json` 을 읽어 보고 나서 쓰는 방식은 두 요청이 빈 자리를 함께 보고 둘 다 시작할 수 있다.
    그래서 슬롯은 잠금 파일이고, 내용을 다 쓴 임시 파일을 하드 링크로 거는 것으로 잡는다 — 이미 있으면 실패한다(원자적).
    죽은 프로세스가 남긴 잠금은 옆으로 옮긴 뒤(옮기기는 한 명만 성공한다) 다시 잡는다. 옮기고 보니 처음 본 잠금이 아니면
    그 사이에 다른 명령이 접수된 것이라 되돌려 놓고 물러난다.
    """
    path = lock_path(world_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{LOCK_NAME}.{job_id}.tmp")
    tmp.write_text(json.dumps({"job_id": job_id, "pid": os.getpid(), "command": command, "at": now_iso()},
                              ensure_ascii=False), encoding="utf-8")
    try:
        for _ in range(3):
            try:
                os.link(tmp, path)
                return None
            except FileExistsError:
                pass
            holder = read_job(path)
            if holder is not None and pid_alive(holder.get("pid")):
                return f"이 세계에서 다른 명령이 돌고 있다({holder.get('command')} · pid {holder.get('pid')})"
            aside = path.with_name(f".{LOCK_NAME}.stale.{job_id}")
            try:
                os.rename(path, aside)
            except FileNotFoundError:
                continue  # 다른 쪽이 먼저 치웠다 — 다시 잡아 본다
            moved = read_job(aside)
            if moved != holder:
                # 옮긴 것은 죽은 잠금이 아니라 그 사이에 새로 걸린 잠금이다. 되돌려 놓는다(그 자리가 비어 있을 때만).
                try:
                    os.link(aside, path)
                except FileExistsError:
                    pass
                aside.unlink(missing_ok=True)
                return "이 세계에 다른 명령이 방금 접수됐다"
            aside.unlink(missing_ok=True)
        return "이 세계의 접수 슬롯을 잡지 못했다 — 잠시 뒤 다시 실행한다"
    finally:
        tmp.unlink(missing_ok=True)


def release_slot(world_id: str, job_id: str) -> None:
    """자기가 잡은 슬롯만 놓는다 — 잠금의 명령 식별자가 다르면 남의 것이다."""
    path = lock_path(world_id)
    holder = read_job(path)
    if holder is not None and holder.get("job_id") == job_id:
        path.unlink(missing_ok=True)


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
    try:
        started = time.time()
        accepted = now_iso()
        body: dict[str, Any] = {
            "lab": LAB, "world_id": world_id, "job_id": job_id, "command": command, "args": {"argv": argv[1:]},
            "pid": os.getpid(), "status": "starting", "accepted_at": accepted, "started_at": accepted, "updated_at": accepted,
            "stage": "접수 — 엔진을 불러오는 중", "log": [], "error": None,
        }
        write_job(path, body)

        def close(status: str, error: str) -> None:
            """엔진이 끝 상태를 남기지 않았을 때만, **자기 명령의 기록일 때만** 창구가 닫는다."""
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
        tail = ""
        assert process.stderr is not None
        for line in process.stderr:   # 엔진의 출력을 그대로 흘려보내고 끝부분만 들고 있는다
            sys.stderr.write(line)
            sys.stderr.flush()
            tail = (tail + line)[-STDERR_TAIL_CHARS:]
        code = process.wait()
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
        release_slot(world_id, job_id)   # 엔진이 끝나고 기록을 닫은 뒤에야 다음 명령을 받는다


def main(argv: Sequence[str] | None = None) -> int:
    return launch(sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    sys.exit(main())
