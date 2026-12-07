"""실험실 자동 실험 — 표준 묶음을 한 번에 돌리고, 무엇을 고를지 권고한다 (#378).

    python -m src.orchestration.lab auto    --world W --customers 2000 --seed 7 [--warmup-days 312] [--name 이름]
    python -m src.orchestration.lab explore --world W [--days 42]
    python -m src.orchestration.lab cycle   --world W --from-step N [--strategy S3] [--days 42]

왜 있나. 실험실의 `compare` 는 사람이 전략 · 예산 · 처치 · 모델을 골라 한 번씩 돌리는 도구다. 그런데 이 제품을 쓰는 이유는 실험을
설계하는 것이 아니라 **무엇을 보낼지 결정하는 것**이다 — 실험을 손으로 짜는 일 자체가 병목이다(리드 결정 2026-12-06). 그래서

  - ``auto``    세계를 만들고(없으면) 곧바로 ``explore`` 한다. 입력은 인원 · seed · 과거 기간뿐이다.
  - ``explore`` 지금 시점에서 **표준 묶음** 을 돈다 — 일곱 전략(S0 ~ S6)을 같은 시점에서 갈라 견주고, 가장 많이 남긴 전략을
                예산 50% · 200% 로 다시 돌린다(과제의 예산 시나리오 — SRS OPT-005). 그리고 결정 규칙으로 권고를 낸다.
  - ``cycle``   권고(또는 사람이 고른 전략)를 본선에 적용해 시간을 보낸 뒤 다시 ``explore`` 한다. 결정 → 진행 → 다음 결정.

권고는 **미리 정한 규칙** 이 낸다(`decide`). 결과를 보고 규칙을 고르지 않는다. 그리고 한 번의 실행에서 가장 높은 값을 고른
것이라는 한계를 권고에 함께 적는다 — 「적용 권장」이 아니라 「적용 후보」다. 사람이 고른다.

직접 설계하는 실험(`compare` · `advance` · `schedule`)은 그대로 있다. 이 모듈은 그 함수들을 불러 쓴다 — 예측 · 계획 · 분기 ·
측정의 정의는 한 벌이다. 지키는 선도 같다: 공개 시뮬레이터 계약만, 기록은 ``results/lab/`` 에만, 최종 평가 seed 는 거절.
"""

from __future__ import annotations

import argparse
import csv
import io
import time
from datetime import timedelta
from typing import Any, Mapping

from src.orchestration import lab, lab_timeline
from src.orchestration import run_sprint as rs
from src.simulator import api as sim

#: 표준 묶음의 전략 — 발표 자료의 일곱 가지 그대로. 사용자 규칙(RULE)은 값이 있어야 해서 직접 실험에서만 쓴다.
PORTFOLIO: tuple[str, ...] = ("S0", "S1", "S2", "S3", "S4", "S5", "S6")
#: 예산 시나리오 — 기준 예산(기존 규칙의 계획 비용 C_rule)의 몇 배인가. 1.0 은 표준 비교 그 자체다(SRS OPT-005 의 50 · 100 · 200%).
BUDGET_SHARES: tuple[float, ...] = (0.5, 1.0, 2.0)
#: 예산을 쓰는 전략 — S0 은 보내지 않고 S1 은 자기 계획 비용이 곧 기준 예산이라 예산 시나리오의 대상이 아니다.
BUDGETED: tuple[str, ...] = ("S2", "S3", "S4", "S5", "S6")
TARGET_PREVIEW = 12

#: 결정 규칙 — 결과를 보기 전에 정해 둔 것이다(이 상수가 화면 · 기록에 그대로 실린다).
DECISION_RULE = (
    "후보 = 기존 규칙(S1)과 무처치(S0)를 뺀 전략 중 기존 규칙 대비 이익 차이가 가장 큰 것. "
    "네 가지를 본다: ① 기존 규칙보다 더 남겼나 ② 아무것도 하지 않은 것보다 나은가 ③ 계획 비용이 예산 상한 안인가 "
    "④ 예측이 실제와 맞았나(무처치 세계에서 떠날 확률 상위 10% 의 실제 이탈 비율이 전체보다 높다). "
    "①이 아니면 「기존 규칙 유지」, 넷 다 맞으면 「적용 후보」, 그 밖은 「검토 필요」. "
    "한 세계에서 한 번 돌린 결과이므로 「적용 권장」은 내지 않는다 — 사람이 고른다."
)
CAUTIONS = (
    "가상 고객으로 한 번 돌려 본 결과입니다. 차이가 우연일 수 있고, 가장 높게 나온 방법을 고른 값이라 실제보다 크게 보일 수 있습니다.",
    "봉인한 최종 평가(스프린트 결과)와는 별개의 탐색 실행입니다.",
)

#: 결정 장부의 합계가 무엇인지 — 화면 · 기록에 그대로 실린다. 합계를 「기존 규칙만 쓴 세계와의 차이」로 읽으면 안 된다.
LEDGER_BASIS = (
    "결정 시점마다 실험에서 잰 「고른 방법 − 기존 규칙」 이익 차이를 더한 값입니다. "
    "처음부터 끝까지 기존 규칙만 쓴 세계와의 차이와는 다를 수 있습니다."
)
REALIZED_NOTE = (
    "본선은 실험 분기와 같은 시점 · 같은 난수에서 출발하므로, 같은 방법을 적용하면 실험에서 본 값이 그대로 나와야 합니다. "
    "다르면 적용 조건이 실험과 달랐다는 뜻입니다. 실제 서비스에서는 이 둘이 다를 수 있고, 그 차이를 보는 자리가 여기입니다."
)

PHASES_AUTO = (("create", "가상 고객 만들기"), ("history", "과거 생활 시뮬레이션"), ("predict", "예측 — 떠날 고객 · 쿠폰 효과 · 고객 가치"),
               ("branches", "평행 세계에서 전략 실험"), ("budget", "예산을 바꿔 다시 실험"), ("decide", "결과 정리 · 적용 후보 판정"))
PHASES_EXPLORE = PHASES_AUTO[2:]
PHASES_CYCLE = (("apply", "고른 전략 적용 · 시간 진행"),) + PHASES_EXPLORE


