"""실험실(Lab) 분석 에이전트 — 실험 기록을 읽어 요약하고 **다음 실험을 제안**한다 (리드 결정 2026-12-06).

    python -m src.orchestration.lab_agent --world W-… [--model claude-opus-5-5] [--question "리드가 묻는 말"]

무엇을 하나
  1. `results/lab/<world_id>/world.json` **하나만** 읽어 단계별 요약 입력을 만든다(`build_digest`). 고를 값을 하나씩 집어
     옮기는 방식(화이트리스트)이라 파일 경로 · 상태 ID · 실행 ID · 출처 기록은 들어가지 않는다. 자유 문장(사유 · 메모)에 섞여
     있을 수 있는 절대 경로와 고객 ID 는 지운다.
  2. Claude(Messages API)에 요약 입력을 보내고 **JSON 스키마로 고정한 출력**을 받는다 — 한 줄 결론 · 요약 · 관찰 · 주의 ·
     다음 실험 제안 · 이어서 물어볼 만한 질문. ``--question`` 이 있으면 **질문에 답하는 대화**다(리드 결정 2026-12-10) — 같은 단계
     수에서 오간 앞선 문답을 최근 몇 개 함께 보내 이어 묻기가 되게 하고, 깊이를 낮춰 빨리 답한다. 출력 형식은 같다.
  3. 제안은 실험실 엔진(`lab.py`)이 받는 값인지 **이 코드에서 다시 검사**한다(`check_proposal`). 화면이 이 제안을 그대로
     실행 인자로 채울 수 있기 때문이다. 하나라도 벗어나면 제안을 버리고 사유를 남긴다 — 고쳐서 살리지 않는다.
  4. 결과를 `results/lab/<world_id>/agent/<NN>.json` 에 쓴다(임시 파일 → 바꿔치기).

지키는 것
  - **에이전트는 제안만 한다.** 이 모듈은 엔진을 부르지 않는다. 사람이 승인해야 실행된다.
  - 키는 환경변수 ``ANTHROPIC_API_KEY`` 에서만 읽는다. 인자 · 파일로 받지 않고, 기록 · 로그 · 오류 문장에 싣지 않는다.
    키가 없으면 호출하지 않고 ``not_run`` 으로 남긴다(종료 코드 3) — 지어낸 분석으로 대신하지 않는다.
  - 표준 라이브러리만 쓴다. 이 저장소의 고정 의존성에 ``anthropic`` SDK 가 없어(추가하지 않기로 했다) ``urllib`` 로 Messages API 를
    직접 부른다. 의존성을 추가하게 되면 공식 SDK 로 바꾼다.
  - 모델 기본값은 ``claude-opus-5-5`` 다(``AIROI_LAB_AGENT_MODEL`` · ``--model`` 로 바꾼다). 이 모델은 생각(thinking)을 끌 수
    없어 ``thinking`` 을 보내지 않고 ``output_config.effort`` 로만 깊이를 정한다. 도구 호출 강제(``tool_choice``)도 받지 않아
    구조화 출력(``output_config.format``)을 쓴다. 안전 분류기가 거절하면 서버가 권장 모델로 다시 돌리도록
    ``fallbacks: "default"`` 를 켜 둔다(베타 ``server-side-fallback-2026-07-01``). 실제로 답한 모델은 기록의 ``model`` 에 남는다.
  - 보내는 것은 가상 고객 시뮬레이션의 집계 수치뿐이다. 개인정보 · 숨김 영역 · 정답지는 이 모듈이 읽지도 보내지도 않는다.

종료 코드: 0 분석을 썼다 · 1 호출 실패 또는 응답 형식 위반(``failed``) · 2 입력 오류(세계 기록 없음 등) · 3 키가 없어 미실행(``not_run``).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

LAB = "lab-v0"
REPO_ROOT = Path(__file__).resolve().parents[2]
KST = timezone(timedelta(hours=9), "KST")

DEFAULT_MODEL = "claude-opus-5-5"
API_VERSION = "2026-10-21"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TOKENS = 16000
EFFORT = "medium"            # 이 모델의 기본값과 같다. 명시해 둔다 — 기본값이 모델마다 달라서다.
EFFORT_CHAT = "low"          # 질문에 답할 때 — 화면에서 기다리는 대화라 깊이를 낮춘다(기록은 같은 것을 읽는다).
MAX_HISTORY = 3              # 이어 묻기에 함께 보내는 앞선 문답 수(같은 단계 수에서 오간 것만)
MAX_FOLLOWUPS = 3            # 이어서 물어볼 만한 질문 — 화면이 버튼으로 그린다
TIMEOUT_SECONDS = 300
MAX_RETRIES = 2

# ── 엔진이 받는 값 ────────────────────────────────────────────────────────────
# `lab.py` · `custom_rule.py` 의 허용 값과 같아야 한다. 이 모듈을 표준 라이브러리만으로 불러올 수 있게 여기에 다시 적고,
# 어긋나는지는 `tests/test_orchestration_lab_agent.py` 가 엔진을 불러 대조한다(의존성이 없는 잡에서는 그 대조만 건너뛴다).
STRATEGY_IDS: tuple[str, ...] = ("S0", "S1", "S2", "S3", "S4", "S5", "S6", "RULE")
ARMS: tuple[str, ...] = ("T1", "T2", "T3", "T4")
MAX_STEP_DAYS = 180
MIN_COMPARE_DAYS = 7
MIN_ADVANCE_DAYS = 1
RULE_KEYS: tuple[str, ...] = ("min_days_since_last_purchase", "max_days_since_last_purchase",
                              "min_lifetime_order_count", "action")

STRATEGY_PLAIN = {
    "S0": "아무것도 하지 않음",
    "S1": "기존 규칙 — 마지막 구매 후 28~90일 · 2회 이상 구매 고객에게 7,000원 쿠폰(T3). 비교의 기준",
    "S2": "AI ① 떠날 고객 예측 — 떠날 확률이 높은 고객부터, 처치는 T3 하나",
    "S3": "AI ② + 쿠폰 효과 예측 — 고객마다 예상 효과가 가장 큰 처치",
    "S4": "AI ③ + 고객 가치 — 예상 효과 × 고객 가치 − 비용이 큰 고객부터",
    "S5": "AI ④ + 예산 최적화 — 예산 안에서 합이 가장 크게",
    "S6": "규칙이 고른 고객 + AI 가 고른 처치",
    "RULE": "사용자 규칙 — S1 과 같은 꼴에 값(미구매 일수 범위 · 최소 구매 횟수 · 처치)만 바꾼 것",
}
ARM_PLAIN = {"T1": "배송비 면제", "T2": "3,000원 쿠폰", "T3": "7,000원 쿠폰", "T4": "재구매 알림"}

SYSTEM_PROMPT = f"""당신은 쿠폰 실험을 돕는 분석가입니다. 가상 쇼핑몰의 「실험실」 기록을 읽고, 리드가 다음에 무엇을 해 볼지 정하도록 돕습니다.

