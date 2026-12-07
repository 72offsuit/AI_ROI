"""자동 실험 — `src/orchestration/lab_auto.py`.

결정 규칙 · 견줄 값 · 대상 고객 목록 · 진행 판은 시뮬레이터 없이 본다(입력을 손으로 만든다). 세계를 실제로 가르는
표준 묶음은 저장 모델 묶음이 있어야 해서 여기서 돌리지 않는다 — 거절 경로(자동 실험 단계가 아닌 단계 · 이미 진행된 세계)만 본다.
"""

import contextlib
import csv
import importlib.util
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HAS_DEPS = all(importlib.util.find_spec(name) is not None for name in ("pandas", "yaml"))

if HAS_DEPS:
    import pandas as pd

    from src.orchestration import lab, lab_auto


def cell(value, n=None):
    record = {"status": "ok", "value": value, "reason": None} if value is not None else {"status": "not_run", "value": None, "reason": "없다"}
    if n is not None:
        record["n"] = n
    return record


def row(sid, *, profit=None, cost=0.0, churn=None, gain=None, planned=0.0, status="ok", n=1000):
    return {"id": sid, "status": status, "reason": None if status == "ok" else "모델이 없다", "planned_cost_krw": planned,
            "metrics": {"contribution_profit": cell(profit), "marketing_cost": cell(cost), "revenue": cell(None)},
            "churn_rate": cell(churn, n), "incremental_profit": cell(gain)}


def standard_rows():
    """S1 이 기준(0), S3 이 가장 높고 S6 은 손해 — 무처치(S0)는 기준보다 낮다."""
    rows = [row("S0", profit=900.0, churn=0.50, gain=-100.0), row("S1", profit=1000.0, cost=50.0, churn=0.45, gain=0.0, planned=50.0),
            row("S2", profit=1010.0, cost=50.0, churn=0.44, gain=10.0, planned=50.0),
            row("S3", profit=1200.0, cost=40.0, churn=0.40, gain=200.0, planned=48.0),
            row("S6", profit=800.0, cost=60.0, churn=0.46, gain=-200.0, planned=50.0)]
    for item in rows:
        lab_auto.derive(item, rows[0])
    return rows


GOOD_CHECK = {"status": "ok", "top10_hit_rate": 0.9, "base_rate": 0.5}
BUDGET = {"planning_krw": 50.0}


@unittest.skipUnless(HAS_DEPS, "pandas · PyYAML 이 없다 — 실행 루프를 불러올 수 없다")
class Derived(unittest.TestCase):
    def test_values_are_differences_against_the_no_action_world(self):
        rows = standard_rows()
        s3 = next(r for r in rows if r["id"] == "S3")
        self.assertEqual(s3["vs_no_action"], {"status": "ok", "value": 300.0, "reason": None})
        self.assertAlmostEqual(s3["conversion_rate"]["value"], 0.60)
        self.assertEqual(s3["saved_customers"]["value"], 100)          # (0.50 − 0.40) × 1,000명
        self.assertAlmostEqual(s3["return_per_won"]["value"], 300.0 / 40.0)

    def test_a_missing_ingredient_is_not_run_with_a_reason_never_zero(self):
        lonely = row("S3", profit=1200.0, cost=40.0, churn=0.40, gain=200.0)
        lab_auto.derive(lonely, None)                                     # 무처치를 돌리지 못했다
        for key in ("vs_no_action", "saved_customers", "return_per_won"):
            with self.subTest(key=key):
                self.assertEqual((lonely[key]["status"], lonely[key]["value"]), ("not_run", None))
                self.assertTrue(lonely[key]["reason"])
        self.assertEqual(lonely["conversion_rate"]["status"], "ok")      # 자기 이탈률만 있으면 된다

    def test_no_spend_has_no_return_per_won(self):
        rows = standard_rows()
        nothing = rows[0]
        self.assertEqual(nothing["return_per_won"]["status"], "not_run")
        self.assertIn("0", nothing["return_per_won"]["reason"])


@unittest.skipUnless(HAS_DEPS, "pandas · PyYAML 이 없다 — 실행 루프를 불러올 수 없다")
class Decision(unittest.TestCase):
    def test_candidate_needs_all_four_checks(self):
        decision = lab_auto.decide(standard_rows(), GOOD_CHECK, BUDGET)
        self.assertEqual((decision["verdict"], decision["pick"], decision["best"]), ("candidate", "S3", "S3"))
        self.assertEqual([c["key"] for c in decision["checks"]], ["beats_rule", "beats_nothing", "within_budget", "prediction_sound"])
        self.assertTrue(all(c["pass"] is True for c in decision["checks"]))
        self.assertEqual(decision["ranking"], ["S3", "S2", "S1", "S0", "S6"])
        self.assertEqual(decision["runner_up"], "S2")

    def test_the_rule_and_cautions_travel_with_every_verdict(self):
        for check in (GOOD_CHECK, {"status": "not_run", "reason": "모델이 없다"}):
            decision = lab_auto.decide(standard_rows(), check, BUDGET)
            self.assertEqual(decision["rule"], lab_auto.DECISION_RULE)
            self.assertEqual(decision["cautions"], list(lab_auto.CAUTIONS))
        # 한 번 돌린 결과로 「적용 권장」을 내지 않는다 — 가장 센 판정이 「적용 후보」다
        self.assertNotIn("recommended", {"candidate", "keep_rule", "review", "not_run"})
        self.assertIn("「적용 권장」은 내지 않는다", lab_auto.DECISION_RULE)

    def test_nothing_beats_the_rule_keeps_the_rule(self):
        rows = standard_rows()
        for item in rows:
            if item["id"] in ("S2", "S3"):
                item["incremental_profit"] = cell(-5.0 if item["id"] == "S2" else -1.0)
        decision = lab_auto.decide(rows, GOOD_CHECK, BUDGET)
        self.assertEqual((decision["verdict"], decision["pick"]), ("keep_rule", "S1"))
        self.assertEqual(decision["best"], "S3")                         # 가장 덜 나빴던 것은 남긴다

    def test_a_check_that_cannot_be_judged_or_fails_is_review_not_candidate(self):
        unjudged = lab_auto.decide(standard_rows(), {"status": "not_run", "reason": "라벨이 없다"}, BUDGET)
        self.assertEqual((unjudged["verdict"], unjudged["pick"]), ("review", "S3"))
        self.assertIsNone(unjudged["checks"][3]["pass"])
        self.assertIn("라벨이 없다", unjudged["checks"][3]["detail"])
        self.assertIn("예측이 실제와 맞았나", unjudged["reason"])

        over = lab_auto.decide(standard_rows(), GOOD_CHECK, {"planning_krw": 40.0})    # S3 의 계획 비용 48 > 상한 40
        self.assertEqual(over["verdict"], "review")
        self.assertIs(over["checks"][2]["pass"], False)

        worse = lab_auto.decide(standard_rows(), {"status": "ok", "top10_hit_rate": 0.4, "base_rate": 0.5}, BUDGET)
        self.assertEqual(worse["verdict"], "review")
        self.assertIs(worse["checks"][3]["pass"], False)

    def test_unknown_budget_is_not_assumed_to_be_within(self):
        decision = lab_auto.decide(standard_rows(), GOOD_CHECK, {"planning_krw": None})
        self.assertIsNone(decision["checks"][2]["pass"])
        self.assertEqual(decision["verdict"], "review")

    def test_no_action_and_the_rule_are_never_candidates(self):
        rows = standard_rows()
        rows[0]["incremental_profit"] = cell(9999.0)                     # 무처치가 가장 높게 나와도 후보가 아니다
        decision = lab_auto.decide(rows, GOOD_CHECK, BUDGET)
        self.assertEqual(decision["pick"], "S3")
        self.assertEqual(decision["ranking"][0], "S0")                   # 순위표에는 있는 그대로 남는다

    def test_failed_strategies_are_listed_and_not_ranked(self):
        rows = standard_rows() + [row("S5", status="not_run")]
        decision = lab_auto.decide(rows, GOOD_CHECK, BUDGET)
        self.assertEqual(decision["not_ok"], ["S5 — 모델이 없다"])
        self.assertNotIn("S5", decision["ranking"])
        self.assertEqual(decision["verdict"], "candidate")

    def test_without_the_rule_or_any_rival_there_is_no_verdict(self):
        rows = standard_rows()
        no_rule = [r for r in rows if r["id"] != "S1"]
        self.assertEqual(lab_auto.decide(no_rule, GOOD_CHECK, BUDGET)["verdict"], "not_run")
        only = [r for r in rows if r["id"] in ("S0", "S1")]
        decision = lab_auto.decide(only, GOOD_CHECK, BUDGET)
        self.assertEqual((decision["verdict"], decision["pick"], decision["checks"]), ("not_run", None, []))


