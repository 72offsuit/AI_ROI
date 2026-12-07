"""실험실 엔진 — `src/orchestration/lab.py`.

입력 검사 · 기록 · 진행 기록(job)은 시뮬레이터 없이 본다. 세계를 실제로 만드는 통합 시험은 의존성(pandas · pyarrow)이
있을 때만 돈다 — 작은 세계(120명 · 60일)를 만들고 처치 없이 하루 진행한다. 저장 모델이 필요한 `compare` 는 여기서 돌리지
않는다(모델 묶음은 저장소에 없다).
"""

import argparse
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HAS_DEPS = all(importlib.util.find_spec(name) is not None for name in ("pandas", "yaml"))

if HAS_DEPS:
    from src.orchestration import lab


def args(**values):
    base = dict(strategies=None, strategy=None, arms=None, budget_krw=None, rule_min_days=28, rule_max_days=90,
                rule_min_orders=2, rule_action="T3", note=None)
    return argparse.Namespace(**{**base, **values})


@unittest.skipUnless(HAS_DEPS, "pandas · PyYAML 이 없다 — 실행 루프를 불러올 수 없다")
class Conditions(unittest.TestCase):
    def test_compare_needs_two_known_strategies(self):
        parsed = lab.parse_conditions(args(strategies="S0,S5,S5,RULE"), single=False)
        self.assertEqual(parsed["strategies"], ["S0", "S5", "RULE"])
        self.assertEqual(parsed["arms"], ["T1", "T2", "T3", "T4"])
        self.assertEqual(parsed["budget"], {"mode": "c_rule", "krw": None})
        self.assertEqual(parsed["rule"]["action"], "T3")
        for bad in ("S5", "", "S0,S9", "S0,rule"):
            with self.subTest(strategies=bad), self.assertRaises(lab.LabError):
                lab.parse_conditions(args(strategies=bad), single=False)

    def test_rule_values_are_only_read_when_rule_is_selected(self):
        self.assertIsNone(lab.parse_conditions(args(strategies="S0,S1", rule_min_days=99, rule_max_days=1), single=False)["rule"])
        with self.assertRaises(lab.LabError):
            lab.parse_conditions(args(strategies="S0,RULE", rule_min_days=99, rule_max_days=1), single=False)
        with self.assertRaises(lab.LabError):
            lab.parse_conditions(args(strategies="S0,RULE", rule_action="T0"), single=False)

    def test_churn_model_is_one_of_the_two_and_defaults_to_the_saved_model(self):
        self.assertEqual(lab.parse_conditions(args(strategy="S2"), single=True)["churn_model"], "hist_gb")
        self.assertEqual(lab.parse_conditions(args(strategy="S2", churn_model="lstm"), single=True)["churn_model"], "lstm")
        with self.assertRaises(lab.LabError):
            lab.parse_conditions(args(strategy="S2", churn_model="xgboost"), single=True)

    def test_schedule_text_is_parsed_in_order_and_refused_when_out_of_range(self):
        self.assertEqual(lab.parse_schedule("30:,60:S1, 60:S5 ,14:none"), [(30, None), (60, "S1"), (60, "S5"), (14, None)])
        for bad in ("", " , ", "x:S1", "30:S0", "30:S9", "0:S1", "999:S1", ",".join(["1:"] * (lab.MAX_SCHEDULE_STEPS + 1))):
            with self.subTest(steps=bad), self.assertRaises(lab.LabError):
                lab.parse_schedule(bad)

    def test_arms_and_budget_are_refused_not_repaired(self):
        self.assertEqual(lab.parse_conditions(args(strategy="S5", arms="T4,T1", budget_krw=500000), single=True)["budget"],
                         {"mode": "explicit", "krw": 500000})
        for bad in (dict(arms="T0"), dict(arms="T1,T7"), dict(budget_krw=0), dict(budget_krw=-5)):
            with self.subTest(**bad), self.assertRaises(lab.LabError):
                lab.parse_conditions(args(strategy="S5", **bad), single=True)