class Board:
    """진행 기록의 「단계 판」 — 화면이 지금 어느 단계인지, 평행 세계가 몇 개 끝났는지 그린다."""

    def __init__(self, job: lab.Job, phases: tuple[tuple[str, str], ...], command: str) -> None:
        self.job = job
        self.phases = [{"key": key, "label": label, "status": "pending", "detail": None} for key, label in phases]
        self.branches: dict[str, Any] = {"total": 0, "done": [], "current": None}
        self.command = command
        self._write()

    def _write(self) -> None:
        self.job.progress(kind="auto", command=self.command, phases=self.phases, branches=self.branches)

    def start(self, key: str, detail: str | None = None) -> None:
        for phase in self.phases:
            if phase["key"] == key:
                phase.update(status="running", detail=detail)
            elif phase["status"] == "running":
                phase["status"] = "done"
        self._write()

    def finish_all(self) -> None:
        for phase in self.phases:
            if phase["status"] in ("running", "pending"):
                phase["status"] = "done"
        self._write()

    def skip(self, key: str, detail: str) -> None:
        for phase in self.phases:
            if phase["key"] == key:
                phase.update(status="skipped", detail=detail)
        self._write()

    def plan_branches(self, total: int) -> None:
        self.branches = {"total": total, "done": [], "current": None}
        self._write()

    def branch(self, label: str, done: bool = False) -> None:
        if done:
            self.branches["done"] = [*self.branches["done"], label]
            self.branches["current"] = None
        else:
            self.branches["current"] = label
        self._write()


# ── 분기 하나 ───────────────────────────────────────────────────────────────
def run_branch(world_id: str, index: int, attempt: str, tag: str, strategy: str, point: Mapping[str, Any], budget_krw: float | None,
               days: int, snapshot: Any, main_proof: Mapping[str, Any], roots: list,
               series: dict[str, Any] | None = None) -> tuple[dict[str, Any], Any, dict[str, str]]:
    """전략 하나를 같은 시점에서 갈라 ``days`` 일 돌린다. `lab.cmd_compare` 의 분기와 같은 순서 · 같은 함수다.

    ``series`` 를 주면 이 분기의 날짜별 · 고객별 구매(`lab_timeline.branch_series`)를 ``series[strategy]`` 에 남긴다."""
    entry: dict[str, Any] = {"id": strategy, "name": rs._strategy_name(strategy)}
    try:
        assignments = lab.plan_for(strategy, point["scores"], budget_krw, point["costs"], None)
    except rs.NotRun as reason:
        entry.update(status="not_run", reason=str(reason))
        return entry, None, {}
    entry.update(lab.strategy_entry(strategy, assignments, point["costs"], point["at"]))
    root = lab.branch_root(world_id, index, attempt, f"{tag}{strategy}")
    roots.append(root)
    sim.restore(snapshot, output_root=root)
    if assignments:
        sim.apply_treatment(assignments)
    summary = sim.advance(days)
    metrics, raw = lab.window_metrics(point["at"], summary.end)
    kept: dict[str, Any] = {}
    churn = lab.churn_rate_in(point["events"], root, point["at"], days, summary, raw, main_proof, point["eligible"], keep=kept)
    outcomes = churn.pop("outcomes")
    if series is not None:
        series[strategy] = lab_timeline.branch_series(kept.get("events"), point["at"], summary.end,
                                                      lab_timeline.window_evidence(point["at"], days, kept.get("observation")))
    entry.update(status="ok", reason=None, end=lab.iso(summary.end), event_count=summary.event_count,
                 metrics={k: metrics[k] for k in ("revenue", "contribution_profit", "marketing_cost")}, churn_rate=churn)
    return entry, outcomes, dict(assignments)


def _value(record: Mapping[str, Any] | None) -> float | None:
    return lab.ok_value(record)


def _measure(value: float | None, reason: str) -> dict[str, Any]:
    return {"status": "ok", "value": value, "reason": None} if value is not None else {"status": "not_run", "value": None, "reason": reason}


def derive(row: dict[str, Any], no_action: Mapping[str, Any] | None) -> None:
    """화면이 계산하지 않도록 견줄 값을 여기서 낸다 — 무처치 대비 이익 · 구매 전환 · 지킨 고객 수 · 쓴 돈 1원당.

    하나라도 재료가 없으면 그 칸은 ``not_run`` 과 사유다(0 으로 채우지 않는다).
    """
    profit, cost = _value((row.get("metrics") or {}).get("contribution_profit")), _value((row.get("metrics") or {}).get("marketing_cost"))
    base_profit = _value(((no_action or {}).get("metrics") or {}).get("contribution_profit"))
    churn, base_churn = _value(row.get("churn_rate")), _value((no_action or {}).get("churn_rate"))
    n = (row.get("churn_rate") or {}).get("n")
    gain = None if profit is None or base_profit is None else profit - base_profit
    row["vs_no_action"] = _measure(gain, "이 전략 또는 아무것도 하지 않은 세계(S0)의 이익을 재지 못했다")
    row["conversion_rate"] = _measure(None if churn is None else 1.0 - churn, "이탈률을 재지 못했다")
    saved = None if churn is None or base_churn is None or type(n) is not int else round((base_churn - churn) * n)
    row["saved_customers"] = _measure(saved, "이 전략 또는 아무것도 하지 않은 세계(S0)의 떠난 비율을 재지 못했다")
    if gain is None or cost is None:
        row["return_per_won"] = _measure(None, "아무것도 하지 않은 세계 대비 이익 또는 마케팅비를 재지 못했다")
    elif cost <= 0:
        row["return_per_won"] = _measure(None, "쓴 마케팅비가 0 이라 1원당 값을 정의할 수 없다")
    else:
        row["return_per_won"] = _measure(gain / cost, "")


