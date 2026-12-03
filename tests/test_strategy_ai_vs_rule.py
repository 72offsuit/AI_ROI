"""#220 · DR-226 H3 — `scripts/ai_vs_rule.py` 의 고객별 기여이익 분해 · 쌍 부트스트랩 · 판정 · Balance Check.

합성 이벤트 · 묶음만 쓴다(실행 · 시뮬레이터를 부르지 않는다). 고객별 값은 측정 계층 함수를 그대로 부르므로,
여기서 보는 것은 "고객으로 나눠 더한 값 − 고정비 = 분기 전체에 한 번 부른 값" 과 판정 규칙의 경계, 그리고
#344 1 · 2 · 3차 리뷰의 반례(단계 순서 · 근거 대조 · blind 출력 허용 목록 · 교환 묶음 지문 · 사본 해석 · 실행 명부 ·
S6 기록 형식)다.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import math
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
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
T1 = datetime(2025, 11, 9, tzinfo=KST)
T2 = datetime(2025, 12, 21, tzinfo=KST)
TIMELINE = {"t1": T1.isoformat(), "t2": T2.isoformat()}
RID = "SP-20261203-test"
AMOUNT = "987654321.5"


def _load():
    """스크립트를 모듈로 한 번 읽는다. dataclass 가 모듈을 찾으므로 sys.modules 에 먼저 올린다."""
    if "ai_vs_rule" in sys.modules:
        return sys.modules["ai_vs_rule"]
    spec = importlib.util.spec_from_file_location("ai_vs_rule", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["ai_vs_rule"] = module
    spec.loader.exec_module(module)
    return module


def _write_json(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def _exposed(assigned):
    """배정 → 원본에 남았을 처치 노출(T0 제외)."""
    return {c: {t} for c, t in assigned.items() if t != "T0"}


def _evidence(tmp):
    """본선 t2 원본 자리 — 이 실행의 데이터 폴더 `<tmp>/<RID>` 를 정한다(#344 3차 리뷰)."""
    return {"t2": {"root": str(Path(tmp) / RID / "raw" / "main")}}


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
        self.assertEqual(frozenset({"campaign_exposed", "push_sent", "coupon_exposed"}), self.m.EXPOSURE_TYPES)

    def test_cli_options_are_pinned(self) -> None:
        """명령 인자는 이것뿐이다. `--bundle-digests` 는 규칙 상수가 아니라 증거 입력이다(결과 공개 전에 고정한 교환 묶음
        내용 지문 — HOLD-002). B · seed · 신뢰수준 · 비교 쌍 · SMD 기준은 인자로 받지 않는다."""
        options = {s for action in self.m.build_parser()._actions for s in action.option_strings}
        self.assertEqual({"-h", "--help", "--out", "--blind", "--bundle-digests"}, options)

    def test_cli_cannot_change_the_rule(self) -> None:
        for argv in (["somewhere", "--out", "x.json", "--seed", "1"], ["somewhere", "--blind", "-B", "100"],
                     ["somewhere", "--blind", "--bundle-digests", "d.json"]):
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
        self.assertEqual(math.inf, self.m.smd([3.0, 3.0], [2.0, 2.0]))   # 분산 0 · 평균 다름 — 예외 없이 inf
        self.assertEqual(math.inf, self.m.smd([1.0, 1.0, 1.0], [0.0, 0.0]))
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

    def _code(self, call):
        with self.assertRaises(self.m.Unavailable) as caught:
            call()
        return caught.exception.code

    def test_balanced_arms_pass_and_unbalanced_fail(self) -> None:
        frame = self._features()
        result = self.m.balance_check(frame, self._arms())
        self.assertTrue(result["all_pass"])
        self.assertEqual({arm: 2 for arm in self.m.REQUIRED_ARMS}, result["arm_counts"])
        self.assertEqual(4 * len(self.m.BALANCE_COVARIATES), len(result["rows"]))
        frame.loc[["c2", "c3"], "recency"] = [9.0, 10.0]
        rows = self.m.balance_check(frame, self._arms())["rows"]
        failed = [(r["arm"], r["covariate"]) for r in rows if not r["pass"]]
        self.assertEqual([("T1", "recency")], failed)

    def test_customers_without_feature_rows_count_as_missing(self) -> None:
        """#344 2차 리뷰 — 결측 여부의 SMD 는 RCT 배정 전체로. Feature 행이 없는 고객도 결측이다."""
        result = self.m.balance_check(self._features(), self._arms({"c99": "T1"}))
        self.assertEqual({"T0": 0, "T1": 1, "T2": 0, "T3": 0, "T4": 0}, result["without_features_by_arm"])
        missing = [r for r in result["rows"] if r["covariate"].endswith("__missing")]
        self.assertEqual({"T1"}, {r["arm"] for r in missing})
        self.assertTrue(all(r["n_treated"] == 3 and not r["pass"] for r in missing))
        self.assertFalse(result["all_pass"])

    def test_reviewer_counterexample_t4_rows_absent(self) -> None:
        """광진 반례 — T0 두 명 관측, T4 102명 중 관측값이 같은 두 명만 남으면 결측 행 없이 all_pass 였다."""
        arms = self._arms()
        arms = {c: t for c, t in arms.items() if t != "T4"}
        arms.update({f"t{i}": "T4" for i in range(102)})
        frame = pd.concat([self._features([f"c{i}" for i in range(8)]),
                           pd.DataFrame({n: [1.0, 2.0] for n in self.m.BALANCE_COVARIATES},
                                        index=pd.Index(["t0", "t1"], name="customer_id"))])
        result = self.m.balance_check(frame, arms)
        self.assertEqual(100, result["without_features_by_arm"]["T4"])
        rows = {(r["arm"], r["covariate"]): r for r in result["rows"]}
        for name in self.m.BALANCE_COVARIATES:
            self.assertTrue(rows[("T4", name)]["pass"])                 # 관측값끼리는 같다
            self.assertFalse(rows[("T4", f"{name}__missing")]["pass"])  # 결측 여부가 갈린다
            self.assertEqual(102, rows[("T4", f"{name}__missing")]["n_treated"])
        self.assertFalse(result["all_pass"])

    def test_an_arm_missing_from_the_feature_store_is_unavailable_not_a_pass(self) -> None:
        """#344 리뷰 — T4 특징 행을 전부 빼면 남은 팔만으로 all_pass 였다. T0 만 남기면 0행으로 통과였다."""
        self.assertEqual("arm_too_small", self._code(
            lambda: self.m.balance_check(self._features([f"c{i}" for i in range(8)]), self._arms())))
        self.assertEqual("arm_too_small", self._code(
            lambda: self.m.balance_check(self._features(["c0", "c1"]), self._arms())))

    def test_missing_or_extra_arms_in_the_assignment_are_unavailable(self) -> None:
        frame = self._features()
        without_t4 = {k: v for k, v in self._arms().items() if v != "T4"}
        for arms in (without_t4, {"c0": "T0", "c1": "T0"}, self._arms({"c5": "T5"})):
            self.assertEqual("arm_set_mismatch", self._code(lambda: self.m.balance_check(frame, arms)))

    def test_fewer_than_two_observed_values_is_unavailable(self) -> None:
        frame = self._features()
        frame.loc["c2", "aov_90d"] = float("nan")  # T1 의 aov_90d 관측값 1명
        self.assertEqual("arm_too_small", self._code(lambda: self.m.balance_check(frame, self._arms())))

    def test_missing_values_get_their_own_row(self) -> None:
        frame = self._features([f"c{i}" for i in range(10)] + ["c10"])
        frame.loc["c2", "aov_90d"] = float("nan")
        rows = self.m.balance_check(frame, self._arms({"c10": "T1"}))["rows"]
        names = [r["covariate"] for r in rows if r["arm"] == "T1"]
        self.assertIn("aov_90d__missing", names)
        self.assertEqual(2, next(r for r in rows if r["arm"] == "T1" and r["covariate"] == "aov_90d")["n_treated"])
        self.assertEqual(3, next(r for r in rows if r["arm"] == "T1" and r["covariate"] == "aov_90d__missing")["n_treated"])

    def test_feature_store_customer_column_becomes_the_index(self) -> None:
        """Feature Store parquet 는 고객 ID 를 열로 싣는다 — 인덱스로 세우지 않으면 배정과 하나도 겹치지 않는다."""
        stored = self._features().reset_index()
        frame = self.m.index_by_customer(stored, "customer_id")
        self.assertEqual("customer_id", frame.index.name)
        self.assertTrue(self.m.balance_check(frame, self._arms())["all_pass"])
        self.assertIs(frame, self.m.index_by_customer(frame, "customer_id"))
        self.assertEqual("features_customer_column_missing", self._code(
            lambda: self.m.index_by_customer(stored.drop(columns=["customer_id"]), "customer_id")))
        self.assertEqual("features_duplicate_customer", self._code(
            lambda: self.m.index_by_customer(pd.concat([stored, stored.head(1)]), "customer_id")))

    def test_duplicate_customer_index_is_unavailable_in_both_forms(self) -> None:
        """#344 리뷰 — 이미 customer_id 인덱스인 표는 중복 확인 없이 바로 돌려줬다."""
        indexed = self._features()
        duplicated = pd.concat([indexed, indexed.head(1)])
        self.assertEqual("features_duplicate_customer",
                         self._code(lambda: self.m.index_by_customer(duplicated, "customer_id")))
        self.assertEqual("features_duplicate_customer",
                         self._code(lambda: self.m.balance_check(duplicated, self._arms())))

    def test_missing_covariate_is_unavailable(self) -> None:
        self.assertEqual("features_covariate_missing", self._code(
            lambda: self.m.balance_check(self._features().drop(columns=["recency"]), self._arms())))

    def test_nonblocking_turns_failures_into_fixed_reason_codes(self) -> None:
        def unavailable():
            raise self.m.Unavailable("rct_missing", AMOUNT)

        def broken():
            raise KeyError(AMOUNT)

        self.assertEqual(("unavailable", "rct_missing"),
                         tuple(self.m.nonblocking("balance", unavailable)[k] for k in ("status", "reason_code")))
        self.assertEqual("balance_input_error", self.m.nonblocking("balance", broken)["reason_code"])
        self.assertEqual("checked", self.m.nonblocking("balance", lambda: {"all_pass": True})["status"])
        with self.assertRaises(ValueError):
            self.m.Unavailable("정해지지 않은 코드")


def _balance_fixture(tmp, *, arms=None, rct_head=None, sha=None, record_file=None, exposures=None, place=None,
                     drop_from_rct=(), roster_sha=None):
    """같은 실행 데이터 폴더(RID) 아래 RCT 배정표 · Feature Store 와 그 실행 기록, 본선 처치 노출, 결과 폴더의 실행 명부.

    반환 `(run_meta, 노출, 결과 폴더)`. `drop_from_rct` 는 배정표에서만 지울 고객(명부 · Feature 에는 남는다).
    """
    root = Path(tmp) / RID
    arms = arms or {f"c{i}": f"T{i // 2}" for i in range(10)}
    head = {"assigned_at": T1.isoformat(), "kind": "exploration_rct", "includes_control": True, **(rct_head or {})}
    in_file = {c: t for c, t in arms.items() if c not in set(drop_from_rct)}
    rct = _write_json((place or root) / "assignments" / "T0-20251109.json", {**head, "assignments": in_file})
    results = Path(tmp) / "results" / RID
    results.mkdir(parents=True, exist_ok=True)
    rows = [(c, "t1", t) for c, t in arms.items()] + [(c, "t2", t) for c, t in arms.items()] + [("n1", "t2", "")]
    pd.DataFrame(rows, columns=["customer_id", "origin", "rct_arm"]).to_csv(results / "split_roster.csv", index=False)
    roster_digest = hashlib.sha256((results / "split_roster.csv").read_bytes()).hexdigest()
    store = root / "processed"
    store.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"customer_id": list(arms), **{name: [1.0 if i % 2 == 0 else 2.0 for i in range(len(arms))]
                                               for name in _load().BALANCE_COVARIATES}}).to_parquet(store / "features_t1.parquet")
    _write_json(store / "manifest.json", {"tables": {"features_t1": {"file": "features_t1.parquet", "index_name": "customer_id"}}})
    digest = hashlib.sha256((store / "features_t1.parquet").read_bytes()).hexdigest()
    run_meta = {"timeline": dict(TIMELINE), "assignment_files": {"rct": str(rct)}, "event_read_evidence": _evidence(tmp),
                "split_roster": {"status": "ok", "file": "split_roster.csv", "file_sha256": roster_sha or roster_digest},
                "persistence": {"features": {"root": str(store), "tables": {"features_t1": {
                    "file": str(record_file or store / "features_t1.parquet"), "file_sha256": sha or digest}}}}}
    if exposures is None:
        exposures = [(c, t, (T1 + timedelta(hours=1)).isoformat()) for c, t in in_file.items() if t != "T0"]
    return run_meta, exposures, results


