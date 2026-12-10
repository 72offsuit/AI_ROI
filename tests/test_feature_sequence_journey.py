"""순서 Feature 2종(F36 · F37) · 여정 Feature 4종(F38 ~ F41)의 계산 — SRS FE-006 · FE-008.

지어낸 작은 이벤트 표로 본다. 저장된 모델 · 실행 기록 · 시뮬레이터 출력은 읽지 않는다.
"""

from __future__ import annotations

import ast
import json
import unittest
from importlib.util import find_spec
from datetime import date
from pathlib import Path

REASON = "BLOCKED: numpy/pandas/scikit-learn 미설치"
DEPS = all(find_spec(m) is not None for m in ('numpy', 'pandas', 'sklearn'))

if DEPS:
    import numpy as np
    import pandas as pd
    from src.decision.features import journey_features as jf
    from src.decision.features import sequence_features as sf



T0 = "2025-06-01T00:00:00+09:00"
START = "2025-01-01T00:00:00+09:00"


def ts(text: str) -> pd.Timestamp:
    return pd.Timestamp(text, tz="Asia/Seoul")


def purchases(rows) -> pd.DataFrame:
    return pd.DataFrame([{"customer_id": c, "timestamp": ts(t), "order_id": o, "event_id": f"e{i}", "order_amount": 10000.0}
                         for i, (c, t, o) in enumerate(rows)],
                        columns=["customer_id", "timestamp", "order_id", "event_id", "order_amount"])


def events(rows) -> pd.DataFrame:
    return pd.DataFrame([{"customer_id": c, "timestamp": ts(t), "event_type": e, "event_id": f"e{i:04d}"}
                         for i, (c, t, e) in enumerate(rows)],
                        columns=["customer_id", "timestamp", "event_type", "event_id"])


