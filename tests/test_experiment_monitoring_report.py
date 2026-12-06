"""모니터링 보고서(#222 · MON-001~004) — 합성 기록으로 PSI 검산 · 경보 발화 · 깨진 기록 거부를 확인한다.

실제 실행 결과 폴더는 쓰지 않는다. 기준 · 임계는 docs/decisions/DR-222-monitoring-report.md.
"""

from __future__ import annotations

import io
import json
import math
import os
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
        self.assertIn("표본 수 기록이 서로 다르다", str(caught.exception))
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
        # 분모 0 은 「결손」이 아니라 「미정」이다 — 기록은 온전하므로 그 시점은 ok 다.
        self.assertEqual((row["undefined"], row["missing"], row["status"]), (["precision"], [], "ok"))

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
                                       "n_roster_in_features": 2000, "n_roster_missing_from_features": 0})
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
        period = mr.drift_period(ref, cur, roster.index, roster.index, name="p", reference_time=TIMES["t1"],
                                 current_time=TIMES["t2"], thresholds=DEFAULT_THRESHOLDS)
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
        period = mr.drift_period(ref, cur, ids, ids, name="p", reference_time=TIMES["t1"], current_time=TIMES["t2"],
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
        return {"run_id": "SP-OTHER", "index_time": TIMES["t2"], "roster_index_time": TIMES["t2"],
                "features_t2": frame, "roster_t2": other["observed_tiers_t2"].index, "reason": None}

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


@unittest.skipUnless(DEPS, REASON)
class ReviewRecordValidation(unittest.TestCase):
    """#361 리뷰 — 깨진 성능 기록은 값으로 옮기지 않고, 결손과 잘못된 값을 구분한다."""

    def _rows(self, edit, meta=None):
        body = _churn_eval()
        edit(body)
        return mr.performance_rows(body, meta or _run_meta())

    def test_out_of_range_values_stop(self):
        for key, bad in (("roc_auc", 1.2), ("roc_auc", -0.01), ("pr_auc", 1.0001), ("brier", -0.1), ("brier", 1.5)):
            with self.subTest(key=key, bad=bad), self.assertRaises(SystemExit) as caught:
                self._rows(lambda body: body["temporal_holdout"].update({key: bad}))
            self.assertIn(f"temporal_holdout.{key}", str(caught.exception))
            self.assertIn("범위", str(caught.exception))
        with self.assertRaises(SystemExit):
            self._rows(lambda body: body["temporal_holdout"]["report"].update(threshold=1.5))
        with self.assertRaises(SystemExit):
            self._rows(lambda body: body["models"][1]["temporal_validation"].update(roc_auc=1.2))

    def test_boundary_values_are_accepted(self):
        rows = self._rows(lambda body: body["temporal_holdout"].update(roc_auc=1.0, pr_auc=0.0, brier=0.0))
        self.assertEqual((rows[1]["roc_auc"], rows[1]["pr_auc"], rows[1]["brier"], rows[1]["status"]), (1.0, 0.0, 0.0, "ok"))

    def test_every_recorded_sample_count_must_agree(self):
        # 리뷰 반례: 바깥 n_test=200 · 혼동행렬 합 200 에 report.n=201.
        with self.assertRaises(SystemExit) as caught:
            self._rows(lambda body: body["temporal_holdout"]["report"].update(n=201))
        self.assertIn("표본 수 기록이 서로 다르다", str(caught.exception))
        self.assertIn("report.n", str(caught.exception))
        for bad in (0, -5, 12.5):
            with self.subTest(n=bad), self.assertRaises(SystemExit):
                self._rows(lambda body: body["temporal_holdout"].update(n_test=bad))

    def test_missing_metric_does_not_skip_the_other_checks(self):
        # 리뷰 반례: ROC-AUC 가 null 이면 같은 블록의 Brier=+∞ 검사를 건너뛰었다.
        for edit in (lambda b: b["temporal_holdout"].update(roc_auc=None, brier=float("inf")),
                     lambda b: b["temporal_holdout"].update(roc_auc=None, pr_auc="0.8"),
                     lambda b: (b["temporal_holdout"].update(roc_auc=None), b["temporal_holdout"]["report"].update(n=201))):
            with self.assertRaises(SystemExit):
                self._rows(edit)

    def test_impossible_counts_stop(self):
        zero = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
        for edit in (lambda b: b["temporal_holdout"]["report"].update(confusion_matrix=zero),
                     lambda b: b["temporal_holdout"]["report"].update(confusion_matrix=[60, 20, 15, 105]),
                     lambda b: b["temporal_holdout"]["report"]["confusion_matrix"].update(tp=-1),
                     lambda b: b["temporal_holdout"]["report"]["confusion_matrix"].update(fn=None),
                     lambda b: b["temporal_holdout"].update(report="없음"),
                     lambda b: b.update(temporal_holdout="없음")):
            with self.assertRaises(SystemExit):
                self._rows(edit)
        without_cm = {"n": 200, "positives": 201, "threshold": 0.35}
        with self.assertRaises(SystemExit) as caught:
            self._rows(lambda b: b["temporal_holdout"].update(report=without_cm))
        self.assertIn("양성 수", str(caught.exception))

    def test_missing_confusion_matrix_is_partial_not_ok(self):
        # 리뷰 반례: 두 AUC 가 있으면 Precision · Recall 이 둘 다 비어도 성능 상태가 ok 였다.
        def drop(body):
            del body["temporal_holdout"]["report"]["confusion_matrix"]
        row = self._rows(drop)[1]
        self.assertEqual((row["status"], row["missing"]), ("partial", ["precision", "recall"]))
        self.assertIn("혼동행렬", row["reason"])
        self.assertEqual((row["roc_auc"], row["n"], row["n_pos"]), (0.845, 200, 75))  # 있는 값은 그대로 싣는다
        body = _churn_eval()
        drop(body)
        report = mr.build_report(body, _run_meta(), _tables(), table_times=TIMES)
        self.assertEqual(report["performance_over_time_status"]["status"], "partial")
        self.assertEqual((report["performance_over_time_status"]["n_points"],
                          report["performance_over_time_status"]["n_complete"]), (2, 1))
        self.assertEqual(report["status"], "partial")
        self.assertTrue(any("성능 t2" in reason for reason in report["status_reasons"]))

    def test_missing_roc_auc_is_not_run_and_named(self):
        row = self._rows(lambda body: body["temporal_holdout"].update(roc_auc=None))[1]
        self.assertEqual(row["status"], "not_run")
        self.assertIn("roc_auc", row["missing"])
        self.assertEqual(row["brier"], 0.15)  # 유효한 다른 기록은 버리지 않는다

    def test_performance_row_without_a_date_is_not_a_time_point(self):
        # 리뷰 반례: run_meta.timeline.t2 를 지워도 날짜 없는 두 번째 행을 정상 처리했다.
        meta = _run_meta()
        del meta["timeline"]["t2"]
        row = mr.performance_rows(_churn_eval(), meta)[1]
        self.assertEqual((row["status"], row["missing"], row["time"]), ("partial", ["time"], None))
        self.assertIn("run_meta.timeline.t2", row["reason"])
        report = mr.build_report(_churn_eval(auc1=0.86, auc2=0.70), meta, _tables(), table_times=TIMES)
        self.assertEqual(report["performance_over_time_status"]["n_points"], 1)
        kinds = [a["type"] for a in report["alerts"]]
        self.assertIn("performance_trend_insufficient", kinds)
        self.assertIn("performance_not_evaluable", kinds)
        # 날짜 없는 값으로 하락 · 하한 경보를 내지 않는다(어느 시점인지 모른다).
        self.assertNotIn("performance", kinds)
        self.assertNotIn("performance_floor", kinds)
        self.assertEqual(report["status"], "partial")


@unittest.skipUnless(DEPS, REASON)
class ReviewStatusLayers(unittest.TestCase):
    """#361 리뷰 — 한 기간이 비거나 비교할 것이 없는데 전체가 ok 가 되지 않는다."""

    def test_complete_report_is_ok_on_every_layer(self):
        report = mr.build_report(_churn_eval(), _run_meta(), _tables(), table_times=TIMES)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["status_reasons"], [])
        self.assertEqual(report["drift_status"]["status"], "ok")
        self.assertEqual(report["drift_aggregate_status"],
                         {"status": "ok", "periods": {"t_prior → t1": "ok", "t1 → t2": "ok"}})
        self.assertEqual(report["performance_over_time_status"]["status"], "ok")
        self.assertEqual(report["population_check"]["status"], "ok")

    def test_first_period_not_run_is_visible_in_the_aggregate(self):
        # 리뷰 반례: t_prior 명부만 없애면 첫 기간은 not_run 인데 보고서 전체가 ok 였다.
        tables = _tables()
        tables["observed_tiers_t_prior"] = None
        report = mr.build_report(_churn_eval(), _run_meta(), tables, table_times=TIMES)
        self.assertEqual(report["drift_status"]["status"], "ok")  # 최신 기간은 계산됐다
        self.assertEqual(report["drift_aggregate_status"],
                         {"status": "partial", "periods": {"t_prior → t1": "not_run", "t1 → t2": "ok"}})
        self.assertEqual(report["status"], "partial")
        self.assertTrue(any("t_prior → t1" in reason for reason in report["status_reasons"]))

    def test_no_drift_at_all_is_not_run_in_the_aggregate(self):
        tables = {name: (None if name.startswith("observed_tiers_") else frame) for name, frame in _tables().items()}
        report = mr.build_report(_churn_eval(), _run_meta(), tables, table_times=TIMES)
        self.assertEqual(report["drift_aggregate_status"]["status"], "not_run")
        self.assertEqual(report["status"], "partial")  # 성능 추이는 있다
        body = _churn_eval()
        body["temporal_holdout"] = None
        body["models"][1]["temporal_validation"] = None
        self.assertEqual(mr.build_report(body, _run_meta(), tables, table_times=TIMES)["status"], "not_run")

    def test_zero_comparable_columns_is_not_run_not_empty_ok(self):
        # 리뷰 반례: 같은 버전에서 비교할 열이 0개인 입력이 ok 와 빈 경보였다.
        tables = _tables()
        tables["features_t2"] = tables["features_t2"].add_prefix("renamed_")
        report = mr.build_report(_churn_eval(), _run_meta(), tables, table_times=TIMES)
        latest = report["drift_periods"][1]
        self.assertEqual(latest["status"], "not_run")
        self.assertIn("공통 열 0개", latest["reason"])
        self.assertEqual(len(latest["columns_only_on_one_side"]), 9)  # 기준 4개 + 이름이 바뀐 5개(별칭 열 포함)
        self.assertEqual((report["drift_status"]["status"], report["status"]), ("not_run", "partial"))
        self.assertEqual(report["features"], {})

    def test_schema_difference_is_partial(self):
        tables = _tables()
        tables["features_t2"] = tables["features_t2"].drop(columns=["stable"]).assign(brand_new=1.0)
        latest = mr.build_report(_churn_eval(), _run_meta(), tables, table_times=TIMES)["drift_periods"][1]
        self.assertEqual(latest["status"], "partial")
        self.assertEqual(latest["columns_only_on_one_side"], ["brand_new", "stable"])
        self.assertNotIn("stable", latest["features"])
        self.assertIn("shifted", latest["threshold_exceeded"])  # 잴 수 있는 열은 잰다

    def test_roster_customers_missing_from_features_is_partial(self):
        tables = _tables()
        tables["features_t2"] = tables["features_t2"].iloc[50:]  # 명부 고객 50명의 Feature 가 없다
        report = mr.build_report(_churn_eval(), _run_meta(), tables, table_times=TIMES)
        latest = report["drift_periods"][1]
        self.assertEqual((latest["status"], latest["n_current"], latest["n_current_roster"],
                          latest["n_current_roster_missing"]), ("partial", 1950, 2000, 50))
        self.assertIn("50명", latest["reason"])
        self.assertEqual(report["population_check"]["t2"]["n_roster_missing_from_features"], 50)
        self.assertEqual(report["status"], "partial")

    def test_population_mismatch_makes_the_report_partial(self):
        report = mr.build_report(_churn_eval(n_eligible=1999), _run_meta(), _tables(), table_times=TIMES)
        self.assertEqual((report["population_check"]["status"], report["status"]), ("mismatch", "partial"))
        self.assertTrue(any("모집단" in reason for reason in report["status_reasons"]))

    def test_missing_or_reversed_dates_are_not_run(self):
        missing = mr.build_report(_churn_eval(), _run_meta(), _tables(), table_times={"t_prior": TIMES["t_prior"],
                                                                                   "t1": TIMES["t1"]})
        self.assertEqual([p["status"] for p in missing["drift_periods"]], ["ok", "not_run"])
        self.assertIn("현재 기준일 — 기록이 없다", missing["drift_periods"][1]["reason"])
        ids = pd.Index(["A", "B"], name="customer_id")
        frame = pd.DataFrame({"x": [0.0, 1.0]}, index=ids)
        for reference, current in ((TIMES["t2"], TIMES["t1"]), (TIMES["t1"], TIMES["t1"])):
            period = mr.drift_period(frame, frame, ids, ids, name="p", reference_time=reference, current_time=current,
                                     thresholds=DEFAULT_THRESHOLDS)
            self.assertEqual(period["status"], "not_run")
            self.assertIn("순서", period["reason"])

    def test_non_finite_feature_is_reported_not_stable(self):
        tables = _tables()
        tables["features_t1"] = tables["features_t1"].copy()
        tables["features_t1"].iloc[0, tables["features_t1"].columns.get_loc("stable")] = float("inf")
        report = mr.build_report(_churn_eval(), _run_meta(), tables, table_times=TIMES)
        for period in report["drift_periods"]:  # t1 은 첫 기간의 현재이자 둘째 기간의 기준이다
            self.assertEqual(period["features"]["stable"]["level"], LEVEL_NA)
            self.assertIsNone(period["features"]["stable"]["psi"])
            self.assertEqual(period["features_not_evaluable"], ["stable"])
            self.assertEqual(period["status"], "partial")
            self.assertNotIn("stable", period["threshold_exceeded"])
        flagged = [a for a in report["alerts"] if a["type"] == "drift_not_evaluable"]
        self.assertEqual([(a["feature"], a["period"], a["severity"]) for a in flagged],
                         [("stable", "t_prior → t1", LEVEL_NA), ("stable", "t1 → t2", LEVEL_NA)])
        self.assertIn("±∞", flagged[0]["message"])
        self.assertEqual(report["status"], "partial")
        json.dumps(mr._jsonable(report), allow_nan=False)

    def test_feature_without_reference_values_is_listed(self):
        tables = _tables()
        for origin, values in (("t_prior", np.nan), ("t1", np.nan), ("t2", 1.0)):
            tables[f"features_{origin}"] = tables[f"features_{origin}"].assign(first_seen_later=values)
        first, second = mr.build_report(_churn_eval(), _run_meta(), tables, table_times=TIMES)["drift_periods"]
        self.assertEqual(first["features_without_reference_values"], ["first_seen_later"])
        self.assertEqual((first["features"]["first_seen_later"]["psi"], first["status"]), (0.0, "ok"))
        self.assertEqual(second["features"]["first_seen_later"]["level"], LEVEL_ALERT)  # 값은 기존 규칙대로 낸다
        self.assertIn("결손률 변화만", second["features"]["first_seen_later"]["note"])

    def test_threshold_boundary_reaches_the_report(self):
        fired = lambda **kw: [(a["type"], a["metric"]) for a in mr.build_report(
            _churn_eval(**kw), _run_meta(), _tables(), table_times=TIMES)["alerts"] if a["type"].startswith("performance")]
        self.assertEqual(fired(auc1=0.85, auc2=0.80), [("performance", "roc_auc")])  # 저장값의 차는 0.0499…93
        self.assertEqual(fired(auc1=0.85, auc2=0.800001), [])
        self.assertEqual(fired(auc1=0.78, auc2=0.7799), [("performance_floor", "roc_auc")])


