"""S5 2판 — 목적식은 예상 비용, 예산 제약은 계획 단가 (#274 · DR-274-s5-expected-cost).

세 가지를 본다.
  1. ``optimize`` 가 비용 벡터 둘을 받는다 — 목적식용을 주지 않으면 이전(1판)과 같은 결과다.
  2. 예상 비용 추정(``run_sprint.s5_expected_costs``) — 탐색 RCT 창의 이벤트에서 측정 계층 함수로 계산하고,
     추정할 수 없는 팔은 계획 단가로 둔다(0 으로 채우지 않는다). "비용이 0 이었다" 와 "셀 근거가 없었다" 를
     가른다 — 짝 purchase 없는 coupon_use · 창 입력 없음(PR #365 리뷰 1차의 반례 둘).
  3. 켜는 방법 — ``--s5-objective-cost`` 기본값은 1판이다.

실제 실행 결과 폴더는 쓰지 않는다. 합성 값만 쓴다.
"""
from __future__ import annotations

import json
import math
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from importlib.util import find_spec
from pathlib import Path

DEPS = all(find_spec(m) for m in ("numpy", "pandas"))
REASON = "BLOCKED: numpy/pandas/scikit-learn 미설치"
PARQUET = bool(find_spec("pyarrow"))
YAML = bool(find_spec("yaml"))

if DEPS:
    import numpy as np
    import pandas as pd

    from src.decision import strategies
    from src.decision.optimize import _solve, optimize_budget

PLANNED = {"T1": 3030.0, "T2": 3030.0, "T3": 7030.0, "T4": 60.0}
KST = timezone(timedelta(hours=9))
T1_AT = datetime(2025, 6, 30, tzinfo=KST)
T2_AT = datetime(2025, 8, 11, tzinfo=KST)


def _gain(n: int = 400, seed: int = 3):
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        {t: rng.normal(1500.0, 2500.0, size=n) for t in ("T1", "T2", "T3", "T4")},
        index=[f"C{i:05d}" for i in range(n)],
    )


