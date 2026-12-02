"""#220 · DR-226 H3 — `scripts/ai_vs_rule.py` 의 고객별 기여이익 분해 · 쌍 부트스트랩 · 판정 · Balance Check.

합성 이벤트 · 묶음만 쓴다(실행 · 시뮬레이터를 부르지 않는다). 고객별 값은 측정 계층 함수를 그대로 부르므로,
여기서 보는 것은 "고객으로 나눠 더한 값 − 고정비 = 분기 전체에 한 번 부른 값" 과 판정 규칙의 경계다.
"""

from __future__ import annotations

import importlib.util
import io
import json
import math
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "ai_vs_rule.py"

try:
    import numpy as np
    import pandas as pd
    import yaml  # noqa: F401 — 경제 설정을 읽는다
    _DEPS = True
except ImportError:  # 의존성 없는 잡 — 이 파일 전체를 건너뛴다
    _DEPS = False

KST = timezone(timedelta(hours=9))


def _load():
    """스크립트를 모듈로 한 번 읽는다. dataclass 가 모듈을 찾으므로 sys.modules 에 먼저 올린다."""
    if "ai_vs_rule" in sys.modules:
        return sys.modules["ai_vs_rule"]
    spec = importlib.util.spec_from_file_location("ai_vs_rule", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["ai_vs_rule"] = module
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless(_DEPS, "numpy · pandas · PyYAML 필요")
class CustomerProfitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from src.measurement import config_loader

        cls.m = _load()
        cls.config = config_loader.load_economic_config(REPO_ROOT / "config" / "economic_config.yaml").cost_accounting

    def _bundle(self, orders):
        """orders: order_id → (고객, 단가, 원가, 할인, 배송비, 받은 배송비, 주문 금액)."""
        from src.measurement import economics as ec
        from src.measurement import exchange as ex
        from src.measurement.sink import EventSource

        return ex.ExchangeBundle(
            source=EventSource.SIMULATOR, root=Path("unused"), manifest={},
            generated_at=datetime(2025, 5, 1, tzinfo=KST),
            signup_dates={c: date(2025, 1, 1) for c in ("c1", "c2", "c3", "c4")},
            product_ids=frozenset({"p1"}),
            orders={oid: ex.ExchangeOrder(
                order_id=oid, customer_id=cust, order_amount=amount, discount=discount,
                shipping_fee=fee, shipping_charged=charged,
                items=(ec.OrderItem(product_id="p1", quantity=1, unit_price=price, unit_cost=cost),),
            ) for oid, (cust, price, cost, discount, fee, charged, amount) in orders.items()},
        )

    @staticmethod
    def _sim(event):
        return {**event, "simulator_version": "test", "random_seed": 1}

    def _world(self):
        bundle = self._bundle({
            "o1": ("c1", 50_000, 20_000, 0, 3_000, 0, 50_000),        # 배송보조 3,000 관측
            "o2": ("c1", 30_000, 12_000, 3_000, 3_000, 3_000, 27_000),
            "o3": ("c2", 80_000, 40_000, 7_000, 0, 0, 73_000),
        })
        events = [
            self._sim({"event_type": "push_sent", "customer_id": "c1", "campaign_id": "k1"}),
            self._sim({"event_type": "push_sent", "customer_id": "c1", "campaign_id": "k1"}),
            self._sim({"event_type": "push_sent", "customer_id": "c3", "campaign_id": "k1"}),
            self._sim({"event_type": "purchase", "customer_id": "c1", "order_id": "o1", "order_amount": 50_000}),
            self._sim({"event_type": "coupon_use", "customer_id": "c1", "order_id": "o2", "campaign_id": "k1"}),
            self._sim({"event_type": "purchase", "customer_id": "c1", "order_id": "o2", "order_amount": 27_000,
                       "treatment_id": "T2"}),
            self._sim({"event_type": "purchase", "customer_id": "c2", "order_id": "o3", "order_amount": 73_000}),
            self._sim({"event_type": "coupon_click", "customer_id": "c2", "campaign_id": "k2"}),  # 캠페인 수에만
            # 커머스 출처 — 측정 계층처럼 빼야 한다(같은 주문 ID 라도)
            {"event_type": "purchase", "customer_id": "c2", "order_id": "o3", "order_amount": 999_999},
        ]
        return events, bundle

    def test_customer_sum_minus_fixed_equals_the_measurement_total(self) -> None:
        events, bundle = self._world()
        branch = self.m.customer_profit(events, bundle, self.config, bundle.signup_dates)
        self.assertEqual({"c1", "c2", "c3"}, set(branch.per_customer))
        self.assertEqual(0.0, self.m.residual(branch))
        self.assertEqual(2 * self.config.campaign_fixed_cost_krw, branch.fixed_cost)  # k1 · k2
        msg = self.config.message_cost_krw
        self.assertEqual(50_000 + 27_000 - 20_000 - 12_000 - 3_000 - 2 * msg, branch.per_customer["c1"])
        self.assertEqual(73_000 - 40_000, branch.per_customer["c2"])
        self.assertEqual(-msg, branch.per_customer["c3"])

    def test_event_without_customer_id_is_an_input_error(self) -> None:
        events, bundle = self._world()
        events.append(self._sim({"event_type": "push_sent", "campaign_id": "k1"}))
        with self.assertRaises(self.m.InputError):
            self.m.customer_profit(events, bundle, self.config, bundle.signup_dates)

    def test_customer_outside_the_roster_is_an_input_error(self) -> None:
        events, bundle = self._world()
        with self.assertRaises(self.m.InputError):
            self.m.customer_profit(events, bundle, self.config, {"c1", "c2"})

    def test_order_without_cost_basis_is_an_input_error_not_zero(self) -> None:
        events, bundle = self._world()
        events.append(self._sim({"event_type": "purchase", "customer_id": "c4", "order_id": "o9",
                                 "order_amount": 10_000}))
        with self.assertRaises(self.m.InputError):
            self.m.customer_profit(events, bundle, self.config, bundle.signup_dates)


@unittest.skipUnless(_DEPS, "numpy · pandas · PyYAML 필요")
class BootstrapAndVerdictTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.m = _load()

    def _branch(self, values, fixed=0.0, customers=("a", "b", "c", "d")):
        return self.m.BranchProfit(per_customer=values, fixed_cost=fixed,
                                   total=math.fsum(values.values()) - fixed, customers=frozenset(customers))

    def test_dr226_constants_are_fixed(self) -> None:
        self.assertEqual(10_000, self.m.BOOTSTRAP_B)
        self.assertEqual(20260910, self.m.BOOTSTRAP_SEED)
        self.assertEqual(0.95, self.m.CI_LEVEL)
        self.assertEqual(("S5", "S1"), self.m.PRIMARY)
        self.assertEqual(("S6", "S1"), self.m.SECONDARY)
        self.assertEqual(0.1, self.m.SMD_THRESHOLD)
        self.assertEqual(("T0", "T1", "T2", "T3", "T4"), self.m.REQUIRED_ARMS)
        self.assertEqual(2, self.m.MIN_ARM_N)
        self.assertEqual((0, 1, 2, 3), (self.m.EXIT_OK, self.m.EXIT_MISMATCH, self.m.EXIT_INPUT, self.m.EXIT_B9))
        self.assertEqual(("S1", "S5", "S6"), self.m.ANALYZED_BRANCHES)

    def test_cli_cannot_change_the_rule(self) -> None:
        for argv in (["somewhere", "--out", "x.json", "--seed", "1"], ["somewhere", "--blind", "-B", "100"]):
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                self.m.main(argv)

    def test_paired_diffs_fill_absent_customers_with_zero_and_carry_fixed_cost(self) -> None:
        diffs, constant = self.m.paired_diffs(self._branch({"a": 5.0, "b": 1.0}, fixed=30.0),
                                              self._branch({"a": 2.0, "c": 4.0}, fixed=10.0))
        self.assertEqual([3.0, 1.0, -4.0, 0.0], diffs.tolist())  # a b c d
        self.assertEqual(20.0, constant)

    def test_different_rosters_are_an_input_error(self) -> None:
        with self.assertRaises(self.m.InputError):
            self.m.paired_diffs(self._branch({}), self._branch({}, customers=("a", "b")))

    def test_bootstrap_is_reproducible_and_exact_for_a_constant_difference(self) -> None:
        diffs = np.array([1.0] * 50)
        totals = self.m.bootstrap_totals(diffs, 7.0, b=450, chunk=200)
        self.assertEqual(450, len(totals))
        self.assertTrue(np.all(totals == 43.0))  # Σ 50 × 1 − 7
        rng = np.random.default_rng(0)
        noisy = rng.normal(size=300)
        first = self.m.bootstrap_totals(noisy, 0.0, b=300)
        self.assertTrue(np.array_equal(first, self.m.bootstrap_totals(noisy, 0.0, b=300)))
        self.assertFalse(np.array_equal(first, self.m.bootstrap_totals(noisy, 0.0, b=300, seed=1)))

    def test_interval_covers_the_point_for_a_symmetric_case(self) -> None:
        rng = np.random.default_rng(1)
        diffs = rng.normal(loc=0.0, scale=1.0, size=2_000)
        lower, upper = self.m.percentile_interval(self.m.bootstrap_totals(diffs, 0.0, b=2_000))
        self.assertLess(lower, diffs.sum())
        self.assertGreater(upper, diffs.sum())

    def test_verdict_boundaries(self) -> None:
        self.assertEqual(self.m.VERDICT_AI, self.m.verdict(0.01, 10.0))
        self.assertEqual(self.m.VERDICT_RULE, self.m.verdict(-10.0, -0.01))
        self.assertEqual(self.m.VERDICT_NONE, self.m.verdict(-1.0, 1.0))
        self.assertEqual(self.m.VERDICT_NONE, self.m.verdict(0.0, 5.0))   # 하한 0 은 '0 포함'
        self.assertEqual(self.m.VERDICT_NONE, self.m.verdict(-5.0, 0.0))
        self.assertNotIn("효과가 없다", self.m.VERDICT_NONE)


@unittest.skipUnless(_DEPS, "numpy · pandas · PyYAML 필요")
class BalanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.m = _load()

    def test_smd_known_values(self) -> None:
        self.assertAlmostEqual(1.0 / math.sqrt(2.0), self.m.smd([1.0, 3.0], [0.0, 2.0]))  # 평균 차 1 · 분산 2 · 2
        self.assertEqual(0.0, self.m.smd([2.0, 2.0], [2.0, 2.0]))
        self.assertEqual(math.inf, self.m.smd([3.0, 3.0], [2.0, 2.0]))
        self.assertTrue(math.isnan(self.m.smd([1.0], [1.0, 2.0])))

    @staticmethod
    def _arms(extra=None):
        """T0~T4 팔마다 2명 — c0 c1 → T0, c2 c3 → T1, …, c8 c9 → T4."""
        arms = {f"c{i}": f"T{i // 2}" for i in range(10)}
        arms.update(extra or {})
        return arms

    def _features(self, ids=None):
        ids = ids or [f"c{i}" for i in range(10)]
        values = [1.0 if i % 2 == 0 else 2.0 for i in range(len(ids))]
        return pd.DataFrame({name: values for name in self.m.BALANCE_COVARIATES},
                            index=pd.Index(ids, name="customer_id"))

    def test_balanced_arms_pass_and_unbalanced_fail(self) -> None:
        frame = self._features()
        arms = self._arms({"c99": "T1"})  # Feature Store 에 없는 고객 1명
        result = self.m.balance_check(frame, arms)
        self.assertTrue(result["all_pass"])
        self.assertEqual(1, result["n_without_features"])
        self.assertEqual({"T0": 0, "T1": 1, "T2": 0, "T3": 0, "T4": 0}, result["without_features_by_arm"])
        self.assertEqual({arm: 2 for arm in self.m.REQUIRED_ARMS}, result["arm_counts"])
        self.assertEqual(4 * len(self.m.BALANCE_COVARIATES), len(result["rows"]))
        frame.loc[["c2", "c3"], "recency"] = [9.0, 10.0]
        rows = self.m.balance_check(frame, arms)["rows"]
        failed = [(r["arm"], r["covariate"]) for r in rows if not r["pass"]]
        self.assertEqual([("T1", "recency")], failed)

    def test_an_arm_missing_from_the_feature_store_is_an_input_error_not_a_pass(self) -> None:
        """#344 리뷰 — T4 특징 행을 전부 빼면 남은 팔만으로 all_pass 였다. T0 만 남기면 0행으로 통과였다."""
        with self.assertRaises(self.m.InputError):
            self.m.balance_check(self._features([f"c{i}" for i in range(8)]), self._arms())
        with self.assertRaises(self.m.InputError):
            self.m.balance_check(self._features(["c0", "c1"]), self._arms())

    def test_missing_or_extra_arms_in_the_assignment_are_an_input_error(self) -> None:
        frame = self._features()
        without_t4 = {k: v for k, v in self._arms().items() if v != "T4"}
        for arms in (without_t4, {"c0": "T0", "c1": "T0"}, self._arms({"c5": "T5"})):
            with self.assertRaises(self.m.InputError):
                self.m.balance_check(frame, arms)

    def test_fewer_than_two_non_missing_values_is_an_input_error(self) -> None:
        frame = self._features()
        frame.loc["c2", "aov_90d"] = float("nan")  # T1 의 aov_90d 결측 아닌 값 1명
        with self.assertRaises(self.m.InputError):
            self.m.balance_check(frame, self._arms())

    def test_missing_values_get_their_own_row(self) -> None:
        frame = self._features([f"c{i}" for i in range(10)] + ["c10"])
        frame.loc["c2", "aov_90d"] = float("nan")
        rows = self.m.balance_check(frame, self._arms({"c10": "T1"}))["rows"]
        names = [r["covariate"] for r in rows if r["arm"] == "T1"]
        self.assertIn("aov_90d__missing", names)
        self.assertEqual(2, next(r for r in rows if r["arm"] == "T1" and r["covariate"] == "aov_90d")["n_treated"])

    def test_feature_store_customer_column_becomes_the_index(self) -> None:
        """Feature Store parquet 는 고객 ID 를 열로 싣는다 — 인덱스로 세우지 않으면 배정과 하나도 겹치지 않는다."""
        stored = self._features().reset_index()
        frame = self.m.index_by_customer(stored, "customer_id")
        self.assertEqual("customer_id", frame.index.name)
        self.assertTrue(self.m.balance_check(frame, self._arms())["all_pass"])
        self.assertIs(frame, self.m.index_by_customer(frame, "customer_id"))
        with self.assertRaises(self.m.InputError):
            self.m.index_by_customer(stored.drop(columns=["customer_id"]), "customer_id")
        with self.assertRaises(self.m.InputError):
            self.m.index_by_customer(pd.concat([stored, stored.head(1)]), "customer_id")

    def test_duplicate_customer_index_is_an_input_error_in_both_forms(self) -> None:
        """#344 리뷰 — 이미 customer_id 인덱스인 표는 중복 확인 없이 바로 돌려줬다."""
        indexed = self._features()
        duplicated = pd.concat([indexed, indexed.head(1)])
        with self.assertRaises(self.m.InputError):
            self.m.index_by_customer(duplicated, "customer_id")
        with self.assertRaises(self.m.InputError):
            self.m.balance_check(duplicated, self._arms())

    def test_duplicate_customer_in_the_assignment_json_is_an_input_error(self) -> None:
        """JSON 기본 해석은 겹친 키를 뒤의 값으로 덮는다 — 배정표에서 고객이 겹쳐도 모른 채 지나간다."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rct.json"
            path.write_text('{"kind": "exploration_rct", "assignments": {"c1": "T0", "c1": "T1"}}', encoding="utf-8")
            with self.assertRaises(self.m.InputError):
                self.m._read_json(path)

    def test_missing_covariate_is_an_input_error(self) -> None:
        with self.assertRaises(self.m.InputError):
            self.m.balance_check(self._features().drop(columns=["recency"]), self._arms())


@unittest.skipUnless(_DEPS, "numpy · pandas · PyYAML 필요")
class RecordedValueTests(unittest.TestCase):
    """#344 리뷰 — 기록값 숫자 변환의 ValueError 가 traceback 으로 원 금액을 내보냈다. 이제 입력 오류다."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.m = _load()

    def test_unreadable_recorded_values_are_input_errors(self) -> None:
        for value in ("987654321.5x", None, True, float("inf"), float("nan"), [1]):
            with self.assertRaises(self.m.InputError):
                self.m._number(value, "기록값")
        self.assertEqual(12.5, self.m._number("12.5", "기록값"))
        details = {"S1": {"measured_economics": {"status": "ok", "metrics": {
            "contribution_profit": {"status": "ok", "value": "987654321.5x"}}}}}
        with self.assertRaises(self.m.InputError):
            self.m._recorded_profit(details, "S1")


def _event(i, customer, kind="purchase", **extra):
    return {"event_id": f"e{i}", "customer_id": customer, "timestamp": "2025-12-22T10:00:00+09:00",
            "event_type": kind, "simulator_version": "test", "random_seed": 1, **extra}


def _write_events(root: Path, events) -> None:
    part = root / "events" / "date=2025-12-22" / "part-0000.jsonl"
    part.parent.mkdir(parents=True, exist_ok=True)
    part.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events), encoding="utf-8")


