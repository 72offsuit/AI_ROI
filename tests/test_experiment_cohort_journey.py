"""가입월 코호트 · 이탈 직전 행동 · 여정 — 합성 기록으로 정답 대조 (#221 · SRS ANA-001~006)."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from datetime import date
from types import SimpleNamespace
from unittest import mock
from importlib.util import find_spec
from pathlib import Path

DEPS = all(find_spec(m) for m in ("numpy", "pandas", "sklearn"))
REASON = "BLOCKED: numpy/pandas/scikit-learn 미설치"

if DEPS:
    import pandas as pd

    from src.decision import cohort_journey as cj
    from src.decision import cohort_report as cr
    from src.decision.features.sprint_table import build_outcomes
    from src.decision.observation_contract import roster_fingerprint

KST = "Asia/Seoul"
OBS_START = "2025-01-01T00:00:00+09:00"


def ts(text: str):
    return pd.Timestamp(text).tz_localize(KST)


def purchases(rows):
    """rows: (customer, 'YYYY-MM-DD HH:MM', order_id)."""
    return pd.DataFrame({
        "event_id": [f"p{i}" for i in range(len(rows))],
        "customer_id": [r[0] for r in rows],
        "timestamp": [ts(r[1]) for r in rows],
        "event_type": "purchase",
        "order_id": [r[2] for r in rows],
        "order_amount": pd.array([10_000] * len(rows), dtype="Int64"),
    })


def events(rows):
    """rows: (customer, 'YYYY-MM-DD HH:MM', event_type, session_id|None)."""
    return pd.DataFrame({
        "event_id": [f"e{i}" for i in range(len(rows))],
        "customer_id": [r[0] for r in rows],
        "timestamp": [ts(r[1]) for r in rows],
        "event_type": [r[2] for r in rows],
        "session_id": [r[3] for r in rows],
    })


def outcomes(churn: dict[str, int]):
    frame = pd.DataFrame({"churn": list(churn.values())}, index=pd.Index(list(churn), name="customer_id"))
    return frame


@unittest.skipUnless(DEPS, REASON)
class TestRetention(unittest.TestCase):
    def setUp(self) -> None:
        self.signups = {"old1": date(2025, 1, 1), "old2": date(2025, 1, 1),
                        "f1": date(2025, 2, 3), "f2": date(2025, 2, 20), "m1": date(2025, 3, 5)}
        self.p = purchases([
            ("f1", "2025-03-02 10:00", "o1"), ("f1", "2025-03-09 10:00", "o2"),  # 같은 달 두 번 → 한 명
            ("f2", "2025-05-01 10:00", "o3"),                                     # M3
            ("m1", "2025-04-30 23:59", "o4"),                                     # M1
            ("old1", "2025-02-01 10:00", "o5"),
            ("ghost", "2025-03-01 10:00", "o6"),                                  # 명부 밖
        ])

    def test_rates_and_censoring(self) -> None:
        out = cj.signup_cohort_retention(self.signups, self.p, OBS_START, "2025-06-01T00:00:00+09:00",
                                         max_offset=4, flag_window=("2025-04-15T00:00:00+09:00", "2025-05-02T00:00:00+09:00"))
        by = {c["cohort"]: c for c in out["cohorts"]}
        self.assertIsNone(by[cj.OBSERVED_START_COHORT]["retention"])  # 가입 시점 불명 → 잔존율 없음
        self.assertEqual(by[cj.OBSERVED_START_COHORT]["size"], 2)
        feb = by["2025-02"]["retention"]
        self.assertEqual(feb["1"], 0.5)   # 3월: f1
        self.assertEqual(feb["2"], 0.0)   # 4월: 관측된 0
        self.assertEqual(feb["3"], 0.5)   # 5월: f2
        self.assertIsNone(feb["4"])       # 6월: 관측 끝 밖 → null (0 이 아니다)
        mar = by["2025-03"]["retention"]
        self.assertEqual(mar["1"], 1.0)
        self.assertIsNone(mar["3"])
        # M1 가중 평균 = (2 × 0.5 + 1 × 1.0) / 3
        self.assertAlmostEqual(out["ana001"]["M1"]["value"], 2 / 3)
        self.assertEqual(out["ana001"]["M1"]["n_customers"], 3)
        self.assertIsNone(out["ana001"]["M12"]["value"])
        self.assertEqual(out["ana001"]["M12"]["n_cohorts"], 0)
        self.assertEqual(out["average_by_month"]["1"], out["ana001"]["M1"])
        self.assertEqual(out["average_by_month"]["2"]["value"], 0.0)          # 4 · 5월 — 두 코호트 모두 관측된 0
        self.assertIsNone(out["average_by_month"]["4"]["value"])              # 관측된 코호트 없음
        self.assertEqual(sorted(out["average_by_month"]), ["1", "2", "3", "4"])
        self.assertEqual(out["flagged_months"], ["2025-04", "2025-05"])
        self.assertEqual(out["n_purchasers_outside_roster"], 1)

    def test_month_before_observation_is_null(self) -> None:
        out = cj.signup_cohort_retention({"x": date(2024, 11, 10)}, purchases([("x", "2025-01-10 10:00", "o1")]),
                                         OBS_START, "2025-04-01T00:00:00+09:00", max_offset=3)
        ret = out["cohorts"][0]["retention"]
        self.assertIsNone(ret["1"])   # 2024-12 — 관측 전
        self.assertEqual(ret["2"], 1.0)

    def test_naive_time_refused(self) -> None:
        with self.assertRaises(ValueError):
            cj.signup_cohort_retention(self.signups, self.p, "2025-01-01", "2025-06-01T00:00:00+09:00")


@unittest.skipUnless(DEPS, REASON)
class TestCohortChurn(unittest.TestCase):
    def test_rates_exclusion_and_outside(self) -> None:
        signups = {"a": date(2025, 1, 1), "b": date(2025, 1, 1), "c": date(2025, 2, 2), "d": date(2025, 2, 9)}
        y = outcomes({"a": 1, "b": 0, "c": 1, "d": 1, "z": 0})
        out = cj.cohort_churn(signups, y, OBS_START, exclude=["d"])
        by = {r["cohort"]: r for r in out["cohorts"]}
        self.assertEqual(by[cj.OBSERVED_START_COHORT]["churn_rate"], 0.5)
        self.assertEqual(by["2025-02"]["n_roster"], 2)
        self.assertEqual(by["2025-02"]["n_population"], 1)  # d 는 제외
        self.assertEqual(by["2025-02"]["churn_rate"], 1.0)
        self.assertEqual(out["n_excluded"], 1)
        self.assertEqual(out["n_population_outside_roster"], 1)  # z
        self.assertEqual(out["overall"]["n_population"], 4)

    def test_incomplete_label_refused(self) -> None:
        y = pd.DataFrame({"churn": [float("nan")]}, index=pd.Index(["a"], name="customer_id"))
        with self.assertRaises(ValueError):
            cj.cohort_churn({"a": date(2025, 2, 1)}, y, OBS_START)


T1 = "2025-11-09T00:00:00+09:00"


@unittest.skipUnless(DEPS, REASON)
class TestPreChurn(unittest.TestCase):
    def setUp(self) -> None:
        self.w = events([
            # a(이탈): 둘러보기 → 장바구니 담고 이탈 → CS 문의 → 결제 시작 후 이탈
            ("a", "2025-10-20 10:00", "session_start", "s1"), ("a", "2025-10-20 10:01", "product_view", "s1"),
            ("a", "2025-10-25 10:00", "add_to_cart", "s2"),
            ("a", "2025-10-26 09:00", "cs_contact", None),
            ("a", "2025-11-01 10:00", "add_to_cart", "s3"), ("a", "2025-11-01 10:01", "checkout_start", "s3"),
            ("a", "2025-11-01 09:00", "push_sent", "s3"),   # 마케팅 노출 — 행동이 아니다
            # b(이탈): 창 안 활동 없음(창 밖 활동만)
            ("b", "2025-09-01 10:00", "session_start", "s9"),
            # c(유지): 구매 세션 하나
            ("c", "2025-11-02 10:00", "add_to_cart", "s4"), ("c", "2025-11-02 10:05", "purchase", "s4"),
            # d(유지): 장바구니 담고 이탈 → CS 문의 → 결제 시작 후 이탈 (a 의 마지막 3개와 같다)
            ("d", "2025-10-25 10:00", "add_to_cart", "s5"), ("d", "2025-10-26 09:00", "cs_contact", None),
            ("d", "2025-11-03 10:00", "checkout_start", "s6"),
            # t(처치군): 제외
            ("t", "2025-11-03 10:00", "session_start", "s7"),
        ])
        self.w["order_id"] = ["o-c" if (c == "c" and k == "purchase") else None
                              for c, k in zip(self.w["customer_id"], self.w["event_type"])]
        self.w["order_amount"] = pd.array([None] * len(self.w), dtype="Int64")
        self.y = outcomes({"a": 1, "b": 1, "c": 0, "d": 0, "t": 1})

    def test_patterns(self) -> None:
        out = cj.pre_churn_patterns(self.w, self.y, T1, exclude=["t"])
        self.assertEqual(out["n_churned"], 2)
        self.assertEqual(out["n_retained"], 2)
        top = {r["pattern"]: r for r in out["top"]}
        a = "장바구니 담고 이탈 → CS 문의 → 결제 시작 후 이탈"
        self.assertEqual(set(top), {a, cj.NO_ACTIVITY})
        self.assertEqual(top[a]["share_churned"], 0.5)
        self.assertEqual(top[a]["share_retained"], 0.5)   # d 도 같은 패턴
        self.assertEqual(top[a]["ratio"], 1.0)
        self.assertIsNone(top[cj.NO_ACTIVITY]["ratio"])    # 유지 고객 0 % → 비율 없음

    def test_frequency(self) -> None:
        out = cj.pre_churn_frequency(self.w, self.y, T1, exclude=["t"])
        rows = {r["item"]: r for r in out["items"]}
        # 이탈(a, b): 세션 a 3개 · b 0개 → 평균 1.5 / 장바구니 포기 a 2(s2, s3) → 1.0 / CS 문의 a 1 → 0.5
        self.assertEqual(rows["sessions"]["churned"]["mean"], 1.5)
        self.assertEqual(rows["cart_abandon_sessions"]["churned"]["mean"], 1.0)
        self.assertEqual(rows["checkout_abandon_sessions"]["churned"]["share_any"], 0.5)
        self.assertEqual(rows["cs_contact"]["churned"]["mean"], 0.5)
        # 유지(c, d): 구매 세션은 장바구니 포기가 아니다 → d 의 s5 하나뿐
        self.assertEqual(rows["cart_abandon_sessions"]["retained"]["mean"], 0.5)
        self.assertEqual(rows["purchase_orders"]["retained"]["mean"], 0.5)
        self.assertEqual(rows["purchase_orders"]["churned"]["mean"], 0.0)  # 관측된 0
        self.assertEqual(rows["purchase_orders"]["mean_ratio"], 0.0)


@unittest.skipUnless(DEPS, REASON)
class TestJourneyFunnel(unittest.TestCase):
    def test_stages_dwell_and_churn(self) -> None:
        signups = {"old": date(2025, 1, 1), "a": date(2025, 3, 1), "b": date(2025, 3, 1), "c": date(2025, 4, 1),
                   "d": date(2025, 5, 1), "late": date(2025, 12, 1)}
        p = purchases([
            ("a", "2025-03-11 00:00", "a1"), ("a", "2025-03-21 00:00", "a2"), ("a", "2025-04-20 00:00", "a3"),
            ("b", "2025-03-03 00:00", "b1"), ("b", "2025-03-03 00:00", "b1"),   # 같은 주문 두 행 → 1회
            ("c", "2025-04-05 00:00", "c1"), ("c", "2025-04-15 00:00", "c2"),
            ("c", "2025-11-20 00:00", "c3"),                                    # 기준일 뒤 — 세지 않는다
            ("old", "2025-02-01 00:00", "o1"),
        ])
        y = outcomes({"a": 0, "b": 1, "c": 1, "old": 0})   # d 는 라벨 모집단 밖
        out = cj.journey_funnel(signups, p, y, OBS_START, T1, exclude=["c"])
        self.assertEqual(out["n_population"], 4)   # old(관측 시작일) · late(기준일 뒤) 제외
        stages = {r["stage"]: r for r in out["stages"]}
        self.assertEqual([stages[k]["n"] for k in ("signup", "first_purchase", "repurchase", "loyal")], [4, 3, 2, 1])
        self.assertEqual(stages["first_purchase"]["conversion_from_previous"], 0.75)
        self.assertEqual(stages["first_purchase"]["drop_off"], 0.25)
        self.assertEqual(stages["loyal"]["overall_from_signup"], 0.25)
        # 가입 → 첫 구매: a 10일 · b 2일 · c 4일
        self.assertAlmostEqual(stages["first_purchase"]["days_from_previous"]["mean_days"], 16 / 3)
        self.assertEqual(stages["first_purchase"]["days_from_previous"]["median_days"], 4.0)
        self.assertIsNone(stages["signup"]["days_from_previous"])
        by = {r["last_stage"]: r for r in out["churn_by_last_stage"]}
        self.assertEqual(by["signup"]["n_outside_label_population"], 1)      # d
        self.assertIsNone(by["signup"]["churn_rate"])
        self.assertEqual(by["first_purchase"]["churn_rate"], 1.0)             # b
        self.assertEqual(by["repurchase"]["n_excluded"], 1)                   # c
        self.assertIsNone(by["repurchase"]["churn_rate"])
        self.assertEqual(by["loyal"]["churn_rate"], 0.0)                      # a
        self.assertEqual(out["loyal_rule"]["min_orders"], cj.LOYAL_MIN_ORDERS)


@unittest.skipUnless(DEPS, REASON)
class TestLabelFrame(unittest.TestCase):
    def test_label_frame_equals_full_events(self) -> None:
        """줄인 표(구매 + 고객별 첫 이벤트)로 낸 라벨 = 전체 이벤트로 낸 라벨."""
        full = events([
            ("a", "2025-10-01 10:00", "page_view", "s1"), ("a", "2025-11-12 10:00", "purchase", "s2"),
            ("b", "2025-10-03 10:00", "push_sent", None),                 # 마케팅만 있어도 모집단
            ("c", "2025-09-01 10:00", "purchase", "s3"), ("c", "2025-11-10 09:00", "page_view", "s4"),
            ("d", "2025-11-20 10:00", "session_start", "s5"),             # t1 뒤에만 → 모집단 밖
            ("e", "2025-10-05 10:00", "search", "s6"), ("e", "2025-12-25 10:00", "purchase", "s7"),  # 창 뒤 구매
        ])
        full["order_id"] = [None, "oa", None, "oc", None, None, None, "oe"]
        full["order_amount"] = pd.array([None, 1000, None, 2000, None, None, None, 3000], dtype="Int64")
        obs = {"start": OBS_START, "end": "2025-12-21T00:00:00+09:00", "run_id": "R", "rejected": 0,
               "read_complete": True, "purchase_generated": True}
        expected = build_outcomes(full, T1, window_days=42, observation=obs)
        p = full[full["event_type"] == "purchase"][["event_id", "customer_id", "timestamp", "event_type", "order_id", "order_amount"]]
        early = full[full["timestamp"] < ts("2025-11-09 00:00")].sort_values("timestamp").drop_duplicates("customer_id")
        got = build_outcomes(cr.label_frame(p, early[["event_id", "customer_id", "timestamp", "event_type"]]), T1,
                             window_days=42, observation=obs)
        pd.testing.assert_frame_equal(got, expected)
        self.assertEqual(list(got.index), ["a", "b", "c", "e"])
        self.assertEqual(got.loc["e", "churn"], 1)


@unittest.skipUnless(DEPS, REASON)
class TestReportGuards(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_out_refuses_inputs_and_foreign_files(self) -> None:
        meta = self.dir / "run_meta.json"
        meta.write_text("{}", encoding="utf-8")
        with self.assertRaises(SystemExit):
            cr.guard_destination(meta.with_suffix(".json"), [meta])
        foreign = self.dir / "cohort_journey.json"
        foreign.write_text(json.dumps({"report": "other"}), encoding="utf-8")
        with self.assertRaises(SystemExit):
            cr.guard_destination(foreign, [meta])
        foreign.write_text(json.dumps({"report": cr.REPORT, "decision": cr.DECISION}), encoding="utf-8")
        cr.guard_destination(foreign, [meta])   # 이 CLI 가 쓴 보고서는 다시 쓴다
        foreign.unlink()
        (self.dir / cr.PICTURE).write_bytes(b"x")
        with self.assertRaises(SystemExit):
            cr.guard_destination(foreign, [meta])   # 보고서 없이 그림만 있으면 남의 파일이다

    def test_missing_run_writes_not_run(self) -> None:
        out = self.dir / "out" / "cohort_journey.json"
        path, code = cr.run(self.dir, out)
        self.assertEqual(code, cr.EXIT_NOT_RUN)
        body = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(body["status"], "not_run")
        self.assertNotIn("retention", body)
        self.assertEqual(body["report"], cr.REPORT)

    @unittest.skipUnless(find_spec("matplotlib"), "BLOCKED: matplotlib 미설치")
    def test_picture_is_written_into_a_new_folder_with_its_digest(self) -> None:
        """출력 폴더가 아직 없어도 그림을 쓴다(전에는 예외로 죽었다). 보고서에 그림의 지문을 남긴다(리뷰 P3)."""
        retention = {"max_offset": 2, "cohorts": [{"cohort": "2025-03", "size": 2, "retention": {"1": 0.5, "2": None}}]}
        path = self.dir / "새 폴더" / cr.PICTURE
        record = cr.draw_retention(retention, path)
        self.assertEqual((record["file"], record["status"]), (cr.PICTURE, "ok"))
        data = path.read_bytes()
        self.assertEqual((record["sha256"], record["bytes"]), (hashlib.sha256(data).hexdigest(), len(data)))
        self.assertEqual([p.name for p in path.parent.iterdir()], [cr.PICTURE])   # 임시 파일을 남기지 않는다

    def test_roster_digest_must_match(self) -> None:
        text = "customer_id,origin,rct_arm\na,t1,T0\nb,t1,T2\n"
        (self.dir / cr.ROSTER_FILE).write_text(text, encoding="utf-8")
        good = {"split_roster": {"status": "ok", "file": cr.ROSTER_FILE,
                                 "file_sha256": hashlib.sha256(text.encode()).hexdigest()}}
        self.assertEqual(cr.read_roster(self.dir, good), {"a": "T0", "b": "T2"})
        bad = {"split_roster": {**good["split_roster"], "file_sha256": "0" * 64}}
        with self.assertRaises(cr.Stop):
            cr.read_roster(self.dir, bad)

    def test_label_observation_must_match_window(self) -> None:
        meta = {"label_observation": {"status": "ok", "window_start": T1, "window_end": "2025-12-21T00:00:00+09:00",
                                      "observation_start": T1, "observation_end": "2025-12-21T00:00:00+09:00",
                                      "run_id": "R", "rejected": 0, "read_complete": True, "purchase_generated": True}}
        obs = cr._observation(meta, pd.Timestamp(T1), 42)
        self.assertEqual(obs["run_id"], "R")
        with self.assertRaises(cr.Stop):
            cr._observation(meta, pd.Timestamp(T1), 41)
        with self.assertRaises(cr.Stop):
            cr._observation({"label_observation": {**meta["label_observation"], "status": "not_run"}}, pd.Timestamp(T1), 42)

    def test_read_stream_rules(self) -> None:
        root = self.dir / "raw"
        part = root / "events" / "date=2025-10-20" / "part-0000.jsonl"
        part.parent.mkdir(parents=True)
        rows = [
            {"event_id": "e1", "customer_id": "a", "timestamp": "2025-10-20T10:00:00+09:00", "event_type": "add_to_cart",
             "session_id": "s1"},
            {"event_id": "e1", "customer_id": "a", "timestamp": "2025-10-20T10:00:00+09:00", "event_type": "add_to_cart",
             "session_id": "s1"},   # 같은 event_id — 한 번만
            {"event_id": "e2", "customer_id": "a", "timestamp": "2025-10-20T10:05:00+09:00", "event_type": "purchase",
             "session_id": "s1", "order_id": "o1", "order_amount": 5000},
        ]
        part.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
        stat = part.stat()
        prints = {"events/date=2025-10-20/part-0000.jsonl": [stat.st_size, stat.st_mtime_ns]}
        got = cr.read_stream(root, prints, t1=pd.Timestamp(T1), window=(pd.Timestamp("2025-10-10T00:00:00+09:00"),
                                                                       pd.Timestamp(T1)), first_seen=True)
        self.assertEqual(len(got["window"]), 2)
        self.assertEqual(got["duplicate_event_ids"]["window"], 1)
        self.assertEqual(len(got["purchases"]), 1)
        self.assertEqual(got["raw_rows"], 3)
        self.assertEqual(list(got["first_seen"]["customer_id"]), ["a"])
        # 실행이 읽은 때와 크기가 다르면 멈춘다
        with self.assertRaises(cr.Stop):
            cr.read_stream(root, {k: [v[0] + 1, v[1]] for k, v in prints.items()}, t1=pd.Timestamp(T1),
                           window=(pd.Timestamp("2025-10-10T00:00:00+09:00"), pd.Timestamp(T1)), first_seen=True)
        part.write_text(json.dumps({**rows[0], "timestamp": "2025-10-20T10:00:00"}) + "\n", encoding="utf-8")
        stat = part.stat()
        with self.assertRaises(cr.Stop):
            cr.read_stream(root, {"events/date=2025-10-20/part-0000.jsonl": [stat.st_size, stat.st_mtime_ns]},
                           t1=pd.Timestamp(T1), window=(pd.Timestamp("2025-10-10T00:00:00+09:00"), pd.Timestamp(T1)),
                           first_seen=True)


T2 = "2025-12-21T00:00:00+09:00"


@unittest.skipUnless(DEPS, REASON)
class TestJourneyOrder(unittest.TestCase):
    """리뷰 P2 — 가입일보다 앞선 주문이 있는 고객은 여정의 전환 · 체류에 쓰지 않는다."""

    def test_purchase_before_signup_is_not_a_first_purchase(self) -> None:
        signups = {"a": date(2025, 3, 1), "x": date(2025, 3, 10), "n": date(2025, 3, 1)}
        p = purchases([("a", "2025-03-11 00:00", "a1"),
                       ("x", "2025-03-09 00:00", "x0"),   # 가입 하루 전 주문 — 순서가 맞지 않는다
                       ("x", "2025-03-20 00:00", "x1")])
        out = cj.journey_funnel(signups, p, outcomes({"a": 0, "x": 1, "n": 1}), OBS_START, T1)
        self.assertEqual((out["n_signed_in_window"], out["n_population"], out["n_purchase_before_signup"]), (3, 2, 1))
        self.assertEqual(out["purchase_before_signup"]["n_customers"], 1)
        stages = {r["stage"]: r for r in out["stages"]}
        self.assertEqual((stages["signup"]["n"], stages["first_purchase"]["n"]), (2, 1))   # x 는 분모 · 분자 어디에도 없다
        self.assertEqual(stages["first_purchase"]["conversion_from_previous"], 0.5)
        dwell = stages["first_purchase"]["days_from_previous"]
        self.assertEqual((dwell["n"], dwell["mean_days"], dwell["median_days"]), (1, 10.0, 10.0))   # −1일이 섞이지 않는다
        self.assertEqual(sum(r["n"] for r in out["churn_by_last_stage"]), 2)
        # 앞선 주문만 지우고 둘째 주문을 「첫 구매」로 세지도 않는다
        self.assertEqual(stages["repurchase"]["n"], 0)

    def test_same_day_purchase_is_in_order(self) -> None:
        out = cj.journey_funnel({"s": date(2025, 3, 1)}, purchases([("s", "2025-03-01 09:00", "s1")]),
                                outcomes({"s": 0}), OBS_START, T1)
        self.assertEqual((out["n_population"], out["n_purchase_before_signup"]), (1, 0))
        dwell = {r["stage"]: r for r in out["stages"]}["first_purchase"]["days_from_previous"]
        self.assertAlmostEqual(dwell["mean_days"], 9 / 24)


NO_REJECTIONS = {"chain_rejected_total": 0, "may_overlap_window": [], "ended_before_window": []}


@unittest.skipUnless(DEPS, REASON)
class TestPreChurnWindowObservation(unittest.TestCase):
    """리뷰 P2 — 이탈 직전 30일 창이 통째로 관측됐다고 **실행 기록으로** 확인될 때만 「활동 없음」 · 빈도 0 을 낸다."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _run(self, run_id: str, parent: str | None, days: list[str], rejected: int = 0) -> None:
        runs = self.root / "runs"
        runs.mkdir(exist_ok=True)
        record = {"run_id": run_id, "parent_run_id": parent, "rows": 1, "rejected": rejected, "sha256": "0" * 64,
                  "sources": {"simulator": 1}, "files": [f"events/date={day}/part-0000.jsonl" for day in days]}
        (runs / f"run-{run_id}.json").write_text(json.dumps(record), encoding="utf-8")

    def test_observation_must_start_before_the_window(self) -> None:
        t1 = pd.Timestamp(T1)
        lo = t1 - pd.Timedelta(days=30)
        first = pd.Timestamp("2025-01-01T08:00:00+09:00")
        full = cr.pre_window_observation(pd.Timestamp(OBS_START), t1, 30, first_event_at=first, write=NO_REJECTIONS)
        self.assertEqual((full["status"], full["reason"], full["events_before_window_start"]), ("ok", None, True))
        self.assertEqual(cr.pre_window_observation(lo, t1, 30, first_event_at=lo, write=NO_REJECTIONS)["status"], "ok")   # 창 시작과 같은 순간부터면 통째다

        short_start = t1 - pd.Timedelta(days=6)   # 1차 리뷰의 반례 — t1 전 6일
        short = cr.pre_window_observation(short_start, t1, 30, first_event_at=short_start, write=NO_REJECTIONS)
        self.assertEqual(short["status"], "not_run")
        self.assertAlmostEqual(short["observed_days"], 6.0)
        self.assertIn("기록이 없다", short["reason"])
        self.assertEqual(cr.pre_window_observation(pd.Timestamp(OBS_START), t1, 30, first_event_at=None,
                                                   write=NO_REJECTIONS)["status"], "not_run")

    def test_sparse_events_are_not_missing_observation(self) -> None:
        """실행 기록이 완전하면(일찍 시작 · 쓰기 거부 0) 창 시작 전에 이벤트가 없어도 그 0 은 관측된 0 이다 — 따로 적을 뿐 막지 않는다."""
        t1 = pd.Timestamp(T1)
        sparse = cr.pre_window_observation(pd.Timestamp(OBS_START), t1, 30, first_event_at=t1 - pd.Timedelta(days=3),
                                           write=NO_REJECTIONS)
        self.assertEqual((sparse["status"], sparse["events_before_window_start"]), ("ok", False))

    def test_a_write_rejection_that_may_fall_in_the_window_withholds_the_sections(self) -> None:
        """2차 리뷰의 반례 — 창 시작 시각에 이벤트가 있어도, 창과 겹치는 warmup 실행에 쓰기 거부가 1건 있으면 내지 않는다."""
        t1 = pd.Timestamp(T1)                         # 2025-11-09, 창 = [2025-10-10, 2025-11-09)
        lo = t1 - pd.Timedelta(days=30)
        self._run("warmup", None, ["2025-01-01", "2025-10-10", "2025-11-08"], rejected=1)
        self._run("label", "warmup", ["2025-11-09", "2025-12-20"], rejected=0)
        write = cr.window_rejections(self.root, {"warmup": 1, "label": 0}, lo)
        self.assertEqual(write["chain_rejected_total"], 1)
        self.assertEqual([(e["run_id"], e["rejected"], e["next_run_first_day"]) for e in write["may_overlap_window"]],
                         [("warmup", 1, "2025-11-09")])
        got = cr.pre_window_observation(pd.Timestamp(OBS_START), t1, 30, first_event_at=lo, write=write)
        self.assertEqual(got["status"], "not_run")
        self.assertIn("쓰기 거부가 1건", got["reason"])
        self.assertIn("warmup", got["reason"])
        self.assertTrue(got["events_before_window_start"])   # 이벤트가 있다는 것은 근거가 못 된다

    def test_a_rejection_in_a_run_that_ended_before_the_window_does_not_withhold(self) -> None:
        """거부가 있는 실행의 다음 실행이 창보다 한참 앞서 파일을 썼으면, 그 거부는 창 밖이다."""
        t1 = pd.Timestamp(T1)
        lo = t1 - pd.Timedelta(days=30)
        self._run("early", None, ["2025-01-01", "2025-03-01"], rejected=2)
        self._run("warmup", "early", ["2025-03-02", "2025-11-08"], rejected=0)
        self._run("label", "warmup", ["2025-11-09"], rejected=0)
        write = cr.window_rejections(self.root, {"early": 2, "warmup": 0, "label": 0}, lo)
        self.assertEqual((write["may_overlap_window"], [e["run_id"] for e in write["ended_before_window"]]), ([], ["early"]))
        self.assertEqual(cr.pre_window_observation(pd.Timestamp(OBS_START), t1, 30, first_event_at=lo, write=write)["status"], "ok")

    def test_a_rejection_whose_run_end_is_unknown_withholds(self) -> None:
        """끝난 때를 보일 수 없는 실행의 거부 — 사슬의 마지막 실행, 다음 실행이 파일을 쓰지 않았거나 창 근처에서 시작한 경우."""
        t1 = pd.Timestamp(T1)
        lo = t1 - pd.Timedelta(days=30)               # 2025-10-10 → 경계는 2025-10-09 보다 앞
        cases = {
            "사슬의 마지막 실행": [("only", None, ["2025-01-01"], 1)],
            "다음 실행이 파일을 쓰지 않았다": [("a", None, ["2025-01-01"], 1), ("b", "a", [], 0)],
            "다음 실행이 창 시작 전날에 시작": [("a", None, ["2025-01-01"], 1), ("b", "a", ["2025-10-09"], 0)],
        }
        for name, runs in cases.items():
            with self.subTest(name):
                for path in (self.root / "runs").glob("run-*.json") if (self.root / "runs").is_dir() else []:
                    path.unlink()
                for run_id, parent, days, rejected in runs:
                    self._run(run_id, parent, days, rejected)
                write = cr.window_rejections(self.root, {run_id: rejected for run_id, _p, _d, rejected in runs}, lo)
                self.assertEqual(len(write["may_overlap_window"]), 1, write)
                self.assertEqual(cr.pre_window_observation(pd.Timestamp(OBS_START), t1, 30, first_event_at=lo,
                                                           write=write)["status"], "not_run")


