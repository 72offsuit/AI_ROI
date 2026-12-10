"""실험실의 시점별 성능 기록(`src/orchestration/lab_monitoring.py`) — 시뮬레이터 없이 검사한다.

무엇을 붙잡는가
  - 기준일은 「과거 기간」이 끝난 날부터 창 길이 간격이고, 라벨 창이 세계의 지금 시각 안에 **다 들어온 것만** 나온다.
  - 라벨 창이 끝나기 전에 본선에 처치를 적용한 단계가 있으면 그 기준일은 **건너뛴다**(사유를 남긴다). 처치 없는 진행 · 비교 · 자동
    실험(본선을 바꾸지 않는다)은 건너뛰게 하지 않는다.
  - 임계는 모든 시점에 같은 값이다. 임계가 없으면 Precision · Recall · 고른 고객 수를 비운다(다른 값을 빌리지 않는다).
  - 한 가지 결과만 있는 시점의 AUC 는 비어 있다(0.5 로 채우지 않는다).
  - 이 모듈은 본선을 바꾸는 호출(`apply_treatment` · `advance` · `save_state`)과 학습 함수를 부르지 않는다.
"""

from __future__ import annotations

import ast
import importlib.util
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.orchestration import lab_monitoring as lm

HAS_DEPS = all(importlib.util.find_spec(name) is not None for name in ("numpy", "pandas", "sklearn"))
KST = timezone(timedelta(hours=9))
START = datetime(2025, 1, 1, tzinfo=KST)
READY = START + timedelta(days=312)          # 「과거 기간」이 끝난 날


def _iso(days: int) -> str:
    return (READY + timedelta(days=days)).isoformat()


def world(advances: list[tuple[int, int, str | None]], *, now_days: int | None = None, extra: list[dict] | None = None) -> dict:
    """advances: (시작 일, 길이, 적용한 전략 또는 None). 일은 「과거 기간」이 끝난 날부터 센다."""
    steps: list[dict] = [{"index": 0, "kind": "create", "at": START.isoformat(), "end": READY.isoformat(), "days": 312}]
    end = 0
    for at, days, strategy in advances:
        steps.append({"index": len(steps), "kind": "advance", "at": _iso(at), "end": _iso(at + days), "days": days,
                      "applied": {"id": strategy, "name": "처치 없이 진행" if strategy is None else strategy}})
        end = max(end, at + days)
    steps.extend(extra or [])
    return {"status": "ready", "timeline": {"start": START.isoformat(), "now": _iso(end if now_days is None else now_days)},
            "steps": steps}


class IndexPoints(unittest.TestCase):
    def test_points_step_by_the_window_and_stop_where_the_label_window_is_not_complete(self) -> None:
        points = lm.index_points(world([(0, 42, None), (42, 42, None), (84, 42, None), (126, 20, None)]))
        self.assertEqual([(p["index_time"] - READY).days for p in points], [0, 42, 84])
        self.assertEqual([(p["label_end"] - p["index_time"]).days for p in points], [42, 42, 42])
        self.assertTrue(all(p["status"] == "ok" and p["reason"] is None for p in points))

    def test_a_world_that_has_not_moved_gives_no_point(self) -> None:
        self.assertEqual(lm.index_points(world([])), [])
        self.assertEqual(lm.index_points(world([(0, 41, None)])), [])
        self.assertEqual(len(lm.index_points(world([(0, 42, None)]))), 1)

    def test_a_treatment_before_the_label_window_ends_skips_that_point_and_every_later_one(self) -> None:
        points = lm.index_points(world([(0, 42, None), (42, 42, None), (84, 42, "S3"), (126, 42, None)]))
        self.assertEqual([p["status"] for p in points], ["ok", "ok", "skipped", "skipped"])
        self.assertIn("처치", points[2]["reason"])
        self.assertIn(_iso(84), points[3]["reason"], "뒤 시점의 사유가 어느 처치인지 말하지 않는다")

    def test_untreated_steps_and_steps_that_leave_the_main_line_alone_do_not_skip(self) -> None:
        branches = [{"index": 9, "kind": "explore", "at": _iso(0), "end": _iso(42), "days": 42,
                     "strategies": [{"id": "S3"}], "decision": {"pick": "S3"}},
                    {"index": 10, "kind": "compare", "at": _iso(42), "end": _iso(84), "days": 42}]
        for strategy in (None, "", "S0"):
            points = lm.index_points(world([(0, 42, strategy), (42, 42, None)], extra=branches))
            self.assertEqual([p["status"] for p in points], ["ok", "ok"], strategy)

    def test_another_window_length_changes_the_spacing(self) -> None:
        points = lm.index_points(world([(0, 90, None)]), window_days=30)
        self.assertEqual([(p["index_time"] - READY).days for p in points], [0, 30, 60])

    def test_records_that_cannot_be_read_stop_with_a_reason(self) -> None:
        good = world([(0, 42, None)])
        cases = {
            "no steps": {**good, "steps": []},
            "first is not create": {**good, "steps": good["steps"][1:]},
            "no now": {**good, "timeline": {"start": START.isoformat()}},
            "naive time": {**good, "timeline": {"now": "2026-01-01T00:00:00"}},
            "bad time": {**good, "timeline": {"now": "어제"}},
        }
        for name, record in cases.items():
            with self.assertRaises(lm.TrendError, msg=name):
                lm.index_points(record)
        for bad in (0, -1, 1.5, True, "42"):
            with self.assertRaises(lm.TrendError, msg=repr(bad)):
                lm.index_points(good, window_days=bad)