# ── 결정 규칙 ───────────────────────────────────────────────────────────────
def decide(rows: list[dict[str, Any]], check: Mapping[str, Any], budget: Mapping[str, Any], baseline: str = rs.BASELINE_STRATEGY) -> dict[str, Any]:
    """미리 정한 규칙(`DECISION_RULE`)으로 권고를 낸다. 값이 없는 칸은 판정하지 않고 「검토 필요」로 둔다."""
    by_id = {row["id"]: row for row in rows}
    base, nothing = by_id.get(baseline), by_id.get("S0")
    candidates = [row for row in rows if row["id"] not in (baseline, "S0") and row.get("status") == "ok"
                  and _value(row.get("incremental_profit")) is not None]
    ranking = [row["id"] for row in sorted((r for r in rows if _value(r.get("incremental_profit")) is not None),
                                           key=lambda r: -float(r["incremental_profit"]["value"]))]
    record: dict[str, Any] = {"rule": DECISION_RULE, "baseline": baseline, "ranking": ranking, "cautions": list(CAUTIONS),
                              "not_ok": [f"{row['id']} — {row.get('reason') or '재지 못했다'}" for row in rows if row.get("status") != "ok"]}
    if base is None or base.get("status") != "ok" or not candidates:
        return {**record, "verdict": "not_run", "pick": None, "checks": [],
                "reason": "기존 규칙(S1)의 결과가 없거나 견줄 전략이 하나도 끝나지 않았다"}
    best = max(candidates, key=lambda r: float(r["incremental_profit"]["value"]))
    gain = float(best["incremental_profit"]["value"])
    vs_nothing = _value(best.get("vs_no_action"))
    planned, limit = best.get("planned_cost_krw"), budget.get("planning_krw")
    hit, base_rate = check.get("top10_hit_rate"), check.get("base_rate")
    checks = [
        {"key": "beats_rule", "label": "기존 규칙보다 더 남겼나", "pass": gain > 0, "value": gain, "unit": "krw",
         "detail": "기존 규칙(S1) 대비 이익 차이"},
        {"key": "beats_nothing", "label": "아무것도 하지 않은 것보다 나은가", "pass": None if vs_nothing is None else vs_nothing > 0,
         "value": vs_nothing, "unit": "krw", "detail": "아무것도 하지 않은 세계(S0) 대비 이익 차이" if nothing else "아무것도 하지 않은 세계(S0)를 돌리지 못했다"},
        {"key": "within_budget", "label": "계획 비용이 예산 상한 안인가",
         "pass": None if planned is None or limit is None else float(planned) <= float(limit) + 0.5,
         "value": planned, "limit": limit, "unit": "krw", "detail": "계획 비용 대 예산 상한"},
        {"key": "prediction_sound", "label": "예측이 실제와 맞았나",
         "pass": None if check.get("status") != "ok" or hit is None or base_rate is None else float(hit) > float(base_rate),
         "value": hit, "limit": base_rate, "unit": "rate",
         "detail": "아무것도 하지 않은 세계에서, 떠날 확률 상위 10% 의 실제 이탈 비율 대 전체" if check.get("status") == "ok"
                   else f"대조하지 못했다 — {check.get('reason') or '사유 없음'}"},
    ]
    if gain <= 0:
        verdict, pick = "keep_rule", baseline
        reason = "기존 규칙보다 더 남긴 전략이 없다"
    elif all(item["pass"] is True for item in checks):
        verdict, pick, reason = "candidate", best["id"], "네 가지 확인을 모두 통과했다"
    else:
        verdict, pick = "review", best["id"]
        failed = [item["label"] for item in checks if item["pass"] is not True]
        reason = "확인하지 못했거나 통과하지 못한 것: " + " · ".join(failed)
    runner = next((sid for sid in ranking if sid not in (best["id"],)), None)
    return {**record, "verdict": verdict, "pick": pick, "best": best["id"], "runner_up": runner, "checks": checks, "reason": reason}


# ── 결정 장부 ───────────────────────────────────────────────────────────────
def _same_number(a: Any, b: Any) -> bool | None:
    if a is None or b is None or isinstance(a, bool) or isinstance(b, bool):
        return None
    try:
        return abs(float(a) - float(b)) < 0.5
    except (TypeError, ValueError):
        return None


def _same_time(a: Any, b: Any) -> bool | None:
    """두 시각 기록이 같은 순간인가 — 하나라도 없거나 읽지 못하면 ``None``."""
    if not isinstance(a, str) or not isinstance(b, str) or not a or not b:
        return None
    try:
        return lab.parse_stamp(a) == lab.parse_stamp(b)
    except (TypeError, ValueError):
        return None


def _same_costs(a: Any, b: Any) -> bool | None:
    """처치별 비용 가정이 같은가 — 처치마다 견준다(합이 같은 10/20 과 11/19 는 다르다). 기록이 없거나 비면 ``None``."""
    if not isinstance(a, Mapping) or not isinstance(b, Mapping) or not a or not b:
        return None
    if set(a) != set(b):
        return False
    each = [_same_number(a[arm], b[arm]) for arm in a]
    if any(same is False for same in each):
        return False
    return None if any(same is None for same in each) else True


def _same_assignment(a: Any, b: Any) -> bool | None:
    """배정 식별값(`lab.assignment_id`)이 같은가 — 한쪽이라도 기록이 없으면 ``None``(옛 기록은 대조하지 못한다)."""
    if not isinstance(a, str) or not isinstance(b, str) or not a or not b:
        return None
    return a == b


