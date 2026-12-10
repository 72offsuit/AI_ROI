"""12개월 CLV 실제 대조 명령 — `src/orchestration/lab_clv_check.py`.

시뮬레이터 없이 본다: 시작 조건(기간 · 세계 상태 · 보류), 분기 폴더 정리, 그리고 흐름 — 본선을 바꾸지 않는지, 스냅샷을
늘 버리는지, 근거가 모자라면 값을 내지 않는지. 세계를 실제로 만들어 365일을 보내는 실행은 여기서 하지 않는다.
"""

import importlib.util
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HAS_DEPS = all(importlib.util.find_spec(name) is not None for name in ("pandas", "yaml", "scipy"))

if HAS_DEPS:
    import numpy as np
    import pandas as pd

    from src.orchestration import lab
    from src.orchestration import lab_clv_check as check

KST = timezone(timedelta(hours=9))
AT = datetime(2025, 11, 9, tzinfo=KST)


def world(**patch):
    base = {"world_id": "W-test", "status": "ready", "config": {"num_customers": 300, "warmup_days": 312, "seed": 5},
            "timeline": {"start": "2025-01-01T00:00:00+09:00", "now": AT.isoformat()},
            "state": {"main_root": "/nowhere/main", "state_id": "s", "main_run_id": "run-main"},
            "models": {"path": "/nowhere/models"}, "steps": [{"index": 0, "kind": "create"}]}
    return {**base, **patch}


@unittest.skipUnless(HAS_DEPS, "pandas · PyYAML · scipy 가 없다 — 실행 루프를 불러올 수 없다")
class StartConditionsTest(unittest.TestCase):
    def test_the_window_must_be_between_the_limits_before_anything_is_read(self):
        with mock.patch.object(lab, "read_world") as read:
            for days in (0, check.MIN_DAYS - 1, check.MAX_DAYS + 1):
                with self.subTest(days=days), self.assertRaises(lab.LabError):
                    check.run("W-test", days)
            read.assert_not_called()

    def test_a_world_that_is_not_ready_or_is_on_hold_is_refused(self):
        with mock.patch.object(lab, "read_hold", return_value=None):
            check.check_world(world(), "W-test")
            with self.assertRaises(lab.LabError):
                check.check_world(world(status="running"), "W-test")
        with mock.patch.object(lab, "read_hold", return_value={"status": "held"}), self.assertRaises(lab.LabError):
            check.check_world(world(), "W-test")

    def test_the_default_window_is_a_year(self):
        args = check.build_parser().parse_args(["--world", "W-test"])
        self.assertEqual((args.days, args.keep_branch, args.out), (365, False, None))


@unittest.skipUnless(HAS_DEPS, "pandas · PyYAML · scipy 가 없다 — 실행 루프를 불러올 수 없다")
class BranchFolderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"AIROI_LAB_DATA": str(Path(self.tmp.name) / "data")})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_only_the_checks_own_branch_folder_is_removed(self):
        raw = Path(self.tmp.name) / "data" / "W-test" / "raw"
        own = check.branch_root("W-test", 365, "20261210-aaaa")
        self.assertEqual((own.parent, own.name), (raw, "clv365-20261210-aaaa"))
        step, main, elsewhere = raw / "step01-x-S0", raw / "main", Path(self.tmp.name) / "data" / "W-other" / "raw" / "clv365-x"
        for folder in (own, step, main, elsewhere):
            folder.mkdir(parents=True)
            (folder / "part.txt").write_text("x", encoding="utf-8")
        self.assertEqual(check.remove_branch("W-test", own), {"removed": True, "reason": None})
        self.assertFalse(own.exists())
        for folder in (step, main, elsewhere):
            with self.subTest(folder=folder.name):
                self.assertFalse(check.remove_branch("W-test", folder)["removed"])
                self.assertTrue((folder / "part.txt").exists(), "이 대조의 것이 아닌 폴더를 지웠다")