@unittest.skipUnless(DEPS, REASON)
class TwoCostVectors(unittest.TestCase):
    def test_without_objective_cost_result_is_the_first_edition(self) -> None:
        """목적식용 비용을 주지 않은 호출과, 계획 단가를 그대로 준 호출은 같은 배정 · 같은 합계다."""
        gain = _gain()
        for budget in (0.0, 50_000.0, 400_000.0, 5_000_000.0):
            with self.subTest(budget=budget):
                before = _solve(gain, PLANNED, budget)
                same = _solve(gain, PLANNED, budget, objective_cost=dict(PLANNED))
                self.assertEqual(before["assignment"], same["assignment"])
                self.assertEqual(list(before["assignment"]), list(same["assignment"]))  # 배정 순서까지
                for key in ("spend_krw", "expected_gain_krw", "expected_net_krw", "n_upgraded",
                            "n_candidates_positive_net"):
                    self.assertEqual(before[key], same[key], key)
                self.assertEqual(optimize_budget(gain, PLANNED, budget), before["assignment"])

    def test_first_edition_result_has_no_new_keys(self) -> None:
        result = _solve(_gain(), PLANNED, 400_000.0)
        self.assertEqual(sorted(result), sorted([
            "assignment", "budget_krw", "spend_krw", "expected_gain_krw", "expected_net_krw", "n_upgraded",
            "objective", "n_candidates_positive_net"]))

    def test_budget_is_kept_at_planned_cost(self) -> None:
        """목적식 비용이 아무리 작아도 예산은 계획 단가의 합으로 지킨다."""
        gain = _gain()
        cheap = {"T1": 400.0, "T2": 280.0, "T3": 300.0, "T4": 30.0}
        for budget in (10_000.0, 200_000.0, 900_000.0):
            with self.subTest(budget=budget):
                result = _solve(gain, PLANNED, budget, objective_cost=cheap)
                planned_sum = sum(PLANNED[t] for t in result["assignment"].values())
                self.assertLessEqual(planned_sum, budget + 1e-6)
                self.assertEqual(result["spend_krw"], planned_sum)
                self.assertEqual(result["objective_cost_krw"], cheap)
                self.assertAlmostEqual(result["objective_spend_krw"],
                                       sum(cheap[t] for t in result["assignment"].values()))
                self.assertAlmostEqual(result["expected_net_krw"],
                                       result["expected_gain_krw"] - result["objective_spend_krw"])
                self.assertAlmostEqual(result["expected_net_at_planned_cost_krw"],
                                       result["expected_gain_krw"] - planned_sum)

    def test_expected_cost_makes_a_coupon_a_candidate(self) -> None:
        """쿠폰의 기대 증분가치 1,000원 — 계획 단가 3,030원으로는 손해라 빠지고, 예상 비용 285원으로는 고른다."""
        gain = pd.DataFrame({"T2": [1000.0]}, index=["C1"])
        self.assertEqual(optimize_budget(gain, {"T2": 3030.0}, 10_000.0), {})
        self.assertEqual(optimize_budget(gain, {"T2": 3030.0}, 10_000.0, objective_cost={"T2": 285.0}), {"C1": "T2"})
        # 예산이 계획 단가보다 작으면 예상 비용이 싸도 보내지 않는다.
        self.assertEqual(optimize_budget(gain, {"T2": 3030.0}, 3_000.0, objective_cost={"T2": 285.0}), {})

    def test_upgrade_follows_objective_net_and_spends_planned_delta(self) -> None:
        """알림(순 970) 뒤 쿠폰(순 1,715)으로 올린다 — 올리는 값은 목적식, 쓰는 예산은 계획 단가 차이."""
        gain = pd.DataFrame({"T2": [2000.0], "T4": [1000.0]}, index=["C1"])
        planned = {"T2": 3030.0, "T4": 60.0}
        expected = {"T2": 285.0, "T4": 30.0}
        self.assertEqual(optimize_budget(gain, planned, 10_000.0), {"C1": "T4"})          # 1판: 쿠폰은 손해
        result = _solve(gain, planned, 10_000.0, objective_cost=expected)
        self.assertEqual(result["assignment"], {"C1": "T2"})
        self.assertEqual(result["n_upgraded"], 1)
        self.assertEqual(result["spend_krw"], 3030.0)
        # 남은 예산이 계획 단가 차이(2,970)보다 작으면 올리지 않는다.
        self.assertEqual(optimize_budget(gain, planned, 3_000.0, objective_cost=expected), {"C1": "T4"})

    def test_negative_gain_is_never_chosen(self) -> None:
        gain = pd.DataFrame({"T2": [-500.0, 50.0], "T4": [-10.0, -1.0]}, index=["C1", "C2"])
        result = optimize_budget(gain, {"T2": 3030.0, "T4": 60.0}, 100_000.0, objective_cost={"T2": 0.0, "T4": 0.0})
        self.assertEqual(result, {"C2": "T2"})

    def test_bad_objective_cost_is_rejected(self) -> None:
        gain = _gain(20)
        for bad in ({"T1": 1.0, "T2": 1.0, "T3": 1.0},                       # 팔 하나 없음
                    {**PLANNED, "T2": None}, {**PLANNED, "T2": math.nan},
                    {**PLANNED, "T2": math.inf}, {**PLANNED, "T2": -1.0}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                optimize_budget(gain, PLANNED, 100_000.0, objective_cost=bad)


def _scores(n: int = 300, seed: int = 5) -> dict:
    rng = np.random.default_rng(seed)
    ids = [f"C{i:05d}" for i in range(n)]
    return {
        "churn_p": pd.Series(rng.uniform(0, 1, n), index=ids),
        "cate": pd.DataFrame({t: rng.normal(0.05, 0.1, n) for t in ("T1", "T2", "T3", "T4")}, index=ids),
        "clv": pd.Series(rng.uniform(10_000, 200_000, n), index=ids),
        "margin_rate": 0.27,
        "days_since_last_purchase": pd.Series(rng.integers(0, 120, n), index=ids),
        "lifetime_order_count": pd.Series(rng.integers(0, 10, n), index=ids),
        "eligible": pd.Series(True, index=ids),
    }


@unittest.skipUnless(DEPS, REASON)
class PlanS5(unittest.TestCase):
    def test_default_plan_is_unchanged(self) -> None:
        scores = _scores()
        first = strategies.plan("S5", scores, 300_000.0, PLANNED)
        self.assertEqual(first, strategies.plan("S5", scores, 300_000.0, PLANNED, objective_costs=None))
        self.assertEqual(first, strategies.plan("S5", scores, 300_000.0, PLANNED, objective_costs=dict(PLANNED)))

    def test_expected_costs_change_only_s5(self) -> None:
        scores = _scores()
        cheap = {"T1": 400.0, "T2": 280.0, "T3": 300.0, "T4": 30.0}
        second = strategies.plan("S5", scores, 300_000.0, PLANNED, objective_costs=cheap)
        self.assertLessEqual(sum(PLANNED[t] for t in second.values()), 300_000.0)
        self.assertNotEqual(second, strategies.plan("S5", scores, 300_000.0, PLANNED))
        for other in ("S2", "S3", "S4", "S6"):
            with self.subTest(strategy=other), self.assertRaises(ValueError):
                strategies.plan(other, scores, 300_000.0, PLANNED, objective_costs=cheap)


def _event(customer: str, kind: str, at: datetime, **extra) -> dict:
    base = {
        "event_id": f"E-{customer}-{kind}-{at.isoformat()}-{extra.get('order_id', '')}",
        "customer_id": customer, "timestamp": at.isoformat(timespec="milliseconds"), "event_type": kind,
        "order_id": None, "order_amount": None, "coupon_id": None, "campaign_id": None, "treatment_id": None,
        "simulator_version": "sim-test", "random_seed": 1,
    }
    base.update(extra)
    return base


def _write_partitioned(root: Path, events: list[dict]) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    by_day: dict[str, list[dict]] = {}
    for event in events:
        by_day.setdefault(event["timestamp"][:10], []).append(event)
    for day, rows in by_day.items():
        folder = root / "events" / f"date={day}"
        folder.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.Table.from_pylist(rows), folder / "part-0000.parquet")