@unittest.skipUnless(DEPS, REASON)
class JourneyFeatureTest(unittest.TestCase):
    def setUp(self) -> None:
        self.signups = {"new0": date(2025, 3, 1), "new1": date(2025, 3, 1), "new2": date(2025, 3, 1), "new3": date(2025, 3, 1),
                        "old": date(2025, 1, 1), "late": date(2025, 6, 1), "odd": date(2025, 4, 1)}
        self.purchases = purchases([
            ("new1", "2025-03-11 10:00", "o1"),
            ("new2", "2025-03-05 09:00", "o2"), ("new2", "2025-04-04 09:00", "o3"),
            ("new3", "2025-03-02 08:00", "o4"), ("new3", "2025-03-20 08:00", "o5"), ("new3", "2025-05-02 00:00", "o6"),
            ("new3", "2025-05-20 12:00", "o7"),
            ("new1", "2025-06-01 00:00", "o8"),           # 기준일과 같은 시각 — 읽지 않는다
            ("new0", "2025-06-10 00:00", "o9"),           # 기준일 뒤 — 읽지 않는다
            ("old", "2025-02-01 00:00", "o10"),
            ("odd", "2025-03-15 00:00", "o11"), ("odd", "2025-04-20 00:00", "o12"),
        ])
        self.out = jf.journey_features(self.signups, self.purchases, START, T0)

    def test_every_customer_keeps_a_row_and_the_columns_are_the_four_features_and_a_reason(self) -> None:
        self.assertEqual(sorted(self.out.index), sorted(self.signups))
        self.assertEqual(tuple(self.out.columns), jf.COLUMNS)

    def test_the_stage_is_the_number_of_orders_before_the_index_time(self) -> None:
        stage = self.out["current_journey_stage"]
        self.assertEqual((stage["new0"], stage["new1"], stage["new2"], stage["new3"]),
                         ("signup", "first_purchase", "repurchase", "loyal"))
        self.assertNotIn("churn", set(stage.dropna()), "이탈(기준일 뒤의 결과)이 Feature 단계에 들어갔다")

    def test_orders_at_or_after_the_index_time_are_not_read(self) -> None:
        self.assertEqual(self.out.loc["new1", "repurchase_count"], 0, "기준일과 같은 시각의 주문을 셌다")
        self.assertEqual(self.out.loc["new0", "current_journey_stage"], "signup", "기준일 뒤의 주문을 읽었다")
        later = jf.journey_features(self.signups, self.purchases, START, "2025-06-15T00:00:00+09:00")
        self.assertEqual((later.loc["new1", "repurchase_count"], later.loc["new0", "current_journey_stage"]), (1, "first_purchase"))

    def test_days_are_counted_from_the_entry_into_the_stage(self) -> None:
        self.assertAlmostEqual(self.out.loc["new0", "days_in_current_stage"], 92.0)                 # 3/1 0시 → 6/1 0시
        self.assertAlmostEqual(self.out.loc["new2", "days_in_current_stage"], 57 + 15 / 24)        # 둘째 주문 4/4 09시
        self.assertAlmostEqual(self.out.loc["new3", "days_in_current_stage"], 30.0)                # 셋째 주문 5/2 0시(넷째가 아니다)
        self.assertEqual(self.out.loc["new1", "days_signup_to_first_purchase"], 10)
        self.assertEqual(self.out.loc["new3", "days_signup_to_first_purchase"], 1)
        self.assertTrue(pd.isna(self.out.loc["new0", "days_signup_to_first_purchase"]), "첫 구매가 없는데 날 수를 채웠다")
        self.assertEqual(list(self.out.loc[["new0", "new1", "new2", "new3"], "repurchase_count"]), [0, 0, 1, 3])

    def test_a_customer_whose_history_is_not_known_gets_no_value_and_a_reason(self) -> None:
        reasons = {"old": jf.STATUS_OBSERVED_START, "late": jf.STATUS_NOT_SIGNED, "odd": jf.STATUS_OUT_OF_ORDER}
        for cid, reason in reasons.items():
            row = self.out.loc[cid]
            self.assertEqual(row["journey_status"], reason)
            self.assertIsNone(row["current_journey_stage"])
            self.assertTrue(np.isnan(row["days_in_current_stage"]))
            self.assertTrue(pd.isna(row["days_signup_to_first_purchase"]) and pd.isna(row["repurchase_count"]),
                            f"{cid}: 알 수 없는 값을 0 으로 채웠다")
        self.assertEqual(jf.coverage(self.out), {jf.STATUS_OK: 4, jf.STATUS_OBSERVED_START: 1, jf.STATUS_NOT_SIGNED: 1,
                                                 jf.STATUS_OUT_OF_ORDER: 1})

    def test_one_order_recorded_twice_is_one_order(self) -> None:
        twice = pd.concat([self.purchases, self.purchases[self.purchases["order_id"] == "o1"].assign(event_id="dup")])
        self.assertEqual(jf.journey_features(self.signups, twice, START, T0).loc["new1", "current_journey_stage"], "first_purchase")

    def test_no_purchases_at_all_leaves_everyone_at_signup(self) -> None:
        out = jf.journey_features({"a": date(2025, 2, 1)}, purchases([]), START, T0)
        self.assertEqual((out.loc["a", "current_journey_stage"], out.loc["a", "repurchase_count"]), ("signup", 0))

    def test_the_loyal_rule_is_the_one_the_journey_report_uses(self) -> None:
        from src.decision.cohort_journey import LOYAL_MIN_ORDERS
        self.assertEqual(jf.LOYAL_MIN_ORDERS, LOYAL_MIN_ORDERS)
        with self.assertRaises(ValueError):
            jf.journey_features(self.signups, self.purchases, START, T0, loyal_min_orders=2)


def browse_rows(cid: str, day: int, n: int = 12):
    return [(cid, f"2025-05-{day:02d} 10:{i:02d}", "product_view" if i % 2 else "search") for i in range(n)]


def buy_rows(cid: str, day: int, n: int = 12):
    kinds = ("add_to_cart", "checkout_start", "purchase")
    return [(cid, f"2025-05-{day:02d} 20:{i:02d}", kinds[i % 3]) for i in range(n)]