@unittest.skipUnless(_DEPS, "numpy · pandas · PyYAML 필요")
class ProvenanceTests(unittest.TestCase):
    """#344 2차 리뷰 — 배정 파일 · Feature 파일이 같은 실행의 것이고 실제로 적용 · 기록된 것인가."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.m = _load()

    def _code(self, call):
        with self.assertRaises(self.m.Unavailable) as caught:
            call()
        return caught.exception.code

    def test_exposure_mismatch_rules(self) -> None:
        assigned = {"a": "T1", "b": "T3", "c": "T0"}
        self.assertFalse(self.m.exposure_mismatch({"a": {"T1"}, "b": {"T3"}}, assigned))
        for exposures in ({"a": {"T1"}}, {"a": {"T1"}, "b": {"T3"}, "c": {"T2"}}, {"a": {"T2"}, "b": {"T3"}},
                          {"a": {"T1", "T2"}, "b": {"T3"}}, {"a": {""}, "b": {"T3"}}):
            self.assertTrue(self.m.exposure_mismatch(exposures, assigned), exposures)

    def test_rct_exposures_take_only_the_t1_t2_window(self) -> None:
        exposures = [("a", "T1", (T1 + timedelta(days=1)).isoformat()), ("z", "T2", (T1 - timedelta(days=1)).isoformat()),
                     ("y", "T2", T2.isoformat()), ("b", None, T1.isoformat())]
        self.assertEqual({"a": frozenset({"T1"}), "b": frozenset({""})}, self.m.rct_exposures(exposures, T1, T2))
        self.assertEqual("rct_exposure_mismatch",
                         self._code(lambda: self.m.rct_exposures([("a", "T1", "모름")], T1, T2)))
        self.assertEqual("rct_exposure_mismatch", self._code(lambda: self.m.rct_exposures(None, T1, T2)))

    def test_balance_inputs_ok(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_meta, exposures, results = _balance_fixture(tmp)
            frame, arms = self.m.load_balance_inputs(run_meta, RID, exposures, results)
            self.assertEqual("customer_id", frame.index.name)
            self.assertTrue(self.m.balance_check(frame, arms)["all_pass"])

    def test_rct_provenance_failures(self) -> None:
        cases = [
            ({"rct_head": {"kind": "strategy_branch"}}, "rct_kind_mismatch"),
            ({"rct_head": {"includes_control": False}}, "rct_control_flag_mismatch"),
            ({"rct_head": {"assigned_at": T2.isoformat()}}, "rct_assigned_at_mismatch"),
            ({"place": "elsewhere"}, "rct_outside_run"),
            ({"exposures": [("c2", "T2", (T1 + timedelta(hours=1)).isoformat())]}, "rct_exposure_mismatch"),
        ]
        for kwargs, code in cases:
            with tempfile.TemporaryDirectory() as tmp:
                if kwargs.get("place"):
                    kwargs = {**kwargs, "place": Path(tmp) / "other"}
                run_meta, exposures, results = _balance_fixture(tmp, **kwargs)
                self.assertEqual(code, self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)), code)
        with tempfile.TemporaryDirectory() as tmp:
            run_meta, exposures, results = _balance_fixture(tmp)
            Path(run_meta["assignment_files"]["rct"]).unlink()
            self.assertEqual("rct_missing", self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)))
            Path(run_meta["assignment_files"]["rct"]).write_text(
                '{"kind": "exploration_rct", "assignments": {"c1": "T0", "c1": "T1"}}', encoding="utf-8")
            self.assertEqual("rct_duplicate_key",
                             self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)))
            del run_meta["assignment_files"]["rct"]
            self.assertEqual("rct_record_missing",
                             self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)))
        with tempfile.TemporaryDirectory() as tmp:
            run_meta, exposures, results = _balance_fixture(tmp)
            del run_meta["timeline"]["t1"]
            self.assertEqual("timeline_missing", self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)))

    def test_rct_must_match_the_run_roster_including_t0(self) -> None:
        """#344 3차 리뷰(P2) — 배정표에서 T0 두 행만 지우면 처치 노출 대조를 통과하고 Balance 가 바뀌었다. 명부와 대조한다."""
        with tempfile.TemporaryDirectory() as tmp:
            run_meta, exposures, results = _balance_fixture(tmp, drop_from_rct=("c0", "c1"))
            self.assertEqual("rct_roster_mismatch",
                             self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)))
        cases = [({"roster_sha": "0" * 64}, "roster_sha_mismatch")]
        for kwargs, code in cases:
            with tempfile.TemporaryDirectory() as tmp:
                run_meta, exposures, results = _balance_fixture(tmp, **kwargs)
                self.assertEqual(code, self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)))
        with tempfile.TemporaryDirectory() as tmp:
            run_meta, exposures, results = _balance_fixture(tmp)
            roster = results / "split_roster.csv"
            pd.DataFrame([("c0", "t2", "T0")], columns=["customer_id", "origin", "rct_arm"]).to_csv(roster, index=False)
            run_meta["split_roster"]["file_sha256"] = hashlib.sha256(roster.read_bytes()).hexdigest()
            self.assertEqual("roster_t1_missing",
                             self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)))
            pd.DataFrame([("c0", "t1", "T0"), ("c0", "t1", "T1")],
                         columns=["customer_id", "origin", "rct_arm"]).to_csv(roster, index=False)
            run_meta["split_roster"]["file_sha256"] = hashlib.sha256(roster.read_bytes()).hexdigest()
            self.assertEqual("roster_duplicate_customer",
                             self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)))
            roster.write_text("a,b\n1,2\n", encoding="utf-8")
            run_meta["split_roster"]["file_sha256"] = hashlib.sha256(roster.read_bytes()).hexdigest()
            self.assertEqual("roster_unreadable",
                             self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)))
            roster.unlink()
            self.assertEqual("roster_missing",
                             self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)))
            run_meta["split_roster"] = {"status": "failed"}
            self.assertEqual("roster_record_missing",
                             self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)))

    def test_rct_must_sit_under_this_runs_data_folder_without_links(self) -> None:
        """#344 3차 리뷰(P2) — 경로 성분에 같은 실행 ID 만 있으면 다른 상위 폴더도 통과했다."""
        with tempfile.TemporaryDirectory() as tmp:
            run_meta, exposures, results = _balance_fixture(tmp, place=Path(tmp) / "elsewhere" / RID)
            self.assertEqual("rct_outside_run",
                             self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)))
        with tempfile.TemporaryDirectory() as tmp:
            real = Path(tmp) / "real"
            run_meta, exposures, results = _balance_fixture(tmp, place=real)
            os.symlink(real / "assignments", Path(tmp) / RID / "assignments")
            run_meta["assignment_files"]["rct"] = str(Path(tmp) / RID / "assignments" / "T0-20251109.json")
            self.assertEqual("rct_outside_run",
                             self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)))
        with tempfile.TemporaryDirectory() as tmp:
            run_meta, exposures, results = _balance_fixture(tmp)
            run_meta["assignment_files"]["rct"] = str(Path(tmp) / RID / "assignments" / ".." / ".." / "x.json")
            self.assertEqual("rct_outside_run",
                             self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)))
        for evidence in (None, {"t2": {"root": "relative/raw/main"}}, {"t2": {"root": "/a/SP-other/raw/main"}},
                         {"t2": {"root": f"/a/{RID}/raw/branch"}}):
            with tempfile.TemporaryDirectory() as tmp:
                run_meta, exposures, results = _balance_fixture(tmp)
                run_meta["event_read_evidence"] = evidence
                self.assertEqual("run_root_unbound",
                                 self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)))

    def test_a_linked_run_data_folder_makes_rct_unavailable(self) -> None:
        """#344 4차 리뷰(P2) — `<실행 ID>` 폴더를 옮기고 그 자리에 링크를 걸면, 링크를 거친 RCT 배정이 통과했다."""
        with tempfile.TemporaryDirectory() as tmp:
            run_meta, exposures, results = _balance_fixture(tmp)
            self.m.load_balance_inputs(run_meta, RID, exposures, results)   # 대조군: 링크 전에는 통과
            moved = Path(tmp) / "moved"
            (Path(tmp) / RID).rename(moved)
            os.symlink(moved, Path(tmp) / RID)
            self.assertEqual("rct_outside_run",
                             self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)))
            self.assertEqual("rct_outside_run",
                             self.m.nonblocking("balance", lambda: self.m.load_balance_inputs(
                                 run_meta, RID, exposures, results))["reason_code"])

    def test_feature_file_must_be_the_recorded_bytes(self) -> None:
        """#344 2차 리뷰 — 같은 경로의 Parquet 를 바꾸면 run_meta 에 원래 지문이 남아 있어도 Balance 판정이 달라졌다."""
        with tempfile.TemporaryDirectory() as tmp:
            run_meta, exposures, results = _balance_fixture(tmp, sha="0" * 64)
            self.assertEqual("features_sha_mismatch",
                             self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)))
        with tempfile.TemporaryDirectory() as tmp:
            run_meta, exposures, results = _balance_fixture(tmp, record_file=Path(tmp) / "other.parquet")
            self.assertEqual("features_path_mismatch",
                             self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)))
        with tempfile.TemporaryDirectory() as tmp:
            run_meta, exposures, results = _balance_fixture(tmp)
            path = Path(run_meta["persistence"]["features"]["tables"]["features_t1"]["file"])
            frame = pd.read_parquet(path)
            frame.loc[0, "recency"] = 99.0          # 같은 경로 · 같은 기록, 내용만 바꾼다
            frame.to_parquet(path)
            self.assertEqual("features_sha_mismatch",
                             self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)))
            path.unlink()
            self.assertEqual("features_missing", self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)))
            del run_meta["persistence"]["features"]["tables"]
            self.assertEqual("features_record_missing",
                             self._code(lambda: self.m.load_balance_inputs(run_meta, RID, exposures, results)))


