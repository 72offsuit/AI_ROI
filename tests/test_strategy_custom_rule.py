"""사용자 규칙 전략(RULE) — `src/decision/custom_rule.py`. 표준 라이브러리만 쓴다(의존성 없는 CI 잡에서도 돈다)."""

import unittest

from src.decision import strategies
from src.decision.custom_rule import plan_custom_rule, validate_rule

RULE = {"min_days_since_last_purchase": 28, "max_days_since_last_purchase": 90, "min_lifetime_order_count": 2, "action": "T3"}
COSTS = {"T1": 3030.0, "T2": 3030.0, "T3": 7030.0, "T4": 60.0}


def scores(days, orders=None, eligible=None):
    out = {"days_since_last_purchase": days, "eligible": eligible if eligible is not None else {cid: True for cid in days}}
    if orders is not None:
        out["lifetime_order_count"] = orders
    return out


class ValidateRule(unittest.TestCase):
    def test_accepts_a_complete_rule_and_returns_only_the_four_keys(self):
        self.assertEqual(validate_rule({**RULE, "id": "x", "name": "y"}), RULE)

    def test_refuses_instead_of_repairing(self):
        for broken in (
            {k: v for k, v in RULE.items() if k != "action"},
            {**RULE, "min_days_since_last_purchase": 91},
            {**RULE, "min_days_since_last_purchase": -1},
            {**RULE, "max_days_since_last_purchase": 90.5},
            {**RULE, "min_lifetime_order_count": True},
            {**RULE, "action": "T0"},
            {**RULE, "action": "T9"},
        ):
            with self.subTest(rule=broken), self.assertRaises(ValueError):
                validate_rule(broken)


class PlanCustomRule(unittest.TestCase):
    def test_same_values_as_s1_pick_the_same_customers_as_plan_s1(self):
        days = {"C1": 10, "C2": 30, "C3": 95, "C4": 60, "C5": 28, "C6": 90, "C7": None}
        orders = {"C1": 5, "C2": 2, "C3": 9, "C4": 3, "C5": 1, "C6": 2, "C7": 4}
        s = scores(days, orders)
        self.assertEqual(plan_custom_rule(s, RULE, None, COSTS), strategies.plan_S1(s, None, COSTS))
        self.assertEqual(plan_custom_rule(s, RULE, 14060, COSTS), strategies.plan_S1(s, 14060, COSTS))

    def test_changed_values_change_who_is_picked_and_what_is_sent(self):
        days = {"C1": 14, "C2": 30, "C3": 61, "C4": 60}
        rule = {"min_days_since_last_purchase": 14, "max_days_since_last_purchase": 60, "min_lifetime_order_count": 0, "action": "T2"}
        self.assertEqual(plan_custom_rule(scores(days), rule, None, COSTS), {"C4": "T2", "C2": "T2", "C1": "T2"})

    def test_order_is_longest_gap_first_then_customer_id(self):
        days = {"C2": 40, "C1": 40, "C3": 50}
        rule = {**RULE, "min_lifetime_order_count": 0}
        self.assertEqual(list(plan_custom_rule(scores(days), rule, None, COSTS)), ["C3", "C1", "C2"])

    def test_budget_stops_before_the_first_customer_that_does_not_fit(self):
        days = {"C1": 80, "C2": 70, "C3": 60}
        rule = {**RULE, "min_lifetime_order_count": 0}
        self.assertEqual(plan_custom_rule(scores(days), rule, 14060, COSTS), {"C1": "T3", "C2": "T3"})
        self.assertEqual(plan_custom_rule(scores(days), rule, 7029, COSTS), {})

    def test_missing_gap_or_order_count_is_not_assigned_never_treated_as_zero(self):
        days = {"C1": None, "C2": float("nan"), "C3": 40}
        orders = {"C1": 3, "C2": 3, "C3": None}
        self.assertEqual(plan_custom_rule(scores(days, orders), RULE, None, COSTS), {})

    def test_only_eligible_customers_are_picked(self):
        days = {"C1": 40, "C2": 40, "C3": 40}
        eligible = {"C1": True, "C2": False}  # C3 has no flag — cannot be judged, so not eligible
        rule = {**RULE, "min_lifetime_order_count": 0}
        self.assertEqual(plan_custom_rule(scores(days, eligible=eligible), rule, None, COSTS), {"C1": "T3"})

    def test_required_scores_and_costs(self):
        with self.assertRaises(KeyError):
            plan_custom_rule({"eligible": {"C1": True}}, RULE, None, COSTS)
        with self.assertRaises(KeyError):
            plan_custom_rule({"days_since_last_purchase": {"C1": 40}}, RULE, None, COSTS)
        with self.assertRaises(KeyError):  # 구매 횟수 조건을 쓰는데 그 점수가 없다
            plan_custom_rule(scores({"C1": 40}), RULE, None, COSTS)
        with self.assertRaises(ValueError):
            plan_custom_rule(scores({"C1": 40}, {"C1": 3}), RULE, 10000, {"T1": 3030.0})

    def test_does_not_touch_the_sealed_s1_definition(self):
        before = dict(strategies.S1_RULE)
        plan_custom_rule(scores({"C1": 40}), {**RULE, "min_days_since_last_purchase": 1, "min_lifetime_order_count": 0, "action": "T1"}, None, COSTS)
        self.assertEqual(strategies.S1_RULE, before)


if __name__ == "__main__":
    unittest.main()
