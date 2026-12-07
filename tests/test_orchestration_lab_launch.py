"""실험실 접수 창구 — `src/orchestration/lab_launch.py` (PR #380 리뷰 P2).

창구는 표준 라이브러리만 쓴다. 그래서 이 시험도 의존성 없이 돈다 — 엔진 자리에는 작은 파이썬 스크립트를 끼워 넣는다.
보는 것: 접수 기록이 엔진보다 먼저 남는가, 엔진이 끝 상태 없이 죽거나 거절했을 때 그 사유가 기록에 남는가, 돌고 있는 남의
기록을 덮어쓰지 않는가.
"""

from __future__ import annotations

import contextlib
import errno
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src.orchestration import lab_launch as launch


def child(script: str) -> list[str]:
    return [sys.executable, "-c", script]


class LaunchCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "results"
        patcher = mock.patch.dict(os.environ, {"AIROI_LAB_RESULTS": str(self.root)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def job(self, world: str = "W-1") -> dict:
        return json.loads((self.root / world / "job.json").read_text(encoding="utf-8"))

    def run_launch(self, argv: list[str], script: str) -> tuple[int, str]:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = launch.launch(argv, child=child(script))
        return code, err.getvalue()


class AcceptedFirst(LaunchCase):
    def test_the_accepted_record_exists_before_the_engine_runs(self) -> None:
        """엔진이 첫 줄을 실행할 때 이미 `starting` 기록이 있다 — 엔진이 그것을 읽어 표준 오류로 되돌려 준다."""
        script = ("import json,os,sys;"
                  f"b=json.load(open(os.path.join({str(self.root)!r},'W-1','job.json'),encoding='utf-8'));"
                  "sys.stderr.write('saw '+b['status']+' '+str(b['pid']==int(os.environ['AIROI_LAB_LAUNCH_PID']))+'\\n');"
                  "sys.exit(1)")
        code, err = self.run_launch(["create", "--world", "W-1", "--customers", "100"], script)
        self.assertEqual(code, 1)
        self.assertIn("saw starting True", err)
        body = self.job()
        self.assertEqual((body["command"], body["world_id"], body["lab"]), ("create", "W-1", launch.LAB))
        self.assertEqual(body["args"], {"argv": ["--world", "W-1", "--customers", "100"]})
        self.assertTrue(body["accepted_at"])

    def test_an_engine_that_dies_without_a_record_leaves_its_reason(self) -> None:
        """리뷰의 반례 — 초기화 오류로 죽은 엔진. 전에는 화면에 아무 기록도 없었다."""
        code, _ = self.run_launch(["create", "--world", "W-1"],
                                  "import sys; sys.stderr.write('Traceback…\\nModuleNotFoundError: No module named pandas\\n'); sys.exit(1)")
        self.assertEqual(code, 1)
        body = self.job()
        self.assertEqual((body["status"], body["closed_by"]), ("failed", "lab_launch"))
        self.assertIn("종료 코드 1", body["error"])
        self.assertIn("ModuleNotFoundError: No module named pandas", body["error"])

    def test_a_refusal_is_recorded_as_refused_with_the_engine_sentence(self) -> None:
        code, _ = self.run_launch(["compare", "--world", "W-1"],
                                  "import sys; sys.stderr.write('실행하지 않았다: 비교 기간은 7 ~ 180 일 사이로 고른다\\n'); sys.exit(2)")
        self.assertEqual(code, launch.REFUSED_EXIT)
        body = self.job()
        self.assertEqual((body["status"], body["error"]), ("refused", "비교 기간은 7 ~ 180 일 사이로 고른다"))

    def test_an_engine_that_closed_its_own_record_is_left_alone(self) -> None:
        for status, exit_code in (("done", 0), ("failed", 1), ("failed", 2)):
            with self.subTest(status=status, exit_code=exit_code):
                script = ("import json,os,sys;"
                          f"p=os.path.join({str(self.root)!r},'W-1','job.json');"
                          "b=json.load(open(p,encoding='utf-8'));"
                          f"b.update(status={status!r},error='엔진이 쓴 사유',stage='엔진의 단계');"
                          "json.dump(b,open(p,'w',encoding='utf-8'),ensure_ascii=False);"
                          f"sys.exit({exit_code})")
                code, _ = self.run_launch(["advance", "--world", "W-1"], script)
                self.assertEqual(code, exit_code)
                body = self.job()
                self.assertEqual((body["status"], body["error"], body["stage"]), (status, "엔진이 쓴 사유", "엔진의 단계"))
                self.assertNotIn("closed_by", body)

    def test_exit_zero_without_a_terminal_record_is_not_called_done(self) -> None:
        code, _ = self.run_launch(["advance", "--world", "W-1"], "pass")
        self.assertEqual(code, 0)
        body = self.job()
        self.assertEqual(body["status"], "failed")
        self.assertIn("끝 상태를 남기지 않고", body["error"])

    def test_an_engine_that_cannot_be_started_is_recorded(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = launch.launch(["create", "--world", "W-1"], child=[str(Path(self.tmp.name) / "없는-파이썬")])
        self.assertEqual(code, 1)
        body = self.job()
        self.assertEqual(body["status"], "failed")
        self.assertIn("엔진을 시작하지 못했다", body["error"])


class Guard(LaunchCase):
    def _lock(self, world: str, pid: int, job_id: str = "0123456789abcdef", command: str = "compare") -> Path:
        path = launch.lock_path(world)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"job_id": job_id, "pid": pid, "command": command}), encoding="utf-8")
        return path

    def test_a_running_command_is_not_overwritten(self) -> None:
        """다른 명령이 슬롯을 쥐고 있으면 거절하고, 그 명령의 진행 기록 · 잠금은 그대로 둔다."""
        path = self.root / "W-1" / "job.json"
        before = {"status": "running", "pid": os.getppid(), "command": "compare", "stage": "S1 — 진행", "job_id": "0123456789abcdef"}
        launch.write_job(path, before)
        lock = self._lock("W-1", os.getppid())
        held = lock.read_text(encoding="utf-8")
        code, err = self.run_launch(["advance", "--world", "W-1"], "raise SystemExit('엔진을 띄우면 안 된다')")
        self.assertEqual(code, launch.REFUSED_EXIT)
        self.assertIn("다른 명령이 돌고 있다(compare", err)
        self.assertEqual(self.job(), before)
        self.assertEqual(lock.read_text(encoding="utf-8"), held)

    def test_the_slot_is_taken_atomically_and_released_only_by_its_owner(self) -> None:
        """PR #380 리뷰 2차 — 두 요청이 빈 자리를 함께 봐도 하나만 잡는다. 놓는 것은 잡은 쪽뿐이다."""
        self.assertIsNone(launch.acquire_slot("W-1", "a" * 16, "compare"))
        refused = launch.acquire_slot("W-1", "b" * 16, "advance")
        self.assertIn("다른 명령이 돌고 있다(compare", refused)
        launch.release_slot("W-1", "b" * 16)                       # 남의 슬롯은 놓지 못한다
        self.assertTrue(launch.lock_path("W-1").exists())
        launch.release_slot("W-1", "a" * 16)
        self.assertFalse(launch.lock_path("W-1").exists())
        self.assertIsNone(launch.acquire_slot("W-1", "b" * 16, "advance"))
        self.assertEqual(json.loads(launch.lock_path("W-1").read_text(encoding="utf-8"))["job_id"], "b" * 16)
        # 임시 파일을 남기지 않는다 — 남는 것은 잠금과, 지우지 않는 보호 구간 파일뿐이다
        self.assertEqual(sorted(p.name for p in (self.root / "W-1").iterdir()), sorted([launch.LOCK_NAME, launch.GUARD_NAME]))

    def test_a_dead_holder_is_taken_over_and_the_slot_is_free_after_the_command(self) -> None:
        self._lock("W-1", 2 ** 22 + 4321)                           # 죽은 프로세스가 남긴 잠금
        launch.write_job(self.root / "W-1" / "job.json", {"status": "running", "pid": 2 ** 22 + 4321, "command": "compare"})
        code, _ = self.run_launch(["advance", "--world", "W-1"], "import sys; sys.exit(1)")
        self.assertEqual(code, 1)
        self.assertEqual(self.job()["command"], "advance")
        self.assertFalse(launch.lock_path("W-1").exists())          # 명령이 끝나면 슬롯을 놓는다
        code, _ = self.run_launch(["compare", "--world", "W-1"], "import sys; sys.exit(1)")
        self.assertEqual(self.job()["command"], "compare")

    def test_the_slot_is_held_while_the_engine_runs_and_the_command_id_reaches_it(self) -> None:
        script = ("import json,os,sys;"
                  f"root={str(self.root)!r};"
                  "lock=json.load(open(os.path.join(root,'W-1','job.lock'),encoding='utf-8'));"
                  "job=json.load(open(os.path.join(root,'W-1','job.json'),encoding='utf-8'));"
                  "sys.stderr.write('ids '+str(lock['job_id']==job['job_id']==os.environ['AIROI_LAB_JOB_ID'])+'\\n');"
                  "sys.exit(1)")
        with mock.patch.dict(os.environ, {launch.JOB_ID_ENV: "c0ffee0123456789"}):
            code, err = self.run_launch(["advance", "--world", "W-1"], script)
        self.assertIn("ids True", err)
        self.assertEqual(self.job()["job_id"], "c0ffee0123456789")   # 화면이 정해 넘긴 식별자를 쓴다
        with mock.patch.dict(os.environ, {launch.JOB_ID_ENV: "../bad"}):
            self.run_launch(["advance", "--world", "W-1"], "import sys; sys.exit(1)")
        self.assertTrue(launch.valid_job_id(self.job()["job_id"]))   # 형식이 아니면 새로 만든다
        self.assertNotEqual(self.job()["job_id"], "../bad")

    def test_the_launcher_closes_only_its_own_command_record(self) -> None:
        """PR #380 리뷰 2차 — 엔진이 끝나기 전에 진행 기록이 다른 명령의 것으로 바뀌어 있으면 창구는 그것을 닫지 않는다."""
        other = {"job_id": "feedfacefeedface", "status": "starting", "command": "advance", "pid": 1}
        script = ("import json,os,sys;"
                  f"p=os.path.join({str(self.root)!r},'W-1','job.json');"
                  f"json.dump({other!r},open(p,'w',encoding='utf-8'));"
                  "sys.exit(1)")
        code, _ = self.run_launch(["compare", "--world", "W-1"], script)
        self.assertEqual(code, 1)
        self.assertEqual(self.job(), other)

    def test_a_bad_world_id_is_refused_without_writing(self) -> None:
        for bad in ("../x", "a/b", "W 1", "", "W" * 65):
            with self.subTest(world=bad):
                code, err = self.run_launch(["advance", "--world", bad], "raise SystemExit(9)")
                self.assertEqual(code, launch.REFUSED_EXIT)
                self.assertIn("세계 ID 형식이 아니다", err)
        self.assertFalse(self.root.exists())

    def test_world_is_read_from_both_argument_forms(self) -> None:
        self.assertEqual(launch.world_of(["create", "--world", "W-1", "--seed", "7"]), "W-1")
        self.assertEqual(launch.world_of(["create", "--world=W-2"]), "W-2")
        self.assertIsNone(launch.world_of(["create", "--seed", "7"]))
        self.assertIsNone(launch.world_of(["create", "--world"]))

    def test_the_launcher_imports_nothing_heavy(self) -> None:
        """접수 기록이 먼저 남으려면 창구가 가벼워야 한다 — 실행 루프 · 시뮬레이터 · pandas 를 끌어오지 않는다."""
        import ast

        tree = ast.parse(Path(launch.__file__).read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").split(".")[0])
        self.assertLessEqual(imported, {"__future__", "errno", "fcntl", "json", "os", "secrets", "subprocess", "sys", "time", "datetime", "pathlib",
                                        "typing"})


DEAD_PID = 2 ** 22 + 4321


class SlotCase(LaunchCase):
    """슬롯 시험의 바탕 — 보호 구간을 짧게 기다리게 하고, 잠금을 손으로 놓고 판단 구간에 끼어드는 도구를 준다.

    경합을 스레드로 흉내 내지 않는다. 판단 구간의 단계 사이에 끼어드는 자리(`launch._STEP`)에서 다른 명령의 접수를 직접 불러
    순서를 강제한다 — 같은 프로세스에서 따로 연 파일의 `flock` 도 서로를 막으므로 한 프로세스로 재현된다.
    """

    def setUp(self) -> None:
        super().setUp()
        for name, value in (("GUARD_WAIT_S", 0.05), ("GUARD_POLL_S", 0.005)):
            patcher = mock.patch.object(launch, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def lock(self, world: str = "W-1") -> dict | None:
        return launch.read_job(launch.lock_path(world))

    def put_lock(self, pid: int, job_id: str = "dead000000000000", command: str = "compare", world: str = "W-1", **more) -> None:
        path = launch.lock_path(world)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"job_id": job_id, "pid": pid, "command": command, **more}), encoding="utf-8")

    def at_step(self, wanted: str, action) -> None:
        """판단 구간의 ``wanted`` 단계에서 한 번만 ``action`` 을 부른다."""
        fired = []

        def step(name: str) -> None:
            if name == wanted and not fired:
                fired.append(name)
                action()

        patcher = mock.patch.object(launch, "_STEP", step)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.fired = fired

    def starting(self, job_id: str, pid: int = DEAD_PID, command: str = "compare") -> dict:
        body = {"job_id": job_id, "status": "starting", "pid": pid, "command": command, "accepted_at": "2026-12-07T05:00:00+09:00"}
        launch.write_job(launch.job_path("W-1"), body)
        return body

    def record(self) -> dict | None:
        return launch.read_job(launch.job_path("W-1"))

    def engine_first_write(self, job_id: str, pid: int):
        """엔진의 첫 기록 쓰기 대역 — 자기 PID 와 ``running`` 을 쓴다."""
        return lambda previous: launch.write_job(launch.job_path("W-1"), {**previous, "job_id": job_id, "status": "running", "pid": pid})

    def failing_flock(self, code: int, times: int | None = None) -> dict:
        """보호 잠금을 얻는 호출이 ``code`` 오류를 내게 한다 — ``times`` 번만, None 이면 켜져 있는 동안 계속.

        돌려주는 dict 의 ``on`` 을 끄면 그 뒤의 호출은 진짜 잠금으로 간다(「이 참여자의 호출에만」 오류를 주입하는 자리).
        """
        real = launch.fcntl.flock
        state = {"on": True, "left": times, "raised": 0}

        def flock(fd: int, operation: int) -> None:
            if state["on"] and operation != launch.fcntl.LOCK_UN and (state["left"] is None or state["left"] > 0):
                state["raised"] += 1
                if state["left"] is not None:
                    state["left"] -= 1
                raise OSError(code, os.strerror(code))
            real(fd, operation)

        patcher = mock.patch.object(launch.fcntl, "flock", flock)
        patcher.start()
        self.addCleanup(patcher.stop)
        return state