def _at_fixture(tmp, s6=None, planned=100.0, c_rule=200.0, exceeded=False, recorded_passed=True, s6_head=None,
                s6_file=None):
    base = Path(tmp) / RID / "assignments" / "strategies"
    s1_assigned = {"c1": "T3", "c2": "T3"}
    s6_assigned = s6 or {"c1": "T1", "c2": "T4"}
    head = {"assigned_at": T2.isoformat(), "kind": "strategy_branch", "includes_control": False}
    p1 = _write_json(base / "S1.json", {**head, "strategy_id": "S1", "assignments": s1_assigned})
    p6 = _write_json(s6_file or base / "S6.json", {**head, "strategy_id": "S6", **(s6_head or {}), "assignments": s6_assigned})
    run_meta = {"timeline": dict(TIMELINE), "assignment_files": {"strategies": {"S1": str(p1), "S6": str(p6)}},
                "event_read_evidence": _evidence(tmp), "budget": {"c_rule_planned_krw": c_rule, "planning_budget_krw": c_rule}}
    s6_detail = {"planned_cost_krw": planned,
                 "rule_target_check": {"passed": recorded_passed, "explicit_budget_krw": None},
                 "budget_guardrail": {"status": "ok", "c_rule_krw": c_rule,
                                      "planned": {"value_krw": planned, "exceeded": exceeded}}}
    exposures = {"S1": _exposed(s1_assigned), "S6": _exposed(s6_assigned)}
    return {"strategy_details": {"S6": s6_detail}}, run_meta, exposures


