"""모니터링 보고서(#222 · MON-001~004) — 합성 기록으로 PSI 검산 · 경보 발화 · 깨진 기록 거부를 확인한다.

실제 실행 결과 폴더는 쓰지 않는다. 기준 · 임계는 docs/decisions/DR-222-monitoring-report.md.
"""

from __future__ import annotations

import io
import json
import math
import tempfile
import unittest
from contextlib import redirect_stdout
from importlib.util import find_spec
from pathlib import Path

DEPS = all(find_spec(m) for m in ("numpy", "pandas"))
STORE_DEPS = DEPS and find_spec("pyarrow") is not None
REASON = "BLOCKED: numpy/pandas 미설치"
STORE_REASON = "BLOCKED: numpy/pandas/pyarrow 미설치"

if DEPS:
    import numpy as np
    import pandas as pd

    from src.decision import monitoring_report as mr
    from src.decision.monitoring import DEFAULT_THRESHOLDS, LEVEL_ALERT, LEVEL_NA, LEVEL_STABLE, alerts

RUN_ID = "SP-TEST-0001"
TIMES = {"t_prior": "2025-09-28T00:00:00+09:00", "t1": "2025-11-09T00:00:00+09:00",
         "t2": "2025-12-21T00:00:00+09:00"}
#: (tp, fp, fn, tn)
CM1 = (60, 20, 15, 105)
CM2 = (55, 25, 20, 100)


def _block(n_key, auc, cm, *, pr_auc=0.85, brier=0.15, threshold=0.35):
    tp, fp, fn, tn = cm
    return {n_key: tp + fp + fn + tn, "roc_auc": auc, "pr_auc": pr_auc, "brier": brier,
            "report": {"n": tp + fp + fn + tn, "positives": tp + fn, "threshold": threshold,
                       "confusion_matrix": {"tp": tp, "fp": fp, "fn": fn, "tn": tn}}}


def _churn_eval(auc1=0.86, auc2=0.845, *, run_id=RUN_ID, n_eligible=2000):
    return {
        "run_id": run_id, "best_proposed": "hist_gb", "selection_basis": "temporal_validation",
        "prior_origin": {"index_time": TIMES["t_prior"], "eligibility": {"n_eligible": n_eligible}},
        "models": [{"name": "rule_recency", "temporal_validation": _block("n_valid", 0.80, CM1)},
                   {"name": "hist_gb", "temporal_validation": _block("n_valid", auc1, CM1)}],
        "temporal_holdout": {"name": "hist_gb", "population": "합성 t2 모집단", **_block("n_test", auc2, CM2)},
        "stages": {"churn": {"status": "ok"}, "churn_temporal_holdout": {"status": "ok", "reason": None}},
    }


def _run_meta(run_id=RUN_ID):
    return {"run_id": run_id, "timeline": {"t1": TIMES["t1"], "t2": TIMES["t2"]}}


def _tables(seed=7, n=2000, extra=500):
    """기준일 세 개의 Feature · 명부. 명부(Eligible)는 앞 n 명이고 뒤 extra 명은 명부 밖이다."""
    rng = np.random.default_rng(seed)
    ids = pd.Index([f"C{i:05d}" for i in range(n + extra)], name="customer_id")
    tables = {}
    for k, origin in enumerate(("t_prior", "t1", "t2")):
        frame = pd.DataFrame({
            "stable": rng.normal(0, 1, n + extra),
            # t2 에서만 1σ 이동 — t1 → t2 기간의 경보 대상
            "shifted": rng.normal(1.0 if origin == "t2" else 0.0, 1, n + extra),
            # 기준일마다 정의상 커지는 값
            "cumulative": np.arange(n + extra, dtype=float) % 50 + 30.0 * k,
            "recency": rng.exponential(20, n + extra),
        }, index=ids)
        frame["days_since_last_purchase"] = frame["recency"]  # 별칭 열 — 드리프트 대상이 아니다
        # 명부 밖 고객은 크게 다른 값 — 모집단 제한이 깨지면 stable 이 경보가 된다
        frame.loc[ids[n:], "stable"] = 50.0 + 10.0 * k
        tables[f"features_{origin}"] = frame
        tables[f"observed_tiers_{origin}"] = pd.DataFrame({"value_tier": "V1_LOW"}, index=ids[:n])
    return tables


