"""S8 사후 진단 리포트 CLI — Final Holdout 을 `DR-S8-scoring-metrics` 의 규칙대로 채점한다.

    python -m src.diagnostics.report --ground-truth DIR --results DIR --out JSON --results-commit SHA
                                     [--assignments DIR] [--allow-unsealed]

무엇을 재는가 (DR-S8 M1 ~ M6 — 결과 전에 고정했고, 여기에 지표 · 부분집합 · eps 를 더하지 않는다, V6)

- **채점 대상(X4)** — ``--results`` 의 실행 기록(``run_meta.json``)이 남긴 분기(무작위 배정 1 + 전략 분기)만. 분기마다 배정 파일의
  배정 시각 · 배정 내용으로 연결 키(`src.measurement.branch_key.assignment_key`)를 계산해 참 효과 파일과 잇는다.
  키 하나에 참 효과 파일이 **정확히 하나**일 때만 채점한다. 분기 목록에 없는 참 효과 파일은 채점하지 않고 이름만 적는다.
- **PEHE · corr · 4분면(M1 · M2 · M4 · M5)** — 그 파일의 채점 고객 전원, 팔마다. 배정 팔로 거르지 않는다.
- **Qini · oracle · 달성률(M3)** — 무작위 배정(RCT) 분기에서만, ``assigned ∈ {팔, T0}`` 고객으로. 전략 분기에는 내지 않는다.
- **Sleeping Dog 타게팅 비율(M6)** — 전략 분기마다. 사후 진단 전용이고 판정에 쓰지 않는다.
- **제외(X1 ~ X3)** — 창 안 재배정으로 관측이 끊긴 행은 빼고 센다(0 이 아니면 경고). 파일의 τ 가 잠재결과와 어긋나면 그 파일은
  ``invalid``. τ̂ 가 없는 고객은 0 으로 채우지 않고 빼며, 그 팔 모집단의 1% 를 넘으면 그 팔은 ``partial`` 이다.
- **공개 단위(V4)** — 집계값만 쓴다. 고객별 τ · 고객별 참 4분면 · 숨은 반응 유형은 리포트에 넣지 않는다.

실행 가드 (DR-142 · DR-S8 V1)

- **GATE 1** — ``config/gate1_lock.yaml`` 에 ``simulator_commit`` 이 기록돼 있고, 시뮬레이터 소유 항목(``owner_part: simulator``)이
  하나 이상 있으며 **전부 ``LOCKED``** 여야 한다. S8 이 GATE 1 에 거는 조건은 "채점을 본 뒤 시뮬레이터를 고칠 수 없다" 이다 —
  측정 · 경제 규칙처럼 시뮬레이터 밖의 항목이 남아 부분 봉인(``PARTIAL_FREEZE``)인 것은 이 조건을 깨지 않는다
  (DR-S8 「구현 반영」 리드 결정 5, 2026-12-08 — DR-142 의 "선언 전체" 조건을 이 조건으로 바꿨다).
- **GATE 2** — ``config/gate2_lock.yaml`` 의 봉인 기록(``gate: GATE_2`` · ``locked_at`` · ``locked_by``). 지문 대조는 따로
  ``python -m src.orchestration.gate2_lock verify`` 가 한다(이 모듈은 실행 루프를 import 하지 않는다).
- **GATE 4** — ``--results-commit`` 이 가리키는 커밋이 있고, 지금 체크아웃의 조상이며, 그 커밋에 Final Holdout 기록
  (``docs/decisions/DR-226-gate3-freeze.md``)이 있어야 한다. 리포트에 그 해시를 싣는다.
- 하나라도 맞지 않으면 종료 코드 ``EXIT_REFUSED`` 로 거부하고 사유를 출력한다.
- ``--allow-unsealed`` 는 **합성 데이터 시험 전용**이다. 이때도 저장소의 실제 ``data/ground_truth/`` · ``results/`` 아래 경로는 거부한다.

이 리포트는 orchestration 이 부르지 않는다. 리포트 생성 단계에서 독립 실행한다.
결과를 모델·전략 개선에 쓰지 않는다 (`src/diagnostics/AGENTS.md`).
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
GATE1_LOCK = REPO_ROOT / "config" / "gate1_lock.yaml"
GATE2_LOCK = REPO_ROOT / "config" / "gate2_lock.yaml"
#: GATE 4 결과가 커밋됐다는 근거로 그 커밋에 있어야 하는 기록(DR-S8 V1).
GATE4_RECORD = "docs/decisions/DR-226-gate3-freeze.md"
REAL_GROUND_TRUTH = REPO_ROOT / "data" / "ground_truth"
REAL_RESULTS = REPO_ROOT / "results"
DECISION_RECORD = "docs/decisions/DR-S8-scoring-metrics.md"

EXIT_OK = 0
EXIT_REFUSED = 3
EXIT_INPUT_ERROR = 4

ARMS = ("T1", "T2", "T3", "T4")
CONTROL_ARM = "T0"
#: 4분면 예측 경계 — 0 으로 고정한다(DR-S8 M5). 다른 값은 리포트에 싣지 않는다.
QUADRANT_EPS = 0.0
#: τ̂ 누락이 그 팔 모집단의 이 비율을 넘으면 그 팔은 partial 이다(DR-S8 X3).
TAU_HAT_MISSING_LIMIT = 0.01

#: Ground truth 한 줄(고객 1명)의 키 — ``docs/simulator_api.md`` 「참 효과 기록 형식」 이 정본이다(#167).
#:   outcomes[팔][purchased|…], tau_purchase[팔] (선택), supersedes (창 안 재배정)
GT_KEYS: dict[str, str] = {
    "customer_id": "customer_id",
    "assigned": "assigned",
    "outcomes": "outcomes",
    "purchased": "purchased",
    "tau": "tau_purchase",
}

#: 고객별 τ̂ 파일 — ``<results>/cate.jsonl`` 또는 ``cate.csv``, 열 ``customer_id`` · ``t0`` · ``cate_T1`` … ``cate_T4``(DR-S8 결정 1).
CATE_FILES = ("cate.jsonl", "cate.csv")
CATE_KEYS: dict[str, str] = {"customer_id": "customer_id", "t0": "t0", "arm_prefix": "cate_"}

#: 분기 종류 — 배정 파일의 ``kind`` 를 채점의 두 갈래로 옮긴다(DR-S8 결정 2).
BRANCH_KINDS = {"exploration_rct": "rct", "strategy_branch": "strategy"}

#: ``po-<world_id>-<배정 시각 ms>-<배정 전 상태 digest>-<배정 digest>``. 묶음 이름(``world`` · ``t0`` · ``state`` ·
#: ``assignment``)은 시뮬레이터 쪽 시험(`tests/test_simulator_branch_key.py`)이 파일 이름을 읽을 때도 쓴다 — 바꾸지 않는다.
PO_NAME = re.compile(r"^po-(?P<world>W-[^-]+|[^-]+)-(?P<t0>[^-]+)-(?P<state>[^-]+)-(?P<assignment>.+)$")


class InputError(Exception):
    """입력 파일이 없거나 형식이 맞지 않는다."""


# ---------------------------------------------------------------------------
# 봉인 가드
# ---------------------------------------------------------------------------

def _load_yaml(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    if not path.is_file():
        return None, f"기록이 없다: {path}"
    try:
        import yaml
    except ImportError:
        return None, "BLOCKED: PyYAML 미설치 — 봉인 기록을 읽을 수 없다"
    try:
        record = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        return None, f"기록을 읽지 못했다: {exc}"
    if not isinstance(record, dict):
        return None, "기록의 형식이 맞지 않는다"
    return record, None


def gate1_status(lock_path: Path = GATE1_LOCK, results_commit: str | None = None) -> dict[str, Any]:
    """S8 이 GATE 1 에 거는 조건 — 시뮬레이터를 더 고칠 수 없는가.

    ``simulator_commit`` 이 기록돼 있고, 시뮬레이터 소유 항목이 하나 이상 있으며 전부 ``LOCKED`` 여야 한다.
    전체 선언(``declaration``)은 그대로 싣는다 — 시뮬레이터 밖의 항목 때문에 부분 봉인이어도 이 조건은 성립할 수 있다.
    ``simulator_unchanged`` 는 실행 허가에 쓰지 않고 리포트에 싣는 대조다(`simulator_unchanged`).
    """
    record, problem = _load_yaml(lock_path)
    if record is None:
        return {"sealed": False, "reasons": [f"GATE 1: {problem}"],
                "simulator_unchanged": simulator_unchanged(None, results_commit)}
    reasons: list[str] = []
    if not record.get("simulator_commit"):
        reasons.append("GATE 1: simulator_commit 미기록")
    items = [item for item in record.get("items") or [] if isinstance(item, dict)]
    owned = [item for item in items if item.get("owner_part") == "simulator"]
    if not owned:
        reasons.append("GATE 1: 시뮬레이터 소유 항목이 기록에 없다")
    open_items = [str(item.get("item")) for item in owned if item.get("status") != "LOCKED"]
    if open_items:
        reasons.append(f"GATE 1: 시뮬레이터 소유 항목이 LOCKED 가 아니다 — {', '.join(open_items)}")
    return {"sealed": not reasons, "reasons": reasons,
            "declaration": record.get("declaration"),
            "simulator_commit": record.get("simulator_commit"),
            "simulator_items_locked": sorted(str(item.get("item")) for item in owned if item.get("status") == "LOCKED"),
            "simulator_unchanged": simulator_unchanged(record.get("simulator_commit"), results_commit)}


def gate2_status(lock_path: Path = GATE2_LOCK) -> dict[str, Any]:
    """GATE 2 봉인 기록(`config/gate2_lock.yaml`)이 있는가. 지문 대조는 ``gate2_lock verify`` 의 일이다."""
    record, problem = _load_yaml(lock_path)
    if record is None:
        return {"sealed": False, "reasons": [f"GATE 2: {problem}"]}
    reasons: list[str] = []
    if record.get("gate") != "GATE_2":
        reasons.append(f"GATE 2: 기록의 gate 가 GATE_2 가 아니다({record.get('gate')!r})")
    for field in ("locked_at", "locked_by"):
        if not record.get(field):
            reasons.append(f"GATE 2: {field} 미기록")
    return {"sealed": not reasons, "reasons": reasons,
            "locked_at": record.get("locked_at"), "locked_by": record.get("locked_by"),
            "note": "지문 대조는 python -m src.orchestration.gate2_lock verify 로 따로 한다"}


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, timeout=60)


#: 봉인 뒤 바뀌면 안 되는 시뮬레이터 쪽 경로 — 봉인 기록의 정본이 가리키는 둘(`config/gate1_lock.yaml` 의 설명).
SIMULATOR_PATHS = ("src/simulator", "config/simulator_config.yaml")
_COMMIT = re.compile(r"[0-9a-fA-F]{7,40}")


def simulator_unchanged(simulator_commit: Any, results_commit: Any) -> dict[str, Any]:
    """봉인 때의 시뮬레이터 커밋과 Final Holdout 결과 커밋 사이에 시뮬레이터 코드 · 설정이 그대로인가(#385 리뷰 제안).

    봉인 기록의 ``verify()`` 는 설정 해시만 대조한다. 이 대조는 「결과가 봉인한 그 시뮬레이터에서 나왔는가」에 직접 답한다.
    실행 허가에는 쓰지 않는다 — 리포트의 ``gate1`` 칸에 싣고, 바뀐 파일이 있으면 경고로 올린다. 대조하지 못하면 그렇게 적는다.
    """
    paths = list(SIMULATOR_PATHS)
    pair = [str(simulator_commit or ""), str(results_commit or "")]
    if not all(_COMMIT.fullmatch(c) for c in pair):
        return {"status": "not_checked", "paths": paths, "reason": "simulator_commit 또는 --results-commit 이 없거나 커밋 해시 모양이 아니다"}
    try:
        diff = _git("diff", "--name-only", pair[0], pair[1], "--", *paths)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"status": "not_checked", "paths": paths, "reason": f"git 으로 확인하지 못했다 — {exc}"}
    if diff.returncode != 0:
        return {"status": "not_checked", "paths": paths, "reason": "두 커밋을 견주지 못했다 — 이 저장소에 없는 커밋일 수 있다"}
    changed = sorted(line.strip() for line in diff.stdout.splitlines() if line.strip())
    return {"status": "changed" if changed else "unchanged", "from": pair[0], "to": pair[1], "paths": paths, "changed": changed}


def gate4_status(results_commit: str | None) -> dict[str, Any]:
    """Final Holdout 결과가 커밋된 뒤인가(DR-S8 V1) — 그 커밋이 있고, 지금 체크아웃의 조상이고, GATE 4 기록을 담고 있는가."""
    if not results_commit:
        return {"sealed": False, "results_commit": None,
                "reasons": ["GATE 4: --results-commit 이 없다 — Final Holdout 결과를 커밋한 해시를 준다"]}
    if not re.fullmatch(r"[0-9a-fA-F]{7,40}", results_commit):
        return {"sealed": False, "results_commit": results_commit, "reasons": ["GATE 4: --results-commit 이 커밋 해시 모양이 아니다"]}
    try:
        full = _git("rev-parse", "--verify", f"{results_commit}^{{commit}}")
        if full.returncode != 0:
            return {"sealed": False, "results_commit": results_commit, "reasons": ["GATE 4: 그 커밋이 이 저장소에 없다"]}
        sha = full.stdout.strip()
        reasons: list[str] = []
        if _git("merge-base", "--is-ancestor", sha, "HEAD").returncode != 0:
            reasons.append("GATE 4: 그 커밋이 지금 체크아웃(HEAD)의 조상이 아니다")
        if _git("cat-file", "-e", f"{sha}:{GATE4_RECORD}").returncode != 0:
            reasons.append(f"GATE 4: 그 커밋에 Final Holdout 기록({GATE4_RECORD})이 없다")
    except (OSError, subprocess.SubprocessError) as exc:
        return {"sealed": False, "results_commit": results_commit, "reasons": [f"GATE 4: git 으로 확인하지 못했다 — {exc}"]}
    return {"sealed": not reasons, "results_commit": sha, "reasons": reasons, "record": GATE4_RECORD}


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def guard(ground_truth: Path, results: Path, allow_unsealed: bool, results_commit: str | None = None,
          lock_path: Path = GATE1_LOCK, gate2_lock: Path = GATE2_LOCK) -> dict[str, Any]:
    """실행 허가 판정. ``allowed`` 가 False 면 실행하지 않는다."""
    g1 = gate1_status(lock_path, results_commit)
    g2 = gate2_status(gate2_lock)
    g4 = gate4_status(results_commit)
    sealed = g1["sealed"] and g2["sealed"] and g4["sealed"]
    out = {"gate1": g1, "gate2": g2, "gate4": g4, "sealed": sealed, "allow_unsealed": allow_unsealed}
    if sealed:
        return {**out, "allowed": True, "reasons": []}
    if not allow_unsealed:
        return {**out, "allowed": False, "reasons": g1["reasons"] + g2["reasons"] + g4["reasons"]}
    real = [str(p) for p, root in ((ground_truth, REAL_GROUND_TRUTH), (results, REAL_RESULTS))
            if _inside(p, root)]
    if real:
        return {**out, "allowed": False,
                "reasons": [f"--allow-unsealed 는 합성 데이터 전용이다 — 실제 경로 거부: {real}"]}
    return {**out, "allowed": True,
            "reasons": ["미봉인 상태에서 --allow-unsealed 로 실행 — 합성 데이터 시험 전용"]}


# ---------------------------------------------------------------------------
# 입력
# ---------------------------------------------------------------------------

def _read_json(path: Path) -> dict[str, Any]:
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise InputError(f"{path}: 읽지 못했다 ({exc})") from exc
    except ValueError as exc:
        raise InputError(f"{path}: JSON 이 아니다 ({exc})") from exc
    if not isinstance(body, dict):
        raise InputError(f"{path}: 객체가 아니다")
    return body


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError as exc:
                raise InputError(f"{path}:{lineno}: JSON 이 아니다 ({exc})") from exc
            if not isinstance(row, dict):
                raise InputError(f"{path}:{lineno}: 객체가 아니다")
            rows.append(row)
    return rows


def _instant(text: Any, where: str) -> Any:
    """시각 글자 → 시간대 있는 datetime. 같은 순간이면 표기가 달라도 같다."""
    from src.measurement import timeparse

    if not isinstance(text, str):
        raise InputError(f"{where}: 시각이 문자열이 아니다({text!r})")
    try:
        moment = timeparse.parse_datetime(text)
    except ValueError as exc:
        raise InputError(f"{where}: 시각을 읽지 못했다({text!r})") from exc
    if moment.tzinfo is None:
        raise InputError(f"{where}: 시각에 시간대가 없다({text!r})")
    return moment


def ground_truth_files(root: Path) -> list[Path]:
    """``root`` 또는 ``root/simulator`` 의 ``po-*.jsonl``."""
    files = sorted(root.glob("po-*.jsonl")) or sorted((root / "simulator").glob("po-*.jsonl"))
    if not files:
        raise InputError(f"ground truth 파일(po-*.jsonl)이 없다: {root}")
    return files


def file_key(path: Path) -> str | None:
    """참 효과 파일 이름에서 연결 키(``<배정 시각 ms>-<배정 digest>``)를 뽑는다. 이름이 형식에 맞지 않으면 None."""
    match = PO_NAME.match(path.stem)
    return f"{match.group('t0')}-{match.group('assignment')}" if match else None


def load_branches(results: Path, assignments_dir: Path | None = None) -> dict[str, Any]:
    """실행 기록이 남긴 분기 목록 — 분기마다 종류 · 전략 ID · 배정 시각 · 연결 키 · 배정 수(DR-S8 결정 2).

    배정 파일의 위치는 ``run_meta.json`` 의 ``assignment_files`` 에 있다. 그 경로가 이 기기에 없으면 ``assignments_dir``
    아래의 같은 이름(무작위 배정은 파일 이름, 전략은 ``strategies/<ID>.json``)을 읽는다.
    """
    from src.measurement import branch_key

    meta = _read_json(results / "run_meta.json")
    recorded = meta.get("assignment_files")
    if not isinstance(recorded, Mapping):
        raise InputError(f"{results / 'run_meta.json'}: assignment_files 가 없다 — 분기 목록을 만들 수 없다")
    wanted: list[tuple[str | None, str, str]] = []      # (전략 ID, 기록된 경로, assignments_dir 아래의 상대 이름)
    if recorded.get("rct"):
        wanted.append((None, str(recorded["rct"]), Path(str(recorded["rct"])).name))
    strategies = recorded.get("strategies")
    for sid in sorted(strategies) if isinstance(strategies, Mapping) else []:
        wanted.append((str(sid), str(strategies[sid]), f"strategies/{Path(str(strategies[sid])).name}"))
    if not wanted:
        raise InputError(f"{results / 'run_meta.json'}: assignment_files 에 분기가 없다")
    branches: list[dict[str, Any]] = []
    for sid, path_text, relative in wanted:
        path = Path(path_text)
        if not path.is_file() and assignments_dir is not None:
            path = assignments_dir / relative
        if not path.is_file():
            raise InputError(f"배정 파일이 없다: {path_text} (--assignments 로 배정 폴더를 준다)")
        record = _read_json(path)
        kind = BRANCH_KINDS.get(str(record.get("kind")))
        if kind is None:
            raise InputError(f"{path}: 분기 종류를 모른다(kind={record.get('kind')!r})")
        assignments = record.get("assignments")
        if not isinstance(assignments, Mapping):
            raise InputError(f"{path}: assignments 가 없다")
        at = _instant(record.get("assigned_at"), str(path))
        try:
            key = branch_key.assignment_key(at, assignments)
        except (TypeError, ValueError) as exc:
            raise InputError(f"{path}: 연결 키를 계산하지 못했다 ({exc})") from exc
        branches.append({"kind": kind, "strategy_id": sid if kind == "strategy" else None,
                         "assigned_at": record.get("assigned_at"), "at": at, "key": key,
                         "n_assigned": len(assignments), "assignment_file": path.name})
    return {"run_id": meta.get("run_id"), "branches": branches}


def parse_truth_row(row: Mapping[str, Any], keys: Mapping[str, str] = GT_KEYS) -> dict[str, Any]:
    """고객 1명 → {customer_id, assigned, y[팔], tau[팔], tau_source, tau_mismatch}.

    τ 는 **잠재 구매 여부의 차** Y(t) − Y(T0) 로 유도한다(§14 Qini 결과변수 = Retention).
    파일에 τ 가 있으면 대조만 하고, 결과(outcomes)가 없을 때만 그것을 쓴다.
    """
    try:
        cid = str(row[keys["customer_id"]])
        assigned = str(row[keys["assigned"]])
    except KeyError as exc:
        raise InputError(f"ground truth 행에 키가 없다: {exc} (GT_KEYS 확인)") from exc
    outcomes = row.get(keys["outcomes"])
    file_tau = row.get(keys["tau"]) or {}
    y: dict[str, int] = {}
    if isinstance(outcomes, Mapping):
        for arm, outcome in outcomes.items():
            if isinstance(outcome, Mapping) and keys["purchased"] in outcome:
                y[str(arm)] = int(bool(outcome[keys["purchased"]]))
    tau: dict[str, float] = {}
    mismatch: list[str] = []
    source = "outcomes"
    if CONTROL_ARM in y:
        for arm in ARMS:
            if arm in y:
                tau[arm] = float(y[arm] - y[CONTROL_ARM])
                if arm in file_tau and float(file_tau[arm]) != tau[arm]:
                    mismatch.append(arm)
    elif isinstance(file_tau, Mapping) and file_tau:
        source = "file_tau"
        tau = {str(a): float(v) for a, v in file_tau.items() if str(a) in ARMS}
    return {"customer_id": cid, "assigned": assigned, "y": y, "tau": tau,
            "tau_source": source, "tau_mismatch": mismatch}


def load_cate(results: Path, keys: Mapping[str, str] = CATE_KEYS) -> list[dict[str, Any]] | None:
    """고객별 τ̂ 의 줄 — 없으면 None. 줄마다 {customer_id, t0(있으면), 팔: 값}."""
    prefix = keys["arm_prefix"]
    for name in CATE_FILES:
        path = results / name
        if not path.is_file():
            continue
        if name.endswith(".jsonl"):
            rows = _read_jsonl(path)
        else:
            with path.open(encoding="utf-8", newline="") as fh:
                rows = list(csv.DictReader(fh))
        out: list[dict[str, Any]] = []
        for lineno, row in enumerate(rows, 1):
            if keys["customer_id"] not in row:
                raise InputError(f"{path}:{lineno}: customer_id 가 없다")
            try:
                values = {arm: float(row[prefix + arm]) for arm in ARMS if row.get(prefix + arm) not in (None, "")}
            except (TypeError, ValueError) as exc:
                raise InputError(f"{path}:{lineno}: τ̂ 가 숫자가 아니다 ({exc})") from exc
            out.append({"customer_id": str(row[keys["customer_id"]]), "t0": row.get(keys["t0"]) or None, "values": values})
        return out
    return None


def cate_at(cate: Sequence[Mapping[str, Any]], at: Any, source: str) -> dict[str, dict[str, float]]:
    """배정 시각 ``at`` 의 τ̂ — 줄에 ``t0`` 가 있으면 같은 순간의 줄만, 없으면(옛 형식) 전부.

    같은 고객이 그 시각에 두 번 나오면 어느 값을 쓸지 정할 수 없다 — 입력 오류로 멈춘다.
    """
    picked: dict[str, dict[str, float]] = {}
    cache: dict[str, Any] = {}
    for row in cate:
        t0 = row.get("t0")
        if t0 is not None:
            if t0 not in cache:
                cache[t0] = _instant(t0, source)
            if cache[t0] != at:
                continue
        cid = row["customer_id"]
        if cid in picked:
            raise InputError(f"{source}: 같은 시각에 고객 {cid} 의 τ̂ 가 두 줄이다")
        picked[cid] = dict(row["values"])
    return picked


# ---------------------------------------------------------------------------
# 채점
# ---------------------------------------------------------------------------

def _superseded(files: Sequence[Path]) -> set[tuple[str, str]]:
    """창 안 재배정으로 관측이 끊긴 행 — (끊긴 배정의 파일 이름, 고객). 나중 파일의 ``supersedes`` 가 가리킨다(#167).

    고객 ID 와 배정 시각은 world · 스냅샷 분기 사이에서 겹치므로 파일 이름까지 맞아야 센다.
    """
    cut: set[tuple[str, str]] = set()
    for path in files:
        for row in _read_jsonl(path):
            prior = row.get("supersedes")
            if isinstance(prior, Mapping) and prior.get("file"):
                cut.add((str(prior["file"]), str(row.get(GT_KEYS["customer_id"]))))
    return cut


def _with_superseded(blocks: list[dict[str, Any]], files: Sequence[Path]) -> list[dict[str, Any]]:
    """파일마다 끊긴 행 수(``superseded_rows``)를 블록에 싣는다 — 세기만 한다. 시뮬레이터 쪽 시험이 참 효과 파일의
    ``supersedes`` 표시를 이 함수로 확인한다(#167). 채점에서 빼는 것은 `score_branch` 가 한다(X1)."""
    cut = _superseded(files)
    for block, path in zip(blocks, files):
        block["superseded_rows"] = sum(
            1 for row in _read_jsonl(path) if (path.stem, str(row.get(GT_KEYS["customer_id"]))) in cut
        )
    return blocks


def score_branch(branch: Mapping[str, Any], path: Path, cate: Sequence[Mapping[str, Any]] | None,
                 cut: set[tuple[str, str]]) -> dict[str, Any]:
    """분기 하나를 그 참 효과 파일로 채점한다 — 집계값만 돌려준다(V4)."""
    from src.diagnostics import scoring

    parsed_all = [parse_truth_row(row) for row in _read_jsonl(path)]
    block: dict[str, Any] = {"file": path.name, "n_rows": len(parsed_all),
                             "tau_source": sorted({p["tau_source"] for p in parsed_all})}
    mismatch = sum(1 for p in parsed_all if p["tau_mismatch"])
    block["tau_file_mismatch"] = mismatch
    if mismatch:
        # X2 — 잠재결과와 τ 가 어긋나면 참값 자체가 의심스럽다. 그 파일은 채점하지 않는다.
        return {**block, "status": "invalid",
                "reason": f"파일의 τ 가 잠재결과와 어긋나는 행이 {mismatch}건 — 이 파일은 채점하지 않는다(X2)"}
    # X1 — 창 안 재배정으로 관측이 끊긴 행은 뺀다. 지금 오케스트레이션에서는 0 이어야 한다.
    parsed = [p for p in parsed_all if (path.stem, p["customer_id"]) not in cut]
    block["superseded_rows"] = len(parsed_all) - len(parsed)
    block["n_scored"] = len(parsed)
    tau_hat = None if cate is None else cate_at(cate, branch["at"], "cate")
    block["arms"] = {}
    for arm in ARMS:
        pop = [p for p in parsed if arm in p["tau"]]
        if not pop:
            block["arms"][arm] = {"status": "not_run", "reason": "이 팔의 잠재결과가 있는 고객이 없다"}
            continue
        arm_block: dict[str, Any] = {"n": len(pop)}
        qini_pop = [p for p in pop if p["assigned"] in (arm, CONTROL_ARM) and p["assigned"] in p["y"]]
        if branch["kind"] != "rct":
            arm_block["qini"] = {"status": "not_applicable",
                                 "reason": "전략 분기 — 배정이 무작위가 아니라 Qini 를 내지 않는다(M3)"}
        if tau_hat is None:
            arm_block.update(status="partial", reason="필요한 산출물: 고객별 τ̂ (cate.jsonl / cate.csv) — 결과에 없다")
            if branch["kind"] == "rct":
                arm_block["qini"] = _qini(scoring, qini_pop, arm, None)
            block["arms"][arm] = arm_block
            continue
        have = [p for p in pop if arm in tau_hat.get(p["customer_id"], {})]
        missing = len(pop) - len(have)
        arm_block["tau_hat_missing"] = missing
        if not have:
            arm_block.update(status="partial", reason=f"τ̂ 에 {arm} 값이 있는 고객이 없다")
            block["arms"][arm] = arm_block
            continue
        hat = [tau_hat[p["customer_id"]][arm] for p in have]
        true = [p["tau"][arm] for p in have]
        quads = [scoring.quadrant_of(p["y"][arm], p["y"][CONTROL_ARM]) for p in have]
        arm_block["n_scored"] = len(have)
        arm_block["pehe"] = scoring.pehe_summary(hat, true)
        arm_block["corr_tau"] = scoring.corr_tau(hat, true)
        arm_block["quadrant_confusion"] = scoring.quadrant_confusion(hat, quads, QUADRANT_EPS)
        if branch["kind"] == "rct":
            arm_block["qini"] = _qini(scoring, [p for p in qini_pop if arm in tau_hat.get(p["customer_id"], {})], arm, tau_hat)
        if missing / len(pop) > TAU_HAT_MISSING_LIMIT:
            # X3 — 누락 고객을 0 으로 채우지 않는다. 1% 를 넘으면 그 팔은 partial.
            arm_block.update(status="partial",
                             reason=f"τ̂ 누락 {missing}명 — 이 팔 모집단 {len(pop)}명의 {TAU_HAT_MISSING_LIMIT:.0%} 를 넘는다(X3)")
        else:
            arm_block.update(status="ok", reason=None)
        block["arms"][arm] = arm_block
    if branch["kind"] == "strategy":
        block["sleeping_dog_targeting"] = _sleeping_dog(scoring, parsed)
    block["status"] = "ok"
    block["reason"] = None
    return block


def _qini(scoring: Any, pop: Sequence[Mapping[str, Any]], arm: str,
          tau_hat: Mapping[str, Mapping[str, float]] | None) -> dict[str, Any]:
    """무작위 배정 분기의 Qini — 같은 관측 (W, Y) 위에서 정렬 기준만 τ̂ · τ (DR-142 안 A · DR-S8 M3)."""
    w = [1 if p["assigned"] == arm else 0 for p in pop]
    out: dict[str, Any] = {"n": len(pop), "n_treated": sum(w)}
    if not pop or sum(w) == 0 or sum(w) == len(w):
        return {**out, "status": "not_run", "reason": "처치군 또는 대조군이 비었다 — Qini 불가"}
    y_obs = [p["y"][p["assigned"]] for p in pop]
    true = [p["tau"][arm] for p in pop]
    oracle = scoring.qini_oracle(true, w, y_obs)
    if tau_hat is None:
        return {**out, "status": "partial", "reason": "τ̂ 가 없어 oracle 만 냈다", "oracle": oracle}
    hat = [tau_hat[p["customer_id"]][arm] for p in pop]
    model = scoring.qini_coefficient(hat, w, y_obs)
    return {**out, "status": "ok", "reason": None, "model": model, "oracle": oracle,
            "attainment": scoring.qini_attainment(model, oracle)}


def _sleeping_dog(scoring: Any, parsed: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """전략 분기의 Sleeping Dog 타게팅 비율(M6). 다섯 팔의 잠재결과가 다 있는 고객만 센다."""
    pop = [p for p in parsed if CONTROL_ARM in p["y"] and all(arm in p["y"] for arm in ARMS)
           and (p["assigned"] == CONTROL_ARM or p["assigned"] in ARMS)]
    dropped = len(parsed) - len(pop)
    if not pop:
        return {"status": "not_run", "reason": "다섯 팔의 잠재결과가 다 있는 고객이 없다", "n_dropped": dropped}
    assigned = [p["assigned"] for p in pop]
    quads = [{arm: scoring.quadrant_of(p["y"][arm], p["y"][CONTROL_ARM]) for arm in ARMS} for p in pop]
    result = scoring.sleeping_dog_targeting(assigned, quads, CONTROL_ARM)
    use = "사후 진단 전용 — 판정에 쓰지 않는다(DR-S8 M6 · 리드 결정 4)"
    if result.pop("not_applicable", False):
        # 대상만 있고 팔이 하나 — 기준이 관측과 같은 값이라 견줄 것이 없다. 비율 · p 값을 싣지 않는다(#385 리뷰)
        return {"status": "not_applicable", **result, "n_dropped": dropped, "use": use}
    note = None
    if all(a != CONTROL_ARM for a in assigned):
        note = ("이 파일에는 처치 대상만 있다(배정 파일이 대상만 담는다) — 기준은 「같은 대상 안에서 팔을 무작위로 "
                "나눴을 때」의 기대 비율이고, 「전체 고객에서 무작위로 골랐을 때」가 아니다")
    return {"status": "ok" if result["rate"] is not None else "not_run", **result, "n_dropped": dropped,
            "use": use, "population_note": note}


def build_report(ground_truth: Path, results: Path, guard_result: Mapping[str, Any],
                 assignments_dir: Path | None = None) -> dict[str, Any]:
    listed = load_branches(results, assignments_dir)
    files = ground_truth_files(ground_truth)
    cate = load_cate(results)
    by_key: dict[str, list[Path]] = {}
    for path in files:
        key = file_key(path)
        if key is not None:
            by_key.setdefault(key, []).append(path)
    cut = _superseded(files)
    warnings: list[str] = []
    used: set[Path] = set()
    blocks: list[dict[str, Any]] = []
    for branch in listed["branches"]:
        head = {"kind": branch["kind"], "strategy_id": branch["strategy_id"], "assigned_at": branch["assigned_at"],
                "key": branch["key"], "n_assigned": branch["n_assigned"], "assignment_file": branch["assignment_file"]}
        if branch["key"] is None:
            blocks.append({"branch": head, "status": "no_truth", "reason": "배정이 빈 분기 — 참 효과 파일이 없다"})
            continue
        matches = by_key.get(branch["key"], [])
        if len(matches) != 1:
            # 키 하나에 참 효과 파일이 정확히 하나일 때만 채점한다(DR-S8 「아직 남은 것」).
            blocks.append({"branch": head, "status": "not_scored",
                           "reason": f"연결 키에 맞는 참 효과 파일이 {len(matches)}개 — 정확히 하나일 때만 채점한다",
                           "files": sorted(p.name for p in matches)})
            continue
        used.add(matches[0])
        block = score_branch(branch, matches[0], cate, cut)
        if block.get("superseded_rows"):
            warnings.append(f"{matches[0].name}: 창 안 재배정으로 뺀 행 {block['superseded_rows']}건 — 0 이어야 한다(X1). "
                            "채점 결과를 쓰기 전에 리드에게 올린다")
        blocks.append({"branch": head, **block})
    same_simulator = guard_result["gate1"].get("simulator_unchanged") or {}
    if same_simulator.get("status") == "changed":
        warnings.append("봉인한 시뮬레이터 커밋과 Final Holdout 결과 커밋 사이에 시뮬레이터 코드 · 설정이 바뀌었다 — "
                        f"{', '.join(same_simulator.get('changed') or [])}. 채점 결과를 쓰기 전에 리드에게 올린다")
    return {
        "report": "s8-diagnostics/v1",
        "decision_record": DECISION_RECORD,
        "sealed": guard_result["sealed"],
        "allow_unsealed": guard_result["allow_unsealed"],
        "guard": {name: guard_result[name] for name in ("gate1", "gate2", "gate4")},
        "guard_reasons": list(guard_result["reasons"]),
        "results_commit": guard_result["gate4"].get("results_commit") if guard_result["gate4"].get("sealed") else None,
        "use_restriction": "사후 진단 전용 — 모델·Feature·Threshold·전략·예산 개선에 쓰지 않는다",
        "disclosure": "집계값만 싣는다 — 고객별 τ · 고객별 참 4분면 · 숨은 반응 유형은 없다(V4)",
        "inputs": {"ground_truth": str(ground_truth), "results": str(results), "run_id": listed["run_id"],
                   "tau_hat": "present" if cate is not None else "missing",
                   "n_truth_files": len(files), "n_branches": len(listed["branches"])},
        "outcome": "retention — 효과 창 42일 안 구매 여부 Y, τ = Y(t) − Y(T0)",
        "quadrant_eps": QUADRANT_EPS,
        "tau_hat_missing_limit": TAU_HAT_MISSING_LIMIT,
        "branches": blocks,
        # X4 — 분기 목록에 없는 파일은 채점하지 않는다(다른 T0 · 다른 실행의 파일일 수 있다). 이름만 적는다.
        "unlisted_files": sorted(p.name for p in files if p not in used),
        "warnings": warnings,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.diagnostics.report",
                                     description="S8 사후 진단 — 두 GATE 봉인과 Final Holdout 결과 커밋 뒤에만 실행")
    parser.add_argument("--ground-truth", required=True, type=Path)
    parser.add_argument("--results", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--results-commit", default=None,
                        help="Final Holdout 결과를 커밋한 해시(DR-S8 V1). 실제 데이터로 돌릴 때 필수")
    parser.add_argument("--assignments", default=None, type=Path,
                        help="배정 파일 폴더 — 실행 기록의 경로가 이 기기에 없을 때만")
    parser.add_argument("--allow-unsealed", action="store_true",
                        help="합성 데이터 시험 전용. 실제 data/ground_truth·results 경로는 여전히 거부")
    args = parser.parse_args(argv)

    decision = guard(args.ground_truth, args.results, args.allow_unsealed, args.results_commit)
    if not decision["allowed"]:
        print("S8 실행 거부:", file=sys.stderr)
        for reason in decision["reasons"]:
            print(f"  - {reason}", file=sys.stderr)
        return EXIT_REFUSED
    for reason in decision["reasons"]:
        print(f"경고: {reason}", file=sys.stderr)
    try:
        report = build_report(args.ground_truth, args.results, decision, args.assignments)
    except InputError as exc:
        print(f"입력 오류: {exc}", file=sys.stderr)
        return EXIT_INPUT_ERROR
    for warning in report["warnings"]:
        print(f"경고: {warning}", file=sys.stderr)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                        encoding="utf-8")
    print(f"S8 리포트: {args.out}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