@unittest.skipUnless(DEPS, REASON)
class ReviewObservationDates(unittest.TestCase):
    """#361 리뷰 — 「같은 기준일 t2」 관찰은 기준일이 같을 때만. 실패는 관찰 블록에만 남는다."""

    def _report(self, **observe):
        other = _tables(seed=11)
        block = {"run_id": "SP-OTHER", "index_time": TIMES["t2"], "roster_index_time": TIMES["t2"],
                 "features_t2": other["features_t2"], "roster_t2": other["observed_tiers_t2"].index, "reason": None,
                 **observe}
        return mr.build_report(_churn_eval(), _run_meta(), _tables(), table_times=TIMES, observe=block,
                               generated_at="2026-12-05T00:00:00+09:00")

    def test_same_date_is_compared(self):
        block = self._report()["observations"]["cross_world"]
        self.assertEqual([c["status"] for c in block["comparisons"]], ["ok", "ok"])
        self.assertIn("run_meta 와는 대조하지 않았다", block["verification"])

    def test_other_date_is_not_run_inside_the_observation_only(self):
        base = mr.build_report(_churn_eval(), _run_meta(), _tables(), table_times=TIMES,
                               generated_at="2026-12-05T00:00:00+09:00")
        cases = ({"index_time": "2025-12-22T00:00:00+09:00", "roster_index_time": "2025-12-22T00:00:00+09:00"},
                 {"roster_index_time": TIMES["t1"]}, {"roster_index_time": None}, {"index_time": None},
                 {"index_time": "언젠가"})
        for observe in cases:
            with self.subTest(observe=observe):
                report = self._report(**observe)
                block = report["observations"]["cross_world"]
                self.assertEqual([c["status"] for c in block["comparisons"]], ["not_run", "not_run"])
                self.assertTrue(all(c["reason"] and c["features"] == {} for c in block["comparisons"]))
                for key in ("status", "status_reasons", "alerts", "drift_aggregate_status", "threshold_exceeded",
                            "performance_over_time", "performance_over_time_status"):
                    self.assertEqual(report[key], base[key], key)  # 최상위에는 닿지 않는다
        self.assertIn("「t2」 비교가 아니다", self._report(**cases[0])["observations"]["cross_world"]["comparisons"][1]["reason"])
        self.assertIn("관찰 명부", self._report(**cases[1])["observations"]["cross_world"]["comparisons"][0]["reason"])

    def test_same_instant_in_another_notation_is_the_same_date(self):
        block = self._report(index_time="2025-12-20T15:00:00+00:00")["observations"]["cross_world"]
        self.assertEqual([c["status"] for c in block["comparisons"]], ["ok", "ok"])


