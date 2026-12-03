"""#218 H4 ML-004 checks using invented customers, labels and model probabilities."""
import csv
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import evaluate_ml004 as ml004


RUN = 'SP-20000101-000000-12345678'
HAS_SKLEARN = importlib.util.find_spec('sklearn') is not None


def customer(number):
    return f'C{number:08d}'


def roster(*rows):
    stream = io.StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(('customer_id', 'origin', 'role', 'exclusion_reason', 'rct_arm', 'observation_complete'))
    for cid, origin, role, reason, *explicit_arm in rows:
        arm = explicit_arm[0] if explicit_arm else ('T1' if reason == 'rct_treated' else ('T0' if origin == 't1' else ''))
        writer.writerow((cid, origin, role, reason, arm, True))
    return stream.getvalue().encode('utf-8')


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


class PopulationTests(unittest.TestCase):
    def test_excludes_union_of_h1_fit_and_validation_ids_from_new_test(self):
        dev = roster(
            (customer(1), 't_prior', 'train', ''),
            (customer(1), 't1', 'validation', ''),
            (customer(2), 't1', 'validation', ''),
            (customer(3), 't2', 'test', ''),
            (customer(4), 't1', 'excluded', 'rct_treated'),
        )
        new = roster(
            (customer(4), 't2', 'test', ''),
            (customer(2), 't2', 'test', ''),
            (customer(3), 't2', 'test', ''),
            (customer(1), 't2', 'test', ''),
            (customer(5), 't_prior', 'train', ''),
            (customer(5), 't2', 'future_existing', ''),
            (customer(6), 't2', 'excluded', 'rct_treated'),
        )
        self.assertEqual(ml004.population(dev, new), (customer(3), customer(4)))

    def test_duplicate_customer_origin_is_an_error_in_either_roster(self):
        a = (customer(1), 't_prior', 'train', '')
        b = (customer(2), 't2', 'test', '')
        with self.assertRaises(ml004.EvaluationError):
            ml004.population(roster(a, a), roster(b))
        with self.assertRaises(ml004.EvaluationError):
            ml004.population(roster(a), roster(b, b))

    def test_unverified_observation_and_noncontrol_test_are_refused(self):
        dev = roster((customer(8), 't_prior', 'train', ''))
        new = roster((customer(9), 't2', 'test', ''))
        for broken in (new.replace(b',True', b',False'), new.replace(b'test,,,True', b'test,,T1,True')):
            with self.subTest(row=broken), self.assertRaises(ml004.EvaluationError):
                ml004.population(dev, broken)

    def test_invalid_identity_origin_role_or_missing_header_is_rejected(self):
        dev = roster((customer(8), 't_prior', 'train', ''))
        bad_rows = [
            ('', 't2', 'test', ''),
            (customer(1) + '\t', 't2', 'test', ''),
            (customer(1), 'future', 'test', ''),
            (customer(1), 't2', 'validation', ''),
            (customer(1), 't2', 'unknown', ''),
        ]
        for row in bad_rows:
            with self.subTest(row=row), self.assertRaises(ml004.EvaluationError):
                ml004.population(dev, roster(row))
        with self.assertRaises(ml004.EvaluationError):
            ml004.population(dev, b'customer_id,origin,role\nC00000001,t2,test\n')


class SingleEvaluationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.ledger = Path(folder.name)
        self.audit = self.ledger / RUN / 'ml004'
        self.ids = tuple(customer(i) for i in range(1, 101))
        self.labels = dict.fromkeys(self.ids[:90], 0)
        self.labels.update(dict.fromkeys(self.ids[90:], 1))
        self.env = {'evaluation_commit': 'a' * 40, 'producer_commit': 'b' * 40,
                    'simulator_commit': 'c' * 40, 'worktree_status_exit': 0,
                    'worktree_status': '', 'frozen_diff_exit': 0}

    def run_once(self, read_labels=None, score_model=None, ids=None):
        return ml004.evaluate_once(
            self.ledger, RUN, self.ids if ids is None else ids,
            read_labels=read_labels or (lambda ids: self.labels),
            score_model=score_model or (lambda ids: {cid: float(self.labels[cid]) for cid in ids}),
            environment=self.env, verify_before_publish=Mock(),
        )

    @unittest.skipUnless(HAS_SKLEARN, 'ML-004 ROC-AUC requires scikit-learn')
    def test_at_exact_sample_minima_claim_and_canonical_pairs_precede_metric(self):
        def labels(ids):
            self.assertTrue((self.audit / 'claim.json').is_file())
            self.assertFalse((self.audit / 'result.json').exists())
            return {cid: self.labels[cid] for cid in reversed(ids)}

        canonical = ''.join(f'{cid}\t{self.labels[cid]}\n' for cid in sorted(self.ids)).encode('utf-8')
        expected_digest = hashlib.sha256(canonical).hexdigest()

        def score(ids):
            receipt = read_json(self.audit / 'cohort.json')
            self.assertEqual(receipt['pair_sha256'], expected_digest)
            self.assertEqual(receipt['n'], 100)
            self.assertFalse((self.audit / 'result.json').exists())
            return {cid: float(self.labels[cid]) for cid in reversed(ids)}

        result = self.run_once(labels, score, self.ids[::-1])
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['roc_auc'], 1.0)
        self.assertIs(result['met'], True)
        self.assertEqual(read_json(self.audit / 'result.json')['roc_auc'], 1.0)
        never_read = Mock(side_effect=AssertionError('repeat label access'))
        with self.assertRaises((FileExistsError, ml004.EvaluationError)):
            self.run_once(read_labels=never_read)
        never_read.assert_not_called()

    @unittest.skipUnless(HAS_SKLEARN, 'ML-004 ROC-AUC requires scikit-learn')
    def test_below_auc_cutoff_is_a_completed_negative_verdict(self):
        result = self.run_once(score_model=lambda ids: dict.fromkeys(ids, 0.5))
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['roc_auc'], 0.5)
        self.assertIs(result['met'], False)

    @unittest.skipUnless(HAS_SKLEARN, 'ML-004 ROC-AUC requires scikit-learn')
    def test_exact_auc_cutoff_meets_ml004(self):
        labels = {cid: int(i < 50) for i, cid in enumerate(self.ids)}
        # Exactly 39 of the 50 positives outrank all negatives.
        scores = dict.fromkeys(self.ids, 0.5)
        scores.update(dict.fromkeys(self.ids[:39], 1.0))
        scores.update(dict.fromkeys(self.ids[39:50], 0.0))
        result = self.run_once(lambda ids: labels, lambda ids: scores)
        self.assertAlmostEqual(result['roc_auc'], 0.78)
        self.assertIs(result['met'], True)

    def test_incomplete_pair_set_cannot_publish_auc_even_with_100_known_labels(self):
        extra = (customer(101), customer(102))
        labels = {**self.labels, extra[0]: None}
        score = Mock(side_effect=AssertionError("a reduced cohort reached scoring"))
        result = self.run_once(lambda ids: labels, score, self.ids + extra)
        self.assertEqual(result, {"status": "indeterminate", "reason": "fixed_population_has_unresolved_labels"})
        score.assert_not_called()
        receipt = read_json(self.audit / 'cohort.json')
        self.assertEqual(receipt['n'], 100)
        self.assertEqual(receipt['n_candidates'], 102)
        self.assertEqual(receipt['n_missing_labels'], 2)
        self.assertEqual(receipt['missing_reason'], 'missing_or_unobserved_label')

    def test_small_or_one_class_sample_is_indeterminate_without_scoring(self):
        for n, positives in [(99, 10), (100, 9), (100, 0), (100, 100)]:
            with self.subTest(n=n, positives=positives), tempfile.TemporaryDirectory() as folder:
                ids = self.ids[:n]
                labels = {cid: int(i < positives) for i, cid in enumerate(ids)}
                score = Mock(side_effect=AssertionError('inadmissible sample reached scoring'))
                result = ml004.evaluate_once(
                    Path(folder), RUN, ids, read_labels=lambda ids: labels, score_model=score,
                    environment=self.env, verify_before_publish=Mock())
                self.assertEqual(result['status'], 'indeterminate')
                self.assertIsNone(result.get('roc_auc'))
                self.assertFalse('met' in result and result['met'] is not None)
                score.assert_not_called()

    def test_all_unknown_keeps_the_population_indeterminate(self):
        score = Mock(side_effect=AssertionError('all-unknown cohort reached scoring'))
        result = self.run_once(read_labels=lambda ids: {}, score_model=score)
        self.assertEqual(result['status'], 'indeterminate')
        self.assertIsNone(result.get('roc_auc'))
        score.assert_not_called()

    def test_extra_or_invalid_label_rejects_before_metric(self):
        for bad in ({customer(101): 1}, {customer(4): 2}):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as folder:
                score = Mock(side_effect=AssertionError('unexpected scoring'))
                with self.assertRaises(ml004.EvaluationError):
                    ml004.evaluate_once(
                        Path(folder), RUN, self.ids, read_labels=lambda ids: {**self.labels, **bad},
                        score_model=score, environment=self.env, verify_before_publish=Mock())
                score.assert_not_called()
                self.assertFalse((Path(folder) / RUN / 'ml004/result.json').exists())

    def test_duplicate_evaluation_id_is_rejected_before_labels(self):
        never_read = Mock(side_effect=AssertionError('duplicate opened labels'))
        with self.assertRaises(ml004.EvaluationError):
            self.run_once(read_labels=never_read, ids=self.ids + (self.ids[0],))
        never_read.assert_not_called()

    def test_failed_label_read_retains_claim_for_next_invocation(self):
        def broken(ids):
            self.assertTrue((self.audit / 'claim.json').is_file())
            raise RuntimeError('synthetic input failure')

        with self.assertRaises(RuntimeError):
            self.run_once(read_labels=broken)
        self.assertFalse((self.audit / 'result.json').exists())
        never_read = Mock(side_effect=AssertionError('second access after failure'))
        with self.assertRaises((FileExistsError, ml004.EvaluationError)):
            self.run_once(read_labels=never_read)
        never_read.assert_not_called()

    def test_unaligned_or_invalid_model_output_cannot_publish_result(self):
        for case in ('missing_id', 'extra_id', 'nan', 'above_one'):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as folder:
                scores = dict.fromkeys(self.ids, 0.5)
                if case == 'missing_id':
                    scores.pop(self.ids[0])
                elif case == 'extra_id':
                    scores[customer(101)] = 0.5
                elif case == 'nan':
                    scores[self.ids[0]] = float('nan')
                else:
                    scores[self.ids[0]] = 1.01
                with self.assertRaises(ml004.EvaluationError):
                    ml004.evaluate_once(
                        Path(folder), RUN, self.ids, read_labels=lambda ids: self.labels,
                        score_model=lambda ids: scores, environment=self.env, verify_before_publish=Mock())
                self.assertFalse((Path(folder) / RUN / 'ml004/result.json').exists())

    def test_cli_without_registered_inputs_exits_without_metrics(self):
        from contextlib import redirect_stderr, redirect_stdout

        output = io.StringIO()
        with patch.object(ml004, 'local_registry', return_value=self.ledger), \
                redirect_stdout(output), redirect_stderr(output):
            status = ml004.main([])
        self.assertEqual(status, 2)
        self.assertIn('preregistration pending', output.getvalue())
        self.assertNotIn('"roc_auc":', output.getvalue())
        self.assertFalse(any(self.ledger.iterdir()))