def applied_as_measured(source: Mapping[str, Any], advance: Mapping[str, Any], strategy: str | None) -> dict[str, Any]:
    """적용이 그 자동 실험과 **같은 조건** 이었나 — 기간 · 시작 시각 · 예측 모델 · 예산 상한 · 처치별 비용 가정 · 고를 수 있는 처치 ·
    배정(수 · 구성 · 비용과, 누구에게 무엇을 배정했는지의 식별값).

    ``verified`` 는 True(전부 같다) · False(다른 것이 있다) · None(기록이 없어 대조하지 못했다). 금액이 같다는 것만으로는
    같은 실험이었다고 말할 수 없다 — 그래서 장부의 일치 판정과 합계는 이 값이 True 인 결정만 쓴다.
    """
    differs: list[str] = []
    unknown: list[str] = []

    def judge(label: str, same: bool | None) -> None:
        if same is None:
            unknown.append(label)
        elif not same:
            differs.append(label)

    judge("기간", None if source.get("days") is None or advance.get("days") is None else source.get("days") == advance.get("days"))
    judge("시작 시각", _same_time(source.get("at"), advance.get("at")))     # 길이가 같아도 다른 날 시작한 진행은 그 실험이 아니다
    if strategy not in (None, "S0"):                      # 보내지 않는 진행은 기간과 시작 시각만 같으면 된다
        applied = advance.get("applied") if isinstance(advance.get("applied"), Mapping) else {}
        wanted = source.get("conditions") if isinstance(source.get("conditions"), Mapping) else {}
        used = applied.get("conditions") if isinstance(applied.get("conditions"), Mapping) else {}
        row = next((r for r in source.get("strategies", []) if isinstance(r, Mapping) and r.get("id") == strategy), None)
        judge("예측 모델", None if not source.get("models") or not applied.get("models") else source.get("models") == applied.get("models"))
        judge("이탈 예측 모델 종류", None if not wanted.get("churn_model") or not used.get("churn_model")
              else wanted.get("churn_model") == used.get("churn_model"))
        judge("고를 수 있는 처치", None if not wanted.get("arms") or not used.get("arms") else list(wanted["arms"]) == list(used["arms"]))
        judge("예산 상한", _same_number((wanted.get("budget") or {}).get("planning_krw"), (used.get("budget") or {}).get("planning_krw")))
        judge("처치별 비용 가정", _same_costs(wanted.get("costs"), applied.get("costs")))   # 합이 같아도 처치별 단가가 다르면 다른 실험이다
        if row is None or row.get("status") != "ok":
            unknown.append("그 실험의 배정")
        else:
            judge("대상 고객 수", None if row.get("n_targeted") is None or applied.get("n_targeted") is None
                  else row.get("n_targeted") == applied.get("n_targeted"))
            judge("처치 구성", None if row.get("treatment_mix") is None or applied.get("treatment_mix") is None
                  else dict(row["treatment_mix"]) == dict(applied["treatment_mix"]))
            judge("계획 비용", _same_number(row.get("planned_cost_krw"), applied.get("planned_cost_krw")))
            # 수와 합이 같아도 고객이 바뀌었거나 처치를 맞바꾼 배정은 다른 배정이다 — 식별값(누구에게 · 무엇을 · 언제)을 견준다
            judge("고객별 배정", _same_assignment(row.get("assignment_id"), applied.get("assignment_id")))
    if differs:
        return {"verified": False, "reason": "그 자동 실험과 다른 것: " + " · ".join(differs)}
    if unknown:
        return {"verified": None, "reason": "기록이 없어 대조하지 못한 것: " + " · ".join(unknown)}
    return {"verified": True, "reason": None}


def decision_entry(source: Mapping[str, Any], advance: Mapping[str, Any], strategy: str | None) -> dict[str, Any]:
    """결정 한 번 — 엔진이 고른 것 · 사람이 고른 것 · 그 실험이 잰 값 · 적용 뒤 본선에서 실제로 나온 값.

    잰 값은 그 자동 실험 단계의 줄에서 옮긴다(다시 계산하지 않는다). 실제 값은 진행 단계의 창 지표다. 적용이 그 실험과 같은
    조건이었는지(`applied_as_measured`)를 함께 적고, 같다고 확인된 결정에서만 「실험에서 잰 값과 같은가」를 판정한다.
    """
    applied = strategy or "S0"
    row = next((r for r in source.get("strategies", []) if isinstance(r, Mapping) and r.get("id") == applied), None) or {}
    decision = source.get("decision") if isinstance(source.get("decision"), Mapping) else {}
    cell = lambda record, reason: dict(record) if isinstance(record, Mapping) else _measure(None, reason)   # noqa: E731
    missing = f"자동 실험 단계에 {applied} 의 결과가 없다"
    expected = cell((row.get("metrics") or {}).get("contribution_profit"), missing)
    actual = cell((advance.get("metrics") or {}).get("contribution_profit"), "진행 단계의 이익을 재지 못했다")
    want, got = _value(expected), _value(actual)
    conditions = applied_as_measured(source, advance, strategy)
    return {
        "from_step": source.get("index"), "advance_step": advance.get("index"), "at": advance.get("at"), "end": advance.get("end"),
        "engine_pick": decision.get("pick"), "verdict": decision.get("verdict"), "applied": applied,
        "followed": None if decision.get("pick") is None else decision.get("pick") == applied,
        "conditions": conditions,
        "measured": {"incremental_profit": cell(row.get("incremental_profit"), missing), "vs_no_action": cell(row.get("vs_no_action"), missing),
                     "saved_customers": cell(row.get("saved_customers"), missing), "n_targeted": row.get("n_targeted"),
                     "contribution_profit": expected},
        "realized": {"contribution_profit": actual,
                     "matches_experiment": None if conditions["verified"] is not True or want is None or got is None else abs(want - got) < 0.5,
                     "note": REALIZED_NOTE},
    }


def _total(entries: list[Mapping[str, Any]], key: str) -> dict[str, Any]:
    """합계는 모든 결정이 「그 실험과 같은 조건으로 적용됐고 값이 있다」일 때만 낸다 — 빠진 결정을 0 으로 치지 않는다."""
    if not entries:
        return _measure(None, "아직 내린 결정이 없다")
    unverified = sum(1 for entry in entries if (entry.get("conditions") or {}).get("verified") is not True)
    if unverified:
        return _measure(None, f"결정 {len(entries)}번 중 {unverified}번은 적용 조건을 그 실험과 대조하지 못했거나 달라서 더하지 않았다")
    values = [_value((entry.get("measured") or {}).get(key)) for entry in entries]
    lacking = sum(1 for value in values if value is None)
    if lacking:
        return _measure(None, f"결정 {len(entries)}번 중 {lacking}번은 값을 재지 못해 더하지 않았다")
    return _measure(float(sum(values)), "")


def build_ledger(steps: list[Mapping[str, Any]]) -> dict[str, Any]:
    """세계의 결정 장부 — 결정에서 나온 진행 단계마다, 그 출처 실험과 다시 대조해 한 줄씩 만든다(화면이 더하지 않도록).

    저장된 줄을 믿지 않고 단계 기록에서 매번 다시 만든다 — 장부는 단계 기록의 요약이지 따로 쌓이는 값이 아니다.
    출처 실험을 찾지 못한 결정은 「대조하지 못함」으로 남고 합계를 보류시킨다.
    """
    by_index = {step.get("index"): step for step in steps if isinstance(step, Mapping)}
    entries: list[dict[str, Any]] = []
    for step in steps:
        stored = step.get("decided") if isinstance(step, Mapping) and step.get("kind") == "advance" else None
        if not isinstance(stored, Mapping):
            continue
        source = by_index.get(stored.get("from_step"))
        if isinstance(source, Mapping) and source.get("kind") == "explore":
            applied = stored.get("applied")
            entries.append(decision_entry(source, step, None if applied == "S0" else applied))
        else:
            entries.append({**stored, "conditions": {"verified": None, "reason": "출처 자동 실험 단계를 찾지 못했다"},
                            "realized": {**(stored.get("realized") or {}), "matches_experiment": None}})
    followed = [entry for entry in entries if entry.get("followed") is True]
    return {"n_decisions": len(entries), "n_followed": len(followed),
            "totals": {"vs_rule": _total(entries, "incremental_profit"), "vs_no_action": _total(entries, "vs_no_action")},
            "basis": LEDGER_BASIS, "entries": entries}