@unittest.skipUnless(HAS_DEPS, "pandas · PyYAML 이 없다 — 실행 루프를 불러올 수 없다")
class Targets(unittest.TestCase):
    def scores(self):
        ids = ["C1", "C2", "C3", "C4"]
        cate = pd.DataFrame({"T2": [0.10, 0.02, 0.30, -0.05], "T3": [0.20, 0.01, 0.25, -0.02]}, index=ids)
        return {"churn_p": pd.Series([0.8, 0.2, 0.7, 0.1], index=ids), "cate": cate,
                "clv": pd.Series([100000.0, 500000.0, 200000.0, 50000.0], index=ids)}

    def test_seven_columns_in_priority_order(self):
        rows, missing = lab_auto.target_list({"C1": "T3", "C3": "T2", "C2": "T2"}, self.scores())
        self.assertEqual(missing, {})
        self.assertEqual([tuple(r) for r in rows], [lab_auto.TARGET_COLUMNS] * 3)
        priorities = [r["priority_score"] for r in rows]
        self.assertEqual(priorities, sorted(priorities, reverse=True))
        self.assertEqual({r["customer_id"]: r["recommended_action"] for r in rows}, {"C1": "T3", "C3": "T2", "C2": "T2"})
        for r in rows:
            self.assertIsInstance(r["churn_probability"], float)
            self.assertIsInstance(r["segment"], str)

    def test_missing_scores_leave_blanks_and_say_why(self):
        scores = self.scores()
        scores["clv"] = None
        rows, missing = lab_auto.target_list({"C1": "T3"}, scores)
        self.assertIsNone(rows[0]["clv"])
        self.assertIn("clv", missing)
        self.assertIn("priority_score", missing)

        rows, missing = lab_auto.target_list({"C1": "T3", "C9": "T2"}, {"churn_p": None, "cate": None, "clv": None})
        self.assertEqual([r["customer_id"] for r in rows], ["C1", "C9"])               # 우선순위가 없으면 고객 ID 순
        self.assertTrue(all(r[key] is None for r in rows for key in ("churn_probability", "uplift_score", "segment", "priority_score")))
        self.assertEqual(set(missing), {"uplift_score", "churn_probability", "clv", "priority_score"})

    def test_file_has_the_assignment_columns_and_empty_cells_for_blanks(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"AIROI_LAB_RESULTS": str(Path(tmp) / "results")}):
            lab.world_dir("W-t").mkdir(parents=True)
            rows = [{"customer_id": "C1", "churn_probability": 0.8, "uplift_score": None, "clv": 1000.0, "segment": None,
                     "priority_score": None, "recommended_action": "T3"}]
            name = lab_auto.write_targets("W-t", 3, rows)
            self.assertEqual(name, "targets-step03.csv")
            with (lab.world_dir("W-t") / name).open(encoding="utf-8", newline="") as handle:
                read = list(csv.reader(handle))
        self.assertEqual(tuple(read[0]), lab_auto.TARGET_COLUMNS)
        self.assertEqual(read[1], ["C1", "0.8", "", "1000.0", "", "", "T3"])


MODELS = {"path": "models/SP-x", "trained_run": "SP-x"}
CONDITIONS = {"strategies": ["S0", "S1", "S2", "S3", "S6"], "arms": ["T1", "T2", "T3", "T4"], "rule": None, "churn_model": "hist_gb",
              "budget": {"mode": "c_rule", "krw": None, "c_rule_krw": 50.0, "planning_krw": 50.0}, "costs": {"T3": 7030.0}, "cost_source": "x"}


AT = "2025-11-09T00:00:00+09:00"


def at_time():
    return lab.parse_stamp(AT)


def plan_rows():
    """`standard_rows` 에 그 실험이 만든 배정(대상 수 · 처치 구성 · 식별값)을 붙인 것 — 적용이 같은 배정이었는지 대조할 재료."""
    rows = standard_rows()
    for item, (n, mix) in zip(rows, ((0, {}), (10, {"T3": 10}), (10, {"T3": 10}), (12, {"T2": 5, "T4": 7}), (10, {"T1": 10}))):
        item.update(n_targeted=n, treatment_mix=mix, assignment_id=f"plan-{item['id']}")
    return rows


