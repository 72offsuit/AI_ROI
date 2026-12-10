"""실험실 분석 에이전트(`src/orchestration/lab_agent.py`) — 네트워크 없이, 전송부를 바꿔 끼워 검사한다.

무엇을 붙잡는가
  - 키가 없으면 **부르지 않는다**. 지어낸 분석 대신 `not_run` 과 사유를 남긴다(종료 코드 3).
  - 모델에 보내는 요약 입력에 파일 경로 · 상태 ID · 실행 ID · 고객 ID 가 들어가지 않는다 — 기록에 그런 값이 섞여 있어도.
  - 모델의 제안은 엔진이 받는 값일 때만 남는다. 범위 · 조합을 벗어나면 고치지 않고 버리며 사유를 적는다.
  - 거절 · 잘린 응답 · 형식이 다른 응답을 분석으로 쓰지 않는다(`failed`, 종료 코드 1).
  - 키는 요청 머리말에만 실린다. 기록 파일 · 요청 본문 · 표준 출력에 남지 않는다.
  - 이 모듈이 다시 적어 둔 허용 값이 엔진(`lab.py` · `custom_rule.py`)의 것과 같다(엔진을 불러올 수 있을 때).

표준 라이브러리만 쓴다 — 의존성 없는 CI 잡에서도 돈다. 엔진 대조 한 건만 엔진을 못 부르면 건너뛴다.
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path

from src.orchestration import lab_agent as agent

SECRET = "sk-ant-test-0000-not-a-real-key"
LEAK_PATH = "/Users/someone/repo/data/lab/W-x/raw/main"
LEAK_CUSTOMER = "C00012345"


def cell(value, status="ok", reason=None, **extra):
    return {"status": status, "value": value, "reason": reason, **extra}


def world_fixture() -> dict:
    """엔진이 쓰는 world.json 의 모양 — 경로 · ID · 고객 번호를 일부러 여러 곳에 섞어 둔다."""
    prediction = {
        "index_time": "2025-11-09T00:00:00+09:00", "n_scored": 1500,
        "eligible": {"n_population": 1500, "n_eligible": 765, "n_signup_missing": 0},
        "scores_available": ["cate", "churn_p", "clv"], "scores_missing": {"margin_rate": f"{LEAK_PATH}/economic 을 못 읽었다"},
        "margin_rate": {"value": 0.26, "source": "측정 계층"},
        "churn": {"mean": 0.377, "histogram": {"edges": [i / 10 for i in range(11)], "counts": [600, 130, 98, 58, 48, 43, 54, 130, 256, 83]},
                  "threshold": 0.35, "n_at_risk": 638, "model": "churn-hist_gb-SP-20261201-202413-2de9fbc0"},
        "quadrants": {"counts": {"Persuadables": 500, "Sure Things": 657, "Lost Causes": 243, "Sleeping Dogs": 100},
                      "shares": {"Persuadables": 0.333, "Sure Things": 0.438, "Lost Causes": 0.162, "Sleeping Dogs": 0.067},
                      "config": "config/model_config.yaml"},
        "clv": {"median": 210000.0, "n_missing": 127},
    }

    def row(sid, name, n, mix, cost, profit, inc, churn):
        return {"id": sid, "name": name, "n_targeted": n, "treatment_mix": mix, "planned_cost_krw": cost, "status": "ok",
                "reason": None, "end": "2025-12-21T00:00:00+09:00", "event_count": 100000,
                "metrics": {"revenue": cell(170000000), "contribution_profit": cell(profit), "marketing_cost": cell(cost / 4)},
                "churn_rate": cell(churn, n=765), "incremental_profit": cell(inc)}

    return {
        "lab": "lab-v0", "world_id": "W-fixture-01", "name": "시험 세계", "created_at": "2026-12-06T07:43:23+09:00",
        "status": "ready", "config": {"seed": 7, "num_customers": 1500, "profile": "reference", "warmup_days": 312},
        "timeline": {"start": "2025-01-01T00:00:00+09:00", "now": "2025-12-21T00:00:00+09:00"},
        "state": {"state_id": "state-e763edc81a1c7a7d", "main_root": LEAK_PATH, "main_run_id": "SR-20261206-074536-074f5fc9"},
        "models": {"path": "/Users/someone/models/SP-20261201-202413-2de9fbc0", "kinds": ["churn", "uplift"]},
        "provenance": {"repo_commit": "590fba46b56033e9abe1d1a95c0b1325b1c80178", "repo_dirty_paths": ["dashboard/AGENTS.md"],
                       "config_sha256": {"simulator_config.yaml": "9b322b6e92d5"}},
        "note": "탐색 실행 — sim.metrics 의 세계 전체 값이다.",
        "steps": [
            {"index": 0, "kind": "create", "at": "2025-01-01T00:00:00+09:00", "end": "2025-11-09T00:00:00+09:00", "days": 312,
             "customers": 1500, "event_count": 844202,
             "metrics": {"revenue": cell(1331414300), "contribution_profit": cell(349039655.0), "marketing_cost": cell(0.0),
                         "events_total": cell(844202), "events_by_type": {"purchase": 30000}}},
            {"index": 1, "kind": "compare", "at": "2025-11-09T00:00:00+09:00", "end": "2025-12-21T00:00:00+09:00", "days": 42,
             "note": f"리드 메모 — {LEAK_CUSTOMER} 고객을 보다가 돌림",
             "conditions": {"strategies": ["S0", "S1", "S5", "RULE", "S4"], "arms": ["T1", "T2", "T3", "T4"],
                            "rule": {"min_days_since_last_purchase": 14, "max_days_since_last_purchase": 60,
                                     "min_lifetime_order_count": 1, "action": "T2"},
                            "budget": {"mode": "c_rule", "krw": None, "c_rule_krw": 1630960.0, "planning_krw": 1630960.0},
                            "costs": {"T1": 3030.0, "T2": 3030.0, "T3": 7030.0, "T4": 60.0, "T0": 0.0},
                            "cost_source": "strategies.planning_costs"},
             "prediction": prediction,
             "prediction_check": {"status": "ok", "n": 765, "roc_auc": 0.865, "top10_hit_rate": 0.987, "base_rate": 0.587,
                                  "population": "Eligible 고객"},
             "baseline": "S1",
             "strategies": [
                 row("S0", "무처치", 0, {}, 0, 44527706.0, -503320.0, 0.587),
                 row("S1", "Rule-based (기준선)", 232, {"T3": 232}, 1630960.0, 45031026.0, 0.0, 0.561),
                 row("S5", "Full AI + 예산 최적화", 481, {"T1": 84, "T2": 35, "T3": 19, "T4": 343}, 514720.0, 45736799.0, 705773.0, 0.501),
                 row("RULE", "사용자 규칙", 373, {"T2": 373}, 1130190.0, 45023211.0, -7815.0, 0.604),
                 {"id": "S4", "name": "Churn + Uplift + CLV", "status": "not_run",
                  "reason": f"NotComputable: {LEAK_PATH}/scores.parquet 가 없다 ({LEAK_CUSTOMER})"},
             ],
             "world_advanced": False, "measure": "탐색 실행", "seconds": 38.8},
            {"index": 2, "kind": "advance", "at": "2025-11-09T00:00:00+09:00", "end": "2025-12-21T00:00:00+09:00", "days": 42,
             "note": None,
             "applied": {"id": "S5", "name": "Full AI + 예산 최적화", "n_targeted": 481, "treatment_mix": {"T4": 343, "T1": 84},
                         "planned_cost_krw": 514720.0,
                         "conditions": {"strategies": ["S5"], "arms": ["T1", "T2", "T3", "T4"], "rule": None,
                                        "budget": {"mode": "c_rule", "krw": None, "c_rule_krw": 1630960.0, "planning_krw": 1630960.0}}},
             "prediction": prediction, "event_count": 110000,
             "metrics": {"revenue": cell(176807300), "contribution_profit": cell(45736799.0),
                         "marketing_cost": cell(None, status="not_run", reason=f"{LEAK_PATH} 읽기 실패")},
             "world_advanced": True, "seconds": 18.9},
        ],
    }


def explore_step() -> dict:
    """자동 실험 단계 — 엔진(`lab_auto.explore`)이 쓰는 모양. 대상 목록의 고객 번호 · 파일 이름을 일부러 넣어 둔다."""
    base = world_fixture()["steps"][1]

    def derived(row, vs_nothing, kept, rate, per_won):
        return {**row, "vs_no_action": cell(vs_nothing), "saved_customers": cell(kept), "conversion_rate": cell(rate),
                "return_per_won": cell(per_won) if per_won is not None else cell(None, status="not_run", reason="쓴 마케팅비가 0 이다")}

    rows = [derived(r, v, k, c, w) for r, (v, k, c, w) in zip(base["strategies"][:3], ((0.0, 0, 0.413, None), (503320.0, 20, 0.439, 1.23),
                                                                                         (1209093.0, 66, 0.499, 9.4)))]
    scenario = lambda share, inc, n: {**rows[2], "share": share, "budget_krw": 1630960.0 * share, "n_targeted": n,   # noqa: E731
                                      "incremental_profit": cell(inc), "source": "budget"}
    return {
        "index": 3, "kind": "explore", "at": "2025-12-21T00:00:00+09:00", "end": "2026-02-01T00:00:00+09:00", "days": 42,
        "portfolio": "standard-v1", "conditions": base["conditions"], "prediction": base["prediction"],
        "prediction_check": base["prediction_check"], "baseline": "S1", "strategies": rows,
        "decision": {"verdict": "candidate", "pick": "S5", "best": "S5", "runner_up": "S1", "ranking": ["S5", "S1", "S0", "S9"],
                     "reason": "네 가지 확인을 모두 통과했다", "rule": "후보 = 기존 규칙(S1)과 무처치(S0)를 뺀 전략 중 …",
                     "baseline": "S1", "cautions": ["한 세계에서 한 번 돌린 결과입니다."], "not_ok": [],
                     "checks": [{"key": "beats_rule", "label": "기존 규칙보다 더 남겼나", "pass": True, "value": 705773.0, "unit": "krw"},
                                {"key": "prediction_sound", "label": "예측이 실제와 맞았나", "pass": None, "value": None, "limit": 0.587,
                                 "unit": "rate", "detail": f"대조하지 못했다 — {LEAK_PATH}"}]},
        "budget_scenarios": {"status": "ok", "strategy": "S5", "c_rule_krw": 1630960.0,
                             "rows": [scenario(0.5, 301000.0, 240), scenario(1.0, 705773.0, 481), scenario(2.0, 811000.0, 640)],
                             "definitions": {"saved_customers": "…"}},
        "targets": {"status": "ok", "strategy": "S5", "n": 481, "file": "targets-step03.csv",
                    "preview": [{"customer_id": LEAK_CUSTOMER, "churn_probability": 0.8, "recommended_action": "T3"}]},
    }


GOOD_PROPOSAL = {"command": "compare", "strategies": ["S1", "S5", "RULE"], "days": 42, "budget_krw": None,
                 "arms": ["T4", "T1", "T2", "T3"],
                 "rule": {"min_days_since_last_purchase": 28, "max_days_since_last_purchase": 120,
                          "min_lifetime_order_count": 2, "action": "T3"},
                 "rationale": "규칙의 미구매 일수 상한을 넓혔을 때 기준 규칙과 차이가 나는지 본다."}


def api_response(body: dict | str, *, stop_reason="end_turn", model="claude-opus-5-5", usage=None, extra=None) -> dict:
    text = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
    out = {"id": "msg_test", "type": "message", "role": "assistant", "model": model, "stop_reason": stop_reason,
           "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": text}],
           "usage": usage or {"input_tokens": 2100, "output_tokens": 480}}
    out.update(extra or {})
    return out


def good_body(proposal=GOOD_PROPOSAL) -> dict:
    return {"summary": "과거 312일을 만든 뒤 다섯 전략을 견줬다. S5 가 기준 규칙보다 705,773원 높았다.",
            "findings": ["S5(예산 안에서 고르는 AI)의 증분 이익은 +705,773원이다.", "사용자 규칙은 −7,815원이었다."],
            "cautions": ["한 번의 탐색 실행이고 구간 추정이 없다."], "proposal": proposal}


class Recorder:
    """전송부 대역 — 받은 요청을 적어 두고 정해 둔 응답을 돌려주거나 예외를 낸다."""

    def __init__(self, response=None, error: Exception | None = None) -> None:
        self.response, self.error, self.calls = response, error, []

    def __call__(self, payload, headers):
        self.calls.append((copy.deepcopy(dict(payload)), dict(headers)))
        if self.error is not None:
            raise self.error
        return self.response


class LabAgentCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.world_id = "W-fixture-01"
        folder = self.root / self.world_id
        folder.mkdir(parents=True)
        (folder / "world.json").write_text(json.dumps(world_fixture(), ensure_ascii=False), encoding="utf-8")
        self.env = {"AIROI_LAB_RESULTS": str(self.root), "ANTHROPIC_API_KEY": SECRET}

    def run_agent(self, send, **kwargs):
        return agent.analyze(self.world_id, send=send, env=kwargs.pop("env", self.env), **kwargs)

    def stored(self, path: Path) -> dict:
        return json.loads(path.read_text(encoding="utf-8"))


class NoKeyTest(LabAgentCase):
    def test_without_key_nothing_is_sent_and_the_record_says_not_run(self) -> None:
        send = Recorder(api_response(good_body()))
        for env in ({"AIROI_LAB_RESULTS": str(self.root)}, {"AIROI_LAB_RESULTS": str(self.root), "ANTHROPIC_API_KEY": ""}):
            record, path = self.run_agent(send, env=env)
            self.assertEqual(send.calls, [], "키가 없는데 호출했다")
            self.assertEqual(record["status"], "not_run")
            self.assertEqual(record["reason"], "ANTHROPIC_API_KEY 가 없다")
            self.assertIsNone(record["summary"])
            self.assertEqual((record["findings"], record["cautions"], record["proposal"]), ([], [], None))
            self.assertEqual(self.stored(path), record)
            self.assertEqual(agent.EXIT_CODES[record["status"]], 3)

    def test_cli_exit_codes_missing_key_and_missing_world(self) -> None:
        import os
        from unittest import mock

        with mock.patch.dict(os.environ, {"AIROI_LAB_RESULTS": str(self.root)}, clear=False):
            os.environ.pop("ANTHROPIC_API_KEY", None)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.assertEqual(agent.main(["--world", self.world_id]), 3)
                self.assertEqual(agent.main(["--world", "W-none"]), 2)
                self.assertEqual(agent.main(["--world", "../etc"]), 2)
            self.assertEqual(json.loads(out.getvalue().splitlines()[0])["status"], "not_run")
            self.assertIn("세계 기록이 없다", err.getvalue())
        self.assertFalse((self.root / "W-none").exists(), "없는 세계에 기록 폴더를 만들었다")


class RequestTest(LabAgentCase):
    def test_request_shape_follows_the_model_rules(self) -> None:
        send = Recorder(api_response(good_body()))
        self.run_agent(send, question="규칙을 어떻게 바꿔 볼까?")
        (payload, headers), = send.calls
        self.assertEqual(payload["model"], "claude-opus-5-5")
        self.assertEqual(payload["fallbacks"], "default")
        self.assertEqual(payload["output_config"]["effort"], "low", "질문에 답할 때는 깊이를 낮춘다")
        self.assertEqual(payload["output_config"]["format"]["type"], "json_schema")
        self.assertEqual(payload["output_config"]["format"]["schema"], agent.OUTPUT_SCHEMA)
        for banned in ("thinking", "temperature", "top_p", "top_k", "tool_choice", "tools", "output_format"):
            self.assertNotIn(banned, payload, f"{banned} 를 보냈다")
        self.assertEqual([m["role"] for m in payload["messages"]], ["user"])
        self.assertIn("규칙을 어떻게 바꿔 볼까?", payload["messages"][0]["content"])
        self.assertEqual(headers["anthropic-version"], "2026-10-21")
        self.assertEqual(headers["anthropic-beta"], "server-side-fallback-2026-07-01")
        self.assertEqual(headers["x-api-key"], SECRET)
        self.assertNotIn(SECRET, json.dumps(payload, ensure_ascii=False), "키가 요청 본문에 들어갔다")

    def test_a_briefing_without_a_question_keeps_the_default_depth(self) -> None:
        send = Recorder(api_response(good_body()))
        self.run_agent(send)
        (payload, _), = send.calls
        self.assertEqual(payload["output_config"]["effort"], "medium")
        self.assertNotIn("이전 대화", payload["messages"][0]["content"])

    def test_a_follow_up_question_carries_the_earlier_turns_of_the_same_record(self) -> None:
        send = Recorder(api_response(good_body(None)))
        self.run_agent(send)                                        # 브리핑 — 질문이 없어 대화에 싣지 않는다
        self.run_agent(send, question="예산을 줄이면?")
        record, _ = self.run_agent(send, question="그럼 누구에게 보내나?")
        self.assertEqual(record["history_turns"], 1)
        content = send.calls[-1][0]["messages"][0]["content"]
        self.assertIn("이전 대화", content)
        self.assertIn("- 리드: 예산을 줄이면?", content)
        self.assertIn(good_body()["summary"], content)
        self.assertEqual([m["role"] for m in send.calls[-1][0]["messages"]], ["user"], "문답을 메시지 차례로 나눴다")
        self.assertTrue(content.rstrip().endswith("리드의 질문: 그럼 누구에게 보내나?"))

    def test_turns_from_another_step_count_or_without_an_answer_are_left_out(self) -> None:
        folder = self.root / self.world_id / "agent"
        folder.mkdir()
        base = {"status": "ok", "based_on_steps": 3, "question": "첫 질문", "summary": "첫 답"}
        for index, patch in enumerate(({}, {"based_on_steps": 2, "question": "옛 단계 질문"},
                                       {"status": "failed", "question": "실패한 질문", "summary": None},
                                       {"question": None}, {"question": "둘째 질문", "summary": "둘째 답"})):
            (folder / f"{index:02d}.json").write_text(json.dumps({**base, **patch}, ensure_ascii=False), encoding="utf-8")
        (folder / "05.json").write_text("{깨진 파일", encoding="utf-8")
        self.assertEqual(agent.read_history(folder, 3), [{"question": "첫 질문", "answer": "첫 답"},
                                                         {"question": "둘째 질문", "answer": "둘째 답"}])
        for index in range(6, 6 + agent.MAX_HISTORY + 1):
            (folder / f"{index:02d}.json").write_text(
                json.dumps({**base, "question": f"질문 {index}"}, ensure_ascii=False), encoding="utf-8")
        recent = agent.read_history(folder, 3)
        self.assertEqual(len(recent), agent.MAX_HISTORY)
        self.assertEqual(recent[-1]["question"], f"질문 {5 + agent.MAX_HISTORY + 1}", "가장 최근 문답이 빠졌다")
        self.assertEqual(agent.read_history(folder / "none", 3), [])

    def test_system_prompt_states_the_limits_of_the_record(self) -> None:
        prompt = agent.SYSTEM_PROMPT
        for phrase in ("가상 고객 시뮬레이션", "탐색 실행 1회", "구간 추정", "봉인된 최종 평가와 **별개**",
                       "없는 숫자를 지어내거나", "시뮬레이터 내부", "사람이 승인해야 실행"):
            self.assertIn(phrase, prompt)

    def test_schema_stays_within_what_structured_outputs_accept(self) -> None:
        def walk(node):
            if isinstance(node, dict):
                for key in ("minimum", "maximum", "multipleOf", "minLength", "maxLength", "minItems", "maxItems"):
                    self.assertNotIn(key, node, f"구조화 출력이 받지 않는 제약: {key}")
                if node.get("type") == "object":
                    self.assertIs(node.get("additionalProperties"), False)
                    self.assertEqual(sorted(node["required"]), sorted(node["properties"]))
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)
        walk(agent.OUTPUT_SCHEMA)

    def test_model_can_be_chosen_by_argument_or_environment(self) -> None:
        send = Recorder(api_response(good_body(), model="claude-sonnet-5-5"))
        record, _ = self.run_agent(send, env={**self.env, "AIROI_LAB_AGENT_MODEL": "claude-sonnet-5-5"})
        self.assertEqual(send.calls[-1][0]["model"], "claude-sonnet-5-5")
        self.assertEqual((record["requested_model"], record["model"]), ("claude-sonnet-5-5", "claude-sonnet-5-5"))
        self.run_agent(send, model="claude-haiku-5-5", env={**self.env, "AIROI_LAB_AGENT_MODEL": "claude-sonnet-5-5"})
        self.assertEqual(send.calls[-1][0]["model"], "claude-haiku-5-5", "인자가 환경변수보다 먼저다")


class DigestTest(LabAgentCase):
    def test_digest_carries_the_step_results(self) -> None:
        digest = agent.build_digest(world_fixture())
        self.assertEqual(digest["world"], {"name": "시험 세계", "num_customers": 1500, "history_days": 312,
                                           "start": "2025-01-01T00:00:00+09:00", "now": "2025-12-21T00:00:00+09:00"})
        create, compare, advance = digest["steps"]
        self.assertEqual((create["kind"], create["customers"], create["event_count"]), ("create", 1500, 844202))
        self.assertEqual(compare["baseline"], "S1")
        self.assertEqual(compare["conditions"]["budget"]["c_rule_krw"], 1630960.0)
        self.assertEqual(compare["conditions"]["rule"]["action"], "T2")
        self.assertEqual(compare["churn_prediction_check"]["roc_auc"], 0.865)
        self.assertEqual(compare["prediction"]["churn"]["n_at_risk"], 638)
        self.assertEqual(compare["prediction"]["quadrants"]["counts"]["Persuadables"], 500)
        by_id = {row["id"]: row for row in compare["strategies"]}
        self.assertEqual(by_id["S5"]["incremental_profit_vs_baseline_krw"], {"status": "ok", "value": 705773.0})
        self.assertEqual(by_id["S5"]["treatment_mix"], {"T1": 84, "T2": 35, "T3": 19, "T4": 343})
        self.assertEqual(by_id["RULE"]["churn_rate_among_eligible"], {"status": "ok", "value": 0.604, "n": 765})
        self.assertEqual(by_id["S4"]["status"], "not_run")
        self.assertNotIn("contribution_profit_krw", by_id["S4"], "실행되지 않은 전략에 값 칸을 만들었다")
        self.assertEqual((advance["applied"]["id"], advance["world_advanced"]), ("S5", True))

    def test_an_automatic_experiment_carries_the_engines_verdict_not_a_new_one(self) -> None:
        world = world_fixture()
        world["steps"].append(explore_step())
        step = agent.build_digest(world)["steps"][3]
        self.assertEqual((step["kind"], step["automatic"], step["world_advanced"]), ("explore", True, False))
        decision = step["decision"]
        self.assertEqual((decision["verdict"], decision["pick"], decision["highest"], decision["runner_up"]), ("candidate", "S5", "S5", "S1"))
        self.assertEqual(decision["ranking_by_profit_vs_baseline"], ["S5", "S1", "S0"], "엔진에 없는 전략 ID 를 옮겼다")
        self.assertEqual(decision["checks"][0], {"label": "기존 규칙보다 더 남겼나", "pass": True, "value": 705773.0, "limit": None, "unit": "krw"})
        self.assertIsNone(decision["checks"][1]["pass"], "판정하지 못한 확인을 통과 · 실패로 바꿨다")
        by_id = {row["id"]: row for row in step["strategies"]}
        self.assertEqual(by_id["S5"]["profit_vs_no_action_krw"], {"status": "ok", "value": 1209093.0})
        self.assertEqual(by_id["S5"]["customers_kept_vs_no_action"], {"status": "ok", "value": 66})
        self.assertEqual(by_id["S0"]["profit_vs_no_action_per_won_spent"]["status"], "not_run")
        scenarios = step["budget_scenarios"]
        self.assertEqual((scenarios["status"], scenarios["strategy"], scenarios["baseline_budget_krw"]), ("ok", "S5", 1630960.0))
        self.assertEqual([row["budget_share"] for row in scenarios["rows"]], [0.5, 1.0, 2.0])
        self.assertEqual(scenarios["rows"][0]["incremental_profit_vs_baseline_krw"]["value"], 301000.0)
        self.assertEqual(step["target_list"], {"strategy": "S5", "n_customers": 481})
        text = json.dumps(step, ensure_ascii=False)
        for leak in (LEAK_CUSTOMER, LEAK_PATH, "targets-step03.csv", "preview"):
            self.assertNotIn(leak, text, f"모델 입력에 {leak} 가 들어갔다")
        # 직접 실험의 줄에는 자동 실험의 칸을 만들지 않는다
        self.assertNotIn("profit_vs_no_action_krw", agent.build_digest(world)["steps"][1]["strategies"][0])

    def test_a_verdict_the_engine_does_not_have_is_not_passed_on(self) -> None:
        self.assertEqual(agent._decision({"verdict": "recommended", "pick": "S5"})["verdict"], "not_run")
        self.assertIsNone(agent._decision({"verdict": "candidate", "pick": "S9"})["pick"])
        self.assertIsNone(agent._decision(None))
        failed = agent._budget_scenarios({"status": "not_run", "reason": f"{LEAK_PATH} 가 없다"})
        self.assertEqual(failed["status"], "not_run")
        self.assertNotIn(LEAK_PATH, failed["reason"])

    def test_the_prompt_says_the_verdict_is_the_engines(self) -> None:
        for phrase in ("자동 실험", "바꾸지 않고 풀어 설명", "「적용 권장」이 아닙니다", "표준 묶음에 없는 것"):
            self.assertIn(phrase, agent.SYSTEM_PROMPT)

    def test_a_missing_value_stays_missing_with_its_reason(self) -> None:
        advance = agent.build_digest(world_fixture())["steps"][2]
        cost = advance["window"]["marketing_cost_krw"]
        self.assertEqual((cost["status"], cost["value"]), ("not_run", None))
        self.assertIn("읽기 실패", cost["reason"])
        self.assertEqual(agent._cell({"status": "ok", "value": 0}), {"status": "ok", "value": 0}, "측정된 0 은 값이다")
        self.assertEqual(agent._cell({"status": "ok", "value": None})["value"], None)
        self.assertEqual(agent._cell({"status": "ok", "value": True})["status"], "ok")  # status 는 옮기되
        self.assertIsNone(agent._cell({"status": "ok", "value": True})["value"])        # bool 을 수로 읽지 않는다
        self.assertEqual(agent._cell(None)["status"], "not_run")

    def test_no_path_id_or_customer_number_reaches_the_model(self) -> None:
        send = Recorder(api_response(good_body()))
        self.run_agent(send)
        sent = json.dumps(send.calls[0][0], ensure_ascii=False)
        digest = json.dumps(agent.build_digest(world_fixture()), ensure_ascii=False)
        for text in (sent, digest):
            for leak in ("/Users/", LEAK_PATH, LEAK_CUSTOMER, "state-e763edc81a1c7a7d", "SR-20261206-074536-074f5fc9",
                         "590fba46b56033e9abe1d1a95c0b1325b1c80178", "9b322b6e92d5", "W-fixture-01", "repo_dirty_paths",
                         "main_root", "state_id", "provenance", "simulator_config"):
                self.assertNotIn(leak, text, f"모델 입력에 {leak} 가 들어갔다")
        self.assertIn("(경로)", digest)       # 사유 문장은 남기되 경로만 지운다
        self.assertIn("(고객 ID)", digest)
        self.assertIn("NotComputable", digest)

    def test_clean_text_leaves_ordinary_sentences_alone(self) -> None:
        for text in ("contribution_profit / revenue (본선 시작~t2)", "S1/S5 비교", "2025-11-09T00:00:00+09:00", "+705,773원"):
            self.assertEqual(agent.clean_text(text), text)
        self.assertEqual(agent.clean_text("  "), None)
        self.assertEqual(agent.clean_text(12), None)
        self.assertEqual(agent.clean_text("C:\\Users\\x\\world.json 없음"), "(경로) 없음")


class ResponseTest(LabAgentCase):
    def test_a_good_response_is_stored_with_its_usage_and_checked_proposal(self) -> None:
        send = Recorder(api_response(good_body()))
        record, path = self.run_agent(send, question="규칙을 어떻게 바꿔 볼까?")
        self.assertEqual(path, self.root / self.world_id / "agent" / "00.json")
        self.assertEqual(record["status"], "ok")
        self.assertIsNone(record["reason"])
        self.assertEqual((record["lab"], record["world_id"], record["index"], record["based_on_steps"]),
                         ("lab-v0", self.world_id, 0, 3))
        self.assertEqual(record["question"], "규칙을 어떻게 바꿔 볼까?")
        self.assertEqual(record["usage"], {"input_tokens": 2100, "output_tokens": 480})
        self.assertEqual(len(record["findings"]), 2)
        self.assertEqual(record["proposal"], {
            "command": "compare", "strategies": ["S1", "S5", "RULE"], "days": 42, "budget_krw": None,
            "arms": ["T1", "T2", "T3", "T4"], "rule": GOOD_PROPOSAL["rule"], "rationale": GOOD_PROPOSAL["rationale"]})
        self.assertIsNone(record["proposal_rejected_reason"])
        self.assertFalse(record["fallback_used"])
        self.assertEqual(self.stored(path), record)
        self.assertNotIn(SECRET, path.read_text(encoding="utf-8"), "키가 기록 파일에 남았다")
        self.assertEqual([p.name for p in path.parent.iterdir()], ["00.json"], "임시 파일이 남았다")

    def test_the_headline_and_follow_up_questions_are_stored_when_given(self) -> None:
        body = {**good_body(None), "headline": "S5 가 기존 규칙보다 705,773원 더 남겼다",
                "followups": ["예산을 줄이면?", " ", "누구에게 보내나?", "기간을 늘리면?", "넷째는 버린다"]}
        record, path = self.run_agent(Recorder(api_response(body)))
        self.assertEqual(record["headline"], "S5 가 기존 규칙보다 705,773원 더 남겼다")
        self.assertEqual(record["followups"], ["예산을 줄이면?", "누구에게 보내나?", "기간을 늘리면?"])
        self.assertEqual(self.stored(path), record)

    def test_an_answer_without_the_optional_parts_is_still_used(self) -> None:
        for extra in ({}, {"headline": 3, "followups": "질문 하나"}, {"headline": " ", "followups": [1, None]}):
            record, _ = self.run_agent(Recorder(api_response({**good_body(None), **extra})))
            self.assertEqual(record["status"], "ok", extra)
            self.assertEqual((record["headline"], record["followups"]), (None, []), extra)

    def test_each_run_gets_the_next_file(self) -> None:
        send = Recorder(api_response(good_body(None)))
        paths = [self.run_agent(send)[1].name for _ in range(3)]
        self.assertEqual(paths, ["00.json", "01.json", "02.json"])
        record, _ = self.run_agent(send)
        self.assertEqual((record["index"], record["proposal"], record["proposal_rejected_reason"]), (3, None, None))

    def test_an_advance_proposal_names_one_strategy_or_none(self) -> None:
        base = {**GOOD_PROPOSAL, "command": "advance", "days": 30, "rule": None}
        proposal, why = agent.check_proposal({**base, "strategies": ["S5"]})
        self.assertIsNone(why)
        self.assertEqual((proposal["strategy"], "strategies" in proposal, proposal["rule"]), ("S5", False, None))
        proposal, why = agent.check_proposal({**base, "strategies": []})
        self.assertEqual((proposal["strategy"], why), (None, None))
        self.assertEqual(agent.check_proposal({**base, "strategies": ["S1", "S5"]})[0], None)
        proposal, _ = agent.check_proposal({**base, "strategies": ["S5"], "rule": GOOD_PROPOSAL["rule"]})
        self.assertIsNone(proposal["rule"], "RULE 을 고르지 않았는데 규칙 값을 실었다")

    def test_the_fallback_model_is_recorded_when_it_answered(self) -> None:
        usage = {"input_tokens": 10, "output_tokens": 5, "iterations": [{"type": "message"}, {"type": "fallback_message"}]}
        record, _ = self.run_agent(Recorder(api_response(good_body(), model="claude-opus-4-8", usage=usage)))
        self.assertEqual((record["requested_model"], record["model"], record["fallback_used"]),
                         ("claude-opus-5-5", "claude-opus-4-8", True))


class ProposalGuardTest(LabAgentCase):
    BAD = {
        "unknown strategy": {"strategies": ["S1", "S9"]},
        "one strategy to compare": {"strategies": ["S5"]},
        "duplicates do not count as two": {"strategies": ["S5", "S5"]},
        "days too long": {"days": 999},
        "days too short for compare": {"days": 3},
        "days as float": {"days": 42.0},
        "days as bool": {"days": True},
        "days as text": {"days": "42"},
        "unknown arm": {"arms": ["T1", "T9"]},
        "control arm is not a choice": {"arms": ["T0"]},
        "no arms": {"arms": []},
        "zero budget": {"budget_krw": 0},
        "negative budget": {"budget_krw": -5},
        "budget as text": {"budget_krw": "1000000"},
        "budget as bool": {"budget_krw": True},
        "RULE without values": {"rule": None},
        "rule range reversed": {"rule": {**GOOD_PROPOSAL["rule"], "min_days_since_last_purchase": 200}},
        "rule negative orders": {"rule": {**GOOD_PROPOSAL["rule"], "min_lifetime_order_count": -1}},
        "rule unknown action": {"rule": {**GOOD_PROPOSAL["rule"], "action": "T0"}},
        "rule extra key": {"rule": {**GOOD_PROPOSAL["rule"], "note": "x"}},
        "rule missing key": {"rule": {k: v for k, v in GOOD_PROPOSAL["rule"].items() if k != "action"}},
        "unknown command": {"command": "create"},
        "no rationale": {"rationale": "  "},
    }

    def test_out_of_range_proposals_are_dropped_with_a_reason(self) -> None:
        for name, change in self.BAD.items():
            with self.subTest(name):
                proposal, why = agent.check_proposal({**GOOD_PROPOSAL, **change})
                self.assertIsNone(proposal)
                self.assertTrue(isinstance(why, str) and why, "버린 사유가 없다")
        self.assertEqual(agent.check_proposal("compare S1 S5")[0], None)
        self.assertEqual(agent.check_proposal(None), (None, None))

    def test_a_dropped_proposal_keeps_the_analysis_and_says_why(self) -> None:
        bad = {**GOOD_PROPOSAL, "strategies": ["S1", "S9"], "days": 999}
        record, path = self.run_agent(Recorder(api_response(good_body(bad))))
        self.assertEqual(record["status"], "ok")
        self.assertIsNone(record["proposal"])
        self.assertIn("S9", record["proposal_rejected_reason"])
        self.assertTrue(record["summary"])
        self.assertEqual(self.stored(path)["proposal"], None)

    def test_boundary_values_the_engine_accepts_pass(self) -> None:
        for change in ({"days": 7}, {"days": 180}, {"budget_krw": 1}, {"arms": ["T4"]},
                       {"command": "advance", "strategies": [], "days": 1, "rule": None}):
            proposal, why = agent.check_proposal({**GOOD_PROPOSAL, **change})
            self.assertIsNone(why, change)
            self.assertIsNotNone(proposal)

    def test_allowed_values_match_the_engine(self) -> None:
        try:
            from src.decision import custom_rule
            from src.orchestration import lab
        except Exception as error:  # noqa: BLE001 — 의존성 없는 잡에서는 엔진을 불러오지 못한다
            self.skipTest(f"엔진을 불러오지 못해 대조하지 않았다: {type(error).__name__}")
        self.assertEqual(agent.STRATEGY_IDS, lab.STRATEGY_IDS)
        self.assertEqual(agent.ARMS, lab.ARMS)
        self.assertEqual(agent.MAX_STEP_DAYS, lab.MAX_STEP_DAYS)
        self.assertEqual(agent.RULE_KEYS, custom_rule.RULE_KEYS)
        self.assertEqual(agent.LAB, lab.LAB)
        self.assertEqual(set(agent.STRATEGY_PLAIN), set(lab.STRATEGY_IDS))


class FailureTest(LabAgentCase):
    def failed(self, send) -> dict:
        record, path = self.run_agent(send)
        self.assertEqual(record["status"], "failed")
        self.assertTrue(record["reason"])
        self.assertIsNone(record["summary"])
        self.assertEqual((record["findings"], record["cautions"], record["proposal"]), ([], [], None))
        self.assertEqual(self.stored(path), record)
        self.assertEqual(agent.EXIT_CODES[record["status"]], 1)
        return record

    def test_responses_that_are_not_the_agreed_shape_are_not_used(self) -> None:
        cases = {
            "not json": api_response("분석 결과입니다: S5 가 좋습니다."),
            "missing key": api_response({"summary": "x", "findings": [], "cautions": []}),
            "empty summary": api_response({**good_body(), "summary": " "}),
            "findings not a list": api_response({**good_body(), "findings": "하나"}),
            "cautions with a number": api_response({**good_body(), "cautions": [1]}),
            "json but a list": api_response("[1, 2]"),
            "no text block": {"model": "claude-opus-5-5", "stop_reason": "end_turn", "content": [{"type": "thinking", "thinking": ""}]},
            "not an object": "ok",
        }
        for name, response in cases.items():
            with self.subTest(name):
                self.assertIn("응답 형식 위반", self.failed(Recorder(response))["reason"])

    def test_a_refusal_or_a_cut_off_answer_is_a_failure(self) -> None:
        refusal = api_response("", stop_reason="refusal", extra={"stop_details": {"type": "refusal", "category": "cyber"}})
        refusal["content"] = []
        self.assertIn("거절", self.failed(Recorder(refusal))["reason"])
        cut = api_response(json.dumps(good_body(), ensure_ascii=False)[:40], stop_reason="max_tokens")
        self.assertIn("잘렸다", self.failed(Recorder(cut))["reason"])

    def test_a_call_error_is_recorded_without_the_key(self) -> None:
        error = agent.AgentCallError(f"HTTP 401 authentication_error: invalid x-api-key {SECRET}")
        record = self.failed(Recorder(error=error))
        self.assertIn("HTTP 401", record["reason"])
        self.assertNotIn(SECRET, json.dumps(record, ensure_ascii=False))

    def test_a_broken_world_record_stops_before_any_call(self) -> None:
        send = Recorder(api_response(good_body()))
        (self.root / self.world_id / "world.json").write_text("{not json", encoding="utf-8")
        with self.assertRaises(agent.AgentInputError):
            self.run_agent(send)
        (self.root / self.world_id / "world.json").write_text(json.dumps({"lab": "lab-v0"}), encoding="utf-8")
        with self.assertRaises(agent.AgentInputError):
            self.run_agent(send)
        self.assertEqual(send.calls, [])
        self.assertFalse((self.root / self.world_id / "agent").exists())


class TransportTest(unittest.TestCase):
    """`http_send` — urlopen 을 바꿔 끼워 재시도와 오류 문장을 본다(실제 네트워크 없음)."""

    def call(self, outcomes):
        import urllib.error
        from email.message import Message
        from unittest import mock

        seen = []

        class Reply:
            def __init__(self, body): self.body = body
            def read(self): return self.body
            def __enter__(self): return self
            def __exit__(self, *exc): return False

        def fake_urlopen(request, timeout=None):
            seen.append(request)
            outcome = outcomes[len(seen) - 1]
            if isinstance(outcome, tuple):
                code, body, extra = outcome
                headers = Message()
                for key, value in extra.items():
                    headers[key] = value
                raise urllib.error.HTTPError(request.full_url, code, "x", headers, io.BytesIO(json.dumps(body).encode()))
            if isinstance(outcome, Exception):
                raise outcome
            return Reply(json.dumps(outcome).encode())

        with mock.patch.object(agent.urllib.request, "urlopen", fake_urlopen), mock.patch.object(agent.time, "sleep", lambda s: None), \
                mock.patch.dict(agent.os.environ, {}, clear=False):
            agent.os.environ.pop("ANTHROPIC_BASE_URL", None)
            try:
                return agent.http_send({"model": "m"}, agent.request_headers(SECRET)), seen
            except agent.AgentCallError as error:
                return error, seen

    def test_success_posts_to_the_messages_endpoint(self) -> None:
        result, seen = self.call([{"ok": True}])
        self.assertEqual(result, {"ok": True})
        self.assertEqual((seen[0].full_url, seen[0].get_method()), ("https://api.anthropic.com/v1/messages", "POST"))
        self.assertEqual(seen[0].get_header("X-api-key"), SECRET)

    def test_overload_is_retried_then_succeeds(self) -> None:
        overloaded = (529, {"error": {"type": "overloaded_error", "message": "busy"}}, {})
        result, seen = self.call([overloaded, overloaded, {"ok": True}])
        self.assertEqual((result, len(seen)), ({"ok": True}, 3))

    def test_a_client_error_is_not_retried_and_names_the_error(self) -> None:
        bad = (400, {"error": {"type": "invalid_request_error", "message": "output_config.format: bad schema"}}, {})
        result, seen = self.call([bad, {"ok": True}])
        self.assertIsInstance(result, agent.AgentCallError)
        self.assertEqual(len(seen), 1)
        self.assertEqual(str(result), "HTTP 400 invalid_request_error: output_config.format: bad schema")
        self.assertNotIn(SECRET, str(result))

    def test_retries_stop_at_the_limit_and_when_the_server_says_so(self) -> None:
        limited = (429, {"error": {"type": "rate_limit_error", "message": "slow down"}}, {"retry-after": "1"})
        result, seen = self.call([limited, limited, limited, {"ok": True}])
        self.assertIsInstance(result, agent.AgentCallError)
        self.assertEqual(len(seen), agent.MAX_RETRIES + 1)
        no_retry = (503, {"error": {"type": "api_error", "message": "x"}}, {"x-should-retry": "false"})
        result, seen = self.call([no_retry, {"ok": True}])
        self.assertEqual((type(result), len(seen)), (agent.AgentCallError, 1))

    def test_a_connection_failure_reports_its_kind_only(self) -> None:
        import urllib.error

        result, seen = self.call([urllib.error.URLError("no route")] * 3)
        self.assertEqual((str(result), len(seen)), ("연결 실패: URLError", 3))


if __name__ == "__main__":
    unittest.main()
