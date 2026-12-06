"""`scripts/dl_reference_comparison.py` — 개발 세계 검증 구간의 LSTM 대 ML 참고 비교(#218).

실제 실행 결과 · 시뮬레이터 · 정답지를 쓰지 않는다. 손으로 만든 작은 명부 · 라벨 · 이벤트로 분기만 확인한다.
「계보」 · 「모집단」 · 「중단 규칙」 묶음은 #364 1차 리뷰의 합성 반례다 — 고치기 전 스크립트에서는 실패한다.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from dataclasses import replace
from importlib.util import find_spec
from pathlib import Path
from unittest import mock

BASE = all(find_spec(m) for m in ("numpy", "pandas", "yaml", "sklearn", "pyarrow", "scipy"))
TORCH = find_spec("torch") is not None
REASON = "BLOCKED: numpy/pandas/PyYAML/scikit-learn/pyarrow/scipy 미설치"
TORCH_REASON = "BLOCKED: 선택 의존성 torch 없음 (requirements-ml.txt, CI 비대상)"

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "dl_reference_comparison.py"
RUN_ID = "SP-TEST-0001"
EVENT_RUN = "SR-TEST-0001"
T_PRIOR, T1 = "2026-03-03T00:00:00+09:00", "2026-04-14T00:00:00+09:00"


def _load():
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    spec = importlib.util.spec_from_file_location("dl_reference_comparison", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ref = _load()


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _roster(train, validation, extra=()):
    import pandas as pd

    rows = [{"customer_id": c, "origin": "t_prior", "role": "train", "observation_complete": True} for c in train]
    rows += [{"customer_id": c, "origin": "t1", "role": "validation", "observation_complete": True} for c in validation]
    rows += list(extra)
    return pd.DataFrame(rows)


def _bare_meta(**changes):
    meta = {"run_id": RUN_ID, "seed": 7, "persistence": {"requested": {"load_models": None}}}
    meta.update(changes)
    return meta


def _churn_eval(**changes):
    record = {"run_id": RUN_ID, "selection_basis": "temporal_validation", "best_proposed": "hist_gb", "best_params": {},
              "seed": 42, "models": []}
    record.update(changes)
    return record


class Guards(unittest.TestCase):
    def test_loaded_model_run_is_refused(self):
        meta = _bare_meta(persistence={"requested": {"load_models": "/models/SP-OTHER"}})
        with self.assertRaises(ref.ReferenceError) as caught:
            ref.guard_development_run(meta, RUN_ID)
        self.assertIn("불러온 모델", str(caught.exception))

    def test_run_id_must_match(self):
        with self.assertRaises(ref.ReferenceError):
            ref.guard_development_run(_bare_meta(), "SP-OTHER")
        ref.guard_development_run(_bare_meta(), RUN_ID)

    def test_missing_development_state_is_refused_not_assumed(self):
        """#364 리뷰 1 — `load_models` 키가 빠진 기록을 개발 실행으로 보지 않는다."""
        for meta in (_bare_meta(persistence={"requested": {}}), _bare_meta(persistence={}), _bare_meta(persistence=None)):
            with self.subTest(persistence=meta["persistence"]):
                with self.assertRaises(ref.ReferenceError) as caught:
                    ref.guard_development_run(meta, RUN_ID)
                self.assertIn("확인할 수 없", str(caught.exception))

    def test_churn_eval_must_be_the_trained_run(self):
        models = [{"name": "hist_gb", "temporal_validation": {"roc_auc": 0.6}}]
        ref.guard_development_run(_bare_meta(), RUN_ID, _churn_eval(models=models))
        for bad in (_churn_eval(models=models, run_id="SP-OTHER"),
                    _churn_eval(models=models, model_source="loaded (재학습 없음)"),
                    _churn_eval(models=models, selection_basis="random_cv"),
                    _churn_eval(models=[]),                                   # 선택 모델의 기록이 없다
                    _churn_eval(models=models, best_proposed=None)):
            with self.subTest(bad=sorted(bad)):
                with self.assertRaises(ref.ReferenceError):
                    ref.guard_development_run(_bare_meta(), RUN_ID, bad)

    def test_corrupted_recorded_values_are_refused_before_fitting(self):
        """#364 승인 리뷰(비차단) — 기록 AUC 1.5 는 점 차이 판정으로 저장됐고, NaN 은 보고서 직렬화에서야 실패했다.
        기록 값의 유한성 · 범위를 입력 단계(guard_development_run)에서 본다."""
        good = {"roc_auc": 0.6, "pr_auc": 0.7, "f1": 0.5, "brier": 0.2, "ece": 0.03, "lift_at_10": 1.6,
                "lift_at_20": 1.5, "lift_at_30": 1.4, "n_train": 10, "n_valid": 8, "pos_rate_train": 0.5, "pos_rate_valid": 0.5}
        ref.guard_development_run(_bare_meta(), RUN_ID, _churn_eval(models=[{"name": "hist_gb", "temporal_validation": good}],
                                                                    n=8, pos_rate=0.5))
        # 경계값은 받는다 — 0 · 1 · 큰 리프트, 그리고 값이 없는 것(None)은 여기서 막지 않는다(쓰는 자리가 따로 다룬다)
        edge = {**good, "roc_auc": 1.0, "pr_auc": 0.0, "lift_at_10": 9.0, "brier": None, "n_valid": 0}
        ref.guard_development_run(_bare_meta(), RUN_ID, _churn_eval(models=[{"name": "hist_gb", "temporal_validation": edge}]))
        bad_values = [("roc_auc", 1.5), ("roc_auc", -0.1), ("roc_auc", float("nan")), ("roc_auc", float("inf")),
                      ("pr_auc", float("nan")), ("brier", 1.2), ("ece", -0.01), ("lift_at_20", float("nan")),
                      ("lift_at_10", -1.0), ("n_valid", float("nan")), ("pos_rate_valid", 1.01), ("f1", "0.5"),
                      ("ece", True)]
        for key, value in bad_values:
            with self.subTest(key=key, value=value):
                models = [{"name": "hist_gb", "temporal_validation": {**good, key: value}}]
                with self.assertRaises(ref.ReferenceError) as caught:
                    ref.guard_development_run(_bare_meta(), RUN_ID, _churn_eval(models=models))
                self.assertIn(key, str(caught.exception))
                self.assertIn("손상된 기록", str(caught.exception))
        # 선택 모델이 아닌 후보의 기록도 보고서(ml_recorded)에 옮겨지므로 같이 본다
        other = {"name": "logreg", "temporal_validation": {**good, "roc_auc": float("nan")}}
        with self.assertRaises(ref.ReferenceError) as caught:
            ref.guard_development_run(_bare_meta(), RUN_ID,
                                      _churn_eval(models=[{"name": "hist_gb", "temporal_validation": good}, other]))
        self.assertIn("'logreg'", str(caught.exception))
        # 머리의 n · pos_rate(모집단 대조에 쓴다)
        for head in ({"n": float("nan")}, {"pos_rate": 1.5}, {"n": -3}):
            with self.subTest(head=head):
                with self.assertRaises(ref.ReferenceError):
                    ref.guard_development_run(_bare_meta(), RUN_ID,
                                              _churn_eval(models=[{"name": "hist_gb", "temporal_validation": good}], **head))

    def test_verdict_uses_interval_when_available(self):
        self.assertEqual(ref.verdict({"ci95": [-0.03, -0.01]}, -0.02)["text"], "ML 이 높다")
        self.assertEqual(ref.verdict({"ci95": [0.01, 0.03]}, 0.02)["text"], "LSTM 이 높다")
        self.assertEqual(ref.verdict({"ci95": [-0.01, 0.01]}, 0.004)["text"], "구분되지 않는다")

    def test_verdict_without_interval_uses_fixed_band(self):
        self.assertEqual(ref.verdict(None, -0.0051)["text"], "ML 이 높다")
        self.assertEqual(ref.verdict(None, 0.004)["text"], "비슷하다")
        self.assertEqual(ref.verdict(None, 0.006)["text"], "LSTM 이 높다")
        self.assertIn("구간 없음", ref.verdict(None, 0.0)["basis"])

    def test_verdict_is_withheld_when_population_differs(self):
        held = ref.verdict({"ci95": [-0.03, -0.01]}, -0.02, "기록된 ML 평가 모집단과 다르다(n_valid)")
        self.assertEqual(held["text"], "보류")
        self.assertIn("n_valid", held["basis"])

    def test_leak_rule_checks_every_validation_score(self):
        """#364 리뷰 3 — 주 결과가 아닌 strict seed 도 0.95 기준에 걸린다."""
        scores = {"lstm_strict_seed42": 0.5, "lstm_strict_seed43": 1.0, "lstm_protocol_seed42": 0.6}
        with self.assertRaises(ref.LeakStop) as caught:
            ref.leak_check(scores)
        self.assertEqual(caught.exception.offenders, {"lstm_strict_seed43": 1.0})
        ok = ref.leak_check({"lstm_strict_seed42": 0.5, "lstm_strict_seed43": 0.95})
        self.assertEqual((ok["max"], ok["checked"]), (0.95, ["lstm_strict_seed42", "lstm_strict_seed43"]))

    def test_population_check_reports_each_difference(self):
        """#364 리뷰 2 — 기록 25명 · 지금 24명이면 비교할 수 없다."""
        record = _churn_eval(n=25, pos_rate=0.5, models=[{"name": "hist_gb", "temporal_validation": {
            "n_train": 48, "n_valid": 25, "pos_rate_train": 0.5, "pos_rate_valid": 0.5}}])
        check = ref.compare_population(record, "hist_gb", n_train=48, pos_train=0.5, n_validation=24, pos_validation=0.5)
        self.assertFalse(check["comparable"])
        self.assertIn("n_valid", check["reason"])
        same = dict(record, n=24)
        same["models"][0]["temporal_validation"]["n_valid"] = 24
        self.assertTrue(ref.compare_population(same, "hist_gb", n_train=48, pos_train=0.5,
                                               n_validation=24, pos_validation=0.5)["comparable"])
        missing = _churn_eval(n=24, pos_rate=0.5, models=[{"name": "hist_gb", "temporal_validation": {"n_valid": 24}}])
        self.assertFalse(ref.compare_population(missing, "hist_gb", n_train=48, pos_train=0.5,
                                                n_validation=24, pos_validation=0.5)["comparable"])