@unittest.skipUnless(HAS_DEPS, "pandas · PyYAML 이 없다 — 실행 루프를 불러올 수 없다")
class Ledger(unittest.TestCase):
    def source(self, index=1, days=42):
        return {"index": index, "kind": "explore", "at": AT, "days": days, "strategies": plan_rows(), "conditions": dict(CONDITIONS),
                "models": dict(MODELS), "decision": {"pick": "S3", "verdict": "candidate"}}

    def advance(self, index, profit, strategy="S3", *, days=42, models=None, arms=None, planning=50.0, n=None, mix=None, planned=None,
                at=AT, assignment="same", costs="same"):
        row = next(r for r in plan_rows() if r["id"] == (strategy or "S0"))
        applied = {"id": None} if strategy is None else {
            "id": strategy, "n_targeted": row["n_targeted"] if n is None else n, "treatment_mix": row["treatment_mix"] if mix is None else mix,
            "planned_cost_krw": row["planned_cost_krw"] if planned is None else planned, "models": dict(MODELS if models is None else models),
            "conditions": {"strategies": [strategy], "arms": list(CONDITIONS["arms"] if arms is None else arms), "rule": None,
                           "churn_model": "hist_gb", "budget": {"mode": "c_rule", "krw": None, "c_rule_krw": planning, "planning_krw": planning}}}
        if strategy is not None:
            if assignment is not None:
                applied["assignment_id"] = row["assignment_id"] if assignment == "same" else assignment
            if costs is not None:
                applied["costs"] = dict(CONDITIONS["costs"]) if costs == "same" else costs
        return {"index": index, "kind": "advance", "days": days, "at": at, "end": "2025-12-21T00:00:00+09:00",
                "applied": applied, "metrics": {"contribution_profit": cell(profit)}}

    def test_an_entry_copies_what_the_experiment_measured_and_what_then_happened(self):
        entry = lab_auto.decision_entry(self.source(), self.advance(2, 1200.0), "S3")
        self.assertEqual((entry["from_step"], entry["advance_step"], entry["engine_pick"], entry["applied"], entry["followed"]),
                         (1, 2, "S3", "S3", True))
        self.assertEqual(entry["conditions"], {"verified": True, "reason": None})
        self.assertEqual(entry["measured"]["incremental_profit"]["value"], 200.0)
        self.assertEqual(entry["measured"]["vs_no_action"]["value"], 300.0)
        self.assertEqual(entry["realized"]["contribution_profit"]["value"], 1200.0)
        self.assertIs(entry["realized"]["matches_experiment"], True)
        self.assertEqual(entry["realized"]["note"], lab_auto.REALIZED_NOTE)

    def test_a_different_choice_and_a_different_outcome_are_recorded_as_such(self):
        other = lab_auto.decision_entry(self.source(), self.advance(2, 1000.0, "S1"), "S1")
        self.assertEqual((other["applied"], other["followed"], other["conditions"]["verified"]), ("S1", False, True))
        self.assertEqual(other["measured"]["incremental_profit"]["value"], 0.0)
        nothing = lab_auto.decision_entry(self.source(), self.advance(2, 950.0, None), None)   # 보내지 않고 진행 — 기간만 같으면 된다
        self.assertEqual((nothing["applied"], nothing["measured"]["incremental_profit"]["value"]), ("S0", -100.0))
        self.assertIs(nothing["conditions"]["verified"], True)
        self.assertIs(nothing["realized"]["matches_experiment"], False)                         # 실험은 900, 본선은 950
        unknown = lab_auto.decision_entry(self.source(), self.advance(2, None, "S3"), "S5")     # 그 실험에 없던 전략 · 재지 못한 본선
        self.assertEqual(unknown["measured"]["incremental_profit"]["status"], "not_run")
        self.assertIsNone(unknown["realized"]["matches_experiment"])

    def test_an_application_under_other_conditions_is_never_called_the_same(self):
        """리뷰 반례(#381): 7일 · 모델 A · 예산 100 · T2 로 견준 것을 42일 · 모델 B · 예산 200 · T3 으로 적용 — 두 금액이 같아도 일치가 아니다."""
        source = self.source(days=7)
        for item in source["strategies"]:
            item["metrics"]["contribution_profit"] = cell(0.0)
        cases = {
            "기간": self.advance(2, 0.0, days=42),
            "예측 모델": self.advance(2, 0.0, days=7, models={"path": "models/SP-y", "trained_run": "SP-y"}),
            "예산 상한": self.advance(2, 0.0, days=7, planning=200.0),
            "고를 수 있는 처치": self.advance(2, 0.0, days=7, arms=["T3"]),
            "대상 고객 수": self.advance(2, 0.0, days=7, n=99),
            "처치 구성": self.advance(2, 0.0, days=7, mix={"T3": 12}),
            "계획 비용": self.advance(2, 0.0, days=7, planned=999.0),
            "시작 시각": self.advance(2, 0.0, days=7, at="2025-11-10T00:00:00+09:00"),      # 길이는 같고 하루 늦게 시작
            "처치별 비용 가정": self.advance(2, 0.0, days=7, costs={"T3": 7031.0}),
            "고객별 배정": self.advance(2, 0.0, days=7, assignment="plan-other"),
        }
        for label, step in cases.items():
            with self.subTest(differs=label):
                entry = lab_auto.decision_entry(source, step, "S3")
                self.assertIs(entry["conditions"]["verified"], False)
                self.assertIn(label, entry["conditions"]["reason"])
                self.assertIsNone(entry["realized"]["matches_experiment"], "조건이 다른 적용을 「실험에서 잰 값과 같음」으로 불렀다")
                step["decided"] = entry
                total = lab_auto.build_ledger([{"index": 0, "kind": "create"}, source, step])["totals"]["vs_rule"]
                self.assertEqual((total["status"], total["value"]), ("not_run", None), "조건이 다른 적용의 금액을 합계에 넣었다")
                self.assertIn("대조하지 못했거나 달라서", total["reason"])
        same = lab_auto.decision_entry(source, self.advance(2, 0.0, days=7), "S3")
        self.assertIs(same["conditions"]["verified"], True)
        self.assertIs(same["realized"]["matches_experiment"], True)

    def test_what_cannot_be_checked_is_left_unjudged(self):
        bare = {"index": 2, "kind": "advance", "days": 42, "applied": {"id": "S3"}, "metrics": {"contribution_profit": cell(1200.0)}}
        entry = lab_auto.decision_entry(self.source(), bare, "S3")             # 적용 조건 기록이 없는 진행 단계
        self.assertIsNone(entry["conditions"]["verified"])
        self.assertIn("대조하지 못한 것", entry["conditions"]["reason"])
        self.assertIsNone(entry["realized"]["matches_experiment"])
        bare["decided"] = entry
        ledger = lab_auto.build_ledger([self.source(), bare])
        self.assertEqual(ledger["totals"]["vs_rule"]["status"], "not_run")
        orphan = dict(bare, decided={**entry, "from_step": 77})                 # 출처 단계가 없는 결정
        lost = lab_auto.build_ledger([orphan])
        self.assertEqual(lost["entries"][0]["conditions"], {"verified": None, "reason": "출처 자동 실험 단계를 찾지 못했다"})
        self.assertEqual(lost["totals"]["vs_rule"]["status"], "not_run")

    def test_same_counts_and_cost_do_not_make_the_same_assignment(self):
        """재리뷰 반례(#381): A→T2 · B→T3 으로 견준 뒤 A 를 C 로 바꾸거나 A · B 의 처치를 맞바꿔도 대상 수 · 처치별 수 · 비용 합이 같다."""
        when = at_time()
        measured = {"C00000001": "T2", "C00000002": "T3"}
        swapped_customer = {"C00000003": "T2", "C00000002": "T3"}
        swapped_arms = {"C00000001": "T3", "C00000002": "T2"}
        costs = {"T0": 0.0, "T2": 10.0, "T3": 20.0}
        row = lab.strategy_entry("S3", measured, costs, when)
        self.assertRegex(row["assignment_id"], r"^\d+-[0-9a-f]{16}$")
        self.assertEqual(row["assignment_id"], lab.strategy_entry("S3", dict(reversed(list(measured.items()))), costs, when)["assignment_id"],
                         "같은 배정인데 순서에 따라 식별값이 달라진다")
        source = self.source(days=7)
        source["conditions"] = {**CONDITIONS, "costs": costs}
        s3 = next(r for r in source["strategies"] if r["id"] == "S3")
        s3.update(row, status="ok", metrics={"contribution_profit": cell(0.0)})
        for label, plan in {"고객 교체": swapped_customer, "처치 맞바꿈": swapped_arms}.items():
            with self.subTest(case=label):
                again = lab.strategy_entry("S3", plan, costs, when)
                self.assertEqual((again["n_targeted"], again["treatment_mix"], again["planned_cost_krw"]),
                                 (row["n_targeted"], row["treatment_mix"], row["planned_cost_krw"]), "반례가 되려면 수 · 구성 · 비용 합이 같아야 한다")
                self.assertNotEqual(again["assignment_id"], row["assignment_id"])
                # 적용 직전 — 바뀐 배정은 적용하지 않는다
                with self.assertRaises(lab.LabError) as caught:
                    lab_auto._cycle_checks(source, "S3")(again, {"models": dict(MODELS), "costs": costs, "budget": {"planning_krw": 50.0}})
                self.assertIn("고객 또는 처치가 다르다", str(caught.exception))
                # 장부 — 이미 그렇게 적용된 기록은 일치로 부르지도 더하지도 않는다
                step = self.advance(2, 0.0, days=7, costs=costs)
                step["applied"].update(again)
                entry = lab_auto.decision_entry(source, step, "S3")
                self.assertEqual(entry["conditions"], {"verified": False, "reason": "그 자동 실험과 다른 것: 고객별 배정"})
                self.assertIsNone(entry["realized"]["matches_experiment"])
                step["decided"] = entry
                self.assertEqual(lab_auto.build_ledger([source, step])["totals"]["vs_rule"]["status"], "not_run")
        same = self.advance(2, 0.0, days=7, costs=costs)
        same["applied"].update(lab.strategy_entry("S3", measured, costs, when))
        self.assertEqual(lab_auto.decision_entry(source, same, "S3")["conditions"], {"verified": True, "reason": None})
        # 다른 날의 같은 배정은 다른 배정이다(식별값에 배정 시각이 들어 있다)
        self.assertNotEqual(lab.strategy_entry("S3", measured, costs, when + lab.timedelta(days=1))["assignment_id"], row["assignment_id"])

    def test_an_empty_assignment_and_a_malformed_one_are_told_apart(self):
        when = at_time()
        empty = lab.assignment_id(when, {})
        self.assertRegex(empty, r"^\d+-empty$")                                  # 보낼 고객이 없는 배정 — 값이 있다
        self.assertEqual(empty, lab.assignment_id(when, {}))
        self.assertNotEqual(empty, lab.assignment_id(when + lab.timedelta(days=1), {}))
        self.assertIsNone(lab.assignment_id(when, {"A": "T2"}))                  # 형식이 맞지 않으면 근거가 없다(값을 지어내지 않는다)
        self.assertIsNone(lab.assignment_id(when.replace(tzinfo=None), {}))
        self.assertNotIn("assignment_id", lab.strategy_entry("S3", {}, {}))      # 시각을 주지 않으면 싣지 않는다

    def test_cost_per_treatment_and_start_time_are_part_of_the_conditions(self):
        """재리뷰 반례(#381): 합이 같은 10/20 ↔ 11/19 · 적용 쪽 비용 기록 결손 · 길이는 같고 시작이 하루 다른 기록."""
        source = self.source()
        source["conditions"] = {**CONDITIONS, "costs": {"T2": 10.0, "T3": 20.0}}
        other = lab_auto.decision_entry(source, self.advance(2, 1200.0, costs={"T2": 11.0, "T3": 19.0}), "S3")
        self.assertEqual(other["conditions"], {"verified": False, "reason": "그 자동 실험과 다른 것: 처치별 비용 가정"})
        missing = lab_auto.decision_entry(source, self.advance(2, 1200.0, costs=None), "S3")
        self.assertEqual(missing["conditions"], {"verified": None, "reason": "기록이 없어 대조하지 못한 것: 처치별 비용 가정"})
        self.assertIsNone(missing["realized"]["matches_experiment"])
        arms = lab_auto.decision_entry(source, self.advance(2, 1200.0, costs={"T2": 10.0}), "S3")      # 처치 하나의 단가가 빠졌다
        self.assertIs(arms["conditions"]["verified"], False)
        late = lab_auto.decision_entry(source, self.advance(2, 1200.0, costs={"T2": 10.0, "T3": 20.0}, at="2025-11-10T00:00:00+09:00"), "S3")
        self.assertEqual(late["conditions"], {"verified": False, "reason": "그 자동 실험과 다른 것: 시작 시각"})
        idle = lab_auto.decision_entry(source, self.advance(2, 950.0, None, at="2025-11-10T00:00:00+09:00"), None)   # 보내지 않는 진행도 시각은 본다
        self.assertIs(idle["conditions"]["verified"], False)
        same = lab_auto.decision_entry(source, self.advance(2, 1200.0, costs={"T3": 20.0, "T2": 10.0}), "S3")
        self.assertEqual(same["conditions"], {"verified": True, "reason": None})

    def test_records_from_before_the_assignment_id_are_left_unjudged(self):
        """옛 기록(식별값 · 비용 기록이 없다)은 다시 대조할 근거가 없다 — 일치 판정과 합계에서 빠진다."""
        source = self.source()
        for item in source["strategies"]:
            item.pop("assignment_id")
        old = self.advance(2, 1200.0, assignment=None, costs=None)
        entry = lab_auto.decision_entry(source, old, "S3")
        self.assertIsNone(entry["conditions"]["verified"])
        self.assertEqual(entry["conditions"]["reason"], "기록이 없어 대조하지 못한 것: 처치별 비용 가정 · 고객별 배정")
        self.assertIsNone(entry["realized"]["matches_experiment"])
        old["decided"] = entry
        total = lab_auto.build_ledger([source, old])["totals"]["vs_rule"]
        self.assertEqual((total["status"], total["value"]), ("not_run", None))
        with self.assertRaises(lab.LabError) as caught:                          # 그런 실험으로는 적용도 하지 않는다
            row = next(r for r in self.source()["strategies"] if r["id"] == "S3")
            applied = {"n_targeted": row["n_targeted"], "treatment_mix": dict(row["treatment_mix"]), "planned_cost_krw": row["planned_cost_krw"],
                       "assignment_id": "plan-S3"}
            lab_auto._cycle_checks(source, "S3")(applied, {"models": dict(MODELS), "costs": dict(CONDITIONS["costs"]), "budget": {"planning_krw": 50.0}})
        self.assertIn("그 자동 실험의 기록에 고객별 배정의 식별값이 없어", str(caught.exception))
        self.assertIn("다시 돌린 뒤 결정한다", str(caught.exception))

    def test_totals_add_only_when_every_decision_is_verified_and_has_a_value(self):
        first = self.advance(2, 1200.0)
        first["decided"] = lab_auto.decision_entry(self.source(), first, "S3")
        second_source = self.source(index=3)
        second = self.advance(4, 1010.0, "S2")
        second["decided"] = lab_auto.decision_entry(second_source, second, "S2")
        steps = [{"index": 0, "kind": "create"}, self.source(), first, second_source, second,
                 {"index": 5, "kind": "advance", "metrics": {}}]                              # 직접 진행 — 결정이 아니다
        ledger = lab_auto.build_ledger(steps)
        self.assertEqual((ledger["n_decisions"], ledger["n_followed"]), (2, 1))
        self.assertEqual(ledger["totals"]["vs_rule"], {"status": "ok", "value": 210.0, "reason": None})
        self.assertEqual(ledger["totals"]["vs_no_action"]["value"], 410.0)
        self.assertEqual(ledger["basis"], lab_auto.LEDGER_BASIS)
        self.assertIn("기존 규칙만 쓴 세계와의 차이와는 다를 수 있습니다", lab_auto.LEDGER_BASIS)
        self.assertEqual(lab_auto.build_ledger(steps), ledger, "같은 단계 목록에서 장부가 달라진다")

        # 장부는 저장된 줄이 아니라 단계 기록에서 다시 만든다 — 저장된 줄을 고쳐 써도 합계가 따라가지 않는다
        first["decided"] = {**first["decided"], "measured": {"incremental_profit": cell(99999.0)}, "conditions": {"verified": True}}
        self.assertEqual(lab_auto.build_ledger(steps)["totals"]["vs_rule"]["value"], 210.0)

        third_source = self.source(index=6)
        third = self.advance(7, None, "S3")
        third["decided"] = lab_auto.decision_entry(third_source, third, "S5")                 # 그 실험에 결과가 없는 전략
        partial = lab_auto.build_ledger(steps + [third_source, third])
        self.assertEqual((partial["totals"]["vs_rule"]["status"], partial["totals"]["vs_rule"]["value"]), ("not_run", None))
        self.assertIn("3번 중 1번", partial["totals"]["vs_rule"]["reason"])
        empty = lab_auto.build_ledger([{"index": 0, "kind": "create"}])
        self.assertEqual((empty["n_decisions"], empty["totals"]["vs_rule"]["status"]), (0, "not_run"))

    def test_the_check_before_applying_stops_anything_that_is_not_the_experiment(self):
        source = self.source()
        check = lab_auto._cycle_checks(source, "S3")
        row = next(r for r in source["strategies"] if r["id"] == "S3")
        applied = {"n_targeted": row["n_targeted"], "treatment_mix": dict(row["treatment_mix"]), "planned_cost_krw": row["planned_cost_krw"],
                   "assignment_id": row["assignment_id"]}
        point = {"models": dict(MODELS), "costs": dict(CONDITIONS["costs"]), "budget": {"planning_krw": 50.0}}
        check(applied, point)                                                     # 같으면 지나간다
        for label, (a, pt) in {
            "예측 모델": (applied, {**point, "models": {"path": "models/SP-y"}}),
            "비용 가정": (applied, {**point, "costs": {"T3": 3030.0}}),
            "예산 상한": (applied, {**point, "budget": {"planning_krw": 200.0}}),
            "배정": ({**applied, "n_targeted": 99}, point),
            "고객별 배정": ({**applied, "assignment_id": "plan-other"}, point),
            "식별값 없음": ({k: v for k, v in applied.items() if k != "assignment_id"}, point),
        }.items():
            with self.subTest(differs=label), self.assertRaises(lab.LabError) as caught:
                check(a, pt)
            self.assertIn("다시 돌린 뒤 결정한다", str(caught.exception))


