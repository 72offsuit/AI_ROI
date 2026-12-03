"""One registered ML-004 evaluation (DR-226 H4), using the frozen H1 churn model.

The local registration and its two #218 receipts are a proposed interface. A
digest ties the public confirmations to this private plan without publishing
machine paths. No caller-supplied approval flag or alternate scoring mode.
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import math
from numbers import Integral, Real
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

REPO = "72offsuit/AI_ROI"
ISSUE = "https://api.github.com/repos/72offsuit/AI_ROI/issues/218"
H1 = "ac9dbe3e3d7b3475473d9931a830f56de29f718f"
H4_MAIN = "28394abddb14293cae426cca615fa9f037512883"
DEV_RUN = "SP-20261201-202413-2de9fbc0"
DEV_ROSTER = "6fb905c62c60e69a04776535d2f05d990b978d88abba802013c26b075a94a6d2"
FEATURE_VERSION = "features-16cc1f5c863f"
H1_FILES = {
    "manifest.json": "622d4c5134ff8233c08127c7858d0e87264c909ba393591a260bc63618b5e05c",
    "churn.json": "4d6c57972c2715c1621d9c33971a5d7210a3458a0116c9c237afab8d1899a677",
    "churn.pkl": "8bd122d2069d02dfd35d9edc98f59f2d4c455642d1bd9b7c144aa1e821a5d1f9",
}
FROZEN = ("src/decision", "src/orchestration", "src/measurement", "src/simulator", "src/main.py",
          "config", "requirements*.txt", ":!src/orchestration/gate2_lock.py", ":!config/gate2_lock.yaml")
ROLES = {"t_prior": {"train", "excluded"}, "t1": {"validation", "excluded"},
         "t2": {"test", "future_existing", "excluded"}}


EXCLUSIONS = {"t_prior": {"no_feature_or_label"}, "t1": {"rct_treated", "no_feature_or_label"},
              "t2": {"rct_treated"}}


class EvaluationError(ValueError):
    """A precondition for publishing ML-004 was not met."""


def require(condition, message):
    if not condition:
        raise EvaluationError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def _unique(pairs):
    value = {}
    for key, item in pairs:
        require(key not in value, "duplicate JSON key")
        value[key] = item
    return value


def parse_json(data):
    return json.loads(data, object_pairs_hook=_unique)


def valid_run_id(value):
    return isinstance(value, str) and re.fullmatch(r"SP-[0-9]{8}-[0-9]{6}-[a-f0-9]{8}", value)


def pinned_file(path, digest):
    path = Path(path)
    require(path.is_file() and not path.is_symlink(), "missing or linked input: " + path.name)
    data = path.read_bytes()
    require(sha(data) == digest, "SHA-256 mismatch: " + path.name)
    return data


def check_id(value):
    require(isinstance(value, str) and value and value == value.strip()
            and value.isprintable(), "invalid customer ID")


def roster_rows(blob):
    reader = csv.DictReader(io.StringIO(blob.decode("utf-8"), newline=""), strict=True)
    header = reader.fieldnames or []
    require(len(set(header)) == len(header) and
            {"customer_id", "origin", "role", "exclusion_reason", "rct_arm", "observation_complete"} <= set(header), "invalid roster header")
    by_pair = {}
    for row in reader:
        require(None not in row and None not in row.values(), "invalid roster row")
        cid, origin, role = row["customer_id"], row["origin"], row["role"]
        check_id(cid)
        require(role in ROLES.get(origin, set()), "invalid roster origin/role")
        require((cid, origin) not in by_pair, "duplicate customer/origin")
        reason = row["exclusion_reason"]
        require(reason in EXCLUSIONS[origin] if role == "excluded" else not reason, "invalid exclusion reason")
        require(row["observation_complete"] == "True", "unconfirmed roster observation")
        if origin == "t2":
            require((row["rct_arm"] not in ("", "T0")) == (role == "excluded"),
                    "t2 treatment arm disagrees with the role")
        by_pair[cid, origin] = role
    fit = {cid for (cid, _), role in by_pair.items() if role in {"train", "validation"}}
    for (cid, origin), role in by_pair.items():
        if origin == "t2" and role != "excluded":
            require((role == "future_existing") == (cid in fit), "inconsistent within-run fit membership")
    return by_pair


def population(development, holdout):
    dev, new = roster_rows(development), roster_rows(holdout)
    return _population(dev, new)


def _population(dev, new):
    fit = {cid for (cid, _), role in dev.items() if role in {"train", "validation"}}
    candidates = {cid for (cid, origin), role in new.items() if origin == "t2" and role == "test"}
    return tuple(sorted(candidates - fit))


def index_instant(value):
    # The producer serializes an aware datetime and pandas writes the origin/cutoff.
    # Keep nanosecond precision when comparing them. Never infer a timezone.
    from src.decision.observation_contract import normalize_index_time

    _ml004_tz(value)
    return normalize_index_time(value)


def validate_meta(meta, roster_bytes, plan, environment):
    provenance = meta["provenance"]
    require(meta["run_id"] == plan["run_id"] and type(meta["seed"]) is int and meta["seed"] == 20260910
            and meta["label_window_days"] == 42, "wrong run, seed or label window")
    require(provenance["repo_commit"] == environment["producer_commit"]
            and provenance["simulator_commit"] == environment["simulator_commit"] == plan["simulator_commit"]
            and provenance["require_clean"] is True and provenance["repo_worktree_dirty"] is False
            and provenance["repo_changed_during_run"] is False and provenance.get("null_reason") is None,
            "unverified producer checkout")
    loaded = meta["models_loaded_from"]
    require(loaded["trained_run"] == DEV_RUN and Path(loaded["path"]).name == DEV_RUN
            and loaded["kinds"] == ["churn", "clv", "clv_12m", "uplift"], "wrong frozen model bundle")
    r = meta["split_roster"]
    official = r["official_test"]
    holdout = official["temporal_holdout"]
    require(r["status"] == "ok" and r["version"] == "split-roster-v1" and r["file"] == "split_roster.csv"
            and r["file_sha256"] == plan["roster_sha256"] == sha(roster_bytes), "invalid roster identity")
    require(official["status"] == "candidate" and official["reasons"] == []
            and holdout["official_test_known"] is True and type(holdout["n_official_test_evaluated"]) is int
            and holdout["n_official_test_evaluated"] == 0, "official Test eligibility is unproven")
    rows = roster_rows(roster_bytes)
    counts = Counter((origin, role) for (_, origin), role in rows.items())
    require(type(official["n_test"]) is int and official["n_test"] == counts["t2", "test"]
            and type(r["n_rows"]) is int and r["n_rows"] == len(rows), "roster count mismatch")
    for origin in ROLES:
        summary = r["origins"][origin]
        roles = {role: n for (at, role), n in counts.items() if at == origin}
        require(summary["status"] == "ok" and summary["observation_complete"] is True
                and all(type(n) is int for n in summary["roles"].values())
                and summary["roles"] == roles and type(summary["n_eligible"]) is int
                and summary["n_eligible"] == sum(roles.values()),
                "origin metadata mismatch")
    require(index_instant(r["origins"]["t2"]["index_time"]) == index_instant(meta["timeline"]["t2"]),
            "t2 roster origin differs from run t2")
    require(r["origins"]["t2"]["labels_used_for_roles"] is False
            and r["inputs"]["observation_evidence"] == "ok", "unproven t2 origin")
    return rows


def check_rct_assignment(meta, roster_bytes, data_root, test_candidates):
    """Bind the producer's t1 assignment to the signed roster, including its control arm."""
    t1 = index_instant(meta["timeline"]["t1"])
    require(index_instant(meta["timeline"]["t2"]) - t1 == timedelta(days=42),
            "invalid exploration RCT interval")
    name = "T0-" + t1.strftime("%Y%m%d") + ".json"  # normalize_index_time returns KST
    relative = Path("assignments") / name
    original_main = Path(meta["event_read_evidence"]["t2"]["root"])
    original_root = original_main.parent.parent
    require(original_root.name == meta["run_id"] and original_main == original_root / "raw" / "main"
            and Path(meta["assignment_files"]["rct"]) == original_root / relative,
            "assignment path differs from this run")
    path = data_root / relative
    require(path.resolve(strict=True) == path and path.is_file(), "unbound RCT assignment file")
    record = parse_json(path.read_bytes())
    require(record["kind"] == "exploration_rct" and record["includes_control"] is True
            and index_instant(record["assigned_at"]) == t1, "unverified exploration RCT assignment")
    t1_arms, t2_test_arms = {}, {}
    for row in csv.DictReader(io.StringIO(roster_bytes.decode("utf-8"))):
        cid = row["customer_id"]
        if row["origin"] == "t1":
            t1_arms[cid] = row["rct_arm"]
        elif row["origin"] == "t2" and cid in test_candidates:
            t2_test_arms[cid] = row["rct_arm"]
    require(t1_arms == record["assignments"] and set(t1_arms.values()) <= {"T0", "T1", "T2", "T3", "T4"},
            "exploration RCT assignments differ from t1 roster")
    require(all(t1_arms.get(cid, "") == arm and arm in ("", "T0") for cid, arm in t2_test_arms.items()),
            "t2/test customer disagrees with the exploration RCT assignment")
    return t1_arms