@unittest.skipUnless(DEPS, REASON)
class TestRosterLink(unittest.TestCase):
    """리뷰 P2 — 가입일 명부가 이 실행이 읽은 명부인지 실행 기록과 대조한다."""

    SIGNUPS = {"a": date(2025, 1, 10), "b": date(2025, 1, 20), "c": date(2025, 6, 1)}

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _ctx(self, meta: dict) -> dict:
        return {"t1": pd.Timestamp(T1), "t2": pd.Timestamp(T2), "meta": meta}

    def _split_roster(self, signups: dict) -> dict:
        """실행이 쓴 명부 — a · b 는 t1, a 는 t2 에도 있다. c 는 Eligible 이 아니어서 없고, z 는 가입일을 몰랐다(빈 칸)."""
        t1, t2 = date(2025, 11, 9), date(2025, 12, 21)
        rows = [("a", "t1", "T0", float((t1 - signups["a"]).days)), ("b", "t1", "T2", float((t1 - signups["b"]).days)),
                ("a", "t2", "", float((t2 - signups["a"]).days)), ("z", "t2", "", "")]
        text = "customer_id,origin,rct_arm,tenure_days\n" + "".join(f"{c},{o},{arm},{d}\n" for c, o, arm, d in rows)
        (self.dir / cr.ROSTER_FILE).write_text(text, encoding="utf-8")
        return {"split_roster": {"status": "ok", "file": cr.ROSTER_FILE,
                                 "file_sha256": hashlib.sha256(text.encode()).hexdigest()}}

    def test_fingerprint_ignores_order_and_sees_a_changed_date(self) -> None:
        a = roster_fingerprint(self.SIGNUPS)
        b = roster_fingerprint(dict(reversed(list(self.SIGNUPS.items()))))
        self.assertEqual((a["n_customers"], a["sha256"]), (3, b["sha256"]))
        moved = roster_fingerprint({**self.SIGNUPS, "b": date(2024, 12, 20)})   # 고객 ID · 행 수는 같다
        self.assertEqual(moved["n_customers"], 3)
        self.assertNotEqual(moved["sha256"], a["sha256"])
        with self.assertRaises(TypeError):
            roster_fingerprint({"a": "2025-01-10"})
        with self.assertRaises(TypeError):
            roster_fingerprint({"a": pd.Timestamp("2025-01-10")})   # 시각은 날짜가 아니다

    def test_recorded_fingerprint_links_every_customer(self) -> None:
        meta = {"signup_rosters": {"t2": {"status": "ok", "reason": None, **roster_fingerprint(self.SIGNUPS)}}}
        link = cr.verify_signups(self.SIGNUPS, pd.Timestamp(T2), self._ctx(meta), self.dir)
        self.assertEqual((link["status"], link["method"], link["n_checked"], link["n_unchecked"]), ("ok", "fingerprint", 3, 0))
        # 리뷰의 반례 — 고객 ID · 행 수가 같고 가입일만 다른 묶음(1월 → 12월)
        with self.assertRaises(cr.Stop) as caught:
            cr.verify_signups({**self.SIGNUPS, "b": date(2024, 12, 20)}, pd.Timestamp(T2), self._ctx(meta), self.dir)
        self.assertIn("지문 불일치", str(caught.exception))
        # Eligible 이 아니어서 실행의 명부 행에 없는 고객(c)도 지문은 덮는다
        with self.assertRaises(cr.Stop):
            cr.verify_signups({**self.SIGNUPS, "c": date(2025, 5, 31)}, pd.Timestamp(T2), self._ctx(meta), self.dir)

    def test_bundle_must_be_the_one_written_at_t2(self) -> None:
        meta = {"signup_rosters": {"t2": {"status": "ok", "reason": None, **roster_fingerprint(self.SIGNUPS)}}}
        for stamp in (pd.Timestamp(T1), pd.Timestamp("2025-12-21T00:00:01+09:00"), pd.Timestamp("2025-12-21 00:00:00")):
            with self.subTest(stamp=str(stamp)), self.assertRaises(cr.Stop) as caught:
                cr.verify_signups(self.SIGNUPS, stamp, self._ctx(meta), self.dir)
            self.assertIn("t2", str(caught.exception))

    def test_run_without_fingerprint_is_checked_by_tenure_and_says_partial(self) -> None:
        meta = self._split_roster(self.SIGNUPS)
        link = cr.verify_signups(self.SIGNUPS, pd.Timestamp(T2), self._ctx(meta), self.dir)
        self.assertEqual((link["status"], link["method"]), ("partial", "tenure_days"))
        self.assertEqual((link["n_customers"], link["n_checked"], link["n_unchecked"]), (3, 2, 1))   # c 는 대조하지 못했다
        self.assertIn("대조하지 못했다", link["reason"])
        with self.assertRaises(cr.Stop) as caught:   # 명부 행의 고객은 가입일이 달라지면 걸린다
            cr.verify_signups({**self.SIGNUPS, "b": date(2024, 12, 20)}, pd.Timestamp(T2), self._ctx(meta), self.dir)
        self.assertIn("tenure_days", str(caught.exception))
        self.assertIn("b", str(caught.exception))
        with self.assertRaises(cr.Stop):             # 명부 행에 있던 고객이 지금 명부에 없다
            cr.verify_signups({k: v for k, v in self.SIGNUPS.items() if k != "a"}, pd.Timestamp(T2), self._ctx(meta), self.dir)

    def test_failed_fingerprint_record_is_not_taken_as_a_match(self) -> None:
        meta = {**self._split_roster(self.SIGNUPS),
                "signup_rosters": {"t2": {"status": "failed", "reason": "TypeError: 가입일이 날짜가 아니다"}}}
        link = cr.verify_signups(self.SIGNUPS, pd.Timestamp(T2), self._ctx(meta), self.dir)
        self.assertEqual(link["status"], "partial")
        self.assertIn("'failed'", link["reason"])

    def test_nothing_to_check_against_stops(self) -> None:
        with self.assertRaises(cr.Stop) as caught:
            cr.verify_signups(self.SIGNUPS, pd.Timestamp(T2), self._ctx({}), self.dir)
        self.assertIn("대조할 근거가 없다", str(caught.exception))
        # 명부 파일은 있어도 가입일을 되짚을 열이 없으면 마찬가지다
        text = "customer_id,origin,rct_arm\na,t1,T0\n"
        (self.dir / cr.ROSTER_FILE).write_text(text, encoding="utf-8")
        meta = {"split_roster": {"status": "ok", "file": cr.ROSTER_FILE, "file_sha256": hashlib.sha256(text.encode()).hexdigest()}}
        with self.assertRaises(cr.Stop):
            cr.verify_signups(self.SIGNUPS, pd.Timestamp(T2), self._ctx(meta), self.dir)