def _rct_events() -> tuple[list[dict], dict[str, str]]:
    """T1 3명 · T2 10명 · T4 4명 · T0 5명. T3 은 배정 없음."""
    assignment = {f"A{i}": "T1" for i in range(3)}
    assignment.update({f"B{i}": "T2" for i in range(10)})
    assignment.update({f"D{i}": "T4" for i in range(4)})
    assignment.update({f"Z{i}": "T0" for i in range(5)})
    inside = T1_AT + timedelta(days=3)
    events: list[dict] = []
    for customer, arm in assignment.items():
        if arm != "T0":
            events.append(_event(customer, "push_sent", T1_AT, campaign_id="RCT", treatment_id=arm))
    # T1 — 무료배송 기준(40,000원) 미달 주문 2건, 기준 이상 1건
    events += [
        _event("A0", "purchase", inside, order_id="O-A0-1", order_amount=20_000, treatment_id="T1"),
        _event("A0", "purchase", inside + timedelta(days=5), order_id="O-A0-2", order_amount=39_999, treatment_id="T1"),
        _event("A1", "purchase", inside, order_id="O-A1-1", order_amount=55_000, treatment_id="T1"),
    ]
    # T2 — 쿠폰을 쓴 주문 1건, 안 쓴 주문 1건
    events += [
        _event("B0", "purchase", inside, order_id="O-B0-1", order_amount=45_000, treatment_id="T2"),
        _event("B0", "coupon_use", inside, order_id="O-B0-1", coupon_id="CP-T2", treatment_id="T2"),
        _event("B1", "purchase", inside, order_id="O-B1-1", order_amount=12_000, treatment_id="T2"),
    ]
    # 대조군 · 창 밖 — 세지 않는다
    events += [
        _event("Z0", "purchase", inside, order_id="O-Z0-1", order_amount=10_000),
        _event("B2", "purchase", T1_AT - timedelta(days=1), order_id="O-B2-0", order_amount=45_000),
        _event("B2", "coupon_use", T2_AT, order_id="O-B2-9", coupon_id="CP-T2", treatment_id="T2"),
        _event("B3", "page_view", inside),
    ]
    return events, assignment