@unittest.skipUnless(DEPS, REASON)
class SecondReviewRuleEvaluation(unittest.TestCase):
    """#361 2차 리뷰 — MON-002 필수 지표의 충족과 MON-003 규칙의 평가 여부를 따로 보인다."""

    def _report(self, edit=None, **kwargs):
        body = _churn_eval(**kwargs)
        if edit:
            edit(body)
        return mr.build_report(body, _run_meta(), _tables(), table_times=TIMES,
                               generated_at="2026-12-05T00:00:00+09:00")

    def test_complete_run_evaluates_every_rule(self):
        evaluation = self._report()["alert_rule_evaluation"]
        self.assertEqual(evaluation["status"], "ok")
        self.assertEqual([(c["rule"], c["time"].split()[0], c["status"], c["fired"]) for c in evaluation["performance"]],
                         [("roc_auc_floor", "t1", "evaluated", False), ("roc_auc_floor", "t2", "evaluated", False),
                          ("roc_auc_drop", "t2", "evaluated", False), ("pr_auc_drop", "t2", "evaluated", False),
                          ("brier_rise", "t2", "evaluated", False)])
        self.assertEqual(evaluation["performance_not_evaluable"], [])
        self.assertEqual([(d["period"], d["status"], d["n_features_evaluated"], d["n_features_not_evaluable"])
                          for d in evaluation["drift"]], [("t_prior → t1", "ok", 4, 0), ("t1 → t2", "ok", 4, 0)])

    def test_missing_pr_auc_and_brier_is_not_ok(self):
        # 리뷰 반례: t2 의 pr_auc · brier 만 null 이면 상태가 ok 이고 결손 목록과 성능 경보가 비어 있었다.
        report = self._report(lambda body: body["temporal_holdout"].update(pr_auc=None, brier=None))
        self.assertEqual(report["status"], "partial")
        flagged = [(a["metric"], a.get("rules")) for a in report["alerts"] if a["type"] == "performance_not_evaluable"]
        self.assertEqual(flagged, [("pr_auc", ["pr_auc_drop"]), ("brier", ["brier_rise"])])
        row = report["performance_over_time"][1]
        self.assertEqual((row["status"], row["missing"], row["missing_for_alert_rules"]), ("ok", [], ["pr_auc", "brier"]))
        self.assertIn("그 규칙은 평가하지 못한다", row["reason"])
        # MON-002 필수 지표(기준일 · ROC-AUC · Precision · Recall)는 다 있다 — 그 층은 ok 로 남는다.
        self.assertEqual(report["performance_over_time_status"]["status"], "ok")
        self.assertIn("MON-002", report["performance_over_time_status"]["scope"])
        # MON-003 — 두 규칙은 평가하지 못했고, 평가한 규칙은 그대로다.
        evaluation = report["alert_rule_evaluation"]
        self.assertEqual(evaluation["status"], "partial")
        self.assertEqual([(c["rule"], c["metric"], c["reason"]) for c in evaluation["performance_not_evaluable"]],
                         [("pr_auc_drop", "pr_auc", "이 시점 값 결손"), ("brier_rise", "brier", "이 시점 값 결손")])
        checks = {c["rule"] + "@" + c["time"].split()[0]: c for c in evaluation["performance"]}
        self.assertEqual((checks["roc_auc_drop@t2"]["status"], checks["roc_auc_drop@t2"]["fired"]), ("evaluated", False))
        self.assertEqual((checks["roc_auc_floor@t1"]["status"], checks["roc_auc_floor@t2"]["status"]), ("evaluated", "evaluated"))
        self.assertEqual(sum("경보 규칙" in reason for reason in report["status_reasons"]), 2)

    def test_control_with_values_restored_fires_both_alerts(self):
        # 리뷰 대조군: 같은 입력에서 두 값만 0.78 · 0.18 로 되돌리면 두 경보가 난다.
        report = self._report(lambda body: body["temporal_holdout"].update(pr_auc=0.78, brier=0.18))
        fired = [(a["type"], a["metric"]) for a in report["alerts"] if a["type"].startswith("performance")]
        self.assertEqual(fired, [("performance", "pr_auc"), ("performance", "brier")])
        self.assertEqual((report["alert_rule_evaluation"]["status"], report["status"]), ("ok", "ok"))
        self.assertEqual([c["fired"] for c in report["alert_rule_evaluation"]["performance"]],
                         [False, False, False, True, True])

    def test_missing_reference_metric_blocks_the_rule_too(self):
        report = self._report(lambda body: body["models"][1]["temporal_validation"].update(brier=None))
        self.assertEqual(report["performance_over_time"][0]["missing_for_alert_rules"], ["brier"])
        self.assertEqual([(c["rule"], c["reason"]) for c in report["alert_rule_evaluation"]["performance_not_evaluable"]],
                         [("brier_rise", "기준 시점 값 결손")])
        self.assertEqual(report["status"], "partial")

    def test_not_evaluable_drift_features_show_in_the_rule_layer(self):
        tables = _tables()
        tables["features_t2"] = tables["features_t2"].assign(stable=["값"] * len(tables["features_t2"]))
        report = mr.build_report(_churn_eval(), _run_meta(), tables, table_times=TIMES)
        self.assertEqual([(d["status"], d["n_features_not_evaluable"]) for d in report["alert_rule_evaluation"]["drift"]],
                         [("ok", 0), ("partial", 1)])
        self.assertEqual(report["alert_rule_evaluation"]["status"], "partial")


