"""S6(규칙 + AI) 분기 실측 — 이슈 #305 · DR-305-s6-branch · SRS STR-004 · AT-STR-01.

실행 루프는 import 하지 않는다(시뮬레이터 API 를 불러온다). 분기 목록은 AST 로 읽고, AT-STR-01 판정 함수는
``tests.test_feature_split_roster._run_sprint_parts`` 로 떼어 실행한다. 루프 연결(S6 에 C_rule 예산 · 가드레일 ·
판정 기록)은 ``tests/test_orchestration_sprint.py`` 가 본다.
"""

from __future__ import annotations

import ast
import unittest
from importlib.util import find_spec
from pathlib import Path

from tests.test_feature_split_roster import _run_sprint_parts

REPO_ROOT = Path(__file__).resolve().parent.parent
RUN_SPRINT = REPO_ROOT / "src" / "orchestration" / "run_sprint.py"
DEPS = all(find_spec(m) for m in ("numpy", "pandas"))
REASON = "BLOCKED: numpy/pandas 미설치"


def _constant(name: str):
    for node in ast.parse(RUN_SPRINT.read_text(encoding="utf-8")).body:
        target = node.target if isinstance(node, ast.AnnAssign) else (
            node.targets[0] if isinstance(node, ast.Assign) and len(node.targets) == 1 else None)
        if isinstance(target, ast.Name) and target.id == name:
            return ast.literal_eval(node.value)
    raise AssertionError(f"run_sprint 에 {name} 이 없다")


class TestS6IsABranch(unittest.TestCase):
    def test_s6_is_the_last_branch_after_the_baseline(self) -> None:
        """S6 예산(C_rule)은 S1 에서 나오므로 S1 뒤 · S0~S5 순서는 그대로(맨 뒤에 붙인다)."""
        strategies = _constant("STRATEGIES")
        self.assertEqual(("S0", "S1", "S2", "S3", "S4", "S5", "S6"), strategies)
        self.assertEqual("S1", _constant("BASELINE_STRATEGY"))
        self.assertLess(strategies.index("S1"), strategies.index("S6"))

    def test_s6_planner_is_registered(self) -> None:
        from src.decision.strategies import STRATEGY_NAMES, plan  # noqa: F401 — plan 이 S6 을 받는지는 아래 시험

        self.assertIn("S6", STRATEGY_NAMES)


class TestS6RuleCheck(unittest.TestCase):
    """AT-STR-01 — S6 대상 = S1 대상 · S6 계획 비용 ≤ C_rule. 분기에 적용한 배정으로 판정한다."""

    def setUp(self) -> None:
        parts = _run_sprint_parts("s6_rule_check", "S6_RULE_CHECK", "_BUDGET_TOLERANCE_KRW")
        self.check, self.rule = parts["s6_rule_check"], parts["S6_RULE_CHECK"]
        self.s1 = {"c1": "T3", "c2": "T3", "c3": "T3"}
        self.budget = {"c_rule_planned_krw": 21090.0, "planning_budget_krw": 21090.0}

    def test_same_targets_within_c_rule_passes(self) -> None:
        result = self.check(self.s1, {"c1": "T4", "c2": "T1", "c3": "T3"}, 7030.0 + 3030.0 + 60.0, self.budget)
        self.assertIs(True, result["passed"])
        self.assertIsNone(result["reason"])
        self.assertEqual(self.rule, result["rule"])
        self.assertEqual((3, 3, 0, 0), (result["n_s1_targets"], result["n_s6_targets"],
                                        result["n_only_in_s1"], result["n_only_in_s6"]))
        self.assertIs(True, result["within_c_rule"])

    def test_dropped_or_extra_customer_fails_with_counts(self) -> None:
        dropped = self.check(self.s1, {"c1": "T4", "c2": "T1"}, 3090.0, self.budget)
        self.assertIs(False, dropped["passed"])
        self.assertEqual((1, 0), (dropped["n_only_in_s1"], dropped["n_only_in_s6"]))
        extra = self.check(self.s1, {"c1": "T4", "c2": "T3", "c3": "T3", "c9": "T4"}, 14180.0, self.budget)
        self.assertIs(False, extra["passed"])
        self.assertEqual((0, 1), (extra["n_only_in_s1"], extra["n_only_in_s6"]))

    def test_cost_above_c_rule_fails_even_with_same_targets(self) -> None:
        result = self.check(self.s1, dict(self.s1), 21090.0 + 1.0, self.budget)
        self.assertIs(False, result["passed"])
        self.assertIs(False, result["within_c_rule"])
        self.assertIs(True, result["same_targets"])

    def test_control_rows_are_not_targets(self) -> None:
        result = self.check({**self.s1, "c0": "T0"}, dict(self.s1), 21090.0, self.budget)
        self.assertIs(True, result["passed"])

    def test_not_judged_without_inputs(self) -> None:
        """판정할 수 없으면 None 과 사유 — 통과(True)로도 실패(False)로도 적지 않는다."""
        cases = {
            "S6 분기 없음": (self.s1, None, None, self.budget, "S6"),
            "S1 분기 없음": (None, dict(self.s1), 21090.0, self.budget, "S1"),
            "C_rule 없음": (self.s1, dict(self.s1), 21090.0, {"planning_budget_krw": 5e4,
                                                             "c_rule_planned_krw": None}, "C_rule"),
            "탐색 예산": (self.s1, {"c1": "T3"}, 7030.0, {"planning_budget_krw": 7030.0,
                                                       "c_rule_planned_krw": 21090.0}, "탐색"),
            "계획 비용 없음": (self.s1, dict(self.s1), None, self.budget, "계획 비용"),
        }
        for name, (s1, s6, cost, budget, why) in cases.items():
            with self.subTest(name):
                result = self.check(s1, s6, cost, budget)
                self.assertIsNone(result["passed"])
                self.assertIn(why, result["reason"])

    def test_missing_cost_does_not_hide_a_target_mismatch(self) -> None:
        result = self.check(self.s1, {"c1": "T3"}, None, self.budget)
        self.assertIs(False, result["passed"])


@unittest.skipUnless(DEPS, REASON)
class TestRealPlansPassAtStr01(unittest.TestCase):
    """실제 ``strategies.plan`` 의 S1 · S6 배정을 분기 판정 함수에 넣으면 C_rule 에서 통과한다(시뮬레이터 없이)."""

    def test_plan_s6_at_c_rule_passes_the_branch_check(self) -> None:
        from src.decision.strategies import plan
        from tests.test_strategy_plans import COSTS, scores

        check = _run_sprint_parts("s6_rule_check", "S6_RULE_CHECK", "_BUDGET_TOLERANCE_KRW")["s6_rule_check"]
        s = scores()
        s1 = dict(plan("S1", s, None, COSTS))
        self.assertTrue(s1, "S1 대상이 비면 이 검사는 공허하다")
        c_rule = sum(COSTS[t] for t in s1.values())
        s6 = dict(plan("S6", s, c_rule, COSTS))
        self.assertNotEqual(set(s1.values()), set(s6.values()), "S6 이 처치를 바꾸지 않으면 S1 과 구분되지 않는다")
        result = check(s1, s6, sum(COSTS[t] for t in s6.values()),
                       {"c_rule_planned_krw": c_rule, "planning_budget_krw": c_rule})
        self.assertIs(True, result["passed"], result)


if __name__ == "__main__":
    unittest.main()