@unittest.skipUnless(HAS_DEPS, "pandas · PyYAML · scipy 가 없다 — 실행 루프를 불러올 수 없다")
class FlowTest(unittest.TestCase):
    """시뮬레이터 · 모델 · 읽기를 대역으로 바꾸고 순서와 기록만 본다."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ids = [f"c{i:03d}" for i in range(300)]
        self.actual = pd.DataFrame({"churn": 0, "purchases": 3, "revenue": np.arange(300, dtype=float) * 1000}, index=self.ids)
        self.predicted = pd.Series(np.arange(300, dtype=float) * 900, index=self.ids)
        self.predicted.iloc[:20] = np.nan
        self.model = SimpleNamespace(name="bgnbd_gamma_gamma", fitted_at="2025-09-28", horizon_months=12, annual_discount_rate=0.1)
        self.calls: list[str] = []
        self.restored: list[Path] = []
        fns = {
            "load_events": lambda root: pd.DataFrame({"customer_id": self.ids[:1], "timestamp": [pd.Timestamp(AT)]}),
            "predict_lifetime": lambda model, events, at: self.predicted,
            "build_outcomes": self.build_outcomes,
            "evaluate_lifetime": lambda model, events, at, actual, **kw: {"window_days": kw["window_days"], "n": len(actual)},
        }
        self.outcomes_error: Exception | None = None
        self.loaded = {"clv_12m": (self.model, {"model_version": "clv_12m-test"})}
        self.write = mock.MagicMock()
        patches = [
            mock.patch.dict(os.environ, {"AIROI_LAB_DATA": str(Path(self.tmp.name) / "data")}),
            mock.patch.object(lab, "read_world", return_value=world()),
            mock.patch.object(lab, "read_hold", return_value=None),
            mock.patch.object(lab, "resume", return_value=(Path("/nowhere/main"), AT)),
            mock.patch.object(lab, "load_models", side_effect=lambda w: (self.loaded, {"run": {"run_id": "SP-train"}})),
            mock.patch.object(lab, "window_metrics", return_value=({"revenue": {"status": "ok", "value": 1.0}, "events_total": {"status": "ok", "value": 2}}, None)),
            mock.patch.object(lab, "write_json", self.write),
            mock.patch.object(check.rs, "decision_fn", side_effect=lambda key: fns[key]),
            mock.patch.object(check.rs, "verify_event_run", return_value={"status": "ok"}),
            mock.patch.object(check.rs, "outcome_observation", return_value={"read_complete": True, "rejected": 0, "purchase_generated": True}),
            mock.patch.object(check.sim, "snapshot", side_effect=lambda: self.calls.append("snapshot") or "snap"),
            mock.patch.object(check.sim, "restore", side_effect=self.restore),
            mock.patch.object(check.sim, "advance", side_effect=self.advance),
            mock.patch.object(check.sim, "discard_snapshot", side_effect=lambda snap: self.calls.append("discard")),
        ]
        self.save_state = mock.patch.object(check.sim, "save_state")
        self.apply = mock.patch.object(check.sim, "apply_treatment")
        for patcher in (*patches, self.save_state, self.apply):
            patcher.start()
            self.addCleanup(patcher.stop)

    def restore(self, snap, *, output_root):
        self.calls.append("restore")
        Path(output_root).mkdir(parents=True)
        self.restored.append(Path(output_root))

    def advance(self, days):
        self.calls.append(f"advance {days}")
        return SimpleNamespace(run_id="run-branch", start=AT, end=AT + timedelta(days=days), event_count=10)

    def build_outcomes(self, events, at, *, window_days, observation):
        if self.outcomes_error is not None:
            raise self.outcomes_error
        return self.actual

    def test_the_year_is_spent_on_a_branch_without_treatment_and_the_main_line_is_left_alone(self):
        out = check.run("W-test", 365)
        self.assertEqual(self.calls, ["snapshot", "restore", "advance 365", "discard"])
        check.sim.apply_treatment.assert_not_called()
        check.sim.save_state.assert_not_called()
        self.write.assert_not_called()
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["world"]["window_days"], 365)
        self.assertEqual(out["window"], {"window_days": 365, "n": 300})
        self.assertEqual((out["clv_12m"]["n_population"], out["clv_12m"]["n_no_prediction"], out["clv_12m"]["n_compared"]), (300, 20, 280))
        self.assertEqual(out["model"]["trained_run"], "SP-train")
        self.assertIn("최종 평가 세계의 값이 아니다", out["note"])
        self.assertFalse(self.restored[0].exists(), "분기 폴더가 남았다")
        self.assertTrue(out["branch_cleanup"]["removed"])

    def test_the_summary_carries_no_customer_ids_paths_or_run_ids(self):
        import json

        text = json.dumps(check.run("W-test", 365), ensure_ascii=False, default=str)
        for leak in ("c000", "c299", "/nowhere", "run-main", "run-branch"):
            self.assertNotIn(leak, text)

    def test_the_branch_can_be_kept_when_asked(self):
        out = check.run("W-test", 365, keep_branch=True)
        self.assertTrue(self.restored[0].exists())
        self.assertNotIn("branch_cleanup", out)

    def test_without_a_saved_lifetime_model_nothing_is_branched_or_retrained(self):
        self.loaded = {"churn": (object(), {})}
        out = check.run("W-test", 365)
        self.assertEqual((out["status"], self.calls), ("not_run", []))
        self.assertIn("다시 학습하지 않는다", out["reason"])

    def test_missing_observation_evidence_gives_no_numbers_and_still_discards_the_snapshot(self):
        self.outcomes_error = ValueError("라벨 관측 근거 미충족: read_complete")
        out = check.run("W-test", 365)
        self.assertEqual(out["status"], "not_run")
        self.assertIn("관측 근거", out["reason"])
        self.assertNotIn("clv_12m", out)
        self.assertEqual(self.calls[-1], "discard")

    def test_a_failure_while_advancing_still_discards_the_snapshot_and_removes_the_branch(self):
        with mock.patch.object(check.sim, "advance", side_effect=RuntimeError("시험")), self.assertRaises(RuntimeError):
            check.run("W-test", 365)
        self.assertEqual(self.calls[-1], "discard")
        self.assertFalse(self.restored[0].exists())


if __name__ == "__main__":
    unittest.main()