class FakeJob:
    def __init__(self):
        self.seen = []

    def progress(self, **fields):
        self.seen.append(json.loads(json.dumps(fields)))


@unittest.skipUnless(HAS_DEPS, "pandas · PyYAML 이 없다 — 실행 루프를 불러올 수 없다")
class Progress(unittest.TestCase):
    def test_board_moves_one_phase_at_a_time_and_counts_parallel_worlds(self):
        job = FakeJob()
        board = lab_auto.Board(job, lab_auto.PHASES_AUTO, "auto")
        self.assertEqual({p["status"] for p in job.seen[-1]["phases"]}, {"pending"})
        self.assertEqual((job.seen[-1]["kind"], job.seen[-1]["command"]), ("auto", "auto"))
        board.start("create", "1,000명")
        board.start("history")
        statuses = {p["key"]: p["status"] for p in job.seen[-1]["phases"]}
        self.assertEqual((statuses["create"], statuses["history"], statuses["predict"]), ("done", "running", "pending"))
        board.plan_branches(2)
        board.branch("S0")
        self.assertEqual(job.seen[-1]["branches"], {"total": 2, "done": [], "current": "S0"})
        board.branch("S0", done=True)
        self.assertEqual(job.seen[-1]["branches"], {"total": 2, "done": ["S0"], "current": None})
        board.skip("budget", "예산을 쓰는 전략이 없다")
        board.finish_all()
        final = {p["key"]: p["status"] for p in job.seen[-1]["phases"]}
        self.assertEqual(final["budget"], "skipped")
        self.assertEqual({v for k, v in final.items() if k != "budget"}, {"done"})

    def test_cycle_phases_start_with_applying_the_choice(self):
        self.assertEqual(lab_auto.PHASES_CYCLE[0][0], "apply")
        self.assertEqual(lab_auto.PHASES_CYCLE[1:], lab_auto.PHASES_EXPLORE)
        self.assertEqual(lab_auto.PORTFOLIO, ("S0", "S1", "S2", "S3", "S4", "S5", "S6"))
        self.assertEqual(lab_auto.BUDGET_SHARES, (0.5, 1.0, 2.0))       # SRS OPT-005 의 50 · 100 · 200%