@unittest.skipUnless(DEPS, REASON)
class PerformanceRows(unittest.TestCase):
    def test_reads_recorded_values_and_derives_precision_recall(self):
        rows = mr.performance_rows(_churn_eval(), _run_meta())
        self.assertEqual([r["label"] for r in rows], ["t1", "t2"])
        t1, t2 = rows
        self.assertEqual((t1["time"], t1["train_index_time"]), (TIMES["t1"], TIMES["t_prior"]))
        self.assertEqual((t2["time"], t2["train_index_time"]), (TIMES["t2"], TIMES["t1"]))
        self.assertEqual((t1["roc_auc"], t2["roc_auc"]), (0.86, 0.845))  # 고른 모델(hist_gb)의 기록값 그대로
        self.assertEqual((t1["n"], t1["n_pos"]), (200, 75))
        self.assertAlmostEqual(t1["precision"], 60 / 80)
        self.assertAlmostEqual(t1["recall"], 60 / 75)
        self.assertAlmostEqual(t2["precision"], 55 / 80)
        self.assertAlmostEqual(t2["recall"], 55 / 75)
        self.assertEqual(t2["population"], "합성 t2 모집단")

    def test_non_finite_or_non_numeric_record_stops(self):
        for bad in (float("nan"), float("inf"), "0.86", True):
            with self.subTest(bad=bad), self.assertRaises(SystemExit) as caught:
                mr.performance_rows(_churn_eval(auc2=bad), _run_meta())
            self.assertIn("temporal_holdout.roc_auc", str(caught.exception))

    def test_confusion_matrix_must_match_recorded_counts(self):
        body = _churn_eval()
        body["temporal_holdout"]["n_test"] += 1
        with self.assertRaises(SystemExit) as caught:
            mr.performance_rows(body, _run_meta())
        self.assertIn("혼동행렬 합", str(caught.exception))
        body = _churn_eval()
        body["temporal_holdout"]["report"]["positives"] += 3
        with self.assertRaises(SystemExit):
            mr.performance_rows(body, _run_meta())

    def test_holdout_model_must_be_the_chosen_model(self):
        body = _churn_eval()
        body["temporal_holdout"]["name"] = "xgboost"
        with self.assertRaises(SystemExit):
            mr.performance_rows(body, _run_meta())

    def test_no_predicted_positive_leaves_precision_undefined(self):
        body = _churn_eval()
        body["temporal_holdout"].update(_block("n_test", 0.845, (0, 0, 75, 125)))
        row = mr.performance_rows(body, _run_meta())[1]
        self.assertIsNone(row["precision"])  # 0 으로 채우지 않는다
        self.assertEqual(row["recall"], 0.0)

    def test_missing_holdout_is_not_run_not_empty_success(self):
        body = _churn_eval()
        body["temporal_holdout"] = None
        body["stages"]["churn_temporal_holdout"] = {"status": "failed", "reason": "S0 분기 없음"}
        row = mr.performance_rows(body, _run_meta())[1]
        self.assertEqual(row["status"], "not_run")
        self.assertIn("S0 분기 없음", row["reason"])
        self.assertIsNone(row["roc_auc"])