class SlotExclusivity(SlotCase):
    """PR #380 리뷰 3차 P2 — 접수 · 죽은 슬롯의 회수 · 놓기가 하나의 보호 구간 안에서 이루어진다."""

    def test_a_takeover_never_vacates_the_slot_and_nobody_gets_in_between(self) -> None:
        """리뷰의 반례 — 회수자 R 이 죽은 X 를 읽은 뒤, 바꾸기 전에 Y 와 Z 가 접수를 시도한다.

        전에는 R 이 잠금을 옆으로 옮겨 자리가 비었고, 그 사이 Y 가 소유자가 됐다면 Y 의 잠금이 사라진 빈자리를 Z 가 잡을 수 있었다.
        이제 R 이 판단하는 동안 Y · Z 는 구간 밖에서 거절되고, 자리는 한순간도 비지 않는다.
        """
        self.put_lock(DEAD_PID)
        seen: dict[str, object] = {}

        def intrude() -> None:
            seen["holder_during"] = self.lock()                                   # 아직 X 의 잠금이 그 자리에 있다
            seen["y"] = launch.acquire_slot("W-1", "y" * 16, "advance")
            seen["after_y"] = self.lock()
            seen["z"] = launch.acquire_slot("W-1", "z" * 16, "compare")
            seen["after_z"] = self.lock()

        self.at_step("judged-dead", intrude)
        self.assertIsNone(launch.acquire_slot("W-1", "r" * 16, "advance"))
        self.assertEqual(self.fired, ["judged-dead"])
        for key in ("holder_during", "after_y", "after_z"):
            self.assertEqual(seen[key]["job_id"], "dead000000000000", key)        # 자리는 비지 않았고 주인도 바뀌지 않았다
        for key in ("y", "z"):
            self.assertIn("접수 판단이 다른 명령에 붙잡혀 있다", seen[key])
        self.assertEqual(self.lock()["job_id"], "r" * 16)                         # 회수한 것은 R 하나다
        self.assertEqual(sorted(p.name for p in (self.root / "W-1").iterdir()), sorted([launch.LOCK_NAME, launch.GUARD_NAME]))
        # 그 뒤의 접수는 살아 있는 R 을 본다
        self.assertIn("다른 명령이 돌고 있다(advance", launch.acquire_slot("W-1", "y" * 16, "advance"))
        self.assertEqual(self.lock()["job_id"], "r" * 16)

    def test_a_newcomer_during_an_empty_slot_judgement_is_kept_out_too(self) -> None:
        seen: dict[str, object] = {}
        self.at_step("guarded", lambda: seen.update(y=launch.acquire_slot("W-1", "y" * 16, "advance"), lock=self.lock()))
        self.assertIsNone(launch.acquire_slot("W-1", "r" * 16, "compare"))
        self.assertIn("접수 판단이 다른 명령에 붙잡혀 있다", seen["y"])
        self.assertIsNone(seen["lock"])
        self.assertEqual(self.lock()["job_id"], "r" * 16)

    def test_the_holder_is_judged_as_it_is_now_not_as_it_was_seen_earlier(self) -> None:
        """X 가 죽은 것을 누가 먼저 봤든, 판단은 구간 안에서 지금의 소유자로 한다 — Y 가 회수한 뒤의 R 은 살아 있는 Y 를 본다."""
        self.put_lock(DEAD_PID)
        self.assertIsNone(launch.acquire_slot("W-1", "y" * 16, "advance"))
        refused = launch.acquire_slot("W-1", "r" * 16, "compare")
        self.assertIn("다른 명령이 돌고 있다(advance", refused)
        self.assertEqual(self.lock()["job_id"], "y" * 16)

    def test_a_dead_front_desk_with_a_live_engine_is_not_taken_over(self) -> None:
        """창구(잠금의 pid)는 죽었는데 그 명령의 엔진(진행 기록의 pid)이 살아 있으면 회수하지 않는다 — 그 엔진을 멈출 길이 없다."""
        self.put_lock(DEAD_PID, job_id="c0ffee0123456789")
        record = {"job_id": "c0ffee0123456789", "status": "running", "pid": os.getpid(), "command": "compare"}
        launch.write_job(launch.job_path("W-1"), record)
        refused = launch.acquire_slot("W-1", "r" * 16, "advance")
        self.assertIn("엔진이 아직 돌고 있다(compare", refused)
        self.assertEqual(self.lock()["job_id"], "c0ffee0123456789")
        for body in ({**record, "status": "failed"}, {**record, "pid": DEAD_PID}, {**record, "job_id": "another0another0"}):
            with self.subTest(body=body):
                self.put_lock(DEAD_PID, job_id="c0ffee0123456789")
                launch.write_job(launch.job_path("W-1"), body)
                self.assertIsNone(launch.acquire_slot("W-1", "r" * 16, "advance"))   # 끝났거나 · 죽었거나 · 다른 명령의 기록이면 회수한다
                launch.release_slot("W-1", "r" * 16)

    def test_without_file_locks_only_an_empty_slot_is_taken(self) -> None:
        """보호 구간을 쓸 수 없는 환경 — 조용히 배타성 없이 가지 않는다. 빈자리는 잡고, 죽은 잠금은 사유와 함께 남겨 둔다."""
        unsupported = (("fcntl 없음", mock.patch.object(launch, "fcntl", None)),
                       ("flock 미지원", mock.patch.object(launch.fcntl, "flock",
                                                       side_effect=OSError(errno.ENOTSUP, "Operation not supported"))))
        for i, (label, patcher) in enumerate(unsupported):
            world = f"W-{i}"
            with self.subTest(label), patcher:
                self.assertIsNone(launch.acquire_slot(world, "a" * 16, "compare"))
                self.assertIn("다른 명령이 돌고 있다(compare", launch.acquire_slot(world, "b" * 16, "advance"))
                launch.release_slot(world, "b" * 16)
                self.assertEqual(self.lock(world)["job_id"], "a" * 16)             # 남의 슬롯은 놓지 못한다
                launch.release_slot(world, "a" * 16)
                self.assertIsNone(self.lock(world))
                self.put_lock(DEAD_PID, world=world)
                refused = launch.acquire_slot(world, "b" * 16, "advance")
                self.assertIn("안전하게 회수할 수 없다", refused)
                self.assertIn(str(launch.lock_path(world)), refused)
                self.assertEqual(self.lock(world)["job_id"], "dead000000000000")   # 죽은 잠금은 그대로다

    def test_without_hard_links_the_slot_is_still_exclusive(self) -> None:
        with mock.patch.object(launch.os, "link", side_effect=OSError(1, "Operation not permitted")):
            self.assertIsNone(launch.acquire_slot("W-1", "a" * 16, "compare"))
            self.assertEqual((self.lock()["job_id"], self.lock()["pid"]), ("a" * 16, os.getpid()))
            self.assertIn("다른 명령이 돌고 있다(compare", launch.acquire_slot("W-1", "b" * 16, "advance"))
            launch.release_slot("W-1", "a" * 16)
            self.put_lock(DEAD_PID)
            self.assertIsNone(launch.acquire_slot("W-1", "b" * 16, "advance"))     # 죽은 잠금은 바꿔치기로 회수한다(하드 링크가 필요 없다)
            self.assertEqual(self.lock()["job_id"], "b" * 16)

    def test_a_busy_guard_refuses_new_commands_but_never_blocks_a_release(self) -> None:
        self.assertIsNone(launch.acquire_slot("W-1", "a" * 16, "compare"))
        with launch.SlotGuard("W-1") as held:
            self.assertEqual(held.state, "held")
            self.assertIn("접수 판단이 다른 명령에 붙잡혀 있다", launch.acquire_slot("W-1", "b" * 16, "advance"))
            self.assertEqual(self.lock()["job_id"], "a" * 16)
            launch.release_slot("W-1", "a" * 16)                                   # 구간을 못 잡아도 자기 슬롯은 놓는다
            self.assertIsNone(self.lock())
        self.assertIsNone(launch.acquire_slot("W-1", "b" * 16, "advance"))

    def test_releasing_in_a_world_that_does_not_exist_leaves_no_trace(self) -> None:
        launch.release_slot("W-none", "a" * 16)
        self.assertFalse((self.root / "W-none").exists())

    def test_the_guard_frees_itself_and_reports_its_state(self) -> None:
        with launch.SlotGuard("W-1") as first:
            with launch.SlotGuard("W-1") as second:
                self.assertEqual((first.state, second.state), ("held", "busy"))
        with launch.SlotGuard("W-1") as again:
            self.assertEqual((again.state, again.error), ("held", None))
        self.assertEqual(launch.guard_path("W-1").read_bytes(), launch.GUARD_MARK)   # 쥔 적이 있다는 표식은 한 번만 남는다
        with mock.patch.object(launch, "fcntl", None), launch.SlotGuard("W-2") as none:
            self.assertEqual((none.state, none.error), ("unsupported", None))        # 아무도 쥔 적이 없는 세계에서만 미지원이다
        self.assertFalse((self.root / "W-2").exists())


