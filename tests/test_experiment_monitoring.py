"""PSI · 드리프트 · 성능 추이 · 경보 — 합성 분포로 정답 대조 (스프린트 1 D12, 에픽 #142)."""

from __future__ import annotations

import math
import unittest
from importlib.util import find_spec

DEPS = all(find_spec(m) for m in ("numpy", "pandas", "sklearn"))
REASON = "BLOCKED: numpy/pandas/scikit-learn 미설치"

if DEPS:
    import numpy as np
    import pandas as pd

    from src.decision.monitoring import (LEVEL_ALERT, LEVEL_NA, LEVEL_STABLE, LEVEL_WARNING, alerts,
                                         feature_basis, feature_drift, performance_rule_checks,
                                         performance_trend, psi, psi_level)


@unittest.skipUnless(DEPS, REASON)
class TestPsi(unittest.TestCase):
    def setUp(self) -> None:
        self.rng = np.random.default_rng(7)

    def test_same_distribution_near_zero(self) -> None:
        a, b = self.rng.normal(0, 1, 20000), self.rng.normal(0, 1, 20000)
        self.assertLess(psi(a, b), 0.01)
        self.assertAlmostEqual(0.0, psi(a, a), places=12)

    def test_shifted_distribution_large(self) -> None:
        a, b = self.rng.normal(0, 1, 20000), self.rng.normal(1, 1, 20000)
        self.assertGreater(psi(a, b), 0.25)
        small = psi(a, self.rng.normal(0.3, 1, 20000))
        self.assertGreater(small, 0.05)
        self.assertLess(small, psi(a, b))  # 이동이 클수록 크다

    def test_known_value_two_bins(self) -> None:
        # 기준 0/1 반반 → 실제 0 이 80 %. 구간: (<0) (0] (0,1] (>1) 결손. 앞·뒤·결손은 EPS 바닥.
        e = np.array([0.0] * 50 + [1.0] * 50)
        a = np.array([0.0] * 80 + [1.0] * 20)
        expect = (0.8 - 0.5) * math.log(0.8 / 0.5) + (0.2 - 0.5) * math.log(0.2 / 0.5)
        self.assertAlmostEqual(expect, psi(e, a), places=6)

    def test_missing_is_its_own_bin(self) -> None:
        base = self.rng.normal(0, 1, 10000)
        cur = base.copy()
        cur[:3000] = np.nan  # 값 분포는 그대로, 결손률만 0 → 30 %
        self.assertGreater(psi(base, cur), 0.25)
        both = base.copy()
        both[:3000] = np.nan
        self.assertLess(psi(both, both), 1e-12)  # 결손이 같으면 드리프트 아님

    def test_out_of_range_detected(self) -> None:
        const = np.zeros(1000)
        self.assertGreater(psi(const, const - 1), 0.25)  # 기준 최솟값 아래로 이동
        self.assertGreater(psi(const, const + 1), 0.25)  # 기준 최댓값 위로 이동

    def test_empty_is_nan(self) -> None:
        self.assertTrue(math.isnan(psi([], [1.0, 2.0])))
        self.assertEqual(LEVEL_NA, psi_level(math.nan))

    def test_categorical(self) -> None:
        e = pd.Series(["a"] * 50 + ["b"] * 50)
        self.assertLess(psi(e, e), 1e-12)
        self.assertGreater(psi(e, pd.Series(["a"] * 90 + ["b"] * 10)), 0.25)

    def test_levels(self) -> None:
        self.assertEqual(LEVEL_STABLE, psi_level(0.05))
        self.assertEqual(LEVEL_WARNING, psi_level(0.1))
        self.assertEqual(LEVEL_WARNING, psi_level(0.2))
        self.assertEqual(LEVEL_ALERT, psi_level(0.25))