@unittest.skipUnless(DEPS and PARQUET and YAML, "BLOCKED: numpy/pandas/pyarrow/PyYAML 미설치")
class ExpectedCostEstimate(unittest.TestCase):
    def setUp(self) -> None:
        from src.orchestration import run_sprint as rs

        self.rs = rs
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.events, self.assignment = _rct_events()
        _write_partitioned(self.root, self.events)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_window_read_matches_full_read(self) -> None:
        """날짜 폴더를 좁혀 읽은 것 = 전량을 읽어 같은 조건으로 거른 것. 시작 시각은 포함, 끝 시각은 제외."""
        from src.measurement import sink, timeparse

        fast = self.rs.economic_events_between(self.root, T1_AT, T2_AT)
        full = [
            event for event in sink.read_events(self.root)
            if (event.get("event_type") in self.rs.ECONOMIC_EVENT_TYPES or isinstance(event.get("campaign_id"), str))
            and T1_AT <= timeparse.parse_datetime(event["timestamp"]) < T2_AT
        ]
        key = lambda event: event["event_id"]  # noqa: E731
        self.assertEqual(sorted(fast, key=key), sorted(full, key=key))
        ids = {event["event_id"] for event in fast}
        self.assertTrue(any(event["timestamp"].startswith("2025-06-30T00:00:00") for event in fast))  # t1 포함
        self.assertFalse(any("O-B2-9" in i or "O-B2-0" in i for i in ids))                            # t2 · t1 전 제외
        self.assertFalse(any(event["event_type"] == "page_view" for event in fast))

    def test_unpartitioned_root_falls_back_to_full_read(self) -> None:
        with tempfile.TemporaryDirectory() as other:
            folder = Path(other) / "events"
            folder.mkdir(parents=True)
            with (folder / "part-0000.jsonl").open("w", encoding="utf-8") as handle:
                for event in self.events:
                    handle.write(json.dumps(event, ensure_ascii=False) + "\n")
            slow = self.rs.economic_events_between(Path(other), T1_AT, T2_AT)
        fast = self.rs.economic_events_between(self.root, T1_AT, T2_AT)
        self.assertEqual(sorted(e["event_id"] for e in slow), sorted(e["event_id"] for e in fast))

    def test_expected_cost_per_arm(self) -> None:
        record = self.rs.s5_expected_costs(self.root, T1_AT, T2_AT, self.assignment, PLANNED)
        costs = record["objective_costs_krw"]
        # T1: 알림 3 × 30 + 기준 미달 주문 2 × 3,000 = 6,090 → ÷ 3
        self.assertAlmostEqual(costs["T1"], 6090 / 3)
        # T2: 알림 10 × 30 + 쿠폰을 쓴 주문 1 × 3,000 = 3,300 → ÷ 10
        self.assertAlmostEqual(costs["T2"], 330.0)
        # T4: 알림 4 × 30 → ÷ 4
        self.assertAlmostEqual(costs["T4"], 30.0)
        # T3: 배정 0명 — 계획 단가로 두고 사유를 남긴다(0 원이 아니다)
        self.assertEqual(costs["T3"], PLANNED["T3"])
        self.assertEqual(record["arms"]["T3"]["objective_cost_source"], "planned")
        self.assertIn("배정 고객이 없다", record["arms"]["T3"]["fallback"])
        self.assertEqual(record["n_arms_fallback_to_planned"], 1)
        self.assertEqual(record["arms"]["T2"]["n_assigned"], 10)
        self.assertEqual(record["arms"]["T2"]["n_coupon_use_orders"], 1)
        self.assertEqual(record["arms"]["T2"]["components"]["coupon_cost"]["value"], 3000)
        self.assertEqual(record["arms"]["T1"]["components"]["shipping_subsidy"]["value"], 6000)
        self.assertEqual(record["basis"], "expected")
        self.assertEqual(record["budget_costs_krw"], PLANNED)
        self.assertEqual(record["input_evidence"]["events_dir_exists"], True)
        self.assertGreater(record["input_evidence"]["n_simulator_events"], 0)
        self.assertEqual(record["fallback_rules"], list(self.rs.S5_EXPECTED_COST_FALLBACK_RULES))
        self.assertEqual(record["arms"]["T2"]["n_coupon_use_events"], 1)
        self.assertEqual(record["arms"]["T2"]["n_coupon_use_unmatched"], 0)
        json.dumps(self.rs.to_jsonable(record), allow_nan=False)  # 결과 파일에 그대로 실린다

    def test_arm_without_cost_basis_falls_back_to_planned(self) -> None:
        """coupon_use 는 있는데 처치 ID 가 없으면 쿠폰 비용이 계산 불가다 — 그 팔만 계획 단가로 둔다."""
        inside = T1_AT + timedelta(days=2)
        extra = [
            _event("D0", "purchase", inside, order_id="O-D0-1", order_amount=60_000),
            _event("D0", "coupon_use", inside, order_id="O-D0-1", coupon_id="CP-?"),
        ]
        with tempfile.TemporaryDirectory() as other:
            _write_partitioned(Path(other), self.events + extra)
            record = self.rs.s5_expected_costs(Path(other), T1_AT, T2_AT, self.assignment, PLANNED)
        self.assertEqual(record["objective_costs_krw"]["T4"], PLANNED["T4"])
        self.assertIn("coupon_cost", record["arms"]["T4"]["fallback"])
        self.assertAlmostEqual(record["objective_costs_krw"]["T2"], 330.0)  # 다른 팔은 그대로

    def test_arm_with_neither_estimate_nor_planned_cost_is_not_run(self) -> None:
        planned = {arm: cost for arm, cost in PLANNED.items() if arm != "T3"}
        with self.assertRaises(self.rs.NotRun):
            self.rs.s5_expected_costs(self.root, T1_AT, T2_AT, self.assignment, planned)

    # ── PR #365 리뷰 1차 P2 — "비용이 0 이었다" 와 "셀 근거가 없었다" 를 가른다 ─────────────────────────────

    def _estimate(self, events: list[dict], assignment: dict[str, str], planned=PLANNED) -> dict:
        with tempfile.TemporaryDirectory() as other:
            _write_partitioned(Path(other), events)
            return self.rs.s5_expected_costs(Path(other), T1_AT, T2_AT, assignment, planned)

    def test_coupon_use_without_purchase_falls_back_to_planned(self) -> None:
        """리뷰 반례 1 — T2 배정 2명, 발송 1건 + coupon_use 1건, 같은 주문의 purchase 없음.

        주문 조립이 purchase 만 주문으로 만들어 쿠폰 비용이 ok/0 이 되고, 고치기 전에는 (30 + 0) ÷ 2 = 15원이
        게시됐다. 기대 증분가치 1,000원인 고객이 순가치 985원으로 T2 에 배정된다 — 계획 단가 3,030원이면 빠진다."""
        inside = T1_AT + timedelta(days=3)
        assignment = {"B0": "T2", "B1": "T2"}
        events = [
            _event("B0", "push_sent", T1_AT, campaign_id="RCT", treatment_id="T2"),
            _event("B0", "coupon_use", inside, order_id="O-B0-1", coupon_id="CP-T2", treatment_id="T2"),
        ]
        record = self._estimate(events, assignment)
        arm = record["arms"]["T2"]
        self.assertEqual(record["objective_costs_krw"]["T2"], PLANNED["T2"])       # 15원이 아니다
        self.assertEqual(arm["objective_cost_source"], "planned")
        self.assertIn("짝 purchase 가 없는 coupon_use 1건", arm["fallback"])
        self.assertEqual((arm["n_coupon_use_events"], arm["n_coupon_use_unmatched"]), (1, 1))
        # 측정 함수는 ok/0 을 낸다. 그 값은 팔 전체의 쿠폰 비용이 아니다 — 구성요소는 계산 불가, 0 은 부분합으로 따로(#365 후속)
        self.assertEqual(arm["components"]["coupon_cost"]["status"], "unavailable")
        self.assertIsNone(arm["components"]["coupon_cost"]["value"])
        self.assertEqual(arm["components"]["coupon_cost"]["reason_code"], "NO_SOURCE_EVENT")
        self.assertEqual(arm["coupon_cost_assembled_orders_only"]["metric"]["status"], "ok")
        self.assertEqual(arm["coupon_cost_assembled_orders_only"]["metric"]["value"], 0)
        self.assertNotIn("expected_cost_krw", arm)
        gain = pd.DataFrame({"T2": [1000.0]}, index=["C1"])
        budget_costs = {"T2": PLANNED["T2"]}
        self.assertEqual(optimize_budget(gain, budget_costs, 10_000.0, objective_cost={"T2": 15.0}), {"C1": "T2"})
        self.assertEqual(optimize_budget(gain, budget_costs, 10_000.0,
                                         objective_cost={"T2": record["objective_costs_krw"]["T2"]}), {})

    def test_partial_coupon_sum_is_not_published_as_the_arm_coupon_cost(self) -> None:
        """#365 승인 리뷰 후속(P3) — 짝 있는 쿠폰 1건 + 짝 없는 쿠폰 1건. 고치기 전에는 짝 있는 1건의 부분합이
        components.coupon_cost 에 ok 로 남아 팔 전체의 쿠폰 비용처럼 읽혔다. 이제 구성요소는 계산 불가이고 부분합은
        이름을 달고 따로 남는다. 배정에 쓰는 값(계획 단가)은 그대로다."""
        inside = T1_AT + timedelta(days=3)
        assignment = {"B0": "T2", "B1": "T2"}
        events = [
            _event("B0", "push_sent", T1_AT, campaign_id="RCT", treatment_id="T2"),
            _event("B1", "push_sent", T1_AT, campaign_id="RCT", treatment_id="T2"),
            _event("B0", "purchase", inside, order_id="O-B0-1", order_amount=45_000, treatment_id="T2"),
            _event("B0", "coupon_use", inside, order_id="O-B0-1", coupon_id="CP-T2", treatment_id="T2"),
            _event("B1", "coupon_use", inside, order_id="O-B1-1", coupon_id="CP-T2", treatment_id="T2"),  # 짝 없음
        ]
        record = self._estimate(events, assignment)
        arm = record["arms"]["T2"]
        self.assertEqual(record["objective_costs_krw"]["T2"], PLANNED["T2"])
        self.assertEqual((arm["n_coupon_use_events"], arm["n_coupon_use_unmatched"]), (2, 1))
        coupon = arm["components"]["coupon_cost"]
        self.assertEqual((coupon["status"], coupon["value"], coupon["reason_code"]), ("unavailable", None, "NO_SOURCE_EVENT"))
        self.assertIn("coupon_use 1건", coupon["reason_detail"])
        self.assertEqual(coupon["unit"], "krw")
        partial = arm["coupon_cost_assembled_orders_only"]
        self.assertEqual(partial["metric"]["status"], "ok")
        self.assertEqual(partial["metric"]["value"], 3000)                # 짝 있는 1건만 센 값(리뷰 반례의 3,000원)
        self.assertIn("부분합", partial["note"])
        self.assertIn("목적식에 쓰지 않는다", partial["note"])
        # 다른 구성요소는 그대로 ok 다
        self.assertEqual(arm["components"]["message_cost"]["status"], "ok")
        self.assertEqual(arm["components"]["shipping_subsidy"]["status"], "ok")

    def test_matched_coupons_keep_the_measured_component(self) -> None:
        """대조군 — 짝 없는 쿠폰이 없으면 구성요소는 측정 함수의 값 그대로이고 부분합 키가 없다."""
        inside = T1_AT + timedelta(days=3)
        events = [
            _event("B0", "push_sent", T1_AT, campaign_id="RCT", treatment_id="T2"),
            _event("B0", "purchase", inside, order_id="O-B0-1", order_amount=45_000, treatment_id="T2"),
            _event("B0", "coupon_use", inside, order_id="O-B0-1", coupon_id="CP-T2", treatment_id="T2"),
        ]
        arm = self._estimate(events, {"B0": "T2", "B1": "T2"})["arms"]["T2"]
        self.assertIsNone(arm["fallback"])
        self.assertEqual(arm["components"]["coupon_cost"]["status"], "ok")
        self.assertEqual(arm["components"]["coupon_cost"]["value"], 3000)
        self.assertNotIn("coupon_cost_assembled_orders_only", arm)

    def test_coupon_use_without_order_id_falls_back_to_planned(self) -> None:
        inside = T1_AT + timedelta(days=3)
        events = [
            _event("B0", "push_sent", T1_AT, campaign_id="RCT", treatment_id="T2"),
            _event("B0", "purchase", inside, order_id="O-B0-1", order_amount=45_000, treatment_id="T2"),
            _event("B0", "coupon_use", inside, coupon_id="CP-T2", treatment_id="T2"),          # 주문 ID 없음
        ]
        record = self._estimate(events, {"B0": "T2", "B1": "T2"})
        self.assertEqual(record["objective_costs_krw"]["T2"], PLANNED["T2"])
        self.assertEqual(record["arms"]["T2"]["n_coupon_use_unmatched"], 1)

    def test_coupon_use_whose_purchase_is_outside_the_window_falls_back(self) -> None:
        """purchase 가 창 밖(t1 전)이고 coupon_use 만 창 안이면 그 창에서는 짝이 없다."""
        events = [
            _event("B0", "push_sent", T1_AT, campaign_id="RCT", treatment_id="T2"),
            _event("B0", "purchase", T1_AT - timedelta(seconds=1), order_id="O-B0-1", order_amount=45_000,
                   treatment_id="T2"),
            _event("B0", "coupon_use", T1_AT, order_id="O-B0-1", coupon_id="CP-T2", treatment_id="T2"),
        ]
        record = self._estimate(events, {"B0": "T2"})
        self.assertEqual(record["objective_costs_krw"]["T2"], PLANNED["T2"])
        self.assertEqual(record["arms"]["T2"]["objective_cost_source"], "planned")

    def test_missing_window_input_is_not_run(self) -> None:
        """리뷰 반례 2 — 이벤트 폴더가 없으면 고치기 전에는 배정 고객이 있는 모든 팔이 0원으로 게시됐다.

        창 전체의 입력 근거가 없으면 예상 비용을 만들지 않는다(NotRun). 계획 단가가 있어도 팔 전부를 계획 단가로
        채워 1판과 같은 배정을 2판으로 내지 않는다."""
        assignment = {"A0": "T1", "B0": "T2", "C0": "T3", "D0": "T4"}
        with tempfile.TemporaryDirectory() as empty:
            with self.assertRaises(self.rs.NotRun) as no_folder:
                self.rs.s5_expected_costs(Path(empty), T1_AT, T2_AT, assignment, PLANNED)
            (Path(empty) / "events").mkdir()
            with self.assertRaises(self.rs.NotRun) as no_files:
                self.rs.s5_expected_costs(Path(empty), T1_AT, T2_AT, assignment, PLANNED)
        self.assertIn("이벤트 폴더가 없다", str(no_folder.exception))
        self.assertIn("이벤트 파일이 없다", str(no_files.exception))
        # 파일은 있는데 창 안의 기록이 하나도 없다
        outside = [_event("B0", "push_sent", T1_AT - timedelta(days=50), campaign_id="OLD", treatment_id="T2"),
                   _event("B0", "page_view", T1_AT + timedelta(days=1))]
        with self.assertRaises(self.rs.NotRun) as no_events:
            self._estimate(outside, assignment)
        self.assertIn("0건", str(no_events.exception))
        # 대체할 계획 단가가 없어도 같은 not_run 이다
        with tempfile.TemporaryDirectory() as empty, self.assertRaises(self.rs.NotRun):
            self.rs.s5_expected_costs(Path(empty), T1_AT, T2_AT, assignment, {})

    def test_arm_without_any_event_falls_back_while_others_are_estimated(self) -> None:
        """창에 다른 팔의 기록은 있는데 한 팔 고객의 이벤트가 0건 — 그 팔만 계획 단가(0 원이 아니다)."""
        events = [_event("B0", "push_sent", T1_AT, campaign_id="RCT", treatment_id="T2")]
        record = self._estimate(events, {"B0": "T2", "D0": "T4", "D1": "T4"})
        self.assertAlmostEqual(record["objective_costs_krw"]["T2"], 30.0)
        self.assertEqual(record["arms"]["T2"]["objective_cost_source"], "expected")
        self.assertEqual(record["objective_costs_krw"]["T4"], PLANNED["T4"])
        self.assertIn("이벤트가 0건", record["arms"]["T4"]["fallback"])
        # 그 팔의 계획 단가도 없으면 not_run
        with self.assertRaises(self.rs.NotRun):
            self._estimate(events, {"B0": "T2", "D0": "T4"}, planned={"T1": 3030.0, "T2": 3030.0, "T3": 7030.0})

    def test_observed_zero_cost_is_kept(self) -> None:
        """그 팔의 기록이 있고 비용 이벤트가 없으면 0 원 그대로다 — 계획 단가로 바꾸지 않는다."""
        inside = T1_AT + timedelta(days=3)
        events = [
            _event("D0", "purchase", inside, order_id="O-D0-1", order_amount=60_000),   # 발송 · 쿠폰 없음
            _event("B0", "push_sent", T1_AT, campaign_id="RCT", treatment_id="T2"),
            _event("B0", "purchase", inside, order_id="O-B0-1", order_amount=45_000, treatment_id="T2"),
        ]
        record = self._estimate(events, {"D0": "T4", "D1": "T4", "B0": "T2", "B1": "T2"})
        self.assertEqual(record["objective_costs_krw"]["T4"], 0.0)
        self.assertEqual(record["arms"]["T4"]["objective_cost_source"], "expected")
        self.assertIsNone(record["arms"]["T4"]["fallback"])
        self.assertAlmostEqual(record["objective_costs_krw"]["T2"], 15.0)            # 발송 1건 ÷ 2명 — 쿠폰을 쓰지 않았다
        self.assertEqual(record["arms"]["T2"]["components"]["coupon_cost"]["value"], 0)
        self.assertEqual(record["arms"]["T2"]["n_coupon_use_events"], 0)