@unittest.skipUnless(_DEPS, "numpy · pandas · PyYAML 필요")
class AtStr01Tests(unittest.TestCase):
    """#343 리뷰 — S6 실측 ok 만으로는 AT-STR-01(S6 대상 = S1 대상 · 계획 비용 ≤ C_rule)을 알 수 없다.
    #344 2차 리뷰 — S6 자리에 S1 배정 파일을 넣어도 충족이었다. 배정 파일의 머리와 원본의 처치 노출을 본다."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.m = _load()

    def _check(self, comparison, run_meta, exposures):
        return self.m.at_str_01(comparison, run_meta, RID, exposures)

    def _code(self, *args):
        with self.assertRaises(self.m.Unavailable) as caught:
            self._check(*args)
        return caught.exception.code

    def test_met_when_targets_equal_and_planned_cost_within_c_rule(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            check = self._check(*_at_fixture(tmp, s6={"c1": "T1", "c2": "T4", "c3": "T0"}))  # T0 은 대상이 아니다
            self.assertTrue(check["same_targets"])
            self.assertTrue(check["planned_within_c_rule"])
            self.assertTrue(check["matches_record"])
            self.assertTrue(check["met"])

    def test_not_met_cases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            check = self._check(*_at_fixture(tmp, s6={"c1": "T1", "c2": "T4", "c3": "T2"}))
            self.assertFalse(check["same_targets"])
            self.assertFalse(check["matches_record"])   # 실행 기록은 passed=True
            self.assertFalse(check["met"])
        with tempfile.TemporaryDirectory() as tmp:
            check = self._check(*_at_fixture(tmp, planned=300.0, exceeded=True, recorded_passed=False))
            self.assertFalse(check["planned_within_c_rule"])
            self.assertFalse(check["met"])
        with tempfile.TemporaryDirectory() as tmp:
            check = self._check(*_at_fixture(tmp, recorded_passed=False))
            self.assertFalse(check["matches_record"])
            self.assertFalse(check["met"])

    def test_s1_file_in_the_s6_slot_is_caught(self) -> None:
        """광진 반례 — `strategy_id=S1` 인 S1 파일을 S6 자리에 넣어도 충족이었다."""
        with tempfile.TemporaryDirectory() as tmp:
            comparison, run_meta, exposures = _at_fixture(tmp)
            run_meta["assignment_files"]["strategies"]["S6"] = run_meta["assignment_files"]["strategies"]["S1"]
            self.assertEqual("assignment_strategy_mismatch", self._code(comparison, run_meta, exposures))

    def test_assignment_header_and_exposure_failures(self) -> None:
        cases = [
            ({"s6_head": {"kind": "exploration_rct"}}, "assignment_kind_mismatch"),
            ({"s6_head": {"includes_control": True}}, "assignment_control_flag_mismatch"),
            ({"s6_head": {"assigned_at": T1.isoformat()}}, "assignment_assigned_at_mismatch"),
        ]
        for kwargs, code in cases:
            with tempfile.TemporaryDirectory() as tmp:
                self.assertEqual(code, self._code(*_at_fixture(tmp, **kwargs)), code)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual("assignment_outside_run",
                             self._code(*_at_fixture(tmp, s6_file=Path(tmp) / "other" / "S6.json")))
        with tempfile.TemporaryDirectory() as tmp:
            comparison, run_meta, exposures = _at_fixture(tmp)
            exposures["S6"] = {"c1": {"T1"}, "c2": {"T3"}}       # 원본에 실제로 간 처치가 배정 파일과 다르다
            self.assertEqual("assignment_exposure_mismatch", self._code(comparison, run_meta, exposures))
            del exposures["S6"]
            self.assertEqual("assignment_exposure_mismatch", self._code(comparison, run_meta, exposures))
        with tempfile.TemporaryDirectory() as tmp:
            comparison, run_meta, exposures = _at_fixture(tmp)
            del comparison["strategy_details"]["S6"]["rule_target_check"]
            self.assertEqual("s6_record_missing", self._code(comparison, run_meta, exposures))
        with tempfile.TemporaryDirectory() as tmp:
            comparison, run_meta, exposures = _at_fixture(tmp, planned=AMOUNT + "x")
            self.assertEqual("s6_record_unreadable", self._code(comparison, run_meta, exposures))
        with tempfile.TemporaryDirectory() as tmp:
            comparison, run_meta, exposures = _at_fixture(tmp)
            del run_meta["assignment_files"]["strategies"]["S6"]
            self.assertEqual("assignment_record_missing", self._code(comparison, run_meta, exposures))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual("assignment_outside_run",
                             self._code(*_at_fixture(tmp, s6_file=Path(tmp) / "elsewhere" / RID / "assignments" / "S6.json")))

    def test_malformed_records_are_unavailable_not_a_crash(self) -> None:
        """#344 3차 리뷰(P2) — S6 예산 필드를 비어 있지 않은 배열로 바꾸면 `.get()` 에서 AttributeError 로 `--out` 이 멈췄다."""
        edits = [
            (lambda c, r: c["strategy_details"]["S6"].update(budget_guardrail=[1]), "s6_record_malformed"),
            (lambda c, r: c["strategy_details"]["S6"]["budget_guardrail"].update(planned=[1]), "s6_record_malformed"),
            (lambda c, r: c["strategy_details"]["S6"].update(rule_target_check=[1]), "s6_record_malformed"),
            (lambda c, r: c["strategy_details"]["S6"]["rule_target_check"].update(passed=1), "s6_record_malformed"),
            (lambda c, r: r.update(budget=[1]), "s6_record_malformed"),
            (lambda c, r: c["strategy_details"].update(S6=[1]), "s6_record_malformed"),
            (lambda c, r: c["strategy_details"]["S6"].pop("budget_guardrail"), "s6_record_missing"),
            (lambda c, r: r.pop("budget"), "s6_record_missing"),
            (lambda c, r: r["budget"].update(c_rule_planned_krw=[1]), "s6_record_unreadable"),
        ]
        for edit, code in edits:
            with tempfile.TemporaryDirectory() as tmp:
                comparison, run_meta, exposures = _at_fixture(tmp)
                edit(comparison, run_meta)
                self.assertEqual(code, self._code(comparison, run_meta, exposures), code)

    def test_a_linked_run_data_folder_makes_assignments_unavailable(self) -> None:
        """#344 4차 리뷰(P2) — 데이터 폴더 자체가 링크면 분기 배정 파일도 이 실행의 것이라 할 수 없다 → 확인 불가."""
        with tempfile.TemporaryDirectory() as tmp:
            comparison, run_meta, exposures = _at_fixture(tmp)
            self.assertTrue(self._check(comparison, run_meta, exposures)["met"])   # 대조군
            moved = Path(tmp) / "moved"
            (Path(tmp) / RID).rename(moved)
            os.symlink(moved, Path(tmp) / RID)
            self.assertEqual("assignment_outside_run", self._code(comparison, run_meta, exposures))

    def test_missing_evidence_is_unavailable_not_unmet(self) -> None:
        """#344 3차 리뷰(P2) — 계획 비용만 빠져 재계산이 판정하지 못해도 '검사를 마친 미충족'으로 나왔다."""
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual("s6_evidence_missing", self._code(*_at_fixture(tmp, planned=None)))
        with tempfile.TemporaryDirectory() as tmp:
            comparison, run_meta, exposures = _at_fixture(tmp)
            comparison["strategy_details"]["S6"]["budget_guardrail"]["status"] = "not_run"
            self.assertEqual("s6_evidence_missing", self._code(comparison, run_meta, exposures))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual("s6_rule_undetermined", self._code(*_at_fixture(tmp, recorded_passed=None)))
        with tempfile.TemporaryDirectory() as tmp:
            comparison, run_meta, exposures = _at_fixture(tmp)
            comparison["strategy_details"]["S6"]["rule_target_check"]["explicit_budget_krw"] = 200.0
            self.assertEqual("s6_rule_undetermined", self._code(comparison, run_meta, exposures))
        with tempfile.TemporaryDirectory() as tmp:
            comparison, run_meta, exposures = _at_fixture(tmp)
            run_meta["budget"]["planning_budget_krw"] = 999.0
            self.assertEqual("s6_rule_undetermined", self._code(comparison, run_meta, exposures))
        with tempfile.TemporaryDirectory() as tmp:   # 근거가 있고 어긋나면 미충족이다 — 대상이 다르다
            check = self._check(*_at_fixture(tmp, s6={"c1": "T1", "c3": "T2"}, planned=None))
            self.assertFalse(check["same_targets"])
            self.assertFalse(check["met"])

    def test_nonblocking_absorbs_any_exception(self) -> None:
        def crash():
            raise AttributeError("'list' object has no attribute 'get'")

        entry = self.m.nonblocking("at_str_01", crash)
        self.assertEqual(("unavailable", "at_str_01_input_error"), (entry["status"], entry["reason_code"]))


