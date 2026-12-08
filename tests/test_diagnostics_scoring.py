"""S8 채점 지표·실행 가드·리포트 — 합성 τ·τ̂ 로만 시험한다 (실제 ground truth·results 를 읽지 않는다).

DR-142-diagnostics-sprint(지표 정의 · 미봉인 가드) · DR-S8-scoring-metrics(채점 모집단 · 제외 · 공개 규칙).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

try:
    import numpy as np
    import scipy  # noqa: F401
    import yaml  # noqa: F401
    HAVE_DEPS = True
except ImportError:  # pragma: no cover - 의존성 없는 CI 잡
    HAVE_DEPS = False

SKIP_REASON = "BLOCKED: numpy/pandas/scikit-learn 미설치"


@unittest.skipUnless(HAVE_DEPS, SKIP_REASON)
class TestScoringMetrics(unittest.TestCase):
    def setUp(self) -> None:
        from src.diagnostics import scoring
        self.s = scoring
        rng = np.random.default_rng(7)
        n = 4000
        self.tau = rng.choice([-1.0, 0.0, 1.0], size=n, p=[0.1, 0.6, 0.3])
        self.y0 = rng.integers(0, 2, size=n)
        # 잠재결과가 τ 와 맞도록 Y(1) 을 만든다: τ=1 → (1,0), τ=-1 → (0,1).
        self.y0 = np.where(self.tau == 1, 0, np.where(self.tau == -1, 1, self.y0))
        self.y1 = (self.y0 + self.tau).astype(int)
        self.w = rng.integers(0, 2, size=n)
        self.y = np.where(self.w == 1, self.y1, self.y0)

    def test_perfect_prediction(self) -> None:
        s = self.s
        self.assertEqual(s.pehe(self.tau, self.tau), 0.0)
        corr = s.corr_tau(self.tau, self.tau)
        self.assertAlmostEqual(corr["pearson"], 1.0, places=12)
        self.assertAlmostEqual(corr["spearman"], 1.0, places=12)
        oracle = s.qini_oracle(self.tau, self.w, self.y)
        model = s.qini_coefficient(self.tau, self.w, self.y)
        self.assertGreater(oracle, 0)
        self.assertAlmostEqual(s.qini_attainment(model, oracle)["value"], 1.0, places=12)

    def test_pehe_known_value(self) -> None:
        self.assertAlmostEqual(self.s.pehe([1, 2, 3], [1, 2, 5]), np.sqrt(4 / 3))

    def test_reversed_ranking_is_negative_correlation_and_below_oracle(self) -> None:
        s = self.s
        corr = s.corr_tau(-self.tau, self.tau)
        self.assertAlmostEqual(corr["pearson"], -1.0, places=12)
        oracle = s.qini_oracle(self.tau, self.w, self.y)
        self.assertLess(s.qini_coefficient(-self.tau, self.w, self.y), 0)
        self.assertLess(s.qini_attainment(s.qini_coefficient(-self.tau, self.w, self.y),
                                          oracle)["value"], 0)

    def test_constant_score_is_random_policy(self) -> None:
        q = self.s.qini_coefficient(np.zeros_like(self.tau), self.w, self.y)
        self.assertAlmostEqual(q, 0.0, places=12)

    def test_ties_do_not_depend_on_input_order(self) -> None:
        s = self.s
        perm = np.random.default_rng(1).permutation(len(self.tau))
        a = s.qini_oracle(self.tau, self.w, self.y)
        b = s.qini_oracle(self.tau[perm], self.w[perm], self.y[perm])
        self.assertAlmostEqual(a, b, places=12)

    def test_attainment_refuses_non_positive_denominator(self) -> None:
        for oracle in (0.0, -0.1):
            out = self.s.qini_attainment(0.05, oracle)
            self.assertIsNone(out["value"])
            self.assertTrue(out["reason"])
        self.assertIsNone(self.s.qini_attainment(None, 0.1)["value"])

    def test_corr_undefined_for_constant(self) -> None:
        out = self.s.corr_tau(np.zeros(10), np.arange(10))
        self.assertIsNone(out["pearson"])
        self.assertIsNone(out["spearman"])
        self.assertTrue(out["reason"])

    def test_spearman_is_rank_based(self) -> None:
        x = np.arange(1, 21, dtype=float)
        out = self.s.corr_tau(x ** 3, x)
        self.assertAlmostEqual(out["spearman"], 1.0, places=12)
        self.assertLess(out["pearson"], 1.0)

    def test_quadrants(self) -> None:
        s = self.s
        self.assertEqual(s.quadrant_of(1, 0), s.PERSUADABLE)
        self.assertEqual(s.quadrant_of(1, 1), s.SURE_THING)
        self.assertEqual(s.quadrant_of(0, 0), s.LOST_CAUSE)
        self.assertEqual(s.quadrant_of(0, 1), s.SLEEPING_DOG)

    def test_quadrant_confusion_rates(self) -> None:
        s = self.s
        true = [s.PERSUADABLE] * 4 + [s.SLEEPING_DOG] * 2 + [s.SURE_THING]
        pred = [0.3, 0.2, -0.1, -0.4, 0.5, -0.2, 0.0]
        out = s.quadrant_confusion(pred, true)
        self.assertEqual(out["persuadable_as_sleeping_dog"], 0.5)
        self.assertEqual(out["sleeping_dog_as_persuadable"], 0.5)
        self.assertEqual(out["matrix"][s.SURE_THING][s.NEUTRAL], 1)
        self.assertIsNone(s.quadrant_confusion([0.1], [s.PERSUADABLE])["sleeping_dog_as_persuadable"])

    def test_quadrant_confusion_perfect(self) -> None:
        s = self.s
        true = [s.quadrant_of(a, b) for a, b in zip(self.y1, self.y0)]
        out = s.quadrant_confusion(list(self.tau), true)
        self.assertEqual(out["persuadable_as_sleeping_dog"], 0.0)
        self.assertEqual(out["sleeping_dog_as_persuadable"], 0.0)

    def test_quadrant_labels_accepted(self) -> None:
        s = self.s
        out = s.quadrant_confusion([s.SLEEPING_DOG], [s.PERSUADABLE])
        self.assertEqual(out["persuadable_as_sleeping_dog"], 1.0)
        with self.assertRaises(ValueError):
            s.quadrant_confusion(["bogus"], [s.PERSUADABLE])

    def test_length_mismatch_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.s.pehe([1, 2], [1])
        with self.assertRaises(ValueError):
            self.s.qini_coefficient([1, 2], [0, 1], [1])

    def test_pehe_summary_carries_the_constant_ate_baseline(self) -> None:
        """M1 — 제곱평균제곱근 하나, 상수 ATE 기준선 PEHE₀ 와 그 비, 편향."""
        s = self.s
        true = [1.0, 0.0, 0.0, -1.0, 1.0, 0.0, 0.0, 0.0]            # 참 ATE = 0.125
        same = s.pehe_summary([0.125] * 8, true)                      # 상수 ATE 를 준 추정기 = 기준선 자체
        self.assertAlmostEqual(same["ratio"], 1.0, places=12)
        self.assertAlmostEqual(same["bias"], 0.0, places=12)
        self.assertAlmostEqual(same["value"], same["baseline"], places=12)
        self.assertAlmostEqual(same["baseline"], float(np.sqrt(np.mean((0.125 - np.array(true)) ** 2))), places=12)
        perfect = s.pehe_summary(true, true)
        self.assertEqual((perfect["value"], perfect["ratio"], perfect["bias"]), (0.0, 0.0, 0.0))
        shifted = s.pehe_summary([v + 0.5 for v in true], true)
        self.assertAlmostEqual(shifted["bias"], 0.5, places=12)
        self.assertAlmostEqual(shifted["value"], 0.5, places=12)
        self.assertNotIn("mae", shifted)                              # 절대값 오차는 내지 않는다(둘 다 내면 고르기가 된다)
        flat = s.pehe_summary([0.3, 0.1], [0.0, 0.0])                 # 참 τ 가 전원 같다 — 기준선 0, 비는 계산 불가
        self.assertIsNone(flat["ratio"])
        self.assertIn("기준선", flat["ratio_reason"])

    def test_sleeping_dog_targeting_against_the_same_arm_mix_at_random(self) -> None:
        """M6 — 처치받은 고객 중 받은 팔에서의 참 Sleeping Dog 비율, 같은 팔 구성으로 무작위로 골랐을 때의 기대 비율, 단측 정확 이항검정."""
        s = self.s
        sd, ok = s.SLEEPING_DOG, s.PERSUADABLE
        # 고객 10명. T1 에서는 4명이 Sleeping Dog(전원 기준 0.4), T2 에서는 1명(0.1)
        quads = [{"T1": sd if i < 4 else ok, "T2": sd if i == 9 else ok} for i in range(10)]
        assigned = ["T0", "T0", "T0", "T0", "T1", "T1", "T1", "T1", "T2", "T2"]   # T1 을 받은 넷은 모두 Sleeping Dog 이 아니다
        got = s.sleeping_dog_targeting(assigned, quads)
        self.assertEqual((got["n_treated"], got["n_population"], got["n_sleeping_dog_treated"]), (6, 10, 1))
        self.assertAlmostEqual(got["rate"], 1 / 6, places=12)
        self.assertEqual(got["arm_mix"], {"T1": 4, "T2": 2})
        self.assertAlmostEqual(got["baseline"], 4 / 6 * 0.4 + 2 / 6 * 0.1, places=12)
        from scipy.stats import binom
        self.assertAlmostEqual(got["p_value"], float(binom.cdf(1, 6, got["baseline"])), places=12)
        self.assertIs(got["significantly_lower"], got["p_value"] < 0.05)
        none = s.sleeping_dog_targeting(["T0", "T0"], quads[:2])
        self.assertEqual((none["rate"], none["p_value"]), (None, None))
        self.assertIn("처치받은 고객이 없다", none["reason"])
        with self.assertRaises(ValueError):
            s.sleeping_dog_targeting(["T3"], [{"T1": ok}])            # 받은 팔의 참 4분면이 없다 — 0 으로 채우지 않는다

    def test_sleeping_dog_targeting_is_not_compared_when_there_is_no_baseline(self) -> None:
        """M6 — 대상만 있고 팔이 하나면 기준이 관측과 같은 값이 된다. 견주지 않고 값을 내지 않는다(#385 리뷰)."""
        s = self.s
        sd, ok = s.SLEEPING_DOG, s.PERSUADABLE
        quads = [{"T1": sd if i < 3 else ok} for i in range(10)]
        got = s.sleeping_dog_targeting(["T1"] * 10, quads)
        self.assertIs(got["not_applicable"], True)
        self.assertEqual((got["rate"], got["baseline"], got["p_value"], got["significantly_lower"]), (None, None, None, None))
        self.assertEqual((got["n_treated"], got["n_population"], got["arm_mix"]), (10, 10, {"T1": 10}))
        self.assertIn("비교할 기준이 없다", got["reason"])
        # 대조군이 함께 있으면 팔이 하나여도 견준다 — 기준이 「전원 가운데 그 팔의 비율」로 관측과 다른 값이다
        with_control = s.sleeping_dog_targeting(["T0"] * 5 + ["T1"] * 5, quads)
        self.assertNotIn("not_applicable", with_control)
        self.assertEqual((with_control["rate"], with_control["baseline"]), (0.0, 0.3))
        # 대상만 있어도 팔이 둘 이상이면 견준다 — 「같은 대상 안에서 팔을 나눴을 때」가 기준이다
        two = s.sleeping_dog_targeting(["T1"] * 5 + ["T2"] * 5, [{"T1": q["T1"], "T2": ok} for q in quads])
        self.assertNotIn("not_applicable", two)
        self.assertAlmostEqual(two["baseline"], 0.5 * 0.3, places=12)


T1_AT = "2025-11-09T00:00:00+09:00"
T2_AT = "2025-12-21T00:00:00+09:00"
ARMS5 = ("T0", "T1", "T2", "T3", "T4")


class SyntheticRun:
    """합성 실행 한 벌 — 배정 파일 · 실행 기록 · 참 효과 파일 · τ̂. 실제 시뮬레이터 산출물이 아니다.

    무작위 배정 분기(``T1_AT``, 600명, 팔을 돌아가며)와 전략 분기 ``S1``(``T2_AT``, 앞 200명 가운데 처치 대상만)을 만든다.
    참 효과 파일 이름은 실제 규칙 그대로다 — 연결 키(`src.measurement.branch_key.assignment_key`)로 이어진다.
    """

    def __init__(self, root: Path, *, with_cate: bool = True, tau_hat: str = "perfect",
                 s1_arms: tuple[str, ...] = ("T1", "T3")) -> None:
        from src.measurement import branch_key, timeparse

        self.root = root
        self.gt, self.res, self.assign = root / "gt", root / "res", root / "assign"
        for folder in (self.gt, self.res, self.assign / "strategies"):
            folder.mkdir(parents=True)
        rng = np.random.default_rng(3)
        self.ids = [f"C{i + 1:08d}" for i in range(600)]
        self.y = {cid: {arm: int(rng.integers(0, 2)) for arm in ARMS5} for cid in self.ids}
        self.rct = {cid: ARMS5[i % 5] for i, cid in enumerate(self.ids)}
        self.s1 = {cid: s1_arms[i % len(s1_arms)] for i, cid in enumerate(self.ids[:200])}   # 대상만(T0 없음)
        self.keys: dict[str, str | None] = {}
        self.files: dict[str, Path] = {}
        plan = (("rct", "T0-20251109.json", T1_AT, "exploration_rct", None, self.rct),
                ("S0", "strategies/S0.json", T2_AT, "strategy_branch", "S0", {}),
                ("S1", "strategies/S1.json", T2_AT, "strategy_branch", "S1", self.s1))
        recorded: dict[str, object] = {"strategies": {}}
        for name, rel, at, kind, sid, assignments in plan:
            body = {"assigned_at": at, "assignments": assignments, "kind": kind}
            if sid is not None:
                body["strategy_id"] = sid
            (self.assign / rel).write_text(json.dumps(body), encoding="utf-8")
            if name == "rct":
                recorded["rct"] = str(self.assign / rel)
            else:
                recorded["strategies"][name] = str(self.assign / rel)
            key = branch_key.assignment_key(timeparse.parse_datetime(at), assignments)
            self.keys[name] = key
            if key is not None:
                at_ms, digest = key.split("-")
                self.files[name] = self.gt / f"po-W-synthetic-{at_ms}-{'0' * 16}-{digest}.jsonl"
                self.write_truth(name, assignments)
        (self.res / "run_meta.json").write_text(json.dumps({"run_id": "SP-synthetic", "assignment_files": recorded}), encoding="utf-8")
        if with_cate:
            rows = []
            for at, ids in ((T1_AT, self.ids), (T2_AT, self.ids)):
                for cid in ids:
                    true = {arm: float(self.y[cid][arm] - self.y[cid]["T0"]) for arm in ARMS5[1:]}
                    hat = true if tau_hat == "perfect" else {arm: -value for arm, value in true.items()}
                    rows.append({"customer_id": cid, "t0": at, **{f"cate_{arm}": hat[arm] for arm in ARMS5[1:]}})
            self.write_cate(rows)

    def truth_row(self, cid: str, assigned: str) -> dict:
        outcomes = {arm: {"purchased": self.y[cid][arm], "revenue": 0, "contribution_profit": 0, "marketing_cost": 0} for arm in ARMS5}
        return {"customer_id": cid, "assigned": assigned, "outcomes": outcomes,
                "tau_purchase": {arm: self.y[cid][arm] - self.y[cid]["T0"] for arm in ARMS5[1:]},
                "response_type": {arm: "neutral" for arm in ARMS5[1:]}, "supersedes": None}

    def write_truth(self, name: str, assignments: dict, edit=None) -> None:
        rows = [self.truth_row(cid, arm) for cid, arm in assignments.items()]
        if edit is not None:
            edit(rows)
        self.files[name].write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    def write_cate(self, rows: list) -> None:
        (self.res / "cate.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    def cate_rows(self) -> list:
        return [json.loads(line) for line in (self.res / "cate.jsonl").read_text(encoding="utf-8").splitlines()]

    def report(self) -> dict:
        from src.diagnostics import report
        decision = report.guard(self.gt, self.res, allow_unsealed=True)
        assert decision["allowed"], decision
        return report.build_report(self.gt, self.res, decision)


def _branch(data: dict, kind: str, sid: str | None = None) -> dict:
    return next(b for b in data["branches"] if b["branch"]["kind"] == kind and b["branch"]["strategy_id"] == sid)


@unittest.skipUnless(HAVE_DEPS, SKIP_REASON)
class TestReportGuard(unittest.TestCase):
    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-m", "src.diagnostics.report", *args],
                              cwd=REPO_ROOT, capture_output=True, text=True, timeout=120)

    def _lock(self, tmp: str, items: list[tuple[str, str, str]], commit: str | None = "abc123",
              declaration: str = "PARTIAL_FREEZE") -> Path:
        lock = Path(tmp) / "gate1.yaml"
        lines = [f"declaration: {declaration}", "experiment_environment_v1_declared: false",
                 f"simulator_commit: {commit if commit else 'null'}", "items:"]
        for name, status, owner in items:
            lines += [f"- item: {name}", f"  status: {status}", f"  owner_part: {owner}"]
        lock.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return lock

    def test_gate1_asks_only_whether_the_simulator_can_still_change(self) -> None:
        """시뮬레이터 소유 항목이 전부 LOCKED 이고 simulator_commit 이 기록됐으면, 다른 항목 때문에 부분 봉인이어도 성립한다."""
        from src.diagnostics import report
        with tempfile.TemporaryDirectory() as tmp:
            sealed = report.gate1_status(self._lock(tmp, [("A", "LOCKED", "simulator"), ("B", "LOCKED", "simulator"),
                                                          ("E", "PENDING", "measurement"), ("S", "OUT_OF_SCOPE", "commerce")]))
            self.assertTrue(sealed["sealed"], sealed)
            self.assertEqual((sealed["declaration"], sealed["simulator_items_locked"]), ("PARTIAL_FREEZE", ["A", "B"]))
            for items, commit, needle in (
                ([("A", "LOCKED", "simulator"), ("B", "PARTIAL", "simulator")], "abc123", "LOCKED 가 아니다 — B"),
                ([("A", "LOCKED", "simulator")], None, "simulator_commit 미기록"),
                ([("E", "LOCKED", "measurement")], "abc123", "시뮬레이터 소유 항목이 기록에 없다"),
            ):
                got = report.gate1_status(self._lock(tmp, items, commit))
                self.assertFalse(got["sealed"])
                self.assertTrue(any(needle in reason for reason in got["reasons"]), got["reasons"])
            missing = report.gate1_status(Path(tmp) / "none.yaml")
            self.assertFalse(missing["sealed"])

    def test_gate1_reports_whether_the_simulator_changed_after_the_seal(self) -> None:
        """#385 리뷰 제안 — 봉인한 시뮬레이터 커밋과 결과 커밋 사이에 시뮬레이터 코드 · 설정이 그대로인지 싣는다. 허가에는 쓰지 않는다."""
        from unittest import mock
        from src.diagnostics import report
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            (repo / "src" / "simulator").mkdir(parents=True)
            (repo / "config").mkdir()

            def git(*args: str) -> str:
                return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
                                       "-c", "core.hooksPath=/dev/null", *args],
                                      cwd=repo, capture_output=True, text=True, timeout=60, check=True).stdout.strip()

            git("init", "-q")
            (repo / "src" / "simulator" / "a.py").write_text("x = 1\n", encoding="utf-8")
            (repo / "config" / "simulator_config.yaml").write_text("k: 1\n", encoding="utf-8")
            (repo / "other.txt").write_text("1\n", encoding="utf-8")
            git("add", ".")
            git("commit", "-q", "-m", "seal")
            sealed = git("rev-parse", "HEAD")
            (repo / "other.txt").write_text("2\n", encoding="utf-8")
            git("commit", "-q", "-am", "elsewhere")
            elsewhere = git("rev-parse", "HEAD")
            (repo / "src" / "simulator" / "a.py").write_text("x = 2\n", encoding="utf-8")
            git("commit", "-q", "-am", "simulator")
            touched = git("rev-parse", "HEAD")
            lock = self._lock(tmp, [("A", "LOCKED", "simulator")], commit=sealed)
            with mock.patch.object(report, "REPO_ROOT", repo):
                same = report.simulator_unchanged(sealed, elsewhere)
                self.assertEqual((same["status"], same["changed"]), ("unchanged", []))
                moved = report.simulator_unchanged(sealed, touched)
                self.assertEqual((moved["status"], moved["changed"]), ("changed", ["src/simulator/a.py"]))
                self.assertEqual(report.simulator_unchanged(sealed, "0" * 40)["status"], "not_checked")   # 저장소에 없는 커밋
                g1 = report.gate1_status(lock, touched)
            self.assertTrue(g1["sealed"], g1)                              # 허가 조건은 그대로다 — 대조는 리포트에 싣는 사실이다
            self.assertEqual(g1["simulator_unchanged"]["status"], "changed")
            for a, b in ((None, sealed), (sealed, None), ("--output=x", sealed)):
                self.assertEqual(report.simulator_unchanged(a, b)["status"], "not_checked")

    def test_gate2_needs_the_lock_record(self) -> None:
        from src.diagnostics import report
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / "gate2.yaml"
            self.assertFalse(report.gate2_status(lock)["sealed"])
            lock.write_text("gate: GATE_2\nlocked_at: '2026-12-03T13:14:19+09:00'\nlocked_by: someone\n", encoding="utf-8")
            self.assertTrue(report.gate2_status(lock)["sealed"])
            lock.write_text("gate: GATE_2\nlocked_at: null\nlocked_by: someone\n", encoding="utf-8")
            self.assertIn("locked_at 미기록", report.gate2_status(lock)["reasons"][0])
            lock.write_text("gate: GATE_1\nlocked_at: x\nlocked_by: y\n", encoding="utf-8")
            self.assertFalse(report.gate2_status(lock)["sealed"])

    def test_gate4_needs_a_commit_that_holds_the_final_holdout_record(self) -> None:
        """V1 — Final Holdout 결과를 커밋한 해시가 없거나, 이 저장소에 없거나, 조상이 아니면 거부한다."""
        from src.diagnostics import report
        self.assertIn("--results-commit 이 없다", report.gate4_status(None)["reasons"][0])
        self.assertIn("해시 모양이 아니다", report.gate4_status("HEAD; rm")["reasons"][0])
        self.assertIn("이 저장소에 없다", report.gate4_status("0" * 40)["reasons"][0])
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, timeout=60).stdout.strip()
        here = report.gate4_status(head)
        self.assertEqual(here["results_commit"], head)
        self.assertEqual(here["sealed"], (REPO_ROOT / report.GATE4_RECORD).is_file(), here)

    def test_cli_refuses_real_data_without_the_results_commit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run = SyntheticRun(Path(tmp))
            out = Path(tmp) / "out.json"
            proc = self._run("--ground-truth", str(run.gt), "--results", str(run.res), "--out", str(out))
            from src.diagnostics import report
            self.assertEqual(proc.returncode, report.EXIT_REFUSED, proc.stderr)
            self.assertIn("거부", proc.stderr)
            self.assertIn("GATE 4", proc.stderr)
            self.assertFalse(out.exists())

    def test_allow_unsealed_still_refuses_real_paths(self) -> None:
        from src.diagnostics import report
        decision = report.guard(report.REAL_GROUND_TRUTH, report.REAL_RESULTS, allow_unsealed=True)
        self.assertFalse(decision["allowed"])
        self.assertIn("합성 데이터 전용", decision["reasons"][0])

    def test_one_open_gate_is_enough_to_refuse(self) -> None:
        from src.diagnostics import report
        with tempfile.TemporaryDirectory() as tmp:
            lock = self._lock(tmp, [("A", "PARTIAL", "simulator")])
            decision = report.guard(Path(tmp), Path(tmp), allow_unsealed=False, lock_path=lock)
            self.assertFalse(decision["allowed"])
            self.assertTrue(any("GATE 1" in reason for reason in decision["reasons"]))


