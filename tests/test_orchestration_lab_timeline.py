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
OK = {"status": "ok", "reason": None}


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
        got = lab_timeline.main_segment(self.events, self.world, day(3), OK)
        self.assertEqual(got["status"], "ok")
        self.assertEqual((got["from"], got["to"]), (lab.iso(day(0)), lab.iso(day(3))))
        self.assertEqual([row["revenue"] for row in got["rows"]], [1000, 0, 3000])
        self.assertEqual((got["days"], got["revenue_max"], got["revenue_total"], got["orders_total"]), (3, 3000, 4000, 2))

    def test_later_experiment_continues_where_the_last_one_stopped(self):
        first = lab_timeline.main_segment(self.events, self.world, day(3), OK)
        world = {**self.world, "steps": [*self.world["steps"], {"index": 1, "kind": "explore", "timeline": {"main": first}},
                                         {"index": 2, "kind": "advance"}]}
        got = lab_timeline.main_segment(self.events, world, day(5), OK)
        self.assertEqual((got["from"], got["to"]), (lab.iso(day(3)), lab.iso(day(5))))
        self.assertEqual([row["date"] for row in got["rows"]], ["2026-01-04", "2026-01-05"])

    def test_a_failed_earlier_segment_is_not_trusted(self):
        world = {**self.world, "steps": [*self.world["steps"], {"index": 1, "kind": "explore", "timeline": {"main": {"status": "not_run", "to": lab.iso(day(3))}}}]}
        self.assertEqual(lab_timeline.main_segment(self.events, world, day(5), OK)["from"], lab.iso(day(0)))

    def test_failure_is_a_reason_not_an_exception(self):
        got = lab_timeline.main_segment(self.events.drop(columns=["order_amount"]), self.world, day(3), OK)
        self.assertEqual(got["status"], "not_run")
        self.assertIn("order_amount", got["reason"])


@unittest.skipUnless(HAS_DEPS, "pandas · PyYAML 이 필요하다")
class PreviewAndCustomers(unittest.TestCase):
    def setUp(self):
        sent = events([("purchase", day(0, 9), "C1", 9000), ("purchase", day(1, 9), "C3", 2000)])
        unsent = events([("purchase", day(1, 9), "C1", 4000), ("purchase", day(1, 9), "C3", 2000)])
        self.sent, self.unsent = sent, unsent
        self.series = {"S3": lab_timeline.branch_series(sent, day(0), day(2), OK), "S0": lab_timeline.branch_series(unsent, day(0), day(2), OK)}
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
        self.assertEqual(lab_timeline.branch_series(None, day(0), day(2), OK)["status"], "not_run")

    def test_build_carries_three_blocks_each_with_a_status(self):
        world = {"timeline": {"start": lab.iso(day(-3))}, "steps": [{"index": 0, "kind": "create"}]}
        main = events([("purchase", day(-2, 9), "C1", 1000)])
        rows = [{"id": "S3", "metrics": {"revenue": {"status": "ok", "value": 11000.0, "reason": None}}}]
        got = lab_timeline.build(world, main, day(0), day(2), self.series, "S3", {"S3": self.plan}, rows, OK)
        self.assertEqual([got[key]["status"] for key in ("main", "preview", "customers")], ["ok", "ok", "ok"])
        self.assertIs(got["preview"]["matches_window"], True)
        self.assertEqual(got["main"]["days"], 3)
        self.assertTrue(got["note"])


def observed(start, end, *, rejected=0, read_complete=True, generated=True):
    """관측 근거 — `rs.outcome_observation` 이 돌려주는 모양(같은 실행의 읽기 · 쓰기 기록)."""
    return {"start": start, "end": end, "run_id": "run-1", "rejected": rejected, "write_detail": None, "read_complete": read_complete,
            "read_detail": None if read_complete else "파일 2개 중 1개만 읽었다", "root": "/x", "purchase_generated": generated, "purchase_detail": None}