@unittest.skipUnless(DEPS, REASON)
class TestFeatureDrift(unittest.TestCase):
    def test_table(self) -> None:
        rng = np.random.default_rng(1)
        ref = pd.DataFrame({"stable": rng.normal(0, 1, 5000), "moved": rng.normal(0, 1, 5000),
                            "only_ref": rng.normal(0, 1, 5000)})
        cur = pd.DataFrame({"stable": rng.normal(0, 1, 5000), "moved": rng.normal(2, 1, 5000)})
        d = feature_drift(ref, cur)
        self.assertEqual(LEVEL_STABLE, d.loc["stable", "level"])
        self.assertEqual(LEVEL_ALERT, d.loc["moved", "level"])
        self.assertEqual(LEVEL_NA, d.loc["only_ref", "level"])  # 빠뜨리지 않고 계산 불가로 남긴다
        self.assertTrue(pd.isna(d.loc["only_ref", "psi"]))  # 0 이 아니다
        self.assertGreater(d.loc["moved", "ks_stat"], 0.5)
        a = alerts(d, None)
        self.assertEqual(["moved"], [x["feature"] for x in a])
        self.assertEqual(LEVEL_ALERT, a[0]["severity"])


@unittest.skipUnless(DEPS, REASON)
class TestPerformanceTrend(unittest.TestCase):
    def test_trend_and_alerts(self) -> None:
        y = np.array([0, 0, 1, 1] * 50)
        good = np.where(y == 1, 0.8, 0.2).astype(float)
        noisy = np.array([0.6, 0.4, 0.4, 0.6] * 50)  # AUC 0.5
        trend = performance_trend({"t1": (y, good), "t2": (y, noisy), "t3": (np.zeros(10), np.full(10, 0.3))},
                                  threshold=0.5)
        self.assertAlmostEqual(1.0, trend.loc["t1", "roc_auc"])
        self.assertAlmostEqual(0.5, trend.loc["t2", "roc_auc"])
        self.assertAlmostEqual(0.04, trend.loc["t1", "brier"])
        self.assertAlmostEqual(1.0, trend.loc["t1", "precision"])
        self.assertAlmostEqual(0.5, trend.loc["t2", "recall"])
        self.assertTrue(pd.isna(trend.loc["t3", "roc_auc"]))  # 단일 클래스 — 0.5 로 채우지 않는다
        a = alerts(None, trend)
        perf = {(x["time"], x["metric"]) for x in a if x["type"] == "performance"}
        self.assertIn(("t2", "roc_auc"), perf)
        self.assertIn(("t2", "brier"), perf)
        self.assertIn(("t3", "roc_auc"), {(x["time"], x["metric"]) for x in a
                                          if x["type"] == "performance_not_evaluable"})

    def test_dataframe_input_and_no_threshold(self) -> None:
        frame = pd.DataFrame({"time": ["a"] * 4 + ["b"] * 4, "y": [0, 1, 0, 1] * 2,
                              "p": [0.1, 0.9, 0.2, 0.8, 0.9, 0.1, 0.8, 0.2]})
        trend = performance_trend(frame)
        self.assertAlmostEqual(1.0, trend.loc["a", "roc_auc"])
        self.assertAlmostEqual(0.0, trend.loc["b", "roc_auc"])
        self.assertTrue(pd.isna(trend.loc["a", "precision"]))  # 임계값을 여기서 고르지 않는다