A, B = "a" * 16, "b" * 16


class EngineHandover(SlotCase):
    """PR #380 리뷰 4차 P2 — 창구가 엔진에 일을 넘기는 사이에 죽어도 새 접수의 소유권이 지켜진다.

    접수 기록의 PID 는 엔진이 이어받기 전까지 창구의 것이다. 그래서 슬롯에 엔진의 PID 를 따로 잇고(`hand_over`), 엔진의 인수는
    회수와 같은 보호 구간 안에서 슬롯 · 접수 기록의 명령 식별자를 대조한 뒤 그 자리에서 첫 기록을 쓴다.
    """

    def test_a_dead_front_desk_whose_engine_is_still_loading_keeps_the_slot(self) -> None:
        """리뷰의 전제 상태 — 창구는 죽었고 접수 기록은 아직 ``starting``(창구의 PID)이다. 슬롯에 이어진 엔진 PID 가 살아 있으면 내주지 않는다."""
        self.put_lock(DEAD_PID, job_id=A, engine_pid=os.getpid())
        accepted = self.starting(A)
        refused = launch.acquire_slot("W-1", B, "advance")
        self.assertIn("엔진이 아직 돌고 있다(compare", refused)
        self.assertEqual((self.lock()["job_id"], self.record()), (A, accepted))
        # 엔진도 죽었으면 회수한다
        self.put_lock(DEAD_PID, job_id=A, engine_pid=DEAD_PID + 1)
        self.assertIsNone(launch.acquire_slot("W-1", B, "advance"))

    def test_a_newcomer_cannot_take_the_slot_while_the_engine_is_handing_over(self) -> None:
        """반례 ① — 창구가 죽은 뒤 엔진 A 가 인수하는 도중에 B 가 접수를 시도한다.

        전에는 A 가 접수 기록의 ID 를 읽은 뒤 B 가 슬롯을 회수해 자기 ``starting`` 을 쓰고, A 가 그 위에 ``running A`` 를 덮어
        `job.lock=B` · `job.json=A` 가 됐다. 이제 A 의 확인과 쓰기는 한 구간이고 B 는 그 밖에서 거절된다.
        """
        self.put_lock(DEAD_PID, job_id=A)          # 창구는 엔진 PID 를 잇기 전에 죽었다
        self.starting(A)
        seen: dict[str, object] = {}

        def intrude() -> None:
            seen["b"] = launch.acquire_slot("W-1", B, "advance")
            seen["lock"], seen["record"] = self.lock(), self.record()

        self.at_step("handover-verified", intrude)
        self.assertIsNone(launch.hand_over("W-1", A, os.getpid(), self.engine_first_write(A, os.getpid())))
        self.assertEqual(self.fired, ["handover-verified"])
        self.assertIn("접수 판단이 다른 명령에 붙잡혀 있다", seen["b"])
        self.assertEqual((seen["lock"]["job_id"], seen["record"]["job_id"], seen["record"]["status"]), (A, A, "starting"))
        # 인수가 끝난 뒤 — 슬롯과 기록이 같은 명령의 것이고, B 는 살아 있는 엔진을 본다
        self.assertEqual((self.lock()["job_id"], self.lock()["engine_pid"]), (A, os.getpid()))
        self.assertEqual((self.record()["job_id"], self.record()["status"], self.record()["pid"]), (A, "running", os.getpid()))
        self.assertIn("엔진이 아직 돌고 있다(compare", launch.acquire_slot("W-1", B, "advance"))
        self.assertEqual((self.lock()["job_id"], self.record()["job_id"]), (A, A))

    def test_an_engine_whose_slot_was_taken_over_refuses_before_writing_anything(self) -> None:
        """반례 ② — B 가 먼저 회수했다. 뒤늦게 온 엔진 A 는 아무것도 쓰지 않고 거절하고, 엔진 B 의 인수는 통과한다.

        전에는 A 가 미리 읽어 둔 ID 로 통과해 두 엔진의 접수 초기화가 모두 지나갔다.
        """
        self.put_lock(DEAD_PID, job_id=A)
        self.starting(A)
        self.assertIsNone(launch.acquire_slot("W-1", B, "advance"))     # 창구도 엔진도 슬롯에 살아 있지 않다 — B 가 회수한다
        accepted_b = self.starting(B, pid=os.getpid(), command="advance")
        lock_b = self.lock()
        wrote: list[object] = []
        refused = launch.hand_over("W-1", A, DEAD_PID + 7, wrote.append)
        self.assertIn("접수 슬롯이 이 명령의 것이 아니다", refused)
        self.assertEqual((wrote, self.lock(), self.record()), ([], lock_b, accepted_b))   # 잠금에도 기록에도 손대지 않았다
        self.assertIsNone(launch.hand_over("W-1", B, os.getpid(), self.engine_first_write(B, os.getpid())))
        self.assertEqual((self.lock()["job_id"], self.lock()["engine_pid"], self.record()["status"]), (B, os.getpid(), "running"))

    def test_a_slot_and_a_record_of_different_commands_are_not_handed_over(self) -> None:
        """슬롯은 이 명령의 것인데 접수 기록이 다른 명령의 것이면(어긋난 상태) 이어받지 않는다 — 엔진 PID 도 잇지 않는다."""
        self.put_lock(os.getppid(), job_id=A)
        other = self.starting(B)
        before = self.lock()
        wrote: list[object] = []
        self.assertIn("접수 기록이 이 명령의 것이 아니다", launch.hand_over("W-1", A, os.getpid(), wrote.append))
        self.assertEqual((wrote, self.lock(), self.record()), ([], before, other))
        launch.job_path("W-1").unlink()
        self.assertIn("접수 기록이 이 명령의 것이 아니다", launch.hand_over("W-1", A, os.getpid(), wrote.append))
        launch.lock_path("W-1").unlink()
        self.assertIn("접수 슬롯이 이 명령의 것이 아니다", launch.hand_over("W-1", A, os.getpid(), wrote.append))
        self.assertEqual(wrote, [])

    def test_a_handover_that_cannot_check_the_slot_writes_nothing(self) -> None:
        self.put_lock(os.getppid(), job_id=A)
        accepted = self.starting(A, pid=os.getppid())
        before = self.lock()
        wrote: list[object] = []
        with launch.SlotGuard("W-1"):
            self.assertIn("슬롯을 확인하지 못했다", launch.hand_over("W-1", A, os.getpid(), wrote.append))
        self.assertEqual((wrote, self.lock(), self.record()), ([], before, accepted))

    def test_without_file_locks_the_handover_checks_the_same_things_unguarded(self) -> None:
        """파일 잠금이 없는 환경 — 이 세계에서 아무도 보호 잠금을 쥔 적이 없다. 걸린 슬롯을 아무도 회수하지 않으므로 구간 없이
        같은 확인으로 이어받는다."""
        self.put_lock(os.getppid(), job_id=A)
        self.starting(A, pid=os.getppid())
        wrote: list[object] = []
        no_locks = (("fcntl 없음", mock.patch.object(launch, "fcntl", None)),
                    ("flock 미지원", mock.patch.object(launch.fcntl, "flock",
                                                    side_effect=OSError(errno.ENOTSUP, "Operation not supported"))))
        for label, patcher in no_locks:
            with self.subTest(label), patcher:
                self.assertIsNone(launch.hand_over("W-1", A, os.getpid(), self.engine_first_write(A, os.getpid())))
                self.assertIn("접수 슬롯이 이 명령의 것이 아니다", launch.hand_over("W-1", B, os.getpid(), wrote.append))
                self.assertEqual((self.lock()["engine_pid"], self.record()["status"], wrote), (os.getpid(), "running", []))

    def test_the_front_desk_links_the_engine_to_the_slot_right_after_starting_it(self) -> None:
        script = ("import json,os,sys,time;"
                  f"p=os.path.join({str(self.root)!r},'W-1','job.lock');"
                  "ok=False\n"
                  "for _ in range(300):\n"
                  "    b=json.load(open(p,encoding='utf-8'))\n"
                  "    ok=b.get('engine_pid')==os.getpid() and b.get('pid')==int(os.environ['AIROI_LAB_LAUNCH_PID'])\n"
                  "    if ok: break\n"
                  "    time.sleep(0.01)\n"
                  "sys.stderr.write('linked '+str(ok)+'\\n'); sys.exit(1)")
        code, err = self.run_launch(["advance", "--world", "W-1"], script)
        self.assertEqual(code, 1)
        self.assertIn("linked True", err)
        self.assertIsNone(self.lock())                                   # 엔진이 끝난 것을 확인한 뒤 놓았다