@unittest.skipUnless(HAS_DEPS, "numpy · pandas · scikit-learn 이 필요하다")
class TrendRows(unittest.TestCase):
    def setUp(self) -> None:
        import numpy as np

        self.np = np
        self.y = np.array([1, 1, 1, 0, 0, 0, 1, 0], dtype=float)
        self.p = np.array([0.9, 0.8, 0.4, 0.7, 0.2, 0.1, 0.6, 0.3])

    def test_one_threshold_is_used_at_every_point(self) -> None:
        later = self.p * 0.5
        rows = lm.trend_rows({"t1": (self.y, self.p), "t2": (self.y, later)}, 0.5)
        self.assertEqual([r["time"] for r in rows], ["t1", "t2"])
        self.assertEqual([r["threshold"] for r in rows], [0.5, 0.5])
        first, second = rows
        self.assertEqual((first["n"], first["n_pos"], first["n_flagged"]), (8, 4, 4))
        self.assertAlmostEqual(first["precision"], 3 / 4)
        self.assertAlmostEqual(first["recall"], 3 / 4)
        self.assertAlmostEqual(first["prevalence"], 0.5)
        self.assertAlmostEqual(first["roc_auc"], second["roc_auc"], msg="순서가 같으면 구별 점수도 같다")
        self.assertEqual(second["n_flagged"], 0)
        self.assertIsNone(second["precision"], "고른 고객이 없는데 정밀도를 숫자로 적었다")
        self.assertEqual(second["recall"], 0.0)

    def test_without_a_threshold_precision_and_recall_stay_empty(self) -> None:
        row, = lm.trend_rows({"t1": (self.y, self.p)}, None)
        self.assertEqual((row["threshold"], row["precision"], row["recall"], row["n_flagged"]), (None, None, None, None))
        self.assertEqual(row["status"], "ok")
        self.assertIsNotNone(row["roc_auc"])

    def test_a_point_with_one_outcome_only_has_no_auc(self) -> None:
        row, = lm.trend_rows({"t1": (self.np.ones(6), self.p[:6])}, 0.5)
        self.assertIsNone(row["roc_auc"])
        self.assertNotEqual(row["status"], "ok")

    def test_missing_scores_are_left_out_and_counted(self) -> None:
        p = self.p.copy()
        p[0] = self.np.nan
        row, = lm.trend_rows({"t1": (self.y, p)}, 0.5)
        self.assertEqual((row["n"], row["n_dropped_missing"], row["n_flagged"]), (7, 1, 3))

    def test_alert_rules_are_the_report_rules(self) -> None:
        from src.decision.monitoring import DEFAULT_THRESHOLDS

        steady = [{"time": "t1", "status": "ok", "roc_auc": 0.86, "pr_auc": 0.9, "brier": 0.15},
                  {"time": "t2", "status": "ok", "roc_auc": 0.85, "pr_auc": 0.9, "brier": 0.15}]
        seen = lm.trend_alerts(steady)
        self.assertEqual(seen["thresholds"], {**DEFAULT_THRESHOLDS, "roc_auc_floor": 0.78})
        self.assertTrue(seen["evaluated"])
        self.assertEqual(seen["alerts"], [])
        fallen = [steady[0], {**steady[1], "roc_auc": 0.70}]
        kinds = {alert.get("type") or alert.get("kind") for alert in lm.trend_alerts(fallen)["alerts"]}
        self.assertTrue(kinds, "구별 점수가 0.16 내려가고 하한 아래인데 경보가 없다")
        self.assertEqual(lm.trend_alerts([])["evaluated"], False)


class LeavesTheMainLineAlone(unittest.TestCase):
    def test_the_module_never_changes_the_world_or_trains(self) -> None:
        source = Path(lm.__file__).read_text(encoding="utf-8")
        called: set[str] = set()
        imported: set[str] = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                called.add(node.func.attr)
            if isinstance(node, ast.ImportFrom):
                imported.add(node.module or "")
                imported.update(f"{node.module}.{alias.name}" for alias in node.names)
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
        for banned in ("apply_treatment", "advance", "save_state", "init", "restore", "fit", "train"):
            self.assertNotIn(banned, called, f"{banned} 를 부른다")
        self.assertFalse([name for name in imported if name.startswith(("src.diagnostics", "src.simulator"))],
                         "시뮬레이터 · 진단을 직접 불러온다")
        self.assertFalse([name for name in imported if "strategies" in name or "churn_lstm" in name or name.endswith(".fit")])


if __name__ == "__main__":
    unittest.main()
