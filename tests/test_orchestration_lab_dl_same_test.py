"""처음 보는 세계에서의 ML · LSTM 같은 시험 비교(`src/orchestration/lab_dl_same_test.py`) — 시뮬레이터 없이 검사한다.

무엇을 붙잡는가
  - 예측은 **결과보다 먼저** 굳힌다 — 이미 시간을 보낸 세계에서는 예측 단계를 거절한다.
  - 평가는 기준일 뒤 「처치 없는 진행 한 번」이 있는 세계에서만 한다. 처치를 적용했거나, 진행을 여러 번 했거나, 창보다 짧으면 거절한다.
  - 굳힌 예측을 고치면(값 · 고객 · 순서가 아닌 내용) 지문이 달라져 평가가 거절된다.
  - 가르는 규칙은 구간의 부호뿐이다. ROC-AUC 가 0.95 를 넘으면 결과를 내지 않는다.
  - 한 목적지에 한 번 — 결과 폴더나 예약 기록이 있으면 다시 읽지 않는다.
  - 이 모듈은 봉인한 평가 경로 · 저장 모델 쓰기 · 학습 함수 · 본선을 바꾸는 호출을 쓰지 않는다(AST 로 고정).
"""

from __future__ import annotations

import ast
import importlib.util
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from src.measurement.timeparse import parse_datetime
from src.orchestration import lab_dl_same_test as st

HAS_DEPS = all(importlib.util.find_spec(name) is not None for name in ("numpy", "pandas", "sklearn", "scipy"))
REASON = "numpy · pandas · scikit-learn · scipy 가 없다 — 의존성 없는 잡에서는 건너뛴다"
KST = timezone(timedelta(hours=9))
START = datetime(2025, 1, 1, tzinfo=KST)
READY = START + timedelta(days=312)
SOURCE = Path(st.__file__).read_text(encoding="utf-8")


def world(advances: list[tuple[int, int, str | None]] | None = None, *, status: str = "ready", extra: list[dict] | None = None) -> dict:
    steps: list[dict] = [{"index": 0, "kind": "create", "at": START.isoformat(), "end": READY.isoformat(), "days": 312}]
    now = READY
    for at, days, strategy in advances or []:
        begin = READY + timedelta(days=at)
        steps.append({"index": len(steps), "kind": "advance", "at": begin.isoformat(), "end": (begin + timedelta(days=days)).isoformat(),
                      "days": days, "applied": {"id": strategy}})
        now = max(now, begin + timedelta(days=days))
    steps.extend(extra or [])
    return {"status": status, "steps": steps, "timeline": {"start": START.isoformat(), "now": now.isoformat()},
            "state": {"main_run_id": "run-main"}, "config": {"num_customers": 8, "seed": 1, "warmup_days": 312}}


class OrderOfEvents(unittest.TestCase):
    def test_fresh_world_gives_its_now_as_index_time(self):
        self.assertEqual(st.require_fresh(world()), READY.isoformat())

    def test_predict_is_refused_once_the_world_has_moved(self):
        for moved in (world([(0, 42, None)]), world(extra=[{"kind": "compare"}]), world(status="creating")):
            with self.assertRaises(st.SameTestError):
                st.require_fresh(moved)

    def test_evaluate_needs_exactly_one_untreated_advance_from_the_index_time(self):
        st.require_one_untreated_advance(world([(0, 42, None)]), READY.isoformat())
        st.require_one_untreated_advance(world([(0, 60, "S0")]), READY.isoformat())
        refused = {
            "아직 진행하지 않았다": world(),
            "처치를 적용했다": world([(0, 42, "S3")]),
            "창보다 짧다": world([(0, 41, None)]),
            "두 번 진행했다": world([(0, 42, None), (42, 42, None)]),
            "다른 날에서 진행했다": world([(1, 42, None)]),
            "비교 단계가 끼었다": world([(0, 42, None)], extra=[{"kind": "compare"}]),
        }
        for why, case in refused.items():
            with self.subTest(why), self.assertRaises(st.SameTestError):
                st.require_one_untreated_advance(case, READY.isoformat())


