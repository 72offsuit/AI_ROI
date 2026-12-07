"""실험실 타임라인 재료 — `src/decision/lab_series.py`(실험실 엔진이 부르는 의사결정 계층 함수).

관측 구매 이벤트를 날짜별 · 고객별로 모으는 규칙만 본다(입력은 손으로 만든다): 창의 경계, 구매가 없는 날의 「측정된 0」,
금액이 빈 구매를 0 으로 채우지 않기.
"""

import importlib.util
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timedelta, timezone

HAS_DEPS = importlib.util.find_spec("pandas") is not None

if HAS_DEPS:
    import pandas as pd

    from src.decision import lab_series

KST = timezone(timedelta(hours=9))


def stamp(day: int, hour: int = 12) -> datetime:
    return datetime(2026, 1, day, hour, tzinfo=KST)


def table(rows):
    frame = pd.DataFrame(rows, columns=["event_type", "timestamp", "customer_id", "order_amount"])
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True).dt.tz_convert("Asia/Seoul")
    frame["order_amount"] = frame["order_amount"].astype("Int64")
    return frame


@unittest.skipUnless(HAS_DEPS, "pandas 가 필요하다")
class DailyPurchases(unittest.TestCase):
    def setUp(self):
        self.events = table([
            ("purchase", stamp(1), "C00000001", 10000),
            ("purchase", stamp(1, 23), "C00000002", 5000),
            ("page_view", stamp(2), "C00000001", None),          # 구매가 아닌 이벤트는 세지 않는다
            ("purchase", stamp(3, 0), "C00000001", 7000),
            ("purchase", stamp(4, 0), "C00000003", 9000),        # 창의 끝(4일 0시)은 창 밖이다
        ])

    def test_one_row_per_day_and_empty_day_is_measured_zero(self):
        rows = lab_series.daily_purchases(self.events, stamp(1, 0), stamp(4, 0))
        self.assertEqual(rows, [
            {"date": "2026-01-01", "orders": 2, "revenue": 15000},
            {"date": "2026-01-02", "orders": 0, "revenue": 0},
            {"date": "2026-01-03", "orders": 1, "revenue": 7000},
        ])

    def test_blank_amount_is_not_filled_with_zero(self):
        events = table([("purchase", stamp(1), "C00000001", 10000), ("purchase", stamp(1, 13), "C00000002", None)])
        rows = lab_series.daily_purchases(events, stamp(1, 0), stamp(2, 0))
        self.assertEqual(rows, [{"date": "2026-01-01", "orders": 2, "revenue": None}])

    def test_window_must_be_midnight_to_midnight(self):
        with self.assertRaises(ValueError):
            lab_series.daily_purchases(self.events, stamp(1, 6), stamp(4, 0))

    def test_naive_window_is_refused(self):
        with self.assertRaises(ValueError):
            lab_series.daily_purchases(self.events, datetime(2026, 1, 1), datetime(2026, 1, 4))

    def test_missing_column_is_refused(self):
        with self.assertRaises(ValueError):
            lab_series.daily_purchases(self.events.drop(columns=["order_amount"]), stamp(1, 0), stamp(4, 0))

    def test_empty_window_gives_no_rows(self):
        self.assertEqual(lab_series.daily_purchases(self.events, stamp(1, 0), stamp(1, 0)), [])