def public_raw_fixture(root, customer_ids, buyer_ids, history_extra=(), s0_extra=()):
    from collections import defaultdict
    from datetime import datetime, timedelta, timezone
    from src.measurement.timeparse import parse_datetime
    from src.decision.observation_contract import (
        event_content_digest, event_content_hash, verify_event_run,
    )

    def write_source(raw, run_id, rows):
        days = defaultdict(list)
        kst = timezone(timedelta(hours=9))
        for row in rows:
            day = parse_datetime(row["timestamp"]).astimezone(kst).date().isoformat()
            days[day].append(row)
        files = []
        digest = hashlib.sha256()
        for day in sorted(days):
            relative = Path("events") / ("date=" + day) / "part-0000.jsonl"
            part = raw / relative
            part.parent.mkdir(parents=True)
            part.write_text("".join(json.dumps(row) + "\n" for row in days[day]), encoding="utf-8")
            files.append(relative.as_posix())
            digest.update(part.name.encode() + part.read_bytes())
        runs = raw / "runs"
        runs.mkdir()
        record = {"run_id": run_id, "parent_run_id": None, "rows": len(rows), "rejected": 0,
                  "files": files, "sha256": digest.hexdigest(), "sources": {"simulator": len(rows)}}
        (runs / f"run-{run_id}.json").write_text(json.dumps(record), encoding="utf-8")
        return verify_event_run(raw, run_id)

    start = datetime(2026, 1, 3, tzinfo=timezone.utc)
    end = start + timedelta(days=42)
    visit_at = start - timedelta(hours=1)
    history_rows = [
        dict(customer_id=cid, event_id="e" + cid, event_type="session_start",
             timestamp=visit_at.isoformat(), random_seed=20260910) for cid in customer_ids
    ]
    history_rows.extend(history_extra)
    branch_rows = [
        dict(customer_id=cid, event_id="p" + cid, event_type="purchase", order_amount=2,
             order_id="o" + cid, timestamp=start.isoformat(), random_seed=20260910) for cid in buyer_ids
    ]
    branch_rows.extend(s0_extra)
    main, branch = root / "raw/main", root / "branches/S0/raw"
    hist = write_source(main, "head-A", history_rows)
    s0 = write_source(branch, "S0-B", branch_rows)
    hashes = [event_content_hash(row) for row in history_rows]
    s0.update(history_head_run_id=hist["run_id"], history_link_status="ok", public_stream_complete=True,
              snapshot_until=start.isoformat(), summary_start=start.isoformat(), summary_end=end.isoformat(),
              history_content=event_content_digest(hashes),
              public_stream_content=event_content_digest(hashes + [event_content_hash(r) for r in branch_rows]))
    audit = dict(status="ok", run_id=s0["run_id"], root=str(branch), rejected=0, label_window_complete=True,
                 writing_complete=True, read_complete=True, purchase_generated=True,
                 window_start=start.isoformat(), window_end=end.isoformat(),
                 observation_start=start.isoformat(), observation_end=end.isoformat())
    meta = {"run_id": root.name, "label_window_days": 42,
            "timeline": {"t1": (start - timedelta(days=42)).isoformat(), "t2": start.isoformat(), "end": end.isoformat()},
            "event_read_evidence": {"t2": hist}, "raw_roots": {"main": str(main), "S0": str(branch)}}
    detail = dict(strategy_id="S0", n_targeted=0, purchase_generated={"value": True},
                  event_read_evidence=s0, economics_input_observation={"observation": audit})
    return meta, {"run_id": root.name, "strategy_details": {"S0": detail}}, history_rows, branch_rows