def write_receipt(path, payload):
    # Readers see either a complete receipt or no receipt. A failed attempt retains its reservation.
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(payload, stream, ensure_ascii=False, allow_nan=False, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
            os.link(temporary, path)
        finally:
            temporary.unlink()
    directory_fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)


def evaluate_once(ledger, run_id, customer_ids, *, read_labels, score_model, environment, verify_before_publish):
    require(valid_run_id(run_id), "invalid run ID")
    require(all(re.fullmatch(r"[0-9a-f]{40}", environment[key])
                for key in ("evaluation_commit", "producer_commit", "simulator_commit"))
            and environment["worktree_status_exit"] == 0 and environment["worktree_status"] == ""
            and environment["frozen_diff_exit"] == 0, "unverified evaluation checkout")
    ids = sorted(customer_ids)
    for cid in ids:
        check_id(cid)
    require(len(set(ids)) == len(ids), "duplicate evaluation ID")
    directory = Path(ledger) / run_id / "ml004"
    require(not directory.parent.is_symlink(), "linked reservation directory")
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    except FileExistsError as err:
        raise EvaluationError("ML-004 attempt already reserved") from err
    write_receipt(directory / "claim.json", {"run_id": run_id, "reserved_at": datetime.now(timezone.utc).isoformat(),
                                            "n_candidates": len(ids), **environment})
    labels = read_labels(ids)
    require(set(labels).issubset(ids), "labels contain extra customers")
    known = {}
    for cid in ids:
        label = labels.get(cid)
        if label is not None:
            require(isinstance(label, Integral) and not isinstance(label, bool) and label in (0, 1),
                    "label must be binary or missing")
            known[cid] = int(label)
    fingerprint = hashlib.sha256()
    for cid, label in known.items():
        fingerprint.update(f"{cid}\t{label}\n".encode("utf-8"))
    missing = len(ids) - len(known)
    cohort = {"pair_sha256": fingerprint.hexdigest(), "n": len(known), "n_candidates": len(ids),
              "n_missing_labels": missing, "missing_reason": "missing_or_unobserved_label" if missing else None}
    write_receipt(directory / "cohort.json", cohort)
    positives = sum(known.values())
    if missing:
        result = {"status": "indeterminate", "reason": "fixed_population_has_unresolved_labels"}
    elif len(known) < 100 or min(positives, len(known) - positives) < 10:
        result = {"status": "indeterminate", "reason": "fewer_than_100_customers" if len(known) < 100
                  else "minority_class_below_10"}
    else:
        scores = score_model(tuple(known))
        require(scores.keys() == known.keys(), "prediction customers differ from the fixed cohort")
        aligned = [scores[cid] for cid in known]
        require(all(isinstance(s, Real) and not isinstance(s, bool) and math.isfinite(s) and 0 <= s <= 1
                    for s in aligned), "invalid model probability")
        from sklearn.metrics import roc_auc_score

        auc = float(roc_auc_score(list(known.values()), aligned))
        result = {"status": "completed", "roc_auc": auc, "met": auc >= .78}
    verify_before_publish()
    write_receipt(directory / "result.json", {**result, **cohort, "run_id": run_id})
    return result