@unittest.skipUnless(DEPS, REASON)
class TestNonFiniteFeatures(unittest.TestCase):
    """#361 리뷰 — ±∞ 가 있는 Feature 가 「안정」으로 나오지 않는다. PSI · KS · 결손률에 같은 규칙."""

    def test_infinity_in_reference_is_not_evaluable_not_stable(self) -> None:
        # 리뷰 반례: 기준 [0, +∞] · 현재 [0, 1] 이 PSI 0(안정)으로 나왔다.
        self.assertTrue(math.isnan(psi(np.array([0.0, np.inf]), np.array([0.0, 1.0]))))
        ref = pd.DataFrame({"x": [0.0, np.inf] * 50, "ok": np.linspace(0, 1, 100)})
        cur = pd.DataFrame({"x": [0.0, 1.0] * 50, "ok": np.linspace(0, 1, 100)})
        d = feature_drift(ref, cur)
        self.assertEqual(LEVEL_NA, d.loc["x", "level"])
        self.assertTrue(pd.isna(d.loc["x", "psi"]))
        self.assertIn("±∞", d.loc["x", "reason"])
        self.assertIn("기준 50건 · 현재 0건", d.loc["x", "reason"])
        self.assertTrue(pd.isna(d.loc["x", "ks_stat"]))  # KS 도 내지 않는다
        self.assertEqual((0.5, 0.0), (d.loc["x", "nonfinite_ref"], d.loc["x", "nonfinite_cur"]))
        self.assertEqual((0.0, 0.0), (d.loc["x", "missing_ref"], d.loc["x", "missing_cur"]))  # 결손률은 NaN 만 센다
        self.assertEqual(LEVEL_STABLE, d.loc["ok", "level"])  # 다른 Feature 에는 번지지 않는다
        self.assertEqual((0.0, 0.0), (d.loc["ok", "nonfinite_ref"], d.loc["ok", "nonfinite_cur"]))

    def test_infinity_on_either_side_and_either_sign(self) -> None:
        clean = np.linspace(0, 1, 100)
        for ref, cur in ((clean, np.r_[clean[:-1], np.inf]), (clean, np.r_[clean[:-1], -np.inf]),
                         (np.r_[clean[:-1], -np.inf], clean), (np.r_[clean[:-1], np.inf], np.r_[clean[:-1], np.inf])):
            with self.subTest(ref_last=ref[-1], cur_last=cur[-1]):
                self.assertTrue(math.isnan(psi(ref, cur)))
                d = feature_drift(pd.DataFrame({"x": ref}), pd.DataFrame({"x": cur}))
                self.assertEqual(LEVEL_NA, d.loc["x", "level"])
                self.assertEqual([], alerts(d, None))  # 값이 없으니 임계 경보는 없다 — 보고서가 따로 계산 불가 경보를 낸다

    def test_missing_values_are_still_a_bin_not_an_error(self) -> None:
        ref = pd.DataFrame({"x": np.linspace(0, 1, 200)})
        cur = pd.DataFrame({"x": [np.nan] * 100 + list(np.linspace(0, 1, 100))})
        d = feature_drift(ref, cur)
        self.assertEqual(LEVEL_ALERT, d.loc["x", "level"])
        self.assertEqual((0.0, 0.5, 0.0, 0.0), (d.loc["x", "missing_ref"], d.loc["x", "missing_cur"],
                                                d.loc["x", "nonfinite_ref"], d.loc["x", "nonfinite_cur"]))

    def test_reference_without_finite_values_keeps_the_value_and_says_so(self) -> None:
        ref = pd.DataFrame({"none_then_some": [np.nan] * 100, "none_both": [np.nan] * 100, "plain": np.linspace(0, 1, 100)})
        cur = pd.DataFrame({"none_then_some": [np.nan] * 60 + [1.0] * 40, "none_both": [np.nan] * 100,
                            "plain": np.linspace(0, 1, 100)})
        d = feature_drift(ref, cur)
        self.assertEqual(LEVEL_ALERT, d.loc["none_then_some", "level"])  # 결손률 100% → 60% 는 드리프트다(기존 규칙 그대로)
        self.assertIn("결손률 변화만", d.loc["none_then_some", "note"])
        self.assertEqual((0.0, LEVEL_STABLE), (d.loc["none_both", "psi"], d.loc["none_both", "level"]))
        self.assertIn("비교할 값 분포가 없다", d.loc["none_both", "note"])
        self.assertTrue(pd.isna(d.loc["plain", "note"]))