@unittest.skipUnless(HAS_DEPS, "pandas · PyYAML 이 없다 — 실행 루프를 불러올 수 없다")
class Records(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"AIROI_LAB_RESULTS": str(Path(self.tmp.name) / "results"),
                                               "AIROI_LAB_DATA": str(Path(self.tmp.name) / "data")})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_world_id_cannot_leave_the_lab_folder(self):
        for bad in ("", "../x", "a/b", "W 1", "W.1"):
            with self.subTest(world=bad), self.assertRaises(lab.LabError):
                lab.world_dir(bad)
        self.assertEqual(lab.world_dir("W-1").parent, lab.results_root())

    def test_reserved_seeds_and_ranges_stop_before_the_simulator_is_called(self):
        create = dict(command="create", customers=1000, seed=7, warmup_days=312, name=None, world="W-x", models=None)
        with mock.patch.object(lab.sim, "init") as init:
            for change in (dict(seed=20260910), dict(seed=20260911), dict(customers=50), dict(customers=50000),
                           dict(warmup_days=10), dict(warmup_days=5000)):
                with self.subTest(**change), self.assertRaises(lab.LabError):
                    lab.cmd_create(argparse.Namespace(**{**create, **change}))
            init.assert_not_called()
        self.assertFalse((lab.results_root() / "W-x").exists(), "거절한 요청이 기록을 남겼다")

    def test_metric_record_never_turns_a_missing_value_into_a_number(self):
        self.assertEqual(lab.metric_record({}, "revenue")["status"], "not_run")
        self.assertIsNone(lab.metric_record({}, "revenue")["value"])
        self.assertIsNone(lab.ok_value({"status": "not_run", "value": 0}))
        self.assertEqual(lab.ok_value({"status": "ok", "value": 0}), 0.0)  # 측정된 0 은 값이다

    def test_job_refuses_a_second_command_while_one_is_running_and_takes_over_a_dead_one(self):
        lab.world_dir("W-j").mkdir(parents=True)
        first = lab.Job("W-j", "compare", {})
        with self.assertRaises(lab.LabError):
            lab.Job("W-j", "advance", {})
        first.finish("done")
        lab.Job("W-j", "advance", {}).finish("failed", "사유")
        body = json.loads((lab.world_dir("W-j") / "job.json").read_text(encoding="utf-8"))
        self.assertEqual((body["status"], body["error"]), ("failed", "사유"))
        # 죽은 프로세스가 남긴 잠금 · running 기록은 이어서 쓴다
        body.update(status="running", pid=2 ** 22 + 12345)
        (lab.world_dir("W-j") / "job.json").write_text(json.dumps(body), encoding="utf-8")
        lab.lab_launch.lock_path("W-j").write_text(json.dumps({"job_id": "0" * 16, "pid": 2 ** 22 + 12345, "command": "advance"}),
                                                  encoding="utf-8")
        lab.Job("W-j", "compare", {}).finish("done")
        self.assertFalse(lab.lab_launch.lock_path("W-j").exists())   # 끝낸 명령은 슬롯을 놓는다

    def test_job_continues_only_the_record_of_its_own_command(self):
        """PR #380 리뷰 P2 — 창구가 쓴 접수 기록을 이어받되, 명령 식별자가 같을 때만이다. 남의 기록은 덮어쓰지 않는다."""
        path = lab.world_dir("W-a") / "job.json"
        launcher = os.getppid()   # 살아 있는 다른 프로세스 = 창구
        accepted = {"status": "starting", "pid": launcher, "command": "compare", "job_id": "a" * 16,
                    "accepted_at": "2026-12-06T20:00:00+09:00"}
        lab.lab_launch.write_job(path, accepted)
        lab.lab_launch.lock_path("W-a").write_text(json.dumps({"job_id": "a" * 16, "pid": launcher, "command": "compare"}),
                                                  encoding="utf-8")
        with self.assertRaises(lab.LabError):   # 창구 없이 온 명령에게는 슬롯이 잡혀 있다
            lab.Job("W-a", "compare", {})
        with mock.patch.dict(os.environ, {lab.lab_launch.LAUNCH_PID_ENV: str(launcher), lab.lab_launch.JOB_ID_ENV: "b" * 16}), \
                self.assertRaises(lab.LabError) as caught:   # 창구는 있지만 접수 기록이 다른 명령의 것이다
            lab.Job("W-a", "compare", {})
        self.assertIn("이 명령의 것이 아니다", str(caught.exception))
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), accepted)
        with mock.patch.dict(os.environ, {lab.lab_launch.LAUNCH_PID_ENV: str(launcher), lab.lab_launch.JOB_ID_ENV: "a" * 16}):
            job = lab.Job("W-a", "compare", {"days": 42})
        body = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((body["status"], body["pid"], body["job_id"], body["accepted_at"]),
                         ("running", os.getpid(), "a" * 16, accepted["accepted_at"]))
        job.progress(kind="compare", done=["S0"])
        job.progress(current="S1")
        job.finish("failed", "사유")
        body = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(body["progress"], {"kind": "compare", "done": ["S0"], "current": "S1"})
        self.assertTrue(lab.lab_launch.lock_path("W-a").exists())   # 슬롯은 창구의 것이다 — 엔진이 놓지 않는다

    def test_a_late_engine_refuses_when_another_command_took_the_slot(self):
        """PR #380 리뷰 4차 P2 — 창구 A 가 죽은 사이 B 가 슬롯을 회수했다. 뒤늦게 이어받으러 온 엔진 A 는 아무것도 쓰지 않고
        멈추고, 엔진 B 의 인수는 통과한다. 전에는 A 가 미리 읽어 둔 ID 로 지나가 B 의 접수 기록을 ``running A`` 로 덮었다."""
        launch, dead = lab.lab_launch, 2 ** 22 + 2222
        path = lab.world_dir("W-h") / "job.json"
        launch.write_job(path, {"status": "starting", "pid": dead, "command": "compare", "job_id": "a" * 16})
        launch.lock_path("W-h").write_text(json.dumps({"job_id": "a" * 16, "pid": dead, "command": "compare"}), encoding="utf-8")
        self.assertIsNone(launch.acquire_slot("W-h", "b" * 16, "advance"))     # 슬롯에 살아 있는 것이 없다 — B 가 회수한다
        accepted_b = {"status": "starting", "pid": os.getpid(), "command": "advance", "job_id": "b" * 16,
                      "accepted_at": "2026-12-07T05:00:00+09:00"}
        launch.write_job(path, accepted_b)
        lock_b = launch.read_job(launch.lock_path("W-h"))
        with mock.patch.dict(os.environ, {launch.LAUNCH_PID_ENV: str(dead), launch.JOB_ID_ENV: "a" * 16}), \
                self.assertRaises(lab.LabError) as caught:
            lab.Job("W-h", "compare", {})
        self.assertIn("접수 슬롯이 이 명령의 것이 아니다", str(caught.exception))
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), accepted_b)      # B 의 접수 기록 그대로다
        self.assertEqual(launch.read_job(launch.lock_path("W-h")), lock_b)              # 슬롯에도 손대지 않았다
        with mock.patch.dict(os.environ, {launch.LAUNCH_PID_ENV: str(os.getpid()), launch.JOB_ID_ENV: "b" * 16}):
            job = lab.Job("W-h", "advance", {})
        body = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((body["status"], body["pid"], body["job_id"], body["accepted_at"]),
                         ("running", os.getpid(), "b" * 16, accepted_b["accepted_at"]))
        self.assertEqual(launch.read_job(launch.lock_path("W-h"))["engine_pid"], os.getpid())   # 슬롯에 엔진이 이어졌다
        job.finish("done")
        self.assertTrue(launch.lock_path("W-h").exists())                               # 슬롯은 창구가 놓는다

    def test_no_command_takes_the_slot_while_an_engine_is_taking_over(self):
        """PR #380 리뷰 4차 P2 — 창구가 죽은 뒤 엔진 A 가 이어받는 **도중에** B 가 접수를 시도한다(끼어드는 자리로 순서를 강제).
        B 는 거절되고, 잠금과 진행 기록은 같은 명령(A)의 것으로 남는다 — `job.lock=B` · `job.json=A` 가 되지 않는다."""
        launch, dead = lab.lab_launch, 2 ** 22 + 3333
        path = lab.world_dir("W-g") / "job.json"
        launch.write_job(path, {"status": "starting", "pid": dead, "command": "compare", "job_id": "a" * 16})
        launch.lock_path("W-g").write_text(json.dumps({"job_id": "a" * 16, "pid": dead, "command": "compare"}), encoding="utf-8")
        seen = {}

        def step(name):
            if name == "handover-verified" and "b" not in seen:
                seen["b"] = launch.acquire_slot("W-g", "b" * 16, "advance")
                seen["record"] = json.loads(path.read_text(encoding="utf-8"))

        with mock.patch.object(launch, "_STEP", step), mock.patch.object(launch, "GUARD_WAIT_S", 0.05), \
                mock.patch.dict(os.environ, {launch.LAUNCH_PID_ENV: str(dead), launch.JOB_ID_ENV: "a" * 16}):
            job = lab.Job("W-g", "compare", {})
        self.assertIn("접수 판단이 다른 명령에 붙잡혀 있다", seen["b"])
        self.assertEqual((seen["record"]["job_id"], seen["record"]["status"]), ("a" * 16, "starting"))
        lock, body = launch.read_job(launch.lock_path("W-g")), json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((lock["job_id"], lock["engine_pid"]), ("a" * 16, os.getpid()))
        self.assertEqual((body["job_id"], body["status"], body["pid"]), ("a" * 16, "running", os.getpid()))
        self.assertIn("엔진이 아직 돌고 있다", launch.acquire_slot("W-g", "b" * 16, "advance"))   # 그 뒤의 접수도 살아 있는 엔진을 본다
        job.finish("done")

    def test_an_engine_that_cannot_get_the_guard_lock_takes_over_nothing(self):
        """PR #380 리뷰 5차 P2 — 창구가 죽은 뒤 엔진 A 의 보호 잠금에만 오류(`ENOLCK`)가 난다. 전에는 그것을 「잠금이 없는 환경」으로
        보고 구간 없이 이어받아, 그 사이 진짜 잠금으로 접수한 B 의 슬롯과 접수 기록을 A 로 되돌렸다. 이제 A 는 쓰기 전에 멈춘다."""
        import errno

        launch, dead = lab.lab_launch, 2 ** 22 + 4444
        path = lab.world_dir("W-k") / "job.json"
        self.assertIsNone(launch.acquire_slot("W-k", "a" * 16, "compare"))              # 창구 A 는 보호 잠금을 쥐고 접수했다
        accepted = {"status": "starting", "pid": dead, "command": "compare", "job_id": "a" * 16}
        launch.write_job(path, accepted)
        launch.lock_path("W-k").write_text(json.dumps({"job_id": "a" * 16, "pid": dead, "command": "compare"}), encoding="utf-8")
        lock_a = launch.read_job(launch.lock_path("W-k"))
        real, failing = launch.fcntl.flock, {"on": True}

        def flock(fd, operation):
            if failing["on"] and operation != launch.fcntl.LOCK_UN:
                raise OSError(errno.ENOLCK, os.strerror(errno.ENOLCK))
            real(fd, operation)

        with mock.patch.object(launch.fcntl, "flock", flock), mock.patch.object(launch, "GUARD_WAIT_S", 0.05):
            with mock.patch.dict(os.environ, {launch.LAUNCH_PID_ENV: str(dead), launch.JOB_ID_ENV: "a" * 16}), \
                    self.assertRaises(lab.LabError) as caught:
                lab.Job("W-k", "compare", {})
            self.assertIn("보호 잠금을 얻지 못해 슬롯을 확인하지 못했다", str(caught.exception))
            self.assertEqual((json.loads(path.read_text(encoding="utf-8")), launch.read_job(launch.lock_path("W-k"))), (accepted, lock_a))
            failing["on"] = False                                                       # B 는 진짜 잠금으로 죽은 슬롯을 회수한다
            self.assertIsNone(launch.acquire_slot("W-k", "b" * 16, "advance"))
            accepted_b = {"status": "starting", "pid": os.getpid(), "command": "advance", "job_id": "b" * 16}
            launch.write_job(path, accepted_b)
            lock_b = launch.read_job(launch.lock_path("W-k"))
            failing["on"] = True                                                        # 뒤늦은 A — B 의 것을 되돌리지 못한다
            with mock.patch.dict(os.environ, {launch.LAUNCH_PID_ENV: str(dead), launch.JOB_ID_ENV: "a" * 16}), \
                    self.assertRaises(lab.LabError):
                lab.Job("W-k", "compare", {})
            self.assertEqual((json.loads(path.read_text(encoding="utf-8")), launch.read_job(launch.lock_path("W-k"))), (accepted_b, lock_b))

    def test_a_condition_that_stops_before_any_work_is_a_refusal_not_a_failure(self):
        """슬롯을 잡은 뒤 최신 세계 기록을 읽는다. 준비되지 않은 세계는 아무것도 하지 않고 거절로 남는다."""
        world = self._ready_world("W-n")
        world["status"] = "running"
        lab.write_json(lab.world_dir("W-n") / "world.json", world)
        import contextlib
        import io

        for argv in (["compare", "--world", "W-n", "--strategies", "S0,S1"], ["advance", "--world", "W-n", "--days", "5"],
                     ["schedule", "--world", "W-n", "--steps", "5:"]):
            with self.subTest(command=argv[0]), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(lab.main(argv), 2)
                job = json.loads((lab.world_dir("W-n") / "job.json").read_text(encoding="utf-8"))
                self.assertEqual((job["command"], job["status"]), (argv[0], "refused"))
                self.assertIn("준비 상태가 아니다", job["error"])
                self.assertFalse(lab.lab_launch.lock_path("W-n").exists())

    def test_each_comparison_attempt_gets_its_own_branch_folders(self):
        """PR #380 리뷰 P2 — 실패한 비교를 같은 조건으로 다시 돌려도 앞 시도의 폴더에 걸리지 않는다."""
        first, second = lab.new_attempt(), lab.new_attempt()
        self.assertNotEqual(first, second)
        a, b = lab.branch_root("W-b", 3, first, "S1"), lab.branch_root("W-b", 3, second, "S1")
        self.assertNotEqual(a, b)
        self.assertEqual(a.parent, lab.data_root() / "W-b" / "raw")
        self.assertTrue(a.name.startswith("step03-") and a.name.endswith("-S1"))
        # 실패한 시도의 폴더만 지운다 — 본선 · 다른 세계 · 세계 밖은 손대지 않는다
        main = lab.data_root() / "W-b" / "raw" / "main"
        other = lab.data_root() / "W-other" / "raw" / "step00-x-S0"
        for folder in (a, b, main, other):
            folder.mkdir(parents=True)
            (folder / "part").write_text("x", encoding="utf-8")
        report = lab.remove_branches("W-b", [a, main, other, lab.data_root() / "W-b" / "raw" / "step99-없음-S0"])
        self.assertEqual(report["removed"], 1)
        self.assertEqual(len(report["not_removed"]), 2)
        self.assertFalse(a.exists())
        self.assertTrue(b.exists() and main.exists() and other.exists())

    def _ready_world(self, world_id):
        world = {"lab": lab.LAB, "world_id": world_id, "status": "ready",
                 "timeline": {"start": "2025-01-01T00:00:00+09:00", "now": "2025-11-09T00:00:00+09:00"},
                 "state": {"state_id": "s", "main_root": str(lab.data_root() / world_id / "raw" / "main"), "main_run_id": "r"},
                 "config": {"seed": 7}, "steps": [{"index": 0, "kind": "create"}]}
        lab.write_json(lab.world_dir(world_id) / "world.json", world)
        return world

    def test_failed_comparison_leaves_no_step_cleans_its_folders_and_can_be_retried(self):
        """PR #380 리뷰 P2 — S0 분기가 끝난 뒤 S1 에서 실패. 단계는 늘지 않고, 같은 조건의 재시도가 성공한다."""
        from datetime import datetime, timedelta
        from types import SimpleNamespace

        self._ready_world("W-c")
        at = datetime(2025, 11, 9, tzinfo=lab.KST)
        point = {"main_root": Path(self.tmp.name), "at": at, "events": None, "scores": {}, "prediction": {}, "costs": {},
                 "cost_source": "시험", "budget": {"mode": "c_rule", "krw": None, "planning_krw": 1.0, "c_rule_krw": 1.0}, "eligible": [],
                 "models": {"path": "models/SP-x", "kinds": ["churn"], "trained_run": "SP-x"}}
        metric = {"status": "ok", "value": 1.0, "reason": None}
        fail_on = {"S1"}
        seen: list[Path] = []

        def restore(snapshot, output_root):
            if output_root.exists():
                raise RuntimeError(f"restore 는 빈 새 폴더가 필요하다: {output_root}")   # 공개 계약
            output_root.mkdir(parents=True)
            seen.append(output_root)
            if output_root.name.rsplit("-", 1)[1] in fail_on:
                raise RuntimeError("시험용 실패")

        patches = [
            mock.patch.object(lab, "_decision_point", return_value=point),
            mock.patch.object(lab.rs, "verify_event_run", return_value={}),
            mock.patch.object(lab.sim, "snapshot", return_value="snap"),
            mock.patch.object(lab.sim, "restore", side_effect=restore),
            mock.patch.object(lab.sim, "apply_treatment"),
            mock.patch.object(lab.sim, "discard_snapshot"),
            mock.patch.object(lab.sim, "advance", return_value=SimpleNamespace(end=at + timedelta(days=42), event_count=1, run_id="b")),
            mock.patch.object(lab, "window_metrics", return_value=({k: metric for k in ("revenue", "contribution_profit", "marketing_cost")}, None)),
            mock.patch.object(lab, "churn_rate_in", side_effect=lambda *a, **k: {"status": "not_run", "value": None, "reason": "시험", "outcomes": None}),
            mock.patch.object(lab, "plan_for", return_value={}),
            mock.patch.object(lab, "strategy_entry", side_effect=lambda strategy, *_: {"id": strategy, "name": strategy}),
        ]
        argv = ["compare", "--world", "W-c", "--strategies", "S0,S1"]
        import contextlib
        import io

        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            self.assertEqual(lab.main(argv), 1)
            job = json.loads((lab.world_dir("W-c") / "job.json").read_text(encoding="utf-8"))
            self.assertEqual((job["status"], job["progress"]["done"], job["progress"]["current"]), ("failed", ["S0"], "S1"))
            self.assertIs(job["progress"]["recorded"], False)
            self.assertEqual(job["progress"]["cleanup"], {"removed": 2, "not_removed": []})
            self.assertEqual(len(lab.read_world("W-c")["steps"]), 1)            # 단계는 늘지 않았다
            self.assertEqual([p.exists() for p in seen], [False, False])        # 이번 시도의 분기는 지웠다
            first_attempt = job["progress"]["attempt"]

            fail_on.clear()                                                     # 같은 조건으로 다시
            self.assertEqual(lab.main(argv), 0)
            world = lab.read_world("W-c")
            self.assertEqual([(s["index"], s["kind"]) for s in world["steps"]], [(0, "create"), (1, "compare")])
            self.assertNotEqual(world["steps"][1]["attempt"], first_attempt)
            self.assertEqual([r["status"] for r in world["steps"][1]["strategies"]], ["ok", "ok"])
            job = json.loads((lab.world_dir("W-c") / "job.json").read_text(encoding="utf-8"))
            self.assertEqual((job["status"], job["progress"]["done"], job["progress"]["recorded"]), ("done", ["S0", "S1"], True))
            self.assertTrue(all(p.exists() for p in seen[2:]))
            self.assertEqual(world["steps"][1]["models"]["trained_run"], "SP-x")   # 이 단계가 실제로 불러온 묶음의 출처

            # PR #380 리뷰 2차 — 비교를 세계 기록에 저장한 **뒤** 진행 기록 쓰기가 한 번 실패해도, 그 비교의 분기를 지우지 않는다
            real_progress, failed_once = lab.Job.progress, []

            def flaky(job_self, **fields):
                if fields.get("recorded") is True and not failed_once:
                    failed_once.append(True)
                    raise OSError("시험용 — 진행 기록 쓰기 실패")
                return real_progress(job_self, **fields)

            stack.enter_context(mock.patch.object(lab.Job, "progress", flaky))
            before = len(seen)
            self.assertEqual(lab.main(argv), 0)
            self.assertTrue(failed_once)
            world = lab.read_world("W-c")
            self.assertEqual([(s["index"], s["kind"]) for s in world["steps"]], [(0, "create"), (1, "compare"), (2, "compare")])
            self.assertTrue(all(p.exists() for p in seen[before:]), "저장한 비교의 분기 폴더가 지워졌다")
            job = json.loads((lab.world_dir("W-c") / "job.json").read_text(encoding="utf-8"))
            self.assertEqual((job["status"], job["progress"]["recorded"]), ("done", True))   # 단계 · 분기 · 진행 기록이 같은 말을 한다
            self.assertNotIn("cleanup", job["progress"])

    def test_schedule_failure_says_how_far_it_got(self):
        """PR #380 리뷰 P2 — 일정의 앞 구간이 이미 기록된 뒤 실패하면, 끝난 구간 · 세계의 시각 · 멈춘 자리가 진행 기록에 남는다."""
        self._ready_world("W-s")
        calls = []

        def advance(args, outer=None):
            calls.append((args.days, args.strategy))
            if len(calls) == 2:
                outer.finish("failed", "RuntimeError: 시험용 실패")   # 실제 `cmd_advance` 의 except 와 같다
                raise RuntimeError("시험용 실패")
            world = lab.read_world(args.world)
            world["timeline"]["now"] = "2025-12-09T00:00:00+09:00"
            world["steps"].append({"index": len(world["steps"]), "kind": "advance", "days": args.days})
            lab.write_json(lab.world_dir(args.world) / "world.json", world)
            return args.world

        import contextlib
        import io

        with mock.patch.object(lab, "cmd_advance", side_effect=advance), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(lab.main(["schedule", "--world", "W-s", "--steps", "30:,60:S1,60:S5"]), 1)
        job = json.loads((lab.world_dir("W-s") / "job.json").read_text(encoding="utf-8"))
        self.assertEqual((job["command"], job["status"]), ("schedule", "failed"))
        self.assertEqual(job["progress"], {"kind": "schedule", "total": 3, "completed": 1,
                                           "completed_until": "2025-12-09T00:00:00+09:00", "steps_recorded": [1],
                                           "current": {"number": 2, "days": 60, "strategy": "S1"}})
        self.assertEqual(len(lab.read_world("W-s")["steps"]), 2)   # 앞 구간의 단계는 남아 있다

    def test_plan_for_s0_is_no_treatment_and_other_strategies_need_a_budget(self):
        self.assertEqual(lab.plan_for("S0", {}, None, {}, None), {})
        with self.assertRaises(lab.rs.NotRun):
            lab.plan_for("S5", {}, None, {"T1": 1.0}, None)
        with self.assertRaises(lab.rs.NotRun):
            lab.plan_for("RULE", {}, 1000.0, {"T1": 1.0}, None)

    def test_create_then_advance_writes_a_world_that_can_be_resumed(self):
        code = lab.main(["create", "--customers", "120", "--seed", "5", "--warmup-days", "60", "--world", "W-t"])
        self.assertEqual(code, 0)
        world = lab.read_world("W-t")
        self.assertEqual((world["status"], world["config"]["num_customers"], len(world["steps"])), ("ready", 120, 1))
        self.assertEqual(world["steps"][0]["kind"], "create")
        self.assertGreater(world["steps"][0]["event_count"], 0)
        self.assertIn("provenance", world)
        self.assertEqual(lab.main(["advance", "--world", "W-t", "--days", "1"]), 0)
        world = lab.read_world("W-t")
        step = world["steps"][1]
        self.assertEqual((step["kind"], step["applied"]["id"], step["world_advanced"]), ("advance", None, True))
        self.assertEqual(world["timeline"]["now"], step["end"])
        self.assertNotEqual(step["at"], step["end"])
        # 일정 실행 — 처치 없는 구간 둘을 차례로. 구간마다 단계가 하나씩 붙고 진행 기록은 하나로 이어진다
        self.assertEqual(lab.main(["schedule", "--world", "W-t", "--steps", "2:,3:"]), 0)
        world = lab.read_world("W-t")
        self.assertEqual([(s["kind"], s["days"], s["note"]) for s in world["steps"][2:]],
                         [("advance", 2, "일정 1/2"), ("advance", 3, "일정 2/2")])
        self.assertEqual(world["steps"][3]["at"], world["steps"][2]["end"])
        job = json.loads((lab.world_dir("W-t") / "job.json").read_text(encoding="utf-8"))
        self.assertEqual((job["command"], job["status"]), ("schedule", "done"))
        self.assertEqual((job["progress"]["total"], job["progress"]["completed"], job["progress"]["steps_recorded"]), (2, 2, [2, 3]))
        self.assertEqual(job["progress"]["completed_until"], world["timeline"]["now"])
        # 비교는 저장 모델이 없으면 실행하지 않고 사유를 남긴다(세계 기록은 그대로)
        self.assertNotEqual(lab.main(["compare", "--world", "W-t", "--strategies", "S0,S1"]), 0)
        self.assertEqual(len(lab.read_world("W-t")["steps"]), 4)
        job = json.loads((lab.world_dir("W-t") / "job.json").read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "failed")
        self.assertIn("저장 모델", job["error"])
        self.assertFalse(job["error"].startswith("LabError"), "조건 때문에 멈춘 사유에 예외 종류 이름이 붙었다")
        self.assertIs(job["progress"]["recorded"], False)
        self.assertEqual(job["progress"]["cleanup"], {"removed": 0, "not_removed": []})


if __name__ == "__main__":
    unittest.main()