class FrozenPredictions(unittest.TestCase):
    def test_fingerprint_ignores_row_order_but_not_content(self):
        base = st.fingerprint(["a", "b", "c"], [0.1, 0.2, 0.3])
        self.assertEqual(base, st.fingerprint(["c", "a", "b"], [0.3, 0.1, 0.2]))
        self.assertNotEqual(base, st.fingerprint(["a", "b", "c"], [0.1, 0.2, 0.31]))
        self.assertNotEqual(base, st.fingerprint(["a", "b", "d"], [0.1, 0.2, 0.3]))

    def test_fingerprint_refuses_bad_input(self):
        for ids, values in ((["a", "a"], [0.1, 0.2]), (["a"], [0.1, 0.2]), (["a"], [float("nan")]), (["a"], [1.2])):
            with self.assertRaises(st.SameTestError):
                st.fingerprint(ids, values)


class FixedRule(unittest.TestCase):
    def test_verdict_reads_only_the_sign_of_the_interval(self):
        self.assertEqual(st.verdict([-0.10, -0.01]), "지금 모델이 높다")
        self.assertEqual(st.verdict([0.01, 0.10]), "LSTM 이 높다")
        self.assertEqual(st.verdict([-0.02, 0.03]), "구분되지 않는다")
        self.assertEqual(st.verdict([-0.02, 0.0]), "구분되지 않는다")
        self.assertTrue(st.verdict(None).startswith("판정 보류"))

    def test_leak_stop_fires_above_the_fixed_threshold(self):
        self.assertIsNone(st.leak_stop({"ml": 0.86, "lstm": 0.77, "mean": 0.95}))
        self.assertIn("누수", st.leak_stop({"ml": 0.951, "lstm": 0.77}))

    def test_constants_are_the_registered_ones(self):
        self.assertEqual((st.WINDOW_DAYS, st.LSTM_SEED, st.MEAN_WEIGHT, st.LEAK_AUC, st.TOP_SHARE), (42, 42, 0.5, 0.95, 0.2))


