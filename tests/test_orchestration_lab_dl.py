"""실험실 딥러닝 이탈 예측(`src/orchestration/lab_dl.py`) — 입력 검증 · 누수 방지 · NotRun 경로 · (torch 가 있으면) 끝까지 돌기.

합성 이벤트만 쓴다. 시뮬레이터 · 정답지 · 저장 모델을 쓰지 않는다. torch 가 없는 환경에서는 학습 함수만 가짜로 바꿔
기준일 · 라벨 · 시퀀스 연결을 검사하고, 실제 학습 시험은 skip 된다(skip 은 통과가 아니다).
"""
from __future__ import annotations

import importlib.util
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

BASE = all(importlib.util.find_spec(x) is not None for x in ("numpy", "pandas", "yaml", "sklearn"))
TORCH = importlib.util.find_spec("torch") is not None
KST = timezone(timedelta(hours=9))
AT = datetime(2026, 6, 1, tzinfo=KST)
WINDOW = 42
LOOKBACK = 14
START = AT - timedelta(days=LOOKBACK + 2 * WINDOW + 2)     # 필요한 과거보다 이틀 길다


def small_config():
    from src.decision.churn_sequence import load_dl_config

    return replace(load_dl_config(), lookback_days=LOOKBACK, max_events=8, embedding_dim=4, hidden_dim=4, dropout=0.0,
                   max_epochs=4, patience=2, batch_size=8, learning_rate=0.01, cpu_threads=1)


def observation(start=START, end=AT):
    return {"start": start, "end": end, "run_id": "fixture-run", "rejected": 0, "read_complete": True,
            "purchase_generated": True, "root": "tests:fixture"}


def synthetic_events(n=24, *, poison=True, single_class=False, treated=()):
    """고객 n 명 — 사흘마다 조회, 짝수 번 고객은 열흘마다 구매(남는 고객), 홀수 번 고객은 처음 2주만 구매(떠나는 고객).

    `poison` 이면 `AT` 이후에 (가) 기존 고객의 구매 (나) 그때 처음 나타나는 고객을 넣는다 — 어느 단계도 보면 안 되는 행이다.
    """
    import pandas as pd

    rows, serial = [], 0

    def add(cid, when, kind, **extra):
        nonlocal serial
        serial += 1
        rows.append({"customer_id": cid, "event_id": f"E{serial:06d}", "timestamp": pd.Timestamp(when),
                     "event_type": kind, "order_id": extra.get("order_id"), "order_amount": extra.get("order_amount"),
                     "treatment_id": extra.get("treatment_id"), "simulator_version": "public-contract-fixture",
                     "random_seed": 7})

    days = (AT - START).days
    for i in range(n):
        cid = f"C{i + 1:08d}"
        stays = (i % 2 == 0) and not single_class
        for day in range(0, days, 3):
            add(cid, START + timedelta(days=day, hours=1 + i % 5), "product_view",
                treatment_id="T2" if cid in treated and START + timedelta(days=day) >= AT - timedelta(days=2 * WINDOW) else None)
        for day in range(1, days, 10):
            if stays or day < 14:
                add(cid, START + timedelta(days=day, hours=2), "purchase", order_id=f"O-{cid}-{day}", order_amount=10000)
        if poison:
            add(cid, AT + timedelta(days=1), "purchase", order_id=f"O-{cid}-late", order_amount=99999)
    if poison:
        add("C99999999", AT + timedelta(hours=3), "product_view")
    frame = pd.DataFrame.from_records(rows)
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True).dt.tz_convert("Asia/Seoul")
    frame["order_amount"] = frame["order_amount"].astype("Int64")
    return frame


def fake_training():
    return {"best_epoch": 1, "epochs_run": 1, "stop_reason": "max_epochs", "torch": "fake", "device": "cpu",
            "history": [{"epoch": 1, "validation_roc_auc": 0.5}]}