@unittest.skipUnless(DEPS, REASON)
class SequenceFeatureTest(unittest.TestCase):
    def setUp(self) -> None:
        rows = []
        self.browsers = [f"b{i}" for i in range(6)]
        self.buyers = [f"p{i}" for i in range(6)]
        for i, cid in enumerate(self.browsers):
            rows += browse_rows(cid, 10 + i, 10 + i)
        for i, cid in enumerate(self.buyers):
            rows += buy_rows(cid, 10 + i, 9 + i)
        self.events = events(rows)
        self.customers = self.browsers + self.buyers + ["nobody"]
        self.train = self.browsers[:4] + self.buyers[:4]

    def test_only_events_before_the_index_time_are_read_and_the_newest_is_last(self) -> None:
        frame = events([("a", "2025-05-30 10:00", "search"), ("a", "2025-05-31 23:59", "product_view"),
                        ("a", "2025-06-01 00:00", "purchase"), ("a", "2025-06-02 09:00", "purchase"),
                        ("a", "2025-05-31 12:00", "churn")])
        recent = sf.recent_event_tokens(frame, ["a", "none"], T0, length=4)
        self.assertEqual(recent.tokens[0].tolist(), [sf.PAD, sf.PAD, sf.VOCAB["search"], sf.VOCAB["product_view"]])
        self.assertEqual(recent.lengths.tolist(), [2, 0])
        self.assertTrue(np.isnan(recent.gap_hours[0, 2]), "첫 이벤트에 간격을 지어 넣었다")
        self.assertAlmostEqual(recent.gap_hours[0, 3], 37 + 59 / 60)
        self.assertNotIn("churn", sf.VOCAB, "파생 상태 이벤트가 어휘에 있다")

    def test_only_the_last_events_are_kept(self) -> None:
        frame = events([("a", f"2025-05-01 00:{i:02d}", "page_view") for i in range(40)] + [("a", "2025-05-02 00:00", "purchase")])
        recent = sf.recent_event_tokens(frame, ["a"], T0)
        self.assertEqual(recent.lengths.tolist(), [sf.SEQUENCE_LENGTH])
        self.assertEqual(recent.tokens[0, -1], sf.VOCAB["purchase"])
        self.assertEqual(int((recent.tokens[0] == sf.VOCAB["page_view"]).sum()), sf.SEQUENCE_LENGTH - 1)

    def test_an_unknown_event_type_is_refused_not_dropped(self) -> None:
        with self.assertRaises(ValueError):
            sf.recent_event_tokens(events([("a", "2025-05-01 00:00", "teleport")]), ["a"], T0)

    def test_the_profile_carries_what_followed_what(self) -> None:
        forward = sf.sequence_profile(sf.recent_event_tokens(events(
            [("a", "2025-05-01 00:00", "search"), ("a", "2025-05-01 00:01", "purchase")]), ["a"], T0))
        backward = sf.sequence_profile(sf.recent_event_tokens(events(
            [("a", "2025-05-01 00:00", "purchase"), ("a", "2025-05-01 00:01", "search")]), ["a"], T0))
        self.assertTrue(np.allclose(forward[0, :sf.N_TOKENS], backward[0, :sf.N_TOKENS]), "종류 비중은 같아야 한다")
        self.assertFalse(np.allclose(forward[0], backward[0]), "순서가 달라도 같은 벡터다 — 순서 정보가 없다")

    def test_a_customer_without_events_gets_no_value_and_a_reason(self) -> None:
        out = sf.sequence_features(self.events, self.customers, self.train, T0, k=2).table
        row = out.loc["nobody"]
        self.assertEqual(row["sequence_status"], sf.STATUS_NO_EVENTS)
        self.assertIsNone(row["recent_event_sequence_embedding"])
        self.assertIsNone(row["behavior_pattern_cluster_id"])
        self.assertTrue((out.drop(index="nobody")["sequence_status"] == sf.STATUS_OK).all())
        self.assertTrue(all(len(v) == sf.EMBEDDING_DIM for v in out.drop(index="nobody")["recent_event_sequence_embedding"]))

    def test_the_two_behaviour_patterns_land_in_different_clusters(self) -> None:
        out = sf.sequence_features(self.events, self.customers, self.train, T0, k=2).table
        browse = set(out.loc[self.browsers, "behavior_pattern_cluster_id"])
        buy = set(out.loc[self.buyers, "behavior_pattern_cluster_id"])
        self.assertEqual((len(browse), len(buy)), (1, 1), "같은 행동 패턴이 여러 군집으로 갈렸다")
        self.assertNotEqual(browse, buy)
        self.assertTrue(browse | buy <= {"P0", "P1"})

    def test_the_representation_is_fitted_on_train_customers_only(self) -> None:
        first = sf.sequence_features(self.events, self.customers, self.train, T0, k=2)
        # Train 밖 고객(b5 · p5)의 기록을 바꿔도 Train 고객의 값과 정해진 축 · 중심은 그대로여야 한다.
        changed = pd.concat([self.events[~self.events["customer_id"].isin(["b5", "p5"])],
                             events([("b5", "2025-05-20 03:00", "cs_contact"), ("p5", "2025-05-21 03:00", "review")])])
        second = sf.sequence_features(changed, self.customers, self.train, T0, k=2)
        self.assertTrue(np.array_equal(first.embedding.components, second.embedding.components))
        self.assertTrue(np.array_equal(first.clusters.centers, second.clusters.centers))
        for cid in self.train + ["b4", "p4"]:
            self.assertEqual(first.table.loc[cid, "recent_event_sequence_embedding"],
                             second.table.loc[cid, "recent_event_sequence_embedding"], cid)
        self.assertNotEqual(first.table.loc["b5", "recent_event_sequence_embedding"],
                            second.table.loc["b5", "recent_event_sequence_embedding"])

    def test_the_same_input_gives_the_same_output(self) -> None:
        a = sf.sequence_features(self.events, self.customers, self.train, T0, k=2).table
        b = sf.sequence_features(self.events.sample(frac=1.0, random_state=3), self.customers, self.train, T0, k=2).table
        self.assertEqual(a["behavior_pattern_cluster_id"].tolist(), b["behavior_pattern_cluster_id"].tolist())
        self.assertEqual(a["recent_event_sequence_embedding"].tolist(), b["recent_event_sequence_embedding"].tolist())

    def test_too_few_train_customers_is_an_error_not_a_guess(self) -> None:
        with self.assertRaises(ValueError):
            sf.sequence_features(self.events, self.customers, ["b0"], T0, k=2)
        with self.assertRaises(ValueError):
            sf.sequence_features(self.events, self.customers, self.train, T0, k=20)