@unittest.skipUnless(DEPS, REASON)
class SecondReviewPerformanceDates(unittest.TestCase):
    """#361 2차 리뷰 — 성능 시점의 기준일도 Feature 쪽과 같은 함수로 검증한다(연결 기록이 없을 때도)."""

    def _report(self, t2, auc2=0.70, tables=None):
        meta = _run_meta()
        meta["timeline"]["t2"] = t2
        # 연결 기록이 없는 실행처럼 표가 하나도 없는 입력
        none = {name: None for name in _tables()} if tables is None else tables
        return mr.build_report(_churn_eval(auc1=0.86, auc2=auc2), meta, none, table_times={})

    def test_unreadable_date_is_not_a_time_point(self):
        # 리뷰 반례: 연결 기록이 없는 입력에 timeline.t2="NaT" · ROC-AUC 0.70 이면 유효 시점 2건 · ok 이고 「t2 NaT」 하한 경보가 났다.
        for bad in ("NaT", "", "   ", "언젠가", 0, 1766242800, True, float("nan")):
            with self.subTest(t2=bad):
                report = self._report(bad)
                kinds = [a["type"] for a in report["alerts"]]
                self.assertNotIn("performance_floor", kinds)
                self.assertNotIn("performance", kinds)
                self.assertEqual(report["performance_over_time_status"]["n_points"], 1)
                self.assertEqual(report["performance_over_time_status"]["status"], "partial")
                row = report["performance_over_time"][1]
                self.assertEqual((row["status"], row["invalid"], row["missing"]), ("partial", ["time"], []))
                self.assertIn("집계와 경보에서 뺀다", row["reason"])
                self.assertEqual(row["roc_auc"], 0.70)  # 값은 싣되 시점으로 세지 않는다
                self.assertIn("performance_trend_insufficient", kinds)
                self.assertIn("performance_not_evaluable", kinds)
                self.assertEqual(report["alert_rule_evaluation"]["status"], "partial")
                json.dumps(mr._jsonable(report), allow_nan=False)

    def test_missing_date_is_missing_not_invalid(self):
        row = self._report(None)["performance_over_time"][1]
        self.assertEqual((row["status"], row["missing"], row["invalid"]), ("partial", ["time"], []))

    def test_valid_date_in_another_timezone_is_a_time_point(self):
        report = self._report("2025-12-20T15:00:00+00:00")  # = 2025-12-21T00:00+09:00
        self.assertEqual(report["performance_over_time_status"]["n_points"], 2)
        self.assertEqual(report["performance_over_time"][1]["invalid"], [])
        fired = sorted(a["type"] for a in report["alerts"] if a["type"].startswith("performance"))
        self.assertEqual(fired, ["performance", "performance_floor"])  # 0.86 → 0.70: 하락 0.16 · 하한 미만

    def test_dates_out_of_order_drop_the_later_point(self):
        report = self._report("2025-11-08T00:00:00+09:00")  # t1(11-09)보다 앞
        row = report["performance_over_time"][1]
        self.assertEqual((row["status"], row["invalid"]), ("partial", ["time"]))
        self.assertIn("순서", row["reason"])
        self.assertEqual(report["performance_over_time_status"]["n_points"], 1)
        self.assertNotIn("performance_floor", [a["type"] for a in report["alerts"]])
        same = self._report(TIMES["t1"])  # 같은 기준일도 뒤 시점이 아니다
        self.assertEqual(same["performance_over_time"][1]["invalid"], ["time"])

    def test_one_validator_for_every_date(self):
        for bad in ("NaT", "", None, 0, "언젠가"):
            self.assertIsNotNone(mr.checked_time(bad)[1], bad)
            self.assertFalse(mr._same_time(bad, bad))  # 읽을 수 없는 값끼리는 같다고 보지 않는다
        stamp, problem = mr.checked_time("2025-12-20T15:00:00+00:00")
        self.assertIsNone(problem)
        self.assertEqual(stamp, mr.checked_time(TIMES["t2"])[0])
        ids = pd.Index(["A", "B"], name="customer_id")
        frame = pd.DataFrame({"x": [0.0, 1.0]}, index=ids)
        period = mr.drift_period(frame, frame, ids, ids, name="p", reference_time=TIMES["t1"], current_time="NaT",
                                 thresholds=DEFAULT_THRESHOLDS)
        self.assertEqual(period["status"], "not_run")
        self.assertIn("읽을 수 없다", period["reason"])


