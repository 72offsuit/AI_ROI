"""#220 · DR-226 H3 — `scripts/ai_vs_rule.py` 의 고객별 기여이익 분해 · 쌍 부트스트랩 · 판정 · Balance Check.

합성 이벤트 · 묶음만 쓴다(실행 · 시뮬레이터를 부르지 않는다). 고객별 값은 측정 계층 함수를 그대로 부르므로,
여기서 보는 것은 "고객으로 나눠 더한 값 − 고정비 = 분기 전체에 한 번 부른 값" 과 판정 규칙의 경계다.
"""

from __future__ import annotations

import importlib.util
import io
import math
import sys
import unittest
from contextlib import redirect_stderr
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

    def _features(self):
        ids = [f"c{i}" for i in range(8)]
        frame = pd.DataFrame({name: [1.0, 2.0, 1.0, 2.0, 1.0, 2.0, 1.0, 2.0] for name in self.m.BALANCE_COVARIATES},
                             index=pd.Index(ids, name="customer_id"))
        return frame

    def test_balanced_arms_pass_and_unbalanced_fail(self) -> None:
        frame = self._features()
        arms = {"c0": "T0", "c1": "T0", "c2": "T1", "c3": "T1", "c4": "T2", "c5": "T2", "c9": "T1"}
        result = self.m.balance_check(frame, arms)
        self.assertTrue(result["all_pass"])
        self.assertEqual(1, result["n_without_features"])
        self.assertEqual({"T0": 2, "T1": 2, "T2": 2}, result["arm_counts"])
        self.assertEqual(2 * len(self.m.BALANCE_COVARIATES), len(result["rows"]))
        frame.loc[["c2", "c3"], "recency"] = [9.0, 10.0]
        rows = self.m.balance_check(frame, arms)["rows"]
        failed = [(r["arm"], r["covariate"]) for r in rows if not r["pass"]]
        self.assertEqual([("T1", "recency")], failed)

    def test_missing_values_get_their_own_row(self) -> None:
        frame = self._features()
        frame.loc["c2", "aov_90d"] = float("nan")
        rows = self.m.balance_check(frame, {"c0": "T0", "c1": "T0", "c2": "T1", "c3": "T1", "c6": "T1"})["rows"]
        names = [r["covariate"] for r in rows]
        self.assertIn("aov_90d__missing", names)
        self.assertEqual(2, next(r for r in rows if r["covariate"] == "aov_90d")["n_treated"])

    def test_feature_store_customer_column_becomes_the_index(self) -> None:
        """Feature Store parquet 는 고객 ID 를 열로 싣는다 — 인덱스로 세우지 않으면 배정과 하나도 겹치지 않는다."""
        stored = self._features().reset_index()
        frame = self.m.index_by_customer(stored, "customer_id")
        self.assertEqual("customer_id", frame.index.name)
        self.assertTrue(self.m.balance_check(frame, {"c0": "T0", "c1": "T0", "c2": "T1", "c3": "T1"})["all_pass"])
        self.assertIs(frame, self.m.index_by_customer(frame, "customer_id"))
        with self.assertRaises(self.m.InputError):
            self.m.index_by_customer(stored.drop(columns=["customer_id"]), "customer_id")
        with self.assertRaises(self.m.InputError):
            self.m.index_by_customer(pd.concat([stored, stored.head(1)]), "customer_id")

    def test_missing_covariate_or_control_is_an_input_error(self) -> None:
        with self.assertRaises(self.m.InputError):
            self.m.balance_check(self._features().drop(columns=["recency"]), {"c0": "T0", "c1": "T1"})
        with self.assertRaises(self.m.InputError):
            self.m.balance_check(self._features(), {"c0": "T1", "c1": "T2"})


if __name__ == "__main__":
    unittest.main()