class GuardFailure(SlotCase):
    """PR #380 리뷰 5차 P2 — 보호 잠금을 **이번 호출만** 얻지 못한 참여자가 보호 없이 읽고 쓰지 않는다.

    전에는 잠금 파일을 열거나 잠그다 난 오류를 전부 「이 환경에는 파일 잠금이 없다」로 봤다. 그 상태의 인계는 구간 없이 슬롯과
    접수 기록을 읽고 썼는데, 잠금이 되는 환경에서 한 번 난 오류(`EIO` · `ENOLCK`)라면 다른 명령은 잠금을 쥐고 죽은 슬롯을
    회수할 수 있었다 — A 가 읽은 뒤 B 가 회수 · 접수하고, A 가 슬롯과 접수 기록을 A 로 되돌렸다.
    """

    TRANSIENT = (("EIO", errno.EIO), ("ENOLCK", errno.ENOLCK), ("EINTR", errno.EINTR))

    def dead_front_desk(self) -> dict:
        """리뷰의 출발 상태 — 창구 A 가 (보호 잠금을 쥐고) 접수한 뒤, 엔진 PID 를 잇기 전에 죽었다."""
        self.assertIsNone(launch.acquire_slot("W-1", A, "compare"))
        self.put_lock(DEAD_PID, job_id=A)
        return self.starting(A)

    def test_a_handover_that_fails_to_lock_refuses_before_reading_or_writing(self) -> None:
        """리뷰의 반례 — A 엔진의 잠금에만 오류를 주입한다. A 는 아무것도 읽지도 쓰지도 않고 거절하고, 그 뒤 B 가 진짜 잠금으로
        죽은 슬롯을 회수 · 접수해도 뒤늦은 A 가 그것을 되돌리지 못한다."""
        for label, code in self.TRANSIENT:
            with self.subTest(label):
                launch.lock_path("W-1").unlink(missing_ok=True)
                accepted = self.dead_front_desk()
                before = self.lock()
                wrote: list[object] = []
                self.at_step("handover-verified", lambda: self.fail("보호 잠금 없이 확인 단계를 지났다"))
                faults = self.failing_flock(code)
                refused = launch.hand_over("W-1", A, os.getpid(), wrote.append)
                self.assertIn("보호 잠금을 얻지 못해 슬롯을 확인하지 못했다", refused)
                self.assertIn(label, refused)                                        # 무슨 오류였는지 사유에 남는다
                self.assertGreater(faults["raised"], 1)                              # 한 번에 포기하지 않고 다시 시도했다
                self.assertEqual((wrote, self.lock(), self.record(), self.fired), ([], before, accepted, []))
                faults["on"] = False                                                 # B 의 호출은 진짜 잠금을 얻는다
                self.assertIsNone(launch.acquire_slot("W-1", B, "advance"))
                accepted_b = self.starting(B, pid=os.getpid(), command="advance")
                lock_b = self.lock()
                faults["on"] = True                                                  # 뒤늦은 A — 여전히 잠금을 못 얻는다
                self.assertIn("슬롯을 확인하지 못했다", launch.hand_over("W-1", A, os.getpid(), wrote.append))
                faults["on"] = False                                                 # 잠금을 얻어도 이제는 남의 슬롯이다
                self.assertIn("접수 슬롯이 이 명령의 것이 아니다", launch.hand_over("W-1", A, os.getpid(), wrote.append))
                self.assertEqual((wrote, self.lock(), self.record()), ([], lock_b, accepted_b))   # B 의 슬롯 · 접수 기록 그대로다
                launch.release_slot("W-1", B)

    def test_a_lock_error_that_clears_is_retried_and_the_handover_stays_guarded(self) -> None:
        """오류가 한 번 나고 그치면 다시 시도해 보호 잠금을 쥔 채로 이어받는다 — 그 도중의 B 는 구간 밖에서 거절된다."""
        for label, code in self.TRANSIENT:
            with self.subTest(label):
                launch.lock_path("W-1").unlink(missing_ok=True)
                self.dead_front_desk()
                seen: dict[str, object] = {}

                def intrude() -> None:
                    seen["b"] = launch.acquire_slot("W-1", B, "advance")
                    seen["lock"], seen["record"] = self.lock(), self.record()

                self.at_step("handover-verified", intrude)
                faults = self.failing_flock(code, times=1)
                self.assertIsNone(launch.hand_over("W-1", A, os.getpid(), self.engine_first_write(A, os.getpid())))
                self.assertEqual((faults["raised"], self.fired), (1, ["handover-verified"]))
                self.assertIn("접수 판단이 다른 명령에 붙잡혀 있다", seen["b"])
                self.assertEqual((seen["lock"]["job_id"], seen["record"]["job_id"], seen["record"]["status"]), (A, A, "starting"))
                self.assertEqual((self.lock()["job_id"], self.lock()["engine_pid"]), (A, os.getpid()))
                self.assertEqual((self.record()["job_id"], self.record()["status"]), (A, "running"))

    def test_a_no_locks_answer_in_a_world_where_locks_have_worked_is_not_believed(self) -> None:
        """미지원 경로의 전제(걸린 슬롯을 아무도 회수하지 않는다)는 모든 참여자가 잠금을 못 쓸 때만 성립한다. 누가 보호 잠금을
        쥔 적이 있는 세계에서 「잠금이 없다」는 답을 받은 참여자는 보호 없이 가지 않는다."""
        no_locks = (("fcntl 없음", lambda: mock.patch.object(launch, "fcntl", None)),
                    ("flock 미지원", lambda: mock.patch.object(launch.fcntl, "flock",
                                                            side_effect=OSError(errno.ENOTSUP, "Operation not supported"))))
        for label, patch in no_locks:
            with self.subTest(label):
                launch.lock_path("W-1").unlink(missing_ok=True)
                accepted = self.dead_front_desk()                                    # 창구 A 는 보호 잠금을 쥐고 접수했다
                before = self.lock()
                wrote: list[object] = []
                with patch():
                    with launch.SlotGuard("W-1", make=False) as guard:
                        self.assertEqual(guard.state, "failed")
                        self.assertIn("파일 잠금이 동작한 적이 있는데", guard.error)
                    refused = launch.hand_over("W-1", A, os.getpid(), wrote.append)
                    self.assertIn("보호 잠금을 얻지 못해 슬롯을 확인하지 못했다", refused)
                    self.assertEqual((wrote, self.lock(), self.record()), ([], before, accepted))
                    # 접수도 마찬가지다 — 죽은 슬롯을 회수하지 않고, 빈자리여도 잡지 않는다
                    self.assertIn("보호 없이 접수하지 않는다", launch.acquire_slot("W-1", B, "advance"))
                    self.assertEqual(self.lock(), before)
                    launch.lock_path("W-1").unlink()
                    self.assertIn("보호 없이 접수하지 않는다", launch.acquire_slot("W-1", B, "advance"))
                    self.assertIsNone(self.lock())

    def test_an_acceptance_that_fails_to_lock_takes_nothing_and_a_cleared_error_is_retried(self) -> None:
        for label, code in self.TRANSIENT:
            with self.subTest(label):
                world = f"W-{label}"
                faults = self.failing_flock(code)
                refused = launch.acquire_slot(world, A, "compare")
                self.assertIn("보호 잠금을 얻지 못했다", refused)
                self.assertIn(label, refused)
                self.assertIsNone(self.lock(world))                                  # 빈자리여도 잡지 않았다
                self.assertEqual([p.name for p in (self.root / world).iterdir()], [launch.GUARD_NAME])   # 임시 파일도 남지 않는다
                self.put_lock(DEAD_PID, world=world)
                self.assertIn("보호 잠금을 얻지 못했다", launch.acquire_slot(world, A, "compare"))
                self.assertEqual(self.lock(world)["job_id"], "dead000000000000")     # 죽은 슬롯도 회수하지 않았다
                faults.update(on=True, left=1, raised=0)                             # 한 번 나고 그치는 오류
                self.assertIsNone(launch.acquire_slot(world, A, "compare"))
                self.assertEqual((faults["raised"], self.lock(world)["job_id"]), (1, A))
                faults["on"] = False

    def test_the_owner_still_releases_its_slot_when_the_lock_fails(self) -> None:
        """놓기는 다르다 — 살아 있는 소유자의 슬롯은 남이 바꾸지 못하므로 보호 잠금을 못 얻어도 놓는다(못 놓으면 세계가 막힌다)."""
        self.assertIsNone(launch.acquire_slot("W-1", A, "compare"))
        self.failing_flock(errno.EIO)
        launch.release_slot("W-1", B)
        self.assertEqual(self.lock()["job_id"], A)                                   # 남의 슬롯은 여전히 놓지 못한다
        launch.release_slot("W-1", A)
        self.assertIsNone(self.lock())

    def test_the_guard_says_why_it_failed_and_does_not_wait_for_a_world_that_is_not_there(self) -> None:
        with mock.patch.object(launch.os, "open", side_effect=PermissionError(errno.EACCES, "Permission denied")), \
                launch.SlotGuard("W-1") as denied:
            self.assertEqual(denied.state, "failed")                                 # 잠금 파일을 못 연 것은 「잠금이 없는 환경」이 아니다
            self.assertIn("EACCES", denied.error)
        with mock.patch.object(launch, "GUARD_WAIT_S", 30.0), launch.SlotGuard("W-none", make=False) as absent:
            self.assertEqual(absent.state, "failed")                                 # 기다리지 않고 바로 답한다
            self.assertIn("ENOENT", absent.error)
        self.assertFalse((self.root / "W-none").exists())


