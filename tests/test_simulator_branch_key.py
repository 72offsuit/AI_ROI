"""DR-S8 연결 키(#335) — `src.measurement.branch_key.assignment_key` 가 시뮬레이터가 실제로 쓴 참 효과 파일
이름의 두 조각(배정 시각 ms · 배정 digest 16자)을 그대로 재현하는지.

키 규칙은 봉인된 `src/simulator/api.py` 의 파일 이름 규칙의 사본이라, 정본과의 일치는 이 시험만 지킨다.
사후 채점이 파일 이름을 읽는 정규식(`report.PO_NAME`)으로 조각을 뽑아 비교한다.
"""

from __future__ import annotations

import enum
import re
import unittest
from datetime import date, datetime, time, timedelta, timezone

from src.diagnostics import report
from src.measurement.branch_key import assignment_key
from src.measurement.sink import KST
from src.simulator import api
from src.simulator._internal import clock
from tests.test_simulator_support import SimulatorCase

KEY_FORMAT = re.compile(r"^(0|[1-9]\d*)-[0-9a-f]{16}$")
SEED = 23  # 확인 seed 47~51 은 쓰지 않는다

BRANCH_A = {"C00000003": "T2", "C00000001": "T1", "C00000007": "T0"}
BRANCH_B = {"C00000003": "T3", "C00000001": "T1", "C00000007": "T0"}


class _Tid(str, enum.Enum):
    # 이 코드베이스의 `(str, Enum)` 관용구 — `str()` 은 "_Tid.T1" 이지만 json 은 값 "T1" 으로 쓴다.
    T1 = "T1"
    T2 = "T2"


class _Cid(str):
    # str 하위 클래스 고객 ID. `__str__` 을 바꾸면 시뮬레이터 `apply_treatment` 자체가 KeyError 로 실패해 대조할 수 없다.
    pass


# 아랍-인도 숫자 — `^C\d{8}$` 와 시뮬레이터 `int()` 가 둘 다 받는다(C00000003 과 같은 고객, 다른 digest).
UNICODE_CID = "C" + "\u0660" * 7 + "\u0663"


class _GroundTruthFiles:
    hidden: object

    def po_files(self) -> list:
        root = self.hidden / "ground_truth"
        return sorted(root.glob("po-*.jsonl")) if root.is_dir() else []

    def file_key(self, path) -> str:
        match = report.PO_NAME.match(path.stem)
        self.assertIsNotNone(match, path.name)
        self.assertEqual(16, len(match.group("assignment")), path.name)
        return f"{match.group('t0')}-{match.group('assignment')}"


class TestKeyMatchesSimulatorFileName(_GroundTruthFiles, SimulatorCase):
    def setUp(self) -> None:
        super().setUp()
        self.start(seed=SEED, customers=10, profile="smoke")

    def test_key_from_run_summary_end_equals_the_written_file(self) -> None:
        summary = api.advance(10)
        api.apply_treatment(BRANCH_A)
        [path] = self.po_files()
        key = assignment_key(summary.end, BRANCH_A)
        self.assertRegex(key, KEY_FORMAT)
        self.assertEqual(self.file_key(path), key)

    def test_window_start_is_not_the_assignment_time(self) -> None:
        summary = api.advance(10)
        api.apply_treatment(BRANCH_A)
        [path] = self.po_files()
        self.assertNotEqual(self.file_key(path), assignment_key(summary.start, BRANCH_A))

    def test_advance_zero_end_is_the_current_world_time(self) -> None:
        end = api.advance(10).end
        now = api.advance(0)
        self.assertIsNone(now.run_id)
        self.assertEqual(end, now.end)

    def test_assignment_right_after_init_uses_advance_zero(self) -> None:
        at = api.advance(0).end
        api.apply_treatment(BRANCH_A)
        [path] = self.po_files()
        self.assertEqual(self.file_key(path), assignment_key(at, BRANCH_A))

    def test_assignment_right_after_load_state_uses_advance_zero(self) -> None:
        summary = api.advance(10)
        state_id = api.save_state()
        api.load_state(state_id, self.fresh_root("resumed"), hidden_root=self.hidden)
        at = api.advance(0).end
        self.assertEqual(summary.end, at)
        api.apply_treatment(BRANCH_B)
        [path] = self.po_files()
        self.assertEqual(self.file_key(path), assignment_key(at, BRANCH_B))

    def test_snapshot_branches_map_to_their_own_files(self) -> None:
        summary = api.advance(10)
        snap = api.snapshot()
        keys = []
        for assignments in (BRANCH_A, BRANCH_B, dict(reversed(list(BRANCH_A.items())))):
            api.restore(snap, output_root=self.fresh_root("branch"))
            at = api.advance(0).end
            self.assertEqual(summary.end, at)
            api.apply_treatment(assignments)
            keys.append(assignment_key(at, assignments))
        files = {self.file_key(path) for path in self.po_files()}
        self.assertNotEqual(keys[0], keys[1])
        self.assertEqual(keys[0], keys[2])  # 같은 스냅샷 · 같은 배정 → 같은 파일
        self.assertEqual(2, len(files))
        self.assertEqual(set(keys), files)

    def test_later_assignment_in_the_same_world_gets_a_new_key(self) -> None:
        first = api.advance(10)
        api.apply_treatment(BRANCH_A)
        second = api.advance(42)
        api.apply_treatment(BRANCH_A)
        files = {self.file_key(path) for path in self.po_files()}
        self.assertEqual(
            {assignment_key(first.end, BRANCH_A), assignment_key(second.end, BRANCH_A)}, files
        )
        self.assertEqual(2, len(files))

    def test_str_subclass_ids_give_the_same_key_as_the_file(self) -> None:
        summary = api.advance(10)
        assignments = {_Cid("C00000002"): _Tid.T2, "C00000001": _Tid.T1}
        api.apply_treatment(assignments)
        [path] = self.po_files()
        self.assertEqual(self.file_key(path), assignment_key(summary.end, assignments))

    def test_unicode_digit_customer_id_gives_the_same_key_as_the_file(self) -> None:
        summary = api.advance(10)
        assignments = {UNICODE_CID: "T1", "C00000001": "T2"}
        api.apply_treatment(assignments)  # 시뮬레이터가 이 ID 를 받는다는 것도 함께 고정한다
        [path] = self.po_files()
        key = assignment_key(summary.end, assignments)
        self.assertEqual(self.file_key(path), key)
        self.assertNotEqual(key, assignment_key(summary.end, {"C00000003": "T1", "C00000001": "T2"}))

    def test_kst_midnight_built_from_the_t0_date_matches_the_file(self) -> None:
        # 오케스트레이션처럼 T0 날짜만 알고 자기 시간대 객체로 KST 자정을 만든 경우.
        t0 = api.advance(10).end.date()
        api.apply_treatment(BRANCH_A)
        [path] = self.po_files()
        own_kst = timezone(timedelta(hours=9))
        for at in (
            datetime.combine(t0, time(), tzinfo=own_kst),
            datetime.combine(t0, time(), tzinfo=own_kst).astimezone(timezone.utc),
        ):
            self.assertEqual(self.file_key(path), assignment_key(at, BRANCH_A), at.isoformat())

    def test_empty_assignment_has_no_key_and_no_file(self) -> None:
        summary = api.advance(10)
        api.apply_treatment({})
        self.assertIsNone(assignment_key(summary.end, {}))
        self.assertEqual([], self.po_files())