# ── 대상 고객 목록 (SRS DB-010) ──────────────────────────────────────────────
TARGET_COLUMNS = ("customer_id", "churn_probability", "uplift_score", "clv", "segment", "priority_score", "recommended_action")


def target_list(assignments: Mapping[str, str], scores: Mapping[str, Any]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """고른 전략이 보내려는 고객 — 과제가 요구한 일곱 열. 점수가 없는 칸은 비워 두고(``None``) 사유를 따로 돌려준다.

    4분면 · 우선순위는 의사결정 계층의 함수(`segments.assign_quadrants` · `priority_score`)를 그대로 부른다.
    우선순위가 높은 순, 없으면 뒤로. 같은 값은 고객 ID 순.
    """
    import math

    from src.decision.segments import assign_quadrants, priority_score, uplift_score

    missing: dict[str, str] = {}
    ids = sorted(map(str, assignments))
    churn_p, cate, clv = scores.get("churn_p"), scores.get("cate"), scores.get("clv")
    uplift = quadrant = priority = None
    if cate is not None:
        uplift = uplift_score(cate)
        uplift.index = uplift.index.map(str)
        priority = priority_score(cate, clv)
        priority.index = priority.index.map(str)
        if churn_p is not None:
            quadrant = assign_quadrants(uplift, churn_p.rename(index=str))
    else:
        missing["uplift_score"] = "쿠폰 효과 예측이 없다"
    if churn_p is None:
        missing["churn_probability"] = "이탈 예측이 없다"
    if clv is None:
        missing["clv"] = "고객 가치 예측이 없다"
        missing["priority_score"] = "고객 가치 예측이 없어 우선순위를 내지 못했다"

    def cell(series: Any, cid: str) -> Any:
        if series is None:
            return None
        try:
            value = series.rename(index=str).get(cid) if hasattr(series, "rename") else None
        except Exception:  # noqa: BLE001
            value = None
        if value is None or (isinstance(value, float) and math.isnan(value)):
            return None
        return value if isinstance(value, str) else float(value)

    rows = [{"customer_id": cid, "churn_probability": cell(churn_p, cid), "uplift_score": cell(uplift, cid),
             "clv": cell(clv, cid), "segment": cell(quadrant, cid), "priority_score": cell(priority, cid),
             "recommended_action": assignments[cid] if cid in assignments else assignments.get(cid)} for cid in ids]
    rows.sort(key=lambda r: (r["priority_score"] is None, -(r["priority_score"] or 0.0), r["customer_id"]))
    return rows, missing


def write_targets(world_id: str, index: int, rows: list[dict[str, Any]]) -> str:
    name = f"targets-step{index:02d}.csv"
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(TARGET_COLUMNS))
    writer.writeheader()
    for row in rows:
        writer.writerow({key: "" if row[key] is None else row[key] for key in TARGET_COLUMNS})
    path = lab.world_dir(world_id) / name
    tmp = path.with_name(f".{name}.tmp")
    tmp.write_text(buffer.getvalue(), encoding="utf-8")
    tmp.replace(path)
    return name