class UnsettledBeforeAcceptance(LaunchCase):
    """PR #381 4차 리뷰 P2 — 새 접수는 앞 명령의 「적용 불명」을 덮기 전에 보류 기록으로 옮기고, 못 옮기면 접수하지 않는다.

    전에는 창구가 접수 기록을 먼저 써서, 진행 기록에만 남아 있던 「본선을 바꾸기 시작했는데 저장됐는지 모른다」가 사라졌다.
    """

    ENGINE = "import sys; sys.stderr.write('엔진이 떴다\\n'); sys.exit(1)"

    def unsettled_record(self, **progress) -> dict:
        body = {"lab": launch.LAB, "world_id": "W-1", "job_id": "old0old0old0old0", "command": "cycle", "status": "failed",
                "args": {"from_step": 3, "strategy": "S3"},
                "progress": {"main_line": "changing", "held": False, "apply_state": {"state": "unknown", "reason": "저장 전에 멈췄다"},
                             "main_line_check": {"state": "unknown", "reason": "본선에 실행 기록이 없어 대조하지 못했다"}, **progress}}
        launch.write_job(launch.job_path("W-1"), body)
        return body

    def hold(self) -> dict | None:
        return launch.read_job(launch.hold_path("W-1"))

    def test_the_unknown_is_moved_to_a_hold_record_before_the_accepted_record_replaces_it(self) -> None:
        old = self.unsettled_record()
        code, err = self.run_launch(["cycle", "--world", "W-1", "--from-step", "3", "--strategy", "S3"], self.ENGINE)
        self.assertEqual(code, 1)
        self.assertIn("엔진이 떴다", err)                                    # 접수는 됐다 — 막는 것은 엔진의 본선 확인이다
        self.assertNotEqual(self.job()["job_id"], old["job_id"])              # 진행 기록은 새 명령의 것이 됐고
        hold = self.hold()                                                    # 앞 명령의 불명은 보류 기록에 남았다
        self.assertEqual((hold["status"], hold["by"], hold["carried_from"]),
                         ("held", {"job_id": old["job_id"], "command": "cycle", "args": old["args"]}, "job.json"))
        self.assertEqual(hold["main_line"], old["progress"]["main_line_check"])
        self.assertIn(launch.MAIN_LINE_UNSAVED, hold["reason"])
        self.assertEqual(hold["release"], launch.HOLD_RELEASE)

    def test_when_it_cannot_be_moved_nothing_is_accepted_and_the_old_record_stays(self) -> None:
        old = self.unsettled_record()
        real_write = launch.write_job

        def write(path: Path, body: dict) -> None:
            if path.name == launch.HOLD_NAME:
                raise OSError(28, "No space left on device")
            real_write(path, body)

        with mock.patch.object(launch, "write_job", write):
            code, err = self.run_launch(["cycle", "--world", "W-1", "--from-step", "3", "--strategy", "S3"], self.ENGINE)
        self.assertEqual(code, launch.REFUSED_EXIT)
        self.assertIn("보류 기록에 옮기지 못해 접수하지 않는다", err)
        self.assertNotIn("엔진이 떴다", err)
        self.assertEqual(self.job(), old)                                     # 앞 명령의 기록 그대로다 — 화면은 이것을 읽어 버튼을 잠근다
        self.assertIsNone(self.hold())
        self.assertFalse(launch.lock_path("W-1").exists())                    # 슬롯은 놓았다

    def test_an_existing_hold_record_is_never_overwritten_and_a_settled_record_is_not_held(self) -> None:
        self.unsettled_record()
        launch.hold_path("W-1").write_text("{ 깨진 보류 기록", encoding="utf-8")   # 읽지 못하는 보류 기록도 보류다 — 그대로 둔다
        self.assertIsNone(launch.keep_unsettled("W-1"))
        self.assertEqual(launch.hold_path("W-1").read_text(encoding="utf-8"), "{ 깨진 보류 기록")
        launch.hold_path("W-1").unlink()
        for settled in ({"apply_state": {"state": "applied", "step": 4}}, {"apply_state": {"state": "not_applied"}},
                        {"main_line": "unchanged"}, {"main_line": "saved"}):
            with self.subTest(settled=settled):
                self.unsettled_record(**settled)
                self.assertIsNone(launch.keep_unsettled("W-1"))
                self.assertIsNone(self.hold())
        launch.job_path("W-1").unlink()
        self.assertIsNone(launch.keep_unsettled("W-1"))                       # 진행 기록이 없는 세계
        self.assertIsNone(launch.keep_unsettled("W-none"))
        self.assertFalse((self.root / "W-none").exists())