@unittest.skipUnless(_DEPS, "numpy · pandas · PyYAML 필요")
class BundleDigestTests(unittest.TestCase):
    """#344 2차 리뷰 — 같은 주문 수 · 생성 시각으로 원가만 바꾼 교환 묶음을 막는 내용 지문."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.m = _load()

    def _bundle(self, tmp):
        root = Path(tmp) / "exchange"
        (root / "sub").mkdir(parents=True)
        (root / "manifest.json").write_text("{}", encoding="utf-8")
        (root / "sub" / "orders.jsonl").write_text('{"o": 1}\n', encoding="utf-8")
        return root

    def test_digest_definition(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._bundle(tmp)
            digest, why = self.m.bundle_snapshot(root)
            self.assertIsNone(why)
            lines = "".join(f"{rel}\0{hashlib.sha256((root / rel).read_bytes()).hexdigest()}\n"
                            for rel in ("manifest.json", "sub/orders.jsonl"))
            self.assertEqual(hashlib.sha256(lines.encode("utf-8")).hexdigest(), digest)

    def test_changed_content_and_files_are_caught(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._bundle(tmp)
            digest, _ = self.m.bundle_snapshot(root)
            mtime = (root / "sub" / "orders.jsonl").stat().st_mtime_ns
            (root / "sub" / "orders.jsonl").write_text('{"o": 2}\n', encoding="utf-8")   # 같은 크기, 원가만 바꾼 꼴
            os.utime(root / "sub" / "orders.jsonl", ns=(mtime, mtime))
            self.assertNotEqual(digest, self.m.bundle_snapshot(root)[0])
        with tempfile.TemporaryDirectory() as tmp:
            root = self._bundle(tmp)
            os.symlink(root / "manifest.json", root / "link.json")
            self.assertIsNotNone(self.m.bundle_snapshot(root)[1])
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNotNone(self.m.bundle_snapshot(Path(tmp) / "none")[1])
            (Path(tmp) / "empty").mkdir()
            self.assertIsNotNone(self.m.bundle_snapshot(Path(tmp) / "empty")[1])

    def test_copy_holds_exactly_the_hashed_bytes(self) -> None:
        """#344 3차 리뷰(P2) — 분석은 지문을 낸 바이트의 비공개 사본을 해석한다. 사본을 만든 뒤 원본을 바꿔도 사본은 그대로다."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._bundle(tmp)
            digest, _ = self.m.bundle_snapshot(root)
            copy = Path(tmp) / "copy"
            copied, why = self.m.bundle_copy(root, copy)
            self.assertIsNone(why)
            self.assertEqual(digest, copied)
            self.assertEqual(digest, self.m.bundle_snapshot(copy)[0])
            self.assertEqual(0o700, copy.stat().st_mode & 0o777)
            self.assertEqual(0o400, (copy / "sub" / "orders.jsonl").stat().st_mode & 0o777)
            (root / "sub" / "orders.jsonl").write_text('{"o": 2}\n', encoding="utf-8")
            self.assertEqual('{"o": 1}\n', (copy / "sub" / "orders.jsonl").read_text(encoding="utf-8"))
            os.symlink(root / "manifest.json", root / "link.json")
            self.assertIsNotNone(self.m.bundle_copy(root, Path(tmp) / "linked")[1])

    def test_expected_digest_file_format(self) -> None:
        good = {s: "a" * 64 for s in self.m.ANALYZED_BRANCHES}
        with tempfile.TemporaryDirectory() as tmp:
            path = _write_json(Path(tmp) / "d.json", good)
            self.assertEqual(good, self.m.load_expected_digests(path))
            for bad in ({"S1": "a" * 64, "S5": "a" * 64}, {**good, "S2": "a" * 64}, {**good, "S1": "A" * 64},
                        {**good, "S1": "a" * 63}, {**good, "S1": 1}):
                with self.assertRaises(self.m.InputError):
                    self.m.load_expected_digests(_write_json(Path(tmp) / "bad.json", bad))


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
                read, problem = self.m.verified_events("S5", record, run_meta, recorded, None, history)
                self.assertIsNone(problem)
                self.assertEqual(["e1", "e2"], [e["event_id"] for e in read.events])

                swapped = [dict(e) for e in branch_events]
                swapped[0]["customer_id"], swapped[1]["customer_id"] = "c2", "c1"
                _write_events(root, swapped)
                read, problem = self.m.verified_events("S5", record, run_meta, recorded, None, history)
                self.assertIsNone(read)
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

    def test_branch_read_collects_treatment_exposures_on_the_same_read(self) -> None:
        from src.orchestration import branch_invariance as bi

        branch_events = [_event(1, "c1", "campaign_exposed", campaign_id="k1", treatment_id="T3"),
                         _event(2, "c1", "push_sent", campaign_id="k1", treatment_id="T3"),
                         _event(3, "c2", "coupon_exposed", campaign_id="k1", coupon_id="x"),   # treatment_id 없음
                         _event(4, "c3", "page_view", treatment_id="T1")]                        # 노출 이벤트가 아니다
        history, recorded = self._recorded([], branch_events)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "S6" / "raw"
            _write_events(root, branch_events)
            with mock.patch.object(bi, "verify_branch_read", return_value=({"fingerprints": {}}, None)), \
                    mock.patch.object(bi, "_unchanged", return_value=True):
                read, problem = self.m.verified_events("S6", {"raw_root": str(root), "n_events_read": 3},
                                                       {"raw_roots": {"S6": str(root)}}, recorded, None, history)
        self.assertIsNone(problem)
        self.assertEqual({"c1": frozenset({"T3"}), "c2": frozenset({""})}, dict(read.exposures))

    def test_read_history_matches_branch_invariance(self) -> None:
        from src.orchestration import branch_invariance as bi

        events = [_event(1, "c1", "campaign_exposed", campaign_id="k1", treatment_id="T2"), _event(2, "c2", "search")]
        with tempfile.TemporaryDirectory() as tmp:
            _write_events(Path(tmp), events)
            hashes, exposures, why = self.m.read_history({"root": tmp})
            self.assertIsNone(why)
            self.assertEqual(bi.history_hashes({"root": tmp}), (hashes, None))
            self.assertEqual([("c1", "T2", "2025-12-22T10:00:00+09:00")], exposures)
        self.assertEqual((None, None), self.m.read_history({"root": "/없는/경로"})[:2])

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