class Spies:
    """시퀀스 생성기 · 라벨 함수가 실제로 받은 frame 을 적어 둔다. 학습 함수는 가짜다(torch 없이 돈다)."""

    def __init__(self):
        import pandas as pd
        from src.decision import churn_sequence
        from src.decision.features import sprint_table

        self.sequence_calls, self.label_calls, self.fit_calls = [], [], []
        build_sequences, build_outcomes = churn_sequence.build_event_sequences, sprint_table.build_outcomes

        def sequences(events, customers, index_time, **kwargs):
            self.sequence_calls.append({"origin": pd.Timestamp(index_time), "min": events["timestamp"].min(),
                                        "max": events["timestamp"].max(), "ids": list(customers)})
            return build_sequences(events, customers, index_time, **kwargs)

        def outcomes(events, index_time, window_days=42, **kwargs):
            self.label_calls.append({"origin": pd.Timestamp(index_time), "max": events["timestamp"].max(),
                                     "window_days": window_days})
            return build_outcomes(events, index_time, window_days=window_days, **kwargs)

        def fit(train, train_labels, validation, validation_labels, *, config=None):
            self.fit_calls.append({"train_at": train.metadata["index_time"], "validation_at": validation.metadata["index_time"],
                                   "seed": config.seed, "n_train": len(train.ids), "n_validation": len(validation.ids)})
            return SimpleNamespace(training=fake_training(), config=config)

        self.patches = [
            mock.patch("src.orchestration.lab_dl.importlib.util.find_spec", return_value=object()),
            mock.patch("src.decision.churn_sequence.build_event_sequences", side_effect=sequences),
            mock.patch("src.decision.features.sprint_table.build_outcomes", side_effect=outcomes),
            mock.patch("src.decision.churn_lstm.fit_lstm", side_effect=fit),
            mock.patch("src.decision.churn_lstm.refit_lstm", side_effect=lambda batch, labels, selected: selected),
            mock.patch("src.decision.churn_lstm.predict_lstm",
                       side_effect=lambda model, batch: pd.Series(0.5, index=pd.Index(batch.ids, name="customer_id"))),
        ]

    def __enter__(self):
        for patch in self.patches:
            patch.start()
        return self

    def __exit__(self, *exc):
        for patch in reversed(self.patches):
            patch.stop()