def _b9_fixture(result="same", status="ok", run_id="R"):
    from src.orchestration import branch_invariance as bi

    digest = {"rows": 3, "sha256": "a" * 64}
    history = {"rows": 2, "sha256": "b" * 64}
    comparison = {"run_id": run_id, "strategy_details": {s: {"event_read_evidence": {
        "run_id": f"{run_id}-{s}", "public_stream_content": dict(digest), "history_content": dict(history)}}
        for s in bi.REQUIRED_BRANCHES}}
    report = {"run_id": run_id, "status": status, "complete": status == "ok",
              "result": result if status == "ok" else None, "history_content": dict(history),
              "branch_reads": {s: {"run_id": f"{run_id}-{s}", "content_verified": True,
                                   "public_stream_content": dict(digest)} for s in bi.REQUIRED_BRANCHES}}
    return comparison, report


@unittest.skipUnless(_DEPS, "numpy · pandas · PyYAML 필요")
class RunBindingTests(unittest.TestCase):
    """#344 리뷰 — 같은 실행인지 · B-9 선행 조건 · 분석이 읽는 분기 원본의 내용 지문."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.m = _load()

    def test_run_ids_must_all_be_present_and_equal(self) -> None:
        self.assertEqual("R", self.m.bind_run({"run_id": "R"}, {"run_id": "R"}, {"run_id": "R"}))
        for ids in (("R", "Q", "R"), ("R", "R", None), ("", "", ""), (None, None, None)):
            with self.assertRaises(self.m.InputError):
                self.m.bind_run({"run_id": ids[0]}, {"run_id": ids[1]}, {"run_id": ids[2]})

    def test_b9_same_needs_status_complete_result_and_matching_evidence(self) -> None:
        comparison, report = _b9_fixture()
        state = self.m.b9_state(report, comparison, "R")
        self.assertTrue(state["same"])
        self.assertEqual({}, state["evidence_problems"])
        comparison, report = _b9_fixture(result="differs")
        self.assertFalse(self.m.b9_state(report, comparison, "R")["same"])
        comparison, report = _b9_fixture(status="incomplete")
        self.assertFalse(self.m.b9_state(report, comparison, "R")["same"])
        comparison, report = _b9_fixture()
        report["branch_reads"]["S5"]["public_stream_content"] = {"rows": 3, "sha256": "c" * 64}
        state = self.m.b9_state(report, comparison, "R")
        self.assertFalse(state["same"])
        self.assertEqual(["S5"], sorted(state["evidence_problems"]))
        comparison, report = _b9_fixture()
        del report["branch_reads"]["S2"]   # 보고서에 한 분기의 근거가 없다
        self.assertFalse(self.m.b9_state(report, comparison, "R")["same"])

    def _recorded(self, history_events, branch_events):
        from src.decision.observation_contract import event_content_digest, event_content_hash

        history = [event_content_hash(e) for e in history_events]
        branch = [event_content_hash(e) for e in branch_events]
        return history, {"history_content": event_content_digest(history),
                         "public_stream_content": event_content_digest(history + branch)}

    def test_swapped_customer_attribution_is_caught_on_the_same_read(self) -> None:
        """#344 리뷰 — 두 고객의 S5 귀속만 바꾸면 분기 합계 · 점추정은 그대로라 identity 가 통과했다."""
        from src.orchestration import branch_invariance as bi

        branch_events = [_event(1, "c1", order_id="o1", order_amount=50_000),
                         _event(2, "c2", order_id="o2", order_amount=73_000),
                         _event(3, "c1", "page_view")]
        history, recorded = self._recorded([_event(0, "c9", "page_view")], branch_events)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "S5" / "raw"
            _write_events(root, branch_events)
            record = {"raw_root": str(root), "n_events_read": 2}
            run_meta = {"raw_roots": {"S5": str(root)}}
            with mock.patch.object(bi, "verify_branch_read", return_value=({"fingerprints": {}}, None)), \
                    mock.patch.object(bi, "_unchanged", return_value=True):
                events, problem = self.m.verified_events("S5", record, run_meta, recorded, None, history)
                self.assertIsNone(problem)
                self.assertEqual(["e1", "e2"], [e["event_id"] for e in events])

                swapped = [dict(e) for e in branch_events]
                swapped[0]["customer_id"], swapped[1]["customer_id"] = "c2", "c1"
                _write_events(root, swapped)
                events, problem = self.m.verified_events("S5", record, run_meta, recorded, None, history)
                self.assertIsNone(events)
                self.assertIn("분기 원본 내용이 실행 당시와 다르다", problem)

                _write_events(root, branch_events)
                _, problem = self.m.verified_events("S5", record, {"raw_roots": {"S5": str(Path(tmp) / "other")}},
                                                    recorded, None, history)
                self.assertIn("run_meta.raw_roots", problem)
                _, problem = self.m.verified_events("S5", {**record, "n_events_read": 3}, run_meta, recorded,
                                                    None, history)
                self.assertIn("경제 이벤트 수", problem)
            with mock.patch.object(bi, "verify_branch_read", return_value=(None, "분기 원본 재검증 실패 — 시험")), \
                    mock.patch.object(bi, "_unchanged", return_value=True):
                _, problem = self.m.verified_events("S5", record, run_meta, recorded, None, history)
                self.assertEqual("분기 원본 재검증 실패 — 시험", problem)
            with mock.patch.object(bi, "verify_branch_read", return_value=({"fingerprints": {}}, None)), \
                    mock.patch.object(bi, "_unchanged", return_value=False):
                _, problem = self.m.verified_events("S5", record, run_meta, recorded, None, history)
                self.assertIn("읽는 도중", problem)

    def test_economic_filter_matches_the_run(self) -> None:
        from src.measurement import sink
        from src.orchestration import run_sprint as rs

        events = [_event(1, "c1", order_id="o1", order_amount=1_000), _event(2, "c1", "page_view"),
                  _event(3, "c2", "coupon_clicked", campaign_id="k1"), _event(4, "c2", "push_sent", campaign_id="k1"),
                  _event(5, "c3", "coupon_use", order_id="o2"), _event(6, "c3", "search")]
        with tempfile.TemporaryDirectory() as tmp:
            _write_events(Path(tmp), events)
            ours = [e for e in sink.read_events(Path(tmp)) if self.m.is_economic(e)]
            self.assertEqual(rs.economic_events(Path(tmp)), ours)
            self.assertEqual(["e1", "e3", "e4", "e5"], [e["event_id"] for e in ours])

    def test_bundle_must_match_the_run_record(self) -> None:
        from types import SimpleNamespace

        made = datetime(2025, 12, 21, tzinfo=KST)
        bundle = SimpleNamespace(orders={"o1": 1, "o2": 2}, generated_at=made)
        record = {"bundle": {"status": "ok", "orders": 2, "generated_at": str(made)}}
        self.assertIsNone(self.m.bundle_problem(bundle, record))
        self.assertIsNone(self.m.bundle_problem(bundle, {"bundle": {**record["bundle"], "generated_at": made.isoformat()}}))
        for changed in ({"orders": 3}, {"generated_at": str(made + timedelta(seconds=1))}, {"status": "not_run"},
                        {"generated_at": "모름"}):
            self.assertIsNotNone(self.m.bundle_problem(bundle, {"bundle": {**record["bundle"], **changed}}))