@unittest.skipUnless(HAS_DEPS, "pandas · PyYAML 이 없다 — 실행 루프를 불러올 수 없다")
class Refusals(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"AIROI_LAB_RESULTS": str(Path(self.tmp.name) / "results"),
                                               "AIROI_LAB_DATA": str(Path(self.tmp.name) / "data")})
        patcher.start()
        self.addCleanup(patcher.stop)

    def world(self, world_id, steps, now="2025-11-09T00:00:00+09:00"):
        body = {"lab": lab.LAB, "world_id": world_id, "status": "ready",
                "timeline": {"start": "2025-01-01T00:00:00+09:00", "now": now},
                "state": {"state_id": "s", "main_root": str(lab.data_root() / world_id / "raw" / "main"), "main_run_id": "r"},
                "config": {"seed": 7}, "steps": steps}
        lab.write_json(lab.world_dir(world_id) / "world.json", body)

    def run_main(self, argv):
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            code = lab.main(argv)
        return code, json.loads((lab.world_dir(argv[2]) / "job.json").read_text(encoding="utf-8"))

    def test_cycle_only_follows_an_automatic_experiment_of_the_present(self):
        explore = {"index": 1, "kind": "explore", "at": "2025-11-09T00:00:00+09:00"}
        self.world("W-a", [{"index": 0, "kind": "create"}, {"index": 1, "kind": "compare", "at": "2025-11-09T00:00:00+09:00"}])
        code, job = self.run_main(["cycle", "--world", "W-a", "--from-step", "1", "--strategy", "S3"])
        self.assertEqual((code, job["status"]), (2, "refused"))
        self.assertIn("자동 실험 단계가 아니다", job["error"])

        self.world("W-b", [{"index": 0, "kind": "create"}, explore], now="2025-12-21T00:00:00+09:00")
        code, job = self.run_main(["cycle", "--world", "W-b", "--from-step", "1", "--strategy", "S3"])
        self.assertEqual((code, job["status"]), (2, "refused"))
        self.assertIn("이미 진행됐다", job["error"])

        self.world("W-c", [{"index": 0, "kind": "create"}, explore])
        code, job = self.run_main(["cycle", "--world", "W-c", "--from-step", "1", "--strategy", "RULE"])
        self.assertEqual((code, job["status"]), (2, "refused"))
        self.assertIn("적용할 수 없는 전략", job["error"])
        for world_id in ("W-a", "W-b", "W-c"):
            self.assertFalse(lab.lab_launch.lock_path(world_id).exists())

    def test_experiment_length_is_bounded_before_anything_runs(self):
        self.world("W-d", [{"index": 0, "kind": "create"}])
        for argv in (["explore", "--world", "W-d", "--days", "3"], ["explore", "--world", "W-d", "--days", "999"]):
            with self.subTest(argv=argv):
                code, job = self.run_main(argv)
                self.assertEqual((code, job["status"]), (2, "refused"))     # 접수한 뒤 거절 — 진행 기록에 남는다
                self.assertIn("실험 기간", job["error"])
                self.assertFalse(lab.lab_launch.lock_path("W-d").exists())

    def test_cycle_applies_only_under_the_experiments_own_period_and_conditions(self):
        """리뷰 P2(#381): 화면은 「7일 뒤」라고 보였는데 42일이 적용됐다 — 기간과 조건은 그 실험의 기록에서만 온다."""
        now = "2025-11-09T00:00:00+09:00"
        explore = {"index": 1, "kind": "explore", "at": now, "days": 7, "models": {"path": "models/SP-x"},
                   "conditions": {"arms": ["T2"], "churn_model": "hist_gb", "budget": {"mode": "explicit", "krw": 100, "planning_krw": 100.0}, "costs": {}},
                   "strategies": [{"id": "S3", "status": "ok"}, {"id": "S5", "status": "not_run", "reason": "모델이 없다"}]}
        self.world("W-e", [{"index": 0, "kind": "create"}, explore])
        code, job = self.run_main(["cycle", "--world", "W-e", "--from-step", "1", "--strategy", "S3", "--days", "42"])
        self.assertEqual((code, job["status"]), (2, "refused"))
        self.assertIn("7일로 견줬다", job["error"])
        code, job = self.run_main(["cycle", "--world", "W-e", "--from-step", "1", "--strategy", "S5"])
        self.assertEqual((code, job["status"]), (2, "refused"))
        self.assertIn("끝나지 않았다", job["error"])

        self.world("W-f", [{"index": 0, "kind": "create"}, {**explore, "conditions": {}}])
        code, job = self.run_main(["cycle", "--world", "W-f", "--from-step", "1", "--strategy", "S3"])
        self.assertEqual((code, job["status"]), (2, "refused"))
        self.assertIn("조건 기록이 온전하지 않다", job["error"])
        self.world("W-g", [{"index": 0, "kind": "create"}, {k: v for k, v in explore.items() if k != "days"}])
        code, job = self.run_main(["cycle", "--world", "W-g", "--from-step", "1", "--strategy", "S3"])
        self.assertEqual((code, job["status"]), (2, "refused"))
        self.assertIn("기간 기록이 없다", job["error"])

        # 같은 기간이면 그 실험의 조건으로 진행 명령을 만든다 — 엔진 대신 대역을 끼워 넘어가는 인자만 본다
        seen = {}

        def fake_advance(ns, outer=None, before_apply=None, before_save=None):
            seen.update(days=ns.days, strategy=ns.strategy, arms=ns.arms, budget_krw=ns.budget_krw, churn_model=ns.churn_model,
                        checks=before_apply is not None, attach=before_save is not None)
            raise lab.LabError("대역 — 여기서 멈춘다")

        with mock.patch.object(lab, "cmd_advance", fake_advance):
            code, job = self.run_main(["cycle", "--world", "W-e", "--from-step", "1", "--strategy", "S3"])
        self.assertEqual(seen, {"days": 7, "strategy": "S3", "arms": "T2", "budget_krw": 100, "churn_model": "hist_gb", "checks": True, "attach": True})

    # ── 적용이 저장됐는가 — 뒤의 실패와 따로 가른다(#381 재리뷰 P2) ──────────────────────────────
    def cycle_world(self, world_id):
        explore = {"index": 1, "kind": "explore", "at": AT, "days": 7, "models": {"path": "models/SP-x"},
                   "conditions": {"arms": ["T2"], "churn_model": "hist_gb", "budget": {"mode": "explicit", "krw": 100, "planning_krw": 100.0},
                                  "costs": {"T2": 10.0}},
                   "strategies": [{"id": "S3", "status": "ok"}], "decision": {"pick": "S3", "verdict": "candidate"}}
        self.world(world_id, [{"index": 0, "kind": "create"}, explore])

    @staticmethod
    def advance_double(stop=None, on_saved=None):
        """`cmd_advance` 의 대역 — 실제와 같은 순서(본선을 바꾼다고 적는다 → 단계를 붙인다 → `before_save` → 한 번에 쓴다)."""
        def fake(ns, outer=None, before_apply=None, before_save=None):
            outer.stage("대역 — 예측")
            if stop == "before_apply":
                raise lab.LabError("대역 — 배정이 그 실험과 다르다")
            outer.progress(main_line="changing")
            if stop == "before_save":
                raise OSError("대역 — 세계 기록을 쓰지 못했다")
            record = json.loads((lab.world_dir(ns.world) / "world.json").read_text(encoding="utf-8"))
            step = {"index": len(record["steps"]), "kind": "advance", "at": AT, "end": "2025-11-16T00:00:00+09:00", "days": ns.days,
                    "applied": {"id": ns.strategy}, "metrics": {}}
            record["steps"].append(step)
            record["timeline"]["now"] = step["end"]
            before_save(record, step)
            lab.write_json(lab.world_dir(ns.world) / "world.json", record)
            if on_saved is not None:
                on_saved()
            return ns.world
        return fake

    def test_a_saved_application_is_known_without_reading_the_world_again(self):
        """재리뷰 반례: 단계 · 결정 · 장부를 저장한 직후 세계 기록 읽기만 실패 — 적용은 끝났다고 남아야 한다."""
        self.cycle_world("W-h")
        real_read = lab.read_world
        state = {"saved": False}

        def read(world_id):
            if state["saved"]:
                raise OSError("대역 — 저장 뒤에는 읽지 못한다")
            return real_read(world_id)

        with mock.patch.object(lab, "cmd_advance", self.advance_double(on_saved=lambda: state.update(saved=True))), \
                mock.patch.object(lab, "read_world", read):
            code, job = self.run_main(["cycle", "--world", "W-h", "--from-step", "1", "--strategy", "S3"])
        self.assertEqual((code, job["status"]), (1, "failed"))
        self.assertIn("저장 뒤에는 읽지 못한다", job["error"])
        self.assertEqual(job["progress"]["applied"], {"step": 2, "strategy": "S3", "at": AT, "end": "2025-11-16T00:00:00+09:00", "days": 7})
        self.assertEqual(job["progress"]["apply_state"]["state"], "applied")
        saved = real_read("W-h")
        self.assertEqual(saved["steps"][2]["job_id"], job["job_id"], "적용 단계에 이 명령의 식별자가 함께 저장되지 않았다")
        self.assertEqual(saved["steps"][2]["decided"]["from_step"], 1)
        self.assertEqual(saved["ledger"]["n_decisions"], 1)

    def test_a_failure_before_anything_was_applied_says_so(self):
        self.cycle_world("W-i")
        with mock.patch.object(lab, "cmd_advance", self.advance_double(stop="before_apply")):
            code, job = self.run_main(["cycle", "--world", "W-i", "--from-step", "1", "--strategy", "S3"])
        self.assertEqual((code, job["status"]), (2, "failed"))                  # 예측까지 돌았다 — 거절이 아니라 실패다
        self.assertEqual(job["progress"]["apply_state"], {"state": "not_applied", "reason": None})
        self.assertNotIn("applied", job["progress"])
        self.assertEqual(len(lab.read_world("W-i")["steps"]), 2)
        # 접수하자마자 거절된 결정도 같다 — 아무것도 적용되지 않았다
        code, job = self.run_main(["cycle", "--world", "W-i", "--from-step", "1", "--strategy", "RULE"])
        self.assertEqual((job["status"], job["progress"]["apply_state"]["state"]), ("refused", "not_applied"))

    def test_a_failure_after_the_main_line_started_changing_is_not_called_unchanged(self):
        """본선 진행 · 상태 저장은 세계 기록의 교체보다 앞선다 — 그 사이에 멈추면 「세계가 그대로」라고 말할 근거가 없다."""
        self.cycle_world("W-j")
        with mock.patch.object(lab, "cmd_advance", self.advance_double(stop="before_save")):
            code, job = self.run_main(["cycle", "--world", "W-j", "--from-step", "1", "--strategy", "S3"])
        self.assertEqual((code, job["status"]), (1, "failed"))
        self.assertEqual(job["progress"]["apply_state"], {"state": "unknown", "reason": lab_auto.APPLY_UNSAVED})
        self.assertNotIn("applied", job["progress"])

    def test_an_unreadable_world_record_leaves_the_application_unknown(self):
        self.cycle_world("W-k")
        self.assertEqual(lab_auto.apply_state("W-k", "job-x", {}), {"state": "not_applied", "reason": None})
        self.assertEqual(lab_auto.apply_state("W-k", "job-x", {"main_line": "changing"})["state"], "unknown")
        record = lab.read_world("W-k")
        record["steps"].append({"index": 2, "kind": "advance", "job_id": "job-x", "at": AT, "end": "2025-11-16T00:00:00+09:00"})
        lab.write_json(lab.world_dir("W-k") / "world.json", record)
        self.assertEqual(lab_auto.apply_state("W-k", "job-x", {"main_line": "changing"}),
                         {"state": "applied", "reason": None, "step": 2, "at": AT, "end": "2025-11-16T00:00:00+09:00"})
        self.assertEqual(lab_auto.apply_state("W-k", "job-other", {})["state"], "not_applied")     # 다른 명령의 단계는 근거가 아니다
        with mock.patch.object(lab, "read_world", side_effect=OSError("읽지 못했다")):
            unreadable = lab_auto.apply_state("W-k", "job-x", {})
        self.assertEqual(unreadable["state"], "unknown")
        self.assertIn("세계 기록을 읽지 못했다", unreadable["reason"])

    def test_the_closing_hook_never_blocks_the_failure_record(self):
        self.world("W-l", [{"index": 0, "kind": "create"}])
        job = lab.Job("W-l", "advance", {})
        job.before_fail = lambda error: (_ for _ in ()).throw(RuntimeError("덧붙일 기록을 만들지 못했다"))
        job.fail(lab.LabError("멈춘다"))
        closed = json.loads((lab.world_dir("W-l") / "job.json").read_text(encoding="utf-8"))
        self.assertEqual((closed["status"], closed["error"]), ("refused", "멈춘다"))
        self.assertFalse(lab.lab_launch.lock_path("W-l").exists())

    def test_a_progress_write_failure_before_the_next_experiment_is_not_an_experiment_failure(self):
        """재리뷰 P3: 적용 · 결정 · 장부가 저장된 뒤 진행 기록 쓰기만 한 번 실패 — 다음 자동 실험에는 들어가지 않았다."""
        self.cycle_world("W-m")
        real_write = lab.write_json
        armed = {"on": False}

        def write(path, body):
            if armed["on"] and path.name == "job.json":
                armed["on"] = False
                raise OSError("대역 — 진행 기록을 쓰지 못했다")
            real_write(path, body)

        explored = mock.Mock(side_effect=AssertionError("다음 자동 실험에 들어갔다"))
        with mock.patch.object(lab, "cmd_advance", self.advance_double(on_saved=lambda: armed.update(on=True))), \
                mock.patch.object(lab, "write_json", write), mock.patch.object(lab_auto, "explore", explored):
            code, job = self.run_main(["cycle", "--world", "W-m", "--from-step", "1", "--strategy", "S3"])
        explored.assert_not_called()
        self.assertEqual((code, job["status"]), (1, "failed"))
        self.assertIn("진행 기록을 쓰지 못했다", job["error"])
        self.assertEqual(job["progress"]["apply_state"]["state"], "applied")      # 적용은 저장됐다
        self.assertEqual(job["progress"]["applied"]["step"], 2)
        self.assertNotIn("next_experiment", job["progress"], "시작하지 않은 다음 실험을 시작했다고 적었다")

        # 견줄 것 — 다음 자동 실험에 들어간 뒤의 실패는 그렇게 적힌다
        self.cycle_world("W-n")
        with mock.patch.object(lab, "cmd_advance", self.advance_double()), \
                mock.patch.object(lab_auto, "explore", side_effect=RuntimeError("대역 — 실험이 실패했다")):
            code, job = self.run_main(["cycle", "--world", "W-n", "--from-step", "1", "--strategy", "S3"])
        self.assertEqual((job["status"], job["progress"]["next_experiment"], job["progress"]["apply_state"]["state"]), ("failed", "started", "applied"))


def main_root_of(world_id):
    return lab.data_root() / world_id / "raw" / "main"


def write_run(world_id, run_id, parent, day):
    """본선 루트에 실행 기록 하나와 그 실행이 쓴 파티션 하나를 만든다 — 측정 계층의 계보 대조가 읽는 모양 그대로."""
    root = main_root_of(world_id)
    name = f"events/date={day}/part-00000.jsonl"
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text("{}\n", encoding="utf-8")
    (root / "runs").mkdir(parents=True, exist_ok=True)
    (root / "runs" / f"run-{run_id}.json").write_text(json.dumps({"run_id": run_id, "parent_run_id": parent, "files": [name]}), encoding="utf-8")


class Killed(BaseException):
    """강제 종료의 대역 — `except Exception` 에 잡히지 않아 명령이 닫는 기록을 남기지 못한다."""