@unittest.skipUnless(DEPS, REASON)
class AlertRules(unittest.TestCase):
    def _report(self, **kwargs):
        return mr.build_report(_churn_eval(**kwargs), _run_meta(), _tables(), table_times=TIMES,
                               generated_at="2026-12-05T00:00:00+09:00")

    def test_recorded_small_drop_raises_no_performance_alert(self):
        report = self._report(auc1=0.861, auc2=0.844)
        self.assertEqual([a for a in report["alerts"] if a["type"].startswith("performance")], [])

    def test_performance_drop_fires_alert(self):
        report = self._report(auc1=0.86, auc2=0.80)
        fired = [a for a in report["alerts"] if a["type"] == "performance" and a["metric"] == "roc_auc"]
        self.assertEqual(len(fired), 1)
        self.assertEqual(fired[0]["severity"], LEVEL_ALERT)
        self.assertAlmostEqual(fired[0]["change"], -0.06)
        self.assertEqual(fired[0]["threshold"], DEFAULT_THRESHOLDS["roc_auc_drop"])
        self.assertIn("t2", fired[0]["time"])

    def test_drop_just_under_threshold_does_not_fire(self):
        report = self._report(auc1=0.86, auc2=0.8101)
        self.assertEqual([a for a in report["alerts"] if a["type"] == "performance"], [])

    def test_floor_fires_at_any_time_point_including_the_first(self):
        report = self._report(auc1=0.77, auc2=0.775)
        floor = [a for a in report["alerts"] if a["type"] == "performance_floor"]
        self.assertEqual(len(floor), 2)
        self.assertTrue(all(a["threshold"] == mr.ROC_AUC_FLOOR == 0.78 for a in floor))
        self.assertEqual([a for a in self._report(auc1=0.78, auc2=0.78)["alerts"]
                          if a["type"] == "performance_floor"], [])

    def test_default_thresholds_have_no_floor(self):
        trend = pd.DataFrame({"roc_auc": [0.5, 0.5], "pr_auc": [0.5, 0.5], "brier": [0.2, 0.2]}, index=["a", "b"])
        self.assertEqual(alerts(None, trend), [])  # 기존 호출자의 동작은 그대로다

    def test_single_time_point_is_flagged_not_silent(self):
        body = _churn_eval()
        body["temporal_holdout"] = None
        report = mr.build_report(body, _run_meta(), _tables(), table_times=TIMES)
        kinds = [a["type"] for a in report["alerts"]]
        self.assertIn("performance_trend_insufficient", kinds)
        self.assertIn("performance_not_evaluable", kinds)
        self.assertEqual(report["performance_over_time_status"]["status"], "partial")
        self.assertEqual(report["performance_over_time_status"]["n_points"], 1)
        self.assertEqual(report["status"], "partial")


