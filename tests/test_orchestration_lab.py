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
        # 죽은 프로세스가 남긴 running 은 이어서 쓴다
        body.update(status="running", pid=2 ** 22 + 12345)
        (lab.world_dir("W-j") / "job.json").write_text(json.dumps(body), encoding="utf-8")
        lab.Job("W-j", "compare", {}).finish("done")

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
        # 비교는 저장 모델이 없으면 실행하지 않고 사유를 남긴다(세계 기록은 그대로)
        self.assertNotEqual(lab.main(["compare", "--world", "W-t", "--strategies", "S0,S1"]), 0)
        self.assertEqual(len(lab.read_world("W-t")["steps"]), 4)
        job = json.loads((lab.world_dir("W-t") / "job.json").read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "failed")
        self.assertIn("저장 모델", job["error"])


if __name__ == "__main__":
    unittest.main()