class RelayFailure(SlotCase):
    """PR #380 리뷰 4차 P2 — 출력 전달이 실패해도 살아 있는 엔진의 슬롯을 놓지 않는다."""

    class Broken(io.StringIO):
        def write(self, text: str) -> int:   # 창구의 표준 오류가 닫혔다
            raise BrokenPipeError(32, "Broken pipe")

    def engine(self, exit_code: int) -> str:
        """엔진 대역 — 자기 PID 로 ``running`` 을 남기고, 한 줄을 내보낸 뒤에도 슬롯이 그대로인지 적어 두고 끝난다."""
        return ("import json,os,sys,time;"
                f"root=os.path.join({str(self.root)!r},'W-1');"
                "p=os.path.join(root,'job.json');"
                "b=json.load(open(p,encoding='utf-8'));"
                "b.update(status='running',pid=os.getpid());"
                "json.dump(b,open(p,'w',encoding='utf-8'));"
                "sys.stderr.write('첫 줄\\n'); sys.stderr.flush();"
                "time.sleep(0.4);"
                "held=os.path.exists(os.path.join(root,'job.lock')) and json.load(open(os.path.join(root,'job.lock'),encoding='utf-8'))['job_id']==b['job_id'];"
                "open(os.path.join(root,'seen.txt'),'w').write('held' if held else 'released');"
                "sys.stderr.write('마지막 줄 — 엔진의 사유\\n');"
                f"sys.exit({exit_code})")

    def test_a_broken_output_pipe_does_not_release_the_slot_of_a_live_engine(self) -> None:
        """리뷰의 반례 — 전에는 전달 중의 `BrokenPipeError` 가 창구를 `finally` 로 보내 엔진이 살아 있는데 슬롯을 놓았다."""
        with contextlib.redirect_stderr(self.Broken()):
            code = launch.launch(["advance", "--world", "W-1"], child=child(self.engine(1)))
        self.assertEqual(code, 1)                                         # 엔진이 끝날 때까지 기다렸다
        self.assertEqual((self.root / "W-1" / "seen.txt").read_text(), "held")   # 전달이 깨진 뒤에도 슬롯은 엔진의 명령 것이었다
        body = self.job()
        self.assertEqual((body["status"], body["closed_by"]), ("failed", "lab_launch"))
        self.assertIn("마지막 줄 — 엔진의 사유", body["error"])            # 전달은 못 했어도 끝부분은 읽어 기록에 남겼다
        self.assertIsNone(self.lock())                                    # 끝난 것을 확인한 뒤에는 놓는다
        self.assertIsNone(launch.acquire_slot("W-1", B, "compare"))

    def test_relay_reads_to_the_end_and_never_raises(self) -> None:
        class Lines:
            def __init__(self, lines, fail_at=None):
                self.lines, self.fail_at, self.closed = lines, fail_at, False

            def __iter__(self):
                for i, line in enumerate(self.lines):
                    if i == self.fail_at:
                        raise OSError(5, "Input/output error")
                    yield line

            def close(self):
                self.closed = True

        process = mock.Mock(stderr=Lines(["하나\n", "둘\n", "셋\n"]))
        with contextlib.redirect_stderr(self.Broken()):
            self.assertEqual(launch._relay(process), "하나\n둘\n셋\n")
        broken = Lines(["하나\n", "둘\n"], fail_at=1)
        out = io.StringIO()
        with contextlib.redirect_stderr(out):
            self.assertEqual(launch._relay(mock.Mock(stderr=broken)), "하나\n")
        self.assertEqual((out.getvalue(), broken.closed), ("하나\n", True))

    def test_the_slot_is_kept_when_the_front_desk_leaves_while_the_engine_is_alive(self) -> None:
        """창구가 예외로 빠져나가도(끊김 등) 띄운 엔진이 살아 있으면 슬롯을 놓지 않는다 — 슬롯에는 엔진 PID 가 이어져 있다."""
        started: list = []
        real = launch.subprocess.Popen

        def popen(*args, **kwargs):
            started.append(real(*args, **kwargs))
            return started[-1]

        script = "import sys,time; time.sleep(30)"
        with mock.patch.object(launch.subprocess, "Popen", popen), \
                mock.patch.object(launch, "_relay", side_effect=KeyboardInterrupt), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(KeyboardInterrupt):
                launch.launch(["advance", "--world", "W-1"], child=child(script))
        engine = started[0]
        try:
            self.assertIsNone(engine.poll())                              # 엔진은 아직 살아 있다
            lock = self.lock()
            self.assertEqual(lock["engine_pid"], engine.pid)              # 슬롯은 남아 있고 엔진에 이어져 있다
            self.assertEqual(self.job()["status"], "starting")            # 살아 있는 엔진의 기록을 창구가 닫지 않았다
        finally:
            engine.kill()
            engine.wait()
            if engine.stderr is not None:
                engine.stderr.close()
        # 엔진이 끝난 뒤 — 창구(이 시험 프로세스)가 살아 있는 동안은 여전히 창구의 슬롯이다.
        self.assertIn("다른 명령이 돌고 있다(advance", launch.acquire_slot("W-1", B, "compare"))
        # 창구까지 끝난 것으로 바꾸면(잠금 · 접수 기록의 창구 PID 가 죽은 PID) 다음 명령이 죽은 슬롯으로 회수한다.
        self.put_lock(DEAD_PID, job_id=lock["job_id"], command="advance", engine_pid=engine.pid)
        launch.write_job(launch.job_path("W-1"), {**self.job(), "pid": DEAD_PID})
        self.assertIsNone(launch.acquire_slot("W-1", B, "compare"))


if __name__ == "__main__":
    unittest.main()