def _gh(*args):
    proc = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=45)
    require(proc.returncode == 0, "GitHub evidence unavailable")
    return parse_json(proc.stdout)


def local_registry():
    import pwd

    # Stable for this executor across checkout paths. The approved plan pins this host and directory.
    return Path(pwd.getpwuid(os.getuid()).pw_dir) / "ai-roi-runs" / "ml004"


COMMAND = "python -B scripts/evaluate_ml004.py"


def registration_text(plan, digest):
    return "\n".join((
        "ML-004 단독 평가 사전 등록",
        f"run_id={plan['run_id']} seed=20260910 simulator_commit={plan['simulator_commit']}",
        f"split_roster_sha256={plan['roster_sha256']}",
        f"H1 hist_gb sha256={H1_FILES['churn.pkl']} ROC-AUC >= 0.78",
        "모집단 = 새 명부 t2/test - H1 명부 t_prior/train 및 t1/validation 고객 ID",
        f"명령 = {COMMAND}",
        f"승인·병합 커밋 = {plan['evaluation_commit']}",
        f"로컬 실행 계획 SHA-256 = {digest}",
    ))


def approval_text(plan_digest, registration_id):
    return (f"ML-004 단독 평가 1회 승인 (#218 등록 {registration_id}, SHA-256 {plan_digest}).\n"
            "seed 20260910에 대해 네 사람 모두 선행 실행이 없음을 확인했거나, 모든 선행 실행의 run_id와 official_test_known=true를 대조했습니다. 해당 명부의 적격성과 단회 실행 위치를 확인했습니다.")


