"""실험실 타임라인 — `src/orchestration/lab_timeline.py` 와 주 단위 진행(`lab.advance_in_weeks`).

시뮬레이터 없이 본다: 이벤트 표와 단계 기록은 손으로 만들고, 주 단위 진행은 호출만 세는 가짜 시뮬레이터로 본다.
"""

import importlib.util
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

HAS_DEPS = all(importlib.util.find_spec(name) is not None for name in ("pandas", "yaml"))

if HAS_DEPS:
    import pandas as pd

    from src.orchestration import lab, lab_timeline

KST = timezone(timedelta(hours=9))


def day(n: int, hour: int = 0) -> datetime:
    return datetime(2026, 1, 1, hour, tzinfo=KST) + timedelta(days=n)


def events(rows):
    frame = pd.DataFrame(rows, columns=["event_type", "timestamp", "customer_id", "order_amount"])
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True).dt.tz_convert("Asia/Seoul")
    frame["order_amount"] = frame["order_amount"].astype("Int64")
    return frame


@unittest.skipUnless(HAS_DEPS, "pandas · PyYAML 이 필요하다")
class MainSegment(unittest.TestCase):
    def setUp(self):
        self.events = events([("purchase", day(0, 9), "C1", 1000), ("purchase", day(2, 9), "C2", 3000), ("purchase", day(4, 9), "C1", 500)])
        self.world = {"timeline": {"start": lab.iso(day(0))}, "steps": [{"index": 0, "kind": "create"}]}

    def test_first_experiment_covers_from_the_start(self):
        got = lab_timeline.main_segment(self.events, self.world, day(3))
        self.assertEqual(got["status"], "ok")
        self.assertEqual((got["from"], got["to"]), (lab.iso(day(0)), lab.iso(day(3))))
        self.assertEqual([row["revenue"] for row in got["rows"]], [1000, 0, 3000])
        self.assertEqual((got["days"], got["revenue_max"], got["revenue_total"], got["orders_total"]), (3, 3000, 4000, 2))

    def test_later_experiment_continues_where_the_last_one_stopped(self):
        first = lab_timeline.main_segment(self.events, self.world, day(3))
        world = {**self.world, "steps": [*self.world["steps"], {"index": 1, "kind": "explore", "timeline": {"main": first}},
                                         {"index": 2, "kind": "advance"}]}
        got = lab_timeline.main_segment(self.events, world, day(5))
        self.assertEqual((got["from"], got["to"]), (lab.iso(day(3)), lab.iso(day(5))))
        self.assertEqual([row["date"] for row in got["rows"]], ["2026-01-04", "2026-01-05"])

    def test_a_failed_earlier_segment_is_not_trusted(self):
        world = {**self.world, "steps": [*self.world["steps"], {"index": 1, "kind": "explore", "timeline": {"main": {"status": "not_run", "to": lab.iso(day(3))}}}]}
        self.assertEqual(lab_timeline.main_segment(self.events, world, day(5))["from"], lab.iso(day(0)))

    def test_failure_is_a_reason_not_an_exception(self):
        got = lab_timeline.main_segment(self.events.drop(columns=["order_amount"]), self.world, day(3))
        self.assertEqual(got["status"], "not_run")
        self.assertIn("order_amount", got["reason"])