@unittest.skipUnless(DEPS, REASON)
class ThirdReviewIsoDates(unittest.TestCase):
    """#361 3차 리뷰 — 기준일은 ISO 8601 만. 상대 시각 · 로캘 날짜를 실행 시각 · 날짜로 받아들였다."""

    BAD = ("now", "today", "12/21/2025", "21.12.2025", "Dec 21 2025", "2025/12/21", "NaT", " 2025-12-21T00:00:00+09:00")

    def _report(self, t2, auc2=0.70, brier2=0.15):
        meta = _run_meta()
        meta["timeline"]["t2"] = t2
        body = _churn_eval(auc1=0.86, auc2=auc2)
        body["temporal_holdout"]["brier"] = brier2
        # 연결 기록이 없는 정상적인 부분 보고 경로 — 표가 하나도 없다
        return mr.build_report(body, meta, {name: None for name in _tables()}, table_times={})

    def test_relative_and_locale_dates_are_not_time_points(self):
        # 리뷰 반례: t2="now" · ROC-AUC 0.70 이면 실행 시각을 기준일로 받아 시점 2개 · 「t2 now」 하한 경보가 났다.
        for bad in self.BAD:
            with self.subTest(t2=bad):
                report = self._report(bad)
                kinds = [a["type"] for a in report["alerts"]]
                self.assertNotIn("performance_floor", kinds)
                self.assertNotIn("performance", kinds)
                self.assertEqual(report["performance_over_time_status"]["n_points"], 1)
                row = report["performance_over_time"][1]
                self.assertEqual((row["status"], row["invalid"]), ("partial", ["time"]))
                self.assertIn("ISO 8601 시각이 아니다", row["reason"])
                skipped = report["alert_rule_evaluation"]["performance_not_evaluable"]
                self.assertEqual({c["cause"] for c in skipped}, {"invalid_time"})
                self.assertEqual({c["rule"] for c in skipped},
                                 {"roc_auc_floor", "roc_auc_drop", "pr_auc_drop", "brier_rise"})
                self.assertTrue(all(c["reason"].startswith("기준일 오류 — ISO 8601") for c in skipped))
                self.assertEqual(report["status"], "partial")

    def test_iso_control_restores_the_time_point(self):
        # 리뷰 대조군: 정상 ISO 시각을 되돌리면 성능 시점과 하한 경보가 정상으로 돌아온다. 같은 순간의 다른 오프셋도 같다.
        for good in ("2025-12-21T00:00:00+09:00", "2025-12-20T15:00:00+00:00", "2025-12-20T15:00:00Z",
                     "2025-12-21T00:00:00", "2025-12-21"):
            with self.subTest(t2=good):
                report = self._report(good)
                self.assertEqual(report["performance_over_time_status"]["n_points"], 2)
                self.assertEqual(report["performance_over_time"][1]["invalid"], [])
                fired = sorted(a["type"] for a in report["alerts"] if a["type"].startswith("performance"))
                self.assertEqual(fired, ["performance", "performance_floor"])
                self.assertEqual(report["alert_rule_evaluation"]["performance_not_evaluable"], [])

    def test_checker_rejects_non_iso_and_keeps_same_instants_equal(self):
        for bad in self.BAD:
            stamp, problem = mr.checked_time(bad)
            self.assertIsNone(stamp, bad)
            self.assertTrue(problem, bad)
        self.assertIn("ISO 8601", mr.checked_time("now")[1])
        same = [mr.checked_time(v)[0] for v in ("2025-12-21T00:00:00+09:00", "2025-12-20T15:00:00+00:00",
                                                 "2025-12-20T15:00:00Z", "2025-12-21T00:00:00")]
        self.assertEqual(len(set(same)), 1)  # 시간대 없는 값은 KST 로 읽는다(기존 정규화)
        self.assertTrue(mr._same_time("2025-12-21T00:00:00+09:00", "2025-12-20T15:00:00Z"))
        self.assertFalse(mr._same_time("now", "now"))