@unittest.skipUnless(HAS_DEPS, "pandas · PyYAML 이 없다 — 실행 루프를 불러올 수 없다")
class Hold(unittest.TestCase):
    """확인하지 못한 적용은 보류로 남고, 본선을 맞대 본 뒤에만 풀린다(#381 재리뷰 P2).

    실제 `cmd_advance` 를 돌린다 — 시뮬레이터만 대역이다(진행하면 본선 루트에 실행 기록을 하나 더 쓴다).
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"AIROI_LAB_RESULTS": str(Path(self.tmp.name) / "results"),
                                               "AIROI_LAB_DATA": str(Path(self.tmp.name) / "data")})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.advanced = 0

    def world(self, world_id, main_line=True):
        explore = {"index": 1, "kind": "explore", "at": AT, "days": 7, "models": {"path": "models/SP-x"},
                   "conditions": {"arms": ["T2"], "churn_model": "hist_gb", "budget": {"mode": "explicit", "krw": 100, "planning_krw": 100.0},
                                  "costs": {"T2": 10.0}},
                   "strategies": [{"id": "S0", "status": "ok"}], "decision": {"pick": "S0", "verdict": "keep_rule"}}
        body = {"lab": lab.LAB, "world_id": world_id, "status": "ready", "timeline": {"start": "2025-01-01T00:00:00+09:00", "now": AT},
                "state": {"state_id": "state-1", "main_root": str(main_root_of(world_id)), "main_run_id": "r1"},
                "config": {"seed": 7}, "steps": [{"index": 0, "kind": "create"}, explore]}
        lab.write_json(lab.world_dir(world_id) / "world.json", body)
        if main_line:
            write_run(world_id, "r1", None, "2025-11-08")

    def engine(self, world_id, *, advance_fails=False, world_write_fails=False, hold_write_fails=False, killed=False):
        """시뮬레이터 대역과 함께 `lab.main` 을 돌릴 패치 묶음.

        ``hold_write_fails`` 는 보류 기록(`hold.json`) 쓰기를 실패시킨다 — ``True`` 면 늘, 숫자면 그만큼 성공한 뒤부터.
        ``killed`` 는 진행 도중의 강제 종료를 흉내 낸다(닫는 기록을 남기지 못하고 끝난다).
        """
        from types import SimpleNamespace

        case = self
        hold_writes = {"left": None if hold_write_fails is True else hold_write_fails if type(hold_write_fails) is int else -1}

        class Sim:
            @staticmethod
            def advance(days):
                case.hold_at_change = case.hold(world_id)          # 본선을 바꾸는 호출이 불린 순간의 보류 기록
                if killed:
                    raise Killed("대역 — 진행 도중 프로세스가 죽었다")
                if advance_fails:
                    raise OSError("대역 — 진행하다 멈췄다(아무것도 쓰지 못했다)")
                case.advanced += 1
                write_run(world_id, f"r{case.advanced + 1}", f"r{case.advanced}", f"2025-11-{8 + case.advanced:02d}")
                return SimpleNamespace(run_id=f"r{case.advanced + 1}", start=at_time(), end=at_time() + lab.timedelta(days=days), event_count=1)

            @staticmethod
            def save_state():
                return f"state-{case.advanced + 1}"

        real_write = lab.write_json

        def write(path, body):
            if world_write_fails and path.name == "world.json":
                raise OSError("대역 — 세계 기록을 쓰지 못했다")
            if path.name == lab.HOLD_FILE and hold_writes["left"] != -1:
                if hold_writes["left"] is None or hold_writes["left"] == 0:
                    raise OSError("대역 — 보류 기록을 쓰지 못했다")
                hold_writes["left"] -= 1
            real_write(path, body)

        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.object(lab, "sim", Sim))
        stack.enter_context(mock.patch.object(lab, "resume", lambda world: (main_root_of(world_id), at_time())))
        stack.enter_context(mock.patch.object(lab, "window_metrics", lambda start, end: ({"contribution_profit": cell(0.0)}, None)))
        stack.enter_context(mock.patch.object(lab, "write_json", write))
        stack.enter_context(mock.patch.object(lab_auto, "explore", lambda *a, **k: {}))
        return stack

    def run_main(self, argv):
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            code = lab.main(argv)
        return code, json.loads((lab.world_dir(argv[2]) / "job.json").read_text(encoding="utf-8"))

    def hold(self, world_id):
        path = lab.hold_path(world_id)
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    CYCLE = ["cycle", "--world", "W", "--from-step", "1", "--strategy", "S0"]

    def cycle(self, world_id):
        return self.run_main(["cycle", "--world", world_id, "--from-step", "1", "--strategy", "S0"])

    def test_main_line_check_reads_the_lineage_and_never_guesses(self):
        self.world("W-a")
        record = lab.read_world("W-a")
        same = lab.main_line_check(record)
        self.assertEqual((same["state"], same["recorded_run_id"], same["head_run_id"], same["reason"]), ("same", "r1", "r1", None))
        write_run("W-a", "r2", "r1", "2025-11-09")                               # 본선만 한 번 더 진행됐다
        ahead = lab.main_line_check(record)
        self.assertEqual((ahead["state"], ahead["head_run_id"]), ("ahead", "r2"))
        self.assertIn("세계 기록만 저장되지 않았다", ahead["reason"])
        stray = main_root_of("W-a") / "events" / "date=2025-11-10" / "part-00000.jsonl"   # 어떤 실행도 주장하지 않는 파티션 — 쓰다 만 흔적
        stray.parent.mkdir(parents=True)
        stray.write_text("{}\n", encoding="utf-8")
        self.assertEqual(lab.main_line_check(record)["state"], "damaged")
        stray.unlink()
        self.assertEqual(lab.main_line_check({**record, "state": {**record["state"], "main_run_id": "r9"}})["state"], "damaged")   # 기록의 실행이 본선에 없다
        self.world("W-b", main_line=False)                                        # 실행 기록 폴더가 없다 — 통과가 아니라 「대조하지 못함」
        unknown = lab.main_line_check(lab.read_world("W-b"))
        self.assertEqual(unknown["state"], "unknown")
        self.assertIn("대조하지 못했다", unknown["reason"])
        self.assertEqual(lab.main_line_check({"state": {}})["state"], "unknown")

    def test_an_unsaved_application_is_held_and_cannot_be_submitted_again(self):
        """재리뷰 P2: 본선 진행 뒤 세계 기록 저장 실패 → 같은 결정을 다시 접수해도 적용하지 않고, 첫 명령의 기록이 사라지지 않는다."""
        self.world("W-c")
        with self.engine("W-c", world_write_fails=True):
            code, first = self.cycle("W-c")
        self.assertEqual((code, first["status"], self.advanced), (1, "failed", 1))
        self.assertEqual(first["progress"]["apply_state"]["state"], "unknown")
        self.assertEqual((first["progress"]["main_line"], first["progress"]["main_line_check"]["state"], first["progress"]["held"]), ("changing", "ahead", True))
        hold = self.hold("W-c")
        self.assertEqual((hold["status"], hold["by"]["job_id"], hold["by"]["command"], hold["main_line"]["state"]), ("held", first["job_id"], "cycle", "ahead"))
        self.assertEqual(hold["by"]["args"]["from_step"], 1)
        self.assertIn(lab.MAIN_LINE_UNSAVED, hold["reason"])
        self.assertEqual(len(lab.read_world("W-c")["steps"]), 2)                  # 세계 기록은 옛 상태 그대로다

        with self.engine("W-c"):                                                  # 쓰기는 이제 된다 — 같은 결정을 다시 접수한다
            code, again = self.cycle("W-c")
        self.assertEqual((code, again["status"], self.advanced), (2, "refused", 1), "보류 중인 세계에 다시 적용했다")
        self.assertIn("이어서 쓸 수 없다", again["error"])
        self.assertNotEqual(again["job_id"], first["job_id"])
        kept = self.hold("W-c")                                                   # 새 접수가 진행 기록은 덮어도 보류는 남는다
        self.assertEqual((kept["by"]["job_id"], kept["created_at"], kept["main_line"]["state"]), (first["job_id"], hold["created_at"], "ahead"))
        self.assertEqual(len(lab.read_world("W-c")["steps"]), 2)

        with self.engine("W-c"):                                                  # 직접 진행 · 일정 · 본선 확인도 같은 판정을 받는다
            for argv in (["advance", "--world", "W-c", "--days", "7"], ["schedule", "--world", "W-c", "--steps", "7:"], ["check", "--world", "W-c"]):
                with self.subTest(command=argv[0]):
                    code, job = self.run_main(argv)
                    self.assertEqual((code, job["status"], self.advanced), (2, "refused", 1))
                    self.assertIn("이어서 쓸 수 없다", job["error"])
        self.assertEqual(self.hold("W-c")["by"]["job_id"], first["job_id"])
        self.assertFalse(lab.lab_launch.lock_path("W-c").exists())

    def test_a_stop_confirmed_to_have_left_nothing_can_be_submitted_again(self):
        """적용 전에 멈췄다고 확인된 경우에는 재접수를 허용한다 — 본선을 바꾸기 시작한 뒤 멈췄어도 실행 기록이 그대로면 남은 것이 없다."""
        self.world("W-d")
        with self.engine("W-d", advance_fails=True):
            code, first = self.cycle("W-d")
        self.assertEqual((code, first["status"]), (1, "failed"))
        self.assertEqual((first["progress"]["main_line"], first["progress"]["main_line_check"]["state"]), ("unchanged", "same"))
        self.assertEqual(first["progress"]["apply_state"], {"state": "not_applied", "reason": lab_auto.APPLY_UNCHANGED})
        self.assertIsNone(self.hold("W-d"))
        with self.engine("W-d"):
            code, again = self.cycle("W-d")
        self.assertEqual((code, again["status"], self.advanced), (0, "done", 1))
        saved = lab.read_world("W-d")
        self.assertEqual((saved["steps"][2]["job_id"], saved["state"]["main_run_id"]), (again["job_id"], "r2"))
        self.assertEqual(lab.main_line_check(saved)["state"], "same")

    def test_an_unconfirmed_hold_is_released_only_by_a_check_that_passes(self):
        self.world("W-e", main_line=False)                                        # 본선에 실행 기록이 없어 대조할 수 없는 세계
        fake = Refusals.advance_double(stop="before_save")                       # 본선을 바꾸기 시작한 뒤 기록 저장 전에 멈춘다
        with mock.patch.object(lab, "cmd_advance", fake):
            code, first = self.cycle("W-e")
        self.assertEqual((first["status"], first["progress"]["apply_state"]["state"], first["progress"]["held"]), ("failed", "unknown", True))
        hold = self.hold("W-e")
        self.assertEqual((hold["by"]["job_id"], hold["main_line"]["state"]), (first["job_id"], "unknown"))

        with self.engine("W-e"):                                                  # 대조하지 못하는 동안은 계속 보류다
            for argv in (["cycle", "--world", "W-e", "--from-step", "1", "--strategy", "S0"], ["check", "--world", "W-e"]):
                code, job = self.run_main(argv)
                self.assertEqual((code, job["status"], self.advanced), (2, "refused", 0))
                self.assertIn("본선을 대조하지 못했다", job["error"])
        self.assertEqual(self.hold("W-e")["by"]["job_id"], first["job_id"])

        write_run("W-e", "r1", None, "2025-11-08")                               # 본선의 마지막 실행 기록이 세계 기록의 것과 같다고 확인되면
        with self.engine("W-e"):
            code, checked = self.run_main(["check", "--world", "W-e"])
        self.assertEqual((code, checked["status"], checked["progress"]["main_line_check"]["state"]), (0, "done", "same"))
        self.assertEqual(checked["progress"]["hold_released"]["by"]["job_id"], first["job_id"])
        self.assertIsNone(self.hold("W-e"))                                       # 풀린다
        with self.engine("W-e"):
            code, again = self.cycle("W-e")
        self.assertEqual((code, again["status"], self.advanced), (0, "done", 1))

    def test_a_main_line_command_releases_a_passing_hold_itself_and_an_unreadable_hold_still_holds(self):
        self.world("W-f")
        lab.write_hold("W-f", None, {"state": "unknown", "reason": "세계 기록을 읽지 못했다"}, "지난 명령의 적용을 확인하지 못했다")
        with self.engine("W-f"):
            code, job = self.cycle("W-f")                                         # 본선이 기록과 같다 — 풀고 진행한다
        self.assertEqual((code, job["status"], self.advanced), (0, "done", 1))
        self.assertEqual(job["progress"]["hold_released"]["reason"], "지난 명령의 적용을 확인하지 못했다")
        self.assertIsNone(self.hold("W-f"))

        self.world("W-g", main_line=False)
        lab.hold_path("W-g").write_text("{ 깨진 기록", encoding="utf-8")
        self.assertEqual(lab.read_hold("W-g")["status"], "held")                  # 읽지 못하는 보류 기록은 풀렸다고 보지 않는다
        with self.engine("W-g"):
            code, job = self.cycle("W-g")
        self.assertEqual((code, job["status"], self.advanced), (2, "refused", 1))

    def test_without_a_hold_an_uncheckable_world_is_not_stopped_but_a_checkable_mismatch_is(self):
        self.world("W-h", main_line=False)                                        # 보류도 없고 어긋났다는 근거도 없다 — 막지 않는다
        with self.engine("W-h"):
            code, asked = self.run_main(["check", "--world", "W-h"])              # 사람이 확인을 눌렀으면 「대조하지 못했다」고 알린다(보류는 걸지 않는다)
            self.assertEqual((code, asked["status"]), (2, "refused"))
            self.assertIn("본선을 대조하지 못했다", asked["error"])
            self.assertIsNone(self.hold("W-h"))
            code, job = self.cycle("W-h")
        self.assertEqual((code, job["status"], self.advanced), (0, "done", 1))

        self.world("W-i")                                                         # 진행 기록 없이 끝난 명령(강제 종료) — 본선만 앞서 있다
        write_run("W-i", "r2", "r1", "2025-11-09")
        before = self.advanced
        with self.engine("W-i"):
            code, job = self.cycle("W-i")
        self.assertEqual((code, job["status"], self.advanced), (2, "refused", before))
        self.assertEqual(job["progress"]["apply_state"]["state"], "not_applied")   # 이 명령은 아무것도 적용하지 않았다 — 보류는 따로 남는다
        hold = self.hold("W-i")
        self.assertEqual((hold["main_line"]["state"], hold["by"]["job_id"]), ("ahead", job["job_id"]))

    # ── 보류 기록을 본선보다 먼저 남긴다(#381 4차 리뷰 P2) ─────────────────────────────────────
    def job(self, world_id):
        return json.loads((lab.world_dir(world_id) / "job.json").read_text(encoding="utf-8"))

    def test_the_hold_record_is_written_before_the_main_line_changes_and_removed_once_the_world_is_saved(self):
        self.world("W-j")
        with self.engine("W-j"):
            code, job = self.cycle("W-j")
        self.assertEqual((code, job["status"], self.advanced), (0, "done", 1))
        seen = self.hold_at_change                                                # 본선을 바꾸는 호출이 불렸을 때 이미 디스크에 있었다
        self.assertEqual((seen["status"], seen["by"]["job_id"], seen["by"]["command"], seen["main_line"]["state"]),
                         (lab.HOLD_CHANGING, job["job_id"], "cycle", "unknown"))
        self.assertEqual(seen["by"]["args"]["from_step"], 1)
        self.assertIsNone(self.hold("W-j"))                                       # 세계 기록이 저장된 뒤에는 남지 않는다
        self.assertEqual(job["progress"]["main_line"], "saved")
        self.assertFalse(lab.lab_launch.unsettled(job))

    def test_when_the_hold_record_cannot_be_written_the_main_line_is_not_changed(self):
        """리뷰의 재현 — 본선을 대조할 수 없는 세계에서 보류 기록 쓰기만 계속 실패한다.

        전에는 본선을 바꾼 뒤에야 보류를 쓰려다 실패해 진행 기록에 `main_line=changing` · `held=false` 만 남았고, 같은 결정의
        재접수가 그 기록을 덮은 뒤 「보류가 없다」며 다시 적용 · 진행에 들어갔다. 이제는 본선을 바꾸기 전에 멈춘다.
        """
        self.world("W-k", main_line=False)                                        # 계보 확인은 unknown
        for attempt in (1, 2):                                                    # 같은 결정을 다시 접수해도 같다
            with self.subTest(attempt=attempt), self.engine("W-k", hold_write_fails=True):
                code, job = self.cycle("W-k")
                self.assertEqual((code, job["status"], self.advanced), (2, "failed", 0), "보류 기록 없이 본선을 바꿨다")   # 조건이 맞지 않아 멈춘 것(종료 코드 2) — 단계는 시작했으므로 기록은 failed
                self.assertIn(lab.HOLD_NOT_WRITTEN, job["error"])
                self.assertIn("보류 기록을 쓰지 못했다", job["error"])
                self.assertNotEqual((job["progress"] or {}).get("main_line"), "changing")
                self.assertEqual(job["progress"]["apply_state"], {"state": "not_applied", "reason": None})
                self.assertFalse(lab.lab_launch.unsettled(job))                    # 아무것도 바꾸지 않았다 — 불명이 아니다
                self.assertIsNone(self.hold("W-k"))
                self.assertEqual(len(lab.read_world("W-k")["steps"]), 2)
                self.assertFalse(lab.lab_launch.lock_path("W-k").exists())
        with self.engine("W-k", hold_write_fails=True):                           # 직접 진행 · 일정도 같은 자리에서 멈춘다
            for argv in (["advance", "--world", "W-k", "--days", "7"], ["schedule", "--world", "W-k", "--steps", "7:"]):
                with self.subTest(command=argv[0]):
                    code, job = self.run_main(argv)
                    self.assertEqual((code, job["status"], self.advanced), (2, "failed", 0))
                    self.assertIn(lab.HOLD_NOT_WRITTEN, job["error"])
        with self.engine("W-k"):                                                  # 쓸 수 있게 되면 진행된다
            code, job = self.cycle("W-k")
        self.assertEqual((code, job["status"], self.advanced), (0, "done", 1))

    def test_a_stop_after_the_change_stays_held_even_if_nothing_more_can_be_written(self):
        """본선을 바꾼 뒤 세계 기록 저장이 실패했고, 그 뒤로는 보류 기록도 쓸 수 없다 — 먼저 남긴 기록이 보류로 남는다."""
        self.world("W-l")
        with self.engine("W-l", world_write_fails=True, hold_write_fails=1):      # 시작 전의 한 번만 써진다
            code, first = self.cycle("W-l")
        self.assertEqual((code, first["status"], self.advanced), (1, "failed", 1))
        self.assertEqual((first["progress"]["main_line"], first["progress"]["main_line_check"]["state"], first["progress"]["held"]),
                         ("changing", "ahead", True))
        self.assertEqual(first["progress"]["apply_state"]["state"], "unknown")
        hold = self.hold("W-l")
        self.assertEqual((hold["status"], hold["by"]["job_id"]), (lab.HOLD_CHANGING, first["job_id"]))   # 확인 결과는 못 덧붙였다
        with self.engine("W-l"):
            code, again = self.cycle("W-l")
        self.assertEqual((code, again["status"], self.advanced), (2, "refused", 1), "보류 중인 세계에 다시 적용했다")
        kept = self.hold("W-l")
        self.assertEqual((kept["status"], kept["by"]["job_id"], kept["main_line"]["state"]), (lab.HOLD_HELD, first["job_id"], "ahead"))

    def test_a_command_killed_mid_change_leaves_the_hold_it_wrote_first(self):
        """닫는 기록을 남기지 못하고 죽은 명령 — 전에는 진행 기록만 남았다. 이제 시작 전에 쓴 보류 기록이 남는다."""
        self.world("W-m", main_line=False)
        with self.engine("W-m", killed=True), self.assertRaises(Killed):
            self.cycle("W-m")
        first = self.job("W-m")
        self.assertEqual((first["status"], first["progress"]["main_line"]), ("running", "changing"))
        self.assertTrue(lab.lab_launch.unsettled(first))
        hold = self.hold("W-m")
        self.assertEqual((hold["status"], hold["by"]["job_id"]), (lab.HOLD_CHANGING, first["job_id"]))
        lab.lab_launch.release_slot("W-m", first["job_id"])                       # 죽은 프로세스의 슬롯은 다음 접수가 회수한다 — 여기서는 손으로 놓는다
        with self.engine("W-m"):
            for argv in (["cycle", "--world", "W-m", "--from-step", "1", "--strategy", "S0"], ["advance", "--world", "W-m", "--days", "7"],
                         ["check", "--world", "W-m"]):
                with self.subTest(command=argv[0]):
                    code, job = self.run_main(argv)
                    self.assertEqual((code, job["status"], self.advanced), (2, "refused", 0))
                    self.assertIn("본선을 대조하지 못했다", job["error"])
        kept = self.hold("W-m")
        self.assertEqual((kept["status"], kept["by"]["job_id"], kept["created_at"]), (lab.HOLD_HELD, first["job_id"], hold["created_at"]))
        self.assertIn(lab.MAIN_LINE_UNSAVED, kept["reason"])
        write_run("W-m", "r1", None, "2025-11-08")                               # 본선이 기록과 같다고 확인되면 풀린다
        with self.engine("W-m"):
            code, again = self.cycle("W-m")
        self.assertEqual((code, again["status"], self.advanced), (0, "done", 1))
        self.assertEqual(again["progress"]["hold_released"]["by"]["job_id"], first["job_id"])
        self.assertIsNone(self.hold("W-m"))

    def unsettled_record(self, world_id, job_id="old0old0old0old0"):
        """진행 기록에만 남은 「적용 불명」 — 리뷰가 화면에 넣어 본 기록(보류 기록 쓰기가 실패해 `held=false`)."""
        body = {"lab": lab.LAB, "world_id": world_id, "job_id": job_id, "command": "cycle", "status": "failed", "error": "대역",
                "args": {"from_step": 1, "strategy": "S0", "days": None},
                "progress": {"main_line": "changing", "held": False, "apply_state": {"state": "unknown", "reason": lab_auto.APPLY_UNSAVED},
                             "main_line_check": {"state": "unknown", "reason": "본선에 실행 기록이 없어 대조하지 못했다", "checked_at": AT}}}
        lab.write_json(lab.world_dir(world_id) / "job.json", body)
        return body

    def test_an_unknown_left_only_in_the_job_record_is_kept_before_a_new_command_replaces_it(self):
        """리뷰의 두 번째 재현 — 새 접수가 앞 명령의 기록을 덮은 뒤 「보류가 없다」며 대조 불명을 지나갔다.

        이제 접수가 그 기록을 바꾸기 전에 보류 기록으로 옮긴다. 본선을 바꾸는 명령은 그 보류 때문에 본선 확인을 통과해야 한다.
        """
        self.world("W-n", main_line=False)
        old = self.unsettled_record("W-n")
        with self.engine("W-n"):
            code, job = self.cycle("W-n")
        self.assertEqual((code, job["status"], self.advanced), (2, "refused", 0), "진행 기록에만 남은 불명을 지나 다시 적용했다")
        self.assertIn("본선을 대조하지 못했다", job["error"])
        self.assertNotEqual(job["job_id"], old["job_id"])                         # 진행 기록은 새 명령의 것으로 바뀌었지만
        hold = self.hold("W-n")                                                   # 앞 명령의 불명은 보류 기록에 남았다
        self.assertEqual((hold["status"], hold["by"]["job_id"], hold["by"]["command"], hold["by"]["args"]["from_step"]),
                         (lab.HOLD_HELD, old["job_id"], "cycle", 1))
        self.assertEqual((hold["carried_from"], hold["main_line"]["state"]), ("job.json", "unknown"))
        self.assertIn(lab.MAIN_LINE_UNSAVED, hold["reason"])
        write_run("W-n", "r1", None, "2025-11-08")
        with self.engine("W-n"):
            code, checked = self.run_main(["check", "--world", "W-n"])
            self.assertEqual((code, checked["status"], checked["progress"]["hold_released"]["by"]["job_id"]), (0, "done", old["job_id"]))
            code, again = self.cycle("W-n")
        self.assertEqual((code, again["status"], self.advanced), (0, "done", 1))

    def test_a_new_command_is_not_accepted_when_that_unknown_cannot_be_kept(self):
        """옮길 보류 기록을 쓸 수 없으면 접수하지 않는다 — 앞 명령의 진행 기록이 유일한 근거라 덮지 않는다."""
        self.world("W-o", main_line=False)
        old = self.unsettled_record("W-o")
        real_write = lab.lab_launch.write_job

        def write(path, body):
            if path.name == lab.HOLD_FILE:
                raise OSError("대역 — 보류 기록을 쓰지 못했다")
            real_write(path, body)

        with self.engine("W-o"), mock.patch.object(lab.lab_launch, "write_job", write):
            for argv in (["cycle", "--world", "W-o", "--from-step", "1", "--strategy", "S0"], ["advance", "--world", "W-o", "--days", "7"],
                         ["explore", "--world", "W-o"], ["check", "--world", "W-o"]):
                with self.subTest(command=argv[0]):
                    with contextlib.redirect_stderr(io.StringIO()) as err, contextlib.redirect_stdout(io.StringIO()):
                        code = lab.main(argv)
                    self.assertEqual((code, self.advanced), (2, 0))
                    self.assertIn("보류 기록에 옮기지 못해 접수하지 않는다", err.getvalue())
                    self.assertEqual(self.job("W-o"), json.loads(json.dumps(old)))    # 앞 명령의 기록 그대로다
                    self.assertIsNone(self.hold("W-o"))
                    self.assertFalse(lab.lab_launch.lock_path("W-o").exists())      # 슬롯은 놓았다

    def test_which_job_records_count_as_an_unknown_application(self):
        unsettled = lab.lab_launch.unsettled
        changing = {"main_line": "changing"}
        for record, expected, why in (
            ({"status": "failed", "progress": {**changing, "held": False, "apply_state": {"state": "unknown"}}}, True, "리뷰의 기록"),
            ({"status": "failed", "progress": {**changing, "held": True, "apply_state": {"state": "unknown"}}}, True, "보류를 걸었다는 기록도 불명이다"),
            ({"status": "failed", "progress": dict(changing)}, True, "직접 진행 · 일정 — apply_state 가 없다"),
            ({"status": "running", "progress": dict(changing)}, True, "닫지 못하고 죽은 명령"),
            ({"status": "failed", "progress": {**changing, "apply_state": {"state": "applied", "step": 2}}}, False, "적용은 저장됐다"),
            ({"status": "failed", "progress": {**changing, "apply_state": {"state": "not_applied"}}}, False, "적용 전에 멈췄다"),
            ({"status": "done", "progress": dict(changing)}, False, "끝까지 간 옛 기록"),
            ({"status": "failed", "progress": {"main_line": "unchanged"}}, False, "본선이 그대로라고 확인됐다"),
            ({"status": "failed", "progress": {"main_line": "saved"}}, False, "세계 기록을 저장했다"),
            ({"status": "failed", "progress": None}, False, "본선을 바꾸기 전"),
            ({"status": "failed"}, False, "진행 기록 없음"),
            (None, False, "기록 없음"),
            ("깨진 기록", False, "형식이 아니다"),
        ):
            with self.subTest(why):
                self.assertIs(unsettled(record), expected)

    def test_a_closing_record_still_says_unknown_when_the_hold_cannot_be_written(self):
        """닫는 기록 — 보류를 쓰지 못해도 「적용 불명 · 보류 없음」은 적는다(전에는 그 실패가 닫는 기록의 덧붙임을 통째로 버렸다)."""
        self.world("W-p", main_line=False)
        real_write = lab.write_json

        def write(path, body):
            if path.name == lab.HOLD_FILE:
                raise OSError("대역 — 보류 기록을 쓰지 못했다")
            real_write(path, body)

        fake = Refusals.advance_double(stop="before_save")                       # 대역 — 보류를 먼저 남기지 않고 본선을 바꿨다고 적는다
        with mock.patch.object(lab, "cmd_advance", fake), mock.patch.object(lab, "write_json", write):
            code, job = self.cycle("W-p")
        self.assertEqual((code, job["status"]), (1, "failed"))
        self.assertEqual((job["progress"]["apply_state"]["state"], job["progress"]["held"]), ("unknown", False))
        self.assertTrue(lab.lab_launch.unsettled(job))
        self.assertIsNone(self.hold("W-p"))
        with self.engine("W-p"):                                                  # 다음 접수가 그 기록을 보류로 옮기고, 본선을 대조하지 못해 멈춘다
            code, again = self.cycle("W-p")
        self.assertEqual((code, again["status"], self.advanced), (2, "refused", 0))
        self.assertEqual(self.hold("W-p")["by"]["job_id"], job["job_id"])

    def test_a_schedule_segment_that_stops_before_changing_anything_does_not_inherit_the_earlier_segment(self):
        """앞 구간은 저장됐고(`saved`) 뒤 구간은 본선을 바꾸기 전에 멈췄다 — 앞 구간의 표시가 「바꾸는 중」으로 남지 않는다."""
        self.world("W-q")
        real_resume = {"calls": 0}

        def resume(world):
            real_resume["calls"] += 1
            if real_resume["calls"] == 2:
                raise lab.LabError("대역 — 두 번째 구간을 이어 붙이지 못했다")
            return main_root_of("W-q"), at_time()

        with self.engine("W-q"), mock.patch.object(lab, "resume", resume):
            code, job = self.run_main(["schedule", "--world", "W-q", "--steps", "7:,7:"])
        self.assertEqual((code, job["status"], self.advanced), (2, "failed", 1))
        self.assertEqual((job["progress"]["main_line"], job["progress"]["completed"]), ("saved", 1))
        self.assertFalse(lab.lab_launch.unsettled(job))
        self.assertIsNone(self.hold("W-q"))


if __name__ == "__main__":
    unittest.main()