def approve_plan(plan, digest, comments):
    # Require whole affirmative comments; references in a quotation or review request do not authorize a run.
    def matches(comment, author, body):
        return (comment.get("issue_url") == ISSUE and comment["user"]["login"] == author
                and comment["body"].strip() == body)
    # One official population and seed: a second registration on another host must not start another attempt.
    registrations = [c for c in comments if c.get("issue_url") == ISSUE and c["user"]["login"] == "kwung0206"
                     and c["body"].strip().splitlines()[:1] == ["ML-004 단독 평가 사전 등록"]]
    require(len(registrations) == 1, "unique #218 registration pending or conflicting")
    registered = [c for c in registrations if matches(c, "kwung0206", registration_text(plan, digest))]
    require(len(registered) == 1, "matching #218 preregistration pending or ambiguous")
    registration = registered[0]
    approved = [c for c in comments if matches(c, "Danto7632", approval_text(digest, registration["id"]))]
    require(len(approved) == 1 and approved[0]["created_at"] >= registration["updated_at"],
            "lead confirmation of this registration pending or stale")
    return {"registration_comment": registration["id"], "lead_comment": approved[0]["id"],
            "plan_sha256": digest}


def checkout_evidence(plan, repo, merged_pr, remote_tag):
    def git(*args):
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()

    require(Path(git("rev-parse", "--show-toplevel")).resolve() == Path(repo).resolve(), "unexpected Git worktree")
    head = git("rev-parse", "HEAD")
    frozen = git("rev-parse", "refs/tags/gate3-frozen^{commit}")
    require(head == plan["evaluation_commit"] and merged_pr["mergeCommit"]["oid"] == head
            and merged_pr["baseRefName"] == "main" and merged_pr["state"] == "MERGED"
            and merged_pr["reviewDecision"] == "APPROVED"
            and "scripts/evaluate_ml004.py" in {f["path"] for f in merged_pr["files"]},
            "evaluation code is not the approved merged PR")
    require(remote_tag["sha"] == frozen, "gate3-frozen differs from the published tag")
    git("merge-base", "--is-ancestor", H4_MAIN, frozen)
    git("merge-base", "--is-ancestor", H4_MAIN, head)
    simulator = git("log", "-1", "--format=%H", frozen, "--", "src/simulator")
    require(simulator == plan["simulator_commit"], "wrong simulator commit")
    require(not git("status", "--porcelain", "--untracked-files=all"), "dirty evaluation checkout")
    for commit in (frozen, head):
        git("diff", "--quiet", H1, commit, "--", *FROZEN)
    return {"evaluation_commit": head, "producer_commit": frozen, "simulator_commit": simulator,
            "worktree_status_exit": 0, "worktree_status": "", "frozen_diff_exit": 0}


def check_module_origins(repo):
    """Check the running evaluator and project imports against the verified Git root."""
    from importlib.machinery import (
        BYTECODE_SUFFIXES, EXTENSION_SUFFIXES, SOURCE_SUFFIXES, ExtensionFileLoader,
        FileFinder, PathFinder, SourceFileLoader, SourcelessFileLoader,
    )

    repo = Path(repo).resolve(strict=True)
    require(Path(__file__).resolve() == repo / "scripts" / "evaluate_ml004.py",
            "evaluator is outside approved checkout")

    def check_spec(name, spec, module=None):
        base = repo.joinpath(*name.split("."))
        require(spec is not None, "project module origin unavailable")
        locations = spec.submodule_search_locations
        if locations is not None:
            require({Path(p).resolve() for p in locations} == {base}, "project package outside approved checkout")
            if module is not None:
                require({Path(p).resolve() for p in getattr(module, "__path__", ())} == {base},
                        "loaded project package outside approved checkout")
        filename = getattr(module, "__file__", None) if module is not None else spec.origin
        if locations is not None and spec.origin is None:
            require(filename is None, "inconsistent namespace origin")
            return
        expected = base.with_suffix(".py") if locations is None else base / "__init__.py"
        require(spec.origin and filename and Path(spec.origin).resolve() == expected
                and Path(filename).resolve() == expected, "project module outside approved checkout")

    # A namespace package can combine several checkouts, even when the script itself lives in the right one.
    for package in ("src", "scripts"):
        check_spec(package, PathFinder.find_spec(package))
    # Child namespace specs from PathFinder consult the imported parent's __path__.
    # Search each verified parent directory directly, with Python's normal file loaders.
    loaders = ((ExtensionFileLoader, EXTENSION_SUFFIXES), (SourceFileLoader, SOURCE_SUFFIXES),
               (SourcelessFileLoader, BYTECODE_SUFFIXES))
    verified = set()
    for name in ("src.decision.churn", "src.decision.model_store", "src.decision.feature_store",
                 "src.decision.observation_contract", "src.decision.features.sprint_table",
                 "src.measurement.sink", "src.measurement.timeparse", "src.orchestration.branch_invariance",
                 "scripts.ai_vs_rule"):
        parts = name.split(".")
        for n in range(2, len(parts) + 1):
            parent = repo.joinpath(*parts[:n - 1])
            fullname = ".".join(parts[:n])
            if fullname not in verified:
                check_spec(fullname, FileFinder(str(parent), *loaders).find_spec(fullname))
                verified.add(fullname)
    for name, module in tuple(sys.modules.items()):
        if module is not None and name.partition(".")[0] in ("src", "scripts"):
            check_spec(name, getattr(module, "__spec__", None), module)