@unittest.skipUnless(BASE, "BLOCKED: numpy/pandas/PyYAML/scikit-learn required")
class TestPlanAndGuards(unittest.TestCase):
    def test_training_plan_orders_inputs_before_label_windows(self):
        from src.orchestration.lab_dl import training_plan

        plan = training_plan(AT, WINDOW, 180)
        self.assertEqual(plan["fit_at"], AT - timedelta(days=84))
        self.assertEqual(plan["select_at"], AT - timedelta(days=42))
        self.assertEqual(plan["fit_label_end"], plan["select_at"])          # 학습 라벨 창이 선택 기준일에서 끝난다
        self.assertEqual(plan["select_label_end"], plan["predict_at"])      # 선택 라벨 창이 예측 기준일에서 끝난다 — 그 뒤를 보지 않는다
        self.assertEqual(plan["history_needed_from"], AT - timedelta(days=180 + 84))
        for origin, start in (("fit_at", "fit_input_start"), ("select_at", "select_input_start"), ("predict_at", "predict_input_start")):
            self.assertLess(plan[start], plan[origin])

    def test_input_validation(self):
        from src.orchestration.lab_dl import lstm_churn_scores

        events = synthetic_events(4, poison=False)
        with self.assertRaises(ValueError):                                   # 시간대 없는 기준일
            lstm_churn_scores(events, AT.replace(tzinfo=None), seed=1, observation=observation())
        with self.assertRaises(TypeError):
            lstm_churn_scores(events, "2026-06-01", seed=1, observation=observation())
        for seed in (-1, 2 ** 32, 1.5, True, None):
            with self.subTest(seed=seed), self.assertRaises(ValueError):
                lstm_churn_scores(events, AT, seed=seed, observation=observation())
        for days in (0, -42, 42.0, True):
            with self.subTest(window_days=days), self.assertRaises(ValueError):
                lstm_churn_scores(events, AT, seed=1, window_days=days, observation=observation())

    def test_not_run_paths_carry_a_reason(self):
        from src.orchestration.lab_dl import lstm_churn_scores
        from src.orchestration.run_sprint import NotRun

        events = synthetic_events(6, poison=False)
        with self.assertRaisesRegex(NotRun, "42일"):                           # 기존 학습 절차의 라벨 창 고정
            lstm_churn_scores(events, AT, seed=1, window_days=28, observation=observation())
        with mock.patch("src.orchestration.lab_dl.importlib.util.find_spec", return_value=None):
            with self.assertRaisesRegex(NotRun, "torch"):
                lstm_churn_scores(events, AT, seed=1, observation=observation())
        with mock.patch("src.orchestration.lab_dl.importlib.util.find_spec", return_value=object()):
            with self.assertRaisesRegex(NotRun, "관측 근거"):
                lstm_churn_scores(events, AT, seed=1, observation=None)
            with self.assertRaisesRegex(NotRun, "run_id"):
                lstm_churn_scores(events, AT, seed=1, observation={**observation(), "run_id": ""})
            # 과거가 lookback + 2w 보다 하루 짧다 — 2w 만 있는 경우도 여기서 걸린다
            short = observation(start=AT - timedelta(days=LOOKBACK + 2 * WINDOW - 1))
            with self.assertRaisesRegex(NotRun, "과거가 짧다"):
                lstm_churn_scores(events, AT, seed=1, observation=short, config=small_config())
            only_labels = observation(start=AT - timedelta(days=2 * WINDOW))
            with self.assertRaisesRegex(NotRun, "과거가 짧다"):
                lstm_churn_scores(events, AT, seed=1, observation=only_labels, config=small_config())
            # 라벨 관측 근거가 창을 덮지 못하면 build_outcomes 가 거부한다 — 다른 정의로 대신하지 않는다
            unread = {**observation(), "read_complete": False}
            with self.assertRaisesRegex(NotRun, "라벨 또는 입력"):
                lstm_churn_scores(events, AT, seed=1, observation=unread, config=small_config())

    def test_single_class_labels_are_not_run_not_a_constant_model(self):
        from src.orchestration.lab_dl import lstm_churn_scores
        from src.orchestration.run_sprint import NotRun

        events = synthetic_events(6, poison=False, single_class=True)
        with mock.patch("src.orchestration.lab_dl.importlib.util.find_spec", return_value=object()):
            with self.assertRaisesRegex(NotRun, "two classes"):
                lstm_churn_scores(events, AT, seed=1, observation=observation(), config=small_config())