기록이 무엇인지
- 모든 수치는 **가상 고객 시뮬레이션**의 결과입니다. 실제 고객 데이터가 아닙니다.
- 각 단계는 **탐색 실행 1회**입니다. 구간 추정(신뢰구간)이 없습니다. 차이가 작으면 우연일 수 있다고 말하고, "입증됐다" · "확실하다" 같은 표현은 쓰지 않습니다.
- 이 기록은 봉인된 최종 평가와 **별개**입니다. 이익 · 매출 · 마케팅비는 그 기간 세계 전체의 값이라 최종 평가의 수치와 정의가 다릅니다. 최종 평가의 숫자를 아는 척하거나 견주지 않습니다.
- compare 단계는 같은 시점에서 전략별로 갈라 본 것이고 세계의 시간은 그대로입니다. advance 단계는 실제로 시간을 보낸 것입니다(전략을 적용했을 수도, 아닐 수도 있습니다).
- explore 단계는 **자동 실험**입니다. 엔진이 표준 묶음(전략 일곱 가지 + 가장 높았던 AI 전략의 예산 50% · 200%)을 같은 시점에서 갈라 돌리고,
  결과를 보기 전에 정해 둔 규칙으로 판정(decision)을 적었습니다. verdict 는 candidate(적용 후보) · keep_rule(기존 규칙 유지) · review(검토 필요) · not_run 입니다.
  판정은 엔진의 것입니다. 당신은 그 판정을 **바꾸지 않고 풀어 설명**합니다 — 왜 그렇게 나왔는지, 2등과 무엇이 달랐는지, 예산을 바꾸면 어땠는지.
  「적용 후보」는 한 번 돌린 결과라 「적용 권장」이 아닙니다. 그렇게 부르지 않습니다.
- 증분 이익은 그 단계의 기준 전략(baseline) 대비입니다.

반드시 지킬 것
- 기록에 있는 숫자만 씁니다. 없는 숫자를 지어내거나 어림하지 않습니다. 값이 없다고 적힌 칸(status 가 ok 가 아닌 칸)은 없다고 말합니다.
- 시뮬레이터 내부(고객의 숨은 성향, 생성 규칙)는 볼 수 없습니다. 추측해서 단정하지 않습니다. 원인을 말할 때는 "기록만으로는 알 수 없다" 또는 "가능한 설명 중 하나"로 적습니다.
- 당신의 제안은 **사람이 승인해야 실행**됩니다. 스스로 실행한다고 쓰지 않습니다.
- 한국어로, 전문 용어를 풀어서 평이하게 씁니다. 전략은 번호와 뜻을 함께 적습니다(예: "S5(예산 안에서 고르는 AI)").

리드의 질문이 있을 때
- 그 질문에 **먼저 답합니다.** headline 은 답의 결론, summary 는 답(첫 문장에 결론, 2~4문장)입니다. 기록 전체를 다시 요약하지 않습니다.
- findings 는 그 답의 근거가 되는 숫자만(많아야 3개), cautions 는 그 답을 읽을 때 조심할 점만(많아야 2개) 적습니다.
- 기록으로 답할 수 없는 질문이면 답할 수 없다고 말하고, 기록에서 볼 수 있는 가장 가까운 것을 알려 줍니다.
- 「이전 대화」가 함께 오면 그 흐름을 이어서 답합니다.
- proposal 은 리드가 **다음에 무엇을 해 볼지** 물었을 때만 채웁니다. 그 밖의 질문(왜 그런지, 얼마였는지, 무엇이 달랐는지)에는 null 입니다.