@unittest.skipUnless(HAS_DEPS, "pandas · PyYAML 이 필요하다")
class PreviewAndCustomers(unittest.TestCase):
    def setUp(self):
        sent = events([("purchase", day(0, 9), "C1", 9000), ("purchase", day(1, 9), "C3", 2000)])
        unsent = events([("purchase", day(1, 9), "C1", 4000), ("purchase", day(1, 9), "C3", 2000)])
        self.series = {"S3": lab_timeline.branch_series(sent, day(0), day(2)), "S0": lab_timeline.branch_series(unsent, day(0), day(2))}
        self.plan = {"C1": "T2", "C2": "T3", "C3": "T0"}

    def test_preview_is_the_picked_strategys_branch(self):
        got = lab_timeline.preview(self.series, "S3", day(0), day(2))
        self.assertEqual((got["status"], got["strategy"], got["from"], got["to"]), ("ok", "S3", lab.iso(day(0)), lab.iso(day(2))))
        self.assertEqual([row["revenue"] for row in got["rows"]], [9000, 2000])
        self.assertEqual(got["revenue_max"], 9000)
        self.assertIsNone(got["matches_window"])                 # 창 지표를 주지 않으면 대조하지 않는다

    def test_preview_is_checked_against_the_branchs_window_metric(self):
        self.assertIs(lab_timeline.preview(self.series, "S3", day(0), day(2), 11000.0)["matches_window"], True)
        self.assertIs(lab_timeline.preview(self.series, "S3", day(0), day(2), 12000.0)["matches_window"], False)

    def test_preview_without_a_pick_or_a_branch_says_why(self):
        self.assertEqual(lab_timeline.preview(self.series, None, day(0), day(2))["status"], "not_run")
        missing = lab_timeline.preview(self.series, "S4", day(0), day(2))
        self.assertEqual(missing["status"], "not_run")
        self.assertIn("S4", missing["reason"])

    def test_customers_compare_the_two_worlds(self):
        got = lab_timeline.customer_view(self.series, "S3", self.plan)
        self.assertEqual((got["status"], got["strategy"], got["against"], got["n_targeted"]), ("ok", "S3", "S0", 2))
        self.assertEqual((got["buyers_with"], got["buyers_without"]), (1, 1))
        self.assertEqual((got["bought_more"], got["bought_same"], got["bought_less"]), (1, 1, 0))
        self.assertEqual(got["revenue_difference"], 5000)
        self.assertEqual(got["others"], {"n_with_purchases": 1, "changed": 0})
        self.assertEqual(got["rows"][0]["customer_id"], "C1")

    def test_customers_refusals_carry_a_reason(self):
        for pick, plan in ((None, self.plan), ("S0", self.plan), ("S4", self.plan), ("S3", {"C3": "T0"})):
            got = lab_timeline.customer_view(self.series, pick, plan)
            self.assertEqual(got["status"], "not_run", pick)
            self.assertTrue(got["reason"])

    def test_branch_without_events_is_not_run(self):
        self.assertEqual(lab_timeline.branch_series(None, day(0), day(2))["status"], "not_run")

    def test_build_carries_three_blocks_each_with_a_status(self):
        world = {"timeline": {"start": lab.iso(day(-3))}, "steps": [{"index": 0, "kind": "create"}]}
        main = events([("purchase", day(-2, 9), "C1", 1000)])
        rows = [{"id": "S3", "metrics": {"revenue": {"status": "ok", "value": 11000.0, "reason": None}}}]
        got = lab_timeline.build(world, main, day(0), day(2), self.series, "S3", {"S3": self.plan}, rows)
        self.assertEqual([got[key]["status"] for key in ("main", "preview", "customers")], ["ok", "ok", "ok"])
        self.assertIs(got["preview"]["matches_window"], True)
        self.assertEqual(got["main"]["days"], 3)
        self.assertTrue(got["note"])


class FakeSim:
    """호출만 기록하는 시뮬레이터 — 구간마다 날 수 × 10 건을 기록했다고 답한다."""

    def __init__(self):
        self.now = day(0)
        self.calls = []

    def advance(self, days):
        start, self.now = self.now, self.now + timedelta(days=days)
        self.calls.append(days)
        return SimpleNamespace(run_id=f"run-{len(self.calls)}", start=start, end=self.now, event_count=days * 10)


@unittest.skipUnless(HAS_DEPS, "pandas · PyYAML 이 필요하다")
class AdvanceInWeeks(unittest.TestCase):
    def test_remainder_goes_first_and_the_summary_spans_everything(self):
        fake, seen = FakeSim(), []
        with mock.patch.object(lab, "sim", fake):
            summary = lab.advance_in_weeks(16, seen.append)
        self.assertEqual(fake.calls, [2, 7, 7])
        self.assertEqual((summary.start, summary.end, summary.event_count, summary.run_id), (day(0), day(16), 160, "run-3"))
        self.assertEqual([week["days"] for week in seen], [2, 7, 7])
        self.assertEqual(seen[0], {"start": lab.iso(day(0)), "end": lab.iso(day(2)), "days": 2, "events": 20})

    def test_whole_weeks_have_no_short_head(self):
        fake = FakeSim()
        with mock.patch.object(lab, "sim", fake):
            lab.advance_in_weeks(14)
        self.assertEqual(fake.calls, [7, 7])

    def test_week_plan_is_what_gets_advanced(self):
        self.assertEqual(lab.week_plan(365), [1] + [7] * 52)
        self.assertEqual(sum(lab.week_plan(60)), 60)

    def test_refuses_nonsense(self):
        for bad in (0, -7, 3.5, True):
            with self.assertRaises(lab.LabError):
                lab.advance_in_weeks(bad)


if __name__ == "__main__":
    unittest.main()