def read_frozen_model(root):
    from src.decision import churn, model_store

    require(root.name == DEV_RUN, "wrong H1 model directory")
    # The loader must deserialize the very bytes checked against H1.
    with TemporaryDirectory() as temp:
        snapshot = Path(temp)
        for filename, digest in H1_FILES.items():
            (snapshot / filename).write_bytes(pinned_file(root / filename, digest))
        manifest = model_store.read_manifest(snapshot)
        entry = manifest["models"]["churn"]
        require(manifest["run"]["run_id"] == DEV_RUN and entry["file"] == "churn.pkl"
                and entry["sha256"] == H1_FILES["churn.pkl"] and entry["feature_version"] == FEATURE_VERSION,
                "model manifest disagrees with H1")
        model, _ = model_store.load_model(snapshot, "churn", expected=entry, run=manifest["run"])
    require(isinstance(model, churn.ChurnModel) and model.name == "hist_gb", "unexpected ML-004 model")
    return model


def read_features(root, meta, manifest_sha):
    from src.decision import feature_store

    require(root.name == meta["run_id"], "wrong Feature Store run directory")
    manifest_bytes = pinned_file(root / "manifest.json", manifest_sha)
    table = parse_json(manifest_bytes)["tables"]["features_t2"]
    record = meta["split_roster"]["feature_store"]["features_t2"]
    evidence = meta["event_read_evidence"]["t2"]
    require(record["status"] == "ok" and record["rows"] == table["rows"]
            and record["file_sha256"] == table["file_sha256"]
            and table["file"] == "features_t2.parquet" and table["kind"] == "feature"
            and table["feature_version"] == FEATURE_VERSION and table["cutoff_semantics"] == feature_store.CUTOFF_SEMANTICS
            and index_instant(table["feature_cutoff_time"]) == index_instant(meta["timeline"]["t2"])
            and table["attrs"]["event_read_evidence"] == evidence and evidence["status"] == "ok",
            "unverified t2 features, cutoff or lineage")
    with TemporaryDirectory() as temp:
        snapshot = Path(temp)
        (snapshot / "manifest.json").write_bytes(manifest_bytes)
        (snapshot / table["file"]).write_bytes(pinned_file(root / table["file"], record["file_sha256"]))
        # The public loader removes per-row metadata; inspect that column in the same pinned bytes.
        import pyarrow.parquet as pq

        cutoffs = pq.read_table(snapshot / table["file"], columns=["feature_cutoff_time"]).column(0)
        expected = index_instant(meta["timeline"]["t2"])
        require(all(c.is_valid and index_instant(c.as_py().isoformat()) == expected for c in cutoffs.unique()),
                "feature rows disagree with run t2")
        frame = feature_store.read_table(snapshot, "features_t2")
    require(frame.index.is_unique and len(frame) == table["rows"], "feature customers disagree")
    return frame


def _public_raw_root(data_root, relative):
    """Restrict the public Sink reader to a checked raw tree of this run."""
    import os
    import stat

    raw = data_root / relative
    path = data_root
    for part in ("", *relative.parts):
        path = path / part
        if path.is_symlink() or not path.is_dir():
            raise ValueError("missing or linked public raw root")
    for directory in (raw / "events", raw / "runs"):
        if directory.is_symlink():
            raise ValueError("linked public Sink directory")
        if directory.exists() and not directory.is_dir():
            raise ValueError("invalid public Sink directory")
    for walk_root, directories, files in os.walk(raw / "events", followlinks=False):
        base = Path(walk_root)
        if any((base / d).is_symlink() for d in directories):
            raise ValueError("linked public event partition")
        for name in files:
            item = base / name
            if name.startswith("part-") and not stat.S_ISREG(item.lstat().st_mode):
                raise ValueError("public event partition is not a regular file")
    if any(not stat.S_ISREG(p.lstat().st_mode) for p in (raw / "runs").glob("run-*.json")):
        raise ValueError("public run record is not a regular file")
    return raw


def _ml004_tz(value):
    from src.measurement.timeparse import parse_datetime

    if not isinstance(value, str):
        raise ValueError("missing producer timestamp")
    stamp = parse_datetime(value)
    if stamp.tzinfo is None:
        raise ValueError("producer timestamp needs a time zone")
    return stamp