@unittest.skipUnless(HAS_DEPS, "pandas · PyYAML 이 필요하다")
class Evidence(unittest.TestCase):
    """표에 줄이 없다는 것은 0 의 근거가 아니다 — 관측 근거가 부족한 창은 합 · 차이를 내지 않는다(#383 리뷰)."""

    def setUp(self):
        self.sent = events([("purchase", day(0, 9), "C1", 100)])
        self.empty = events([])
        self.plan = {"C1": "T2"}

    def test_window_evidence_follows_the_observation_contract(self):
        self.assertEqual(lab_timeline.window_evidence(day(0), 2, observed(day(0), day(2)))["status"], "ok")
        unread = lab_timeline.window_evidence(day(0), 2, observed(day(0), day(2), read_complete=False))
        self.assertEqual((unread["status"], unread["codes"]), ("not_run", ["EVENT_READ_INCOMPLETE_OR_UNKNOWN"]))
        self.assertIn("1개만 읽었다", unread["reason"])
        refused = lab_timeline.window_evidence(day(0), 2, observed(day(0), day(2), rejected=3))
        self.assertIn("WRITE_REJECTED", refused["codes"])
        self.assertEqual(lab_timeline.window_evidence(day(0), 2, None)["status"], "not_run")
        short = lab_timeline.window_evidence(day(0), 2, observed(day(0), day(1)))        # 창을 다 관측하지 못했다
        self.assertIn("LABEL_WINDOW_INCOMPLETE_OR_UNKNOWN", short["codes"])

    def test_an_unproven_no_action_world_is_not_read_as_zero_purchases(self):
        # 리뷰어의 반례: S0 분기의 읽기가 덜 됐는데 빈 표를 「구매 0」으로 읽어 +100원 · 더 산 고객 1명이 나왔다
        bad = lab_timeline.window_evidence(day(0), 2, observed(day(0), day(2), read_complete=False))
        series = {"S3": lab_timeline.branch_series(self.sent, day(0), day(2), OK), "S0": lab_timeline.branch_series(self.empty, day(0), day(2), bad)}
        self.assertEqual(series["S0"]["status"], "not_run")
        self.assertNotIn("daily", series["S0"])
        got = lab_timeline.customer_view(series, "S3", self.plan)
        self.assertEqual(got["status"], "not_run")
        self.assertIn("S0", got["reason"])
        self.assertIn("EVENT_READ_INCOMPLETE_OR_UNKNOWN", got["reason"])
        for key in ("bought_more", "revenue_difference", "rows"):
            self.assertNotIn(key, got)

    def test_a_picked_world_with_rejected_writes_gives_no_preview_and_no_match(self):
        bad = lab_timeline.window_evidence(day(0), 2, observed(day(0), day(2), rejected=1))
        series = {"S3": lab_timeline.branch_series(self.empty, day(0), day(2), bad), "S0": lab_timeline.branch_series(self.empty, day(0), day(2), OK)}
        got = lab_timeline.preview(series, "S3", day(0), day(2), 0.0)
        self.assertEqual(got["status"], "not_run")
        self.assertIn("WRITE_REJECTED", got["reason"])
        self.assertNotIn("matches_window", got)                   # 같은 기록에서 나온 합이 같다는 것은 근거가 아니다
        self.assertEqual(lab_timeline.customer_view(series, "S3", self.plan)["status"], "not_run")

    def test_a_fully_observed_empty_window_is_a_measured_zero(self):
        series = {"S3": lab_timeline.branch_series(self.sent, day(0), day(2), OK), "S0": lab_timeline.branch_series(self.empty, day(0), day(2), OK)}
        self.assertEqual([row["revenue"] for row in series["S0"]["daily"]], [0, 0])
        got = lab_timeline.customer_view(series, "S3", self.plan)
        self.assertEqual((got["status"], got["bought_more"], got["revenue_difference"]), ("ok", 1, 100))

    def test_no_evidence_given_means_nothing_is_drawn(self):
        self.assertEqual(lab_timeline.branch_series(self.sent, day(0), day(2))["status"], "not_run")
        world = {"timeline": {"start": lab.iso(day(0))}, "steps": [{"index": 0, "kind": "create"}]}
        self.assertEqual(lab_timeline.main_segment(self.sent, world, day(2))["status"], "not_run")

    def test_an_unproven_main_segment_is_not_counted_as_recorded_and_is_read_again_later(self):
        # 리뷰어의 반례: 읽기 근거가 실패한 빈 구간을 0 으로 저장해, 뒤에 자료가 돌아와도 그 구간을 건너뛰었다
        world = {"timeline": {"start": lab.iso(day(0))}, "steps": [{"index": 0, "kind": "create"}]}
        first = lab_timeline.main_segment(self.empty, world, day(2), {"status": "not_run", "reason": "본선 이벤트를 빠짐없이 읽었다는 근거가 없다"})
        self.assertEqual(first["status"], "not_run")
        self.assertNotIn("rows", first)
        later = {**world, "steps": [*world["steps"], {"index": 1, "kind": "explore", "timeline": {"main": first}}]}
        recovered = events([("purchase", day(1, 9), "C1", 120)])
        again = lab_timeline.main_segment(recovered, later, day(4), OK)
        self.assertEqual((again["status"], again["from"]), ("ok", lab.iso(day(0))))      # 처음 날짜부터 다시 싣는다
        self.assertEqual([row["revenue"] for row in again["rows"]], [0, 120, 0, 0])

    # ── 표식 없는 옛 조각(PR #383 재리뷰 P2) ───────────────────────────────────────────────
    def legacy(self, start, end, revenues):
        """근거 확인 규칙 전의 저장 형식 — ``ok`` 지만 그 날짜들이 관측 검증을 거쳤는지 적혀 있지 않다."""
        rows = [{"date": (start + timedelta(days=i)).strftime("%Y-%m-%d"), "orders": 0, "revenue": value} for i, value in enumerate(revenues)]
        return {"status": "ok", "reason": None, "from": lab.iso(start), "to": lab.iso(end), "rows": rows, "revenue_total": sum(revenues)}

    def world_with(self, *mains):
        steps = [{"index": 0, "kind": "create"}]
        for main in mains:
            steps.append({"index": len(steps), "kind": "explore", "timeline": {"main": main}})
        return {"timeline": {"start": lab.iso(day(0))}, "steps": steps}

    def test_an_unmarked_zero_from_the_old_format_is_read_again_once_the_data_is_there(self):
        """리뷰어의 반례: 옛 형식이 관측되지 않은 이틀을 ``ok`` · 0원으로 저장했다. 최신 코드가 그 조각의 ``ok`` 와 끝 시각만 보고
        그 이틀을 다시 읽지 않아, 근거와 구매 120원이 있는 표가 와도 옛 0 이 남았다."""
        world = self.world_with(self.legacy(day(0), day(2), [0, 0]))
        self.assertIsNone(lab_timeline.covered_until(world["steps"], world["timeline"]["start"]))   # 실은 것으로 치지 않는다
        recovered = events([("purchase", day(1, 9), "C1", 120)])
        again = lab_timeline.main_segment(recovered, world, day(4), OK)
        self.assertEqual((again["status"], again["from"], again["to"]), ("ok", lab.iso(day(0)), lab.iso(day(4))))
        self.assertEqual([row["revenue"] for row in again["rows"]], [0, 120, 0, 0])   # 그 이틀을 처음부터 다시 집계했다
        self.assertEqual(again["evidence"], {"status": "ok", "basis": lab_timeline.MAIN_BASIS})
        self.assertTrue(lab_timeline.verified(again))
        # 근거가 없으면 이번에도 싣지 않는다 — 옛 0 을 대신할 값도, 새 0 도 만들지 않는다
        self.assertEqual(lab_timeline.main_segment(recovered, world, day(4), {"status": "not_run", "reason": "읽기 근거가 없다"})["status"], "not_run")

    def test_only_marked_segments_chained_from_the_start_count_as_recorded(self):
        first = lab_timeline.main_segment(self.sent, self.world_with(), day(2), OK)                 # 확인된 [0, 2)
        old = self.legacy(day(2), day(3), [0])                                                       # 표식 없는 [2, 3)
        world = self.world_with(first, old)
        late = {**lab_timeline.main_segment(self.sent, world, day(4), OK), "from": lab.iso(day(3))}  # 확인된 [3, 4) 를 흉내 낸다
        start = lab.iso(day(0))
        self.assertEqual(lab_timeline.covered_until(self.world_with(first)["steps"], start), lab.iso(day(2)))
        self.assertEqual(lab_timeline.covered_until(self.world_with(first, old)["steps"], start), lab.iso(day(2)))        # 옛 조각은 건너뛴다
        self.assertEqual(lab_timeline.covered_until(self.world_with(first, old, late)["steps"], start), lab.iso(day(2)))  # 사이가 비면 거기서 멈춘다
        self.assertIsNone(lab_timeline.covered_until(self.world_with(old, late)["steps"], start))                         # 처음부터 이어지지 않는다
        # 다음 조각은 빈 곳(2일째)부터 지금까지를 한 번에 다시 싣는다 — 뒤쪽의 확인된 날짜와 겹쳐도 된다(화면이 나중 것 하나만 쓴다)
        again = lab_timeline.main_segment(self.sent, self.world_with(first, old, late), day(5), OK)
        self.assertEqual((again["from"], again["to"]), (lab.iso(day(2)), lab.iso(day(5))))
        # 보정 조각이 실린 뒤 — 앞의 조각들을 **모두 남긴** 기록에서도 완료 경계는 보정 조각의 끝이고, 다음 조각은 거기서 잇는다
        mixed = self.world_with(first, old, late, again)
        self.assertEqual(lab_timeline.covered_until(mixed["steps"], start), lab.iso(day(5)))
        whole = lab_timeline.main_segment(self.sent, mixed, day(6), OK)
        self.assertEqual((whole["from"], whole["to"]), (lab.iso(day(5)), lab.iso(day(6))))

    def test_a_correction_that_fills_a_hole_moves_the_boundary_past_the_later_segments(self):
        """3차 리뷰의 반례: 확인된 [1일, 2일) · [3일, 4일) 사이의 빈 곳을 [2일, 5일) 보정 조각이 메웠다. 1 ~ 4일이 모두 확인됐으므로
        완료 경계는 5일이다. 전에는 단계 순서대로 보다가 [3일, 4일)에서 멈춰 2일을 돌려줬고, 실험할 때마다 같은 기간을 다시 실었다."""
        def marked(low, high):
            return {"status": "ok", "evidence": {"status": "ok", "basis": "b"}, "from": lab.iso(low), "to": lab.iso(high), "rows": []}
        start = lab.iso(day(1))
        world = {"timeline": {"start": start}, "steps": [{"index": 0, "kind": "create"}]}
        def steps(*mains):
            return [world["steps"][0], *({"index": i + 1, "kind": "explore", "timeline": {"main": main}} for i, main in enumerate(mains))]
        holed = steps(marked(day(1), day(2)), marked(day(3), day(4)))
        self.assertEqual(lab_timeline.covered_until(holed, start), lab.iso(day(2)))                # 빈 곳이 있으면 그 앞까지다
        recovered = events([("purchase", day(2, 9), "C1", 120)])
        fix = lab_timeline.main_segment(recovered, {**world, "steps": holed}, day(5), OK)
        self.assertEqual((fix["from"], fix["to"], [row["revenue"] for row in fix["rows"]]), (lab.iso(day(2)), lab.iso(day(5)), [120, 0, 0]))
        healed = steps(marked(day(1), day(2)), marked(day(3), day(4)), fix)
        self.assertEqual(lab_timeline.covered_until(healed, start), lab.iso(day(5)), "빈 곳을 메운 보정 조각을 보지 못한다")
        # 같은 시점에서 한 번 더 실험해도 이미 복구된 기간을 다시 싣지 않는다 — 실을 날짜가 없다(빈 조각)
        again = lab_timeline.main_segment(recovered, {**world, "steps": healed}, day(5), OK)
        self.assertEqual((again["status"], again["from"], again["to"], again["rows"]), ("ok", lab.iso(day(5)), lab.iso(day(5)), []))
        later = lab_timeline.main_segment(recovered, {**world, "steps": healed}, day(7), OK)
        self.assertEqual((later["from"], [row["date"] for row in later["rows"]]), (lab.iso(day(5)), ["2026-01-06", "2026-01-07"]))
        # 단계 순서와 무관하다 — 보정 조각이 먼저 적혀 있어도, 구간이 겹치거나 한 조각이 다른 조각을 품어도 같다
        for order in ([fix, marked(day(3), day(4)), marked(day(1), day(2))], [marked(day(1), day(2)), fix, marked(day(3), day(4))],
                      [marked(day(1), day(5))], [marked(day(1), day(3)), marked(day(2), day(5)), marked(day(2), day(3))]):
            self.assertEqual(lab_timeline.covered_until(steps(*order), start), lab.iso(day(5)))
        # 합친 뒤에도 남은 빈 곳이 있으면 그 앞에서 멈춘다. 처음부터 이어지지 않으면 실은 것이 없다
        self.assertEqual(lab_timeline.covered_until(steps(marked(day(1), day(2)), marked(day(3), day(4)), marked(day(5), day(6))), start), lab.iso(day(2)))
        self.assertIsNone(lab_timeline.covered_until(steps(marked(day(3), day(4)), fix), start))

    def test_what_counts_as_a_marked_segment(self):
        ok = {"status": "ok", "evidence": {"status": "ok", "basis": "x"}}
        for block, expected in ((ok, True), ({"status": "ok"}, False), ({"status": "ok", "evidence": None}, False),
                                ({"status": "ok", "evidence": {"status": "not_run"}}, False), ({"status": "ok", "evidence": "ok"}, False),
                                ({"status": "not_run", "evidence": {"status": "ok"}}, False), (None, False), ("ok", False)):
            with self.subTest(block=block):
                self.assertIs(lab_timeline.verified(block), expected)

    def test_every_block_that_is_recorded_says_what_was_checked(self):
        window = {"status": "ok", "reason": None}
        series = {"S3": lab_timeline.branch_series(self.sent, day(0), day(2), window), "S0": lab_timeline.branch_series(self.empty, day(0), day(2), window)}
        world = {"timeline": {"start": lab.iso(day(0))}, "steps": [{"index": 0, "kind": "create"}]}
        built = lab_timeline.build(world, self.sent, day(0), day(2), series, "S3", {"S3": {"C1": "T2"}}, evidence=OK)
        self.assertEqual({name: built[name]["status"] for name in ("main", "preview", "customers")}, {"main": "ok", "preview": "ok", "customers": "ok"})
        self.assertEqual(built["main"]["evidence"]["basis"], lab_timeline.MAIN_BASIS)
        for name in ("preview", "customers"):
            self.assertEqual(built[name]["evidence"], {"status": "ok", "basis": lab_timeline.WINDOW_BASIS})
        self.assertTrue(all(lab_timeline.verified(built[name]) for name in ("main", "preview", "customers")))
        # 근거가 없는 분기에서는 조각 자체가 만들어지지 않는다 — 표식만 있는 빈 조각은 없다
        unproven = {"S3": lab_timeline.branch_series(self.sent, day(0), day(2)), "S0": series["S0"]}
        refused = lab_timeline.build(world, self.sent, day(0), day(2), unproven, "S3", {"S3": {"C1": "T2"}}, evidence=OK)
        self.assertEqual((refused["preview"]["status"], refused["customers"]["status"]), ("not_run", "not_run"))
        self.assertNotIn("evidence", refused["preview"])

    def test_main_evidence_needs_a_read_proof_no_rejects_and_observable_purchases(self):
        records = [{"run_id": "a", "rejected": 0}, {"run_id": "b", "rejected": 0}]
        proof = {"status": "ok", "run_id": "b"}
        with mock.patch("src.measurement.sink.run_records", return_value=records), \
             mock.patch.object(lab_timeline.rs, "purchase_generated", return_value=(True, "")):
            self.assertEqual(lab_timeline.main_evidence("/x", proof, {})["status"], "ok")
            self.assertEqual(lab_timeline.main_evidence("/x", {"status": "not_run", "reason": "파일 수가 다르다"}, {})["status"], "not_run")
            self.assertIn("파일 수가 다르다", lab_timeline.main_evidence("/x", {"status": "not_run", "reason": "파일 수가 다르다"}, {})["reason"])
            self.assertEqual(lab_timeline.main_evidence("/x", None, {})["status"], "not_run")
        with mock.patch("src.measurement.sink.run_records", return_value=[*records, {"run_id": "c", "rejected": 2}]), \
             mock.patch.object(lab_timeline.rs, "purchase_generated", return_value=(True, "")):
            self.assertIn("거부", lab_timeline.main_evidence("/x", proof, {})["reason"])
        with mock.patch("src.measurement.sink.run_records", return_value=[*records, {"run_id": "c", "unreadable": "x"}]), \
             mock.patch.object(lab_timeline.rs, "purchase_generated", return_value=(True, "")):
            self.assertEqual(lab_timeline.main_evidence("/x", proof, {})["status"], "not_run")
        with mock.patch("src.measurement.sink.run_records", return_value=[]), \
             mock.patch.object(lab_timeline.rs, "purchase_generated", return_value=(True, "")):
            self.assertEqual(lab_timeline.main_evidence("/x", proof, {})["status"], "not_run")
        with mock.patch("src.measurement.sink.run_records", return_value=records), \
             mock.patch.object(lab_timeline.rs, "purchase_generated", return_value=(None, "sim.metrics 를 얻지 못했다")):
            self.assertIn("sim.metrics", lab_timeline.main_evidence("/x", proof, {})["reason"])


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