@unittest.skipUnless(DEPS, REASON)
class TestThresholdBoundaries(unittest.TestCase):
    """#361 리뷰 — 「≥ 임계」가 부동소수점 오차로 빠지지 않는다. 미만 · 동일 · 초과."""

    @staticmethod
    def _trend(**columns):
        base = {"roc_auc": [0.9, 0.9], "pr_auc": [0.9, 0.9], "brier": [0.1, 0.1]}
        return pd.DataFrame({**base, **columns}, index=["t1", "t2"])

    def _fired(self, **columns):
        return [(a["type"], a["metric"]) for a in alerts(None, self._trend(**columns))]

    def test_drop_exactly_at_threshold_fires(self) -> None:
        self.assertLess(0.85 - 0.80, 0.05)  # 저장값의 차는 0.04999999999999993 — 그대로 비교하면 빠진다
        self.assertEqual([("performance", "roc_auc")], self._fired(roc_auc=[0.85, 0.80]))
        self.assertEqual([("performance", "pr_auc")], self._fired(pr_auc=[0.85, 0.80]))
        self.assertLess(0.22 - 0.20, 0.02)
        self.assertEqual([("performance", "brier")], self._fired(brier=[0.20, 0.22]))

    def test_just_under_does_not_fire_and_over_fires(self) -> None:
        self.assertEqual([], self._fired(roc_auc=[0.85, 0.800001]))
        self.assertEqual([], self._fired(pr_auc=[0.85, 0.800001]))
        self.assertEqual([], self._fired(brier=[0.20, 0.219999]))
        self.assertEqual([("performance", "roc_auc")], self._fired(roc_auc=[0.85, 0.799999]))
        self.assertEqual([("performance", "brier")], self._fired(brier=[0.20, 0.220001]))

    def test_floor_is_strictly_below(self) -> None:
        floor = {"roc_auc_floor": 0.78}
        kinds = lambda values: [a["type"] for a in alerts(None, self._trend(roc_auc=values), floor)]
        self.assertEqual([], kinds([0.78, 0.78]))  # 같으면 발화하지 않는다
        self.assertEqual(["performance_floor"], kinds([0.78, 0.7799]))
        self.assertEqual(["performance_floor", "performance_floor"], kinds([0.7799, 0.7799]))
        self.assertEqual([], kinds([0.78, 0.78 - 1e-12]))  # 비교 정밀도(소수 9자리) 안의 차이는 같다고 본다

    def test_psi_levels_at_the_boundaries(self) -> None:
        self.assertEqual(LEVEL_WARNING, psi_level(0.1))
        self.assertEqual(LEVEL_ALERT, psi_level(0.25))
        self.assertEqual(LEVEL_WARNING, psi_level(0.3 - 0.2))  # 0.09999999999999998
        self.assertEqual(LEVEL_ALERT, psi_level(0.35 - 0.1))  # 0.24999999999999997
        self.assertEqual(LEVEL_STABLE, psi_level(0.099999))
        self.assertEqual(LEVEL_WARNING, psi_level(0.249999))
        frame = pd.DataFrame({"psi": [0.3 - 0.2, 0.35 - 0.1, 0.099999]}, index=["warn", "alert", "calm"])
        self.assertEqual([("warn", LEVEL_WARNING), ("alert", LEVEL_ALERT)],
                         [(a["feature"], a["severity"]) for a in alerts(frame, None)])