@unittest.skipUnless(DEPS, REASON)
class ReferenceComparisonTest(unittest.TestCase):
    """입력만 바꿔 같은 모델을 견주는 참고 비교 — 지어낸 표로 규칙만 본다."""

    def setUp(self) -> None:
        from src.decision.features import sequence_journey_compare as sc
        self.sc = sc
        rng = np.random.default_rng(7)
        n_train, n_valid = 600, 400
        def table(n, prefix):
            signal = rng.normal(size=n)
            y = (signal + rng.normal(scale=1.0, size=n) > 0).astype(int)
            ids = [f"{prefix}{i:04d}" for i in range(n)]
            base = pd.DataFrame({"weak": signal + rng.normal(scale=3.0, size=n), "noise": rng.normal(size=n)}, index=ids)
            helpful = pd.DataFrame({"seq_emb_0": signal + rng.normal(scale=0.3, size=n)}, index=ids)
            useless = pd.DataFrame({"journey_stage_code": rng.integers(0, 4, size=n).astype(float)}, index=ids)
            useless.iloc[: n // 2] = np.nan                                  # 절반은 값이 없다
            return base, y, helpful, useless
        self.xt, self.yt, self.seq_t, self.jour_t = table(n_train, "t")
        self.xv, self.yv, self.seq_v, self.jour_v = table(n_valid, "v")
        self.known = self.jour_v["journey_stage_code"].notna().to_numpy()

    def run_comparison(self, **extra):
        return self.sc.reference_comparison(
            self.xt, self.yt, self.xv, self.yv,
            {"sequence": extra.get("seq_t", self.seq_t), "journey": self.jour_t},
            {"sequence": extra.get("seq_v", self.seq_v), "journey": self.jour_v},
            name="hist_gb", params={"learning_rate": 0.1, "max_leaf_nodes": 7}, seed=3, journey_known=self.known)

    def test_four_inputs_one_model_and_the_difference_carries_its_interval(self) -> None:
        out = self.run_comparison()
        self.assertEqual([row["set"] for row in out["rows"]], ["base", "base_sequence", "base_journey", "base_sequence_journey"])
        self.assertEqual([row["n_features"] for row in out["rows"]], [2, 3, 3, 4])
        self.assertEqual((out["n_train"], out["n_validation"], out["n_validation_journey_known"]), (600, 400, 200))
        self.assertNotIn("vs_base", out["rows"][0]["all"])
        helped = out["rows"][1]["all"]["vs_base"]
        self.assertGreater(helped["ci95"][0], 0.0)
        self.assertEqual(helped["verdict"], "더한 쪽이 높다")
        self.assertAlmostEqual(helped["diff"], out["rows"][1]["all"]["roc_auc"] - out["rows"][0]["all"]["roc_auc"], places=9)
        for row in out["rows"][1:]:
            low, high = row["all"]["vs_base"]["ci95"]
            expected = "더한 쪽이 높다" if low > 0 else "기존 Feature 쪽이 높다" if high < 0 else "구분되지 않는다"
            self.assertEqual(row["all"]["vs_base"]["verdict"], expected)
            self.assertEqual(row["journey_known"]["n"], 200, "값이 있는 고객만의 지표가 그 고객 수로 계산되지 않았다")

    def test_the_same_input_gives_the_same_numbers(self) -> None:
        a, b = self.run_comparison(), self.run_comparison()
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))

    def test_a_feature_that_gives_the_answer_away_stops_the_comparison(self) -> None:
        leak_t = pd.DataFrame({"seq_emb_0": self.yt.astype(float)}, index=self.xt.index)
        leak_v = pd.DataFrame({"seq_emb_0": self.yv.astype(float)}, index=self.xv.index)
        with self.assertRaises(self.sc.Stop):
            self.run_comparison(seq_t=leak_t, seq_v=leak_v)

    def test_an_all_missing_feature_is_refused(self) -> None:
        with self.assertRaises(self.sc.Stop):
            self.run_comparison(seq_t=self.seq_t * np.nan)

    def test_model_input_columns_keep_missing_as_missing(self) -> None:
        journey = jf.journey_features({"a": date(2025, 3, 1), "old": date(2025, 1, 1)},
                                      purchases([("a", "2025-03-05 09:00", "o1"), ("a", "2025-04-04 09:00", "o2")]), START, T0)
        columns = self.sc.journey_columns(journey)
        self.assertEqual(columns.loc["a"].tolist(), [2.0, 57 + 15 / 24, 4.0, 1.0])
        self.assertTrue(columns.loc["old"].isna().all(), "값이 없는 고객의 여정 열을 수로 채웠다")
        recent = sf.recent_event_tokens(events([("x", "2025-05-01 00:00", "search"), ("x", "2025-05-01 00:05", "purchase"),
                                                ("y", "2025-05-02 00:00", "page_view"), ("y", "2025-05-02 03:00", "search")]),
                                        ["x", "y", "nobody"], T0)
        profile = sf.sequence_profile(recent)
        embedding = sf.SequenceEmbedding.fit(profile[:2], dim=2)
        vectors = embedding.transform(profile)
        clusters = sf.PatternClusters.fit(vectors[:2], k=2)
        table = self.sc.sequence_columns(recent, vectors, clusters)
        self.assertEqual(list(table.columns), ["seq_emb_0", "seq_emb_1", "seq_cluster_P0", "seq_cluster_P1"])
        self.assertTrue(table.loc["nobody"].isna().all(), "이벤트 없는 고객의 순서 열을 수로 채웠다")
        self.assertEqual(table.loc[["x", "y"], ["seq_cluster_P0", "seq_cluster_P1"]].sum(axis=1).tolist(), [1.0, 1.0])


class NotWiredIntoTheSealedPathTest(unittest.TestCase):
    """봉인 뒤에 더한 계산이다 — 모델이 쓰는 Feature 표 · 학습 · 전략 · 실행 루프가 부르지 않는다."""

    def test_no_other_module_imports_the_two_new_modules(self) -> None:
        root = Path(__file__).resolve().parents[1] / "src"
        # 뒤의 둘은 따로 돌리는 명령이다(끝난 실행의 기록으로 계산 · 참고 비교).
        own = {"journey_features.py", "sequence_features.py", "sequence_journey_report.py", "sequence_journey_compare.py"}
        users = []
        for path in root.rglob("*.py"):
            if path.name in own:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module] + [f"{node.module}.{alias.name}" for alias in node.names]
                elif isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                if any(name.endswith(("features.journey_features", "features.sequence_features")) for name in names):
                    users.append(str(path.relative_to(root)))
        self.assertEqual(users, [], "봉인된 경로가 새 Feature 계산을 부른다")


if __name__ == "__main__":
    unittest.main()