def _write_json(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def _at_fixture(tmp, s6=None, planned=100.0, c_rule=200.0, exceeded=False, recorded_passed=True):
    root = Path(tmp)
    p1 = _write_json(root / "assign" / "S1.json", {"assignments": {"c1": "T3", "c2": "T3"}})
    p6 = _write_json(root / "assign" / "S6.json", {"assignments": s6 or {"c1": "T1", "c2": "T4"}})
    run_meta = {"assignment_files": {"strategies": {"S1": str(p1), "S6": str(p6)}},
                "budget": {"c_rule_planned_krw": c_rule, "planning_budget_krw": c_rule}}
    s6_detail = {"planned_cost_krw": planned,
                 "rule_target_check": {"passed": recorded_passed, "explicit_budget_krw": None},
                 "budget_guardrail": {"status": "ok", "c_rule_krw": c_rule,
                                      "planned": {"value_krw": planned, "exceeded": exceeded}}}
    return {"strategy_details": {"S6": s6_detail}}, run_meta


@unittest.skipUnless(_DEPS, "numpy · pandas · PyYAML 필요")
class AtStr01Tests(unittest.TestCase):
    """#343 리뷰 — S6 실측 ok 만으로는 AT-STR-01(S6 대상 = S1 대상 · 계획 비용 ≤ C_rule)을 알 수 없다."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.m = _load()

    def test_met_when_targets_equal_and_planned_cost_within_c_rule(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            check = self.m.at_str_01(*_at_fixture(tmp, s6={"c1": "T1", "c2": "T4", "c3": "T0"}))  # T0 은 대상이 아니다
            self.assertTrue(check["same_targets"])
            self.assertTrue(check["planned_within_c_rule"])
            self.assertTrue(check["matches_record"])
            self.assertTrue(check["met"])

    def test_not_met_cases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            check = self.m.at_str_01(*_at_fixture(tmp, s6={"c1": "T1", "c2": "T4", "c3": "T2"}))
            self.assertFalse(check["same_targets"])
            self.assertFalse(check["matches_record"])   # 실행 기록은 passed=True
            self.assertFalse(check["met"])
        with tempfile.TemporaryDirectory() as tmp:
            check = self.m.at_str_01(*_at_fixture(tmp, planned=300.0, exceeded=True, recorded_passed=False))
            self.assertFalse(check["planned_within_c_rule"])
            self.assertFalse(check["met"])
        with tempfile.TemporaryDirectory() as tmp:
            check = self.m.at_str_01(*_at_fixture(tmp, recorded_passed=False))
            self.assertFalse(check["matches_record"])
            self.assertFalse(check["met"])
        with tempfile.TemporaryDirectory() as tmp:
            comparison, run_meta = _at_fixture(tmp)
            del comparison["strategy_details"]["S6"]["rule_target_check"]
            with self.assertRaises(self.m.InputError):
                self.m.at_str_01(comparison, run_meta)


AMOUNT = "987654321.5"


@unittest.skipUnless(_DEPS, "numpy · pandas · PyYAML 필요")
class AnalyzeOrderAndBlindTests(unittest.TestCase):
    """합성 결과 폴더 — 같은 실행 · B-9 선행 조건 · blind 오류 출력(#344 리뷰)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.m = _load()

    def _run_dir(self, tmp, *, b9_result="same", ids=("R", "R", "R"), planned=100.0, write_b9=True):
        root = Path(tmp) / "run"
        arms = {f"c{i}": f"T{i // 2}" for i in range(10)}
        rct = _write_json(Path(tmp) / "assign" / "rct.json", {"kind": "exploration_rct", "assignments": arms})
        store = Path(tmp) / "store"
        store.mkdir(parents=True)
        frame = pd.DataFrame({"customer_id": list(arms), **{name: [1.0 if i % 2 == 0 else 2.0 for i in range(10)]
                                                             for name in self.m.BALANCE_COVARIATES}})
        frame.to_parquet(store / "features_t1.parquet")
        _write_json(store / "manifest.json", {"tables": {"features_t1": {"file": "features_t1.parquet",
                                                                          "index_name": "customer_id"}}})
        comparison_s6, at_meta = _at_fixture(tmp, planned=planned)
        comparison, report = _b9_fixture(result=b9_result, run_id=ids[0])
        report["run_id"] = ids[2]
        for strategy in self.m.ANALYZED_BRANCHES:
            comparison["strategy_details"][strategy]["measured_economics"] = {
                "raw_root": str(Path(tmp) / strategy / "raw"), "bundle_root": str(Path(tmp) / strategy / "exchange")}
        comparison["strategy_details"]["S6"].update(comparison_s6["strategy_details"]["S6"])
        comparison["strategies"] = [{"id": s, "incremental_profit_vs_S1": 0.0} for s in ("S1", "S5", "S6")]
        run_meta = {"run_id": ids[1], "seed": 7, **at_meta,
                    "assignment_files": {**at_meta["assignment_files"], "rct": str(rct)},
                    "persistence": {"features": {"root": str(store)}}}
        _write_json(root / "strategy_comparison.json", comparison)
        _write_json(root / "run_meta.json", run_meta)
        if write_b9:
            _write_json(root / "branch_invariance.json", report)
        return root

    def _main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = self.m.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_b9_differs_stops_before_any_interval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run = self._run_dir(tmp, b9_result="differs")
            target = Path(tmp) / "out" / "result.json"
            code, out, _ = self._main([str(run), "--out", str(target)])
            self.assertEqual(self.m.EXIT_B9, code)
            written = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual("b9_unconfirmed", written["outcome"])
            self.assertEqual("differs", written["b9"]["result"])
            for key in ("comparisons", "identity", "content"):
                self.assertNotIn(key, written)
            self.assertTrue(written["balance"]["all_pass"])
            self.assertTrue(written["at_str_01"]["met"])
            code, out, err = self._main([str(run), "--blind"])
            self.assertEqual(self.m.EXIT_B9, code)
            self.assertIn("result=differs", out)
            self.assertEqual(self.m.BLIND_MESSAGES[self.m.EXIT_B9], err.strip())

    def test_b9_same_does_not_skip_the_content_check(self) -> None:
        """B-9 가 same 이어도 분석이 읽는 원본의 내용 지문을 대조한다 — 본선 t2 근거가 없으면 불일치로 멈춘다."""
        with tempfile.TemporaryDirectory() as tmp:
            run = self._run_dir(tmp)
            target = Path(tmp) / "result.json"
            code, _, _ = self._main([str(run), "--out", str(target)])
            self.assertEqual(self.m.EXIT_MISMATCH, code)
            written = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual("content_mismatch", written["outcome"])
            self.assertEqual({"S1", "S5", "S6"}, set(written["content"]))
            self.assertNotIn("comparisons", written)

    def test_run_id_mismatch_and_missing_b9_report_are_input_errors(self) -> None:
        for kwargs in ({"ids": ("R", "Q", "R")}, {"ids": ("R", "R", "Q")}, {"write_b9": False}):
            with tempfile.TemporaryDirectory() as tmp:
                run = self._run_dir(tmp, **kwargs)
                code, _, err = self._main([str(run), "--out", str(Path(tmp) / "r.json")])
                self.assertEqual(self.m.EXIT_INPUT, code, kwargs)
                self.assertFalse((Path(tmp) / "r.json").exists())
                code, _, _ = self._main([str(run), "--blind"])
                self.assertEqual(self.m.EXIT_INPUT, code, kwargs)

    def test_blind_hides_values_from_a_real_input_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run = self._run_dir(tmp, planned=AMOUNT + "x")
            before = sorted(Path(tmp).rglob("*"))
            code, out, err = self._main([str(run), "--blind"])
            self.assertEqual(self.m.EXIT_INPUT, code)
            self.assertNotIn("987654321", out + err)
            self.assertEqual("", out)
            self.assertEqual(self.m.BLIND_MESSAGES[self.m.EXIT_INPUT], err.strip())
            self.assertEqual(before, sorted(Path(tmp).rglob("*")))
            code, _, err = self._main([str(run), "--out", str(Path(tmp) / "r.json")])
            self.assertEqual(self.m.EXIT_INPUT, code)
            self.assertIn("987654321", err)                # --out 은 세부 진단을 남긴다
            self.assertFalse((Path(tmp) / "r.json").exists())

    def test_blind_hides_any_exception(self) -> None:
        for error in (ValueError(f"could not convert string to float: '{AMOUNT}x'"), KeyError(AMOUNT),
                      self.m.InputError(f"기록된 기여이익 {AMOUNT}"), RuntimeError(AMOUNT)):
            with tempfile.TemporaryDirectory() as tmp:
                before = sorted(Path(tmp).rglob("*"))
                with mock.patch.object(self.m, "analyze", side_effect=error):
                    code, out, err = self._main([tmp, "--blind"])
                self.assertEqual(self.m.EXIT_INPUT, code)
                self.assertNotIn("987654321", out + err)
                self.assertEqual(self.m.BLIND_MESSAGES[self.m.EXIT_INPUT], err.strip())
                self.assertEqual(before, sorted(Path(tmp).rglob("*")))

    def test_blind_ok_output_has_no_amounts_and_out_labels_the_direction(self) -> None:
        result = {
            "run_id": "R", "seed": 7, "outcome": "ok", "exit_code": 0,
            "balance": {"rows": [{"pass": True}], "arm_counts": {"T0": 2}, "without_features_by_arm": {"T0": 0}},
            "at_str_01": {"same_targets": True, "planned_within_c_rule": True, "matches_record": True, "met": True},
            "b9": {"status": "ok", "complete": True, "result": "same", "evidence_problems": {}},
            "content": {s: {"match": True, "problem": None} for s in ("S1", "S5", "S6")},
            "identity": {"S5": {"match": True, "n_customers": 4, "n_customers_with_economic_events": 3,
                                "recorded_total": float(AMOUNT), "fixed_cost": float(AMOUNT)}},
            "comparisons": {"primary": {"pair": "S5 − S1", "point_match": True, "n_customers_nonzero_diff": 2,
                                        "point": float(AMOUNT), "statistical_direction": self.m.VERDICT_AI,
                                        "interval": {"lower": float(AMOUNT), "upper": float(AMOUNT), "seconds": 0.1}}},
        }
        with mock.patch.object(self.m, "analyze", return_value=result):
            code, out, err = self._main(["somewhere", "--blind"])
        self.assertEqual(0, code)
        self.assertNotIn("987654321", out + err)
        self.assertNotIn(self.m.VERDICT_AI, out)
        self.assertIn("AT-STR-01: 대상 일치 예", out)

        full = {**result, "roi": {"S5": {"roi_case": "normal"}}, "roi_006": {"S5": {"ok": True}}}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(self.m, "analyze", return_value=full):
            code, out, _ = self._main(["somewhere", "--out", str(Path(tmp) / "r.json")])
        self.assertEqual(0, code)
        self.assertIn(f"{self.m.STATISTICAL_DIRECTION}(S5 − S1): {self.m.VERDICT_AI}", out)
        self.assertIn("ROI-006 점검(S5): roi_case=normal", out)
        self.assertIn(self.m.PROJECT_SUCCESS_NOTE, out)


if __name__ == "__main__":
    unittest.main()