@unittest.skipUnless(BASE, REASON)
class Cohorts(unittest.TestCase):
    def test_only_train_and_validation_roles_are_selected(self):
        extra = [{"customer_id": "T9", "origin": "t2", "role": "test", "observation_complete": True},
                 {"customer_id": "X9", "origin": "t1", "role": "excluded", "observation_complete": True}]
        train, validation = ref.select_cohorts(_roster(["B", "A"], ["D", "C"], extra))
        self.assertEqual(train, ("A", "B"))
        self.assertEqual(validation, ("C", "D"))

    def test_incomplete_observation_stops_instead_of_dropping(self):
        roster = _roster(["A", "B"], ["C"])
        roster.loc[0, "observation_complete"] = False
        with self.assertRaises(ref.ReferenceError):
            ref.select_cohorts(roster)

    def test_duplicate_or_empty_cohort_stops(self):
        with self.assertRaises(ref.ReferenceError):
            ref.select_cohorts(_roster(["A", "A"], ["C"]))
        with self.assertRaises(ref.ReferenceError):
            ref.select_cohorts(_roster(["A"], []))

    def test_inner_split_is_disjoint_stratified_and_deterministic(self):
        ids = tuple(f"C{i:03d}" for i in range(100))
        labels = {c: int(i % 4 == 0) for i, c in enumerate(ids)}
        fit, stop = ref.inner_split(ids, labels, seed=42)
        self.assertEqual((len(fit), len(stop)), (80, 20))
        self.assertFalse(set(fit) & set(stop))
        self.assertEqual(sum(labels[c] for c in stop), 5)  # 25% 양성이 20명 중 5명으로 유지된다
        self.assertEqual((fit, stop), ref.inner_split(tuple(reversed(ids)), labels, seed=42))
        self.assertNotEqual(stop, ref.inner_split(ids, labels, seed=43)[1])

    def test_window_dates_cover_lookback_and_exclude_origin_day(self):
        self.assertEqual(ref.window_dates(T_PRIOR, 3), ["2026-02-28", "2026-03-01", "2026-03-02"])
        self.assertEqual(ref.window_dates("2026-03-03T06:00:00+09:00", 1), ["2026-03-02", "2026-03-03"])

    def test_metrics_reject_non_finite_and_single_class(self):
        import numpy as np

        good = ref.score_metrics([0, 1, 0, 1], [0.1, 0.9, 0.4, 0.6])
        self.assertEqual(good["roc_auc"], 1.0)
        self.assertEqual(good["n"], 4)
        with self.assertRaises(ref.ReferenceError):
            ref.score_metrics([0, 1], [0.1, np.nan])
        with self.assertRaises(ref.ReferenceError):
            ref.score_metrics([1, 1], [0.1, 0.2])

    def test_table_must_cover_roster_without_gaps_or_duplicates(self):
        """#364 리뷰 2 — 명부 고객의 행이 하나라도 없으면 일부만 골라 진행하지 않는다."""
        import pandas as pd

        frame = pd.DataFrame({"f": [1.0, 2.0, 3.0]}, index=["A", "B", "C"])
        self.assertEqual(list(ref.cover_exactly(frame, ("C", "A"), "표").index), ["A", "C"])
        with self.assertRaises(ref.ReferenceError) as caught:
            ref.cover_exactly(frame, ("A", "Z"), "표")
        self.assertIn("1명", str(caught.exception))
        with self.assertRaises(ref.ReferenceError):
            ref.cover_exactly(pd.DataFrame({"f": [1.0, 2.0]}, index=["A", "A"]), ("A",), "표")

    def test_scores_are_aligned_by_customer_or_refused(self):
        import pandas as pd

        ids = ("A", "B", "C")
        frame = ref.aligned(ids, x=pd.Series([3.0, 1.0, 2.0], index=["C", "A", "B"]))
        self.assertEqual(list(frame["x"]), [1.0, 2.0, 3.0])
        with self.assertRaises(ref.ReferenceError):
            ref.aligned(ids, x=pd.Series([1.0, 2.0], index=["A", "B"]))
        with self.assertRaises(ref.ReferenceError):
            ref.aligned(ids, x=pd.Series([1.0, 2.0, float("nan")], index=["A", "B", "C"]))

    def test_ml_refit_refuses_partial_feature_coverage(self):
        """#364 리뷰 2 반례 — 명부 48명 중 Feature 가 47명뿐이면 AUC 가 같아도 재현으로 적지 않는다."""
        import pandas as pd

        from src.decision import churn, feature_store

        train = tuple(f"C{i:03d}" for i in range(48))
        validation = tuple(f"V{i:03d}" for i in range(24))
        tables = {"features_t_prior": pd.DataFrame({"f": 1.0}, index=list(train[:-1])),   # 한 명 없음
                  "features_t1": pd.DataFrame({"f": 1.0}, index=list(validation))}
        record = _churn_eval(models=[{"name": "hist_gb", "temporal_validation": {"roc_auc": 0.5}}])
        fitted = mock.Mock(return_value={"roc_auc": 0.5, "_predictions": {"score": [0.5] * 24}})
        y_train, y_validation = dict.fromkeys(train, 1), dict.fromkeys(validation, 0)
        with mock.patch.object(feature_store, "read_table", side_effect=lambda root, name: tables[name]), \
                mock.patch.object(churn, "temporal_validation", fitted):
            with self.assertRaises(ref.ReferenceError) as caught:
                ref.reproduce_ml(record, Path("unused"), train, validation, y_train, y_validation)
        self.assertIn("features_t_prior", str(caught.exception))
        fitted.assert_not_called()