@unittest.skipUnless(DEPS, REASON)
class DriftRules(unittest.TestCase):
    def setUp(self):
        self.report = mr.build_report(_churn_eval(), _run_meta(), _tables(), table_times=TIMES)

    def test_mon004_minimum_structure(self):
        for key in ("generated_at", "drift_method", "features", "threshold_exceeded", "performance_over_time", "alerts"):
            self.assertIn(key, self.report)
        self.assertEqual(self.report["drift_method"], "PSI")
        self.assertEqual(self.report["status"], "ok")
        self.assertEqual(self.report["decision"], "docs/decisions/DR-222-monitoring-report.md")
        json.dumps(mr._jsonable(self.report), allow_nan=False)  # 유한하지 않은 값이 없다

    def test_top_level_is_the_latest_period(self):
        self.assertEqual(self.report["drift_period"], "t1 → t2")
        self.assertEqual((self.report["reference_time"], self.report["current_time"]), (TIMES["t1"], TIMES["t2"]))
        self.assertEqual([p["period"] for p in self.report["drift_periods"]], ["t_prior → t1", "t1 → t2"])
        self.assertEqual(self.report["features"], self.report["drift_periods"][1]["features"])

    def test_shift_only_alerts_in_the_period_where_it_happened(self):
        first, second = self.report["drift_periods"]
        self.assertEqual(first["features"]["shifted"]["level"], LEVEL_STABLE)
        self.assertEqual(second["features"]["shifted"]["level"], LEVEL_ALERT)
        self.assertIn("shifted", self.report["threshold_exceeded"])
        fired = [a for a in self.report["alerts"] if a["type"] == "drift" and a["feature"] == "shifted"]
        self.assertEqual([(a["period"], a["severity"], a["scope"]) for a in fired], [("t1 → t2", LEVEL_ALERT, "monitoring")])

    def test_cumulative_feature_drifts_in_both_periods(self):
        for period in self.report["drift_periods"]:
            self.assertIn("cumulative", period["threshold_exceeded"])

    def test_population_is_the_roster_not_every_customer(self):
        # 명부 밖 500명의 stable 값은 기준일마다 크게 다르다 — 섞였다면 경보다.
        for period in self.report["drift_periods"]:
            self.assertEqual((period["n_reference"], period["n_current"]), (2000, 2000))
            self.assertEqual(period["features"]["stable"]["level"], LEVEL_STABLE)
        check = self.report["population_check"]
        self.assertEqual(check["t1"], {"index_time": TIMES["t1"], "n_feature_rows": 2500, "n_roster": 2000,
                                       "n_roster_in_features": 2000})
        self.assertIs(check["t_prior"]["matches_churn_eval"], True)

    def test_population_mismatch_with_recorded_eligible_is_visible(self):
        report = mr.build_report(_churn_eval(n_eligible=1999), _run_meta(), _tables(), table_times=TIMES)
        self.assertIs(report["population_check"]["t_prior"]["matches_churn_eval"], False)

    def test_alias_column_is_not_a_drift_feature(self):
        self.assertNotIn("days_since_last_purchase", self.report["features"])
        self.assertIn("recency", self.report["features"])

    def test_known_psi_value(self):
        # 기준 0/1 반반 → 현재 0 이 80%: (0.8−0.5)·ln(0.8/0.5) + (0.2−0.5)·ln(0.2/0.5). 빈 구간은 양쪽 같은 바닥값이라 0.
        ids = pd.Index([f"K{i:03d}" for i in range(100)], name="customer_id")
        roster = pd.DataFrame({"value_tier": "V1_LOW"}, index=ids)
        ref = pd.DataFrame({"x": [0.0] * 50 + [1.0] * 50}, index=ids)
        cur = pd.DataFrame({"x": [0.0] * 80 + [1.0] * 20}, index=ids)
        period = mr.drift_period(ref, cur, roster.index, roster.index, name="p", reference_time=None,
                                 current_time=None, thresholds=DEFAULT_THRESHOLDS)
        expected = 0.3 * math.log(0.8 / 0.5) + (-0.3) * math.log(0.2 / 0.5)
        self.assertAlmostEqual(period["features"]["x"]["psi"], expected, places=9)
        self.assertEqual(period["features"]["x"]["level"], LEVEL_ALERT)
        self.assertEqual((period["max_psi_feature"], period["threshold_exceeded"]), ("x", ["x"]))

    def test_empty_bins_and_out_of_range_values_stay_finite(self):
        ids = pd.Index([f"E{i:03d}" for i in range(200)], name="customer_id")
        ref = pd.DataFrame({"gone": np.linspace(0, 1, 200), "missing_more": np.linspace(0, 1, 200),
                            "all_missing": np.nan}, index=ids)
        cur = pd.DataFrame({"gone": np.linspace(5, 6, 200),  # 기준 범위 밖 — 기준 구간은 전부 빈다
                            "missing_more": [np.nan] * 100 + list(np.linspace(0, 1, 100)),
                            "all_missing": np.nan}, index=ids)
        period = mr.drift_period(ref, cur, ids, ids, name="p", reference_time=None, current_time=None,
                                 thresholds=DEFAULT_THRESHOLDS)
        for name in ("gone", "missing_more", "all_missing"):
            self.assertTrue(math.isfinite(period["features"][name]["psi"]), name)
        self.assertEqual(period["features"]["gone"]["level"], LEVEL_ALERT)
        self.assertEqual(period["features"]["missing_more"]["level"], LEVEL_ALERT)  # 결손률 변화도 드리프트다
        self.assertEqual(period["features"]["all_missing"]["psi"], 0.0)

    def test_missing_roster_is_not_run_not_whole_population(self):
        tables = _tables()
        tables["observed_tiers_t2"] = None
        report = mr.build_report(_churn_eval(), _run_meta(), tables, table_times=TIMES)
        latest = report["drift_periods"][1]
        self.assertEqual(latest["status"], "not_run")
        self.assertIn("현재 명부", latest["reason"])
        self.assertEqual((report["features"], report["threshold_exceeded"]), ({}, []))
        self.assertEqual(report["status"], "partial")
        self.assertEqual(report["drift_periods"][0]["status"], "ok")

    def test_empty_population_is_not_run(self):
        tables = _tables()
        tables["observed_tiers_t2"] = pd.DataFrame({"value_tier": []}, index=pd.Index([], name="customer_id"))
        latest = mr.build_report(_churn_eval(), _run_meta(), tables, table_times=TIMES)["drift_periods"][1]
        self.assertEqual((latest["status"], latest["n_current"]), ("not_run", 0))