# ── 표준 묶음 ───────────────────────────────────────────────────────────────
def explore(world_id: str, job: lab.Job, board: Board, days: int) -> dict[str, Any]:
    """지금 시점에서 표준 묶음을 돌리고 단계(``kind: "explore"``)를 세계 기록에 붙인다. 붙인 단계를 돌려준다."""
    conditions = {"strategies": list(PORTFOLIO), "arms": list(lab.ARMS), "rule": None, "churn_model": "hist_gb",
                  "budget": {"mode": "c_rule", "krw": None}}
    t0 = time.time()
    attempt = lab.new_attempt()
    roots: list = []
    saved = False
    try:
        world = lab.read_world(world_id)
        if world.get("status") != "ready":
            raise lab.LabError(f"세계가 준비 상태가 아니다: {world.get('status')}")
        index = len(world["steps"])
        board.start("predict")
        point = lab._decision_point(world, job, conditions)
        at, budget = point["at"], point["budget"]
        main_proof = rs.verify_event_run(point["main_root"], world["state"]["main_run_id"])
        snapshot = sim.snapshot()

        board.start("branches", f"전략 {len(PORTFOLIO)}가지를 같은 시점에서 갈라 {days}일씩")
        board.plan_branches(len(PORTFOLIO) + len([s for s in BUDGET_SHARES if s != 1.0]))
        rows: list[dict[str, Any]] = []
        plans: dict[str, dict[str, str]] = {}
        series: dict[str, Any] = {}
        check: dict[str, Any] = {"status": "not_run", "reason": "아무것도 하지 않은 세계(S0)의 결과가 없다"}
        for strategy in PORTFOLIO:
            job.stage(f"{strategy} — 같은 시점에서 갈라 {days}일 진행")
            board.branch(strategy)
            entry, outcomes, plan = run_branch(world_id, index, attempt, "", strategy, point, budget["planning_krw"], days, snapshot,
                                               main_proof, roots, series)
            rows.append(entry)
            plans[strategy] = plan
            if strategy == "S0" and outcomes is not None and "churn_p" in point["scores"]:
                check = lab.prediction_check(point["scores"]["churn_p"], outcomes, point["eligible"])
            board.branch(strategy, done=True)

        done = {row["id"]: row for row in rows if row.get("status") == "ok"}
        base_profit = _value((done.get(rs.BASELINE_STRATEGY, {}).get("metrics") or {}).get("contribution_profit"))
        for row in rows:
            profit = _value((row.get("metrics") or {}).get("contribution_profit"))
            row["incremental_profit"] = _measure(None if profit is None or base_profit is None else profit - base_profit,
                                                 row.get("reason") or "이 전략 또는 기존 규칙(S1)의 이익을 재지 못했다")
            derive(row, done.get("S0"))
        decision = decide(rows, check, budget)

        # 예산 시나리오 — 가장 많이 남긴 AI 전략을 기준 예산의 50% · 200% 로 다시 돌린다(100% 는 위 표준 비교의 그 줄이다).
        scenarios: list[dict[str, Any]] = []
        subject = decision.get("best") if decision.get("best") in BUDGETED else None
        c_rule = budget.get("c_rule_krw")
        if subject is None or c_rule is None:
            board.skip("budget", "예산을 쓰는 AI 전략의 결과가 없거나 기준 예산을 정하지 못했다")
        else:
            board.start("budget", f"{subject} 를 기준 예산의 50% · 200% 로")
            for share in BUDGET_SHARES:
                amount = float(c_rule) * share
                if share == 1.0:
                    row = {**done[subject], "share": share, "budget_krw": amount, "source": "표준 비교의 같은 줄"}
                else:
                    label = f"{subject} · 예산 {int(share * 100)}%"
                    job.stage(f"{label} — 같은 시점에서 갈라 {days}일 진행")
                    board.branch(label)
                    row, _, _ = run_branch(world_id, index, attempt, f"b{int(share * 100)}-", subject, point, amount, days, snapshot,
                                           main_proof, roots)
                    row.update(share=share, budget_krw=amount, source="예산만 바꾼 분기")
                    profit = _value((row.get("metrics") or {}).get("contribution_profit"))
                    row["incremental_profit"] = _measure(None if profit is None or base_profit is None else profit - base_profit,
                                                         row.get("reason") or "이 분기 또는 기존 규칙(S1)의 이익을 재지 못했다")
                    derive(row, done.get("S0"))
                    board.branch(label, done=True)
                scenarios.append(row)
        sim.discard_snapshot(snapshot)

        board.start("decide")
        targets: dict[str, Any] = {"status": "not_run", "reason": "고른 전략이 없다"}
        pick = decision.get("pick")
        if pick and plans.get(pick):
            listed, missing = target_list(plans[pick], point["scores"])
            targets = {"status": "ok", "reason": None, "strategy": pick, "n": len(listed), "columns": list(TARGET_COLUMNS),
                       "file": write_targets(world_id, index, listed), "preview": listed[:TARGET_PREVIEW],
                       "order": "우선순위(쿠폰 효과 × 고객 가치)가 높은 순 — 없으면 뒤", "missing": missing}
        elif pick:
            targets = {"status": "not_run", "reason": f"{pick} 는 이번에 보낼 고객이 없다"}
        step = {
            "index": index, "kind": "explore", "at": lab.iso(at), "end": lab.iso(at + timedelta(days=days)), "days": days,
            "note": None, "conditions": {**conditions, "budget": budget, "costs": point["costs"], "cost_source": point["cost_source"]},
            "prediction": point["prediction"], "prediction_check": check, "baseline": rs.BASELINE_STRATEGY, "strategies": rows,
            "budget_scenarios": {"status": "ok" if scenarios else "not_run", "strategy": subject, "c_rule_krw": c_rule,
                                 "reason": None if scenarios else "예산을 쓰는 AI 전략의 결과가 없거나 기준 예산을 정하지 못했다",
                                 "rows": scenarios,
                                 "definitions": {"conversion_rate": "쿠폰을 보낼 수 있는 고객 가운데 그 기간에 구매한 비율(1 − 떠난 비율)",
                                                 "saved_customers": "(아무것도 하지 않았을 때 떠난 비율 − 이 방법에서 떠난 비율) × 쿠폰을 보낼 수 있는 고객 수",
                                                 "return_per_won": "(이 방법의 이익 − 아무것도 하지 않았을 때의 이익) ÷ 쓴 마케팅비"}},
            "decision": decision, "targets": targets,
            # 날짜별 구매 · 미리 본 다음 구간 · 고객별 두 세계 비교 — 못 만들어도 실험은 남는다(칸마다 자기 상태와 사유)
            "timeline": lab_timeline.build(world, point["events"], at, at + timedelta(days=days), series, decision.get("pick"), plans, rows,
                                           lab_timeline.main_evidence(point["main_root"], main_proof, point.get("history_raw"))),
            "attempt": attempt, "models": point["models"], "portfolio": "standard-v1",
            "world_advanced": False, "measure": lab.MEASURE_NOTE, "created_at": lab.now_iso(), "seconds": round(time.time() - t0, 1),
        }
        world["steps"].append(step)
        lab.write_json(lab.world_dir(world_id) / "world.json", world)
        saved = True
        board.finish_all()
        return step
    except Exception:
        if not saved:
            try:
                job.progress(recorded=False, cleanup=lab.remove_branches(world_id, roots))
            except Exception:  # noqa: BLE001 — 정리 기록을 못 남겨도 원래 예외를 올린다
                pass
        raise


# ── 명령 ───────────────────────────────────────────────────────────────────
def _days(args: argparse.Namespace) -> int:
    days = getattr(args, "days", None) or rs.LABEL_WINDOW_DAYS
    if not (7 <= days <= lab.MAX_STEP_DAYS):
        raise lab.LabError(f"실험 기간은 7 ~ {lab.MAX_STEP_DAYS} 일 사이로 고른다")
    return days


def cmd_auto(args: argparse.Namespace) -> str:
    """세계가 없으면 만들고, 곧바로 표준 묶음을 돈다 — 한 번의 접수 · 한 진행 기록."""
    exists = (lab.world_dir(args.world) / "world.json").exists()
    job = lab.Job(args.world, "auto", {"customers": args.customers, "seed": args.seed, "warmup_days": args.warmup_days,
                                       "days": getattr(args, "days", None)})
    board = Board(job, PHASES_EXPLORE if exists else PHASES_AUTO, "auto")
    try:
        days = _days(args)          # 접수한 뒤에 본다 — 맞지 않는 기간도 진행 기록에 거절로 남는다
        if not exists:
            lab.cmd_create(args, outer=job, on_phase=board.start)
        explore(args.world, job, board, days)
        job.finish("done")
    except Exception as error:
        job.fail(error)
        raise
    return args.world


def cmd_explore(args: argparse.Namespace) -> str:
    job = lab.Job(args.world, "explore", {"days": getattr(args, "days", None)})
    board = Board(job, PHASES_EXPLORE, "explore")
    try:
        days = _days(args)
        explore(args.world, job, board, days)
        job.finish("done")
    except Exception as error:
        job.fail(error)
        raise
    return args.world