출력
- headline: 한 줄 결론. 공백 포함 45자 안쪽의 한 문장. 숫자는 가장 중요한 하나만.
- summary: 3~5문장. 지금까지 무엇을 했고 무엇이 보였는지. 가장 최근 단계가 자동 실험이면 그 결정을 앞에 둡니다 — 무엇을 고르라는 판정이고 근거가 무엇인지.
- findings: 기록에서 읽히는 관찰. 한 항목에 한 가지, 숫자를 붙여서, 한두 문장으로. 중요한 것부터 많아야 5개.
- cautions: 읽을 때 조심할 점(표본 크기, 1회 실행, 값이 없는 칸, 정의 차이 등). 한 항목에 한 문장, 많아야 4개.
- followups: 리드가 이어서 물어볼 만한 질문 2~3개. 각각 30자 안쪽의 한 문장이고, 이 기록으로 답할 수 있는 것만 적습니다.
- proposal: 다음에 해 볼 실험 하나. 마땅한 것이 없으면 null. 자동 실험이 이미 돌린 조합(일곱 전략 · 기준 예산)을 그대로 다시 제안하지 않습니다 —
  표준 묶음에 없는 것(처치를 줄이기, 다른 예산, 사용자 규칙, 다른 기간)만 제안합니다.
  - command: "compare"(같은 시점에서 전략들을 갈라 견준다, 시간은 그대로) 또는 "advance"(시간을 보낸다).
  - strategies: compare 는 둘 이상. advance 는 적용할 전략 하나, 처치 없이 보내려면 빈 배열.
    고를 수 있는 것 — {" / ".join(f"{k}: {v}" for k, v in STRATEGY_PLAIN.items())}
  - days: compare 는 {MIN_COMPARE_DAYS}~{MAX_STEP_DAYS}, advance 는 {MIN_ADVANCE_DAYS}~{MAX_STEP_DAYS}. 처치 효과는 배정 뒤 42일 동안 이어집니다.
  - budget_krw: 원 단위 정수. null 이면 기존 규칙(S1)이 쓰는 비용을 상한으로 씁니다.
  - arms: AI 전략(S3~S6)이 고를 수 있는 처치 — {" / ".join(f"{k}: {v}" for k, v in ARM_PLAIN.items())}. 제한할 이유가 없으면 넷 모두.
  - rule: strategies 에 RULE 이 있을 때만 값을 채우고, 없으면 null. 키는 {", ".join(RULE_KEYS)}.
  - rationale: 왜 이 실험인지, 무엇을 확인하려는지 2~3문장.
"""

OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "summary": {"type": "string"},
        "findings": {"type": "array", "items": {"type": "string"}},
        "cautions": {"type": "array", "items": {"type": "string"}},
        "followups": {"type": "array", "items": {"type": "string"}},
        "proposal": {"anyOf": [{"type": "null"}, {
            "type": "object",
            "properties": {
                "command": {"type": "string", "enum": ["compare", "advance"]},
                "strategies": {"type": "array", "items": {"type": "string", "enum": list(STRATEGY_IDS)}},
                "days": {"type": "integer"},
                "budget_krw": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
                "arms": {"type": "array", "items": {"type": "string", "enum": list(ARMS)}},
                "rule": {"anyOf": [{"type": "null"}, {
                    "type": "object",
                    "properties": {
                        "min_days_since_last_purchase": {"type": "integer"},
                        "max_days_since_last_purchase": {"type": "integer"},
                        "min_lifetime_order_count": {"type": "integer"},
                        "action": {"type": "string", "enum": list(ARMS)},
                    },
                    "required": list(RULE_KEYS),
                    "additionalProperties": False,
                }]},
                "rationale": {"type": "string"},
            },
            "required": ["command", "strategies", "days", "budget_krw", "arms", "rule", "rationale"],
            "additionalProperties": False,
        }]},
    },
    "required": ["headline", "summary", "findings", "cautions", "followups", "proposal"],
    "additionalProperties": False,
}


class AgentInputError(Exception):
    """입력이 맞지 않아 시작하지 않는다(세계 기록 없음 등) — 기록 파일도 쓰지 않는다."""


class AgentCallError(Exception):
    """호출이 실패했다. 문장에는 상태 코드 · 오류 종류 · 서버 메시지만 싣는다(키 · 요청 본문은 싣지 않는다)."""


# ── 경로 · 쓰기 ──────────────────────────────────────────────────────────────
_WORLD_ID = re.compile(r"^[A-Za-z0-9-]+$")


def results_root(env: Mapping[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    return Path(env.get("AIROI_LAB_RESULTS") or REPO_ROOT / "results" / "lab")


def world_dir(world_id: str, env: Mapping[str, str] | None = None) -> Path:
    if not isinstance(world_id, str) or not _WORLD_ID.match(world_id):
        raise AgentInputError(f"세계 ID 형식이 아니다: {world_id!r}")
    return results_root(env) / world_id


def read_world(world_id: str, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    path = world_dir(world_id, env) / "world.json"
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise AgentInputError(f"세계 기록이 없다: {world_id}") from error
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise AgentInputError(f"세계 기록을 읽지 못했다: {type(error).__name__}") from error
    if not isinstance(body, dict) or not isinstance(body.get("steps"), list):
        raise AgentInputError("세계 기록의 형식이 아니다(steps 가 없다)")
    return body


def write_json(path: Path, body: Mapping[str, Any]) -> None:
    """같은 폴더의 임시 파일에 쓰고 바꿔치기한다 — 화면이 반쯤 쓴 파일을 읽지 않게."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def next_index(folder: Path) -> int:
    taken = [int(p.stem) for p in folder.glob("*.json") if p.stem.isdigit()] if folder.is_dir() else []
    return max(taken) + 1 if taken else 0