@unittest.skipUnless(DEPS, REASON)
class CrossWorldObservation(unittest.TestCase):
    def _observe(self, shift=2.0):
        other = _tables(seed=11)
        frame = other["features_t2"].copy()
        frame["stable"] = frame["stable"] + shift
        return {"run_id": "SP-OTHER", "index_time": TIMES["t2"], "features_t2": frame,
                "roster_t2": other["observed_tiers_t2"].index, "reason": None}

    def test_observation_is_kept_out_of_top_level_alerts(self):
        base = mr.build_report(_churn_eval(), _run_meta(), _tables(), table_times=TIMES)
        report = mr.build_report(_churn_eval(), _run_meta(), _tables(), table_times=TIMES, observe=self._observe())
        self.assertNotIn("observations", base)
        block = report["observations"]["cross_world"]
        self.assertIs(block["observation_only"], True)
        self.assertEqual(len(block["comparisons"]), 2)
        for comparison in block["comparisons"]:
            self.assertEqual(comparison["scope"], "observation")
            self.assertIn("stable", comparison["threshold_exceeded"])
            self.assertTrue(all(a["scope"] == "observation" for a in comparison["alerts"]))
        # 다른 세계에서 stable 이 크게 움직여도 최상위 경보 · 임계 초과 목록은 그대로다.
        self.assertEqual([a["feature"] for a in report["alerts"] if a["type"] == "drift"],
                         [a["feature"] for a in base["alerts"] if a["type"] == "drift"])
        self.assertTrue(all(a["scope"] == "monitoring" for a in report["alerts"] if a["type"] == "drift"))
        self.assertEqual(report["threshold_exceeded"], base["threshold_exceeded"])
        self.assertNotIn("stable", report["threshold_exceeded"])

    def test_unusable_observation_is_not_run(self):
        observe = {**self._observe(), "reason": "Feature 버전이 다르다"}
        block = mr.build_report(_churn_eval(), _run_meta(), _tables(), table_times=TIMES,
                                observe=observe)["observations"]["cross_world"]
        self.assertEqual([c["status"] for c in block["comparisons"]], ["not_run", "not_run"])


def _observed_churn_eval(**fitted):
    """다른 세계 실행이 남긴 기록 — 이 실행(RUN_ID)에서 학습한 모델을 불러와 평가한 값."""
    return {
        "run_id": "SP-OTHER", "trained_run": RUN_ID, "generated_at": "2026-12-03T16:08:53.079+09:00",
        "population": "탐색 RCT T0 군", "label": "churn (t1, 42일)", "best_proposed": "hist_gb",
        "fitted_evaluation": {"status": "ok", "name": "hist_gb", "scheme": "fitted_model_evaluation",
                              "model_source": "loaded (재학습 없음)", "n": 1200, "pos_rate": 0.57,
                              "roc_auc": 0.60, "pr_auc": 0.61, "brier": 0.30, "f1": 0.7,
                              "threshold": 0.35, "lift_at_10": 1.6, **fitted},
    }