@unittest.skipUnless(BASE, REASON)
class MlRefit(unittest.TestCase):
    """#364 2차 리뷰 — 다시 적합한 ML 의 모든 시도가 중단 검사에 들어가고, 기록에 없는 설정으로 적합하지 않는다."""

    def _tables(self, train, validation):
        import pandas as pd

        return {"features_t_prior": pd.DataFrame({"f": 1.0}, index=list(train)),
                "features_t1": pd.DataFrame({"f": 1.0}, index=list(validation))}

    def _call(self, record, fitted):
        from src.decision import churn, feature_store

        train, validation = tuple(f"C{i:03d}" for i in range(6)), tuple(f"V{i:03d}" for i in range(4))
        tables = self._tables(train, validation)
        with mock.patch.object(feature_store, "read_table", side_effect=lambda root, name: tables[name]), \
                mock.patch.object(churn, "temporal_validation", fitted):
            return ref.reproduce_ml(record, Path("unused"), train, validation,
                                    dict.fromkeys(train, 1), dict.fromkeys(validation, 0))

    def test_every_attempt_is_listed_for_the_leak_check_even_when_not_adopted(self):
        record = _churn_eval(models=[{"name": "hist_gb", "temporal_validation": {"roc_auc": 0.6}}])
        report, score = self._call(record, _refit(1.0, 1.0))
        self.assertEqual((report["status"], score), ("not_reproduced", None))
        scores = ref.ml_attempt_scores(report, "hist_gb")
        self.assertEqual(scores, {"ml_hist_gb_refit_attempt[feature_table]": 1.0,
                                  "ml_hist_gb_refit_attempt[roster_sorted]": 1.0})
        with self.assertRaises(ref.LeakStop):
            ref.leak_check(scores)

    def test_first_attempt_stays_in_the_check_when_the_second_is_adopted(self):
        record = _churn_eval(models=[{"name": "hist_gb", "temporal_validation": {"roc_auc": 0.6}}])
        report, score = self._call(record, _refit(0.99, 0.6))
        self.assertEqual(report["status"], "reproduced")
        self.assertIsNotNone(score)
        scores = ref.ml_attempt_scores(report, "hist_gb")
        self.assertEqual(scores["ml_hist_gb_refit_attempt[feature_table]"], 0.99)
        with self.assertRaises(ref.LeakStop) as caught:
            ref.leak_check(scores)
        self.assertEqual(sorted(caught.exception.offenders), ["ml_hist_gb_refit_attempt[feature_table]"])
        self.assertEqual(ref.ml_attempt_scores({"status": "not_run"}, "hist_gb"), {})

    def test_missing_recorded_settings_withhold_reproduction_instead_of_defaulting(self):
        """비차단 — `best_params` 가 기록에 없으면 `{}` 로 적합해 「재현」이라고 하지 않는다."""
        models = [{"name": "hist_gb", "temporal_validation": {"roc_auc": 0.6}}]
        for missing in ("best_params", "seed"):
            with self.subTest(missing=missing):
                record = _churn_eval(models=models)
                record.pop(missing)
                fitted = _refit(0.6)
                report, score = self._call(record, fitted)
                self.assertEqual((report["status"], score, report["attempts"]), ("withheld", None, []))
                self.assertIn(missing, report["reason"])
                fitted.assert_not_called()
        wrong_type = _churn_eval(models=models, best_params=None)
        self.assertEqual(self._call(wrong_type, _refit(0.6))[0]["status"], "withheld")

    def test_explicit_empty_settings_are_a_record_and_are_refit(self):
        record = _churn_eval(models=[{"name": "hist_gb", "temporal_validation": {"roc_auc": 0.6}}])   # best_params == {}
        fitted = _refit(0.6)
        report, score = self._call(record, fitted)
        self.assertEqual((report["status"], report["params"]), ("reproduced", {}))
        self.assertEqual(fitted.call_count, 1)
        self.assertEqual(len(score), 4)