@unittest.skipUnless(DEPS, REASON)
class ThirdReviewRulesByMetric(unittest.TestCase):
    """#361 3차 리뷰 — ROC-AUC 가 비어도 값이 있는 Brier 규칙은 평가한다. 기준일 오류와 지표 결손을 가른다."""

    def _report(self, *, auc2=None, pr2=None, brier1=0.15, brier2=0.18, t2=None):
        body = _churn_eval()
        body["models"][1]["temporal_validation"]["brier"] = brier1
        body["temporal_holdout"].update(roc_auc=auc2, pr_auc=pr2, brier=brier2)
        meta = _run_meta()
        if t2 is not None:
            meta["timeline"]["t2"] = t2
        return mr.build_report(body, meta, _tables(), table_times=TIMES)

    @staticmethod
    def _check(report, rule, label="t2"):
        return next(c for c in report["alert_rule_evaluation"]["performance"]
                    if c["rule"] == rule and c["time"].startswith(label))

    def test_brier_rule_is_evaluated_when_both_aucs_are_missing(self):
        # 리뷰 반례: t1 Brier 0.15 · t2 0.18 · t2 두 AUC null 이면 brier_rise 가 「이 시점 값 결손」으로 빠져 +0.03 경보가 누락됐다.
        report = self._report()
        brier = self._check(report, "brier_rise")
        self.assertEqual((brier["status"], brier["fired"], brier["cause"]), ("evaluated", True, None))
        self.assertAlmostEqual(brier["change"], 0.03)
        fired = [(a["type"], a["metric"]) for a in report["alerts"] if a["type"] == "performance"]
        self.assertEqual(fired, [("performance", "brier")])
        # AUC 를 읽는 규칙은 지표 결손으로 평가하지 못한다 — 사유가 기준일 오류와 다르다.
        for rule in ("roc_auc_drop", "pr_auc_drop"):
            check = self._check(report, rule)
            self.assertEqual((check["status"], check["cause"], check["reason"]),
                             ("not_evaluable", "missing_metric", "이 시점 값 결손"))
        self.assertEqual(self._check(report, "roc_auc_floor")["cause"], "missing_metric")
        self.assertEqual(self._check(report, "roc_auc_floor", "t1")["status"], "evaluated")
        # MON-002 의 ROC-AUC 시점 집계는 그대로 — t2 는 시점으로 세지 않는다.
        self.assertEqual(report["performance_over_time_status"]["n_points"], 1)
        self.assertEqual(report["performance_over_time"][1]["status"], "not_run")
        self.assertIn("performance_trend_insufficient", [a["type"] for a in report["alerts"]])
        self.assertEqual((report["alert_rule_evaluation"]["status"], report["status"]), ("partial", "partial"))

    def test_brier_control_below_threshold_is_evaluated_and_quiet(self):
        brier = self._check(self._report(brier2=0.165), "brier_rise")
        self.assertEqual((brier["status"], brier["fired"]), ("evaluated", False))
        self.assertAlmostEqual(brier["change"], 0.015)

    def test_time_error_and_missing_metric_have_different_causes(self):
        # 같은 Brier 값이 있어도 기준일을 쓸 수 없으면 평가하지 않고, 사유는 「기준일 오류」다.
        broken_time = self._report(t2="now")
        brier = self._check(broken_time, "brier_rise")
        self.assertEqual((brier["status"], brier["cause"]), ("not_evaluable", "invalid_time"))
        self.assertTrue(brier["reason"].startswith("기준일 오류 — ISO 8601"))
        self.assertNotIn("performance", [a["type"] for a in broken_time["alerts"]])
        missing_metric = self._check(self._report(brier2=None), "brier_rise")
        self.assertEqual((missing_metric["status"], missing_metric["cause"], missing_metric["reason"]),
                         ("not_evaluable", "missing_metric", "이 시점 값 결손"))
        flagged = {a["metric"]: a["cause"] for a in broken_time["alerts"] if a["type"] == "performance_not_evaluable"}
        self.assertEqual(flagged, {"roc_auc": "invalid_time", "pr_auc": "invalid_time", "brier": "invalid_time"})

    def test_reference_time_error_blocks_every_change_rule(self):
        meta = _run_meta()
        meta["timeline"]["t1"] = "today"
        report = mr.build_report(_churn_eval(), meta, _tables(), table_times=TIMES)
        changes = [c for c in report["alert_rule_evaluation"]["performance"] if c["rule"] != "roc_auc_floor"]
        self.assertEqual({(c["status"], c["cause"]) for c in changes}, {("not_evaluable", "invalid_time")})
        self.assertTrue(all(c["reason"].startswith("기준 시점 기준일 오류") for c in changes))
        self.assertEqual(self._check(report, "roc_auc_floor", "t2")["status"], "evaluated")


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
        observe = {"run_id": "SP-OTHER", "index_time": TIMES["t2"], "roster_index_time": TIMES["t2"],
                   "features_t2": other["features_t2"], "roster_t2": other["observed_tiers_t2"].index, "reason": None}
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

    def _write_store(self, store, *, seed=7, times=TIMES, versions=None, tables=None):
        """Feature Store 를 쓰고, 실행 루프가 run_meta 에 남기는 꼴의 저장 기록을 돌려준다."""
        from src.decision.feature_store import write_table

        persisted = {}
        for name, frame in (tables or _tables(seed=seed)).items():
            origin = name.split("_", 1)[1] if name.startswith("features_") else name[len("observed_tiers_"):]
            feature = name.startswith("features_")
            version = (versions or {}).get(origin, "features-test") if feature else None
            record = write_table(store, name, frame, feature_version=version, cutoff_time=times[origin],
                                 kind="feature" if feature else "tier")
            persisted[name] = {"status": "ok", "file": str(store / record["file"]), "rows": record["rows"],
                               "file_sha256": record["file_sha256"]}
        # 라벨 표가 있어도 읽지 않는다 — 읽으면 지문이 틀려 멈춘다.
        (store / "labels_t1.parquet").write_bytes(b"not a parquet file")
        return {"root": str(store), "feature_version": "features-test", "tables": persisted}

    def _write_run(self, results, store, *, run_id=RUN_ID, seed=7, times=TIMES, versions=None, tables=None):
        results.mkdir(parents=True)
        meta = _run_meta(run_id)
        meta["persistence"] = {"features": self._write_store(store, seed=seed, times=times, versions=versions,
                                                              tables=tables)}
        if versions:
            meta["persistence"]["features"].pop("feature_version")  # 버전이 섞인 Store 는 표끼리의 대조로 걸린다
        (results / "churn_eval.json").write_text(json.dumps(_churn_eval(run_id=run_id)), encoding="utf-8")
        (results / "run_meta.json").write_text(json.dumps(meta), encoding="utf-8")

    def _edit_meta(self, edit):
        path = self.results / "run_meta.json"
        meta = json.loads(path.read_text(encoding="utf-8"))
        edit(meta)
        path.write_text(json.dumps(meta), encoding="utf-8")

    def _report(self, *extra):
        code, _ = self._main(*extra)
        self.assertEqual(code, 0)
        return json.loads(self.out.read_text(encoding="utf-8"))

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
        self._edit_meta(lambda meta: meta["timeline"].update(t2="2025-12-22T00:00:00+09:00"))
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


    # ── #361 리뷰: 결과 실행이 남긴 지문과 Feature Store 의 교차 확인 ─────────────────────────────

    def test_linkage_is_recorded(self):
        linkage = self._report()["inputs"]["linkage"]
        self.assertIn("run_meta.persistence.features.tables", linkage["basis"])
        self.assertEqual({record["status"] for record in linkage["tables"].values()}, {"matched"})
        self.assertEqual(len(linkage["tables"]), 6)

    def test_another_store_under_the_same_run_id_stops(self):
        # 리뷰 반례: 같은 run_id 이름의 두 번째 Store(다른 seed, 같은 기준일 · 버전 · 행 수)가 ok 였고 PSI 가 바뀌었다.
        impostor = self.root / "elsewhere" / RUN_ID
        self._write_store(impostor, seed=99)
        self.assertEqual(json.loads((impostor / "manifest.json").read_text())["tables"]["features_t1"]["rows"], 2500)
        with self.assertRaises(SystemExit) as caught:
            mr.run(self.results, impostor, self.out)
        self.assertIn("SHA-256", str(caught.exception))
        self.assertIn("다른 실행의 Store", str(caught.exception))
        self.assertFalse(self.out.exists())

    def test_row_count_must_match_the_run_record(self):
        self._edit_meta(lambda meta: meta["persistence"]["features"]["tables"]["observed_tiers_t1"].update(rows=1999))
        with self.assertRaises(SystemExit) as caught:
            mr.run(self.results, self.store, self.out)
        self.assertIn("행 수", str(caught.exception))

    def test_table_the_run_recorded_but_store_lacks_stops(self):
        manifest = self.store / "manifest.json"
        body = json.loads(manifest.read_text(encoding="utf-8"))
        del body["tables"]["observed_tiers_t2"]
        manifest.write_text(json.dumps(body), encoding="utf-8")
        with self.assertRaises(SystemExit) as caught:
            mr.run(self.results, self.store, self.out)
        self.assertIn("observed_tiers_t2", str(caught.exception))
        self.assertFalse(self.out.exists())

    def test_table_without_a_run_record_is_not_used(self):
        original = (self.results / "run_meta.json").read_text(encoding="utf-8")
        for edit in (lambda meta: meta["persistence"]["features"]["tables"].pop("observed_tiers_t_prior"),
                     lambda meta: meta["persistence"]["features"]["tables"]["observed_tiers_t_prior"].update(
                         status="failed", reason="디스크 가득"),
                     lambda meta: meta["persistence"]["features"]["tables"]["observed_tiers_t_prior"].pop("file_sha256")):
            with self.subTest():
                (self.results / "run_meta.json").write_text(original, encoding="utf-8")
                self._edit_meta(edit)
                body = self._report()
                first, second = body["drift_periods"]
                self.assertEqual((first["status"], second["status"]), ("not_run", "ok"))
                self.assertIn("저장 기록", first["reason"])
                self.assertEqual(body["drift_aggregate_status"]["status"], "partial")
                self.assertEqual(body["status"], "partial")
                self.assertEqual(body["inputs"]["linkage"]["tables"]["observed_tiers_t_prior"]["status"], "unlinked")
                self.assertNotIn("observed_tiers_t_prior", body["inputs"]["tables"])
                self.assertIsNone(body["population_check"]["t_prior"]["n_roster"])

    def test_run_without_any_persistence_record_links_nothing(self):
        self._edit_meta(lambda meta: meta.pop("persistence"))
        body = self._report()
        self.assertEqual(body["drift_aggregate_status"],
                         {"status": "not_run", "periods": {"t_prior → t1": "not_run", "t1 → t2": "not_run"}})
        self.assertEqual((body["status"], body["features"], body["threshold_exceeded"]), ("partial", {}, []))
        self.assertEqual([a["type"] for a in body["alerts"]], [])  # 드리프트 경보가 없다는 뜻이 아니라 재지 못했다
        self.assertEqual(body["inputs"]["tables"], {})

    def test_recorded_feature_version_must_match_the_store(self):
        self._edit_meta(lambda meta: meta["persistence"]["features"].update(feature_version="features-other"))
        with self.assertRaises(SystemExit) as caught:
            mr.run(self.results, self.store, self.out)
        self.assertIn("Feature 버전", str(caught.exception))

    def test_missing_run_date_blocks_that_origin(self):
        # 리뷰 반례: run_meta.timeline.t2 를 지우고 Feature 표를 그대로 두면 정상 처리됐다.
        self._edit_meta(lambda meta: meta["timeline"].pop("t2"))
        body = self._report()
        first, second = body["drift_periods"]
        self.assertEqual((first["status"], second["status"]), ("ok", "not_run"))
        self.assertIn("기준일", second["reason"])
        self.assertEqual(body["inputs"]["linkage"]["tables"]["features_t2"]["status"], "time_unverified")
        row = body["performance_over_time"][1]
        self.assertEqual((row["status"], row["missing"]), ("partial", ["time"]))
        self.assertEqual((body["drift_status"]["status"], body["performance_over_time_status"]["status"],
                          body["status"]), ("not_run", "partial", "partial"))

    # ── #361 리뷰: --out 이 읽은 기록을 교체하지 않는다 ──────────────────────────────────────

    def _assert_refused(self, out, *extra, protected):
        before = protected.read_bytes()
        with self.assertRaises(SystemExit) as caught, redirect_stdout(io.StringIO()):
            mr.main(["--results", str(self.results), "--feature-store", str(self.store), "--out", str(out), *extra])
        self.assertNotEqual(caught.exception.code, 0)
        self.assertEqual(protected.read_bytes(), before)
        return str(caught.exception)

    def test_out_cannot_be_an_input_record(self):
        # 리뷰 반례: churn_eval.json 을 --out 으로 주면 종료 코드 0 으로 입력이 보고서로 바뀌었다.
        for name in ("churn_eval.json", "run_meta.json"):
            message = self._assert_refused(self.results / name, protected=self.results / name)
            self.assertIn("입력을 덮어쓰지 않는다", message)
        message = self._assert_refused(self.store / "manifest.json", protected=self.store / "manifest.json")
        self.assertIn("입력을 덮어쓰지 않는다", message)
        self.assertEqual(self._main()[0], 0)  # 입력은 온전하다 — 정상 실행이 된다

    def test_out_cannot_be_an_observed_input(self):
        other_results, other_store = self.root / "results" / "SP-OTHER", self.root / "processed" / "SP-OTHER"
        self._write_run(other_results, other_store, run_id="SP-OTHER", seed=11)
        observed = _observed_churn_eval()
        (other_results / "churn_eval.json").write_text(json.dumps(observed), encoding="utf-8")
        extra = ("--observe-feature-store", str(other_store), "--observe-results", str(other_results))
        for target in (other_store / "manifest.json", other_results / "churn_eval.json"):
            self.assertIn("입력을 덮어쓰지 않는다", self._assert_refused(target, *extra, protected=target))

    def test_out_aliases_of_an_input_are_refused(self):
        target = self.results / "churn_eval.json"
        aliases = [self.results / ".." / RUN_ID / "churn_eval.json",
                   Path(os.path.relpath(target, Path.cwd()))]
        linked_dir = self.root / "alias-dir"
        linked_dir.symlink_to(self.results, target_is_directory=True)
        aliases.append(linked_dir / "churn_eval.json")
        symlink = self.root / "alias.json"
        symlink.symlink_to(target)
        aliases.append(symlink)
        hard = self.root / "hard.json"
        os.link(target, hard)
        aliases.append(hard)
        other_case = self.results / "CHURN_eval.json"
        if other_case.exists():  # 대소문자를 구분하지 않는 파일 시스템
            aliases.append(other_case)
        for alias in aliases:
            with self.subTest(alias=str(alias)):
                self.assertIn("입력을 덮어쓰지 않는다", self._assert_refused(alias, protected=target))

    def test_existing_foreign_json_is_not_replaced_but_a_report_is(self):
        foreign = self.results / "strategy_comparison.json"
        foreign.write_text(json.dumps({"strategies": []}), encoding="utf-8")
        self.assertIn("모니터링 보고서가 아니다", self._assert_refused(foreign, protected=foreign))
        broken = self.results / "half.json"
        broken.write_text("{", encoding="utf-8")
        self._assert_refused(broken, protected=broken)
        first = self._report()
        second = self._report()  # 기존 보고서를 다시 만드는 것은 된다
        self.assertEqual(first["alerts"], second["alerts"])
        inside = self.results / "monitoring_report.json"  # 결과 폴더 안에 쓰는 것이 정해진 자리다(DR-222)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(mr.main(["--results", str(self.results), "--feature-store", str(self.store),
                                      "--out", str(inside)]), 0)
        self.assertEqual(json.loads(inside.read_text(encoding="utf-8"))["run_id"], RUN_ID)

    # ── #361 리뷰: 관찰 Store 의 기준일 ──────────────────────────────────────────────

    def test_observed_store_of_another_date_is_not_run_inside_the_observation(self):
        base = self._report()
        other_results, other_store = self.root / "results" / "SP-LATE", self.root / "processed" / "SP-LATE"
        late = {**TIMES, "t2": "2025-12-28T00:00:00+09:00"}
        self._write_run(other_results, other_store, run_id="SP-LATE", seed=11, times=late)
        body = self._report("--observe-feature-store", str(other_store))
        block = body["observations"]["cross_world"]
        self.assertEqual([c["status"] for c in block["comparisons"]], ["not_run", "not_run"])
        self.assertIn("「t2」 비교가 아니다", block["comparisons"][1]["reason"])
        self.assertEqual(block["observed_index_time"], "2025-12-28T00:00:00+09:00")
        for key in ("status", "alerts", "threshold_exceeded", "drift_aggregate_status"):
            self.assertEqual(body[key], base[key], key)


    # ── #361 2차 리뷰 ─────────────────────────────────────────────────────────────

    def test_feature_whose_type_changed_is_not_evaluable_through_the_cli(self):
        # 리뷰 반례: 수치 [0, +∞] 기준 · 문자열 ['0', '1'] 현재를 정상 저장 경로로 쓰면 t1 → t2 가 ok, PSI 17.031 · 경보였다.
        tables = _tables()
        n = len(tables["features_t1"])
        tables["features_t_prior"] = tables["features_t_prior"].assign(mixed=[0.0, 1.0] * (n // 2))
        tables["features_t1"] = tables["features_t1"].assign(mixed=[0.0, float("inf")] * (n // 2))
        tables["features_t2"] = tables["features_t2"].assign(mixed=["0", "1"] * (n // 2))
        results, store = self.root / "results" / "SP-MIXED", self.root / "processed" / "SP-MIXED"
        self._write_run(results, store, run_id="SP-MIXED", tables=tables)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(mr.main(["--results", str(results), "--feature-store", str(store), "--out", str(self.out)]), 0)
        body = json.loads(self.out.read_text(encoding="utf-8"))
        first, second = body["drift_periods"]
        for period in (first, second):
            self.assertEqual((period["status"], period["features_not_evaluable"]), ("partial", ["mixed"]))
            self.assertIsNone(period["features"]["mixed"]["psi"])
            self.assertEqual(period["features"]["mixed"]["level"], LEVEL_NA)
            self.assertNotIn("mixed", period["threshold_exceeded"])
        record = second["features"]["mixed"]
        self.assertIn("자료형 불일치", record["reason"])
        self.assertEqual((record["nonfinite_ref"], record["nonfinite_cur"], record["dtype_ref"]), (0.5, 0.0, "float64"))
        self.assertNotEqual(record["dtype_cur"], "float64")
        self.assertEqual((first["features"]["mixed"]["nonfinite_ref"], first["features"]["mixed"]["nonfinite_cur"]), (0.0, 0.5))
        about_mixed = [(a["type"], a["period"]) for a in body["alerts"] if a.get("feature") == "mixed"]
        self.assertEqual(about_mixed, [("drift_not_evaluable", "t_prior → t1"), ("drift_not_evaluable", "t1 → t2")])
        self.assertEqual((body["status"], body["alert_rule_evaluation"]["status"]), ("partial", "partial"))
        self.assertIn("shifted", second["threshold_exceeded"])  # 다른 Feature 는 그대로 잰다

    def test_unreadable_run_date_without_linkage_is_not_a_time_point(self):
        # 리뷰 반례: 연결 기록이 없고 timeline.t2="NaT" · ROC-AUC 0.70 이면 「t2 NaT」 하한 경보가 났다.
        body = _churn_eval(auc1=0.86, auc2=0.70)
        (self.results / "churn_eval.json").write_text(json.dumps(body), encoding="utf-8")
        for bad in ("NaT", ""):
            with self.subTest(t2=bad):
                self._edit_meta(lambda meta: (meta.pop("persistence", None), meta["timeline"].update(t2=bad)))
                report = self._report()
                kinds = [a["type"] for a in report["alerts"]]
                self.assertNotIn("performance_floor", kinds)
                self.assertNotIn("performance", kinds)
                self.assertEqual(report["performance_over_time_status"]["n_points"], 1)
                self.assertEqual(report["performance_over_time"][1]["invalid"], ["time"])
                self.assertEqual(report["status"], "partial")

    def test_unreadable_run_date_with_linkage_holds_that_origin_back(self):
        # 같은 잘못된 기준일을 Feature 쪽도 같은 함수로 본다 — 멈추지 않고 그 기준일의 표를 쓰지 않는다.
        self._edit_meta(lambda meta: meta["timeline"].update(t2="NaT"))
        report = self._report()
        first, second = report["drift_periods"]
        self.assertEqual((first["status"], second["status"]), ("ok", "not_run"))
        self.assertIn("ISO 8601 시각이 아니다", second["reason"])
        self.assertEqual(report["inputs"]["linkage"]["tables"]["features_t2"]["status"], "time_unverified")
        self.assertEqual(report["performance_over_time"][1]["invalid"], ["time"])
        self.assertEqual(report["performance_over_time_status"]["n_points"], 1)

    def test_relative_run_date_is_held_back_not_taken_as_now(self):
        # 3차 리뷰: "now" 를 실행 시각으로 받지 않는다 — 연결된 표는 쓰지 않고 성능 시점에서도 뺀다.
        body = _churn_eval(auc1=0.86, auc2=0.70)
        (self.results / "churn_eval.json").write_text(json.dumps(body), encoding="utf-8")
        for bad in ("now", "12/21/2025"):
            with self.subTest(t2=bad):
                self._edit_meta(lambda meta: meta["timeline"].update(t2=bad))
                report = self._report()
                self.assertEqual([p["status"] for p in report["drift_periods"]], ["ok", "not_run"])
                self.assertIn("ISO 8601 시각이 아니다", report["drift_periods"][1]["reason"])
                self.assertEqual(report["performance_over_time_status"]["n_points"], 1)
                self.assertNotIn("performance_floor", [a["type"] for a in report["alerts"]])

    def test_run_date_in_another_timezone_matches_the_store(self):
        self._edit_meta(lambda meta: meta["timeline"].update(t2="2025-12-20T15:00:00+00:00"))
        report = self._report()
        self.assertEqual((report["status"], report["performance_over_time_status"]["n_points"]), ("ok", 2))

    def test_run_record_without_rows_is_not_a_complete_link(self):
        # 리뷰: 지문은 맞고 실행 쪽 rows 만 빠진 Store 가 matched 였다 — 행 수를 대조했다는 뜻으로 읽힌다.
        original = (self.results / "run_meta.json").read_text(encoding="utf-8")
        for bad in ("absent", None, "2000", True, -1, 2000.0):
            with self.subTest(rows=bad):
                (self.results / "run_meta.json").write_text(original, encoding="utf-8")

                def edit(meta, bad=bad):
                    record = meta["persistence"]["features"]["tables"]["observed_tiers_t1"]
                    record.pop("rows") if bad == "absent" else record.update(rows=bad)
                self._edit_meta(edit)
                report = self._report()
                link = report["inputs"]["linkage"]["tables"]["observed_tiers_t1"]
                self.assertEqual(link["status"], "unlinked")
                self.assertIn("rows", link["reason"])
                self.assertEqual([p["status"] for p in report["drift_periods"]], ["not_run", "not_run"])
                self.assertEqual(report["status"], "partial")

    def test_matched_link_says_which_fields_were_compared(self):
        for link in self._report()["inputs"]["linkage"]["tables"].values():
            self.assertEqual(link["checked"], {"status": "ok", "file_sha256": "equal", "rows": "equal"})
            self.assertIsInstance(link["rows"], int)


if __name__ == "__main__":
    unittest.main()
