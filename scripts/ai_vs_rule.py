"""AI 대 규칙 증분이익의 고객 단위 쌍 부트스트랩 구간 · 탐색 RCT 팔 Balance Check (#220 · DR-226 H3).

판정 규칙은 `docs/decisions/DR-226-gate3-freeze.md` H3 이 결과를 보기 전에 정했다. 이 스크립트는 그 규칙을
그대로 옮긴다. 반복 수 · 난수 seed · 신뢰수준 · 비교 쌍 · SMD 기준은 모듈 상수이고 명령 인자로 바꿀 수 없다 —
결과를 보고 바꾸면 Holdout 으로 고른 것이 된다(HOLD-002).

실행(저장소 루트, 실행과 같은 커밋 · 동결 경로 diff 0 인 깨끗한 worktree — DR-226 H3):
    python scripts/ai_vs_rule.py <결과 폴더> --blind     # 수치 없이 일치 · 통과 여부 + 교환 묶음 내용 지문
    python scripts/ai_vs_rule.py <결과 폴더> --out <json> --bundle-digests <json>

`--bundle-digests` 는 규칙이 아니라 **증거 입력**이다. 결과를 열기 전에 `--blind` 가 낸 교환 묶음 내용 지문을
공개로 고정해 두고(#343), 공식 분석은 실제로 읽은 묶음이 그 지문과 같을 때만 구간을 낸다(#344 2차 리뷰).

읽는 것은 실행이 남긴 것뿐이다. 결과 폴더의 `strategy_comparison.json` · `run_meta.json` · `branch_invariance.json`(B-9),
그 안에 적힌 분기 원본(`raw`) · 본선 t2 원본 · 교환 묶음, 탐색 RCT 배정표 · 분기 배정 파일(S1 · S6) · 실행 명부
`split_roster.csv`, Feature Store `features_t1`. 실행 루프는 바꾸지 않는다. 교환 묶음 · 배정 파일은 이 실행의 데이터 폴더
(본선 t2 원본 `<실행 ID>/raw/main` 의 `<실행 ID>` 폴더) 아래에서 링크 없이 찾는다.

순서 — 앞 단계가 막히면 뒤 단계를 하지 않는다(#344 1 · 2차 리뷰):
    ① 같은 실행인가 — 세 결과 파일의 run_id 가 같아야 한다. 아니거나 보고서가 없으면 입력 오류(2).
    ② B-9(분기 간 대조)가 `same` 이고 그 보고서의 분기별 내용 근거가 같은 실행의 실행 당시 읽기 근거와 같은가
       (`gate2_lock` B-9 와 같은 함수). 아니면 판정 불가(3) — 뒤를 계산하지 않는다. `--bundle-digests` 파일의 내용은
       이 단계 **뒤에** 읽는다 — B-9 가 막히면 그 파일 형식과 관계없이 3 이다(#344 3차 리뷰).
    ③ 교환 묶음 내용 지문(S1 · S5 · S6) — `--out` 이면 고정한 지문과 같아야 한다. 그다음 분기 원본이 B-9 가 대조한
       원본이고 행 내용이 실행 당시 지문과 같은가(`branch_invariance` 함수 그대로, 지문을 낸 그 한 번의 읽기로 고객별
       값을 계산), 읽는 동안 원본이 그대로였는가. 교환 묶음은 지문을 낸 그 바이트를 비공개 임시 사본에 옮겨 그 사본을
       해석한다 — 지문을 낸 바이트 = 해석한 바이트(#344 3차 리뷰). 아니면 불일치(1).
    ④ identity — 고객별 값의 합 − 고정비 = 기록된 분기 기여이익, 쌍의 합 = 기록된 `incremental_profit_vs_S1`. 아니면 1.
    ⑤ Balance Check · AT-STR-01 — **주 비교를 막지 않는 점검.** 입력이 없거나 깨졌거나 같은 실행의 것이라는 근거가
       없으면 그 점검만 `확인 불가`(고정 사유 코드)로 남긴다. Balance 확인 불가 = 미충족(uplift 해석 판정 불가),
       AT-STR-01 확인 불가 = 보조 비교 해석 불가.
    ⑥ 쌍 부트스트랩 구간과 통계적 방향.

고객별 기여이익 — H3 "Σ(고객별 S5 기여이익 − S1 기여이익)":
    기여이익 = 매출 − COGS − 배송보조 − 메시지 − 캠페인 고정비   (`economics.contribution_profit`)
    앞의 넷은 주문 · 발송 단위라 고객으로 나뉜다. 고객별 이벤트에 측정 계층의 조립(`assemble_orders` ·
    `assemble_campaign`)과 계산 함수(`cogs` · `shipping_subsidy` · `message_cost`)를 그대로 부른다 — 정의를
    다시 쓰지 않는다. 캠페인 고정비는 캠페인 수 × 단가라 고객에게 나눌 근거가 없다. 분기 상수로 두고
    합계에서만 뺀다. 그래서 부트스트랩에서도 고정비 차이는 상수다.

종료 코드
    0  분석 완료(⑤ 의 점검이 확인 불가여도 0 — 결과에 그 사실과 사유 코드가 남는다)
    1  불일치 — 교환 묶음 · 분기 원본 내용 지문 또는 identity. 구간 · 판정을 내지 않았다
    2  입력 오류 — 결과 파일 · 키 없음, 값을 읽을 수 없음, run_id 다름, `--bundle-digests` 없음 · 형식 오류
    3  판정 불가 — B-9 가 `same` 이 아니거나 확인되지 않았다(DR-226 H3). 구간 · 판정을 계산하지 않았다
`--blind` 에서는 어떤 오류도 데이터에 달린 문장 없이 고정 문구와 종료 코드만 낸다. 정상 출력도 허용된 값
(상태 낱말 · 정수 · 고정 사유 코드 · 형식이 맞는 실행 ID · 16진 지문)만 싣고, 그 밖의 값은 `확인 불가`로 바꾼다.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import re
import stat
import sys
import tempfile
import time
import warnings
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# ── DR-226 H3 — 결과 전에 고정한 값. 바꾸려면 DR-226 「번복 기록」이 먼저다 ─────────────────────────────

BOOTSTRAP_B = 10_000
BOOTSTRAP_SEED = 20260910
CI_LEVEL = 0.95
#: 한 번에 뽑는 반복 수. 난수 흐름이 이 값에 달려 있으므로 seed 와 함께 고정한다.
BOOTSTRAP_CHUNK = 200
BASELINE = "S1"
PRIMARY = ("S5", BASELINE)
SECONDARY = ("S6", BASELINE)
#: 분석이 읽는 분기 — 원본 · 교환 묶음 내용 지문을 대조하는 대상.
ANALYZED_BRANCHES: tuple[str, ...] = tuple(sorted({*PRIMARY, *SECONDARY}))
SMD_THRESHOLD = 0.1
CONTROL_ARM = "T0"
#: H3 이 정한 탐색 RCT 팔 — 대조군 T0 과 처치 팔 T1~T4. 하나라도 빠지거나 다른 팔이 있으면 판정하지 않는다.
REQUIRED_ARMS: tuple[str, ...] = ("T0", "T1", "T2", "T3", "T4")
#: 팔마다 공변량별로 관측값이 이만큼은 있어야 SMD 를 낸다. 표본분산(ddof=1)은 2명부터 정의된다 — 그보다 적으면
#: 균형을 판정할 수 없으므로 통과로 세지 않고 확인 불가로 둔다(빠진 팔이 "전부 통과"로 읽히지 않게, #344 리뷰).
MIN_ARM_N = 2
#: 탐색 RCT 팔 균형을 보는 관측 공변량 — Feature Store `features_t1`(t1 미만 이벤트) 열 이름.
BALANCE_COVARIATES: tuple[str, ...] = ("frequency_90d", "aov_90d", "recency", "monetary_90d", "tenure_days")
FEATURE_TABLE = "features_t1"
#: identity · 금액 비교 허용 오차(원). 값이 정수 원의 합이라 float64 에서 정확해야 한다.
IDENTITY_TOL = 1e-6

EXIT_OK = 0
EXIT_MISMATCH = 1
EXIT_INPUT = 2
EXIT_B9 = 3

#: 처치를 실제로 받은 사실이 남는 이벤트(이벤트 스키마: `campaign_id` 필수, `treatment_id` 를 싣는다). 배정 파일이
#: 실제로 적용된 배정인지를 원본의 이 이벤트들과 대조한다(#344 2차 리뷰).
EXPOSURE_TYPES = frozenset({"campaign_exposed", "push_sent", "coupon_exposed"})
#: 원본 이벤트의 `treatment_id` 가 문자열이 아니면 이 표식으로 센다 — 어느 배정과도 같지 않다.
NO_TREATMENT_ID = ""

VERDICT_AI = "같은 예산 상한에서 AI 전략의 증분이익이 규칙(S1)보다 크다"
VERDICT_RULE = "같은 예산 상한에서 규칙(S1)의 증분이익이 AI 전략보다 크다"
VERDICT_NONE = "이 실험에서 차이를 확인하지 못했다"
#: 주 비교 판정 문장은 통계적 방향이다 — 프로젝트 성공 여부와 같은 말이 아니다(#344 리뷰, ROI-006).
STATISTICAL_DIRECTION = "통계적 방향"
PROJECT_SUCCESS_NOTE = ("프로젝트 성공 여부는 통계적 방향만으로 정하지 않는다 — ROI-006 점검(roi_case · guardrails) · "
                        "보조 비교 · Balance Check 를 함께 적는다(DR-226 H3)")
SECONDARY_LABEL = "보조 비교 — 판정 문장은 주 비교 하나로만 쓴다. 다중성 보정을 하지 않았다"
AT_STR_01_FAIL = "AT-STR-01 미충족 — 보조 비교 해석 불가"
AT_STR_01_UNAVAILABLE = "AT-STR-01 확인 불가 — 보조 비교 해석 불가"
UNKNOWN = "확인 불가"

OUTCOME_TEXT = {
    "ok": "분석 완료",
    "identity_mismatch": "identity 불일치 — 구간 · 판정을 내지 않았다",
    "content_mismatch": "교환 묶음 또는 분기 원본 내용이 고정 · 실행 당시 지문과 다르다 — 구간 · 판정을 계산하지 않았다",
    "b9_unconfirmed": "판정 불가 — B-9 가 same 이 아니거나 확인되지 않았다. 구간 · 판정을 계산하지 않았다",
}
BLIND_MESSAGES = {
    EXIT_MISMATCH: "ai_vs_rule: 불일치 — blind 모드라 세부를 숨긴다",
    EXIT_INPUT: "ai_vs_rule: 입력 오류 — blind 모드라 세부를 숨긴다",
    EXIT_B9: "ai_vs_rule: 판정 불가(B-9) — blind 모드라 세부를 숨긴다",
}

#: ⑤ 의 점검이 `확인 불가` 일 때 남기는 고정 사유 코드. blind 는 이 목록에 있는 코드만 출력한다.
REASON_CODES = frozenset({
    # 공통
    "timeline_missing", "run_root_unbound",
    # Balance — 탐색 RCT 배정표
    "rct_record_missing", "rct_outside_run", "rct_missing", "rct_unreadable", "rct_duplicate_key", "rct_kind_mismatch",
    "rct_control_flag_mismatch", "rct_assigned_at_mismatch", "rct_malformed", "rct_exposure_mismatch",
    # Balance — 실행 명부(#218 split_roster)의 t1 배정과 대조(#344 3차 리뷰)
    "roster_record_missing", "roster_missing", "roster_sha_mismatch", "roster_unreadable", "roster_t1_missing",
    "roster_duplicate_customer", "rct_roster_mismatch",
    # Balance — Feature Store
    "features_record_missing", "features_manifest_missing", "features_manifest_unreadable",
    "features_manifest_duplicate_key", "features_path_mismatch", "features_missing", "features_sha_mismatch",
    "features_unreadable", "features_customer_column_missing", "features_duplicate_customer",
    "features_covariate_missing",
    # Balance — 판정
    "arm_set_mismatch", "arm_too_small", "balance_input_error",
    # AT-STR-01 — 분기 배정 파일 · 실행 기록
    "assignment_record_missing", "assignment_outside_run", "assignment_missing", "assignment_unreadable",
    "assignment_duplicate_key", "assignment_kind_mismatch", "assignment_strategy_mismatch",
    "assignment_control_flag_mismatch", "assignment_assigned_at_mismatch", "assignment_malformed",
    "assignment_exposure_mismatch", "s6_record_missing", "s6_record_malformed", "s6_record_unreadable",
    # AT-STR-01 — 근거가 없어 판정할 수 없음(미충족과 구분, #344 3차 리뷰)
    "s6_evidence_missing", "s6_rule_undetermined", "at_str_01_input_error",
})

#: 실행 명부(#218) — 결과 폴더 사본의 이름(`run_sprint.ROSTER_FILE`).
ROSTER_FILE = "split_roster.csv"


#: 고객별 기여이익 구성요소를 낳는 이벤트. 나머지 경제 이벤트(캠페인 ID 만 가진 것)는 캠페인 수,
#: 곧 분기 상수인 고정비에만 들어간다.
CUSTOMER_EVENT_TYPES = frozenset({"purchase", "coupon_use", "push_sent"})

RUN_ID_PATTERN = re.compile(r"^SP-[0-9A-Za-z_-]+$")
HEX_DIGEST = re.compile(r"^[0-9a-f]{64}$")


class InputError(Exception):
    """판정하지 않았다 — 입력이 이 분석의 전제와 맞지 않는다(종료 코드 2)."""


class DuplicateKeyError(InputError):
    """JSON 객체의 키가 겹친다."""


class Unavailable(InputError):
    """⑤ 의 점검을 할 수 없다 — 고정 사유 코드 `code` 로 `확인 불가` 를 남긴다(주 비교는 막지 않는다)."""

    def __init__(self, code: str, detail: str = "") -> None:
        if code not in REASON_CODES:
            raise ValueError(f"정해지지 않은 사유 코드 {code!r}")
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


# ── 읽기 ──────────────────────────────────────────────────────────────────────────────────────────


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """JSON 객체의 키가 겹치면 거부한다 — 기본 해석은 뒤의 값으로 조용히 덮는다(배정표의 고객 ID 중복을 놓친다)."""
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise DuplicateKeyError(f"JSON 키가 겹친다 — {key!r}")
        out[key] = value
    return out


def _read_json(path: Path) -> dict[str, Any]:
    path = Path(path)
    if not path.is_file():
        raise InputError(f"파일이 없다 — {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_no_duplicate_keys)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise InputError(f"JSON 을 읽을 수 없다 — {path}: {error}") from error
    if not isinstance(data, dict):
        raise InputError(f"JSON 최상위가 객체가 아니다 — {path}")
    return data


def _read_coded(path: Any, prefix: str) -> dict[str, Any]:
    """⑤ 의 입력 JSON — 없으면 `{prefix}_missing`, 겹친 키면 `{prefix}_duplicate_key`, 그 밖은 `{prefix}_unreadable`."""
    target = Path(str(path))
    if not target.is_file():
        raise Unavailable(f"{prefix}_missing", str(target))
    try:
        return _read_json(target)
    except DuplicateKeyError as error:
        raise Unavailable(f"{prefix}_duplicate_key", str(error)) from error
    except InputError as error:
        raise Unavailable(f"{prefix}_unreadable", str(error)) from error


def _optional_number(value: Any, what: str) -> float | None:
    return None if value is None else _number(value, what)


def _number(value: Any, what: str) -> float:
    """기록된 금액을 숫자로. 없거나 · 숫자가 아니거나 · 유한하지 않으면 입력 오류다(원 값은 `--out` 진단에만 남는다)."""
    if value is None or isinstance(value, bool):
        raise InputError(f"{what} 값이 없거나 숫자가 아니다 — {value!r}")
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise InputError(f"{what} 값을 숫자로 읽을 수 없다 — {value!r}") from error
    if not math.isfinite(number):
        raise InputError(f"{what} 값이 유한하지 않다 — {value!r}")
    return number


def _instant(value: Any) -> datetime | None:
    """오프셋이 있는 시각으로. 아니면 `None`."""
    from src.measurement.timeparse import parse_datetime

    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, str):
        try:
            moment = parse_datetime(value)
        except ValueError:
            return None
    else:
        return None
    return moment if moment.tzinfo is not None else None


def _timeline(run_meta: Mapping[str, Any]) -> tuple[datetime, datetime]:
    timeline = run_meta.get("timeline") if isinstance(run_meta.get("timeline"), Mapping) else {}
    t1, t2 = _instant(timeline.get("t1")), _instant(timeline.get("t2"))
    if t1 is None or t2 is None or not t1 < t2:
        raise Unavailable("timeline_missing", "run_meta.timeline 의 t1 · t2 를 읽을 수 없다")
    return t1, t2


def run_data_root(run_meta: Mapping[str, Any], run_id: str) -> tuple[Path | None, str | None]:
    """이 실행의 데이터 폴더 — ③ 이 내용 지문으로 검증하며 읽는 본선 t2 원본 `<폴더>/raw/main` 의 `<폴더>`(이름 = 실행 ID).

    생산자(`run_sprint`)는 이 폴더 아래 `branches/<분기>/` 에 분기 원본 · 교환 묶음을, `assignments/` 에 배정 파일을 쓴다.
    #344 3차 리뷰 — 경로 성분에 실행 ID 만 있으면 다른 상위 폴더(`/다른곳/<실행 ID>/…`)도 같은 실행으로 받았다.
    """
    evidence = run_meta.get("event_read_evidence") if isinstance(run_meta.get("event_read_evidence"), Mapping) else {}
    t2 = evidence.get("t2") if isinstance(evidence.get("t2"), Mapping) else {}
    root = t2.get("root")
    if not isinstance(root, str) or not Path(root).is_absolute():
        return None, "본선 t2 원본 경로(run_meta.event_read_evidence.t2.root)가 없다 — 이 실행의 데이터 폴더를 알 수 없다"
    main = Path(root)
    if main.parts[-2:] != ("raw", "main") or main.parent.parent.name != run_id:
        return None, "본선 t2 원본이 `<실행 ID>/raw/main` 자리가 아니다 — 이 실행의 데이터 폴더를 알 수 없다"
    return main.parent.parent, None


def _run_root(run_meta: Mapping[str, Any], run_id: str) -> Path:
    """⑤ 의 점검용 — 데이터 폴더를 알 수 없으면 그 점검만 확인 불가."""
    root, why = run_data_root(run_meta, run_id)
    if root is None:
        raise Unavailable("run_root_unbound", why or "")
    return root


def _inside(path: Any, data_root: Path, area: str) -> bool:
    """이 실행의 데이터 폴더 `data_root` 의 `area`(`branches` · `assignments`) 아래인가 — 기록된 경로 그대로(링크를 풀지
    않고) 보고, **데이터 폴더 자신부터** `area` 를 거쳐 그 경로까지 어느 성분도 링크가 아니어야 한다.

    - 링크를 먼저 풀면(`resolve`) 묶음 루트가 링크여도 통과했다(#344 3차 리뷰).
    - 검사를 `area` 에서 시작하면 데이터 폴더(`<실행 ID>`) 자체를 다른 곳으로 옮기고 그 자리에 링크를 걸어도 통과했다(#344 4차
      리뷰). 데이터 폴더보다 위(예: macOS 의 `/var` → `/private/var`)는 DR-226 H3 경로 계약 밖이다.
    """
    target = Path(str(path))
    if not target.is_absolute():
        return False
    try:
        relative = target.relative_to(data_root / area)
    except ValueError:
        return False
    if ".." in relative.parts:
        return False
    current = Path(data_root)
    if current.is_symlink():
        return False
    for part in (area, *relative.parts):
        current = current / part
        if current.is_symlink():
            return False
    return True


# ── 고객별 기여이익 ─────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class BranchProfit:
    per_customer: Mapping[str, float]
    """고객별 매출 − COGS − 배송보조 − 메시지 비용. 경제 이벤트가 없는 고객은 빠진다(값 0)."""
    fixed_cost: float
    """캠페인 고정비 — 분기 상수."""
    total: float
    """측정 계층 `contribution_profit` 을 분기 전체에 한 번 부른 값."""
    customers: frozenset[str]
    """교환 묶음 고객 명부 — 부트스트랩의 모집단."""


def _ok(metric: Any, what: str) -> float:
    from src.measurement.schema import MetricStatus

    if metric.status is not MetricStatus.OK:
        raise InputError(f"{what} 이 ok 가 아니다 — {metric.reason_code}: {metric.reason_detail}")
    return float(metric.value)


def customer_profit(events: Sequence[Mapping[str, object]], bundle: Any, config: Any,
                    customers: Iterable[str]) -> BranchProfit:
    """분기 창 이벤트를 고객으로 나눠 측정 계층 함수로 고객별 기여이익(고정비 제외)을 낸다."""
    from src.measurement import economics as ec
    from src.measurement import publish as mp

    simulator = mp.partition_by_source(events).simulator
    by_customer: dict[str, list[Mapping[str, object]]] = defaultdict(list)
    for event in simulator:
        if event.get("event_type") not in CUSTOMER_EVENT_TYPES:
            continue
        customer = event.get("customer_id")
        if not isinstance(customer, str):
            raise InputError(f"{event.get('event_type')} 이벤트에 customer_id 가 없다 — 고객으로 나눌 수 없다")
        by_customer[customer].append(event)

    roster = frozenset(customers)
    outside = sorted(set(by_customer) - roster)
    if outside:
        raise InputError(f"명부 밖 고객 {len(outside)}명의 이벤트 — 예: {outside[:3]}")

    per_customer: dict[str, float] = {}
    for customer, own in by_customer.items():
        orders = mp.assemble_orders(own, bundle)
        campaign = mp.assemble_campaign(own, bundle)
        value = -_ok(ec.message_cost(campaign, config=config), f"{customer} 메시지 비용")
        if orders:
            value += sum(order.order_amount for order in orders)
            value -= sum(_ok(ec.cogs(order), f"{customer} 주문 {order.order_id} COGS") for order in orders)
            value -= _ok(ec.shipping_subsidy(orders, config=config), f"{customer} 배송보조")
        per_customer[customer] = value

    orders_all = mp.assemble_orders(simulator, bundle)
    campaign_all = mp.assemble_campaign(simulator, bundle)
    return BranchProfit(
        per_customer=per_customer,
        fixed_cost=_ok(ec.campaign_fixed_cost(campaign_all, config=config), "캠페인 고정비"),
        total=_ok(ec.contribution_profit(orders_all, campaign_all, config=config), "분기 기여이익"),
        customers=roster,
    )


def is_economic(event: Mapping[str, Any]) -> bool:
    """실행의 `run_sprint.economic_events` 와 같은 거르기 — 시험이 같은 원본에서 두 결과를 대조한다.

    그 함수는 경로를 받아 직접 읽는다. 여기서는 내용 지문을 낸 그 한 번의 읽기에서 거르기 위해 조건만 같게 쓴다.
    """
    from src.orchestration import run_sprint as rs

    return event.get("event_type") in rs.ECONOMIC_EVENT_TYPES or isinstance(event.get("campaign_id"), str)


def load_bundle(bundle_root: Path) -> Any:
    from src.measurement import exchange as ex
    from src.measurement.sink import EventSource

    bundle = ex.read_exchange(bundle_root, EventSource.SIMULATOR)
    if bundle is None:
        raise InputError(f"교환 묶음이 없다 — {bundle_root}")
    return bundle


def branch_profit(events: Sequence[Mapping[str, object]], bundle: Any) -> BranchProfit:
    """실행과 같은 경제 설정으로 `customer_profit` 을 부른다."""
    from src.measurement import config_loader
    from src.orchestration import run_sprint as rs

    config = config_loader.load_economic_config(rs.ECONOMIC_CONFIG).cost_accounting
    return customer_profit(events, bundle, config, bundle.signup_dates)


def residual(branch: BranchProfit) -> float:
    """Σ 고객별 값 − 고정비 − 측정 계층 합계. 0 이어야 한다."""
    return math.fsum(branch.per_customer.values()) - branch.fixed_cost - branch.total


# ── 같은 실행 · B-9 · 분기 원본 내용 (#344 리뷰) ───────────────────────────────────────────────────


def bind_run(comparison: Mapping[str, Any], run_meta: Mapping[str, Any], report: Mapping[str, Any]) -> str:
    """세 결과 파일이 같은 실행을 가리키는지 — run_id 가 모두 있고 같아야 한다."""
    from src.orchestration import branch_invariance as bi

    ids = {"strategy_comparison.json": comparison.get("run_id"), "run_meta.json": run_meta.get("run_id"),
           bi.RESULT_FILE: report.get("run_id")}
    if not all(isinstance(v, str) and v.strip() for v in ids.values()) or len(set(ids.values())) != 1:
        raise InputError(f"결과 파일의 run_id 가 같은 실행을 가리키지 않는다 — {ids}")
    return str(ids["run_meta.json"])


def b9_state(report: Mapping[str, Any], comparison: Mapping[str, Any], run_id: str) -> dict[str, Any]:
    """B-9(분기 간 대조) 상태. `same` 은 보고서가 same 이고 그 근거가 같은 실행의 실행 당시 읽기 근거와 같을 때뿐이다.

    근거 대조는 GATE 2 봉인 조건 B-9 와 같은 함수(`reads_in_comparison` · `report_evidence_problems`)를 부른다.
    `status`: ok · incomplete · not_run, `result`: same · differs · None(`branch_invariance.branch_invariance`).
    """
    from src.orchestration import branch_invariance as bi

    problems = bi.report_evidence_problems(report, bi.reads_in_comparison(comparison, run_id))
    status, complete, result = report.get("status"), report.get("complete"), report.get("result")
    return {
        "rule": "status = ok · complete = true · result = same · 분기별 내용 근거 = 같은 실행의 실행 당시 읽기 근거",
        "status": status, "complete": complete, "result": result,
        "evidence_problems": problems,
        "same": status == "ok" and complete is True and result == "same" and not problems,
    }


def read_history(history: Any) -> tuple[list[bytes] | None, list[tuple[Any, Any, Any]] | None, str | None]:
    """본선 t2 원본의 행 지문(`branch_invariance.history_hashes` 와 같은 읽기)과, 같은 읽기에서 처치 노출 이벤트
    `(고객, treatment_id, 시각)` 을 모은다 — 탐색 RCT 배정표가 실제로 적용된 배정인지 대조할 근거다(#344 2차 리뷰).

    지문은 `content_mismatch` 가 실행 당시 `history_content` 와 대조하므로, 노출 이벤트도 실행 당시 내용 그대로다.
    """
    from src.measurement import sink
    from src.orchestration import branch_invariance as bi

    root = history.get("root") if isinstance(history, Mapping) else None
    if not isinstance(root, str) or not Path(root).is_dir():
        return None, None, ("본선 t2 원본 경로(run_meta.event_read_evidence.t2.root)를 알 수 없다 — 분기 내용을 실행 "
                            "당시와 대조할 수 없다")
    hashes: list[bytes] = []
    exposures: list[tuple[Any, Any, Any]] = []
    try:
        for event in bi._hashed(sink.read_events(Path(root)), hashes):
            if event.get("event_type") in EXPOSURE_TYPES:
                exposures.append((event.get("customer_id"), event.get("treatment_id"), event.get("timestamp")))
    except (OSError, ValueError) as error:
        return None, None, f"본선 t2 원본의 내용 지문을 낼 수 없다: {type(error).__name__}: {error}"
    return hashes, exposures, None


@dataclass(frozen=True)
class BranchRead:
    events: list[dict[str, Any]]
    """경제 이벤트(`is_economic`)."""
    exposures: Mapping[str, frozenset[str]]
    """고객 → 그 분기 원본의 처치 노출 이벤트에 실린 `treatment_id` 들."""


def verified_events(strategy: str, record: Mapping[str, Any], run_meta: Mapping[str, Any], recorded: Any,
                    history_t2: Any, history: list[bytes]) -> tuple[BranchRead | None, str | None]:
    """분석이 읽을 분기 원본을 B-9 와 같은 근거로 검증하면서 한 번 읽는다 — `(읽은 것, None)` 또는 `(None, 사유)`.

    1. 측정 기록의 `raw_root` = 실행 기록 `run_meta.raw_roots[분기]`(B-9 가 대조한 원본).
    2. `verify_branch_read` — 실행 당시 읽기 근거(실행 ID · 파일 · 크기 · 행 수)와 지금 디스크.
    3. 같은 한 번의 읽기로 행 내용 지문을 모으고(`_hashed`) 경제 이벤트와 처치 노출을 거른다. 읽는 동안 파일이
       그대로였는지(`_unchanged`), 본선 + 분기 내용 다이제스트가 실행 당시 값과 같은지(`content_mismatch`) 본다 — 두
       고객의 귀속을 바꾸면 여기서 드러난다.
    4. 거른 경제 이벤트 수 = 실행이 기록한 `n_events_read`.
    """
    from src.measurement import sink
    from src.orchestration import branch_invariance as bi

    raw_roots = run_meta.get("raw_roots") or {}
    if strategy not in raw_roots:
        raise InputError(f"run_meta.raw_roots 에 {strategy} 가 없다")
    root = Path(str(record["raw_root"]))
    if root.resolve() != Path(str(raw_roots[strategy])).resolve():
        return None, "분석이 읽을 분기 원본이 실행 기록(run_meta.raw_roots)의 분기 원본과 다르다"
    proof, why = bi.verify_branch_read(root, recorded, history_t2)
    if why is not None:
        return None, why
    hashes: list[bytes] = []
    events: list[dict[str, Any]] = []
    exposures: dict[str, set[str]] = defaultdict(set)
    try:
        for event in bi._hashed(sink.read_events(root), hashes):
            if event.get("event_type") in EXPOSURE_TYPES:
                tid = event.get("treatment_id")
                exposures[str(event.get("customer_id"))].add(tid if isinstance(tid, str) else NO_TREATMENT_ID)
            if is_economic(event):
                events.append(event)
    except ValueError as error:
        return None, f"분기 원본 행의 내용 지문을 낼 수 없다: {error}"
    except OSError as error:
        raise InputError(f"{strategy} 분기 원본을 읽을 수 없다 — {error}") from error
    if not bi._unchanged(root, proof):
        return None, "읽는 도중 분기 원본 파일이 바뀌었다"
    mismatch = bi.content_mismatch(recorded, history, hashes)
    if mismatch is not None:
        return None, mismatch
    if record.get("n_events_read") != len(events):
        return None, f"경제 이벤트 수가 실행 기록과 다르다(기록 {record.get('n_events_read')!r} · 지금 {len(events)})"
    return BranchRead(events=events, exposures={c: frozenset(v) for c, v in exposures.items()}), None


def bundle_problem(bundle: Any, record: Mapping[str, Any]) -> str | None:
    """교환 묶음이 실행이 읽은 묶음인지 — 실행 기록의 주문 수 · 생성 시각과 대조한다(내용은 `bundle_snapshot`)."""
    from src.measurement.timeparse import parse_datetime

    then = record.get("bundle") or {}
    if then.get("status") != "ok":
        return "실행 당시 교환 묶음 기록이 ok 가 아니다"
    if then.get("orders") != len(bundle.orders):
        return f"교환 묶음 주문 수가 실행 기록과 다르다(기록 {then.get('orders')!r} · 지금 {len(bundle.orders)})"
    try:
        recorded_at = parse_datetime(str(then.get("generated_at")))
    except ValueError:
        return "실행 기록의 교환 묶음 생성 시각을 읽을 수 없다"
    if recorded_at != bundle.generated_at:
        return "교환 묶음 생성 시각이 실행 기록과 다르다"
    return None


# ── 교환 묶음 내용 지문 (#344 2차 리뷰) ──────────────────────────────────────────────────────────


def _bundle_files(root: Path) -> tuple[list[tuple[str, Path]] | None, str | None]:
    """묶음 폴더 아래 일반 파일 — 상대 경로(POSIX) 순. 링크 · 일반 파일이 아닌 것이 있으면 사유."""
    if root.is_symlink() or not root.is_dir():
        return None, "교환 묶음 폴더가 없거나 링크다"
    files: list[tuple[str, Path]] = []
    for path in root.rglob("*"):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            return None, f"교환 묶음에 링크가 있다 — {relative}"
        if path.is_dir():
            continue
        if not path.is_file():
            return None, f"교환 묶음에 일반 파일이 아닌 것이 있다 — {relative}"
        files.append((relative, path))
    if not files:
        return None, "교환 묶음에 파일이 없다"
    return sorted(files), None


def _open_regular(path: Path) -> Any:
    """링크를 따라가지 않고 열고, 연 것이 일반 파일인지 본다 — 목록을 만든 뒤 링크로 바뀌어도 그 대상을 읽지 않는다."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise OSError(f"일반 파일이 아니다 — {path.name}")
    return os.fdopen(fd, "rb")


def _tree_digest(files: Sequence[tuple[str, Path]], copy_to: Path | None = None) -> str:
    """내용 지문 = sha256( Σ_상대경로순 `상대경로 + "\\0" + 파일 sha256(16진) + "\\n"` ) — UTF-8, 상대 경로는 POSIX 표기.

    `copy_to` 가 있으면 파일마다 **해시하는 그 바이트**를 같은 상대 경로의 사본(읽기 전용)으로 쓴다.
    """
    lines: list[str] = []
    for relative, path in files:
        digest = hashlib.sha256()
        sink = None
        if copy_to is not None:
            target = copy_to / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            sink = target.open("xb")
        try:
            with _open_regular(path) as handle:
                for chunk in iter(lambda: handle.read(1 << 20), b""):
                    digest.update(chunk)
                    if sink is not None:
                        sink.write(chunk)
        finally:
            if sink is not None:
                sink.close()
        if copy_to is not None:
            (copy_to / relative).chmod(0o400)
        lines.append(f"{relative}\0{digest.hexdigest()}\n")
    return hashlib.sha256("".join(lines).encode("utf-8")).hexdigest()


def bundle_snapshot(root: Path) -> tuple[str | None, str | None]:
    """`(내용 지문, 사유)` — `--blind` 가 게시용으로 내고, `--out` 이 원본을 읽기 전에 고정한 지문과 먼저 대조한다."""
    files, why = _bundle_files(Path(root))
    if files is None:
        return None, why
    try:
        return _tree_digest(files), None
    except OSError as error:
        return None, f"교환 묶음 파일을 읽을 수 없다 — {type(error).__name__}: {error}"


def bundle_copy(root: Path, dest: Path) -> tuple[str | None, str | None]:
    """`(사본의 내용 지문, 사유)` — 묶음 파일을 한 번씩 읽어 그 바이트로 지문을 내고, 같은 바이트를 `dest`(비공개 임시 폴더,
    0700 · 파일 0400)에 쓴다. 분석은 이 사본을 해석한다.

    #344 3차 리뷰 — 해시한 뒤 원본 경로를 다시 열어 해석하면, 그 사이 크기 · mtime 을 유지한 채 주문별 원가를 바꿔도
    게시 지문 · identity · 점추정이 그대로인 채 구간이 달라졌다. 사본의 지문이 고정한 지문과 같으면, 해석한 바이트가
    게시한 바이트다.
    """
    files, why = _bundle_files(Path(root))
    if files is None:
        return None, why
    dest.mkdir(mode=0o700)
    try:
        return _tree_digest(files, copy_to=dest), None
    except OSError as error:
        return None, f"교환 묶음 파일을 읽을 수 없다 — {type(error).__name__}: {error}"


def load_expected_digests(path: Path) -> dict[str, str]:
    """`--bundle-digests` — `{"S1": hex, "S5": hex, "S6": hex}`(키는 정확히 분석 분기, 값은 64자리 소문자 16진)."""
    data = _read_json(path)
    if set(data) != set(ANALYZED_BRANCHES) or not all(isinstance(v, str) and HEX_DIGEST.fullmatch(v)
                                                      for v in data.values()):
        raise InputError(f"--bundle-digests 는 {{{', '.join(repr(s) + ': 64자리 16진' for s in ANALYZED_BRANCHES)}}} "
                         "이어야 한다")
    return {s: data[s] for s in ANALYZED_BRANCHES}


# ── 쌍 부트스트랩 ────────────────────────────────────────────────────────────────────────────────


def paired_diffs(strategy: BranchProfit, baseline: BranchProfit) -> tuple[Any, float]:
    """(고객별 차이 배열, 고정비 차이). 모집단은 두 분기의 같은 명부다 — 다르면 입력 오류."""
    import numpy as np

    if strategy.customers != baseline.customers:
        raise InputError("두 분기의 고객 명부가 다르다 — 같은 세계의 분기가 아니다")
    order = sorted(baseline.customers)
    diffs = np.fromiter(
        (strategy.per_customer.get(c, 0.0) - baseline.per_customer.get(c, 0.0) for c in order),
        dtype=np.float64, count=len(order))
    return diffs, strategy.fixed_cost - baseline.fixed_cost


def bootstrap_totals(diffs: Any, constant: float, *, b: int = BOOTSTRAP_B, seed: int = BOOTSTRAP_SEED,
                     chunk: int = BOOTSTRAP_CHUNK) -> Any:
    """고객을 복원 추출해 N 명을 뽑고 Σ 차이 − 고정비 차이를 b 번. 반환은 길이 b 배열."""
    import numpy as np

    n = len(diffs)
    if n == 0:
        raise InputError("모집단이 비었다")
    rng = np.random.default_rng(seed)
    out = np.empty(b, dtype=np.float64)
    for start in range(0, b, chunk):
        size = min(chunk, b - start)
        index = rng.integers(0, n, size=(size, n))
        out[start:start + size] = diffs[index].sum(axis=1) - constant
    return out


def percentile_interval(totals: Any, level: float = CI_LEVEL) -> tuple[float, float]:
    import numpy as np

    tail = (1.0 - level) / 2.0 * 100.0
    lower, upper = np.percentile(totals, [tail, 100.0 - tail])
    return float(lower), float(upper)


def verdict(lower: float, upper: float) -> str:
    """H3 판정(통계적 방향) — 하한 > 0 · 상한 < 0 · 그 밖(0 포함). 경계 0 은 '포함'이다."""
    if lower > 0:
        return VERDICT_AI
    if upper < 0:
        return VERDICT_RULE
    return VERDICT_NONE


# ── 배정 파일이 실제 적용된 배정인가 (#344 2차 리뷰) ────────────────────────────────────────────────


def _assignment_map(data: Mapping[str, Any], code: str) -> dict[str, str]:
    assigned = data.get("assignments")
    if not isinstance(assigned, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in assigned.items()):
        raise Unavailable(code, "assignments 가 {고객: 처치} 가 아니다")
    return dict(assigned)


def exposure_mismatch(exposures: Mapping[str, Iterable[str]], assigned: Mapping[str, str]) -> bool:
    """원본의 처치 노출이 배정 파일과 다른가 — 노출된 고객 = 배정 파일의 처치 고객(T0 제외)이고, 고객마다 노출 이벤트의
    `treatment_id` 가 배정된 처치 하나뿐이어야 같다."""
    treated = {c: t for c, t in assigned.items() if t != CONTROL_ARM}
    if set(exposures) != set(treated):
        return True
    return any(set(exposures[c]) != {t} for c, t in treated.items())


def rct_exposures(history_exposures: Sequence[tuple[Any, Any, Any]] | None, t1: datetime,
                  t2: datetime) -> dict[str, frozenset[str]]:
    """본선의 처치 노출 중 탐색 RCT 창 [t1, t2) 의 것을 고객별로. 시각을 읽을 수 없는 노출이 있으면 대조할 수 없다."""
    if history_exposures is None:
        raise Unavailable("rct_exposure_mismatch", "본선 원본의 처치 노출 근거가 없다")
    out: dict[str, set[str]] = defaultdict(set)
    for customer, tid, when in history_exposures:
        moment = _instant(when)
        if moment is None:
            raise Unavailable("rct_exposure_mismatch", "본선 처치 노출 이벤트의 시각을 읽을 수 없다")
        if t1 <= moment < t2:
            out[str(customer)].add(tid if isinstance(tid, str) else NO_TREATMENT_ID)
    return {c: frozenset(v) for c, v in out.items()}


def strategy_assignment(path: Any, strategy: str, t2: datetime, data_root: Path,
                        exposures: Mapping[str, Iterable[str]] | None) -> dict[str, str]:
    """분기 배정 파일 — 생산자(`run_sprint`)가 쓰는 머리(`kind` · `strategy_id` · `includes_control` · 배정 시각 = t2)와
    이 실행의 데이터 폴더 `assignments/` 아래(링크 없이)인지, 그리고 그 분기 원본(내용 지문 검증을 거친 읽기)의 처치
    노출과 같은지 본다."""
    if not _inside(path, data_root, "assignments"):
        raise Unavailable("assignment_outside_run", str(path))
    data = _read_coded(path, "assignment")
    if data.get("kind") != "strategy_branch":
        raise Unavailable("assignment_kind_mismatch", f"{strategy}: kind={data.get('kind')!r}")
    if data.get("strategy_id") != strategy:
        raise Unavailable("assignment_strategy_mismatch", f"{strategy}: strategy_id={data.get('strategy_id')!r}")
    if data.get("includes_control") is not False:
        raise Unavailable("assignment_control_flag_mismatch", f"{strategy}: includes_control={data.get('includes_control')!r}")
    if _instant(data.get("assigned_at")) != t2:
        raise Unavailable("assignment_assigned_at_mismatch", f"{strategy}: assigned_at={data.get('assigned_at')!r}")
    assigned = _assignment_map(data, "assignment_malformed")
    if exposures is None or exposure_mismatch(exposures, assigned):
        raise Unavailable("assignment_exposure_mismatch", f"{strategy}: 원본의 처치 노출과 배정 파일이 다르다")
    return assigned


# ── AT-STR-01 ────────────────────────────────────────────────────────────────────────────────────


def at_str_01(comparison: Mapping[str, Any], run_meta: Mapping[str, Any], run_id: str,
              exposures: Mapping[str, Mapping[str, Iterable[str]]]) -> dict[str, Any]:
    """SRS AT-STR-01 — S6 대상 = S1 대상(T0 제외) · S6 계획 비용 ≤ C_rule. 값 없이 판정 상태만 본다(#343 리뷰).

    배정 파일이 그 분기에 실제로 적용된 배정인지 먼저 본다(`strategy_assignment`). 그다음 실행 루프와 같은 함수
    (`run_sprint.s6_rule_check`)를 다시 부르고, 실행이 남긴 `rule_target_check` · `budget_guardrail`(계획 비용 ≤ C_rule) 과
    대조한다. 셋이 모두 충족일 때만 `met`. 입력이 없거나 근거가 맞지 않으면 `Unavailable`.

    #344 3차 리뷰 — 기록의 형식(객체여야 할 자리에 배열 등)을 먼저 보고 `s6_record_malformed` 로 바꾼다. 그리고 **근거가
    없어 판정하지 못한 것**(계획 비용 · 가드레일 값 없음 → `s6_evidence_missing`, 실행 · 재계산이 판정을 못 함 →
    `s6_rule_undetermined`)은 확인 불가로, 근거가 있고 어긋난 것만 미충족으로 싣는다.
    """
    from src.orchestration import run_sprint as rs

    details = comparison.get("strategy_details")
    s6 = details.get(SECONDARY[0]) if isinstance(details, Mapping) else None
    if s6 is None:
        raise Unavailable("s6_record_missing", "strategy_details.S6 이 없다")
    if not isinstance(s6, Mapping):
        raise Unavailable("s6_record_malformed", f"strategy_details.S6 이 객체가 아니다({type(s6).__name__})")
    files = run_meta.get("assignment_files")
    strategies = files.get("strategies") if isinstance(files, Mapping) else None
    if not isinstance(strategies, Mapping) or any(s not in strategies for s in (BASELINE, SECONDARY[0])):
        raise Unavailable("assignment_record_missing", "run_meta.assignment_files.strategies 에 S1 · S6 이 없다")
    _, t2 = _timeline(run_meta)
    data_root = _run_root(run_meta, run_id)
    s1_assigned = strategy_assignment(strategies[BASELINE], BASELINE, t2, data_root, exposures.get(BASELINE))
    s6_assigned = strategy_assignment(strategies[SECONDARY[0]], SECONDARY[0], t2, data_root, exposures.get(SECONDARY[0]))
    recorded, guard, budget = s6.get("rule_target_check"), s6.get("budget_guardrail"), run_meta.get("budget")
    for name, value in (("S6 rule_target_check", recorded), ("S6 budget_guardrail", guard), ("run_meta.budget", budget)):
        if value is None:
            raise Unavailable("s6_record_missing", f"{name} 이 없다")
        if not isinstance(value, Mapping):
            raise Unavailable("s6_record_malformed", f"{name} 이 객체가 아니다({type(value).__name__})")
    guard_planned = guard.get("planned")
    if guard_planned is not None and not isinstance(guard_planned, Mapping):
        raise Unavailable("s6_record_malformed", f"S6 budget_guardrail.planned 가 객체가 아니다({type(guard_planned).__name__})")
    recorded_passed = recorded.get("passed")
    if recorded_passed is not None and not isinstance(recorded_passed, bool):
        raise Unavailable("s6_record_malformed", "S6 rule_target_check.passed 가 참 · 거짓 · null 이 아니다")
    try:
        planned = _optional_number(s6.get("planned_cost_krw"), "S6 계획 비용")
        explicit = _optional_number(recorded.get("explicit_budget_krw"), "S6 rule_target_check.explicit_budget_krw")
        c_rule = _optional_number(budget.get("c_rule_planned_krw"), "run_meta.budget C_rule")
        planning = _optional_number(budget.get("planning_budget_krw"), "run_meta.budget plan 예산")
        guard_value = _optional_number((guard_planned or {}).get("value_krw"), "S6 budget_guardrail 계획 비용")
        guard_c_rule = _optional_number(guard.get("c_rule_krw"), "S6 budget_guardrail C_rule")
    except InputError as error:
        raise Unavailable("s6_record_unreadable", str(error)) from error
    guard_within = (guard_value <= guard_c_rule + IDENTITY_TOL
                    if guard.get("status") == "ok" and guard_value is not None and guard_c_rule is not None else None)
    check = rs.s6_rule_check(s1_assigned, s6_assigned, planned,
                             {"c_rule_planned_krw": c_rule, "planning_budget_krw": planning}, explicit_budget_krw=explicit)
    if check.get("passed") is None:
        code = "s6_evidence_missing" if planned is None and check.get("same_targets") is True else "s6_rule_undetermined"
        raise Unavailable(code, f"재계산이 판정하지 못했다 — {check.get('reason')}")
    if recorded_passed is None:
        raise Unavailable("s6_rule_undetermined", "실행 기록 rule_target_check.passed 가 null 이다 — 실행도 판정하지 못했다")
    if check["passed"] is True and guard_within is None:
        raise Unavailable("s6_evidence_missing", "S6 budget_guardrail 의 계획 비용 · C_rule 이 없거나 status 가 ok 가 아니다")
    within = check.get("within_c_rule") is True and guard_within is True
    return {
        "rule": "SRS AT-STR-01 — S6 대상 = S1 대상(T0 제외) · S6 계획 비용 ≤ C_rule",
        "same_targets": check.get("same_targets"),
        "planned_within_c_rule": within,
        "budget_guardrail_status": guard.get("status"),
        "recomputed_passed": check.get("passed"),
        "recorded_passed": recorded_passed,
        "matches_record": check.get("passed") == recorded_passed,
        "reason": check.get("reason"),
        "met": check.get("passed") is True and recorded_passed is True and within,
        "detail": {k: check.get(k) for k in ("n_s1_targets", "n_s6_targets", "n_only_in_s1", "n_only_in_s6",
                                             "s6_planned_cost_krw", "c_rule_krw")},
    }


# ── Balance Check ────────────────────────────────────────────────────────────────────────────────


def smd(treated: Sequence[float], control: Sequence[float]) -> float:
    """표준화 평균 차 (평균_t − 평균_c) / √((분산_t + 분산_c) / 2), 표본분산(ddof=1).

    두 팔 모두 분산이 0 이면(예: 결측 여부가 한쪽은 전부 0, 다른 쪽은 전부 1) 비율로 정의할 수 없다. 이때 평균이 같으면
    차이가 없으므로 0, 다르면 표준화하면 무한히 큰 차이이므로 `inf`(통과 아님)로 둔다 — 예외를 내지 않는다.
    """
    import numpy as np

    t = np.asarray(treated, dtype=np.float64)
    c = np.asarray(control, dtype=np.float64)
    if len(t) < 2 or len(c) < 2:
        return math.nan
    pooled = math.sqrt((t.var(ddof=1) + c.var(ddof=1)) / 2.0)
    diff = float(t.mean() - c.mean())
    if pooled == 0.0:
        return 0.0 if diff == 0.0 else math.inf
    return diff / pooled


def balance_check(features: Any, arms: Mapping[str, str], covariates: Sequence[str] = BALANCE_COVARIATES,
                  control: str = CONTROL_ARM, required: Sequence[str] = REQUIRED_ARMS) -> dict[str, Any]:
    """H3 의 처치 팔(T1~T4) 각각 대 대조군(T0)의 공변량별 SMD 와 결측 여부의 SMD.

    - 공변량 값의 SMD 는 관측값으로 낸다. 팔 · 공변량마다 관측값이 `MIN_ARM_N` 명보다 적으면 `arm_too_small`.
    - 결측 여부의 SMD 는 **RCT 배정 전체**로 낸다 — Feature 행 자체가 없는 고객도 결측으로 센다(#344 2차 리뷰). 어느
      한쪽 팔이라도 결측이 있으면 그 행을 낸다.
    - 팔이 빠지거나 더 있으면 `arm_set_mismatch`, 고객 ID 가 겹치면 `features_duplicate_customer`.
    """
    missing_cols = [c for c in covariates if c not in features.columns]
    if missing_cols:
        raise Unavailable("features_covariate_missing", str(missing_cols))
    if features.index.has_duplicates:
        raise Unavailable("features_duplicate_customer", "Feature Store 의 고객 ID 가 겹친다")
    seen = set(arms.values())
    if seen != set(required):
        raise Unavailable("arm_set_mismatch", f"빠짐 {sorted(set(required) - seen)} · 추가 {sorted(seen - set(required))}")
    assigned: dict[str, list[str]] = {arm: [] for arm in required}
    for cid, arm in sorted(arms.items()):
        assigned[arm].append(cid)
    present = {arm: [c for c in ids if c in features.index] for arm, ids in assigned.items()}
    rows: list[dict[str, Any]] = []
    for arm in (a for a in required if a != control):
        for name in covariates:
            values = {a: features.loc[present[a], name] for a in (arm, control)}
            short = {a: int(v.notna().sum()) for a, v in values.items() if int(v.notna().sum()) < MIN_ARM_N}
            if short:
                raise Unavailable("arm_too_small", f"{arm} 대 {control} · {name}: 관측값이 {MIN_ARM_N}명 미만인 팔 {short}")
            t, c = values[arm].dropna().tolist(), values[control].dropna().tolist()
            observed = {a: set(values[a].dropna().index) for a in (arm, control)}
            # 결측 여부 — 배정된 모든 고객. Feature 행이 없거나 값이 비면 1.
            t_missing = [0.0 if cid in observed[arm] else 1.0 for cid in assigned[arm]]
            c_missing = [0.0 if cid in observed[control] else 1.0 for cid in assigned[control]]
            checks = [(name, t, c)]
            if any(t_missing) or any(c_missing):
                checks.append((f"{name}__missing", t_missing, c_missing))
            for label, tv, cv in checks:
                value = smd(tv, cv)
                rows.append({"arm": arm, "covariate": label, "n_treated": len(tv), "n_control": len(cv),
                             "smd": value, "pass": bool(math.isfinite(value) and abs(value) < SMD_THRESHOLD)})
    return {
        "definition": (f"|SMD| < {SMD_THRESHOLD} (Austin 2009), 각 팔 대 {control}, ddof=1 · 값은 관측값으로, 결측 여부는 "
                       "RCT 배정 전체(Feature 행이 없는 고객 포함)로"),
        "required_arms": list(required),
        "covariates": list(covariates),
        "n_assigned": len(arms),
        "n_without_features": sum(len(assigned[a]) - len(present[a]) for a in required),
        "without_features_by_arm": {a: len(assigned[a]) - len(present[a]) for a in required},
        "arm_counts": {arm: len(ids) for arm, ids in present.items()},
        "assigned_by_arm": {arm: len(ids) for arm, ids in assigned.items()},
        "rows": rows,
        "all_pass": bool(rows) and all(row["pass"] for row in rows),
    }


def t1_roster_arms(run_dir: Path, run_meta: Mapping[str, Any]) -> dict[str, str]:
    """실행 명부(#218 `split_roster.csv`)의 t1 행 `{고객: rct_arm}` — 대조군 T0 까지 포함한 탐색 RCT 배정의 독립 근거.

    생산자(`run_sprint.prepare_split_roster`)는 t1 기준일 명부를 RCT 배정 고객 전원으로 만들고 고객마다 배정 팔을 싣는다.
    결과 폴더의 사본을 읽고, 읽은 바이트의 sha256 이 실행 기록 `run_meta.split_roster.file_sha256` 과 같아야 한다.
    그 바이트에서 표를 읽는다.
    """
    import pandas as pd

    record = run_meta.get("split_roster") if isinstance(run_meta.get("split_roster"), Mapping) else None
    if not (record and record.get("status") == "ok" and record.get("file") == ROSTER_FILE
            and isinstance(record.get("file_sha256"), str) and HEX_DIGEST.fullmatch(record["file_sha256"])):
        raise Unavailable("roster_record_missing", "run_meta.split_roster 에 ok · 파일 · 지문 기록이 없다")
    path = Path(run_dir) / ROSTER_FILE
    if path.is_symlink() or not path.is_file():
        raise Unavailable("roster_missing", str(path))
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != record["file_sha256"]:
        raise Unavailable("roster_sha_mismatch", "읽은 명부의 sha256 이 실행 기록과 다르다")
    try:
        frame = pd.read_csv(io.BytesIO(data), dtype=str, keep_default_na=False)
    except (OSError, ValueError) as error:
        raise Unavailable("roster_unreadable", str(error)) from error
    if not {"customer_id", "origin", "rct_arm"} <= set(frame.columns):
        raise Unavailable("roster_unreadable", "customer_id · origin · rct_arm 열이 없다")
    t1 = frame.loc[frame["origin"] == "t1", ["customer_id", "rct_arm"]]
    if t1.empty:
        raise Unavailable("roster_t1_missing", "명부에 t1 행이 없다")
    if t1["customer_id"].duplicated().any():
        raise Unavailable("roster_duplicate_customer", "명부 t1 의 고객 ID 가 겹친다")
    return dict(zip(t1["customer_id"], t1["rct_arm"]))


def load_balance_inputs(run_meta: Mapping[str, Any], run_id: str,
                        history_exposures: Sequence[tuple[Any, Any, Any]] | None,
                        run_dir: Path) -> tuple[Any, dict[str, str]]:
    """탐색 RCT 배정표와 Feature Store `features_t1` — 둘 다 같은 실행의 것이라는 근거를 먼저 본다(#344 2 · 3차 리뷰).

    - RCT 배정표: 생산자(`run_sprint`)가 쓰는 `kind = exploration_rct` · `includes_control = true` · 배정 시각 = t1 ·
      이 실행의 데이터 폴더 `assignments/` 아래(링크 없이), 본선 원본(내용 지문 검증을 거친 읽기)의 [t1, t2) 처치
      노출과 같은 처치 배정, 그리고 **T0 까지 포함한 배정 전체**가 실행 명부(`t1_roster_arms`)와 같아야 한다. 처치 노출은
      T0 를 보이지 않아서, T0 행만 지운 배정표가 노출 대조를 통과했다(#344 3차 리뷰).
    - Feature: 실행 기록 `persistence.features.tables.features_t1` 의 `file` = manifest 가 가리키는 파일, 실제로 읽은
      바이트의 sha256 = `file_sha256`. 해시한 그 바이트에서 표를 읽는다.
    """
    import pandas as pd

    files = run_meta.get("assignment_files") if isinstance(run_meta.get("assignment_files"), Mapping) else {}
    rct_path = files.get("rct")
    if not isinstance(rct_path, str):
        raise Unavailable("rct_record_missing", "run_meta.assignment_files.rct 가 없다")
    t1, t2 = _timeline(run_meta)
    if not _inside(rct_path, _run_root(run_meta, run_id), "assignments"):
        raise Unavailable("rct_outside_run", rct_path)
    rct = _read_coded(rct_path, "rct")
    if rct.get("kind") != "exploration_rct":
        raise Unavailable("rct_kind_mismatch", f"kind={rct.get('kind')!r}")
    if rct.get("includes_control") is not True:
        raise Unavailable("rct_control_flag_mismatch", f"includes_control={rct.get('includes_control')!r}")
    if _instant(rct.get("assigned_at")) != t1:
        raise Unavailable("rct_assigned_at_mismatch", f"assigned_at={rct.get('assigned_at')!r}")
    assigned = _assignment_map(rct, "rct_malformed")
    if exposure_mismatch(rct_exposures(history_exposures, t1, t2), assigned):
        raise Unavailable("rct_exposure_mismatch", "본선 [t1, t2) 처치 노출과 RCT 배정표가 다르다")
    roster = t1_roster_arms(run_dir, run_meta)
    if roster != assigned:
        differ = sum(1 for c in set(roster) & set(assigned) if roster[c] != assigned[c])
        raise Unavailable("rct_roster_mismatch", f"배정표에만 {len(set(assigned) - set(roster))}명 · 명부에만 "
                                                 f"{len(set(roster) - set(assigned))}명 · 팔이 다른 고객 {differ}명")

    persistence = run_meta.get("persistence") if isinstance(run_meta.get("persistence"), Mapping) else {}
    features = persistence.get("features") if isinstance(persistence.get("features"), Mapping) else {}
    record = (features.get("tables") or {}).get(FEATURE_TABLE) if isinstance(features.get("tables"), Mapping) else None
    store = features.get("root")
    if not (isinstance(record, Mapping) and isinstance(record.get("file"), str)
            and isinstance(record.get("file_sha256"), str) and isinstance(store, str)):
        raise Unavailable("features_record_missing", f"run_meta.persistence.features 의 {FEATURE_TABLE} 기록이 없다")
    manifest = _read_coded(Path(store) / "manifest.json", "features_manifest")
    table = (manifest.get("tables") or {}).get(FEATURE_TABLE) if isinstance(manifest.get("tables"), Mapping) else None
    if not isinstance(table, Mapping) or not isinstance(table.get("file"), str):
        raise Unavailable("features_manifest_missing", f"Feature Store manifest 에 {FEATURE_TABLE} 가 없다")
    path = Path(store) / table["file"]
    if path.resolve() != Path(record["file"]).resolve():
        raise Unavailable("features_path_mismatch", "manifest 의 파일이 실행 기록의 파일과 다르다")
    if not path.is_file():
        raise Unavailable("features_missing", str(path))
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != record["file_sha256"]:
        raise Unavailable("features_sha_mismatch", "읽은 Feature 파일의 sha256 이 실행 기록과 다르다")
    try:
        frame = pd.read_parquet(io.BytesIO(data))
    except (OSError, ValueError) as error:
        raise Unavailable("features_unreadable", str(error)) from error
    return index_by_customer(frame, table.get("index_name")), assigned


def index_by_customer(frame: Any, index_name: str | None) -> Any:
    """Feature Store parquet 는 고객 ID 를 열로 싣는다(manifest `index_name`). 그 열을 인덱스로 세운다.

    이미 그 이름의 인덱스여도, 열이어도 고객 ID 가 겹치면 확인 불가다 — 겹치면 팔별 행이 부풀거나 줄어든다.
    """
    name = index_name or "customer_id"
    if frame.index.name == name:
        if frame.index.has_duplicates:
            raise Unavailable("features_duplicate_customer", f"{name!r} 인덱스가 겹친다")
        return frame
    if name not in frame.columns:
        raise Unavailable("features_customer_column_missing", f"고객 ID 열 {name!r} 이 없다")
    if frame[name].duplicated().any():
        raise Unavailable("features_duplicate_customer", f"{name!r} 이 겹친다")
    return frame.set_index(name)


def nonblocking(check: str, compute: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """⑤ 의 점검 — 입력이 없거나 깨졌거나 근거가 맞지 않으면 `확인 불가`(고정 사유 코드)로 남기고 주 비교는 그대로 간다."""
    try:
        return {"status": "checked", "reason_code": None, **compute()}
    except Unavailable as error:
        return {"status": "unavailable", "reason_code": error.code, "detail": str(error)}
    except Exception as error:  # noqa: BLE001 — 보조 점검은 어떤 이유로도 주 비교를 막지 않는다(DR-226 H3, #344 3차 리뷰)
        return {"status": "unavailable", "reason_code": f"{check}_input_error", "detail": f"{type(error).__name__}: {error}"}


# ── 조립 ──────────────────────────────────────────────────────────────────────────────────────────


def _recorded_profit(details: Mapping[str, Any], strategy: str) -> float:
    record = (details.get(strategy) or {}).get("measured_economics") or {}
    metric = (record.get("metrics") or {}).get("contribution_profit") or {}
    if record.get("status") != "ok" or metric.get("status") != "ok":
        raise InputError(f"{strategy} 의 기록된 기여이익이 ok 가 아니다")
    return _number(metric.get("value"), f"{strategy} 기록된 기여이익")


def _row(rows: Iterable[Mapping[str, Any]], strategy: str) -> Mapping[str, Any]:
    for row in rows:
        if row.get("id") == strategy:
            return row
    raise InputError(f"strategies 에 {strategy} 행이 없다")


TABLE_KEYS = ("id", "name", "n_targeted", "revenue", "marketing_cost", "contribution_profit", "retention_rate",
              "churn_rate", "incremental_profit_vs_S1", "incremental_marketing_cost", "roi", "roi_status",
              "roi_case", "guardrails", "flags")


def _finish(result: dict[str, Any], outcome: str) -> dict[str, Any]:
    codes = {"ok": EXIT_OK, "identity_mismatch": EXIT_MISMATCH, "content_mismatch": EXIT_MISMATCH,
             "b9_unconfirmed": EXIT_B9}
    return {**result, "outcome": outcome, "outcome_text": OUTCOME_TEXT[outcome], "exit_code": codes[outcome]}


def read_content(details: Mapping[str, Any], run_meta: Mapping[str, Any], comparison: Mapping[str, Any], run_id: str,
                 expected_digests: Mapping[str, str] | None) -> dict[str, Any]:
    """③ — 교환 묶음 내용 지문, 그다음 분기 원본을 검증하며 한 번 읽어 고객별 값을 낸다.

    반환: `bundle_digests`(분기 → 16진 또는 None), `content`(분기 → match · problem), `branches`(분기 → BranchProfit),
    `exposures`(분기 → 고객 → 처치), `history_exposures`(본선 처치 노출).
    """
    from src.orchestration import branch_invariance as bi

    records: dict[str, Mapping[str, Any]] = {}
    for strategy in ANALYZED_BRANCHES:
        record = (details.get(strategy) or {}).get("measured_economics") or {}
        if "raw_root" not in record or "bundle_root" not in record:
            raise InputError(f"{strategy} 의 분기 원본 · 묶음 경로가 기록에 없다")
        records[strategy] = record

    # ③-가 교환 묶음 — 원본을 읽기 전에(빠르다). 이 실행의 데이터 폴더 `branches/` 아래, 데이터 폴더 자신부터 링크 없이
    # (#344 3 · 4차 리뷰).
    data_root, root_why = run_data_root(run_meta, run_id)
    snapshots: dict[Path, tuple[Any, Any]] = {}
    digests: dict[str, str | None] = {}
    content: dict[str, dict[str, Any]] = {}
    for strategy, record in records.items():
        given = Path(str(record["bundle_root"]))
        if data_root is None:
            digest, why = None, root_why
        elif not _inside(given, data_root, "branches"):
            digest, why = None, "교환 묶음 경로가 이 실행의 데이터 폴더(branches/) 아래가 아니거나, 데이터 폴더부터 묶음까지 링크를 거친다"
        else:
            if given not in snapshots:
                snapshots[given] = bundle_snapshot(given)
            digest, why = snapshots[given]
        digests[strategy] = digest
        if why is None and expected_digests is not None and expected_digests.get(strategy) != digest:
            why = "교환 묶음 내용 지문이 결과 공개 전에 고정한 값(--bundle-digests)과 다르다"
        content[strategy] = {"match": why is None, "problem": why}
    shared = sorted({s for s in records for t in records if s != t and
                     Path(str(records[s]["bundle_root"])).resolve() == Path(str(records[t]["bundle_root"])).resolve()})
    out: dict[str, Any] = {"bundle_digests": digests, "bundle_shared_by": shared, "content": content,
                           "branches": {}, "exposures": {}, "history_exposures": None}
    if not all(entry["match"] for entry in content.values()):
        return out

    # ③-나 분기 원본 — B-9 와 같은 근거, 같은 한 번의 읽기.
    history_t2 = (run_meta.get("event_read_evidence") or {}).get("t2")
    history, history_exposures, why = read_history(history_t2)
    out["history_exposures"] = history_exposures
    recorded = bi.reads_in_comparison(comparison, run_id)
    for strategy, record in records.items():
        if history is None:
            content[strategy] = {"match": False, "problem": why}
            continue
        read, problem = verified_events(strategy, record, run_meta, recorded.get(strategy), history_t2, history)
        if problem is None:
            # 지문을 낸 바이트를 비공개 사본에 옮기고 그 사본을 해석한다(#344 3차 리뷰).
            with tempfile.TemporaryDirectory(prefix="ai_vs_rule-") as scratch:
                copy = Path(scratch) / "bundle"
                copied, problem = bundle_copy(Path(str(record["bundle_root"])), copy)
                if problem is None and copied != digests[strategy]:
                    problem = "교환 묶음이 지문을 낸 뒤 바뀌었다 — 해석할 바이트가 고정한 지문과 다르다"
                if problem is None:
                    bundle = load_bundle(copy)
                    problem = bundle_problem(bundle, record)
                    if problem is None:
                        out["branches"][strategy] = branch_profit(read.events, bundle)
                        out["exposures"][strategy] = read.exposures
                    del bundle
        del read
        content[strategy] = {"match": problem is None, "problem": problem}
    del history
    return out


def analyze(run_dir: Path, expected_digests: Mapping[str, str] | None = None,
            bundle_digests_path: Path | None = None) -> dict[str, Any]:
    """결과 폴더 하나를 분석한다. 모듈 설명의 순서 ①~⑥ 대로 보고, 막힌 단계 뒤는 계산하지 않는다.

    `bundle_digests_path` 는 `--out` 의 `--bundle-digests` 파일(결과 공개 전에 고정한 교환 묶음 내용 지문) — ① · ② 가
    성립한 **뒤에** 읽는다(#344 3차 리뷰). `expected_digests` 는 이미 읽은 값(시험용). `--blind` 는 둘 다 없다 — 지문을
    내기만 한다.
    """
    from src.orchestration import branch_invariance as bi

    run_dir = Path(run_dir)
    comparison = _read_json(run_dir / "strategy_comparison.json")
    run_meta = _read_json(run_dir / "run_meta.json")
    report = _read_json(run_dir / bi.RESULT_FILE)
    run_id = bind_run(comparison, run_meta, report)                                   # ①
    details = comparison.get("strategy_details") or {}
    rows = comparison.get("strategies") or []
    config_path = REPO_ROOT / "config" / "economic_config.yaml"
    result: dict[str, Any] = {
        "run_id": run_id,
        "seed": run_meta.get("seed"),
        "rule": "docs/decisions/DR-226-gate3-freeze.md H3",
        "method": {
            "unit": "고객 단위 쌍 부트스트랩 — 교환 묶음 고객 명부 N 명에서 복원 추출 N 명",
            "b": BOOTSTRAP_B, "seed": BOOTSTRAP_SEED, "chunk": BOOTSTRAP_CHUNK,
            "interval": f"{int(CI_LEVEL * 100)}% 백분위",
            "fixed_cost": "캠페인 고정비는 분기 상수 — 고객에게 나누지 않고 차이를 합계에서만 뺀다",
        },
        "economic_config_sha256": hashlib.sha256(config_path.read_bytes()).hexdigest(),
    }
    result["b9"] = b9_state(report, comparison, run_id)                                # ②
    if not result["b9"]["same"]:
        return _finish(result, "b9_unconfirmed")
    if bundle_digests_path is not None:                                                # ② 뒤 — 증거 파일 내용
        expected_digests = load_expected_digests(bundle_digests_path)

    read = read_content(details, run_meta, comparison, run_id, expected_digests)       # ③
    result["bundle_digests"] = read["bundle_digests"]
    result["bundle_digests_expected"] = dict(expected_digests) if expected_digests is not None else None
    result["bundle_shared_by"] = read["bundle_shared_by"]
    result["content"] = read["content"]
    if not all(entry["match"] for entry in read["content"].values()):
        return _finish(result, "content_mismatch")
    branches: dict[str, BranchProfit] = read["branches"]

    identity: dict[str, Any] = {}                                                      # ④
    for strategy, branch in branches.items():
        recorded_total = _recorded_profit(details, strategy)
        identity[strategy] = {
            "n_customers": len(branch.customers),
            "n_customers_with_economic_events": len(branch.per_customer),
            "fixed_cost": branch.fixed_cost,
            "per_customer_sum_minus_fixed": math.fsum(branch.per_customer.values()) - branch.fixed_cost,
            "measurement_total": branch.total,
            "recorded_total": recorded_total,
            "match": abs(residual(branch)) <= IDENTITY_TOL and abs(branch.total - recorded_total) <= IDENTITY_TOL,
        }
    comparisons: dict[str, Any] = {}
    arrays: dict[str, tuple[Any, float]] = {}
    for label, (strategy, base) in (("primary", PRIMARY), ("secondary", SECONDARY)):
        diffs, constant = paired_diffs(branches[strategy], branches[base])
        point = math.fsum(diffs.tolist()) - constant
        recorded_point = _number(_row(rows, strategy).get("incremental_profit_vs_S1"),
                                 f"{strategy} 기록된 incremental_profit_vs_S1")
        arrays[label] = (diffs, constant)
        comparisons[label] = {
            "pair": f"{strategy} − {base}",
            "metric": "incremental_profit_vs_S1 (Incremental Profit, 원)",
            "n_customers": int(len(diffs)),
            "n_customers_nonzero_diff": int((diffs != 0).sum()),
            "fixed_cost_diff": constant,
            "point": point,
            "recorded_incremental_profit_vs_S1": recorded_point,
            "point_match": abs(point - recorded_point) <= IDENTITY_TOL,
            "interval": None,
        }
    comparisons["primary"]["statistical_direction"] = None
    ok = all(v["match"] for v in identity.values()) and all(v["point_match"] for v in comparisons.values())
    result.update({"identity_ok": ok, "identity": identity, "comparisons": comparisons})
    if not ok:
        return _finish(result, "identity_mismatch")

    # ⑤ 주 비교를 막지 않는 점검
    balance = nonblocking("balance", lambda: balance_check(*load_balance_inputs(run_meta, run_id,
                                                                                read["history_exposures"], run_dir)))
    balance["uplift_interpretation"] = ("판정 가능" if balance["status"] == "checked" and balance.get("all_pass")
                                        else "판정 불가")
    balance["persona_balance"] = ("시뮬 팀 통보 필요 — 페르소나 분포(SIM-010)는 시스템 팀이 볼 수 없다. 미충족이면 uplift 해석에 "
                                  "'판정 불가'")
    result["balance"] = balance
    result["at_str_01"] = nonblocking("at_str_01", lambda: at_str_01(comparison, run_meta, run_id, read["exposures"]))
    at = result["at_str_01"]
    comparisons["secondary"]["label"] = (AT_STR_01_UNAVAILABLE if at["status"] != "checked"
                                         else SECONDARY_LABEL if at.get("met") else AT_STR_01_FAIL)

    for label, entry in comparisons.items():                                          # ⑥
        diffs, constant = arrays[label]
        started = time.perf_counter()
        lower, upper = percentile_interval(bootstrap_totals(diffs, constant))
        entry["interval"] = {"level": CI_LEVEL, "lower": lower, "upper": upper,
                             "seconds": round(time.perf_counter() - started, 2)}
        if label == "primary":
            entry["statistical_direction"] = verdict(lower, upper)

    result.update({
        "statistical_direction_label": STATISTICAL_DIRECTION,
        "roi": {s: {k: _row(rows, s).get(k) for k in ("roi", "roi_status", "roi_case", "roi_case_note")}
                for s in (PRIMARY[0], SECONDARY[0])},
        "roi_006": {s: _row(rows, s).get("guardrails") for s in (PRIMARY[0], SECONDARY[0])},
        "project_success_note": PROJECT_SUCCESS_NOTE,
        "table": [{k: row.get(k) for k in TABLE_KEYS} for row in rows],
    })
    return _finish(result, "ok")


# ── 출력 ──────────────────────────────────────────────────────────────────────────────────────────


def _yes(value: Any) -> str:
    if value is True:
        return "예"
    if value is False:
        return "아니오"
    return "판정 못 함"


def safe_run_id(value: Any) -> str:
    return value if isinstance(value, str) and RUN_ID_PATTERN.fullmatch(value) else UNKNOWN


def safe_seed(value: Any) -> str:
    return str(value) if isinstance(value, int) and not isinstance(value, bool) else UNKNOWN


def safe_b9(field: str, value: Any) -> str:
    """B-9 필드 — 허용된 상태 낱말만. `complete` 는 bool 만(1 · 0.0 같은 같음 비교를 받지 않는다)."""
    if field == "complete":
        return str(value) if isinstance(value, bool) else UNKNOWN
    if field == "result" and value is None:
        return "None"
    allowed = {"status": ("ok", "incomplete", "not_run"), "result": ("same", "differs")}[field]
    return value if isinstance(value, str) and value in allowed else UNKNOWN


def safe_code(value: Any) -> str:
    return value if isinstance(value, str) and value in REASON_CODES else UNKNOWN


def safe_digest(value: Any) -> str:
    return value if isinstance(value, str) and HEX_DIGEST.fullmatch(value) else UNKNOWN


def blind_lines(result: Mapping[str, Any]) -> list[str]:
    """금액 · 구간 · 판정을 빼고 일치 · 통과 여부만. 원 값에서 온 문자열은 허용된 것만 싣는다(#344 2차 리뷰)."""
    from src.orchestration import branch_invariance as bi

    lines = [f"run_id {safe_run_id(result.get('run_id'))} · seed {safe_seed(result.get('seed'))}"]
    b9 = result["b9"]
    problems = sorted(b9.get("evidence_problems") or {})
    shown = ",".join(p if p in bi.REQUIRED_BRANCHES else UNKNOWN for p in problems)
    lines.append(f"B-9 분기 간 대조: status={safe_b9('status', b9.get('status'))} · "
                 f"complete={safe_b9('complete', b9.get('complete'))} · result={safe_b9('result', b9.get('result'))} · "
                 f"실행 당시 근거와 대조 {'일치' if not problems else '불일치 ' + shown}")
    if result["outcome"] == "b9_unconfirmed":
        lines.append(OUTCOME_TEXT["b9_unconfirmed"])
        return lines
    for strategy in ANALYZED_BRANCHES:
        lines.append(f"교환 묶음 내용 지문 {strategy}: {safe_digest((result.get('bundle_digests') or {}).get(strategy))}")
    for strategy in ANALYZED_BRANCHES:
        entry = (result.get("content") or {}).get(strategy) or {}
        lines.append(f"교환 묶음 · 분기 원본 내용 {strategy}: {'일치' if entry.get('match') is True else '불일치'}")
    if result["outcome"] == "content_mismatch":
        lines.append(OUTCOME_TEXT["content_mismatch"])
        return lines
    for strategy in ANALYZED_BRANCHES:
        entry = (result.get("identity") or {}).get(strategy) or {}
        lines.append(f"identity {strategy}: {'일치' if entry.get('match') is True else '불일치'} "
                     f"(고객 {safe_seed(entry.get('n_customers'))}명 중 경제 이벤트 "
                     f"{safe_seed(entry.get('n_customers_with_economic_events'))}명)")
    for label in ("primary", "secondary"):
        entry = (result.get("comparisons") or {}).get(label) or {}
        lines.append(f"점추정 {'S5 − S1' if label == 'primary' else 'S6 − S1'} = 기록된 incremental_profit_vs_S1: "
                     f"{'일치' if entry.get('point_match') is True else '불일치'} · 차이 있는 고객 "
                     f"{safe_seed(entry.get('n_customers_nonzero_diff'))}명")
    if result["outcome"] == "identity_mismatch":
        lines.append(OUTCOME_TEXT["identity_mismatch"])
        return lines
    balance = result["balance"]
    if balance.get("status") == "checked":
        passed = sum(1 for row in balance["rows"] if row.get("pass") is True)
        counts = " ".join(f"{arm}={safe_seed(balance['arm_counts'].get(arm))}" for arm in REQUIRED_ARMS)
        absent = " ".join(f"{arm}={safe_seed(balance['without_features_by_arm'].get(arm))}" for arm in REQUIRED_ARMS)
        lines.append(f"Balance Check: {passed}/{len(balance['rows'])} 통과 · 팔(Feature 있는 고객) {counts} · "
                     f"Feature 행 없는 고객 {absent}")
    else:
        lines.append(f"Balance Check: {UNKNOWN}({safe_code(balance.get('reason_code'))}) — uplift 해석 판정 불가")
    at = result["at_str_01"]
    if at.get("status") == "checked":
        lines.append(f"AT-STR-01: 대상 일치 {_yes(at.get('same_targets'))} · 계획 비용 ≤ C_rule "
                     f"{_yes(at.get('planned_within_c_rule'))} · 실행 기록과 같은 판정 {_yes(at.get('matches_record'))} → "
                     f"{'충족' if at.get('met') is True else '미충족'}")
    else:
        lines.append(f"AT-STR-01: {UNKNOWN}({safe_code(at.get('reason_code'))}) — 보조 비교 해석 불가")
    for label in ("primary", "secondary"):
        entry = (result.get("comparisons") or {}).get(label) or {}
        if entry.get("interval"):
            lines.append(f"  {'S5 − S1' if label == 'primary' else 'S6 − S1'} 부트스트랩 B={BOOTSTRAP_B} 계산함 — "
                         "구간 · 판정은 출력하지 않는다")
    lines.append("분석 완료 — 수치는 출력하지 않았다")
    return lines


def _jsonable(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def _main_blind(run_dir: Path) -> int:
    """blind — 어떤 오류도 데이터에 달린 문장 · traceback · 경고 없이 고정 문구와 종료 코드만 낸다(#344 리뷰)."""
    lines: list[str] | None = None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            result = analyze(run_dir)
            code = int(result["exit_code"])
            lines = blind_lines(result)
    except Exception:  # noqa: BLE001 — 세부(원 값이 들어 있을 수 있다)를 내보내지 않는 것이 이 모드의 계약이다
        code, lines = EXIT_INPUT, None
    if lines is not None:
        print("\n".join(lines))
    if code != EXIT_OK:
        print(BLIND_MESSAGES[code], file=sys.stderr)
    return code


def build_parser() -> argparse.ArgumentParser:
    """명령 인자. 규칙 상수(B · seed · 신뢰수준 · 비교 쌍 · SMD 기준)는 인자로 받지 않는다(HOLD-002).

    `--bundle-digests` 는 규칙이 아니라 **증거 입력**이다 — 결과 공개 전에 `--blind` 로 고정한 교환 묶음 내용 지문을
    공식 분석이 대조하는 데 쓴다. 판정 기준을 바꾸지 못한다.
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("run_dir", type=Path, help="실행 결과 폴더(strategy_comparison.json · run_meta.json · branch_invariance.json)")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path, help="분석 결과 JSON 경로 — --bundle-digests 가 함께 있어야 한다")
    mode.add_argument("--blind", action="store_true", help="수치 없이 일치 · 통과 여부와 교환 묶음 내용 지문만 출력하고 파일을 쓰지 않는다")
    parser.add_argument("--bundle-digests", type=Path,
                        help='--out 전용 증거 입력 — 결과 공개 전에 --blind 로 고정한 {"S1": hex, "S5": hex, "S6": hex}')
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.blind:
        if args.bundle_digests is not None:
            parser.error("--bundle-digests 는 --out 과만 쓴다")
        return _main_blind(args.run_dir)
    if args.bundle_digests is None:
        print("입력 오류 — --out 에는 --bundle-digests 가 필요하다(결과 공개 전 --blind 로 고정한 교환 묶음 내용 지문)",
              file=sys.stderr)
        return EXIT_INPUT
    try:
        result = analyze(args.run_dir, bundle_digests_path=args.bundle_digests)
    except InputError as error:
        print(f"입력 오류 — {error}", file=sys.stderr)
        return EXIT_INPUT
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(_jsonable(result), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if result["outcome"] == "ok":
        primary = result["comparisons"]["primary"]
        print(f"{STATISTICAL_DIRECTION}({primary['pair']}): {primary['statistical_direction']}")
        print(f"ROI-006 점검({PRIMARY[0]}): roi_case={result['roi'][PRIMARY[0]].get('roi_case')} · "
              f"guardrails={json.dumps(result['roi_006'][PRIMARY[0]], ensure_ascii=False)}")
        print(PROJECT_SUCCESS_NOTE)
    else:
        print(f"판정 없음 — {result['outcome_text']}")
    print(f"→ {args.out}")
    return int(result["exit_code"])


if __name__ == "__main__":
    sys.exit(main())
