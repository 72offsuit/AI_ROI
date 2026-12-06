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


@unittest.skipUnless(HAS_DEPS, "pandas · PyYAML 이 없다 — 실행 루프를 불러올 수 없다")
class Ledger(unittest.TestCase):
    def source(self):
        return {"index": 1, "kind": "explore", "strategies": standard_rows(), "decision": {"pick": "S3", "verdict": "candidate"}}

    def advance(self, index, profit):
        return {"index": index, "kind": "advance", "at": "2025-11-09T00:00:00+09:00", "end": "2025-12-21T00:00:00+09:00",
                "metrics": {"contribution_profit": cell(profit)}}

    def test_an_entry_copies_what_the_experiment_measured_and_what_then_happened(self):
        entry = lab_auto.decision_entry(self.source(), self.advance(2, 1200.0), "S3")
        self.assertEqual((entry["from_step"], entry["advance_step"], entry["engine_pick"], entry["applied"], entry["followed"]),
                         (1, 2, "S3", "S3", True))
        self.assertEqual(entry["measured"]["incremental_profit"]["value"], 200.0)
        self.assertEqual(entry["measured"]["vs_no_action"]["value"], 300.0)
        self.assertEqual(entry["realized"]["contribution_profit"]["value"], 1200.0)
        self.assertIs(entry["realized"]["matches_experiment"], True)
        self.assertEqual(entry["realized"]["note"], lab_auto.REALIZED_NOTE)

    def test_a_different_choice_and_a_different_outcome_are_recorded_as_such(self):
        other = lab_auto.decision_entry(self.source(), self.advance(2, 1000.0), "S1")
        self.assertEqual((other["applied"], other["followed"]), ("S1", False))
        self.assertEqual(other["measured"]["incremental_profit"]["value"], 0.0)
        nothing = lab_auto.decision_entry(self.source(), self.advance(2, 950.0), None)       # 보내지 않고 진행
        self.assertEqual((nothing["applied"], nothing["measured"]["incremental_profit"]["value"]), ("S0", -100.0))
        self.assertIs(nothing["realized"]["matches_experiment"], False)                       # 실험은 900, 본선은 950
        unknown = lab_auto.decision_entry(self.source(), self.advance(2, None), "S5")         # 그 실험에 없던 전략 · 재지 못한 본선
        self.assertEqual(unknown["measured"]["incremental_profit"]["status"], "not_run")
        self.assertIsNone(unknown["realized"]["matches_experiment"])

    def test_totals_add_only_when_every_decision_has_a_value(self):
        first = self.advance(2, 1200.0)
        first["decided"] = lab_auto.decision_entry(self.source(), first, "S3")
        second = self.advance(4, 1010.0)
        second["decided"] = lab_auto.decision_entry(self.source(), second, "S2")
        steps = [{"index": 0, "kind": "create"}, self.source(), first, {"index": 3, "kind": "explore"}, second,
                 {"index": 5, "kind": "advance", "metrics": {}}]                              # 직접 진행 — 결정이 아니다
        ledger = lab_auto.build_ledger(steps)
        self.assertEqual((ledger["n_decisions"], ledger["n_followed"]), (2, 1))
        self.assertEqual(ledger["totals"]["vs_rule"], {"status": "ok", "value": 210.0, "reason": None})
        self.assertEqual(ledger["totals"]["vs_no_action"]["value"], 410.0)
        self.assertEqual(ledger["basis"], lab_auto.LEDGER_BASIS)
        self.assertIn("기존 규칙만 쓴 세계와의 차이와는 다를 수 있습니다", lab_auto.LEDGER_BASIS)

        third = self.advance(6, None)
        third["decided"] = lab_auto.decision_entry(self.source(), third, "S5")                # 값이 없는 결정
        partial = lab_auto.build_ledger(steps + [third])
        self.assertEqual((partial["totals"]["vs_rule"]["status"], partial["totals"]["vs_rule"]["value"]), ("not_run", None))
        self.assertIn("3번 중 1번", partial["totals"]["vs_rule"]["reason"])
        empty = lab_auto.build_ledger([{"index": 0, "kind": "create"}])
        self.assertEqual((empty["n_decisions"], empty["totals"]["vs_rule"]["status"]), (0, "not_run"))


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
        with contextlib.redirect_stderr(io.StringIO()):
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
        for argv in (["explore", "--world", "W-d", "--days", "3"], ["explore", "--world", "W-d", "--days", "999"],
                     ["cycle", "--world", "W-d", "--from-step", "0", "--days", "3"]):
            with self.subTest(argv=argv):
                code, job = self.run_main(argv)
                self.assertEqual((code, job["status"]), (2, "refused"))     # 접수한 뒤 거절 — 진행 기록에 남는다
                self.assertIn("실험 기간", job["error"])
                self.assertFalse(lab.lab_launch.lock_path("W-d").exists())


if __name__ == "__main__":
    unittest.main()