class StaysOutsideTheSealedPath(unittest.TestCase):
    """봉인한 평가 · 저장 모델 쓰기 · 학습 · 본선 변경을 코드가 부르지 않는다 — 문서가 아니라 AST 로 본다."""

    ALLOWED_IMPORTS = {"__future__", "argparse", "hashlib", "json", "math", "sys", "datetime", "pathlib", "typing", "types",
                       "numpy", "pandas", "sklearn.metrics", "src.measurement.timeparse", "src.decision", "src.decision.churn_artifacts",
                       "src.orchestration"}
    ALLOWED_FROM_PACKAGES = {"src.decision": {"churn"}, "src.orchestration": {"lab", "lab_dl", "run_sprint"},
                             "src.decision.churn_artifacts": {"atomic_artifact_directory", "claim_evaluation"}}
    FORBIDDEN_NAMES = {"apply_treatment", "advance", "cmd_advance", "cmd_create", "cmd_compare", "save_state", "save_lstm", "save_model",
                       "fit_lstm", "refit_lstm", "fit", "fit_gru", "train", "dump", "evaluate_common_test", "evaluate_ml004", "snapshot",
                       "restore", "branch"}
    FORBIDDEN_TEXT = ("gate4", "gate2-baseline", "gate3", "data/hidden", "ground_truth", "src.simulator", "src.diagnostics",
                      "final_evaluation", "evaluate_ml004", "20260910", "20260911")

    def setUp(self):
        self.tree = ast.parse(SOURCE)

    def test_imports_are_on_the_allow_list(self):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name, self.ALLOWED_IMPORTS, alias.name)
            elif isinstance(node, ast.ImportFrom):
                self.assertIn(node.module, self.ALLOWED_IMPORTS, node.module)
                allowed = self.ALLOWED_FROM_PACKAGES.get(node.module)
                if allowed is not None:
                    self.assertLessEqual({alias.name for alias in node.names}, allowed, node.module)

    def test_no_forbidden_call(self):
        called = set()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Call):
                target = node.func
                called.add(target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", ""))
        self.assertEqual(called & self.FORBIDDEN_NAMES, set())

    def test_code_strings_do_not_name_sealed_places(self):
        docstrings = {id(node.body[0].value) for node in ast.walk(self.tree)
                      if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and node.body
                      and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)}
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
                for word in self.FORBIDDEN_TEXT:
                    self.assertNotIn(word, node.value)

    def test_the_only_write_is_inside_the_given_output_folders(self):
        writes = [node for node in ast.walk(self.tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                  and node.func.attr in {"write_text", "to_csv", "write_bytes", "mkdir", "open", "unlink", "rename", "rmtree"}]
        for node in writes:
            owner = node.func.value
            self.assertTrue(isinstance(owner, ast.BinOp) and isinstance(owner.left, ast.Name) and owner.left.id == "staging"
                            or (node.func.attr == "to_csv" and isinstance(node.args[0], ast.BinOp)
                                and getattr(node.args[0].left, "id", None) == "staging"), ast.dump(node)[:200])


@unittest.skipUnless(HAS_DEPS, REASON)
class EvaluateOnce(unittest.TestCase):
    """평가 단계를 가짜 세계로 끝까지 돌린다 — 라벨은 여기서 만든 가짜다(실제 세계의 결과를 읽지 않는다)."""

    def setUp(self):
        import numpy as np
        import pandas as pd

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        rng = np.random.default_rng(3)
        n = 400
        self.ids = [f"c{i:04d}" for i in range(n)]
        self.y = (rng.random(n) < 0.4).astype(int)
        noise = rng.normal(0, 1, n)
        self.ml = 1 / (1 + np.exp(-(1.6 * (self.y - 0.4) + noise)))                 # 꽤 맞는 점수
        self.dl = 1 / (1 + np.exp(-(0.2 * (self.y - 0.4) + rng.normal(0, 1, n))))   # 거의 못 맞는 점수
        self.index_time = READY.isoformat()
        self.labels = pd.DataFrame({"churn": self.y.astype(float)}, index=pd.Index(self.ids, name="customer_id"))
        self.events = pd.DataFrame({"customer_id": self.ids, "timestamp": [pd.Timestamp(READY + timedelta(days=1))] * n})

    def _predictions(self, ml=None, dl=None, name: str = "pred") -> Path:
        import pandas as pd

        ml = self.ml if ml is None else ml
        dl = self.dl if dl is None else dl
        folder = self.root / name
        folder.mkdir()
        frame = pd.DataFrame({"customer_id": self.ids, "ml": ml, "lstm": dl})
        frame.to_csv(folder / "predictions.csv", index=False)
        # 지문은 **메모리의 값**으로 만든다 — 파일을 되읽을 때 끝자리가 달라지면 평가가 거절돼 이 시험들이 깨진다.
        receipt = {"world_id": "W-test", "index_time": self.index_time, "created_at": "2026-12-10T00:00:00+09:00",
                   "fingerprints": st.fingerprints(frame)}
        (folder / "receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
        return folder

    def _run(self, predictions: Path, out: Path, world_record: dict | None = None, labels=None):
        from types import SimpleNamespace

        labels = self.labels if labels is None else labels
        fake_lab = SimpleNamespace(LAB="lab-test", now_iso=lambda: "2026-12-10T00:00:00+09:00",
                                   parse_stamp=parse_datetime)
        fake_rs = SimpleNamespace(decision_fn=lambda name: (lambda events, at, window_days, observation: labels))
        context = (fake_lab, fake_rs, self.events, READY + timedelta(days=42), {"start": START, "end": READY, "run_id": "run-main"})
        record = world([(0, 42, None)]) if world_record is None else world_record
        with mock.patch.object(st, "_context", return_value=context), \
                mock.patch("src.orchestration.lab.read_world", return_value=record):
            return st.evaluate("W-test", predictions, out)

    def test_file_round_trip_keeps_every_digit(self):
        """실제로 났던 결함 — 기본 CSV 파서는 소수 끝자리를 바꿔, 굳힌 예측이 「고친 예측」으로 거절됐다(2026-12-10)."""
        import numpy as np
        import pandas as pd

        rng = np.random.default_rng(11)
        awkward = rng.random(5000).astype("float32").astype(float)          # LSTM 출력처럼 float32 에서 온 값
        ids = [f"k{i:05d}" for i in range(len(awkward))]
        frame = pd.DataFrame({"customer_id": ids, "ml": rng.random(len(ids)), "lstm": awkward})
        path = self.root / "round.csv"
        frame.to_csv(path, index=False)
        self.assertEqual(st.fingerprints(st.load_predictions_csv(path)), st.fingerprints(frame))

    def test_report_follows_the_registered_rule(self):
        report = self._run(self._predictions(), self.root / "out")
        self.assertEqual(report["status"], "ok")
        self.assertEqual([row["name"] for row in report["models"]], ["ml", "lstm", "mean"])
        low, high = report["lstm_minus_ml"]["ci95"]
        self.assertLess(high, 0)
        self.assertEqual(report["verdict"], "지금 모델이 높다")
        self.assertEqual((report["formal_evaluation"], report["final_holdout_used"], report["runs"]), (False, False, 1))
        saved = json.loads((self.root / "out" / "dl_same_test.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["verdict"], report["verdict"])

    def test_second_run_to_the_same_destination_is_refused(self):
        predictions = self._predictions()
        self._run(predictions, self.root / "out")
        with self.assertRaises(st.SameTestError):
            self._run(predictions, self.root / "out")

    def test_failed_run_leaves_a_claim_that_blocks_a_retry(self):
        import numpy as np

        predictions = self._predictions()
        broken = self.labels.copy()
        broken.iloc[0, 0] = np.nan
        with self.assertRaises(st.SameTestError):
            self._run(predictions, self.root / "out", labels=broken)
        self.assertFalse((self.root / "out").exists())
        with self.assertRaises(st.SameTestError):
            self._run(predictions, self.root / "out")

    def test_edited_predictions_are_refused_before_any_outcome_is_read(self):
        import pandas as pd

        predictions = self._predictions()
        frame = pd.read_csv(predictions / "predictions.csv", dtype={"customer_id": str})
        frame.loc[0, "lstm"] = 0.999
        frame.to_csv(predictions / "predictions.csv", index=False)
        with mock.patch.object(st, "_context", side_effect=AssertionError("결과를 읽으면 안 된다")):
            with self.assertRaises(st.SameTestError):
                st.evaluate("W-test", predictions, self.root / "out")
        self.assertFalse((self.root / ".out.test-claim.json").exists())

    def test_treated_world_and_other_world_are_refused(self):
        predictions = self._predictions()
        with self.assertRaises(st.SameTestError):
            self._run(predictions, self.root / "out", world_record=world([(0, 42, "S3")]))
        with mock.patch("src.orchestration.lab.read_world", return_value=world([(0, 42, None)])):
            with self.assertRaises(st.SameTestError):
                st.evaluate("W-other", predictions, self.root / "out2")

    def test_too_good_a_score_stops_without_numbers(self):
        perfect = self.y * 0.9 + 0.05
        report = self._run(self._predictions(ml=perfect, name="pred-leak"), self.root / "out-leak")
        self.assertEqual(report["status"], "aborted")
        self.assertNotIn("models", report)
        self.assertNotIn("verdict", report)


if __name__ == "__main__":
    unittest.main()