@unittest.skipUnless(BASE, "BLOCKED: numpy/pandas/PyYAML/scikit-learn required")
class TestNoLeakage(unittest.TestCase):
    def run_with_spies(self, events, **kwargs):
        from src.orchestration.lab_dl import lstm_churn_scores

        with Spies() as spies:
            scores, info = lstm_churn_scores(events, AT, seed=5, observation=observation(), config=small_config(), **kwargs)
        return scores, info, spies

    def test_no_stage_receives_events_at_or_after_the_prediction_time(self):
        import pandas as pd

        scores, info, spies = self.run_with_spies(synthetic_events(12))
        at = pd.Timestamp(AT)
        self.assertEqual(len(spies.label_calls), 2)
        self.assertEqual(len(spies.sequence_calls), 3)
        for call in spies.label_calls:
            self.assertLess(call["max"], at)                                  # 라벨 함수도 AT 이후를 받지 않는다
            self.assertLessEqual(call["origin"] + pd.Timedelta(days=call["window_days"]), at)
        for call in spies.sequence_calls:
            self.assertLess(call["max"], call["origin"])                      # 입력의 가장 늦은 시각 < 그 기준일(= 라벨 창 시작)
            self.assertGreaterEqual(call["min"], call["origin"] - pd.Timedelta(days=LOOKBACK))
        origins = sorted(call["origin"] for call in spies.sequence_calls)
        self.assertEqual(origins, [at - pd.Timedelta(days=84), at - pd.Timedelta(days=42), at])
        self.assertNotIn("C99999999", scores.index)                           # AT 뒤에 처음 나타난 고객은 대상이 아니다
        self.assertEqual(len(scores), 12)
        self.assertEqual(info["n_scored"], 12)

    def test_training_origin_precedes_selection_and_seed_is_the_callers(self):
        scores, info, spies = self.run_with_spies(synthetic_events(12))
        (fit,) = spies.fit_calls
        self.assertEqual(fit["train_at"], (AT - timedelta(days=84)).isoformat())
        self.assertEqual(fit["validation_at"], (AT - timedelta(days=42)).isoformat())
        self.assertEqual(fit["seed"], 5)
        self.assertEqual(info["seed"], 5)
        self.assertEqual(info["config"]["seed"], 5)
        self.assertEqual(info["origins"]["fit_label_end"], info["origins"]["select_at"])

    def test_poisoned_future_rows_do_not_change_anything(self):
        clean, clean_info, _ = self.run_with_spies(synthetic_events(12, poison=False))
        dirty, dirty_info, _ = self.run_with_spies(synthetic_events(12, poison=True))
        self.assertEqual(list(clean.index), list(dirty.index))
        for key in ("n_fit", "positive_rate_fit", "n_select", "positive_rate_select", "n_scored", "origins"):
            self.assertEqual(clean_info[key], dirty_info[key], key)

    def test_info_states_the_limits(self):
        treated = ("C00000001", "C00000002", "C00000003")
        _, info, _ = self.run_with_spies(synthetic_events(12, treated=treated))
        self.assertEqual(info["status"], "ok")
        self.assertEqual(info["model"], "lstm-event-v1")
        self.assertEqual(info["treated_in_label_windows"], 3)                 # 라벨 창 안에 처치 표시가 있는 고객 수
        self.assertIn("처치", info["note"])
        self.assertIn("낙관", info["validation_note"])
        self.assertEqual(info["validation_roc_auc"], 0.5)
        self.assertNotIn("alpha_grid", info["config"])
        self.assertEqual(set(info["seconds"]), {"sequences_and_labels", "fit_and_refit", "predict", "total"})
        self.assertAlmostEqual(info["positive_rate_fit"], 0.5)                # 떠나는 고객이 절반 — 0 으로 채운 값이 아니다


@unittest.skipUnless(BASE and TORCH, "BLOCKED: optional torch required (requirements-ml.txt) — 실제 학습 시험은 돌지 않았다")
class TestEndToEndWithTorch(unittest.TestCase):
    def test_fit_and_predict_run_to_the_end_on_synthetic_history(self):
        import numpy as np

        from src.orchestration.lab_dl import lstm_churn_scores

        events = synthetic_events(24)
        scores, info = lstm_churn_scores(events, AT, seed=3, observation=observation(), config=small_config())
        self.assertEqual(len(scores), 24)
        self.assertTrue(np.isfinite(scores.to_numpy()).all())
        self.assertTrue(((scores >= 0) & (scores <= 1)).all())
        self.assertEqual(info["n_fit"], 24)
        self.assertIsNotNone(info["validation_roc_auc"])
        self.assertGreaterEqual(info["best_epoch"], 1)
        again, _ = lstm_churn_scores(events, AT, seed=3, observation=observation(), config=small_config())
        np.testing.assert_allclose(scores.to_numpy(), again.to_numpy(), rtol=0, atol=1e-6)   # 같은 seed · 같은 입력 → 같은 예측


if __name__ == "__main__":
    unittest.main()
