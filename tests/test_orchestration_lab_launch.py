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
        self.assertEqual([p.name for p in (self.root / "W-1").iterdir()], [launch.LOCK_NAME])   # 임시 파일을 남기지 않는다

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
        self.assertLessEqual(imported, {"__future__", "json", "os", "secrets", "subprocess", "sys", "time", "datetime", "pathlib", "typing"})


if __name__ == "__main__":
    unittest.main()