@unittest.skipUnless(DEPS, REASON)
class RecordedPerformanceObservation(unittest.TestCase):
    def _block(self, observed=None, **kwargs):
        return mr.recorded_performance_observation(observed or _observed_churn_eval(), run_id=RUN_ID, model="hist_gb",
                                                   **kwargs)

    def test_recorded_values_are_carried_as_is(self):
        block = self._block(folder_name="SP-OTHER")
        self.assertEqual((block["status"], block["observation_only"]), ("ok", True))
        self.assertEqual({k: block[k] for k in ("name", "scheme", "model_source", "n", "pos_rate", "roc_auc", "pr_auc",
                                                 "brier", "f1")},
                         {"name": "hist_gb", "scheme": "fitted_model_evaluation", "model_source": "loaded (재학습 없음)",
                          "n": 1200, "pos_rate": 0.57, "roc_auc": 0.60, "pr_auc": 0.61, "brier": 0.30, "f1": 0.7})
        self.assertEqual((block["observed_run_id"], block["trained_run"]), ("SP-OTHER", RUN_ID))
        self.assertEqual(block["recorded_at"], "2026-12-03T16:08:53.079+09:00")
        self.assertEqual(block["source"], "churn_eval.fitted_evaluation")
        self.assertIn("재평가 아님", block["use"])
        self.assertNotIn("threshold", block)  # 정한 칸만 옮긴다
        self.assertNotIn("lift_at_10", block)

    def test_bad_status_is_withheld_with_reason(self):
        for fitted in ({"status": "failed", "reason": "모델을 불러오지 못했다"}, {"status": None}):
            with self.subTest(fitted=fitted):
                block = self._block(_observed_churn_eval(**fitted))
                self.assertEqual(block["status"], "not_run")
                self.assertIn("status", block["reason"])
                self.assertNotIn("roc_auc", block)
        missing = _observed_churn_eval()
        missing["fitted_evaluation"] = None
        self.assertEqual(self._block(missing)["status"], "not_run")

    def test_non_finite_or_non_numeric_value_is_withheld(self):
        for key, bad in (("roc_auc", float("nan")), ("pr_auc", float("inf")), ("brier", "0.15"), ("f1", True),
                         ("pos_rate", None), ("n", 12.5), ("n", 0)):
            with self.subTest(key=key, bad=bad):
                block = self._block(_observed_churn_eval(**{key: bad}))
                self.assertEqual(block["status"], "not_run")
                self.assertIn(key, block["reason"])
                for name in ("n", "roc_auc", "pr_auc", "brier", "f1", "pos_rate"):
                    self.assertNotIn(name, block)  # 일부만 싣지 않는다
                json.dumps(mr._jsonable(block), allow_nan=False)

    def test_record_of_another_model_or_training_run_is_withheld(self):
        other_run = _observed_churn_eval()
        other_run["trained_run"] = "SP-SOMETHING-ELSE"
        self.assertIn("학습 실행", self._block(other_run)["reason"])
        self.assertIn("고른 모델", self._block(_observed_churn_eval(name="xgboost"))["reason"])
        self.assertIn("폴더 이름", self._block(folder_name="SP-RENAMED")["reason"])

    def test_observation_never_touches_trend_or_alerts(self):
        base = mr.build_report(_churn_eval(), _run_meta(), _tables(), table_times=TIMES,
                               generated_at="2026-12-05T00:00:00+09:00")
        # 기록된 값이 하한(0.78)보다 훨씬 낮고 Brier 도 나쁘다 — 그래도 경보 규칙 대상이 아니다.
        report = mr.build_report(_churn_eval(), _run_meta(), _tables(), table_times=TIMES,
                                 generated_at="2026-12-05T00:00:00+09:00", observed_performance=self._block())
        self.assertNotIn("observations", base)
        self.assertEqual(report["observations"]["cross_world_recorded_performance"]["roc_auc"], 0.60)
        self.assertNotIn("cross_world", report["observations"])
        for key in ("alerts", "performance_over_time", "performance_over_time_status", "threshold_exceeded",
                    "features", "status", "thresholds"):
            self.assertEqual(report[key], base[key], key)
        self.assertEqual(len(report["performance_over_time"]), 2)

    def test_both_observations_live_side_by_side(self):
        other = _tables(seed=11)
        observe = {"run_id": "SP-OTHER", "index_time": TIMES["t2"], "features_t2": other["features_t2"],
                   "roster_t2": other["observed_tiers_t2"].index, "reason": None}
        report = mr.build_report(_churn_eval(), _run_meta(), _tables(), table_times=TIMES, observe=observe,
                                 observed_performance=self._block())
        self.assertEqual(set(report["observations"]), {"cross_world", "cross_world_recorded_performance"})