@unittest.skipUnless(_DEPS, "numpy · pandas · PyYAML 필요")
class AnalyzeOrderAndBlindTests(unittest.TestCase):
    """합성 결과 폴더 — 단계 순서(B-9 먼저) · 교환 묶음 지문 · ⑤ 비차단 · blind 허용 목록(#344 1 · 2차 리뷰)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.m = _load()

    def _run_dir(self, tmp, *, b9_result="same", ids=(RID, RID, RID), write_b9=True, seed=7, b9_overrides=None):
        root = Path(tmp) / "results" / "run"
        comparison, report = _b9_fixture(result=b9_result, run_id=ids[0])
        report["run_id"] = ids[2]
        report.update(b9_overrides or {})
        for strategy in self.m.ANALYZED_BRANCHES:
            bundle = Path(tmp) / RID / "branches" / strategy / "exchange"
            bundle.mkdir(parents=True)
            (bundle / "manifest.json").write_text(json.dumps({"branch": strategy}), encoding="utf-8")
            comparison["strategy_details"][strategy]["measured_economics"] = {
                "raw_root": str(Path(tmp) / RID / "branches" / strategy / "raw"), "bundle_root": str(bundle)}
        comparison["strategies"] = [{"id": s, "incremental_profit_vs_S1": 0.0} for s in ("S1", "S5", "S6")]
        run_meta = {"run_id": ids[1], "seed": seed, "timeline": dict(TIMELINE), "event_read_evidence": _evidence(tmp)}
        _write_json(root / "strategy_comparison.json", comparison)
        _write_json(root / "run_meta.json", run_meta)
        if write_b9:
            _write_json(root / "branch_invariance.json", report)
        return root

    def _digests(self, tmp, **override):
        digests = {s: self.m.bundle_snapshot(Path(tmp) / RID / "branches" / s / "exchange")[0]
                   for s in self.m.ANALYZED_BRANCHES}
        digests.update(override)
        return _write_json(Path(tmp) / "digests.json", digests)

    def _main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = self.m.main(argv)
        return code, out.getvalue(), err.getvalue()

    def _out(self, tmp, run, digests=None):
        target = Path(tmp) / "out" / "result.json"
        code, out, err = self._main([str(run), "--out", str(target), "--bundle-digests", str(digests or self._digests(tmp))])
        return code, (json.loads(target.read_text(encoding="utf-8")) if target.exists() else None), err

    def test_b9_is_checked_before_any_other_step(self) -> None:
        """#344 2차 리뷰(P3) — B-9 differs 인데 RCT 파일 하나가 빠졌다고 종료 2 가 먼저 나왔다. 이제 ② 에서 3 이다."""
        with tempfile.TemporaryDirectory() as tmp:
            run = self._run_dir(tmp, b9_result="differs")   # run_meta 에 RCT · Feature · 배정 기록이 아예 없다
            with mock.patch.object(self.m, "read_content", side_effect=AssertionError("③ 을 부르면 안 된다")):
                code, written, _ = self._out(tmp, run)
                self.assertEqual(self.m.EXIT_B9, code)
                self.assertEqual("b9_unconfirmed", written["outcome"])
                self.assertEqual("differs", written["b9"]["result"])
                for key in ("comparisons", "identity", "content", "balance", "at_str_01", "bundle_digests"):
                    self.assertNotIn(key, written)
                code, out, err = self._main([str(run), "--blind"])
            self.assertEqual(self.m.EXIT_B9, code)
            self.assertIn("result=differs", out)
            self.assertNotIn("교환 묶음", out)
            self.assertEqual(self.m.BLIND_MESSAGES[self.m.EXIT_B9], err.strip())

    def test_out_needs_well_formed_bundle_digests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run = self._run_dir(tmp)
            target = Path(tmp) / "r.json"
            code, _, err = self._main([str(run), "--out", str(target)])
            self.assertEqual(self.m.EXIT_INPUT, code)
            self.assertIn("--bundle-digests", err)
            bad = _write_json(Path(tmp) / "bad.json", {"S1": "a" * 64})
            code, _, _ = self._main([str(run), "--out", str(target), "--bundle-digests", str(bad)])
            self.assertEqual(self.m.EXIT_INPUT, code)
            self.assertFalse(target.exists())

    def test_b9_comes_before_the_digest_file_contents(self) -> None:
        """#344 3차 리뷰(P3) — B-9 differs 인데 지문 JSON 에 S1 하나만 넣으면 종료 2 였다. 파일 내용은 ② 뒤에 읽는다."""
        with tempfile.TemporaryDirectory() as tmp:
            run = self._run_dir(tmp, b9_result="differs")
            bad = _write_json(Path(tmp) / "bad.json", {"S1": "a" * 64})
            code, written, _ = self._out(tmp, run, bad)
            self.assertEqual(self.m.EXIT_B9, code)
            self.assertEqual("b9_unconfirmed", written["outcome"])
            (Path(tmp) / "bad.json").write_text("{", encoding="utf-8")
            self.assertEqual(self.m.EXIT_B9, self._out(tmp, run, bad)[0])

    def _read(self, tmp, run, expected=None):
        comparison = json.loads((run / "strategy_comparison.json").read_text(encoding="utf-8"))
        run_meta = json.loads((run / "run_meta.json").read_text(encoding="utf-8"))
        return self.m.read_content(comparison["strategy_details"], run_meta, comparison, RID, expected)

    def test_analysis_parses_a_private_copy_of_the_posted_bytes(self) -> None:
        """#344 3차 리뷰(P2) — 해시 대조 직후 S5 원가를 크기 · mtime 을 유지한 채 바꾸면 게시 지문 · identity 는 그대로인데
        방향이 바뀌었다. 지금은 ③-나 가 지문을 낸 바이트를 사본으로 옮겨 그 사본만 해석하고, 사본 지문이 ③-가 와 다르면 멈춘다."""
        with tempfile.TemporaryDirectory() as tmp:
            run = self._run_dir(tmp)
            expected = json.loads(self._digests(tmp).read_text(encoding="utf-8"))
            parsed: list[Path] = []
            target = Path(tmp) / RID / "branches" / "S5" / "exchange" / "manifest.json"

            def verified(strategy, *args):
                if strategy == "S5":   # ③-가 의 지문 뒤 · 해석 전에 원본을 바꾼다(크기 · mtime 유지)
                    mtime = target.stat().st_mtime_ns
                    target.write_text(json.dumps({"branch": "S9"}), encoding="utf-8")
                    os.utime(target, ns=(mtime, mtime))
                return self.m.BranchRead(events=[], exposures={}), None

            def load(root):
                parsed.append(Path(root))
                self.assertFalse(Path(root).is_relative_to(Path(tmp)))
                return SimpleNamespace(orders={}, generated_at=None)

            with mock.patch.object(self.m, "read_history", return_value=([], [], None)), \
                    mock.patch.object(self.m, "verified_events", side_effect=verified), \
                    mock.patch.object(self.m, "load_bundle", side_effect=load), \
                    mock.patch.object(self.m, "bundle_problem", return_value=None), \
                    mock.patch.object(self.m, "branch_profit", return_value="profit"):
                read = self._read(tmp, run, expected)
            self.assertTrue(read["content"]["S1"]["match"])
            self.assertTrue(read["content"]["S6"]["match"])
            self.assertFalse(read["content"]["S5"]["match"])
            self.assertIn("지문을 낸 뒤 바뀌었다", read["content"]["S5"]["problem"])
            self.assertEqual(2, len(parsed))                      # S1 · S6 사본만 해석했다
            self.assertTrue(all(not p.exists() for p in parsed))  # 사본은 지웠다

    def test_bundle_root_must_sit_under_this_runs_branches_without_links(self) -> None:
        """#344 3차 리뷰(P2) — 묶음 루트의 링크를 `.resolve()` 뒤에 보아 실제 `--out` 에서는 링크가 통과했다."""
        for how in ("link", "elsewhere"):
            with tempfile.TemporaryDirectory() as tmp:
                run = self._run_dir(tmp)
                comparison = json.loads((run / "strategy_comparison.json").read_text(encoding="utf-8"))
                original = Path(tmp) / RID / "branches" / "S5" / "exchange"
                if how == "link":
                    moved = Path(tmp) / "moved"
                    original.rename(moved)
                    os.symlink(moved, original)
                else:
                    other = Path(tmp) / "elsewhere" / RID / "branches" / "S5" / "exchange"
                    other.parent.mkdir(parents=True)
                    original.rename(other)
                    comparison["strategy_details"]["S5"]["measured_economics"]["bundle_root"] = str(other)
                    _write_json(run / "strategy_comparison.json", comparison)
                with mock.patch.object(self.m, "read_history", side_effect=AssertionError("원본을 읽으면 안 된다")):
                    read = self._read(tmp, run)
                self.assertFalse(read["content"]["S5"]["match"], how)
                self.assertIn("링크", read["content"]["S5"]["problem"], how)
                self.assertIsNone(read["bundle_digests"]["S5"], how)
                self.assertTrue(read["content"]["S1"]["match"], how)

    def test_a_linked_run_data_folder_stops_the_bundle_check(self) -> None:
        """#344 4차 리뷰(P2) — blind 지문을 낸 뒤 `<실행 ID>` 폴더를 옮기고 그 자리만 링크로 바꾸면, 메타데이터 · 게시 지문을
        그대로 둔 `--out` 이 종료 0 으로 주 구간을 냈다. 이제 원본을 읽기 전에 세 묶음 모두 불일치(1)이고 지문을 내지 않는다."""
        with tempfile.TemporaryDirectory() as tmp:
            run = self._run_dir(tmp)
            digests = self._digests(tmp)   # 링크 전 게시 지문 — 실제 사용 바이트와 같다
            moved = Path(tmp) / "moved"
            (Path(tmp) / RID).rename(moved)
            os.symlink(moved, Path(tmp) / RID)
            with mock.patch.object(self.m, "read_history", side_effect=AssertionError("원본을 읽으면 안 된다")):
                code, written, _ = self._out(tmp, run, digests)
                self.assertEqual(self.m.EXIT_MISMATCH, code)
                self.assertEqual("content_mismatch", written["outcome"])
                self.assertNotIn("comparisons", written)
                for strategy in self.m.ANALYZED_BRANCHES:
                    self.assertFalse(written["content"][strategy]["match"], strategy)
                    self.assertIn("데이터 폴더부터", written["content"][strategy]["problem"], strategy)
                    self.assertIsNone(written["bundle_digests"][strategy], strategy)
                code, out, err = self._main([str(run), "--blind"])
            self.assertEqual(self.m.EXIT_MISMATCH, code)
            self.assertEqual(self.m.BLIND_MESSAGES[self.m.EXIT_MISMATCH], err.strip())

    def test_wrong_bundle_digest_stops_before_reading_raw(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run = self._run_dir(tmp)
            digests = self._digests(tmp, S5="0" * 64)
            with mock.patch.object(self.m, "read_history", side_effect=AssertionError("원본을 읽으면 안 된다")):
                code, written, _ = self._out(tmp, run, digests)
            self.assertEqual(self.m.EXIT_MISMATCH, code)
            self.assertEqual("content_mismatch", written["outcome"])
            self.assertIn("--bundle-digests", written["content"]["S5"]["problem"])
            self.assertTrue(written["content"]["S1"]["match"])
            self.assertNotIn("comparisons", written)

    def test_b9_same_does_not_skip_the_content_check(self) -> None:
        """B-9 가 same 이어도 분석이 읽는 원본의 내용 지문을 대조한다 — 본선 t2 근거가 없으면 불일치로 멈춘다."""
        with tempfile.TemporaryDirectory() as tmp:
            run = self._run_dir(tmp)
            code, written, _ = self._out(tmp, run)
            self.assertEqual(self.m.EXIT_MISMATCH, code)
            self.assertEqual("content_mismatch", written["outcome"])
            self.assertEqual({"S1", "S5", "S6"}, set(written["content"]))
            self.assertTrue(all(not entry["match"] for entry in written["content"].values()))
            self.assertNotIn("comparisons", written)
            code, out, _ = self._main([str(run), "--blind"])
            self.assertEqual(self.m.EXIT_MISMATCH, code)
            expected = json.loads(self._digests(tmp).read_text(encoding="utf-8"))
            for strategy, digest in expected.items():
                self.assertIn(f"교환 묶음 내용 지문 {strategy}: {digest}", out)

    def test_run_id_mismatch_and_missing_b9_report_are_input_errors(self) -> None:
        for kwargs in ({"ids": (RID, "SP-other", RID)}, {"ids": (RID, RID, "SP-other")}, {"write_b9": False}):
            with tempfile.TemporaryDirectory() as tmp:
                run = self._run_dir(tmp, **kwargs)
                code, written, _ = self._out(tmp, run)
                self.assertEqual(self.m.EXIT_INPUT, code, kwargs)
                self.assertIsNone(written)
                code, _, _ = self._main([str(run), "--blind"])
                self.assertEqual(self.m.EXIT_INPUT, code, kwargs)

    def test_blind_prints_only_allowed_values(self) -> None:
        """#344 2차 리뷰(P2) — B-9 result 에 금액 꼴 값을 넣으면 blind stdout 에 `result=<원문>` 이 찍혔다."""
        cases = [({"b9_overrides": {"status": AMOUNT}}, self.m.EXIT_B9),
                 ({"b9_overrides": {"complete": AMOUNT}}, self.m.EXIT_B9),
                 ({"b9_overrides": {"complete": 1}}, self.m.EXIT_B9),
                 ({"b9_overrides": {"result": AMOUNT}}, self.m.EXIT_B9),
                 ({"b9_result": "differs", "seed": AMOUNT}, self.m.EXIT_B9),
                 ({"b9_result": "differs", "seed": float(AMOUNT)}, self.m.EXIT_B9),
                 ({"b9_result": "differs", "ids": (AMOUNT,) * 3}, self.m.EXIT_B9),
                 ({"seed": AMOUNT}, self.m.EXIT_MISMATCH)]
        for kwargs, expected in cases:
            with tempfile.TemporaryDirectory() as tmp:
                run = self._run_dir(tmp, **kwargs)
                before = sorted(Path(tmp).rglob("*"))
                code, out, err = self._main([str(run), "--blind"])
                self.assertEqual(expected, code, kwargs)
                self.assertNotIn("987654321", out + err, kwargs)
                self.assertIn(self.m.UNKNOWN, out, kwargs)
                self.assertEqual(before, sorted(Path(tmp).rglob("*")))

    def test_safe_value_rules(self) -> None:
        self.assertEqual(RID, self.m.safe_run_id(RID))
        for value in (AMOUNT, "R", f"{RID} ", None, 7):
            self.assertEqual(self.m.UNKNOWN, self.m.safe_run_id(value))
        self.assertEqual("7", self.m.safe_seed(7))
        for value in (True, 7.0, AMOUNT, None):
            self.assertEqual(self.m.UNKNOWN, self.m.safe_seed(value))
        self.assertEqual("ok", self.m.safe_b9("status", "ok"))
        self.assertEqual("None", self.m.safe_b9("result", None))
        self.assertEqual("False", self.m.safe_b9("complete", False))
        for field, value in (("status", "same"), ("result", "ok"), ("complete", 0), ("complete", "True"),
                             ("result", ["same"]), ("status", AMOUNT)):
            self.assertEqual(self.m.UNKNOWN, self.m.safe_b9(field, value))
        self.assertEqual("rct_missing", self.m.safe_code("rct_missing"))
        self.assertEqual(self.m.UNKNOWN, self.m.safe_code(AMOUNT))
        self.assertEqual("a" * 64, self.m.safe_digest("a" * 64))
        self.assertEqual(self.m.UNKNOWN, self.m.safe_digest(AMOUNT))

    def test_blind_hides_values_from_a_real_input_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run = self._run_dir(tmp, ids=(RID, AMOUNT, RID))
            before = sorted(Path(tmp).rglob("*"))
            code, out, err = self._main([str(run), "--blind"])
            self.assertEqual(self.m.EXIT_INPUT, code)
            self.assertNotIn("987654321", out + err)
            self.assertEqual("", out)
            self.assertEqual(self.m.BLIND_MESSAGES[self.m.EXIT_INPUT], err.strip())
            self.assertEqual(before, sorted(Path(tmp).rglob("*")))
            code, written, err = self._out(tmp, run)
            self.assertEqual(self.m.EXIT_INPUT, code)
            self.assertIn("987654321", err)                # --out 은 세부 진단을 남긴다
            self.assertIsNone(written)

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

    def _synthetic_content(self):
        """③ 을 통과한 상태 — S5 는 두 고객 모두 금액 꼴 값으로 S1 보다 크다(모든 재추출 합 > 0). S6 = S1."""
        roster = frozenset({"a", "b"})
        s1 = self.m.BranchProfit(per_customer={"a": 10.0, "b": 5.0}, fixed_cost=0.0, total=15.0, customers=roster)
        s5 = self.m.BranchProfit(per_customer={"a": float(AMOUNT), "b": float(AMOUNT)}, fixed_cost=0.0,
                                 total=2 * float(AMOUNT), customers=roster)
        return {"bundle_digests": {s: "a" * 64 for s in self.m.ANALYZED_BRANCHES}, "bundle_shared_by": [],
                "content": {s: {"match": True, "problem": None} for s in self.m.ANALYZED_BRANCHES},
                "branches": {"S1": s1, "S5": s5, "S6": s1}, "exposures": {}, "history_exposures": None}

    def _identity_ready(self, run):
        comparison = json.loads((run / "strategy_comparison.json").read_text(encoding="utf-8"))
        totals = {"S1": 15.0, "S5": 2 * float(AMOUNT), "S6": 15.0}
        for strategy, total in totals.items():
            comparison["strategy_details"][strategy]["measured_economics"].update(
                {"status": "ok", "metrics": {"contribution_profit": {"status": "ok", "value": total}}})
        comparison["strategies"] = [{"id": "S1", "incremental_profit_vs_S1": 0.0},
                                    {"id": "S5", "incremental_profit_vs_S1": 2 * float(AMOUNT) - 15.0, "roi_case": "normal",
                                     "guardrails": {"ok": True}},
                                    {"id": "S6", "incremental_profit_vs_S1": 0.0}]
        _write_json(run / "strategy_comparison.json", comparison)

    def test_unavailable_checks_do_not_block_the_primary_comparison(self) -> None:
        """#344 2차 리뷰(P3) — B-9 가 성립한 뒤 Balance · AT-STR-01 입력이 없으면 그 점검만 확인 불가, 주 비교는 그대로."""
        with tempfile.TemporaryDirectory() as tmp:
            run = self._run_dir(tmp)
            self._identity_ready(run)
            with mock.patch.object(self.m, "read_content", return_value=self._synthetic_content()):
                code, written, _ = self._out(tmp, run)
                self.assertEqual(self.m.EXIT_OK, code)
                self.assertEqual(("unavailable", "rct_record_missing"),
                                 (written["balance"]["status"], written["balance"]["reason_code"]))
                self.assertEqual("판정 불가", written["balance"]["uplift_interpretation"])
                self.assertEqual(("unavailable", "assignment_record_missing"),
                                 (written["at_str_01"]["status"], written["at_str_01"]["reason_code"]))
                self.assertEqual(self.m.AT_STR_01_UNAVAILABLE, written["comparisons"]["secondary"]["label"])
                self.assertIsNotNone(written["comparisons"]["primary"]["interval"])
                self.assertEqual(self.m.VERDICT_AI, written["comparisons"]["primary"]["statistical_direction"])
                code, out, err = self._main([str(run), "--blind"])
            self.assertEqual(self.m.EXIT_OK, code)
            self.assertEqual("", err)
            self.assertNotIn("987654321", out)
            self.assertNotIn(self.m.VERDICT_AI, out)
            self.assertIn("Balance Check: 확인 불가(rct_record_missing)", out)
            self.assertIn("AT-STR-01: 확인 불가(assignment_record_missing)", out)
            self.assertIn(f"run_id {RID} · seed 7", out)

    def test_a_crashing_check_does_not_block_the_primary_comparison(self) -> None:
        """#344 3차 리뷰(P2) — S6 기록이 깨져 보조 점검이 예외를 내면 `--out` 이 주 비교 전에 멈추고 `--blind` 는 2 였다."""
        with tempfile.TemporaryDirectory() as tmp:
            run = self._run_dir(tmp)
            self._identity_ready(run)
            crash = AttributeError("'list' object has no attribute 'get'")
            with mock.patch.object(self.m, "read_content", return_value=self._synthetic_content()), \
                    mock.patch.object(self.m, "at_str_01", side_effect=crash):
                code, written, _ = self._out(tmp, run)
                self.assertEqual(self.m.EXIT_OK, code)
                self.assertEqual(("unavailable", "at_str_01_input_error"),
                                 (written["at_str_01"]["status"], written["at_str_01"]["reason_code"]))
                self.assertEqual(self.m.VERDICT_AI, written["comparisons"]["primary"]["statistical_direction"])
                code, out, _ = self._main([str(run), "--blind"])
            self.assertEqual(self.m.EXIT_OK, code)
            self.assertIn("AT-STR-01: 확인 불가(at_str_01_input_error)", out)

    def test_out_labels_the_direction_and_roi_separately(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run = self._run_dir(tmp)
            self._identity_ready(run)
            with mock.patch.object(self.m, "read_content", return_value=self._synthetic_content()):
                code, out, _ = self._main([str(run), "--out", str(Path(tmp) / "r.json"),
                                           "--bundle-digests", str(self._digests(tmp))])
        self.assertEqual(0, code)
        self.assertIn(f"{self.m.STATISTICAL_DIRECTION}(S5 − S1): {self.m.VERDICT_AI}", out)
        self.assertIn("ROI-006 점검(S5): roi_case=normal", out)
        self.assertIn(self.m.PROJECT_SUCCESS_NOTE, out)


if __name__ == "__main__":
    unittest.main()