class ExplorationRCTEvidence:
    """Reconcile the t1 assignment with verified main-stream identifiers before opening S0."""

    def __init__(self, assignments, candidates):
        self.assignments = assignments
        self.candidates = candidates
        self.treated = {cid for cid, arm in assignments.items() if arm != "T0"}
        self.campaign_witnesses = set()
        self.experiments = set()
        self.campaigns = set()
        self.experiment_campaign_pairs = set()
        self.candidate_evidence = set()

    def observe(self, row, *, exposure, at_assignment):
        cid = row["customer_id"]
        arm, group = row.get("treatment_id"), row.get("treatment_group")
        experiment, campaign = row.get("experiment_id"), row.get("campaign_id")
        assigned = self.assignments.get(cid)
        if experiment and campaign:
            # These public IDs occur together on one in-window main event.
            self.experiment_campaign_pairs.add((experiment, campaign))
        if exposure and at_assignment and cid in self.treated and arm == assigned and group in (None, "", "treatment"):
            # The assignment file contains no experiment/campaign ID. The documented
            # first-instant exposure for a customer on that arm supplies that link.
            if experiment:
                self.experiments.add(experiment)
            if campaign:
                self.campaigns.add(campaign)
                self.campaign_witnesses.add(cid)
        if cid not in self.candidates:
            return
        if exposure and arm in ("T1", "T2", "T3", "T4"):
            raise EvaluationError("t2/test customer exposed to an exploration RCT treatment")
        if exposure or arm or group or experiment or campaign:
            # No purchases, timestamps, scores or individual IDs are needed for this comparison.
            self.candidate_evidence.add((exposure, assigned == "T0", arm, group, experiment, campaign))

    def verify(self):
        reason = "unresolved or contradictory exploration RCT evidence for t2/test: "
        # Resolve pairs after the history digest is verified, independent of row order.
        # Only an experiment anchored by an assigned exposure can identify another campaign.
        linked_campaigns = self.campaigns.union(
            campaign for experiment, campaign in self.experiment_campaign_pairs if experiment in self.experiments
        )
        for exposure, assigned_control, arm, group, experiment, campaign in self.candidate_evidence:
            linked = experiment in self.experiments or campaign in linked_campaigns
            control = assigned_control and (arm == "T0" or group == "control")
            require(arm in (None, "", "T0") and group in (None, "", "control"), reason + "arm or group conflict")
            if linked:
                # A confirmed T0 customer can purchase, but does not receive a treatment exposure.
                require(not exposure and control, reason + "matching identifier without consistent control evidence")
            elif experiment:
                # No published mapping establishes which experiment this marker belongs to.
                require(not exposure and control, reason + "experiment affiliation unverified")
            elif exposure or campaign:
                # When some treated customers lack identifiable first-instant exposures,
                # an unknown campaign on a purchase or push cannot clear the candidate.
                require(campaign and self.campaign_witnesses == self.treated, reason + "campaign affiliation unverified")