def _seal(results: Path, store: Path, raw: Path, *, seed=7, **changes) -> dict:
    """실행 기록(run_meta)을 지금 파일의 지문으로 다시 쓴다 — 생산자가 남기는 모양."""
    manifest = json.loads((store / "manifest.json").read_text(encoding="utf-8"))["tables"]
    prints = {}
    for part in sorted((raw / "events").rglob("part-*")):
        stat = part.stat()
        prints[part.relative_to(raw).as_posix()] = [stat.st_size, stat.st_mtime_ns]
    meta = {"run_id": RUN_ID, "seed": seed, "random_seed_observed": [seed], "simulator_versions": ["sim-test"],
            "timeline": {"start": "2026-01-01T00:00:00+09:00", "t1": T1},
            "split_roster": {"status": "ok", "file": "split_roster.csv", "file_sha256": _sha(results / "split_roster.csv"),
                             "origins": {"t_prior": {"status": "ok", "index_time": T_PRIOR},
                                         "t1": {"status": "ok", "index_time": T1}},
                             "inputs": {"verified_run_ids": [EVENT_RUN]},
                             "feature_store": {name: {"status": "ok", "file_sha256": record["file_sha256"]}
                                               for name, record in manifest.items()}},
            "event_read_evidence": {"t1": {"status": "ok", "rejected": 0, "run_id": EVENT_RUN, "fingerprints": prints}},
            "persistence": {"requested": {"load_models": None}}}
    meta.update(changes)
    (results / "run_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return meta


def _write_world(root: Path, *, n_train=48, n_validation=24, skip_day=None, seed=7, label_seed=3):
    """작은 합성 실행 폴더 — 결과 · Feature Store(라벨) · 날짜별 이벤트 · 그 지문을 적은 실행 기록."""
    import numpy as np
    import pandas as pd

    from src.decision import feature_store

    rng = np.random.default_rng(label_seed)
    train = [f"C{i:03d}" for i in range(n_train)]
    validation = [f"C{i:03d}" for i in range(n_train - 8, n_train - 8 + n_validation)]  # 두 기준일에 걸친 고객 포함
    results, store, raw = root / "results", root / "store", root / "raw"
    results.mkdir(parents=True)
    extra = [{"customer_id": "T900", "origin": "t2", "role": "test", "observation_complete": True}]
    _roster(train, validation, extra).to_csv(results / "split_roster.csv", index=False)
    rates = {}
    for name, ids, cutoff in (("labels_t_prior", train, T_PRIOR), ("labels_t1", validation, T1)):
        labels = pd.DataFrame({"churn": rng.integers(0, 2, size=len(ids)).astype(float)},
                              index=pd.Index(ids, name="customer_id"))
        labels.iloc[0, 0], labels.iloc[1, 0] = 0.0, 1.0
        labels.attrs = {"window_days": 42, "index_time": cutoff, "label_window_complete": True,
                        "outcome_observation": {"status": "ok", "run_id": EVENT_RUN}}
        feature_store.write_table(store, name, labels, feature_version=None, cutoff_time=cutoff, kind="label")
        rates[name] = float(labels["churn"].mean())
    churn_eval = _churn_eval(n=n_validation, pos_rate=rates["labels_t1"], models=[
        {"name": "hist_gb", "kind": "proposed",
         "temporal_validation": {"roc_auc": 0.6, "pr_auc": 0.6, "lift_at_20": 1.1, "brier": 0.24, "ece": 0.05,
                                 "n_train": n_train, "n_valid": n_validation,
                                 "pos_rate_train": rates["labels_t_prior"], "pos_rate_valid": rates["labels_t1"]}}])
    (results / "churn_eval.json").write_text(json.dumps(churn_eval), encoding="utf-8")
    kinds = ["session_start", "product_view", "add_to_cart", "purchase", "search"]
    for origin, ids in ((pd.Timestamp(T_PRIOR), train), (pd.Timestamp(T1), validation)):
        for back in (1, 2):
            day = origin - pd.Timedelta(days=back)
            if skip_day == day.strftime("%Y-%m-%d"):
                continue
            rows = [{"customer_id": cid, "event_id": f"{cid}-{day:%m%d}-{j}",
                     "timestamp": (day + pd.Timedelta(hours=1 + j)).isoformat(),
                     "event_type": kinds[(i + j) % len(kinds)], "service_version": None, "customer_version": None,
                     "simulator_version": "sim-test", "random_seed": seed}
                    for i, cid in enumerate(ids) for j in range(1 + (i % 3))]
            folder = raw / "events" / f"date={day:%Y-%m-%d}"
            folder.mkdir(parents=True)
            pd.DataFrame(rows).to_parquet(folder / "part-0000.parquet", index=False)
    _seal(results, store, raw, seed=seed)
    return results, store, raw


def _add_feature_tables(results: Path, store: Path, raw: Path) -> None:
    """ML 재현 경로용 — 명부 고객을 덮는 작은 Feature 표 두 개를 쓰고 실행 기록을 다시 봉한다."""
    import pandas as pd

    from src.decision import feature_store

    roster = pd.read_csv(results / "split_roster.csv")
    for name, origin, cutoff in (("features_t_prior", "t_prior", T_PRIOR), ("features_t1", "t1", T1)):
        ids = roster.loc[(roster["origin"] == origin) & roster["role"].isin(["train", "validation"]), "customer_id"]
        feature_store.write_table(store, name, pd.DataFrame({"f": 1.0}, index=pd.Index(ids, name="customer_id")),
                                  feature_version="features-test", cutoff_time=cutoff)
    _seal(results, store, raw)


def _refit(*aucs):
    """`churn.temporal_validation` 대역 — 부를 때마다 정해 둔 검증 ROC-AUC 와 고객별 점수를 돌려준다."""
    queue = list(aucs)

    def fake(name, params, X, y, seed, prior):
        return {"roc_auc": queue.pop(0), "_predictions": {"score": [0.25 + 0.5 * (i % 2) for i in range(len(X))]}}

    return mock.Mock(side_effect=fake)


def _small_config():
    from src.decision.churn_sequence import load_dl_config

    return replace(load_dl_config(), lookback_days=2, max_events=4, embedding_dim=4, hidden_dim=4, dropout=0.0,
                   max_epochs=3, patience=2, batch_size=8, learning_rate=0.01, cpu_threads=1)


def _evidence(results: Path) -> dict:
    return ref.event_evidence(json.loads((results / "run_meta.json").read_text(encoding="utf-8")))


@unittest.skipUnless(BASE, REASON)
class WindowEvents(unittest.TestCase):
    def test_reads_only_window_days_and_keeps_requested_customers(self):
        import pandas as pd

        with tempfile.TemporaryDirectory() as tmp:
            results, _, raw = _write_world(Path(tmp))
            events = ref.load_window_events(raw, T_PRIOR, 2, ["C000", "C001"], _evidence(results))
            self.assertEqual(set(events["customer_id"]), {"C000", "C001"})
            self.assertEqual(events.attrs["source_files"], 2)
            self.assertTrue((events["timestamp"] < pd.Timestamp(T_PRIOR)).all())
            self.assertEqual(str(events["timestamp"].dt.tz), "Asia/Seoul")

    def test_missing_day_inside_window_stops(self):
        with tempfile.TemporaryDirectory() as tmp:
            results, _, raw = _write_world(Path(tmp), skip_day="2026-03-01")
            with self.assertRaises(ref.ReferenceError) as caught:
                ref.load_window_events(raw, T_PRIOR, 2, ["C000"], _evidence(results))
            self.assertIn("2026-03-01", str(caught.exception))

    def test_timestamp_without_offset_stops(self):
        import pandas as pd

        with tempfile.TemporaryDirectory() as tmp:
            results, store, raw = _write_world(Path(tmp))
            part = raw / "events" / "date=2026-03-02" / "part-0000.parquet"
            frame = pd.read_parquet(part)
            frame.loc[0, "timestamp"] = "2026-03-02T01:00:00"
            frame.to_parquet(part, index=False)
            _seal(results, store, raw)  # 지문은 맞춘다 — 시각 규칙만 본다
            with self.assertRaises(ref.ReferenceError) as caught:
                ref.load_window_events(raw, T_PRIOR, 2, list(frame["customer_id"].unique()), _evidence(results))
            self.assertIn("오프셋", str(caught.exception))


@unittest.skipUnless(BASE, REASON)
class Lineage(unittest.TestCase):
    """#364 리뷰 1 — 명부 · Feature Store · 이벤트가 같은 개발 실행의 것일 때만 읽는다(학습 전에 멈춘다)."""

    def _refused(self, root, results, store, raw, expect):
        out = root / "out"
        with self.assertRaises(ref.ReferenceError) as caught:
            ref.run_reference(results=results, feature_root=store, raw_root=raw, run_id=RUN_ID, out=out,
                              config=_small_config(), reproduce=False, log=lambda *_: None)
        self.assertIn(expect, str(caught.exception))
        self.assertFalse(out.exists())
        self.assertFalse((root / "out.aborted").exists())

    def test_feature_store_of_another_run_stops(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results, _, raw = _write_world(root / "a")
            _, other_store, _ = _write_world(root / "b", label_seed=11)   # 라벨 파일 지문이 다르다
            self._refused(root, results, other_store, raw, "Feature Store")

    def test_events_of_another_world_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results, store, _ = _write_world(root / "a")
            _, _, other_raw = _write_world(root / "b", seed=99)           # 다른 seed 의 이벤트
            self._refused(root, results, store, other_raw, "이벤트")

    def test_swapped_roster_stops(self):
        import pandas as pd

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results, store, raw = _write_world(root / "a")
            roster = pd.read_csv(results / "split_roster.csv")
            roster[~((roster["role"] == "validation") & (roster["customer_id"] == "C063"))].to_csv(
                results / "split_roster.csv", index=False)                # 검증 23명짜리 다른 명부
            self._refused(root, results, store, raw, "명부")

    def test_missing_evidence_stops_instead_of_assuming(self):
        cases = {"명부 파일 지문": lambda m: m["split_roster"].pop("file_sha256"),
                 "표의 지문": lambda m: m["split_roster"]["feature_store"].pop("labels_t1"),
                 "파티션 지문": lambda m: m["event_read_evidence"]["t1"].pop("fingerprints"),
                 "seed": lambda m: m.pop("random_seed_observed"),
                 "확인할 수 없": lambda m: m["persistence"]["requested"].pop("load_models")}
        for expect, damage in cases.items():
            with self.subTest(missing=expect), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                results, store, raw = _write_world(root / "a")
                meta = json.loads((results / "run_meta.json").read_text(encoding="utf-8"))
                damage(meta)
                (results / "run_meta.json").write_text(json.dumps(meta), encoding="utf-8")
                self._refused(root, results, store, raw, expect)

    def test_event_seed_must_match_run_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results, store, raw = _write_world(root / "a")
            _seal(results, store, raw, random_seed_observed=[42])         # 지문은 같지만 기록된 seed 가 다르다
            self._refused(root, results, store, raw, "seed")

    def test_event_files_must_match_partition_evidence_both_ways(self):
        with tempfile.TemporaryDirectory() as tmp:
            results, _, raw = _write_world(Path(tmp))
            evidence, days = _evidence(results), ref.window_dates(T_PRIOR, 2)
            self.assertEqual(len(ref.verify_event_files(raw, evidence, days)), 2)
            folder = raw / "events" / "date=2026-03-02"
            extra = folder / "part-0001.parquet"
            extra.write_bytes((folder / "part-0000.parquet").read_bytes())  # 기록에 없는 파일
            with self.assertRaises(ref.ReferenceError):
                ref.verify_event_files(raw, evidence, days)
            extra.unlink()
            part = folder / "part-0000.parquet"
            stat = part.stat()
            os.utime(part, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))  # 같은 크기 · 다른 수정 시각
            with self.assertRaises(ref.ReferenceError) as caught:
                ref.verify_event_files(raw, evidence, days)
            self.assertIn("지문", str(caught.exception))

    def test_label_table_needs_complete_window_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results, store, raw = _write_world(root / "a")
            manifest_path = store / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["tables"]["labels_t1"]["attrs"]["label_window_complete"] = False
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            self._refused(root, results, store, raw, "라벨 관측 근거")


@unittest.skipUnless(BASE, REASON)
class MlRefitLeakStop(unittest.TestCase):
    """#364 2차 리뷰 반례 — 기록 AUC 0.6 인데 다시 적합한 점수가 0.95 를 넘으면, 채택 여부와 무관하게 결과를 내지 않는다."""

    def _aborts(self, fitted, expected):
        from src.decision import churn, churn_lstm

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results, store, raw = _write_world(root)
            _add_feature_tables(results, store, raw)
            lstm_fit = mock.Mock()
            with mock.patch.object(churn, "temporal_validation", fitted), mock.patch.object(churn_lstm, "fit_lstm", lstm_fit):
                with self.assertRaises(ref.LeakStop) as caught:
                    ref.run_reference(results=results, feature_root=store, raw_root=raw, run_id=RUN_ID, out=root / "out",
                                      config=_small_config(), reproduce=True, log=lambda *_: None)
            self.assertEqual(sorted(caught.exception.offenders), expected)
            lstm_fit.assert_not_called()                                   # LSTM 을 학습하기 전에 멈춘다
            self.assertFalse((root / "out").exists())                      # 보고서 · 예측 · 모델 출력 폴더 없음
            self.assertEqual(sorted(p.name for p in (root / "out.aborted").iterdir()), ["ABORTED.json"])
            aborted = json.loads((root / "out.aborted" / "ABORTED.json").read_text(encoding="utf-8"))
            self.assertEqual(aborted["status"], "aborted_leak_investigation")
            self.assertEqual(sorted(aborted["exceeded"]), expected)
            self.assertEqual([p.name for p in root.iterdir() if p.name.startswith(".")], [])

    def test_unreproduced_refits_over_threshold_abort_with_only_the_abort_record(self):
        self._aborts(_refit(1.0, 1.0), ["ml_hist_gb_refit_attempt[feature_table]", "ml_hist_gb_refit_attempt[roster_sorted]"])

    def test_rejected_first_attempt_over_threshold_aborts_even_if_second_is_adopted(self):
        self._aborts(_refit(0.99, 0.6), ["ml_hist_gb_refit_attempt[feature_table]"])


@unittest.skipUnless(BASE and TORCH, TORCH_REASON if BASE else REASON)
class EndToEnd(unittest.TestCase):
    def _run(self, root, results, store, raw, **changes):
        kwargs = dict(results=results, feature_root=store, raw_root=raw, run_id=RUN_ID, out=root / "out",
                      config=_small_config(), reproduce=False, log=lambda *_: None)
        kwargs.update(changes)
        return ref.run_reference(**kwargs)

    def test_reference_run_writes_report_without_touching_test_role(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results, store, raw = _write_world(root)
            out = root / "out"
            report = self._run(root, results, store, raw)
            self.assertFalse(report["official"])
            self.assertEqual(report["roles_read"], [["t_prior", "train"], ["t1", "validation"]])
            self.assertEqual((report["test_accesses"], report["final_holdout_used"]), (0, False))
            self.assertEqual(report["cohorts"]["train"]["n"], 48)
            self.assertEqual(report["cohorts"]["inner_split"]["n_fit"] + report["cohorts"]["inner_split"]["n_stop"], 48)
            strict, protocol = report["lstm"]["strict"]["42"], report["lstm"]["protocol"]["42"]
            self.assertEqual(strict["n"], 24)
            self.assertEqual(strict["training"]["selection_metric"], "log_loss")
            self.assertEqual(protocol["training"]["selection_metric"], "roc_auc")
            self.assertIn("optimistic", protocol)
            self.assertIsNone(report["difference_lstm_minus_ml"])
            self.assertIsNone(report["ensemble_fixed_mean"])
            self.assertIn("구간 없음", report["verdict"]["basis"])
            self.assertTrue(report["population_check"]["comparable"])
            self.assertEqual(report["lineage"]["roster_sha256"], _sha(results / "split_roster.csv"))
            self.assertEqual(report["lineage"]["event_files_checked"], {"t_prior": 2, "t1": 2})
            self.assertEqual(report["leak_check"]["checked"], ["lstm_protocol_seed42", "lstm_strict_seed42"])
            self.assertEqual(report["inputs"]["rules_hashed_when"], "입력을 읽기 전")
            self.assertIn("다시 적합한 점수", report["ml_reproduction"]["scope"])
            saved = json.loads((out / "dl_reference_comparison.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["primary"]["model"], "lstm_strict_seed42")
            self.assertTrue((out / "models" / "lstm_strict_seed42" / "churn_lstm.pt").is_file())
            header = (out / "validation_predictions.csv").read_text(encoding="utf-8").splitlines()[0]
            self.assertEqual(header, "customer_id,lstm_strict_seed42,lstm_protocol_seed42")
            # t2 test 역할 고객(T900)은 라벨 · 이벤트가 아예 없다 — 읽으려 했다면 여기까지 오지 못한다.
            self.assertNotIn("T900", (out / "validation_predictions.csv").read_text(encoding="utf-8"))
            self.assertEqual([p.name for p in root.iterdir() if p.name.startswith(".")], [])  # staging · 잠금이 남지 않는다

    def test_existing_output_folder_or_loaded_run_stops_before_training(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results, store, raw = _write_world(root)
            (root / "out").mkdir()
            with self.assertRaises(ref.ReferenceError):
                self._run(root, results, store, raw)
            with self.assertRaises(ref.ReferenceError):
                self._run(root, results, store, raw, out=results / "inside")
            (root / "out3.aborted").mkdir()
            with self.assertRaises(ref.ReferenceError):
                self._run(root, results, store, raw, out=root / "out3")
            _seal(results, store, raw, persistence={"requested": {"load_models": "/models/SP-OTHER"}})
            with self.assertRaises(ref.ReferenceError):
                self._run(root, results, store, raw, out=root / "out2")
            self.assertFalse((root / "out2").exists())

    def test_first_seed_must_be_the_config_seed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results, store, raw = _write_world(root)
            with self.assertRaises(ref.ReferenceError):
                self._run(root, results, store, raw, seeds=(43,))

    def test_verdict_is_withheld_when_recorded_population_differs(self):
        """#364 리뷰 2 반례 — 기록된 검증 인원이 25명, 지금 명부는 24명."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results, store, raw = _write_world(root)
            _add_feature_tables(results, store, raw)
            record = json.loads((results / "churn_eval.json").read_text(encoding="utf-8"))
            record["n"] = record["models"][0]["temporal_validation"]["n_valid"] = 25
            (results / "churn_eval.json").write_text(json.dumps(record), encoding="utf-8")
            report = self._run(root, results, store, raw, reproduce=True)
            self.assertEqual(report["verdict"]["text"], "보류")
            self.assertIn("n_valid", report["verdict"]["basis"])
            self.assertFalse(report["population_check"]["comparable"])
            self.assertEqual(report["ml_reproduction"]["status"], "not_run")
            self.assertIsNone(report["difference_lstm_minus_ml"])
            self.assertIsNone(report["point_difference_lstm_minus_ml"])
            self.assertIsNone(report["ensemble_fixed_mean"])

    def test_unreproduced_refits_below_threshold_are_checked_and_reported(self):
        from src.decision import churn

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results, store, raw = _write_world(root)
            _add_feature_tables(results, store, raw)
            with mock.patch.object(churn, "temporal_validation", _refit(0.7, 0.7)):
                report = self._run(root, results, store, raw, reproduce=True)
            self.assertEqual(report["ml_reproduction"]["status"], "not_reproduced")
            self.assertEqual(report["leak_check"]["checked"],
                             ["lstm_protocol_seed42", "lstm_strict_seed42",
                              "ml_hist_gb_refit_attempt[feature_table]", "ml_hist_gb_refit_attempt[roster_sorted]"])
            self.assertEqual(report["leak_check"]["max"], 0.7)
            self.assertIsNone(report["difference_lstm_minus_ml"])
            self.assertIn("구간 없음", report["verdict"]["basis"])

    def test_unreproduced_refits_over_threshold_abort_with_nothing_else_mocked(self):
        """#364 2차 리뷰 반례 그대로 — LSTM 은 실제로 돌 수 있는 상태에서, 기록 0.6 · 다시 적합한 점수 1.0 두 번."""
        from src.decision import churn

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results, store, raw = _write_world(root)
            _add_feature_tables(results, store, raw)
            with mock.patch.object(churn, "temporal_validation", _refit(1.0, 1.0)):
                with self.assertRaises(ref.LeakStop):
                    self._run(root, results, store, raw, reproduce=True)
            self.assertFalse((root / "out").exists())
            self.assertEqual(sorted(p.name for p in (root / "out.aborted").iterdir()), ["ABORTED.json"])

    def test_extra_strict_seed_over_leak_threshold_aborts_without_success_artifacts(self):
        """#364 리뷰 3 반례 — 주 결과 0.5, strict seed 43 이 1.0 이면 결과를 내지 않는다."""
        real, calls = ref.score_metrics, []

        def rigged(y, score):
            calls.append(len(calls))
            metrics = real(y, score)
            metrics["roc_auc"] = 1.0 if len(calls) == 3 else 0.5   # 호출 순서: strict 42 · protocol 42 · strict 43 · …
            return metrics

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results, store, raw = _write_world(root)
            with mock.patch.object(ref, "score_metrics", rigged):
                with self.assertRaises(ref.LeakStop) as caught:
                    self._run(root, results, store, raw, seeds=(42, 43))
            self.assertEqual(sorted(caught.exception.offenders), ["lstm_strict_seed43"])
            self.assertFalse((root / "out").exists())                      # 성공 산출물 없음
            aborted = json.loads((root / "out.aborted" / "ABORTED.json").read_text(encoding="utf-8"))
            self.assertEqual(aborted["status"], "aborted_leak_investigation")
            self.assertEqual(aborted["exceeded"], {"lstm_strict_seed43": 1.0})
            self.assertEqual(sorted(p.name for p in (root / "out.aborted").iterdir()), ["ABORTED.json"])
            self.assertEqual([p.name for p in root.iterdir() if p.name.startswith(".")], [])


if __name__ == "__main__":
    unittest.main()