class TestKeyNormalisation(unittest.TestCase):
    AT = datetime(2026, 1, 1, tzinfo=KST)

    def test_assignment_order_does_not_change_the_key(self) -> None:
        reordered = dict(sorted(BRANCH_A.items(), reverse=True))
        self.assertEqual(assignment_key(self.AT, BRANCH_A), assignment_key(self.AT, reordered))

    def test_same_instant_in_kst_and_utc_gives_the_same_key(self) -> None:
        utc = self.AT.astimezone(timezone.utc)
        self.assertEqual(assignment_key(self.AT, BRANCH_A), assignment_key(utc, BRANCH_A))

    def test_different_assignment_gives_a_different_key(self) -> None:
        self.assertNotEqual(assignment_key(self.AT, BRANCH_A), assignment_key(self.AT, BRANCH_B))

    def test_sub_millisecond_time_rounds_up_like_the_simulator(self) -> None:
        for moment in (
            self.AT,
            self.AT + timedelta(microseconds=1),
            self.AT + timedelta(microseconds=999),
            self.AT - timedelta(microseconds=1),
            datetime(1970, 1, 1, tzinfo=timezone.utc) - timedelta(microseconds=500),
        ):
            key = assignment_key(moment, BRANCH_A)
            self.assertEqual(str(clock.ceil_ms(moment)), key.split("-")[0], moment.isoformat())

    def test_accepts_any_mapping(self) -> None:
        from types import MappingProxyType

        self.assertEqual(
            assignment_key(self.AT, BRANCH_A), assignment_key(self.AT, MappingProxyType(BRANCH_A))
        )

    def test_empty_assignment_is_none(self) -> None:
        self.assertIsNone(assignment_key(self.AT, {}))


class TestInvalidInputRaises(unittest.TestCase):
    AT = datetime(2026, 1, 1, tzinfo=KST)

    def test_time_without_zone_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            assignment_key(datetime(2026, 1, 1), BRANCH_A)

    def test_time_without_zone_is_rejected_even_for_an_empty_assignment(self) -> None:
        with self.assertRaises(ValueError):
            assignment_key(datetime(2026, 1, 1), {})

    def test_time_before_the_epoch_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            assignment_key(datetime(1969, 12, 31, tzinfo=timezone.utc), BRANCH_A)

    def test_non_datetime_time_is_rejected(self) -> None:
        for value in (date(2026, 1, 1), "2026-01-01T00:00:00+09:00", 1767193200000, None):
            with self.subTest(value=value), self.assertRaises(TypeError):
                assignment_key(value, BRANCH_A)

    def test_non_mapping_assignment_is_rejected(self) -> None:
        for value in (list(BRANCH_A.items()), None, "C00000001"):
            with self.subTest(value=value), self.assertRaises(TypeError):
                assignment_key(self.AT, value)

    def test_non_str_id_is_rejected(self) -> None:
        for value in ({1: "T1"}, {"C00000001": 1}, {"C00000001": None}):
            with self.subTest(value=value), self.assertRaises(TypeError):
                assignment_key(self.AT, value)

    def test_malformed_id_is_rejected_even_alongside_valid_ones(self) -> None:
        for bad in ({"C0000001": "T1"}, {"c00000001": "T1"}, {"C00000001": "T5"}, {"C00000001": "t1"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                assignment_key(self.AT, {**BRANCH_A, **bad})


if __name__ == "__main__":
    unittest.main()