def read_s0_labels(run_meta, comparison, data_root, ids, *, test_candidates, rct_assignments):
    """Rebuild observed-only 42-day labels from the original public main/S0 evidence.

    The caller verifies the independently pinned input identities and claims the
    official attempt before supplying data. Missing IDs stay absent.
    """
    import pandas as pd
    from src.decision.features.sprint_table import build_outcomes
    from src.decision.observation_contract import event_content_digest, verify_event_run
    from src.measurement import sink
    from src.orchestration import branch_invariance as bi
    from scripts.ai_vs_rule import EXPOSURE_TYPES

    run_id = run_meta["run_id"]
    data_root = Path(data_root)
    if (not data_root.is_absolute() or ".." in data_root.parts or data_root.name != run_id
            or run_id != comparison.get("run_id")):
        raise ValueError("unbound S0 inputs")
    main = _public_raw_root(data_root, Path("raw/main"))
    branch = _public_raw_root(data_root, Path("branches/S0/raw"))
    t1 = _ml004_tz(run_meta["timeline"]["t1"])
    t2 = _ml004_tz(run_meta["timeline"]["t2"])
    end = _ml004_tz(run_meta["timeline"]["end"])
    if run_meta["label_window_days"] != 42 or end - t2 != timedelta(days=42):
        raise ValueError("S0 requires the fixed 42-day window")
    entry = comparison["strategy_details"]["S0"]
    s0 = entry["event_read_evidence"]
    history = run_meta["event_read_evidence"]["t2"]
    obs = entry["economics_input_observation"]["observation"]
    if (entry["strategy_id"] != "S0" or type(entry["n_targeted"]) is not int or entry["n_targeted"] != 0
            or entry["purchase_generated"]["value"] is not True or obs["status"] != "ok"
            or obs["purchase_generated"] is not True or obs["read_complete"] is not True
            or obs["writing_complete"] is not True or obs["label_window_complete"] is not True
            or type(obs["rejected"]) is not int or obs["rejected"] != 0
            or s0["history_link_status"] != "ok" or s0["public_stream_complete"] is not True
            or history["status"] != "ok" or s0["history_head_run_id"] != history["run_id"]
            or s0["run_id"] == history["run_id"] or obs["run_id"] != s0["run_id"]):
        raise ValueError("incomplete or contradictory S0 observation")
    # Compare producer paths in their original namespace. Read only the registered local copy.
    original_main = Path(history["root"])
    original_data = original_main.parent.parent
    original_branch = original_data / "branches" / "S0" / "raw"
    if not (original_main.is_absolute() and original_data.name == run_id
            and original_main == original_data / "raw" / "main"
            and run_meta["raw_roots"]["main"] == str(original_main)
            and run_meta["raw_roots"]["S0"] == s0["root"] == obs["root"] == str(original_branch)):
        raise ValueError("public roots disagree with the approved run")
    if (any(_ml004_tz(value) != t2 for value in (
            s0["snapshot_until"], s0["summary_start"], obs["window_start"], obs["observation_start"]))
            or any(_ml004_tz(value) != end for value in (
                s0["summary_end"], obs["window_end"], obs["observation_end"]))):
        raise ValueError("S0 observation is from a different interval")
    main_proof = verify_event_run(main, history["run_id"])
    if main_proof.get("status") != "ok" or main_proof["run_rejections"] != history["run_rejections"]:
        raise ValueError("public pre-t2 lineage could not be verified")
    rct = ExplorationRCTEvidence(rct_assignments, test_candidates)
    wanted = set(ids)
    retained = []
    hashes = []
    columns = ["event_id", "event_type", "customer_id", "timestamp", "order_id", "order_amount"]
    for path, is_main in ((main, True), (branch, False)):
        evidence = main_proof
        if not is_main:
            require(event_content_digest(hashes[0]) == s0["history_content"],
                    "exploration RCT history differs from the producer")
            rct.verify()
            evidence, why = bi.verify_branch_read(branch, s0, main_proof)
            if why or evidence["rejected"] != obs["rejected"]:
                raise ValueError("S0 branch lineage could not be verified")
        digests = []
        seen = {}
        for row in bi._hashed(sink.read_events(path), digests):
            if sink.event_source(row) != sink.EventSource.SIMULATOR:
                raise ValueError("mixed source in public events")
            if not is_main and row["event_type"] in EXPOSURE_TYPES:
                raise ValueError("treatment exposure in the untreated S0 branch")
            stamp = _ml004_tz(row["timestamp"])
            if (is_main and stamp >= t2) or (not is_main and not t2 <= stamp < end):
                raise ValueError("event outside its public run interval")
            if is_main and t1 <= stamp < t2:
                rct.observe(row, exposure=row["event_type"] in EXPOSURE_TYPES, at_assignment=stamp == t1)
            event_id = row["event_id"]
            if not event_id:
                raise ValueError("event_id missing from public events")
            if event_id in seen:
                require(seen[event_id] == digests[-1], "conflicting copies of one public event")
                continue
            seen[event_id] = digests[-1]
            if row["customer_id"] in wanted:
                retained.append({key: row.get(key) for key in columns})
        if not bi._unchanged(path, evidence):
            raise ValueError("event partition changed during label reconstruction")
        hashes.append(digests)
    if bi.content_mismatch(s0, *hashes) is not None:
        raise ValueError("public label event content differs from the run")
    events = pd.DataFrame.from_records(retained, columns=columns)
    events["timestamp"] = pd.to_datetime(events["timestamp"], utc=True, format="ISO8601")
    observation = {"start": obs["observation_start"], "end": obs["observation_end"], "run_id": obs["run_id"],
                   "rejected": obs["rejected"], "read_complete": obs["read_complete"],
                   "purchase_generated": obs["purchase_generated"]}
    labels = build_outcomes(events, t2, 42, observation=observation)["churn"]
    return {cid: int(label) for cid, label in labels.items()}