@unittest.skipUnless(DEPS, REASON)
class TestMixedTypesAreDataErrors(unittest.TestCase):
    """#361 2차 리뷰 — 기준과 현재의 자료형 종류가 다르면 ±∞ 가 범주 비교로 새어 경보 · 안정이 됐다.

    수치형 · 범주형 판정은 ``feature_basis`` 한 곳에서 한다. 오류가 있어도 각 측의 근거는 남는다.
    """

    def test_numeric_infinity_against_strings_is_not_a_drift_alert(self) -> None:
        # 리뷰 반례 ① 수치 [0, +∞] 대 문자열 ['0', '1'] 이 PSI 17.031 · 경보였고 nonfinite_ref 는 null 이었다.
        ref = pd.DataFrame({"x": [0.0, np.inf] * 50})
        cur = pd.DataFrame({"x": ["0", "1"] * 50})
        self.assertTrue(math.isnan(psi(ref["x"], cur["x"])))
        d = feature_drift(ref, cur)
        self.assertEqual(LEVEL_NA, d.loc["x", "level"])
        self.assertTrue(pd.isna(d.loc["x", "psi"]))
        self.assertTrue(pd.isna(d.loc["x", "ks_stat"]))
        self.assertIn("자료형 불일치", d.loc["x", "reason"])
        self.assertIn("기준 50건 · 현재 0건", d.loc["x", "reason"])
        self.assertEqual((0.5, 0.0), (d.loc["x", "nonfinite_ref"], d.loc["x", "nonfinite_cur"]))  # 각 측의 근거가 보인다
        self.assertEqual("float64", d.loc["x", "dtype_ref"])
        self.assertNotEqual(d.loc["x", "dtype_ref"], d.loc["x", "dtype_cur"])
        self.assertTrue(pd.isna(d.loc["x", "kind"]))
        self.assertEqual([], alerts(d, None))  # 일반 드리프트 경보를 만들지 않는다

    def test_numeric_infinity_against_the_same_values_as_objects_is_not_stable(self) -> None:
        # 리뷰 반례 ② 수치 [0, +∞] 와 값이 같은 object 열이 오류 사유를 달고도 PSI 0 · 안정이었다.
        ref = pd.DataFrame({"x": [0.0, np.inf] * 50})
        cur = pd.DataFrame({"x": pd.Series([0.0, np.inf] * 50, dtype=object)})
        self.assertTrue(math.isnan(psi(ref["x"], cur["x"])))
        d = feature_drift(ref, cur)
        self.assertEqual(LEVEL_NA, d.loc["x", "level"])
        self.assertTrue(pd.isna(d.loc["x", "psi"]))
        self.assertEqual((0.5, 0.5), (d.loc["x", "nonfinite_ref"], d.loc["x", "nonfinite_cur"]))  # object 안의 ∞ 도 센다
        self.assertEqual(("float64", "object"), (d.loc["x", "dtype_ref"], d.loc["x", "dtype_cur"]))
        self.assertIn("기준 50건 · 현재 50건", d.loc["x", "reason"])

    def test_both_numeric_control_keeps_the_evidence(self) -> None:
        d = feature_drift(pd.DataFrame({"x": [0.0, np.inf] * 50}), pd.DataFrame({"x": [0.0, 1.0] * 50}))
        self.assertEqual((LEVEL_NA, 0.5, 0.0, "numeric"),
                         (d.loc["x", "level"], d.loc["x", "nonfinite_ref"], d.loc["x", "nonfinite_cur"], d.loc["x", "kind"]))

    def test_type_mismatch_alone_is_a_data_error(self) -> None:
        cases = ((pd.Series([0.0, 1.0] * 50), pd.Series(["0", "1"] * 50)),          # 수치 ↔ 문자열
                 (pd.Series(["0", "1"] * 50), pd.Series([0.0, 1.0] * 50)),          # 문자열 ↔ 수치
                 (pd.Series([0.0, 1.0] * 50), pd.Series([0.0, 1.0] * 50, dtype=object)),  # 수치 ↔ 같은 값 object
                 (pd.Series([0.0, 1.0] * 50), pd.Series([False, True] * 50)),       # 수치 ↔ 참거짓
                 (pd.Series([True, False] * 50), pd.Series(["True", "False"] * 50)))
        for ref, cur in cases:
            with self.subTest(ref=str(ref.dtype), cur=str(cur.dtype)):
                self.assertTrue(math.isnan(psi(ref, cur)))
                d = feature_drift(pd.DataFrame({"x": ref}), pd.DataFrame({"x": cur}))
                self.assertEqual(LEVEL_NA, d.loc["x", "level"])
                self.assertIn("자료형 불일치", d.loc["x", "reason"])
                self.assertEqual((0.0, 0.0), (d.loc["x", "nonfinite_ref"], d.loc["x", "nonfinite_cur"]))

    def test_same_kind_columns_are_still_compared(self) -> None:
        text = feature_drift(pd.DataFrame({"x": ["a", "b"] * 50}), pd.DataFrame({"x": ["a"] * 80 + ["b"] * 20}))
        self.assertAlmostEqual(0.3 * math.log(0.8 / 0.5) - 0.3 * math.log(0.2 / 0.5), text.loc["x", "psi"], places=9)
        self.assertEqual((LEVEL_ALERT, "categorical"), (text.loc["x", "level"], text.loc["x", "kind"]))
        flags = feature_drift(pd.DataFrame({"x": [True, False] * 50}), pd.DataFrame({"x": [True, False] * 50}))
        self.assertEqual((0.0, LEVEL_STABLE, "boolean"), (flags.loc["x", "psi"], flags.loc["x", "level"], flags.loc["x", "kind"]))
        mixed_ints = feature_drift(pd.DataFrame({"x": [0, 1] * 50}), pd.DataFrame({"x": [0.0, 1.0] * 50}))
        self.assertEqual((0.0, "numeric"), (mixed_ints.loc["x", "psi"], mixed_ints.loc["x", "kind"]))  # 정수 ↔ 실수는 같은 종류다

    def test_infinity_inside_object_columns_on_both_sides(self) -> None:
        ref = pd.DataFrame({"x": pd.Series(["a", np.inf] * 50, dtype=object)})
        cur = pd.DataFrame({"x": pd.Series(["a", "b"] * 50, dtype=object)})
        d = feature_drift(ref, cur)
        self.assertEqual((LEVEL_NA, 0.5, 0.0), (d.loc["x", "level"], d.loc["x", "nonfinite_ref"], d.loc["x", "nonfinite_cur"]))
        words = pd.DataFrame({"x": pd.Series(["inf", "-inf"] * 50, dtype=object)})  # 문자열 'inf' 는 무한대가 아니다
        self.assertEqual(0.0, feature_drift(words, words).loc["x", "nonfinite_ref"])

    def test_one_judgement_for_psi_ks_and_the_table(self) -> None:
        basis = feature_basis(pd.Series([0.0, np.inf]), pd.Series(["0", "1"]))
        self.assertEqual((None, "numeric", "categorical", 1, 0),
                         (basis["kind"], basis["kind_ref"], basis["kind_cur"], basis["nonfinite_ref"], basis["nonfinite_cur"]))
        self.assertIn("데이터 오류", basis["error"])
        self.assertIsNone(feature_basis(pd.Series([0.0, 1.0]), pd.Series([1, 2]))["error"])