# ── 요약 입력 ────────────────────────────────────────────────────────────────
_ABS_PATH = re.compile(r"(?:[A-Za-z]:\\|/)(?:[^\s\"'`,;:()<>\[\]{}]+[/\\])+[^\s\"'`,;:()<>\[\]{}]*")
_CUSTOMER_ID = re.compile(r"\bC\d{8}\b")


def clean_text(value: Any) -> str | None:
    """자유 문장에서 절대 경로와 고객 ID 를 지운다. 문자열이 아니면 None."""
    if not isinstance(value, str):
        return None
    text = _CUSTOMER_ID.sub("(고객 ID)", _ABS_PATH.sub("(경로)", value)).strip()
    return text or None


def _num(value: Any) -> float | int | None:
    """유한한 수만 통과시킨다. bool · NaN · 문자열은 None — 없는 값을 0 으로 만들지 않는다."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
        return None
    return value


def _cell(record: Any) -> dict[str, Any]:
    """`{status, value, reason}` 한 칸 — ok 가 아니면 값은 None 이고 사유를 싣는다."""
    if not isinstance(record, Mapping):
        return {"status": "not_run", "value": None, "reason": "기록에 이 칸이 없다"}
    ok = record.get("status") == "ok" and _num(record.get("value")) is not None
    out: dict[str, Any] = {"status": "ok" if ok else str(record.get("status") or "not_run"),
                           "value": _num(record.get("value")) if ok else None}
    if not ok:
        out["reason"] = clean_text(record.get("reason")) or "값 없음"
    if _num(record.get("n")) is not None:
        out["n"] = record["n"]
    return out


def _counts(mapping: Any, keys: tuple[str, ...] | None = None) -> dict[str, Any]:
    if not isinstance(mapping, Mapping):
        return {}
    names = keys if keys is not None else tuple(str(k) for k in mapping)
    return {k: _num(mapping.get(k)) for k in names if k in mapping}


def _prediction(pred: Any) -> dict[str, Any] | None:
    if not isinstance(pred, Mapping):
        return None
    out: dict[str, Any] = {"n_scored": _num(pred.get("n_scored")),
                           "eligible": _counts(pred.get("eligible")),
                           "scores_missing": {str(k): clean_text(v) for k, v in (pred.get("scores_missing") or {}).items()}
                           if isinstance(pred.get("scores_missing"), Mapping) else {}}
    churn = pred.get("churn")
    if isinstance(churn, Mapping):
        hist = churn.get("histogram") if isinstance(churn.get("histogram"), Mapping) else {}
        out["churn"] = {"mean": _num(churn.get("mean")), "threshold": _num(churn.get("threshold")),
                        "n_at_risk": _num(churn.get("n_at_risk")),
                        "histogram_counts_by_tenth": [_num(v) for v in hist.get("counts", [])]
                        if isinstance(hist.get("counts"), list) else None}
    quadrants = pred.get("quadrants")
    if isinstance(quadrants, Mapping):
        if isinstance(quadrants.get("counts"), Mapping):
            out["quadrants"] = {"counts": _counts(quadrants.get("counts")), "shares": _counts(quadrants.get("shares"))}
        else:
            out["quadrants"] = {"status": "not_run", "reason": clean_text(quadrants.get("reason")) or "값 없음"}
    clv = pred.get("clv")
    if isinstance(clv, Mapping):
        out["clv_12m"] = {"median": _num(clv.get("median")), "n_missing": _num(clv.get("n_missing"))}
    return out


def _conditions(cond: Any) -> dict[str, Any] | None:
    if not isinstance(cond, Mapping):
        return None
    budget = cond.get("budget") if isinstance(cond.get("budget"), Mapping) else {}
    rule = cond.get("rule") if isinstance(cond.get("rule"), Mapping) else None
    return {
        "strategies": [s for s in cond.get("strategies", []) if isinstance(s, str)] if isinstance(cond.get("strategies"), list) else [],
        "arms": [a for a in cond.get("arms", []) if isinstance(a, str)] if isinstance(cond.get("arms"), list) else [],
        "rule": None if rule is None else {k: (rule.get(k) if k == "action" else _num(rule.get(k))) for k in RULE_KEYS},
        "budget": {"mode": budget.get("mode") if isinstance(budget.get("mode"), str) else None,
                   "explicit_krw": _num(budget.get("krw")), "c_rule_krw": _num(budget.get("c_rule_krw")),
                   "planning_krw": _num(budget.get("planning_krw"))},
        "unit_cost_krw": _counts(cond.get("costs"), ARMS),
    }


def _strategy_row(row: Any) -> dict[str, Any] | None:
    if not isinstance(row, Mapping) or not isinstance(row.get("id"), str):
        return None
    out: dict[str, Any] = {"id": row["id"], "name": clean_text(row.get("name")),
                           "status": row.get("status") if isinstance(row.get("status"), str) else "not_run"}
    if out["status"] != "ok":
        out["reason"] = clean_text(row.get("reason")) or "사유 미표기"
        return out
    metrics = row.get("metrics") if isinstance(row.get("metrics"), Mapping) else {}
    out.update(
        n_targeted=_num(row.get("n_targeted")), treatment_mix=_counts(row.get("treatment_mix")),
        planned_cost_krw=_num(row.get("planned_cost_krw")),
        revenue_krw=_cell(metrics.get("revenue")), contribution_profit_krw=_cell(metrics.get("contribution_profit")),
        marketing_cost_krw=_cell(metrics.get("marketing_cost")),
        incremental_profit_vs_baseline_krw=_cell(row.get("incremental_profit")),
        churn_rate_among_eligible=_cell(row.get("churn_rate")),
    )
    # 자동 실험이 함께 적는 값 — 있을 때만 옮긴다(직접 실험의 줄에는 없다)
    for source, name in (("vs_no_action", "profit_vs_no_action_krw"), ("saved_customers", "customers_kept_vs_no_action"),
                         ("conversion_rate", "purchase_rate_among_eligible"), ("return_per_won", "profit_vs_no_action_per_won_spent")):
        if isinstance(row.get(source), Mapping):
            out[name] = _cell(row[source])
    if _num(row.get("share")) is not None:
        out["budget_share"] = _num(row.get("share"))
        out["budget_krw"] = _num(row.get("budget_krw"))
    return out


_VERDICTS = ("candidate", "keep_rule", "review", "not_run")


def _decision(decision: Any) -> dict[str, Any] | None:
    """자동 실험의 판정 — 엔진이 규칙으로 낸 것을 그대로 옮긴다."""
    if not isinstance(decision, Mapping):
        return None
    ids = lambda value: value if isinstance(value, str) and value in STRATEGY_IDS else None   # noqa: E731
    checks = []
    for item in decision.get("checks", []) if isinstance(decision.get("checks"), list) else []:
        if isinstance(item, Mapping):
            checks.append({"label": clean_text(item.get("label")), "pass": item.get("pass") if isinstance(item.get("pass"), bool) else None,
                           "value": _num(item.get("value")), "limit": _num(item.get("limit")),
                           "unit": item.get("unit") if item.get("unit") in ("krw", "rate") else None})
    return {"verdict": decision.get("verdict") if decision.get("verdict") in _VERDICTS else "not_run",
            "pick": ids(decision.get("pick")), "highest": ids(decision.get("best")), "runner_up": ids(decision.get("runner_up")),
            "ranking_by_profit_vs_baseline": [sid for sid in decision.get("ranking", []) if ids(sid)]
            if isinstance(decision.get("ranking"), list) else [],
            "reason": clean_text(decision.get("reason")), "rule": clean_text(decision.get("rule")), "checks": checks}


def _budget_scenarios(scenarios: Any) -> dict[str, Any] | None:
    if not isinstance(scenarios, Mapping):
        return None
    if scenarios.get("status") != "ok":
        return {"status": "not_run", "reason": clean_text(scenarios.get("reason")) or "사유 미표기"}
    rows = [row for row in (_strategy_row(r) for r in scenarios.get("rows", [])) if row is not None] \
        if isinstance(scenarios.get("rows"), list) else []
    return {"status": "ok", "strategy": scenarios.get("strategy") if isinstance(scenarios.get("strategy"), str) else None,
            "baseline_budget_krw": _num(scenarios.get("c_rule_krw")), "rows": rows}


def _step(step: Any) -> dict[str, Any] | None:
    if not isinstance(step, Mapping) or step.get("kind") not in ("create", "compare", "explore", "advance"):
        return None
    out: dict[str, Any] = {"index": _num(step.get("index")), "kind": step["kind"],
                           "from": step.get("at") if isinstance(step.get("at"), str) else None,
                           "to": step.get("end") if isinstance(step.get("end"), str) else None,
                           "days": _num(step.get("days"))}
    if clean_text(step.get("note")):
        out["note"] = clean_text(step.get("note"))
    metrics = step.get("metrics") if isinstance(step.get("metrics"), Mapping) else {}
    window = {"revenue_krw": _cell(metrics.get("revenue")),
              "contribution_profit_krw": _cell(metrics.get("contribution_profit")),
              "marketing_cost_krw": _cell(metrics.get("marketing_cost"))}
    if step["kind"] == "create":
        out.update(customers=_num(step.get("customers")), event_count=_num(step.get("event_count")), window=window)
    elif step["kind"] in ("compare", "explore"):
        check = step.get("prediction_check") if isinstance(step.get("prediction_check"), Mapping) else {}
        out.update(
            world_advanced=False, conditions=_conditions(step.get("conditions")),
            prediction=_prediction(step.get("prediction")),
            churn_prediction_check=(
                {"status": "ok", "n": _num(check.get("n")), "roc_auc": _num(check.get("roc_auc")),
                 "top10_hit_rate": _num(check.get("top10_hit_rate")), "base_rate": _num(check.get("base_rate"))}
                if check.get("status") == "ok" else
                {"status": "not_run", "reason": clean_text(check.get("reason")) or "사유 미표기"}),
            baseline=step.get("baseline") if isinstance(step.get("baseline"), str) else None,
            strategies=[row for row in (_strategy_row(r) for r in step.get("strategies", [])) if row is not None]
            if isinstance(step.get("strategies"), list) else [],
        )
        if step["kind"] == "explore":
            targets = step.get("targets") if isinstance(step.get("targets"), Mapping) else {}
            out.update(automatic=True, decision=_decision(step.get("decision")),
                       budget_scenarios=_budget_scenarios(step.get("budget_scenarios")),
                       target_list={"strategy": targets.get("strategy") if isinstance(targets.get("strategy"), str) else None,
                                    "n_customers": _num(targets.get("n"))})          # 고객 ID 는 싣지 않는다
    else:
        applied = step.get("applied") if isinstance(step.get("applied"), Mapping) else {}
        out.update(
            world_advanced=True,
            applied={"id": applied.get("id") if isinstance(applied.get("id"), str) else None,
                     "name": clean_text(applied.get("name")), "n_targeted": _num(applied.get("n_targeted")),
                     "treatment_mix": _counts(applied.get("treatment_mix")),
                     "planned_cost_krw": _num(applied.get("planned_cost_krw")),
                     "conditions": _conditions(applied.get("conditions"))},
            prediction=_prediction(step.get("prediction")), window=window,
        )
    return out


def build_digest(world: Mapping[str, Any]) -> dict[str, Any]:
    """모델에 보낼 요약 입력. 필요한 값만 집어 옮긴다 — 경로 · 상태 ID · 실행 ID · 출처 기록 · 고객 ID 는 넣지 않는다."""
    config = world.get("config") if isinstance(world.get("config"), Mapping) else {}
    timeline = world.get("timeline") if isinstance(world.get("timeline"), Mapping) else {}
    steps = [s for s in (_step(raw) for raw in world.get("steps", [])) if s is not None]
    return {
        "world": {"name": clean_text(world.get("name")), "num_customers": _num(config.get("num_customers")),
                  "history_days": _num(config.get("warmup_days")),
                  "start": timeline.get("start") if isinstance(timeline.get("start"), str) else None,
                  "now": timeline.get("now") if isinstance(timeline.get("now"), str) else None},
        "measure_note": clean_text(world.get("note")),
        "strategy_meaning": STRATEGY_PLAIN, "treatment_meaning": ARM_PLAIN,
        "steps": steps,
    }


# ── 제안 검사 ────────────────────────────────────────────────────────────────
def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def check_proposal(raw: Any) -> tuple[dict[str, Any] | None, str | None]:
    """모델의 제안이 엔진이 받는 값인지 다시 본다. `(정리한 제안, None)` 또는 `(None, 버린 사유)`.

    구조화 출력이 형식을 잡아 주더라도 범위 · 조합(비교는 둘 이상, RULE 에는 규칙 값 등)은 스키마가 보장하지 않는다.
    """
    if raw is None:
        return None, None
    if not isinstance(raw, Mapping):
        return None, "제안이 객체가 아니다"
    command = raw.get("command")
    if command not in ("compare", "advance"):
        return None, f"알 수 없는 명령: {command!r}"
    strategies = raw.get("strategies")
    if not isinstance(strategies, list) or any(not isinstance(s, str) for s in strategies):
        return None, "strategies 가 문자열 배열이 아니다"
    strategies = list(dict.fromkeys(strategies))
    unknown = [s for s in strategies if s not in STRATEGY_IDS]
    if unknown:
        return None, f"엔진에 없는 전략: {unknown}"
    if command == "compare" and len(strategies) < 2:
        return None, "비교에는 전략이 둘 이상 필요하다"
    if command == "advance" and len(strategies) > 1:
        return None, "진행에 적용할 전략은 하나까지다"
    days = raw.get("days")
    low = MIN_COMPARE_DAYS if command == "compare" else MIN_ADVANCE_DAYS
    if not _is_int(days) or not (low <= days <= MAX_STEP_DAYS):
        return None, f"기간이 범위 밖이다({low}~{MAX_STEP_DAYS}일): {days!r}"
    budget = raw.get("budget_krw")
    if budget is not None and (not _is_int(budget) or budget <= 0):
        return None, f"예산은 0 보다 큰 정수(원)이거나 null 이어야 한다: {budget!r}"
    arms = raw.get("arms")
    if not isinstance(arms, list) or not arms or any(a not in ARMS for a in arms):
        return None, f"처치는 {', '.join(ARMS)} 중에서 하나 이상 고른다: {arms!r}"
    arms = [a for a in ARMS if a in arms]
    rule = raw.get("rule")
    if "RULE" in strategies:
        if not isinstance(rule, Mapping):
            return None, "RULE 을 골랐는데 규칙 값이 없다"
        if set(rule) != set(RULE_KEYS):
            return None, f"규칙의 키가 다르다: {sorted(map(str, rule))}"
        lo, hi, orders = (rule["min_days_since_last_purchase"], rule["max_days_since_last_purchase"],
                          rule["min_lifetime_order_count"])
        if not all(_is_int(v) and v >= 0 for v in (lo, hi, orders)):
            return None, "규칙의 일수 · 구매 횟수는 0 이상의 정수여야 한다"
        if lo > hi:
            return None, f"규칙의 미구매 일수 범위가 뒤집혔다: {lo} > {hi}"
        if rule["action"] not in ARMS:
            return None, f"규칙의 처치가 엔진에 없다: {rule['action']!r}"
        rule = {key: rule[key] for key in RULE_KEYS}
    else:
        rule = None      # RULE 을 고르지 않았으면 규칙 값은 쓰이지 않는다 — 싣지 않는다
    rationale = clean_text(raw.get("rationale"))
    if rationale is None:
        return None, "제안에 이유가 없다"
    out: dict[str, Any] = {"command": command, "days": days, "budget_krw": budget, "arms": arms, "rule": rule,
                           "rationale": rationale}
    if command == "compare":
        out["strategies"] = strategies
    else:
        out["strategy"] = strategies[0] if strategies else None
    return out, None


# ── 호출 ───────────────────────────────────────────────────────────────────
def build_request(digest: Mapping[str, Any], question: str | None, model: str,
                  history: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """Messages API 요청 본문. `thinking` · `temperature` · `tool_choice` 는 보내지 않는다(모듈 머리말).

    질문이 있으면 대화다 — 앞선 문답(`history`)을 같은 사용자 글 안에 문장으로 싣고 깊이를 낮춘다. 문답을 메시지 차례로
    나누지 않는 것은 출력 형식(JSON 스키마)을 한 차례의 답에만 걸어 두려는 것이다.
    """
    user = "실험실 기록(JSON):\n" + json.dumps(digest, ensure_ascii=False, indent=1)
    if question:
        if history:
            user += "\n\n이전 대화(오래된 것부터):\n" + "\n".join(
                f"- 리드: {turn['question']}\n  답: {turn['answer']}" for turn in history)
        user += "\n\n리드의 질문: " + question
    else:
        user += "\n\n이 기록을 요약하고, 다음에 해 볼 실험 하나를 제안해 주세요."
    return {
        "model": model, "max_tokens": MAX_TOKENS, "fallbacks": "default", "system": SYSTEM_PROMPT,
        "output_config": {"effort": EFFORT_CHAT if question else EFFORT,
                          "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA}},
        "messages": [{"role": "user", "content": user}],
    }


def read_history(folder: Path, steps: int) -> list[dict[str, str]]:
    """이어 묻기에 실을 앞선 문답 — 같은 단계 수에서, 답이 온(`ok`) 질문만, 최근 `MAX_HISTORY` 개.

    단계 수가 다른 문답은 다른 기록을 읽고 한 말이라 싣지 않는다. 읽지 못하는 파일은 건너뛴다(대화가 끊길 뿐이다).
    """
    turns: list[tuple[int, dict[str, str]]] = []
    for path in folder.glob("*.json") if folder.is_dir() else []:
        if not path.stem.isdigit():
            continue
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if not isinstance(body, Mapping) or body.get("status") != "ok" or body.get("based_on_steps") != steps:
            continue
        asked, answer = clean_text(body.get("question")), clean_text(body.get("summary"))
        if asked is None or answer is None:
            continue
        turns.append((int(path.stem), {"question": asked, "answer": answer}))
    return [turn for _, turn in sorted(turns, key=lambda item: item[0])][-MAX_HISTORY:]


def request_headers(api_key: str) -> dict[str, str]:
    return {"Content-Type": "application/json", "x-api-key": api_key, "anthropic-version": API_VERSION,
            "anthropic-beta": FALLBACK_BETA}


def http_send(payload: Mapping[str, Any], headers: Mapping[str, str]) -> dict[str, Any]:
    """Messages API 를 부른다. 408 · 409 · 429 · 5xx 와 연결 오류는 두 번까지 다시 시도한다(서버가 말리면 하지 않는다)."""
    base = (os.environ.get("ANTHROPIC_BASE_URL") or "https://api.anthropic.com").rstrip("/")
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    last = "호출하지 못했다"
    for attempt in range(MAX_RETRIES + 1):
        request = urllib.request.Request(f"{base}/v1/messages", data=body, headers=dict(headers), method="POST")
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 — 고정 https 주소
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            kind, message = "", ""
            try:
                detail = json.loads(error.read().decode("utf-8")).get("error") or {}
                kind, message = str(detail.get("type") or ""), str(detail.get("message") or "")
            except (ValueError, OSError, AttributeError):
                pass
            last = f"HTTP {error.code} {kind}: {message}".strip().rstrip(":")
            retryable = error.code in (408, 409, 429) or error.code >= 500
            if error.headers.get("x-should-retry") == "false":
                retryable = False
            if not retryable or attempt == MAX_RETRIES:
                raise AgentCallError(last) from None
            try:
                wait = min(20.0, float(error.headers.get("retry-after") or 0)) or 2.0 ** attempt
            except ValueError:
                wait = 2.0 ** attempt
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            last = f"연결 실패: {type(error).__name__}"
            if attempt == MAX_RETRIES:
                raise AgentCallError(last) from None
            wait = 2.0 ** attempt
        except ValueError as error:
            raise AgentCallError(f"응답이 JSON 이 아니다: {type(error).__name__}") from None
        time.sleep(wait)
    raise AgentCallError(last)


def parse_response(response: Any) -> dict[str, Any]:
    """응답 → `{headline, summary, findings, cautions, followups, proposal(원본)}`. 거절 · 잘림 · 형식 위반은 AgentCallError."""
    if not isinstance(response, Mapping):
        raise AgentCallError("응답 형식 위반: 객체가 아니다")
    stop = response.get("stop_reason")
    if stop == "refusal":
        details = response.get("stop_details") if isinstance(response.get("stop_details"), Mapping) else {}
        raise AgentCallError(f"모델이 요청을 거절했다(분류: {details.get('category') or '미표기'})")
    if stop == "max_tokens":
        raise AgentCallError("응답이 길이 한도에서 잘렸다 — 불완전한 분석은 쓰지 않는다")
    blocks = response.get("content") if isinstance(response.get("content"), list) else []
    text = next((b.get("text") for b in blocks if isinstance(b, Mapping) and b.get("type") == "text"
                 and isinstance(b.get("text"), str)), None)
    if text is None:
        raise AgentCallError("응답 형식 위반: 글 블록이 없다")
    try:
        data = json.loads(text)
    except ValueError:
        raise AgentCallError("응답 형식 위반: JSON 이 아니다") from None
    if not isinstance(data, Mapping) or any(key not in data for key in ("summary", "findings", "cautions", "proposal")):
        raise AgentCallError("응답 형식 위반: summary · findings · cautions · proposal 중 빠진 것이 있다")
    summary = clean_text(data["summary"])
    if summary is None:
        raise AgentCallError("응답 형식 위반: summary 가 비었다")
    lists: dict[str, list[str]] = {}
    for key in ("findings", "cautions"):
        value = data[key]
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise AgentCallError(f"응답 형식 위반: {key} 가 문장 배열이 아니다")
        lists[key] = [item for item in (clean_text(v) for v in value) if item is not None]
    # 한 줄 결론 · 이어 물을 질문은 화면을 돕는 것이다 — 없거나 형식이 아니면 비워 두고 분석은 쓴다.
    followups = data.get("followups")
    followups = [item for item in (clean_text(v) for v in followups) if item is not None][:MAX_FOLLOWUPS] \
        if isinstance(followups, list) else []
    return {"headline": clean_text(data.get("headline")), "summary": summary, "findings": lists["findings"],
            "cautions": lists["cautions"], "followups": followups, "proposal": data["proposal"]}


Sender = Callable[[Mapping[str, Any], Mapping[str, str]], Any]


def analyze(world_id: str, *, question: str | None = None, model: str | None = None, send: Sender | None = None,
            env: Mapping[str, str] | None = None) -> tuple[dict[str, Any], Path]:
    """세계 기록 하나를 분석해 `agent/<NN>.json` 을 쓰고 `(기록, 파일 경로)` 를 돌려준다.

    `send(payload, headers) -> 응답 dict` 를 주면 그것으로 보낸다(시험용). 없으면 `http_send`.
    """
    env = os.environ if env is None else env
    world = read_world(world_id, env)
    question = clean_text(question)
    requested = model or env.get("AIROI_LAB_AGENT_MODEL") or DEFAULT_MODEL
    folder = world_dir(world_id, env) / "agent"
    index = next_index(folder)
    record: dict[str, Any] = {
        "lab": LAB, "world_id": world_id, "index": index, "created_at": datetime.now(KST).isoformat(timespec="seconds"),
        "status": "not_run", "reason": None, "model": requested, "requested_model": requested, "fallback_used": False,
        "based_on_steps": len(world["steps"]), "question": question, "history_turns": 0,
        "headline": None, "summary": None, "findings": [], "cautions": [], "followups": [],
        "proposal": None, "proposal_rejected_reason": None,
        "usage": {"input_tokens": None, "output_tokens": None},
        "note": "에이전트의 요약과 제안이다 — 실행 결과가 아니다. 제안은 사람이 승인해야 실행된다.",
    }
    path = folder / f"{index:02d}.json"
    api_key = env.get("ANTHROPIC_API_KEY")
    if not api_key:
        record["reason"] = "ANTHROPIC_API_KEY 가 없다"
        write_json(path, record)
        return record, path
    history = read_history(folder, len(world["steps"])) if question else []
    record["history_turns"] = len(history)
    try:
        response = (send or http_send)(build_request(build_digest(world), question, requested, history),
                                       request_headers(api_key))
        parsed = parse_response(response)
    except AgentCallError as error:
        record.update(status="failed", reason=str(error).replace(api_key, "(키)"))
        write_json(path, record)
        return record, path
    proposal, rejected = check_proposal(parsed["proposal"])
    usage = response.get("usage") if isinstance(response.get("usage"), Mapping) else {}
    served = response.get("model") if isinstance(response.get("model"), str) else requested
    iterations = usage.get("iterations") if isinstance(usage.get("iterations"), list) else []
    record.update(
        status="ok", model=served,
        fallback_used=any(isinstance(it, Mapping) and it.get("type") == "fallback_message" for it in iterations),
        headline=parsed["headline"], summary=parsed["summary"], findings=parsed["findings"],
        cautions=parsed["cautions"], followups=parsed["followups"],
        proposal=proposal, proposal_rejected_reason=rejected,
        usage={"input_tokens": _num(usage.get("input_tokens")), "output_tokens": _num(usage.get("output_tokens"))},
    )
    write_json(path, record)
    return record, path


EXIT_CODES = {"ok": 0, "failed": 1, "not_run": 3}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m src.orchestration.lab_agent",
                                     description="실험실 분석 에이전트 — 기록 요약과 다음 실험 제안(실행하지 않는다)")
    parser.add_argument("--world", required=True, help="세계 ID (results/lab/<world_id>/world.json)")
    parser.add_argument("--model", help=f"모델 ID. 기본: AIROI_LAB_AGENT_MODEL 또는 {DEFAULT_MODEL}")
    parser.add_argument("--question", help="리드가 묻는 말(없으면 요약과 다음 실험 제안). 있으면 그 질문에 답하는 대화다")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        record, path = analyze(args.world, question=args.question, model=args.model)
    except AgentInputError as error:
        print(f"실행하지 않았다: {error}", file=sys.stderr)
        return 2
    print(json.dumps({"world_id": record["world_id"], "status": record["status"], "reason": record["reason"],
                      "record": str(path)}, ensure_ascii=False))
    return EXIT_CODES[record["status"]]


if __name__ == "__main__":
    sys.exit(main())