def execute(plan, repository, ledger, approval, pr, tag):
    run_id = plan["run_id"]
    require(valid_run_id(run_id) and run_id != DEV_RUN, "invalid or development run ID")
    require(plan["executor"] == socket.gethostname() and plan["ledger"] == str(ledger.resolve()) and not ledger.is_symlink(),
            "this is not the registered executor or ledger")
    start = checkout_evidence(plan, repository, pr, tag)
    check_module_origins(repository)
    from src.decision.churn import predict_churn_proba

    def verify_before_publish():
        require(checkout_evidence(plan, repository, pr, tag) == start, "evaluation checkout changed during run")
        check_module_origins(repository)

    environment = {**start, **approval}
    roots = {}
    for name in ("results", "features", "data", "development", "models"):
        path = Path(plan[name])
        require(path.is_absolute() and path == path.resolve(strict=True) and path.is_dir(), "unbound " + name)
        require(path.name == (DEV_RUN if name in ("development", "models") else run_id), "wrong run for " + name)
        components = set(zip(path.parts, path.parts[1:]))
        require(not components.intersection({("src", "simulator"), ("src", "diagnostics"), ("data", "hidden"),
                                             ("data", "ground_truth")}), "path outside system-team access")
        roots[name] = path
    meta = parse_json(pinned_file(roots["results"] / "run_meta.json", plan["run_meta_sha256"]))
    new_bytes = pinned_file(roots["results"] / "split_roster.csv", plan["roster_sha256"])
    rows = validate_meta(meta, new_bytes, plan, environment)
    test_candidates = {cid for (cid, origin), role in rows.items() if origin == "t2" and role == "test"}
    rct_assignments = check_rct_assignment(meta, new_bytes, roots["data"], test_candidates)
    dev = roster_rows(pinned_file(roots["development"] / "split_roster.csv", DEV_ROSTER))
    customers = _population(dev, rows)
    model = read_frozen_model(roots["models"])
    frame = read_features(roots["features"], meta, plan["feature_manifest_sha256"])
    require(set(customers).issubset(frame.index) and set(model.features).issubset(frame.columns),
            "fixed cohort or H1 model columns missing from t2 features")
    environment.update(run_seed=meta["seed"], roster_sha256=sha(new_bytes), model_sha256=H1_FILES["churn.pkl"],
                       n_excluded_h1_fit=sum(r == "test" for r in rows.values()) - len(customers))

    check_module_origins(repository)

    def labels(ids):
        # Read only the provenance fields for admission, before reading any S0 labels.
        record = parse_json(pinned_file(roots["results"] / "churn_eval.json", plan["churn_eval_sha256"]))
        require(record.get("status") == "ok", "churn producer did not report success")
        require(record["run_id"] == run_id
                and record["model_source"] == "loaded (재학습 없음)"
                and record["loaded_from"] == meta["models_loaded_from"]["path"]
                and record["model_sha256"] == H1_FILES["churn.pkl"] and record["trained_run"] == DEV_RUN,
                "Holdout producer did not use the H1 churn model")
        del record
        comparison = parse_json(pinned_file(roots["results"] / "strategy_comparison.json",
                                            plan["comparison_sha256"]))
        return read_s0_labels(meta, comparison, roots["data"], ids, test_candidates=test_candidates,
                              rct_assignments=rct_assignments)

    def probabilities(ids):
        return predict_churn_proba(model, frame.loc[list(ids)]).to_dict()

    return evaluate_once(ledger, run_id, customers, read_labels=labels, score_model=probabilities,
                         environment=environment, verify_before_publish=verify_before_publish)


def published_gate3_commit():
    # Ask for Git objects only. A commit comparison endpoint can return unrelated file diffs.
    ref = _gh("api", "--hostname", "github.com", f"repos/{REPO}/git/ref/tags/gate3-frozen")["object"]
    if ref["type"] == "tag":
        ref = _gh("api", "--hostname", "github.com", f"repos/{REPO}/git/tags/{ref['sha']}")["object"]
    require(ref["type"] == "commit", "gate3-frozen does not identify a commit")
    return ref


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--check-runtime", action="store_true",
                         help="check evaluator and repository module locations only, without reading a registration or data")
    actions.add_argument("--print-registration", action="store_true",
                        help="preview #218 registration from the private plan only; no evaluation")
    args = parser.parse_args(argv)
    try:
        check_module_origins(ROOT)
        if args.check_runtime:
            print(json.dumps({"status": "module_origins_verified"}))
            return 0
        ledger = local_registry()
        path = ledger / "registration.json"
        require(path.is_file() and not path.is_symlink(), "#218 local preregistration pending")
        raw = path.read_bytes()
        plan = parse_json(raw)
        require(valid_run_id(plan["run_id"]) and type(plan["evaluation_pr"]) is int and plan["evaluation_pr"] > 0
                and all(re.fullmatch(r"[a-f0-9]{64}", plan[k]) for k in
                        ("roster_sha256", "run_meta_sha256", "feature_manifest_sha256", "comparison_sha256", "churn_eval_sha256"))
                and all(re.fullmatch(r"[a-f0-9]{40}", plan[k]) for k in ("evaluation_commit", "simulator_commit")),
                "invalid preregistration fields")
        if args.print_registration:
            print(registration_text(plan, sha(raw)))
            return 0
        pages = _gh("api", "--hostname", "github.com", "--paginate", "--slurp",
                    f"repos/{REPO}/issues/218/comments?per_page=100")
        approval = approve_plan(plan, sha(raw), [c for page in pages for c in page])
        pr = _gh("pr", "view", str(plan["evaluation_pr"]), "--repo", f"github.com/{REPO}",
                 "--json", "mergeCommit,state,headRefOid,reviewDecision,baseRefName,files")
        tag = published_gate3_commit()
        result = execute(plan, ROOT, ledger, approval, pr, tag)
    except Exception as err:
        # An input error may carry label or prediction values. Only stable evaluation errors are safe to print.
        print("ML-004 stopped:", str(err) if type(err) is EvaluationError else type(err).__name__,
              file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0 if result["status"] == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