@unittest.skipUnless(DEPS, REASON)
class TestRuleEvaluationIsVisible(unittest.TestCase):
    """#361 2차 리뷰 — PR-AUC · Brier 규칙을 평가하지 못했는데 아무 표시가 없었다."""

    @staticmethod
    def _trend(**columns):
        base = {"roc_auc": [0.86, 0.845], "pr_auc": [0.85, 0.85], "brier": [0.15, 0.15]}
        return pd.DataFrame({**base, **columns}, index=["t1", "t2"])

    def test_missing_pr_auc_and_brier_are_reported_per_metric(self) -> None:
        trend = self._trend(pr_auc=[0.85, None], brier=[0.15, None])
        found = alerts(None, trend, {"roc_auc_floor": 0.78})
        self.assertEqual([("performance_not_evaluable", "t2", "pr_auc", ["pr_auc_drop"]),
                          ("performance_not_evaluable", "t2", "brier", ["brier_rise"])],
                         [(a["type"], a["time"], a["metric"], a["rules"]) for a in found])
        self.assertTrue(all("이 시점 값 결손" in a["message"] and a["reference_time"] == "t1" for a in found))
        checks = {(c["rule"], c["time"]): c for c in performance_rule_checks(trend, {"roc_auc_floor": 0.78})}
        self.assertEqual(5, len(checks))  # 하한 2 + 변화 규칙 3
        # 평가한 규칙은 그대로 평가돼 있다.
        self.assertEqual(("evaluated", False), (checks[("roc_auc_drop", "t2")]["status"], checks[("roc_auc_drop", "t2")]["fired"]))
        self.assertEqual(("evaluated", False), (checks[("roc_auc_floor", "t1")]["status"], checks[("roc_auc_floor", "t2")]["fired"]))
        self.assertEqual(("not_evaluable", None), (checks[("pr_auc_drop", "t2")]["status"], checks[("pr_auc_drop", "t2")]["fired"]))
        self.assertEqual("not_evaluable", checks[("brier_rise", "t2")]["status"])

    def test_control_with_values_restored_fires_both_rules(self) -> None:
        # 리뷰 대조군: 두 값만 0.78 · 0.18 로 되돌리면 두 경보가 난다.
        found = alerts(None, self._trend(pr_auc=[0.85, 0.78], brier=[0.15, 0.18]), {"roc_auc_floor": 0.78})
        self.assertEqual([("performance", "pr_auc"), ("performance", "brier")], [(a["type"], a["metric"]) for a in found])

    def test_missing_reference_value_names_the_side(self) -> None:
        found = alerts(None, self._trend(pr_auc=[None, 0.78]))
        self.assertEqual([("performance_not_evaluable", "pr_auc")], [(a["type"], a["metric"]) for a in found])
        self.assertIn("기준 시점 값 결손", found[0]["message"])
        both = alerts(None, self._trend(brier=[None, None]))
        self.assertIn("두 시점 값 결손", both[0]["message"])

    def test_missing_roc_auc_names_every_rule_it_blocks(self) -> None:
        found = alerts(None, self._trend(roc_auc=[0.86, None]), {"roc_auc_floor": 0.78})
        self.assertEqual([("performance_not_evaluable", "t2", "roc_auc", ["roc_auc_floor", "roc_auc_drop"])],
                         [(a["type"], a["time"], a["metric"], a["rules"]) for a in found])
        first = alerts(None, self._trend(roc_auc=[None, 0.845]), {"roc_auc_floor": 0.78})
        self.assertEqual([("t1", ["roc_auc_floor"]), ("t2", ["roc_auc_drop"])], [(a["time"], a["rules"]) for a in first])