def _cycle_checks(source: Mapping[str, Any], strategy: str | None) -> Any:
    """적용 직전에 부르는 확인 — 지금 만든 배정이 그 자동 실험의 것과 같은 조건 · 같은 배정이 아니면 적용하지 않는다."""
    wanted = source.get("conditions") if isinstance(source.get("conditions"), Mapping) else {}
    row = next((r for r in source.get("strategies", []) if isinstance(r, Mapping) and r.get("id") == strategy), None) or {}

    def check(applied: Mapping[str, Any], point: Mapping[str, Any]) -> None:
        again = "지금 시점에서 자동 실험을 다시 돌린 뒤 결정한다"
        if source.get("models") != point.get("models"):
            raise lab.LabError(f"그 자동 실험이 쓴 예측 모델과 지금 불러온 모델이 다르다 — {again}")
        if wanted.get("costs") != point.get("costs"):
            raise lab.LabError(f"쿠폰 비용 가정이 그 자동 실험과 다르다 — {again}")
        if _same_number((wanted.get("budget") or {}).get("planning_krw"), (point.get("budget") or {}).get("planning_krw")) is not True:
            raise lab.LabError(f"예산 상한이 그 자동 실험과 다르다 — {again}")
        same_plan = (row.get("n_targeted") == applied.get("n_targeted") and dict(row.get("treatment_mix") or {}) == dict(applied.get("treatment_mix") or {})
                     and _same_number(row.get("planned_cost_krw"), applied.get("planned_cost_krw")) is True)
        if not same_plan:
            raise lab.LabError(f"지금 만든 배정이 그 자동 실험의 배정과 다르다(대상 {applied.get('n_targeted')}명 대 {row.get('n_targeted')}명) — {again}")
        # 수 · 구성 · 비용 합이 같아도 고객이 바뀌었거나 처치를 맞바꿨을 수 있다 — 누구에게 무엇을 배정했는지의 식별값을 견준다
        same_people = _same_assignment(row.get("assignment_id"), applied.get("assignment_id"))
        if same_people is None:
            lacking = "그 자동 실험의 기록" if not row.get("assignment_id") else "지금 만든 배정"
            raise lab.LabError(f"{lacking}에 고객별 배정의 식별값이 없어 같은 배정인지 확인할 수 없다 — {again}")
        if same_people is False:
            raise lab.LabError(f"지금 만든 배정이 그 자동 실험의 배정과 다르다(대상 수와 비용은 같지만 고객 또는 처치가 다르다) — {again}")

    return check


APPLY_UNSAVED = ("본선에 적용 · 진행을 시작한 뒤 세계 기록을 저장하기 전에 멈췄다 — 본선(이벤트 · 저장된 상태)이 세계 기록보다 "
                 "앞서 있을 수 있다")
APPLY_UNCHANGED = "본선을 바꾸기 시작한 뒤 멈췄지만, 본선의 마지막 실행 기록이 세계 기록의 것과 같다고 확인했다 — 본선에 남은 것이 없다"


def apply_state(world_id: str, job_id: str, progress: Mapping[str, Any] | None) -> dict[str, Any]:
    """이 명령의 적용이 세계 기록에 저장됐나 — 실패로 닫을 때 「어디까지 남았나」를 가르는 근거(#381 리뷰).

    저장 완료의 근거는 **세계 기록 안에 이 명령의 ``job_id`` 를 가진 진행 단계가 있는 것** 하나다(단계 · 결정 · 장부는 한 번의
    교체로 함께 저장된다). 그 단계가 없을 때는 본선을 바꾸기 시작했는지(`lab.cmd_advance` 가 진행 기록에 적는 ``main_line``)로 가른다.

      ``applied``      그 단계가 있다 — 적용은 저장됐다.
      ``not_applied``  그 단계가 없고 본선을 바꾸기 전에 멈췄다 — 아무것도 적용되지 않았다. 본선을 바꾸기 시작한 뒤 멈췄더라도
                       그 자리에서 본선을 맞대 「기록보다 나아가지 않았다」고 확인된 경우(`lab.hold_if_unsettled`)는 여기에 든다.
      ``unknown``      세계 기록을 읽지 못했거나, 본선을 바꾸기 시작한 뒤 기록을 저장하기 전에 멈췄고 본선이 그대로라고 확인되지
                       않았다 — 세계가 그대로라고 말할 수 없다. 이 상태로 닫는 명령은 보류 기록(`hold.json`)을 남긴다.
    """
    try:
        world = lab.read_world(world_id)
    except Exception as error:  # noqa: BLE001 — 읽지 못한 것 자체가 답이다
        return {"state": "unknown", "reason": f"세계 기록을 읽지 못했다 — {type(error).__name__}: {error}"}
    steps = world.get("steps") if isinstance(world.get("steps"), list) else []
    step = next((s for s in steps if isinstance(s, Mapping) and s.get("kind") == "advance" and s.get("job_id") == job_id), None)
    if step is not None:
        return {"state": "applied", "reason": None, "step": step.get("index"), "at": step.get("at"), "end": step.get("end")}
    touched = progress.get("main_line") if isinstance(progress, Mapping) else None
    if touched == "unchanged":
        return {"state": "not_applied", "reason": APPLY_UNCHANGED}
    if touched is not None:
        return {"state": "unknown", "reason": APPLY_UNSAVED}
    return {"state": "not_applied", "reason": None}