@unittest.skipUnless(DEPS and YAML, "BLOCKED: numpy/pandas/PyYAML 미설치")
class Switch(unittest.TestCase):
    def test_default_is_the_first_edition(self) -> None:
        from src.orchestration import run_sprint as rs

        self.assertEqual(rs.SprintConfig(seed=1, num_customers=10, profile="small", out=Path("x")).s5_objective_cost,
                         "planned")
        args = rs.build_parser().parse_args(["--out", "x"])
        self.assertEqual(args.s5_objective_cost, "planned")
        args = rs.build_parser().parse_args(["--out", "x", "--s5-objective-cost", "expected"])
        self.assertEqual(args.s5_objective_cost, "expected")
        self.assertEqual(rs.S5_OBJECTIVE_COSTS, ("planned", "expected"))

    def test_unknown_value_stops_before_the_run(self) -> None:
        import io
        from contextlib import redirect_stderr

        from src.orchestration import run_sprint as rs

        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            rs.build_parser().parse_args(["--out", "x", "--s5-objective-cost", "realized"])
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError):
            rs.run(rs.SprintConfig(seed=1, num_customers=10, profile="small", out=Path(tmp) / "out",
                                   results_root=Path(tmp) / "results", s5_objective_cost="realized"))


if __name__ == "__main__":
    unittest.main()