@unittest.skipUnless(HAS_DEPS, "pandas 가 필요하다")
class CustomerPurchases(unittest.TestCase):
    def test_sums_per_customer_inside_the_window(self):
        events = table([
            ("purchase", stamp(1), "C00000001", 10000),
            ("purchase", stamp(2), "C00000001", 2000),
            ("purchase", stamp(2), "C00000002", 5000),
            ("purchase", stamp(5), "C00000002", 9000),           # 창 밖
            ("coupon_use", stamp(2), "C00000003", None),
        ])
        frame = lab_series.customer_purchases(events, stamp(1, 0), stamp(4, 0))
        self.assertEqual(list(frame.index), ["C00000001", "C00000002"])
        self.assertEqual(frame.loc["C00000001"].tolist(), [2, 12000])
        self.assertEqual(frame.loc["C00000002"].tolist(), [1, 5000])
        self.assertNotIn("C00000003", frame.index)               # 구매가 없는 고객은 줄이 없다

    def test_blank_amount_makes_that_customers_revenue_missing(self):
        events = table([("purchase", stamp(1), "C00000001", 10000), ("purchase", stamp(2), "C00000001", None),
                        ("purchase", stamp(2), "C00000002", 5000)])
        frame = lab_series.customer_purchases(events, stamp(1, 0), stamp(4, 0))
        self.assertEqual(int(frame.loc["C00000001", "orders"]), 2)
        self.assertTrue(pd.isna(frame.loc["C00000001", "revenue"]))
        self.assertEqual(int(frame.loc["C00000002", "revenue"]), 5000)

    def test_no_purchases_gives_an_empty_table(self):
        frame = lab_series.customer_purchases(table([("page_view", stamp(1), "C00000001", None)]), stamp(1, 0), stamp(4, 0))
        self.assertEqual(len(frame), 0)
        self.assertEqual(list(frame.columns), ["orders", "revenue"])


@unittest.skipUnless(HAS_DEPS, "pandas 가 필요하다")
class Totals(unittest.TestCase):
    def test_sum_and_largest_day(self):
        rows = [{"date": "2026-01-01", "orders": 2, "revenue": 15000}, {"date": "2026-01-02", "orders": 0, "revenue": 0}]
        self.assertEqual(lab_series.totals(rows), {"days": 2, "days_without_amount": 0, "revenue_max": 15000,
                                                  "revenue_total": 15000, "orders_total": 2})

    def test_a_day_without_amount_withholds_the_total(self):
        rows = [{"date": "2026-01-01", "orders": 2, "revenue": None}, {"date": "2026-01-02", "orders": 1, "revenue": 7000}]
        got = lab_series.totals(rows)
        self.assertIsNone(got["revenue_total"])                  # 부분 합계를 전체처럼 내지 않는다
        self.assertEqual((got["days_without_amount"], got["revenue_max"], got["orders_total"]), (1, 7000, 3))

    def test_no_rows(self):
        self.assertEqual(lab_series.totals([]), {"days": 0, "days_without_amount": 0, "revenue_max": None,
                                                 "revenue_total": None, "orders_total": None})


def bought(rows):
    """고객별 구매 표 — (고객, 주문 수, 금액 또는 None)."""
    frame = pd.DataFrame({"orders": pd.array([r[1] for r in rows], dtype="Int64"),
                          "revenue": pd.array([r[2] for r in rows], dtype="Int64")}, index=[r[0] for r in rows])
    frame.index.name = "customer_id"
    return frame


