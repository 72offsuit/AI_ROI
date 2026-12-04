"""`scripts/dl_reference_comparison.py` — 개발 세계 검증 구간의 LSTM 대 ML 참고 비교(#218).

실제 실행 결과 · 시뮬레이터 · 정답지를 쓰지 않는다. 손으로 만든 작은 명부 · 라벨 · 이벤트로 분기만 확인한다.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from dataclasses import replace
from importlib.util import find_spec
from pathlib import Path

BASE = all(find_spec(m) for m in ("numpy", "pandas", "yaml", "sklearn", "pyarrow", "scipy"))
TORCH = find_spec("torch") is not None
REASON = "BLOCKED: numpy/pandas/PyYAML/scikit-learn/pyarrow/scipy 미설치"
TORCH_REASON = "BLOCKED: 선택 의존성 torch 없음 (requirements-ml.txt, CI 비대상)"

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "dl_reference_comparison.py"
RUN_ID = "SP-TEST-0001"
T_PRIOR, T1 = "2026-03-03T00:00:00+09:00", "2026-04-14T00:00:00+09:00"


def _load():
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    spec = importlib.util.spec_from_file_location("dl_reference_comparison", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ref = _load()


def _roster(train, validation, extra=()):
    import pandas as pd

    rows = [{"customer_id": c, "origin": "t_prior", "role": "train", "observation_complete": True} for c in train]
    rows += [{"customer_id": c, "origin": "t1", "role": "validation", "observation_complete": True} for c in validation]
    rows += list(extra)
    return pd.DataFrame(rows)


def _run_meta(**changes):
    meta = {"run_id": RUN_ID, "seed": 7,
            "timeline": {"start": "2026-01-01T00:00:00+09:00", "t1": T1},
            "split_roster": {"origins": {"t_prior": {"index_time": T_PRIOR}}},
            "event_read_evidence": {"t1": {"status": "ok", "rejected": 0, "run_id": "SR-TEST-0001"}},
            "persistence": {"requested": {"load_models": None}}}
    meta.update(changes)
    return meta


class Guards(unittest.TestCase):
    def test_loaded_model_run_is_refused(self):
        meta = _run_meta(persistence={"requested": {"load_models": "/models/SP-OTHER"}})
        with self.assertRaises(ref.ReferenceError) as caught:
            ref.guard_development_run(meta, RUN_ID)
        self.assertIn("불러온 모델", str(caught.exception))

    def test_run_id_must_match(self):
        with self.assertRaises(ref.ReferenceError):
            ref.guard_development_run(_run_meta(), "SP-OTHER")
        ref.guard_development_run(_run_meta(), RUN_ID)

    def test_verdict_uses_interval_when_available(self):
        self.assertEqual(ref.verdict({"ci95": [-0.03, -0.01]}, -0.02)["text"], "ML 이 높다")
        self.assertEqual(ref.verdict({"ci95": [0.01, 0.03]}, 0.02)["text"], "LSTM 이 높다")
        self.assertEqual(ref.verdict({"ci95": [-0.01, 0.01]}, 0.004)["text"], "구분되지 않는다")

    def test_verdict_without_interval_uses_fixed_band(self):
        self.assertEqual(ref.verdict(None, -0.0051)["text"], "ML 이 높다")
        self.assertEqual(ref.verdict(None, 0.004)["text"], "비슷하다")
        self.assertEqual(ref.verdict(None, 0.006)["text"], "LSTM 이 높다")
        self.assertIn("구간 없음", ref.verdict(None, 0.0)["basis"])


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


def _write_world(root: Path, *, n_train=48, n_validation=24, skip_day=None):
    """작은 합성 실행 폴더 — 결과 · Feature Store(라벨) · 날짜별 이벤트."""
    import numpy as np
    import pandas as pd

    from src.decision import feature_store

    rng = np.random.default_rng(3)
    train = [f"C{i:03d}" for i in range(n_train)]
    validation = [f"C{i:03d}" for i in range(n_train - 8, n_train - 8 + n_validation)]  # 두 기준일에 걸친 고객 포함
    results, store, raw = root / "results", root / "store", root / "raw"
    results.mkdir()
    extra = [{"customer_id": "T900", "origin": "t2", "role": "test", "observation_complete": True}]
    _roster(train, validation, extra).to_csv(results / "split_roster.csv", index=False)
    (results / "run_meta.json").write_text(json.dumps(_run_meta()), encoding="utf-8")
    churn_eval = {"best_proposed": "hist_gb", "best_params": {}, "seed": 42, "pos_rate": None,
                  "models": [{"name": "hist_gb", "kind": "proposed",
                              "temporal_validation": {"roc_auc": 0.6, "pr_auc": 0.6, "lift_at_20": 1.1, "brier": 0.24,
                                                      "ece": 0.05, "n_train": n_train, "n_valid": n_validation}}]}
    (results / "churn_eval.json").write_text(json.dumps(churn_eval), encoding="utf-8")
    for name, ids, cutoff in (("labels_t_prior", train, T_PRIOR), ("labels_t1", validation, T1)):
        labels = pd.DataFrame({"churn": rng.integers(0, 2, size=len(ids)).astype(float)},
                              index=pd.Index(ids, name="customer_id"))
        labels.iloc[0, 0], labels.iloc[1, 0] = 0.0, 1.0
        feature_store.write_table(store, name, labels, feature_version=None, cutoff_time=cutoff, kind="label")
    kinds = ["session_start", "product_view", "add_to_cart", "purchase", "search"]
    for origin, ids in ((pd.Timestamp(T_PRIOR), train), (pd.Timestamp(T1), validation)):
        for back in (1, 2):
            day = origin - pd.Timedelta(days=back)
            if skip_day == day.strftime("%Y-%m-%d"):
                continue
            rows = [{"customer_id": cid, "event_id": f"{cid}-{day:%m%d}-{j}",
                     "timestamp": (day + pd.Timedelta(hours=1 + j)).isoformat(),
                     "event_type": kinds[(i + j) % len(kinds)], "service_version": None, "customer_version": None,
                     "simulator_version": "sim-test", "random_seed": 7}
                    for i, cid in enumerate(ids) for j in range(1 + (i % 3))]
            folder = raw / "events" / f"date={day:%Y-%m-%d}"
            folder.mkdir(parents=True)
            pd.DataFrame(rows).to_parquet(folder / "part-0000.parquet", index=False)
    return results, store, raw


def _small_config():
    from src.decision.churn_sequence import load_dl_config

    return replace(load_dl_config(), lookback_days=2, max_events=4, embedding_dim=4, hidden_dim=4, dropout=0.0,
                   max_epochs=3, patience=2, batch_size=8, learning_rate=0.01, cpu_threads=1)


@unittest.skipUnless(BASE, REASON)
class WindowEvents(unittest.TestCase):
    def test_reads_only_window_days_and_keeps_requested_customers(self):
        import pandas as pd

        with tempfile.TemporaryDirectory() as tmp:
            _, _, raw = _write_world(Path(tmp))
            events = ref.load_window_events(raw, T_PRIOR, 2, ["C000", "C001"])
            self.assertEqual(set(events["customer_id"]), {"C000", "C001"})
            self.assertEqual(events.attrs["source_files"], 2)
            self.assertTrue((events["timestamp"] < pd.Timestamp(T_PRIOR)).all())
            self.assertEqual(str(events["timestamp"].dt.tz), "Asia/Seoul")

    def test_missing_day_inside_window_stops(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, _, raw = _write_world(Path(tmp), skip_day="2026-03-01")
            with self.assertRaises(ref.ReferenceError) as caught:
                ref.load_window_events(raw, T_PRIOR, 2, ["C000"])
            self.assertIn("2026-03-01", str(caught.exception))

    def test_timestamp_without_offset_stops(self):
        import pandas as pd

        with tempfile.TemporaryDirectory() as tmp:
            _, _, raw = _write_world(Path(tmp))
            part = raw / "events" / "date=2026-03-02" / "part-0000.parquet"
            frame = pd.read_parquet(part)
            frame.loc[0, "timestamp"] = "2026-03-02T01:00:00"
            frame.to_parquet(part, index=False)
            with self.assertRaises(ref.ReferenceError):
                ref.load_window_events(raw, T_PRIOR, 2, list(frame["customer_id"].unique()))


@unittest.skipUnless(BASE and TORCH, TORCH_REASON if BASE else REASON)
class EndToEnd(unittest.TestCase):
    def test_reference_run_writes_report_without_touching_test_role(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results, store, raw = _write_world(root)
            out = root / "out"
            report = ref.run_reference(results=results, feature_root=store, raw_root=raw, run_id=RUN_ID, out=out,
                                       config=_small_config(), reproduce=False, log=lambda *_: None)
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
            saved = json.loads((out / "dl_reference_comparison.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["primary"]["model"], "lstm_strict_seed42")
            self.assertTrue((out / "models" / "lstm_strict_seed42" / "churn_lstm.pt").is_file())
            header = (out / "validation_predictions.csv").read_text(encoding="utf-8").splitlines()[0]
            self.assertEqual(header, "customer_id,lstm_strict_seed42,lstm_protocol_seed42")
            # t2 test 역할 고객(T900)은 라벨 · 이벤트가 아예 없다 — 읽으려 했다면 여기까지 오지 못한다.
            self.assertNotIn("T900", (out / "validation_predictions.csv").read_text(encoding="utf-8"))

    def test_existing_output_folder_or_loaded_run_stops_before_training(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results, store, raw = _write_world(root)
            (root / "out").mkdir()
            kwargs = dict(results=results, feature_root=store, raw_root=raw, run_id=RUN_ID,
                          config=_small_config(), reproduce=False, log=lambda *_: None)
            with self.assertRaises(ref.ReferenceError):
                ref.run_reference(out=root / "out", **kwargs)
            with self.assertRaises(ref.ReferenceError):
                ref.run_reference(out=results / "inside", **kwargs)
            meta = _run_meta(persistence={"requested": {"load_models": "/models/SP-OTHER"}})
            (results / "run_meta.json").write_text(json.dumps(meta), encoding="utf-8")
            with self.assertRaises(ref.ReferenceError):
                ref.run_reference(out=root / "out2", **kwargs)
            self.assertFalse((root / "out2").exists())

    def test_first_seed_must_be_the_config_seed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results, store, raw = _write_world(root)
            with self.assertRaises(ref.ReferenceError):
                ref.run_reference(results=results, feature_root=store, raw_root=raw, run_id=RUN_ID, out=root / "out",
                                  config=_small_config(), seeds=(43,), reproduce=False, log=lambda *_: None)


if __name__ == "__main__":
    unittest.main()
