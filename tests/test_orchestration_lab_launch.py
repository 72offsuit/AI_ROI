"""실험실 접수 창구 — `src/orchestration/lab_launch.py` (PR #380 리뷰 P2).

창구는 표준 라이브러리만 쓴다. 그래서 이 시험도 의존성 없이 돈다 — 엔진 자리에는 작은 파이썬 스크립트를 끼워 넣는다.
보는 것: 접수 기록이 엔진보다 먼저 남는가, 엔진이 끝 상태 없이 죽거나 거절했을 때 그 사유가 기록에 남는가, 돌고 있는 남의
기록을 덮어쓰지 않는가.
"""

from __future__ import annotations

import contextlib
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
        self.assertLessEqual(imported, {"__future__", "fcntl", "json", "os", "secrets", "subprocess", "sys", "time", "datetime", "pathlib",
                                        "typing"})


DEAD_PID = 2 ** 22 + 4321


class SlotExclusivity(LaunchCase):
    """PR #380 리뷰 3차 P2 — 접수 · 죽은 슬롯의 회수 · 놓기가 하나의 보호 구간 안에서 이루어진다.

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

    def put_lock(self, pid: int, job_id: str = "dead000000000000", command: str = "compare", world: str = "W-1") -> None:
        path = launch.lock_path(world)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"job_id": job_id, "pid": pid, "command": command}), encoding="utf-8")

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
                       ("flock 미지원", mock.patch.object(launch.fcntl, "flock", side_effect=OSError(45, "Operation not supported"))))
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
            self.assertEqual(again.state, "held")
        with mock.patch.object(launch, "fcntl", None), launch.SlotGuard("W-1") as none:
            self.assertEqual(none.state, "unsupported")


if __name__ == "__main__":
    unittest.main()