@unittest.skipUnless(STORE_DEPS, STORE_REASON)
class EndToEnd(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.results = self.root / "results" / RUN_ID
        self.store = self.root / "processed" / RUN_ID
        self.out = self.root / "out" / "monitoring_report.json"
        self._write_run(self.results, self.store)

    def tearDown(self):
        self._tmp.cleanup()

    def _write_run(self, results, store, *, run_id=RUN_ID, seed=7, times=TIMES, versions=None):
        from src.decision.feature_store import write_table

        results.mkdir(parents=True)
        (results / "churn_eval.json").write_text(json.dumps(_churn_eval(run_id=run_id)), encoding="utf-8")
        (results / "run_meta.json").write_text(json.dumps(_run_meta(run_id)), encoding="utf-8")
        for name, frame in _tables(seed=seed).items():
            origin = name.split("_", 1)[1] if name.startswith("features_") else name[len("observed_tiers_"):]
            feature = name.startswith("features_")
            version = (versions or {}).get(origin, "features-test") if feature else None
            write_table(store, name, frame, feature_version=version, cutoff_time=times[origin],
                        kind="feature" if feature else "tier")
        # 라벨 표가 있어도 읽지 않는다 — 읽으면 지문이 틀려 멈춘다.
        (store / "labels_t1.parquet").write_bytes(b"not a parquet file")

    def _main(self, *extra):
        with redirect_stdout(io.StringIO()) as out:
            code = mr.main(["--results", str(self.results), "--feature-store", str(self.store),
                            "--out", str(self.out), *extra])
        return code, out.getvalue()

    def test_cli_writes_report_from_records(self):
        code, printed = self._main()
        self.assertEqual(code, 0)
        self.assertIn("monitoring_report:", printed)
        body = json.loads(self.out.read_text(encoding="utf-8"))
        self.assertEqual((body["run_id"], body["status"], body["drift_method"]), (RUN_ID, "ok", "PSI"))
        self.assertEqual(len(body["performance_over_time"]), 2)
        self.assertIn("shifted", body["threshold_exceeded"])
        self.assertEqual(body["inputs"]["labels_read"], False)
        self.assertEqual(len(body["inputs"]["churn_eval_sha256"]), 64)
        self.assertEqual(set(body["inputs"]["tables"]), {f"{k}_{o}" for o in TIMES for k in ("features", "observed_tiers")})
        self.assertEqual(sorted(p.name for p in self.out.parent.iterdir()), ["monitoring_report.json"])  # 임시 파일 없음
        self.assertEqual(self._main()[0], 0)  # 같은 자리에 다시 써도 된다

    def test_records_of_different_runs_are_not_mixed(self):
        other_results, other_store = self.root / "results" / "SP-OTHER", self.root / "processed" / "SP-OTHER"
        self._write_run(other_results, other_store, run_id="SP-OTHER")
        with self.assertRaises(SystemExit) as caught:
            mr.run(self.results, other_store, self.out)
        self.assertIn("서로 다른 실행", str(caught.exception))
        self.assertFalse(self.out.exists())

    def test_index_time_must_match_the_run_record(self):
        meta = _run_meta()
        meta["timeline"]["t2"] = "2025-12-22T00:00:00+09:00"
        (self.results / "run_meta.json").write_text(json.dumps(meta), encoding="utf-8")
        with self.assertRaises(SystemExit) as caught:
            mr.run(self.results, self.store, self.out)
        self.assertIn("features_t2", str(caught.exception))
        self.assertFalse(self.out.exists())

    def test_tampered_feature_file_stops(self):
        path = self.store / "features_t1.parquet"
        path.write_bytes(path.read_bytes() + b"x")
        with self.assertRaises(SystemExit):
            mr.run(self.results, self.store, self.out)
        self.assertFalse(self.out.exists())

    def test_different_feature_versions_are_not_compared(self):
        results, store = self.root / "results" / "SP-VER", self.root / "processed" / "SP-VER"
        self._write_run(results, store, run_id="SP-VER", versions={"t2": "features-other"})
        with self.assertRaises(SystemExit) as caught:
            mr.run(results, store, self.out)
        self.assertIn("Feature 버전", str(caught.exception))

    def test_out_must_be_a_regular_json_file(self):
        self.out.mkdir(parents=True)
        with self.assertRaises(SystemExit):
            mr.run(self.results, self.store, self.out)
        self.assertEqual(list(self.out.iterdir()), [])
        with self.assertRaises(SystemExit):
            mr.run(self.results, self.store, self.root / "out2" / "report.txt")
        self.assertFalse((self.root / "out2").exists())

    def test_broken_record_writes_nothing(self):
        body = _churn_eval()
        body["temporal_holdout"]["roc_auc"] = "0.84"
        (self.results / "churn_eval.json").write_text(json.dumps(body), encoding="utf-8")
        with self.assertRaises(SystemExit):
            mr.run(self.results, self.store, self.out)
        self.assertFalse(self.out.exists())

    def test_observed_store_is_reported_as_observation(self):
        other_results, other_store = self.root / "results" / "SP-OTHER", self.root / "processed" / "SP-OTHER"
        self._write_run(other_results, other_store, run_id="SP-OTHER", seed=11)
        code, _ = self._main("--observe-feature-store", str(other_store))
        self.assertEqual(code, 0)
        body = json.loads(self.out.read_text(encoding="utf-8"))
        block = body["observations"]["cross_world"]
        self.assertEqual((block["observed_run_id"], block["observation_only"]), ("SP-OTHER", True))
        self.assertEqual([c["status"] for c in block["comparisons"]], ["ok", "ok"])
        self.assertEqual(set(body["inputs"]["observe_feature_store"]["tables"]), {"features_t2", "observed_tiers_t2"})

    def _observed_results(self, body=None):
        folder = self.root / "results" / "SP-OTHER"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "churn_eval.json"
        path.write_text(json.dumps(body or _observed_churn_eval()), encoding="utf-8")
        # 라벨 · 예측처럼 보이는 파일이 있어도 열지 않는다(JSON 이 아니라서 열면 멈춘다).
        (folder / "run_meta.json").write_text("not json", encoding="utf-8")
        (folder / "uplift_scores.csv").write_text("not read", encoding="utf-8")
        return folder, path

    def test_observed_results_are_carried_with_their_fingerprint(self):
        import hashlib

        folder, path = self._observed_results()
        base_code, _ = self._main()
        base = json.loads(self.out.read_text(encoding="utf-8"))
        code, _ = self._main("--observe-results", str(folder))
        self.assertEqual((base_code, code), (0, 0))
        body = json.loads(self.out.read_text(encoding="utf-8"))
        block = body["observations"]["cross_world_recorded_performance"]
        self.assertEqual((block["status"], block["observed_run_id"], block["trained_run"]), ("ok", "SP-OTHER", RUN_ID))
        self.assertEqual((block["roc_auc"], block["n"]), (0.60, 1200))
        recorded = body["inputs"]["observe_results"]
        self.assertEqual(recorded["churn_eval_sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual((recorded["read"], recorded["labels_read"], recorded["predictions_read"]),
                         (["churn_eval.json"], False, False))
        self.assertEqual(body["alerts"], base["alerts"])
        self.assertEqual(body["performance_over_time"], base["performance_over_time"])

    def test_unusable_observed_results_do_not_block_the_report(self):
        folder, _ = self._observed_results(_observed_churn_eval(status="failed", reason="모델 없음"))
        self.assertEqual(self._main("--observe-results", str(folder))[0], 0)
        block = json.loads(self.out.read_text(encoding="utf-8"))["observations"]["cross_world_recorded_performance"]
        self.assertEqual(block["status"], "not_run")
        self.assertNotIn("roc_auc", block)

    def test_missing_observed_churn_eval_stops(self):
        with self.assertRaises(SystemExit):
            mr.run(self.results, self.store, self.out, None, self.root / "results" / "SP-NOWHERE")
        self.assertFalse(self.out.exists())

    def test_observed_store_with_other_feature_version_is_not_run(self):
        other_results, other_store = self.root / "results" / "SP-OTHER", self.root / "processed" / "SP-OTHER"
        self._write_run(other_results, other_store, run_id="SP-OTHER",
                        versions={"t_prior": "features-other", "t1": "features-other", "t2": "features-other"})
        mr.run(self.results, self.store, self.out, other_store)
        block = json.loads(self.out.read_text(encoding="utf-8"))["observations"]["cross_world"]
        self.assertEqual([c["status"] for c in block["comparisons"]], ["not_run", "not_run"])
        self.assertIn("Feature 버전", block["comparisons"][0]["reason"])


if __name__ == "__main__":
    unittest.main()