@unittest.skipUnless(importlib.util.find_spec("pandas"), "pandas unavailable")
class RawLabelTests(unittest.TestCase):
    """Synthetic public partitions with producer-format Sink records and byte hashes."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / "SP-fixture"
        self.run_meta, self.comparison, self.history_rows, self.branch_rows = public_raw_fixture(
            self.root, ("a", "b"), ("a",))
        self.detail = self.comparison["strategy_details"]["S0"]

    def labels(self):
        return ml004.read_s0_labels(self.run_meta,self.comparison,self.root,["a","b","unknown"], test_candidates={"a", "b", "unknown"}, rct_assignments={})

    def test_same_verified_rows_as_labels(self):
        self.assertEqual(self.labels(), {"a":0,"b":1})

    def test_verified_public_raw_can_be_relocated_without_changing_producer_metadata(self):
        import shutil
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder).resolve() / self.root.name
            shutil.copytree(self.root, copy)
            labels = ml004.read_s0_labels(self.run_meta, self.comparison, copy, ["a", "b", "unknown"], test_candidates={"a", "b", "unknown"}, rct_assignments={})
            self.assertEqual(labels, {"a": 0, "b": 1})

    def test_same_event_id_with_different_content_is_rejected(self):
        from src.decision.observation_contract import event_content_digest, event_content_hash, verify_event_run
        root = self.root / "branches/S0/raw"
        part = next((root / "events").glob("date=*/part-*.jsonl"))
        copy = dict(self.branch_rows[0], customer_id="b")
        with part.open("a", encoding="utf-8") as out:
            out.write(json.dumps(copy) + "\n")
        record = root / "runs/run-S0-B.json"
        stored = read_json(record)
        stored.update(rows=2, sources={"simulator": 2},
                      sha256=hashlib.sha256(part.name.encode() + part.read_bytes()).hexdigest())
        record.write_text(json.dumps(stored))
        evidence = self.detail["event_read_evidence"]
        disk = verify_event_run(root, evidence["run_id"])
        self.assertEqual(disk["status"], "ok")
        evidence.update({key: disk[key] for key in ("fingerprints", "raw_rows", "n_files")})
        evidence["public_stream_content"] = event_content_digest(
            [event_content_hash(r) for r in [*self.history_rows, *self.branch_rows, copy]])
        with self.assertRaisesRegex(ValueError, "conflicting copies"):
            self.labels()

    def test_self_claimed_complete_cannot_replace_raw(self):
        self.detail["event_read_evidence"]["public_stream_content"]["sha256"]="0"*64
        with self.assertRaises(ValueError):
            self.labels()

    def test_mixed_subrun_and_missing_observation_rejected(self):
        self.detail["economics_input_observation"]["observation"]["run_id"]="head-A"
        with self.assertRaises(ValueError):
            self.labels()

    def test_linked_run_record_and_wrong_folder_rejected(self):
        self.run_meta["raw_roots"]["main"]=str(self.root/"raw")
        with self.assertRaises(ValueError):
            self.labels()
        self.run_meta["raw_roots"]["main"]=str(self.root/"raw"/"main")
        path=self.root/"raw"/"main"/"runs"/"run-head-A.json"
        target=path.with_suffix(".txt")
        path.rename(target)
        path.symlink_to(target)
        with self.assertRaises(ValueError):
            self.labels()

    def replace_branch_event(self, **changes):
        import hashlib
        import json
        from src.decision.observation_contract import event_content_digest, event_content_hash, verify_event_run
        root = self.root / "branches/S0/raw"
        part = next((root / "events").glob("date=*/part-*.jsonl"))
        row = dict(self.branch_rows[0], **changes)
        part.write_text(json.dumps(row) + "\n", encoding="utf-8")
        record = root / "runs/run-S0-B.json"
        stored = json.loads(record.read_text(encoding="utf-8"))
        stored["sha256"] = hashlib.sha256(part.name.encode() + part.read_bytes()).hexdigest()
        record.write_text(json.dumps(stored), encoding="utf-8")
        proof = self.detail["event_read_evidence"]
        proof["fingerprints"] = verify_event_run(root, proof["run_id"])["fingerprints"]
        proof["public_stream_content"] = event_content_digest(
            [event_content_hash(r) for r in [*self.history_rows, row]])

    def test_treated_event_contradicts_the_s0_declaration(self):
        self.replace_branch_event(event_type="push_sent", treatment_id="T1")
        with self.assertRaisesRegex(ValueError, "treatment exposure"):
            self.labels()

    def test_mixed_commerce_row_even_when_file_hashes_recomputed(self):
        self.replace_branch_event(random_seed=None)
        with self.assertRaisesRegex(ValueError, "mixed source"):
            self.labels()

    def test_window_rejections_and_wrong_s0_assignment_are_blocked(self):
        import copy
        for key, value in (("observation_end","2026-01-03T00:00:00+00:00"),
                           ("read_complete",False),("rejected",1),("purchase_generated",False)):
            with self.subTest(key=key):
                saved = copy.deepcopy(self.detail["economics_input_observation"]["observation"])
                self.detail["economics_input_observation"]["observation"][key] = value
                with self.assertRaises(ValueError):
                    self.labels()
                self.detail["economics_input_observation"]["observation"] = saved
        self.detail["n_targeted"] = 1
        with self.assertRaises(ValueError):
            self.labels()


class SyntheticPredictionTable:
    """A fixed scoring fixture so the file/receipt tests do not train a model."""
    def predict_proba(self, frame):
        import numpy as np

        positive = (frame["visits"] >= 52).astype(float)
        return np.column_stack((1.0 - positive, positive))


def synthetic_approvals(stack, ledger, model_pins, dev_digest, environment, comments):
    # Replace only external approval/provenance and the identities of the synthetic files.
    stack.enter_context(patch.object(ml004, 'H1_FILES', model_pins))
    stack.enter_context(patch.object(ml004, 'DEV_ROSTER', dev_digest))
    stack.enter_context(patch.object(ml004, 'local_registry', return_value=ledger))
    checkout = stack.enter_context(patch.object(ml004, 'checkout_evidence', return_value=environment.copy()))
    stack.enter_context(patch.object(ml004, 'published_gate3_commit', return_value={'type': 'commit', 'sha': 'b' * 40}))
    gh = stack.enter_context(patch.object(ml004, '_gh'))
    gh.side_effect = lambda *args: [comments] if '--paginate' in args else {}
    return checkout


def run_registered_cold(ledger, model_pins, dev_digest, environment, comments):
    """A fresh interpreter with the same synthetic evidence as the in-process tests."""
    from contextlib import ExitStack, redirect_stderr, redirect_stdout
    import sys

    if 'src' in sys.modules:
        raise AssertionError('registered fixture started with preloaded project dependencies')
    with ExitStack() as stack:
        synthetic_approvals(stack, ledger, model_pins, dev_digest, environment, comments)
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            status = ml004.main([])
        (ledger.parent / 'cold-cli-output.txt').write_text(out.getvalue(), encoding='utf-8')
    raise SystemExit(status)


@unittest.skipUnless(all(importlib.util.find_spec(p) for p in ('pandas', 'sklearn', 'pyarrow')),
                     'full synthetic file integration requires pandas, scikit-learn and pyarrow')
class RegisteredExecutionTests(unittest.TestCase):
    """From the CLI function through the real frozen model and public S0 input readers."""

    def setUp(self):
        from contextlib import ExitStack
        from unittest.mock import patch
        import socket
        import pandas as pd
        from src.decision import churn, feature_store, model_store

        stack = self.enterContext(ExitStack())
        root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.ledger = root / 'ledger'
        self.ledger.mkdir()
        locations = {
            role: root / role / (ml004.DEV_RUN if role in ('models', 'development') else RUN)
            for role in ('results', 'features', 'data', 'models', 'development')
        }
        for path in locations.values():
            path.mkdir(parents=True)
        self.files = locations
        self.ids = tuple(customer(i) for i in range(1, 103))
        self.buyers = self.ids[:52]
        method = getattr(self, self._testMethodName)
        self.meta, comparison, _, _ = public_raw_fixture(
            locations['data'], self.ids, self.buyers, self.history_extra(), getattr(method, 's0_extra', ()))
        t1 = pd.Timestamp(self.meta['timeline']['t1']).tz_convert('Asia/Seoul')
        assignment_file = locations['data'] / 'assignments' / t1.strftime('T0-%Y%m%d.json')
        assignment_file.parent.mkdir()
        assignment_file.write_text(json.dumps({'kind': 'exploration_rct', 'includes_control': True,
                                               'assigned_at': t1.isoformat(), 'assignments': {customer(2000): 'T0', customer(3): 'T0',
                                                                            customer(2001): 'T1'}}))
        self.meta['assignment_files'] = {'rct': str(assignment_file)}
        dev = roster((customer(1), 't_prior', 'train', ''), (customer(2), 't1', 'validation', ''))
        (locations['development'] / 'split_roster.csv').write_bytes(dev)
        new = roster((customer(1000), 't_prior', 'train', ''), (customer(2000), 't1', 'validation', ''),
                     (customer(3), 't1', 'excluded', 'no_feature_or_label'),
                     (customer(2001), 't1', 'excluded', 'rct_treated'),
                     *((cid, 't2', 'test', '', 'T0' if cid == customer(3) else '') for cid in reversed(self.ids)))
        (locations['results'] / 'split_roster.csv').write_bytes(new)
        features = pd.DataFrame({'visits': range(len(self.ids))},
                                index=pd.Index(self.ids, name='customer_id'))
        features.attrs['event_read_evidence'] = self.meta['event_read_evidence']['t2']
        table = feature_store.write_table(locations['features'], 'features_t2', features,
                                          feature_version=ml004.FEATURE_VERSION,
                                          cutoff_time=self.meta['timeline']['t2'])
        self.environment = {'evaluation_commit': 'a' * 40, 'producer_commit': 'b' * 40,
                            'simulator_commit': 'c' * 40, 'worktree_status_exit': 0,
                            'worktree_status': '', 'frozen_diff_exit': 0}
        by_origin = {origin: {'status': 'ok', 'observation_complete': True, 'roles': {role: n},
                              'n_eligible': n, 'labels_used_for_roles': origin != 't2'}
                     for origin, role, n in [('t_prior', 'train', 1), ('t1', 'validation', 1),
                                             ('t2', 'test', len(self.ids))]}
        by_origin['t1'].update(roles={'validation': 1, 'excluded': 2}, n_eligible=3)
        by_origin['t2']['index_time'] = '2026-01-03T09:00:00.000000+09:00'
        self.meta.update(
            seed=20260910,
            provenance={'repo_commit': self.environment['producer_commit'],
                        'simulator_commit': self.environment['simulator_commit'], 'require_clean': True,
                        'repo_worktree_dirty': False, 'repo_changed_during_run': False, 'null_reason': None},
            models_loaded_from={'trained_run': ml004.DEV_RUN, 'path': str(locations['models']),
                                'kinds': ['churn', 'clv', 'clv_12m', 'uplift']},
            split_roster={'status': 'ok', 'version': 'split-roster-v1', 'file': 'split_roster.csv',
                          'file_sha256': ml004.sha(new), 'origins': by_origin,
                          'inputs': {'observation_evidence': 'ok'}, 'n_rows': len(self.ids) + 4,
                          'official_test': {'status': 'candidate', 'reasons': [], 'n_test': len(self.ids),
                                            'temporal_holdout': {'official_test_known': True,
                                                                 'n_official_test_evaluated': 0}},
                          'feature_store': {'features_t2': {'status': 'ok', 'rows': len(features),
                                                            'file_sha256': table['file_sha256']}}},
        )
        model = churn.ChurnModel('hist_gb', SyntheticPredictionTable(), 0.5, ['visits'])
        record = model_store.save_model(locations['models'], 'churn', model, model_version='fixture',
                                        dataset_version='fixture', feature_version=ml004.FEATURE_VERSION,
                                        extra={'run_id': ml004.DEV_RUN})
        model_store.write_manifest(locations['models'], {'churn': record}, {'run_id': ml004.DEV_RUN})
        model_pins = {name: ml004.sha((locations['models'] / name).read_bytes()) for name in ml004.H1_FILES}
        self.comments = []
        self.checkout = synthetic_approvals(stack, self.ledger, model_pins, ml004.sha(dev), self.environment, self.comments)
        comparison_bytes = json.dumps(comparison).encode()
        (locations['results'] / 'strategy_comparison.json').write_bytes(comparison_bytes)
        self.plan = {**{role: str(path) for role, path in locations.items()},
                     'run_id': RUN, 'executor': socket.gethostname(), 'ledger': str(self.ledger),
                     'evaluation_commit': self.environment['evaluation_commit'], 'evaluation_pr': 101,
                     'simulator_commit': self.environment['simulator_commit'], 'roster_sha256': ml004.sha(new),
                     'feature_manifest_sha256': ml004.sha((locations['features'] / 'manifest.json').read_bytes()),
                     'comparison_sha256': ml004.sha(comparison_bytes)}
        provenance_record = {"run_id": RUN, "status": "ok", "model_source": "loaded (재학습 없음)",
                             "loaded_from": str(locations["models"]), "model_sha256": model_pins["churn.pkl"],
                             "trained_run": ml004.DEV_RUN}
        data = json.dumps(provenance_record).encode()
        (locations["results"] / "churn_eval.json").write_bytes(data)
        self.plan["churn_eval_sha256"] = ml004.sha(data)
        self.register()

    @staticmethod
    def _history_case(*exposures, s0_extra=()):
        """Declare the history before setUp creates run, Feature and model fingerprints."""
        def decorate(test):
            test.history_exposures = exposures
            test.s0_extra = s0_extra
            return test
        return decorate

    def history_extra(self):
        anchor = (2001, '2025-11-22T09:00:00+09:00', 'T1')
        cases = (anchor, *getattr(getattr(self, self._testMethodName), 'history_exposures', ()))
        events = []
        for i, (customer_number, when, treatment, *overrides) in enumerate(cases, start=1):
            event = {'event_id': f'00000000-0000-4000-8000-{i:012x}',
                     'customer_id': customer(customer_number), 'event_type': 'push_sent',
                     'timestamp': when, 'random_seed': 20260910, 'campaign_id': 'CMP-20251122-001'}
            if treatment is not None:
                event.update(treatment_id=treatment, treatment_group='treatment',
                             experiment_id='EXP-20251122-01')
            if overrides:
                event.update(overrides[0])
            events.append(event)
        return events

    def assert_rct_exposure_blocks_scoring(self):
        with patch('src.decision.churn.predict_churn_proba',
                   side_effect=AssertionError('attempted scoring despite exposure')) as predict:
            code, out = self.invoke()
        self.assertEqual(code, 2, out)
        self.assertIn('t2/test customer exposed to an exploration RCT treatment', out)
        self.assertNotIn('"roc_auc"', out)
        predict.assert_not_called()
        attempt = self.ledger / RUN / 'ml004'
        self.assertTrue((attempt / 'claim.json').is_file())
        self.assertFalse((attempt / 'result.json').exists())
        self.assertFalse((attempt / 'cohort.json').exists())

    @_history_case((3, '2025-11-22T09:00:00+09:00', 'T1'))
    def test_main_exposure_at_t1_refutes_untreated_test_role(self):
        # Exactly t1 in KST. Customer 3 remains in ML-004 after H1 exclusion.
        self.assert_rct_exposure_blocks_scoring()

    @_history_case((1, '2026-01-02T23:59:59.999999+00:00', 'T1'))
    def test_main_exposure_on_candidate_excluded_by_h1_still_refutes_test_roster(self):
        # Customer 1 was in H1 training. The signed new t2/test roster still declares this customer untreated.
        self.assert_rct_exposure_blocks_scoring()

    @_history_case((3, '2025-11-22T00:00:00+00:00', None, {'campaign_id': 'CMP-20251122-999'}),
                   (3, '2025-11-22T08:59:59.999999+09:00', 'T1'))
    def test_main_operations_campaign_and_pre_rct_exposure_preserve_registered_cohort(self):
        # The operational push has no experimental assignment, and the assigned push is 1µs before t1.
        code, out = self.invoke()
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)['status'], 'completed')
        cohort = read_json(self.ledger / RUN / 'ml004/cohort.json')
        self.assertEqual(cohort['n'], 100)
        pairs = ''.join(f'{cid}\t{int(cid not in self.buyers)}\n' for cid in self.ids[2:])
        self.assertEqual(cohort['pair_sha256'], hashlib.sha256(pairs.encode()).hexdigest())

    def assert_linked_rct_evidence_stops_before_s0(self, *, candidate_before_anchor=False):
        from src.measurement import sink

        read_events = sink.read_events
        main_root = self.files['data'] / 'raw/main'
        branch_root = self.files['data'] / 'branches/S0/raw'
        observed_roots = []
        anchor_seen = []

        def read_synthetic_history(root):
            root = Path(root)
            observed_roots.append(root)
            self.assertEqual(root, main_root, 'S0 was read before the RCT contradiction was resolved')
            rows = list(read_events(root))
            if candidate_before_anchor:
                # Move the trusted treated customer's anchor behind the test candidate's evidence.
                # The producer content digest sorts row hashes; row contents/identities stay identical.
                def is_anchor(row):
                    return (row['customer_id'] == customer(2001)
                            and row.get('experiment_id') == 'EXP-20251122-01'
                            and row.get('treatment_id') == 'T1')
                self.assertTrue(any(map(is_anchor, rows)))
                rows.sort(key=is_anchor)
                anchor_seen.append(True)
            return iter(rows)

        with patch.object(sink, 'read_events', side_effect=read_synthetic_history), \
             patch('src.orchestration.branch_invariance.verify_branch_read') as branch, \
             patch('src.decision.features.sprint_table.build_outcomes') as outcomes, \
             patch('src.decision.churn.predict_churn_proba') as score:
            code, output = self.invoke()
        self.assertEqual(code, 2, output)
        self.assertIn('unresolved or contradictory exploration RCT evidence for t2/test', output)
        self.assertNotIn('"roc_auc"', output)
        self.assertIn(main_root, observed_roots)
        self.assertNotIn(branch_root, observed_roots)
        if candidate_before_anchor:
            self.assertTrue(anchor_seen)
        branch.assert_not_called()
        outcomes.assert_not_called()
        score.assert_not_called()
        attempt = self.ledger / RUN / 'ml004'
        self.assertTrue((attempt / 'claim.json').is_file())
        self.assertFalse((attempt / 'cohort.json').exists())
        self.assertFalse((attempt / 'result.json').exists())

    @_history_case((3, '2025-11-22T09:00:00+09:00', None,
                    {'experiment_id': 'EXP-20251122-01', 'campaign_id': 'CMP-20251122-001'}))
    def test_matching_rct_identity_without_arm_or_group_blocks(self):
        self.assert_linked_rct_evidence_stops_before_s0()

    @_history_case((3, '2025-11-22T09:00:00+09:00', 'T1',
                    {'event_type': 'purchase', 'order_id': 'O20251122-000003', 'order_amount': 2}))
    def test_rct_purchase_alone_can_contradict_t2_test(self):
        # Only a purchase, no direct push or coupon to this candidate.
        self.assert_linked_rct_evidence_stops_before_s0()

    @_history_case((3, '2025-11-22T09:00:00+09:00', None,
                    {'experiment_id': 'EXP-20251122-01', 'campaign_id': 'CMP-20251122-999'}))
    def test_experiment_match_alone_without_a_resolved_arm_blocks(self):
        self.assert_linked_rct_evidence_stops_before_s0()

    @_history_case((3, '2025-11-22T09:00:00+09:00', None,
                    {'experiment_id': None, 'campaign_id': 'CMP-20251122-001'}))
    def test_campaign_match_alone_without_a_resolved_arm_blocks(self):
        self.assert_linked_rct_evidence_stops_before_s0()

    @_history_case((3, '2025-11-22T09:00:00+09:00', None,
                    {'experiment_id': 'EXP-20251122-01', 'campaign_id': 'CMP-20251122-001'}))
    def test_candidate_evidence_before_anchor_still_blocks_before_s0(self):
        self.assert_linked_rct_evidence_stops_before_s0(candidate_before_anchor=True)

    # The t1 anchor identifies experiment 01 and campaign 001. Only this purchase
    # associates that experiment with a second campaign (002). Customer 2001 is
    # assigned T1; customer 3 is a t2/test candidate assigned T0.
    @staticmethod
    def _second_campaign_purchase(when):
        return (2001, when, 'T1', {'event_type': 'purchase', 'order_id': 'O20251122-002001',
                                   'order_amount': 2, 'experiment_id': 'EXP-20251122-01',
                                   'campaign_id': 'CMP-20251122-002'})

    _second_campaign_push = (3, '2025-11-22T09:00:00+09:00', None,
                             {'campaign_id': 'CMP-20251122-002'})

    @_history_case(_second_campaign_purchase('2025-11-22T00:00:00Z'), _second_campaign_push)
    def test_anchored_experiment_purchase_links_second_campaign_before_candidate(self):
        self.assert_linked_rct_evidence_stops_before_s0()

    @_history_case(_second_campaign_push, _second_campaign_purchase('2025-11-22T00:00:00Z'))
    def test_candidate_before_anchored_experiment_purchase_also_blocks(self):
        # Same partition and instant as above; only the order of these two rows changes.
        self.assert_linked_rct_evidence_stops_before_s0()

    @_history_case(_second_campaign_push, _second_campaign_purchase('2026-01-02T23:59:59.999999Z'))
    def test_last_main_instant_can_link_second_campaign(self):
        self.assert_linked_rct_evidence_stops_before_s0()

    @_history_case(
        _second_campaign_purchase('2025-11-22T00:00:01Z'),
        (3, '2025-11-22T00:00:02Z', 'T0',
         {'event_type': 'purchase', 'order_id': 'O20251122-000003', 'order_amount': 2,
          'treatment_group': 'control', 'experiment_id': None, 'campaign_id': 'CMP-20251122-002'}),
        (4, '2025-11-22T00:00:02Z', None, {'campaign_id': 'CMP-20251122-999'}),
    )
    def test_linked_campaign_control_purchase_and_unrelated_push_keep_cohort(self):
        self.assert_registered_cohort_preserved()

    @_history_case(
        _second_campaign_purchase('2025-11-22T00:00:01Z'),
        (2001, '2025-11-22T00:00:01Z', 'T1',
         {'event_type': 'purchase', 'order_id': 'O20251122-002002', 'order_amount': 2,
          'experiment_id': 'EXP-20251122-77', 'campaign_id': 'CMP-20251122-002'}),
        (2001, '2025-11-22T00:00:01Z', 'T1',
         {'event_type': 'purchase', 'order_id': 'O20251122-002003', 'order_amount': 2,
          'experiment_id': 'EXP-20251122-77', 'campaign_id': 'CMP-20251122-999'}),
        (4, '2025-11-22T00:00:01Z', None, {'campaign_id': 'CMP-20251122-999'}),
    )
    def test_shared_campaign_arm_and_time_do_not_anchor_another_experiment(self):
        self.assert_registered_cohort_preserved()

    @_history_case(
        _second_campaign_purchase('2025-11-21T23:59:59.999999Z'), _second_campaign_push,
        s0_extra=({
            'customer_id': customer(2001), 'event_id': '00000000-0000-4000-8000-00000000e0b0',
            'event_type': 'purchase', 'order_id': 'O20260103-002001', 'order_amount': 2,
            'experiment_id': 'EXP-20251122-01', 'campaign_id': 'CMP-20251122-002',
            'timestamp': '2026-01-03T00:00:00Z', 'random_seed': 20260910,
        },),
    )
    def test_purchase_before_t1_or_on_s0_at_t2_does_not_link_main_campaign(self):
        # Both purchases fall outside the main-stream [t1, t2) RCT interval.
        self.assert_registered_cohort_preserved()

    @_history_case(
        (3, '2025-11-22T09:00:00+09:00', 'T0',
         {'treatment_group': 'control', 'experiment_id': 'EXP-20251122-01', 'campaign_id': 'CMP-20251122-001',
          'event_type': 'purchase', 'order_id': 'O20251122-000004', 'order_amount': 2}),
        (4, '2025-11-22T09:00:00+09:00', None, {'experiment_id': None, 'campaign_id': 'CMP-20251122-999'}),
        (5, '2025-11-22T08:59:59.999999+09:00', None,
         {'experiment_id': 'EXP-20251122-01', 'campaign_id': 'CMP-20251122-001'}),
    )
    def test_consistent_control_unrelated_campaign_and_pre_t1_evidence_keep_fixed_cohort(self):
        self.assert_registered_cohort_preserved()

    def assert_registered_cohort_preserved(self):
        code, output = self.invoke()
        self.assertEqual(code, 0, output)
        self.assertEqual(json.loads(output)['status'], 'completed')
        cohort = read_json(self.ledger / RUN / 'ml004/cohort.json')
        pairs = ''.join(f'{cid}\t{int(cid not in self.buyers)}\n' for cid in self.ids[2:])
        self.assertEqual((cohort['n'], cohort['pair_sha256']), (100, hashlib.sha256(pairs.encode()).hexdigest()))

    @_history_case((3, '2025-11-22T09:00:00+09:00', None,
                    {'experiment_id': 'EXP-20251122-77', 'campaign_id': 'CMP-20251122-999'}))
    def test_unmapped_experiment_with_missing_assignment_stops_before_s0(self):
        self.assert_linked_rct_evidence_stops_before_s0()

    def register(self):
        meta_bytes = json.dumps(self.meta).encode()
        (self.files['results'] / 'run_meta.json').write_bytes(meta_bytes)
        self.plan['run_meta_sha256'] = ml004.sha(meta_bytes)
        blob = json.dumps(self.plan).encode()
        (self.ledger / 'registration.json').write_bytes(blob)
        digest = ml004.sha(blob)
        self.comments[:] = [
            {'id': 1, 'issue_url': ml004.ISSUE, 'user': {'login': 'kwung0206'},
             'body': ml004.registration_text(self.plan, digest),
             'created_at': '2000-01-01T00:00:00Z', 'updated_at': '2000-01-01T00:00:00Z'},
            {'id': 2, 'issue_url': ml004.ISSUE, 'user': {'login': 'Danto7632'},
             'body': ml004.approval_text(digest, 1), 'created_at': '2000-01-02T00:00:00Z',
             'updated_at': '2000-01-02T00:00:00Z'},
        ]

    def invoke(self):
        from contextlib import redirect_stdout, redirect_stderr

        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            code = ml004.main([])
        return code, output.getvalue()

    def test_registered_synthetic_run_in_a_fresh_interpreter(self):
        from multiprocessing import get_context

        child = get_context('spawn').Process(target=run_registered_cold, args=(
            self.ledger, ml004.H1_FILES, ml004.DEV_ROSTER, self.environment, self.comments))
        child.start()
        try:
            child.join(30)
            self.assertFalse(child.is_alive(), 'cold synthetic evaluation timed out')
            output = (self.ledger.parent / 'cold-cli-output.txt').read_text(encoding='utf-8')
            self.assertEqual(child.exitcode, 0, output)
            self.assertEqual(json.loads(output)['status'], 'completed')
            attempt = self.ledger / RUN / 'ml004'
            self.assertEqual(read_json(attempt / 'result.json')['n'], 100)
        finally:
            if child.is_alive():
                child.terminate()
                child.join()
            child.close()

    def test_registered_one_off_reads_pinned_files_and_real_s0_observations(self):
        code, output = self.invoke()
        self.assertEqual(code, 0, output)
        self.assertEqual(json.loads(output)['status'], 'completed')
        evidence = self.ledger / RUN / 'ml004'
        cohort = read_json(evidence / 'cohort.json')
        self.assertEqual(cohort['n'], 100)
        self.assertEqual(cohort['n_missing_labels'], 0)
        pairs = ''.join(f'{cid}\t{int(cid not in self.buyers)}\n' for cid in self.ids[2:])
        self.assertEqual(cohort['pair_sha256'], hashlib.sha256(pairs.encode()).hexdigest())
        record = read_json(evidence / 'result.json')
        self.assertGreater(record['roc_auc'], 0.78)
        claim = read_json(evidence / 'claim.json')
        self.assertEqual(claim['n_excluded_h1_fit'], 2)
        code, output = self.invoke()
        self.assertNotEqual(code, 0)
        self.assertNotIn('"roc_auc"', output)

    def test_unconfirmed_or_wrong_run_fails_before_labels_and_claim(self):
        self.comments.pop()
        code, output = self.invoke()
        self.assertNotEqual(code, 0)
        self.assertNotIn('"roc_auc"', output)
        self.assertFalse((self.ledger / RUN / 'ml004').exists())
        self.meta['run_id'] = ml004.DEV_RUN
        self.register()
        code, output = self.invoke()
        self.assertNotEqual(code, 0)
        self.assertNotIn('"roc_auc"', output)
        self.assertFalse((self.ledger / RUN / 'ml004').exists())

    def test_changed_feature_file_cannot_reach_outcomes(self):
        part = self.files['features'] / 'features_t2.parquet'
        part.write_bytes(part.read_bytes() + b'injected synthetic corruption')
        code, output = self.invoke()
        self.assertNotEqual(code, 0)
        self.assertNotIn('"roc_auc"', output)
        self.assertFalse((self.ledger / RUN / 'ml004').exists())

    def test_invalid_producer_metadata_never_opens_outcomes(self):
        from copy import deepcopy
        original = deepcopy(self.meta)
        cases = [
            ('seed', 42),
            ('provenance.simulator_commit', '0' * 40),
            ('provenance.repo_worktree_dirty', True),
            ('split_roster.file_sha256', '0' * 64),
            ('split_roster.official_test.status', 'withheld'),
            ('split_roster.official_test.temporal_holdout.official_test_known', False),
            ('split_roster.official_test.temporal_holdout.n_official_test_evaluated', 1),
            ('split_roster.official_test.temporal_holdout.n_official_test_evaluated', False),
            ('split_roster.official_test.n_test', 100),
            ('split_roster.origins.t2.labels_used_for_roles', True),
        ]
        with patch.object(ml004, 'read_s0_labels') as labels:
            for field, value in cases:
                with self.subTest(field=field, value=value):
                    self.meta = deepcopy(original)
                    target = self.meta
                    *parents, key = field.split('.')
                    for parent in parents:
                        target = target[parent]
                    target[key] = value
                    self.register()
                    code, out = self.invoke()
                    self.assertEqual(code, 2, out)
                    self.assertNotIn('"roc_auc":', out)
                    self.assertFalse((self.ledger / RUN / 'ml004').exists())
            labels.assert_not_called()

    def test_resigned_roster_with_shifted_origin_stops_before_labels(self):
        with patch.object(ml004, 'read_s0_labels') as labels:
            for stamp in ('2026-01-03T00:00:00.000001Z', '2026-01-03T00:00:00.000000001Z',
                          '2026-01-03T00:00:00'):
                with self.subTest(stamp=stamp):
                    self.meta['split_roster']['origins']['t2']['index_time'] = stamp
                    self.register()
                    status, output = self.invoke()
                    self.assertEqual(status, 2, output)
                    self.assertNotIn('"roc_auc"', output)
                    self.assertFalse((self.ledger / RUN / 'ml004').exists())
            labels.assert_not_called()

    def test_t1_assignment_contradicts_test_role_before_s0_labels(self):
        roster_path = self.files["results"] / "split_roster.csv"
        roster_bytes = roster_path.read_bytes().replace(b"t1,excluded,no_feature_or_label,T0", b"t1,excluded,rct_treated,T1")
        roster_path.write_bytes(roster_bytes)
        self.meta["split_roster"]["file_sha256"] = self.plan["roster_sha256"] = ml004.sha(roster_bytes)
        path = Path(self.meta["assignment_files"]["rct"])
        record = read_json(path)
        record["assignments"][customer(3)] = "T1"
        path.write_text(json.dumps(record))
        self.register()
        with patch.object(ml004, "read_s0_labels") as labels:
            status, output = self.invoke()
        self.assertEqual(status, 2, output)
        self.assertIn("t2/test customer disagrees", output)
        self.assertNotIn('"roc_auc"', output)
        self.assertFalse((self.ledger / RUN).exists())
        labels.assert_not_called()

    def test_parquet_row_cutoff_differs_from_signed_manifest(self):
        from datetime import datetime, timezone
        import pyarrow as pa
        import pyarrow.parquet as pq

        path = self.files['features'] / 'features_t2.parquet'
        table = pq.read_table(path)
        field = table.schema.field('feature_cutoff_time')
        cutoffs = table['feature_cutoff_time'].to_pylist()
        cutoffs[-1] = datetime(2026, 1, 4, tzinfo=timezone.utc)
        table = table.set_column(table.schema.get_field_index(field.name), field, pa.array(cutoffs, type=field.type))
        pq.write_table(table, path)
        file_sha = ml004.sha(path.read_bytes())
        manifest_path = self.files['features'] / 'manifest.json'
        manifest = read_json(manifest_path)
        manifest['tables']['features_t2']['file_sha256'] = file_sha
        manifest_path.write_text(json.dumps(manifest))
        self.plan['feature_manifest_sha256'] = ml004.sha(manifest_path.read_bytes())
        self.meta['split_roster']['feature_store']['features_t2']['file_sha256'] = file_sha
        self.register()
        with patch.object(ml004, 'read_s0_labels') as labels:
            status, output = self.invoke()
        self.assertEqual(status, 2, output)
        self.assertIn('feature rows disagree', output)
        self.assertNotIn('"roc_auc"', output)
        labels.assert_not_called()

    def test_resigned_feature_cutoff_differs_from_run_t2_by_one_nanosecond(self):
        path = self.files['features'] / 'manifest.json'
        manifest = read_json(path)
        manifest['tables']['features_t2']['feature_cutoff_time'] = '2026-01-03T00:00:00.000000001Z'
        path.write_text(json.dumps(manifest))
        self.plan['feature_manifest_sha256'] = ml004.sha(path.read_bytes())
        self.register()
        with patch.object(ml004, 'read_s0_labels') as labels:
            status, output = self.invoke()
        self.assertEqual(status, 2, output)
        self.assertNotIn('"roc_auc"', output)
        labels.assert_not_called()
        self.assertFalse((self.ledger / RUN / 'ml004').exists())

    def assert_invalid_churn_status(self, producer_status):
        path = self.files['results'] / 'churn_eval.json'
        record = read_json(path)
        if producer_status is None:
            del record['status']
        else:
            record['status'] = producer_status
        path.write_text(json.dumps(record))
        self.plan['churn_eval_sha256'] = ml004.sha(path.read_bytes())
        self.register()
        with patch.object(ml004, 'read_s0_labels') as labels:
            status, output = self.invoke()
        self.assertEqual(status, 2, output)
        self.assertNotIn('"roc_auc"', output)
        self.assertIn('churn producer did not report success', output)
        labels.assert_not_called()
        receipts = self.ledger / RUN / 'ml004'
        self.assertEqual({p.name for p in receipts.iterdir()}, {'claim.json'})

    def test_churn_stage_failed_with_valid_sha(self):
        self.assert_invalid_churn_status('failed')

    def test_churn_stage_not_run_with_valid_sha(self):
        self.assert_invalid_churn_status('not_run')

    def test_churn_stage_missing_with_valid_sha(self):
        self.assert_invalid_churn_status(None)

    def test_module_origin_outside_checkout_rejected_before_opening_labels(self):
        from src.decision import churn
        with patch.object(churn, '__file__', '/other-checkout/src/decision/churn.py'), \
                patch.object(ml004, 'read_s0_labels') as labels:
            status, output = self.invoke()
        self.assertEqual(status, 2, output)
        self.assertIn('outside approved checkout', output)
        self.assertNotIn('"roc_auc"', output)
        self.assertFalse((self.ledger / RUN).exists())
        labels.assert_not_called()

    def assert_changed_checkout_blocks_publication(self, final_evidence):
        self.checkout.side_effect = [dict(self.environment), final_evidence]
        with patch('sklearn.metrics.roc_auc_score', return_value=0.8) as metric:
            status, output = self.invoke()
        metric.assert_called_once()
        self.assertEqual(self.checkout.call_count, 2)
        self.assertEqual(status, 2, output)
        self.assertNotIn('"roc_auc"', output)
        receipts = self.ledger / RUN / 'ml004'
        self.assertEqual({p.name for p in receipts.iterdir()}, {'claim.json', 'cohort.json'})

    def test_late_module_origin_mismatch_suppresses_publication(self):
        from src.decision import churn
        with patch.object(churn.__spec__, 'origin', churn.__spec__.origin):
            def metric(*args):
                churn.__spec__.origin = '/other-checkout/src/decision/churn.py'
                return 0.8
            with patch('sklearn.metrics.roc_auc_score', side_effect=metric) as score:
                status, output = self.invoke()
        score.assert_called_once()
        self.assertEqual(status, 2, output)
        self.assertIn('outside approved checkout', output)
        self.assertNotIn('"roc_auc"', output)
        receipts = self.ledger / RUN / 'ml004'
        self.assertEqual({p.name for p in receipts.iterdir()}, {'claim.json', 'cohort.json'})

    def test_checkout_dirty_at_publication_suppresses_result(self):
        self.assert_changed_checkout_blocks_publication(ml004.EvaluationError('dirty evaluation checkout'))

    def test_commit_changed_at_publication_suppresses_result(self):
        self.assert_changed_checkout_blocks_publication(dict(self.environment, evaluation_commit='f' * 40))

    def test_altered_h1_artifact_is_rejected_before_deserialization(self):
        path = self.files['models'] / 'churn.pkl'
        path.write_bytes(b'wrong model')
        with patch('src.decision.model_store.load_model') as load:
            code, out = self.invoke()
        self.assertEqual(code, 2, out)
        self.assertNotIn('"roc_auc":', out)
        self.assertFalse((self.ledger / RUN / 'ml004').exists())
        load.assert_not_called()

    def test_wrong_producer_model_fingerprint_cannot_open_s0(self):
        path = self.files['results'] / 'churn_eval.json'
        record = read_json(path)
        record['model_sha256'] = '0' * 64
        path.write_text(json.dumps(record))
        self.plan['churn_eval_sha256'] = ml004.sha(path.read_bytes())
        self.register()
        with patch.object(ml004, 'read_s0_labels') as labels:
            code, out = self.invoke()
        self.assertEqual(code, 2, out)
        self.assertNotIn('"roc_auc":', out)
        labels.assert_not_called()
        self.assertTrue((self.ledger / RUN / 'ml004/claim.json').is_file())
        self.assertFalse((self.ledger / RUN / 'ml004/result.json').exists())

    def test_lead_signoff_must_be_unambiguous_current_and_for_this_issue(self):
        from copy import deepcopy
        original = deepcopy(self.comments)
        for field, value in [('user', {'login': 'somebody'}), ('issue_url', ml004.ISSUE + '0'),
                             ('created_at', '1999-01-01T00:00:00Z'), ('body', '> ' + original[1]['body'])]:
            with self.subTest(field=field):
                self.comments[:] = deepcopy(original)
                self.comments[1][field] = value
                code, out = self.invoke()
                self.assertEqual(code, 2, out)
                self.assertFalse((self.ledger / RUN).exists())
        self.comments[:] = [*original, dict(original[0], id=3, body=original[0]['body'] + ' different host')]
        self.assertEqual(self.invoke()[0], 2)
        self.assertFalse((self.ledger / RUN).exists())
        self.comments[:] = [*original, original[1]]
        self.assertEqual(self.invoke()[0], 2)
        self.assertFalse((self.ledger / RUN).exists())


class EvaluationCheckoutTests(unittest.TestCase):
    def test_git_and_merged_pr_checks(self):
        import subprocess
        repo = ml004.ROOT
        head, tag, simulator = (s * 40 for s in 'abc')
        plan = {'evaluation_commit': head, 'simulator_commit': simulator}
        pr = {'mergeCommit': {'oid': head}, 'state': 'MERGED', 'reviewDecision': 'APPROVED',
              'baseRefName': 'main', 'files': [{'path': 'scripts/evaluate_ml004.py'}]}

        for case in ('clean', 'dirty', 'different_digest', 'unapproved', 'not_merged', 'wrong_script',
                     'frozen_diff', 'ancestor', 'wrong_root'):
            calls = []
            def run(command, **kwargs):
                args = tuple(command[3:])
                calls.append(args)
                if (case == 'frozen_diff' and args[0] == 'diff') or (case == 'ancestor' and args[0] == 'merge-base'):
                    raise subprocess.CalledProcessError(1, command)
                outputs = {('rev-parse', '--show-toplevel'): '/' if case == 'wrong_root' else str(repo),
                           ('rev-parse', 'HEAD'): head, ('rev-parse', 'refs/tags/gate3-frozen^{commit}'): tag,
                           ('log', '-1', '--format=%H', tag, '--', 'src/simulator'): simulator,
                           ('status', '--porcelain', '--untracked-files=all'): '?? dirty' if case == 'dirty' else ''}
                return subprocess.CompletedProcess(command, 0, stdout=outputs.get(args, ''))
            review = dict(pr)
            if case == 'unapproved':
                review['reviewDecision'] = ''
            if case == 'not_merged':
                review['state'] = 'OPEN'
            if case == 'wrong_script':
                review['files'] = []
            remote = {'sha': head if case == 'different_digest' else tag}
            with self.subTest(case=case), patch.object(ml004.subprocess, 'run', side_effect=run):
                if case == 'clean':
                    evidence = ml004.checkout_evidence(plan, repo, review, remote)
                    self.assertEqual(evidence['producer_commit'], tag)
                    self.assertEqual(evidence['frozen_diff_exit'], 0)
                    for commit in (head, tag):
                        self.assertIn(('diff', '--quiet', ml004.H1, commit, '--', *ml004.FROZEN), calls)
                else:
                    with self.assertRaises((ml004.EvaluationError, subprocess.CalledProcessError)):
                        ml004.checkout_evidence(plan, repo, review, remote)

    def test_resolves_lightweight_and_annotated_published_tags(self):
        commit = {'type': 'commit', 'sha': 'b' * 40}
        tag = {'type': 'tag', 'sha': 'a' * 40}
        for responses in ([{'object': commit}], [{'object': tag}, {'object': commit}]):
            with patch.object(ml004, '_gh', side_effect=responses):
                self.assertEqual(ml004.published_gate3_commit(), commit)
        with patch.object(ml004, '_gh', return_value={'object': {'type': 'tree'}}):
            with self.assertRaises(ml004.EvaluationError):
                ml004.published_gate3_commit()


class ExplorationWitnessTests(unittest.TestCase):
    def test_unverified_treatment_customer_cannot_identify_a_campaign(self):
        assignments = {customer(1): 'T1', customer(2): 'T0'}
        for observed_cid, observed_arm, at_start in ((customer(1), 'T2', True),
                                                    (customer(1), 'T1', False),
                                                    (customer(3), 'T1', True)):
            with self.subTest(cid=observed_cid, arm=observed_arm, at_start=at_start):
                evidence = ml004.ExplorationRCTEvidence(assignments, {customer(2)})
                evidence.observe({'customer_id': observed_cid, 'campaign_id': 'CMP-20251122-001',
                                  'treatment_id': observed_arm, 'treatment_group': 'treatment'},
                                 exposure=True, at_assignment=at_start)
                evidence.observe({'customer_id': customer(2), 'event_type': 'purchase',
                                  'campaign_id': 'CMP-20251122-999'}, exposure=False, at_assignment=False)
                with self.assertRaisesRegex(ml004.EvaluationError, 'campaign affiliation unverified'):
                    evidence.verify()


class RuntimeCliProcessTests(unittest.TestCase):
    """Exercise Python's real lookup paths for the published script command."""

    def invoke_script(self, *args, pythonpath=None):
        import os
        import subprocess
        import sys

        env = os.environ.copy()
        env.pop('PYTHONPATH', None)
        if pythonpath is not None:
            env['PYTHONPATH'] = str(pythonpath)
        checkout = Path(__file__).resolve().parents[1]
        return subprocess.run(
            [sys.executable, '-B', 'scripts/evaluate_ml004.py', *args],
            cwd=checkout, env=env, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=30, check=False,
        )

    def assert_origin_rejection(self, process):
        self.assertEqual(process.returncode, 2)
        self.assertIn('project package outside approved checkout', process.stderr)
        self.assertNotIn('preregistration pending', process.stderr)
        self.assertNotIn('Traceback', process.stderr)
        self.assertEqual(process.stdout.strip(), '')

    def test_script_check_runtime_resolves_the_approved_checkout(self):
        process = self.invoke_script('--check-runtime')
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(json.loads(process.stdout), {'status': 'module_origins_verified'})

    def test_script_check_runtime_rejects_additional_empty_namespace(self):
        for package in ('src', 'scripts'):
            with self.subTest(package=package), tempfile.TemporaryDirectory() as folder:
                extra = Path(folder)
                namespace = extra / package
                namespace.mkdir()
                self.assert_origin_rejection(self.invoke_script('--check-runtime', pythonpath=extra))
                self.assertEqual(list(namespace.iterdir()), [])

    def test_default_command_rejects_collision_before_preregistration(self):
        import os

        # Avoid exposing an existing real registration even if a future regression removes the guard.
        # The registry uses getpwuid(), so changing HOME would not isolate this subprocess.
        if os.path.lexists(ml004.local_registry() / 'registration.json'):
            self.skipTest('default command regression probe needs an account with no registration')
        ordinary = self.invoke_script()
        self.assertEqual(ordinary.returncode, 2)
        self.assertIn('preregistration pending', ordinary.stderr)
        self.assertEqual(ordinary.stdout, '')
        with tempfile.TemporaryDirectory() as folder:
            extra = Path(folder)
            (extra / 'scripts').mkdir()
            self.assert_origin_rejection(self.invoke_script('--check-runtime', pythonpath=extra))
            self.assert_origin_rejection(self.invoke_script(pythonpath=extra))