@unittest.skipUnless(DEPS, REASON)
class TestBuildWiring(unittest.TestCase):
    """리뷰 P2 — 위 두 판정이 보고서의 절 상태 · 전체 상태로 이어진다. 파일 읽기와 실행 기록 대조는 시험 대역이다."""

    SIGNUPS = {"a": date(2025, 3, 1), "b": date(2025, 3, 5), "old": date(2025, 1, 1)}

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _build(self, *, start: str = OBS_START, first_event_at: str = "2025-01-01T08:00:00+09:00",
               signups: dict | None = None, meta: dict | None = None, rejected: int = 0) -> dict:
        t1, t2 = pd.Timestamp(T1), pd.Timestamp(T2)
        if meta is None:
            meta = {"signup_rosters": {"t2": {"status": "ok", "reason": None, **roster_fingerprint(self.SIGNUPS)}}}
        ctx = {"run_id": "R", "meta": {"rct": {"n_population": 2}, **meta}, "comparison": {},
               "start": pd.Timestamp(start), "t1": t1, "t2": t2, "end": pd.Timestamp("2026-02-01T00:00:00+09:00"),
               "window_days": 42, "main_root": self.dir / "raw" / "main", "main_evidence": {}, "s0_root": None,
               "s0_evidence": None}
        window = events([("a", "2025-11-01 10:00", "add_to_cart", "s1"), ("b", "2025-11-05 10:00", "page_view", "s2")])
        main = {"purchases": purchases([("a", "2025-03-11 00:00", "a1"), ("b", "2025-03-06 00:00", "b1")]),
                "window": window.assign(order_id=None, order_amount=pd.NA),
                "first_seen": window[["event_id", "customer_id", "timestamp", "event_type"]],
                "raw_rows": 4, "n_files": 1, "duplicate_event_ids": {"purchase": 0, "window": 0},
                "first_event_at": pd.Timestamp(first_event_at)}
        bundle = SimpleNamespace(signup_dates=self.SIGNUPS if signups is None else signups, generated_at=t2.to_pydatetime())
        with mock.patch.object(cr, "read_run", return_value=ctx), \
                mock.patch.object(cr, "verify_stream", return_value={"fingerprints": {}, "verified_run_ids": ["R"],
                                                                     "run_rejections": {"R": rejected}}), \
                mock.patch.object(cr, "read_stream", return_value=main), \
                mock.patch("src.measurement.exchange.read_exchange", return_value=bundle), \
                mock.patch.object(cr, "read_roster", return_value={"a": "T0", "b": "T0"}), \
                mock.patch.object(cr, "_observation", return_value={}), \
                mock.patch("src.decision.features.sprint_table.build_outcomes", return_value=outcomes({"a": 1, "b": 0})):
            return cr.build(self.dir)

    def test_fully_observed_and_linked_run_is_ok(self) -> None:
        body = self._build()
        self.assertEqual((body["status"], body["status_reasons"]), ("partial", ["S0 분기 읽기 근거가 없어 잔존율의 관측 끝이 t2 다"]))
        for key in ("retention", "cohort_churn", "pre_churn_patterns", "pre_churn_frequency", "journey_funnel"):
            self.assertEqual(body[key]["status"], "ok", key)
        self.assertEqual(body["inputs"]["roster"]["run_link"]["status"], "ok")
        self.assertEqual(body["inputs"]["pre_churn_window"]["status"], "ok")

    def test_short_observation_withholds_only_the_two_pre_churn_sections(self) -> None:
        """리뷰의 반례 — t1 전 6일과 t1 뒤 완전한 42일. 전에는 두 절이 ok 였고 「30일 동안 활동 없음」 · 빈도 0 이 나갔다."""
        body = self._build(start="2025-11-03T00:00:00+09:00", first_event_at="2025-11-03T09:00:00+09:00")
        self.assertEqual(body["status"], "partial")
        for key in ("pre_churn_patterns", "pre_churn_frequency"):
            self.assertEqual(body[key]["status"], "not_run", key)
            self.assertIn("기록이 없다", body[key]["reason"])
            self.assertNotIn("items", body[key])
            self.assertNotIn("patterns", body[key])
        for key in ("cohort_churn", "journey_funnel"):   # 라벨 · 가입일만 쓰는 절은 그대로 낸다
            self.assertEqual(body[key]["status"], "ok", key)
        self.assertTrue(any("이탈 직전 행동" in reason for reason in body["status_reasons"]))
        self.assertEqual(body["inputs"]["pre_churn_window"]["status"], "not_run")

    def test_write_rejection_in_the_window_run_withholds_only_the_two_pre_churn_sections(self) -> None:
        """2차 리뷰의 반례 — 일찍 시작했고 창 시작에 이벤트도 있지만, 창을 덮는 실행에 쓰기 거부 1건. 전에는 두 절이 ok 였다."""
        body = self._build(first_event_at="2025-10-10T00:00:00+09:00", rejected=1)
        self.assertEqual(body["status"], "partial")
        for key in ("pre_churn_patterns", "pre_churn_frequency"):
            self.assertEqual(body[key]["status"], "not_run", key)
            self.assertIn("쓰기 거부가 1건", body[key]["reason"])
            self.assertNotIn("items", body[key])
            self.assertNotIn("patterns", body[key])
        for key in ("retention", "cohort_churn", "journey_funnel"):
            self.assertEqual(body[key]["status"], "ok", key)
        window = body["inputs"]["pre_churn_window"]
        self.assertEqual((window["status"], window["write"]["chain_rejected_total"]), ("not_run", 1))
        self.assertEqual(self._build(rejected=0)["inputs"]["pre_churn_window"]["status"], "ok")   # 거부가 없으면 그대로 낸다

    def test_rewritten_roster_stops_the_report(self) -> None:
        with self.assertRaises(cr.Stop) as caught:
            self._build(signups={**self.SIGNUPS, "b": date(2025, 2, 5)})   # 고객 ID · 행 수는 같고 가입일만 다르다
        self.assertIn("지문 불일치", str(caught.exception))

    def test_unlinked_customers_make_the_report_partial(self) -> None:
        t1 = date(2025, 11, 9)
        text = "customer_id,origin,rct_arm,tenure_days\n" + "".join(
            f"{c},t1,T0,{float((t1 - self.SIGNUPS[c]).days)}\n" for c in ("a", "b"))
        (self.dir / cr.ROSTER_FILE).write_text(text, encoding="utf-8")
        meta = {"split_roster": {"status": "ok", "file": cr.ROSTER_FILE, "file_sha256": hashlib.sha256(text.encode()).hexdigest()}}
        body = self._build(meta=meta)
        self.assertEqual(body["status"], "partial")
        link = body["inputs"]["roster"]["run_link"]
        self.assertEqual((link["status"], link["n_checked"], link["n_unchecked"]), ("partial", 2, 1))
        self.assertTrue(any("가입일 명부를 실행 기록과 전부 대조하지 못했다" in reason for reason in body["status_reasons"]))
        self.assertEqual(body["retention"]["status"], "ok")   # 값은 내되 전체 상태와 사유가 대조 범위를 말한다


if __name__ == "__main__":
    unittest.main()
