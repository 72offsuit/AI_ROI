"""12개월 CLV 예측 대 실제 매출의 대조 — `src/decision/clv_actual.py` (SRS CLV-004).

모델도 이벤트도 쓰지 않는다 — 고객별 예측과 실제 두 열만으로 집계가 맞는지, 없는 값을 0 으로 채우지 않는지 본다.
"""

import ast
import importlib.util
import unittest
from pathlib import Path

HAS_DEPS = all(importlib.util.find_spec(name) is not None for name in ("pandas", "numpy", "scipy"))
REPO = Path(__file__).resolve().parents[1]

if HAS_DEPS:
    import numpy as np
    import pandas as pd

    from src.decision.clv_actual import MIN_PER_BIN, lifetime_vs_actual


@unittest.skipUnless(HAS_DEPS, "pandas · numpy · scipy 가 없다")
class LifetimeVsActualTest(unittest.TestCase):
    def frame(self, n=200):
        ids = [f"c{i:04d}" for i in range(n)]
        actual = pd.Series(np.arange(n, dtype=float) * 1000, index=ids)       # 0, 1000, 2000 …
        return ids, actual

    def test_a_prediction_in_the_same_order_scores_a_perfect_rank_and_hit(self):
        ids, actual = self.frame()
        out = lifetime_vs_actual(actual * 0.9, actual, high_value_share=0.2)
        self.assertEqual((out["status"], out["n_population"], out["n_compared"]), ("ok", 200, 200))
        self.assertAlmostEqual(out["spearman"], 1.0)
        self.assertEqual(out["high_value"]["n"], 40)
        self.assertEqual(out["high_value"]["hit"], 1.0)
        self.assertAlmostEqual(out["total_ratio_predicted_over_actual"], 0.9)
        self.assertAlmostEqual(out["mean_error"], -0.1 * actual.mean())
        self.assertAlmostEqual(out["mae"], 0.1 * actual.mean())
        # 예측 상위 20% 의 실제 매출이 전체에서 차지하는 몫 — 손으로 센 값과 같다
        self.assertAlmostEqual(out["high_value"]["actual_revenue_share"], actual.iloc[-40:].sum() / actual.sum())
        self.assertGreater(out["high_value"]["actual_mean"], out["high_value"]["rest_actual_mean"])
        bins = out["bins"]
        self.assertEqual([b["bin"] for b in bins], list(range(1, 11)))
        self.assertEqual(sum(b["n"] for b in bins), 200)
        self.assertEqual([b["actual_mean"] for b in bins], sorted(b["actual_mean"] for b in bins), "묶음이 예측 순서가 아니다")

    def test_a_reversed_prediction_is_reported_as_it_is(self):
        ids, actual = self.frame()
        out = lifetime_vs_actual(pd.Series(actual.to_numpy()[::-1], index=ids), actual, high_value_share=0.2)
        self.assertAlmostEqual(out["spearman"], -1.0)
        self.assertEqual(out["high_value"]["hit"], 0.0)

    def test_customers_without_a_prediction_or_an_actual_are_left_out_and_counted_not_zero_filled(self):
        ids, actual = self.frame()
        pred = actual.copy()
        pred.iloc[:30] = np.nan                    # 구매 이력이 없어 모형이 예측하지 않은 고객
        actual.iloc[190:] = np.nan                 # 실제 매출을 모르는 고객(금액 결손)
        out = lifetime_vs_actual(pred, actual, high_value_share=0.2)
        self.assertEqual((out["n_no_prediction"], out["n_actual_missing"], out["n_compared"]), (30, 10, 160))
        self.assertEqual(out["no_prediction"]["n_with_actual"], 30)
        self.assertAlmostEqual(out["no_prediction"]["actual_mean"], float(np.arange(30).mean() * 1000))
        # 빠진 고객이 0 으로 들어갔다면 평균이 달라진다
        self.assertAlmostEqual(out["actual"]["mean"], float(np.arange(30, 190).mean() * 1000))
        self.assertAlmostEqual(out["predicted"]["mean"], out["actual"]["mean"])

    def test_predictions_for_customers_outside_the_population_are_ignored(self):
        ids, actual = self.frame(120)
        pred = pd.concat([actual, pd.Series([9e9], index=["someone-else"])])
        self.assertEqual(lifetime_vs_actual(pred, actual, high_value_share=0.2)["n_population"], 120)

    def test_nothing_to_compare_is_not_run_with_a_reason(self):
        ids, actual = self.frame(20)
        out = lifetime_vs_actual(pd.Series(np.nan, index=ids), actual, high_value_share=0.2)
        self.assertEqual(out["status"], "not_run")
        self.assertTrue(out["reason"])
        self.assertNotIn("spearman", out)

    def test_too_few_customers_get_no_bins_and_say_why(self):
        ids, actual = self.frame(10 * MIN_PER_BIN - 1)
        out = lifetime_vs_actual(actual, actual, high_value_share=0.2)
        self.assertIsNone(out["bins"])
        self.assertIn("미만", out["bins_reason"])

    def test_a_constant_prediction_has_no_rank_score(self):
        ids, actual = self.frame(150)
        self.assertIsNone(lifetime_vs_actual(pd.Series(5.0, index=ids), actual, high_value_share=0.2)["spearman"])

    def test_the_high_value_share_must_be_a_share(self):
        ids, actual = self.frame(50)
        for bad in (0, 1, -0.1, 1.5):
            with self.subTest(share=bad), self.assertRaises(ValueError):
                lifetime_vs_actual(actual, actual, high_value_share=bad)


class SealedPathsDoNotCallItTest(unittest.TestCase):
    """봉인 경로(학습 · 평가 실행 · 전략 · 실험실 엔진)는 이 대조 모듈을 부르지 않는다 — 소스의 import 를 읽어 확인한다."""

    SEALED = ("src/orchestration/run_sprint.py", "src/orchestration/lab.py", "src/orchestration/lab_auto.py",
              "src/decision/strategies.py", "src/decision/clv.py", "src/decision/clv_lifetime.py",
              "src/decision/optimize.py", "src/decision/model_store.py")

    def imported(self, relative: str) -> set[str]:
        tree = ast.parse((REPO / relative).read_text(encoding="utf-8"))
        names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.add(node.module)
                names.update(f"{node.module}.{alias.name}" for alias in node.names)
        return names

    def test_no_sealed_module_imports_the_check(self):
        for relative in self.SEALED:
            with self.subTest(module=relative):
                hit = {n for n in self.imported(relative) if "clv_actual" in n or "lab_clv_check" in n}
                self.assertEqual(hit, set())

    def test_the_check_itself_stays_inside_the_decision_layer(self):
        names = self.imported("src/decision/clv_actual.py")
        self.assertFalse({n for n in names if n.startswith(("src.simulator", "src.diagnostics", "src.orchestration"))})


if __name__ == "__main__":
    unittest.main()