@unittest.skipUnless(DEPS, REASON)
class TestRulesAreEvaluatedPerMetric(unittest.TestCase):
    """#361 3차 리뷰 — 규칙마다 「유효한 기준일 + 그 규칙이 읽는 지표」로 평가하고, 못 한 이유를 가른다."""

    def test_missing_auc_does_not_block_brier(self):
        trend = pd.DataFrame({"roc_auc": [0.86, None], "pr_auc": [0.85, None], "brier": [0.15, 0.18]}, index=["t1", "t2"])
        checks = {c["rule"] + "@" + c["time"]: c for c in performance_rule_checks(trend, {"roc_auc_floor": 0.78})}
        self.assertEqual((checks["brier_rise@t2"]["status"], checks["brier_rise@t2"]["fired"]), ("evaluated", True))
        self.assertEqual((checks["roc_auc_drop@t2"]["cause"], checks["pr_auc_drop@t2"]["cause"],
                          checks["roc_auc_floor@t2"]["cause"]), ("missing_metric",) * 3)
        self.assertEqual([("performance", "brier")], [(a["type"], a["metric"]) for a in alerts(None, trend)
                                                       if a["type"] == "performance"])

    def test_time_problem_column_blocks_with_its_own_cause(self):
        trend = pd.DataFrame({"time_problem": [None, "ISO 8601 시각이 아니다('now')"], "roc_auc": [0.86, None],
                              "pr_auc": [0.85, None], "brier": [0.15, None]}, index=["t1", "t2 now"])
        checks = [c for c in performance_rule_checks(trend, {"roc_auc_floor": 0.78}) if c["time"] == "t2 now"]
        self.assertEqual({(c["status"], c["cause"]) for c in checks}, {("not_evaluable", "invalid_time")})
        self.assertTrue(all("기준일 오류" in c["reason"] for c in checks))
        found = [a for a in alerts(None, trend, {"roc_auc_floor": 0.78}) if a["type"] == "performance_not_evaluable"]
        self.assertEqual({a["cause"] for a in found}, {"invalid_time"})

    def test_grouped_alert_keeps_each_rules_reason(self):
        """#361 승인 리뷰 P3 — t1 기준일이 잘못되고(NaT) t2 의 ROC-AUC 가 비면 t2 하한은 「값 결손」, 하락은 「기준 시점
        기준일 오류」다. 두 규칙을 묶은 경보에 첫 사유(missing_metric)만 남았다 — 규칙별 사유를 함께 싣는다."""
        trend = pd.DataFrame({"time_problem": ["ISO 8601 시각이 아니다(NaT)", None], "roc_auc": [None, None],
                              "pr_auc": [None, 0.85], "brier": [None, 0.15]}, index=["t1 NaT", "t2"])
        found = {(a["time"], a["metric"]): a for a in alerts(None, trend, {"roc_auc_floor": 0.78})
                 if a["type"] == "performance_not_evaluable"}
        grouped = found[("t2", "roc_auc")]
        self.assertEqual(grouped["rules"], ["roc_auc_floor", "roc_auc_drop"])
        self.assertEqual([(r["rule"], r["cause"]) for r in grouped["rule_reasons"]],
                         [("roc_auc_floor", "missing_metric"), ("roc_auc_drop", "invalid_time")])
        self.assertEqual(grouped["cause"], "mixed")          # 첫 사유 하나를 대표로 남기지 않는다
        self.assertIn("roc_auc_floor: 이 시점 값 결손", grouped["message"])
        self.assertIn("roc_auc_drop: 기준 시점 기준일 오류", grouped["message"])
        # 규칙 평가 목록의 규칙별 사유와 경보의 rule_reasons 가 같다(한 벌의 규칙 구현)
        checks = {(c["rule"], c["time"]): c for c in performance_rule_checks(trend, {"roc_auc_floor": 0.78})}
        for r in grouped["rule_reasons"]:
            self.assertEqual((r["cause"], r["reason"]), (checks[(r["rule"], "t2")]["cause"], checks[(r["rule"], "t2")]["reason"]))
        # 사유가 하나뿐인 경보는 전과 같다 — cause 는 그 사유, 문장에 규칙 이름을 붙이지 않는다
        single = found[("t2", "pr_auc")]
        self.assertEqual((single["cause"], single["rules"]), ("invalid_time", ["pr_auc_drop"]))
        self.assertEqual(single["message"], "t2 pr_auc 비교 불가 — 기준 시점 기준일 오류 — ISO 8601 시각이 아니다(NaT)")
        self.assertEqual(len(single["rule_reasons"]), 1)
        # 잘못된 발화 · 정상 판정은 없다
        self.assertFalse(any(a["type"] in ("performance", "performance_floor") for a in alerts(None, trend, {"roc_auc_floor": 0.78})))

    def test_same_cause_different_wording_lists_rules_but_keeps_cause(self):
        # 같은 missing_metric 이라도 문장이 다르면(「이 시점 값 결손」 · 「두 시점 값 결손」) 규칙마다 적고 cause 는 그대로다
        trend = pd.DataFrame({"roc_auc": [None, None], "pr_auc": [0.85, 0.85], "brier": [0.15, 0.15]}, index=["t1", "t2"])
        grouped = [a for a in alerts(None, trend, {"roc_auc_floor": 0.78})
                   if a["type"] == "performance_not_evaluable" and a["time"] == "t2"][0]
        self.assertEqual(grouped["cause"], "missing_metric")
        self.assertIn("roc_auc_floor: 이 시점 값 결손", grouped["message"])
        self.assertIn("roc_auc_drop: 두 시점 값 결손", grouped["message"])

    def test_trend_without_the_column_is_unchanged(self):
        # 기존 호출자(performance_trend 의 출력)에는 time_problem 칸이 없다 — 동작이 그대로다.
        y = np.array([0, 0, 1, 1] * 50)
        trend = performance_trend({"t1": (y, np.where(y == 1, 0.8, 0.2).astype(float)),
                                   "t2": (y, np.array([0.6, 0.4, 0.4, 0.6] * 50))}, threshold=0.5)
        checks = performance_rule_checks(trend)
        self.assertEqual({c["status"] for c in checks}, {"evaluated"})
        self.assertTrue(all(c["cause"] is None for c in checks))


if __name__ == "__main__":
    unittest.main()
