"""`scripts/plot_qini.py` — 기록과 대조하는 Qini 검사, 그림 · 좌표 쌍의 함께 쓰기와 같은 쌍 동시 작성 거부(#349 리뷰).

실제 실행 결과 폴더는 쓰지 않는다. 작은 합성 배정 · 결과 · 예측으로 검사 분기만 확인한다.
"""
from __future__ import annotations

import importlib.util
import json
import math
import os
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest import mock

DEPS = all(find_spec(m) for m in ("numpy", "pandas"))
REASON = "BLOCKED: numpy/pandas/scikit-learn 미설치"

if DEPS:
    import numpy as np
    import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "plot_qini.py"
ARMS = ("T1", "T2", "T3", "T4")


def _load():
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    spec = importlib.util.spec_from_file_location("plot_qini", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pq = _load()


def _synthetic(n: int = 400, seed: int = 7):
    rng = np.random.default_rng(seed)
    ids = [f"C{i:04d}" for i in range(n)]
    arms = rng.choice(["T0", "T0", "T1", "T2", "T3", "T4"], size=n)
    treatment = pd.Series(arms, index=ids)
    outcome = pd.Series(rng.integers(0, 2, size=n).astype(float), index=ids)
    cate = pd.DataFrame({f"cate_{a}": rng.normal(0, 0.1, size=n) for a in ARMS}, index=ids)
    return treatment, outcome, cate


def _recorded(treatment, outcome, cate):
    from src.decision.uplift import qini_curve

    out = {}
    for arm in ARMS:
        mask = treatment.isin(["T0", arm])
        ids = treatment[mask].index
        out[arm] = qini_curve(cate.loc[ids, f"cate_{arm}"].to_numpy(), (treatment[mask] == arm).astype(int).to_numpy(),
                              outcome[mask].to_numpy(), points=101)["qini"]
    return out


@unittest.skipUnless(DEPS, REASON)
class QiniAgainstRecord(unittest.TestCase):
    def setUp(self):
        self.treatment, self.outcome, self.cate = _synthetic()
        self.recorded = _recorded(self.treatment, self.outcome, self.cate)

    def test_matching_record_passes(self):
        result = pq.curves(self.treatment, self.outcome, self.cate, self.recorded)
        self.assertEqual(set(result), set(ARMS))
        for arm in ARMS:
            self.assertEqual(result[arm]["qini"], self.recorded[arm])

    def test_non_finite_record_stops(self):
        for bad in (float("nan"), float("inf"), None, "0.03", True):
            with self.subTest(bad=bad):
                recorded = dict(self.recorded, T2=bad)
                with self.assertRaises(SystemExit) as caught:
                    pq.curves(self.treatment, self.outcome, self.cate, recorded)
                self.assertIn("T2", str(caught.exception))

    def test_missing_record_stops(self):
        recorded = {k: v for k, v in self.recorded.items() if k != "T3"}
        with self.assertRaises(SystemExit):
            pq.curves(self.treatment, self.outcome, self.cate, recorded)

    def test_different_record_stops(self):
        recorded = dict(self.recorded, T1=self.recorded["T1"] + 1e-6)
        with self.assertRaises(SystemExit):
            pq.curves(self.treatment, self.outcome, self.cate, recorded)

    def test_non_finite_recomputed_qini_stops(self):
        with mock.patch("src.decision.uplift.qini_curve", return_value={"qini": math.nan, "curve": [[0.0, 0.0]]}):
            with self.assertRaises(SystemExit):
                pq.curves(self.treatment, self.outcome, self.cate, self.recorded)


class PublishPair(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.png = self.dir / "qini.png"
        self.coords = self.dir / "qini.json"

    def tearDown(self):
        for root, dirs, files in os.walk(self.dir, topdown=False):
            for name in files:
                os.unlink(os.path.join(root, name))
            for name in dirs:
                os.rmdir(os.path.join(root, name))
        os.rmdir(self.dir)

    def _leftovers(self):
        return sorted(p.name for p in self.dir.iterdir() if p.name.startswith("."))

    def test_writes_both(self):
        pq.publish_pair(lambda tmp: tmp.write_bytes(b"new-png"), {"a": 1}, self.png, self.coords)
        self.assertEqual(self.png.read_bytes(), b"new-png")
        self.assertEqual(json.loads(self.coords.read_text(encoding="utf-8")), {"a": 1})
        self.assertEqual(self._leftovers(), [])

    def test_coords_destination_is_directory_writes_nothing(self):
        self.png.write_bytes(b"old-png")
        self.coords.mkdir()
        with self.assertRaises(SystemExit):
            pq.publish_pair(lambda tmp: tmp.write_bytes(b"new-png"), {"a": 1}, self.png, self.coords)
        self.assertEqual(self.png.read_bytes(), b"old-png")
        self.assertEqual(self._leftovers(), [])

    def test_failure_while_replacing_restores_old_pair(self):
        self.png.write_bytes(b"old-png")
        self.coords.write_text('{"old": true}', encoding="utf-8")
        real_replace = os.replace
        failed = []

        def flaky(src, dst):
            # 새 좌표 임시 파일 → 목적지 교체만 한 번 실패시킨다(그림은 이미 바뀐 뒤).
            if not failed and Path(dst) == self.coords and Path(src).name.endswith(".tmp"):
                failed.append(src)
                raise OSError("synthetic failure on the second file")
            return real_replace(src, dst)

        with mock.patch.object(pq.os, "replace", side_effect=flaky):
            with self.assertRaises(OSError):
                pq.publish_pair(lambda tmp: tmp.write_bytes(b"new-png"), {"a": 1}, self.png, self.coords)
        self.assertEqual(len(failed), 1)
        self.assertEqual(self.png.read_bytes(), b"old-png")
        self.assertEqual(json.loads(self.coords.read_text(encoding="utf-8")), {"old": True})
        self.assertEqual(self._leftovers(), [])

    def test_second_writer_on_same_pair_is_rejected_not_mixed(self):
        """#349 2차 리뷰 반례: A 가 그림을 설치한 직후 B 가 같은 쌍에 쓰면, 예전에는 둘 다 성공하고 그림 B · 좌표 A 가 남았다."""
        self.png.write_bytes(b"old-png")
        self.coords.write_text('{"old": true}', encoding="utf-8")
        real_replace = os.replace
        started, second = [], []

        def pausing(src, dst):
            real_replace(src, dst)
            if not started and Path(dst) == self.png and Path(src).name.endswith(".tmp"):
                started.append(src)  # A 가 그림을 설치한 직후 — 좌표는 아직 옛것
                try:
                    pq.publish_pair(lambda tmp: tmp.write_bytes(b"png-B"), {"w": "B"}, self.png, self.coords)
                    second.append("succeeded")
                except SystemExit as exc:
                    second.append(str(exc))

        with mock.patch.object(pq.os, "replace", side_effect=pausing):
            pq.publish_pair(lambda tmp: tmp.write_bytes(b"png-A"), {"w": "A"}, self.png, self.coords)
        self.assertEqual(len(second), 1)
        self.assertNotEqual(second[0], "succeeded", "두 번째 작성이 성공하면 그림과 좌표가 섞일 수 있다")
        self.assertIn("진행 중", second[0])
        self.assertEqual(self.png.read_bytes(), b"png-A")
        self.assertEqual(json.loads(self.coords.read_text(encoding="utf-8")), {"w": "A"})
        self.assertEqual(self._leftovers(), [])

    def test_existing_lock_on_either_file_writes_nothing(self):
        for held in (self.png, self.coords):
            with self.subTest(held=held.name):
                self.png.write_bytes(b"old-png")
                self.coords.write_text('{"old": true}', encoding="utf-8")
                lock = held.parent / f".{held.name}.lock"
                lock.write_text("other\n", encoding="utf-8")
                try:
                    with self.assertRaises(SystemExit) as caught:
                        pq.publish_pair(lambda tmp: tmp.write_bytes(b"new-png"), {"a": 1}, self.png, self.coords)
                    self.assertIn("진행 중", str(caught.exception))
                    self.assertEqual(self.png.read_bytes(), b"old-png")
                    self.assertEqual(json.loads(self.coords.read_text(encoding="utf-8")), {"old": True})
                    # 남의 잠금은 그대로 두고, 먼저 잡은 자기 잠금은 놓는다.
                    self.assertEqual(self._leftovers(), [lock.name])
                finally:
                    lock.unlink()

    def test_non_finite_payload_writes_nothing(self):
        self.png.write_bytes(b"old-png")
        with self.assertRaises(ValueError):
            pq.publish_pair(lambda tmp: tmp.write_bytes(b"new-png"), {"q": math.nan}, self.png, self.coords)
        self.assertEqual(self.png.read_bytes(), b"old-png")
        self.assertFalse(self.coords.exists())
        self.assertEqual(self._leftovers(), [])


class OutPath(unittest.TestCase):
    def test_out_must_be_png(self):
        import io
        from contextlib import redirect_stderr

        with redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            pq.main(["unused-run-dir", "--out", "docs/assets/qini_curve.json"])
        self.assertIn(".png", err.getvalue())


if __name__ == "__main__":
    unittest.main()