def cmd_cycle(args: argparse.Namespace) -> str:
    """결정한 전략을 본선에 적용해 시간을 보낸 뒤 다시 표준 묶음을 돈다.

    적용은 **그 자동 실험이 기록한 기간과 조건** 으로만 한다 — 기간 · 고를 수 있는 처치 · 예산 방식 · 이탈 예측 모델 종류를
    그 단계의 기록에서 읽고, 적용 직전에 예측 모델 · 비용 가정 · 예산 상한 · 배정(누구에게 무엇을)이 그 실험과 같은지 확인한다.
    다르거나 확인할 근거가 없으면 아무것도 적용하지 않고 멈춘다. 진행 단계와 결정의 출처 · 장부 · 이 명령의 ``job_id`` 는 한 번의
    쓰기로 함께 저장한다. 실패로 닫을 때는 그 닫는 기록에 적용이 저장됐는지(`apply_state`)를 함께 적는다 — 저장된 적용을
    「남지 않았다」고도, 확인하지 못한 것을 「세계가 그대로」라고도 말하지 않기 위해서다.
    """
    job = lab.Job(args.world, "cycle", {"from_step": args.from_step, "strategy": args.strategy, "days": getattr(args, "days", None)})

    def closing(_error: BaseException) -> None:
        progress = job.body.get("progress") or {}
        if (progress.get("apply_state") or {}).get("state") == "applied":
            return                          # 적용이 저장된 것을 이미 안다 — 뒤의 실패가 그 사실을 바꾸지 않는다
        state = apply_state(args.world, job.job_id, progress)
        if state["state"] == "unknown":
            # 확인하지 못한 적용은 진행 기록만으로 두지 않는다 — 다음 접수가 이 기록을 덮어도 보류는 남는다(#381 재리뷰).
            # 보통은 본선을 바꾸기 전에 남긴 기록이 이미 있다(`lab.mark_changing`). 없으면 여기서 쓰고, 그 쓰기가 실패해도
            # 「적용 불명 · 보류 기록 없음」을 닫는 기록에 그대로 적는다 — 다음 접수가 그것을 보류 기록으로 옮긴다
            # (`lab_launch.keep_unsettled`, 4차 리뷰 P2).
            held = lab.read_hold(args.world) is not None
            if not held:
                check = progress.get("main_line_check") if isinstance(progress.get("main_line_check"), Mapping) else {
                    "state": "unknown", "reason": state["reason"], "recorded_run_id": None, "head_run_id": None, "checked_at": lab.now_iso()}
                held = lab.try_hold(args.world, job, check, state["reason"], None)
            progress = {**progress, "held": held}
        job.body["progress"] = {**progress, "apply_state": state}

    job.before_fail = closing
    board = Board(job, PHASES_CYCLE, "cycle")
    try:
        world = lab.read_world(args.world)
        source = next((s for s in world.get("steps", []) if s.get("index") == args.from_step and s.get("kind") == "explore"), None)
        if source is None:
            raise lab.LabError(f"단계 {args.from_step} 는 자동 실험 단계가 아니다")
        if source.get("at") != world["timeline"].get("now"):
            raise lab.LabError("그 자동 실험 뒤로 세계가 이미 진행됐다 — 지금 시점에서 자동 실험을 다시 돌린 뒤 결정한다")
        strategy = args.strategy
        if strategy is not None and strategy not in PORTFOLIO:
            raise lab.LabError(f"적용할 수 없는 전략: {strategy!r}")
        if strategy == "S0":
            strategy = None
        days = source.get("days")
        if type(days) is not int or not (7 <= days <= lab.MAX_STEP_DAYS):
            raise lab.LabError("그 자동 실험의 기간 기록이 없다 — 지금 시점에서 자동 실험을 다시 돌린 뒤 결정한다")
        asked = getattr(args, "days", None)
        if asked is not None and asked != days:
            raise lab.LabError(f"그 자동 실험은 {days}일로 견줬다 — 다른 기간({asked}일)으로는 적용하지 않는다. 그 기간으로 자동 실험을 다시 돌린 뒤 결정한다")
        wanted = source.get("conditions") if isinstance(source.get("conditions"), Mapping) else {}
        budget = wanted.get("budget") if isinstance(wanted.get("budget"), Mapping) else {}
        if strategy is not None:
            row = next((r for r in source.get("strategies", []) if r.get("id") == strategy), None)
            if row is None or row.get("status") != "ok":
                raise lab.LabError(f"{strategy} 는 그 자동 실험에서 끝나지 않았다 — 끝난 전략만 적용한다")
            if not wanted.get("arms") or not wanted.get("churn_model") or budget.get("mode") not in ("c_rule", "explicit"):
                raise lab.LabError("그 자동 실험의 조건 기록이 온전하지 않다 — 지금 시점에서 자동 실험을 다시 돌린 뒤 결정한다")
        board.start("apply", f"{strategy or '처치 없이'} · {days}일")
        note = f"자동 실험 단계 {args.from_step} 의 결정"
        advance = argparse.Namespace(world=args.world, days=days, strategy=strategy, strategies=None,
                                     arms=",".join(wanted.get("arms") or []) or None,
                                     budget_krw=budget.get("krw") if budget.get("mode") == "explicit" else None,
                                     rule_min_days=28, rule_max_days=90, rule_min_orders=2, rule_action="T3",
                                     churn_model=wanted.get("churn_model") or "hist_gb", note=note)

        kept: dict[str, Any] = {}

        def attach(record: dict[str, Any], step: dict[str, Any]) -> None:
            step["job_id"] = job.job_id            # 저장 완료의 근거 — 이 명령이 이 단계를 만들었다
            step["decided"] = decision_entry(source, step, strategy)
            record["ledger"] = build_ledger(record["steps"])
            kept.update(step=step.get("index"), at=step.get("at"), end=step.get("end"))   # 쓰기 직전 — 아직 저장된 것은 아니다

        lab.cmd_advance(advance, outer=job, before_apply=_cycle_checks(source, strategy) if strategy is not None else None, before_save=attach)
        # `cmd_advance` 가 예외 없이 돌아왔다 = 단계가 저장됐다. 세계를 다시 읽지 않고(그 읽기가 실패해도 적용은 끝난 것이다)
        # 쓰기 직전에 잡아 둔 값으로 적는다 — 뒤의 자동 실험이 실패해도 화면이 「적용은 끝났다」고 말할 수 있게.
        job.progress(applied={"step": kept.get("step"), "strategy": strategy or "S0", "at": kept.get("at"), "end": kept.get("end"), "days": days},
                     apply_state={"state": "applied", "reason": None, "step": kept.get("step"), "at": kept.get("at"), "end": kept.get("end")})
        # 여기부터가 「다음 자동 실험」이다. 위의 기록 쓰기가 실패하면 이 줄에 오지 않으므로, 닫는 기록에 이 표시가 없으면
        # 다음 실험은 시작하지 않은 것이다 — 화면이 그 경계의 실패를 「실험 실패」로 부르지 않게 한다(#381 재리뷰 P3).
        job.body["progress"]["next_experiment"] = "started"
        explore(args.world, job, board, days)
        job.finish("done")
    except Exception as error:
        if job.body.get("status") not in ("failed", "refused"):   # `cmd_advance` 가 이미 닫았으면 그대로 둔다
            job.fail(error)
        raise
    return args.world