@unittest.skipUnless(HAS_DEPS, "pandas 가 필요하다")
class CompareCustomers(unittest.TestCase):
    def setUp(self):
        self.sent = {"C1": "T2", "C2": "T3", "C3": "T1", "C4": "T0", "C5": "T2"}
        self.with_ = bought([("C1", 2, 30000), ("C2", 1, 5000), ("C4", 1, 9000), ("C9", 1, 4000)])
        self.without = bought([("C1", 1, 10000), ("C2", 1, 5000), ("C3", 1, 8000), ("C4", 1, 9000), ("C9", 2, 6000)])

    def test_counts_sums_and_order(self):
        got = lab_series.compare_customers(self.with_, self.without, self.sent, top=3)
        self.assertEqual(got["n_targeted"], 4)                   # T0 은 보낸 고객이 아니다
        self.assertEqual((got["buyers_with"], got["buyers_without"]), (2, 3))
        self.assertEqual((got["orders_with"], got["orders_without"]), (3, 3))
        self.assertEqual((got["bought_more"], got["bought_same"], got["bought_less"], got["amount_unknown"]), (1, 2, 1, 0))
        self.assertEqual((got["revenue_with"], got["revenue_without"], got["revenue_difference"]), (35000, 23000, 12000))
        self.assertEqual([row["customer_id"] for row in got["rows"]], ["C1", "C3", "C2"])   # 차이의 크기 순, 같으면 번호 순
        self.assertEqual(got["rows"][1], {"customer_id": "C3", "treatment": "T1", "orders_with": 0, "orders_without": 1,
                                          "revenue_with": 0, "revenue_without": 8000, "difference": -8000})
        self.assertEqual(got["row_scale"], 30000)

    def test_customers_not_sent_anything_are_counted_when_they_differ(self):
        got = lab_series.compare_customers(self.with_, self.without, self.sent, top=3)
        self.assertEqual(got["others"], {"n_with_purchases": 2, "changed": 1})   # C4 는 같고 C9 는 달랐다

    def test_blank_amount_is_left_out_and_withholds_the_sums(self):
        with_ = bought([("C1", 2, None), ("C2", 1, 5000)])
        got = lab_series.compare_customers(with_, self.without, self.sent, top=5)
        self.assertEqual(got["amount_unknown"], 1)
        self.assertIsNone(got["revenue_with"])
        self.assertIsNone(got["revenue_difference"])
        self.assertIn("1명", got["revenue_reason"])
        self.assertNotIn("C1", [row["customer_id"] for row in got["rows"]])
        self.assertEqual(got["buyers_with"], 2)                  # 구매 여부는 금액이 없어도 센다

    def test_nobody_sent(self):
        got = lab_series.compare_customers(self.with_, self.without, {"C4": "T0"}, top=3)
        self.assertEqual((got["n_targeted"], got["rows"], got["row_scale"]), (0, [], None))


@unittest.skipUnless(HAS_DEPS and importlib.util.find_spec("pyarrow") is not None, "pandas · pyarrow 가 필요하다")
class RecordedCounts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for date, kinds in (("2026-01-01", ["purchase", "page_view", "page_view"]), ("2026-01-02", ["search"]),
                            ("2026-01-04", ["purchase"])):
            folder = self.root / "events" / f"date={date}"
            folder.mkdir(parents=True)
            pd.DataFrame({"event_type": kinds}).to_parquet(folder / "part-0000.parquet")

    def test_counts_only_the_windows_days_and_starts_every_kind_at_zero(self):
        tally = {}
        counted = lab_series.add_recorded_counts(tally, self.root, stamp(1, 0), stamp(3, 0))
        self.assertEqual(counted, 4)
        self.assertEqual((tally["page_view"], tally["purchase"], tally["search"]), (2, 1, 1))
        self.assertEqual(tally["coupon_use"], 0)                 # 창의 모든 줄을 셌다 — 안 나온 종류는 측정된 0
        self.assertEqual(len(tally), 16)

    def test_later_windows_add_to_the_same_tally(self):
        tally = {}
        lab_series.add_recorded_counts(tally, self.root, stamp(1, 0), stamp(3, 0))
        self.assertEqual(lab_series.add_recorded_counts(tally, self.root, stamp(3, 0), stamp(5, 0)), 1)   # 3일은 폴더가 없다
        self.assertEqual(tally["purchase"], 2)

    def test_refuses_a_window_that_is_not_whole_days_or_a_root_without_events(self):
        with self.assertRaises(ValueError):
            lab_series.add_recorded_counts({}, self.root, stamp(1, 6), stamp(3, 0))
        with self.assertRaises(FileNotFoundError):
            lab_series.add_recorded_counts({}, self.root / "nowhere", stamp(1, 0), stamp(3, 0))

    def test_a_row_without_a_kind_is_an_error_not_a_guess(self):
        folder = self.root / "events" / "date=2026-01-05"
        folder.mkdir()
        pd.DataFrame({"event_type": ["purchase", None]}).to_parquet(folder / "part-0000.parquet")
        with self.assertRaises(ValueError):
            lab_series.add_recorded_counts({}, self.root, stamp(5, 0), stamp(6, 0))


if __name__ == "__main__":
    unittest.main()