@unittest.skipUnless(HAVE_DEPS, SKIP_REASON)
class TestFinalHoldoutReport(unittest.TestCase):
    """DR-S8 의 채점 모집단 · 제외 · 공개 규칙 — 합성 실행으로 본다."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_cli_writes_the_report_for_synthetic_data(self) -> None:
        run = SyntheticRun(self.root)
        out = self.root / "out.json"
        proc = subprocess.run([sys.executable, "-m", "src.diagnostics.report", "--ground-truth", str(run.gt), "--results", str(run.res),
                               "--out", str(out), "--allow-unsealed"], cwd=REPO_ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual((data["report"], data["sealed"], data["allow_unsealed"], data["results_commit"]), ("s8-diagnostics/v1", False, True, None))
        self.assertEqual((data["quadrant_eps"], data["inputs"]["run_id"], data["inputs"]["n_branches"]), (0.0, "SP-synthetic", 3))

    def test_branches_are_matched_to_truth_files_by_the_assignment_key(self) -> None:
        run = SyntheticRun(self.root)
        (run.gt / "po-W-other-1700000000000-aaaaaaaaaaaaaaaa-bbbbbbbbbbbbbbbb.jsonl").write_text(
            json.dumps(run.truth_row(run.ids[0], "T1")) + "\n", encoding="utf-8")       # 분기 목록에 없는 파일(다른 T0)
        data = run.report()
        rct, s0, s1 = _branch(data, "rct"), _branch(data, "strategy", "S0"), _branch(data, "strategy", "S1")
        self.assertEqual((rct["status"], rct["file"], rct["branch"]["key"]), ("ok", run.files["rct"].name, run.keys["rct"]))
        self.assertEqual((s1["status"], s1["file"], s1["n_rows"]), ("ok", run.files["S1"].name, 200))
        self.assertEqual((s0["status"], s0["branch"]["key"]), ("no_truth", None))             # 배정이 빈 분기 — 참 효과 없음
        self.assertEqual(data["unlisted_files"], ["po-W-other-1700000000000-aaaaaaaaaaaaaaaa-bbbbbbbbbbbbbbbb.jsonl"])   # X4 — 채점하지 않고 이름만
        # 키 하나에 파일이 둘이거나 없으면 그 분기는 채점하지 않는다
        twin = run.files["S1"].with_name(run.files["S1"].name.replace("0" * 16, "1" * 16))
        twin.write_text(run.files["S1"].read_text(encoding="utf-8"), encoding="utf-8")
        both = _branch(run.report(), "strategy", "S1")
        self.assertEqual((both["status"], len(both["files"])), ("not_scored", 2))
        twin.unlink()
        run.files["S1"].unlink()
        gone = _branch(run.report(), "strategy", "S1")
        self.assertEqual(gone["status"], "not_scored")
        self.assertIn("0개", gone["reason"])

    def test_error_size_correlation_and_quadrants_use_everyone_in_the_file(self) -> None:
        """M2 — 배정 팔로 거르지 않는다. 600명 전원이 팔마다 채점된다."""
        run = SyntheticRun(self.root)
        rct = _branch(run.report(), "rct")
        for arm in ARMS5[1:]:
            block = rct["arms"][arm]
            self.assertEqual((block["status"], block["n"], block["n_scored"], block["tau_hat_missing"]), ("ok", 600, 600, 0))
            self.assertEqual(block["pehe"]["value"], 0.0)                      # 합성 τ̂ = 참 τ
            self.assertAlmostEqual(block["corr_tau"]["pearson"], 1.0, places=12)
            self.assertEqual((block["quadrant_confusion"]["n"], block["quadrant_confusion"]["eps"]), (600, 0.0))
            self.assertEqual(block["quadrant_confusion"]["sleeping_dog_as_persuadable"], 0.0)
            self.assertIn("baseline", block["pehe"])
            self.assertIn("bias", block["pehe"])

    def test_qini_only_on_the_randomised_branch_and_only_its_two_groups(self) -> None:
        """M3 — 무작위 배정 분기에서만, 그 팔과 대조군에 배정된 고객으로. 전략 분기에는 내지 않는다."""
        run = SyntheticRun(self.root)
        data = run.report()
        qini = _branch(data, "rct")["arms"]["T1"]["qini"]
        self.assertEqual((qini["status"], qini["n"], qini["n_treated"]), ("ok", 240, 120))
        self.assertAlmostEqual(qini["attainment"]["value"], 1.0, places=12)
        self.assertEqual(qini["model"], qini["oracle"])
        strategy = _branch(data, "strategy", "S1")["arms"]["T1"]
        self.assertEqual(strategy["qini"]["status"], "not_applicable")
        self.assertNotIn("model", strategy["qini"])
        self.assertEqual((strategy["status"], strategy["n_scored"]), ("ok", 200))  # PEHE · corr · 4분면은 전략 분기에서도 낸다
        # 순위를 뒤집은 τ̂ 는 oracle 아래다 — 같은 관측 위에서 정렬 기준만 다르다
        worse = SyntheticRun(self.root / "reversed", tau_hat="reversed")
        flipped = _branch(worse.report(), "rct")["arms"]["T1"]
        self.assertLess(flipped["qini"]["model"], flipped["qini"]["oracle"])
        self.assertAlmostEqual(flipped["corr_tau"]["pearson"], -1.0, places=12)

    def test_sleeping_dog_targeting_is_reported_for_strategy_branches_only(self) -> None:
        run = SyntheticRun(self.root)
        data = run.report()
        self.assertNotIn("sleeping_dog_targeting", _branch(data, "rct"))
        got = _branch(data, "strategy", "S1")["sleeping_dog_targeting"]
        hits = sum(1 for cid, arm in run.s1.items() if run.y[cid][arm] == 0 and run.y[cid]["T0"] == 1)
        self.assertEqual((got["status"], got["n_treated"], got["n_sleeping_dog_treated"]), ("ok", 200, hits))
        self.assertEqual(got["arm_mix"], {"T1": 100, "T3": 100})
        self.assertIn("판정에 쓰지 않는다", got["use"])
        self.assertIn("처치 대상만", got["population_note"])                  # 파일에 대상만 있을 때 기준이 무엇인지 적는다

    def test_sleeping_dog_targeting_is_not_applicable_for_a_single_arm_strategy(self) -> None:
        """M6 — 대상만 있고 팔이 하나인 전략 분기는 견줄 기준이 없다. 비율 · p 값을 싣지 않고 사유를 적는다(#385 리뷰)."""
        run = SyntheticRun(self.root, s1_arms=("T1",))
        got = _branch(run.report(), "strategy", "S1")["sleeping_dog_targeting"]
        self.assertEqual((got["status"], got["n_treated"], got["arm_mix"]), ("not_applicable", 200, {"T1": 200}))
        self.assertEqual((got["rate"], got["baseline"], got["p_value"], got["significantly_lower"]), (None, None, None, None))
        self.assertIn("비교할 기준이 없다", got["reason"])
        self.assertNotIn("not_applicable", got)                               # 내부 표시는 리포트에 남지 않는다 — status 가 말한다
        self.assertIn("판정에 쓰지 않는다", got["use"])

    def test_a_simulator_change_after_the_seal_is_raised_as_a_warning(self) -> None:
        """봉인한 시뮬레이터 커밋과 결과 커밋 사이의 대조는 리포트의 gate1 칸에 실리고, 바뀐 파일이 있으면 경고로 올라온다."""
        from src.diagnostics import report
        run = SyntheticRun(self.root)
        decision = report.guard(run.gt, run.res, allow_unsealed=True)
        self.assertEqual(decision["gate1"]["simulator_unchanged"]["status"], "not_checked")   # 합성 실행에는 결과 커밋이 없다
        self.assertEqual(report.build_report(run.gt, run.res, decision)["warnings"], [])
        decision["gate1"]["simulator_unchanged"] = {"status": "changed", "changed": ["src/simulator/a.py"]}
        data = report.build_report(run.gt, run.res, decision)
        self.assertTrue(any("시뮬레이터 코드 · 설정이 바뀌었다" in w and "src/simulator/a.py" in w for w in data["warnings"]), data["warnings"])
        self.assertEqual(data["guard"]["gate1"]["simulator_unchanged"]["status"], "changed")

    def test_rows_cut_off_by_a_later_assignment_are_left_out_and_warned(self) -> None:
        """X1 — 창 안 재배정으로 관측이 끊긴 행은 빼고 세며, 0 이 아니면 경고한다."""
        run = SyntheticRun(self.root)
        victim = run.ids[5]

        def supersede(rows: list) -> None:
            for row in rows:
                if row["customer_id"] == victim:
                    row["supersedes"] = {"file": run.files["rct"].stem, "at": T1_AT, "treatment_id": "T1", "observed_days": 10}

        run.write_truth("S1", run.s1, supersede)
        data = run.report()
        rct = _branch(data, "rct")
        self.assertEqual((rct["superseded_rows"], rct["n_rows"], rct["n_scored"], rct["arms"]["T1"]["n"]), (1, 600, 599, 599))
        self.assertEqual(_branch(data, "strategy", "S1")["superseded_rows"], 0)   # 끊긴 것은 가리켜진 파일의 행이다
        self.assertTrue(any("창 안 재배정" in w and run.files["rct"].name in w for w in data["warnings"]), data["warnings"])
        self.assertEqual(SyntheticRun(self.root / "clean").report()["warnings"], [])

    def test_a_file_whose_tau_disagrees_with_its_outcomes_is_not_scored(self) -> None:
        """X2 — 잠재결과와 파일의 τ 가 어긋나면 그 파일은 invalid 다."""
        run = SyntheticRun(self.root)

        def break_tau(rows: list) -> None:
            rows[0]["tau_purchase"]["T2"] = rows[0]["tau_purchase"]["T2"] + 2

        run.write_truth("S1", run.s1, break_tau)
        s1 = _branch(run.report(), "strategy", "S1")
        self.assertEqual((s1["status"], s1["tau_file_mismatch"]), ("invalid", 1))
        self.assertNotIn("arms", s1)
        self.assertEqual(_branch(run.report(), "rct")["status"], "ok")

    def test_missing_estimates_are_never_filled_with_zero(self) -> None:
        """X3 — τ̂ 가 없는 고객은 빼고 세며, 그 팔 모집단의 1% 를 넘으면 partial 이다."""
        run = SyntheticRun(self.root)
        rows = run.cate_rows()
        few = {run.ids[i] for i in range(6)}            # 600명 중 6명 = 1% (넘지 않는다)
        run.write_cate([r for r in rows if not (r["t0"] == T1_AT and r["customer_id"] in few)])
        arm = _branch(run.report(), "rct")["arms"]["T1"]
        self.assertEqual((arm["status"], arm["tau_hat_missing"], arm["n"], arm["n_scored"]), ("ok", 6, 600, 594))
        many = {run.ids[i] for i in range(7)}           # 7명 — 1% 를 넘는다
        run.write_cate([r for r in rows if not (r["t0"] == T1_AT and r["customer_id"] in many)])
        arm = _branch(run.report(), "rct")["arms"]["T1"]
        self.assertEqual((arm["status"], arm["tau_hat_missing"], arm["n_scored"]), ("partial", 7, 593))
        self.assertIn("X3", arm["reason"])
        self.assertEqual(arm["pehe"]["n"], 593)         # 있는 고객만 채점했다

    def test_estimates_from_another_time_are_not_used(self) -> None:
        """τ̂ 는 그 분기의 배정 시각의 것만 쓴다 — 같은 고객의 다른 시점 값과 섞지 않는다."""
        run = SyntheticRun(self.root)
        rows = run.cate_rows()
        for row in rows:
            if row["t0"] == T2_AT:
                for arm in ARMS5[1:]:
                    row[f"cate_{arm}"] = 9.0                       # t2 의 τ̂ 를 망가뜨린다
        run.write_cate(rows)
        data = run.report()
        self.assertEqual(_branch(data, "rct")["arms"]["T1"]["pehe"]["value"], 0.0)          # t1 분기는 그대로다
        self.assertGreater(_branch(data, "strategy", "S1")["arms"]["T1"]["pehe"]["value"], 8.0)
        run.write_cate(rows + [rows[0]])                              # 같은 시각 · 같은 고객이 두 줄 — 어느 값을 쓸지 정할 수 없다
        from src.diagnostics import report
        with self.assertRaises(report.InputError):
            run.report()

    def test_without_estimates_the_report_says_what_is_missing(self) -> None:
        run = SyntheticRun(self.root, with_cate=False)
        data = run.report()
        self.assertEqual(data["inputs"]["tau_hat"], "missing")
        arm = _branch(data, "rct")["arms"]["T2"]
        self.assertEqual(arm["status"], "partial")
        self.assertIn("고객별 τ̂", arm["reason"])
        self.assertEqual(arm["qini"]["status"], "partial")
        self.assertIn("oracle", arm["qini"])

    def test_the_report_carries_aggregates_only(self) -> None:
        """V4 — 고객 번호 · 고객별 τ · 참 4분면 · 숨은 반응 유형은 리포트에 없다."""
        run = SyntheticRun(self.root)
        data = run.report()
        text = json.dumps(data, ensure_ascii=False)
        self.assertIsNone(re.search(r"C\d{8}", text), "리포트에 고객 번호가 있다")
        for word in ("response_type", "tau_purchase", "customer_id"):
            self.assertNotIn(word, text)

        def keys(node) -> set:
            if isinstance(node, dict):
                return set(node) | {k for v in node.values() for k in keys(v)}
            if isinstance(node, list):
                return {k for v in node for k in keys(v)}
            return set()

        self.assertFalse(keys(data) & {"rows", "customers", "outcomes", "y", "tau"}, "고객 단위 자료가 리포트에 실렸다")

    def test_a_run_record_without_branches_is_an_input_error(self) -> None:
        from src.diagnostics import report
        run = SyntheticRun(self.root)
        (run.res / "run_meta.json").write_text(json.dumps({"run_id": "x"}), encoding="utf-8")
        with self.assertRaises(report.InputError):
            run.report()
        (run.res / "run_meta.json").unlink()
        with self.assertRaises(report.InputError):
            run.report()


if __name__ == "__main__":
    unittest.main()
